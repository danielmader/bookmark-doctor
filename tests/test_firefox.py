import asyncio
import contextlib
import os
import signal
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

import fake_firefox as marionette_fake
import pytest

from bookmark_doctor import actions, firefox, search
from bookmark_doctor.checker import CheckResult, Status
from bookmark_doctor.firefox import Marionette, PageView, judge
from bookmark_doctor.i18n import render
from bookmark_doctor.search import FALLBACK_WORDS, PROBE
from bookmark_doctor.store import Store


def view(title: str, text: str = "Some text.", final: str = "https://example.com/", code: int = 0) -> PageView:
    return PageView(title=title, text=text, final_url=final, http_status=code)


@pytest.mark.parametrize(("page", "status"), [
    (view("Example shop – shoes and more"), Status.OK),
    (view("Nur einen Moment…", "Sicherheitsüberprüfung wird durchgeführt"), Status.BLOCKED),
    (view("Client Challenge", "Enter the characters seen in the image below"), Status.BLOCKED),
    (view("Da ist etwas schiefgelaufen", "Ihre Anfrage wurde blockiert."), Status.BLOCKED),
    (view("404 | Example Corp"), Status.SOFT404),
    (view("Seite nicht gefunden"), Status.SOFT404),
    (view("Example Sheets: Anmelden", "E-Mail oder Telefonnummer"), Status.BLOCKED),
    (view("example.com steht zum Verkauf"), Status.PARKED),
    (view("Car sharing", "Zum Verkauf: example.com Sie können die Domain hier kaufen."), Status.PARKED),
    (view("", "example.com wird kostenlos von Registrar.example geparkt. Diese Domain erwerben."), Status.PARKED),
    (view("Houses for sale in Springfield"), Status.OK),
    (view("Domain kaufen | Example Registrar"), Status.OK),
    (view("Boats", "example.com – used boats for sale"), Status.OK),
    (view("Parkhaus am Markt", "Hier wird geparkt, 24 Stunden am Tag."), Status.OK),
    (view("Access to this page has been denied", "Press & Hold to confirm you are a human"), Status.BLOCKED),
    (view("Request unsuccessful", "Request unsuccessful. Incapsula incident ID: 123"), Status.BLOCKED),
    (view("Example", "Checking your browser before accessing example.com."), Status.BLOCKED),
])
def test_judge_reads_the_page_a_reader_sees(page: PageView, status: Status) -> None:
    result = judge("https://example.com/", page, checked_at=1)
    assert result is not None
    assert result.status is status
    assert firefox.seen_in_firefox(result)


def test_a_deep_link_that_lands_on_the_home_page_is_gone() -> None:
    url = "https://example.com/news/item-1"
    home = judge(url, view("Example News", final="https://example.com/"), checked_at=1)
    assert home is not None and home.status is Status.SOFT404
    same = judge(url, view("Item 1", final=url), checked_at=1)
    assert same is not None and same.status is Status.OK
    login = judge(url, view("Sign in | Example", final="https://example.com/"), checked_at=1)
    assert login is not None and login.status is Status.BLOCKED  # the page may exist behind the login


@pytest.mark.parametrize("page", [None, view("", ""), view("example.com", "  ")])
def test_an_empty_or_missing_page_gives_no_verdict(page: PageView | None) -> None:
    assert judge("https://example.com/", page, checked_at=1) is None


def test_a_page_without_text_is_judged_by_a_title_that_matches_the_bookmark() -> None:
    bare = view("Example Agency – Interactive Quiz", "  ")
    result = judge("https://example.com/", bare, checked_at=1, titles=("Other", "Example Agency | Quiz"))
    assert result is not None and result.status is Status.OK
    assert judge("https://example.com/", bare, checked_at=1, titles=("Widgetpro | Shop",)) is None
    blocked = judge("https://example.com/", view("Just a moment...", ""), checked_at=1, titles=("Just a moment",))
    assert blocked is not None and blocked.status is Status.BLOCKED


