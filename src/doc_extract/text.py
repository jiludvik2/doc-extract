"""Independent strict UTF-8 plain-text extraction module."""

from __future__ import annotations

import re
from dataclasses import dataclass
from os import PathLike
from typing import Literal, TypeAlias, assert_never

from doc_extract._security.error import SecurityError, SecurityErrorCode
from doc_extract._security.fs import open_regular_source

SpanBasis: TypeAlias = Literal["utf8_bytes", "unicode_codepoints"]

TextFailureCode: TypeAlias = Literal[
    "unsafe_filesystem_path",
    "input_size_exceeded",
    "typed_target_mismatch",
    "invalid_encoding",
    "invalid_utf8",
    "empty_static",
]

TextGapCode: TypeAlias = Literal["empty_static"]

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

_UTF_MULTIBYTE_BOMS = (
    b"\xff\xfe\x00\x00",
    b"\x00\x00\xfe\xff",
    b"\xff\xfe",
    b"\xfe\xff",
)

_MARKUP_PROLOGS = ("<!doctype", "<html", "<?xml")
_PDF_HEADER_RE = re.compile(rb"%PDF-[12]\.\d(?:[ \t]*(?:\r\n|\r|\n)|\Z)")
_PDF_PROSE_PREFIX_BYTES = frozenset(b" \t\"'>(:")


@dataclass(frozen=True, slots=True)
class TextFailure:
    """Typed terminal failure returned by ``extract_text``."""

    error_code: TextFailureCode
    reason: str
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class TextOptions:
    """Extraction options and security bounds for plain-text inputs."""

    escalation_policy: Literal["fail_on_unusable", "signal_external_needs"] = (
        "signal_external_needs"
    )
    allow_empty_static: bool = False
    span_basis: SpanBasis = "utf8_bytes"
    max_input_bytes: int = 64 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class TextGap:
    """Coverage gap emitted for empty plain-text inputs when permitted."""

    code: TextGapCode
    message: str


@dataclass(frozen=True, slots=True)
class TextSpan:
    """Source-content span offset indexing ``PlainText.text``."""

    start: int
    end: int
    basis: SpanBasis


@dataclass(frozen=True, slots=True)
class PlainText:
    """Extracted strict UTF-8 plain text with native byte/codepoint spans."""

    outcome: Literal["usable", "partial"]
    text: str
    text_spans: tuple[TextSpan, ...]
    gaps: tuple[TextGap, ...]


def _map_security_error(
    code: SecurityErrorCode, reason: str, detail: str | None
) -> TextFailure:
    mapped: TextFailureCode
    match code:
        case "unsafe_filesystem_path":
            mapped = "unsafe_filesystem_path"
        case "input_size_exceeded":
            mapped = "input_size_exceeded"
        case (
            "zip_bomb_or_budget_exceeded"
            | "unsafe_archive_path"
            | "unsafe_archive_symlink"
            | "duplicate_case_entry"
            | "locked_or_unsafe"
            | "artifact_not_found"
            | "sha256_mismatch"
            | "corrupt_or_empty_archive"
            | "forbidden_xml_doctype"
        ):
            mapped = "typed_target_mismatch"
        case _:
            assert_never(code)
    return TextFailure(mapped, reason, detail)


def _build_spans(
    segments: list[tuple[str, bool]], basis: SpanBasis
) -> tuple[str, tuple[TextSpan, ...]]:
    parts: list[str] = []
    spans: list[TextSpan] = []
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
            spans.append(TextSpan(start=cursor, end=end, basis=basis))
        cursor = end
    return "".join(parts), tuple(spans)


def _has_binary_control_bytes(raw: bytes) -> bool:
    return any((b < 32 and b not in (9, 10, 12, 13)) or b == 127 for b in raw)


def _strip_leading_ws_and_comments(text: str) -> str:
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
        else:
            break
    return text[pos:]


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


def _validate_raw_bytes(raw: bytes) -> TextFailure | None:
    if raw.startswith(_BINARY_MAGICS) or _has_pdf_header(raw):
        return TextFailure(
            "typed_target_mismatch",
            "Input carries binary or compressed signature incompatible with plain text",
        )
    if len(raw) >= 262 and raw[257:262] == b"ustar":
        return TextFailure(
            "typed_target_mismatch",
            "POSIX tar archive signature incompatible with plain text",
        )
    if raw.startswith(_UTF_MULTIBYTE_BOMS):
        return TextFailure(
            "invalid_encoding",
            "UTF-16/UTF-32 byte-order mark is not valid UTF-8 plain text",
        )
    if _has_binary_control_bytes(raw):
        return TextFailure(
            "typed_target_mismatch",
            "Payload contains NUL or binary control bytes",
        )
    return None


def _handle_empty_text(opts: TextOptions) -> PlainText | TextFailure:
    if opts.allow_empty_static:
        return PlainText(outcome="usable", text="", text_spans=(), gaps=())
    if opts.escalation_policy == "fail_on_unusable":
        return TextFailure("empty_static", "Plain-text input contains no content")
    return PlainText(
        outcome="partial",
        text="",
        text_spans=(),
        gaps=(TextGap(code="empty_static", message="Plain-text input is empty"),),
    )


def extract_text(
    source: bytes | str | PathLike[str],
    *,
    options: TextOptions | None = None,
) -> PlainText | TextFailure:
    """Validate and decode a strict UTF-8 plain-text document."""
    opts = options if options is not None else TextOptions()
    try:
        with open_regular_source(
            source, max_input_bytes=opts.max_input_bytes
        ) as opened:
            raw = opened.stream.read()
    except SecurityError as exc:
        return _map_security_error(exc.code, exc.reason, exc.detail)

    binary_err = _validate_raw_bytes(raw)
    if binary_err is not None:
        return binary_err

    payload = raw[3:] if raw.startswith(b"\xef\xbb\xbf") else raw
    try:
        decoded = payload.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        return TextFailure(
            "invalid_utf8",
            "Payload is not valid strict UTF-8",
            detail=str(exc),
        )

    lead = _strip_leading_ws_and_comments(decoded).lower()
    if lead.startswith(_MARKUP_PROLOGS):
        return TextFailure(
            "typed_target_mismatch",
            "Structured HTML or XML prolog is incompatible with plain-text extraction",
        )

    normalized = decoded.replace("\r\n", "\n").replace("\r", "\n")
    if not normalized.strip():
        return _handle_empty_text(opts)

    text, spans = _build_spans([(normalized, False)], opts.span_basis)
    return PlainText(outcome="usable", text=text, text_spans=spans, gaps=())
