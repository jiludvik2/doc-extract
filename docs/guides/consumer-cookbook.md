# Consumer Integration & Migration Cookbook

Operational guide for calling `doc-extract` adapters in Python and replacing ad-hoc extraction parsers in consumer repositories. For architecture invariants, see [ARCH-001](../architecture/architecture-001-document-extraction.md); for exact module dataclasses and caps, see [DESIGN-001](../designs/design-001-document-extraction.md).

## 1. Install with Minimal Extras

Base `doc-extract` has zero third-party runtime dependencies (`dependencies = []`): stdlib-only core provides `unwrap`, `sniff`, `zip`, `text`, and `doc-extract --version`/`--help`. Install only the extras your consumer needs, pinned to an immutable Git tag (once tagged) or commit SHA via `uv`:

```toml
[project]
dependencies = ["doc-extract[pdf]"] # choose: pdf, html, docx, xlsx, pptx, ooxml, xml, or all

[tool.uv.sources]
doc-extract = { git = "https://github.com/jiludvik2/doc-extract.git", tag = "v0.1.0" }
```

| Consumer Profile | Extra | Dependencies Pulled |
| :--- | :--- | :--- |
| Core / intake / ZIP / UTF-8 text only | `doc-extract` | None (Python stdlib only) |
| PDF pipelines | `doc-extract[pdf]` | `pypdf`, `cryptography`, `pypdfium2` |
| HTML / iXBRL pipelines | `doc-extract[html]` | `lxml` |
| OOXML / standalone XML (`docx`, `xlsx`, `pptx`, `xml`) | `doc-extract[ooxml]` (or individual `[docx]`, `[xlsx]`, `[pptx]`, `[xml]`) | `lxml` |
| Multi-format pipelines & CLI | `doc-extract[all]` | `pypdf`, `cryptography`, `pypdfium2`, `lxml` |

For standalone CLI usage:

```sh
uv tool install "doc-extract[all] @ git+https://github.com/jiludvik2/doc-extract.git@v0.1.0"
```

## 2. Adapter Usage Patterns

Every entry function accepts `bytes | str | os.PathLike[str]` and validates filesystem paths atomically via POSIX `O_NOFOLLOW | O_NONBLOCK | S_ISREG`. Never construct a shared cross-format envelope or universal AST inside `doc-extract`; choose either **direct calls** (known format) or **explicit `unwrap -> sniff -> match` composition** (mixed inputs).

### Pattern A: Direct Single-Format Call (Known Input Format)

Use direct calls when a consumer already knows the format (PDFs, HTML/DOM, PPTX, DOCX). Handle failures explicitly with `isinstance(result, <Fmt>Failure)`.

```python
from pathlib import Path
from doc_extract.pdf import PdfDocument, PdfFailure, PdfOptions, extract_pdf

result = extract_pdf(
    Path("prospectus.pdf"),
    options=PdfOptions(escalation_policy="signal_external_needs"),
)
if isinstance(result, PdfFailure):
    raise RuntimeError(f"{result.error_code}: {result.reason}")

assert isinstance(result, PdfDocument)
if result.outcome == "needs_ocr":
    ...  # Hand off to consumer OCR pipeline (ADR-004 keeps OCR external)

text = (
    result.plain_reading_order
)  # Markdown-free; [Page N]\n banners outside text_spans
```

For downloaded HTML or browser-rendered DOMs, pass `declared_hint` (filename or `Content-Type`) and set `dom_origin="browser_rendered_dom"` when feeding post-render DOM snapshots:

```python
from doc_extract.html import HtmlDocument, HtmlFailure, HtmlOptions, extract_html

doc = extract_html(
    raw_html_bytes,
    declared_hint="text/html; charset=utf-8",
    options=HtmlOptions(
        dom_origin="static",
        passive_script_kinds=frozenset({"json_ld", "next_data"}),
    ),
)
if isinstance(doc, HtmlFailure):
    raise RuntimeError(f"{doc.error_code}: {doc.reason}")

assert isinstance(doc, HtmlDocument)
if doc.outcome == "needs_render":
    ...  # Escalate JS shell / unhydrated template to consumer Playwright worker

article = doc.primary_article
facts = doc.structured_facts
```

