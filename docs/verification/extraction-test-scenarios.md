# Extraction Behavioral Test Scenarios

Non-governing behavioral verification suite accompanying [REQUIREMENTS-001](../requirements/requirements-001-document-extraction.md). All empirical corpus statistics, XML or HTML tag edge cases, binary quirks, and safety failure modes discovered across the five consumer repositories live here as concrete **Given / When / Then** scenarios linked directly to requirements (`REQ-001-001` through `REQ-001-014`).

## 1. Input Safety, Resource Bounds, and Encoding

- **SC-01 (`Verifies: REQ-001-001`). Regular-file safety rejects symlinks and special files.**
  - *Given:* A filesystem path pointing to a symbolic link, directory, FIFO pipe, or device node rather than a regular file (`O_NOFOLLOW`, `O_NONBLOCK`, `S_ISREG` contract in `agentic-skills/tools/doc-extract/doc_extract.py`).
  - *When:* Caller passes the path to `doc-extract`.
  - *Then:* Opening rejects the path atomically without dereferencing the symlink or blocking on special files and returns `ExtractionFailure`.

- **SC-02 (`Verifies: REQ-001-002`). Compressed archive bomb with forged central-directory size headers.**
  - *Given:* A ZIP container whose central directory claims small uncompressed member sizes while actual compressed stream expansion exceeds the byte limit or expansion-ratio cap.
  - *When:* Caller inspects or extracts the container or invokes member byte extraction.
  - *Then:* `doc-extract` measures actual decoded bytes rather than trusting header declarations, aborts before exceeding the memory cap, and returns `ExtractionFailure`.

- **SC-03 (`Verifies: REQ-001-002`). Traversal, absolute, symlink, and duplicate archive paths.**
  - *Given:* A ZIP archive containing `../escape.txt`, drive-prefixed paths, NUL bytes, ZIP symlink entries, or case-insensitive colliding member names (`Report.xml` and `report.xml`).
  - *When:* `doc-extract` validates the archive path entries.
  - *Then:* Archive inspection rejects the container fail-closed with `ExtractionFailure`.

- **SC-04 (`Verifies: REQ-001-002`). XML DOCTYPE safety across OOXML and generic XML vs XHTML iXBRL.**
  - *Given:* (a) A DOCX `word/document.xml` or standalone generic XML (`<ExtractivesReport>`) containing a `<!DOCTYPE>` declaration or entity expansion, and (b) a valid ESEF iXBRL XHTML filing (`051a2c61...zip`) starting with `<!DOCTYPE html>` or XHTML W3C public prologs.
  - *When:* Both inputs are extracted with entity expansion and DTD network resolution disabled (`resolve_entities`, DTD loading, and network access turned off).
  - *Then:* Input (a) fails closed with `ExtractionFailure`, while input (b) admits cleanly without external DTD fetching.

- **SC-05 (`Verifies: REQ-001-002`). PDF stream filter allowlist scoped to decoded content streams.**
  - *Given:* (a) A PDF using disallowed custom or chain-bomb stream filters inside page content streams or `/ObjStm` objects exceeding cumulative 64 MiB decoded bounds (`SecurityEvidence`), and (b) a scanned PDF whose image XObjects use `/DCTDecode`, `/CCITTFaxDecode`, or `/JBIG2Decode`.
  - *When:* `doc-extract` extracts both PDFs under `signal_external_needs`.
  - *Then:* Input (a) fails closed with `ExtractionFailure`, while input (b) inspects raster XObject dictionary metadata without decompressing image pixel streams and classifies as `needs_ocr`.

- **SC-06 (`Verifies: REQ-001-003`). Strict UTF-8 plain text, narrow-charset mismatch fallthrough, single-byte fallback, and UTF-16 spoofing.**
  - *Given:* (a) Raw bytes claimed as plain text containing invalid UTF-8 sequences, (b) Bronze HTML (`26.6%` of scanned `MarketData` NSM filings) declaring `charset=us-ascii` while embedding raw UTF-8 `£` (`\xc2\xa3`), (c) HTML containing valid Windows-1252 (`cp1252`) single-byte characters that fail strict UTF-8 without NUL multi-byte patterns (`SecurityEvidence`), and (d) un-BOMed UTF-16 or UTF-32 byte patterns paired with a narrow 8-bit charset declaration.
  - *When:* `doc-extract` resolves encodings strictly (`errors="strict"`).
  - *Then:* Input (a) fails closed with `ExtractionFailure` without inserting `\ufffd` (`signal-works` regression avoided), input (b) falls through strictly to `UTF-8` recording the encoding mismatch in `DocumentMetadata` computed provenance, input (c) falls back cleanly to single-byte decoding with fallback provenance, and input (d) fails closed as `invalid_encoding` anti-spoof rejection.

