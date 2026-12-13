---
type: adr
id: ADR-002
status: accepted
accepted_on: "2026-12-13"
acceptance_ref: "PR #5 (commit d8e9c9ae1acd0b55d1bedb758242538d588ced24) and explicit user approval on 2026-12-13"
---

# ADR-002: HTML and OOXML parsing stack

## Context

Alongside PDFs, `doc-extract` extracts static HTML (including `14.4 MB` inline XBRL filings, React streaming server-rendered hidden payloads, open declarative shadow DOM trees, and fixed-canvas exports), Word (`DOCX`), Excel (`XLSX` with sheets exceeding `32 MB` and `1.5M` cells), PowerPoint (`PPTX`), and generic archives. Maintaining format-specific wrappers (`python-docx`, `openpyxl`, `python-pptx`, `beautifulsoup4`, `markdownify`, `trafilatura`) across consumers bloated transitive dependencies, exposed wrapper defects (such as strict schema crashes on valid minimal PPTX files, Excel date-epoch coercion, dropped DOCX tracked deletions, and hidden-DOM data leaks), and caused multi-hundred-megabyte to `2 GiB` memory spikes on large workbooks and filings.

At the same time, raw XML and ZIP libraries do not enforce security or decoding invariants automatically: stdlib `zipfile` trusts declared central-directory sizes (`SC-02`), lacks built-in traversal and case-collision rejection (`SC-03`), and tracks encryption per member rather than at archive level (`SC-13`), while `lxml` relies on caller-supplied pre-parse encoding rules (`SC-06`) and parser hardening (`SC-04`).

## Requirements

- **Governing obligations (`REQUIREMENTS-001`):** `REQ-001-002` (archive bomb caps, path safety, DOCTYPE XXE rejection across OOXML and generic XML versus network-disabled HTML and XHTML prolog admission, and workbook scale limits), `REQ-001-003` (strict multi-step HTML byte decoding precedence and narrow-charset UTF-16 or UTF-32 anti-spoofing without `\ufffd`), `REQ-001-004` (flat single-hop `.zip` inventory and single-layer `.gz` unwrap), `REQ-001-005` through `REQ-001-010` (DOCX sections, revisions, `mc:AlternateContent`, XLSX formulas, formats, epochs, comments, PPTX visible, hidden, and zero-slide masters, iXBRL `StructuredFact` fidelity, and static dynamic-HTML dispositions), `REQ-001-013` (metadata telemetry isolation), and `OPD-2` dependency selection.
- **Unresolved decisions kept open:** Exact numeric row and cell truncation limits (`OPD-2`), projection span basis and `primary_article` chrome heuristics (`OPD-3`), and opt-in framework script JSON allowlists (`OPD-4`) remain open for downstream design or separate ADRs.

## Alternatives

