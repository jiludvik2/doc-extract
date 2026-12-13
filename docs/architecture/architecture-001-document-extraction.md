---
type: architecture
id: ARCH-001
status: accepted
revision: 1
accepted_on: "2026-12-13"
acceptance_ref: "PR #8 (commit 1640db0d4848dc0955b12b5fff8e895b376b929d) and explicit user approval on 2026-12-13"
---

# ARCH-001: Independent-Adapter Document Extraction Architecture

## Purpose, scope, and architectural invariants

`doc-extract` provides one offline, deterministic, in-process Python repository organized as **eight completely independent peer format modules** (`doc_extract.pdf`, `doc_extract.html`, `doc_extract.docx`, `doc_extract.xlsx`, `doc_extract.pptx`, `doc_extract.xml`, `doc_extract.zip`, `doc_extract.text`), paired with **standalone composable intake utilities** (`doc_extract.unwrap.unwrap_single_layer` and `doc_extract.sniff.sniff_format`) and **opt-in bottom-up stateless security helpers ONLY** (`_security.error`, `_security.fs`, `_security.zip`, `_security.xml`), alongside a thin single-file CLI consumer (`src/doc_extract/cli.py`).

`status: accepted` (revision 1) alongside [REQUIREMENTS-001](../requirements/requirements-001-document-extraction.md) (`ADR-001`–`ADR-004` are `accepted`). It enforces complete format independence:

- **Zero cross-adapter code sharing other than `_security.*`:** There is **no** common outer envelope (`Document`), **no** universal AST, **no** `doc_extract.types` module, **no** shared `_spans` helper, **no** shared `docProps` metadata parser inside `_security`, **no** centralized `extract_member` hub across formats, and **no** `upstream_notices` forwarding parameter anywhere.
- **Standalone composable intake:** `unwrap_single_layer` and `sniff_format` sit outside the format modules without importing them (and without importing each other). Known callers invoke a single `doc_extract.<format>` module directly (`funding-data`, `signal-works`, `deck-builder`); mixed callers (`MarketData`, `SecurityEvidence`, `agentic-skills`, CLI) explicitly compose `unwrap_single_layer -> sniff_format -> match target_format -> doc_extract.<format>` and retain `unwrap` / `sniff` notices themselves alongside the adapter's native output.
- **Self-contained peer ownership:** Each format module validates its own regular source (`_security.fs`), byte signatures/package markers, and access constraints directly (failing closed on wrong-format bytes or un-unwrapped `.gz` streams), catches `SecurityError` locally into its own typed `*Failure`, owns its own `*Options`, `*Metadata`, `*Gap`, child artifact descriptors, local framing-free `*Span` computation, format-natural projections, Format-scoped Normative Table 2 classifications, and bounded Hop-2 member reader.

## System context

```mermaid
C4Context
    title System Context — Composable doc-extract Boundary and External Owners

    Person(single_caller, "Direct Format Caller", "funding-data, signal-works, deck-builder calling one format module")
    Person(mixed_caller, "Mixed-Input Caller & CLI", "MarketData, SecurityEvidence, agentic-skills composing unwrap -> sniff -> adapter")

    System(doc_extract, "doc-extract (In-Process Package & Thin CLI)", "Standalone unwrap/sniff + 8 100%-independent format modules over opt-in _security.* helpers")

    System_Ext(consumer_ops, "Consumer Pipeline Boundaries", "HTTP fetch, Playwright DOM render, OCR engines, corpus manifests, assent/paywall gates")
    System_Ext(local_fs, "Local Filesystem", "Read-only regular files validated via O_NOFOLLOW + fstat (_security.fs)")

    Rel(single_caller, doc_extract, "Calls doc_extract.<format> directly (no unwrap/sniff)")
    Rel(mixed_caller, doc_extract, "Composes unwrap -> sniff -> match -> adapter; retains notices externally")
    Rel(doc_extract, local_fs, "Reads regular files atomically")
    Rel(mixed_caller, consumer_ops, "Owns fetching, rendering, OCR, corpus manifests, admissibility gates")
    UpdateLayoutConfig($c4ShapeInRow="2", $c4BoundaryInRow="1")
```

## Responsibilities and module DAG

Every public module in `doc-extract` is an independent top-level peer sitting solely above stateless opt-in security helpers (`_security.error`, `_security.fs`, `_security.zip`, `_security.xml`). Keeping `_security/__init__.py` empty of eager imports prevents third-party dependency leakage (`lxml` stays isolated to runtime paths using `_security.xml` or `lxml.html`). Removing all horizontal format coupling yields a strictly acyclic module DAG (`check_mermaid.py --acyclic`) with **zero edges between `unwrap`, `sniff`, or any of the eight format adapters**:

