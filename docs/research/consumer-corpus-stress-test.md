# Consumer Codebase Baseline and Corpus Stress-Test Findings

Non-governing empirical baseline supporting [REQUIREMENTS-001](../requirements/requirements-001-document-extraction.md). This note captures repository evidence, measured fixture statistics, format-level tag quirks, and low-level encoding or archive mechanics observed across the five consuming codebases so `REQUIREMENTS-001` can stay at product requirement level without omitting implementation traps discovered during stress testing.

## 1. Inspected Repositories and Pinned Evidence Baselines

All empirical findings below exclude `archive/` and `skills/**/evaluations/` paths.

| Repository / Subsystem | Branch and Commit SHA | Inspected Source Paths |
| :--- | :--- | :--- |
| `agentic-skills` | `main` @ `d95b8238d0291fa7a7ad6c03f2707a92f1e22276` | `agentic-skills/tools/doc-extract/doc_extract.py`, `agentic-skills/skills/data-engineering/infer-document-schema/references/document-extraction.md`, `agentic-skills/skills/personal-productivity/deck-builder/scripts/extract_docx.py`, `agentic-skills/skills/personal-productivity/deck-builder/scripts/dump_deck.py`, `agentic-skills/skills/personal-productivity/deck-builder/scripts/deliver.py` |
| `deck-builder2` | `cleanup-obsolete-material` @ `394a462af80c2f15a837044625fc237c54e79ffc` | Stress-tested presentation and document fixtures (`observable-work-draft.pptx`, `golden.pptx`, `ebrd-master.pptx`, `handout.docx`) |
| `llm-quant-factory` (`MarketData`) | `ae8c9cc67813359c862d9b71c79af3d79462e546` (`main` @ `ed8032b7a3a7339054f306aff818be97468f0b02`) | `MarketData/src/marketdata/fca_nsm/text_extract.py`, `MarketData/docs/adr/0048-historical-notice-pdf-text-extraction.md`, Bronze NSM corpus scans |
| `llm-quant-factory` (`SecurityEvidence`) | `ae8c9cc67813359c862d9b71c79af3d79462e546` (`main` @ `ed8032b7a3a7339054f306aff818be97468f0b02`) | `SecurityEvidence/src/security_evidence/gateway/extraction.py`, `html_shell.py`, `pdf_extract.py`, `SecurityEvidence/docs/adr/0021-document-extraction-libraries.md`, `SecurityEvidence/docs/adr/0023-document-conversion-by-format.md`, `SecurityEvidence/docs/research/adr-0021-extraction-options.md`, `SecurityEvidence/docs/design/design-007-single-adaptive-agent-continuity-assessment.md` |
| `funding-data` | `main` @ `769cd761fe9c3ac1e650c90895d2a46d0576e4ad` | `funding-data/backend/src/funding_data/extract/pdf.py`, `funding-data/docs/adr/009-tier3-only-reading-order-text.md`, `funding-data/.planning/spikes/008-pdf-extraction-methods-comparison/REPORT.md` |
| `signal-works` | `fix/audit-improvements` @ `f8e20e613e4d4e5113fe9bd6e8b1cfe5c7010974` | `signal-works/src/signal_works/content_types/article_download.py`, `signal-works/src/signal_works/metadata/metadata_lookup.py` |

## 2. Corpus Scale Scanned

- **MarketData Bronze NSM scan:** 37,068 HTML files, 2,062 PDFs, 410 ZIP archives, 168 DOCXs, 34 legacy `.doc` binaries, 127 XLSXs, 108 XHTMLs, 24 standalone XML files, and over 30,847 extensionless native response blobs (with 55 of a 415-file sampled subset gzip-wrapped at rest).
- **SecurityEvidence gateway corpus:** 404 HTML shell blobs, 67 browser capture receipts, Barclays 494-page and Seplat 508-page prospectus PDFs, and multi-section continuation DOCX (including `two-sections.docx`) and XLSX fixtures.
- **funding-data prospectus corpus:** 412 EBRD prospectus PDFs plus `tiny.pdf` under source PDF storage.
- **deck-builder2 and agentic-skills fixtures:** `observable-work-draft.pptx`, `golden.pptx`, `ebrd-master.pptx`, `handout.docx`, and storyboard DOCXs.

## 3. Format-Specific Technical Edge Cases and Implementation Evidence

### Compressed Wrappers, Multi-File Archives, and Package Sniffing

