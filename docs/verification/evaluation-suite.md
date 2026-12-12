# Comprehensive Test and Evaluation Suite (`doc-extract`)

Non-governing evaluation and benchmark specification accompanying [REQUIREMENTS-001](../requirements/requirements-001-document-extraction.md) and [extraction-test-scenarios.md](extraction-test-scenarios.md). This suite provides both **deterministic synthetic feature checks** (`TF-01` through `TF-74`) and **SHA-256-verified real-world workloads** (`RW-01` through `RW-07` covering `72` corpus files, plus cross-referenced `RW-08` web article controls) designed to settle technology decisions `TD-1` through `TD-7` (including open product decisions `OPD-1` through `OPD-5`) using empirical accuracy, repeatability, security, and resource measurements.

## Two-Tier Architecture

| Tier | Storage & Execution | Purpose | Implementation |
| :--- | :--- | :--- | :--- |
| **Tier 1: Self-Contained Synthetic Suite (`TF-01`..`TF-74`)** | Committed pure-Python stdlib generators (`72` distinct fixture builders, `0` checked-in third-party binaries) | Verify every security boundary, archive/XML hazard, OOXML quirk, static dynamic-HTML pattern, RC4 PDF encryption, hop-2 member byte retrieval, and synthetic scale baseline offline in CI | [fixtures/](../../tests/evaluation/fixtures/__init__.py), [catalog_technical.py](../../tests/evaluation/catalog_technical.py) |
| **Tier 2: Local Real-World Corpus Suite (`RW-01`..`RW-07` + `RW-08`)** | External local consumer corpora addressed via environment variables and verified against exact byte counts + SHA-256 digests (`0` silent skips) | Measure real extraction fidelity, multi-column layout survival, crypto handling, memory peak, and runtime speed across historical production documents | [catalog_real_world.py](../../tests/evaluation/catalog_real_world.py), [runner.py](../../tests/evaluation/runner.py) |

All `14` requirements (`REQ-001-001`..`REQ-001-014`), all `38` behavioral scenarios (`SC-01`..`SC-38`), and all `7` technology decision areas (`TD-1-PDF`..`TD-7-SERIALIZATION`) are covered across the `146` registered [EvaluationCase](../../tests/evaluation/models.py) entries.

---

## Technology Decision Discrimination Matrix (`TD-1`..`TD-7`)

