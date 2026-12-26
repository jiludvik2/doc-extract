---
type: design
id: DESIGN-001
status: accepted
revision: 1
accepted_on: "2026-12-13"
acceptance_ref: "PR #8 (commit 1640db0d4848dc0955b12b5fff8e895b376b929d) and explicit user approval on 2026-12-13"
---

# DESIGN-001: Independent-Adapter Document Extraction Technical Design

## 1. Purpose, governing authority, and settled product decisions

This technical design (`status: accepted`, revision 1) specifies exact Python 3.11+ contracts, opt-in stateless security helpers (`_security.*` ONLY), standalone composable intake modules (`unwrap`, `sniff`), eight **100%-independent** format modules, resource budgets, format-specific algorithms, Hop-2 locators, and thin CLI wiring implementing accepted [REQUIREMENTS-001](../requirements/requirements-001-document-extraction.md), [ARCH-001](../architecture/architecture-001-document-extraction.md), and [ADR-001](../decisions/adr-001-pdf-extraction-stack.md)–[ADR-004](../decisions/adr-004-pdf-visual-omission-triage-policy.md). Format-specific adapters roll out in Wave 2, followed by CLI wiring, full optional extras, README/AGENTS alignment, and evaluation-catalog sync in Wave 3.

### Open product decisions settled in `DESIGN-001`

| Decision ID | Resolution Approved by User | Exact Technical Contract Settled Here |
| :--- | :--- | :--- |
| **`OPD-1`** (`ADR-001`, `ADR-004`) | Pure digital `pypdf` (`cryptography`) preflight + `pypdfium2` text extraction; zero rendering, OCR, VLMs, or visual-triage extras | `PdfOptions` + `pypdf`->`pypdfium2` pipeline (`[pdf]` extra only; §6.1). |
| **`OPD-2`** (`ADR-002`) | **Uncapped by default** (`max_cells=None`, `max_rows=None`), bounded by container and streamed-part security caps; `budget_limit` emits only when caller configures caps | `XlsxOptions(max_cells: int \| None = None, max_rows: int \| None = None)` + `_security.zip`/`_security.xml` `iterparse` caps (`64 MiB` part / `256 MiB` total / `100:1` ratio; §4, §6.4). |
| **`OPD-3`** | Default per-adapter offset basis `"utf8_bytes"` (`"unicode_codepoints"` opt-in); TSV (`\t` columns, `\n` rows, zero Markdown) for plain-text tables; concrete `primary_article` predicates | Format-owned framing-free spans (`Literal["utf8_bytes", "unicode_codepoints"]`) computed locally per text-bearing adapter (`0` shared span helpers), TSV tables in `plain_reading_order`, and DOM chrome filter rules on `doc_extract.html` (§4.4, §6.2). |
| **`OPD-4`** | `<script type="application/ld+json">` extracted by default; opt-in allowlist for `"next_data"`, `"nuxt_data"`, and `"application_json"`, capped at `1 MiB` per script and `4 MiB` per document (`zero` JS execution) | `PassiveScriptKind` allowlist + `max_passive_script_bytes = 1 MiB` / `max_total_passive_script_bytes = 4 MiB` on `HtmlOptions`, stored in `HtmlMetadata.declared` & `HtmlDocument.passive_scripts` (`HtmlJsonValue`, zero `Any`; §6.2). |
| **`OPD-5`** (`ADR-003`) | Boilerplate-scoped Cloudflare `data-cfemail` XOR decode vs fail-safe substantive `obfuscated_contact` omission | Pre-flattening DOM predicate + strict hex XOR codec inside `doc_extract.html` (§6.2). |

---

## 2. Package layout, optional extras, and typing/lint contract

### Repository module layout (`src/doc_extract/`)

```text
src/doc_extract/
  __init__.py         # Exports __version__ ONLY (zero eager imports of adapters or third-party deps)
  _security/
    __init__.py       # Empty namespace marker ONLY (zero eager imports so _security.fs/_security.zip never load lxml)
    error.py          # SecurityErrorCode + SecurityError (POSIX, ZIP, XML security codes ONLY)
    fs.py             # Bottom-up POSIX O_NOFOLLOW|O_NONBLOCK + fstat size-before-read + zero-copy bytes guard
    zip.py            # Bottom-up hardened stdlib zipfile streaming, ZipLimits, macro-first classify_pk_container, Hop-2 SHA-256
    xml.py            # Bottom-up comment-safe prolog <!DOCTYPE guard + hardened lxml.etree / iterparse factories (zero docProps)
  unwrap.py           # Standalone composable 1-layer .gz/.bz2/.xz decompression (unwrap_single_layer)
  sniff.py            # Standalone Normative Table 1 sniffing & policy classifier (sniff_format)
  pdf.py              # Independent PDF adapter ([pdf]) -> PdfDocument | PdfFailure + extract_attachment
  html.py             # Independent HTML/iXBRL adapter ([html]) -> HtmlDocument | HtmlFailure + extract_iframe_srcdoc
  docx.py             # Independent DOCX adapter ([docx]/[ooxml]) -> DocxDocument | DocxFailure + extract_embedding
  xlsx.py             # Independent XLSX adapter ([xlsx]/[ooxml]) -> XlsxWorkbook | XlsxFailure
  pptx.py             # Independent PPTX adapter ([pptx]/[ooxml]) -> PptxDeck | PptxFailure + extract_embedding
  xml.py              # Independent XML adapter ([xml]) -> XmlDocument | XmlFailure
  zip.py              # Independent flat ZIP inventory (core stdlib) -> ZipInventory | ZipFailure + extract_member
  text.py             # Independent UTF-8 plain text (core stdlib) -> PlainText | TextFailure
  cli.py              # Thin single-file CLI consumer composing unwrap -> sniff -> adapter & retaining intake notices
```

Import rules enforced structurally (via Wave-2 AST and import-isolation tests):
- `unwrap`, `sniff`, and the eight format modules (`pdf`, `html`, `docx`, `xlsx`, `pptx`, `xml`, `zip`, `text`) **never import each other**.
- There is **no** `doc_extract.types`, **no** `doc_extract._spans`, **no** shared `docProps` parser inside `_security`, and **no** `upstream_notices` parameter anywhere.
- `_security/__init__.py` contains **zero imports**; `_security.fs`, `_security.zip`, and `_security.xml` never import any adapter, `unwrap`, `sniff`, or each other (each depends downward strictly on `_security.error` + Python stdlib, or `lxml.etree` strictly inside `_security.xml`).
- `pdf` imports `_security.fs`, `_security.error`, `pypdf` (`cryptography`), and `pypdfium2` — zero `lxml` and zero `zipfile`. `html` imports `_security.fs`, `_security.error`, and `lxml.html` — zero `_security.zip` and zero `_security.xml`. `xml` imports `_security.fs`, `_security.xml`, `_security.error` — zero `_security.zip`. `zip` imports `_security.fs`, `_security.zip`, `_security.error` — zero third-party deps. `text` imports `_security.fs`, `_security.error` — zero third-party deps.

### Deferred `[project.optional-dependencies]` & type-stub specification (Wave 3)

Baseline `[project].dependencies` stays `[]` so `unwrap`, `sniff`, `zip`, `text`, and `cli --help`/`--version` run on pure stdlib. Deferred extras in `pyproject.toml` (zero visual-triage extras per `ADR-004`):

- **`pdf`**: `["pypdf>=6.0,<7", "cryptography>=44.0,<47", "pypdfium2>=5.0,<6"]`
- **`html`**, **`docx`**, **`xlsx`**, **`pptx`**, **`ooxml`**, **`xml`**: each `["lxml>=6.0,<7"]`
- **`all`**: `["pypdf>=6.0,<7", "cryptography>=44.0,<47", "pypdfium2>=5.0,<6", "lxml>=6.0,<7"]`
- **Dev typing stubs (Wave 3 `dependency-groups.dev`)**: include `types-lxml` for `mypy` `strict=true` over `_security.xml` and `lxml.html`, plus narrow internal typed adapter boundaries for `pypdfium2` calls if upstream lacks complete type stubs (zero `Any` leaked).

### Strict Python 3.11+ typing & Ruff compliance invariants

All modules must satisfy [pyproject.toml](../../pyproject.toml) (`requires-python >= 3.11`, `mypy` `strict = true`, `disallow_any_explicit = true`, `exhaustive-match`, `warn_unreachable = true`, `truthy-bool`; Ruff `max-args=5`, `FBT001`–`003`, `C901=10`, `max-branches=10`, `max-returns=6`, `max-statements=40`, `S314`, `BLE001`, `TRY004`/`300`/`301`, `PGH003`/`004`, `ANN401`):

1. **Python 3.11 `TypeAlias` & zero `Any`:** Define all aliases with `TypeAlias` (never Python 3.12 `type X = ...` statements). In `doc_extract.html` (`OPD-4`, `JSON-LD`), parse `raw: object = json.loads(...)` recursively through `_coerce_json_value(raw, depth=...)` (max nesting depth `64`) into `HtmlJsonValue` with zero `Any`.
2. **Options & limit structs (`<= 5` args, zero bare bools):** Every public entry point accepts `source: bytes | str | PathLike[str]` plus `<= 2` keyword-only arguments (`declared_hint`, `options`), and every Hop-2 entry point accepts `source` plus `<= 3` keyword-only arguments (`locator`, `expected_sha256`, `options`), folding boolean toggles and numeric caps inside module-local `@dataclass(frozen=True, slots=True)` `*Options` structs (and internal `_security.zip.ZipLimits`) to satisfy `FBT` and `PLR0913`.
3. **Exhaustive format-native discriminated unions:** Every tagged failure union uses format-native `Literal[...]` error codes checked with `match` + `typing.assert_never`; callers distinguish failures via `isinstance(result, <Module>Failure)` rather than truthiness (`truthy-bool`).
4. **No stdlib `xml.etree` (`S314`) and no broad `except Exception` (`BLE001`):** XML parsing uses hardened `lxml.etree` strictly inside `_security.xml`; `_security.zip.classify_pk_container` uses pure-Python central-directory + bounded `[Content_Types].xml` regex scanning with zero XML libraries (`S314`); error handling catches concrete exception classes (`SecurityError`, `OSError`, `UnicodeDecodeError`, `zipfile.BadZipFile`, `zlib.error`, `lzma.LZMAError`, `lxml.etree.XMLSyntaxError`, `pypdf.errors.PdfReadError`, `json.JSONDecodeError`).

---

## 3. Uniform per-module design pattern & Wave-3 evaluation bridge

**Design invariant:** There is **no** `doc_extract.types`, **no** shared `DocumentMetadata`/`CoverageGap`/`EmbeddedArtifact`/`ExtractionFailure`/`IntakeNotice`, and **no** `upstream_notices` plumbing. Each peer module defines only the exact narrow `Literal[...]` codes and immutable dataclasses belonging to its own format domain (see §5 and §6.1–§6.8 for exact definitions). Across independent modules, types follow one consistent shape convention without sharing code:

- **Failures (`<Mod>Failure`):** Immutable `@dataclass(frozen=True, slots=True)` carrying `error_code: <Mod>FailureCode`, `reason: str`, and optional `detail: str | None = None`. Every module catches `_security.error.SecurityError` at entry/Hop-2 boundaries and maps `exc.code` exhaustively via `match exc.code` + `typing.assert_never` into its own `<Mod>Failure`, translating `"corrupt_or_empty_archive"` to `"corrupt_or_empty_archive"` inside `unwrap`/`zip` and to `"corrupt_or_empty_document"` inside `sniff`/`docx`/`xlsx`/`pptx`.
- **Metadata (`<Mod>Metadata` on document/XML adapters):** Isolates untrusted `declared` properties (`title`, `author`, `published_date`, etc.) from format-native `computed_notices` (such as `owner_permissions_notice` on `PdfMetadata`, `encoding_override`/`single_byte_fallback`/`cfemail_decoded`/`browser_rendered_dom` on `HtmlMetadata`, `unextracted_media` on `DocxMetadata`, `stale_app_xml`/`dangling_section_list` on `PptxMetadata`) and `governance_labels` (`XlsxMetadata`).
- **Diagnostics (`<Mod>Gap`) & child descriptors (`PdfAttachment`, `HtmlIframeArtifact`, `DocxEmbedding`, `PptxEmbedding`, `ZipEntryArtifact`):** Emitted flat on native Hop-1 results using format-scoped code subsets rather than one giant global union.
- **Framing-free spans (`<Mod>Span` on text-bearing adapters):** Each text-bearing adapter computes `(start, end, basis)` locally over its own `plain_reading_order` (or `PlainText.text`), omitting synthetic banners like `[Page 464]\n` (§4.4).

