"""Join bookmarks, check verdicts and queued changes into rows, and sort them into categories."""

from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from functools import cached_property

from bookmark_doctor import search
from bookmark_doctor.checker import SECOND_OPINION, Status
from bookmark_doctor.i18n import t
from bookmark_doctor.places import Bookmark
from bookmark_doctor.settings import Settings
from bookmark_doctor.store import Change, Store, Verdict
from bookmark_doctor.topic import topic_changed
from bookmark_doctor.tracking import strip_trackers, tracker_params


@dataclass(frozen=True)
class Row:
    bookmark: Bookmark
    verdict: Verdict | None
    ignored: bool
    duplicate: bool
    change: Change | None
    tracked: bool = False  # the URL carries tracking parameters
    suggestion: str | None = None  # better URL: the checker's (cleaned of trackers), else the cleaned own one
    domain_skipped: bool = False  # ignored because the domain is on the whitelist

    @property
    def status(self) -> Status | None:
        return self.verdict.result.status if self.verdict else None

    @property
    def link_problem(self) -> bool:
        return not self.ignored and self.status not in (None, Status.OK, Status.SKIPPED)

    @property
    def tracker(self) -> bool:
        return self.tracked and not self.ignored

    @cached_property  # asked for every row on each redraw, and the word rules take their time
    def topic_changed(self) -> bool:
        """The link works, but the page seems to be about something else now.

        Not for a search bookmark: its page shows the results for the test word.
        """
        if self.ignored or self.verdict is None or self.status is not Status.OK:
            return False
        if search.is_template(self.bookmark.url):
            return False
        page = self.verdict.result
        return topic_changed(self.bookmark.title, page.page_title, page.site_name)

    @property
    def untagged(self) -> bool:
        return not self.bookmark.tags

    @property
    def status_label(self) -> str:
        if self.verdict is None:
            return t("cat.unchecked")
        label = status_label(self.verdict.result.status)
        if self.ignored:
            return t("row.ignored", label=label)
        if self.verdict.confirmed:
            return f"{label} ✔"
        if self.verdict.streak > 1:
            return f"{label} {self.verdict.streak}×"
        return label

    @property
    def change_label(self) -> str:
        if self.change is None:
            return ""
        if self.change.action == "delete":
            return t("row.delete")
        parts = [
            t(key) for key, value in (
                ("ui.title", self.change.title), ("ui.url", self.change.url), ("ui.tags", self.change.tags),
            )
            if value is not None
        ]
        return t("row.change", parts=", ".join(parts))


def status_key(status: Status) -> str:
    """The category key of a link status."""
    return status.name.lower()


def status_label(status: Status) -> str:
    return t(f"cat.{status_key(status)}")


def _status_is(status: Status) -> Callable[[Row], bool]:
    return lambda r: r.status is status and not r.ignored


@dataclass(frozen=True)
class Category:
    key: str
    group: str  # "work", "status" (every bookmark in exactly one) or "care"
    symbol: str  # one terminal cell, shown in the sidebar, the table and the check summary
    pred: Callable[[Row], bool]

    @property
    def label(self) -> str:
        return t(f"cat.{self.key}")


GROUPS = ("work", "status", "care")
STATUS_SYMBOLS = {
    Status.DEAD: "✗", Status.PARKED: "⊘", Status.SOFT404: "?", Status.REDIRECT: "→", Status.HTTP_ONLY: "↓",
    Status.ERROR: "!", Status.TIMEOUT: "◷", Status.BLOCKED: "⊠", Status.LOCAL: "⌂", Status.SKIPPED: "·",
    Status.OK: "✓",
}
CATEGORIES: list[Category] = [
    Category("problems", "work", "◆", lambda r: r.link_problem or any(c.pred(r) for c in CARE)),
    Category("pending", "work", "✎", lambda r: r.change is not None),
    Category("all", "work", "∑", lambda r: True),
    *(Category(status_key(s), "status", sym, _status_is(s)) for s, sym in STATUS_SYMBOLS.items()),
    Category("unchecked", "status", "○", lambda r: r.verdict is None and not r.ignored),
    Category("ignored", "status", "–", lambda r: r.ignored),
    Category("topic", "care", "≠", lambda r: r.topic_changed),
    Category("tracker", "care", "◎", lambda r: r.tracker),
    Category("untagged", "care", "#", lambda r: r.untagged),
    Category("duplicate", "care", "≡", lambda r: r.duplicate),
]


CARE = [c for c in CATEGORIES if c.group == "care"]


def _suggestion(url: str, verdict: Verdict | None, prefs: Settings) -> str | None:
    suggested = verdict.result.suggestion if verdict else None
    # a search bookmark moves only to another search: a plain address would break the keyword search
    moved = suggested and (not search.is_template(url) or search.is_template(suggested))
    target = suggested if moved else url
    clean = strip_trackers(target, prefs.allowed_params_for(url) | prefs.allowed_params_for(target))
    return clean if clean != url else None


