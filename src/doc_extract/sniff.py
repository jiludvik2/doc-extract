"""Standalone Normative Table 1 byte-signature sniffing and policy routing."""

from __future__ import annotations

import codecs
import posixpath
import re
import zipfile
from dataclasses import dataclass
from os import PathLike
from typing import BinaryIO, Literal, TypeAlias, assert_never

from doc_extract._security.error import SecurityError, SecurityErrorCode
from doc_extract._security.fs import open_regular_source
from doc_extract._security.zip import (
    PkContainerKind,
    classify_pk_container,
    normalize_and_validate_entries,
)

FormatTarget: TypeAlias = Literal[
    "pdf", "html", "docx", "xlsx", "pptx", "xml", "zip", "text"
]

SniffErrorCode: TypeAlias = Literal[
    "unsafe_filesystem_path",
    "input_size_exceeded",
    "requires_unwrap",
    "disallowed_format",
    "unsupported_archive",
    "corrupt_or_empty_document",
    "incompatible_text_for_binary_hint",
    "invalid_encoding",
    "invalid_utf8",
    "locked_or_unsafe",
    "unsafe_archive_path",
    "unsafe_archive_symlink",
    "duplicate_case_entry",
    "zip_bomb_or_budget_exceeded",
]

_HintCategory: TypeAlias = Literal[
    "pdf",
    "html",
    "docx",
    "xlsx",
    "pptx",
    "xml",
    "zip",
    "text",
    "legacy_binary",
    "macro_office",
    "compressed",
    "unsupported_archive",
    "generic",
]

_CHUNK_BYTES = 65_536
_HEAD_BYTES = 4_096
_COMMENT_LOOKAHEAD_BYTES = 65_536
_COMPRESSED_MAGICS = (b"\x1f\x8b", b"BZh", b"\xfd7zXZ\x00")
_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_RAR_MAGICS = (b"Rar!\x1a\x07\x00", b"Rar!\x1a\x07\x01\x00")
_PK_MAGICS = (b"PK\x03\x04", b"PK\x05\x06")
_PDF_HEADER_RE = re.compile(rb"%PDF-[12]\.\d(?:[ \t]*(?:\r\n|\r|\n)|\Z)")
_PDF_PROSE_PREFIX_BYTES = frozenset(b" \t\"'>(:")
_BINARY_HINT_CATEGORIES: frozenset[_HintCategory] = frozenset(
    {
        "pdf",
        "docx",
        "xlsx",
        "pptx",
        "zip",
        "legacy_binary",
        "macro_office",
        "compressed",
        "unsupported_archive",
    }
)
_EXT_HINT_MAP: dict[str, _HintCategory] = {
    ".pdf": "pdf",
    ".html": "html",
    ".htm": "html",
    ".xhtml": "html",
    ".docx": "docx",
    ".xlsx": "xlsx",
    ".pptx": "pptx",
    ".xml": "xml",
    ".zip": "zip",
    ".txt": "text",
    ".text": "text",
    ".md": "text",
    ".csv": "text",
    ".tsv": "text",
    ".doc": "legacy_binary",
    ".xls": "legacy_binary",
    ".ppt": "legacy_binary",
    ".docm": "macro_office",
    ".xlsm": "macro_office",
    ".pptm": "macro_office",
    ".gz": "compressed",
    ".gzip": "compressed",
    ".bz2": "compressed",
    ".xz": "compressed",
    ".rar": "unsupported_archive",
    ".tar": "unsupported_archive",
}
_MIME_HINT_MAP: dict[str, _HintCategory] = {
    "application/pdf": "pdf",
    "text/html": "html",
    "application/xhtml+xml": "html",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "pptx",
    "application/xml": "xml",
    "text/xml": "xml",
    "application/zip": "zip",
    "application/x-zip-compressed": "zip",
    "text/plain": "text",
    "text/csv": "text",
    "text/markdown": "text",
    "application/msword": "legacy_binary",
    "application/vnd.ms-excel": "legacy_binary",
    "application/vnd.ms-powerpoint": "legacy_binary",
    "application/vnd.ms-word.document.macroenabled.12": "macro_office",
    "application/vnd.ms-excel.sheet.macroenabled.12": "macro_office",
    "application/vnd.ms-powerpoint.presentation.macroenabled.12": "macro_office",
    "application/gzip": "compressed",
    "application/x-gzip": "compressed",
    "application/x-bzip2": "compressed",
    "application/x-xz": "compressed",
    "application/vnd.rar": "unsupported_archive",
    "application/x-rar-compressed": "unsupported_archive",
    "application/x-tar": "unsupported_archive",
}
_HTML_START_RE = re.compile(
    r"^(?:<!doctype\s+html\b|<(?:html|head|body|div|main|article|section|"
    r"script|template|noscript|meta|title|table|p|h[1-6]|span|ul|ol|a)(?:\s|>|/))",
    re.IGNORECASE,
)
_XHTML_START_RE = re.compile(r"^(?:<!doctype\s+html\b|<html(?:\s|>|/))", re.IGNORECASE)
_XML_TAG_RE = re.compile(r"^<([A-Za-z_][A-Za-z0-9_.:-]*)(?=[\s>/])")
_ROOT_TAG_HEADER_RE = re.compile(r"^<[^>]*>")
_XMLNS_ATTR_RE = re.compile(
    r"""\bxmlns(?::[A-Za-z0-9_.-]+)?\s*=\s*["']([^"']+)["']""",
    re.IGNORECASE,
)
_XHTML_NS = "http://www.w3.org/1999/xhtml"
_MACRO_HINT_TARGET_EXT: dict[str, FormatTarget] = {
    ".docm": "docx",
    ".xlsm": "xlsx",
    ".pptm": "pptx",
}
_MACRO_HINT_TARGET_MIME: dict[str, FormatTarget] = {
    "application/vnd.ms-word.document.macroenabled.12": "docx",
    "application/vnd.ms-excel.sheet.macroenabled.12": "xlsx",
    "application/vnd.ms-powerpoint.presentation.macroenabled.12": "pptx",
}


