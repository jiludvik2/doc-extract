# ADR-004 supporting evidence: PDF visual-omission triage benchmarks

Non-governing benchmark record supporting [ADR-004](../decisions/adr-004-pdf-visual-omission-triage-policy.md). All evaluations ran offline against the `55`-case `TD-1-PDF` suite (`114` checks across `19` `TF-*` and `36` `RW-*` cases) on an Apple M2 (`8` cores, `16 GiB` unified RAM, macOS `27.2.1`), reusing the core `pypdf` + `pypdfium2` stack measured in [ADR-001 Supporting Evidence](adr-001-pdf-library-benchmark.md).

## Visual-omission triage benchmark (`TD-1-PDF`, `55` cases, `114` checks)

Across all `55` PDFs, `223` pages across `20` documents triggered pre-triage structural flags (`4` synthetic `1x1` pixel masks in `TF-33`, `TF-34`, `TF-76`, and `TF-77` plus `219` real-world pages). Checking `<= 2px` direct `/Image` XObjects across all `34` accessible real-world PDFs (`RW-01` to `RW-03`, excluding tiny `69 B` `RW-02-13` with no `startxref` and `19.08 MB` user-locked `RW-03-05`) found only `3` affected documents: `RW-01-05` (pages `6` and `7`, `58x1` horizontal rules below the inline-area flag threshold), `RW-02-02` (page `5`, `10x2`/`7x2` within tiled signatures), and `RW-02-10` (`XS3275333477` page `5`, `6x1` within `90` signature tiles already handled as `suppression_summary`). Testing Apple Vision (`ocrmac`, `MIT`: `243.4ms` warm median across `24` PNGs; `260.7ms` `[35.5..429.9]` on the `15`-item overlap) and `docling-layout-heron` (`Apache-2.0`) required structurally protecting tiny masks (`width <= 2 or height <= 2`) and multi-page early-exit pruning.

| Configuration | Pass | Out | Chk | Det | Sweep Wall (`55x2`) | `RW-03-01` (`494p`) | `RW-03-02` (`508p`) | `RW-01-02` (`20p`) | Peak RSS | Outcome & Risk Behavior |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `baseline-pypdfium2` (unbounded Form) | `41/55` | `41/55` | `114/114` | `55/55` | `20,373.4ms` | `4,994.0ms` | `3,618.6ms` | `378.2ms` | `447.03 MiB` | Conservative digital triage only. |
| `opt-pypdfium2-fast-xobj` (Digital baseline) | `41/55` | `41/55` | `114/114` | `55/55` | `12,580.4ms` | `1,630.0ms` | `2,666.7ms` | `62.3ms` | `433.22 MiB` | Bounded Form-XObject scan speeds `494p` by `3.06x` (`121.84 MiB` single-doc RSS) with zero extra deps and full cross-platform parity. |
| `triage-pypdfium2-vision` (Apple Vision + tiny-mask guard) | `43/55` | `43/55` | `114/114` | `55/55` | `27,971.2ms` (`66,965.2ms` without early-exit) | `2,737.5ms` | `3,187.4ms` | `855.6ms` | `658.41 MiB` (`276.9 MiB` isolated) | Clears `RW-01-02` (`inline_novel <= 1`) and `RW-01-08` (`inline_novel=2`); macOS-only — breaks Linux/macOS parity on identical inputs. |
| `triage-pypdfium2-heron` (RT-DETR Heron CPU) | `42/55` | `42/55` | `114/114` | `55/55` | `27,998.7ms` | `2,269.0ms` | `4,524.4ms` | `363.0ms` | `1,276.33 MiB` | Clears `RW-01-08` only; still flags `RW-01-02` `p.8` (`struct=True`) around portraits; pulls `torch` + `transformers` and requires local weights. |
| `triage-pypdfium2-rapidocr` (ONNX CPU) | `41/55` | `41/55` | `114/114` | `55/55` | `61,449.5ms` (`>900s` T/O without early-exit) | `Not timed` | `Not timed` | `Not timed` | `2,483.03 MiB` | High RSS (`2.42 GiB`) and slow CPU inference with zero net outcome improvement over pure digital flags. |
| `triage-vision-no-tiny-guard` (ablation) | `39/55` | `39/55` | `110/114` | `55/55` | `28,211.7ms` | `Not timed` | `Not timed` | `Not timed` | `651.67 MiB` | Demonstrates that naive raster rendering without tiny-mask protection misclassifies `TF-33`, `TF-34`, `TF-76`, and `TF-77`. |

## Breakdown of the `14` digital-flagged `partial` PDFs

Only `2` of the `14` digital `partial` PDFs that currently expect `usable` in `tests/evaluation/catalog_real_world.py` (`RW-01-02` `circular.pdf` and `RW-01-08` `interim.pdf`) contain purely decorative portraits/photos; both already deliver full extracted text under [Normative Table 2](../requirements/requirements-001-document-extraction.md#caller-pull-artifacts-diagnostics-outcomes-and-boundaries) (`partial_with_gaps`). All remaining `12` (`RW-01-04`, `RW-01-07`, `RW-01-09`, `RW-02-02`, `RW-02-03`, `RW-03-01`, `RW-03-02`, `RW-03-06`, `RW-03-07`, `RW-03-08`, `RW-03-09`, `RW-03-10`) are physically justified by unextracted raster content under `REQ-001-012` (whereas `RW-02-10` `XS3275333477` already asserts `expected_outcome="partial"` in the catalog):

- `RW-02-03` `p.10` embeds two rasterized SOFR formulas (`inline_novel=4`).
- `RW-02-02` `p.5` (`89` signature tiles, `10x2`) and `RW-02-10` `p.5` (`XS3275333477`, `90` signature tiles, `6x1`) contain raster signature graphics.
- Annual reports and filings contain real raster chart, infographic, or cover text (including `RW-03-02` `p.54` `inline_novel=30` and `p.378` `ocr_novel=90`, `RW-03-07` `p.21` `inline_novel=92`, `RW-03-10` `p.4` `ocr_novel=201`, `RW-01-09` `p.4` `inline_novel=9`, and `RW-01-04` `p.1` `inline_novel=7`).

## Conclusions drawn

- **Exclude visual-omission triage from `doc-extract` (`ADR-004`):** In-process visual triage swaps clean boundary isolation (`REQUIREMENTS-001` `Explicit Exclusion #3`), cross-platform determinism (`REQ-001-001`), and zero extra dependencies (`433.22 MiB` sweep peak) for a `2/55` outcome label flip (`RW-01-02`, `RW-01-08`) where `0` content checks failed and primary text is already returned.
- **Avoid asymmetric runtime modes:** Shipping `[vision-macos]` alongside `[layout-triage]` and core digital fallback creates host-divergent outputs (`43/55` vs `42/55` vs `41/55`), `2.2x`–`2.9x` sweep overhead, `1.25 GiB` `torch`/`transformers` footprint, and local-weight `ExtractionFailure` modes without resolving any unmet `REQUIREMENTS-001` caller obligation.
