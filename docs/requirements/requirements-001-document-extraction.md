---
type: requirements
id: REQUIREMENTS-001
status: proposed
---

# REQUIREMENTS-001: Shared Single-Document Extraction

> [!NOTE]
> Document `status: proposed`. This brief defines intended product behavior and the generalised single-document domain model before architecture design and implementation. Pre-requirements repository files (`README.md`, `AGENTS.md`, and `src/doc_extract/cli.py`) still reflect the initial `v0.0.1` bootstrap scaffold and remain untouched until an accepted design phase updates them.

## Purpose, problem, and intended outcome

Across the operator's active repositories, five independent pipelines (`agentic-skills`, `MarketData`, `SecurityEvidence`, `funding-data`, and `signal-works`) reimplement format sniffing, archive and XML safety checks, PDF text and table extraction, Word inspection, spreadsheet parsing, slide inspection, and HTML static DOM sanitization. Because each consumer solved only its immediate bug list, three systemic defects recur across them:

1. **Silently degraded or corrupted extractions.** Multi-column PDF reading order collapses without warning, inline raster formulas and PDF strikeout annotations vanish silently inside text streams, OOXML headers from one section carry incorrect unit qualifiers into another, Excel number formats diverge from raw numeric cells or date epochs, and inline XBRL numeric tags lose scale, negative signs, or `fixed-zero` transforms when reduced to flat text.
2. **Siloed and over-nested representations.** Document pipelines model prose files, slide decks, spreadsheets, and HTML pages through incompatible structures or attempt implicit recursive expansion of archives and embedded files, duplicating safety guards while obscuring provenance and byte-level or codepoint-level citation extents.
3. **Fragmented security and static-HTML gaps.** XML entity expansion guards protect some paths while third-party parsers bypass them, owner-permissions-only PDFs fail alongside locked files in strict consumers, fixed-canvas (`pdf2htmlEX`) HTML bloats output with megabytes of inline base64 fonts, and React Streaming SSR payloads, declarative Shadow DOM, `<noscript>` fallbacks, and obfuscated contacts behave inconsistently across extractors.

**Intended outcome:** Establish one hardened, deterministic, offline single-document extraction library and thin single-file CLI entry point (`doc-extract`) grounded in a single unified flat conceptual model (`ExtractionResult`: either `Document` or terminal `ExtractionFailure`). Every supported input yields either a typed `ExtractionFailure` or a lossless `Document` aggregate combining ordered logical units, orthogonal pagination, structured section-scoped attachments, rich inline and numeric overlays, detachable single-hop `EmbeddedArtifact` descriptors, granular `CoverageGap` diagnostics, separated `declared` vs `computed` metadata, and source-span-mapped views. Consumers retain full ownership of HTTP and browser acquisition, multi-file corpus traversal and manifests, second-hop artifact traversal, domain admissibility gates, and downstream LLM extraction.

## Users, consuming systems, and scope boundaries

### Primary users and consuming systems

| Consumer System | Primary Inputs | Core Capabilities Needed from `doc-extract` | Capabilities Owned by Consumer |
| :--- | :--- | :--- | :--- |
| `agentic-skills` (`tools/doc-extract`, `infer-document-schema`) | Single PDF, DOCX, PPTX, XLSX, HTML, XML, or plain text file path or raw bytes | Normalized logical reading order, explicit omission diagnostics, regular-file path validation, projection views without corpus traversal | Directory walking, `conversion-manifest.json`, cache management, stratified sampling, schema inference |
| `agentic-skills` (`deck-builder`) | Read-only PPTX and DOCX paths or bytes | Slide order, hidden slides, masters and layouts, recursive grouped shapes, tables, native chart series plus detachable `.xlsx`, speaker notes, dual PNG+SVG grouping, tracked changes and comments | Deck creation, visual rendering, screenshot inspection, styling feedback |
| `llm-quant-factory` (`MarketData`: FCA NSM and Historical Research) | Raw bytes with declared media type for PDF, DOCX, XLSX, HTML, XHTML, iXBRL, XML, and ESEF ZIP | Format sniffing, `ix:nonFraction` scale, sign, `fixed-zero`, and `continuation` telemetry, fixed-canvas `pdf2htmlEX` handling, table row isolation, single-hop ESEF member inventory plus member byte extraction | NSM filing admissibility, HTTP transport gunzipping, company and identifier matching, LSE JSON API extraction, market database persistence |
| `llm-quant-factory` (`SecurityEvidence` Gateway) | Raw bytes (`pdf`, `docx`, `xlsx`, `html`, `browser_rendered_dom`, plain text) | Contiguous UTF-8 citation byte extents excluding synthetic framing, owner-permissions PDF admission, section-scoped DOCX headers and footers, XLSX unexecuted formulas and format types, fail-closed `fail_on_unusable` mode, offline safety caps | HTTP and Playwright or TinyFish fetching, SSRF egress control, publisher use-declaration and empty-archive gates, passage chunking, SQLite attempt stores |
| `funding-data` | Financial prospectus PDF paths or raw bytes | Accurate reading-order plain-text projection without Markdown syntax noise, inline raster math and table structure preservation, inline annotation awareness | Tier-3 LLM extraction and judging, bond schema mapping, DuckDB persistence, sidecar text caching |
| `signal-works` | Downloaded article HTML and `browser_rendered_dom` bytes with media hints | Static landmark tagging separating `article_main` from site chrome, `primary_article` projection view, passive RFC-8259 JSON metadata extraction (`ld+json`), author and publication metadata, `needs_render` escalation on script shells and JS challenge blocks | HTTP or Scrapling fetching, RSS discovery, Medium or LinkedIn paywall detection, article front-matter storage |

### Explicit exclusions (out of scope)

1. **Corpus management and caching:** Recursive directory traversal, `conversion-manifest.json` generation, incremental mtime or hash caches, sidecar directory staging, and atomic directory swaps remain completely outside `doc-extract`.
2. **Self-driven multi-hop recursion:** Parsing embedded OOXML files (`word/embeddings/`, `ppt/embeddings/`), PDF file attachments, HTML `<iframe srcdoc>`, or child files inside an ESEF ZIP automatically inside one extraction call is excluded. Callers inspect returned `EmbeddedArtifact` descriptors and explicitly invoke the bounded member byte reader followed by a second `doc-extract` call.
3. **Network transfers, transport decoding, JS execution, and rendering:** HTTP fetching, DNS resolution, HTTP `Content-Encoding` gunzipping of transport streams, JavaScript execution, headless browser automation, OCR engines, and visual PPTX or DOCX creation remain outside `doc-extract`.
4. **Consumer domain policy:** Publisher clickwrap and use-declaration detection, cookie modal dismissal, paywall detection, and domain empty-result checks (`"No results match your search criteria"`) belong to callers.
5. **Pre-requirements repository files note:** Existing bootstrap docs use older scope text (`README.md` mentions `corpus`, while both `README.md` and `AGENTS.md` predate PPTX and XML support), and `src/doc_extract/cli.py` currently only parses `--version` and `--help`. Updating those repository files is outside this `status: proposed` requirements brief and occurs only after an accepted design phase.

## Conceptual domain model

`doc-extract` models every invocation outcome through one flat single-hop union (`ExtractionResult`) returning either a typed `ExtractionFailure` or a `Document` aggregate without branching between incompatible prose-document and spreadsheet payload silos.

