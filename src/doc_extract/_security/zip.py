"""Hardened stdlib ZIP validation, bomb-safe streaming, and Hop-2 retrieval."""

from __future__ import annotations

import bz2
import hashlib
import os
import posixpath
import re
import stat
import struct
import unicodedata
import zipfile
import zlib
from dataclasses import dataclass
from os import PathLike
from typing import IO, Literal, TypeAlias

from doc_extract._security.error import SecurityError
from doc_extract._security.fs import open_regular_source

PkContainerKind: TypeAlias = Literal["docx", "xlsx", "pptx", "zip", "disallowed_macro"]

_CHUNK_BYTES = 65_536
_LOCAL_HEADER_STRUCT = struct.Struct("<4sHHHHHIIIHH")
_LOCAL_HEADER_MAGIC = b"PK\x03\x04"
_MACRO_CONTENT_TYPES_RE = re.compile(r"macroenabled|vbaproject", re.IGNORECASE)
_MACRO_SCAN_BYTES = 1024 * 1024


@dataclass(frozen=True, slots=True)
class ZipLimits:
    """Resource bounds enforced by ``_security.zip`` helpers."""

    max_entries: int = 10_000
    max_total_uncompressed_bytes: int = 128 * 1024 * 1024
    max_member_bytes: int = 16 * 1024 * 1024
    max_expansion_ratio: float = 100.0
    ratio_floor_bytes: int = 1024 * 1024
    max_input_bytes: int = 64 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class ValidatedZipEntry:
    """Validated non-traversal ZIP directory entry."""

    normalized_name: str
    info: zipfile.ZipInfo


@dataclass(frozen=True, slots=True)
class StreamedEntryResult:
    """Verified byte count and SHA-256 digest of a streamed ZIP member."""

    normalized_name: str
    size_bytes: int
    sha256: str
    content: bytes | None = None


@dataclass(slots=True)
class _StreamAccumulator:
    norm_name: str
    info: zipfile.ZipInfo
    limits: ZipLimits
    collect_bytes: bool
    hasher: hashlib._Hash
    chunks: list[bytes] | None = None
    actual_bytes: int = 0
    compressed_consumed: int = 0
    running_crc: int = 0
    eof_adjusted: bool = False

    def note_compressed(self, raw_bytes: int) -> None:
        self.compressed_consumed += raw_bytes

    def sync_unused(self, unused_bytes: int) -> None:
        if not self.eof_adjusted:
            self.compressed_consumed -= unused_bytes
            self.eof_adjusted = True

    def emit(self, chunk: bytes, *, unconsumed: int = 0) -> None:
        if not chunk:
            return
        self.actual_bytes += len(chunk)
        self._check_limits(unconsumed=unconsumed)
        self.running_crc = zlib.crc32(chunk, self.running_crc)
        self.hasher.update(chunk)
        if self.chunks is not None:
            self.chunks.append(chunk)

    def finalize(self) -> StreamedEntryResult:
        self._check_limits()
        if self.actual_bytes != self.info.file_size:
            raise SecurityError(
                "zip_bomb_or_budget_exceeded",
                f"Member '{self.norm_name}' actual size {self.actual_bytes} != declared "
                f"{self.info.file_size}",
            )
        if self.compressed_consumed != self.info.compress_size:
            raise SecurityError(
                "zip_bomb_or_budget_exceeded",
                f"Member '{self.norm_name}' compressed size {self.compressed_consumed} "
                f"!= declared {self.info.compress_size}",
            )
        if (self.running_crc & 0xFFFFFFFF) != self.info.CRC:
            raise SecurityError(
                "corrupt_or_empty_archive",
                f"CRC mismatch for ZIP member '{self.norm_name}'",
            )
        content = b"".join(self.chunks) if self.chunks is not None else None
        return StreamedEntryResult(
            normalized_name=self.norm_name,
            size_bytes=self.actual_bytes,
            sha256=self.hasher.hexdigest(),
            content=content,
        )

    def _check_limits(self, *, unconsumed: int = 0) -> None:
        if self.actual_bytes > self.limits.max_member_bytes:
            raise SecurityError(
                "zip_bomb_or_budget_exceeded",
                f"Member '{self.norm_name}' exceeded {self.limits.max_member_bytes} bytes",
            )
        if self.actual_bytes > self.info.file_size:
            raise SecurityError(
                "zip_bomb_or_budget_exceeded",
                f"Member '{self.norm_name}' exceeded declared header size",
            )
        if self.actual_bytes > self.limits.ratio_floor_bytes:
            consumed = max(self.compressed_consumed - unconsumed, 1)
            ratio = self.actual_bytes / consumed
            if ratio > self.limits.max_expansion_ratio:
                raise SecurityError(
                    "zip_bomb_or_budget_exceeded",
                    f"Member '{self.norm_name}' expansion ratio {ratio:.1f}x exceeds cap",
                )


