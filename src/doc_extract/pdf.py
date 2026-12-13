"""Independent standalone digital PDF extraction module."""

from __future__ import annotations

import hashlib
import io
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

from doc_extract._security.error import SecurityError, SecurityErrorCode
from doc_extract._security.fs import open_regular_source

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

_NUM_PAT = rb"[-+]?(?:\d+\.?\d*|\.\d+)"
_MATRIX_DO_RE = re.compile(
    _NUM_PAT
    + rb"\s+"
    + _NUM_PAT
    + rb"\s+"
    + _NUM_PAT
    + rb"\s+"
    + _NUM_PAT
    + rb"\s+"
    + _NUM_PAT
    + rb"\s+"
    + _NUM_PAT
    + rb"\s+cm\b|(/[^\s/\[\]()<>]+)\s+Do\b|\bq\b|\bQ\b"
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
class _TextFrag:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float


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
    raster_ratio_by_page: dict[int, float] = field(default_factory=dict)
    image_dom_by_page: dict[int, bool] = field(default_factory=dict)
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
    subkey = message if code == "suppression_summary" else ""
    key = (code, location, subkey)
    if key not in scan.gap_keys:
        scan.gap_keys.add(key)
        scan.gaps.append(
            PdfGap(code=code, message=message, location=location, count=count)
        )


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
            | "sha256_mismatch"
        ) as same_code:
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
    for segment_text, is_synthetic_framing in segments:
        if not segment_text:
            continue
        parts.append(segment_text)
        width = (
            len(segment_text.encode("utf-8"))
            if basis == "utf8_bytes"
            else len(segment_text)
        )
        end = cursor + width
        if not is_synthetic_framing and end > cursor:
            spans.append(PdfSpan(start=cursor, end=end, basis=basis))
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
        root = _resolve_indirect(reader.trailer.get("/Root"))
        if not isinstance(root, pypdf.generic.DictionaryObject):
            return None
        names_obj = _resolve_indirect(root.get("/Names"))
        if not isinstance(names_obj, pypdf.generic.DictionaryObject):
            return None
        ef_tree = _resolve_indirect(names_obj.get("/EmbeddedFiles"))
    except _PYPDF_READ_ERRORS:
        return None
    return ef_tree if isinstance(ef_tree, pypdf.generic.DictionaryObject) else None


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


def _add_page_contents_refs(page: pypdf.PageObject, refs: set[tuple[int, int]]) -> None:
    raw_c = page.raw_get("/Contents") if "/Contents" in page else None
    if isinstance(raw_c, pypdf.generic.IndirectObject):
        resolved_c = _safe_resolve(raw_c)
        if isinstance(resolved_c, pypdf.generic.ArrayObject):
            raw_c = resolved_c
    if isinstance(raw_c, pypdf.generic.ArrayObject):
        for item in raw_c:
            _add_indirect_ref(item, refs)
    else:
        _add_indirect_ref(raw_c, refs)


def _collect_critical_stream_refs(reader: pypdf.PdfReader) -> set[tuple[int, int]]:
    refs: set[tuple[int, int]] = set()
    for page in reader.pages:
        _add_page_contents_refs(page, refs)
    for _, fspec in _iter_embedded_filespecs(reader):
        ef_dict = _safe_resolve(fspec.get("/EF"))
        if isinstance(ef_dict, pypdf.generic.DictionaryObject):
            for key in ("/UF", "/F"):
                if key in ef_dict:
                    _add_indirect_ref(ef_dict.raw_get(key), refs)
    return refs


def _decrypt_reader(reader: pypdf.PdfReader) -> bool | PdfFailure:
    if not reader.is_encrypted:
        return False
    try:
        pw_status = reader.decrypt("")
    except _PYPDF_READ_ERRORS as exc:
        return PdfFailure(
            "locked_or_unsafe", "Encrypted PDF unlock failed", detail=str(exc)
        )
    if pw_status == pypdf.PasswordType.NOT_DECRYPTED:
        return PdfFailure("locked_or_unsafe", "PDF requires a non-empty user password")
    return True


def _verify_critical_stream_refs(
    reader: pypdf.PdfReader, pre: _PreflightState, opts: PdfOptions
) -> int | PdfFailure:
    decoded_total = pre.decoded_bytes
    for ref_key in _collect_critical_stream_refs(reader):
        spoofed_obj = pre.image_skipped_streams.get(ref_key)
        if spoofed_obj is not None:
            res = _validate_single_stream(
                spoofed_obj,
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
            "corrupt_or_empty_document", "Malformed PDF container", detail=str(exc)
        )


