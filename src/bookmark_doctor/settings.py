"""User settings shared by all profiles: language and whitelists, kept in a JSON file."""

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from bookmark_doctor import system
from bookmark_doctor.i18n import LANGUAGES, Msg, msg
from bookmark_doctor.tracking import tracker_params
from bookmark_doctor.urls import host_of, within


@dataclass
class Settings:
    language: str | None = None
    allowed_params: dict[str, list[str]] = field(default_factory=dict)  # domain → parameters that are no trackers
    skip_domains: list[str] = field(default_factory=list)  # never checked, shown as ignored

    def skips(self, url: str) -> bool:
        host = host_of(url)
        return any(within(host, d.lower()) for d in self.skip_domains)

    def allowed_params_for(self, url: str) -> set[str]:
        host = host_of(url)
        return {p.lower() for d, params in self.allowed_params.items() if within(host, d.lower()) for p in params}

    def allow_params(self, url: str) -> None:
        """Stop counting the tracking parameters of this URL as trackers on its host."""
        host, new = host_of(url), list(dict.fromkeys(tracker_params(url, self.allowed_params_for(url))))
        if host and new:
            self.allowed_params.setdefault(host, []).extend(new)

    def skip(self, url: str) -> None:
        if host_of(url) and not self.skips(url):
            self.skip_domains.append(host_of(url))

    def unskip(self, url: str) -> None:
        host = host_of(url)
        self.skip_domains = [d for d in self.skip_domains if not within(host, d.lower())]


def path() -> Path:
    return system.config_dir() / "settings.json"


def _strings(value: object) -> list[str]:
    return [v for v in value if isinstance(v, str) and v] if isinstance(value, list) else []


def _parse(data: object) -> Settings:
    """Keep what has the right type; a hand edit gone wrong costs that entry, not the file."""
    if not isinstance(data, dict):
        raise TypeError("not a JSON object")
    language = data.get("language")
    allowed = data.get("allowed_params")
    return Settings(
        language=language if language in LANGUAGES else None,
        allowed_params={
            d: _strings(p) for d, p in allowed.items() if d and _strings(p)
        } if isinstance(allowed, dict) else {},
        skip_domains=_strings(data.get("skip_domains")),
    )


def _read() -> tuple[Settings, Msg | None]:
    try:
        return _parse(json.loads(path().read_text(encoding="utf-8"))), None
    except FileNotFoundError:
        return Settings(), None
    except (OSError, ValueError, TypeError) as exc:
        return Settings(), msg("err.settings", path=path(), error=exc)


def load() -> Settings:
    return _read()[0]


def problem() -> Msg | None:
    """Why the file cannot be read; load() then gives the defaults, and save() copies it to .bak first."""
    return _read()[1]


def save(s: Settings) -> None:
    """Write the settings; raises OSError, and keeps the file as it is, when it cannot be written or copied."""
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    if problem() is not None:  # unreadable by us, maybe still worth something to the user
        target.with_suffix(".json.bak").write_bytes(target.read_bytes())
    tmp = target.with_suffix(".tmp")
    try:
        tmp.write_text(json.dumps(asdict(s), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        tmp.replace(target)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise
