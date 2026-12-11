from pathlib import Path

import pytest

from bookmark_doctor import system
from bookmark_doctor.profiles import discover_profiles, find_profile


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