### Evaluation harness mapping bridge (Wave 3 reference)

In `tests/evaluation/models.py`, all `29` terminal `failure` cases assert error codes via `FactCheck(kind="gap_present", ...)` on `CandidateOutput`, while `metadata_equals` reads scalar keys out of `CandidateOutput.metadata[scope]`. When Wave 3 implements the test adapter bridging standalone intake + independent modules to `CandidateOutput`, the **harness runner itself** composes `unwrap_single_layer -> sniff_format -> doc_extract.<format>` (for mixed cases, or invokes `doc_extract.<format>` directly for single-format tests) and retains intake notices externally into `meta: dict[str, str]` without touching adapter internals:

1. **Before adapter call (mixed path):** Run `unwrap_res = unwrap_single_layer(source, declared_hint=hint)`:
   - If `isinstance(unwrap_res, UnwrapFailure)` -> emit failed `CandidateOutput(error_code=unwrap_res.error_code, gap_codes=(unwrap_res.error_code,), primary_text="", ...)`.
   - If `unwrap_res.compression_notice is not None` -> record `meta["compression_wrapper"] = unwrap_res.compression_notice`.
   - Run `sniff_res = sniff_format(unwrap_res.payload, declared_hint=unwrap_res.remaining_hint, options=...)`:
     - If `isinstance(sniff_res, SniffFailure)` -> emit failed `CandidateOutput` preserving already-recorded `meta["compression_wrapper"]` (so `TF-21` `archive.rar.gz` retains `compression_wrapper="gzip"` on failure!).
     - If `sniff_res.hint_mismatch_notice is not None` -> record `meta["hint_provenance"] = sniff_res.hint_mismatch_notice`.
2. **During/after adapter call (`doc_extract.<format>(payload, options=...)`):**
   - If `isinstance(res, PdfFailure | HtmlFailure | DocxFailure | XlsxFailure | PptxFailure | XmlFailure | ZipFailure | TextFailure)` -> emit failed `CandidateOutput(error_code=res.error_code, gap_codes=(res.error_code,), primary_text="", metadata=meta)`.
   - Otherwise project adapter-native fields cleanly on top of `meta` (retaining `meta["compression_wrapper"]` alongside `PdfMetadata` `meta["access_notice"] = "owner_permissions_notice"` cleanly on `TF-18` `report.pdf.gz`!):

| Evaluation `scope` / Assertion Key | Source Across Caller-Retained Intake + Independent Adapter Outputs |
| :--- | :--- |
| `primary_text` | `PdfDocument` / `HtmlDocument` / `DocxDocument` / `XlsxWorkbook` / `PptxDeck` / `XmlDocument` `.plain_reading_order`; `PlainText.text`; `ZipInventory.summary_text` (`""` on any `*Failure`) |
| `author`, `published_date` | Adapter native `res.metadata.declared.author`, `res.metadata.declared.published_date` (when format exposes declared metadata) |
| `compression_wrapper` | Retained directly by Wave-3 runner from `UnwrapResult.compression_notice` (`"gzip"`, `"bz2"`, `"xz"`; `TF-17`, `TF-18`, `TF-21`, `RW-04-18`) |
| `hint_provenance` | Retained directly by Wave-3 runner from `SniffResult.hint_mismatch_notice` (`"hint_mismatch_notice"`; `TF-72`, `TF-73`) |
| `access_notice` | `"owner_permissions_notice"` when `isinstance(res, PdfDocument)` and `res.metadata.owner_permissions` (`TF-18`, `TF-70`, `RW-03-04`) |
| `resolved_encoding` | `res.resolved_encoding` on `HtmlDocument` (`"utf-8"`, `"cp1252"`; `TF-11`, `TF-12`) |
| `governance_label` | First `res.metadata.governance_labels[0].label` on `XlsxWorkbook` (`"Confidential"`; `TF-55`) |
| `computed_slide_count` | `str(res.computed_slide_count)` on `PptxDeck` (`TF-46`, `RW-07-07`..`10`) |
| `date_epoch` | `str(res.date_epoch)` on `XlsxWorkbook` (`"1900"` / `"1904"`; `TF-52`, `TF-53`, `RW-06-04`) |
| `alpha_number_format` | Sheet `"Alpha"` cell `A1` `number_format` on `XlsxWorkbook` (`"0%"`, `'"£"0.00'`; `TF-50`, `TF-51`) |
| `plain_reading_order` | `res.plain_reading_order` (`PdfDocument`, `DocxDocument`, `XlsxWorkbook`, `PptxDeck`, `HtmlDocument`, `XmlDocument`) |
| `primary_article` | `res.primary_article` (`HtmlDocument`; `TF-65`) |
| `decoded_bytes` | `res.decoded_stream_bytes` on `PdfDocument` (`TF-09`, `RW-03-01`, `RW-03-02`) |
| `source_span_sample` | Source slice indexing into `plain_reading_order` (or `PlainText.text`) via native `text_spans`, excluding `[Page 464]\n` framing (`TF-39`, `RW-03-01`) |

---

## 4. Opt-in stateless security helpers (`_security.*` ONLY) & resource budget matrix

### Resource budgets and numeric caps (all 3 required disclosures per cap)

Every memory, expansion, decoded-stream, or payload cap across `_security.fs`, `unwrap`, `_security.zip`, `pdf`, and `html` is governed below. Each limit enforces at most one cap per failure mode and reconciles `TF-02`, `TF-09`, `TF-20`, `TF-45`, `RW-03-01`/`03`, `RW-04-10`, `RW-05-01` (`267.57 MB` ZIP -> `363.9 MB` HTML), and `RW-06-07` (`32.91 MB` `sheet8.xml`):

