"""Join bookmarks, check verdicts and queued changes into rows, and sort them into categories."""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

from bookmark_doctor.checker import Status
from bookmark_doctor.i18n import t
from bookmark_doctor.places import Bookmark
from bookmark_doctor.store import Change, Verdict


@dataclass(frozen=True)
class Row:
    bookmark: Bookmark
    verdict: Verdict | None
    ignored: bool
    duplicate: bool
    change: Change | None

    @property
    def status(self) -> Status | None:
        return self.verdict.result.status if self.verdict else None

    @property
    def link_problem(self) -> bool:
        return not self.ignored and self.status not in (None, Status.OK, Status.SKIPPED)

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
    pred: Callable[[Row], bool]

    @property
    def label(self) -> str:
        return t(f"cat.{self.key}")


CATEGORIES: list[Category] = [
    Category("problems", lambda r: r.link_problem or r.untagged or r.duplicate),
    *(
        Category(status_key(s), _status_is(s))
        for s in (
            Status.DEAD, Status.PARKED, Status.SOFT404, Status.REDIRECT, Status.HTTP_ONLY, Status.ERROR,
            Status.TIMEOUT, Status.BLOCKED, Status.LOCAL,
        )
    ),
    Category("untagged", lambda r: r.untagged),
    Category("duplicate", lambda r: r.duplicate),
    Category("unchecked", lambda r: r.verdict is None),
    Category("pending", lambda r: r.change is not None),
    Category("ignored", lambda r: r.ignored),
    Category("ok", lambda r: r.status is Status.OK and not r.untagged and not r.duplicate),
    Category("all", lambda r: True),
]


def build_rows(
    bookmarks: list[Bookmark], verdicts: dict[str, Verdict], ignored: set[str], pending: dict[str, Change],
) -> list[Row]:
    per_url = Counter(b.url for b in bookmarks)
    return [
        Row(b, verdicts.get(b.url), b.url in ignored, per_url[b.url] > 1, pending.get(b.guid))
        for b in bookmarks
    ]


def count(rows: list[Row]) -> dict[str, int]:
    return {c.key: sum(1 for r in rows if c.pred(r)) for c in CATEGORIES}


def category(key: str) -> Category:
    return next(c for c in CATEGORIES if c.key == key)
