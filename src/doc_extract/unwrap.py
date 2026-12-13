"""Standalone bounded single-layer compression unwrapper."""

from __future__ import annotations

import bz2
import lzma
import posixpath
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from os import PathLike
from typing import BinaryIO, Literal, TypeAlias, assert_never

from doc_extract._security.error import SecurityError, SecurityErrorCode
from doc_extract._security.fs import open_regular_source

WrapperKind: TypeAlias = Literal["gzip", "bz2", "xz"]

UnwrapErrorCode: TypeAlias = Literal[
    "unsafe_filesystem_path",
    "input_size_exceeded",
    "compression_budget_exceeded",
    "corrupt_or_empty_archive",
    "nested_compression",
]

_CHUNK_BYTES = 65_536
_WRAPPER_SUFFIXES: dict[WrapperKind, tuple[str, ...]] = {
    "gzip": (".gz", ".gzip"),
    "bz2": (".bz2", ".bzip2"),
    "xz": (".xz",),
}
_WRAPPER_MIMES: dict[WrapperKind, frozenset[str]] = {
    "gzip": frozenset({"application/gzip", "application/x-gzip"}),
    "bz2": frozenset({"application/x-bzip2", "application/bzip2"}),
    "xz": frozenset({"application/x-xz", "application/xz"}),
}


@dataclass(frozen=True, slots=True)
class UnwrapFailure:
    """Typed terminal failure returned by ``unwrap_single_layer``."""

    error_code: UnwrapErrorCode
    reason: str
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class UnwrapOptions:
    """Bounds governing single-layer stream decompression."""

    max_input_bytes: int = 512 * 1024 * 1024
    max_compressed_bytes: int = 64 * 1024 * 1024
    max_decompressed_bytes: int = 64 * 1024 * 1024
    max_expansion_ratio: float = 100.0
    ratio_floor_bytes: int = 1024 * 1024


@dataclass(frozen=True, slots=True)
class UnwrapResult:
    """Result of single-layer unwrap (passthrough when input is uncompressed)."""

    payload: bytes | str | PathLike[str]
    wrapper: WrapperKind | None
    remaining_hint: str | None
    compression_notice: str | None = None


@dataclass(slots=True)
class _BudgetedCollector:
    compressed_bytes: int
    options: UnwrapOptions
    chunks: list[bytes]
    total_bytes: int = 0

    def add(self, data: bytes) -> UnwrapFailure | None:
        if not data:
            return None
        self.total_bytes += len(data)
        if self.total_bytes > self.options.max_decompressed_bytes:
            return UnwrapFailure(
                "compression_budget_exceeded",
                f"Decompressed output exceeded {self.options.max_decompressed_bytes} bytes",
            )
        if self.total_bytes > self.options.ratio_floor_bytes:
            ratio = self.total_bytes / max(self.compressed_bytes, 1)
            if ratio > self.options.max_expansion_ratio:
                return UnwrapFailure(
                    "compression_budget_exceeded",
                    f"Decompression ratio {ratio:.1f}x exceeded cap "
                    f"{self.options.max_expansion_ratio:.1f}x",
                )
        self.chunks.append(data)
        return None


def _map_security_error(
    code: SecurityErrorCode, reason: str, detail: str | None
) -> UnwrapFailure:
    match code:
        case "unsafe_filesystem_path":
            return UnwrapFailure("unsafe_filesystem_path", reason, detail)
        case "input_size_exceeded":
            return UnwrapFailure("input_size_exceeded", reason, detail)
        case "zip_bomb_or_budget_exceeded":
            return UnwrapFailure("compression_budget_exceeded", reason, detail)
        case (
            "unsafe_archive_path"
            | "unsafe_archive_symlink"
            | "duplicate_case_entry"
            | "locked_or_unsafe"
            | "artifact_not_found"
            | "sha256_mismatch"
            | "corrupt_or_empty_archive"
            | "forbidden_xml_doctype"
        ):
            return UnwrapFailure("corrupt_or_empty_archive", reason, detail)
        case _:
            assert_never(code)


def _detect_wrapper(prefix: bytes) -> WrapperKind | None:
    if prefix.startswith(b"\x1f\x8b"):
        return "gzip"
    if prefix.startswith(b"BZh"):
        return "bz2"
    if prefix.startswith(b"\xfd7zXZ\x00"):
        return "xz"
    return None


def _strip_wrapper_hint(declared_hint: str | None, wrapper: WrapperKind) -> str | None:
    if declared_hint is None:
        return None
    cleaned = declared_hint.strip()
    if not cleaned:
        return None
    mime_part = cleaned.split(";", 1)[0].strip().lower()
    if mime_part in _WRAPPER_MIMES[wrapper]:
        return None
    lower = cleaned.lower()
    for suffix in _WRAPPER_SUFFIXES[wrapper]:
        if lower.endswith(suffix):
            stem = cleaned[: -len(suffix)]
            if not stem:
                return None
            basename = posixpath.basename(stem.replace("\\", "/"))
            return stem if "." in basename else None
    return cleaned


