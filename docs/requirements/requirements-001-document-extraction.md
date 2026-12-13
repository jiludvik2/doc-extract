---
type: requirements
id: REQUIREMENTS-001
status: proposed
---

# REQUIREMENTS-001: Shared Single-Document Extraction

> [!NOTE]
> Document `status: proposed`. This brief states product-level outcomes, domain concepts, and boundary contracts before architecture and design. Detailed behavioral edge cases and empirical corpus benchmarks live in [extraction-test-scenarios.md](../verification/extraction-test-scenarios.md). Existing bootstrap files (`README.md`, `AGENTS.md`, and `src/doc_extract/cli.py`) predate these requirements and remain untouched until design acceptance.

## Purpose, problem, and intended outcome

Five independent pipelines (`agentic-skills`, `MarketData`, `SecurityEvidence`, `funding-data`, and `signal-works`) currently duplicate format sniffing, safety guards, text and table extraction, slide inspection, spreadsheet parsing, and static HTML cleanup. Ad-hoc fixes across consumers caused three recurring problems:

1. **Silent fidelity and numeric corruption.** Multi-column reading order collapses, inline raster formulas and strikeout annotations vanish, section headers attach wrong unit qualifiers, spreadsheet display strings diverge from formulas and date epochs, and tagged financial numbers lose scale or sign.
2. **Siloed and over-nested abstractions.** Pipelines represent documents, workbooks, decks, and archives inconsistently or recurse implicitly into nested files, obscuring citation offsets and inflating memory or risk.
3. **Fragmented security and archive handling.** Compressed streams, ZIP archives, owner-restricted PDFs, XML parsers, and dynamic HTML shells behave inconsistently across callers.

**Intended outcome:** Provide one deterministic, offline Python library and thin single-file CLI (`doc-extract`) grounded in one unified flat domain model (`ExtractionResult`: either `Document` or `ExtractionFailure`). Every call handles a single document, one bounded compressed wrapper layer (such as `.gz`), or one flat multi-file `.zip` inventory (supporting caller-driven second-hop retrieval), while refusing unsupported archives (such as `.rar`) cleanly. Consumers keep ownership of network acquisition, page rendering, OCR text recovery, corpus traversal and manifests, and domain admissibility rules; `doc-extract` permits only optional offline in-process visual-omission triage that emits `CoverageGap`, `PageRecord`, and outcome diagnostics without emitting OCR text or spawning subprocesses.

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
3. **Network transfers, JS execution, rendering, and OCR text recovery:** HTTP fetching, DNS resolution, script execution, browser automation, OCR text extraction into document content, and deck authoring remain outside `doc-extract`. Optional in-process offline visual-omission triage (producing only `CoverageGap`, `PageRecord`, and outcome diagnostics with zero subprocesses) is permitted as an optional package extra.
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
        Text, Grid, Visual, Formula, RecordTree, or ExternalRef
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
    ContentUnit "*" --> "*" PageRecord
    StructuredFact "*" --> "*" ContentUnit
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
    Admit1 -->|Locked, unsafe, corrupt, disallowed, mismatched, or unsupported archive| Fail["Return ExtractionFailure"]
    Admit1 -->|Single-stream wrapper such as gzip| Unwrap["Unwrap one bounded layer and consume compression hint"]
    Unwrap -->|Unwrap error or second compressed layer| Fail
    Unwrap -->|Unwrapped payload| Admit2["Normative Table 1 (Pass 2): Check inner caps, signature, hint, and access"]
    Admit2 -->|Locked, unsafe, corrupt, disallowed, mismatched, nested wrapper, or unsupported archive| Fail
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

- **REQ-001-001.** *Single-document entry and determinism.* `doc-extract` shall expose an offline Python API accepting raw bytes (with optional format hints or capture context) or a validated regular file path rejecting non-regular files and links atomically, alongside the thin single-file CLI (`src/doc_extract/cli.py`), yielding byte-identical results across repeat runs with zero corpus walking, manifests, or disk caches.
- **REQ-001-002.** *Extraction security and resource bounds.* Every ingestion and member-extraction path shall enforce configurable caps on input sizes, actual decompressed byte output and expansion ratios, archive entry counts, normalized non-traversal member paths (no symlinks, drive prefixes, NUL bytes, or case-insensitive duplicates), disabled XML external entities and DTD fetches (rejecting DTDs in office packages and standalone XML while admitting standard web prologs safely), decoded-only PDF stream filter allowlists keeping undecoded images inspectable, and untrusted spreadsheet dimension caps.
- **REQ-001-003.** *Format detection, access state, and encoding fidelity.* Dispatch shall follow Normative Table 1 by byte signature (with Pass 2 after unwrapping compression), recording hint mismatches, consuming matched compression hints during unwrap while forwarding inner hints, admitting owner-permissions-only PDFs with provenance while failing closed on user-password locks, rejecting binary hints backed by plain text or policy-disabled formats (such as un-hinted standalone XML when disabled), enforcing strict UTF-8 for plain text without `\ufffd`, and decoding markup strictly in precedence order across advisory or HTTP charset, byte order mark, document charset, UTF-8, and single-byte fallback (only when interleaved multi-byte NUL patterns are absent) while blocking narrow-charset UTF-16 or UTF-32 spoofing.
- **REQ-001-004.** *General compressed streams and multi-file archives.* Under Normative Table 1, single-stream compressed wrappers (such as `.gz`, `.bz2`, and `.xz`) unwrap at most one bounded layer transparently with wrapper provenance before Pass-2 validation (failing closed on nested compression), `.zip` containers (general and ESEF, zero-entry as empty inventory with gap, partially encrypted failing closed at archive level) expose flat single-hop `EmbeddedArtifact` inventories with zero auto-recursion, and `.rar` or other unsupported archives fail closed with a distinct typed `unsupported_archive` failure.

