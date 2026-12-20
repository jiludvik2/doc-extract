"""Offline evaluation, determinism, and alternating benchmark runner."""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import os
import statistics
import time
import tracemalloc
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal, assert_never

from tests.evaluation.catalog import (
    ALL_CASES,
    REAL_WORLD_CASES,
    TECHNICAL_FEATURE_CASES,
)
from tests.evaluation.fixtures import build_synthetic_fixture
from tests.evaluation.models import (
    CandidateAdapter,
    CandidateOutput,
    CaseEvaluation,
    CheckOutcome,
    CorpusVerificationItem,
    EvaluationCase,
    FactCheck,
    LocalCorpusRef,
    MemberRetrievalSpec,
    PerfBudget,
    SyntheticFixtureSpec,
)

CorpusStatus = Literal[
    "ok",
    "missing_env",
    "missing_file",
    "size_mismatch",
    "hash_mismatch",
]


def _normalize_ws(text: str) -> str:
    return " ".join(text.split())


def _contains_token(haystack: str, needle: str) -> bool:
    if "\n" in needle or "\t" in needle:
        return needle in haystack
    if needle in haystack:
        return True
    return _normalize_ws(needle) in _normalize_ws(haystack)


def _resolve_scope_text(
    output: CandidateOutput, scope: str | None
) -> tuple[str | None, str]:
    if scope is None:
        return output.primary_text, ""
    if scope.startswith("page:"):
        raw_pno = scope.split(":", 1)[1]
        try:
            pno = int(raw_pno)
        except ValueError:
            return None, f"invalid page scope: {scope}"
        if pno not in output.page_texts:
            return None, f"missing page {pno} in output.page_texts"
        return output.page_texts[pno], ""
    if scope not in output.metadata:
        return None, f"missing scope {scope!r} in output.metadata"
    return output.metadata[scope], ""


def _inspect_local_ref(
    ref: LocalCorpusRef,
    env: Mapping[str, str],
) -> tuple[Path | None, CorpusStatus, str]:
    root = env.get(ref.env_var)
    if not root:
        return None, "missing_env", f"missing_env:{ref.env_var}"
    path = Path(root) / ref.relative_path
    if not path.is_file():
        return None, "missing_file", f"missing_file:{ref.relative_path}"
    size = path.stat().st_size
    if size != ref.expected_bytes:
        return None, "size_mismatch", f"size_mismatch:{size}!={ref.expected_bytes}"
    with path.open("rb") as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    if digest != ref.sha256:
        return None, "hash_mismatch", f"hash_mismatch:{digest}!={ref.sha256}"
    return path, "ok", "ok"


def resolve_case_bytes(
    case: EvaluationCase,
    *,
    env: Mapping[str, str] | None = None,
) -> tuple[bytes | None, str]:
    """Resolve payload bytes for ``case`` and verify SHA-256 on local corpus refs."""
    active_env = os.environ if env is None else env
    match case.source:
        case SyntheticFixtureSpec(fixture_key=key):
            return build_synthetic_fixture(key), "ok"
        case LocalCorpusRef() as ref:
            path, _, detail = _inspect_local_ref(ref, active_env)
            if path is None:
                return None, detail
            return path.read_bytes(), "ok"
        case _ as unreachable:
            assert_never(unreachable)


def verify_local_corpora(
    cases: Sequence[EvaluationCase],
    *,
    env: Mapping[str, str] | None = None,
) -> tuple[CorpusVerificationItem, ...]:
    """Verify existence, size, and SHA-256 digest of all local corpus references."""
    active_env = os.environ if env is None else env
    items: list[CorpusVerificationItem] = []
    for case in cases:
        if not isinstance(case.source, LocalCorpusRef):
            continue
        ref = case.source
        _, item_status, status_detail = _inspect_local_ref(ref, active_env)
        items.append(
            CorpusVerificationItem(
                case_id=case.case_id,
                env_var=ref.env_var,
                relative_path=ref.relative_path,
                status=item_status,
                detail=status_detail,
            )
        )
    return tuple(items)


