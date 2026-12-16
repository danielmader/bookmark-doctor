import asyncio
import sqlite3
import time
from pathlib import Path

import pytest
from conftest import refuse_saves
from textual.geometry import Region
from textual.widgets import DataTable, Input, Markdown, OptionList

from bookmark_doctor import i18n, settings
from bookmark_doctor.checker import CheckResult, Status
from bookmark_doctor.dialogs import _help_markdown, tag_suggestions, with_tag
from bookmark_doctor.palette import COLORS, RED, YELLOW
from bookmark_doctor.places import Bookmark
from bookmark_doctor.profiles import Profile
from bookmark_doctor.review import CATEGORIES, build_rows
from bookmark_doctor.store import Change, Store, Verdict
from bookmark_doctor.tui import (
    SIDEBAR_TEXT,
    BookmarkDoctor,
    _care_cell,
    _category_prompt,
    _columns,
    _status_cell,
)


@pytest.fixture
def profile(db, places_path: Path, monkeypatch) -> Profile:
    monkeypatch.setenv("XDG_DATA_HOME", str(places_path.parent / "data"))
    db.bookmark("https://example.com/a", "Beispiel", tags=("x",))
    db.bookmark("https://example.com/b?utm_source=mail", "Mit Tracker")
    db.conn.close()
    return Profile("test", places_path.parent)


def drive(app: BookmarkDoctor, keys: list[str], size: tuple[int, int] = (80, 24)):
    async def go():
        async with app.run_test(size=size) as pilot:
            await pilot.pause()
            await pilot.press(*keys)
            await pilot.pause()
        return app.return_value

    return asyncio.run(go())


def test_language_key_restarts_where_we_were_in_the_other_language(profile: Profile) -> None:
    result = drive(BookmarkDoctor(profile, "all"), ["L"])
    assert result == ["--lang", "de", "-p", str(profile.path), "tui", "--category", "all"]


@pytest.mark.parametrize(
    ("category", "keys", "button", "then_undo"),
    [
        ("all", ["w"], "#skip", False),  # whitelist the domain
        ("all", ["i"], "#domain", False),  # ignore the domain
        ("ignored", ["m", "i"], None, False),  # take the domain off the whitelist
        ("all", ["i"], "#domain", True),  # saved; its undo is not
    ],
    ids=["whitelist", "ignore-domain", "unignore", "undo"],
)
def test_settings_that_cannot_be_saved_are_a_message_in_the_tui(
    profile: Profile, category: str, keys: list[str], button: str | None, then_undo: bool
) -> None:
    if category == "ignored":
        settings.save(settings.Settings(skip_domains=["example.com"]))

    async def go() -> tuple[list[str], settings.Settings]:
        app = BookmarkDoctor(profile, category)
        with pytest.MonkeyPatch.context() as refusing:  # a scoped patch: undoing monkeypatch would drop the test folders too
            async with app.run_test(size=(140, 30)) as pilot:
                await pilot.pause()
                if not then_undo:
                    refuse_saves(refusing)
                before = settings.load()
                await press_each(pilot, keys)
                if button:
                    await pilot.click(button)
                    await pilot.pause()
                if then_undo:
                    refuse_saves(refusing)
                    before = settings.load()
                    await press_each(pilot, ["z"])
                return [n.message for n in app._notifications], before

    messages, before = asyncio.run(go())
    assert any("read-only folder" in m for m in messages)
    assert settings.load() == before


def test_sidebar_shows_groups_and_counts(profile: Profile) -> None:
    async def go():
        app = BookmarkDoctor(profile)
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            options = app.query_one("#categories", OptionList)
            return [str(options.get_option_at_index(i).prompt) for i in range(options.option_count)]

    prompts = asyncio.run(go())
    assert prompts[0].startswith("━ work ━")
    assert prompts.index("") < prompts.index(next(p for p in prompts if p.startswith("━ link status ━")))
    assert any(p.startswith("∑ all") and p.endswith(" 2") for p in prompts)
    assert any(p.startswith("○ unchecked") and p.endswith(" 2") for p in prompts)


def run_keys_and_click(app: BookmarkDoctor, keys: list[str], button: str) -> None:
    async def go():
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            await pilot.press(*keys)
            await pilot.pause()
            await pilot.click(button)
            await pilot.pause()

    asyncio.run(go())


def test_whitelist_allows_the_tracker_parameters_of_the_row(profile: Profile) -> None:
    app = BookmarkDoctor(profile, "tracker")
    run_keys_and_click(app, ["w"], "#allow_params")
    assert settings.load().allowed_params == {"example.com": ["utm_source"]}
    assert [r.bookmark.title for r in app.rows if r.tracker] == []


