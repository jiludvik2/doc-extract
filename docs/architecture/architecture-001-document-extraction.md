---
type: architecture
id: ARCH-001
status: proposed
---

# ARCH-001: Single-Document Extraction Library Architecture

## Purpose, scope, and architectural invariants

`doc-extract` provides one offline, deterministic, in-process Python library and thin single-file CLI that turns untrusted single files, single-layer compressed wrappers (`.gz`, `.bz2`, `.xz`), or flat `.zip` archives into one shared outer `ExtractionResult` envelope (`Document` or `ExtractionFailure`) carrying an explicitly tagged **format-native discriminated union `payload`** (`PdfDocument | HtmlDocument | DocxDocument | XlsxWorkbook | PptxDeck | XmlDocument | PlainText | ZipInventory`), alongside caller-invocable second-hop `extract_member()` retrieval. Callers choose either the format-sniffing `extract()` dispatcher or direct typed per-format entrypoints (`extract_pdf`, `extract_html`, `extract_docx`, `extract_xlsx`, `extract_pptx`, `extract_xml`, `extract_text`, `extract_zip_inventory`).

This Option C design keeps shared ingress, POSIX/container/XML security, unwrap, `Document` envelope, `CoverageGap`, `EmbeddedArtifact`, and byte-span projection unified while eliminating the lossy cross-format `DocumentPart` / `ContentUnit` / `ContextAttachment` AST layer. Fixing a bug in `PptxDeck`, `XlsxWorkbook`, `HtmlDocument`, or `PdfDocument` stays isolated inside that format adapter and cannot corrupt sibling formats.

This specification translates proposed [REQUIREMENTS-001](../requirements/requirements-001-document-extraction.md) and accepted [ADR-001](../decisions/adr-001-pdf-extraction-stack.md)–[ADR-004](../decisions/adr-004-pdf-visual-omission-triage-policy.md). Extraction runs strictly in-process inside the caller's Python runtime (`zero` network calls, `zero` subprocesses, `zero` PDF rendering or OCR/VLM inference, `zero` persistent caches or databases, `zero` automatic multi-hop recursion). Bootstrap files (`src/doc_extract/cli.py` skeleton and stale planned extras in `README.md`) remain superseded and untouched until design acceptance under `Explicit Exclusion #5`.

---

## System context

`doc-extract` is a logical, non-deployed Python library imported in-process by five consuming systems (either via format-specific `extract_<format>()` entrypoints or sniffing `extract()`) and invoked locally by CLI operators. Callers retain ownership of network fetching, browser JS rendering, external OCR/VLM execution, corpus traversal, manifests, caching, and domain admissibility gates.

```mermaid
C4Context
    title System Context for doc-extract (Target Option C Logical Boundary)

    Person(operator, "Local Operator", "Invokes thin single-file CLI on validated local paths")

    System_Ext(agentic_skills, "agentic-skills", "Proposed consumer: tools/doc-extract, infer-document-schema (extract), deck-builder (extract_pptx/docx)")
    System_Ext(market_data, "MarketData (llm-quant-factory)", "Proposed consumer: NSM and ESEF ZIP ingestion (extract, extract_html)")
    System_Ext(security_ev, "SecurityEvidence (llm-quant-factory)", "Proposed consumer: strict-mode extraction and UTF-8 spans (extract)")
    System_Ext(funding_data, "funding-data", "Proposed consumer: financial prospectus PDF extraction (extract_pdf)")
    System_Ext(signal_works, "signal-works", "Proposed consumer: static HTML primary_article and metadata (extract_html)")

    System(doc_extract, "doc-extract", "Logical offline Python library and thin CLI; no server, daemon, or cache (bootstrap CLI only today)")
    System_Ext(local_fs, "Local Filesystem", "Read-only validated regular files; symlinks and special files rejected")

    Rel(operator, doc_extract, "Runs single-file CLI")
    Rel(agentic_skills, doc_extract, "Extracts native payloads and pulls hop-2 bytes")
    Rel(market_data, doc_extract, "Extracts .gz/.zip filings, tables, and StructuredFacts")
    Rel(security_ev, doc_extract, "Extracts with fail_on_unusable and UTF-8 spans")
    Rel(funding_data, doc_extract, "Calls extract_pdf for plain_reading_order and tables")
    Rel(signal_works, doc_extract, "Calls extract_html for primary_article and metadata")
    Rel(doc_extract, local_fs, "Opens validated regular files read-only (skipped when raw bytes supplied)")

    UpdateRelStyle(operator, doc_extract, $offsetX="-30", $offsetY="-20")
    UpdateRelStyle(doc_extract, local_fs, $offsetX="15", $offsetY="-10")
```

---

## Responsibilities and decomposition

Every call (`extract()`, `extract_<format>()`, or `extract_member()`) passes through shared entry, security, and envelope components paired with eight strictly independent format adapters organized as an acyclic dependency DAG. `DOCX`, `XLSX`, `PPTX`, `XML`, `PlainText`, and `ZipInventory` are completely separate adapters: `ZipInventory` consumes only hardened ZIP primitives while `PlainText` requires no ZIP or XML dependencies, eliminating any coupled OOXML or archive/text bundle.

