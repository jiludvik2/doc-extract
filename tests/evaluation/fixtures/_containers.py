"""Deterministic ZIP and GZIP byte-container helpers shared across fixture builders."""

from __future__ import annotations

import gzip
import io
import zipfile
from collections.abc import Sequence

FIXED_ZIP_TIME: tuple[int, int, int, int, int, int] = (2026, 1, 1, 0, 0, 0)


def build_zip_bytes(
    entries: Sequence[tuple[str, bytes]],
    *,
    compress_type: int = zipfile.ZIP_DEFLATED,
) -> bytes:
    """Create a byte-deterministic ZIP archive from ``(member_name, data)`` pairs."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w") as archive:
        for member_name, data in entries:
            info = zipfile.ZipInfo(filename=member_name, date_time=FIXED_ZIP_TIME)
            info.compress_type = compress_type
            info.external_attr = 0o644 << 16
            archive.writestr(info, data)
    return buf.getvalue()


def build_gzip_bytes(payload: bytes, *, filename: str = "") -> bytes:
    """Create a byte-deterministic GZIP stream with ``mtime=0``."""
    buf = io.BytesIO()
    with gzip.GzipFile(
        filename=filename,
        mode="wb",
        fileobj=buf,
        compresslevel=9,
        mtime=0,
    ) as gz:
        gz.write(payload)
    return buf.getvalue()
