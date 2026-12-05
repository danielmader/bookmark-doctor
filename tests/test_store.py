from pathlib import Path

from bookmark_doctor.checker import CheckResult, Status
from bookmark_doctor.places import Bookmark
from bookmark_doctor.review import CATEGORIES, build_rows, count
from bookmark_doctor.store import Change, Store

DAY = 24 * 3600
URL = "https://example.com/a"


def result(status: Status, at: float, url: str = URL) -> CheckResult:
    return CheckResult(url, status, checked_at=at)


def test_dead_is_confirmed_only_after_two_checks_a_day_apart(tmp_path: Path) -> None:
    store = Store(tmp_path / "s.sqlite")
    store.record([result(Status.DEAD, 1000)])
    assert not store.verdicts()[URL].confirmed
    store.record([result(Status.DEAD, 1000 + 3600)])
    assert not store.verdicts()[URL].confirmed
    store.record([result(Status.DEAD, 1000 + DAY)])
    verdict = store.verdicts()[URL]
    assert verdict.confirmed and verdict.streak == 3


def test_ok_breaks_the_streak(tmp_path: Path) -> None:
    store = Store(tmp_path / "s.sqlite")
    store.record([result(Status.DEAD, 0), result(Status.OK, DAY), result(Status.DEAD, 2 * DAY)])
    verdict = store.verdicts()[URL]
    assert verdict.streak == 1 and not verdict.confirmed


def test_pending_changes_persist(tmp_path: Path) -> None:
    path = tmp_path / "s.sqlite"
    Store(path).queue(Change("g1", "update", title="T", url=None, tags=("a", "b")))
    Store(path).queue(Change("g2", "delete"))
    pending = Store(path).pending()
    assert pending["g1"].tags == ("a", "b") and pending["g1"].url is None
    assert pending["g2"].action == "delete"
    store = Store(path)
    store.unqueue(["g1"])
    assert set(store.pending()) == {"g2"}


def test_ignore_toggle(tmp_path: Path) -> None:
    store = Store(tmp_path / "s.sqlite")
    store.set_ignored([URL], True)
    assert store.ignored() == {URL}
    store.set_ignored([URL], False)
    assert store.ignored() == set()


def bm(guid: str, url: str, tags: tuple[str, ...] = ("t",)) -> Bookmark:
    return Bookmark(guid, guid, url, "Menü", tags, None, 0)


def test_categories(tmp_path: Path) -> None:
    store = Store(tmp_path / "s.sqlite")
    store.record([
        result(Status.DEAD, 0, "https://dead/"),
        result(Status.BLOCKED, 0, "https://cf/"),
        result(Status.OK, 0, "https://ok/"),
        result(Status.DEAD, 0, "https://ignored/"),
    ])
    store.set_ignored(["https://ignored/"], True)
    marks = [
        bm("dead", "https://dead/"), bm("cf", "https://cf/"), bm("ok", "https://ok/"),
        bm("notag", "https://ok/", tags=()), bm("new", "https://new/"),
        bm("ign", "https://ignored/"),
    ]
    rows = build_rows(marks, store.verdicts(), store.ignored(), store.pending())
    members = {key: {r.bookmark.guid for r in rows if pred(r)} for key, _, pred in CATEGORIES}
    assert members["tot"] == {"dead"}
    assert members["botschutz"] == {"cf"}
    assert members["ohne-tag"] == {"notag"}
    assert members["doppelt"] == {"ok", "notag"}
    assert members["ungeprüft"] == {"new"}
    assert members["ignoriert"] == {"ign"}
    assert "ign" not in members["probleme"] and "dead" in members["probleme"]
    assert "notag" in members["probleme"] and "ok" in members["probleme"]  # duplicate
    assert count(rows)["alle"] == 6