```mermaid
flowchart TD
    Caller["Caller Process (Library API)"] --> Entry["Entry and Admission Boundary"]
    Operator["CLI Operator"] --> CLI["Thin CLI Adapter"]
    CLI -->|CLI invocation and options| Entry

    Entry -->|validated stream| PDF["Format Adapter: PDF"]
    Entry -->|validated stream| HTML["Format Adapter: HTML and iXBRL"]
    Entry -->|validated stream| DOCX["Format Adapter: DOCX"]
    Entry -->|validated stream| XLSX["Format Adapter: XLSX"]
    Entry -->|validated stream| PPTX["Format Adapter: PPTX"]
    Entry -->|validated bytes| XML["Format Adapter: XML"]
    Entry -->|validated stream| ZIP["Format Adapter: ZIP Inventory"]
    Entry -->|validated bytes| TXT["Format Adapter: Plain Text"]

    HTML -->|decoding and lxml.html| Security["Hardened Container and Markup Security"]
    DOCX -->|ZIP and lxml.etree| Security
    XLSX -->|ZIP and iterparse| Security
    PPTX -->|ZIP and lxml.etree| Security
    XML -->|hardened lxml.etree| Security
    ZIP -->|ZIP inventory| Security

    Entry -->|unwrap, ZIP or OOXML hop-2, SHA-256 check| Security
    Entry -->|provenance, payload, text segments, failure info| Outcome["Envelope, Outcome Classification, and Projection"]
```

### Component responsibilities and deletion-first justifications

1. **Thin CLI Adapter** *(owns no extraction, security, or outcome logic)*
   - **Owned behaviors & decisions:** Parses single-file CLI arguments (`--version`, `--help`, input path, policy flags, requested `SerializedView`), calls `Entry and Admission` (`extract()` or format selection), formats stdout, and sets exit codes. Excludes corpus walking, caches, and manifests (`Exclusion #1`).
   - **Owned information:** CLI argument parsing state and exit-status mapping.
   - **Interfaces & dependencies:** Driven by local operators; depends strictly downward on `Entry and Admission Boundary` (`stdlib argparse`).
   - **Trust crossings:** None (forwards unvalidated CLI path to `Entry and Admission` for POSIX `O_NOFOLLOW` verification).
   - **Deletion-first invariant:** Separating CLI flag/exit handling keeps in-process callers free of CLI I/O assumptions while leaving POSIX safety unified in `Entry and Admission`.

2. **Entry and Admission Boundary** *(owns POSIX regular-file safety, bounded no-copy ingestion, Pass-1/Pass-2 sniffing & unwrap, `extract_<format>` format gating, and Hop-1/Hop-2 dispatch)*
   - **Owned behaviors & decisions:**
     - Opens paths once via POSIX `O_NOFOLLOW | O_NONBLOCK` and checks `S_ISREG` + `st_size <= max_input_bytes` on `fstat(fd)` *before* reading any bytes (or validates `len(raw_bytes) <= max_input_bytes` zero-copy), passing small buffers without copying or passing the inode-pinned seekable descriptor directly into streaming ZIP/XLSX paths to preserve `<= 128 MiB` heap on `bd045912.zip` (`267.57 MB`).
     - Executes Pass-1 Normative Table 1 admission (`size` caps, byte-signature sniffing, single-stream `.gz`/`.bz2`/`.xz` unwrap via `Hardened Container` consuming compression hints while forwarding inner hints into Pass-2 rejection of nested wrappers, `.rar`/`.tar` refusal).
     - Enforces identical admission and Pass-1 unwrap on both sniffing `extract()` and direct typed `extract_<format>()` calls: `extract_<format>()` accepts no conflicting `declared_hint`, never cross-dispatches to another format (`extract_pdf` fails closed under Normative Table 1 `typed_target_mismatch` on HTML/404 text/ZIPs), checks exact OOXML package markers (`[Content_Types].xml` / root relationships) to distinguish `.docx`/`.xlsx`/`.pptx` from generic `.zip`, and enforces `allow_standalone_xml` policy in `extract_xml` (`SC-09`). `extract_zip_inventory()` operates on any validated non-encrypted ZIP container (`SC-12`, `SC-13`).
     - Orchestrates Hop-2 `extract_member(source, artifact_locator, expected_sha256)`: validates regular path + single-layer Hop-1 unwrap if compressed, routes `.zip`/OOXML `embeddings/` reads through `Hardened Container`, PDF `/EmbeddedFiles` through `PDF Adapter`, and HTML `<iframe srcdoc>` through `HTML Adapter`, then verifies `REQ-001-002` size bounds and `expected_sha256` centrally.
     - Merges Pass-1/Pass-2 provenance with adapter outputs and delegates solely to `Envelope, Outcome Classification, and Projection`.
   - **Trust crossings:** **Filesystem-to-Library (`SC-01`)** and **Untrusted Bounds & Signature Enforcement (`REQ-001-002`, `REQ-001-003`)**.
   - **Deletion-first invariant:** Collapsing admission into per-format adapters would replicate `O_NOFOLLOW`/`fstat` size-before-read, two-pass `.gz` unwrapping, wrong-format failure logic, and Hop-2 digest checks across eight entrypoints.

