"""Find Firefox profiles (native and Flatpak) and tell whether Firefox holds one."""

import configparser
import fcntl
import os
import threading
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from bookmark_doctor.i18n import t

HOME = Path.home()
PROFILE_ROOTS: dict[str, tuple[Path, ...]] = {
    "native": (HOME / ".mozilla/firefox", HOME / ".config/mozilla/firefox"),
    "flatpak": (
        HOME / ".var/app/org.mozilla.firefox/.mozilla/firefox",
        HOME / ".var/app/org.mozilla.firefox/config/mozilla/firefox",
    ),
}


@dataclass
class Profile:
    name: str
    path: Path
    is_default: bool = False
    installs: list[str] = field(default_factory=list)

    @property
    def places(self) -> Path:
        return self.path / "places.sqlite"

    @property
    def key(self) -> str:
        """Id of the profile within one boot, shared by every path that reaches it; for finding duplicates."""
        st = self.places.stat()
        return f"{st.st_dev}-{st.st_ino}"

    def label(self) -> str:
        installs = [t("profile.path") if i == "path" else i for i in self.installs]
        default = f", {t('profile.default')}" if self.is_default else ""
        return f"{self.name} ({' + '.join(installs)}{default}) – {self.path}"


def _read_ini(root: Path) -> list[tuple[str, Path, bool]]:
    ini = configparser.ConfigParser(interpolation=None)
    ini.read(root / "profiles.ini", encoding="utf-8")
    found = []
    for section in ini.sections():
        if not section.startswith("Profile") or "Path" not in ini[section]:
            continue
        sec = ini[section]
        relative = sec.get("IsRelative", "1") == "1"
        path = root / sec["Path"] if relative else Path(sec["Path"])
        is_default = sec.get("Default") == "1"
        found.append((sec.get("Name", sec["Path"]), path, is_default))
    return found


def discover_profiles(roots: dict[str, tuple[Path, ...]] = PROFILE_ROOTS) -> list[Profile]:
    """All profiles with a places.sqlite; one entry per database file."""
    by_key: dict[str, Profile] = {}
    for install, dirs in roots.items():
        for root in dirs:
            for name, path, is_default in _read_ini(root):
                profile = Profile(name, path.resolve(), is_default)
                if not profile.places.exists():
                    continue
                existing = by_key.setdefault(profile.key, profile)
                existing.is_default |= is_default
                if install not in existing.installs:
                    existing.installs.append(install)
    return sorted(by_key.values(), key=lambda p: (not p.is_default, -p.places.stat().st_mtime))


def find_profile(name_or_path: str | None) -> Profile:
    profiles = discover_profiles()
    if not profiles:
        raise LookupError(t("err.no_profiles"))
    if name_or_path is None:
        return profiles[0]
    for p in profiles:
        if name_or_path in (p.name, str(p.path), p.path.name):
            return p
    path = Path(name_or_path).expanduser()
    if (path / "places.sqlite").exists():
        return Profile(path.name, path.resolve(), installs=["path"])
    raise LookupError(t("err.profile_not_found", name=repr(name_or_path)))


def _parentlock(profile: Profile) -> Path:
    return profile.path / ".parentlock"


# Locks this process holds. A POSIX lock never conflicts inside one process, and closing any
# descriptor of the file drops it, so a second look at a held lock must not open the file.
_held: set[Path] = set()
_held_guard = threading.Lock()


def firefox_running(profile: Profile) -> bool:
    """True while a Firefox (any install, any PID namespace) holds the profile lock."""
    lock = _parentlock(profile)
    with _held_guard:
        if lock in _held:
            return False
        return _locked_by_another_process(lock)


def _locked_by_another_process(lock: Path) -> bool:
    if not lock.exists():
        return False
    fd = os.open(lock, os.O_RDWR)
    try:
        fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return True
    else:
        fcntl.lockf(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


@contextmanager
def hold_profile_lock(profile: Profile) -> Generator[None]:
    """Take Firefox's own profile lock, so Firefox cannot start while we write."""
    lock = _parentlock(profile)
    with _held_guard:
        if lock in _held:
            raise RuntimeError(t("err.write_running"))
        fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            raise RuntimeError(t("err.firefox_running")) from None
        _held.add(lock)
    try:
        yield
    finally:
        with _held_guard:
            _held.discard(lock)
            os.close(fd)  # closing releases the lock
