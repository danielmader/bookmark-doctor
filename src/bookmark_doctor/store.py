"""The tool's own state per profile: check history, ignored links, queued changes."""

import fcntl
import hashlib
import json
import os
import re
import shutil
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Self

from bookmark_doctor.checker import GONE, CheckResult, Status
from bookmark_doctor.i18n import Msg, notes_from_json, notes_to_json
from bookmark_doctor.profiles import Profile

CONFIRM_AFTER = 20 * 3600  # a dead link must stay dead this long across checks
_CHECK_COLUMNS = (
    "url, checked_at, status, detail, http_status, final_url, suggestion, elapsed, notes, page_title, site_name"
)
_SCHEMA = """
CREATE TABLE IF NOT EXISTS checks (
  url TEXT NOT NULL, checked_at REAL NOT NULL, status TEXT NOT NULL, detail TEXT,
  http_status INTEGER, final_url TEXT, suggestion TEXT, elapsed REAL, notes TEXT, page_title TEXT,
  site_name TEXT);
CREATE INDEX IF NOT EXISTS checks_url ON checks (url, checked_at);
CREATE TABLE IF NOT EXISTS ignored (url TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS pending (
  guid TEXT PRIMARY KEY, action TEXT NOT NULL, title TEXT, url TEXT, tags TEXT);
"""


def data_dir() -> Path:
    base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
    return base / "bookmark-doctor"


@dataclass(frozen=True)
class Change:
    guid: str
    action: Literal["update", "delete"]
    title: str | None = None
    url: str | None = None
    tags: tuple[str, ...] | None = None


@dataclass(frozen=True)
class Verdict:
    result: CheckResult  # the latest check
    streak: int  # how many latest checks in a row had this status
    since: float  # when that streak began

    @property
    def confirmed(self) -> bool:
        """A dead link seen dead at least twice, a day apart."""
        return (
            self.result.status in GONE and self.streak >= 2
            and self.result.checked_at - self.since >= CONFIRM_AFTER
        )


def state_folder(profile: Profile) -> Path:
    """The profile's own folder, from the real path of the profile (links resolved)."""
    digest = hashlib.sha256(str(profile.path.resolve()).encode()).hexdigest()[:12]
    return data_dir() / f"{profile.name}-{digest}"


def _old_folders(profile: Profile) -> list[Path]:
    """State folders of the old naming (name-device-inode), the one used last at the end."""
    if not data_dir().is_dir() or not profile.places.exists():
        return []
    pattern = re.compile(rf"{re.escape(profile.name)}-\d+-{profile.places.stat().st_ino}")
    found = [p for p in data_dir().iterdir() if pattern.fullmatch(p.name) and (p / "state.sqlite").is_file()]
    return sorted(found, key=lambda p: (p / "state.sqlite").stat().st_mtime)


def _readable(folder: Path) -> bool:
    """Whether the state file opens; it is brought to the current columns on the way."""
    try:
        Store(folder / "state.sqlite").close()
    except sqlite3.DatabaseError:
        return False
    return True


def _free_name(folder: Path, suffix: str) -> Path:
    candidate, n = folder.with_name(f"{folder.name}{suffix}"), 1
    while candidate.exists():
        n += 1
        candidate = folder.with_name(f"{folder.name}{suffix}{n}")
    return candidate


def _merge_old_folders(profile: Profile, folder: Path) -> None:
    """Merge the old folders: each one saw only the days between two reboots.

    Check history, ignored links and backups come from all of them. Planned changes come only
    from the folder used last: an older plan, never seen since, must not run on the next apply.
    A folder whose file does not open stays where it is; the others stay beside the new one as
    `<name>.old`.
    """
    old = [f for f in _old_folders(profile) if _readable(f)]
    if not old:
        return
    work = folder.with_name(f"{folder.name}.merging")
    shutil.rmtree(work, ignore_errors=True)  # what a merge cut short left behind
    with Store(work / "state.sqlite") as merged:
        for source in old:
            merged.conn.execute("ATTACH DATABASE ? AS old", (str(source / "state.sqlite"),))
            with merged.conn:
                merged.conn.execute(
                    f"INSERT INTO checks ({_CHECK_COLUMNS}) SELECT {_CHECK_COLUMNS} FROM old.checks o"
                    " WHERE NOT EXISTS (SELECT 1 FROM checks c WHERE c.url = o.url AND c.checked_at = o.checked_at)"
                )
                merged.conn.execute("INSERT OR IGNORE INTO ignored (url) SELECT url FROM old.ignored")
                if source == old[-1]:
                    merged.conn.execute(
                        "INSERT INTO pending (guid, action, title, url, tags)"
                        " SELECT guid, action, title, url, tags FROM old.pending"
                    )
            merged.conn.execute("DETACH DATABASE old")
            for backup in (source / "backups").glob("places-*.sqlite"):
                (work / "backups").mkdir(exist_ok=True)
                shutil.copy2(backup, work / "backups" / backup.name)
    work.rename(folder)
    for source in old:
        source.rename(_free_name(source, ".old"))