### Pattern B: Mixed-Format Composer (`unwrap -> sniff -> match`)

When inputs arrive with untrusted extensions, compressed streams (`.gz`/`.bz2`/`.xz`), or mixed MIME types, compose `unwrap_single_layer -> sniff_format -> match` and retain intake notices (`compression_notice`, `hint_mismatch_notice`) in your own caller metadata. See [tests/evaluation/adapter.py](../../tests/evaluation/adapter.py) and [src/doc_extract/cli.py](../../src/doc_extract/cli.py) for complete reference implementations.

```python
from doc_extract.docx import extract_docx
from doc_extract.html import HtmlOptions, extract_html
from doc_extract.pdf import PdfOptions, extract_pdf
from doc_extract.pptx import extract_pptx
from doc_extract.sniff import SniffFailure, SniffOptions, sniff_format
from doc_extract.text import extract_text
from doc_extract.unwrap import UnwrapFailure, unwrap_single_layer
from doc_extract.xlsx import XlsxOptions, extract_xlsx
from doc_extract.xml import extract_xml
from doc_extract.zip import extract_zip_inventory


def extract_mixed(
    source: bytes, *, hint: str | None = None
) -> tuple[object, dict[str, str]]:
    notices: dict[str, str] = {}

    unwrapped = unwrap_single_layer(source, declared_hint=hint)
    if isinstance(unwrapped, UnwrapFailure):
        return unwrapped, notices
    if unwrapped.compression_notice is not None:
        notices["compression_wrapper"] = unwrapped.compression_notice

    sniffed = sniff_format(
        unwrapped.payload,
        declared_hint=unwrapped.remaining_hint,
        options=SniffOptions(allow_standalone_xml=True),
    )
    if isinstance(sniffed, SniffFailure):
        return sniffed, notices
    if sniffed.hint_mismatch_notice is not None:
        notices["hint_provenance"] = sniffed.hint_mismatch_notice

    match sniffed.target_format:
        case "pdf":
            return extract_pdf(unwrapped.payload, options=PdfOptions()), notices
        case "html":
            return extract_html(
                unwrapped.payload,
                declared_hint=sniffed.remaining_hint,
                options=HtmlOptions(),
            ), notices
        case "docx":
            return extract_docx(unwrapped.payload), notices
        case "xlsx":
            return extract_xlsx(
                unwrapped.payload, options=XlsxOptions(max_cells=200_000)
            ), notices
        case "pptx":
            return extract_pptx(unwrapped.payload), notices
        case "xml":
            return extract_xml(unwrapped.payload), notices
        case "zip":
            return extract_zip_inventory(unwrapped.payload), notices
        case "text":
            return extract_text(unwrapped.payload), notices
```

### Pattern C: Hop-2 Caller-Pull Retrieval

No adapter recursively parses embedded documents or ZIP members in one call. Instead, Hop-1 returns flat child descriptors paired with an `embedded_document_not_expanded` gap, and the caller pulls specific child bytes via the format-owned Hop-2 reader (with optional `expected_sha256` verification):

| Module | Hop-1 Child Descriptor Sequence | Hop-2 Bounded Reader (`-> bytes \| *Failure`) |
| :--- | :--- | :--- |
| `doc_extract.zip` | `inventory.entries` (`ZipEntryArtifact`) | `extract_member(source, *, locator, expected_sha256=None, options=None)` |
| `doc_extract.pdf` | `doc.attachments` (`PdfAttachment`) | `extract_attachment(source, *, locator, expected_sha256=None, options=None)` |
| `doc_extract.docx` | `doc.embeddings` (`DocxEmbedding`) | `extract_embedding(source, *, locator, expected_sha256=None, options=None)` |
| `doc_extract.pptx` | `deck.embeddings` (`PptxEmbedding`) | `extract_embedding(source, *, locator, expected_sha256=None, options=None)` |
| `doc_extract.html` | `doc.iframe_artifacts` (`HtmlIframeArtifact`) | `extract_iframe_srcdoc(source, *, locator, expected_sha256=None, options=None)` |

