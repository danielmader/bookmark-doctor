import asyncio
import socket
import time

import httpx
import pytest

from bookmark_doctor import search
from bookmark_doctor.checker import (
    Checker,
    CheckResult,
    Status,
    page_names,
)
from bookmark_doctor.i18n import msg
from bookmark_doctor.search import FALLBACK_WORDS, PROBE


def make_checker(handler, resolve=None, **kwargs) -> Checker:
    async def fake_resolve(host: str) -> list[str]:
        if resolve:
            return resolve(host)
        return ["93.184.215.14"]

    kwargs.setdefault("new_hosts_per_second", 1000)
    return Checker(
        transport=httpx.MockTransport(handler), resolve=fake_resolve, retry_timeout=1,
        dns_backoff=0.01, **kwargs,
    )


def run(handler, url: str, resolve=None) -> CheckResult:
    async def go():
        async with make_checker(handler, resolve) as c:
            return await c.check(url)

    return asyncio.run(go())


def dns_failure(code: int):
    """Handler that fails like httpx does when getaddrinfo fails."""

    def handler(req):
        try:
            raise socket.gaierror(code, "dns")
        except socket.gaierror as exc:
            raise httpx.ConnectError("dns", request=req) from exc

    return handler


def html(body: str, status: int = 200, headers: dict | None = None) -> httpx.Response:
    return httpx.Response(status, headers={"content-type": "text/html", **(headers or {})}, text=body)


def test_ok() -> None:
    r = run(lambda req: html("<title>Hallo</title>"), "https://example.com/a")
    assert r.status is Status.OK
    assert r.http_status == 200


@pytest.mark.parametrize("code", [404, 410])
def test_not_found_is_dead(code: int) -> None:
    assert run(lambda req: html("nope", code), "https://example.com/a").status is Status.DEAD


def test_unknown_domain_is_dead() -> None:
    r = run(dns_failure(socket.EAI_NONAME), "https://gibts-nicht.example/")
    assert r.status is Status.DEAD
    assert [n.key for n in r.notes] == ["note.no_domain"]


def test_unknown_single_label_host_is_local() -> None:
    assert run(dns_failure(socket.EAI_NONAME), "https://mynas:5000/").status is Status.LOCAL


def test_temporary_dns_failure_is_error_not_dead() -> None:
    assert run(dns_failure(socket.EAI_AGAIN), "https://example.com/").status is Status.ERROR


def test_temporary_dns_failure_pauses_and_retries() -> None:
    calls = []

    def handler(req):
        calls.append(req.url.host)
        if len(calls) == 1:
            return dns_failure(socket.EAI_AGAIN)(req)
        return html("ok")

    assert run(handler, "https://example.com/").status is Status.OK
    assert len(calls) == 2


def test_new_hosts_are_paced_but_known_hosts_are_not() -> None:
    async def go(urls):
        async with make_checker(lambda req: html("ok"), new_hosts_per_second=20) as c:
            start = time.monotonic()
            await c.check_many(urls)
            return time.monotonic() - start

    five_hosts = asyncio.run(go([f"https://h{i}.example/" for i in range(5)]))
    one_host = asyncio.run(go([f"https://h.example/{i}" for i in range(5)]))
    assert five_hosts >= 0.19
    assert one_host < 0.1


def test_cloudflare_challenge_is_bot_protection() -> None:
    def handler(req):
        return html("<title>Just a moment...</title>", 403, {"server": "cloudflare", "cf-mitigated": "challenge"})

    assert run(handler, "https://example.com/").status is Status.BLOCKED


@pytest.mark.parametrize("code", [401, 403, 429, 999])
def test_access_refused_is_bot_protection(code: int) -> None:
    assert run(lambda req: html("denied", code), "https://example.com/").status is Status.BLOCKED


