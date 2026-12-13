---
type: requirements
id: REQUIREMENTS-001
status: proposed
---

# REQUIREMENTS-001: Shared Single-Document Extraction

> [!NOTE]
> Document `status: proposed` (revised for Option C format-native payloads; architectural stack decisions [ADR-001](../decisions/adr-001-pdf-extraction-stack.md)–[ADR-004](../decisions/adr-004-pdf-visual-omission-triage-policy.md) are `accepted`). This brief states product-level outcomes, domain concepts, and boundary contracts before architecture and design. Detailed behavioral edge cases and empirical corpus benchmarks live in [extraction-test-scenarios.md](../verification/extraction-test-scenarios.md). Existing bootstrap files (`README.md`, `AGENTS.md`, and `src/doc_extract/cli.py`) predate these requirements and remain untouched until design acceptance.

## Purpose, problem, and intended outcome

Five independent pipelines (`agentic-skills`, `MarketData`, `SecurityEvidence`, `funding-data`, and `signal-works`) currently duplicate format sniffing, safety guards, text and table extraction, slide inspection, spreadsheet parsing, and static HTML cleanup. Ad-hoc fixes across consumers caused three recurring problems:

1. **Silent fidelity and numeric corruption.** Multi-column reading order collapses, inline raster formulas and strikeout annotations vanish, section headers attach wrong unit qualifiers, spreadsheet display strings diverge from formulas and date epochs, and tagged financial numbers lose scale or sign.
2. **Siloed and over-nested abstractions.** Pipelines represent documents, workbooks, decks, and archives inconsistently or recurse implicitly into nested files, obscuring citation offsets and inflating memory or risk.
3. **Fragmented security and archive handling.** Compressed streams, ZIP archives, owner-restricted PDFs, XML parsers, and dynamic HTML shells behave inconsistently across callers.

**Intended outcome:** Provide one deterministic, offline Python library and thin single-file CLI (`doc-extract`) combining a shared hardened ingress, security/unwrap boundary, and outer `ExtractionResult` envelope (`Document` carrying a format-native discriminated union `payload` or `ExtractionFailure`) with independent format-native adapters (`PdfDocument`, `HtmlDocument`, `DocxDocument`, `XlsxWorkbook`, `PptxDeck`, `XmlDocument`, `PlainText`, `ZipInventory`). Callers invoke either the format-sniffing `extract()` dispatcher or direct typed per-format entrypoints (`extract_pdf`, `extract_html`, `extract_docx`, `extract_xlsx`, `extract_pptx`, `extract_xml`, `extract_text`, `extract_zip_inventory`), while every call handles one single document, one bounded compressed wrapper layer (such as `.gz`, `.bz2`, or `.xz`), or one flat multi-file `.zip` inventory (supporting caller-driven second-hop retrieval) and refuses unsupported archives (such as `.rar`) cleanly. Consumers keep ownership of network acquisition, rendering, OCR, corpus traversal and manifests, and domain admissibility rules.

## Users, consuming systems, and scope boundaries

### Primary users and consuming systems

| Consumer System | Primary Inputs | Capabilities Required from `doc-extract` | Capabilities Owned by Consumer |
| :--- | :--- | :--- | :--- |
| `agentic-skills` (`tools/doc-extract`, `infer-document-schema`) | Regular file paths or raw bytes (`PDF`, `DOCX`, `PPTX`, `XLSX`, `HTML`, `XML`, text) via `extract()` | Deterministic reading order, structured native tables/sheets, omission diagnostics, regular-file safety, projection views | Corpus directory walking, manifests, caching, stratified sampling, schema inference |
| `agentic-skills` (`deck-builder`) | Read-only `PPTX` and `DOCX` files or bytes via `extract_pptx()` / `extract_docx()` or `extract()` | Native slide order, hidden slides, masters, grouped shapes, tables, native chart series plus detachable workbooks, notes, tracked revisions | Presentation authoring, visual rendering, screenshot inspection |
| `llm-quant-factory` (`MarketData`) | Raw bytes with declared media hints (incl. `.gz` and `.zip` ESEF filings) via `extract()` / `extract_html()` | Signature sniffing, bounded single-layer unwrap, single-hop `.zip` inventory plus member retrieval, tagged `StructuredFact`s, table row isolation | Filing admissibility, identifier matching, external API feeds, database storage |
| `llm-quant-factory` (`SecurityEvidence`) | Raw bytes (`PDF`, `DOCX`, `XLSX`, `HTML`, pre-rendered DOM, text) via `extract()` | Contiguous UTF-8 byte spans excluding synthetic framing, strict `fail_on_unusable`, owner-permissions PDF admission, section-scoped DOCX attachments, unexecuted XLSX formulas | HTTP and browser fetching, egress control, assent and empty-archive gates, chunking |
| `funding-data` | Financial prospectus `PDF` paths or bytes via `extract_pdf()` | Multi-column plain reading order without Markdown markers, cross-page tables, inline raster math and strikeout gaps | LLM extraction and judging, bond schema mapping, database and sidecar storage |
| `signal-works` | Downloaded article `HTML` and pre-rendered DOM bytes via `extract_html()` | Landmark separation isolating main article prose from site chrome (`primary_article`), passive author and publication metadata, JS-shell escalation | Fetching, RSS discovery, paywall detection, article storage |

