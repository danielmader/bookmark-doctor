import sqlite3
import sys

import pytest

from bookmark_doctor import i18n, places, placesfn
from bookmark_doctor.places import Bookmark, PlacesWriter, load_bookmarks
from bookmark_doctor.profiles import Profile

OLD, NEW = "https://old.example.com/page", "https://new.example.org/page"


def write(db, **ops) -> None:
    """Run one writer transaction; ops maps guid -> kwargs or None for delete."""
    writer = PlacesWriter(db.conn)
    for guid, change in ops.items():
        if change is None:
            writer.delete_bookmark(guid)
        else:
            writer.update_bookmark(guid, **change)
    writer.commit()


def test_load_bookmarks_reads_folder_tags_keyword(db) -> None:
    folder = db.folder("Werkzeuge")
    db.bookmark(OLD, "Alt", parent=folder, tags=("b", "a"), keyword="kw")
    db.bookmark("https://x.example/", "X", parent=3)
    marks = {b.url: b for b in load_bookmarks(db.conn)}
    assert set(marks) == {OLD, "https://x.example/"}
    old = marks[OLD]
    assert (old.title, old.folder, old.tags, old.keyword) == ("Alt", "Menu > Werkzeuge", ("a", "b"), "kw")
    assert marks["https://x.example/"].folder == "Toolbar"


def test_url_change_moves_tags_and_keyword(db) -> None:
    guid = db.bookmark(OLD, tags=("work", "docs"), keyword="kw")
    write(db, **{guid: {"url": NEW}})
    assert db.tags_of(NEW) == {"work", "docs"}
    assert db.tags_of(OLD) == set()
    assert db.keywords_of(NEW) == {"kw"}
    assert db.row(guid)["syncChangeCounter"] >= 1


def test_url_change_keeps_old_tags_while_old_url_still_bookmarked(db) -> None:
    guid = db.bookmark(OLD, tags=("work",))
    db.bookmark(OLD, "zweites Lesezeichen", parent=3)
    write(db, **{guid: {"url": NEW}})
    assert db.tags_of(OLD) == {"work"}
    assert db.tags_of(NEW) == {"work"}


def test_new_place_gets_hash_origin_and_foreign_count(db) -> None:
    guid = db.bookmark(OLD)
    write(db, **{guid: {"url": NEW}})
    place = db.conn.execute("SELECT * FROM moz_places WHERE url = ?", (NEW,)).fetchone()
    assert place["url_hash"] == placesfn.hash_url(NEW)
    assert place["rev_host"] == "gro.elpmaxe.wen."
    assert place["foreign_count"] == 1
    origin = db.conn.execute("SELECT * FROM moz_origins WHERE id = ?", (place["origin_id"],)).fetchone()
    assert (origin["prefix"], origin["host"]) == ("https://", "new.example.org")
    old = db.conn.execute("SELECT foreign_count FROM moz_places WHERE url = ?", (OLD,)).fetchone()
    assert old[0] == 0


def test_set_tags_adds_and_removes_and_drops_empty_tag_folder(db) -> None:
    guid = db.bookmark(OLD, tags=("alt",))
    write(db, **{guid: {"tags": ("neu", "Zwei")}})
    assert db.tags_of(OLD) == {"neu", "Zwei"}
    assert db.tag_folders() == {"neu", "Zwei"}
    assert db.row(guid)["syncChangeCounter"] >= 1


def test_tag_lookup_ignores_case(db) -> None:
    db.bookmark("https://a.example/", tags=("Linux",))
    guid = db.bookmark(OLD)
    write(db, **{guid: {"tags": ("linux",)}})
    # One folder, matched case-insensitively; tagURI renames it to the typed spelling.
    assert db.tag_folders() == {"linux"}
    assert db.tags_of(OLD) == {"linux"}
    assert db.tags_of("https://a.example/") == {"linux"}


def test_title_change(db) -> None:
    guid = db.bookmark(OLD, "alt")
    write(db, **{guid: {"title": "neu"}})
    assert db.row(guid)["title"] == "neu"
    assert db.row(guid)["syncChangeCounter"] == 1


