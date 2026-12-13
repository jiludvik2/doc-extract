---
type: requirements
id: REQUIREMENTS-001
status: accepted
revision: 1
accepted_on: "2026-12-13"
acceptance_ref: "PR #7 (commit 2340876c843d27b8c5e121a3e7e2b7ca90076913) and explicit user approval on 2026-12-13"
---

# REQUIREMENTS-001: Shared Single-Document Extraction

> [!NOTE]
> Document `status: accepted` (`revision: 1`, revised for independent format-native adapters and composable intake primitives; architectural stack decisions [ADR-001](../decisions/adr-001-pdf-extraction-stack.md)–[ADR-004](../decisions/adr-004-pdf-visual-omission-triage-policy.md) are `accepted`). This brief states product-level outcomes, domain concepts, and standalone module contracts before architecture and design. Detailed behavioral edge cases and empirical corpus benchmarks live in [extraction-test-scenarios.md](../verification/extraction-test-scenarios.md). Existing bootstrap files (`README.md`, `AGENTS.md`, `pyproject.toml`, and `src/doc_extract/cli.py`) predate these requirements and remain untouched until design acceptance.

## Purpose, problem, and intended outcome

Five independent pipelines (`agentic-skills`, `MarketData`, `SecurityEvidence`, `funding-data`, and `signal-works`) currently duplicate format sniffing, safety guards, text and table extraction, slide inspection, spreadsheet parsing, and static HTML cleanup. Ad-hoc fixes across consumers caused three recurring problems:

1. **Silent fidelity and numeric corruption.** Multi-column reading order collapses, inline raster formulas and strikeout annotations vanish, section headers attach wrong unit qualifiers, spreadsheet display strings diverge from formulas and date epochs, and tagged financial numbers lose scale or sign.
2. **Siloed and over-nested abstractions.** Combining unrelated formats behind a common universal API, common envelope wrapper, or automatic recursive tree couples independent parsers, blurs format semantics, and obscures citation offsets.
3. **Fragmented security and archive handling.** Compressed streams, ZIP archives, owner-restricted PDFs, XML parsers, and dynamic HTML shells behave inconsistently across callers.

**Intended outcome:** Provide one offline, deterministic Python repository (`doc-extract`) containing **eight completely independent format-native adapter modules** (`doc_extract.pdf`, `doc_extract.html`, `doc_extract.docx`, `doc_extract.xlsx`, `doc_extract.pptx`, `doc_extract.xml`, `doc_extract.zip`, `doc_extract.text`) returning native format results (`PdfDocument`, `HtmlDocument`, `DocxDocument`, `XlsxWorkbook`, `PptxDeck`, `XmlDocument`, `ZipInventory`, `PlainText`) or `ExtractionFailure`, paired with **standalone composable intake primitives** (`doc_extract.unwrap.unwrap_single_layer` and `doc_extract.sniff.sniff_format`) and **opt-in bottom-up stateless security and span helpers** (`_fs`, `_zip`, `_xml`, `_spans`) plus pure leaf value structs (`doc_extract.types`), with zero shared outer intake or outcome boundaries. Callers with a known format invoke one independent adapter directly (`funding-data`, `signal-works`, `deck-builder`); mixed-format callers (`MarketData`, `SecurityEvidence`, `agentic-skills`, and the thin single-file CLI) explicitly compose `unwrap_single_layer -> sniff_format -> match -> doc_extract.<format>`. Every call inspects at most one single document, one bounded compressed wrapper layer (`.gz`, `.bz2`, `.xz` via `unwrap_single_layer`), or one flat multi-file `.zip` inventory (supporting format-owned second-hop retrieval) and refuses unsupported archives (`.rar`, `.tar`) cleanly. Consumers retain ownership of network acquisition, rendering, OCR, corpus traversal and manifests, and domain admissibility rules.

## Users, consuming systems, and scope boundaries

### Primary users and consuming systems

| Consumer System | Primary Inputs | Capabilities Required from `doc-extract` | Capabilities Owned by Consumer |
| :--- | :--- | :--- | :--- |
| `agentic-skills` (`tools/doc-extract`, `infer-document-schema`) | Mixed local regular file paths or raw bytes via `unwrap_single_layer -> sniff_format -> doc_extract.<format>` | Regular-file safety (`_fs`), signature sniffing, deterministic reading order, native tables/sheets, omission diagnostics, native projection text and spans | Corpus directory walking, manifests, caching, stratified sampling, schema inference |
| `agentic-skills` (`deck-builder`) | Read-only `PPTX` and `DOCX` files or bytes directly via `doc_extract.pptx` / `doc_extract.docx` | Native `PptxDeck` / `DocxDocument` slide order, hidden slides, masters, grouped shapes, tables, native chart series + detachable `.xlsx` embeddings, notes, tracked revisions | Presentation authoring, visual rendering, screenshot inspection |
| `llm-quant-factory` (`MarketData`) | Mixed bytes with declared media hints (`.gz`, `.zip` ESEF filings) via `unwrap_single_layer -> sniff_format` or direct `doc_extract.html` / `doc_extract.zip` | Signature sniffing (`sniff_format`), single-layer `.gz` unwrap (`unwrap_single_layer`), flat `ZipInventory` + `zip.extract_member`, tagged `StructuredFact`s, table row isolation | Filing admissibility, identifier matching, external API feeds, database storage |
| `llm-quant-factory` (`SecurityEvidence`) | Mixed raw bytes (`PDF`, `DOCX`, `XLSX`, `HTML`, pre-rendered DOM, text) via `sniff_format -> doc_extract.<format>` | Strict `fail_on_unusable`, contiguous UTF-8 `TextSpan`s excluding synthetic framing (`_spans`), owner-only PDFs, section-scoped DOCX attachments, unexecuted XLSX formulas | HTTP and browser fetching, egress control, assent and empty-archive gates, chunking |
| `funding-data` | Financial prospectus `PDF` paths or bytes directly via `doc_extract.pdf` | Markdown-free multi-column `plain_reading_order` text, cross-page tables on native `PageRecord`s, inline raster math and strikeout gaps | LLM extraction and judging, bond schema mapping, database and sidecar storage |
| `signal-works` | Downloaded article `HTML` and pre-rendered DOM bytes directly via `doc_extract.html` | `HtmlDocument` landmark isolation (`primary_article`), passive author and publication metadata, JS-shell escalation (`needs_render`), strict encoding without `\ufffd` | Fetching, RSS discovery, paywall detection, article storage |

