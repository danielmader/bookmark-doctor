"""User settings shared by all profiles: language and whitelists, kept in a JSON file."""

import json
import os
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from bookmark_doctor.i18n import LANGUAGES, t
from bookmark_doctor.tracking import tracker_params


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").removeprefix("www.")


def _within(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


@dataclass
class Settings:
    language: str | None = None
    allowed_params: dict[str, list[str]] = field(default_factory=dict)  # domain → parameters that are no trackers
    skip_domains: list[str] = field(default_factory=list)  # never checked, shown as ignored

    def skips(self, url: str) -> bool:
        host = host_of(url)
        return any(_within(host, d.lower()) for d in self.skip_domains)

    def allowed_params_for(self, url: str) -> set[str]:
        host = host_of(url)
        return {p.lower() for d, params in self.allowed_params.items() if _within(host, d.lower()) for p in params}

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
        self.skip_domains = [d for d in self.skip_domains if not _within(host, d.lower())]


def path() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "bookmark-doctor" / "settings.json"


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


def load() -> Settings:
    try:
        return _parse(json.loads(path().read_text(encoding="utf-8")))
    except FileNotFoundError:
        return Settings()
    except (ValueError, TypeError) as exc:
        print(t("err.settings", path=path(), error=exc), file=sys.stderr)
        return Settings()


def save(s: Settings) -> None:
    target = path()
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        json.loads(target.read_text(encoding="utf-8"))
    except FileNotFoundError:
        pass
    except ValueError:  # unreadable by us, maybe still worth something to the user
        target.with_suffix(".json.bak").write_bytes(target.read_bytes())
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(s), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(target)