def test_delete_writes_tombstone_and_cleans_up(db) -> None:
    folder = db.folder("F")
    first = db.bookmark("https://a.example/", parent=folder)
    guid = db.bookmark(OLD, parent=folder, tags=("only",), keyword="kw")
    last = db.bookmark("https://c.example/", parent=folder)
    write(db, **{guid: None})
    assert db.row(guid) is None
    assert guid in db.tombstones()
    assert db.tags_of(OLD) == set() and db.tag_folders() == set()
    assert db.keywords_of(OLD) == set()
    assert [db.row(first)["position"], db.row(last)["position"]] == [0, 1]
    parent = db.conn.execute("SELECT syncChangeCounter FROM moz_bookmarks WHERE id = ?", (folder,))
    assert parent.fetchone()[0] >= 1


def test_delete_of_unsynced_item_writes_no_tombstone(db) -> None:
    guid = db.bookmark(OLD)
    db.conn.execute("UPDATE moz_bookmarks SET syncStatus = 1 WHERE guid = ?", (guid,))
    db.conn.commit()
    write(db, **{guid: None})
    assert db.tombstones() == set()


def test_url_change_to_garbage_is_rejected_and_nothing_written(db) -> None:
    guid = db.bookmark(OLD, tags=("t",))
    writer = PlacesWriter(db.conn)
    with pytest.raises(ValueError):
        writer.update_bookmark(guid, url="kein link")
    writer.rollback()
    assert db.tags_of(OLD) == {"t"}


def test_unknown_guid_raises(db) -> None:
    writer = PlacesWriter(db.conn)
    with pytest.raises(LookupError):
        writer.delete_bookmark("doesnotexist")
    writer.rollback()


def test_verify_catches_broken_foreign_count(db) -> None:
    guid = db.bookmark(OLD)
    writer = PlacesWriter(db.conn)
    writer.update_bookmark(guid, title="x")
    db.conn.execute("UPDATE moz_places SET foreign_count = 7 WHERE url = ?", (OLD,))
    with pytest.raises(RuntimeError, match="foreign_count"):
        writer.commit()
    assert db.row(guid)["title"] == "t"


@pytest.mark.parametrize(
    ("damage", "problem"),
    [
        ("UPDATE moz_places SET url_hash = 0 WHERE url = :url", "url_hash"),
        ("UPDATE moz_places SET origin_id = NULL WHERE url = :url", "origin"),
    ],
)
def test_verify_catches_what_firefox_would_trip_over(db, damage: str, problem: str) -> None:
    guid = db.bookmark(OLD)
    writer = PlacesWriter(db.conn)
    writer.update_bookmark(guid, title="x")
    db.conn.execute(damage, {"url": OLD, "guid": guid})
    with pytest.raises(RuntimeError, match=problem):
        writer.commit()
    assert db.row(guid)["title"] == "t"  # rolled back


def test_verify_catches_a_gap_in_the_positions_of_a_folder_it_changed(db) -> None:
    gone, stays = db.bookmark(OLD), db.bookmark(NEW)
    writer = PlacesWriter(db.conn)
    writer.delete_bookmark(gone)
    db.conn.execute("UPDATE moz_bookmarks SET position = 5 WHERE guid = ?", (stays,))
    with pytest.raises(RuntimeError, match="positions"):
        writer.commit()
    assert db.row(gone) is not None  # rolled back


def test_a_failure_inside_the_write_rolls_everything_back(db, places_path, tmp_path) -> None:
    guid = db.bookmark(OLD)
    db.conn.close()
    with pytest.raises(KeyError), places.open_for_write(Profile("work", places_path.parent), tmp_path / "b") as writer:
        writer.update_bookmark(guid, title="x")
        raise KeyError("stop")
    conn = sqlite3.connect(places_path)
    assert conn.execute("SELECT title FROM moz_bookmarks WHERE guid = ?", (guid,)).fetchone() == ("t",)
    conn.close()


