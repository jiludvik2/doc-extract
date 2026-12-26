"""Bounded pure-Python PDF stream decoders and preflight budget helpers."""

from __future__ import annotations

import re
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, TypeAlias

import pypdf
import pypdf.errors
import pypdf.generic

StreamErrorCode: TypeAlias = Literal[
    "corrupt_or_empty_document",
    "disallowed_pdf_filter",
    "pdf_decoded_budget_exceeded",
]

NON_IMAGE_FILTERS = frozenset(
    {
        "/FlateDecode",
        "/ASCIIHexDecode",
        "/ASCII85Decode",
        "/LZWDecode",
        "/RunLengthDecode",
    }
)
IMAGE_EXTRA_FILTERS = frozenset(
    {"/DCTDecode", "/JPXDecode", "/JBIG2Decode", "/CCITTFaxDecode"}
)
_FILTER_ALIASES: dict[str, str] = {
    "/Fl": "/FlateDecode",
    "/AHx": "/ASCIIHexDecode",
    "/A85": "/ASCII85Decode",
    "/LZW": "/LZWDecode",
    "/RL": "/RunLengthDecode",
    "/DCT": "/DCTDecode",
    "/CCF": "/CCITTFaxDecode",
}

PYPDF_READ_ERRORS = (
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


@dataclass(frozen=True, slots=True)
class StreamPreflightError:
    """Typed stream-decoding or preflight budget error decoupled from PdfFailure."""

    error_code: StreamErrorCode
    reason: str
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class StreamLimits:
    """Decoded-stream byte and filter-chain depth limits for preflight scanning."""

    max_decoded_stream_bytes: int
    max_filter_chain_depth: int


@dataclass(slots=True)
class PreflightState:
    """Tracked decoded byte total and streams deferred for critical-ref checks."""

    decoded_bytes: int
    image_skipped_streams: dict[tuple[int, int], pypdf.generic.StreamObject]


def resolve_indirect(obj: object) -> object:
    """Dereference one pypdf IndirectObject when present."""
    return obj.get_object() if isinstance(obj, pypdf.generic.IndirectObject) else obj


def safe_resolve(obj: object) -> object | None:
    """Dereference one pypdf IndirectObject, returning None on read errors."""
    try:
        return resolve_indirect(obj)
    except PYPDF_READ_ERRORS:
        return None


def to_float(obj: object) -> float:
    """Convert a resolved PDF numeric value to float."""
    val = resolve_indirect(obj)
    return float(val) if isinstance(val, (int, float, str)) else float(str(val))


def budget_error(msg: str, *, detail: str | None = None) -> StreamPreflightError:
    """Construct a decoded-stream budget error."""
    return StreamPreflightError("pdf_decoded_budget_exceeded", msg, detail)


def stream_filters(stream_obj: pypdf.generic.StreamObject) -> list[str]:
    flt = resolve_indirect(stream_obj.get("/Filter"))
    if flt is None:
        return []
    if isinstance(flt, pypdf.generic.ArrayObject):
        raw = [str(resolve_indirect(item)) for item in flt]
    else:
        raw = [str(flt)]
    return [_FILTER_ALIASES.get(name, name) for name in raw]


def _decode_flate_bounded(
    data: bytes, max_allowed: int
) -> bytes | StreamPreflightError:
    dec = zlib.decompressobj()
    try:
        out = dec.decompress(data, max_length=max(max_allowed + 1, 1))
    except zlib.error:
        return (
            budget_error("Corrupt compressed stream exceeds budget")
            if len(data) > max_allowed
            else data
        )
    if dec.unconsumed_tail or len(out) > max_allowed:
        return budget_error("Decoded /FlateDecode stream exceeds byte budget")
    return out


def _decode_asciihex_bounded(
    data: bytes, max_allowed: int
) -> bytes | StreamPreflightError:
    clean = re.sub(rb"\s+", b"", data.split(b">", 1)[0])
    if len(clean) > max_allowed * 2 + 1:
        return budget_error("Decoded /ASCIIHexDecode stream exceeds byte budget")
    if len(clean) % 2 == 1:
        clean += b"0"
    try:
        out = bytes.fromhex(clean.decode("ascii"))
    except ValueError:
        return b""
    return (
        budget_error("Decoded /ASCIIHexDecode stream exceeds budget")
        if len(out) > max_allowed
        else out
    )


def _append_a85_group(
    group: list[int], out: bytearray, max_allowed: int
) -> StreamPreflightError | None:
    if not group:
        return None
    orig_len = len(group)
    if orig_len == 1:
        return StreamPreflightError(
            "corrupt_or_empty_document", "Truncated /ASCII85Decode tuple"
        )
    while len(group) < 5:
        group.append(84)
    val = 0
    for digit in group:
        val = val * 85 + digit
    if val > 0xFFFFFFFF:
        return StreamPreflightError(
            "corrupt_or_empty_document",
            "Invalid /ASCII85Decode tuple exceeds 32-bit range",
        )
    chunk = val.to_bytes(4, "big", signed=False)[: orig_len - 1]
    if len(out) + len(chunk) > max_allowed:
        return budget_error("Decoded /ASCII85Decode stream exceeds byte budget")
    out.extend(chunk)
    group.clear()
    return None


def _decode_ascii85_bounded(
    data: bytes, max_allowed: int
) -> bytes | StreamPreflightError:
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
                return budget_error("Decoded /ASCII85Decode stream exceeds byte budget")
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


def _decode_rle_bounded(data: bytes, max_allowed: int) -> bytes | StreamPreflightError:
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
            return budget_error("Decoded /RunLengthDecode stream exceeds byte budget")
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


def _decode_lzw_bounded(data: bytes, max_allowed: int) -> bytes | StreamPreflightError:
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
            return budget_error("Decoded /LZWDecode stream exceeds byte budget")
        out.extend(entry)
        if prev is not None and len(table) < 4096:
            table.append(prev + entry[:1])
            if len(table) + 1 in (512, 1024, 2048):
                width += 1
        prev = entry
    return bytes(out)


_STREAM_DECODERS: dict[str, Callable[[bytes, int], bytes | StreamPreflightError]] = {
    "/FlateDecode": _decode_flate_bounded,
    "/ASCIIHexDecode": _decode_asciihex_bounded,
    "/ASCII85Decode": _decode_ascii85_bounded,
    "/RunLengthDecode": _decode_rle_bounded,
    "/LZWDecode": _decode_lzw_bounded,
}


def _run_filter_pipeline(
    cur: bytes, filters: list[str], max_allowed: int
) -> bytes | StreamPreflightError:
    for flt in filters:
        decoder = _STREAM_DECODERS.get(flt)
        if decoder is None:
            return StreamPreflightError(
                "disallowed_pdf_filter", f"Disallowed filter: {flt}"
            )
        step = decoder(cur, max_allowed)
        if isinstance(step, StreamPreflightError):
            return step
        cur = step
    return cur


def decode_stream_bounded(
    stream_obj: pypdf.generic.StreamObject,
    filters: list[str],
    max_allowed: int,
) -> bytes | StreamPreflightError:
    """Decode one non-image PDF stream through allowlisted filters within ``max_allowed``."""
    raw_data = getattr(stream_obj, "_data", b"")
    if not isinstance(raw_data, bytes):
        return StreamPreflightError(
            "corrupt_or_empty_document", "Invalid PDF stream buffer"
        )
    if max_allowed < 0 or (not filters and len(raw_data) > max_allowed):
        return budget_error("Decoded non-image PDF stream exceeds decoded byte budget")
    return (
        raw_data
        if not filters
        else _run_filter_pipeline(raw_data, filters, max_allowed)
    )


def _resolve_xml_crypt_parms(
    obj: pypdf.generic.StreamObject,
) -> pypdf.generic.DictionaryObject | bool:
    if "/DecodeParms" not in obj:
        return True
    try:
        parms = resolve_indirect(obj.get("/DecodeParms"))
        if isinstance(parms, pypdf.generic.ArrayObject):
            if len(parms) != 1:
                return False
            parms = resolve_indirect(parms[0])
    except PYPDF_READ_ERRORS:
        return False
    if isinstance(parms, pypdf.generic.NullObject):
        return True
    return parms if isinstance(parms, pypdf.generic.DictionaryObject) else False


def _is_identity_xml_crypt(
    obj: pypdf.generic.StreamObject,
    obj_type: str,
    subtype: str,
    flts: list[str],
    *,
    force_non_image: bool,
) -> bool:
    if (
        force_non_image
        or subtype != "/XML"
        or obj_type not in ("", "/Metadata")
        or flts != ["/Crypt"]
    ):
        return False
    parms = _resolve_xml_crypt_parms(obj)
    if isinstance(parms, bool):
        return parms
    if "/Name" not in parms:
        return True
    try:
        name = resolve_indirect(parms.get("/Name"))
    except PYPDF_READ_ERRORS:
        return False
    return isinstance(name, pypdf.generic.NullObject) or str(name) == "/Identity"


def _validate_single_stream(
    obj: pypdf.generic.StreamObject,
    remaining: int,
    limits: StreamLimits,
    *,
    force_non_image: bool = False,
) -> tuple[int, bool] | StreamPreflightError:
    flts = stream_filters(obj)
    if len(flts) > limits.max_filter_chain_depth:
        return StreamPreflightError(
            "disallowed_pdf_filter", "Filter chain exceeds maximum depth"
        )
    obj_type = str(resolve_indirect(obj.get("/Type")) or "")
    subtype = str(resolve_indirect(obj.get("/Subtype")) or "")
    is_xml_crypt = _is_identity_xml_crypt(
        obj, obj_type, subtype, flts, force_non_image=force_non_image
    )
    if is_xml_crypt:
        flts = []
    is_image_candidate = (
        not force_non_image
        and subtype == "/Image"
        and obj_type not in ("/ObjStm", "/XRef", "/EmbeddedFile")
    )
    allowed = (
        NON_IMAGE_FILTERS | IMAGE_EXTRA_FILTERS
        if is_image_candidate
        else NON_IMAGE_FILTERS
    )
    if any(f not in allowed for f in flts):
        return StreamPreflightError(
            "disallowed_pdf_filter", "Disallowed PDF compression filter"
        )
    if is_image_candidate:
        return 0, True
    decoded = decode_stream_bounded(obj, flts, remaining)
    if isinstance(decoded, StreamPreflightError):
        return decoded
    return len(decoded), is_xml_crypt


def check_filters_and_budget(
    reader: pypdf.PdfReader, limits: StreamLimits
) -> PreflightState | StreamPreflightError:
    """Validate all xref stream filter chains and enforce decoded non-image byte cap."""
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
                    obj, limits.max_decoded_stream_bytes - decoded_total, limits
                )
            except pypdf.errors.LimitReachedError as exc:
                return budget_error("Object stream exceeded budget", detail=str(exc))
            except PYPDF_READ_ERRORS:
                continue
            if isinstance(res, StreamPreflightError):
                return res
            decoded_total += res[0]
            if res[1]:
                skipped[ref_key] = obj
    return PreflightState(decoded_bytes=decoded_total, image_skipped_streams=skipped)