```mermaid
classDiagram
    class ExtractionResult {
        +string outcomeStatus
    }
    class ExtractionFailure {
        +string failureCode
        +string detail
        +DocumentMetadata partialMetadata
    }
    class Document {
        +string docId
        +string detectedFormat
        +DocumentMetadata metadata
    }
    class DocumentMetadata {
        +DeclaredMeta declared
        +ComputedMeta computed
        +GovernanceLabel[] labels
    }
    class DeclaredMeta {
        +string title
        +string[] creators
        +string publishedAt
        +string canonicalUri
        +string declaredCharset
        +string jsonLdPayloads
    }
    class ComputedMeta {
        +string sha256Digest
        +string resolvedCharset
        +string encryptionState
        +bool formatDisagreement
        +string stalenessWarnings
    }
    class GovernanceLabel {
        +string scheme
        +string labelValue
        +string sourcePart
    }
    class PageRecord {
        +int pageNumber
        +string pageKind
        +bool usable
        +float rasterAreaRatio
    }
    class PageRef {
        +int pageNumber
        +int unitOrder
    }
    class DocumentPart {
        +string partId
        +string partKind
        +int orderIndex
        +string displayLabel
        +string visibility
        +string layoutMode
        +string locatorPath
    }
    class ContentUnit {
        +string unitId
        +string unitKind
        +int orderIndex
    }
    class TextUnit {
        +string textRole
        +int headingLevel
        +string listKind
        +int listLevel
    }
    class TextSpan {
        +string text
        +string emphasisFlags
        +string targetUri
        +string revisionKind
    }
    class GridUnit {
        +int rowCount
        +int columnCount
        +string dateEpoch
        +int headerRows
    }
    class GridCell {
        +int rowIndex
        +int columnIndex
        +int rowSpan
        +int colSpan
        +string cellPresence
        +string valueType
        +string rawValue
        +string formulaText
        +string numberFormat
        +string displayText
        +string displayBasis
    }
    class DataVisualUnit {
        +string visualKind
        +string chartType
        +string categoriesJson
        +string seriesJson
        +string summaryText
        +string mediaDigest
        +string altText
    }
    class FormulaUnit {
        +string notationFormat
        +string representation
        +string fallbackText
    }
    class RecordTreeUnit {
        +string rootName
        +string payloadFormat
        +string recordJson
    }
    class ExternalOrMediaRef {
        +string refRole
        +string refUri
        +string locatorPath
    }
    class ContextAttachment {
        +string attachmentId
        +string targetKind
        +string targetId
        +string role
        +string parity
        +bool inherited
    }
    class EmbeddedArtifact {
        +string artifactId
        +string anchorKind
        +string anchorId
        +string locatorPath
        +string semanticRole
        +string sniffedMediaType
        +int byteSize
        +string sha256Digest
        +bool extractable
    }
    class StructuredFact {
        +string factId
        +string ixKind
        +string conceptName
        +string contextRef
        +string unitRef
        +string decimals
        +int scalePower10
        +string signAttr
        +string formatSpec
        +bool isHidden
    }
    class FactSpanBinding {
        +int sequenceIndex
        +string unitId
        +string cellId
        +int startOffset
        +int endOffset
    }
    class CoverageGap {
        +string gapId
        +string gapCategory
        +string gapCode
        +string impact
        +string targetId
        +float areaRatio
        +int itemCount
    }
    class SerializedView {
        +string viewProfile
        +string textBody
        +string coordinateBasis
        +string[] sourceContentSpans
        +string[] pageExtents
        +string syntheticMaskSummary
    }

    ExtractionResult <|-- ExtractionFailure
    ExtractionResult <|-- Document
    Document *-- DocumentMetadata
    DocumentMetadata *-- DeclaredMeta
    DocumentMetadata *-- ComputedMeta
    DocumentMetadata *-- GovernanceLabel
    Document *-- PageRecord
    Document *-- DocumentPart
    Document *-- ContentUnit
    Document *-- ContextAttachment
    Document *-- EmbeddedArtifact
    Document *-- StructuredFact
    Document *-- CoverageGap
    Document *-- SerializedView
    DocumentPart o-- ContentUnit
    DocumentPart o-- DocumentPart
    ContextAttachment o-- ContentUnit
    StructuredFact *-- FactSpanBinding
    ContentUnit <|-- TextUnit
    ContentUnit <|-- GridUnit
    ContentUnit <|-- DataVisualUnit
    ContentUnit <|-- FormulaUnit
    ContentUnit <|-- RecordTreeUnit
    ContentUnit <|-- ExternalOrMediaRef
    ContentUnit *-- PageRef
    TextUnit *-- TextSpan
    GridUnit *-- GridCell
    GridCell o-- ContentUnit
```

### Term definitions

| Concept | Definition and Core Properties | Key Invariants |
| :--- | :--- | :--- |
| **`ExtractionResult` and `ExtractionFailure`** | Root return union for every extraction call: either an admitted `Document` or a terminal `ExtractionFailure` carrying typed `failureCode`, human diagnostic `detail`, and available `partialMetadata`. | Terminal rejections never emit primary body units or synthetic error prose. |
| **`Document`** | Single-hop aggregate representing one admitted source payload, holding parts, content units, orthogonal pages, structured attachments, embedded artifacts, facts, gaps, metadata, and views. | Never parses embedded child documents recursively inside one extraction call. |
| **`PageRecord` and `PageRef`** | Orthogonal physical pagination layer (`pageNumber`, `pageKind`, `usable`, `rasterAreaRatio`) linked via ordered `PageRef` coordinates from logical `ContentUnit`s. | Separates physical page breaks (such as tables or clauses spanning pages) from logical hierarchy. |
| **`DocumentPart`** | Logical or landmark container (`partKind`: `document_body`, `article_main`, `navigation_or_chrome`, `header_banner`, `footer_banner`, `sidebar_or_aside`, `section`, `slide`, `worksheet`, `master_or_layout`, `shadow_root`, `noscript_fallback`, `ssr_hidden_payload`, `container`, `page_canvas`) carrying `orderIndex`, `displayLabel`, `visibility`, and `layoutMode`. | Preserves zero-slide decks, `show="0"` hidden slides, 3 XLSX sheet states (`visible`, `hidden`, `very_hidden`), HTML landmark chrome classification, and author display labels independently of storage order. |
| **`ContentUnit`** | Ordered union of six atomic shapes (`TextUnit`, `GridUnit`, `DataVisualUnit`, `FormulaUnit`, `RecordTreeUnit`, `ExternalOrMediaRef`) owned by a `DocumentPart`, `ContextAttachment`, or parent `GridCell`. | Every admitted non-structural block has exactly one deterministic parent container or cell in reading order. |
| **`TextUnit` and `TextSpan`** | Prose headings, paragraphs, list items, code blocks, or blockquotes decomposed into formatted spans (`bold`, `italic`, `underline`, `strike`, `superscript`, `subscript`, color highlight, passive `targetUri`, `revisionKind`). | `w:del` and PDF `StrikeOut` text remain flagged and never enter clean primary body flow unattributed. |
| **`GridUnit` and `GridCell`** | Unified tabular container for prose tables (`DOCX`, `PPTX`, `HTML`, `PDF`) and spreadsheet worksheets (`XLSX`), recording cell presence (`populated`, `empty`, `span_covered`), unexecuted formula literal, value type, format pattern, display text, display basis, workbook epoch, and ordered `nestedUnits`. | Never drops nested tables inside cells silently and never collapses distinct formulas, unrendered locales, or `"Not Applicable"` strings into ambiguous blanks or trailing empty ranges. |
| **`DataVisualUnit` and `FormulaUnit`** | Visual entities (raster images, grouped PNG+SVG icon pairs, scalable chart metadata with `categoriesJson` and `seriesJson`, diagrams) and non-raster math (`OMML`, `MathML`, readable text fallback). | Co-located SVG and PNG assets sharing placement group into one visual unit instead of inflating omissions. SmartArt and unattached connectors trigger topology gaps. |
| **`RecordTreeUnit` and `ExternalOrMediaRef`** | Structured semi-tabular or XML markup trees (`RecordTreeUnit`) and passive anchor references (`ExternalOrMediaRef`: content `iframe`, media link, tracking marker). | `doc-extract` never follows, fetches, or renders any external URI. |
| **`ContextAttachment`** | Section-scoped or element-scoped peripheral container (`header`, `footer`, `footnote`, `endnote`, `speaker_notes`, `master_chrome`, `comment`, `unit_qualifier`) anchored by `targetKind`, `targetId`, `parity`, and `inherited` flag, holding ordered structured `ContentUnit`s (prose, spans, tables, and visuals). | DOCXs resolve headers and footers per section with full tabular fidelity even when internal archive filenames use inverted ordering (`header2.xml` on Section 1). |
| **`EmbeddedArtifact`** | Single-hop descriptor anchored by `anchorKind` (`document`, `part`, `unit`) and `anchorId` for nested OOXML workbooks or documents (`word/embeddings/`), PDF `/EmbeddedFiles`, HTML `<iframe srcdoc>`, or ESEF ZIP members (`locatorPath`, `semanticRole`, `sniffedMediaType`, `byteSize`, `sha256Digest`, `extractable`). | Works identically on zero-unit `container` archives (`zip_esef`) and inline unit attachments. Every extractable child pairs with a `CoverageGap(embedded_document_not_expanded)`. |
| **`StructuredFact` and `FactSpanBinding`** | Overlay binding iXBRL facts (`nonFraction` or `nonNumeric`), `conceptName`, `contextRef`, `unitRef`, `scalePower10`, negative `signAttr`, `formatSpec` (such as `ixt:fixed-zero`), and `isHidden` across ordered `FactSpanBinding`s (`sequenceIndex`, `unitId`, `cellId`, `startOffset`, `endOffset`). | Captures arbitrary multi-block `continuation` chains accurately and disambiguates multiple inline facts sharing one paragraph or table cell while excluding `<ix:exclude>` subtrees. |
| **`CoverageGap`** | Machine-readable omission, degradation, suppression summary, or limit notification (`gapCategory`, `gapCode`, `impact`, target ID, optional area ratio or count). | Replaces synthetic body strings (`"[No text extracted]"` is banned from primary text). Always flags unique inline body-flow rasters and `StrikeOut` annotations regardless of page area while consolidating repetitive micro-assets. |
| **`DocumentMetadata`** | Strict partition of untrusted author `DeclaredMeta` (title, creators, published date, canonical URL, charset, passive JSON-LD), extractor `ComputedMeta` (digests, resolved charset, encryption state, format disagreement, staleness warnings), and enterprise `GovernanceLabel` records. | Author claims (such as stale `app.xml` slide counts or misleading `<dimension>` bounds) never overwrite extractor-measured reality. |
| **`SerializedView`** | Consumer-selectable text projection (`canonical_structured`, `plain_reading_order`, `markdown`, `primary_article`) carrying `coordinateBasis` (`utf8_bytes` or `unicode_codepoints`), excluding synthetic framing from `sourceContentSpans` and aligned `pageExtents`. | Byte spans never split multi-byte UTF-8 characters. `plain_reading_order` omits Markdown markers (`#`, `**`). `primary_article` filters HTML chrome (`navigation_or_chrome`, headers, footers, asides) via deterministic landmark and density rules. |

