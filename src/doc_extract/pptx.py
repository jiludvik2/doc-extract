"""Independent read-only PPTX extraction module (slides, charts, Hop-2 pull)."""

from __future__ import annotations

import math
import posixpath
import zipfile
from dataclasses import dataclass, field
from os import PathLike
from typing import BinaryIO, Literal, TypeAlias, assert_never

from lxml import etree

from doc_extract._security.error import SecurityError, SecurityErrorCode
from doc_extract._security.fs import open_regular_source
from doc_extract._security.xml import (
    create_hardened_xml_parser,
    scan_prolog_for_doctype,
)
from doc_extract._security.zip import (
    ZipLimits,
    classify_pk_container,
    normalize_and_validate_entries,
    normalize_entry_name,
    read_verified_zip_member,
    stream_entry_verified,
)

SpanBasis: TypeAlias = Literal["utf8_bytes", "unicode_codepoints"]

PptxFailureCode: TypeAlias = Literal[
    "unsafe_filesystem_path",
    "input_size_exceeded",
    "typed_target_mismatch",
    "disallowed_format",
    "corrupt_or_empty_document",
    "locked_or_unsafe",
    "unsafe_archive_path",
    "unsafe_archive_symlink",
    "duplicate_case_entry",
    "zip_bomb_or_budget_exceeded",
    "forbidden_xml_doctype",
    "empty_static",
    "artifact_not_found",
    "sha256_mismatch",
]

PptxGapCode: TypeAlias = Literal[
    "unextracted_diagram_connectors",
    "suppressed_hidden_slides",
    "embedded_document_not_expanded",
    "empty_static",
]

_PK_MAGICS = (b"PK\x03\x04", b"PK\x05\x06")
_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_PROLOG_SCAN_CAP = 65_536

_P_NS_SET = frozenset(
    {
        "http://schemas.openxmlformats.org/presentationml/2006/main",
        "http://purl.oclc.org/ooxml/presentationml/main",
    }
)
_MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
_REL_NS_SET = frozenset(
    {
        "http://schemas.openxmlformats.org/package/2006/relationships",
        "http://purl.oclc.org/ooxml/package/relationships",
    }
)
_R_NS_SET = frozenset(
    {
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
        "http://purl.oclc.org/ooxml/officeDocument/relationships",
    }
)

_EXT_MEDIA_TYPES: dict[str, str] = {
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xls": "application/vnd.ms-excel",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".pdf": "application/pdf",
    ".bin": "application/octet-stream",
}


@dataclass(frozen=True, slots=True)
class PptxFailure:
    """Typed terminal failure returned by ``extract_pptx`` or ``extract_embedding``."""

    error_code: PptxFailureCode
    reason: str
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class PptxOptions:
    """Extraction options and security bounds for PPTX containers."""

    escalation_policy: Literal["fail_on_unusable", "signal_external_needs"] = (
        "signal_external_needs"
    )
    allow_empty_static: bool = False
    span_basis: SpanBasis = "utf8_bytes"
    max_input_bytes: int = 64 * 1024 * 1024
    max_member_bytes: int = 16 * 1024 * 1024
    max_total_uncompressed_bytes: int = 128 * 1024 * 1024
    max_expansion_ratio: float = 100.0
    ratio_floor_bytes: int = 1024 * 1024
    include_markdown: bool = False


@dataclass(frozen=True, slots=True)
class PptxDeclaredMetadata:
    """Author-declared properties from ``docProps/core.xml`` and ``docProps/app.xml``."""

    title: str | None = None
    author: str | None = None
    declared_slide_count: int | None = None


@dataclass(frozen=True, slots=True)
class PptxMetadata:
    """Isolated declared metadata and staleness telemetry for PPTX decks."""

    declared: PptxDeclaredMetadata = PptxDeclaredMetadata()
    computed_notices: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PptxChart:
    """Native DrawingML chart title, categories, and data series."""

    chart_part: str
    title: str | None
    categories: tuple[str, ...]
    series: tuple[tuple[str, tuple[str, ...]], ...]


@dataclass(frozen=True, slots=True)
class PptxSlide:
    """Slide storage record preserving hidden flag, display label, charts, and notes."""

    index: int
    display_label: str | None
    is_hidden: bool
    body_blocks: tuple[str, ...]
    tables: tuple[tuple[tuple[str, ...], ...], ...]
    notes: str | None
    charts: tuple[PptxChart, ...] = ()
    paired_icon_count: int = 0
    comments: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PptxMaster:
    """Slide master boilerplate isolated from slide-authored body text."""

    name: str
    boilerplate_blocks: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PptxEmbedding:
    """Flat single-hop descriptor for an embedded file under ``ppt/embeddings/``."""

    locator: str
    media_type: str
    size_bytes: int
    sha256: str


@dataclass(frozen=True, slots=True)
class PptxGap:
    """Coverage gap emitted for connectors, hidden slides, embeddings, or empty."""

    code: PptxGapCode
    message: str
    location: str | None = None
    count: int | None = None


@dataclass(frozen=True, slots=True)
class PptxSpan:
    """Source-content span offset indexing ``PptxDeck.plain_reading_order``."""

    start: int
    end: int
    basis: SpanBasis


@dataclass(frozen=True, slots=True)
class PptxDeck:
    """Extracted PPTX deck with slide records, masters, charts, and spans."""

    outcome: Literal["usable", "partial"]
    metadata: PptxMetadata
    computed_slide_count: int
    slides: tuple[PptxSlide, ...]
    masters: tuple[PptxMaster, ...]
    plain_reading_order: str
    canonical_structured: str
    markdown: str | None
    text_spans: tuple[PptxSpan, ...]
    embeddings: tuple[PptxEmbedding, ...]
    gaps: tuple[PptxGap, ...]


