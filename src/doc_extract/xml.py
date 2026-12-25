"""Independent standalone XML extraction module."""

from __future__ import annotations

import re
from dataclasses import dataclass
from os import PathLike
from typing import Literal, TypeAlias, assert_never

from lxml import etree

from doc_extract._security.error import SecurityError, SecurityErrorCode
from doc_extract._security.fs import open_regular_source
from doc_extract._security.xml import (
    create_hardened_xml_parser,
    scan_prolog_for_doctype,
)

SpanBasis: TypeAlias = Literal["utf8_bytes", "unicode_codepoints"]

XmlFailureCode: TypeAlias = Literal[
    "unsafe_filesystem_path",
    "input_size_exceeded",
    "typed_target_mismatch",
    "corrupt_or_empty_document",
    "forbidden_xml_doctype",
    "empty_static",
]

XmlGapCode: TypeAlias = Literal["empty_static"]

_BINARY_MAGICS = (
    b"\x1f\x8b",
    b"BZh",
    b"\xfd7zXZ\x00",
    b"PK\x03\x04",
    b"PK\x05\x06",
    b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",
    b"Rar!\x1a\x07\x00",
    b"Rar!\x1a\x07\x01\x00",
)

_HTML_PROLOG_RE = re.compile(r"^(?:<!doctype\s+html\b|<html(?:\s|>|/))", re.IGNORECASE)
_ROOT_HEADER_RE = re.compile(r"^<[^>]*>")
_XMLNS_ATTR_RE = re.compile(
    r"""\bxmlns(?::[A-Za-z0-9_.-]+)?\s*=\s*["']([^"']+)["']""",
    re.IGNORECASE,
)
_XHTML_NS = "http://www.w3.org/1999/xhtml"
_PROLOG_SCAN_CAP = 65_536
_PDF_HEADER_RE = re.compile(rb"%PDF-[12]\.\d(?:[ \t]*(?:\r\n|\r|\n)|\Z)")
_PDF_PROSE_PREFIX_BYTES = frozenset(b" \t\"'>(:")


@dataclass(frozen=True, slots=True)
class XmlFailure:
    """Typed terminal failure returned by ``extract_xml``."""

    error_code: XmlFailureCode
    reason: str
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class XmlOptions:
    """Extraction options and input cap for standalone XML documents."""

    escalation_policy: Literal["fail_on_unusable", "signal_external_needs"] = (
        "signal_external_needs"
    )
    allow_empty_static: bool = False
    span_basis: SpanBasis = "utf8_bytes"
    max_input_bytes: int = 64 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class XmlMetadata:
    """Metadata reported by standalone XML parsing."""

    encoding: str | None = None
    computed_notices: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class XmlElement:
    """Immutable XML element node owned by ``doc_extract.xml``."""

    tag: str
    attributes: tuple[tuple[str, str], ...]
    text: str | None
    children: tuple[XmlElement, ...] = ()
    tail: str | None = None


@dataclass(frozen=True, slots=True)
class XmlGap:
    """Coverage gap emitted for empty standalone XML documents."""

    code: XmlGapCode
    message: str
    location: str | None = None


@dataclass(frozen=True, slots=True)
class XmlSpan:
    """Source-content span offset indexing ``XmlDocument.plain_reading_order``."""

    start: int
    end: int
    basis: SpanBasis


@dataclass(frozen=True, slots=True)
class XmlDocument:
    """Extracted standalone XML document tree, text projections, and spans."""

    outcome: Literal["usable", "partial"]
    metadata: XmlMetadata
    root_tag: str
    root: XmlElement
    plain_reading_order: str
    canonical_structured: str
    text_spans: tuple[XmlSpan, ...]
    gaps: tuple[XmlGap, ...]


@dataclass(slots=True)
class _BuildFrame:
    element: etree._Element
    child_elements: list[etree._Element]
    child_index: int
    built_children: list[XmlElement]


def _map_security_error(
    code: SecurityErrorCode, reason: str, detail: str | None
) -> XmlFailure:
    mapped: XmlFailureCode
    match code:
        case "unsafe_filesystem_path":
            mapped = "unsafe_filesystem_path"
        case "input_size_exceeded":
            mapped = "input_size_exceeded"
        case "forbidden_xml_doctype":
            mapped = "forbidden_xml_doctype"
        case (
            "zip_bomb_or_budget_exceeded"
            | "unsafe_archive_path"
            | "unsafe_archive_symlink"
            | "duplicate_case_entry"
            | "locked_or_unsafe"
            | "artifact_not_found"
            | "sha256_mismatch"
            | "corrupt_or_empty_archive"
        ):
            mapped = "corrupt_or_empty_document"
        case _:
            assert_never(code)
    return XmlFailure(mapped, reason, detail)


def _build_spans(
    segments: list[tuple[str, bool]], basis: SpanBasis
) -> tuple[str, tuple[XmlSpan, ...]]:
    parts: list[str] = []
    spans: list[XmlSpan] = []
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
            spans.append(XmlSpan(start=cursor, end=end, basis=basis))
        cursor = end
    return "".join(parts), tuple(spans)