### Format-to-Model mapping across supported formats

| Format | `DocumentPart` Kinds | Primary `ContentUnit` Kinds | `ContextAttachment` and Overlays | `EmbeddedArtifact` Sources |
| :--- | :--- | :--- | :--- | :--- |
| **PDF** | `document_body`, `page_canvas` (linked to `PageRecord`) | `TextUnit`, `GridUnit`, `DataVisualUnit`, `FormulaUnit`, `ExternalOrMediaRef` | `comment`, `unit_qualifier`, `StrikeOut` and redaction overlays in `CoverageGap` | PDF `/EmbeddedFiles` specs |
| **DOCX** | `document_body`, `section` | `TextUnit`, `GridUnit` (nested cell `ContentUnit`s), `DataVisualUnit`, `FormulaUnit` (OMML) | Section-scoped `header`, `footer` (6 parity slots plus `inherited`, with nested tables), `footnote`, `endnote`, `comment`, `w:ins` and `w:del` spans | `word/embeddings/*`, linked external `.rels` flagged passive |
| **PPTX** | `slide` (`visible` or `hidden`), `master_or_layout` | `TextUnit` (color and underline spans), `GridUnit`, `DataVisualUnit` (grouped PNG+SVG, native chart series), `FormulaUnit` | `speaker_notes`, `master_chrome` (deduplicated from slide flow), `comment` | `ppt/embeddings/*.xlsx` (chart backing workbooks), embedded media |
| **XLSX** | `worksheet` (`visible`, `hidden`, `very_hidden`) | `GridUnit` with full `GridCell` fidelity (formulas, types, formats, epochs) | Legacy cell comments and threaded comments anchored to `GridCell`, `header` and `footer` page setup | Embedded OLE objects or external workbook links (passive) |
| **HTML, XHTML, and iXBRL** | `document_body`, `article_main`, `navigation_or_chrome`, `shadow_root`, `noscript_fallback`, `ssr_hidden_payload`, `page_canvas` (`pdf2htmlEX`) | `TextUnit`, `GridUnit`, `DataVisualUnit`, `FormulaUnit` (MathML), `ExternalOrMediaRef` | `StructuredFact` with `FactSpanBinding`s, passive JSON `declared` metadata and author or publication tags | `<iframe srcdoc>` payloads |
| **ESEF ZIP container** | `container` (single-hop member list only) | Zero synthetic body text and optional `RecordTreeUnit` package manifest summary | Declared package report entrypoints vs `viewer_wrapper` flags | Canonical `.xhtml` or `.html` reports, taxonomy files, `*_viewer.html` |
| **XML and Plain Text** | `document_body` | `RecordTreeUnit` (XML), `TextUnit` (UTF-8 plain text) | Declared XML root and encoding attributes | External XML links recorded passive without resolution |

### Single-hop caller-pull symmetry across containers

To eliminate recursive complexity and data loss uniformly across formats, `doc-extract` applies the identical flat contract wherever one container encloses another extractable artifact:

| Nested Artifact Case | Hop-1 Output in `Document` | Hop-1 `CoverageGap` Emitted | Caller-Pull Action via `extract_member_bytes` |
| :--- | :--- | :--- | :--- |
| Embedded Excel workbook inside DOCX or PPTX chart | `DataVisualUnit` extracts native XML series plus `EmbeddedArtifact` anchored to slide or unit (`anchorKind = unit`) | `embedded_document_not_expanded` (on attachment unless XML series unavailable, flagged clearly) | Caller requests raw `.xlsx` bytes by `artifactId` and runs hop-2 `doc-extract` on bytes |
| ESEF ZIP archive containing `.xhtml` and `*_viewer.html` | `Document` with `container` part enumerating members as `EmbeddedArtifact`s (`anchorKind = part`) tagging `canonical_report` vs `viewer_wrapper` | `embedded_document_not_expanded` across extractable report entries | Caller extracts canonical report member bytes and passes raw bytes to hop-2 `doc-extract` |
| PDF `/EmbeddedFiles` attachment | Extracted host PDF units plus anchored `EmbeddedArtifact` descriptor | `embedded_document_not_expanded` with attachment metadata and SHA-256 | Caller pulls embedded bytes if policy allows recursive inspection |
| HTML `<iframe srcdoc="...">` content frame | Host DOM extracted plus anchored `ExternalOrMediaRef` and `EmbeddedArtifact` | `embedded_document_not_expanded` (referencing inline sub-document digest) | Caller pulls normalized `srcdoc` UTF-8 bytes and passes to hop-2 `doc-extract` as HTML |

```mermaid
flowchart TD
    In["Raw bytes or verified regular file path"] --> Admit["Normative Table 1: Sniff signature, validate security caps and encoding"]
    Admit -->|Rejected input| Fail["Return ExtractionFailure: unsupported, locked, unsafe, or malformed"]
    Admit -->|Admitted single package or doc| Extract["Build flat Document parts, units, attachments, facts, and gaps"]
    Extract --> Classify["Normative Table 2: Classify yield under escalation and empty-static policies"]
    Classify -->|Unusable under fail_on_unusable| FailUnusable["Return ExtractionFailure: unusable strict mode"]
    Classify -->|usable, partial, needs_ocr, or needs_render| Return["Return Document with SerializedViews and EmbeddedArtifact refs"]
    Return --> Pull["Caller optionally invokes extract_member_bytes for explicit hop 2"]
```

## Functional and quality requirements

### Admission, safety, and format dispatch