def _embedded_files_root(
    reader: pypdf.PdfReader,
) -> pypdf.generic.DictionaryObject | None:
    try:
        cur: object = reader.trailer
        for key in ("/Root", "/Names", "/EmbeddedFiles"):
            if not isinstance(cur, pypdf.generic.DictionaryObject):
                return None
            cur = resolve_indirect(cur.get(key))
    except PYPDF_READ_ERRORS:
        return None
    return cur if isinstance(cur, pypdf.generic.DictionaryObject) else None


def iter_embedded_filespecs(
    reader: pypdf.PdfReader,
) -> list[tuple[str, pypdf.generic.DictionaryObject]]:
    """Collect ``(fallback_name, filespec_dict)`` pairs from ``/EmbeddedFiles``."""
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
        arr = safe_resolve(node.get("/Names"))
        if isinstance(arr, pypdf.generic.ArrayObject):
            for idx in range(0, len(arr) - 1, 2):
                fspec = safe_resolve(arr[idx + 1])
                if isinstance(fspec, pypdf.generic.DictionaryObject):
                    specs.append((str(safe_resolve(arr[idx]) or ""), fspec))
        kids = safe_resolve(node.get("/Kids"))
        if isinstance(kids, pypdf.generic.ArrayObject):
            for kid in reversed(list(kids)):
                resolved = safe_resolve(kid)
                if isinstance(resolved, pypdf.generic.DictionaryObject):
                    stack.append(resolved)
    return specs