def _check_contains_all(output: CandidateOutput, check: FactCheck) -> CheckOutcome:
    haystack, err = _resolve_scope_text(output, check.scope)
    if haystack is None:
        return CheckOutcome(check.check_id, False, err)
    missing = [tok for tok in check.values if not _contains_token(haystack, tok)]
    if missing:
        return CheckOutcome(check.check_id, False, f"missing: {missing}")
    return CheckOutcome(check.check_id, True, "ok")


def _check_ordered_sequence(output: CandidateOutput, check: FactCheck) -> CheckOutcome:
    haystack, err = _resolve_scope_text(output, check.scope)
    if haystack is None:
        return CheckOutcome(check.check_id, False, err)
    norm_hay = _normalize_ws(haystack)
    pos = 0
    for token in check.values:
        norm_tok = _normalize_ws(token)
        found = norm_hay.find(norm_tok, pos)
        if found < 0:
            return CheckOutcome(
                check.check_id, False, f"out_of_order_or_missing: {token}"
            )
        pos = found + len(norm_tok)
    return CheckOutcome(check.check_id, True, "ok")


def _check_forbids(output: CandidateOutput, check: FactCheck) -> CheckOutcome:
    haystack, err = _resolve_scope_text(output, check.scope)
    if haystack is None:
        return CheckOutcome(check.check_id, False, err)
    present = [tok for tok in check.values if _contains_token(haystack, tok)]
    if present:
        return CheckOutcome(check.check_id, False, f"forbidden_present: {present}")
    return CheckOutcome(check.check_id, True, "ok")


def _check_unique_occurrence(output: CandidateOutput, check: FactCheck) -> CheckOutcome:
    haystack, err = _resolve_scope_text(output, check.scope)
    if haystack is None:
        return CheckOutcome(check.check_id, False, err)
    norm_hay = _normalize_ws(haystack)
    bad = [
        f"{tok} (count={norm_hay.count(_normalize_ws(tok))})"
        for tok in check.values
        if norm_hay.count(_normalize_ws(tok)) != 1
    ]
    if bad:
        return CheckOutcome(
            check.check_id, False, f"expected exact single occurrence: {bad}"
        )
    return CheckOutcome(check.check_id, True, "ok")


def _check_page_contains(output: CandidateOutput, check: FactCheck) -> CheckOutcome:
    if check.scope is None:
        return CheckOutcome(
            check.check_id, False, "page_contains requires integer scope"
        )
    try:
        page_num = int(check.scope)
    except ValueError:
        return CheckOutcome(check.check_id, False, f"invalid page scope: {check.scope}")
    page_text = output.page_texts.get(page_num, "")
    missing = [tok for tok in check.values if not _contains_token(page_text, tok)]
    if missing:
        return CheckOutcome(
            check.check_id, False, f"page {page_num} missing: {missing}"
        )
    return CheckOutcome(check.check_id, True, "ok")


def _check_metadata_equals(output: CandidateOutput, check: FactCheck) -> CheckOutcome:
    if check.scope is None or len(check.values) != 1:
        return CheckOutcome(
            check.check_id, False, "metadata_equals requires key and 1 value"
        )
    actual = output.metadata.get(check.scope)
    expected = check.values[0]
    if actual != expected:
        return CheckOutcome(
            check.check_id, False, f"{check.scope}={actual!r} != {expected!r}"
        )
    return CheckOutcome(check.check_id, True, "ok")


def _check_tuple_member(
    actual_items: tuple[str, ...],
    check: FactCheck,
    label: str,
) -> CheckOutcome:
    missing = [item for item in check.values if item not in actual_items]
    if missing:
        return CheckOutcome(check.check_id, False, f"missing {label}: {missing}")
    return CheckOutcome(check.check_id, True, "ok")


