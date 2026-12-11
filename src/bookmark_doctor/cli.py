"""Command line: `bookmark-doctor` opens the TUI; `check`, `apply`, `profiles` run without it."""

import argparse
import asyncio
import sys
from collections.abc import Callable
from importlib import metadata

from bookmark_doctor import actions, i18n, settings
from bookmark_doctor.checker import Status
from bookmark_doctor.i18n import Msg, msg, t
from bookmark_doctor.profiles import (
    ProfileNotFound,
    discover_profiles,
    find_profile,
    firefox_running,
)
from bookmark_doctor.review import (
    explained,
    firefox_candidates,
    summary_lines,
    urls_to_check,
)
from bookmark_doctor.session import Session


def choose_language(argv: list[str] | None) -> list[Msg]:
    """--lang wins and is remembered; otherwise the saved choice; otherwise English.

    Returns what went wrong with the settings file: why it cannot be read (found before
    remembering --lang replaces it), and why --lang could not be remembered.
    """
    pre = argparse.ArgumentParser(add_help=False, exit_on_error=False)
    pre.add_argument("--lang", choices=i18n.LANGUAGES)
    try:
        lang = pre.parse_known_args(argv)[0].lang
    except argparse.ArgumentError:  # the full parser reports it, with the whole usage
        lang = None
    problems = [p for p in [settings.problem()] if p]
    saved = settings.load()
    if lang and lang != saved.language:
        saved.language = lang
        try:
            settings.save(saved)
        except OSError as exc:
            problems.append(msg("err.settings_write", path=settings.path(), error=exc))
    i18n.set_language(lang or saved.language or i18n.DEFAULT)
    return problems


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


def _categories(_args: argparse.Namespace) -> int:
    for heading, entries in explained():
        print(f"\n{heading}")
        for c, text in entries:
            print(f"  {c.symbol} {c.label}: {text}")
    return 0


def _profiles(_args: argparse.Namespace) -> int:
    for p in discover_profiles():
        print(p.label(), t("profile.running") if firefox_running(p) else "")
    return 0


def _check(args: argparse.Namespace) -> int:
    """`check` asks every link (or only the problems), `firefox` lets Firefox judge the doubtful ones."""
    session = Session(find_profile(args.profile))
    session.reload()
    store, name = session.store, session.profile.name
    if args.command == "firefox":
        links = firefox_candidates(session.rows)
        print(t("cli.firefox_checking", name=name, links=len(links)), file=sys.stderr)
        run = actions.verify_in_firefox(store, list(links), titles=links)
    else:
        urls = urls_to_check(r for r in session.rows if not (args.problems_only and r.status in (None, Status.OK)))
        print(t("cli.checking", name=name, links=len(urls), bookmarks=len(session.rows)), file=sys.stderr)
        run = actions.check_and_record(store, urls)
    asyncio.run(run)
    session.refresh()
    print("\n".join(summary_lines(session.rows)))
    return 0


def _apply(args: argparse.Namespace) -> int:
    profile = find_profile(args.profile)
    report = actions.apply_pending(profile, Session(profile).store)
    print(t("cli.applied", applied=len(report.applied), gone=len(report.gone),
            invalid=len(report.invalid), backup=report.backup_dir))
    return 0 if not report.invalid else 1


_COMMANDS: dict[str, Callable[[argparse.Namespace], int]] = {
    "categories": _categories, "profiles": _profiles, "check": _check, "firefox": _check, "apply": _apply,
}


def _report(problems: list[Msg]) -> None:
    for problem in problems:
        print(problem.render(), file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    problems = choose_language(argv)
    try:
        args = build_parser().parse_args(argv)
    except SystemExit:  # a usage error, --help or --version
        _report(problems)
        raise
    if args.command in (None, "tui"):
        try:
            profile = find_profile(args.profile) if args.profile else None
        except ProfileNotFound as exc:
            _report(problems)
            return _failed(exc)
        from bookmark_doctor.tui import run

        run(profile, getattr(args, "category", "problems"), problems)
        return 0
    _report(problems)
    try:
        return _COMMANDS[args.command](args)
    except (ProfileNotFound, RuntimeError, OSError) as exc:  # e.g. a busy state file, Firefox running, no access
        return _failed(exc)


if __name__ == "__main__":
    raise SystemExit(main())
