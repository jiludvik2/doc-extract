"""Independent standalone HTML and XHTML/iXBRL extraction module."""

from __future__ import annotations

import codecs
import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal, InvalidOperation
from os import PathLike
from typing import Literal, TypeAlias, assert_never

from lxml import etree, html as lxml_html

from doc_extract._security.error import SecurityError, SecurityErrorCode
from doc_extract._security.fs import open_regular_source

SpanBasis: TypeAlias = Literal["utf8_bytes", "unicode_codepoints"]

PassiveScriptKind: TypeAlias = Literal[
    "json_ld", "next_data", "nuxt_data", "application_json"
]

HtmlFailureCode: TypeAlias = Literal[
    "unsafe_filesystem_path",
    "input_size_exceeded",
    "typed_target_mismatch",
    "corrupt_or_empty_document",
    "invalid_encoding",
    "script_shell_only",
    "empty_static",
    "artifact_not_found",
    "sha256_mismatch",
]
HtmlGapCode: TypeAlias = Literal[
    "obfuscated_contact",
    "excluded_inert_or_closed_template",
    "passive_script_truncated",
    "stripped_data_uri_assets",
    "embedded_document_not_expanded",
    "script_shell_only",
    "empty_static",
]
HtmlJsonScalar: TypeAlias = str | int | float | bool | None
HtmlJsonValue: TypeAlias = (
    HtmlJsonScalar | dict[str, "HtmlJsonValue"] | list["HtmlJsonValue"]
)

_XHTML_NS = "http://www.w3.org/1999/xhtml"
_IX_NS = "http://www.xbrl.org/2013/inlineXBRL"
_BINARY_MAGICS = (
    b"%PDF-",
    b"\x1f\x8b",
    b"BZh",
    b"\xfd7zXZ\x00",
    b"PK\x03\x04",
    b"PK\x05\x06",
    b"PK\x07\x08",
    b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",
    b"Rar!\x1a\x07\x00",
    b"Rar!\x1a\x07\x01\x00",
)
_BOMS: tuple[tuple[bytes, str, str], ...] = (
    (b"\xff\xfe\x00\x00", "utf-32", "utf-32"),
    (b"\x00\x00\xfe\xff", "utf-32", "utf-32"),
    (b"\xef\xbb\xbf", "utf-8-sig", "utf-8"),
    (b"\xff\xfe", "utf-16", "utf-16"),
    (b"\xfe\xff", "utf-16", "utf-16"),
)
_XML_DECL_RE = re.compile(r"^\ufeff?\s*<\?xml[^>]+\?>\s*", re.I)
_META_CHARSET_RE = re.compile(
    rb"<meta\b[^>]*\bcharset\s*=\s*[\"']?\s*([A-Za-z0-9._-]+)", re.I
)
_HTTP_EQUIV_CHARSET_RE = re.compile(
    rb"<meta\b[^>]*\bcontent\s*=\s*[\"'][^\"']*\bcharset\s*=\s*([A-Za-z0-9._-]+)", re.I
)
_XML_ENCODING_RE = re.compile(
    rb"<\?xml\b[^>]*\bencoding\s*=\s*[\"']([A-Za-z0-9._-]+)[\"']", re.I
)
_HINT_CHARSET_RE = re.compile(r"\bcharset\s*=\s*([A-Za-z0-9._-]+)", re.I)
_RC_RE = re.compile(r"\$RC\(\s*['\"]([^'\"]+)['\"]\s*,\s*['\"]([^'\"]+)['\"]\s*\)")
_STYLE_HIDE_RE = re.compile(r"(?:display\s*:\s*none|visibility\s*:\s*hidden)", re.I)
_DATA_URI_B64_RE = re.compile(r"data\s*:[^;\"'\s)]+;base64,", re.I)
_PROLOG_LEAD_RE = re.compile(r"^\ufeff?\s*(?:<!--.*?-->\s*|<\?.*?\?>\s*)*", re.S)
_DOCTYPE_RE = re.compile(r"^<!doctype\b[^>\[]*(?:\[[^\]]*\][^>]*)?>", re.I | re.S)
_HTML_DOCTYPE_RE = re.compile(r"^<!doctype\s+html(?:\s|>)", re.I)
_ROOT_OPEN_TAG_RE = re.compile(r"^<([A-Za-z_][\w:.-]*)([^>]*)>", re.S)
_PF_ID_RE = re.compile(r"^pf([0-9]+|[0-9a-fA-F]+)$")
_COOKIE_TOKEN_RE = re.compile(r"\b(?:cookie|consent|gdpr|onetrust|cybotcookie)\b", re.I)
_CODE_LANG_RE = re.compile(r"^[A-Za-z0-9_+#.-]{1,32}$")
_BACKTICK_RUN_RE = re.compile(r"`+")

_HEADING_LEVELS: dict[str, int] = {f"h{i}": i for i in range(1, 7)}
_MD_LEAF_BLOCKS = frozenset({"p", "blockquote", "dt", "dd"})
_MD_CONTAINER_BLOCKS = frozenset(
    {"html", "body", "main", "article", "section", "header", "footer", "nav", "aside"}
) | frozenset(
    {"div", "ul", "ol", "dl", "details", "summary", "figure", "figcaption", "noscript"}
)
_BLOCK_TAGS = (
    _MD_CONTAINER_BLOCKS
    | _MD_LEAF_BLOCKS
    | frozenset(_HEADING_LEVELS)
    | frozenset({"li", "table", "tr", "br", "hr", "pre", "td", "th"})
)
_VOID_SKIP_TAGS = frozenset(
    {"head", "script", "style", "svg", "ix:header", "ix:hidden", "ix:exclude", "img"}
)
_CHROME_TAGS = frozenset({"nav", "footer", "aside", "dialog"})
_CHROME_ROLES = frozenset(
    {"navigation", "banner", "complementary", "contentinfo", "dialog"}
)
_LINK_DENSITY_TAGS = frozenset(
    {"div", "section", "ul", "ol", "dl", "p", "figure", "fieldset"}
)
_RNS_CUES = (
    "london stock exchange",
    "provided by rns",
    "regulatory news service",
    "financial conduct authority",
)


@dataclass(frozen=True, slots=True)
class HtmlFailure:
    """Typed terminal failure returned by ``extract_html`` and ``extract_iframe_srcdoc``."""

    error_code: HtmlFailureCode
    reason: str
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class HtmlOptions:
    """Extraction options, budgets, and policy controls for HTML/XHTML."""

    escalation_policy: Literal["fail_on_unusable", "signal_external_needs"] = (
        "signal_external_needs"
    )
    allow_empty_static: bool = False
    dom_origin: Literal["static", "browser_rendered_dom"] = "static"
    advisory_charset: str | None = None
    span_basis: SpanBasis = "utf8_bytes"
    passive_script_kinds: frozenset[PassiveScriptKind] = frozenset({"json_ld"})
    max_input_bytes: int = 64 * 1024 * 1024
    max_passive_script_bytes: int = 1 * 1024 * 1024
    max_total_passive_script_bytes: int = 4 * 1024 * 1024
    include_markdown: bool = False


@dataclass(frozen=True, slots=True)
class HtmlDeclaredMetadata:
    """Author-declared metadata harvested from HTML head meta and JSON-LD."""

    title: str | None = None
    author: str | None = None
    language: str | None = None
    published_date: str | None = None
    modified_date: str | None = None
    extra: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True, slots=True)
class HtmlMetadata:
    """HTML metadata isolating declared values from computed extraction notices."""

    declared: HtmlDeclaredMetadata = field(default_factory=HtmlDeclaredMetadata)
    dom_origin: Literal["static", "browser_rendered_dom"] = "static"
    computed_notices: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class HtmlPageRecord:
    """Native HTML fixed-canvas page slice (e.g. ``pdf2htmlEX`` ``pf*`` nodes)."""

    page_number: int
    dom_id: str
    plain_text: str


@dataclass(frozen=True, slots=True)
class StructuredFact:
    """Inline XBRL fact extracted verbatim alongside its scaling and continuations."""

    fact_kind: Literal["non_fraction", "non_numeric"]
    concept: str
    context_ref: str
    unit_ref: str | None
    raw_value: str
    numeric_value: str | None
    scale: int = 0
    sign: Literal["+", "-"] = "+"
    format_name: str | None = None
    continuation_ids: tuple[str, ...] = ()
    is_fixed_zero: bool = False
    is_hidden: bool = False


@dataclass(frozen=True, slots=True)
class PassiveScriptRecord:
    """Passively parsed ``<script>`` JSON payload (`OPD-4`)."""

    kind: PassiveScriptKind
    element_id: str | None
    byte_length: int
    parsed_json: HtmlJsonValue | None
    raw_text: str | None = None


