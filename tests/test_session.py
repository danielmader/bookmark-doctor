from pathlib import Path

import pytest
from conftest import refuse_saves

from bookmark_doctor import i18n, settings
from bookmark_doctor.checker import CheckResult, Status
from bookmark_doctor.profiles import Profile
from bookmark_doctor.session import (
    UNDO_STEPS,
    WHITELIST_STEPS,
    Session,
    SettingsNotSaved,
)
from bookmark_doctor.store import Change

A, B, TRACKED = "https://a.example/", "https://b.example/", "https://c.example/p?utm_source=mail"


@pytest.fixture
def session(db, places_path: Path, monkeypatch) -> Session:
    monkeypatch.setenv("XDG_DATA_HOME", str(places_path.parent / "data"))
    for url in (A, B, TRACKED):
        db.bookmark(url, url[8], tags=("x",))
    db.conn.close()
    session = Session(Profile("work", places_path.parent))
    session.reload()
    return session


def guid(session: Session, url: str) -> str:
    return next(r.bookmark.guid for r in session.rows if r.bookmark.url == url)


def plans(session: Session) -> dict[str, Change]:
    return {r.bookmark.url: r.change for r in session.rows if r.change}


def test_reload_joins_the_bookmarks_with_the_stored_state(session: Session) -> None:
    session.store.record([CheckResult(A, Status.DEAD, checked_at=1)])
    session.store.set_ignored([B], True)
    session.reload()
    assert [(r.bookmark.url, r.status, r.ignored) for r in session.rows] == [
        (A, Status.DEAD, False), (B, None, True), (TRACKED, None, False),
    ]
    assert session.by_guid[guid(session, A)].bookmark.url == A


def test_a_new_plan_adds_to_the_fields_already_planned(session: Session) -> None:
    g = guid(session, A)
    session.plan([Change(g, "update", title="T")], "key.edit")
    session.plan([Change(g, "update", url="https://new.example/")], "key.suggestion")
    assert plans(session) == {A: Change(g, "update", "T", "https://new.example/", None)}
    session.plan([Change(g, "delete")], "key.delete")
    assert plans(session) == {A: Change(g, "delete")}


def test_a_replaced_plan_keeps_no_field_of_the_old_one(session: Session) -> None:
    g = guid(session, A)
    session.plan([Change(g, "update", title="T", url="https://new.example/")], "key.edit")
    session.replace_plan(Change(g, "update", url="https://new.example/"), "key.edit")
    assert plans(session) == {A: Change(g, "update", url="https://new.example/")}
    session.replace_plan(Change(g, "update"), "key.edit")  # every field back to the bookmark's own
    assert plans(session) == {}


def test_dropping_plans_leaves_the_others(session: Session) -> None:
    session.plan([Change(guid(session, u), "delete") for u in (A, B)], "key.delete")
    session.drop_plans([guid(session, A)], "key.unqueue")
    assert list(plans(session)) == [B]


def test_unignore_takes_back_the_address_and_the_domain(session: Session) -> None:
    a, b = session.by_guid[guid(session, A)], session.by_guid[guid(session, B)]
    session.ignore([a])
    session.whitelist([b], "skip", "key.ignore")
    assert [(r.ignored, r.domain_skipped) for r in session.rows] == [(True, False), (True, True), (False, False)]
    session.unignore(session.rows[:2])
    assert not any(r.ignored for r in session.rows)
    assert settings.load().skip_domains == []


def test_allowing_parameters_takes_the_link_out_of_the_trackers(session: Session) -> None:
    tracked = session.by_guid[guid(session, TRACKED)]
    assert tracked.tracked
    session.whitelist([tracked], "allow_params", "key.whitelist")
    assert not session.by_guid[tracked.bookmark.guid].tracked


def test_undo_takes_the_steps_back_one_by_one_and_names_them(session: Session) -> None:
    a = session.by_guid[guid(session, A)]
    assert not session.can_undo and session.undo() is None
    session.plan([Change(a.bookmark.guid, "delete")], "key.delete")
    session.whitelist([a], "skip", "key.whitelist")
    assert session.undo() == i18n.t("key.whitelist")
    assert settings.load().skip_domains == [] and list(plans(session)) == [A]
    assert session.undo() == i18n.t("key.delete")
    assert plans(session) == {} and not session.can_undo