_SLIDE_CY_DEFAULT = 6_858_000


@dataclass(slots=True)
class _PptxPackageState:
    xml_by_fold: dict[str, bytes] = field(default_factory=dict)
    embeddings: list[PptxEmbedding] = field(default_factory=list)
    has_underline_fill: bool = False
    connector_or_diagram_count: int = 0
    slide_cy: int = _SLIDE_CY_DEFAULT


_Xfrm: TypeAlias = tuple[float, float, float, float]
_IDENTITY_XFRM: _Xfrm = (0.0, 0.0, 1.0, 1.0)
_Y_BAND_EMU = 180_000


@dataclass(slots=True)
class _SlideAccum:
    body_blocks: list[str] = field(default_factory=list)
    tables: list[tuple[tuple[str, ...], ...]] = field(default_factory=list)
    display_label: str | None = None
    paired_icon_count: int = 0
    positioned_blocks: list[tuple[int, int, int, int, list[str]]] = field(
        default_factory=list
    )
    has_positioned_shape: bool = False
    active_group_idx: int | None = None


def _map_security_error(
    code: SecurityErrorCode, reason: str, detail: str | None
) -> PptxFailure:
    mapped: PptxFailureCode
    match code:
        case (
            "unsafe_filesystem_path"
            | "input_size_exceeded"
            | "zip_bomb_or_budget_exceeded"
            | "unsafe_archive_path"
            | "unsafe_archive_symlink"
            | "duplicate_case_entry"
            | "locked_or_unsafe"
            | "forbidden_xml_doctype"
            | "artifact_not_found"
            | "sha256_mismatch" as same_code
        ):
            mapped = same_code
        case "corrupt_or_empty_archive":
            mapped = "corrupt_or_empty_document"
        case _:
            assert_never(code)
    return PptxFailure(mapped, reason, detail)


def _split_tag(tag: object) -> tuple[str, str]:
    if not isinstance(tag, str):
        return ("", "")
    if tag.startswith("{") and "}" in tag:
        ns, local = tag[1:].split("}", 1)
        return ns, local
    return ("", tag)


def _get_rel_id(el: etree._Element) -> str:
    for r_ns in _R_NS_SET:
        val = el.attrib.get(f"{{{r_ns}}}id")
        if val:
            return val
    return el.attrib.get("id", "")


def _build_spans(
    segments: list[tuple[str, bool]], basis: SpanBasis
) -> tuple[str, tuple[PptxSpan, ...]]:
    parts: list[str] = []
    spans: list[PptxSpan] = []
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
            spans.append(PptxSpan(start=cursor, end=end, basis=basis))
        cursor = end
    return "".join(parts), tuple(spans)


def _check_pptx_prefix(head: bytes, byte_length: int) -> PptxFailure | None:
    if byte_length == 0:
        return PptxFailure("corrupt_or_empty_document", "Empty PPTX input")
    if head.startswith(_OLE2_MAGIC):
        return PptxFailure(
            "disallowed_format",
            "Legacy OLE2 .ppt binary format is disallowed for doc_extract.pptx",
        )
    if not head.startswith(_PK_MAGICS):
        return PptxFailure(
            "typed_target_mismatch",
            "Input does not start with a PK archive signature",
        )
    return None


def _pptx_zip_limits(opts: PptxOptions) -> ZipLimits:
    return ZipLimits(
        max_entries=10_000,
        max_total_uncompressed_bytes=opts.max_total_uncompressed_bytes,
        max_member_bytes=opts.max_member_bytes,
        max_expansion_ratio=opts.max_expansion_ratio,
        ratio_floor_bytes=opts.ratio_floor_bytes,
        max_input_bytes=opts.max_input_bytes,
    )


def _media_type_for_embedding(locator: str) -> str:
    ext = posixpath.splitext(locator.lower())[1]
    return _EXT_MEDIA_TYPES.get(ext, "application/octet-stream")


def _load_pptx_package(
    stream: BinaryIO, opts: PptxOptions
) -> _PptxPackageState | PptxFailure:
    limits = _pptx_zip_limits(opts)
    state = _PptxPackageState()
    total_bytes = 0
    with zipfile.ZipFile(stream, mode="r") as zf:
        kind = classify_pk_container(zf, max_entries=limits.max_entries)
        if kind == "disallowed_macro":
            return PptxFailure(
                "disallowed_format",
                "Macro-enabled PowerPoint container (.pptm) is disallowed",
            )
        if kind != "pptx":
            return PptxFailure(
                "typed_target_mismatch",
                f"PK container classified as '{kind}', expected 'pptx'",
            )
        entries = normalize_and_validate_entries(zf, max_entries=limits.max_entries)
        for entry in entries:
            if entry.normalized_name.endswith("/") or entry.info.is_dir():
                continue
            folded = entry.normalized_name.casefold()
            need_bytes = folded.endswith((".xml", ".rels"))
            res = stream_entry_verified(
                zf, entry.info, limits=limits, collect_bytes=need_bytes
            )
            total_bytes += res.size_bytes
            if total_bytes > opts.max_total_uncompressed_bytes:
                return PptxFailure(
                    "zip_bomb_or_budget_exceeded",
                    f"Cumulative PPTX bytes {total_bytes} exceeds cap "
                    f"{opts.max_total_uncompressed_bytes}",
                )
            if need_bytes:
                raw_part = res.content or b""
                if not raw_part:
                    return PptxFailure(
                        "corrupt_or_empty_document",
                        f"Empty XML part '{res.normalized_name}'",
                    )
                scan_prolog_for_doctype(raw_part[:_PROLOG_SCAN_CAP])
                state.xml_by_fold[folded] = raw_part
            elif folded.startswith("ppt/embeddings/"):
                state.embeddings.append(
                    PptxEmbedding(
                        locator=res.normalized_name,
                        media_type=_media_type_for_embedding(res.normalized_name),
                        size_bytes=res.size_bytes,
                        sha256=res.sha256,
                    )
                )
    state.embeddings.sort(key=lambda item: item.locator)
    return state