def _add_indirect_ref(item: object, refs: set[tuple[int, int]]) -> None:
    if isinstance(item, pypdf.generic.IndirectObject):
        refs.add((int(item.idnum), int(item.generation or 0)))


def collect_critical_stream_refs(reader: pypdf.PdfReader) -> set[tuple[int, int]]:
    """Collect indirect refs for page ``/Contents`` and ``/EmbeddedFiles`` streams."""
    refs: set[tuple[int, int]] = set()
    for page in reader.pages:
        raw_c = page.raw_get("/Contents") if "/Contents" in page else None
        if isinstance(raw_c, pypdf.generic.IndirectObject) and isinstance(
            resolved := safe_resolve(raw_c), pypdf.generic.ArrayObject
        ):
            raw_c = resolved
        for item in raw_c if isinstance(raw_c, pypdf.generic.ArrayObject) else (raw_c,):
            _add_indirect_ref(item, refs)
    for _, fspec in iter_embedded_filespecs(reader):
        if isinstance(
            ef := safe_resolve(fspec.get("/EF")), pypdf.generic.DictionaryObject
        ):
            for key in ("/UF", "/F"):
                if key in ef:
                    _add_indirect_ref(ef.raw_get(key), refs)
    return refs


def verify_critical_stream_refs(
    reader: pypdf.PdfReader, pre: PreflightState, limits: StreamLimits
) -> int | StreamPreflightError:
    """Force-validate any page-content or attachment stream spoofed as image or XML/Crypt."""
    decoded_total = pre.decoded_bytes
    for ref_key in collect_critical_stream_refs(reader):
        if (spoofed := pre.image_skipped_streams.get(ref_key)) is None:
            continue
        res = _validate_single_stream(
            spoofed,
            limits.max_decoded_stream_bytes - decoded_total,
            limits,
            force_non_image=True,
        )
        if isinstance(res, StreamPreflightError):
            return res
        decoded_total += res[0]
    return decoded_total


def page_contents_bytes(page: pypdf.PageObject, max_bytes: int) -> bytes:
    """Decode and concatenate one page's ``/Contents`` streams up to ``max_bytes``."""
    contents: object = page.get_contents()
    if isinstance(contents, pypdf.generic.ArrayObject):
        parts, used = [], 0
        for item in contents:
            res = resolve_indirect(item)
            if isinstance(res, pypdf.generic.StreamObject):
                chunk = decode_stream_bounded(
                    res, stream_filters(res), max_bytes - used
                )
                if isinstance(chunk, StreamPreflightError):
                    break
                parts.append(chunk)
                used += len(chunk)
        return b"\n".join(parts)
    if isinstance(contents, pypdf.generic.StreamObject):
        chunk = decode_stream_bounded(contents, stream_filters(contents), max_bytes)
        return b"" if isinstance(chunk, StreamPreflightError) else chunk
    return b""
