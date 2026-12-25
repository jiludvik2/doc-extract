"""Independent streaming XLSX extraction module (formulas, epochs, governance, OPD-2)."""

from __future__ import annotations

import posixpath
import re
import zipfile
from dataclasses import dataclass, field
from os import PathLike
from typing import BinaryIO, Literal, TypeAlias, assert_never, cast

from lxml import etree

from doc_extract._security.error import SecurityError, SecurityErrorCode
from doc_extract._security.fs import open_regular_source
from doc_extract._security.xml import (
    create_hardened_xml_parser,
    iterparse_xml_stream,
    scan_prolog_for_doctype,
)
from doc_extract._security.zip import (
    ValidatedZipEntry,
    ZipLimits,
    classify_pk_container,
    normalize_and_validate_entries,
    stream_entry_verified,
)

SpanBasis: TypeAlias = Literal["utf8_bytes", "unicode_codepoints"]

CellValueKind: TypeAlias = Literal[
    "empty", "string", "number", "boolean", "error", "date_serial"
]

XlsxFailureCode: TypeAlias = Literal[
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
]

XlsxGapCode: TypeAlias = Literal[
    "budget_limit",
    "suppressed_hidden_sheets",
    "empty_static",
]

_PK_MAGICS = (b"PK\x03\x04", b"PK\x05\x06")
_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_PROLOG_SCAN_CAP = 65_536
_MAX_EXCEL_COL = 16_384

_SS_NS_SET = frozenset(
    {
        "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
        "http://purl.oclc.org/ooxml/spreadsheetml/main",
    }
)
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

_BUILTIN_NUMFMTS: dict[int, str] = {
    0: "General",
    1: "0",
    2: "0.00",
    3: "#,##0",
    4: "#,##0.00",
    9: "0%",
    10: "0.00%",
    11: "0.00E+00",
    12: "# ?/?",
    13: "# ??/??",
    14: "mm-dd-yy",
    15: "d-mmm-yy",
    16: "d-mmm",
    17: "mmm-yy",
    18: "h:mm AM/PM",
    19: "h:mm:ss AM/PM",
    20: "h:mm",
    21: "h:mm:ss",
    22: "m/d/yy h:mm",
    37: "#,##0 ;(#,##0)",
    38: "#,##0 ;[Red](#,##0)",
    39: "#,##0.00;(#,##0.00)",
    40: "#,##0.00;[Red](#,##0.00)",
    45: "mm:ss",
    46: "[h]:mm:ss",
    47: "mmss.0",
    49: "@",
}

_BUILTIN_DATE_IDS = frozenset(range(14, 23)) | frozenset({45, 46, 47})
_DATE_TOKEN_RE = re.compile(r"[ymdhs]", re.IGNORECASE)
_QUOTED_SEGMENT_RE = re.compile(r'"[^"]*"|\\.')
_BRACKET_LOCALE_RE = re.compile(r"\[[^\]]*\]")
_COL_LETTER_CACHE: dict[str, int] = {chr(65 + i): i + 1 for i in range(26)}
_DEFAULT_XF_INFO: tuple[str, bool, Literal["rendered", "unrendered"]] = (
    "General",
    False,
    "rendered",
)


@dataclass(frozen=True, slots=True)
class XlsxFailure:
    """Typed terminal failure returned by ``extract_xlsx``."""

    error_code: XlsxFailureCode
    reason: str
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class XlsxOptions:
    """Extraction options and streaming resource caps (OPD-2: uncapped rows/cells)."""

    escalation_policy: Literal["fail_on_unusable", "signal_external_needs"] = (
        "signal_external_needs"
    )
    allow_empty_static: bool = False
    span_basis: SpanBasis = "utf8_bytes"
    max_cells: int | None = None
    max_rows: int | None = None
    max_input_bytes: int = 64 * 1024 * 1024
    max_buffered_member_bytes: int = 16 * 1024 * 1024
    max_streamed_part_bytes: int = 64 * 1024 * 1024
    max_total_uncompressed_bytes: int = 256 * 1024 * 1024
    max_expansion_ratio: float = 100.0
    ratio_floor_bytes: int = 1024 * 1024
    include_markdown: bool = False


@dataclass(frozen=True, slots=True)
class XlsxDeclaredMetadata:
    """Author-declared metadata from ``docProps/core.xml``."""

    title: str | None = None
    author: str | None = None
    subject: str | None = None


@dataclass(frozen=True, slots=True)
class XlsxGovernanceLabel:
    """Enterprise sensitivity/classification label parsed from OOXML parts."""

    system: str
    label: str
    raw_id: str | None = None


@dataclass(frozen=True, slots=True)
class XlsxMetadata:
    """Isolated declared metadata, notices, and sensitivity governance labels."""

    declared: XlsxDeclaredMetadata = XlsxDeclaredMetadata()
    computed_notices: tuple[str, ...] = ()
    governance_labels: tuple[XlsxGovernanceLabel, ...] = ()


@dataclass(frozen=True, slots=True)
class XlsxCell:
    """Typed workbook cell preserving unexecuted formulas, formats, and serial flags."""

    coordinate: str
    value_kind: CellValueKind
    cached_value: str | None
    formula: str | None
    number_format: str
    display_basis: Literal["rendered", "unrendered"]
    is_1900_serial_60: bool = False