```python
from doc_extract.zip import ZipInventory, extract_member, extract_zip_inventory

inv = extract_zip_inventory(archive_bytes)
if isinstance(inv, ZipInventory):
    for entry in inv.entries:
        if entry.role == "canonical_report":
            child_bytes = extract_member(
                archive_bytes,
                locator=entry.locator,
                expected_sha256=entry.sha256,
            )
            if isinstance(child_bytes, bytes):
                report, child_notices = extract_mixed(child_bytes, hint=entry.locator)
```

## 3. Quick Reference & Behavioral Gotchas

| Module | Extra | Entry Function | Success Result | Failure Result |
| :--- | :--- | :--- | :--- | :--- |
| `doc_extract.unwrap` | Core | `unwrap_single_layer` | `UnwrapResult` | `UnwrapFailure` |
| `doc_extract.sniff` | Core | `sniff_format` | `SniffResult` | `SniffFailure` |
| `doc_extract.pdf` | `[pdf]` | `extract_pdf` | `PdfDocument` | `PdfFailure` |
| `doc_extract.html` | `[html]` | `extract_html` | `HtmlDocument` | `HtmlFailure` |
| `doc_extract.docx` | `[docx]` / `[ooxml]` | `extract_docx` | `DocxDocument` | `DocxFailure` |
| `doc_extract.xlsx` | `[xlsx]` / `[ooxml]` | `extract_xlsx` | `XlsxWorkbook` | `XlsxFailure` |
| `doc_extract.pptx` | `[pptx]` / `[ooxml]` | `extract_pptx` | `PptxDeck` | `PptxFailure` |
| `doc_extract.xml` | `[xml]` | `extract_xml` | `XmlDocument` | `XmlFailure` |
| `doc_extract.zip` | Core | `extract_zip_inventory` | `ZipInventory` | `ZipFailure` |
| `doc_extract.text` | Core | `extract_text` | `PlainText` | `TextFailure` |

Keep these contract details in mind when wiring callers:

- **Direct adapters never unwrap or cross-dispatch:** Passing raw `.gz` bytes or an HTML file to `extract_pdf` returns `PdfFailure`; use `unwrap_single_layer` + `sniff_format` for unknown or compressed inputs.
- **Markdown output is opt-in:** `include_markdown` defaults to `False` on `PdfOptions`, `HtmlOptions`, `DocxOptions`, `XlsxOptions`, and `PptxOptions` (`result.markdown` is `None` unless `include_markdown=True`).
- **`declared_hint` on direct calls:** Only `unwrap_single_layer`, `sniff_format`, and `extract_html` accept `declared_hint`; pass `sniffed.remaining_hint` into `extract_html` so HTTP `Content-Type` charset headers inform fallback decoding.
- **Framing-free spans:** `text_spans` (`span_basis="utf8_bytes"` by default, `"unicode_codepoints"` opt-in) index `plain_reading_order` (`text` on `PlainText`) while excluding synthetic framing like `[Page N]\n` and `[Sheet ...]\n`.
- **`ZipInventory` never triggers `fail_on_unusable`:** `extract_zip_inventory` always yields `outcome="partial"` (with an `empty_archive` gap on empty ZIPs) so mixed pipelines can inspect and pull Hop-2 members cleanly.
- **Spreadsheet caps (`OPD-2`):** `XlsxOptions(max_cells=None, max_rows=None)` is uncapped by default (bounded by ZIP/XML stream byte caps); untrusted scale pipelines should pass explicit `max_cells` / `max_rows` limits.
- **Passive scripts & rendered DOMs (`OPD-4`):** `HtmlOptions.passive_script_kinds` defaults to `frozenset({"json_ld"})`. Opt into `"next_data"`, `"nuxt_data"`, or `"application_json"` explicitly, and set `dom_origin="browser_rendered_dom"` when feeding rendered DOM bytes.
- **Partial vs escalation outcomes:** Under `escalation_policy="signal_external_needs"` (the default), `PdfDocument` emits `"partial"` for inline raster/`/StrikeOut` omissions and `"needs_ocr"` for image-dominated scans, while `HtmlDocument` emits `"needs_render"` for JS shells. Set `escalation_policy="fail_on_unusable"` when unusable inputs must return `*Failure`.

