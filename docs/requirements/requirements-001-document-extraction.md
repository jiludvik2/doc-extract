---
type: requirements
id: REQUIREMENTS-001
status: proposed
---

# REQUIREMENTS-001: Shared Single-Document Extraction

> [!NOTE]
> Document `status: proposed`. This brief states product-level outcomes, domain concepts, and boundary contracts before architecture and design. Empirical corpus scans and low-level format edge cases live in [consumer-corpus-stress-test.md](../research/consumer-corpus-stress-test.md). Existing bootstrap files (`README.md`, `AGENTS.md`, and `src/doc_extract/cli.py`) predate these requirements and remain untouched until design acceptance.

## Purpose, problem, and intended outcome

Five independent pipelines (`agentic-skills`, `MarketData`, `SecurityEvidence`, `funding-data`, and `signal-works`) currently duplicate format sniffing, safety guards, text and table extraction, slide inspection, spreadsheet parsing, and static HTML cleanup. Ad-hoc fixes across consumers caused three recurring problems:

1. **Silent fidelity and numeric corruption.** Multi-column reading order collapses, inline raster formulas and strikeout annotations vanish, section headers attach wrong unit qualifiers, spreadsheet display strings diverge from formulas and date epochs, and tagged financial numbers lose scale or sign.
2. **Siloed and over-nested abstractions.** Pipelines represent documents, workbooks, decks, and archives inconsistently or recurse implicitly into nested files, obscuring citation offsets and inflating memory or risk.
3. **Fragmented security and archive handling.** Compressed streams, ZIP archives, owner-restricted PDFs, XML parsers, and dynamic HTML shells behave inconsistently across callers.

**Intended outcome:** Provide one deterministic, offline Python library and thin single-file CLI (`doc-extract`) grounded in one unified flat domain model (`ExtractionResult`: either `Document` or `ExtractionFailure`). Every call handles a single document, one bounded compressed wrapper layer (such as `.gz`), or one flat multi-file `.zip` inventory (supporting caller-driven second-hop retrieval), while refusing unsupported archives (such as `.rar`) cleanly. Consumers keep ownership of network acquisition, rendering, OCR, corpus traversal and manifests, and domain admissibility rules.

## Users, consuming systems, and scope boundaries

### Primary users and consuming systems

| Consumer System | Primary Inputs | Capabilities Required from `doc-extract` | Capabilities Owned by Consumer |
| :--- | :--- | :--- | :--- |
| `agentic-skills` (`tools/doc-extract`, `infer-document-schema`) | Regular file paths or raw bytes (`PDF`, `DOCX`, `PPTX`, `XLSX`, `HTML`, `XML`, text) | Deterministic reading order, structured tables, omission diagnostics, regular-file safety, projection views | Corpus directory walking, manifests, caching, stratified sampling, schema inference |
| `agentic-skills` (`deck-builder`) | Read-only `PPTX` and `DOCX` files or bytes | Slide order, hidden slides, masters, grouped shapes, tables, native chart series plus detachable workbooks, notes, tracked revisions | Presentation authoring, visual rendering, screenshot inspection |
| `llm-quant-factory` (`MarketData`) | Raw bytes with declared media hints (incl. `.gz` and `.zip` ESEF filings) | Signature sniffing, bounded single-layer unwrap, single-hop `.zip` inventory plus member retrieval, tagged financial facts, table row isolation | Filing admissibility, identifier matching, external API feeds, database storage |
| `llm-quant-factory` (`SecurityEvidence`) | Raw bytes (`PDF`, `DOCX`, `XLSX`, `HTML`, pre-rendered DOM, text) | Contiguous UTF-8 byte spans excluding synthetic framing, strict `fail_on_unusable`, owner-permissions PDF admission, section-scoped attachments, unexecuted spreadsheet formulas | HTTP and browser fetching, egress control, assent and empty-archive gates, chunking |
| `funding-data` | Financial prospectus `PDF` paths or bytes | Multi-column plain reading order without Markdown markers, split tables, inline raster math and strikeout gaps | LLM extraction and judging, bond schema mapping, database and sidecar storage |
| `signal-works` | Downloaded article `HTML` and pre-rendered DOM bytes | Landmark separation isolating main article prose from site chrome, passive author and publication metadata, JS-shell escalation | Fetching, RSS discovery, paywall detection, article storage |