@dataclass(frozen=True, slots=True)
class HtmlIframeArtifact:
    """Detachable `<iframe srcdoc>` child document pointer resolved on Hop-2."""

    locator: str
    media_type: str
    size_bytes: int
    sha256: str


@dataclass(frozen=True, slots=True)
class HtmlGap:
    """Explicit omission, truncation, or shell escalation gap."""

    code: HtmlGapCode
    message: str
    location: str | None = None
    count: int | None = None


@dataclass(frozen=True, slots=True)
class HtmlSpan:
    """Source-content span offset indexing ``HtmlDocument.plain_reading_order``."""

    start: int
    end: int
    basis: SpanBasis


@dataclass(frozen=True, slots=True)
class HtmlDocument:
    """Extracted HTML/XHTML document projections, tables, iXBRL facts, and gaps."""

    outcome: Literal["usable", "partial", "needs_render"]
    metadata: HtmlMetadata
    resolved_encoding: str
    plain_reading_order: str
    primary_article: str
    canonical_structured: str
    markdown: str | None
    tables: tuple[tuple[tuple[str, ...], ...], ...]
    pages: tuple[HtmlPageRecord, ...]
    structured_facts: tuple[StructuredFact, ...]
    passive_scripts: tuple[PassiveScriptRecord, ...]
    text_spans: tuple[HtmlSpan, ...]
    iframe_artifacts: tuple[HtmlIframeArtifact, ...]
    gaps: tuple[HtmlGap, ...]
    primary_article_markdown: str | None = None


@dataclass(slots=True)
class _MetaScratch:
    title: str | None = None
    og_title: str | None = None
    author: str | None = None
    language: str | None = None
    published_date: str | None = None
    time_published_date: str | None = None
    modified_date: str | None = None
    extra: list[tuple[str, str]] = field(default_factory=list)
    extra_seen: set[tuple[str, str]] = field(default_factory=set)


@dataclass(slots=True)
class _ScanState:
    meta: _MetaScratch
    promoted_ids: set[str] = field(default_factory=set)
    placeholder_ids: set[str] = field(default_factory=set)
    cont_map: dict[str, lxml_html.HtmlElement] = field(default_factory=dict)
    referenced_conts: set[str] = field(default_factory=set)
    structured_facts: list[StructuredFact] = field(default_factory=list)
    passive_scripts: list[PassiveScriptRecord] = field(default_factory=list)
    total_passive_bytes: int = 0
    iframes: list[tuple[HtmlIframeArtifact, bytes]] = field(default_factory=list)
    gaps: list[HtmlGap] = field(default_factory=list)
    gap_keys: set[tuple[HtmlGapCode, str | None]] = field(default_factory=set)
    ixbrl_nodes: list[tuple[lxml_html.HtmlElement, str, bool]] = field(
        default_factory=list
    )
    b_templates: list[str] = field(default_factory=list)
    data_uri_count: int = 0
    has_active_script: bool = False
    has_unhydrated_shell: bool = False
    notices: list[str] = field(default_factory=list)
    link_metrics: dict[lxml_html.HtmlElement, tuple[int, int, int]] = field(
        default_factory=dict
    )


@dataclass(slots=True)
class _RenderContext:
    scan: _ScanState
    in_article_only: bool = False
    inside_cont: bool = False
    in_table_cell: bool = False
    in_protected: bool = False
    table_sep: str = "\t"
    record_gaps: bool = True
    emitted_conts: set[str] = field(default_factory=set)
    include_md_links: bool = False


@dataclass(slots=True)
class _LineBuf:
    segments: list[tuple[str, bool]] = field(default_factory=list)
    line_parts: list[str] = field(default_factory=list)


def _add_gap(
    scan: _ScanState,
    code: HtmlGapCode,
    message: str,
    *,
    location: str | None = None,
    count: int | None = None,
) -> None:
    key = (code, location)
    if key not in scan.gap_keys:
        scan.gap_keys.add(key)
        scan.gaps.append(
            HtmlGap(code=code, message=message, location=location, count=count)
        )


def _add_notice(scan: _ScanState, notice: str) -> None:
    if notice not in scan.notices:
        scan.notices.append(notice)


def _buf_append_text(buf: _LineBuf, text: str | None) -> None:
    if text:
        buf.line_parts.append(text)


def _buf_break_line(buf: _LineBuf) -> None:
    if not buf.line_parts:
        return
    normalized = " ".join("".join(buf.line_parts).split())
    buf.line_parts.clear()
    if not normalized:
        return
    if buf.segments:
        buf.segments.append(("\n", True))
    buf.segments.append((normalized, False))


def _buf_append_table_row(buf: _LineBuf, cells: list[str], *, sep: str = "\t") -> None:
    _buf_break_line(buf)
    cleaned = [c for c in (" ".join(cell.split()) for cell in cells) if c]
    if not cleaned:
        return
    if buf.segments:
        buf.segments.append(("\n", True))
    for idx, cell in enumerate(cleaned):
        if idx > 0:
            buf.segments.append((sep, True))
        buf.segments.append((cell, False))


def _map_security_error(
    code: SecurityErrorCode, reason: str, detail: str | None
) -> HtmlFailure:
    mapped: HtmlFailureCode
    match code:
        case (
            "unsafe_filesystem_path"
            | "input_size_exceeded"
            | "artifact_not_found"
            | "sha256_mismatch"
        ):
            mapped = code
        case (
            "zip_bomb_or_budget_exceeded"
            | "unsafe_archive_path"
            | "unsafe_archive_symlink"
            | "duplicate_case_entry"
            | "locked_or_unsafe"
            | "forbidden_xml_doctype"
            | "corrupt_or_empty_archive"
        ):
            mapped = "corrupt_or_empty_document"
        case _:
            assert_never(code)
    return HtmlFailure(mapped, reason, detail)


def _build_spans(
    segments: list[tuple[str, bool]], basis: SpanBasis
) -> tuple[str, tuple[HtmlSpan, ...]]:
    parts: list[str] = []
    spans: list[HtmlSpan] = []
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
            spans.append(HtmlSpan(start=cursor, end=end, basis=basis))
        cursor = end
    return "".join(parts), tuple(spans)


def _check_binary_target(raw: bytes) -> HtmlFailure | None:
    if not raw or not raw.strip():
        return HtmlFailure("corrupt_or_empty_document", "Empty HTML payload")
    if b"%PDF-" in raw[:1024]:
        return HtmlFailure(
            "typed_target_mismatch", "PDF payload rejected by HTML extractor"
        )
    if any(raw.startswith(m) for m in _BINARY_MAGICS):
        return HtmlFailure(
            "typed_target_mismatch",
            "Binary or archive payload rejected by HTML extractor",
        )
    if len(raw) >= 265 and raw[257:263] in (b"ustar\x00", b"ustar "):
        return HtmlFailure(
            "typed_target_mismatch", "TAR archive payload rejected by HTML extractor"
        )
    return None


def _advisory_charset(options: HtmlOptions, declared_hint: str | None) -> str | None:
    if options.advisory_charset and options.advisory_charset.strip():
        return options.advisory_charset.strip()
    match = _HINT_CHARSET_RE.search(declared_hint) if declared_hint else None
    return match.group(1) if match else None


def _extract_meta_charset(raw_head: bytes) -> str | None:
    for pattern in (_META_CHARSET_RE, _HTTP_EQUIV_CHARSET_RE, _XML_ENCODING_RE):
        if match := pattern.search(raw_head):
            return match.group(1).decode("ascii", errors="ignore").strip()
    return None


def _has_multibyte_nul_interleaving(sample: bytes) -> bool:
    return len(sample) >= 4 and sample.count(0) * 5 > len(sample)


def _try_strict_decode(raw: bytes, encoding: str) -> tuple[str, str] | None:
    try:
        norm = codecs.lookup(encoding).name
        text = raw.decode(norm, errors="strict")
    except (LookupError, UnicodeDecodeError):
        return None
    if "\x00" in text and norm != "utf-8":
        return None
    return text, norm


def _detect_bom_encoding(raw: bytes) -> tuple[str, str] | None:
    return next(((d, n) for p, d, n in _BOMS if raw.startswith(p)), None)


def _decode_bom_bytes(
    raw: bytes, dec_name: str, norm_name: str, *, advisory: str | None
) -> tuple[str, str, list[str]] | HtmlFailure:
    try:
        text = raw.decode(dec_name, errors="strict")
    except UnicodeDecodeError:
        return HtmlFailure("invalid_encoding", "Corrupt BOM-marked HTML encoding")
    override = advisory is not None and _norm_charset_name(advisory) != norm_name
    notices = ["encoding_override"] if override else []
    if "\x00" in text:
        if (
            norm_name == "utf-8"
            and not _has_multibyte_nul_interleaving(raw[:4096])
            and not _has_multibyte_nul_interleaving(raw)
        ):
            return _strip_sparse_nuls(text, norm_name, notices)
        return HtmlFailure("invalid_encoding", "Embedded NUL byte in decoded HTML")
    return text, norm_name, notices


