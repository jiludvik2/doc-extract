"""Independent flat ZIP inventory and Hop-2 member retrieval module."""

from __future__ import annotations

import posixpath
import zipfile
from dataclasses import dataclass
from os import PathLike
from typing import BinaryIO, Literal, TypeAlias, assert_never

from doc_extract._security.error import SecurityError, SecurityErrorCode
from doc_extract._security.fs import open_regular_source
from doc_extract._security.zip import (
    ZipLimits,
    normalize_and_validate_entries,
    read_verified_zip_member,
    stream_entry_verified,
)

ZipFailureCode: TypeAlias = Literal[
    "unsafe_filesystem_path",
    "input_size_exceeded",
    "typed_target_mismatch",
    "unsupported_archive",
    "corrupt_or_empty_archive",
    "locked_or_unsafe",
    "unsafe_archive_path",
    "unsafe_archive_symlink",
    "duplicate_case_entry",
    "zip_bomb_or_budget_exceeded",
    "artifact_not_found",
    "sha256_mismatch",
]

ZipGapCode: TypeAlias = Literal["empty_archive", "embedded_document_not_expanded"]

ZipEntryRole: TypeAlias = Literal[
    "canonical_report", "viewer_wrapper", "taxonomy_schema", "manifest", "member"
]

_PK_MAGICS = (b"PK\x03\x04", b"PK\x05\x06")
_RAR_MAGICS = (b"Rar!\x1a\x07\x00", b"Rar!\x1a\x07\x01\x00")
_HEAD_READ_BYTES = 512

_EXT_MEDIA_TYPES: dict[str, str] = {
    ".xhtml": "application/xhtml+xml",
    ".html": "text/html",
    ".htm": "text/html",
    ".xml": "application/xml",
    ".xsd": "application/xml",
    ".xbrl": "application/xml",
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".csv": "text/csv",
    ".tsv": "text/tab-separated-values",
    ".json": "application/json",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".svg": "image/svg+xml",
}

_MANIFEST_NAMES = frozenset(
    {"catalog.xml", "taxonomypackage.xml", "reportpackage.json"}
)
_VIEWER_NAMES = frozenset({"viewer.html", "viewer.xhtml", "ixbrlviewer.html"})
_TAXONOMY_SUFFIXES = ("_cal.xml", "_def.xml", "_lab.xml", "_pre.xml")


@dataclass(frozen=True, slots=True)
class ZipFailure:
    """Typed terminal failure returned by ``extract_zip_inventory`` or ``extract_member``."""

    error_code: ZipFailureCode
    reason: str
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class ZipOptions:
    """Container budgets and Hop-2 retrieval bounds for ZIP archives."""

    max_input_bytes: int = 512 * 1024 * 1024
    max_total_uncompressed_bytes: int = 512 * 1024 * 1024
    max_member_uncompressed_bytes: int = 512 * 1024 * 1024
    max_member_bytes: int = 64 * 1024 * 1024
    max_entries: int = 10_000
    max_expansion_ratio: float = 100.0
    ratio_floor_bytes: int = 1024 * 1024


@dataclass(frozen=True, slots=True)
class ZipEntryArtifact:
    """Single-hop verified ZIP member descriptor."""

    locator: str
    media_type: str
    size_bytes: int
    sha256: str
    role: ZipEntryRole


@dataclass(frozen=True, slots=True)
class ZipGap:
    """Coverage gap emitted alongside ``ZipInventory``."""

    code: ZipGapCode
    message: str
    location: str | None = None
    count: int | None = None


@dataclass(frozen=True, slots=True)
class ZipInventory:
    """Flat single-hop ZIP archive inventory (always partial, never fails closed on empty)."""

    outcome: Literal["partial"]
    entry_count: int
    summary_text: str
    entries: tuple[ZipEntryArtifact, ...]
    gaps: tuple[ZipGap, ...]


