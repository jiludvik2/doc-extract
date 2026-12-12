# `doc-extract`

Hardened, deterministic document extraction library and CLI for plain text, DOCX, XLSX, HTML/ESEF ZIP, and PDF with strict resource bounds, explicit provenance, and omission warnings.

> **Status (`v0.0.1`):** Initial repository bootstrap providing the package layout, CLI skeleton, strict type/lint/test gates, and CI configuration prior to Wave 1 extractor implementation.

## Scope

`doc-extract` converts untrusted document bytes or regular files into deterministic, typed text/table representations and provenance records.

- **In scope:** hardened file/ZIP/XML reading, format/charset sniffing, and deterministic extraction for plain text, DOCX, XLSX, HTML/ESEF ZIP, and PDF.
- **Out of scope:** network acquisition and anti-bot scrapers, domain-specific semantic parsers, and database or blob storage layers.

## Planned Extras

Once Wave 1+ extractors are implemented, consumers will be able to opt into only the backends they need:

- `core` (default): hardened file/ZIP/XML I/O, sniffing/charset resolution, plain text, DOCX, XLSX, and document HTML/ESEF ZIP
- `[pdf-mupdf]`: `PyMuPDF` reading-order PDF extraction with raster-coverage (`needs-ocr`) diagnostics
- `[pdf-strict]`: pure-Python `pypdf` extraction with cumulative stream budgets and filter allowlists for untrusted web PDFs
- `[html-markdown]`: full-document HTML-to-Markdown conversion (`bs4` + `markdownify`)
- `[html-article]`: main-article extraction (`trafilatura`)
- `[cli]`: standalone `doc-extract` CLI and atomic corpus cache workflow

## Repository Layout & Documentation

```text
src/doc_extract/   Importable extraction library and CLI entry point
tests/             Unit tests and sanitized test fixtures (tests/fixtures/)
docs/              Preflight and Delivery specifications, domain models, ADRs, designs, and verification
```

See [docs/README.md](docs/README.md) for Preflight & Delivery artifact conventions and [AGENTS.md](AGENTS.md) for repository engineering standards and delivery gates.

## Development & Verification

```sh
uv sync --locked
uv run --locked pytest -ra
uv run --locked mypy
uv run --locked ruff check .
uv run --locked ruff format --check .
```
