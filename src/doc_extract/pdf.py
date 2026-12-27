"""Independent standalone digital PDF extraction module."""

from __future__ import annotations

import ctypes
import hashlib
import io
import itertools
import logging
import mimetypes
import re
import zlib
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from os import PathLike
from typing import Literal, TypeAlias, assert_never

import pypdf
import pypdf.errors
import pypdf.generic
import pypdfium2

from doc_extract._pdf import (
    geom as _pdf_geom,
    layout as _pdf_layout,
    outlines as _pdf_outlines,
    rasters as _pdf_rasters,
    streams as _pdf_streams,
    tables as _pdf_tables,
    triage as _pdf_triage,
)
from doc_extract._security.error import SecurityError, SecurityErrorCode
from doc_extract._security.fs import open_regular_source

PdfBox: TypeAlias = tuple[float, float, float, float]
PdfOutlineEntry = _pdf_outlines.PdfOutlineEntry

_PageRules = _pdf_tables.PageRules
_TextFrag = _pdf_layout.TextFrag
_FormScanBudget = _pdf_rasters.FormScanBudget
_FormScanCtx = _pdf_rasters.FormScanCtx
_ImagePlacement = _pdf_rasters.ImagePlacement
_PreflightState = _pdf_streams.PreflightState
_StreamLimits = _pdf_streams.StreamLimits
_StreamPreflightError = _pdf_streams.StreamPreflightError
_PYPDF_READ_ERRORS = _pdf_streams.PYPDF_READ_ERRORS
_axis_y_jump = _pdf_geom.axis_y_jump
_coalesce_wrapped_kv_rows = _pdf_layout.coalesce_wrapped_kv_rows
_detect_broken_text_encoding = _pdf_triage.detect_broken_text_encoding
_detect_page_angles = _pdf_geom.detect_page_angles
_detect_subpanel_fold = _pdf_layout.detect_subpanel_fold
_detect_two_page_fold = _pdf_layout.detect_two_page_fold
_extract_page_rules = _pdf_geom.extract_page_rules
_filter_offpage_rows = _pdf_geom.filter_offpage_rows
_group_rows = _pdf_layout.group_rows
_intersect_boxes = _pdf_rasters.intersect_boxes
_is_sub_frag_gap = _pdf_geom.is_sub_frag_gap
_isolate_right_margin_tags = _pdf_layout.isolate_right_margin_tags
_iter_embedded_filespecs = _pdf_streams.iter_embedded_filespecs
_join_ortho_row = _pdf_geom.join_ortho_row
_merge_boxes = _pdf_layout.merge_boxes
_merge_list_markers = _pdf_layout.merge_list_markers
_merge_tight_inline_frags = _pdf_layout.merge_tight_inline_frags
_merge_unaligned_prose_gaps = _pdf_layout.merge_unaligned_prose_gaps
_normalize_box = _pdf_rasters.normalize_box
_page_contents_bytes = _pdf_streams.page_contents_bytes
_page_has_unmapped_identity_font = _pdf_triage.page_has_unmapped_identity_font
_page_strikeout_boxes = _pdf_rasters.page_strikeout_boxes
_reconstruct_tables = _pdf_tables.reconstruct_tables
_reconstruct_tables_with_boxes = _pdf_tables.reconstruct_tables_with_boxes
_resource_xobjects = _pdf_rasters.resource_xobjects
_rotate_box_upright = _pdf_geom.rotate_box_upright
_to_upright_page_box = _pdf_geom.to_upright_page_box
_union_bounds = _pdf_rasters.union_bounds
_safe_resolve = _pdf_streams.safe_resolve
_scan_stream_for_images = _pdf_rasters.scan_stream_for_images
_snap_cardinal_angle = _pdf_geom.snap_cardinal_angle
_split_prose_column_bands = _pdf_layout.split_prose_column_bands
_wide_raw_gap = _pdf_geom.wide_raw_gap
_xobj_child_has_image = _pdf_rasters.xobj_child_has_image

SpanBasis: TypeAlias = Literal["utf8_bytes", "unicode_codepoints"]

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

_Box: TypeAlias = tuple[float, float, float, float]

_PDFIUM_ERRORS = (
    pypdfium2.PdfiumError,
    RuntimeError,
    ValueError,
    TypeError,
    IndexError,
    OSError,
)