def test_whitelist_can_stop_checking_a_domain(profile: Profile) -> None:
    app = BookmarkDoctor(profile, "all")
    run_keys_and_click(app, ["w"], "#skip")
    assert settings.load().skip_domains == ["example.com"]
    assert all(r.domain_skipped and r.ignored for r in app.rows)


@pytest.mark.parametrize("width", [80, 100, 140, 200])
def test_table_fits_the_terminal(profile: Profile, width: int) -> None:
    async def go():
        app = BookmarkDoctor(profile, "all")
        async with app.run_test(size=(width, 24)) as pilot:
            await pilot.pause()
            table = app.query_one("#table")
            return table.virtual_size.width, table.scrollable_content_region.width

    needed, available = asyncio.run(go())
    assert needed <= available


def test_help_opens_with_the_category_explanations(profile: Profile) -> None:
    async def go():
        app = BookmarkDoctor(profile)
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            await pilot.press("question_mark")
            await pilot.pause()
            return type(app.screen).__name__, app.screen.query_one("#help-text", Markdown).source

    screen, text = asyncio.run(go())
    assert screen == "HelpScreen"
    assert "tracking parameters" in text


@pytest.fixture
def markup_profile(db, places_path: Path, monkeypatch) -> Profile:
    monkeypatch.setenv("XDG_DATA_HOME", str(places_path.parent / "data"))
    folder = db.folder("[/x] [bold")
    db.bookmark("https://example.com/[/y]", "[/oops] [bold", parent=folder)
    db.conn.close()
    return Profile("test", places_path.parent)


def test_titles_with_markup_characters_show_and_can_be_deleted(markup_profile: Profile) -> None:
    async def go():
        app = BookmarkDoctor(markup_profile, "all")
        async with app.run_test(size=(140, 30)) as pilot:
            await pilot.pause()
            await pilot.press("d")
            await pilot.pause()
            await pilot.press("y")
            await pilot.pause()
            await pilot.press("e")
            await pilot.pause()
            return type(app.screen).__name__, [r.change for r in app.rows]

    screen, changes = asyncio.run(go())
    assert screen == "EditScreen"
    assert changes[0] is not None and changes[0].action == "delete"


def test_checking_the_list_leaves_out_ignored_and_whitelisted_links(profile: Profile, monkeypatch) -> None:
    settings.save(settings.Settings(skip_domains=["example.com"]))
    checked = []

    async def fake_check(store, urls, on_result=None):
        checked.extend(urls)
        return []

    monkeypatch.setattr("bookmark_doctor.actions.check_and_record", fake_check)
    drive(BookmarkDoctor(profile, "all"), ["c", "r"])
    assert checked == []


def test_language_switch_restarts_into_a_command_line_cli_understands(profile: Profile, monkeypatch) -> None:
    from bookmark_doctor import cli, tui

    calls = []
    monkeypatch.setattr(tui.BookmarkDoctor, "run", lambda self: drive(BookmarkDoctor(profile, "all"), ["L"]))
    monkeypatch.setattr(tui.system, "restart", calls.append)
    tui.run(profile, "all")
    (argv,) = calls
    assert argv[:2] == ["-m", "bookmark_doctor.cli"]
    args = cli.build_parser().parse_args(argv[2:])
    assert (args.lang, args.profile, args.command, args.category) == ("de", str(profile.path), "tui", "all")
    assert cli.choose_language(argv[2:]) == [] and settings.load().language == "de"  # the restart remembers it


def test_language_switch_before_a_profile_is_chosen(monkeypatch) -> None:
    monkeypatch.setattr("bookmark_doctor.tui.discover_profiles", list)
    result = drive(BookmarkDoctor(None, "all"), ["L"])
    assert result == ["--lang", "de", "tui", "--category", "all"]


def test_moving_through_the_sidebar_skips_headings_and_blank_lines(profile: Profile) -> None:
    async def go():
        app = BookmarkDoctor(profile, "problems")
        async with app.run_test(size=(80, 40)) as pilot:
            await pilot.pause()
            options = app.query_one("#categories", OptionList)
            options.focus()
            seen = []
            for key in ["down"] * len(CATEGORIES) + ["up"] * len(CATEGORIES):
                await pilot.press(key)
                await pilot.pause()
                option = options.highlighted_option
                assert option is not None
                seen.append((option.id, app.category_key))
            return seen

    seen = asyncio.run(go())
    assert all(opt is not None and opt == key for opt, key in seen), seen
    assert {key for _, key in seen} == {c.key for c in CATEGORIES}


