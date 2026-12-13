"""POSIX regular-file and zero-copy byte-source validation helpers."""

from __future__ import annotations

import io
import os
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from os import PathLike
from typing import BinaryIO

from doc_extract._security.error import SecurityError


@dataclass(frozen=True, slots=True)
class OpenedSource:
    """Validated seekable binary stream backed by bytes or a regular file."""

    stream: BinaryIO
    byte_length: int
    from_filesystem: bool


def _coerce_fs_path(path: str | PathLike[str]) -> str:
    try:
        fs_path = os.fspath(path)
    except TypeError as exc:
        raise SecurityError(
            "unsafe_filesystem_path",
            "Invalid filesystem path type",
            detail=f"{type(exc).__name__}: {exc}",
        ) from exc
    if not isinstance(fs_path, str):
        raise SecurityError(
            "unsafe_filesystem_path",
            "Filesystem path must resolve to a string path",
        )
    if "\x00" in fs_path:
        raise SecurityError(
            "unsafe_filesystem_path",
            "Filesystem path contains NUL byte",
        )
    return fs_path


def _open_fd_regular(
    path: str | PathLike[str], *, max_input_bytes: int
) -> OpenedSource:
    fs_path = _coerce_fs_path(path)
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_CLOEXEC", 0)
    )
    try:
        fd = os.open(fs_path, flags)
    except OSError as exc:
        raise SecurityError(
            "unsafe_filesystem_path",
            "Cannot safely open regular file path",
            detail=f"{type(exc).__name__}: {exc}",
        ) from exc
    try:
        st = os.fstat(fd)
    except OSError as exc:
        os.close(fd)
        raise SecurityError(
            "unsafe_filesystem_path",
            "Cannot stat opened file descriptor",
            detail=f"{type(exc).__name__}: {exc}",
        ) from exc
    if not stat.S_ISREG(st.st_mode):
        os.close(fd)
        raise SecurityError(
            "unsafe_filesystem_path",
            "Path does not refer to a regular file",
        )
    if st.st_size > max_input_bytes:
        os.close(fd)
        raise SecurityError(
            "input_size_exceeded",
            f"Input size {st.st_size} exceeds limit {max_input_bytes}",
        )
    try:
        stream: BinaryIO = os.fdopen(fd, "rb", closefd=True)
    except OSError as exc:
        os.close(fd)
        raise SecurityError(
            "unsafe_filesystem_path",
            "Failed to open buffered stream over file descriptor",
            detail=f"{type(exc).__name__}: {exc}",
        ) from exc
    return OpenedSource(stream=stream, byte_length=st.st_size, from_filesystem=True)


@contextmanager
def open_regular_source(
    source: bytes | str | PathLike[str],
    *,
    max_input_bytes: int,
) -> Iterator[OpenedSource]:
    """Validate and yield a seekable stream for ``bytes`` or a regular file path."""
    if max_input_bytes < 0:
        raise ValueError("max_input_bytes must be non-negative")
    if isinstance(source, bytes):
        if len(source) > max_input_bytes:
            raise SecurityError(
                "input_size_exceeded",
                f"Input size {len(source)} exceeds limit {max_input_bytes}",
            )
        opened = OpenedSource(
            stream=io.BytesIO(source),
            byte_length=len(source),
            from_filesystem=False,
        )
    else:
        opened = _open_fd_regular(source, max_input_bytes=max_input_bytes)
    try:
        yield opened
    finally:
        opened.stream.close()