_UNIT_QUALIFIER_RE = re.compile(
    r"(?:\b(?:GBP|EUR|USD|tCO2e|ktCO2e|MtCO2e|m|bn)\b|per cent\.|%|£|\$|€)",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class PdfFailure:
    """Typed terminal failure returned by ``extract_pdf`` and ``extract_attachment``."""

    error_code: PdfFailureCode
    reason: str
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class PdfOptions:
    """Extraction options, filter limits, Form XObject bounds, and policy controls."""

    escalation_policy: Literal["fail_on_unusable", "signal_external_needs"] = (
        "signal_external_needs"
    )
    allow_empty_static: bool = False
    span_basis: SpanBasis = "utf8_bytes"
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
    """Author-declared metadata fields extracted from the PDF Info dictionary."""

    title: str | None = None
    author: str | None = None
    subject: str | None = None
    extra: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class PdfMetadata:
    """PDF metadata separating declared fields from owner-permission notices."""

    declared: PdfDeclaredMetadata = field(default_factory=PdfDeclaredMetadata)
    owner_permissions: bool = False
    computed_notices: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PdfAttachment:
    """Descriptor for an embedded Hop-2 attachment inside ``/EmbeddedFiles``."""

    locator: str
    media_type: str
    size_bytes: int
    sha256: str


@dataclass(frozen=True, slots=True)
class PdfGap:
    """Explicit raster, annotation, clipping, attachment, or emptiness coverage gap."""

    code: PdfGapCode
    message: str
    location: str | None = None
    count: int | None = None
    bbox: PdfBox | None = None


@dataclass(frozen=True, slots=True)
class PdfSpan:
    """Framing-free span offset indexing ``PdfDocument.plain_reading_order``."""

    start: int
    end: int
    basis: SpanBasis


@dataclass(frozen=True, slots=True)
class PageRecord:
    """Per-page geometric cropbox, raster coverage ratio, and extracted prose."""

    page_number: int
    width_pt: float
    height_pt: float
    cropbox: tuple[float, float, float, float]
    raster_coverage_ratio: float
    is_image_dominated: bool
    digital_char_count: int
    plain_text: str


@dataclass(frozen=True, slots=True)
class PdfTable:
    """Aligned tabular grid, optionally continuing across a physical page break."""

    table_id: str
    page_numbers: tuple[int, ...]
    rows: tuple[tuple[str, ...], ...]
    unit_qualifiers: tuple[str, ...] = ()
    bbox: PdfBox | None = None


@dataclass(frozen=True, slots=True)
class PdfDocument:
    """Extracted digital PDF content, tables, page records, attachments, and gaps."""

    outcome: Literal["usable", "partial", "needs_ocr"]
    metadata: PdfMetadata
    pages: tuple[PageRecord, ...]
    tables: tuple[PdfTable, ...]
    plain_reading_order: str
    canonical_structured: str
    decoded_stream_bytes: int
    markdown: str | None
    text_spans: tuple[PdfSpan, ...]
    attachments: tuple[PdfAttachment, ...]
    gaps: tuple[PdfGap, ...]
    outlines: tuple[PdfOutlineEntry, ...] = ()


@dataclass(slots=True)
class _TableCandidate:
    page_number: int
    at_top: bool
    at_bottom: bool
    rows: list[tuple[str, ...]]
    unit_qualifiers: tuple[str, ...]
    bbox: PdfBox | None = None


@dataclass(slots=True)
class _TableAcc:
    table_id: str
    pages: list[int]
    rows: list[tuple[str, ...]]
    qualifiers: list[str]
    at_bottom: bool
    bbox: PdfBox | None = None


@dataclass(slots=True)
class _PdfScanState:
    decoded_stream_bytes: int = 0
    owner_permissions: bool = False
    attachments: list[tuple[PdfAttachment, bytes]] = field(default_factory=list)
    strikeouts_by_page: dict[int, list[_Box]] = field(default_factory=dict)
    cropboxes_by_page: dict[int, _Box] = field(default_factory=dict)
    mediaboxes_by_page: dict[int, _Box] = field(default_factory=dict)
    raster_ratio_by_page: dict[int, float] = field(default_factory=dict)
    image_dom_by_page: dict[int, bool] = field(default_factory=dict)
    unmapped_font_pages: set[int] = field(default_factory=set)
    gaps: list[PdfGap] = field(default_factory=list)
    gap_keys: set[tuple[PdfGapCode, str | None, str]] = field(default_factory=set)
    raw_gap_boxes: dict[tuple[PdfGapCode, str | None, str], _Box] = field(
        default_factory=dict
    )


def _add_gap(
    scan: _PdfScanState,
    code: PdfGapCode,
    message: str,
    *,
    location: str | None = None,
    count: int | None = None,
) -> None:
    key = (code, location, message if code == "suppression_summary" else "")
    if key not in scan.gap_keys:
        scan.gap_keys.add(key)
        scan.gaps.append(PdfGap(code, message, location, count))


def _record_raw_gap_bbox(
    scan: _PdfScanState,
    code: PdfGapCode,
    location: str | None,
    raw_bbox: _Box | None,
    *,
    message: str = "",
) -> None:
    if raw_bbox is None:
        return
    key = (code, location, message if code == "suppression_summary" else "")
    scan.raw_gap_boxes.setdefault(key, raw_bbox)


def _finalize_page_gap_boxes(
    scan: _PdfScanState,
    pno: int,
    eff_rot: int,
    ucbox: _Box,
    text_bbox: _Box | None,
) -> None:
    loc = f"page:{pno}"
    for idx, gap in enumerate(scan.gaps):
        if gap.location != loc or gap.bbox is not None:
            continue
        if gap.code == "broken_text_encoding":
            u_box = text_bbox if text_bbox is not None else ucbox
            scan.gaps[idx] = PdfGap(
                gap.code,
                gap.message,
                gap.location,
                gap.count,
                _to_upright_page_box(u_box, ucbox),
            )
            continue
        key = (
            gap.code,
            gap.location,
            gap.message if gap.code == "suppression_summary" else "",
        )
        raw_box = scan.raw_gap_boxes.get(key)
        if raw_box is not None:
            scan.gaps[idx] = PdfGap(
                gap.code,
                gap.message,
                gap.location,
                gap.count,
                _to_upright_page_box(_rotate_box_upright(raw_box, eff_rot), ucbox),
            )


def _validate_requested_pages(
    page_numbers: tuple[int, ...] | None,
) -> tuple[int, ...] | None:
    if page_numbers is None:
        return None
    if not page_numbers:
        raise ValueError("page_numbers must not be empty")
    for p in page_numbers:
        if type(p) is not int or p < 1:
            raise ValueError(
                f"page_numbers entries must be positive integers, got {p!r}"
            )
    return tuple(sorted(set(page_numbers)))


def _resolve_selected_pages(
    requested: tuple[int, ...] | None, total_pages: int
) -> tuple[int, ...]:
    if requested is None:
        return tuple(range(1, total_pages + 1))
    if requested[-1] > total_pages:
        raise ValueError(
            f"Requested page {requested[-1]} exceeds total page count {total_pages}"
        )
    return requested


def _map_security_error(
    code: SecurityErrorCode, reason: str, detail: str | None
) -> PdfFailure:
    mapped: PdfFailureCode
    match code:
        case (
            "unsafe_filesystem_path"
            | "input_size_exceeded"
            | "locked_or_unsafe"
            | "artifact_not_found"
            | "sha256_mismatch" as same_code
        ):
            mapped = same_code
        case (
            "zip_bomb_or_budget_exceeded"
            | "unsafe_archive_path"
            | "unsafe_archive_symlink"
            | "duplicate_case_entry"
            | "forbidden_xml_doctype"
            | "corrupt_or_empty_archive"
        ):
            mapped = "corrupt_or_empty_document"
        case _:
            assert_never(code)
    return PdfFailure(mapped, reason, detail)


def _build_spans(
    segments: list[tuple[str, bool]], basis: SpanBasis
) -> tuple[str, tuple[PdfSpan, ...]]:
    parts: list[str] = []
    spans: list[PdfSpan] = []
    cursor = 0
    for seg, is_framing in segments:
        if not seg:
            continue
        parts.append(seg)
        end = cursor + (len(seg.encode("utf-8")) if basis == "utf8_bytes" else len(seg))
        if not is_framing and end > cursor:
            spans.append(PdfSpan(cursor, end, basis))
        cursor = end
    return "".join(parts), tuple(spans)


def _map_stream_error(err: _StreamPreflightError) -> PdfFailure:
    return PdfFailure(err.error_code, err.reason, err.detail)


def _budget_err(msg: str) -> PdfFailure:
    return PdfFailure("pdf_decoded_budget_exceeded", msg)


def _decrypt_reader(reader: pypdf.PdfReader) -> bool | PdfFailure:
    if not reader.is_encrypted:
        return False
    try:
        pw_status = reader.decrypt("")
    except _PYPDF_READ_ERRORS as exc:
        return PdfFailure("locked_or_unsafe", "Encrypted PDF unlock failed", str(exc))
    if pw_status == pypdf.PasswordType.NOT_DECRYPTED:
        return PdfFailure("locked_or_unsafe", "PDF requires a non-empty user password")
    return True


def _init_pdf_reader(raw: bytes) -> pypdf.PdfReader | PdfFailure:
    if not raw:
        return PdfFailure("corrupt_or_empty_document", "Empty PDF payload")
    if b"%PDF-" not in raw[:1024]:
        return PdfFailure(
            "typed_target_mismatch", "Missing %PDF- header within 1024 bytes"
        )
    try:
        return pypdf.PdfReader(io.BytesIO(raw), strict=False)
    except pypdf.errors.LimitReachedError as exc:
        return _budget_err(f"PDF XRef stream exceeded budget: {exc}")
    except _PYPDF_READ_ERRORS as exc:
        return PdfFailure(
            "corrupt_or_empty_document", "Malformed PDF container", str(exc)
        )


def _count_pages_safe(reader: pypdf.PdfReader) -> int | PdfFailure:
    try:
        num_pages = len(reader.pages)
    except pypdf.errors.LimitReachedError as exc:
        return _budget_err(f"PDF page catalog exceeded budget: {exc}")
    except _PYPDF_READ_ERRORS as exc:
        return PdfFailure("corrupt_or_empty_document", "Invalid PDF catalog", str(exc))
    return (
        num_pages
        if num_pages > 0
        else PdfFailure("corrupt_or_empty_document", "PDF contains zero pages")
    )


def _silence_pypdf_logger() -> None:
    logger = logging.getLogger("pypdf")
    if not any(isinstance(h, logging.NullHandler) for h in logger.handlers):
        logger.addHandler(logging.NullHandler())


def _open_validated_pdf(
    raw: bytes, opts: PdfOptions
) -> tuple[pypdf.PdfReader, bool, int] | PdfFailure:
    _silence_pypdf_logger()
    if isinstance(reader := _init_pdf_reader(raw), PdfFailure):
        return reader
    if isinstance(owner_perms := _decrypt_reader(reader), PdfFailure):
        return owner_perms
    limits = _StreamLimits(opts.max_decoded_stream_bytes, opts.max_filter_chain_depth)
    pre = _pdf_streams.check_filters_and_budget(reader, limits)
    if isinstance(pre, _StreamPreflightError):
        return _map_stream_error(pre)
    if isinstance(num_pages := _count_pages_safe(reader), PdfFailure):
        return num_pages
    decoded = _pdf_streams.verify_critical_stream_refs(reader, pre, limits)
    return (
        _map_stream_error(decoded)
        if isinstance(decoded, _StreamPreflightError)
        else (reader, owner_perms, decoded)
    )


def _collect_attachments(
    reader: pypdf.PdfReader, max_stream_bytes: int
) -> list[tuple[PdfAttachment, bytes]]:
    out: list[tuple[PdfAttachment, bytes]] = []
    for fallback_name, fspec in _iter_embedded_filespecs(reader):
        locator = str(
            _safe_resolve(fspec.get("/UF"))
            or _safe_resolve(fspec.get("/F"))
            or fallback_name
        )
        ef_dict = _safe_resolve(fspec.get("/EF"))
        if not isinstance(ef_dict, pypdf.generic.DictionaryObject):
            continue
        stream_obj = _safe_resolve(ef_dict.get("/UF") or ef_dict.get("/F"))
        if not isinstance(stream_obj, pypdf.generic.StreamObject):
            continue
        try:
            decoded = _pdf_streams.decode_stream_bounded(
                stream_obj, _pdf_streams.stream_filters(stream_obj), max_stream_bytes
            )
            raw_sub = _safe_resolve(stream_obj.get("/Subtype"))
        except _PYPDF_READ_ERRORS:
            continue
        if isinstance(decoded, _StreamPreflightError):
            continue
        sub = str(raw_sub or "").lstrip("/")
        mt = (
            sub
            if "/" in sub
            else (mimetypes.guess_type(locator)[0] or "application/octet-stream")
        )
        sha = hashlib.sha256(decoded).hexdigest()
        out.append((PdfAttachment(locator, mt, len(decoded), sha), decoded))
    return out


def _scan_pdf_pages(
    reader: pypdf.PdfReader,
    opts: PdfOptions,
    scan: _PdfScanState,
    selected_pages: tuple[int, ...],
) -> None:
    budget = _FormScanBudget(opts.max_form_xobject_bytes, opts.max_form_xobject_depth)
    for pno in selected_pages:
        page = reader.pages[pno - 1]
        mbox = (0.0, 0.0, 612.0, 792.0)
        try:
            mbox = _normalize_box(page.mediabox)
            cbox = _intersect_boxes(_normalize_box(page.cropbox, fallback=mbox), mbox)
        except _PYPDF_READ_ERRORS:
            cbox = mbox
        scan.mediaboxes_by_page[pno], scan.cropboxes_by_page[pno] = mbox, cbox
        crop_area = max((cbox[2] - cbox[0]) * (cbox[3] - cbox[1]), 1.0)
        if _page_has_unmapped_identity_font(page):
            scan.unmapped_font_pages.add(pno)
        if strikes := _page_strikeout_boxes(page):
            scan.strikeouts_by_page[pno] = strikes
        xobjs = _resource_xobjects(page)
        placements: list[_ImagePlacement] = []
        if xobjs is not None and any(
            _xobj_child_has_image(xobjs.raw_get(k), budget, -1, set())[0] for k in xobjs
        ):
            try:
                cbytes = _page_contents_bytes(page, opts.max_decoded_stream_bytes)
                _scan_stream_for_images(
                    cbytes, _FormScanCtx(xobjs, cbox, budget, placements)
                )
            except (*_PYPDF_READ_ERRORS, zlib.error):
                pass
        if placements:
            cov, is_dom, r_specs = _pdf_rasters.classify_page_rasters(
                placements, crop_area
            )
            for spec in r_specs:
                _add_gap(
                    scan,
                    spec.code,
                    spec.message,
                    location=f"page:{pno}",
                    count=spec.count,
                )
                _record_raw_gap_bbox(
                    scan, spec.code, f"page:{pno}", spec.bbox, message=spec.message
                )
            scan.raster_ratio_by_page[pno], scan.image_dom_by_page[pno] = cov, is_dom
        else:
            scan.raster_ratio_by_page[pno], scan.image_dom_by_page[pno] = 0.0, False


def _make_charbox_reader(tp: pypdfium2.PdfTextPage) -> Callable[[int], _Box]:
    raw, get_box = tp.raw, pypdfium2.raw.FPDFText_GetCharBox
    left, right, bottom, top = (ctypes.c_double() for _ in range(4))
    l_ref, r_ref = ctypes.byref(left), ctypes.byref(right)
    b_ref, t_ref = ctypes.byref(bottom), ctypes.byref(top)

    def _read(idx: int) -> _Box:
        if not get_box(raw, idx, l_ref, r_ref, b_ref, t_ref):
            raise pypdfium2.PdfiumError("Failed to get charbox.")
        return (left.value, bottom.value, right.value, top.value)

    return _read


def _iter_pdfium_unicode_chars(
    tp: pypdfium2.PdfTextPage,
) -> list[tuple[str, _Box, int]]:
    n, idx = int(tp.count_chars()), 0
    read_box = _make_charbox_reader(tp)
    chars: list[tuple[str, _Box, int]] = []
    while idx < n:
        code, box = (
            int(pypdfium2.raw.FPDFText_GetUnicode(tp.raw, idx)),
            read_box(idx),
        )
        if 0xD800 <= code <= 0xDBFF and idx + 1 < n:
            low = int(pypdfium2.raw.FPDFText_GetUnicode(tp.raw, idx + 1))
            if 0xDC00 <= low <= 0xDFFF:
                cp = 0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00)
                chars.append((chr(cp), _merge_boxes(box, read_box(idx + 1)), idx))
                idx += 2
                continue
        if 0 < code <= 0x10FFFF and not (0xD800 <= code <= 0xDFFF):
            chars.append((chr(code), box, idx))
        idx += 1
    return chars