@pytest.mark.parametrize(("page", "status"), [
    (view("502 Bad Gateway", "502 Bad Gateway nginx", code=502), Status.ERROR),
    (view("Example Domain", "Example text.", code=503), Status.ERROR),
    (view("", "", code=503), Status.ERROR),  # an error says enough even without text
    (view("Example Domain", "Example text.", code=400), Status.ERROR),
    (view("Example Domain", "Example text.", code=404), Status.SOFT404),
    (view("Example Domain", "Example text.", code=410), Status.SOFT404),
    (view("Just a moment...", "Checking your browser before accessing example.com.", code=503), Status.BLOCKED),
    (view("Just a moment...", "", code=503), Status.BLOCKED),
    (view("403 Forbidden", "403 Forbidden nginx", code=403), Status.BLOCKED),
    (view("Example Domain", "Example text.", code=403), Status.BLOCKED),
    (view("Too Many Requests", "Too Many Requests", code=429), Status.BLOCKED),
    (view("Example Domain", "", code=403), Status.BLOCKED),  # judged without text: Firefox was turned away
    (view("", "", code=999), Status.BLOCKED),
    (view("Example Domain", "Example text.", code=200), Status.OK),
    (view("Example Domain", "Example text.", code=0), Status.OK),  # Firefox did not say
])
def test_judge_reads_the_http_status_firefox_got(page: PageView, status: Status) -> None:
    result = judge("https://example.com/", page, checked_at=1)
    assert result is not None and result.status is status
    assert firefox.seen_in_firefox(result)


def test_a_refused_page_names_the_code_firefox_got() -> None:
    result = judge("https://example.com/", view("Example Domain", "Example text.", code=429), checked_at=1)
    assert result is not None and result.notes[0].key == "note.firefox_refused"
    assert dict(result.notes[0].args) == {"code": "429"}


def test_a_login_firefox_is_asked_for_counts_as_a_login() -> None:
    result = judge("https://example.com/", view("401 Authorization Required", "", code=401), checked_at=1)
    assert result is not None and result.status is Status.BLOCKED
    assert result.notes[0].key == "note.firefox_login"


def test_judge_keeps_the_title_firefox_showed() -> None:
    result = judge("https://example.com/", view("  Example shop –\n shoes "), checked_at=1)
    assert result is not None and result.page_title == "Example shop – shoes"


async def started(handler) -> tuple[asyncio.Server, int]:
    srv = await asyncio.start_server(handler, "127.0.0.1", 0)
    return srv, srv.sockets[0].getsockname()[1]


async def look_all(handler, urls: list[str]) -> list[PageView | None]:
    srv, port = await started(handler)
    async with srv:
        client = await Marionette.connect(port, settle=0)
        try:
            return [await client.look(u) for u in urls]
        finally:
            await client.close()


def test_marionette_client_reports_title_text_final_url_and_http_status() -> None:
    pages = {
        "https://example.com/a": {
            "title": "A page", "final": "https://example.com/a2", "text": "Hello", "uri": "x", "status": 200,
        },
        "https://example.com/err": {"title": "Problem", "final": "", "text": "Hmm.", "uri": "about:neterror?e=x"},
        "https://example.com/odd": {"title": "Odd", "final": "", "text": "Hi", "uri": "x", "status": None},
    }

    urls = ["https://example.com/a", "https://example.com/none", "https://example.com/err", "https://example.com/odd"]
    seen, empty, error_page, odd = asyncio.run(look_all(marionette_fake.server(pages, slow={urls[0]}), urls))
    assert seen == PageView(title="A page", text="Hello", final_url="https://example.com/a2", http_status=200)
    assert empty == PageView(title="", text="", final_url="https://example.com/none")
    assert error_page is None  # Firefox's own "could not load" page says nothing about the link
    assert odd is not None and odd.http_status == 0


def test_a_link_that_never_loads_does_not_show_the_previous_page() -> None:
    pages = {"https://example.com/a": {"title": "A page", "final": "https://example.com/a", "text": "Hi", "uri": "x"}}
    urls = ["https://example.com/a", "https://example.com/stuck"]
    seen, stale = asyncio.run(look_all(marionette_fake.server(pages, stuck={urls[1]}), urls))
    assert seen is not None and stale is None