<!-- decision-table: hit_policy=unique; inputs=declared_hint:enum(absent, generic_octet, plain_text, xml_declared, html_or_xhtml, pdf, docx, pptx, xlsx, zip_container, unsupported_declared), byte_signature:enum(empty_bytes, pdf, zip_docx, zip_pptx, zip_xlsx, zip_esef, zip_other_or_corrupt, html_or_xhtml, xml_markup, utf_text, control_or_legacy_binary), raw_xml_allowed:bool, html_sniff_overrides_plain_text:bool; outputs=dispatch_action, advisory_hint_notice -->
| declared_hint | byte_signature | raw_xml_allowed | html_sniff_overrides_plain_text | dispatch_action | advisory_hint_notice |
| :--- | :--- | :--- | :--- | :--- | :--- |
| unsupported_declared | * | * | * | reject_unsupported_hint | reject_declared_format |
| absent, generic_octet, plain_text, xml_declared, html_or_xhtml, pdf, docx, pptx, xlsx, zip_container | empty_bytes | * | * | reject_empty_input | failure_diagnostic |
| absent, generic_octet, plain_text, xml_declared, html_or_xhtml, pdf, docx, pptx, xlsx, zip_container | control_or_legacy_binary | * | * | reject_binary_or_corrupt | failure_diagnostic |
| absent, generic_octet, plain_text, xml_declared, html_or_xhtml, pdf, docx, pptx, xlsx, zip_container | zip_other_or_corrupt | * | * | reject_non_document_archive | failure_diagnostic |
| absent, generic_octet, pdf | pdf | * | * | extract_pdf | no_advisory_notice |
| plain_text, xml_declared, html_or_xhtml, docx, pptx, xlsx, zip_container | pdf | * | * | extract_pdf | record_hint_mismatch |
| absent, generic_octet, docx, zip_container | zip_docx | * | * | extract_docx | no_advisory_notice |
| plain_text, xml_declared, html_or_xhtml, pdf, pptx, xlsx | zip_docx | * | * | extract_docx | record_hint_mismatch |
| absent, generic_octet, pptx, zip_container | zip_pptx | * | * | extract_pptx | no_advisory_notice |
| plain_text, xml_declared, html_or_xhtml, pdf, docx, xlsx | zip_pptx | * | * | extract_pptx | record_hint_mismatch |
| absent, generic_octet, xlsx, zip_container | zip_xlsx | * | * | extract_xlsx | no_advisory_notice |
| plain_text, xml_declared, html_or_xhtml, pdf, docx, pptx | zip_xlsx | * | * | extract_xlsx | record_hint_mismatch |
| absent, generic_octet, zip_container | zip_esef | * | * | extract_esef_inventory | no_advisory_notice |
| plain_text, xml_declared, html_or_xhtml, pdf, docx, pptx, xlsx | zip_esef | * | * | extract_esef_inventory | record_hint_mismatch |
| absent, generic_octet, html_or_xhtml | html_or_xhtml | * | * | extract_html_or_xhtml | no_advisory_notice |
| plain_text | html_or_xhtml | * | true | extract_html_or_xhtml | record_hint_mismatch |
| plain_text | html_or_xhtml | * | false | extract_plain_text | treat_html_as_plain_text |
| xml_declared, pdf, docx, pptx, xlsx, zip_container | html_or_xhtml | * | * | extract_html_or_xhtml | record_hint_mismatch |
| absent, generic_octet, xml_declared | xml_markup | true | * | extract_xml_markup | no_advisory_notice |
| plain_text, html_or_xhtml, pdf, docx, pptx, xlsx, zip_container | xml_markup | true | * | extract_xml_markup | record_hint_mismatch |
| absent, generic_octet, plain_text, xml_declared, html_or_xhtml, pdf, docx, pptx, xlsx, zip_container | xml_markup | false | * | reject_raw_xml_disabled | failure_diagnostic |
| absent, generic_octet, plain_text | utf_text | * | * | extract_plain_text | no_advisory_notice |
| xml_declared, html_or_xhtml | utf_text | * | * | extract_plain_text | record_hint_mismatch |
| pdf, docx, pptx, xlsx, zip_container | utf_text | * | * | reject_signature_mismatch | binary_container_expected |

- **REQ-001-001.** *Single-document entry and determinism.* `doc-extract` shall expose an offline Python extraction API accepting either raw input bytes (with optional `declared_hint`, filename hint, and source capture context such as `browser_rendered_dom`) or a validated single regular file path while atomically refusing symbolic links, directories, FIFOs, sockets, and blocking special files without following links or blocking on open, alongside the thin single-file CLI entry point (`src/doc_extract/cli.py`), producing byte-for-byte deterministic structures, IDs, digests, and serialized views across repeat runs with zero corpus walking, manifests, caches, wall-clock timestamps, or random identifiers.
- **REQ-001-002.** *Resource budgets and context-aware parsing security guards.* Before full extraction, every code path shall enforce configurable hard limits: maximum input byte size, maximum uncompressed ZIP payload and compression-ratio thresholds measured by counting actual decoded stream bytes (ignoring untrusted ZIP header lengths), maximum archive entry count, strict archive path normalization (rejecting `..` segments, absolute or drive-prefixed paths, NUL bytes, symlink entries, and case-insensitive duplicates), cumulative PDF decoded stream bounds covering object streams alongside text and structure stream filter allowlists scoped exclusively to streams decoded during text extraction (inspecting undecoded raster XObject dictionary metadata without decompressing image pixel streams so scanned pages still classify `needs_ocr`), and spreadsheet bounds ignoring inflated worksheet `<dimension>` headers. For XML and OOXML safety, OOXML parts and standalone generic XML (`xml_markup`) shall reject any `<!DOCTYPE>` declaration outright, whereas HTML and XHTML (`html_or_xhtml`, including valid ESEF iXBRL reports starting with `<!DOCTYPE html...>`) shall permit standard document type prologs while strictly disabling external entity resolution, external DTD fetching, network access, and inline custom entity expansions.
- **REQ-001-003.** *Magic-byte sniffing, `zip_esef` qualification, and hint disagreement reporting.* Format selection shall follow Normative Table 1 after scanning past leading BOMs, whitespace, comments, or XML declarations when identifying HTML and XML. Non-OOXML ZIP containers qualify as `zip_esef` exclusively when valid package entries contain ESEF package manifests (`META-INF/reports.xml`, `META-INF/taxonomyPackage.xml`) or primary `.xhtml` or `.html` report files alongside schema or linkbase entries (`extract_esef_inventory`), whereas uncorrupted or corrupt non-OOXML, non-ESEF archives (`zip_other_or_corrupt`) fail closed (`reject_non_document_archive`). Raw unstripped HTTP gzip streams (`\x1f\x8b`) classify as `control_or_legacy_binary` and fail closed so HTTP transport decoding stays cleanly outside `doc-extract`. Whenever `byte_signature` differs from `declared_hint` on an admitted document, `DocumentMetadata.computed` shall record `formatDisagreement` (`declaredHint`, `sniffedFormat`), while legacy binary office files (`.doc`), macro-enabled office archives (`.docm`, `.pptm`, `.xlsm`), and mismatched binary-container claims backed by plain-text error pages fail closed.
- **REQ-001-004.** *PDF encryption admission vs user-lock rejection.* PDFs with no encryption and PDFs carrying `/Encrypt` dictionaries where an empty user password unlocks content (`encryptionState = owner_permissions_only`) shall be admitted cleanly with `encryptionState` recorded in provenance. PDFs requiring a non-empty user password (`user_password_locked`), encrypted containers, or rights-managed packages shall fail closed with `ExtractionFailure`.
- **REQ-001-005.** *Strict encoding decode-fallthrough and anti-spoofing.* Plain text inputs failing strict UTF-8 decoding shall fail closed rather than substituting `\ufffd`. HTML, XHTML, and XML inputs shall walk candidates strictly with `errors="strict"` in order: HTTP `Content-Type` charset parameter, byte order mark, document `<meta>` or XML declaration, strict `UTF-8`, then single-byte fallback (such as Windows-1252) solely when interleaved UTF-16 and UTF-32 byte patterns are absent. When a higher-priority narrow declaration fails strict decoding (such as `us-ascii` containing UTF-8 `£`), decoding falls through to the next strict candidate while recording every mismatch without silent replacement characters. Un-BOMed NUL-byte streams and UTF-16 or UTF-32 byte patterns paired with incompatible narrow 8-bit charset declarations shall fail closed (`invalid_encoding`), with an optional strict policy mode rejecting BOM-prefixed UTF-16 and UTF-32 inputs uniformly when required by hardened gateways.

