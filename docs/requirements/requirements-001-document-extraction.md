---
type: requirements
id: REQUIREMENTS-001
status: proposed
---

# REQUIREMENTS-001: Shared document extraction

## Purpose, problem, and intended outcome

### Problem statement

Five active repositories rebuild document extraction, sanitization, and text serialization logic separately across PDF, Word (DOCX), Excel (XLSX), HTML, XHTML, ESEF ZIP, and plain text. This duplication produces three concrete failures observed in repository code and architecture records:

1. **Inconsistent untrusted-input guards.** Newer code validates file types and bounds ZIP decompression, while two workbook readers in `MarketData` still call unbounded XML parsing directly on raw archive entries.
2. **Silent quantitative meaning loss in generic converters.** On December 2, 2026, `SecurityEvidence` proved that generic Markdown conversion erased material distinctions across ordinary regulatory fixtures. Swapping a calculated `5%` formula (`=10/200`) with a literal `£0.05` amount and a leading-zero text identifier (`"00123"`) with an integer (`123`) produced byte-identical Markdown digests, while generic Word conversion dropped section headers and footers that gave numeric table values their units and provisional status.
3. **Non-reusable packaging.** A hardened local extractor already exists in `agentic-skills`, but its non-package distribution prevents in-process imports, forcing other repositories to reimplement extraction and another skill to copy its DOCX logic verbatim.

### Intended outcome

`doc-extract` will deliver an importable Python package and a thin CLI that convert untrusted bytes or regular local files into bounded, repeatable, high-fidelity representations with explicit provenance and omission disclosure. Consuming repositories will replace duplicated format readers and safety checks with `doc-extract` while retaining HTTP downloads, browser automation, OCR execution, domain semantics, and durable storage inside each consumer.

### Authority and classification of statements

This brief is an initial proposal (`status: proposed`) awaiting human acceptance. It separates three statement kinds:

1. **Observed baseline facts** record inspected code and benchmarks from consuming repositories as non-governing context.
2. **Proposed requirements (`REQ-001-001` through `REQ-001-019`)** state intended observable obligations independently of Python packages, internal APIs, or storage designs.
3. **Open product decisions (`OPD-1` through `OPD-7`)** expose unresolved cross-repository policy conflicts with concrete options rather than inventing unapproved defaults.

## Users, consuming systems, and scope boundaries

### Actors and consuming systems

- **In-process library callers** in `MarketData`, `SecurityEvidence`, `funding-data`, `signal-works`, and Python skills pass byte buffers or regular local file paths within existing ingestion, gateway, and schema pipelines.
- **CLI operators and skill workflows** invoke single-file extraction (`file`) to inspect one local file or directory corpus caching (`corpus`) to build a local manifest-indexed cache.

### Responsibility boundary (Priority 4 view)

| Activity area | Owned by `doc-extract` | Owned by consuming system or operator |
| --- | --- | --- |
| Source input access | Reading regular local files safely without following symlinks and accepting caller-supplied byte buffers. | HTTP requests, redirects, IP pinning, authentication, Playwright browser runs, and anti-bot handling. |
| Admission and safety bounds | Byte-signature inspection, format conflict rejection, archive and XML bounds, decoded PDF stream caps, and monotonic deadlines. | Download size limits, network timeouts, URL allowlists, and OS or container sandboxing. |
| Format fidelity and extraction | Deterministic conversion of plain text, DOCX, XLSX, HTML, XHTML, ESEF ZIP, and born-digital PDF into typed payloads or text views. | Domain claim extraction, company-name matching, index eligibility, issuer declaration gates, and LLM prompting. |
| OCR and unreadable visuals | Detecting empty-text or raster-dominated PDF pages, classifying `needs_ocr` when allowed by caller policy, and attaching page diagnostics. | Deciding when OCR runs, calling an external OCR or vision service, and storing OCR text. |
| HTML mode selection | Providing distinct full-document modes (text or Markdown) and a main-article mode with metadata and title signals. | Selecting the mode suited to filings versus web articles, running full DOM declaration gates, and evaluating paywall shells. |
| Provenance and caching | Emitting immutable provenance, digests, coverage warnings, and optional atomic local CLI caches. | Long-term blob storage, databases, cross-document temporal merging, and application audit logs. |

### Explicit exclusions

`doc-extract` will exclude all of the following capabilities:

- Network transport, HTTP clients, cookie jars, headless browsers, and anti-bot challenge solvers.
- OCR execution on scanned documents and remote LLM or cloud conversion API calls during extraction.
- Heavyweight neural layout models as default extractors for born-digital documents.
- Domain semantics such as corporate-name resolution, listing assertions, publisher access-gate enforcement, or EBRD schema prompts.
- PowerPoint authoring or rendering, audio and video transcription, and application databases.

### Open-world admission and classification properties

1. **Single-snapshot scope.** Every library call evaluates one immutable byte buffer or regular file snapshot, and every `corpus` command evaluates one directory snapshot. Correlating facts across dated captures stays in consumers.
2. **Fail-closed burden of proof.** Safety, format validity, and completeness require positive checks before admitting data or reporting `succeeded`. Ambiguous signatures, resource cap breaches, and unrecognized destinations fail closed.
3. **High recall on omissions over silent false `succeeded` reports.** Reporting a `partial`, `needs_ocr`, or explicit `failed` result when elements or pages lack usable text is preferred over silently returning `succeeded` when units, section qualifications, or scanned pages are missing.

## Conceptual domain model (local to REQUIREMENTS-001)

This repository has no separate domain glossary because no other governing artifact shares these terms yet. Keep these definitions local here until another independent concern reuses them. The diagram below is a UML-style conceptual class diagram defining domain meaning, not a storage schema or Python API specification.

