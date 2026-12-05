"""Textual user interface: pick a profile, check links, review by category, queue and apply fixes."""

from datetime import datetime

from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import (
    Button, DataTable, Footer, Header, Input, Label, OptionList, ProgressBar, Static,
)
from textual.widgets.option_list import Option

from bookmark_doctor import actions, browser
from bookmark_doctor.checker import Checker
from bookmark_doctor.places import load_bookmarks, snapshot
from bookmark_doctor.profiles import Profile, discover_profiles, firefox_running
from bookmark_doctor.review import CATEGORIES, Row, build_rows, category, count
from bookmark_doctor.store import Change, Store

BATCH = 10


def _merge(old: Change | None, new: Change) -> Change:
    if old is None or new.action == "delete" or old.action == "delete":
        return new
    return Change(
        new.guid, "update",
        new.title if new.title is not None else old.title,
        new.url if new.url is not None else old.url,
        new.tags if new.tags is not None else old.tags,
    )


def _tags(text: str) -> tuple[str, ...]:
    return tuple(t.strip() for t in text.split(",") if t.strip())


class ProfileScreen(ModalScreen[Profile]):
    BINDINGS = [Binding("escape", "app.quit", "Beenden")]

    def __init__(self, profiles: list[Profile]) -> None:
        super().__init__()
        self.profiles = profiles

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label("Welches Firefox-Profil soll geprüft werden?", classes="dialog-title")
            yield OptionList(*(Option(p.label(), id=str(i)) for i, p in enumerate(self.profiles)))

    @on(OptionList.OptionSelected)
    def chosen(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(self.profiles[int(event.option.id or 0)])


class ConfirmScreen(ModalScreen[bool]):
    BINDINGS = [Binding("escape", "no", "Abbrechen"), Binding("j", "yes", "Ja")]

    def __init__(self, text: str) -> None:
        super().__init__()
        self.text = text

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static(self.text)
            with Horizontal(classes="buttons"):
                yield Button("Ja", id="yes", variant="primary")
                yield Button("Nein", id="no")

    def action_yes(self) -> None:
        self.dismiss(True)

    def action_no(self) -> None:
        self.dismiss(False)

    @on(Button.Pressed)
    def pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "yes")