def _count_pages_safe(reader: pypdf.PdfReader) -> int | PdfFailure:
    try:
        num_pages = len(reader.pages)
    except pypdf.errors.LimitReachedError as exc:
        return _budget_err(f"PDF page catalog exceeded budget: {exc}")
    except _PYPDF_READ_ERRORS as exc:
        return PdfFailure(
            "corrupt_or_empty_document", "Invalid PDF catalog", detail=str(exc)
        )
    if num_pages == 0:
        return PdfFailure("corrupt_or_empty_document", "PDF contains zero pages")
    return num_pages


def _open_validated_pdf(
    raw: bytes, opts: PdfOptions
) -> tuple[pypdf.PdfReader, bool, int] | PdfFailure:
    reader = _init_pdf_reader(raw)
    if isinstance(reader, PdfFailure):
        return reader
    owner_perms = _decrypt_reader(reader)
    if isinstance(owner_perms, PdfFailure):
        return owner_perms
    pre = _check_filters_and_budget(reader, opts)
    if isinstance(pre, PdfFailure):
        return pre
    num_pages = _count_pages_safe(reader)
    if isinstance(num_pages, PdfFailure):
        return num_pages
    decoded_total = _verify_critical_stream_refs(reader, pre, opts)
    if isinstance(decoded_total, PdfFailure):
        return decoded_total
    return reader, owner_perms, decoded_total