### Explicit exclusions (out of scope)

1. **Corpus management and caching:** Directory traversal, conversion manifests, mtime or hash caches, staging directories, and atomic directory swaps remain strictly external.
2. **Self-driven multi-hop recursion:** Neither `unwrap_single_layer` nor any format adapter automatically parses embedded workbooks, PDF file attachments, inline frame documents, or nested archive members in one call. Callers inspect returned `EmbeddedArtifact` descriptors and pull member bytes explicitly for subsequent hops.
3. **Network transfers, JS execution, and rendering:** HTTP fetching, DNS resolution, script execution, browser automation, OCR execution, and deck authoring remain outside `doc-extract`.
4. **Consumer domain admissibility gates:** Publisher assent overlays, cookie dismissal, login checks, paywall rules, and empty-search result detection belong to consumers.
5. **Pre-requirements repository bootstrap note:** `README.md` still references `corpus` and obsolete planned extras, `pyproject.toml` retains empty baseline dependencies (`[]` without format extras), both `README.md` and `AGENTS.md` predate PPTX and XML support, and `src/doc_extract/cli.py` only parses `--version` and `--help`. Updating them waits until design acceptance.

## Conceptual domain model

```mermaid
classDiagram
    direction LR
    class UnwrapResult {
        Bounded inner stream plus compression notice
    }
    class SniffResult {
        Detected target format enum plus mismatch notice
    }
    class ExtractionFailure {
        Typed error code, reason, and leaf provenance
    }
    class DocumentMetadata {
        Declared, computed, and governance labels
    }
    class EmbeddedArtifact {
        Detachable child descriptor and SHA-256 digest
    }
    class CoverageGap {
        Non-synthetic omission, suppression, or budget gap
    }
    class TextSpan {
        UTF-8 bytes or codepoint span excluding framing
    }
    class PdfDocument {
        Pdf outcome, metadata, PageRecords, tables, gaps, artifacts, spans
    }
    class HtmlDocument {
        Html outcome, metadata, landmarks, primary_article, StructuredFacts, HtmlPageRecords
    }
    class DocxDocument {
        Docx outcome, metadata, sections, 6-slot headers, revisions, artifacts, spans
    }
    class XlsxWorkbook {
        Xlsx outcome, metadata, sheet visibility, formulas/epochs, comments, spans
    }
    class PptxDeck {
        Pptx outcome, metadata, slides/labels, masters, charts, notes, artifacts
    }
    class XmlDocument {
        Xml outcome, metadata, validated node tree, gaps, spans
    }
    class PlainText {
        Text outcome, metadata, strict UTF-8 text, spans
    }
    class ZipInventory {
        Partial outcome, metadata, archive role summary, ZIP EmbeddedArtifacts
    }
    class PageRecord {
        Native physical PDF page telemetry and raster coverage
    }
    class HtmlPageRecord {
        Native fixed-canvas pdf2htmlEX page telemetry
    }
    class StructuredFact {
        Native tagged iXBRL financial fact overlay
    }

    PdfDocument "1" *-- "1" DocumentMetadata
    PdfDocument "1" *-- "*" PageRecord
    PdfDocument "1" *-- "*" EmbeddedArtifact
    PdfDocument "1" *-- "*" CoverageGap
    PdfDocument "1" *-- "*" TextSpan
    HtmlDocument "1" *-- "1" DocumentMetadata
    HtmlDocument "1" *-- "*" HtmlPageRecord
    HtmlDocument "1" *-- "*" StructuredFact
    HtmlDocument "1" *-- "*" EmbeddedArtifact
    HtmlDocument "1" *-- "*" CoverageGap
    HtmlDocument "1" *-- "*" TextSpan
    DocxDocument "1" *-- "1" DocumentMetadata
    DocxDocument "1" *-- "*" EmbeddedArtifact
    DocxDocument "1" *-- "*" CoverageGap
    DocxDocument "1" *-- "*" TextSpan
    XlsxWorkbook "1" *-- "1" DocumentMetadata
    XlsxWorkbook "1" *-- "*" CoverageGap
    XlsxWorkbook "1" *-- "*" TextSpan
    PptxDeck "1" *-- "1" DocumentMetadata
    PptxDeck "1" *-- "*" EmbeddedArtifact
    PptxDeck "1" *-- "*" CoverageGap
    PptxDeck "1" *-- "*" TextSpan
    XmlDocument "1" *-- "1" DocumentMetadata
    XmlDocument "1" *-- "*" CoverageGap
    XmlDocument "1" *-- "*" TextSpan
    PlainText "1" *-- "1" DocumentMetadata
    PlainText "1" *-- "*" CoverageGap
    PlainText "1" *-- "*" TextSpan
    ZipInventory "1" *-- "1" DocumentMetadata
    ZipInventory "1" *-- "*" EmbeddedArtifact
    ZipInventory "1" *-- "*" CoverageGap
```

