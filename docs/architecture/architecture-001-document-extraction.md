---
type: architecture
id: ARCH-001
status: proposed
---

# ARCH-001: Single-Document Extraction Library Architecture

## Purpose, scope, and architectural invariants

`doc-extract` provides one offline, deterministic, in-process Python library and thin single-file CLI that turns untrusted single files, single-layer compressed wrappers (`.gz`, `.bz2`, `.xz`), or flat `.zip` archives into one unified flat `ExtractionResult` (`Document` or `ExtractionFailure`) plus caller-invocable second-hop member byte retrieval.

This specification translates [REQUIREMENTS-001](../requirements/requirements-001-document-extraction.md) (`revision: 1`) and accepted [ADR-001](../decisions/adr-001-pdf-extraction-stack.md)–[ADR-004](../decisions/adr-004-pdf-visual-omission-triage-policy.md) into component boundaries, trust crossings, interaction flows, and technology ownership ahead of downstream module designs (`docs/designs/`). All extraction executes strictly within the caller's Python process with zero network access, zero subprocesses, zero PDF rendering or OCR/VLM inference, zero persistent caches or databases, and zero automatic multi-hop recursion.

**Current bootstrap versus target architecture:** The repository currently contains only a package skeleton (`src/doc_extract/cli.py` parsing `--version` and `--help`) and stale pre-requirements planned extras in `README.md` (`[pdf-mupdf]`, `[pdf-strict]`, `[html-markdown]`, `[html-article]`, `[cli]` corpus cache). Those bootstrap descriptions are superseded by `REQUIREMENTS-001` and accepted `ADR-001`–`ADR-004`; `README.md` and `src/` remain untouched until design acceptance under `REQUIREMENTS-001` Explicit Exclusion #5.

---

## System context

`doc-extract` is a logical, non-deployed Python library imported in-process by five consuming systems and invoked locally on single files by operators via a thin CLI wrapper. Callers retain ownership of network fetching, browser JS rendering, external OCR/VLM execution, corpus traversal, manifests, caching, and domain admissibility gates (assent overlays, paywalls, logins, empty-search checks).

```mermaid
C4Context
    title System Context for doc-extract (Target Logical Boundary)

    Person(operator, "Local Operator", "Invokes thin single-file CLI on validated local paths")

    System_Ext(agentic_skills, "agentic-skills", "Proposed consumer: tools/doc-extract, infer-document-schema, deck-builder")
    System_Ext(market_data, "MarketData (llm-quant-factory)", "Proposed consumer: Bronze NSM and ESEF ZIP ingestion")
    System_Ext(security_ev, "SecurityEvidence (llm-quant-factory)", "Proposed consumer: strict-mode extraction and UTF-8 span citations")
    System_Ext(funding_data, "funding-data", "Proposed consumer: multi-column financial prospectus extraction")
    System_Ext(signal_works, "signal-works", "Proposed consumer: static HTML primary_article and metadata")

    System(doc_extract, "doc-extract", "Logical offline Python library and thin CLI; no server, daemon, or cache (bootstrap CLI only today)")
    System_Ext(local_fs, "Local Filesystem", "Read-only validated regular files; symlinks and special files rejected")

    Rel(operator, doc_extract, "Runs single-file CLI")
    Rel(agentic_skills, doc_extract, "Extracts PDF/Office/HTML and pulls hop-2 bytes")
    Rel(market_data, doc_extract, "Extracts .gz/.zip filings, tables, and iXBRL facts")
    Rel(security_ev, doc_extract, "Extracts docs with fail_on_unusable and byte spans")
    Rel(funding_data, doc_extract, "Extracts plain_reading_order prospectus text and tables")
    Rel(signal_works, doc_extract, "Extracts primary_article HTML and passive metadata")
    Rel(doc_extract, local_fs, "Opens validated regular files read-only (skipped when raw bytes supplied)")

    UpdateRelStyle(operator, doc_extract, $offsetX="-30", $offsetY="-20")
    UpdateRelStyle(doc_extract, local_fs, $offsetX="15", $offsetY="-10")
```

---

## Responsibilities and decomposition

Every extraction and second-hop member read runs inside one process through five cohesive logical boundaries organized as an acyclic dependency DAG. `Entry and Admission` orchestrates validation, Pass-1/Pass-2 dispatch, Format Extractor calls, Hop-2 member routing, and final delegation to `Outcome Classification and Projection` — keeping Wave-2 format extractors decoupled from Outcome Classification and CLI concerns while centralizing trust checks in shared boundaries.

