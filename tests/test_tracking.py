from bookmark_doctor.settings import Settings
from bookmark_doctor.tracking import strip_trackers, tracker_params


def test_known_trackers_go_and_everything_else_stays_in_order() -> None:
    url = "https://example.com/p?id=7&utm_source=mail&b=%20x&fbclid=abc&utm_campaign=y#part"
    assert strip_trackers(url) == "https://example.com/p?id=7&b=%20x#part"


def test_the_question_mark_goes_when_only_trackers_were_there() -> None:
    assert strip_trackers("https://example.com/?gclid=1&UTM_Medium=2") == "https://example.com/"


def test_a_url_without_trackers_comes_back_unchanged() -> None:
    url = "https://example.com/search?q=a+b&&x"
    assert strip_trackers(url) == url
    assert tracker_params(url) == []


def test_allowed_parameters_stay() -> None:
    url = "https://shop.example/?utm_source=a&fbclid=b"
    assert strip_trackers(url, {"utm_source"}) == "https://shop.example/?utm_source=a"
    assert tracker_params(url) == ["utm_source", "fbclid"]


def test_whitelist_covers_a_domain_and_its_subdomains() -> None:
    s = Settings(skip_domains=["intra.example"], allowed_params={"shop.example": ["ref_src"]})
    assert s.skips("https://intra.example/x")
    assert s.skips("https://wiki.intra.example/x")
    assert not s.skips("https://notintra.example/x")
    assert s.allowed_params_for("https://www.shop.example/?ref_src=1") == {"ref_src"}
    assert s.allowed_params_for("https://other.example/") == set()


def test_whitelist_changes_add_each_entry_once_and_remove_covering_domains() -> None:
    s = Settings()
    s.allow_params("https://www.shop.example/?ref_src=1&utm_source=2")
    s.allow_params("https://shop.example/?ref_src=1&utm_source=2")
    assert s.allowed_params == {"shop.example": ["utm_source"]}
    s.skip("https://wiki.intra.example/a")
    s.skip("https://wiki.intra.example/b")
    assert s.skip_domains == ["wiki.intra.example"]
    s.skip_domains.append("intra.example")
    s.unskip("https://wiki.intra.example/a")
    assert s.skip_domains == []


def test_hostless_urls_never_enter_the_whitelist() -> None:
    s = Settings()
    s.skip("place:parent=menu________")
    s.allow_params("about:blank")
    s.allow_params("https://a.example/?id=1")
    assert s.skip_domains == [] and s.allowed_params == {}
    assert not s.skips("about:blank")
