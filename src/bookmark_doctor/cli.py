"""Command line: `bookmark-doctor` opens the TUI; `check`, `apply`, `profiles` run without it."""

import argparse
import asyncio
import sys
from collections import Counter

from bookmark_doctor import actions
from bookmark_doctor.places import load_bookmarks, snapshot
from bookmark_doctor.profiles import discover_profiles, find_profile, firefox_running
from bookmark_doctor.store import Store


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bookmark-doctor", description="Firefox-Lesezeichen prüfen und reparieren.")
    parser.add_argument("-p", "--profile", help="Profilname oder Pfad (ohne: Auswahl in der TUI)")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("tui", help="Oberfläche starten (Standard)")
    check = sub.add_parser("check", help="Alle Links prüfen, ohne Oberfläche (z.B. für einen Timer)")
    check.add_argument("--problems-only", action="store_true", help="nur bisher auffällige Links erneut prüfen")
    sub.add_parser("apply", help="Vorgemerkte Änderungen schreiben (Firefox muss geschlossen sein)")
    sub.add_parser("profiles", help="Gefundene Profile anzeigen")
    args = parser.parse_args(argv)

    if args.command == "profiles":
        for p in discover_profiles():
            print(p.label(), "– läuft" if firefox_running(p) else "")
        return 0
    if args.command in (None, "tui"):
        from bookmark_doctor.tui import run

        run(find_profile(args.profile) if args.profile else None)
        return 0

    profile = find_profile(args.profile)
    store = Store.for_profile(profile)
    if args.command == "check":
        with snapshot(profile) as conn:
            bookmarks = load_bookmarks(conn)
        urls = [b.url for b in bookmarks if b.url not in store.ignored()]
        if args.problems_only:
            verdicts = store.verdicts()
            urls = [u for u in urls if u in verdicts and verdicts[u].result.status.value != "ok"]
        print(f"Profil {profile.name}: prüfe {len(set(urls))} Links …", file=sys.stderr)
        try:
            results = asyncio.run(actions.check_and_record(store, urls))
        except RuntimeError as exc:
            print(exc, file=sys.stderr)
            return 2
        for status, n in Counter(r.status.value for r in results).most_common():
            print(f"{status:>14}: {n}")
        return 0
    if args.command == "apply":
        try:
            report = actions.apply_pending(profile, store)
        except RuntimeError as exc:
            print(exc, file=sys.stderr)
            return 2
        print(f"{len(report.applied)} geschrieben, {len(report.gone)} nicht mehr vorhanden, "
              f"{len(report.invalid)} ungültig. Backup: {report.backup_dir}")
        return 0 if not report.invalid else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