### Term definitions

| Concept | Role in Independent Modules & Shared Leaf Types (`doc_extract.types`) | Key Invariants |
| :--- | :--- | :--- |
| **`UnwrapResult` (`doc_extract.unwrap`)** | Standalone result returned by `unwrap_single_layer()` accepting optional `declared_hint` and returning bounded inner stream/bytes, `remaining_hint` (outer compression hint stripped), and `notices` (`compression_wrapper_notice`), or `ExtractionFailure` on bomb, corrupt stream, nested wrapper, or unsafe path. | Decompresses at most one single-stream wrapper (`.gz`, `.bz2`, `.xz`), inspects unwrapped output prefix to reject nested compression fail-closed immediately, and never invokes `sniff` or format adapters. |
| **`SniffResult` (`doc_extract.sniff`)** | Standalone result returned by `sniff_format()` classifying a stream against `remaining_hint` and policy into target format enum (`pdf`, `html`, `docx`, `xlsx`, `pptx`, `xml`, `zip`, `text`) + `notices` (`hint_mismatch_notice`), or `ExtractionFailure` (attaching forwarded/computed notices). | Governed strictly by Normative Table 1 (`hit_policy=unique`); rejects un-unwrapped `.gz`/`.bz2`/`.xz` (`reject_requires_unwrap`) and never imports or invokes any format adapter (`doc_extract.<format>`). |
| **Eight Independent Native Results (`PdfDocument`, `HtmlDocument`, `DocxDocument`, `XlsxWorkbook`, `PptxDeck`, `XmlDocument`, `PlainText`, `ZipInventory`)** | Format-native outputs returned directly by `doc_extract.<format>` alongside `ExtractionFailure` on terminal error (`pdf`, `docx`, etc. accept optional `upstream_notices` from `unwrap`/`sniff`). | Zero shared outer envelope wrapper (`Document`), zero discriminated union across formats (`FormatPayload`), zero cross-adapter imports; each result carries its own `outcome`, native structure, relevant text projections, and leaf structs (`DocumentMetadata`, `CoverageGap`, etc.). |
| **`ExtractionFailure` (`doc_extract.types`)** | Pure terminal failure value struct returned directly by `unwrap_single_layer`, `sniff_format`, or any `doc_extract.<format>` module on safety, signature, access, parse, or `fail_on_unusable` failure. | Terminal failures preserve available/forwarded `upstream_notices` telemetry in leaf provenance while emitting zero primary body text or synthetic placeholder strings (`"[No text extracted]"` forbidden). |
| **`DocumentMetadata` (`doc_extract.types`)** | Pure leaf value struct partitioning untrusted author-declared properties, computed telemetry (forwarded `unwrap`/`sniff` notices, `ADR-003` decode provenance, staleness notices), and governance labels. | Author claims never overwrite computed telemetry counts or encoding state; supports merging optional caller-passed `unwrap`/`sniff` notices cleanly on both native results and `ExtractionFailure`. |
| **`PageRecord` (`pdf`) & `HtmlPageRecord` (`html`)** | Format-native physical pagination telemetry owned independently by `PdfDocument` (`doc_extract.pdf`) and fixed-canvas `pdf2htmlEX` `HtmlDocument` (`doc_extract.html`). | Zero cross-import between `pdf` and `html`; logical cross-page tables in `PdfDocument` stay logically linked across `PageRecord` breaks (`SC-16`). |
| **`StructuredFact` (`doc_extract.html`)** | Format-native inline tagged financial overlay inside `HtmlDocument` (iXBRL concept, context, unit, base-10 scale, sign polarity, `fixed-zero` transforms, stitched `ix:continuation` chains). | Never flips sign or drops scale; isolates `<ix:hidden>` declarations and `<ix:exclude>` subtrees from body prose. |
| **`EmbeddedArtifact` (`doc_extract.types`)** | Pure leaf descriptor carried natively on `ZipInventory`, `PdfDocument`, `DocxDocument`, `PptxDeck`, and `HtmlDocument` with host locator (`.zip` entry, `embeddings/`, `/EmbeddedFiles`, `<iframe srcdoc>`), media type, size, ESEF role, and SHA-256 digest. | Paired cleanly with `embedded_document_not_expanded` `CoverageGap`s and format-specific bounded Hop-2 readers (`zip.extract_member`, `docx.extract_embedding`, `pptx.extract_embedding`, `pdf.extract_attachment`, `html.extract_iframe_srcdoc`). |
| **`CoverageGap` (`doc_extract.types`)** | Pure leaf diagnostic struct recording omission, degradation, obfuscation, suppression summary, or budget notice anchored to native payload elements. | Replaces synthetic body strings; flags infrequent inline body rasters and `/StrikeOut` annotations unconditionally while consolidating repetitive tiles (`suppression_summary`). |
| **`TextSpan` (`doc_extract.types` + `_spans`)** | Pure leaf source-content offset struct (`utf8_bytes` or `unicode_codepoints`) paired with each adapter's own native text rendering (such as `PdfDocument` Markdown-free `plain_reading_order` or `HtmlDocument.primary_article`). | Computed opt-in via `_spans` excluding synthetic structural framing (`[Page N]\n`) from offsets and never splitting multi-byte UTF-8 sequences. |