| Option | Capabilities Delivered | Measured Accuracy (`14` PPTX + `28` XLSX + `20` DOCX + `72` HTML = `134` Checks) | Stress Latency and Peak RSS | Reasons Excluded |
|---|---|---|---|---|
| **Unified `lxml` (`lxml.html` and hardened `lxml.etree`) over hardened stdlib `zipfile` (Selected)** | Permissive BSD-3 `libxml2` and `libxslt` engine (`0` extra deps) plus hardened ZIP, encoding, and DOCTYPE boundaries across HTML, iXBRL, DOCX, single-pass streaming XLSX (`iterparse`), and PPTX | `20/20` DOCX (`12/12`), `28/28` XLSX (`18/18`), `14/14` PPTX (`8/8`), `71/72` HTML (`RW-04-06` contradiction fixed separately; `100%` determinism) | `235.6ms` (`14.4 MB` HTML, `119 MiB` standalone), `51.9ms` DOCX (`51 MiB`), `1,238ms` capped XLSX (`40 MiB` pure streaming), `8.5ms` PPTX (`32 MiB`) | Chosen stack; see remaining trade-offs in Consequences. |
| **`selectolax` (`1.0.2`, MIT)** *(HTML only)* | Lexbor C HTML5 parser tying `lxml` on HTML rules | `71/72` HTML checks (`35/41` pass) | `294.9ms` (`15.6%` slower), `171.4 MiB` Python heap (`1.85x` higher) | Adds an extra HTML-only C engine requiring special `.template_fragments()` walks while still requiring `lxml` for OOXML. |
| **`resiliparse` (`2.1.0`), `bs4`, `justhtml`, or `html5lib`** | Alternative HTML DOM engines | `69/72` (`resiliparse`), `71/72` (others tuned) | `6,420ms` (`resiliparse-tuned`), `737ms` (`bs4`), `792ms` (`justhtml`), `1,531ms` (`html5lib`) | `2.9x` to `27.2x` slower on `RW-04-10`; Lexbor strips `<template>` `inner_html` (`TF-64`, `RW-04-16`); `justhtml` strips attributes unless `sanitize=False`. |
| **`trafilatura`, `markitdown`, `readability-lxml`, or `kreuzberg`** | Opinionated boilerplate extractors or multi-format bundles | `46/72` to `54/72` HTML; `8/20` DOCX, `5/28` XLSX, `1/14` PPTX (`kreuzberg`) | `256ms` to `1,745ms` HTML; `63.3s` and `2.0 GiB` (`markitdown-xlsx`); `862 MiB` (`kreuzberg-xlsx`) | Drop iXBRL scale and signs, open shadow DOM, SSR payloads, OOXML revisions, formulas, comments, and metadata, and leak hidden HTML (`RW-04-06`). |
| **`python-docx` (`1.2.0`)** *(DOCX wrapper)* | Object wrapper around WordprocessingML | `20/20` only by bypassing wrapper API via `_element` `lxml` nodes | `58.8ms` (`RW-07-03`), `323.9ms` (`RW-07-05`) | Native API omits `w:ins`, `w:del`, `mc:AlternateContent`, text boxes, and embeddings; direct `lxml` was already doing the work `13%` to `23%` faster. |
| **`openpyxl` (`3.1.5`) or `python-calamine` (`0.10.0`)** | Python or Rust Excel readers | `25/28` (`openpyxl`), `13/28` (`calamine`) | `3,240ms` (`openpyxl` capped); `477ms` (`calamine` capped) | `openpyxl` `read_only=True` drops comments (`TF-54`) and coerces serial `60` (`TF-52`, `RW-06-03`); `calamine` drops formulas, formats, `1904` epoch, comments, and `LabelInfo`. |
| **`python-pptx` (`1.0.2`)** *(PPTX wrapper)* | High-level presentation wrapper | `7/14` checks (`5/8` pass, `3` errors) | `57.2ms` (`RW-07-07`, `6.7x` slower) | Throws `InvalidXmlError` when minimal valid OOXML omits `<p:spPr>` (`TF-46`, `TF-47`, `TF-49`). |

## Decision

1. **Shared parser technology roles (`ADR` technology role):** Standardize on `lxml` plus Python stdlib `zipfile`, assigning each input family to one deterministic parser mode:
   - Parse HTML and XHTML/iXBRL filings through `lxml.html` (after strict byte decoding and optional leading `<?xml ...?>` declaration stripping), handling HTML public DOCTYPEs offline without external DTD or entity resolution.
   - Parse OOXML package parts (`DOCX`, `XLSX`, `PPTX`, and relationship files) and standalone generic XML through hardened `lxml.etree` parsers with external entities, DTD loading, and network access disabled.
2. **Pre-parse container, encoding, and XML security boundaries (`ADR` trust boundary):** All ZIP and markup inputs must pass through shared hardening boundaries ahead of `lxml` parsing:
   - Container admission boundary: wrap `zipfile` reads with measured decompressed stream budgets (`SC-02`), entry path normalization rejecting traversal, absolute or drive prefixes, NUL bytes, symlinks, and case-insensitive collisions (`SC-03`), and whole-archive fail-closed rejection if any member is password-encrypted (`SC-13`).
   - Byte-decoding boundary: decode HTML and XHTML bytes strictly before `lxml.html` parsing across advisory charset, BOM, document charset, UTF-8, and clean single-byte fallback while rejecting `\ufffd` noise and narrow-charset UTF-16 or UTF-32 byte patterns (`SC-06`).
   - XML parser hardening: construct all `lxml.etree` parsers with `resolve_entities=False`, `load_dtd=False`, and `no_network=True`, rejecting `<!DOCTYPE>` declarations in OOXML and standalone XML while permitting network-disabled HTML and XHTML public prologs (`SC-04`).
