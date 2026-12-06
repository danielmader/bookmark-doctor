import string

import pytest

from bookmark_doctor import i18n
from bookmark_doctor.i18n import Msg, msg, t


def fields(text: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


def test_every_text_exists_in_both_languages_with_the_same_placeholders() -> None:
    for key, texts in i18n.TEXTS.items():
        assert set(texts) == set(i18n.LANGUAGES), key
        assert fields(texts["en"]) == fields(texts["de"]), key


def test_english_is_the_default() -> None:
    assert i18n.language() == "en"
    assert t("cat.dead") == "dead"


def test_t_follows_the_chosen_language() -> None:
    i18n.set_language("de")
    assert t("cat.dead") == "tot"
    assert t("note.no_domain", host="x.example") == "Domain existiert nicht (x.example)"


def test_unknown_language_is_refused() -> None:
    with pytest.raises(ValueError):
        i18n.set_language("fr")


def test_msg_refuses_unknown_keys_at_creation() -> None:
    with pytest.raises(KeyError):
        msg("note.does-not-exist")


def test_msg_renders_in_the_language_of_the_moment() -> None:
    m = msg("note.no_domain", host="x.example")
    assert m.render() == "domain does not exist (x.example)"
    i18n.set_language("de")
    assert m.render() == "Domain existiert nicht (x.example)"


def test_notes_survive_a_json_round_trip() -> None:
    notes = (msg("note.http", code=404), msg("note.cert_chain"))
    assert i18n.notes_from_json(i18n.notes_to_json(notes)) == notes
    assert Msg("note.http", (("code", "404"),)) == notes[0]