def _assemble_ortho_lines(
    ortho_by_ang: dict[int, list[tuple[str, _Box]]],
) -> list[str]:
    lines: list[str] = []
    for ang in sorted(ortho_by_ang):
        chars = ortho_by_ang[ang]
        if not chars:
            continue
        frags = _assemble_char_frags(chars)
        lines.extend(
            joined for row in _group_rows(frags) if (joined := _join_ortho_row(row))
        )
    return lines


def _chars_to_frags(
    tp: pypdfium2.PdfTextPage,
    cropbox: _Box,
    strikes: list[_Box],
    rotation: int,
    *,
    ortho_angles: frozenset[int] = frozenset(),
) -> tuple[list[_TextFrag], list[str], int, int]:
    unicode_chars = _iter_pdfium_unicode_chars(tp)
    if not unicode_chars:
        return [], [], 0, 0
    cx0, cy0, cx1, cy1 = cropbox
    kept: list[tuple[str, _Box]] = []
    ortho_by_ang: dict[int, list[tuple[str, _Box]]] = {}
    raw = tp.raw
    get_ang = pypdfium2.raw.FPDFText_GetCharAngle
    struck, clipped = 0, 0
    last_ortho: int | None = None
    for ch, raw_box, cur_idx in unicode_chars:
        mx, my = (raw_box[0] + raw_box[2]) * 0.5, (raw_box[1] + raw_box[3]) * 0.5
        if mx < cx0 - 0.5 or mx > cx1 + 0.5 or my < cy0 - 0.5 or my > cy1 + 0.5:
            clipped += not ch.isspace()
            continue
        if strikes and any(
            x0 <= mx <= x1 and y0 <= my <= y1 for x0, y0, x1, y1 in strikes
        ):
            struck += not ch.isspace()
            continue
        if ortho_angles:
            if ch.isspace():
                if last_ortho is not None:
                    o_rot = (360 - last_ortho) % 360
                    ortho_by_ang.setdefault(last_ortho, []).append(
                        (ch, _rotate_box_upright(raw_box, o_rot))
                    )
                    if ch in ("\r", "\n"):
                        last_ortho = None
                    continue
            else:
                card = _snap_cardinal_angle(float(get_ang(raw, cur_idx)))
                if card in ortho_angles:
                    last_ortho = card
                    o_rot = (360 - card) % 360
                    ortho_by_ang.setdefault(card, []).append(
                        (ch, _rotate_box_upright(raw_box, o_rot))
                    )
                    continue
                last_ortho = None
        kept.append((ch, _rotate_box_upright(raw_box, rotation)))
    return (
        _assemble_char_frags(kept),
        _assemble_ortho_lines(ortho_by_ang),
        struck,
        clipped,
    )