@dataclass(frozen=True, slots=True)
class XlsxComment:
    """Cell note or Microsoft 365 threaded comment."""

    coordinate: str
    author: str | None
    text: str
    is_threaded: bool


@dataclass(frozen=True, slots=True)
class XlsxSheet:
    """Worksheet data with visibility state, hidden axes, and cell comments."""

    name: str
    visibility: Literal["visible", "hidden", "very_hidden"]
    rows: tuple[tuple[XlsxCell, ...], ...]
    hidden_rows: tuple[int, ...] = ()
    hidden_columns: tuple[str, ...] = ()
    comments: tuple[XlsxComment, ...] = ()


@dataclass(frozen=True, slots=True)
class XlsxGap:
    """Coverage gap emitted for OPD-2 budget truncation, hidden sheets, or empty."""

    code: XlsxGapCode
    message: str
    location: str | None = None
    count: int | None = None


@dataclass(frozen=True, slots=True)
class XlsxSpan:
    """Source-content span offset indexing ``XlsxWorkbook.plain_reading_order``."""

    start: int
    end: int
    basis: SpanBasis


@dataclass(frozen=True, slots=True)
class XlsxWorkbook:
    """Extracted XLSX workbook with epoch, sheets, TSV projections, and spans."""

    outcome: Literal["usable", "partial"]
    metadata: XlsxMetadata
    date_epoch: Literal[1900, 1904]
    sheets: tuple[XlsxSheet, ...]
    plain_reading_order: str
    canonical_structured: str
    markdown: str | None
    text_spans: tuple[XlsxSpan, ...]
    gaps: tuple[XlsxGap, ...]


@dataclass(frozen=True, slots=True)
class _SheetMeta:
    name: str
    visibility: Literal["visible", "hidden", "very_hidden"]
    path: str


@dataclass(frozen=True, slots=True)
class _WorksheetTags:
    c: str
    v: str
    f: str
    inline_s: str


_NO_NS_TAGS = _WorksheetTags(c="c", v="v", f="f", inline_s="is")


@dataclass(slots=True)
class _WorkbookContext:
    entries_by_fold: dict[str, ValidatedZipEntry] = field(default_factory=dict)
    buffered_by_fold: dict[str, bytes] = field(default_factory=dict)
    sst: list[str] = field(default_factory=list)
    xf_formats: list[tuple[str, bool, Literal["rendered", "unrendered"]]] = field(
        default_factory=list
    )
    persons: dict[str, str] = field(default_factory=dict)
    date_epoch: Literal[1900, 1904] = 1900
    cells_scanned: int = 0
    rows_scanned: int = 0
    budget_hit: bool = False


def _map_security_error(
    code: SecurityErrorCode, reason: str, detail: str | None
) -> XlsxFailure:
    mapped: XlsxFailureCode
    match code:
        case "unsafe_filesystem_path":
            mapped = "unsafe_filesystem_path"
        case "input_size_exceeded":
            mapped = "input_size_exceeded"
        case "zip_bomb_or_budget_exceeded":
            mapped = "zip_bomb_or_budget_exceeded"
        case "unsafe_archive_path":
            mapped = "unsafe_archive_path"
        case "unsafe_archive_symlink":
            mapped = "unsafe_archive_symlink"
        case "duplicate_case_entry":
            mapped = "duplicate_case_entry"
        case "locked_or_unsafe":
            mapped = "locked_or_unsafe"
        case "forbidden_xml_doctype":
            mapped = "forbidden_xml_doctype"
        case "artifact_not_found" | "sha256_mismatch" | "corrupt_or_empty_archive":
            mapped = "corrupt_or_empty_document"
        case _:
            assert_never(code)
    return XlsxFailure(mapped, reason, detail)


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


def _col_index_to_letter(index: int) -> str:
    chars: list[str] = []
    n = index
    while n > 0:
        n, rem = divmod(n - 1, 26)
        chars.append(chr(65 + rem))
    return "".join(reversed(chars))


def _col_letter_to_index(letters: str) -> int:
    total = 0
    for ch in letters.upper():
        total = total * 26 + (ord(ch) - 64)
    return total


def _parse_col_index(raw_coord: str) -> int | None:
    letters = raw_coord.rstrip("0123456789")
    if not letters or len(letters) == len(raw_coord):
        return None
    cached = _COL_LETTER_CACHE.get(letters)
    if cached is not None:
        return cached
    if not (letters.isascii() and letters.isalpha()):
        return None
    idx = _col_letter_to_index(letters)
    if len(_COL_LETTER_CACHE) < 1024:
        _COL_LETTER_CACHE[letters] = idx
    return idx


def _build_spans(
    segments: list[tuple[str, bool]], basis: SpanBasis
) -> tuple[str, tuple[XlsxSpan, ...]]:
    parts: list[str] = []
    spans: list[XlsxSpan] = []
    cursor = 0
    for segment_text, is_synthetic_framing in segments:
        if not segment_text:
            continue
        parts.append(segment_text)
        width = (
            len(segment_text)
            if (basis != "utf8_bytes" or segment_text.isascii())
            else len(segment_text.encode("utf-8"))
        )
        end = cursor + width
        if not is_synthetic_framing and end > cursor:
            spans.append(XlsxSpan(start=cursor, end=end, basis=basis))
        cursor = end
    return "".join(parts), tuple(spans)


