"""Thin lazy-importing CLI entry point composing doc-extract intake and adapters."""

from __future__ import annotations

import argparse
import dataclasses
import importlib
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from os import PathLike
from pathlib import Path
from typing import TYPE_CHECKING, Literal, TypeAlias, assert_never

from doc_extract import __version__

if TYPE_CHECKING:
    from doc_extract.docx import DocxDocument
    from doc_extract.html import HtmlDocument
    from doc_extract.pdf import PdfDocument
    from doc_extract.pptx import PptxDeck
    from doc_extract.text import PlainText
    from doc_extract.xlsx import XlsxWorkbook
    from doc_extract.xml import XmlDocument
    from doc_extract.zip import ZipInventory

CliFormat: TypeAlias = Literal[
    "auto", "pdf", "html", "docx", "xlsx", "pptx", "xml", "zip", "text"
]
TargetFormat: TypeAlias = Literal[
    "pdf", "html", "docx", "xlsx", "pptx", "xml", "zip", "text"
]
CliView: TypeAlias = Literal[
    "summary", "plain", "canonical", "markdown", "primary_article", "json"
]
EscalationPolicy: TypeAlias = Literal["fail_on_unusable", "signal_external_needs"]

if TYPE_CHECKING:
    NativeResult: TypeAlias = (
        PdfDocument
        | HtmlDocument
        | DocxDocument
        | XlsxWorkbook
        | PptxDeck
        | XmlDocument
        | ZipInventory
        | PlainText
    )

_CANONICAL_FORMATS: frozenset[TargetFormat] = frozenset(
    {"pdf", "html", "docx", "xlsx", "pptx", "xml"}
)
_MARKDOWN_FORMATS: frozenset[TargetFormat] = frozenset(
    {"pdf", "html", "docx", "xlsx", "pptx"}
)


@dataclass(frozen=True, slots=True)
class _CliOptions:
    requested_format: CliFormat
    hint: str | None
    view: CliView
    escalation_policy: EscalationPolicy
    allow_empty_static: bool
    allow_standalone_xml: bool


@dataclass(frozen=True, slots=True)
class _CliError:
    code: str
    reason: str
    detail: str | None = None


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level doc-extract CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="doc-extract",
        description="Hardened, deterministic document extraction library and CLI.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "--format",
        dest="target_format",
        choices=("auto", "pdf", "html", "docx", "xlsx", "pptx", "xml", "zip", "text"),
        default="auto",
        help="Target format module or 'auto' to run unwrap + sniff dispatch.",
    )
    parser.add_argument(
        "--hint",
        default=None,
        metavar="MIME_OR_EXT",
        help="Advisory MIME type, filename, or extension passed to intake/HTML.",
    )
    parser.add_argument(
        "--view",
        choices=(
            "summary",
            "plain",
            "canonical",
            "markdown",
            "primary_article",
            "json",
        ),
        default="summary",
        help="Output projection view (default: summary).",
    )
    parser.add_argument(
        "--fail-on-unusable",
        action="store_true",
        help="Escalation policy rejecting empty/unusable OCR or JS-gated payloads.",
    )
    parser.add_argument(
        "--allow-empty-static",
        action="store_true",
        help="Permit genuinely empty static payloads without emitting empty_static failure.",
    )
    parser.add_argument(
        "--disallow-xml",
        action="store_true",
        help="Reject standalone generic XML documents during format routing.",
    )
    parser.add_argument(
        "path",
        nargs="?",
        default=None,
        help="Path to the input regular document file.",
    )
    return parser


def _check_view_supported(fmt: TargetFormat, view: CliView) -> _CliError | None:
    if view == "canonical" and fmt not in _CANONICAL_FORMATS:
        return _CliError(
            "unsupported_view",
            f"View 'canonical' is not supported for format {fmt!r}",
        )
    if view == "markdown" and fmt not in _MARKDOWN_FORMATS:
        return _CliError(
            "unsupported_view",
            f"View 'markdown' is not supported for format {fmt!r}",
        )
    if view == "primary_article" and fmt != "html":
        return _CliError(
            "unsupported_view",
            f"View 'primary_article' is only supported for 'html', not {fmt!r}",
        )
    return None


