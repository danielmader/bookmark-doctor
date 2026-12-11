"""Open links in Firefox (the running install first, Flatpak or native) and ask the Wayback Machine."""

import os
import shlex
import subprocess

import httpx

from bookmark_doctor import system
from bookmark_doctor.profiles import Profile


def browser_command(profile: Profile, running: set[str] | None = None) -> list[str]:
    """Command to which `--new-tab URL` pairs are appended; `running`: the kinds of Firefox running now.

    BOOKMARK_DOCTOR_BROWSER overrides it, e.g. "xdg-open" or "firefox -P work".
    """
    custom = os.environ.get("BOOKMARK_DOCTOR_BROWSER")
    if custom:
        return shlex.split(custom)
    running = system.running_firefoxes() if running is None else running
    usable = "native" not in running and "flatpak" in profile.installs and system.flatpak_available()
    if "flatpak" in running or usable:
        base = ["flatpak", "run", system.FLATPAK_APP]
    else:
        base = [system.firefox_executable() or "firefox"]
    return [*base, "-P", profile.name]


def open_urls(profile: Profile, urls: list[str]) -> None:
    if not urls:
        return
    cmd = browser_command(profile)
    if os.environ.get("BOOKMARK_DOCTOR_BROWSER"):
        args = [*cmd, *urls]
    else:
        args = cmd + [part for url in urls for part in ("--new-tab", url)]
    subprocess.Popen(
        args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


async def wayback_snapshot(url: str) -> str | None:
    """Closest archived copy on web.archive.org, or None."""
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.get("https://archive.org/wayback/available", params={"url": url})
        resp.raise_for_status()
        closest = resp.json().get("archived_snapshots", {}).get("closest") or {}
        if closest.get("available"):
            return closest.get("url")
        return None