```mermaid
classDiagram
  class SourceInput {
    sourceKind: bytes or regularPath
    mediaTypeHint: String
    filenameHint: String
    sourceSha256: String
  }
  class ExtractionRequest {
    mode: ExtractionMode
    profile: CallerProfile
  }
  class ExtractionBudget {
    maxInputBytes: Int
    maxArchiveEntries: Int
    maxMemberBytes: Int
    maxTotalExpandedBytes: Int
    maxExpansionRatio: Int
    maxWorkbookSheets: Int
    maxVisitedCells: Int
    maxDecodedPdfBytes: Int
    maxOutputBytes: Int
    deadlineSeconds: Float
  }
  class ExtractionResult {
    status: OutcomeStatus
  }
  class ProvenanceRecord {
    extractorName: String
    extractorVersion: String
    backendVersions: String
    modeAndProfile: String
    budgetFingerprint: String
    contractVersion: String
  }
  class CoverageWarning {
    severity: String
    code: String
    location: String
    detail: String
  }
  class DocumentPayload {
    textOrMarkdown: String
    documentTitle: String
    resolvedEncoding: String
    author: String
    publishedDate: String
  }
  class PageSpan {
    pageNumber: Int
    utf8StartByte: Int
    utf8EndByte: Int
    usableText: Bool
    issueReason: String
  }
  class SectionArtifact {
    sectionIndex: Int
    utf8StartByte: Int
    utf8EndByte: Int
    headers: String
    footers: String
  }
  class WorkbookPayload {
    calendarSystem: String
    createdAt: String
    modifiedAt: String
  }
  class Sheet {
    name: String
    path: String
    sheetIndex: Int
  }
  class TypedCell {
    coordinate: String
    dataType: String
    rawValue: String
    formula: String
    cachedValue: String
    numberFormat: String
    dateSerial: Float
  }
  class CorpusCacheRun {
    manifestPath: String
    succeededCount: Int
    failedCount: Int
  }
  class CorpusManifestEntry {
    sourcePath: String
    sourceSha256: String
    outputPath: String
    entryStatus: OutcomeStatus
  }

  ExtractionRequest "1" --> "1" SourceInput : inspects
  ExtractionRequest "1" --> "1" ExtractionBudget : bounded by
  ExtractionRequest "1" --> "1" ExtractionResult : produces
  ExtractionResult "1" *-- "1" ProvenanceRecord : records
  ExtractionResult "1" *-- "0..*" CoverageWarning : discloses
  ExtractionResult "1" o-- "0..1" DocumentPayload : yields
  ExtractionResult "1" o-- "0..1" WorkbookPayload : yields
  DocumentPayload "1" *-- "0..*" PageSpan : spans
  DocumentPayload "1" *-- "0..*" SectionArtifact : binds
  CorpusCacheRun "1" *-- "0..*" CorpusManifestEntry : writes
  CorpusManifestEntry "0..1" --> "0..1" ExtractionResult : summarizes
  WorkbookPayload "1" *-- "1..*" Sheet : contains
  Sheet "1" *-- "0..*" TypedCell : holds
```

### Term definitions

- **`SourceInput`.** An immutable byte sequence or regular local file captured before digest computation alongside optional caller hints (`mediaTypeHint` and `filenameHint`) and its SHA-256 hash.
- **`ExtractionRequest`.** Caller invocation pairing one `SourceInput` with one `ExtractionMode`, one `CallerProfile` (`profile`), and one `ExtractionBudget`.
- **`ExtractionMode`.** Target output format selection: raw decoded text, normalized plain text, reading-order plain text, structured Markdown, structured workbook cells, or main-article extraction with metadata.
- **`CallerProfile`.** Caller policy parameters controlling open-world behavior pending `OPD-1` through `OPD-7`: raw XML enablement, HTML sniffing over `text/plain`, zero-text visual outcome policy (`fail_on_empty`, `allow_empty_success`, or `allow_needs_ocr`), output truncation mode, and PDF representation format.
- **`ExtractionBudget`.** Caller-configurable hard limits on raw input bytes, archive entry count and expansion, workbook sheet and cell counts, decoded PDF stream bytes, optional output bytes, and execution deadline.
- **`ExtractionResult`.** Complete immutable return object combining one `OutcomeStatus`, one `ProvenanceRecord`, zero or more `CoverageWarning` items, and at most one `DocumentPayload` or `WorkbookPayload`.
- **`OutcomeStatus`.** Immutable per-run classification chosen from four values: `succeeded`, `partial`, `needs_ocr`, and `failed`.
- **`ProvenanceRecord`.** Immutable metadata identifying the extractor code, active backend versions, mode and profile, effective budget fingerprint, and output contract version.
- **`CoverageWarning`.** Structured disclosure naming warning severity, code, location, and detail for omitted, truncated, fallback-decoded, or raster-obscured elements.
- **`DocumentPayload`.** Extracted UTF-8 text or Markdown payload alongside optional metadata (`documentTitle`, `resolvedEncoding`, `author`, `publishedDate`), physical `PageSpan` entries, and `SectionArtifact` bindings.
- **`PageSpan`.** Attribution mapping one 1-based physical PDF page number to its `utf8StartByte` and `utf8EndByte` offsets inside extracted UTF-8 bytes, usability flag, and issue reason when degraded.
- **`SectionArtifact`.** Explicit structural link binding one logical DOCX section index and its UTF-8 byte slice (`utf8StartByte`, `utf8EndByte`) covering that section's paragraphs and tables to its active headers and footers.
- **`WorkbookPayload`, `Sheet`, and `TypedCell`.** Typed spreadsheet extraction structures preserving workbook metadata and calendar (`1900` versus `1904`), ordered worksheet metadata, and cell-level formulas, cached values, data types, number formats, and raw date serials.
- **`CorpusCacheRun` and `CorpusManifestEntry`.** One synchronous CLI directory run producing verified cache outputs and `conversion-manifest.json` rows indexing every regular or rejected source (`sourcePath`, `sourceSha256`, `outputPath`, and `entryStatus`, plus incremental cache reuse metadata if selected under `OPD-6`).

## Functional and quality requirements

### A. Input admission, format dispatch, and untrusted-input bounds

- **REQ-001-001.** `doc-extract` must accept both in-memory bytes (with optional declared media type and filename hints) and filesystem paths. When given a filesystem path, it must capture source bytes cleanly from regular files without following symlinks, fail closed on symlinks, directories passed as single files, named pipes, sockets, and device nodes, and compute the source SHA-256 digest from the exact captured bytes passed to extraction.
- **REQ-001-002.** `doc-extract` must resolve document format deterministically from caller hints, byte signatures, container members, and caller policy flags (`raw_xml_allowed` and `html_sniff_overrides_plain_text`) strictly per the Normative Format Admission and Dispatch Decision Table below. Incompatible declarations (such as `application/pdf` lacking a `%PDF-` signature or HTML lacking ZIP signatures declared as `docx`) must fail closed with `reject_conflict`. Non-conflicting HTML fragments (`<p>Notice</p>`) and XML-prefixed XHTML declared as HTML must dispatch as HTML cleanly. Generic `application/octet-stream` hints must dispatch by detected signature and emit an advisory generic-hint notice.
- **REQ-001-003.** `doc-extract` must fail closed with structured diagnostics on encrypted archives or PDFs, legacy binary Office files (`.doc`, `.xls`, and `.docm` macro-enabled packages or OLE and VBA payloads even when renamed), malformed containers, and unsupported binary formats rather than guessing or returning silent empty success.