### Structural fidelity across formats

- **REQ-001-006.** *Unified flat document hierarchy and orthogonal pagination.* All extracted content shall map into the generalised `Document` model separating physical pagination (`PageRecord`, `PageRef`) from logical `DocumentPart` containers (`document_body`, `article_main`, `navigation_or_chrome`, `header_banner`, `footer_banner`, `sidebar_or_aside`, `section`, `slide`, `worksheet`, `master_or_layout`, `shadow_root`, `noscript_fallback`, `ssr_hidden_payload`, `container`, `page_canvas`), preserving visibility (`visible`, `hidden`, `very_hidden`), author display labels separately from zero-based order indices, and explicit `layoutMode` without conflating wrapped page breaks with new logical tables or headings.
- **REQ-001-007.** *Structured section-scoped attachments and parity.* DOCX, PPTX, PDF, and XLSX peripheral structures (`header`, `footer`, `footnote`, `endnote`, `speaker_notes`, `master_chrome`, `comment`, `unit_qualifier`) shall be stored as `ContextAttachment` containers owning ordered `ContentUnit`s (preserving formatting spans, embedded visuals, and nested tables cleanly) linked by exact `targetId`, `parity` (`default`, `first_page`, `even_page`), and `inherited` status, resolving DOCX section associations accurately even when archive part names are numbered inversely across sections while suppressing structural XML separators cleanly.
- **REQ-001-008.** *Reading order, rich `TextSpan`s, revisions, and math notation.* PDF column sorting, `pdf2htmlEX` kerning spans, and DOCX flow shall reconstruct reading order accurately without repeating enclosing table ancestor text on child cells or merging separate visual columns into cross-column strings. `TextUnit`s shall retain semantic inline `TextSpan` attributes (bold, italic, underline and color emphasis tied to slide or prose styling, links, super and subscripts, `OMML` or `MathML` formulas, `w:ins` and `w:del` revision attribution), deduplicating conditional markup (`AlternateContent`) and excluding `w:del` deleted text and PDF `StrikeOut` annotations from clean default primary views.
- **REQ-001-009.** *Unified `GridUnit` and spreadsheet veracity.* Prose tables and spreadsheet worksheets shall map into `GridUnit` and `GridCell` structures preserving row and column spans, header markers, nested `ContentUnit`s owned inside table cells without silent dropping, explicit cell presence (`populated`, `empty`, `span_covered`), unexecuted formula strings (`formulaText`) paired with `rawValue`, `valueType`, raw `numberFormat`, `displayText`, `displayBasis` (`formatted`, `raw_fallback`, `unrendered`), and `dateEpoch` (`1900` flagging serial `60` fictitious leap day vs `1904`), omitting unbounded trailing blank cells while keeping explicit sentinel text (`"Not Applicable"`) distinct from empty cells.
- **REQ-001-010.** *Read-only PPTX slide, chart, and visual fidelity.* Presentation extraction shall traverse visible slides, `show="0"` hidden slides, and zero-slide master and layout templates in order, flattening recursive `<p:grpSp>` shapes cleanly, distinguishing slide-authored shapes from master or layout boilerplate chrome, extracting native XML charts (`chartType`, `categoriesJson`, `seriesJson`) into `DataVisualUnit` alongside attached `.xlsx` `EmbeddedArtifact`s, preserving speaker notes as `ContextAttachment`, deduplicating co-located raster-and-scalable icon pairs into single visuals, and emitting `visual_topology_unextracted` gaps for SmartArt and unattached connectors.
- **REQ-001-011.** *ESEF and iXBRL structured numeric fidelity.* Inline XBRL markup inside XHTML or HTML shall preserve readable flow while recording aligned `StructuredFact` entries carrying `ixKind` (`nonFraction` or `nonNumeric`), `conceptName`, `contextRef`, `unitRef`, `decimals`, base-10 `scalePower10`, negative `signAttr`, `formatSpec` (explicitly handling fixed-zero formats such as `ixt:fixed-zero`), `isHidden`, and ordered `FactSpanBinding`s (`sequenceIndex`, `unitId`, `cellId`, `startOffset`, `endOffset`) capable of binding long multi-unit `continuation` chains and disambiguating multiple inline facts inside a single unit or cell while isolating `<ix:hidden>` and `<ix:header>` elements from primary prose and excluding `<ix:exclude>` subtrees from fact values.
- **REQ-001-012.** *Eight-case strictly static HTML+JS taxonomy, landmark roles, and tolerance rules.* Without executing any scripts, HTML extraction shall keep full semantic DOM content in `Document` while classifying HTML landmark `DocumentPart`s (`article_main` vs `navigation_or_chrome`, `header_banner`, `footer_banner`, `sidebar_or_aside`) and handling all eight static scenarios cleanly: (1) preserving React Streaming SSR `<div hidden id="S:*">` payloads linked to `<template id="B:*">` markers while discarding ordinary `[hidden]` UI chrome, (2) classifying `<noscript>` three ways into substantive fallback extraction, `needs_render` JavaScript-gate escalation, or tracking suppression, (3) extracting open declarative (`template[shadowrootmode="open"]`) and pre-serialized open shadow roots while excluding closed (`template[shadowrootmode="closed"]`) or inert `<template>` blocks with omission diagnostics when script-referenced, (4) routing opt-in passive RFC-8259 JSON metadata scripts (`application/ld+json`, framework bootstrap state) solely into declared metadata, (5) separating tracking iframes from content iframes and detaching `srcdoc` attributes, (6) ingesting `browser_rendered_dom` payloads while propagating upstream capture completeness flags, (7) recording obfuscated `data-cfemail` ranges as omission `CoverageGap`s instead of emitting raw scrambled attributes, and (8) stripping `pdf2htmlEX` embedded base64 font and asset bloat cleanly while reconstructing kerning spans and tracking omitted visuals. Where HTML script markers accompany zero static readable units outside chrome, classify conservatively toward `needs_render` rather than accepting a broken shell. Domain-specific consent banners, login gates, paywalls, and empty-search tables remain strictly consumer logic.

### Caller-pull artifacts, diagnostics, outcomes, and provenance

- **REQ-001-013.** *Single-hop `EmbeddedArtifact` and bounded member byte extraction.* Nested OOXML documents or workbooks (`word/embeddings/`, `ppt/embeddings/`), PDF `/EmbeddedFiles`, HTML `<iframe srcdoc>` payloads, and ESEF ZIP archive entries shall never auto-extract recursively inside one call. Instead `doc-extract` shall anchor each member as an `EmbeddedArtifact` (with `anchorKind` supporting `part` or `unit`, locator path, `semanticRole` such as `canonical_report` vs `viewer_wrapper`, `sniffedMediaType`, byte length, and SHA-256 digest), emit `embedded_document_not_expanded`, and provide a bounded read-only member byte extraction capability enforcing the same archive traversal, symlink, encryption, and decompression byte limits defined in `REQ-001-002` for caller-controlled second-hop extraction.
- **REQ-001-014.** *Granular `CoverageGap`s, decorative aggregation, and non-synthetic diagnostics.* Diagnostics shall live exclusively inside structured `CoverageGap` records (`omission`, `degradation`, `suppression_summary`, `budget_limit`) never injected as placeholder prose such as `"[No text extracted]"`. Every infrequent inline body-flow raster image (such as ~1% area embedded formula graphics with fewer than 5 identical asset repeats) and every text-altering PDF annotation (`StrikeOut` and redaction annotations) shall produce an explicit `omission` `CoverageGap` regardless of page-level scanned-area ratios, favoring conservative reporting over silent formula loss, while high-repetition decorative or micro-tiled visual assets (such as repeated header logos, 1x1 tracking pixels, or tiled signature images sharing identical digests or bounds) consolidate into compact `suppression_summary` records.