def _parse_part_xml(raw: bytes, part_name: str) -> etree._Element | PptxFailure:
    try:
        root = etree.fromstring(raw, parser=create_hardened_xml_parser())
    except etree.XMLSyntaxError as exc:
        return PptxFailure(
            "corrupt_or_empty_document",
            f"Malformed XML in '{part_name}'",
            detail=str(exc),
        )
    if root.getroottree().docinfo.doctype:
        return PptxFailure(
            "forbidden_xml_doctype",
            f"Forbidden DOCTYPE in '{part_name}'",
        )
    return root


def _resolve_ooxml_target(base_part: str, target: str) -> str:
    cleaned = target.replace("\\", "/")
    if cleaned.startswith("/"):
        return cleaned.lstrip("/")
    return posixpath.normpath(posixpath.join(posixpath.dirname(base_part), cleaned))


def _parse_rels(state: _PptxPackageState, part_path: str) -> dict[str, tuple[str, str]]:
    idx = part_path.rfind("/")
    rels_path = (
        f"{part_path[:idx]}/_rels/{part_path[idx + 1 :]}.rels"
        if idx >= 0
        else f"_rels/{part_path}.rels"
    )
    raw = state.xml_by_fold.get(rels_path.casefold())
    if raw is None:
        return {}
    root = _parse_part_xml(raw, rels_path)
    if isinstance(root, PptxFailure):
        return {}
    out: dict[str, tuple[str, str]] = {}
    for rel in root:
        ns, local = _split_tag(rel.tag)
        if local != "Relationship" or (ns and ns not in _REL_NS_SET):
            continue
        if rel.attrib.get("TargetMode") == "External":
            continue
        rid = rel.attrib.get("Id", "")
        rtype = rel.attrib.get("Type", "")
        target = rel.attrib.get("Target", "")
        if rid and target:
            out[rid] = (rtype, _resolve_ooxml_target(part_path, target))
    return out


def _parse_core_props(state: _PptxPackageState) -> tuple[str | None, str | None]:
    core_raw = state.xml_by_fold.get("docprops/core.xml")
    if core_raw is None:
        return (None, None)
    core_root = _parse_part_xml(core_raw, "docProps/core.xml")
    if isinstance(core_root, PptxFailure):
        return (None, None)
    fields: dict[str, str] = {}
    for child in core_root:
        _, local = _split_tag(child.tag)
        if child.text and child.text.strip():
            fields[local] = child.text.strip()
    return (fields.get("title"), fields.get("creator"))


def _parse_app_slide_count(state: _PptxPackageState) -> int | None:
    app_raw = state.xml_by_fold.get("docprops/app.xml")
    if app_raw is None:
        return None
    app_root = _parse_part_xml(app_raw, "docProps/app.xml")
    if isinstance(app_root, PptxFailure):
        return None
    for child in app_root:
        if _split_tag(child.tag)[1] == "Slides" and child.text:
            txt = child.text.strip()
            return int(txt) if txt.isdigit() else None
    return None


def _parse_declared_metadata(state: _PptxPackageState) -> PptxDeclaredMetadata:
    title, author = _parse_core_props(state)
    return PptxDeclaredMetadata(
        title=title,
        author=author,
        declared_slide_count=_parse_app_slide_count(state),
    )


def _extract_paragraphs(
    container: etree._Element, state: _PptxPackageState
) -> list[str]:
    paragraphs: list[str] = []
    for p_el in container.iter():
        if _split_tag(p_el.tag)[1] != "p":
            continue
        run_parts: list[str] = []
        for sub in p_el.iter():
            local = _split_tag(sub.tag)[1]
            if local == "uFill":
                state.has_underline_fill = True
            elif local == "t" and sub.text:
                run_parts.append(sub.text)
            elif local == "br":
                run_parts.append("\n")
        cleaned = " ".join("".join(run_parts).split())
        if cleaned:
            paragraphs.append(cleaned)
    return paragraphs


def _extract_table_el(
    tbl_el: etree._Element, state: _PptxPackageState
) -> tuple[tuple[str, ...], ...]:
    rows: list[tuple[str, ...]] = []
    for child in tbl_el:
        if _split_tag(child.tag)[1] != "tr":
            continue
        cells: list[str] = []
        for tc in child:
            if _split_tag(tc.tag)[1] != "tc":
                continue
            parts = _extract_paragraphs(tc, state)
            cells.append(" ".join(parts))
        if cells:
            rows.append(tuple(cells))
    return tuple(rows)


def _extract_graphic_frame_tables(
    node: etree._Element, state: _PptxPackageState, acc: _SlideAccum
) -> None:
    for tbl_el in node.iter():
        if _split_tag(tbl_el.tag)[1] == "tbl":
            tbl = _extract_table_el(tbl_el, state)
            if tbl:
                acc.tables.append(tbl)