```mermaid
flowchart TD
    Known["Single-format caller (funding-data, signal-works, deck-builder)"] --> Direct["Direct doc_extract.<format> call (validates regular path, signature, access directly)"]
    Direct -->|Signature mismatch, raw .gz, unsafe, or unusable fail_on_unusable| Fail["Return ExtractionFailure"]
    Direct -->|Admitted format| Native["Return native result (PdfDocument, HtmlDocument, ...) + optional Hop-2 pull"]

    Mixed["Mixed-format caller (MarketData, SecurityEvidence, agentic-skills, CLI)"] --> Unwrap["unwrap_single_layer() (optional 1-layer .gz/.bz2/.xz unwrap)"]
    Unwrap -->|Bomb, corrupt wrapper, or nested wrap| Fail
    Unwrap -->|Bounded stream + remaining_hint + notices| Sniff["sniff_format() via Normative Table 1 (sniff + hint + policy check)"]
    Sniff -->|Disallowed, raw wrapper, text-for-binary, .rar/.tar, corrupt| Fail
    Sniff -->|SniffResult target_format and notices| Dispatch["Caller matches target_format and calls chosen doc_extract.<format>"]
    Dispatch --> Direct
```

## Functional and quality requirements

### Composable intake, per-adapter safety, compression, and archives

<!-- decision-table: hit_policy=unique; inputs=input_category:enum(supported_document, single_stream_compressed, supported_archive, unsupported_archive, unsupported_or_corrupt), hint_alignment:enum(matches_or_generic, conflicting_advisory, incompatible_text_for_binary_hint, disallowed_by_policy); outputs=intake_action, provenance_disclosure -->
| input_category | hint_alignment | intake_action | provenance_disclosure |
| :--- | :--- | :--- | :--- |
| * | disallowed_by_policy | reject_disallowed_format | disallowed_format_failure |
| * | incompatible_text_for_binary_hint | reject_signature_mismatch | binary_hint_text_mismatch_failure |
| unsupported_or_corrupt | matches_or_generic, conflicting_advisory | reject_unsupported_or_corrupt | failure_diagnostic |
| unsupported_archive | matches_or_generic, conflicting_advisory | reject_unsupported_archive | unsupported_archive_failure |
| single_stream_compressed | matches_or_generic, conflicting_advisory | reject_requires_unwrap | un_unwrapped_compressed_failure |
| supported_document | matches_or_generic | route_to_format_adapter | no_mismatch_notice |
| supported_document | conflicting_advisory | route_to_format_adapter | hint_mismatch_notice |
| supported_archive | matches_or_generic | route_to_zip_adapter | single_hop_inventory_notice |
| supported_archive | conflicting_advisory | route_to_zip_adapter | inventory_with_hint_mismatch |

*(Composable intake note: `Normative Table 1` governs `doc_extract.sniff.sniff_format()`. Single-layer compression unwrapping runs first via optional `doc_extract.unwrap.unwrap_single_layer()`, which consumes outer compression hints and fails closed directly on nested `.gz`/`.bz2`/`.xz` layers or bombs before `sniff_format` runs; calling `sniff_format()` directly on un-unwrapped `single_stream_compressed` bytes fails closed with `reject_requires_unwrap`.)*

- **REQ-001-001.** *Completely independent format adapters, composable intake utilities, and determinism.* `doc-extract` shall expose eight completely independent peer format modules (`doc_extract.pdf`, `doc_extract.html`, `doc_extract.docx`, `doc_extract.xlsx`, `doc_extract.pptx`, `doc_extract.xml`, `doc_extract.zip`, `doc_extract.text`) returning native format results or `ExtractionFailure` with zero shared intake/envelope boundary or cross-adapter dependencies, plus standalone composable `unwrap_single_layer` and `sniff_format` utilities and a thin single-file CLI (`src/doc_extract/cli.py`) composing them. Every entry function accepts raw bytes or a regular file path validated via bottom-up `_fs` (rejecting symlinks and special files atomically), yielding byte-identical results across repeat runs with zero corpus walking, manifests, or disk caches.
- **REQ-001-002.** *Extraction security and resource bounds.* Opt-in bottom-up security primitives (`_fs`, `_zip`, `_xml`), composable intake helpers (`unwrap_single_layer`, `sniff_format`), and format adapters/Hop-2 readers shall enforce configurable caps on input sizes (`fstat`/buffer check before reading), actual decompressed byte output and expansion ratios, archive entry counts, normalized non-traversal member paths (no symlinks, drive prefixes, NUL bytes, or case-insensitive duplicates), disabled XML external entities and DTD fetches (rejecting DTDs in office packages and standalone XML while admitting standard web prologs safely), decoded-only PDF stream filter allowlists keeping undecoded images inspectable, and untrusted spreadsheet dimension caps.
- **REQ-001-003.** *Sniffing routing vs direct per-adapter format, access, and encoding discipline.* Composable `sniff_format` follows Normative Table 1 by byte signature after optional `unwrap_single_layer`, forwarding mismatch provenance (`conflicting_advisory`) while rejecting `disallowed_by_policy`, `incompatible_text_for_binary_hint`, `unsupported_archive`, and un-unwrapped `single_stream_compressed` payloads fail closed. Direct calls to any `doc_extract.<format>` module enforce strict signature/package-marker/prolog agreement independently (including rejecting `%PDF-`, `PK`, compressed magic, and markup prologs inside `doc_extract.text`, and rejecting binary/container/non-XHTML XML signatures inside `doc_extract.html`, failing closed as `ExtractionFailure` on wrong formats, plain-text error pages under binary formats, or un-unwrapped `.gz` streams with zero silent cross-dispatch), accept optional caller-forwarded `upstream_notices` cleanly into both `DocumentMetadata` and `ExtractionFailure` leaf provenance, isolate format access rules to owning adapters (`doc_extract.pdf` admits owner-permissions PDFs with provenance vs user-password fail closed; `doc_extract.zip` and OOXML reject partially encrypted archives via `_zip`), enforce strict UTF-8 inside `doc_extract.text` without `\ufffd`, and decode HTML/XHTML inside `doc_extract.html` strictly across advisory charset, BOM, document charset, UTF-8, and single-byte fallback (absent multi-byte NUL interleaving) while blocking UTF-16/UTF-32 spoofing.
- **REQ-001-004.** *Standalone compressed-stream unwrap and flat archive inventory.* Standalone `unwrap_single_layer` accepts optional `declared_hint`, decompresses at most one bounded single-stream wrapper (`.gz`, `.bz2`, `.xz`) stripping the outer compression hint (`remaining_hint`) and recording `compression_wrapper_notice`, and fails closed immediately inside `unwrap_single_layer` on bombs, corrupt wrappers, or nested compression (inspecting the unwrapped stream prefix for nested `.gz`/`.bz2`/`.xz` magic); `.rar.gz` and `.tar.gz` unwrap cleanly inside `unwrap_single_layer` and route via `sniff_format` to `unsupported_archive` (`ExtractionFailure` preserving forwarded `compression_wrapper_notice`). `doc_extract.zip` (`extract_zip_inventory`) produces non-recursive flat `ZipInventory` plus `EmbeddedArtifact`s (zero-entry as empty `ZipInventory` with gap; partially encrypted failing closed via `_zip`), and `sniff_format` / `doc_extract.zip` fail closed cleanly on `.rar` and `.tar` (`unsupported_archive`).

