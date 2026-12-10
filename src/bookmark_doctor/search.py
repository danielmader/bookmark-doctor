"""Search bookmarks: Firefox keyword searches, where %s (or %S) stands for the search words.

Such a bookmark is checked by asking the site for a test word. Where the search
ended up tells whether it moved, and the test word in the new address shows
where the placeholder goes.
"""

import re
from collections.abc import Awaitable, Callable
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
    """Links, and search bookmarks that can be asked with a word and told back.

    Not when the placeholder is part of the host name (the word would name a host that does not
    exist), nor when %s and %S are mixed (no one can tell which goes back where).
    """
    if not is_template(url):
        return True
    try:
        host = urlsplit(url).hostname or ""
    except ValueError:  # e.g. a broken IPv6 host
        return False
    return not is_template(host) and len(set(_PLACEHOLDER.findall(url))) == 1


def words_for(template: str) -> tuple[str, ...]:
    """The words to ask with, in order: the test word, then each fallback word not in the template.

    A fallback word that already stands in the template could not be told apart from the search
    words. The test word is always asked, so that there is always an answer.
    """
    lowered = template.lower()
    return (PROBE, *(w for w in FALLBACK_WORDS if w not in lowered))


async def first_found[R](
    template: str, ask: Callable[[str], Awaitable[R | None]], code: Callable[[R], int | None],
) -> tuple[str, R] | None:
    """Ask with each word of `words_for` until the answer is not 404 or 410; the word with its answer.

    None as soon as `ask` gives None, so that the caller can retry or give up.
    """
    found = None
    for word in words_for(template):
        answer = await ask(word)
        if answer is None:
            return None
        found = word, answer
        if code(answer) not in NOT_FOUND:
            break
    return found


def address(url: str, word: str = PROBE) -> str:
    """What to open to check the link: a search bookmark asks for `word`."""
    return _PLACEHOLDER.sub(word, url)


def template_of(url: str, template: str, word: str = PROBE) -> str | None:
    """`url` with `word` turned back into the placeholder of `template`.

    None when nobody can tell where the search words go: `word` does not stand in `url` as a word
    of its own exactly as often as the placeholder stands in `template`, `template` mixes %s and %S,
    or the result could not be checked itself (for example the word stood in the host name).
    """
    asked = _occurrences(word)
    marks = set(_PLACEHOLDER.findall(template))
    if len(marks) != 1 or len(asked.findall(url)) != len(_PLACEHOLDER.findall(template)):
        return None
    mark = marks.pop()
    told = asked.sub(lambda _: mark, url)
    return told if checkable(told) else None


def back(text: str, template: str, word: str) -> str:
    """`text` with the placeholder in place of `word`, to show; an address only where `template_of` can tell."""
    if text.startswith(("http://", "https://")):
        return template_of(text, template, word) or text
    mark = _PLACEHOLDER.search(template)
    return _occurrences(word).sub(lambda _: mark[0], text) if mark else text


def _occurrences(word: str) -> re.Pattern[str]:
    """Where `word` stands in an answer: the test word anywhere, a fallback word only on its own.

    A fallback word next to a letter is part of a longer word ("wasserfall"); a letter that ends a
    %XX escape ("%3Awasser") or a digit or underscore ("tag_wasser") does not count as one.
    """
    if word == PROBE:  # no site uses it for anything else
        return re.compile(re.escape(word), re.IGNORECASE)
    alone = r"(?:(?<=%[0-9A-Fa-f]{2})|(?<![^\W\d_]))" + re.escape(word) + r"(?![^\W\d_])"
    return re.compile(alone, re.IGNORECASE)