@dataclass(frozen=True, slots=True)
class SniffFailure:
    """Typed terminal failure returned by ``sniff_format``."""

    error_code: SniffErrorCode
    reason: str
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class SniffOptions:
    """Policy options controlling Normative Table 1 routing."""

    allow_standalone_xml: bool = True
    disallow_legacy_binary: bool = True
    disallow_macros: bool = True
    max_input_bytes: int = 512 * 1024 * 1024
    max_pk_entries: int = 10_000


@dataclass(frozen=True, slots=True)
class SniffResult:
    """Normative Table 1 format classification and mismatch provenance."""

    target_format: FormatTarget
    remaining_hint: str | None
    hint_mismatch_notice: str | None = None


def _map_security_error(
    code: SecurityErrorCode, reason: str, detail: str | None
) -> SniffFailure:
    mapped: SniffErrorCode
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
        case (
            "artifact_not_found"
            | "sha256_mismatch"
            | "corrupt_or_empty_archive"
            | "forbidden_xml_doctype"
        ):
            mapped = "corrupt_or_empty_document"
        case _:
            assert_never(code)
    return SniffFailure(mapped, reason, detail)


def _classify_hint(declared_hint: str | None) -> _HintCategory:
    if declared_hint is None:
        return "generic"
    cleaned = declared_hint.strip()
    if not cleaned:
        return "generic"
    mime_part = cleaned.split(";", 1)[0].strip().lower()
    if mime_part in _MIME_HINT_MAP:
        return _MIME_HINT_MAP[mime_part]
    basename = posixpath.basename(cleaned.replace("\\", "/"))
    ext = posixpath.splitext(basename)[1].lower()
    if not ext and basename.startswith(".") and "." not in basename[1:]:
        ext = basename.lower()
    return _EXT_HINT_MAP.get(ext, "generic")


def _mismatch_notice(target: FormatTarget, hint_cat: _HintCategory) -> str | None:
    if hint_cat == "generic" or hint_cat == target:
        return None
    return "hint_mismatch_notice"


def _strip_prolog_noise(text: str, *, skip_pis: bool = False) -> str:
    pos = 0
    length = len(text)
    while pos < length:
        if text[pos].isspace():
            pos += 1
        elif text.startswith("<!--", pos):
            end = text.find("-->", pos + 4)
            if end == -1:
                return ""
            pos = end + 3
        elif skip_pis and text.startswith("<?", pos):
            end = text.find("?>", pos + 2)
            if end == -1:
                return ""
            pos = end + 2
        else:
            break
    return text[pos:]


