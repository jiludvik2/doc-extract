# Repository guidance (`doc-extract`)

Universal Git and PR rules (single checkout, no worktrees, implementation authorizes commits/push/ready PR, never merge without explicit permission, stateless `git-delivery` gates) live in user-level `AGENTS.md`. This file adds repository-specific rules only.

## Scope and standards

- **Standards profile:** `Production` ([profiles.md#production](https://github.com/jiludvik2/engineering-standards/blob/44da31d266f3c05591f7c5629886f03988188193/audit-codebase/references/profiles.md#production), pinned to `jiludvik2/engineering-standards@44da31d266f3c05591f7c5629886f03988188193`), subject to the temporary bootstrap transitions recorded below.
- **Transition exceptions (remaining CI and branch-protection work before tagging `v0.1.0`):**
  - `SETUP-R04`: `.security/betterleaks/` baseline config/wrapper and local secret-scan invocation are not yet added; CI currently runs pinned `betterleaks` `1.10.1` directly without `.security/betterleaks/`.
  - `SETUP-R10`: `deslop-please` architectural lint is not yet wired into `.github/workflows/ci.yml`.
  - `SETUP-R11` / `VERIFY-R07`: `repo-hygiene` strict and PR diff checks run locally during review and are not yet wired into `.github/workflows/ci.yml`.
  - `VERIFY-R11`: Remote branch protection / ruleset enforcement on public `main` is not yet configured; currently mitigated by blocking PR CI (`checks`) plus local `git-delivery` `ci-ready` and `merge-check` gates.
- **Scope:** `src/doc_extract/`, `tests/`, `docs/`, CI, and packaging metadata (`pyproject.toml`, `uv.lock`). Format extraction only: opt-in `_security` (`fs`, `zip`, `xml`, `error`) helpers, composable stdlib intake (`unwrap`, `sniff`), eight independent peer format modules (`pdf`, `html`, `docx`, `xlsx`, `pptx`, `xml`, `zip`, `text`) with zero cross-imports or shared domain types, provenance/omission contracts, and the thin lazy-importing `doc-extract` CLI (no domain semantics, visual triage OCR/VLM pipelines, network acquisition/scrapers, or storage layers).

## Preflight & Delivery artifacts

- Follow [docs/README.md](docs/README.md) for `define-change`, `design-solution`, and `deliver-outcome` artifact locations, naming, and lifecycle rules.
- Keep State 0 spikes in gitignored `.scratch/`, local Preflight config in `.preflight/`, and audit outputs in `.audit/` (`SETUP-R13`). Verify zero tracked gitignored files with `git ls-files -ci --exclude-standard`, and keep hardcoded local user-home paths out of source control.

## Required local checks and delivery gates

**Prerequisites:** `Python >=3.11` and `uv`, plus external user-installed CLIs `repo-hygiene` and `git-delivery` on `PATH` (and Preflight's external `check_artifact.py` script from the Preflight skill checkout when validating governing documents under `docs/`).

Run all of the following from the repository root before committing or pushing:

```sh
uv sync --locked
uv run --locked pytest -ra
uv run --locked mypy
uv run --locked ruff check .
uv run --locked ruff format --check .
git ls-files -ci --exclude-standard
deslop-please doc_extract --lang python --json
repo-hygiene . --strict
```

Use stateless `git-delivery` (`preflight`, `ci-ready`, `merge-check`, and `cleanup --apply` after authorized merges) for branch and PR delivery gates. The `CI` workflow ([.github/workflows/ci.yml](.github/workflows/ci.yml), job `checks`) is blocking on pull requests and pushes to `main`.