_PDF_BAD_GLYPH_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ue000-\uf8ff]")
_PDF_PUA_BULLETS = {
    "\uf0b7": "\u2022",
    "\uf0a7": "\u2022",
    "\uf076": "\u2022",
    "\uf0d8": "\u2022",
    "\uf0fc": "\u2713",
}


def _clean_pdf_glyphs(text: str) -> str:
    if _PDF_BAD_GLYPH_RE.search(text) is None:
        return text
    return _PDF_BAD_GLYPH_RE.sub(lambda m: _PDF_PUA_BULLETS.get(m.group(0), ""), text)


def _is_pdf_superscript_digit(prev_ch: str, ch: str, ub1: _Box, ub2: _Box) -> bool:
    if not (ch.isdigit() and (prev_ch.isdigit() or prev_ch in ("%", ")"))):
        return False
    ph = ub1[3] - ub1[1]
    h = ub2[3] - ub2[1]
    return (
        ph > 2.0
        and 0.3 < h < 0.66 * ph
        and ub2[1] > ub1[1] + 0.36 * ph
        and ub2[3] > ub1[3] + 0.02 * ph
        and -0.2 * ph <= (ub2[0] - ub1[2]) <= 0.8 * ph
    )


def _norm_frag_text(raw: str) -> str:
    return " ".join(_clean_pdf_glyphs(raw.replace("\ufffe", "-")).split())


def _char_breaks_frag(prev_b: _Box, box: _Box, b: _Box) -> bool:
    same_lig = all(abs(b[k] - prev_b[k]) <= 0.1 for k in range(4))
    if same_lig:
        return False
    if _wide_raw_gap(prev_b, b) or (b[0] - prev_b[2]) < -4.0:
        return True
    ref_h = max(b[3] - b[1], box[3] - box[1], 0.0)
    same_y = (
        (b[1] >= box[1] - 2.5 and b[3] <= box[3] + 2.5)
        or abs((b[1] + b[3] - box[1] - box[3]) * 0.5) <= max(4.0, ref_h * 0.45)
        or abs(b[1] - box[1]) <= max(2.5, ref_h * 0.30)
    )
    return not same_y


@dataclass(slots=True)
class _CharFragAcc:
    frags: list[_TextFrag] = field(default_factory=list)
    cur_text: list[str] = field(default_factory=list)
    sub_text: list[str] = field(default_factory=list)
    cur_subs: list[tuple[str, float, float]] = field(default_factory=list)
    box: _Box | None = None
    sub_box: _Box | None = None

    def flush_sub(self) -> None:
        if self.sub_box is not None and (st := _norm_frag_text("".join(self.sub_text))):
            self.cur_subs.append((st, self.sub_box[0], self.sub_box[2]))
        self.sub_text.clear()
        self.sub_box = None

    def flush(self) -> None:
        if self.cur_subs:
            self.flush_sub()
        if self.box is not None and (txt := _norm_frag_text("".join(self.cur_text))):
            self.frags.append(_TextFrag(txt, *self.box, tuple(self.cur_subs)))
        self.cur_text.clear()
        self.sub_text.clear()
        self.cur_subs.clear()
        self.box = None
        self.sub_box = None

    def push_char(self, ch: str, b: _Box) -> None:
        self.box = b if self.box is None else _merge_boxes(self.box, b)
        self.sub_box = b if self.sub_box is None else _merge_boxes(self.sub_box, b)
        self.cur_text.append(ch)
        self.sub_text.append(ch)

    def push_space(self) -> None:
        self.cur_text.append(" ")
        self.sub_text.append(" ")


def _assemble_char_frags(chars: list[tuple[str, _Box]]) -> list[_TextFrag]:
    acc = _CharFragAcc()
    prev_b: _Box | None = None
    prev_ch = ""
    pending_space = False
    for ch, b in chars:
        if ch in ("\r", "\n"):
            acc.flush()
            prev_b, prev_ch, pending_space = None, "", False
            continue
        if ch.isspace():
            pending_space = pending_space or (acc.box is not None)
            continue
        if acc.box is not None and prev_b is not None:
            if _char_breaks_frag(prev_b, acc.box, b):
                acc.flush()
                pending_space = False
            elif pending_space:
                if _is_sub_frag_gap(prev_ch, ch, prev_b, b):
                    acc.flush_sub()
                acc.push_space()
                pending_space = False
            elif _is_pdf_superscript_digit(prev_ch, ch, prev_b, b):
                acc.push_space()
        acc.push_char(ch, b)
        prev_b, prev_ch = b, ch
    acc.flush()
    return acc.frags


def _separate_line_sup_digits(
    read_box: Callable[[int], _Box],
    segment: str,
    seg_off: int,
    rot: int,
) -> str:
    if len(segment) < 2:
        return segment
    out: list[str] = [segment[0]]
    for idx in range(1, len(segment)):
        ch = segment[idx]
        prev_ch = segment[idx - 1]
        if ch.isdigit() and (prev_ch.isdigit() or prev_ch in ("%", ")")):
            ub1 = _rotate_box_upright(read_box(seg_off + idx - 1), rot)
            ub2 = _rotate_box_upright(read_box(seg_off + idx), rot)
            if _is_pdf_superscript_digit(prev_ch, ch, ub1, ub2):
                out.append(" ")
        out.append(ch)
    return "".join(out)


def _append_frag(
    frags: list[_TextFrag],
    raw: str,
    span_box: _Box,
    rot: int,
    sub_frags: tuple[tuple[str, float, float], ...] = (),
) -> None:
    if txt := _norm_frag_text(raw):
        frags.append(_TextFrag(txt, *_rotate_box_upright(span_box, rot), sub_frags))


def _flush_sub_seg(
    subs: list[tuple[str, float, float]],
    raw: str,
    box_a: _Box,
    box_b: _Box,
    rot: int,
) -> None:
    if txt := _norm_frag_text(raw):
        ub = _rotate_box_upright(_merge_boxes(box_a, box_b), rot)
        subs.append((txt, ub[0], ub[2]))


def _extract_line_row(
    read_box: Callable[[int], _Box], raw_line: str, base_off: int, rot: int
) -> list[_TextFrag]:
    line = raw_line[:-1] if raw_line.endswith("\r") else raw_line
    stripped = line.strip()
    if not stripped:
        return []
    s = len(line) - len(line.lstrip())
    e = s + len(stripped)
    frags: list[_TextFrag] = []
    cstart, pos, rbox = s, s, read_box(base_off + s)
    sub_start, sub_rbox = s, rbox
    cur_subs: list[tuple[str, float, float]] = []
    while (sp := line.find(" ", pos, e)) >= 0:
        nxt = sp + 1
        while nxt < e and line[nxt] == " ":
            nxt += 1
        if nxt >= e:
            break
        if sp - 1 >= cstart:
            b1, b2 = read_box(base_off + sp - 1), read_box(base_off + nxt)
            ub1, ub2 = _rotate_box_upright(b1, rot), _rotate_box_upright(b2, rot)
            if _wide_raw_gap(b1, b2) or (
                _axis_y_jump(b1, b2) and _axis_y_jump(ub1, ub2)
            ):
                if cur_subs:
                    _flush_sub_seg(
                        cur_subs,
                        _separate_line_sup_digits(
                            read_box, line[sub_start:sp], base_off + sub_start, rot
                        ),
                        sub_rbox,
                        b1,
                        rot,
                    )
                _append_frag(
                    frags,
                    _separate_line_sup_digits(
                        read_box, line[cstart:sp], base_off + cstart, rot
                    ),
                    _merge_boxes(rbox, b1),
                    rot,
                    tuple(cur_subs),
                )
                cur_subs = []
                cstart, rbox = nxt, b2
                sub_start, sub_rbox = nxt, b2
            else:
                if _is_sub_frag_gap(line[sp - 1], line[nxt], ub1, ub2):
                    _flush_sub_seg(
                        cur_subs,
                        _separate_line_sup_digits(
                            read_box, line[sub_start:sp], base_off + sub_start, rot
                        ),
                        sub_rbox,
                        b1,
                        rot,
                    )
                    sub_start, sub_rbox = nxt, b2
                rbox = _merge_boxes(rbox, b2)
        pos = nxt
    end_box = read_box(base_off + e - 1)
    if cur_subs:
        _flush_sub_seg(
            cur_subs,
            _separate_line_sup_digits(
                read_box, line[sub_start:e], base_off + sub_start, rot
            ),
            sub_rbox,
            end_box,
            rot,
        )
    _append_frag(
        frags,
        _separate_line_sup_digits(read_box, line[cstart:e], base_off + cstart, rot),
        _merge_boxes(rbox, end_box),
        rot,
        tuple(cur_subs),
    )
    frags.sort(key=lambda f: f.x0)
    return frags


