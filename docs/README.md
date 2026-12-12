# Documentation & Artifact Conventions

This directory follows the **Preflight** (`define-change`, `design-solution`) and **Delivery** (`deliver-outcome`) conventions. See [../README.md](../README.md) for package overview and [../AGENTS.md](../AGENTS.md) for repository engineering policy.

## Governing vs. Non-Governing Documents

Every artifact under `docs/` falls into one of two distinct classes:

- **Governing documents** establish approved requirements, domain meaning, architectural choices, designs, or roadmaps.
  - Lifecycle states: `proposed`, `accepted`, or `superseded` (`proposed`, `rejected`, or `incorporated` for retained design amendments).
  - Require YAML front matter validated with Preflight's `check_artifact.py` (including `--cross-check --repo-root .`).
  - Accepted governing documents retain immutable baselines: substantive changes use a `proposed` revision draft (`<stem>.draft.md` with `based_on_revision` and an immutable commit SHA `based_on_ref`) or a superseding ADR.
- **Non-governing records** include this index, as-built descriptions, supporting probes/benchmarks, research notes, and verification evidence.
  - No YAML front matter is required.
  - Reviewing accuracy of an as-built description or verification run never promotes it into a governing constraint.

## Directory Layout, File Naming, and Identities

| Folder | Content | Filename pattern | Front-matter `type` & ID |
| --- | --- | --- | --- |
| `docs/requirements/` | Durable requirements briefs | `requirements-NNN-<concern>.md` | `type: requirements`, `id: REQUIREMENTS-NNN` |
| `docs/domain/` | Domain overview, glossary, models, and supporting domain records | `README.md`, `glossary.md`, `models/<concern>.md` (plus `workflows/<business-process>.md` and `supporting/<record-type>-<scope>.md` when needed) | `type: domain-model` / `type: domain-workflow` (stable repo-relative path; no numeric ID) |
| `docs/architecture/` | Architecture overviews and component maps | `architecture-NNN[-<scope>].md` | `type: architecture`, `id: ARCH-NNN` |
| `docs/decisions/` | Immutable Architectural Decision Records (ADRs) | `adr-NNN-<decision-scope>.md` | `type: adr`, `id: ADR-NNN` (no `revision` field) |
| `docs/decision-support/` | Supporting probes, fixture comparisons, and decision evidence | `adr-NNN-<description>.<ext>` | Non-governing (no front matter) |
| `docs/designs/` | Technical designs and retained design amendments | `design-NNN-<concern>.md`, `design-NNN-zNNN-amendment-<slug>.md` | `type: design` (`id: DESIGN-NNN`), `type: design-amendment` (`id: DESIGN-NNN-AMENDMENT-NNN`) |
| `docs/roadmaps/` | Outcome roadmaps | `roadmap-NNN-<scope>.md` | `type: roadmap`, `id: ROADMAP-NNN` |
| `docs/apis/` *(on demand)* | Wire / schema API contract families (create only if added) | `api-NNN-<api-name>/` | `type: api-contract`, `id: API-NNN` (`contract_paths`) |
| `docs/research/` | Exploratory analyses and external benchmark summaries | `<kebab-case-topic>.md` | Non-governing (no front matter) |
| `docs/verification/` | Verification records, corpus parity runs, and fidelity test reports | `<kebab-case-record>.md` | Non-governing (no front matter) |

## Naming & Hygiene Rules

- Use **lowercase kebab-case** concern slugs for all files (except `README.md` and `tests/fixtures/`).
- Omit dates, status labels, revision numbers, and chosen implementation solutions from governing filenames so cross-references stay stable across revisions.
- Allocate the next unused numeric ID (`NNN`) per namespace (checking both `docs/decisions/` and `docs/decision-support/` for `ADR-NNN`).
- Create only the artifacts a change genuinely needs; never commit empty `.md` placeholder files (`.gitkeep` markers keep empty directories tracked until real artifacts arrive).
- Keep ephemeral State 0 spikes/prototypes, local Preflight model overrides, and audit reports out of `docs/` in gitignored `.scratch/`, `.preflight/`, and `.audit/` directories.
- Store small, sanitized test fixtures used by deterministic unit and fidelity tests in `tests/fixtures/`.