### Explicit exclusions (out of scope)

1. **Corpus management and caching:** Directory traversal, conversion manifests, mtime or hash caches, staging directories, and atomic directory swaps remain strictly external.
2. **Self-driven multi-hop recursion:** `doc-extract` never automatically parses embedded workbooks, PDF file attachments, inline frame documents, or nested archive members in one call. Callers inspect returned `EmbeddedArtifact` descriptors and pull member bytes explicitly for subsequent hops.
3. **Network transfers, JS execution, and rendering:** HTTP fetching, DNS resolution, script execution, browser automation, OCR execution, and deck authoring remain outside `doc-extract`.
4. **Consumer domain admissibility gates:** Publisher assent overlays, cookie dismissal, login checks, paywall rules, and empty-search result detection belong to consumers.
5. **Pre-requirements repository bootstrap note:** `README.md` still references `corpus` and obsolete planned extras, both `README.md` and `AGENTS.md` predate PPTX and XML support, and `src/doc_extract/cli.py` only parses `--version` and `--help`. Updating them waits until design acceptance.

## Conceptual domain model

```mermaid
classDiagram
    direction LR
    class ExtractionResult {
        Outcome union
    }
    class ExtractionFailure {
        Typed error and partial provenance
    }
    class Document {
        Shared single-hop envelope
    }
    class DocumentMetadata {
        Declared, computed, and labels
    }
    class FormatPayload {
        Discriminated format-native union
    }
    class PdfDocument {
        PageRecords, reading order, tables, /StrikeOut gaps, attachments
    }
    class HtmlDocument {
        Landmarks, dynamic SSR/shadow, StructuredFacts, passive JSON, PageRecords
    }
    class DocxDocument {
        Sections, 6-slot headers/footers, nested tables, w:ins/w:del, comments
    }
    class XlsxWorkbook {
        Sheets visibility, cells/formulas/epochs, comments
    }
    class PptxDeck {
        Slides/hidden/display labels, 0-slide masters, charts, notes, icons
    }
    class XmlDocument {
        Validated standalone XML tree
    }
    class PlainText {
        Strict UTF-8 normalized text
    }
    class ZipInventory {
        Archive classification and ESEF role summary
    }
    class PageRecord {
        Physical PDF or fixed-canvas page telemetry
    }
    class EmbeddedArtifact {
        Detachable child descriptor and SHA-256 digest
    }
    class StructuredFact {
        Tagged iXBRL financial fact overlay
    }
    class CoverageGap {
        Non-synthetic omission, suppression, or budget gap
    }
    class SerializedView {
        Projection text and UTF-8 / codepoint spans
    }

    ExtractionResult "1" <|-- "1" ExtractionFailure
    ExtractionResult "1" <|-- "1" Document
    Document "1" *-- "1" DocumentMetadata
    Document "1" *-- "1" FormatPayload
    Document "1" *-- "*" EmbeddedArtifact
    Document "1" *-- "*" CoverageGap
    Document "1" *-- "*" SerializedView
    FormatPayload <|-- PdfDocument
    FormatPayload <|-- HtmlDocument
    FormatPayload <|-- DocxDocument
    FormatPayload <|-- XlsxWorkbook
    FormatPayload <|-- PptxDeck
    FormatPayload <|-- XmlDocument
    FormatPayload <|-- PlainText
    FormatPayload <|-- ZipInventory
    PdfDocument "1" *-- "*" PageRecord
    HtmlDocument "1" *-- "*" PageRecord
    HtmlDocument "1" *-- "*" StructuredFact
```

### Term definitions

