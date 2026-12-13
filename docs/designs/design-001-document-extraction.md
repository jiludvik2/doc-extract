---
type: design
id: DESIGN-001
status: proposed
---

# DESIGN-001: Independent-Adapter Document Extraction Technical Design

## 1. Purpose, governing authority, and settled product decisions

This technical design specifies exact Python 3.11+ contracts, leaf schemas, opt-in stateless security helpers, composable intake primitives, eight independent format modules, resource budgets, format-specific algorithms, Hop-2 locators, and thin CLI wiring implementing accepted [REQUIREMENTS-001](../requirements/requirements-001-document-extraction.md), [ARCH-001](../architecture/architecture-001-document-extraction.md), and [ADR-001](../decisions/adr-001-pdf-extraction-stack.md)–[ADR-004](../decisions/adr-004-pdf-visual-omission-triage-policy.md). Existing runtime and configuration bootstrap files (`pyproject.toml`, `uv.lock`, `src/`, `tests/`, `README.md`, `AGENTS.md`, `docs/verification/evaluation-suite.md`) remain untouched until `DESIGN-001` acceptance (`Explicit Exclusion #5`).

### Open product decisions settled in `DESIGN-001`

| Decision ID | Resolution Approved by User | Exact Technical Contract Settled Here |
| :--- | :--- | :--- |
| **`OPD-1`** (`ADR-001`, `ADR-004`) | Pure digital `pypdf` (`cryptography`) preflight + `pypdfium2` text extraction; zero rendering, OCR, VLMs, or visual-triage extras | `PdfOptions` + `pypdf`->`pypdfium2` pipeline (`[pdf]` extra only; §6.1). |
| **`OPD-2`** (`ADR-002`) | **Uncapped by default** (`max_cells=None`, `max_rows=None`), bounded by container and streamed-part security caps; `budget_limit` emits only when caller configures caps | `XlsxOptions(max_cells: int \| None = None, max_rows: int \| None = None)` + `_zip`/`_xml` `iterparse` caps (`64 MiB` part / `256 MiB` total / `100:1` ratio; §4, §6.4). |
| **`OPD-3`** | Default `_spans` offset basis `"utf8_bytes"` (`"unicode_codepoints"` opt-in); TSV (`\t` columns, `\n` rows, zero Markdown) for plain-text tables; concrete `primary_article` predicates | `SpanBasis = Literal["utf8_bytes", "unicode_codepoints"]` (`_spans.project_with_spans`), TSV tables in `plain_reading_order`, and DOM chrome filter rules on `doc_extract.html` (§4.4, §6.2). |
| **`OPD-4`** | `<script type="application/ld+json">` extracted by default; opt-in allowlist for `"next_data"`, `"nuxt_data"`, and `"application_json"`, capped at `1 MiB` per script and `4 MiB` per document (`zero` JS execution) | `PassiveScriptKind` allowlist + `max_passive_script_bytes = 1 MiB` / `max_total_passive_script_bytes = 4 MiB` on `HtmlOptions`, stored in `DocumentMetadata.declared` & `HtmlDocument.passive_scripts` (§6.2). |
| **`OPD-5`** (`ADR-003`) | Boilerplate-scoped Cloudflare `data-cfemail` XOR decode vs fail-safe substantive `obfuscated_contact` omission | Pre-flattening DOM predicate + strict hex XOR codec inside `doc_extract.html` (§6.2). |

---

## 2. Package layout, optional extras, and typing/lint contract

### Repository module layout (`src/doc_extract/`)

```text
src/doc_extract/
  __init__.py     # Exports __version__ ONLY (zero eager imports of adapters or third-party deps)
  types.py        # Pure leaf value structs, literals, JsonValue aliases, DocumentMetadata helpers
  _fs.py          # Bottom-up POSIX O_NOFOLLOW|O_NONBLOCK + fstat size-before-read + zero-copy bytes guard
  _zip.py         # Bottom-up hardened stdlib zipfile streaming, path/symlink/ratio checks, Hop-2 SHA-256
  _xml.py         # Bottom-up prolog <!DOCTYPE guard + hardened lxml.etree / iterparse + optional docProps
  _spans.py       # Bottom-up framing-free UTF-8 / codepoint TextSpan projection helper
  unwrap.py       # Standalone composable 1-layer .gz/.bz2/.xz decompression (unwrap_single_layer)
  sniff.py        # Standalone Normative Table 1 sniffing & policy classifier (sniff_format)
  pdf.py          # Independent PDF adapter ([pdf]) -> PdfDocument + extract_attachment
  html.py         # Independent HTML/iXBRL adapter ([html]) -> HtmlDocument + extract_iframe_srcdoc
  docx.py         # Independent DOCX adapter ([docx]/[ooxml]) -> DocxDocument + extract_embedding
  xlsx.py         # Independent XLSX adapter ([xlsx]/[ooxml]) -> XlsxWorkbook
  pptx.py         # Independent PPTX adapter ([pptx]/[ooxml]) -> PptxDeck + extract_embedding
  xml.py          # Independent XML adapter ([xml]) -> XmlDocument
  zip.py          # Independent flat ZIP inventory (core stdlib) -> ZipInventory + extract_member
  text.py         # Independent UTF-8 plain text (core stdlib) -> PlainText
  cli.py          # Thin single-file CLI consumer composing unwrap -> sniff -> adapter
```

Import rules enforced structurally (via Wave-2 import-isolation tests):
- `unwrap`, `sniff`, and the eight format modules (`pdf`, `html`, `docx`, `xlsx`, `pptx`, `xml`, `zip`, `text`) **never import each other**.
- `_fs`, `_zip`, `_xml`, and `_spans` **never import any adapter, `unwrap`, `sniff`, or each other** (each depends strictly downward on `types` + Python stdlib, or `lxml` inside `_xml`).
- `pdf` imports `_fs`, `_spans`, `types`, `pypdf` (`cryptography`), and `pypdfium2` — zero `lxml` and zero `zipfile`. `html` imports `_fs`, `_spans`, `types`, and `lxml.html` — zero `_zip` and zero `_xml`. `xml` imports `_fs`, `_xml`, `_spans`, `types` — zero `_zip`. `zip` and `text` require **zero** third-party distributions.

### Deferred `[project.optional-dependencies]` specification (Wave 3)

Baseline `[project].dependencies` stays `[]` so `unwrap`, `sniff`, `zip`, `text`, and `cli --help`/`--version` run on pure stdlib. Deferred extras in `pyproject.toml` (zero visual-triage extras per `ADR-004`):

- **`pdf`**: `["pypdf>=6.0,<7", "cryptography>=44.0,<47", "pypdfium2>=5.0,<6"]`
- **`html`**, **`docx`**, **`xlsx`**, **`pptx`**, **`ooxml`**, **`xml`**: each `["lxml>=6.0,<7"]`
- **`all`**: `["pypdf>=6.0,<7", "cryptography>=44.0,<47", "pypdfium2>=5.0,<6", "lxml>=6.0,<7"]`

### Strict Python 3.11+ typing & Ruff compliance invariants

All modules must satisfy [pyproject.toml](../../pyproject.toml) (`mypy` `strict = true`, `disallow_any_explicit = true`, `exhaustive-match`, `warn_unreachable = true`, `truthy-bool`; Ruff `max-args=5`, `FBT001`–`003`, `C901=10`, `max-branches=10`, `max-returns=6`, `max-statements=40`, `S314`, `BLE001`, `TRY004`/`300`/`301`, `PGH003`/`004`, `ANN401`):

1. **Zero `Any` anywhere:** Replace JSON dicts (`OPD-4`, `JSON-LD`) with a strict recursive value union (`JsonScalar`, `JsonValue`) or immutable key/value pairs in `doc_extract.types`.
2. **Options dataclasses instead of boolean/many parameters:** Every public function accepts `source` plus `<= 3` keyword-only arguments (`declared_hint`, `options`, `upstream_notices`), folding all boolean toggles and numeric caps inside `@dataclass(frozen=True, slots=True)` `*Options` structs to satisfy `FBT` and `PLR0913` (`max-args=5`).
3. **Exhaustive discriminated unions:** Every tagged union uses `Literal[...]` discriminants checked with `match` + `typing.assert_never`; callers distinguish failures via `isinstance(result, ExtractionFailure)` rather than truthiness (`truthy-bool`).
4. **No stdlib `xml.etree` (`S314`) and no broad `except Exception` (`BLE001`):** XML parsing uses hardened `lxml.etree` inside `_xml`; error handling catches concrete exception classes (`OSError`, `UnicodeDecodeError`, `zipfile.BadZipFile`, `zlib.error`, `lzma.LZMAError`, `lxml.etree.XMLSyntaxError`, `pypdf.errors.PdfReadError`, `json.JSONDecodeError`).

---

## 3. Pure leaf value types (`doc_extract.types`) & exhaustive vocabularies

`doc_extract.types` owns pure passive immutable value dataclasses and canonical vocabularies with zero outer `Document` envelope or format union:

```python
from __future__ import annotations

from dataclasses import dataclass
from os import PathLike
from typing import Literal, TypeAlias

InputSource: TypeAlias = bytes | str | PathLike[str]
FormatTarget: TypeAlias = Literal[
    "pdf", "html", "docx", "xlsx", "pptx", "xml", "zip", "text"
]
EscalationPolicy: TypeAlias = Literal["fail_on_unusable", "signal_external_needs"]
SpanBasis: TypeAlias = Literal["utf8_bytes", "unicode_codepoints"]
OutcomeStatus: TypeAlias = Literal["usable", "partial", "needs_ocr", "needs_render"]

JsonScalar: TypeAlias = str | int | float | bool | None
JsonObject: TypeAlias = dict[str, "JsonValue"]
JsonArray: TypeAlias = list["JsonValue"]
JsonValue: TypeAlias = (
    JsonScalar | JsonObject | JsonArray
)  # No Any; do not hash containers
```

### Exact `GapCode`, `FailureCode`, and `NoticeKind` vocabularies

```python
GapCode: TypeAlias = Literal[
    "budget_limit",
    "cropbox_clipping",
    "embedded_document_not_expanded",
    "empty_archive",
    "empty_static",
    "excluded_inert_or_closed_template",
    "image_dominated",
    "inline_raster_omission",
    "obfuscated_contact",
    "passive_script_truncated",
    "script_shell_only",
    "strikeout_annotation",
    "stripped_data_uri_assets",
    "suppressed_deleted_revisions",
    "suppressed_hidden_sheets",
    "suppressed_hidden_slides",
    "suppression_summary",
    "unextracted_diagram_connectors",
]

FailureCode: TypeAlias = Literal[
    "artifact_not_found",
    "compression_budget_exceeded",
    "corrupt_or_empty_document",
    "disallowed_format",
    "disallowed_pdf_filter",
    "duplicate_case_entry",
    "empty_static",
    "forbidden_xml_doctype",
    "incompatible_text_for_binary_hint",
    "input_size_exceeded",
    "invalid_encoding",
    "invalid_utf8",
    "locked_or_unsafe",
    "nested_compression",
    "pdf_decoded_budget_exceeded",
    "raster_dominated",
    "requires_unwrap",
    "script_shell_only",
    "sha256_mismatch",
    "typed_target_mismatch",
    "unsafe_archive_path",
    "unsafe_archive_symlink",
    "unsafe_filesystem_path",
    "unsupported_archive",
    "zip_bomb_or_budget_exceeded",
]

NoticeKind: TypeAlias = Literal[
    "compression_wrapper",
    "hint_mismatch",
    "owner_permissions",
    "encoding_override",
    "single_byte_fallback",
    "cfemail_decoded",
    "stale_app_xml",
    "dangling_section_list",
    "browser_rendered_dom",
    "suppressed_deleted_revisions",
    "suppressed_hidden_sheets",
    "suppressed_hidden_slides",
    "allow_empty_static_admitted",
    "empty_static_body_suppressed",
]
```

### Leaf structs (`doc_extract.types`)

```python
@dataclass(frozen=True, slots=True)
class IntakeNotice:
    kind: NoticeKind
    detail: str
    source_module: str
    value: str | None = None


@dataclass(frozen=True, slots=True)
class DeclaredMetadata:
    title: str | None = None
    author: str | None = None
    subject: str | None = None
    language: str | None = None
    published_date: str | None = None
    modified_date: str | None = None
    declared_slide_count: int | None = None
    extra: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class GovernanceLabel:
    system: str  # e.g. "mip_label_info", "boldon_james"
    label: str  # e.g. "Confidential"
    raw_id: str | None = None


@dataclass(frozen=True, slots=True)
class DocumentMetadata:
    declared: DeclaredMetadata = DeclaredMetadata()
    computed: tuple[IntakeNotice, ...] = ()
    governance_labels: tuple[GovernanceLabel, ...] = ()

    def with_upstream_notices(
        self, upstream: tuple[IntakeNotice, ...]
    ) -> DocumentMetadata:
        return DocumentMetadata(
            declared=self.declared,
            computed=(*upstream, *self.computed),
            governance_labels=self.governance_labels,
        )


@dataclass(frozen=True, slots=True)
class CoverageGap:
    code: GapCode
    message: str
    location: str | None = None
    count: int | None = None


@dataclass(frozen=True, slots=True)
class EmbeddedArtifact:
    kind: Literal[
        "zip_entry", "ooxml_embedding", "pdf_embedded_file", "html_iframe_srcdoc"
    ]
    locator: str
    media_type: str
    size_bytes: int
    sha256: str
    role: Literal[
        "canonical_report",
        "viewer_wrapper",
        "taxonomy_schema",
        "manifest",
        "embedding",
        "attachment",
        "srcdoc",
        "member",
    ]


@dataclass(frozen=True, slots=True)
class TextSpan:
    start: int
    end: int
    basis: SpanBasis
    unit_label: str | None = None


@dataclass(frozen=True, slots=True)
class ExtractionFailure:
    error_code: FailureCode
    reason: str
    module: str
    metadata: DocumentMetadata = DocumentMetadata()
    detail: str | None = None
```

### Evaluation harness mapping bridge (Wave 3 reference)

In `tests/evaluation/models.py`, all `29` terminal `failure` cases assert error codes via `FactCheck(kind="gap_present", ...)` on `CandidateOutput`, while `metadata_equals` reads scalar keys out of `CandidateOutput.metadata[scope]`. When Wave 3 implements the test adapter bridging native results to `CandidateOutput`, it preserves `ExtractionFailure.error_code` directly in both `CandidateOutput.error_code` and `CandidateOutput.gap_codes = (failure.error_code,)` with empty `primary_text = ""` (never synthetic text), and projects native attributes cleanly:

| Evaluation `scope` / Assertion Key | Source in Native Types / Adapter Output |
| :--- | :--- |
| `primary_text` | `PdfDocument` / `HtmlDocument` / `DocxDocument` / `XlsxWorkbook` / `PptxDeck` / `XmlDocument` `.plain_reading_order`; `PlainText.text`; `ZipInventory.summary_text` (`""` on `ExtractionFailure`) |
| `author`, `published_date` (`DeclaredMetadata`) | `result.metadata.declared.author`, `result.metadata.declared.published_date` |
| `access_notice` | Notice with `kind="owner_permissions"` -> `"owner_permissions_notice"` (`TF-18`, `TF-70`, `RW-03-04`) |
| `compression_wrapper` | Notice with `kind="compression_wrapper"` -> `notice.value` (`"gzip"`, `"bz2"`, `"xz"`; `TF-17`, `TF-18`, `RW-04-18`) |
| `hint_provenance` | Notice with `kind="hint_mismatch"` -> `"hint_mismatch_notice"` (`TF-72`, `TF-73`) |
| `resolved_encoding` | Notice with `kind="encoding_override" \| "single_byte_fallback"` or `html.resolved_encoding` (`"utf-8"`, `"cp1252"`; `TF-11`, `TF-12`) |
| `governance_label` | First `result.metadata.governance_labels[0].label` (`"Confidential"`; `TF-55`) |
| `computed_slide_count` | `str(pptx.computed_slide_count)` (`TF-46`, `RW-07-07`..`10`) |
| `date_epoch` | `str(xlsx.date_epoch)` (`"1900"` / `"1904"`; `TF-52`, `TF-53`, `RW-06-04`) |
| `alpha_number_format` | Sheet `"Alpha"` cell `A1` `number_format` on `XlsxWorkbook` (`"0%"`, `'"£"0.00'`; `TF-50`, `TF-51`) |
| `plain_reading_order` | `result.plain_reading_order` (`PdfDocument`, `DocxDocument`, `XlsxWorkbook`, `PptxDeck`, `HtmlDocument`, `XmlDocument`) |
| `primary_article` | `html.primary_article` (`HtmlDocument`; `TF-65`) |
| `source_span_sample` | Source slice indexing into `plain_reading_order` (or `PlainText.text`) via `text_spans`, excluding `[Page 464]\n` framing (`TF-39`, `RW-03-01`) |

---

## 4. Bottom-up opt-in helpers & resource budget matrix

### Resource budgets and numeric caps (all 3 required disclosures per cap)

Every memory, expansion, decoded-stream, or payload cap across `_fs`, `unwrap`, `_zip`, `pdf`, and `html` is governed below. Each limit enforces at most one cap per failure mode and reconciles `TF-02`, `TF-09`, `TF-20`, `TF-45`, `RW-03-01`/`03`, `RW-04-10`, `RW-05-01` (`267.57 MB` ZIP -> `363.9 MB` HTML), and `RW-06-07` (`32.91 MB` `sheet8.xml`):