def _collect_attachments(
    reader: pypdf.PdfReader, max_stream_bytes: int
) -> list[tuple[PdfAttachment, bytes]]:
    out: list[tuple[PdfAttachment, bytes]] = []
    for fallback_name, fspec in _iter_embedded_filespecs(reader):
        uf_val = _safe_resolve(fspec.get("/UF"))
        f_val = _safe_resolve(fspec.get("/F"))
        locator = str(uf_val or f_val or fallback_name)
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
        subtype = str(raw_sub or "").lstrip("/")
        guessed, _ = mimetypes.guess_type(locator)
        media_type = (
            subtype if "/" in subtype else (guessed or "application/octet-stream")
        )
        att = PdfAttachment(
            locator, media_type, len(decoded), hashlib.sha256(decoded).hexdigest()
        )
        out.append((att, decoded))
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
    return (
        min(vals[0], vals[2]),
        min(vals[1], vals[3]),
        max(vals[0], vals[2]),
        max(vals[1], vals[3]),
    )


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
            if not isinstance(a_obj, pypdf.generic.DictionaryObject):
                continue
            if str(a_obj.get("/Subtype") or "") != "/StrikeOut":
                continue
            qp = _resolve_indirect(a_obj.get("/QuadPoints"))
            if isinstance(qp, pypdf.generic.ArrayObject) and len(qp) >= 8:
                for base in range(0, len(qp) - 7, 8):
                    coords = [_to_float(qp[base + k]) for k in range(8)]
                    xs = coords[0::2]
                    ys = coords[1::2]
                    boxes.append((min(xs), min(ys), max(xs), max(ys)))
            else:
                rect = _resolve_indirect(a_obj.get("/Rect"))
                if isinstance(rect, pypdf.generic.ArrayObject) and len(rect) >= 4:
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
    pts_x = (e, a + e, c + e, a + c + e)
    pts_y = (f, b + f, d + f, b + d + f)
    ix0 = max(min(pts_x), cropbox[0])
    iy0 = max(min(pts_y), cropbox[1])
    ix1 = min(max(pts_x), cropbox[2])
    iy1 = min(max(pts_y), cropbox[3])
    if ix1 <= ix0 or iy1 <= iy0:
        return None
    return (ix0, iy0, ix1, iy1)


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
    if sub == "/Form":
        ckey = _obj_ref_key(child_ref, child)
        if depth + 1 >= budget.max_depth or ckey in seen:
            return False, True
        return _form_has_image(child, ckey, budget, depth + 1, seen), False
    return False, False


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
        vals = tuple(_to_float(mat[i]) for i in range(6))
    except _PYPDF_READ_ERRORS:
        return (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    return (vals[0], vals[1], vals[2], vals[3], vals[4], vals[5])


def _strip_pdf_strings_and_comments(stream_bytes: bytes) -> bytes:
    """Replace literal ``(...)``, hex ``<...>``, and ``%`` comments with spaces."""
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
    n = len(data)
    if pos + 1 < n and data[pos + 1] == 60:  # '<<' dict start
        out.extend(b"<<")
        return pos + 2
    out.append(32)
    pos += 1
    while pos < n:
        ch = data[pos]
        out.append(32)
        pos += 1
        if ch == 62:  # '>'
            break
    return pos


def _scan_stream_for_images(
    stream_bytes: bytes,
    ctx: _FormScanCtx,
    *,
    ctm0: _AffineMatrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0),
) -> None:
    if ctx.depth > ctx.budget.max_depth:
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
            nums = tok.split()
            mat: _AffineMatrix = (
                float(nums[0]),
                float(nums[1]),
                float(nums[2]),
                float(nums[3]),
                float(nums[4]),
                float(nums[5]),
            )
            stack[-1] = _mul_affine(mat, stack[-1])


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
    ctx.placements.append(
        _ImagePlacement(asset_key=(f"{ref_key[0]}:{ref_key[1]}", digest), rect=rect)
    )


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
        xobjs=_resource_xobjects(xo) or ctx.xobjs,
        cropbox=ctx.cropbox,
        budget=ctx.budget,
        placements=ctx.placements,
        depth=ctx.depth + 1,
        visiting=ctx.visiting | {ref_key},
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
    if contents is None:
        return b""
    if isinstance(contents, pypdf.generic.ArrayObject):
        parts: list[bytes] = []
        used = 0
        for item in contents:
            resolved = _resolve_indirect(item)
            if isinstance(resolved, pypdf.generic.StreamObject):
                chunk = _decode_stream_bounded(
                    resolved, _stream_filters(resolved), max_bytes - used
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


def _classify_page_rasters(
    pno: int,
    placements: list[_ImagePlacement],
    crop_area: float,
    scan: _PdfScanState,
) -> tuple[float, bool]:
    counts = Counter(pl.asset_key for pl in placements)
    for key, cnt in counts.items():
        if cnt >= 10:
            _add_gap(
                scan,
                "suppression_summary",
                f"Consolidated {cnt} repetitive tile placements of asset {key[0]}",
                location=f"page:{pno}",
                count=cnt,
            )

    non_spacers: list[_Box] = []
    inline_hits = 0
    for pl in placements:
        if counts[pl.asset_key] >= 10:
            continue
        w = pl.rect[2] - pl.rect[0]
        h = pl.rect[3] - pl.rect[1]
        area_ratio = (w * h) / crop_area
        if min(w, h) <= 2.0 and area_ratio < 0.005:
            continue
        non_spacers.append(pl.rect)
        if area_ratio >= 0.005 or (w >= 24.0 and h >= 12.0):
            inline_hits += 1

    cov_ratio = min(_union_rect_area(non_spacers) / crop_area, 1.0)
    is_dom = cov_ratio >= 0.50
    if is_dom:
        _add_gap(
            scan,
            "image_dominated",
            "Page raster coverage reaches or exceeds 50% threshold",
            location=f"page:{pno}",
        )
    elif inline_hits > 0:
        _add_gap(
            scan,
            "inline_raster_omission",
            "Page contains non-spacer inline raster image(s) omitted from text",
            location=f"page:{pno}",
            count=inline_hits,
        )
    return cov_ratio, is_dom


def _xobjects_have_any_image(
    xobjs: pypdf.generic.DictionaryObject, budget: _FormScanBudget
) -> bool:
    return any(
        _xobj_child_has_image(xobjs.raw_get(k), budget, -1, set())[0] for k in xobjs
    )


def _scan_pdf_pages(
    reader: pypdf.PdfReader, opts: PdfOptions, scan: _PdfScanState
) -> None:
    budget = _FormScanBudget(
        max_bytes=opts.max_form_xobject_bytes, max_depth=opts.max_form_xobject_depth
    )
    for pno, page in enumerate(reader.pages, start=1):
        try:
            mbox = _normalize_box(page.mediabox)
            cbox = _intersect_boxes(_normalize_box(page.cropbox, fallback=mbox), mbox)
        except _PYPDF_READ_ERRORS:
            cbox = (0.0, 0.0, 612.0, 792.0)
        scan.cropboxes_by_page[pno] = cbox
        crop_area = max((cbox[2] - cbox[0]) * (cbox[3] - cbox[1]), 1.0)

        strikes = _page_strikeout_boxes(page)
        if strikes:
            scan.strikeouts_by_page[pno] = strikes

        xobjs = _resource_xobjects(page)
        placements: list[_ImagePlacement] = []
        if xobjs is not None and _xobjects_have_any_image(xobjs, budget):
            try:
                cbytes = _page_contents_bytes(page, opts.max_decoded_stream_bytes)
                scan_ctx = _FormScanCtx(
                    xobjs=xobjs, cropbox=cbox, budget=budget, placements=placements
                )
                _scan_stream_for_images(cbytes, scan_ctx)
            except (*_PYPDF_READ_ERRORS, zlib.error):
                pass

        if placements:
            cov, is_dom = _classify_page_rasters(pno, placements, crop_area, scan)
            scan.raster_ratio_by_page[pno] = cov
            scan.image_dom_by_page[pno] = is_dom
        else:
            scan.raster_ratio_by_page[pno] = 0.0
            scan.image_dom_by_page[pno] = False


def _rotate_box_upright(box: _Box, rotation: int) -> _Box:
    x0, y0, x1, y1 = box
    rot = rotation % 360
    if rot == 90:
        return (y0, -x1, y1, -x0)
    if rot == 180:
        return (-x1, -y1, -x0, -y0)
    return (-y1, x0, -y0, x1) if rot == 270 else box


def _point_in_any_box(cx: float, cy: float, boxes: list[_Box]) -> bool:
    return any(x0 <= cx <= x1 and y0 <= cy <= y1 for x0, y0, x1, y1 in boxes)


def _rects_to_frags(
    tp: pypdfium2.PdfTextPage, cropbox: _Box, rotation: int
) -> list[_TextFrag]:
    frags: list[_TextFrag] = []
    rect_count = int(tp.count_rects())
    cx0, cy0, cx1, cy1 = cropbox
    for idx in range(rect_count):
        box = tp.get_rect(idx)
        left, bottom, right, top = (
            float(box[0]),
            float(box[1]),
            float(box[2]),
            float(box[3]),
        )
        if (
            right < cx0 - 0.5
            or left > cx1 + 0.5
            or top < cy0 - 0.5
            or bottom > cy1 + 0.5
        ):
            continue
        raw_txt = str(
            tp.get_text_bounded(
                max(left - 0.2, cx0),
                max(bottom - 0.2, cy0),
                min(right + 0.2, cx1),
                min(top + 0.2, cy1),
            )
            or ""
        )
        txt = " ".join(raw_txt.replace("\r", " ").replace("\n", " ").split())
        if txt:
            u0, v0, u1, v1 = _rotate_box_upright((left, bottom, right, top), rotation)
            frags.append(_TextFrag(txt, u0, v0, u1, v1))
    return frags


def _iter_pdfium_unicode_chars(
    tp: pypdfium2.PdfTextPage,
) -> list[tuple[str, _Box]]:
    n = int(tp.count_chars())
    chars: list[tuple[str, _Box]] = []
    idx = 0
    while idx < n:
        code = int(pypdfium2.raw.FPDFText_GetUnicode(tp.raw, idx))
        cb = tp.get_charbox(idx)
        box: _Box = (float(cb[0]), float(cb[1]), float(cb[2]), float(cb[3]))
        if 0xD800 <= code <= 0xDBFF and idx + 1 < n:
            low = int(pypdfium2.raw.FPDFText_GetUnicode(tp.raw, idx + 1))
            if 0xDC00 <= low <= 0xDFFF:
                cp = 0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00)
                cb2 = tp.get_charbox(idx + 1)
                box = (
                    min(box[0], float(cb2[0])),
                    min(box[1], float(cb2[1])),
                    max(box[2], float(cb2[2])),
                    max(box[3], float(cb2[3])),
                )
                chars.append((chr(cp), box))
                idx += 2
                continue
        if 0 < code <= 0x10FFFF and not (0xD800 <= code <= 0xDFFF):
            chars.append((chr(code), box))
        idx += 1
    return chars