| Concept | Role in Envelope & Format-Native Model | Key Invariants |
| :--- | :--- | :--- |
| **`ExtractionResult` and `ExtractionFailure`** | Generic outcome union returning either an admitted `Document` (typed `Document[PdfDocument]` etc. on direct entrypoints) or a terminal failure with typed code, reason, and provenance. | Terminal failures emit zero primary content or synthetic body text. |
| **`Document`** | Shared single-hop envelope carrying `outcome`, `metadata`, format-native `payload` (`FormatPayload`), `embedded_artifacts`, `gaps`, and requested `views`. | Never recursively parses nested documents in one call; keeps `embedded_artifacts` as the single source of pullable children. |
| **`DocumentMetadata`** | Partition between untrusted author-declared properties, extractor-computed telemetry (compression wrappers, decode provenance, staleness mismatches, hint conflicts), and governance labels. | Author claims never overwrite extractor-measured counts or encoding states. |
| **`FormatPayload` (8-variant discriminated union)** | Explicitly tagged native payload: `PdfDocument`, `HtmlDocument`, `DocxDocument`, `XlsxWorkbook`, `PptxDeck`, `XmlDocument`, `PlainText`, or `ZipInventory`. | Eliminates lossy cross-format translation; changes in one adapter stay isolated from unrelated format payloads. |
| **`PageRecord`** | Physical pagination record inside `PdfDocument` (`page_number`, canvas kind, usability, raster coverage) and `pdf2htmlEX` `HtmlDocument` (`<div id="pf...">`). | Logical tables or prose spanning physical `PdfDocument` page breaks stay logically linked rather than fragmenting per page (`SC-16`). |
| **`StructuredFact`** | Inline tagged financial overlay inside `HtmlDocument` (iXBRL concept, context, unit, base-10 scale, sign polarity, `fixed-zero` transforms, stitched `ix:continuation` chains). | Never flips sign or drops scale; isolates `<ix:hidden>` declarations and `<ix:exclude>` subtrees from body prose. |
| **`EmbeddedArtifact`** | Single-hop descriptor in `Document.embedded_artifacts` anchored to host locator (`.zip` entries, OOXML `embeddings/`, PDF `/EmbeddedFiles`, HTML `<iframe srcdoc>`) with media type, size, ESEF role, and SHA-256 digest. | Paired cleanly with an `embedded_document_not_expanded` `CoverageGap` and caller-invocable bounded member byte retrieval (`extract_member`). |
| **`CoverageGap`** | Machine-readable omission, degradation, obfuscation, suppression summary, or budget notice anchored to target payload elements. | Replaces synthetic body strings (`"[No text extracted]"` forbidden). Flags infrequent inline body rasters and `/StrikeOut` annotations unconditionally while consolidating repetitive tiles (`suppression_summary`). |
| **`SerializedView`** | Consumer-selectable text projection (`canonical_structured`, `plain_reading_order`, `markdown`, `primary_article`) pairing adapter-rendered segments with shared span calculation (`utf8_bytes` or `unicode_codepoints`). | Excludes synthetic structural framing from source-content span offsets and never splits multi-byte UTF-8 sequences. |

```mermaid
flowchart TD
    In["Raw bytes or regular file path via extract() or extract_<format>()"] --> Admit1["Normative Table 1 (Pass 1): Check O_NOFOLLOW/fstat caps, signature, hint, and access"]
    Admit1 -->|Locked, unsafe, corrupt, disallowed, mismatched, or unsupported archive| Fail["Return ExtractionFailure"]
    Admit1 -->|Single-stream wrapper such as .gz, .bz2, .xz| Unwrap["Unwrap one bounded layer and consume compression hint"]
    Unwrap -->|Unwrap error or second compressed layer| Fail
    Unwrap -->|Unwrapped payload| Admit2["Normative Table 1 (Pass 2): Check inner caps, signature, hint/target format, and access"]
    Admit2 -->|Locked, unsafe, corrupt, disallowed, mismatched, nested wrapper, or unsupported archive| Fail
    Admit2 -->|Inner supported doc| Extract["Build Document envelope with format-native payload (+ wrapper and owner provenance)"]
    Admit2 -->|Inner ZIP archive| Inventory["Build Document envelope with ZipInventory + single-hop EmbeddedArtifact refs"]
    Admit1 -->|Supported document| Extract
    Admit1 -->|Supported ZIP archive| Inventory
    Extract --> Classify["Normative Table 2: Classify outcome under caller policies"]
    Inventory --> Classify
    Classify -->|Unusable under fail_on_unusable| FailStrict["Return ExtractionFailure: unusable strict mode"]
    Classify -->|usable, partial, needs_ocr, or needs_render| Done["Return Document with SerializedViews and EmbeddedArtifact refs"]
    Done --> Pull["Caller may pull EmbeddedArtifact bytes via extract_member() for explicit hop 2"]
```