def test_every_category_has_a_colour() -> None:
    assert COLORS.keys() == {c.key for c in CATEGORIES}


def test_status_cell_marks_a_planned_delete_red_and_a_change_yellow() -> None:
    url = "https://example.com/"
    marks = [Bookmark(g, g, url + g, "Menu", ("t",), None, 0) for g in ("del", "edit")]
    pending = {"del": Change("del", "delete"), "edit": Change("edit", "update", url="https://example.org/")}
    cells = {r.bookmark.guid: _status_cell(r) for r in build_rows(marks, {}, set(), pending)}
    assert cells["del"].plain.startswith("✎") and RED in str(cells["del"].style)
    assert cells["edit"].plain.startswith("✎") and YELLOW in str(cells["edit"].style)


def test_the_care_column_fits_every_tidy_up_symbol_and_the_help_names_them() -> None:
    url = "https://example.com/?utm_source=x"
    marks = [Bookmark(g, "Widgetpro | Shop", url, "Menu", (), None, 0) for g in ("a", "b")]
    verdicts = {url: Verdict(CheckResult(url, Status.OK, checked_at=1, page_title="Online casino bonus"), 1, 1)}
    row = build_rows(marks, verdicts, set(), {})[0]
    symbols = _care_cell(row).plain
    assert symbols == "".join(c.symbol for c in CATEGORIES if c.group == "care")
    assert {key: width for _, key, width in _columns(80)}["care"] >= len(symbols)
    help_line = next(line for line in _help_markdown([]).splitlines() if "tidy-up symbols" in line)
    assert all(f"`{s}`" in help_line for s in symbols), help_line


def test_care_cell_shows_the_symbol_of_each_tidy_up_category() -> None:
    (row,) = build_rows([Bookmark("g", "g", "https://example.com/?utm_source=x", "Menu", (), None, 0)], {}, set(), {})
    assert _care_cell(row).plain == "◎#"


@pytest.fixture
def busy_profile(db, places_path: Path, monkeypatch) -> Profile:
    monkeypatch.setenv("XDG_DATA_HOME", str(places_path.parent / "data"))
    folder = db.folder("A folder with a rather long name for the detail panel")
    url = "https://example.com/" + "/".join(["section"] * 12) + "?utm_source=newsletter&id=7"
    db.bookmark(url, "A long title " * 8, parent=folder, tags=("one", "two"), keyword="kw")
    db.conn.close()
    return Profile("test", places_path.parent)


def test_a_planned_change_stays_visible_in_a_full_detail_panel(busy_profile: Profile) -> None:
    async def go():
        app = BookmarkDoctor(busy_profile, "all")
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            await pilot.press("d", "y")
            await pilot.pause()
            box, text = app.query_one("#detail-info"), app.query_one("#detail-text")
            shown = Region(0, 0, text.size.width, box.scrollable_content_region.height)
            return "\n".join(s.text for s in text.render_lines(shown))

    visible = asyncio.run(go())
    assert "planned" in visible.lower(), visible


def test_the_detail_panel_shows_the_folder_path_on_a_line_of_its_own(busy_profile: Profile) -> None:
    async def go():
        app = BookmarkDoctor(busy_profile, "all")
        async with app.run_test(size=(200, 30)) as pilot:
            await pilot.pause()
            text = app.query_one("#detail-text")
            return [s.text.rstrip() for s in text.render_lines(Region(0, 0, text.size.width, text.size.height))]

    lines = asyncio.run(go())
    assert "Folder: Menu > A folder with a rather long name for the detail panel" in lines, lines
    assert lines[0].rstrip().endswith("A long title")  # the title stands alone


@pytest.mark.parametrize("key", ["c", "C", "r", "o", "b", "space", "m", "e", "u", "d", "i", "w", "x", "a", "slash"])
def test_bookmark_keys_do_nothing_before_a_profile_is_chosen(key: str, monkeypatch) -> None:
    monkeypatch.setattr("bookmark_doctor.tui.discover_profiles", list)
    drive(BookmarkDoctor(None, "all"), [key])  # raises if the app crashed


def test_p_in_the_profile_picker_does_not_open_a_second_one(tmp_path: Path, monkeypatch) -> None:
    two = [Profile("a", tmp_path / "a"), Profile("b", tmp_path / "b")]
    monkeypatch.setattr("bookmark_doctor.tui.discover_profiles", lambda: two)

    async def go():
        app = BookmarkDoctor(None, "all")
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            await pilot.press("p")
            await pilot.pause()
            return [type(s).__name__ for s in app.screen_stack]

    assert asyncio.run(go()).count("ProfileScreen") == 1


