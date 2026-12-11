"""The dialogs of the user interface: help, profile choice, questions and the edit form with its tag line.

Like `tui`, they read their key texts on import.
"""

from collections import Counter
from typing import ClassVar

from rich.text import Text
from textual import events, on, work
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Markdown, OptionList, Static
from textual.widgets.option_list import Option

from bookmark_doctor import browser, i18n
from bookmark_doctor.checker import Checker, CheckResult
from bookmark_doctor.i18n import t
from bookmark_doctor.profiles import Profile
from bookmark_doctor.review import (
    CARE,
    Row,
    edited,
    explained,
    planned_tags,
    same_edit,
    status_label,
)
from bookmark_doctor.store import Change


def split_tags(text: str) -> tuple[str, ...]:
    return tuple(tag.strip() for tag in text.split(",") if tag.strip())


def tag_suggestions(text: str, known: Counter[str], limit: int = 6) -> list[str]:
    """Known tags that contain the word after the last comma: those that start with it first, then the most used."""
    *before, word = text.split(",")
    word = word.strip().lower()
    if not word:
        return []
    taken = {tag.strip().lower() for tag in before}
    hits = [tag for tag in known if word in tag.lower() and tag.lower() not in taken]
    hits.sort(key=lambda tag: (not tag.lower().startswith(word), -known[tag], tag.lower()))
    return hits[:limit]


def remaining_tags(text: str, known: Counter[str]) -> list[str]:
    """Every known tag that is not in the tag line yet, alphabetically: the full list that ↓ offers."""
    taken = {tag.strip().lower() for tag in text.split(",")}
    return sorted((tag for tag in known if tag.lower() not in taken), key=str.lower)



def with_tag(text: str, tag: str) -> str:
    """The tag line with the word being typed replaced by `tag`, ready for the next one."""
    *before, _ = text.split(",")
    return ", ".join([*(b.strip() for b in before if b.strip()), tag]) + ", "


def _help_markdown(keys: list[tuple[str, str]]) -> str:
    lines = [f"# {t('help.title')}", "", f"## {t('help.categories')}"]
    for heading, entries in explained():
        lines += ["", f"### {heading}", ""]
        lines += [f"- `{c.symbol}` **{c.label}** – {text}" for c, text in entries]
    lines += [
        "", f"## {t('help.symbols')}", "",
        f"- `✔` {t('help.symbol_confirmed')}", f"- `3×` {t('help.symbol_streak')}", f"- `●` {t('help.symbol_marked')}",
        f"- `✎` {t('help.symbol_planned')}",
        f"- {t('help.symbol_care', symbols=' '.join(f'`{c.symbol}`' for c in CARE))}",
        "", f"## {t('help.keys')}", "", "| | |", "|---|---|",
        *(f"| `{key}` | {description} |" for key, description in keys),
        "", t("help.close"),
    ]
    return "\n".join(lines)


class HelpScreen(ModalScreen[None]):
    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape,question_mark", "close", t("key.cancel"))]

    def __init__(self, keys: list[tuple[str, str]]) -> None:
        super().__init__()
        self.keys = keys

    def compose(self) -> ComposeResult:
        with VerticalScroll(classes="dialog help"):
            yield Markdown(_help_markdown(self.keys), id="help-text")

    def action_close(self) -> None:
        self.dismiss(None)


class ProfileScreen(ModalScreen[Profile]):
    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "app.quit", t("key.quit"))]

    def __init__(self, profiles: list[Profile]) -> None:
        super().__init__()
        self.profiles = profiles

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label(t("ui.pick_profile"), classes="dialog-title")
            yield OptionList(*(Option(Text(p.label()), id=str(i)) for i, p in enumerate(self.profiles)))

    @on(OptionList.OptionSelected)
    def chosen(self, event: OptionList.OptionSelected) -> None:
        self.dismiss(self.profiles[int(event.option.id or 0)])


class ConfirmScreen(ModalScreen[bool]):
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape", "no", t("key.cancel")),
        Binding("y,j", "yes", t("key.yes"), key_display="y" if i18n.language() == "en" else "j"),
    ]

    def __init__(self, text: str) -> None:
        super().__init__()
        self.text = text

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Static(self.text, markup=False)
            with Horizontal(classes="buttons"):
                yield Button(t("key.yes"), id="yes", variant="primary")
                yield Button(t("ui.no"), id="no")

    def action_yes(self) -> None:
        self.dismiss(True)

    def action_no(self) -> None:
        self.dismiss(False)

    @on(Button.Pressed)
    def pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "yes")


class ChoiceScreen(ModalScreen[str | None]):
    """A title, a hint and one button per choice; answers with the id of the chosen one, the first is the default."""

    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "cancel", t("key.cancel"))]

    def __init__(self, title: str, hint: str, choices: list[tuple[str, str]]) -> None:
        super().__init__()
        self.title_text, self.hint, self.choices = title, hint, choices

    def compose(self) -> ComposeResult:
        with Vertical(classes="dialog"):
            yield Label(self.title_text, classes="dialog-title", markup=False)
            yield Static(self.hint, markup=False)
            with Vertical(classes="choices"):
                for n, (choice, label) in enumerate(self.choices):
                    yield Button(label, id=choice, variant="primary" if n == 0 else "default")
                yield Button(t("key.cancel"), id="cancel")

    def action_cancel(self) -> None:
        self.dismiss(None)

    @on(Button.Pressed)
    def pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None if event.button.id == "cancel" else event.button.id)