def test_firefox_going_away_stops_the_run_with_a_message(tmp_path: Path) -> None:
    store = Store(tmp_path / "state.sqlite")
    urls = ["https://example.com/a", "https://example.com/b"]

    async def go():
        srv, port = await started(marionette_fake.server({}, dies_on={urls[1]}))
        async with srv:
            client = await Marionette.connect(port, settle=0)

            @asynccontextmanager
            async def open_firefox():
                yield client

            return await actions.verify_in_firefox(store, urls, None, open_firefox)

    with pytest.raises(firefox.FirefoxGone):
        asyncio.run(go())


def test_firefox_opens_a_search_bookmark_with_the_test_word(tmp_path: Path) -> None:
    template, in_host, page = "https://example.com/search?q=%s", "https://%s.example.com/", "https://example.com/"
    looked: list[str] = []

    class Viewer:
        async def look(self, url: str) -> PageView | None:
            looked.append(url)
            return view("Example", final=url)

    @asynccontextmanager
    async def open_firefox():
        yield Viewer()

    store = Store(tmp_path / "s.sqlite")
    asyncio.run(actions.verify_in_firefox(store, [template, in_host, page], None, open_firefox))
    assert looked == [f"https://example.com/search?q={PROBE}", page]
    assert store.verdicts()[template].result.status is Status.OK


def test_firefox_asks_a_real_word_when_the_test_word_is_not_found(tmp_path: Path) -> None:
    template = "https://example.com/search?q=%s"
    looked: list[str] = []

    class Viewer:
        async def look(self, url: str) -> PageView | None:
            looked.append(url)
            return view(f"Words: {url}", final=url, code=404 if PROBE in url else 200)

    @asynccontextmanager
    async def open_firefox():
        yield Viewer()

    store = Store(tmp_path / "s.sqlite")
    asyncio.run(actions.verify_in_firefox(store, [template], None, open_firefox))
    assert looked == [search.address(template), search.address(template, FALLBACK_WORDS[0])]
    result = store.verdicts()[template].result
    assert (result.status, result.suggestion) == (Status.OK, None)
    assert "note.search_answers" in [n.key for n in result.notes]
    assert FALLBACK_WORDS[0] not in render(result.notes[:1])  # the page of the fallback word is not shown


def test_a_firefox_verdict_on_a_search_tells_the_word_and_where_it_landed(tmp_path: Path) -> None:
    template = "https://example.com/search?q=%s"

    class Viewer:
        async def look(self, url: str) -> PageView | None:
            return view("Results", final=url.replace("example.com", "search.example.com"))

    @asynccontextmanager
    async def open_firefox():
        yield Viewer()

    (result,) = asyncio.run(actions.verify_in_firefox(Store(tmp_path / "s.sqlite"), [template], None, open_firefox))
    assert result.final_url == "https://search.example.com/search?q=%s"
    assert "note.search_probe" in [n.key for n in result.notes]


def test_firefox_keeps_the_test_word_page_when_a_later_word_shows_nothing(tmp_path: Path) -> None:
    template = "https://example.com/search?q=%s"

    class Viewer:
        async def look(self, url: str) -> PageView | None:
            return view("Nothing here", final=url, code=404) if PROBE in url else None

    @asynccontextmanager
    async def open_firefox():
        yield Viewer()

    (result,) = asyncio.run(actions.verify_in_firefox(Store(tmp_path / "s.sqlite"), [template], None, open_firefox))
    assert result.status is Status.SOFT404


def test_firefox_keeps_the_test_word_page_when_a_later_word_shows_no_text(tmp_path: Path) -> None:
    template = "https://example.com/search?q=%s"

    class Viewer:
        async def look(self, url: str) -> PageView | None:
            if PROBE in url:
                return view("Nothing here", final=url, code=404)
            return view("Loading", "", final=url, code=200)  # nothing to judge yet

    @asynccontextmanager
    async def open_firefox():
        yield Viewer()

    (result,) = asyncio.run(actions.verify_in_firefox(Store(tmp_path / "s.sqlite"), [template], None, open_firefox))
    assert result.status is Status.SOFT404