def test_undo_keeps_a_limited_number_of_steps(session: Session) -> None:
    for _ in range(UNDO_STEPS + 5):
        session.ignore(session.rows[:1])
    assert sum(1 for _ in iter(session.undo, None)) == UNDO_STEPS


def test_forgetting_the_steps_leaves_nothing_to_undo(session: Session) -> None:
    session.ignore(session.rows[:1])
    session.forget_undo()
    assert not session.can_undo


def test_every_whitelist_step_has_its_message() -> None:
    assert all(f"ui.whitelist_{step}" in i18n.TEXTS for step in WHITELIST_STEPS)


def test_a_plan_replaced_by_itself_is_no_step(session: Session) -> None:
    same = Change(guid(session, A), "update", title="T")
    session.plan([same], "key.edit")
    session.forget_undo()
    session.replace_plan(same, "key.edit")
    assert not session.can_undo


def test_unignoring_an_address_leaves_the_settings_file_alone(session: Session) -> None:
    session.ignore(session.rows[:1])
    assert not settings.path().exists()
    session.unignore(session.rows[:1])
    assert not settings.path().exists()


def test_a_whitelist_step_that_cannot_be_saved_changes_nothing(session: Session, monkeypatch) -> None:
    refuse_saves(monkeypatch)
    with pytest.raises(SettingsNotSaved, match="read-only folder"):
        session.whitelist(session.rows[:1], "skip", "key.whitelist")
    assert not session.can_undo and not settings.path().exists()


def test_an_unignore_whose_domain_cannot_be_saved_changes_nothing(session: Session, monkeypatch) -> None:
    session.whitelist(session.rows[:1], "skip", "key.ignore")
    session.ignore(session.rows[1:2])
    session.forget_undo()
    refuse_saves(monkeypatch)
    with pytest.raises(SettingsNotSaved):
        session.unignore(session.rows[:2])
    assert session.store.ignored() == {B} and settings.load().skip_domains == ["a.example"]  # the rows are stale here
    assert not session.can_undo


def test_an_undo_whose_settings_cannot_be_saved_changes_nothing(session: Session) -> None:
    a = session.by_guid[guid(session, A)]
    session.ignore([a])
    session.whitelist([a], "skip", "key.ignore")
    session.forget_undo()
    session.unignore([session.by_guid[a.bookmark.guid]])  # the one step that changes store and settings
    assert A not in session.store.ignored() and settings.load().skip_domains == []
    with pytest.MonkeyPatch.context() as refusing:  # a scoped patch: undoing monkeypatch would drop the test folders too
        refuse_saves(refusing)
        with pytest.raises(SettingsNotSaved):
            session.undo()
    assert A not in session.store.ignored() and settings.load().skip_domains == []
    assert session.undo() == i18n.t("key.unignore")  # still there to take back
    assert A in session.store.ignored() and settings.load().skip_domains == ["a.example"]


def test_undoing_a_step_without_settings_leaves_the_settings_of_others(session: Session) -> None:
    session.plan([Change(guid(session, A), "delete")], "key.delete")
    settings.save(settings.Settings(skip_domains=["other.example"]))  # another window, or a hand edit
    session.undo()
    assert settings.load().skip_domains == ["other.example"]


def test_a_failed_save_keeps_a_full_undo_list_as_it_was(session: Session) -> None:
    for _ in range(UNDO_STEPS):
        session.ignore(session.rows[:1])
    with pytest.MonkeyPatch.context() as refusing:
        refuse_saves(refusing)
        with pytest.raises(SettingsNotSaved):
            session.whitelist(session.rows[:1], "skip", "key.whitelist")
    assert sum(1 for _ in iter(session.undo, None)) == UNDO_STEPS


def test_undoing_a_plan_needs_no_settings_file(session: Session, monkeypatch) -> None:
    session.plan([Change(guid(session, A), "delete")], "key.delete")
    refuse_saves(monkeypatch)
    assert session.undo() == i18n.t("key.delete")
    assert plans(session) == {} and not settings.path().exists()


