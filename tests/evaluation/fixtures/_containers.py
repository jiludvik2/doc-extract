"""Deterministic ZIP and GZIP byte-container helpers shared across fixture builders."""

from __future__ import annotations

import functools
import gzip
import io
import threading
import zipfile
from collections.abc import Callable, Sequence

FIXED_ZIP_TIME: tuple[int, int, int, int, int, int] = (2026, 1, 1, 0, 0, 0)

_FIXTURE_BYTES_CACHE: dict[Callable[[], bytes], bytes] = {}
_RAW_BUILDERS: dict[Callable[[], bytes], Callable[[], bytes]] = {}
_CACHE_LOCK = threading.Lock()


def cached_fixture(fn: Callable[[], bytes]) -> Callable[[], bytes]:
    """Cache immutable fixture bytes while tracking the unwrapped raw builder."""

    @functools.wraps(fn)
    def _wrapper() -> bytes:
        cached = _FIXTURE_BYTES_CACHE.get(fn)
        if cached is None:
            built = fn()
            with _CACHE_LOCK:
                cached = _FIXTURE_BYTES_CACHE.setdefault(fn, built)
        return cached

    _RAW_BUILDERS[_wrapper] = fn
    return _wrapper


def build_uncached_fixture_fn(fn: Callable[[], bytes]) -> bytes:
    """Invoke the raw uncached builder behind ``fn`` and seed the shared cache."""
    raw = _RAW_BUILDERS.get(fn, fn)
    built = raw()
    with _CACHE_LOCK:
        _FIXTURE_BYTES_CACHE.setdefault(raw, built)
    return built


def build_cached_fixture_fn(fn: Callable[[], bytes]) -> bytes:
    """Return cached immutable bytes for ``fn``, building once on cache miss."""
    raw = _RAW_BUILDERS.get(fn, fn)
    cached = _FIXTURE_BYTES_CACHE.get(raw)
    if cached is None:
        built = raw()
        with _CACHE_LOCK:
            cached = _FIXTURE_BYTES_CACHE.setdefault(raw, built)
    return cached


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
