"""Integrity, fixture-validity, and runner tests for the evaluation suite."""

from __future__ import annotations

import errno
import gzip
import hashlib
import io
import os
import re
import stat
import struct
import sys
import tarfile
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from tests.evaluation.catalog import (
    ALL_CASES,
    REAL_WORLD_CASES,
    TECHNICAL_FEATURE_CASES,
    cases_for_decision,
    cases_for_format,
    cases_for_kind,
    cases_for_requirement,
)
from tests.evaluation.fixtures import (
    build_synthetic_fixture,
    list_synthetic_fixture_keys,
)
from tests.evaluation.fixtures.pdf import PDF_FIXTURES
from tests.evaluation.models import (
    CandidateOutput,
    EvaluationCase,
    ExpectedOutcome,
    FactCheck,
    LocalCorpusRef,
    MemberRetrievalOutput,
    MemberRetrievalSpec,
    PerfBudget,
    SyntheticFixtureSpec,
    TechDecisionId,
)
from tests.evaluation.runner import (
    compare_adapters,
    evaluate_fact_checks,
    evaluate_member_checks,
    run_case,
    verify_local_corpora,
)


def _open_regular_nonblocking(path: Path) -> bool:
    """Return True only when ``path`` opens as an existing regular file without following links."""
    flags = os.O_RDONLY | os.O_NONBLOCK
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        if exc.errno in (errno.ELOOP, errno.ENXIO, errno.ENOENT):
            return False
        raise
    try:
        return stat.S_ISREG(os.fstat(fd).st_mode)
    finally:
        os.close(fd)


def _assert_valid_pdf_xref(raw: bytes) -> None:
    """Verify ``startxref`` points to ``xref`` and every active object offset matches ``N 0 obj``."""
    marker = b"startxref\n"
    idx = raw.rfind(marker)
    assert idx >= 0
    end_idx = raw.find(b"\n%%EOF", idx)
    assert end_idx > idx
    xref_offset = int(raw[idx + len(marker) : end_idx].decode("ascii"))
    assert raw[xref_offset : xref_offset + 5] == b"xref\n"

    xref_block = raw[xref_offset:idx].decode("ascii").splitlines()
    header_parts = xref_block[1].split()
    total_objs = int(header_parts[1])
    entries = xref_block[2 : 2 + total_objs]
    assert len(entries) == total_objs
    assert entries[0].startswith("0000000000 65535 f")
    for obj_num in range(1, total_objs):
        parts = entries[obj_num].split()
        obj_offset = int(parts[0])
        assert parts[2] == "n"
        expected_prefix = f"{obj_num} 0 obj\n".encode("ascii")
        assert raw[obj_offset : obj_offset + len(expected_prefix)] == expected_prefix


@dataclass
class _StubAdapter:
    name: str
    log: list[str] = field(default_factory=list)
    non_deterministic: bool = False
    _call_count: int = 0
    member_payload: bytes = b"Attached terms payload\n"

    def extract(self, payload: bytes, *, case: EvaluationCase) -> CandidateOutput:
        self.log.append(f"{self.name}:{case.case_id}")
        self._call_count += 1
        suffix = f" run={self._call_count}" if self.non_deterministic else ""
        if case.expected_outcome == "usable" and "utf" in case.format_kind:
            text = payload.decode("utf-8", errors="strict") + suffix
        else:
            text = (
                "£125,000.00 principal — verified."
                " 1 Specified Currency: EUR 2 Aggregate Nominal Amount: EUR 25,000,000"
                " ISIN: XS3030091329" + suffix
            )
        return CandidateOutput(
            outcome=case.expected_outcome,
            primary_text=text,
            metadata={
                "plain_reading_order": text,
                "primary_article": text,
                "source_span_sample": text,
            },
            decoded_bytes=len(payload),
        )

    def extract_member(
        self,
        payload: bytes,
        *,
        artifact_path: str,
        case: EvaluationCase,
    ) -> MemberRetrievalOutput:
        _ = (payload, case)
        if artifact_path == "missing.txt":
            return MemberRetrievalOutput(
                status="failure", error_code="artifact_not_found"
            )
        return MemberRetrievalOutput(status="ok", member_bytes=self.member_payload)