def _run_pdf(
    payload: bytes | str | PathLike[str], opts: _CliOptions
) -> NativeResult | _CliError:
    mod = importlib.import_module("doc_extract.pdf")
    pdf_opts = mod.PdfOptions(
        escalation_policy=opts.escalation_policy,
        allow_empty_static=opts.allow_empty_static,
        include_markdown=(opts.view == "markdown"),
    )
    res = mod.extract_pdf(payload, options=pdf_opts)
    if isinstance(res, mod.PdfFailure):
        return _CliError(res.error_code, res.reason, res.detail)
    doc: PdfDocument = res
    return doc


def _run_html(
    payload: bytes | str | PathLike[str], hint: str | None, opts: _CliOptions
) -> NativeResult | _CliError:
    mod = importlib.import_module("doc_extract.html")
    html_opts = mod.HtmlOptions(
        escalation_policy=opts.escalation_policy,
        allow_empty_static=opts.allow_empty_static,
        include_markdown=(opts.view == "markdown"),
    )
    res = mod.extract_html(payload, options=html_opts, declared_hint=hint)
    if isinstance(res, mod.HtmlFailure):
        return _CliError(res.error_code, res.reason, res.detail)
    doc: HtmlDocument = res
    return doc


def _run_docx(
    payload: bytes | str | PathLike[str], opts: _CliOptions
) -> NativeResult | _CliError:
    mod = importlib.import_module("doc_extract.docx")
    docx_opts = mod.DocxOptions(
        escalation_policy=opts.escalation_policy,
        allow_empty_static=opts.allow_empty_static,
        include_markdown=(opts.view == "markdown"),
    )
    res = mod.extract_docx(payload, options=docx_opts)
    if isinstance(res, mod.DocxFailure):
        return _CliError(res.error_code, res.reason, res.detail)
    doc: DocxDocument = res
    return doc


def _run_xlsx(
    payload: bytes | str | PathLike[str], opts: _CliOptions
) -> NativeResult | _CliError:
    mod = importlib.import_module("doc_extract.xlsx")
    xlsx_opts = mod.XlsxOptions(
        escalation_policy=opts.escalation_policy,
        allow_empty_static=opts.allow_empty_static,
        include_markdown=(opts.view == "markdown"),
    )
    res = mod.extract_xlsx(payload, options=xlsx_opts)
    if isinstance(res, mod.XlsxFailure):
        return _CliError(res.error_code, res.reason, res.detail)
    wb: XlsxWorkbook = res
    return wb


def _run_pptx(
    payload: bytes | str | PathLike[str], opts: _CliOptions
) -> NativeResult | _CliError:
    mod = importlib.import_module("doc_extract.pptx")
    pptx_opts = mod.PptxOptions(
        escalation_policy=opts.escalation_policy,
        allow_empty_static=opts.allow_empty_static,
        include_markdown=(opts.view == "markdown"),
    )
    res = mod.extract_pptx(payload, options=pptx_opts)
    if isinstance(res, mod.PptxFailure):
        return _CliError(res.error_code, res.reason, res.detail)
    deck: PptxDeck = res
    return deck


def _run_xml(
    payload: bytes | str | PathLike[str], opts: _CliOptions
) -> NativeResult | _CliError:
    mod = importlib.import_module("doc_extract.xml")
    xml_opts = mod.XmlOptions(
        escalation_policy=opts.escalation_policy,
        allow_empty_static=opts.allow_empty_static,
    )
    res = mod.extract_xml(payload, options=xml_opts)
    if isinstance(res, mod.XmlFailure):
        return _CliError(res.error_code, res.reason, res.detail)
    doc: XmlDocument = res
    return doc