def _check_xlsx_prefix(head: bytes, byte_length: int) -> XlsxFailure | None:
    if byte_length == 0:
        return XlsxFailure("corrupt_or_empty_document", "Empty XLSX input")
    if head.startswith(_OLE2_MAGIC):
        return XlsxFailure(
            "disallowed_format",
            "Legacy OLE2 .xls binary format is disallowed for doc_extract.xlsx",
        )
    if not head.startswith(_PK_MAGICS):
        return XlsxFailure(
            "typed_target_mismatch",
            "Input does not start with a PK archive signature",
        )
    return None


def _is_streamed_xml(folded: str) -> bool:
    return folded == "xl/sharedstrings.xml" or (
        folded.startswith("xl/worksheets/") and folded.endswith(".xml")
    )


def _should_buffer_part(folded: str) -> bool:
    return folded.endswith(".rels") or (
        folded.endswith(".xml") and not _is_streamed_xml(folded)
    )


def _validate_and_index_zip(
    zf: zipfile.ZipFile, opts: XlsxOptions
) -> _WorkbookContext | XlsxFailure:
    kind = classify_pk_container(zf, max_entries=10_000)
    if kind == "disallowed_macro":
        return XlsxFailure(
            "disallowed_format",
            "Macro-enabled Excel container (.xlsm) is disallowed",
        )
    if kind != "xlsx":
        return XlsxFailure(
            "typed_target_mismatch",
            f"PK container classified as '{kind}', expected 'xlsx'",
        )

    entries = normalize_and_validate_entries(zf, max_entries=10_000)
    ctx = _WorkbookContext()
    total_bytes = 0
    for entry in entries:
        if entry.normalized_name.endswith("/") or entry.info.is_dir():
            continue
        folded = entry.normalized_name.casefold()
        ctx.entries_by_fold[folded] = entry
        streamed = _is_streamed_xml(folded)
        collect = _should_buffer_part(folded)
        limits = ZipLimits(
            max_entries=10_000,
            max_total_uncompressed_bytes=opts.max_total_uncompressed_bytes,
            max_member_bytes=(
                opts.max_streamed_part_bytes
                if streamed
                else opts.max_buffered_member_bytes
            ),
            max_expansion_ratio=opts.max_expansion_ratio,
            ratio_floor_bytes=opts.ratio_floor_bytes,
            max_input_bytes=opts.max_input_bytes,
        )
        res = stream_entry_verified(
            zf, entry.info, limits=limits, collect_bytes=collect
        )
        total_bytes += res.size_bytes
        if total_bytes > opts.max_total_uncompressed_bytes:
            return XlsxFailure(
                "zip_bomb_or_budget_exceeded",
                f"Cumulative XLSX uncompressed bytes {total_bytes} exceeds cap "
                f"{opts.max_total_uncompressed_bytes}",
            )
        if collect:
            raw_part = res.content or b""
            if not raw_part:
                return XlsxFailure(
                    "corrupt_or_empty_document",
                    f"Empty XML part '{res.normalized_name}'",
                )
            scan_prolog_for_doctype(raw_part[:_PROLOG_SCAN_CAP])
            ctx.buffered_by_fold[folded] = raw_part
        elif folded.endswith(".xml"):
            with zf.open(entry.info, "r") as handle:
                head = handle.read(_PROLOG_SCAN_CAP)
            scan_prolog_for_doctype(head)
    return ctx


def _parse_buffered_xml(raw: bytes, part_name: str) -> etree._Element | XlsxFailure:
    try:
        root = etree.fromstring(raw, parser=create_hardened_xml_parser())
    except etree.XMLSyntaxError as exc:
        return XlsxFailure(
            "corrupt_or_empty_document",
            f"Malformed XML in '{part_name}'",
            detail=str(exc),
        )
    if root.getroottree().docinfo.doctype:
        return XlsxFailure(
            "forbidden_xml_doctype",
            f"Forbidden DOCTYPE in '{part_name}'",
        )
    return root


def _parse_declared_metadata(ctx: _WorkbookContext) -> XlsxDeclaredMetadata:
    raw = ctx.buffered_by_fold.get("docprops/core.xml")
    if raw is None:
        return XlsxDeclaredMetadata()
    root = _parse_buffered_xml(raw, "docProps/core.xml")
    if isinstance(root, XlsxFailure):
        return XlsxDeclaredMetadata()
    fields: dict[str, str] = {}
    for child in root:
        _, local = _split_tag(child.tag)
        if child.text and child.text.strip():
            fields[local] = child.text.strip()
    return XlsxDeclaredMetadata(
        title=fields.get("title"),
        author=fields.get("creator"),
        subject=fields.get("subject"),
    )


