# `doc-extract`

Hardened, deterministic extraction library and CLI across independent format adapters for PDF, HTML/iXBRL, DOCX, XLSX, PPTX, standalone XML, ZIP containers, and UTF-8 plain text with strict resource budgets, isolated provenance metadata, framing-free UTF-8 spans, and explicit coverage gaps.

## Architecture & Scope

`doc-extract` isolates every format domain behind an independent peer module with zero cross-imports, zero shared domain wrappers (`types`, `_spans`), and zero global `upstream_notices` plumbing:

- **Composable pure-stdlib intake:** [doc_extract.unwrap](src/doc_extract/unwrap.py) (`unwrap_single_layer`) for single-layer `.gz`/`.bz2`/`.xz` unwrapping and [doc_extract.sniff](src/doc_extract/sniff.py) (`sniff_format`) for Normative Table 1 routing. Mixed callers retain `compression_notice` and `hint_mismatch_notice` alongside downstream format outputs.
- **Eight independent format modules:** [doc_extract.pdf](src/doc_extract/pdf.py), [doc_extract.html](src/doc_extract/html.py), [doc_extract.docx](src/doc_extract/docx.py), [doc_extract.xlsx](src/doc_extract/xlsx.py), [doc_extract.pptx](src/doc_extract/pptx.py), [doc_extract.xml](src/doc_extract/xml.py), [doc_extract.zip](src/doc_extract/zip.py), and [doc_extract.text](src/doc_extract/text.py).
- **Opt-in internal security helpers:** [doc_extract._security](src/doc_extract/_security/__init__.py) (`fs`, `zip`, `xml`, `error`) for POSIX `O_NOFOLLOW | O_NONBLOCK | S_ISREG` file admission, streaming ZIP bomb/traversal/symlink/case-collision guards, and `<!DOCTYPE>`/`<!ENTITY>` XML hardening.
- **Thin CLI consumer:** [doc_extract.cli](src/doc_extract/cli.py) (`doc-extract`), lazy-importing only the selected path without forcing heavy optional dependencies for `--help`, `--version`, `text`, or `zip`.
- **Out of scope:** network acquisition and anti-bot bypasses, domain-specific semantic parsers, visual-triage OCR/VLM rendering pipelines ([ADR-004](docs/decisions/adr-004-pdf-visual-omission-triage-policy.md)), and database/corpus storage layers ([REQUIREMENTS-001](docs/requirements/requirements-001-document-extraction.md)).

## Package Installation & Optional Extras

Base `doc-extract` (`dependencies = []`) runs `unwrap`, `sniff`, `zip`, `text`, and `cli --help` / `--version` using Python stdlib only. Install only the format extras needed:

| Extra | Dependencies Installed | Enabled Modules |
| :--- | :--- | :--- |
| `(default core)` | Pure Python stdlib (`[]`) | `unwrap`, `sniff`, `zip`, `text`, CLI `--version`/`--help` |
| `[pdf]` | `pypdf>=7.2.0,<8`, `cryptography>=50.0,<51`, `pypdfium2>=5.0,<6` | `doc_extract.pdf` |
| `[html]` | `lxml>=6.0,<7` | `doc_extract.html` |
| `[docx]` / `[xlsx]` / `[pptx]` / `[ooxml]` / `[xml]` | `lxml>=6.0,<7` | `doc_extract.docx`, `xlsx`, `pptx`, `xml` |
| `[all]` | `pypdf`, `cryptography`, `pypdfium2`, `lxml` | All 8 format modules & CLI dispatch |

## CLI & Python Usage

```sh
# Auto unwrap + sniff dispatch (retains external intake notices)
doc-extract path/to/report.pdf.gz --view summary

# Plain reading order or JSON payload
doc-extract path/to/disclosure.xhtml --view primary_article
doc-extract path/to/statement.pdf --view json

# Direct adapter invocation (bypasses unwrap/sniff)
doc-extract --format text notes.txt --view plain --fail-on-unusable
```

Full CLI synopsis:
`doc-extract [--version] [--format {auto,pdf,html,docx,xlsx,pptx,xml,zip,text}] [--hint MIME_OR_EXT] [--view {summary,plain,canonical,markdown,primary_article,json}] [--fail-on-unusable] [--allow-empty-static] [--disallow-xml] [path]`

In Python, call a specific format module directly or compose `unwrap_single_layer -> sniff_format -> match` explicitly:

```python
from doc_extract.pdf import PdfDocument, PdfOptions, extract_pdf
from doc_extract.sniff import SniffFailure, sniff_format
from doc_extract.unwrap import UnwrapFailure, unwrap_single_layer

unwrapped = unwrap_single_layer("report.pdf.gz", declared_hint="report.pdf.gz")
if isinstance(unwrapped, UnwrapFailure):
    raise RuntimeError(unwrapped.reason)

sniffed = sniff_format(unwrapped.payload, declared_hint=unwrapped.remaining_hint)
if isinstance(sniffed, SniffFailure):
    raise RuntimeError(sniffed.reason)

if sniffed.target_format == "pdf":
    doc = extract_pdf(unwrapped.payload, options=PdfOptions())
    assert isinstance(doc, PdfDocument) or doc.error_code
```

See [DESIGN-001](docs/designs/design-001-document-extraction.md) for per-module data types, Hop-2 child retrieval functions, and resource caps, and the [Consumer Cookbook](docs/guides/consumer-cookbook.md) for Python integration recipes and adapter migration steps.

## Repository Layout & Verification

```text
src/doc_extract/   Intake (unwrap, sniff), opt-in _security helpers, 8 format modules, thin cli
tests/             Unit/isolation suites and 224-case offline/local evaluation suite (tests/evaluation/)
docs/              Requirements, architecture, ADRs, DESIGN-001, guides, and evaluation specs
```

See [docs/README.md](docs/README.md) for documentation conventions and [AGENTS.md](AGENTS.md) for repository engineering standards and delivery gates.

```sh
uv sync --locked
uv run --locked pytest -ra
uv run --locked mypy
uv run --locked ruff check .
uv run --locked ruff format --check .
```