def test_full_traceability_across_requirements_scenarios_and_decisions() -> None:
    expected_reqs = {f"REQ-001-{i:03d}" for i in range(1, 15)}
    expected_scs = {f"SC-{i:02d}" for i in range(1, 39)}
    expected_tds: tuple[TechDecisionId, ...] = (
        "TD-1-PDF",
        "TD-2-HTML",
        "TD-3-DOCX",
        "TD-4-XLSX",
        "TD-5-PPTX",
        "TD-6-ARCHIVE-XML",
        "TD-7-SERIALIZATION",
    )
    got_reqs = {req for case in ALL_CASES for req in case.requirements}
    got_scs = {sc for case in ALL_CASES for sc in case.scenarios}
    got_tds = {td for case in ALL_CASES for td in case.decisions}

    assert expected_reqs == got_reqs
    assert expected_scs == got_scs
    assert set(expected_tds) == got_tds
    for req in expected_reqs:
        assert cases_for_requirement(req)
    for td in expected_tds:
        assert cases_for_decision(td)
    assert cases_for_format("pdf")
    assert cases_for_kind("security_boundary")


def test_case_ids_unique_and_zero_orphaned_synthetic_fixtures() -> None:
    ids = [case.case_id for case in ALL_CASES]
    assert len(ids) == len(set(ids))
    assert all(case.case_id.startswith("TF-") for case in TECHNICAL_FEATURE_CASES)
    assert all(case.case_id.startswith("RW-") for case in REAL_WORLD_CASES)
    assert all(
        case.checks or case.member_checks or case.expected_outcome != "usable"
        for case in ALL_CASES
    )

    used_keys = {
        case.source.fixture_key
        for case in TECHNICAL_FEATURE_CASES
        if isinstance(case.source, SyntheticFixtureSpec)
    }
    registered = set(list_synthetic_fixture_keys())
    assert used_keys == registered
    with pytest.raises(KeyError):
        build_synthetic_fixture("nonexistent_fixture_key")


def test_no_hardcoded_local_home_paths_or_unexpected_front_matter() -> None:
    root = Path(__file__).resolve().parents[1]
    spec_doc = root / "docs" / "verification" / "evaluation-suite.md"
    doc_text = spec_doc.read_text(encoding="utf-8")
    assert not doc_text.startswith("---\n")

    forbidden = ("/" + "Users/", "/" + "home/", ":\\Users\\")
    files_to_scan = [
        spec_doc,
        *sorted((root / "tests" / "evaluation").rglob("*.py")),
    ]
    for path in files_to_scan:
        content = path.read_text(encoding="utf-8")
        for marker in forbidden:
            assert marker not in content, f"Hardcoded local path {marker!r} in {path}"


def test_all_synthetic_fixtures_deterministic_and_non_empty() -> None:
    keys = list_synthetic_fixture_keys()
    # Run two genuinely uncached builds per fixture in parallel (zlib releases GIL).
    work_items = [(key, run_idx) for key in keys for run_idx in (0, 1)]
    max_workers = min(8, os.cpu_count() or 4)

    def _build_uncached(item: tuple[str, int]) -> tuple[str, int, bytes]:
        key, run_idx = item
        return key, run_idx, build_synthetic_fixture(key, use_cache=False)

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        results = list(pool.map(_build_uncached, work_items))

    built: dict[tuple[str, int], bytes] = {
        (key, run_idx): payload for key, run_idx, payload in results
    }
    for key in keys:
        first = built[(key, 0)]
        second = built[(key, 1)]
        assert first
        assert first == second


