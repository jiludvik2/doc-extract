"""Independent standalone digital PDF extraction module."""

from __future__ import annotations

import ctypes
import hashlib
import io
import itertools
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
    tables as _pdf_tables,
    triage as _pdf_triage,
)
from doc_extract._security.error import SecurityError, SecurityErrorCode
from doc_extract._security.fs import open_regular_source

_PageRules = _pdf_tables.PageRules
_TextFrag = _pdf_layout.TextFrag
_axis_y_jump = _pdf_geom.axis_y_jump
_coalesce_wrapped_kv_rows = _pdf_layout.coalesce_wrapped_kv_rows
_detect_broken_text_encoding = _pdf_triage.detect_broken_text_encoding
_detect_page_angles = _pdf_geom.detect_page_angles
_extract_page_rules = _pdf_geom.extract_page_rules
_filter_offpage_rows = _pdf_geom.filter_offpage_rows
_group_rows = _pdf_layout.group_rows
_is_sub_frag_gap = _pdf_geom.is_sub_frag_gap
_isolate_right_margin_tags = _pdf_layout.isolate_right_margin_tags
_join_ortho_row = _pdf_geom.join_ortho_row
_merge_boxes = _pdf_layout.merge_boxes
_merge_list_markers = _pdf_layout.merge_list_markers
_merge_tight_inline_frags = _pdf_layout.merge_tight_inline_frags
_merge_unaligned_prose_gaps = _pdf_layout.merge_unaligned_prose_gaps
_page_has_unmapped_identity_font = _pdf_triage.page_has_unmapped_identity_font
_reconstruct_tables = _pdf_tables.reconstruct_tables
_rotate_box_upright = _pdf_geom.rotate_box_upright
_snap_cardinal_angle = _pdf_geom.snap_cardinal_angle
_split_prose_column_bands = _pdf_layout.split_prose_column_bands
_wide_raw_gap = _pdf_geom.wide_raw_gap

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

_AffineMatrix: TypeAlias = tuple[float, float, float, float, float, float]
_Box: TypeAlias = tuple[float, float, float, float]

_NON_IMAGE_FILTERS = frozenset(
    {
        "/FlateDecode",
        "/ASCIIHexDecode",
        "/ASCII85Decode",
        "/LZWDecode",
        "/RunLengthDecode",
    }
)
_IMAGE_EXTRA_FILTERS = frozenset(
    {"/DCTDecode", "/JPXDecode", "/JBIG2Decode", "/CCITTFaxDecode"}
)

_PYPDF_READ_ERRORS = (
    pypdf.errors.PyPdfError,
    NotImplementedError,
    ValueError,
    TypeError,
    KeyError,
    IndexError,
    EOFError,
    OverflowError,
    RecursionError,
    AttributeError,
)
_PDFIUM_ERRORS = (
    pypdfium2.PdfiumError,
    RuntimeError,
    ValueError,
    TypeError,
    IndexError,
    OSError,
)

