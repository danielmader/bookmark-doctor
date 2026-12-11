"""Check whether bookmarked pages still exist, without crying wolf.

A page counts as dead only on hard evidence: the domain is gone, or the server
answers 404/410, or the domain is parked. Refused access, captchas, slow
servers and server errors get their own classes, so they can be looked at in a
real browser instead of being deleted.
"""

import asyncio
import html
import ipaddress
import re
import socket
import time
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from enum import StrEnum
from html.parser import HTMLParser
from typing import NamedTuple, Self
from urllib.parse import urlsplit, urlunsplit

import httpx

from bookmark_doctor import search
from bookmark_doctor.i18n import Msg, msg, render
from bookmark_doctor.urls import host_of, within

Resolver = Callable[[str], Awaitable[list[str]]]

BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "de,en-US;q=0.7,en;q=0.3",
    "Upgrade-Insecure-Requests": "1",
}
_BODY_LIMIT = 64 * 1024
REFUSED = frozenset({403, 429, 999})  # 999: LinkedIn's "no bots"; 401 asks for a login
NOT_FOUND = frozenset({404, 410})
_BOT_HEADERS = ("cf-mitigated", "x-datadome", "x-amzn-waf-action", "x-sucuri-block")
_BOT_BODY = (
    "just a moment...", "challenge-platform", "cf-browser-verification", "attention required! | cloudflare",
    "captcha", "ddos-guard", "are you a robot", "access denied", "verify you are human", "bot protection",
)
_PARKED_BODY = (
    "domain is for sale", "this domain may be for sale", "buy this domain", "domain name is for sale",
    "sedoparking", "parkingcrew", "bodis.com", "domain steht zum verkauf", "diese domain kaufen",
    "hugedomains.com", "afternic", "dan.com/buy-domain", "this domain has expired",
    "domain is parked", "parked domain",
)
# A parking page shows little text, whatever its scripts weigh; an article that mentions one of the
# names above shows a lot.
_PARKED_TEXT_MAX = 4 * 1024
# What bot checks tell the reader. Challenge pages sent with 200 are small, and real pages can
# load the same scripts, so their visible text counts only on small pages. On a large page only a
# title with a phrase that only bot checks use counts: of 1718 pages of 16 KB or more in one real
# profile, only a bot check had any challenge phrase in its title (2026-12-08).
# Only bot checks say these; the others also stand in ordinary titles ("Airport security check").
BOT_CHECK_PHRASES = (
    "just a moment", "nur einen moment", "attention required", "client challenge", "challenge validation",
    "are you a robot", "verify you are human", "verifying you are human", "browser wird überprüft",
    "browser wird geprüft", "checking your browser", "making sure you're not a bot", "verifying your request",
    "press & hold", "incapsula incident", "ddos-guard",
)
CHALLENGE_PHRASES = (
    *BOT_CHECK_PHRASES, "security check", "sicherheitsüberprüfung", "has been denied",
    "ungewöhnlichen datenverkehr", "unusual traffic", "anfrage wurde blockiert", "request was blocked",
    "request blocked", "zugriff verweigert", "access denied",
)
_CHALLENGE_MAX = 16 * 1024
READER_HEAD = 300  # characters of visible text that count; further down, words like "blocked" are content
_NAME_MAX = 300  # characters of a page title or site name worth keeping
_HIDDEN = re.compile(r"<(script|style)\b.*?</\1>", re.DOTALL)
_TAG = re.compile(r"<[^>]*>")
# GoDaddy parks a domain with a near-empty page whose script jumps to /lander, its sales page.
_PARKING_LANDER = re.compile(r"""location(?:\.href)?\s*=\s*["'][^"']*/lander\b""")
_LANDER_MAX = 4 * 1024
# A small page that says its own domain is for sale or parked, in a sentence about the domain.
_SELLS_ITSELF_MAX = 8 * 1024
_OWN_DOMAIN = (
    (
        r"{own}\s+(?:is|ist|steht)\s+(?:(?:now|currently|jetzt|derzeit|nun)\s+)?(?:für\s+\S+(?:\s+\S+)?\s+)?"
        r"(zum verkauf|for sale)\b"
    ),
    r"(zum verkauf|for sale)\s*:\s*{own}",
    r"{own}\s+(?:is|has been)\s+(?:(?:now|currently)\s+)?(parked)\b",
    r"{own}\s+wird\s+[^\n]{{0,60}}?\b(geparkt)\b",
)
_PARKED_HOSTS = ("sedo.com", "dan.com", "hugedomains.com", "afternic.com", "parkingcrew.net", "bodis.com")
NOT_FOUND_TITLE = re.compile(r"\b404\b|not found|nicht gefunden")
ONLINE_PROBES = ("https://www.mozilla.org/", "https://www.wikipedia.org/", "https://www.debian.org/")
_LOCAL_SUFFIXES = (".local", ".lan", ".home", ".internal", ".fritz.box", ".localdomain")
_CGNAT = ipaddress.ip_network("100.64.0.0/10")  # Tailscale and carrier NAT