def _evaluate_single_check(output: CandidateOutput, check: FactCheck) -> CheckOutcome:
    result: CheckOutcome
    match check.kind:
        case "contains_all":
            result = _check_contains_all(output, check)
        case "ordered_sequence":
            result = _check_ordered_sequence(output, check)
        case "forbids":
            result = _check_forbids(output, check)
        case "unique_occurrence":
            result = _check_unique_occurrence(output, check)
        case "page_contains":
            result = _check_page_contains(output, check)
        case "metadata_equals":
            result = _check_metadata_equals(output, check)
        case "gap_present" | "artifact_present" | "fact_overlay":
            fields: dict[str, tuple[tuple[str, ...], str]] = {
                "gap_present": (output.gap_codes, "gaps"),
                "artifact_present": (output.artifact_paths, "artifacts"),
                "fact_overlay": (output.fact_tokens, "fact_overlay"),
            }
            actual_items, label = fields[check.kind]
            result = _check_tuple_member(actual_items, check, label)
        case _ as unreachable:
            assert_never(unreachable)
    return result


def evaluate_fact_checks(
    output: CandidateOutput,
    checks: Sequence[FactCheck],
) -> tuple[CheckOutcome, ...]:
    """Evaluate all ``FactCheck`` assertions against a candidate output."""
    return tuple(_evaluate_single_check(output, check) for check in checks)


def _evaluate_single_member(
    adapter: CandidateAdapter,
    payload: bytes,
    case: EvaluationCase,
    spec: MemberRetrievalSpec,
) -> CheckOutcome:
    check_id = f"member:{spec.artifact_path}"
    res = adapter.extract_member(payload, artifact_path=spec.artifact_path, case=case)
    if res.status != spec.expected_status:
        return CheckOutcome(
            check_id, False, f"status={res.status!r} != {spec.expected_status!r}"
        )
    if spec.expected_status == "ok" and spec.expected_sha256 is not None:
        actual_sha = hashlib.sha256(res.member_bytes).hexdigest()
        if actual_sha != spec.expected_sha256:
            return CheckOutcome(
                check_id, False, f"sha256={actual_sha!r} != {spec.expected_sha256!r}"
            )
    if (
        spec.expected_status == "failure"
        and spec.expected_error_code is not None
        and res.error_code != spec.expected_error_code
    ):
        return CheckOutcome(
            check_id,
            False,
            f"error_code={res.error_code!r} != {spec.expected_error_code!r}",
        )
    return CheckOutcome(check_id, True, "ok")


def evaluate_member_checks(
    adapter: CandidateAdapter,
    payload: bytes,
    case: EvaluationCase,
) -> tuple[CheckOutcome, ...]:
    """Evaluate all second-hop ``MemberRetrievalSpec`` assertions on ``case``."""
    return tuple(
        _evaluate_single_member(adapter, payload, case, spec)
        for spec in case.member_checks
    )


def _output_digest(output: CandidateOutput) -> str:
    payload = {
        "outcome": output.outcome,
        "primary_text": output.primary_text,
        "page_texts": {str(k): output.page_texts[k] for k in sorted(output.page_texts)},
        "metadata": {k: output.metadata[k] for k in sorted(output.metadata)},
        "gap_codes": output.gap_codes,
        "artifact_paths": output.artifact_paths,
        "fact_tokens": output.fact_tokens,
        "decoded_bytes": output.decoded_bytes,
        "error_code": output.error_code,
    }
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _timed_extract(
    adapter: CandidateAdapter,
    payload: bytes,
    case: EvaluationCase,
) -> tuple[CandidateOutput, float, float]:
    t0 = time.perf_counter()
    c0 = time.process_time()
    out = adapter.extract(payload, case=case)
    c1 = time.process_time()
    t1 = time.perf_counter()
    return out, (t1 - t0) * 1000.0, (c1 - c0) * 1000.0


def _probe_peak_kib(
    adapter: CandidateAdapter, payload: bytes, case: EvaluationCase
) -> int:
    was_tracing = tracemalloc.is_tracing()
    if not was_tracing:
        tracemalloc.start()
    try:
        current_before, _ = tracemalloc.get_traced_memory()
        tracemalloc.reset_peak()
        adapter.extract(payload, case=case)
        _, peak_bytes = tracemalloc.get_traced_memory()
        return max(peak_bytes - current_before, 0) // 1024
    finally:
        if not was_tracing:
            tracemalloc.stop()


