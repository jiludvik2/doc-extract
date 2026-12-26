"""Independent DOCX extraction module (sections, revisions, tables, Hop-2 pull)."""

from __future__ import annotations

import posixpath
import re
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

DocxFailureCode: TypeAlias = Literal[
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

DocxGapCode: TypeAlias = Literal[
    "suppressed_deleted_revisions",
    "embedded_document_not_expanded",
    "empty_static",
]

_PK_MAGICS = (b"PK\x03\x04", b"PK\x05\x06")
_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_PROLOG_SCAN_CAP = 65_536

_HEADING_STYLE_RE = re.compile(r"^heading\s*([1-6])$", re.IGNORECASE)
_W_NS_SET = frozenset(
    {
        "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
        "http://purl.oclc.org/ooxml/wordprocessingml/main",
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
_HF_SLOTS: tuple[
    tuple[Literal["header", "footer"], Literal["default", "first_page", "even_page"]],
    ...,
] = (
    ("header", "first_page"),
    ("header", "even_page"),
    ("header", "default"),
    ("footer", "first_page"),
    ("footer", "even_page"),
    ("footer", "default"),
)


@dataclass(frozen=True, slots=True)
class DocxFailure:
    """Typed terminal failure returned by ``extract_docx`` or ``extract_embedding``."""

    error_code: DocxFailureCode
    reason: str
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class DocxOptions:
    """Extraction options and security bounds for DOCX containers."""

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
class DocxDeclaredMetadata:
    """Author-declared metadata from ``docProps/core.xml``."""

    title: str | None = None
    author: str | None = None
    subject: str | None = None
    language: str | None = None
    created_date: str | None = None
    modified_date: str | None = None


@dataclass(frozen=True, slots=True)
class DocxMetadata:
    """Isolated declared properties and computed telemetry for DOCX files."""

    declared: DocxDeclaredMetadata = DocxDeclaredMetadata()
    media_count: int = 0
    computed_notices: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class DocxHeaderFooter:
    """Section-scoped header/footer content for one of six parity slots."""

    section_index: int
    area: Literal["header", "footer"]
    parity: Literal["default", "first_page", "even_page"]
    is_linked_to_previous: bool
    text: str
    tables: tuple[tuple[tuple[str, ...], ...], ...] = ()


@dataclass(frozen=True, slots=True)
class DocxSection:
    """Logical WordprocessingML section with paragraphs, tables, and headers/footers."""

    section_index: int
    paragraphs: tuple[str, ...]
    tables: tuple[tuple[tuple[str, ...], ...], ...]
    headers_footers: tuple[DocxHeaderFooter, ...]


@dataclass(frozen=True, slots=True)
class DocxEmbedding:
    """Flat single-hop descriptor for an embedded file under ``word/embeddings/``."""

    locator: str
    media_type: str
    size_bytes: int
    sha256: str


@dataclass(frozen=True, slots=True)
class DocxGap:
    """Coverage gap emitted when revisions are suppressed, embeddings exist, or empty."""

    code: DocxGapCode
    message: str
    location: str | None = None
    count: int | None = None


@dataclass(frozen=True, slots=True)
class DocxSpan:
    """Source-content span offset indexing ``DocxDocument.plain_reading_order``."""

    start: int
    end: int
    basis: SpanBasis


@dataclass(frozen=True, slots=True)
class DocxDocument:
    """Extracted DOCX document sections, revisions, notes, projections, and spans."""

    outcome: Literal["usable", "partial"]
    metadata: DocxMetadata
    sections: tuple[DocxSection, ...]
    footnotes: tuple[tuple[str, str], ...]
    endnotes: tuple[tuple[str, str], ...]
    comments: tuple[tuple[str, str], ...]
    plain_reading_order: str
    canonical_structured: str
    markdown: str | None
    text_spans: tuple[DocxSpan, ...]
    embeddings: tuple[DocxEmbedding, ...]
    gaps: tuple[DocxGap, ...]


@dataclass(frozen=True, slots=True)
class _StyleInfo:
    based_on: str | None = None
    num_id: str | None = None
    ilvl: int | None = None
    outline_lvl: int | None = None


@dataclass(frozen=True, slots=True)
class _LevelDef:
    num_fmt: str
    lvl_text: str
    start: int = 1
    lvl_restart: int | None = None


@dataclass(frozen=True, slots=True)
class _NumDef:
    abstract_id: str
    level_overrides: dict[int, tuple[int | None, _LevelDef | None]] = field(
        default_factory=dict
    )


@dataclass(slots=True)
class _NumberingState:
    styles: dict[str, _StyleInfo] = field(default_factory=dict)
    abstract_nums: dict[str, dict[int, _LevelDef]] = field(default_factory=dict)
    nums: dict[str, _NumDef] = field(default_factory=dict)
    counters: dict[tuple[str, int], int] = field(default_factory=dict)
    initialized_nums: set[tuple[str, int]] = field(default_factory=set)
    has_numbering_xml: bool = False


@dataclass(slots=True)
class _DocxPackageState:
    xml_by_fold: dict[str, bytes] = field(default_factory=dict)
    embeddings: list[DocxEmbedding] = field(default_factory=list)
    deleted_revisions: int = 0
    moved_from_revisions: int = 0
    media_count: int = 0
    rels_map: dict[str, str] = field(default_factory=dict)
    numbering: _NumberingState | None = None


@dataclass(frozen=True, slots=True)
class _ParagraphFlowItem:
    text: str
    heading_level: int | None = None
    is_list_item: bool = False
    is_tabbed_def: bool = False


@dataclass(frozen=True, slots=True)
class _TableFlowItem:
    rows: tuple[tuple[str, ...], ...]


_FlowItem: TypeAlias = _ParagraphFlowItem | _TableFlowItem


@dataclass(slots=True)
class _SectionFlow:
    paragraphs: list[str] = field(default_factory=list)
    tables: list[tuple[tuple[str, ...], ...]] = field(default_factory=list)
    items: list[_FlowItem] = field(default_factory=list)


def _map_security_error(
    code: SecurityErrorCode, reason: str, detail: str | None
) -> DocxFailure:
    mapped: DocxFailureCode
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
    return DocxFailure(mapped, reason, detail)


def _split_tag(tag: object) -> tuple[str, str]:
    if not isinstance(tag, str):
        return ("", "")
    if tag.startswith("{") and "}" in tag:
        ns, local = tag[1:].split("}", 1)
        return ns, local
    return ("", tag)


def _has_mc_text(branch: etree._Element) -> bool:
    return any(
        _split_tag(sub.tag)[1] == "t"
        and sub.text is not None
        and bool(sub.text.strip())
        for sub in branch.iter()
    )


def _select_mc_branch(el: etree._Element) -> etree._Element | None:
    choice = next((c for c in el if _split_tag(c.tag) == (_MC_NS, "Choice")), None)
    fallback = next((c for c in el if _split_tag(c.tag) == (_MC_NS, "Fallback")), None)
    if choice is not None:
        if _has_mc_text(choice) or fallback is None:
            return choice
        return fallback
    return fallback


def _get_rel_id(el: etree._Element) -> str | None:
    for r_ns in _R_NS_SET:
        val = el.attrib.get(f"{{{r_ns}}}id")
        if val:
            return val
    return el.attrib.get("id")


def _get_w_attr(el: etree._Element, local: str) -> str | None:
    for w_ns in _W_NS_SET:
        val = el.attrib.get(f"{{{w_ns}}}{local}")
        if val is not None:
            return val
    return el.attrib.get(local)


def _build_spans(
    segments: list[tuple[str, bool]], basis: SpanBasis
) -> tuple[str, tuple[DocxSpan, ...]]:
    parts: list[str] = []
    spans: list[DocxSpan] = []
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
            spans.append(DocxSpan(start=cursor, end=end, basis=basis))
        cursor = end
    return "".join(parts), tuple(spans)


def _check_docx_prefix(head: bytes, byte_length: int) -> DocxFailure | None:
    if byte_length == 0:
        return DocxFailure("corrupt_or_empty_document", "Empty DOCX input")
    if head.startswith(_OLE2_MAGIC):
        return DocxFailure(
            "disallowed_format",
            "Legacy OLE2 .doc binary format is disallowed for doc_extract.docx",
        )
    if not head.startswith(_PK_MAGICS):
        return DocxFailure(
            "typed_target_mismatch",
            "Input does not start with a PK archive signature",
        )
    return None


def _media_type_for_embedding(locator: str) -> str:
    ext = posixpath.splitext(locator.lower())[1]
    return _EXT_MEDIA_TYPES.get(ext, "application/octet-stream")


def _docx_zip_limits(opts: DocxOptions) -> ZipLimits:
    return ZipLimits(
        max_entries=10_000,
        max_total_uncompressed_bytes=opts.max_total_uncompressed_bytes,
        max_member_bytes=opts.max_member_bytes,
        max_expansion_ratio=opts.max_expansion_ratio,
        ratio_floor_bytes=opts.ratio_floor_bytes,
        max_input_bytes=opts.max_input_bytes,
    )


def _load_docx_package(
    stream: BinaryIO,
    opts: DocxOptions,
) -> _DocxPackageState | DocxFailure:
    limits = _docx_zip_limits(opts)
    state = _DocxPackageState()
    total_bytes = 0
    with zipfile.ZipFile(stream, mode="r") as zf:
        kind = classify_pk_container(zf, max_entries=limits.max_entries)
        if kind == "disallowed_macro":
            return DocxFailure(
                "disallowed_format",
                "Macro-enabled Word container (.docm) is disallowed",
            )
        if kind != "docx":
            return DocxFailure(
                "typed_target_mismatch",
                f"PK container classified as '{kind}', expected 'docx'",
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
                return DocxFailure(
                    "zip_bomb_or_budget_exceeded",
                    f"Cumulative DOCX bytes {total_bytes} exceeds cap "
                    f"{opts.max_total_uncompressed_bytes}",
                )
            if need_bytes:
                raw_part = res.content or b""
                if not raw_part:
                    return DocxFailure(
                        "corrupt_or_empty_document",
                        f"Empty XML part '{res.normalized_name}'",
                    )
                scan_prolog_for_doctype(raw_part[:_PROLOG_SCAN_CAP])
                state.xml_by_fold[folded] = raw_part
            elif folded.startswith("word/embeddings/"):
                state.embeddings.append(
                    DocxEmbedding(
                        locator=res.normalized_name,
                        media_type=_media_type_for_embedding(res.normalized_name),
                        size_bytes=res.size_bytes,
                        sha256=res.sha256,
                    )
                )
            if folded.startswith("word/media/"):
                state.media_count += 1
    state.embeddings.sort(key=lambda item: item.locator)
    return state


def _parse_part_xml(raw: bytes, part_name: str) -> etree._Element | DocxFailure:
    try:
        root = etree.fromstring(raw, parser=create_hardened_xml_parser())
    except etree.XMLSyntaxError as exc:
        return DocxFailure(
            "corrupt_or_empty_document",
            f"Malformed XML in '{part_name}'",
            detail=str(exc),
        )
    if root.getroottree().docinfo.doctype:
        return DocxFailure(
            "forbidden_xml_doctype",
            f"Forbidden DOCTYPE in '{part_name}'",
        )
    return root


def _parse_declared_metadata(xml_by_fold: dict[str, bytes]) -> DocxDeclaredMetadata:
    raw = xml_by_fold.get("docprops/core.xml")
    if raw is None:
        return DocxDeclaredMetadata()
    root = _parse_part_xml(raw, "docProps/core.xml")
    if isinstance(root, DocxFailure):
        return DocxDeclaredMetadata()
    fields: dict[str, str] = {}
    for child in root:
        _, local = _split_tag(child.tag)
        if child.text and child.text.strip():
            fields[local] = child.text.strip()
    return DocxDeclaredMetadata(
        title=fields.get("title"),
        author=fields.get("creator"),
        subject=fields.get("subject"),
        language=fields.get("language"),
        created_date=fields.get("created"),
        modified_date=fields.get("modified"),
    )


def _resolve_ooxml_target(base_part: str, target: str) -> str:
    cleaned = target.replace("\\", "/")
    if cleaned.startswith("/"):
        return cleaned.lstrip("/")
    return posixpath.normpath(posixpath.join(posixpath.dirname(base_part), cleaned))


def _parse_rels(
    xml_by_fold: dict[str, bytes], rels_fold: str, base_part: str
) -> dict[str, str]:
    raw = xml_by_fold.get(rels_fold)
    if raw is None:
        return {}
    root = _parse_part_xml(raw, rels_fold)
    if isinstance(root, DocxFailure):
        return {}
    out: dict[str, str] = {}
    for rel in root:
        ns, local = _split_tag(rel.tag)
        if local != "Relationship" or (ns and ns not in _REL_NS_SET):
            continue
        if rel.attrib.get("TargetMode") == "External":
            continue
        rid = rel.attrib.get("Id", "")
        target = rel.attrib.get("Target", "")
        if rid and target:
            out[rid] = _resolve_ooxml_target(base_part, target)
    return out


_INLINE_TOKEN_MAP: dict[str, str] = {
    "delText": "",
    "delInstrText": "",
    "instrText": "",
    "txbxContent": "",
    "tab": "\t",
    "ptab": "\t",
    "br": "\n",
    "cr": "\n",
}


def _record_suppressed_revision(local: str, state: _DocxPackageState) -> bool:
    if local == "del":
        state.deleted_revisions += 1
        return True
    if local == "moveFrom":
        state.moved_from_revisions += 1
        return True
    return False


_SKIP_PROP_TAGS = frozenset(
    {"pPr", "rPr", "tblPr", "trPr", "tcPr", "sectPr", "tblGrid"}
)
_TABLE_WRAPPER_TAGS = frozenset({"ins", "moveTo", "sdt", "sdtContent"})
_MAX_GRID_SPAN = 64
_MAX_TABLE_COLS = 128
_DOCX_BAD_GLYPH_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ue000-\uf8ff]")
_DOCX_PUA_BULLETS = {
    "\uf0b7": "\u2022",
    "\uf0a7": "\u2022",
    "\uf076": "\u2022",
    "\uf0d8": "\u2022",
    "\uf0fc": "\u2713",
}


def _clean_docx_glyphs(text: str) -> str:
    if _DOCX_BAD_GLYPH_RE.search(text) is None:
        return text
    return _DOCX_BAD_GLYPH_RE.sub(lambda m: _DOCX_PUA_BULLETS.get(m.group(0), ""), text)


def _is_superscript_run(r_el: etree._Element) -> bool:
    for child in r_el:
        ns, local = _split_tag(child.tag)
        if ns in _W_NS_SET and local == "rPr":
            for prop in child:
                p_ns, p_local = _split_tag(prop.tag)
                if p_ns in _W_NS_SET and p_local == "vertAlign":
                    return _get_w_attr(prop, "val") == "superscript"
            return False
    return False


def _leaf_w_inline(
    el: etree._Element, local: str, state: _DocxPackageState
) -> str | None:
    if (
        _record_suppressed_revision(local, state)
        or local in _SKIP_PROP_TAGS
        or local.endswith(("PrChange", "GridChange"))
    ):
        return ""
    if local in _INLINE_TOKEN_MAP:
        return _INLINE_TOKEN_MAP[local]
    if local == "t":
        return _clean_docx_glyphs(el.text or "")
    return None


def _append_inline_chunk(
    parts: list[str], sup_state: list[bool], chunk: str, *, is_sup: bool
) -> None:
    if (
        is_sup
        and not sup_state[0]
        and parts
        and parts[-1][-1:].isdigit()
        and chunk[:1].isdigit()
    ):
        parts.append(" ")
    parts.append(chunk)
    sup_state[0] = is_sup


def _collect_inline_text(el: etree._Element, state: _DocxPackageState) -> str:
    parts: list[str] = []
    sup_state = [False]
    stack: list[tuple[etree._Element, bool]] = [(el, False)]
    while stack:
        cur, in_sup = stack.pop()
        ns, local = _split_tag(cur.tag)
        if ns == _MC_NS and local == "AlternateContent":
            if (branch := _select_mc_branch(cur)) is not None:
                stack.append((branch, in_sup))
            continue
        if ns in _W_NS_SET:
            if local == "r":
                run_sup = in_sup or _is_superscript_run(cur)
                stack.extend((ch, run_sup) for ch in reversed(list(cur)))
                continue
            if (leaf := _leaf_w_inline(cur, local, state)) is not None:
                if leaf:
                    _append_inline_chunk(parts, sup_state, leaf, is_sup=in_sup)
                continue
            if local == "tbl":
                if nested := _render_nested_table_inline(cur, state):
                    _append_inline_chunk(parts, sup_state, nested, is_sup=False)
                continue
        stack.extend((ch, in_sup) for ch in reversed(list(cur)))
    return "".join(parts)


def _iter_table_children(
    container: etree._Element,
    target_local: str,
    state: _DocxPackageState,
) -> list[etree._Element]:
    found: list[etree._Element] = []
    for child in container:
        ns, local = _split_tag(child.tag)
        if ns == _MC_NS and local == "AlternateContent":
            branch = _select_mc_branch(child)
            if branch is not None:
                found.extend(_iter_table_children(branch, target_local, state))
            continue
        if ns not in _W_NS_SET:
            continue
        if _record_suppressed_revision(local, state):
            continue
        if local == target_local:
            found.append(child)
        elif local in _TABLE_WRAPPER_TAGS:
            found.extend(_iter_table_children(child, target_local, state))
    return found


def _render_nested_table_inline(
    tbl_el: etree._Element, state: _DocxPackageState
) -> str:
    row_texts: list[str] = []
    for tr in _iter_table_children(tbl_el, "tr", state):
        cell_texts: list[str] = []
        for cell in _iter_table_children(tr, "tc", state):
            txt = _extract_cell_text(cell, state)
            if txt:
                cell_texts.append(txt)
        if cell_texts:
            row_texts.append(" | ".join(cell_texts))
    return "; ".join(row_texts)


def _is_vmerge_continuation(tc_el: etree._Element) -> bool:
    for child in tc_el:
        ns, local = _split_tag(child.tag)
        if ns in _W_NS_SET and local == "tcPr":
            for prop in child:
                pns, ploc = _split_tag(prop.tag)
                if pns in _W_NS_SET and ploc == "vMerge":
                    val = (_get_w_attr(prop, "val") or "").strip().lower()
                    return val != "restart"
            return False
    return False


def _has_deleted_p_content(p_el: etree._Element) -> bool:
    for child in p_el:
        ns, local = _split_tag(child.tag)
        if ns not in _W_NS_SET:
            continue
        if local in ("del", "moveFrom"):
            return True
        if local == "pPr":
            for prop in child:
                pns, ploc = _split_tag(prop.tag)
                if (
                    pns in _W_NS_SET
                    and ploc == "rPr"
                    and any(
                        _split_tag(sub.tag)[1] == "del"
                        and _split_tag(sub.tag)[0] in _W_NS_SET
                        for sub in prop
                    )
                ):
                    return True
    return False


def _format_cell_paragraph(
    p_el: etree._Element,
    txt: str,
    numbering: _NumberingState | None,
    *,
    is_vmerge_cont: bool = False,
) -> str:
    if not txt and (is_vmerge_cont or _has_deleted_p_content(p_el)):
        return ""
    _, is_list_item, label, _ = _extract_paragraph_meta(p_el, txt, numbering)
    if label:
        return f"{label} {txt}" if txt else label
    if is_list_item and txt:
        return f"- {txt}"
    return txt


def _extract_cell_text(tc_el: etree._Element, state: _DocxPackageState) -> str:
    segments: list[str] = []
    vmerge_cont = _is_vmerge_continuation(tc_el)
    for child in tc_el:
        ns, local = _split_tag(child.tag)
        if ns in _W_NS_SET and local == "p":
            raw_txt = " ".join(_collect_inline_text(child, state).split())
            if txt := _format_cell_paragraph(
                child, raw_txt, state.numbering, is_vmerge_cont=vmerge_cont
            ):
                segments.append(txt)
        elif ns in _W_NS_SET and local == "tbl":
            nested = _render_nested_table_inline(child, state)
            if nested:
                segments.append(nested)
        else:
            other = " ".join(_collect_inline_text(child, state).split())
            if other:
                segments.append(other)
    txbx_flow = _SectionFlow()
    _collect_txbx_paragraphs(tc_el, state, txbx_flow, skip_tables=True)
    segments.extend(txbx_flow.paragraphs)
    for tbl in txbx_flow.tables:
        segments.extend(
            row_txt for row in tbl if (row_txt := " | ".join(c for c in row if c))
        )
    return " ".join(segments)


def _read_tr_grid_offsets(tr_el: etree._Element) -> tuple[int, int]:
    before, after = 0, 0
    for child in tr_el:
        ns, local = _split_tag(child.tag)
        if ns in _W_NS_SET and local == "trPr":
            for prop in child:
                p_ns, p_local = _split_tag(prop.tag)
                if p_ns not in _W_NS_SET:
                    continue
                if p_local == "gridBefore":
                    val = _parse_int_attr(prop, "val", 0) or 0
                    before = min(max(val, 0), _MAX_GRID_SPAN)
                elif p_local == "gridAfter":
                    val = _parse_int_attr(prop, "val", 0) or 0
                    after = min(max(val, 0), _MAX_GRID_SPAN)
            break
    return before, after


def _read_tc_grid_span(tc_el: etree._Element) -> int:
    for child in tc_el:
        ns, local = _split_tag(child.tag)
        if ns in _W_NS_SET and local == "tcPr":
            for prop in child:
                p_ns, p_local = _split_tag(prop.tag)
                if p_ns in _W_NS_SET and p_local == "gridSpan":
                    val = _parse_int_attr(prop, "val", 1) or 1
                    return min(max(val, 1), _MAX_GRID_SPAN)
            break
    return 1


def _extract_table(
    tbl_el: etree._Element, state: _DocxPackageState
) -> tuple[tuple[str, ...], ...]:
    raw_rows: list[list[str]] = []
    for tr in _iter_table_children(tbl_el, "tr", state):
        before, after = _read_tr_grid_offsets(tr)
        cells: list[str] = [""] * min(before, _MAX_TABLE_COLS)
        for tc in _iter_table_children(tr, "tc", state):
            remain = _MAX_TABLE_COLS - len(cells)
            if remain <= 0:
                break
            span = min(_read_tc_grid_span(tc), remain)
            cells.append(_extract_cell_text(tc, state))
            if span > 1:
                cells.extend([""] * (span - 1))
        if after > 0 and len(cells) < _MAX_TABLE_COLS:
            cells.extend([""] * min(after, _MAX_TABLE_COLS - len(cells)))
        if cells:
            raw_rows.append(cells)
    if not raw_rows:
        return ()
    max_w = max(len(r) for r in raw_rows)
    return tuple(tuple(r + [""] * (max_w - len(r))) for r in raw_rows)


_ROMAN_VALS: tuple[tuple[int, str], ...] = (
    (1000, "M"),
    (900, "CM"),
    (500, "D"),
    (400, "CD"),
    (100, "C"),
    (90, "XC"),
    (50, "L"),
    (40, "XL"),
    (10, "X"),
    (9, "IX"),
    (5, "V"),
    (4, "IV"),
    (1, "I"),
)
_LVL_PLACEHOLDER_RE = re.compile(r"%([1-9])")


def _to_roman(num: int) -> str:
    if num <= 0 or num > 3999:
        return str(num)
    out: list[str] = []
    rem = num
    for val, sym in _ROMAN_VALS:
        cnt, rem = divmod(rem, val)
        if cnt:
            out.append(sym * cnt)
    return "".join(out)


def _to_alpha(num: int, *, upper: bool) -> str:
    if num <= 0:
        return str(num)
    chars: list[str] = []
    rem = num
    while rem > 0:
        rem, idx = divmod(rem - 1, 26)
        chars.append(chr((65 if upper else 97) + idx))
    return "".join(reversed(chars))


def _format_counter(value: int, num_fmt: str) -> str:
    if num_fmt == "lowerLetter":
        return _to_alpha(value, upper=False)
    if num_fmt == "upperLetter":
        return _to_alpha(value, upper=True)
    if num_fmt == "lowerRoman":
        return _to_roman(value).lower()
    if num_fmt == "upperRoman":
        return _to_roman(value)
    return str(value)


def _parse_int_attr(
    el: etree._Element, local: str, default: int | None = None
) -> int | None:
    raw = _get_w_attr(el, local)
    if raw is None:
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return default


def _parse_num_pr(num_pr: etree._Element) -> tuple[str | None, int | None]:
    num_id: str | None = None
    ilvl: int | None = None
    for sub in num_pr:
        s_ns, s_local = _split_tag(sub.tag)
        if s_ns not in _W_NS_SET:
            continue
        if s_local == "numId":
            val = (_get_w_attr(sub, "val") or "").strip()
            num_id = val if val else None
        elif s_local == "ilvl":
            parsed_ilvl = _parse_int_attr(sub, "val")
            ilvl = (
                parsed_ilvl
                if parsed_ilvl is not None and 0 <= parsed_ilvl <= 8
                else None
            )
    return num_id, ilvl


def _parse_lvl_def(lvl_el: etree._Element) -> _LevelDef:
    num_fmt = "decimal"
    lvl_text = "%1."
    start = 1
    lvl_restart: int | None = None
    for child in lvl_el:
        c_ns, c_local = _split_tag(child.tag)
        if c_ns not in _W_NS_SET:
            continue
        if c_local == "numFmt":
            num_fmt = (_get_w_attr(child, "val") or "decimal").strip()
        elif c_local == "lvlText":
            lvl_text = (_get_w_attr(child, "val") or "")[:64]
        elif c_local == "start":
            parsed = _parse_int_attr(child, "val", 1)
            start = max(parsed, 0) if parsed is not None else 1
        elif c_local == "lvlRestart":
            lvl_restart = _parse_int_attr(child, "val")
    return _LevelDef(num_fmt, lvl_text, start, lvl_restart)


def _parse_style_ppr(
    ppr: etree._Element,
) -> tuple[str | None, int | None, int | None]:
    num_id: str | None = None
    ilvl: int | None = None
    outline_lvl: int | None = None
    for prop in ppr:
        p_ns, p_local = _split_tag(prop.tag)
        if p_ns not in _W_NS_SET:
            continue
        if p_local == "numPr":
            num_id, ilvl = _parse_num_pr(prop)
        elif p_local == "outlineLvl":
            outline_lvl = _parse_int_attr(prop, "val")
    return num_id, ilvl, outline_lvl


def _parse_styles_map(xml_by_fold: dict[str, bytes]) -> dict[str, _StyleInfo]:
    raw = xml_by_fold.get("word/styles.xml")
    if raw is None:
        return {}
    root = _parse_part_xml(raw, "word/styles.xml")
    if isinstance(root, DocxFailure):
        return {}
    styles: dict[str, _StyleInfo] = {}
    for st in root:
        s_ns, s_local = _split_tag(st.tag)
        if s_ns not in _W_NS_SET or s_local != "style":
            continue
        sid = _get_w_attr(st, "styleId")
        if not sid:
            continue
        based_on: str | None = None
        num_id: str | None = None
        ilvl: int | None = None
        outline_lvl: int | None = None
        for ch in st:
            c_ns, c_local = _split_tag(ch.tag)
            if c_ns not in _W_NS_SET:
                continue
            if c_local == "basedOn":
                based_on = _get_w_attr(ch, "val")
            elif c_local == "pPr":
                num_id, ilvl, outline_lvl = _parse_style_ppr(ch)
        styles[sid] = _StyleInfo(based_on, num_id, ilvl, outline_lvl)
    return styles


def _parse_abstract_num_levels(el: etree._Element) -> dict[int, _LevelDef]:
    lvls: dict[int, _LevelDef] = {}
    for sub in el:
        if _split_tag(sub.tag)[1] == "lvl":
            idx = _parse_int_attr(sub, "ilvl", 0)
            if idx is not None and 0 <= idx <= 8:
                lvls[idx] = _parse_lvl_def(sub)
    return lvls


def _parse_num_override(ov_el: etree._Element) -> tuple[int | None, _LevelDef | None]:
    so: int | None = None
    ld: _LevelDef | None = None
    for ov in ov_el:
        ov_local = _split_tag(ov.tag)[1]
        if ov_local == "startOverride":
            so = _parse_int_attr(ov, "val")
        elif ov_local == "lvl":
            ld = _parse_lvl_def(ov)
    return so, ld


def _parse_num_def(el: etree._Element) -> _NumDef:
    aid = ""
    overrides: dict[int, tuple[int | None, _LevelDef | None]] = {}
    for sub in el:
        sub_local = _split_tag(sub.tag)[1]
        if sub_local == "abstractNumId":
            aid = (_get_w_attr(sub, "val") or "").strip()
        elif sub_local == "lvlOverride":
            idx = _parse_int_attr(sub, "ilvl", 0)
            if idx is not None and 0 <= idx <= 8:
                overrides[idx] = _parse_num_override(sub)
    return _NumDef(aid, overrides)


def _parse_numbering_xml(
    xml_by_fold: dict[str, bytes],
) -> tuple[bool, dict[str, dict[int, _LevelDef]], dict[str, _NumDef]]:
    raw = xml_by_fold.get("word/numbering.xml")
    if raw is None:
        return False, {}, {}
    root = _parse_part_xml(raw, "word/numbering.xml")
    if isinstance(root, DocxFailure):
        return False, {}, {}
    abstract_nums: dict[str, dict[int, _LevelDef]] = {}
    nums: dict[str, _NumDef] = {}
    for el in root:
        ns, local = _split_tag(el.tag)
        if ns not in _W_NS_SET:
            continue
        if local == "abstractNum" and (aid := _get_w_attr(el, "abstractNumId")):
            abstract_nums[aid] = _parse_abstract_num_levels(el)
        elif local == "num" and (nid := _get_w_attr(el, "numId")):
            nums[nid] = _parse_num_def(el)
    return True, abstract_nums, nums


def _build_numbering_state(xml_by_fold: dict[str, bytes]) -> _NumberingState:
    styles = _parse_styles_map(xml_by_fold)
    has_num, abstract_nums, nums = _parse_numbering_xml(xml_by_fold)
    return _NumberingState(styles, abstract_nums, nums, {}, set(), has_num)


def _resolve_style_chain(
    style_id: str | None, styles: dict[str, _StyleInfo]
) -> tuple[str | None, int | None, int | None]:
    num_id: str | None = None
    ilvl: int | None = None
    outline_lvl: int | None = None
    cur = style_id
    seen: set[str] = set()
    for _ in range(32):
        if not cur or cur in seen or cur not in styles:
            break
        seen.add(cur)
        info = styles[cur]
        if num_id is None and info.num_id is not None:
            num_id = info.num_id
        if ilvl is None and info.ilvl is not None:
            ilvl = info.ilvl
        if outline_lvl is None and info.outline_lvl is not None:
            outline_lvl = info.outline_lvl
        cur = info.based_on
    return num_id, ilvl, outline_lvl


def _resolve_level_def(
    num_id: str, ilvl: int, nstate: _NumberingState
) -> tuple[_LevelDef | None, int]:
    num_def = nstate.nums.get(num_id)
    if num_def is None:
        return None, 1
    base_lvls = nstate.abstract_nums.get(num_def.abstract_id, {})
    so, ov_lvl = num_def.level_overrides.get(ilvl, (None, None))
    lvl_def = ov_lvl if ov_lvl is not None else base_lvls.get(ilvl)
    if lvl_def is None:
        return None, 1
    return lvl_def, (so if so is not None else lvl_def.start)


def _advance_counter(
    num_id: str, ilvl: int, nstate: _NumberingState, lvl_def: _LevelDef, start_val: int
) -> str:
    num_def = nstate.nums.get(num_id)
    scope = num_def.abstract_id if (num_def and num_def.abstract_id) else num_id
    has_override = bool(
        num_def is not None
        and num_def.level_overrides.get(ilvl, (None, None))[0] is not None
    )
    key = (scope, ilvl)
    init_key = (num_id, ilvl)
    if has_override and init_key not in nstate.initialized_nums:
        val = start_val
    else:
        cur = nstate.counters.get(key)
        val = start_val if cur is None else cur + 1
    nstate.initialized_nums.add(init_key)
    nstate.counters[key] = val
    for deep in range(max(ilvl, 0) + 1, 9):
        deep_def, _ = _resolve_level_def(num_id, deep, nstate)
        if deep_def is not None and deep_def.lvl_restart == 0:
            continue
        nstate.counters.pop((scope, deep), None)

    def _sub(match: re.Match[str]) -> str:
        ref_lvl = int(match.group(1)) - 1
        r_def, r_start = _resolve_level_def(num_id, ref_lvl, nstate)
        r_val = nstate.counters.get((scope, ref_lvl), r_start)
        r_fmt = r_def.num_fmt if r_def is not None else lvl_def.num_fmt
        return _format_counter(r_val, r_fmt)

    return _LVL_PLACEHOLDER_RE.sub(_sub, lvl_def.lvl_text).strip()


def _read_p_props(
    p_el: etree._Element,
) -> tuple[str | None, str | None, int | None, int | None, bool, bool]:
    style_id: str | None = None
    num_id: str | None = None
    ilvl: int | None = None
    outline_lvl: int | None = None
    has_num_pr = False
    is_hanging_def = False
    for child in p_el:
        ns, local = _split_tag(child.tag)
        if ns in _W_NS_SET and local == "pPr":
            for prop in child:
                p_ns, p_local = _split_tag(prop.tag)
                if p_ns not in _W_NS_SET:
                    continue
                if p_local == "pStyle":
                    style_id = _get_w_attr(prop, "val")
                elif p_local == "numPr":
                    has_num_pr = True
                    num_id, ilvl = _parse_num_pr(prop)
                elif p_local == "outlineLvl":
                    outline_lvl = _parse_int_attr(prop, "val")
                elif p_local == "ind":
                    hang = _parse_int_attr(prop, "hanging", 0) or 0
                    left = _parse_int_attr(prop, "left", 0) or 0
                    is_hanging_def = hang >= 720 or left >= 720
            break
    return style_id, num_id, ilvl, outline_lvl, has_num_pr, is_hanging_def


def _extract_paragraph_meta(
    p_el: etree._Element,
    raw_text: str,
    numbering: _NumberingState | None,
) -> tuple[int | None, bool, str | None, bool]:
    style_id, d_num_id, d_ilvl, d_ol, _, is_hanging_def = _read_p_props(p_el)
    s_num_id, s_ilvl, s_ol = (
        _resolve_style_chain(style_id, numbering.styles)
        if numbering is not None
        else (None, None, None)
    )
    heading_level: int | None = None
    style_match = _HEADING_STYLE_RE.match(style_id.strip()) if style_id else None
    if style_match:
        heading_level = int(style_match.group(1))
    else:
        eff_ol = d_ol if d_ol is not None else s_ol
        if eff_ol is not None and 0 <= eff_ol <= 5:
            heading_level = eff_ol + 1

    eff_num_id = d_num_id if d_num_id is not None else s_num_id
    eff_ilvl = d_ilvl if d_ilvl is not None else (s_ilvl if s_ilvl is not None else 0)
    if heading_level is not None and heading_level >= 5:
        stripped = raw_text.strip()
        if (
            len(stripped) > 120
            or stripped.endswith((";", ".", ":-", ":", ",", " and", " or"))
            or (bool(eff_num_id) and eff_num_id != "0" and stripped[:1].islower())
        ):
            heading_level = None

    if not eff_num_id or eff_num_id == "0":
        return heading_level, False, None, is_hanging_def
    if (
        numbering is None
        or not numbering.has_numbering_xml
        or eff_num_id not in numbering.nums
    ):
        return heading_level, heading_level is None, None, is_hanging_def
    lvl_def, start_val = _resolve_level_def(eff_num_id, eff_ilvl, numbering)
    if lvl_def is None or lvl_def.num_fmt == "none":
        return heading_level, False, None, is_hanging_def
    if lvl_def.num_fmt == "bullet":
        return heading_level, heading_level is None, None, is_hanging_def
    label = _advance_counter(eff_num_id, eff_ilvl, numbering, lvl_def, start_val)
    return heading_level, False, (label or None), is_hanging_def


def _normalize_paragraph_text(
    raw_inline: str, *, is_hanging_def: bool
) -> tuple[str, bool]:
    if is_hanging_def and "\t" in raw_inline:
        cols = [" ".join(part.split()) for part in raw_inline.split("\t")]
        non_empty = [c for c in cols if c]
        if len(non_empty) == 2:
            return f"{non_empty[0]}\t{non_empty[1]}", True
        if (
            len(non_empty) == 3
            and _has_unclosed_quote(non_empty[0])
            and non_empty[1].endswith(('"', "\u201d"))
        ):
            parts = non_empty[1].rsplit(" ", 1)
            if len(parts) == 2:
                return f"{non_empty[0]} {parts[1]}\t{parts[0]} {non_empty[2]}", True
        if (
            len(non_empty) >= 4
            and len(non_empty) % 2 == 0
            and _has_unclosed_quote(non_empty[0])
        ):
            left = " ".join(non_empty[0::2])
            right = " ".join(non_empty[1::2])
            return f"{left}\t{right}", True
    return " ".join(raw_inline.split()), False


def _has_unclosed_quote(left: str) -> bool:
    if left.count('"') % 2 == 1:
        return True
    return left.count("\u201c") > left.count("\u201d")


def _try_merge_wrapped_def(flow: _SectionFlow, cur_text: str) -> bool:
    if not flow.items or not isinstance(flow.items[-1], _ParagraphFlowItem):
        return False
    prev = flow.items[-1]
    if not prev.is_tabbed_def or "\t" not in prev.text or "\t" not in cur_text:
        return False
    p_left, p_right = prev.text.split("\t", 1)
    c_left, c_right = cur_text.split("\t", 1)
    if not _has_unclosed_quote(p_left):
        return False
    merged = f"{p_left} {c_left}\t{p_right} {c_right}"
    flow.items[-1] = _ParagraphFlowItem(
        merged, None, is_list_item=False, is_tabbed_def=True
    )
    if flow.paragraphs:
        flow.paragraphs[-1] = merged
    return True


def _collect_txbx_paragraphs(
    el: etree._Element,
    state: _DocxPackageState,
    flow: _SectionFlow,
    *,
    skip_tables: bool = False,
) -> None:
    stack: list[etree._Element] = list(reversed(list(el))) if skip_tables else [el]
    skip_locals = ("del", "moveFrom", "tbl") if skip_tables else ("del", "moveFrom")
    while stack:
        node = stack.pop()
        ns, local = _split_tag(node.tag)
        if ns == _MC_NS and local == "AlternateContent":
            branch = _select_mc_branch(node)
            if branch is not None:
                stack.extend(reversed(list(branch)))
            continue
        if ns in _W_NS_SET and local in skip_locals:
            continue
        if ns in _W_NS_SET and local == "txbxContent":
            _walk_block_container(node, state, flow)
            continue
        stack.extend(reversed(list(node)))


def _append_paragraph_flow(
    child: etree._Element,
    raw_inline: str,
    numbering: _NumberingState | None,
    flow: _SectionFlow,
) -> None:
    plain_chk = " ".join(raw_inline.split())
    if not plain_chk:
        return
    heading_level, is_list_item, label, is_hanging_def = _extract_paragraph_meta(
        child, plain_chk, numbering
    )
    txt, is_tabbed_def = _normalize_paragraph_text(
        raw_inline, is_hanging_def=is_hanging_def
    )
    if label:
        txt = f"{label} {txt}"
    if not (is_tabbed_def and not label and _try_merge_wrapped_def(flow, txt)):
        flow.paragraphs.append(txt)
        flow.items.append(
            _ParagraphFlowItem(
                txt,
                heading_level,
                is_list_item=is_list_item,
                is_tabbed_def=is_tabbed_def,
            )
        )


def _walk_block_element(
    child: etree._Element, state: _DocxPackageState, flow: _SectionFlow
) -> None:
    ns, local = _split_tag(child.tag)
    if ns == _MC_NS and local == "AlternateContent":
        branch = _select_mc_branch(child)
        if branch is not None:
            _walk_block_container(branch, state, flow)
        return
    if ns not in _W_NS_SET:
        _collect_txbx_paragraphs(child, state, flow)
        return
    if _record_suppressed_revision(local, state):
        return
    if local in ("ins", "moveTo", "sdt", "sdtContent"):
        _walk_block_container(child, state, flow)
        return
    if local == "p":
        _append_paragraph_flow(
            child, _collect_inline_text(child, state), state.numbering, flow
        )
        _collect_txbx_paragraphs(child, state, flow)
    elif local == "tbl":
        tbl = _extract_table(child, state)
        if tbl:
            flow.tables.append(tbl)
            flow.items.append(_TableFlowItem(tbl))


def _walk_block_container(
    container: etree._Element, state: _DocxPackageState, flow: _SectionFlow
) -> None:
    for child in container:
        _walk_block_element(child, state, flow)


def _segment_body_sections(
    body: etree._Element,
) -> list[tuple[list[etree._Element], etree._Element | None]]:
    segments: list[tuple[list[etree._Element], etree._Element | None]] = []
    current: list[etree._Element] = []
    for child in body:
        ns, local = _split_tag(child.tag)
        if ns in _W_NS_SET and local == "sectPr":
            segments.append((current, child))
            current = []
            continue
        current.append(child)
        if ns in _W_NS_SET and local == "p":
            ppr = next((c for c in child if _split_tag(c.tag)[1] == "pPr"), None)
            sect_pr = (
                next((c for c in ppr if _split_tag(c.tag)[1] == "sectPr"), None)
                if ppr is not None
                else None
            )
            if sect_pr is not None:
                segments.append((current, sect_pr))
                current = []
    if current:
        segments.append((current, None))
    return segments


_HfContent: TypeAlias = tuple[str, tuple[tuple[tuple[str, ...], ...], ...]]
_HfSlotKey: TypeAlias = tuple[
    Literal["header", "footer"], Literal["default", "first_page", "even_page"]
]


def _extract_hf_part(
    part_path: str, state: _DocxPackageState
) -> _HfContent | DocxFailure | None:
    raw = state.xml_by_fold.get(part_path.casefold())
    if raw is None:
        return None
    root = _parse_part_xml(raw, part_path)
    if isinstance(root, DocxFailure):
        return root
    flow = _SectionFlow()
    prev_num = state.numbering
    state.numbering = None
    try:
        _walk_block_container(root, state, flow)
    finally:
        state.numbering = prev_num
    parts: list[str] = list(flow.paragraphs)
    for tbl in flow.tables:
        for row in tbl:
            row_txt = " ".join(c for c in row if c)
            if row_txt:
                parts.append(row_txt)
    return "\n".join(parts), tuple(flow.tables)


def _normalize_hf_parity(
    raw_type: str | None,
) -> Literal["default", "first_page", "even_page"]:
    if raw_type == "first":
        return "first_page"
    if raw_type == "even":
        return "even_page"
    return "default"


def _collect_declared_hf(
    sect_pr: etree._Element | None,
    state: _DocxPackageState,
) -> dict[_HfSlotKey, _HfContent] | DocxFailure:
    declared: dict[_HfSlotKey, _HfContent] = {}
    if sect_pr is None:
        return declared
    for child in sect_pr:
        ns, local = _split_tag(child.tag)
        if ns not in _W_NS_SET or local not in ("headerReference", "footerReference"):
            continue
        area: Literal["header", "footer"] = (
            "header" if local == "headerReference" else "footer"
        )
        parity = _normalize_hf_parity(_get_w_attr(child, "type"))
        rid = _get_rel_id(child)
        if rid and rid in state.rels_map:
            parsed = _extract_hf_part(state.rels_map[rid], state)
            if isinstance(parsed, DocxFailure):
                return parsed
            if parsed is not None:
                declared[(area, parity)] = parsed
    return declared


def _resolve_section_hf(
    section_index: int,
    sect_pr: etree._Element | None,
    state: _DocxPackageState,
    inherited: dict[_HfSlotKey, _HfContent],
) -> tuple[DocxHeaderFooter, ...] | DocxFailure:
    declared = _collect_declared_hf(sect_pr, state)
    if isinstance(declared, DocxFailure):
        return declared

    out: list[DocxHeaderFooter] = []
    for area, parity in _HF_SLOTS:
        key = (area, parity)
        if key in declared:
            text, tables = declared[key]
            if text or tables:
                inherited[key] = (text, tables)
                out.append(
                    DocxHeaderFooter(
                        section_index=section_index,
                        area=area,
                        parity=parity,
                        is_linked_to_previous=False,
                        text=text,
                        tables=tables,
                    )
                )
            else:
                inherited.pop(key, None)
        elif key in inherited:
            text, tables = inherited[key]
            out.append(
                DocxHeaderFooter(
                    section_index=section_index,
                    area=area,
                    parity=parity,
                    is_linked_to_previous=True,
                    text=text,
                    tables=tables,
                )
            )
    return tuple(out)


def _extract_note_part(
    state: _DocxPackageState,
    part_path: str,
    element_local: str,
) -> tuple[tuple[str, str], ...] | DocxFailure:
    raw = state.xml_by_fold.get(part_path.casefold())
    if raw is None:
        return ()
    root = _parse_part_xml(raw, part_path)
    if isinstance(root, DocxFailure):
        return root
    out: list[tuple[str, str]] = []
    for child in root:
        ns, local = _split_tag(child.tag)
        if ns not in _W_NS_SET or local != element_local:
            continue
        ntype = _get_w_attr(child, "type") or ""
        nid = _get_w_attr(child, "id") or ""
        if ntype in (
            "separator",
            "continuationSeparator",
            "continuationNotice",
        ) or nid in ("-1", "0"):
            continue
        flow = _SectionFlow()
        prev_num = state.numbering
        state.numbering = None
        try:
            _walk_block_container(child, state, flow)
        finally:
            state.numbering = prev_num
        text = " ".join(flow.paragraphs)
        if text:
            out.append((nid, text))
    return tuple(out)


def _extract_footnotes(
    state: _DocxPackageState,
) -> tuple[tuple[str, str], ...] | DocxFailure:
    return _extract_note_part(state, "word/footnotes.xml", "footnote")


def _extract_endnotes(
    state: _DocxPackageState,
) -> tuple[tuple[str, str], ...] | DocxFailure:
    return _extract_note_part(state, "word/endnotes.xml", "endnote")


def _extract_comments(
    state: _DocxPackageState,
) -> tuple[tuple[str, str], ...] | DocxFailure:
    raw = state.xml_by_fold.get("word/comments.xml")
    if raw is None:
        return ()
    root = _parse_part_xml(raw, "word/comments.xml")
    if isinstance(root, DocxFailure):
        return root
    out: list[tuple[str, str]] = []
    for child in root:
        ns, local = _split_tag(child.tag)
        if ns not in _W_NS_SET or local != "comment":
            continue
        cid = _get_w_attr(child, "id") or ""
        flow = _SectionFlow()
        prev_num = state.numbering
        state.numbering = None
        try:
            _walk_block_container(child, state, flow)
        finally:
            state.numbering = prev_num
        text = " ".join(flow.paragraphs)
        if text:
            out.append((cid, text))
    return tuple(out)


def _append_hf_area(
    hfs: tuple[DocxHeaderFooter, ...],
    area: Literal["header", "footer"],
    segments: list[tuple[str, bool]],
    structured_lines: list[str],
) -> bool:
    wrote = False
    label = "Header" if area == "header" else "Footer"
    seen_texts: set[str] = set()
    for hf in hfs:
        if hf.area == area and hf.text and hf.text not in seen_texts:
            seen_texts.add(hf.text)
            if segments:
                segments.append(("\n", False))
            segments.append((hf.text, False))
            structured_lines.append(f"[{label}:{hf.parity}] {hf.text}")
            wrote = True
    return wrote


def _append_section_outputs(
    section: DocxSection,
    flow_items: list[_FlowItem],
    segments: list[tuple[str, bool]],
    structured_lines: list[str],
) -> None:
    if segments:
        segments.append(("\n\n", False))
    structured_lines.append(f"[Section {section.section_index}]")
    _append_hf_area(section.headers_footers, "header", segments, structured_lines)
    for item in flow_items:
        if isinstance(item, _ParagraphFlowItem):
            if segments:
                segments.append(("\n", False))
            segments.append((item.text, False))
            structured_lines.append(item.text)
        else:
            tsv = "\n".join("\t".join(row) for row in item.rows)
            if tsv:
                if segments:
                    segments.append(("\n", False))
                segments.append((tsv, False))
                structured_lines.extend("\t".join(row) for row in item.rows)
    _append_hf_area(section.headers_footers, "footer", segments, structured_lines)


def _collect_docx_gaps(state: _DocxPackageState) -> list[DocxGap]:
    gaps: list[DocxGap] = []
    suppressed_parts: list[str] = []
    if state.deleted_revisions > 0:
        suppressed_parts.append(f"{state.deleted_revisions} w:del tracked deletion(s)")
    if state.moved_from_revisions > 0:
        suppressed_parts.append(
            f"{state.moved_from_revisions} w:moveFrom tracked move source(s)"
        )
    if suppressed_parts:
        gaps.append(
            DocxGap(
                code="suppressed_deleted_revisions",
                message=(
                    f"Excluded {' and '.join(suppressed_parts)} from default prose"
                ),
                count=state.deleted_revisions + state.moved_from_revisions,
            )
        )
    if state.embeddings:
        gaps.append(
            DocxGap(
                code="embedded_document_not_expanded",
                message=(
                    f"DOCX contains {len(state.embeddings)} unexpanded embedding(s) "
                    "under word/embeddings/"
                ),
                count=len(state.embeddings),
            )
        )
    return gaps


def _build_sections_and_flows(
    state: _DocxPackageState,
    body: etree._Element,
) -> (
    tuple[
        list[DocxSection],
        list[tuple[DocxSection, list[_FlowItem]]],
        list[tuple[str, bool]],
        list[str],
    ]
    | DocxFailure
):
    inherited: dict[_HfSlotKey, _HfContent] = {}
    sections: list[DocxSection] = []
    section_flows: list[tuple[DocxSection, list[_FlowItem]]] = []
    plain_segments: list[tuple[str, bool]] = []
    structured_lines: list[str] = []
    for sec_idx, (sec_els, sect_pr) in enumerate(_segment_body_sections(body), start=1):
        hfs = _resolve_section_hf(sec_idx, sect_pr, state, inherited)
        if isinstance(hfs, DocxFailure):
            return hfs
        flow = _SectionFlow()
        for el in sec_els:
            _walk_block_element(el, state, flow)
        section = DocxSection(
            section_index=sec_idx,
            paragraphs=tuple(flow.paragraphs),
            tables=tuple(flow.tables),
            headers_footers=hfs,
        )
        sections.append(section)
        section_flows.append((section, flow.items))
        _append_section_outputs(section, flow.items, plain_segments, structured_lines)
    return sections, section_flows, plain_segments, structured_lines


def _escape_md_cell(cell: str) -> str:
    return cell.replace("|", "\\|").replace("\r\n", "\n").replace("\n", "<br>")


def _format_md_table(rows: tuple[tuple[str, ...], ...]) -> str:
    col_count = max(len(row) for row in rows)
    formatted: list[str] = []
    for idx, row in enumerate(rows):
        padded = [*(_escape_md_cell(c) for c in row), *([""] * (col_count - len(row)))]
        formatted.append("| " + " | ".join(padded) + " |")
        if idx == 0:
            formatted.append("| " + " | ".join("---" for _ in range(col_count)) + " |")
    return "\n".join(formatted)


def _dedup_md_hf(
    hfs: tuple[DocxHeaderFooter, ...], area: Literal["header", "footer"]
) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for hf in hfs:
        if hf.area == area and hf.text and hf.text not in seen:
            seen.add(hf.text)
            out.append(f"> {hf.text}")
    return out


def _build_markdown_doc(
    section_flows: list[tuple[DocxSection, list[_FlowItem]]],
    footnotes: tuple[tuple[str, str], ...],
    endnotes: tuple[tuple[str, str], ...],
    comments: tuple[tuple[str, str], ...],
) -> str:
    md_blocks: list[str] = []
    for sec, flow_items in section_flows:
        md_blocks.append(f"## Section {sec.section_index}")
        md_blocks.extend(_dedup_md_hf(sec.headers_footers, "header"))
        for item in flow_items:
            if isinstance(item, _ParagraphFlowItem):
                if item.heading_level:
                    prefix = "#" * item.heading_level + " "
                elif item.is_list_item:
                    prefix = "- "
                else:
                    prefix = ""
                md_blocks.append(prefix + item.text)
            elif item.rows:
                md_blocks.append(_format_md_table(item.rows))
        md_blocks.extend(_dedup_md_hf(sec.headers_footers, "footer"))
    md_blocks.extend(f"Footnote {fid}: {ftxt}" for fid, ftxt in footnotes)
    md_blocks.extend(f"Endnote {eid}: {etxt}" for eid, etxt in endnotes)
    md_blocks.extend(f"Comment {cid}: {ctxt}" for cid, ctxt in comments)
    return "\n\n".join(md_blocks)


def _handle_empty_docx(
    meta: DocxMetadata,
    sections: list[DocxSection],
    gaps: list[DocxGap],
    opts: DocxOptions,
) -> DocxDocument | DocxFailure:
    if opts.allow_empty_static:
        return DocxDocument(
            outcome="usable",
            metadata=meta,
            sections=tuple(sections),
            footnotes=(),
            endnotes=(),
            comments=(),
            plain_reading_order="",
            canonical_structured="",
            markdown="" if opts.include_markdown else None,
            text_spans=(),
            embeddings=(),
            gaps=tuple(gaps),
        )
    if opts.escalation_policy == "fail_on_unusable":
        return DocxFailure("empty_static", "DOCX contains no extractable text")
    gaps.append(DocxGap(code="empty_static", message="DOCX contains no content"))
    return DocxDocument(
        outcome="partial",
        metadata=meta,
        sections=tuple(sections),
        footnotes=(),
        endnotes=(),
        comments=(),
        plain_reading_order="",
        canonical_structured="",
        markdown="" if opts.include_markdown else None,
        text_spans=(),
        embeddings=(),
        gaps=tuple(gaps),
    )


def _append_notes_to_streams(
    footnotes: tuple[tuple[str, str], ...],
    endnotes: tuple[tuple[str, str], ...],
    comments: tuple[tuple[str, str], ...],
    plain_segments: list[tuple[str, bool]],
    structured_lines: list[str],
) -> None:
    note_groups = (
        ("Footnote", footnotes),
        ("Endnote", endnotes),
        ("Comment", comments),
    )
    for label, entries in note_groups:
        for nid, ntxt in entries:
            line = f"{label} {nid}: {ntxt}"
            if plain_segments:
                plain_segments.append(("\n", False))
            plain_segments.append((line, False))
            structured_lines.append(line)


def _build_docx_document(
    state: _DocxPackageState,
    body: etree._Element,
    opts: DocxOptions,
) -> DocxDocument | DocxFailure:
    built = _build_sections_and_flows(state, body)
    if isinstance(built, DocxFailure):
        return built
    sections, section_flows, plain_segments, structured_lines = built

    footnotes = _extract_footnotes(state)
    endnotes = _extract_endnotes(state)
    comments = _extract_comments(state)
    if isinstance(footnotes, DocxFailure):
        return footnotes
    if isinstance(endnotes, DocxFailure):
        return endnotes
    if isinstance(comments, DocxFailure):
        return comments
    _append_notes_to_streams(
        footnotes, endnotes, comments, plain_segments, structured_lines
    )

    notices = ("unextracted_media",) if state.media_count > 0 else ()
    meta = DocxMetadata(
        declared=_parse_declared_metadata(state.xml_by_fold),
        media_count=state.media_count,
        computed_notices=notices,
    )
    gaps = _collect_docx_gaps(state)

    if not plain_segments and not state.embeddings:
        return _handle_empty_docx(meta, sections, gaps, opts)

    plain, spans = _build_spans(plain_segments, opts.span_basis)
    markdown_text = (
        _build_markdown_doc(section_flows, footnotes, endnotes, comments)
        if opts.include_markdown
        else None
    )
    outcome: Literal["usable", "partial"] = "partial" if gaps else "usable"
    return DocxDocument(
        outcome=outcome,
        metadata=meta,
        sections=tuple(sections),
        footnotes=footnotes,
        endnotes=endnotes,
        comments=comments,
        plain_reading_order=plain,
        canonical_structured="\n".join(structured_lines),
        markdown=markdown_text,
        text_spans=spans,
        embeddings=tuple(state.embeddings),
        gaps=tuple(gaps),
    )


def _extract_docx_open(
    stream: BinaryIO, byte_length: int, opts: DocxOptions
) -> DocxDocument | DocxFailure:
    prefix_err = _check_docx_prefix(stream.read(512), byte_length)
    if prefix_err is not None:
        return prefix_err
    stream.seek(0)
    loaded = _load_docx_package(stream, opts)
    if isinstance(loaded, DocxFailure):
        return loaded
    doc_raw = loaded.xml_by_fold.get("word/document.xml")
    if doc_raw is None:
        return DocxFailure(
            "typed_target_mismatch",
            "Missing required word/document.xml part",
        )
    doc_root = _parse_part_xml(doc_raw, "word/document.xml")
    if isinstance(doc_root, DocxFailure):
        return doc_root
    body = next((c for c in doc_root if _split_tag(c.tag)[1] == "body"), None)
    if body is None:
        return DocxFailure(
            "corrupt_or_empty_document",
            "word/document.xml lacks required w:body element",
        )
    loaded.rels_map = _parse_rels(
        loaded.xml_by_fold, "word/_rels/document.xml.rels", "word/document.xml"
    )
    loaded.numbering = _build_numbering_state(loaded.xml_by_fold)
    return _build_docx_document(loaded, body, opts)


def extract_docx(
    source: bytes | str | PathLike[str],
    *,
    options: DocxOptions | None = None,
) -> DocxDocument | DocxFailure:
    """Validate and extract a DOCX container into sections, revisions, and embeddings."""
    opts = options if options is not None else DocxOptions()
    try:
        with open_regular_source(
            source, max_input_bytes=opts.max_input_bytes
        ) as opened:
            return _extract_docx_open(opened.stream, opened.byte_length, opts)
    except SecurityError as exc:
        return _map_security_error(exc.code, exc.reason, exc.detail)
    except zipfile.BadZipFile as exc:
        return DocxFailure(
            "corrupt_or_empty_document",
            "Corrupt or invalid DOCX archive",
            detail=str(exc),
        )


def _verify_docx_for_embedding(
    source: bytes | str | PathLike[str], opts: DocxOptions
) -> DocxFailure | None:
    with open_regular_source(source, max_input_bytes=opts.max_input_bytes) as opened:
        prefix_err = _check_docx_prefix(opened.stream.read(512), opened.byte_length)
        if prefix_err is not None:
            return prefix_err
        opened.stream.seek(0)
        with zipfile.ZipFile(opened.stream, mode="r") as zf:
            kind = classify_pk_container(zf, max_entries=10_000)
            if kind == "disallowed_macro":
                return DocxFailure(
                    "disallowed_format",
                    "Macro-enabled Word container (.docm) is disallowed",
                )
            if kind != "docx":
                return DocxFailure(
                    "typed_target_mismatch",
                    f"PK container classified as '{kind}', expected 'docx'",
                )
    return None


def extract_embedding(
    source: bytes | str | PathLike[str],
    *,
    locator: str,
    expected_sha256: str | None = None,
    options: DocxOptions | None = None,
) -> bytes | DocxFailure:
    """Retrieve bounded, SHA-256-verified bytes for a ``word/embeddings/*`` entry."""
    opts = options if options is not None else DocxOptions()
    try:
        verify_err = _verify_docx_for_embedding(source, opts)
        if verify_err is not None:
            return verify_err
        norm_locator = normalize_entry_name(locator)
        if not norm_locator.casefold().startswith("word/embeddings/"):
            return DocxFailure(
                "artifact_not_found",
                f"DOCX embedding locator must reside under word/embeddings/: '{locator}'",
            )
        return read_verified_zip_member(
            source,
            locator=norm_locator,
            expected_sha256=expected_sha256,
            limits=_docx_zip_limits(opts),
        )
    except SecurityError as exc:
        return _map_security_error(exc.code, exc.reason, exc.detail)
    except zipfile.BadZipFile as exc:
        return DocxFailure(
            "corrupt_or_empty_document",
            "Corrupt or invalid DOCX archive",
            detail=str(exc),
        )
