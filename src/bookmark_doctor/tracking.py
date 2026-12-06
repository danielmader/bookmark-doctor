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


def _is_tracker(name: str) -> bool:
    return name in TRACKER_NAMES or name.startswith(TRACKER_PREFIXES)


def tracker_params(url: str, allowed: Collection[str] = ()) -> list[str]:
    """Names of the tracking parameters in the query, in their order."""
    names = (_name(p) for p in urlsplit(url).query.split("&") if p)
    return [n for n in names if _is_tracker(n) and n not in allowed]


def strip_trackers(url: str, allowed: Collection[str] = ()) -> str:
    """The URL without tracking parameters; the rest of the query keeps its order and encoding."""
    parts = urlsplit(url)
    if not tracker_params(url, allowed):
        return url
    kept = [p for p in parts.query.split("&") if p and not (_is_tracker(_name(p)) and _name(p) not in allowed)]
    return urlunsplit(parts._replace(query="&".join(kept)))