class Status(StrEnum):
    DEAD = "tot"
    PARKED = "geparkt"
    SOFT404 = "startseite"
    REDIRECT = "umgezogen"
    HTTP_ONLY = "nur-http"
    ERROR = "fehler"
    TIMEOUT = "langsam"
    BLOCKED = "botschutz"
    LOCAL = "lokal"
    SKIPPED = "übersprungen"
    OK = "ok"


GONE = {Status.DEAD, Status.PARKED}
FIXABLE = {Status.REDIRECT, Status.HTTP_ONLY}
UNCLEAR = {Status.SOFT404, Status.ERROR, Status.TIMEOUT, Status.BLOCKED, Status.LOCAL}
SECOND_OPINION = frozenset({Status.BLOCKED, Status.ERROR})  # a headless Firefox may judge these again


@dataclass(frozen=True)
class CheckResult:
    url: str
    status: Status
    notes: tuple[Msg, ...] = ()
    http_status: int | None = None
    final_url: str | None = None
    suggestion: str | None = None
    checked_at: float = 0.0
    elapsed: float = 0.0
    legacy_detail: str = ""  # checks stored before notes existed
    page_title: str = ""
    site_name: str = ""  # og:site_name, the name a site gives itself

    @property
    def detail(self) -> str:
        return render(self.notes) if self.notes else self.legacy_detail


@dataclass(frozen=True)
class Fetched:
    final_url: str
    status_code: int
    history: tuple[tuple[int, str], ...]
    headers: dict[str, str]
    body: str


def _is_local(host: str, addresses: Iterable[str] = ()) -> bool:
    if "." not in host or host.endswith(_LOCAL_SUFFIXES):
        return True
    for addr in addresses:
        try:
            ip = ipaddress.ip_address(addr)
        except ValueError:
            continue
        if ip.is_private or ip.is_loopback or ip.is_link_local or (ip.version == 4 and ip in _CGNAT):
            return True
    return False


def _same_page(a: str, b: str) -> bool:
    pa, pb = urlsplit(a), urlsplit(b)
    return (pa.scheme, pa.netloc.lower(), pa.path.rstrip("/"), pa.query) == (
        pb.scheme, pb.netloc.lower(), pb.path.rstrip("/"), pb.query,
    )


def _canonical(url: str) -> tuple[str, str, str]:
    """URL without scheme and www., to spot pure http→https / www moves."""
    p = urlsplit(url)
    host = p.netloc.lower().removeprefix("www.")
    return host, p.path.rstrip("/"), p.query


Notes = tuple[Msg, ...]


def visible_text(lowered: str) -> str:
    return html.unescape(_TAG.sub(" ", _HIDDEN.sub(" ", lowered)))


def one_line(text: str, limit: int | None = _NAME_MAX) -> str:
    """Text as one short line, the way a title bar shows it."""
    return " ".join(text.split())[:limit]