### Format-native results, fidelity, and static HTML

- **REQ-001-005.** *Format-native results and decoupled physical pagination.* Each independent adapter emits its own native result (`PdfDocument`, `HtmlDocument`, `DocxDocument`, `XlsxWorkbook`, `PptxDeck`, `XmlDocument`, `PlainText`, `ZipInventory`) without translating formats into one universal AST or wrapping results in a shared outer `Document` envelope or union. `PdfDocument` retains native `PageRecord` telemetry decoupled from logical blocks and cross-page tables (`SC-16`), fixed-canvas `HtmlDocument` (`pdf2htmlEX`) retains native `HtmlPageRecord` pagination independently without importing `doc_extract.pdf`, and `XlsxWorkbook` / `PptxDeck` preserve authoring visibility (`visible`, `hidden`, `very_hidden`) and author display labels independently of storage order.
- **REQ-001-006.** *PDF and DOCX prose, reading order, revisions, and attachments.* `doc_extract.pdf` (`PdfDocument`) and `doc_extract.docx` (`DocxDocument`) shall independently preserve multi-column reading order without duplicating enclosing table text or splitting words, preserve rotated landscape tables and financial kerning, retain inline emphasis, links, math notation, `mc:AlternateContent` (`Choice`) deduplication, and `w:ins`/`w:del` revision flags (excluding deleted revisions and `/StrikeOut` text from clean default views while recording `/StrikeOut` omission gaps and `/CropBox` exclusions), bind structured DOCX headers/footers across `default`, `first_page`, and `even_page` parity slots (`is_linked_to_previous`) ignoring arbitrary XML part numbering (`header1`/`header2`) and skipping structural `separator` footnotes (`id=-1, 0`), attach DOCX comments and PDF currency/unit qualifiers cleanly, and capture `/EmbeddedFiles` (`PdfDocument`) and `word/embeddings/` (`DocxDocument`) `EmbeddedArtifact` descriptors.
- **REQ-001-007.** *Tabular prose and XLSX native workbook fidelity.* `PdfDocument`, `DocxDocument`, `HtmlDocument` prose tables (preserving spans and nested cell tables) and `doc_extract.xlsx` (`XlsxWorkbook`, without evaluating formulas) shall preserve spans, nested cell content, empty vs merged span-covered states, unexecuted formulas alongside cached values, typed cell value kinds, raw formats, display basis distinguishing `unrendered` locales, leading-zero string vs numeric fidelity, explicit sentinels, calendar epoch distortion flags (`1900` serial `60` vs `1904` epoch), hidden rows/columns and `visible`/`hidden`/`very_hidden` sheet states, cell notes/threaded comments, `LabelInfo.xml`/sensitivity governance labels, and trimmed trailing blanks while ignoring inflated `<dimension>` tags and streaming within `OPD-2` budgets.
- **REQ-001-008.** *Read-only PPTX native deck fidelity.* `doc_extract.pptx` (`PptxDeck`) shall traverse visible slides, `show="0"` hidden slides, and zero-slide master templates in deck storage order while preserving separate display labels (`'9'`), flatten nested `<p:grpSp>` grouped shapes in reading order, separate master boilerplate chrome from slide-authored content, retain speaker notes, extract native chart categories and series alongside `ppt/embeddings/*.xlsx` descriptors, consolidate co-located paired PNG+SVG icon assets without omission flooding, retain `<a:uFill>` color underlines, record stale `app.xml`/dangling `<p14:sectionLst>` telemetry in `DocumentMetadata`, and disclose unextracted diagram, SmartArt, or `<p:cxnSp>`/`<a:custGeom>` connector topology gaps.
- **REQ-001-009.** *Tagged iXBRL financial facts in `HtmlDocument`.* Inline financial disclosures inside `doc_extract.html` (`HtmlDocument`) shall populate aligned `StructuredFact` overlays preserving concept, context, unit, base-10 scale, sign polarity, `ixt*:fixed-zero` transforms, multiple distinct tagged facts per cell, and stitched `ix:continuation` chains without distorting values or exposing `<ix:hidden>` declarations and `<ix:exclude>` subtrees in body prose.
- **REQ-001-010.** *Strictly static `HtmlDocument` and script-heavy page handling.* With zero script execution, `doc_extract.html` (`HtmlDocument`) shall classify container roles (`article_main` vs semantic chrome landmarks and trailing regulatory attribution disclaimers) statically across all patterns: extracting streamed SSR hidden payloads (`<div hidden id="S:*">`) while discarding ordinary UI `[hidden]` chrome and escalating unhydrated `<template id="B:*">` shells (`needs_render`), extracting substantive `<noscript>` fallback prose (`6ix`) while suppressing 0x0 tracking pixels and escalating JS gates, extracting open shadow trees (`shadowrootmode="open"`, `[data-se-open-shadow-root]`) while excluding closed/inert `<template>` blocks (emitting omission notices when script-referenced), recording JSON-LD and opt-in passive script JSON under `OPD-4` cleanly in `DocumentMetadata` / `HtmlDocument.passive_scripts`, detaching `<iframe srcdoc>` content frames as `EmbeddedArtifact` while suppressing tracking frames, propagating `browser_rendered_dom` caveats, decoding obfuscated `data-cfemail` contacts inside boilerplate distribution chrome with computed provenance under `ADR-003` while emitting `obfuscated_contact` omission gaps for substantive body prose, and stripping fixed-canvas `pdf2htmlEX` base64 bloat while mapping `<div id="pf...">` pagination to native `HtmlPageRecord`s and reconstructing kerning words. Callers retain domain assent, paywall, and empty-search gates.