| Decision ID & Related OPDs | Registered Cases | Key Empirical Baselines & Observed Failure Modes to Resolve |
| :--- | :--- | :--- |
| **`TD-1-PDF`** (`OPD-1`) | `47` (`TF-08`..`09`, `18`, `30`..`39`, `70`..`72`; `RW-01`..`03`) | **SecurityEvidence Stage 1 (`12` PDFs, `233p`, `32` gold facts):** `pypdf 6.21.4` plain **`32/32`** (`12/12` repeat, max `2.46s`, `107.9 MiB` RSS, `294,942 B`), `pypdfium2 5.15.2` **`32/32`** (`0.28s`, `56.2 MiB`), `pdfplumber 0.11.11` `27/32`, `PyMuPDF sorted 1.27.2.3` `24/32` (`0/3` BH Global, `1/3` Anglo American), `MarkItDown 0.1.9` `24/32` (`13/32` on-page, `11/12` repeat), `pypdf layout` `23/32` (`3.06 MB` output, `0/3` pages on `mixed.pdf`), `pdfminer.six 20260107` `19/32` (`0/13` tables).<br>**Owner-encryption nuance (NSM `21e1ae05...pdf`, AES-256 `/V 5 /R 6 /AESV3`):** Bare `pypdf` without `cryptography` fails with `DependencyError`; `pypdf` with `cryptography>=3.1` reports `is_encrypted=True` and unlocks cleanly; `PyMuPDF` opens cleanly with `is_encrypted=False` / `needs_pass=0` unless `/Encrypt` trailer is inspected explicitly.<br>**`funding-data` EBRD corpus (`412` PDFs, `4,486p`; Spike 008 `30`-bond `240` checks):** PyMuPDF `get_text(sort=True)` **`238/240 (99.2%)`**, mean `0.20s/doc` vs Docling Markdown `228/240 (95.0%)`, mean `4.14s/doc`. Open `OPD-1` test: measure pure-Python `pypdf` plain + `cm`/`Do` XObject + `/Annots` inspection on `RW-02` EBRD two-column layouts, `US29874QEU40` inline raster formulas (`46/412` tranches), `XS3111903269` `StrikeOut`, and `XS3275333477` 90 tiled signatures. |
| **`TD-2-HTML`** (`OPD-3`, `OPD-4`, `OPD-5`) | `40` (`TF-07`, `11`..`13`, `24`, `58`..`69`, `73`; `RW-04-01..17`, `RW-04-19`, `RW-05-01..04`) | **SecurityEvidence HTML (`17` HTMLs, `40` gold checks):** `MarkItDown 0.1.9` **`33/40`** within `512 KB`, but leaked `2/2` hidden Hammerson facts and hit `256 MiB` worker OOM twice on `ixbrl.html` (`14.46 MB`, 110 tables, 756 ix tags). `lxml 6.2.1`, `html5lib 1.1`, `selectolax 1.0.2` hit `28+3` (`26` within `512 KB` due to `ixbrl.html` `710 KB`); exploratory `lxml` adding open declarative shadow DOM + UTF-8 mismatch recovery scored `4/4` on Aura `quarterly.html` and `2/2` on `savills.html` while keeping `0/2` hidden Hammerson leaks. Must also cover `archive.html` unclosed `</head>`, `dealing.html` `1,021`-colspan table, `34.41%` (`17,758/51,609` sampled NSM HTMLs) `us-ascii`+UTF-8 mismatch, Cloudflare `data-cfemail`, `0x0` GTM iframes, `pdf2htmlEX` up to `363.9 MB` HTML (`bd045912.zip`), ESEF `8,977` `ix:continuation` elements / `157` chains (`d7b166e1.zip`), and `787` `fixed-zero` (`0dac980a.xbri`). |
| **`TD-3-DOCX`** | `12` (`TF-40`..`45`; `RW-07-01`..`06`) | `SecurityEvidence` showed Mammoth/`MarkItDown` dropped section headers/footers on `two-sections.docx`; direct OOXML/`python-docx` preserved inverted `header2`/`header1` binding and `350823cc.docx` fee terms (`15,354 B`, `0.180s`, `37.1 MiB`). Must handle `1,011 <w:ins>` / `457 <w:del>` revisions (`a2a8b5c4.docx`), `5` `<mc:AlternateContent>` wrappers with `56 <w:txbxContent>` boxes (`1b0d6b54.docx`), embedded `.xlsx` (`dc4b0b18.docx`), separator-only footnotes (`handout.docx`), `17 MiB` member bomb, and DOCTYPE XXE. |
| **`TD-4-XLSX`** (`OPD-2`) | `17` (`TF-16`, `50`..`57`; `RW-06-01`..`08`) | `MarkItDown`/`pandas` collapsed swapped `book-a.xlsx` (`=10/200` `0%`) and `book-b.xlsx` (`£0.05`) to identical `160 B` strings and converted `"00123"`/`123` identically to `123.00`. Direct `openpyxl` separated swapped workbooks (`1,550 B`), `1900` serial `60` vs `1904` epoch, Cboe row `40` (`0.308s`, `53.7 MiB`), and `Boe` gilt curve. Must add `state="hidden"` / `state="veryHidden"` filtering (`4fdd79f2.xlsx`), `A1:XFD1048576` inflation immunity, `LabelInfo.xml` governance metadata, and `1.71M`-cell (`1,568,948` non-empty) LSE streaming/budget handling (`OPD-2`). |
| **`TD-5-PPTX`** | `8` (`TF-46`..`49`; `RW-07-07`..`10`) | Real `deck-builder2` fixtures cover visible slides, `78` paired `a16:svgBlip` PNG+SVG icons (`golden.pptx`), `<a:uFill>`, `<p:cxnSp>` connectors, speaker notes, 0-slide masters (`ebrd-master.pptx`, `architecture-master.pptx`), and stale `app.xml` / dangling `p14:sectionLst`. Synthetic fixtures `TF-46`..`49` fill verified gaps absent from static disk fixtures: nested `<p:grpSp>`, `show="0"` hidden slides, `'9'` display label divergence, native `chart1.xml` + `chart1.xlsx` embedding, and SmartArt XML. |
| **`TD-6-ARCHIVE-XML`** | `37` (`TF-02`..`08`, `10`, `14`..`29`, `38`, `44`..`45`, `56`, `72`..`74`; `RW-03-04`, `RW-04-18`, `RW-05-01`..`04`) | POSIX `O_NOFOLLOW | O_NONBLOCK | S_ISREG` input safety, forged central-directory ZIP bombs (`2 MiB`), traversal/symlink/case collisions, DOCTYPE XXE reject (`DOCX`/`XLSX`/generic XML) vs XHTML HTML-DOCTYPE admit, policy-disabled standalone XML (`TF-74`), cross-hint admission (`SC-07`), single-stream `.gz` unwrap (`55/415` sampled Bronze files) vs `.gz.gz`/`.rar.gz`/`.tar.gz`, flat hop-1 `.zip` inventory under `fail_on_unusable`, hop-2 `extract_member` SHA-256 & refusal checks (`SC-37`), partial-encrypted `.zip` fail-closed, and standalone `.rar`/`.tar` rejection without external binaries. |
| **`TD-7-SERIALIZATION`** (`OPD-3`, `OPD-5`) | `13` (`TF-01`, `10`, `30`, `39`, `41`, `54`, `65`; `RW-02-01`, `03-01`, `04-17`, `06-06`, `07-03`, `07-07`) | Markdown-free `plain_reading_order` (`funding-data` ADR-009), UTF-8 byte spans excluding synthetic `[Page N]\n` framing (`Barclays 494p`, `2,160,993 B`), `primary_article` chrome isolation (`signal-works`), `DocumentMetadata` declared vs computed telemetry split, strict UTF-8 without `\ufffd`, and Cloudflare `data-cfemail` omission vs decode policy (`OPD-5`). |

