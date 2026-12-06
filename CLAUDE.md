# Bookmark Doctor – agent notes

- Tests: `uv run python -m pytest`. Firefox itself judges the write path:
  `uv run python scripts/firefox_oracle.py --profile <name>` (needs the Flatpak Firefox; touches
  only a throwaway copy of places.sqlite).
- `uv run ruff check` and `uv run ty check` stay clean (both at zero since 2026-12-06). Silence a
  finding only with a `noqa` or `ty: ignore` that names the rule and gives the reason.
- The parent directory holds an unrelated uv workspace (`../pyproject.toml`). `uv init` here
  adds this project to its `members` and writes `../uv.lock`; this project keeps its own
  `uv.lock`. Never run `uv init` in this tree, and if `../pyproject.toml` lists
  `bookmark-doctor` in `members`, remove it and run `uv lock` in `..` (2026-12-05, Claude).
- Never touch the user's real places.sqlite in tests or experiments. Read through
  `places.snapshot()`; write only to copies.
- Status of the work: `STATUS.md`.
- Branches: work on `testing`, merge into `main` only by pull request (Mad, 2026-12-06). GitHub
  enforces it: `main` requires a pull request (also for admins) and refuses force pushes and
  deletion.
- The repository is public. Test data and docs use neutral examples only (`example.com`,
  profile `work`), never URLs, titles or hosts from a real places.sqlite (Mad, 2026-12-06).
