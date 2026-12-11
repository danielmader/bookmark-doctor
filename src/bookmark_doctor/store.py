"""The tool's own state per profile: check history, ignored links, queued changes."""

import contextlib
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Self

from bookmark_doctor import system
from bookmark_doctor.checker import GONE, CheckResult, Status
from bookmark_doctor.i18n import Msg, notes_from_json, notes_to_json, t
from bookmark_doctor.profiles import Profile

CONFIRM_AFTER = 20 * 3600  # a dead link must stay dead this long across checks
_BUSY_WAIT = 5.0  # seconds to wait for an old state file another program holds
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
    return system.data_dir()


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
    return data_dir() / f"{system.folder_name(profile.name)}-{digest}"


def _old_folders(profile: Profile) -> list[Path]:
    """State folders of the old naming (name-device-inode), the one used last at the end."""
    # stat and iterdir, not exists and is_dir: from Python 3.14 those return False on a
    # permission error, and an unreadable folder would be left out without a word
    try:
        inode = profile.places.stat().st_ino
        entries = list(data_dir().iterdir())
    except FileNotFoundError:
        return []
    pattern = re.compile(rf"{re.escape(profile.name)}-\d+-{inode}")
    found = [p for p in entries if pattern.fullmatch(p.name) and stat.S_ISDIR(p.stat().st_mode)]
    return sorted(found, key=lambda p: _state_mtime(p) or 0)


def _state_mtime(folder: Path) -> float | None:
    """When the folder's state file last changed; None without one. Raises when it cannot be read."""
    try:
        return (folder / "state.sqlite").stat().st_mtime
    except FileNotFoundError:
        return None


def _backup_names(folder: Path) -> list[str]:
    """The backups of places.sqlite in an old folder; raises when the folder cannot be read (glob would not)."""
    try:
        names = os.listdir(folder / "backups")
    except FileNotFoundError:
        return []
    return sorted(n for n in names if n.startswith("places-") and n.endswith(".sqlite"))


def _signature(state: Path) -> tuple[tuple[int, int, int] | None, ...]:
    """Size, change time and inode of the state file and its journals, to notice a change."""
    out = []
    for suffix in ("", "-journal", "-wal"):
        try:
            st = state.with_name(f"state.sqlite{suffix}").stat()
            out.append((st.st_size, st.st_mtime_ns, st.st_ino))
        except FileNotFoundError:
            out.append(None)
    return tuple(out)


class OldStateError(RuntimeError):
    """An old state folder could not be taken over; nothing changed, the next start tries again."""


def _busy(exc: sqlite3.DatabaseError) -> bool:
    return getattr(exc, "sqlite_errorcode", 0) & 0xFF in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


def _open_old(folder: Path, scratch: Path) -> sqlite3.Connection:
    """A checked copy of the old state file, so the original stays as it was.

    A read lock keeps writers out while the files are copied. A journal that a crash left
    behind goes along, and SQLite rolls it back in the copy; no lock is possible then, so a
    change of the files during the copy stops the merge instead.
    """
    state = folder / "state.sqlite"
    copy = scratch / folder.name
    copy.mkdir(parents=True)
    probe = sqlite3.connect(system.read_only_uri(state), uri=True, timeout=_BUSY_WAIT, isolation_level=None)
    try:
        try:
            probe.execute("BEGIN")
            probe.execute("SELECT count(*) FROM sqlite_master").fetchone()
        except sqlite3.DatabaseError as exc:
            if _busy(exc):
                raise
            # a journal left by a crash: only the copy can roll it back
        before = _signature(state)
        for suffix in ("", "-journal", "-wal"):
            if state.with_name(f"state.sqlite{suffix}").exists():
                shutil.copyfile(state.with_name(f"state.sqlite{suffix}"), copy / f"state.sqlite{suffix}")
        if _signature(state) != before:
            raise OSError(f"{state} changed while it was copied")
    finally:
        probe.close()
    conn = sqlite3.connect(copy / "state.sqlite")
    try:
        check = conn.execute("PRAGMA quick_check").fetchone()[0]
        if check != "ok":
            raise sqlite3.DatabaseError(check)
    except BaseException:
        conn.close()
        raise
    return conn