---

## Part A: Technical Feature & Safety Test Matrix (`TF-01`..`TF-74`)

All `74` technical feature cases live in [catalog_technical.py](../../tests/evaluation/catalog_technical.py) backed by [fixtures/](../../tests/evaluation/fixtures/__init__.py) and require zero external environment variables:

| Range | Domain / Focus | Scenarios Covered | Decisions Tested |
| :--- | :--- | :--- | :--- |
| **`TF-01`..`TF-09`** | Regular-file admission, ZIP forged-size bombs (hop-1 + hop-2 refusal), traversal/symlink/case-collision entries, XML DOCTYPE XXE vs XHTML prolog, PDF disallowed filter & `65 MiB` `FlateDecode` bomb | `SC-01`..`SC-05`, `SC-37`, `SC-38` | `TD-1`, `TD-2`, `TD-6`, `TD-7` |
| **`TF-10`..`TF-16`** | Strict UTF-8 (no `\ufffd`), `us-ascii`+UTF-8 `£` fallthrough, `cp1252` fallback, UTF-16LE anti-spoof, text-backed PDF hint mismatch (`SC-08`), legacy `.doc`, macro `.xlsm` | `SC-06`, `SC-08`, `SC-09` | `TD-2`, `TD-4`, `TD-6`, `TD-7` |
| **`TF-17`..`TF-29`** | Single-stream `.gz` HTML & owner-locked PDF unwrap (`SC-10`), `.gz.gz`/bomb/`.rar.gz`/`.tar.gz` Pass-2 rejections, general & ESEF `.zip` flat inventory + hop-2 member pull (`SC-37`), empty & partial-encrypted `.zip`, standalone RAR4/RAR5/TAR rejection | `SC-10`..`SC-14`, `SC-17`, `SC-37` | `TD-1`, `TD-2`, `TD-6` |
| **`TF-30`..`TF-39`** | Two-column EBRD summary reading order without Markdown, multi-page split table, 69B `tiny.pdf`, letterhead `>=50%` `DCTDecode` scan, ~1.7% inline raster SOFR formula, `StrikeOut` omission, 90 tiled signatures consolidation, 200 sub-word `/URI` links, PDF `/EmbeddedFiles` + hop-2 SHA-256 pull, `100p` synthetic scale benchmark & framing exclusion | `SC-05`, `SC-15`, `SC-16`, `SC-18`, `SC-19`, `SC-23`, `SC-37`, `SC-38` | `TD-1`, `TD-6`, `TD-7` |
| **`TF-40`..`TF-45`** | Inverted `header2`/`header1` section order & nested cell table, `w:ins`/`w:del` separation, `mc:AlternateContent` single-occurrence dedup & visible separator-footnote filtering, embedded `schedule.xlsx` hop-2 SHA-256 pull, DOCX DOCTYPE XXE & `17 MiB` member bomb | `SC-02`, `SC-04`, `SC-20`..`SC-23`, `SC-37` | `TD-3`, `TD-6`, `TD-7` |
| **`TF-46`..`TF-49`** | Visible/hidden (`show="0"`) slides & `'9'` label, nested `<p:grpSp>`, `<a:uFill>`, `<p:cxnSp>`, paired `svgBlip`, speaker notes, stale `app.xml`/dangling `p14:sectionLst`, 0-slide masters under `allow_empty_static` True/False, native chart + `chart1.xlsx` + SmartArt XML | `SC-24`..`SC-27` | `TD-5` |
| **`TF-50`..`TF-57`** | Swapped `book-a`/`book-b` (`=10/200` `0%` vs `£0.05`), `1900` serials `59`/`60`/`60.5`/`45658` vs `1904` epoch, `visible`/`hidden`/`veryHidden` + comments, inflated `XFD1048576` & `LabelInfo.xml`, XLSX DOCTYPE XXE, `5,000 x 10` (`50k` cells) synthetic scale benchmark | `SC-04`, `SC-28`..`SC-30` | `TD-4`, `TD-6`, `TD-7` |
| **`TF-58`..`TF-69`** | iXBRL `scale=6`/`sign=-`/`fixed-zero`/continuations/hidden/exclude, React Streaming SSR hidden payload vs unhydrated `"Loading..."` shell, 3-way `<noscript>` (`6ix`/JS-gate/`0x0` GTM), open vs closed shadow DOM vs `[hidden]`, article landmarks & JSON-LD/OG, Cloudflare challenge, `1x1`/`0x0` vs `iframe srcdoc`, `data-cfemail` + `pdf2htmlEX`, `colspan`/nested HTML table & unclosed `</head>` | `SC-31`..`SC-36`, `SC-38` | `TD-2`, `TD-7` |
| **`TF-70`..`TF-74`** | Pure-stdlib RC4 owner-only encrypted PDF vs user-password-locked PDF (`SC-17`), PDF-with-`.html`-hint & HTML-with-`.pdf`-hint cross-hint admission (`SC-07`), and policy-disabled valid standalone XML rejection (`SC-09`) | `SC-07`, `SC-09`, `SC-17` | `TD-1`, `TD-2`, `TD-6` |