def test_synthetic_pdf_xref_and_encryption_contracts() -> None:
    for pdf_key in PDF_FIXTURES:
        raw = build_synthetic_fixture(pdf_key)
        assert raw.startswith(b"%PDF-1.4\n")
        assert raw.endswith(b"%%EOF\n")
        if pdf_key == "pdf_zero_page_tiny":
            assert len(raw) == 69
        else:
            _assert_valid_pdf_xref(raw)

    inner_gz_pdf = gzip.decompress(build_synthetic_fixture("gz_single_pdf"))
    _assert_valid_pdf_xref(inner_gz_pdf)
    assert b"/Encrypt" in inner_gz_pdf

    with zipfile.ZipFile(
        io.BytesIO(build_synthetic_fixture("zip_general_multi"))
    ) as zf:
        _assert_valid_pdf_xref(zf.read("docs/pricing.pdf"))

    owner_pdf = build_synthetic_fixture("pdf_owner_encrypted")
    locked_pdf = build_synthetic_fixture("pdf_user_locked")
    assert b"/V 1/R 2/Length 40" in owner_pdf
    assert b"/V 1/R 2/Length 40" in locked_pdf
    # Same plain text & user/owner setup still differ in encrypted stream / keys
    assert owner_pdf != locked_pdf

    bomb_pdf = build_synthetic_fixture("pdf_flate_bomb_65mib")
    start = bomb_pdf.find(b"stream\n") + len(b"stream\n")
    end = bomb_pdf.find(b"\nendstream", start)
    assert len(zlib.decompress(bomb_pdf[start:end])) == 65 * 1024 * 1024

    ar_stmt_pdf = build_synthetic_fixture("pdf_annual_report_statements")
    assert b"/Count 2" in ar_stmt_pdf

    ar_charts_pdf = build_synthetic_fixture("pdf_annual_report_figures_and_charts")
    assert b"/Count 2" in ar_charts_pdf
    assert b"/ImChart" in ar_charts_pdf
    assert b"/DCTDecode" in ar_charts_pdf

    issb_pdf = build_synthetic_fixture("pdf_issb_sustainability_report")
    assert b"/Count 2" in issb_pdf
    assert b"/ImChart" in issb_pdf
    assert b"/DCTDecode" in issb_pdf


