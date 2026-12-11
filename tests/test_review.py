import re
import unicodedata
from pathlib import Path

import pytest

from bookmark_doctor import actions, cli, i18n, settings
from bookmark_doctor.checker import CheckResult, Status
from bookmark_doctor.i18n import msg
from bookmark_doctor.places import Bookmark
from bookmark_doctor.review import (
    CATEGORIES,
    build_rows,
    category,
    count,
    edited,
    firefox_candidates,
    planned_tags,
    same_edit,
    summary_lines,
    unignores,
    urls_to_check,
    wants_firefox,
    web_page,
)
from bookmark_doctor.settings import Settings
from bookmark_doctor.store import Change, Store, Verdict


def bm(guid: str, url: str, tags: tuple[str, ...] = ("t",)) -> Bookmark:
    return Bookmark(guid, guid, url, "Menu", tags, None, 0)


def verdict(url: str, status: Status) -> Verdict:
    return Verdict(CheckResult(url, status, checked_at=1), 1, 1)


def mixed_rows():
    marks = [bm(s.name, f"https://{s.name.lower()}.example/") for s in Status]
    marks += [
        bm("new", "https://new.example/"), bm("ign", "https://ign.example/"),
        bm("notag", "https://ok.example/", tags=()),
    ]
    verdicts = {f"https://{s.name.lower()}.example/": verdict(f"https://{s.name.lower()}.example/", s) for s in Status}
    verdicts["https://ign.example/"] = verdict("https://ign.example/", Status.DEAD)
    pending = {"DEAD": Change("DEAD", "delete")}
    return build_rows(marks, verdicts, {"https://ign.example/"}, pending)


@pytest.mark.parametrize(
    ("streak", "since", "checked_at", "label"),
    [(1, 1, 1, "dead"), (2, 1, 3600, "dead 2×"), (2, 1, 1 + 20 * 3600, "dead ✔")],
)
def test_the_status_label_tells_a_confirmed_dead_link(streak: int, since: float, checked_at: float, label: str) -> None:
    url = "https://gone.example/"
    v = Verdict(CheckResult(url, Status.DEAD, checked_at=checked_at), streak, since)
    (row,) = build_rows([bm("g", url)], {url: v}, set(), {})
    assert row.status_label == label


def test_link_status_categories_split_all_bookmarks_without_overlap() -> None:
    rows = mixed_rows()
    status_cats = [c for c in CATEGORIES if c.group == "status"]
    for r in rows:
        assert sum(c.pred(r) for c in status_cats) == 1, r.bookmark.guid
    counts = count(rows)
    assert sum(counts[c.key] for c in status_cats) == counts["all"]


def test_ok_means_the_link_works_even_without_tag_or_twin() -> None:
    members = {r.bookmark.guid for r in mixed_rows() if next(c for c in CATEGORIES if c.key == "ok").pred(r)}
    assert members == {"OK", "notag"}


def test_skipped_links_have_their_own_category() -> None:
    members = {r.bookmark.guid for r in mixed_rows() if next(c for c in CATEGORIES if c.key == "skipped").pred(r)}
    assert members == {"SKIPPED"}


ENTRY = re.compile(r"^  (\S) (.+?) +(\d+)$")


def entries(lines: list[str]) -> list[tuple[str, str, int]]:
    """(symbol, name, count) of each category line of a summary."""
    return [(m[1], m[2], int(m[3])) for m in map(ENTRY.match, lines) if m]


def test_summary_lists_every_category_in_sidebar_order_with_symbol_and_count() -> None:
    rows = mixed_rows()
    counts = count(rows)
    assert entries(summary_lines(rows)) == [(c.symbol, c.label, counts[c.key]) for c in CATEGORIES]


def test_every_category_has_its_own_single_cell_symbol() -> None:
    symbols = [c.symbol for c in CATEGORIES]
    assert len(set(symbols)) == len(symbols)
    for sym in symbols:
        assert len(sym) == 1 and unicodedata.east_asian_width(sym) not in ("W", "F"), sym


