"""Operations shared by the TUI and the command line."""

from collections.abc import Callable, Collection, Iterable, Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field, replace
from typing import Protocol

from bookmark_doctor import firefox, search
from bookmark_doctor.checker import (
    SECOND_OPINION,
    Checker,
    CheckResult,
    Status,
    searched_with_a_word,
    told_for_the_search,
)
from bookmark_doctor.i18n import t
from bookmark_doctor.places import open_for_write
from bookmark_doctor.profiles import Profile
from bookmark_doctor.store import Store

# More failures than this share in one run points at our network, not the links.
_SUSPICIOUS_SHARE = 0.5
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
    if len(results) >= 20 and failing > _SUSPICIOUS_SHARE * len(results):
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
            and searched_with_a_word(r.url, v.result) and r.checked_at - v.result.checked_at < _FIREFOX_VERDICT_LIFE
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
            bookmark_titles = (titles or {}).get(url, ())
            view, word = await _look(viewer, url, bookmark_titles)
            result = firefox.judge(url, view, titles=bookmark_titles)
            if result is not None and word is not None:
                result = _told_for_the_search(result, word)
            if result is not None:
                store.record([result])  # one by one, so stopping early keeps what was seen
                results.append(result)
            if on_result:
                on_result(result)
    return results


async def _look(
    viewer: firefox.Viewer, url: str, titles: Collection[str],
) -> tuple[firefox.PageView | None, str | None]:
    """What Firefox shows for the link; a search bookmark asks as the plain check does, with which word."""
    if not search.is_template(url):
        return await viewer.look(url), None

    shown: tuple[str, firefox.PageView] | None = None

    async def ask(word: str) -> firefox.PageView | None:
        nonlocal shown
        view = await viewer.look(search.address(url, word))
        if view is None or firefox.judge(url, view, titles=titles) is None:
            return None
        shown = word, view
        return view

    # a later word that shows nothing to judge leaves the page of the word before
    found = await search.first_found(url, ask, lambda view: view.http_status) or shown
    return (None, None) if found is None else (found[1], found[0])


def _told_for_the_search(result: CheckResult, word: str) -> CheckResult:
    def back(text: str) -> str:
        return search.back(text, result.url, word)

    return replace(
        result, notes=told_for_the_search(result.url, word, result.notes),
        final_url=result.final_url and back(result.final_url), page_title=back(result.page_title),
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
    with open_for_write(profile, backup_dir) as writer:
        for change in pending.values():
            try:
                if change.action == "delete":
                    writer.delete_bookmark(change.guid)
                else:
                    writer.update_bookmark(change.guid, title=change.title, url=change.url, tags=change.tags)
            except LookupError:
                report.gone.append(change.guid)
            except ValueError as exc:
                report.invalid.append(f"{change.guid}: {exc}")
                continue
            else:
                report.applied.append(change.guid)
    store.unqueue(report.applied + report.gone)
    return report