3. **Hardened Container and Markup Security Layer** *(owns stateless compression, ZIP, OOXML-ZIP, encoding, XML XXE, and Hop-2 SHA-256 primitives per `ADR-002`)*
   - **Owned behaviors & decisions:** Streams single-stream decompressors (`.gz`, `.bz2`, `.xz`) and `stdlib zipfile` reads under measured decompressed-byte/expansion-ratio limits without buffering full archives; rejects traversal (`..`), absolute/drive prefixes, NUL bytes, symlinks, and case-insensitive collisions; rejects partially encrypted archives (`SC-13`); provides ZIP central-directory package classification markers + Hop-2 ZIP/OOXML member reads + centralized SHA-256 digest checks; runs 5-step HTML/XHTML byte decoding + UTF-16/32 anti-spoofing without `\ufffd` before `lxml.html` (stripping leading `<?xml ...?>`, network-off prologs); and supplies hardened `lxml.etree` parser / `iterparse` factories (`resolve_entities=False`, `load_dtd=False`, `no_network=True`, prolog `<!DOCTYPE>` rejection). Optionally includes a stateless pure-Python `docProps` core/app XML metadata reader shared without coupling OOXML body traversal.
   - **Deletion-first invariant:** Eliminating this stateless layer would scatter ZIP bomb/XXE/encoding hardening and SHA-256 Hop-2 checks across every format adapter.

4. **Independent Format Adapters** *(eight decoupled direct adapters emitting format-native typed payloads + adapter-ordered text segments; zero sibling imports, zero intermediate AST, zero Component 5 coupling)*
   - **PDF Adapter (`ADR-001`, `ADR-004` -> `PdfDocument`):** Runs `pypdf` (`cryptography`) security preflight strictly before `pypdfium2` — unlocks empty-password owner PDFs vs user-password fail closed (`SC-17`), enforces non-image `/Filter` allowlists & decoded caps leaving `/Subtype /Image` streams undecoded (`SC-05`), collects `/EmbeddedFiles` (serving Hop-2 bytes back to `Entry and Admission`), `/StrikeOut` rects, `/CropBox`, and Form-XObject raster/tile metadata, then extracts multi-column reading order, cross-page logical tables linked across `PageRecord`s (`SC-16`), rotated tables, kerning, and unit qualifiers via `pypdfium2` with zero page rendering or OCR/VLMs (`ADR-004`).
   - **HTML and iXBRL Adapter (`ADR-002`, `ADR-003` -> `HtmlDocument`):** Walks `lxml.html` nodes directly over decoded DOM across static SSR `$RC` payloads vs unhydrated loading shells (`needs_render`), 3-way `<noscript>`, open vs closed/inert shadow `<template>`, JSON-LD + opt-in passive script JSON (`OPD-4`), `<iframe srcdoc>` (`EmbeddedArtifact` + Hop-2 provider), `browser_rendered_dom` caveats, `pdf2htmlEX` base64 stripping + `PageRecord` pagination (leaving PDF-specific raster fields optional/defaulted) + kerning reconstruction, `StructuredFact` iXBRL overlays (scale, sign, `fixed-zero`, multiple facts per cell, stitched `ix:continuation` chains, isolated `<ix:hidden>`/`<ix:exclude>`), and pre-flattening container classification so boilerplate `data-cfemail` XOR decodes with provenance while substantive or ambiguous spans emit `obfuscated_contact` (`partial`).
   - **DOCX Adapter (`ADR-002` -> `DocxDocument`):** Walks `word/*.xml` directly via hardened `lxml.etree` for section-scoped headers/footers across all `default`/`first_page`/`even_page` slots (`is_linked_to_previous`, ignoring filename indices), `w:ins`/`w:del` revisions, `mc:AlternateContent` (`Choice`) dedup, nested tables inside table cells, comments/footnotes (dropping `separator` `id=-1, 0`), and Hop-1 `word/embeddings/` `EmbeddedArtifact` descriptors.
   - **XLSX Adapter (`ADR-002` -> `XlsxWorkbook`):** Streams worksheets and shared strings via single-pass `lxml.etree.iterparse` directly under configurable `OPD-2` row/cell budgets (`budget_limit` `CoverageGap` without buffering millions of unslotted cells upfront), preserving unexecuted formulas + cached values, types, raw formats, `unrendered` basis, leading-zero strings, sentinels, `1900` serial `60`/`1904` epochs, hidden rows/cols, `visible`/`hidden`/`very_hidden` sheet states, cell notes/threaded comments, `LabelInfo.xml` sensitivity governance labels, ignored inflated `<dimension>`, and trimmed trailing blanks.
   - **PPTX Adapter (`ADR-002` -> `PptxDeck`):** Traverses slides directly via hardened `lxml.etree` for storage order vs `'9'` display labels, `show="0"` hidden slides, 0-slide masters (`allow_empty_static`), flattened `<p:grpSp>` groups, master chrome separation, speaker notes, native chart series/categories + Hop-1 `ppt/embeddings/*.xlsx` descriptors, paired PNG+SVG icon consolidation, `<a:uFill>` color underlines, SmartArt/`<p:cxnSp>`/`<a:custGeom>` topology gaps, and `app.xml`/section staleness telemetry.
   - **XML Adapter (`ADR-002` -> `XmlDocument`):** Parses policy-permitted standalone XML directly via hardened `lxml.etree` (DOCTYPE rejected) into clean XML node structures (`SC-04`, `SC-09`).
   - **ZIP Inventory Adapter (`ZipInventory`):** Streams central-directory and entry bounds via `Hardened Container` (`zipfile`) to emit non-recursive flat `.zip` archive summary (`ZipInventory`) referencing single-source `Document.embedded_artifacts` descriptors (`SC-12`, `SC-13`, `SC-37`).
   - **Plain Text Adapter (`PlainText`):** Enforces strict UTF-8 decoding with zero `\ufffd` replacement and zero ZIP or XML parser dependency (`SC-06(a)`).
   - **Deletion-first invariant:** Keeping eight independent adapters directly over stateless security primitives (or pure Python for `PlainText`) prevents fixing one format from touching sibling formats while eliminating `~40%` wrapper DOM overhead (`ADR-002`) and universal-AST translation.

