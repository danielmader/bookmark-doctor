import asyncio
from pathlib import Path

import pytest

from bookmark_doctor import settings
from bookmark_doctor.profiles import Profile
from bookmark_doctor.tui import BookmarkDoctor


@pytest.fixture
def profile(db, places_path: Path, monkeypatch) -> Profile:
    monkeypatch.setenv("XDG_DATA_HOME", str(places_path.parent / "data"))
    db.bookmark("https://example.com/a", "Beispiel", tags=("x",))
    db.bookmark("https://example.com/b?utm_source=mail", "Mit Tracker")
    db.conn.close()
    return Profile("test", places_path.parent)


def drive(app: BookmarkDoctor, keys: list[str], size: tuple[int, int] = (80, 24)):
    async def go():
        async with app.run_test(size=size) as pilot:
            await pilot.pause()
            await pilot.press(*keys)
            await pilot.pause()
        return app.return_value

    return asyncio.run(go())


def test_language_key_saves_the_switch_and_restarts_where_we_were(profile: Profile) -> None:
    result = drive(BookmarkDoctor(profile, "all"), ["L"])
    assert settings.load().language == "de"
    assert result == ["-p", str(profile.path), "tui", "--category", "all"]