def _decode_head_for_sniff(raw: bytes) -> str:
    head = raw[:_PROLOG_SCAN_CAP]
    enc = "latin-1"
    offset = 0
    if head.startswith(b"\xff\xfe\x00\x00"):
        enc, offset = "utf-32-le", 4
    elif head.startswith(b"\x00\x00\xfe\xff"):
        enc, offset = "utf-32-be", 4
    elif head.startswith(b"\xef\xbb\xbf"):
        enc, offset = "utf-8", 3
    elif head.startswith((b"\xff\xfe", b"\xfe\xff")):
        enc = "utf-16"
    elif len(head) >= 4 and head[1:4] == b"\x00\x00\x00":
        enc = "utf-32-le"
    elif len(head) >= 4 and head[:3] == b"\x00\x00\x00":
        enc = "utf-32-be"
    elif len(head) >= 2 and head[1:2] == b"\x00":
        enc = "utf-16-le"
    elif len(head) >= 2 and head[0:1] == b"\x00":
        enc = "utf-16-be"
    return head[offset:].decode(enc, errors="ignore")


def _skip_ws_comments_and_pis(text: str, *, skip_pis: bool) -> str:
    pos = 0
    length = len(text)
    while pos < length:
        if text[pos].isspace():
            pos += 1
        elif text.startswith("<!--", pos):
            end = text.find("-->", pos + 4)
            if end == -1:
                break
            pos = end + 3
        elif skip_pis and text.startswith("<?", pos):
            end = text.find("?>", pos + 2)
            if end == -1:
                break
            pos = end + 2
        else:
            break
    return text[pos:]


def _has_non_xhtml_xmlns(fragment: str) -> bool:
    header_match = _ROOT_HEADER_RE.match(fragment)
    if header_match is None:
        return False
    xmlns_matches = _XMLNS_ATTR_RE.findall(header_match.group(0))
    if not xmlns_matches:
        return False
    return _XHTML_NS not in {ns.lower() for ns in xmlns_matches}


def _has_pdf_header(raw: bytes) -> bool:
    sample = raw[:1036]
    stripped = sample.lstrip(b" \t\r\n\xef\xbb\xbf").lower()
    if stripped.startswith((b"<!doctype", b"<html", b"<?xml")):
        return False
    match = _PDF_HEADER_RE.search(sample)
    if match is None or match.start() >= 1024:
        return False
    pos = match.start()
    return not (pos > 0 and sample[pos - 1] in _PDF_PROSE_PREFIX_BYTES)


def _check_xml_target(raw: bytes) -> XmlFailure | None:
    if not raw or not raw.strip():
        return XmlFailure("corrupt_or_empty_document", "Empty XML payload")
    if (
        raw.startswith(_BINARY_MAGICS)
        or _has_pdf_header(raw)
        or (len(raw) >= 262 and raw[257:262] == b"ustar")
    ):
        return XmlFailure(
            "typed_target_mismatch",
            "Binary or compressed signature is not valid standalone XML",
        )
    head_text = _decode_head_for_sniff(raw)
    if len(raw) <= _PROLOG_SCAN_CAP and not head_text.strip():
        return XmlFailure("corrupt_or_empty_document", "Empty XML payload")
    after_comments = _skip_ws_comments_and_pis(head_text, skip_pis=False)
    if after_comments and not after_comments.startswith("<"):
        return XmlFailure(
            "typed_target_mismatch",
            "Input does not begin with an XML declaration or markup tag",
        )
    after_pis = _skip_ws_comments_and_pis(head_text, skip_pis=True)
    if _HTML_PROLOG_RE.match(after_pis) and not _has_non_xhtml_xmlns(after_pis):
        return XmlFailure(
            "typed_target_mismatch",
            "HTML or XHTML prolog should be extracted via doc_extract.html",
        )
    return None


def _build_xml_element_tree(root_el: etree._Element) -> XmlElement:
    stack: list[_BuildFrame] = [
        _BuildFrame(
            element=root_el,
            child_elements=[c for c in root_el if isinstance(c.tag, str)],
            child_index=0,
            built_children=[],
        )
    ]
    root_built: XmlElement | None = None
    while stack:
        frame = stack[-1]
        if frame.child_index < len(frame.child_elements):
            child = frame.child_elements[frame.child_index]
            frame.child_index += 1
            stack.append(
                _BuildFrame(
                    element=child,
                    child_elements=[c for c in child if isinstance(c.tag, str)],
                    child_index=0,
                    built_children=[],
                )
            )
            continue
        stack.pop()
        el = frame.element
        attrs = tuple((str(k), str(v)) for k, v in el.attrib.items())
        text_val = el.text if el.text is not None and el.text.strip() else None
        tail_val = el.tail if el.tail is not None and el.tail.strip() else None
        built = XmlElement(
            tag=str(el.tag),
            attributes=attrs,
            text=text_val,
            children=tuple(frame.built_children),
            tail=tail_val,
        )
        if stack:
            stack[-1].built_children.append(built)
        else:
            root_built = built
    assert root_built is not None
    return root_built


