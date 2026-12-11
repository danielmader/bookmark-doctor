"""Operations shared by the TUI and the command line."""

import time
from collections.abc import Callable, Collection, Iterable, Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field, replace
from typing import Protocol

from bookmark_doctor import firefox, search
from bookmark_doctor.checker import (
    ANSWERED,
    NOT_FOUND,
    SECOND_OPINION,
    Checker,
    CheckResult,
    Status,
)
from bookmark_doctor.i18n import msg, t
from bookmark_doctor.places import open_for_write
from bookmark_doctor.profiles import Profile
from bookmark_doctor.store import Store

# More failures than this share in a run of at least this many links points at our network, not the links.
_SUSPICIOUS_SHARE = 0.5
_SUSPICIOUS_RUN = 20
# A dead link is an answer, not a failure: the server said 404, or the resolver said "no such
# domain" in a run whose probe sites resolved (Checker.online).
_NETWORKISH = {Status.ERROR, Status.TIMEOUT}
# A site can change in a month; then a plain check that is turned away or fails counts again.
_FIREFOX_VERDICT_LIFE = 30 * 86400


class LinkChecker(Protocol):
    """What check_and_record needs of a Checker."""

    async def online(self) -> bool: ...

    async def check_many(
        self, urls: Iterable[str], on_result: Callable[[CheckResult], None] | None = None,
    ) -> list[CheckResult]: ...


async def check_and_record(
    store: Store, urls: Iterable[str], on_result: Callable[[CheckResult], None] | None = None,
    open_checker: Callable[[], AbstractAsyncContextManager[LinkChecker]] = Checker,
) -> list[CheckResult]:
    """Check the URLs and store the results, unless the network itself looks broken."""
    urls = list(dict.fromkeys(urls))
    async with open_checker() as checker:
        if not await checker.online():
            raise RuntimeError(t("err.offline"))
        results = await checker.check_many(urls, on_result)
    failing = sum(1 for r in results if r.status in _NETWORKISH)
    if len(results) >= _SUSPICIOUS_RUN and failing > _SUSPICIOUS_SHARE * len(results):
        raise RuntimeError(t("err.network", failing=failing, total=len(results)))
    store.record(_keep_firefox_verdicts(store, results))
    return results


def _keep_firefox_verdicts(store: Store, results: list[CheckResult]) -> list[CheckResult]:
    """A plain check that is turned away or fails again says nothing new about a link Firefox has seen."""
    verdicts = store.verdicts()

    def kept(r: CheckResult) -> bool:
        v = verdicts.get(r.url)
        return (
            r.status in SECOND_OPINION and v is not None and firefox.seen_in_firefox(v.result)
            and search.searched_with_a_word(r.url, v.result.notes) and r.checked_at - v.result.checked_at < _FIREFOX_VERDICT_LIFE
        )

    return [r for r in results if not kept(r)]


async def verify_in_firefox(
    store: Store, urls: Iterable[str], on_result: Callable[[CheckResult | None], None] | None = None,
    open_firefox: Callable[[], AbstractAsyncContextManager[firefox.Viewer]] = firefox.headless_firefox,
    titles: Mapping[str, Collection[str]] | None = None,
) -> list[CheckResult]:
    """Open each link in a headless Firefox and store what it showed; one link at a time.

    `titles` gives the bookmark titles of a link, for pages that show a title but no text.
    """
    unique = [u for u in dict.fromkeys(urls) if search.checkable(u)]
    if not unique:
        return []
    results = []
    async with open_firefox() as viewer:
        for url in unique:
            result = await _judge(viewer, url, (titles or {}).get(url, ()))
            if result is not None:
                store.record([result])  # one by one, so stopping early keeps what was seen
                results.append(result)
            if on_result:
                on_result(result)
    return results


async def _judge(viewer: firefox.Viewer, url: str, titles: Collection[str]) -> CheckResult | None:
    """Firefox's verdict on the link; a search bookmark is asked as the plain check asks it."""
    if not search.is_template(url):
        return firefox.judge(url, await viewer.look(url), titles=titles)

    def answers(view: firefox.PageView | None) -> bool:
        verdict = firefox.judge(url, view, titles=titles)
        return verdict is not None and verdict.status in ANSWERED

    view, word = await search.ask(url, viewer.look, lambda v: v is not None and v.http_status in NOT_FOUND, answers)
    if view is not None and word:
        shown = msg("note.firefox_ok", title=url)  # not the fallback word's page
        answered = msg("note.search_answers", code=view.http_status, word=word)
        return CheckResult(url, Status.OK, (shown, answered, search.ASKED), checked_at=time.time())
    result = firefox.judge(url, view, titles=titles)
    if result is None:
        return None
    return replace(
        result, notes=search.told(url, result.notes),
        final_url=result.final_url and search.back(result.final_url, url), page_title=search.back(result.page_title, url),
    )


@dataclass
class ApplyReport:
    applied: list[str] = field(default_factory=list)
    gone: list[str] = field(default_factory=list)
    invalid: list[str] = field(default_factory=list)
    backup_dir: str = ""


def apply_pending(profile: Profile, store: Store) -> ApplyReport:
    """Write all queued changes in one transaction (Firefox must be closed)."""
    report = ApplyReport()
    pending = store.pending()
    if not pending:
        return report
    backup_dir = Store.profile_dir(profile) / "backups"
    report.backup_dir = str(backup_dir)
    done = []
    with open_for_write(profile, backup_dir) as writer:
        for change in pending.values():
            try:
                if change.action == "delete":
                    writer.delete_bookmark(change.guid)
                else:
                    writer.update_bookmark(change.guid, title=change.title, url=change.url, tags=change.tags)
            except LookupError:
                report.gone.append(change.guid)
                done.append(change)
            except ValueError as exc:
                report.invalid.append(f"{change.guid}: {exc}")
            else:
                report.applied.append(change.guid)
                done.append(change)
    store.unqueue_done(done)
    return report