### Structural, tabular, visual, and static-HTML fidelity

- **REQ-001-005.** *Unified flat hierarchy and orthogonal pagination.* All extracted content shall map into the unified `Document` model decoupling physical pagination (`PageRecord`) from logical and landmark `DocumentPart` hierarchy, preserving authoring visibility (`visible`, `hidden`, `very_hidden`) and display labels independently of order across multi-page tables or prose.
- **REQ-001-006.** *Reading order, rich text, revisions, and structured attachments.* Prose extraction shall preserve multi-column reading order cleanly without duplicating enclosing table text or splitting words, retain inline emphasis, links, math notation, conditional deduplication, and revision flags (excluding deleted and struck text from clean default views), and bind structured `ContextAttachment` units (headers, footers, notes, comments, unit qualifiers) to exact owning targets and parities.
- **REQ-001-007.** *Unified tabular and spreadsheet fidelity.* Prose tables and worksheets shall normalize into shared tabular structures preserving spans, headers, nested cell sub-units, empty vs span-covered states, unexecuted formulas alongside cached values, typed cell value kinds, raw formats, display basis distinguishing unrendered locales, calendar epoch distortion flags, and sentinel values trimmed of unbounded trailing blanks.
- **REQ-001-008.** *Read-only presentations and data visuals.* Presentation extraction shall traverse visible slides, hidden slides, and zero-slide master templates in deck order, flatten grouped shapes, separate master chrome from slide content, retain speaker notes, extract native chart series alongside detachable workbooks, consolidate co-located paired icon assets, and disclose unextracted diagram or connector topology gaps.
- **REQ-001-009.** *Tagged financial facts.* Inline financial disclosures (such as iXBRL) shall populate aligned `StructuredFact` overlays preserving concept, context, unit, base-10 scale, sign polarity, zero-display transforms, and stitched multi-unit continuations without distorting values or exposing hidden declarations and excluded subtrees in body prose.
- **REQ-001-010.** *Strictly static HTML and script-heavy page handling.* With zero script execution, HTML extraction shall classify landmark roles (`article_main` vs chrome) over full DOM units while handling dynamic-HTML patterns statically: extracting streamed SSR hidden payloads while discarding ordinary hidden UI chrome and escalating unhydrated loading placeholders, extracting substantive fallback content while suppressing tracking pixels and escalating JS challenge gates, extracting open shadow trees while excluding closed or inert templates (emitting omission notices when script-referenced), recording opt-in passive JSON in declared metadata, detaching inline content frames while suppressing tracking frames, propagating pre-rendered DOM caveats, decoding obfuscated contacts inside boilerplate distribution chrome with computed provenance under `ADR-003` while emitting `obfuscated_contact` omission gaps for substantive body prose, and stripping inline base64 canvas bloat while reconstructing kerning words. Callers retain domain assent, paywall, and empty-search gates.

### Caller-pull artifacts, diagnostics, outcomes, and boundaries

- **REQ-001-011.** *Flat caller-pull embedded artifacts.* Nested office embeddings, PDF attachments, inline frame sub-documents, and `.zip` entries shall expose anchored `EmbeddedArtifact` descriptors paired with an unexpanded gap and a bounded member byte retrieval capability enforcing `REQ-001-002` checks for caller-controlled second hops without auto-recursion.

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

