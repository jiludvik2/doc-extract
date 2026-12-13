---
type: adr
id: ADR-003
status: accepted
accepted_on: "2026-12-13"
acceptance_ref: "PR #5 (commit d8e9c9ae1acd0b55d1bedb758242538d588ced24) and explicit user approval on 2026-12-13"
---

# ADR-003: Boilerplate-scoped HTML contact obfuscation policy

## Context

Static HTML filings (especially UK FCA National Storage Mechanism Regulatory News Service announcements) frequently embed Cloudflare `data-cfemail` email obfuscation spans inside regulatory distribution disclaimers and footer chrome alongside documents where obfuscated body contact details cannot be lost silently. Direct DOM inspection of the `5` mismatched NSM RNS HTML filings (`RW-04-05`, `RW-04-08`, `RW-04-09`, `RW-04-13`, and `RW-04-14`) established that those RNS `data-cfemail` links (`rns@lseg.com`) sit inside standalone trailing `<body> > div` disclaimer blocks rather than semantic `<footer>` landmarks.

Earlier benchmarks across all `41` `TD-2-HTML` cases established an exact split between two uniform behaviors:

- Emitting `obfuscated_contact` `CoverageGap` and `partial` on every `data-cfemail` element passes substantive body-contact case `TF-68` (`71/72` checks before fixing `RW-04-06`), yet downgrades all `5` intact NSM RNS filings from `usable` to `partial` solely over footer distribution boilerplate.
- Decoding every `data-cfemail` span globally lifts `TD-2-HTML` outcomes from `36/41` to `40/41` (`39/41` passed cases), yet suppresses `TF-68`'s required `obfuscated_contact` `CoverageGap`, causing a check regression (`70/72`).

## Requirements

- **Governing obligations (`REQUIREMENTS-001`):** `REQ-001-010` (static HTML classification of substantive body prose versus boilerplate chrome and context-scoped handling of obfuscated contacts), `REQ-001-012` (accurate `CoverageGap` and `partial` discipline without synthetic `"[email protected]"` placeholder strings), `REQ-001-013` (computed provenance isolation inside `DocumentMetadata`), and `OPD-5`.
- **Behavioral boundary (`SC-36`):** Obfuscated contacts in substantive document body content must preserve explicit `obfuscated_contact` omission diagnostics, whereas non-substantive distribution or footer chrome boilerplate must not falsely mark intact financial filings as `partial`.

## Alternatives

| Option | Behavior on Boilerplate Chrome and Disclaimers (`RW-04-05`, `08`, `09`, `13`, `14`) | Behavior on Substantive Body Contacts (`TF-68`) | Impact on `TD-2-HTML` (`41` Cases) | Reasons Excluded or Selected |
|---|---|---|---|---|
| **Boilerplate-scoped deterministic decoding (`ADR-003`, Selected)** | Deterministically XOR-decodes valid `data-cfemail` spans inside semantic chrome landmarks or standalone regulatory distribution attribution disclaimers, records decode provenance in computed `DocumentMetadata`, and preserves `usable` outcome | Keeps substantive body `data-cfemail` spans undecoded without synthetic `"[email protected]"`, emits `obfuscated_contact` `CoverageGap`, and sets outcome `partial` | Resolves all `5` RNS outcome mismatches (`36/41` to `41/41` target alongside the `RW-04-06` fix) while keeping `TF-68` passing (`72/72` check target) | Balances real-world NSM usability with strict omission reporting for substantive content gaps. |
| **Strict omission-only everywhere** | Emits `obfuscated_contact` `CoverageGap` and marks every filing carrying disclaimer `rns@lseg.com` as `partial` | Emits `obfuscated_contact` `CoverageGap` and marks `partial` | Measured `35/41` pass (`36/41` outcomes, `71/72` checks) | Unnecessarily downgrades valid intact NSM RNS filings to `partial` over distribution attribution boilerplate. |
| **Global decoding everywhere** | Decodes `rns@lseg.com` with `usable` outcome | Decodes `TF-68` contact silently and omits `obfuscated_contact` gap | Measured `39/41` pass (`40/41` outcomes, `70/72` checks) | Fails `TF-68` (`REQ-001-010` and `REQ-001-012`) by erasing omission visibility when substantive prose contact information is obfuscated. |

## Decision

