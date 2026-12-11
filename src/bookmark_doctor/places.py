# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.

"""Read bookmarks from places.sqlite, and change them the way Firefox itself would.

The write side mirrors Firefox's own code paths (mozilla-firefox/firefox,
toolkit/components/places): Bookmarks.sys.mjs (updateBookmark, removeBookmarks,
insertBookmark, setAncestorsLastModified, insertTombstones),
PlacesTransactions.sys.mjs (EditUrl: tags move to the new URL),
TaggingService.sys.mjs (tagURI, untagURI, empty tag folders go away) and
PlacesUtils.sys.mjs (maybeInsertPlace, keywords.reassign). Sync bookkeeping
(syncChangeCounter, moz_bookmarks_deleted) follows the same code, so Firefox
Sync uploads the changes instead of undoing them.
"""

import shutil
import sqlite3
import tempfile
import time
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from bookmark_doctor import placesfn, system
from bookmark_doctor.i18n import t
from bookmark_doctor.profiles import Profile, hold_profile_lock

# Places schemas (PRAGMA user_version) that scripts/firefox_oracle.py has passed on.
VERIFIED_SCHEMAS = frozenset({88, 89})  # Firefox 161, Firefox 162
TYPE_BOOKMARK, TYPE_FOLDER, TYPE_SEPARATOR = 1, 2, 3
MAX_TAG_LENGTH = 100  # Bookmarks.sys.mjs
DB_TITLE_LENGTH_MAX = 4096  # PlacesUtils.sys.mjs
SYNC_NEW, SYNC_NORMAL = 1, 2
ROOT_NAMES = {  # guid → text key of the folder name shown for it
    "menu________": "root.menu",
    "toolbar_____": "root.toolbar",
    "unfiled_____": "root.unfiled",
    "mobile______": "root.mobile",
    "tags________": "root.tags",
}
_TAG_SEP = "\x1f"


@dataclass(frozen=True)
class Bookmark:
    guid: str
    title: str
    url: str
    folder: str
    tags: tuple[str, ...]
    keyword: str | None
    date_added: int  # PRTime, microseconds since the epoch


# --- reading ----------------------------------------------------------------


@contextmanager
def snapshot(profile: Profile, attempts: int = 3) -> Generator[sqlite3.Connection]:
    """A private copy of places.sqlite (with its WAL); safe while Firefox runs."""
    with tempfile.TemporaryDirectory(prefix="bookmark-doctor-") as tmp:
        for attempt in range(attempts):
            for suffix in ("", "-wal"):
                src = profile.path / f"places.sqlite{suffix}"
                if src.exists():
                    shutil.copyfile(src, Path(tmp) / src.name)
            conn = sqlite3.connect(Path(tmp) / "places.sqlite")
            try:
                if conn.execute("PRAGMA quick_check").fetchone()[0] == "ok":
                    break
            except sqlite3.DatabaseError:
                pass
            conn.close()
            if attempt == attempts - 1:
                raise RuntimeError(t("err.snapshot"))
            time.sleep(1)
        try:
            yield conn
        finally:
            conn.close()