- **REQ-001-012.** *Coverage gaps, non-synthetic text, and outcome discipline.* Extraction limits shall report solely via structured `CoverageGap` items and outcomes (never synthetic placeholder body strings), emitting `omission` gaps unconditionally for text-altering strikeout or redaction annotations and for infrequent inline body rasters regardless of small-area thresholds unless optional offline in-process visual-omission triage confirms a flagged raster is decorative (never emitting OCR text into `ContentUnit`s, `ContextAttachment`s, `DocumentMetadata`, `CoverageGap`s, or `SerializedView`s) while consolidating repetitive decorative assets, and classifying yields strictly under Normative Table 2 with conservative classification toward `needs_ocr` and `needs_render` while keeping `.zip` inventories non-failing (`partial`) and permitted empty templates `usable` under `fail_on_unusable`.
- **REQ-001-013.** *Metadata isolation, governance labels, and projections.* `DocumentMetadata` shall isolate author-declared properties from computed telemetry (including wrapper provenance and staleness warnings) and governance labels, projecting core units on demand into `SerializedView`s (`canonical_structured`, `plain_reading_order`, `markdown`, `primary_article`) mapped cleanly to UTF-8 byte or codepoint spans excluding synthetic framing, keeping `plain_reading_order` free of injected Markdown markers, and suppressing deleted revisions and hidden or very-hidden parts by default with disclosure notes.
- **REQ-001-014.** *Offline operation, exhaustive source accounting, and consumer boundaries.* Execution shall remain strictly offline with zero network, subprocess, or external-URI dereferencing (any optional visual-omission triage extra executes strictly offline in-process without external binaries or subprocesses), exhaustively accounting significant source content across units, attachments, metadata, suppressions, artifacts, and gaps while respecting consumer boundaries and parser neutrality.

## Observed baseline and consumer traceability

Five consumer repositories ground every obligation in `REQUIREMENTS-001`. Concrete source commits, corpus counts, and scenario links live in [extraction-test-scenarios.md](../verification/extraction-test-scenarios.md).

| Consumer System | Primary Obligations and Baseline Needs | Requirements and Test Scenarios |
| :--- | :--- | :--- |
| `agentic-skills` and `deck-builder2` | Regular-file safety, reading order, hidden and 0-slide PPTX, paired icons, DOCX attachments and revisions, separated from corpus manifests | `REQ-001-001`, `REQ-001-005`, `REQ-001-006`, `REQ-001-007`, `REQ-001-008`, `REQ-001-011`, `REQ-001-012`, `REQ-001-013` (`SC-01`, `SC-22`, `SC-24` to `SC-27`) |
| `MarketData` (`llm-quant-factory`) | Offline byte sniffing across Bronze NSM formats, `.gz` wrappers, general and ESEF `.zip`s, owner-only PDFs, encoding mismatches, iXBRL, and static dynamic HTML | `REQ-001-002` to `REQ-001-007`, `REQ-001-009` to `REQ-001-013` (`SC-04`, `SC-06` to `SC-14`, `SC-17`, `SC-21`, `SC-23`, `SC-29` to `SC-33`, `SC-36`) |
| `SecurityEvidence` (`llm-quant-factory`) | Strict `fail_on_unusable`, decoded PDF caps, UTF-8 byte citation offsets excluding framing, section-scoped DOCX tables, unexecuted formulas, anti-spoof charset and `.rar` rules | `REQ-001-002` to `REQ-001-004`, `REQ-001-006`, `REQ-001-007`, `REQ-001-010` to `REQ-001-013` (`SC-02`, `SC-05`, `SC-06`, `SC-08`, `SC-09`, `SC-14`, `SC-19`, `SC-20`, `SC-28`, `SC-34`, `SC-35`, `SC-37`) |
| `funding-data` | Markdown-free reading-order text across 412 prospectuses, split cross-page tables, ~1% inline raster math gaps, strikeouts, and tiled signatures | `REQ-001-005` to `REQ-001-007`, `REQ-001-012`, `REQ-001-013` (`SC-15`, `SC-16`, `SC-18`, `SC-19`) |
| `signal-works` | Static main-article extraction (`primary_article`), author and date metadata, JS-shell escalation, and strict encoding without `\ufffd` | `REQ-001-003`, `REQ-001-010`, `REQ-001-012` to `REQ-001-014` (`SC-06`, `SC-33`, `SC-35`, `SC-38`) |

## Open product decisions

- **OPD-1: Default PDF extraction backend profile.** Proposed in [ADR-001](../decisions/adr-001-pdf-extraction-and-visual-triage-stack.md): core `pypdfium2` plus `pypdf` (`cryptography`) with optional in-process visual-omission triage extras (`[vision-macos]` via `ocrmac`, `[layout-triage]` via `docling-layout-heron`). Remains open until `ADR-001` acceptance.
- **OPD-2: Maximum spreadsheet scale limits and streaming cell projection.** Parsing dependency selection (`lxml.etree.iterparse` over `zipfile` streams) is proposed in [ADR-002](../decisions/adr-002-html-and-ooxml-parsing-stack.md); exact default row and cell truncation budgets and opt-in streaming thresholds remain open for downstream technical design.
- **OPD-3: Serialization defaults, coordinate basis, and `primary_article` heuristics.** Set default plain-text table formatting, default `utf8_bytes` vs `unicode_codepoints` projection basis, and chrome-filtering thresholds for `primary_article`. Open.
- **OPD-4: Opt-in scope for framework script JSON beyond JSON-LD.** Define allowlisted script payload types, size caps, and mapping between metadata and `RecordTree` units. Open.
- **OPD-5: De-obfuscation policy for obscured contact strings vs omission-only reporting.** Proposed in [ADR-003](../decisions/adr-003-html-contact-obfuscation-policy.md): boilerplate-scoped pure-Python decoding with computed provenance on chrome boilerplate alongside explicit `obfuscated_contact` `CoverageGap` reporting on substantive body contacts. Remains open until `ADR-003` acceptance.