```mermaid
flowchart TD
    Caller["Caller Process (Library API)"] --> Entry["Entry and Admission Boundary"]
    Operator["CLI Operator"] --> CLI["Thin CLI Adapter"]
    CLI -->|CLI invocation and options| Entry

    Entry -->|validated stream and format kind| PDF["Format Extractor: PDF"]
    Entry -->|validated stream and hints| HTML["Format Extractor: HTML and iXBRL"]
    Entry -->|validated stream and kind| OOXML["Format Extractor: OOXML and XML"]
    Entry -->|validated stream and kind| TextZip["Format Extractor: Plain Text and ZIP Inventory"]
    Entry -->|unwrap, ZIP or OOXML hop-2, SHA-256 verify| Security["Hardened Container and Markup Security"]
    Entry -->|Pass-1/2 provenance, primitives, failure info| Outcome["Outcome Classification, Domain Model, and Projection"]

    HTML -->|decoding and lxml.html parse| Security
    OOXML -->|ZIP entry reads and hardened lxml.etree| Security
    TextZip -->|ZIP bounds, paths, encryption, inventory| Security
```

### Component responsibilities and deletion-first justifications

1. **Thin CLI Adapter** *(owns no extraction, security, or outcome logic)*
   - **Owned behaviors & decisions:** Parses single-file CLI arguments (`--version`, `--help`, input path, caller policy flags, requested `SerializedView`), invokes `Entry and Admission`, formats CLI output, and maps `ExtractionResult` outcomes to exit codes. Excludes corpus traversal, caching, and manifests (`Exclusion #1`).
   - **Owned information:** CLI argument state and exit-status mapping.
   - **Interfaces & dependencies:** Driven by local operators; depends strictly downward on `Entry and Admission Boundary` (`stdlib argparse`).
   - **Trust crossings:** None (passes raw filesystem path untouched to `Entry and Admission` so POSIX safety happens in one place).
   - **Deletion-first invariant:** Separating CLI argument/output formatting from library APIs keeps callers in-process (`agentic-skills`, `MarketData`, `SecurityEvidence`, `funding-data`, `signal-works`) free of CLI process/printing semantics while keeping regular-file validation unified in `Entry and Admission`.

2. **Entry and Admission Boundary** *(owns regular-file safety, bounded no-copy ingestion, Pass-1/Pass-2 sniffing and unwrap, and Hop-1/Hop-2 dispatch)*
   - **Owned behaviors & decisions:** Enforces atomic regular-file opening (`O_NOFOLLOW | O_NONBLOCK`), checks `S_ISREG` and `st_size <= max_input_bytes` on the open descriptor (`fstat(fd)`) *before* reading any bytes (or validates `len(raw_bytes) <= max_input_bytes` zero-copy when raw bytes are supplied); passes small bounded payloads without extra copies or hands the inode-pinned read-only seekable file stream directly to streaming containers (`bd045912.zip`, streaming XLSX) to stay within `<= 128 MiB` heap; executes Pass-1 Normative Table 1 admission (caps, byte-signature sniffing vs advisory/compression hints, text-backed binary hint rejection, policy-disabled format refusal, `.rar`/`.tar` refusal); unwraps at most one bounded compressed stream (`.gz`, `.bz2`, `.xz`) via `Hardened Container and Markup Security` consuming compression hints while forwarding inner hints into Pass 2; dispatches validated inputs to the four `Format Extractors` without plugin registries; merges Pass-1/Pass-2 provenance (`compression_wrapper_notice`, `hint_mismatch_notice`, `owner_permissions_notice`) with extractor primitives; delegates final `ExtractionFailure` / `Document` classification and `SerializedView` projection to `Outcome Classification, Domain Model, and Projection`; and orchestrates caller-invocable Hop-2 `extract_member(source, artifact_locator, expected_sha256)` across hosts (ZIP/OOXML via `Hardened Container`, PDF `/EmbeddedFiles` via `PDF Extractor`, HTML `<iframe srcdoc>` via `HTML Extractor`, wrapped cleanly by Pass-1 single-stream unwrap when Hop 1 was compressed, followed by centralized `REQ-001-002` size cap and SHA-256 verification).
   - **Owned information:** Pass-1/Pass-2 admission verdicts, sniffed vs declared format provenance, and compression wrapper diagnostics.
   - **Interfaces & dependencies:** Provided public Python API (`extract`, `extract_member`); invokes `Hardened Container and Markup Security`, `Format Extractors`, and `Outcome Classification, Domain Model, and Projection`.
   - **Trust crossings:** **Filesystem-to-Library (`SC-01`)** and **Untrusted Input Bounds (`REQ-001-002`, `REQ-001-003`)**.
   - **Deletion-first invariant:** Collapsing admission into format extractors would duplicate `O_NOFOLLOW` + `fstat` regular-file opening, size-before-read enforcement, two-pass `.gz` unwrap handling, binary-hint anti-spoofing, and Normative Table 1 policy enforcement across every parser and re-introduce Hop-2 bypasses.

