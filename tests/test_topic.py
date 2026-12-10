import pytest

from bookmark_doctor.topic import shares_word, topic_changed


def test_a_page_that_still_names_the_site_keeps_its_topic() -> None:
    assert not topic_changed("Example Shop | Blue Shoes", "Blue Shoes – Example Shop")


def test_a_page_that_shares_no_word_with_the_bookmark_changed_its_topic() -> None:
    assert topic_changed("Groupwork | Team calendar and mail", "Online Casino Bonus 2025 – Best Slots")


def test_the_site_name_of_the_page_counts_like_its_title() -> None:
    assert not topic_changed("Example Radio | Live", "Listen to the stream now", "Example Radio")


def test_umlauts_match_their_spelled_out_form() -> None:
    assert not topic_changed("Müller Möbel | Tische", "Mueller Moebel - Esstische aus Holz")


def test_a_word_that_grew_or_shrank_still_matches() -> None:
    assert not topic_changed("Widgetpro2 | Manual", "Widgetpro: Documentation and Downloads")


def test_a_short_site_name_matches_as_a_whole_word() -> None:
    assert not topic_changed("uv | Workspaces", "Using projects | uv")


@pytest.mark.parametrize("page_title", [
    "Log in with your Example account", "Bei Ihrem Konto anmelden", "Sign in to continue",
])
def test_a_login_page_gives_no_verdict(page_title: str) -> None:
    assert not topic_changed("Example Wiki | Design notes", page_title)


@pytest.mark.parametrize("page_title", ["Home", "Startseite", "Welcome", ""])
def test_a_page_title_of_less_than_two_words_gives_no_verdict(page_title: str) -> None:
    assert not topic_changed("Example Club | Training", page_title)


def test_a_bookmark_title_without_comparable_words_gives_no_verdict() -> None:
    assert not topic_changed("示例 | 产品", "Something else entirely here")


@pytest.mark.parametrize(("bookmark_title", "page_title", "shared"), [
    ("Example Agency | Quiz", "Example Agency – Interactive Quiz", True),
    ("Widgetpro2 | Manual", "Widgetpro: Documentation", True),  # a word that grew or shrank
    ("Müller Möbel", "Mueller Moebel", True),
    ("Online Shop | Home", "Online Casino – Home", False),  # filler words do not count
    ("Widgetpro | Shop", "Example Agency", False),
])
def test_shares_word_finds_a_word_of_the_bookmark_title_in_the_page(
    bookmark_title: str, page_title: str, shared: bool,
) -> None:
    assert shares_word(bookmark_title, page_title) is shared