def test_check_prints_the_same_summary_as_the_sidebar(db, places_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(places_path.parent / "data"))
    db.bookmark("https://a.example/", tags=("x",))
    db.bookmark("https://a.example/")
    db.bookmark("https://gone.example/", tags=("x",))
    db.conn.close()

    async def fake_check(store: Store, urls, on_result=None):
        results = [CheckResult(u, Status.DEAD if "gone" in u else Status.OK, checked_at=1) for u in urls]
        store.record(results)
        return results

    monkeypatch.setattr(actions, "check_and_record", fake_check)
    i18n.set_language("de")
    assert cli.main(["--lang", "de", "-p", str(places_path.parent), "check"]) == 0
    out = capsys.readouterr()
    assert "prüfe 2 Links (3 Lesezeichen)" in out.err
    found = {name: n for _, name, n in entries(out.out.splitlines())}
    assert (found["tot"], found["ok"], found["doppelt"]) == (1, 2, 2)
    assert found["ohne Tag"] == 0  # Firefox tags the URL, so the twin shares "x"
    assert list(found) == [c.label for c in CATEGORIES]


def test_tracked_urls_get_their_own_category_and_a_clean_suggestion() -> None:
    marks = [bm("trk", "https://a.example/p?utm_source=x&id=1"), bm("clean", "https://b.example/")]
    rows = build_rows(marks, {}, set(), {})
    tracker = next(c for c in CATEGORIES if c.key == "tracker")
    assert [r.bookmark.guid for r in rows if tracker.pred(r)] == ["trk"]
    assert rows[0].suggestion == "https://a.example/p?id=1"
    assert rows[1].suggestion is None
    assert rows[0] in [r for r in rows if next(c for c in CATEGORIES if c.key == "problems").pred(r)]


def test_a_move_suggestion_is_cleaned_of_trackers_too() -> None:
    url = "https://old.example/"
    v = Verdict(CheckResult(url, Status.REDIRECT, suggestion="https://new.example/?utm_medium=r", checked_at=1), 1, 1)
    (row,) = build_rows([bm("g", url)], {url: v}, set(), {})
    assert row.suggestion == "https://new.example/"


def test_allowed_parameters_are_not_trackers() -> None:
    prefs = Settings(allowed_params={"a.example": ["utm_source"]})
    (row,) = build_rows([bm("g", "https://a.example/?utm_source=x")], {}, set(), {}, prefs)
    assert not row.tracked and row.suggestion is None


def test_whitelisted_domains_count_as_ignored() -> None:
    prefs = Settings(skip_domains=["intra.example"])
    (row,) = build_rows([bm("g", "https://wiki.intra.example/")], {}, set(), {}, prefs)
    assert row.ignored and row.domain_skipped


def test_check_leaves_out_whitelisted_domains(db, places_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(places_path.parent / "data"))
    db.bookmark("https://a.example/", tags=("x",))
    db.bookmark("https://wiki.intra.example/", tags=("x",))
    db.conn.close()
    settings.save(Settings(skip_domains=["intra.example"]))
    checked = []

    async def fake_check(store: Store, urls, on_result=None):
        checked.extend(urls)
        return []

    monkeypatch.setattr(actions, "check_and_record", fake_check)
    cli.main(["-p", str(places_path.parent), "check"])
    assert checked == ["https://a.example/"]


def test_every_category_has_a_name_and_an_explanation() -> None:
    for c in CATEGORIES:
        assert f"cat.{c.key}" in i18n.TEXTS and f"help.cat.{c.key}" in i18n.TEXTS, c.key


def test_categories_command_explains_each_category(capsys) -> None:
    assert cli.main(["--lang", "de", "categories"]) == 0
    out = capsys.readouterr().out
    assert "Link-Status" in out
    for c in CATEGORIES:
        assert c.label in out and i18n.t(f"help.cat.{c.key}") in out, c.key


def test_parameters_allowed_on_the_old_host_survive_a_move_suggestion() -> None:
    url = "https://old.example/?ref_src=1"
    v = Verdict(CheckResult(url, Status.REDIRECT, suggestion="https://new.example/?utm_source=1", checked_at=1), 1, 1)
    prefs = Settings(allowed_params={"old.example": ["utm_source"]})
    (row,) = build_rows([bm("g", url)], {url: v}, set(), {}, prefs)
    assert row.suggestion == "https://new.example/?utm_source=1"


ASKED = (msg("note.search_probe", word="bookmarkdoctorprobe"),)