def _norm_charset_name(charset: str) -> str:
    try:
        return codecs.lookup(charset).name
    except LookupError:
        return charset.lower()


def _decode_with_fallback(
    raw: bytes, meta_charset: str | None
) -> tuple[str, str, list[str]] | HtmlFailure:
    if meta_charset and (res_meta := _try_strict_decode(raw, meta_charset)):
        return res_meta[0], res_meta[1], []
    if utf8_res := _try_strict_decode(raw, "utf-8"):
        differs = bool(meta_charset and _norm_charset_name(meta_charset) != "utf-8")
        return utf8_res[0], "utf-8", (["encoding_override"] if differs else [])
    if cp_res := _try_strict_decode(raw, "cp1252"):
        return cp_res[0], "cp1252", ["single_byte_fallback"]
    return HtmlFailure(
        "invalid_encoding",
        "HTML payload could not be strictly decoded without replacement characters",
    )


def _strip_sparse_nuls(
    text: str, norm_enc: str, notices: list[str]
) -> tuple[str, str, list[str]]:
    if "\x00" not in text:
        return text, norm_enc, notices
    if "nul_bytes_stripped" not in notices:
        notices = [*notices, "nul_bytes_stripped"]
    return text.replace("\x00", ""), norm_enc, notices


def _decode_html_bytes(
    raw: bytes, options: HtmlOptions, declared_hint: str | None
) -> tuple[str, str, list[str]] | HtmlFailure:
    advisory = _advisory_charset(options, declared_hint)
    meta_charset = _extract_meta_charset(raw[:8192])
    if bom := _detect_bom_encoding(raw):
        return _decode_bom_bytes(raw, bom[0], bom[1], advisory=advisory)
    if _has_multibyte_nul_interleaving(raw[:4096]) or _has_multibyte_nul_interleaving(
        raw
    ):
        return HtmlFailure(
            "invalid_encoding",
            "Rejected un-BOMed UTF-16/UTF-32 null-byte interleaving pattern",
        )
    if advisory is not None and (res_adv := _try_strict_decode(raw, advisory)):
        differs = bool(meta_charset and _norm_charset_name(meta_charset) != res_adv[1])
        return _strip_sparse_nuls(
            res_adv[0], res_adv[1], (["encoding_override"] if differs else [])
        )
    decoded = _decode_with_fallback(raw, meta_charset)
    if isinstance(decoded, HtmlFailure):
        return decoded
    text, norm_enc, notices = decoded
    if advisory is not None and "encoding_override" not in notices:
        notices = ["encoding_override", *notices]
    return _strip_sparse_nuls(text, norm_enc, notices)


def _skip_prolog_and_doctype(text: str) -> tuple[str, bool]:
    lead = _PROLOG_LEAD_RE.match(text)
    after = text[lead.end() :] if lead else text
    dt = _DOCTYPE_RE.match(after)
    if dt is None:
        return after, False
    rest = after[dt.end() :]
    trail = _PROLOG_LEAD_RE.match(rest)
    return (rest[trail.end() :] if trail else rest), (
        _HTML_DOCTYPE_RE.match(dt.group(0)) is not None
    )


def _prepare_html_source(text: str) -> str | HtmlFailure:
    stripped = text.lstrip("\ufeff \t\r\n")
    if not stripped:
        return HtmlFailure("corrupt_or_empty_document", "Empty decoded HTML payload")
    xml_decl = _XML_DECL_RE.match(stripped)
    body = stripped[xml_decl.end() :] if xml_decl else stripped
    after_prolog, is_html_dt = _skip_prolog_and_doctype(body)
    if xml_decl is not None and not is_html_dt:
        tag_m = _ROOT_OPEN_TAG_RE.match(after_prolog)
        is_html_root = tag_m is not None and (
            tag_m.group(1).rsplit(":", 1)[-1].lower() == "html"
            or _XHTML_NS in tag_m.group(2).lower()
        )
        if not is_html_root:
            return HtmlFailure(
                "typed_target_mismatch",
                "Standalone non-HTML XML payload rejected by HTML extractor",
            )
    return body


def _local_tag(raw_tag: object) -> str:
    if not isinstance(raw_tag, str):
        return "#comment"
    tag = raw_tag.strip()
    if tag.startswith("{"):
        ns, local = tag[1:].split("}", 1)
        lower_local = local.lower()
        return f"ix:{lower_local}" if ns == _IX_NS else lower_local
    if ":" in tag:
        lower = tag.lower()
        return lower if lower.startswith("ix:") else lower.split(":", 1)[1]
    return tag.lower()


def _attrs_dict(el: lxml_html.HtmlElement) -> dict[str, str]:
    return {str(k).lower(): str(v) for k, v in el.attrib.items()}


def _find_matching(
    root: lxml_html.HtmlElement, pred: Callable[[lxml_html.HtmlElement], bool]
) -> list[lxml_html.HtmlElement]:
    matches: list[lxml_html.HtmlElement] = []
    stack: list[lxml_html.HtmlElement] = [root]
    while stack:
        node = stack.pop()
        if isinstance(node.tag, str) and pred(node):
            matches.append(node)
        stack.extend(reversed(list(node)))
    return matches


def _collect_raw_text(
    el: lxml_html.HtmlElement, *, skip_exclude: bool = False, skip_void: bool = False
) -> str:
    parts: list[str] = []
    stack: list[tuple[lxml_html.HtmlElement, int]] = [(el, 0)]
    while stack:
        node, stage = stack.pop()
        tag = _local_tag(node.tag)
        if stage == 1:
            if node is not el and node.tail:
                parts.append(node.tail)
            continue
        if (
            tag == "#comment"
            or (skip_exclude and tag in ("ix:exclude", "ix:hidden"))
            or (skip_void and tag in _VOID_SKIP_TAGS)
        ):
            if node is not el and node.tail:
                parts.append(node.tail)
            continue
        if node is not el:
            stack.append((node, 1))
        stack.extend((child, 0) for child in reversed(list(node)))
        if node.text:
            parts.append(node.text)
    return "".join(parts)


def _coerce_json_value(value: object, depth: int = 0) -> tuple[HtmlJsonValue, bool]:
    if depth > 64:
        return None, True
    result: HtmlJsonValue
    if value is None or isinstance(value, (str, int, float, bool)):
        result = value
    elif isinstance(value, list):
        out_list: list[HtmlJsonValue] = []
        for item in value:
            coerced, truncated = _coerce_json_value(item, depth + 1)
            if truncated:
                return None, True
            out_list.append(coerced)
        result = out_list
    elif isinstance(value, dict):
        out_dict: dict[str, HtmlJsonValue] = {}
        for k, v in value.items():
            coerced, truncated = _coerce_json_value(v, depth + 1)
            if truncated:
                return None, True
            out_dict[str(k)] = coerced
        result = out_dict
    else:
        result = str(value)
    return result, False


def _extract_json_ld_author(raw_author: HtmlJsonValue) -> str | None:
    if isinstance(raw_author, str) and raw_author.strip():
        return raw_author.strip()
    if isinstance(raw_author, dict):
        name = raw_author.get("name")
        if isinstance(name, str) and name.strip():
            return name.strip()
    if isinstance(raw_author, list) and raw_author:
        return _extract_json_ld_author(raw_author[0])
    return None


def _apply_json_ld_metadata(parsed: HtmlJsonValue, meta: _MetaScratch) -> None:
    if isinstance(parsed, dict):
        graph = parsed.get("@graph")
        items: list[HtmlJsonValue] = (
            list(graph) if isinstance(graph, list) else [parsed]
        )
    elif isinstance(parsed, list):
        items = list(parsed)
    else:
        return
    for item in items:
        if not isinstance(item, dict):
            continue
        if not meta.author and (auth := _extract_json_ld_author(item.get("author"))):
            meta.author = auth
        for key, attr in (
            ("datePublished", "published_date"),
            ("dateModified", "modified_date"),
            ("inLanguage", "language"),
        ):
            val = item.get(key)
            if isinstance(val, str) and val.strip() and not getattr(meta, attr):
                setattr(meta, attr, val.strip())
        hl = item.get("headline") or item.get("name")
        if isinstance(hl, str) and hl.strip() and not meta.og_title:
            meta.og_title = hl.strip()


def _classify_script_kind(attrs: dict[str, str]) -> PassiveScriptKind | None:
    script_type = attrs.get("type", "").lower()
    script_id = attrs.get("id", "")
    if "ld+json" in script_type:
        return "json_ld"
    if script_id == "__NEXT_DATA__" and (not script_type or "json" in script_type):
        return "next_data"
    if (script_id in ("__NUXT_DATA__", "__NUXT__") or "data-nuxt-data" in attrs) and (
        not script_type or "json" in script_type
    ):
        return "nuxt_data"
    if "application/json" in script_type:
        return "application_json"
    return None