def _chars_to_frags(
    tp: pypdfium2.PdfTextPage,
    cropbox: _Box,
    strikes: list[_Box],
    rotation: int,
) -> tuple[list[_TextFrag], int, int]:
    unicode_chars = _iter_pdfium_unicode_chars(tp)
    if not unicode_chars:
        return [], 0, 0
    cx0, cy0, cx1, cy1 = cropbox
    kept_chars: list[tuple[str, float, float, float, float]] = []
    struck_count = 0
    clipped_count = 0

    for ch, raw_box in unicode_chars:
        left, bottom, right, top = raw_box
        mid_x = (left + right) * 0.5
        mid_y = (bottom + top) * 0.5
        if (
            mid_x < cx0 - 0.5
            or mid_x > cx1 + 0.5
            or mid_y < cy0 - 0.5
            or mid_y > cy1 + 0.5
        ):
            if not ch.isspace():
                clipped_count += 1
            continue
        if strikes and _point_in_any_box(mid_x, mid_y, strikes):
            if not ch.isspace():
                struck_count += 1
            continue
        u0, v0, u1, v1 = _rotate_box_upright(raw_box, rotation)
        kept_chars.append((ch, u0, v0, u1, v1))

    return _assemble_char_frags(kept_chars), struck_count, clipped_count


