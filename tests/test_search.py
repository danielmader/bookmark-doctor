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


def test_the_probe_address_puts_the_test_word_in_place_of_each_placeholder() -> None:
    assert search.address("https://example.com/s/%S?q=%s") == f"https://example.com/s/{PROBE}?q={PROBE}"


def test_an_ordinary_link_is_its_own_address() -> None:
    assert search.address("https://example.com/a") == "https://example.com/a"


def test_the_test_word_needs_no_escaping() -> None:
    assert PROBE.isascii() and PROBE.isalpha() and PROBE.islower()


@pytest.mark.parametrize("url", ["https://example.com/a", TEMPLATE])
def test_links_and_search_bookmarks_can_be_checked(url: str) -> None:
    assert search.checkable(url)


def test_a_placeholder_in_the_host_cannot_be_checked() -> None:
    assert not search.checkable("https://%s.example.com/")  # the test word would name a host that does not exist


@pytest.mark.parametrize(("url", "template", "expected"), [
    (f"https://new.example.com/search?q={PROBE}", TEMPLATE, "https://new.example.com/search?q=%s"),
    (f"https://new.example.com/s/{PROBE.capitalize()}", TEMPLATE, "https://new.example.com/s/%s"),
    (f"https://new.example.com/wiki/{PROBE}", "https://example.com/wiki/%S", "https://new.example.com/wiki/%S"),
    (f"https://new.example.com/?a={PROBE}&b={PROBE}", "https://example.com/?a=%s&b=%s", "https://new.example.com/?a=%s&b=%s"),
])
def test_the_template_comes_back_with_its_own_placeholder(url: str, template: str, expected: str) -> None:
    assert search.template_of(url, template) == expected


@pytest.mark.parametrize(("url", "template"), [
    ("https://new.example.com/search", TEMPLATE),  # the search words got lost
    (f"https://new.example.com/?q={PROBE}&oq={PROBE}", TEMPLATE),  # which one carries them?
    (f"https://new.example.com/?a={PROBE}", "https://example.com/?a=%s&b=%s"),
    (f"https://new.example.com/{PROBE}?q={PROBE}", "https://example.com/%S?q=%s"),  # which one keeps %S?
])
def test_no_template_when_the_test_word_does_not_map_back(url: str, template: str) -> None:
    assert search.template_of(url, template) is None


@pytest.mark.parametrize(("url", "word"), [
    ("https://example.com/topics/wasserfall", "wasser"),  # part of a longer word
    ("https://water.example/results?q=water", "water"),  # would put %s in the host name
])
def test_no_template_when_the_word_stands_where_no_search_words_go(url: str, word: str) -> None:
    assert search.template_of(url, TEMPLATE, word) is None


@pytest.mark.parametrize(("url", "template", "word", "expected"), [
    ("https://example.com/s?q=%22wasser%22", "http://example.com/s?q=%22%s%22", "wasser", "https://example.com/s?q=%22%s%22"),
    ("https://example.com/tag_water", "http://example.com/tag_%s", "water", "https://example.com/tag_%s"),
    ("https://example.com/s?q=site%3Awasser", "http://example.com/s?q=site%3A%s", "wasser", "https://example.com/s?q=site%3A%s"),
    (f"https://example.com/tag{PROBE}x", "http://example.com/tag%sx", PROBE, "https://example.com/tag%sx"),
])
def test_a_word_next_to_an_escape_or_in_a_name_maps_back(url: str, template: str, word: str, expected: str) -> None:
    assert search.template_of(url, template, word) == expected


@pytest.mark.parametrize(("text", "word", "expected"), [
    ("Results for wasser – wasser in the dictionary", "wasser", "Results for %s – %s in the dictionary"),
    (f"// [{PROBE}] results", PROBE, "// [%s] results"),
    (f"{PROBE}の検索結果", PROBE, "%sの検索結果"),
])
def test_a_title_shows_the_placeholder_wherever_the_word_stands(text: str, word: str, expected: str) -> None:
    assert search.back(text, TEMPLATE, word) == expected


def test_an_address_python_cannot_split_is_not_checkable() -> None:
    assert not search.checkable("http://[bad/?q=%s")


def test_text_without_a_template_stays_as_it_is() -> None:
    assert search.back("https://example.com/topics/wasserfall", TEMPLATE, "wasser") == "https://example.com/topics/wasserfall"
    assert search.back(f"Results for {PROBE}", TEMPLATE, PROBE) == "Results for %s"


def test_a_word_that_already_stands_in_the_template_is_not_asked() -> None:
    assert search.words_for("https://abwasser.example.de/suche?q=%s") == (PROBE, "water")
    assert search.words_for(TEMPLATE) == search.WORDS


def test_the_test_word_is_always_asked() -> None:
    assert search.words_for(f"https://{PROBE}.example/wasser/water?q=%s") == (PROBE,)


def test_a_template_that_mixes_both_placeholders_cannot_be_checked() -> None:
    assert not search.checkable("https://example.com/%S?q=%s")  # nobody can tell where each goes back


def test_a_placeholder_outside_the_host_name_can_be_checked() -> None:
    assert search.checkable("https://example.com:443/search?q=%s#%s")