#### Normative format admission and dispatch decision table (Priority 3 view)

Wildcard `*` means any allowed value of that input column leaves the outcome unchanged. Input `declared_hint` splits omitted hints (`absent`) from `application/octet-stream` (`generic_octet`), plain text (`plain_text`), XML (`xml_declared`), HTML or XHTML (`html_or_xhtml`), `pdf`, `docx`, `xlsx`, generic `zip_container`, and unknown or unsupported declarations (`unsupported_declared`). Input `byte_signature` classifies raw payload bytes into `empty_bytes` (`0` bytes), binary signatures (`pdf`, `zip_docx`, `zip_xlsx`, `zip_esef`, `zip_other_or_corrupt`, `control_or_legacy_binary`), `html_or_xhtml`, `xml_markup` (`<?xml` or tag prefix not matched as HTML), and `utf_text` (valid non-control UTF text without binary headers, including HTML fragments served under `text/html`). Caller flags `raw_xml_allowed` (`true` for raw `.xml` corpus reading, `false` when standalone XML is rejected) and `html_sniff_overrides_plain_text` (`true` when untrusted HTTP text responses starting with HTML tags dispatch as HTML) resolve policy differences without overloading outputs. Hit policy `Unique` guarantees zero overlaps and zero gaps.

<!-- decision-table: hit_policy=unique; inputs=declared_hint:enum(absent, generic_octet, plain_text, xml_declared, html_or_xhtml, pdf, docx, xlsx, zip_container, unsupported_declared), byte_signature:enum(empty_bytes, pdf, zip_docx, zip_xlsx, zip_esef, zip_other_or_corrupt, html_or_xhtml, xml_markup, utf_text, control_or_legacy_binary), raw_xml_allowed:bool, html_sniff_overrides_plain_text:bool; outputs=dispatch_action, advisory_hint_notice -->

| declared_hint | byte_signature | raw_xml_allowed | html_sniff_overrides_plain_text | dispatch_action | advisory_hint_notice |
| --- | --- | --- | --- | --- | --- |
| unsupported_declared | * | * | * | reject_unsupported | false |
| != unsupported_declared | control_or_legacy_binary | * | * | reject_unsupported | false |
| != unsupported_declared | zip_other_or_corrupt | * | * | reject_unsupported_or_corrupt | false |
| {pdf, docx, xlsx, zip_container} | empty_bytes | * | * | reject_corrupt_empty | false |
| {absent, plain_text, xml_declared, html_or_xhtml} | empty_bytes | * | * | dispatch_empty_by_hint | false |
| generic_octet | empty_bytes | * | * | dispatch_empty_by_policy | true |
| {pdf, absent} | pdf | * | * | dispatch_pdf | false |
| generic_octet | pdf | * | * | dispatch_pdf | true |
| {plain_text, xml_declared, html_or_xhtml, docx, xlsx, zip_container} | pdf | * | * | reject_conflict | false |
| {docx, zip_container, absent} | zip_docx | * | * | dispatch_docx | false |
| generic_octet | zip_docx | * | * | dispatch_docx | true |
| {plain_text, xml_declared, html_or_xhtml, pdf, xlsx} | zip_docx | * | * | reject_conflict | false |
| {xlsx, zip_container, absent} | zip_xlsx | * | * | dispatch_xlsx | false |
| generic_octet | zip_xlsx | * | * | dispatch_xlsx | true |
| {plain_text, xml_declared, html_or_xhtml, pdf, docx} | zip_xlsx | * | * | reject_conflict | false |
| {zip_container, absent} | zip_esef | * | * | dispatch_esef_zip | false |
| generic_octet | zip_esef | * | * | dispatch_esef_zip | true |
| {plain_text, xml_declared, html_or_xhtml, pdf, docx, xlsx} | zip_esef | * | * | reject_conflict | false |
| {html_or_xhtml, xml_declared, absent} | html_or_xhtml | * | * | dispatch_html | false |
| generic_octet | html_or_xhtml | * | * | dispatch_html | true |
| plain_text | html_or_xhtml | * | true | dispatch_html | true |
| plain_text | html_or_xhtml | * | false | dispatch_text | false |
| {pdf, docx, xlsx, zip_container} | html_or_xhtml | * | * | reject_conflict | false |
| html_or_xhtml | xml_markup | * | * | dispatch_html | false |
| {absent, plain_text, xml_declared} | xml_markup | true | * | dispatch_xml_text | false |
| generic_octet | xml_markup | true | * | dispatch_xml_text | true |
| {absent, generic_octet, plain_text, xml_declared} | xml_markup | false | * | reject_raw_xml_disabled | false |
| {pdf, docx, xlsx, zip_container} | xml_markup | * | * | reject_conflict | false |
| html_or_xhtml | utf_text | * | * | dispatch_html | false |
| {absent, plain_text} | utf_text | * | * | dispatch_text | false |
| generic_octet | utf_text | * | * | dispatch_text | true |
| {xml_declared, pdf, docx, xlsx, zip_container} | utf_text | * | * | reject_conflict | false |

- **REQ-001-004.** `doc-extract` must enforce caller-configurable fail-closed bounds across every stage:
  - Raw input byte caps prior to format parsing.
  - Archive safety: maximum entry count, actual streamed per-member and cumulative decompressed byte limits, maximum compression expansion ratio, duplicate-entry rejection across case-folded normalized names, symlink-entry rejection, encrypted-entry rejection, nested-archive rejection, and member path checks rejecting empty names, NUL bytes, leading slashes, drive prefixes, and parent-directory traversal (`..`).
  - XML and HTML DTD safety: disabling external DTD loading, external entity expansion, network resolution, and huge XML trees across all parsers. Reject `DOCTYPE` declarations and `TargetMode="External"` relationships inside OOXML archives (`DOCX`, `XLSX`) and untrusted standalone XML paths, while allowing standard HTML5 and compliant XHTML `<!DOCTYPE html>` preambles during HTML, XHTML, and ESEF extraction (`REQ-001-009`, `REQ-001-010`) with entity and network access disabled. Passive hyperlinks in content remain inert and unfollowed.
  - Workbook safety: worksheet count bounds (`maxWorkbookSheets`), visited-cell bounds (`maxVisitedCells`) covering populated cells beyond declared sheet dimensions, and rejection of inconsistent row or cell coordinates.
  - PDF resource safety: cumulative decoded-stream byte limits (`maxDecodedPdfBytes`, including object streams), stream-filter allowlists rejecting unqualified filters, and monotonic execution deadlines (`deadlineSeconds`) verified before and during page processing.
  - Caller output byte caps (`maxOutputBytes`): when configured, exceedances must fail closed (`failed` with a size-limit diagnostic) by default, and clip output cleanly with an explicit truncation warning (`partial`) only when caller-selected truncation mode is enabled.