def _assemble_char_frags(
    chars: list[tuple[str, float, float, float, float]],
) -> list[_TextFrag]:
    frags: list[_TextFrag] = []
    cur_text: list[str] = []
    bounds: list[float] = []

    def _flush() -> None:
        if not cur_text:
            return
        txt = " ".join("".join(cur_text).split())
        cur_text.clear()
        if txt and bounds:
            frags.append(_TextFrag(txt, bounds[0], bounds[1], bounds[2], bounds[3]))
        bounds.clear()

    prev_right = 0.0
    prev_mid_y = 0.0
    prev_bottom = 0.0
    prev_h = 0.0
    for ch, left, bottom, right, top in chars:
        if ch in ("\r", "\n"):
            _flush()
            continue
        mid_y = (bottom + top) * 0.5
        cur_h = max(top - bottom, 0.0)
        ref_h = max(cur_h, prev_h)
        same_y = abs(mid_y - prev_mid_y) <= max(4.0, ref_h * 0.45) or abs(
            bottom - prev_bottom
        ) <= max(2.5, ref_h * 0.30)
        if cur_text and (
            not same_y or (left - prev_right) > 12.0 or (left - prev_right) < -4.0
        ):
            _flush()
        if not cur_text:
            bounds.extend((left, bottom, right, top))
        else:
            bounds[0] = min(bounds[0], left)
            bounds[1] = min(bounds[1], bottom)
            bounds[2] = max(bounds[2], right)
            bounds[3] = max(bounds[3], top)
        cur_text.append(ch)
        prev_right = max(right, left)
        prev_mid_y = mid_y
        prev_bottom = bottom
        prev_h = cur_h
    _flush()
    return frags


def _extract_page_frags(
    page: pypdfium2.PdfPage,
    pno: int,
    cropbox: _Box,
    strikes: list[_Box],
    scan: _PdfScanState,
) -> tuple[list[_TextFrag], int]:
    rotation = int(page.get_rotation()) % 360
    tp = page.get_textpage()
    try:
        n_chars = int(tp.count_chars())
        if n_chars == 0:
            return [], 0
        raw_all = str(tp.get_text_range(0, n_chars) or "")
        exp_box = (
            cropbox[0] - 0.5,
            cropbox[1] - 0.5,
            cropbox[2] + 0.5,
            cropbox[3] + 0.5,
        )
        bounded = str(tp.get_text_bounded(*exp_box) or "")
        has_crop_diff = len("".join(bounded.split())) < len("".join(raw_all.split()))

        if not strikes and not has_crop_diff:
            frags = _rects_to_frags(tp, cropbox, rotation)
            return frags, sum(len(f.text) for f in frags)

        frags, struck_cnt, clipped_cnt = _chars_to_frags(tp, cropbox, strikes, rotation)
        if struck_cnt > 0 or strikes:
            _add_gap(
                scan,
                "strikeout_annotation",
                "Text covered by /StrikeOut annotation excluded from extracted prose",
                location=f"page:{pno}",
                count=struck_cnt or len(strikes),
            )
        if clipped_cnt > 0 or has_crop_diff:
            _add_gap(
                scan,
                "cropbox_clipping",
                "Characters positioned outside page /CropBox were excluded",
                location=f"page:{pno}",
                count=clipped_cnt or None,
            )
        return frags, sum(len(f.text) for f in frags)
    finally:
        tp.close()