| Guard / Limit | (1) Exact Component & Scope | (2) Empirical Measurement / Fixture Derivation | (3) Status (`hard invariant` vs `provisional default`) |
| :--- | :--- | :--- | :--- |
| **`_fs` `max_input_bytes`** | `_fs.open_regular_source`, parameterized per caller | `RW-05-01` `bd045912.zip` (`267,570,687` B raw) > `256 MiB`; `RW-03-05` (`19.08 MB`); `RW-04-10` (`14.46 MB`) | **Provisional defaults:** `512 MiB` (`536,870,912` B) on `UnwrapOptions` (fd pass-through when uncompressed), `SniffOptions`, & `ZipOptions`; `64 MiB` (`67,108,864` B) on single-doc format adapters (caller-overridable, e.g., to extract an oversized PDF). |
| **Single-stream unwrap bounds** | `doc_extract.unwrap.unwrap_single_layer` streaming one wrapper | `TF-20` (`8 MiB` zeros, ratio `~1,000:1`); `RW-04-18` (`2,057` B Bronze `.gz`) | **Hard invariant:** 1 wrapper layer max + nested-magic fail-closed (`TF-19`). **Provisional defaults:** `max_compressed_input_bytes = 64 MiB` (only compressed wrapper bytes), `max_decompressed_bytes = 64 MiB`, `max_expansion_ratio = 100.0`, `ratio_floor_bytes = 1 MiB` (`1,048,576` B; catches `TF-20` via ratio). |
| **Streaming ZIP Hop-1 bounds** | `doc_extract.zip` via `_zip` (`64 KiB` chunked CRC + SHA-256, zero full buffering) | `TF-02` (`64 B` forged header -> `2 MiB` DEFLATE, `~1,000:1`); `RW-05-01` (`267.57 MB` -> `363.9 MB` HTML, ratio `~1.36:1`, `<= 128 MiB` heap) | **Hard invariants:** reject `actual_bytes != ZipInfo.file_size`, path traversal/NUL/drive/symlink/case-collision (`TF-03`..`05`), and any encrypted entry (`TF-26`). **Provisional defaults:** `max_total_uncompressed_bytes = 512 MiB`, `max_member_uncompressed_bytes = 512 MiB`, `max_expansion_ratio = 100.0` (`> 1 MiB` floor), `max_entries = 10_000`. |
| **Hop-2 ZIP member materialize cap** | `zip.extract_member` (`_zip.read_verified_member`, returns `bytes`) | `TF-02` (`2 MiB` bomb); `TF-24` (`reports/company-T01.xhtml`); `RW-05-01` (`363.9 MB` HTML if pulled) | **Hard invariants:** safety checks + forged size + `expected_sha256`. **Provisional default:** `max_member_bytes = 64 MiB`, `max_expansion_ratio = 100.0` (`> 1 MiB` floor; caller raises explicitly to pull `bd045912.zip`'s `363.9 MB` member). |
| **OOXML DOM (`docx`/`pptx`) caps** | `doc_extract.docx` and `doc_extract.pptx` (`_zip` entry validation) | `TF-45` (`17 MiB` `word/media/padding.xml` > `16 MiB` cap); `RW-07-05` (`648 KB`); `RW-07-07` (`2.48 MB`) | **Hard invariant:** prolog `<!DOCTYPE>` blocked (`TF-44`). **Provisional defaults:** `max_member_bytes = 16 MiB` (`16,777,216` B, enforced across **all** archive entries catching `word/media/*` bombs like `TF-45`), `max_total_uncompressed_bytes = 128 MiB`, `max_expansion_ratio = 100.0` (`> 1 MiB` floor). |
| **XLSX streaming vs buffered caps (`OPD-2`)** | `doc_extract.xlsx` (`_zip` + `_xml.iterparse`) | `RW-06-07` (`8.68 MB` ZIP, `sheet8.xml` = `32.91 MB` uncompressed, `1.71M` cells); `RW-06-06` `4fdd79f2.xlsx` | **A2 settled defaults:** `max_cells: int | None = None`, `max_rows: int | None = None` (uncapped by default). **Provisional container bounds:** `max_buffered_member_bytes = 16 MiB` (non-sheet XML parts), `max_streamed_part_bytes = 64 MiB` (`xl/worksheets/*.xml`, `xl/sharedStrings.xml` — admits `32.91 MB` `sheet8.xml`), `max_total_uncompressed_bytes = 256 MiB`, `max_expansion_ratio = 100.0` (`> 1 MiB` floor). **Hard invariant:** header-only `<!DOCTYPE>` block (`TF-56`). |
| **PDF preflight stream & XObject caps** | `doc_extract.pdf` (`pypdf` preflight before `pypdfium2`) | `TF-09` (`65 MiB` `FlateDecode`); `RW-03-01` (`17.40 MB` decoded, `494p`); `RW-03-03` (`1,605p`) | **Hard invariant:** zero decompression of `/Subtype /Image` streams (`SC-05(b)`). **Provisional defaults:** `max_decoded_stream_bytes = 64 MiB` (`67,108,864` B) cumulative across decoded non-image streams + `/ObjStm`, `max_form_xobject_bytes = 2_000_000` B, `max_form_xobject_depth = 16`, `max_filter_chain_depth = 4`. |
| **HTML passive script JSON caps (`OPD-4`)** | `doc_extract.html` (`HtmlOptions`) | `A4` decision + `RW-04-10` (`14.46 MB` iXBRL, `92.5 MiB` `tracemalloc`) | **A4 settled defaults:** `max_passive_script_bytes = 1 MiB` (`1,048,576` B) per payload, `max_total_passive_script_bytes = 4 MiB` (`4,194,304` B) per document. |

### 4.1 `_fs.py` (POSIX regular-file & zero-copy ingress)

```python
@dataclass(frozen=True, slots=True)
class OpenedSource:
    stream: BinaryIO  # Owned seekable BytesIO (for bytes) or fd-backed file (closed cleanly)
    byte_length: int
    from_filesystem: bool


@contextmanager
def open_regular_source(
    source: InputSource, *, max_input_bytes: int, module_name: str
) -> Iterator[OpenedSource | ExtractionFailure]: ...
```

- When `source` is `bytes`: validate `len(source) <= max_input_bytes` without copying (`io.BytesIO` shares buffer view lazily cleanly in CPython), yielding `ExtractionFailure("input_size_exceeded")` if oversized.
- When `source` is `str | PathLike[str]`: open atomically via `os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)`, immediately `os.fstat(fd)`:
  - Any `OSError` (`ELOOP` symlink, `ENOENT`, `EACCES`, special device failure) or `not stat.S_ISREG(st.st_mode)` closes `fd` cleanly in `finally` and yields `ExtractionFailure("unsafe_filesystem_path")`.
  - Check `st.st_size <= max_input_bytes` **before reading a single byte**; if exceeded, close `fd` and yield `ExtractionFailure("input_size_exceeded")`.
  - Wrap `fd` via `os.fdopen(fd, "rb", closefd=True)` as a seekable regular stream (passing directly into `zipfile.ZipFile` for streaming `.zip`/`.xlsx` without materializing `267.57 MB` into RAM).

### 4.2 `_zip.py` (hardened ZIP & OOXML container helpers)

- **`normalize_and_validate_entries(zf: zipfile.ZipFile, *, max_entries: int) -> tuple[ValidatedZipEntry, ...] | ExtractionFailure`:**
  1. Reject `len(infos) > max_entries` -> `zip_bomb_or_budget_exceeded`.
  2. Reject whole-archive if `any(info.flag_bits & 0x1 != 0 for info in infos)` (`TF-26`) -> `locked_or_unsafe`.
  3. On every `ZipInfo`: reject NUL bytes, leading `/` or `\`, Windows drive prefixes (`len >= 2 and name[1] == ":"`), backslash separators or raw `..` segments before `posixpath.normpath` resolution -> `unsafe_archive_path` (`TF-03`). Reject symlink mode (`stat.S_ISLNK(info.external_attr >> 16)`) -> `unsafe_archive_symlink` (`TF-04`). Check `norm_name.casefold()` uniqueness -> `duplicate_case_entry` (`TF-05`).
- **`stream_entry_verified(zf: zipfile.ZipFile, info: zipfile.ZipInfo, *, max_bytes: int, max_ratio: float, ratio_floor_bytes: int, collect_bytes: bool) -> StreamedEntryResult | ExtractionFailure`:**
  - Opens `zf.open(info, "r")` (catching `zipfile.BadZipFile`, `RuntimeError`, `zlib.error`, `EOFError`) and iterates `64 KiB` chunks while updating `hashlib.sha256()`, accumulating `actual_bytes`, aborting **mid-stream** whenever:
    - `actual_bytes > max_bytes` -> `zip_bomb_or_budget_exceeded`;
    - `actual_bytes > ratio_floor_bytes` and `actual_bytes / max(info.compress_size, 1) > max_ratio` -> `zip_bomb_or_budget_exceeded` (`TF-02`).
  - After EOF, verifies `actual_bytes == info.file_size`; mismatch -> `zip_bomb_or_budget_exceeded` (catches forged headers even for small bombs).
- **`read_verified_zip_member(source: InputSource, *, locator: str, expected_sha256: str | None, max_bytes: int, max_ratio: float, ratio_floor_bytes: int, max_input_bytes: int, module_name: str) -> bytes | ExtractionFailure`:**
  - Validates source via `_fs`, runs full container entry validation (`unsafe_archive_path`, `unsafe_archive_symlink`, `duplicate_case_entry`, `locked_or_unsafe`), looks up normalized `locator` (`artifact_not_found` if absent), streams with `collect_bytes=True`, and checks `expected_sha256` if provided (`sha256_mismatch`).
- **`classify_pk_container(zf: zipfile.ZipFile) -> Literal["docx", "xlsx", "pptx", "zip", "disallowed_macro"]`:**
  - Inspects lowercase normalized member names **macro indicators first** (checking any `*/vbaProject.bin` / `vbaProject.bin` entry or `[Content_Types].xml` `<= 1 MiB` for `.macroEnabled.` / `vbaProject`, so `.docm`/`.xlsm`/`.pptm` carrying `xl/workbook.xml` + `xl/vbaProject.bin` per `TF-16` always classify as `"disallowed_macro"` rather than `"xlsx"`), then maps `"word/document.xml"` -> `"docx"`, `"xl/workbook.xml"` -> `"xlsx"`, `"ppt/presentation.xml"` -> `"pptx"`, otherwise `"zip"`.

### 4.3 `_xml.py` (DOCTYPE prolog guard & hardened `lxml.etree`)

- **`scan_prolog_for_doctype(head_bytes: bytes, *, module_name: str) -> ExtractionFailure | None`:** Scans leading XML bytes (up to `64 KiB`, skipping UTF-8/16 BOM, `<?...?>` PIs, whitespace, and `<!--...-->` comments); rejects `<!DOCTYPE` or `<!ENTITY` case-insensitively with `ExtractionFailure("forbidden_xml_doctype")` (`TF-06`, `TF-44`, `TF-56`) before `lxml` runs (`RW-06-07` header-only check preserves streaming speed).
- **Parser & streaming factories:** Constructs `lxml.etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True, huge_tree=False)` for bounded DOM parts (`docx`, `pptx`, `xml`, XLSX small parts) and `lxml.etree.iterparse(stream, events=("start", "end"), resolve_entities=False, load_dtd=False, no_network=True, huge_tree=False)` clearing processed elements + ancestors immediately inside single-pass `doc_extract.xlsx`.
- **`read_ooxml_properties(...)`:** Optional stateless helper extracting `docProps/core.xml` (`dc:title`, `dc:creator`, `dc:subject`, `dc:language`, `dcterms:created`/`modified`) and `docProps/app.xml` (`Slides`, `Words`, etc.) without coupling OOXML body traversal.

### 4.4 `_spans.py` (`A3` settled framing-free projection engine)

```python
@dataclass(frozen=True, slots=True)
class TextChunk:
    text: str
    is_synthetic_framing: bool = False
    unit_label: str | None = None