## 2. Format Sniffing, Access State, Compression, and Archives

- **SC-07 (`Verifies: REQ-001-003`). Binary vs HTML hint mismatch admission and direct `extract_<format>()` fail-closed rejection.**
  - *Given:* `e93c247b...html` whose bytes begin with `%PDF-`, and `aib-original.pdf` containing WAF HTML bytes disguised with a `.pdf` hint, plus a plain `.zip` passed directly to `extract_docx()`.
  - *When:* Evaluated through Normative Table 1 via sniffing `extract()` vs direct typed `extract_<format>()` calls.
  - *Then:* Sniffing `extract()` dispatches `e93c247b...html` to the PDF adapter and `aib-original.pdf` to the HTML adapter with `hint_mismatch_notice` in `DocumentMetadata` computed provenance, whereas direct `extract_pdf(aib-original.pdf)`, `extract_html(e93c247b...html)`, and `extract_docx(plain.zip)` classify as `typed_target_mismatch` (`typed_format_mismatch_failure`) and fail closed as `ExtractionFailure`.

- **SC-08 (`Verifies: REQ-001-003`). Binary container hints backed by plain-text error pages.**
  - *Given:* Raw UTF-8 ASCII text `b"404 Not Found"` or `"Access Denied"` delivered with `declared_hint` set to PDF, DOCX, PPTX, XLSX, ZIP, or gzip (`incompatible_text_for_binary_hint`).
  - *When:* Normative Table 1 evaluates input category and hint alignment.
  - *Then:* `doc-extract` rejects the payload fail-closed (`reject_signature_mismatch`) rather than returning HTTP error prose as an extracted PDF (`SecurityEvidence`).

- **SC-09 (`Verifies: REQ-001-003`). Policy-disallowed formats including legacy binaries, macros, and disabled raw XML.**
  - *Given:* Legacy binary Word files (`.doc`, 34 files observed in NSM), macro-enabled office containers (`.docm`, `.pptm`, `.xlsm`), or standalone `<ExtractivesReport>` raw XML called via `extract()` (with `application/octet-stream`) or directly via `extract_xml()` when the caller disables standalone XML (`disallowed_by_policy`).
  - *When:* Evaluated through Normative Table 1 (`disallowed_by_policy`).
  - *Then:* All fail closed deterministically with `reject_disallowed_format`.

- **SC-10 (`Verifies: REQ-001-003`, `REQ-001-004`). Single-stream `.gz` unwrap across `extract()` and direct `extract_<format>()` calls.**
  - *Given:* (a) Gzipped extensionless HTML blobs (`55` of `415` sampled `MarketData` Bronze files starting with `\x1f\x8b`) called via `extract()` (with absent/`.gz` hint) or directly via `extract_html()`, (b) a `.gz`-wrapped owner-permissions PDF (`report.pdf.gz`) called via `extract()` or `extract_pdf()`, and (c) `report.pdf.gz` passed to `extract_html()`.
  - *When:* Normative Table 1 Pass 1 unwraps one bounded layer (`REQ-001-002` caps), consumes the `.gz` wrapper hint, and routes the unwrapped stream into Pass 2.
  - *Then:* Cases (a) and (b) succeed cleanly without spurious outer-extension mismatch warnings, returning extracted content with `compression_wrapper_notice` and (for (b)) `owner_permissions_notice` in `DocumentMetadata` computed telemetry, while case (c) fails closed at Pass 2 as `typed_target_mismatch` (`ExtractionFailure`).