## Functional and quality requirements

### Admission, safety, compression, and archives

<!-- decision-table: hit_policy=unique; inputs=input_category:enum(supported_document, single_stream_compressed, supported_archive, unsupported_archive, unsupported_or_corrupt), hint_alignment:enum(matches_or_generic, conflicting_advisory, incompatible_text_for_binary_hint, typed_target_mismatch, disallowed_by_policy), access_check:enum(accessible, owner_permissions_pdf, locked_or_unsafe); outputs=admission_action, provenance_disclosure -->
| input_category | hint_alignment | access_check | admission_action | provenance_disclosure |
| :--- | :--- | :--- | :--- | :--- |
| * | disallowed_by_policy | * | reject_disallowed_format | disallowed_format_failure |
| * | typed_target_mismatch | * | reject_signature_mismatch | typed_format_mismatch_failure |
| * | incompatible_text_for_binary_hint | * | reject_signature_mismatch | binary_hint_text_mismatch_failure |
| unsupported_or_corrupt | matches_or_generic, conflicting_advisory | * | reject_unsupported_or_corrupt | failure_diagnostic |
| unsupported_archive | matches_or_generic, conflicting_advisory | * | reject_unsupported_archive | unsupported_archive_failure |
| supported_document, single_stream_compressed, supported_archive | matches_or_generic, conflicting_advisory | locked_or_unsafe | reject_locked_or_unsafe | access_or_safety_failure |
| single_stream_compressed, supported_archive | matches_or_generic, conflicting_advisory | owner_permissions_pdf | reject_inapplicable_access_state | invariant_violation_diagnostic |
| supported_document | matches_or_generic | accessible | extract_document | no_mismatch_notice |
| supported_document | conflicting_advisory | accessible | extract_document | hint_mismatch_notice |
| supported_document | matches_or_generic | owner_permissions_pdf | extract_document | owner_permissions_notice |
| supported_document | conflicting_advisory | owner_permissions_pdf | extract_document | hint_mismatch_with_owner_notice |
| single_stream_compressed | matches_or_generic | accessible | unwrap_once_then_recheck | compression_wrapper_notice |
| single_stream_compressed | conflicting_advisory | accessible | unwrap_once_then_recheck | compression_with_hint_mismatch |
| supported_archive | matches_or_generic | accessible | extract_archive_inventory | single_hop_inventory_notice |
| supported_archive | conflicting_advisory | accessible | extract_archive_inventory | inventory_with_hint_mismatch |

- **REQ-001-001.** *Dual API entrypoints, regular-file safety, and determinism.* `doc-extract` shall expose both a format-sniffing `extract()` dispatcher and direct typed per-format adapters (`extract_pdf`, `extract_html`, `extract_docx`, `extract_xlsx`, `extract_pptx`, `extract_xml`, `extract_text`, `extract_zip_inventory`) accepting raw bytes or a validated regular file path (rejecting symlinks and special files atomically), alongside the thin single-file CLI (`src/doc_extract/cli.py`), yielding byte-identical results across repeat runs with zero corpus walking, manifests, or disk caches.
- **REQ-001-002.** *Extraction security and resource bounds.* Every ingestion entrypoint (`extract()`, `extract_<format>()`, and `extract_member()`) shall enforce configurable caps on input sizes (`fstat`/buffer check before reading), actual decompressed byte output and expansion ratios, archive entry counts, normalized non-traversal member paths (no symlinks, drive prefixes, NUL bytes, or case-insensitive duplicates), disabled XML external entities and DTD fetches (rejecting DTDs in office packages and standalone XML while admitting standard web prologs safely), decoded-only PDF stream filter allowlists keeping undecoded images inspectable, and untrusted spreadsheet dimension caps.
- **REQ-001-003.** *Format detection, access state, and encoding fidelity.* `extract()` dispatch shall follow Normative Table 1 by byte signature (with Pass 2 after single-layer unwrap), recording `conflicting_advisory` hint mismatches, consuming matched compression hints during unwrap while forwarding inner hints, and cross-dispatching mismatched hints cleanly. Direct `extract_<format>()` calls shall also run Pass-1 single-layer unwrap and enforce strict byte-signature agreement with `<format>` (classifying bytes of another document or archive format as `typed_target_mismatch`, and plain-text error bodies under binary targets as `incompatible_text_for_binary_hint`, failing closed as `ExtractionFailure` rather than cross-dispatching `conflicting_advisory`). All entrypoints shall admit owner-permissions-only PDFs with provenance while failing closed on user-password locks, reject policy-disabled formats (`extract_xml` respects standalone XML policy), enforce strict UTF-8 for plain text without `\ufffd`, and decode markup strictly in precedence order across advisory or HTTP charset, byte order mark, document charset, UTF-8, and single-byte fallback (only when interleaved multi-byte NUL patterns are absent) while blocking narrow-charset UTF-16 or UTF-32 spoofing.
- **REQ-001-004.** *General compressed streams and multi-file archives.* Under Normative Table 1, single-stream compressed wrappers (`.gz`, `.bz2`, `.xz`) unwrap at most one bounded layer transparently with wrapper provenance before Pass-2 validation (failing closed on nested compression), `.zip` containers (general and ESEF, zero-entry as empty `ZipInventory` with gap, partially encrypted failing closed at archive level) populate `ZipInventory` plus flat single-hop `Document.embedded_artifacts` with zero auto-recursion, and `.rar` or other unsupported archives fail closed with a distinct typed `unsupported_archive` failure.

