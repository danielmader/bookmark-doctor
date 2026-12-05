"""Join bookmarks, check verdicts and queued changes into rows, and sort them into categories."""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

from bookmark_doctor.checker import Status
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
            return "ungeprüft"
        label = self.verdict.result.status.value
        if self.ignored:
            return f"{label} (ignoriert)"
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
            return "löschen"
        parts = [
            name for name, value in (("Titel", self.change.title), ("URL", self.change.url), ("Tags", self.change.tags))
            if value is not None
        ]
        return "ändern: " + ", ".join(parts)


def _status_is(status: Status) -> Callable[[Row], bool]:
    return lambda r: r.status is status and not r.ignored


Category = tuple[str, str, Callable[[Row], bool]]
CATEGORIES: list[Category] = [
    ("probleme", "Alle Probleme", lambda r: r.link_problem or r.untagged or r.duplicate),
    ("tot", "Tot", _status_is(Status.DEAD)),
    ("geparkt", "Domain geparkt", _status_is(Status.PARKED)),
    ("startseite", "Seite weg?", _status_is(Status.SOFT404)),
    ("umgezogen", "Umgezogen", _status_is(Status.REDIRECT)),
    ("nur-http", "Nur http", _status_is(Status.HTTP_ONLY)),
    ("fehler", "Serverfehler", _status_is(Status.ERROR)),
    ("langsam", "Langsam", _status_is(Status.TIMEOUT)),
    ("botschutz", "Botschutz", _status_is(Status.BLOCKED)),
    ("lokal", "Lokal/Intranet", _status_is(Status.LOCAL)),
    ("ohne-tag", "Ohne Tag", lambda r: r.untagged),
    ("doppelt", "Doppelt", lambda r: r.duplicate),
    ("ungeprüft", "Ungeprüft", lambda r: r.verdict is None),
    ("änderungen", "Geplante Änderungen", lambda r: r.change is not None),
    ("ignoriert", "Ignoriert", lambda r: r.ignored),
    ("ok", "OK", lambda r: r.status is Status.OK and not r.untagged and not r.duplicate),
    ("alle", "Alle", lambda r: True),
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
    return {key: sum(1 for r in rows if pred(r)) for key, _, pred in CATEGORIES}


def category(key: str) -> Category:
    return next(c for c in CATEGORIES if c[0] == key)
