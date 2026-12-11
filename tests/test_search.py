import asyncio

import pytest

from bookmark_doctor import search
from bookmark_doctor.search import PROBE

TEMPLATE = "https://example.com/search?q=%s"


@pytest.mark.parametrize("url", [TEMPLATE, "https://example.com/wiki/%S", "https://example.com/?q=%s&lang=de"])
def test_a_placeholder_makes_a_search_bookmark(url: str) -> None:
    assert search.is_template(url)


@pytest.mark.parametrize("url", ["https://example.com/", "https://example.com/a%20b", "https://example.com/%53"])
def test_an_address_without_placeholder_is_no_search_bookmark(url: str) -> None:
    assert not search.is_template(url)


def test_the_probe_address_puts_the_word_in_place_of_each_placeholder() -> None:
    assert search.address("https://example.com/s/%S?q=%s") == f"https://example.com/s/{PROBE}?q={PROBE}"
    assert search.address(TEMPLATE, "wasser") == "https://example.com/search?q=wasser"


def test_an_ordinary_link_is_its_own_address() -> None:
    assert search.address("https://example.com/a") == "https://example.com/a"


def test_the_test_word_needs_no_escaping() -> None:
    assert PROBE.isascii() and PROBE.isalpha() and PROBE.islower()


@pytest.mark.parametrize("url", ["https://example.com/a", TEMPLATE, "https://example.com:443/search?q=%s#%s"])
def test_links_and_search_bookmarks_can_be_checked(url: str) -> None:
    assert search.checkable(url)


@pytest.mark.parametrize("url", [
    "https://%s.example.com/",  # the test word would name a host that does not exist
    "https://example.com:%s/",
    "https://%s@example.com/",
    "https://example.com/%S?q=%s",  # nobody can tell which placeholder goes back where
    "http://[bad/?q=%s",  # Python cannot split it
])
def test_some_search_bookmarks_cannot_be_checked(url: str) -> None:
    assert not search.checkable(url)


@pytest.mark.parametrize(("url", "template", "expected"), [
    (f"https://new.example.com/search?q={PROBE}", TEMPLATE, "https://new.example.com/search?q=%s"),
    (f"https://new.example.com/s/{PROBE.capitalize()}", TEMPLATE, "https://new.example.com/s/%s"),
    (f"https://new.example.com/wiki/{PROBE}", "https://example.com/wiki/%S", "https://new.example.com/wiki/%S"),
    (f"https://new.example.com/?a={PROBE}&b={PROBE}", "https://example.com/?a=%s&b=%s", "https://new.example.com/?a=%s&b=%s"),
    (f"https://example.com/s?q=%22{PROBE}%22", "http://example.com/s?q=%22%s%22", "https://example.com/s?q=%22%s%22"),
    (f"https://example.com/tag_{PROBE}x", "http://example.com/tag_%sx", "https://example.com/tag_%sx"),
])
def test_the_template_comes_back_with_its_own_placeholder(url: str, template: str, expected: str) -> None:
    assert search.template_of(url, template) == expected


@pytest.mark.parametrize(("url", "template"), [
    ("https://new.example.com/search", TEMPLATE),  # the test word got lost
    ("https://new.example.com/search?q=wasser", TEMPLATE),  # only the test word ever goes back
    (f"https://new.example.com/?q={PROBE}&oq={PROBE}", TEMPLATE),  # which one carries the search words?
    (f"https://new.example.com/?a={PROBE}", "https://example.com/?a=%s&b=%s"),
    (f"https://{PROBE}.example.com/results", TEMPLATE),  # would put %s in the host name
    (f"https://new.example.com/find?q={PROBE}&lang=%s", TEMPLATE),  # the answer has a placeholder of its own
])
def test_no_template_when_the_test_word_does_not_stand_in_place_of_the_placeholder(url: str, template: str) -> None:
    assert search.template_of(url, template) is None


@pytest.mark.parametrize(("text", "expected"), [
    (f"Results for {PROBE} – {PROBE} in the dictionary", "Results for %s – %s in the dictionary"),
    (f"// [{PROBE}] results", "// [%s] results"),
    ("Results for wasser", "Results for wasser"),
    (f"https://new.example.com/find?q={PROBE}&lang=%s", f"https://new.example.com/find?q={PROBE}&lang=%s"),
])
def test_a_text_shows_the_placeholder_wherever_the_test_word_stands(text: str, expected: str) -> None:
    assert search.back(text, TEMPLATE) == expected


def ask(answers: dict[str, int]) -> tuple[int, str | None, list[str]]:
    """Ask a site whose status code per address is `answers` (200 when not listed)."""
    asked = []

    async def look(address: str) -> int:
        asked.append(address)
        return answers.get(address, 200)

    code, word = asyncio.run(search.ask(TEMPLATE, look, lambda c: c in (404, 410), lambda c: c == 200))
    return code, word, asked


def test_a_search_that_finds_the_test_word_asks_nothing_else() -> None:
    assert ask({}) == (200, None, [search.address(TEMPLATE)])


def test_a_test_word_not_found_asks_the_fallback_words_until_one_answers() -> None:
    probe, first, second = (search.address(TEMPLATE, w) for w in (PROBE, *search.FALLBACK_WORDS))
    assert ask({probe: 404, first: 404}) == (404, search.FALLBACK_WORDS[1], [probe, first, second])
    assert ask({probe: 410}) == (410, search.FALLBACK_WORDS[0], [probe, first])


def test_a_search_that_answers_no_word_keeps_what_the_test_word_got() -> None:
    probe, first, second = (search.address(TEMPLATE, w) for w in (PROBE, *search.FALLBACK_WORDS))
    assert ask({probe: 404, first: 404, second: 500}) == (404, None, [probe, first, second])


def test_an_error_other_than_not_found_asks_no_fallback_word() -> None:
    probe = search.address(TEMPLATE)
    assert ask({probe: 500}) == (500, None, [probe])


def test_a_result_of_the_old_skipped_kind_says_nothing_about_the_search_now() -> None:
    assert not search.searched_with_a_word(TEMPLATE, ())
    assert search.searched_with_a_word(TEMPLATE, (search.ASKED,))
    assert search.searched_with_a_word("https://example.com/", ())
    assert search.searched_with_a_word("https://%s.example.com/", ())  # never checked, so never stale
