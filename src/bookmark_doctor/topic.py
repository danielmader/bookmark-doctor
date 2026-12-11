"""Whether a page that loads fine still is what the bookmark was saved for.

The rules were measured on 1929 working pages of one real profile (2026-12-08). They flagged 22:
11 had a new owner, name or topic, 10 had a vague title, and 1 was a bot check too large for the
checker to read as one.
Login pages, titles of fewer than two words and bookmark titles without Latin words give no
verdict, because they produced most false alarms.
"""

import re
import unicodedata

# Words that say nothing about a site's topic, in the languages the tool speaks.
_FILLER = frozenset({
    "the", "and", "for", "with", "online", "www", "com", "org", "net", "home", "page", "site", "official",
    "start", "welcome", "top", "redirecting", "language", "select",
    "der", "die", "das", "und", "von", "für", "fur", "mit", "seite", "startseite", "willkommen",
})
# A login page says nothing about the topic, and Firefox counts it as one that turns visitors away.
LOGIN_TITLE = re.compile(r"\b(?:log ?in|sign ?in|anmelden|anmeldung|einloggen)\b", re.IGNORECASE)
_MIN_WORD = 3
_MIN_PREFIX = 4  # a word may grow or shrink (version numbers, suffixes) from this length on
_SHORT_NAME = 3  # site names this short (uv, PSI) count only as a whole word
_SPELLED_OUT = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


def _plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _words(text: str) -> set[str]:
    """Comparable words; umlauts both stripped (Müller → muller) and spelled out (mueller)."""
    lowered = text.lower()
    return {
        w
        for variant in (_plain(lowered), _plain(lowered.translate(_SPELLED_OUT)))
        for w in re.findall(r"[a-z0-9]+", variant)
        if len(w) >= _MIN_WORD and w not in _FILLER
    }


def _related(a: str, b: str) -> bool:
    return a == b or (min(len(a), len(b)) >= _MIN_PREFIX and (a.startswith(b) or b.startswith(a)))


def shares_word(bookmark_title: str, page_text: str) -> bool:
    """Whether the page names a word of the bookmark title, by the rules above."""
    page = _words(page_text)
    return any(_related(w, p) for w in _words(bookmark_title) for p in page)


def topic_changed(bookmark_title: str, page_title: str, site_name: str = "") -> bool:
    """True when the page shares no word with the bookmark title; False also when there is too little to judge."""
    if LOGIN_TITLE.search(page_title) or len(_words(page_title)) < 2:
        return False
    if not _words(bookmark_title) or shares_word(bookmark_title, f"{page_title} {site_name}"):
        return False
    site = bookmark_title.split(" | ")[0].strip().lower()
    return not (len(site) <= _SHORT_NAME and site in re.findall(r"\w+", f"{page_title} {site_name}".lower()))
