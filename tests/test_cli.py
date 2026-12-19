"""Wave 3 end-to-end tests and runtime isolation checks for ``doc_extract.cli``."""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from doc_extract import cli
from tests.evaluation.fixtures import build_synthetic_fixture


def test_cli_auto_dispatch_all_eight_formats_and_intake_notices(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    samples: tuple[tuple[str, str, str], ...] = (
        ("pdf_minimal_digital", "sample.pdf", "pdf"),
        ("html_article_landmarks_jsonld", "article.html", "html"),
        ("docx_tracked_revisions", "doc.docx", "docx"),
        ("xlsx_swapped_book_a", "book.xlsx", "xlsx"),
        ("pptx_slides_hidden_labels_stale_meta", "deck.pptx", "pptx"),
        ("xml_valid_standalone", "data.xml", "xml"),
        ("zip_general_multi", "bundle.zip", "zip"),
        ("text_valid_utf8", "notes.txt", "text"),
    )
    for key, filename, expected_fmt in samples:
        target = tmp_path / filename
        target.write_bytes(build_synthetic_fixture(key))
        code = cli.main(["--view", "json", str(target)])
        captured = capsys.readouterr()
        assert code == 0, f"{filename}: {captured.err}"
        assert captured.err == ""
        payload = json.loads(captured.out)
        assert payload["format"] == expected_fmt
        assert payload["intake_notices"] == []

    # Gzip wrapper + hint mismatch preserve external intake notices in CLI summary/json
    gz_file = tmp_path / "fca_nsm-00a1fdc7.gz"
    gz_file.write_bytes(build_synthetic_fixture("gz_single_html"))
    assert cli.main(["--view", "json", str(gz_file)]) == 0
    gz_out = json.loads(capsys.readouterr().out)
    assert gz_out["format"] == "html"
    assert gz_out["intake_notices"] == ["gzip"]

    mismatch_file = tmp_path / "misnamed.pdf"
    mismatch_file.write_bytes(build_synthetic_fixture("html_article_landmarks_jsonld"))
    assert cli.main([str(mismatch_file)]) == 0
    sum_out = capsys.readouterr()
    assert "format: html" in sum_out.out
    assert "intake_notices: hint_mismatch_notice" in sum_out.out


def test_cli_direct_format_bypasses_intake_and_views_work(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # Direct --format text does not call unwrap/sniff even with a misleading .gz suffix
    def _forbid_intake(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("direct --format must bypass unwrap and sniff")

    monkeypatch.setattr(
        importlib.import_module("doc_extract.unwrap"),
        "unwrap_single_layer",
        _forbid_intake,
    )
    monkeypatch.setattr(
        importlib.import_module("doc_extract.sniff"), "sniff_format", _forbid_intake
    )

    plain_file = tmp_path / "notes.gz"
    plain_file.write_bytes(build_synthetic_fixture("text_valid_utf8"))
    assert cli.main(["--format", "text", "--view", "plain", str(plain_file)]) == 0
    plain_cap = capsys.readouterr()
    assert "principal" in plain_cap.out
    assert plain_cap.err == ""

    # All document views on HTML and DOCX
    html_file = tmp_path / "report.html"
    html_file.write_bytes(build_synthetic_fixture("html_article_landmarks_jsonld"))
    for view_name, needle in (
        ("plain", "Quarterly Letter"),
        ("canonical", "Quarterly Letter"),
        ("markdown", "Quarterly Letter"),
        ("primary_article", "Operating cash flow remained positive"),
    ):
        assert cli.main(["--format", "html", "--view", view_name, str(html_file)]) == 0
        view_cap = capsys.readouterr()
        assert needle in view_cap.out
        if view_name == "primary_article":
            assert "Home | Pricing" not in view_cap.out
        assert view_cap.err == ""

    # Canonical & Markdown views across PDF, DOCX, XLSX, PPTX, and canonical on XML
    multi_view_cases: tuple[tuple[str, str, str, str], ...] = (
        ("pdf_minimal_digital", "doc.pdf", "pdf", "Minimal digital PDF body"),
        ("docx_tracked_revisions", "doc.docx", "docx", "Amended coupon 5.25%"),
        ("xlsx_swapped_book_a", "book.xlsx", "xlsx", "Alpha"),
        (
            "pptx_slides_hidden_labels_stale_meta",
            "deck.pptx",
            "pptx",
            "Grouped Key Finding",
        ),
        ("xml_valid_standalone", "data.xml", "xml", "Revenue 100"),
    )
    for key, filename, fmt_name, needle in multi_view_cases:
        target = tmp_path / filename
        target.write_bytes(build_synthetic_fixture(key))
        assert cli.main(["--format", fmt_name, "--view", "canonical", str(target)]) == 0
        can_cap = capsys.readouterr()
        assert needle in can_cap.out
        assert can_cap.err == ""
        if fmt_name != "xml":
            assert (
                cli.main(["--format", fmt_name, "--view", "markdown", str(target)]) == 0
            )
            md_cap = capsys.readouterr()
            assert needle in md_cap.out
            assert md_cap.err == ""


def test_cli_flags_errors_symlinks_missing_extra_and_exit_codes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # 1. --disallow-xml fails in both auto and direct xml modes with zero stdout
    xml_file = tmp_path / "standalone.xml"
    xml_file.write_bytes(build_synthetic_fixture("xml_valid_standalone"))
    assert cli.main(["--disallow-xml", str(xml_file)]) == 1
    cap1 = capsys.readouterr()
    assert cap1.out == ""
    assert "xml" in cap1.err.lower()

    assert cli.main(["--format", "xml", "--disallow-xml", str(xml_file)]) == 1
    cap2 = capsys.readouterr()
    assert cap2.out == ""
    assert "disallowed_format" in cap2.err

    # 2. --fail-on-unusable vs default signal_external_needs on JS-gated challenge
    js_file = tmp_path / "challenge.html"
    js_file.write_bytes(build_synthetic_fixture("html_cloudflare_challenge"))
    assert cli.main(["--format", "html", str(js_file)]) == 0
    assert "outcome: needs_render" in capsys.readouterr().out
    assert cli.main(["--format", "html", "--fail-on-unusable", str(js_file)]) == 1
    cap3 = capsys.readouterr()
    assert cap3.out == ""
    assert "script_shell_only" in cap3.err

    # 3. --allow-empty-static permits empty static input under --fail-on-unusable
    empty_file = tmp_path / "empty.txt"
    empty_file.write_bytes(b"")
    assert cli.main(["--format", "text", "--fail-on-unusable", str(empty_file)]) == 1
    assert capsys.readouterr().out == ""
    assert (
        cli.main(
            [
                "--format",
                "text",
                "--fail-on-unusable",
                "--allow-empty-static",
                str(empty_file),
            ]
        )
        == 0
    )
    assert "outcome: usable" in capsys.readouterr().out

    # 4. Symlink fails closed with exit 1 and zero stdout
    real_txt = tmp_path / "real.txt"
    real_txt.write_bytes(b"Hello")
    sym_txt = tmp_path / "link.txt"
    sym_txt.symlink_to(real_txt)
    assert cli.main([str(sym_txt)]) == 1
    sym_cap = capsys.readouterr()
    assert sym_cap.out == ""
    assert "unsafe_filesystem_path" in sym_cap.err

    # 5. Unsupported view / missing extra -> exit 1 + zero stdout; bad CLI arg -> exit 2
    zip_file = tmp_path / "bundle.zip"
    zip_file.write_bytes(build_synthetic_fixture("zip_general_multi"))
    for fmt_name, bad_view, sample_path in (
        ("zip", "canonical", zip_file),
        ("xml", "markdown", xml_file),
        ("text", "primary_article", real_txt),
    ):
        assert (
            cli.main(["--format", fmt_name, "--view", bad_view, str(sample_path)]) == 1
        )
        bad_cap = capsys.readouterr()
        assert bad_cap.out == ""
        assert "unsupported_view" in bad_cap.err

    real_import = importlib.import_module

    def _missing_pdf_extra(name: str, package: str | None = None) -> object:
        if name == "doc_extract.pdf":
            raise ModuleNotFoundError("No module named 'pypdfium2'", name="pypdfium2")
        return real_import(name, package)

    monkeypatch.setattr(importlib, "import_module", _missing_pdf_extra)
    pdf_file = tmp_path / "doc.pdf"
    pdf_file.write_bytes(build_synthetic_fixture("pdf_minimal_digital"))
    assert cli.main(["--format", "pdf", str(pdf_file)]) == 1
    miss_cap = capsys.readouterr()
    assert miss_cap.out == ""
    assert "doc-extract[pdf]" in miss_cap.err

    with pytest.raises(SystemExit) as exc_info:
        cli.main(["--unknown-flag"])
    assert exc_info.value.code == 2

    with pytest.raises(SystemExit) as missing_path_exc:
        cli.main(["--format", "pdf", "--view", "json"])
    assert missing_path_exc.value.code == 2


def _run_subprocess(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, check=False, capture_output=True, text=True)


def test_cli_subprocess_exit_codes_and_stdlib_only_isolation(tmp_path: Path) -> None:
    txt_file = tmp_path / "notes.txt"
    txt_file.write_bytes(build_synthetic_fixture("text_valid_utf8"))
    zip_file = tmp_path / "bundle.zip"
    zip_file.write_bytes(build_synthetic_fixture("zip_general_multi"))

    # Runtime module-load assertions proving lazy stdlib-only isolation
    checks: tuple[tuple[list[str], tuple[str, ...]], ...] = (
        (
            ["--help"],
            ("lxml", "pypdf", "pypdfium2", "doc_extract.unwrap", "doc_extract.sniff"),
        ),
        (
            ["--version"],
            ("lxml", "pypdf", "pypdfium2", "doc_extract.unwrap", "doc_extract.sniff"),
        ),
        (
            ["--format", "text", str(txt_file)],
            (
                "lxml",
                "pypdf",
                "pypdfium2",
                "doc_extract.unwrap",
                "doc_extract.sniff",
                "doc_extract.zip",
            ),
        ),
        (
            ["--format", "zip", str(zip_file)],
            (
                "lxml",
                "pypdf",
                "pypdfium2",
                "doc_extract.unwrap",
                "doc_extract.sniff",
                "doc_extract.text",
            ),
        ),
    )

    commands: list[list[str]] = [
        [sys.executable, "-m", "doc_extract.cli", "--version"],
        [sys.executable, "-m", "doc_extract.cli", "--bogus-arg"],
    ]
    for argv, forbidden in checks:
        script = (
            "import sys\n"
            "from doc_extract.cli import main\n"
            "try:\n"
            f"    rc = main({argv!r})\n"
            "except SystemExit as exc:\n"
            "    rc = int(exc.code or 0)\n"
            "assert rc == 0, f'unexpected rc={rc}'\n"
            f"loaded = set(sys.modules)\n"
            f"leaked = [m for m in {list(forbidden)!r} if m in loaded]\n"
            "assert not leaked, f'leaked modules: {leaked}'\n"
        )
        commands.append([sys.executable, "-c", script])

    with ThreadPoolExecutor(max_workers=len(commands)) as pool:
        procs = list(pool.map(_run_subprocess, commands))

    proc_ver, proc_bad, *isolation_procs = procs
    assert proc_ver.returncode == 0
    assert "doc-extract 0.0.1" in proc_ver.stdout

    assert proc_bad.returncode == 2
    assert proc_bad.stdout == ""

    for (argv, _forbidden), proc in zip(checks, isolation_procs, strict=True):
        assert proc.returncode == 0, f"{argv}: {proc.stderr or proc.stdout}"