class _PageNames(HTMLParser):
    """The first <title> outside an <svg> (an icon's title) that closes; a cut-off one would take in the page."""

    def __init__(self) -> None:
        super().__init__()
        self.title: str | None = None
        self.site = ""
        self._draft: str | None = None
        self._svg = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "svg":
            self._svg += 1
        elif tag == "body":
            self._svg = 0  # an icon left open in the head
        elif tag == "title" and self.title is None and not self._svg:
            self._draft = ""
        elif tag == "meta" and not self.site:
            values = {k: v or "" for k, v in attrs}
            if "og:site_name" in (values.get("property"), values.get("name")):
                self.site = values.get("content", "")

    def handle_endtag(self, tag: str) -> None:
        if tag == "svg":
            self._svg = max(0, self._svg - 1)
        elif tag == "title" and self._draft is not None:
            self.title, self._draft = self._draft, None

    def handle_data(self, data: str) -> None:
        if self._draft is not None:
            self._draft += data


def page_names(body: str, limit: int | None = _NAME_MAX) -> tuple[str, str]:
    """The page's title and the name the site gives itself (og:site_name), as a reader sees them."""
    parser = _PageNames()
    parser.feed(body)
    parser.close()
    return one_line(parser.title or "", limit), one_line(parser.site, limit)


def bot_marker(text: str) -> str | None:
    """What marks an error page as a bot check's, if anything."""
    return next((m for m in _BOT_BODY if m in text), None)


def challenge_phrase(text: str, phrases: tuple[str, ...] = CHALLENGE_PHRASES) -> str | None:
    text = text.replace("’", "'")  # a typographic apostrophe, as in "you’re"
    return next((p for p in phrases if p in text), None)


def _challenge(lowered: str, title: str) -> str | None:
    """What marks a page as a bot check, if anything: its title, or on a small page its first words."""
    if len(lowered) >= _CHALLENGE_MAX:
        return challenge_phrase(title, BOT_CHECK_PHRASES)
    if "_incapsula_resource" in lowered:
        return "_incapsula_resource"
    return challenge_phrase(f"{title}\n{' '.join(visible_text(lowered).split())[:READER_HEAD]}")


def parked_marker(url: str, lowered: str) -> str | None:
    """What marks the page as a parked domain or one for sale, if anything."""
    if len(lowered) < _LANDER_MAX and _PARKING_LANDER.search(lowered):
        return "/lander"
    host = host_of(url)
    text = visible_text(lowered)
    if host and len(lowered) < _SELLS_ITSELF_MAX:
        # the host on its own (www. allowed), not part of a longer name such as notexample.com or
        # example.com.other.example
        own = rf"(?<![\w.-])(?:www\.)?{re.escape(host)}(?![\w-]|\.\w)"
        for pattern in _OWN_DOMAIN:
            if m := re.search(pattern.format(own=own), text):
                return m[1]
    if len(text) >= _PARKED_TEXT_MAX:
        return None
    return next((m for m in _PARKED_BODY if m in lowered), None)


# Paths that still name a home page: a language first, then an index file or "home".
_LANGUAGES = (
    "ar|bg|ca|cs|da|de|el|en|es|et|fi|fr|he|hi|hr|hu|id|is|it|ja|ko|lt|lv|nl|no|pl|pt|ro|ru|sk|sl|sv|th|tr|uk|vi|zh"
)
_HOME_PATH = re.compile(
    rf"(?:/(?:{_LANGUAGES})(?:[-_](?:[a-z]{{2}}|hans|hant))?)?(?:/home)?(?:/index\.\w+)?/?", re.IGNORECASE,
)


def _is_home(url: str) -> bool:
    p = urlsplit(url)
    return p.path in ("", "/") and not p.query


def _origin(url: str) -> tuple[str, str, int | None]:
    """Scheme, host and port as the request saw them: punycode, no default port."""
    u = httpx.URL(url)
    return u.scheme, u.raw_host.decode("ascii").lower(), u.port