class EditScreen(ModalScreen[Change | None]):
    BINDINGS = [Binding("escape", "cancel", "Abbrechen"), Binding("ctrl+s", "save", "Speichern")]

    def __init__(self, row: Row) -> None:
        super().__init__()
        self.row = row
        change = row.change if row.change and row.change.action == "update" else None
        b = row.bookmark
        self.start_title = change.title if change and change.title is not None else b.title
        self.start_url = change.url if change and change.url is not None else b.url
        self.start_tags = change.tags if change and change.tags is not None else b.tags

    def compose(self) -> ComposeResult:
        result = self.row.verdict.result if self.row.verdict else None
        with Vertical(classes="dialog wide"):
            yield Label(f"Lesezeichen bearbeiten – {self.row.bookmark.folder}", classes="dialog-title")
            yield Label("Titel")
            yield Input(self.start_title, id="title")
            yield Label("URL")
            yield Input(self.start_url, id="url")
            yield Label("Tags (mit Komma getrennt)")
            yield Input(", ".join(self.start_tags), id="tags")
            yield Static(self._status_text(result), id="hint")
            with Horizontal(classes="buttons"):
                yield Button("Speichern", id="save", variant="primary")
                if result and result.suggestion:
                    yield Button("Vorschlag übernehmen", id="suggest")
                yield Button("Wayback-Archiv", id="wayback")
                yield Button("URL prüfen", id="check")
                yield Button("Im Browser", id="open")
                yield Button("Abbrechen", id="cancel")

    @staticmethod
    def _status_text(result) -> str:
        if result is None:
            return "Noch nicht geprüft."
        text = f"Status: {result.status.value}  {result.detail}"
        if result.suggestion:
            text += f"\nVorschlag: {result.suggestion}"
        return text

    def _value(self, widget_id: str) -> str:
        return self.query_one(f"#{widget_id}", Input).value

    @on(Button.Pressed, "#save")
    def action_save(self) -> None:
        title, url, tags = self._value("title"), self._value("url").strip(), _tags(self._value("tags"))
        b = self.row.bookmark
        change = Change(
            b.guid, "update",
            title if title != b.title else None,
            url if url != b.url else None,
            tags if sorted(tags, key=str.lower) != sorted(b.tags, key=str.lower) else None,
        )
        unchanged = change.title is None and change.url is None and change.tags is None
        self.dismiss(None if unchanged else change)

    @on(Button.Pressed, "#cancel")
    def action_cancel(self) -> None:
        self.dismiss(None)

    @on(Button.Pressed, "#suggest")
    def suggest(self) -> None:
        if self.row.verdict and self.row.verdict.result.suggestion:
            self.query_one("#url", Input).value = self.row.verdict.result.suggestion

    @on(Button.Pressed, "#open")
    def open_url(self) -> None:
        app = self.app
        assert isinstance(app, BookmarkDoctor)
        browser.open_urls(app.profile, [self._value("url").strip()])

    @on(Button.Pressed, "#wayback")
    @work(exclusive=True, group="edit")
    async def wayback(self) -> None:
        hint = self.query_one("#hint", Static)
        hint.update("Frage das Wayback-Archiv …")
        try:
            archived = await browser.wayback_snapshot(self.row.bookmark.url)
        except Exception as exc:  # network trouble is reported, not fatal
            hint.update(f"Wayback-Archiv nicht erreichbar: {exc}")
            return
        if archived:
            self.query_one("#url", Input).value = archived
            hint.update(f"Archivkopie eingesetzt: {archived}")
        else:
            hint.update("Keine Archivkopie gefunden.")

    @on(Button.Pressed, "#check")
    @work(exclusive=True, group="edit")
    async def check(self) -> None:
        hint = self.query_one("#hint", Static)
        hint.update("Prüfe …")
        async with Checker() as checker:
            result = await checker.check(self._value("url").strip())
        hint.update(self._status_text(result))


