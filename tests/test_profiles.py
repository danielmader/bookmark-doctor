from pathlib import Path

import pytest
from conftest import can_lock_from_another_process

from bookmark_doctor import system
from bookmark_doctor.profiles import (
    Profile,
    discover_profiles,
    find_profile,
    firefox_running,
    hold_profile_lock,
)


def firefox_root(root: Path, *names: str) -> Path:
    """A folder like Firefox's, with profiles.ini and one profile folder per name."""
    root.mkdir(parents=True)
    sections = []
    for i, name in enumerate(names):
        (root / name).mkdir()
        (root / name / "places.sqlite").write_bytes(b"")
        sections.append(f"[Profile{i}]\nName={name}\nIsRelative=1\nPath={name}\nDefault={int(i == 0)}\n")
    (root / "profiles.ini").write_text("\n".join(sections), encoding="utf-8")
    return root


def test_a_profile_given_by_its_path_needs_no_profile_found_elsewhere(tmp_path: Path) -> None:
    """Firefox from the Microsoft Store keeps its profiles where the tool does not look."""
    (tmp_path / "places.sqlite").write_bytes(b"")
    assert discover_profiles() == []
    profile = find_profile(str(tmp_path))
    assert (profile.path, profile.installs) == (tmp_path.resolve(), ["path"])


def test_without_any_profile_the_message_says_so() -> None:
    with pytest.raises(LookupError, match="No Firefox profile"):
        find_profile(None)


def test_the_folders_are_read_when_asked_not_when_loaded(tmp_path: Path, monkeypatch) -> None:
    root = firefox_root(tmp_path / "firefox", "work", "home")
    monkeypatch.setattr(system, "profile_roots", lambda: {"native": (root,)})
    assert [p.name for p in discover_profiles()] == ["work", "home"]
    assert find_profile("home").path == (root / "home").resolve()
    assert find_profile(None).name == "work"  # the default one


def test_an_unknown_name_is_refused(tmp_path: Path, monkeypatch) -> None:
    root = firefox_root(tmp_path / "firefox", "work")
    monkeypatch.setattr(system, "profile_roots", lambda: {"native": (root,)})
    with pytest.raises(LookupError, match="no-such"):
        find_profile("no-such")


@pytest.fixture
def profile(tmp_path: Path) -> Profile:
    (tmp_path / "places.sqlite").write_bytes(b"")
    return Profile("test", tmp_path)


def test_asking_for_firefox_during_a_write_keeps_the_profile_locked(profile) -> None:
    with hold_profile_lock(profile):
        assert not firefox_running(profile)  # we hold the lock ourselves
        assert not can_lock_from_another_process(profile.path / system.PROFILE_LOCK)


def test_a_second_write_in_the_same_process_is_refused(profile) -> None:
    with hold_profile_lock(profile):
        with pytest.raises(RuntimeError), hold_profile_lock(profile):
            pass
        assert not can_lock_from_another_process(profile.path / system.PROFILE_LOCK)
    assert can_lock_from_another_process(profile.path / system.PROFILE_LOCK)