### Explicit exclusions (out of scope)

1. **Corpus management and caching:** Directory traversal, conversion manifests, mtime or hash caches, staging directories, and atomic directory swaps remain strictly external.
2. **Self-driven multi-hop recursion:** `doc-extract` never automatically parses embedded workbooks, PDF file attachments, inline frame documents, or nested archive members in one call. Callers inspect returned `EmbeddedArtifact` descriptors and pull member bytes explicitly for subsequent hops.
3. **Network transfers, JS execution, and rendering:** HTTP fetching, DNS resolution, script execution, browser automation, OCR execution, and deck authoring remain outside `doc-extract`.
4. **Consumer domain admissibility gates:** Publisher assent overlays, cookie dismissal, login checks, paywall rules, and empty-search result detection belong to consumers.
5. **Pre-requirements repository bootstrap note:** `README.md` still references `corpus`, both `README.md` and `AGENTS.md` predate PPTX and XML support, and `src/doc_extract/cli.py` only parses `--version` and `--help`. Updating them waits until design acceptance.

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
        Single-hop admitted root aggregate
    }
    class DocumentMetadata {
        Declared, computed, and labels
    }
    class PageRecord {
        Physical page telemetry
    }
    class DocumentPart {
        Logical section, slide, sheet, landmark, or archive
    }
    class ContentUnit {
        Text, Grid, Visual, Formula, RecordTree, or Ref
    }
    class ContextAttachment {
        Scoped peripheral structured content
    }
    class EmbeddedArtifact {
        Detachable child descriptor and digest
    }
    class StructuredFact {
        Tagged financial fact overlay
    }
    class CoverageGap {
        Non-synthetic omission or limit gap
    }
    class SerializedView {
        Projection text and spans
    }

    ExtractionResult "1" <|-- "1" ExtractionFailure
    ExtractionResult "1" <|-- "1" Document
    Document "1" *-- "1" DocumentMetadata
    Document "1" *-- "*" PageRecord
    Document "1" *-- "*" DocumentPart
    Document "1" *-- "*" ContentUnit
    Document "1" *-- "*" ContextAttachment
    Document "1" *-- "*" EmbeddedArtifact
    Document "1" *-- "*" StructuredFact
    Document "1" *-- "*" CoverageGap
    Document "1" *-- "*" SerializedView
    DocumentPart "0..1" o-- "*" ContentUnit
    DocumentPart "0..1" o-- "*" DocumentPart
    ContextAttachment "1" o-- "*" ContentUnit
    ContentUnit "0..1" o-- "*" ContentUnit