def load_bookmarks(conn: sqlite3.Connection) -> list[Bookmark]:
    names = " ".join("WHEN ? THEN ?" for _ in ROOT_NAMES)
    name_params = [v for g, key in ROOT_NAMES.items() for v in (g, t(key))]
    rows = conn.execute(
        f"""
        WITH RECURSIVE folders(id, path) AS (
          SELECT id, CASE guid {names} ELSE IFNULL(title, '') END
          FROM moz_bookmarks WHERE parent = (SELECT id FROM moz_bookmarks WHERE guid = 'root________')
          UNION ALL
          SELECT b.id, f.path || ' > ' || IFNULL(b.title, '')
          FROM moz_bookmarks b JOIN folders f ON b.parent = f.id WHERE b.type = {TYPE_FOLDER}
        ),
        tags_root(id) AS (SELECT id FROM moz_bookmarks WHERE guid = 'tags________')
        SELECT b.guid, IFNULL(b.title, ''), p.url, f.path,
          (SELECT group_concat(t.title, char(31)) FROM moz_bookmarks e
             JOIN moz_bookmarks t ON t.id = e.parent
             WHERE e.fk = b.fk AND t.parent = (SELECT id FROM tags_root)),
          (SELECT keyword FROM moz_keywords WHERE place_id = b.fk ORDER BY keyword LIMIT 1),
          IFNULL(b.dateAdded, 0)
        FROM moz_bookmarks b
        JOIN moz_places p ON p.id = b.fk
        JOIN folders f ON f.id = b.parent
        JOIN moz_bookmarks parent ON parent.id = b.parent
        WHERE b.type = {TYPE_BOOKMARK}
          AND b.parent <> (SELECT id FROM tags_root)
          AND parent.parent <> (SELECT id FROM tags_root)
        ORDER BY f.path, b.position
        """,
        name_params,
    ).fetchall()
    return [
        Bookmark(
            guid, title, url, folder,
            tuple(sorted(tags.split(_TAG_SEP), key=str.lower)) if tags else (),
            keyword, added,
        )
        for guid, title, url, folder, tags, keyword, added in rows
    ]


# --- writing ----------------------------------------------------------------

# Firefox creates these TEMP triggers on its own connection only
# (toolkit/components/places/nsPlacesTriggers.h); copied verbatim.
_IS_PLACE_QUERY = "url_hash BETWEEN hash('place', 'prefix_lo') AND hash('place', 'prefix_hi')"
_TRIGGERS = [
    """CREATE TEMP TRIGGER moz_places_afterinsert_trigger
    AFTER INSERT ON moz_places FOR EACH ROW BEGIN
      SELECT store_last_inserted_id('moz_places', NEW.id);
      INSERT INTO moz_origins (prefix, host, frecency, recalc_frecency, recalc_alt_frecency)
      VALUES (get_prefix(NEW.url), get_host_and_port(NEW.url), NEW.frecency, 1, 1)
      ON CONFLICT(host, prefix) DO UPDATE SET recalc_frecency = 1, recalc_alt_frecency = 1
        WHERE EXCLUDED.recalc_frecency = 0 OR EXCLUDED.recalc_alt_frecency = 0;
      UPDATE moz_places SET origin_id = (
        SELECT id FROM moz_origins
        WHERE prefix = get_prefix(NEW.url) AND host = get_host_and_port(NEW.url))
      WHERE id = NEW.id;
    END""",
    """CREATE TEMP TRIGGER moz_places_afterupdate_frecency_trigger
    AFTER UPDATE OF frecency ON moz_places FOR EACH ROW BEGIN
      UPDATE moz_places SET recalc_frecency = 0 WHERE id = NEW.id;
      UPDATE moz_origins SET recalc_frecency = 1, recalc_alt_frecency = 1 WHERE id = NEW.origin_id;
    END""",
    f"""CREATE TEMP TRIGGER moz_bookmarks_foreign_count_afterdelete_trigger
    AFTER DELETE ON moz_bookmarks FOR EACH ROW BEGIN
      UPDATE moz_places SET foreign_count = foreign_count - 1,
        recalc_frecency = NOT {_IS_PLACE_QUERY}, recalc_alt_frecency = NOT {_IS_PLACE_QUERY}
      WHERE id = OLD.fk;
    END""",
    f"""CREATE TEMP TRIGGER moz_bookmarks_foreign_count_afterinsert_trigger
    AFTER INSERT ON moz_bookmarks FOR EACH ROW BEGIN
      SELECT store_last_inserted_id('moz_bookmarks', NEW.id);
      SELECT note_sync_change() WHERE NEW.syncChangeCounter > 0;
      UPDATE moz_places SET frecency = (CASE WHEN {_IS_PLACE_QUERY} THEN 0 ELSE 1 END)
      WHERE frecency = -1 AND id = NEW.fk;
      UPDATE moz_places SET foreign_count = foreign_count + 1, hidden = {_IS_PLACE_QUERY},
        recalc_frecency = NOT {_IS_PLACE_QUERY}, recalc_alt_frecency = NOT {_IS_PLACE_QUERY}
      WHERE id = NEW.fk;
    END""",
    f"""CREATE TEMP TRIGGER moz_bookmarks_foreign_count_afterupdate_trigger
    AFTER UPDATE OF fk, syncChangeCounter ON moz_bookmarks FOR EACH ROW BEGIN
      SELECT note_sync_change() WHERE NEW.syncChangeCounter <> OLD.syncChangeCounter;
      UPDATE moz_places SET foreign_count = foreign_count + 1, hidden = {_IS_PLACE_QUERY},
        recalc_frecency = NOT {_IS_PLACE_QUERY}, recalc_alt_frecency = NOT {_IS_PLACE_QUERY}
      WHERE OLD.fk <> NEW.fk AND id = NEW.fk;
      UPDATE moz_places SET foreign_count = foreign_count - 1,
        recalc_frecency = NOT {_IS_PLACE_QUERY}, recalc_alt_frecency = NOT {_IS_PLACE_QUERY}
      WHERE OLD.fk <> NEW.fk AND id = OLD.fk;
    END""",
    """CREATE TEMP TRIGGER moz_keywords_foreign_count_afterdelete_trigger
    AFTER DELETE ON moz_keywords FOR EACH ROW BEGIN
      UPDATE moz_places SET foreign_count = foreign_count - 1 WHERE id = OLD.place_id;
    END""",
    """CREATE TEMP TRIGGER moz_keywords_foreign_count_afterinsert_trigger
    AFTER INSERT ON moz_keywords FOR EACH ROW BEGIN
      UPDATE moz_places SET foreign_count = foreign_count + 1 WHERE id = NEW.place_id;
    END""",
    """CREATE TEMP TRIGGER moz_keywords_foreign_count_afterupdate_trigger
    AFTER UPDATE OF place_id ON moz_keywords FOR EACH ROW BEGIN
      UPDATE moz_places SET foreign_count = foreign_count + 1 WHERE id = NEW.place_id;
      UPDATE moz_places SET foreign_count = foreign_count - 1 WHERE id = OLD.place_id;
    END""",
]