### Caller-pull artifacts, diagnostics, outcomes, and boundaries

<!-- decision-table: hit_policy=unique; inputs=yield_kind:enum(complete, partial_with_gaps, archive_inventory, raster_dominated, script_shell_only, empty_static), escalation_policy:enum(fail_on_unusable, signal_external_needs), allow_empty_static:bool; outputs=outcome_status, content_emission -->
| yield_kind | escalation_policy | allow_empty_static | outcome_status | content_emission |
| :--- | :--- | :--- | :--- | :--- |
| complete | * | * | usable | emit_primary_content |
| partial_with_gaps | * | * | partial | emit_primary_content |
| archive_inventory | * | * | partial | emit_archive_inventory |
| raster_dominated | fail_on_unusable | * | failed_unusable | suppress_content |
| raster_dominated | signal_external_needs | * | needs_ocr | suppress_synthetic_body |
| script_shell_only | fail_on_unusable | * | failed_unusable | suppress_content |
| script_shell_only | signal_external_needs | * | needs_render | suppress_synthetic_body |
| empty_static | * | true | usable | emit_empty_static_document |
| empty_static | fail_on_unusable | false | failed_unusable | suppress_content |
| empty_static | signal_external_needs | false | partial | suppress_synthetic_body |

*(Scope rule: Each independent format adapter implements ONLY the `yield_kind` rows meaningful to its format — e.g., `doc_extract.pdf` owns `raster_dominated`/`needs_ocr`, `doc_extract.html` owns `script_shell_only`/`needs_render`, `doc_extract.zip` emits only `archive_inventory` -> `partial` immune to `fail_on_unusable`, and document adapters emit `empty_static` under `allow_empty_static`.)*

- **REQ-001-011.** *Format-owned caller-pull embedded artifacts.* Each artifact-producing format adapter exposes flat `EmbeddedArtifact` descriptors paired with `embedded_document_not_expanded` gaps and its own format-specific bounded Hop-2 member reader (`zip.extract_member`, `docx.extract_embedding`, `pptx.extract_embedding`, `pdf.extract_attachment`, `html.extract_iframe_srcdoc`) enforcing `REQ-001-002` checks and SHA-256 verification without a centralized cross-format hub or automatic multi-hop recursion.
- **REQ-001-012.** *Coverage gaps, non-synthetic text, and per-adapter outcome discipline.* Extraction limits report solely via `CoverageGap` items and format-scoped Normative Table 2 outcomes (never synthetic placeholder body strings), emitting `omission` gaps unconditionally for infrequent inline body rasters and text-altering strikeout or redaction annotations while consolidating repetitive decorative assets (`suppression_summary`), classifying yields conservatively toward `needs_ocr` (`doc_extract.pdf`) and `needs_render` (`doc_extract.html`) while keeping `ZipInventory` non-failing (`partial`) and permitted empty templates (`pptx`) `usable` under `fail_on_unusable`.
- **REQ-001-013.** *Metadata isolation and format-native text projections (`_spans`).* Pure leaf `DocumentMetadata` isolates author-declared properties from computed telemetry (forwarded `unwrap`/`sniff` notices, `ADR-003` decode provenance, staleness warnings) and governance labels. Each text-bearing adapter provides only the projections natural to its format (`plain_reading_order` and clean Markdown/structured text on document adapters; `primary_article` strictly on `HtmlDocument`; summary inventory text on `ZipInventory`), using the opt-in `_spans` helper to compute `TextSpan`s (`utf8_bytes` or `unicode_codepoints`) excluding synthetic structural framing (`[Page N]\n`), keeping `plain_reading_order` free of injected Markdown markers, and suppressing deleted revisions and `hidden`/`very_hidden` parts by default with disclosure notes.
- **REQ-001-014.** *Offline operation, exhaustive source accounting, and consumer boundaries.* Standalone intake modules and all eight format adapters execute strictly offline with zero network, subprocess, or external-URI dereferencing, exhaustively accounting significant source content across native structures, metadata, suppressions, `EmbeddedArtifact`s, and `CoverageGap`s while respecting consumer boundaries and parser neutrality.

