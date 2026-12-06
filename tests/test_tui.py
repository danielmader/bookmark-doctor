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


def test_sidebar_shows_groups_and_counts(profile: Profile) -> None:
    async def go():
        app = BookmarkDoctor(profile)
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            options = app.query_one("#categories")
            return [str(options.get_option_at_index(i).prompt) for i in range(options.option_count)]

    prompts = asyncio.run(go())
    assert prompts[0] == "[b]work[/b]"
    assert "all (2)" in prompts and "unchecked (2)" in prompts and "[b]link status[/b]" in prompts
