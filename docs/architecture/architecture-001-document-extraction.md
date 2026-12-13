---
type: architecture
id: ARCH-001
status: accepted
revision: 1
accepted_on: "2026-12-13"
acceptance_ref: "PR #7 (commit 2340876c843d27b8c5e121a3e7e2b7ca90076913) and explicit user approval on 2026-12-13"
---

# ARCH-001: Independent-Adapter Document Extraction Architecture

## Purpose, scope, and architectural invariants

`doc-extract` provides one offline, deterministic, in-process Python repository organized as **eight completely independent peer format modules** (`doc_extract.pdf`, `doc_extract.html`, `doc_extract.docx`, `doc_extract.xlsx`, `doc_extract.pptx`, `doc_extract.xml`, `doc_extract.zip`, `doc_extract.text`), paired with **standalone composable intake utilities** (`doc_extract.unwrap.unwrap_single_layer` and `doc_extract.sniff.sniff_format`) and **opt-in bottom-up stateless security and span helpers** (`_fs`, `_zip`, `_xml`, `_spans`) over pure leaf value structs (`doc_extract.types`), alongside a thin single-file CLI consumer (`src/doc_extract/cli.py`).

Every format adapter operates standalone with **zero common intake boundary, zero outer `Document` envelope or format union, zero shared projection/outcome dispatcher, and zero cross-adapter imports**:

- **Known-format callers** (`funding-data`, `signal-works`, `deck-builder`) import and call one format module directly (for example `doc_extract.pdf`, `doc_extract.html`, `doc_extract.docx`, or `doc_extract.pptx`), installable with only that format's optional extra (`[pdf]`, `[html]`, `[docx]`, `[xlsx]`, `[pptx]`, `[ooxml]`, `[xml]`, or core stdlib for `zip` / `text`; plus `[all]`).
- **Mixed-format callers** (`MarketData`, `SecurityEvidence`, `agentic-skills`, and the thin CLI) explicitly compose standalone primitives (`unwrap_single_layer` -> `sniff_format` -> `match` -> `doc_extract.<format>`) in caller code, optionally forwarding `UnwrapResult` / `SniffResult` notices into the selected format call.
- Each adapter validates its own regular path (`_fs`), byte signatures/package markers, and access constraints directly (failing closed on wrong-format bytes or un-unwrapped `.gz` streams), emits only the native result struct (`PdfDocument`, `HtmlDocument`, `DocxDocument`, `XlsxWorkbook`, `PptxDeck`, `XmlDocument`, `PlainText`, `ZipInventory`) or `ExtractionFailure`, implements only its format-relevant Normative Table 2 outcomes and text projections, and owns its own bounded Hop-2 member reader when it emits `EmbeddedArtifact`s.

This specification translates accepted [REQUIREMENTS-001](../requirements/requirements-001-document-extraction.md) and accepted [ADR-001](../decisions/adr-001-pdf-extraction-stack.md)–[ADR-004](../decisions/adr-004-pdf-visual-omission-triage-policy.md). Execution stays strictly in-process (`zero` network calls, `zero` subprocesses, `zero` PDF page rendering or OCR/VLM inference, `zero` persistent caches or databases, `zero` automatic multi-hop recursion). Existing bootstrap files (`src/doc_extract/cli.py`, `pyproject.toml`, `README.md`, `AGENTS.md`) remain untouched until design acceptance under `Explicit Exclusion #5`.

---

## System context

`doc-extract` is an importable Python package collection inside one repository plus a thin single-file CLI script. Single-format consumers couple strictly to their target format module; mixed consumers compose `unwrap_single_layer` and `sniff_format` with chosen adapters; consumers retain network fetching, browser JS rendering, external OCR/VLMs, corpus traversal, manifests, caching, and domain admissibility gates.

```mermaid
C4Context
    title System Context for doc-extract (Independent Format Adapters and Composable Primitives)

    Person(operator, "Local Operator", "Runs thin CLI")

    System_Ext(funding_data, "funding-data", "Direct caller ([pdf])")
    System_Ext(signal_works, "signal-works", "Direct caller ([html])")
    System_Ext(deck_builder, "deck-builder", "Direct caller ([ooxml])")
    System_Ext(market_data, "MarketData", "Mixed caller (unwrap, sniff, html, zip)")
    System_Ext(security_ev, "SecurityEvidence", "Mixed caller (sniff, adapters, spans)")
    System_Ext(agentic_skills, "agentic-skills", "Mixed caller ([all])")

    System(doc_extract, "doc-extract repository", "8 independent adapters + unwrap/sniff primitives")
    System_Ext(local_fs, "Local Filesystem", "Read-only regular files (_fs)")

    Rel(operator, doc_extract, "Runs CLI")
    Rel(funding_data, doc_extract, "Uses pdf")
    Rel(signal_works, doc_extract, "Uses html")
    Rel(deck_builder, doc_extract, "Uses pptx, docx")
    Rel(market_data, doc_extract, "Uses unwrap+sniff")
    Rel(security_ev, doc_extract, "Uses sniff+spans")
    Rel(agentic_skills, doc_extract, "Uses all adapters")
    Rel(doc_extract, local_fs, "Reads regular files")
```

---

## Responsibilities and module DAG

Every public module in `doc-extract` is an independent top-level peer sitting over tiny bottom-up opt-in helpers (`_fs`, `_zip`, `_xml`, `_spans`) and pure leaf value structs (`doc_extract.types`). Removing both horizontal boundaries yields an acyclic module dependency DAG (`check_mermaid.py --acyclic`) with **zero edges between `unwrap`, `sniff`, or any of the eight format adapters**:

```mermaid
flowchart TD
    Known["Single-Format Callers (funding-data, signal-works, deck-builder)"] --> PDF["doc_extract.pdf ([pdf])"]
    Known --> HTML["doc_extract.html ([html])"]
    Known --> DOCX["doc_extract.docx ([docx])"]
    Known --> PPTX["doc_extract.pptx ([pptx])"]

    Mixed["Mixed Callers and Thin CLI (MarketData, SecurityEvidence, agentic-skills, cli)"] -->|3. caller dispatch| TXT["doc_extract.text (core)"]
    Mixed -->|3.| PDF
    Mixed -->|3.| HTML
    Mixed -->|1. unwrap| Unwrap["doc_extract.unwrap (core)"]
    Mixed -->|3.| DOCX
    Mixed -->|3.| XLSX["doc_extract.xlsx ([xlsx])"]
    Mixed -->|3.| PPTX
    Mixed -->|3.| XML["doc_extract.xml ([xml])"]
    Mixed -->|3.| ZIP["doc_extract.zip (core)"]
    Mixed -->|2. sniff| Sniff["doc_extract.sniff (core)"]

    TXT --> Spans["opt-in _spans"]
    TXT --> FS["opt-in _fs"]
    TXT --> Types["leaf doc_extract.types"]

    PDF --> Spans
    PDF --> FS
    PDF --> Types

    HTML --> Spans
    HTML --> FS
    HTML --> Types

    Unwrap --> FS
    Unwrap --> Types

    DOCX --> Spans
    DOCX --> FS
    DOCX --> XmlH["opt-in _xml"]
    DOCX --> ZipH["opt-in _zip"]
    DOCX --> Types

    XLSX --> Spans
    XLSX --> FS
    XLSX --> XmlH
    XLSX --> ZipH
    XLSX --> Types

    PPTX --> Spans
    PPTX --> FS
    PPTX --> XmlH
    PPTX --> ZipH
    PPTX --> Types

    XML --> Spans
    XML --> FS
    XML --> XmlH
    XML --> Types

    ZIP --> FS
    ZIP --> ZipH
    ZIP --> Types

    Sniff --> FS
    Sniff --> ZipH
    Sniff --> Types

    Spans --> Types
    FS --> Types
    XmlH --> Types
    ZipH --> Types
```

### Module responsibilities and deletion-first justifications

1. **Thin CLI Consumer (`src/doc_extract/cli.py`, external consumer style)**
   - **Owned behaviors & decisions:** Parses single-file CLI arguments (`--version`, `--help`, path, optional format override, policy flags), explicitly composes `unwrap_single_layer -> sniff_format -> chosen doc_extract.<format>` (or invokes the requested single adapter directly), renders stdout, and maps `ExtractionFailure` to exit codes. Excludes corpus walking, caches, and manifests (`Exclusion #1`).
   - **Deletion-first invariant:** Keeping the CLI as a consumer over the composable primitives ensures in-process callers pay zero CLI coupling and no hidden top-level wrapper boundary exists.

2. **Standalone Composable Intake Utilities (`doc_extract.unwrap`, `doc_extract.sniff`, core stdlib)**
   - **`doc_extract.unwrap.unwrap_single_layer`:** Accepts `(source, declared_hint=None, policy=...)`, validates regular path or bytes via `_fs`, inspects `.gz`/`.bz2`/`.xz` wrapper streams, decompresses **at most one** bounded layer under expansion-ratio and byte caps without full buffering, strips any outer compression component from `declared_hint` into `remaining_hint`, peeks the unwrapped stream prefix to fail closed immediately on nested compression wrappers (`nested.html.gz.gz`, `SC-11`), and returns `UnwrapResult(bounded_stream, remaining_hint, notices)` (carrying `compression_wrapper_notice` when unwrapped) or `ExtractionFailure` on bomb, corrupt wrapper, nested wrap, or unsafe regular path. Never imports `sniff` or any format adapter.
   - **`doc_extract.sniff.sniff_format`:** Accepts `(source, declared_hint=None, policy=..., upstream_notices=())`, validates regular path or bytes via `_fs` (and central-directory/OOXML package markers via `_zip` when `PK` magic matches), evaluates Normative Table 1 (`hit_policy=unique`) against byte signatures, `remaining_hint`, and caller policy exclusions (`.doc`, `.xlsm`, disabled standalone XML, plain-text HTTP error bodies under binary hints, `.rar`/`.tar` `unsupported_archive`, un-unwrapped `single_stream_compressed` via `reject_requires_unwrap`), returning `SniffResult(target_format, notices)` (eight target format enums `pdf..text`) or `ExtractionFailure` (preserving `upstream_notices` and computed notices in leaf provenance). Never imports any format adapter or invokes `unwrap_single_layer`.
   - **Deletion-first invariant:** Separating intake into two tiny composable functions removes any shared `extract()` dispatcher while keeping `.gz`/sniffing deduplicated cleanly for mixed callers without forcing known-format callers (`funding-data`, `signal-works`, `deck-builder`) to carry sniffing or decompression dependencies.