- **REQ-001-005.** For HTML, XHTML, and plain text, `doc-extract` must resolve character encoding deterministically from caller-declared media type charset, bounded leading `<meta>` charset declarations, strict UTF-8 decoding, and permitted single-byte fallback (`cp1252`, disclosed in `CoverageWarning`). It must reject UTF-16 and UTF-32 multi-byte sniffing traps cleanly and handle invalid or unrecognized charset labels deterministically without raising unhandled codec lookup exceptions.

```mermaid
flowchart TD
  Start([Receive SourceInput and ExtractionRequest]) --> RegCheck{Valid byte buffer or regular non-symlink file?}
  RegCheck -->|No: symlink, special file, or missing| FailAdm[Outcome: failed with admission error]
  RegCheck -->|Yes| SigCheck{Format signature and safety bounds valid?}
  SigCheck -->|No: conflict, encrypted, legacy, or cap hit| FailSaf[Outcome: failed with safety or conflict detail]
  SigCheck -->|Yes| RunPath[Run single selected extractor path before deadline]
  RunPath --> PathOk{Completed within resource and time budget?}
  PathOk -->|No: timeout, corruption, or filter error| FailRun[Outcome: failed without silent parser fallback]
  PathOk -->|Yes| StateSplit{Digital usable text and raster page status?}
  StateSplit -->|Digital non-raster text complete, zero raster gaps| OmissionCheck{Any omission or truncation present?}
  StateSplit -->|Digital text mixed with raster pages| OutPartMix[Outcome: partial with page and omission warnings]
  StateSplit -->|Raster pages only, or sparse raster watermark, no non-raster text| OcrPolicy{Caller zero_text_policy allows needs_ocr?}
  StateSplit -->|Zero text anywhere and zero raster gaps| EmptyOmit{Any omission or error occurred?}
  OcrPolicy -->|Yes: allow_needs_ocr| OutOcr[Outcome: needs_ocr with page diagnostics]
  OcrPolicy -->|No: fail_on_empty or allow_empty_success| FailOcr[Outcome: failed unusable visual or OCR disabled]
  OmissionCheck -->|Yes| OutPartWarn[Outcome: partial with omission warnings]
  OmissionCheck -->|No| OutSuccess[Outcome: succeeded with immutable provenance]
  EmptyOmit -->|Yes| FailOmitEmpty[Outcome: failed with omission and error detail]
  EmptyOmit -->|No| EmptyPolicy{Caller zero_text_policy allows empty success?}
  EmptyPolicy -->|Yes: allow_empty_success| OutSuccessEmpty[Outcome: succeeded empty valid input]
  EmptyPolicy -->|No: fail_on_empty or allow_needs_ocr| OutUnreadable[Outcome: failed unreadable empty input]
```

### B. Format fidelity and veracity obligations

- **REQ-001-006.** For plain-text formats (`.txt`, `.md`, `.csv`, `.tsv`, `.json`, and raw `.xml` when enabled), `doc-extract` must extract decoded text deterministically while preserving literal numeric and character data and supporting caller control over line-ending normalization. Valid empty plain-text inputs remain distinguishable from binary or NUL-byte rejections.
- **REQ-001-007.** For DOCX documents, `doc-extract` must offer caller-selectable normalized plain-text and structured Markdown modes that preserve reading order across paragraphs, direct tables, and nested tables (or emit an explicit loss warning when nested cells cannot be rendered intact without distortion), extract footnotes and endnotes, bind each `SectionArtifact` (`utf8StartByte` to `utf8EndByte`) to its active headers and footers so qualifications such as currency units or provisional status remain attributable to that section's tables and prose, and emit explicit `CoverageWarning` entries for unrepresented constructs (embedded drawings, images, objects, merged-cell approximations, equations, list-numbering approximations, unrecognized document blocks, and tracked changes or comments when excluded under `OPD-3`).
- **REQ-001-008.** For XLSX workbooks, `doc-extract` must extract structured typed workbook payloads (plus optional caller Markdown rendering) preserving document properties (`docProps/core.xml` creation and modification timestamps when present and `1900` versus `1904` date-system calendar), ordered worksheet names and archive paths, validated cell coordinates (`A1`), raw cell values, literal formula strings paired with cached values when present, value types distinguishing text identifiers (`"00123"`) from numeric values (`123`), explicit number format strings preserving unit and percentage semantics (`5%` distinct from `£0.05`), and raw date serial numbers alongside workbook calendar context so ambiguous `1900`-calendar serials `59` and `60` do not silently collapse onto the same date. Large workbooks must support bounded streaming row iteration without loading unbounded sheets unnecessarily.
- **REQ-001-009.** For HTML and XHTML documents, `doc-extract` must provide three separated, caller-selected modes alongside decoded page signals (`documentTitle` and `resolvedEncoding`, supporting downstream challenge-title checks without keeping consumer DOM declaration gates inside `doc-extract`):
  - **Full-document plain text.** Retains all document headings, paragraphs, list items, and tables after removing active script, style, noscript, and inert non-rendered `<template>` blocks, with no boilerplate stripping.
  - **Full-document Markdown.** Preserves full document structure, headings, links, lists, and tables, extracting visible notice content including open declarative shadow DOM (`<template shadowrootmode="open">`) while excluding inert templates and hidden script blocks and avoiding regulatory disclaimer removal.
  - **Main-article extraction.** Isolates editorial article body Markdown alongside best-effort normalized metadata (`documentTitle`, `author`, and `publishedDate` omitted cleanly when missing or invalid) while distinguishing absent article body (`None`) from short extracted text.
- **REQ-001-010.** For ESEF ZIP disclosures, `doc-extract` must apply complete archive and XML entity safety checks (`REQ-001-004`), exclude non-report metadata directories (`META-INF` and `__MACOSX`), select the primary inline-XBRL, XHTML, or HTML report member deterministically (prioritizing report directories deterministically), and apply full-document HTML extraction (`REQ-001-009`).
- **REQ-001-011.** For born-digital PDFs, `doc-extract` must support caller-selectable text representation profiles tailored to consumer needs: clean reading-order plain text across single-column and multi-column layouts without synthetic Markdown headings or inline error sentinels, page-marked UTF-8 text emitting 1-based physical `PageSpan` records (`utf8StartByte` to `utf8EndByte`) linking every passage to its physical page, and page-headed Markdown. Across profiles, it must detect page extraction errors, empty non-raster pages, and raster-dominated pages, apply the Outcome Classification Decision Table consistently across `zero_text_policy` profiles (`needs_ocr` when OCR diagnostics are requested vs. `failed` when strict OCR-disabled rejection applies), classify mixed digital and raster or mixed digital and empty-page PDFs with usable non-raster text as `partial`, and reject wholly unreadable non-raster zero-text PDFs as `failed`.