- **Single-stream gzip wrappers (`MarketData`):** In the Bronze NSM sample, 55 of 415 extensionless native blobs started with gzip bytes (`\x1f\x8b`) wrapping underlying HTML or text payloads. Supporting one bounded `.gz` (and standard `.bz2` or `.xz`) transparent unwrap step with wrapper provenance and decompression caps avoids forcing every offline consumer to pre-unwrap single-stream blobs while preventing nested compression bombs or loops.
- **Multi-file `.zip` archives and ESEF filings (`MarketData`):** Among the 410 NSM `.zip` archives, ESEF packages (such as `39d14aa8...zip`) bundle `META-INF/` manifests, taxonomy linkbase XML and XSD schemas, canonical `reports/...-T01.html` (or `.xhtml`) reports, and duplicate `*_viewer.html` viewer wrappers. General `.zip` archives and ESEF bundles both fit a single-hop archive inventory (`EmbeddedArtifact` entries flagging `canonical_report` vs `viewer_wrapper` plus bounded `extract_member_bytes`) with zero recursive expansion inside `doc-extract`.
- **Proprietary `.rar` and unsupported archives:** None of the five inspected consumer pipelines currently emit or parse `.rar` payloads in Python standard-library paths, and `.rar` decoding requires proprietary or external native codecs. Failing closed with a distinct typed unsupported-archive error avoids silent mis-classification as binary garbage or unsafe subprocess shell-outs while keeping `.rar` extensible later if demand emerges.
- **Mismatched hints and legacy binaries (`MarketData`, `SecurityEvidence`):** `e93c247b...html` actually began with `%PDF-` bytes, `aib-original.pdf` contained WAF HTML instead of PDF bytes, `c97bbee9...xml` contained Word 2003 XML, and 34 NSM files used unsupported `.doc` binary formats alongside XML extractives reports (`<ExtractivesReport>`).

### PDF Reading Order, Security Filters, Encryption, and Annotations

- **Backend tension (`pypdf` vs `PyMuPDF`, `OPD-1`):** `SecurityEvidence` enforces pure-Python stream filter allowlists and a 64 MiB cumulative decoded-stream cap (including object streams) using `pypdf`, whereas `funding-data` (`ADR-009`) and `agentic-skills/tools/doc-extract` depend on `PyMuPDF` multi-column sorting (`sort=True`), inline image geometry (`get_image_info`), and Markdown-free reading-order text.
- **Owner-permissions vs user-password encryption (`MarketData`):** Across 49 NSM PDFs with `/Encrypt` dictionaries, 48 unlocked with an empty user password (`owner_permissions_only`) while only 1 (`16f84a38...pdf`) required a user password (`user_password_locked`).
- **Scanned PDFs with filter allowlists:** Scanned pages commonly embed raster XObjects encoded with `/DCTDecode`, `/CCITTFaxDecode`, or `/JBIG2Decode`. Filter allowlists must inspect decoded content and structure streams only without attempting to decode image pixel streams so scanned pages still classify `needs_ocr` and inline images remain detectable.
- **Small inline raster formulas and micro-tiled assets (`funding-data`):** Across 412 EBRD prospectuses, `11.2%` (46 of 412) contained ~1% page-area inline raster SOFR formulas (ISIN `US29874QEU40`, page 12) missed by `>= 50%` page-area heuristics, `3.6%` (15 of 412) used `OMML` italic math characters paired with graphic fraction rules, and ISIN `XS3275333477` page 5 embedded 90 micro-tiled signature graphics that flood diagnostics unless repetitive micro-assets consolidate into summary records.
- **Live text-altering annotations and cross-page tables:** ISIN `XS3111903269` page 1 carried a `StrikeOut` annotation over `"UK "` while leaving `"UK "` in the underlying PDF text stream, ISIN `XS3259376534` page 11 carried currency unit qualifiers tied to tables, ISIN `XS2438631710` embedded 1,564 sub-word URI links, and ISIN `XS2213808863` pages 7 and 8 split single logical tables across PDF page breaks.
- **Citation span drift (`SecurityEvidence`):** On the 494-page Barclays PDF, prepending synthetic `[Page 464]\n` framing directly inside primary extracted text shifted `[0:10]` UTF-8 byte citation offsets, requiring clean separation of synthetic framing from source-content byte or codepoint spans (`contracts.py`).

### DOCX Structure, Revisions, and Section Scoping

- **Path safety (`agentic-skills/tools/doc-extract`):** POSIX open safeguards (`O_NOFOLLOW`, `O_NONBLOCK`, `S_ISREG`) reject symlinks, FIFOs, and non-regular files at file open.
- **Section-scoped inverted header numbering (`SecurityEvidence`, `MarketData`):** In multi-section fixtures (`two-sections.docx`), `word/header2.xml` attached to Section 1 (`"Amounts in pence"`) while `word/header1.xml` attached to Section 2 (`"Amounts in pounds"`), alongside tables (11.3% of inspected NSM DOCXs) and text boxes (23.2%) inside headers and footers across 6 parity slots (`default`, `first_page`, `even_page` and `is_linked_to_previous`).
- **XML safety (`MarketData`):** `<!DOCTYPE>` declarations in OOXML package XML parts must fail closed (`resolve_entities`, DTD loading, and network access disabled).
- **Revisions, conditional markup, and embeddings (`MarketData`, `deck-builder2`):** `a2a8b5c4...docx` contained 1,011 `w:ins` and 457 `w:del` tracked revisions. `1b0d6b54...docx` duplicated 56 text boxes across `mc:AlternateContent` (`Choice` matching `Fallback`). `dc4b0b18...docx` embedded 4 `.xlsx` workbooks (`word/embeddings/`) and 12 charts, and `handout.docx` emitted non-content `separator` (`id=-1` and `0`) footnotes inside `word/footnotes.xml`.

