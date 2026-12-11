"""A second opinion from a real Firefox for links that turn programs away or fail for them.

A headless Firefox in a throwaway profile opens each link, waits for scripts such as bot
checks to finish, and reports what a reader would see. It is driven through Marionette,
Firefox's own remote protocol: length-prefixed JSON over a local TCP socket.
"""

import asyncio
import contextlib
import json
import shutil
import socket
import tempfile
import time
from collections.abc import AsyncGenerator, Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, Self

from bookmark_doctor import search, system
from bookmark_doctor.checker import (
    NOT_FOUND,
    NOT_FOUND_TITLE,
    READER_HEAD,
    REFUSED,
    CheckResult,
    Status,
    bot_marker,
    challenge_phrase,
    one_line,
    parked_marker,
    sent_home,
)
from bookmark_doctor.i18n import msg, t
from bookmark_doctor.topic import LOGIN_TITLE, shares_word

SETTLE = 8.0  # seconds after loading, for bot checks and parking pages to run their scripts
_PAGE_LOAD_MS = 30_000
_LOOK_LIMIT = 60.0
_START_LIMIT = 60.0
_REPLY_LIMIT = 30.0  # for the hello and the session setup
_QUIT_LIMIT = 5.0
_EXIT_LIMIT = 30.0
_SCRIPT = """
const text = document.body ? document.body.innerText : "";
const nav = performance.getEntriesByType("navigation")[0];
return {
  title: document.title, final: location.href, text: text.slice(0, 2000), uri: document.documentURI,
  status: nav ? nav.responseStatus : 0,
};
"""


@dataclass(frozen=True)
class PageView:
    title: str
    text: str  # the start of the visible text
    final_url: str
    http_status: int = 0  # of the page shown; 0 when Firefox did not say


class Viewer(Protocol):
    async def look(self, url: str) -> PageView | None: ...


def judge(
    url: str, view: PageView | None, checked_at: float | None = None, titles: Iterable[str] = (),
) -> CheckResult | None:
    """The verdict on what Firefox showed, or None when it showed nothing to judge.

    A page without visible text is judged only when its title names a word of a bookmark title
    (`titles`), or when Firefox got an HTTP error (then judged like any other page): a title alone
    may belong to a page that has not finished loading.
    """
    if view is None:
        return None
    code = view.http_status
    if not view.text.strip() and code < 400 and not any(shares_word(title, view.title) for title in titles):
        return None
    title = view.title.lower()
    head = f"{title}\n{' '.join(view.text.split())[:READER_HEAD].lower()}"
    shown = view.title.strip() or view.final_url
    note = None
    if challenge_phrase(head) or (code >= 400 and bot_marker(head)):  # before the status: bot checks send 503
        status, key = Status.BLOCKED, "note.firefox_blocked"
    elif code == 401:
        status, key = Status.BLOCKED, "note.firefox_login"
    elif code in REFUSED:
        status, note = Status.BLOCKED, msg("note.firefox_refused", code=code)
    elif code in NOT_FOUND:  # "Seite weg?", not "tot": dead takes two plain checks a day apart
        status, key = Status.SOFT404, "note.firefox_not_found"
    elif code >= 400:
        status, note = Status.ERROR, msg("note.firefox_http_error", code=code)
    elif parked_marker(url, head):
        status, key = Status.PARKED, "note.firefox_parked"
    elif NOT_FOUND_TITLE.search(title) and not search.is_template(url):  # a search may just find nothing
        status, key = Status.SOFT404, "note.firefox_not_found"
    elif LOGIN_TITLE.search(title):  # before the home page: the link may live behind the login
        status, key = Status.BLOCKED, "note.firefox_login"
    elif view.final_url and sent_home(url, view.final_url):
        status, note = Status.SOFT404, msg("note.firefox_to_home", url=view.final_url)
    else:
        status, key = Status.OK, "note.firefox_ok"
    return CheckResult(
        url, status, (note or msg(key, title=shown),), final_url=view.final_url or None,
        checked_at=checked_at if checked_at is not None else time.time(), page_title=one_line(view.title),
    )