def test_marks_do_not_follow_into_another_category(profile: Profile) -> None:
    async def go():
        app = BookmarkDoctor(profile, "all")
        async with app.run_test(size=(140, 30)) as pilot:
            await pilot.pause()
            await pilot.press("m")  # both bookmarks
            options = app.query_one("#categories", OptionList)
            options.highlighted = options.get_option_index("tracker")  # shows one of them
            await pilot.pause()
            await pilot.press("d")
            await pilot.pause()
            await pilot.press("y")
            await pilot.pause()
            return [r.bookmark.url for r in app.rows if r.change is not None]

    assert asyncio.run(go()) == ["https://example.com/b?utm_source=mail"]


def test_a_search_clears_the_marks(profile: Profile) -> None:
    async def go():
        app = BookmarkDoctor(profile, "all")
        async with app.run_test(size=(140, 30)) as pilot:
            await pilot.pause()
            await pilot.press("m", "slash", "u", "t", "m")
            await pilot.pause()
            return set(app.marked)

    assert asyncio.run(go()) == set()


def test_rows_that_leave_the_list_lose_their_marks(profile: Profile) -> None:
    async def go():
        app = BookmarkDoctor(profile, "unchecked")
        async with app.run_test(size=(140, 30)) as pilot:
            await pilot.pause()
            await pilot.press("m", "i", "enter")  # both are ignored now (the address, the default), so they leave "unchecked"
            await pilot.pause()
            return set(app.marked)

    assert asyncio.run(go()) == set()


def test_the_footer_offers_the_keys_that_fit_the_list(profile: Profile) -> None:
    contextual = ("accept_suggestion", "unqueue", "check_firefox")

    async def go(category: str, queue: bool = False):
        app = BookmarkDoctor(profile, category)
        async with app.run_test(size=(140, 30)) as pilot:
            await pilot.pause()
            if queue:
                await pilot.press("u")
                await pilot.pause()
            return {a for a in contextual if app.check_action(a, ())}

    assert asyncio.run(go("tracker")) == {"accept_suggestion"}  # the row has a cleaned URL to offer
    assert asyncio.run(go("ok")) == set()  # an empty list
    assert asyncio.run(go("tracker", queue=True)) == {"accept_suggestion", "unqueue"}


@pytest.mark.parametrize("width", [40, 80, 120])
def test_the_footer_shows_every_offered_key_in_full(profile: Profile, width: int) -> None:
    from bookmark_doctor.keybar import KeyBar, _KeyText

    async def go():
        app = BookmarkDoctor(profile, "tracker")
        async with app.run_test(size=(width, 30)) as pilot:
            bar = app.query_one(KeyBar)
            for _ in range(100):  # the bar rebuilds its keys at the start, and pause() may return before they are laid out
                await pilot.pause()
                keys = bar.query(_KeyText)
                if keys and all(k.size.height for k in keys):
                    break
            offered = [b.description for _, b, enabled, _ in app.screen.active_bindings.values() if b.show and enabled]
            return offered, bar.text(), bar.size.height

    offered, text, height = asyncio.run(go())
    assert len(offered) > 9  # more than the old footer
    for label in offered:
        assert label in text.replace("\n", " ")
    assert height == len(text.splitlines())  # no line is cut off, however narrow


def test_dropping_a_change_where_there_is_none_says_so(profile: Profile) -> None:
    async def go():
        app = BookmarkDoctor(profile, "all")
        said: list[str] = []
        app.notify = lambda message, **kwargs: said.append(message)  # a spy on the notices
        async with app.run_test(size=(140, 30)) as pilot:
            await pilot.pause()
            assert app.store is not None
            planned, other = app.rows[1].bookmark.guid, app.rows[0].bookmark.guid
            app.store.queue(Change(planned, "delete"))  # x is offered, but not for the cursor row
            app.rebuild()
            table = app.query_one("#table", DataTable)
            table.move_cursor(row=table.get_row_index(other))
            await pilot.press("x")
            await pilot.pause()
            return said

    assert any("no change planned for this row" in m.lower() for m in asyncio.run(go()))


def test_tag_suggestions_match_the_word_being_typed() -> None:
    from collections import Counter


    known = Counter({"python": 5, "Pyramids": 1, "happy": 3, "news": 2})
    assert tag_suggestions("news, py", known) == ["python", "Pyramids", "happy"]  # start first, by use
    assert tag_suggestions("python, py", known) == ["Pyramids", "happy"]  # not twice
    assert tag_suggestions("news, ", known) == []  # nothing typed yet
    assert tag_suggestions("PY", known)[:1] == ["python"]  # case does not matter
    assert with_tag("news, py", "python") == "news, python, "
    assert with_tag("py", "Pyramids") == "Pyramids, "


