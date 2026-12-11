from pathlib import Path

import pytest

from bookmark_doctor import browser, system
from bookmark_doctor.profiles import Profile

FLATPAK = ["flatpak", "run", system.FLATPAK_APP, "-P", "work"]
NATIVE = ["/usr/bin/firefox", "-P", "work"]


@pytest.fixture(autouse=True)
def installed(monkeypatch) -> None:
    monkeypatch.delenv("BOOKMARK_DOCTOR_BROWSER", raising=False)
    monkeypatch.setattr(system, "firefox_executable", lambda: "/usr/bin/firefox")
    monkeypatch.setattr(system, "flatpak_available", lambda: True)


def work(*installs: str) -> Profile:
    return Profile("work", Path("/profiles/work"), installs=list(installs))


@pytest.mark.parametrize(
    ("installs", "running", "command"),
    [
        (["native"], {"flatpak"}, FLATPAK),  # the running Firefox takes the links
        (["flatpak"], {"native"}, NATIVE),
        (["native", "flatpak"], {"native", "flatpak"}, FLATPAK),
        (["flatpak"], set(), FLATPAK),  # none runs: the install of the profile
        (["native"], set(), NATIVE),
        (["path"], set(), NATIVE),
    ],
)
def test_links_go_to_the_running_firefox_else_to_the_profiles_install(
    installs: list[str], running: set[str], command: list[str],
) -> None:
    assert browser.browser_command(work(*installs), running) == command


def test_without_the_flatpak_the_native_firefox_opens_the_links(monkeypatch) -> None:
    monkeypatch.setattr(system, "flatpak_available", lambda: False)
    assert browser.browser_command(work("flatpak"), set()) == NATIVE


def test_a_browser_of_ones_own_choice_wins(monkeypatch) -> None:
    monkeypatch.setenv("BOOKMARK_DOCTOR_BROWSER", "xdg-open --x")
    assert browser.browser_command(work("flatpak"), {"flatpak"}) == ["xdg-open", "--x"]
