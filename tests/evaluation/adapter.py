"""Evaluation bridge composing doc-extract standalone intake and independent adapters."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from os import PathLike
from typing import Literal, assert_never

from doc_extract.docx import (
    DocxFailure,
    DocxOptions,
    extract_docx,
    extract_embedding as extract_docx_embedding,
)
from doc_extract.html import (
    HtmlFailure,
    HtmlOptions,
    StructuredFact,
    extract_html,
    extract_iframe_srcdoc,
)
from doc_extract.pdf import (
    PdfFailure,
    PdfOptions,
    extract_attachment,
    extract_pdf,
)
from doc_extract.pptx import (
    PptxFailure,
    PptxOptions,
    extract_embedding as extract_pptx_embedding,
    extract_pptx,
)
from doc_extract.sniff import FormatTarget, SniffFailure, SniffOptions, sniff_format
from doc_extract.text import TextFailure, TextOptions, extract_text
from doc_extract.unwrap import UnwrapFailure, unwrap_single_layer
from doc_extract.xlsx import XlsxFailure, XlsxOptions, XlsxWorkbook, extract_xlsx
from doc_extract.xml import XmlFailure, XmlOptions, extract_xml
from doc_extract.zip import ZipFailure, extract_member, extract_zip_inventory
from tests.evaluation.models import (
    CandidateOutput,
    EvaluationCase,
    LocalCorpusRef,
    MemberRetrievalOutput,
    SyntheticFixtureSpec,
)

_EscalationPolicy = Literal["fail_on_unusable", "signal_external_needs"]


@dataclass(frozen=True, slots=True)
class _CaseSettings:
    case_id: str
    hint: str | None
    policy: _EscalationPolicy
    allow_empty: bool
    allow_xml: bool


def _failure_output(error_code: str, meta: dict[str, str]) -> CandidateOutput:
    return CandidateOutput(
        outcome="failure",
        primary_text="",
        metadata=meta,
        gap_codes=(error_code,),
        error_code=error_code,
    )


def _sample_utf8_spans(plain: str, spans: Sequence[tuple[int, int]]) -> str:
    if plain.isascii():
        return " ".join(plain[start:end] for start, end in spans)
    raw = plain.encode("utf-8")
    return " ".join(
        raw[start:end].decode("utf-8", errors="strict") for start, end in spans
    )


def _extract_case_settings(case: EvaluationCase) -> _CaseSettings:
    src = case.source
    if isinstance(src, SyntheticFixtureSpec):
        return _CaseSettings(
            case_id=case.case_id,
            hint=src.declared_hint,
            policy=src.escalation_policy,
            allow_empty=src.allow_empty_static,
            allow_xml=src.allow_standalone_xml,
        )
    if isinstance(src, LocalCorpusRef):
        return _CaseSettings(
            case_id=case.case_id,
            hint=src.declared_hint,
            policy=src.escalation_policy,
            allow_empty=src.allow_empty_static,
            allow_xml=True,
        )
    assert_never(src)


def _collect_fact_tokens(facts: Sequence[StructuredFact]) -> tuple[str, ...]:
    tokens: dict[str, None] = {}
    for fact in facts:
        if fact.is_hidden:
            continue
        tokens[f"scale={fact.scale}"] = None
        if fact.sign == "-":
            tokens["sign=-"] = None
        if fact.is_fixed_zero:
            tokens["fixed-zero"] = None
    return tuple(tokens)


def _alpha_a1_number_format(workbook: XlsxWorkbook) -> str | None:
    for sheet in workbook.sheets:
        if sheet.name != "Alpha":
            continue
        for row in sheet.rows:
            for cell in row:
                if cell.coordinate == "A1":
                    return cell.number_format
    return None


def _run_pdf_case(
    payload: bytes | str | PathLike[str],
    cfg: _CaseSettings,
    meta: dict[str, str],
) -> CandidateOutput:
    res = extract_pdf(
        payload,
        options=PdfOptions(
            escalation_policy=cfg.policy, allow_empty_static=cfg.allow_empty
        ),
    )
    if isinstance(res, PdfFailure):
        return _failure_output(res.error_code, meta)
    meta["plain_reading_order"] = res.plain_reading_order
    meta["source_span_sample"] = _sample_utf8_spans(
        res.plain_reading_order, [(s.start, s.end) for s in res.text_spans]
    )
    if res.metadata.owner_permissions:
        meta["access_notice"] = "owner_permissions_notice"
    if res.metadata.declared.author:
        meta["author"] = res.metadata.declared.author
    return CandidateOutput(
        outcome=res.outcome,
        primary_text=res.plain_reading_order,
        page_texts={p.page_number: p.plain_text for p in res.pages},
        metadata=meta,
        gap_codes=tuple(g.code for g in res.gaps),
        artifact_paths=tuple(a.locator for a in res.attachments),
        decoded_bytes=res.decoded_stream_bytes,
    )


def _run_html_case(
    payload: bytes | str | PathLike[str],
    hint: str | None,
    cfg: _CaseSettings,
    meta: dict[str, str],
) -> CandidateOutput:
    res = extract_html(
        payload,
        declared_hint=hint,
        options=HtmlOptions(
            escalation_policy=cfg.policy,
            allow_empty_static=cfg.allow_empty,
            include_markdown=True,
        ),
    )
    if isinstance(res, HtmlFailure):
        return _failure_output(res.error_code, meta)
    meta["plain_reading_order"] = res.plain_reading_order
    meta["primary_article"] = res.primary_article
    meta["markdown"] = res.markdown or ""
    meta["primary_article_markdown"] = res.primary_article_markdown or ""
    meta["resolved_encoding"] = res.resolved_encoding
    meta["computed_notices"] = ",".join(res.metadata.computed_notices)
    og_title = next(
        (v for k, v in res.metadata.declared.extra if k == "og:title" and v), ""
    )
    if og_title:
        meta["og_title"] = og_title
    meta["source_span_sample"] = _sample_utf8_spans(
        res.plain_reading_order, [(s.start, s.end) for s in res.text_spans]
    )
    if res.metadata.declared.author is not None:
        meta["author"] = res.metadata.declared.author
    if res.metadata.declared.published_date is not None:
        meta["published_date"] = res.metadata.declared.published_date
    return CandidateOutput(
        outcome=res.outcome,
        primary_text=res.plain_reading_order,
        metadata=meta,
        gap_codes=tuple(g.code for g in res.gaps),
        artifact_paths=tuple(a.locator for a in res.iframe_artifacts),
        fact_tokens=_collect_fact_tokens(res.structured_facts),
    )


def _run_docx_case(
    payload: bytes | str | PathLike[str],
    cfg: _CaseSettings,
    meta: dict[str, str],
) -> CandidateOutput:
    res = extract_docx(
        payload,
        options=DocxOptions(
            escalation_policy=cfg.policy,
            allow_empty_static=cfg.allow_empty,
            include_markdown=True,
        ),
    )
    if isinstance(res, DocxFailure):
        return _failure_output(res.error_code, meta)
    meta["plain_reading_order"] = res.plain_reading_order
    meta["markdown"] = res.markdown or ""
    meta["computed_notices"] = ",".join(res.metadata.computed_notices)
    meta["media_count"] = str(res.metadata.media_count)
    if res.endnotes:
        meta["endnotes"] = "\n".join(f"{eid}: {txt}" for eid, txt in res.endnotes)
    meta["source_span_sample"] = _sample_utf8_spans(
        res.plain_reading_order, [(s.start, s.end) for s in res.text_spans]
    )
    if res.metadata.declared.author:
        meta["author"] = res.metadata.declared.author
    return CandidateOutput(
        outcome=res.outcome,
        primary_text=res.plain_reading_order,
        metadata=meta,
        gap_codes=tuple(g.code for g in res.gaps),
        artifact_paths=tuple(e.locator for e in res.embeddings),
    )


def _run_xlsx_case(
    payload: bytes | str | PathLike[str],
    cfg: _CaseSettings,
    meta: dict[str, str],
) -> CandidateOutput:
    max_cells = 200_000 if cfg.case_id == "RW-06-07" else None
    res = extract_xlsx(
        payload,
        options=XlsxOptions(
            escalation_policy=cfg.policy,
            allow_empty_static=cfg.allow_empty,
            max_cells=max_cells,
        ),
    )
    if isinstance(res, XlsxFailure):
        return _failure_output(res.error_code, meta)
    meta["plain_reading_order"] = res.plain_reading_order
    meta["date_epoch"] = str(res.date_epoch)
    meta["source_span_sample"] = _sample_utf8_spans(
        res.plain_reading_order, [(s.start, s.end) for s in res.text_spans]
    )
    if res.metadata.governance_labels:
        meta["governance_label"] = res.metadata.governance_labels[0].label
    if (alpha_fmt := _alpha_a1_number_format(res)) is not None:
        meta["alpha_number_format"] = alpha_fmt
    if res.metadata.declared.author:
        meta["author"] = res.metadata.declared.author
    return CandidateOutput(
        outcome=res.outcome,
        primary_text=res.plain_reading_order,
        metadata=meta,
        gap_codes=tuple(g.code for g in res.gaps),
    )


def _run_pptx_case(
    payload: bytes | str | PathLike[str],
    cfg: _CaseSettings,
    meta: dict[str, str],
) -> CandidateOutput:
    res = extract_pptx(
        payload,
        options=PptxOptions(
            escalation_policy=cfg.policy, allow_empty_static=cfg.allow_empty
        ),
    )
    if isinstance(res, PptxFailure):
        return _failure_output(res.error_code, meta)
    meta["plain_reading_order"] = res.plain_reading_order
    meta["computed_slide_count"] = str(res.computed_slide_count)
    meta["source_span_sample"] = _sample_utf8_spans(
        res.plain_reading_order, [(s.start, s.end) for s in res.text_spans]
    )
    if res.metadata.declared.author:
        meta["author"] = res.metadata.declared.author
    return CandidateOutput(
        outcome=res.outcome,
        primary_text=res.plain_reading_order,
        metadata=meta,
        gap_codes=tuple(g.code for g in res.gaps),
        artifact_paths=tuple(e.locator for e in res.embeddings),
    )


def _run_xml_case(
    payload: bytes | str | PathLike[str],
    cfg: _CaseSettings,
    meta: dict[str, str],
) -> CandidateOutput:
    res = extract_xml(
        payload,
        options=XmlOptions(
            escalation_policy=cfg.policy, allow_empty_static=cfg.allow_empty
        ),
    )
    if isinstance(res, XmlFailure):
        return _failure_output(res.error_code, meta)
    meta["plain_reading_order"] = res.plain_reading_order
    meta["root_tag"] = res.root_tag
    meta["source_span_sample"] = _sample_utf8_spans(
        res.plain_reading_order, [(s.start, s.end) for s in res.text_spans]
    )
    return CandidateOutput(
        outcome=res.outcome,
        primary_text=res.plain_reading_order,
        metadata=meta,
        gap_codes=tuple(g.code for g in res.gaps),
    )


def _run_zip_case(
    payload: bytes | str | PathLike[str], meta: dict[str, str]
) -> CandidateOutput:
    res = extract_zip_inventory(payload)
    if isinstance(res, ZipFailure):
        return _failure_output(res.error_code, meta)
    meta["plain_reading_order"] = res.summary_text
    return CandidateOutput(
        outcome=res.outcome,
        primary_text=res.summary_text,
        metadata=meta,
        gap_codes=tuple(g.code for g in res.gaps),
        artifact_paths=tuple(e.locator for e in res.entries),
    )


def _run_text_case(
    payload: bytes | str | PathLike[str],
    cfg: _CaseSettings,
    meta: dict[str, str],
) -> CandidateOutput:
    res = extract_text(
        payload,
        options=TextOptions(
            escalation_policy=cfg.policy, allow_empty_static=cfg.allow_empty
        ),
    )
    if isinstance(res, TextFailure):
        return _failure_output(res.error_code, meta)
    meta["plain_reading_order"] = res.text
    meta["source_span_sample"] = _sample_utf8_spans(
        res.text, [(s.start, s.end) for s in res.text_spans]
    )
    return CandidateOutput(
        outcome=res.outcome,
        primary_text=res.text,
        metadata=meta,
        gap_codes=tuple(g.code for g in res.gaps),
    )


def _dispatch_target(
    fmt: FormatTarget,
    payload: bytes | str | PathLike[str],
    hint: str | None,
    cfg: _CaseSettings,
    meta: dict[str, str],
) -> CandidateOutput:
    out: CandidateOutput
    match fmt:
        case "pdf":
            out = _run_pdf_case(payload, cfg, meta)
        case "html":
            out = _run_html_case(payload, hint, cfg, meta)
        case "docx":
            out = _run_docx_case(payload, cfg, meta)
        case "xlsx":
            out = _run_xlsx_case(payload, cfg, meta)
        case "pptx":
            out = _run_pptx_case(payload, cfg, meta)
        case "xml":
            out = _run_xml_case(payload, cfg, meta)
        case "zip":
            out = _run_zip_case(payload, meta)
        case "text":
            out = _run_text_case(payload, cfg, meta)
        case _ as unreachable:
            assert_never(unreachable)
    return out


class DocExtractEvaluationAdapter:
    """``CandidateAdapter`` composing unwrap, sniff, and independent format modules."""

    name: str = "doc-extract"

    def extract(self, payload: bytes, *, case: EvaluationCase) -> CandidateOutput:
        """Run hardened Hop-1 extraction on ``payload`` with external notice retention."""
        cfg = _extract_case_settings(case)
        meta: dict[str, str] = {}

        unwrapped = unwrap_single_layer(payload, declared_hint=cfg.hint)
        if isinstance(unwrapped, UnwrapFailure):
            return _failure_output(unwrapped.error_code, meta)
        if unwrapped.compression_notice is not None:
            meta["compression_wrapper"] = unwrapped.compression_notice

        sniffed = sniff_format(
            unwrapped.payload,
            declared_hint=unwrapped.remaining_hint,
            options=SniffOptions(allow_standalone_xml=cfg.allow_xml),
        )
        if isinstance(sniffed, SniffFailure):
            return _failure_output(sniffed.error_code, meta)
        if sniffed.hint_mismatch_notice is not None:
            meta["hint_provenance"] = sniffed.hint_mismatch_notice

        return _dispatch_target(
            sniffed.target_format, unwrapped.payload, sniffed.remaining_hint, cfg, meta
        )

    def extract_member(
        self,
        payload: bytes,
        *,
        artifact_path: str,
        case: EvaluationCase,
    ) -> MemberRetrievalOutput:
        """Execute Hop-2 member byte retrieval against the format-native reader."""
        cfg = _extract_case_settings(case)
        inner: bytes | str | PathLike[str] = payload
        fmt = case.format_kind
        if fmt == "gzip":
            unwrapped = unwrap_single_layer(payload, declared_hint=cfg.hint)
            if isinstance(unwrapped, UnwrapFailure):
                return MemberRetrievalOutput("failure", error_code=unwrapped.error_code)
            sniffed = sniff_format(
                unwrapped.payload,
                declared_hint=unwrapped.remaining_hint,
                options=SniffOptions(allow_standalone_xml=cfg.allow_xml),
            )
            if isinstance(sniffed, SniffFailure):
                return MemberRetrievalOutput("failure", error_code=sniffed.error_code)
            inner = unwrapped.payload
            fmt = sniffed.target_format

        res: bytes | ZipFailure | PdfFailure | DocxFailure | PptxFailure | HtmlFailure
        match fmt:
            case "zip":
                res = extract_member(inner, locator=artifact_path)
            case "pdf":
                res = extract_attachment(inner, locator=artifact_path)
            case "docx":
                res = extract_docx_embedding(inner, locator=artifact_path)
            case "pptx":
                res = extract_pptx_embedding(inner, locator=artifact_path)
            case "html" | "ixbrl":
                res = extract_iframe_srcdoc(inner, locator=artifact_path)
            case _:
                return MemberRetrievalOutput(
                    "failure", error_code="typed_target_mismatch"
                )
        if isinstance(res, bytes):
            return MemberRetrievalOutput("ok", member_bytes=res)
        return MemberRetrievalOutput("failure", error_code=res.error_code)