*(Plus path-level POSIX `O_NOFOLLOW | O_NONBLOCK | S_ISREG` symlink and FIFO rejection tests in [test_evaluation_suite.py](../../tests/test_evaluation_suite.py).)*

---

## Part B: Real-World Extraction Workloads & Baseline Scorecards (`RW-01`..`RW-08`)

Every `RW-01`..`RW-07` entry in [catalog_real_world.py](../../tests/evaluation/catalog_real_world.py) (`72` files total) binds to an exact file path, byte size, and SHA-256 digest:

| Workload | Case Count & Repo Source | Target Tasks & Verified Historical / Benchmark Baselines |
| :--- | :--- | :--- |
| **`RW-01`** | `13` PDFs (`SecurityEvidence`, `LLM_QUANT_FACTORY_ROOT`) | All `12` frozen Stage-1 PDFs (`233p`, `32` gold checks) + `mixed.pdf` (`3p` mixed digital/scan). Baseline: `pypdf 6.21.4` plain **`32/32`**, `pypdfium2 5.15.2` **`32/32`**, `PyMuPDF sorted 1.27.2.3` `24/32`, `MarkItDown 0.1.9` `24/32` (`13` on-page). Checks literal numbers, signs `(1,369)`/`(199)`, column headers, `scan.pdf` `needs_ocr`, and `mixed.pdf` partial coverage gaps. |
| **`RW-02`** | `13` PDFs (`funding-data`, `FUNDING_DATA_ROOT`) | `5`-bond core (`XS3030091329`, `XS3245561413` Settlement Disruption trap, `US29875BAM81`, `XS3103532647`, `XS2438631710` `1,564` URI links) + full EBRD edge-case cohort (`US29874QEU40` inline raster SOFR on `p.11` of `25-06-2025` tranche / `p.12` of `19-03-2026` tranche, `XS3253235660` `CambriaMath` OMML, `XS3111903269` `p.1` `StrikeOut` over `"UK "` in `"UK MiFIR product governance / Professional"`, `XS3259376534` MNT linked qualifier, `XS3275333477` `p.5` 90 tiled signatures, `XS2213808863` split cross-page rows, `XS3059487721` date trap, `69 B` `tiny.pdf`). Baseline on `30`-bond corpus: PyMuPDF `238/240 (99.2%)`, `0.20s/doc` vs Docling `228/240 (95.0%)`, `4.14s/doc`. |
| **`RW-03`** | `5` PDFs (`SecurityEvidence` + `MarketData`, `LLM_QUANT_FACTORY_ROOT`) | Barclays `494p` (`9.89 MB` raw, `17.40 MB` decoded, `13.65s`, `108.8 MiB` RSS, `2,160,993 B` text, `p.464` citation & banner-free span check), Seplat `508p` (`12.63 MB`), NSM extreme `1,605p` `iShares III PLC` (`5.27 MB`), `21e1ae05...pdf` AES-256 `/V 5 /R 6` owner-permissions-only `27p` (`cryptography>=3.1` dependency check), `16f84a38...pdf` user-locked (`19.08 MB`). |
| **`RW-04`** | `19` files (`SecurityEvidence` + `MarketData`, `LLM_QUANT_FACTORY_ROOT`) | All `15` Stage-1 HTMLs + `2` Aura `case-query` HTMLs (`quarterly.html` open shadow DOM, `movers.html` roundup) + extensionless Bronze `.gz` blob (`fca_nsm-00a1fdc7`) + Spike 37 `0x0` GTM `<noscript>` iframe HTML. Encodes `exchange.html` negative assertion (forbids hidden `0864G` section), `savills.html` UTF-8 fallback (no `Â£`), `ixbrl.html` `256 MiB` heap bound + `mgam:SpecificAdjustingItemsMember` exclusion. |
| **`RW-05`** | `4` ZIP/XBRI files (`MarketData`, `LLM_QUANT_FACTORY_ROOT`) | Extreme Bronze archives: `bd045912...zip` (`267.57 MB` -> `363.9 MB` `pdf2htmlEX` HTML), `d7b166e1...zip` (`8,977` `ix:continuation` elements, `157` chains), Bronze `10841891` (`7,203` elements, `106` chains), and `0dac980a...xbri` (`787` `ixt:fixed-zero` transforms). Tests bounded non-recursive inventory without OOM. |
| **`RW-06`** | `8` Workbooks (`SecurityEvidence` + `MarketData` + `market-data`) | `book-a`/`book-b` swap, `1900` `serial-60` vs `1904` `other-calendar`, Cboe `2025-december.xlsx` (`0.308s`, `53.7 MiB` RSS), hidden `"Rate"` sheet (`4fdd79f2.xlsx`), LSE `1.71M` `<c>` cells (`1,568,948` non-empty cells, `8.68 MB`), and BoE `boe_glc_nominal_sample.xlsx` (`MARKET_DATA_ROOT`). |
| **`RW-07`** | `10` Office docs (`SecurityEvidence` + `MarketData` + `deck-builder2`) | `two-sections.docx`, `350823cc.docx` (`0.5%` Management Fee), `a2a8b5c4.docx` (`1,011` `<w:ins>` / `457` `<w:del>` revisions), `1b0d6b54.docx` (`5` `<mc:AlternateContent>` / `56` `<w:txbxContent>` unique-occurrence dedup), `dc4b0b18.docx` (embedded `.xlsx`), `handout.docx` (`Reference handout for coordinators`), `golden.pptx` (`16` slides, `78` `svgBlip` pairs, `Slides=14` stale `app.xml`), `ebrd-master.pptx`, `architecture-master.pptx`, `observable-work-draft.pptx`. |
| **`RW-08`** | Cross-referenced (`signal-works` workload) | `signal-works` stores its `1,125` test payloads inline rather than binary corpus files on disk; its extraction behaviors (article vs chrome, JSON-LD/OG author/date, benign `/cdn-cgi/challenge-platform/` vs Cloudflare challenge gate, `0x0` GTM suppression, strict UTF-8 without `\ufffd`) execute directly via `RW-04-03` (`challenge.html`), `RW-04-17` (`movers.html`), and `TF-10`, `TF-63`, `TF-65`, `TF-66`. |