def _map_security_error(
    code: SecurityErrorCode, reason: str, detail: str | None
) -> ZipFailure:
    mapped: ZipFailureCode
    match code:
        case (
            "unsafe_filesystem_path"
            | "input_size_exceeded"
            | "zip_bomb_or_budget_exceeded"
            | "unsafe_archive_path"
            | "unsafe_archive_symlink"
            | "duplicate_case_entry"
            | "locked_or_unsafe"
            | "artifact_not_found"
            | "sha256_mismatch" as same_code
        ):
            mapped = same_code
        case "corrupt_or_empty_archive" | "forbidden_xml_doctype":
            mapped = "corrupt_or_empty_archive"
        case _:
            assert_never(code)
    return ZipFailure(mapped, reason, detail)


def _check_archive_prefix(head: bytes, byte_length: int) -> ZipFailure | None:
    if byte_length == 0:
        return ZipFailure("corrupt_or_empty_archive", "Empty ZIP input")
    if head.startswith(_RAR_MAGICS) or (len(head) >= 262 and head[257:262] == b"ustar"):
        return ZipFailure(
            "unsupported_archive",
            "RAR and tar archives are unsupported",
        )
    if not head.startswith(_PK_MAGICS):
        return ZipFailure(
            "typed_target_mismatch",
            "Input does not start with a PK ZIP archive signature",
        )
    return None


def _media_type_for_locator(locator: str) -> str:
    ext = posixpath.splitext(locator.lower())[1]
    return _EXT_MEDIA_TYPES.get(ext, "application/octet-stream")


def _classify_role(locator: str, *, is_esef: bool) -> ZipEntryRole:
    folded = locator.casefold()
    base = posixpath.basename(folded)
    if folded.startswith("meta-inf/") or base in _MANIFEST_NAMES:
        return "manifest"
    if folded.endswith((".xsd", ".xbrl")) or folded.endswith(_TAXONOMY_SUFFIXES):
        return "taxonomy_schema"
    if base in _VIEWER_NAMES or base.endswith(
        ("_viewer.html", "_viewer.xhtml", "-viewer.html")
    ):
        return "viewer_wrapper"
    if is_esef and folded.endswith((".xhtml", ".html", ".htm")):
        return "canonical_report"
    return "member"


def _check_aggregate_budget(
    total_uncompressed: int, total_compressed: int, opts: ZipOptions
) -> ZipFailure | None:
    if total_uncompressed > opts.max_total_uncompressed_bytes:
        return ZipFailure(
            "zip_bomb_or_budget_exceeded",
            f"Cumulative archive uncompressed bytes {total_uncompressed} "
            f"exceeds cap {opts.max_total_uncompressed_bytes}",
        )
    if total_uncompressed > opts.ratio_floor_bytes:
        agg_ratio = total_uncompressed / max(total_compressed, 1)
        if agg_ratio > opts.max_expansion_ratio:
            return ZipFailure(
                "zip_bomb_or_budget_exceeded",
                f"Aggregate archive expansion ratio {agg_ratio:.1f}x exceeds cap",
            )
    return None