### Format-native payloads, fidelity, and static HTML

- **REQ-001-005.** *Format-native discriminated union payloads and pagination decoupling.* Each admitted `Document` shall wrap an explicitly tagged format-native payload (`PdfDocument`, `HtmlDocument`, `DocxDocument`, `XlsxWorkbook`, `PptxDeck`, `XmlDocument`, `PlainText`, or `ZipInventory`) without translating formats into one lowest-common-denominator document AST. `PdfDocument` and fixed-canvas `HtmlDocument` (`pdf2htmlEX`) shall retain physical `PageRecord` telemetry decoupled from logical blocks and cross-page tables (`SC-16`, `SC-36`), while preserving authoring visibility (`visible`, `hidden`, `very_hidden`) and author display labels independently of storage order in `XlsxWorkbook` and `PptxDeck`.
- **REQ-001-006.** *PDF and DOCX prose, reading order, revisions, and attachments.* `PdfDocument` and `DocxDocument` extraction shall preserve multi-column reading order cleanly without duplicating enclosing table text or splitting words, preserve rotated landscape tables and financial kerning, retain inline emphasis, links, math notation, `mc:AlternateContent` (`Choice`) deduplication, and `w:ins`/`w:del` revision flags (excluding deleted revisions and `/StrikeOut` text from clean default views while recording `/StrikeOut` omission gaps and `/CropBox` exclusions), bind structured DOCX headers/footers across `default`, `first_page`, and `even_page` parity slots (`is_linked_to_previous`) ignoring arbitrary XML part numbering (`header1`/`header2`) and skipping structural `separator` footnotes (`id=-1, 0`), attach DOCX comments and PDF currency/unit qualifiers cleanly, and capture `/EmbeddedFiles` (`PdfDocument`) and `word/embeddings/` (`DocxDocument`) descriptors.
- **REQ-001-007.** *Tabular prose and XLSX native workbook fidelity.* `PdfDocument`, `DocxDocument`, and `HtmlDocument` prose tables (preserving column/row spans and nested tables inside cells) and `XlsxWorkbook` worksheets (without evaluating formulas) shall preserve spans, nested cell content, empty vs merged span-covered states, unexecuted formulas alongside cached values, typed cell value kinds, raw formats, display basis distinguishing `unrendered` locales, leading-zero string vs numeric fidelity, explicit sentinels, calendar epoch distortion flags (`1900` serial `60` vs `1904` epoch), hidden rows/columns and `visible`/`hidden`/`very_hidden` sheet states, cell notes/threaded comments, `LabelInfo.xml`/sensitivity governance labels, and trimmed trailing blanks while ignoring inflated `<dimension>` tags and streaming within `OPD-2` budgets.
- **REQ-001-008.** *Read-only PPTX native deck fidelity.* `PptxDeck` extraction shall traverse visible slides, `show="0"` hidden slides, and zero-slide master templates in deck storage order while preserving separate display labels (`'9'`), flatten nested `<p:grpSp>` grouped shapes in reading order, separate master boilerplate chrome from slide-authored content, retain speaker notes, extract native chart categories and series alongside `ppt/embeddings/*.xlsx` descriptors, consolidate co-located paired PNG+SVG icon assets without omission flooding, retain `<a:uFill>` color underlines, record stale `app.xml`/dangling `<p14:sectionLst>` telemetry in `DocumentMetadata`, and disclose unextracted diagram, SmartArt, or `<p:cxnSp>`/`<a:custGeom>` connector topology gaps.
- **REQ-001-009.** *Tagged iXBRL financial facts in `HtmlDocument`.* Inline financial disclosures inside `HtmlDocument` (such as iXBRL) shall populate aligned `StructuredFact` overlays preserving concept, context, unit, base-10 scale, sign polarity, `ixt*:fixed-zero` transforms, multiple distinct tagged facts per cell, and stitched `ix:continuation` chains without distorting values or exposing `<ix:hidden>` declarations and `<ix:exclude>` subtrees in body prose.
- **REQ-001-010.** *Strictly static `HtmlDocument` and script-heavy page handling.* With zero script execution, `HtmlDocument` extraction shall classify container roles (`article_main` vs semantic chrome landmarks and trailing regulatory attribution disclaimers) statically across all patterns: extracting streamed SSR hidden payloads (`<div hidden id="S:*">`) while discarding ordinary UI `[hidden]` chrome and escalating unhydrated `<template id="B:*">` shells (`needs_render`), extracting substantive `<noscript>` fallback prose (`6ix`) while suppressing 0x0 tracking pixels and escalating JS gates, extracting open shadow trees (`shadowrootmode="open"`, `[data-se-open-shadow-root]`) while excluding closed/inert `<template>` blocks (emitting omission notices when script-referenced), recording JSON-LD and opt-in passive script JSON under `OPD-4` cleanly in `DocumentMetadata` / `HtmlDocument.passive_scripts`, detaching `<iframe srcdoc>` content frames as `EmbeddedArtifact` while suppressing tracking frames, propagating `browser_rendered_dom` caveats, decoding obfuscated `data-cfemail` contacts inside boilerplate distribution chrome with computed provenance under `ADR-003` while emitting `obfuscated_contact` omission gaps for substantive body prose, and stripping fixed-canvas `pdf2htmlEX` base64 bloat while mapping `<div id="pf...">` pagination to `PageRecord`s and reconstructing kerning words. Callers retain domain assent, paywall, and empty-search gates.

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

