"""Registry of deterministic synthetic test and benchmark fixtures."""

from __future__ import annotations

from collections.abc import Callable

from tests.evaluation.fixtures._containers import (
    build_cached_fixture_fn,
    build_uncached_fixture_fn,
)
from tests.evaluation.fixtures.archives import ARCHIVE_FIXTURES
from tests.evaluation.fixtures.office import OFFICE_FIXTURES
from tests.evaluation.fixtures.pdf import PDF_FIXTURES
from tests.evaluation.fixtures.web import WEB_FIXTURES

SYNTHETIC_FIXTURE_BUILDERS: dict[str, Callable[[], bytes]] = {
    **ARCHIVE_FIXTURES,
    **PDF_FIXTURES,
    **OFFICE_FIXTURES,
    **WEB_FIXTURES,
}


def build_synthetic_fixture(fixture_key: str, *, use_cache: bool = True) -> bytes:
    """Generate deterministic bytes for ``fixture_key``."""
    builder = SYNTHETIC_FIXTURE_BUILDERS.get(fixture_key)
    if builder is None:
        raise KeyError(f"Unknown synthetic fixture key: {fixture_key}")
    if use_cache:
        return build_cached_fixture_fn(builder)
    return build_uncached_fixture_fn(builder)


def list_synthetic_fixture_keys() -> tuple[str, ...]:
    """Return sorted registered synthetic fixture keys."""
    return tuple(sorted(SYNTHETIC_FIXTURE_BUILDERS))
