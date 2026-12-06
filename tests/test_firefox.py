import asyncio
import json
import time
from collections.abc import Collection
from pathlib import Path

import pytest

from bookmark_doctor import actions, firefox
from bookmark_doctor.checker import CheckResult, Status
from bookmark_doctor.firefox import Marionette, PageView, judge
from bookmark_doctor.store import Store


def view(title: str, text: str = "Some text.", final: str = "https://example.com/") -> PageView:
    return PageView(title=title, text=text, final_url=final)


@pytest.mark.parametrize(("page", "status"), [
    (view("Example shop – shoes and more"), Status.OK),
    (view("Nur einen Moment…", "Sicherheitsüberprüfung wird durchgeführt"), Status.BLOCKED),
    (view("Client Challenge", "Enter the characters seen in the image below"), Status.BLOCKED),
    (view("Da ist etwas schiefgelaufen", "Ihre Anfrage wurde blockiert."), Status.BLOCKED),
    (view("404 | Example Corp"), Status.SOFT404),
    (view("Seite nicht gefunden"), Status.SOFT404),
    (view("Example Sheets: Anmelden", "E-Mail oder Telefonnummer"), Status.BLOCKED),
    (view("example.com steht zum Verkauf"), Status.PARKED),
    (view("", "example.com wird kostenlos von einem Anbieter geparkt."), Status.PARKED),
    (view("Car sharing", "Zum Verkauf: example.com Sie können die Domain hier kaufen."), Status.PARKED),
])
def test_judge_reads_the_page_a_reader_sees(page: PageView, status: Status) -> None:
    result = judge("https://example.com/", page, checked_at=1)
    assert result is not None
    assert result.status is status
    assert firefox.seen_in_firefox(result)


@pytest.mark.parametrize("page", [None, view("", ""), view("example.com", "  ")])
def test_an_empty_or_missing_page_gives_no_verdict(page: PageView | None) -> None:
    assert judge("https://example.com/", page, checked_at=1) is None


async def fake_marionette(pages: dict[str, dict], failing: Collection[str] = ()):
    """A tiny server that speaks Marionette's framing: hello, then [0, id, name, params] → [1, id, error, result]."""
    current = {"url": "about:blank"}

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        def send(obj) -> None:
            data = json.dumps(obj).encode()
            writer.write(str(len(data)).encode() + b":" + data)

        send({"applicationType": "gecko", "marionetteProtocol": 3})
        while True:
            try:
                size = int((await reader.readuntil(b":"))[:-1])
            except asyncio.IncompleteReadError:
                return
            _, msg_id, name, params = json.loads(await reader.readexactly(size))
            if name == "WebDriver:Navigate":
                current["url"] = params["url"]
                error = {"error": "timeout", "message": "slow"} if params["url"] in failing else None
                send([1, msg_id, error, None])
            elif name == "WebDriver:ExecuteScript":
                send([1, msg_id, None, {"value": pages.get(current["url"], {"title": "", "final": "", "text": ""})}])
            else:
                send([1, msg_id, None, {}])
            await writer.drain()

    return await asyncio.start_server(handle, "127.0.0.1", 0)


def test_marionette_client_reports_title_text_and_final_url() -> None:
    pages = {
        "https://example.com/a": {"title": "A page", "final": "https://example.com/a2", "text": "Hello", "uri": "x"},
        "https://example.com/err": {"title": "Problem", "final": "", "text": "Hmm.", "uri": "about:neterror?e=x"},
    }

    async def go():
        server = await fake_marionette(pages, failing={"https://example.com/a"})
        port = server.sockets[0].getsockname()[1]
        async with server:
            client = await Marionette.connect(port, settle=0)
            try:
                urls = ("https://example.com/a", "https://example.com/none", "https://example.com/err")
                return [await client.look(u) for u in urls]
            finally:
                await client.close()

    seen, empty, error_page = asyncio.run(go())
    assert seen == PageView(title="A page", text="Hello", final_url="https://example.com/a2")
    assert empty == PageView(title="", text="", final_url="")
    assert error_page is None  # Firefox's own "could not load" page says nothing about the link