def _extract_clipped_or_struck_rows(
    tp: pypdfium2.PdfTextPage,
    pno: int,
    scan: _PdfScanState,
    angle_cfg: tuple[int, frozenset[int]],
    *,
    has_crop_diff: bool,
) -> tuple[list[list[_TextFrag]], list[str], int]:
    rot, ortho_angles = angle_cfg
    cbox = scan.cropboxes_by_page.get(pno, (0.0, 0.0, 612.0, 792.0))
    mbox = scan.mediaboxes_by_page.get(pno, cbox)
    strikes = scan.strikeouts_by_page.get(pno, [])
    frags, ortho_lines, struck, clipped = _chars_to_frags(
        tp, cbox, strikes, rot, ortho_angles=ortho_angles
    )
    loc = f"page:{pno}"
    if struck > 0 or strikes:
        _add_gap(
            scan,
            "strikeout_annotation",
            "Text under /StrikeOut excluded",
            location=loc,
            count=struck or len(strikes),
        )
        _record_raw_gap_bbox(scan, "strikeout_annotation", loc, _union_bounds(strikes))
    if has_crop_diff or (cbox != mbox and clipped > 0):
        _add_gap(
            scan,
            "cropbox_clipping",
            "Characters outside /CropBox excluded",
            location=loc,
            count=clipped or None,
        )
    total_chars = sum(len(f.text) for f in frags) + sum(len(ln) for ln in ortho_lines)
    return _group_rows(frags), ortho_lines, total_chars


def _extract_page_rows(
    page: pypdfium2.PdfPage, pno: int, scan: _PdfScanState
) -> tuple[list[list[_TextFrag]], list[str], int, int]:
    page_rot = int(page.get_rotation()) % 360
    cbox = scan.cropboxes_by_page.get(pno, (0.0, 0.0, 612.0, 792.0))
    mbox = scan.mediaboxes_by_page.get(pno, cbox)
    tp = page.get_textpage()
    try:
        n_chars = int(tp.count_chars())
        if n_chars == 0:
            return [], [], 0, page_rot
        dom_ang, rot, has_ortho = _detect_page_angles(tp, n_chars, page_rot)
        ortho_angles = (
            frozenset({(dom_ang + 90) % 360, (dom_ang + 270) % 360})
            if has_ortho
            else frozenset()
        )
        raw_str = str(tp.get_text_range(0, n_chars) or "")
        enc_reason = _detect_broken_text_encoding(
            raw_str, has_unmapped_font=(pno in scan.unmapped_font_pages)
        )
        if enc_reason is not None:
            _add_gap(scan, "broken_text_encoding", enc_reason, location=f"page:{pno}")
        has_crop = False
        if cbox != mbox:
            bounded = str(
                tp.get_text_bounded(
                    cbox[0] - 0.5, cbox[1] - 0.5, cbox[2] + 0.5, cbox[3] + 0.5
                )
                or ""
            )
            has_crop = len("".join(bounded.split())) < len("".join(raw_str.split()))
        if scan.strikeouts_by_page.get(pno) or has_crop:
            rows, ortho_lines, total_chars = _extract_clipped_or_struck_rows(
                tp,
                pno,
                scan,
                (rot, ortho_angles),
                has_crop_diff=has_crop,
            )
            return rows, ortho_lines, total_chars, rot
        if len(raw_str) != n_chars or has_ortho:
            frags, ortho_lines, _, _ = _chars_to_frags(
                tp, cbox, [], rot, ortho_angles=ortho_angles
            )
            total_chars = sum(len(f.text) for f in frags) + sum(
                len(ln) for ln in ortho_lines
            )
            return _group_rows(frags), ortho_lines, total_chars, rot
        read_box = _make_charbox_reader(tp)
        rows = []
        offset = 0
        for chunk in raw_str.split("\n"):
            if row := _extract_line_row(read_box, chunk, offset, rot):
                rows.append(row)
            offset += len(chunk) + 1
        rows = _filter_offpage_rows(rows, cbox, rot)
        flat = [f for r in rows for f in r]
        rows = _group_rows(flat)
        return rows, [], sum(len(f.text) for r in rows for f in r), rot
    finally:
        tp.close()


def _clip_page_rules(rules: _PageRules, x_lo: float, x_hi: float) -> _PageRules:
    if not rules.hlines and not rules.vlines:
        return rules
    hlines = tuple(
        (y, max(x0, x_lo), min(x1, x_hi))
        for y, x0, x1 in rules.hlines
        if x1 > x_lo + 4.0 and x0 < x_hi - 4.0
    )
    vlines = tuple(
        (x, y0, y1) for x, y0, y1 in rules.vlines if x_lo - 2.0 <= x <= x_hi + 2.0
    )
    return _PageRules(hlines=hlines, vlines=vlines)


def _layout_panel_rows(
    rows: list[list[_TextFrag]],
    pno: int,
    *,
    ucbox: _Box,
    panel_x: tuple[float, float],
    rules: _PageRules,
) -> tuple[list[list[str]], list[_TableCandidate], list[str]]:
    px0, px1 = panel_x
    rows = _split_prose_column_bands(rows)
    rows = _merge_unaligned_prose_gaps(rows)
    rows, margin_tags = _isolate_right_margin_tags(
        rows, page_width=px1 - px0, page_x0=px0
    )
    rows = _coalesce_wrapped_kv_rows(rows)
    rows = _merge_list_markers(rows)
    lines_cells, raw_boxes = _reconstruct_tables_with_boxes(
        rows, rules, page_width=px1 - px0
    )
    line_boxes: list[PdfBox | None] = [
        _to_upright_page_box(b, ucbox) if b is not None else None for b in raw_boxes
    ]
    return lines_cells, _extract_page_tables(lines_cells, line_boxes, pno), margin_tags


def _split_rows_at_fold(
    rows: list[list[_TextFrag]], fold_x: float, mid_y: float
) -> tuple[
    list[list[_TextFrag]],
    list[list[_TextFrag]],
    list[list[_TextFrag]],
    list[list[_TextFrag]],
]:
    left_rows: list[list[_TextFrag]] = []
    right_rows: list[list[_TextFrag]] = []
    top_span: list[list[_TextFrag]] = []
    bot_span: list[list[_TextFrag]] = []
    for r in rows:
        if any(f.x0 < fold_x < f.x1 for f in r):
            (top_span if r[0].y0 >= mid_y else bot_span).append(r)
            continue
        if lf := [f for f in r if (f.x0 + f.x1) * 0.5 <= fold_x]:
            left_rows.append(lf)
        if rf := [f for f in r if (f.x0 + f.x1) * 0.5 > fold_x]:
            right_rows.append(rf)
    return top_span, left_rows, right_rows, bot_span


def _layout_two_page_spread(
    rows: list[list[_TextFrag]],
    pno: int,
    fold_x: float,
    ucbox: _Box,
    eff_rules: _PageRules,
) -> tuple[list[list[str]], list[_TableCandidate], list[str]]:
    return _layout_spread_recursive(
        rows, pno, fold_x, (ucbox, (ucbox[0], ucbox[2]), eff_rules), 0
    )