def _home_of(url: str) -> str:
    p = urlsplit(url)
    return urlunsplit((p.scheme, p.netloc, "/", "", ""))


def sent_home(url: str, final_url: str) -> bool:
    """A link deep into a site that ends on its bare home page: the page itself is gone."""
    link, final = urlsplit(url), urlsplit(final_url)
    deep = link.path not in ("", "/") and (bool(link.query) or not _HOME_PATH.fullmatch(link.path))
    return deep and final.path in ("", "/") and not final.query


def classify(url: str, f: Fetched, searching: bool = False) -> tuple[Status, Notes, str | None]:
    """Decide status, detail and suggested URL from one completed GET.

    `searching`: `url` asks a search bookmark's site for a word (`search.address`). Then a 404 or a
    "not found" title may only mean that nothing matched the word.
    """
    code = f.status_code
    body = f.body.lower()
    if code in NOT_FOUND:
        return Status.SOFT404 if searching else Status.DEAD, (msg("note.http", code=code),), None
    bot_header = next((h for h in _BOT_HEADERS if h in f.headers), None)
    bot_body = bot_marker(body) if code >= 400 else None
    if code == 401:
        return Status.BLOCKED, (msg("note.login"),), None
    if code in REFUSED or (code >= 400 and (bot_header or bot_body)):
        why = bot_header or bot_body
        note = msg("note.http_bot", code=code, marker=why) if why else msg("note.http_refused", code=code)
        return Status.BLOCKED, (note,), None
    if code >= 400:
        return Status.ERROR, (msg("note.http", code=code),), None
    title = page_names(f.body, limit=None)[0].lower()  # "not found" may stand at the end of a long title
    challenge = _challenge(body, title)
    if challenge:
        return Status.BLOCKED, (msg("note.http_bot", code=code, marker=challenge),), None
    final_host = (urlsplit(f.final_url).hostname or "").lower()
    parked = parked_marker(url, body)
    if parked or any(within(final_host, h) for h in _PARKED_HOSTS):
        return Status.PARKED, (msg("note.parked", marker=parked or final_host),), None
    if not searching and NOT_FOUND_TITLE.search(title):
        return Status.SOFT404, (msg("note.soft404_title"),), None
    if not f.history or _same_page(url, f.final_url):
        return Status.OK, (), None
    if sent_home(url, f.final_url):
        return Status.SOFT404, (msg("note.to_home", url=f.final_url),), None
    if not searching and _is_home(url) and _origin(url)[1].removeprefix("www.") == _origin(f.final_url)[1].removeprefix("www."):
        # A home page that sends visitors on to a language or start page of its own site stays the
        # bookmark; such paths are not wanted in bookmarks (Mad, 2026-12-08). A new scheme or www is.
        if _origin(url) == _origin(f.final_url):
            return Status.OK, (msg("note.home_forwards", url=f.final_url),), None
        home = _home_of(f.final_url)
        return Status.REDIRECT, (msg("note.moved", url=home),), home
    permanent = all(hop in (301, 308) for hop, _ in f.history)
    if permanent or _canonical(url) == _canonical(f.final_url):
        return Status.REDIRECT, (msg("note.moved", url=f.final_url),), f.final_url
    return Status.OK, (msg("note.temp_redirect", url=f.final_url),), None


async def _system_resolve(host: str) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return [str(info[4][0]) for info in infos]


def _client(transport: httpx.AsyncBaseTransport | None, verify: bool = True) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        http2=transport is None, follow_redirects=True, max_redirects=10,
        headers=BROWSER_HEADERS, transport=transport, verify=verify,
    )