def test_synthetic_archives_and_ooxml_structural_contracts() -> None:
    for key in (
        "zip_general_multi",
        "zip_esef_canonical",
        "zip_zero_entry",
        "zip_case_collision",
        "zip_boe_gilt_multi_epoch",
        "macro_xlsm",
        "docx_two_sections_inverted_headers",
        "docx_tracked_revisions",
        "docx_alternate_content_and_separators",
        "docx_embedded_xlsx",
        "docx_field_codes_lists_endnotes_media",
        "xlsx_swapped_book_a",
        "xlsx_swapped_book_b",
        "xlsx_date_epochs",
        "xlsx_date_epoch_1904",
        "xlsx_visibility_and_comments",
        "xlsx_inflated_dimension_and_labels",
        "xlsx_issb_esg_databook",
        "xlsx_scale_5000_rows",
        "xlsx_boe_spot_curve_sparse_and_hidden",
        "xlsx_boe_spot_curve_scale",
        "pptx_slides_hidden_labels_stale_meta",
        "pptx_zero_slide_master",
        "pptx_chart_and_smartart",
    ):
        with zipfile.ZipFile(io.BytesIO(build_synthetic_fixture(key))) as zf:
            names = zf.namelist()
            assert len(names) == len(set(names)), f"Duplicate ZIP names in {key}"
            assert zf.testzip() is None

    with zipfile.ZipFile(
        io.BytesIO(build_synthetic_fixture("xlsx_inflated_dimension_and_labels"))
    ) as zf:
        assert b"docMetadata/LabelInfo.xml" in zf.read("_rels/.rels")

    with zipfile.ZipFile(
        io.BytesIO(build_synthetic_fixture("docx_alternate_content_and_separators"))
    ) as zf:
        assert b"SeparatorBoilerplateMustDrop" in zf.read("word/footnotes.xml")

    with zipfile.ZipFile(
        io.BytesIO(build_synthetic_fixture("xlsx_issb_esg_databook"))
    ) as zf:
        assert b'state="hidden"' in zf.read("xl/workbook.xml")
        assert b"IFRS S2 29(a)(i)(1)" in zf.read("xl/worksheets/sheet1.xml")

    with zipfile.ZipFile(
        io.BytesIO(build_synthetic_fixture("xlsx_boe_spot_curve_sparse_and_hidden"))
    ) as zf:
        assert b'state="hidden"' in zf.read("xl/workbook.xml")

    with zipfile.ZipFile(
        io.BytesIO(build_synthetic_fixture("zip_boe_gilt_multi_epoch"))
    ) as zf:
        assert "glcnominalddata 2025 to present.xlsx" in zf.namelist()

    ixbrl_issb = build_synthetic_fixture("ixbrl_issb_sustainability")
    assert b'continuedAt="s2-cont-1"' in ixbrl_issb
    assert b'id="s2-cont-1"' in ixbrl_issb
    assert b"ixt:fixed-zero" in ixbrl_issb
    assert b"HiddenSustainabilityTaxonomyToken" in ixbrl_issb

    raw_bomb = build_synthetic_fixture("zip_forged_bomb")
    with zipfile.ZipFile(io.BytesIO(raw_bomb)) as zf:
        bomb_info = zf.getinfo("payload.txt")
        assert bomb_info.file_size == 64
        offset = bomb_info.header_offset
        fname_len, extra_len = struct.unpack_from("<HH", raw_bomb, offset + 26)
        comp_start = offset + 30 + fname_len + extra_len
        compressed = raw_bomb[comp_start : comp_start + bomb_info.compress_size]
        assert len(zlib.decompress(compressed, wbits=-15)) == 2 * 1024 * 1024

    with zipfile.ZipFile(
        io.BytesIO(build_synthetic_fixture("zip_partial_encrypted"))
    ) as zf:
        assert zf.getinfo("public.txt").flag_bits & 0x1 == 0
        assert zf.getinfo("secret.txt").flag_bits & 0x1 == 1

    with zipfile.ZipFile(
        io.BytesIO(build_synthetic_fixture("zip_symlink_entry"))
    ) as zf:
        mode = zf.getinfo("link.txt").external_attr >> 16
        assert stat.S_ISLNK(mode)

    assert gzip.decompress(build_synthetic_fixture("gz_nested_double")).startswith(
        b"\x1f\x8b"
    )
    assert gzip.decompress(build_synthetic_fixture("gz_wrapping_rar")).startswith(
        b"Rar!\x1a\x07\x01\x00"
    )
    tar_raw = gzip.decompress(build_synthetic_fixture("gz_wrapping_tar"))
    with tarfile.open(fileobj=io.BytesIO(tar_raw), mode="r:") as tf:
        assert tf.getnames() == ["notice.txt"]

    assert re.match(rb"Rar!\x1a\x07\x00", build_synthetic_fixture("rar4_magic"))
    assert re.match(rb"Rar!\x1a\x07\x01\x00", build_synthetic_fixture("rar5_magic"))
    assert build_synthetic_fixture("legacy_doc_ole2").startswith(b"\xd0\xcf\x11\xe0")


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX FIFO and symlink semantics")
def test_posix_regular_file_guard_rejects_symlink_and_fifo(tmp_path: Path) -> None:
    regular = tmp_path / "regular.txt"
    regular.write_text("ok", encoding="utf-8")
    link = tmp_path / "link.txt"
    link.symlink_to(regular)
    fifo = tmp_path / "pipe.fifo"
    os.mkfifo(fifo)

    assert _open_regular_nonblocking(regular) is True
    assert _open_regular_nonblocking(link) is False
    assert _open_regular_nonblocking(fifo) is False
    assert _open_regular_nonblocking(tmp_path) is False