| Guard / Limit | (1) Exact Component & Scope | (2) Empirical Measurement / Fixture Derivation | (3) Status (`hard invariant` vs `provisional default`) |
| :--- | :--- | :--- | :--- |
| **`_security.fs` `max_input_bytes`** | `_security.fs.open_regular_source`, parameterized per caller | `RW-05-01` `bd045912.zip` (`267,570,687` B raw) > `256 MiB`; `RW-03-05` (`19.08 MB`); `RW-04-10` (`14.46 MB`) | **Provisional defaults:** `512 MiB` (`536,870,912` B) on `UnwrapOptions` (fd pass-through when uncompressed), `SniffOptions`, & `ZipOptions`; `64 MiB` (`67,108,864` B) on single-doc format adapters (caller-overridable, e.g., to extract an oversized PDF). |
| **Single-stream unwrap bounds** | `doc_extract.unwrap.unwrap_single_layer` streaming one wrapper | `TF-20` (`8 MiB` zeros, ratio `~1,000:1`); `RW-04-18` (`2,057` B Bronze `.gz`) | **Hard invariant:** 1 wrapper layer max + nested-magic fail-closed (`TF-19`). **Provisional defaults:** `max_compressed_bytes = 64 MiB` (only compressed wrapper bytes), `max_decompressed_bytes = 64 MiB`, `max_expansion_ratio = 100.0`, `ratio_floor_bytes = 1 MiB` (`1,048,576` B; catches `TF-20` via ratio). |
| **Streaming ZIP Hop-1 bounds** | `doc_extract.zip` via `_security.zip` (`64 KiB` chunked CRC + SHA-256, zero full buffering) | `TF-02` (`64 B` forged header -> `2 MiB` DEFLATE, `~1,000:1`); `RW-05-01` (`267.57 MB` -> `363.9 MB` HTML, ratio `~1.36:1`, `<= 128 MiB` heap) | **Hard invariants:** reject `actual_bytes != ZipInfo.file_size`, path traversal/NUL/drive/symlink/case-collision (`TF-03`..`05`), and any encrypted entry (`TF-26`). **Provisional defaults:** `max_total_uncompressed_bytes = 512 MiB`, `max_member_uncompressed_bytes = 512 MiB`, `max_expansion_ratio = 100.0` (`> 1 MiB` floor), `max_entries = 10_000`. |
| **Hop-2 ZIP member materialize cap** | `zip.extract_member` (`_security.zip.read_verified_zip_member`, returns `bytes`) | `TF-02` (`2 MiB` bomb); `TF-24` (`reports/company-T01.xhtml`); `RW-05-01` (`363.9 MB` HTML if pulled) | **Hard invariants:** safety checks + forged size + `expected_sha256`. **Provisional default:** `max_member_bytes = 64 MiB`, `max_expansion_ratio = 100.0` (`> 1 MiB` floor; caller raises explicitly to pull `bd045912.zip`'s `363.9 MB` member). |
| **OOXML DOM (`docx`/`pptx`) caps** | `doc_extract.docx` and `doc_extract.pptx` (`_security.zip` validation) | `TF-45` (`17 MiB` `word/media/padding.xml` > `16 MiB` cap); `RW-07-05` (`648 KB`); `RW-07-07` (`2.48 MB`) | **Hard invariant:** prolog `<!DOCTYPE>` blocked (`TF-44`). **Provisional defaults:** `max_member_bytes = 16 MiB` (`16,777,216` B, enforced across **all** archive entries catching `word/media/*` bombs like `TF-45`), `max_total_uncompressed_bytes = 128 MiB`, `max_expansion_ratio = 100.0` (`> 1 MiB` floor). |
| **XLSX streaming vs buffered caps (`OPD-2`)** | `doc_extract.xlsx` (`_security.zip` + `_security.xml.iterparse`) | `RW-06-07` (`8.68 MB` ZIP, `sheet8.xml` = `32.91 MB` uncompressed, `1.71M` cells); `RW-06-06` `4fdd79f2.xlsx` | **A2 settled defaults:** `max_cells: int | None = None`, `max_rows: int | None = None` (uncapped by default). **Provisional container bounds:** `max_buffered_member_bytes = 16 MiB` (non-sheet XML parts), `max_streamed_part_bytes = 64 MiB` (`xl/worksheets/*.xml`, `xl/sharedStrings.xml` — admits `32.91 MB` `sheet8.xml`), `max_total_uncompressed_bytes = 256 MiB`, `max_expansion_ratio = 100.0` (`> 1 MiB` floor). **Hard invariant:** header-only `<!DOCTYPE>` block (`TF-56`). |
| **PDF preflight stream & XObject caps** | `doc_extract.pdf` (`pypdf` preflight before `pypdfium2`) | `TF-09` (`65 MiB` `FlateDecode`); `RW-03-01` (`17.40 MB` decoded, `494p`); `RW-03-03` (`1,605p`) | **Hard invariant:** zero decompression of `/Subtype /Image` streams (`SC-05(b)`). **Provisional defaults:** `max_decoded_stream_bytes = 64 MiB` (`67,108,864` B) cumulative across decoded non-image streams + `/ObjStm`, `max_form_xobject_bytes = 2_000_000` B, `max_form_xobject_depth = 16`, `max_filter_chain_depth = 4`. |
| **HTML passive script JSON caps (`OPD-4`)** | `doc_extract.html` (`HtmlOptions`) | `A4` decision + `RW-04-10` (`14.46 MB` iXBRL, `92.5 MiB` `tracemalloc`) | **A4 settled defaults:** `max_passive_script_bytes = 1 MiB` (`1,048,576` B) per payload, `max_total_passive_script_bytes = 4 MiB` (`4,194,304` B) per document. |

### 4.1 `_security/error.py` & `_security/fs.py` (security exceptions & POSIX regular-file ingress)

```python
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from os import PathLike
from typing import BinaryIO, Literal, TypeAlias

SecurityErrorCode: TypeAlias = Literal[
    "unsafe_filesystem_path",
    "input_size_exceeded",
    "zip_bomb_or_budget_exceeded",
    "unsafe_archive_path",
    "unsafe_archive_symlink",
    "duplicate_case_entry",
    "locked_or_unsafe",
    "artifact_not_found",
    "sha256_mismatch",
    "corrupt_or_empty_archive",
    "forbidden_xml_doctype",
]


class SecurityError(Exception):
    """Stateless security helper exception translated locally by each caller."""

    def __init__(
        self, code: SecurityErrorCode, reason: str, *, detail: str | None = None
    ) -> None:
        super().__init__(reason)
        self.code = code
        self.reason = reason
        self.detail = detail


@dataclass(frozen=True, slots=True)
class OpenedSource:
    stream: BinaryIO  # Owned seekable BytesIO (for bytes) or fd-backed file (closed cleanly)
    byte_length: int
    from_filesystem: bool


@contextmanager
def open_regular_source(
    source: bytes | str | PathLike[str], *, max_input_bytes: int
) -> Iterator[OpenedSource]: ...
```

- When `source` is `bytes`: validate `len(source) <= max_input_bytes` without copying (`io.BytesIO` shares buffer view lazily in CPython), raising `SecurityError("input_size_exceeded", ...)` if oversized.
- When `source` is `str | PathLike[str]`: open atomically via `os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)`, immediately `os.fstat(fd)`:
  - Any `OSError` (`ELOOP` symlink, `ENOENT`, `EACCES`, special device failure) or `not stat.S_ISREG(st.st_mode)` closes `fd` cleanly in `finally` and raises `SecurityError("unsafe_filesystem_path", ...)`.
  - Check `st.st_size <= max_input_bytes` **before reading a single byte**; if exceeded, close `fd` and raise `SecurityError("input_size_exceeded", ...)`.
  - Wrap `fd` via `os.fdopen(fd, "rb", closefd=True)` as a seekable regular stream (passing directly into `zipfile.ZipFile` for streaming `.zip`/`.xlsx` without materializing `267.57 MB` into RAM).

### 4.2 `_security/zip.py` (hardened ZIP & OOXML container helpers)

All `_security.zip` entry points fold streaming limits into a frozen config dataclass so every helper takes `<= 5` parameters (`PLR0913` compliant) and raises `SecurityError` on violation:

```python
@dataclass(frozen=True, slots=True)
class ZipLimits:
    max_entries: int = 10_000
    max_total_uncompressed_bytes: int = 128 * 1024 * 1024
    max_member_bytes: int = 16 * 1024 * 1024
    max_expansion_ratio: float = 100.0
    ratio_floor_bytes: int = 1024 * 1024
    max_input_bytes: int = 64 * 1024 * 1024
```

- **`normalize_and_validate_entries(zf: zipfile.ZipFile, *, max_entries: int) -> tuple[ValidatedZipEntry, ...]`:**
  1. Reject `len(infos) > max_entries` -> `SecurityError("zip_bomb_or_budget_exceeded", ...)`.
  2. Reject whole-archive if `any(info.flag_bits & 0x1 != 0 for info in infos)` (`TF-26`) -> `SecurityError("locked_or_unsafe", ...)`.
  3. On every `ZipInfo`: reject NUL bytes, leading `/` or `\`, Windows drive prefixes (`len >= 2 and name[1] == ":"`), backslash separators or raw `..` segments before `posixpath.normpath` resolution -> `SecurityError("unsafe_archive_path", ...)` (`TF-03`). Reject symlink mode (`stat.S_ISLNK(info.external_attr >> 16)`) -> `SecurityError("unsafe_archive_symlink", ...)` (`TF-04`). Check `norm_name.casefold()` uniqueness -> `SecurityError("duplicate_case_entry", ...)` (`TF-05`).
- **`stream_entry_verified(zf: zipfile.ZipFile, info: zipfile.ZipInfo, *, limits: ZipLimits, collect_bytes: bool) -> StreamedEntryResult`:**
  - Opens `zf.open(info, "r")` (catching `zipfile.BadZipFile`, `RuntimeError`, `zlib.error`, `EOFError` -> `SecurityError("corrupt_or_empty_archive" | "locked_or_unsafe", ...)`) and iterates `64 KiB` chunks while updating `hashlib.sha256()`, accumulating `actual_bytes`, aborting **mid-stream** whenever:
    - `actual_bytes > limits.max_member_bytes` -> `SecurityError("zip_bomb_or_budget_exceeded", ...)`;
    - `actual_bytes > limits.ratio_floor_bytes` and `actual_bytes / max(info.compress_size, 1) > limits.max_expansion_ratio` -> `SecurityError("zip_bomb_or_budget_exceeded", ...)` (`TF-02`).
  - After EOF, verifies `actual_bytes == info.file_size`; mismatch -> `SecurityError("zip_bomb_or_budget_exceeded", ...)` (catches forged headers even for small bombs).
- **`read_verified_zip_member(source: bytes | str | PathLike[str], *, locator: str, expected_sha256: str | None, limits: ZipLimits) -> bytes`:**
  - Validates `source` via `_security.fs.open_regular_source(..., max_input_bytes=limits.max_input_bytes)`, runs `normalize_and_validate_entries`, looks up normalized `locator` (`SecurityError("artifact_not_found", ...)` if absent), streams with `collect_bytes=True`, and checks `expected_sha256` if provided (`SecurityError("sha256_mismatch", ...)`).
- **`classify_pk_container(zf: zipfile.ZipFile, *, max_entries: int) -> Literal["docx", "xlsx", "pptx", "zip", "disallowed_macro"]`:**
  - Pure stdlib only (**zero `xml.etree` `S314` and zero `lxml`** so `doc_extract.sniff` stays 100% core stdlib!). Calls `normalize_and_validate_entries(zf, max_entries=max_entries)`, checks lowercase normalized member names **macro indicators first**: checks any `*/vbaProject.bin` / `vbaProject.bin` entry or reads `[Content_Types].xml` strictly via `stream_entry_verified(..., limits=ZipLimits(max_member_bytes=1024 * 1024), collect_bytes=True)` (never raw `zf.read()`, enforcing expansion-ratio and forged-size checks so a `[Content_Types].xml` ZIP bomb fails closed during `sniff_format`) and scans it case-insensitively with regex for `.macroEnabled.` / `vbaProject`, ensuring `.docm`/`.xlsm`/`.pptm` carrying `xl/workbook.xml` + `xl/vbaProject.bin` per `TF-16` always classify as `"disallowed_macro"` rather than `"xlsx"`, then maps `"word/document.xml"` -> `"docx"`, `"xl/workbook.xml"` -> `"xlsx"`, `"ppt/presentation.xml"` -> `"pptx"`, otherwise `"zip"`.

### 4.3 `_security/xml.py` (DOCTYPE prolog guard & hardened `lxml.etree` factories)

- **`scan_prolog_for_doctype(head_bytes: bytes) -> None`:** Scans leading XML bytes (up to `64 KiB`, skipping UTF-8/16 BOM, `<?...?>` PIs, whitespace, and `<!--...-->` comments); raises `SecurityError("forbidden_xml_doctype", ...)` (`TF-06`, `TF-44`, `TF-56`) case-insensitively on `<!DOCTYPE` or `<!ENTITY` before `lxml` runs (`RW-06-07` header-only check preserves streaming speed).
- **Parser & streaming factories (`create_hardened_xml_parser`, `iterparse_xml_stream`):** Constructs `lxml.etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True, huge_tree=False)` for bounded DOM parts (`docx`, `pptx`, `xml`, XLSX small parts) and `lxml.etree.iterparse(stream, events=("start", "end"), resolve_entities=False, load_dtd=False, no_network=True, huge_tree=False)` clearing processed elements + ancestors immediately inside single-pass `doc_extract.xlsx`. Contains **zero** `docProps` parsing (`docx`, `xlsx`, and `pptx` each read their own `docProps` XML locally).

### 4.4 Framing-free local span invariant (per text-bearing adapter, zero shared `_spans` module)

Every text-bearing format module (`pdf`, `html`, `docx`, `xlsx`, `pptx`, `xml`, `text`) computes its own format-native `*Span(start, end, basis, ...)` tuples via a ~15-line module-local function over `(segment_text, is_synthetic_framing)`:

- Concatenates `segment_text` cleanly in reading order (producing `plain_reading_order` or `PlainText.text`), tracking `cursor` in `len(segment_text.encode("utf-8"))` when `span_basis == "utf8_bytes"` (default per `OPD-3`) or `len(segment_text)` when `span_basis == "unicode_codepoints"`.
- Records `*Span(start=cursor, end=end, basis=span_basis)` **exclusively when `not is_synthetic_framing`**, guaranteeing synthetic banners such as `[Page 464]\n`, `[Sheet Summary]\n`, or `[Slide 2]\n` never shift or appear inside source-content ranges and `utf8_bytes` spans align strictly on valid UTF-8 codepoint boundaries (`SC-19(b)`, `TF-39`, `RW-03-01`).

---

## 5. Standalone composable intake (`doc_extract.unwrap`, `doc_extract.sniff`)

Mixed-format callers compose `unwrap_single_layer -> sniff_format -> match -> doc_extract.<format>` cleanly with zero shared `types`, zero shared intake wrapper, and **zero `upstream_notices` parameters** — mixed callers hold `UnwrapResult.compression_notice` and `SniffResult.hint_mismatch_notice` alongside the adapter's native output:

```mermaid
flowchart TD
    Caller["Mixed Caller or Thin CLI"] --> Unwrap["unwrap_single_layer(source, declared_hint=..., options=...)"]
    Unwrap -->|Unsafe path, oversized, bomb, corrupt, or nested .gz/.bz2/.xz| FailUnwrap["UnwrapFailure"]
    Unwrap -->|UnwrapResult: payload, remaining_hint, compression_notice| HoldNotice["Caller keeps compression_notice externally"]
    HoldNotice --> Sniff["sniff_format(payload, declared_hint=remaining_hint, options=...)"]
    Sniff -->|raw .gz, .rar/.tar, disallowed, text-for-binary, corrupt| FailSniff["SniffFailure (caller keeps compression_notice)"]
    Sniff -->|SniffResult: target_format, hint_mismatch_notice| Match["Caller matches target_format and keeps intake notices"]
    Match -->|calls target doc_extract format module directly| Adapter["Independent Format Module"]
    Adapter -->|Format-native Result or *Failure| Done["Caller combines retained intake notices + native result"]
```

### 5.1 `doc_extract.unwrap`

```python
UnwrapErrorCode: TypeAlias = Literal[
    "unsafe_filesystem_path",
    "input_size_exceeded",
    "compression_budget_exceeded",
    "corrupt_or_empty_archive",
    "nested_compression",
]


@dataclass(frozen=True, slots=True)
class UnwrapFailure:
    error_code: UnwrapErrorCode
    reason: str
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class UnwrapOptions:
    max_input_bytes: int = 512 * 1024 * 1024
    max_compressed_bytes: int = 64 * 1024 * 1024
    max_decompressed_bytes: int = 64 * 1024 * 1024
    max_expansion_ratio: float = 100.0
    ratio_floor_bytes: int = 1024 * 1024


@dataclass(frozen=True, slots=True)
class UnwrapResult:
    payload: (
        bytes | str | PathLike[str]
    )  # Unwrapped bytes if compressed; original source untouched if not
    wrapper: Literal["gzip", "bz2", "xz"] | None
    remaining_hint: str | None
    compression_notice: str | None = (
        None  # "gzip" | "bz2" | "xz" when unwrapped; None otherwise
    )


def unwrap_single_layer(
    source: bytes | str | PathLike[str],
    *,
    declared_hint: str | None = None,
    options: UnwrapOptions | None = None,
) -> UnwrapResult | UnwrapFailure: ...
```

- Magic prefixes checked (reading at most initial `16` bytes on path streams via `_security.fs`): `\x1f\x8b` (`gzip`), `BZh` (`bz2`), `\xfd7zXZ\x00` (`xz`).
- **If not compressed:** validates `_security.fs` `max_input_bytes` (`512 MiB` so `RW-05-01` `bd045912.zip` passes without copying into RAM!) and returns `UnwrapResult(payload=source, wrapper=None, remaining_hint=declared_hint, compression_notice=None)` with zero full-file allocation.
- **If compressed:** verifies raw compressed stream size `<= max_compressed_bytes` (`64 MiB`), streams `64 KiB` decompressed chunks via `zlib.decompressobj(16 + zlib.MAX_WBITS)` / `bz2.BZ2Decompressor()` / `lzma.LZMADecompressor()`, aborting immediately (`compression_budget_exceeded`) if decoded size exceeds `max_decompressed_bytes` (`64 MiB`) or ratio exceeds `max_expansion_ratio` (`100.0`) above `ratio_floor_bytes` (`1 MiB`, catching `TF-20`). Corrupt streams return `UnwrapFailure("corrupt_or_empty_archive", ...)`.
- Hint stripping: removes matching trailing wrapper suffix (`.gz`, `.bz2`, `.xz`) or wrapper MIME (`application/gzip`, `application/x-gzip`, `application/x-bzip2`, `application/x-xz`) into `remaining_hint` (if no inner suffix remains, e.g., extensionless Bronze `fca_nsm-00a1fdc7` with `.gz` hint, sets `remaining_hint = None`, avoiding false hint mismatches on `SC-10(a)`).
- Nested wrapper check: inspects unwrapped output prefix for `\x1f\x8b` / `BZh` / `\xfd7zXZ\x00`; if present, fails closed immediately with `UnwrapFailure("nested_compression", ...)` (`TF-19`, `SC-11`). Trailing compressed members in multi-member `.gz` (`unused_data`) also fail closed if compressed magic repeats (`nested_compression`).

### 5.2 `doc_extract.sniff` (Normative Table 1 sole owner)

```python
FormatTarget: TypeAlias = Literal[
    "pdf", "html", "docx", "xlsx", "pptx", "xml", "zip", "text"
]