class _Pacer:
    """Lets new hosts start at most `rate` per second.

    Every new host costs DNS queries (A and AAAA). Resolvers such as Pi-hole
    refuse a client that sends more than 1000 queries a minute, which cuts DNS
    for the whole machine, so a run must stay well below that.
    """

    def __init__(self, rate: float) -> None:
        self.rate = rate
        self._interval = 1 / rate
        self._next = 0.0
        self._lock = asyncio.Lock()
        self._seen: set[str] = set()

    async def admit(self, host: str) -> None:
        if host in self._seen:
            return
        self._seen.add(host)
        async with self._lock:
            now = time.monotonic()
            wait = max(0.0, self._next - now)
            self._next = max(now, self._next) + self._interval
        if wait:
            await asyncio.sleep(wait)

    def slow_down(self) -> None:
        """Halve the pace after the resolver pushed back (floor: one host per 2 s)."""
        self.rate = max(self.rate / 2, 0.5)
        self._interval = 1 / self.rate


def _gaierror(exc: BaseException) -> socket.gaierror | None:
    """The getaddrinfo failure behind an httpx.ConnectError, if any."""
    seen = exc
    while seen is not None:
        if isinstance(seen, socket.gaierror):
            return seen
        seen = seen.__cause__ or seen.__context__
    return None


_DNS_GONE = {socket.EAI_NONAME, getattr(socket, "EAI_NODATA", socket.EAI_NONAME)}


class Outcome(NamedTuple):
    status: Status
    notes: Notes
    code: int | None = None
    final: str | None = None
    suggestion: str | None = None
    page_title: str = ""
    site_name: str = ""


def searched_with_a_word(url: str, result: CheckResult) -> bool:
    """False for a search bookmark's result from before such bookmarks were asked with a word.

    Those were skipped, or opened with a literal %s; they say nothing about the search now.
    """
    return not (search.is_template(url) and search.checkable(url)) or any(
        n.key == "note.search_probe" for n in result.notes
    )


def told_for_the_search(template: str, notes: Notes) -> Notes:
    """The notes of asking a search bookmark's site for the test word, in the bookmark's terms.

    The test word shows as the placeholder, and a note says that the test word was asked.
    """
    told = (Msg(n.key, tuple((k, search.back(v, template)) for k, v in n.args)) for n in notes)
    return (*told, ASKED)


ASKED = msg("note.search_probe", word=search.PROBE)


def _from_probe(template: str, o: Outcome) -> Outcome:
    """The outcome of asking a search bookmark's site for the test word, told for the bookmark itself."""
    notes = told_for_the_search(template, o.notes)
    o = o._replace(
        final=o.final and search.back(o.final, template), page_title=search.back(o.page_title, template),
    )
    if o.suggestion is None:
        return o._replace(notes=notes)
    moved = search.template_of(o.suggestion, template)
    if moved is None:
        return o._replace(status=Status.SOFT404, notes=(msg("note.search_lost", url=o.suggestion), ASKED), suggestion=None)
    if moved == template:  # only the spelling of the search words changed
        return o._replace(status=Status.OK, notes=(ASKED,), suggestion=None)
    return o._replace(notes=notes, suggestion=moved)


def _answers(o: Outcome) -> bool:
    """A fallback word found something: the search works, wherever it now lives."""
    return o.status in (Status.OK, Status.REDIRECT)


def _failed(exc: Exception) -> Outcome:
    return Outcome(Status.ERROR, (msg("note.http_error", error=f"{type(exc).__name__}: {exc}"),))