def _parse_governance_labels(ctx: _WorkbookContext) -> tuple[XlsxGovernanceLabel, ...]:
    labels: list[XlsxGovernanceLabel] = []
    seen: set[tuple[str, str]] = set()
    for folded in sorted(ctx.buffered_by_fold):
        if folded.endswith("labelinfo.xml"):
            root = _parse_buffered_xml(ctx.buffered_by_fold[folded], folded)
            if isinstance(root, XlsxFailure):
                continue
            for el in root.iter():
                if _split_tag(el.tag)[1].lower() != "label":
                    continue
                if el.attrib.get("enabled", "1") == "0":
                    continue
                name = el.attrib.get("name", "").strip()
                if name and ("mip_label_info", name) not in seen:
                    seen.add(("mip_label_info", name))
                    labels.append(
                        XlsxGovernanceLabel(
                            system="mip_label_info",
                            label=name,
                            raw_id=el.attrib.get("id"),
                        )
                    )
        elif folded == "docprops/custom.xml":
            _parse_custom_governance_props(ctx.buffered_by_fold[folded], seen, labels)
    return tuple(labels)


def _parse_custom_governance_props(
    raw: bytes,
    seen: set[tuple[str, str]],
    labels: list[XlsxGovernanceLabel],
) -> None:
    root = _parse_buffered_xml(raw, "docProps/custom.xml")
    if isinstance(root, XlsxFailure):
        return
    for prop in root:
        if _split_tag(prop.tag)[1] != "property":
            continue
        pname = prop.attrib.get("name", "")
        val = "".join(t.text or "" for t in prop.iter() if t.text).strip()
        if not val:
            continue
        lower_name = pname.lower()
        if "msip_label_" in lower_name and lower_name.endswith("_name"):
            sys_name = "mip_custom_prop"
        elif "classification" in lower_name or "boldon" in lower_name:
            sys_name = "boldon_james"
        else:
            continue
        if (sys_name, val) not in seen:
            seen.add((sys_name, val))
            labels.append(XlsxGovernanceLabel(system=sys_name, label=val, raw_id=pname))


def _resolve_ooxml_target(base_part: str, target: str) -> str:
    cleaned = target.replace("\\", "/")
    if cleaned.startswith("/"):
        return cleaned.lstrip("/")
    return posixpath.normpath(posixpath.join(posixpath.dirname(base_part), cleaned))


def _parse_rels(
    ctx: _WorkbookContext, rels_fold: str, base_part: str
) -> dict[str, tuple[str, str]]:
    raw = ctx.buffered_by_fold.get(rels_fold)
    if raw is None:
        return {}
    root = _parse_buffered_xml(raw, rels_fold)
    if isinstance(root, XlsxFailure):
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
            out[rid] = (rtype, _resolve_ooxml_target(base_part, target))
    return out


def _load_styles(ctx: _WorkbookContext) -> None:
    raw = ctx.buffered_by_fold.get("xl/styles.xml")
    if raw is None:
        return
    root = _parse_buffered_xml(raw, "xl/styles.xml")
    if isinstance(root, XlsxFailure):
        return
    custom: dict[int, str] = dict(_BUILTIN_NUMFMTS)
    for el in root.iter():
        ns, local = _split_tag(el.tag)
        if local == "numFmt" and (ns in _SS_NS_SET or not ns):
            nfid_str = el.attrib.get("numFmtId", "")
            if nfid_str.isdigit():
                custom[int(nfid_str)] = el.attrib.get("formatCode", "General")
    for child in root:
        c_ns, c_local = _split_tag(child.tag)
        if c_local != "cellXfs" or (c_ns and c_ns not in _SS_NS_SET):
            continue
        for xf in child:
            if _split_tag(xf.tag)[1] != "xf":
                continue
            nfid_str = xf.attrib.get("numFmtId", "0")
            nfid = int(nfid_str) if nfid_str.isdigit() else 0
            fmt_code = custom.get(nfid, "General")
            is_date = _is_date_format(nfid, fmt_code)
            basis: Literal["rendered", "unrendered"] = (
                "unrendered" if fmt_code != "General" else "rendered"
            )
            ctx.xf_formats.append((fmt_code, is_date, basis))


def _extract_si_text(si_el: etree._Element) -> str:
    parts: list[str] = []
    for child in si_el:
        _, local = _split_tag(child.tag)
        if local == "t" and child.text:
            parts.append(child.text)
        elif local == "r":
            parts.extend(
                sub.text for sub in child if _split_tag(sub.tag)[1] == "t" and sub.text
            )
    return "".join(parts)


def _clear_elem_and_preceding(el: etree._Element) -> None:
    el.clear()
    parent = el.getparent()
    while parent is not None and el.getprevious() is not None:
        del parent[0]


def _load_shared_strings(zf: zipfile.ZipFile, ctx: _WorkbookContext) -> None:
    entry = ctx.entries_by_fold.get("xl/sharedstrings.xml")
    if entry is None:
        return
    with zf.open(entry.info, "r") as stream:
        for _event, elem in iterparse_xml_stream(
            cast(BinaryIO, stream), events=("end",), tag="{*}si"
        ):
            ctx.sst.append(_extract_si_text(elem))
            _clear_elem_and_preceding(elem)


def _load_persons(ctx: _WorkbookContext) -> None:
    raw = ctx.buffered_by_fold.get("xl/persons/person.xml")
    if raw is None:
        return
    root = _parse_buffered_xml(raw, "xl/persons/person.xml")
    if isinstance(root, XlsxFailure):
        return
    for el in root.iter():
        if _split_tag(el.tag)[1] == "person":
            pid = el.attrib.get("id", "")
            name = el.attrib.get("displayName", "").strip()
            if pid and name:
                ctx.persons[pid] = name


