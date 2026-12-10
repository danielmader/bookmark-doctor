import json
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


# Check notes are stored by key (state.sqlite, column notes). A key that leaves TEXTS makes every
# stored check that carries it lose its detail text without an error, so a renamed key stays here
# and in TEXTS as an alias.
STORED_NOTE_KEYS = (
    "note.http", "note.http_refused", "note.firefox_ok", "note.firefox_blocked", "note.firefox_not_found",
    "note.firefox_to_home", "note.firefox_login", "note.firefox_parked", "note.firefox_http_error", "note.firefox_refused", "note.login", "note.http_bot",
    "note.parked", "note.soft404_title", "note.to_home", "note.moved", "note.home_forwards", "note.temp_redirect", "note.not_web",
    "note.search_template", "note.dns_trouble", "note.no_answer", "note.unresolvable", "note.no_domain",
    "note.connect_failed", "note.http_error", "note.cert_chain", "note.cert_local", "note.cert_warns",
    "note.cert", "note.http_only", "note.search_probe", "note.search_lost", "note.search_answers",
)


@pytest.mark.parametrize("key", STORED_NOTE_KEYS)
def test_a_note_stored_by_an_earlier_version_can_still_be_read(key: str) -> None:
    assert i18n.notes_from_json(json.dumps([[key, {}]])) == (Msg(key, ()),)


def test_every_note_a_check_can_store_is_on_the_list_of_stored_keys() -> None:
    assert {key for key in i18n.TEXTS if key.startswith("note.")} <= set(STORED_NOTE_KEYS)