def _budget_violations(
    budget: PerfBudget,
    *,
    wall_ms_median: float,
    peak_kib: int,
    output_bytes: int,
    decoded_bytes: int,
) -> tuple[str, ...]:
    violations: list[str] = []
    if budget.max_wall_ms is not None and wall_ms_median > budget.max_wall_ms:
        violations.append(f"wall_ms {wall_ms_median:.1f} > {budget.max_wall_ms:.1f}")
    if (
        budget.max_peak_heap_mib is not None
        and (peak_kib / 1024.0) > budget.max_peak_heap_mib
    ):
        violations.append(
            f"peak_mib {peak_kib / 1024.0:.2f} > {budget.max_peak_heap_mib:.2f}"
        )
    if budget.max_output_bytes is not None and output_bytes > budget.max_output_bytes:
        violations.append(f"output_bytes {output_bytes} > {budget.max_output_bytes}")
    if (
        budget.max_decoded_bytes is not None
        and decoded_bytes > budget.max_decoded_bytes
    ):
        violations.append(f"decoded_bytes {decoded_bytes} > {budget.max_decoded_bytes}")
    return tuple(violations)


def _summarize_runs(
    adapter: CandidateAdapter,
    payload: bytes,
    case: EvaluationCase,
    outputs: Sequence[CandidateOutput],
    wall_samples: Sequence[float],
    *,
    cpu_samples: Sequence[float],
    peak_kib: int,
) -> CaseEvaluation:
    first = outputs[0]
    digests = {_output_digest(item) for item in outputs}
    deterministic = len(digests) == 1
    fact_outcomes = evaluate_fact_checks(first, case.checks)
    member_outcomes = evaluate_member_checks(adapter, payload, case)
    all_outcomes = (*fact_outcomes, *member_outcomes)
    checks_passed = sum(1 for item in all_outcomes if item.passed)
    outcome_matched = first.outcome == case.expected_outcome
    output_bytes = len(first.primary_text.encode("utf-8"))
    wall_med = statistics.median(wall_samples)
    violations = _budget_violations(
        case.budget,
        wall_ms_median=wall_med,
        peak_kib=peak_kib,
        output_bytes=output_bytes,
        decoded_bytes=first.decoded_bytes,
    )
    passed = (
        outcome_matched
        and checks_passed == len(all_outcomes)
        and deterministic
        and not violations
    )
    return CaseEvaluation(
        case_id=case.case_id,
        adapter_name=adapter.name,
        status="passed" if passed else "failed",
        outcome_matched=outcome_matched,
        checks_passed=checks_passed,
        checks_total=len(all_outcomes),
        repeat_deterministic=deterministic,
        wall_ms_median=wall_med,
        wall_ms_min=min(wall_samples),
        wall_ms_max=max(wall_samples),
        cpu_ms_median=statistics.median(cpu_samples),
        peak_kib=peak_kib,
        output_bytes=output_bytes,
        budget_violations=violations,
        check_outcomes=all_outcomes,
        detail="" if passed else "assertion, determinism, or budget failure",
    )


def _unavailable_eval(
    adapter_name: str, case: EvaluationCase, detail: str
) -> CaseEvaluation:
    return CaseEvaluation(
        case_id=case.case_id,
        adapter_name=adapter_name,
        status="unavailable",
        outcome_matched=False,
        checks_passed=0,
        checks_total=len(case.checks) + len(case.member_checks),
        repeat_deterministic=False,
        wall_ms_median=0.0,
        wall_ms_min=0.0,
        wall_ms_max=0.0,
        cpu_ms_median=0.0,
        peak_kib=0,
        output_bytes=0,
        budget_violations=(),
        check_outcomes=(),
        detail=detail,
    )