def _copy_rows(merged: sqlite3.Connection, old: sqlite3.Connection, with_plans: bool) -> None:
    tables = {r[0] for r in old.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if "checks" in tables:  # an empty file, left by a crash before the first write, has none
        have = {r[1] for r in old.execute("PRAGMA table_info(checks)")}
        columns = ", ".join(c if c in have else "NULL" for c in _CHECK_COLUMNS.split(", "))
        known = {(u, at) for u, at in merged.execute("SELECT url, checked_at FROM checks")}
        rows = [r for r in old.execute(f"SELECT {columns} FROM checks") if (r[0], r[1]) not in known]
        marks = ", ".join("?" * len(_CHECK_COLUMNS.split(", ")))
        merged.executemany(f"INSERT INTO checks ({_CHECK_COLUMNS}) VALUES ({marks})", rows)
    if "ignored" in tables:
        merged.executemany("INSERT OR IGNORE INTO ignored (url) VALUES (?)", old.execute("SELECT url FROM ignored"))
    if with_plans and "pending" in tables:
        merged.executemany(
            "INSERT INTO pending (guid, action, title, url, tags) VALUES (?, ?, ?, ?, ?)",
            old.execute("SELECT guid, action, title, url, tags FROM pending"),
        )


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
    The old files are only read, through copies. When one cannot be taken over (damaged,
    unreadable, busy, a full disk), the merge stops with OldStateError before the new folder
    exists, so nothing is left out for good. At the end the old folders are renamed to
    `<name>.old` (or `.old2`, … when that is taken); one that cannot be renamed keeps its name.
    """
    old = _old_folders(profile)
    if not old:
        return
    work = folder.with_name(f"{folder.name}.merging")
    if work.exists():  # what a merge cut short left behind
        shutil.rmtree(work)
    scratch = work / "old-copies"
    with Store(work / "state.sqlite") as merged:
        for source in old:
            try:
                if _state_mtime(source) is not None:
                    conn = _open_old(source, scratch)
                    try:
                        with merged.conn:
                            _copy_rows(merged.conn, conn, with_plans=source == old[-1])
                    finally:
                        conn.close()
                for name in _backup_names(source):
                    (work / "backups").mkdir(exist_ok=True)
                    shutil.copy2(source / "backups" / name, work / "backups" / name)
            except (OSError, sqlite3.DatabaseError) as exc:
                raise OldStateError(t("err.old_state", folder=source, error=exc)) from exc
    if scratch.exists():
        shutil.rmtree(scratch)
    work.rename(folder)
    for source in old:  # all merged now: a folder that keeps its name loses nothing
        with contextlib.suppress(OSError):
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
        moves to another path starts with an empty state. Raises OldStateError while an old
        folder cannot be taken over; the next call tries again.
        """
        folder = state_folder(profile)
        if not folder.exists():
            data_dir().mkdir(parents=True, exist_ok=True)
            with system.exclusive(data_dir() / ".merge.lock"):  # two first starts at once merge once
                if not folder.exists():
                    try:
                        _merge_old_folders(profile, folder)
                    except (OSError, sqlite3.DatabaseError) as exc:  # e.g. a full disk for the new file
                        raise OldStateError(t("err.old_state", folder=data_dir(), error=exc)) from exc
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

    def unqueue_done(self, done: Iterable[Change]) -> None:
        """Drop the plans that were carried out, unless one was changed meanwhile."""
        with self.conn:
            self.conn.execute("BEGIN IMMEDIATE")  # no other program changes the plans between look and drop
            now = self.pending()
            self.conn.executemany("DELETE FROM pending WHERE guid = ?", [(c.guid,) for c in done if now.get(c.guid) == c])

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
