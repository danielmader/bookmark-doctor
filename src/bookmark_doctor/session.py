"""The review of one profile, without a screen.

A session holds the rows and makes every step that changes what the user decided: planned changes
and ignored links (the store), and the whitelists (settings). Each step can be taken back by undo.
The TUI and the CLI show a session; neither changes the review state on its own.
"""

import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace

from bookmark_doctor import settings
from bookmark_doctor.i18n import t
from bookmark_doctor.places import Bookmark, load_bookmarks, snapshot
from bookmark_doctor.profiles import Profile
from bookmark_doctor.review import Row, rows_from
from bookmark_doctor.settings import Settings
from bookmark_doctor.store import Change, Store

UNDO_STEPS = 50  # steps undo can take back

# What each whitelist step does with the URL of a row. The TUI offers the steps by these names and
# calls its messages ui.whitelist_<step>.
WHITELIST_STEPS: dict[str, Callable[[Settings, str], None]] = {
    "skip": Settings.skip, "unskip": Settings.unskip, "allow_params": Settings.allow_params,
}


class SettingsNotSaved(RuntimeError):
    """The settings file could not be written; the step changed nothing."""


def _save(prefs: Settings) -> None:
    try:
        settings.save(prefs)
    except OSError as exc:
        raise SettingsNotSaved(t("err.settings_not_saved", path=settings.path(), error=exc)) from exc


Whitelists = tuple[list[str], dict[str, list[str]]]  # skip_domains, allowed_params


def _whitelists(prefs: Settings) -> Whitelists:
    """A copy: Settings changes its lists in place."""
    return list(prefs.skip_domains), {domain: list(names) for domain, names in prefs.allowed_params.items()}


def _take_back(prefs: Settings, before: Whitelists, after: Whitelists) -> None:
    """Undo in prefs what changed from before to after, and keep what others changed in the file since."""
    (old_domains, old_params), (new_domains, new_params) = before, after
    prefs.skip_domains = _without(prefs.skip_domains, old_domains, new_domains)
    for domain in old_params.keys() | new_params.keys():
        names = _without(prefs.allowed_params.get(domain, []), old_params.get(domain, []), new_params.get(domain, []))
        if names:
            prefs.allowed_params[domain] = names
        else:
            prefs.allowed_params.pop(domain, None)


def _without(now: list[str], old: list[str], new: list[str]) -> list[str]:
    """`now` without what came in from old to new, and with what went out."""
    kept = [x for x in now if x in old or x not in new]
    return kept + [x for x in old if x not in new and x not in kept]


@dataclass(frozen=True)
class _Step:
    """What undo needs to take a step back. Writes to Firefox are not part of it."""

    label: str  # what the step did, as the key that did it is called
    ignored: set[str]  # as before the step
    pending: dict[str, Change]  # as before the step
    whitelists: tuple[Whitelists, Whitelists] | None = None  # before and after, when the step changed them


def _merged(old: Change | None, new: Change) -> Change:
    """The old plan with the fields of the new one on top; a delete on either side leaves only the new plan."""
    if old is None or "delete" in (old.action, new.action):
        return new
    return Change(
        new.guid, "update",
        new.title if new.title is not None else old.title,
        new.url if new.url is not None else old.url,
        new.tags if new.tags is not None else old.tags,
    )


