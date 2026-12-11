import asyncio
from pathlib import Path

import pytest
from conftest import held_elsewhere

from bookmark_doctor import actions, system
from bookmark_doctor.actions import apply_pending
from bookmark_doctor.checker import CheckResult, Status
from bookmark_doctor.profiles import Profile, firefox_running
from bookmark_doctor.store import Change, Store, state_folder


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
    assert Path(report.backup_dir) == state_folder(profile) / "backups"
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
    with held_elsewhere(profile.path / system.PROFILE_LOCK):
        assert firefox_running(profile)
        with pytest.raises(RuntimeError, match="Firefox is still running"):
            apply_pending(profile, store)
    assert set(store.pending()) == {"whatever"}
    assert not firefox_running(profile)


def fake_checker(status: Status, online: bool = True) -> type:
    class Fake:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return None

        async def online(self) -> bool:
            return online

        async def check_many(self, urls, on_result=None):
            return [CheckResult(u, status, checked_at=1) for u in urls]

    return Fake


URLS = [f"https://h{i}.example/" for i in range(40)]


def test_a_recheck_of_links_that_are_all_dead_is_recorded(tmp_path: Path) -> None:
    store = Store(tmp_path / "state.sqlite")
    asyncio.run(actions.check_and_record(store, URLS, open_checker=fake_checker(Status.DEAD)))
    assert len(store.verdicts()) == 40


def test_a_run_where_most_links_fail_to_connect_is_discarded(tmp_path: Path) -> None:
    store = Store(tmp_path / "state.sqlite")
    with pytest.raises(RuntimeError):
        asyncio.run(actions.check_and_record(store, URLS, open_checker=fake_checker(Status.ERROR)))
    assert store.verdicts() == {}


def test_an_offline_run_stops_before_any_link_and_records_nothing(tmp_path: Path) -> None:
    store = Store(tmp_path / "state.sqlite")
    with pytest.raises(RuntimeError, match="No internet connection"):
        asyncio.run(actions.check_and_record(store, URLS, open_checker=fake_checker(Status.OK, online=False)))
    assert store.verdicts() == {}


def test_a_short_run_whose_links_all_fail_is_recorded(tmp_path: Path) -> None:
    """Too few links to blame the network: a handful of broken links is an answer."""
    store = Store(tmp_path / "state.sqlite")
    asyncio.run(actions.check_and_record(store, URLS[:19], open_checker=fake_checker(Status.ERROR)))
    assert len(store.verdicts()) == 19


def test_a_plan_changed_while_the_write_runs_stays_planned(db, profile, monkeypatch) -> None:
    """Another program (a second TUI, the CLI) may plan for the same bookmark during the write."""
    from contextlib import contextmanager

    keep = db.bookmark("https://keep.example/", "Alt")
    db.conn.close()
    store = Store.for_profile(profile)
    store.queue(Change(keep, "update", title="Erst"))
    real = actions.open_for_write

    @contextmanager
    def meanwhile(profile, backup_dir):
        with real(profile, backup_dir) as writer:
            with Store.for_profile(profile) as other:
                other.queue(Change(keep, "update", title="Dann"))
            yield writer

    monkeypatch.setattr(actions, "open_for_write", meanwhile)
    report = apply_pending(profile, store)
    assert report.applied == [keep]
    assert store.pending() == {keep: Change(keep, "update", title="Dann")}