def _install_firefox_functions(conn: sqlite3.Connection) -> None:
    conn.create_function("hash", 1, placesfn.hash_url, deterministic=True)
    conn.create_function("hash", 2, placesfn.hash_url, deterministic=True)
    conn.create_function("get_prefix", 1, placesfn.get_prefix, deterministic=True)
    conn.create_function("get_host_and_port", 1, placesfn.get_host_and_port, deterministic=True)
    conn.create_function("generate_guid", 0, placesfn.make_guid)
    # Firefox uses these for in-memory notifications only.
    conn.create_function("store_last_inserted_id", 2, lambda table, row_id: None)
    conn.create_function("note_sync_change", 0, lambda: None)
    for sql in _TRIGGERS:
        conn.execute(sql)


@dataclass
class _Item:
    id: int
    guid: str
    type: int
    fk: int | None
    parent: int
    position: int
    sync_status: int
    url: str | None
    grandparent: int | None


class PlacesWriter:
    """One write transaction on places.sqlite. Firefox must not run meanwhile."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        schema = conn.execute("PRAGMA user_version").fetchone()[0]
        if schema not in VERIFIED_SCHEMAS:
            verified = ", ".join(map(str, sorted(VERIFIED_SCHEMAS)))
            raise RuntimeError(t("err.schema", schema=schema, verified=verified))
        self.conn = conn
        self.now = int(time.time() * 1_000_000)
        _install_firefox_functions(conn)
        conn.execute("BEGIN IMMEDIATE")
        self.tags_root = self._one("SELECT id FROM moz_bookmarks WHERE guid = 'tags________'")
        self._places: set[int] = set()
        self._parents: set[int] = set()

    # -- public operations --

    def update_bookmark(
        self, guid: str, *, title: str | None = None, url: str | None = None,
        tags: tuple[str, ...] | list[str] | None = None,
    ) -> None:
        item = self._bookmark(guid)
        fk, old_url = item.fk, item.url
        if fk is None or old_url is None:  # a damaged row: no URL to change
            raise LookupError(t("err.not_a_bookmark", guid=repr(guid)))
        self._places.add(fk)
        # Validate everything before the first write.
        new_url = placesfn.normalize_url(url) if url is not None else old_url
        wanted_tags = _clean_tags(tags) if tags is not None else None
        if title is not None:
            title = title[:DB_TITLE_LENGTH_MAX]
            current = self._one("SELECT IFNULL(title, '') FROM moz_bookmarks WHERE id = ?", (item.id,))
            if title == current:
                title = None  # Bookmarks.update drops unchanged properties
        sets = []
        if title is not None:
            sets.append("title = NULLIF(:title, '')")
        if new_url != old_url:
            self._maybe_insert_place(new_url)
            sets.append("fk = (SELECT id FROM moz_places WHERE url_hash = hash(:url) AND url = :url)")
        original_tags = self._tags_for(old_url)
        if sets:
            sets += ["lastModified = :now", "syncChangeCounter = syncChangeCounter + 1"]
            self.conn.execute(
                f"UPDATE moz_bookmarks SET {', '.join(sets)} WHERE id = :id",
                {"now": self.now, "title": title, "url": new_url, "id": item.id},
            )
        if new_url != old_url:
            self._places.add(self._place_id(new_url))
            self._reassign_keywords(fk, self._place_id(new_url))
            if original_tags:
                # EditUrl untags first, but Firefox drops empty tag folders later
                # (dispatched), so the folders survive; tagging first keeps them too.
                self._tag(new_url, original_tags)
                if not self._is_bookmarked(fk):
                    self._untag(old_url, original_tags)
        if wanted_tags is not None:
            self._set_tags(new_url, wanted_tags)

    def delete_bookmark(self, guid: str) -> None:
        self._remove(self._bookmark(guid))

    def commit(self) -> None:
        problems = self.verify()
        if problems:
            self.conn.rollback()
            raise RuntimeError(t("err.consistency", problems="; ".join(problems)))
        self.conn.commit()

    def rollback(self) -> None:
        self.conn.rollback()

    def verify(self) -> list[str]:
        """Check the rows this transaction touched against Firefox's invariants."""
        problems = []
        for place_id in sorted(self._places):
            row = self.conn.execute(
                """SELECT url, url_hash, origin_id, foreign_count,
                     (SELECT count(*) FROM moz_bookmarks WHERE fk = p.id)
                     + (SELECT count(*) FROM moz_keywords WHERE place_id = p.id)
                   FROM moz_places p WHERE id = ?""",
                (place_id,),
            ).fetchone()
            if row is None:
                continue
            url, url_hash, origin_id, foreign_count, expected = row
            if foreign_count != expected:
                problems.append(t("err.foreign_count", found=foreign_count, expected=expected, url=url))
            if url_hash != placesfn.hash_url(url):
                problems.append(t("err.url_hash", url=url))
            if origin_id is None:
                problems.append(t("err.origin", url=url))
        for parent in sorted(self._parents):
            positions = [
                r[0] for r in self.conn.execute(
                    "SELECT position FROM moz_bookmarks WHERE parent = ? ORDER BY position", (parent,)
                )
            ]
            if positions != list(range(len(positions))):
                problems.append(t("err.positions", parent=parent))
        if self.conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            problems.append(t("err.quick_check"))
        return problems

    # -- Firefox internals --

    def _one(self, sql: str, params: tuple | dict = ()) -> int:
        row = self.conn.execute(sql, params).fetchone()
        if row is None:
            raise LookupError(sql)
        return row[0]

    def _item(self, where: str, value: object) -> _Item:
        row = self.conn.execute(
            f"""SELECT b.id, b.guid, b.type, b.fk, b.parent, b.position, b.syncStatus, p.url,
                  (SELECT parent FROM moz_bookmarks WHERE id = b.parent)
                FROM moz_bookmarks b LEFT JOIN moz_places p ON p.id = b.fk WHERE b.{where} = ?""",
            (value,),
        ).fetchone()
        if row is None:
            raise LookupError(t("err.bookmark_not_found", guid=repr(value)))
        return _Item(*row)

    def _bookmark(self, guid: str) -> _Item:
        item = self._item("guid", guid)
        if item.type != TYPE_BOOKMARK or self.tags_root in (item.parent, item.grandparent):
            raise LookupError(t("err.not_a_bookmark", guid=repr(guid)))
        return item

    def _place_id(self, url: str) -> int:
        return self._one("SELECT id FROM moz_places WHERE url_hash = hash(?1) AND url = ?1", (url,))

    def _maybe_insert_place(self, url: str) -> None:
        # PlacesUtils.maybeInsertPlace
        self.conn.execute(
            """INSERT OR IGNORE INTO moz_places (url, url_hash, rev_host, hidden, frecency, guid)
               VALUES (:url, hash(:url), :rev_host,
                 (CASE WHEN :url BETWEEN 'place:' AND 'place:' || X'FFFF' THEN 1 ELSE 0 END),
                 :frecency,
                 IFNULL((SELECT guid FROM moz_places WHERE url_hash = hash(:url) AND url = :url),
                        generate_guid()))""",
            {
                "url": url,
                "rev_host": placesfn.reversed_host(url),
                "frecency": 0 if url.startswith("place:") else -1,
            },
        )

    def _is_bookmarked(self, place_id: int | None) -> bool:
        """True if a real bookmark (not a tag entry) still points at the page."""
        row = self.conn.execute(
            """SELECT 1 FROM moz_bookmarks b JOIN moz_bookmarks parent ON parent.id = b.parent
               WHERE b.fk = ? AND b.parent <> ? AND parent.parent <> ? LIMIT 1""",
            (place_id, self.tags_root, self.tags_root),
        ).fetchone()
        return row is not None

    def _set_ancestors_last_modified(self, folder_id: int) -> None:
        self.conn.execute(
            """WITH RECURSIVE ancestors(aid) AS (
                 SELECT ? UNION ALL
                 SELECT parent FROM moz_bookmarks JOIN ancestors ON id = aid WHERE type = ?)
               UPDATE moz_bookmarks SET lastModified = ? WHERE id IN ancestors""",
            (folder_id, TYPE_FOLDER, self.now),
        )
        self.conn.execute(
            "UPDATE moz_bookmarks SET syncChangeCounter = syncChangeCounter + 1 WHERE id = ?",
            (folder_id,),
        )

    def _bump_separators(self, parent: int, start: int) -> None:
        self.conn.execute(
            """UPDATE moz_bookmarks SET syncChangeCounter = syncChangeCounter + 1
               WHERE parent = ? AND position >= ? AND type = ?""",
            (parent, start, TYPE_SEPARATOR),
        )

    def _bump_bookmarks_with_url(self, url: str) -> None:
        self.conn.execute(
            """UPDATE moz_bookmarks SET syncChangeCounter = syncChangeCounter + 1
               WHERE type = ? AND fk = (SELECT id FROM moz_places WHERE url_hash = hash(?2) AND url = ?2)""",
            (TYPE_BOOKMARK, url),
        )

    def _insert(self, parent: int, type_: int, url: str | None = None, title: str | None = None) -> int:
        # Bookmarks.sys.mjs insertBookmark, appending at the end of the folder.
        if url is not None:
            self._maybe_insert_place(url)
            self._places.add(self._place_id(url))
        cur = self.conn.execute(
            """INSERT INTO moz_bookmarks (fk, type, parent, position, title, dateAdded,
                 lastModified, guid, syncChangeCounter, syncStatus)
               VALUES (CASE WHEN :url ISNULL THEN NULL
                         ELSE (SELECT id FROM moz_places WHERE url_hash = hash(:url) AND url = :url) END,
                       :type, :parent, (SELECT count(*) FROM moz_bookmarks WHERE parent = :parent),
                       NULLIF(:title, ''), :now, :now, :guid, 1, :status)""",
            {"url": url, "type": type_, "parent": parent, "title": title, "now": self.now,
             "guid": placesfn.make_guid(), "status": SYNC_NEW},
        )
        item_id = cur.lastrowid
        assert item_id is not None  # set by every INSERT
        self._parents.add(parent)
        position = self._one("SELECT position FROM moz_bookmarks WHERE id = ?", (item_id,))
        self._bump_separators(parent, position + 1)
        grandparent = self._one("SELECT parent FROM moz_bookmarks WHERE id = ?", (parent,))
        if url is not None and grandparent == self.tags_root:
            self._bump_bookmarks_with_url(url)
        self._set_ancestors_last_modified(parent)
        return item_id

    def _remove(self, item: _Item) -> None:
        # Bookmarks.sys.mjs removeBookmarks for one item (folders only when empty).
        if item.type == TYPE_FOLDER and self.conn.execute(
            "SELECT 1 FROM moz_bookmarks WHERE parent = ?", (item.id,)
        ).fetchone():
            raise ValueError(t("err.folder_not_empty"))
        if item.fk is not None:
            self._places.add(item.fk)
        self.conn.execute("DELETE FROM moz_bookmarks WHERE id = ?", (item.id,))
        self.conn.execute(
            """WITH positions(id, pos, seq) AS (
                 SELECT id, position, (row_number() OVER (ORDER BY position)) - 1
                 FROM moz_bookmarks WHERE parent = :parent)
               UPDATE moz_bookmarks
               SET position = (SELECT seq FROM positions WHERE positions.id = moz_bookmarks.id)
               WHERE id IN (SELECT id FROM positions WHERE seq <> pos)""",
            {"parent": item.parent},
        )
        self._parents.add(item.parent)
        self._set_ancestors_last_modified(item.parent)
        if item.url is not None and item.grandparent == self.tags_root:
            self._bump_bookmarks_with_url(item.url)
        self._bump_separators(item.parent, item.position)
        if item.sync_status == SYNC_NORMAL:
            self.conn.execute(
                "INSERT OR REPLACE INTO moz_bookmarks_deleted (guid, dateRemoved) VALUES (?, ?)",
                (item.guid, self.now),
            )
        if item.fk is not None and not self._is_bookmarked(item.fk):
            # PlacesUtils.keywords.removeFromURLsIfNotBookmarked
            self.conn.execute("DELETE FROM moz_keywords WHERE place_id = ?", (item.fk,))
        # TaggingService's bookmark-removed observer.
        if item.parent == self.tags_root:
            return
        if item.grandparent == self.tags_root:
            if not self.conn.execute("SELECT 1 FROM moz_bookmarks WHERE parent = ?", (item.parent,)).fetchone():
                self._remove(self._item("id", item.parent))
        elif item.fk is not None and not self._is_bookmarked(item.fk):
            # _getTaggedItemIdsIfUnbookmarkedURI: every tag entry of the page, by id.
            for (entry_id,) in self.conn.execute(
                """SELECT b.id FROM moz_bookmarks b JOIN moz_bookmarks t ON t.id = b.parent
                   WHERE b.fk = ? AND t.parent = ?""",
                (item.fk, self.tags_root),
            ).fetchall():
                self._remove(self._item("id", entry_id))

    def _reassign_keywords(self, old_place: int | None, new_place: int) -> None:
        # PlacesUtils.keywords.reassign
        if not self.conn.execute("SELECT 1 FROM moz_keywords WHERE place_id = ?", (old_place,)).fetchone():
            return
        self.conn.execute("DELETE FROM moz_keywords WHERE place_id = ?", (new_place,))
        self.conn.execute("UPDATE moz_keywords SET place_id = ? WHERE place_id = ?", (new_place, old_place))

    def _tag_folders(self) -> dict[str, tuple[int, str]]:
        """Tag folders keyed by lower-case name, as TaggingService matches them."""
        return {
            (title or "").lower(): (fid, title or "")
            for fid, title in self.conn.execute(
                "SELECT id, title FROM moz_bookmarks WHERE parent = ? AND type = ?",
                (self.tags_root, TYPE_FOLDER),
            )
        }

    def _tags_for(self, url: str | None) -> list[str]:
        if url is None:
            return []
        return [
            r[0] or ""
            for r in self.conn.execute(
                """SELECT t.title FROM moz_bookmarks b JOIN moz_bookmarks t ON t.id = b.parent
                   WHERE t.parent = ?1 AND b.fk = (SELECT id FROM moz_places WHERE url_hash = hash(?2) AND url = ?2)""",
                (self.tags_root, url),
            )
        ]

    def _tag(self, url: str, names: list[str]) -> None:
        # TaggingService.tagURI, including its rename to the spelling just typed.
        for name in names:
            folder = self._tag_folders().get(name.lower())
            if folder is None:
                folder_id = self._insert(self.tags_root, TYPE_FOLDER, title=name)
            else:
                folder_id = folder[0]
                if folder[1] != name:
                    self._rename_tag(folder_id, name)
            entry = self.conn.execute(
                """SELECT 1 FROM moz_bookmarks WHERE parent = ?1
                   AND fk = (SELECT id FROM moz_places WHERE url_hash = hash(?2) AND url = ?2)""",
                (folder_id, url),
            ).fetchone()
            if entry is None:
                self._insert(folder_id, TYPE_BOOKMARK, url)

    def _rename_tag(self, folder_id: int, name: str) -> None:
        # Bookmarks.sys.mjs updateBookmark on a tag folder (isChangingTagFolder).
        # Firefox bumps bookmarks of one tagged page only (scalar subquery); all is safer.
        self.conn.execute(
            """UPDATE moz_bookmarks SET title = ?, lastModified = ?,
                 syncChangeCounter = syncChangeCounter + 1 WHERE id = ?""",
            (name, self.now, folder_id),
        )
        self.conn.execute(
            """UPDATE moz_bookmarks SET syncChangeCounter = syncChangeCounter + 1
               WHERE type = ? AND fk IN (SELECT fk FROM moz_bookmarks WHERE parent = ?)""",
            (TYPE_BOOKMARK, folder_id),
        )

    def _untag(self, url: str, names: list[str]) -> None:
        # TaggingService.untagURI
        folders = self._tag_folders()
        for name in names:
            if name.lower() not in folders:
                continue
            for (entry_id,) in self.conn.execute(
                """SELECT id FROM moz_bookmarks WHERE parent = ?1
                   AND fk = (SELECT id FROM moz_places WHERE url_hash = hash(?2) AND url = ?2)""",
                (folders[name.lower()][0], url),
            ).fetchall():
                self._remove(self._item("id", entry_id))

    def _set_tags(self, url: str, desired: dict[str, str]) -> None:
        current = self._tags_for(url)
        self._untag(url, [tag for tag in current if tag.lower() not in desired])
        have = set(current)
        self._tag(url, [tag for tag in desired.values() if tag not in have])


