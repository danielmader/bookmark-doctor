import sqlite3

import pytest

from bookmark_doctor import placesfn
from bookmark_doctor.places import Bookmark, PlacesWriter, load_bookmarks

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
    assert (old.title, old.folder, old.tags, old.keyword) == ("Alt", "Menü/Werkzeuge", ("a", "b"), "kw")
    assert marks["https://x.example/"].folder == "Symbolleiste"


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
    assert db.tag_folders() == {"Linux"}
    assert db.tags_of(OLD) == {"Linux"}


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


def test_bookmark_is_frozen_dataclass() -> None:
    b = Bookmark("g", "t", "u", "f", (), None, 0)
    with pytest.raises(AttributeError):
        b.title = "x"  # type: ignore[misc]


def test_writer_refuses_unverified_schema(db) -> None:
    db.conn.execute("PRAGMA user_version = 89")
    with pytest.raises(RuntimeError, match="firefox_oracle"):
        PlacesWriter(db.conn)