## 4. Migration Playbook: Replacing Non-Standard Adapters

Migrate **one consumer repository at a time**, ordered from smallest integration surface to largest:

1. CLI consumers switching tool invocation to `doc-extract`
2. Single-format HTML consumers (`doc-extract[html]`)
3. Office-only consumers (`doc-extract[pptx,docx]` or `doc-extract[ooxml]`)
4. PDF consumers (`doc-extract[pdf]`)
5. Mixed-format pipelines (`doc-extract[all]`, one subsystem PR at a time)

### Four-Step Per-Consumer Cutover

1. **Shadow-diff in gitignored `.scratch/`:** Run the existing legacy adapter and `doc-extract` side by side on that consumer's real fixtures and gold checks. Compare extracted facts, outcome classifications, UTF-8 byte-span citations, and wall/RSS headroom.
2. **Fix extraction bugs upstream in `doc-extract`:** Never patch around a parser issue with consumer-side regexes or monkey-patches. Add a synthetic or corpus regression test in `doc-extract`, fix the adapter upstream, tag a new release, and bump the consumer's tag pin.
3. **Cut over and delete legacy adapters in one wave:** Switch callers to `doc_extract.<format>` (or one thin local `unwrap -> sniff -> match` composer), delete the legacy wrapper modules and compatibility shims, and remove unused parser dependencies (`pymupdf`/`fitz`, `pdfplumber`, `pdfminer.six`, `openpyxl`, `python-docx`, `python-pptx`, `beautifulsoup4`, `trafilatura`, `markitdown`, etc.) from `pyproject.toml` and `uv.lock`.
4. **Lock out regressions structurally with Ruff `TID251`:** Ban direct imports of legacy parser libraries in the consumer's `pyproject.toml` so future changes route through `doc-extract` automatically:

```toml
[tool.ruff.lint]
extend-select = ["TID251"]

[tool.ruff.lint.flake8-tidy-imports.banned-api]
"fitz".msg = "Use doc_extract.pdf instead of PyMuPDF."
"pdfplumber".msg = "Use doc_extract.pdf instead of pdfplumber."
"pdfminer".msg = "Use doc_extract.pdf instead of pdfminer."
"openpyxl".msg = "Use doc_extract.xlsx instead of openpyxl."
"docx".msg = "Use doc_extract.docx instead of python-docx."
"pptx".msg = "Use doc_extract.pptx instead of python-pptx."
"bs4".msg = "Use doc_extract.html instead of BeautifulSoup."
"markitdown".msg = "Use doc_extract.<format> instead of markitdown."
```

In the same migration PR, add a short note in the migrated consumer's `AGENTS.md` naming its `doc-extract` extra, its entry point (direct `doc_extract.<format>` or local composer module), and the rule that parsing fixes belong upstream in `doc-extract`.

### Ownership Boundary Checklist

| Owned by `doc-extract` | Owned by Consumer Repository |
| :--- | :--- |
| POSIX regular-file safety, ZIP bomb/path checks, XML DTD guards | Directory walking, corpus manifests, mtime/hash caches |
| Single-layer `.gz`/`.bz2`/`.xz` unwrap & Normative Table 1 sniffing | HTTP fetching, retries, egress controls, TLS/proxy policy |
| Format-native parsing, reading order, iXBRL facts, tables, spans | Playwright / headless browser rendering on `outcome == "needs_render"` |
| Flat Hop-1 child descriptors & SHA-256-verified Hop-2 byte reads | OCR / VLM execution on `outcome == "needs_ocr"` |
| Format-native `*Gap` diagnostics & `ADR-003` boilerplate decode | Publisher assent, cookie dismissal, paywall, and empty-search gates |
| Bounded Python stream/memory caps (`*Options`) | Process-level RSS worker limits (`resource` / worker pool supervision) |