## Observed baseline and consumer traceability

Five consumer repositories ground every obligation in `REQUIREMENTS-001`. Concrete source commits, corpus counts, and scenario links live in [extraction-test-scenarios.md](../verification/extraction-test-scenarios.md).

| Consumer System | Primary Obligations and Baseline Needs | Requirements and Test Scenarios |
| :--- | :--- | :--- |
| `agentic-skills` and `deck-builder2` | Regular-file safety (`_fs`), composable `unwrap -> sniff -> adapter`, direct `doc_extract.pptx`/`docx` for hidden and 0-slide masters, paired icons, DOCX attachments/revisions, separated from corpus manifests | `REQ-001-001`, `REQ-001-005`, `REQ-001-006`, `REQ-001-007`, `REQ-001-008`, `REQ-001-011`, `REQ-001-012`, `REQ-001-013` (`SC-01`, `SC-22`, `SC-24` to `SC-27`) |
| `MarketData` (`llm-quant-factory`) | Composable `unwrap_single_layer -> sniff_format` + direct `doc_extract.html` / `doc_extract.zip` across Bronze NSM `.gz` blobs, hint mismatches, `.doc`/XML policy filters, ESEF ZIPs + Hop-2 pull, owner-only PDFs, iXBRL `StructuredFact`, and static dynamic HTML | `REQ-001-002` to `REQ-001-007`, `REQ-001-009` to `REQ-001-013` (`SC-04`, `SC-06` to `SC-14`, `SC-17`, `SC-21`, `SC-23`, `SC-29` to `SC-33`, `SC-36`) |
| `SecurityEvidence` (`llm-quant-factory`) | Composable intake + strict `fail_on_unusable`, decoded PDF caps, UTF-8 `TextSpan`s (`_spans`) excluding `[Page N]\n` framing, section-scoped `DocxDocument` tables, unexecuted `XlsxWorkbook` formulas, anti-spoof charset and `.rar` rules | `REQ-001-002` to `REQ-001-004`, `REQ-001-006`, `REQ-001-007`, `REQ-001-010` to `REQ-001-013` (`SC-02`, `SC-05`, `SC-06`, `SC-08`, `SC-09`, `SC-14`, `SC-19`, `SC-20`, `SC-28`, `SC-34`, `SC-35`, `SC-37`) |
| `funding-data` | Direct `doc_extract.pdf` Markdown-free reading-order text across 412 prospectuses, split cross-page tables (`PageRecord`), ~1% inline raster math gaps, strikeouts, and tiled signatures | `REQ-001-005` to `REQ-001-007`, `REQ-001-012`, `REQ-001-013` (`SC-15`, `SC-16`, `SC-18`, `SC-19`) |
| `signal-works` | Direct `doc_extract.html` main-article isolation (`HtmlDocument.primary_article`), author and date metadata, JS-shell escalation (`needs_render`), and strict encoding without `\ufffd` | `REQ-001-003`, `REQ-001-010`, `REQ-001-012` to `REQ-001-014` (`SC-06`, `SC-33`, `SC-35`, `SC-38`) |

## Open product decisions

- **OPD-1: Default PDF extraction backend profile.** Accepted in [ADR-001](../decisions/adr-001-pdf-extraction-stack.md) and [ADR-004](../decisions/adr-004-pdf-visual-omission-triage-policy.md): pure-Python `pypdf` (`cryptography`) security and structure preflight paired with `pypdfium2` page text extraction inside `doc_extract.pdf` (keeping PDF rendering and visual-omission triage excluded).
- **OPD-2: Maximum spreadsheet scale limits and streaming cell projection.** Parsing dependency selection (`lxml.etree.iterparse` over `zipfile` streams) is accepted in [ADR-002](../decisions/adr-002-html-and-ooxml-parsing-stack.md); exact default row and cell truncation budgets and opt-in streaming thresholds for `doc_extract.xlsx` (`XlsxWorkbook`) remain open for downstream technical design.
- **OPD-3: Native text layout formatting, span coordinate basis, and `primary_article` heuristics.** Set default plain-text table layout formatting across document adapters, default `utf8_bytes` vs `unicode_codepoints` basis in `_spans`, and chrome-filtering thresholds for `HtmlDocument.primary_article`. Open.
- **OPD-4: Opt-in scope for framework script JSON beyond JSON-LD.** Define allowlisted script payload types, size caps, and mapping between `DocumentMetadata` and `HtmlDocument.passive_scripts`. Open.
- **OPD-5: De-obfuscation policy for obscured contact strings vs omission-only reporting.** Accepted in [ADR-003](../decisions/adr-003-html-contact-obfuscation-policy.md): boilerplate-scoped pure-Python decoding with computed provenance on chrome boilerplate alongside explicit `obfuscated_contact` `CoverageGap` reporting on substantive body contacts inside `doc_extract.html`.