```

### Term definitions

| Concept | Role in Unified Model | Key Invariants |
| :--- | :--- | :--- |
| **`ExtractionResult` and `ExtractionFailure`** | Union returning either an admitted `Document` or a terminal failure carrying typed code, reason, and available provenance. | Terminal failures emit zero primary content or synthetic body text. |
| **`Document`** | Flat single-hop root for one document, unwrapped stream, or archive inventory. | Never recursively parses nested documents inside a single call. |
| **`PageRecord`** | Orthogonal physical pagination layer (page number, canvas kind, usability, raster coverage) linked from logical units. | Preserves logical continuity when tables or prose span physical page breaks. |
| **`DocumentPart`** | Logical or landmark container (body, main article, site chrome, section, slide, worksheet, master or layout, shadow root, fallback block, streamed hidden payload, archive container). | Tracks visibility (`visible`, `hidden`, `very_hidden`), author display labels independently of order index, and zero-slide templates. |
| **`ContentUnit`** | Ordered union of atomic shapes: rich prose (`Text`), unified tables and grids (`Grid`), charts and visuals (`Visual`), non-raster math (`Formula`), semi-structured XML or JSON trees (`RecordTree`), and passive references (`ExternalRef`). | Unifies prose tables and spreadsheet worksheets cleanly, including nested units inside table cells. Deletes and strikeouts never enter clean default views. |
| **`ContextAttachment`** | Structured peripheral content (headers, footers, footnotes, endnotes, speaker notes, master chrome, comments, unit qualifiers) bound to its owning target with parity and inheritance. | Holds ordered `ContentUnit`s so header tables and formatting survive intact regardless of internal package numbering. |
| **`EmbeddedArtifact`** | Single-hop descriptor anchored to a host part, unit, or archive container (locator path, semantic role such as canonical report vs viewer wrapper, media type, size, digest). | Pairs each extractable child with an unexpanded gap and caller-invocable bounded byte extraction. |
| **`StructuredFact`** | Overlay binding inline tagged financial facts (concept, context, unit, scale, sign polarity, zero-display transforms, ordered multi-unit continuations) to target units and cells. | Never flips sign or drops scale. Isolates hidden declarations and excluded subtrees. |
| **`CoverageGap`** | Machine-readable omission, degradation, suppression summary, or budget notice anchored to target elements. | Replaces synthetic body strings (`"[No text extracted]"` forbidden). Flags infrequent inline body rasters and strikeout annotations unconditionally while consolidating repetitive decorative assets. |
| **`DocumentMetadata`** | Partition between untrusted author-declared properties, extractor-computed telemetry (compression wrappers, staleness mismatches, hint conflicts), and governance labels. | Author claims never overwrite extractor-measured counts or encoding states. |
| **`SerializedView`** | Consumer-selectable text projection (canonical structured, plain reading order, Markdown, primary article) mapping source spans by explicit UTF-8 bytes or Unicode codepoints. | Excludes synthetic structural framing from source-content span offsets and never splits multi-byte UTF-8 sequences. |

```mermaid
flowchart TD
    In["Raw bytes or regular file path"] --> Admit1["Normative Table 1 (Pass 1): Check caps, signature, hint, and access"]
    Admit1 -->|Locked, unsafe, corrupt, disallowed, or unsupported archive| Fail["Return ExtractionFailure"]
    Admit1 -->|Single-stream wrapper such as gzip| Unwrap["Unwrap one bounded layer and consume compression hint"]
    Unwrap -->|Unwrap error or second compressed layer| Fail
    Unwrap -->|Unwrapped payload| Admit2["Normative Table 1 (Pass 2): Check inner caps, signature, hint, and access"]
    Admit2 -->|Locked, unsafe, corrupt, disallowed, nested wrapper, or unsupported archive| Fail
    Admit2 -->|Inner supported doc| Extract["Build flat Document model (+ wrapper and owner provenance)"]
    Admit2 -->|Inner ZIP archive| Inventory["Build single-hop EmbeddedArtifact inventory"]
    Admit1 -->|Supported document| Extract
    Admit1 -->|Supported ZIP archive| Inventory
    Extract --> Classify["Normative Table 2: Classify outcome under caller policies"]
    Inventory --> Classify
    Classify -->|Unusable under fail_on_unusable| FailStrict["Return ExtractionFailure: unusable strict mode"]
    Classify -->|usable, partial, needs_ocr, or needs_render| Done["Return Document with Views and EmbeddedArtifact refs"]
    Done --> Pull["Caller may pull EmbeddedArtifact bytes for explicit hop 2"]
