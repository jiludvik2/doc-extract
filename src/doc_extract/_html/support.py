"""Private target validation, strict encoding, and CSS hiding helpers for ``doc_extract.html``."""

from __future__ import annotations

import codecs
import functools
import re
from dataclasses import dataclass, field
from typing import Literal, TypeAlias

HtmlDecodeErrorCode: TypeAlias = Literal[
    "typed_target_mismatch", "corrupt_or_empty_document", "invalid_encoding"
]

_XHTML_NS = "http://www.w3.org/1999/xhtml"
_PDF_HEADER_RE = re.compile(rb"%PDF-[12]\.\d(?:[ \t]*(?:\r\n|\r|\n)|\Z)")
_PDF_PROSE_PREFIX_BYTES = frozenset(b" \t\"'>(:")
_BINARY_MAGICS = (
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
_PROLOG_LEAD_RE = re.compile(r"^\ufeff?\s*(?:<!--.*?-->\s*|<\?.*?\?>\s*)*", re.S)
_DOCTYPE_RE = re.compile(r"^<!doctype\b[^>\[]*(?:\[[^\]]*\][^>]*)?>", re.I | re.S)
_HTML_DOCTYPE_RE = re.compile(r"^<!doctype\s+html(?:\s|>)", re.I)
_ROOT_OPEN_TAG_RE = re.compile(r"^<([A-Za-z_][\w:.-]*)([^>]*)>", re.S)
_B64_MARKER_BYTES_RE = re.compile(rb";base64,", re.I)
_DATA_SCHEME_TAIL_BYTES_RE = re.compile(
    rb"data:[a-zA-Z0-9/+.-]+(?:;[a-zA-Z0-9=._-]+)*$", re.I
)
_B64_QUOTED_PAYLOAD_BYTES_RE = re.compile(
    rb"[\r\n]*[A-Za-z0-9+/=][A-Za-z0-9+/=\r\n]{63,}"
)
_B64_PLAIN_PAYLOAD_BYTES_RE = re.compile(rb"[A-Za-z0-9+/=]{64,}")
_SRCSET_PROBE_BYTES_RE = re.compile(rb"srcset", re.I)
_SRCSET_ATTR_BYTES_RE = re.compile(rb"\bsrcset\s*=\s*(?:\"[^\"]*\"|'[^']*')", re.I)
_SRCSET_DATA_BYTES_RE = re.compile(
    rb"(\bdata:[a-zA-Z0-9/+.-]+(?:;[a-zA-Z0-9=._-]+)*;base64,)[\r\n]*[A-Za-z0-9+/=][A-Za-z0-9+/=\r\n]{63,}",
    re.I,
)
_ASCII_WS_BYTES = frozenset(b" \t\r\n\f\v")
_ASCII_WORD_BYTES = frozenset(
    b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-"
)
_QUOTE_ENTITIES_BYTES = (
    b"&quot;",
    b"&apos;",
    b"&#34;",
    b"&#39;",
    b"&#x22;",
    b"&#x27;",
)
_B64_ATTR_NAMES_BYTES = (b"xlink:href", b"href", b"srcset", b"src", b"poster", b"data")

_B64_MARKER_STR_RE = re.compile(r";base64,", re.I)
_DATA_SCHEME_TAIL_STR_RE = re.compile(
    r"data:[a-zA-Z0-9/+.-]+(?:;[a-zA-Z0-9=._-]+)*$", re.I
)
_B64_QUOTED_PAYLOAD_STR_RE = re.compile(r"[\r\n]*[A-Za-z0-9+/=][A-Za-z0-9+/=\r\n]{63,}")
_B64_PLAIN_PAYLOAD_STR_RE = re.compile(r"[A-Za-z0-9+/=]{64,}")
_SRCSET_PROBE_STR_RE = re.compile(r"srcset", re.I)
_SRCSET_ATTR_STR_RE = re.compile(r"\bsrcset\s*=\s*(?:\"[^\"]*\"|'[^']*')", re.I)
_SRCSET_DATA_STR_RE = re.compile(
    r"(\bdata:[a-zA-Z0-9/+.-]+(?:;[a-zA-Z0-9=._-]+)*;base64,)[\r\n]*[A-Za-z0-9+/=][A-Za-z0-9+/=\r\n]{63,}",
    re.I,
)
_ASCII_WS_STR = frozenset(" \t\r\n\f\v")
_ASCII_WORD_STR = frozenset(
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-"
)
_QUOTE_ENTITIES_STR = ("&quot;", "&apos;", "&#34;", "&#39;", "&#x22;", "&#x27;")
_B64_ATTR_NAMES_STR = ("xlink:href", "href", "srcset", "src", "poster", "data")

_CSS_COMMENT_RE = re.compile(r"/\*[^*]*(?:\*(?!/)[^*]*)*\*/")
_IMPORTANT_RE = re.compile(r"\s*!important\s*$", re.IGNORECASE)
_SIMPLE_CLASS_RE = re.compile(r"^\.([A-Za-z_-][\w-]*)$")
_SIMPLE_ID_RE = re.compile(r"^#([A-Za-z_-][\w-]*)$")
_ZERO_DIM_RE = re.compile(r"^(?:0+(?:\.0+)?)(?:px|em|rem|pt|%|vh|vw|ch|ex)?$")
_NUM_PX_RE = re.compile(r"^(-?\d+(?:\.\d+)?)(?:px|em|rem|pt)?$")
_CLIP_RECT_ZERO_RE = re.compile(
    r"^rect\(\s*0(?:px)?\s*[,\s]\s*0(?:px)?\s*[,\s]\s*0(?:px)?\s*[,\s]\s*0(?:px)?\s*\)$"
)
_CLIP_INSET_HIDE_RE = re.compile(r"^inset\(\s*(?:5[0-9]|[6-9]\d|100)%")
_RGBA_ALPHA_ZERO_RE = re.compile(r"^(?:rgba|hsla)\([^)]*[,/]\s*0+(?:\.0+)?%?\s*\)$")
_SCALE_ZERO_RE = re.compile(
    r"\bscale(?:[xy]|3d)?\(\s*(?:0+(?:\.0+)?(?:\s*,[^)]*)?|[^,)]*,\s*0+(?:\.0+)?(?:\s*,[^)]*)?)\s*\)"
)
_TRANSLATE_ANIM_RE = re.compile(r"\btranslate(?:[xyz]|3d)?\(", re.IGNORECASE)
_BRACE_OR_QUOTE_RE = re.compile(r"""[{}"']""")
_AT_END_RE = re.compile(r"""[;{"']""")


@dataclass(slots=True)
class StylesheetHideRules:
    """Top-level unconditional stylesheet hiding rules indexed by class and ID."""

    display_none_classes: set[str] = field(default_factory=set)
    display_none_ids: set[str] = field(default_factory=set)
    vis_hidden_classes: set[str] = field(default_factory=set)
    vis_hidden_ids: set[str] = field(default_factory=set)

    @property
    def has_any(self) -> bool:
        return bool(
            self.display_none_classes
            or self.display_none_ids
            or self.vis_hidden_classes
            or self.vis_hidden_ids
        )


@dataclass(frozen=True, slots=True)
class InheritedVisibility:
    """Inheritable CSS hiding flags overridable by descendant declarations."""

    vis_hidden: bool = False
    font_zero: bool = False
    color_transparent: bool = False

    @property
    def is_hidden(self) -> bool:
        return self.vis_hidden or self.font_zero or self.color_transparent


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


def check_binary_target(raw: bytes) -> tuple[HtmlDecodeErrorCode, str] | None:
    """Reject empty or non-HTML binary/archive payloads before HTML decoding."""
    if not raw or not raw.strip():
        return ("corrupt_or_empty_document", "Empty HTML payload")
    if _has_pdf_header(raw):
        return ("typed_target_mismatch", "PDF payload rejected by HTML extractor")
    if any(raw.startswith(m) for m in _BINARY_MAGICS):
        return (
            "typed_target_mismatch",
            "Binary or archive payload rejected by HTML extractor",
        )
    if len(raw) >= 265 and raw[257:263] in (b"ustar\x00", b"ustar "):
        return (
            "typed_target_mismatch",
            "TAR archive payload rejected by HTML extractor",
        )
    return None


def _advisory_charset(
    advisory_charset: str | None, declared_hint: str | None
) -> str | None:
    if advisory_charset and advisory_charset.strip():
        return advisory_charset.strip()
    match = _HINT_CHARSET_RE.search(declared_hint) if declared_hint else None
    return match.group(1) if match else None


def _extract_meta_charset(raw_head: bytes) -> str | None:
    for pattern in (_META_CHARSET_RE, _HTTP_EQUIV_CHARSET_RE, _XML_ENCODING_RE):
        if match := pattern.search(raw_head):
            return match.group(1).decode("ascii", errors="ignore").strip()
    return None


def _has_multibyte_nul_interleaving(sample: bytes) -> bool:
    return len(sample) >= 4 and sample.count(0) * 5 > len(sample)


def _norm_charset_name(charset: str) -> str:
    try:
        norm = codecs.lookup(charset).name
    except LookupError:
        return charset.lower()
    return "cp1252" if norm == "iso8859-1" else norm


def _try_strict_decode(raw: bytes, encoding: str) -> tuple[str, str] | None:
    try:
        norm = codecs.lookup(encoding).name
    except LookupError:
        return None
    if norm == "iso8859-1":
        try:
            cp_text = raw.decode("cp1252", errors="strict")
        except UnicodeDecodeError:
            pass
        else:
            return None if "\x00" in cp_text else (cp_text, "cp1252")
    try:
        text = raw.decode(norm, errors="strict")
    except UnicodeDecodeError:
        return None
    if "\x00" in text and norm != "utf-8":
        return None
    return text, norm


def _detect_bom_encoding(raw: bytes) -> tuple[str, str] | None:
    return next(((d, n) for p, d, n in _BOMS if raw.startswith(p)), None)


def _strip_sparse_nuls(
    text: str, norm_enc: str, notices: list[str]
) -> tuple[str, str, list[str]]:
    if "\x00" not in text:
        return text, norm_enc, notices
    if "nul_bytes_stripped" not in notices:
        notices = [*notices, "nul_bytes_stripped"]
    return text.replace("\x00", ""), norm_enc, notices


def _decode_bom_bytes(
    raw: bytes, dec_name: str, norm_name: str, *, advisory: str | None
) -> tuple[str, str, list[str]] | tuple[HtmlDecodeErrorCode, str]:
    try:
        text = raw.decode(dec_name, errors="strict")
    except UnicodeDecodeError:
        return ("invalid_encoding", "Corrupt BOM-marked HTML encoding")
    override = advisory is not None and _norm_charset_name(advisory) != norm_name
    notices = ["encoding_override"] if override else []
    if "\x00" in text:
        if (
            norm_name == "utf-8"
            and not _has_multibyte_nul_interleaving(raw[:4096])
            and not _has_multibyte_nul_interleaving(raw)
        ):
            return _strip_sparse_nuls(text, norm_name, notices)
        return ("invalid_encoding", "Embedded NUL byte in decoded HTML")
    return text, norm_name, notices


def _decode_with_fallback(
    raw: bytes, meta_charset: str | None
) -> tuple[str, str, list[str]] | tuple[HtmlDecodeErrorCode, str]:
    if meta_charset and (res_meta := _try_strict_decode(raw, meta_charset)):
        return res_meta[0], res_meta[1], []
    if utf8_res := _try_strict_decode(raw, "utf-8"):
        differs = bool(meta_charset and _norm_charset_name(meta_charset) != "utf-8")
        return utf8_res[0], "utf-8", (["encoding_override"] if differs else [])
    if cp_res := _try_strict_decode(raw, "cp1252"):
        return cp_res[0], "cp1252", ["single_byte_fallback"]
    return (
        "invalid_encoding",
        "HTML payload could not be strictly decoded without replacement characters",
    )


def decode_html_bytes(
    raw: bytes, advisory_charset: str | None, declared_hint: str | None
) -> tuple[str, str, list[str]] | tuple[HtmlDecodeErrorCode, str]:
    """Decode HTML bytes strictly following WHATWG iso-8859-1 -> cp1252 semantics."""
    advisory = _advisory_charset(advisory_charset, declared_hint)
    meta_charset = _extract_meta_charset(raw[:8192])
    if bom := _detect_bom_encoding(raw):
        return _decode_bom_bytes(raw, bom[0], bom[1], advisory=advisory)
    if _has_multibyte_nul_interleaving(raw[:4096]) or _has_multibyte_nul_interleaving(
        raw
    ):
        return (
            "invalid_encoding",
            "Rejected un-BOMed UTF-16/UTF-32 null-byte interleaving pattern",
        )
    if advisory is not None and (res_adv := _try_strict_decode(raw, advisory)):
        differs = bool(meta_charset and _norm_charset_name(meta_charset) != res_adv[1])
        return _strip_sparse_nuls(
            res_adv[0], res_adv[1], (["encoding_override"] if differs else [])
        )
    decoded = _decode_with_fallback(raw, meta_charset)
    if len(decoded) == 2:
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


def _skip_ws_back_bytes(raw: bytes, pos: int, floor: int) -> int:
    while pos > floor and raw[pos - 1] in _ASCII_WS_BYTES:
        pos -= 1
    return pos


def _consume_quote_back_bytes(raw: bytes, pos: int, floor: int) -> tuple[int, bool]:
    if pos > floor and raw[pos - 1] in (34, 39):
        return pos - 1, True
    tail = raw[max(floor, pos - 6) : pos].lower()
    for ent in _QUOTE_ENTITIES_BYTES:
        if tail.endswith(ent):
            return pos - len(ent), True
    return pos, False


def _b64_anchor_mode_bytes(
    raw: bytes, scheme_start: int, floor: int
) -> Literal["none", "quoted", "unquoted"]:
    pos, quoted = _consume_quote_back_bytes(
        raw, _skip_ws_back_bytes(raw, scheme_start, floor), floor
    )
    pos = _skip_ws_back_bytes(raw, pos, floor)
    if (
        pos - floor >= 4
        and raw[pos - 4 : pos].lower() == b"url("
        and (pos - 4 <= floor or raw[pos - 5] not in _ASCII_WORD_BYTES)
    ):
        return "quoted"
    if pos <= floor or raw[pos - 1] != 61:
        return "none"
    pos = _skip_ws_back_bytes(raw, pos - 1, floor)
    attr_tail = raw[max(floor, pos - 12) : pos].lower()
    for name in _B64_ATTR_NAMES_BYTES:
        pre_idx = pos - len(name) - 1
        if attr_tail.endswith(name) and (
            pre_idx < floor
            or (raw[pre_idx] not in _ASCII_WORD_BYTES and raw[pre_idx] != 58)
        ):
            return "quoted" if quoted else "unquoted"
    return "none"


def _skip_ws_back_str(text: str, pos: int, floor: int) -> int:
    while pos > floor and text[pos - 1] in _ASCII_WS_STR:
        pos -= 1
    return pos


def _consume_quote_back_str(text: str, pos: int, floor: int) -> tuple[int, bool]:
    if pos > floor and text[pos - 1] in ('"', "'"):
        return pos - 1, True
    tail = text[max(floor, pos - 6) : pos].lower()
    for ent in _QUOTE_ENTITIES_STR:
        if tail.endswith(ent):
            return pos - len(ent), True
    return pos, False


def _b64_anchor_mode_str(
    text: str, scheme_start: int, floor: int
) -> Literal["none", "quoted", "unquoted"]:
    pos, quoted = _consume_quote_back_str(
        text, _skip_ws_back_str(text, scheme_start, floor), floor
    )
    pos = _skip_ws_back_str(text, pos, floor)
    if (
        pos - floor >= 4
        and text[pos - 4 : pos].lower() == "url("
        and (pos - 4 <= floor or text[pos - 5] not in _ASCII_WORD_STR)
    ):
        return "quoted"
    if pos <= floor or text[pos - 1] != "=":
        return "none"
    pos = _skip_ws_back_str(text, pos - 1, floor)
    attr_tail = text[max(floor, pos - 12) : pos].lower()
    for name in _B64_ATTR_NAMES_STR:
        pre_idx = pos - len(name) - 1
        if attr_tail.endswith(name) and (
            pre_idx < floor
            or (text[pre_idx] not in _ASCII_WORD_STR and text[pre_idx] != ":")
        ):
            return "quoted" if quoted else "unquoted"
    return "none"


def strip_inline_base64_bytes(raw: bytes) -> bytes:
    """Strip inline Base64 data URIs before decoding/parsing to avoid libxml2 node limits."""
    if (
        raw.startswith((b"\xff\xfe", b"\xfe\xff", b"\x00\x00\xfe\xff"))
        or _B64_MARKER_BYTES_RE.search(raw) is None
    ):
        return raw
    if _SRCSET_PROBE_BYTES_RE.search(raw) is not None:
        raw = _SRCSET_ATTR_BYTES_RE.sub(
            lambda m: _SRCSET_DATA_BYTES_RE.sub(rb"\1", m.group(0)), raw
        )
    chunks: list[bytes] = []
    last_end = 0
    scan_floor = 0
    for m in _B64_MARKER_BYTES_RE.finditer(raw):
        start = m.start()
        if start < last_end:
            continue
        win_start = max(scan_floor, start - 128)
        scheme_m = _DATA_SCHEME_TAIL_BYTES_RE.search(raw[win_start:start])
        if scheme_m is not None:
            mode = _b64_anchor_mode_bytes(raw, win_start + scheme_m.start(), scan_floor)
            if mode != "none":
                payload_re = (
                    _B64_QUOTED_PAYLOAD_BYTES_RE
                    if mode == "quoted"
                    else _B64_PLAIN_PAYLOAD_BYTES_RE
                )
                pm = payload_re.match(raw, m.end())
                if pm is not None:
                    chunks.append(raw[last_end : m.end()])
                    last_end = pm.end()
                    scan_floor = pm.end()
                    continue
        scan_floor = m.end()
    if not chunks:
        return raw
    chunks.append(raw[last_end:])
    return b"".join(chunks)


def strip_inline_base64_str(text: str) -> str:
    if _B64_MARKER_STR_RE.search(text) is None:
        return text
    if _SRCSET_PROBE_STR_RE.search(text) is not None:
        text = _SRCSET_ATTR_STR_RE.sub(
            lambda m: _SRCSET_DATA_STR_RE.sub(r"\1", m.group(0)), text
        )
    chunks: list[str] = []
    last_end = 0
    scan_floor = 0
    for m in _B64_MARKER_STR_RE.finditer(text):
        start = m.start()
        if start < last_end:
            continue
        win_start = max(scan_floor, start - 128)
        scheme_m = _DATA_SCHEME_TAIL_STR_RE.search(text[win_start:start])
        if scheme_m is not None:
            mode = _b64_anchor_mode_str(text, win_start + scheme_m.start(), scan_floor)
            if mode != "none":
                payload_re = (
                    _B64_QUOTED_PAYLOAD_STR_RE
                    if mode == "quoted"
                    else _B64_PLAIN_PAYLOAD_STR_RE
                )
                pm = payload_re.match(text, m.end())
                if pm is not None:
                    chunks.append(text[last_end : m.end()])
                    last_end = pm.end()
                    scan_floor = pm.end()
                    continue
        scan_floor = m.end()
    if not chunks:
        return text
    chunks.append(text[last_end:])
    return "".join(chunks)


def prepare_html_source(text: str) -> str | tuple[HtmlDecodeErrorCode, str]:
    """Strip XML prolog when XHTML and reject standalone non-HTML XML payloads."""
    stripped = text.lstrip("\ufeff \t\r\n")
    if not stripped:
        return ("corrupt_or_empty_document", "Empty decoded HTML payload")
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
            return (
                "typed_target_mismatch",
                "Standalone non-HTML XML payload rejected by HTML extractor",
            )
    return body


def strip_css_comments(css: str) -> str:
    """Remove CSS block comments (including an unclosed trailing comment)."""
    cleaned = _CSS_COMMENT_RE.sub("", css)
    if "/*" in cleaned:
        cleaned = cleaned.split("/*", 1)[0]
    return cleaned


def _split_declarations(style: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    quote: str | None = None
    paren_depth = 0
    for ch in style:
        if quote is not None:
            buf.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
            buf.append(ch)
        elif ch == "(":
            paren_depth += 1
            buf.append(ch)
        elif ch == ")" and paren_depth > 0:
            paren_depth -= 1
            buf.append(ch)
        elif ch == ";" and paren_depth == 0:
            parts.append("".join(buf))
            buf.clear()
        else:
            buf.append(ch)
    if buf:
        parts.append("".join(buf))
    return parts


def parse_inline_declarations(style: str) -> dict[str, str]:
    """Parse a CSS declaration list without false positives on URLs or custom vars."""
    if not style or ":" not in style:
        return {}
    cleaned = strip_css_comments(style) if "/*" in style else style
    parts = (
        _split_declarations(cleaned)
        if ("(" in cleaned or "'" in cleaned or '"' in cleaned)
        else cleaned.split(";")
    )
    decls: dict[str, str] = {}
    for raw_decl in parts:
        if ":" not in raw_decl:
            continue
        raw_prop, raw_val = raw_decl.split(":", 1)
        prop = raw_prop.strip().lower()
        if not prop or prop.startswith("--"):
            continue
        val = " ".join(_IMPORTANT_RE.sub("", raw_val).strip().lower().split())
        if val:
            decls[prop] = val
    return decls


def _is_zero_dim(val: str | None) -> bool:
    return val is not None and _ZERO_DIM_RE.match(val) is not None


def _is_zero_opacity(val: str | None) -> bool:
    if val is None:
        return False
    cleaned = val[:-1] if val.endswith("%") else val
    try:
        return float(cleaned) == 0.0
    except ValueError:
        return False


def _is_far_negative(val: str | None) -> bool:
    if val is None:
        return False
    match = _NUM_PX_RE.match(val)
    if match is None:
        return False
    try:
        return float(match.group(1)) <= -999.0
    except ValueError:
        return False


def _is_transparent_color(val: str) -> bool:
    return val == "transparent" or _RGBA_ALPHA_ZERO_RE.match(val) is not None


def _is_overflow_clipped(decls: dict[str, str]) -> bool:
    for key in ("overflow", "overflow-x", "overflow-y"):
        if decls.get(key) in ("hidden", "clip"):
            return True
    return False


def is_hard_hidden_decls(decls: dict[str, str]) -> bool:
    """Return True when declarations permanently hide an element and its subtree."""
    transform = decls.get("transform", "")
    zero_opacity_hidden = _is_zero_opacity(decls.get("opacity")) and (
        not transform or _TRANSLATE_ANIM_RE.search(transform) is None
    )
    if (
        decls.get("display") == "none"
        or zero_opacity_hidden
        or _CLIP_RECT_ZERO_RE.match(decls.get("clip", ""))
        or _CLIP_INSET_HIDE_RE.match(decls.get("clip-path", ""))
        or _SCALE_ZERO_RE.search(transform)
        or _is_far_negative(decls.get("text-indent"))
    ):
        return True
    if decls.get("position") in ("absolute", "fixed") and any(
        _is_far_negative(decls.get(side)) for side in ("left", "top", "right", "bottom")
    ):
        return True
    if _is_overflow_clipped(decls):
        return (
            _is_zero_dim(decls.get("max-height"))
            or _is_zero_dim(decls.get("max-width"))
            or (_is_zero_dim(decls.get("width")) and _is_zero_dim(decls.get("height")))
        )
    return False


def _apply_selector_rule(
    selector: str, decls: dict[str, str], rules: StylesheetHideRules
) -> None:
    if (cls_m := _SIMPLE_CLASS_RE.match(selector)) is not None:
        name = cls_m.group(1)
        disp_set, vis_set = rules.display_none_classes, rules.vis_hidden_classes
    elif (id_m := _SIMPLE_ID_RE.match(selector)) is not None:
        name = id_m.group(1)
        disp_set, vis_set = rules.display_none_ids, rules.vis_hidden_ids
    else:
        return
    if "display" in decls:
        if decls["display"] == "none":
            disp_set.add(name)
        else:
            disp_set.discard(name)
    if "visibility" in decls:
        if decls["visibility"] in ("hidden", "collapse"):
            vis_set.add(name)
        elif decls["visibility"] == "visible":
            vis_set.discard(name)


def _find_matching_brace(text: str, open_idx: int) -> int:
    depth = 1
    quote: str | None = None
    for match in _BRACE_OR_QUOTE_RE.finditer(text, open_idx + 1):
        ch = match.group(0)
        if quote is not None:
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
        elif ch == "{":
            depth += 1
        else:
            depth -= 1
            if depth == 0:
                return match.end()
    return len(text)


def _skip_at_rule(text: str, start_idx: int) -> int:
    quote: str | None = None
    for match in _AT_END_RE.finditer(text, start_idx + 1):
        ch = match.group(0)
        if quote is not None:
            if ch == quote:
                quote = None
        elif ch in ("'", '"'):
            quote = ch
        elif ch == ";":
            return match.end()
        else:
            return _find_matching_brace(text, match.start())
    return len(text)


def parse_stylesheet_rules(css_text: str, rules: StylesheetHideRules) -> None:
    """Collect unconditional top-level class/ID hide rules, skipping @-rules."""
    cleaned = strip_css_comments(css_text)
    pos = 0
    length = len(cleaned)
    while pos < length:
        while pos < length and cleaned[pos].isspace():
            pos += 1
        if pos >= length:
            break
        if cleaned[pos] == "@":
            pos = _skip_at_rule(cleaned, pos)
            continue
        brace = cleaned.find("{", pos)
        if brace == -1:
            break
        prelude = cleaned[pos:brace].strip()
        end = _find_matching_brace(cleaned, brace)
        body_end = end - 1 if (end > brace + 1 and cleaned[end - 1] == "}") else end
        decls = parse_inline_declarations(cleaned[brace + 1 : body_end])
        if decls:
            for sel in prelude.split(","):
                _apply_selector_rule(sel.strip(), decls, rules)
        pos = end


@functools.lru_cache(maxsize=4096)
def _summarize_style(
    style: str,
) -> tuple[bool, bool, bool | None, bool | None, bool | None]:
    """Return ``(hard_hidden, has_display, vis_flag, font_zero_flag, color_trans_flag)``."""
    decls = parse_inline_declarations(style)
    if not decls:
        return (False, False, None, None, None)
    if is_hard_hidden_decls(decls):
        return (True, "display" in decls, None, None, None)
    v_decl = decls.get("visibility")
    vis_flag = (v_decl in ("hidden", "collapse")) if v_decl is not None else None
    fs_decl = decls.get("font-size")
    font_flag = _is_zero_dim(fs_decl) if fs_decl is not None else None
    c_decl = decls.get("color")
    color_flag = _is_transparent_color(c_decl) if c_decl is not None else None
    return (False, "display" in decls, vis_flag, font_flag, color_flag)


def _apply_vis_overrides(
    parent_vis: InheritedVisibility,
    *,
    sheet_vis_hide: bool,
    vis_flag: bool | None,
    font_flag: bool | None,
    color_flag: bool | None,
) -> InheritedVisibility:
    vis = (
        vis_flag if vis_flag is not None else (parent_vis.vis_hidden or sheet_vis_hide)
    )
    font_zero = font_flag if font_flag is not None else parent_vis.font_zero
    color_trans = color_flag if color_flag is not None else parent_vis.color_transparent
    if (
        vis == parent_vis.vis_hidden
        and font_zero == parent_vis.font_zero
        and color_trans == parent_vis.color_transparent
    ):
        return parent_vis
    return InheritedVisibility(vis, font_zero, color_trans)


def _match_sheet_rules(
    attrs: dict[str, str], rules: StylesheetHideRules
) -> tuple[bool, bool]:
    if not rules.has_any:
        return False, False
    eid = attrs.get("id", "")
    cls_str = attrs.get("class", "")
    classes = cls_str.split() if cls_str else ()
    disp_none = (bool(eid) and eid in rules.display_none_ids) or (
        bool(classes) and any(c in rules.display_none_classes for c in classes)
    )
    vis_hide = (bool(eid) and eid in rules.vis_hidden_ids) or (
        bool(classes) and any(c in rules.vis_hidden_classes for c in classes)
    )
    return disp_none, vis_hide


def evaluate_element_visibility(
    attrs: dict[str, str],
    rules: StylesheetHideRules,
    parent_vis: InheritedVisibility,
    *,
    is_promoted: bool,
) -> tuple[bool, InheritedVisibility]:
    """Return ``(hard_hidden, next_inherited_visibility)`` for one DOM element."""
    if is_promoted or not attrs:
        return False, (InheritedVisibility() if is_promoted else parent_vis)
    if "hidden" in attrs:
        return True, parent_vis
    style = attrs.get("style", "")
    sheet_disp_none, sheet_vis_hide = _match_sheet_rules(attrs, rules)
    if not style:
        if sheet_disp_none:
            return True, parent_vis
        next_vis = (
            parent_vis
            if (not sheet_vis_hide or parent_vis.vis_hidden)
            else InheritedVisibility(
                vis_hidden=True,
                font_zero=parent_vis.font_zero,
                color_transparent=parent_vis.color_transparent,
            )
        )
        return False, next_vis
    hard_hidden, has_display, vis_flag, font_flag, color_flag = _summarize_style(style)
    if hard_hidden or (sheet_disp_none and not has_display):
        return True, parent_vis
    return False, _apply_vis_overrides(
        parent_vis,
        sheet_vis_hide=sheet_vis_hide,
        vis_flag=vis_flag,
        font_flag=font_flag,
        color_flag=color_flag,
    )