3. **Hardened Container and Markup Security Layer** *(owns ZIP, single-stream compression, Hop-2 ZIP/OOXML member reads, markup byte decoding, XML hardening, and centralized Hop-2 digest checks per `ADR-002`)*
   - **Owned behaviors & decisions:** Enforces measured streaming decompressed-byte and expansion-ratio caps on single-stream wrappers (`.gz`, `.bz2`, `.xz`) and streaming `stdlib zipfile` reads (refusing forged central-directory sizes without full-archive RAM copies); normalizes ZIP member names rejecting traversal (`..`), absolute/drive prefixes, NUL bytes, symlinks, and case-insensitive collisions; enforces whole-archive encryption rejection (`SC-13`); provides Hop-2 bounded ZIP and OOXML `embeddings/` member extraction plus shared SHA-256 verification and `max_member_bytes` cap checks for all Hop-2 handlers; executes strict 5-step HTML/XHTML byte decoding with UTF-16/32 anti-spoofing and zero `\ufffd` noise (`SC-06`) before calling `lxml.html` (stripping optional leading `<?xml ...?>`, admitting network-off HTML/XHTML public prologs); and constructs hardened `lxml.etree` parsers (`resolve_entities=False`, `load_dtd=False`, `no_network=True`) rejecting any `<!DOCTYPE>` declaration (including comment-padded streamed prologs) in OOXML and standalone XML (`SC-04`).
   - **Owned information:** Container/markup safety limits, validated ZIP member descriptors, decoded character streams, and encoding/security failure diagnostics.
   - **Interfaces & dependencies:** Shared internal security service used by `Entry and Admission`, `HTML and iXBRL Extractor`, `OOXML and XML Extractor`, and `Plain Text and ZIP Inventory Extractor`. Zero upstream calls into `Format Extractors` or `Outcome`.
   - **Trust crossings:** **Untrusted Compressed/Archive/XML Bytes (`SC-02`, `SC-03`, `SC-04`, `SC-06`, `SC-13`, `SC-37`)**.
   - **Deletion-first invariant:** Eliminating this shared boundary would scatter `zipfile` bomb/path/encryption hardening, XML XXE flags, HTML charset anti-spoofing, and SHA-256 Hop-2 checks across DOCX, XLSX, PPTX, HTML, iXBRL, XML, `.zip`, and PDF/HTML Hop-2 paths.

4. **Format Extractors** *(four cohesive direct-dispatch modules returning Wave-1 domain primitives without intermediate DOM wrappers or coupling to Component 5 projection)*
   - **PDF Extractor (`ADR-001`, `ADR-004`):** Runs `pypdf` (`cryptography`) security and structure preflight strictly before `pypdfium2` — unlocks empty-password owner-permissions PDFs with provenance while failing closed on user passwords (`SC-17`), enforces decoded non-image `/Filter` allowlists and cumulative decoded stream caps while leaving `/Subtype /Image` streams undecoded (`SC-05`), collects `/EmbeddedFiles` descriptors (and extracts `/EmbeddedFiles` bytes on Hop-2 calls returned to `Entry and Admission` for `REQ-001-002` + SHA-256 verification), `/StrikeOut` rectangles, `/CropBox` bounds, and bounded Form-XObject raster/tile metadata (`suppression_summary` vs `omission`), then extracts coordinate-ordered text via `pypdfium2` filtered by `/StrikeOut` and `/CropBox` with zero page rendering or OCR/VLM inference (`ADR-004`).
   - **HTML and iXBRL Extractor (`ADR-002`, `ADR-003`):** Walks `lxml.html` nodes directly (zero intermediate Python DOM wrappers) across the pre-decoded DOM for all eight static dynamic-HTML patterns (React SSR `$RC` promotion vs ordinary hidden UI chrome and unhydrated loading escalation, 3-way `<noscript>`, open shadow `<template shadowrootmode="open">` vs closed/inert templates, opt-in passive JSON / JSON-LD under `OPD-4`, `<iframe srcdoc>` content detachment vs tracking suppression, pre-rendered DOM caveats, `pdf2htmlEX` base64 bloat stripping and kerning reconstruction), extracts `StructuredFact` iXBRL overlays (scale, sign, fixed-zero, `ix:continuation` stitching, hidden taxonomy isolation), classifies container roles (`article_main` vs chrome landmarks `<footer>`/`<nav>`/`<aside>` vs unclassed standalone regulatory disclaimers) *before* prose flattening so `ADR-003` boilerplate `data-cfemail` XOR decodes deterministically with computed provenance while substantive or ambiguous spans emit `obfuscated_contact` (`partial`), and extracts `<iframe srcdoc>` child payloads on Hop-2 calls returned to `Entry and Admission` for `REQ-001-002` + SHA-256 verification.
   - **OOXML and XML Extractor (`ADR-002`):** Traverses validated streaming `zipfile` parts directly via hardened `lxml.etree` (zero `python-docx`, `openpyxl`, `python-pptx` wrappers) for DOCX (relationship-bound headers/footers across all parity slots, `w:ins`/`w:del`, `mc:AlternateContent` Choice dedup, nested tables, Hop-1 `EmbeddedArtifact` descriptors for embedded office files), single-pass streaming `lxml.etree.iterparse` for XLSX (formulas + cached values, raw formats, `1900`/serial `60`/`1904` epochs, `visible`/`hidden`/`veryHidden` visibility, comments, `LabelInfo`, trailing blank trimming, `OPD-2` configurable row/cell caps and `budget_limit` gaps), PPTX (visible/hidden slides, display labels, 0-slide masters, groups, speaker notes, native charts + Hop-1 `EmbeddedArtifact` descriptors for detachable `.xlsx` workbooks, paired `svgBlip` consolidation, connector gaps), and policy-permitted standalone XML (`RecordTree`). Actual Hop-2 OOXML embedding byte reads run through `Hardened Container and Markup Security` in Wave 1 rather than duplicating ZIP reads here.
   - **Plain Text and Archive Inventory Extractor:** Enforces strict UTF-8 decoding with zero `\ufffd` replacement for plain text, and streams central-directory/entry bounds via `Hardened Container` to emit non-recursive flat `.zip` inventories (`DocumentPart` + `EmbeddedArtifact` descriptors paired with unexpanded gaps and zero full-member buffering).
   - **Deletion-first invariant:** Keeping four direct format modules avoids an intermediate generic parser/DOM registry abstraction (`ADR-002` measured `~40%` Python heap/walk overhead from intermediate HTML DOM objects) while isolating format-specific library coupling (`pypdf`/`pypdfium2` vs `lxml`).