def _inspect_open_zip(stream: BinaryIO, opts: ZipOptions) -> ZipInventory | ZipFailure:
    stream.seek(0)
    hop1_limits = ZipLimits(
        max_entries=opts.max_entries,
        max_total_uncompressed_bytes=opts.max_total_uncompressed_bytes,
        max_member_bytes=opts.max_member_uncompressed_bytes,
        max_expansion_ratio=opts.max_expansion_ratio,
        ratio_floor_bytes=opts.ratio_floor_bytes,
        max_input_bytes=opts.max_input_bytes,
    )
    try:
        with zipfile.ZipFile(stream, mode="r") as zf:
            validated = normalize_and_validate_entries(zf, max_entries=opts.max_entries)
            file_entries = [
                e
                for e in validated
                if not e.normalized_name.endswith("/") and not e.info.is_dir()
            ]
            if not file_entries:
                return ZipInventory(
                    outcome="partial",
                    entry_count=0,
                    summary_text="",
                    entries=(),
                    gaps=(
                        ZipGap(
                            code="empty_archive",
                            message="ZIP archive contains zero file entries",
                        ),
                    ),
                )
            folded_names = [e.normalized_name.casefold() for e in file_entries]
            is_esef = any(
                fold.startswith(("meta-inf/", "reports/")) or fold.endswith(".xhtml")
                for fold in folded_names
            )
            artifacts: list[ZipEntryArtifact] = []
            summary_lines: list[str] = []
            total_uncompressed = 0
            total_compressed = 0
            for entry in file_entries:
                res = stream_entry_verified(
                    zf, entry.info, limits=hop1_limits, collect_bytes=False
                )
                total_uncompressed += res.size_bytes
                total_compressed += entry.info.compress_size
                budget_err = _check_aggregate_budget(
                    total_uncompressed, total_compressed, opts
                )
                if budget_err is not None:
                    return budget_err
                role = _classify_role(res.normalized_name, is_esef=is_esef)
                artifacts.append(
                    ZipEntryArtifact(
                        locator=res.normalized_name,
                        media_type=_media_type_for_locator(res.normalized_name),
                        size_bytes=res.size_bytes,
                        sha256=res.sha256,
                        role=role,
                    )
                )
                summary_lines.append(f"{res.normalized_name}\t{role}\t{res.size_bytes}")
    except zipfile.BadZipFile as exc:
        return ZipFailure(
            "corrupt_or_empty_archive",
            "Corrupt or invalid ZIP archive",
            detail=str(exc),
        )
    return ZipInventory(
        outcome="partial",
        entry_count=len(artifacts),
        summary_text="\n".join(summary_lines),
        entries=tuple(artifacts),
        gaps=(
            ZipGap(
                code="embedded_document_not_expanded",
                message=(
                    f"ZIP archive contains {len(artifacts)} member entries; "
                    "pull individual members via extract_member"
                ),
                count=len(artifacts),
            ),
        ),
    )


def extract_zip_inventory(
    source: bytes | str | PathLike[str],
    *,
    options: ZipOptions | None = None,
) -> ZipInventory | ZipFailure:
    """Validate and inventory a flat ZIP container without recursive expansion."""
    opts = options if options is not None else ZipOptions()
    try:
        with open_regular_source(
            source, max_input_bytes=opts.max_input_bytes
        ) as opened:
            head = opened.stream.read(_HEAD_READ_BYTES)
            prefix_err = _check_archive_prefix(head, opened.byte_length)
            if prefix_err is not None:
                return prefix_err
            return _inspect_open_zip(opened.stream, opts)
    except SecurityError as exc:
        return _map_security_error(exc.code, exc.reason, exc.detail)


def extract_member(
    source: bytes | str | PathLike[str],
    *,
    locator: str,
    expected_sha256: str | None = None,
    options: ZipOptions | None = None,
) -> bytes | ZipFailure:
    """Retrieve bounded, CRC- and SHA-256-verified bytes for a single ZIP member."""
    opts = options if options is not None else ZipOptions()
    try:
        with open_regular_source(
            source, max_input_bytes=opts.max_input_bytes
        ) as opened:
            head = opened.stream.read(_HEAD_READ_BYTES)
            prefix_err = _check_archive_prefix(head, opened.byte_length)
            if prefix_err is not None:
                return prefix_err
        limits = ZipLimits(
            max_entries=opts.max_entries,
            max_total_uncompressed_bytes=opts.max_total_uncompressed_bytes,
            max_member_bytes=opts.max_member_bytes,
            max_expansion_ratio=opts.max_expansion_ratio,
            ratio_floor_bytes=opts.ratio_floor_bytes,
            max_input_bytes=opts.max_input_bytes,
        )
        return read_verified_zip_member(
            source,
            locator=locator,
            expected_sha256=expected_sha256,
            limits=limits,
        )
    except SecurityError as exc:
        return _map_security_error(exc.code, exc.reason, exc.detail)