def _run_zip(payload: bytes | str | PathLike[str]) -> NativeResult | _CliError:
    mod = importlib.import_module("doc_extract.zip")
    res = mod.extract_zip_inventory(payload)
    if isinstance(res, mod.ZipFailure):
        return _CliError(res.error_code, res.reason, res.detail)
    inv: ZipInventory = res
    return inv


def _run_text(
    payload: bytes | str | PathLike[str], opts: _CliOptions
) -> NativeResult | _CliError:
    mod = importlib.import_module("doc_extract.text")
    text_opts = mod.TextOptions(
        escalation_policy=opts.escalation_policy,
        allow_empty_static=opts.allow_empty_static,
    )
    res = mod.extract_text(payload, options=text_opts)
    if isinstance(res, mod.TextFailure):
        return _CliError(res.error_code, res.reason, res.detail)
    txt: PlainText = res
    return txt


def _invoke_format(
    fmt: TargetFormat,
    payload: bytes | str | PathLike[str],
    hint: str | None,
    opts: _CliOptions,
) -> NativeResult | _CliError:
    out: NativeResult | _CliError
    match fmt:
        case "pdf":
            out = _run_pdf(payload, opts)
        case "html":
            out = _run_html(payload, hint, opts)
        case "docx":
            out = _run_docx(payload, opts)
        case "xlsx":
            out = _run_xlsx(payload, opts)
        case "pptx":
            out = _run_pptx(payload, opts)
        case "xml":
            out = _run_xml(payload, opts)
        case "zip":
            out = _run_zip(payload)
        case "text":
            out = _run_text(payload, opts)
        case _ as unreachable:
            assert_never(unreachable)
    return out


def _dispatch_target(
    fmt: TargetFormat,
    payload: bytes | str | PathLike[str],
    hint: str | None,
    opts: _CliOptions,
) -> NativeResult | _CliError:
    if view_err := _check_view_supported(fmt, opts.view):
        return view_err
    try:
        return _invoke_format(fmt, payload, hint, opts)
    except ModuleNotFoundError as exc:
        pkg = exc.name or "optional dependency"
        return _CliError(
            "missing_optional_dependency",
            f"Format {fmt!r} requires extra 'doc-extract[{fmt}]' (missing {pkg!r})",
            detail=str(exc),
        )


def _execute_auto(
    path: Path, hint: str, opts: _CliOptions
) -> tuple[TargetFormat, tuple[str, ...], NativeResult] | _CliError:
    unwrap_mod = importlib.import_module("doc_extract.unwrap")
    unwrapped = unwrap_mod.unwrap_single_layer(path, declared_hint=hint)
    if isinstance(unwrapped, unwrap_mod.UnwrapFailure):
        return _CliError(unwrapped.error_code, unwrapped.reason, unwrapped.detail)

    sniff_mod = importlib.import_module("doc_extract.sniff")
    sniff_opts = sniff_mod.SniffOptions(allow_standalone_xml=opts.allow_standalone_xml)
    sniffed = sniff_mod.sniff_format(
        unwrapped.payload, declared_hint=unwrapped.remaining_hint, options=sniff_opts
    )
    if isinstance(sniffed, sniff_mod.SniffFailure):
        return _CliError(sniffed.error_code, sniffed.reason, sniffed.detail)

    notices = tuple(
        n
        for n in (unwrapped.compression_notice, sniffed.hint_mismatch_notice)
        if n is not None
    )
    auto_out = _dispatch_target(
        sniffed.target_format, unwrapped.payload, sniffed.remaining_hint, opts
    )
    if isinstance(auto_out, _CliError):
        return auto_out
    return sniffed.target_format, notices, auto_out


def _execute_request(
    path: Path, opts: _CliOptions
) -> tuple[TargetFormat, tuple[str, ...], NativeResult] | _CliError:
    hint = opts.hint if opts.hint is not None else path.name
    if opts.requested_format == "auto":
        return _execute_auto(path, hint, opts)

    fmt = opts.requested_format
    if fmt == "xml" and not opts.allow_standalone_xml:
        return _CliError(
            "disallowed_format", "Standalone XML is disabled via --disallow-xml"
        )
    direct_out = _dispatch_target(fmt, path, hint, opts)
    if isinstance(direct_out, _CliError):
        return direct_out
    return fmt, (), direct_out


