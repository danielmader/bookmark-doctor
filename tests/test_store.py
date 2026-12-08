import sqlite3
from pathlib import Path

import pytest

from bookmark_doctor import i18n
from bookmark_doctor.checker import CheckResult, Status
from bookmark_doctor.i18n import msg
from bookmark_doctor.places import Bookmark
from bookmark_doctor.review import CATEGORIES, build_rows, count
from bookmark_doctor.store import Change, Store

DAY = 24 * 3600
URL = "https://example.com/a"
OTHER = "https://example.com/b"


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
    members = {c.key: {r.bookmark.guid for r in rows if c.pred(r)} for c in CATEGORIES}
    assert members["dead"] == {"dead"}
    assert members["blocked"] == {"cf"}
    assert members["untagged"] == {"notag"}
    assert members["duplicate"] == {"ok", "notag"}
    assert members["unchecked"] == {"new"}
    assert members["ignored"] == {"ign"}
    assert "ign" not in members["problems"] and "dead" in members["problems"]
    assert "notag" in members["problems"] and "ok" in members["problems"]  # duplicate
    assert count(rows)["all"] == 6


def test_check_details_are_shown_in_the_current_language(tmp_path: Path) -> None:
    store = Store(tmp_path / "s.sqlite")
    store.record([CheckResult(URL, Status.DEAD, (msg("note.no_domain", host="x.example"),), checked_at=1)])
    assert store.verdicts()[URL].result.detail == "domain does not exist (x.example)"
    i18n.set_language("de")
    assert store.verdicts()[URL].result.detail == "Domain existiert nicht (x.example)"


def test_old_state_files_keep_their_stored_detail(tmp_path: Path) -> None:
    path = tmp_path / "s.sqlite"
    old = sqlite3.connect(path)
    old.executescript(
        "CREATE TABLE checks (url TEXT NOT NULL, checked_at REAL NOT NULL, status TEXT NOT NULL,"
        " detail TEXT, http_status INTEGER, final_url TEXT, suggestion TEXT, elapsed REAL);"
    )
    old.execute("INSERT INTO checks VALUES (?, 1, 'tot', 'Domain existiert nicht (alt)', NULL, NULL, NULL, 0)", (URL,))
    old.commit()
    old.close()
    store = Store(path)
    assert store.verdicts()[URL].result.detail == "Domain existiert nicht (alt)"
    store.record([CheckResult(URL, Status.DEAD, (msg("note.http", code=404),), checked_at=2)])
    assert store.verdicts()[URL].result.detail == "HTTP 404"


def test_a_state_file_of_version_1_0_keeps_the_page_names_of_new_checks(tmp_path: Path) -> None:
    path = tmp_path / "s.sqlite"
    old = sqlite3.connect(path)
    old.executescript(
        "CREATE TABLE checks (url TEXT NOT NULL, checked_at REAL NOT NULL, status TEXT NOT NULL,"
        " detail TEXT, http_status INTEGER, final_url TEXT, suggestion TEXT, elapsed REAL, notes TEXT);"
    )
    old.execute("INSERT INTO checks VALUES (?, 1, 'ok', '', 200, NULL, NULL, 0, '[]')", (URL,))
    old.execute("INSERT INTO checks VALUES (?, 1, 'ok', '', 200, NULL, NULL, 0, '[]')", (OTHER,))
    old.commit()
    old.close()
    with Store(path) as store:
        before = store.verdicts()[URL].result
        assert (before.page_title, before.site_name) == ("", "")
        assert not build_rows([bm("g", URL)], store.verdicts(), set(), {})[0].topic_changed
        store.record([CheckResult(OTHER, Status.OK, checked_at=2, page_title="Widgets | Shop", site_name="Example")])
    with Store(path) as store:
        latest = store.verdicts()[OTHER].result
    assert (latest.page_title, latest.site_name) == ("Widgets | Shop", "Example")


def test_history_lists_status_newest_first(tmp_path: Path) -> None:
    store = Store(tmp_path / "s.sqlite")
    store.record([result(Status.DEAD, 1), result(Status.OK, 2)])
    assert store.history(URL) == [(2, Status.OK), (1, Status.DEAD)]


def test_labels_follow_the_language(tmp_path: Path) -> None:
    store = Store(tmp_path / "s.sqlite")
    store.record([result(Status.DEAD, 0)])
    store.set_ignored([URL], True)
    (row,) = build_rows([bm("g", URL)], store.verdicts(), store.ignored(), {"g": Change("g", "update", url="x")})
    assert (row.status_label, row.change_label) == ("dead (ignored)", "change: URL")
    i18n.set_language("de")
    assert (row.status_label, row.change_label) == ("tot (ignoriert)", "ändern: URL")
    assert [c.label for c in CATEGORIES][:2] == ["Probleme", "vorgemerkt"]


def test_unreadable_notes_fall_back_to_the_stored_text(tmp_path: Path) -> None:
    store = Store(tmp_path / "s.sqlite")
    store.record([CheckResult(URL, Status.DEAD, (msg("note.http", code=404),), checked_at=1)])
    store.conn.execute("UPDATE checks SET notes = '[[\"note.renamed\", {}]]'")
    store.conn.commit()
    assert store.verdicts()[URL].result.detail == "HTTP 404"


def test_new_checks_keep_a_readable_detail_for_older_versions(tmp_path: Path) -> None:
    store = Store(tmp_path / "s.sqlite")
    store.record([CheckResult(URL, Status.DEAD, (msg("note.http", code=404),), checked_at=1)])
    assert store.conn.execute("SELECT detail FROM checks").fetchone()[0] == "HTTP 404"


def test_restore_puts_back_ignored_links_and_planned_changes(tmp_path: Path) -> None:
    store = Store(tmp_path / "s.sqlite")
    store.set_ignored([URL], True)
    store.queue(Change("g1", "update", tags=("a",)))
    ignored, pending = store.ignored(), store.pending()
    store.set_ignored([URL], False)
    store.set_ignored(["https://example.com/b"], True)
    store.unqueue(["g1"])
    store.queue(Change("g2", "delete"))
    store.restore(ignored, pending)
    assert store.ignored() == {URL}
    assert store.pending() == {"g1": Change("g1", "update", tags=("a",))}


def test_a_store_left_by_its_with_block_is_closed(tmp_path: Path) -> None:
    with Store(tmp_path / "s.sqlite") as store:
        store.queue(Change("g1", "delete"))
    with pytest.raises(sqlite3.ProgrammingError):
        store.pending()
    assert set(Store(tmp_path / "s.sqlite").pending()) == {"g1"}