@pytest.fixture
def tagged_profile(db, places_path: Path, monkeypatch) -> Profile:
    monkeypatch.setenv("XDG_DATA_HOME", str(places_path.parent / "data"))
    db.bookmark("https://example.com/a", "A", tags=("python", "news"))
    db.bookmark("https://example.com/b", "B", tags=("python",))
    db.bookmark("https://example.com/c", "C")
    db.conn.close()
    return Profile("test", places_path.parent)


def test_the_edit_dialog_offers_existing_tags_while_typing(tagged_profile: Profile) -> None:
    async def go():
        app = BookmarkDoctor(tagged_profile, "untagged")  # only C
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            await pilot.press("e")
            await pilot.pause()
            app.screen.query_one("#tags", Input).focus()
            await pilot.press("p", "y")
            await pilot.pause()
            offered = [str(o.prompt) for o in app.screen.query_one("#tag-list", OptionList).options]
            await pilot.press("down", "enter")
            await pilot.pause()
            return offered, app.screen.query_one("#tags", Input).value

    offered, value = asyncio.run(go())
    assert offered == ["python"]
    assert value == "python, "


def test_escape_in_the_tag_list_goes_back_to_the_tags_not_out_of_the_dialog(tagged_profile: Profile) -> None:
    async def go():
        app = BookmarkDoctor(tagged_profile, "untagged")
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            await pilot.press("e")
            await pilot.pause()
            app.screen.query_one("#tags", Input).focus()
            await pilot.press("p", "down", "escape")
            await pilot.pause()
            screen = app.screen
            return type(screen).__name__, screen.focused is screen.query_one("#tags", Input)

    assert asyncio.run(go()) == ("EditScreen", True)


def test_the_edit_dialog_fits_80_by_24_with_the_tag_list_open(tagged_profile: Profile) -> None:
    async def go():
        app = BookmarkDoctor(tagged_profile, "untagged")
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            await pilot.press("e")
            await pilot.pause()
            app.screen.query_one("#tags", Input).focus()
            await pilot.press("p")
            await pilot.pause()
            save = app.screen.query_one("#save")
            save.scroll_visible(animate=False)
            await pilot.pause()
            return Region(0, 0, 80, 24).contains_region(save.region), save.region.height

    inside, height = asyncio.run(go())
    assert inside and height > 0


def test_tags_planned_for_another_bookmark_are_offered_too(tagged_profile: Profile) -> None:
    async def go():
        app = BookmarkDoctor(tagged_profile, "untagged")
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            assert app.store is not None
            other = next(r for r in app.rows if r.bookmark.tags)
            app.store.queue(Change(other.bookmark.guid, "update", tags=("recipes",)))
            app.rebuild()
            await pilot.press("e")
            await pilot.pause()
            app.screen.query_one("#tags", Input).focus()
            await pilot.press("r", "e")
            await pilot.pause()
            return [str(o.prompt) for o in app.screen.query_one("#tag-list", OptionList).options]

    assert asyncio.run(go()) == ["recipes"]


def press_and_click(app: BookmarkDoctor, keys: list[str], button: str, after: tuple[str, ...] = ()) -> None:
    async def go():
        async with app.run_test(size=(140, 30)) as pilot:
            await pilot.pause()
            await pilot.press(*keys)
            await pilot.pause()
            await pilot.click(button)
            await pilot.pause()
            await pilot.press(*after)
            await pilot.pause()

    asyncio.run(go())


def test_ignore_asks_whether_the_address_or_the_whole_domain(profile: Profile) -> None:
    app = BookmarkDoctor(profile, "all")
    press_and_click(app, ["i"], "#address")
    assert sum(r.ignored for r in app.rows) == 1  # the row under the cursor
    assert settings.load().skip_domains == []


def test_ignore_can_take_the_whole_domain(profile: Profile) -> None:
    app = BookmarkDoctor(profile, "all")
    press_and_click(app, ["i"], "#domain")
    assert settings.load().skip_domains == ["example.com"]
    assert all(r.ignored and r.domain_skipped for r in app.rows)


def test_unignore_also_takes_the_domain_off_the_whitelist(profile: Profile) -> None:
    settings.save(settings.Settings(skip_domains=["example.com"]))
    app = BookmarkDoctor(profile, "ignored")
    drive(app, ["m", "i"])
    assert settings.load().skip_domains == []
    assert not any(r.ignored for r in app.rows)


