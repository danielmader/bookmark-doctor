import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path, PureWindowsPath

import pytest
from conftest import can_lock_from_another_process, held_elsewhere

from bookmark_doctor import system
from bookmark_doctor.system import profile_roots

# profile_roots above is the real one: conftest swaps system.profile_roots for every test.


def test_a_file_held_by_another_process_cannot_be_held(tmp_path: Path) -> None:
    lock = tmp_path / "lock"
    with held_elsewhere(lock):
        assert system.lock_alone(lock) is None
    fd = system.lock_alone(lock)
    assert fd is not None
    os.close(fd)


def test_another_process_cannot_hold_a_file_we_hold(tmp_path: Path) -> None:
    lock = tmp_path / "lock"
    fd = system.lock_alone(lock, create=True)
    assert fd is not None
    assert not can_lock_from_another_process(lock)
    os.close(fd)
    assert can_lock_from_another_process(lock)


def test_a_missing_file_is_created_only_when_asked(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        system.lock_alone(tmp_path / "lock")
    fd = system.lock_alone(tmp_path / "lock", create=True)
    assert fd is not None
    os.close(fd)


def test_exclusive_waits_for_the_other_holder(tmp_path: Path) -> None:
    lock, order, inside = tmp_path / "lock", [], threading.Event()

    def first() -> None:
        with system.exclusive(lock):
            inside.set()
            time.sleep(0.3)
            order.append("first out")

    thread = threading.Thread(target=first)
    thread.start()
    inside.wait(5)
    with system.exclusive(lock):
        order.append("second in")
    thread.join()
    assert order == ["first out", "second in"]


def test_firefox_keeps_its_profiles_where_the_system_wants_them() -> None:
    home = Path.home()
    if sys.platform == "win32":
        expected = {"native": (Path(os.environ["APPDATA"]) / "Mozilla" / "Firefox",)}
    elif sys.platform == "darwin":
        expected = {"native": (home / "Library" / "Application Support" / "Firefox",)}
    else:
        expected = {
            "native": (home / ".mozilla/firefox", home / ".config/mozilla/firefox"),
            "flatpak": (
                home / ".var/app/org.mozilla.firefox/.mozilla/firefox",
                home / ".var/app/org.mozilla.firefox/config/mozilla/firefox",
            ),
        }
    assert profile_roots() == expected


def test_an_absolute_xdg_folder_wins_on_every_system(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    assert system.data_dir() == tmp_path / "data" / "bookmark-doctor"
    assert system.config_dir() == tmp_path / "config" / "bookmark-doctor"


@pytest.mark.parametrize("value", ["", "relative/dir"])
def test_without_an_absolute_xdg_folder_the_system_decides(monkeypatch, value: str) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", value)
    monkeypatch.setenv("XDG_CONFIG_HOME", value)
    home = Path.home()
    if sys.platform == "win32":
        data = Path(os.environ["LOCALAPPDATA"]) / "bookmark-doctor"
        config = Path(os.environ["APPDATA"]) / "bookmark-doctor"
    elif sys.platform == "darwin":
        data = config = home / "Library" / "Application Support" / "bookmark-doctor"
    else:
        data, config = home / ".local/share/bookmark-doctor", home / ".config/bookmark-doctor"
    assert (system.data_dir(), system.config_dir()) == (data, config)


def test_firefox_is_the_first_program_found(monkeypatch, tmp_path: Path) -> None:
    present = tmp_path / "firefox"
    present.write_bytes(b"")
    monkeypatch.setattr(system, "_firefox_candidates", lambda: [tmp_path / "missing", present])
    assert system.firefox_executable() == str(present)


def test_without_a_known_place_firefox_is_looked_up_on_path(monkeypatch) -> None:
    monkeypatch.setattr(system, "_firefox_candidates", list)
    monkeypatch.setattr(system.shutil, "which", lambda name: f"/somewhere/{name}")
    assert system.firefox_executable() == "/somewhere/firefox"
    monkeypatch.setattr(system.shutil, "which", lambda name: None)
    assert system.firefox_executable() is None


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows refuses these characters")
@pytest.mark.parametrize("name", ["old: test?", 'a<b>c"d|e*f/g\\h'])
def test_on_windows_every_profile_name_makes_a_folder(tmp_path: Path, name: str) -> None:
    folder = tmp_path / f"{system.folder_name(name)}-0123456789ab"
    folder.mkdir()
    assert folder.parent == tmp_path


@pytest.mark.parametrize("name", ["default-release", "old: test?"] if sys.platform != "win32" else ["default-release"])
def test_a_name_the_system_allows_stays_as_it_is(name: str) -> None:
    assert system.folder_name(name) == name


def test_firefox_ignores_the_xdg_folders_for_its_profiles(monkeypatch, tmp_path: Path) -> None:
    for variable in ("XDG_DATA_HOME", "XDG_CONFIG_HOME"):
        monkeypatch.delenv(variable, raising=False)
    expected = profile_roots()
    for variable in ("XDG_DATA_HOME", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(variable, str(tmp_path))
    assert profile_roots() == expected


def test_a_read_only_uri_opens_the_file_and_refuses_writes(tmp_path: Path) -> None:
    path = tmp_path / ("a b#%.sqlite" if sys.platform == "win32" else "a b?#%.sqlite")  # Windows refuses "?"
    sqlite3.connect(path).close()
    conn = sqlite3.connect(system.read_only_uri(path), uri=True)
    try:
        assert conn.execute("PRAGMA database_list").fetchone()[2] == str(path)
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("CREATE TABLE t (x)")
    finally:
        conn.close()


def test_a_windows_drive_path_makes_a_uri_without_a_server() -> None:
    path = PureWindowsPath(r"C:\\Users\\x\\places #1.sqlite")
    assert system.read_only_uri(path) == "file:///C:/Users/x/places%20%231.sqlite?mode=ro"


def test_a_network_path_goes_into_the_path_part_of_the_uri() -> None:
    """SQLite refuses an authority such as file://server/... ("invalid uri authority")."""
    path = PureWindowsPath(r"\\server\share\a b.sqlite")
    assert system.read_only_uri(path) == "file:////server/share/a%20b.sqlite?mode=ro"


@pytest.mark.skipif(sys.platform != "win32", reason="a UNC path exists only on Windows")
def test_a_database_on_a_network_path_opens_on_windows(tmp_path: Path) -> None:
    drive, rest = tmp_path.drive, str(tmp_path)[len(tmp_path.drive):]
    share = Path(rf"\\localhost\{drive[0]}${rest}")
    if not share.exists():
        pytest.skip(f"the administrative share {share} is not reachable")
    sqlite3.connect(tmp_path / "x.sqlite").close()
    conn = sqlite3.connect(system.read_only_uri(share / "x.sqlite"), uri=True)
    try:
        assert conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    finally:
        conn.close()


def test_a_restart_runs_python_again_and_passes_its_exit_code_on() -> None:
    script = "from bookmark_doctor import system; system.restart(['-c', 'import sys; sys.exit(7)'])"
    done = subprocess.run([sys.executable, "-c", script], check=False, timeout=60)
    assert done.returncode == 7


def test_no_test_drops_every_patch_at_once() -> None:
    """Undoing every patch also drops the private folders; on 2026-12-11 that let a test write the user's settings."""
    undo_all = re.compile(r"\bmonkeypatch\s*\.\s*undo\s*\(")
    offenders = [p.name for p in Path(__file__).parent.glob("*.py") if undo_all.search(p.read_text(encoding="utf-8"))]
    assert offenders == []