def project_with_spans(
    chunks: Sequence[TextChunk], *, basis: SpanBasis = "utf8_bytes"
) -> tuple[str, tuple[TextSpan, ...]]: ...
```

- Concatenates `chunk.text` cleanly in adapter reading order (producing `plain_reading_order` or `PlainText.text`); advances `cursor` by `len(chunk.text.encode("utf-8"))` when `basis == "utf8_bytes"` (default per `A3`) or `len(chunk.text)` when `basis == "unicode_codepoints"`.
- Emits `TextSpan(start=cursor, end=end, basis=basis, unit_label=chunk.unit_label)` **exclusively for non-framing chunks (`not chunk.is_synthetic_framing`)** indexing directly into `plain_reading_order` (or `PlainText.text`), guaranteeing synthetic banners such as `[Page 464]\n`, `[Sheet Summary]\n`, or `[Slide 2]\n` never shift or appear inside `TextSpan` ranges and `utf8_bytes` spans align on valid UTF-8 codepoint boundaries (`SC-19(b)`, `TF-39`, `RW-03-01`).

---

## 5. Standalone composable intake (`doc_extract.unwrap`, `doc_extract.sniff`)

Mixed-format callers compose `unwrap_single_layer -> sniff_format -> match -> doc_extract.<format>` cleanly with zero shared outer intake boundary:

```mermaid
flowchart TD
    Caller["Mixed Caller or Thin CLI"] --> Unwrap["unwrap_single_layer(source, declared_hint, options)"]
    Unwrap -->|Unsafe path, oversized, bomb, corrupt, or nested .gz/.bz2/.xz| Fail["ExtractionFailure"]
    Unwrap -->|UnwrapResult: payload, remaining_hint, unwrap_notices| Sniff["sniff_format(payload, remaining_hint, options, unwrap_notices)"]
    Sniff -->|raw .gz, .rar/.tar, disallowed, text-for-binary, corrupt| Fail
    Sniff -->|SniffResult: target_format, combined_notices| Match["Caller matches SniffResult.target_format"]
    Match -->|calls doc_extract.format passing payload + upstream_notices| Adapter["Independent Format Adapter"]
    Adapter -->|Native result or ExtractionFailure merging upstream_notices| Done["Returned directly to caller"]
```

### 5.1 `doc_extract.unwrap`

```python
@dataclass(frozen=True, slots=True)
class UnwrapOptions:
    max_input_bytes: int = 512 * 1024 * 1024
    max_compressed_bytes: int = 64 * 1024 * 1024
    max_decompressed_bytes: int = 64 * 1024 * 1024
    max_expansion_ratio: float = 100.0
    ratio_floor_bytes: int = 1024 * 1024


@dataclass(frozen=True, slots=True)
class UnwrapResult:
    payload: InputSource  # Unwrapped bytes when compressed; original path/bytes untouched when uncompressed
    wrapper: Literal["gzip", "bz2", "xz"] | None
    remaining_hint: str | None
    notices: tuple[IntakeNotice, ...]


def unwrap_single_layer(
    source: InputSource,
    *,
    declared_hint: str | None = None,
    options: UnwrapOptions | None = None,
) -> UnwrapResult | ExtractionFailure: ...
```

- Magic prefixes checked (reading at most initial `16` bytes on path streams via `_fs`): `\x1f\x8b` (`gzip`), `BZh` (`bz2`), `\xfd7zXZ\x00` (`xz`).
- **If not compressed:** validates `_fs` `max_input_bytes` (`512 MiB` so `RW-05-01` `bd045912.zip` passes without copying into RAM!) and returns `UnwrapResult(payload=source, wrapper=None, remaining_hint=declared_hint, notices=())` with zero full-file allocation.
- **If compressed:** verifies raw compressed stream size `<= max_compressed_bytes` (`64 MiB`), streams `64 KiB` decompressed chunks via `zlib.decompressobj(16 + zlib.MAX_WBITS)` / `bz2.BZ2Decompressor()` / `lzma.LZMADecompressor()`, aborting immediately (`compression_budget_exceeded`) if decoded size exceeds `max_decompressed_bytes` (`64 MiB`) or ratio exceeds `max_expansion_ratio` (`100.0`) above `ratio_floor_bytes` (`1 MiB`, catching `TF-20`). Corrupt streams return `corrupt_or_empty_document`.
- Hint stripping: removes matching trailing wrapper suffix (`.gz`, `.bz2`, `.xz`) or wrapper MIME (`application/gzip`, `application/x-gzip`, `application/x-bzip2`, `application/x-xz`) into `remaining_hint` (if no inner suffix remains, e.g., extensionless Bronze `fca_nsm-00a1fdc7` with `.gz` hint, sets `remaining_hint = None`, avoiding false hint mismatches on `SC-10(a)`).
- Nested wrapper check: inspects unwrapped output prefix for `\x1f\x8b` / `BZh` / `\xfd7zXZ\x00`; if present, fails closed immediately with `ExtractionFailure("nested_compression")` (`TF-19`, `SC-11`). Note trailing compressed members in multi-member `.gz` (`unused_data`) are rejected cleanly if compressed magic repeats (`nested_compression`).

### 5.2 `doc_extract.sniff` (Normative Table 1 sole owner)

```python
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
    notices: tuple[IntakeNotice, ...]