def another_window(**whitelists) -> None:
    """Change the settings file as another window, or a hand edit, would."""
    prefs = settings.load()
    for name, value in whitelists.items():
        setattr(prefs, name, value)
    settings.save(prefs)


def test_undoing_a_skip_keeps_the_domains_others_added_since(session: Session) -> None:
    session.whitelist(session.rows[:1], "skip", "key.whitelist")
    another_window(skip_domains=[*settings.load().skip_domains, "other.example"])
    session.undo()
    assert settings.load().skip_domains == ["other.example"]


def test_undoing_an_unskip_keeps_the_domains_others_added_since(session: Session) -> None:
    session.whitelist(session.rows[:1], "skip", "key.whitelist")
    session.forget_undo()
    session.unignore(session.rows[:1])
    another_window(skip_domains=["other.example"])
    session.undo()
    assert sorted(settings.load().skip_domains) == ["a.example", "other.example"]


def test_undoing_allowed_parameters_keeps_the_parameters_others_allowed_since(session: Session) -> None:
    session.whitelist([session.by_guid[guid(session, TRACKED)]], "allow_params", "key.whitelist")
    another_window(allowed_params={**settings.load().allowed_params, "other.example": ["ref"]})
    session.undo()
    assert settings.load().allowed_params == {"other.example": ["ref"]}


def test_a_whitelist_step_that_changes_nothing_leaves_the_settings_file_alone(session: Session, monkeypatch) -> None:
    session.whitelist([session.by_guid[guid(session, A)]], "allow_params", "key.whitelist")  # A has no trackers
    assert not settings.path().exists()
    another_window(skip_domains=["other.example"])
    refuse_saves(monkeypatch)
    session.undo()
    assert settings.load().skip_domains == ["other.example"]


def test_undoing_the_unignore_of_an_address_needs_no_settings_file(session: Session, monkeypatch) -> None:
    session.ignore(session.rows[:1])
    session.forget_undo()
    session.unignore(session.rows[:1])
    refuse_saves(monkeypatch)
    assert session.undo() == i18n.t("key.unignore")
    assert session.rows[0].ignored and not settings.path().exists()


def test_undoing_a_skip_leaves_the_entries_it_did_not_touch_as_they_are_now(session: Session) -> None:
    another_window(skip_domains=["x.example", "y.example"])
    session.whitelist(session.rows[:1], "skip", "key.whitelist")
    another_window(skip_domains=["x.example", "a.example"])  # y.example removed elsewhere
    session.undo()
    assert settings.load().skip_domains == ["x.example"]


def test_undoing_an_unskip_adds_no_domain_twice(session: Session) -> None:
    session.whitelist(session.rows[:1], "skip", "key.whitelist")
    session.forget_undo()
    session.unignore(session.rows[:1])
    another_window(skip_domains=["a.example"])  # put back elsewhere
    session.undo()
    assert settings.load().skip_domains == ["a.example"]


def test_undoing_allowed_parameters_keeps_those_the_host_had_before(session: Session) -> None:
    another_window(allowed_params={"c.example": ["ref"]})
    session.whitelist([session.by_guid[guid(session, TRACKED)]], "allow_params", "key.whitelist")
    assert settings.load().allowed_params == {"c.example": ["ref", "utm_source"]}
    session.undo()
    assert settings.load().allowed_params == {"c.example": ["ref"]}


def test_undoing_a_step_that_others_took_back_already_writes_nothing(session: Session, monkeypatch) -> None:
    session.whitelist(session.rows[:1], "skip", "key.whitelist")
    another_window(skip_domains=[])
    refuse_saves(monkeypatch)
    assert session.undo() == i18n.t("key.whitelist")
    assert settings.load().skip_domains == []


def test_undoing_parameters_that_others_took_back_already_writes_nothing(session: Session, monkeypatch) -> None:
    session.whitelist([session.by_guid[guid(session, TRACKED)]], "allow_params", "key.whitelist")
    another_window(allowed_params={})
    refuse_saves(monkeypatch)
    assert session.undo() == i18n.t("key.whitelist")
    assert settings.load().allowed_params == {}