5. **Envelope, Outcome Classification, and Projection Boundary** *(owns outer `ExtractionResult` / `Document`, `DocumentMetadata` isolation, Normative Table 2 outcomes, and non-AST `SerializedView` span calculation)*
   - **Owned behaviors & decisions:** Assembles `Document[FormatPayload]` and `ExtractionFailure` envelopes; enforces `DocumentMetadata` partition isolation (untrusted author properties, computed telemetry including wrapper/`ADR-003`/staleness notices, and governance labels); enforces zero synthetic body strings; applies Normative Table 2 uniformly across sniffing and direct entrypoints; and drives the **non-AST Projection & Span Engine**: adapters render format-appropriate `(text, is_synthetic_framing, view_scope)` flat text segments directly for requested views, and Component 5 assembles clean default disclosures (`w:del` / hidden sheet / hidden slide suppression notices) and computes exact `utf8_bytes` or `unicode_codepoints` source spans excluding `[Page N]\n` synthetic framing (`SC-19(b)`, `SC-38`) without re-creating a universal block AST.
   - **Deletion-first invariant:** Centralizing Normative Table 2 and UTF-8 byte-span slicing keeps `fail_on_unusable`, `allow_empty_static`, non-synthetic body enforcement, and framing-exclusion guarantees identical across all eight formats without format extractors importing projection logic.

### Non-AST `SerializedView` applicability across payloads

| `FormatPayload` | `canonical_structured` | `plain_reading_order` | `markdown` | `primary_article` |
|---|---|---|---|---|
| `PdfDocument` | Reading blocks, tables, and `[Page N]` structural framing (excluded from spans) | Clean Markdown-free text (`StrikeOut` & `/CropBox` excluded) | Structured Markdown headings & tables | Equivalent to clean primary flow (`StrikeOut` excluded) |
| `HtmlDocument` | Landmarks, tables, SSR/shadow blocks, `pdf2htmlEX` pages | Clean Markdown-free DOM prose & decoded boilerplate chrome | Markdown headings, links, and tables | Filters site chrome (`<nav>`, `<footer>`, `<aside>`, RNS disclaimers) isolating main article |
| `DocxDocument` | Sections, parity headers/footers, tables, `w:ins` (excludes `w:del` by default + disclosure) | Clean Markdown-free current text (`w:del` suppressed + disclosure) | Markdown sections & tables (`w:del` suppressed) | Clean body & section text without peripheral chrome |
| `XlsxWorkbook` | Visible sheets/cells/formulas (`hidden`/`very_hidden` suppressed + disclosure notes) | Plain TSV/row-ordered visible sheet values (no Markdown, `OPD-3` formatting) | Markdown tables per visible sheet | Visible non-hidden sheet content |
| `PptxDeck` | Visible slides, labels, notes, charts (`show="0"` & masters handled per policy + disclosure) | Clean slide text & notes in order (`show="0"` hidden suppressed + disclosure) | Markdown slide sections & tables | Visible slide-authored body content (master boilerplate isolated) |
| `XmlDocument` | Formatted/canonical element text projection | Plain ordered element text (no Markdown) | Fenced or structured text representation | Equivalent to plain ordered element text |
| `PlainText` | Normalized UTF-8 text | Normalized UTF-8 text | Plain UTF-8 text | Plain UTF-8 text |
| `ZipInventory` | Archive role summary + `EmbeddedArtifact` manifest paths/digests | Readable inventory summary listing contained paths & digests | Markdown inventory list | Readable inventory summary |

### Architectural alternatives evaluated

Tracing both single-format calls (`funding-data` `extract_pdf`, `deck-builder` `extract_pptx`) and mixed-format calls (`report.pdf.gz` -> `267.57 MB` `bd045912.zip` -> Hop-2 `extract_member` -> strict `fail_on_unusable`) shows why Option C was selected:

| Candidate Architecture | Format Fidelity & Maintenance Isolation | Safety & Mixed-Caller Support | Verdict |
|---|---|---|---|
| **Option C: Shared envelope/security + independent format-native adapters (`ARCH-001`, Selected)** | Zero cross-format AST translation; bug fixes stay inside one adapter (`PptxDeck`, `XlsxWorkbook`, `HtmlDocument`, `PdfDocument`) | Full `O_NOFOLLOW`/`fstat`/ZIP/XXE/unwrap/span parity across `extract()` and direct `extract_<format>()` | **Selected** — balances native fidelity, isolated maintenance, and shared security. |
| **Option A: Universal `DocumentPart`/`ContentUnit` AST** | Forces PPTX masters/charts, XLSX streaming cells, and HTML landmarks through generic AST translation & back | Shared security works, **but** shared AST couples format changes globally | **Rejected** — avoidable translation complexity and coupling. |
| **Option B: Independent per-format libraries with no shared envelope or admission** | Zero cross-format AST coupling | Forces mixed-format callers (`MarketData`, `SecurityEvidence`, `tools/doc-extract`) to duplicate `.gz` unwrap, sniffing, `fail_on_unusable`, and spans | **Rejected** — fragments security and envelope behavior. |
| **External subprocess workers or generic plugin/wrapper DOM layers** | Violates `ADR-001` (`3.16 GiB` JVM crashes) & adds `~40%` wrapper overhead (`ADR-002`) | Breaks `REQ-001-014` (zero subprocesses) & `ADR-004` #4 | **Rejected** — violates simplicity and offline bounds. |

---

## Domain ownership and interaction behavior

