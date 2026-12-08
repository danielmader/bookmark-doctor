"""Undo for a session: before a step changes the review state, remember that state, so it can be put back.

The review state is what the user decides while reviewing: ignored links and planned changes of the
profile (the store), and the whitelists (settings). Writes to Firefox are not part of it.
"""

from dataclasses import dataclass

from bookmark_doctor import settings
from bookmark_doctor.store import Change, Store


@dataclass(frozen=True)
class Step:
    label: str  # what the step did, as the key that did it is called
    ignored: set[str]
    pending: dict[str, Change]
    skip_domains: list[str]
    allowed_params: dict[str, list[str]]


def take(store: Store, label: str) -> Step:
    prefs = settings.load()
    params = {domain: list(names) for domain, names in prefs.allowed_params.items()}  # Settings changes them in place
    return Step(label, store.ignored(), store.pending(), list(prefs.skip_domains), params)


def restore(store: Store, step: Step) -> None:
    store.restore(step.ignored, step.pending)
    prefs = settings.load()  # keeps the language, which undo does not touch
    prefs.skip_domains, prefs.allowed_params = step.skip_domains, step.allowed_params
    settings.save(prefs)