```mermaid
flowchart LR
    CLI["src/doc_extract/cli.py (thin CLI composer)"]

    subgraph Intake["Standalone Intake Peers (core stdlib)"]
        direction TB
        Unwrap["doc_extract.unwrap (core stdlib)"]
        Sniff["doc_extract.sniff (core stdlib)"]
    end

    subgraph Adapters["Eight Independent Format Modules (0 cross-imports, 0 shared types/_spans)"]
        direction TB
        PDF["doc_extract.pdf ([pdf])"]
        HTML["doc_extract.html ([html])"]
        TXT["doc_extract.text (core stdlib)"]
        ZIP["doc_extract.zip (core stdlib)"]
        DOCX["doc_extract.docx ([docx]/[ooxml])"]
        XLSX["doc_extract.xlsx ([xlsx]/[ooxml])"]
        PPTX["doc_extract.pptx ([pptx]/[ooxml])"]
        XML["doc_extract.xml ([xml])"]
    end

    subgraph Security["Bottom-Up Opt-In Security Helpers ONLY (_security.*)"]
        direction TB
        SecFS["opt-in _security.fs (POSIX O_NOFOLLOW/fstat)"]
        SecZip["opt-in _security.zip (hardened zipfile + SHA-256)"]
        SecXml["opt-in _security.xml (prolog guard + lxml)"]
    end

    SecErr["_security.error (SecurityError)"]

    CLI --> Unwrap
    CLI --> Sniff
    CLI --> PDF
    CLI --> HTML
    CLI --> TXT
    CLI --> ZIP
    CLI --> DOCX
    CLI --> XLSX
    CLI --> PPTX
    CLI --> XML

    Unwrap --> SecFS
    Sniff --> SecFS
    Sniff --> SecZip

    PDF --> SecFS
    HTML --> SecFS
    TXT --> SecFS

    ZIP --> SecFS
    ZIP --> SecZip

    XML --> SecFS
    XML --> SecXml

    DOCX --> SecFS
    DOCX --> SecZip
    DOCX --> SecXml

    XLSX --> SecFS
    XLSX --> SecZip
    XLSX --> SecXml

    PPTX --> SecFS
    PPTX --> SecZip
    PPTX --> SecXml

    SecFS --> SecErr
    SecZip --> SecErr
    SecXml --> SecErr
```

### Module responsibilities and isolation guarantees

1. **Standalone Composable Intake (`doc_extract.unwrap`, `doc_extract.sniff`) — core stdlib only, zero adapter imports:**
   - **`doc_extract.unwrap.unwrap_single_layer`:** Accepts `(source, *, declared_hint=None, options=None)`, validates regular path or bytes via `_security.fs`, inspects `.gz`/`.bz2`/`.xz` wrapper streams, decompresses **at most one** bounded layer under expansion-ratio and byte caps without full buffering, strips any outer compression component from `declared_hint` into `remaining_hint`, peeks the unwrapped stream prefix to fail closed immediately on nested compression wrappers (`nested.html.gz.gz`, `SC-11`), and returns `UnwrapResult(payload, wrapper, remaining_hint, compression_notice)` or `UnwrapFailure` on bomb, corrupt wrapper, nested wrap, or unsafe regular path. Never imports `sniff` or any format adapter.
   - **`doc_extract.sniff.sniff_format`:** Accepts `(source, *, declared_hint=None, options=None)`, validates regular path or bytes via `_security.fs` (and central-directory/macro-first OOXML package markers via pure-Python `_security.zip.classify_pk_container` when `PK` magic matches — zero `lxml`), evaluates Normative Table 1 (`hit_policy=unique`) against byte signatures, `declared_hint`, and caller policy exclusions (`.doc`, `.docm`/`.xlsm`/`.pptm`, disabled standalone XML, plain-text HTTP error bodies under binary hints, `.rar`/`.tar` `unsupported_archive`, un-unwrapped `single_stream_compressed` via `requires_unwrap`), returning `SniffResult(target_format, remaining_hint, hint_mismatch_notice)` or `SniffFailure`. Never imports `unwrap` or any format adapter.

