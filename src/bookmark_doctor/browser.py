"""Open links in Firefox (the running install first, Flatpak or native) and ask the Wayback Machine."""

import os
import shlex
import shutil
import subprocess
from pathlib import Path

import httpx

from bookmark_doctor import system
from bookmark_doctor.profiles import Profile

FLATPAK_APP = "org.mozilla.firefox"


def _running_installs() -> set[str]:
    found = set()
    for cmdline in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            exe = cmdline.read_bytes().split(b"\0", 1)[0].decode(errors="replace")
        except OSError:
            continue
        if exe == "/app/lib/firefox/firefox":
            found.add("flatpak")
        elif exe.endswith("/firefox") and not exe.startswith("/app/"):
            found.add("native")
    return found


def flatpak_available() -> bool:
    return shutil.which("flatpak") is not None and subprocess.run(
        ["flatpak", "info", FLATPAK_APP], capture_output=True, check=False
    ).returncode == 0


def browser_command(profile: Profile) -> list[str]:
    """Command to which `--new-tab URL` pairs are appended.

    BOOKMARK_DOCTOR_BROWSER overrides it, e.g. "xdg-open" or "firefox -P work".
    """
    custom = os.environ.get("BOOKMARK_DOCTOR_BROWSER")
    if custom:
        return shlex.split(custom)
    running = _running_installs()
    if "flatpak" in running or ("native" not in running and "flatpak" in profile.installs and flatpak_available()):
        base = ["flatpak", "run", FLATPAK_APP]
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
