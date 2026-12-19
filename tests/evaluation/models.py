"""Typed evaluation models, case specs, and adapter protocol for ``doc-extract``."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Protocol

CaseKind = Literal[
    "technical_feature",
    "security_boundary",
    "real_world_fidelity",
    "performance_scale",
]

FormatKind = Literal[
    "pdf",
    "html",
    "ixbrl",
    "docx",
    "xlsx",
    "pptx",
    "xml",
    "text",
    "zip",
    "gzip",
    "unsupported_archive",
    "legacy_binary",
]

TechDecisionId = Literal[
    "TD-1-PDF",
    "TD-2-HTML",
    "TD-3-DOCX",
    "TD-4-XLSX",
    "TD-5-PPTX",
    "TD-6-ARCHIVE-XML",
    "TD-7-SERIALIZATION",
]

ExpectedOutcome = Literal[
    "usable",
    "partial",
    "needs_ocr",
    "needs_render",
    "failure",
]

FactCheckKind = Literal[
    "contains_all",
    "ordered_sequence",
    "forbids",
    "unique_occurrence",
    "page_contains",
    "metadata_equals",
    "gap_present",
    "artifact_present",
    "fact_overlay",
]

CorpusEnvVar = Literal[
    "LLM_QUANT_FACTORY_ROOT",
    "FUNDING_DATA_ROOT",
    "DECK_BUILDER2_ROOT",
    "MARKET_DATA_ROOT",
    "SIGNAL_WORKS_CORPUS_ROOT",
]


@dataclass(frozen=True)
class SyntheticFixtureSpec:
    """Self-contained synthetic payload referenced by deterministic generator key."""

    fixture_key: str
    kind: Literal["synthetic"] = "synthetic"
    declared_hint: str | None = None
    escalation_policy: Literal["fail_on_unusable", "signal_external_needs"] = (
        "signal_external_needs"
    )
    allow_empty_static: bool = False
    allow_standalone_xml: bool = True


@dataclass(frozen=True)
class LocalCorpusRef:
    """SHA-256-verified local real-world corpus file located via environment variable."""

    env_var: CorpusEnvVar
    relative_path: str
    expected_bytes: int
    sha256: str
    kind: Literal["local_corpus"] = "local_corpus"
    declared_hint: str | None = None
    escalation_policy: Literal["fail_on_unusable", "signal_external_needs"] = (
        "signal_external_needs"
    )
    allow_empty_static: bool = False


InputSource = SyntheticFixtureSpec | LocalCorpusRef


@dataclass(frozen=True)
class FactCheck:
    """Deterministic assertion checked against a candidate extraction output."""

    check_id: str
    kind: FactCheckKind
    values: tuple[str, ...]
    scope: str | None = None
    description: str = ""


@dataclass(frozen=True)
class MemberRetrievalSpec:
    """Second-hop member byte retrieval assertion attached to an evaluation case."""

    artifact_path: str
    expected_status: Literal["ok", "failure"]
    expected_sha256: str | None = None
    expected_error_code: str | None = None


@dataclass(frozen=True)
class MemberRetrievalOutput:
    """Result of caller-invoked single-hop member byte retrieval (SC-37)."""

    status: Literal["ok", "failure"]
    member_bytes: bytes = b""
    error_code: str | None = None


@dataclass(frozen=True)
class PerfBudget:
    """Resource and repeatability envelope for a single evaluation case."""

    max_wall_ms: float | None = None
    max_peak_heap_mib: float | None = None
    max_output_bytes: int | None = None
    max_decoded_bytes: int | None = None
    min_repeat_runs: int = 2


@dataclass(frozen=True)
class EvaluationCase:
    """Single specification linking requirements, scenarios, decision, and checks."""

    case_id: str
    title: str
    kind: CaseKind
    format_kind: FormatKind
    source: InputSource
    requirements: tuple[str, ...]
    scenarios: tuple[str, ...]
    decisions: tuple[TechDecisionId, ...]
    expected_outcome: ExpectedOutcome
    checks: tuple[FactCheck, ...]
    budget: PerfBudget
    source_repo: str
    member_checks: tuple[MemberRetrievalSpec, ...] = ()
    notes: str = ""


@dataclass(frozen=True)
class CandidateOutput:
    """Normalized extraction output returned by a ``CandidateAdapter``."""

    outcome: ExpectedOutcome
    primary_text: str
    page_texts: dict[int, str] = field(default_factory=dict)
    metadata: dict[str, str] = field(default_factory=dict)
    gap_codes: tuple[str, ...] = ()
    artifact_paths: tuple[str, ...] = ()
    fact_tokens: tuple[str, ...] = ()
    decoded_bytes: int = 0
    error_code: str | None = None


class CandidateAdapter(Protocol):
    """Protocol implemented by backend candidates evaluated against the suite."""

    name: str

    def extract(self, payload: bytes, *, case: EvaluationCase) -> CandidateOutput:
        """Run offline extraction on ``payload`` governed by ``case`` settings."""
        ...

    def extract_member(
        self,
        payload: bytes,
        *,
        artifact_path: str,
        case: EvaluationCase,
    ) -> MemberRetrievalOutput:
        """Retrieve bounded bytes for a single hop-1 ``EmbeddedArtifact`` path."""
        ...


@dataclass(frozen=True)
class CheckOutcome:
    """Result of evaluating a single ``FactCheck``."""

    check_id: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class CaseEvaluation:
    """Measured accuracy, determinism, and resource result for one case and adapter."""

    case_id: str
    adapter_name: str
    status: Literal["passed", "failed", "unavailable"]
    outcome_matched: bool
    checks_passed: int
    checks_total: int
    repeat_deterministic: bool
    wall_ms_median: float
    wall_ms_min: float
    wall_ms_max: float
    cpu_ms_median: float
    peak_kib: int
    output_bytes: int
    budget_violations: tuple[str, ...]
    check_outcomes: tuple[CheckOutcome, ...]
    detail: str = ""


@dataclass(frozen=True)
class CorpusVerificationItem:
    """Verification status of one ``LocalCorpusRef`` file on disk."""

    case_id: str
    env_var: CorpusEnvVar
    relative_path: str
    status: Literal[
        "ok", "missing_env", "missing_file", "size_mismatch", "hash_mismatch"
    ]
    detail: str