SniffErrorCode: TypeAlias = Literal[
    "unsafe_filesystem_path",
    "input_size_exceeded",
    "requires_unwrap",
    "disallowed_format",
    "unsupported_archive",
    "corrupt_or_empty_document",
    "incompatible_text_for_binary_hint",
    "invalid_encoding",
    "invalid_utf8",
    "locked_or_unsafe",
    "unsafe_archive_path",
    "unsafe_archive_symlink",
    "duplicate_case_entry",
    "zip_bomb_or_budget_exceeded",
]


@dataclass(frozen=True, slots=True)
class SniffFailure:
    error_code: SniffErrorCode
    reason: str
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class SniffOptions:
    allow_standalone_xml: bool = True
    disallow_legacy_binary: bool = True
    disallow_macros: bool = True
    max_input_bytes: int = 512 * 1024 * 1024
    max_pk_entries: int = 10_000


@dataclass(frozen=True, slots=True)
class SniffResult:
    target_format: FormatTarget
    remaining_hint: str | None
    hint_mismatch_notice: str | None = (
        None  # "hint_mismatch_notice" when hint conflicted with bytes
    )


def sniff_format(
    source: bytes | str | PathLike[str],
    *,
    declared_hint: str | None = None,
    options: SniffOptions | None = None,
) -> SniffResult | SniffFailure: ...
```

Exact Normative Table 1 precedence (catching `SecurityError` from `_security.fs` and pure-Python `_security.zip` into `SniffFailure`):
1. Compressed wrapper magic (`.gz`, `.bz2`, `.xz`) -> `SniffFailure("requires_unwrap", ...)`.
2. Legacy binary OLE2 (`\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1` `.doc`/`.xls`/`.ppt`) or legacy hint (`.doc`) when `disallow_legacy_binary=True` -> `SniffFailure("disallowed_format", ...)` (`TF-15`).
3. Unsupported archives: RAR4 (`Rar!\x1a\x07\x00`), RAR5 (`Rar!\x1a\x07\x01\x00`), or POSIX `tar` (`ustar` at byte offset `257`) -> `SniffFailure("unsupported_archive", ...)` (`TF-21`, `TF-22`, `TF-27`..`29`, `SC-14`).
4. `%PDF-` within first `1024` bytes -> `target_format = "pdf"` (if HTML hint -> `hint_mismatch_notice = "hint_mismatch_notice"` `TF-72`).
5. `PK\x03\x04` or `PK\x05\x06` -> inspects central directory via `_security.zip.classify_pk_container(..., max_entries=options.max_pk_entries)` (zero `lxml`, rejecting encrypted/traversal/symlink/duplicate entries via `SecurityError`): `"disallowed_macro"` (`.docm`/`.xlsm`/`.pptm` when `disallow_macros=True`) -> `SniffFailure("disallowed_format", ...)` (`TF-16`); otherwise `"docx" | "xlsx" | "pptx" | "zip"`.
6. **Empty payload (`len == 0`) & BOMless multi-byte encodings (`TF-13`):**
   - **Empty payload (`b""`):** Binary container hint (`pdf`, `docx`, `xlsx`, `pptx`, `zip`, `gz`, `bz2`, `xz`) -> `SniffFailure("corrupt_or_empty_document", ...)`; HTML/XHTML hint (`.html`, `.htm`, `.xhtml`, `text/html`) -> `target_format = "html"`; standalone XML hint (`.xml`, `application/xml`, `text/xml`) -> `SniffFailure("disallowed_format", ...)` if `not options.allow_standalone_xml`, else `target_format = "xml"`; otherwise `target_format = "text"`.
   - **BOMless UTF-16/UTF-32 null-interleaved prefix (e.g. `TF-13` `b"<\x00m\x00e\x00t\x00a\x00"`):** Binary container hint -> `SniffFailure("incompatible_text_for_binary_hint", ...)`; HTML/XHTML hint OR stripped-NUL ASCII prefix matching `<html` / `<!doc` / `<meta` / `<?xml` -> route `target_format = "html"` (where `doc_extract.html` validates narrow-charset anti-spoofing -> `HtmlFailure("invalid_encoding", ...)`, `TF-13`); otherwise `SniffFailure("invalid_encoding", ...)`.
7. **Text & Markup classification:**
   - HTML (`<!DOCTYPE html`, `<html`, `<head`, `<body`, `<div`, `<script`, `<template`, or XHTML `<?xml` + XHTML namespace / HTML tags) -> `target_format = "html"` (sets `hint_mismatch_notice = "hint_mismatch_notice"` on `.pdf` hint `TF-73`, `SC-07`).
   - Non-HTML XML (`<?xml` or clean well-formed XML root element) -> if `not options.allow_standalone_xml`: `SniffFailure("disallowed_format", ...)` (`TF-74`, `SC-09`), else `target_format = "xml"`.
   - Valid UTF-8/single-byte printable prose paired with a **binary container hint** (`pdf`, `docx`, `xlsx`, `pptx`, `zip`, `gz`, `bz2`, `xz` — e.g. `b"404 Not Found"`, `TF-14`, `SC-08`) -> `SniffFailure("incompatible_text_for_binary_hint", ...)`.
   - Printable valid UTF-8 -> `target_format = "text"`; malformed UTF-8 with binary control bytes and unknown magic -> `SniffFailure("invalid_utf8" | "corrupt_or_empty_document", ...)` (`TF-10`).

### Discriminating dry-run traces (Intake & Adapters)

1. **`report.pdf.gz` (`declared_hint="report.pdf.gz"`, owner-locked `SC-10(b)`):** `unwrap_single_layer` -> `UnwrapResult(pdf_bytes, "gzip", remaining_hint="report.pdf", compression_notice="gzip")` (caller stores `"gzip"`!) -> `sniff_format(..., declared_hint="report.pdf")` -> `SniffResult("pdf", "report.pdf", hint_mismatch_notice=None)` (zero spurious hint mismatch!) -> caller calls `doc_extract.pdf.extract_pdf(pdf_bytes)` -> `PdfDocument` (`metadata.owner_permissions=True`), paired by caller with `compression_wrapper="gzip"`!
2. **`nested.html.gz.gz` (`SC-11`, `TF-19`):** `unwrap_single_layer` decompresses outer layer, detects `\x1f\x8b` prefix in output, returns `UnwrapFailure("nested_compression", ...)` immediately without calling `sniff_format`.
3. **`archive.rar.gz` (`SC-11`, `TF-21`):** `unwrap_single_layer` unwraps boundedly (`compression_notice="gzip"`, retained by caller) -> `sniff_format(...)` -> sees `Rar!` -> returns `SniffFailure("unsupported_archive", ...)` while caller retains `compression_notice="gzip"` externally.
4. **`e93c247b...html` (`%PDF-` bytes + `.html` hint, `SC-07`, `TF-72`):** `sniff_format` returns `SniffResult("pdf", ..., hint_mismatch_notice="hint_mismatch_notice")`; calling `doc_extract.html.extract_html` directly returns `HtmlFailure("typed_target_mismatch", ...)` immediately.
5. **`b"404 Not Found"` + `.pdf` hint (`SC-08`, `TF-14`):** Rejected by `sniff_format` as `SniffFailure("incompatible_text_for_binary_hint", ...)`, AND rejected if passed directly to `extract_pdf` (`PdfFailure("typed_target_mismatch", ...)`).

---

## 6. Eight independent format modules (`doc_extract.<format>`)

All direct calls validate input safety via `_security.fs` (`options.max_input_bytes`), catch `_security.error.SecurityError` locally into their own native `*Failure`, and enforce strict target signature/package agreement fail-closed (`typed_target_mismatch` on wrong formats, raw `.gz`/`.bz2`/`.xz`, RAR/tar, or plain-text error pages under binary modules). Calling any `doc_extract.<format>` with raw `.gz` never decompresses implicitly (`SC-10(c)`), and zero adapter accepts `upstream_notices`.

### 6.1 `doc_extract.pdf` (`[pdf]`, `ADR-001`, `ADR-004`)

```python
PdfFailureCode: TypeAlias = Literal[
    "unsafe_filesystem_path",
    "input_size_exceeded",
    "typed_target_mismatch",
    "corrupt_or_empty_document",
    "locked_or_unsafe",
    "disallowed_pdf_filter",
    "pdf_decoded_budget_exceeded",
    "raster_dominated",
    "empty_static",
    "artifact_not_found",
    "sha256_mismatch",
]

PdfGapCode: TypeAlias = Literal[
    "image_dominated",
    "inline_raster_omission",
    "suppression_summary",
    "strikeout_annotation",
    "cropbox_clipping",
    "embedded_document_not_expanded",
    "broken_text_encoding",
    "empty_static",
]


@dataclass(frozen=True, slots=True)
class PdfFailure:
    error_code: PdfFailureCode
    reason: str
    detail: str | None = None


PdfBox: TypeAlias = tuple[float, float, float, float]


@dataclass(frozen=True, slots=True)
class PdfOptions:
    escalation_policy: Literal["fail_on_unusable", "signal_external_needs"] = (
        "signal_external_needs"
    )
    allow_empty_static: bool = False
    span_basis: Literal["utf8_bytes", "unicode_codepoints"] = "utf8_bytes"
    max_input_bytes: int = 64 * 1024 * 1024
    max_decoded_stream_bytes: int = 64 * 1024 * 1024
    max_form_xobject_bytes: int = 2_000_000
    max_form_xobject_depth: int = 16
    max_filter_chain_depth: int = 4
    include_markdown: bool = False
    page_numbers: tuple[int, ...] | None = None
    max_outline_entries: int = 2_000
    max_outline_depth: int = 16


@dataclass(frozen=True, slots=True)
class PdfDeclaredMetadata:
    title: str | None = None
    author: str | None = None
    subject: str | None = None
    extra: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class PdfMetadata:
    declared: PdfDeclaredMetadata = PdfDeclaredMetadata()
    owner_permissions: bool = False  # True -> "owner_permissions_notice" (SC-17)
    computed_notices: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PdfAttachment:
    locator: str  # /Filespec key/filename
    media_type: str
    size_bytes: int
    sha256: str


@dataclass(frozen=True, slots=True)
class PdfGap:
    code: PdfGapCode
    message: str
    location: str | None = None
    count: int | None = None
    bbox: PdfBox | None = None  # Upright CropBox-relative PDF page space (points)


@dataclass(frozen=True, slots=True)
class PdfOutlineEntry:
    title: str
    page_number: int | None  # 1-based physical page index when resolvable internally
    level: int  # 0-based nesting depth in flat pre-order traversal


@dataclass(frozen=True, slots=True)
class PdfSpan:
    start: int
    end: int
    basis: Literal["utf8_bytes", "unicode_codepoints"]


@dataclass(frozen=True, slots=True)
class PageRecord:
    page_number: int  # 1-based physical index
    width_pt: float
    height_pt: float
    cropbox: tuple[float, float, float, float]
    raster_coverage_ratio: float  # CTM union clipped to CropBox (excl. spacers)
    is_image_dominated: bool  # raster_coverage_ratio >= 0.50 or zero-text scan page
    digital_char_count: int
    plain_text: str


@dataclass(frozen=True, slots=True)
class PdfTable:
    table_id: str
    page_numbers: tuple[int, ...]  # Links logically split multi-page tables (SC-16)
    rows: tuple[tuple[str, ...], ...]
    unit_qualifiers: tuple[str, ...] = ()
    bbox: PdfBox | None = None  # Upright CropBox-relative box on page_numbers[0]