def _layout_spread_recursive(
    rows: list[list[_TextFrag]],
    pno: int,
    fold_x: float,
    geo: tuple[_Box, tuple[float, float], _PageRules],
    depth: int,
) -> tuple[list[list[str]], list[_TableCandidate], list[str]]:
    ucbox, (p_lo, p_hi), eff_rules = geo
    all_frags = [f for r in rows for f in r]
    mid_y = (
        (min(f.y0 for f in all_frags) + max(f.y1 for f in all_frags)) * 0.5
        if all_frags
        else (ucbox[1] + ucbox[3]) * 0.5
    )
    top_span, left_rows, right_rows, bot_span = _split_rows_at_fold(rows, fold_x, mid_y)
    lines_cells = [[" ".join(f.text for f in r)] for r in top_span]
    tables: list[_TableCandidate] = []
    margin_tags: list[str] = []
    has_left = bool(left_rows)
    has_right = bool(right_rows)
    for is_left, p_rows, px0, px1 in (
        (True, left_rows, p_lo, fold_x),
        (False, right_rows, fold_x, p_hi),
    ):
        if not p_rows:
            continue
        p_rules = _clip_page_rules(eff_rules, px0, px1)
        sub_fold = (
            _detect_subpanel_fold(
                p_rows,
                page_x0=px0,
                page_width=px1 - px0,
                page_y_span=(ucbox[1], ucbox[3]),
                hlines=p_rules.hlines,
            )
            if depth < 3 and (px1 - px0) >= 460.0
            else None
        )
        if sub_fold is not None:
            p_lines, p_tbls, p_tags = _layout_spread_recursive(
                p_rows, pno, sub_fold, (ucbox, (px0, px1), p_rules), depth + 1
            )
        else:
            p_lines, p_tbls, p_tags = _layout_panel_rows(
                p_rows, pno, ucbox=ucbox, panel_x=(px0, px1), rules=p_rules
            )
        if is_left and has_right:
            p_tbls = [
                _TableCandidate(
                    page_number=t.page_number,
                    at_top=t.at_top,
                    at_bottom=False,
                    rows=t.rows,
                    unit_qualifiers=t.unit_qualifiers,
                    bbox=t.bbox,
                )
                for t in p_tbls
            ]
        elif not is_left and has_left:
            p_tbls = [
                _TableCandidate(
                    page_number=t.page_number,
                    at_top=False,
                    at_bottom=t.at_bottom,
                    rows=t.rows,
                    unit_qualifiers=t.unit_qualifiers,
                    bbox=t.bbox,
                )
                for t in p_tbls
            ]
        lines_cells.extend(p_lines)
        tables.extend(p_tbls)
        margin_tags.extend(p_tags)
    lines_cells.extend([" ".join(f.text for f in r)] for r in bot_span)
    return lines_cells, tables, margin_tags


def _layout_page_lines(
    rows: list[list[_TextFrag]],
    pno: int,
    *,
    ortho_lines: list[str] | None = None,
    ucbox: _Box = (0.0, 0.0, 0.0, 0.0),
    rules: _PageRules | None = None,
) -> tuple[list[list[str]], list[_TableCandidate], str]:
    if not rows and not ortho_lines:
        return [], [], ""
    page_x0, page_width = ucbox[0], ucbox[2] - ucbox[0]
    eff_rules = rules if rules is not None else _PageRules()
    lines_cells: list[list[str]] = []
    tables: list[_TableCandidate] = []
    margin_tags: list[str] = []
    if rows:
        rows = _merge_tight_inline_frags(rows)
        fold_x = _detect_two_page_fold(
            rows,
            page_x0=page_x0,
            page_width=page_width,
            page_height=ucbox[3] - ucbox[1],
            hlines=eff_rules.hlines,
        )
        if fold_x is not None:
            lines_cells, tables, margin_tags = _layout_two_page_spread(
                rows, pno, fold_x, ucbox, eff_rules
            )
        else:
            lines_cells, tables, margin_tags = _layout_panel_rows(
                rows,
                pno,
                ucbox=ucbox,
                panel_x=(ucbox[0], ucbox[2]),
                rules=eff_rules,
            )
    lines_cells.extend([tag] for tag in margin_tags)
    if ortho_lines:
        lines_cells.extend([ln] for ln in ortho_lines)
    return (
        lines_cells,
        tables,
        "\n".join("\t".join(c) for c in lines_cells),
    )


_COMPARATIVE_YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")


def _extract_unit_qualifiers(context_lines: list[str]) -> tuple[str, ...]:
    pat = r"\(([^)]{1,32})\)|\b(tCO2e|ktCO2e|MtCO2e|GBP\s*m|EUR\s*m|USD\s*m?)\b"
    found: list[str] = []
    for ln in context_lines[-3:]:
        for m in re.finditer(pat, ln):
            if (
                (tok := (m.group(1) or m.group(2) or "").strip())
                and ":" not in tok
                and not _COMPARATIVE_YEAR_RE.search(tok)
                and _UNIT_QUALIFIER_RE.search(tok)
                and tok not in found
            ):
                found.append(tok)
    return tuple(found)


_PAGE_NUM_CELL_RE = re.compile(
    r"^(?:page\s+\d{1,4}|(?!19\d{2}$|20\d{2}$)\d{1,4})$",
    re.IGNORECASE,
)


def _is_running_footer_row(row: tuple[str, ...]) -> bool:
    non_empty = [c.strip() for c in row if c.strip()]
    if not (2 <= len(non_empty) <= 6):
        return False
    first_num = bool(_PAGE_NUM_CELL_RE.match(non_empty[0]))
    last_num = bool(_PAGE_NUM_CELL_RE.match(non_empty[-1]))
    if first_num == last_num:
        return False
    others = non_empty[1:] if first_num else non_empty[:-1]
    return all(
        not _PAGE_NUM_CELL_RE.match(c) and not _pdf_tables.is_numeric_cell(c)
        for c in others
    )


def _boxes_vgap(upper: _Box | None, lower: _Box | None) -> float:
    if upper is None or lower is None:
        return 0.0
    return max(0.0, lower[1] - upper[3], upper[1] - lower[3])


_EXPLICIT_PAGE_RE = re.compile(r"^page\s+\d{1,4}$", re.IGNORECASE)


def _is_peelable_edge_row(
    row: tuple[str, ...],
    row_box: _Box | None,
    nbr_box: _Box | None,
    *,
    is_top: bool,
) -> bool:
    if not _is_running_footer_row(row):
        return False
    non_empty = [c.strip() for c in row if c.strip()]
    if _EXPLICIT_PAGE_RE.match(non_empty[0]) or _EXPLICIT_PAGE_RE.match(non_empty[-1]):
        return True
    if nbr_box is None:
        return not is_top
    return _boxes_vgap(row_box, nbr_box) > 24.0


def _peel_edge_chrome(
    tbl_rows: list[tuple[str, ...]],
    tbl_boxes: list[_Box | None],
    *,
    at_top: bool,
    at_bottom: bool,
) -> tuple[list[tuple[str, ...]], list[_Box], bool, bool]:
    rows_out = list(tbl_rows)
    boxes_out = list(tbl_boxes)
    eff_top, eff_bottom = at_top, at_bottom
    if (
        at_top
        and rows_out
        and _is_peelable_edge_row(
            rows_out[0],
            boxes_out[0],
            boxes_out[1] if len(boxes_out) > 1 else None,
            is_top=True,
        )
    ):
        top_gap = _boxes_vgap(boxes_out[0], boxes_out[1]) if len(boxes_out) > 1 else 0.0
        rows_out.pop(0)
        boxes_out.pop(0)
        if top_gap > 80.0:
            eff_top = False
    if (
        at_bottom
        and rows_out
        and not (eff_top and len(rows_out) == 1)
        and _is_peelable_edge_row(
            rows_out[-1],
            boxes_out[-1],
            boxes_out[-2] if len(boxes_out) > 1 else None,
            is_top=False,
        )
    ):
        bot_gap = (
            _boxes_vgap(boxes_out[-2], boxes_out[-1]) if len(boxes_out) > 1 else 0.0
        )
        rows_out.pop()
        boxes_out.pop()
        if bot_gap > 80.0:
            eff_bottom = False
    return rows_out, [b for b in boxes_out if b is not None], eff_top, eff_bottom