def test_a_firefox_verdict_on_a_search_shows_the_title_with_the_placeholder(tmp_path: Path) -> None:
    template = "https://example.com/search?q=%s"

    class Viewer:
        async def look(self, url: str) -> PageView | None:
            return view(f"Results for {PROBE}", final=url)

    @asynccontextmanager
    async def open_firefox():
        yield Viewer()

    (result,) = asyncio.run(actions.verify_in_firefox(Store(tmp_path / "s.sqlite"), [template], None, open_firefox))
    assert result.page_title == "Results for %s"


def test_a_firefox_verdict_on_a_search_names_the_page_as_a_template(tmp_path: Path) -> None:
    template = "https://example.com/search?q=%s"

    class Viewer:
        async def look(self, url: str) -> PageView | None:
            return view("", "Some results", final=url)

    @asynccontextmanager
    async def open_firefox():
        yield Viewer()

    (result,) = asyncio.run(actions.verify_in_firefox(Store(tmp_path / "s.sqlite"), [template], None, open_firefox))
    assert render(result.notes[:1]) == "Firefox shows the page: https://example.com/search?q=%s"


def test_a_firefox_verdict_on_a_search_from_before_searches_were_asked_is_not_kept(tmp_path: Path) -> None:
    store = Store(tmp_path / "state.sqlite")
    template = "https://example.com/search?q=%s"
    old = firefox.judge(template, view("Blocked", "Ihre Anfrage wurde blockiert."), checked_at=1)
    assert old is not None
    store.record([old])
    asyncio.run(actions.check_and_record(store, [template], open_checker=plain_check_ends(2, Status.ERROR)))
    assert store.verdicts()[template].result.status is Status.ERROR


@pytest.mark.parametrize("title", ["Nichts gefunden", "Suche: nicht gefunden", "Search – not found"])
def test_a_search_page_that_found_nothing_is_ok_in_firefox(title: str) -> None:
    result = judge("https://example.com/search?q=%s", view(title, final=f"https://example.com/search?q={PROBE}"))
    assert result is not None and result.status is Status.OK


def test_no_links_start_no_firefox(tmp_path: Path) -> None:
    def must_not_start():
        raise AssertionError("Firefox started")

    assert asyncio.run(actions.verify_in_firefox(Store(tmp_path / "s.sqlite"), [], None, must_not_start)) == []


def fake_process(monkeypatch, tmp_path: Path, command: list[str]) -> Path:
    """Start `command` instead of Firefox; throwaway profiles go below the returned folder."""
    parent = tmp_path / "profiles"
    parent.mkdir()
    monkeypatch.setattr(firefox, "install_kind", lambda: "native")
    monkeypatch.setattr(firefox, "profile_parent", lambda install: parent)
    monkeypatch.setattr(firefox, "firefox_command", lambda profile, install=None: [*command, "--profile", str(profile)])
    return parent


FAKE = [sys.executable, str(Path(__file__).with_name("fake_firefox.py"))]
# Windows has no SIGKILL: os.kill(pid, sig) calls TerminateProcess with exit code sig, Process.kill with 1.
KILL, KILLED = (signal.SIGTERM, 1) if sys.platform == "win32" else (signal.SIGKILL, -signal.SIGKILL)


@pytest.fixture
def procs(monkeypatch):
    """The processes started as Firefox; any still running at the end is killed."""
    started_procs: list[asyncio.subprocess.Process] = []
    real = asyncio.create_subprocess_exec

    async def spy(*args, **kwargs):
        started_procs.append(await real(*args, **kwargs))
        return started_procs[-1]

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spy)
    yield started_procs
    for proc in started_procs:
        # the stubborn fake ignores SIGTERM; Windows raises PermissionError or OSError for one that is gone
        with contextlib.suppress(OSError):
            os.kill(proc.pid, KILL)


