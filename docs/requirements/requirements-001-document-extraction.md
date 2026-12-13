---
type: requirements
id: REQUIREMENTS-001
status: accepted
revision: 1
accepted_on: "2026-12-13"
acceptance_ref: "PR #8 (commit 1640db0d4848dc0955b12b5fff8e895b376b929d) and explicit user approval on 2026-12-13"
---

# REQUIREMENTS-001: Shared Single-Document Extraction

> [!NOTE]
> Document `status: accepted` (revision 1; 100% independent format-native adapters sharing only opt-in stateless security helpers, plus standalone composable intake utilities; architectural stack decisions [ADR-001](../decisions/adr-001-pdf-extraction-stack.md)–[ADR-004](../decisions/adr-004-pdf-visual-omission-triage-policy.md) are `accepted`). This brief states product-level outcomes, domain concepts, and standalone module contracts governing implementation across Waves 1–3. Detailed behavioral edge cases and empirical corpus benchmarks live in [extraction-test-scenarios.md](../verification/extraction-test-scenarios.md). Bootstrap documentation (`README.md`) awaits Wave 3 alignment after all format modules land.

## Purpose, problem, and intended outcome

Five independent pipelines (`agentic-skills`, `MarketData`, `SecurityEvidence`, `funding-data`, and `signal-works`) currently duplicate format sniffing, safety guards, text and table extraction, slide inspection, spreadsheet parsing, and static HTML cleanup. Ad-hoc fixes across consumers caused three recurring problems:

1. **Silent fidelity and numeric corruption.** Multi-column reading order collapses, inline raster formulas and strikeout annotations vanish, section headers attach wrong unit qualifiers, spreadsheet display strings diverge from formulas and date epochs, and tagged financial numbers lose scale or sign.
2. **Siloed and over-nested abstractions.** Combining unrelated formats behind a common universal API, common envelope wrapper, shared cross-format value types, or automatic recursive tree couples independent parsers, blurs format semantics, and obscures citation offsets.
3. **Fragmented security and archive handling.** Compressed streams, ZIP archives, owner-restricted PDFs, XML parsers, and dynamic HTML shells behave inconsistently across callers.

**Intended outcome:** Provide one offline, deterministic Python repository (`doc-extract`) containing **eight completely independent peer format modules** (`doc_extract.pdf`, `doc_extract.html`, `doc_extract.docx`, `doc_extract.xlsx`, `doc_extract.pptx`, `doc_extract.xml`, `doc_extract.zip`, `doc_extract.text`) that share **only opt-in stateless security helpers** (`_security.fs` POSIX regular-file safety, `_security.zip` hardened archive/SHA-256 checks, and `_security.xml` DOCTYPE/XXE-hardened `lxml` factories raising `SecurityError`), paired with **standalone composable intake utilities** (`doc_extract.unwrap.unwrap_single_layer` and `doc_extract.sniff.sniff_format`) and a thin single-file CLI consumer (`src/doc_extract/cli.py`). Each adapter owns 100% of its own options, native result dataclass (`PdfDocument`, `HtmlDocument`, `DocxDocument`, `XlsxWorkbook`, `PptxDeck`, `XmlDocument`, `ZipInventory`, `PlainText`), native failure struct, metadata, gaps, artifacts, and UTF-8/codepoint spans (`zero` shared `types` or `_spans` module, `zero` `upstream_notices` parameter, `zero` shared outer intake or outcome boundaries). Callers with a known format invoke one independent adapter directly (`funding-data`, `signal-works`, `deck-builder`); mixed-format callers (`MarketData`, `SecurityEvidence`, `agentic-skills`, CLI) compose `unwrap_single_layer -> sniff_format -> match -> doc_extract.<format>` and retain `unwrap`/`sniff` notices alongside the adapter output themselves. Every call inspects at most one single document, one bounded compressed wrapper layer (`.gz`, `.bz2`, `.xz` via `unwrap_single_layer`), or one flat multi-file `.zip` inventory (supporting format-owned Hop-2 retrieval) and refuses unsupported archives (`.rar`, `.tar`) cleanly. Consumers retain ownership of network acquisition, rendering, OCR, corpus traversal and manifests, and domain admissibility rules.

## Users, consuming systems, and scope boundaries

### Primary users and consuming systems

