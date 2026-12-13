---
type: adr
id: ADR-004
status: accepted
accepted_on: "2026-12-13"
acceptance_ref: "PR #6 (commit a246f63063eae231e7ecca500b6a68f39bce0f1b) and explicit user approval on 2026-12-13"
---

# ADR-004: PDF visual-omission triage exclusion policy

## Context

Under the core digital PDF stack selected in [ADR-001](adr-001-pdf-extraction-stack.md) (`pypdfium2` + `pypdf` with `cryptography`), all `114/114` `TD-1-PDF` content, security, `/StrikeOut`, `/CropBox`, and gap checks pass (`100%`), while `14` of `55` PDFs yield `partial` outcomes rather than `usable` due to inline or page-level raster flags. Visual inspection across all `223` pre-triage flagged pages (`20` documents) established that those `14` cases split cleanly into two distinct classes:

- **`12` documents genuinely omit unextracted rasterized content:** e.g., `RW-02-03` `p.10` (two rasterized SOFR formulas), `RW-02-02` `p.5` (`89` micro-tiled signature images), and `RW-03-02`, `RW-03-07`, `RW-03-10`, `RW-01-04`, and `RW-01-09` (chart, infographic, or cover text embedded strictly as raster graphics). These `12` PDFs are legitimately `partial` under `REQ-001-012`.
- **`2` documents are decorative-image false positives (`RW-01-02`, `RW-01-08`):** inline portrait or photo rasters carry zero omitted substantive text. Even then, [Normative Table 2](../requirements/requirements-001-document-extraction.md#caller-pull-artifacts-diagnostics-outcomes-and-boundaries) specifies that `partial_with_gaps` still emits full primary document content under both `signal_external_needs` and `fail_on_unusable`, alongside explicit `PageRecord` and `CoverageGap` diagnostics.

Deciding whether `doc-extract` should relax `REQUIREMENTS-001` `Explicit Exclusion #3` to render PDF pages and run in-process OCR or layout-detection models solely for secondary decorative-raster triage—or preserve the exclusion and leave visual inspection to consumers—is evaluated independently here.

## Requirements

- **Governing obligations (`REQUIREMENTS-001`):** `Intended outcome` and `Explicit Exclusion #3` (network acquisition, script execution, page rendering, and OCR execution remain outside `doc-extract`), `REQ-001-001` (offline cross-platform byte-identical repeat determinism across identical inputs), `REQ-001-002` & `SC-05` (stream preflight without image pixel decompression), `REQ-001-012` (unconditional structural `omission` `CoverageGap`s for infrequent inline body rasters and `/StrikeOut` annotations, `suppression_summary` tile consolidation, conservative `needs_ocr` escalation, and zero synthetic placeholder body strings), `REQ-001-014` (zero network access, zero subprocesses, consumer boundary preservation), and Normative Table 2 (`partial_with_gaps` emits primary content).
- **Operational constraints:** Minimal `MIT`-compatible dependency footprint per [pyproject.toml](../../pyproject.toml), cross-platform behavior parity across Linux CI and macOS hosts, bounded memory, and zero hidden deployment failure modes.

## Alternatives

| Option | Behavior on Visual-Flagged PDFs (`TD-1-PDF`, `55` Cases) | Runtime & Memory Cost | Ecosystem, Parity & Requirement Impact | Reasons Selected or Excluded |
|---|---|---|---|---|
| **Exclude visual-omission triage — preserve pure digital structural reporting (Selected)** | `114/114` checks (`100%`), `41/55` outcomes, `55/55` deterministic; emits full primary content on `RW-01-02` and `RW-01-08` (`partial_with_gaps`) plus exact `PageRecord`/`CoverageGap` coordinates | `12.58s` `55x2` sweep (`433.22 MiB` sweep peak; `1.63s` / `121.84 MiB` on `RW-03-01` `494p`); `0` extra deps | Keeps `Explicit Exclusion #3`, `SC-05` non-decompression, and cross-OS byte parity (`REQ-001-001`) completely intact | Chosen boundary: no `REQUIREMENTS-001` caller obligation fails when `RW-01-02` and `RW-01-08` report `partial_with_gaps` while emitting full text. |
| **Single cross-platform layout triage (`docling-layout-heron` RT-DETR via `transformers` and `torch`, `Apache-2.0`)** | `114/114` checks, `42/55` outcomes (`+1` doc `RW-01-08`; still flags `RW-01-02` `p.8` around portraits) | `28.00s` sweep (`2.23x` digital core), `4.52s` on `RW-03-02` (`508p`), `1,276.33 MiB` sweep RSS (`2.95x` core) | Weakens `Exclusion #3`, pulls `torch` + `transformers`, requires pre-provisioned local weights (`ExtractionFailure` if missing), and still leaves `RW-01-02` `partial` | Excluded: excessive memory (`1.25 GiB`), heavy ML dependency/provisioning hazards, and broken `Exclusion #3` for `+1` non-text flip. |
| **Single platform-specific visual triage (`ocrmac` Apple Vision, `MIT`, macOS only; CPU alternative `RapidOCR` or CLI `tesseract`)** | `ocrmac`: `114/114` checks, `43/55` outcomes (clears `RW-01-02`, `RW-01-08`); `RapidOCR`: `41/55` outcomes (net `0` gain); `tesseract`: subprocess (`REQ-001-014` violation) | `ocrmac`: `27.97s` sweep with early-exit (`66.97s` unpruned), `658.41 MiB` RSS, `243.4ms` warm median across `24` PNGs (`260.7ms` on `15`-item overlap); `RapidOCR`: `61.45s` (`>900s` unpruned), `2,483 MiB` RSS | Violates cross-OS determinism (`REQ-001-001`: macOS returns `usable`, Linux fails/returns `partial` on identical PDF bytes) and weakens `Exclusion #3` | Excluded: cross-platform determinism regression (`ocrmac`) or net-zero accuracy gain at severe RSS/latency cost (`RapidOCR`), plus `Exclusion #3` erosion. |
| **Dual optional extras (`[vision-macos]` + `[layout-triage]` with core digital fallback)** | Produces three divergent outcomes (`41/55` core vs `42/55` Heron vs `43/55` Vision) on identical bytes patched via metadata provenance | Combines runtime extra-precedence ladder, page rendering (`2.22x`–`5.32x` sweep wall), `1.25 GiB` Heron footprint, and missing-weight `ExtractionFailure` | Weakens `Exclusion #3` and creates host-dependent non-reproducibility merely to hedge across incompatible runtime modes | Rejected non-decision: adding optional runtime modes and extra matrices without a concrete failing caller workflow violates ADR atomicity and simplicity. |

## Decision

1. **Exclude PDF page rendering and visual-omission triage (`ADR`, component boundary and operating model, `Explicit Exclusion #3`, `REQ-001-012`, `REQ-001-014`, new):** Keep all PDF page rendering, image decompression for visual classification, OCR inference, and neural layout inference outside `doc-extract`. Preserve `REQUIREMENTS-001` `Explicit Exclusion #3` without visual-triage carve-outs, and exclude `ocrmac`, `docling-layout-heron`, `RapidOCR`, `tesseract`, and optional visual-triage package extras.
2. **Digital structural omission authority (`ADR`, result authority, `REQ-001-012`, `SC-18`, `SC-19`, retained):** Retain pure digital structural omission reporting across all environments: infrequent inline body rasters and `/StrikeOut` annotations emit unconditional `omission` `CoverageGap`s while repetitive identical image assets consolidate into `suppression_summary`, producing identical cross-platform outputs and emitting full digital primary content under Normative Table 2 (`partial_with_gaps`).
3. **Consumer-owned secondary inspection (`ADR`, component boundary, `Intended outcome`, retained):** Consumers choosing to suppress decorative-portrait `partial` classifications after extraction must run their own external visual inspection over flagged pages identified in `PageRecord` and `CoverageGap` outputs.
4. **No pre-authorized fallback hooks:** Do not embed optional visual-triage plugin interfaces or fallback precedence logic. Reopen this boundary only through a superseding ADR if production telemetry demonstrates a pervasive decorative-raster `partial` burden that pure digital structural heuristics (`suppression_summary`, structural spacer handling) and consumer-side inspection cannot absorb.

## Justification

Benchmarking both the core PDF stack (`ADR-001`) and all visual-triage backends showed that optional visual triage trades clean architectural boundaries (`Explicit Exclusion #3`), cross-platform determinism (`REQ-001-001`), non-decompression guarantees (`SC-05`), and dependency simplicity (`0` ML/OS frameworks, `433.22 MiB` sweep peak vs `658.41`–`2,483.03 MiB`) to alter the `usable` vs `partial` outcome label on only `2` of `55` evaluated PDFs (`RW-01-02`, `RW-01-08`) where `0` content checks failed and Normative Table 2 already delivers complete extracted text. Meanwhile, the remaining `12` `partial` cases genuinely withhold text inside rasters (SOFR formulas, tiled signatures, charts, infographics) and must stay `partial` under `REQ-001-012`. Note also that naive page rendering broke all `4` synthetic `1x1` mask fixtures (`TF-33`, `TF-34`, `TF-76`, `TF-77`: `110/114` checks unless guarded) and risked decompressing image streams on scanned pages with watermark/letterhead text (`SC-05(b)`, `SC-19(a)`). Keeping visual triage outside `doc-extract` avoids every one of those regressions while leaving consumers free to inspect flagged pages externally when needed.

## Consequences

- **Benefits:** Preserves `Explicit Exclusion #3`, guarantees cross-platform byte determinism (`REQ-001-001`), keeps `pyproject.toml` free of `ocrmac`, `torch`, `transformers`, and OS-conditional extras, eliminates local weight provisioning failure modes, and avoids decompressing scanned page rasters.
- **Costs and trade-offs:** Documents containing unannotated decorative inline photos (`RW-01-02`, `RW-01-08`) report `partial` (`partial_with_gaps`, still emitting primary content) unless recognized purely structurally (e.g., identical repeated assets via `suppression_summary` or downstream `<= 2px` structural spacer rules in `docs/designs/`) or triaged by the calling consumer.
- **Alignment & stale verification expectations:** Aligns proposed `REQUIREMENTS-001` (`Intended outcome`, `Explicit Exclusion #3`, `REQ-001-012`, `REQ-001-014`, `AC-08`, and `OPD-1`) to pure offline digital extraction. Additionally, `tests/evaluation/catalog_real_world.py` currently asserts `expected_outcome="usable"` on all `14` raster-flagged `partial` `TD-1-PDF` cases (`RW-01-02`, `RW-01-04`, `RW-01-07`, `RW-01-08`, `RW-01-09`, `RW-02-02`, `RW-02-03`, `RW-03-01`, `RW-03-02`, `RW-03-06`, `RW-03-07`, `RW-03-08`, `RW-03-09`, `RW-03-10`, explaining the `41/55` pre-alignment outcome count), and [evaluation-suite.md](../verification/evaluation-suite.md) (`TD-1-PDF`) still describes `OPD-1` as an open comparison test; both test records must be aligned upon `ADR-004` acceptance and implementation.

## Verification

1. Before design acceptance: confirm [REQUIREMENTS-001](../requirements/requirements-001-document-extraction.md) retains `Intended outcome`, `Explicit Exclusion #3`, `REQ-001-012`, `REQ-001-014`, and `AC-08` without visual-triage exceptions, and [ADR-001](adr-001-pdf-extraction-stack.md) contains zero optional triage extras, render mechanics, or fallback hooks.
2. During implementation and before release: update the `14` stale `expected_outcome="usable"` `TD-1-PDF` evaluation expectations to `"partial"` alongside the `TD-1-PDF` `OPD-1` note in [evaluation-suite.md](../verification/evaluation-suite.md), then verify `pyproject.toml` and extraction code include zero PDF page rendering, OCR/layout model dependencies, or optional visual-triage extras; image XObject pixel streams stay undecoded in preflight and scanned-page paths (`SC-05`); infrequent inline body rasters emit unconditional `omission` gaps while repeated identical image tiles consolidate into `suppression_summary` (`SC-18`, `SC-19`); `RW-01-02` and `RW-01-08` still emit full primary text (`partial_with_gaps`); and repeat cross-platform runs stay byte-identical (`REQ-001-001`, `SC-38`).

## References

- [REQUIREMENTS-001: Shared Single-Document Extraction](../requirements/requirements-001-document-extraction.md) (`Intended outcome`, `Explicit Exclusion #3`, `REQ-001-001`, `REQ-001-002`, `REQ-001-012`, `REQ-001-014`, Normative Table 2, `AC-08`)
- [ADR-001: Core PDF Extraction and Security Preflight Stack](adr-001-pdf-extraction-stack.md)
- [ADR-004 Supporting Evidence: PDF Visual-Omission Triage Benchmarks](../decision-support/adr-004-pdf-visual-omission-triage-benchmark.md)
- [Extraction Behavioral Test Scenarios](../verification/extraction-test-scenarios.md) (`SC-05`, `SC-18`, `SC-19`, `SC-38`)
- [Evaluation Suite Specification](../verification/evaluation-suite.md) (`TD-1-PDF`)