- **SC-11 (`Verifies: REQ-001-004`). Single-stream `.gz` failure boundaries across Pass 2.**
  - *Given:* Four malformed or disallowed wrapped inputs: `.gz` containing a second `.gz` layer (`nested.html.gz.gz`), a gzip bomb exceeding the decompressed limit, a gzip-wrapped `.rar` (`archive.rar.gz`), and a gzip-wrapped `.tar` (`bundle.tar.gz`), invoked via either `extract()` or direct `extract_<format>()`.
  - *When:* Pass 1 unwraps at most one bounded layer and Pass 2 validates the inner payload.
  - *Then:* Nested gzip and bombs fail closed immediately without chaining decompression loops, while `.rar.gz` and `.tar.gz` route cleanly through Pass 2 to the typed `unsupported_archive` failure (`ExtractionFailure`).

- **SC-12 (`Verifies: REQ-001-004`, `REQ-001-011`, `REQ-001-012`). Flat single-hop `.zip` inventory for general and ESEF archives.**
  - *Given:* Both a general multi-file `.zip` containing a PDF plus HTML notice and an ESEF archive (`39d14aa8...zip` among 410 NSM ZIPs) bundling `META-INF/`, taxonomy schemas, canonical `reports/...-T01.html`, and duplicate `*_viewer.html`.
  - *When:* Extracted with zero automatic child parsing under either `fail_on_unusable` or `signal_external_needs`.
  - *Then:* `doc-extract` returns `partial` with `emit_archive_inventory` (never failing due to `fail_on_unusable`), populating single-hop `EmbeddedArtifact` descriptors tagging canonical report candidates vs `viewer_wrapper` plus unexpanded `CoverageGap`s.

- **SC-13 (`Verifies: REQ-001-004`). Zero-entry and partially password-encrypted `.zip` boundaries.**
  - *Given:* (a) A valid ZIP archive with zero member entries, and (b) a multi-file `.zip` containing one password-encrypted member alongside unencrypted members.
  - *When:* Processed by Normative Table 1 and Table 2.
  - *Then:* Archive (a) returns `partial` with zero `EmbeddedArtifact` descriptors and an empty-archive `CoverageGap`, while archive (b) fails closed cleanly at whole-archive level as `locked_or_unsafe` (`ExtractionFailure`).

- **SC-14 (`Verifies: REQ-001-004`). Proprietary `.rar` and unsupported archive rejection.**
  - *Given:* A valid `.rar` archive (RAR4 or RAR5 magic header) or `.tar` container passed directly or with a spoofed `.zip` extension.
  - *When:* Sniffed and admitted through Normative Table 1.
  - *Then:* `doc-extract` rejects the payload fail-closed with the distinct typed `unsupported_archive` failure (`ExtractionFailure`), invoking zero external binaries (`unrar` or `tar` shell-outs).

## 3. PDF Reading Order, Annotations, Pagination, and Spans

- **SC-15 (`Verifies: REQ-001-005`, `REQ-001-006`, `REQ-001-013`). Multi-column prospectus text and Markdown-free plain views.**
  - *Given:* Multi-column financial prospectus PDFs (`funding-data` EBRD corpus, 412 prospectuses) containing aligned key-value columns.
  - *When:* Projected as `SerializedView` with `plain_reading_order` (`ADR-009`).
  - *Then:* Column reading order preserves key-value alignment accurately and `plain_reading_order` contains zero injected Markdown headings (`#`) or emphasis (`**`) markers.

- **SC-16 (`Verifies: REQ-001-005`, `REQ-001-007`). Logical table continuity across physical PDF page breaks.**
  - *Given:* A financial prospectus PDF splitting one logical terms table across physical pages 7 and 8 (observed in ISIN `XS2213808863`) plus clauses spanning pages 2 to 4.
  - *When:* Mapped into physical `PageRecord`s and logical prose/table structures inside `PdfDocument`.
  - *Then:* The table remains one logical table linked cleanly across multiple `PageRecord` coordinates rather than splitting into two unrelated partial tables.

- **SC-17 (`Verifies: REQ-001-003`). Owner-permissions-only PDF admission vs user-password lock.**
  - *Given:* `48` of `49` NSM `/Encrypt` PDFs unlockable with an empty user password vs locked `16f84a38...pdf` requiring a non-empty user password.
  - *When:* Inspected through Normative Table 1.
  - *Then:* The 48 owner-permissions-only PDFs extract completely and record `owner_permissions_notice` provenance, while `16f84a38...pdf` fails closed with `ExtractionFailure`.

