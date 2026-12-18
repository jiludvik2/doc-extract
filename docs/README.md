# Documentation & Artifact Conventions

This directory follows **Preflight** (`define-change`, `design-solution`) conventions alongside repository-local Delivery evidence folders (`docs/research/`, `docs/verification/`). See [../README.md](../README.md) for package overview and [../AGENTS.md](../AGENTS.md) for repository engineering policy.

## Governing vs. Non-Governing Documents

Every artifact under `docs/` falls into one of two distinct classes:

- **Governing documents** establish approved requirements, domain meaning, architectural choices, designs, or roadmaps.
  - Lifecycle states: `proposed`, `accepted`, or `superseded` (`proposed`, `rejected`, or `incorporated` for retained `design-amendment` records).
  - Require YAML front matter validated with Preflight's external `check_artifact.py` helper (from the installed Preflight skill checkout, e.g. with `--cross-check --repo-root .`).
  - Accepted governing documents retain immutable baselines: substantive changes use either an adjacent non-governing `<stem>.draft.md` proposal (`status: proposed`, `based_on_revision`, and an immutable commit SHA `based_on_ref`), a retained `design-amendment` record, or a superseding ADR.
- **Non-governing records** include this index, as-built descriptions, domain overviews/glossaries/supporting records, supporting probes/benchmarks, research notes, verification evidence, and temporary `<stem>.draft.md` proposals.
  - No YAML front matter is required (and non-governing `docs/domain/` files must omit front-matter `type`).
  - Reviewing accuracy of an as-built description or verification run never promotes it into a governing constraint.

## Directory Layout, File Naming, and Identities

| Folder | Content | Filename pattern | Governing front-matter `type` & ID |
| --- | --- | --- | --- |
| `docs/requirements/` | Durable requirements briefs | `requirements-NNN-<concern>.md` | `type: requirements`, `id: REQUIREMENTS-NNN` |
| `docs/domain/` | Domain overview/glossary (non-governing), governing domain models/workflows, and supporting domain records (non-governing) | Governing: `models/<concern>.md`, `workflows/<business-process>.md`; Non-governing: `README.md`, `glossary.md`, `supporting/<record-type>-<scope>.md` | `type: domain-model` / `type: domain-workflow` (stable repo-relative path; no numeric ID; non-governing files have no `type`) |
| `docs/architecture/` | Architecture overviews and component maps | `architecture-NNN[-<scope>].md` | `type: architecture`, `id: ARCH-NNN` |
| `docs/decisions/` | Immutable Architectural Decision Records (ADRs) | `adr-NNN-<decision-scope>.md` | `type: adr`, `id: ADR-NNN` (no `revision` field) |
| `docs/decision-support/` | Supporting probes, fixture comparisons, and decision evidence | `adr-NNN-<description>.<ext>` | Non-governing (no front matter) |
| `docs/designs/` | Technical designs and retained design amendments | `design-NNN-<concern>.md`, `design-NNN-zNNN-amendment-<slug>.md` | `type: design` (`id: DESIGN-NNN`), `type: design-amendment` (`id: DESIGN-NNN-AMENDMENT-NNN`, `design_id: DESIGN-NNN`, `affected_scopes`) |
| `docs/roadmaps/` | Outcome roadmaps | `roadmap-NNN-<scope>.md` | `type: roadmap`, `id: ROADMAP-NNN` |
| `docs/guides/` | Operational consumer guides and migration cookbooks | `<kebab-case-topic>.md` | Non-governing (no front matter) |
| docs/apis/ *(on demand)* | Wire / schema API contract families (create only if added) | `api-NNN-<api-name>/api-contract.md` (alongside wire specs) | `type: api-contract`, `id: API-NNN` (`contract_paths`) |
| `docs/research/` | Repo-local exploratory analyses and external benchmark summaries | `<kebab-case-topic>.md` | Non-governing (no front matter) |
| `docs/verification/` | Repo-local verification records, corpus parity runs, and fidelity test reports | `<kebab-case-record>.md` | Non-governing (no front matter) |

## Naming & Hygiene Rules

- Use **lowercase kebab-case** concern slugs for all files under `docs/` (except `README.md`).
- Omit dates, status labels, revision numbers, and chosen implementation solutions from governing filenames so cross-references stay stable across revisions.
- Allocate the next unused numeric ID (`NNN`) per namespace (checking both `docs/decisions/` and `docs/decision-support/` for `ADR-NNN`).
- Create only the artifacts a change genuinely needs; never commit empty `.md` placeholder files (`.gitkeep` markers keep empty directories tracked until real artifacts arrive).
- Keep active `deliver-outcome` session checkpoints in `checkpoint.py` (`resume.md`), State 0 spikes/prototypes in gitignored `.scratch/`, local Preflight model overrides in `.preflight/`, and audit reports in `.audit/` rather than tracked `docs/`.
- Store small, sanitized test fixtures used by deterministic unit and fidelity tests in `tests/fixtures/`.