def test_backups_keep_the_newest_and_never_overwrite_one_another(places_path, tmp_path) -> None:
    profile = Profile("work", places_path.parent)
    made = [places.backup_places(profile, tmp_path / "b", keep=2) for _ in range(3)]  # within one second
    assert len(set(made)) == 3
    assert sorted((tmp_path / "b").iterdir()) == made[1:]


def test_bookmark_is_frozen_dataclass() -> None:
    b = Bookmark("g", "t", "u", "f", (), None, 0)
    with pytest.raises(AttributeError):
        b.title = "x"  # ty: ignore[invalid-assignment]  # the point of the test


@pytest.mark.parametrize("schema", [87, 90])
def test_writer_refuses_unverified_schema(db, schema: int) -> None:
    db.conn.execute(f"PRAGMA user_version = {schema}")
    with pytest.raises(RuntimeError, match="firefox_oracle"):
        PlacesWriter(db.conn)


@pytest.mark.parametrize("schema", [88, 89])  # Firefox 161, Firefox 162
def test_writer_accepts_every_verified_schema(db, schema: int) -> None:
    db.conn.execute(f"PRAGMA user_version = {schema}")
    PlacesWriter(db.conn).rollback()


# Cases from an independent review against Firefox's source (2026-12-05).


def test_delete_removes_tag_entries_of_case_variant_folders(db) -> None:
    guid = db.bookmark(OLD, tags=("Linux",))
    other = db.item(4, 2, title="linux")
    db.item(other, 1, OLD)
    db.conn.commit()
    write(db, **{guid: None})
    left = db.conn.execute(
        "SELECT count(*) FROM moz_bookmarks b JOIN moz_places p ON p.id = b.fk WHERE p.url = ?", (OLD,)
    ).fetchone()[0]
    assert left == 0
    assert db.tag_folders() == set()


def test_delete_with_untitled_tag_folder(db) -> None:
    guid = db.bookmark(OLD, tags=("a",))
    db.conn.execute("UPDATE moz_bookmarks SET title = NULL WHERE parent = 4")
    db.conn.commit()
    write(db, **{guid: None})
    assert db.tags_of(OLD) == set()


def test_tag_case_change_renames_tag_folder(db) -> None:
    other = db.bookmark("https://other.example/", tags=("linux",))
    guid = db.bookmark(OLD, tags=("linux",))
    write(db, **{guid: {"tags": ("Linux",)}})
    assert db.tag_folders() == {"Linux"}
    # TaggingService renames the folder; all bookmarks tagged with it change for Sync.
    assert db.row(other)["syncChangeCounter"] >= 1


def test_url_change_keeps_tag_folder(db) -> None:
    guid = db.bookmark(OLD, tags=("work",))
    before = db.conn.execute("SELECT guid FROM moz_bookmarks WHERE parent = 4").fetchone()[0]
    write(db, **{guid: {"url": NEW}})
    after = db.conn.execute("SELECT guid FROM moz_bookmarks WHERE parent = 4").fetchone()[0]
    assert before == after


def test_overlong_tag_is_rejected_before_any_write(db) -> None:
    guid = db.bookmark(OLD)
    writer = PlacesWriter(db.conn)
    with pytest.raises(ValueError):
        writer.update_bookmark(guid, title="neu", tags=("x" * 101,))
    writer.commit()
    assert db.row(guid)["title"] == "t"


def test_long_title_is_truncated_like_firefox(db) -> None:
    guid = db.bookmark(OLD)
    write(db, **{guid: {"title": "y" * 5000}})
    assert len(db.row(guid)["title"]) == 4096


def test_same_title_changes_nothing(db) -> None:
    guid = db.bookmark(OLD, "t")
    write(db, **{guid: {"title": "t"}})
    assert db.row(guid)["syncChangeCounter"] == 0
    assert db.row(guid)["lastModified"] == 1


def test_tags_only_change_leaves_bookmark_lastmodified(db) -> None:
    guid = db.bookmark(OLD)
    write(db, **{guid: {"tags": ("a",)}})
    assert db.row(guid)["lastModified"] == 1
    assert db.row(guid)["syncChangeCounter"] >= 1  # the tag still reaches Sync


