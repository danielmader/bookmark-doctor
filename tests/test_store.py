import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from bookmark_doctor import i18n
from bookmark_doctor.checker import CheckResult, Status
from bookmark_doctor.i18n import msg
from bookmark_doctor.places import Bookmark
from bookmark_doctor.profiles import Profile
from bookmark_doctor.review import CATEGORIES, build_rows, count
from bookmark_doctor.store import Change, Store, state_folder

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


def profile_at(tmp_path: Path, name: str = "work") -> Profile:
    path = tmp_path / "firefox" / f"abc123.{name}"
    path.mkdir(parents=True)
    (path / "places.sqlite").write_bytes(b"")
    return Profile(name, path)


def test_the_state_folder_does_not_follow_the_device_number(tmp_path: Path, monkeypatch) -> None:
    """btrfs gives a file a new device number after a reboot; the state must stay where it was."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = profile_at(tmp_path)
    monkeypatch.setattr(Profile, "key", property(lambda self: "48-1"))
    before = Store.profile_dir(profile)
    monkeypatch.setattr(Profile, "key", property(lambda self: "49-1"))
    assert Store.profile_dir(profile) == before


def test_a_profile_reached_through_a_link_shares_its_state_folder(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    real = profile_at(tmp_path)
    (tmp_path / "link").symlink_to(real.path.parent, target_is_directory=True)
    assert Store.profile_dir(Profile("work", tmp_path / "link" / real.path.name)) == Store.profile_dir(real)


def old_state(data: Path, folder: str, *, checked: float, ignored: str, planned: str, mtime: float) -> Path:
    """A state folder of the old naming (name-device-inode)."""
    with Store(data / folder / "state.sqlite") as store:
        store.record([result(Status.OK, checked, url=f"https://{folder}.example/")])
        store.set_ignored([ignored], True)
        store.queue(Change(planned, "delete"))
    (data / folder / "backups").mkdir()
    (data / folder / "backups" / f"places-{folder}.sqlite").write_bytes(b"backup")
    os.utime(data / folder / "state.sqlite", (mtime, mtime))
    return data / folder


def test_the_old_state_folders_of_a_profile_are_merged_once(tmp_path: Path, monkeypatch) -> None:
    data = tmp_path / "data" / "bookmark-doctor"
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = profile_at(tmp_path)
    ino = profile.places.stat().st_ino
    older = old_state(data, f"work-49-{ino}", checked=10, ignored="https://a.example/", planned="g1", mtime=100)
    newer = old_state(data, f"work-48-{ino}", checked=20, ignored="https://b.example/", planned="g2", mtime=200)
    other_profile = old_state(data, f"home-48-{ino}", checked=30, ignored="x", planned="x", mtime=300)
    other_file = old_state(data, f"work-48-{ino + 1}", checked=40, ignored="y", planned="y", mtime=400)

    with Store.for_profile(profile) as store:
        assert set(store.verdicts()) == {f"https://work-49-{ino}.example/", f"https://work-48-{ino}.example/"}
        # each folder saw only its own days: an ignored link stays ignored, wherever it was chosen
        assert store.ignored() == {"https://a.example/", "https://b.example/"}
        # but an old plan is not brought back: a delete from days ago must not run on the next apply
        assert set(store.pending()) == {"g2"}
    backups = Store.profile_dir(profile) / "backups"
    assert sorted(p.name for p in backups.iterdir()) == [f"places-work-48-{ino}.sqlite", f"places-work-49-{ino}.sqlite"]
    assert not older.exists() and not newer.exists()
    assert older.with_name(older.name + ".old").is_dir()  # kept, so nothing is lost
    assert other_profile.exists() and other_file.exists()

    with Store.for_profile(profile) as store:  # a second start finds nothing more to merge
        assert len(store.verdicts()) == 2


def test_a_merge_cut_short_is_done_again(tmp_path: Path, monkeypatch) -> None:
    data = tmp_path / "data" / "bookmark-doctor"
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = profile_at(tmp_path)
    old_state(data, f"work-48-{profile.places.stat().st_ino}", checked=20, ignored="i", planned="g", mtime=200)
    leftover = state_folder(profile).with_name(f"{state_folder(profile).name}.merging")
    (leftover / "backups").mkdir(parents=True)
    (leftover / "state.sqlite").write_bytes(b"half")
    with Store.for_profile(profile) as store:
        assert len(store.verdicts()) == 1
    assert not leftover.exists()


def test_an_interrupted_merge_keeps_the_order_of_the_old_folders(tmp_path: Path, monkeypatch) -> None:
    from bookmark_doctor import store as store_module

    data = tmp_path / "data" / "bookmark-doctor"
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = profile_at(tmp_path)
    ino = profile.places.stat().st_ino
    early = data / f"work-49-{ino}"
    early.mkdir(parents=True)
    old = sqlite3.connect(early / "state.sqlite")  # a file of 0.x: no notes, no page names
    old.executescript(
        "CREATE TABLE checks (url TEXT NOT NULL, checked_at REAL NOT NULL, status TEXT NOT NULL,"
        " detail TEXT, http_status INTEGER, final_url TEXT, suggestion TEXT, elapsed REAL);"
        "CREATE TABLE pending (guid TEXT PRIMARY KEY, action TEXT NOT NULL, title TEXT, url TEXT, tags TEXT);"
        "INSERT INTO pending VALUES ('old-delete', 'delete', NULL, NULL, NULL);"
    )
    old.commit()
    old.close()
    os.utime(early / "state.sqlite", (100, 100))
    old_state(data, f"work-48-{ino}", checked=20, ignored="j", planned="latest", mtime=200)

    def disk_full(*args):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(store_module.shutil, "copy2", disk_full)
    with pytest.raises(store_module.OldStateError):
        Store.profile_dir(profile)
    monkeypatch.undo()
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    with Store.for_profile(profile) as store:
        assert set(store.pending()) == {"latest"}


def test_two_first_starts_at_once_merge_once(tmp_path: Path, monkeypatch) -> None:
    import threading

    data = tmp_path / "data" / "bookmark-doctor"
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = profile_at(tmp_path)
    old_state(data, f"work-48-{profile.places.stat().st_ino}", checked=20, ignored="i", planned="g", mtime=200)
    errors: list[BaseException] = []

    def start() -> None:
        try:
            Store.profile_dir(profile)
        except BaseException as exc:  # noqa: BLE001  # reported by the assert below
            errors.append(exc)

    threads = [threading.Thread(target=start) for _ in range(4)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert errors == []
    with Store.for_profile(profile) as store:
        assert len(store.verdicts()) == 1 and set(store.pending()) == {"g"}


def test_an_old_folder_gets_a_free_name_when_its_old_name_is_taken(tmp_path: Path, monkeypatch) -> None:
    data = tmp_path / "data" / "bookmark-doctor"
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = profile_at(tmp_path)
    folder = old_state(data, f"work-48-{profile.places.stat().st_ino}", checked=20, ignored="i", planned="g", mtime=200)
    (data / f"{folder.name}.old" / "x").mkdir(parents=True)
    with Store.for_profile(profile) as store:
        assert len(store.verdicts()) == 1
    assert not folder.exists() and (data / f"{folder.name}.old2").is_dir()


def test_the_plan_of_the_folder_used_last_wins_for_the_same_bookmark(tmp_path: Path, monkeypatch) -> None:
    data = tmp_path / "data" / "bookmark-doctor"
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = profile_at(tmp_path)
    ino = profile.places.stat().st_ino
    for folder, title, mtime in ((f"work-48-{ino}", "newer", 200), (f"work-49-{ino}", "older", 100)):
        with Store(data / folder / "state.sqlite") as store:
            store.queue(Change("g", "update", title=title))
        os.utime(data / folder / "state.sqlite", (mtime, mtime))
    with Store.for_profile(profile) as store:
        assert store.pending()["g"].title == "newer"


def test_an_old_folder_of_an_early_version_is_merged_too(tmp_path: Path, monkeypatch) -> None:
    data = tmp_path / "data" / "bookmark-doctor"
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = profile_at(tmp_path)
    folder = data / f"work-49-{profile.places.stat().st_ino}"
    folder.mkdir(parents=True)
    old = sqlite3.connect(folder / "state.sqlite")  # before notes (1.0) and page names (1.1)
    old.executescript(
        "CREATE TABLE checks (url TEXT NOT NULL, checked_at REAL NOT NULL, status TEXT NOT NULL,"
        " detail TEXT, http_status INTEGER, final_url TEXT, suggestion TEXT, elapsed REAL);"
    )
    old.execute("INSERT INTO checks VALUES (?, 1, 'umgezogen', 'x', 301, ?, ?, 0)", (URL, OTHER, OTHER))
    old.commit()
    old.close()
    with Store.for_profile(profile) as store:
        moved = store.verdicts()[URL].result
    assert (moved.status, moved.suggestion) == (Status.REDIRECT, OTHER)


def crash_while_writing(state: Path) -> None:
    """A program killed in the middle of a write leaves a journal that a reader must roll back."""
    code = (
        "import os, sqlite3\n"
        f"c = sqlite3.connect({str(state)!r}, isolation_level=None)\n"
        "c.execute('PRAGMA cache_size=1')\n"
        "c.execute('BEGIN')\n"
        "c.execute(\"INSERT INTO ignored VALUES ('https://crash.example/')\")\n"
        "c.executemany(\"INSERT INTO checks (url, checked_at, status) VALUES (?, ?, 'ok')\","
        " [(f'https://x{i}.example/' + 'y' * 500, i) for i in range(3000)])\n"
        "os._exit(0)\n"
    )
    subprocess.run([sys.executable, "-c", code], check=True)
    assert state.with_name("state.sqlite-journal").stat().st_size > 0


def test_a_folder_left_by_a_crash_is_merged_as_it_was_before_the_crash(tmp_path: Path, monkeypatch) -> None:
    data = tmp_path / "data" / "bookmark-doctor"
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = profile_at(tmp_path)
    ino = profile.places.stat().st_ino
    old_state(data, f"work-49-{ino}", checked=10, ignored="https://a.example/", planned="older", mtime=100)
    newest = old_state(data, f"work-48-{ino}", checked=20, ignored="https://b.example/", planned="latest", mtime=200)
    crash_while_writing(newest / "state.sqlite")
    os.utime(newest / "state.sqlite", (200, 200))
    before = (newest / "state.sqlite").read_bytes(), (newest / "state.sqlite-journal").read_bytes()
    with Store.for_profile(profile) as store:
        assert set(store.verdicts()) == {f"https://work-49-{ino}.example/", f"https://work-48-{ino}.example/"}
        assert store.ignored() == {"https://a.example/", "https://b.example/"}  # without the half write
        assert set(store.pending()) == {"latest"}
    kept = newest.with_name(f"{newest.name}.old")
    assert ((kept / "state.sqlite").read_bytes(), (kept / "state.sqlite-journal").read_bytes()) == before
    assert sorted(p.name for p in state_folder(profile).iterdir()) == ["backups", "state.sqlite"]


def test_a_write_protected_file_left_by_a_crash_is_merged_too(tmp_path: Path, monkeypatch) -> None:
    data = tmp_path / "data" / "bookmark-doctor"
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = profile_at(tmp_path)
    newest = old_state(data, f"work-48-{profile.places.stat().st_ino}", checked=20, ignored="i", planned="g", mtime=200)
    crash_while_writing(newest / "state.sqlite")
    (newest / "state.sqlite").chmod(0o444)
    with Store.for_profile(profile) as store:
        assert set(store.pending()) == {"g"}


def assert_merge_stops(profile: Profile, *untouched: Path) -> None:
    """The start fails with a message, no state folder appears, the old folders stay as they were."""
    from bookmark_doctor import store as store_module

    with pytest.raises(store_module.OldStateError):
        Store.profile_dir(profile)
    assert not state_folder(profile).exists()
    assert all(folder.is_dir() for folder in untouched)


def test_a_damaged_old_file_stops_the_start(tmp_path: Path, monkeypatch) -> None:
    data = tmp_path / "data" / "bookmark-doctor"
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = profile_at(tmp_path)
    ino = profile.places.stat().st_ino
    good = old_state(data, f"work-48-{ino}", checked=20, ignored="i", planned="g", mtime=200)
    broken = data / f"work-49-{ino}"
    broken.mkdir()
    (broken / "state.sqlite").write_bytes(b"not a database" * 100)
    assert_merge_stops(profile, good, broken)


def test_an_old_file_with_damaged_pages_stops_the_start(tmp_path: Path, monkeypatch) -> None:
    data = tmp_path / "data" / "bookmark-doctor"
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = profile_at(tmp_path)
    damaged = old_state(data, f"work-49-{profile.places.stat().st_ino}", checked=10, ignored="j", planned="h", mtime=100)
    with Store(damaged / "state.sqlite") as store:  # enough rows for several pages
        store.record([result(Status.OK, n, url=f"https://{n}.example/") for n in range(2000)])
    raw = bytearray((damaged / "state.sqlite").read_bytes())
    raw[4096 * 2:4096 * 3] = b"\xff" * 4096  # the header page stays intact
    (damaged / "state.sqlite").write_bytes(bytes(raw))
    assert_merge_stops(profile, damaged)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no POSIX permissions on folders")
def test_an_unreadable_old_file_stops_the_start_until_it_can_be_read(tmp_path: Path, monkeypatch) -> None:
    data = tmp_path / "data" / "bookmark-doctor"
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = profile_at(tmp_path)
    locked = old_state(data, f"work-48-{profile.places.stat().st_ino}", checked=20, ignored="j", planned="h", mtime=200)
    backups = locked / "backups"
    for path in (locked / "state.sqlite", backups / f"places-{locked.name}.sqlite", backups, locked):
        path.chmod(0)
        try:
            assert_merge_stops(profile)
        finally:
            path.chmod(0o700)
    with Store.for_profile(profile) as store:
        assert set(store.pending()) == {"h"}


def test_a_busy_old_file_stops_the_start_and_is_merged_the_next_time(tmp_path: Path, monkeypatch) -> None:
    from bookmark_doctor import store as store_module

    monkeypatch.setattr(store_module, "_BUSY_WAIT", 0.1)
    data = tmp_path / "data" / "bookmark-doctor"
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = profile_at(tmp_path)
    ino = profile.places.stat().st_ino
    older = old_state(data, f"work-49-{ino}", checked=10, ignored="i", planned="old-delete", mtime=100)
    busy = old_state(data, f"work-48-{ino}", checked=20, ignored="j", planned="latest", mtime=200)
    holder = sqlite3.connect(busy / "state.sqlite")
    holder.execute("BEGIN EXCLUSIVE")
    assert_merge_stops(profile, older, busy)
    holder.rollback()
    holder.close()
    os.utime(busy / "state.sqlite", (200, 200))
    with Store.for_profile(profile) as store:
        assert set(store.pending()) == {"latest"}


def test_nobody_can_write_an_old_file_while_it_is_copied(tmp_path: Path, monkeypatch) -> None:
    from bookmark_doctor import store as store_module

    data = tmp_path / "data" / "bookmark-doctor"
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = profile_at(tmp_path)
    folder = old_state(data, f"work-48-{profile.places.stat().st_ino}", checked=20, ignored="i", planned="g", mtime=200)
    copy = store_module.shutil.copyfile
    refused: list[str] = []

    def copy_while_someone_writes(src, dst, **kwargs):
        if Path(src).name != "state.sqlite":
            return copy(src, dst, **kwargs)
        writer = sqlite3.connect(folder / "state.sqlite", timeout=0)
        try:
            writer.execute("INSERT INTO ignored VALUES ('https://late.example/')")
            writer.commit()
        except sqlite3.OperationalError as exc:
            refused.append(str(exc))
        finally:
            writer.close()
        return copy(src, dst, **kwargs)

    monkeypatch.setattr(store_module.shutil, "copyfile", copy_while_someone_writes)
    Store.profile_dir(profile)
    assert refused and all("locked" in r for r in refused)


def test_a_full_disk_while_merging_stops_the_start(tmp_path: Path, monkeypatch) -> None:
    from bookmark_doctor import store as store_module

    data = tmp_path / "data" / "bookmark-doctor"
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = profile_at(tmp_path)
    folder = old_state(data, f"work-48-{profile.places.stat().st_ino}", checked=20, ignored="i", planned="g", mtime=200)
    with Store(folder / "state.sqlite") as store:
        store.record([result(Status.OK, n, url=f"https://{n}.example/" + "y" * 500) for n in range(500)])
    real = store_module.Store.__init__

    def small_disk(self, path):
        real(self, path)
        if path.parent.name.endswith(".merging"):
            self.conn.execute("PRAGMA max_page_count = 10")

    monkeypatch.setattr(store_module.Store, "__init__", small_disk)
    assert_merge_stops(profile, folder)


def test_a_writer_during_the_copy_of_a_crashed_file_stops_the_start(tmp_path: Path, monkeypatch) -> None:
    """With a crash journal nobody holds a lock, so a change during the copy must be noticed."""
    from bookmark_doctor import store as store_module

    data = tmp_path / "data" / "bookmark-doctor"
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = profile_at(tmp_path)
    folder = old_state(data, f"work-48-{profile.places.stat().st_ino}", checked=20, ignored="i", planned="g", mtime=200)
    crash_while_writing(folder / "state.sqlite")
    copy = store_module.shutil.copyfile
    wrote: list[bool] = []

    def copy_while_someone_writes(src, dst, **kwargs):
        if Path(src).name == "state.sqlite" and not wrote:
            writer = sqlite3.connect(folder / "state.sqlite", timeout=0)
            writer.execute("INSERT INTO ignored VALUES ('https://late.example/')")
            writer.commit()
            writer.close()
            wrote.append(True)
        return copy(src, dst, **kwargs)

    monkeypatch.setattr(store_module.shutil, "copyfile", copy_while_someone_writes)
    assert_merge_stops(profile, folder)
    monkeypatch.setattr(store_module.shutil, "copyfile", copy)
    with Store.for_profile(profile) as store:  # the next start finds a file at rest
        assert "https://late.example/" in store.ignored()


def test_a_failure_to_make_the_merged_file_stops_the_start(tmp_path: Path, monkeypatch) -> None:
    from bookmark_doctor import store as store_module

    data = tmp_path / "data" / "bookmark-doctor"
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = profile_at(tmp_path)
    folder = old_state(data, f"work-48-{profile.places.stat().st_ino}", checked=20, ignored="i", planned="g", mtime=200)
    real = store_module.Store.__init__

    def full(self, path):
        if path.parent.name.endswith(".merging"):
            raise sqlite3.OperationalError("database or disk is full")
        real(self, path)

    monkeypatch.setattr(store_module.Store, "__init__", full)
    assert_merge_stops(profile, folder)


def test_a_rename_that_fails_after_the_merge_does_not_stop_the_start(tmp_path: Path, monkeypatch) -> None:
    from bookmark_doctor import store as store_module

    data = tmp_path / "data" / "bookmark-doctor"
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = profile_at(tmp_path)
    ino = profile.places.stat().st_ino
    first = old_state(data, f"work-49-{ino}", checked=10, ignored="i", planned="h", mtime=100)
    second = old_state(data, f"work-48-{ino}", checked=20, ignored="j", planned="g", mtime=200)
    real = store_module._free_name

    def refuse_first(folder, suffix):
        if folder == first:
            raise OSError("read-only folder")
        return real(folder, suffix)

    monkeypatch.setattr(store_module, "_free_name", refuse_first)
    with Store.for_profile(profile) as store:
        assert len(store.verdicts()) == 2
    assert first.is_dir() and not second.exists()


def test_a_folder_with_only_backups_gives_its_backups(tmp_path: Path, monkeypatch) -> None:
    data = tmp_path / "data" / "bookmark-doctor"
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = profile_at(tmp_path)
    folder = data / f"work-48-{profile.places.stat().st_ino}"
    (folder / "backups").mkdir(parents=True)
    (folder / "backups" / "places-1.sqlite").write_bytes(b"backup")
    with Store.for_profile(profile) as store:
        assert store.verdicts() == {}
    assert (state_folder(profile) / "backups" / "places-1.sqlite").read_bytes() == b"backup"
    assert not folder.exists()


def test_a_relative_data_home_is_ignored(monkeypatch) -> None:
    from bookmark_doctor.store import data_dir

    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    default = data_dir()
    monkeypatch.setenv("XDG_DATA_HOME", "relative/dir")
    assert data_dir() == default


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no POSIX permissions on folders")
def test_a_leftover_that_cannot_be_removed_stops_the_start(tmp_path: Path, monkeypatch) -> None:
    data = tmp_path / "data" / "bookmark-doctor"
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = profile_at(tmp_path)
    folder = old_state(data, f"work-48-{profile.places.stat().st_ino}", checked=20, ignored="i", planned="g", mtime=200)
    leftover = state_folder(profile).with_name(f"{state_folder(profile).name}.merging")
    (leftover / "inner").mkdir(parents=True)
    (leftover / "inner" / "file").write_bytes(b"x")
    leftover.chmod(0o500)  # its content cannot be deleted
    try:
        assert_merge_stops(profile, folder)
    finally:
        leftover.chmod(0o700)
    with Store.for_profile(profile) as store:
        assert set(store.pending()) == {"g"}


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no POSIX permissions on folders")
def test_an_unreadable_profile_folder_stops_the_start(tmp_path: Path, monkeypatch) -> None:
    data = tmp_path / "data" / "bookmark-doctor"
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = profile_at(tmp_path)
    folder = old_state(data, f"work-48-{profile.places.stat().st_ino}", checked=20, ignored="i", planned="g", mtime=200)
    profile.path.chmod(0)
    try:
        assert_merge_stops(profile, folder)
    finally:
        profile.path.chmod(0o700)
    with Store.for_profile(profile) as store:
        assert set(store.pending()) == {"g"}


def test_an_empty_old_file_counts_as_a_folder_without_data(tmp_path: Path, monkeypatch) -> None:
    data = tmp_path / "data" / "bookmark-doctor"
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    profile = profile_at(tmp_path)
    folder = data / f"work-48-{profile.places.stat().st_ino}"
    folder.mkdir(parents=True)
    (folder / "state.sqlite").write_bytes(b"")  # a crash before the first write
    with Store.for_profile(profile) as store:
        assert store.verdicts() == {}
    assert not folder.exists()