def test_headless_firefox_starts_reads_and_cleans_up(monkeypatch, tmp_path: Path) -> None:
    parent = fake_process(monkeypatch, tmp_path, FAKE)

    async def go():
        async with firefox.headless_firefox(settle=0) as ff:
            return await ff.look("https://example.com/")

    seen = asyncio.run(go())
    assert seen is not None and seen.title == "Example Domain"
    assert list(parent.iterdir()) == []  # the throwaway profile is gone


def test_a_firefox_that_exits_at_once_fails_fast_and_cleans_up(monkeypatch, tmp_path: Path) -> None:
    parent = fake_process(monkeypatch, tmp_path, [sys.executable, "-c", "pass"])

    async def go():
        async with firefox.headless_firefox(settle=0):
            pass

    started_at = time.monotonic()
    with pytest.raises(RuntimeError):
        asyncio.run(go())
    assert time.monotonic() - started_at < 10
    assert list(parent.iterdir()) == []


def test_a_firefox_that_never_says_hello_is_ended_and_cleaned_up(monkeypatch, tmp_path: Path, procs) -> None:
    parent = fake_process(monkeypatch, tmp_path, [*FAKE, "--silent"])
    monkeypatch.setattr(firefox, "_REPLY_LIMIT", 0.5)

    async def go():
        async with firefox.headless_firefox(settle=0):
            pass

    started_at = time.monotonic()
    with pytest.raises(RuntimeError):
        asyncio.run(go())
    assert time.monotonic() - started_at < 10
    assert procs[0].returncode is not None
    assert list(parent.iterdir()) == []


def test_a_firefox_that_ignores_quit_is_killed(monkeypatch, tmp_path: Path, procs) -> None:
    parent = fake_process(monkeypatch, tmp_path, [*FAKE, "--stubborn"])
    monkeypatch.setattr(firefox, "_QUIT_LIMIT", 0.2)
    monkeypatch.setattr(firefox, "_EXIT_LIMIT", 0.5)

    async def go():
        async with firefox.headless_firefox(settle=0) as ff:
            return await ff.look("https://example.com/")

    assert asyncio.run(go()) is not None
    assert procs[0].returncode is not None
    assert list(parent.iterdir()) == []


def test_firefox_is_killed_when_its_shutdown_is_cancelled(monkeypatch, tmp_path: Path, procs) -> None:
    parent = fake_process(monkeypatch, tmp_path, [*FAKE, "--stubborn"])
    monkeypatch.setattr(firefox, "_QUIT_LIMIT", 0.2)  # _EXIT_LIMIT stays 30 s: only the cancel can end it sooner
    real_command = Marionette.command

    async def go():
        ready, quitting = asyncio.Event(), asyncio.Event()

        async def command(self, name, params=None):
            if name == "Marionette:Quit":
                quitting.set()
            return await real_command(self, name, params)

        monkeypatch.setattr(Marionette, "command", command)

        async def use():
            async with firefox.headless_firefox(settle=0):
                ready.set()
                await asyncio.Event().wait()

        task = asyncio.create_task(use())
        await ready.wait()
        task.cancel()  # the run stops; Firefox ignores Quit
        await quitting.wait()
        await asyncio.sleep(0.5)  # past the Quit limit: now it waits for Firefox to exit
        task.cancel()  # and the app quits while it waits
        with pytest.raises(asyncio.CancelledError):
            await task
        return procs[0].returncode

    started_at = time.monotonic()
    assert asyncio.run(go()) == KILLED
    assert time.monotonic() - started_at < 10
    assert list(parent.iterdir()) == []


