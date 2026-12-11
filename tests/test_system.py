import os
import sys
import threading
import time
from pathlib import Path

import pytest
from conftest import can_lock_from_another_process, held_elsewhere

from bookmark_doctor import system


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
    assert system.profile_roots() == expected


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


@pytest.mark.parametrize("name", ["work", "old: test?", 'a<b>c"d|e*f/g\\h', "trailing. "])
def test_every_profile_name_makes_a_folder(tmp_path: Path, name: str) -> None:
    folder = tmp_path / system.folder_name(name)
    folder.mkdir()
    assert folder.parent == tmp_path


def test_a_plain_profile_name_stays_as_it_is() -> None:
    assert system.folder_name("default-release") == "default-release"