- **SC-18 (`Verifies: REQ-001-006`, `REQ-001-012`). Inline ~1% raster formulas, `StrikeOut` annotations, unit qualifiers, and tiled signatures.**
  - *Given:* (a) `11.2%` (46 of 412) EBRD PDFs embedding ~1% page-area inline raster SOFR formulas (ISIN `US29874QEU40`, page 12), `3.6%` (15 of 412) using `OMML` italic math glyphs with graphic fraction lines, `StrikeOut` over `"UK "` still present in underlying stream bytes (ISIN `XS3111903269`, page 1), and currency unit qualifiers (ISIN `XS3259376534`, page 11), plus (b) 90 identical micro-tiled signature images on page 5 (ISIN `XS3275333477`).
  - *When:* Extracted into `PdfDocument`, `CoverageGap`, and table attachments inside `Document`.
  - *Then:* Unique inline formula rasters and live `StrikeOut` annotations always emit `omission` `CoverageGap`s regardless of large-area thresholds (with struck `"UK "` excluded from default clean prose), unit qualifiers attach to owning tables, and the 90 repetitive signature tiles consolidate cleanly into a single `suppression_summary` gap.

- **SC-19 (`Verifies: REQ-001-012`, `REQ-001-013`). Watermark-masked scans and synthetic framing isolation on 494-page PDF.**
  - *Given:* (a) Image-only scanned PDF pages carrying only 10 to 30 characters per page of repeated watermarks or running headers, and (b) the 494-page Barclays prospectus (`SecurityEvidence`) serialized with synthetic `[Page 464]\n` structural banners.
  - *When:* Classified via Normative Table 2 and projected with UTF-8 source-content spans.
  - *Then:* Input (a) classifies conservatively as `needs_ocr` (`signal_external_needs`) or `failed_unusable` (`fail_on_unusable`) without injecting `"[No text extracted]"`, and input (b) keeps `[Page 464]\n` synthetic banners outside source-content UTF-8 `[0:10]` spans and page extents (`contracts.py`).

## 4. DOCX Structure, Revisions, and Attachments

- **SC-20 (`Verifies: REQ-001-006`). Section-scoped headers with inverted part numbers, tables, and 6 parity slots.**
  - *Given:* Multi-section DOCX (`two-sections.docx`, `SecurityEvidence`) where `word/header2.xml` binds to Section 1 (`"Amounts in pence"`) and `word/header1.xml` binds to Section 2 (`"Amounts in pounds"`), alongside tables (`11.3%` of NSM DOCXs) and text boxes (`23.2%`) inside headers and footers across `default`, `first_page`, and `even_page` parity plus `is_linked_to_previous`.
  - *When:* Extracted into section structures and header/footer attachments inside `DocxDocument`.
  - *Then:* Each header or footer table binds strictly to its logical owning section by OOXML section relationship (ignoring `header1`/`header2` archive naming order), preserving nested table cells cleanly.

- **SC-21 (`Verifies: REQ-001-006`, `REQ-001-013`). Tracked revisions (`w:ins` and `w:del`) separation.**
  - *Given:* `a2a8b5c4...docx` containing 1,011 `w:ins` insertions and 457 `w:del` deletions.
  - *When:* Extracted into `Document` and projected into default `plain_reading_order` and `markdown` `SerializedView`s.
  - *Then:* `w:ins` text appears in current flow with revision metadata, while `w:del` deleted prose stays flagged in core provenance and excluded from clean default projections with disclosure notices.

- **SC-22 (`Verifies: REQ-001-006`, `REQ-001-007`). `mc:AlternateContent` deduplication, nested cell tables, and footnote separators.**
  - *Given:* `1b0d6b54...docx` duplicating 56 text boxes across `mc:AlternateContent` (`Choice` and `Fallback`), nested tables inside parent table cells, and `handout.docx` containing structural `separator` (`id=-1` and `0`) footnotes inside `word/footnotes.xml`.
  - *When:* Parsed into structured blocks, nested tables, and footnote attachments inside `DocxDocument`.
  - *Then:* Duplicate `AlternateContent` branches collapse into one occurrence (`Choice`), nested table cells retain inner nested tables (`ADR-0023`), and separator boilerplate drops without emitting false footnote noise.

