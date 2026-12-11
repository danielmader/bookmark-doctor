"""Find Firefox profiles (native, and Flatpak on Linux) and tell whether Firefox holds one."""

import configparser
import os
import threading
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from bookmark_doctor import system
from bookmark_doctor.i18n import t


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


def discover_profiles() -> list[Profile]:
    """All profiles with a places.sqlite; one entry per database file."""
    by_key: dict[str, Profile] = {}
    for install, dirs in system.profile_roots().items():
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


class ProfileNotFound(LookupError):
    """No profile of that name or folder, or none at all."""


def find_profile(name_or_path: str | None) -> Profile:
    """The profile with this name or folder; the default one for None."""
    profiles = discover_profiles()
    if name_or_path is None:
        if not profiles:
            raise ProfileNotFound(t("err.no_profiles"))
        return profiles[0]
    for p in profiles:
        if name_or_path in (p.name, str(p.path), p.path.name):
            return p
    path = Path(name_or_path).expanduser()
    if (path / "places.sqlite").exists():  # also a profile the folders above do not hold
        return Profile(path.name, path.resolve(), installs=["path"])
    raise ProfileNotFound(t("err.profile_not_found", name=repr(name_or_path)))


def _parentlock(profile: Profile) -> Path:
    return profile.path / system.PROFILE_LOCK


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
    try:
        fd = system.lock_alone(lock)
    except FileNotFoundError:
        return False
    if fd is None:
        return True
    os.close(fd)
    return False


@contextmanager
def hold_profile_lock(profile: Profile) -> Generator[None]:
    """Take Firefox's own profile lock, so Firefox cannot start while we write."""
    lock = _parentlock(profile)
    with _held_guard:
        if lock in _held:
            raise RuntimeError(t("err.write_running"))
        fd = system.lock_alone(lock, create=True)
        if fd is None:
            raise RuntimeError(t("err.firefox_running"))
        _held.add(lock)
    try:
        yield
    finally:
        with _held_guard:
            _held.discard(lock)
            os.close(fd)  # closing releases the lock
