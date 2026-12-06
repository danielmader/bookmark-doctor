# Bookmark Doctor – agent notes

- Tests: `uv run python -m pytest`. Firefox itself judges the write path:
  `uv run python scripts/firefox_oracle.py --profile <name>` (needs the Flatpak Firefox; touches
  only a throwaway copy of places.sqlite).
- The parent directory holds an unrelated uv workspace (`../pyproject.toml`). `uv init` here
  adds this project to its `members` and writes `../uv.lock`; this project keeps its own
  `uv.lock`. Never run `uv init` in this tree, and if `../pyproject.toml` lists
  `bookmark-doctor` in `members`, remove it and run `uv lock` in `..` (2026-12-05, Claude).
- Never touch the user's real places.sqlite in tests or experiments. Read through
  `places.snapshot()`; write only to copies.
- Status of the work: `STATUS.md`.
- Branches: work on `testing`, merge into `main` only by pull request (Mad, 2026-12-06). GitHub
  cannot enforce this here: branch protection and rulesets need GitHub Pro for a private repo
  (API answered 403), so never push to `main` directly.