<!-- decision-table: hit_policy=unique; inputs=admission:enum(admitted, safety_or_budget, unsupported_or_locked, malformed_or_conflict), extraction_yield:enum(complete_content, usable_with_gaps, container_inventory_only, raster_only_with_watermark, raster_only_zero_text, dynamic_shell_only, zero_content_static), other_omission_or_truncation:bool, external_escalation_policy:enum(fail_on_unusable, signal_external_needs), empty_static_allowed:bool; outputs=outcome_status, emit_content, diagnostics_required -->
| admission | extraction_yield | other_omission_or_truncation | external_escalation_policy | empty_static_allowed | outcome_status | emit_content | diagnostics_required |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| safety_or_budget | * | * | * | * | failed_safety_or_budget | suppress_content | failure_diagnostic |
| unsupported_or_locked | * | * | * | * | failed_unsupported_or_locked | suppress_content | failure_diagnostic |
| malformed_or_conflict | * | * | * | * | failed_malformed_or_conflict | suppress_content | failure_diagnostic |
| admitted | complete_content | false | * | * | usable | emit_primary_content | none_required |
| admitted | complete_content | true | * | * | partial | emit_primary_content | omission_gap_report |
| admitted | usable_with_gaps | * | * | * | partial | emit_primary_content | omission_gap_report |
| admitted | container_inventory_only | * | * | * | partial | emit_container_inventory | container_inventory_gap_report |
| admitted | raster_only_with_watermark, raster_only_zero_text | * | fail_on_unusable | * | failed_unusable | suppress_content | escalation_failure_diagnostic |
| admitted | raster_only_with_watermark, raster_only_zero_text | * | signal_external_needs | * | needs_ocr | suppress_synthetic_body | ocr_escalation_diagnostic |
| admitted | dynamic_shell_only | * | fail_on_unusable | * | failed_unusable | suppress_content | escalation_failure_diagnostic |
| admitted | dynamic_shell_only | * | signal_external_needs | * | needs_render | suppress_synthetic_body | render_escalation_diagnostic |
| admitted | zero_content_static | false | * | true | usable | emit_primary_content | empty_static_notice |
| admitted | zero_content_static | true | * | true | partial | emit_primary_content | omission_gap_report |
| admitted | zero_content_static | * | fail_on_unusable | false | failed_unusable | suppress_content | empty_failure_diagnostic |
| admitted | zero_content_static | * | signal_external_needs | false | partial | suppress_synthetic_body | empty_static_gap_report |

- **REQ-001-015.** *Outcome and escalation policy discipline with orthogonal container and empty modes.* Every extraction outcome shall follow Normative Table 2. Because `container_inventory_only` (`zip_esef`) and `empty_static_allowed` (valid zero-slide templates or intentionally blank documents) operate independently from `external_escalation_policy`, strict `fail_on_unusable` gates continue rejecting unreadable scanned PDFs (`needs_ocr`) and dynamic script shells (`needs_render`) while still returning ESEF container inventories cleanly. Burden of proof rests on text sufficiency: raster-dominated pages containing only short repeated watermarks or headers (`raster_only_with_watermark`) classify identically to zero-text scans (`needs_ocr` vs `failed_unusable`), and React Streaming SSR shells containing only placeholder fallback `<template id="B:*">` markers without populated `<div hidden id="S:*">` payloads classify identically to unhydrated JS shells (`dynamic_shell_only`).
- **REQ-001-016.** *Declared vs computed metadata and governance labels.* `DocumentMetadata` shall strictly isolate untrusted author `DeclaredMeta` (title, creators, published date, canonical URL, declared charset, `PDF` Info and XMP, `OOXML` `core.xml` and `app.xml`, `HTML` `<meta>` and OpenGraph tags, passive JSON metadata) from extractor `ComputedMeta` (SHA-256 digests, extractor versions and profile flags, resolved encoding, unit counts, stale-property warnings when declared slide or word totals conflict with reality or dangling `<p14:sectionLst>` references exist) and enterprise `GovernanceLabel` records (`LabelInfo` properties, sensitivity XML properties).
- **REQ-001-017.** *Projection independence, visibility filtering, and UTF-8 vs codepoint span accounting.* Core `Document` units shall avoid baking Markdown characters (`#`, `**`) into primary text, projecting deterministically on demand into selectable `SerializedView` profiles (`canonical_structured`, `plain_reading_order`, `markdown`, `primary_article`) where any synthetic structural framing (such as page markers or sheet banners) is separated cleanly from `sourceContentSpans` tracked strictly in either `utf8_bytes` (preserving contiguous non-overlapping page extents and never splitting multi-byte UTF-8 sequences) or `unicode_codepoints`. By default, readable projections (`plain_reading_order`, `markdown`, `primary_article`) exclude `w:del` revisions, `very_hidden` sheets, and `hidden` slides unless explicitly requested, recording suppressed counts in provenance, while `primary_article` filters HTML chrome (`navigation_or_chrome`, header, footer, aside) to serve primary article prose cleanly without mutating the underlying full-DOM `Document`.
- **REQ-001-018.** *Exhaustive source accounting.* Across every admitted document, substantial source tokens and structures shall account deterministically into extracted `ContentUnit`s, `ContextAttachment`s, `DocumentMetadata`, suppressed non-content classifications (CSS styles, executable JavaScript, tracking pixels, inert templates, XBRL hidden header blocks), `EmbeddedArtifact` entries, or `CoverageGap` items.
- **REQ-001-019.** *Strictly offline execution and zero active external dereferencing.* All format sniffing, package inspection, metadata reading, and projection passes shall run strictly offline with zero outbound network requests, subprocess launches, or local file reads triggered by URIs, DTD declarations, or external `.rels` links (`TargetMode="External"`).
- **REQ-001-020.** *Solution-independent specification and consumer boundaries.* Normative requirements specify observable invariants, error policies, resource bounds, and data contracts independent of underlying parsing engines while respecting consumer boundaries over HTTP or browser acquisition, OCR execution, multi-file corpus orchestration, domain admissibility rules, and LLM prompting.

### Modelling coverage note

All requirements in `REQUIREMENTS-001` are captured across the flat union class model, format mapping, single-hop symmetry table, Normative Tables 1 and 2, and the single-document flow diagram without unmodeled requirements gaps. Normative Tables 1 and 2 specify exhaustive finite input domains checked for complete coverage and zero ambiguity, and no continuous performance curves require algebraic modeling at the requirements stage.

## Observed baseline and consumer traceability

Real consumer implementations and empirically stress-tested fixtures across five source repositories ground every requirement in `REQUIREMENTS-001`:

1. **`agentic-skills` (`main` @ `d95b8238d0291fa7a7ad6c03f2707a92f1e22276`) and `deck-builder2` (`cleanup-obsolete-material` @ `394a462af80c2f15a837044625fc237c54e79ffc`):**
   - `agentic-skills/tools/doc-extract/doc_extract.py` and `agentic-skills/skills/data-engineering/infer-document-schema/references/document-extraction.md` currently couple single-file extraction with directory traversal, `conversion-manifest.json`, and corpus swaps (separated cleanly per `REQ-001-001`, leaving `corpus` in `infer-document-schema` and other callers), use POSIX open safeguards (`O_NOFOLLOW`, `O_NONBLOCK`, `S_ISREG`) and strict UTF-8 plain text (`REQ-001-001`, `REQ-001-005`), and rely on `[No text extracted]` placeholders plus XLSX-vs-document schema splits resolved cleanly by `REQ-001-006` and `REQ-001-014`.
   - `agentic-skills/skills/personal-productivity/deck-builder/scripts/extract_docx.py`, `agentic-skills/skills/personal-productivity/deck-builder/scripts/dump_deck.py`, and stress-tested deck fixtures (`deck-builder2` `observable-work-draft.pptx`, `golden.pptx`, `ebrd-master.pptx`, `handout.docx`) revealed `show="0"` hidden slides, 0-slide masters (`Words=2974`), `golden.pptx` `slide10.xml` display label `'9'`, stale `app.xml` totals (`Slides=14`), 54 PNG+SVG icon pairs, underline-color emphasis tied to legends, SmartArt and `<p:cxnSp>` connectors (`REQ-001-010`, `REQ-001-016`), and `separator` footnote boilerplate in `handout.docx` (`REQ-001-007`).

