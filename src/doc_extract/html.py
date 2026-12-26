"""Independent standalone HTML and XHTML/iXBRL extraction module."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from os import PathLike
from typing import Literal, TypeAlias, assert_never

from lxml import etree, html as lxml_html

from doc_extract._html.scan import (
    _VOID_SKIP_TAGS,
    HtmlGap as HtmlGap,
    HtmlGapCode as HtmlGapCode,
    HtmlIframeArtifact as HtmlIframeArtifact,
    HtmlJsonScalar as HtmlJsonScalar,
    HtmlJsonValue as HtmlJsonValue,
    HtmlOptions as HtmlOptions,
    HtmlSpan as HtmlSpan,
    PassiveScriptKind as PassiveScriptKind,
    PassiveScriptRecord as PassiveScriptRecord,
    SpanBasis as SpanBasis,
    StructuredFact as StructuredFact,
    _add_gap,
    _add_notice,
    _attrs_dict,
    _buf_append_table_row,
    _buf_append_text,
    _buf_break_line,
    _clean_html_glyphs,
    _collect_raw_text,
    _decode_cfemail_hex,
    _eval_visibility,
    _find_matching,
    _is_open_template,
    _is_subtree_visible,
    _LineBuf,
    _local_tag,
    _MetaScratch,
    _node_visibility,
    _record_iframe_element,
    _scan_dom,
    _ScanState,
)
from doc_extract._html.support import (
    InheritedVisibility,
    check_binary_target,
    decode_html_bytes,
    prepare_html_source,
    strip_inline_base64_bytes,
    strip_inline_base64_str,
)
from doc_extract._security.error import SecurityError, SecurityErrorCode
from doc_extract._security.fs import open_regular_source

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
_CF_CHALLENGE_CUES = (
    "cloudflare",
    "ray id",
    "enable javascript",
    "checking if the site connection is secure",
    "checking your browser",
    "verify you are human",
    "ddos protection",
)
_PF_ID_RE = re.compile(r"^pf([0-9]+|[0-9a-fA-F]+)$")
_COOKIE_TOKEN_RE = re.compile(r"\b(?:cookie|consent|gdpr|onetrust|cybotcookie)\b", re.I)
_ARIA_HIDDEN_CHROME_RE = re.compile(
    r"(?:^|[\s_-])(?:modal|dropdown|menu|tooltip|copy-md|keys)(?:$|[\s_-])", re.I
)
_UI_WIDGET_CHROME_RE = re.compile(r"\bcopy-md-group\b", re.I)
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


_MAX_COLSPAN = 64
_MAX_ROWSPAN = 64
_MAX_TABLE_COLS = 256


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
    vis: InheritedVisibility = field(default_factory=InheritedVisibility)
    md_block_nodes: set[lxml_html.HtmlElement] | None = None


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
            metrics[node] = (0, 0, 0, False)
            continue
        if not visited:
            stack.append((node, True))
            stack.extend((child, False) for child in reversed(list(node)))
            continue
        total = _norm_text_len(node.text)
        a_cnt = 0
        a_chars = 0
        has_content_desc = False
        for child in node:
            ctag = _local_tag(child.tag)
            if ctag not in ("#comment", "ix:exclude", "ix:hidden"):
                ct, ca_cnt, ca_chars, c_desc = metrics.get(child, (0, 0, 0, False))
                total += ct
                has_content_desc = (
                    has_content_desc
                    or c_desc
                    or ctag == "table"
                    or ctag in _HEADING_LEVELS
                )
                if ctag == "a":
                    a_cnt += 1
                    a_chars += ct
                else:
                    a_cnt += ca_cnt
                    a_chars += ca_chars
            total += _norm_text_len(child.tail)
        metrics[node] = (total, a_cnt, a_chars, has_content_desc)


def _is_high_link_density_chrome(
    node: lxml_html.HtmlElement, tag: str, ctx: _RenderContext
) -> bool:
    if ctx.in_protected or tag not in _LINK_DENSITY_TAGS:
        return False
    metric = ctx.scan.link_metrics.get(node)
    if metric is None:
        _ensure_link_metrics(node, ctx.scan)
        metric = ctx.scan.link_metrics[node]
    total_chars, anchor_count, anchor_chars, has_content_desc = metric
    if has_content_desc:
        return False
    if tag in ("ul", "ol"):
        parent = node.getparent()
        if parent is not None and _local_tag(parent.tag) == "li":
            return False
    if tag == "p" and any(
        _local_tag(a.tag) in ("article", "main") for a in node.iterancestors()
    ):
        txt = _collect_raw_text(node, skip_exclude=True, skip_void=True)
        if ":" in txt or "," in txt:
            return False
    return (
        0 < total_chars < 400 and anchor_count >= 3 and anchor_chars * 2 > total_chars
    )


def _is_article_header_chrome(node: lxml_html.HtmlElement, role: str) -> bool:
    if role == "banner":
        return True
    if any(_local_tag(a.tag) == "article" for a in node.iterancestors()):
        return False
    if not any(_local_tag(a.tag) == "main" for a in node.iterancestors()):
        return True
    has_heading = False
    for el in node.iter():
        if not isinstance(el.tag, str):
            continue
        ltag = _local_tag(el.tag)
        if ltag == "nav":
            return True
        if ltag in _HEADING_LEVELS:
            has_heading = True
    return not has_heading


def _is_aria_or_widget_chrome(
    tag: str, role: str, cls: str, attrs: dict[str, str], ident: str
) -> bool:
    if attrs.get("aria-hidden", "").lower() == "true" and (
        tag == "textarea"
        or role in ("dialog", "menu", "tooltip")
        or bool(ident.strip() and _ARIA_HIDDEN_CHROME_RE.search(ident))
    ):
        return True
    return tag == "div" and bool(_UI_WIDGET_CHROME_RE.search(cls))


def _is_article_chrome(
    node: lxml_html.HtmlElement, attrs: dict[str, str], ctx: _RenderContext
) -> bool:
    tag = _local_tag(node.tag)
    role = attrs.get("role", "").lower()
    cls = attrs.get("class", "")
    ident = f"{attrs.get('id', '')} {cls}"
    if _is_aria_or_widget_chrome(tag, role, cls, attrs, ident):
        return True
    if tag == "aside" and "quote" in cls.lower().split() and role != "complementary":
        return False
    if tag in _CHROME_TAGS or role in _CHROME_ROLES:
        return True
    if tag == "header":
        return _is_article_header_chrome(node, role)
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
    parts: list[str] = [node.text or ""]
    for child in node:
        if _local_tag(child.tag) != "iframe":
            parts.append(_collect_raw_text(child, skip_void=True))
        if child.tail:
            parts.append(child.tail)
    txt = " ".join("".join(parts).split()).lower()
    if not txt:
        return True
    return "googletagmanager.com" in txt or (
        "enable javascript" in txt and len(txt) < 160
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


def _render_cell_text(el: lxml_html.HtmlElement, ctx: _RenderContext) -> str:
    buf = _LineBuf()
    _render_element(el, buf, ctx)
    _buf_break_line(buf)
    return " ".join(seg for seg, synth in buf.segments if not synth)


_RenderStackItem: TypeAlias = (
    tuple[Literal["enter"], lxml_html.HtmlElement, _RenderContext]
    | tuple[Literal["tail"], lxml_html.HtmlElement, _RenderContext]
    | tuple[Literal["break"], _RenderContext, bool]
    | tuple[Literal["cont"], str, _RenderContext]
)


def _push_open_template(
    node: lxml_html.HtmlElement,
    attrs: dict[str, str],
    buf: _LineBuf,
    ctx: _RenderContext,
    stack: list[_RenderStackItem],
) -> None:
    if _is_open_template(attrs):
        if not ctx.vis.is_hidden:
            _buf_append_text(buf, node.text)
            stack.append(("break", ctx, True))
        stack.extend(("enter", child, ctx) for child in reversed(list(node)))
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


def _buf_ends_with_digit(buf: _LineBuf) -> bool:
    tail = ""
    for part in reversed(buf.line_parts):
        if part:
            tail = part[-2:] + tail
            if len(tail) >= 2:
                break
    return bool(tail) and (
        tail[-1].isdigit()
        or (len(tail) >= 2 and tail[-1] == "%" and tail[-2].isdigit())
    )


def _first_nonempty_char(node: lxml_html.HtmlElement) -> str:
    stack: list[tuple[bool, lxml_html.HtmlElement]] = [(True, node)]
    while stack:
        entering, el = stack.pop()
        if not entering:
            if el is not node and el.tail and (s := el.tail.lstrip()):
                return s[0]
            continue
        if not isinstance(el.tag, str):
            if el is not node and el.tail and (s := el.tail.lstrip()):
                return s[0]
            continue
        if el.text and (s := el.text.lstrip()):
            return s[0]
        stack.append((False, el))
        stack.extend((True, ch) for ch in reversed(list(el)))
    return ""


def _push_standard_element(
    node: lxml_html.HtmlElement,
    tag_and_cont: tuple[str, str | None],
    buf: _LineBuf,
    ctx: _RenderContext,
    stack: list[_RenderStackItem],
) -> None:
    tag, cid = tag_and_cont
    is_block = tag in _BLOCK_TAGS and not ctx.in_table_cell
    child_ctx = (
        replace(ctx, in_protected=True)
        if not ctx.in_protected and (tag == "table" or tag in _HEADING_LEVELS)
        else ctx
    )
    if is_block and not ctx.vis.is_hidden:
        _buf_break_line(buf)
    if not ctx.vis.is_hidden:
        if (
            tag == "sup"
            and _buf_ends_with_digit(buf)
            and _first_nonempty_char(node).isdigit()
        ):
            _buf_append_text(buf, " ")
        _buf_append_text(buf, node.text)
        if is_block:
            stack.append(("break", child_ctx, True))
        elif child_ctx.in_table_cell and tag in _BLOCK_TAGS:
            stack.append(("break", child_ctx, False))
        if cid:
            stack.append(("cont", cid, replace(child_ctx, inside_cont=True)))
    stack.extend(("enter", child, child_ctx) for child in reversed(list(node)))


def _should_skip_element(
    node: lxml_html.HtmlElement, tag: str, attrs: dict[str, str], ctx: _RenderContext
) -> bool:
    if (
        tag == "#comment"
        or tag in _VOID_SKIP_TAGS
        or tag == "iframe"
        or node in ctx.scan.ix_hidden_nodes
    ):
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
    if attrs.get("aria-hidden", "").lower() == "true" and (
        tag == "textarea" or "katex-html" in attrs.get("class", "").split()
    ):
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
    if len(node) == 0:
        label = " ".join((node.text or "").split())
    else:
        inner = _LineBuf()
        prev_cell, prev_links = ctx.in_table_cell, ctx.include_md_links
        ctx.in_table_cell, ctx.include_md_links = True, False
        try:
            _buf_append_text(inner, node.text)
            for child in node:
                _render_element(child, inner, ctx)
        finally:
            ctx.in_table_cell, ctx.include_md_links = prev_cell, prev_links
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


def _append_visible_tail(
    buf: _LineBuf, node: lxml_html.HtmlElement, ctx: _RenderContext
) -> None:
    if not ctx.vis.is_hidden:
        _buf_append_text(buf, node.tail)


def _resolve_render_ctx(
    node: lxml_html.HtmlElement,
    tag: str,
    attrs: dict[str, str],
    buf: _LineBuf,
    ctx: _RenderContext,
) -> _RenderContext | None:
    if _should_skip_element(node, tag, attrs, ctx):
        _append_visible_tail(buf, node, ctx)
        return None
    hard_hidden, next_vis = _eval_visibility(attrs, ctx.scan, ctx.vis)
    if hard_hidden:
        _append_visible_tail(buf, node, ctx)
        return None
    return replace(ctx, vis=next_vis) if next_vis != ctx.vis else ctx


def _render_nested_table_inline(
    tbl_el: lxml_html.HtmlElement,
    buf: _LineBuf,
    ctx: _RenderContext,
    render_cell: Callable[[lxml_html.HtmlElement, _RenderContext], str],
) -> None:
    row_texts: list[str] = []
    for tr in _find_matching(tbl_el, lambda n: _local_tag(n.tag) == "tr"):
        if _closest_ancestor(tr, ("table",)) is not tbl_el:
            continue
        hard_hidden, tr_vis = _node_visibility(tr, ctx.scan)
        if hard_hidden:
            continue
        cell_ctx = replace(ctx, in_table_cell=True, vis=tr_vis)
        cells = [
            txt
            for c in tr
            if _local_tag(c.tag) in ("td", "th") and (txt := render_cell(c, cell_ctx))
        ]
        if cells:
            row_texts.append(" | ".join(cells))
    if row_texts:
        _buf_append_text(buf, " ")
        _buf_append_text(buf, "; ".join(row_texts))
        _buf_append_text(buf, " ")


def _render_math_fraction(
    node: lxml_html.HtmlElement,
    buf: _LineBuf,
    ctx: _RenderContext,
    render_child: Callable[[lxml_html.HtmlElement, _LineBuf, _RenderContext], None],
) -> None:
    children = [
        c for c in node if isinstance(c.tag, str) and _local_tag(c.tag) != "#comment"
    ]
    if len(children) != 2:
        for ch in children:
            render_child(ch, buf, ctx)
        return
    num_buf, den_buf = _LineBuf(), _LineBuf()
    render_child(children[0], num_buf, ctx)
    render_child(children[1], den_buf, ctx)
    _buf_break_line(num_buf)
    _buf_break_line(den_buf)
    num = " ".join(seg for seg, synth in num_buf.segments if not synth).strip()
    den = " ".join(seg for seg, synth in den_buf.segments if not synth).strip()
    if num and den:
        num_s = (
            f"({num})" if len(num) > 1 and any(op in num for op in "+-\u2212 ") else num
        )
        den_s = (
            f"({den})" if len(den) > 1 and any(op in den for op in "+-\u2212 ") else den
        )
        _buf_append_text(buf, f"{num_s}/{den_s}")


def _render_math_script(
    node: lxml_html.HtmlElement,
    op: str,
    buf: _LineBuf,
    ctx: _RenderContext,
    render_child: Callable[[lxml_html.HtmlElement, _LineBuf, _RenderContext], None],
) -> None:
    children = [
        c for c in node if isinstance(c.tag, str) and _local_tag(c.tag) != "#comment"
    ]
    if len(children) != 2:
        for ch in children:
            render_child(ch, buf, ctx)
        return
    base_buf, exp_buf = _LineBuf(), _LineBuf()
    render_child(children[0], base_buf, ctx)
    render_child(children[1], exp_buf, ctx)
    _buf_break_line(base_buf)
    _buf_break_line(exp_buf)
    base = " ".join(seg for seg, synth in base_buf.segments if not synth).strip()
    exp = " ".join(seg for seg, synth in exp_buf.segments if not synth).strip()
    if base and exp:
        _buf_append_text(buf, f"{base}{op}{exp}")
    elif base:
        _buf_append_text(buf, base)


def _render_math_node(
    tag: str,
    node: lxml_html.HtmlElement,
    buf: _LineBuf,
    ctx: _RenderContext,
    render_child: Callable[[lxml_html.HtmlElement, _LineBuf, _RenderContext], None],
) -> None:
    if tag == "mfrac":
        _render_math_fraction(node, buf, ctx, render_child)
    else:
        _render_math_script(node, "^", buf, ctx, render_child)


def _is_duplicate_continuation(
    tag: str, attrs: dict[str, str], ctx: _RenderContext
) -> bool:
    if tag != "ix:continuation" or not (cid := attrs.get("id", "")):
        return False
    if cid in ctx.emitted_conts:
        return True
    ctx.emitted_conts.add(cid)
    return False


def _enter_render_node(
    node: lxml_html.HtmlElement,
    buf: _LineBuf,
    ctx: _RenderContext,
    stack: list[_RenderStackItem],
) -> None:
    tag = _local_tag(node.tag)
    attrs = _attrs_dict(node) if tag != "#comment" else {}
    if tag == "template":
        stack.append(("tail", node, ctx))
        _push_open_template(node, attrs, buf, ctx, stack)
        return
    el_ctx = _resolve_render_ctx(node, tag, attrs, buf, ctx)
    if el_ctx is None:
        return
    stack.append(("tail", node, ctx))
    if _is_duplicate_continuation(tag, attrs, el_ctx):
        return
    if "__cf_email__" in attrs.get("class", "") or "data-cfemail" in attrs:
        if not el_ctx.vis.is_hidden:
            _handle_cfemail(node, attrs, buf, el_ctx)
    elif tag in ("mfrac", "msup") and not el_ctx.vis.is_hidden:
        _render_math_node(tag, node, buf, el_ctx, _render_element)
    elif tag == "a" and el_ctx.include_md_links and not el_ctx.vis.is_hidden:
        _render_md_anchor(node, attrs, buf, el_ctx)
    elif tag == "table" and el_ctx.in_table_cell:
        _render_nested_table_inline(node, buf, el_ctx, _render_cell_text)
    elif tag == "tr" and not el_ctx.in_table_cell:
        _render_table_row(node, buf, el_ctx)
    else:
        _push_standard_element(
            node, (tag, attrs.get("continuedat")), buf, el_ctx, stack
        )


def _step_cont_frame(
    cid: str,
    buf: _LineBuf,
    ctx: _RenderContext,
    stack: list[_RenderStackItem],
) -> None:
    if cid not in ctx.scan.cont_map or cid in ctx.emitted_conts:
        return
    ctx.emitted_conts.add(cid)
    cont_node = ctx.scan.cont_map[cid]
    _buf_append_text(buf, " ")
    _buf_append_text(buf, cont_node.text)
    if next_cid := _attrs_dict(cont_node).get("continuedat"):
        stack.append(("cont", next_cid, ctx))
    stack.extend(("enter", c_child, ctx) for c_child in reversed(list(cont_node)))


def _render_element(
    node: lxml_html.HtmlElement, buf: _LineBuf, ctx: _RenderContext
) -> None:
    stack: list[_RenderStackItem] = [("enter", node, ctx)]
    while stack:
        item = stack.pop()
        if item[0] == "enter":
            _enter_render_node(item[1], buf, item[2], stack)
        elif item[0] == "tail":
            _append_visible_tail(buf, item[1], item[2])
        elif item[0] == "break":
            if item[2]:
                _buf_break_line(buf)
            else:
                _buf_append_text(buf, " ")
        else:
            _step_cont_frame(item[1], buf, item[2], stack)


def _closest_ancestor(
    node: lxml_html.HtmlElement, tag_names: tuple[str, ...]
) -> lxml_html.HtmlElement | None:
    return next(
        (a for a in node.iterancestors() if _local_tag(a.tag) in tag_names), None
    )


def _parse_span(raw: str | None, limit: int) -> int:
    if not raw:
        return 1
    try:
        val = int(raw.strip())
    except ValueError:
        return 1
    return min(max(val, 1), limit)


def _consume_rowspan_slots(
    row_cells: list[str], pending: dict[int, int], col: int
) -> int:
    while col in pending and len(row_cells) < _MAX_TABLE_COLS:
        row_cells.append("")
        rem = pending[col] - 1
        if rem > 0:
            pending[col] = rem
        else:
            del pending[col]
        col += 1
    return col


def _extract_table_row_cells(
    tr: lxml_html.HtmlElement, cell_ctx: _RenderContext, pending: dict[int, int]
) -> list[str]:
    row_cells: list[str] = []
    col = 0
    for c in tr:
        if _local_tag(c.tag) not in ("td", "th"):
            continue
        col = _consume_rowspan_slots(row_cells, pending, col)
        remain = _MAX_TABLE_COLS - len(row_cells)
        if remain <= 0:
            break
        cs = min(_parse_span(c.attrib.get("colspan"), _MAX_COLSPAN), remain)
        rs = _parse_span(c.attrib.get("rowspan"), _MAX_ROWSPAN)
        row_cells.append(_render_cell_text(c, cell_ctx))
        if cs > 1:
            row_cells.extend([""] * (cs - 1))
        if rs > 1:
            for dc in range(cs):
                pending[col + dc] = max(pending.get(col + dc, 0), rs - 1)
        col += cs
    for pcol in [k for k in sorted(pending) if k >= col]:
        rem = pending[pcol] - 1
        if rem > 0:
            pending[pcol] = rem
        else:
            del pending[pcol]
    return row_cells


def _extract_tables(
    root: lxml_html.HtmlElement, scan: _ScanState
) -> tuple[tuple[tuple[str, ...], ...], ...]:
    tables: list[tuple[tuple[str, ...], ...]] = []
    for tbl in _find_matching(root, lambda n: _local_tag(n.tag) == "table"):
        tbl_hard_hidden, _ = _node_visibility(tbl, scan)
        if tbl_hard_hidden:
            continue
        raw_rows: list[list[str]] = []
        pending: dict[int, int] = {}
        for tr in _find_matching(tbl, lambda n: _local_tag(n.tag) == "tr"):
            if _closest_ancestor(tr, ("table",)) is not tbl:
                continue
            hard_hidden, tr_vis = _node_visibility(tr, scan)
            if hard_hidden:
                continue
            cell_ctx = _RenderContext(
                scan=scan, in_table_cell=True, record_gaps=False, vis=tr_vis
            )
            row_cells = _extract_table_row_cells(tr, cell_ctx, pending)
            if any(row_cells):
                raw_rows.append(row_cells)
        if raw_rows:
            max_w = max(len(r) for r in raw_rows)
            tables.append(tuple(tuple(r + [""] * (max_w - len(r))) for r in raw_rows))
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
    top_tag = _local_tag(top.tag)
    top_role = _attrs_dict(top).get("role", "").lower()
    if top_tag == "main" or top_role == "main":
        inner_articles = [
            el
            for el in visible
            if el is not top
            and _is_article(el)
            and any(a is top for a in el.iterancestors())
            and not any(_is_article(a) for a in el.iterancestors())
        ]
        inner_articles.sort(key=lambda el: lengths[el], reverse=True)
        if inner_articles:
            art = inner_articles[0]
            if (
                lengths[art] >= 300
                and lengths[art] * 2 >= lengths[top]
                and not any(
                    el is not art
                    and (lengths[el] >= 100 or lengths[el] * 10 >= lengths[art])
                    for el in inner_articles
                )
                and (
                    any(
                        isinstance(d.tag, str) and _local_tag(d.tag) == "h1"
                        for d in art.iter()
                    )
                    or not any(
                        isinstance(d.tag, str)
                        and _local_tag(d.tag) == "h1"
                        and not any(_is_article(a) for a in d.iterancestors())
                        for d in top.iter()
                    )
                )
            ):
                return art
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


_ALL_MD_BLOCK_TAGS: frozenset[str] = (
    frozenset(_HEADING_LEVELS)
    | _MD_LEAF_BLOCKS
    | _MD_CONTAINER_BLOCKS
    | frozenset({"li", "pre", "table", "template"})
)


def _is_md_block_tag(tag: str) -> bool:
    return tag in _ALL_MD_BLOCK_TAGS


def _mark_ancestors(
    el: lxml_html.HtmlElement, block_nodes: set[lxml_html.HtmlElement]
) -> None:
    cur: lxml_html.HtmlElement | None = el
    while cur is not None and cur not in block_nodes:
        block_nodes.add(cur)
        cur = cur.getparent()


def _mark_continued_ancestors(
    root: lxml_html.HtmlElement,
    block_nodes: set[lxml_html.HtmlElement],
    seen_cids: set[str],
) -> None:
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        cid = el.attrib.get("continuedAt") or el.attrib.get("continuedat")
        if cid and cid in seen_cids:
            _mark_ancestors(el, block_nodes)


def _mark_cont_block_nodes(
    root: lxml_html.HtmlElement,
    scan: _ScanState,
    block_nodes: set[lxml_html.HtmlElement],
) -> None:
    rev_cont: dict[str, list[str]] = {}
    queue: list[str] = []
    for cid, cont_el in scan.cont_map.items():
        if cont_el in block_nodes or _has_block_descendant(cont_el):
            _mark_ancestors(cont_el, block_nodes)
            queue.append(cid)
        next_cid = _attrs_dict(cont_el).get("continuedat")
        if next_cid:
            rev_cont.setdefault(next_cid, []).append(cid)
    seen_cids = set(queue)
    while queue:
        cur_cid = queue.pop()
        for prev_cid in rev_cont.get(cur_cid, ()):
            if prev_cid not in seen_cids:
                seen_cids.add(prev_cid)
                _mark_ancestors(scan.cont_map[prev_cid], block_nodes)
                queue.append(prev_cid)
    if seen_cids:
        _mark_continued_ancestors(root, block_nodes, seen_cids)


def _compute_md_block_nodes(
    root: lxml_html.HtmlElement, scan: _ScanState
) -> set[lxml_html.HtmlElement]:
    block_nodes: set[lxml_html.HtmlElement] = set()
    for el in root.iter():
        tag = el.tag
        if isinstance(tag, str) and _local_tag(tag) in _ALL_MD_BLOCK_TAGS:
            _mark_ancestors(el, block_nodes)
    if scan.cont_map:
        _mark_cont_block_nodes(root, scan, block_nodes)
    return block_nodes


def _has_block_descendant(node: lxml_html.HtmlElement) -> bool:
    for cur in node.iter():
        if cur is node or not isinstance(cur.tag, str):
            continue
        if _local_tag(cur.tag) in _ALL_MD_BLOCK_TAGS:
            return True
    return False


def _is_md_block_node(node: lxml_html.HtmlElement, ctx: _RenderContext) -> bool:
    tag = _local_tag(node.tag)
    if tag == "#comment":
        return False
    if ctx.md_block_nodes is not None:
        return node in ctx.md_block_nodes
    return _is_md_block_tag(tag)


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
    if not ctx.vis.is_hidden:
        _buf_append_text(buf, node.text)
    for child in node:
        _render_element(child, buf, ctx)
    if not ctx.vis.is_hidden:
        _append_continuations(_attrs_dict(node).get("continuedat"), buf, ctx)
    _buf_break_line(buf)
    return " ".join(seg for seg, synth in buf.segments if not synth)


_MdStackItem: TypeAlias = (
    tuple[Literal["node"], lxml_html.HtmlElement, _RenderContext]
    | tuple[Literal["container"], lxml_html.HtmlElement, _RenderContext]
    | tuple[Literal["inline"], lxml_html.HtmlElement, _RenderContext]
    | tuple[Literal["tail"], lxml_html.HtmlElement, _RenderContext]
    | tuple[Literal["flush"],]
    | tuple[Literal["li_prefix"], int]
    | tuple[Literal["md_cont"], str, _RenderContext]
)


def _push_md_container(
    node: lxml_html.HtmlElement,
    lines: list[str],
    inline_buf: _LineBuf,
    ctx: _RenderContext,
    stack: list[_MdStackItem],
) -> None:
    cont_id = _attrs_dict(node).get("continuedat")
    cont_is_block = (
        bool(cont_id)
        and cont_id in ctx.scan.cont_map
        and ctx.md_block_nodes is not None
        and ctx.scan.cont_map[cont_id] in ctx.md_block_nodes
    )
    if not any(_is_md_block_node(c, ctx) for c in node) and not cont_is_block:
        if txt := _render_leaf_md(node, ctx):
            lines.append(txt)
        return
    if not ctx.vis.is_hidden:
        _buf_append_text(inline_buf, node.text)
    if cont_id and not ctx.vis.is_hidden:
        stack.append(("md_cont", cont_id, replace(ctx, inside_cont=True)))
    stack.append(("flush",))
    for child in reversed(list(node)):
        if _is_md_block_node(child, ctx):
            stack.append(("tail", child, ctx))
            stack.append(("node", child, ctx))
            stack.append(("flush",))
        else:
            stack.append(("inline", child, ctx))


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


def _append_pre_visible(
    parts: list[str], text: str | None, ctx: _RenderContext
) -> None:
    if text and not ctx.vis.is_hidden:
        cleaned = _clean_html_glyphs(text)
        if cleaned:
            parts.append(cleaned)


def _walk_pre_child(
    el: lxml_html.HtmlElement, parts: list[str], ctx: _RenderContext
) -> bool:
    tag = _local_tag(el.tag)
    attrs = _attrs_dict(el)
    hard_hidden, _ = _eval_visibility(attrs, ctx.scan, ctx.vis)
    if (
        hard_hidden
        or tag in _VOID_SKIP_TAGS
        or tag in ("iframe", "button")
        or el in ctx.scan.ix_hidden_nodes
    ):
        _append_pre_visible(parts, el.tail, ctx)
        return True
    if tag == "template":
        if _is_open_template(attrs):
            _append_pre_visible(parts, el.text, ctx)
            for ch in el:
                _walk_pre_node(ch, parts, ctx, is_root=False)
        _append_pre_visible(parts, el.tail, ctx)
        return True
    if "__cf_email__" in attrs.get("class", "") or "data-cfemail" in attrs:
        if _cfemail_in_boilerplate(el) and (
            dec := _decode_cfemail_hex(attrs.get("data-cfemail", ""))
        ):
            _append_pre_visible(parts, dec, ctx)
        _append_pre_visible(parts, el.tail, ctx)
        return True
    if tag == "br":
        _append_pre_visible(parts, "\n" + (el.tail or ""), ctx)
        return True
    return False


def _walk_pre_node(
    root_el: lxml_html.HtmlElement,
    parts: list[str],
    root_ctx: _RenderContext,
    *,
    is_root: bool = True,
) -> None:
    stack: list[tuple[bool, lxml_html.HtmlElement, _RenderContext, bool]] = [
        (True, root_el, root_ctx, is_root)
    ]
    while stack:
        entering, el, ctx, is_root = stack.pop()
        if not entering:
            if not is_root:
                _append_pre_visible(parts, el.tail, ctx)
            continue
        if _local_tag(el.tag) == "#comment":
            if not is_root:
                _append_pre_visible(parts, el.tail, ctx)
            continue
        if not is_root and _walk_pre_child(el, parts, ctx):
            continue
        _, next_vis = _eval_visibility(_attrs_dict(el), ctx.scan, ctx.vis)
        el_ctx = replace(ctx, vis=next_vis) if next_vis != ctx.vis else ctx
        _append_pre_visible(parts, el.text, el_ctx)
        stack.append((False, el, ctx, is_root))
        stack.extend((True, ch, el_ctx, False) for ch in reversed(list(el)))


def _append_md_pre(
    node: lxml_html.HtmlElement, lines: list[str], ctx: _RenderContext
) -> None:
    parts: list[str] = []
    _walk_pre_node(node, parts, ctx)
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


def _append_md_leaf(
    node: lxml_html.HtmlElement, tag: str, lines: list[str], ctx: _RenderContext
) -> None:
    if txt := _render_leaf_md(node, ctx):
        level = _HEADING_LEVELS.get(tag)
        prefix = "#" * level + " " if level else ("> " if tag == "blockquote" else "")
        lines.append(f"{prefix}{txt}")


def _dispatch_md_tag(
    node: lxml_html.HtmlElement,
    tag_and_attrs: tuple[str, dict[str, str]],
    lines: list[str],
    child_ctx: _RenderContext,
    stack: list[_MdStackItem],
) -> None:
    tag, attrs = tag_and_attrs
    if tag == "template":
        if _is_open_template(attrs):
            stack.extend(("node", child, child_ctx) for child in reversed(list(node)))
    elif tag == "table":
        _append_md_table(node, lines, child_ctx.scan)
    elif tag == "pre":
        _append_md_pre(node, lines, child_ctx)
    elif tag == "li":
        if any(
            isinstance(d.tag, str) and _local_tag(d.tag) == "pre" for d in node.iter()
        ):
            stack.append(("li_prefix", len(lines)))
            stack.append(("container", node, child_ctx))
        elif txt := _render_leaf_md(node, child_ctx):
            lines.append(f"- {txt}")
    elif tag in _HEADING_LEVELS or tag in _MD_LEAF_BLOCKS:
        _append_md_leaf(node, tag, lines, child_ctx)
    else:
        stack.append(("container", node, child_ctx))


def _dispatch_md_node(
    node: lxml_html.HtmlElement,
    lines: list[str],
    ctx: _RenderContext,
    stack: list[_MdStackItem],
) -> None:
    tag = _local_tag(node.tag)
    if tag == "#comment":
        return
    attrs = _attrs_dict(node)
    if _should_skip_element(node, tag, attrs, ctx):
        return
    if _is_duplicate_continuation(tag, attrs, ctx):
        return
    hard_hidden, next_vis = _eval_visibility(attrs, ctx.scan, ctx.vis)
    if hard_hidden:
        return
    child_ctx = replace(
        ctx,
        vis=next_vis,
        in_protected=ctx.in_protected or tag == "table" or tag in _HEADING_LEVELS,
    )
    _dispatch_md_tag(node, (tag, attrs), lines, child_ctx, stack)


def _step_md_cont(cid: str, ctx: _RenderContext, stack: list[_MdStackItem]) -> None:
    if cid not in ctx.scan.cont_map or cid in ctx.emitted_conts:
        return
    ctx.emitted_conts.add(cid)
    cont_node = ctx.scan.cont_map[cid]
    if next_cid := _attrs_dict(cont_node).get("continuedat"):
        stack.append(("md_cont", next_cid, ctx))
    hard_hidden, next_vis = _eval_visibility(_attrs_dict(cont_node), ctx.scan, ctx.vis)
    if not hard_hidden:
        node_ctx = replace(ctx, vis=next_vis) if next_vis != ctx.vis else ctx
        stack.append(("container", cont_node, node_ctx))


def _format_markdown(
    root: lxml_html.HtmlElement,
    scan: _ScanState,
    *,
    in_article_only: bool = False,
    md_block_nodes: set[lxml_html.HtmlElement] | None = None,
) -> str:
    lines: list[str] = []
    inline_buf = _LineBuf()
    ctx = _RenderContext(
        scan=scan,
        in_article_only=in_article_only,
        record_gaps=False,
        include_md_links=True,
        md_block_nodes=(
            md_block_nodes
            if md_block_nodes is not None
            else _compute_md_block_nodes(root, scan)
        ),
    )
    stack: list[_MdStackItem] = [("node", root, ctx)]
    while stack:
        item = stack.pop()
        if item[0] == "node":
            _dispatch_md_node(item[1], lines, item[2], stack)
        elif item[0] == "container":
            _push_md_container(item[1], lines, inline_buf, item[2], stack)
        elif item[0] == "inline":
            _render_element(item[1], inline_buf, item[2])
        elif item[0] == "tail":
            _append_visible_tail(inline_buf, item[1], item[2])
        elif item[0] == "flush":
            _flush_inline_buf(inline_buf, lines)
        elif item[0] == "li_prefix":
            before = item[1]
            if len(lines) > before and not lines[before].startswith(
                ("```", "- ", "#", "| ")
            ):
                lines[before] = f"- {lines[before]}"
        else:
            _step_md_cont(item[1], item[2], stack)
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
    if "just a moment" in (title or "").lower() and (
        len(plain_low) < 500 or any(cue in plain_low for cue in _CF_CHALLENGE_CUES)
    ):
        return True
    return (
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
    if (binary_err := check_binary_target(raw)) is not None:
        return HtmlFailure(binary_err[0], binary_err[1])
    raw = strip_inline_base64_bytes(raw)
    decoded = decode_html_bytes(raw, opts.advisory_charset, declared_hint)
    if len(decoded) == 2:
        return HtmlFailure(decoded[0], decoded[1])
    text, resolved_encoding, enc_notices = decoded
    if resolved_encoding in ("utf-16", "utf-32") or "nul_bytes_stripped" in enc_notices:
        text = strip_inline_base64_str(text)
    prepared = prepare_html_source(text)
    if isinstance(prepared, tuple):
        return HtmlFailure(prepared[0], prepared[1])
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

    md_block_nodes = (
        _compute_md_block_nodes(root, scan) if opts.include_markdown else None
    )
    markdown = (
        _format_markdown(root, scan, md_block_nodes=md_block_nodes)
        if opts.include_markdown
        else None
    )
    primary_article_markdown = (
        _format_markdown(
            art_root, scan, in_article_only=True, md_block_nodes=md_block_nodes
        )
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