- **REQ-001-011.** *Flat caller-pull embedded artifacts.* Nested office embeddings, PDF `/EmbeddedFiles`, HTML `<iframe srcdoc>` payloads, and `.zip` entries shall populate anchored `EmbeddedArtifact` descriptors on `Document.embedded_artifacts` paired with `embedded_document_not_expanded` gaps and a bounded member byte retrieval capability (`extract_member`) enforcing `REQ-001-002` checks and Hop-1 SHA-256 verification for caller-controlled second hops without auto-recursion.
- **REQ-001-012.** *Coverage gaps, non-synthetic text, and outcome discipline.* Extraction limits shall report solely via structured `CoverageGap` items and outcomes (never synthetic placeholder body strings), emitting `omission` gaps unconditionally for infrequent inline body rasters and text-altering strikeout or redaction annotations while consolidating repetitive decorative assets (`suppression_summary`), and classifying yields strictly under Normative Table 2 with conservative classification toward `needs_ocr` and `needs_render` while keeping `.zip` inventories non-failing (`partial`) and permitted empty templates `usable` under `fail_on_unusable`.
- **REQ-001-013.** *Metadata isolation, governance labels, and non-AST projections.* `DocumentMetadata` shall isolate author-declared properties from computed telemetry (including wrapper provenance, `ADR-003` decode provenance, and staleness warnings) and governance labels. Independent format adapters shall support projecting their native payloads on demand into shared `SerializedView`s (`canonical_structured`, `plain_reading_order`, `markdown`, `primary_article`) using common span-offset projection (`utf8_bytes` or `unicode_codepoints`) excluding synthetic framing (`[Page N]\n`), keeping `plain_reading_order` free of injected Markdown markers, suppressing deleted revisions and `hidden`/`very_hidden` parts by default with disclosure notes, and defining applicability across all eight payloads (`primary_article` isolates main article chrome on `HtmlDocument`, yields readable primary text cleanly on document payloads, and emits summary text on `ZipInventory`).
- **REQ-001-014.** *Offline operation, exhaustive source accounting, and consumer boundaries.* Execution shall remain strictly offline with zero network, subprocess, or external-URI dereferencing, exhaustively accounting significant source content across format-native structures, metadata, suppressions, `EmbeddedArtifact`s, and `CoverageGap`s while respecting consumer boundaries and parser neutrality.

## Observed baseline and consumer traceability