@dataclass(frozen=True, slots=True)
class PdfDocument:
    outcome: Literal["usable", "partial", "needs_ocr"]
    metadata: PdfMetadata
    pages: tuple[PageRecord, ...]
    tables: tuple[PdfTable, ...]
    plain_reading_order: str  # Zero Markdown #/**; TSV-framed tables (OPD-3)
    canonical_structured: str
    decoded_stream_bytes: (
        int  # Cumulative decoded non-image /Contents + /ObjStm bytes (Part C)
    )
    markdown: str | None
    text_spans: tuple[
        PdfSpan, ...
    ]  # Local framing-free offsets indexing plain_reading_order
    attachments: tuple[PdfAttachment, ...]
    gaps: tuple[PdfGap, ...]
    outlines: tuple[PdfOutlineEntry, ...] = ()


def extract_pdf(
    source: bytes | str | PathLike[str],
    *,
    options: PdfOptions | None = None,
) -> PdfDocument | PdfFailure: ...


def extract_attachment(
    source: bytes | str | PathLike[str],
    *,
    locator: str,  # /Filespec key/filename (e.g. "terms.txt" TF-38)
    expected_sha256: str | None = None,
    options: PdfOptions | None = None,
) -> bytes | PdfFailure: ...
```

- **Signature & preflight order (`ADR-001`):**
  1. Reject wrong prefix (`%PDF-` must appear in first `1024` bytes, catching raw `.gz` or wrong formats) or truncated/zero-object files -> `PdfFailure("typed_target_mismatch" | "corrupt_or_empty_document", ...)` (`tiny.pdf` `< 100ms`!).
  2. `pypdf.PdfReader`: if encrypted, call `decrypt("")` (with `cryptography`); empty-pw unlock succeeds (`decrypt("") != PasswordType.NOT_DECRYPTED`, accepting `PasswordType.USER_PASSWORD` or `PasswordType.OWNER_PASSWORD`, because ISO 32000 owner-locked PDFs with empty user password return `USER_PASSWORD`) setting `metadata.owner_permissions = True` and appending `"owner_permissions_notice"` to `metadata.computed_notices` (`TF-18`, `TF-70`, `RW-03-04`); user-lock fails closed (`PdfFailure("locked_or_unsafe", ...)`, `TF-71`, `RW-03-05`).
  3. Stream safety pass (strictly skipping decompression of `/Subtype /Image` pixel streams per `SC-05(b)`): validate `/Filter` chains against `{FlateDecode, ASCIIHexDecode, ASCII85Decode, LZWDecode, RunLengthDecode}` (`PdfFailure("disallowed_pdf_filter", ...)`, `TF-08`), depth `<= 4`, cumulative decoded non-image `/Contents` & `/ObjStm` bytes `<= max_decoded_stream_bytes` (`PdfFailure("pdf_decoded_budget_exceeded", ...)`, `TF-09`). Traverse Form XObjects deduplicated by `(objnum, gennum)` bounded at `max_form_xobject_bytes` / `max_form_xobject_depth` (`ADR-001`).
- **CTM-scaled structural raster coverage (`ADR-004` + `TF-33`/`34`/`36`/`76`/`77` fix):**
  1. Record every placed `/Subtype /Image` CTM bounding box clipped to page `/CropBox` (including `1x1`-pixel images scaled via CTM).
  2. Group placements by `(image_obj_ref, stream_sha256)` per page (`>= 10` tiles, e.g., `TF-36` `90` tiles, `RW-02-02` `89` tiles) and also consolidate `>= 20` distinct `< 0.005`-area micro-tile placements on a page (`RW-02-10`) into one `PdfGap("suppression_summary", ..., count=N)`, excluding consolidated tiles from un-tiled counts.
  3. Exclude non-tiled placements that are tiny structural spacers/hairlines: `min(rendered_w_pt, rendered_h_pt) <= 2.0 and rendered_area_ratio < 0.005`.
  4. On each page, compute clipped union area ratio `raster_coverage_ratio`:
     - If `>= 0.50` (or `digital_char_count == 0` and either `raster_coverage_ratio > 0.0` or `len(contents_bytes) >= 1024 and b"BT" not in contents_bytes` for zero-text vector/raster scans like `RW-01-11`): set `PageRecord.is_image_dominated = True` and append `PdfGap("image_dominated", ..., location=f"page:{p}")` (`TF-33`, `TF-76`, `TF-77`, `RW-01-11`, `RW-01-13`).
     - Else if any remaining non-spacer placement has `rendered_area_ratio >= 0.012` **or** the non-spacer clipped union coverage reaches `raster_coverage_ratio >= 0.012` (catching sliced multi-image letterheads whose individual tiles fall below `0.012`): append `PdfGap("inline_raster_omission", ..., location=f"page:{p}")` (`TF-34`, `TF-120`, `RW-02-06`, depth-3 signature rasters on `RW-02-01`/`RW-02-07`, avoiding false positives on `< 1.2%` letterhead logos).
  5. After `pypdfium2` text extraction (dropping `/StrikeOut` rects with `PdfGap("strikeout_annotation", ...)` and outside-`/CropBox` chars with `PdfGap("cropbox_clipping", ...)`, and checking raw extracted characters before whitespace normalization against unmapped `/Identity-H`/`/Identity-V` fonts lacking `/ToUnicode` plus Unicode `Cn`/`Mn`/`Cc`/`U+FFFD` corruption thresholds to emit `PdfGap("broken_text_encoding", ..., location=f"page:{p}")` per `ADR-004` without flagging valid non-Latin scripts), determine `yield_kind`: if **all** pages have `is_image_dominated` and non-repeating digital body chars `< 100` chars/page -> `"raster_dominated"` (`PdfFailure("raster_dominated", ...)` if `fail_on_unusable`, else `outcome = "needs_ocr"`); elif empty non-raster -> `"empty_static"`; elif `gaps` non-empty -> `"partial_with_gaps"` (`"partial"`, keeping full primary content on mixed digital+chart pages `TF-76`/`TF-77`/`RW-01-13` and `RW-01-02`/`08`); else `"usable"`.
- **Plain reading order, provenance, selective extraction, & Hop-2:** Gutter detection stitches multi-column reading order without `#`/`**` Markdown markers (`SC-15`, `TF-30`); adjacent continuation tables spanning `/CropBox` page breaks link into one `PdfTable` (`SC-16`); nearby currency/unit headers attach to `PdfTable.unit_qualifiers`; `PdfTable.bbox` (on `page_numbers[0]`) and geometric `PdfGap.bbox` (`inline_raster_omission`, `image_dominated`, `suppression_summary`, `strikeout_annotation`, `broken_text_encoding`; `None` for `cropbox_clipping`, `embedded_document_not_expanded`, `empty_static`) report upright CropBox-relative PDF points `(x0, y0, x1, y1)` with bottom-left origin rounded to 2 decimals; `PdfDocument.outlines` performs bounded cycle-safe iterative DFS over `/Root/Outlines` (`max_outline_entries=2_000`, `max_outline_depth=16`), resolving internal `/Dest`, `/A /GoTo`, `/Dests`, and `/Names/Dests` to 1-based physical page numbers without executing external or JavaScript actions; `PdfOptions.page_numbers` selects 1-based physical pages (raising `ValueError` on empty tuple, `bool`, `< 1`, or `> total_pages`; deduplicated and sorted ascending), keeping full-document `SC-05` stream/budget preflight active while running per-page raster scans and PDFium text/layout extraction strictly on selected pages and preserving physical page numbers across `PageRecord.page_number`, `[Page N]` framing, `PdfTable.page_numbers`, and `PdfGap.location`; local span helper computes `PdfSpan` excluding `[Page N]\n` page banners (`TF-39`, `RW-03-01`); `extract_attachment` locates matching `/Filespec` (`locator`), enforces `max_decoded_stream_bytes` / filter allowlist, and verifies `expected_sha256` (`TF-38`). Zero page rendering, OCR, or `lxml`/`zipfile` imports.

### 6.2 `doc_extract.html` (`[html]`, `ADR-002`, `ADR-003`)

```python
PassiveScriptKind: TypeAlias = Literal[
    "json_ld", "next_data", "nuxt_data", "application_json"
]

HtmlFailureCode: TypeAlias = Literal[
    "unsafe_filesystem_path",
    "input_size_exceeded",
    "typed_target_mismatch",
    "corrupt_or_empty_document",
    "invalid_encoding",
    "script_shell_only",
    "empty_static",
    "artifact_not_found",
    "sha256_mismatch",
]

HtmlGapCode: TypeAlias = Literal[
    "obfuscated_contact",
    "excluded_inert_or_closed_template",
    "passive_script_truncated",
    "stripped_data_uri_assets",
    "embedded_document_not_expanded",
    "script_shell_only",
    "empty_static",
]

HtmlJsonScalar: TypeAlias = str | int | float | bool | None
HtmlJsonValue: TypeAlias = (
    HtmlJsonScalar | dict[str, "HtmlJsonValue"] | list["HtmlJsonValue"]
)


@dataclass(frozen=True, slots=True)
class HtmlFailure:
    error_code: HtmlFailureCode
    reason: str
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class HtmlOptions:
    escalation_policy: Literal["fail_on_unusable", "signal_external_needs"] = (
        "signal_external_needs"
    )
    allow_empty_static: bool = False
    dom_origin: Literal["static", "browser_rendered_dom"] = "static"
    advisory_charset: str | None = None
    span_basis: Literal["utf8_bytes", "unicode_codepoints"] = "utf8_bytes"
    passive_script_kinds: frozenset[PassiveScriptKind] = frozenset({"json_ld"})
    max_input_bytes: int = 64 * 1024 * 1024
    max_passive_script_bytes: int = 1 * 1024 * 1024
    max_total_passive_script_bytes: int = 4 * 1024 * 1024
    include_markdown: bool = False


@dataclass(frozen=True, slots=True)
class HtmlDeclaredMetadata:
    title: str | None = None
    author: str | None = None
    language: str | None = None
    published_date: str | None = None
    modified_date: str | None = None
    extra: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class HtmlMetadata:
    declared: HtmlDeclaredMetadata = HtmlDeclaredMetadata()
    dom_origin: Literal["static", "browser_rendered_dom"] = "static"
    computed_notices: tuple[
        str, ...
    ] = ()  # e.g. "encoding_override", "single_byte_fallback", "cfemail_decoded"


@dataclass(frozen=True, slots=True)
class HtmlPageRecord:  # Native to HTML (never imports doc_extract.pdf)
    page_number: int
    dom_id: str  # e.g. "pf1" from pdf2htmlEX
    plain_text: str


@dataclass(frozen=True, slots=True)
class StructuredFact:
    fact_kind: Literal["non_fraction", "non_numeric"]
    concept: str
    context_ref: str
    unit_ref: str | None
    raw_value: str
    numeric_value: (
        str | None
    )  # Decimal string preserving sign/scale/fixed-zero; None if non_numeric
    scale: int = 0
    sign: Literal["+", "-"] = "+"
    format_name: str | None = None
    continuation_ids: tuple[str, ...] = ()
    is_fixed_zero: bool = False
    is_hidden: bool = False


@dataclass(frozen=True, slots=True)
class PassiveScriptRecord:
    kind: PassiveScriptKind
    element_id: str | None
    byte_length: int
    parsed_json: HtmlJsonValue | None  # Coerced cleanly from object (zero Any)
    raw_text: str | None = None


@dataclass(frozen=True, slots=True)
class HtmlIframeArtifact:
    locator: str  # "iframe_srcdoc" or "iframe_srcdoc[N]"
    media_type: str
    size_bytes: int
    sha256: str


@dataclass(frozen=True, slots=True)
class HtmlGap:
    code: HtmlGapCode
    message: str
    location: str | None = None
    count: int | None = None


@dataclass(frozen=True, slots=True)
class HtmlSpan:
    start: int
    end: int
    basis: Literal["utf8_bytes", "unicode_codepoints"]


@dataclass(frozen=True, slots=True)
class HtmlDocument:
    outcome: Literal["usable", "partial", "needs_render"]
    metadata: HtmlMetadata
    resolved_encoding: str
    plain_reading_order: str
    primary_article: str  # Strictly on HtmlDocument (OPD-3)
    canonical_structured: str
    markdown: str | None
    tables: tuple[tuple[tuple[str, ...], ...], ...]
    pages: tuple[HtmlPageRecord, ...]  # Non-empty on pdf2htmlEX fixed-canvas docs
    structured_facts: tuple[StructuredFact, ...]
    passive_scripts: tuple[PassiveScriptRecord, ...]
    text_spans: tuple[HtmlSpan, ...]
    iframe_artifacts: tuple[HtmlIframeArtifact, ...]
    gaps: tuple[HtmlGap, ...]


def extract_html(
    source: bytes | str | PathLike[str],
    *,
    options: HtmlOptions | None = None,
    declared_hint: str | None = None,
) -> HtmlDocument | HtmlFailure: ...


def extract_iframe_srcdoc(
    source: bytes | str | PathLike[str],
    *,
    locator: str,  # "iframe_srcdoc" (1st) or "iframe_srcdoc[N]"
    expected_sha256: str | None = None,
    options: HtmlOptions | None = None,
) -> bytes | HtmlFailure: ...
```