class Session:
    def __init__(self, profile: Profile, store: Store | None = None) -> None:
        self.profile = profile
        self.store = store or Store.for_profile(profile)
        self.rows: list[Row] = []
        self.by_guid: dict[str, Row] = {}
        self._bookmarks: list[Bookmark] = []
        self._undo: list[_Step] = []

    def reload(self) -> None:
        """Read the bookmarks again from a copy of places.sqlite; RuntimeError says why that failed."""
        try:
            with snapshot(self.profile) as conn:
                self._bookmarks = load_bookmarks(conn)
        except sqlite3.DatabaseError as exc:  # e.g. a schema without the tables the tool reads
            raise RuntimeError(t("err.places_unreadable", error=exc)) from exc
        self.refresh()

    def refresh(self) -> None:
        """Join the bookmarks with the store and the settings as they are now, e.g. after a check."""
        self.rows = rows_from(self._bookmarks, self.store, settings.load())
        self.by_guid = {r.bookmark.guid: r for r in self.rows}

    # -- steps: each one is remembered for undo under the name of the key that makes it --

    def plan(self, changes: Iterable[Change], label_key: str) -> None:
        """Plan the changes; fields planned earlier for the same bookmark stay."""
        self._remember(label_key)
        pending = self.store.pending()
        for change in changes:
            self.store.queue(_merged(pending.get(change.guid), change))
        self.refresh()

    def replace_plan(self, change: Change, label_key: str) -> None:
        """Make `change` the whole plan of its bookmark; a change without a field means no plan."""
        if self.store.pending().get(change.guid) == change:
            return
        self._remember(label_key)
        if (change.action, change.title, change.url, change.tags) == ("update", None, None, None):
            self.store.unqueue([change.guid])
        else:
            self.store.queue(change)
        self.refresh()

    def drop_plans(self, guids: Iterable[str], label_key: str) -> None:
        self._remember(label_key)
        self.store.unqueue(guids)
        self.refresh()

    def ignore(self, rows: Iterable[Row]) -> None:
        """Ignore the addresses of the rows, in this profile."""
        self._remember("key.ignore")
        self.store.set_ignored({r.bookmark.url for r in rows}, True)
        self.refresh()

    def unignore(self, rows: Iterable[Row]) -> None:
        """Ignore no more: drop the address from the ignored links, and the domain from the whitelist."""
        rows = list(rows)
        skipped = [r for r in rows if r.domain_skipped]
        before = self._before("key.unignore")
        # first: a file that cannot be saved stops the step; an address alone leaves the file as it is
        changed = self._change_settings(skipped, "unskip") if skipped else None
        self._push(replace(before, whitelists=changed))
        self.store.set_ignored({r.bookmark.url for r in rows}, False)
        self.refresh()

    def whitelist(self, rows: Iterable[Row], step: str, label_key: str) -> None:
        before = self._before(label_key)
        self._push(replace(before, whitelists=self._change_settings(rows, step)))
        self.refresh()

    @staticmethod
    def _change_settings(rows: Iterable[Row], step: str) -> tuple[Whitelists, Whitelists] | None:
        """Change the whitelists; return them as they were before and after, or None when nothing changed.

        Raises SettingsNotSaved when the file cannot be saved.
        """
        prefs = settings.load()
        before = _whitelists(prefs)
        for r in rows:
            WHITELIST_STEPS[step](prefs, r.bookmark.url)
        if _whitelists(prefs) == before:
            return None
        _save(prefs)
        return before, _whitelists(prefs)

    # -- undo --

    def _before(self, label_key: str) -> _Step:
        """The state of the store a step is about to change; the whitelists come with the step."""
        return _Step(t(label_key), self.store.ignored(), self.store.pending())

    def _push(self, step: _Step) -> None:
        self._undo = [*self._undo[-(UNDO_STEPS - 1):], step]

    def _remember(self, label_key: str) -> None:
        self._push(self._before(label_key))

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    def undo(self) -> str | None:
        """Take the last step back; its name, or None when there is none."""
        if not self._undo:
            return None
        step = self._undo[-1]
        if step.whitelists:  # only what this step changed: others may have changed the file since
            prefs = settings.load()
            now = _whitelists(prefs)
            _take_back(prefs, *step.whitelists)
            if _whitelists(prefs) != now:  # others may have taken it back already
                _save(prefs)  # first: a file that cannot be saved leaves the step to undo
        self.store.restore(step.ignored, step.pending)
        self._undo.pop()
        self.refresh()
        return step.label

    def forget_undo(self) -> None:
        """After a write to Firefox: what is written cannot be planned again by undo."""
        self._undo.clear()