5. **Outcome Classification, Domain Model, and Projection** *(owns unified `Document`/`ExtractionFailure` domain types, metadata isolation, Normative Table 2 outcomes, and `SerializedView` spans)*
   - **Owned behaviors & decisions:** Defines the immutable flat domain types populated by `Entry and Admission` and `Format Extractors`, enforces strict `DocumentMetadata` partitioning (author-declared properties, extractor-computed telemetry including decode provenance and wrapper notices, and governance labels), enforces zero synthetic placeholder body strings (`"[No text extracted]"` forbidden), applies Normative Table 2 centrally (`usable`, `partial`, `needs_ocr`, `needs_render`, or strict `fail_on_unusable` escalation while keeping `.zip` inventories non-failing `partial` and permitted `allow_empty_static` empty decks/HTML `usable`), and projects caller-selected `SerializedView`s (`canonical_structured`, `plain_reading_order`, `markdown`, `primary_article`) mapped to explicit `utf8_bytes` or `unicode_codepoints` source spans excluding synthetic framing (`[Page N]\n`), deleted revisions, and hidden sheets/slides by default with disclosure notes.
   - **Owned information:** Authoritative domain primitives, centralized outcome-classification decision rules, and span-offset projection rules.
   - **Interfaces & dependencies:** Invoked strictly by `Entry and Admission` after format/admission primitives or failure diagnostics are collected; holds no dependency on `Format Extractors` or `CLI`.
   - **Trust crossings:** **Untrusted Declared Metadata vs Computed Telemetry (`REQ-001-013`)** and **Raw Body vs Synthetic Framing (`SC-19`)**.
   - **Deletion-first invariant:** Centralizing Normative Table 2 classification and `SerializedView` span calculation guarantees uniform `fail_on_unusable`, `allow_empty_static`, non-synthetic body rules, and citation-span exclusion across PDF, HTML, DOCX, XLSX, PPTX, XML, and `.zip` without duplicating classification matrices inside every format extractor.

### Architectural alternatives evaluated

Tracing a concrete end-to-end case (`report.pdf.gz` -> `267.57 MB` `bd045912.zip` -> Hop-2 `extract_member` -> strict `fail_on_unusable` scan) across candidate structures established why the 5-component direct library architecture was selected:

| Candidate Architecture | Representative Workflow Behavior (`gz` -> `zip` -> Hop-2 -> Strict Scan) | Burden & Risk Profile | Verdict |
|---|---|---|---|
| **Unified 5-component in-process library (`ARCH-001`, Selected)** | Atomic `O_NOFOLLOW` + `fstat` size-before-read; streaming `zipfile` + Pass-1->unwrap->Pass-2 boundaries; direct `pypdf`->`pypdfium2` & `lxml` modules; centralized `Entry`->`Outcome` classification & spans | Minimal boundaries; stays `<= 128 MiB` on `bd045912.zip`; zero temp files, subprocesses, or DOM wrappers | **Selected** — owns every `REQ-001-002`..`014` invariant cleanly. |
| **External CLI / JVM / OCR subprocess orchestration** | Requires spawning child processes (`pdftotext`, `opendataloader`, `tesseract`) and marshaling temp files/IPC across hops | Violates `REQ-001-014` (zero subprocesses), `ADR-001` (`3.16 GiB` JVM/LCMS crashes), and `ADR-004` | **Rejected** — fails offline zero-subprocess & stability rules. |
| **Independent per-format pipelines (no shared admission/container/outcome layers)** | Duplicates regular-file TOCTOU checks, `.gz`/`.zip` bombs, XXE/charset guards, and `fail_on_unusable` logic in 6 separate pipelines | High security regression surface; replicates the exact 5-repo fragmentation `REQUIREMENTS-001` replaces | **Rejected** — breaks boundary consistency. |
| **Generic plugin registry + intermediate wrapper DOM (`PdfBackend` ABC, custom `HtmlNode` tree, stateful Hop-2 cache)** | Adds pass-through ABC dispatch, allocates intermediate Python DOM trees (`~40%` HTML slowdown in `ADR-002`), and risks disk/stateful Hop-2 leaks | Indirection without owning distinct invariants; conflicts with `ADR-004` #4 (zero fallback hooks) and `Exclusion #1` | **Rejected** — violates deletion-first simplicity. |