- **Wrong-format check (`typed_target_mismatch`):** Before byte decoding, reject `%PDF-`, `PK`, `.gz`/`.bz2`/`.xz`, RAR/tar/OLE2, and standalone non-HTML `<?xml` payloads whose root tag lacks HTML/XHTML local name (`html`) and XHTML namespace (`http://www.w3.org/1999/xhtml`).
- **5-step strict byte decoding & UTF-16/32 anti-spoof (`SC-06`, `ADR-002`):**
  1. Reject un-BOMed UTF-16/UTF-32 null-byte interleaving patterns (`\x00` cadence > `20%` across ASCII letters) paired with narrow 8-bit charsets (`HtmlFailure("invalid_encoding", ...)`, `TF-13`).
  2. Resolve across (a) `options.advisory_charset` (or `declared_hint` charset), (b) BOM (`utf-8-sig`, `utf-16`, `utf-32`), (c) `<meta charset>` / `http-equiv` / XML `encoding=`, (d) strict `utf-8`, (e) clean `cp1252` fallback strictly when multi-byte NUL interleaving is absent. Record `"encoding_override"` (`TF-11`) or `"single_byte_fallback"` (`TF-12`) in `HtmlMetadata.computed_notices`; reject residual invalid streams without `\ufffd` (`HtmlFailure("invalid_encoding", ...)`).
  3. Strip leading `<?xml ...?>` declaration on decoded str before `lxml.html.fromstring` (`HTMLParser` offline, no network).
- **`ADR-003` DOM `data-cfemail` disposition (pre-flattening):**

```mermaid
flowchart TD
    Node["DOM node with [data-cfemail]"] --> Ancestor{"In semantic chrome (footer/nav/aside/role)? AND outside main/article/table?"}
    Ancestor -->|Yes| DecodeHex["Validate even hex len>=4 + XOR + strict UTF-8 + email check"]
    Ancestor -->|No| Trailer{"Trailing body>div block <=1500 chars outside main/article/table matching RNS attribution cues?"}
    Trailer -->|Yes| DecodeHex
    Trailer -->|No| FailSafe["Keep undecoded, emit zero '[email protected]', add HtmlGap('obfuscated_contact')"]
    DecodeHex -->|Valid email| Emit["Emit decoded address + 'cfemail_decoded' notice on HtmlMetadata (stay usable)"]
    DecodeHex -->|Malformed hex or invalid UTF-8| FailSafe
    FailSafe --> Partial["Outcome becomes partial (TF-68)"]
```

- **Global visibility pruning vs `OPD-3` `primary_article` chrome filtering:**
  1. **Global DOM visibility pruning (applies to ALL HTML outputs: `plain_reading_order`, `canonical_structured`, `primary_article`, `markdown`, and `tables`):** Strip `<script>`, `<style>`, `0x0` `<noscript>` tracking pixels (`TF-63`), `1x1`/`0x0` tracking iframes (`TF-67`), `<ix:hidden>` (after recording `StructuredFact`), `<ix:exclude>`, closed/inert `<template>`, and elements hidden via `[hidden]` or CSS `display: none` / `visibility: hidden` (`RW-04-06` `0864G` / `"Company information"`), **except** promoted Streaming SSR `<div hidden id="S:*">` (`TF-59`) and open declarative shadow trees (`<template shadowrootmode="open">`, `[data-se-open-shadow-root]`, `TF-64`). Visible `<nav>` and `<footer>` remain inside `plain_reading_order` (`RW-04-06`).
  2. **`primary_article` chrome filtering (applies ONLY to `HtmlDocument.primary_article` on top of visibility-pruned DOM):** Select semantic `<main>`, `<article>`, or `[role="main"|"article"]` (preferring deepest primary container with highest visible prose count; fallback to `<body>` clone), then strip visible `<nav>`, `<footer>`, `<aside>`, site `<header>` outside `<article>`, `[role="navigation"|"banner"|"complementary"|"contentinfo"|"dialog"]`, cookie/consent overlays, trailing `ADR-003` disclaimers, and high-link-density nav chrome (`anchor_chars / total_chars > 0.50` and `anchor_count >= 3` and `total_chars < 400` outside data tables/headings; `TF-65`).
- **Static DOM patterns, iXBRL, `pdf2htmlEX`, `OPD-4`, Hop-2:**
  - Promote `<div hidden id="S:*">` (`TF-59`) and open shadow DOM (`<template shadowrootmode="open">`, `[data-se-open-shadow-root]`, `TF-64`); escalate unhydrated `<template id="B:*">` (`"Loading..."`, `TF-60`), `<noscript>` JS gates (`TF-62`), and Cloudflare challenges (`TF-66`) to `needs_render` (or `HtmlFailure("script_shell_only", ...)` under `fail_on_unusable`); extract substantive `<noscript>` prose (`TF-61` `6ix`); suppress `0x0` GTM `<noscript>` pixels (`TF-63`); emit `HtmlGap("excluded_inert_or_closed_template", ...)` when script-referenced closed/inert `<template>` exists (`TF-64`); strip base64 `data:` font/image URIs (`HtmlGap("stripped_data_uri_assets", ...)`), parse `<div id="pf...">` into native `HtmlPageRecord`s, merge `<span class="_ _0">` kerning (`TF-68`), and recover `colspan`/nested tables across unclosed `<head>` (`TF-69`).
  - Record `"browser_rendered_dom"` in `HtmlMetadata.computed_notices` whenever `options.dom_origin == "browser_rendered_dom"` (`SC-35`).
  - iXBRL (`TF-58`, `TF-79`, `RW-04-10`): stitch `ix:continuation` chains deterministically (`continuation_ids`), populate `fact_kind` (`"non_fraction"` vs `"non_numeric"`), `numeric_value`, `scale` (`10**scale`), `sign="-"`, `format_name`, and `ixt*:fixed-zero` into `StructuredFact`, preserve multiple facts per cell, and isolate `<ix:hidden>`/`<ix:exclude>` subtrees from visible prose.
  - `OPD-4`: parse `<script>` matching `options.passive_script_kinds` (`"json_ld"` default; opt-in `"next_data"`, `"nuxt_data"`, `"application_json"`) enforcing `max_passive_script_bytes = 1 MiB` & `max_total_passive_script_bytes = 4 MiB` (`HtmlGap("passive_script_truncated", ...)` if exceeded; extract scalar `title`/`author`/`published_date` from `json_ld` + `<meta>`/`OG` into `HtmlMetadata.declared`, `TF-65`). Coerce JSON recursively from `object` with depth limit `64` into `HtmlJsonValue` (zero `Any`).
  - Hop-2 `<iframe srcdoc>` (`TF-67`): assign exact `locator = "iframe_srcdoc"` on the first `<iframe srcdoc>` (`"iframe_srcdoc[1]"`, ... for additional ones), digest decoded UTF-8 bytes with SHA-256 into `HtmlIframeArtifact`, pair with `HtmlGap("embedded_document_not_expanded", ...)`, and verify identically inside `extract_iframe_srcdoc`.

### 6.3 `doc_extract.docx` (`[docx]`/`[ooxml]`, `ADR-002`)

```python
DocxFailureCode: TypeAlias = Literal[
    "unsafe_filesystem_path",
    "input_size_exceeded",
    "typed_target_mismatch",
    "disallowed_format",
    "corrupt_or_empty_document",
    "locked_or_unsafe",
    "unsafe_archive_path",
    "unsafe_archive_symlink",
    "duplicate_case_entry",
    "zip_bomb_or_budget_exceeded",
    "forbidden_xml_doctype",
    "empty_static",
    "artifact_not_found",
    "sha256_mismatch",
]

DocxGapCode: TypeAlias = Literal[
    "suppressed_deleted_revisions",
    "embedded_document_not_expanded",
    "empty_static",
]


@dataclass(frozen=True, slots=True)
class DocxFailure:
    error_code: DocxFailureCode
    reason: str
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class DocxOptions:
    escalation_policy: Literal["fail_on_unusable", "signal_external_needs"] = (
        "signal_external_needs"
    )
    allow_empty_static: bool = False
    span_basis: Literal["utf8_bytes", "unicode_codepoints"] = "utf8_bytes"
    max_input_bytes: int = 64 * 1024 * 1024
    max_member_bytes: int = 16 * 1024 * 1024
    max_total_uncompressed_bytes: int = 128 * 1024 * 1024
    max_expansion_ratio: float = 100.0
    ratio_floor_bytes: int = 1024 * 1024
    include_markdown: bool = False


@dataclass(frozen=True, slots=True)
class DocxDeclaredMetadata:
    title: str | None = None
    author: str | None = None
    subject: str | None = None
    language: str | None = None
    created_date: str | None = None
    modified_date: str | None = None


@dataclass(frozen=True, slots=True)
class DocxMetadata:
    declared: DocxDeclaredMetadata = DocxDeclaredMetadata()
    media_count: int = 0
    computed_notices: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class DocxHeaderFooter:
    section_index: int
    area: Literal["header", "footer"]
    parity: Literal["default", "first_page", "even_page"]
    is_linked_to_previous: bool
    text: str
    tables: tuple[tuple[tuple[str, ...], ...], ...] = ()


@dataclass(frozen=True, slots=True)
class DocxSection:
    section_index: int
    paragraphs: tuple[str, ...]
    tables: tuple[tuple[tuple[str, ...], ...], ...]  # Preserves nested tables
    headers_footers: tuple[DocxHeaderFooter, ...]


@dataclass(frozen=True, slots=True)
class DocxEmbedding:
    locator: str  # e.g. "word/embeddings/schedule.xlsx"
    media_type: str
    size_bytes: int
    sha256: str


@dataclass(frozen=True, slots=True)
class DocxGap:
    code: DocxGapCode
    message: str
    location: str | None = None
    count: int | None = None


@dataclass(frozen=True, slots=True)
class DocxSpan:
    start: int
    end: int
    basis: Literal["utf8_bytes", "unicode_codepoints"]


@dataclass(frozen=True, slots=True)
class DocxDocument:
    outcome: Literal["usable", "partial"]
    metadata: DocxMetadata
    sections: tuple[DocxSection, ...]
    footnotes: tuple[tuple[str, str], ...]  # (footnote_id, text); separators dropped
    endnotes: tuple[tuple[str, str], ...]  # (endnote_id, text); separators dropped
    comments: tuple[tuple[str, str], ...]  # (comment_id, text)
    plain_reading_order: str  # Current flow (w:del/w:moveFrom suppressed, TSV tables)
    canonical_structured: str
    markdown: str | None
    text_spans: tuple[DocxSpan, ...]  # Local spans indexing plain_reading_order
    embeddings: tuple[DocxEmbedding, ...]
    gaps: tuple[DocxGap, ...]


def extract_docx(
    source: bytes | str | PathLike[str],
    *,
    options: DocxOptions | None = None,
) -> DocxDocument | DocxFailure: ...


def extract_embedding(
    source: bytes | str | PathLike[str],
    *,
    locator: str,  # e.g. "word/embeddings/schedule.xlsx" (TF-43)
    expected_sha256: str | None = None,
    options: DocxOptions | None = None,
) -> bytes | DocxFailure: ...
```