@pytest.mark.parametrize("page", [
    "<html><head><title>Client Challenge</title></head><body><noscript>JavaScript is disabled</noscript></body></html>",
    "<html><head><title>Challenge Validation</title></head><body><iframe></iframe></body></html>",
    "<html><head><title>Nur einen Moment…</title></head><body>Sicherheitsüberprüfung wird durchgeführt</body></html>",
    "<html><head><title>Shop</title></head><body><h1>Ihr Browser wird überprüft...</h1></body></html>",
    "<html><head><title>Dein Browser wird geprüft!</title></head><body></body></html>",
    "<html><head><title>Making sure you&#39;re not a bot!</title></head><body></body></html>",
    "<html><head><title>Making sure you’re not a bot!</title></head><body></body></html>",
    "<html><head><title>Verifying your request | Example Guard</title></head><body></body></html>",
    (
        '<html><head><META NAME="robots" CONTENT="noindex,nofollow"><script src="/_Incapsula_Resource?x=1">'
        "</script><body></body></html>"
    ),
])
def test_a_challenge_page_sent_with_200_is_bot_protection(page: str) -> None:
    r = run(lambda req: html(page), "https://example.com/")
    assert r.status is Status.BLOCKED
    assert r.http_status == 200


def test_a_normal_page_that_merely_loads_challenge_scripts_is_ok() -> None:
    page = (
        "<html><head><title>Project home</title>"
        '<script src="/cdn-cgi/challenge-platform/scripts/jsd/main.js"></script></head>'
        f"<body>{'<p>Real content about the project.</p>' * 400}</body></html>"
    )
    assert run(lambda req: html(page), "https://example.com/").status is Status.OK


def test_login_required_is_named_as_such() -> None:
    r = run(lambda req: html("", 401), "https://example.com/doc")
    assert r.status is Status.BLOCKED
    assert [n.key for n in r.notes] == ["note.login"]


def test_server_error() -> None:
    assert run(lambda req: html("oops", 500), "https://example.com/").status is Status.ERROR


def test_parked_domain() -> None:
    body = "<html><body>This domain is for sale! Buy this domain today.</body></html>"
    assert run(lambda req: html(body), "https://example.com/").status is Status.PARKED


def test_a_parking_lander_redirect_is_parked() -> None:
    page = '<!DOCTYPE html><html><head><script>window.onload=function(){window.location.href="/lander"}</script></head></html>'
    assert run(lambda req: html(page), "https://example.com/").status is Status.PARKED


@pytest.mark.parametrize("text", [
    "example.com steht für 1000 Euro zum Verkauf!",
    "<h1>Zum Verkauf: <br>\n  example.com</h1>",
    "example.com&nbsp;steht zum Verkauf",
    "www.example.com is for sale.",
    "For sale: example.com.",
])
def test_a_small_page_offering_its_own_domain_for_sale_is_parked(text: str) -> None:
    page = f"<html><title>Car sharing</title><body>{text}</body></html>"
    assert run(lambda req: html(page), "https://www.example.com/").status is Status.PARKED


def test_a_shop_page_that_sells_things_is_not_parked() -> None:
    page = "<html><body>example.com: Fahrräder zum Verkauf und zur Miete.</body></html>" + "<p>Shop.</p>" * 1000
    assert run(lambda req: html(page), "https://example.com/").status is Status.OK


def test_a_small_page_selling_posters_is_not_parked() -> None:
    page = (
        '<html><body><a href="https://store.example.com/"><img title="The example.com store has posters for sale.">'
        "</a><p>Comic of the day.</p><footer>example.com</footer></body></html>"
    )
    assert run(lambda req: html(page), "https://example.com/1/").status is Status.OK


@pytest.mark.parametrize("text", [
    "example.com – used boats for sale",
    "example.com: cars for sale near you",
    "Houses for sale in Springfield, listed on example.com",
    "example.com is a marketplace where you can find cars for sale",
    "example.com is not for sale",
    "example.com is the leading site. Houses for sale",
    "example.com guide to parked cars",
    "example.com is about parked cars",
    "notexample.com is for sale",
    "For sale: example.com.other.example",
])
def test_a_small_page_that_sells_other_things_is_not_parked(text: str) -> None:
    page = f"<html><title>Shop</title><body><p>{text}</p></body></html>"
    assert run(lambda req: html(page), "https://example.com/").status is Status.OK


def test_a_page_that_links_to_a_lander_is_not_parked() -> None:
    page = f"<html><body>{'<p>Text.</p>' * 400}<a href=\"/lander\">Landing pages we built</a></body></html>"
    assert run(lambda req: html(page), "https://example.com/").status is Status.OK


def test_permanent_redirect_suggests_new_url() -> None:
    def handler(req):
        if req.url.host == "old.example.com":
            return httpx.Response(301, headers={"location": "https://new.example.com/page"})
        return html("ok")

    r = run(handler, "https://old.example.com/page")
    assert r.status is Status.REDIRECT
    assert r.suggestion == "https://new.example.com/page"