def normalize_entry_name(raw_name: str) -> str:
    """Validate and normalize a ZIP member name, rejecting traversal hazards."""
    if not raw_name or "\x00" in raw_name:
        raise SecurityError(
            "unsafe_archive_path",
            "Archive member path is empty or contains NUL bytes",
        )
    if "\\" in raw_name or raw_name.startswith("/"):
        raise SecurityError(
            "unsafe_archive_path",
            f"Archive member '{raw_name}' uses unsafe separator or leading slash",
        )
    if len(raw_name) >= 2 and raw_name[1] == ":":
        raise SecurityError(
            "unsafe_archive_path",
            f"Archive member '{raw_name}' contains Windows drive prefix",
        )
    is_dir = raw_name.endswith("/")
    trimmed = raw_name.rstrip("/")
    if not trimmed or raw_name.endswith("//"):
        raise SecurityError(
            "unsafe_archive_path",
            f"Archive member '{raw_name}' contains empty path segment",
        )
    segments = trimmed.split("/")
    if any(seg in ("", ".", "..") for seg in segments):
        raise SecurityError(
            "unsafe_archive_path",
            f"Archive member '{raw_name}' contains unsafe segment",
        )
    normalized = posixpath.normpath(trimmed)
    if normalized in ("", ".") or normalized.startswith(".."):
        raise SecurityError(
            "unsafe_archive_path",
            f"Archive member '{raw_name}' escapes archive root",
        )
    return f"{normalized}/" if is_dir else normalized


def normalize_and_validate_entries(
    zf: zipfile.ZipFile,
    *,
    max_entries: int,
) -> tuple[ValidatedZipEntry, ...]:
    """Validate entry count, encryption bit, paths, symlinks, and case collisions."""
    infos = zf.infolist()
    if len(infos) > max_entries:
        raise SecurityError(
            "zip_bomb_or_budget_exceeded",
            f"Archive contains {len(infos)} entries exceeding cap {max_entries}",
        )
    if any((info.flag_bits & 0x1) != 0 for info in infos):
        raise SecurityError(
            "locked_or_unsafe",
            "Archive contains password-encrypted member entries",
        )
    validated: list[ValidatedZipEntry] = []
    seen_fold: set[str] = set()
    for info in infos:
        mode = info.external_attr >> 16
        fmt = stat.S_IFMT(mode)
        if fmt == stat.S_IFLNK:
            raise SecurityError(
                "unsafe_archive_symlink",
                f"Archive entry '{info.filename}' is a symbolic link",
            )
        if fmt != 0 and fmt not in (stat.S_IFREG, stat.S_IFDIR):
            raise SecurityError(
                "unsafe_archive_path",
                f"Archive entry '{info.filename}' uses unsafe POSIX file type {oct(fmt)}",
            )
        norm = normalize_entry_name(info.filename)
        folded = unicodedata.normalize("NFC", norm).casefold()
        if folded in seen_fold:
            raise SecurityError(
                "duplicate_case_entry",
                f"Archive has case-colliding member path '{norm}'",
            )
        seen_fold.add(folded)
        validated.append(ValidatedZipEntry(normalized_name=norm, info=info))
    return tuple(validated)


def _seek_local_member_data(fp: IO[bytes], info: zipfile.ZipInfo) -> None:
    if info.header_offset < 0:
        raise SecurityError(
            "corrupt_or_empty_archive",
            f"Negative local header offset for '{info.filename}'",
        )
    try:
        fp.seek(info.header_offset, os.SEEK_SET)
        header = fp.read(_LOCAL_HEADER_STRUCT.size)
    except (OSError, ValueError) as exc:
        raise SecurityError(
            "corrupt_or_empty_archive",
            f"Failed to read local header for '{info.filename}'",
            detail=str(exc),
        ) from exc
    if len(header) != _LOCAL_HEADER_STRUCT.size:
        raise SecurityError(
            "corrupt_or_empty_archive",
            f"Truncated local ZIP header for '{info.filename}'",
        )
    sig, _, flag_bits, _, _, _, _, _, _, fname_len, extra_len = (
        _LOCAL_HEADER_STRUCT.unpack(header)
    )
    if sig != _LOCAL_HEADER_MAGIC:
        raise SecurityError(
            "corrupt_or_empty_archive",
            f"Invalid local ZIP header signature for '{info.filename}'",
        )
    if (flag_bits & 0x1) != 0:
        raise SecurityError(
            "locked_or_unsafe",
            f"Member '{info.filename}' carries local encryption flag",
        )
    try:
        raw_fname = fp.read(fname_len)
        if len(raw_fname) != fname_len:
            raise SecurityError(
                "corrupt_or_empty_archive",
                f"Truncated local ZIP filename for '{info.filename}'",
            )
        if b"\x00" in raw_fname:
            raise SecurityError(
                "unsafe_archive_path",
                f"Archive member '{info.filename}' local header contains NUL byte",
            )
        fp.seek(extra_len, os.SEEK_CUR)
    except (OSError, ValueError) as exc:
        raise SecurityError(
            "corrupt_or_empty_archive",
            f"Failed seeking member payload '{info.filename}'",
            detail=str(exc),
        ) from exc