def _render_plain(res: NativeResult) -> str:
    if hasattr(res, "plain_reading_order"):
        return str(res.plain_reading_order)
    if hasattr(res, "summary_text"):
        return str(res.summary_text)
    if hasattr(res, "text"):
        return str(res.text)
    return ""


def _render_summary(
    fmt: TargetFormat, notices: tuple[str, ...], res: NativeResult
) -> str:
    plain = _render_plain(res)
    gap_codes = [str(g.code) for g in res.gaps]
    lines = [
        f"format: {fmt}",
        f"outcome: {res.outcome}",
        f"intake_notices: {', '.join(notices) if notices else 'none'}",
        f"gaps: {', '.join(gap_codes) if gap_codes else 'none'}",
        f"text_bytes: {len(plain.encode('utf-8'))}",
    ]
    if hasattr(res, "entry_count"):
        lines.append(f"entries: {res.entry_count}")
    if hasattr(res, "pages"):
        lines.append(f"pages: {len(res.pages)}")
    if hasattr(res, "sheets"):
        lines.append(f"sheets: {len(res.sheets)}")
    if hasattr(res, "slides"):
        lines.append(f"slides: {len(res.slides)}")
    return "\n".join(lines)


def _format_output(
    fmt: TargetFormat, notices: tuple[str, ...], res: NativeResult, view: CliView
) -> str:
    out_text: str
    match view:
        case "summary":
            out_text = _render_summary(fmt, notices, res)
        case "plain":
            out_text = _render_plain(res)
        case "canonical":
            out_text = str(getattr(res, "canonical_structured", ""))
        case "markdown":
            md = getattr(res, "markdown", None)
            out_text = "" if md is None else str(md)
        case "primary_article":
            out_text = str(getattr(res, "primary_article", ""))
        case "json":
            payload_obj: object = dataclasses.asdict(res)
            out_text = json.dumps(
                {
                    "format": fmt,
                    "intake_notices": list(notices),
                    "result": payload_obj,
                },
                indent=2,
                sort_keys=True,
                ensure_ascii=False,
            )
        case _ as unreachable:
            assert_never(unreachable)
    return out_text


def _emit_error(err: _CliError) -> int:
    detail = f" ({err.detail})" if err.detail else ""
    sys.stderr.write(f"{err.code}: {err.reason}{detail}\n")
    return 1


def _parse_cli_options(ns: argparse.Namespace) -> _CliOptions:
    requested: CliFormat = ns.target_format
    view: CliView = ns.view
    policy: EscalationPolicy = (
        "fail_on_unusable" if ns.fail_on_unusable else "signal_external_needs"
    )
    return _CliOptions(
        requested_format=requested,
        hint=ns.hint,
        view=view,
        escalation_policy=policy,
        allow_empty_static=bool(ns.allow_empty_static),
        allow_standalone_xml=not bool(ns.disallow_xml),
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Run the doc-extract CLI entry point."""
    parser = build_parser()
    ns = parser.parse_args(argv)
    if ns.path is None:
        has_args = len(sys.argv) > 1 if argv is None else bool(argv)
        if has_args:
            parser.error("the following arguments are required: path")
        parser.print_help()
        return 0

    opts = _parse_cli_options(ns)
    outcome = _execute_request(Path(ns.path), opts)
    if isinstance(outcome, _CliError):
        return _emit_error(outcome)

    fmt, notices, res = outcome
    rendered = _format_output(fmt, notices, res, opts.view)
    if rendered and not rendered.endswith("\n"):
        rendered = f"{rendered}\n"
    elif not rendered and opts.view in {"summary", "json"}:
        rendered = "\n"
    sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
