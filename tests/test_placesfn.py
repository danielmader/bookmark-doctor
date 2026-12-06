import re

import pytest

from bookmark_doctor import placesfn

# Pairs read from a Firefox 161 places.sqlite (moz_places.url, url_hash).
FIREFOX_HASHES = [
    ("https://www.example.com/de/products/demo/", 47359944037274),
    ("place:sort=14&type=6&maxResults=10&queryType=1", 268505310461816),
    (
        (
            "place:parent=menu________&parent=unfiled_____&parent=toolbar_____"
            "&sort=12&excludeQueries=1&maxResults=10&queryType=1"
        ),
        268507663888154,
    ),
    ("https://example.org/questions/1234567", 47359169490919),
    ("https://addons.example.net/android/", 47359862408169),
]


@pytest.mark.parametrize("url, expected", FIREFOX_HASHES)
def test_hash_url_matches_firefox(url: str, expected: int) -> None:
    assert placesfn.hash_url(url) == expected


def test_place_query_hashes_fall_in_prefix_range() -> None:
    lo = placesfn.hash_url("place", "prefix_lo")
    hi = placesfn.hash_url("place", "prefix_hi")
    for url, value in FIREFOX_HASHES:
        assert (lo <= value <= hi) == url.startswith("place:")


@pytest.mark.parametrize(
    "url, prefix, host",
    [
        ("http://example.com/", "http://", "example.com"),
        ("http://example.com:8888/a?b", "http://", "example.com:8888"),
        ("http://user:pass@example.com/", "http://", "example.com"),
        ("foo:example", "foo:", "example"),
        ("not a spec", "", "not a spec"),
    ],
)
def test_prefix_and_host(url: str, prefix: str, host: str) -> None:
    assert placesfn.get_prefix(url) == prefix
    assert placesfn.get_host_and_port(url) == host


def test_reversed_host() -> None:
    assert placesfn.reversed_host("https://www.example.com/x") == "moc.elpmaxe.www."
    # maybeInsertPlace uses URL.host, which keeps a non-default port.
    assert placesfn.reversed_host("http://localhost:8080/") == "0808:tsohlacol."


def test_make_guid_shape() -> None:
    guids = {placesfn.make_guid() for _ in range(100)}
    assert len(guids) == 100
    assert all(re.fullmatch(r"[A-Za-z0-9_-]{12}", g) for g in guids)


@pytest.mark.parametrize(
    "raw, href",
    [
        ("HTTPS://Example.com", "https://example.com/"),
        ("  https://example.com/a b ", "https://example.com/a%20b"),
    ],
)
def test_normalize_url(raw: str, href: str) -> None:
    assert placesfn.normalize_url(raw) == href


def test_normalize_url_rejects_garbage() -> None:
    with pytest.raises(ValueError):
        placesfn.normalize_url("kein link")