Five consumer repositories ground every obligation in `REQUIREMENTS-001`. Concrete source commits, corpus counts, and scenario links live in [extraction-test-scenarios.md](../verification/extraction-test-scenarios.md).

| Consumer System | Primary Obligations and Baseline Needs | Requirements and Test Scenarios |
| :--- | :--- | :--- |
| `agentic-skills` and `deck-builder2` | Regular-file safety, reading order, native `PptxDeck` hidden and 0-slide masters, paired icons, `DocxDocument` attachments and revisions, separated from corpus manifests | `REQ-001-001`, `REQ-001-005`, `REQ-001-006`, `REQ-001-007`, `REQ-001-008`, `REQ-001-011`, `REQ-001-012`, `REQ-001-013` (`SC-01`, `SC-22`, `SC-24` to `SC-27`) |
| `MarketData` (`llm-quant-factory`) | Offline byte sniffing (`extract()`) and direct HTML calls across Bronze NSM formats, `.gz` wrappers, general and ESEF `.zip`s, owner-only PDFs, encoding mismatches, iXBRL `StructuredFact`, and static dynamic HTML | `REQ-001-002` to `REQ-001-007`, `REQ-001-009` to `REQ-001-013` (`SC-04`, `SC-06` to `SC-14`, `SC-17`, `SC-21`, `SC-23`, `SC-29` to `SC-33`, `SC-36`) |
| `SecurityEvidence` (`llm-quant-factory`) | Strict `fail_on_unusable`, decoded PDF caps, UTF-8 byte citation offsets excluding framing, section-scoped `DocxDocument` tables, unexecuted `XlsxWorkbook` formulas, anti-spoof charset and `.rar` rules | `REQ-001-002` to `REQ-001-004`, `REQ-001-006`, `REQ-001-007`, `REQ-001-010` to `REQ-001-013` (`SC-02`, `SC-05`, `SC-06`, `SC-08`, `SC-09`, `SC-14`, `SC-19`, `SC-20`, `SC-28`, `SC-34`, `SC-35`, `SC-37`) |
| `funding-data` | Direct `extract_pdf()` Markdown-free reading-order text across 412 prospectuses, split cross-page tables, ~1% inline raster math gaps, strikeouts, and tiled signatures | `REQ-001-005` to `REQ-001-007`, `REQ-001-012`, `REQ-001-013` (`SC-15`, `SC-16`, `SC-18`, `SC-19`) |
| `signal-works` | Direct `extract_html()` main-article extraction (`primary_article`), author and date metadata, JS-shell escalation, and strict encoding without `\ufffd` | `REQ-001-003`, `REQ-001-010`, `REQ-001-012` to `REQ-001-014` (`SC-06`, `SC-33`, `SC-35`, `SC-38`) |

## Open product decisions

- **OPD-1: Default PDF extraction backend profile.** Accepted in [ADR-001](../decisions/adr-001-pdf-extraction-stack.md) and [ADR-004](../decisions/adr-004-pdf-visual-omission-triage-policy.md): pure-Python `pypdf` (`cryptography`) security and structure preflight paired with `pypdfium2` page text extraction (keeping PDF rendering and visual-omission triage excluded).
- **OPD-2: Maximum spreadsheet scale limits and streaming cell projection.** Parsing dependency selection (`lxml.etree.iterparse` over `zipfile` streams) is accepted in [ADR-002](../decisions/adr-002-html-and-ooxml-parsing-stack.md); exact default row and cell truncation budgets and opt-in streaming thresholds for `XlsxWorkbook` remain open for downstream technical design.
- **OPD-3: Serialization defaults, coordinate basis, and `primary_article` heuristics.** Set default plain-text table formatting, default `utf8_bytes` vs `unicode_codepoints` projection basis, and chrome-filtering thresholds for `primary_article`. Open.
- **OPD-4: Opt-in scope for framework script JSON beyond JSON-LD.** Define allowlisted script payload types, size caps, and mapping between `DocumentMetadata` and `HtmlDocument.passive_scripts`. Open.
- **OPD-5: De-obfuscation policy for obscured contact strings vs omission-only reporting.** Accepted in [ADR-003](../decisions/adr-003-html-contact-obfuscation-policy.md): boilerplate-scoped pure-Python decoding with computed provenance on chrome boilerplate alongside explicit `obfuscated_contact` `CoverageGap` reporting on substantive body contacts.

## Acceptance criteria and representative examples

Every acceptance criterion below is verified through concrete fixture-backed scenarios (`SC-01` through `SC-38`) in [extraction-test-scenarios.md](../verification/extraction-test-scenarios.md).