- **SC-23 (`Verifies: REQ-001-011`). Embedded Excel workbooks in DOCX and PDF `/EmbeddedFiles` attachments.**
  - *Given:* (a) `dc4b0b18...docx` containing 12 charts and 4 embedded `.xlsx` files under `word/embeddings/`, and (b) a PDF carrying embedded file specifications under `/EmbeddedFiles`.
  - *When:* Extracted under single-hop flat extraction.
  - *Then:* `doc-extract` extracts the host DOCX or PDF content and charts alongside anchored `EmbeddedArtifact` descriptors (`embedded_document_not_expanded` gaps) without opening or parsing child files internally.

## 5. PPTX Read-Only Presentations

- **SC-24 (`Verifies: REQ-001-005`, `REQ-001-008`, `REQ-001-012`). Visible slides, hidden slides, display labels, and 0-slide masters.**
  - *Given:* (a) `golden.pptx` mixing visible slides, `show="0"` hidden slides, and `slide10.xml` displaying `'9'`, and (b) zero-slide master template `ebrd-master.pptx` (`Words=2974` in masters and layouts).
  - *When:* Extracted via read-only PPTX inspection and classified under Normative Table 2 across empty-static policies.
  - *Then:* Slide storage order index stays separate from author display label (`'9'`) while preserving `hidden` visibility cleanly, and `ebrd-master.pptx` yields `usable` when `allow_empty_static = true`, `failed_unusable` when `allow_empty_static = false` with `fail_on_unusable`, and `partial` (suppressing synthetic body with empty-static notice) when `allow_empty_static = false` with `signal_external_needs`.

- **SC-25 (`Verifies: REQ-001-008`, `REQ-001-011`). Grouped shapes, master chrome, speaker notes, and native charts with `.xlsx` embeddings.**
  - *Given:* Nested `<p:grpSp>` grouped shapes, repeated master and layout placeholder chrome, speaker notes (`deck-builder/scripts/deliver.py`), and native PPTX chart XML backed by `ppt/embeddings/*.xlsx`.
  - *When:* Extracted into `PptxDeck` structures and `Document.embedded_artifacts`.
  - *Then:* Recursive groups flatten cleanly in slide reading order, master boilerplate isolates from slide-authored text, speaker notes bind cleanly to each slide, chart categories and series extract directly, and backing `.xlsx` files expose single-hop `EmbeddedArtifact` descriptors.

- **SC-26 (`Verifies: REQ-001-008`, `REQ-001-012`). Paired PNG+SVG icon consolidation, underline color emphasis, and diagram topology gaps.**
  - *Given:* `golden.pptx` containing 54 co-located PNG and SVG Lucide icon pairs, `<a:uFill>` color underlines tied to Slide 12 legends, unattached `<p:cxnSp>` connectors and `<a:custGeom>` feedback loops (`observable-work-draft.pptx` Slide 2, `golden.pptx` Slides 6 and 8), and SmartArt graphics.
  - *When:* Normalized into text spans, visuals, and gaps.
  - *Then:* Co-located PNG+SVG pairs consolidate into single visual units without flooding omission warnings, underline color attributes survive on spans, and SmartArt or unattached connectors record unextracted topology `CoverageGap`s.

- **SC-27 (`Verifies: REQ-001-013`). Stale `docProps/app.xml` metadata and dangling section lists.**
  - *Given:* `golden.pptx` carrying stale `app.xml` slide counts (`Slides=14`), mismatched declared titles, and dangling `<p14:sectionLst>` IDs (`deck-builder2`).
  - *When:* Populating declared properties vs computed telemetry inside `DocumentMetadata`.
  - *Then:* Untrusted declared properties stay isolated from computed telemetry, which reports actual measured counts alongside staleness warning disclosures.

## 6. XLSX Spreadsheets and Enterprise Labels

- **SC-28 (`Verifies: REQ-001-007`). Formulas, literals, unrendered locales, leading-zero strings, sentinels, and epochs.**
  - *Given:* Workbooks containing unexecuted formula `=10/200` formatted `5%` next to literal `0.05` formatted `£0.05`, text `"00123"` vs integer `123`, explicit `"Not Applicable"` strings vs blank or merged cells, unrendered locale cells (`unrendered` display basis), and Excel `1900` date serial `60` vs `1904` epoch workbooks (`SecurityEvidence` `ADR-0023`).
  - *When:* Extracted into `XlsxWorkbook` sheets and typed cells without evaluating formulas (preserving raw formulas alongside cached values).
  - *Then:* Formula text, cached value, cell value type, raw format pattern, display basis, sentinel strings, and epoch distortion flags (`1900` fictitious leap day serial `60`) stay completely intact.