def test_flatpak_firefox_is_preferred_and_native_is_the_fallback(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setattr(firefox.system, "firefox_executable", lambda: "/usr/bin/firefox")
    monkeypatch.setattr(firefox.system, "flatpak_available", lambda: True)
    cmd = firefox.firefox_command(tmp_path)
    # --die-with-parent: ending `flatpak run` alone leaves the Firefox in the sandbox running
    assert cmd[:4] == ["flatpak", "run", "--die-with-parent", firefox.system.FLATPAK_APP]
    assert "--headless" in cmd and str(tmp_path) in cmd

    monkeypatch.setattr(firefox.system, "flatpak_available", lambda: False)
    cmd = firefox.firefox_command(tmp_path)
    assert cmd[0] == "/usr/bin/firefox" and "--headless" in cmd

    monkeypatch.setattr(firefox.system, "firefox_executable", lambda: None)
    with pytest.raises(RuntimeError):
        firefox.firefox_command(tmp_path)


class FakeViewer:
    def __init__(self, pages: dict[str, PageView | None]) -> None:
        self.pages = pages

    async def look(self, url: str) -> PageView | None:
        return self.pages.get(url)


def fake_firefox(pages: dict[str, PageView | None]):
    @asynccontextmanager
    async def open_firefox():
        yield FakeViewer(pages)

    return open_firefox


def plain_check_ends(at: float, status: Status = Status.BLOCKED) -> type:
    """A checker whose every plain check ends with `status`, at time `at`."""

    class SameResult:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return None

        async def online(self) -> bool:
            return True

        async def check_many(self, urls, on_result=None):
            return [CheckResult(u, status, checked_at=at) for u in urls]

    return SameResult


def test_firefox_verdicts_are_stored_and_survive_the_next_plain_check(tmp_path: Path) -> None:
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

    later = time.time() + 1000  # after the Firefox verdicts
    asyncio.run(actions.check_and_record(store, [fine, gone, silent], open_checker=plain_check_ends(later)))
    verdicts = store.verdicts()
    assert verdicts[fine].result.status is Status.OK
    assert verdicts[gone].result.status is Status.SOFT404
    assert verdicts[silent].result.checked_at == later  # no Firefox verdict to keep


def test_firefox_passes_the_bookmark_titles_to_its_judge(tmp_path: Path) -> None:
    store = Store(tmp_path / "state.sqlite")
    url = "https://quiz.example/"
    pages: dict[str, PageView | None] = {url: view("Example Agency – Interactive Quiz", "")}
    titles = {url: ("Example Agency | Quiz",)}
    (result,) = asyncio.run(actions.verify_in_firefox(store, [url], None, fake_firefox(pages), titles=titles))
    assert result.status is Status.OK


def test_a_firefox_verdict_survives_a_plain_check_that_fails_again(tmp_path: Path) -> None:
    store = Store(tmp_path / "state.sqlite")
    url = "https://flaky.example/"
    seen = judge(url, view("Fine page"), checked_at=time.time())
    assert seen is not None
    store.record([seen])
    asyncio.run(actions.check_and_record(store, [url], open_checker=plain_check_ends(time.time() + 1000, Status.ERROR)))
    assert store.verdicts()[url].result.status is Status.OK


def test_a_firefox_error_verdict_also_survives_a_plain_check_that_fails_again(tmp_path: Path) -> None:
    store = Store(tmp_path / "state.sqlite")
    url = "https://down.example/"
    seen = judge(url, view("", "", code=503), checked_at=time.time())
    assert seen is not None and seen.status is Status.ERROR
    store.record([seen])
    asyncio.run(actions.check_and_record(store, [url], open_checker=plain_check_ends(time.time() + 1000, Status.ERROR)))
    assert store.verdicts()[url].result.notes == seen.notes  # it says that Firefox got the error too


def test_an_old_firefox_verdict_gives_way_to_a_new_check(tmp_path: Path) -> None:
    store = Store(tmp_path / "state.sqlite")
    url = "https://fine.example/"
    now = time.time()
    seen = judge(url, view("Fine page"), checked_at=now - 31 * 86400)
    assert seen is not None
    store.record([seen])

    asyncio.run(actions.check_and_record(store, [url], open_checker=plain_check_ends(now)))
    assert store.verdicts()[url].result.status is Status.BLOCKED


@pytest.fixture
def blocked_profile(db, places_path: Path, monkeypatch):
    from bookmark_doctor.profiles import find_profile

    monkeypatch.setenv("XDG_DATA_HOME", str(places_path.parent / "data"))
    db.bookmark("https://shy.example/", tags=("x",))
    db.bookmark("https://open.example/", tags=("x",))
    db.bookmark("https://flaky.example/", title="Flaky Agency | Quiz", tags=("x",))
    db.conn.close()
    profile = find_profile(str(places_path.parent))  # the profile -p resolves to, with its state folder
    Store.for_profile(profile).record([
        CheckResult("https://shy.example/", Status.BLOCKED, checked_at=1),
        CheckResult("https://open.example/", Status.OK, checked_at=1),
        CheckResult("https://flaky.example/", Status.ERROR, checked_at=1),
    ])
    return profile


def spy_on_firefox(monkeypatch) -> list[str]:
    asked: list[str] = []

    async def fake_verify(store, urls, on_result=None, titles=None):
        asked.extend(urls)
        assert titles is not None and titles.keys() == set(urls)
        return []

    monkeypatch.setattr(actions, "verify_in_firefox", fake_verify)
    return asked


def test_firefox_command_opens_only_the_links_that_turn_programs_away_or_fail(blocked_profile, monkeypatch, capsys) -> None:
    from bookmark_doctor import cli

    asked = spy_on_firefox(monkeypatch)
    assert cli.main(["-p", str(blocked_profile.path), "firefox"]) == 0
    assert asked == ["https://shy.example/", "https://flaky.example/"]


def test_f_in_the_tui_opens_the_visible_links_that_turn_programs_away_or_fail(blocked_profile, monkeypatch) -> None:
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
    assert asked == ["https://shy.example/", "https://flaky.example/"]


def test_a_new_run_keeps_its_progress_bar_when_the_old_one_is_cancelled(blocked_profile, monkeypatch) -> None:
    from textual.widgets import ProgressBar

    from bookmark_doctor.tui import BookmarkDoctor

    ended = []

    async def never_done(store, urls, on_result=None, titles=None):
        try:
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0.2)  # Firefox takes a moment to quit
            ended.append(urls)
        return []

    monkeypatch.setattr(actions, "verify_in_firefox", never_done)

    async def go() -> bool:
        app = BookmarkDoctor(blocked_profile, "all")
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            await pilot.press("f")
            await pilot.pause()
            await pilot.press("f", "y")  # asked, the user stops the first run; the second one goes on
            for _ in range(100):
                await pilot.pause(0.1)
                if ended:  # the first run has quit its Firefox
                    break
            return len(ended) == 1 and app.query_one("#progress", ProgressBar).has_class("running")

    assert asyncio.run(go())