### PPTX Read-Only Slide, Chart, and Visual Details

- **Visibility, 0-slide masters, and stale labels (`deck-builder2`):** `golden.pptx` `slide10.xml` carried display label `'9'`, `ebrd-master.pptx` had zero slides alongside `Words=2974` across slide masters and layouts, and stale `docProps/app.xml` totals (`Slides=14`) plus dangling `<p14:sectionLst>` references conflicted with actual slide structure. Hidden slides (`show="0"`) and speaker notes (`deliver.py`) carry substantive text.
- **Shapes, icons, typography, and diagrams (`deck-builder2`):** Nested `<p:grpSp>` shape groups, native chart XML linked to `ppt/embeddings/*.xlsx`, 54 co-located PNG+SVG Lucide icon pairs in `golden.pptx`, `<a:uFill>` underline color emphasis tied to slide legends (Slide 12), and unattached `<p:cxnSp>` connectors and `<a:custGeom>` feedback loops (`observable-work-draft.pptx` Slide 2, `golden.pptx` Slides 6 and 8) plus SmartArt need accurate extraction vs topology omission flags.

### XLSX Formulas, Visibility, Bounds, and Dates

- **Scale and DoS bounds (`MarketData`, `SecurityEvidence`):** `55.1%` of inspected NSM `.xlsx` workbooks contained sheets exceeding 10 MB, topped by `lse-instrument-list-82.xlsx` with 1.52M cells in sheets 7 and 8, plus untrusted oversized worksheet `<dimension>` headers.
- **Hidden states, comments, epochs, and formats:** Workbook `ecdbcd03...xlsx` contained 17 `veryHidden` sheets alongside `visible` and `hidden` sheets, while `4fdd79f2...xlsx` tested hidden rows and columns. Spreadsheets carried legacy and Excel 365 threaded comments, unrendered locale cells (`displayBasis = unrendered`), leading-zero strings vs formulas (`=10/200` `5%` vs `0.05` `£0.05`), `"Not Applicable"` strings distinct from empty or span-covered cells, Excel `1900` fictitious serial `60` leap day, and Enterprise sensitivity metadata (`LabelInfo.xml` and Boldon James custom XML).

### HTML, JS Static Taxonomy, Encoding, and iXBRL

- **Eight observed static HTML and JS behaviors (`MarketData`, `SecurityEvidence`, `signal-works`):**
  1. **React 18+ Streaming SSR:** `<div hidden id="S:8">` held 96% of Ticker RNS announcement `94314ad5...` (naive `[hidden]` stripping collapsed output from 9,630 to 367 characters) paired with loading fallback `<template id="B:*">` markers.
  2. **Three `<noscript>` patterns:** `6ix` stored complete announcement indexes inside `<noscript>`, whereas Cloudflare and Wayback emitted `<noscript>` JavaScript-gate challenges, and Investegate used 0x0 Google Tag Manager `<noscript>` tracking pixels.
  3. **Shadow DOM vs inert `<template>`:** `<template shadowrootmode="open">` (14.5 KB lost by naive `BeautifulSoup.get_text()` on Block Energy) and `[data-se-open-shadow-root]` carry real content, whereas `shadowrootmode="closed"` and inert `<template>` remain non-rendered or script-dependent.
  4. **Passive JSON `<script>` blocks:** `signal-works/src/signal_works/metadata/metadata_lookup.py` and HTML pages embed RFC-8259 metadata in `<script type="application/ld+json">` and framework bootstrap state scripts.
  5. **Iframes and pixels:** Tracking iframes (`84.6%` NSM HTML 1x1 pixels) contrast with substantive iframes and `<iframe srcdoc>` inline sub-documents.
  6. **Pre-rendered DOM caveats:** Playwright captures (`Cadogan` `exact-rendered.html`) can still contain cookie banners or `"No results match your search criteria"` empty tables caused by blocked XHR or CORS requests, keeping domain admissibility inside callers.
  7. **Obfuscated email contacts:** `85.4%` of NSM HTML filings carried Cloudflare `data-cfemail` spans.
  8. **Fixed-canvas `pdf2htmlEX` HTML:** Archives reached 363.9 MB (`bd045912...zip`) with `<div id="pf1">` canvases, 80% to 98% inline base64 font and image bloat, and kerning-split spans (`<span class="_ _0">`).
- **Charset mismatches and anti-spoofing:** `26.6%` of NSM HTMLs declared `us-ascii` while containing raw UTF-8 `£` (`\xc2\xa3`), whereas `signal-works` previously masked decoding failures with `errors="replace"` and `SecurityEvidence` rejects UTF-16 or UTF-32 byte patterns disguised under narrow charsets.
- **ESEF iXBRL numeric transforms (`MarketData`):** Filing `051a2c61...zip` required faithful `<!DOCTYPE html>` admission (with entities and DTD fetch disabled) plus tracking `<ix:nonFraction scale="6" sign="-">` without visual minus signs, `8,078` `ixt*:fixed-zero` transforms (visual dash glyphs representing numeric `0`), up to `3,817` `ix:continuation` fragments across blocks, `<ix:hidden>` facts, and `<ix:exclude>` subtrees.