def test_the_ignore_key_turns_into_unignore_on_ignored_rows(profile: Profile) -> None:
    async def go(category: str):
        app = BookmarkDoctor(profile, category)
        async with app.run_test(size=(140, 30)) as pilot:
            await pilot.pause()
            return {a for a in ("ignore", "unignore") if app.check_action(a, ())}

    settings.save(settings.Settings(skip_domains=["example.com"]))
    assert asyncio.run(go("ignored")) == {"unignore"}
    settings.save(settings.Settings())
    assert asyncio.run(go("all")) == {"ignore"}


def test_undo_takes_back_the_last_steps_one_by_one(profile: Profile) -> None:
    app = BookmarkDoctor(profile, "all")
    press_and_click(app, ["i"], "#domain", after=("z",))
    assert settings.load().skip_domains == []
    assert not any(r.ignored for r in app.rows)

    async def go():
        app = BookmarkDoctor(profile, "all")
        async with app.run_test(size=(140, 30)) as pilot:
            await pilot.pause()
            assert not app.check_action("undo", ())  # nothing to undo yet
            await pilot.press("d", "y", "x")  # plan a delete, then drop it again
            await pilot.pause()
            assert app.check_action("undo", ())
            await pilot.press("z")  # brings the dropped delete back
            await pilot.pause()
            planned = [r.change.action for r in app.rows if r.change]
            await pilot.press("z")  # takes the delete back
            await pilot.pause()
            return planned, [r.change for r in app.rows if r.change], app.check_action("undo", ())

    planned, left, can_undo = asyncio.run(go())
    assert planned == ["delete"]
    assert left == []
    assert not can_undo


def test_address_and_suggestion_stand_aligned_at_the_bottom_of_the_detail_panel(profile: Profile) -> None:
    async def go():
        app = BookmarkDoctor(profile, "tracker")
        async with app.run_test(size=(140, 30)) as pilot:
            await pilot.pause()
            box, links = app.query_one("#detail"), app.query_one("#detail-links")
            strips = links.render_lines(Region(0, 0, links.size.width, links.size.height))
            lines = [s.text.rstrip() for s in strips]
            url_styles = [seg.style for s in strips for seg in s if "example.com" in seg.text and seg.style]
            return lines, url_styles, links.region.bottom, box.content_region.bottom

    lines, url_styles, links_bottom, box_bottom = asyncio.run(go())
    address, suggestion = lines[-2:]
    assert address.startswith("Address:") and address.endswith("https://example.com/b?utm_source=mail")
    assert suggestion.startswith("Suggestion:") and suggestion.endswith("https://example.com/b")
    assert address.index("https") == suggestion.index("https")  # one below the other, to compare
    assert len(url_styles) == 2 and all(s.underline for s in url_styles)
    assert links_bottom == box_bottom  # the last lines of the panel


def test_long_urls_make_the_detail_panel_taller_instead_of_being_cut(busy_profile: Profile) -> None:
    async def go():
        app = BookmarkDoctor(busy_profile, "all")
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            box, info, links = (app.query_one(f"#{w}") for w in ("detail", "detail-info", "detail-links"))
            return box.content_region, info.region, links.region, links.virtual_size.height

    box, info, links, needed = asyncio.run(go())
    assert links.height == needed  # every wrapped line of both URLs
    assert links.bottom == box.bottom
    assert info.height >= 2 and info.bottom == links.y


@pytest.mark.parametrize("field", ["title", "url", "tags"])
def test_enter_in_a_field_of_the_edit_dialog_saves(tagged_profile: Profile, field: str) -> None:
    async def go():
        app = BookmarkDoctor(tagged_profile, "untagged")
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            await pilot.press("e")
            await pilot.pause()
            app.screen.query_one(f"#{field}", Input).focus()
            await pilot.press("end", "z", "enter")
            await pilot.pause()
            return type(app.screen).__name__, [r.change for r in app.rows if r.change]

    screen, changes = asyncio.run(go())
    assert screen == "Screen"  # the dialog is closed
    assert len(changes) == 1 and getattr(changes[0], field) is not None


@pytest.mark.parametrize(("typed", "offered", "result"), [
    ("", ["news", "python"], "news, "),  # every tag, alphabetically
    ("news, ", ["python"], "news, python, "),  # a tag already in the line is left out
    ("zzz", ["news", "python"], "zzz, news, "),  # a new tag that matches nothing stays
])
def test_down_in_the_tag_line_offers_every_tag(tagged_profile: Profile, typed: str, offered: list[str], result: str) -> None:
    async def go():
        app = BookmarkDoctor(tagged_profile, "untagged")
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            await pilot.press("e")
            await pilot.pause()
            tags = app.screen.query_one("#tags", Input)
            tags.focus()
            await pilot.press(*typed, "down")
            await pilot.pause()
            shown = [str(o.prompt) for o in app.screen.query_one("#tag-list", OptionList).options]
            await pilot.press("enter")
            await pilot.pause()
            return shown, tags.value

    assert asyncio.run(go()) == (offered, result)