_MATRIX_DO_RE = re.compile(
    rb"(?:[-+]?(?:\d+\.?\d*|\.\d+)\s+){6}cm\b|(/[^\s/\[\]()<>]+)\s+Do\b|\bq\b|\bQ\b"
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


@dataclass(slots=True)
class _TableCandidate:
    page_number: int
    at_top: bool
    at_bottom: bool
    rows: list[tuple[str, ...]]
    unit_qualifiers: tuple[str, ...]


@dataclass(slots=True)
class _TableAcc:
    table_id: str
    pages: list[int]
    rows: list[tuple[str, ...]]
    qualifiers: list[str]
    at_bottom: bool


@dataclass(slots=True)
class _ImagePlacement:
    asset_key: tuple[str, str]
    rect: _Box


@dataclass(slots=True)
class _FormScanBudget:
    max_bytes: int
    max_depth: int
    bytes_used: int = 0
    expansions: int = 0
    has_image_cache: dict[tuple[int, int], bool] = field(default_factory=dict)
    charged_forms: set[tuple[int, int]] = field(default_factory=set)


@dataclass(slots=True)
class _FormScanCtx:
    xobjs: pypdf.generic.DictionaryObject
    cropbox: _Box
    budget: _FormScanBudget
    placements: list[_ImagePlacement]
    depth: int = 0
    visiting: frozenset[tuple[int, int]] = frozenset()


@dataclass(slots=True)
class _PreflightState:
    decoded_bytes: int
    image_skipped_streams: dict[tuple[int, int], pypdf.generic.StreamObject]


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


def _resolve_indirect(obj: object) -> object:
    return obj.get_object() if isinstance(obj, pypdf.generic.IndirectObject) else obj


def _safe_resolve(obj: object) -> object | None:
    try:
        return _resolve_indirect(obj)
    except _PYPDF_READ_ERRORS:
        return None


def _to_float(obj: object) -> float:
    val = _resolve_indirect(obj)
    return float(val) if isinstance(val, (int, float, str)) else float(str(val))


def _budget_err(msg: str) -> PdfFailure:
    return PdfFailure("pdf_decoded_budget_exceeded", msg)


def _stream_filters(stream_obj: pypdf.generic.StreamObject) -> list[str]:
    flt = _resolve_indirect(stream_obj.get("/Filter"))
    if flt is None:
        return []
    if isinstance(flt, pypdf.generic.ArrayObject):
        return [str(_resolve_indirect(item)) for item in flt]
    return [str(flt)]


def _decode_flate_bounded(data: bytes, max_allowed: int) -> bytes | PdfFailure:
    dec = zlib.decompressobj()
    try:
        out = dec.decompress(data, max_length=max(max_allowed + 1, 1))
    except zlib.error:
        return (
            _budget_err("Corrupt compressed stream exceeds budget")
            if len(data) > max_allowed
            else data
        )
    if dec.unconsumed_tail or len(out) > max_allowed:
        return _budget_err("Decoded /FlateDecode stream exceeds byte budget")
    return out


def _decode_asciihex_bounded(data: bytes, max_allowed: int) -> bytes | PdfFailure:
    clean = re.sub(rb"\s+", b"", data.split(b">", 1)[0])
    if len(clean) > max_allowed * 2 + 1:
        return _budget_err("Decoded /ASCIIHexDecode stream exceeds byte budget")
    if len(clean) % 2 == 1:
        clean += b"0"
    try:
        out = bytes.fromhex(clean.decode("ascii"))
    except ValueError:
        return b""
    return (
        _budget_err("Decoded /ASCIIHexDecode stream exceeds budget")
        if len(out) > max_allowed
        else out
    )


def _append_a85_group(
    group: list[int], out: bytearray, max_allowed: int
) -> PdfFailure | None:
    if not group:
        return None
    orig_len = len(group)
    if orig_len == 1:
        return PdfFailure("corrupt_or_empty_document", "Truncated /ASCII85Decode tuple")
    while len(group) < 5:
        group.append(84)
    val = 0
    for digit in group:
        val = val * 85 + digit
    if val > 0xFFFFFFFF:
        return PdfFailure(
            "corrupt_or_empty_document",
            "Invalid /ASCII85Decode tuple exceeds 32-bit range",
        )
    chunk = val.to_bytes(4, "big", signed=False)[: orig_len - 1]
    if len(out) + len(chunk) > max_allowed:
        return _budget_err("Decoded /ASCII85Decode stream exceeds byte budget")
    out.extend(chunk)
    group.clear()
    return None


def _decode_ascii85_bounded(data: bytes, max_allowed: int) -> bytes | PdfFailure:
    body = data[2:] if data.startswith(b"<~") else data
    out = bytearray()
    group: list[int] = []
    idx = 0
    n = len(body)
    while idx < n:
        ch = body[idx]
        idx += 1
        if ch == 126 and idx < n and body[idx] == 62:
            break
        if ch in b" \t\r\n\f\x00":
            continue
        if ch == 122 and not group:
            if len(out) + 4 > max_allowed:
                return _budget_err("Decoded /ASCII85Decode stream exceeds byte budget")
            out.extend(b"\x00\x00\x00\x00")
        elif 33 <= ch <= 117:
            group.append(ch - 33)
            if (
                len(group) == 5
                and (err := _append_a85_group(group, out, max_allowed)) is not None
            ):
                return err
    if group and (err := _append_a85_group(group, out, max_allowed)) is not None:
        return err
    return bytes(out)


def _decode_rle_bounded(data: bytes, max_allowed: int) -> bytes | PdfFailure:
    out = bytearray()
    pos = 0
    n = len(data)
    while pos < n:
        hdr = data[pos]
        pos += 1
        if hdr == 128:
            break
        run = hdr + 1 if hdr < 128 else 257 - hdr
        if len(out) + run > max_allowed:
            return _budget_err("Decoded /RunLengthDecode stream exceeds byte budget")
        if hdr < 128:
            out.extend(data[pos : pos + run])
            pos += run
        elif pos < n:
            out.extend(bytes([data[pos]]) * run)
            pos += 1
    return bytes(out)


def _read_lzw_bits(data: bytes, bit_pos: int, width: int) -> tuple[int, int] | None:
    if bit_pos + width > len(data) * 8:
        return None
    val = 0
    for _ in range(width):
        val = (val << 1) | ((data[bit_pos >> 3] >> (7 - (bit_pos & 7))) & 1)
        bit_pos += 1
    return val, bit_pos


def _decode_lzw_bounded(data: bytes, max_allowed: int) -> bytes | PdfFailure:
    base = [bytes([i]) for i in range(256)] + [b"", b""]
    table = base.copy()
    width, prev, out, bit_pos = 9, None, bytearray(), 0
    while (nxt := _read_lzw_bits(data, bit_pos, width)) is not None:
        code, bit_pos = nxt
        if code == 256:
            table, width, prev = base.copy(), 9, None
            continue
        if code == 257:
            break
        entry = (
            table[code]
            if code < len(table)
            else (prev + prev[:1] if prev is not None and code == len(table) else b"")
        )
        if not entry:
            break
        if len(out) + len(entry) > max_allowed:
            return _budget_err("Decoded /LZWDecode stream exceeds byte budget")
        out.extend(entry)
        if prev is not None and len(table) < 4096:
            table.append(prev + entry[:1])
            if len(table) + 1 in (512, 1024, 2048):
                width += 1
        prev = entry
    return bytes(out)


_STREAM_DECODERS: dict[str, Callable[[bytes, int], bytes | PdfFailure]] = {
    "/FlateDecode": _decode_flate_bounded,
    "/ASCIIHexDecode": _decode_asciihex_bounded,
    "/ASCII85Decode": _decode_ascii85_bounded,
    "/RunLengthDecode": _decode_rle_bounded,
    "/LZWDecode": _decode_lzw_bounded,
}


def _run_filter_pipeline(
    cur: bytes, filters: list[str], max_allowed: int
) -> bytes | PdfFailure:
    for flt in filters:
        decoder = _STREAM_DECODERS.get(flt)
        if decoder is None:
            return PdfFailure("disallowed_pdf_filter", f"Disallowed filter: {flt}")
        step = decoder(cur, max_allowed)
        if isinstance(step, PdfFailure):
            return step
        cur = step
    return cur


def _decode_stream_bounded(
    stream_obj: pypdf.generic.StreamObject,
    filters: list[str],
    max_allowed: int,
) -> bytes | PdfFailure:
    raw_data = getattr(stream_obj, "_data", b"")
    if not isinstance(raw_data, bytes):
        return PdfFailure("corrupt_or_empty_document", "Invalid PDF stream buffer")
    if max_allowed < 0 or (not filters and len(raw_data) > max_allowed):
        return _budget_err("Decoded non-image PDF stream exceeds decoded byte budget")
    return (
        raw_data
        if not filters
        else _run_filter_pipeline(raw_data, filters, max_allowed)
    )


def _validate_single_stream(
    obj: pypdf.generic.StreamObject,
    remaining: int,
    opts: PdfOptions,
    *,
    force_non_image: bool = False,
) -> tuple[int, bool] | PdfFailure:
    flts = _stream_filters(obj)
    if len(flts) > opts.max_filter_chain_depth:
        return PdfFailure("disallowed_pdf_filter", "Filter chain exceeds maximum depth")
    obj_type = str(_resolve_indirect(obj.get("/Type")) or "")
    subtype = str(_resolve_indirect(obj.get("/Subtype")) or "")
    is_image_candidate = (
        not force_non_image
        and subtype == "/Image"
        and obj_type not in ("/ObjStm", "/XRef", "/EmbeddedFile")
    )
    allowed = (
        _NON_IMAGE_FILTERS | _IMAGE_EXTRA_FILTERS
        if is_image_candidate
        else _NON_IMAGE_FILTERS
    )
    if any(f not in allowed for f in flts):
        return PdfFailure("disallowed_pdf_filter", "Disallowed PDF compression filter")
    if is_image_candidate:
        return 0, True
    decoded = _decode_stream_bounded(obj, flts, remaining)
    return decoded if isinstance(decoded, PdfFailure) else (len(decoded), False)


def _check_filters_and_budget(
    reader: pypdf.PdfReader, opts: PdfOptions
) -> _PreflightState | PdfFailure:
    xref = getattr(reader, "xref", {})
    seen: set[tuple[int, int]] = set()
    decoded_total = 0
    skipped: dict[tuple[int, int], pypdf.generic.StreamObject] = {}
    for gen, gen_map in xref.items():
        if not isinstance(gen, int) or not isinstance(gen_map, dict):
            continue
        for oid in gen_map:
            if not isinstance(oid, int) or (oid, gen) in seen:
                continue
            ref_key = (oid, gen)
            seen.add(ref_key)
            try:
                obj = pypdf.generic.IndirectObject(oid, gen, reader).get_object()
                if not isinstance(obj, pypdf.generic.StreamObject):
                    continue
                res = _validate_single_stream(
                    obj, opts.max_decoded_stream_bytes - decoded_total, opts
                )
            except pypdf.errors.LimitReachedError as exc:
                return PdfFailure(
                    "pdf_decoded_budget_exceeded",
                    "Object stream exceeded budget",
                    detail=str(exc),
                )
            except _PYPDF_READ_ERRORS:
                continue
            if isinstance(res, PdfFailure):
                return res
            decoded_total += res[0]
            if res[1]:
                skipped[ref_key] = obj
    return _PreflightState(decoded_bytes=decoded_total, image_skipped_streams=skipped)


def _embedded_files_root(
    reader: pypdf.PdfReader,
) -> pypdf.generic.DictionaryObject | None:
    try:
        cur: object = reader.trailer
        for key in ("/Root", "/Names", "/EmbeddedFiles"):
            if not isinstance(cur, pypdf.generic.DictionaryObject):
                return None
            cur = _resolve_indirect(cur.get(key))
    except _PYPDF_READ_ERRORS:
        return None
    return cur if isinstance(cur, pypdf.generic.DictionaryObject) else None


def _iter_embedded_filespecs(
    reader: pypdf.PdfReader,
) -> list[tuple[str, pypdf.generic.DictionaryObject]]:
    ef_tree = _embedded_files_root(reader)
    if ef_tree is None:
        return []
    specs: list[tuple[str, pypdf.generic.DictionaryObject]] = []
    seen_nodes: set[int] = set()
    stack: list[pypdf.generic.DictionaryObject] = [ef_tree]
    while stack:
        node = stack.pop()
        if id(node) in seen_nodes:
            continue
        seen_nodes.add(id(node))
        arr = _safe_resolve(node.get("/Names"))
        if isinstance(arr, pypdf.generic.ArrayObject):
            for idx in range(0, len(arr) - 1, 2):
                fspec = _safe_resolve(arr[idx + 1])
                if isinstance(fspec, pypdf.generic.DictionaryObject):
                    specs.append((str(_safe_resolve(arr[idx]) or ""), fspec))
        kids = _safe_resolve(node.get("/Kids"))
        if isinstance(kids, pypdf.generic.ArrayObject):
            for kid in reversed(list(kids)):
                resolved = _safe_resolve(kid)
                if isinstance(resolved, pypdf.generic.DictionaryObject):
                    stack.append(resolved)
    return specs


def _add_indirect_ref(item: object, refs: set[tuple[int, int]]) -> None:
    if isinstance(item, pypdf.generic.IndirectObject):
        refs.add((int(item.idnum), int(item.generation or 0)))


def _collect_critical_stream_refs(reader: pypdf.PdfReader) -> set[tuple[int, int]]:
    refs: set[tuple[int, int]] = set()
    for page in reader.pages:
        raw_c = page.raw_get("/Contents") if "/Contents" in page else None
        if isinstance(raw_c, pypdf.generic.IndirectObject) and isinstance(
            resolved := _safe_resolve(raw_c), pypdf.generic.ArrayObject
        ):
            raw_c = resolved
        for item in raw_c if isinstance(raw_c, pypdf.generic.ArrayObject) else (raw_c,):
            _add_indirect_ref(item, refs)
    for _, fspec in _iter_embedded_filespecs(reader):
        if isinstance(
            ef := _safe_resolve(fspec.get("/EF")), pypdf.generic.DictionaryObject
        ):
            for key in ("/UF", "/F"):
                if key in ef:
                    _add_indirect_ref(ef.raw_get(key), refs)
    return refs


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


def _verify_critical_stream_refs(
    reader: pypdf.PdfReader, pre: _PreflightState, opts: PdfOptions
) -> int | PdfFailure:
    decoded_total = pre.decoded_bytes
    for ref_key in _collect_critical_stream_refs(reader):
        if (spoofed := pre.image_skipped_streams.get(ref_key)) is None:
            continue
        res = _validate_single_stream(
            spoofed,
            opts.max_decoded_stream_bytes - decoded_total,
            opts,
            force_non_image=True,
        )
        if isinstance(res, PdfFailure):
            return res
        decoded_total += res[0]
    return decoded_total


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


def _open_validated_pdf(
    raw: bytes, opts: PdfOptions
) -> tuple[pypdf.PdfReader, bool, int] | PdfFailure:
    if isinstance(reader := _init_pdf_reader(raw), PdfFailure):
        return reader
    if isinstance(owner_perms := _decrypt_reader(reader), PdfFailure):
        return owner_perms
    if isinstance(pre := _check_filters_and_budget(reader, opts), PdfFailure):
        return pre
    if isinstance(num_pages := _count_pages_safe(reader), PdfFailure):
        return num_pages
    decoded = _verify_critical_stream_refs(reader, pre, opts)
    return (
        decoded if isinstance(decoded, PdfFailure) else (reader, owner_perms, decoded)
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
            decoded = _decode_stream_bounded(
                stream_obj, _stream_filters(stream_obj), max_stream_bytes
            )
            raw_sub = _safe_resolve(stream_obj.get("/Subtype"))
        except _PYPDF_READ_ERRORS:
            continue
        if isinstance(decoded, PdfFailure):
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


def _normalize_box(raw_box: object, fallback: _Box = (0.0, 0.0, 612.0, 792.0)) -> _Box:
    if not isinstance(raw_box, (list, tuple)) and not hasattr(raw_box, "__len__"):
        return fallback
    try:
        vals = [float(x) for x in raw_box]  # type: ignore[attr-defined]
    except (ValueError, TypeError):
        return fallback
    if len(vals) < 4:
        return fallback
    x0, y0, x1, y1 = vals[0], vals[1], vals[2], vals[3]
    return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


def _intersect_boxes(a: _Box, b: _Box) -> _Box:
    ix0, iy0 = max(a[0], b[0]), max(a[1], b[1])
    ix1, iy1 = min(a[2], b[2]), min(a[3], b[3])
    return (ix0, iy0, ix1, iy1) if ix1 > ix0 and iy1 > iy0 else a


def _page_strikeout_boxes(page: pypdf.PageObject) -> list[_Box]:
    boxes: list[_Box] = []
    try:
        annots = _resolve_indirect(page.get("/Annots"))
    except _PYPDF_READ_ERRORS:
        return boxes
    if not isinstance(annots, pypdf.generic.ArrayObject):
        return boxes
    for a_ref in annots:
        try:
            a_obj = _resolve_indirect(a_ref)
            if (
                not isinstance(a_obj, pypdf.generic.DictionaryObject)
                or str(a_obj.get("/Subtype") or "") != "/StrikeOut"
            ):
                continue
            qp = _resolve_indirect(a_obj.get("/QuadPoints"))
            if isinstance(qp, pypdf.generic.ArrayObject) and len(qp) >= 8:
                for base in range(0, len(qp) - 7, 8):
                    c = [_to_float(qp[base + k]) for k in range(8)]
                    boxes.append(
                        (min(c[0::2]), min(c[1::2]), max(c[0::2]), max(c[1::2]))
                    )
            elif (
                isinstance(
                    rect := _resolve_indirect(a_obj.get("/Rect")),
                    pypdf.generic.ArrayObject,
                )
                and len(rect) >= 4
            ):
                boxes.append(_normalize_box(rect))
        except _PYPDF_READ_ERRORS:
            continue
    return boxes


def _mul_affine(m1: _AffineMatrix, m2: _AffineMatrix) -> _AffineMatrix:
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (
        a1 * a2 + b1 * c2,
        a1 * b2 + b1 * d2,
        c1 * a2 + d1 * c2,
        c1 * b2 + d1 * d2,
        e1 * a2 + f1 * c2 + e2,
        e1 * b2 + f1 * d2 + f2,
    )


def _transform_unit_square(ctm: _AffineMatrix, cropbox: _Box) -> _Box | None:
    a, b, c, d, e, f = ctm
    px, py = (e, a + e, c + e, a + c + e), (f, b + f, d + f, b + d + f)
    ix0, iy0 = max(min(px), cropbox[0]), max(min(py), cropbox[1])
    ix1, iy1 = min(max(px), cropbox[2]), min(max(py), cropbox[3])
    return (ix0, iy0, ix1, iy1) if ix1 > ix0 and iy1 > iy0 else None


def _obj_ref_key(raw_ref: object, fallback_obj: object) -> tuple[int, int]:
    if isinstance(raw_ref, pypdf.generic.IndirectObject):
        return (int(raw_ref.idnum), int(raw_ref.generation or 0))
    return (id(fallback_obj), 0)


def _resource_xobjects(
    container: pypdf.generic.DictionaryObject | pypdf.PageObject,
) -> pypdf.generic.DictionaryObject | None:
    res = _resolve_indirect(container.get("/Resources"))
    if not isinstance(res, pypdf.generic.DictionaryObject):
        return None
    xobj = _resolve_indirect(res.get("/XObject"))
    return xobj if isinstance(xobj, pypdf.generic.DictionaryObject) else None


def _xobj_child_has_image(
    child_ref: object,
    budget: _FormScanBudget,
    depth: int,
    seen: set[tuple[int, int]],
) -> tuple[bool, bool]:
    try:
        child = _resolve_indirect(child_ref)
    except _PYPDF_READ_ERRORS:
        return False, False
    if not isinstance(child, pypdf.generic.StreamObject):
        return False, False
    sub = str(child.get("/Subtype") or "")
    if sub == "/Image":
        return True, False
    if sub != "/Form":
        return False, False
    ckey = _obj_ref_key(child_ref, child)
    if depth + 1 >= budget.max_depth or ckey in seen:
        return False, True
    return _form_has_image(child, ckey, budget, depth + 1, seen), False


def _form_has_image(
    form_obj: pypdf.generic.StreamObject,
    ref_key: tuple[int, int],
    budget: _FormScanBudget,
    depth: int = 0,
    visiting: set[tuple[int, int]] | None = None,
) -> bool:
    if ref_key in budget.has_image_cache:
        return budget.has_image_cache[ref_key]
    seen = set() if visiting is None else set(visiting)
    if depth >= budget.max_depth or ref_key in seen:
        return False
    seen.add(ref_key)
    xobjs = _resource_xobjects(form_obj)
    if xobjs is None:
        budget.has_image_cache[ref_key] = False
        return False
    inconclusive = False
    for child_key in xobjs:
        has_img, child_inc = _xobj_child_has_image(
            xobjs.raw_get(child_key), budget, depth, seen
        )
        if has_img:
            budget.has_image_cache[ref_key] = True
            return True
        inconclusive = inconclusive or child_inc
    if not inconclusive:
        budget.has_image_cache[ref_key] = False
    return False


def _form_matrix(form_obj: pypdf.generic.StreamObject) -> _AffineMatrix:
    mat = _resolve_indirect(form_obj.get("/Matrix"))
    if not isinstance(mat, pypdf.generic.ArrayObject) or len(mat) < 6:
        return (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    try:
        v = tuple(_to_float(mat[i]) for i in range(6))
    except _PYPDF_READ_ERRORS:
        return (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    return (v[0], v[1], v[2], v[3], v[4], v[5])


def _strip_pdf_strings_and_comments(stream_bytes: bytes) -> bytes:
    """Replace literal ``(...)``, hex ``<...>``, and ``%`` comments with spaces."""
    if (
        b"%" not in stream_bytes
        and b"(" not in stream_bytes
        and b"<" not in stream_bytes
    ):
        return stream_bytes
    out = bytearray()
    i = 0
    n = len(stream_bytes)
    while i < n:
        b = stream_bytes[i]
        if b == 37:  # '%' comment until EOL
            while i < n and stream_bytes[i] not in (10, 13):
                out.append(32)
                i += 1
        elif b == 40:  # '(' balanced literal string
            i = _skip_literal_string(stream_bytes, i + 1, out)
        elif b == 60:  # '<' hex string vs '<<' dict
            i = _skip_angle_bracket(stream_bytes, i, out)
        else:
            out.append(b)
            i += 1
    return bytes(out)


def _skip_literal_string(data: bytes, pos: int, out: bytearray) -> int:
    out.append(32)
    depth = 1
    n = len(data)
    while pos < n and depth > 0:
        ch = data[pos]
        out.append(32)
        if ch == 92:  # '\\' escape
            pos += 2
            continue
        if ch == 40:
            depth += 1
        elif ch == 41:
            depth -= 1
        pos += 1
    return pos


def _skip_angle_bracket(data: bytes, pos: int, out: bytearray) -> int:
    if pos + 1 < len(data) and data[pos + 1] == 60:  # '<<' dict start
        out.extend(b"<<")
        return pos + 2
    end = data.find(b">", pos + 1)
    stop = len(data) if end < 0 else end + 1
    out.extend(b" " * (stop - pos))
    return stop


def _scan_stream_for_images(
    stream_bytes: bytes,
    ctx: _FormScanCtx,
    *,
    ctm0: _AffineMatrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0),
) -> None:
    if ctx.depth > ctx.budget.max_depth or b"Do" not in stream_bytes:
        return
    clean_bytes = _strip_pdf_strings_and_comments(stream_bytes)
    stack: list[_AffineMatrix] = [ctm0]
    for m in _MATRIX_DO_RE.finditer(clean_bytes):
        tok = m.group(0)
        if tok == b"q":
            stack.append(stack[-1])
        elif tok == b"Q":
            if len(stack) > 1:
                stack.pop()
        elif m.group(1) is not None:
            name = m.group(1).decode("latin-1", errors="ignore")
            _handle_do_operator(name, ctx, stack[-1])
        else:
            n0, n1, n2, n3, n4, n5 = (float(x) for x in tok.split()[:6])
            stack[-1] = _mul_affine((n0, n1, n2, n3, n4, n5), stack[-1])


def _record_image_xobject(
    xo: pypdf.generic.StreamObject,
    ref_key: tuple[int, int],
    cur_ctm: _AffineMatrix,
    ctx: _FormScanCtx,
) -> None:
    rect = _transform_unit_square(cur_ctm, ctx.cropbox)
    if rect is None:
        return
    raw_bytes = getattr(xo, "_data", b"")
    digest = hashlib.sha256(
        raw_bytes if isinstance(raw_bytes, bytes) else b""
    ).hexdigest()
    ctx.placements.append(_ImagePlacement((f"{ref_key[0]}:{ref_key[1]}", digest), rect))


def _expand_form_xobject(
    xo: pypdf.generic.StreamObject,
    ref_key: tuple[int, int],
    cur_ctm: _AffineMatrix,
    ctx: _FormScanCtx,
) -> None:
    if (
        ctx.depth >= ctx.budget.max_depth
        or ctx.budget.expansions >= 10_000
        or ref_key in ctx.visiting
        or not _form_has_image(xo, ref_key, ctx.budget, ctx.depth)
    ):
        return
    ctx.budget.expansions += 1
    fdata = _decode_stream_bounded(xo, _stream_filters(xo), ctx.budget.max_bytes)
    if isinstance(fdata, PdfFailure):
        return
    if ref_key not in ctx.budget.charged_forms:
        if ctx.budget.bytes_used + len(fdata) > ctx.budget.max_bytes:
            return
        ctx.budget.bytes_used += len(fdata)
        ctx.budget.charged_forms.add(ref_key)
    child_ctx = _FormScanCtx(
        _resource_xobjects(xo) or ctx.xobjs,
        ctx.cropbox,
        ctx.budget,
        ctx.placements,
        ctx.depth + 1,
        ctx.visiting | {ref_key},
    )
    _scan_stream_for_images(
        fdata, child_ctx, ctm0=_mul_affine(_form_matrix(xo), cur_ctm)
    )


def _handle_do_operator(
    name: str,
    ctx: _FormScanCtx,
    cur_ctm: _AffineMatrix,
) -> None:
    if name not in ctx.xobjs:
        return
    try:
        xo_ref = ctx.xobjs.raw_get(name)
        xo = _resolve_indirect(xo_ref)
    except _PYPDF_READ_ERRORS:
        return
    if not isinstance(xo, pypdf.generic.StreamObject):
        return
    sub = str(xo.get("/Subtype") or "")
    ref_key = _obj_ref_key(xo_ref, xo)
    if sub == "/Image":
        _record_image_xobject(xo, ref_key, cur_ctm, ctx)
    elif sub == "/Form":
        _expand_form_xobject(xo, ref_key, cur_ctm, ctx)


def _union_rect_area(rects: list[_Box]) -> float:
    if not rects:
        return 0.0
    xs = sorted({x for r in rects for x in (r[0], r[2])})
    total = 0.0
    for idx in range(len(xs) - 1):
        x0, x1 = xs[idx], xs[idx + 1]
        if x1 <= x0:
            continue
        intervals = sorted((r[1], r[3]) for r in rects if r[0] <= x0 and r[2] >= x1)
        if not intervals:
            continue
        cur_y0, cur_y1 = intervals[0]
        y_sum = 0.0
        for y0, y1 in intervals[1:]:
            if y0 <= cur_y1:
                cur_y1 = max(cur_y1, y1)
            else:
                y_sum += cur_y1 - cur_y0
                cur_y0, cur_y1 = y0, y1
        total += (x1 - x0) * (y_sum + (cur_y1 - cur_y0))
    return total


def _page_contents_bytes(page: pypdf.PageObject, max_bytes: int) -> bytes:
    contents: object = page.get_contents()
    if isinstance(contents, pypdf.generic.ArrayObject):
        parts, used = [], 0
        for item in contents:
            res = _resolve_indirect(item)
            if isinstance(res, pypdf.generic.StreamObject):
                chunk = _decode_stream_bounded(
                    res, _stream_filters(res), max_bytes - used
                )
                if isinstance(chunk, PdfFailure):
                    break
                parts.append(chunk)
                used += len(chunk)
        return b"\n".join(parts)
    if isinstance(contents, pypdf.generic.StreamObject):
        chunk = _decode_stream_bounded(contents, _stream_filters(contents), max_bytes)
        return b"" if isinstance(chunk, PdfFailure) else chunk
    return b""


def _consolidate_tiles(
    pno: int, placements: list[_ImagePlacement], crop_area: float, scan: _PdfScanState
) -> tuple[bool, Counter[tuple[str, str]]]:
    counts, loc = Counter(pl.asset_key for pl in placements), f"page:{pno}"
    for key, cnt in counts.items():
        if cnt >= 10:
            msg = f"Consolidated {cnt} repetitive tiles ({key[0]})"
            _add_gap(scan, "suppression_summary", msg, location=loc, count=cnt)
    micro_cnt = sum(
        1
        for pl in placements
        if counts[pl.asset_key] < 10
        and max((pl.rect[2] - pl.rect[0]) * (pl.rect[3] - pl.rect[1]), 0.0) / crop_area
        < 0.005
    )
    if micro_cnt >= 20:
        msg = f"Consolidated {micro_cnt} micro-tiled placements"
        _add_gap(scan, "suppression_summary", msg, location=loc, count=micro_cnt)
    return micro_cnt >= 20, counts


def _classify_page_rasters(
    pno: int, placements: list[_ImagePlacement], crop_area: float, scan: _PdfScanState
) -> tuple[float, bool]:
    has_micro, counts = _consolidate_tiles(pno, placements, crop_area, scan)
    non_spacers: list[_Box] = []
    inline_hits = 0
    for pl in placements:
        if counts[pl.asset_key] >= 10:
            continue
        w, h = pl.rect[2] - pl.rect[0], pl.rect[3] - pl.rect[1]
        ratio = (w * h) / crop_area
        if ratio < 0.005 and (has_micro or min(w, h) <= 2.0):
            continue
        non_spacers.append(pl.rect)
        inline_hits += ratio >= 0.012
    cov = min(_union_rect_area(non_spacers) / crop_area, 1.0)
    is_dom, loc = cov >= 0.50, f"page:{pno}"
    if is_dom:
        _add_gap(scan, "image_dominated", "Page raster coverage >= 50%", location=loc)
    elif inline_hits > 0 or cov >= 0.012:
        msg = "Page contains non-spacer inline raster image(s)"
        _add_gap(
            scan,
            "inline_raster_omission",
            msg,
            location=loc,
            count=inline_hits or len(non_spacers),
        )
    return cov, is_dom


def _scan_pdf_pages(
    reader: pypdf.PdfReader, opts: PdfOptions, scan: _PdfScanState
) -> None:
    budget = _FormScanBudget(opts.max_form_xobject_bytes, opts.max_form_xobject_depth)
    for pno, page in enumerate(reader.pages, start=1):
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
            cov, is_dom = _classify_page_rasters(pno, placements, crop_area, scan)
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


def _assemble_char_frags(chars: list[tuple[str, _Box]]) -> list[_TextFrag]:
    frags: list[_TextFrag] = []
    cur_text: list[str] = []
    box: _Box | None = None

    def _flush() -> None:
        nonlocal box
        if box is not None and (
            txt := " ".join("".join(cur_text).replace("\ufffe", "-").split())
        ):
            frags.append(_TextFrag(txt, *box))
        cur_text.clear()
        box = None

    prev_r = 0.0
    prev_b: _Box | None = None
    for ch, b in chars:
        if ch in ("\r", "\n"):
            _flush()
            prev_b = None
            continue
        if box is not None and prev_b is not None:
            same_lig = all(abs(b[k] - prev_b[k]) <= 0.1 for k in range(4))
            ref_h = max(b[3] - b[1], box[3] - box[1], 0.0)
            same_y = (
                (b[1] >= box[1] - 2.5 and b[3] <= box[3] + 2.5)
                or abs((b[1] + b[3] - box[1] - box[3]) * 0.5) <= max(4.0, ref_h * 0.45)
                or abs(b[1] - box[1]) <= max(2.5, ref_h * 0.30)
            )
            if not same_lig and (
                not same_y or (b[0] - prev_r) > 12.0 or (b[0] - prev_r) < -4.0
            ):
                _flush()
        box = b if box is None else _merge_boxes(box, b)
        cur_text.append(ch)
        prev_r = max(b[2], b[0])
        prev_b = b
    _flush()
    return frags


def _append_frag(
    frags: list[_TextFrag],
    raw: str,
    span_box: _Box,
    rot: int,
    sub_frags: tuple[tuple[str, float, float], ...] = (),
) -> None:
    if txt := " ".join(raw.replace("\ufffe", "-").split()):
        frags.append(_TextFrag(txt, *_rotate_box_upright(span_box, rot), sub_frags))


def _flush_sub_seg(
    subs: list[tuple[str, float, float]],
    raw: str,
    box_a: _Box,
    box_b: _Box,
    rot: int,
) -> None:
    if txt := " ".join(raw.replace("\ufffe", "-").split()):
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
                    _flush_sub_seg(cur_subs, line[sub_start:sp], sub_rbox, b1, rot)
                _append_frag(
                    frags, line[cstart:sp], _merge_boxes(rbox, b1), rot, tuple(cur_subs)
                )
                cur_subs = []
                cstart, rbox = nxt, b2
                sub_start, sub_rbox = nxt, b2
            else:
                if _is_sub_frag_gap(line[sp - 1], line[nxt], ub1, ub2):
                    _flush_sub_seg(cur_subs, line[sub_start:sp], sub_rbox, b1, rot)
                    sub_start, sub_rbox = nxt, b2
                rbox = _merge_boxes(rbox, b2)
        pos = nxt
    end_box = read_box(base_off + e - 1)
    if cur_subs:
        _flush_sub_seg(cur_subs, line[sub_start:e], sub_rbox, end_box, rot)
    _append_frag(
        frags, line[cstart:e], _merge_boxes(rbox, end_box), rot, tuple(cur_subs)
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


def _layout_page_lines(
    rows: list[list[_TextFrag]],
    pno: int,
    *,
    ortho_lines: list[str] | None = None,
    x_bounds: tuple[float, float] = (0.0, 0.0),
    rules: _PageRules | None = None,
) -> tuple[list[list[str]], list[_TableCandidate], str]:
    if not rows and not ortho_lines:
        return [], [], ""
    page_x0, page_width = x_bounds[0], x_bounds[1] - x_bounds[0]
    margin_tags: list[str] = []
    if rows:
        rows = _merge_tight_inline_frags(rows)
        rows = _split_prose_column_bands(rows)
        rows = _merge_unaligned_prose_gaps(rows)
        rows, margin_tags = _isolate_right_margin_tags(
            rows, page_width=page_width, page_x0=page_x0
        )
        rows = _coalesce_wrapped_kv_rows(rows)
        rows = _merge_list_markers(rows)
        lines_cells = _reconstruct_tables(
            rows, rules if rules is not None else _PageRules(), page_width=page_width
        )
    else:
        lines_cells = []
    tables = _extract_page_tables(lines_cells, pno)
    for tag in margin_tags:
        lines_cells.append([tag])
    if ortho_lines:
        for ln in ortho_lines:
            lines_cells.append([ln])
    return (
        lines_cells,
        tables,
        "\n".join("\t".join(c) for c in lines_cells),
    )


def _extract_unit_qualifiers(context_lines: list[str]) -> tuple[str, ...]:
    pat = r"\(([^)]{1,32})\)|\b(tCO2e|ktCO2e|MtCO2e|GBP\s*m|EUR\s*m|USD\s*m?)\b"
    found: list[str] = []
    for ln in context_lines[-3:]:
        for m in re.finditer(pat, ln):
            if (
                (tok := (m.group(1) or m.group(2) or "").strip())
                and _UNIT_QUALIFIER_RE.search(tok)
                and tok not in found
            ):
                found.append(tok)
    return tuple(found)


def _extract_page_tables(
    lines_cells: list[list[str]], pno: int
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
        start, tbl_rows = idx, []
        while idx < n_lines and len(lines_cells[idx]) >= 2:
            tbl_rows.append(tuple(lines_cells[idx]))
            idx += 1
        if len(tbl_rows) >= 2 or (start <= 1 and pno > 1) or idx == n_lines:
            quals = _extract_unit_qualifiers(preceding_plain)
            tables.append(
                _TableCandidate(pno, start == 0, idx == n_lines, tbl_rows, quals)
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
                tid, [c.page_number], list(c.rows), list(c.unit_qualifiers), c.at_bottom
            )
        )
    return tuple(
        PdfTable(a.table_id, tuple(a.pages), tuple(a.rows), tuple(a.qualifiers))
        for a in accs
    )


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


def _extract_all_pages(
    raw: bytes,
    reader: pypdf.PdfReader,
    opts: PdfOptions,
    scan: _PdfScanState,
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
        for idx, pg in enumerate(pdfium_doc):
            pno = idx + 1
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
            ucbox = _rotate_box_upright(cbox, eff_rot)
            lines_cells, cands, plain = _layout_page_lines(
                rows,
                pno,
                ortho_lines=ortho_lines,
                x_bounds=(ucbox[0], ucbox[2]),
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
    loaded = _load_validated_source(source, options)
    if isinstance(loaded, PdfFailure):
        return loaded
    opts, raw, reader, owner_perms, decoded_bytes = loaded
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
    _scan_pdf_pages(reader, opts, scan)
    extracted = _extract_all_pages(raw, reader, opts, scan)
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
