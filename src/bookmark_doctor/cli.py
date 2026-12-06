"""Command line: `bookmark-doctor` opens the TUI; `check`, `apply`, `profiles` run without it."""

import argparse
import asyncio
import sys
from collections import Counter

from bookmark_doctor import actions, i18n, settings
from bookmark_doctor.i18n import t
from bookmark_doctor.places import load_bookmarks, snapshot
from bookmark_doctor.profiles import discover_profiles, find_profile, firefox_running
from bookmark_doctor.store import Store


def choose_language(argv: list[str] | None) -> None:
    """--lang wins and is remembered; otherwise the saved choice; otherwise English."""
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--lang", choices=i18n.LANGUAGES)
    lang = pre.parse_known_args(argv)[0].lang
    saved = settings.load()
    if lang and lang != saved.language:
        saved.language = lang
        settings.save(saved)
    i18n.set_language(lang or saved.language or i18n.DEFAULT)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bookmark-doctor", description=t("cli.description"))
    parser.add_argument("-p", "--profile", help=t("cli.profile"))
    parser.add_argument("--lang", choices=i18n.LANGUAGES, help=t("cli.lang"))
    sub = parser.add_subparsers(dest="command")
    tui = sub.add_parser("tui", help=t("cli.tui"))
    tui.add_argument("--category", default="problems", help=argparse.SUPPRESS)  # kept across a language switch
    check = sub.add_parser("check", help=t("cli.check"))
    check.add_argument("--problems-only", action="store_true", help=t("cli.problems_only"))
    sub.add_parser("apply", help=t("cli.apply"))
    sub.add_parser("profiles", help=t("cli.profiles"))
    return parser


def main(argv: list[str] | None = None) -> int:
    choose_language(argv)
    args = build_parser().parse_args(argv)

    if args.command == "profiles":
        for p in discover_profiles():
            print(p.label(), t("profile.running") if firefox_running(p) else "")
        return 0
    if args.command in (None, "tui"):
        from bookmark_doctor.tui import run

        run(find_profile(args.profile) if args.profile else None, getattr(args, "category", "problems"))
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
        print(t("cli.checking", name=profile.name, links=len(set(urls)), bookmarks=len(bookmarks)), file=sys.stderr)
        try:
            results = asyncio.run(actions.check_and_record(store, urls))
        except RuntimeError as exc:
            print(exc, file=sys.stderr)
            return 2
        for status, n in Counter(r.status for r in results).most_common():
            print(f"{t(f'cat.{status.name.lower()}'):>14}: {n}")
        return 0
    if args.command == "apply":
        try:
            report = actions.apply_pending(profile, store)
        except RuntimeError as exc:
            print(exc, file=sys.stderr)
            return 2
        print(t("cli.applied", applied=len(report.applied), gone=len(report.gone),
                invalid=len(report.invalid), backup=report.backup_dir))
        return 0 if not report.invalid else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