def _starts_distinct_table_width(
    tbl_rows: list[tuple[str, ...]],
    lines_cells: list[list[str]],
    idx: int,
    *,
    uniform_width: bool,
) -> bool:
    if not uniform_width or len(tbl_rows) < 3:
        return False
    w2 = len(lines_cells[idx])
    if abs(w2 - len(tbl_rows[0])) < 2:
        return False
    return idx + 2 < len(lines_cells) and all(
        len(lines_cells[j]) == w2 for j in range(idx, idx + 3)
    )


def _extract_page_tables(
    lines_cells: list[list[str]],
    line_boxes: list[PdfBox | None],
    pno: int,
) -> list[_TableCandidate]:
    tables: list[_TableCandidate] = []
    idx, preceding_plain = 0, []
    n_lines = len(lines_cells)
    while idx < n_lines:
        row = lines_cells[idx]
        if len(row) < 2:
            preceding_plain.append(row[0])
            idx += 1
            continue
        start = idx
        tbl_rows: list[tuple[str, ...]] = []
        raw_boxes: list[_Box | None] = []
        uniform_width = True
        while idx < n_lines and len(lines_cells[idx]) >= 2:
            if _starts_distinct_table_width(
                tbl_rows, lines_cells, idx, uniform_width=uniform_width
            ):
                break
            cur_t = tuple(lines_cells[idx])
            if tbl_rows and len(cur_t) != len(tbl_rows[0]):
                uniform_width = False
            tbl_rows.append(cur_t)
            raw_boxes.append(line_boxes[idx])
            idx += 1
        peeled_rows, peeled_boxes, at_top, at_bottom = _peel_edge_chrome(
            tbl_rows, raw_boxes, at_top=(start == 0), at_bottom=(idx == n_lines)
        )
        if not peeled_rows:
            continue
        if len(peeled_rows) >= 2 or (start <= 1 and pno > 1) or at_bottom:
            quals = _extract_unit_qualifiers(preceding_plain)
            tables.append(
                _TableCandidate(
                    pno,
                    at_top,
                    at_bottom,
                    peeled_rows,
                    quals,
                    _union_bounds(peeled_boxes),
                )
            )
    return tables


def _merge_cross_page_tables(candidates: list[_TableCandidate]) -> tuple[PdfTable, ...]:
    accs: list[_TableAcc] = []
    for c in candidates:
        if (
            accs
            and c.at_top
            and accs[-1].at_bottom
            and accs[-1].pages[-1] == c.page_number - 1
            and abs(len(accs[-1].rows[-1]) - len(c.rows[0])) <= 1
        ):
            cur = accs[-1]
            if c.page_number not in cur.pages:
                cur.pages.append(c.page_number)
            cur.rows.extend(c.rows)
            cur.qualifiers.extend(
                q for q in c.unit_qualifiers if q not in cur.qualifiers
            )
            cur.at_bottom = c.at_bottom
            continue
        tid = f"tbl-{len(accs) + 1}"
        accs.append(
            _TableAcc(
                tid,
                [c.page_number],
                list(c.rows),
                list(c.unit_qualifiers),
                c.at_bottom,
                c.bbox,
            )
        )
    out: list[PdfTable] = []
    for a in accs:
        if len(a.rows) < 2:
            continue
        max_w = max(len(r) for r in a.rows)
        norm_rows = tuple(
            r if len(r) == max_w else (*r, *("" for _ in range(max_w - len(r))))
            for r in a.rows
        )
        out.append(
            PdfTable(
                f"tbl-{len(out) + 1}",
                tuple(a.pages),
                norm_rows,
                tuple(a.qualifiers),
                a.bbox,
            )
        )
    return tuple(out)


def _attach_split_continuation_rows(
    all_pages_lines: dict[int, list[list[str]]],
    candidates: list[_TableCandidate],
) -> None:
    for cur, nxt in itertools.pairwise(candidates):
        if not cur.at_bottom or nxt.page_number != cur.page_number + 1:
            continue
        pl = all_pages_lines.get(nxt.page_number, [])
        if (
            len(pl) >= 2
            and len(pl[0]) == 1
            and not nxt.at_top
            and len(cur.rows[-1]) == len(nxt.rows[0])
            and pl[1] in [list(r) for r in nxt.rows]
        ):
            cur.rows.append(
                (*("" for _ in range(max(len(cur.rows[-1]) - 1, 1))), pl[0][0])
            )
            nxt.at_top = True


def _build_pdf_metadata(reader: pypdf.PdfReader, *, owner_perms: bool) -> PdfMetadata:
    try:
        raw_info = reader.metadata
    except _PYPDF_READ_ERRORS:
        raw_info = None
    fields: dict[str, str] = {}
    extras: list[tuple[str, str]] = []
    for k, v in raw_info.items() if raw_info is not None else ():
        key, val = str(k).lstrip("/"), " ".join(str(v).split())
        if not val:
            continue
        if (low := key.lower()) in ("title", "author", "subject"):
            fields[low] = val
        else:
            extras.append((key, val))
    t, a, s = fields.get("title"), fields.get("author"), fields.get("subject")
    notices = ("owner_permissions_notice",) if owner_perms else ()
    return PdfMetadata(
        PdfDeclaredMetadata(t, a, s, tuple(extras)), owner_perms, notices
    )


def _append_row_segments(segments: list[tuple[str, bool]], row: list[str]) -> None:
    for c_idx, cell in enumerate(row):
        if c_idx > 0:
            segments.append(("\t", True))
        if cell:
            segments.append((cell, False))


def _project_document_text(
    pages: list[PageRecord],
    page_lines: dict[int, list[list[str]]],
    opts: PdfOptions,
) -> tuple[list[tuple[str, bool]], str, str | None]:
    segments: list[tuple[str, bool]] = []
    struct_lines: list[str] = []
    md_lines: list[str] | None = [] if opts.include_markdown else None
    for pg in pages:
        rows = page_lines.get(pg.page_number, [])
        if not rows:
            continue
        if segments:
            segments.append(("\n", True))
        segments.append((f"[Page {pg.page_number}]\n", True))
        struct_lines.append(f"[Page {pg.page_number}]")
        if md_lines is not None:
            md_lines.append(f"## Page {pg.page_number}")
        for r_idx, row in enumerate(rows):
            if r_idx > 0:
                segments.append(("\n", True))
            _append_row_segments(segments, row)
            joined = " | ".join(row) if len(row) >= 2 else row[0]
            struct_lines.append(joined)
            if md_lines is not None:
                md_lines.append(f"| {joined} |" if len(row) >= 2 else joined)
    return (
        segments,
        "\n".join(struct_lines),
        "\n\n".join(md_lines) if md_lines is not None else None,
    )


def _non_repeating_digital_chars(
    pages: list[PageRecord], page_lines: dict[int, list[list[str]]]
) -> int:
    if len(pages) < 3:
        return sum(pg.digital_char_count for pg in pages)
    line_pages: Counter[str] = Counter()
    for rows in page_lines.values():
        line_pages.update({" ".join(row) for row in rows if row})
    repeated = {ln for ln, cnt in line_pages.items() if cnt >= 3}
    return sum(
        len(" ".join(row))
        for pg in pages
        for row in page_lines.get(pg.page_number, [])
        if row and " ".join(row) not in repeated
    )


