"""Command line: `bookmark-doctor` opens the TUI; `check`, `apply`, `profiles` run without it."""

import argparse
import asyncio
import sys
from importlib import metadata

from bookmark_doctor import actions, i18n, settings
from bookmark_doctor.checker import Status
from bookmark_doctor.i18n import Msg, t
from bookmark_doctor.profiles import discover_profiles, find_profile, firefox_running
from bookmark_doctor.review import (
    explained,
    firefox_candidates,
    summary_lines,
    urls_to_check,
)
from bookmark_doctor.session import Session
from bookmark_doctor.store import OldStateError


def choose_language(argv: list[str] | None) -> Msg | None:
    """--lang wins and is remembered; otherwise the saved choice; otherwise English.

    Returns why the settings file cannot be read, found before remembering --lang backs it up.
    """
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--lang", choices=i18n.LANGUAGES)
    lang = pre.parse_known_args(argv)[0].lang
    problem = settings.problem()
    saved = settings.load()
    if lang and lang != saved.language:
        saved.language = lang
        settings.save(saved)
    i18n.set_language(lang or saved.language or i18n.DEFAULT)
    return problem


def build_parser() -> argparse.ArgumentParser:
    # --lang is accepted before and after the subcommand; SUPPRESS keeps a subcommand from resetting it.
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--lang", choices=i18n.LANGUAGES, default=argparse.SUPPRESS, help=t("cli.lang"))
    parser = argparse.ArgumentParser(prog="bookmark-doctor", description=t("cli.description"), parents=[common])
    parser.add_argument("-p", "--profile", help=t("cli.profile"))
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {metadata.version('bookmark-doctor')}",
        help=t("cli.version"),
    )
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
    problem = choose_language(argv)
    args = build_parser().parse_args(argv)
    wants_tui = args.command in (None, "tui")
    if problem and not wants_tui:
        print(problem.render(), file=sys.stderr)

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
    try:
        profile = None if wants_tui and not args.profile else find_profile(args.profile)
    except LookupError as exc:
        return _failed(exc)
    if wants_tui:
        from bookmark_doctor.tui import run

        run(profile, getattr(args, "category", "problems"), problem)
        return 0

    assert profile is not None
    try:
        session = Session(profile)
    except OldStateError as exc:
        return _failed(exc)
    store = session.store
    if args.command in ("check", "firefox"):
        try:
            session.reload()
        except RuntimeError as exc:
            return _failed(exc)
        if args.command == "firefox":
            links = firefox_candidates(session.rows)
            print(t("cli.firefox_checking", name=profile.name, links=len(links)), file=sys.stderr)
            run = actions.verify_in_firefox(store, list(links), titles=links)
        else:
            urls = urls_to_check(r for r in session.rows if not (args.problems_only and r.status in (None, Status.OK)))
            print(t("cli.checking", name=profile.name, links=len(urls), bookmarks=len(session.rows)), file=sys.stderr)
            run = actions.check_and_record(store, urls)
        try:
            asyncio.run(run)
        except RuntimeError as exc:
            return _failed(exc)
        session.refresh()
        print("\n".join(summary_lines(session.rows)))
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