## Acceptance criteria and representative examples

Every acceptance criterion below is verified through concrete fixture-backed scenarios (`SC-01` through `SC-38`) in [extraction-test-scenarios.md](../verification/extraction-test-scenarios.md).

- **AC-01 (verifies REQ-001-001, REQ-001-014, scenarios `SC-01`, `SC-38`).** Raw bytes or validated regular paths reject symlinks and special files, execute strictly offline with zero corpus operations or external dereferencing, account exhaustively for inputs, and yield byte-identical repeat runs.
- **AC-02 (verifies REQ-001-002, REQ-001-003, scenarios `SC-02` to `SC-09`, `SC-17`).** Archive bombs, path hazards, forbidden XML prologs, text-backed binary hints, policy-disabled formats, and spoofed encodings fail closed, while HTML DOCTYPE prologs, image-encoded scans, owner-permissions-only PDFs, and misdeclared ASCII-to-UTF-8 HTML admit with accurate provenance.
- **AC-03 (verifies REQ-001-004, REQ-001-011, scenarios `SC-10` to `SC-14`, `SC-23`, `SC-25`, `SC-35`, `SC-37`).** Single-stream `.gz` unwraps one bounded layer into Pass 2 while blocking chained wrappers and bombs, general and ESEF `.zip` archives (and office, PDF, or frame children) expose non-recursive single-hop `EmbeddedArtifact` inventories plus secure member byte retrieval (`fail_on_unusable` safe), and `.rar` fails closed as `unsupported_archive`.
- **AC-04 (verifies REQ-001-005, REQ-001-006, scenarios `SC-15`, `SC-16`, `SC-18`, `SC-20` to `SC-22`, `SC-24`, `SC-29`).** Logical hierarchy decouples cleanly from `PageRecord` breaks, multi-column order and inline emphasis stay intact without deleted prose leaking into clean views, and structured attachments resolve exact sections and parities.
- **AC-05 (verifies REQ-001-007, scenarios `SC-16`, `SC-22`, `SC-28` to `SC-30`).** Prose tables and spreadsheets preserve spans, nested cell units, unexecuted formulas, types, raw formats, calendar epochs, sheet visibility states, and comments while ignoring inflated bounds.
- **AC-06 (verifies REQ-001-008, scenarios `SC-24` to `SC-26`).** Read-only PPTX preserves visible and hidden slides, display labels, zero-slide masters (under both `allow_empty_static` modes), grouped shapes, master chrome isolation, speaker notes, native charts with detachable workbooks, paired icons, and diagram topology gaps.
- **AC-07 (verifies REQ-001-009, scenarios `SC-31`, `SC-32`).** Tagged financial facts retain scale, negative signs, zero-display transforms, per-fact cell bindings, stitched continuations, and segregation of hidden or excluded subtrees.
- **AC-08 (verifies REQ-001-010, REQ-001-012, scenarios `SC-12`, `SC-18`, `SC-19`, `SC-24`, `SC-26`, `SC-33` to `SC-36`).** Static dynamic-HTML cases resolve extract, suppress, exclude, and render-escalation dispositions accurately across all eight patterns without executing scripts or duplicating consumer gates, substantive body `data-cfemail` contacts emit `obfuscated_contact` omission gaps while regulatory disclaimer boilerplate decodes deterministically with computed provenance (`ADR-003`), `omission` gaps capture strikeouts unconditionally and infrequent inline rasters unless optional offline in-process visual-omission triage confirms decorative status (with zero OCR text emission across all `Document` fields) while consolidating decorative tiles, and Normative Table 2 classifies `needs_ocr`, `needs_render`, and non-synthetic failures accurately.
- **AC-09 (verifies REQ-001-013, scenarios `SC-15`, `SC-19`, `SC-21`, `SC-27`, `SC-29`, `SC-30`, `SC-35`).** Declared properties stay separate from computed warnings and governance labels, `plain_reading_order` omits Markdown markers, default projections suppress deleted revisions and hidden sheets cleanly with disclosure notes, and UTF-8 byte spans exclude synthetic framing.