def test_the_tag_list_stays_closed_until_the_tag_line_is_edited(tagged_profile: Profile) -> None:
    async def go():
        app = BookmarkDoctor(tagged_profile, "all")
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            table = app.query_one("#table", DataTable)
            table.move_cursor(row=table.get_row_index(next(r.bookmark.guid for r in app.rows if r.bookmark.title == "A")))
            await pilot.press("e")
            await pilot.pause()
            offers = app.screen.query_one("#tag-list", OptionList)
            return offers.has_class("open"), offers.option_count

    assert asyncio.run(go()) == (False, 0)  # the line ends in "news", a known tag: no list of its own on opening


@pytest.mark.parametrize(("planned", "typed", "left"), [
    ({"title": "X"}, {"title": "C"}, None),  # back to the bookmark's own title: nothing is planned any more
    ({"title": "X", "url": "https://example.com/new"}, {"title": "C"}, {"url": "https://example.com/new"}),
    ({"tags": ("news",)}, {"tags": ""}, None),
    ({"title": "X"}, {}, {"title": "X"}),  # saved untouched: the plan stays
    ({"title": "X"}, {"url": "https://example.com/new"}, {"title": "X", "url": "https://example.com/new"}),
])
def test_the_edit_dialog_can_take_a_planned_field_back(tagged_profile: Profile, planned, typed, left) -> None:
    async def go():
        app = BookmarkDoctor(tagged_profile, "untagged")  # only C
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause()
            guid = app.rows[-1].bookmark.guid
            assert app.by_guid[guid].bookmark.title == "C" and app.store is not None
            app.store.queue(Change(guid, "update", **planned))
            app.rebuild()
            await pilot.press("e")
            await pilot.pause()
            for field, text in typed.items():
                app.screen.query_one(f"#{field}", Input).value = text
            await pilot.press("ctrl+s")
            await pilot.pause()
            return guid, app.store.pending()

    guid, pending = asyncio.run(go())
    assert pending == ({guid: Change(guid, "update", **left)} if left else {})


def test_the_detail_panel_shows_the_title_of_a_page_that_changed_topic(db, places_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(places_path.parent / "data"))
    db.bookmark("https://example.com/", "Widgetpro | Shop", tags=("x",))
    db.conn.close()
    profile = Profile("test", places_path.parent)
    with Store.for_profile(profile) as store:
        store.record([CheckResult("https://example.com/", Status.OK, checked_at=1, page_title="Online casino bonus")])

    async def go():
        app = BookmarkDoctor(profile, "topic")
        async with app.run_test(size=(120, 30)) as pilot:
            await pilot.pause()
            text = app.query_one("#detail-text")
            return [s.text.rstrip() for s in text.render_lines(Region(0, 0, text.size.width, text.size.height))]

    lines = asyncio.run(go())
    assert "Page title: Online casino bonus" in lines, lines
    assert any("≠ topic changed?" in line for line in lines), lines


@pytest.mark.parametrize("language", ["en", "de"])
def test_every_category_name_fits_the_sidebar_uncut(language: str) -> None:
    i18n.set_language(language)
    for c in CATEGORIES:
        assert c.label in _category_prompt(c, 9999, SIDEBAR_TEXT).plain, c.label


def test_a_busy_old_state_file_is_shown_instead_of_a_crash(profile: Profile, monkeypatch) -> None:
    from bookmark_doctor import store

    def busy(profile):
        raise store.OldStateError("busy")

    async def go() -> tuple[list[str], object, str]:
        app = BookmarkDoctor(profile)
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            before = app.session, app.sub_title
            monkeypatch.setattr(store, "ensure_state_folder", busy)
            app.load_profile(Profile("other", profile.path))
            await pilot.pause()
            assert (app.session, app.sub_title) == before  # the profile shown before stays
            return [n.message for n in app._notifications], app.session, app.sub_title

    messages, session, _ = asyncio.run(go())
    assert "busy" in messages and session is not None


@pytest.mark.parametrize("failure", [RuntimeError("no clean copy"), sqlite3.DatabaseError("no such table: moz_bookmarks")])
def test_bookmarks_that_cannot_be_read_are_a_message_not_a_crash(profile: Profile, monkeypatch, failure) -> None:
    from bookmark_doctor import session

    def broken(_profile):
        raise failure

    monkeypatch.setattr(session, "snapshot", broken)

    async def go() -> list[str]:
        app = BookmarkDoctor(profile)
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            return [n.message for n in app._notifications]

    (message,) = asyncio.run(go())
    assert str(failure) in message


