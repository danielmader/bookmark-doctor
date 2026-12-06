import json
import os
from pathlib import Path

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