### C. Determinism, provenance, truthful outcome classification, and failure semantics

- **REQ-001-012.** Given identical source bytes, mode, profile, budget, and extractor version, `doc-extract` must return byte-identical extracted output with zero wall-clock timestamps, locale formatting variance, or random identifiers in extracted text. Every `ExtractionResult` (including post-admission failures) must attach an immutable `ProvenanceRecord` identifying extractor name, active backend versions, mode and profile, effective budget fingerprint, and output contract version for offline replay parity.
- **REQ-001-013.** `doc-extract` must classify every run into `succeeded`, `partial`, `needs_ocr`, or `failed` strictly per the Normative Outcome Classification Decision Table below. Whenever outcome is not `succeeded`, it must include structured `CoverageWarning` records or page diagnostics naming affected pages, constructs, fallback encodings, or truncation bounds.

#### Normative outcome classification decision table (Priority 3 view)

Wildcard `*` means any allowed value of that input column leaves the outcome unchanged. `text_coverage` partitions extracted content and raster inspection into five mutually exclusive states: `usable_without_raster` (usable text obtained, zero raster-dominated pages), `usable_plus_raster_pages` (non-raster digital pages yielded usable text, mixed with one or more raster-dominated pages), `raster_only_with_watermark` (sparse text from raster pages only, zero non-raster usable text), `raster_only_zero_text` (zero extractable text and at least one raster-dominated page), and `zero_text_no_raster` (zero extractable text and zero raster-dominated pages). Structural omissions, blank non-raster pages in multi-page PDFs, page extraction errors, and truncation set `omission_or_truncation` to `true` (`OPD-4` governs whether advisory notes such as `cp1252` fallback or generic `application/octet-stream` hints stay `none_or_advisory_only` or map to `omission_or_truncation = true`). Input `zero_text_policy` encodes caller expectation (`fail_on_empty` for `SecurityEvidence` and `MarketData`, `allow_needs_ocr` for `doc-extract` PDF OCR flagging, and `allow_empty_success` where valid zero-byte plain text or workbooks are accepted). Hit policy `Unique` guarantees zero overlaps and zero gaps.

<!-- decision-table: hit_policy=unique; inputs=admission:enum(admitted, safety_or_budget, unsupported_or_encrypted, malformed_or_conflict), text_coverage:enum(usable_without_raster, usable_plus_raster_pages, raster_only_with_watermark, raster_only_zero_text, zero_text_no_raster), omission_or_truncation:bool, zero_text_policy:enum(fail_on_empty, allow_empty_success, allow_needs_ocr); outputs=outcome_status, emit_content, diagnostics_required -->

| admission | text_coverage | omission_or_truncation | zero_text_policy | outcome_status | emit_content | diagnostics_required |
| --- | --- | --- | --- | --- | --- | --- |
| safety_or_budget | * | * | * | failed | false | error_detail |
| unsupported_or_encrypted | * | * | * | failed | false | error_detail |
| malformed_or_conflict | * | * | * | failed | false | error_detail |
| admitted | usable_without_raster | false | * | succeeded | true | none_or_advisory_only |
| admitted | usable_without_raster | true | * | partial | true | omission_warnings |
| admitted | usable_plus_raster_pages | * | * | partial | true | page_and_omission_warnings |
| admitted | raster_only_with_watermark | * | allow_needs_ocr | needs_ocr | true | raster_ocr_diagnostics |
| admitted | raster_only_with_watermark | * | {fail_on_empty, allow_empty_success} | failed | false | unreadable_or_ocr_disabled_error |
| admitted | raster_only_zero_text | * | allow_needs_ocr | needs_ocr | false | raster_ocr_diagnostics |
| admitted | raster_only_zero_text | * | {fail_on_empty, allow_empty_success} | failed | false | unreadable_or_ocr_disabled_error |
| admitted | zero_text_no_raster | true | * | failed | false | omission_and_error_detail |
| admitted | zero_text_no_raster | false | allow_empty_success | succeeded | true | none_or_advisory_only |
| admitted | zero_text_no_raster | false | {fail_on_empty, allow_needs_ocr} | failed | false | unreadable_empty_error |

- **REQ-001-014.** `doc-extract` must execute one deterministic extraction path per format and caller-selected profile. When that path fails validation, hits a resource limit, rejects an unqualified stream filter, or raises a parser error, it must report `failed` with diagnostics and never retry silently using another parser or lossy mode.

### D. Interfaces and dependency isolation

- **REQ-001-015.** `doc-extract` must expose a strictly typed, importable in-process Python package supporting `bytes` and regular `Path` inputs. Calling the library on in-memory `bytes` must execute with zero network requests, zero subprocess launches, and zero filesystem writes.
- **REQ-001-016.** `doc-extract` must provide a thin `file` CLI command over the library converting one regular file to stdout or a new destination file path, supporting optional structured JSON output carrying provenance, warnings, and page issues, refusing to overwrite existing or symlinked output targets by default, and returning non-zero exit codes on failures.
- **REQ-001-017.** `doc-extract` must provide a `corpus` CLI command converting a regular local directory tree into verified outputs indexed by `conversion-manifest.json` with consistent schema parity to single-file JSON output (recording provenance, `warnings`, and `page_issues`). It must reject overlapping source and output paths, traverse source trees without following symlinks or special files (recording unsafe tree members as `failed` manifest rows), build updates in an isolated sibling staging area, validate replaceability per the Corpus Target Replaceability Decision Table below before swapping backups, restore prior caches atomically if publish fails, and return exit `0` when all files pass, `1` when any file row fails, and `2` on fatal path, refusal, or publish errors.

#### Normative corpus cache target replaceability decision table (Priority 3 view)

Wildcard `*` means any value of that input column leaves the outcome unchanged. `valid_doc_extract_manifest` is `true` only when the destination holds a regular non-symlink `conversion-manifest.json` whose schema, source digests, and accounted output files verify cleanly. Hit policy `Unique` guarantees zero overlaps and zero gaps.

<!-- decision-table: hit_policy=unique; inputs=dest_is_symlink:bool, dest_exists:bool, dest_is_dir:bool, dest_nonempty:bool, valid_doc_extract_manifest:bool; outputs=allow_staging_swap, exit_status -->