2. **`llm-quant-factory` `MarketData` (commit `ae8c9cc67813359c862d9b71c79af3d79462e546`, `main` @ `ed8032b7a3a7339054f306aff818be97468f0b02`):**
   - `MarketData/src/marketdata/fca_nsm/text_extract.py` and `MarketData/docs/adr/0048-historical-notice-pdf-text-extraction.md` must parse raw bytes offline across HTML, PDF, DOCX, XLSX, XML, and ESEF ZIPs. Bronze NSM stress scans across 37,068 HTMLs, 2,062 PDFs, 410 ZIPs, 168 DOCXs, 127 XLSXs, 108 XHTMLs, and 24 XMLs surfaced: `e93c247b...html` actually beginning with `%PDF-`, 55 of 415 extensionless Bronze blobs gzip-wrapped at transport (confirming transport decoding belongs outside `doc-extract`, `REQ-001-003`), 48 of 49 encrypted PDFs opening with empty user password vs 1 locked (`16f84a38...pdf`, driving `REQ-001-004`), 26.6% HTMLs declaring `us-ascii` while carrying raw UTF-8 `£` (`REQ-001-005`), 85.4% carrying Cloudflare `data-cfemail` (`REQ-001-012`), 96% of Ticker RNS announcement `94314ad5...` stored inside React `<div hidden id="S:8">` (`REQ-001-012`), `<noscript>` holding full indexes on `6ix` vs Cloudflare JS gates (`REQ-001-012`), 8,078 `ixt*:fixed-zero` converts and `scale="6" sign="-"` facts in iXBRL `051a2c61...zip` plus 3,817-fragment `ix:continuation` (`REQ-001-011`), ESEF ZIP `39d14aa8...zip` bundling canonical HTML plus viewer wrappers (`REQ-001-013`), fixed-canvas `pdf2htmlEX` archives up to 363.9 MB (`bd045912...zip`, `REQ-001-012`), 1,011 `w:ins` plus 457 `w:del` in `a2a8b5c4...docx`, 56 `mc:AlternateContent` text boxes in `1b0d6b54...docx`, 4 embedded `.xlsx` inside `dc4b0b18...docx` (`REQ-001-008`, `REQ-001-013`), 17 `veryHidden` sheets in `ecdbcd03...xlsx`, 1.52M cells in `lse-instrument-list-82.xlsx` (`REQ-001-009`), and Enterprise governance XML (`LabelInfo.xml`, `REQ-001-016`).

3. **`llm-quant-factory` `SecurityEvidence` (same commit `ae8c9cc67813359c862d9b71c79af3d79462e546`):**
   - `SecurityEvidence/src/security_evidence/gateway/extraction.py`, `html_shell.py`, `pdf_extract.py`, `SecurityEvidence/docs/adr/0021-document-conversion-by-format.md`, `SecurityEvidence/docs/adr/0023-document-conversion-by-format.md`, `SecurityEvidence/docs/research/adr-0021-extraction-options.md`, and `SecurityEvidence/docs/design/design-007-single-adaptive-agent-continuity-assessment.md` establish strict `fail_on_unusable` mode (`REQ-001-015`), stream filter allowlists and 64 MiB PDF decode limits (`REQ-001-002`), section-scoped `"pence"` vs `"pounds"` headers including reversed archive filenames (`two-sections.docx`, `REQ-001-007`), unexecuted Excel formulas and UTF-16 sniff-spoof rejection (`REQ-001-005`, `REQ-001-009`), Declarative Shadow DOM vs inert `<template>` extraction (`REQ-001-012`), and strict UTF-8 byte spans where synthetic `[Page 464]\n` headers in the 494-page Barclays PDF previously shifted `[0:10]` source extents (`REQ-001-017`). Note that `SecurityEvidence` intentionally selected pure-Python `pypdf` over native `PyMuPDF` for decoded stream control (`OPD-1`).

4. **`funding-data` (`main` @ `769cd761fe9c3ac1e650c90895d2a46d0576e4ad`):**
   - `funding-data/backend/src/funding_data/extract/pdf.py`, `funding-data/docs/adr/009-tier3-only-reading-order-text.md`, and spike `funding-data/.planning/spikes/008-pdf-extraction-methods-comparison/REPORT.md` require Markdown-free reading-order plain text across complex prospectuses (`REQ-001-017`). Empirical scans across all 412 EBRD prospectus PDFs under `funding-data` uncovered multi-page split tables (ISIN `XS2213808863`, pages 7 and 8) and clauses (`REQ-001-006`), `11.2%` (46 of 412) containing small ~1% area inline raster SOFR formulas (ISIN `US29874QEU40`, page 12, driving `REQ-001-014`), `3.6%` using `OMML` italic characters with graphic fraction rules (`REQ-001-008`), live `StrikeOut` `"UK "` annotation (ISIN `XS3111903269`, page 1, `REQ-001-014`), 90 micro-tiled signature graphics (ISIN `XS3275333477`, page 5, `REQ-001-014`), and unit qualifiers (ISIN `XS3259376534`, page 11, `REQ-001-007`). Note that `funding-data` uses reading-order `PyMuPDF` (`sort=True`), feeding `OPD-1` alongside `SecurityEvidence`.

5. **`signal-works` (`fix/audit-improvements` @ `f8e20e613e4d4e5113fe9bd6e8b1cfe5c7010974`):**
   - `signal-works/src/signal_works/content_types/article_download.py` and `signal-works/src/signal_works/metadata/metadata_lookup.py` require primary article extraction from HTML alongside `<title>`, `<meta>`, `author` and `published` date fields, OpenGraph, and JSON-LD `declared` metadata (`REQ-001-012`, `REQ-001-016`, `REQ-001-017`), plus explicit `needs_render` escalation on script shells and Cloudflare `"Just a moment"` challenges (`REQ-001-015`) while eliminating silent `errors="replace"` corruption (`REQ-001-005`).

## Open product decisions

- **OPD-1: Default PDF extraction engine profile (`pypdf` strict decode control vs `PyMuPDF` multi-column fidelity).**
  `SecurityEvidence` mandates pure-Python `/Filter` allowlists and cumulative decode bounds (`REQ-001-002`) currently implemented with `pypdf`, whereas `funding-data` and `agentic-skills` depend on layout sorting and image geometry extraction (`REQ-001-008`, `REQ-001-014`) currently implemented with `PyMuPDF`. Design must decide whether `doc-extract` ships separate optional installation profiles behind one schema, runs pure-Python stream validation before layout extraction, or selects one default backend meeting all safety and fidelity gates.
- **OPD-2: Maximum spreadsheet scale limits and streaming cell projection.**
  Worksheets exceeding 10 MB or 1.5M cells (observed in `lse-instrument-list-82.xlsx`) risk memory exhaustion when materialized eagerly into `GridCell` lists. Design must confirm default row and cell truncation budgets, opt-in streaming or sampled projection behavior, and associated `budget_limit` `CoverageGap` fields (`REQ-001-002`, `REQ-001-009`).
- **OPD-3: Plain-text table serialization syntax, `primary_article` extraction heuristics, and coordinate defaults.**
  `SecurityEvidence` validates contiguous `utf8_bytes` spans, whereas `MarketData` and `agentic-skills` scripts operate on `unicode_codepoints` (`REQ-001-017`), `funding-data` rejects Markdown table fences (`REQ-001-017`), and `signal-works` relies on main-article isolation (`REQ-001-012`). Design must fix default `SerializedView` separator syntax, coordinate defaults, and exact chrome-vs-article heuristic boundaries (plus generic non-ESEF `.zip` opt-in policy).
- **OPD-4: Opt-in scope for framework script JSON extraction beyond JSON-LD.**
  While `application/ld+json` extraction into `declared` metadata is clear (`REQ-001-012`), large inline framework payloads such as Next.js `__NEXT_DATA__` or React Streaming SSR script payloads can weigh megabytes and contain internal routing state alongside article text. Design must specify allowlisted script types, size caps, and payload mapping into `DocumentMetadata` vs `RecordTreeUnit`.