def test_a_search_bookmark_gets_no_move_suggestion_without_placeholder() -> None:
    url = "https://old.example/search?q=%s"
    result = CheckResult(url, Status.REDIRECT, ASKED, suggestion="https://new.example/search?q=x", checked_at=1)
    (row,) = build_rows([bm("g", url)], {url: Verdict(result, 1, 1)}, set(), {})
    assert row.verdict is not None
    assert row.suggestion is None  # taking it would break the keyword search


def test_a_moved_search_bookmark_is_offered_its_new_template() -> None:
    url = "https://old.example/search?q=%s"
    result = CheckResult(url, Status.REDIRECT, ASKED, suggestion="https://new.example/find?q=%s", checked_at=1)
    (row,) = build_rows([bm("g", url)], {url: Verdict(result, 1, 1)}, set(), {})
    assert row.suggestion == "https://new.example/find?q=%s"


@pytest.mark.parametrize("result", [
    CheckResult("https://old.example/search?q=%s", Status.SKIPPED, (msg("note.search_template"),), checked_at=1),
    CheckResult("https://old.example/search?q=%s", Status.REDIRECT, suggestion="https://new.example/?q=%s", checked_at=1),
])
def test_a_search_bookmark_checked_before_searches_were_asked_counts_as_unchecked(result: CheckResult) -> None:
    (row,) = build_rows([bm("g", result.url)], {result.url: Verdict(result, 1, 1)}, set(), {})
    assert (row.verdict, row.suggestion) == (None, None)
    assert category("unchecked").pred(row)


def test_a_search_bookmark_that_cannot_be_asked_keeps_its_skipped_verdict() -> None:
    url = "https://%s.example/"
    v = Verdict(CheckResult(url, Status.SKIPPED, (msg("note.search_template"),), checked_at=1), 1, 1)
    (row,) = build_rows([bm("g", url)], {url: v}, set(), {})
    assert row.status is Status.SKIPPED


def test_a_search_results_page_is_no_changed_topic() -> None:
    url = "https://example.com/search?q=%s"
    mark = Bookmark("s", "Widgetpro search", url, "Menu", ("t",), None, 0)
    v = Verdict(CheckResult(url, Status.OK, ASKED, checked_at=1, page_title="Results for bookmarkdoctorprobe"), 1, 1)
    (row,) = build_rows([mark], {url: v}, set(), {})
    assert not row.topic_changed  # the page shows the test word, not what the bookmark is about


def test_the_links_to_check_leave_out_ignored_ones_and_name_each_once() -> None:
    marks = [bm("a", "https://a.example/"), bm("twin", "https://a.example/"), bm("ign", "https://ign.example/")]
    rows = build_rows(marks, {}, {"https://ign.example/"}, {})
    assert urls_to_check(rows) == ["https://a.example/"]


def test_links_that_turn_programs_away_or_fail_go_to_firefox_with_their_titles() -> None:
    rows = mixed_rows()
    twin = bm("Example | Other name", "https://error.example/")
    rows += build_rows([twin], {twin.url: verdict(twin.url, Status.ERROR)}, set(), {})
    assert firefox_candidates(rows) == {
        "https://blocked.example/": ("BLOCKED",),
        "https://error.example/": ("ERROR", "Example | Other name"),
    }


def page(url: str, title: str, status: Status = Status.OK) -> Verdict:
    return Verdict(CheckResult(url, status, checked_at=1, page_title=title), 1, 1)


def topic_rows(ignored: frozenset[str] = frozenset()) -> dict[str, bool]:
    marks = [
        Bookmark("same", "Widgetpro | Shop", "https://same.example/", "Menu", ("t",), None, 0),
        Bookmark("other", "Widgetpro | Shop", "https://other.example/", "Menu", ("t",), None, 0),
        Bookmark("down", "Widgetpro | Shop", "https://down.example/", "Menu", ("t",), None, 0),
        Bookmark("unread", "Widgetpro | Shop", "https://unread.example/", "Menu", ("t",), None, 0),
    ]
    verdicts = {
        "https://same.example/": page("https://same.example/", "Widgetpro shoes and socks"),
        "https://other.example/": page("https://other.example/", "Online casino bonus offers"),
        "https://down.example/": page("https://down.example/", "Online casino bonus offers", Status.ERROR),
        "https://unread.example/": page("https://unread.example/", ""),
    }
    topic = next(c for c in CATEGORIES if c.key == "topic")
    problems = next(c for c in CATEGORIES if c.key == "problems")
    rows = build_rows(marks, verdicts, set(ignored), {})
    assert all(problems.pred(r) for r in rows if topic.pred(r))
    return {r.bookmark.guid: topic.pred(r) for r in rows}


