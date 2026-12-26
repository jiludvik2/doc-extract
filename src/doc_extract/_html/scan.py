"""Private DOM scanning, metadata, passive script, and iXBRL fact helpers for ``doc_extract.html``."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, DecimalException
from typing import Literal, TypeAlias

from lxml import html as lxml_html

from doc_extract._html.support import (
    InheritedVisibility,
    StylesheetHideRules,
    evaluate_element_visibility,
    is_hard_hidden_decls,
    parse_inline_declarations,
    parse_stylesheet_rules,
)

SpanBasis: TypeAlias = Literal["utf8_bytes", "unicode_codepoints"]

PassiveScriptKind: TypeAlias = Literal[
    "json_ld", "next_data", "nuxt_data", "application_json"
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

_IX_NS = "http://www.xbrl.org/2013/inlineXBRL"
_IX_NAMESPACES = frozenset({_IX_NS, "http://www.xbrl.org/2008/inlineXBRL"})
_IX_LOCAL_TAGS = frozenset(
    {"header", "hidden", "exclude", "nonfraction", "nonnumeric", "continuation"}
)
_RC_RE = re.compile(r"\$RC\(\s*['\"]([^'\"]+)['\"]\s*,\s*['\"]([^'\"]+)['\"]\s*\)")
_DATA_URI_B64_RE = re.compile(r"data\s*:[^;\"'\s)]+;base64,", re.I)
_VOID_SKIP_TAGS = frozenset(
    {
        "head",
        "script",
        "style",
        "svg",
        "ix:header",
        "ix:hidden",
        "ix:exclude",
        "img",
        "annotation",
        "annotation-xml",
    }
)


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
    link_metrics: dict[lxml_html.HtmlElement, tuple[int, int, int, bool]] = field(
        default_factory=dict
    )
    css_rules: StylesheetHideRules = field(default_factory=StylesheetHideRules)
    ix_hidden_nodes: set[lxml_html.HtmlElement] = field(default_factory=set)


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


_HTML_BAD_GLYPH_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ue000-\uf8ff]")
_HTML_PUA_BULLETS = {
    "\uf0b7": "\u2022",
    "\uf0a7": "\u2022",
    "\uf076": "\u2022",
    "\uf0d8": "\u2022",
    "\uf0fc": "\u2713",
}


def _clean_html_glyphs(text: str) -> str:
    if _HTML_BAD_GLYPH_RE.search(text) is None:
        return text
    return _HTML_BAD_GLYPH_RE.sub(lambda m: _HTML_PUA_BULLETS.get(m.group(0), ""), text)


def _buf_append_text(buf: _LineBuf, text: str | None) -> None:
    if text:
        cleaned = _clean_html_glyphs(text)
        if cleaned:
            buf.line_parts.append(cleaned)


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


_TAG_CACHE: dict[str, str] = {}


def _local_tag(raw_tag: object) -> str:
    if not isinstance(raw_tag, str):
        return "#comment"
    cached = _TAG_CACHE.get(raw_tag)
    if cached is not None:
        return cached
    tag = raw_tag.strip()
    if tag.startswith("{"):
        ns, local = tag[1:].split("}", 1)
        lower_local = local.lower()
        res = f"ix:{lower_local}" if ns == _IX_NS else lower_local
    elif ":" in tag:
        lower = tag.lower()
        res = lower if lower.startswith("ix:") else lower.split(":", 1)[1]
    else:
        res = tag.lower()
    if len(_TAG_CACHE) < 4096:
        _TAG_CACHE[raw_tag] = res
    return res


def _attrs_dict(el: lxml_html.HtmlElement) -> dict[str, str]:
    raw_attrib = el.attrib
    if not raw_attrib:
        return {}
    return {str(k).lower(): str(v) for k, v in raw_attrib.items()}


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
    kind = _classify_script_kind(attrs)
    if kind is None:
        for b_id, s_id in _RC_RE.findall(raw_js):
            scan.placeholder_ids.add(b_id)
            scan.promoted_ids.add(s_id)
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
    if w in ("0", "1") and h in ("0", "1"):
        return True
    decls = parse_inline_declarations(attrs.get("style", ""))
    return is_hard_hidden_decls(decls) or decls.get("visibility") in (
        "hidden",
        "collapse",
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
    if not cleaned or abs(scale) > 1000:
        return None
    try:
        scaled = Decimal(cleaned) * (Decimal(10) ** scale)
    except DecimalException:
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
    tag_and_hidden: tuple[str, bool],
    attrs: dict[str, str],
    opts: HtmlOptions,
    scan: _ScanState,
) -> None:
    tag, in_hidden = tag_and_hidden
    if (
        tag == "title"
        and not scan.meta.title
        and (txt := " ".join(_collect_raw_text(node).split()))
    ):
        scan.meta.title = txt
    elif tag == "meta":
        _record_meta_element(attrs, scan.meta)
    elif tag == "style":
        parse_stylesheet_rules(_collect_raw_text(node), scan.css_rules)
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


_DATA_URI_TAG_ATTRS: dict[str, tuple[str, ...]] = {
    "img": ("src", "srcset"),
    "source": ("src", "srcset"),
    "image": ("href", "xlink:href"),
    "feimage": ("href", "xlink:href"),
    "object": ("data",),
    "video": ("src", "poster"),
    "audio": ("src",),
    "embed": ("src",),
}


def _record_data_uri_hits(
    node: lxml_html.HtmlElement, tag: str, attrs: dict[str, str], scan: _ScanState
) -> None:
    if (check_attrs := _DATA_URI_TAG_ATTRS.get(tag)) is not None:
        for attr in check_attrs:
            val = attrs.get(attr, "")
            if "base64," in val.lower():
                scan.data_uri_count += len(_DATA_URI_B64_RE.findall(val))
    elif tag == "style":
        raw_css = _collect_raw_text(node)
        if "base64," in raw_css.lower():
            scan.data_uri_count += len(_DATA_URI_B64_RE.findall(raw_css))
        return
    if (style := attrs.get("style", "")) and "base64," in style.lower():
        scan.data_uri_count += len(_DATA_URI_B64_RE.findall(style))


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
    stack: list[tuple[lxml_html.HtmlElement, bool, bool]] = [(root, False, False)]
    while stack:
        node, in_hidden, ix_default_ns = stack.pop()
        tag = _local_tag(node.tag)
        if tag == "#comment":
            continue
        attrs = _attrs_dict(node)
        cur_ix_ns = (
            attrs["xmlns"].strip() in _IX_NAMESPACES
            if "xmlns" in attrs
            else ix_default_ns
        )
        eff_tag = f"ix:{tag}" if cur_ix_ns and tag in _IX_LOCAL_TAGS else tag
        if eff_tag in ("ix:hidden", "ix:header", "ix:exclude"):
            scan.ix_hidden_nodes.add(node)
        next_hidden = in_hidden or eff_tag in ("ix:hidden", "ix:header")

        _visit_scan_element(node, (eff_tag, in_hidden), attrs, opts, scan)
        _record_data_uri_hits(node, eff_tag, attrs, scan)
        if not in_hidden and attrs.get("continuedat"):
            scan.referenced_conts.add(attrs["continuedat"])
        stack.extend((child, next_hidden, cur_ix_ns) for child in reversed(list(node)))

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


def _eval_visibility(
    attrs: dict[str, str], scan: _ScanState, parent_vis: InheritedVisibility
) -> tuple[bool, InheritedVisibility]:
    nid = attrs.get("id", "")
    return evaluate_element_visibility(
        attrs,
        scan.css_rules,
        parent_vis,
        is_promoted=bool(nid and nid in scan.promoted_ids),
    )


def _is_open_template(attrs: dict[str, str]) -> bool:
    return (
        attrs.get("shadowrootmode", "").lower() == "open"
        or "data-se-open-shadow-root" in attrs
    )


def _node_visibility(
    node: lxml_html.HtmlElement, scan: _ScanState
) -> tuple[bool, InheritedVisibility]:
    chain: list[lxml_html.HtmlElement] = []
    cur: lxml_html.HtmlElement | None = node
    while cur is not None:
        chain.append(cur)
        cur = cur.getparent()
    vis = InheritedVisibility()
    for el in reversed(chain):
        tag = _local_tag(el.tag)
        attrs = _attrs_dict(el)
        if tag in _VOID_SKIP_TAGS or el in scan.ix_hidden_nodes:
            return True, vis
        if tag == "template" and not _is_open_template(attrs):
            return True, vis
        hard_hidden, vis = _eval_visibility(attrs, scan, vis)
        if hard_hidden:
            return True, vis
    return False, vis


def _is_subtree_visible(node: lxml_html.HtmlElement, scan: _ScanState) -> bool:
    hard_hidden, vis = _node_visibility(node, scan)
    return not hard_hidden and not vis.is_hidden
