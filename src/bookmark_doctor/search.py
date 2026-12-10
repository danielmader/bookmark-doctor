"""Search bookmarks: Firefox keyword searches, where %s (or %S) stands for the search words.

Such a bookmark is checked by asking the site for a test word. Where the search
ended up tells whether it moved, and the test word in the new address shows
where the placeholder goes.
"""

import re
from urllib.parse import urlsplit

# Lower-case letters only: no escaping and no case folding of a site changes how it is found again.
PROBE = "bookmarkdoctorprobe"
# Asked when the test word gets 404 or 410: a thesaurus answered 404 for a word it does not know
# and 200 for a real one (2026-12-10). Words of the two languages of the tool.
FALLBACK_WORDS = ("wasser", "water")
WORDS = (PROBE, *FALLBACK_WORDS)
NOT_FOUND = frozenset({404, 410})  # an answer that sends the check on to the next word
_PLACEHOLDER = re.compile("%s", re.IGNORECASE)  # never a valid %-escape, so always the placeholder


def is_template(url: str) -> bool:
    return _PLACEHOLDER.search(url) is not None


def checkable(url: str) -> bool:
    """Links, and search bookmarks whose placeholder is not part of the host."""
    return not is_template(url) or not is_template(urlsplit(url).netloc)


def address(url: str, word: str = PROBE) -> str:
    """What to open to check the link: a search bookmark asks for `word`."""
    return _PLACEHOLDER.sub(word, url)


def template_of(url: str, template: str, word: str = PROBE) -> str | None:
    """`url` with `word` turned back into the placeholder of `template`.

    None when `word` does not stand in `url` exactly as often as the placeholder stands in
    `template`, or when `template` mixes %s and %S: then nobody can tell where the search words go.
    """
    asked = re.compile(re.escape(word), re.IGNORECASE)
    marks = set(_PLACEHOLDER.findall(template))
    if len(marks) != 1 or len(asked.findall(url)) != len(_PLACEHOLDER.findall(template)):
        return None
    mark = marks.pop()
    return asked.sub(lambda _: mark, url)