def test_verdicts_found_before_firefox_went_away_show_in_the_tui(blocked_profile, monkeypatch) -> None:
    from bookmark_doctor.tui import BookmarkDoctor

    async def first_then_gone(store, urls, on_result=None, titles=None):
        store.record([CheckResult(urls[0], Status.OK, checked_at=time.time() + 1000)])
        raise firefox.FirefoxGone("gone")

    monkeypatch.setattr(actions, "verify_in_firefox", first_then_gone)

    async def go() -> Status | None:
        app = BookmarkDoctor(blocked_profile, "all")
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            await pilot.press("f")
            await app.workers.wait_for_complete()
            return next(r.status for r in app.rows if r.bookmark.url == "https://shy.example/")

    assert asyncio.run(go()) is Status.OK


def test_the_firefox_key_is_offered_where_links_that_turn_programs_away_or_fail_are_shown(blocked_profile) -> None:
    from bookmark_doctor.tui import BookmarkDoctor

    async def go(category: str) -> bool | None:
        app = BookmarkDoctor(blocked_profile, category)
        async with app.run_test(size=(140, 30)) as pilot:
            await pilot.pause()
            return app.check_action("check_firefox", ())

    assert asyncio.run(go("blocked")) is True
    assert asyncio.run(go("error")) is True
    assert asyncio.run(go("ok")) is False