def _parse_workbook_meta(
    ctx: _WorkbookContext,
) -> tuple[list[_SheetMeta], Literal[1900, 1904]] | XlsxFailure:
    raw = ctx.buffered_by_fold.get("xl/workbook.xml")
    if raw is None:
        return XlsxFailure("typed_target_mismatch", "Missing required xl/workbook.xml")
    root = _parse_buffered_xml(raw, "xl/workbook.xml")
    if isinstance(root, XlsxFailure):
        return root

    epoch: Literal[1900, 1904] = 1900
    for el in root:
        if _split_tag(el.tag)[1] == "workbookPr":
            if el.attrib.get("date1904") in ("1", "true", "True"):
                epoch = 1904
            break

    rels = _parse_rels(ctx, "xl/_rels/workbook.xml.rels", "xl/workbook.xml")
    sheets: list[_SheetMeta] = []
    for sh in root.iter():
        if _split_tag(sh.tag)[1] != "sheet":
            continue
        name = sh.attrib.get("name", "")
        raw_state = sh.attrib.get("state", "visible")
        vis: Literal["visible", "hidden", "very_hidden"]
        if raw_state == "hidden":
            vis = "hidden"
        elif raw_state == "veryHidden":
            vis = "very_hidden"
        else:
            vis = "visible"
        rid = _get_rel_id(sh)
        target_path = rels[rid][1] if rid in rels else ""
        sheets.append(_SheetMeta(name=name, visibility=vis, path=target_path))
    return sheets, epoch


def _parse_legacy_comments(
    ctx: _WorkbookContext, comments_path: str
) -> list[XlsxComment]:
    raw = ctx.buffered_by_fold.get(comments_path.casefold())
    if raw is None:
        return []
    root = _parse_buffered_xml(raw, comments_path)
    if isinstance(root, XlsxFailure):
        return []
    authors = [
        el.text.strip()
        for el in root.iter()
        if _split_tag(el.tag)[1] == "author" and el.text
    ]
    out: list[XlsxComment] = []
    for cm in root.iter():
        if _split_tag(cm.tag)[1] != "comment":
            continue
        coord = cm.attrib.get("ref", "")
        aid_str = cm.attrib.get("authorId", "")
        author = (
            authors[int(aid_str)]
            if aid_str.isdigit() and int(aid_str) < len(authors)
            else None
        )
        text = " ".join(
            "".join(
                t.text or ""
                for t in cm.iter()
                if _split_tag(t.tag)[1] == "t" and t.text
            ).split()
        )
        if coord and text:
            out.append(
                XlsxComment(
                    coordinate=coord, author=author, text=text, is_threaded=False
                )
            )
    return out


def _parse_threaded_comments(ctx: _WorkbookContext, tc_path: str) -> list[XlsxComment]:
    raw = ctx.buffered_by_fold.get(tc_path.casefold())
    if raw is None:
        return []
    root = _parse_buffered_xml(raw, tc_path)
    if isinstance(root, XlsxFailure):
        return []
    out: list[XlsxComment] = []
    for tc in root.iter():
        if _split_tag(tc.tag)[1] != "threadedComment":
            continue
        coord = tc.attrib.get("ref", "")
        pid = tc.attrib.get("personId", "")
        author = ctx.persons.get(pid)
        text = " ".join(
            "".join(
                t.text or ""
                for t in tc.iter()
                if _split_tag(t.tag)[1] == "text" and t.text
            ).split()
        )
        if coord and text:
            out.append(
                XlsxComment(
                    coordinate=coord, author=author, text=text, is_threaded=True
                )
            )
    return out


def _collect_sheet_comments(
    ctx: _WorkbookContext, sheet_path: str
) -> tuple[XlsxComment, ...]:
    rels_fold = (
        f"{posixpath.dirname(sheet_path)}/_rels/{posixpath.basename(sheet_path)}.rels"
    ).casefold()
    rels = _parse_rels(ctx, rels_fold, sheet_path)
    out: list[XlsxComment] = []
    found_legacy = False
    for rtype, target in rels.values():
        if rtype.endswith("/comments"):
            out.extend(_parse_legacy_comments(ctx, target))
            found_legacy = True
        elif "threadedcomment" in rtype.lower():
            out.extend(_parse_threaded_comments(ctx, target))
    if not found_legacy:
        fallback = sheet_path.replace("worksheets/sheet", "comments")
        if fallback != sheet_path:
            out.extend(_parse_legacy_comments(ctx, fallback))
    return tuple(out)


def _is_date_format(num_fmt_id: int, format_code: str) -> bool:
    if num_fmt_id in _BUILTIN_DATE_IDS:
        return True
    stripped = _QUOTED_SEGMENT_RE.sub("", format_code)
    stripped = _BRACKET_LOCALE_RE.sub("", stripped)
    return bool(_DATE_TOKEN_RE.search(stripped))


def _check_is_1900_serial_60(
    raw_val: str | None, value_kind: CellValueKind, epoch: Literal[1900, 1904]
) -> bool:
    if epoch != 1900 or value_kind != "date_serial" or raw_val is None:
        return False
    try:
        num = float(raw_val)
    except ValueError:
        return False
    return 60.0 <= num < 61.0