def _stream_stored(fp: IO[bytes], compress_size: int, acc: _StreamAccumulator) -> None:
    remaining = compress_size
    while remaining > 0:
        chunk = fp.read(min(_CHUNK_BYTES, remaining))
        if not chunk:
            raise SecurityError(
                "corrupt_or_empty_archive",
                "Unexpected EOF reading stored ZIP member",
            )
        remaining -= len(chunk)
        acc.note_compressed(len(chunk))
        acc.emit(chunk)


def _emit_deflate_chunk(
    decomp: object,
    raw: bytes,
    acc: _StreamAccumulator,
) -> bool:
    assert isinstance(decomp, type(zlib.decompressobj()))
    pending = raw
    while True:
        out = decomp.decompress(pending, _CHUNK_BYTES)
        eof = bool(decomp.eof)
        if eof:
            acc.sync_unused(len(decomp.unused_data))
        acc.emit(out, unconsumed=len(decomp.unconsumed_tail))
        pending = decomp.unconsumed_tail
        if eof or not pending:
            return eof


def _stream_deflated(
    fp: IO[bytes], compress_size: int, acc: _StreamAccumulator
) -> None:
    decomp = zlib.decompressobj(-zlib.MAX_WBITS)
    remaining = compress_size
    try:
        while remaining > 0:
            raw = fp.read(min(_CHUNK_BYTES, remaining))
            if not raw:
                raise SecurityError(
                    "corrupt_or_empty_archive",
                    "Unexpected EOF reading deflated ZIP member",
                )
            remaining -= len(raw)
            acc.note_compressed(len(raw))
            if _emit_deflate_chunk(decomp, raw, acc):
                break
        tail = decomp.flush(_CHUNK_BYTES)
        while tail:
            acc.emit(tail)
            tail = decomp.flush(_CHUNK_BYTES)
    except zlib.error as exc:
        raise SecurityError(
            "corrupt_or_empty_archive",
            "Corrupt DEFLATE stream in ZIP member",
            detail=str(exc),
        ) from exc
    if not decomp.eof:
        raise SecurityError(
            "corrupt_or_empty_archive",
            "Truncated DEFLATE stream before member EOF marker",
        )


def _emit_bzip2_chunk(
    decomp: bz2.BZ2Decompressor,
    raw: bytes,
    acc: _StreamAccumulator,
) -> bool:
    pending = raw
    while True:
        out = decomp.decompress(pending, _CHUNK_BYTES)
        eof = bool(decomp.eof)
        if eof:
            acc.sync_unused(len(decomp.unused_data))
        acc.emit(out)
        if eof or decomp.needs_input:
            return eof
        pending = b""


def _stream_bzip2(fp: IO[bytes], compress_size: int, acc: _StreamAccumulator) -> None:
    decomp = bz2.BZ2Decompressor()
    remaining = compress_size
    try:
        while remaining > 0:
            raw = fp.read(min(_CHUNK_BYTES, remaining))
            if not raw:
                raise SecurityError(
                    "corrupt_or_empty_archive",
                    "Unexpected EOF reading bzip2 ZIP member",
                )
            remaining -= len(raw)
            acc.note_compressed(len(raw))
            if _emit_bzip2_chunk(decomp, raw, acc):
                break
    except OSError as exc:
        raise SecurityError(
            "corrupt_or_empty_archive",
            "Corrupt bzip2 stream in ZIP member",
            detail=str(exc),
        ) from exc
    if not decomp.eof:
        raise SecurityError(
            "corrupt_or_empty_archive",
            "Truncated bzip2 stream before member EOF marker",
        )