1. **Result authority for `OPD-5`:** Govern Cloudflare `data-cfemail` handling by structural container role (boilerplate chrome and regulatory attribution blocks versus substantive body prose) rather than one global rule:
   - **Substantive body context:** Inside main announcement or article body prose, tables, and financial statements, keep obfuscated contact spans undecoded, emit zero synthetic `"[email protected]"` placeholder strings or malformed surrogates, record an `obfuscated_contact` `CoverageGap`, and classify outcome conservatively (`partial` under Normative Table 2).
   - **Boilerplate chrome and distribution-disclaimer context:** Authorize deterministic offline XOR decoding of valid `data-cfemail` hex payloads across two explicit boilerplate classes: (a) semantic site-chrome landmarks (`<footer>`, `<nav>`, `<aside>`) and (b) standalone regulatory news-provider distribution attribution blocks separate from main announcement tables and substantive prose (such as unclassed trailing `<body> > div` RNS distribution disclaimers carrying `rns@lseg.com`). Emit the decoded address in text, record computed decode provenance in `DocumentMetadata`, and do not emit `obfuscated_contact` or downgrade outcome to `partial`.
   - **Fail-safe boundary:** When container classification is ambiguous (uncertain whether a node belongs to substantive content or boilerplate distribution chrome) or when a `data-cfemail` hex payload is malformed or fails strict UTF-8 decoding, fail safe to substantive body omission (`obfuscated_contact` `CoverageGap` and `partial` outcome).
2. **Deferred design mechanics:** Concrete DOM classification predicates (chrome tags, URL or attribution disclaimer signatures, and adjacency boundaries separating trailing disclaimers from announcement bodies) and computed metadata provenance field names belong in downstream technical design.

## Justification

Inspecting raw DOMs across all `6` Cloudflare `data-cfemail` cases in `TD-2-HTML` established why pure landmark tag matching alone is insufficient: all `5` FCA NSM RNS announcements place `/cdn-cgi/l/email-protection` `rns@lseg.com` links inside trailing unclassed `html > body > div > div` distribution disclaimers containing standardized RNS attribution prose without `<footer>` or `<nav>` tags, whereas `TF-68` places `<a class="__cf_email__" data-cfemail="...">` inside a body paragraph adjacent to financial figures. Explicitly admitting both semantic chrome containers and standalone regulatory distribution attribution disclaimers inside `ADR-003`, backed by fail-safe fallback when classification or hex decoding is ambiguous, eliminates all `5` false `partial` classifications in `RW-04` (`242.63ms` vs `235.61ms` baseline median on `14.4 MB` `RW-04-10`) without weakening `TF-68`.

## Consequences

- **Benefits:** Enables `usable` classification on intact real-world NSM RNS filings regardless of whether providers wrap disclaimers in `<footer>` or plain `<div>` containers, preserves `obfuscated_contact` detection on `TF-68` (`SC-36`), and raises achievable `TD-2-HTML` accuracy from `35/41` to `41/41` alongside the `RW-04-06` test fix.
- **Costs and risks:** Over-broad disclaimer matching could misclassify substantive issuer contact blocks as boilerplate, so downstream technical design must constrain distribution-disclaimer predicates narrowly and preserve the fail-safe `partial` branch.
- **Upstream alignment:** Aligns proposed `REQUIREMENTS-001` (`REQ-001-010`, `AC-08`, and `OPD-5`) and `SC-36` with context-scoped boilerplate decoding versus substantive body omission reporting.

## Verification

1. Before design acceptance: confirm [REQUIREMENTS-001](../requirements/requirements-001-document-extraction.md) (`REQ-001-010`, `AC-08`, `OPD-5`) and [extraction-test-scenarios.md](../verification/extraction-test-scenarios.md) (`SC-36`) align consistently on boilerplate decoding (covering both chrome landmarks and standalone regulatory distribution disclaimers) versus substantive body omission reporting.
2. During implementation and before release: verify offline behavior across all `41` `TD-2-HTML` cases plus malformed-hex and ambiguous-container tests, confirming `TF-68` emits `obfuscated_contact` (`partial`), `RW-04-05`, `RW-04-08`, `RW-04-09`, `RW-04-13`, and `RW-04-14` resolve as `usable` with computed decode provenance on `rns@lseg.com`, synthetic `"[email protected]"` strings never appear, ambiguous or malformed payloads degrade safely to `obfuscated_contact`, and repeat runs stay byte-identical.

## References

- [REQUIREMENTS-001: Shared Single-Document Extraction](../requirements/requirements-001-document-extraction.md) (`REQ-001-010`, `REQ-001-012`, `REQ-001-013`, `OPD-5`)
- [ADR-003 Supporting Evidence: HTML Contact Obfuscation and RW-04-06 DOM Analysis](../decision-support/adr-003-html-contact-obfuscation-analysis.md)
- [Extraction Behavioral Test Scenarios](../verification/extraction-test-scenarios.md) (`SC-36`)
- [Evaluation Suite Specification](../verification/evaluation-suite.md) (`TD-2-HTML`)