def _tags_for_row(row_tag: object) -> _WorksheetTags:
    if isinstance(row_tag, str) and row_tag.startswith("{"):
        end = row_tag.find("}")
        if end != -1:
            prefix = row_tag[: end + 1]
            return _WorksheetTags(
                c=f"{prefix}c",
                v=f"{prefix}v",
                f=f"{prefix}f",
                inline_s=f"{prefix}is",
            )
    return _NO_NS_TAGS


def _scan_cell_children(
    c_el: etree._Element,
    tags: _WorksheetTags,
) -> tuple[etree._Element | None, etree._Element | None, etree._Element | None]:
    f_el: etree._Element | None = None
    v_el: etree._Element | None = None
    is_el: etree._Element | None = None
    for child in c_el:
        ctag = child.tag
        if v_el is None and (
            ctag == tags.v
            or (isinstance(ctag, str) and (ctag == "v" or ctag.endswith("}v")))
        ):
            v_el = child
        elif f_el is None and (
            ctag == tags.f
            or (isinstance(ctag, str) and (ctag == "f" or ctag.endswith("}f")))
        ):
            f_el = child
        elif is_el is None and (
            ctag == tags.inline_s
            or (isinstance(ctag, str) and (ctag == "is" or ctag.endswith("}is")))
        ):
            is_el = child
    return f_el, v_el, is_el


def _decode_cell_value(
    c_el: etree._Element,
    ctype: str,
    *,
    is_date_fmt: bool,
    ctx: _WorkbookContext,
    tags: _WorksheetTags,
) -> tuple[CellValueKind, str | None, str | None]:
    f_el, v_el, is_el = _scan_cell_children(c_el, tags)
    formula = f_el.text if (f_el is not None and f_el.text) else None
    raw_v = v_el.text if v_el is not None else None

    result: tuple[CellValueKind, str | None, str | None]
    if ctype == "inlineStr":
        txt = _extract_si_text(is_el) if is_el is not None else ""
        result = ("string", txt, formula)
    elif ctype == "s":
        if raw_v is not None and raw_v.isdigit():
            idx = int(raw_v)
            val = ctx.sst[idx] if 0 <= idx < len(ctx.sst) else ""
            result = ("string", val, formula)
        else:
            result = ("empty", None, formula)
    elif ctype == "str":
        result = ("string", raw_v if v_el is not None else "", formula)
    elif ctype == "b":
        val_b = "TRUE" if raw_v == "1" else ("FALSE" if raw_v == "0" else raw_v)
        result = ("boolean", val_b, formula)
    elif ctype == "e":
        result = ("error", raw_v, formula)
    elif raw_v is None or raw_v == "":
        result = ("empty", None, formula)
    elif ctype == "d" or is_date_fmt:
        result = ("date_serial", raw_v, formula)
    else:
        result = ("number", raw_v, formula)
    return result


def _parse_cell(
    c_el: etree._Element,
    row_num: int,
    fallback_col: int,
    ctx: _WorkbookContext,
    tags: _WorksheetTags,
) -> tuple[XlsxCell, int]:
    raw_coord = c_el.get("r")
    col_idx = _parse_col_index(raw_coord) if raw_coord else None
    if col_idx is not None and raw_coord is not None:
        coord = raw_coord
    else:
        col_idx = fallback_col
        coord = f"{_col_index_to_letter(col_idx)}{row_num}"

    s_attr = c_el.get("s")
    fmt_info = _DEFAULT_XF_INFO
    if s_attr is not None and s_attr.isdigit():
        si = int(s_attr)
        if 0 <= si < len(ctx.xf_formats):
            fmt_info = ctx.xf_formats[si]

    ctype = c_el.get("t", "n")
    num_fmt, is_date_fmt, basis = fmt_info
    if ctype == "n" and not is_date_fmt and len(c_el) == 1 and c_el[0].tag == tags.v:
        raw_fast = c_el[0].text
        v_kind: CellValueKind = "number" if raw_fast else "empty"
        cached_val: str | None = raw_fast if raw_fast else None
        formula: str | None = None
        is_serial_60 = False
    else:
        v_kind, cached_val, formula = _decode_cell_value(
            c_el, ctype, is_date_fmt=is_date_fmt, ctx=ctx, tags=tags
        )
        is_serial_60 = v_kind == "date_serial" and _check_is_1900_serial_60(
            cached_val, v_kind, ctx.date_epoch
        )
    return (
        XlsxCell(
            coordinate=coord,
            value_kind=v_kind,
            cached_value=cached_val,
            formula=formula,
            number_format=num_fmt,
            display_basis=basis,
            is_1900_serial_60=is_serial_60,
        ),
        col_idx,
    )


def _record_hidden_col(elem: etree._Element, hidden_cols: set[str]) -> None:
    if elem.attrib.get("hidden") not in ("1", "true", "True"):
        return
    min_str = elem.attrib.get("min", "")
    max_str = elem.attrib.get("max", min_str)
    if not min_str.isdigit() or not max_str.isdigit():
        return
    start_c = max(1, int(min_str))
    end_c = min(_MAX_EXCEL_COL, int(max_str))
    for idx in range(start_c, end_c + 1):
        hidden_cols.add(_col_index_to_letter(idx))