def _has_pptx_mc_content(branch: etree._Element) -> bool:
    return any(
        (
            _split_tag(sub.tag)[1] == "t"
            and sub.text is not None
            and bool(sub.text.strip())
        )
        or _split_tag(sub.tag)[1] == "tbl"
        for sub in branch.iter()
    )


def _read_xfrm_pair(
    xfrm_el: etree._Element, local: str, attr_a: str, attr_b: str
) -> tuple[float, float] | None:
    sub = next((c for c in xfrm_el if _split_tag(c.tag)[1] == local), None)
    if sub is None:
        return None
    raw_a = sub.attrib.get(attr_a)
    raw_b = sub.attrib.get(attr_b)
    if raw_a is None or raw_b is None:
        return None
    try:
        va, vb = float(raw_a), float(raw_b)
    except ValueError:
        return None
    if not (math.isfinite(va) and math.isfinite(vb)):
        return None
    return va, vb


def _compose_group_xfrm(parent: _Xfrm, grp_el: etree._Element) -> _Xfrm:
    grp_pr = next((c for c in grp_el if _split_tag(c.tag)[1] == "grpSpPr"), None)
    if grp_pr is None:
        return parent
    xfrm = next((c for c in grp_pr if _split_tag(c.tag)[1] == "xfrm"), None)
    if xfrm is None:
        return parent
    off = _read_xfrm_pair(xfrm, "off", "x", "y") or (0.0, 0.0)
    ext = _read_xfrm_pair(xfrm, "ext", "cx", "cy")
    ch_off = _read_xfrm_pair(xfrm, "chOff", "x", "y") or (0.0, 0.0)
    ch_ext = _read_xfrm_pair(xfrm, "chExt", "cx", "cy")
    rx = (
        (ext[0] / ch_ext[0])
        if (ext and ch_ext and ext[0] > 0 and ch_ext[0] > 0)
        else 1.0
    )
    ry = (
        (ext[1] / ch_ext[1])
        if (ext and ch_ext and ext[1] > 0 and ch_ext[1] > 0)
        else 1.0
    )
    px, py, psx, psy = parent
    composed: _Xfrm = (
        px + psx * (off[0] - ch_off[0] * rx),
        py + psy * (off[1] - ch_off[1] * ry),
        psx * rx,
        psy * ry,
    )
    return composed if all(math.isfinite(v) for v in composed) else parent