class Checker:
    def __init__(
        self, *, timeout: float = 15, retry_timeout: float = 40, concurrency: int = 16,
        per_host: int = 2, new_hosts_per_second: float = 2, dns_backoff: float = 70,
        dns_retries: int = 2, transport: httpx.AsyncBaseTransport | None = None,
        resolve: Resolver = _system_resolve,
    ) -> None:
        self.timeout, self.retry_timeout = timeout, retry_timeout
        self._resolve = resolve
        self._global = asyncio.Semaphore(concurrency)
        self._per_host_limit = per_host
        self._hosts: dict[str, asyncio.Semaphore] = {}
        self._pacer = _Pacer(new_hosts_per_second)
        self._dns_backoff, self._dns_retries = dns_backoff, dns_retries
        self._dns_ok = asyncio.Event()
        self._dns_ok.set()
        self._client = _client(transport)
        # Only to see whether a page behind a certificate error exists at all.
        self._unverified = _client(transport, verify=False)

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self._client.aclose()
        await self._unverified.aclose()

    async def online(self) -> bool:
        """At least one well-known site answers, so failures mean the links, not our network."""
        results = await asyncio.gather(*(self.check(u) for u in ONLINE_PROBES))
        return any(r.status in (Status.OK, Status.REDIRECT) for r in results)

    async def check_many(
        self, urls: Iterable[str], on_result: Callable[[CheckResult], None] | None = None,
    ) -> list[CheckResult]:
        async def one(url: str) -> CheckResult:
            result = await self.check(url)
            if on_result:
                on_result(result)
            return result

        return list(await asyncio.gather(*(one(u) for u in dict.fromkeys(urls))))

    async def check(self, url: str) -> CheckResult:
        started = time.time()
        try:
            parts = urlsplit(url)
            host = parts.hostname or ""
        except ValueError as exc:  # e.g. a broken IPv6 host; one such bookmark must not end the run
            return CheckResult(url, Status.ERROR, _failed(exc).notes, checked_at=started)
        if parts.scheme not in ("http", "https") or not host:
            return CheckResult(url, Status.SKIPPED, (msg("note.not_web"),), checked_at=started)
        if not search.checkable(url):
            return CheckResult(url, Status.SKIPPED, (msg("note.search_template"),), checked_at=started)
        await self._pacer.admit(host)
        async with self._global, self._hosts.setdefault(host, asyncio.Semaphore(self._per_host_limit)):
            for attempt in range(self._dns_retries + 1):
                await self._dns_ok.wait()
                try:
                    outcome = await self._attempt(url, host)
                except (httpx.InvalidURL, UnicodeError) as exc:
                    # httpx, idna (a UnicodeError) or the resolver cannot read the address; one such
                    # bookmark must not end the run
                    outcome = _failed(exc)
                if outcome is not None:
                    break
                if attempt < self._dns_retries:  # a pause holds every task, so only before another try
                    self._pause_dns()
            else:
                outcome = Outcome(Status.ERROR, (msg("note.dns_trouble"),))
        if search.is_template(url) and ASKED not in outcome.notes:
            # failed before any page (no DNS, an address httpx cannot read): it was asked all the same
            outcome = outcome._replace(notes=(*outcome.notes, ASKED))
        return CheckResult(
            url, outcome.status, outcome.notes, outcome.code, outcome.final, outcome.suggestion,
            started, time.time() - started, page_title=outcome.page_title, site_name=outcome.site_name,
        )

    def _pause_dns(self) -> None:
        """The resolver said "try later": every task waits, instead of hammering it."""
        if not self._dns_ok.is_set():
            return
        self._pacer.slow_down()
        self._dns_ok.clear()
        asyncio.get_running_loop().call_later(self._dns_backoff, self._dns_ok.set)

    async def _attempt(self, url: str, host: str) -> Outcome | None:
        """One attempt; None means a temporary DNS failure worth retrying.

        A search bookmark asks for the test word. When that gets 404 or 410, a fallback word only
        tells whether the search answers at all; nothing else is taken from its answer.
        """
        if not search.is_template(url):
            return await self._check(url, host)
        probe = await self._check(search.address(url), host, searching=True)
        if probe is None:
            return None
        if probe.code in NOT_FOUND:
            for word in search.FALLBACK_WORDS:
                other = await self._check(search.address(url, word), host, searching=True)
                if other is None:
                    return None
                if _answers(other):
                    note = msg("note.search_answers", code=probe.code, word=word)
                    return Outcome(Status.OK, (note, ASKED), probe.code)
        return _from_probe(url, probe)

    async def _check(self, url: str, host: str, searching: bool = False) -> Outcome | None:
        """One attempt; None means a temporary DNS failure worth retrying."""
        try:
            fetched = await self._fetch_with_retry(url)
        except httpx.TimeoutException:
            status = Status.LOCAL if await self._local(host) else Status.TIMEOUT
            return Outcome(status, (msg("note.no_answer", seconds=f"{self.retry_timeout:.0f}"),))
        except (httpx.ConnectError, httpx.RemoteProtocolError) as exc:
            dns = _gaierror(exc)
            if dns is not None:
                if dns.errno not in _DNS_GONE:
                    return None
                if _is_local(host):
                    return Outcome(Status.LOCAL, (msg("note.unresolvable", host=host),))
                return Outcome(Status.DEAD, (msg("note.no_domain", host=host),))
            if "CERTIFICATE_VERIFY_FAILED" in str(exc):
                outcome = await self._behind_cert_error(url, host, str(exc), searching)
                if outcome:
                    return outcome
            if url.startswith("https://"):
                fallback = await self._http_fallback(url, searching)
                if fallback:
                    return fallback
            status = Status.LOCAL if await self._local(host) else Status.ERROR
            return Outcome(status, (msg("note.connect_failed", error=exc),))
        except httpx.HTTPError as exc:
            return _failed(exc)
        status, detail, suggestion = classify(url, fetched, searching)
        return Outcome(status, detail, fetched.status_code, fetched.final_url, suggestion, *page_names(fetched.body))

    async def _behind_cert_error(self, url: str, host: str, error: str, searching: bool) -> Outcome | None:
        """Judge the page itself; Firefox completes chains the server leaves out."""
        try:
            fetched = await self._fetch(url, self.timeout, client=self._unverified)
        except httpx.HTTPError:
            return None
        status, notes, suggestion = classify(url, fetched, searching)
        reason = error.split("certificate verify failed:")[-1].split("(_ssl")[0].strip()
        if "unable to get local issuer" in reason:
            note = msg("note.cert_chain")
        elif _is_local(host):
            note = msg("note.cert_local", reason=reason)
        elif status is Status.OK:
            return Outcome(Status.ERROR, (msg("note.cert_warns", reason=reason),), fetched.status_code, fetched.final_url)
        else:
            note = msg("note.cert", reason=reason)
        return Outcome(status, (*notes, note), fetched.status_code, fetched.final_url, suggestion)

    async def _local(self, host: str) -> bool:
        """Only asked after a failure, to keep DNS traffic low."""
        if _is_local(host):
            return True
        try:
            return _is_local(host, await self._resolve(host))
        except OSError:
            return False

    async def _http_fallback(self, url: str, searching: bool) -> Outcome | None:
        plain = urlunsplit(urlsplit(url)._replace(scheme="http"))
        try:
            fetched = await self._fetch(plain, self.timeout)
        except httpx.HTTPError:
            return None
        status, _, _ = classify(plain, fetched, searching)
        if status is not Status.OK:
            return None
        return Outcome(Status.HTTP_ONLY, (msg("note.http_only"),), fetched.status_code, fetched.final_url, plain)

    async def _fetch_with_retry(self, url: str) -> Fetched:
        try:
            return await self._fetch(url, self.timeout)
        except httpx.TimeoutException:
            return await self._fetch(url, self.retry_timeout)

    async def _fetch(self, url: str, timeout: float, client: httpx.AsyncClient | None = None) -> Fetched:
        async def go() -> Fetched:
            async with (client or self._client).stream("GET", url, timeout=timeout) as resp:
                body = b""
                if "html" in resp.headers.get("content-type", ""):
                    async for chunk in resp.aiter_bytes():
                        body += chunk
                        if len(body) >= _BODY_LIMIT:
                            break
                return Fetched(
                    str(resp.url), resp.status_code,
                    tuple((h.status_code, str(h.url)) for h in resp.history),
                    {k.lower(): v for k, v in resp.headers.items()},
                    body.decode(resp.encoding or "utf-8", "replace"),
                )

        try:
            return await asyncio.wait_for(go(), timeout * 2)
        except TimeoutError:
            raise httpx.ReadTimeout(f"more than {timeout * 2:.0f} s") from None