def test_http_to_https_redirect_is_suggested_even_if_temporary() -> None:
    def handler(req):
        if req.url.scheme == "http":
            return httpx.Response(302, headers={"location": "https://example.com/page"})
        return html("ok")

    r = run(handler, "http://example.com/page")
    assert r.status is Status.REDIRECT
    assert r.suggestion == "https://example.com/page"


def test_temporary_redirect_to_login_is_ok() -> None:
    def handler(req):
        if req.url.path == "/konto":
            return httpx.Response(302, headers={"location": "https://example.com/login?next=/konto"})
        return html("login")

    r = run(handler, "https://example.com/konto")
    assert r.status is Status.OK
    assert r.suggestion is None


def test_deep_link_redirected_to_home_page_is_soft_404() -> None:
    def handler(req):
        if req.url.path != "/":
            return httpx.Response(301, headers={"location": "https://example.com/"})
        return html("home")

    r = run(handler, "https://example.com/artikel/123")
    assert r.status is Status.SOFT404


@pytest.mark.parametrize("path", ["/de/", "/en-us", "/index.php", "/home/", "/de/index.html", "/zh-hans/", "/th/",
                                  "/home/index.php"])
def test_a_link_to_the_home_page_that_lands_on_the_home_page_is_not_gone(path: str) -> None:
    def handler(req):
        if req.url.path != "/":
            return httpx.Response(301, headers={"location": "https://example.com/"})
        return html("home")

    assert run(handler, f"https://example.com{path}").status is Status.REDIRECT


@pytest.mark.parametrize("path", ["/go", "/index.php?page=foo", "/de/go"])
def test_a_short_deep_link_that_lands_on_the_home_page_is_gone(path: str) -> None:
    def handler(req):
        if req.url.path != "/":
            return httpx.Response(301, headers={"location": "https://example.com/"})
        return html("home")

    assert run(handler, f"https://example.com{path}").status is Status.SOFT404


@pytest.mark.parametrize(("target", "status"), [
    ("https://sedo.com/search/details/?domain=example.com", Status.PARKED),
    ("https://www.sedo.com/", Status.PARKED),
    ("https://jordan.com/", Status.OK),  # ends in "dan.com", but is not dan.com
])
def test_a_link_that_ends_at_a_domain_marketplace_is_parked(target: str, status: Status) -> None:
    def handler(req):
        if req.url.host == "example.com":
            return httpx.Response(302, headers={"location": target})
        return html("Some page")

    assert run(handler, "https://example.com/").status is status


def test_a_challenge_written_with_html_entities_is_blocked() -> None:
    page = "<html><title>Einen Moment</title><body><p>Ihr Browser wird &uuml;berpr&uuml;ft.</p></body></html>"
    assert run(lambda req: html(page), "https://example.com/").status is Status.BLOCKED


def test_a_small_page_that_mentions_a_security_check_further_down_is_ok() -> None:
    page = f"<html><title>Club news</title><body><p>{'Our club met on Monday. ' * 20}</p>" \
        "<p>The security check at the gate was quick.</p></body></html>"
    assert run(lambda req: html(page), "https://example.com/").status is Status.OK


def test_trailing_slash_redirect_is_ok() -> None:
    def handler(req):
        if not req.url.path.endswith("/"):
            return httpx.Response(301, headers={"location": "https://example.com/docs/"})
        return html("docs")

    assert run(handler, "https://example.com/docs").status is Status.OK


SEARCH = "https://example.com/search?q=%s"


def searched(target: str | None = None, page: httpx.Response | None = None, code: int = 301):
    """A search that answers with `page`, after a redirect to `target` with the asked word in place of %s."""

    def handler(req):
        if target is not None and str(req.url).startswith("https://example.com/search?"):
            return httpx.Response(code, headers={"location": target.replace("%s", req.url.params["q"])})
        return page or html("<title>Results</title><p>No results.</p>")

    return handler


def test_a_search_bookmark_is_checked_with_a_test_word() -> None:
    asked: list[str] = []

    def handler(req):
        asked.append(str(req.url))
        return html("<title>Results</title>")

    r = run(handler, SEARCH)
    assert asked == [f"https://example.com/search?q={PROBE}"]
    assert (r.url, r.status) == (SEARCH, Status.OK)
    assert "note.search_probe" in [n.key for n in r.notes]