class BookmarkDoctor(App):
    TITLE = "Bookmark Doctor"
    CSS = """
    #categories { width: 30; border-right: solid $primary; }
    #search { margin: 0 0; }
    #detail { height: 9; border-top: solid $primary; padding: 0 1; }
    #progress { display: none; }
    #progress.running { display: block; }
    .dialog { width: 90; height: auto; max-height: 90%; padding: 1 2; border: thick $primary; background: $surface; }
    .dialog.wide { width: 120; }
    .dialog-title { text-style: bold; margin-bottom: 1; }
    .buttons { height: auto; margin-top: 1; }
    .buttons Button { margin-right: 1; }
    ModalScreen { align: center middle; }
    """
    BINDINGS = [
        Binding("c", "check_visible", "Liste prüfen"),
        Binding("C", "check_all", "Alle prüfen"),
        Binding("r", "check_selected", "Neu prüfen"),
        Binding("o", "open", "Öffnen"),
        Binding("b", "open_batch", f"Nächste {BATCH} öffnen"),
        Binding("space", "mark", "Markieren"),
        Binding("m", "mark_all", "Alle markieren"),
        Binding("e", "edit", "Bearbeiten"),
        Binding("u", "accept_suggestion", "Vorschlag"),
        Binding("d", "delete", "Löschen"),
        Binding("i", "ignore", "Ignorieren"),
        Binding("x", "unqueue", "Änderung verwerfen"),
        Binding("a", "apply", "Anwenden"),
        Binding("p", "pick_profile", "Profil"),
        Binding("slash", "search", "Suchen"),
        Binding("q", "quit", "Beenden"),
    ]

    def __init__(self, profile: Profile | None = None) -> None:
        super().__init__()
        self.profile: Profile = profile  # type: ignore[assignment]  # set before use in on_mount
        self.store: Store | None = None
        self.rows: list[Row] = []
        self.by_guid: dict[str, Row] = {}
        self.category_key = "probleme"
        self.marked: set[str] = set()
        self.batch_offset: dict[str, int] = {}
        self._preselected = profile

    def compose(self) -> ComposeResult:
        yield Header()
        with Horizontal():
            yield OptionList(*(Option(label, id=key) for key, label, _ in CATEGORIES), id="categories")
            with Vertical():
                yield Input(placeholder="Suchen in Titel, URL, Ordner, Tags … (/)", id="search")
                yield DataTable(id="table", cursor_type="row", zebra_stripes=True)
                yield Static("", id="detail")
        yield ProgressBar(id="progress", show_eta=True)
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#table", DataTable)
        for label, key, width in (
            ("", "mark", 1), ("Status", "status", 14), ("Titel", "title", 40), ("Ordner", "folder", 22),
            ("Tags", "tags", 18), ("URL", "url", 50), ("Info", "info", 50),
        ):
            table.add_column(label, key=key, width=width)
        if self._preselected:
            self.load_profile(self._preselected)
        else:
            self.action_pick_profile()

    # -- data --

    def load_profile(self, profile: Profile | None) -> None:
        if profile is None:
            return
        self.profile = profile
        self.store = Store.for_profile(profile)
        self.marked.clear()
        self.batch_offset.clear()
        self.sub_title = profile.label()
        self.reload()

    def reload(self) -> None:
        assert self.store is not None
        with snapshot(self.profile) as conn:
            bookmarks = load_bookmarks(conn)
        self.rebuild(bookmarks)

    def rebuild(self, bookmarks=None) -> None:
        assert self.store is not None
        bookmarks = bookmarks if bookmarks is not None else [r.bookmark for r in self.rows]
        self.rows = build_rows(bookmarks, self.store.verdicts(), self.store.ignored(), self.store.pending())
        self.by_guid = {r.bookmark.guid: r for r in self.rows}
        self.marked &= set(self.by_guid)
        counts = count(self.rows)
        options = self.query_one("#categories", OptionList)
        for key, label, _ in CATEGORIES:
            options.replace_option_prompt(key, f"{label} ({counts[key]})")
        options.highlighted = options.get_option_index(self.category_key)
        self.refresh_table()

    def visible_rows(self) -> list[Row]:
        _, _, pred = category(self.category_key)
        needle = self.query_one("#search", Input).value.strip().lower()
        rows = [r for r in self.rows if pred(r)]
        if needle:
            rows = [
                r for r in rows
                if needle in " ".join((r.bookmark.title, r.bookmark.url, r.bookmark.folder, *r.bookmark.tags)).lower()
            ]
        return rows

    def refresh_table(self) -> None:
        table = self.query_one("#table", DataTable)
        current = self.current_guid()
        table.clear()
        for r in self.visible_rows():
            b = r.bookmark
            info = r.change_label or (r.verdict.result.detail if r.verdict else "")
            table.add_row(
                "●" if b.guid in self.marked else "", r.status_label, b.title, b.folder,
                ", ".join(b.tags) or "–", b.url, info, key=b.guid,
            )
        if current and current in self.by_guid:
            try:
                table.move_cursor(row=table.get_row_index(current))
            except Exception:
                pass
        self.show_detail()

    def current_guid(self) -> str | None:
        table = self.query_one("#table", DataTable)
        if table.row_count == 0:
            return None
        try:
            return table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value
        except Exception:
            return None

    def targets(self) -> list[Row]:
        if self.marked:
            return [self.by_guid[g] for g in self.marked if g in self.by_guid]
        guid = self.current_guid()
        return [self.by_guid[guid]] if guid else []

    def show_detail(self) -> None:
        detail = self.query_one("#detail", Static)
        guid = self.current_guid()
        if not guid or self.store is None:
            detail.update("")
            return
        r = self.by_guid[guid]
        b = r.bookmark
        lines = [f"[b]{b.title}[/b]  –  {b.folder}", b.url]
        if b.keyword:
            lines.append(f"Schlüsselwort: {b.keyword}")
        if r.verdict:
            res = r.verdict.result
            if res.final_url and res.final_url != b.url:
                lines.append(f"Landet auf: {res.final_url}")
            if res.suggestion:
                lines.append(f"Vorschlag: {res.suggestion}  (u übernimmt)")
        history = self.store.history(b.url, 5)
        if history:
            lines.append("Verlauf: " + " | ".join(
                f"{datetime.fromtimestamp(at):%d.%m. %H:%M} {status}" for at, status, _ in history
            ))
        if r.change:
            lines.append(f"[yellow]Geplant: {r.change_label}[/yellow]")
        detail.update("\n".join(lines))

    # -- events --

    @on(OptionList.OptionHighlighted, "#categories")
    def category_changed(self, event: OptionList.OptionHighlighted) -> None:
        key = event.option.id or "probleme"
        if key != self.category_key:
            self.category_key = key
            self.refresh_table()

    @on(Input.Changed, "#search")
    def search_changed(self) -> None:
        self.refresh_table()

    @on(Input.Submitted, "#search")
    def search_done(self) -> None:
        self.query_one("#table", DataTable).focus()

    @on(DataTable.RowHighlighted)
    def row_changed(self) -> None:
        self.show_detail()

    # -- actions --

    def action_pick_profile(self) -> None:
        profiles = discover_profiles()
        if not profiles:
            self.notify("Kein Firefox-Profil gefunden.", severity="error")
            return
        if len(profiles) == 1:
            self.load_profile(profiles[0])
        else:
            self.push_screen(ProfileScreen(profiles), self.load_profile)

    def action_search(self) -> None:
        self.query_one("#search", Input).focus()

    def action_mark(self) -> None:
        guid = self.current_guid()
        if guid:
            self.marked ^= {guid}
            table = self.query_one("#table", DataTable)
            table.update_cell(guid, "mark", "●" if guid in self.marked else "")
            table.action_cursor_down()

    def action_mark_all(self) -> None:
        visible = {r.bookmark.guid for r in self.visible_rows()}
        self.marked = set() if visible <= self.marked else self.marked | visible
        self.refresh_table()

    def action_open(self) -> None:
        urls = [r.bookmark.url for r in self.targets()]
        browser.open_urls(self.profile, urls)
        self.notify(f"{len(urls)} Link(s) im Browser geöffnet.")

    def action_open_batch(self) -> None:
        rows = [r for r in self.visible_rows() if r.bookmark.url.startswith(("http://", "https://"))]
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
            f"Tabs {start + 1}–{start + len(batch)} von {len(rows)} geöffnet. "
            + ("Nochmal b für die nächsten." if start + len(batch) < len(rows) else "Das waren alle.")
        )

    def action_check_all(self) -> None:
        self._check([r.bookmark.url for r in self.rows if not r.ignored])

    def action_check_visible(self) -> None:
        self._check([r.bookmark.url for r in self.visible_rows()])

    def action_check_selected(self) -> None:
        self._check([r.bookmark.url for r in self.targets()])

    @work(exclusive=True, group="check")
    async def _check(self, urls: list[str]) -> None:
        assert self.store is not None
        urls = list(dict.fromkeys(urls))
        if not urls:
            return
        progress = self.query_one("#progress", ProgressBar)
        progress.update(total=len(urls), progress=0)
        progress.add_class("running")
        self.notify(f"Prüfe {len(urls)} Links …")
        try:
            results = await actions.check_and_record(self.store, urls, lambda _: progress.advance(1))
        except RuntimeError as exc:
            self.notify(str(exc), severity="error", timeout=10)
            return
        finally:
            progress.remove_class("running")
        self.rebuild()
        problems = sum(1 for r in results if r.status.value not in ("ok", "übersprungen"))
        self.notify(f"Fertig: {len(results)} geprüft, {problems} auffällig.")

    def _queue(self, changes: list[Change]) -> None:
        assert self.store is not None
        for change in changes:
            old = self.by_guid[change.guid].change if change.guid in self.by_guid else None
            self.store.queue(_merge(old, change))
        self.rebuild()

    def action_edit(self) -> None:
        guid = self.current_guid()
        if not guid:
            return

        def done(change: Change | None) -> None:
            if change:
                self._queue([change])
                self.notify("Änderung vorgemerkt. Mit a anwenden (Firefox muss dafür zu sein).")

        self.push_screen(EditScreen(self.by_guid[guid]), done)

    def action_accept_suggestion(self) -> None:
        changes = [
            Change(r.bookmark.guid, "update", url=r.verdict.result.suggestion)
            for r in self.targets() if r.verdict and r.verdict.result.suggestion
        ]
        if not changes:
            self.notify("Kein Vorschlag für die Auswahl.", severity="warning")
            return
        self._queue(changes)
        self.notify(f"{len(changes)} neue URL(s) vorgemerkt.")

    def action_delete(self) -> None:
        rows = self.targets()
        if not rows:
            return

        def done(yes: bool | None) -> None:
            if yes:
                self._queue([Change(r.bookmark.guid, "delete") for r in rows])
                self.marked.clear()
                self.refresh_table()

        names = "\n".join(f"• {r.bookmark.title or r.bookmark.url}" for r in rows[:8])
        more = f"\n… und {len(rows) - 8} weitere" if len(rows) > 8 else ""
        self.push_screen(ConfirmScreen(f"{len(rows)} Lesezeichen zum Löschen vormerken?\n\n{names}{more}"), done)

    def action_ignore(self) -> None:
        assert self.store is not None
        rows = self.targets()
        ignore = not all(r.ignored for r in rows)
        self.store.set_ignored({r.bookmark.url for r in rows}, ignore)
        self.notify(f"{len(rows)} Link(s) {'ignoriert' if ignore else 'nicht mehr ignoriert'}.")
        self.rebuild()

    def action_unqueue(self) -> None:
        assert self.store is not None
        self.store.unqueue(r.bookmark.guid for r in self.targets())
        self.rebuild()

    def action_apply(self) -> None:
        assert self.store is not None
        pending = self.store.pending()
        if not pending:
            self.notify("Keine Änderungen vorgemerkt.")
            return
        if firefox_running(self.profile):
            self.notify(
                "Firefox läuft noch mit diesem Profil. Bitte Firefox schließen und dann a drücken.",
                severity="warning", timeout=10,
            )
            return
        deletes = sum(1 for c in pending.values() if c.action == "delete")

        def done(yes: bool | None) -> None:
            if yes:
                self._apply()

        self.push_screen(ConfirmScreen(
            f"{len(pending)} Änderungen in Firefox schreiben?\n"
            f"({deletes} löschen, {len(pending) - deletes} ändern)\n\n"
            "Vorher wird places.sqlite gesichert. Firefox Sync übernimmt die Änderungen beim nächsten Start."
        ), done)

    @work(exclusive=True, group="apply", thread=True)
    def _apply(self) -> None:
        assert self.store is not None
        store = Store.for_profile(self.profile)  # sqlite objects stay in their thread
        try:
            report = actions.apply_pending(self.profile, store)
        except Exception as exc:
            self.call_from_thread(self.notify, f"Nichts geschrieben: {exc}", severity="error", timeout=15)
            return
        msg = f"{len(report.applied)} Änderungen geschrieben. Backup in {report.backup_dir}"
        if report.gone:
            msg += f"\n{len(report.gone)} Lesezeichen gab es nicht mehr."
        if report.invalid:
            msg += "\nUngültig (bleibt vorgemerkt): " + "; ".join(report.invalid)
        self.call_from_thread(self.notify, msg, timeout=15)
        self.call_from_thread(self.reload)


def run(profile: Profile | None = None) -> None:
    BookmarkDoctor(profile).run()