| dest_is_symlink | dest_exists | dest_is_dir | dest_nonempty | valid_doc_extract_manifest | allow_staging_swap | exit_status |
| --- | --- | --- | --- | --- | --- | --- |
| true | * | * | * | * | false | exit_2_symlink_refusal |
| false | false | * | * | * | true | proceed_create_cache |
| false | true | false | * | * | false | exit_2_not_directory |
| false | true | true | false | * | true | proceed_replace_empty |
| false | true | true | true | true | true | proceed_replace_cache |
| false | true | true | true | false | false | exit_2_foreign_dir_refusal |

```mermaid
flowchart TD
  Start([Start corpus CLI with source and output directories]) --> PathsOk{Non-symlink non-overlapping directories?}
  PathsOk -->|No| ExitFatal[Exit 2: reject invalid or overlapping paths]
  PathsOk -->|Yes| DestOk{Target absent, empty, or valid doc-extract manifest?}
  DestOk -->|No: symlink, non-dir, or foreign files| ExitRefuse[Exit 2: refuse to clobber target directory]
  DestOk -->|Yes| Scan[Walk regular files into temp staging and flag unsafe entries as failed]
  Scan --> Process[Extract or reuse matching SHA-256 outputs per OPD-6 and write manifest]
  Process --> Publish{Backup move, staging swap, and verification succeed?}
  Publish -->|No: publish or verification error| Rollback[Restore backup directory, delete staging, and Exit 2]
  Publish -->|Yes| CountFails{Any per-file failed rows in manifest?}
  CountFails -->|Yes| DonePartial[Delete backup, print manifest path, and Exit 1]
  CountFails -->|No| DoneClean[Delete backup, print manifest path, and Exit 0]
```

- **REQ-001-018.** Consumers needing only specific formats or profiles must be able to install isolated optional dependency extras without pulling unrelated heavy backends or native binaries. Requesting a format or profile whose optional backend is unavailable must fail closed with an actionable error naming the missing capability.
- **REQ-001-019.** `doc-extract` must ensure all error logs, exceptions, and diagnostic fields exclude raw document body text excerpts (identifying only filename, error class, code, and physical page or section locator) so sensitive financial or client document contents do not leak into log channels, and must isolate noisy third-party parser logging so structured stdout or JSON streams stay clean.

### Modelling coverage note

Per Preflight modelling rules, this brief includes Conceptual Domain Model (Priority 1), three normative `Unique` Decision Tables for Format Dispatch, Outcome Classification, and Corpus Replaceability (Priority 3), Responsibility Boundary Matrix (Priority 4), Single-Document and Atomic Corpus Flowcharts (Priority 5), and Consumer Traceability Matrix (Supporting). Priority 2 (Statechart) did not trigger because `OutcomeStatus` values are stateless classifications computed per synchronous call and `corpus` cache swaps run as one synchronous command transaction rather than a persistent multi-event entity lifecycle (`OPD-6` covers future crash recovery if incremental state is promoted later). Priority 6 (Sequence) did not trigger because library and CLI execution runs synchronously in one local process.

## Observed baseline and consumer traceability (non-governing)

This section traces inspected source files and measured limits across existing repositories. It records current observations only, not requirements. Three concrete discrepancies exist against proposed obligations above: legacy `agentic-skills` `doc_extract.py` returns `status="success"` on `.docx` files even when structural warnings appear, omits `warnings` in `corpus` manifests (`conversion-manifest.json`), and treats `.html` and `.htm` as raw `utf8-text` while rebuilding every corpus file unconditionally on each run.

| Consuming repository and pinned SHA | Inspected files | Observed capabilities and limits | Mapped requirements |
| --- | --- | --- | --- |
| `agentic-skills` (`d95b8238`) | `agentic-skills/tools/doc-extract/doc_extract.py`, `agentic-skills/skills/personal-productivity/deck-builder/scripts/extract_docx.py`, `agentic-skills/skills/data-engineering/infer-document-schema/SKILL.md` | CLI-only packaging (`package = false`). Duplicated DOCX reader. `16 MiB` member and `64 MiB` total XML bounds with DTD and entity disabled. Raw `utf8-text` handling on `.html` and `.htm`. PDF `>=50%` single-image `needs-ocr` flag. Full-rebuild atomic `corpus` cache with SHA-256 manifest. | `REQ-001-001`, `REQ-001-004`, `REQ-001-006`, `REQ-001-007`, `REQ-001-011`, `REQ-001-013`, `REQ-001-015`, `REQ-001-016`, `REQ-001-017` |
| `llm-quant-factory` `MarketData` (`a704734d`) | `MarketData/src/marketdata/fca_nsm/text_extract.py`, `MarketData/src/marketdata/historical_research/lse_reference.py`, `MarketData/src/marketdata/historical_research/notice_inputs.py`, `MarketData/src/marketdata/historical_symbols/snapshot_history.py`, `MarketData/docs/adr/0047-historical-notice-html-parser.md`, `MarketData/docs/adr/0048-historical-notice-pdf-text-extraction.md` | Bounded ESEF ZIP and DOCX part reader (`2,048` entries, `64 MiB` member, `128 MiB` total, duplicate, symlink, traversal, and `DOCTYPE` checks) failing closed on empty HTML or PDF. Three separate `.xlsx` XML readers (two lacking ZIP bounds and `DOCTYPE` guards) reading `docProps/core.xml` creation dates and validating cell coordinates. Pinned `EXTRACTOR_VERSION` replay parity. | `REQ-001-002`, `REQ-001-004`, `REQ-001-007`, `REQ-001-008`, `REQ-001-009`, `REQ-001-010`, `REQ-001-012` |
| `llm-quant-factory` `SecurityEvidence` (`a704734d`) | `SecurityEvidence/src/security_evidence/gateway/extraction.py`, `SecurityEvidence/src/security_evidence/gateway/pdf_extract.py`, `SecurityEvidence/src/security_evidence/gateway/html_shell.py`, `SecurityEvidence/docs/adr/0021-document-extraction-libraries.md`, `SecurityEvidence/docs/adr/0023-document-conversion-by-format.md`, `SecurityEvidence/docs/design/design-007-single-adaptive-agent-continuity-assessment.md` | Untrusted `bytes` gateway (`32 MiB` PDF and `16 MiB` other raw limits, `8 MiB` ZIP member and `64 MiB` total ZIP bounds, `1,000` entries, `100:1` ratio, `20` sheets, `100,000` cells, `512,000` byte output limit, `64 MiB` decoded PDF stream cap, filter allowlist, monotonic deadlines). Proven XLSX formula, unit, and `1900` date-serial pitfalls plus section-linked DOCX headers and footers (`ADR-0023`). Physical page UTF-8 byte spans, `fail_on_empty` rejection on unreadable PDF and empty HTML, advisory `cp1252-fallback`, and strict single-parser no-fallback rule (`ADR-0023-D1`). | `REQ-001-002`, `REQ-001-003`, `REQ-001-004`, `REQ-001-005`, `REQ-001-007`, `REQ-001-008`, `REQ-001-009`, `REQ-001-011`, `REQ-001-012`, `REQ-001-013`, `REQ-001-014` |
| `funding-data` (`769cd761`) | `funding-data/backend/src/funding_data/extract/pdf.py`, `funding-data/docs/adr/009-tier3-only-reading-order-text.md`, `funding-data/.planning/spikes/008-pdf-extraction-methods-comparison/REPORT.md` | Multi-column financial PDF reading-order plain text without Markdown headers (`30/30` curated score in `ADR-009`, `238/240` broad 30-bond score in Spike 008 `REPORT.md`). Retained `.txt` reuse by source SHA-256 sidecar (`read_retained_text`). `STANDARDS §6` prohibition on logging extracted text excerpts. | `REQ-001-011`, `REQ-001-012`, `REQ-001-015`, `REQ-001-018`, `REQ-001-019` |
| `signal-works` (`f8e20e61`) | `signal-works/src/signal_works/content_types/article_download.py` | Main-article Markdown extraction plus normalized `title`, `author`, and `YYYY-MM-DD` publication date (`None` body distinguished from empty string), challenge-title inspection (`documentTitle`), and unknown-charset safe fallback. | `REQ-001-005`, `REQ-001-009`, `REQ-001-015`, `REQ-001-018` |