def test_a_moved_search_keeps_its_placeholder() -> None:
    r = run(searched("https://search.example.com/find?q=%s"), SEARCH)
    assert r.status is Status.REDIRECT
    assert r.suggestion == "https://search.example.com/find?q=%s"
    moved = next(n for n in r.notes if n.key == "note.moved")
    assert dict(moved.args)["url"] == "https://search.example.com/find?q=%s"


def test_a_moved_search_keeps_an_unescaped_placeholder() -> None:
    def handler(req):
        if req.url.host == "example.com":
            return httpx.Response(301, headers={"location": f"https://wiki.example.com/w/{PROBE}"})
        return html("<title>Wiki</title>")

    r = run(handler, "https://example.com/wiki/%S")
    assert r.suggestion == "https://wiki.example.com/w/%S"


def test_a_search_that_moved_to_https_keeps_its_placeholder() -> None:
    def handler(req):
        if req.url.scheme == "https":
            raise httpx.ConnectError("SSL: CERTIFICATE_VERIFY_FAILED", request=req)
        return html("ok")

    r = run(handler, SEARCH)
    assert (r.status, r.suggestion) == (Status.HTTP_ONLY, "http://example.com/search?q=%s")


def test_a_search_that_loses_the_search_words_is_no_move() -> None:
    r = run(searched("https://search.example.com/find"), SEARCH)
    assert (r.status, r.suggestion) == (Status.SOFT404, None)
    assert r.notes[0].key == "note.search_lost"


def test_a_search_that_lands_on_the_home_page_is_gone() -> None:
    r = run(searched("https://example.com/"), SEARCH)
    assert (r.status, r.suggestion) == (Status.SOFT404, None)


def test_a_search_that_only_changes_the_case_of_the_words_is_ok() -> None:
    def handler(req):
        if req.url.params["q"] == PROBE:
            return httpx.Response(301, headers={"location": f"https://example.com/search?q={PROBE.upper()}"})
        return html("<title>Results</title>")

    r = run(handler, SEARCH)
    assert (r.status, r.suggestion) == (Status.OK, None)  # no "moved" without a suggestion


def test_a_search_moved_only_for_a_while_stays() -> None:
    r = run(searched("https://example.com/new-search?q=%s", code=302), SEARCH)
    assert (r.status, r.suggestion) == (Status.OK, None)


@pytest.mark.parametrize("code", [404, 410])
def test_a_search_that_finds_nothing_with_404_is_not_dead(code: int) -> None:
    # some sites answer an empty result with 404; the search itself may still work
    assert run(lambda req: html("<title>No results</title>", code), SEARCH).status is Status.SOFT404


def thesaurus(fallback: httpx.Response | None = None):
    """A search that finds nothing for the test word (404) and answers the fallback words."""
    asked: list[str] = []

    def handler(req):
        word = req.url.params["q"]
        asked.append(word)
        if word == PROBE:
            return html("<title>Unknown word</title>", 404)
        return fallback or httpx.Response(301, headers={"location": f"https://example.com/words/{word}"})

    def words_page(req):
        return html("<title>Words</title>")

    def route(req):
        return words_page(req) if req.url.path.startswith("/words/") else handler(req)

    return route, asked


def test_a_search_that_answers_a_real_word_but_not_the_test_word_works() -> None:
    handler, asked = thesaurus()
    r = run(handler, SEARCH)
    assert asked == [PROBE, FALLBACK_WORDS[0]]
    assert (r.status, r.suggestion, r.http_status) == (Status.OK, None, 404)  # the code its note names
    assert msg("note.search_answers", code=404, word=FALLBACK_WORDS[0]) in r.notes


def test_a_search_that_finds_no_word_asks_every_word() -> None:
    handler, asked = thesaurus(html("<title>Nothing</title>", 404))
    r = run(handler, SEARCH)
    assert asked == [PROBE, *FALLBACK_WORDS]
    assert r.status is Status.SOFT404


def test_a_fallback_word_behind_a_bot_check_leaves_the_test_word_verdict() -> None:
    handler, _ = thesaurus(html("<title>Just a moment...</title>", 403))
    assert run(handler, SEARCH).status is Status.SOFT404


