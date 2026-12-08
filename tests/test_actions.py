import asyncio
import fcntl
import os
from pathlib import Path

import pytest

from bookmark_doctor import actions
from bookmark_doctor.actions import apply_pending
from bookmark_doctor.checker import CheckResult, Status
from bookmark_doctor.profiles import Profile, firefox_running, hold_profile_lock
from bookmark_doctor.store import Change, Store


@pytest.fixture
def profile(places_path: Path, monkeypatch) -> Profile:
    monkeypatch.setenv("XDG_DATA_HOME", str(places_path.parent / "data"))
    return Profile("test", places_path.parent)


def test_apply_writes_changes_backs_up_and_clears_queue(db, profile) -> None:
    keep = db.bookmark("https://keep.example/", tags=("x",))
    drop = db.bookmark("https://drop.example/")
    bad = db.bookmark("https://bad.example/")
    store = Store.for_profile(profile)
    store.queue(Change(keep, "update", url="https://moved.example/", tags=("x", "neu")))
    store.queue(Change(drop, "delete"))
    store.queue(Change("vanished1234", "delete"))
    store.queue(Change(bad, "update", url="kein link"))
    db.conn.close()

    report = apply_pending(profile, store)

    assert sorted(report.applied) == sorted([keep, drop])
    assert report.gone == ["vanished1234"]
    assert len(report.invalid) == 1
    assert set(store.pending()) == {bad}
    assert list(Path(report.backup_dir).glob("places-*.sqlite"))
    import sqlite3

    from conftest import PlacesDB
    check = PlacesDB(sqlite3.connect(profile.places))
    assert check.tags_of("https://moved.example/") == {"x", "neu"}
    assert check.row(drop) is None


def test_apply_refuses_while_firefox_holds_the_lock(db, profile) -> None:
    db.bookmark("https://a.example/")
    store = Store.for_profile(profile)
    store.queue(Change("whatever", "delete"))
    fd = os.open(profile.path / ".parentlock", os.O_RDWR | os.O_CREAT)
    # Another process holds the lock; simulate with a child that keeps it.
    pid = os.fork()
    if pid == 0:
        fcntl.lockf(fd, fcntl.LOCK_EX)
        os.write(w_fd := os.open(profile.path / "ready", os.O_CREAT | os.O_WRONLY), b"1")
        os.close(w_fd)
        import time
        time.sleep(5)
        os._exit(0)
    try:
        import time
        while not (profile.path / "ready").exists():
            time.sleep(0.01)
        with pytest.raises(RuntimeError, match="Firefox is still running"):
            apply_pending(profile, store)
        assert set(store.pending()) == {"whatever"}
    finally:
        os.kill(pid, 9)
        os.waitpid(pid, 0)
        os.close(fd)


def fake_checker(status: Status) -> type:
    class Fake:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return None

        async def online(self) -> bool:
            return True

        async def check_many(self, urls, on_result=None):
            return [CheckResult(u, status, checked_at=1) for u in urls]

    return Fake


URLS = [f"https://h{i}.example/" for i in range(40)]


def test_a_recheck_of_links_that_are_all_dead_is_recorded(tmp_path: Path, monkeypatch) -> None:
    store = Store(tmp_path / "state.sqlite")
    monkeypatch.setattr(actions, "Checker", fake_checker(Status.DEAD))
    asyncio.run(actions.check_and_record(store, URLS))
    assert len(store.verdicts()) == 40


def test_a_run_where_most_links_fail_to_connect_is_discarded(tmp_path: Path, monkeypatch) -> None:
    store = Store(tmp_path / "state.sqlite")
    monkeypatch.setattr(actions, "Checker", fake_checker(Status.ERROR))
    with pytest.raises(RuntimeError):
        asyncio.run(actions.check_and_record(store, URLS))
    assert store.verdicts() == {}


def can_lock_from_another_process(profile: Profile) -> bool:
    read, write = os.pipe()
    pid = os.fork()
    if pid == 0:
        fd = os.open(profile.path / ".parentlock", os.O_RDWR)
        try:
            fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            os.write(write, b"1")
        except OSError:
            os.write(write, b"0")
        os._exit(0)
    os.waitpid(pid, 0)
    return os.read(read, 1) == b"1"


def test_asking_for_firefox_during_a_write_keeps_the_profile_locked(profile) -> None:
    with hold_profile_lock(profile):
        assert not firefox_running(profile)  # we hold the lock ourselves
        assert not can_lock_from_another_process(profile)


def test_a_second_write_in_the_same_process_is_refused(profile) -> None:
    with hold_profile_lock(profile):
        with pytest.raises(RuntimeError), hold_profile_lock(profile):
            pass
        assert not can_lock_from_another_process(profile)
    assert can_lock_from_another_process(profile)
