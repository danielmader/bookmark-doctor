from pathlib import Path

from bookmark_doctor import actions, cli, i18n
from bookmark_doctor.checker import CheckResult, Status
from bookmark_doctor.places import Bookmark
from bookmark_doctor.review import CATEGORIES, build_rows, count, summary_lines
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


def test_summary_lists_every_category_in_sidebar_order_with_its_count() -> None:
    rows = mixed_rows()
    lines = summary_lines(rows)
    counts = count(rows)
    for c in CATEGORIES:
        assert any(line.strip() == f"{c.label}: {counts[c.key]}" for line in lines), c.key
    labels = [line.split(":")[0].strip() for line in lines if ":" in line]
    assert labels == [c.label for c in CATEGORIES]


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
    lines = out.out.splitlines()
    assert "tot: 1" in [x.strip() for x in lines]
    assert "ok: 2" in [x.strip() for x in lines]
    assert "doppelt: 2" in [x.strip() for x in lines]
    assert "ohne Tag: 0" in [x.strip() for x in lines]  # Firefox tags the URL, so the twin shares "x"
    assert [x.split(":")[0].strip() for x in lines if ":" in x] == [c.label for c in CATEGORIES]