def test_a_dns_hiccup_on_a_fallback_word_asks_again() -> None:
    asked: list[str] = []

    def handler(req):
        word = req.url.params["q"]
        asked.append(word)
        if word == FALLBACK_WORDS[0] and asked.count(word) == 1:
            return dns_failure(socket.EAI_AGAIN)(req)
        return html("<title>Words</title>", 404 if word == PROBE else 200)

    r = run(handler, SEARCH)
    assert r.status is Status.OK
    assert asked.count(FALLBACK_WORDS[0]) == 2


def test_an_answer_with_a_placeholder_of_its_own_is_shown_as_it_is() -> None:
    def handler(req):
        if req.url.host == "example.com":  # a server that leaves a format string unfilled
            return httpx.Response(301, headers={"location": f"https://new.example.com/find?q={PROBE}&lang=%s"})
        return html("<title>Results</title>")

    r = run(handler, SEARCH)
    assert (r.status, r.suggestion) == (Status.SOFT404, None)
    assert r.final_url == f"https://new.example.com/find?q={PROBE}&lang=%s"  # not a template with two %s


def test_the_test_word_in_the_new_host_name_is_no_move() -> None:
    r = run(searched(f"https://{PROBE}.example/results"), SEARCH)
    assert (r.status, r.suggestion) == (Status.SOFT404, None)  # not https://%s.example/results


@pytest.mark.parametrize("title", ["Nichts gefunden – Seite nicht gefunden", "Search: not found"])
def test_a_search_page_that_found_nothing_is_ok(title: str) -> None:
    assert run(lambda req: html(f"<title>{title}</title>"), SEARCH).status is Status.OK


def test_a_search_behind_a_certificate_error_that_answers_404_is_not_dead() -> None:
    calls: list[str] = []

    def handler(req):
        calls.append(str(req.url))
        if len(calls) == 1:
            raise httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: expired", request=req)
        return html("<title>Nothing</title>", 404)

    assert run(handler, SEARCH).status is Status.SOFT404


def test_a_search_result_shows_where_it_lands_as_a_template() -> None:
    r = run(searched("https://search.example.com/find?q=%s"), SEARCH)
    assert r.final_url == "https://search.example.com/find?q=%s"


def test_a_search_that_fails_before_any_page_still_counts_as_asked() -> None:
    url = "https://xn--a.example/?q=%s"
    r = run(lambda req: html("ok"), url)
    assert r.status is Status.ERROR
    assert search.searched_with_a_word(url, r.notes)


def test_a_search_that_runs_out_of_dns_retries_still_counts_as_asked() -> None:
    r = run(dns_failure(socket.EAI_AGAIN), SEARCH)
    assert r.status is Status.ERROR
    assert search.searched_with_a_word(SEARCH, r.notes)


def test_a_search_in_the_fragment_of_a_home_page_keeps_it_on_a_move() -> None:
    def handler(req):
        if req.url.scheme == "http":
            return httpx.Response(301, headers={"location": str(req.url.copy_with(scheme="https"))})
        return html("<title>Home</title>")

    r = run(handler, "http://example.com/#q=%s")
    assert (r.status, r.suggestion) == (Status.REDIRECT, "https://example.com/#q=%s")


def test_a_phrase_search_that_moved_to_https_keeps_its_quotes() -> None:
    def handler(req):
        if req.url.scheme == "http":
            return httpx.Response(301, headers={"location": str(req.url.copy_with(scheme="https"))})
        return html("<title>Results</title>")

    r = run(handler, "http://example.com/search?q=%22%s%22")
    assert (r.status, r.suggestion) == (Status.REDIRECT, "https://example.com/search?q=%22%s%22")


def test_a_search_page_title_python_cannot_split_does_not_end_the_check() -> None:
    r = run(lambda req: html(f"<title>// [{PROBE}] results</title>"), SEARCH)
    assert (r.status, r.page_title) == (Status.OK, "// [%s] results")


def test_a_search_page_title_shows_the_placeholder() -> None:
    r = run(lambda req: html(f"<title>Results for {PROBE}</title>"), SEARCH)
    assert r.page_title == "Results for %s"