def test_evaluate_fact_checks_strict_scopes_and_unique_occurrence() -> None:
    output = CandidateOutput(
        outcome="partial",
        primary_text="Alpha token then Beta token DupeWord DupeWord",
        page_texts={2: "Page two evidence 42"},
        metadata={
            "author": "A. Writer",
            "plain_reading_order": "Alpha clean UniqueItem",
        },
        gap_codes=("inline_raster_omission",),
        artifact_paths=("word/embeddings/schedule.xlsx",),
        fact_tokens=("scale=6", "sign=-"),
    )
    checks = (
        FactCheck("c1", "contains_all", ("Alpha token", "Beta token")),
        FactCheck("c2", "ordered_sequence", ("Alpha", "Beta")),
        FactCheck("c3", "forbids", ("ForbiddenWord",)),
        FactCheck("c4", "forbids", ("Beta",), scope="plain_reading_order"),
        FactCheck(
            "c5", "unique_occurrence", ("UniqueItem",), scope="plain_reading_order"
        ),
        FactCheck("c6", "page_contains", ("42",), scope="2"),
        FactCheck("c7", "metadata_equals", ("A. Writer",), scope="author"),
        FactCheck("c8", "gap_present", ("inline_raster_omission",)),
        FactCheck("c9", "artifact_present", ("word/embeddings/schedule.xlsx",)),
        FactCheck("c10", "fact_overlay", ("scale=6", "sign=-")),
    )
    assert all(item.passed for item in evaluate_fact_checks(output, checks))

    missing_scope_checks = (
        FactCheck("ms1", "contains_all", ("Alpha",), scope="missing_view"),
        FactCheck("ms2", "ordered_sequence", ("Alpha",), scope="missing_view"),
        FactCheck("ms3", "forbids", ("NonexistentToken",), scope="missing_view"),
        FactCheck("ms4", "unique_occurrence", ("Alpha",), scope="missing_view"),
    )
    ms_outcomes = evaluate_fact_checks(output, missing_scope_checks)
    assert all(
        not item.passed and "missing scope" in item.detail for item in ms_outcomes
    )

    dupe_outcomes = evaluate_fact_checks(
        output,
        (
            FactCheck("dup-2", "unique_occurrence", ("DupeWord",)),
            FactCheck("dup-0", "unique_occurrence", ("AbsentWord",)),
        ),
    )
    assert all(not item.passed for item in dupe_outcomes)


def test_evaluate_member_checks_and_run_case_integration() -> None:
    expected_bytes = b"Attached terms payload\n"
    expected_sha = hashlib.sha256(expected_bytes).hexdigest()
    case = EvaluationCase(
        case_id="TF-MEMBER-TEST",
        title="Member retrieval test",
        kind="technical_feature",
        format_kind="pdf",
        source=SyntheticFixtureSpec(fixture_key="pdf_embedded_attachment"),
        requirements=("REQ-001-002", "REQ-001-011"),
        scenarios=("SC-37",),
        decisions=("TD-1-PDF",),
        expected_outcome="partial",
        checks=(),
        member_checks=(
            MemberRetrievalSpec("terms.txt", "ok", expected_sha256=expected_sha),
            MemberRetrievalSpec(
                "missing.txt", "failure", expected_error_code="artifact_not_found"
            ),
        ),
        budget=PerfBudget(min_repeat_runs=2),
        source_repo="doc-extract",
    )
    good = _StubAdapter(name="A")
    res_pass = run_case(good, case, runs=1)  # Enforces min_repeat_runs=2
    assert res_pass.status == "passed"
    assert res_pass.checks_total == 2
    assert res_pass.checks_passed == 2
    assert len(good.log) == 3  # 2 timed + 1 tracemalloc probe

    bad_hash_adapter = _StubAdapter(name="BadMember", member_payload=b"corrupted")
    outcomes = evaluate_member_checks(bad_hash_adapter, b"", case)
    assert outcomes[0].passed is False
    assert "sha256=" in outcomes[0].detail
    assert outcomes[1].passed is True


def test_runner_determinism_budget_and_alternating_ab() -> None:
    tf01 = TECHNICAL_FEATURE_CASES[0]
    good = _StubAdapter(name="A")
    res = run_case(good, tf01, runs=3)
    assert res.status == "passed"
    assert res.repeat_deterministic is True
    assert res.wall_ms_min <= res.wall_ms_median <= res.wall_ms_max
    assert res.peak_kib >= 0

    noisy = _StubAdapter(name="Noisy", non_deterministic=True)
    res_noisy = run_case(noisy, tf01, runs=2)
    assert res_noisy.status == "failed"
    assert res_noisy.repeat_deterministic is False

    tight_budget_case = EvaluationCase(
        case_id="TF-TIGHT",
        title="Tight budget test",
        kind="technical_feature",
        format_kind="text",
        source=SyntheticFixtureSpec(fixture_key="text_valid_utf8"),
        requirements=("REQ-001-001",),
        scenarios=("SC-01",),
        decisions=("TD-7-SERIALIZATION",),
        expected_outcome="usable",
        checks=(),
        budget=PerfBudget(max_output_bytes=5, max_decoded_bytes=5),
        source_repo="doc-extract",
    )
    res_tight = run_case(good, tight_budget_case, runs=2)
    assert res_tight.status == "failed"
    assert len(res_tight.budget_violations) == 2

    shared_order: list[str] = []
    adapter_a = _StubAdapter(name="A", log=shared_order)
    adapter_b = _StubAdapter(name="B", log=shared_order)
    comp = compare_adapters((adapter_a, adapter_b), (tf01,), runs=3)
    assert comp["A"][0].status == "passed"
    assert comp["B"][0].status == "passed"
    assert shared_order[:6] == [
        "A:TF-01",
        "B:TF-01",
        "A:TF-01",
        "B:TF-01",
        "A:TF-01",
        "B:TF-01",
    ]
    assert len(shared_order) == 8


