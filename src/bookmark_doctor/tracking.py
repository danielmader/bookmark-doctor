"""Find and remove tracking parameters in URLs, without touching anything else in them."""

from collections.abc import Collection
from urllib.parse import unquote, urlsplit, urlunsplit

TRACKER_PREFIXES = ("utm_",)
TRACKER_NAMES = frozenset({
    "fbclid", "gclid", "dclid", "gbraid", "wbraid", "msclkid", "twclid", "ttclid", "yclid", "igshid",
    "mc_cid", "mc_eid", "_hsenc", "_hsmi", "mkt_tok", "oly_anon_id", "oly_enc_id", "vero_id", "srsltid",
})


def _name(part: str) -> str:
    return unquote(part.split("=", 1)[0]).lower()


def _is_tracker(name: str, allowed: Collection[str]) -> bool:
    return (name in TRACKER_NAMES or name.startswith(TRACKER_PREFIXES)) and name not in allowed


def _query(url: str) -> list[str]:
    """The parts of the query; none for an address Python cannot split (e.g. a broken IPv6 host)."""
    try:
        return [p for p in urlsplit(url).query.split("&") if p]
    except ValueError:
        return []


def tracker_params(url: str, allowed: Collection[str] = ()) -> list[str]:
    """Names of the tracking parameters in the query, in their order."""
    return [n for n in map(_name, _query(url)) if _is_tracker(n, allowed)]


def strip_trackers(url: str, allowed: Collection[str] = ()) -> str:
    """The URL without tracking parameters; the rest of the query keeps its order and encoding."""
    if not tracker_params(url, allowed):
        return url
    kept = [p for p in _query(url) if not _is_tracker(_name(p), allowed)]
    return urlunsplit(urlsplit(url)._replace(query="&".join(kept)))