## Open product decisions

Seven policy questions conflict across existing repositories and remain unresolved pending product direction:

- **OPD-1: Built-in default resource caps versus caller-required budget profiles.** Inspected repositories disagree on defaults (`16 MiB` member and `64 MiB` total XML caps in `agentic-skills`, `2,048` entries, `64 MiB` member, and `128 MiB` total in `MarketData`, and `32 MiB` PDF, `16 MiB` other raw, `1,000` ZIP entries, `8 MiB` expanded entry, `64 MiB` total expanded ZIP, `100:1` ratio, `20` sheets, `100,000` cells, and `512,000` byte output limit in `SecurityEvidence` `DESIGN-007`). Options: (a) ship conservative strict defaults matching untrusted web bounds plus explicit caller budget overrides and named local-corpus profiles, or (b) require callers to construct `ExtractionBudget` explicitly with no built-in defaults. Recommendation: Option (a), preventing accidental unbounded calls while giving trusted local corpora higher configurable caps. Settled by product owner.
- **OPD-2: Raster-dominance detection rule on PDF pages.** `agentic-skills` triggers `image-dominated` when a single raster image covers at least `50%` of page area even when letterhead text exists, whereas `SecurityEvidence` checks usable extracted text only (`not text.strip()`). Options: (a) combine zero-usable-text and configurable raster coverage area thresholds (including cumulative raster coverage for tiled scans), or (b) check empty page text only by default with optional raster-ratio inspection. Recommendation: Option (a) with a documented configurable threshold so scanned pages carrying watermark headers still require OCR detection. Settled by product owner.
- **OPD-3: DOCX tracked changes (`w:ins`, `w:del`) and comments handling.** `agentic-skills` and `SecurityEvidence` exclude tracked edits and comments from body text and emit warnings. Options: (a) exclude tracked changes and comments from default body text and warn explicitly in v1, or (b) expose an opt-in structured revision mode. Recommendation: Option (a) for initial delivery to keep unapproved redlines out of clean body text. Settled by product owner.
- **OPD-4: Advisory provenance notes versus veracity omissions in `OutcomeStatus`.** `SecurityEvidence` treats `cp1252-fallback` and generic `application/octet-stream` hints as advisory coverage entries without marking an intact document `partial`, and `agentic-skills` previously returned `status="success"` even alongside DOCX missing-content warnings. Options: (a) separate `CoverageWarning.severity` into `omission` (sets `omission_or_truncation = true`, forcing `partial`) versus `advisory` (allows `succeeded` when text and tables are complete), or (b) treat every warning including fallbacks and generic MIME hints as `partial`. Recommendation: Option (a), keeping strict semantic veracity while remaining compatible with both `SecurityEvidence` and clean numbered-list documents. Settled by product owner.
- **OPD-5: PDF text profile strategy and zero-text visual failure policy.** Consumers require incompatible PDF behaviors: `funding-data` requires clean reading-order plain text without `## Page N` headers or `[No text extracted]` sentinels, `SecurityEvidence` requires `[Page N]` UTF-8 byte spans, cumulative decoded-stream metering, and hard `failed` rejection (`fail_on_empty`) on zero-text PDFs, while `agentic-skills` emits page-headed Markdown and returns `needs_ocr` (`allow_needs_ocr`) with exit code `0`. Options: (a) expose explicit caller-selectable PDF profiles (separating representation format and `zero_text_policy`), or (b) qualify one single engine satisfying both untrusted stream limits and multi-column reading order in a downstream ADR. Recommendation: keep explicit profile selection (`CallerProfile`) at the requirement boundary and let downstream `design-solution` benchmarks establish whether one backend can satisfy both profiles. Settled by product owner and downstream ADR.
- **OPD-6: `corpus` incremental cache reuse versus full rebuild and crash recovery scope.** Legacy `tools/doc-extract` rebuilds all corpus files every run while `funding-data` reuses retained text matching SHA-256 digests. Options: (a) support provenance-keyed incremental reuse when `sourceSha256` and `ProvenanceRecord` match an accounted cached file (plus full-rebuild flag), or (b) keep full corpus rebuild in v1. Separately settle whether interrupted `.OUTPUT.backup-...` recovery stays manual or requires crash-recovery commands. Recommendation: provenance-keyed cache reuse with safe full-rebuild fallback and manual backup-recovery runbook in v1. Settled by product owner.
- **OPD-7: Single-file CLI overwrite opt-in, HTML normalization, and raw XML defaults.** Legacy `tools/doc-extract` rejects overwriting an existing single-file output path unconditionally and handles `.html` as raw `utf8-text`, whereas library callers need distinct HTML normalization modes and strict raw XML rejection unless enabled (`raw_xml_allowed`). Options: confirm default `file` no-clobber behavior and whether explicit overwrite opt-in is desired, confirm whitespace normalization per HTML mode, and confirm default settings for `raw_xml_allowed` and `html_sniff_overrides_plain_text`. Settled by product owner.