3. **Spreadsheet streaming role (`OPD-2` dependency choice):** Implement `XLSX` shared-string and worksheet reading using single-pass streaming `lxml.etree.iterparse` directly over validated `zipfile` streams, rejecting `<!DOCTYPE>` declarations in the XML prolog while streaming events without buffering full worksheet DOMs.
4. **Explicit exclusions and retained open decisions:** Exclude `python-docx`, `openpyxl`, `python-calamine`, `python-pptx`, `mammoth`, `markitdown`, `kreuzberg`, `selectolax`, `resiliparse`, `beautifulsoup4`, `markdownify`, `html5lib`, `justhtml`, `trafilatura`, and `readability-lxml`. Keep `OPD-2` exact numeric row and cell caps, `OPD-3`, and `OPD-4` open for technical design or separate ADRs.

## Justification

Benchmarks across `134` checks (`72` HTML, `20` DOCX, `28` XLSX, `14` PPTX) proved that `lxml` plus stdlib `zipfile` is the only candidate achieving `62/62` (`100%`) across all OOXML formats while leading high-fidelity HTML and iXBRL processing (`235.6ms` on `14.4 MB` `RW-04-10`, where `lxml.html` cleanly handled HTML entities alongside iXBRL namespaces). Dedicated wrapper libraries either failed valid minimal OOXML inputs (`python-pptx`), dropped revisions, formulas, comments, or 1900 leap-day date fidelity (`mammoth`, `openpyxl`, `python-calamine`, `kreuzberg`), or consumed up to `2.0 GiB` RSS (`markitdown-xlsx`). Combining hardened `zipfile` container checks with single-pass streaming `lxml.etree.iterparse` handled `1.71M`-cell and `32.91 MB` uncompressed worksheets (`RW-06-07`) with `39.8 MiB` pure streaming RSS (`200k` prototype budget) and `291.4 MiB` harness RSS uncapped.

## Consequences

- **Benefits:** Consolidates HTML, iXBRL, OOXML, and standalone XML parsing onto one C parser (`lxml`) plus stdlib `zipfile`, centralizes XXE, DTD, encoding, and ZIP-bomb hardening in shared boundaries, and removes wrapper-driven omissions on `mc:AlternateContent`, serial `60`, `1904` epochs, and `<p:spPr>`-free PPTX shapes.
- **Costs and trade-offs:** Repository modules directly own OOXML element traversal and `.rels` resolution rather than calling high-level wrapper methods. Production HTML extraction should walk `lxml.html` nodes directly instead of building intermediate Python DOM objects (`cProfile` measured `~40%` wrapper overhead in the spike adapter). Exact numeric `OPD-2` caps, `OPD-3`, and `OPD-4` remain to be specified in technical design.

## Verification

1. Before design acceptance: verify [REQUIREMENTS-001](../requirements/requirements-001-document-extraction.md) references `ADR-002` cleanly for `OPD-2` dependency choice while preserving open status for `OPD-2` numeric limits, `OPD-3`, and `OPD-4`.
2. During implementation and before release: verify `100%` check fidelity across HTML and iXBRL dynamic patterns (`TD-2-HTML`: `SC-33` to `SC-36` alongside `RW-04-06` hidden-chrome exclusion), DOCX (`SC-20` to `SC-23`), XLSX (`SC-28` to `SC-30`), PPTX (`SC-24` to `SC-27`), iXBRL (`SC-31`, `SC-32`), and archive and XML security boundaries (`SC-02` to `SC-04`, `SC-06`, `SC-13`, `SC-37`), single-pass streaming memory behavior on multi-million-cell XLSX sheets without full-part DOM buffering or comment-padded `<!DOCTYPE>` slips, network-off DTD handling across HTML/XHTML and OOXML, and `100%` repeat byte determinism.

## References

- [REQUIREMENTS-001: Shared Single-Document Extraction](../requirements/requirements-001-document-extraction.md) (`REQ-001-002` to `REQ-001-010`, `REQ-001-013`, `OPD-2` to `OPD-4`)
- [ADR-002 Supporting Evidence: HTML and OOXML Library Benchmarks](../decision-support/adr-002-html-and-ooxml-library-benchmark.md)
- [Extraction Behavioral Test Scenarios](../verification/extraction-test-scenarios.md) (`SC-02` to `SC-04`, `SC-06`, `SC-20` to `SC-37`)
- [Evaluation Suite Specification](../verification/evaluation-suite.md) (`TD-2-HTML` to `TD-6-ARCHIVE-XML`)