class EditScreen(ModalScreen[Change | None]):
    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "cancel", t("key.cancel")), Binding("ctrl+s", "save", t("key.save"))]

    def __init__(self, row: Row, profile: Profile, known_tags: Counter[str] | None = None) -> None:
        super().__init__()
        self.row, self.profile = row, profile
        self.known_tags = known_tags or Counter()
        change = row.change if row.change and row.change.action == "update" else None
        b = row.bookmark
        self.start_title = change.title if change and change.title is not None else b.title
        self.start_url = change.url if change and change.url is not None else b.url
        self.start_tags = planned_tags(row)
        self.full_list = False  # the tag list shows every tag (from ↓), not the matches of the word being typed

    def compose(self) -> ComposeResult:
        result = self.row.verdict.result if self.row.verdict else None
        with VerticalScroll(classes="dialog wide"):  # scrolls on a small terminal, e.g. with the tag list open
            yield Label(t("ui.edit_title", folder=self.row.bookmark.folder), classes="dialog-title", markup=False)
            yield Label(t("ui.title"))
            yield Input(self.start_title, id="title")
            yield Label(t("ui.url"))
            yield Input(self.start_url, id="url")
            yield Label(t("ui.tags_hint"))
            yield Input(", ".join(self.start_tags), id="tags")
            yield OptionList(id="tag-list")  # known tags for the word being typed; ↓ to pick one
            yield Static(self._status_text(result, self.row.suggestion), id="hint", markup=False)
            with Horizontal(classes="buttons"):
                yield Button(t("key.save"), id="save", variant="primary")
                if self.row.suggestion:
                    yield Button(t("ui.use_suggestion"), id="suggest")
                yield Button(t("key.cancel"), id="cancel")
            with Horizontal(classes="buttons"):
                yield Button(t("ui.wayback"), id="wayback")
                yield Button(t("ui.check_url"), id="check")
                yield Button(t("ui.in_browser"), id="open")

    @on(Input.Changed, "#tags")
    def offer_tags(self, event: Input.Changed) -> None:
        # The line also reports its first value when the dialog opens; offer only while the user types in it.
        typing = self.focused is event.input
        self._offer(tag_suggestions(event.value, self.known_tags) if typing else [], full=False)

    def _offer(self, tags: list[str], full: bool) -> None:
        offers = self.query_one("#tag-list", OptionList)
        offers.clear_options()
        offers.add_options([Option(Text(tag), id=tag) for tag in tags])
        offers.set_class(offers.option_count > 0, "open")
        self.full_list = full

    def on_key(self, event: events.Key) -> None:
        tags, offers = self.query_one("#tags", Input), self.query_one("#tag-list", OptionList)
        if event.key == "down" and self.focused is tags and not offers.option_count:
            self._offer(remaining_tags(tags.value, self.known_tags), full=True)
        if event.key == "down" and self.focused is tags and offers.option_count:
            offers.focus()
            offers.highlighted = 0
        elif event.key == "escape" and self.focused is offers:  # leave the list, not the dialog
            tags.focus()
        else:
            return
        event.stop()
        event.prevent_default()

    @on(OptionList.OptionSelected, "#tag-list")
    def take_tag(self, event: OptionList.OptionSelected) -> None:
        tags = self.query_one("#tags", Input)
        line = tags.value + "," if self.full_list else tags.value  # a pick from the full list adds, not replaces
        tags.value = with_tag(line, event.option.id or "")
        tags.cursor_position = len(tags.value)
        tags.focus()

    @staticmethod
    def _status_text(result: CheckResult | None, suggestion: str | None) -> str:
        if result is None:
            text = t("ui.not_checked")
        else:
            text = t("ui.status_line", status=status_label(result.status), detail=result.detail)
        if suggestion:
            text += "\n" + t("ui.suggestion", url=suggestion)
        return text

    def _value(self, widget_id: str) -> str:
        return self.query_one(f"#{widget_id}", Input).value

    @on(Button.Pressed, "#save")
    @on(Input.Submitted)  # Enter in any field saves; in the tag list it picks a tag instead
    def action_save(self) -> None:
        # The dialog started from the plan, so what it shows is the whole plan.
        b = self.row.bookmark
        change = edited(b, self._value("title"), self._value("url"), split_tags(self._value("tags")))
        untouched = same_edit(change, edited(b, self.start_title, self.start_url, self.start_tags))
        self.dismiss(None if untouched else change)

    @on(Button.Pressed, "#cancel")
    def action_cancel(self) -> None:
        self.dismiss(None)

    @on(Button.Pressed, "#suggest")
    def suggest(self) -> None:
        if self.row.suggestion:
            self.query_one("#url", Input).value = self.row.suggestion

    @on(Button.Pressed, "#open")
    def open_url(self) -> None:
        browser.open_urls(self.profile, [self._value("url").strip()])

    @on(Button.Pressed, "#wayback")
    @work(exclusive=True, group="edit")
    async def wayback(self) -> None:
        hint = self.query_one("#hint", Static)
        hint.update(t("ui.wayback_asking"))
        try:
            archived = await browser.wayback_snapshot(self.row.bookmark.url)
        except Exception as exc:  # noqa: BLE001 - network trouble is reported, not fatal
            hint.update(t("ui.wayback_down", error=exc))
            return
        if archived:
            self.query_one("#url", Input).value = archived
            hint.update(t("ui.wayback_used", url=archived))
        else:
            hint.update(t("ui.wayback_none"))

    @on(Button.Pressed, "#check")
    @work(exclusive=True, group="edit")
    async def check(self) -> None:
        hint = self.query_one("#hint", Static)
        hint.update(t("ui.checking"))
        async with Checker() as checker:
            result = await checker.check(self._value("url").strip())
        hint.update(self._status_text(result, result.suggestion))
