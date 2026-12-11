"""What differs between Linux, macOS and Windows.

Where Firefox keeps its profiles, how it locks one, where its program is, and where the tool
keeps its own files. Firefox's side follows its source: toolkit/profile/nsProfileLock.cpp for
the lock, toolkit/xre/nsXREDirProvider.cpp for the profile folder.
"""

import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path, PurePath
from typing import NoReturn
from urllib.parse import quote

import platformdirs

APP = "bookmark-doctor"
FLATPAK_APP = "org.mozilla.firefox"  # Linux only
# Firefox opens parent.lock on Windows with no sharing, and puts an fcntl lock on .parentlock elsewhere.
PROFILE_LOCK = "parent.lock" if sys.platform == "win32" else ".parentlock"


def profile_roots() -> dict[str, tuple[Path, ...]]:
    """The folders that hold Firefox's profiles.ini, per kind of install."""
    if sys.platform == "win32":
        return {"native": (Path(platformdirs.user_data_dir("Firefox", "Mozilla", roaming=True)),)}
    if sys.platform == "darwin":  # not platformdirs: it follows XDG_DATA_HOME on macOS, Firefox does not
        return {"native": (_MAC_APP_SUPPORT / "Firefox",)}
    home, flatpak = Path.home(), flatpak_home()
    return {
        "native": (home / ".mozilla/firefox", home / ".config/mozilla/firefox"),
        "flatpak": (flatpak / ".mozilla/firefox", flatpak / "config/mozilla/firefox"),
    }


def flatpak_home() -> Path:
    """The Flatpak Firefox's own folder: the one place of the home folder its sandbox sees for sure."""
    return Path.home() / ".var/app" / FLATPAK_APP


def flatpak_available() -> bool:
    return (
        sys.platform == "linux" and shutil.which("flatpak") is not None
        and subprocess.run(["flatpak", "info", FLATPAK_APP], capture_output=True, check=False).returncode == 0
    )


def running_firefoxes() -> set[str]:
    """The kinds of Firefox running now ("flatpak", "native"); found only on Linux, through /proc."""
    found = set()
    for cmdline in Path("/proc").glob("[0-9]*/cmdline") if sys.platform == "linux" else ():
        try:
            exe = cmdline.read_bytes().split(b"\0", 1)[0].decode(errors="replace")
        except OSError:
            continue
        if exe == "/app/lib/firefox/firefox":
            found.add("flatpak")
        elif exe.endswith("/firefox") and not exe.startswith("/app/"):
            found.add("native")
    return found


def _xdg(variable: str) -> Path | None:
    """An XDG folder that is set; the XDG rules say to ignore a relative path."""
    path = Path(os.environ.get(variable, ""))
    return path if path.is_absolute() else None


def data_dir() -> Path:
    """The tool's state: check history, queued changes, backups."""
    if base := _xdg("XDG_DATA_HOME"):
        return base / APP
    if sys.platform == "win32":
        return Path(platformdirs.user_data_dir(APP, appauthor=False))
    if sys.platform == "darwin":
        return _MAC_APP_SUPPORT / APP
    return Path.home() / ".local/share" / APP


def config_dir() -> Path:
    """The tool's settings; on Windows in the roaming folder, which follows the user to other PCs."""
    if base := _xdg("XDG_CONFIG_HOME"):
        return base / APP
    if sys.platform == "win32":
        return Path(platformdirs.user_config_dir(APP, appauthor=False, roaming=True))
    if sys.platform == "darwin":
        return _MAC_APP_SUPPORT / APP
    return Path.home() / ".config" / APP


_MAC_APP_SUPPORT = Path.home() / "Library" / "Application Support"
_NOT_IN_WINDOWS_NAMES = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def folder_name(name: str) -> str:
    """A profile name made fit for the start of a folder name; only Windows refuses some characters."""
    return _NOT_IN_WINDOWS_NAMES.sub("_", name) if sys.platform == "win32" else name