def seen_in_firefox(result: CheckResult) -> bool:
    return any(n.key.startswith("note.firefox_") for n in result.notes)


class MarionetteError(Exception):
    """Firefox answered a command with an error."""


class FirefoxGone(RuntimeError):
    """The connection to Firefox broke; no later command can work."""


class Marionette:
    """The few Marionette commands we need: open a page, read it."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, settle: float) -> None:
        self._reader, self._writer, self._settle = reader, writer, settle
        self._next_id = 0

    @classmethod
    async def connect(
        cls, port: int, settle: float = SETTLE, wait: float = _START_LIMIT, alive: Callable[[], bool] = lambda: True,
    ) -> Self:
        """Connect once Firefox listens; give up early when `alive` says it has exited."""
        deadline = time.monotonic() + wait
        while True:
            try:
                reader, writer = await asyncio.open_connection("127.0.0.1", port)
                break
            except OSError:
                if not alive() or time.monotonic() > deadline:
                    raise
                await asyncio.sleep(0.5)
        client = cls(reader, writer, settle)
        try:
            await asyncio.wait_for(client._read(), _REPLY_LIMIT)  # the server's hello
        except BaseException:
            await client.close()
            raise
        return client

    async def _read(self) -> Any:
        try:
            size = int((await self._reader.readuntil(b":"))[:-1])
            return json.loads(await self._reader.readexactly(size))
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, OSError, ValueError) as exc:
            raise FirefoxGone(t("err.firefox_lost", error=exc)) from exc

    async def command(self, name: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        self._next_id += 1
        data = json.dumps([0, self._next_id, name, params or {}]).encode()
        try:
            self._writer.write(str(len(data)).encode() + b":" + data)
            await self._writer.drain()
        except OSError as exc:
            raise FirefoxGone(t("err.firefox_lost", error=exc)) from exc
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
        with contextlib.suppress(MarionetteError):  # so a link that never loads cannot show the previous page
            await self.command("WebDriver:Navigate", {"url": "about:blank"})
        with contextlib.suppress(MarionetteError):  # a page that loads slowly may still show enough
            await self.command("WebDriver:Navigate", {"url": url})
        await asyncio.sleep(self._settle)
        value = (await self.command("WebDriver:ExecuteScript", {"script": _SCRIPT, "args": []})).get("value")
        if not isinstance(value, dict) or str(value.get("uri") or "").startswith("about:"):
            return None  # nothing, or Firefox's own error page
        code = value.get("status")
        return PageView(
            title=str(value.get("title") or ""), text=str(value.get("text") or ""),
            final_url=str(value.get("final") or ""), http_status=code if isinstance(code, int) else 0,
        )

    async def close(self) -> None:
        self._writer.close()
        with contextlib.suppress(OSError):
            await self._writer.wait_closed()


def install_kind() -> str:
    """Flatpak first: a `firefox` on PATH may be a wrapper around it, which cannot see a profile in /tmp."""
    if system.flatpak_available():
        return "flatpak"
    if system.firefox_executable():
        return "native"
    raise RuntimeError(t("err.no_firefox"))


def firefox_command(profile_dir: Path, install: str | None = None) -> list[str]:
    # --die-with-parent: ending `flatpak run` alone leaves the Firefox in the sandbox running
    if (install or install_kind()) == "native":
        base = [system.firefox_executable() or "firefox"]
    else:
        base = ["flatpak", "run", "--die-with-parent", system.FLATPAK_APP]
    return [*base, "--headless", "--new-instance", "--marionette", "--profile", str(profile_dir), "about:blank"]


def profile_parent(install: str) -> Path | None:
    """Where a throwaway profile goes; None: the system's temp folder.

    Flatpak's Firefox has its own /tmp, so there it is the Flatpak's folder, made if missing.
    """
    if install == "flatpak":
        parent = system.flatpak_home()
        parent.mkdir(parents=True, exist_ok=True)
        return parent
    return None


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _start_failed(exc: BaseException) -> RuntimeError:
    why = str(exc) or type(exc).__name__  # a timeout has no message
    return RuntimeError(t("err.firefox_start", error=why))


async def _start(proc: asyncio.subprocess.Process, port: int, settle: float) -> Marionette:
    try:
        client = await Marionette.connect(port, settle, alive=lambda: proc.returncode is None)
    except (OSError, TimeoutError, FirefoxGone) as exc:
        raise _start_failed(exc) from exc
    try:
        await asyncio.wait_for(client.command("WebDriver:NewSession", {}), _REPLY_LIMIT)
        await asyncio.wait_for(
            client.command("WebDriver:SetTimeouts", {"pageLoad": _PAGE_LOAD_MS, "script": 10_000}), _REPLY_LIMIT,
        )
    except (TimeoutError, FirefoxGone, MarionetteError) as exc:
        await client.close()
        raise _start_failed(exc) from exc
    except BaseException:
        await client.close()
        raise
    return client


def _end(proc: asyncio.subprocess.Process, kill: bool = False) -> None:
    if proc.returncode is None:
        with contextlib.suppress(ProcessLookupError):
            if kill:
                proc.kill()
            else:
                proc.terminate()


async def _stop(proc: asyncio.subprocess.Process, client: Marionette | None) -> None:
    """Ask Firefox to quit; a Firefox that never answered, or does not exit, is ended."""
    try:
        if client is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(client.command("Marionette:Quit", {"flags": ["eAttemptQuit"]}), _QUIT_LIMIT)
            await client.close()
        else:
            _end(proc)
    finally:
        try:
            await asyncio.wait_for(proc.wait(), _EXIT_LIMIT)
        except TimeoutError:
            _end(proc, kill=True)
            await proc.wait()
        except asyncio.CancelledError:  # the app quits while Firefox shuts down: do not leave it running
            _end(proc, kill=True)
            await proc.wait()
            raise


def write_prefs(profile: Path, port: int, extra: dict[str, object] | None = None) -> None:
    """The user.js of a throwaway profile: Marionette on `port`, no first-run questions, and `extra`."""
    prefs: dict[str, object] = {
        "marionette.port": port,
        "browser.shell.checkDefaultBrowser": False,
        "datareporting.policy.dataSubmissionEnabled": False,
        **(extra or {}),
    }
    (profile / "user.js").write_text(
        "".join(f"user_pref({json.dumps(name)}, {json.dumps(value)});\n" for name, value in prefs.items()),
        encoding="utf-8",
    )


@contextlib.asynccontextmanager
async def firefox_on(profile: Path, install: str, port: int, settle: float = SETTLE) -> AsyncGenerator[Marionette]:
    """A headless Firefox on `profile` (its user.js names `port`); it quits, or is ended, on leaving."""
    proc = await asyncio.create_subprocess_exec(
        *firefox_command(profile, install), stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
    )
    client: Marionette | None = None
    try:
        client = await _start(proc, port, settle)
        yield client
    finally:
        await _stop(proc, client)


@contextlib.asynccontextmanager
async def headless_firefox(settle: float = SETTLE) -> AsyncGenerator[Viewer]:
    """A headless Firefox in an empty profile that is deleted afterwards; the user's profiles stay untouched."""
    install, port = install_kind(), free_port()
    profile = Path(tempfile.mkdtemp(prefix="bookmark-doctor-firefox-", dir=profile_parent(install)))
    try:
        write_prefs(profile, port)
        async with firefox_on(profile, install, port, settle) as client:
            yield client
    finally:
        shutil.rmtree(profile, ignore_errors=True)