def run_case(
    adapter: CandidateAdapter,
    case: EvaluationCase,
    *,
    runs: int | None = None,
    env: Mapping[str, str] | None = None,
) -> CaseEvaluation:
    """Execute ``case`` on ``adapter`` across repeat runs and one memory probe."""
    payload, status = resolve_case_bytes(case, env=env)
    if payload is None:
        return _unavailable_eval(adapter.name, case, status)
    requested = runs if runs is not None else case.budget.min_repeat_runs
    total_runs = max(requested, case.budget.min_repeat_runs, 1)
    outputs: list[CandidateOutput] = []
    walls: list[float] = []
    cpus: list[float] = []
    for _ in range(total_runs):
        out, wall_ms, cpu_ms = _timed_extract(adapter, payload, case)
        outputs.append(out)
        walls.append(wall_ms)
        cpus.append(cpu_ms)
    peak_kib = _probe_peak_kib(adapter, payload, case)
    return _summarize_runs(
        adapter,
        payload,
        case,
        outputs,
        walls,
        cpu_samples=cpus,
        peak_kib=peak_kib,
    )


def _compare_single_case(
    adapters: Sequence[CandidateAdapter],
    case: EvaluationCase,
    *,
    runs: int,
    env: Mapping[str, str] | None,
) -> dict[str, CaseEvaluation]:
    payload, status = resolve_case_bytes(case, env=env)
    if payload is None:
        return {a.name: _unavailable_eval(a.name, case, status) for a in adapters}
    outputs: dict[str, list[CandidateOutput]] = {a.name: [] for a in adapters}
    walls: dict[str, list[float]] = {a.name: [] for a in adapters}
    cpus: dict[str, list[float]] = {a.name: [] for a in adapters}
    total_runs = max(runs, case.budget.min_repeat_runs, 1)
    for _ in range(total_runs):
        for adapter in adapters:
            out, wall_ms, cpu_ms = _timed_extract(adapter, payload, case)
            outputs[adapter.name].append(out)
            walls[adapter.name].append(wall_ms)
            cpus[adapter.name].append(cpu_ms)
    results: dict[str, CaseEvaluation] = {}
    for adapter in adapters:
        peak_kib = _probe_peak_kib(adapter, payload, case)
        results[adapter.name] = _summarize_runs(
            adapter,
            payload,
            case,
            outputs[adapter.name],
            walls[adapter.name],
            cpu_samples=cpus[adapter.name],
            peak_kib=peak_kib,
        )
    return results


def compare_adapters(
    adapters: Sequence[CandidateAdapter],
    cases: Sequence[EvaluationCase],
    *,
    runs: int = 5,
    env: Mapping[str, str] | None = None,
) -> dict[str, tuple[CaseEvaluation, ...]]:
    """Run interleaved A/B/A/B rounds across ``adapters`` for each case."""
    collected: dict[str, list[CaseEvaluation]] = {a.name: [] for a in adapters}
    for case in cases:
        per_case = _compare_single_case(adapters, case, runs=runs, env=env)
        for adapter in adapters:
            collected[adapter.name].append(per_case[adapter.name])
    return {name: tuple(items) for name, items in collected.items()}


def _build_summary() -> dict[str, object]:
    by_kind = Counter(c.kind for c in ALL_CASES)
    by_format = Counter(c.format_kind for c in ALL_CASES)
    by_decision: Counter[str] = Counter()
    for case in ALL_CASES:
        for decision in case.decisions:
            by_decision[decision] += 1
    synthetic_count = sum(
        1 for c in ALL_CASES if isinstance(c.source, SyntheticFixtureSpec)
    )
    local_count = sum(1 for c in ALL_CASES if isinstance(c.source, LocalCorpusRef))
    return {
        "total_cases": len(ALL_CASES),
        "synthetic_cases": synthetic_count,
        "local_corpus_cases": local_count,
        "by_kind": dict(sorted(by_kind.items())),
        "by_format": dict(sorted(by_format.items())),
        "by_decision": dict(sorted(by_decision.items())),
    }