- **SC-29 (`Verifies: REQ-001-005`, `REQ-001-007`, `REQ-001-013`). Sheet visibility (`visible`, `hidden`, `very_hidden`) and comments.**
  - *Given:* Workbook `ecdbcd03...xlsx` containing 17 XML `veryHidden` sheets, `4fdd79f2...xlsx` with hidden rows and columns, plus legacy notes and Excel 365 threaded comments.
  - *When:* Extracted into `Document` and projected into default `SerializedView`s.
  - *Then:* Core `Document` preserves all three visibility states (`visible`, `hidden`, `very_hidden`) and attaches comments to exact cell coordinates, while default readable projections suppress `hidden` and `very_hidden` sheets with explicit disclosure notes.

- **SC-30 (`Verifies: REQ-001-002`, `REQ-001-007`, `REQ-001-013`). Oversized `<dimension>` tags, 1.52M-cell scale, and governance labels.**
  - *Given:* Workbooks carrying inflated `<dimension ref="A1:XFD1048576"/>` bounds, huge `lse-instrument-list-82.xlsx` (`1.52M` cells in sheets 7 and 8 with `55.1%` of NSM workbooks having >10 MB sheets), trailing blank columns, and `LabelInfo.xml` or Boldon James sensitivity custom XML.
  - *When:* Processed under configurable scale caps (`OPD-2`).
  - *Then:* Inflated dimension headers are ignored, unbounded trailing blanks trim cleanly, exceeded cell caps record explicit `budget_limit` `CoverageGap`s cleanly, and sensitivity labels map into `DocumentMetadata` governance labels.

## 7. ESEF / iXBRL Tagged Financial Facts

- **SC-31 (`Verifies: REQ-001-009`). Signed, scaled, and fixed-zero `ix:nonFraction` telemetry.**
  - *Given:* ESEF filing `051a2c61...zip` containing `<ix:nonFraction scale="6" sign="-">` without visual minus signs, two distinct tagged numbers inside one table cell, and 8,078 `ixt*:fixed-zero` transforms displaying visual dash glyphs representing `0`.
  - *When:* Parsed into `StructuredFact` overlays anchored to target units and cells.
  - *Then:* Every `StructuredFact` preserves exact base-10 scale factor, sign attribute, `fixed-zero` transform semantics, and per-fact span bindings without losing negative signs or dropping zeros.

- **SC-32 (`Verifies: REQ-001-009`). Long `ix:continuation` chains, `<ix:hidden>` facts, and `<ix:exclude>` subtrees.**
  - *Given:* iXBRL documents splitting multi-block narratives via up to `3,817` `ix:continuation` fragments, storing declarations inside `<ix:hidden>` or `<ix:header>`, and nesting `<ix:exclude>` noise inside tagged blocks.
  - *When:* Reassembling `StructuredFact` chains and projecting primary text.
  - *Then:* Ordered continuation chains stitch deterministically, hidden header facts segregate cleanly from visible prose flow, and `<ix:exclude>` subtrees never leak into fact values.

## 8. Static HTML and Script-Heavy Pages

- **SC-33 (`Verifies: REQ-001-010`, `REQ-001-012`). React Streaming SSR and 3-way `<noscript>` classification.**
  - *Given:* (a) Ticker RNS announcement `94314ad5...` storing 96% of body text (9,630 vs 367 characters) inside `<div hidden id="S:8">` paired with fallback `<template id="B:*">`, (b) an unhydrated Streaming SSR shell containing placeholder `"Loading..."` inside `<template id="B:*">` without `<div hidden id="S:*">`, and (c) three `<noscript>` patterns: `6ix` full article index inside `<noscript>`, Cloudflare or Wayback `"Please enable JavaScript"` gates, and Investegate 0x0 Google Tag Manager `<noscript>` tracking pixels.
  - *When:* Analyzed strictly statically (zero script execution).
  - *Then:* Case (a) extracts `<div hidden id="S:8">` cleanly while discarding ordinary `[hidden]` UI chrome. Case (b) and Cloudflare or Wayback JS gates classify conservatively as `needs_render` (or `failed_unusable` under `fail_on_unusable`). `6ix` `<noscript>` content extracts as substantive fallback prose, and 0x0 GTM `<noscript>` pixels suppress cleanly without false text.