def _clean_tags(tags: tuple[str, ...] | list[str]) -> dict[str, str]:
    """Tags keyed by lower case, as TaggingService matches them; ValueError if too long."""
    desired: dict[str, str] = {}
    for tag in tags:
        tag = tag.strip()
        if len(tag) > MAX_TAG_LENGTH:
            raise ValueError(t("err.tag_too_long", limit=MAX_TAG_LENGTH, tag=tag[:30]))
        if tag:
            desired.setdefault(tag.lower(), tag)
    return desired


# --- profile-level entry point ----------------------------------------------


def backup_places(profile: Profile, backup_dir: Path, keep: int = 20) -> Path:
    backup_dir.mkdir(parents=True, exist_ok=True)
    dest = backup_dir / f"places-{datetime.now():%Y%m%d-%H%M%S-%f}.sqlite"  # two writes in one second: two files
    src = sqlite3.connect(system.read_only_uri(profile.places), uri=True)
    out = sqlite3.connect(dest)
    try:
        src.backup(out)
    finally:
        out.close()
        src.close()
    for old in sorted(backup_dir.glob("places-*.sqlite"))[:-keep]:
        old.unlink()
    return dest


@contextmanager
def open_for_write(profile: Profile, backup_dir: Path) -> Generator[PlacesWriter]:
    """Lock the profile, back up places.sqlite, and yield a writer.

    The writer commits when the block ends without error, else rolls back.
    """
    with hold_profile_lock(profile):
        backup_places(profile, backup_dir)
        conn = sqlite3.connect(profile.places, timeout=5)
        try:
            writer = PlacesWriter(conn)
            try:
                yield writer
            except BaseException:
                writer.rollback()
                raise
            writer.commit()
        finally:
            conn.close()