def _shape_visual_key(
    sp_el: etree._Element,
    xfrm: _Xfrm,
    xml_index: int,
    *,
    group_idx: int | None = None,
    slide_cy: int = _SLIDE_CY_DEFAULT,
) -> tuple[int, int, int, int, bool]:
    sp_pr = next((c for c in sp_el if _split_tag(c.tag)[1] == "spPr"), None)
    xfrm_el = (
        next((c for c in sp_pr if _split_tag(c.tag)[1] == "xfrm"), None)
        if sp_pr is not None
        else None
    )
    off = _read_xfrm_pair(xfrm_el, "off", "x", "y") if xfrm_el is not None else None
    if off is not None:
        px, py, psx, psy = xfrm
        fx = px + psx * off[0]
        fy = py + psy * off[1]
        if math.isfinite(fx) and math.isfinite(fy):
            gx = round(fx)
            gy = round(fy)
            if gy >= (slide_cy * 85) // 100:
                return (2, gy // _Y_BAND_EMU, gx, xml_index, True)
            if gy < (slide_cy * 14) // 100:
                return (0, gy // _Y_BAND_EMU, gx, xml_index, True)
            if group_idx is not None:
                return (1, group_idx, gy // _Y_BAND_EMU, gx, True)
            return (1, xml_index, 0, 0, True)
    ph_type = ""
    for el in sp_el.iter():
        if _split_tag(el.tag)[1] == "ph":
            ph_type = el.attrib.get("type", "")
            break
    prio = (
        0
        if ph_type in ("title", "ctrTitle", "subTitle")
        else (2 if ph_type in ("ftr", "dt") else 1)
    )
    return (
        prio,
        xml_index if prio == 1 else 0,
        0,
        0 if prio == 1 else xml_index,
        False,
    )


def _walk_mc_branch(
    node: etree._Element,
    state: _PptxPackageState,
    acc: _SlideAccum,
    *,
    is_slide: bool,
    xfrm: _Xfrm = _IDENTITY_XFRM,
) -> None:
    choice = next((c for c in node if _split_tag(c.tag) == (_MC_NS, "Choice")), None)
    fallback = next(
        (c for c in node if _split_tag(c.tag) == (_MC_NS, "Fallback")), None
    )
    if choice is not None and (_has_pptx_mc_content(choice) or fallback is None):
        branch: etree._Element | None = choice
    else:
        branch = fallback
    if branch is not None:
        for sub in branch:
            _walk_sp_tree(sub, state, acc, is_slide=is_slide, xfrm=xfrm)


def _walk_sp_tree(
    node: etree._Element,
    state: _PptxPackageState,
    acc: _SlideAccum,
    *,
    is_slide: bool,
    xfrm: _Xfrm = _IDENTITY_XFRM,
) -> None:
    ns, local = _split_tag(node.tag)
    if ns == _MC_NS and local == "AlternateContent":
        _walk_mc_branch(node, state, acc, is_slide=is_slide, xfrm=xfrm)
        return
    if local in ("spTree", "grpSp"):
        prev_grp = acc.active_group_idx
        if local == "grpSp" and acc.active_group_idx is None:
            acc.active_group_idx = len(acc.positioned_blocks)
        child_xfrm = _compose_group_xfrm(xfrm, node) if local == "grpSp" else xfrm
        try:
            for child in node:
                _walk_sp_tree(child, state, acc, is_slide=is_slide, xfrm=child_xfrm)
        finally:
            acc.active_group_idx = prev_grp
    elif local == "sp":
        _process_shape(node, state, acc, is_slide=is_slide, xfrm=xfrm)
    elif local == "graphicFrame":
        _extract_graphic_frame_tables(node, state, acc)
    elif local == "cxnSp" and is_slide:
        state.connector_or_diagram_count += 1
    elif local == "pic":
        acc.paired_icon_count += sum(
            1 for el in node.iter() if _split_tag(el.tag)[1] == "svgBlip"
        )


def _process_shape(
    sp_el: etree._Element,
    state: _PptxPackageState,
    acc: _SlideAccum,
    *,
    is_slide: bool,
    xfrm: _Xfrm = _IDENTITY_XFRM,
) -> None:
    if is_slide and any(_split_tag(el.tag)[1] == "custGeom" for el in sp_el.iter()):
        state.connector_or_diagram_count += 1
    is_slide_num = False
    for el in sp_el.iter():
        if _split_tag(el.tag)[1] == "ph" and el.attrib.get("type") == "sldNum":
            is_slide_num = True
            break
    tx_body = next((c for c in sp_el if _split_tag(c.tag)[1] == "txBody"), None)
    if tx_body is None:
        return
    blocks = _extract_paragraphs(tx_body, state)
    if not blocks:
        return
    if is_slide_num and acc.display_label is None:
        acc.display_label = blocks[0]
        return
    if is_slide:
        prio, y_band, x_emu, xml_idx, is_pos = _shape_visual_key(
            sp_el,
            xfrm,
            len(acc.positioned_blocks),
            group_idx=acc.active_group_idx,
            slide_cy=state.slide_cy,
        )
        if is_pos:
            acc.has_positioned_shape = True
        acc.positioned_blocks.append((prio, y_band, x_emu, xml_idx, blocks))
        return
    acc.body_blocks.extend(blocks)


def _extract_chart(chart_path: str, state: _PptxPackageState) -> PptxChart | None:
    raw = state.xml_by_fold.get(chart_path.casefold())
    if raw is None:
        return None
    root = _parse_part_xml(raw, chart_path)
    if isinstance(root, PptxFailure):
        return None

    title_el = next(
        (el for el in root.iter() if _split_tag(el.tag)[1] == "title"), None
    )
    title_parts = (
        [
            t.text.strip()
            for t in title_el.iter()
            if _split_tag(t.tag)[1] == "t" and t.text and t.text.strip()
        ]
        if title_el is not None
        else []
    )
    chart_title = " ".join(title_parts) if title_parts else None

    categories: list[str] = []
    series_list: list[tuple[str, tuple[str, ...]]] = []
    for idx, ser in enumerate(
        (el for el in root.iter() if _split_tag(el.tag)[1] == "ser"), start=1
    ):
        ser_name = f"Series {idx}"
        tx_el = next((c for c in ser if _split_tag(c.tag)[1] == "tx"), None)
        if tx_el is not None:
            tx_vals = [
                v.text.strip()
                for v in tx_el.iter()
                if _split_tag(v.tag)[1] == "v" and v.text and v.text.strip()
            ]
            if tx_vals:
                ser_name = tx_vals[0]

        if not categories:
            cat_el = next((c for c in ser if _split_tag(c.tag)[1] == "cat"), None)
            if cat_el is not None:
                categories.extend(
                    v.text.strip()
                    for v in cat_el.iter()
                    if _split_tag(v.tag)[1] == "v" and v.text and v.text.strip()
                )

        vals: list[str] = []
        for sub in ser:
            if _split_tag(sub.tag)[1] in ("val", "yVal"):
                vals.extend(
                    v.text.strip()
                    for v in sub.iter()
                    if _split_tag(v.tag)[1] == "v" and v.text and v.text.strip()
                )
        series_list.append((ser_name, tuple(vals)))

    return PptxChart(
        chart_part=chart_path,
        title=chart_title,
        categories=tuple(categories),
        series=tuple(series_list),
    )


def _extract_notes(notes_path: str, state: _PptxPackageState) -> str | None:
    raw = state.xml_by_fold.get(notes_path.casefold())
    if raw is None:
        return None
    root = _parse_part_xml(raw, notes_path)
    if isinstance(root, PptxFailure):
        return None
    sp_tree = next(
        (el for el in root.iter() if _split_tag(el.tag)[1] == "spTree"), None
    )
    if sp_tree is None:
        return None
    acc = _SlideAccum()
    _walk_sp_tree(sp_tree, state, acc, is_slide=False)
    lines = list(acc.body_blocks)
    for tbl in acc.tables:
        lines.extend("\t".join(row) for row in tbl)
    return "\n".join(lines) if lines else None


def _extract_masters(
    pres_root: etree._Element,
    pres_rels: dict[str, tuple[str, str]],
    state: _PptxPackageState,
) -> tuple[PptxMaster, ...] | PptxFailure:
    masters: list[PptxMaster] = []
    for child in pres_root:
        if _split_tag(child.tag)[1] != "sldMasterIdLst":
            continue
        for ref in child:
            if _split_tag(ref.tag)[1] != "sldMasterId":
                continue
            rid = _get_rel_id(ref)
            if not rid or rid not in pres_rels:
                continue
            m_path = pres_rels[rid][1]
            raw = state.xml_by_fold.get(m_path.casefold())
            if raw is None:
                continue
            m_root = _parse_part_xml(raw, m_path)
            if isinstance(m_root, PptxFailure):
                return m_root
            sp_tree = next(
                (el for el in m_root.iter() if _split_tag(el.tag)[1] == "spTree"), None
            )
            acc = _SlideAccum()
            if sp_tree is not None:
                _walk_sp_tree(sp_tree, state, acc, is_slide=False)
            blocks = list(acc.body_blocks)
            for tbl in acc.tables:
                blocks.extend("\t".join(row) for row in tbl)
            masters.append(
                PptxMaster(
                    name=posixpath.basename(m_path),
                    boilerplate_blocks=tuple(blocks),
                )
            )
    return tuple(masters)


def _extract_slide_comments(comments_path: str, state: _PptxPackageState) -> list[str]:
    raw = state.xml_by_fold.get(comments_path.casefold())
    if raw is None:
        return []
    root = _parse_part_xml(raw, comments_path)
    if isinstance(root, PptxFailure):
        return []
    out: list[str] = []
    for el in root.iter():
        if _split_tag(el.tag)[1] == "text" and el.text:
            cleaned = " ".join(el.text.split())
            if cleaned:
                out.append(cleaned)
    return out


def _collect_slide_relations(
    slide_path: str, state: _PptxPackageState
) -> tuple[list[str], list[PptxChart], list[str]]:
    notes_parts: list[str] = []
    charts: list[PptxChart] = []
    comments: list[str] = []
    for rtype, target in _parse_rels(state, slide_path).values():
        if rtype.endswith("/notesSlide"):
            if ntxt := _extract_notes(target, state):
                notes_parts.append(ntxt)
        elif rtype.endswith("/chart"):
            if (chart := _extract_chart(target, state)) is not None:
                charts.append(chart)
        elif rtype.endswith("/comments"):
            comments.extend(_extract_slide_comments(target, state))
        elif rtype.endswith("/diagramData"):
            state.connector_or_diagram_count += 1
    return notes_parts, charts, comments


def _extract_single_slide(
    index: int,
    slide_path: str,
    state: _PptxPackageState,
) -> PptxSlide | PptxFailure | None:
    raw = state.xml_by_fold.get(slide_path.casefold())
    if raw is None:
        return None
    sroot = _parse_part_xml(raw, slide_path)
    if isinstance(sroot, PptxFailure):
        return sroot
    is_hidden = sroot.attrib.get("show") == "0"
    sp_tree = next(
        (el for el in sroot.iter() if _split_tag(el.tag)[1] == "spTree"), None
    )
    acc = _SlideAccum()
    if sp_tree is not None:
        _walk_sp_tree(sp_tree, state, acc, is_slide=True)
    if acc.positioned_blocks:
        entries = (
            sorted(acc.positioned_blocks, key=lambda e: (e[0], e[1], e[2], e[3]))
            if acc.has_positioned_shape
            else acc.positioned_blocks
        )
        for _, _, _, _, blocks in entries:
            acc.body_blocks.extend(blocks)

    notes_parts, charts, comments = _collect_slide_relations(slide_path, state)
    return PptxSlide(
        index=index,
        display_label=acc.display_label,
        is_hidden=is_hidden,
        body_blocks=tuple(acc.body_blocks),
        tables=tuple(acc.tables),
        notes="\n".join(notes_parts) if notes_parts else None,
        charts=tuple(charts),
        paired_icon_count=acc.paired_icon_count,
        comments=tuple(comments),
    )


def _has_dangling_section_list(
    pres_root: etree._Element, active_slide_ids: set[str]
) -> bool:
    for el in pres_root.iter():
        if _split_tag(el.tag)[1] != "sectionLst":
            continue
        for sub in el.iter():
            if _split_tag(sub.tag)[1] == "sldId":
                sid = sub.attrib.get("id", "")
                if sid and sid not in active_slide_ids:
                    return True
    return False


def _slide_text_parts(slide: PptxSlide) -> list[str]:
    slide_parts: list[str] = list(slide.body_blocks)
    for tbl in slide.tables:
        slide_parts.extend("\t".join(row) for row in tbl)
    for chart in slide.charts:
        if chart.title:
            slide_parts.append(chart.title)
        if chart.categories:
            slide_parts.append("\t".join(chart.categories))
        for sname, svals in chart.series:
            slide_parts.append(f"{sname}\t" + "\t".join(svals))
    if slide.notes:
        slide_parts.append(slide.notes)
    slide_parts.extend(slide.comments)
    return slide_parts


def _project_visible_slides(
    slides: tuple[PptxSlide, ...], opts: PptxOptions
) -> tuple[list[tuple[str, bool]], str, str | None]:
    segments: list[tuple[str, bool]] = []
    structured_lines: list[str] = []
    md_lines: list[str] | None = [] if opts.include_markdown else None

    for slide in slides:
        if slide.is_hidden:
            continue
        banner = f"[Slide {slide.index}]\n"
        if segments:
            segments.append(("\n\n", True))
        segments.append((banner, True))
        structured_lines.append(f"[Slide {slide.index}]")
        if md_lines is not None:
            md_lines.append(f"## Slide {slide.index}")

        for idx, line in enumerate(_slide_text_parts(slide)):
            if idx > 0:
                segments.append(("\n", False))
            segments.append((line, False))
            structured_lines.append(line)
            if md_lines is not None:
                md_lines.append(line)

    md_text = "\n\n".join(md_lines) if md_lines is not None else None
    return segments, "\n".join(structured_lines), md_text


def _build_master_projection(
    masters: tuple[PptxMaster, ...], opts: PptxOptions
) -> tuple[list[tuple[str, bool]], str, str | None]:
    segments: list[tuple[str, bool]] = []
    structured_lines: list[str] = []
    md_lines: list[str] | None = [] if opts.include_markdown else None
    for master in masters:
        if not master.boilerplate_blocks:
            continue
        if segments:
            segments.append(("\n\n", True))
        segments.append((f"[Master {master.name}]\n", True))
        structured_lines.append(f"[Master {master.name}]")
        if md_lines is not None:
            md_lines.append(f"## Master: {master.name}")
        for idx, blk in enumerate(master.boilerplate_blocks):
            if idx > 0:
                segments.append(("\n", False))
            segments.append((blk, False))
            structured_lines.append(blk)
            if md_lines is not None:
                md_lines.append(blk)
    md_text = "\n\n".join(md_lines) if md_lines is not None else None
    return segments, "\n".join(structured_lines), md_text


def _handle_zero_slides(
    masters: tuple[PptxMaster, ...],
    meta: PptxMetadata,
    state: _PptxPackageState,
    opts: PptxOptions,
) -> PptxDeck | PptxFailure:
    if not opts.allow_empty_static and opts.escalation_policy == "fail_on_unusable":
        return PptxFailure("empty_static", "Presentation contains zero slides")

    gaps: list[PptxGap] = []
    if state.embeddings:
        gaps.append(
            PptxGap(
                code="embedded_document_not_expanded",
                message=(
                    f"Presentation contains {len(state.embeddings)} unexpanded "
                    "embedding(s) under ppt/embeddings/"
                ),
                count=len(state.embeddings),
            )
        )

    if not opts.allow_empty_static:
        gaps.append(
            PptxGap(code="empty_static", message="Presentation contains zero slides")
        )
        return PptxDeck(
            outcome="partial",
            metadata=meta,
            computed_slide_count=0,
            slides=(),
            masters=masters,
            plain_reading_order="",
            canonical_structured="",
            markdown="" if opts.include_markdown else None,
            text_spans=(),
            embeddings=tuple(state.embeddings),
            gaps=tuple(gaps),
        )

    segments, structured, md_text = _build_master_projection(masters, opts)
    plain, spans = _build_spans(segments, opts.span_basis)
    return PptxDeck(
        outcome="partial" if gaps else "usable",
        metadata=meta,
        computed_slide_count=0,
        slides=(),
        masters=masters,
        plain_reading_order=plain,
        canonical_structured=structured,
        markdown=md_text,
        text_spans=spans,
        embeddings=tuple(state.embeddings),
        gaps=tuple(gaps),
    )


def _collect_pptx_gaps(
    slides: tuple[PptxSlide, ...], state: _PptxPackageState
) -> list[PptxGap]:
    gaps: list[PptxGap] = []
    hidden_count = sum(1 for s in slides if s.is_hidden)
    if hidden_count > 0:
        gaps.append(
            PptxGap(
                code="suppressed_hidden_slides",
                message=(
                    f'Excluded {hidden_count} show="0" hidden slide(s) from default views'
                ),
                count=hidden_count,
            )
        )
    if state.connector_or_diagram_count > 0:
        gaps.append(
            PptxGap(
                code="unextracted_diagram_connectors",
                message=(
                    f"Presentation contains {state.connector_or_diagram_count} "
                    "connector/SmartArt/custom-geometry element(s)"
                ),
                count=state.connector_or_diagram_count,
            )
        )
    if state.embeddings:
        gaps.append(
            PptxGap(
                code="embedded_document_not_expanded",
                message=(
                    f"Presentation contains {len(state.embeddings)} unexpanded "
                    "embedding(s) under ppt/embeddings/"
                ),
                count=len(state.embeddings),
            )
        )
    return gaps


def _build_pptx_metadata(
    pres_root: etree._Element,
    active_ids: set[str],
    computed_slide_count: int,
    state: _PptxPackageState,
) -> PptxMetadata:
    declared = _parse_declared_metadata(state)
    notices: list[str] = []
    if (
        declared.declared_slide_count is not None
        and declared.declared_slide_count != computed_slide_count
    ):
        notices.append("stale_app_xml")
    if _has_dangling_section_list(pres_root, active_ids):
        notices.append("dangling_section_list")
    if state.has_underline_fill:
        notices.append("underline_color_fill")
    return PptxMetadata(declared=declared, computed_notices=tuple(notices))


def _parse_slide_cy(pres_root: etree._Element) -> int:
    sld_sz = next((c for c in pres_root if _split_tag(c.tag)[1] == "sldSz"), None)
    if sld_sz is not None and (cy_raw := sld_sz.attrib.get("cy")):
        try:
            cy_val = int(cy_raw)
        except ValueError:
            return _SLIDE_CY_DEFAULT
        if 1 <= cy_val <= 100_000_000:
            return cy_val
    return _SLIDE_CY_DEFAULT


def _assemble_pptx_deck(
    state: _PptxPackageState,
    opts: PptxOptions,
) -> PptxDeck | PptxFailure:
    pres_raw = state.xml_by_fold.get("ppt/presentation.xml")
    if pres_raw is None:
        return PptxFailure(
            "typed_target_mismatch", "Missing required ppt/presentation.xml part"
        )
    pres_root = _parse_part_xml(pres_raw, "ppt/presentation.xml")
    if isinstance(pres_root, PptxFailure):
        return pres_root
    state.slide_cy = _parse_slide_cy(pres_root)

    pres_rels = _parse_rels(state, "ppt/presentation.xml")
    masters = _extract_masters(pres_root, pres_rels, state)
    if isinstance(masters, PptxFailure):
        return masters

    sld_id_lst = next(
        (c for c in pres_root if _split_tag(c.tag)[1] == "sldIdLst"), None
    )
    sld_refs = (
        [c for c in sld_id_lst if _split_tag(c.tag)[1] == "sldId"]
        if sld_id_lst is not None
        else []
    )
    computed_slide_count = len(sld_refs)
    active_ids = {ref.attrib.get("id", "") for ref in sld_refs if ref.attrib.get("id")}
    if computed_slide_count == 0:
        early_meta = _build_pptx_metadata(pres_root, active_ids, 0, state)
        return _handle_zero_slides(masters, early_meta, state, opts)

    slides: list[PptxSlide] = []
    for idx, ref in enumerate(sld_refs, start=1):
        rid = _get_rel_id(ref)
        if not rid or rid not in pres_rels:
            continue
        slide_or_err = _extract_single_slide(idx, pres_rels[rid][1], state)
        if isinstance(slide_or_err, PptxFailure):
            return slide_or_err
        if slide_or_err is not None:
            slides.append(slide_or_err)

    meta = _build_pptx_metadata(pres_root, active_ids, computed_slide_count, state)
    slides_tuple = tuple(slides)
    gaps = _collect_pptx_gaps(slides_tuple, state)
    segments, structured, md_text = _project_visible_slides(slides_tuple, opts)
    plain, spans = _build_spans(segments, opts.span_basis)
    outcome: Literal["usable", "partial"] = "partial" if gaps else "usable"
    return PptxDeck(
        outcome=outcome,
        metadata=meta,
        computed_slide_count=computed_slide_count,
        slides=slides_tuple,
        masters=masters,
        plain_reading_order=plain,
        canonical_structured=structured,
        markdown=md_text,
        text_spans=spans,
        embeddings=tuple(state.embeddings),
        gaps=tuple(gaps),
    )


def extract_pptx(
    source: bytes | str | PathLike[str],
    *,
    options: PptxOptions | None = None,
) -> PptxDeck | PptxFailure:
    """Validate and extract a PPTX deck with slide order, charts, and masters."""
    opts = options if options is not None else PptxOptions()
    try:
        with open_regular_source(
            source, max_input_bytes=opts.max_input_bytes
        ) as opened:
            head = opened.stream.read(512)
            prefix_err = _check_pptx_prefix(head, opened.byte_length)
            if prefix_err is not None:
                return prefix_err
            opened.stream.seek(0)
            loaded = _load_pptx_package(opened.stream, opts)
    except SecurityError as exc:
        return _map_security_error(exc.code, exc.reason, exc.detail)
    except zipfile.BadZipFile as exc:
        return PptxFailure(
            "corrupt_or_empty_document",
            "Corrupt or invalid PPTX archive",
            detail=str(exc),
        )

    if isinstance(loaded, PptxFailure):
        return loaded
    return _assemble_pptx_deck(loaded, opts)


def _verify_pptx_for_embedding(
    source: bytes | str | PathLike[str], opts: PptxOptions
) -> PptxFailure | None:
    with open_regular_source(source, max_input_bytes=opts.max_input_bytes) as opened:
        prefix_err = _check_pptx_prefix(opened.stream.read(512), opened.byte_length)
        if prefix_err is not None:
            return prefix_err
        opened.stream.seek(0)
        with zipfile.ZipFile(opened.stream, mode="r") as zf:
            kind = classify_pk_container(zf, max_entries=10_000)
            if kind == "disallowed_macro":
                return PptxFailure(
                    "disallowed_format",
                    "Macro-enabled PowerPoint container (.pptm) is disallowed",
                )
            if kind != "pptx":
                return PptxFailure(
                    "typed_target_mismatch",
                    f"PK container classified as '{kind}', expected 'pptx'",
                )
    return None


def extract_embedding(
    source: bytes | str | PathLike[str],
    *,
    locator: str,
    expected_sha256: str | None = None,
    options: PptxOptions | None = None,
) -> bytes | PptxFailure:
    """Retrieve bounded, SHA-256-verified bytes for a ``ppt/embeddings/*`` entry."""
    opts = options if options is not None else PptxOptions()
    try:
        verify_err = _verify_pptx_for_embedding(source, opts)
        if verify_err is not None:
            return verify_err
        norm_locator = normalize_entry_name(locator)
        if not norm_locator.casefold().startswith("ppt/embeddings/"):
            return PptxFailure(
                "artifact_not_found",
                f"PPTX embedding locator must reside under ppt/embeddings/: '{locator}'",
            )
        return read_verified_zip_member(
            source,
            locator=norm_locator,
            expected_sha256=expected_sha256,
            limits=_pptx_zip_limits(opts),
        )
    except SecurityError as exc:
        return _map_security_error(exc.code, exc.reason, exc.detail)
    except zipfile.BadZipFile as exc:
        return PptxFailure(
            "corrupt_or_empty_document",
            "Corrupt or invalid PPTX archive",
            detail=str(exc),
        )