- **SC-34 (`Verifies: REQ-001-010`). Shadow DOM extraction vs closed or inert `<template>` exclusion.**
  - *Given:* HTML containing `<template shadowrootmode="open">` (14.5 KB Block Energy content) and `[data-se-open-shadow-root]`, alongside `<template shadowrootmode="closed">` and inert `<template>` blocks referenced by page scripts.
  - *When:* Extracted statically (`html_shell.py`).
  - *Then:* Open declarative and serialized shadow trees extract into `HtmlDocument` regions cleanly, while closed and inert `<template>` blocks are excluded with omission notices when script-referenced.

- **SC-35 (`Verifies: REQ-001-010`, `REQ-001-011`, `REQ-001-013`). Landmarks, passive JSON meta, inline frames, and pre-rendered DOM boundaries.**
  - *Given:* (a) An article HTML page with `<nav>`, footer chrome, author and published date tags, and `<script type="application/ld+json">` (`signal-works`), (b) tracking 1x1 `<iframe>`s (`84.6%` of NSM HTMLs) vs content `<iframe srcdoc="...">` frames, and (c) Playwright `browser_rendered_dom` (`Cadogan` `exact-rendered.html`) containing an undismissed cookie banner and `"No results match your search criteria"` caused by blocked XHR or CORS requests, or a Medium `"Member-only story"` paywall.
  - *When:* Extracted into `Document`, `DocumentMetadata`, `EmbeddedArtifact`, and `SerializedView`.
  - *Then:* Core `HtmlDocument` retains all semantic landmark and article content while `primary_article` filters navigation chrome cleanly. JSON-LD and author and published fields populate declared metadata inside `DocumentMetadata` (zero script execution), `<iframe srcdoc>` detaches as a single-hop `EmbeddedArtifact`, upstream `browser_rendered_dom` caveats propagate cleanly, and cookie assent, empty-search, and paywall admissibility gates remain outside `doc-extract` for callers.

- **SC-36 (`Verifies: REQ-001-010`, `REQ-001-012`). Cloudflare `data-cfemail` gaps vs boilerplate chrome decode, and fixed-canvas `pdf2htmlEX` archives.**
  - *Given:* HTML filings with Cloudflare `data-cfemail` obfuscated addresses (`85.4%` of NSM HTMLs, appearing both inside footer distribution disclaimers and in substantive document body paragraphs) and fixed-canvas `pdf2htmlEX` pages (archives up to 363.9 MB like `bd045912...zip`) holding `<div id="pf1">` pages, 80% to 98% base64 font and image blobs, and kerning `<span class="_ _0">` tokens.
  - *When:* Processed under static HTML cleanup (`ADR-003` policy).
  - *Then:* Substantive body `data-cfemail` spans remain undecoded and emit explicit `obfuscated_contact` `CoverageGap`s instead of silent `[email protected]` corruption (`TF-68`), while non-substantive footer or regulatory disclaimer boilerplate `data-cfemail` spans decode deterministically with computed provenance without downgrading intact filings to `partial` (`RW-04-05`, `RW-04-08`, `RW-04-09`, `RW-04-13`, `RW-04-14`); meanwhile `pdf2htmlEX` base64 bloat strips cleanly with stripped-asset accounting, `<div id="pf...">` pagination mapping into `PageRecord`s, and kerning spans reconstructing whole words.

## 9. Caller-Pull Member Extraction Security, Determinism, and Offline Boundaries

- **SC-37 (`Verifies: REQ-001-002`, `REQ-001-011`). Bounded member byte retrieval refuses second-hop hazards.**
  - *Given:* Caller invokes bounded member byte retrieval on an `EmbeddedArtifact` identifier matching (a) a valid `.xlsx` embedding, PDF `/EmbeddedFiles` payload, or canonical ESEF `.xhtml` entry, (b) a member whose decompressed stream triggers ZIP bomb limits, (c) a traversal or symlink entry, (d) an encrypted member, or (e) a nonexistent artifact identifier.
  - *When:* Bounded member byte retrieval runs.
  - *Then:* Case (a) returns exact verified member bytes matching the hop-1 SHA-256 digest, while cases (b) through (e) fail closed cleanly without unpacking malicious payloads or dereferencing links.