def test_an_address_python_cannot_split_does_not_end_the_run() -> None:
    async def go():
        async with make_checker(lambda req: html("<title>Fine</title>")) as c:
            return await c.check_many(["http://[bad/x", "https://example.com/"])

    results = asyncio.run(go())
    assert [r.status for r in results] == [Status.ERROR, Status.OK]


def test_a_search_with_the_placeholder_in_the_port_is_skipped() -> None:
    def handler(req):
        raise AssertionError("fetched")

    assert run(handler, "https://example.com:%s/").status is Status.SKIPPED


def test_a_search_bookmark_that_mixes_both_placeholders_is_skipped() -> None:
    def handler(req):
        raise AssertionError("fetched")

    assert run(handler, "https://example.com/%S?q=%s").status is Status.SKIPPED


def test_a_search_bookmark_with_the_placeholder_in_the_host_is_skipped() -> None:
    def handler(req):
        raise AssertionError("fetched")

    r = run(handler, "https://%s.example.com/")
    assert r.status is Status.SKIPPED
    assert r.notes[0].key == "note.search_template"


def test_timeout() -> None:
    def handler(req):
        raise httpx.ReadTimeout("slow", request=req)

    assert run(handler, "https://example.com/").status is Status.TIMEOUT


def test_https_broken_but_http_works() -> None:
    def handler(req):
        if req.url.scheme == "https":
            raise httpx.ConnectError("SSL: CERTIFICATE_VERIFY_FAILED", request=req)
        return html("ok")

    r = run(handler, "https://example.com/x")
    assert r.status is Status.HTTP_ONLY
    assert r.suggestion == "http://example.com/x"


def test_local_host_failure_is_local_not_dead() -> None:
    def handler(req):
        raise httpx.ConnectError("refused", request=req)

    r = run(handler, "https://nas.example.org:5000/files/", lambda host: ["192.168.0.10"])
    assert r.status is Status.LOCAL


def test_non_http_scheme_is_skipped() -> None:
    assert run(lambda req: html("x"), "place:sort=14").status is Status.SKIPPED


def test_soft_404_by_title() -> None:
    r = run(lambda req: html("<title>404 - Seite nicht gefunden</title>"), "https://example.com/x")
    assert r.status is Status.SOFT404


def cert_error_once(reason: str, page: str = "ok"):
    """Fail the first (verified) request like ssl does, then serve the page."""
    calls = []

    def handler(req):
        calls.append(req.url)
        if len(calls) == 1:
            raise httpx.ConnectError(f"[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: {reason}", request=req)
        return html(page)

    return handler


NAMED = '<title>Casino Royale Online Slots</title><meta property="og:site_name" content="Slots">'


def test_a_page_behind_a_certificate_error_keeps_its_title() -> None:
    r = run(cert_error_once("unable to get local issuer certificate (_ssl.c:1032)", NAMED), "https://example.com/")
    assert (r.status, r.page_title, r.site_name) == (Status.OK, "Casino Royale Online Slots", "Slots")


def test_a_page_only_on_http_keeps_its_title() -> None:
    def handler(req):
        if req.url.scheme == "https":
            raise httpx.ConnectError("refused", request=req)
        return html(NAMED)

    r = run(handler, "https://example.com/x")
    assert (r.status, r.page_title, r.site_name) == (Status.HTTP_ONLY, "Casino Royale Online Slots", "Slots")


def test_an_http_page_that_is_gone_too_is_no_way_out() -> None:
    def handler(req):
        if req.url.scheme == "https":
            raise httpx.ConnectError("refused", request=req)
        return html("gone", status=404)

    assert run(handler, "https://example.com/x").status is Status.ERROR


def test_incomplete_chain_is_ok_because_firefox_fills_it_in() -> None:
    r = run(cert_error_once("unable to get local issuer certificate (_ssl.c:1032)"), "https://example.com/")
    assert r.status is Status.OK
    assert [n.key for n in r.notes] == ["note.cert_chain"]


def test_real_certificate_problem_is_error_but_reachable() -> None:
    r = run(cert_error_once("Hostname mismatch"), "https://example.com/")
    assert r.status is Status.ERROR
    assert [n.key for n in r.notes] == ["note.cert_warns"]


def test_self_signed_local_device_is_fine() -> None:
    r = run(cert_error_once("self-signed certificate"), "https://mynas:5000/")
    assert r.status is Status.OK


