"""The installed Firefox itself judges what differs between systems: its profile lock and a headless look.

These tests start the real Firefox and take up to a minute each, so they run only with
BOOKMARK_DOCTOR_REAL_FIREFOX=1 (set in CI on Linux, macOS and Windows).
"""

import asyncio
import os
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from bookmark_doctor import firefox
from bookmark_doctor.places import load_bookmarks, snapshot
from bookmark_doctor.profiles import Profile, firefox_running, hold_profile_lock

pytestmark = pytest.mark.skipif(
    os.environ.get("BOOKMARK_DOCTOR_REAL_FIREFOX") != "1", reason="starts the real Firefox; set BOOKMARK_DOCTOR_REAL_FIREFOX=1",
)
LIMIT = 90.0  # seconds; a first start on a CI machine is slow


def wait_for(condition: Callable[[], bool], what: str) -> None:
    deadline = time.monotonic() + LIMIT
    while not condition():
        assert time.monotonic() < deadline, f"no {what} after {LIMIT} s"
        time.sleep(0.5)


@pytest.fixture
def profile() -> Generator[Profile]:
    """An empty profile where the installed Firefox can reach it (the Flatpak sees only its own folder)."""
    path = Path(tempfile.mkdtemp(prefix="bookmark-doctor-test-", dir=firefox.profile_parent(firefox.install_kind())))
    yield Profile("test", path)
    shutil.rmtree(path, ignore_errors=True)


@contextmanager
def running_firefox(profile: Profile) -> Generator[subprocess.Popen]:
    proc = subprocess.Popen(
        firefox.firefox_command(profile.path), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        yield proc
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def readable(profile: Profile) -> bool:
    """The tool reads the bookmarks from a copy; a new profile has its tables only after a while."""
    try:
        with snapshot(profile) as conn:
            load_bookmarks(conn)
    except (RuntimeError, sqlite3.DatabaseError):
        return False
    return True


def test_the_tool_sees_a_running_firefox_and_reads_its_bookmarks(profile: Profile) -> None:
    with running_firefox(profile) as proc:
        wait_for(lambda: firefox_running(profile), "profile lock")
        wait_for(lambda: readable(profile), "readable bookmarks")  # read while Firefox holds the file
        assert proc.poll() is None
        with pytest.raises(RuntimeError), hold_profile_lock(profile):
            pass
    wait_for(lambda: not firefox_running(profile), "release of the profile lock")


def test_firefox_keeps_out_of_a_profile_the_tool_holds(profile: Profile) -> None:
    """Firefox on Linux gives up at once; on Windows it waited the whole time (CI, 2026-12-11)."""
    with hold_profile_lock(profile), running_firefox(profile) as proc:
        deadline = time.monotonic() + LIMIT
        while proc.poll() is None and time.monotonic() < deadline:
            time.sleep(0.5)
        assert not profile.places.exists()  # a Firefox that got the profile makes it within seconds


class _Page(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = b"<html><head><title>Bookmark Doctor test page</title></head><body>Hello from the test.</body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:  # quiet: no line per request
        pass


def test_the_headless_firefox_shows_a_page() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Page)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/"

    async def look() -> firefox.PageView | None:
        async with firefox.headless_firefox(settle=0) as viewer:
            return await viewer.look(url)

    try:
        view = asyncio.run(look())
    finally:
        server.shutdown()
    assert view is not None
    assert (view.title, view.http_status) == ("Bookmark Doctor test page", 200)
    assert "Hello from the test." in view.text