def test_local_corpus_verification_and_unavailable_handling(tmp_path: Path) -> None:
    payload = b"sample-real-corpus-bytes"
    digest = hashlib.sha256(payload).hexdigest()
    target = tmp_path / "sub" / "sample.pdf"
    target.parent.mkdir(parents=True)
    target.write_bytes(payload)

    def make_case(
        case_id: str,
        *,
        expected_bytes: int = len(payload),
        expected_hash: str = digest,
        outcome: ExpectedOutcome = "usable",
    ) -> EvaluationCase:
        return EvaluationCase(
            case_id=case_id,
            title=case_id,
            kind="real_world_fidelity",
            format_kind="pdf",
            source=LocalCorpusRef(
                env_var="LLM_QUANT_FACTORY_ROOT",
                relative_path="sub/sample.pdf",
                expected_bytes=expected_bytes,
                sha256=expected_hash,
            ),
            requirements=("REQ-001-001",),
            scenarios=("SC-15",),
            decisions=("TD-1-PDF",),
            expected_outcome=outcome,
            checks=(),
            budget=PerfBudget(),
            source_repo="test",
        )

    ok_case = make_case("RW-T-OK")
    size_bad = make_case("RW-T-SIZE", expected_bytes=len(payload) + 1)
    hash_bad = make_case("RW-T-HASH", expected_hash="0" * 64)

    env_unset: dict[str, str] = {}
    assert (
        run_case(_StubAdapter(name="A"), ok_case, env=env_unset).status == "unavailable"
    )
    assert verify_local_corpora((ok_case,), env=env_unset)[0].status == "missing_env"

    env_set = {"LLM_QUANT_FACTORY_ROOT": str(tmp_path)}
    results = verify_local_corpora((ok_case, size_bad, hash_bad), env=env_set)
    assert [r.status for r in results] == ["ok", "size_mismatch", "hash_mismatch"]

    target.unlink()
    assert verify_local_corpora((ok_case,), env=env_set)[0].status == "missing_file"


