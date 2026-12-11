import json
import os
import sys
from pathlib import Path

import pytest

from bookmark_doctor import cli, i18n, settings


def config_file() -> Path:
    return Path(os.environ["XDG_CONFIG_HOME"]) / "bookmark-doctor" / "settings.json"


def test_without_a_file_the_defaults_apply() -> None:
    s = settings.load()
    assert s.language is None
    assert not config_file().exists()


def test_settings_survive_save_and_load() -> None:
    settings.save(settings.Settings(language="de"))
    assert settings.load().language == "de"
    assert json.loads(config_file().read_text())["language"] == "de"


def test_lang_option_switches_and_is_remembered() -> None:
    cli.main(["--lang", "de", "profiles"])
    assert i18n.language() == "de"
    assert settings.load().language == "de"
    i18n.set_language("en")
    cli.main(["profiles"])
    assert i18n.language() == "de"


def test_help_text_follows_the_lang_option(capsys) -> None:
    try:
        cli.main(["--lang", "de", "--help"])
    except SystemExit:
        pass
    assert "Firefox-Lesezeichen prüfen" in capsys.readouterr().out


def test_a_broken_file_falls_back_to_defaults_and_is_kept() -> None:
    config_file().parent.mkdir(parents=True)
    config_file().write_text("{not json")
    assert settings.load() == settings.Settings()
    problem = settings.problem()
    assert problem is not None and "settings.json" in problem.render()
    settings.save(settings.Settings(language="de"))
    assert config_file().with_suffix(".json.bak").read_text() == "{not json"


def test_wrong_types_in_the_file_are_dropped() -> None:
    config_file().parent.mkdir(parents=True)
    config_file().write_text(json.dumps({
        "language": "fr", "skip_domains": "intra.example", "allowed_params": ["x"], "unknown": 1,
    }))
    assert settings.load() == settings.Settings()
    config_file().write_text(json.dumps({"skip_domains": ["ok.example", "", 3], "allowed_params": {"a.example": ["x", 2]}}))
    s = settings.load()
    assert (s.skip_domains, s.allowed_params) == (["ok.example"], {"a.example": ["x"]})


def test_lang_works_after_the_subcommand_too() -> None:
    cli.main(["profiles", "--lang", "de"])
    assert i18n.language() == "de"


def test_a_good_or_missing_file_is_no_problem() -> None:
    assert settings.problem() is None
    settings.save(settings.Settings(language="de"))
    assert settings.problem() is None


def test_the_cli_names_a_broken_file_once_in_the_chosen_language(capsys) -> None:
    config_file().parent.mkdir(parents=True)
    config_file().write_text("{not json")
    cli.main(["--lang", "de", "categories"])
    err = capsys.readouterr().err
    assert err.count("settings.json") == 1 and "Standardwerte" in err


def test_the_tui_gets_the_problem_even_after_lang_backed_the_file_up(monkeypatch) -> None:
    from bookmark_doctor import tui

    config_file().parent.mkdir(parents=True)
    config_file().write_text("{not json")
    passed = []
    monkeypatch.setattr(tui, "run", lambda profile, category, problems: passed.extend(problems))
    cli.main(["--lang", "de", "tui"])
    assert settings.problem() is None  # remembering --lang replaced the file
    (problem,) = passed
    assert "Standardwerte" in problem.render()


def test_a_file_that_cannot_be_opened_is_a_problem_not_a_crash() -> None:
    config_file().mkdir(parents=True)  # a folder in its place: no system lets us read it as a file
    assert settings.load() == settings.Settings()
    problem = settings.problem()
    assert problem is not None and "settings.json" in problem.render()


def test_a_file_of_the_wrong_shape_is_backed_up_before_it_is_replaced() -> None:
    config_file().parent.mkdir(parents=True)
    config_file().write_text('["skip"]')
    settings.save(settings.Settings(language="de"))
    assert config_file().with_suffix(".json.bak").read_text() == '["skip"]'


def test_settings_that_can_be_neither_read_nor_written_give_both_messages(capsys) -> None:
    config_file().mkdir(parents=True)  # a folder in its place
    assert cli.main(["--lang", "de", "categories"]) == 0
    err = capsys.readouterr().err
    assert "Standardwerte" in err and "nur für diesen Lauf" in err and "Traceback" not in err


def test_a_failed_replace_keeps_the_file_and_leaves_no_temporary_file(monkeypatch) -> None:
    settings.save(settings.Settings(skip_domains=["example.com"]))
    before = config_file().read_bytes()

    def refused(self, target):
        raise PermissionError("held by another program")

    monkeypatch.setattr(Path, "replace", refused)
    with pytest.raises(OSError):
        settings.save(settings.Settings())
    assert config_file().read_bytes() == before
    assert not config_file().with_suffix(".tmp").exists()


def test_an_unknown_profile_for_the_tui_still_shows_the_settings_problem(capsys) -> None:
    config_file().parent.mkdir(parents=True)
    config_file().write_text("{not json")
    assert cli.main(["-p", "no-such-profile-anywhere", "tui"]) == 2
    assert "settings.json" in capsys.readouterr().err


@pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0, reason="needs POSIX permissions that bind")
def test_a_file_that_cannot_be_copied_is_not_replaced() -> None:
    config_file().parent.mkdir(parents=True)
    config_file().write_text('{"skip_domains": ["example.com"]}')
    config_file().chmod(0)
    try:
        assert cli.main(["--lang", "de", "categories"]) == 0
    finally:
        config_file().chmod(0o600)
    assert config_file().read_text() == '{"skip_domains": ["example.com"]}'


@pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0, reason="needs POSIX permissions that bind")
def test_a_language_that_cannot_be_remembered_still_holds_for_the_run(capsys) -> None:
    config_file().parent.mkdir(parents=True)
    config_file().parent.chmod(0o500)
    try:
        assert cli.main(["--lang", "de", "categories"]) == 0
    finally:
        config_file().parent.chmod(0o700)
    assert i18n.language() == "de" and "nur für diesen Lauf" in capsys.readouterr().err


@pytest.mark.parametrize("argv", [["--no-such-option"], ["--lang", "fr"], ["--lang"]])
def test_a_usage_error_still_shows_the_settings_problem(argv: list[str], capsys) -> None:
    config_file().parent.mkdir(parents=True)
    config_file().write_text("{not json")
    with pytest.raises(SystemExit) as stop:
        cli.main(argv)
    assert stop.value.code == 2
    err = capsys.readouterr().err
    assert "settings.json" in err and "usage: bookmark-doctor" in err