def stream_entry_verified(
    zf: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    *,
    limits: ZipLimits,
    collect_bytes: bool,
) -> StreamedEntryResult:
    """Stream a ZIP member with real-byte bomb, size, and CRC verification."""
    norm = normalize_entry_name(info.filename)
    if info.compress_size < 0 or info.file_size < 0:
        raise SecurityError(
            "corrupt_or_empty_archive",
            f"Negative sizes declared on member '{norm}'",
        )
    fp = zf.fp
    if fp is None:
        raise SecurityError(
            "corrupt_or_empty_archive",
            "ZIP reader has no active backing stream",
        )
    _seek_local_member_data(fp, info)
    acc = _StreamAccumulator(
        norm_name=norm,
        info=info,
        limits=limits,
        collect_bytes=collect_bytes,
        hasher=hashlib.sha256(),
        chunks=[] if collect_bytes else None,
    )
    if info.compress_type == zipfile.ZIP_STORED:
        _stream_stored(fp, info.compress_size, acc)
    elif info.compress_type == zipfile.ZIP_DEFLATED:
        _stream_deflated(fp, info.compress_size, acc)
    elif info.compress_type == zipfile.ZIP_BZIP2:
        _stream_bzip2(fp, info.compress_size, acc)
    else:
        raise SecurityError(
            "corrupt_or_empty_archive",
            f"Unsupported ZIP compression method {info.compress_type}",
        )
    return acc.finalize()


def read_verified_zip_member(
    source: bytes | str | PathLike[str],
    *,
    locator: str,
    expected_sha256: str | None,
    limits: ZipLimits,
) -> bytes:
    """Validate container safety and return bounded, digest-checked member bytes."""
    with open_regular_source(source, max_input_bytes=limits.max_input_bytes) as opened:
        try:
            with zipfile.ZipFile(opened.stream, mode="r") as zf:
                entries = normalize_and_validate_entries(
                    zf, max_entries=limits.max_entries
                )
                norm_locator = normalize_entry_name(locator)
                target = next(
                    (e for e in entries if e.normalized_name == norm_locator),
                    None,
                )
                if target is None:
                    raise SecurityError(
                        "artifact_not_found",
                        f"Archive member '{norm_locator}' not found",
                    )
                result = stream_entry_verified(
                    zf, target.info, limits=limits, collect_bytes=True
                )
        except zipfile.BadZipFile as exc:
            raise SecurityError(
                "corrupt_or_empty_archive",
                "Invalid or corrupt ZIP container",
                detail=str(exc),
            ) from exc
    if result.content is None:
        raise SecurityError(
            "corrupt_or_empty_archive",
            f"No bytes collected for '{locator}'",
        )
    if expected_sha256 is not None and result.sha256 != expected_sha256:
        raise SecurityError(
            "sha256_mismatch",
            f"SHA-256 mismatch for '{locator}'",
        )
    return result.content


def _decode_xml_text_lossy(raw: bytes) -> str:
    encoding = "utf-8"
    offset = 0
    if raw.startswith(b"\xff\xfe\x00\x00"):
        encoding, offset = "utf-32-le", 4
    elif raw.startswith(b"\x00\x00\xfe\xff"):
        encoding, offset = "utf-32-be", 4
    elif raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        encoding = "utf-16"
    elif raw.startswith(b"\xef\xbb\xbf"):
        offset = 3
    elif raw.startswith(b"<\x00\x00\x00") or (
        len(raw) >= 4 and raw[1:4] == b"\x00\x00\x00"
    ):
        encoding = "utf-32-le"
    elif raw.startswith(b"\x00\x00\x00<") or (
        len(raw) >= 4 and raw[:3] == b"\x00\x00\x00"
    ):
        encoding = "utf-32-be"
    elif raw.startswith(b"<\x00") or (len(raw) >= 2 and raw[1:2] == b"\x00"):
        encoding = "utf-16-le"
    elif raw.startswith(b"\x00<") or (len(raw) >= 2 and raw[0:1] == b"\x00"):
        encoding = "utf-16-be"
    return raw[offset:].decode(encoding, errors="ignore")


def classify_pk_container(
    zf: zipfile.ZipFile,
    *,
    max_entries: int,
) -> PkContainerKind:
    """Classify a PK container using stdlib checks (macro indicators checked first)."""
    entries = normalize_and_validate_entries(zf, max_entries=max_entries)
    by_fold: dict[str, ValidatedZipEntry] = {
        entry.normalized_name.casefold(): entry for entry in entries
    }
    if any(
        fold == "vbaproject.bin" or fold.endswith("/vbaproject.bin") for fold in by_fold
    ):
        return "disallowed_macro"
    ct_entry = by_fold.get("[content_types].xml")
    if ct_entry is not None:
        ct_limits = ZipLimits(
            max_entries=max_entries, max_member_bytes=_MACRO_SCAN_BYTES
        )
        ct_res = stream_entry_verified(
            zf, ct_entry.info, limits=ct_limits, collect_bytes=True
        )
        if ct_res.content is not None and _MACRO_CONTENT_TYPES_RE.search(
            _decode_xml_text_lossy(ct_res.content)
        ):
            return "disallowed_macro"
    if "word/document.xml" in by_fold:
        return "docx"
    if "xl/workbook.xml" in by_fold:
        return "xlsx"
    if "ppt/presentation.xml" in by_fold:
        return "pptx"
    return "zip"