def test_a_working_page_about_something_else_is_a_changed_topic() -> None:
    assert topic_rows() == {"same": False, "other": True, "down": False, "unread": False}


def test_an_ignored_link_is_no_changed_topic() -> None:
    assert not topic_rows(ignored=frozenset({"https://other.example/"}))["other"]


def test_an_address_python_cannot_split_still_makes_a_row() -> None:
    url = "http://[::1/x?utm_source=a"
    (row,) = build_rows([bm("b", url)], {}, set(), {}, Settings(skip_domains=["example.com"]))
    assert (row.ignored, row.tracker, row.suggestion) == (False, False, None)


def test_the_topic_rule_runs_once_per_row(monkeypatch) -> None:
    from bookmark_doctor import review

    calls = []
    monkeypatch.setattr(review, "topic_changed", lambda *args: calls.append(args) or True)
    url = "https://example.com/"
    v = Verdict(CheckResult(url, Status.OK, checked_at=1, page_title="Casino Slots"), 1, 1)
    (row,) = build_rows([bm("b", url)], {url: v}, set(), {})
    assert row.topic_changed and row.topic_changed and review.CATEGORIES[0].pred(row)
    assert len(calls) == 1


def test_every_care_category_counts_as_a_problem() -> None:
    from bookmark_doctor import review

    care = {c.key for c in review.CATEGORIES if c.group == "care"}
    assert care == {"topic", "tracker", "untagged", "duplicate"}
    url = "https://example.com/?utm_source=x"
    (row,) = build_rows([bm("b", url, tags=())], {}, set(), {})
    assert review.CATEGORIES[0].pred(row)


def test_the_firefox_key_is_offered_for_exactly_the_rows_it_checks() -> None:
    rows = mixed_rows()
    offered = {r.bookmark.url for r in rows if wants_firefox(r)}
    assert offered == set(firefox_candidates(rows)) == {"https://blocked.example/", "https://error.example/"}


def test_i_takes_back_only_when_every_row_is_ignored() -> None:
    rows = mixed_rows()
    ignored = [r for r in rows if r.ignored]
    assert ignored and unignores(ignored)
    assert not unignores(rows) and not unignores([])


def test_only_web_pages_go_into_a_batch_of_tabs() -> None:
    rows = build_rows(
        [bm("w", "https://example.com/"), bm("p", "http://example.com/"), bm("j", "javascript:void(0)"),
         bm("f", "file:///tmp/x.html"), bm("s", "https://example.com/?q=%s")],
        {}, set(), {},
    )
    assert [r.bookmark.guid for r in rows if web_page(r)] == ["w", "p", "s"]


def test_an_edit_plans_what_differs_from_the_bookmark() -> None:
    b = Bookmark("g", "Example ", "https://example.com/", "Menu", ("Work", "docs"), None, 0)
    assert edited(b, "Example ", " https://example.com/ ", ["docs", "Work"]) == Change("g", "update")
    assert edited(b, "Example", "https://example.com/", ["docs", "work"]) == Change(
        "g", "update", title="Example", tags=("docs", "work")
    )  # the title may lose its spaces on purpose; a tag in other case is another tag
    assert edited(b, "New title", "https://example.org/", ["docs"]) == Change(
        "g", "update", "New title", "https://example.org/", ("docs",)
    )


def test_tags_in_another_order_are_the_same_edit() -> None:
    assert same_edit(Change("g", "update", tags=("a", "b")), Change("g", "update", tags=("b", "a")))
    assert not same_edit(Change("g", "update", tags=("a",)), Change("g", "update", tags=("a", "b")))
    assert not same_edit(Change("g", "update", "T", tags=("a",)), Change("g", "update", tags=("a",)))


def test_the_tags_a_bookmark_will_have_count_a_planned_change() -> None:
    b = bm("g", "https://example.com/", tags=("a",))
    (plain,) = build_rows([b], {}, set(), {})
    (planned,) = build_rows([b], {}, set(), {"g": Change("g", "update", tags=("b",))})
    (title_only,) = build_rows([b], {}, set(), {"g": Change("g", "update", title="T")})
    assert (planned_tags(plain), planned_tags(planned), planned_tags(title_only)) == (("a",), ("b",), ("a",))