- **AC-01 (verifies REQ-001-001, REQ-001-014, scenarios `SC-01`, `SC-38`).** Raw bytes or validated regular paths across both `extract()` and direct `extract_<format>()` entrypoints reject symlinks and special files, execute strictly offline with zero corpus operations or external dereferencing, account exhaustively for inputs, and yield byte-identical repeat runs.
- **AC-02 (verifies REQ-001-002, REQ-001-003, scenarios `SC-02` to `SC-09`, `SC-17`).** Archive bombs, path hazards, forbidden XML prologs, text-backed binary hints, policy-disabled formats, wrong-format payloads passed to `extract_<format>()`, and spoofed encodings fail closed, while HTML DOCTYPE prologs, image-encoded scans, owner-permissions-only PDFs, and misdeclared ASCII-to-UTF-8 HTML admit with accurate provenance.
- **AC-03 (verifies REQ-001-004, REQ-001-011, scenarios `SC-10` to `SC-14`, `SC-23`, `SC-25`, `SC-35`, `SC-37`).** Single-stream wrappers (`.gz`, `.bz2`, `.xz`) unwrap one bounded layer into Pass 2 across both `extract()` and `extract_<format>()` while blocking chained wrappers and bombs, general and ESEF `.zip` archives (`ZipInventory`) and office, PDF, or frame children expose non-recursive single-hop `Document.embedded_artifacts` plus secure `extract_member()` retrieval (`fail_on_unusable` safe), and `.rar` fails closed as `unsupported_archive`.
- **AC-04 (verifies REQ-001-005, REQ-001-006, scenarios `SC-15`, `SC-16`, `SC-18`, `SC-20` to `SC-22`, `SC-24`, `SC-29`).** Each admitted format populates its matching `FormatPayload` cleanly without lossy universal-AST translation, `PdfDocument` decouples logical reading order and cross-page tables cleanly from `PageRecord` breaks, multi-column order and inline emphasis stay intact without deleted/struck prose leaking into clean views, and `DocxDocument` headers/footers resolve exact sections and all six parity slots.
- **AC-05 (verifies REQ-001-007, scenarios `SC-16`, `SC-22`, `SC-28` to `SC-30`).** Tabular prose structures and `XlsxWorkbook` sheets preserve spans, nested cell content, unexecuted formulas, types, raw formats, `unrendered` basis, leading-zero strings, sentinels, calendar epochs, `visible`/`hidden`/`very_hidden` visibility states, and comments while ignoring inflated `<dimension>` bounds and honoring `OPD-2` caps.
- **AC-06 (verifies REQ-001-008, scenarios `SC-24` to `SC-26`).** `PptxDeck` preserves visible and `show="0"` hidden slides, display labels, zero-slide masters (under both `allow_empty_static` modes), grouped shapes, master chrome isolation, speaker notes, native charts with detachable workbooks, paired PNG+SVG icons, `<a:uFill>` color underlines, and diagram topology gaps.
- **AC-07 (verifies REQ-001-009, scenarios `SC-31`, `SC-32`).** `HtmlDocument` `StructuredFact` overlays retain base-10 scale, negative signs, `fixed-zero` transforms, multiple facts per cell, stitched `ix:continuation` chains, and segregation of `<ix:hidden>`/`<ix:exclude>` subtrees.
- **AC-08 (verifies REQ-001-010, REQ-001-012, scenarios `SC-12`, `SC-18`, `SC-19`, `SC-24`, `SC-26`, `SC-33` to `SC-36`).** Static dynamic-HTML cases resolve extract, suppress, exclude, and render-escalation dispositions accurately across all eight patterns without executing scripts or duplicating consumer gates, substantive body `data-cfemail` contacts emit `obfuscated_contact` omission gaps while regulatory disclaimer boilerplate decodes deterministically with computed provenance (`ADR-003`), unconditional `omission` gaps capture infrequent inline rasters and strikeouts while consolidating decorative tiles, and Normative Table 2 classifies `needs_ocr`, `needs_render`, and non-synthetic failures accurately.
- **AC-09 (verifies REQ-001-013, scenarios `SC-15`, `SC-19`, `SC-21`, `SC-27`, `SC-29`, `SC-30`, `SC-35`).** Declared properties stay separate from computed warnings and governance labels inside `DocumentMetadata`, `plain_reading_order` omits Markdown markers, default projections suppress deleted revisions and hidden/very-hidden sheets/slides cleanly with disclosure notes, and UTF-8 byte spans exclude synthetic framing across all supported payloads.