def sniff_format(
    source: InputSource,
    *,
    declared_hint: str | None = None,
    options: SniffOptions | None = None,
    upstream_notices: tuple[IntakeNotice, ...] = (),
) -> SniffResult | ExtractionFailure: ...
```

Exact Normative Table 1 precedence (all `ExtractionFailure`s preserve `upstream_notices`):
1. Compressed wrapper magic (`.gz`, `.bz2`, `.xz`) -> `ExtractionFailure("requires_unwrap")`.
2. Legacy binary OLE2 (`\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1` `.doc`/`.xls`/`.ppt`) or legacy hint (`.doc`) when `disallow_legacy_binary=True` -> `ExtractionFailure("disallowed_format")` (`TF-15`).
3. Unsupported archives: RAR4 (`Rar!\x1a\x07\x00`), RAR5 (`Rar!\x1a\x07\x01\x00`), or POSIX `tar` (`ustar` at byte offset `257`) -> `ExtractionFailure("unsupported_archive")` (`TF-21`, `TF-22`, `TF-27`..`29`, `SC-14`).
4. `%PDF-` within first `1024` bytes -> `target = "pdf"` (if HTML hint -> adds `IntakeNotice("hint_mismatch", ..., value="hint_mismatch_notice")` `TF-73`).
5. `PK\x03\x04` or `PK\x05\x06` -> inspects central directory via `_zip` (`max_pk_entries`, rejecting encrypted/traversal/symlink/duplicate entries directly): `"disallowed_macro"` (`.docm`/`.xlsm`/`.pptm` when `disallow_macros=True`) -> `ExtractionFailure("disallowed_format")` (`TF-16`); otherwise `"docx" | "xlsx" | "pptx" | "zip"`.
6. **Empty payload (`len == 0`) & BOMless multi-byte encodings (`TF-13`):**
   - **Empty payload (`b""`):** Binary container hint (`pdf`, `docx`, `xlsx`, `pptx`, `zip`, `gz`, `bz2`, `xz`) -> `ExtractionFailure("corrupt_or_empty_document")`; HTML/XHTML hint (`.html`, `.htm`, `.xhtml`, `text/html`) -> `target = "html"`; standalone XML hint (`.xml`, `application/xml`, `text/xml`) -> `ExtractionFailure("disallowed_format")` if `not options.allow_standalone_xml`, else `target = "xml"`; otherwise `target = "text"`.
   - **BOMless UTF-16/UTF-32 null-interleaved prefix (e.g. `TF-13` `b"<\x00m\x00e\x00t\x00a\x00"`):** Binary container hint -> `ExtractionFailure("incompatible_text_for_binary_hint")`; HTML/XHTML hint OR stripped-NUL ASCII prefix matching `<html` / `<!doc` / `<meta` / `<?xml` -> route `target = "html"` (where `doc_extract.html` validates narrow-charset anti-spoofing -> `ExtractionFailure("invalid_encoding")`, `TF-13`); otherwise `ExtractionFailure("invalid_encoding")`.
7. **Text & Markup classification:**
   - HTML (`<!DOCTYPE html`, `<html`, `<head`, `<body`, `<div`, `<script`, `<template`, or XHTML `<?xml` + XHTML namespace / HTML tags) -> `target = "html"` (adds `hint_mismatch_notice` on `.pdf` hint `TF-72`, `SC-07`).
   - Non-HTML XML (`<?xml` or clean well-formed XML root element) -> if `not options.allow_standalone_xml`: `ExtractionFailure("disallowed_format")` (`TF-74`, `SC-09`), else `target = "xml"`.
   - Valid UTF-8/single-byte printable prose paired with a **binary container hint** (`pdf`, `docx`, `xlsx`, `pptx`, `zip`, `gz`, `bz2`, `xz` — e.g. `b"404 Not Found"`, `TF-14`, `SC-08`) -> `ExtractionFailure("incompatible_text_for_binary_hint")`.
   - Printable valid UTF-8 -> `target = "text"`; malformed UTF-8 with binary control bytes and unknown magic -> `ExtractionFailure("invalid_utf8" | "corrupt_or_empty_document")` (`TF-10`).

### Discriminating dry-run traces (Intake & Adapters)

1. **`report.pdf.gz` (`declared_hint="report.pdf.gz"`, owner-locked `SC-10(b)`):** `unwrap_single_layer` -> `UnwrapResult(pdf_bytes, "gzip", remaining_hint="report.pdf", notices=[compression_wrapper("gzip")])` -> `sniff_format(..., declared_hint="report.pdf", upstream_notices=...)` -> `SniffResult("pdf", ..., notices=[compression_wrapper("gzip")])` (zero spurious hint mismatch!) -> caller calls `doc_extract.pdf.extract_pdf(..., upstream_notices=...)` -> `PdfDocument` with both `compression_wrapper("gzip")` and `owner_permissions("owner_permissions_notice")`.
2. **`nested.html.gz.gz` (`SC-11`, `TF-19`):** `unwrap_single_layer` decompresses outer layer, detects `\x1f\x8b` prefix in output, returns `ExtractionFailure("nested_compression")` immediately without calling `sniff_format`.
3. **`archive.rar.gz` (`SC-11`, `TF-21`):** `unwrap_single_layer` unwraps boundedly (`compression_wrapper("gzip")`) -> `sniff_format(..., upstream_notices=...)` -> sees `Rar!` -> returns `ExtractionFailure("unsupported_archive")` carrying `compression_wrapper("gzip")` inside `metadata.computed`.
4. **`e93c247b...html` (`%PDF-` bytes + `.html` hint, `SC-07`, `TF-73`):** `sniff_format` returns `SniffResult("pdf", notices=[hint_mismatch("hint_mismatch_notice")])`; calling `doc_extract.html.extract_html` directly returns `ExtractionFailure("typed_target_mismatch")` immediately.
5. **`b"404 Not Found"` + `.pdf` hint (`SC-08`, `TF-14`):** Rejected by `sniff_format` as `incompatible_text_for_binary_hint`, AND rejected if passed directly to `extract_pdf` (`typed_target_mismatch`).

---

## 6. Eight independent format modules (`doc_extract.<format>`)

All direct calls enforce `_fs` safety (`options.max_input_bytes`) + strict target format agreement fail-closed (`typed_target_mismatch` on wrong formats, raw `.gz`/`.bz2`/`.xz`, RAR/tar, or plain-text error pages under binary modules). Calling `doc_extract.<format>` with raw `.gz` never unwraps automatically (`SC-10(c)`). Notice merging attaches caller-supplied `upstream_notices` to both native results and `ExtractionFailure`.

### 6.1 `doc_extract.pdf` (`[pdf]`, `ADR-001`, `ADR-004`)

```python
@dataclass(frozen=True, slots=True)
class PdfOptions:
    escalation_policy: EscalationPolicy = "signal_external_needs"
    allow_empty_static: bool = False
    span_basis: SpanBasis = "utf8_bytes"
    max_input_bytes: int = 64 * 1024 * 1024
    max_decoded_stream_bytes: int = 64 * 1024 * 1024
    max_form_xobject_bytes: int = 2_000_000
    max_form_xobject_depth: int = 16
    max_filter_chain_depth: int = 4
    include_markdown: bool = False


@dataclass(frozen=True, slots=True)
class PageRecord:
    page_number: int  # 1-based physical index
    width_pt: float
    height_pt: float
    cropbox: tuple[float, float, float, float]
    raster_coverage_ratio: float  # CTM union clipped to CropBox (excl. spacers)
    is_image_dominated: bool  # raster_coverage_ratio >= 0.50
    digital_char_count: int
    plain_text: str


@dataclass(frozen=True, slots=True)
class PdfTable:
    table_id: str
    page_numbers: tuple[int, ...]  # Links logically split multi-page tables (SC-16)
    rows: tuple[tuple[str, ...], ...]
    unit_qualifiers: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PdfDocument:
    outcome: Literal["usable", "partial", "needs_ocr"]
    metadata: DocumentMetadata
    pages: tuple[PageRecord, ...]
    tables: tuple[PdfTable, ...]
    plain_reading_order: str  # Zero Markdown #, **, or TSV-framed tables (A3)
    markdown: str | None
    text_spans: tuple[
        TextSpan, ...
    ]  # Framing-free _spans offsets indexing into plain_reading_order
    embedded_artifacts: tuple[EmbeddedArtifact, ...]
    gaps: tuple[CoverageGap, ...]


def extract_pdf(
    source: InputSource,
    *,
    options: PdfOptions | None = None,
    upstream_notices: tuple[IntakeNotice, ...] = (),
) -> PdfDocument | ExtractionFailure: ...


def extract_attachment(
    source: InputSource,
    *,
    locator: str,  # /Filespec key/filename (e.g. "terms.txt" TF-38)
    expected_sha256: str | None = None,
    options: PdfOptions | None = None,
) -> bytes | ExtractionFailure: ...
```

- **Signature & preflight order (`ADR-001`):**
  1. Reject wrong prefix (`%PDF-` must appear in first `1024` bytes) or truncated/zero-object files -> `typed_target_mismatch` / `corrupt_or_empty_document` (`tiny.pdf` `< 100ms`!).
  2. `pypdf.PdfReader`: if encrypted, call `decrypt("")` (with `cryptography`); empty-pw unlock succeeds (`PasswordType.OWNER_PASSWORD`) emitting `IntakeNotice("owner_permissions", ..., value="owner_permissions_notice")` (`TF-18`, `TF-70`, `RW-03-04`); user-lock fails closed (`locked_or_unsafe`, `TF-71`, `RW-03-05`).
  3. Stream safety pass (strictly skipping decompression of `/Subtype /Image` pixel streams per `SC-05(b)`): validate `/Filter` chains against `{FlateDecode, ASCIIHexDecode, ASCII85Decode, LZWDecode, RunLengthDecode}` (`disallowed_pdf_filter`, `TF-08`), depth `<= 4`, cumulative decoded non-image `/Contents` & `/ObjStm` bytes `<= max_decoded_stream_bytes` (`pdf_decoded_budget_exceeded`, `TF-09`). Traverse Form XObjects deduplicated by `(objnum, gennum)` bounded at `max_form_xobject_bytes` / `max_form_xobject_depth` (`ADR-001`).
- **CTM-scaled structural raster coverage (`ADR-004` + `TF-33`/`34`/`36`/`76`/`77` fix):**
  1. Record every placed `/Subtype /Image` CTM bounding box clipped to page `/CropBox` (including `1x1`-pixel images scaled via CTM).
  2. Group placements by `(image_obj_ref, stream_sha256)` per page. If placement count `>= 10` (e.g., `TF-36` `90` tiles, `RW-02-02` `89` tiles), consolidate into one `CoverageGap("suppression_summary", ..., count=N)` and exclude from un-tiled counts.
  3. Exclude non-tiled placements that are tiny structural spacers/hairlines: `min(rendered_w_pt, rendered_h_pt) <= 2.0 and rendered_area_ratio < 0.005`.
  4. On each page, compute clipped union area ratio `raster_coverage_ratio`:
     - If `>= 0.50`: set `PageRecord.is_image_dominated = True` and append `CoverageGap("image_dominated", location=f"page:{p}")` (`TF-33`, `TF-76`, `TF-77`, `RW-01-11`, `RW-01-13`).
     - Else for each remaining non-spacer placement with `rendered_area_ratio >= 0.005` or `(rendered_w_pt >= 24.0 and rendered_h_pt >= 12.0)`: append `CoverageGap("inline_raster_omission", location=f"page:{p}")` (`TF-34`, `RW-02-06`).
  5. After `pypdfium2` text extraction (dropping `/StrikeOut` rects with `strikeout_annotation` gap and outside-`/CropBox` chars with `cropbox_clipping` gap), determine `yield_kind`: if **all** pages have `is_image_dominated` and non-repeating digital body chars `< 100` chars/page -> `"raster_dominated"` (`ExtractionFailure("raster_dominated")` if `fail_on_unusable`, else `outcome = "needs_ocr"`); elif empty non-raster -> `"empty_static"`; elif `gaps` non-empty -> `"partial_with_gaps"` (`"partial"`, keeping full primary content on mixed digital+chart pages `TF-76`/`TF-77`/`RW-01-13` and `RW-01-02`/`08`); else `"usable"`.
- **Plain reading order & Hop-2:** Gutter detection stitches multi-column reading order without `#`/`**` Markdown markers (`SC-15`, `TF-30`); adjacent continuation tables spanning `/CropBox` page breaks link into one `PdfTable` (`SC-16`); nearby currency/unit headers attach to `PdfTable.unit_qualifiers`; `_spans.project_with_spans` excludes `[Page N]\n` page banners (`TF-39`, `RW-03-01`); `extract_attachment` locates matching `/Filespec` (`locator`), enforces `max_decoded_stream_bytes` / filter allowlist, and verifies `expected_sha256` (`TF-38`). Zero page rendering or OCR/VLMs.

