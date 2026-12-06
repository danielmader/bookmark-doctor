import asyncio
import socket
import time

import httpx
import pytest

from bookmark_doctor.checker import Checker, CheckResult, Status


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


def test_server_error() -> None:
    assert run(lambda req: html("oops", 500), "https://example.com/").status is Status.ERROR


def test_parked_domain() -> None:
    body = "<html><body>This domain is for sale! Buy this domain today.</body></html>"
    assert run(lambda req: html(body), "https://example.com/").status is Status.PARKED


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


def test_trailing_slash_redirect_is_ok() -> None:
    def handler(req):
        if not req.url.path.endswith("/"):
            return httpx.Response(301, headers={"location": "https://example.com/docs/"})
        return html("docs")

    assert run(handler, "https://example.com/docs").status is Status.OK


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

    r = run(handler, "https://mynas:5000/files/", lambda host: ["192.168.0.10"])
    assert r.status is Status.LOCAL


def test_non_http_scheme_is_skipped() -> None:
    assert run(lambda req: html("x"), "place:sort=14").status is Status.SKIPPED


def test_soft_404_by_title() -> None:
    r = run(lambda req: html("<title>404 - Seite nicht gefunden</title>"), "https://example.com/x")
    assert r.status is Status.SOFT404


def cert_error_once(reason: str):
    """Fail the first (verified) request like ssl does, then serve the page."""
    calls = []

    def handler(req):
        calls.append(req.url)
        if len(calls) == 1:
            raise httpx.ConnectError(f"[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: {reason}", request=req)
        return html("ok")

    return handler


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


def test_dns_refusal_halves_the_pace() -> None:
    async def go():
        async with make_checker(dns_failure(socket.EAI_AGAIN), new_hosts_per_second=10) as c:
            before = c._pacer.rate
            await c.check("https://example.com/")
            return before, c._pacer.rate

    before, after = asyncio.run(go())
    assert after <= before / 2
