"""Hosts of URLs, as the whitelists and the checker compare them."""

from urllib.parse import urlsplit


def host_of(url: str) -> str:
    """The host of the URL in lower case, without a leading www; "" for an address Python cannot split."""
    try:
        host = urlsplit(url).hostname
    except ValueError:  # e.g. a broken IPv6 host; such a bookmark must not stop the list
        return ""
    return (host or "").removeprefix("www.")


def within(host: str, domain: str) -> bool:
    """True for the domain itself and for every host below it."""
    return host == domain or host.endswith("." + domain)