@pytest.mark.parametrize(("answering", "online"), [({"www.debian.org"}, True), (set(), False)])
def test_online_means_one_well_known_site_answers(answering: set[str], online: bool) -> None:
    def handler(req):
        if req.url.host in answering:
            return html("ok")
        raise httpx.ConnectError("refused", request=req)

    async def go():
        async with make_checker(handler) as c:
            return await c.online()

    assert asyncio.run(go()) is online


def test_a_resolver_that_fails_leaves_a_failure_an_error() -> None:
    def handler(req):
        raise httpx.ConnectError("refused", request=req)

    def resolve(host):
        raise OSError("resolver gone")

    assert run(handler, "https://example.com/", resolve).status is Status.ERROR


def test_dns_refusal_halves_the_pace() -> None:
    async def go():
        async with make_checker(dns_failure(socket.EAI_AGAIN), new_hosts_per_second=10) as c:
            before = c._pacer.rate
            await c.check("https://example.com/")
            return before, c._pacer.rate

    before, after = asyncio.run(go())
    assert after <= before / 2


def test_a_url_httpx_cannot_parse_is_an_error_not_a_crash() -> None:
    assert run(lambda req: html("ok"), "https://xn--a.com/").status is Status.ERROR


def test_a_long_article_that_mentions_a_parking_service_is_not_parked() -> None:
    para = "<p>An ordinary paragraph of an article about hosting and web sites in general.</p>"
    mention = "<p>Services like Afternic and Sedo list a parked domain for you.</p>"
    page = f"<html><title>How domains are sold</title><body>{para * 300}{mention}{para * 200}</body></html>"
    assert run(lambda req: html(page), "https://blog.example.com/post").status is Status.OK


def test_a_parking_page_made_of_scripts_is_parked() -> None:
    script = f"<script src='https://img.sedoparking.com/a.js'></script><script>{'var a = 1;' * 3000}</script>"
    page = f"<html><title>example.com</title><body>{script}<p>Related searches</p></body></html>"
    assert run(lambda req: html(page), "https://example.com/").status is Status.PARKED


def test_the_last_failed_dns_attempt_does_not_pause_the_run() -> None:
    async def go():
        async with make_checker(dns_failure(socket.EAI_AGAIN), new_hosts_per_second=8, dns_retries=2) as c:
            result = await c.check("https://example.com/")
            return result.status, c._dns_ok.is_set(), c._pacer.rate

    # three attempts, a pause after the first two only
    assert asyncio.run(go()) == (Status.ERROR, True, 2)


def test_a_host_the_resolver_cannot_encode_is_an_error_not_a_crash() -> None:
    def no_answer(req):
        raise httpx.ConnectTimeout("slow", request=req)

    def cannot_encode(host: str) -> list[str]:
        raise UnicodeError("label empty or too long")

    assert run(no_answer, "https://example.com/", cannot_encode).status is Status.ERROR


def test_a_working_page_keeps_its_title_and_site_name() -> None:
    page = (
        '<head><title>Widgets &amp; More\n | Shop</title>'
        '<meta property="og:site_name" content="Example Shop"></head>'
    )
    r = run(lambda req: html(page), "https://example.com/a")
    assert r.status is Status.OK
    assert (r.page_title, r.site_name) == ("Widgets & More | Shop", "Example Shop")


@pytest.mark.parametrize(("meta", "site"), [
    ("<meta content='Example Shop' name='og:site_name'>", "Example Shop"),
    ("<meta property=og:site_name content=Example>", "Example"),
    ('<meta content="Example > Shop" property="og:site_name">', "Example > Shop"),
    ('<meta property = "og:site_name" content = "Example Shop">', "Example Shop"),
    ('<meta property="og:site_name" content="Example\nShop">', "Example Shop"),
    ('<meta data-content="wrong" property="og:site_name" content="Example Shop">', "Example Shop"),
    ('<META PROPERTY="og:site_name" CONTENT="Example &amp; Shop">', "Example & Shop"),
])
def test_the_site_name_is_read_however_its_tag_is_written(meta: str, site: str) -> None:
    assert page_names(f"<head><title>Widgets</title>{meta}</head>") == ("Widgets", site)


@pytest.mark.parametrize("meta", [
    '<meta property="og:site_name_x" content="Wrong">', '<meta name="twitter:og:site_name" content="Wrong">',
])
def test_other_meta_tags_are_no_site_name(meta: str) -> None:
    assert page_names(f"<title>Widgets</title>{meta}") == ("Widgets", "")


