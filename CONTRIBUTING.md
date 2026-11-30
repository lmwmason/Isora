# Contributing

- Tests: `pytest` (offline by default; `-m network` for tests needing PyPI).
- Checks that must pass: `ruff check .`, `ruff format --check .`, `mypy`.
- Keep runtime dependencies minimal (currently `packaging`, and `tomli` on Python 3.10).
- Never claim a result you did not measure; add a test for every behaviour change.
- Conventional Commits (`feat:`, `fix:`, `docs:`, `test:`, `perf:`, `chore:`).