The conceptual model is defined authoritatively in [REQUIREMENTS-001 Domain Concepts](../requirements/requirements-001-document-extraction.md#conceptual-domain-model). Below is component ownership (Priority 3):

| Domain Concept (`REQUIREMENTS-001`) | Authoring / Producing Component(s) | Enforcing / Projecting Owner | Key Option C Invariant |
|---|---|---|---|
| `ExtractionResult`, `ExtractionFailure` | `Entry & Admission`, `Hardened Container`, independent `Format Adapters` | `Envelope, Outcome Classification & Projection` | Typed envelope (`Document[Payload]` or `ExtractionFailure`); zero synthetic body text on failure. |
| `Document` | Assembled from `Entry & Admission` + one `Format Adapter` | `Envelope, Outcome Classification & Projection` | Single-hop immutable root carrying `outcome`, `metadata`, `payload`, `embedded_artifacts`, `gaps`, `views`. |
| `DocumentMetadata` | `Entry & Admission` (Pass-1/2 provenance), `Format Adapters` (declared + decode/owner provenance) | `Envelope, Outcome Classification & Projection` | Untrusted declared metadata strictly separated from computed telemetry and governance labels. |
| `FormatPayload` (`8`-variant union) | Matching independent `Format Adapter` | `Format Adapter` + typed `Entry` signature guard | `PdfDocument`, `HtmlDocument`, `DocxDocument`, `XlsxWorkbook`, `PptxDeck`, `XmlDocument`, `PlainText`, or `ZipInventory`; checked exhaustively (`mypy`). |
| `PageRecord` | `PDF Adapter` and `HTML Adapter` (`pdf2htmlEX`) | `Envelope, Outcome Classification & Projection` | Physical pagination decoupled from logical cross-page tables (`SC-16`). |
| `StructuredFact` | `HTML and iXBRL Adapter` (`HtmlDocument`) | `Envelope, Outcome Classification & Projection` | Preserves scale, sign polarity, `fixed-zero`, multiple facts/cell, `ix:continuation` chains, isolated hidden/excluded subtrees. |
| `EmbeddedArtifact` | Independent `Format Adapters` (`PDF`, `HTML`, `DOCX`, `PPTX`, `ZIP Inventory`) (single list on `Document.embedded_artifacts`) | `Entry & Admission` + `Hardened Container` (`extract_member`) | Single source of truth for pullable `.zip`, OOXML, PDF, and `srcdoc` children + SHA-256 digests (`SC-37`). |
| `CoverageGap` | `Entry & Admission`, independent `Format Adapters` | `Envelope, Outcome Classification & Projection` | Unconditional `omission` gaps for inline rasters/`StrikeOut`; consolidates tiles (`suppression_summary`); `obfuscated_contact` on substantive prose (`ADR-003`). |
| `SerializedView` | Adapter-rendered text segments | `Projection & Span Engine` (`Outcome`) | Non-AST span projection (`utf8_bytes` / `unicode_codepoints`) excluding synthetic framing (`[Page N]\n`). |

### Dual entrypoints, two-hop caller pull, and strict PDF execution order

For Priority 4 end-to-end admission branching (Pass-1 Normative Table 1 admission, single-stream `.gz`/`.bz2`/`.xz` unwrap blocking nested compression, Pass-2 admission across `extract()` and `extract_<format>()`, and Normative Table 2 outcome classification), `ARCH-001` directly reuses the normative flowchart in [REQUIREMENTS-001](../requirements/requirements-001-document-extraction.md#conceptual-domain-model).

Two interaction sequences depend strictly on execution order (Priority 5):

1. **Unified & direct extraction, non-AST projection, and Hop-2 sequence (`SC-07`, `SC-10`, `SC-11`, `SC-37`):** Covers both `extract()` and direct typed `extract_<format>()`, enforces `fstat` size-before-read and format-signature matching before payload build, merges provenance with adapter text segments inside `Outcome & Projection`, handles all failure branches cleanly, and dispatches Hop-2 `extract_member()` by host container before centralized SHA-256 verification.

```mermaid
sequenceDiagram
    participant C as Caller
    participant EA as Entry and Admission
    participant SEC as Hardened Container and Security
    participant FA as Independent Format Adapter
    participant OUT as Envelope and Projection

    C->>EA: extract(source, hint, policy, views) or extract_<format>(source, policy, views)
    EA->>EA: Atomic O_NOFOLLOW + fstat size check (zero-copy bytes / inode-pinned stream)
    alt Pass-1 unsafe, oversized, locked, disallowed, text-binary mismatch, target mismatch, or unsupported archive
        EA->>OUT: Pass-1 rejection reason + provenance
        OUT-->>EA: ExtractionFailure (zero synthetic body)
    else Pass-1 wrapped (.gz / .bz2 / .xz) or admitted directly
        opt Single-stream wrapper (.gz / .bz2 / .xz)
            EA->>SEC: Unwrap 1 bounded stream (consume compression hint)
            alt Unwrap bomb or corrupt wrapper stream
                SEC-->>EA: Unwrap security failure
                EA->>OUT: Wrap failure + provenance
                OUT-->>EA: ExtractionFailure
            else Inner stream valid
                SEC-->>EA: Bounded inner stream + compression_wrapper_notice
                EA->>EA: Pass-2 Normative Table 1 check (reject nested wrap or typed_target_mismatch)
            end
        end
        alt Pass-2 rejected (nested wrap, bomb, disallowed, typed_target_mismatch)
            EA->>OUT: Pass-2 rejection + merged provenance
            OUT-->>EA: ExtractionFailure
        else Admitted stream + target format verified
            EA->>FA: Dispatch directly to matching Format Adapter
            opt Archive, OOXML, XML, or HTML security parse
                FA->>SEC: Streaming ZIP / hardened lxml.etree / strict byte decode
                SEC-->>FA: Safe streams or security failure
            end
            alt Adapter security, package-marker, or parse failure
                FA-->>EA: Typed failure diagnostic + available provenance
                EA->>OUT: Build terminal ExtractionFailure
                OUT-->>EA: ExtractionFailure
            else Adapter succeeded
                FA-->>EA: Native Payload + EmbeddedArtifacts (SHA-256) + gaps + ordered view text segments
                EA->>OUT: Merge Pass-1/2 provenance, evaluate Normative Table 2, compute framing-free spans
                alt Unusable under fail_on_unusable
                    OUT-->>EA: ExtractionFailure (zero synthetic body)
                else Admitted (usable, partial, needs_ocr, needs_render)
                    OUT-->>EA: Document[FormatPayload] + requested SerializedViews
                end
            end
        end
    end
    EA-->>C: ExtractionResult

    opt Caller pulls Hop-2 EmbeddedArtifact explicitly (no auto-recursion)
        C->>EA: extract_member(source, artifact_locator, expected_sha256)
        EA->>EA: Atomic O_NOFOLLOW + fstat check (+ 1-layer unwrap if Hop-1 wrapped)
        alt ZIP or OOXML embeddings/ locator
            EA->>SEC: Stream entry under REQ-001-002 path and size caps
            SEC-->>EA: Bounded member bytes (or security failure)
        else PDF /EmbeddedFiles locator
            EA->>FA: PDF Adapter reads attachment stream via pypdf preflight
            FA-->>EA: Bounded attachment bytes (or access/filter failure)
        else HTML iframe srcdoc locator
            EA->>FA: HTML Adapter decodes and resolves srcdoc payload
            FA-->>EA: Bounded srcdoc bytes (or decode failure)
        end
        EA->>SEC: Verify member byte cap and expected_sha256 digest
        SEC-->>EA: Digest verified bytes or ExtractionFailure
        EA-->>C: Bounded member bytes for caller-owned Hop-2 extract(...)
    end
```

2. **PDF preflight-before-extract and non-decompression order (`ADR-001`, `ADR-004`, `SC-05`, `SC-17`):** Runs identical preflight security (`pypdf` + `cryptography`) before `pypdfium2` on both `extract()` and `extract_pdf()`, keeping `/Subtype /Image` pixel streams undecoded (`SC-05`) and invoking zero rendering/OCR (`ADR-004`).

```mermaid
sequenceDiagram
    participant EA as Entry and Admission
    participant PDF as PDF Adapter
    participant PYPDF as pypdf + cryptography Preflight
    participant PDFIUM as pypdfium2 Engine

    EA->>PDF: extract_pdf(bounded_pdf_stream)
    PDF->>PYPDF: 1. Inspect access and decrypt (empty-pw owner vs user-lock reject)
    alt User password required or corrupt trailer
        PYPDF-->>PDF: Access failure
        PDF-->>EA: Typed access failure (for Outcome ExtractionFailure)
    else Admitted (with optional owner_permissions_notice)
        PDF->>PYPDF: 2. Check decoded content-stream filters and caps (keep /Subtype /Image undecoded per SC-05)
        alt Disallowed filter or non-image decoded cap exceeded
            PYPDF-->>PDF: Stream safety failure
            PDF-->>EA: Typed stream safety failure (for Outcome ExtractionFailure)
        else Preflight safe
            PDF->>PYPDF: 3. Collect /EmbeddedFiles, /StrikeOut rects, /CropBox, Form-XObject raster/tile counts
            PYPDF-->>PDF: Preflight annotations and structural coverage
            PDF->>PDFIUM: 4. Extract character/coordinate text (zero page rendering, zero OCR/VLMs)
            PDFIUM-->>PDF: Digital spans filtered by /StrikeOut and /CropBox
            PDF-->>EA: PdfDocument + EmbeddedArtifacts + CoverageGaps + view segments + owner_permissions_notice
        end
    end
```

---

## Runtime placement, trust boundaries, and model accounting

- **Runtime placement:** All components run inside the caller's Python process (`requires-python >= 3.11`) or short-lived single-invocation CLI process. Large `.zip` archives and `XLSX` worksheets stream from the inode-pinned file descriptor via `zipfile` and `lxml.etree.iterparse` (`OPD-2`) staying well within `<= 128 MiB` heap on `bd045912.zip` (`267.57 MB`) with zero servers, zero subprocesses (`REQ-001-014`), zero persistent storage/caches (`Exclusion #1`), and zero Hop-2 temp files.
- **Explicit model coverage accounting (`models.md` Priorities 1–9):**
  - Included or reused: Priority 2 (`C4Context`), Priority 1 (acyclic Component `flowchart`), Priority 3 (Option C Envelope + 8-Payload mapping reusing `REQUIREMENTS-001`'s `classDiagram`), Priority 4 (reusing `REQUIREMENTS-001`'s Pass-1/Pass-2 `flowchart`), Priority 5 (2 order-critical `sequenceDiagram`s), Priority 8 (reusing `REQUIREMENTS-001` Normative Tables 1 & 2).
  - Justifiably omitted (`n/a`): Priority 6 (`stateDiagram-v2` — stateless single-shot extraction and Hop-2 member reads), Priority 7 (`C4Deployment` — single-process embedded library/CLI), Priority 9 (`timeline` — offline deterministic batch execution).

### Core trust boundaries

1. **Filesystem, size-cap, and format-signature boundary (`Entry and Admission`):** Opens paths atomically via `O_NOFOLLOW | O_NONBLOCK`, enforces `S_ISREG` and `st_size <= max_input_bytes` via `fstat(fd)` *before* reading, keeps raw `bytes` zero-copy, enforces Pass-1 1-layer unwrap on both `extract()` and `extract_<format>()`, and rejects mismatched format bytes on direct calls (`SC-07`, `SC-08`).
2. **Container, encoding & XML parser boundary (`Hardened Container and Markup Security`):** Enforces streaming decompressed byte/ratio bounds, ZIP entry path/symlink/collision rejection, archive-wide encryption failure, centralized Hop-2 SHA-256 digest checks, strict 5-step HTML decoding without `\ufffd`/UTF-16 spoofing, and DTD/XXE prevention (`<!DOCTYPE>` blocked in OOXML/XML; network-off prologs admitted in HTML/XHTML).
3. **PDF stream & non-decompression boundary (`PDF Adapter`):** Keeps image XObject streams undecoded during preflight (`SC-05`), excludes `/StrikeOut` and off-`/CropBox` text, and forbids rendering or OCR/VLM execution (`ADR-004`).
4. **HTML container-role & fail-safe boundary (`HTML and iXBRL Adapter`):** Separates semantic chrome and standalone regulatory attribution disclaimers (`ADR-003`) from substantive prose/tables *before* prose flattening, failing safe to undecoded `obfuscated_contact` (`partial`) whenever ambiguous.
5. **Metadata & span-offset boundary (`Envelope, Outcome Classification, and Projection`):** Untrusted declared metadata never overwrites computed telemetry (`DocumentMetadata`), deleted revisions and hidden parts remain omitted from default projections with disclosures, and synthetic framing stays strictly outside UTF-8 source-content span offsets.

---

## Technology authority and open design decisions

| Main Technology | Architectural Role & Owned Scope | Governing Authority | Status | Explicitly Excluded Alternatives (`ADR-001`–`ADR-004`) |
|---|---|---|---|---|
| `pypdf` + `cryptography` | PDF security/structure preflight: AES-256/RC4 access, filter allowlists, undecoded image scan, `/StrikeOut`, `/CropBox`, `/EmbeddedFiles`, Form-XObject metadata | [ADR-001](../decisions/adr-001-pdf-extraction-stack.md) | `accepted` | Plain `pypdf` text extraction (`109/114` checks, `/CropBox` & StrikeOut failures); `PyMuPDF` (`AGPL-3.0`) |
| `pypdfium2` | Post-preflight digital PDF text & coordinate extraction; zero page rendering or OCR | [ADR-001](../decisions/adr-001-pdf-extraction-stack.md), [ADR-004](../decisions/adr-004-pdf-visual-omission-triage-policy.md) | `accepted` | `pdftotext` (`GPL-2.0`/subprocess), `kreuzberg`, `opendataloader-pdf` (JVM crashes), `pdfplumber`, `pdfminer.six`, `pymupdf4llm`, `markitdown`, `docling`, OCR/VLMs (`ocrmac`, `docling-layout-heron`, `RapidOCR`, `tesseract`, MLX VLMs) |
| `lxml` (`lxml.html`) | Pre-decoded HTML/XHTML/iXBRL DOM traversal (static dynamic-HTML patterns, SSR, shadow DOM, `iframe srcdoc`, iXBRL facts) | [ADR-002](../decisions/adr-002-html-and-ooxml-parsing-stack.md) | `accepted` | `selectolax`, `resiliparse`, `beautifulsoup4`, `markdownify`, `html5lib`, `justhtml`, `trafilatura`, `readability-lxml`, `markitdown`, `kreuzberg` |
| `lxml` (`lxml.etree` + `iterparse`) | Hardened direct parsers for independent DOCX, PPTX, standalone XML, and single-pass streaming XLSX adapters (XXE/DTD/network off) | [ADR-002](../decisions/adr-002-html-and-ooxml-parsing-stack.md) | `accepted` | `python-docx`, `openpyxl`, `python-calamine`, `python-pptx`, `mammoth`, `markitdown`, `kreuzberg` |
| Python stdlib (`zipfile`, `gzip`, `bz2`, `lzma`, POSIX `os`/`stat`, `argparse`) | Single-stream unwrap, hardened streaming ZIP checks, flat `.zip` inventory, Hop-2 ZIP/OOXML reads, SHA-256 verification, regular-file safety, thin CLI | [REQUIREMENTS-001](../requirements/requirements-001-document-extraction.md), [ADR-002](../decisions/adr-002-html-and-ooxml-parsing-stack.md) | `accepted` | External `.rar`/`.tar` binaries; stateful temp caches; `[cli]` corpus cache in bootstrap `README.md` |
| Pure-Python `data-cfemail` XOR codec | Boilerplate-scoped Cloudflare contact decode (semantic chrome landmarks + standalone regulatory disclaimers) with fail-safe omission | [ADR-003](../decisions/adr-003-html-contact-obfuscation-policy.md) | `accepted` | Global `data-cfemail` decode (breaks `TF-68`); uniform gap-only across NSM disclaimers |

### Open downstream design parameters (`docs/designs/`)

- **`OPD-2` numeric limits:** Exact default spreadsheet row/cell truncation budgets and opt-in streaming thresholds on `XlsxWorkbook` (dependency `lxml.etree.iterparse` over `zipfile` streams is settled in `ADR-002`).
- **`OPD-3` projection defaults:** Default plain-text table layout formatting, default `utf8_bytes` vs `unicode_codepoints` span coordinate basis, and numeric chrome-filtering thresholds for `primary_article`.
- **`OPD-4` framework script JSON:** Allowlisted opt-in script JSON payload types beyond JSON-LD, byte caps, and `DocumentMetadata` vs `HtmlDocument.passive_scripts` field mapping.
- **Format-level design mechanics:** Exact `64 MiB`/`2,000,000`-byte/`<= 2px`/tile numeric heuristics noted in `ADR-001` benchmarks, `ADR-003` DOM disclaimer-matching predicates and `DocumentMetadata` decode provenance field names, and unified `EmbeddedArtifact` locator representation across `.zip`, OOXML embeddings, PDF `/EmbeddedFiles`, and HTML `iframe srcdoc`.
- **Verification & bootstrap alignment deferred from `REQUIREMENTS-001`/`ADR-004`:** Updating `tests/evaluation/catalog_real_world.py`'s `14` pre-alignment `TD-1-PDF` `expected_outcome="usable"` entries (`evaluation-suite.md` `OPD-1` note) alongside design/implementation, and replacing bootstrap `README.md`/`src/doc_extract/cli.py` placeholders upon design acceptance (`Explicit Exclusion #5`).

---

## Architecture verification and dependency order

Downstream technical design and implementation follow strict authority-first dependency ordering:

1. **Wave 1 — Shared envelope, ingress security, Hop-2 ZIP/OOXML & span projection:** Finalize shared typed contracts (`Document[FormatPayload]`, `ExtractionFailure`, `DocumentMetadata`, `PageRecord` with optional PDF-specific raster fields for `pdf2htmlEX` compatibility, `EmbeddedArtifact`, `CoverageGap`, `SerializedView`), `Entry and Admission` (`O_NOFOLLOW` + `fstat`, Pass-1/Pass-2 Normative Table 1 including `typed_target_mismatch`, both `extract()` and direct `extract_<format>()` signature enforcement, Hop-2 orchestration), `Hardened Container and Markup Security Layer` (including `.zip`/OOXML `embeddings/` Hop-2 reads and centralized SHA-256 verification), Normative Table 2 classifier, and framing-free Span Engine.
2. **Wave 2 — Eight independent format adapters (depend strictly on Wave 1 only; zero cross-adapter or Wave-3 imports):** Implement PDF Adapter (`pypdf` -> `pypdfium2` + `/EmbeddedFiles` Hop-2 provider), HTML/iXBRL Adapter (`lxml.html` + `ADR-003` + `iframe srcdoc` Hop-2 provider + shared `PageRecord`), DOCX Adapter, XLSX Adapter (`iterparse`), PPTX Adapter, XML Adapter, ZIP Inventory Adapter, and Plain Text Adapter independently in any order against `TD-1`..`TD-6`.
3. **Wave 3 — CLI wiring & repository alignment:** Wire `Thin CLI Adapter` over Wave-1 `extract` / `extract_<format>`, update bootstrap `README.md` / `AGENTS.md` (`Explicit Exclusion #5`), and align the `14` `TD-1-PDF` `catalog_real_world.py` / `evaluation-suite.md` outcomes tracked in `ADR-004`.

**Architectural verification obligations:** Verify acyclic module dependencies matching the component DAG (specifically zero dependencies among the eight Wave-2 format adapters), strict discriminated-union typing (`mypy` `strict = true`, `disallow_any_explicit = true`, `exhaustive-match`), zero un-ADR'd main dependencies, strict preservation of `Explicit Exclusions #1`–`#5`, and full four-layer diagram verification.