3. **Eight Completely Independent Peer Format Modules (`doc_extract.<format>`)**
   Each format module depends strictly downward on only the opt-in helpers it uses (`_fs`, `_zip`, `_xml`, `_spans`) and pure `doc_extract.types` leaves, accepts optional caller-forwarded `upstream_notices` from `unwrap`/`sniff` (merged cleanly into both native `DocumentMetadata` and any `ExtractionFailure` leaf provenance), validates its own target signature/markers/access controls fail-closed (never auto-unwrapping raw `.gz` or cross-dispatching sibling formats), classifies its yield strictly across its format-relevant Normative Table 2 rows, and emits either its own native dataclass result or `ExtractionFailure`:
   - **`doc_extract.pdf` (`[pdf]` -> `pypdf` + `cryptography`, `pypdfium2` -> `PdfDocument`, Hop-2 `extract_attachment`):** Imports `_fs`, `_spans`, `types` only (no `lxml`, no `_zip`). Verifies `%PDF-` signature before `pypdf` preflight and `pypdfium2` — unlocks empty-password owner PDFs with `owner_permissions_notice` vs user-lock `ExtractionFailure` (`SC-17`), enforces non-image `/Filter` allowlists & `64 MiB` decoded caps leaving `/Subtype /Image` undecoded (`SC-05`), collects `/EmbeddedFiles` (serving bounded verified bytes via `extract_attachment`), `/StrikeOut` rects, `/CropBox`, and Form-XObject raster/tile metadata; extracts Markdown-free multi-column `plain_reading_order` and clean structured text (`SC-15`), `PageRecord` physical pages decoupled from logical cross-page tables (`SC-16`), rotated tables, kerning, unit qualifiers, `TextSpan`s (`_spans` excluding `[Page N]\n`), and `PdfDocument.outcome` (`usable`, `partial`, `needs_ocr`; `ExtractionFailure` under `fail_on_unusable`, `ADR-004`). Zero page rendering or OCR/VLMs.
   - **`doc_extract.html` (`[html]` -> `lxml` -> `HtmlDocument`, Hop-2 `extract_iframe_srcdoc`):** Imports `_fs`, `_spans`, `types` only (no `_zip`, no `_xml`). Before decoding, fails closed (`ExtractionFailure`, `typed_target_mismatch`) on known non-HTML magic prefixes (`%PDF-`, `PK`, `.gz`/`.bz2`/`.xz`, RAR/tar/OLE2, and standalone non-HTML `<?xml` root elements lacking HTML/XHTML namespaces, while preserving valid XHTML `<?xml ...?>` + `<!DOCTYPE html` / `xmlns="http://www.w3.org/1999/xhtml"` per `ADR-002`). Owns pre-parse 5-step byte decoding + UTF-16/32 anti-spoofing (`SC-06`, stripping leading `<?xml ...?>`, network-off HTML/XHTML prologs before `lxml.html` per `ADR-002` #2), traverses `lxml.html` DOM for SSR `$RC` payloads vs unhydrated `<template id="B:*">` (`needs_render`), 3-way `<noscript>`, open vs closed/inert shadow `<template>`, JSON-LD + opt-in passive JSON (`OPD-4`), `<iframe srcdoc>` (`EmbeddedArtifact` + `extract_iframe_srcdoc`), `browser_rendered_dom` caveats, fixed-canvas `pdf2htmlEX` base64 stripping + native `HtmlPageRecord`s + kerning words, `StructuredFact` iXBRL overlays (scale, sign, `fixed-zero`, multiple facts/cell, `ix:continuation` chains, isolated `<ix:hidden>`/`<ix:exclude>`), pre-flattening `ADR-003` boilerplate `data-cfemail` XOR decode vs substantive `obfuscated_contact` (`partial`), native `primary_article` (`OPD-3`), clean structured/Markdown views, `TextSpan`s via `_spans`, and `HtmlDocument.outcome` (`usable`, `partial`, `needs_render`).
   - **`doc_extract.docx` (`[docx]` / `[ooxml]` -> `lxml` -> `DocxDocument`, Hop-2 `extract_embedding`):** Imports `_fs`, `_zip`, `_xml`, `_spans`, `types`. Verifies DOCX package markers (`[Content_Types].xml`, `word/document.xml`), walks `word/*.xml` directly via hardened `lxml.etree` for section-scoped 6-slot headers/footers (`is_linked_to_previous`, ignoring header filename indices), `w:ins`/`w:del` revisions, `mc:AlternateContent` (`Choice`) dedup, nested cell tables, comments/footnotes (dropping `separator` `id=-1, 0`), Hop-1 `word/embeddings/` `EmbeddedArtifact`s + `extract_embedding`, clean reading/Markdown views (suppressing `w:del` with disclosure), and `TextSpan`s via `_spans`.
   - **`doc_extract.xlsx` (`[xlsx]` / `[ooxml]` -> `lxml` -> `XlsxWorkbook`):** Imports `_fs`, `_zip`, `_xml`, `_spans`, `types`. Verifies XLSX package markers, streams worksheets & shared strings via single-pass `lxml.etree.iterparse` directly over `_zip` streams from inode-pinned fd (`<= 128 MiB` heap on massive containers) under `OPD-2` row/cell budgets (`budget_limit` `CoverageGap`), preserving unexecuted formulas + cached values, types, raw formats, `unrendered` basis, leading-zero strings, sentinels, `1900` serial `60`/`1904` epochs, hidden rows/cols, `visible`/`hidden`/`very_hidden` sheets, notes/threaded comments, `LabelInfo.xml` sensitivity labels, ignored `<dimension>`, trimmed trailing blanks, clean tabular projections (suppressing hidden sheets with disclosure), and optional `TextSpan`s via `_spans`.
   - **`doc_extract.pptx` (`[pptx]` / `[ooxml]` -> `lxml` -> `PptxDeck`, Hop-2 `extract_embedding`):** Imports `_fs`, `_zip`, `_xml`, `_spans`, `types`. Verifies PPTX package markers (`ppt/presentation.xml`), traverses storage order vs `'9'` display labels, `show="0"` hidden slides, 0-slide masters (`allow_empty_static`), flattened `<p:grpSp>` groups, master chrome isolation, speaker notes, native chart XML + Hop-1 `ppt/embeddings/*.xlsx` descriptors (`extract_embedding`), paired PNG+SVG icon consolidation, `<a:uFill>` color underlines, SmartArt/`<p:cxnSp>`/`<a:custGeom>` topology gaps, `app.xml`/section staleness telemetry, clean slide projections (suppressing `show="0"` with disclosure), and `TextSpan`s via `_spans`.
   - **`doc_extract.xml` (`[xml]` -> `lxml` -> `XmlDocument`):** Imports `_fs`, `_xml`, `_spans`, `types` only (no `_zip`, no ZIP deps). Opt-in direct standalone XML adapter (`sniff_format` enforces caller `disallowed_by_policy` exclusions in `SC-09` prior to dispatch); verifies XML syntax and blocks `<!DOCTYPE>` via `_xml` (`SC-04`), emits clean XML tree structures, readable projections, and `TextSpan`s via `_spans`.
   - **`doc_extract.zip` (core stdlib only -> `ZipInventory`, Hop-2 `extract_member`):** Imports `_fs`, `_zip`, `types` only (zero third-party deps, zero `_xml`, zero `_spans`). Inspects any non-encrypted flat `.zip` container via `_zip` (including 0-entry archives with gap `SC-13`), classifies ESEF `canonical_report` vs `viewer_wrapper` candidates (`SC-12`), emits `ZipInventory` (`outcome="partial"`, immune to `fail_on_unusable`), provides flat `embedded_artifacts`, readable inventory summary text, and serves bounded SHA-256-checked Hop-2 entries via `zip.extract_member()` (`SC-37`).
   - **`doc_extract.text` (core stdlib only -> `PlainText`):** Imports `_fs`, `_spans`, `types` only (zero third-party deps, zero `_zip`, zero `_xml`). Validates regular path/bytes via `_fs`; fails closed (`ExtractionFailure`, `typed_target_mismatch` / `invalid_encoding`) on NUL or binary control bytes (`0x00..0x08`), non-UTF-8 sequences without inserting `\ufffd` (`SC-06(a)`), binary/compressed magic prefixes (`%PDF-`, `PK`, `.gz`/`.bz2`/`.xz`, `.rar`, `.tar`, OLE2), and structured markup prologs (`<!DOCTYPE`, `<html`, `<?xml`); computes `TextSpan`s via `_spans` and emits `PlainText` (`usable` or `empty_static` under `allow_empty_static`).

4. **Bottom-Up Opt-In Stateless Helpers (`_fs`, `_zip`, `_xml`, `_spans`)** *(imported strictly downward; never call adapters or each other)*
   - **`_fs`:** Atomic POSIX `O_NOFOLLOW | O_NONBLOCK`, `S_ISREG`, and `fstat(fd)` `st_size <= max_input_bytes` check before reading (or zero-copy `bytes` cap check), preserving inode-pinned seekable file descriptors for streaming ZIP/XLSX (`<= 128 MiB` heap on `bd045912.zip`, `267.57 MB`).
   - **`_zip` (`stdlib zipfile`):** Measured decompressed-byte & expansion-ratio checks (`SC-02`), entry path normalization rejecting traversal (`..`), drive prefixes, NUL bytes, symlinks, and case-insensitive collisions (`SC-03`), archive-wide encryption failure (`SC-13`), central-directory OOXML package marker check, and centralized bounded Hop-2 member streaming + `expected_sha256` digest check (`SC-37`) for `sniff`, `docx`, `xlsx`, `pptx`, and `zip`.
   - **`_xml` (`lxml.etree`):** Hardened parser and single-pass `iterparse` factories (`resolve_entities=False`, `load_dtd=False`, `no_network=True`, prolog `<!DOCTYPE>` blocking per `ADR-002` `SC-04`) plus an optional stateless `docProps` core/app XML metadata reader usable independently by `docx`, `xlsx`, and `pptx`.
   - **`_spans`:** Pure framing-free span calculator computing contiguous `TextSpan` slices (`utf8_bytes` or `unicode_codepoints`) excluding synthetic banners (`[Page N]\n`, `SC-19(b)`, `SC-38`).
   - **Deletion-first invariant:** Opt-in stateless helpers honor `ADR-002`'s container/XML hardening boundary without introducing any common top-level pipeline or forcing `pdf`/`html`/`xml`/`text` to depend on unused subsystems (`zipfile` or `lxml`).

5. **Pure Leaf Value Structs (`doc_extract.types`, zero behavior/routing logic)**
   - Owns **only** shared passive value dataclasses: `ExtractionFailure`, `DocumentMetadata` (`declared`, `computed`, `governance_labels` partitions + safe immutable helper to merge optional upstream `unwrap`/`sniff` telemetry notices), `CoverageGap`, `EmbeddedArtifact`, and `TextSpan`. Zero outer `Document` wrapper, zero format union, zero shared adapter base class.

---

## Independent adapter capabilities, optional extras, and native projections

| Module (`doc_extract.*`) | Optional Extra | Opt-In Helpers + External Deps | Native Return Type (+ `ExtractionFailure`) | Applicable Normative Table 2 Outcomes | Native Projections Provided (`OPD-3`) | Adapter-Owned Hop-2 Pull (`SC-37`) |
|---|---|---|---|---|---|---|
| `doc_extract.unwrap` | Core (`stdlib`) | `_fs`, `types`; `gzip`, `bz2`, `lzma` | `UnwrapResult` | `n/a` (fail closed or bounded stream) | `n/a` | `n/a` |
| `doc_extract.sniff` | Core (`stdlib`) | `_fs`, `_zip`, `types` | `SniffResult` | `n/a` (Normative Table 1 intake) | `n/a` | `n/a` |
| `doc_extract.pdf` | `[pdf]` | `_fs`, `_spans`, `types`; `pypdf`, `cryptography`, `pypdfium2` | `PdfDocument` *(owns `PageRecord`)* | `usable`, `partial`, `needs_ocr`, `empty_static` *(fails closed under `fail_on_unusable`)* | `plain_reading_order` (zero `#`/`**`), `canonical_structured`, `markdown` + `TextSpan`s | `pdf.extract_attachment` (`/EmbeddedFiles`) |
| `doc_extract.html` | `[html]` | `_fs`, `_spans`, `types`; `lxml` (`lxml.html`) | `HtmlDocument` *(owns `HtmlPageRecord`, `StructuredFact`)* | `usable`, `partial`, `needs_render`, `empty_static` *(fails closed under `fail_on_unusable`)* | `primary_article` (`OPD-3`), `canonical_structured`, `plain_reading_order`, `markdown` + `TextSpan`s | `html.extract_iframe_srcdoc` (`<iframe srcdoc>`) |
| `doc_extract.docx` | `[docx]` / `[ooxml]` | `_fs`, `_zip`, `_xml`, `_spans`, `types`; `lxml` (`lxml.etree`) | `DocxDocument` | `usable`, `partial`, `empty_static` | `plain_reading_order`, `canonical_structured`, `markdown` (`w:del` suppressed) + `TextSpan`s | `docx.extract_embedding` (`word/embeddings/*`) |
| `doc_extract.xlsx` | `[xlsx]` / `[ooxml]` | `_fs`, `_zip`, `_xml`, `_spans`, `types`; `lxml` (`iterparse`) | `XlsxWorkbook` | `usable`, `partial`, `empty_static` | Clean TSV/table reading text, `markdown` tables (`hidden`/`very_hidden` suppressed) + `TextSpan`s | `None` |
| `doc_extract.pptx` | `[pptx]` / `[ooxml]` | `_fs`, `_zip`, `_xml`, `_spans`, `types`; `lxml` (`lxml.etree`) | `PptxDeck` | `usable`, `partial`, `empty_static` (`SC-24`) | Slide reading order + notes, `markdown` slides (`show="0"` suppressed) + `TextSpan`s | `pptx.extract_embedding` (`ppt/embeddings/*.xlsx`) |
| `doc_extract.xml` | `[xml]` | `_fs`, `_xml`, `_spans`, `types`; `lxml` (`lxml.etree`) | `XmlDocument` | `usable`, `partial`, `empty_static` | Ordered XML element text, canonical/structured text + `TextSpan`s | `None` |
| `doc_extract.zip` | Core (`stdlib`) | `_fs`, `_zip`, `types`; `zipfile` | `ZipInventory` | `partial` *(only; immune to `fail_on_unusable`)* | Inventory role summary & member list text | `zip.extract_member` (entries, SHA-256 verified) |
| `doc_extract.text` | Core (`stdlib`) | `_fs`, `_spans`, `types` | `PlainText` | `usable`, `empty_static` | Normalized strict UTF-8 text + `TextSpan`s | `None` |

### Architectural alternatives evaluated

| Candidate Architecture | Isolation & Dependency Weight | Safety & Consumer Workflow Support | Verdict |
|---|---|---|---|
| **Independent Format Adapters + Composable Primitives (`ARCH-001`, Selected)** | Zero common intake/envelope/projection boundary, zero cross-adapter imports, per-format extras (`[pdf]` without `lxml`, `zip`/`text` zero third-party deps), native result models & projections per format (`primary_article` strictly HTML) | Known callers import 1 module directly; mixed callers explicitly compose `unwrap_single_layer -> sniff_format -> match -> adapter`; tiny opt-in `_fs`/`_zip`/`_xml`/`_spans` helpers satisfy `ADR-002` hardening | **Selected** — maximum decoupling with clean composition for mixed callers. |
| **Option C: Shared Entry/Admission + Shared `Document[FormatPayload]` & 4-View Matrix (Prior Iteration)** | Decouples internal parser implementations but still forces every caller through 2 shared boundary layers, 1 union envelope, and 1 cross-format view matrix | Simplifies caller orchestration into `extract()`, **but** locks independent formats behind shared admission/envelope abstractions and awkward cross-format projections | **Rejected** — unnecessary shared boundaries around naturally independent adapters. |
| **Zero Shared Code / Duplicate Security Checks in Every Adapter** | Complete source-level isolation across modules | Forces re-implementing POSIX `O_NOFOLLOW`, ZIP bomb checks, and DOCTYPE blocking 5+ times and conflicts with `ADR-002` shared pre-parse hardening | **Rejected** — duplicates security code and violates `ADR-002`. |
| **Option A (`DocumentPart` AST) or External Subprocess / Wrapper DOM Layers** | Universal AST translation couples formats globally; wrapper/JVM layers add `~40%`–`3.16 GiB` overhead | Breaks `ADR-001`, `ADR-002`, `REQ-001-014`, and `ADR-004` | **Rejected** — unnecessary complexity and runtime failures. |

---

## Domain ownership and interaction behavior

Domain concepts are defined authoritatively in [REQUIREMENTS-001 Domain Concepts](../requirements/requirements-001-document-extraction.md#conceptual-domain-model). Ownership without shared outer boundaries (Priority 3):

| Domain Concept (`REQUIREMENTS-001`) | Authoring / Producing Component | Enforcing / Owning Module | Key Independent-Adapter Invariant |
|---|---|---|---|
| `UnwrapResult` & `SniffResult` | `doc_extract.unwrap` & `doc_extract.sniff` | Standalone intake utilities (consumed by mixed callers) | Never invoke format adapters; forward bounded streams + computed notices cleanly. |
| Eight Native Results (`PdfDocument`, ..., `ZipInventory`) | Matching `doc_extract.<format>` module | Same independent `doc_extract.<format>` module | Typed native structures, format-scoped Normative Table 2 `outcome`, and native projections; zero shared union or wrapper envelope. |
| `ExtractionFailure` | `unwrap`, `sniff`, or matching `doc_extract.<format>` | `doc_extract.types` (schema) + calling module | Returned cleanly on safety/signature/access/decode/budget/`fail_on_unusable` failure; zero synthetic body text. |
| `DocumentMetadata` | Each `doc_extract.<format>` (plus forwarded `unwrap`/`sniff` notices) | `doc_extract.types` (3-partition invariant) + owning adapter | Untrusted declared metadata isolated cleanly from computed telemetry and governance labels. |
| `PageRecord` / `HtmlPageRecord` | `doc_extract.pdf` / `doc_extract.html` | Independent `pdf` and `html` modules (separate structs) | Zero cross-import; `PdfDocument` decouples logical cross-page tables cleanly (`SC-16`). |
| `StructuredFact` | `doc_extract.html` | `doc_extract.html` (`HtmlDocument`) | Scale, sign polarity, `fixed-zero`, multiple facts/cell, `ix:continuation` chains, isolated `<ix:hidden>`/`<ix:exclude>`. |
| `EmbeddedArtifact` | `pdf`, `html`, `docx`, `pptx`, `zip` adapters | Producing adapter's Hop-2 function (`extract_member`, `extract_embedding`, `extract_attachment`, `extract_iframe_srcdoc`) | Flat Hop-1 descriptors paired with bounded, SHA-256-verified Hop-2 reader in the owning format module (`SC-37`). |
| `CoverageGap` | `doc_extract.<format>` adapters | `doc_extract.types` + owning adapter | `omission` (`~1%` rasters, `/StrikeOut`), `suppression_summary`, `obfuscated_contact` (`ADR-003`), `budget_limit` (`OPD-2`). |
| `TextSpan` | Format-native text projections + `_spans` | Opt-in `_spans` + owning text-bearing adapter | Excludes `[Page N]\n` synthetic framing from UTF-8 byte/codepoint offsets (`SC-19(b)`, `SC-38`). |

### Usage flows, Hop-2 member retrieval, and direct PDF execution order

For Priority 4 intake branching, [REQUIREMENTS-001](../requirements/requirements-001-document-extraction.md#conceptual-domain-model) defines the standalone direct vs `unwrap_single_layer -> sniff_format -> adapter` flowchart and Normative Tables 1 & 2.

Two interaction sequences depend strictly on execution order (Priority 5):

1. **Direct invocation vs caller-composed `unwrap -> sniff -> adapter` pipeline and format-owned Hop-2 pull (`SC-07`, `SC-10`, `SC-11`, `SC-37`):** Shows that format adapters never call `unwrap` or `sniff` internally, enforce their own bounds/signature fail-closed, accept optional upstream intake provenance, and own their Hop-2 member retrieval independently:

```mermaid
sequenceDiagram
    participant C as Caller (Direct or Mixed)
    participant U as doc_extract.unwrap
    participant S as doc_extract.sniff
    participant A as doc_extract.<format> Adapter
    participant H as Opt-In Helpers (_fs/_zip/_xml/_spans)

    alt Case A: Single-format caller calls one independent adapter directly
        C->>A: extract_<format>(source, policy)
        A->>H: _fs open O_NOFOLLOW + fstat / raw bytes cap
        H-->>A: Safe fd/bytes or ExtractionFailure
        A->>A: Check target byte signature, markers, access, decode (fail closed on wrong format or raw .gz)
        opt Format needs ZIP, XML, or TextSpans
            A->>H: Streaming _zip / hardened _xml / framing-free _spans
            H-->>A: Validated streams/spans or ExtractionFailure
        end
        A-->>C: Native result (PdfDocument, HtmlDocument, ...) or ExtractionFailure
    else Case B: Mixed caller explicitly composes unwrap -> sniff -> adapter
        C->>U: unwrap_single_layer(source, declared_hint, policy)
        U->>H: _fs validate regular source
        alt Single-stream wrapper (.gz / .bz2 / .xz)
            U->>U: Stream bounded 1-layer unwrap, strip outer hint, check no nested .gz/.bz2/.xz prefix
            U-->>C: UnwrapResult(inner_bytes, remaining_hint, unwrap_notices) or ExtractionFailure (bomb/corrupt/nested wrap)
        else Not compressed wrapper
            U-->>C: UnwrapResult(original_bytes, remaining_hint, no_notices)
        end
        C->>S: sniff_format(unwrapped_bytes, remaining_hint, policy, upstream_notices=unwrap_notices)
        opt PK container signature
            S->>H: _zip central-directory OOXML vs ZIP marker inspect
            H-->>S: Container markers or security ExtractionFailure
        end
        S-->>C: SniffResult(target_format, combined_notices) or ExtractionFailure (raw .gz/.rar/disallowed/text-hint mismatch + notices)
        C->>C: match SniffResult.target_format
        C->>A: Caller invokes chosen doc_extract.<format>(unwrapped_bytes, upstream_notices=combined_notices)
        A->>H: _fs + format-needed _zip/_xml/_spans
        A-->>C: Native result or ExtractionFailure (both preserving forwarded upstream_notices)
    end

    opt Optional caller Hop-2 pull via owning format module (no auto-recursion)
        C->>A: zip.extract_member / docx.extract_embedding / pptx.extract_embedding / pdf.extract_attachment / html.extract_iframe_srcdoc
        A->>H: _fs regular source (+ _zip bounded member stream if ZIP/OOXML)
        A->>A: Verify REQ-001-002 caps + expected_sha256 digest
        A-->>C: Bounded verified member bytes or ExtractionFailure
    end
```

2. **Direct `doc_extract.pdf` preflight-before-extract order (`ADR-001`, `ADR-004`, `SC-05`, `SC-17`):** Notice the complete absence of any outer admission or envelope participant — callers talk directly to `doc_extract.pdf`, which checks `_fs` safety & `%PDF-` signature, runs `pypdf` (`cryptography`) security preflight ahead of `pypdfium2`, keeps `/Subtype /Image` streams undecoded (`SC-05`), and invokes zero rendering or OCR (`ADR-004`):

```mermaid
sequenceDiagram
    participant C as Direct or Mixed Caller
    participant PDF as doc_extract.pdf
    participant HS as _fs and _spans
    participant PYPDF as pypdf + cryptography Preflight
    participant PDFIUM as pypdfium2 Engine

    C->>PDF: extract_pdf(source, escalation_policy, upstream_notices)
    PDF->>HS: 1. Atomic O_NOFOLLOW + fstat cap (_fs) and %PDF- signature check
    alt Unsafe path, wrong signature, or raw .gz stream
        PDF-->>C: ExtractionFailure (zero synthetic body)
    else PDF bytes/stream admitted
        PDF->>PYPDF: 2. Inspect encryption (admit empty-pw owner lock vs fail closed user lock)
        alt User password required or corrupt trailer
            PYPDF-->>PDF: Access failure
            PDF-->>C: ExtractionFailure
        else Unlocked (with optional owner_permissions_notice)
            PDF->>PYPDF: 3. Check content-stream filters and decoded caps (keep /Subtype /Image undecoded per SC-05)
            alt Disallowed filter or non-image decoded cap exceeded
                PYPDF-->>PDF: Stream safety failure
                PDF-->>C: ExtractionFailure
            else Preflight safe
                PDF->>PYPDF: 4. Gather /EmbeddedFiles, /StrikeOut rects, /CropBox, Form-XObject raster/tiles
                PYPDF-->>PDF: Preflight annotations and structural coverage
                PDF->>PDFIUM: 5. Extract character/coordinate text (zero page rendering, zero OCR/VLMs)
                PDFIUM-->>PDF: Digital spans filtered by /StrikeOut and /CropBox
                PDF->>HS: 6. Compute framing-free TextSpans (_spans) and apply PDF Normative Table 2
                PDF-->>C: PdfDocument (or ExtractionFailure if raster_dominated under fail_on_unusable)
            end
        end
    end
```

---

## Runtime placement, trust boundaries, and model accounting

- **Runtime placement:** Every module runs strictly in-process inside the caller's Python runtime (`requires-python >= 3.11`) or a short-lived CLI process. Streaming ZIP and XLSX paths operate over `_fs`-validated inode-pinned file descriptors (`<= 128 MiB` heap on `bd045912.zip`, `267.57 MB`) via `zipfile` and `lxml.etree.iterparse` (`OPD-2`), with zero servers, zero subprocesses (`REQ-001-014`), zero persistent caches (`Exclusion #1`), and zero Hop-2 temp files.
- **Explicit model coverage accounting (`models.md` Priorities 1–9):**
  - Included or reused: Priority 2 (`C4Context`), Priority 1 (boundary-free acyclic module dependency `flowchart`), Priority 3 (Independent Native Result & Leaf Ownership mapping reusing `REQUIREMENTS-001`'s `classDiagram`), Priority 4 (reusing `REQUIREMENTS-001`'s direct vs composed `flowchart`), Priority 5 (2 order-critical `sequenceDiagram`s), Priority 8 (reusing `REQUIREMENTS-001` Normative Tables 1 & 2).
  - Justifiably omitted (`n/a`): Priority 6 (`stateDiagram-v2` — stateless single-shot functions and bounded Hop-2 readers), Priority 7 (`C4Deployment` — importable in-process Python package collection and thin CLI), Priority 9 (`timeline` — offline deterministic execution).

### Core trust boundaries

1. **Bottom-up filesystem & stream boundary (`_fs`, `_zip`, `_xml`):** `O_NOFOLLOW | O_NONBLOCK`, `S_ISREG`, and `fstat` size-before-read (`_fs`); measured expansion ratios, traversal/symlink/collision rejection, archive-wide encryption failure, and centralized Hop-2 SHA-256 verification (`_zip`); `resolve_entities=False`, `load_dtd=False`, `no_network=True`, prolog `<!DOCTYPE>` rejection (`_xml`).
2. **Composable intake & per-adapter signature boundary (`unwrap`, `sniff`, and each `doc_extract.<format>`):** `unwrap_single_layer` decompresses at most one bounded `.gz`/`.bz2`/`.xz` layer; `sniff_format` routes via Normative Table 1; every independent `doc_extract.<format>` verifies its own target byte signatures / OOXML markers fail-closed (never crossing formats or decompressing `.gz` implicitly).
3. **PDF preflight & non-decompression boundary (`doc_extract.pdf`):** Keeps image XObject streams undecoded (`SC-05`), filters `/StrikeOut` and off-`/CropBox` text by coordinates, and excludes all page rendering or OCR/VLM execution (`ADR-004`).
4. **HTML byte-decoding, container-role & fail-safe boundary (`doc_extract.html`):** Runs 5-step strict byte decoding + UTF-16/32 anti-spoofing (`SC-06`) ahead of `lxml.html` (`ADR-002`), classifies semantic chrome and regulatory disclaimers before prose flattening (`ADR-003`), failing safe to undecoded `obfuscated_contact` (`partial`) on ambiguity.
5. **Leaf metadata & span-offset boundary (`doc_extract.types`, `_spans`):** `DocumentMetadata` isolates declared properties from computed/forwarded telemetry and governance labels; deleted revisions and hidden sheets/slides stay excluded from default projections with disclosures; synthetic banners stay excluded from `TextSpan` offsets (`SC-19(b)`).

---

## Technology authority and open design decisions

| Main Technology | Owning Module(s) & Architectural Role | Governing Authority | Status | Explicitly Excluded Alternatives (`ADR-001`–`ADR-004`) |
|---|---|---|---|---|
| `pypdf` + `cryptography` | `doc_extract.pdf` preflight: AES-256/RC4 access, filter allowlists, undecoded image scan, `/StrikeOut`, `/CropBox`, `/EmbeddedFiles`, Form-XObject metadata | [ADR-001](../decisions/adr-001-pdf-extraction-stack.md) | `accepted` | Plain `pypdf` text extraction (`109/114` checks, `/CropBox` & StrikeOut failures); `PyMuPDF` (`AGPL-3.0`) |
| `pypdfium2` | `doc_extract.pdf` digital text & coordinate extraction; zero page rendering or OCR | [ADR-001](../decisions/adr-001-pdf-extraction-stack.md), [ADR-004](../decisions/adr-004-pdf-visual-omission-triage-policy.md) | `accepted` | `pdftotext` (`GPL-2.0`/subprocess), `kreuzberg`, `opendataloader-pdf` (JVM crashes), `pdfplumber`, `pdfminer.six`, `pymupdf4llm`, `markitdown`, `docling`, OCR/VLMs (`ocrmac`, `docling-layout-heron`, `RapidOCR`, `tesseract`, MLX VLMs) |
| `lxml` (`lxml.html`) | `doc_extract.html` DOM traversal (static dynamic HTML, SSR, shadow DOM, `iframe srcdoc`, iXBRL `StructuredFact`s, `HtmlPageRecord`) | [ADR-002](../decisions/adr-002-html-and-ooxml-parsing-stack.md) | `accepted` | `selectolax`, `resiliparse`, `beautifulsoup4`, `markdownify`, `html5lib`, `justhtml`, `trafilatura`, `readability-lxml`, `markitdown`, `kreuzberg` |
| `lxml` (`lxml.etree` + `iterparse`) | `_xml` + independent `doc_extract.docx`, `doc_extract.pptx`, `doc_extract.xml`, and single-pass streaming `doc_extract.xlsx` | [ADR-002](../decisions/adr-002-html-and-ooxml-parsing-stack.md) | `accepted` | `python-docx`, `openpyxl`, `python-calamine`, `python-pptx`, `mammoth`, `markitdown`, `kreuzberg` |
| Python stdlib (`zipfile`, `gzip`, `bz2`, `lzma`, POSIX `os`/`stat`, `argparse`) | `unwrap_single_layer`, `sniff_format`, `_fs`, `_zip`, `doc_extract.zip` (`ZipInventory` + `extract_member`), `doc_extract.text` (`PlainText`), thin CLI | [REQUIREMENTS-001](../requirements/requirements-001-document-extraction.md), [ADR-002](../decisions/adr-002-html-and-ooxml-parsing-stack.md) | `accepted` | External `.rar`/`.tar` binaries; stateful temp caches; `[cli]` corpus cache in bootstrap `README.md` |
| Pure-Python `data-cfemail` XOR codec | `doc_extract.html` boilerplate-scoped Cloudflare contact decode (chrome landmarks + standalone regulatory disclaimers) with fail-safe omission | [ADR-003](../decisions/adr-003-html-contact-obfuscation-policy.md) | `accepted` | Global `data-cfemail` decode (breaks `TF-68`); uniform gap-only across NSM disclaimers |

### Open downstream design parameters (`docs/designs/`)

- **Packaging & optional extras:** Exact `pyproject.toml` extras matrix (`[pdf]`, `[html]`, `[docx]`, `[xlsx]`, `[pptx]`, `[ooxml]`, `[xml]`, `[all]`, keeping core stdlib `unwrap`, `sniff`, `zip`, `text` dependency-free and zero visual-triage extras per `ADR-004`), applied only upon design acceptance (`Explicit Exclusion #5`).
- **`OPD-2` numeric limits:** Exact default spreadsheet row/cell truncation budgets and opt-in streaming thresholds on `XlsxWorkbook` (dependency `lxml.etree.iterparse` over `_zip` streams is settled in `ADR-002`).
- **`OPD-3` native projection defaults:** Default plain-text table layout formatting across text-bearing adapters, default `utf8_bytes` vs `unicode_codepoints` span coordinate basis in `_spans`, and numeric chrome-filtering thresholds for `HtmlDocument.primary_article`.
- **`OPD-4` framework script JSON:** Allowlisted opt-in script JSON payload types beyond JSON-LD, byte caps, and `DocumentMetadata` vs `HtmlDocument.passive_scripts` field mapping.
- **Format-level design mechanics:** Exact `64 MiB`/`2,000,000`-byte/`<= 2px`/tile numeric heuristics noted in `ADR-001`, `ADR-003` DOM disclaimer-matching predicates and `DocumentMetadata` decode provenance field names, and `EmbeddedArtifact` locator shapes per Hop-2 owning format (`zip`, `docx`, `pptx`, `pdf`, `html`).
- **Verification & bootstrap alignment deferred from `REQUIREMENTS-001`/`ADR-004`:** Updating `tests/evaluation/catalog_real_world.py`'s `14` pre-alignment `TD-1-PDF` `expected_outcome="usable"` entries (`evaluation-suite.md` `OPD-1` note), aligning stale envelope/dispatcher references in `docs/verification/evaluation-suite.md` (`TD-6-ARCHIVE-XML` `extract_member` -> per-adapter Hop-2 pulls, `TD-7-SERIALIZATION` -> `_spans` + native projections, and `Part C` `Envelope` -> native results), and replacing bootstrap `README.md`/`src/doc_extract/cli.py`/`pyproject.toml` placeholders upon design acceptance (`Explicit Exclusion #5`).

---

## Architecture verification and dependency order

Downstream technical design and implementation follow strict bottom-up ordering with zero cycles and zero cross-adapter coupling:

1. **Wave 1 — Pure leaf structs, bottom-up helpers, and standalone intake utilities:** Implement `doc_extract.types` (pure leaf value structs only), bottom-up stateless helpers (`_fs`, `_zip`, `_xml`, `_spans`), and standalone composable `doc_extract.unwrap` + `doc_extract.sniff` (Normative Table 1) with zero adapter dependencies.
2. **Wave 2 — Eight completely independent format modules (implementable in any order or standalone extras; zero cross-adapter imports):** Implement `doc_extract.pdf` (`[pdf]` + `extract_attachment`), `doc_extract.html` (`[html]` + `ADR-003` + `extract_iframe_srcdoc`), `doc_extract.docx` (`extract_embedding`), `doc_extract.xlsx` (`iterparse`), `doc_extract.pptx` (`extract_embedding`), `doc_extract.xml`, `doc_extract.zip` (`ZipInventory` + `extract_member`), and `doc_extract.text` independently against `TD-1`..`TD-6`.
3. **Wave 3 — Thin CLI composition & repository alignment:** Wire `src/doc_extract/cli.py` to compose Wave-1 and Wave-2 modules, define `pyproject.toml` optional extras (`ADR-004` visual-triage excluded), update `README.md`/`AGENTS.md` (`Explicit Exclusion #5`), and align `tests/evaluation/catalog_real_world.py` (`14` `TD-1-PDF` entries) plus `docs/verification/evaluation-suite.md` (`OPD-1`, `TD-6-ARCHIVE-XML`, `TD-7-SERIALIZATION`, `Part C`) to independent native outputs.

**Architectural verification obligations:** Verify acyclic module imports matching the DAG above (specifically proving zero edges between `unwrap`, `sniff`, and any of the eight Wave-2 adapters, and zero `zipfile`/`lxml` imports in `doc_extract.pdf` or `doc_extract.text`), strict `mypy` (`strict = true`, `disallow_any_explicit = true`), zero un-ADR'd dependencies, strict preservation of `Explicit Exclusions #1`–`#5`, and full four-layer diagram verification.