def _stream_worksheet_rows(
    zf: zipfile.ZipFile,
    sheet_meta: _SheetMeta,
    ctx: _WorkbookContext,
    opts: XlsxOptions,
) -> XlsxSheet | None:
    entry = ctx.entries_by_fold.get(sheet_meta.path.casefold())
    comments = _collect_sheet_comments(ctx, sheet_meta.path)
    if entry is None:
        return None
    rows: list[tuple[XlsxCell, ...]] = []
    hidden_rows: list[int] = []
    hidden_cols: set[str] = set()
    tags: _WorksheetTags | None = None
    with zf.open(entry.info, "r") as stream:
        for _event, elem in iterparse_xml_stream(
            cast(BinaryIO, stream), events=("end",), tag=("{*}row", "{*}col")
        ):
            etag = elem.tag
            if isinstance(etag, str) and (etag == "col" or etag.endswith("}col")):
                _record_hidden_col(elem, hidden_cols)
                _clear_elem_and_preceding(elem)
                continue
            if tags is None:
                tags = _tags_for_row(etag)
            if opts.max_rows is not None and ctx.rows_scanned >= opts.max_rows:
                ctx.budget_hit = True
                _clear_elem_and_preceding(elem)
                break
            ctx.rows_scanned += 1
            r_attr = elem.get("r")
            row_num = (
                int(r_attr)
                if (r_attr is not None and r_attr.isdigit())
                else len(rows) + 1
            )
            if elem.get("hidden") in ("1", "true", "True"):
                hidden_rows.append(row_num)
            row_cells = _extract_row_cells(elem, row_num, ctx, opts, tags)
            _clear_elem_and_preceding(elem)
            if row_cells:
                rows.append(row_cells)
            if ctx.budget_hit:
                break

    sorted_cols = tuple(sorted(hidden_cols, key=lambda col: (len(col), col)))
    return XlsxSheet(
        name=sheet_meta.name,
        visibility=sheet_meta.visibility,
        rows=tuple(rows),
        hidden_rows=tuple(hidden_rows),
        hidden_columns=sorted_cols,
        comments=comments,
    )


def _extract_row_cells(
    row_el: etree._Element,
    row_num: int,
    ctx: _WorkbookContext,
    opts: XlsxOptions,
    tags: _WorksheetTags,
) -> tuple[XlsxCell, ...]:
    row_cells: list[XlsxCell] = []
    next_col = 1
    expected_c = tags.c
    for c_el in row_el:
        ctag = c_el.tag
        if ctag != expected_c and (
            not isinstance(ctag, str) or not (ctag == "c" or ctag.endswith("}c"))
        ):
            continue
        if opts.max_cells is not None and ctx.cells_scanned >= opts.max_cells:
            ctx.budget_hit = True
            break
        ctx.cells_scanned += 1
        cell, col_idx = _parse_cell(c_el, row_num, next_col, ctx, tags)
        next_col = col_idx + 1
        row_cells.append(cell)
    while (
        row_cells
        and row_cells[-1].value_kind == "empty"
        and row_cells[-1].formula is None
    ):
        row_cells.pop()
    return tuple(row_cells)


def _format_cell_text(cell: XlsxCell) -> str:
    if cell.formula is not None:
        formula_body = cell.formula.lstrip("=")
        raw = (
            f"={formula_body} ({cell.cached_value})"
            if cell.cached_value is not None
            else f"={formula_body}"
        )
    elif cell.cached_value is not None:
        raw = cell.cached_value
    else:
        return ""
    if raw.isprintable():
        return raw
    return " ".join(raw.replace("\t", " ").splitlines())


def _append_sheet_comments(
    sheet: XlsxSheet,
    segments: list[tuple[str, bool]],
    structured_lines: list[str],
    md_lines: list[str] | None,
) -> None:
    for comment in sheet.comments:
        cline = f"Comment {comment.coordinate}: {comment.text}"
        if segments and not segments[-1][0].endswith("\n"):
            segments.append(("\n", False))
        segments.append((cline, False))
        structured_lines.append(cline)
        if md_lines is not None:
            md_lines.append(cline)


def _append_sheet_projection(
    sheet: XlsxSheet,
    segments: list[tuple[str, bool]],
    structured_lines: list[str],
    md_lines: list[str] | None,
) -> None:
    if segments:
        segments.append(("\n\n", True))
    banner = f"[Sheet {sheet.name}]\n"
    segments.append((banner, True))
    structured_lines.append(f"[Sheet {sheet.name}]")
    if md_lines is not None:
        md_lines.append(f"## {sheet.name}")
    first_row_emitted = False
    for row in sheet.rows:
        formatted = [_format_cell_text(cell) for cell in row]
        if not any(formatted):
            continue
        tsv_line = "\t".join(formatted)
        if segments[-1][0] != banner:
            segments.append(("\n", False))
        segments.append((tsv_line, False))
        structured_lines.append(tsv_line)
        if md_lines is not None:
            md_lines.append("| " + " | ".join(formatted) + " |")
            if not first_row_emitted:
                md_lines.append("| " + " | ".join("---" for _ in formatted) + " |")
                first_row_emitted = True
    _append_sheet_comments(sheet, segments, structured_lines, md_lines)