def _parse_passive_json(raw_js: str) -> tuple[HtmlJsonValue | None, str | None]:
    try:
        coerced, truncated = _coerce_json_value(json.loads(raw_js))
    except RecursionError:
        return None, "Passive JSON script exceeded parser recursion limit"
    except (json.JSONDecodeError, ValueError):
        return None, None
    if truncated:
        return None, "Passive JSON script exceeded coercion nesting limit"
    return coerced, None


def _process_script_element(
    el: lxml_html.HtmlElement,
    attrs: dict[str, str],
    opts: HtmlOptions,
    scan: _ScanState,
) -> None:
    raw_js = _collect_raw_text(el)
    for b_id, s_id in _RC_RE.findall(raw_js):
        scan.placeholder_ids.add(b_id)
        scan.promoted_ids.add(s_id)
    kind = _classify_script_kind(attrs)
    if kind is None:
        if attrs.get("src") or raw_js.strip():
            scan.has_active_script = True
        return
    if kind not in opts.passive_script_kinds or not raw_js.strip():
        return
    elem_id = attrs.get("id") or None
    byte_len = len(raw_js.encode("utf-8"))
    if (
        byte_len > opts.max_passive_script_bytes
        or scan.total_passive_bytes + byte_len > opts.max_total_passive_script_bytes
    ):
        _add_gap(
            scan,
            "passive_script_truncated",
            "Passive JSON script omitted because byte budget was exceeded",
            location=elem_id,
            count=byte_len,
        )
        scan.passive_scripts.append(
            PassiveScriptRecord(kind, elem_id, byte_len, None, None)
        )
        return
    scan.total_passive_bytes += byte_len
    parsed_json, trunc_msg = _parse_passive_json(raw_js)
    if trunc_msg:
        _add_gap(
            scan,
            "passive_script_truncated",
            trunc_msg,
            location=elem_id,
            count=byte_len,
        )
    if kind == "json_ld" and parsed_json is not None:
        _apply_json_ld_metadata(parsed_json, scan.meta)
    scan.passive_scripts.append(
        PassiveScriptRecord(kind, elem_id, byte_len, parsed_json, raw_js)
    )


def _record_meta_element(attrs: dict[str, str], meta: _MetaScratch) -> None:
    key = (
        (attrs.get("name") or attrs.get("property") or attrs.get("http-equiv") or "")
        .strip()
        .lower()
    )
    content = (attrs.get("content") or "").strip()
    if not key or not content:
        return
    if key in ("author", "article:author") and not meta.author:
        meta.author = content
    elif (
        key in ("datepublished", "article:published_time", "dc.date", "pubdate")
        and not meta.published_date
    ):
        meta.published_date = content
    elif (
        key in ("datemodified", "article:modified_time", "last-modified")
        and not meta.modified_date
    ):
        meta.modified_date = content
    elif key in ("og:title", "twitter:title"):
        if not meta.og_title:
            meta.og_title = content
        if (key, content) not in meta.extra_seen:
            meta.extra_seen.add((key, content))
            meta.extra.append((key, content))
    elif key in ("language", "content-language", "dc.language") and not meta.language:
        meta.language = content
    elif (key, content) not in meta.extra_seen:
        meta.extra_seen.add((key, content))
        meta.extra.append((key, content))


def _is_tracking_iframe(attrs: dict[str, str]) -> bool:
    w = attrs.get("width", "").strip().rstrip("px")
    h = attrs.get("height", "").strip().rstrip("px")
    return (w in ("0", "1") and h in ("0", "1")) or bool(
        _STYLE_HIDE_RE.search(attrs.get("style", ""))
    )


def _record_iframe_element(attrs: dict[str, str], scan: _ScanState) -> None:
    if _is_tracking_iframe(attrs):
        return
    srcdoc = attrs.get("srcdoc")
    if srcdoc is None or not srcdoc.strip():
        return
    idx = len(scan.iframes)
    locator = "iframe_srcdoc" if idx == 0 else f"iframe_srcdoc[{idx}]"
    payload = srcdoc.encode("utf-8")
    artifact = HtmlIframeArtifact(
        locator, "text/html", len(payload), hashlib.sha256(payload).hexdigest()
    )
    scan.iframes.append((artifact, payload))
    _add_gap(
        scan,
        "embedded_document_not_expanded",
        "Embedded iframe srcdoc detached for bounded Hop-2 extraction",
        location=locator,
    )


def _format_scaled_decimal(
    raw_text: str, scale: int, sign: Literal["+", "-"]
) -> str | None:
    cleaned = raw_text.replace(",", "").replace("\xa0", "").replace(" ", "").strip()
    if not cleaned:
        return None
    try:
        scaled = Decimal(cleaned) * (Decimal(10) ** scale)
    except InvalidOperation:
        return None
    if sign == "-" and scaled > 0:
        scaled = -scaled
    rendered = format(scaled, "f")
    rendered = rendered.rstrip("0").rstrip(".") if "." in rendered else rendered
    return "0" if rendered in ("", "-0") else rendered


def _collect_continuation_text(
    el: lxml_html.HtmlElement,
    cont_map: dict[str, lxml_html.HtmlElement],
) -> tuple[str, tuple[str, ...]]:
    base = _collect_raw_text(el, skip_exclude=True)
    parts = [base] if base else []
    chain_ids: list[str] = []
    seen: set[str] = set()
    cid = _attrs_dict(el).get("continuedat", "")
    while cid and cid in cont_map and cid not in seen:
        seen.add(cid)
        chain_ids.append(cid)
        cont_el = cont_map[cid]
        cont_txt = _collect_raw_text(cont_el, skip_exclude=True)
        if cont_txt:
            parts.append(cont_txt)
        cid = _attrs_dict(cont_el).get("continuedat", "")
    stitched = " ".join(" ".join(parts).split())
    return stitched, tuple(chain_ids)


def _build_structured_fact(
    el: lxml_html.HtmlElement,
    tag: str,
    *,
    is_hidden: bool,
    cont_map: dict[str, lxml_html.HtmlElement],
) -> StructuredFact:
    attrs = _attrs_dict(el)
    fact_kind: Literal["non_fraction", "non_numeric"] = (
        "non_fraction" if tag == "ix:nonfraction" else "non_numeric"
    )
    raw_val, cont_ids = _collect_continuation_text(el, cont_map)
    try:
        scale = int(attrs.get("scale", "0"))
    except ValueError:
        scale = 0
    sign: Literal["+", "-"] = "-" if attrs.get("sign") == "-" else "+"
    fmt = attrs.get("format") or None
    is_fixed_zero = fmt is not None and "fixed-zero" in fmt.lower()
    numeric_value = (
        ("0" if is_fixed_zero else _format_scaled_decimal(raw_val, scale, sign))
        if fact_kind == "non_fraction"
        else None
    )
    return StructuredFact(
        fact_kind,
        attrs.get("name", ""),
        attrs.get("contextref", ""),
        attrs.get("unitref") or None,
        raw_val,
        numeric_value,
        scale,
        sign,
        fmt,
        cont_ids,
        is_fixed_zero,
        is_hidden,
    )


def _record_time_element(
    node: lxml_html.HtmlElement, attrs: dict[str, str], scan: _ScanState
) -> None:
    if scan.meta.time_published_date or not _is_subtree_visible(node, scan):
        return
    dt = (attrs.get("datetime") or "").strip()
    if (
        len(dt) >= 10
        and dt[:10].isascii()
        and (len(dt) == 10 or dt[10] in ("T", "t", " "))
    ):
        try:
            date.fromisoformat(dt[:10])
        except ValueError:
            return
        scan.meta.time_published_date = dt


def _visit_scan_element(
    node: lxml_html.HtmlElement,
    attrs: dict[str, str],
    opts: HtmlOptions,
    scan: _ScanState,
    *,
    in_hidden: bool,
) -> None:
    tag = _local_tag(node.tag)
    if (
        tag == "title"
        and not scan.meta.title
        and (txt := " ".join(_collect_raw_text(node).split()))
    ):
        scan.meta.title = txt
    elif tag == "meta":
        _record_meta_element(attrs, scan.meta)
    elif tag == "script":
        _process_script_element(node, attrs, opts, scan)
    elif tag == "iframe":
        _record_iframe_element(attrs, scan)
    elif tag == "time" and not in_hidden:
        _record_time_element(node, attrs, scan)
    elif tag == "template" and attrs.get("id", "").startswith("B:"):
        scan.b_templates.append(attrs["id"])
    elif tag == "ix:continuation" and attrs.get("id"):
        scan.cont_map[attrs["id"]] = node
    elif tag in ("ix:nonfraction", "ix:nonnumeric"):
        scan.ixbrl_nodes.append((node, tag, in_hidden))