def _decode_text_sample(head: bytes) -> str:
    if head.startswith(b"\xff\xfe\x00\x00"):
        return head[4:].decode("utf-32-le", errors="ignore")
    if head.startswith(b"\x00\x00\xfe\xff"):
        return head[4:].decode("utf-32-be", errors="ignore")
    sample = head[3:] if head.startswith(b"\xef\xbb\xbf") else head
    if sample.startswith((b"\xff\xfe", b"\xfe\xff")):
        return sample.decode("utf-16", errors="ignore")
    return sample.decode("latin-1")


def _is_bomless_multibyte(head: bytes) -> bool:
    if len(head) < 4:
        return False
    if head.startswith(
        (b"\xff\xfe", b"\xfe\xff", b"\x00\x00\xfe\xff", b"\xff\xfe\x00\x00")
    ):
        return False
    sample = head[:512]
    nul_count = sample.count(0)
    if nul_count / len(sample) < 0.20:
        return False
    stripped = sample.replace(b"\x00", b"")
    if not stripped:
        return False
    ascii_ok = sum(1 for b in stripped if b in (9, 10, 12, 13) or 32 <= b <= 126)
    return ascii_ok / len(stripped) >= 0.85


def _has_non_xhtml_xmlns(fragment: str) -> bool:
    header_match = _ROOT_TAG_HEADER_RE.match(fragment)
    if header_match is None:
        return False
    xmlns_matches = _XMLNS_ATTR_RE.findall(header_match.group(0))
    if not xmlns_matches:
        return False
    return _XHTML_NS not in {ns.lower() for ns in xmlns_matches}


def _classify_after_xml_pi(trimmed: str) -> Literal["html", "xml"]:
    pi_end = trimmed.find("?>")
    after_pi = (
        _strip_prolog_noise(trimmed[pi_end + 2 :], skip_pis=True)
        if pi_end != -1
        else ""
    )
    if _has_non_xhtml_xmlns(after_pi):
        return "xml"
    if _XHTML_START_RE.match(after_pi) or _XHTML_NS in after_pi[:1024].lower():
        return "html"
    return "xml"


def _looks_like_html_or_xml(sample: str) -> Literal["html", "xml"] | None:
    trimmed = _strip_prolog_noise(sample)
    if not trimmed:
        return None
    kind: Literal["html", "xml"] | None = None
    if _HTML_START_RE.match(trimmed):
        kind = "xml" if _has_non_xhtml_xmlns(trimmed) else "html"
    elif trimmed.lower().startswith(("<!doctype", "<!entity")):
        kind = "xml"
    elif trimmed.lower().startswith("<?xml"):
        kind = _classify_after_xml_pi(trimmed)
    else:
        tag_match = _XML_TAG_RE.match(trimmed)
        if tag_match is not None:
            tag = tag_match.group(1)
            if f"</{tag}>" in trimmed or "/>" in trimmed or "xmlns" in trimmed:
                kind = "xml"
    return kind


def _scan_text_stream(
    head: bytes, stream: BinaryIO
) -> Literal["valid_utf8", "invalid_utf8", "binary_control"]:
    utf8_dec = codecs.getincrementaldecoder("utf-8")("strict")
    has_utf8_err = False
    chunk = head
    while chunk:
        has_ctrl = any((b < 32 and b not in (9, 10, 12, 13)) or b == 127 for b in chunk)
        if has_ctrl:
            return "binary_control"
        if not has_utf8_err:
            try:
                utf8_dec.decode(chunk, final=False)
            except UnicodeDecodeError:
                has_utf8_err = True
        chunk = stream.read(_CHUNK_BYTES)
    if not has_utf8_err:
        try:
            utf8_dec.decode(b"", final=True)
        except UnicodeDecodeError:
            has_utf8_err = True
    return "invalid_utf8" if has_utf8_err else "valid_utf8"


def _macro_hint_target(declared_hint: str | None) -> FormatTarget | None:
    if declared_hint is None:
        return None
    cleaned = declared_hint.strip()
    mime_part = cleaned.split(";", 1)[0].strip().lower()
    if mime_part in _MACRO_HINT_TARGET_MIME:
        return _MACRO_HINT_TARGET_MIME[mime_part]
    basename = posixpath.basename(cleaned.replace("\\", "/"))
    ext = posixpath.splitext(basename)[1].lower()
    if not ext and basename.startswith(".") and "." not in basename[1:]:
        ext = basename.lower()
    return _MACRO_HINT_TARGET_EXT.get(ext)


