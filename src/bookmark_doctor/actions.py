"""Operations shared by the TUI and the command line."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from bookmark_doctor.checker import Checker, CheckResult, Status
from bookmark_doctor.places import open_for_write
from bookmark_doctor.profiles import Profile
from bookmark_doctor.store import Store

# More failures than this share in one run points at our network, not the links.
_SUSPICIOUS_SHARE = 0.5
_NETWORKISH = {Status.ERROR, Status.TIMEOUT, Status.DEAD}


async def check_and_record(
    store: Store, urls: Iterable[str], on_result: Callable[[CheckResult], None] | None = None,
) -> list[CheckResult]:
    """Check the URLs and store the results, unless the network itself looks broken."""
    urls = list(dict.fromkeys(urls))
    async with Checker() as checker:
        if not await checker.online():
            raise RuntimeError("Keine Internetverbindung – nichts geprüft.")
        results = await checker.check_many(urls, on_result)
    failing = sum(1 for r in results if r.status in _NETWORKISH)
    if len(results) >= 20 and failing > _SUSPICIOUS_SHARE * len(results):
        raise RuntimeError(
            f"{failing} von {len(results)} Links fehlgeschlagen – eher ein Netzproblem. Ergebnisse verworfen."
        )
    store.record(results)
    return results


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
