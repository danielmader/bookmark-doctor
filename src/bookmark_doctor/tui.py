"""Textual user interface: pick a profile, check links, review by category, queue and apply fixes.

Texts are read when this module is imported, so the language must be set before (see `cli.main`).
"""

from collections import Counter
from collections.abc import Callable, Sequence
from contextlib import suppress
from datetime import datetime
from typing import ClassVar

from rich.table import Table
from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.markup import escape
from textual.widgets import (
    DataTable,
    Header,
    Input,
    OptionList,
    ProgressBar,
    Static,
)
from textual.widgets.data_table import CellDoesNotExist, RowDoesNotExist
from textual.widgets.option_list import Option

from bookmark_doctor import actions, browser, i18n, system
from bookmark_doctor.checker import Status
from bookmark_doctor.dialogs import (
    ChoiceScreen,
    ConfirmScreen,
    EditScreen,
    HelpScreen,
    ProfileScreen,
)
from bookmark_doctor.i18n import Msg, t
from bookmark_doctor.keybar import KeyBar
from bookmark_doctor.palette import BLUE, COLORS, CYAN, RED, YELLOW
from bookmark_doctor.profiles import Profile, discover_profiles, firefox_running
from bookmark_doctor.review import (
    CARE,
    CATEGORIES,
    GROUPS,
    Category,
    Row,
    category,
    count,
    firefox_candidates,
    planned_tags,
    row_category,
    status_label,
    unignores,
    urls_to_check,
    wants_firefox,
    web_page,
)
from bookmark_doctor.session import Session, SettingsNotSaved
from bookmark_doctor.store import Change, OldStateError, Store
from bookmark_doctor.urls import host_of

BATCH = 10
DETAIL_HEIGHT = 9  # lines of the detail panel, border included, unless long URLs need more
SIDEBAR_TEXT = 22  # text cells inside the sidebar: its width minus border, padding and scrollbar


def _hosts(rows: list[Row]) -> str:
    return ", ".join(sorted({host_of(r.bookmark.url) for r in rows} - {""}))


def _columns(width: int) -> list[tuple[str, str, int]]:
    """Table columns for `width` cells; the title takes what the others leave. URL and info sit below."""
    fixed = [("", "mark", 1), (t("ui.status"), "status", 15), ("", "care", len(CARE))]
    if width >= 70:
        fixed.append(("Host", "host", 18))
    if width >= 110:
        fixed += [(t("ui.folder"), "folder", 18), (t("ui.tags"), "tags", 14)]
    padding = 2 * (len(fixed) + 1) + 2  # one cell left and right of each column, plus the scrollbar
    title = max(10, width - padding - sum(w for *_, w in fixed))
    return [*fixed[:3], (t("ui.title"), "title", title), *fixed[3:]]




def _symbol(c: Category) -> tuple[str, str]:
    return c.symbol, f"bold {COLORS[c.key]}"


def _status_cell(r: Row) -> Text:
    if r.change is not None:
        color = RED if r.change.action == "delete" else YELLOW
        return Text("✎ " + r.change_label, style=f"bold {color}")
    c = row_category(r)
    return Text.assemble(_symbol(c), " ", (r.status_label, COLORS[c.key]))


def _link_table(r: Row) -> Table:
    """The bookmark's URL, where it lands and the suggestion, one below the other for comparing."""
    final = r.verdict.result.final_url if r.verdict else None
    urls = [("ui.address", r.bookmark.url)]
    if final and final not in (r.bookmark.url, r.suggestion):
        urls.append(("ui.lands_on", final))
    if r.suggestion:
        urls.append(("ui.suggestion_label", r.suggestion))
    table = Table.grid(padding=(0, 1))
    table.add_column(no_wrap=True)
    table.add_column(overflow="fold")  # a long URL wraps below itself, not below the label
    for key, url in urls:
        table.add_row(t(key), Text(url, style=f"underline {BLUE}"))
    return table


def _care_cell(r: Row) -> Text:
    """Symbols of the tidy-up categories the row is in, e.g. tracker and untagged."""
    return Text.assemble(*(_symbol(c) for c in CARE if c.pred(r)))


