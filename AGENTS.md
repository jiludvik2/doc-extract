# Repository guidance (`doc-extract`)

Universal Git and PR rules (single checkout, no worktrees, implementation authorizes commits/push/ready PR, never merge without explicit permission, stateless `git-delivery` gates) live in user-level `AGENTS.md`. This file adds repository-specific rules only.

## Scope and standards

- **Standards profile:** `Production` (Python >=3.11, managed with `uv` and `hatchling`, strict `mypy` and `ruff`).
- **Scope boundary:** Generic, deterministic format extraction only (hardened file/ZIP/XML I/O, sniffing/charset decoding, DOCX/XLSX/HTML/PDF extractors, provenance/omission contracts, and the thin `doc-extract` CLI). Keep domain semantics, network acquisition/scrapers, and database or blob persistence out of this repository.

## Required local checks and CI

Run all of the following before committing or pushing:

```sh
uv sync --locked
uv run --locked pytest -ra
uv run --locked mypy
uv run --locked ruff check .
uv run --locked ruff format --check .
```

The `CI` workflow (`.github/workflows/ci.yml`, job `checks`) runs on pull requests and pushes to `main`.