def _notes(text: str | None) -> tuple[Msg, ...]:
    """Notes of a stored check; unreadable ones give way to the stored detail text."""
    try:
        return notes_from_json(text) if text else ()
    except (ValueError, TypeError):
        return ()


def _pending_row(change: Change) -> tuple[str, str, str | None, str | None, str | None]:
    tags = json.dumps(list(change.tags)) if change.tags is not None else None
    return change.guid, change.action, change.title, change.url, tags


class Store:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.conn = sqlite3.connect(path)
        self.conn.executescript(_SCHEMA)
        columns = {r[1] for r in self.conn.execute("PRAGMA table_info(checks)")}
        # state files of older versions: notes came in 1.0, the page names in 1.1
        for column in ("notes", "page_title", "site_name"):
            if column not in columns:
                self.conn.execute(f"ALTER TABLE checks ADD COLUMN {column} TEXT")

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @classmethod
    def for_profile(cls, profile: Profile) -> "Store":
        return cls(cls.profile_dir(profile) / "state.sqlite")

    @staticmethod
    def profile_dir(profile: Profile) -> Path:
        """The profile's own folder, named after the real path of the profile.

        Up to 1.2.0 the name held the device number of places.sqlite, which btrfs changes from
        one boot to the next; the first call merges those folders into this one. A profile that
        moves to another path starts with an empty state.
        """
        folder = state_folder(profile)
        if not folder.exists():
            data_dir().mkdir(parents=True, exist_ok=True)
            with open(data_dir() / ".merge.lock", "w") as lock:  # two first starts at once merge once
                fcntl.flock(lock, fcntl.LOCK_EX)
                if not folder.exists():
                    _merge_old_folders(profile, folder)
        return folder

    def record(self, results: Iterable[CheckResult]) -> None:
        with self.conn:
            self.conn.executemany(
                "INSERT INTO checks (url, checked_at, status, detail, http_status, final_url, suggestion,"
                " elapsed, notes, page_title, site_name) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (r.url, r.checked_at, r.status.value, r.detail, r.http_status,
                     r.final_url, r.suggestion, r.elapsed, notes_to_json(r.notes), r.page_title, r.site_name)
                    for r in results
                ],
            )

    def verdicts(self) -> dict[str, Verdict]:
        out: dict[str, Verdict] = {}
        streak_ended: set[str] = set()
        rows = self.conn.execute(
            "SELECT url, checked_at, status, detail, http_status, final_url, suggestion, elapsed, notes,"
            " page_title, site_name FROM checks ORDER BY url, checked_at DESC"
        )
        for url, at, status, detail, code, final, suggestion, elapsed, notes, page_title, site_name in rows:
            current = out.get(url)
            if current is None:
                latest = CheckResult(
                    url, Status(status), _notes(notes), code, final, suggestion,
                    at, elapsed or 0, legacy_detail=detail or "", page_title=page_title or "",
                    site_name=site_name or "",
                )
                out[url] = Verdict(latest, 1, at)
            elif url in streak_ended:
                continue
            elif status == current.result.status.value:
                out[url] = Verdict(current.result, current.streak + 1, at)
            else:
                streak_ended.add(url)
        return out

    def history(self, url: str, limit: int = 8) -> list[tuple[float, Status]]:
        rows = self.conn.execute(
            "SELECT checked_at, status FROM checks WHERE url = ? ORDER BY checked_at DESC LIMIT ?",
            (url, limit),
        )
        return [(at, Status(status)) for at, status in rows]

    def set_ignored(self, urls: Iterable[str], ignored: bool) -> None:
        sql = "INSERT OR IGNORE INTO ignored VALUES (?)" if ignored else "DELETE FROM ignored WHERE url = ?"
        with self.conn:
            self.conn.executemany(sql, [(u,) for u in urls])

    def ignored(self) -> set[str]:
        return {r[0] for r in self.conn.execute("SELECT url FROM ignored")}

    def queue(self, change: Change) -> None:
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO pending VALUES (?, ?, ?, ?, ?)", _pending_row(change))

    def unqueue(self, guids: Iterable[str]) -> None:
        with self.conn:
            self.conn.executemany("DELETE FROM pending WHERE guid = ?", [(g,) for g in guids])

    def restore(self, ignored: set[str], pending: dict[str, Change]) -> None:
        """Set the ignored links and planned changes back to an earlier state, in one transaction."""
        with self.conn:
            self.conn.execute("DELETE FROM ignored")
            self.conn.execute("DELETE FROM pending")
            self.conn.executemany("INSERT INTO ignored VALUES (?)", [(u,) for u in ignored])
            self.conn.executemany("INSERT INTO pending VALUES (?, ?, ?, ?, ?)", map(_pending_row, pending.values()))

    def pending(self) -> dict[str, Change]:
        return {
            guid: Change(guid, action, title, url, tuple(json.loads(tags)) if tags is not None else None)
            for guid, action, title, url, tags in self.conn.execute("SELECT * FROM pending")
        }