def _finalize_outcome(
    pages: list[PageRecord],
    page_lines: dict[int, list[list[str]]],
    scan: _PdfScanState,
    opts: PdfOptions,
) -> Literal["usable", "partial", "needs_ocr"] | PdfFailure:
    if (
        all(pg.is_image_dominated for pg in pages)
        and _non_repeating_digital_chars(pages, page_lines) < len(pages) * 100
    ):
        if opts.escalation_policy == "fail_on_unusable":
            return PdfFailure(
                "raster_dominated", "PDF consists primarily of raster page images"
            )
        msg = "Negligible digital text relative to raster coverage"
        for pg in pages:
            _add_gap(scan, "image_dominated", msg, location=f"page:{pg.page_number}")
        return "needs_ocr"
    if sum(pg.digital_char_count for pg in pages) == 0:
        if opts.allow_empty_static:
            return "partial" if scan.gaps else "usable"
        if opts.escalation_policy == "fail_on_unusable":
            return PdfFailure("empty_static", "PDF produced no extractable text")
        _add_gap(scan, "empty_static", "PDF produced no extractable text")
        return "partial"
    return "partial" if scan.gaps else "usable"


def _is_vector_or_raster_scan_page(
    page: pypdf.PageObject, pno: int, scan: _PdfScanState, opts: PdfOptions
) -> bool:
    if scan.raster_ratio_by_page.get(pno, 0.0) > 0.0:
        return True
    try:
        cbytes = _page_contents_bytes(page, opts.max_decoded_stream_bytes)
    except (*_PYPDF_READ_ERRORS, zlib.error):
        return False
    return len(cbytes) >= 1024 and b"BT" not in cbytes


def _rows_bbox(rows: list[list[_TextFrag]]) -> _Box | None:
    rects = [(f.x0, f.y0, f.x1, f.y1) for r in rows for f in r]
    return _union_bounds(rects)


def _extract_all_pages(
    raw: bytes,
    reader: pypdf.PdfReader,
    opts: PdfOptions,
    scan: _PdfScanState,
    selected_pages: tuple[int, ...],
) -> (
    tuple[list[PageRecord], dict[int, list[list[str]]], list[_TableCandidate]]
    | PdfFailure
):
    try:
        pdfium_doc = pypdfium2.PdfDocument(
            raw, password="" if scan.owner_permissions else None, autoclose=True
        )
    except _PDFIUM_ERRORS as exc:
        return PdfFailure(
            "corrupt_or_empty_document", "PDFium failed to open document", str(exc)
        )

    pages: list[PageRecord] = []
    page_lines: dict[int, list[list[str]]] = {}
    table_cands: list[_TableCandidate] = []
    try:
        for pno in selected_pages:
            idx = pno - 1
            pg = pdfium_doc[idx]
            cbox = scan.cropboxes_by_page.get(pno, (0.0, 0.0, 612.0, 792.0))
            try:
                rows, ortho_lines, char_cnt, eff_rot = _extract_page_rows(pg, pno, scan)
                page_rules = _extract_page_rules(pg, eff_rot) if rows else _PageRules()
            finally:
                pg.close()
            is_dom = scan.image_dom_by_page.get(pno, False)
            if (
                char_cnt == 0
                and not is_dom
                and idx < len(reader.pages)
                and _is_vector_or_raster_scan_page(reader.pages[idx], pno, scan, opts)
            ):
                is_dom = scan.image_dom_by_page[pno] = True
                _add_gap(
                    scan,
                    "image_dominated",
                    "Page contains vector/raster scan graphics without text",
                    location=f"page:{pno}",
                )
                _record_raw_gap_bbox(scan, "image_dominated", f"page:{pno}", cbox)
            ucbox = _rotate_box_upright(cbox, eff_rot)
            _finalize_page_gap_boxes(scan, pno, eff_rot, ucbox, _rows_bbox(rows))
            lines_cells, cands, plain = _layout_page_lines(
                rows,
                pno,
                ortho_lines=ortho_lines,
                ucbox=ucbox,
                rules=page_rules,
            )
            page_lines[pno] = lines_cells
            table_cands.extend(cands)
            w_pt, h_pt = cbox[2] - cbox[0], cbox[3] - cbox[1]
            rr = scan.raster_ratio_by_page.get(pno, 0.0)
            pages.append(PageRecord(pno, w_pt, h_pt, cbox, rr, is_dom, char_cnt, plain))
    finally:
        pdfium_doc.close()
    return pages, page_lines, table_cands


def _load_validated_source(
    source: bytes | str | PathLike[str], options: PdfOptions | None
) -> tuple[PdfOptions, bytes, pypdf.PdfReader, bool, int] | PdfFailure:
    opts = options if options is not None else PdfOptions()
    try:
        with open_regular_source(source, max_input_bytes=opts.max_input_bytes) as f:
            raw = f.stream.read()
    except SecurityError as exc:
        return _map_security_error(exc.code, exc.reason, exc.detail)
    pre = _open_validated_pdf(raw, opts)
    return pre if isinstance(pre, PdfFailure) else (opts, raw, pre[0], pre[1], pre[2])


def extract_pdf(
    source: bytes | str | PathLike[str],
    *,
    options: PdfOptions | None = None,
) -> PdfDocument | PdfFailure:
    """Validate and extract digital PDF pages, tables, attachments, and coverage gaps."""
    requested = _validate_requested_pages(
        options.page_numbers if options is not None else None
    )
    loaded = _load_validated_source(source, options)
    if isinstance(loaded, PdfFailure):
        return loaded
    opts, raw, reader, owner_perms, decoded_bytes = loaded
    selected_pages = _resolve_selected_pages(requested, len(reader.pages))
    scan = _PdfScanState(
        decoded_stream_bytes=decoded_bytes,
        owner_permissions=owner_perms,
        attachments=_collect_attachments(reader, opts.max_decoded_stream_bytes),
    )
    for att, _ in scan.attachments:
        _add_gap(
            scan,
            "embedded_document_not_expanded",
            "Embedded PDF file descriptor detached",
            location=att.locator,
        )
    _scan_pdf_pages(reader, opts, scan, selected_pages)
    extracted = _extract_all_pages(raw, reader, opts, scan, selected_pages)
    if isinstance(extracted, PdfFailure):
        return extracted
    pages, page_lines, table_cands = extracted
    _attach_split_continuation_rows(page_lines, table_cands)
    tables = _merge_cross_page_tables(table_cands)
    outcome_or_err = _finalize_outcome(pages, page_lines, scan, opts)
    if isinstance(outcome_or_err, PdfFailure):
        return outcome_or_err
    segments, canonical, md_text = _project_document_text(pages, page_lines, opts)
    plain, spans = _build_spans(segments, opts.span_basis)
    atts = tuple(att for att, _ in scan.attachments)
    meta = _build_pdf_metadata(reader, owner_perms=owner_perms)
    outlines = _pdf_outlines.extract_outlines(
        reader,
        _pdf_outlines.OutlineLimits(opts.max_outline_entries, opts.max_outline_depth),
    )
    return PdfDocument(
        outcome_or_err,
        meta,
        tuple(pages),
        tables,
        plain,
        canonical,
        scan.decoded_stream_bytes,
        md_text,
        spans,
        atts,
        tuple(scan.gaps),
        outlines,
    )


def extract_attachment(
    source: bytes | str | PathLike[str],
    *,
    locator: str,
    expected_sha256: str | None = None,
    options: PdfOptions | None = None,
) -> bytes | PdfFailure:
    """Resolve and SHA-256-verify a named ``/EmbeddedFiles`` payload on Hop-2."""
    loaded = _load_validated_source(source, options)
    if isinstance(loaded, PdfFailure):
        return loaded
    opts, _, reader, _, _ = loaded
    for att, payload in _collect_attachments(reader, opts.max_decoded_stream_bytes):
        if att.locator != locator:
            continue
        if (
            expected_sha256 is not None
            and att.sha256.lower() != expected_sha256.lower()
        ):
            return PdfFailure(
                "sha256_mismatch", f"Attachment {locator!r} SHA-256 digest mismatch"
            )
        return payload
    return PdfFailure(
        "artifact_not_found", f"Embedded attachment {locator!r} was not found"
    )