| Consumer System | Primary Inputs | Capabilities Required from `doc-extract` | Capabilities Owned by Consumer |
| :--- | :--- | :--- | :--- |
| `agentic-skills` (`tools/doc-extract`, `infer-document-schema`) | Mixed local regular file paths or raw bytes via `unwrap_single_layer -> sniff_format -> doc_extract.<format>` | Regular-file safety (`_security.fs`), signature sniffing, deterministic reading order, native tables/sheets, per-format gaps, native projection text and spans | Corpus directory walking, manifests, caching, stratified sampling, schema inference |
| `agentic-skills` (`deck-builder`) | Read-only `PPTX` and `DOCX` files or bytes directly via `doc_extract.pptx` / `doc_extract.docx` | Native `PptxDeck` / `DocxDocument` slide order, hidden slides, masters, grouped shapes, tables, native chart series + detachable `.xlsx` embeddings, notes, tracked revisions | Presentation authoring, visual rendering, screenshot inspection |
| `llm-quant-factory` (`MarketData`) | Mixed bytes with declared media hints (`.gz`, `.zip` ESEF filings) via `unwrap_single_layer -> sniff_format` or direct `doc_extract.html` / `doc_extract.zip` | Signature sniffing (`sniff_format`), single-layer `.gz` unwrap (`unwrap_single_layer`), flat `ZipInventory` + `zip.extract_member`, tagged `StructuredFact`s, table row isolation (caller merges `unwrap`/`sniff`/adapter notices) | Filing admissibility, identifier matching, external API feeds, database storage |
| `llm-quant-factory` (`SecurityEvidence`) | Mixed raw bytes (`PDF`, `DOCX`, `XLSX`, `HTML`, pre-rendered DOM, text) via `sniff_format -> doc_extract.<format>` | Strict `fail_on_unusable`, framing-free contiguous UTF-8 byte spans owned per format, owner-only PDFs, section-scoped DOCX attachments, unexecuted XLSX formulas | HTTP and browser fetching, egress control, assent and empty-archive gates, chunking |
| `funding-data` | Financial prospectus `PDF` paths or bytes directly via `doc_extract.pdf` | Markdown-free multi-column `plain_reading_order` text, cross-page tables on native `PageRecord`s, inline raster math and strikeout gaps | LLM extraction and judging, bond schema mapping, database and sidecar storage |
| `signal-works` | Downloaded article `HTML` and pre-rendered DOM bytes directly via `doc_extract.html` | `HtmlDocument` landmark isolation (`primary_article`), passive author and publication metadata, JS-shell escalation (`needs_render`), strict encoding without `\ufffd` | Fetching, RSS discovery, paywall detection, article storage |

### Explicit exclusions (out of scope)

1. **Corpus management and caching:** Directory traversal, conversion manifests, mtime or hash caches, staging directories, and atomic directory swaps remain strictly external.
2. **Self-driven multi-hop recursion:** Neither `unwrap_single_layer` nor any format adapter automatically parses embedded workbooks, PDF file attachments, inline frame documents, or nested archive members in one call. Callers inspect returned format-owned child descriptors and pull member bytes explicitly for subsequent hops.
3. **Network transfers, JS execution, and rendering:** HTTP fetching, DNS resolution, script execution, browser automation, OCR execution, and deck authoring remain outside `doc-extract`.
4. **Consumer domain admissibility gates:** Publisher assent overlays, cookie dismissal, login checks, paywall rules, and empty-search result detection belong to consumers.
5. **Pre-requirements repository bootstrap note:** `README.md` still references `corpus` and obsolete planned extras, `pyproject.toml` retains empty baseline dependencies (`[]` without format extras), both `README.md` and `AGENTS.md` predate PPTX and XML support, and `src/doc_extract/cli.py` only parses `--version` and `--help`. Updating them waits until design acceptance.

## Conceptual domain model

```mermaid
classDiagram
    direction LR
    class SecurityHelpers {
        _security.fs, _security.zip, _security.xml, SecurityError (stateless opt-in security ONLY)
    }
    class UnwrapModule {
        doc_extract.unwrap -> UnwrapResult or UnwrapFailure
    }
    class SniffModule {
        doc_extract.sniff -> SniffResult or SniffFailure
    }
    class PdfDocument {
        Own PdfMetadata, PdfGap, PdfAttachment, PdfSpan, PdfFailure
    }
    class PageRecord {
        Native PDF physical page telemetry
    }
    class HtmlDocument {
        Own HtmlMetadata, HtmlGap, HtmlIframeArtifact, HtmlSpan, HtmlFailure, primary_article
    }
    class HtmlPageRecord {
        Native pdf2htmlEX page telemetry
    }
    class StructuredFact {
        Native iXBRL financial fact overlay
    }
    class DocxDocument {
        Own DocxMetadata, DocxGap, DocxEmbedding, DocxSpan, DocxFailure, sections, revisions
    }
    class XlsxWorkbook {
        Own XlsxMetadata, XlsxGap, XlsxSpan, XlsxFailure, visibility, formulas, epochs
    }
    class PptxDeck {
        Own PptxMetadata, PptxGap, PptxEmbedding, PptxSpan, PptxFailure, slides, charts, masters
    }
    class XmlDocument {
        Own XmlMetadata, XmlGap, XmlSpan, XmlFailure, validated XML tree
    }
    class PlainText {
        Own TextGap, TextSpan, TextFailure, strict UTF-8 text
    }
    class ZipInventory {
        Own ZipGap, ZipEntryArtifact, ZipFailure, partial archive summary
    }

    PdfDocument "1" *-- "*" PageRecord
    HtmlDocument "1" *-- "*" HtmlPageRecord
    HtmlDocument "1" *-- "*" StructuredFact
```

### Term definitions