---

## Part C: Performance, Memory, and Benchmark Rigor Protocol

Head-to-head candidate comparisons (e.g., `pypdf` vs `PyMuPDF` vs `pypdfium2` on `TD-1-PDF`, `lxml` vs `selectolax` on `TD-2-HTML`) executed through [runner.py](../../tests/evaluation/runner.py) enforce seven empirical discipline rules:

1. **Isolate profilers from timed runs:** Timed rounds record `time.perf_counter()` wall clock and `time.process_time()` CPU without `tracemalloc` active; Python-heap delta (`max_peak_heap_mib` / `peak_kib` via `tracemalloc`) runs in a dedicated subsequent probe so tracing overhead never distorts latency comparisons. Process-level native RSS (`resource` / OS RSS supervisor) for C-backed libraries (`PyMuPDF`, `pypdfium2`, `lxml`) should be measured separately under isolated subprocess execution (as practiced in `SecurityEvidence` `worker_pool.py`).
2. **Production parity tuning:** Each backend adapter runs with production security caps enabled (e.g., `64 MiB` cumulative decoded PDF stream budget, DOCTYPE XXE disabled, strict ZIP member limits) so security enforcement cost is included in timed comparisons.
3. **Envelope & bandwidth sanity checks:** Verify decoded byte counters against limits (`64 MiB` PDF decoded cap, `16 MiB` single OOXML member cap); unexpectedly instant runs on multi-megabyte inputs indicate silent truncation or skipped work rather than speedup.
4. **Errors, output correctness, and repeat determinism first:** Rejections (`tiny.pdf`, `forged_bomb`) fail fast by design, so fast failures never count toward valid-extraction throughput; every case asserts `outcome == expected_outcome`, all `FactCheck` and `MemberRetrievalSpec` assertions pass (failing explicitly if any required `scope` key is absent from `metadata`), and repeat runs yield identical canonical SHA-256 digests (`SC-38`).
5. **Interleaved repeat runs (`A, B, A, B, ...`):** `compare_adapters(..., runs=5)` alternates candidate execution order across rounds per case, reporting median, min, and max rather than single noisy runs, and both `run_case` and `_compare_single_case` enforce at least `budget.min_repeat_runs`.
6. **End-to-end relevance budgets:** Key scale gates reflect real downstream targets (`<= 256 MiB` heap on `ixbrl.html`, `<= 512 MiB` heap / `15s` on Barclays `494p`, `<= 128 MiB` heap / `3s` single-hop on `bd045912.zip`, `< 100 ms` fail-fast on `tiny.pdf`, `<= 1.5s` on synthetic `100p` PDF and `50k`-cell XLSX).
7. **Full execution verification:** Checks require actual text/structure materialization inside the timed call (lazy generators or un-decoded streams do not satisfy `FactCheck` or byte-budget counters).

---

## Part D: Verification and Summary Commands

Run the self-contained integrity and fixture suite (CI default, zero external corpora required):

```sh
uv run --locked pytest -ra
```

Inspect suite distribution counts by category, format, and technology decision:

```sh
uv run --locked python -m tests.evaluation.runner --summary
```

Verify every Tier-2 real-world file against its expected byte count and SHA-256 digest (`72/72` `ok` required):

```sh
LLM_QUANT_FACTORY_ROOT=<path-to-llm-quant-factory> \
FUNDING_DATA_ROOT=<path-to-funding-data> \
DECK_BUILDER2_ROOT=<path-to-deck-builder2> \
MARKET_DATA_ROOT=<path-to-market-data> \
uv run --locked python -m tests.evaluation.runner --verify-local-corpora
```