def build_rows(
    bookmarks: list[Bookmark], verdicts: dict[str, Verdict], ignored: set[str], pending: dict[str, Change],
    prefs: Settings | None = None,
) -> list[Row]:
    prefs = prefs or Settings()
    per_url = Counter(b.url for b in bookmarks)
    rows = []
    for b in bookmarks:
        verdict = verdicts.get(b.url)
        if verdict and not search.searched_with_a_word(b.url, verdict.result.notes):
            verdict = None
        skipped = prefs.skips(b.url)
        rows.append(Row(
            b, verdict, skipped or b.url in ignored, per_url[b.url] > 1, pending.get(b.guid),
            tracked=bool(tracker_params(b.url, prefs.allowed_params_for(b.url))),
            suggestion=_suggestion(b.url, verdict, prefs),
            domain_skipped=skipped,
        ))
    return rows


def rows_from(bookmarks: list[Bookmark], store: Store, prefs: Settings) -> list[Row]:
    """The rows for the bookmarks, with what the store and the settings say about them now."""
    return build_rows(bookmarks, store.verdicts(), store.ignored(), store.pending(), prefs)


def urls_to_check(rows: Iterable[Row]) -> list[str]:
    """Each address once, without the ignored ones."""
    return list(dict.fromkeys(r.bookmark.url for r in rows if not r.ignored))


def wants_firefox(r: Row) -> bool:
    """A headless Firefox may judge this row again."""
    return not r.ignored and r.status in SECOND_OPINION


def firefox_candidates(rows: Iterable[Row]) -> dict[str, tuple[str, ...]]:
    """The addresses a headless Firefox may judge again, each with the titles of its bookmarks."""
    found: dict[str, list[str]] = {}
    for r in rows:
        if wants_firefox(r):
            found.setdefault(r.bookmark.url, []).append(r.bookmark.title)
    return {url: tuple(titles) for url, titles in found.items()}


def unignores(rows: list[Row]) -> bool:
    """The ignore key takes the ignoring back when every row it acts on is ignored."""
    return bool(rows) and all(r.ignored for r in rows)


def web_page(r: Row) -> bool:
    """A page a browser tab can show, unlike javascript: or file: bookmarks."""
    return r.bookmark.url.startswith(("http://", "https://"))


def _same_tags(a: Iterable[str], b: Iterable[str]) -> bool:
    return sorted(a, key=str.lower) == sorted(b, key=str.lower)


def planned_tags(row: Row) -> tuple[str, ...]:
    """The tags a bookmark will have: a planned change of its tags counts already."""
    change = row.change
    return change.tags if change and change.tags is not None else row.bookmark.tags


def edited(b: Bookmark, title: str, url: str, tags: Iterable[str]) -> Change:
    """The plan an edit leaves: what differs from the bookmark itself; a field set back is planned no longer.

    The URL loses spaces around it, the title keeps them; the order of the tags does not count, their case does.
    """
    url, tags = url.strip(), tuple(tags)
    return Change(
        b.guid, "update",
        title if title != b.title else None,
        url if url != b.url else None,
        tags if not _same_tags(tags, b.tags) else None,
    )


def same_edit(a: Change, b: Change) -> bool:
    """The same plan, whatever the order of its tags."""
    if a.tags is None or b.tags is None:
        return a == b
    return a == replace(b, tags=a.tags) and _same_tags(a.tags, b.tags)


def count(rows: list[Row]) -> dict[str, int]:
    return {c.key: sum(1 for r in rows if c.pred(r)) for c in CATEGORIES}


def category(key: str) -> Category:
    return next(c for c in CATEGORIES if c.key == key)


def explained() -> list[tuple[str, list[tuple[Category, str]]]]:
    """Per group: its heading and each category with its explanation."""
    return [
        (t(f"group.{g}"), [(c, t(f"help.cat.{c.key}")) for c in CATEGORIES if c.group == g])
        for g in GROUPS
    ]


def row_category(r: Row) -> Category:
    """The link-status category a row belongs to (exactly one)."""
    return next(c for c in CATEGORIES if c.group == "status" and c.pred(r))


def summary_lines(rows: list[Row]) -> list[str]:
    """The sidebar as text: group headings, then each category with its count."""
    counts = count(rows)
    width = max(len(c.label) for c in CATEGORIES)
    lines = []
    for group in GROUPS:
        lines += ["", t(f"group.{group}")] if lines else [t(f"group.{group}")]
        lines += [f"  {c.symbol} {c.label:<{width}} {counts[c.key]:>6}" for c in CATEGORIES if c.group == group]
    return lines