def _group_rows(frags: list[_TextFrag]) -> list[list[_TextFrag]]:
    ordered = sorted(frags, key=lambda f: (-((f.y0 + f.y1) * 0.5), f.x0))
    rows: list[list[_TextFrag]] = []
    cur_row: list[_TextFrag] = []
    cur_y = 0.0
    cur_y0 = 0.0
    for frag in ordered:
        f_mid_y = (frag.y0 + frag.y1) * 0.5
        if cur_row and abs(f_mid_y - cur_y) > 2.5 and abs(frag.y0 - cur_y0) > 2.0:
            cur_row.sort(key=lambda f: f.x0)
            rows.append(cur_row)
            cur_row = [frag]
            cur_y = f_mid_y
            cur_y0 = frag.y0
        else:
            if not cur_row:
                cur_y = f_mid_y
                cur_y0 = frag.y0
            cur_row.append(frag)
    if cur_row:
        cur_row.sort(key=lambda f: f.x0)
        rows.append(cur_row)
    return rows


def _is_gutter_candidate(
    rows: list[list[_TextFrag]], all_frags: list[_TextFrag], mid: float
) -> bool:
    if any(f.x0 < mid < f.x1 for f in all_frags):
        return False
    left_rows = sum(1 for row in rows if any(f.x1 <= mid for f in row))
    right_rows = sum(1 for row in rows if any(f.x0 >= mid for f in row))
    if left_rows < 4 or right_rows < 4:
        return False
    paired_rows = sum(
        1
        for row in rows
        if any(f.x1 <= mid for f in row) and any(f.x0 >= mid for f in row)
    )
    if paired_rows < max(left_rows, right_rows) // 2:
        return True
    left_wc = sorted(len(f.text.split()) for f in all_frags if f.x1 <= mid)
    right_wc = sorted(len(f.text.split()) for f in all_frags if f.x0 >= mid)
    return left_wc[len(left_wc) // 2] >= 5 and right_wc[len(right_wc) // 2] >= 5


def _detect_prose_gutter(rows: list[list[_TextFrag]]) -> float | None:
    all_frags = [f for row in rows for f in row]
    if len(all_frags) < 8:
        return None
    x_points = sorted(
        {round(f.x0, 1) for f in all_frags} | {round(f.x1, 1) for f in all_frags}
    )
    best_gap = 0.0
    best_mid = 0.0
    for idx in range(len(x_points) - 1):
        a, b = x_points[idx], x_points[idx + 1]
        if (b - a) < 20.0 or (b - a) <= best_gap:
            continue
        mid = (a + b) * 0.5
        if _is_gutter_candidate(rows, all_frags, mid):
            best_gap = b - a
            best_mid = mid
    return best_mid if best_gap >= 20.0 else None


def _layout_page_lines(
    frags: list[_TextFrag], pno: int
) -> tuple[list[list[str]], list[_TableCandidate], str]:
    rows = _group_rows(frags)
    if not rows:
        return [], [], ""

    gutter_x = _detect_prose_gutter(rows)
    if gutter_x is not None:
        left_frags = [f for f in frags if f.x1 <= gutter_x]
        right_frags = [f for f in frags if f.x0 >= gutter_x]
        rows = _group_rows(left_frags) + _group_rows(right_frags)

    lines_cells = [[f.text for f in row] for row in rows]
    page_tables = _extract_page_tables(lines_cells, pno)
    plain = "\n".join("\t".join(cells) for cells in lines_cells)
    return lines_cells, page_tables, plain


def _extract_unit_qualifiers(context_lines: list[str]) -> tuple[str, ...]:
    found: list[str] = []
    for ln in context_lines[-3:]:
        for m in re.finditer(
            r"\(([^)]{1,32})\)|\b(tCO2e|ktCO2e|MtCO2e|GBP\s*m|EUR\s*m|USD\s*m?)\b",
            ln,
        ):
            tok = (m.group(1) or m.group(2) or "").strip()
            if tok and _UNIT_QUALIFIER_RE.search(tok) and tok not in found:
                found.append(tok)
    return tuple(found)


def _extract_page_tables(
    lines_cells: list[list[str]], pno: int
) -> list[_TableCandidate]:
    tables: list[_TableCandidate] = []
    idx = 0
    preceding_plain: list[str] = []
    while idx < len(lines_cells):
        row = lines_cells[idx]
        if len(row) >= 2:
            start = idx
            tbl_rows: list[tuple[str, ...]] = []
            while idx < len(lines_cells) and len(lines_cells[idx]) >= 2:
                tbl_rows.append(tuple(lines_cells[idx]))
                idx += 1
            if (
                len(tbl_rows) >= 2
                or (start <= 1 and pno > 1)
                or (idx == len(lines_cells))
            ):
                tables.append(
                    _TableCandidate(
                        page_number=pno,
                        at_top=(start == 0),
                        at_bottom=(idx == len(lines_cells)),
                        rows=tbl_rows,
                        unit_qualifiers=_extract_unit_qualifiers(preceding_plain),
                    )
                )
        else:
            preceding_plain.append(row[0])
            idx += 1
    return tables


def _merge_cross_page_tables(candidates: list[_TableCandidate]) -> tuple[PdfTable, ...]:
    accs: list[_TableAcc] = []
    for cand in candidates:
        can_link = (
            bool(accs)
            and cand.at_top
            and accs[-1].at_bottom
            and accs[-1].pages[-1] == cand.page_number - 1
            and abs(len(accs[-1].rows[-1]) - len(cand.rows[0])) <= 1
        )
        if can_link:
            cur = accs[-1]
            if cand.page_number not in cur.pages:
                cur.pages.append(cand.page_number)
            cur.rows.extend(cand.rows)
            for q in cand.unit_qualifiers:
                if q not in cur.qualifiers:
                    cur.qualifiers.append(q)
            cur.at_bottom = cand.at_bottom
        else:
            accs.append(
                _TableAcc(
                    table_id=f"tbl-{len(accs) + 1}",
                    pages=[cand.page_number],
                    rows=list(cand.rows),
                    qualifiers=list(cand.unit_qualifiers),
                    at_bottom=cand.at_bottom,
                )
            )
    return tuple(
        PdfTable(
            table_id=a.table_id,
            page_numbers=tuple(a.pages),
            rows=tuple(a.rows),
            unit_qualifiers=tuple(a.qualifiers),
        )
        for a in accs
    )


def _attach_split_continuation_rows(
    all_pages_lines: dict[int, list[list[str]]],
    candidates: list[_TableCandidate],
) -> None:
    for idx in range(len(candidates) - 1):
        cur = candidates[idx]
        nxt = candidates[idx + 1]
        if not cur.at_bottom or nxt.page_number != cur.page_number + 1:
            continue
        p_lines = all_pages_lines.get(nxt.page_number, [])
        if (
            len(p_lines) >= 2
            and len(p_lines[0]) == 1
            and not nxt.at_top
            and p_lines[1] in [list(r) for r in nxt.rows]
        ):
            pad = max(len(cur.rows[-1]) - 1, 1)
            cur.rows.append((*("" for _ in range(pad)), p_lines[0][0]))
            nxt.at_top = True


def _build_pdf_metadata(reader: pypdf.PdfReader, *, owner_perms: bool) -> PdfMetadata:
    try:
        raw_info = reader.metadata
    except _PYPDF_READ_ERRORS:
        raw_info = None
    title = None
    author = None
    subject = None
    extras: list[tuple[str, str]] = []
    if raw_info is not None:
        for k, v in raw_info.items():
            key = str(k).lstrip("/")
            val = " ".join(str(v).split())
            if not val:
                continue
            low = key.lower()
            if low == "title":
                title = val
            elif low == "author":
                author = val
            elif low == "subject":
                subject = val
            else:
                extras.append((key, val))
    declared = PdfDeclaredMetadata(
        title=title, author=author, subject=subject, extra=tuple(extras)
    )
    notices = ("owner_permissions_notice",) if owner_perms else ()
    return PdfMetadata(
        declared=declared, owner_permissions=owner_perms, computed_notices=notices
    )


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
            for c_idx, cell in enumerate(row):
                if c_idx > 0:
                    segments.append(("\t", True))
                segments.append((cell, False))
            struct_lines.append(" | ".join(row) if len(row) >= 2 else row[0])
            if md_lines is not None:
                md_lines.append(
                    "| " + " | ".join(row) + " |" if len(row) >= 2 else row[0]
                )

    md_text = "\n\n".join(md_lines) if md_lines is not None else None
    return segments, "\n".join(struct_lines), md_text


def _non_repeating_digital_chars(
    pages: list[PageRecord], page_lines: dict[int, list[list[str]]]
) -> int:
    if len(pages) < 3:
        return sum(pg.digital_char_count for pg in pages)
    line_pages: Counter[str] = Counter()
    for rows in page_lines.values():
        unique_lines = {" ".join(row) for row in rows if row}
        line_pages.update(unique_lines)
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
    total_chars = sum(pg.digital_char_count for pg in pages)
    non_rep_chars = _non_repeating_digital_chars(pages, page_lines)
    all_dom = all(pg.is_image_dominated for pg in pages)
    if all_dom and non_rep_chars < len(pages) * 100:
        if opts.escalation_policy == "fail_on_unusable":
            return PdfFailure(
                "raster_dominated",
                "PDF consists primarily of raster page images requiring OCR",
            )
        for pg in pages:
            _add_gap(
                scan,
                "image_dominated",
                "Page contains negligible digital text relative to raster coverage",
                location=f"page:{pg.page_number}",
            )
        return "needs_ocr"

    if total_chars == 0:
        if opts.allow_empty_static:
            return "partial" if scan.gaps else "usable"
        if opts.escalation_policy == "fail_on_unusable":
            return PdfFailure("empty_static", "PDF produced no extractable text")
        _add_gap(scan, "empty_static", "PDF produced no extractable text")
        return "partial"

    return "partial" if scan.gaps else "usable"


def _extract_all_pages(
    raw: bytes,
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
            "corrupt_or_empty_document",
            "PDFium failed to open document",
            detail=str(exc),
        )

    pages: list[PageRecord] = []
    page_lines: dict[int, list[list[str]]] = {}
    table_cands: list[_TableCandidate] = []
    try:
        for idx in range(len(pdfium_doc)):
            pno = idx + 1
            cbox = scan.cropboxes_by_page.get(pno, (0.0, 0.0, 612.0, 792.0))
            pg = pdfium_doc[idx]
            try:
                frags, char_cnt = _extract_page_frags(
                    pg, pno, cbox, scan.strikeouts_by_page.get(pno, []), scan
                )
            finally:
                pg.close()
            lines_cells, cands, plain = _layout_page_lines(frags, pno)
            page_lines[pno] = lines_cells
            table_cands.extend(cands)
            pages.append(
                PageRecord(
                    page_number=pno,
                    width_pt=cbox[2] - cbox[0],
                    height_pt=cbox[3] - cbox[1],
                    cropbox=cbox,
                    raster_coverage_ratio=scan.raster_ratio_by_page.get(pno, 0.0),
                    is_image_dominated=scan.image_dom_by_page.get(pno, False),
                    digital_char_count=char_cnt,
                    plain_text=plain,
                )
            )
    finally:
        pdfium_doc.close()
    return pages, page_lines, table_cands


def _load_validated_source(
    source: bytes | str | PathLike[str], options: PdfOptions | None
) -> tuple[PdfOptions, bytes, pypdf.PdfReader, bool, int] | PdfFailure:
    opts = options if options is not None else PdfOptions()
    try:
        with open_regular_source(
            source, max_input_bytes=opts.max_input_bytes
        ) as opened:
            raw = opened.stream.read()
    except SecurityError as exc:
        return _map_security_error(exc.code, exc.reason, exc.detail)
    pre = _open_validated_pdf(raw, opts)
    if isinstance(pre, PdfFailure):
        return pre
    reader, owner_perms, decoded_bytes = pre
    return opts, raw, reader, owner_perms, decoded_bytes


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
            "Embedded PDF file descriptor detached for bounded Hop-2 extraction",
            location=att.locator,
        )
    _scan_pdf_pages(reader, opts, scan)

    extracted = _extract_all_pages(raw, scan)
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
    return PdfDocument(
        outcome=outcome_or_err,
        metadata=_build_pdf_metadata(reader, owner_perms=owner_perms),
        pages=tuple(pages),
        tables=tables,
        plain_reading_order=plain,
        canonical_structured=canonical,
        decoded_stream_bytes=scan.decoded_stream_bytes,
        markdown=md_text,
        text_spans=spans,
        attachments=tuple(att for att, _ in scan.attachments),
        gaps=tuple(scan.gaps),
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
        if att.locator == locator:
            if (
                expected_sha256 is not None
                and att.sha256.lower() != expected_sha256.lower()
            ):
                return PdfFailure(
                    "sha256_mismatch",
                    f"Attachment {locator!r} SHA-256 digest mismatch",
                )
            return payload
    return PdfFailure(
        "artifact_not_found", f"Embedded attachment {locator!r} was not found"
    )