| Conceptual Role | Ownership Across 100% Independent Modules (`zero` shared domain types module) | Key Invariants |
| :--- | :--- | :--- |
| **`_security.*` Helpers (`error`, `fs`, `zip`, `xml`)** | Only shared code across modules: stateless POSIX regular-file ingress (`_security.fs`), hardened ZIP/OOXML container checks & SHA-256 member verification (`_security.zip`), and prolog-guarded `lxml.etree` factories (`_security.xml`) raising `SecurityError` caught locally by callers. | Zero non-security domain structs, zero text projection logic, zero cross-adapter coupling, zero eager third-party imports in `_security/__init__.py`. |
| **`UnwrapResult` & `UnwrapFailure` (`doc_extract.unwrap`)** | Returned directly by `unwrap_single_layer()` (bounded `.gz`/`.bz2`/`.xz` unwrap stripping outer compression hints into `remaining_hint` and recording `compression_wrapper` notice, or failing closed on bombs, corrupt streams, nested compression, or unsafe paths). | Uses `_security.fs` only; inspects unwrapped output prefix to reject nested wrappers immediately; never imports `sniff` or format adapters; callers retain notices externally. |
| **`SniffResult` & `SniffFailure` (`doc_extract.sniff`)** | Returned directly by `sniff_format()` classifying bytes/stream via Normative Table 1 into target format enum (`pdf..text`) + `hint_mismatch` notice, or terminal failure (`requires_unwrap`, `disallowed_format`, `incompatible_text_for_binary_hint`, `unsupported_archive`). | Uses `_security.fs` & pure-Python `_security.zip` (zero `lxml`); never imports `unwrap` or format adapters; callers retain notices externally. |
| **Eight Independent Native Results (`PdfDocument`, `HtmlDocument`, `DocxDocument`, `XlsxWorkbook`, `PptxDeck`, `XmlDocument`, `PlainText`, `ZipInventory`)** | Owned and returned independently by each `doc_extract.<format>` module alongside that format's own typed `*Failure` struct (`zero` shared outer envelope, `zero` format union, `zero` shared `DocumentMetadata`/`CoverageGap`/`EmbeddedArtifact`/`TextSpan` classes, `zero` `upstream_notices` input). | Each format defines its own `*Options`, `*Failure`, `*Gap`, native metadata, spans, and Hop-2 reader strictly inside its own module without sibling imports. |
| **Failure Semantics *(domain concept: `ExtractionFailure`)*** | Conceptual terminal failure role realized natively per module (`UnwrapFailure`, `SniffFailure`, `PdfFailure`, `HtmlFailure`, `DocxFailure`, `XlsxFailure`, `PptxFailure`, `XmlFailure`, `ZipFailure`, `TextFailure`). | Every module emits typed error codes cleanly on safety, signature, access, decode, budget, or `fail_on_unusable` errors with zero primary body text or synthetic placeholder strings (`"[No text extracted]"` forbidden). |
| **Metadata Isolation *(domain concept: `DocumentMetadata`)*** | Conceptual 3-partition role realized locally in each adapter's own `*Metadata` struct (`declared` untrusted properties, `computed` telemetry such as `owner_permissions`, `ADR-003` decode provenance, staleness notices, and `governance_labels`). | Untrusted author properties never overwrite computed counts or encoding provenance; mixed callers keep `unwrap`/`sniff` notices separately alongside adapter metadata (`zero` `upstream_notices` parameter). |
| **`PageRecord` (`pdf`), `HtmlPageRecord` & `StructuredFact` (`html`)** | Format-native structs owned strictly inside `doc_extract.pdf` and `doc_extract.html`. | Zero cross-import between `pdf` and `html`; logical cross-page tables in `PdfDocument` stay linked across `PageRecord` breaks (`SC-16`); `StructuredFact` keeps scale/sign/`fixed-zero`/continuations and isolates `<ix:hidden>`/`<ix:exclude>`. |
| **Child Artifact Descriptors *(domain concept: `EmbeddedArtifact`)*** | Native descriptors owned independently by artifact-bearing adapters (`PdfAttachment`, `HtmlIframeArtifact`, `DocxEmbedding`, `PptxEmbedding`, `ZipEntryArtifact`) recording host locator, media type, size, ESEF role, and SHA-256 digest. | Paired with format-native `embedded_document_not_expanded` gaps and format-owned Hop-2 member readers (`zip.extract_member`, `docx.extract_embedding`, `pptx.extract_embedding`, `pdf.extract_attachment`, `html.extract_iframe_srcdoc`). |
| **Diagnostics *(domain concept: `CoverageGap`)*** | Native per-format diagnostic records (`PdfGap`, `HtmlGap`, `DocxGap`, `XlsxGap`, `PptxGap`, `XmlGap`, `ZipGap`, `TextGap`) explaining omissions, degradations, `ADR-003` obfuscations, suppressions, or budgets. | Replaces synthetic body strings; flags infrequent inline body rasters and `/StrikeOut` annotations unconditionally while consolidating repetitive tiles (`suppression_summary`). |
| **Framing-Free Spans *(domain concept: `TextSpan`)*** | Format-native source-content span offsets (`utf8_bytes` or `unicode_codepoints`) computed independently inside each text-bearing adapter (`PdfSpan`, `HtmlSpan`, `DocxSpan`, `XlsxSpan`, `PptxSpan`, `XmlSpan`, `TextSpan`) without any shared span module. | Indexes format-native projections (e.g., `PdfDocument.plain_reading_order`, `HtmlDocument.primary_article`) excluding synthetic banners (`[Page N]\n`) and never splitting multi-byte UTF-8 sequences. |