def test_flatpak_firefox_is_preferred_and_native_is_the_fallback(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(firefox.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(firefox, "flatpak_available", lambda: True)
    cmd = firefox.firefox_command(tmp_path)
    assert cmd[:3] == ["flatpak", "run", firefox.FLATPAK_APP] and "--headless" in cmd and str(tmp_path) in cmd

    monkeypatch.setattr(firefox, "flatpak_available", lambda: False)
    cmd = firefox.firefox_command(tmp_path)
    assert cmd[0] == "firefox" and "--headless" in cmd

    monkeypatch.setattr(firefox.shutil, "which", lambda name: None)
    with pytest.raises(RuntimeError):
        firefox.firefox_command(tmp_path)


class FakeViewer:
    def __init__(self, pages: dict[str, PageView | None]) -> None:
        self.pages = pages

    async def look(self, url: str) -> PageView | None:
        return self.pages.get(url)


def fake_firefox(pages: dict[str, PageView | None]):
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def open_firefox():
        yield FakeViewer(pages)

    return open_firefox


def test_firefox_verdicts_are_stored_and_survive_the_next_plain_check(tmp_path: Path, monkeypatch) -> None:
    store = Store(tmp_path / "state.sqlite")
    fine, gone, silent = "https://fine.example/", "https://gone.example/", "https://silent.example/"
    store.record([CheckResult(u, Status.BLOCKED, checked_at=1) for u in (fine, gone, silent)])
    pages = {fine: view("Fine page"), gone: view("404 Not Found"), silent: None}

    seen = []
    results = asyncio.run(actions.verify_in_firefox(store, [fine, gone, silent], seen.append, fake_firefox(pages)))
    assert [r.status for r in results] == [Status.OK, Status.SOFT404]
    assert len(seen) == 3  # progress for every link, even without a verdict
    verdicts = store.verdicts()
    assert (verdicts[fine].result.status, verdicts[silent].result.status) == (Status.OK, Status.BLOCKED)

    class StillBlocked:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return None

        async def online(self) -> bool:
            return True

        async def check_many(self, urls, on_result=None):
            return [CheckResult(u, Status.BLOCKED, checked_at=later) for u in urls]

    later = time.time() + 1000  # after the Firefox verdicts
    monkeypatch.setattr(actions, "Checker", StillBlocked)
    asyncio.run(actions.check_and_record(store, [fine, gone, silent]))
    verdicts = store.verdicts()
    assert verdicts[fine].result.status is Status.OK
    assert verdicts[gone].result.status is Status.SOFT404
    assert verdicts[silent].result.checked_at == later  # no Firefox verdict to keep


@pytest.fixture
def blocked_profile(db, places_path: Path, monkeypatch):
    from bookmark_doctor.profiles import find_profile

    monkeypatch.setenv("XDG_DATA_HOME", str(places_path.parent / "data"))
    db.bookmark("https://shy.example/", tags=("x",))
    db.bookmark("https://open.example/", tags=("x",))
    db.conn.close()
    profile = find_profile(str(places_path.parent))  # the profile -p resolves to, with its state folder
    Store.for_profile(profile).record([
        CheckResult("https://shy.example/", Status.BLOCKED, checked_at=1),
        CheckResult("https://open.example/", Status.OK, checked_at=1),
    ])
    return profile


def spy_on_firefox(monkeypatch) -> list[str]:
    asked: list[str] = []

    async def fake_verify(store, urls, on_result=None):
        asked.extend(urls)
        return []

    monkeypatch.setattr(actions, "verify_in_firefox", fake_verify)
    return asked


def test_firefox_command_opens_only_the_links_with_bot_protection(blocked_profile, monkeypatch, capsys) -> None:
    from bookmark_doctor import cli

    asked = spy_on_firefox(monkeypatch)
    assert cli.main(["-p", str(blocked_profile.path), "firefox"]) == 0
    assert asked == ["https://shy.example/"]


def test_f_in_the_tui_opens_the_visible_links_with_bot_protection(blocked_profile, monkeypatch) -> None:
    from bookmark_doctor.tui import BookmarkDoctor

    asked = spy_on_firefox(monkeypatch)

    async def go(category: str):
        app = BookmarkDoctor(blocked_profile, category)
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            await pilot.press("f")
            await pilot.pause()

    asyncio.run(go("ok"))
    assert asked == []
    asyncio.run(go("all"))
    assert asked == ["https://shy.example/"]
