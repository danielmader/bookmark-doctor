import sqlite3
import subprocess
import sys
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import pytest

from bookmark_doctor import i18n, placesfn, settings, system

_HOLD = """
import sys
from pathlib import Path
from bookmark_doctor import system
fd = system.lock_alone(Path(sys.argv[1]), create=True)
print("held" if fd is not None else "busy", flush=True)
sys.stdin.read()
"""


@contextmanager
def held_elsewhere(path: Path) -> Generator[None]:
    """Another process holds the file as Firefox holds its profile lock, until the block ends."""
    proc = subprocess.Popen(
        [sys.executable, "-c", _HOLD, str(path)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    )
    assert proc.stdin is not None and proc.stdout is not None  # both are pipes
    try:
        assert proc.stdout.readline().strip() == "held"
        yield
    finally:
        proc.stdin.close()
        proc.wait(timeout=30)


def can_lock_from_another_process(path: Path) -> bool:
    out = subprocess.run(
        [sys.executable, "-c", _HOLD, str(path)], input="", capture_output=True, text=True, check=True, timeout=30,
    )
    return out.stdout.strip() == "held"


def refuse_saves(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every settings.save fails, as in a folder without write rights."""

    def refuse(_prefs) -> None:
        raise PermissionError("read-only folder")

    monkeypatch.setattr(settings, "save", refuse)


@pytest.fixture(autouse=True, scope="session")
def never_the_users_folders(tmp_path_factory):
    """A second fence for the whole run: undoing a test's monkeypatch drops the fence below as well."""
    fence = pytest.MonkeyPatch()
    fence.setenv("XDG_CONFIG_HOME", str(tmp_path_factory.mktemp("session-config")))
    fence.setenv("XDG_DATA_HOME", str(tmp_path_factory.mktemp("session-data")))
    fence.setattr(system, "profile_roots", dict)
    yield
    fence.undo()


@pytest.fixture(autouse=True)
def english_and_private_config(tmp_path_factory, monkeypatch):
    """Each test starts in the default language and never sees the user's settings, state or profiles."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path_factory.mktemp("config")))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path_factory.mktemp("data")))
    monkeypatch.setattr(system, "profile_roots", dict)  # a CI runner has no profiles, a developer's PC has real ones
    i18n.set_language(i18n.DEFAULT)
    yield
    i18n.set_language(i18n.DEFAULT)

SCHEMA = Path(__file__).parent / "fixtures" / "places_schema.sql"
ROOTS = [
    (1, 0, 0, "", "root________"),
    (2, 1, 0, "menu", "menu________"),
    (3, 1, 1, "toolbar", "toolbar_____"),
    (4, 1, 2, "tags", "tags________"),
    (5, 1, 3, "unfiled", "unfiled_____"),
    (6, 1, 4, "mobile", "mobile______"),
]
NEW, SYNCED = 1, 2  # SYNC_STATUS.NEW, SYNC_STATUS.NORMAL


def _inserted(cur: sqlite3.Cursor) -> int:
    assert cur.lastrowid is not None  # set by every INSERT
    return cur.lastrowid


@dataclass
class PlacesDB:
    """An empty places.sqlite with Firefox's schema; inserts rows as Firefox would."""

    conn: sqlite3.Connection

    def place(self, url: str) -> int:
        row = self.conn.execute("SELECT id FROM moz_places WHERE url = ?", (url,)).fetchone()
        if row:
            return row[0]
        prefix, host = placesfn.get_prefix(url), placesfn.get_host_and_port(url)
        self.conn.execute(
            "INSERT OR IGNORE INTO moz_origins (prefix, host, frecency) VALUES (?, ?, 1)",
            (prefix, host),
        )
        (origin,) = self.conn.execute(
            "SELECT id FROM moz_origins WHERE prefix = ? AND host = ?", (prefix, host)
        ).fetchone()
        cur = self.conn.execute(
            "INSERT INTO moz_places (url, url_hash, rev_host, frecency, guid, origin_id)"
            " VALUES (?, ?, ?, 1, ?, ?)",
            (url, placesfn.hash_url(url), placesfn.reversed_host(url), placesfn.make_guid(), origin),
        )
        return _inserted(cur)

    def item(self, parent: int, type_: int, url: str | None = None, title: str | None = None) -> int:
        fk = self.place(url) if url else None
        (pos,) = self.conn.execute(
            "SELECT count(*) FROM moz_bookmarks WHERE parent = ?", (parent,)
        ).fetchone()
        cur = self.conn.execute(
            "INSERT INTO moz_bookmarks (type, fk, parent, position, title, dateAdded,"
            " lastModified, guid, syncStatus, syncChangeCounter)"
            " VALUES (?, ?, ?, ?, ?, 1, 1, ?, ?, 0)",
            (type_, fk, parent, pos, title, placesfn.make_guid(), self._sync_status(parent)),
        )
        if fk:
            self.conn.execute("UPDATE moz_places SET foreign_count = foreign_count + 1 WHERE id = ?", (fk,))
        return _inserted(cur)

    def _sync_status(self, parent: int) -> int:
        """Firefox marks only items below menu/toolbar/unfiled/mobile as synced."""
        grandparent = self.conn.execute("SELECT parent FROM moz_bookmarks WHERE id = ?", (parent,)).fetchone()
        return NEW if 4 in (parent, grandparent[0] if grandparent else None) else SYNCED

    def folder(self, title: str, parent: int = 2) -> int:
        return self.item(parent, 2, title=title)

    def bookmark(
        self, url: str, title: str = "t", parent: int = 2, tags: tuple[str, ...] = (),
        keyword: str | None = None,
    ) -> str:
        item_id = self.item(parent, 1, url, title)
        for tag in tags:
            row = self.conn.execute(
                "SELECT id FROM moz_bookmarks WHERE parent = 4 AND title = ?", (tag,)
            ).fetchone()
            tag_id = row[0] if row else self.item(4, 2, title=tag)
            self.item(tag_id, 1, url)
        if keyword:
            fk = self.place(url)
            self.conn.execute("INSERT INTO moz_keywords (keyword, place_id) VALUES (?, ?)", (keyword, fk))
            self.conn.execute("UPDATE moz_places SET foreign_count = foreign_count + 1 WHERE id = ?", (fk,))
        self.conn.commit()
        return self.guid(item_id)

    def guid(self, item_id: int) -> str:
        return self.conn.execute("SELECT guid FROM moz_bookmarks WHERE id = ?", (item_id,)).fetchone()[0]

    def row(self, guid: str) -> sqlite3.Row:
        return self.conn.execute("SELECT * FROM moz_bookmarks WHERE guid = ?", (guid,)).fetchone()

    def tags_of(self, url: str) -> set[str]:
        return {
            r[0]
            for r in self.conn.execute(
                "SELECT t.title FROM moz_bookmarks b JOIN moz_bookmarks t ON t.id = b.parent"
                " JOIN moz_places p ON p.id = b.fk WHERE t.parent = 4 AND p.url = ?",
                (url,),
            )
        }

    def tag_folders(self) -> set[str]:
        return {r[0] for r in self.conn.execute("SELECT title FROM moz_bookmarks WHERE parent = 4")}

    def keywords_of(self, url: str) -> set[str]:
        return {
            r[0]
            for r in self.conn.execute(
                "SELECT k.keyword FROM moz_keywords k JOIN moz_places p ON p.id = k.place_id"
                " WHERE p.url = ?",
                (url,),
            )
        }

    def tombstones(self) -> set[str]:
        return {r[0] for r in self.conn.execute("SELECT guid FROM moz_bookmarks_deleted")}


@pytest.fixture
def places_path(tmp_path: Path) -> Path:
    path = tmp_path / "places.sqlite"
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA.read_text())
    conn.execute("PRAGMA user_version = 89")  # Firefox 162
    conn.executemany(
        "INSERT INTO moz_bookmarks (id, type, parent, position, title, guid, syncStatus,"
        " syncChangeCounter, dateAdded, lastModified) VALUES (?, 2, ?, ?, ?, ?, 2, 0, 1, 1)",
        ROOTS,
    )
    conn.commit()
    conn.close()
    return path


@pytest.fixture
def db(places_path: Path) -> Generator[PlacesDB]:
    conn = sqlite3.connect(places_path)
    conn.row_factory = sqlite3.Row
    yield PlacesDB(conn)
    conn.close()
