"""The plain check and Firefox's second opinion read the same page by the same rules."""

import pytest

from bookmark_doctor.checker import Fetched, Status, classify
from bookmark_doctor.firefox import PageView, judge
from bookmark_doctor.topic import topic_changed

URL = "https://example.com/tickets/1"


def plain(title: str, text: str, code: int = 200) -> Status:
    body = f"<html><head><title>{title}</title></head><body><p>{text}</p></body></html>"
    return classify(URL, Fetched(URL, code, (), {}, body))[0]


def in_firefox(title: str, text: str, code: int = 200) -> Status:
    result = judge(URL, PageView(title, text, URL, code))
    assert result is not None
    return result.status


@pytest.mark.parametrize(
    ("title", "text", "code", "status"),
    [
        ("Ticket 14045 details", "The ticket text.", 200, Status.OK),  # a number that holds 404
        ("Route 4040 Diner", "Opening hours.", 200, Status.OK),
        ("Error 404", "Sorry.", 200, Status.SOFT404),
        ("Page not found", "Sorry.", 200, Status.SOFT404),
        ("Service unavailable", "Please solve the captcha to go on.", 503, Status.BLOCKED),
        ("Fehler", "Bot protection active.", 503, Status.BLOCKED),
    ],
)
def test_both_checks_read_a_page_alike(title: str, text: str, code: int, status: Status) -> None:
    assert (plain(title, text, code), in_firefox(title, text, code)) == (status, status)


@pytest.mark.parametrize("title", ["Bitte einloggen", "Signin to Example", "Log in | Example", "Anmeldung"])
def test_a_login_page_is_one_for_the_topic_rule_and_for_firefox(title: str) -> None:
    assert not topic_changed("Tickets of the team", f"{title} now")
    assert in_firefox(title, "User name and password.") is Status.BLOCKED