### 6.2 `doc_extract.html` (`[html]`, `ADR-002`, `ADR-003`)

```python
PassiveScriptKind: TypeAlias = Literal[
    "json_ld", "next_data", "nuxt_data", "application_json"
]


@dataclass(frozen=True, slots=True)
class HtmlOptions:
    escalation_policy: EscalationPolicy = "signal_external_needs"
    allow_empty_static: bool = False
    advisory_charset: str | None = None
    span_basis: SpanBasis = "utf8_bytes"
    passive_script_kinds: frozenset[PassiveScriptKind] = frozenset({"json_ld"})
    max_input_bytes: int = 64 * 1024 * 1024
    max_passive_script_bytes: int = 1 * 1024 * 1024
    max_total_passive_script_bytes: int = 4 * 1024 * 1024
    include_markdown: bool = False


@dataclass(frozen=True, slots=True)
class HtmlPageRecord:  # Native to HTML (never imports pdf.PageRecord)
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
    parsed_json: JsonValue | None  # Strict JsonValue (zero Any); None if malformed JSON
    raw_text: str | None = None


@dataclass(frozen=True, slots=True)
class HtmlDocument:
    outcome: Literal["usable", "partial", "needs_render"]
    metadata: DocumentMetadata
    resolved_encoding: str
    plain_reading_order: str
    primary_article: str  # Strictly on HtmlDocument (OPD-3 A3)
    canonical_structured: str
    markdown: str | None
    tables: tuple[tuple[tuple[str, ...], ...], ...]
    pages: tuple[HtmlPageRecord, ...]  # Non-empty on pdf2htmlEX fixed-canvas docs
    structured_facts: tuple[StructuredFact, ...]
    passive_scripts: tuple[PassiveScriptRecord, ...]
    text_spans: tuple[
        TextSpan, ...
    ]  # Framing-free _spans offsets indexing into plain_reading_order
    embedded_artifacts: tuple[EmbeddedArtifact, ...]
    gaps: tuple[CoverageGap, ...]


def extract_html(
    source: InputSource,
    *,
    options: HtmlOptions | None = None,
    declared_hint: str | None = None,
    upstream_notices: tuple[IntakeNotice, ...] = (),
) -> HtmlDocument | ExtractionFailure: ...


def extract_iframe_srcdoc(
    source: InputSource,
    *,
    locator: str,  # "iframe_srcdoc" (1st) or "iframe_srcdoc[N]"
    expected_sha256: str | None = None,
    options: HtmlOptions | None = None,
) -> bytes | ExtractionFailure: ...
```

- **Wrong-format check (`typed_target_mismatch`):** Before byte decoding, reject `%PDF-`, `PK`, `.gz`/`.bz2`/`.xz`, RAR/tar/OLE2, and standalone non-HTML `<?xml` payloads whose root tag lacks HTML/XHTML local name (`html`) and XHTML namespace (`http://www.w3.org/1999/xhtml`).
- **5-step strict byte decoding & UTF-16/32 anti-spoof (`SC-06`, `ADR-002`):**
  1. Reject un-BOMed UTF-16/UTF-32 null-byte interleaving patterns (`\x00` cadence > `20%` across ASCII letters) paired with narrow 8-bit charsets (`invalid_encoding`, `TF-13`).
  2. Resolve across (a) `options.advisory_charset` (or `declared_hint` charset), (b) BOM (`utf-8-sig`, `utf-16`, `utf-32`), (c) `<meta charset>` / `http-equiv` / XML `encoding=`, (d) strict `utf-8`, (e) clean `cp1252` fallback strictly when multi-byte NUL interleaving is absent. Record `encoding_override` (`value="utf-8"` `TF-11`) or `single_byte_fallback` (`value="cp1252"` `TF-12`) in `DocumentMetadata.computed`; reject residual invalid streams without `\ufffd` (`invalid_encoding`).
  3. Strip leading `<?xml ...?>` declaration on decoded str before `lxml.html.fromstring` (`HTMLParser` offline, no network).
- **`ADR-003` DOM `data-cfemail` disposition (pre-flattening):**

```mermaid
flowchart TD
    Node["DOM node with [data-cfemail]"] --> Ancestor{"In semantic chrome (footer/nav/aside/role)? AND outside main/article/table?"}
    Ancestor -->|Yes| DecodeHex["Validate even hex len>=4 + XOR + strict UTF-8 + email check"]
    Ancestor -->|No| Trailer{"Trailing body>div block <=1500 chars outside main/article/table matching RNS attribution cues?"}
    Trailer -->|Yes| DecodeHex
    Trailer -->|No| FailSafe["Keep undecoded, emit zero '[email protected]', add CoverageGap('obfuscated_contact')"]
    DecodeHex -->|Valid email| Emit["Emit decoded address + Notice('cfemail_decoded') (stay usable)"]
    DecodeHex -->|Malformed hex or invalid UTF-8| FailSafe
    FailSafe --> Partial["Outcome becomes partial (TF-68)"]
```

- **Global visibility pruning vs `OPD-3` (`A3`) `primary_article` chrome filtering:**
  1. **Global DOM visibility pruning (applies to ALL HTML outputs: `plain_reading_order`, `canonical_structured`, `primary_article`, `markdown`, and `tables`):** Strip `<script>`, `<style>`, `0x0` `<noscript>` tracking pixels (`TF-63`), `1x1`/`0x0` tracking iframes (`TF-67`), `<ix:hidden>` (after recording `StructuredFact`), `<ix:exclude>`, closed/inert `<template>`, and elements hidden via `[hidden]` or CSS `display: none` / `visibility: hidden` (`RW-04-06` `0864G` / `"Company information"`), **except** promoted Streaming SSR `<div hidden id="S:*">` (`TF-59`) and open declarative shadow trees (`<template shadowrootmode="open">`, `[data-se-open-shadow-root]`, `TF-64`). Visible `<nav>` and `<footer>` remain inside `plain_reading_order` (`RW-04-06`).
  2. **`primary_article` chrome filtering (applies ONLY to `HtmlDocument.primary_article` on top of visibility-pruned DOM):** Select semantic `<main>`, `<article>`, or `[role="main"|"article"]` (preferring deepest primary container with highest visible prose count; fallback to `<body>` clone), then strip visible `<nav>`, `<footer>`, `<aside>`, site `<header>` outside `<article>`, `[role="navigation"|"banner"|"complementary"|"contentinfo"|"dialog"]`, cookie/consent overlays, trailing `ADR-003` disclaimers, and high-link-density nav chrome (`anchor_chars / total_chars > 0.50` and `anchor_count >= 3` and `total_chars < 400` outside data tables/headings; `TF-65`).
- **Static DOM patterns, iXBRL, `pdf2htmlEX`, `OPD-4`, Hop-2:**
  - Promote `<div hidden id="S:*">` (`TF-59`) and open shadow DOM (`<template shadowrootmode="open">`, `[data-se-open-shadow-root]`, `TF-64`); escalate unhydrated `<template id="B:*">` (`"Loading..."`, `TF-60`), `<noscript>` JS gates (`TF-62`), and Cloudflare challenges (`TF-66`) to `needs_render` (or `ExtractionFailure("script_shell_only")` under `fail_on_unusable`); extract substantive `<noscript>` prose (`TF-61` `6ix`); suppress `0x0` GTM `<noscript>` pixels (`TF-63`); emit `excluded_inert_or_closed_template` when script-referenced closed/inert `<template>` exists (`TF-64`); strip base64 `data:` font/image URIs (`stripped_data_uri_assets`), parse `<div id="pf...">` into native `HtmlPageRecord`s, merge `<span class="_ _0">` kerning (`TF-68`), and recover `colspan`/nested tables across unclosed `<head>` (`TF-69`).
  - iXBRL (`TF-58`, `TF-79`, `RW-04-10`): stitch `ix:continuation` chains deterministically (`continuation_ids`), populate `fact_kind` (`"non_fraction"` vs `"non_numeric"`), `numeric_value`, `scale` (`10**scale`), `sign="-"`, `format_name`, and `ixt*:fixed-zero` into `StructuredFact`, preserve multiple facts per cell, and isolate `<ix:hidden>`/`<ix:exclude>` subtrees from visible prose.
  - `OPD-4` (`A4`): parse `<script>` matching `options.passive_script_kinds` (`"json_ld"` default; opt-in `"next_data"`, `"nuxt_data"`, `"application_json"`) enforcing `max_passive_script_bytes = 1 MiB` & `max_total_passive_script_bytes = 4 MiB` (`passive_script_truncated` gap if exceeded; extract scalar `title`/`author`/`published_date` from `json_ld` + `<meta>`/`OG` into `DocumentMetadata.declared`, `TF-65`).
  - Hop-2 `<iframe srcdoc>` (`TF-67`): assign exact `locator = "iframe_srcdoc"` on the first `<iframe srcdoc>` (`"iframe_srcdoc[1]"`, ... for additional ones), digest decoded UTF-8 bytes with SHA-256, pair with `embedded_document_not_expanded`, and verify identically inside `extract_iframe_srcdoc`.