def _sniff_pk(
    stream: BinaryIO,
    declared_hint: str | None,
    hint_cat: _HintCategory,
    options: SniffOptions,
) -> SniffResult | SniffFailure:
    stream.seek(0)
    try:
        with zipfile.ZipFile(stream, mode="r") as zf:
            kind: PkContainerKind = classify_pk_container(
                zf, max_entries=options.max_pk_entries
            )
            if kind == "disallowed_macro":
                if options.disallow_macros:
                    return SniffFailure(
                        "disallowed_format",
                        "Macro-enabled OOXML container disallowed by policy",
                    )
                names = {
                    e.normalized_name.casefold()
                    for e in normalize_and_validate_entries(
                        zf, max_entries=options.max_pk_entries
                    )
                }
                if "word/document.xml" in names:
                    target: FormatTarget = "docx"
                elif "xl/workbook.xml" in names:
                    target = "xlsx"
                elif "ppt/presentation.xml" in names:
                    target = "pptx"
                else:
                    target = "zip"
            else:
                target = kind
    except zipfile.BadZipFile as exc:
        return SniffFailure(
            "corrupt_or_empty_document",
            "Corrupt or invalid ZIP/OOXML container",
            detail=str(exc),
        )
    effective_hint: _HintCategory = hint_cat
    if hint_cat == "macro_office":
        expected = _macro_hint_target(declared_hint)
        if expected is not None:
            effective_hint = expected
    return SniffResult(
        target_format=target,
        remaining_hint=declared_hint,
        hint_mismatch_notice=_mismatch_notice(target, effective_hint),
    )


def _sniff_empty(
    declared_hint: str | None,
    hint_cat: _HintCategory,
    options: SniffOptions,
) -> SniffResult | SniffFailure:
    if hint_cat in _BINARY_HINT_CATEGORIES:
        return SniffFailure(
            "corrupt_or_empty_document",
            "Empty payload is invalid for binary container hint",
        )
    if hint_cat == "html":
        return SniffResult("html", declared_hint, None)
    if hint_cat == "xml":
        if not options.allow_standalone_xml:
            return SniffFailure(
                "disallowed_format", "Standalone XML is disallowed by policy"
            )
        return SniffResult("xml", declared_hint, None)
    return SniffResult("text", declared_hint, _mismatch_notice("text", hint_cat))


def _sniff_empty_or_multibyte(
    head: bytes,
    byte_length: int,
    declared_hint: str | None,
    hint_cat: _HintCategory,
    options: SniffOptions,
) -> SniffResult | SniffFailure | None:
    if byte_length == 0:
        return _sniff_empty(declared_hint, hint_cat, options)
    if _is_bomless_multibyte(head):
        if hint_cat in _BINARY_HINT_CATEGORIES:
            return SniffFailure(
                "incompatible_text_for_binary_hint",
                "Encoded text payload incompatible with binary container hint",
            )
        stripped_text = _decode_text_sample(head.replace(b"\x00", b""))
        if hint_cat == "html" or _looks_like_html_or_xml(stripped_text) == "html":
            return SniffResult(
                "html", declared_hint, _mismatch_notice("html", hint_cat)
            )
        return SniffFailure(
            "invalid_encoding",
            "Un-BOMed UTF-16/UTF-32 payload lacks admissible encoding context",
        )
    return None


def _sniff_plain_text(
    head: bytes,
    stream: BinaryIO,
    declared_hint: str | None,
    hint_cat: _HintCategory,
    options: SniffOptions,
) -> SniffResult | SniffFailure:
    if hint_cat == "legacy_binary" and options.disallow_legacy_binary:
        return SniffFailure(
            "disallowed_format", "Legacy binary office format disallowed by policy"
        )
    status = _scan_text_stream(head, stream)
    if hint_cat in _BINARY_HINT_CATEGORIES and status != "binary_control":
        return SniffFailure(
            "incompatible_text_for_binary_hint",
            "Plain-text payload incompatible with binary container hint",
        )
    if status == "binary_control":
        return SniffFailure(
            "corrupt_or_empty_document",
            "Unrecognized binary control stream",
        )
    if status == "invalid_utf8":
        return SniffFailure(
            "invalid_utf8",
            "Payload contains invalid UTF-8 byte sequences",
        )
    return SniffResult("text", declared_hint, _mismatch_notice("text", hint_cat))


