"""Integrity, fixture-validity, and runner tests for the evaluation suite."""

from __future__ import annotations

import errno
import gzip
import hashlib
import io
import os
import stat
import struct
import sys
import tarfile
import zipfile
import zlib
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
from tests.evaluation.models import (
    CandidateOutput,
    EvaluationCase,
    ExpectedOutcome,
    FactCheck,
    LocalCorpusRef,
    PerfBudget,
    SyntheticFixtureSpec,
    TechDecisionId,
)
from tests.evaluation.runner import (
    compare_adapters,
    evaluate_fact_checks,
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


@dataclass
class _StubAdapter:
    name: str
    log: list[str] = field(default_factory=list)
    non_deterministic: bool = False
    _call_count: int = 0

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
            metadata={"plain_reading_order": text},
            decoded_bytes=len(payload),
        )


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
    assert all(case.checks or case.expected_outcome != "usable" for case in ALL_CASES)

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
    for key in list_synthetic_fixture_keys():
        first = build_synthetic_fixture(key)
        second = build_synthetic_fixture(key)
        assert first
        assert first == second


def test_synthetic_archives_and_pdf_structural_contracts() -> None:
    for key in (
        "zip_general_multi",
        "zip_esef_canonical",
        "zip_zero_entry",
        "zip_case_collision",
        "macro_xlsm",
        "docx_two_sections_inverted_headers",
        "docx_tracked_revisions",
        "docx_alternate_content_and_separators",
        "docx_embedded_xlsx",
        "xlsx_swapped_book_a",
        "xlsx_swapped_book_b",
        "xlsx_date_epochs",
        "xlsx_date_epoch_1904",
        "xlsx_visibility_and_comments",
        "xlsx_inflated_dimension_and_labels",
        "xlsx_scale_5000_rows",
        "pptx_slides_hidden_labels_stale_meta",
        "pptx_zero_slide_master",
        "pptx_chart_and_smartart",
    ):
        with zipfile.ZipFile(io.BytesIO(build_synthetic_fixture(key))) as zf:
            assert zf.testzip() is None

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

    assert len(build_synthetic_fixture("pdf_zero_page_tiny")) == 69
    bomb_pdf = build_synthetic_fixture("pdf_flate_bomb_65mib")
    start = bomb_pdf.find(b"stream\n") + len(b"stream\n")
    end = bomb_pdf.find(b"\nendstream", start)
    assert len(zlib.decompress(bomb_pdf[start:end])) == 65 * 1024 * 1024
    assert build_synthetic_fixture("rar4_magic").startswith(b"Rar!\x1a\x07\x00")
    assert build_synthetic_fixture("rar5_magic").startswith(b"Rar!\x1a\x07\x01\x00")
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


def test_evaluate_fact_checks_covers_all_check_kinds() -> None:
    output = CandidateOutput(
        outcome="partial",
        primary_text="Alpha token then Beta token",
        page_texts={2: "Page two evidence 42"},
        metadata={"author": "A. Writer", "plain_reading_order": "Alpha clean"},
        gap_codes=("inline_raster_omission",),
        artifact_paths=("word/embeddings/schedule.xlsx",),
        fact_tokens=("scale=6", "sign=-"),
    )
    checks = (
        FactCheck("c1", "contains_all", ("Alpha token", "Beta token")),
        FactCheck("c2", "ordered_sequence", ("Alpha", "Beta")),
        FactCheck("c3", "forbids", ("ForbiddenWord",)),
        FactCheck("c4", "forbids", ("Beta",), scope="plain_reading_order"),
        FactCheck("c5", "page_contains", ("42",), scope="2"),
        FactCheck("c6", "metadata_equals", ("A. Writer",), scope="author"),
        FactCheck("c7", "gap_present", ("inline_raster_omission",)),
        FactCheck("c8", "artifact_present", ("word/embeddings/schedule.xlsx",)),
        FactCheck("c9", "fact_overlay", ("scale=6", "sign=-")),
    )
    outcomes = evaluate_fact_checks(output, checks)
    assert all(item.passed for item in outcomes)

    failing = evaluate_fact_checks(
        output,
        (
            FactCheck("bad-order", "ordered_sequence", ("Beta", "Alpha")),
            FactCheck("bad-forbid", "forbids", ("Alpha",)),
            FactCheck("bad-meta", "metadata_equals", ("Wrong",), scope="author"),
        ),
    )
    assert all(not item.passed for item in failing)


def test_runner_run_case_determinism_budget_and_alternating_ab() -> None:
    tf01 = TECHNICAL_FEATURE_CASES[0]
    good = _StubAdapter(name="A")
    res = run_case(good, tf01, runs=3)
    assert res.status == "passed"
    assert res.repeat_deterministic is True
    assert res.checks_passed == res.checks_total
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
    assert len(shared_order) == 8  # 3 alternating pairs + 2 tracemalloc probes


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