2. **Eight Independent Format Modules (`doc_extract.<format>`):**
   Each format module depends strictly downward only on the opt-in `_security.*` modules it needs, validates its own target signature/markers/access controls fail-closed (never auto-unwrapping raw `.gz` or cross-dispatching sibling formats), translates caught `SecurityError` into its own typed `*Failure`, owns its own `*Metadata`, `*Gap`, child artifact descriptors, framing-free `*Span` computation, natural projections, and Format-scoped Normative Table 2 classification:
   - **`doc_extract.pdf` (`[pdf]` -> `pypdf` + `cryptography`, `pypdfium2` -> `PdfDocument` | `PdfFailure`, Hop-2 `extract_attachment`):** Imports `_security.fs` and `_security.error` only (no `lxml`, no `_security.zip`). Verifies `%PDF-` signature before `pypdf` preflight and `pypdfium2`; unlocks empty-password owner PDFs with computed `owner_permissions` inside `PdfMetadata` vs user-lock `PdfFailure` (`SC-17`); enforces non-image `/Filter` allowlists & `64 MiB` decoded caps leaving `/Subtype /Image` undecoded (`SC-05`); collects `/EmbeddedFiles` (`PdfAttachment` + `extract_attachment`), `/StrikeOut` rects, `/CropBox`, and Form-XObject raster/tile metadata; extracts Markdown-free multi-column `plain_reading_order` and clean structured text (`SC-15`), `PageRecord` physical pages decoupled from logical cross-page `PdfTable`s (`SC-16`), rotated tables, kerning, unit qualifiers, native UTF-8/codepoint `PdfSpan`s excluding `[Page N]\n`, and `PdfDocument.outcome` (`usable`, `partial`, `needs_ocr`; `PdfFailure` under `fail_on_unusable`, `ADR-004`). Zero page rendering or OCR/VLMs.
   - **`doc_extract.html` (`[html]` -> `lxml` -> `HtmlDocument` | `HtmlFailure`, Hop-2 `extract_iframe_srcdoc`):** Imports `_security.fs` and `_security.error` only (no `_security.zip`, no `_security.xml`). Fails closed (`HtmlFailure`, `typed_target_mismatch`) on known non-HTML magic prefixes (`%PDF-`, `PK`, `.gz`/`.bz2`/`.xz`, RAR/tar/OLE2, and standalone non-HTML `<?xml` root elements lacking HTML/XHTML namespaces, while preserving valid XHTML `<?xml ...?>` + `<!DOCTYPE html` / `xmlns="http://www.w3.org/1999/xhtml"` per `ADR-002`). Owns pre-parse 5-step byte decoding + UTF-16/32 anti-spoofing (`SC-06`, stripping leading `<?xml ...?>`, network-off HTML/XHTML prologs before `lxml.html` per `ADR-002` #2), traverses `lxml.html` DOM for SSR `$RC` payloads vs unhydrated `<template id="B:*">` (`needs_render`), 3-way `<noscript>`, open vs closed/inert shadow `<template>`, JSON-LD + opt-in passive JSON (`OPD-4`), `<iframe srcdoc>` (`HtmlIframeArtifact` + `extract_iframe_srcdoc`), `HtmlOptions.dom_origin="browser_rendered_dom"` caveats inside `HtmlMetadata`, fixed-canvas `pdf2htmlEX` base64 stripping + native `HtmlPageRecord`s + kerning words, `StructuredFact` iXBRL overlays (scale, sign, `fixed-zero`, multiple facts/cell, `ix:continuation` chains, isolated `<ix:hidden>`/`<ix:exclude>`), pre-flattening `ADR-003` boilerplate `data-cfemail` XOR decode vs substantive `obfuscated_contact` (`partial`), native `primary_article` (`OPD-3`), clean structured/Markdown views, native `HtmlSpan`s, and `HtmlDocument.outcome` (`usable`, `partial`, `needs_render`).
   - **`doc_extract.docx` (`[docx]` / `[ooxml]` -> `lxml` -> `DocxDocument` | `DocxFailure`, Hop-2 `extract_embedding`):** Imports `_security.fs`, `_security.zip`, `_security.xml`, `_security.error`. Verifies DOCX package markers (`[Content_Types].xml`, `word/document.xml`), parses its own `docProps/core.xml` locally, walks `word/*.xml` directly via hardened `lxml.etree` for section-scoped 6-slot headers/footers (`is_linked_to_previous`, ignoring header XML numbering), `w:ins`/`w:del` revisions, `mc:AlternateContent` (`Choice`) dedup, nested cell tables, comments/footnotes (dropping `separator` `id=-1, 0`), Hop-1 `word/embeddings/*` `DocxEmbedding`s + `extract_embedding`, clean reading/Markdown views (suppressing `w:del` with `DocxGap` disclosure), and native `DocxSpan`s.
   - **`doc_extract.xlsx` (`[xlsx]` / `[ooxml]` -> `lxml` -> `XlsxWorkbook` | `XlsxFailure`):** Imports `_security.fs`, `_security.zip`, `_security.xml`, `_security.error`. Verifies XLSX package markers, parses its own `docProps` and `LabelInfo.xml` sensitivity labels into `XlsxMetadata`, streams worksheets & shared strings via single-pass `lxml.etree.iterparse` directly over `_security.zip` streams from inode-pinned fd (`<= 128 MiB` heap on massive containers) under `OPD-2` row/cell budgets (`budget_limit` `XlsxGap`), preserving unexecuted formulas + cached values, types, raw formats, `unrendered` basis, leading-zero strings, sentinels, `1900` serial `60`/`1904` epochs, hidden rows/cols, `visible`/`hidden`/`very_hidden` sheets, notes/threaded comments, ignored `<dimension>`, trimmed trailing blanks, clean TSV tabular projections (suppressing hidden sheets with `XlsxGap` disclosure), and native `XlsxSpan`s.
   - **`doc_extract.pptx` (`[pptx]` / `[ooxml]` -> `lxml` -> `PptxDeck` | `PptxFailure`, Hop-2 `extract_embedding`):** Imports `_security.fs`, `_security.zip`, `_security.xml`, `_security.error`. Verifies PPTX package markers (`ppt/presentation.xml`), parses its own `docProps/core.xml` & `docProps/app.xml` locally (isolating stale `app.xml` slide counts and dangling `<p14:sectionLst>` into `PptxMetadata`), traverses storage order vs `'9'` display labels, `show="0"` hidden slides, 0-slide masters (`allow_empty_static`), flattened `<p:grpSp>` groups, master chrome isolation, speaker notes, native chart XML + Hop-1 `ppt/embeddings/*.xlsx` `PptxEmbedding`s (`extract_embedding`), paired PNG+SVG icon consolidation, `<a:uFill>` color underlines, SmartArt/`<p:cxnSp>`/`<a:custGeom>` topology `PptxGap`s, clean slide projections (suppressing `show="0"` with disclosure), and native `PptxSpan`s.
   - **`doc_extract.xml` (`[xml]` -> `lxml` -> `XmlDocument` | `XmlFailure`):** Imports `_security.fs`, `_security.xml`, `_security.error` only (no `_security.zip`). Opt-in direct standalone XML adapter (`sniff_format` enforces caller `allow_standalone_xml=False` exclusions per `SC-09` prior to dispatch); verifies XML syntax and blocks `<!DOCTYPE>` via `_security.xml` (`SC-04`), emits clean XML tree structures, `XmlMetadata`, readable projections, and native `XmlSpan`s.
   - **`doc_extract.zip` (core stdlib only -> `ZipInventory` | `ZipFailure`, Hop-2 `extract_member`):** Imports `_security.fs`, `_security.zip`, `_security.error` only (zero third-party deps, zero `_security.xml`). Inspects any non-encrypted flat `.zip` container via `_security.zip` (including 0-entry archives with `empty_archive` `ZipGap` `SC-13`), classifies ESEF `canonical_report` vs `viewer_wrapper` candidates (`SC-12`), emits `ZipInventory` (`outcome="partial"`, immune to `fail_on_unusable`), provides flat `entries: tuple[ZipEntryArtifact, ...]`, readable inventory summary text, and serves bounded SHA-256-checked Hop-2 entries via `zip.extract_member()` (`SC-37`).
   - **`doc_extract.text` (core stdlib only -> `PlainText` | `TextFailure`):** Imports `_security.fs` and `_security.error` only (zero third-party deps). Fails closed (`TextFailure`, `typed_target_mismatch` / `invalid_encoding` / `invalid_utf8`) on NUL or binary control bytes (`0x00..0x08`, `0x0e..0x1f` excluding `\t`/`\n`/`\r`/`\f`), non-UTF-8 sequences without `\ufffd` (`SC-06(a)`), binary/compressed magic prefixes (`%PDF-`, `PK`, `.gz`/`.bz2`/`.xz`, `.rar`, `.tar`, OLE2), and structured markup prologs (`<!DOCTYPE`, `<html`, `<?xml`); computes native `TextSpan`s cleanly and emits `PlainText` (`usable` or `empty_static` under `allow_empty_static`).

3. **Bottom-Up Opt-In Stateless Security Helpers (`_security.*` ONLY)** *(imported strictly downward; never call adapters or sibling peer modules)*
   - **`_security.error`:** Defines `SecurityErrorCode` (strictly filesystem, ZIP container, and XML prolog security errors — zero format/domain codes) and `SecurityError(code, reason, detail)`, caught locally by callers and mapped to native `*Failure`.
   - **`_security.fs`:** Atomic POSIX `O_RDONLY | O_NOFOLLOW | O_NONBLOCK`, `S_ISREG`, and `fstat(fd)` `st_size <= max_input_bytes` check before reading (or zero-copy `bytes` cap check), preserving inode-pinned seekable file descriptors for streaming ZIP/XLSX (`<= 128 MiB` heap on `bd045912.zip`, `267.57 MB`).
   - **`_security.zip` (`stdlib zipfile`):** Internal `ZipLimits` budget struct (`<= 5` function parameters for Ruff `PLR0913`), measured decompressed-byte & expansion-ratio checks (`SC-02`), entry path normalization rejecting traversal (`..`), drive prefixes, NUL bytes, symlinks, and case-insensitive collisions (`SC-03`), archive-wide encryption failure (`SC-13`), macro-first pure-Python `[Content_Types].xml` + `*/vbaProject.bin` PK classifier `classify_pk_container` (zero `lxml` / zero `xml.etree`), and bounded Hop-2 member streaming + `expected_sha256` digest check (`SC-37`).
   - **`_security.xml` (`lxml.etree`):** Comment-safe `<!DOCTYPE`/`<!ENTITY` prolog scanner + hardened `XMLParser`/`iterparse` factories (`resolve_entities=False`, `load_dtd=False`, `no_network=True`, per `ADR-002` `SC-04`). Zero `docProps` parsing logic inside `_security`.

4. **Thin Single-File Consumer CLI (`src/doc_extract/cli.py`)**
   - Strictly optional consumer wiring `unwrap_single_layer -> sniff_format -> match -> doc_extract.<format>` (retaining `UnwrapResult`/`SniffResult` notices externally) or calling a caller-pinned `--format <name>` adapter directly (`--version`, `--help`, exit codes `0`/`1`/`2`).

## Independent adapter capabilities, optional extras, and native projections

| Independent Module | Extra | Downward Security Helper Deps & Parsing Deps | Native Result Struct (or Native `*Failure`) | Supported Outcome Statuses (`Normative Table 2`) | Native Projections & Local Spans | Format-Owned Hop-2 Reader |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `doc_extract.unwrap` | Core (`stdlib`) | `_security.fs`, `_security.error`; `gzip`, `bz2`, `lzma` | `UnwrapResult` | `n/a` (fail closed or bounded stream) | `n/a` | `n/a` |
| `doc_extract.sniff` | Core (`stdlib`) | `_security.fs`, `_security.zip` (pure Python), `_security.error` | `SniffResult` | `n/a` (Normative Table 1 intake) | `n/a` | `n/a` |
| `doc_extract.pdf` | `[pdf]` | `_security.fs`, `_security.error`; `pypdf`, `cryptography`, `pypdfium2` | `PdfDocument` *(owns `PageRecord`, `PdfMetadata`, `PdfGap`, `PdfAttachment`, `PdfSpan`)* | `usable`, `partial`, `needs_ocr`, `empty_static` *(fails closed under `fail_on_unusable`)* | `plain_reading_order` (zero `#`/`**`), `canonical_structured`, `markdown` + `PdfSpan`s | `pdf.extract_attachment` (`/EmbeddedFiles`) |
| `doc_extract.html` | `[html]` | `_security.fs`, `_security.error`; `lxml` (`lxml.html`) | `HtmlDocument` *(owns `HtmlPageRecord`, `StructuredFact`, `HtmlMetadata`, `HtmlGap`, `HtmlIframeArtifact`, `HtmlSpan`)* | `usable`, `partial`, `needs_render`, `empty_static` *(fails closed under `fail_on_unusable`)* | `primary_article` (`OPD-3`), `canonical_structured`, `plain_reading_order`, `markdown` + `HtmlSpan`s | `html.extract_iframe_srcdoc` (`<iframe srcdoc>`) |
| `doc_extract.docx` | `[docx]` / `[ooxml]` | `_security.fs`, `_security.zip`, `_security.xml`, `_security.error`; `lxml` (`lxml.etree`) | `DocxDocument` *(owns `DocxMetadata`, `DocxGap`, `DocxEmbedding`, `DocxSpan`)* | `usable`, `partial`, `empty_static` | `plain_reading_order`, `canonical_structured`, `markdown` (`w:del` suppressed) + `DocxSpan`s | `docx.extract_embedding` (`word/embeddings/*`) |
| `doc_extract.xlsx` | `[xlsx]` / `[ooxml]` | `_security.fs`, `_security.zip`, `_security.xml`, `_security.error`; `lxml` (`iterparse`) | `XlsxWorkbook` *(owns `XlsxMetadata`, `XlsxGap`, `XlsxSpan`)* | `usable`, `partial`, `empty_static` | Clean TSV/table reading text, `markdown` tables (`hidden`/`very_hidden` suppressed) + `XlsxSpan`s | `None` |
| `doc_extract.pptx` | `[pptx]` / `[ooxml]` | `_security.fs`, `_security.zip`, `_security.xml`, `_security.error`; `lxml` (`lxml.etree`) | `PptxDeck` *(owns `PptxMetadata`, `PptxGap`, `PptxEmbedding`, `PptxSpan`)* | `usable`, `partial`, `empty_static` (`SC-24`) | Slide reading order + notes, `markdown` slides (`show="0"` suppressed) + `PptxSpan`s | `pptx.extract_embedding` (`ppt/embeddings/*.xlsx`) |
| `doc_extract.xml` | `[xml]` | `_security.fs`, `_security.xml`, `_security.error`; `lxml` (`lxml.etree`) | `XmlDocument` *(owns `XmlMetadata`, `XmlGap`, `XmlSpan`)* | `usable`, `partial`, `empty_static` | Ordered XML element text, canonical/structured text + `XmlSpan`s | `None` |
| `doc_extract.zip` | Core (`stdlib`) | `_security.fs`, `_security.zip`, `_security.error`; `zipfile` | `ZipInventory` *(owns `ZipGap`, `ZipEntryArtifact`)* | `partial` *(only; immune to `fail_on_unusable`)* | Inventory role summary & member list text | `zip.extract_member` (entries, SHA-256 verified) |
| `doc_extract.text` | Core (`stdlib`) | `_security.fs`, `_security.error` | `PlainText` *(owns `TextGap`, `TextSpan`)* | `usable`, `empty_static` | Normalized strict UTF-8 text + `TextSpan`s | `None` |

### Architectural alternatives evaluated

| Candidate Option | Boundary & Code-Sharing Shape | Tradeoff Analysis | Decision |
| :--- | :--- | :--- | :--- |
| **Shared Envelope / Intake Pipeline** | One `extract()` front door wrapping native outputs or forcing common types across formats | Re-introduces shared failure modes and wrapper coupling across single-format callers (`funding-data`, `signal-works`, `deck-builder`). | **Rejected** by user architecture decision. |
| **Independent Adapters + Shared `types` / `_spans` / `upstream_notices` / `docProps`** | Format modules stay separate, but share `doc_extract.types` (`ExtractionFailure`, `CoverageGap`, `DocumentMetadata`, `IntakeNotice`), `_spans`, `docProps`, and `upstream_notices` plumbing | Shared vocabularies and notice plumbing force cross-format lockstep whenever one format adds a gap, metadata field, or notice kind (`PR #8` initial draft). | **Rejected** — violates 100% adapter independence (`security helpers only`). |
| **100% Independent Format Modules + Opt-In `_security.*` Helpers Only (`ARCH-001`, Selected)** | Zero `doc_extract.types`, zero `_spans`, zero `upstream_notices`, zero shared `docProps`; each format owns its full result, failure, metadata, gaps, spans, and Hop-2 pull; only stateless POSIX/ZIP/XML security helpers (`_security.*`) and standalone composable `unwrap`/`sniff` sit below/beside callers (`A1`) | Slight local boilerplate (~15-line span slice / local metadata struct per adapter) in exchange for zero horizontal coupling, independent evolution, and clean composition for mixed callers. | **Selected** (`A1`) — strictly honors security-helper-only sharing. |

## Domain ownership and interaction behavior

Each conceptual domain role in [REQUIREMENTS-001](../requirements/requirements-001-document-extraction.md#conceptual-domain-model) lives 100% inside the owning peer module:

| Conceptual Domain Role | Realized Per-Module Types (`0` shared domain classes) | Format / Module Boundary | Key Architecture Invariant |
| :--- | :--- | :--- | :--- |
| **Terminal Failure** | `UnwrapFailure`, `SniffFailure`, `PdfFailure`, `HtmlFailure`, `DocxFailure`, `XlsxFailure`, `PptxFailure`, `XmlFailure`, `ZipFailure`, `TextFailure` | Each module independently translates `SecurityError` or format errors into its own typed `*Failure`. | Typed failure code + reason + zero synthetic placeholder text (`"[No text extracted]"` forbidden). |
| **Metadata Isolation** | `PdfMetadata`, `HtmlMetadata`, `DocxMetadata`, `XlsxMetadata`, `PptxMetadata`, `XmlMetadata` | Owned independently inside each document adapter (`unwrap`/`sniff` notices held separately by mixed callers). | Untrusted `declared` properties stay strictly separate from `computed` telemetry and `governance_labels`. |
| **Child Artifacts & Hop-2** | `PdfAttachment`, `HtmlIframeArtifact`, `DocxEmbedding`, `PptxEmbedding`, `ZipEntryArtifact` | Exposed flat on Hop-1 result; read via `pdf.extract_attachment`, `html.extract_iframe_srcdoc`, `docx.extract_embedding`, `pptx.extract_embedding`, `zip.extract_member`. | Zero recursive parsing and zero cross-format centralized Hop-2 dispatch. |
| **Diagnostics & Gating** | `PdfGap`, `HtmlGap`, `DocxGap`, `XlsxGap`, `PptxGap`, `XmlGap`, `ZipGap`, `TextGap` | Format-native gaps + format-scoped Normative Table 2 classification. | `omission` (`~1%` rasters, `/StrikeOut`), `suppression_summary`, `obfuscated_contact` (`ADR-003`), `budget_limit` (`OPD-2`). |
| **Framing-Free Spans** | `PdfSpan`, `HtmlSpan`, `DocxSpan`, `XlsxSpan`, `PptxSpan`, `XmlSpan`, `TextSpan` | Computed directly inside each text-bearing adapter from its projection text. | Excludes `[Page N]\n` synthetic framing from UTF-8 byte/codepoint offsets (`SC-19(b)`, `SC-38`). |

### Usage flows, Hop-2 member retrieval, and direct PDF execution order

For Priority 4 intake branching, [REQUIREMENTS-001](../requirements/requirements-001-document-extraction.md#conceptual-domain-model) defines the standalone direct vs `unwrap_single_layer -> sniff_format -> adapter` flowchart and Normative Tables 1 & 2.

1. **Direct vs Composed Intake (`unwrap` + `sniff` with caller-retained notices) & Hop-2 Member Pull (`SC-10`, `SC-11`, `SC-37`):**

```mermaid
sequenceDiagram
    actor C as Caller
    participant U as doc_extract.unwrap
    participant S as doc_extract.sniff
    participant A as Target Format Module (doc_extract.<format>)
    participant H as Opt-In _security.* Only (_security.{error,fs,zip,xml})

    alt Known single format (funding-data pdf, signal-works html, deck-builder pptx)
        C->>A: extract_<format>(source, options=...)
        A->>H: _security.fs open O_NOFOLLOW + fstat / bytes cap
        alt Wrong signature, raw .gz, SecurityError, user-locked PDF, or fail_on_unusable
            A-->>C: Format-native *Failure (zero cross-dispatch, zero auto-unwrap)
        else Admitted native document
            A->>H: Streaming _security.zip / hardened _security.xml (as needed by format)
            A-->>C: Format-native Result (PdfDocument / HtmlDocument / ... + local spans)
        end
    else Mixed unknown format (MarketData, SecurityEvidence, agentic-skills, CLI)
        C->>U: unwrap_single_layer(source, declared_hint=hint)
        U->>H: _security.fs validate regular source
        alt Unsafe path, oversized, bomb, corrupt wrapper, or nested .gz/.bz2/.xz
            U-->>C: UnwrapFailure (fails closed immediately)
        else Unwrapped or passthrough source
            U-->>C: UnwrapResult(payload, wrapper, remaining_hint, compression_notice)
            C->>S: sniff_format(payload, declared_hint=remaining_hint, options=...)
            S->>H: _security.fs (+ pure-Python _security.zip classify_pk_container if PK)
            alt Disallowed, raw wrapper (requires_unwrap), text-for-binary, .rar/.tar, corrupt
                S-->>C: SniffFailure (caller keeps compression_notice externally)
            else Format identified (Normative Table 1)
                S-->>C: SniffResult(target_format, remaining_hint, hint_mismatch_notice)
                C->>A: Caller matches target_format and calls extract_<format>(payload, options=...)
                A->>H: _security.fs + format-needed _security.zip/_security.xml
                A-->>C: Format-native Result or *Failure (caller retains unwrap/sniff notices externally)
            end
        end
    end

    opt Hop-2 caller-pull child retrieval (optional)
        C->>A: extract_{member, attachment, embedding, iframe_srcdoc}(source, locator, expected_sha256)
        A->>H: _security.fs + hardened _security.zip member verification (if ZIP/OOXML)
        A-->>C: Verified child bytes matching SHA-256 (or format-native *Failure)
    end
```

2. **Direct `doc_extract.pdf` preflight-before-extract order (`ADR-001`, `ADR-004`, `SC-05`, `SC-17`):** Notice zero outer intake or shared span helpers — callers talk directly to `doc_extract.pdf`, which checks `_security.fs` safety & `%PDF-` signature, runs `pypdf` (`cryptography`) security preflight ahead of `pypdfium2`, keeps `/Subtype /Image` streams undecoded (`SC-05`), computes `PdfSpan`s natively, and invokes zero rendering or OCR (`ADR-004`):

```mermaid
sequenceDiagram
    actor C as Caller
    participant PDF as doc_extract.pdf
    participant SEC as _security.fs / _security.error
    participant PYPDF as pypdf (+ cryptography)
    participant PDFIUM as pypdfium2

    C->>PDF: extract_pdf(source, options=PdfOptions(...))
    PDF->>SEC: 1. Atomic O_NOFOLLOW + fstat cap (_security.fs) and %PDF- signature check
    alt SecurityError or non-PDF bytes (incl. raw .gz)
        PDF-->>C: PdfFailure(code=...)
    else Valid PDF source
        PDF->>PYPDF: 2. Structure & security preflight (pypdf + cryptography)
        alt /Encrypt needs user password
            PYPDF-->>PDF: User password required
            PDF-->>C: PdfFailure(code="locked_or_unsafe")
        else Admitted or unlocked empty owner pw (owner_permissions in PdfMetadata)
            PDF->>PYPDF: 3. Decode-allowlist check on non-image /Filter streams + 64 MiB decoded cap
            alt Disallowed non-image filter or decoded budget exceeded
                PDF-->>C: PdfFailure(code="disallowed_pdf_filter" | "pdf_decoded_budget_exceeded")
            else Preflight safe
                PDF->>PYPDF: 4. Collect /EmbeddedFiles (PdfAttachment), /StrikeOut, /CropBox, XObject raster ratios (undecoded images)
                PDF->>PDFIUM: 5. Extract text chars/rects + build multi-column reading order & cross-page PdfTables
                PDF->>PDF: 6. Compute native framing-free PdfSpans & classify PDF Normative Table 2
                alt Image-dominated < 100 digital chars/page and fail_on_unusable
                    PDF-->>C: PdfFailure(code="raster_dominated")
                else needs_ocr | partial | usable | empty_static
                    PDF-->>C: PdfDocument (with PageRecord[], PdfGap[], PdfAttachment[], PdfMetadata, PdfSpan[])
                end
            end
        end
    end
```

## Runtime placement, trust boundaries, and model accounting

- **Runtime placement:** Every module runs strictly in-process inside the caller's Python runtime (`requires-python >= 3.11`) or a short-lived CLI process. Streaming ZIP and XLSX paths operate over `_security.fs`-validated inode-pinned file descriptors (`<= 128 MiB` heap on `bd045912.zip`, `267.57 MB`) via `zipfile` and `lxml.etree.iterparse` (`OPD-2`), with zero servers, zero subprocesses (`REQ-001-014`), zero persistent caches (`Exclusion #1`), and zero Hop-2 temp files.
- **Diagram & visual model accounting:**
  - Included or reused: Priority 2 (`C4Context`), Priority 1 (boundary-free acyclic module dependency `flowchart` restricted strictly to `_security.*` helpers), Priority 3 (native entity ownership mapping reusing `REQUIREMENTS-001`'s `classDiagram`), Priority 4 (reusing `REQUIREMENTS-001`'s direct vs composed `flowchart`), Priority 5 (2 order-critical `sequenceDiagram`s), Priority 8 (reusing `REQUIREMENTS-001` Normative Tables 1 & 2).
  - Deliberately omitted: Deployment/network diagrams (in-process library only) and statecharts (stateless per-call execution).

### Core trust boundaries

1. **Bottom-up stateless security boundary (`_security.error`, `_security.fs`, `_security.zip`, `_security.xml`):** `O_NOFOLLOW | O_NONBLOCK`, `S_ISREG`, and `fstat` size-before-read (`_security.fs`); measured expansion ratios, traversal/symlink/collision rejection, archive-wide encryption failure, pure-Python macro-first PK classification, and Hop-2 SHA-256 verification (`_security.zip`); `resolve_entities=False`, `load_dtd=False`, `no_network=True`, comment-safe prolog `<!DOCTYPE>` rejection (`_security.xml`); typed `SecurityError` caught locally inside callers (`_security.error`). `_security/__init__.py` stays empty to preserve lazy third-party isolation.
2. **Intake vs format-verification boundary (`unwrap`, `sniff`, adapters):** Composable `unwrap` strips one compressed layer; composable `sniff` routes only via Normative Table 1; mixed callers keep `unwrap`/`sniff` notices externally (`zero` `upstream_notices` parameter); each direct adapter re-verifies its own signature, markers, and access constraints independently without auto-decompressing or sibling dispatching.
3. **PDF preflight & non-render boundary (`doc_extract.pdf`):** `pypdf` (`cryptography`) runs before `pypdfium2`; undecoded `/Subtype /Image` streams stay unexpanded; visual rendering and OCR stay excluded (`ADR-004`).
4. **Static HTML & OOXML security boundary (`doc_extract.html`, `docx`, `xlsx`, `pptx`, `xml`):** Zero script execution; anti-spoof 5-step decode; pre-flattening `ADR-003` DOM predicates inside `doc_extract.html`; `docProps` parsed independently inside `docx`/`xlsx`/`pptx`; external callers retain network/Playwright/assent/paywall gates.
5. **Per-adapter metadata & span-offset boundary:** Every native `*Metadata` isolates `declared` properties from `computed` telemetry and `governance_labels`; deleted revisions and hidden sheets/slides stay excluded from default projections with `*Gap` disclosures; every text-bearing adapter computes framing-free `*Span` slices excluding `[Page N]\n` (`SC-19(b)`).

## Technology authority and open design decisions

| Technology Component | Role Across Independent Modules | Governing Source | Decision Status | Rejected Alternatives |
| :--- | :--- | :--- | :--- | :--- |
| `pypdf` (`cryptography`) + `pypdfium2` | Independent `doc_extract.pdf` (`PdfDocument`, `extract_attachment`) | [ADR-001](../decisions/adr-001-pdf-extraction-stack.md), [ADR-004](../decisions/adr-004-pdf-visual-omission-triage-policy.md) | `accepted` | `pdfplumber`, `PyMuPDF`, `pdfminer.six`, `pdfium-render` visual triage, external OCR/VLMs |
| `lxml` (`lxml.html` + `HTMLParser`) | Independent `doc_extract.html` (`HtmlDocument`, `StructuredFact`, `primary_article`, `ADR-003` XOR, `extract_iframe_srcdoc`) | [ADR-002](../decisions/adr-002-html-and-ooxml-parsing-stack.md), [ADR-003](../decisions/adr-003-html-contact-obfuscation-policy.md) | `accepted` | `selectolax`, `trafilatura`, `beautifulsoup4`, headless browsers, pure-regex HTML |
| `lxml` (`lxml.etree` + `iterparse`) | `_security.xml` + independent `doc_extract.docx`, `doc_extract.pptx`, `doc_extract.xml`, and single-pass streaming `doc_extract.xlsx` | [ADR-002](../decisions/adr-002-html-and-ooxml-parsing-stack.md) | `accepted` | `python-docx`, `openpyxl`, `python-calamine`, `python-pptx`, `mammoth`, `markitdown`, `kreuzberg` |
| Python stdlib (`zipfile`, `gzip`, `bz2`, `lzma`, POSIX `os`/`stat`, `argparse`) | `unwrap_single_layer`, `sniff_format`, `_security.fs`, `_security.zip`, `doc_extract.zip` (`ZipInventory` + `extract_member`), `doc_extract.text` (`PlainText`), thin CLI | [REQUIREMENTS-001](../requirements/requirements-001-document-extraction.md), [ADR-002](../decisions/adr-002-html-and-ooxml-parsing-stack.md) | `accepted` | External `.rar`/`.tar` binaries; stateful temp caches; `[cli]` corpus cache in bootstrap `README.md`; shared `doc_extract.types` / `_spans` / `docProps` |

### Open downstream design parameters (`docs/designs/`)

- **`OPD-2` numeric limits:** Exact default spreadsheet row/cell truncation budgets and opt-in streaming thresholds on `XlsxWorkbook` (dependency `lxml.etree.iterparse` over `_security.zip` streams is settled in `ADR-002`).
- **`OPD-3` native projection defaults:** Default plain-text table layout formatting across text-bearing adapters, default `utf8_bytes` vs `unicode_codepoints` span coordinate basis owned per adapter, and numeric chrome-filtering thresholds for `HtmlDocument.primary_article`.
- **`OPD-4` passive JSON allowlist & caps:** Exact allowlist (`application/ld+json`, `__NEXT_DATA__`, etc.), byte limits, and placement across `HtmlMetadata` / `HtmlDocument.passive_scripts`.
- **Verification & bootstrap alignment deferred from `REQUIREMENTS-001`/`ADR-004`:** Updating `tests/evaluation/catalog_real_world.py`'s `14` pre-alignment `TD-1-PDF` `expected_outcome="usable"` entries (`evaluation-suite.md` `OPD-1` note), aligning stale envelope/dispatcher references in `docs/verification/evaluation-suite.md` (`TD-6-ARCHIVE-XML` `extract_member` -> per-adapter Hop-2 pulls, `TD-7-SERIALIZATION` -> per-adapter framing-free spans + native projections, and `Part C` `Envelope` -> native results + caller-merged notices), and replacing bootstrap `README.md`/`src/doc_extract/cli.py`/`pyproject.toml` placeholders upon design acceptance (`Explicit Exclusion #5`).

## Architecture verification and dependency order

1. **Wave 1 — Opt-in stateless security helpers and standalone intake utilities:** Implement `_security/` (`_security/__init__.py` empty, `error.py`, `fs.py`, `zip.py`, `xml.py`) and standalone composable `doc_extract.unwrap` + `doc_extract.sniff` (Normative Table 1) with zero adapter dependencies and zero shared domain types.
2. **Wave 2 — Eight completely independent peer format modules:** Implement `pdf`, `html`, `docx`, `xlsx`, `pptx`, `xml`, `zip`, and `text` independently in any order (zero sibling imports, zero shared `types`/`_spans`/`upstream_notices`), plus structural import-isolation tests confirming zero cross-adapter imports, zero non-`_security` imports across modules, and strict `[pdf]` vs `[ooxml]`/`[html]` vs stdlib extra isolation.
3. **Wave 3 — Thin CLI consumer, evaluation adapter, & bootstrap cleanup:** Wire `src/doc_extract/cli.py`, declare deferred optional extras (`pdf`, `html`, `docx`, `xlsx`, `pptx`, `ooxml`, `xml`, `all`) in `pyproject.toml`, align stale expectations in `tests/evaluation/`, and verify against the `156`-case evaluation suite and local benchmarks (`77` real-world + `79` technical-feature fixtures).