def _format_failure_details(ev: CaseEvaluation) -> list[str]:
    bad_checks = [
        f"{c.check_id}: {c.detail}" for c in ev.check_outcomes if not c.passed
    ]
    return [
        f"FAIL {ev.case_id} [{ev.status}] outcome_matched={ev.outcome_matched} "
        f"deterministic={ev.repeat_deterministic} budgets={list(ev.budget_violations)} "
        f"checks={bad_checks} detail={ev.detail}"
    ]


def _run_adapter_tier(
    adapter: CandidateAdapter, name: str, cases: Sequence[EvaluationCase]
) -> tuple[dict[str, object], bool]:
    evals = [run_case(adapter, case) for case in cases]
    passed = sum(1 for item in evals if item.status == "passed")
    failed_items = [item for item in evals if item.status != "passed"]
    for bad in failed_items:
        for line in _format_failure_details(bad):
            print(line)
    measured = [item for item in evals if item.status != "unavailable"]
    summary: dict[str, object] = {
        "tier": name,
        "total": len(evals),
        "passed": passed,
        "failed": sum(1 for item in evals if item.status == "failed"),
        "unavailable": sum(1 for item in evals if item.status == "unavailable"),
        "all_deterministic": bool(measured)
        and all(item.repeat_deterministic for item in measured),
        "budget_violation_count": sum(len(item.budget_violations) for item in measured),
        "max_wall_ms": round(
            max((item.wall_ms_median for item in measured), default=0.0), 2
        ),
        "max_peak_mib": round(
            max((item.peak_kib for item in measured), default=0) / 1024.0, 2
        ),
    }
    return summary, not failed_items


def _run_selected_tiers(args: argparse.Namespace) -> int:
    if not (args.run_synthetic or args.run_real_world):
        return 0
    adapter_mod = importlib.import_module("tests.evaluation.adapter")
    adapter: CandidateAdapter = adapter_mod.DocExtractEvaluationAdapter()
    exit_code = 0
    if args.run_synthetic:
        syn_summary, ok_syn = _run_adapter_tier(
            adapter, "synthetic", TECHNICAL_FEATURE_CASES
        )
        print(json.dumps(syn_summary))
        if not ok_syn:
            exit_code = 1
    if args.run_real_world:
        rw_summary, ok_rw = _run_adapter_tier(adapter, "real_world", REAL_WORLD_CASES)
        print(json.dumps(rw_summary))
        if not ok_rw:
            exit_code = 1
    return exit_code


def _main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Evaluation suite verification, corpus checks, and benchmark CLI."
    )
    parser.add_argument(
        "--verify-local-corpora",
        action="store_true",
        help="Verify byte size and SHA-256 of every LocalCorpusRef via env vars.",
    )
    parser.add_argument(
        "--summary",
        action="store_true",
        help="Print JSON summary counts of registered evaluation cases.",
    )
    parser.add_argument(
        "--run-synthetic",
        action="store_true",
        help="Run DocExtractEvaluationAdapter across all Tier-1 synthetic cases.",
    )
    parser.add_argument(
        "--run-real-world",
        action="store_true",
        help="Run DocExtractEvaluationAdapter across all Tier-2 real-world cases.",
    )
    args = parser.parse_args(argv)
    if not (
        args.summary
        or args.verify_local_corpora
        or args.run_synthetic
        or args.run_real_world
    ):
        parser.print_help()
        return 0

    exit_code = 0
    if args.summary:
        print(json.dumps(_build_summary(), indent=2))
    if args.verify_local_corpora:
        items = verify_local_corpora(ALL_CASES)
        counts = Counter(item.status for item in items)
        print(json.dumps({"total": len(items), "counts": dict(sorted(counts.items()))}))
        failures = [item for item in items if item.status != "ok"]
        for fail in failures:
            print(
                f"FAIL {fail.case_id} [{fail.env_var}]: {fail.status} ({fail.detail})"
            )
        if failures:
            exit_code = 1
    tier_rc = _run_selected_tiers(args)
    return 1 if (exit_code or tier_rc) else 0


if __name__ == "__main__":
    raise SystemExit(_main())