def _category_prompt(c: Category, n: int, width: int) -> Text:
    label = c.label[: width - 8]
    line = Text.assemble(_symbol(c), " ", label, " " * (width - 2 - len(label) - len(str(n))), str(n))
    if n == 0:
        line.stylize("dim")
    return line


def _category_options(counts: dict[str, int], width: int) -> list[Option | None]:
    options: list[Option | None] = []
    for group in GROUPS:
        if options:
            options.append(Option("", disabled=True))
        heading = f" {t(f'group.{group}')} "
        options.append(Option(Text(f"━{heading}".ljust(width, "━"), style="bold #539bf5"), disabled=True))
        options += [Option(_category_prompt(c, counts.get(c.key, 0), width), id=c.key)
                    for c in CATEGORIES if c.group == group]
    return options


# Keys shown only when a row of the list on screen can use them.
CONTEXTUAL: dict[str, Callable[[Row], bool]] = {
    "check_firefox": wants_firefox,
    "accept_suggestion": lambda r: r.suggestion is not None,
    "unqueue": lambda r: r.change is not None,
}


class BookmarkDoctor(App):
    TITLE = "Bookmark Doctor"
    _check_run = 0  # counts check runs, so a cancelled run cannot hide the next one's progress
    ENABLE_COMMAND_PALETTE = False  # unused, and its footer entry takes room
    CSS = """
    #categories { width: 28; border-right: solid $primary; }
    #search { margin: 0 0; }
    #table { height: 1fr; }
    #detail { border-top: solid $primary; padding: 0 1; }
    #detail-info { height: 1fr; min-height: 2; }
    #detail-text { height: auto; }
    #detail-links { height: auto; }
    #progress { display: none; }
    #progress.running { display: block; }
    .dialog { width: 90; max-width: 100%; height: auto; max-height: 90%; padding: 1 2; border: thick $primary;
              background: $surface; }
    .dialog.wide { width: 120; }
    .dialog.help { height: 90%; }
    .dialog-title { text-style: bold; margin-bottom: 1; }
    .buttons { height: auto; margin-top: 1; }
    .buttons Button { margin-right: 1; }
    .choices { height: auto; margin-top: 1; }
    .choices Button { width: 100%; margin-bottom: 1; }
    ModalScreen { align: center middle; }
    #tag-list { display: none; height: auto; max-height: 8; }
    #tag-list.open { display: block; }
    """
    BINDINGS: ClassVar[list[BindingType]] = [
        # The footer shows the everyday keys and those the list on screen can use (CONTEXTUAL);
        # the rare ones only in the help (?).
        Binding("c", "check_visible", t("key.check_visible")),
        Binding("C", "check_all", t("key.check_all"), show=False),
        Binding("r", "check_selected", t("key.check_selected"), show=False),
        Binding("f", "check_firefox", t("key.check_firefox")),
        Binding("o", "open", t("key.open")),
        Binding("b", "open_batch", t("key.open_batch", n=BATCH)),
        Binding("space", "mark", t("key.mark")),
        Binding("m", "mark_all", t("key.mark_all")),
        Binding("e", "edit", t("key.edit")),
        Binding("u", "accept_suggestion", t("key.suggestion")),
        Binding("d", "delete", t("key.delete")),
        Binding("i", "ignore", t("key.ignore")),
        Binding("i", "unignore", t("key.unignore")),  # instead of ignore when every target is ignored
        Binding("z", "undo", t("key.undo")),
        Binding("w", "whitelist", t("key.whitelist"), show=False),
        Binding("x", "unqueue", t("key.unqueue")),
        Binding("a", "apply", t("key.apply")),
        Binding("p", "pick_profile", t("key.profile"), show=False),
        Binding("slash", "search", t("key.search")),
        Binding("L", "toggle_language", t("key.language"), show=False),
        Binding("question_mark", "help", t("key.help")),
        Binding("q", "quit", t("key.quit")),
    ]
    # These keys stay live in the profile picker; all others need a loaded profile.
    WITHOUT_PROFILE = frozenset({"pick_profile", "toggle_language", "help", "quit"})
    # These wait while a write runs: it takes the plans it started with and drops them afterwards.
    CHANGE_PLANS = frozenset({
        "edit", "accept_suggestion", "delete", "ignore", "unignore", "undo", "whitelist", "unqueue", "apply",
        "pick_profile", "toggle_language",
    })
    NEEDS_PROFILE = frozenset(b.action for b in BINDINGS if isinstance(b, Binding)) - WITHOUT_PROFILE

    def __init__(
        self, profile: Profile | None = None, category_key: str = "problems", problems: Sequence[Msg] = ()
    ) -> None:
        super().__init__()
        self._problems = problems  # shown once the screen is up
        self._profile: Profile | None = None
        self.session: Session | None = None  # the review of the loaded profile; it owns rows, plans and undo
        self.category_key = category_key
        self.marked: set[str] = set()
        self._usable: set[str] = set()  # the CONTEXTUAL keys the list on screen can use
        self.batch_offset: dict[str, int] = {}
        self._preselected = profile
        self._table_width = 0
        self._writing = False

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal():
            yield OptionList(*_category_options({}, SIDEBAR_TEXT), id="categories")
            with Vertical():
                yield Input(placeholder=t("ui.search"), id="search")
                yield DataTable(id="table", cursor_type="row", zebra_stripes=True)
                with Vertical(id="detail"):
                    with VerticalScroll(id="detail-info"):  # long titles must not hide the rest
                        yield Static("", id="detail-text")
                    yield Static("", id="detail-links")  # the URLs, always in sight at the bottom
        yield ProgressBar(id="progress", show_eta=True)
        yield KeyBar()

    def on_mount(self) -> None:
        self.fit_columns()
        for problem in self._problems:
            self.notify(problem.render(), severity="warning", timeout=15)
        if self._preselected:
            self.load_profile(self._preselected)
        else:
            self.action_pick_profile()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if self._profile is None:
            return action not in self.NEEDS_PROFILE
        if self._writing and action in self.CHANGE_PLANS:
            return False
        if action in ("ignore", "unignore"):
            return unignores(self.targets()) == (action == "unignore")
        if action == "undo":
            return self.review.can_undo
        return action not in CONTEXTUAL or action in self._usable

    # -- data --

    @property
    def profile(self) -> Profile:
        assert self._profile is not None, "no profile loaded yet"
        return self._profile

    @property
    def review(self) -> Session:
        assert self.session is not None, "no profile loaded yet"
        return self.session

    @property
    def store(self) -> Store | None:
        return self.session.store if self.session else None

    @property
    def rows(self) -> list[Row]:
        return self.session.rows if self.session else []

    @property
    def by_guid(self) -> dict[str, Row]:
        return self.session.by_guid if self.session else {}

    def load_profile(self, profile: Profile | None) -> None:
        if profile is None:
            return
        try:
            session = Session(profile)
        except OldStateError as exc:
            self.notify(str(exc), severity="error", timeout=15)
            return
        self._profile = profile
        # The session before stays open: a check still running for it stores its results there.
        self.session = session
        self.marked.clear()
        self.batch_offset.clear()
        self.sub_title = profile.label()
        self.refresh_bindings()  # the bookmark keys come alive, see check_action
        self.reload()

    def reload(self) -> None:
        """Read the bookmarks again and show them."""
        try:
            self.review.reload()
        except RuntimeError as exc:
            self.notify(str(exc), severity="error", timeout=15)
        self._show_rows()

    def rebuild(self) -> None:
        """Show what the store and the settings say now, e.g. after a check."""
        self.review.refresh()
        self._show_rows()

    def _show_rows(self) -> None:
        self.marked &= {r.bookmark.guid for r in self.visible_rows()}  # a row that left the list loses its mark
        options = self.query_one("#categories", OptionList)
        counts = count(self.rows)
        for c in CATEGORIES:
            options.replace_option_prompt(c.key, _category_prompt(c, counts[c.key], SIDEBAR_TEXT))
        options.highlighted = options.get_option_index(self.category_key)
        self.refresh_table()

    def visible_rows(self) -> list[Row]:
        pred = category(self.category_key).pred
        needle = self.query_one("#search", Input).value.strip().lower()
        rows = [r for r in self.rows if pred(r)]
        if needle:
            rows = [
                r for r in rows
                if needle in " ".join((r.bookmark.title, r.bookmark.url, r.bookmark.folder, *r.bookmark.tags)).lower()
            ]
        return rows

    def refresh_table(self, current: str | None = None) -> None:
        table = self.query_one("#table", DataTable)
        current = current or self.current_guid()
        table.clear()
        keys = [c.key.value or "" for c in table.ordered_columns]
        rows = self.visible_rows()
        self._usable = {action for action, usable in CONTEXTUAL.items() if any(map(usable, rows))}
        self.refresh_bindings()
        for r in rows:
            b = r.bookmark
            cells = {
                "mark": Text("●" if b.guid in self.marked else "", style=f"bold {CYAN}"),
                "status": _status_cell(r), "care": _care_cell(r),
                "title": Text(b.title, style="strike dim" if r.change and r.change.action == "delete" else ""),
                "host": Text(host_of(b.url)), "folder": Text(b.folder),
                "tags": Text(", ".join(b.tags) or "–"),
            }
            table.add_row(*(cells[k] for k in keys), key=b.guid)
        if current and current in self.by_guid:
            with suppress(RowDoesNotExist):  # filtered out of the shown category
                table.move_cursor(row=table.get_row_index(current))
        self.show_detail()

    def notify(self, message: str, *, markup: bool = False, **kwargs) -> None:
        """Messages carry titles, URLs and error text, never intended markup."""
        super().notify(message, markup=markup, **kwargs)

    def on_resize(self) -> None:
        self.call_after_refresh(self.fit_columns)
        self.call_after_refresh(self.show_detail)  # the panel height depends on the screen height

    def _fit_detail(self, links: Table) -> None:
        """Grow the detail panel so long URLs show in full, keeping two lines of the rest, up to half the screen."""
        box = self.query_one("#detail")
        width = box.content_region.width or self.size.width - 30
        lines = len(self.console.render_lines(links, self.console.options.update_width(width), pad=False))
        box.styles.height = max(DETAIL_HEIGHT, min(1 + 2 + lines, self.size.height // 2))  # border, info, URLs

    def fit_columns(self) -> None:
        table = self.query_one("#table", DataTable)
        width = table.size.width or self.size.width - 28
        if width == self._table_width:
            return
        self._table_width = width
        current = self.current_guid()
        table.clear(columns=True)
        for label, key, cells in _columns(width):
            table.add_column(label, key=key, width=cells)
        self.refresh_table(current)

    def current_guid(self) -> str | None:
        table = self.query_one("#table", DataTable)
        if table.row_count == 0:
            return None
        try:
            return table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value
        except CellDoesNotExist:
            return None

    def targets(self) -> list[Row]:
        if self.marked:
            return [r for r in self.visible_rows() if r.bookmark.guid in self.marked]
        guid = self.current_guid()
        return [self.by_guid[guid]] if guid else []

    def show_detail(self) -> None:
        detail, links = self.query_one("#detail-text", Static), self.query_one("#detail-links", Static)
        guid = self.current_guid()
        if not guid or self.store is None:
            detail.update("")
            links.update("")
            self.query_one("#detail").styles.height = DETAIL_HEIGHT
            return
        r = self.by_guid[guid]
        b = r.bookmark
        table = _link_table(r)
        links.update(table)
        self._fit_detail(table)
        lines = [f"[yellow]{escape(t('ui.planned', change=r.change_label))}[/yellow]"] if r.change else []
        lines.append(f"[b]{escape(b.title)}[/b]")
        lines.append(escape(f"{t('ui.folder')}: {b.folder}"))
        c = row_category(r)
        detail_text = r.verdict.result.detail if r.verdict else ""
        lines.append(f"[bold {COLORS[c.key]}]{c.symbol} {escape(r.status_label)}[/]  {escape(detail_text)}".rstrip())
        page_title = r.verdict.result.page_title if r.verdict else ""
        if page_title and page_title not in detail_text:  # a check in Firefox names it already
            lines.append(escape(t("ui.page_title", title=page_title)))
        care = [f"[bold {COLORS[k.key]}]{k.symbol} {escape(k.label)}[/]" for k in CARE if k.pred(r)]
        if care:
            lines.append("   ".join(care))
        if b.tags:
            lines.append(escape(f"{t('ui.tags')}: {', '.join(b.tags)}"))
        if b.keyword:
            lines.append(escape(t("ui.keyword", keyword=b.keyword)))
        if r.domain_skipped:
            lines.append(t("ui.domain_skipped"))
        history = self.store.history(b.url, 5)
        if history:
            lines.append(t("ui.history", entries=" | ".join(
                f"{datetime.fromtimestamp(at).strftime(t('fmt.time'))} {status_label(status)}" for at, status in history
            )))
        detail.update("\n".join(lines))
        self.query_one("#detail-info", VerticalScroll).scroll_home(animate=False)  # each row starts at its top

    # -- events --

    @on(OptionList.OptionHighlighted, "#categories")
    def category_changed(self, event: OptionList.OptionHighlighted) -> None:
        key = event.option.id or "problems"
        if self.store is not None and key != self.category_key:  # before a profile, keep the one asked for
            self.category_key = key
            self.marked.clear()  # marks are for the list on screen; hidden ones must not be deleted unseen
            self.refresh_table()

    @on(Input.Changed, "#search")
    def search_changed(self) -> None:
        self.marked.clear()
        self.refresh_table()

    @on(Input.Submitted, "#search")
    def search_done(self) -> None:
        self.query_one("#table", DataTable).focus()

    @on(DataTable.RowHighlighted)
    def row_changed(self) -> None:
        self.show_detail()
        self.refresh_bindings()  # i reads "ignore" or "unignore", depending on the row

    # -- actions --

    def action_pick_profile(self) -> None:
        profiles = discover_profiles()
        if not profiles:
            self.notify(t("ui.no_profile"), severity="error")
            return
        if len(profiles) == 1:
            self.load_profile(profiles[0])
        else:
            self.push_screen(ProfileScreen(profiles), self.load_profile)

    def action_toggle_language(self) -> None:
        """Restart in the other language; the restart remembers it, or says why it cannot."""
        other = "de" if i18n.language() == "en" else "en"
        chosen = ["-p", str(self.profile.path)] if self.store is not None else []
        self.exit(["--lang", other, *chosen, "tui", "--category", self.category_key])

    def action_help(self) -> None:
        keys = [(self.get_key_display(b), b.description) for b in self.BINDINGS if isinstance(b, Binding)]
        self.push_screen(HelpScreen(keys))

    def action_search(self) -> None:
        self.query_one("#search", Input).focus()

    def action_mark(self) -> None:
        guid = self.current_guid()
        if guid:
            self.marked ^= {guid}
            table = self.query_one("#table", DataTable)
            table.update_cell(guid, "mark", Text("●" if guid in self.marked else "", style=f"bold {CYAN}"))
            table.action_cursor_down()
            self.refresh_bindings()

    def action_mark_all(self) -> None:
        visible = {r.bookmark.guid for r in self.visible_rows()}
        self.marked = set() if visible <= self.marked else self.marked | visible
        self.refresh_table()

    def action_open(self) -> None:
        urls = [r.bookmark.url for r in self.targets()]
        browser.open_urls(self.profile, urls)
        self.notify(t("ui.opened", n=len(urls)))

    def action_open_batch(self) -> None:
        rows = [r for r in self.visible_rows() if web_page(r)]
        start = self.batch_offset.get(self.category_key, 0)
        if start >= len(rows):
            start = 0
        batch = rows[start : start + BATCH]
        browser.open_urls(self.profile, [r.bookmark.url for r in batch])
        self.batch_offset[self.category_key] = start + len(batch)
        if batch:
            table = self.query_one("#table", DataTable)
            table.move_cursor(row=table.get_row_index(batch[0].bookmark.guid))
        self.notify(
            t("ui.batch_opened", first=start + 1, last=start + len(batch), total=len(rows))
            + t("ui.batch_more" if start + len(batch) < len(rows) else "ui.batch_done")
        )

    def action_check_all(self) -> None:
        self._start_check(urls_to_check(self.rows))

    def action_check_visible(self) -> None:
        """The list on screen; only its marked rows when some are marked (Mad, 2026-12-11)."""
        self._start_check(urls_to_check(self.targets() if self.marked else self.visible_rows()))

    def action_check_selected(self) -> None:
        self._start_check(urls_to_check(self.targets()))

    def action_check_firefox(self) -> None:
        """Let a headless Firefox look at the visible links that turn programs away or fail."""
        links = firefox_candidates(self.visible_rows())
        if not links:
            self.notify(t("ui.firefox_none"))
            return
        self._start_check(list(links), firefox_titles=links)

    def _start_check(self, urls: list[str], firefox_titles: dict[str, tuple[str, ...]] | None = None) -> None:
        """Start a check; one that still runs stops only when the user says so (a plain one loses its results)."""
        if not urls:
            return
        if not any(w.group == "check" and w.is_running for w in self.workers):
            self._check(urls, firefox_titles)
            return

        def done(stop: bool | None) -> None:
            if stop:
                self._check(urls, firefox_titles)

        self.push_screen(ConfirmScreen(t("ui.confirm_new_check")), done)

    @work(exclusive=True, group="check")
    async def _check(self, urls: list[str], firefox_titles: dict[str, tuple[str, ...]] | None = None) -> None:
        """A plain check, or with `firefox_titles` (the bookmark titles of each link) one in Firefox."""
        assert self.store is not None
        if not urls:
            return
        self._check_run += 1
        run_id = self._check_run  # a cancelled run that ends later must not hide this run's bar
        progress = self.query_one("#progress", ProgressBar)
        progress.update(total=len(urls), progress=0)
        progress.add_class("running")
        self.notify(t("ui.check_start" if firefox_titles is None else "ui.firefox_start", n=len(urls)))
        try:
            if firefox_titles is not None:
                results = await actions.verify_in_firefox(
                    self.store, urls, lambda _: progress.advance(1), titles=firefox_titles,
                )
            else:
                results = await actions.check_and_record(self.store, urls, lambda _: progress.advance(1))
        except RuntimeError as exc:
            self.rebuild()  # Firefox stores each verdict at once; show those found before the error
            self.notify(str(exc), severity="error", timeout=10)
            return
        finally:
            if run_id == self._check_run:
                progress.remove_class("running")
        self.rebuild()
        problems = sum(1 for r in results if r.status not in (Status.OK, Status.SKIPPED))
        self.notify(t("ui.check_done", n=len(results), problems=problems))

    def _saved(self, step: Callable[[], object]) -> bool:
        """Run a step that saves the settings; one that cannot be saved is a message, and changed nothing."""
        try:
            step()
        except SettingsNotSaved as exc:
            self.notify(str(exc), severity="error", timeout=15)
            return False
        return True

    def action_undo(self) -> None:
        try:
            step = self.review.undo()
        except SettingsNotSaved as exc:
            self.notify(str(exc), severity="error", timeout=15)
            return
        if step is None:
            return
        self.notify(t("ui.undone", step=step))
        self._show_rows()

    def action_edit(self) -> None:
        guid = self.current_guid()
        if not guid:
            return

        def done(change: Change | None) -> None:
            if change is None:
                return
            self.review.replace_plan(change, "key.edit")  # the dialog started from the plan and shows all of it
            if self.by_guid[guid].change:
                self.notify(t("ui.queued"))
            self._show_rows()

        known = Counter(tag for r in self.rows for tag in planned_tags(r))
        self.push_screen(EditScreen(self.by_guid[guid], self.profile, known), done)

    def action_accept_suggestion(self) -> None:
        changes = [
            Change(r.bookmark.guid, "update", url=r.suggestion) for r in self.targets() if r.suggestion
        ]
        if not changes:
            self.notify(t("ui.no_suggestion"), severity="warning")
            return
        self.review.plan(changes, "key.suggestion")
        self._show_rows()
        self.notify(t("ui.urls_queued", n=len(changes)))

    def action_delete(self) -> None:
        rows = self.targets()
        if not rows:
            return

        def done(yes: bool | None) -> None:
            if yes:
                self.review.plan([Change(r.bookmark.guid, "delete") for r in rows], "key.delete")
                self.marked.clear()
                self._show_rows()

        names = "\n".join(f"• {r.bookmark.title or r.bookmark.url}" for r in rows[:8])
        more = "\n" + t("ui.and_more", n=len(rows) - 8) if len(rows) > 8 else ""
        self.push_screen(ConfirmScreen(f"{t('ui.confirm_delete', n=len(rows))}\n\n{names}{more}"), done)

    def action_ignore(self) -> None:
        rows = self.targets()
        if not rows:
            return
        hosts = _hosts(rows)
        choices = [("address", t("ui.ignore_address", n=len(rows)))]
        if hosts:
            choices.append(("domain", t("ui.ignore_domain", hosts=hosts)))

        def done(choice: str | None) -> None:
            if not choice:
                return
            if choice == "address":
                self.review.ignore(rows)
                self.notify(t("ui.ignored", n=len(rows)))
            elif self._saved(lambda: self.review.whitelist(rows, "skip", "key.ignore")):
                self.notify(t("ui.whitelist_skip", hosts=hosts))
            self._show_rows()

        self.push_screen(ChoiceScreen(t("ui.ignore_title", n=len(rows)), t("ui.ignore_hint"), choices), done)

    def action_unignore(self) -> None:
        rows = self.targets()
        if not rows:
            return
        skipped = [r for r in rows if r.domain_skipped]
        if not self._saved(lambda: self.review.unignore(rows)):
            return
        message = t("ui.unignored", n=len(rows))
        if skipped:
            message += "\n" + t("ui.whitelist_unskip", hosts=_hosts(skipped))
        self.notify(message)
        self._show_rows()

    def action_whitelist(self) -> None:
        rows = self.targets()
        if not rows:
            return
        hosts = _hosts(rows)

        def done(choice: str | None) -> None:
            if not choice:
                return
            if self._saved(lambda: self.review.whitelist(rows, choice, "key.whitelist")):
                self.notify(t(f"ui.whitelist_{choice}", hosts=hosts))
                self._show_rows()

        choices = [("allow_params", t("ui.whitelist_allow"))] if any(r.tracked for r in rows) else []
        if all(r.domain_skipped for r in rows):
            choices.append(("unskip", t("ui.whitelist_unskip_button")))
        else:
            choices.append(("skip", t("ui.whitelist_skip_button")))
        self.push_screen(ChoiceScreen(t("ui.whitelist_title", hosts=hosts), t("ui.whitelist_hint"), choices), done)

    def action_unqueue(self) -> None:
        queued = [r.bookmark.guid for r in self.targets() if r.change is not None]
        if not queued:
            self.notify(t("ui.nothing_to_drop"), severity="warning")
            return
        self.review.drop_plans(queued, "key.unqueue")
        self._show_rows()

    def action_apply(self) -> None:
        assert self.store is not None
        pending = self.store.pending()
        if not pending:
            self.notify(t("ui.nothing_queued"))
            return
        if firefox_running(self.profile):
            self.notify(t("ui.close_firefox"), severity="warning", timeout=10)
            return
        deletes = sum(1 for c in pending.values() if c.action == "delete")

        def done(yes: bool | None) -> None:
            if yes:
                self._writing = True
                self.refresh_bindings()
                self._apply()

        self.push_screen(ConfirmScreen(
            t("ui.confirm_apply", n=len(pending), deletes=deletes, updates=len(pending) - deletes)
        ), done)

    @work(exclusive=True, group="apply", thread=True)
    def _apply(self) -> None:
        try:
            self._write()
        finally:
            self.call_from_thread(self._written)

    def _written(self) -> None:
        self._writing = False
        self.refresh_bindings()

    def _write(self) -> None:
        try:
            with Store.for_profile(self.profile) as store:  # sqlite objects stay in their thread
                report = actions.apply_pending(self.profile, store)
        except Exception as exc:  # noqa: BLE001 - whatever stopped the write, the user must read why
            self.call_from_thread(self.notify, t("ui.nothing_written", error=exc), severity="error", timeout=15)
            return
        msg = t("ui.written", n=len(report.applied), backup=report.backup_dir)
        if report.gone:
            msg += "\n" + t("ui.gone", n=len(report.gone))
        if report.invalid:
            msg += "\n" + t("ui.invalid", items="; ".join(report.invalid))
        self.call_from_thread(self.notify, msg, timeout=15)
        self.call_from_thread(lambda: self.review.forget_undo())  # the session of the moment, on the UI thread
        self.call_from_thread(self.reload)


def run(profile: Profile | None = None, category_key: str = "problems", problems: Sequence[Msg] = ()) -> None:
    app = BookmarkDoctor(profile, category_key, problems)
    restart = app.run()
    if restart:
        # Key texts are fixed when this module is imported; a fresh process picks up the new language.
        system.restart(["-m", "bookmark_doctor.cli", *restart])
