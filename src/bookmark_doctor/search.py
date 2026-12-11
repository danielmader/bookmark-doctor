"""Search bookmarks: Firefox keyword searches, where %s (or %S) stands for the search words.

Such a bookmark is checked by asking the site for the test word. Only the test word, which no
site uses for anything else, ever turns back into the placeholder: when the check sees the
search as moved, the new address is suggested with %s where the test word stands
(`template_of`). The fallback words only tell whether the search answers at all.
"""

import re
from collections.abc import Awaitable, Callable, Iterable
from urllib.parse import urlsplit

from bookmark_doctor.i18n import Msg, msg

# Lower-case letters only: no escaping and no case folding of a site changes how it is found again.
PROBE = "bookmarkdoctorprobe"
# Asked when the test word gets 404 or 410: a thesaurus answered 404 for a word it does not know
# and 200 for a real one (2026-12-10). Never turned back into the placeholder.
FALLBACK_WORDS = ("wasser", "water")
_PLACEHOLDER = re.compile("%s", re.IGNORECASE)  # never a valid %-escape, so always the placeholder
_PROBE = re.compile(PROBE, re.IGNORECASE)
ASKED = msg("note.search_probe", word=PROBE)  # every verdict on a search carries it


def is_template(url: str) -> bool:
    return _PLACEHOLDER.search(url) is not None


def checkable(url: str) -> bool:
    """Links, and search bookmarks that can be asked with the test word and told back.

    Not when the placeholder stands before the path, in host name, port or login (the word would
    name a server that does not exist), nor when %s and %S are mixed (no one can tell which goes
    back where).
    """
    if not is_template(url):
        return True
    try:
        server = urlsplit(url).netloc
    except ValueError:  # e.g. a broken IPv6 host
        return False
    return not is_template(server) and len(set(_PLACEHOLDER.findall(url))) == 1


def address(url: str, word: str = PROBE) -> str:
    """What to open to check the link: a search bookmark asks for `word`."""
    return _PLACEHOLDER.sub(word, url)


def template_of(url: str, template: str) -> str | None:
    """`url` with the test word turned back into the placeholder of `template`.

    None unless `url` has no placeholder of its own, the test word stands in it exactly as often
    as the placeholder in `template`, and the result is `checkable`.
    """
    marks = set(_PLACEHOLDER.findall(template))
    if is_template(url) or len(marks) != 1 or len(_PROBE.findall(url)) != len(_PLACEHOLDER.findall(template)):
        return None
    told = back(url, template)
    return told if checkable(told) else None


def back(text: str, template: str) -> str:
    """`text` with the placeholder of `template` wherever the test word stands, to show it.

    Text that has a placeholder of its own stays as it is: it would read like another template.
    """
    mark = _PLACEHOLDER.search(template)
    return _PROBE.sub(lambda _: mark[0], text) if mark and not is_template(text) else text


async def ask[T](
    template: str, look: Callable[[str], Awaitable[T]], not_found: Callable[[T], bool], answers: Callable[[T], bool],
) -> tuple[T, str | None]:
    """Ask the site of a search bookmark: the test word first, the fallback words when it is not found.

    Returns what the test word got, and the fallback word the search answered, if any. The plain
    check and Firefox both ask this way; each judges the answers by its own rules (`not_found`,
    `answers`).
    """
    probe = await look(address(template))
    if not_found(probe):
        for word in FALLBACK_WORDS:
            if answers(await look(address(template, word))):
                return probe, word
    return probe, None


def told(template: str, notes: Iterable[Msg]) -> tuple[Msg, ...]:
    """The notes of asking for the test word, in the bookmark's terms: the test word shows as the
    placeholder, and a note says that the test word was asked."""
    shown = (Msg(n.key, tuple((k, back(v, template)) for k, v in n.args)) for n in notes)
    return (*shown, ASKED)


def searched_with_a_word(url: str, notes: Iterable[Msg]) -> bool:
    """False for a search bookmark's result from before such bookmarks were asked with a word.

    Those were skipped, or opened with a literal %s; they say nothing about the search now.
    """
    return not (is_template(url) and checkable(url)) or ASKED in notes