### 6.3 `doc_extract.docx` (`[docx]`/`[ooxml]`, `ADR-002`)

```python
@dataclass(frozen=True, slots=True)
class DocxOptions:
    escalation_policy: EscalationPolicy = "signal_external_needs"
    allow_empty_static: bool = False
    span_basis: SpanBasis = "utf8_bytes"
    max_input_bytes: int = 64 * 1024 * 1024
    max_member_bytes: int = 16 * 1024 * 1024
    max_total_uncompressed_bytes: int = 128 * 1024 * 1024
    max_expansion_ratio: float = 100.0
    ratio_floor_bytes: int = 1024 * 1024
    include_markdown: bool = False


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
class DocxDocument:
    outcome: Literal["usable", "partial"]
    metadata: DocumentMetadata
    sections: tuple[DocxSection, ...]
    footnotes: tuple[tuple[str, str], ...]  # (footnote_id, text); separators dropped
    comments: tuple[tuple[str, str], ...]  # (comment_id, text)
    plain_reading_order: str  # Current flow (w:del suppressed, TSV tables)
    canonical_structured: str
    markdown: str | None
    text_spans: tuple[TextSpan, ...]  # Indexes plain_reading_order via _spans
    embedded_artifacts: tuple[EmbeddedArtifact, ...]
    gaps: tuple[CoverageGap, ...]


def extract_docx(
    source: InputSource,
    *,
    options: DocxOptions | None = None,
    upstream_notices: tuple[IntakeNotice, ...] = (),
) -> DocxDocument | ExtractionFailure: ...


def extract_embedding(
    source: InputSource,
    *,
    locator: str,  # e.g. "word/embeddings/schedule.xlsx" (TF-43)
    expected_sha256: str | None = None,
    options: DocxOptions | None = None,
) -> bytes | ExtractionFailure: ...
```

- **Mechanics:** Verifies `[Content_Types].xml` + `word/document.xml` (rejecting non-DOCX / macro `.docm` -> `typed_target_mismatch` / `disallowed_format`, catching `17 MiB` `word/media/padding.xml` via `max_member_bytes = 16 MiB` -> `zip_bomb_or_budget_exceeded` `TF-45`, blocking `<!DOCTYPE>` via `_xml` -> `forbidden_xml_doctype` `TF-44`); binds section headers/footers via `w:sectPr` `.rels` IDs across 6 slots (`default`/`first_page`/`even_page` + `is_linked_to_previous`, ignoring header XML numbering `TF-40`); deduplicates `mc:AlternateContent` (`Choice` only `TF-42`); preserves nested tables (`TSV` inside plain view); separates `w:ins` vs `w:del` (`w:del` excluded from `plain_reading_order`/clean views + `CoverageGap("suppressed_deleted_revisions")` `TF-41`); drops structural footnote separators `w:type="separator"|"continuationSeparator"` / `id in ("-1", "0")` (`TF-42`); exposes `word/embeddings/*` via `extract_embedding` (`TF-43`).

### 6.4 `doc_extract.xlsx` (`[xlsx]`/`[ooxml]`, `A2` `OPD-2`, `ADR-002`)

```python
CellValueKind: TypeAlias = Literal[
    "empty", "string", "number", "boolean", "error", "date_serial"
]


@dataclass(frozen=True, slots=True)
class XlsxOptions:
    escalation_policy: EscalationPolicy = "signal_external_needs"
    allow_empty_static: bool = False
    span_basis: SpanBasis = "utf8_bytes"
    max_cells: int | None = None  # OPD-2 A2: uncapped by default
    max_rows: int | None = None  # OPD-2 A2: uncapped by default
    max_input_bytes: int = 64 * 1024 * 1024
    max_buffered_member_bytes: int = 16 * 1024 * 1024
    max_streamed_part_bytes: int = 64 * 1024 * 1024
    max_total_uncompressed_bytes: int = 256 * 1024 * 1024
    max_expansion_ratio: float = 100.0
    ratio_floor_bytes: int = 1024 * 1024
    include_markdown: bool = False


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
class XlsxWorkbook:
    outcome: Literal["usable", "partial"]
    metadata: DocumentMetadata
    date_epoch: Literal[1900, 1904]
    sheets: tuple[XlsxSheet, ...]
    plain_reading_order: str  # Visible TSV sheets only (hidden suppressed; A3)
    canonical_structured: str
    markdown: str | None
    text_spans: tuple[TextSpan, ...]  # Indexes plain_reading_order via _spans
    gaps: tuple[CoverageGap, ...]


def extract_xlsx(
    source: InputSource,
    *,
    options: XlsxOptions | None = None,
    upstream_notices: tuple[IntakeNotice, ...] = (),
) -> XlsxWorkbook | ExtractionFailure: ...
```

- **Mechanics:** Verifies `[Content_Types].xml` + `xl/workbook.xml`; header-scans XML parts via `_xml.scan_prolog_for_doctype` (`TF-56`); reads `workbook.xml`, `styles.xml`, `comments*.xml`, and `LabelInfo.xml`/MIP custom props (populated into `metadata.governance_labels`, `TF-55`) under `16 MiB`; single-pass streams `sharedStrings.xml` and `worksheets/*.xml` via `_xml.iterparse_stream` under `64 MiB` part / `256 MiB` total caps (`32.91 MB` `sheet8.xml` admitted clean!). Uncapped by default (`A2`): emits `CoverageGap("budget_limit")` only if caller configures `max_cells` or `max_rows` and hits it; preserves `formula` + cached `cached_value`, raw `number_format` (`TF-50`, `TF-51`), `display_basis`, string `"00123"` vs numeric `123`, `date_epoch` + `is_1900_serial_60` warning (`TF-52`, `TF-53`), `visible`/`hidden`/`very_hidden` sheet states (omitting `hidden`/`very_hidden` from default projections + `CoverageGap("suppressed_hidden_sheets")` `TF-54`), ignores inflated `<dimension>` (`XFD1048576`), trims trailing blank cells, and formats visible TSV sheets via `_spans` (`A3`).

### 6.5 `doc_extract.pptx` (`[pptx]`/`[ooxml]`, `ADR-002`)

```python
@dataclass(frozen=True, slots=True)
class PptxOptions:
    escalation_policy: EscalationPolicy = "signal_external_needs"
    allow_empty_static: bool = False
    span_basis: SpanBasis = "utf8_bytes"
    max_input_bytes: int = 64 * 1024 * 1024
    max_member_bytes: int = 16 * 1024 * 1024
    max_total_uncompressed_bytes: int = 128 * 1024 * 1024
    max_expansion_ratio: float = 100.0
    ratio_floor_bytes: int = 1024 * 1024
    include_markdown: bool = False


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
class PptxDeck:
    outcome: Literal["usable", "partial"]
    metadata: DocumentMetadata
    computed_slide_count: int
    slides: tuple[PptxSlide, ...]
    masters: tuple[PptxMaster, ...]
    plain_reading_order: str  # Visible slides + notes in storage order (TSV tables)
    canonical_structured: str
    markdown: str | None
    text_spans: tuple[TextSpan, ...]  # Indexes plain_reading_order via _spans
    embedded_artifacts: tuple[EmbeddedArtifact, ...]
    gaps: tuple[CoverageGap, ...]


def extract_pptx(
    source: InputSource,
    *,
    options: PptxOptions | None = None,
    upstream_notices: tuple[IntakeNotice, ...] = (),
) -> PptxDeck | ExtractionFailure: ...


def extract_embedding(
    source: InputSource,
    *,
    locator: str,  # e.g. "ppt/embeddings/chart1.xlsx" (TF-49)
    expected_sha256: str | None = None,
    options: PptxOptions | None = None,
) -> bytes | ExtractionFailure: ...
```

- **Mechanics:** Verifies `ppt/presentation.xml` (`typed_target_mismatch` / `_zip` / `_xml`); traverses slide storage order (`PptxSlide.index`) vs author display labels (`'9'`) and `show="0"` hidden flags (suppressing `show="0"` from default projections + `CoverageGap("suppressed_hidden_slides")`); flattens `<p:grpSp>` reading order; separates `masters` boilerplate from slide-authored shapes; extracts speaker notes, native chart categories/series (`chart*.xml`) + `ppt/embeddings/*.xlsx` descriptors (`TF-49`, `extract_embedding`), paired `a16:svgBlip` PNG+SVG icons as one visual unit (`paired_icon_count`, zero gap flooding, `TF-46`), and `<a:uFill>` color underlines; emits `CoverageGap("unextracted_diagram_connectors")` on SmartArt/`<p:cxnSp>`/`<a:custGeom>` (`TF-46`, `TF-49`, `RW-07-07`/`10`); records stale `docProps/app.xml` slide count & dangling `<p14:sectionLst>` in `DocumentMetadata.computed` (`stale_app_xml`, `dangling_section_list`); handles 0-slide masters (`computed_slide_count == 0`, `TF-47`, `TF-48`, `SC-24`) per Normative Table 2 (`allow_empty_static=True` -> `"usable"`, `False` + `fail_on_unusable` -> `ExtractionFailure("empty_static")`, `False` + `signal_external_needs` -> `"partial"` with suppressed synthetic body).

