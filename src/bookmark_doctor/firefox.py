"""A second opinion from a real Firefox for links that turn programs away.

A headless Firefox in a throwaway profile opens each link, waits for scripts such as bot
checks to finish, and reports what a reader would see. It is driven through Marionette,
Firefox's own remote protocol: length-prefixed JSON over a local TCP socket.
"""

import asyncio
import contextlib
import json
import re
import shutil
import socket
import tempfile
import time
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, Self

from bookmark_doctor.browser import FLATPAK_APP, flatpak_available
from bookmark_doctor.checker import CheckResult, Status, parked_marker
from bookmark_doctor.i18n import msg, t

SETTLE = 8.0  # seconds after loading, for bot checks and parking pages to run their scripts
_PAGE_LOAD_MS = 30_000
_LOOK_LIMIT = 60.0
_START_LIMIT = 60.0
_SCRIPT = """
const text = document.body ? document.body.innerText : "";
return {title: document.title, final: location.href, text: text.slice(0, 2000), uri: document.documentURI};
"""
_CHALLENGE = re.compile(
    r"nur einen moment|just a moment|attention required|client challenge|challenge validation|security check"
    r"|sicherheitsüberprüfung|are you a robot|verify you are human|ungewöhnlichen datenverkehr|unusual traffic"
    r"|access denied|zugriff verweigert|anfrage wurde blockiert|request (was )?blocked"
)
_FOR_SALE_TITLE = re.compile(r"zum verkauf|for sale|domain kaufen|buy this domain")
_PARKED_TEXT = re.compile(r"\bgeparkt\b|\bis parked\b|parked free")
_NOT_FOUND_TITLE = re.compile(r"\b404\b|not found|nicht gefunden")
_LOGIN_TITLE = re.compile(r"\b(anmelden|anmeldung|sign in|log in|login)\b")
_HEAD = 300  # characters of visible text that count; further down, words like "blocked" are content


@dataclass(frozen=True)
class PageView:
    title: str
    text: str  # the start of the visible text
    final_url: str


class Viewer(Protocol):
    async def look(self, url: str) -> PageView | None: ...


def judge(url: str, view: PageView | None, checked_at: float | None = None) -> CheckResult | None:
    """The verdict on what Firefox showed, or None when it showed nothing to judge."""
    if view is None or not view.text.strip():  # a title alone is too little to judge by
        return None
    title = view.title.lower()
    head = f"{title}\n{view.text[:_HEAD].lower()}"
    shown = view.title.strip() or view.final_url
    if _CHALLENGE.search(head):
        status, key = Status.BLOCKED, "note.firefox_blocked"
    elif _FOR_SALE_TITLE.search(title) or _PARKED_TEXT.search(head) or parked_marker(url, head):
        status, key = Status.PARKED, "note.firefox_parked"
    elif _NOT_FOUND_TITLE.search(title):
        status, key = Status.SOFT404, "note.firefox_not_found"
    elif _LOGIN_TITLE.search(title):
        status, key = Status.BLOCKED, "note.firefox_login"
    else:
        status, key = Status.OK, "note.firefox_ok"
    return CheckResult(
        url, status, (msg(key, title=shown),), final_url=view.final_url or None,
        checked_at=checked_at if checked_at is not None else time.time(),
    )


def seen_in_firefox(result: CheckResult) -> bool:
    return any(n.key.startswith("note.firefox_") for n in result.notes)


class MarionetteError(Exception):
    pass