def test_a_broken_settings_file_is_shown_as_a_message(profile: Profile) -> None:
    settings.path().parent.mkdir(parents=True, exist_ok=True)
    settings.path().write_text("{not json")

    async def go() -> list[str]:
        problem = settings.problem()
        assert problem is not None
        app = BookmarkDoctor(profile, problems=[problem])
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            return [n.message for n in app._notifications]

    assert any("settings.json" in m for m in asyncio.run(go()))


def test_c_checks_only_the_marked_rows_when_some_are_marked(profile: Profile, monkeypatch) -> None:
    """Mad, 2026-12-11: with marks, c checks those, not the whole list."""
    checked = []

    async def fake_check(store, urls, on_result=None):
        checked.append(list(urls))
        return []

    monkeypatch.setattr("bookmark_doctor.actions.check_and_record", fake_check)
    drive(BookmarkDoctor(profile, "all"), ["space", "c"])
    drive(BookmarkDoctor(profile, "all"), ["c"])
    marked, whole = checked
    assert len(marked) == 1 and sorted(whole) == ["https://example.com/a", "https://example.com/b?utm_source=mail"]


@pytest.mark.parametrize(("answer", "runs"), [("escape", 1), ("y", 2)])
def test_a_new_check_while_one_runs_asks_before_it_stops_that_one(
    profile: Profile, monkeypatch, answer: str, runs: int,
) -> None:
    started, stopped = [], []

    async def never_done(store, urls, on_result=None):
        started.append(urls)
        try:
            await asyncio.Event().wait()
        finally:
            stopped.append(urls)
        return []

    monkeypatch.setattr("bookmark_doctor.actions.check_and_record", never_done)

    async def go() -> str:
        app = BookmarkDoctor(profile, "all")
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            await pilot.press("C")
            await pilot.pause()
            await pilot.press("c")
            await pilot.pause()
            asked = type(app.screen).__name__
            await pilot.press(answer)
            await pilot.pause()
            assert (len(started), len(stopped)) == (runs, runs - 1)
            return asked

    assert asyncio.run(go()) == "ConfirmScreen"


async def press_each(pilot, keys) -> None:
    """One key at a time: a key that opens a dialog must have it open before the next key."""
    for key in keys:
        await pilot.press(key)
        await pilot.pause()


def run_until(app: BookmarkDoctor, keys: list[str], done):
    """Press keys, wait (up to 10 s) until done(app) holds; returns the app."""

    async def go():
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            await press_each(pilot, keys)
            for _ in range(100):
                await pilot.pause(0.1)
                if done(app):
                    break

    asyncio.run(go())
    return app


def test_a_with_yes_writes_the_plans_into_firefox(profile: Profile) -> None:
    def written(app: BookmarkDoctor) -> bool:  # the plans empty before the write ends
        return not app._writing and any("changes written" in n.message for n in app._notifications)

    app = run_until(BookmarkDoctor(profile, "all"), ["d", "y", "a", "y"], written)
    from bookmark_doctor.places import load_bookmarks

    conn = sqlite3.connect(profile.places)
    assert len(load_bookmarks(conn)) == 1
    conn.close()
    assert any("changes written" in n.message for n in app._notifications)


def test_no_plan_changes_while_the_write_runs(profile: Profile, monkeypatch) -> None:
    import threading

    from bookmark_doctor import actions

    release, writing = threading.Event(), threading.Event()
    real = actions.apply_pending

    def slow(profile, store):
        writing.set()
        release.wait(10)
        report = real(profile, store)
        time.sleep(0.5)  # the plans are gone, but the write has not ended yet (as on a slow machine)
        return report

    monkeypatch.setattr(actions, "apply_pending", slow)

    async def go():
        app = BookmarkDoctor(profile, "all")
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            await press_each(pilot, ["d", "y", "a", "y"])
            while not writing.is_set():
                await pilot.pause(0.05)
            await press_each(pilot, ["down", "d", "y", "x", "z"])  # plans, drops and undo all wait
            store = app.store
            assert store is not None
            planned_meanwhile = dict(store.pending())
            release.set()
            for _ in range(100):
                await pilot.pause(0.1)
                if app.check_action("delete", ()):  # the write has ended
                    break
            return planned_meanwhile, app.check_action("delete", ()), store.pending()

    meanwhile, can_delete_after, left = asyncio.run(go())
    assert len(meanwhile) == 1 and can_delete_after and left == {}