## Acceptance criteria and representative examples

Every obligation (`REQ-001-001` through `REQ-001-019`) is exercised below across normal, boundary, failure, and real-filing cases.

- **AC-01 (verifies REQ-001-001, REQ-001-015, REQ-001-016).** Submitting a symlinked file, named pipe (FIFO), or directory to single-file extraction rejects it fail-closed before reading stream contents. Passing an existing destination file path to single-file CLI output refuses overwrite by default and preserves original target bytes. Calling in-memory `bytes` extraction creates zero temporary files, subprocesses, or network sockets, and its recorded SHA-256 digest matches the captured bytes.
- **AC-02 (verifies REQ-001-002, REQ-001-003).** Submitting valid `%PDF-` bytes labeled `text/html`, or HTML bytes labeled `application/pdf`, fails closed with `reject_conflict`. Submitting HTML fragment `<p>Notice</p>` or late-root `<!DOCTYPE html>` filing labeled `text/html` dispatches cleanly as HTML. Submitting valid HTML or PDF bytes labeled `application/octet-stream` extracts cleanly and records an advisory hint notice (keeping `succeeded` when intact under `OPD-4` Option a, or `partial` under Option b). Submitting an encrypted PDF, encrypted ZIP, legacy `.doc` or `.xls` binary, or `.docm` macro archive (even renamed `.docx`) fails closed with an unsupported or encrypted error.
- **AC-03 (verifies REQ-001-004).** Submitting a ZIP, DOCX, or XLSX package containing `../escape.xml`, duplicate case-folded entry paths, a symlink entry, a `<!DOCTYPE ...>` declaration in OOXML parts, an external entity, a `TargetMode="External"` relationship, or a member exceeding `maxMemberBytes` or `maxTotalExpandedBytes` aborts prior to returning extracted output (`failed`). Submitting compliant `<!DOCTYPE html>` HTML5 or ESEF XHTML succeeds with external DTDs and network access disabled. Submitting an XLSX sheet exceeding `maxWorkbookSheets` or `maxVisitedCells` or whose cell coordinate row disagrees with its parent row fails closed. Submitting a PDF exceeding `maxDecodedPdfBytes`, using an unqualified stream filter, or timing out against `deadlineSeconds` aborts with `failed`. Exceeding `maxOutputBytes` fails closed (`failed`) under default bounds and attaches a truncation warning (`partial`) only when explicit truncation mode is selected.
- **AC-04 (verifies REQ-001-005, REQ-001-006).** Extracting UTF-8 text, valid empty plain-text under `allow_empty_success`, and `cp1252` fallback bytes preserves exact literal numbers and records `cp1252` fallback in warnings when invoked. Decoding HTML carrying an unrecognized `<meta charset="invalid-test-charset">` resolves deterministically without raising unhandled `LookupError`. Submitting UTF-16 LE BOM bytes under a text profile fails closed cleanly rather than misdecoding. Submitting empty HTML `b""` under `fail_on_empty` fails closed (`failed`) rather than returning `succeeded`.
- **AC-05 (verifies REQ-001-007, REQ-001-013, REQ-001-019).** Extracting the two-section DOCX fixture containing `250` in Section 1 (header `"Amounts are in pence"`, footer `"Provisional figures"`) and `250` in Section 2 (header `"Amounts are in pounds"`, footer `"Audited figures"`) alongside nested tables and footnotes preserves header-to-table and footer-to-table attribution bound to each section's `SectionArtifact` byte offsets and retains footnote text. Including an omitted drawing or excluded tracked `<w:ins>` element attaches a `CoverageWarning` naming the construct (`partial` when `omission`) without leaking extracted body sentences into error logs or CLI JSON stderr streams.
- **AC-06 (verifies REQ-001-008, REQ-001-012).** Extracting the swapped XLSX fixture pair (Workbook A carrying formula `=10/200` formatted `5%` and string identifier `"00123"`, paired with Workbook B carrying literal `0.05` formatted `£0.05` and integer `123`) produces distinct structured workbook outputs retaining formula text, cached value, number format string, string type, `docProps/core.xml` timestamp metadata, and `A1` coordinates. Extracting `1900`-calendar serials `59` and `60` alongside a `1904`-calendar sheet keeps raw serials and calendar metadata distinct without collapsing serials `59` and `60` into one indistinguishable string. Repeat runs on identical inputs yield byte-identical output and matching provenance records.
- **AC-07 (verifies REQ-001-009, REQ-001-010).** Extracting a regulatory HTML notice under full-document text and full-document Markdown retains tables, transaction ratios, open declarative shadow-root notice text, and short disclaimers without boilerplate removal and exposes `documentTitle`. Extracting a web blog HTML page under main-article mode extracts article Markdown plus `documentTitle`, `author`, and `publishedDate` metadata (`None` body when an empty JS shell has no editorial content). Extracting an ESEF ZIP package ignores `META-INF` and `__MACOSX`, selects the primary report under full archive and entity safety limits, and applies full-document HTML fidelity.
- **AC-08 (verifies REQ-001-011, REQ-001-013, REQ-001-014).** Extracting a multi-column financial bond prospectus under the reading-order plain-text profile aligns labels and values without interleaving columns or inserting Markdown page headings. Extracting a multi-hundred-page regulatory filing under page-marked UTF-8 spans maps page-464 citations to physical page 464 via exact `utf8StartByte` and `utf8EndByte` spans. On mixed digital Page 1 plus raster Page 2, output classifies `partial` with page-level diagnostics. On a raster PDF carrying sparse watermark text on Page 1 and a blank non-raster Page 2, outcome follows `zero_text_policy` (`needs_ocr` under `allow_needs_ocr` or `failed` under `fail_on_empty`). On an all-scanned PDF or zero-text non-raster unreadable PDF, `fail_on_empty` returns `failed` without silently retrying another parser.
- **AC-09 (verifies REQ-001-017).** Running `doc-extract corpus` over a tree containing valid files and one symlink emits `conversion-manifest.json` matching single-file JSON provenance, warnings, and page diagnostics, logs the symlink as a `failed` row, and exits `1`. Running against an unrecognized non-empty destination directory exits `2` leaving target files untouched. Injecting a publish failure during atomic cache swap restores the prior cache untouched and exits `2`. Repeat runs with valid caches exit `0` when all regular files succeed.
- **AC-10 (verifies REQ-001-018).** Installing only core plain-text dependencies allows text extraction to succeed, while calling PDF or main-article HTML extraction without their optional extras fails closed (`failed`) with a clear diagnostic naming the missing optional backend.