- **Mechanics:** Verifies `[Content_Types].xml` + `word/document.xml` via `_security.zip` (rejecting non-DOCX / macro `.docm` -> `DocxFailure("typed_target_mismatch" | "disallowed_format", ...)`, catching `17 MiB` `word/media/padding.xml` via `max_member_bytes = 16 MiB` -> `zip_bomb_or_budget_exceeded` `TF-45`, blocking `<!DOCTYPE>` via `_security.xml` -> `forbidden_xml_doctype` `TF-44`); parses its own `docProps/core.xml` locally into `DocxMetadata.declared` and records unextracted `word/media/*` counts in `DocxMetadata.media_count` + `computed_notices=("unextracted_media",)` without degrading usable prose to `partial`; binds section headers/footers via `w:sectPr` `.rels` IDs across 6 slots (`default`/`first_page`/`even_page` + `is_linked_to_previous`, ignoring header XML numbering `TF-40`); deduplicates `mc:AlternateContent` (`Choice` only `TF-42`); preserves nested tables (`TSV` inside plain view); separates `w:ins`/`w:moveTo` vs `w:del`/`w:moveFrom` (`w:del` and `w:moveFrom` excluded from `plain_reading_order`/clean views + `DocxGap("suppressed_deleted_revisions", ...)` `TF-41`); extracts `word/footnotes.xml`, `word/endnotes.xml`, and `word/comments.xml` while dropping structural footnote/endnote separators `w:type="separator"|"continuationSeparator"` / `id in ("-1", "0")` (`TF-42`); exposes `word/embeddings/*` via `DocxEmbedding` + `extract_embedding` (`TF-43`).

### 6.4 `doc_extract.xlsx` (`[xlsx]`/`[ooxml]`, `OPD-2`, `ADR-002`)

```python
CellValueKind: TypeAlias = Literal[
    "empty", "string", "number", "boolean", "error", "date_serial"
]

XlsxFailureCode: TypeAlias = Literal[
    "unsafe_filesystem_path",
    "input_size_exceeded",
    "typed_target_mismatch",
    "disallowed_format",
    "corrupt_or_empty_document",
    "locked_or_unsafe",
    "unsafe_archive_path",
    "unsafe_archive_symlink",
    "duplicate_case_entry",
    "zip_bomb_or_budget_exceeded",
    "forbidden_xml_doctype",
    "empty_static",
]

XlsxGapCode: TypeAlias = Literal[
    "budget_limit",
    "suppressed_hidden_sheets",
    "empty_static",
]


@dataclass(frozen=True, slots=True)
class XlsxFailure:
    error_code: XlsxFailureCode
    reason: str
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class XlsxOptions:
    escalation_policy: Literal["fail_on_unusable", "signal_external_needs"] = (
        "signal_external_needs"
    )
    allow_empty_static: bool = False
    span_basis: Literal["utf8_bytes", "unicode_codepoints"] = "utf8_bytes"
    max_cells: int | None = None  # OPD-2: uncapped by default
    max_rows: int | None = None  # OPD-2: uncapped by default
    max_input_bytes: int = 64 * 1024 * 1024
    max_buffered_member_bytes: int = 16 * 1024 * 1024
    max_streamed_part_bytes: int = 64 * 1024 * 1024
    max_total_uncompressed_bytes: int = 256 * 1024 * 1024
    max_expansion_ratio: float = 100.0
    ratio_floor_bytes: int = 1024 * 1024
    include_markdown: bool = False


@dataclass(frozen=True, slots=True)
class XlsxDeclaredMetadata:
    title: str | None = None
    author: str | None = None
    subject: str | None = None


@dataclass(frozen=True, slots=True)
class XlsxGovernanceLabel:
    system: str  # e.g. "mip_label_info", "boldon_james"
    label: str  # e.g. "Confidential"
    raw_id: str | None = None


@dataclass(frozen=True, slots=True)
class XlsxMetadata:
    declared: XlsxDeclaredMetadata = XlsxDeclaredMetadata()
    computed_notices: tuple[str, ...] = ()
    governance_labels: tuple[XlsxGovernanceLabel, ...] = ()


@dataclass(frozen=True, slots=True)
class XlsxCell:
    coordinate: str
    value_kind: CellValueKind
    cached_value: str | None
    formula: str | None
    number_format: str
    display_basis: Literal["rendered", "unrendered"]
    is_1900_serial_60: bool = False


@dataclass(frozen=True, slots=True)
class XlsxComment:
    coordinate: str
    author: str | None
    text: str
    is_threaded: bool


@dataclass(frozen=True, slots=True)
class XlsxSheet:
    name: str
    visibility: Literal["visible", "hidden", "very_hidden"]
    rows: tuple[tuple[XlsxCell, ...], ...]
    hidden_rows: tuple[int, ...] = ()
    hidden_columns: tuple[str, ...] = ()
    comments: tuple[XlsxComment, ...] = ()


@dataclass(frozen=True, slots=True)
class XlsxGap:
    code: XlsxGapCode
    message: str
    location: str | None = None
    count: int | None = None


@dataclass(frozen=True, slots=True)
class XlsxSpan:
    start: int
    end: int
    basis: Literal["utf8_bytes", "unicode_codepoints"]


@dataclass(frozen=True, slots=True)
class XlsxWorkbook:
    outcome: Literal["usable", "partial"]
    metadata: XlsxMetadata
    date_epoch: Literal[1900, 1904]
    sheets: tuple[XlsxSheet, ...]
    plain_reading_order: str  # Visible TSV sheets only (hidden suppressed)
    canonical_structured: str
    markdown: str | None
    text_spans: tuple[XlsxSpan, ...]  # Local spans indexing plain_reading_order
    gaps: tuple[XlsxGap, ...]


def extract_xlsx(
    source: bytes | str | PathLike[str],
    *,
    options: XlsxOptions | None = None,
) -> XlsxWorkbook | XlsxFailure: ...
```

- **Mechanics:** Verifies `[Content_Types].xml` + `xl/workbook.xml` via `_security.zip`; header-scans XML parts via `_security.xml.scan_prolog_for_doctype` (`TF-56`); reads `docProps/core.xml`, `workbook.xml`, `styles.xml`, `comments*.xml`, and `LabelInfo.xml`/MIP custom props (populated into `XlsxMetadata.governance_labels`, `TF-55`) locally under `16 MiB`; single-pass streams `sharedStrings.xml` and `worksheets/*.xml` via `_security.xml.iterparse_xml_stream` under `64 MiB` part / `256 MiB` total caps (`32.91 MB` `sheet8.xml` admitted clean!). Uncapped by default (`OPD-2`): emits `XlsxGap("budget_limit", ...)` only if caller configures `max_cells` or `max_rows` and hits it; preserves `formula` + cached `cached_value`, raw `number_format` (`TF-50`, `TF-51`), `display_basis`, string `"00123"` vs numeric `123`, `date_epoch` + `is_1900_serial_60` warning (`TF-52`, `TF-53`), `visible`/`hidden`/`very_hidden` sheet states (omitting `hidden`/`very_hidden` from default projections + `XlsxGap("suppressed_hidden_sheets", ...)` `TF-54`), ignores inflated `<dimension>` (`XFD1048576`), trims trailing blank cells, and formats visible TSV sheets with local `XlsxSpan`s (`OPD-3`).

### 6.5 `doc_extract.pptx` (`[pptx]`/`[ooxml]`, `ADR-002`)

```python
PptxFailureCode: TypeAlias = Literal[
    "unsafe_filesystem_path",
    "input_size_exceeded",
    "typed_target_mismatch",
    "disallowed_format",
    "corrupt_or_empty_document",
    "locked_or_unsafe",
    "unsafe_archive_path",
    "unsafe_archive_symlink",
    "duplicate_case_entry",
    "zip_bomb_or_budget_exceeded",
    "forbidden_xml_doctype",
    "empty_static",
    "artifact_not_found",
    "sha256_mismatch",
]

PptxGapCode: TypeAlias = Literal[
    "unextracted_diagram_connectors",
    "suppressed_hidden_slides",
    "embedded_document_not_expanded",
    "empty_static",
]


@dataclass(frozen=True, slots=True)
class PptxFailure:
    error_code: PptxFailureCode
    reason: str
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class PptxOptions:
    escalation_policy: Literal["fail_on_unusable", "signal_external_needs"] = (
        "signal_external_needs"
    )
    allow_empty_static: bool = False
    span_basis: Literal["utf8_bytes", "unicode_codepoints"] = "utf8_bytes"
    max_input_bytes: int = 64 * 1024 * 1024
    max_member_bytes: int = 16 * 1024 * 1024
    max_total_uncompressed_bytes: int = 128 * 1024 * 1024
    max_expansion_ratio: float = 100.0
    ratio_floor_bytes: int = 1024 * 1024
    include_markdown: bool = False


@dataclass(frozen=True, slots=True)
class PptxDeclaredMetadata:
    title: str | None = None
    author: str | None = None
    declared_slide_count: int | None = None


@dataclass(frozen=True, slots=True)
class PptxMetadata:
    declared: PptxDeclaredMetadata = PptxDeclaredMetadata()
    computed_notices: tuple[
        str, ...
    ] = ()  # e.g. "stale_app_xml", "dangling_section_list"


@dataclass(frozen=True, slots=True)
class PptxChart:
    chart_part: str
    title: str | None
    categories: tuple[str, ...]
    series: tuple[tuple[str, tuple[str, ...]], ...]


@dataclass(frozen=True, slots=True)
class PptxSlide:
    index: int  # 1-based storage order
    display_label: str | None  # e.g. '9' if explicitly set
    is_hidden: bool  # show="0"
    body_blocks: tuple[str, ...]
    tables: tuple[tuple[tuple[str, ...], ...], ...]
    notes: str | None
    charts: tuple[PptxChart, ...] = ()
    paired_icon_count: int = 0  # Consolidated a16:svgBlip PNG+SVG pairs (TF-46)


@dataclass(frozen=True, slots=True)
class PptxMaster:
    name: str
    boilerplate_blocks: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PptxEmbedding:
    locator: str  # e.g. "ppt/embeddings/chart1.xlsx"
    media_type: str
    size_bytes: int
    sha256: str


@dataclass(frozen=True, slots=True)
class PptxGap:
    code: PptxGapCode
    message: str
    location: str | None = None
    count: int | None = None


@dataclass(frozen=True, slots=True)
class PptxSpan:
    start: int
    end: int
    basis: Literal["utf8_bytes", "unicode_codepoints"]


@dataclass(frozen=True, slots=True)
class PptxDeck:
    outcome: Literal["usable", "partial"]
    metadata: PptxMetadata
    computed_slide_count: int
    slides: tuple[PptxSlide, ...]
    masters: tuple[PptxMaster, ...]
    plain_reading_order: str  # Visible slides + notes in storage order (TSV tables)
    canonical_structured: str
    markdown: str | None
    text_spans: tuple[PptxSpan, ...]  # Local spans indexing plain_reading_order
    embeddings: tuple[PptxEmbedding, ...]
    gaps: tuple[PptxGap, ...]


def extract_pptx(
    source: bytes | str | PathLike[str],
    *,
    options: PptxOptions | None = None,
) -> PptxDeck | PptxFailure: ...


def extract_embedding(
    source: bytes | str | PathLike[str],
    *,
    locator: str,  # e.g. "ppt/embeddings/chart1.xlsx" (TF-49)
    expected_sha256: str | None = None,
    options: PptxOptions | None = None,
) -> bytes | PptxFailure: ...
```

- **Mechanics:** Verifies `ppt/presentation.xml` via `_security.zip` / `_security.xml`; parses `docProps/core.xml` & `docProps/app.xml` locally inside `doc_extract.pptx`; traverses slide storage order (`PptxSlide.index`) vs author display labels (`'9'`) and `show="0"` hidden flags (suppressing `show="0"` from default projections + `PptxGap("suppressed_hidden_slides", ...)`); flattens `<p:grpSp>` reading order; separates `masters` boilerplate from slide-authored shapes; extracts speaker notes, native chart categories/series (`chart*.xml`) + `ppt/embeddings/*.xlsx` `PptxEmbedding` descriptors (`TF-49`, `extract_embedding`), paired `a16:svgBlip` PNG+SVG icons as one visual unit (`paired_icon_count`, zero gap flooding, `TF-46`), and `<a:uFill>` color underlines; emits `PptxGap("unextracted_diagram_connectors", ...)` on SmartArt/`<p:cxnSp>`/`<a:custGeom>` (`TF-46`, `TF-49`, `RW-07-07`/`10`); records stale `docProps/app.xml` slide count & dangling `<p14:sectionLst>` in `PptxMetadata.computed_notices` (`"stale_app_xml"`, `"dangling_section_list"`); handles 0-slide masters (`computed_slide_count == 0`, `TF-47`, `TF-48`, `SC-24`) per Normative Table 2 (`allow_empty_static=True` -> `"usable"`, `False` + `fail_on_unusable` -> `PptxFailure("empty_static", ...)`, `False` + `signal_external_needs` -> `"partial"` with suppressed synthetic body).