def _record_data_uri_hits(
    node: lxml_html.HtmlElement, tag: str, attrs: dict[str, str], scan: _ScanState
) -> None:
    if tag in ("img", "source") and _DATA_URI_B64_RE.search(attrs.get("src", "")):
        scan.data_uri_count += 1
    elif tag == "style":
        scan.data_uri_count += len(_DATA_URI_B64_RE.findall(_collect_raw_text(node)))
    elif _DATA_URI_B64_RE.search(attrs.get("style", "")):
        scan.data_uri_count += 1


def _resolve_continuation_refs(scan: _ScanState) -> None:
    for seed in list(scan.referenced_conts):
        cid = seed
        while cid in scan.cont_map:
            cid = _attrs_dict(scan.cont_map[cid]).get("continuedat", "")
            if not cid or cid in scan.referenced_conts:
                break
            scan.referenced_conts.add(cid)


def _scan_dom(root: lxml_html.HtmlElement, opts: HtmlOptions) -> _ScanState:
    scan = _ScanState(meta=_MetaScratch(language=_attrs_dict(root).get("lang") or None))
    stack: list[tuple[lxml_html.HtmlElement, bool]] = [(root, False)]
    while stack:
        node, in_hidden = stack.pop()
        tag = _local_tag(node.tag)
        if tag == "#comment":
            continue
        attrs = _attrs_dict(node)
        next_hidden = in_hidden or tag in ("ix:hidden", "ix:header")

        _visit_scan_element(node, attrs, opts, scan, in_hidden=in_hidden)
        _record_data_uri_hits(node, tag, attrs, scan)
        if not in_hidden and attrs.get("continuedat"):
            scan.referenced_conts.add(attrs["continuedat"])
        stack.extend((child, next_hidden) for child in reversed(list(node)))

    _resolve_continuation_refs(scan)
    scan.structured_facts.extend(
        _build_structured_fact(node, tag, is_hidden=is_hidden, cont_map=scan.cont_map)
        for node, tag, is_hidden in scan.ixbrl_nodes
    )
    if scan.data_uri_count > 0:
        _add_gap(
            scan,
            "stripped_data_uri_assets",
            "Stripped embedded base64 data URI assets from HTML output",
            count=scan.data_uri_count,
        )
    scan.has_unhydrated_shell = (
        any(tid not in scan.placeholder_ids for tid in scan.b_templates)
        and not scan.promoted_ids
    )
    return scan


def _decode_cfemail_hex(hex_str: str) -> str | None:
    s = hex_str.strip()
    if len(s) < 6 or len(s) % 2 != 0:
        return None
    try:
        key = int(s[:2], 16)
        decoded = bytes(
            int(s[i : i + 2], 16) ^ key for i in range(2, len(s), 2)
        ).decode("utf-8", errors="strict")
    except (ValueError, UnicodeDecodeError):
        return None
    if "@" not in decoded or any(ch.isspace() for ch in decoded):
        return None
    return decoded if "." in decoded.split("@", 1)[1] else None


def _has_trailing_substantive_sibling(el: lxml_html.HtmlElement) -> bool:
    for sib in el.itersiblings():
        if not isinstance(sib.tag, str) or _local_tag(sib.tag) in (
            "script",
            "style",
            "template",
        ):
            continue
        if _find_matching(
            sib, lambda n: _local_tag(n.tag) in ("table", "article", "main")
        ):
            return True
        if _norm_text_len(_collect_raw_text(sib, skip_exclude=True)) > 200:
            return True
    return False


def _is_rns_disclaimer_block(el: lxml_html.HtmlElement) -> bool:
    parent = el.getparent()
    if (
        _local_tag(el.tag) != "div"
        or parent is None
        or _local_tag(parent.tag) != "body"
    ):
        return False
    text = " ".join(_collect_raw_text(el).split())
    lower = text.lower()
    if (
        not (0 < len(text) <= 1500)
        or "rns" not in lower
        or not any(c in lower for c in _RNS_CUES)
    ):
        return False
    return not _has_trailing_substantive_sibling(el) and not _find_matching(
        el, lambda n: _local_tag(n.tag) in ("table", "article", "main")
    )


def _cfemail_in_boilerplate(el: lxml_html.HtmlElement) -> bool:
    in_boilerplate = False
    cur: lxml_html.HtmlElement | None = el
    while cur is not None:
        tag = _local_tag(cur.tag)
        role = _attrs_dict(cur).get("role", "").lower()
        if tag in ("main", "article", "table") or role in ("main", "article"):
            return False
        if (
            tag in ("footer", "nav", "aside")
            or role in _CHROME_ROLES
            or _is_rns_disclaimer_block(cur)
        ):
            in_boilerplate = True
        cur = cur.getparent()
    return in_boilerplate


def _is_hidden_element(attrs: dict[str, str], scan: _ScanState) -> bool:
    nid = attrs.get("id", "")
    if nid and nid in scan.promoted_ids:
        return False
    return "hidden" in attrs or bool(_STYLE_HIDE_RE.search(attrs.get("style", "")))


def _norm_text_len(text: str | None) -> int:
    return len(" ".join(text.split())) if text else 0


def _ensure_link_metrics(root: lxml_html.HtmlElement, scan: _ScanState) -> None:
    metrics = scan.link_metrics
    if root in metrics:
        return
    stack: list[tuple[lxml_html.HtmlElement, bool]] = [(root, False)]
    while stack:
        node, visited = stack.pop()
        if node in metrics:
            continue
        tag = _local_tag(node.tag)
        if tag == "#comment" or tag in ("ix:exclude", "ix:hidden"):
            metrics[node] = (0, 0, 0)
            continue
        if not visited:
            stack.append((node, True))
            stack.extend((child, False) for child in reversed(list(node)))
            continue
        total = _norm_text_len(node.text)
        a_cnt = 0
        a_chars = 0
        for child in node:
            ctag = _local_tag(child.tag)
            if ctag not in ("#comment", "ix:exclude", "ix:hidden"):
                ct, ca_cnt, ca_chars = metrics.get(child, (0, 0, 0))
                total += ct
                if ctag == "a":
                    a_cnt += 1
                    a_chars += ct
                else:
                    a_cnt += ca_cnt
                    a_chars += ca_chars
            total += _norm_text_len(child.tail)
        metrics[node] = (total, a_cnt, a_chars)


def _is_high_link_density_chrome(
    node: lxml_html.HtmlElement, tag: str, ctx: _RenderContext
) -> bool:
    if ctx.in_protected or tag not in _LINK_DENSITY_TAGS:
        return False
    metric = ctx.scan.link_metrics.get(node)
    if metric is None:
        _ensure_link_metrics(node, ctx.scan)
        metric = ctx.scan.link_metrics[node]
    total_chars, anchor_count, anchor_chars = metric
    return (
        0 < total_chars < 400 and anchor_count >= 3 and anchor_chars * 2 > total_chars
    )


def _is_article_chrome(
    node: lxml_html.HtmlElement, attrs: dict[str, str], ctx: _RenderContext
) -> bool:
    tag = _local_tag(node.tag)
    role = attrs.get("role", "").lower()
    if tag in _CHROME_TAGS or role in _CHROME_ROLES:
        return True
    if tag == "header":
        return not any(_local_tag(a.tag) == "article" for a in node.iterancestors())
    ident = f"{attrs.get('id', '')} {attrs.get('class', '')}"
    if (
        ident.strip()
        and _COOKIE_TOKEN_RE.search(ident)
        and len(_collect_raw_text(node)) < 1200
    ):
        return True
    return _is_rns_disclaimer_block(node) or _is_high_link_density_chrome(
        node, tag, ctx
    )


def _should_skip_noscript(node: lxml_html.HtmlElement) -> bool:
    txt = " ".join(_collect_raw_text(node).split()).lower()
    if "googletagmanager.com" in txt or ("enable javascript" in txt and len(txt) < 160):
        return True
    return any(
        "googletagmanager.com" in _attrs_dict(f).get("src", "").lower()
        for f in _find_matching(node, lambda n: _local_tag(n.tag) == "iframe")
    )


def _handle_cfemail(
    node: lxml_html.HtmlElement,
    attrs: dict[str, str],
    buf: _LineBuf,
    ctx: _RenderContext,
) -> None:
    if _cfemail_in_boilerplate(node) and (
        decoded := _decode_cfemail_hex(attrs.get("data-cfemail", ""))
    ):
        if ctx.record_gaps:
            _add_notice(ctx.scan, "cfemail_decoded")
        _buf_append_text(buf, decoded)
    elif ctx.record_gaps:
        _add_gap(
            ctx.scan,
            "obfuscated_contact",
            "Substantive Cloudflare data-cfemail span retained without synthetic placeholder",
        )
    _buf_append_text(buf, node.tail)


