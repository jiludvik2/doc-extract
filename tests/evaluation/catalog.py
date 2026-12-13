"""Combined evaluation suite catalog and typed filtering helpers."""

from __future__ import annotations

from tests.evaluation.catalog_real_world import REAL_WORLD_CASES as REAL_WORLD_CASES
from tests.evaluation.catalog_technical import (
    TECHNICAL_FEATURE_CASES as TECHNICAL_FEATURE_CASES,
)
from tests.evaluation.models import CaseKind, EvaluationCase, FormatKind, TechDecisionId

__all__ = [
    "ALL_CASES",
    "REAL_WORLD_CASES",
    "TECHNICAL_FEATURE_CASES",
    "cases_for_decision",
    "cases_for_format",
    "cases_for_kind",
    "cases_for_requirement",
]

ALL_CASES: tuple[EvaluationCase, ...] = (*TECHNICAL_FEATURE_CASES, *REAL_WORLD_CASES)


def cases_for_decision(decision: TechDecisionId) -> tuple[EvaluationCase, ...]:
    """Return cases discriminating or constraining ``decision``."""
    return tuple(c for c in ALL_CASES if decision in c.decisions)


def cases_for_format(format_kind: FormatKind) -> tuple[EvaluationCase, ...]:
    """Return cases targeting ``format_kind``."""
    return tuple(c for c in ALL_CASES if c.format_kind == format_kind)


def cases_for_kind(kind: CaseKind) -> tuple[EvaluationCase, ...]:
    """Return cases belonging to evaluation category ``kind``."""
    return tuple(c for c in ALL_CASES if c.kind == kind)


def cases_for_requirement(req_id: str) -> tuple[EvaluationCase, ...]:
    """Return cases verifying requirement ``req_id``."""
    return tuple(c for c in ALL_CASES if req_id in c.requirements)