def _has_pdf_header(head: bytes) -> bool:
    sample = head[:1036]
    stripped = sample.lstrip(b" \t\r\n\xef\xbb\xbf").lower()
    if stripped.startswith((b"<!doctype", b"<html", b"<?xml")):
        return False
    match = _PDF_HEADER_RE.search(sample)
    if match is None or match.start() >= 1024:
        return False
    pos = match.start()
    return not (pos > 0 and sample[pos - 1] in _PDF_PROSE_PREFIX_BYTES)


def _sniff_text_or_markup(
    head: bytes,
    stream: BinaryIO,
    declared_hint: str | None,
    hint_cat: _HintCategory,
    options: SniffOptions,
) -> SniffResult | SniffFailure:
    sample_text = _decode_text_sample(head)
    if sample_text.lstrip().startswith("<!--") and "-->" not in sample_text:
        extra = stream.read(_COMMENT_LOOKAHEAD_BYTES - len(head))
        stream.seek(len(head))
        if extra:
            sample_text = _decode_text_sample(head + extra)
    markup_kind = _looks_like_html_or_xml(sample_text)
    if markup_kind == "html":
        return SniffResult("html", declared_hint, _mismatch_notice("html", hint_cat))
    if markup_kind == "xml":
        if not options.allow_standalone_xml:
            return SniffFailure(
                "disallowed_format", "Standalone XML is disallowed by policy"
            )
        return SniffResult("xml", declared_hint, _mismatch_notice("xml", hint_cat))
    return _sniff_plain_text(head, stream, declared_hint, hint_cat, options)


def _sniff_binary_prefix(
    head: bytes,
    stream: BinaryIO,
    declared_hint: str | None,
    hint_cat: _HintCategory,
    options: SniffOptions,
) -> SniffResult | SniffFailure | None:
    result: SniffResult | SniffFailure | None = None
    if head.startswith(_COMPRESSED_MAGICS):
        result = SniffFailure(
            "requires_unwrap",
            "Compressed wrapper requires unwrap_single_layer before sniffing",
        )
    elif head.startswith(_OLE2_MAGIC):
        if options.disallow_legacy_binary:
            result = SniffFailure(
                "disallowed_format", "Legacy binary OLE2 document disallowed by policy"
            )
        else:
            result = SniffFailure(
                "corrupt_or_empty_document",
                "Legacy OLE2 format has no registered adapter",
            )
    elif head.startswith(_RAR_MAGICS) or (
        len(head) >= 262 and head[257:262] == b"ustar"
    ):
        result = SniffFailure(
            "unsupported_archive",
            "RAR and tar archives are unsupported",
        )
    elif head.startswith(_PK_MAGICS):
        result = _sniff_pk(stream, declared_hint, hint_cat, options)
    elif _has_pdf_header(head):
        result = SniffResult("pdf", declared_hint, _mismatch_notice("pdf", hint_cat))
    return result


def sniff_format(
    source: bytes | str | PathLike[str],
    *,
    declared_hint: str | None = None,
    options: SniffOptions | None = None,
) -> SniffResult | SniffFailure:
    """Classify a single unwrapped payload via Normative Table 1 precedence."""
    opts = options if options is not None else SniffOptions()
    hint_cat = _classify_hint(declared_hint)
    try:
        with open_regular_source(
            source, max_input_bytes=opts.max_input_bytes
        ) as opened:
            head = opened.stream.read(_HEAD_BYTES)
            binary_res = _sniff_binary_prefix(
                head, opened.stream, declared_hint, hint_cat, opts
            )
            if binary_res is not None:
                return binary_res
            early = _sniff_empty_or_multibyte(
                head, opened.byte_length, declared_hint, hint_cat, opts
            )
            if early is not None:
                return early
            return _sniff_text_or_markup(
                head, opened.stream, declared_hint, hint_cat, opts
            )
    except SecurityError as exc:
        return _map_security_error(exc.code, exc.reason, exc.detail)