def _check_trailing(stream: BinaryIO, unused_data: bytes) -> UnwrapFailure | None:
    trailing = unused_data + stream.read(16)
    if not trailing:
        return None
    if _detect_wrapper(trailing) is not None:
        return UnwrapFailure(
            "nested_compression",
            "Compressed stream contains chained or multi-member compression layers",
        )
    return UnwrapFailure(
        "corrupt_or_empty_archive",
        "Trailing unexpected bytes after compressed stream",
    )


def _decompress_gzip(
    stream: BinaryIO, collector: _BudgetedCollector
) -> UnwrapFailure | None:
    decomp = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        while not decomp.eof:
            raw = stream.read(_CHUNK_BYTES)
            if not raw:
                break
            err = collector.add(decomp.decompress(raw, _CHUNK_BYTES))
            if err is not None:
                return err
            while decomp.unconsumed_tail and not decomp.eof:
                err = collector.add(
                    decomp.decompress(decomp.unconsumed_tail, _CHUNK_BYTES)
                )
                if err is not None:
                    return err
        tail = decomp.flush(_CHUNK_BYTES)
        while tail:
            err = collector.add(tail)
            if err is not None:
                return err
            tail = decomp.flush(_CHUNK_BYTES)
    except zlib.error as exc:
        return UnwrapFailure(
            "corrupt_or_empty_archive", "Corrupt gzip stream", detail=str(exc)
        )
    if not decomp.eof:
        return UnwrapFailure("corrupt_or_empty_archive", "Truncated gzip stream")
    return _check_trailing(stream, decomp.unused_data)


def _decompress_block_stream(
    stream: BinaryIO,
    collector: _BudgetedCollector,
    factory: Callable[[], bz2.BZ2Decompressor | lzma.LZMADecompressor],
    label: str,
) -> UnwrapFailure | None:
    decomp = factory()
    try:
        while not decomp.eof:
            raw = stream.read(_CHUNK_BYTES)
            if not raw:
                break
            err = collector.add(decomp.decompress(raw, _CHUNK_BYTES))
            if err is not None:
                return err
            while not decomp.needs_input and not decomp.eof:
                err = collector.add(decomp.decompress(b"", _CHUNK_BYTES))
                if err is not None:
                    return err
    except (OSError, lzma.LZMAError) as exc:
        return UnwrapFailure(
            "corrupt_or_empty_archive",
            f"Corrupt {label} stream",
            detail=str(exc),
        )
    if not decomp.eof:
        return UnwrapFailure("corrupt_or_empty_archive", f"Truncated {label} stream")
    return _check_trailing(stream, decomp.unused_data)


def _run_unwrap(
    stream: BinaryIO,
    byte_length: int,
    wrapper: WrapperKind,
    options: UnwrapOptions,
) -> bytes | UnwrapFailure:
    if byte_length > options.max_compressed_bytes:
        return UnwrapFailure(
            "compression_budget_exceeded",
            f"Compressed size {byte_length} exceeds limit {options.max_compressed_bytes}",
        )
    stream.seek(0)
    collector = _BudgetedCollector(
        compressed_bytes=byte_length, options=options, chunks=[]
    )
    if wrapper == "gzip":
        failure = _decompress_gzip(stream, collector)
    elif wrapper == "bz2":
        failure = _decompress_block_stream(
            stream, collector, bz2.BZ2Decompressor, "bz2"
        )
    else:
        failure = _decompress_block_stream(
            stream, collector, lzma.LZMADecompressor, "xz"
        )
    if failure is not None:
        return failure
    payload = b"".join(collector.chunks)
    if _detect_wrapper(payload[:16]) is not None:
        return UnwrapFailure(
            "nested_compression",
            "Nested compression wrapper detected in unwrapped output",
        )
    return payload


def unwrap_single_layer(
    source: bytes | str | PathLike[str],
    *,
    declared_hint: str | None = None,
    options: UnwrapOptions | None = None,
) -> UnwrapResult | UnwrapFailure:
    """Decompress at most one bounded wrapper layer or pass through uncompressed input."""
    opts = options if options is not None else UnwrapOptions()
    try:
        with open_regular_source(
            source, max_input_bytes=opts.max_input_bytes
        ) as opened:
            wrapper = _detect_wrapper(opened.stream.read(16))
            if wrapper is None:
                return UnwrapResult(
                    payload=source,
                    wrapper=None,
                    remaining_hint=declared_hint,
                    compression_notice=None,
                )
            unwrapped = _run_unwrap(opened.stream, opened.byte_length, wrapper, opts)
    except SecurityError as exc:
        return _map_security_error(exc.code, exc.reason, exc.detail)
    if isinstance(unwrapped, UnwrapFailure):
        return unwrapped
    return UnwrapResult(
        payload=unwrapped,
        wrapper=wrapper,
        remaining_hint=_strip_wrapper_hint(declared_hint, wrapper),
        compression_notice=wrapper,
    )