def _is_open_template(attrs: dict[str, str]) -> bool:
    return (
        attrs.get("shadowrootmode", "").lower() == "open"
        or "data-se-open-shadow-root" in attrs
    )


def _render_cell_text(el: lxml_html.HtmlElement, ctx: _RenderContext) -> str:
    buf = _LineBuf()
    _render_element(el, buf, ctx)
    _buf_break_line(buf)
    return " ".join(seg for seg, synth in buf.segments if not synth)


def _render_template_node(
    node: lxml_html.HtmlElement,
    attrs: dict[str, str],
    buf: _LineBuf,
    ctx: _RenderContext,
) -> None:
    if _is_open_template(attrs):
        _buf_append_text(buf, node.text)
        for child in node:
            _render_element(child, buf, ctx)
        _buf_break_line(buf)
        _buf_append_text(buf, node.tail)
        return
    tid = attrs.get("id", "")
    srm = attrs.get("shadowrootmode", "").lower()
    if (
        ctx.record_gaps
        and tid not in ctx.scan.placeholder_ids
        and (
            srm == "closed"
            or (not tid.startswith("B:") and bool(_collect_raw_text(node).strip()))
        )
    ):
        _add_gap(
            ctx.scan,
            "excluded_inert_or_closed_template",
            "Closed shadow or inert template content was excluded",
            location=tid or None,
        )
    _buf_append_text(buf, node.tail)


def _render_table_row(
    tr_el: lxml_html.HtmlElement, buf: _LineBuf, ctx: _RenderContext
) -> None:
    cells: list[str] = []
    cell_ctx = replace(ctx, in_table_cell=True, include_md_links=False)
    for child in tr_el:
        if _local_tag(child.tag) in ("td", "th"):
            cells.append(_render_cell_text(child, cell_ctx))
        else:
            _render_element(child, buf, cell_ctx)
    _buf_append_table_row(buf, cells, sep=ctx.table_sep)
    _buf_append_text(buf, tr_el.tail)


def _append_continuations(
    cont_id: str | None, buf: _LineBuf, ctx: _RenderContext
) -> None:
    if not cont_id:
        return
    cont_ctx = replace(ctx, inside_cont=True)
    while cont_id and cont_id in ctx.scan.cont_map and cont_id not in ctx.emitted_conts:
        ctx.emitted_conts.add(cont_id)
        cont_node = ctx.scan.cont_map[cont_id]
        _buf_append_text(buf, " ")
        _buf_append_text(buf, cont_node.text)
        for c_child in cont_node:
            _render_element(c_child, buf, cont_ctx)
        cont_id = _attrs_dict(cont_node).get("continuedat")


def _render_standard_element(
    node: lxml_html.HtmlElement,
    tag: str,
    attrs: dict[str, str],
    buf: _LineBuf,
    ctx: _RenderContext,
) -> None:
    is_block = tag in _BLOCK_TAGS and not ctx.in_table_cell
    child_ctx = (
        replace(ctx, in_protected=True)
        if not ctx.in_protected and (tag == "table" or tag in _HEADING_LEVELS)
        else ctx
    )
    if is_block:
        _buf_break_line(buf)
    _buf_append_text(buf, node.text)
    for child in node:
        _render_element(child, buf, child_ctx)
    _append_continuations(attrs.get("continuedat"), buf, child_ctx)
    if is_block:
        _buf_break_line(buf)
    elif ctx.in_table_cell and tag in _BLOCK_TAGS:
        _buf_append_text(buf, " ")
    _buf_append_text(buf, node.tail)


def _should_skip_element(
    node: lxml_html.HtmlElement, tag: str, attrs: dict[str, str], ctx: _RenderContext
) -> bool:
    if tag == "#comment" or tag in _VOID_SKIP_TAGS or tag == "iframe":
        return True
    if (
        tag == "ix:continuation"
        and not ctx.inside_cont
        and attrs.get("id", "") in ctx.scan.referenced_conts
    ):
        return True
    if ctx.in_article_only and _is_article_chrome(node, attrs, ctx):
        return True
    if tag == "noscript" and _should_skip_noscript(node):
        return True
    if _is_hidden_element(attrs, ctx.scan):
        return True
    return (
        tag == "span"
        and attrs.get("class", "").startswith("_ ")
        and len(node) == 0
        and not (node.text or "").strip()
    )


def _render_md_anchor(
    node: lxml_html.HtmlElement,
    attrs: dict[str, str],
    buf: _LineBuf,
    ctx: _RenderContext,
) -> None:
    href = (attrs.get("href") or "").strip()
    inner = _LineBuf()
    inner_ctx = replace(ctx, in_table_cell=True, include_md_links=False)
    _buf_append_text(inner, node.text)
    for child in node:
        _render_element(child, inner, inner_ctx)
    _buf_break_line(inner)
    label = " ".join(seg for seg, synth in inner.segments if not synth)
    if (
        label
        and href.lower().startswith(("http://", "https://"))
        and not any(
            ch.isspace() or ord(ch) < 32 or ord(ch) == 127 or ch in "()<>"
            for ch in href
        )
    ):
        safe_label = label.replace("[", "\\[").replace("]", "\\]")
        _buf_append_text(buf, f"[{safe_label}]({href})")
    elif label:
        _buf_append_text(buf, label)
    _buf_append_text(buf, node.tail)


def _render_element(
    node: lxml_html.HtmlElement, buf: _LineBuf, ctx: _RenderContext
) -> None:
    tag = _local_tag(node.tag)
    attrs = _attrs_dict(node) if tag != "#comment" else {}
    if tag == "template":
        _render_template_node(node, attrs, buf, ctx)
    elif _should_skip_element(node, tag, attrs, ctx):
        _buf_append_text(buf, node.tail)
    elif "__cf_email__" in attrs.get("class", "") or "data-cfemail" in attrs:
        _handle_cfemail(node, attrs, buf, ctx)
    elif tag == "a" and ctx.include_md_links:
        _render_md_anchor(node, attrs, buf, ctx)
    elif tag == "tr" and not ctx.in_table_cell:
        _render_table_row(node, buf, ctx)
    else:
        _render_standard_element(node, tag, attrs, buf, ctx)


def _is_subtree_visible(node: lxml_html.HtmlElement, scan: _ScanState) -> bool:
    cur: lxml_html.HtmlElement | None = node
    while cur is not None:
        tag = _local_tag(cur.tag)
        attrs = _attrs_dict(cur)
        if tag in _VOID_SKIP_TAGS or _is_hidden_element(attrs, scan):
            return False
        if tag == "template" and not _is_open_template(attrs):
            return False
        cur = cur.getparent()
    return True


def _closest_ancestor(
    node: lxml_html.HtmlElement, tag_names: tuple[str, ...]
) -> lxml_html.HtmlElement | None:
    return next(
        (a for a in node.iterancestors() if _local_tag(a.tag) in tag_names), None
    )


def _extract_tables(
    root: lxml_html.HtmlElement, scan: _ScanState
) -> tuple[tuple[tuple[str, ...], ...], ...]:
    tables: list[tuple[tuple[str, ...], ...]] = []
    for tbl in _find_matching(root, lambda n: _local_tag(n.tag) == "table"):
        if not _is_subtree_visible(tbl, scan):
            continue
        rows: list[tuple[str, ...]] = []
        for tr in _find_matching(tbl, lambda n: _local_tag(n.tag) == "tr"):
            if _closest_ancestor(tr, ("table",)) is not tbl or not _is_subtree_visible(
                tr, scan
            ):
                continue
            cell_ctx = _RenderContext(scan=scan, in_table_cell=True, record_gaps=False)
            row_cells = [
                _render_cell_text(c, cell_ctx)
                for c in tr
                if _local_tag(c.tag) in ("td", "th")
            ]
            if any(row_cells):
                rows.append(tuple(row_cells))
        if rows:
            tables.append(tuple(rows))
    return tuple(tables)


def _render_dom_segments(
    node: lxml_html.HtmlElement,
    scan: _ScanState,
    *,
    in_article_only: bool = False,
    table_sep: str = "\t",
    record_gaps: bool = True,
) -> list[tuple[str, bool]]:
    buf = _LineBuf()
    ctx = _RenderContext(
        scan=scan,
        in_article_only=in_article_only,
        table_sep=table_sep,
        record_gaps=record_gaps,
    )
    _render_element(node, buf, ctx)
    _buf_break_line(buf)
    return buf.segments


