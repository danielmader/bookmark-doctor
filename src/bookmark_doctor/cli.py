"""Command line: `bookmark-doctor` opens the TUI; `check`, `apply`, `profiles` run without it."""

import argparse
import asyncio
import sys

from bookmark_doctor import actions, i18n, settings
from bookmark_doctor.checker import Status
from bookmark_doctor.i18n import t
from bookmark_doctor.places import load_bookmarks, snapshot
from bookmark_doctor.profiles import discover_profiles, find_profile, firefox_running
from bookmark_doctor.review import build_rows, explained, summary_lines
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
    # --lang is accepted before and after the subcommand; SUPPRESS keeps a subcommand from resetting it.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--lang", choices=i18n.LANGUAGES, default=argparse.SUPPRESS, help=t("cli.lang"))
    parser = argparse.ArgumentParser(prog="bookmark-doctor", description=t("cli.description"), parents=[common])
    parser.add_argument("-p", "--profile", help=t("cli.profile"))
    sub = parser.add_subparsers(dest="command")
    tui = sub.add_parser("tui", help=t("cli.tui"), parents=[common])
    tui.add_argument("--category", default="problems", help=argparse.SUPPRESS)  # kept across a language switch
    check = sub.add_parser("check", help=t("cli.check"), parents=[common])
    check.add_argument("--problems-only", action="store_true", help=t("cli.problems_only"))
    sub.add_parser("firefox", help=t("cli.firefox"), parents=[common])
    sub.add_parser("apply", help=t("cli.apply"), parents=[common])
    sub.add_parser("profiles", help=t("cli.profiles"), parents=[common])
    sub.add_parser("categories", help=t("cli.categories"), parents=[common])
    return parser


def _failed(reason: Exception) -> int:
    print(reason, file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    choose_language(argv)
    args = build_parser().parse_args(argv)

    if args.command == "categories":
        for heading, entries in explained():
            print(f"\n{heading}")
            for c, text in entries:
                print(f"  {c.symbol} {c.label}: {text}")
        return 0
    if args.command == "profiles":
        for p in discover_profiles():
            print(p.label(), t("profile.running") if firefox_running(p) else "")
        return 0
    wants_tui = args.command in (None, "tui")
    try:
        profile = None if wants_tui and not args.profile else find_profile(args.profile)
    except LookupError as exc:
        return _failed(exc)
    if wants_tui:
        from bookmark_doctor.tui import run

        run(profile, getattr(args, "category", "problems"))
        return 0

    assert profile is not None
    store = Store.for_profile(profile)
    if args.command in ("check", "firefox"):
        try:
            with snapshot(profile) as conn:
                bookmarks = load_bookmarks(conn)
        except RuntimeError as exc:
            return _failed(exc)
        prefs = settings.load()
        rows = build_rows(bookmarks, store.verdicts(), store.ignored(), store.pending(), prefs)
        candidates = [r for r in rows if not r.ignored]
        if args.command == "firefox":
            candidates = [r for r in candidates if r.status is Status.BLOCKED]
        elif args.problems_only:
            candidates = [r for r in candidates if r.status not in (None, Status.OK)]
        urls = list(dict.fromkeys(r.bookmark.url for r in candidates))
        if args.command == "firefox":
            print(t("cli.firefox_checking", name=profile.name, links=len(urls)), file=sys.stderr)
            run = actions.verify_in_firefox(store, urls)
        else:
            print(t("cli.checking", name=profile.name, links=len(urls), bookmarks=len(bookmarks)), file=sys.stderr)
            run = actions.check_and_record(store, urls)
        try:
            asyncio.run(run)
        except RuntimeError as exc:
            return _failed(exc)
        rows = build_rows(bookmarks, store.verdicts(), store.ignored(), store.pending(), prefs)
        print("\n".join(summary_lines(rows)))
        return 0
    if args.command == "apply":
        try:
            report = actions.apply_pending(profile, store)
        except RuntimeError as exc:
            return _failed(exc)
        print(t("cli.applied", applied=len(report.applied), gone=len(report.gone),
                invalid=len(report.invalid), backup=report.backup_dir))
        return 0 if not report.invalid else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