### 6.6 `doc_extract.xml` (`[xml]`, `ADR-002`)

```python
@dataclass(frozen=True, slots=True)
class XmlOptions:
    escalation_policy: EscalationPolicy = "signal_external_needs"
    allow_empty_static: bool = False
    span_basis: SpanBasis = "utf8_bytes"
    max_input_bytes: int = 64 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class XmlElement:
    tag: str
    attributes: tuple[tuple[str, str], ...]
    text: str | None
    children: tuple["XmlElement", ...] = ()


@dataclass(frozen=True, slots=True)
class XmlDocument:
    outcome: Literal["usable", "partial"]
    metadata: DocumentMetadata
    root_tag: str
    root: XmlElement
    plain_reading_order: str
    canonical_structured: str
    text_spans: tuple[TextSpan, ...]  # Indexes plain_reading_order via _spans
    gaps: tuple[CoverageGap, ...]


def extract_xml(
    source: InputSource,
    *,
    options: XmlOptions | None = None,
    upstream_notices: tuple[IntakeNotice, ...] = (),
) -> XmlDocument | ExtractionFailure: ...
```

- **Mechanics:** Opt-in direct standalone XML adapter (`sniff_format` enforces caller `allow_standalone_xml=False` policy exclusion per `SC-09` prior to dispatch). Rejects `%PDF-`, `PK`, `.gz`/`.bz2`/`.xz`, RAR/tar, HTML `<!DOCTYPE html>`, and non-XML text -> `typed_target_mismatch`; checks `<!DOCTYPE>` via `_xml` -> `forbidden_xml_doctype` (`TF-06`); parses cleanly via hardened `lxml.etree` into structured element text + `_spans` (`None` Hop-2; zero ZIP deps).

### 6.7 `doc_extract.zip` (core stdlib, `SC-12`, `SC-13`, `SC-37`)

```python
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
class ZipInventory:
    outcome: Literal["partial"]
    metadata: DocumentMetadata
    entry_count: int
    summary_text: str
    embedded_artifacts: tuple[EmbeddedArtifact, ...]
    gaps: tuple[CoverageGap, ...]


def extract_zip_inventory(
    source: InputSource,
    *,
    options: ZipOptions | None = None,
    upstream_notices: tuple[IntakeNotice, ...] = (),
) -> ZipInventory | ExtractionFailure: ...


def extract_member(
    source: InputSource,
    *,
    locator: str,
    expected_sha256: str | None = None,
    options: ZipOptions | None = None,
) -> bytes | ExtractionFailure: ...
```

- **Mechanics:** Rejects RAR/tar -> `unsupported_archive` (`TF-27`, `TF-28`) and non-ZIP files -> `typed_target_mismatch`; streams via `_zip` (`512 MiB` streaming SHA-256 across `64 KiB` chunks with `< 1 MiB` RAM, handling `RW-05-01` `bd045912.zip` cleanly while catching `TF-02`..`05` and whole-archive `locked_or_unsafe` `TF-26`); zero-entry ZIP -> `ZipInventory(outcome="partial", entry_count=0, gaps=(CoverageGap("empty_archive", ...),))` (`TF-25`); tags ESEF canonical candidates (`reports/.../*.xhtml` / `-T01.html` outside `*_viewer.html` -> `role="canonical_report"`) vs `*_viewer.html` -> `role="viewer_wrapper"` (`TF-24`), emitting `embedded_document_not_expanded` gap; immune to `fail_on_unusable`; `extract_member` uses `_zip.read_verified_zip_member` under `max_member_bytes` (`SC-37`, `TF-02`..`04`, `TF-24`, `TF-26`).

### 6.8 `doc_extract.text` (core stdlib)

```python
@dataclass(frozen=True, slots=True)
class TextOptions:
    escalation_policy: EscalationPolicy = "signal_external_needs"
    allow_empty_static: bool = False
    span_basis: SpanBasis = "utf8_bytes"
    max_input_bytes: int = 64 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class PlainText:
    outcome: Literal["usable", "partial"]
    metadata: DocumentMetadata
    text: str
    text_spans: tuple[TextSpan, ...]  # Indexes PlainText.text via _spans
    gaps: tuple[CoverageGap, ...]


def extract_text(
    source: InputSource,
    *,
    options: TextOptions | None = None,
    upstream_notices: tuple[IntakeNotice, ...] = (),
) -> PlainText | ExtractionFailure: ...
```

- **Wrong-format & strict UTF-8 contract:**
  - Rejects binary/compressed magic prefixes (`%PDF-`, `PK`, `.gz`/`.bz2`/`.xz`, RAR, tar, OLE2), NUL or binary control bytes (`0x00..0x08`, `0x0e..0x1f` excluding `\t`/`\n`/`\r`/`\f`), and structured markup prologs (case-insensitive leading `<!doctype`, `<html`, `<?xml`) -> `typed_target_mismatch`; decodes UTF-8 strictly (`errors="strict"` -> `invalid_utf8`, `TF-10`, zero `\ufffd`); handles empty string per `allow_empty_static`; projects normalized `\n` prose with `_spans` (`None` Hop-2; zero third-party deps).

---

## 7. Thin CLI consumer (`src/doc_extract/cli.py`) & exit codes

`doc_extract.cli` composes standalone intake and independent format modules without re-introducing an intermediate envelope layer:

- **Arguments:** `doc-extract [--version] [--format {auto,pdf,html,docx,xlsx,pptx,xml,zip,text}] [--hint MIME_OR_EXT] [--view {summary,plain,canonical,markdown,primary_article,json}] [--fail-on-unusable] [--allow-empty-static] [--disallow-xml] <path>`
- **Execution flow:** If `--format == "auto"`, calls `unwrap_single_layer(path, declared_hint=hint)` -> `sniff_format(unwrapped.payload, declared_hint=unwrapped.remaining_hint, options=..., upstream_notices=unwrapped.notices)` -> dispatches via `match sniff_res.target_format` to `doc_extract.<format>(unwrapped.payload, ..., upstream_notices=sniff_res.notices)`. If `--format != "auto"`, skips `unwrap`/`sniff` and calls the named `doc_extract.<format>` module directly (consistent with direct API semantics).
- **Exit codes:** `0` on native result returned (`usable`, `partial`, `needs_ocr`, or `needs_render`); `1` on `ExtractionFailure` (writes typed `error_code` + `reason` to `stderr`, zero synthetic content to `stdout`); `2` on invalid CLI arguments (`argparse`).

---

## 8. Implementation waves & verification matrix

Strict dependency-ordered implementation across Waves 1–3 ensures every unit is independently testable:

| Wave | Modules & Deliverables | Concrete Verification Gates |
| :--- | :--- | :--- |
| **Wave 1: Pure leaves, bottom-up helpers, standalone intake** | `types.py`, `_fs.py`, `_zip.py`, `_xml.py`, `_spans.py`, `unwrap.py`, `sniff.py` | Unit tests for `O_NOFOLLOW`/FIFO/`st_size` (`TF-01`), `TF-02`..`06`, `TF-10`, `TF-14`..`22`, `TF-26`..`29`, `TF-72`..`74`; confirm stdlib-only core (except `lxml` strictly inside `_xml`), `ruff check`, `ruff format --check`, `mypy` `strict=true`. |
| **Wave 2: Eight independent peer adapters** *(any order)* | `pdf.py`, `html.py`, `docx.py`, `xlsx.py`, `pptx.py`, `xml.py`, `zip.py`, `text.py` | Per-format unit + technical feature suites (`TF-08`..`09`, `TF-11`..`13`, `TF-23`..`25`, `TF-30`..`71`, `TF-75`..`79`), Hop-2 `SC-37` tests, **module import-isolation test** proving zero cross-adapter imports, zero `lxml`/`zipfile` in `pdf`/`text`/`zip`, zero `visual-triage` imports (`ADR-004`). |
| **Wave 3: Thin CLI, optional extras, & harness alignment** | `cli.py`, `pyproject.toml` optional extras + `uv.lock`, `README.md`/`AGENTS.md` (`Exclusion #5`), evaluation adapter + stale expectation sync | End-to-end CLI tests; update `14` `TD-1-PDF` `expected_outcome="usable"` -> `"partial"` (`ADR-004`), align `evaluation-suite.md` (`OPD-1`, `TD-6` Hop-2 readers, `TD-7`, `Part C`), wire `RW-06-07` `max_cells=200_000` for `OPD-2` budget assertion under `A2` uncapped default, run full `156`-case `TF-01`..`79` + local `RW-01`..`07` (`77/77`) benchmarks under `Part C` rules (`<= 128 MiB` `bd045912.zip`, `<= 256 MiB` `ixbrl.html`, `<= 512 MiB` `Barclays 494p`). |