```mermaid
flowchart TD
    Known["Single-format caller (funding-data, signal-works, deck-builder)"] --> Direct["Direct doc_extract.<format> call (security via _security.*; checks signature/access natively)"]
    Direct -->|Signature mismatch, raw .gz, SecurityError, or fail_on_unusable| AdapterFail["Return format-native Failure"]
    Direct -->|Admitted format| Native["Return native result (PdfDocument, HtmlDocument, ...) + optional Hop-2 pull"]

    Mixed["Mixed caller (MarketData, SecurityEvidence, agentic-skills, CLI)"] --> Unwrap["unwrap_single_layer() (optional 1-layer .gz/.bz2/.xz unwrap)"]
    Unwrap -->|Bomb, corrupt wrapper, nested wrap, or unsafe path| IntakeFail["Return UnwrapFailure / SniffFailure"]
    Unwrap -->|UnwrapResult: bounded payload, remaining_hint, notice| Sniff["sniff_format() via Normative Table 1 (zero adapter/unwrap imports)"]
    Sniff -->|Disallowed, raw wrapper, text-for-binary, .rar/.tar, corrupt| IntakeFail
    Sniff -->|SniffResult: target_format, mismatch_notice| Match["Caller retains unwrap/sniff notices and dispatches by target_format"]
    Match --> Direct
```

## Functional and quality requirements

### Composable intake, per-adapter security, compression, and archives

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

*(Composable intake note: `Normative Table 1` governs `doc_extract.sniff.sniff_format()`. Single-layer compression unwrapping runs optionally beforehand via `doc_extract.unwrap.unwrap_single_layer()`, which consumes outer compression hints and fails closed directly on nested `.gz`/`.bz2`/`.xz` layers or bombs before `sniff_format` runs; calling `sniff_format()` directly on un-unwrapped `single_stream_compressed` bytes fails closed with `reject_requires_unwrap`.)*