- **OPD-5: De-obfuscation policy for Cloudflare `data-cfemail` vs omission-only reporting.**
  When `data-cfemail` protects contact addresses across 85.4% of NSM HTML filings, emitting an omission `CoverageGap` prevents silent data corruption (`REQ-001-012`). Product decision should confirm whether `doc-extract` strictly records the omission gap or exposes an opt-in deterministic XOR decode mode attributed explicitly in span provenance.

## Acceptance criteria and representative examples

- **AC-01 (verifies REQ-001-001, REQ-001-019, REQ-001-020).** Given any supported input passed twice as identical bytes or through a validated non-symlink regular file path (while refusing symbolic links, directories, FIFOs, and special files cleanly), `doc-extract` makes zero outbound network requests, launches zero subprocesses, ignores corpus traversal and manifests completely, leaves `.rels` `TargetMode="External"` targets unfetched as passive metadata, and produces byte-identical outputs across both runs.
- **AC-02 (verifies REQ-001-002, REQ-001-003).** Given malformed, dangerous, or mismatched inputs (a ZIP bomb with small declared size headers and excessive actual decompressed bytes, `../` or symlink ZIP entries, `<!DOCTYPE>` inside OOXML parts, raw unstripped HTTP gzip streams, non-ESEF `.zip` archives lacking ESEF markers, an HTML error page declared with a `.pdf` hint, PDF bytes declared with an HTML hint, `.doc` or `.docm` hints, plain text backed by binary signatures, or empty inputs), Normative Table 1 and resource guards return `ExtractionFailure` cleanly, record `formatDisagreement` (`declaredHint`, `sniffedFormat`) on admitted hint mismatches, and STILL admit valid XHTML+iXBRL containing `<!DOCTYPE html>` and scanned `/DCTDecode` PDFs cleanly without false security blocks.
- **AC-03 (verifies REQ-001-004, REQ-001-005).** Given an owner-permissions-only encrypted PDF (empty user password), `doc-extract` extracts content and marks `encryptionState = owner_permissions_only`, while a user-password-locked PDF returns `ExtractionFailure`. Given non-UTF-8 plain text, it fails closed without `\ufffd` insertion, and given HTML declaring `us-ascii` containing UTF-8 currency symbols (`£`), it falls through strictly to UTF-8 and records explicit mismatch diagnostics while failing closed on un-BOMed UTF-16 or UTF-32 byte patterns disguised under narrow 8-bit charsets.
- **AC-04 (verifies REQ-001-006, REQ-001-007, REQ-001-008).** Given a two-section DOCX having inverted archive header filenames (`header2.xml` on Section 1 holding a section header table stating `"Amounts in pence"`), `mc:AlternateContent` text boxes, `w:ins` and `w:del` tracked revisions, OMML equations, and nested tables inside `GridCell`s alongside separator footnotes, plus a multi-column financial PDF containing tables spanning page boundaries, `doc-extract` binds structured `ContextAttachment` units cleanly with section scope and parity, deduplicates `AlternateContent`, keeps nested cell units intact, excludes `w:del` from default clean views, suppresses XML separators cleanly, preserves column reading order, and links physical `PageRef` coordinates without splitting logical tables across pages.
- **AC-05 (verifies REQ-001-009).** Given a workbook containing unexecuted formulas (`=10/200`), literal currency cells (`0.05` formatted `£0.05`), leading-zero strings (`"00123"`), `1900` date serial `60`, unrendered locale strings, explicit `"Not Applicable"` strings, threaded comments, hidden and `veryHidden` sheets, plus an inflated `<dimension>` tag (`A1:XFD1048576`), `doc-extract` preserves formulas, value types, raw format strings, `displayBasis`, and all three sheet visibility states accurately while ignoring inflated bounds.
- **AC-06 (verifies REQ-001-010, REQ-001-016).** Given a PPTX containing visible and `show="0"` hidden slides, mismatched slide display numbers (`slide10.xml` labeled `'9'`), nested `<p:grpSp>` shapes, dual PNG+SVG icon pairs, color-emphasized underlines, native chart XML linked to an embedded `.xlsx`, SmartArt diagrams, unattached connectors, speaker notes, and stale `app.xml` slide counts alongside enterprise sensitivity labels, `doc-extract` extracts visible and hidden slides plus 0-slide masters faithfully, separates master chrome from slide text, groups dual icon pairs, records SmartArt and connector topology gaps, separates declared from computed staleness metadata, and isolates governance labels.
- **AC-07 (verifies REQ-001-011).** Given an iXBRL XHTML filing containing `<ix:nonFraction scale="6" sign="-">` without a visual minus sign, two distinct facts inside a single cell, `ixt*:fixed-zero` dashes representing numeric `0`, a multi-page `ix:continuation` chain spanning hundreds of fragments, `<ix:hidden>` facts, and `<ix:exclude>` subtrees, `doc-extract` emits aligned `StructuredFact` entries with exact ordered `FactSpanBinding`s, scale, sign, format, stitched continuations, and excluded subtrees without silently inverting or zero-dropping numbers.
- **AC-08 (verifies REQ-001-012).** Given all eight static HTML+JS test cases plus `pdf2htmlEX` fixed canvases and a page bearing Cloudflare `data-cfemail` plus a consumer cookie or assent modal, `doc-extract` statically preserves Streaming SSR `<div hidden id="S:*">` payloads, distinguishes all three `<noscript>` forms (substantive fallback prose vs Cloudflare or Wayback JS gates vs 0x0 trackers), extracts open declarative and serialized Shadow DOM while dropping closed (`shadowrootmode="closed"`) and inert `<template>` blocks, routes passive JSON-LD and author or publication meta safely into declared metadata, reconstructs `pdf2htmlEX` kerning spans while stripping base64 font bloat and accounting for visuals, propagates upstream capture notices for `browser_rendered_dom`, flags obfuscated emails in `CoverageGap`, tags landmark `DocumentPart`s (`article_main` vs chrome), and leaves domain assent and empty-search policies untouched for callers.
- **AC-09 (verifies REQ-001-013, REQ-001-014, REQ-001-015).** Given nested `.xlsx` embeddings inside DOCX or PPTX, PDF `/EmbeddedFiles`, HTML `<iframe srcdoc>`, and an ESEF ZIP containing canonical HTML plus `*_viewer.html`, `doc-extract` performs zero automatic recursion, surfaces anchored `EmbeddedArtifact`s (using `part` or `unit` anchoring) with SHA-256 digests and `embedded_document_not_expanded` gaps even under strict `fail_on_unusable`, and enforces identical ZIP bomb, traversal, symlink, encryption, and invalid-ID security checks on member byte extraction. Given a PDF containing ~1% inline raster math formulas, live `StrikeOut` annotations, or 90 micro-tiled signature images, `doc-extract` preserves unique formula and `StrikeOut` `omission` gaps while aggregating repetitive tiled graphics into compact `suppression_summary` gaps without synthetic placeholder text. Given scanned watermark-only PDFs, unhydrated Streaming SSR fallback shells lacking `<div hidden id="S:*">`, or 0-slide masters (`empty_static_allowed = true`), `doc-extract` maps outcomes deterministically via Normative Table 2.
- **AC-10 (verifies REQ-001-017, REQ-001-018).** Given a multi-page financial document, a multi-section workbook with hidden and very-hidden sheets alongside `w:del` revisions, and a scraped HTML article projected into `plain_reading_order`, `markdown`, `primary_article`, and `canonical_structured` `SerializedView`s, `plain_reading_order` contains zero Markdown headings or emphasis markers, `primary_article` excludes `<nav>` and footer chrome while full-DOM units stay intact in `Document`, default readable projections suppress `w:del` and `very_hidden` sheets cleanly with provenance notices, synthetic `[Page N]` headers never corrupt UTF-8 `sourceContentSpans` or split multi-byte UTF-8 characters, and every substantial source element resolves into primary units, attachments, metadata, non-content suppressions, `EmbeddedArtifact`s, or explicit `CoverageGap`s.
