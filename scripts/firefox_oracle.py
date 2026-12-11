"""Let a real Firefox judge our writes.

Copies places.sqlite of a profile (nothing else: no Sync login) into a
throwaway profile, applies a URL move, a search bookmark's move to another
search address (when the profile has one), a tag change and a delete with
PlacesWriter, starts the installed Firefox (the Flatpak first) headless on the copy, quits it through
Marionette (or ends it, should it not quit) and reads the bookmarks.html that Firefox exports on shutdown.

Run after a Firefox update that changes the Places schema, then add the
schema to VERIFIED_SCHEMAS in places.py:

    uv run python scripts/firefox_oracle.py --profile work
"""

import argparse
import asyncio
import shutil
import sqlite3
import sys
import tempfile
from html.parser import HTMLParser
from pathlib import Path

from bookmark_doctor import firefox, search, system
from bookmark_doctor.places import PlacesWriter, load_bookmarks, snapshot
from bookmark_doctor.profiles import find_profile

NEW_URL = "https://example.org/bookmark-doctor-oracle?x=1"
NEW_SEARCH = "https://example.org/bookmark-doctor-oracle-search?q=%s"


class _Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.items: list[dict[str, str]] = []
        self._cur: dict[str, str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            self._cur = {k: v or "" for k, v in attrs} | {"title": ""}

    def handle_data(self, data: str) -> None:
        if self._cur is not None:
            self._cur["title"] += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._cur is not None:
            self.items.append(self._cur)
            self._cur = None


def prepare(profile_name: str, dest: Path, port: int) -> dict:
    with snapshot(find_profile(profile_name)) as conn:
        out = sqlite3.connect(dest / "places.sqlite")
        conn.backup(out)
        out.close()
    conn = sqlite3.connect(dest / "places.sqlite")
    marks = load_bookmarks(conn)
    unique = [b for b in marks if sum(m.url == b.url for m in marks) == 1 and b.url.startswith("http")]
    searched = next((b for b in unique if b.keyword and search.is_template(b.url)), None)
    unique = [b for b in unique if b is not searched]
    moved = next((b for b in unique if b.keyword and b.tags), None) or next(b for b in unique if b.tags)
    # a profile where every bookmark carries tags gets one whose tags are replaced
    retagged = next((b for b in unique if not b.tags), None) or next(b for b in unique if b is not moved)
    victim = next(b for b in unique if b.tags and b is not moved and b is not retagged)
    writer = PlacesWriter(conn)
    writer.update_bookmark(moved.guid, url=NEW_URL, title="Oracle moved")
    writer.update_bookmark(retagged.guid, tags=("oracle-tag",))
    if searched:
        writer.update_bookmark(searched.guid, url=NEW_SEARCH)
    writer.delete_bookmark(victim.guid)
    writer.commit()
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    firefox.write_prefs(
        dest, port, {"browser.bookmarks.autoExportHTML": True, "browser.bookmarks.file": str(dest / "export.html")},
    )
    return {"moved": moved, "retagged": retagged, "victim": victim, "searched": searched}


async def open_and_quit(dest: Path, install: str, port: int) -> None:
    """Let Firefox open the copy, then quit, which exports the bookmarks."""
    async with firefox.firefox_on(dest, install, port):
        await asyncio.sleep(3)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", default=None)
    parser.add_argument("--keep", action="store_true", help="keep the throwaway profile")
    args = parser.parse_args()
    install = firefox.install_kind()
    dest = Path(tempfile.mkdtemp(prefix="bookmark-doctor-oracle-", dir=firefox.profile_parent(install)))
    try:
        port = firefox.free_port()
        picked = prepare(args.profile, dest, port)
        asyncio.run(open_and_quit(dest, install, port))
        if not (dest / "export.html").exists():
            print("FAIL Firefox wrote no export.html while quitting")
            return 1
        parser_ = _Links()
        parser_.feed((dest / "export.html").read_text(encoding="utf-8"))
        by_url: dict[str, list[dict[str, str]]] = {}
        for item in parser_.items:
            by_url.setdefault(item.get("href", ""), []).append(item)
        moved, retagged, victim = picked["moved"], picked["retagged"], picked["victim"]
        new = by_url.get(NEW_URL, [{}])[0]
        checks = {
            "moved bookmark has the new URL and title": new.get("title") == "Oracle moved",
            "tags moved along": sorted(new.get("tags", "").split(",")) == sorted(moved.tags),
            "keyword moved along": (new.get("shortcuturl") or None) == moved.keyword,
            "old URL gone": moved.url not in by_url,
            "tags replaced": by_url.get(retagged.url, [{}])[0].get("tags") == "oracle-tag",
            "deleted bookmark gone": victim.url not in by_url,
        }
        searched = picked["searched"]
        if searched:
            new_search = by_url.get(NEW_SEARCH, [{}])[0]
            checks["search bookmark moved with its %s, keyword and tags"] = (
                new_search.get("shortcuturl") == searched.keyword and searched.url not in by_url
                and sorted(t for t in new_search.get("tags", "").split(",") if t) == sorted(searched.tags)
            )
        else:
            print("SKIP search bookmark move: the profile has no search bookmark with a keyword")
        db = sqlite3.connect(system.read_only_uri(dest / "places.sqlite"), uri=True)
        checks["integrity ok"] = db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        checks["tombstone written"] = db.execute(
            "SELECT count(*) FROM moz_bookmarks_deleted WHERE guid = ?", (victim.guid,)
        ).fetchone()[0] == 1
        checks["foreign_count consistent"] = db.execute(
            """SELECT count(*) FROM moz_places p WHERE foreign_count !=
               (SELECT count(*) FROM moz_bookmarks WHERE fk = p.id)
               + (SELECT count(*) FROM moz_keywords WHERE place_id = p.id)"""
        ).fetchone()[0] == 0
        schema = db.execute("PRAGMA user_version").fetchone()[0]
        for name, ok in checks.items():
            print(f"{'OK  ' if ok else 'FAIL'} {name}")
        print(f"Places schema version: {schema}")
        return 0 if all(checks.values()) else 1
    finally:
        if not args.keep:
            shutil.rmtree(dest, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