- **SC-38 (`Verifies: REQ-001-001`, `REQ-001-014`). Byte determinism, exhaustive accounting, and strict offline execution.**
  - *Given:* Any admitted PDF, DOCX, PPTX, XLSX, HTML, ESEF ZIP, `.gz` stream, or XML payload containing external `http`, `https`, or `file` URIs, SVG and image hrefs, `XS2438631710` 1,564 sub-word PDF links, and `.rels` `TargetMode="External"` pointers.
  - *When:* Extracted twice under isolated network-blocked and offline environments.
  - *Then:* `doc-extract` initiates zero network connections, zero subprocesses, and zero local reads on external targets, preserves passive URIs purely as span and reference metadata, accounts exhaustively for all significant input structures across format-native payloads, metadata, suppressions, artifacts, and gaps, and emits byte-identical output across both runs.

## Source Corpus Provenance

All empirical paths excluded `archive/` and `skills/**/evaluations/`.

| Repository / Subsystem | Branch and Commit SHA | Inspected Source Paths |
| :--- | :--- | :--- |
| `agentic-skills` | `main` @ `d95b8238d0291fa7a7ad6c03f2707a92f1e22276` | `agentic-skills/tools/doc-extract/doc_extract.py`, `agentic-skills/skills/data-engineering/infer-document-schema/references/document-extraction.md`, `agentic-skills/skills/personal-productivity/deck-builder/scripts/extract_docx.py`, `agentic-skills/skills/personal-productivity/deck-builder/scripts/dump_deck.py`, `agentic-skills/skills/personal-productivity/deck-builder/scripts/deliver.py` |
| `deck-builder2` | `cleanup-obsolete-material` @ `394a462af80c2f15a837044625fc237c54e79ffc` | Working-tree presentation fixtures alongside committed `handout.docx` (`observable-work-draft.pptx`, `golden.pptx`, `ebrd-master.pptx`, `handout.docx`) |
| `llm-quant-factory` (`MarketData`) | `ae8c9cc67813359c862d9b71c79af3d79462e546` (`main` @ `ed8032b7a3a7339054f306aff818be97468f0b02`) | `MarketData/src/marketdata/fca_nsm/text_extract.py`, `MarketData/docs/adr/0048-historical-notice-pdf-text-extraction.md`, Bronze NSM corpus (`37,068` HTMLs, `2,062` PDFs, `410` ZIPs, `168` DOCXs, `34` DOCs, `127` XLSXs, `108` XHTMLs, `24` XMLs, `30,847+` extensionless blobs) |
| `llm-quant-factory` (`SecurityEvidence`) | `ae8c9cc67813359c862d9b71c79af3d79462e546` (`main` @ `ed8032b7a3a7339054f306aff818be97468f0b02`) | `SecurityEvidence/src/security_evidence/gateway/extraction.py`, `html_shell.py`, `pdf_extract.py`, `SecurityEvidence/docs/adr/0021-document-extraction-libraries.md`, `SecurityEvidence/docs/adr/0023-document-conversion-by-format.md`, `SecurityEvidence/docs/research/adr-0021-extraction-options.md`, `SecurityEvidence/docs/design/design-007-single-adaptive-agent-continuity-assessment.md` (`404` HTML blobs, `67` route receipts, Barclays 494p & Seplat 508p PDFs, `two-sections.docx`) |
| `funding-data` | `main` @ `769cd761fe9c3ac1e650c90895d2a46d0576e4ad` | `funding-data/backend/src/funding_data/extract/pdf.py`, `funding-data/docs/adr/009-tier3-only-reading-order-text.md`, `funding-data/.planning/spikes/008-pdf-extraction-methods-comparison/REPORT.md` (`412` EBRD PDFs plus `tiny.pdf`) |
| `signal-works` | `fix/audit-improvements` @ `f8e20e613e4d4e5113fe9bd6e8b1cfe5c7010974` | `signal-works/src/signal_works/content_types/article_download.py`, `signal-works/src/signal_works/metadata/metadata_lookup.py` |