def read_only_uri(path: PurePath) -> str:
    """A URI that opens the database read-only.

    SQLite refuses a URI with a server in it (file://server/share/...: "invalid uri authority"),
    so a network path on Windows goes into the path part (file:////server/share/...).
    """
    posix = path.as_posix()  # C:/x, //server/share/x or /x
    return f"file://{quote(posix if posix.startswith('/') else '/' + posix, safe='/:')}?mode=ro"


def restart(argv: list[str]) -> NoReturn:
    """Run this Python again with argv, in place of this process.

    On Windows, exec starts a new process through CreateProcess (Microsoft's CRT docs) and this one
    ends, so the shell waiting for it would take the console back while the new one still runs:
    there the new one runs as a child, and its exit code is passed on.
    """
    command = [sys.executable, *argv]
    if sys.platform == "win32":
        sys.exit(subprocess.run(command, check=False).returncode)
    os.execv(sys.executable, command)


def _firefox_candidates() -> list[Path]:
    """Where an installed Firefox usually is, best first."""
    if sys.platform == "win32":
        return [*_registered_firefox(), *(
            Path(folder) / "Mozilla Firefox" / "firefox.exe"
            for folder in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")) if folder
        )]
    if sys.platform == "darwin":
        bundle = Path("Applications/Firefox.app/Contents/MacOS/firefox")
        return [Path("/") / bundle, Path.home() / bundle]
    return []


def firefox_executable() -> str | None:
    """The installed Firefox program, or None."""
    for path in _firefox_candidates():
        if path.is_file():
            return str(path)
    return shutil.which("firefox")


if sys.platform == "win32":
    import ctypes
    import msvcrt
    import winreg
    from ctypes import wintypes

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _create_file = _kernel32.CreateFileW
    _create_file.argtypes = (
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD,
        wintypes.HANDLE,
    )
    _create_file.restype = wintypes.HANDLE
    _GENERIC_READ_WRITE = 0x80000000 | 0x40000000
    _OPEN_EXISTING, _OPEN_ALWAYS = 3, 4
    _close_handle = _kernel32.CloseHandle
    _close_handle.argtypes = (wintypes.HANDLE,)
    _INVALID_HANDLE = wintypes.HANDLE(-1).value
    _SHARING_VIOLATION = 32

    def _registered_firefox() -> list[Path]:
        """The path the Firefox installer writes under App Paths (browser/installer/windows/nsis/installer.nsi)."""
        found = []
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                found.append(Path(winreg.QueryValue(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\firefox.exe")))
            except OSError:
                continue
        return found

    def lock_alone(path: Path, create: bool = False) -> int | None:
        """Open the file with no sharing, as Firefox opens parent.lock; None while another process has it open.

        Returns a descriptor; closing it lets go.
        """
        handle = _create_file(str(path), _GENERIC_READ_WRITE, 0, None, _OPEN_ALWAYS if create else _OPEN_EXISTING, 0, None)
        if handle is None or handle == _INVALID_HANDLE:
            error = ctypes.get_last_error()
            if error == _SHARING_VIOLATION:
                return None
            raise OSError(0, ctypes.FormatError(error), str(path), error)  # winerror picks the subclass
        try:
            return msvcrt.open_osfhandle(handle, os.O_RDWR)
        except BaseException:
            _close_handle(handle)
            raise

    @contextmanager
    def exclusive(path: Path) -> Generator[None]:
        """Hold the file against every other holder, in this process too; wait while another has it."""
        while (fd := lock_alone(path, create=True)) is None:
            time.sleep(0.05)
        try:
            yield
        finally:
            os.close(fd)

else:
    import fcntl

    def lock_alone(path: Path, create: bool = False) -> int | None:
        """Take an fcntl write lock, as Firefox does on .parentlock; None while another process holds it.

        Returns a descriptor; closing it lets go. A POSIX lock never conflicts inside one process,
        and closing any descriptor of the file drops it.
        """
        fd = os.open(path, os.O_RDWR | (os.O_CREAT if create else 0), 0o644)
        try:
            fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(fd)
            return None
        return fd

    @contextmanager
    def exclusive(path: Path) -> Generator[None]:
        """Hold the file against every other holder, in this process too; wait while another has it."""
        with open(path, "w") as file:
            fcntl.flock(file, fcntl.LOCK_EX)
            yield