## Acceptance criteria and representative examples

Every acceptance criterion below is verified through concrete fixture-backed scenarios (`SC-01` through `SC-38`) in [extraction-test-scenarios.md](../verification/extraction-test-scenarios.md).

- **AC-01 (verifies REQ-001-001, REQ-001-014, scenarios `SC-01`, `SC-38`).** Raw bytes or regular file paths validated via `_fs` across `unwrap_single_layer`, `sniff_format`, and all eight independent `doc_extract.<format>` modules reject symlinks and special files atomically, execute strictly offline with zero corpus operations or external dereferencing, account exhaustively for inputs, and yield byte-identical repeat runs.
- **AC-02 (verifies REQ-001-002, REQ-001-003, scenarios `SC-02` to `SC-09`, `SC-17`).** Archive bombs and path hazards (`_zip`), forbidden XML prologs (`_xml`), text-backed binary hints and policy-disabled formats (`sniff_format`), wrong-format or un-unwrapped `.gz` payloads passed directly to `doc_extract.<format>`, and spoofed encodings (`doc_extract.html`, `doc_extract.text`) fail closed, while HTML DOCTYPE prologs, image-encoded scans (`SC-05`), owner-permissions PDFs (`doc_extract.pdf`), and misdeclared ASCII-to-UTF-8 HTML admit cleanly with accurate provenance.
- **AC-03 (verifies REQ-001-004, REQ-001-011, scenarios `SC-10` to `SC-14`, `SC-23`, `SC-25`, `SC-35`, `SC-37`).** Standalone `unwrap_single_layer` decompresses one bounded layer (`.gz`, `.bz2`, `.xz`) into `sniff_format` while blocking chained wrappers and bombs (and `.rar`/`.tar` fail closed as `unsupported_archive`), direct format adapters refuse raw `.gz` streams fail-closed, `doc_extract.zip` (`ZipInventory`) and artifact-bearing adapters expose flat `EmbeddedArtifact` descriptors plus their own bounded SHA-256-checked Hop-2 readers (`zip.extract_member`, `docx.extract_embedding`, `pptx.extract_embedding`, `pdf.extract_attachment`, `html.extract_iframe_srcdoc`, `fail_on_unusable` safe on ZIP).
- **AC-04 (verifies REQ-001-005, REQ-001-006, scenarios `SC-15`, `SC-16`, `SC-18`, `SC-20` to `SC-22`, `SC-24`, `SC-29`).** Each independent adapter emits its own native result cleanly without a shared envelope wrapper or universal AST, `PdfDocument` decouples logical reading order and cross-page tables cleanly from `PageRecord` breaks, multi-column order and inline emphasis stay intact without deleted/struck prose leaking into clean views, and `DocxDocument` headers/footers resolve exact sections and all six parity slots.
- **AC-05 (verifies REQ-001-007, scenarios `SC-16`, `SC-22`, `SC-28` to `SC-30`).** Tabular prose structures and `XlsxWorkbook` sheets preserve spans, nested cell content, unexecuted formulas, types, raw formats, `unrendered` basis, leading-zero strings, sentinels, calendar epochs, `visible`/`hidden`/`very_hidden` visibility states, and comments while ignoring inflated `<dimension>` bounds and honoring `OPD-2` caps.
- **AC-06 (verifies REQ-001-008, scenarios `SC-24` to `SC-26`).** `PptxDeck` preserves visible and `show="0"` hidden slides, display labels, zero-slide masters (under both `allow_empty_static` modes), grouped shapes, master chrome isolation, speaker notes, native charts with detachable workbooks, paired PNG+SVG icons, `<a:uFill>` color underlines, and diagram topology gaps.
- **AC-07 (verifies REQ-001-009, scenarios `SC-31`, `SC-32`).** `HtmlDocument` `StructuredFact` overlays retain base-10 scale, negative signs, `fixed-zero` transforms, multiple facts per cell, stitched `ix:continuation` chains, and segregation of `<ix:hidden>`/`<ix:exclude>` subtrees.
- **AC-08 (verifies REQ-001-010, REQ-001-012, scenarios `SC-12`, `SC-18`, `SC-19`, `SC-24`, `SC-26`, `SC-33` to `SC-36`).** Static dynamic-HTML cases inside `doc_extract.html` resolve extract, suppress, exclude, and `needs_render` dispositions accurately across all eight patterns without executing scripts or duplicating consumer gates, substantive body `data-cfemail` contacts emit `obfuscated_contact` omission gaps while regulatory disclaimer boilerplate decodes deterministically with computed provenance (`ADR-003`), unconditional `omission` gaps capture infrequent inline rasters and strikeouts while consolidating repetitive tiles, and per-adapter Normative Table 2 classifications (`needs_ocr`, `needs_render`, non-synthetic failures) hold cleanly.
- **AC-09 (verifies REQ-001-013, scenarios `SC-15`, `SC-19`, `SC-21`, `SC-27`, `SC-29`, `SC-30`, `SC-35`).** Pure leaf `DocumentMetadata` isolates declared properties from forwarded/computed warnings and governance labels, `PdfDocument` `plain_reading_order` omits Markdown markers, default adapter views suppress deleted revisions and hidden/very-hidden sheets/slides cleanly with disclosure notes, `HtmlDocument.primary_article` isolates main article prose, and `_spans` UTF-8 `TextSpan`s exclude synthetic `[Page N]\n` framing cleanly.
