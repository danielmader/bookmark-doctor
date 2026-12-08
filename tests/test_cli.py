from pathlib import Path

import pytest

from bookmark_doctor import cli, places


@pytest.mark.parametrize("command", [["check"], ["apply"], ["tui"], []])
def test_an_unknown_profile_is_a_message_not_a_traceback(command: list[str], capsys) -> None:
    assert cli.main(["-p", "no-such-profile-anywhere", *command]) == 2
    assert capsys.readouterr().err.strip()


def test_a_database_that_cannot_be_copied_is_a_message(places_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(places_path.parent / "data"))
    monkeypatch.setattr(places.time, "sleep", lambda _seconds: None)
    places_path.write_bytes(b"not a database")
    assert cli.main(["-p", str(places_path.parent), "check"]) == 2
    assert capsys.readouterr().err.strip()