def _select_primary_article_root(
    root: lxml_html.HtmlElement, scan: _ScanState, body_visible_len: int
) -> lxml_html.HtmlElement:
    def _is_article(n: lxml_html.HtmlElement) -> bool:
        return (
            _local_tag(n.tag) == "article"
            or _attrs_dict(n).get("role", "").lower() == "article"
        )

    bodies = _find_matching(root, lambda n: _local_tag(n.tag) == "body")
    fallback = bodies[0] if bodies else root
    visible = [
        el
        for el in _find_matching(
            root,
            lambda n: (
                _local_tag(n.tag) in ("main", "article")
                or _attrs_dict(n).get("role", "").lower() in ("main", "article")
            ),
        )
        if _is_subtree_visible(el, scan)
    ]
    if not visible:
        return fallback
    lengths = {
        el: _norm_text_len(_collect_raw_text(el, skip_exclude=True, skip_void=True))
        for el in visible
    }
    visible.sort(
        key=lambda el: (
            1 if lengths[el] > 0 else 0,
            lengths[el],
            sum(1 for _ in el.iterancestors()),
        ),
        reverse=True,
    )
    top = visible[0]
    parent = top.getparent()
    if parent is not None and parent is not root and _is_article(top):
        top_len = lengths[top]
        peers = [
            el
            for el in visible
            if el.getparent() is parent
            and _is_article(el)
            and lengths[el] > 0
            and (lengths[el] >= 100 or lengths[el] * 10 >= top_len)
        ]
        if len(peers) >= 2:
            if top_len < 500 and sum(lengths[p] for p in peers) * 3 < body_visible_len:
                return fallback
            return parent
    return top


def _extract_pages(
    root: lxml_html.HtmlElement, scan: _ScanState
) -> tuple[HtmlPageRecord, ...]:
    pages: list[HtmlPageRecord] = []
    for div in _find_matching(root, lambda n: _local_tag(n.tag) == "div"):
        dom_id = _attrs_dict(div).get("id", "")
        if _PF_ID_RE.match(dom_id):
            plain, _ = _build_spans(
                _render_dom_segments(div, scan, record_gaps=False), "unicode_codepoints"
            )
            pages.append(HtmlPageRecord(len(pages) + 1, dom_id, plain))
    return tuple(pages)


def _is_md_block_tag(tag: str) -> bool:
    return (
        tag in _HEADING_LEVELS
        or tag in _MD_LEAF_BLOCKS
        or tag in _MD_CONTAINER_BLOCKS
        or tag in ("li", "pre", "table", "template")
    )


def _is_md_block_node(node: lxml_html.HtmlElement) -> bool:
    tag = _local_tag(node.tag)
    if tag == "#comment":
        return False
    if _is_md_block_tag(tag):
        return True
    return (
        "-" in tag
        and not tag.startswith("ix:")
        and any(
            d is not node
            and isinstance(d.tag, str)
            and _is_md_block_tag(_local_tag(d.tag))
            for d in node.iter()
        )
    )


def _flush_inline_buf(buf: _LineBuf, lines: list[str]) -> None:
    _buf_break_line(buf)
    txt = " ".join(seg for seg, synth in buf.segments if not synth)
    buf.segments.clear()
    if txt:
        lines.append(txt)


def _append_md_table(
    tbl_el: lxml_html.HtmlElement, lines: list[str], scan: _ScanState
) -> None:
    tbls = _extract_tables(tbl_el, scan)
    if not tbls or not tbls[0]:
        return
    cols = max(len(r) for r in tbls[0])
    tbl_lines: list[str] = []
    for idx, row in enumerate(tbls[0]):
        padded = [*(c.replace("|", "\\|") for c in row), *([""] * (cols - len(row)))]
        tbl_lines.append("| " + " | ".join(padded) + " |")
        if idx == 0:
            tbl_lines.append("| " + " | ".join("---" for _ in range(cols)) + " |")
    lines.append("\n".join(tbl_lines))


def _render_leaf_md(node: lxml_html.HtmlElement, ctx: _RenderContext) -> str:
    buf = _LineBuf()
    _buf_append_text(buf, node.text)
    for child in node:
        _render_element(child, buf, ctx)
    _append_continuations(_attrs_dict(node).get("continuedat"), buf, ctx)
    _buf_break_line(buf)
    return " ".join(seg for seg, synth in buf.segments if not synth)


def _append_md_container(
    node: lxml_html.HtmlElement, lines: list[str], ctx: _RenderContext
) -> None:
    if not any(_is_md_block_node(c) for c in node):
        if txt := _render_leaf_md(node, ctx):
            lines.append(txt)
        return
    inline_buf = _LineBuf()
    _buf_append_text(inline_buf, node.text)
    for child in node:
        if _is_md_block_node(child):
            _flush_inline_buf(inline_buf, lines)
            _append_md_node(child, lines, ctx)
            _buf_append_text(inline_buf, child.tail)
        else:
            _render_element(child, inline_buf, ctx)
    _flush_inline_buf(inline_buf, lines)


def _pre_code_lang(node: lxml_html.HtmlElement) -> str:
    code_el = next(
        (c for c in node if isinstance(c.tag, str) and _local_tag(c.tag) == "code"),
        None,
    )
    elems = (node, code_el) if code_el is not None else (node,)
    vals: list[str] = []
    for el in elems:
        attrs = _attrs_dict(el)
        vals.extend(attrs.get(k, "").strip() for k in ("data-language", "data-lang"))
        vals.extend(
            tok.split("-", 1)[1].strip()
            for tok in attrs.get("class", "").split()
            if tok.lower().startswith(("language-", "lang-"))
        )
    vals.extend(_attrs_dict(el).get("lang", "").strip() for el in elems)
    return next((v for v in vals if v and _CODE_LANG_RE.match(v)), "")


def _walk_pre_child(
    el: lxml_html.HtmlElement, parts: list[str], ctx: _RenderContext
) -> bool:
    tag = _local_tag(el.tag)
    attrs = _attrs_dict(el)
    if (
        tag in _VOID_SKIP_TAGS
        or tag in ("iframe", "button")
        or _is_hidden_element(attrs, ctx.scan)
    ):
        parts.append(el.tail or "")
        return True
    if tag == "template":
        if _is_open_template(attrs):
            parts.append(el.text or "")
            for ch in el:
                _walk_pre_node(ch, parts, ctx, is_root=False)
        parts.append(el.tail or "")
        return True
    if "__cf_email__" in attrs.get("class", "") or "data-cfemail" in attrs:
        if _cfemail_in_boilerplate(el) and (
            dec := _decode_cfemail_hex(attrs.get("data-cfemail", ""))
        ):
            parts.append(dec)
        parts.append(el.tail or "")
        return True
    if tag == "br":
        parts.append("\n" + (el.tail or ""))
        return True
    return False


def _walk_pre_node(
    el: lxml_html.HtmlElement,
    parts: list[str],
    ctx: _RenderContext,
    *,
    is_root: bool,
) -> None:
    if _local_tag(el.tag) == "#comment":
        if not is_root and el.tail:
            parts.append(el.tail)
        return
    if not is_root and _walk_pre_child(el, parts, ctx):
        return
    parts.append(el.text or "")
    for ch in el:
        _walk_pre_node(ch, parts, ctx, is_root=False)
    if not is_root:
        parts.append(el.tail or "")


def _append_md_pre(
    node: lxml_html.HtmlElement, lines: list[str], ctx: _RenderContext
) -> None:
    parts: list[str] = []
    _walk_pre_node(node, parts, ctx, is_root=True)
    raw_lines = "".join(parts).replace("\r\n", "\n").replace("\r", "\n").split("\n")
    while raw_lines and not raw_lines[0].strip():
        raw_lines.pop(0)
    while raw_lines and not raw_lines[-1].strip():
        raw_lines.pop()
    if not raw_lines:
        return
    body = "\n".join(raw_lines)
    fence = "`" * max(
        3,
        max((len(m.group(0)) for m in _BACKTICK_RUN_RE.finditer(body)), default=0) + 1,
    )
    lines.append(f"{fence}{_pre_code_lang(node)}\n{body}\n{fence}")


def _append_md_li(
    node: lxml_html.HtmlElement, lines: list[str], ctx: _RenderContext
) -> None:
    if any(isinstance(d.tag, str) and _local_tag(d.tag) == "pre" for d in node.iter()):
        before = len(lines)
        _append_md_container(node, lines, ctx)
        if len(lines) > before and not lines[before].startswith(
            ("```", "- ", "#", "| ")
        ):
            lines[before] = f"- {lines[before]}"
    elif txt := _render_leaf_md(node, ctx):
        lines.append(f"- {txt}")


def _append_md_leaf(
    node: lxml_html.HtmlElement, tag: str, lines: list[str], ctx: _RenderContext
) -> None:
    if txt := _render_leaf_md(node, ctx):
        level = _HEADING_LEVELS.get(tag)
        prefix = "#" * level + " " if level else ("> " if tag == "blockquote" else "")
        lines.append(f"{prefix}{txt}")