def test_a_title_in_a_script_does_not_count() -> None:
    page = '<head><script>document.write("<title>Wrong</title>")</script><title>Right one</title></head>'
    assert page_names(page)[0] == "Right one"


def test_a_page_title_is_cut_to_a_readable_length() -> None:
    title, site = page_names(f"<title>{'word ' * 500}</title><meta property=og:site_name content='{'x' * 900}'>")
    assert 0 < len(title) <= 300 and 0 < len(site) <= 300


def test_a_title_tag_in_capitals_is_read_too() -> None:
    assert run(lambda req: html("<TITLE>Widgets</TITLE>"), "https://example.com/a").page_title == "Widgets"


def test_a_title_that_never_closes_gives_no_page_title() -> None:
    assert page_names("<html><title>Hello world <body>lots of text") == ("", "")


def test_the_title_of_an_icon_is_not_the_page_title() -> None:
    assert page_names("<svg><title>Icon</title></svg><title>Real page</title>")[0] == "Real page"


def test_an_icon_titled_404_does_not_make_the_page_gone() -> None:
    page = "<html><head><title>Shop</title></head><body><svg><title>Error 404</title></svg></body></html>"
    assert run(lambda req: html(page), "https://example.com/a").status is Status.OK


def test_a_long_title_still_says_not_found_at_its_end() -> None:
    page = "<html><head><title>" + "word " * 70 + "- 404 not found</title></head></html>"
    assert run(lambda req: html(page), "https://example.com/a").status is Status.SOFT404


def test_an_icon_left_open_in_the_head_does_not_hide_the_title() -> None:
    assert page_names("<head><svg><title>Icon</title></head><body><title>Real page</title>")[0] == "Real page"


def moving_home(target: str):
    """A site whose home page sends every visitor on to `target` for good."""
    def handler(req):
        if str(req.url) != target:
            return httpx.Response(301, headers={"location": target})
        return html("<title>Example</title>")

    return handler


@pytest.mark.parametrize("target", [
    "https://example.com/de/", "https://example.com/de/de/home.html", "https://example.com/,Lde/Startseite",
])
def test_a_home_page_that_forwards_within_its_site_stays_the_bookmark(target: str) -> None:
    r = run(moving_home(target), "https://example.com/")
    assert (r.status, r.suggestion) == (Status.OK, None)


def test_a_home_page_that_moved_to_https_and_www_keeps_only_that_move() -> None:
    r = run(moving_home("https://www.example.com/en/"), "http://example.com/")
    assert (r.status, r.suggestion) == (Status.REDIRECT, "https://www.example.com/")


def test_a_home_page_that_moved_to_another_site_suggests_where_it_landed() -> None:
    r = run(moving_home("https://example.org/de/"), "https://example.com/")
    assert (r.status, r.suggestion) == (Status.REDIRECT, "https://example.org/de/")


def test_a_large_page_titled_as_a_bot_check_is_bot_protection() -> None:
    page = "<html><head><title>Verifying your request | Example Guard</title></head><body>" + "x" * 70_000
    assert run(lambda req: html(page), "https://example.com/").status is Status.BLOCKED


def test_a_large_page_that_starts_with_a_bot_check_phrase_in_its_text_is_ok() -> None:
    page = "<html><head><title>Shop</title></head><body><p>Just a moment, our sale starts soon.</p>" + "x" * 70_000
    assert run(lambda req: html(page), "https://example.com/").status is Status.OK


@pytest.mark.parametrize("title", ["Airport security check: what to expect", "Access denied in German law"])
def test_a_large_article_whose_title_uses_words_of_a_block_page_is_ok(title: str) -> None:
    page = f"<html><head><title>{title}</title></head><body>" + "x" * 70_000
    assert run(lambda req: html(page), "https://example.com/a").status is Status.OK


@pytest.mark.parametrize(("bookmark", "target"), [
    ("http://example.com:80/", "http://example.com/de/"),
    ("https://bücher.example/", "https://xn--bcher-kva.example/de/"),
])
def test_a_home_page_written_another_way_still_counts_as_its_site(bookmark: str, target: str) -> None:
    r = run(moving_home(target), bookmark)
    assert (r.status, r.suggestion) == (Status.OK, None)