class Marionette:
    """The few Marionette commands we need: open a page, read it."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, settle: float) -> None:
        self._reader, self._writer, self._settle = reader, writer, settle
        self._next_id = 0

    @classmethod
    async def connect(cls, port: int, settle: float = SETTLE, wait: float = _START_LIMIT) -> Self:
        deadline = time.monotonic() + wait
        while True:
            try:
                reader, writer = await asyncio.open_connection("127.0.0.1", port)
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise
                await asyncio.sleep(0.5)
        client = cls(reader, writer, settle)
        await client._read()  # the server's hello
        return client

    async def _read(self) -> Any:
        size = int((await self._reader.readuntil(b":"))[:-1])
        return json.loads(await self._reader.readexactly(size))

    async def command(self, name: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self._next_id += 1
        data = json.dumps([0, self._next_id, name, params or {}]).encode()
        self._writer.write(str(len(data)).encode() + b":" + data)
        await self._writer.drain()
        while True:
            _, msg_id, error, result = await self._read()
            if msg_id == self._next_id:
                break
        if error:
            raise MarionetteError(error.get("message") or error.get("error") or str(error))
        return result or {}

    async def look(self, url: str) -> PageView | None:
        try:
            return await asyncio.wait_for(self._look(url), _LOOK_LIMIT)
        except (TimeoutError, MarionetteError):
            return None

    async def _look(self, url: str) -> PageView | None:
        with contextlib.suppress(MarionetteError):  # a page that loads slowly may still show enough
            await self.command("WebDriver:Navigate", {"url": url})
        await asyncio.sleep(self._settle)
        value = (await self.command("WebDriver:ExecuteScript", {"script": _SCRIPT, "args": []})).get("value")
        if not isinstance(value, dict) or str(value.get("uri") or "").startswith("about:"):
            return None  # nothing, or Firefox's own error page
        return PageView(
            title=str(value.get("title") or ""), text=str(value.get("text") or ""),
            final_url=str(value.get("final") or ""),
        )

    async def close(self) -> None:
        self._writer.close()
        with contextlib.suppress(OSError):
            await self._writer.wait_closed()


def _install() -> str:
    """Flatpak first: a `firefox` on PATH may be a wrapper around it, which cannot see a profile in /tmp."""
    if flatpak_available():
        return "flatpak"
    if shutil.which("firefox"):
        return "native"
    raise RuntimeError(t("err.no_firefox"))


def firefox_command(profile_dir: Path, install: str | None = None) -> list[str]:
    base = ["firefox"] if (install or _install()) == "native" else ["flatpak", "run", FLATPAK_APP]
    return [*base, "--headless", "--new-instance", "--marionette", "--profile", str(profile_dir), "about:blank"]


def _profile_parent(install: str) -> Path | None:
    """Flatpak's Firefox has its own /tmp, so its throwaway profile goes into its data folder."""
    if install == "flatpak":
        parent = Path.home() / ".var/app" / FLATPAK_APP
        parent.mkdir(parents=True, exist_ok=True)
        return parent
    return None


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextlib.asynccontextmanager
async def headless_firefox(settle: float = SETTLE) -> AsyncGenerator[Viewer]:
    """A headless Firefox in an empty profile that is deleted afterwards; the user's profiles stay untouched."""
    install, port = _install(), _free_port()
    profile = Path(tempfile.mkdtemp(prefix="bookmark-doctor-firefox-", dir=_profile_parent(install)))
    (profile / "user.js").write_text(
        f'user_pref("marionette.port", {port});\n'
        'user_pref("browser.shell.checkDefaultBrowser", false);\n'
        'user_pref("datareporting.policy.dataSubmissionEnabled", false);\n',
        encoding="utf-8",
    )
    proc = await asyncio.create_subprocess_exec(
        *firefox_command(profile, install), stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
    )
    client: Marionette | None = None
    try:
        try:
            client = await Marionette.connect(port, settle)
        except OSError as exc:
            raise RuntimeError(t("err.firefox_start", error=exc)) from exc
        await client.command("WebDriver:NewSession", {})
        await client.command("WebDriver:SetTimeouts", {"pageLoad": _PAGE_LOAD_MS, "script": 10_000})
        yield client
    finally:
        if client is not None:
            with contextlib.suppress(MarionetteError, OSError, asyncio.IncompleteReadError):
                await client.command("Marionette:Quit", {"flags": ["eAttemptQuit"]})
            await client.close()
        try:
            await asyncio.wait_for(proc.wait(), 30)
        except TimeoutError:
            proc.kill()
            await proc.wait()
        shutil.rmtree(profile, ignore_errors=True)
