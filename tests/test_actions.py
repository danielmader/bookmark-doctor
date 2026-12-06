import fcntl
import os
from pathlib import Path

import pytest

from bookmark_doctor.actions import apply_pending
from bookmark_doctor.profiles import Profile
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