- **REQ-001-001.** *100% independent format adapters, opt-in security helpers, composable intake utilities, and determinism.* `doc-extract` shall expose eight completely independent peer format modules (`doc_extract.pdf`, `doc_extract.html`, `doc_extract.docx`, `doc_extract.xlsx`, `doc_extract.pptx`, `doc_extract.xml`, `doc_extract.zip`, `doc_extract.text`) sharing **no cross-adapter code other than opt-in stateless security helpers (`_security.error`, `_security.fs`, `_security.zip`, `_security.xml`)**, returning 100% adapter-owned native results or failures with zero shared domain types module (`types`), zero shared span engine, and zero `upstream_notices` forwarding, plus standalone composable `unwrap_single_layer` and `sniff_format` utilities and a thin single-file CLI (`src/doc_extract/cli.py`) composing them. Every entry function accepts raw bytes or a regular file path validated via `_security.fs` (rejecting symlinks and special files atomically), yielding byte-identical results across repeat runs with zero corpus walking, manifests, or disk caches.
- **REQ-001-002.** *Extraction security and resource bounds.* Opt-in stateless security primitives (`_security.fs`, `_security.zip`, `_security.xml`), standalone intake utilities (`unwrap_single_layer`, `sniff_format`), and format adapters/Hop-2 readers shall enforce configurable caps on input sizes (`fstat`/buffer check before reading), actual decompressed byte output and expansion ratios, archive entry counts, normalized non-traversal member paths (no symlinks, drive prefixes, NUL bytes, or case-insensitive duplicates), disabled XML external entities and DTD fetches (rejecting DTDs in office packages and standalone XML while admitting standard web prologs safely), decoded-only PDF stream filter allowlists keeping undecoded images inspectable, and untrusted spreadsheet dimension caps.
- **REQ-001-003.** *Sniffing routing vs direct per-adapter format, access, and encoding discipline.* Composable `sniff_format` follows Normative Table 1 by byte signature, returning target format + `hint_mismatch` provenance while rejecting `disallowed_by_policy`, `incompatible_text_for_binary_hint`, `unsupported_archive`, and un-unwrapped `single_stream_compressed` payloads fail closed; mixed callers retain notices returned by `unwrap_single_layer` and `sniff_format` alongside downstream adapter results cleanly (`zero` adapter-side `upstream_notices` parameter). Direct calls to any `doc_extract.<format>` module enforce strict signature/package-marker/prolog agreement independently (including rejecting `%PDF-`, `PK`, compressed magic, and markup prologs inside `doc_extract.text`, and rejecting binary/container/non-XHTML XML signatures inside `doc_extract.html`, failing closed as that module's failure struct on wrong formats, plain-text error pages under binary formats, or un-unwrapped `.gz` streams with zero silent cross-dispatch), isolate format access rules to owning adapters (`doc_extract.pdf` admits owner-permissions PDFs with provenance vs user-password fail closed; `doc_extract.zip` and OOXML reject partially encrypted archives via `_security.zip`), enforce strict UTF-8 inside `doc_extract.text` without `\ufffd`, and decode HTML/XHTML inside `doc_extract.html` strictly across advisory charset, BOM, document charset, UTF-8, and single-byte fallback (absent multi-byte NUL interleaving) while blocking UTF-16/UTF-32 spoofing.
- **REQ-001-004.** *Standalone compressed-stream unwrap and flat archive inventory.* Standalone `unwrap_single_layer` accepts optional `declared_hint`, decompresses at most one bounded single-stream wrapper (`.gz`, `.bz2`, `.xz`) stripping the outer compression hint (`remaining_hint`) and recording `compression_wrapper` notice, and fails closed immediately inside `unwrap_single_layer` on bombs, corrupt wrappers, or nested compression (inspecting the unwrapped stream prefix for nested `.gz`/`.bz2`/`.xz` magic); `.rar.gz` and `.tar.gz` unwrap cleanly inside `unwrap_single_layer` and route via `sniff_format` to `unsupported_archive` (`SniffFailure` while callers retain `UnwrapResult`'s `compression_wrapper` notice externally). `doc_extract.zip` (`extract_zip_inventory`) produces non-recursive flat `ZipInventory` plus flat `ZipEntryArtifact`s (zero-entry as empty `ZipInventory` with gap; partially encrypted failing closed via `_security.zip`), and `sniff_format` / `doc_extract.zip` fail closed cleanly on `.rar` and `.tar` (`unsupported_archive`).

### Format-native results, fidelity, and static HTML

- **REQ-001-005.** *Format-native results and decoupled physical pagination.* Each independent adapter emits its own self-contained native result (`PdfDocument`, `HtmlDocument`, `DocxDocument`, `XlsxWorkbook`, `PptxDeck`, `XmlDocument`, `PlainText`, `ZipInventory`) without translating formats into one universal AST, wrapping results in a shared outer envelope or union, or sharing a `types` package. `PdfDocument` retains native `PageRecord` telemetry decoupled from logical blocks and cross-page tables (`SC-16`), fixed-canvas `HtmlDocument` (`pdf2htmlEX`) retains native `HtmlPageRecord` pagination independently without importing `doc_extract.pdf`, and `XlsxWorkbook` / `PptxDeck` preserve authoring visibility (`visible`, `hidden`, `very_hidden`) and author display labels independently of storage order.
- **REQ-001-006.** *PDF and DOCX prose, reading order, revisions, and attachments.* `doc_extract.pdf` (`PdfDocument`) and `doc_extract.docx` (`DocxDocument`) shall independently preserve multi-column reading order without duplicating enclosing table text or splitting words, preserve rotated landscape tables and financial kerning, retain inline emphasis, links, math notation, `mc:AlternateContent` (`Choice`) deduplication, and `w:ins`/`w:del` revision flags (excluding deleted revisions and `/StrikeOut` text from clean default views while recording `/StrikeOut` omission gaps and `/CropBox` exclusions), bind structured DOCX headers/footers across `default`, `first_page`, and `even_page` parity slots (`is_linked_to_previous`) ignoring arbitrary XML part numbering (`header1`/`header2`) and skipping structural `separator` footnotes (`id=-1, 0`), attach DOCX comments and PDF currency/unit qualifiers cleanly, and capture native `/EmbeddedFiles` (`PdfDocument`) and `word/embeddings/` (`DocxDocument`) child artifact descriptors.
- **REQ-001-007.** *Tabular prose and XLSX native workbook fidelity.* `PdfDocument`, `DocxDocument`, `HtmlDocument` prose tables (preserving spans and nested cell tables) and `doc_extract.xlsx` (`XlsxWorkbook`, without evaluating formulas) shall preserve spans, nested cell content, empty vs merged span-covered states, unexecuted formulas alongside cached values, typed cell value kinds, raw formats, display basis distinguishing `unrendered` locales, leading-zero string vs numeric fidelity, explicit sentinels, calendar epoch distortion flags (`1900` serial `60` vs `1904` epoch), hidden rows/columns and `visible`/`hidden`/`very_hidden` sheet states, cell notes/threaded comments, `LabelInfo.xml`/sensitivity governance labels, and trimmed trailing blanks while ignoring inflated `<dimension>` tags and streaming within `OPD-2` budgets.
- **REQ-001-008.** *Read-only PPTX native deck fidelity.* `doc_extract.pptx` (`PptxDeck`) shall traverse visible slides, `show="0"` hidden slides, and zero-slide master templates in deck storage order while preserving separate display labels (`'9'`), flatten nested `<p:grpSp>` grouped shapes in reading order, separate master boilerplate chrome from slide-authored content, retain speaker notes, extract native chart categories and series alongside `ppt/embeddings/*.xlsx` descriptors, consolidate co-located paired PNG+SVG icon assets without omission flooding, retain `<a:uFill>` color underlines, record stale `app.xml`/dangling `<p14:sectionLst>` telemetry in `PptxMetadata`, and disclose unextracted diagram, SmartArt, or `<p:cxnSp>`/`<a:custGeom>` connector topology gaps.
- **REQ-001-009.** *Tagged iXBRL financial facts in `HtmlDocument`.* Inline financial disclosures inside `doc_extract.html` (`HtmlDocument`) shall populate aligned `StructuredFact` overlays preserving concept, context, unit, base-10 scale, sign polarity, `ixt*:fixed-zero` transforms, multiple distinct tagged facts per cell, and stitched `ix:continuation` chains without distorting values or exposing `<ix:hidden>` declarations and `<ix:exclude>` subtrees in body prose.
- **REQ-001-010.** *Strictly static `HtmlDocument` and script-heavy page handling.* With zero script execution, `doc_extract.html` (`HtmlDocument`) shall classify container roles (`article_main` vs semantic chrome landmarks and trailing regulatory attribution disclaimers) statically across all patterns: extracting streamed SSR hidden payloads (`<div hidden id="S:*">`) while discarding ordinary UI `[hidden]` chrome and escalating unhydrated `<template id="B:*">` shells (`needs_render`), extracting substantive `<noscript>` fallback prose (`6ix`) while suppressing 0x0 tracking pixels and escalating JS gates, extracting open shadow trees (`shadowrootmode="open"`, `[data-se-open-shadow-root]`) while excluding closed/inert `<template>` blocks (emitting omission notices when script-referenced), recording JSON-LD and opt-in passive script JSON under `OPD-4` cleanly in `HtmlMetadata` / `HtmlDocument.passive_scripts`, detaching `<iframe srcdoc>` content frames as `HtmlIframeArtifact` while suppressing tracking frames, propagating `browser_rendered_dom` caveats via format-owned options, decoding obfuscated `data-cfemail` contacts inside boilerplate distribution chrome with computed provenance under `ADR-003` while emitting `obfuscated_contact` omission gaps for substantive body prose, and stripping fixed-canvas `pdf2htmlEX` base64 bloat while mapping `<div id="pf...">` pagination to native `HtmlPageRecord`s and reconstructing kerning words. Callers retain domain assent, paywall, and empty-search gates.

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

- **REQ-001-011.** *Format-owned caller-pull embedded artifacts.* Each artifact-producing format adapter exposes flat format-native child artifact descriptors paired with `embedded_document_not_expanded` gaps and its own format-specific bounded Hop-2 member reader (`zip.extract_member`, `docx.extract_embedding`, `pptx.extract_embedding`, `pdf.extract_attachment`, `html.extract_iframe_srcdoc`) enforcing `REQ-001-002` checks and SHA-256 verification without a centralized cross-format hub or automatic multi-hop recursion.
- **REQ-001-012.** *Coverage gaps, non-synthetic text, and per-adapter outcome discipline.* Extraction limits report solely via native diagnostic gap items and format-scoped Normative Table 2 outcomes (never synthetic placeholder body strings), emitting `omission` gaps unconditionally for infrequent inline body rasters and text-altering strikeout or redaction annotations while consolidating repetitive decorative assets (`suppression_summary`), classifying yields conservatively toward `needs_ocr` (`doc_extract.pdf`) and `needs_render` (`doc_extract.html`) while keeping `ZipInventory` non-failing (`partial`) and permitted empty templates (`pptx`) `usable` under `fail_on_unusable`.
- **REQ-001-013.** *Per-adapter metadata isolation and format-native text projections.* Each adapter's native metadata struct isolates author-declared properties from computed telemetry (`owner_permissions`, `ADR-003` decode provenance, staleness warnings) and governance labels (while mixed callers retain `unwrap`/`sniff` notices externally). Each text-bearing adapter provides only the projections natural to its format (`plain_reading_order` and clean Markdown/structured text on document adapters; `primary_article` strictly on `HtmlDocument`; summary inventory text on `ZipInventory`), computing its own native framing-free spans (`utf8_bytes` or `unicode_codepoints`) directly without a shared spans module, keeping `[Page N]\n` synthetic banners outside offsets, keeping `plain_reading_order` free of injected Markdown markers, and suppressing deleted revisions and `hidden`/`very_hidden` parts by default with disclosure notes.
- **REQ-001-014.** *Offline operation, exhaustive source accounting, and consumer boundaries.* Standalone intake modules and all eight format adapters execute strictly offline with zero network, subprocess, or external-URI dereferencing, exhaustively accounting significant source content across native structures, metadata, suppressions, child descriptors, and gaps while respecting consumer boundaries and parser neutrality.

## Observed baseline and consumer traceability

Five consumer repositories ground every obligation in `REQUIREMENTS-001`. Concrete source commits, corpus counts, and scenario links live in [extraction-test-scenarios.md](../verification/extraction-test-scenarios.md).

| Consumer System | Primary Obligations and Baseline Needs | Requirements and Test Scenarios |
| :--- | :--- | :--- |
| `agentic-skills` and `deck-builder2` | Regular-file safety (`_security.fs`), composable `unwrap -> sniff -> adapter`, direct `doc_extract.pptx`/`docx` for hidden and 0-slide masters, paired icons, DOCX attachments/revisions, separated from corpus manifests | `REQ-001-001`, `REQ-001-005`, `REQ-001-006`, `REQ-001-007`, `REQ-001-008`, `REQ-001-011`, `REQ-001-012`, `REQ-001-013` (`SC-01`, `SC-22`, `SC-24` to `SC-27`) |
| `MarketData` (`llm-quant-factory`) | Composable `unwrap_single_layer -> sniff_format` + direct `doc_extract.html` / `doc_extract.zip` across Bronze NSM `.gz` blobs, hint mismatches, `.doc`/XML policy filters, ESEF ZIPs + Hop-2 pull, owner-only PDFs, iXBRL `StructuredFact`, and static dynamic HTML (retaining intake notices externally) | `REQ-001-002` to `REQ-001-007`, `REQ-001-009` to `REQ-001-013` (`SC-04`, `SC-06` to `SC-14`, `SC-17`, `SC-21`, `SC-23`, `SC-29` to `SC-33`, `SC-36`) |
| `SecurityEvidence` (`llm-quant-factory`) | Composable intake + strict `fail_on_unusable`, decoded PDF caps, native UTF-8 byte spans excluding `[Page N]\n` framing, section-scoped `DocxDocument` tables, unexecuted `XlsxWorkbook` formulas, anti-spoof charset and `.rar` rules | `REQ-001-002` to `REQ-001-004`, `REQ-001-006`, `REQ-001-007`, `REQ-001-010` to `REQ-001-013` (`SC-02`, `SC-05`, `SC-06`, `SC-08`, `SC-09`, `SC-14`, `SC-19`, `SC-20`, `SC-28`, `SC-34`, `SC-35`, `SC-37`) |
| `funding-data` | Direct `doc_extract.pdf` Markdown-free reading-order text across 412 prospectuses, split cross-page tables (`PageRecord`), ~1% inline raster math gaps, strikeouts, and tiled signatures | `REQ-001-005` to `REQ-001-007`, `REQ-001-012`, `REQ-001-013` (`SC-15`, `SC-16`, `SC-18`, `SC-19`) |
| `signal-works` | Direct `doc_extract.html` main-article isolation (`HtmlDocument.primary_article`), author and date metadata, JS-shell escalation (`needs_render`), and strict encoding without `\ufffd` | `REQ-001-003`, `REQ-001-010`, `REQ-001-012` to `REQ-001-014` (`SC-06`, `SC-33`, `SC-35`, `SC-38`) |

## Open product decisions

- **OPD-1: Default PDF extraction backend profile.** Accepted in [ADR-001](../decisions/adr-001-pdf-extraction-stack.md) and [ADR-004](../decisions/adr-004-pdf-visual-omission-triage-policy.md): pure-Python `pypdf` (`cryptography`) security and structure preflight paired with `pypdfium2` page text extraction inside `doc_extract.pdf` (keeping PDF rendering and visual-omission triage excluded).
- **OPD-2: Maximum spreadsheet scale limits and streaming cell projection.** Parsing dependency selection (`lxml.etree.iterparse` over `zipfile` streams) is accepted in [ADR-002](../decisions/adr-002-html-and-ooxml-parsing-stack.md); exact default row and cell truncation budgets and opt-in streaming thresholds for `doc_extract.xlsx` (`XlsxWorkbook`) remain open for downstream technical design.
- **OPD-3: Native text layout formatting, span coordinate basis, and `primary_article` heuristics.** Set default plain-text table layout formatting across document adapters, default format-owned `utf8_bytes` vs `unicode_codepoints` span coordinate basis, and chrome-filtering thresholds for `HtmlDocument.primary_article`. Open.
- **OPD-4: Opt-in scope for framework script JSON beyond JSON-LD.** Define allowlisted script payload types, size caps, and mapping between `HtmlMetadata` and `HtmlDocument.passive_scripts`. Open.
- **OPD-5: De-obfuscation policy for obscured contact strings vs omission-only reporting.** Accepted in [ADR-003](../decisions/adr-003-html-contact-obfuscation-policy.md): boilerplate-scoped pure-Python decoding with computed provenance on chrome boilerplate alongside explicit `obfuscated_contact` gap reporting on substantive body contacts inside `doc_extract.html`.

## Acceptance criteria and representative examples

Every acceptance criterion below is verified through concrete fixture-backed scenarios (`SC-01` through `SC-38`) in [extraction-test-scenarios.md](../verification/extraction-test-scenarios.md).

- **AC-01 (verifies REQ-001-001, REQ-001-014, scenarios `SC-01`, `SC-38`).** Raw bytes or regular file paths validated via `_security.fs` across `unwrap_single_layer`, `sniff_format`, and all eight independent `doc_extract.<format>` modules reject symlinks and special files atomically, execute strictly offline with zero corpus operations or external dereferencing, account exhaustively for inputs, and yield byte-identical repeat runs.
- **AC-02 (verifies REQ-001-002, REQ-001-003, scenarios `SC-02` to `SC-09`, `SC-17`).** Archive bombs and path hazards (`_security.zip`), forbidden XML prologs (`_security.xml`), text-backed binary hints and policy-disabled formats (`sniff_format`), wrong-format or un-unwrapped `.gz` payloads passed directly to `doc_extract.<format>`, and spoofed encodings (`doc_extract.html`, `doc_extract.text`) fail closed, while HTML DOCTYPE prologs, image-encoded scans (`SC-05`), owner-permissions PDFs (`doc_extract.pdf`), and misdeclared ASCII-to-UTF-8 HTML admit cleanly with accurate provenance.
- **AC-03 (verifies REQ-001-004, REQ-001-011, scenarios `SC-10` to `SC-14`, `SC-23`, `SC-25`, `SC-35`, `SC-37`).** Standalone `unwrap_single_layer` decompresses one bounded layer (`.gz`, `.bz2`, `.xz`) into `sniff_format` while blocking chained wrappers and bombs (and `.rar`/`.tar` fail closed as `unsupported_archive` while callers retain `UnwrapResult` notices externally), direct format adapters refuse raw `.gz` streams fail-closed, `doc_extract.zip` (`ZipInventory`) and artifact-bearing adapters expose flat format-native child artifact descriptors plus their own bounded SHA-256-checked Hop-2 readers (`zip.extract_member`, `docx.extract_embedding`, `pptx.extract_embedding`, `pdf.extract_attachment`, `html.extract_iframe_srcdoc`, `fail_on_unusable` safe on ZIP).
- **AC-04 (verifies REQ-001-005, REQ-001-006, scenarios `SC-15`, `SC-16`, `SC-18`, `SC-20` to `SC-22`, `SC-24`, `SC-29`).** Each independent adapter emits its own native result cleanly without a shared envelope wrapper, shared domain types module, or universal AST, `PdfDocument` decouples logical reading order and cross-page tables cleanly from `PageRecord` breaks, multi-column order and inline emphasis stay intact without deleted/struck prose leaking into clean views, and `DocxDocument` headers/footers resolve exact sections and all six parity slots.
- **AC-05 (verifies REQ-001-007, scenarios `SC-16`, `SC-22`, `SC-28` to `SC-30`).** Tabular prose structures and `XlsxWorkbook` sheets preserve spans, nested cell content, unexecuted formulas, types, raw formats, `unrendered` basis, leading-zero strings, sentinels, calendar epochs, `visible`/`hidden`/`very_hidden` visibility states, and comments while ignoring inflated `<dimension>` bounds and honoring `OPD-2` caps.
- **AC-06 (verifies REQ-001-008, scenarios `SC-24` to `SC-26`).** `PptxDeck` preserves visible and `show="0"` hidden slides, display labels, zero-slide masters (under both `allow_empty_static` modes), grouped shapes, master chrome isolation, speaker notes, native charts with detachable workbooks, paired PNG+SVG icons, `<a:uFill>` color underlines, and diagram topology gaps.
- **AC-07 (verifies REQ-001-009, scenarios `SC-31`, `SC-32`).** `HtmlDocument` `StructuredFact` overlays retain base-10 scale, negative signs, `fixed-zero` transforms, multiple facts per cell, stitched `ix:continuation` chains, and segregation of `<ix:hidden>`/`<ix:exclude>` subtrees.
- **AC-08 (verifies REQ-001-010, REQ-001-012, scenarios `SC-12`, `SC-18`, `SC-19`, `SC-24`, `SC-26`, `SC-33` to `SC-36`).** Static dynamic-HTML cases inside `doc_extract.html` resolve extract, suppress, exclude, and `needs_render` dispositions accurately across all eight patterns without executing scripts or duplicating consumer gates, substantive body `data-cfemail` contacts emit `obfuscated_contact` omission gaps while regulatory disclaimer boilerplate decodes deterministically with computed provenance (`ADR-003`), unconditional `omission` gaps capture infrequent inline rasters and strikeouts while consolidating repetitive tiles, and per-adapter Normative Table 2 classifications (`needs_ocr`, `needs_render`, non-synthetic failures) hold cleanly.
- **AC-09 (verifies REQ-001-013, scenarios `SC-15`, `SC-19`, `SC-21`, `SC-27`, `SC-29`, `SC-30`, `SC-35`).** Native adapter metadata isolates declared properties from computed warnings and governance labels (while mixed callers retain intake notices externally), `PdfDocument` `plain_reading_order` omits Markdown markers, default adapter views suppress deleted revisions and hidden/very-hidden sheets/slides cleanly with disclosure notes, `HtmlDocument.primary_article` isolates main article prose, and per-adapter UTF-8 byte spans exclude synthetic `[Page N]\n` framing cleanly.