def test_origin_flagged_for_recalc_when_tag_entry_sets_frecency(db) -> None:
    db.bookmark("https://new.example.org/other")
    guid = db.bookmark(OLD, tags=("t",))
    db.conn.execute("UPDATE moz_origins SET recalc_frecency = 0, recalc_alt_frecency = 0")
    db.conn.commit()
    write(db, **{guid: {"url": NEW}})
    flag = db.conn.execute("SELECT recalc_frecency FROM moz_origins WHERE host = 'new.example.org'")
    assert flag.fetchone()[0] == 1


def test_root_names_with_an_apostrophe_do_not_break_the_query(db, monkeypatch) -> None:
    from bookmark_doctor import i18n
    from bookmark_doctor.places import load_bookmarks

    db.bookmark("https://x.example/")
    monkeypatch.setitem(i18n.TEXTS["root.menu"], "en", "Signets de l'appareil")
    (mark,) = load_bookmarks(db.conn)
    assert mark.folder == "Signets de l'appareil"


def test_not_a_bookmark_is_reported_in_the_current_language(db) -> None:
    from bookmark_doctor.places import PlacesWriter

    folder = db.folder("F")
    guid = db.guid(folder)
    db.conn.commit()
    writer = PlacesWriter(db.conn)
    with pytest.raises(LookupError, match="is not a bookmark"):
        writer.update_bookmark(guid, title="x")


def test_a_bookmark_row_without_a_place_counts_as_gone(db) -> None:
    from bookmark_doctor.places import PlacesWriter

    guid = db.guid(db.item(2, 1))  # type 1 is a bookmark; Firefox never leaves fk empty
    db.conn.commit()
    writer = PlacesWriter(db.conn)
    with pytest.raises(LookupError, match="is not a bookmark"):
        writer.update_bookmark(guid, title="x")


def test_a_bookmark_row_without_a_place_can_still_be_deleted(db) -> None:
    from bookmark_doctor.places import PlacesWriter

    guid = db.guid(db.item(2, 1))
    db.conn.commit()
    writer = PlacesWriter(db.conn)
    writer.delete_bookmark(guid)
    assert db.row(guid) is None


def test_the_snapshot_error_follows_the_language(places_path) -> None:
    places_path.write_bytes(b"not a database")
    texts = []
    for lang in ("en", "de"):
        i18n.set_language(lang)
        with pytest.raises(RuntimeError) as failure, places.snapshot(Profile("work", places_path.parent), attempts=1):
            pass
        texts.append(str(failure.value))
    assert texts[0] != texts[1]


def test_a_snapshot_retry_does_not_reuse_the_wal_of_the_failed_attempt(tmp_path, monkeypatch) -> None:
    folder = tmp_path / "work"
    folder.mkdir()
    db, wal = folder / "places.sqlite", folder / "places.sqlite-wal"
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE t(x)")
    conn.commit()
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    checkpointed = db.read_bytes()
    conn.execute("PRAGMA wal_autocheckpoint=0")
    conn.execute("PRAGMA user_version=7")
    conn.commit()
    old_wal = wal.read_bytes()
    conn.close()
    db.write_bytes(b"not a database")  # the first attempt fails
    wal.write_bytes(old_wal)

    def firefox_checkpoints_meanwhile(_seconds) -> None:
        db.write_bytes(checkpointed)
        wal.unlink()

    monkeypatch.setattr(places.time, "sleep", firefox_checkpoints_meanwhile)
    with places.snapshot(Profile("work", folder), attempts=2) as snap:
        assert snap.execute("PRAGMA user_version").fetchone()[0] == 0


def test_backup_works_for_a_profile_path_with_uri_characters(places_path, tmp_path) -> None:
    odd = tmp_path / ("fx#1 a%20b" if sys.platform == "win32" else "fx#1?a%20b")  # Windows refuses "?"
    odd.mkdir()
    (odd / "places.sqlite").write_bytes(places_path.read_bytes())
    backup = places.backup_places(Profile("work", odd), tmp_path / "backups")
    conn = sqlite3.connect(backup)
    assert conn.execute("SELECT count(*) FROM moz_bookmarks").fetchone() == (6,)
    conn.close()
