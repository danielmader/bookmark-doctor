# Bookmark Doctor – agent notes

- Tests: `uv run python -m pytest`. Firefox itself judges the write path:
  `uv run python scripts/firefox_oracle.py --profile <name>` (needs the Flatpak Firefox; touches
  only a throwaway copy of places.sqlite).
- `../pyproject.toml` is an unrelated uv workspace. `uv init` here adds this project to
  its `members` and writes `../uv.lock`; this project keeps its own `uv.lock`. Never run
  `uv init` in this tree, and if `members` lists `bookmark-doctor`, remove it and run `uv lock`
  in `..` (2026-12-05, Claude).
- Never touch the user's real places.sqlite in tests or experiments. Read through
  `places.snapshot()`; write only to copies.
- Status of the work: `STATUS.md`.
