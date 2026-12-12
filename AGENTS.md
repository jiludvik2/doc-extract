# Repository guidance (`doc-extract`)

Universal Git and PR rules (single checkout, no worktrees, implementation authorizes commits/push/ready PR, never merge without explicit permission, stateless `git-delivery` gates) live in user-level `AGENTS.md`. This file adds repository-specific rules only.

## Scope and standards

- **Standards profile:** `Production` ([profiles.md#production](https://github.com/jiludvik2/engineering-standards/blob/44da31d266f3c05591f7c562988188193/audit-codebase/references/profiles.md#production), pinned to `jiludvik2/engineering-standards@44da31d266f3c05591f7c562988188193`), with zero recorded exceptions.
- **Scope:** `src/doc_extract/`, `tests/`, `docs/`, CI, and packaging metadata (`pyproject.toml`, `uv.lock`). Format extraction only: hardened file/ZIP/XML I/O, sniffing/charset decoding, DOCX/XLSX/HTML/PDF extractors, provenance/omission contracts, and the thin `doc-extract` CLI (no domain semantics, network acquisition/scrapers, or storage layers).

## Preflight & Delivery artifacts

- Follow [docs/README.md](docs/README.md) for `define-change`, `design-solution`, and `deliver-outcome` artifact locations, naming, and lifecycle rules.
- Keep State 0 spikes in gitignored `.scratch/`, local Preflight config in `.preflight/`, and audit outputs in `.audit/` (`SETUP-R13`). Verify zero tracked gitignored files with `git ls-files -ci --exclude-standard`, and keep hardcoded local user-home paths out of source control.

## Required local checks and delivery gates

Run all of the following before committing or pushing:

```sh
uv sync --locked
uv run --locked pytest -ra
uv run --locked mypy
uv run --locked ruff check .
uv run --locked ruff format --check .
git ls-files -ci --exclude-standard
repo-hygiene . --strict
```

Use stateless `git-delivery` (`preflight`, `ci-ready`, `merge-check`, and `cleanup --apply` after authorized merges) for branch and PR delivery gates. The `CI` workflow ([.github/workflows/ci.yml](.github/workflows/ci.yml), job `checks`) is blocking on pull requests and pushes to `main`.