def _append_xml_tail(
    tail: str | None,
    depth: int,
    plain_lines: list[str],
    structured_lines: list[str],
) -> None:
    if tail is None:
        return
    cleaned = " ".join(tail.split())
    if cleaned:
        plain_lines.append(cleaned)
        structured_lines.append(f"{'  ' * max(depth - 1, 0)}{cleaned}")


def _collect_projections(
    root: XmlElement,
) -> tuple[list[tuple[str, bool]], str]:
    plain_lines: list[str] = []
    structured_lines: list[str] = []
    work: list[tuple[Literal["enter", "tail"], XmlElement, int]] = [("enter", root, 0)]
    while work:
        kind, node, depth = work.pop()
        if kind == "tail":
            _append_xml_tail(node.tail, depth, plain_lines, structured_lines)
            continue
        local = node.tag.split("}", 1)[1] if "}" in node.tag else node.tag
        indent = "  " * depth
        cleaned = " ".join(node.text.split()) if node.text is not None else ""
        if cleaned:
            plain_lines.append(cleaned)
            structured_lines.append(f"{indent}{local}: {cleaned}")
        elif node.children:
            structured_lines.append(f"{indent}{local}:")
        if node.tail is not None:
            work.append(("tail", node, depth))
        work.extend(("enter", child, depth + 1) for child in reversed(node.children))

    segments: list[tuple[str, bool]] = []
    for idx, line in enumerate(plain_lines):
        if idx > 0:
            segments.append(("\n", False))
        segments.append((line, False))
    return segments, "\n".join(structured_lines)


def _handle_empty_xml(
    built_root: XmlElement,
    meta: XmlMetadata,
    canonical: str,
    opts: XmlOptions,
) -> XmlDocument | XmlFailure:
    if opts.allow_empty_static:
        return XmlDocument(
            outcome="usable",
            metadata=meta,
            root_tag=built_root.tag,
            root=built_root,
            plain_reading_order="",
            canonical_structured=canonical,
            text_spans=(),
            gaps=(),
        )
    if opts.escalation_policy == "fail_on_unusable":
        return XmlFailure("empty_static", "XML document contains no extracted text")
    return XmlDocument(
        outcome="partial",
        metadata=meta,
        root_tag=built_root.tag,
        root=built_root,
        plain_reading_order="",
        canonical_structured=canonical,
        text_spans=(),
        gaps=(
            XmlGap(
                code="empty_static",
                message="XML document contains no extracted text",
            ),
        ),
    )


def _parse_validated_xml(raw: bytes) -> etree._Element | XmlFailure:
    target_err = _check_xml_target(raw)
    if target_err is not None:
        return target_err
    scan_prolog_for_doctype(raw[:_PROLOG_SCAN_CAP])
    root_el = etree.fromstring(raw, parser=create_hardened_xml_parser())
    docinfo = root_el.getroottree().docinfo
    if docinfo.doctype:
        return XmlFailure(
            "forbidden_xml_doctype",
            "XML DOCTYPE declaration is forbidden in standalone XML",
        )
    if str(root_el.tag).lower() == f"{{{_XHTML_NS}}}html":
        return XmlFailure(
            "typed_target_mismatch",
            "XHTML documents should be extracted via doc_extract.html",
        )
    return root_el


def extract_xml(
    source: bytes | str | PathLike[str],
    *,
    options: XmlOptions | None = None,
) -> XmlDocument | XmlFailure:
    """Validate and parse a standalone XML document with DOCTYPE/XXE hardening."""
    opts = options if options is not None else XmlOptions()
    try:
        with open_regular_source(
            source, max_input_bytes=opts.max_input_bytes
        ) as opened:
            raw = opened.stream.read()
        parsed = _parse_validated_xml(raw)
    except SecurityError as exc:
        return _map_security_error(exc.code, exc.reason, exc.detail)
    except etree.XMLSyntaxError as exc:
        return XmlFailure(
            "corrupt_or_empty_document",
            "Malformed XML document",
            detail=str(exc),
        )

    if isinstance(parsed, XmlFailure):
        return parsed

    built_root = _build_xml_element_tree(parsed)
    segments, canonical = _collect_projections(built_root)
    meta = XmlMetadata(
        encoding=parsed.getroottree().docinfo.encoding, computed_notices=()
    )
    if not segments:
        return _handle_empty_xml(built_root, meta, canonical, opts)

    plain, spans = _build_spans(segments, opts.span_basis)
    return XmlDocument(
        outcome="usable",
        metadata=meta,
        root_tag=built_root.tag,
        root=built_root,
        plain_reading_order=plain,
        canonical_structured=canonical,
        text_spans=spans,
        gaps=(),
    )