---

## Domain ownership and interaction behavior

The unified domain model (`11` conceptual entities) is specified authoritatively in [REQUIREMENTS-001 Domain Concepts](../requirements/requirements-001-document-extraction.md#conceptual-domain-model). Below is the component ownership mapping (Priority 3):

| Domain Concept (`REQUIREMENTS-001`) | Authoring / Producing Component(s) | Enforcing / Projecting Owner | Cross-Component Invariant Owned |
|---|---|---|---|
| `ExtractionResult`, `ExtractionFailure` | `Entry and Admission`, `Hardened Container`, `Format Extractors` | `Outcome Classification and Projection` | Terminal failures emit typed code, reason, and available provenance with zero synthetic body text. |
| `Document` | Assembled from `Entry and Admission` + `Format Extractors` primitives | `Outcome Classification and Projection` | Single-hop immutable root; zero automatic recursion into nested embeddings or ZIP entries. |
| `DocumentMetadata` | `Entry and Admission` (Pass-1/2 provenance), `Format Extractors` (declared + decode/owner provenance) | `Outcome Classification and Projection` | Strict partition isolating untrusted author properties from computed telemetry and governance labels. |
| `PageRecord` | `Format Extractors` (`PDF`, `HTML` `pdf2htmlEX`, `PPTX` slides) | `Outcome Classification and Projection` | Physical pagination stays decoupled from logical `DocumentPart`s (`SC-16`). |
| `DocumentPart` | `Format Extractors` (complete visibility: `visible`, `hidden`, `very_hidden`) | `Outcome Classification and Projection` | Preserves author display labels and visibility states independent of order; hidden parts omitted from default views. |
| `ContentUnit` | `Format Extractors` (`Text`, `Grid`, `Visual`, `Formula`, `RecordTree`, `ExternalRef`) | `Outcome Classification and Projection` | Unified tables/cells with nested units; deleted revisions and `/StrikeOut` excluded from default clean views. |
| `ContextAttachment` | `Format Extractors` (headers, footers, footnotes, endnotes, speaker notes, chrome, comments, unit qualifiers) | `Outcome Classification and Projection` | Section/slide/unit relationship parity preserved regardless of internal OOXML part numbering. |
| `EmbeddedArtifact` | `Format Extractors` (`.zip` entries, OOXML `embeddings/`, PDF `/EmbeddedFiles`, HTML `<iframe srcdoc>`) | `Entry and Admission` + `Hardened Container` (`extract_member`) | Paired with unexpanded gap in Hop 1; bounded SHA-256-verified member bytes retrieved on Hop-2 `extract_member`. |
| `StructuredFact` | `HTML and iXBRL Extractor` | `Outcome Classification and Projection` | Preserves concept, context, unit, scale, sign polarity, fixed-zero, and stitched continuations cleanly. |
| `CoverageGap` | `Entry and Admission`, `Format Extractors` | `Outcome Classification and Projection` | Unconditional `omission` for inline body rasters/strikeouts; consolidates repetitive tiles (`suppression_summary`); `obfuscated_contact` on substantive body prose (`ADR-003`). |
| `SerializedView` | Projected on demand (`canonical_structured`, `plain_reading_order`, `markdown`, `primary_article`) | `Outcome Classification and Projection` | Source spans (`utf8_bytes` or `unicode_codepoints`) exclude synthetic framing (`[Page N]\n`) and never split UTF-8 sequences. |

### Single-stream unwrap, two-hop caller pull, and strict PDF execution order

For Priority 4 end-to-end branching (Pass-1 Normative Table 1 admission, single-stream `.gz`/`.bz2`/`.xz` unwrap blocking nested wrappers, Pass-2 inner admission, and Normative Table 2 classification), `ARCH-001` directly reuses the normative flowchart in [REQUIREMENTS-001](../requirements/requirements-001-document-extraction.md#conceptual-domain-model) without duplicating it.

Two interaction sequences depend strictly on execution order (Priority 5):

1. **Two-hop caller-pull and strict failure sequence (`SC-10`, `SC-11`, `SC-37`):** Validates `fstat(fd)` size bounds before reading, merges Pass-1/Pass-2 provenance with extractor primitives in `Entry and Admission`, routes every Pass-1, unwrap, security, extractor, or `fail_on_unusable` rejection cleanly through `Outcome` as `ExtractionFailure`, and partitions Hop-2 `extract_member` across host families before centralized SHA-256 + bound checks.

```mermaid
sequenceDiagram
    participant C as Caller
    participant EA as Entry and Admission
    participant SEC as Hardened Container and Security
    participant FE as Format Extractor
    participant OUT as Outcome and Projection

    C->>EA: extract(source, hint, policy)
    EA->>EA: Atomic O_NOFOLLOW + fstat size check (zero-copy bytes / inode-pinned stream)
    alt Pass-1 unsafe, oversized, locked, disallowed, text-binary mismatch, or unsupported archive
        EA->>OUT: Pass-1 rejection reason + hint provenance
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
                EA->>EA: Pass-2 Normative Table 1 check (reject nested compression)
            end
        end
        alt Pass-2 rejected (nested wrapper, bomb, disallowed, mismatch)
            EA->>OUT: Pass-2 rejection + merged provenance
            OUT-->>EA: ExtractionFailure
        else Admitted stream + inner hints
            EA->>FE: Dispatch verified stream and merged hints
            opt Archive, OOXML, XML, or HTML security parse
                FE->>SEC: Streaming ZIP / hardened lxml.etree / strict byte decode
                SEC-->>FE: Validated streams or security failure
            end
            alt Extractor security or parse failure
                FE-->>EA: Typed failure diagnostic + available provenance
                EA->>OUT: Build terminal ExtractionFailure
                OUT-->>EA: ExtractionFailure
            else Extractor succeeded
                FE-->>EA: Primitives + EmbeddedArtifacts (SHA-256) + unexpanded gaps + extractor provenance
                EA->>OUT: Merge Pass-1/2 + extractor provenance, evaluate Normative Table 2
                alt Unusable under fail_on_unusable
                    OUT-->>EA: ExtractionFailure (zero synthetic body)
                else Admitted (usable, partial, needs_ocr, needs_render)
                    OUT-->>EA: Document + requested SerializedView (Framing excluded from spans)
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
            EA->>FE: PDF Extractor reads attachment stream via pypdf preflight
            FE-->>EA: Bounded attachment bytes (or access/filter failure)
        else HTML iframe srcdoc locator
            EA->>FE: HTML Extractor decodes and resolves srcdoc payload
            FE-->>EA: Bounded srcdoc bytes (or decode failure)
        end
        EA->>SEC: Verify member byte cap and expected_sha256 digest
        SEC-->>EA: Digest verified bytes or ExtractionFailure
        EA-->>C: Bounded member bytes for caller-owned Hop-2 extract(...)
    end
```

2. **PDF preflight-before-extract and non-decompression order (`ADR-001`, `ADR-004`, `SC-05`, `SC-17`):** Enforces `pypdf` (`cryptography`) access, filter, decoded stream cap, `/StrikeOut`, `/CropBox`, and undecoded image-XObject inspection *before* `pypdfium2` extracts digital text, returning typed failure diagnostics or extracted domain primitives cleanly back to `Entry and Admission` with zero rendering or OCR/VLM execution.

```mermaid
sequenceDiagram
    participant EA as Entry and Admission
    participant PDF as PDF Extractor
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
            PDF-->>EA: Units, PageRecords, EmbeddedArtifacts, CoverageGaps, owner_permissions_notice
        end
    end
```

---

## Runtime placement, trust boundaries, and model accounting

- **Runtime placement:** All five components run in-process inside the caller's Python runtime (`requires-python >= 3.11`) or short-lived single-invocation CLI process. Large `.zip` archives and `XLSX` worksheets stream from the inode-pinned file handle via `zipfile` and `lxml.etree.iterparse` (`OPD-2`) without copying `267 MB` archives into Python heap (`<= 128 MiB` budget), with zero daemon servers, zero child subprocesses (`REQ-001-014`), zero persistent storage/databases/caches (`Exclusion #1`), and zero stateful Hop-2 temporary files.
- **Explicit model coverage accounting (`models.md` Priorities 1–9):**
  - Included or reused: Priority 2 (`C4Context`), Priority 1 (acyclic Component `flowchart`), Priority 3 (11-concept Domain-to-Component ownership mapping reusing `REQUIREMENTS-001`'s `classDiagram`), Priority 4 (reusing `REQUIREMENTS-001`'s Normative Pass-1/Pass-2 `flowchart`), Priority 5 (2 order-critical `sequenceDiagram`s), Priority 8 (reusing `REQUIREMENTS-001` Normative Tables 1 & 2).
  - Justifiably omitted (`n/a`): Priority 6 (`stateDiagram-v2` — calls and Hop-2 `extract_member` are stateless single-shot operations with no persisted session lifecycle), Priority 7 (`C4Deployment` — embedded library/CLI running in caller host with zero subprocesses or network nodes), and Priority 9 (`timeline` — offline batch extraction with no protocol deadline state machine).

### Core trust boundaries

1. **Filesystem and size-cap atomic boundary (`Entry and Admission`):** Opens paths once via POSIX `O_NOFOLLOW | O_NONBLOCK` and verifies `S_ISREG` plus `st_size <= max_input_bytes` via `fstat(fd)` *before* reading, keeps raw `bytes` zero-copy after `len <= max_input_bytes`, and uses the inode-pinned descriptor or immutable stream across `pypdf`/`pypdfium2` and streaming containers so swaps or oversized files never cause TOCTOU or unbounded allocation.
2. **Container, encoding & XML parser boundary (`Hardened Container and Markup Security`):** Enforces real streaming decompressed byte/ratio bounds, ZIP entry path/symlink/collision rejection, archive-wide encryption failure, centralized Hop-2 SHA-256 verification, strict pre-parse HTML decoding without `\ufffd`/UTF-16 spoofing, and DTD/XXE prevention (`<!DOCTYPE>` blocked in OOXML/XML; network-off public prologs admitted in HTML/XHTML).
3. **PDF stream & non-decompression boundary (`PDF Extractor`):** Keeps image XObject streams undecoded during preflight (`SC-05`), unlocks owner-only PDFs cleanly, excludes `/StrikeOut` and off-`/CropBox` text, and forbids any page rendering or OCR/VLM execution (`ADR-004`).
4. **HTML container-role & fail-safe boundary (`HTML and iXBRL Extractor`):** Separates semantic chrome (`<footer>`, `<nav>`, `<aside>`) and standalone regulatory distribution attribution disclaimers (`ADR-003`) from substantive prose/tables *before* prose serialization, failing safe to undecoded `obfuscated_contact` (`partial`) whenever classification or hex decoding is ambiguous.
5. **Metadata & projection span boundary (`Outcome Classification, Domain Model, and Projection`):** Untrusted author metadata never overwrites computed telemetry (`DocumentMetadata`), deleted revisions and hidden parts remain excluded from clean default projections with disclosure notices, and synthetic framing stays strictly outside UTF-8 source-content span offsets.

---

## Technology authority and open design decisions

| Main Technology | Architectural Role & Owned Scope | Governing Authority | Status | Explicitly Excluded Alternatives (`ADR-001`–`ADR-004`) |
|---|---|---|---|---|
| `pypdf` + `cryptography` | PDF security/structure preflight: AES-256/RC4 access, filter allowlists, undecoded image scan, `/StrikeOut`, `/CropBox`, `/EmbeddedFiles`, Form-XObject metadata | [ADR-001](../decisions/adr-001-pdf-extraction-stack.md) | `accepted` | Plain `pypdf` text extraction (`109/114` checks, `/CropBox` & StrikeOut failures); `PyMuPDF` (`AGPL-3.0`) |
| `pypdfium2` | Post-preflight digital PDF text & coordinate extraction; zero page rendering or OCR | [ADR-001](../decisions/adr-001-pdf-extraction-stack.md), [ADR-004](../decisions/adr-004-pdf-visual-omission-triage-policy.md) | `accepted` | `pdftotext` (`GPL-2.0`/subprocess), `kreuzberg`, `opendataloader-pdf` (JVM crashes), `pdfplumber`, `pdfminer.six`, `pymupdf4llm`, `markitdown`, `docling`, OCR/VLMs (`ocrmac`, `docling-layout-heron`, `RapidOCR`, `tesseract`, MLX VLMs) |
| `lxml` (`lxml.html`) | Pre-decoded HTML/XHTML/iXBRL DOM traversal (static dynamic-HTML patterns, SSR, shadow DOM, `iframe srcdoc`, iXBRL facts) | [ADR-002](../decisions/adr-002-html-and-ooxml-parsing-stack.md) | `accepted` | `selectolax`, `resiliparse`, `beautifulsoup4`, `markdownify`, `html5lib`, `justhtml`, `trafilatura`, `readability-lxml`, `markitdown`, `kreuzberg` |
| `lxml` (`lxml.etree` + `iterparse`) | Hardened OOXML (`DOCX`, `PPTX`), standalone XML, and single-pass streaming `XLSX` parser (XXE/DTD/network off) | [ADR-002](../decisions/adr-002-html-and-ooxml-parsing-stack.md) | `accepted` | `python-docx`, `openpyxl`, `python-calamine`, `python-pptx`, `mammoth`, `markitdown`, `kreuzberg` |
| Python stdlib (`zipfile`, `gzip`, `bz2`, `lzma`, POSIX `os`/`stat`, `argparse`) | Single-stream unwrap, hardened streaming ZIP checks, flat `.zip` inventory, Hop-2 ZIP/OOXML reads, SHA-256 checks, regular-file safety, thin CLI | [REQUIREMENTS-001](../requirements/requirements-001-document-extraction.md), [ADR-002](../decisions/adr-002-html-and-ooxml-parsing-stack.md) | `accepted` | External `.rar`/`.tar` binaries; stateful temp caches; `[cli]` corpus cache in bootstrap `README.md` |
| Pure-Python `data-cfemail` XOR codec | Boilerplate-scoped Cloudflare contact decode (semantic chrome landmarks + standalone regulatory disclaimers) with fail-safe omission | [ADR-003](../decisions/adr-003-html-contact-obfuscation-policy.md) | `accepted` | Global `data-cfemail` decode (breaks `TF-68`); uniform gap-only across NSM disclaimers |

### Open downstream design parameters (`docs/designs/`)

- **`OPD-2` numeric limits:** Exact default spreadsheet row/cell truncation budgets and opt-in streaming thresholds (dependency `lxml.etree.iterparse` over `zipfile` streams is settled in `ADR-002`).
- **`OPD-3` projection defaults:** Default plain-text table layout formatting, default `utf8_bytes` vs `unicode_codepoints` span coordinate basis, and numeric chrome-filtering thresholds for `primary_article`.
- **`OPD-4` framework script JSON:** Allowlisted opt-in script JSON payload types beyond JSON-LD, byte caps, and `DocumentMetadata` vs `RecordTree` field mapping.
- **Format-level design mechanics:** Exact `64 MiB`/`2,000,000`-byte/`<= 2px`/tile numeric heuristics noted in `ADR-001` benchmarks, `ADR-003` DOM disclaimer-matching predicates and `DocumentMetadata` decode provenance field names, and unified `EmbeddedArtifact` locator representation across `.zip`, OOXML embeddings, PDF `/EmbeddedFiles`, and HTML `iframe srcdoc`.
- **Verification & bootstrap alignment deferred from `REQUIREMENTS-001`/`ADR-004`:** Updating `tests/evaluation/catalog_real_world.py`'s `14` pre-alignment `TD-1-PDF` `expected_outcome="usable"` entries (`evaluation-suite.md` `OPD-1` note) alongside design/implementation, and replacing bootstrap `README.md`/`src/doc_extract/cli.py` placeholders upon design acceptance (`Explicit Exclusion #5`).

---

## Architecture verification and dependency order

Downstream technical design and implementation follow strict authority-first dependency ordering:

1. **Wave 1 — Core domain, admission, security & outcome foundation (prerequisite for all extractors):** Finalize shared Wave-1 domain primitives (`Document`, `ExtractionFailure`, `DocumentMetadata`, `PageRecord`, `DocumentPart`, `ContentUnit`, `ContextAttachment`, `EmbeddedArtifact`, `StructuredFact`, `CoverageGap`, `SerializedView`), `Entry and Admission Boundary` (`O_NOFOLLOW` + `fstat` size-before-read, Pass-1/Pass-2 Normative Table 1, Hop-2 orchestration), `Hardened Container and Markup Security Layer` (including `.zip`/OOXML `embeddings/` Hop-2 extraction and shared SHA-256 + bound verification), and centralized Normative Table 2 classification.
2. **Wave 2 — Independent format extractors (depend strictly on Wave 1 domain primitives and shared security only; zero cross-extractor or Wave-3 imports):** Implement PDF Extractor (`pypdf` preflight -> `pypdfium2`, plus `/EmbeddedFiles` Hop-2 provider), HTML/iXBRL Extractor (`lxml.html` + `ADR-003`, plus `iframe srcdoc` Hop-2 provider), OOXML/XML Extractor (`lxml.etree` + streaming XLSX `iterparse` generating Hop-1 embedding descriptors for Wave-1 Hop-2 reads), and Plain-Text/ZIP Inventory Extractor in any order against `TD-1`..`TD-6`.
3. **Wave 3 — Projections, CLI & repository alignment:** Finalize `SerializedView` projectors (`OPD-3`, framing-free UTF-8 spans), wire `Thin CLI Adapter` over Wave-1 `extract`, update bootstrap `README.md` / `AGENTS.md` (`Explicit Exclusion #5`), and align the `14` `TD-1-PDF` `catalog_real_world.py` / `evaluation-suite.md` outcomes tracked in `ADR-004`.

**Architectural verification obligations:** Every downstream design and implementation milestone must verify acyclic module dependencies matching the component DAG above, zero un-ADR'd main dependencies, strict preservation of `Explicit Exclusions #1`–`#5` (no corpus caches, subprocesses, rendering, OCR, auto-recursion, or visual-triage hooks), and full four-layer diagram checks (semantic fidelity, `check_mermaid.py --acyclic` + `check_artifact.py --cross-check`, Layer 3 visual inspection, and target Markdown rendering).