```

## Functional and quality requirements

### Admission, safety, compression, and archives

<!-- decision-table: hit_policy=unique; inputs=input_category:enum(supported_document, single_stream_compressed, supported_archive, unsupported_archive, unsupported_or_corrupt), hint_alignment:enum(matches_or_generic, conflicting_advisory, incompatible_text_for_binary_hint, disallowed_by_policy), access_check:enum(accessible, owner_permissions_pdf, locked_or_unsafe); outputs=admission_action, provenance_disclosure -->
| input_category | hint_alignment | access_check | admission_action | provenance_disclosure |
| :--- | :--- | :--- | :--- | :--- |
| * | disallowed_by_policy | * | reject_disallowed_format | disallowed_format_failure |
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

- **REQ-001-001.** *Single-document entry and determinism.* `doc-extract` shall expose an offline Python API accepting raw bytes (with optional advisory format hint and capture context such as pre-rendered DOM) or a validated regular file path (atomically refusing symbolic links, directories, FIFOs, and special files without blocking), plus the thin single-file CLI entry point (`src/doc_extract/cli.py`), yielding byte-identical structures, IDs, digests, and projections across repeated runs with zero corpus traversal, conversion manifests, or disk caches.
- **REQ-001-002.** *Extraction security and resource bounds.* Every ingestion and member-extraction path shall enforce configurable caps on compressed input size, actual decompressed byte output and expansion ratio (ignoring untrusted archive headers), entry counts, normalized relative archive paths (rejecting traversal segments, drive prefixes, symlinks, NUL bytes, and case-insensitive collisions), XML external entity and DTD safety (rejecting DTD prologs in office packages and untrusted standalone XML while allowing standard web document prologs with entity expansion and network access disabled), cumulative PDF stream decoding over filter allowlists scoped exclusively to text and structure streams (leaving undecoded image streams inspectable), and inflated spreadsheet dimension bounds.
- **REQ-001-003.** *Format detection, access state, and encoding fidelity.* Dispatch shall follow Normative Table 1 by byte signature (running Pass 2 after unwrapping single-stream compression), disclosing hint conflicts in computed metadata and rejecting unsupported legacy binaries, macro-enabled office files, plain-text payloads paired with binary container hints (`incompatible_text_for_binary_hint`), and formats disabled by caller policy such as un-hinted standalone raw XML when disabled (`disallowed_by_policy`). An advisory hint matching an unwrapped compression wrapper or generic stream is consumed during unwrap rather than causing a spurious inner mismatch warning, whereas specific inner content hints carry forward to Pass 2. PDFs protected only by owner permissions shall be admitted with `owner_permissions_notice` provenance (combined with wrapper provenance when unwrapped), while user-password-locked inputs fail closed. Plain text requires strict UTF-8 validation without `\ufffd` insertion. Markup formats shall decode via deterministic strict fallback across HTTP charset, byte order mark, document charset, UTF-8, and single-byte fallback only when interleaved NUL or multi-byte patterns are absent, failing closed on narrow-charset UTF-16 or UTF-32 spoofing.
- **REQ-001-004.** *General compressed streams and multi-file archives.* `doc-extract` shall distinguish document-native office packages (`DOCX`, `PPTX`, `XLSX`) from single-stream compressed wrappers and multi-file archives under one consistent rule set. First, single-stream compressed wrappers (`.gz`, alongside standard codecs such as `.bz2` and `.xz`) unwrap at most one bounded layer transparently under `REQ-001-002` caps, record wrapper provenance, run Normative Table 1 Pass 2 on the unwrapped payload, reject nested compression chains fail-closed, and route inner `.rar` or unsafe payloads cleanly to Pass-2 failure outcomes. Second, valid `.zip` archives (both general multi-file ZIPs and ESEF filing packages) are admitted flat as single-hop `EmbeddedArtifact` inventories (`partial` with `emit_archive_inventory`) tagging canonical report candidates vs viewer wrappers with zero automatic recursion, representing zero-entry ZIPs as empty inventories with an empty-archive `CoverageGap` and failing closed as `locked_or_unsafe` if opening or inspecting any password-encrypted entry requires credentials. Third, `.rar` and other proprietary or unsupported archive formats fail closed with a distinct typed `unsupported_archive` failure (`ExtractionFailure`) without invoking external native archive tools.

### Structural, tabular, visual, and static-HTML fidelity

- **REQ-001-005.** *Unified flat hierarchy and orthogonal pagination.* All extracted content shall map into the unified `Document` model decoupling physical pagination (`PageRecord`) from logical and landmark `DocumentPart` hierarchy, preserving authoring display labels separately from order indices and recording visibility states (`visible`, `hidden`, `very_hidden`) cleanly even when tables or clauses cross page boundaries.
- **REQ-001-006.** *Reading order, rich text, revisions, and structured attachments.* Prose extraction shall reconstruct multi-column reading order without repeating enclosing table text or splitting kerning tokens, retain semantic inline emphasis (bold, italic, underline, semantic color highlights, passive links, inline math notation, and tracked revision flags excluding deleted and struck text from clean default views), deduplicate conditional markup variants, and store peripheral headers, footers, footnotes, endnotes, speaker notes, comments, and unit qualifiers as structured `ContextAttachment` containers bound to exact owning targets and page parities regardless of internal archive naming.
- **REQ-001-007.** *Unified tabular and spreadsheet fidelity.* Prose tables and spreadsheets shall share unified tabular structures preserving merged spans, header roles, nested sub-units inside cells without silent dropping, populated vs empty vs span-covered cell states, unexecuted formula text alongside cached values, typed cell value kinds, raw format strings, display basis distinguishing unrendered locales, workbook calendar epoch flags, and explicit sentinel text distinct from omitted trailing blank ranges.
- **REQ-001-008.** *Read-only presentations and data visuals.* Presentation extraction shall cover visible slides, hidden slides, and zero-slide master templates in deck order, flatten grouped shapes, separate master boilerplate from slide-authored text, preserve speaker notes as attachments, extract native chart metadata (chart kind, categories, series) paired with detachable backing workbooks, consolidate co-located raster-and-scalable icon pairs, and disclose unextracted diagram or connector topology gaps.
- **REQ-001-009.** *Tagged financial facts.* Inline tagged financial disclosures (such as iXBRL) shall map aligned `StructuredFact` overlays carrying concept identity, context, unit, base-10 scale, sign polarity, zero-display transforms, and ordered multi-unit continuations without silently altering numeric sign or scale, segregating hidden header facts from primary prose and excluding excluded subtrees.
- **REQ-001-010.** *Strictly static HTML and script-heavy page handling.* With zero script execution, HTML extraction shall keep full semantic DOM content while tagging landmark roles (`article_main` vs chrome) and handling eight static patterns cleanly. It shall preserve server-streamed hidden payload blocks tied to fallback placeholders while discarding hidden UI chrome, separate substantive fallback containers from script-gate blocks (`needs_render`) and 0x0 tracking pixels, extract open declarative and serialized shadow trees while rejecting closed or inert templates with omission notices when script-referenced, capture opt-in passive JSON metadata strictly in declared metadata, separate tracking frames from content frames with detachable inline frame docs, propagate pre-rendered DOM capture caveats, flag obfuscated contact spans in `CoverageGap`, and strip inline base64 canvas bloat while reconstructing kerning text. Callers retain domain consent, paywall, and empty-search gates.

### Caller-pull artifacts, diagnostics, outcomes, and boundaries

- **REQ-001-011.** *Flat caller-pull embedded artifacts.* Nested office workbooks, PDF attachments, inline HTML frame sub-documents, and `.zip` archive entries shall never recurse automatically inside one extraction call. Instead `doc-extract` exposes anchored `EmbeddedArtifact` descriptors with digest and role metadata, emits an unexpanded gap, and provides a bounded read-only member byte retrieval capability enforcing `REQ-001-002` checks for caller-driven second hops.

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

- **REQ-001-012.** *Coverage gaps, non-synthetic text, and outcome discipline.* Missing or suppressed content shall appear solely in structured `CoverageGap` items and outcomes, never as synthetic body strings (`"[No text extracted]"`). Every infrequent inline body-flow raster graphic and text-altering strikeout or redaction annotation shall emit an `omission` gap regardless of whole-page area thresholds, while repetitive decorative assets consolidate into summary gaps. Outcomes follow Normative Table 2, keeping `.zip` inventories non-failing (`partial` with `emit_archive_inventory`) and permitted empty templates `usable` even under `fail_on_unusable`, and classifying watermark-masked raster scans and unhydrated placeholder script shells conservatively toward `needs_ocr` and `needs_render`.
- **REQ-001-013.** *Metadata isolation, governance labels, and projections.* `DocumentMetadata` shall isolate author-declared properties (including title, authors, publication dates, canonical URIs, and JSON metadata) from computed telemetry (wrapper provenance, staleness warnings on conflicting declared totals, encryption, hint mismatches) and governance labels. Core units project on demand into `SerializedView`s (`canonical_structured`, `plain_reading_order`, `markdown`, `primary_article`) using explicit UTF-8 byte or codepoint spans excluding synthetic framing, keeping `plain_reading_order` free of injected Markdown formatting markers, and suppressing deleted revisions and hidden or very-hidden parts by default with disclosure notes.
- **REQ-001-014.** *Offline operation, exhaustive source accounting, and consumer boundaries.* Execution shall remain 100% offline with zero network connections, external subprocesses, or local dereferencing of external URIs or package links, exhaustively accounting substantial source content across primary units, attachments, metadata, non-content suppressions, `EmbeddedArtifact`s, and `CoverageGap`s while respecting caller boundaries and parser neutrality.

## Observed baseline and consumer traceability

Five consumer repositories and empirical corpus scans motivate every obligation above. Pinned commits, inspected file paths, fixture counts, and format-level tag findings live in [consumer-corpus-stress-test.md](../research/consumer-corpus-stress-test.md).

| Consumer System | Key Baseline Needs and Verified Stress Evidence Summary | Primary Requirements Traced |
| :--- | :--- | :--- |
| `agentic-skills` and `deck-builder2` | Single-file safety and reading order separated from corpus manifests. PPTX hidden slides, 0-slide masters, grouped shapes, icon pairs, notes, and stale properties alongside DOCX headers, revisions, and footnotes | `REQ-001-001`, `REQ-001-005`, `REQ-001-006`, `REQ-001-007`, `REQ-001-008`, `REQ-001-013` |
| `MarketData` (`llm-quant-factory`) | Offline byte sniffing across Bronze NSM HTML, PDF, DOCX, XLSX, XML, gzip-wrapped HTML, general and ESEF `.zip` archives, owner-permissions PDFs, encoding mismatches, iXBRL transforms, and static Streaming SSR or `<noscript>` | `REQ-001-002`, `REQ-001-003`, `REQ-001-004`, `REQ-001-009`, `REQ-001-010`, `REQ-001-011`, `REQ-001-012` |
| `SecurityEvidence` (`llm-quant-factory`) | Strict `fail_on_unusable`, cumulative PDF stream decode caps, contiguous UTF-8 byte citation offsets excluding synthetic framing, section-scoped DOCX attachments, unexecuted formulas, Shadow DOM, and anti-spoof charset rules | `REQ-001-002`, `REQ-001-003`, `REQ-001-006`, `REQ-001-007`, `REQ-001-010`, `REQ-001-011`, `REQ-001-012`, `REQ-001-013` |
| `funding-data` | Reading-order plain text without Markdown noise across 412 EBRD prospectuses, split cross-page tables, ~1% inline raster math gaps, live strikeouts, and repetitive tiled signatures | `REQ-001-005`, `REQ-001-006`, `REQ-001-007`, `REQ-001-012`, `REQ-001-013` |
| `signal-works` | Static main-article extraction (`primary_article`) separating chrome, author and date metadata, JS-shell escalation, and strict encoding without silent replacement characters | `REQ-001-003`, `REQ-001-010`, `REQ-001-012`, `REQ-001-013`, `REQ-001-014` |

## Open product decisions

- **OPD-1: Default PDF extraction backend profile.** Balance pure-Python decoded-stream allowlist control (`SecurityEvidence`) against multi-column layout sorting and image geometry fidelity (`funding-data`, `agentic-skills`).
- **OPD-2: Maximum spreadsheet scale limits and streaming cell projection.** Define default row and cell truncation budgets and opt-in streaming for multi-million-cell workbooks.
- **OPD-3: Serialization defaults, coordinate basis, and `primary_article` heuristics.** Set default plain-text table formatting, default `utf8_bytes` vs `unicode_codepoints` projection basis, and chrome-filtering thresholds for `primary_article`.
- **OPD-4: Opt-in scope for framework script JSON beyond JSON-LD.** Define allowlisted script payload types, size caps, and mapping between metadata and `RecordTree` units.
- **OPD-5: De-obfuscation policy for obscured contact strings vs omission-only reporting.** Confirm whether contact obfuscation (such as Cloudflare email protection) strictly records an omission gap or offers opt-in provenance-attributed decoding.

## Acceptance criteria and representative examples

- **AC-01 (verifies REQ-001-001, REQ-001-014).** Given supported inputs via raw bytes or a validated regular file path (while rejecting symbolic links, FIFOs, and special files), `doc-extract` performs zero network calls or subprocess invocations, ignores corpus traversal and manifests, leaves external links unfetched, produces byte-identical outputs across repeat runs, and exhaustively accounts for source structures.
- **AC-02 (verifies REQ-001-002, REQ-001-003).** Given ZIP bombs, traversal or symlink archive entries, XML DTDs in office packages, plain-text error pages paired with binary container hints (`incompatible_text_for_binary_hint`), caller-disabled un-hinted raw XML (`disallowed_by_policy`), mismatched HTML or binary hints, or narrow-charset UTF-16 spoofs, `doc-extract` rejects unsafe or disallowed inputs cleanly, records hint mismatches on admitted files, admits valid HTML or XHTML DOCTYPE prologs and image-encoded scanned PDFs, admits owner-permissions-only PDFs while rejecting user-password locks, rejects non-UTF-8 plain text without `\ufffd`, and falls through strictly when HTML misdeclares UTF-8 symbols as ASCII.
- **AC-03 (verifies REQ-001-004, REQ-001-011).** Given a single-stream `.gz`-wrapped HTML or owner-permissions-only PDF blob, `doc-extract` consumes matching `.gz` wrapper hints cleanly, unwraps one bounded layer transparently with combined wrapper and owner provenance, and rejects chained `.gz` inside `.gz`, gzip bombs, inner `.rar` or `.tar` unsupported archives, and unsafe inner payloads via Pass 2. Given a general, zero-entry, or ESEF `.zip` archive (rejecting partially password-encrypted ZIPs as `locked_or_unsafe`), embedded office workbook, PDF attachment, or inline HTML frame, `doc-extract` avoids self-recursion, returns single-hop `EmbeddedArtifact` descriptors plus unexpanded gaps even under `fail_on_unusable`, and enforces `REQ-001-002` security limits during member byte retrieval. Given a `.rar` archive, `doc-extract` fails closed with a distinct typed unsupported-archive outcome without calling external tools.
- **AC-04 (verifies REQ-001-005, REQ-001-006).** Given a multi-section DOCX with inverted header numbering, header tables, tracked changes, conditional blocks, and nested cell tables alongside a multi-column PDF with cross-page tables and footnotes, `doc-extract` binds structured `ContextAttachment` units by exact section and parity, deduplicates conditional markup, separates deleted text from default clean flow, reconstructs column reading order, and maintains logical continuity across physical `PageRecord` breaks.
- **AC-05 (verifies REQ-001-007).** Given spreadsheets containing formulas, cached values, formatted literals, leading-zero text, sentinel strings, invalid leap-year serials, unrendered locales, hidden and very-hidden sheets, threaded comments, and inflated dimension headers, `doc-extract` preserves formulas, types, format strings, epochs, visibility states, and nested cell units accurately while ignoring inflated bounds.
- **AC-06 (verifies REQ-001-008).** Given a read-only PPTX with visible and hidden slides, mismatched display numbers, a zero-slide master template (verifying `empty_static` yields `usable` when `allow_empty_static` is enabled vs `failed_unusable` under `fail_on_unusable` when disabled), grouped shapes, paired icon assets, native charts backed by embedded workbooks, speaker notes, color underline emphasis, and connectors or SmartArt, `doc-extract` extracts slides, masters, chrome separation, chart series, and speaker notes cleanly, consolidates dual icons, attaches backing workbooks via `EmbeddedArtifact`, and reports topology gaps.
- **AC-07 (verifies REQ-001-009).** Given tagged financial filings containing scaled and sign-inverted facts without visual minus signs, zero-display dash transforms, multi-block continuations, multiple tagged facts inside one cell, hidden header facts, and excluded subtrees, `doc-extract` preserves exact scale, sign, stitched continuations, and excluded scopes accurately.
- **AC-08 (verifies REQ-001-010, REQ-001-012).** Given all eight static HTML+JS scenarios, ~1% inline raster formulas, live strikeout annotations, watermark-masked raster PDFs, empty JS shells, and repetitive micro-tiled signatures, `doc-extract` handles SSR payloads, three-way fallback vs JS-gate vs tracker classification, shadow roots, passive JSON meta, inline frames, obfuscation gaps, and fixed-canvas asset cleanup statically without touching caller domain gates, emits non-synthetic omission gaps for inline rasters and strikeouts while consolidating repetitive icons, and classifies outcomes cleanly per Normative Table 2.
- **AC-09 (verifies REQ-001-013).** Given multi-page documents with stale declared totals, enterprise governance labels, deleted revisions, hidden sheets, and scraped HTML chrome projected into canonical, plain reading order, Markdown, and primary-article views, `doc-extract` isolates untrusted declared properties from computed warnings and governance labels, ensures `plain_reading_order` contains zero injected Markdown headings or emphasis markers, filters default readable views cleanly with notices, omits synthetic markers from source-content span offsets, and never splits multi-byte UTF-8 characters.