def test_doc_extract_adapter_passes_all_synthetic_cases() -> None:
    from tests.evaluation.adapter import DocExtractEvaluationAdapter

    adapter = DocExtractEvaluationAdapter()
    failures: list[str] = []
    for case in TECHNICAL_FEATURE_CASES:
        ev = run_case(adapter, case)
        if ev.status != "passed":
            bad_checks = [
                f"{c.check_id}={c.detail}" for c in ev.check_outcomes if not c.passed
            ]
            failures.append(
                f"{case.case_id} ({case.format_kind}): "
                f"status={ev.status} outcome_matched={ev.outcome_matched} "
                f"det={ev.repeat_deterministic} budgets={ev.budget_violations} checks={bad_checks}"
            )
    assert not failures, "\n".join(failures)

    # Multi-line contains_all checks must not pass when newlines/indentation are flattened
    multiline_check = FactCheck(
        check_id="ml-1",
        kind="contains_all",
        values=("```python\ndef run() -> int:\n    return 1\n```",),
        scope="primary_article_markdown",
    )
    exact_out = CandidateOutput(
        outcome="usable",
        primary_text="def run() -> int: return 1",
        metadata={
            "primary_article_markdown": "```python\ndef run() -> int:\n    return 1\n```"
        },
    )
    flattened_out = CandidateOutput(
        outcome="usable",
        primary_text="def run() -> int: return 1",
        metadata={
            "primary_article_markdown": "```python def run() -> int: return 1 ```"
        },
    )
    assert evaluate_fact_checks(exact_out, (multiline_check,))[0].passed is True
    assert evaluate_fact_checks(flattened_out, (multiline_check,))[0].passed is False

    # Tab-sensitive checks and page:N scopes must match tabs literally without collapsing them
    tab_present = FactCheck(
        check_id="tab-1",
        kind="contains_all",
        values=("3\tType of Note:\tFixed Rate",),
        scope="page:2",
    )
    tab_forbid = FactCheck(
        check_id="tab-2",
        kind="forbids",
        values=("\t",),
        scope="page:1",
    )
    tab_missing_page = FactCheck(
        check_id="tab-3",
        kind="forbids",
        values=("\t",),
        scope="page:99",
    )
    tab_bad_page = FactCheck(
        check_id="tab-4",
        kind="forbids",
        values=("\t",),
        scope="page:abc",
    )
    paged_out = CandidateOutput(
        outcome="usable",
        primary_text="Clean prose without tabs",
        page_texts={
            1: "Clean prose without tabs",
            2: "3\tType of Note:\tFixed Rate",
        },
    )
    spaced_out = CandidateOutput(
        outcome="usable",
        primary_text="3 Type of Note: Fixed Rate",
        page_texts={1: "Prose\twith\ttabs", 2: "3 Type of Note: Fixed Rate"},
    )
    assert evaluate_fact_checks(paged_out, (tab_present, tab_forbid)) == (
        evaluate_fact_checks(paged_out, (tab_present,))[0],
        evaluate_fact_checks(paged_out, (tab_forbid,))[0],
    )
    assert evaluate_fact_checks(paged_out, (tab_present,))[0].passed is True
    assert evaluate_fact_checks(paged_out, (tab_forbid,))[0].passed is True
    assert evaluate_fact_checks(spaced_out, (tab_present,))[0].passed is False
    assert evaluate_fact_checks(spaced_out, (tab_forbid,))[0].passed is False
    assert evaluate_fact_checks(paged_out, (tab_missing_page,))[0].passed is False
    assert evaluate_fact_checks(paged_out, (tab_bad_page,))[0].passed is False


def test_runner_cli_summary_isolation_and_unavailable_tier_stats(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import json
    import subprocess
    import sys

    from tests.evaluation.runner import _format_failure_details, _run_adapter_tier

    script = (
        "import sys\n"
        "from tests.evaluation.runner import _main\n"
        "rc = _main(['--summary'])\n"
        "assert rc == 0, f'unexpected rc={rc}'\n"
        "leaked = sorted({'lxml', 'pypdf', 'pypdfium2', 'tests.evaluation.adapter'} & set(sys.modules))\n"
        "assert not leaked, f'leaked modules: {leaked}'\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        check=False,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    summary_payload = json.loads(proc.stdout)
    assert summary_payload["total_cases"] == len(ALL_CASES)

    monkeypatch.delenv("LLM_QUANT_FACTORY_ROOT", raising=False)
    no_env_case = EvaluationCase(
        case_id="RW-UNAVAIL",
        title="missing corpus",
        kind="real_world_fidelity",
        format_kind="pdf",
        source=LocalCorpusRef(
            env_var="LLM_QUANT_FACTORY_ROOT",
            relative_path="missing.pdf",
            expected_bytes=1,
            sha256="0" * 64,
        ),
        requirements=("REQ-001-001",),
        scenarios=("SC-15",),
        decisions=("TD-1-PDF",),
        expected_outcome="usable",
        checks=(),
        budget=PerfBudget(),
        source_repo="test",
    )
    unavail_eval = run_case(_StubAdapter(name="stub"), no_env_case, env={})
    assert unavail_eval.status == "unavailable"
    lines = _format_failure_details(unavail_eval)
    assert len(lines) == 1
    assert "RW-UNAVAIL [unavailable]" in lines[0]

    empty_summary, empty_ok = _run_adapter_tier(
        _StubAdapter(name="stub"), "unavail", (no_env_case,)
    )
    assert empty_ok is False
    assert empty_summary["unavailable"] == 1
    assert empty_summary["all_deterministic"] is False