def _append_md_node(
    node: lxml_html.HtmlElement, lines: list[str], ctx: _RenderContext
) -> None:
    tag = _local_tag(node.tag)
    if tag == "#comment":
        return
    attrs = _attrs_dict(node)
    if _should_skip_element(node, tag, attrs, ctx):
        return
    child_ctx = (
        replace(ctx, in_protected=True)
        if not ctx.in_protected and (tag == "table" or tag in _HEADING_LEVELS)
        else ctx
    )
    if tag == "template":
        if _is_open_template(attrs):
            for child in node:
                _append_md_node(child, lines, child_ctx)
    elif tag == "table":
        _append_md_table(node, lines, ctx.scan)
    elif tag == "pre":
        _append_md_pre(node, lines, child_ctx)
    elif tag == "li":
        _append_md_li(node, lines, child_ctx)
    elif tag in _HEADING_LEVELS or tag in _MD_LEAF_BLOCKS:
        _append_md_leaf(node, tag, lines, child_ctx)
    else:
        _append_md_container(node, lines, child_ctx)


def _format_markdown(
    root: lxml_html.HtmlElement, scan: _ScanState, *, in_article_only: bool = False
) -> str:
    lines: list[str] = []
    ctx = _RenderContext(
        scan=scan,
        in_article_only=in_article_only,
        record_gaps=False,
        include_md_links=True,
    )
    _append_md_node(root, lines, ctx)
    return "\n\n".join(lines)


def _build_metadata(
    scan: _ScanState, enc_notices: list[str], opts: HtmlOptions
) -> HtmlMetadata:
    all_notices = list(dict.fromkeys([*enc_notices, *scan.notices]))
    if (
        opts.dom_origin == "browser_rendered_dom"
        and "browser_rendered_dom" not in all_notices
    ):
        all_notices.append("browser_rendered_dom")
    m = scan.meta
    declared = HtmlDeclaredMetadata(
        m.title or m.og_title,
        m.author,
        m.language,
        m.published_date or m.time_published_date,
        m.modified_date,
        tuple(m.extra),
    )
    return HtmlMetadata(declared, opts.dom_origin, tuple(all_notices))


def _is_cloudflare_challenge(title: str | None, plain_text: str) -> bool:
    plain_low = plain_text.lower()
    return "just a moment" in (title or "").lower() or (
        "checking if the site connection is secure" in plain_low
        and len(plain_low) < 500
    )


def _make_empty_html_doc(
    outcome: Literal["usable", "partial", "needs_render"],
    meta: HtmlMetadata,
    resolved_encoding: str,
    scan: _ScanState,
    opts: HtmlOptions,
) -> HtmlDocument:
    md = "" if opts.include_markdown else None
    return HtmlDocument(
        outcome,
        meta,
        resolved_encoding,
        "",
        "",
        "",
        md,
        (),
        (),
        tuple(scan.structured_facts),
        tuple(scan.passive_scripts),
        (),
        tuple(art for art, _ in scan.iframes),
        tuple(scan.gaps),
        md,
    )


def _needs_render_document(
    scan: _ScanState, meta: HtmlMetadata, resolved_encoding: str, opts: HtmlOptions
) -> HtmlDocument | HtmlFailure:
    if opts.escalation_policy == "fail_on_unusable":
        return HtmlFailure(
            "script_shell_only",
            "HTML document contains only an unhydrated script shell or challenge page",
        )
    _add_gap(
        scan,
        "script_shell_only",
        "Static HTML requires JavaScript execution or browser rendering",
    )
    return _make_empty_html_doc("needs_render", meta, resolved_encoding, scan, opts)


def _empty_static_document(
    scan: _ScanState, meta: HtmlMetadata, resolved_encoding: str, opts: HtmlOptions
) -> HtmlDocument | HtmlFailure:
    if opts.allow_empty_static:
        outcome: Literal["usable", "partial"] = (
            "partial" if (scan.gaps or scan.iframes) else "usable"
        )
    else:
        if opts.escalation_policy == "fail_on_unusable":
            return HtmlFailure(
                "empty_static", "HTML document produced no extractable visible content"
            )
        _add_gap(
            scan,
            "empty_static",
            "HTML document produced no extractable visible content",
        )
        outcome = "partial"
    return _make_empty_html_doc(outcome, meta, resolved_encoding, scan, opts)


def _load_parsed_html(
    source: bytes | str | PathLike[str],
    opts: HtmlOptions,
    declared_hint: str | None,
) -> tuple[lxml_html.HtmlElement, str, list[str]] | HtmlFailure:
    try:
        with open_regular_source(
            source, max_input_bytes=opts.max_input_bytes
        ) as opened:
            raw = opened.stream.read()
    except SecurityError as exc:
        return _map_security_error(exc.code, exc.reason, exc.detail)
    if (binary_err := _check_binary_target(raw)) is not None:
        return binary_err
    decoded = _decode_html_bytes(raw, opts, declared_hint)
    if isinstance(decoded, HtmlFailure):
        return decoded
    text, resolved_encoding, enc_notices = decoded
    prepared = _prepare_html_source(text)
    if isinstance(prepared, HtmlFailure):
        return prepared
    try:
        parser = lxml_html.HTMLParser(recover=True, no_network=True, collect_ids=True)
        root = lxml_html.fromstring(prepared, parser=parser)
    except (etree.ParserError, ValueError) as exc:
        return HtmlFailure(
            "corrupt_or_empty_document",
            "Malformed or empty HTML document",
            detail=str(exc),
        )
    return root, resolved_encoding, enc_notices


def extract_html(
    source: bytes | str | PathLike[str],
    *,
    options: HtmlOptions | None = None,
    declared_hint: str | None = None,
) -> HtmlDocument | HtmlFailure:
    """Extract HTML/XHTML DOM prose, articles, tables, iXBRL facts, and passive scripts."""
    opts = options if options is not None else HtmlOptions()
    loaded = _load_parsed_html(source, opts, declared_hint)
    if isinstance(loaded, HtmlFailure):
        return loaded
    root, resolved_encoding, enc_notices = loaded

    scan = _scan_dom(root, opts)
    full_segments = _render_dom_segments(root, scan)
    plain, spans = _build_spans(full_segments, opts.span_basis)

    canonical_segments = _render_dom_segments(
        root, scan, table_sep=" | ", record_gaps=False
    )
    canonical_structured, _ = _build_spans(canonical_segments, opts.span_basis)

    art_root = _select_primary_article_root(root, scan, len(plain))
    _ensure_link_metrics(art_root, scan)
    art_segments = _render_dom_segments(
        art_root, scan, in_article_only=True, record_gaps=False
    )
    primary_article, _ = _build_spans(art_segments, opts.span_basis)
    tables = _extract_tables(root, scan)
    pages = _extract_pages(root, scan)
    metadata = _build_metadata(scan, enc_notices, opts)

    if _is_cloudflare_challenge(scan.meta.title, plain) or (
        not plain.strip() and (scan.has_unhydrated_shell or scan.has_active_script)
    ):
        return _needs_render_document(scan, metadata, resolved_encoding, opts)

    if not plain.strip():
        return _empty_static_document(scan, metadata, resolved_encoding, opts)

    markdown = _format_markdown(root, scan) if opts.include_markdown else None
    primary_article_markdown = (
        _format_markdown(art_root, scan, in_article_only=True)
        if opts.include_markdown
        else None
    )
    outcome: Literal["usable", "partial"] = (
        "partial" if (scan.gaps or scan.iframes) else "usable"
    )
    return HtmlDocument(
        outcome,
        metadata,
        resolved_encoding,
        plain,
        primary_article,
        canonical_structured or plain,
        markdown,
        tables,
        pages,
        tuple(scan.structured_facts),
        tuple(scan.passive_scripts),
        spans,
        tuple(art for art, _ in scan.iframes),
        tuple(scan.gaps),
        primary_article_markdown,
    )


def extract_iframe_srcdoc(
    source: bytes | str | PathLike[str],
    *,
    locator: str,
    expected_sha256: str | None = None,
    options: HtmlOptions | None = None,
) -> bytes | HtmlFailure:
    """Resolve and SHA-256-verify a detached ``<iframe srcdoc>`` payload on Hop-2."""
    opts = options if options is not None else HtmlOptions()
    loaded = _load_parsed_html(source, opts, None)
    if isinstance(loaded, HtmlFailure):
        return loaded
    root, _, _ = loaded

    scan = _ScanState(meta=_MetaScratch())
    for iframe_el in _find_matching(root, lambda n: _local_tag(n.tag) == "iframe"):
        _record_iframe_element(_attrs_dict(iframe_el), scan)
    for artifact, payload in scan.iframes:
        if artifact.locator != locator:
            continue
        if (
            expected_sha256 is not None
            and artifact.sha256.lower() != expected_sha256.lower()
        ):
            return HtmlFailure(
                "sha256_mismatch", f"Iframe srcdoc {locator!r} SHA-256 mismatch"
            )
        return payload
    return HtmlFailure(
        "artifact_not_found", f"Iframe srcdoc locator {locator!r} was not found"
    )
