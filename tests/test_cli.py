import os
import sys
import tomllib
from pathlib import Path

import pytest

from bookmark_doctor import cli, places, system


@pytest.mark.parametrize("command", [["check"], ["apply"], ["tui"], []])
def test_an_unknown_profile_is_a_message_not_a_traceback(command: list[str], capsys) -> None:
    assert cli.main(["-p", "no-such-profile-anywhere", *command]) == 2
    assert capsys.readouterr().err.strip()


def test_a_database_that_cannot_be_copied_is_a_message(places_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(places_path.parent / "data"))
    monkeypatch.setattr(places.time, "sleep", lambda _seconds: None)
    places_path.write_bytes(b"not a database")
    assert cli.main(["-p", str(places_path.parent), "check"]) == 2
    assert capsys.readouterr().err.strip()


def test_version_prints_the_number_of_the_package(capsys) -> None:
    project = tomllib.loads((Path(__file__).parent.parent / "pyproject.toml").read_text(encoding="utf-8"))
    with pytest.raises(SystemExit) as stop:
        cli.main(["--version"])
    assert stop.value.code == 0
    assert capsys.readouterr().out.strip() == f"bookmark-doctor {project['project']['version']}"


def test_a_busy_old_state_file_is_a_message(places_path: Path, monkeypatch, capsys) -> None:
    from bookmark_doctor import store

    def busy(profile):
        raise store.OldStateError("busy")

    monkeypatch.setenv("XDG_DATA_HOME", str(places_path.parent / "data"))
    monkeypatch.setattr(store, "ensure_state_folder", busy)
    assert cli.main(["-p", str(places_path.parent), "check"]) == 2
    assert capsys.readouterr().err.strip() == "busy"


def test_bookmarks_that_cannot_be_read_are_a_message(places_path: Path, monkeypatch, capsys) -> None:
    import sqlite3

    from bookmark_doctor import session

    def broken(_profile):
        raise sqlite3.DatabaseError("no such table: moz_bookmarks")

    monkeypatch.setattr(session, "snapshot", broken)
    assert cli.main(["-p", str(places_path.parent), "check"]) == 2
    assert "no such table" in capsys.readouterr().err


def test_apply_with_an_invalid_plan_writes_the_rest_and_ends_with_1(db, places_path: Path, capsys) -> None:
    from bookmark_doctor.profiles import Profile
    from bookmark_doctor.store import Change, Store

    good, bad = db.bookmark("https://good.example/"), db.bookmark("https://bad.example/")
    db.conn.close()
    with Store.for_profile(Profile(places_path.parent.name, places_path.parent)) as store:
        store.queue(Change(good, "delete"))
        store.queue(Change(bad, "update", url="kein link"))
    assert cli.main(["-p", str(places_path.parent), "apply"]) == 1
    with Store.for_profile(Profile(places_path.parent.name, places_path.parent)) as store:
        assert set(store.pending()) == {bad}


@pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0, reason="needs POSIX permissions that bind")
def test_a_lock_file_we_may_not_open_is_a_message(places_path: Path, tmp_path: Path, monkeypatch, capsys) -> None:
    root = tmp_path / "firefox"
    (root / "work").mkdir(parents=True)
    (root / "work" / "places.sqlite").write_bytes(places_path.read_bytes())
    (root / "profiles.ini").write_text("[Profile0]\nName=work\nIsRelative=1\nPath=work\n")
    lock = root / "work" / system.PROFILE_LOCK
    lock.touch()
    lock.chmod(0)
    monkeypatch.setattr(system, "profile_roots", lambda: {"native": [root]})
    try:
        assert cli.main(["profiles"]) == 2
    finally:
        lock.chmod(0o644)
    err = capsys.readouterr().err
    assert system.PROFILE_LOCK in err and "Traceback" not in err