### 6.6 `doc_extract.xml` (`[xml]`, `ADR-002`)

```python
XmlFailureCode: TypeAlias = Literal[
    "unsafe_filesystem_path",
    "input_size_exceeded",
    "typed_target_mismatch",
    "corrupt_or_empty_document",
    "forbidden_xml_doctype",
    "empty_static",
]

XmlGapCode: TypeAlias = Literal["empty_static"]


@dataclass(frozen=True, slots=True)
class XmlFailure:
    error_code: XmlFailureCode
    reason: str
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class XmlOptions:
    escalation_policy: Literal["fail_on_unusable", "signal_external_needs"] = (
        "signal_external_needs"
    )
    allow_empty_static: bool = False
    span_basis: Literal["utf8_bytes", "unicode_codepoints"] = "utf8_bytes"
    max_input_bytes: int = 64 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class XmlMetadata:
    encoding: str | None = None
    computed_notices: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class XmlElement:
    tag: str
    attributes: tuple[tuple[str, str], ...]
    text: str | None
    children: tuple["XmlElement", ...] = ()


@dataclass(frozen=True, slots=True)
class XmlGap:
    code: XmlGapCode
    message: str
    location: str | None = None


@dataclass(frozen=True, slots=True)
class XmlSpan:
    start: int
    end: int
    basis: Literal["utf8_bytes", "unicode_codepoints"]


@dataclass(frozen=True, slots=True)
class XmlDocument:
    outcome: Literal["usable", "partial"]
    metadata: XmlMetadata
    root_tag: str
    root: XmlElement
    plain_reading_order: str
    canonical_structured: str
    text_spans: tuple[XmlSpan, ...]
    gaps: tuple[XmlGap, ...]


def extract_xml(
    source: bytes | str | PathLike[str],
    *,
    options: XmlOptions | None = None,
) -> XmlDocument | XmlFailure: ...
```

- **Mechanics:** Opt-in direct standalone XML adapter (`sniff_format` enforces caller `allow_standalone_xml=False` policy exclusion per `SC-09` prior to dispatch). Rejects `%PDF-`, `PK`, `.gz`/`.bz2`/`.xz`, RAR/tar, HTML `<!DOCTYPE html>`, and non-XML text -> `XmlFailure("typed_target_mismatch", ...)`; checks `<!DOCTYPE>`/`<!ENTITY>` via `_security.xml.scan_prolog_for_doctype` -> `XmlFailure("forbidden_xml_doctype", ...)` (`TF-06`); parses cleanly via `_security.xml.create_hardened_xml_parser` into structured element text + local `XmlSpan`s (`None` Hop-2; zero ZIP deps).

### 6.7 `doc_extract.zip` (core stdlib, `SC-12`, `SC-13`, `SC-37`)

```python
ZipFailureCode: TypeAlias = Literal[
    "unsafe_filesystem_path",
    "input_size_exceeded",
    "typed_target_mismatch",
    "unsupported_archive",
    "corrupt_or_empty_archive",
    "locked_or_unsafe",
    "unsafe_archive_path",
    "unsafe_archive_symlink",
    "duplicate_case_entry",
    "zip_bomb_or_budget_exceeded",
    "artifact_not_found",
    "sha256_mismatch",
]

ZipGapCode: TypeAlias = Literal["empty_archive", "embedded_document_not_expanded"]


@dataclass(frozen=True, slots=True)
class ZipFailure:
    error_code: ZipFailureCode
    reason: str
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class ZipOptions:
    max_input_bytes: int = 512 * 1024 * 1024
    max_total_uncompressed_bytes: int = 512 * 1024 * 1024
    max_member_uncompressed_bytes: int = (
        512 * 1024 * 1024
    )  # Hop-1 streaming CRC+SHA-256 (RW-05-01)
    max_member_bytes: int = 64 * 1024 * 1024  # Hop-2 extract_member materialization cap
    max_entries: int = 10_000
    max_expansion_ratio: float = 100.0
    ratio_floor_bytes: int = 1024 * 1024


@dataclass(frozen=True, slots=True)
class ZipEntryArtifact:
    locator: str
    media_type: str
    size_bytes: int
    sha256: str
    role: Literal[
        "canonical_report", "viewer_wrapper", "taxonomy_schema", "manifest", "member"
    ]


@dataclass(frozen=True, slots=True)
class ZipGap:
    code: ZipGapCode
    message: str
    location: str | None = None
    count: int | None = None


@dataclass(frozen=True, slots=True)
class ZipInventory:
    outcome: Literal["partial"]
    entry_count: int
    summary_text: str
    entries: tuple[ZipEntryArtifact, ...]
    gaps: tuple[ZipGap, ...]


def extract_zip_inventory(
    source: bytes | str | PathLike[str],
    *,
    options: ZipOptions | None = None,
) -> ZipInventory | ZipFailure: ...


def extract_member(
    source: bytes | str | PathLike[str],
    *,
    locator: str,
    expected_sha256: str | None = None,
    options: ZipOptions | None = None,
) -> bytes | ZipFailure: ...
```

- **Mechanics:** Rejects RAR/tar -> `ZipFailure("unsupported_archive", ...)` (`TF-27`, `TF-28`) and non-ZIP files -> `ZipFailure("typed_target_mismatch", ...)`; streams via `_security.zip` (`512 MiB` streaming SHA-256 across `64 KiB` chunks with `< 1 MiB` RAM, handling `RW-05-01` `bd045912.zip` cleanly while catching `TF-02`..`05` and whole-archive `locked_or_unsafe` `TF-26`); zero-entry ZIP -> `ZipInventory(outcome="partial", entry_count=0, summary_text=..., entries=(), gaps=(ZipGap("empty_archive", ...),))` (`TF-25`); tags ESEF canonical candidates (`reports/.../*.xhtml` / `-T01.html` outside `*_viewer.html` -> `role="canonical_report"`) vs `*_viewer.html` -> `role="viewer_wrapper"` (`TF-24`), emitting `ZipGap("embedded_document_not_expanded", ...)`; immune to `fail_on_unusable`; `extract_member` calls `_security.zip.read_verified_zip_member` under `max_member_bytes` (`SC-37`, `TF-02`..`04`, `TF-24`, `TF-26`).

### 6.8 `doc_extract.text` (core stdlib)

```python
TextFailureCode: TypeAlias = Literal[
    "unsafe_filesystem_path",
    "input_size_exceeded",
    "typed_target_mismatch",
    "invalid_encoding",
    "invalid_utf8",
    "empty_static",
]

TextGapCode: TypeAlias = Literal["empty_static"]


@dataclass(frozen=True, slots=True)
class TextFailure:
    error_code: TextFailureCode
    reason: str
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class TextOptions:
    escalation_policy: Literal["fail_on_unusable", "signal_external_needs"] = (
        "signal_external_needs"
    )
    allow_empty_static: bool = False
    span_basis: Literal["utf8_bytes", "unicode_codepoints"] = "utf8_bytes"
    max_input_bytes: int = 64 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class TextGap:
    code: TextGapCode
    message: str


@dataclass(frozen=True, slots=True)
class TextSpan:
    start: int
    end: int
    basis: Literal["utf8_bytes", "unicode_codepoints"]


@dataclass(frozen=True, slots=True)
class PlainText:
    outcome: Literal["usable", "partial"]
    text: str
    text_spans: tuple[TextSpan, ...]  # Local spans indexing PlainText.text
    gaps: tuple[TextGap, ...]


def extract_text(
    source: bytes | str | PathLike[str],
    *,
    options: TextOptions | None = None,
) -> PlainText | TextFailure: ...
```

- **Wrong-format & strict UTF-8 contract:**
  - Rejects binary/compressed magic prefixes (`%PDF-`, `PK`, `.gz`/`.bz2`/`.xz`, RAR, tar, OLE2), NUL or binary control bytes (`0x00..0x08`, `0x0e..0x1f` excluding `\t`/`\n`/`\r`/`\f`), and structured markup prologs (case-insensitive leading `<!doctype`, `<html`, `<?xml`) -> `TextFailure("typed_target_mismatch", ...)`; decodes UTF-8 strictly (`errors="strict"` -> `TextFailure("invalid_utf8", ...)`, `TF-10`, zero `\ufffd`); handles empty string per `allow_empty_static`; projects normalized `\n` prose with local `TextSpan`s (`None` Hop-2; zero third-party deps).

---

## 7. Thin CLI consumer (`src/doc_extract/cli.py`) & exit codes

`doc_extract.cli` composes standalone intake and independent format modules without re-introducing any shared domain package or `upstream_notices`:

- **Arguments:** `doc-extract [--version] [--format {auto,pdf,html,docx,xlsx,pptx,xml,zip,text}] [--hint MIME_OR_EXT] [--view {summary,plain,canonical,markdown,primary_article,json}] [--fail-on-unusable] [--allow-empty-static] [--disallow-xml] <path>`
- **Execution flow:** If `--format == "auto"`, calls `unwrapped = unwrap_single_layer(path, declared_hint=hint)` -> `sniffed = sniff_format(unwrapped.payload, declared_hint=unwrapped.remaining_hint, options=...)` -> dispatches via `match sniffed.target_format` to `doc_extract.<format>(unwrapped.payload, options=...)` while retaining `[unwrapped.compression_notice, sniffed.hint_mismatch_notice]` in CLI output/JSON metadata. If `--format != "auto"`, skips `unwrap`/`sniff` and calls the named `doc_extract.<format>` module directly (consistent with direct API semantics).
- **Exit codes:** `0` on native result returned (`usable`, `partial`, `needs_ocr`, or `needs_render`); `1` on `UnwrapFailure`, `SniffFailure`, or any adapter `<Fmt>Failure` (writes typed `error_code` + `reason` to `stderr`, zero synthetic content to `stdout`); `2` on invalid CLI arguments (`argparse`).

---

## 8. Implementation waves & verification matrix

Strict dependency-ordered implementation across Waves 1–3 ensures every unit is independently testable:

| Wave | Modules & Deliverables | Concrete Verification Gates |
| :--- | :--- | :--- |
| **Wave 1: Opt-in security helpers & standalone intake** | `_security/` (`__init__.py` empty, `error.py`, `fs.py`, `zip.py`, `xml.py`), `unwrap.py`, `sniff.py` | Unit tests for `O_NOFOLLOW`/FIFO/`st_size` (`TF-01`), `TF-02`..`06`, `TF-10`, `TF-14`..`22`, `TF-26`..`29`, `TF-72`..`74`; confirm lazy `_security.__init__` (`_security.fs` & `_security.zip` never import `lxml`), stdlib-only core (except `lxml` strictly inside `_security.xml`), `ruff check`, `ruff format --check`, `mypy` `strict=true`. |
| **Wave 2: Eight independent peer modules** *(any order)* | `pdf.py`, `html.py`, `docx.py`, `xlsx.py`, `pptx.py`, `xml.py`, `zip.py`, `text.py` | Per-format unit + technical feature suites (`TF-08`..`09`, `TF-11`..`13`, `TF-23`..`25`, `TF-30`..`71`, `TF-75`..`79`), Hop-2 `SC-37` tests, **AST/import-isolation test** proving zero imports between ANY peer modules (`unwrap`, `sniff`, `pdf..text`), zero `doc_extract.types`/`_spans`, zero `docProps` inside `_security`, zero `lxml`/`zipfile` in `pdf`/`text`/`zip`, zero `visual-triage` imports (`ADR-004`). |
| **Wave 3: Thin CLI, optional extras, & harness alignment** | `cli.py`, `pyproject.toml` optional extras + `types-lxml` dev stub + `uv.lock`, `README.md`/`AGENTS.md` (`Exclusion #5`), evaluation adapter + stale expectation sync | End-to-end CLI tests; update `14` `TD-1-PDF` `expected_outcome="usable"` -> `"partial"` (`ADR-004`), align `evaluation-suite.md` (`OPD-1`, `TD-6` Hop-2 readers, `TD-7`, `Part C`), wire `RW-06-07` `max_cells=200_000` for `OPD-2` budget assertion under `A2` uncapped default, retain intake notices externally in the test runner (`TF-18`/`TF-21`), run full `156`-case `TF-01`..`79` + local `RW-01`..`07` (`77/77`) benchmarks under `Part C` rules (`<= 128 MiB` `bd045912.zip`, `<= 256 MiB` `ixbrl.html`, `<= 512 MiB` `Barclays 494p`). |