def _project_sheets(
    sheets: tuple[XlsxSheet, ...], opts: XlsxOptions
) -> tuple[list[tuple[str, bool]], str, str | None]:
    segments: list[tuple[str, bool]] = []
    structured_lines: list[str] = []
    md_lines: list[str] | None = [] if opts.include_markdown else None

    for sheet in sheets:
        if sheet.visibility == "visible":
            _append_sheet_projection(sheet, segments, structured_lines, md_lines)

    md_text = "\n\n".join(md_lines) if md_lines is not None else None
    return segments, "\n".join(structured_lines), md_text


def _assemble_workbook(
    ctx: _WorkbookContext,
    sheet_metas: list[_SheetMeta],
    zf: zipfile.ZipFile,
    opts: XlsxOptions,
) -> XlsxWorkbook | XlsxFailure:
    built_sheets: list[XlsxSheet] = []
    hidden_count = 0
    for s_meta in sheet_metas:
        if s_meta.visibility in ("hidden", "very_hidden"):
            hidden_count += 1
        if ctx.budget_hit:
            continue
        sheet = _stream_worksheet_rows(zf, s_meta, ctx, opts)
        if sheet is not None:
            built_sheets.append(sheet)

    sheets_tuple = tuple(built_sheets)
    gaps: list[XlsxGap] = []
    if ctx.budget_hit:
        gaps.append(
            XlsxGap(
                code="budget_limit",
                message=(
                    f"Spreadsheet extraction stopped at caller cap "
                    f"(cells={ctx.cells_scanned}, rows={ctx.rows_scanned})"
                ),
                count=ctx.cells_scanned,
            )
        )
    if hidden_count > 0:
        gaps.append(
            XlsxGap(
                code="suppressed_hidden_sheets",
                message=(
                    f"Suppressed {hidden_count} hidden/very_hidden worksheet(s) "
                    "from default projections"
                ),
                count=hidden_count,
            )
        )

    meta = XlsxMetadata(
        declared=_parse_declared_metadata(ctx),
        computed_notices=(),
        governance_labels=_parse_governance_labels(ctx),
    )
    segments, structured, md_text = _project_sheets(sheets_tuple, opts)
    has_content = any(sh.rows or sh.comments for sh in sheets_tuple)
    if not has_content and not gaps:
        if opts.allow_empty_static:
            return XlsxWorkbook(
                outcome="usable",
                metadata=meta,
                date_epoch=ctx.date_epoch,
                sheets=sheets_tuple,
                plain_reading_order="",
                canonical_structured=structured,
                markdown="" if opts.include_markdown else None,
                text_spans=(),
                gaps=(),
            )
        if opts.escalation_policy == "fail_on_unusable":
            return XlsxFailure("empty_static", "Workbook contains no cell content")
        gaps.append(XlsxGap(code="empty_static", message="Workbook contains no data"))
        return XlsxWorkbook(
            outcome="partial",
            metadata=meta,
            date_epoch=ctx.date_epoch,
            sheets=sheets_tuple,
            plain_reading_order="",
            canonical_structured="",
            markdown="" if opts.include_markdown else None,
            text_spans=(),
            gaps=tuple(gaps),
        )

    plain, spans = _build_spans(segments, opts.span_basis)
    outcome: Literal["usable", "partial"] = "partial" if gaps else "usable"
    return XlsxWorkbook(
        outcome=outcome,
        metadata=meta,
        date_epoch=ctx.date_epoch,
        sheets=sheets_tuple,
        plain_reading_order=plain,
        canonical_structured=structured,
        markdown=md_text,
        text_spans=spans,
        gaps=tuple(gaps),
    )


def _process_open_xlsx(
    stream: BinaryIO, opts: XlsxOptions
) -> XlsxWorkbook | XlsxFailure:
    with zipfile.ZipFile(stream, mode="r") as zf:
        ctx = _validate_and_index_zip(zf, opts)
        if isinstance(ctx, XlsxFailure):
            return ctx
        wb_meta = _parse_workbook_meta(ctx)
        if isinstance(wb_meta, XlsxFailure):
            return wb_meta
        sheet_metas, epoch = wb_meta
        ctx.date_epoch = epoch
        _load_styles(ctx)
        _load_shared_strings(zf, ctx)
        _load_persons(ctx)
        return _assemble_workbook(ctx, sheet_metas, zf, opts)


def extract_xlsx(
    source: bytes | str | PathLike[str],
    *,
    options: XlsxOptions | None = None,
) -> XlsxWorkbook | XlsxFailure:
    """Stream and extract an XLSX workbook with unexecuted formulas and OPD-2 budgets."""
    opts = options if options is not None else XlsxOptions()
    try:
        with open_regular_source(
            source, max_input_bytes=opts.max_input_bytes
        ) as opened:
            head = opened.stream.read(512)
            prefix_err = _check_xlsx_prefix(head, opened.byte_length)
            if prefix_err is not None:
                return prefix_err
            opened.stream.seek(0)
            return _process_open_xlsx(opened.stream, opts)
    except SecurityError as exc:
        return _map_security_error(exc.code, exc.reason, exc.detail)
    except zipfile.BadZipFile as exc:
        return XlsxFailure(
            "corrupt_or_empty_document",
            "Corrupt or invalid XLSX archive",
            detail=str(exc),
        )
    except etree.XMLSyntaxError as exc:
        return XlsxFailure(
            "corrupt_or_empty_document",
            "Malformed XML in streamed XLSX worksheet or sharedStrings",
            detail=str(exc),
        )
