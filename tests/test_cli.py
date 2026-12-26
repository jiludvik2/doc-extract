"""Wave 3 end-to-end tests and runtime isolation checks for ``doc_extract.cli``."""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
import time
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
    return subprocess.run(
        cmd,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )


def _doc_extract_bin() -> str:
    scripts_dir = Path(sys.executable).parent
    for name in ("doc-extract", "doc-extract.exe"):
        candidate = scripts_dir / name
        if candidate.is_file():
            return str(candidate)
    raise AssertionError(
        f"Installed doc-extract console script not found in {scripts_dir}"
    )


def _expected_api_view(fmt: str, view: str, payload: bytes) -> str:
    out: str
    if fmt == "pdf":
        from doc_extract.pdf import PdfDocument, PdfOptions, extract_pdf

        res = extract_pdf(payload, options=PdfOptions())
        assert isinstance(res, PdfDocument)
        out = res.plain_reading_order
    elif fmt == "html":
        from doc_extract.html import HtmlDocument, HtmlOptions, extract_html

        res_h = extract_html(payload, options=HtmlOptions(), declared_hint="post.html")
        assert isinstance(res_h, HtmlDocument)
        out = res_h.primary_article
    elif fmt == "docx":
        from doc_extract.docx import DocxDocument, DocxOptions, extract_docx

        res_d = extract_docx(payload, options=DocxOptions(include_markdown=True))
        assert isinstance(res_d, DocxDocument)
        assert res_d.markdown is not None
        out = res_d.markdown
    elif fmt == "xlsx":
        from doc_extract.xlsx import XlsxOptions, XlsxWorkbook, extract_xlsx

        res_x = extract_xlsx(payload, options=XlsxOptions())
        assert isinstance(res_x, XlsxWorkbook)
        out = res_x.plain_reading_order
    elif fmt == "pptx":
        from doc_extract.pptx import PptxDeck, PptxOptions, extract_pptx

        res_p = extract_pptx(payload, options=PptxOptions())
        assert isinstance(res_p, PptxDeck)
        out = res_p.plain_reading_order
    elif fmt == "xml":
        from doc_extract.xml import XmlDocument, XmlOptions, extract_xml

        res_xml = extract_xml(payload, options=XmlOptions())
        assert isinstance(res_xml, XmlDocument)
        out = res_xml.canonical_structured
    elif fmt == "zip":
        from doc_extract.zip import ZipInventory, extract_zip_inventory

        res_z = extract_zip_inventory(payload)
        assert isinstance(res_z, ZipInventory)
        out = res_z.summary_text
    else:
        from doc_extract.text import PlainText, TextOptions, extract_text

        res_t = extract_text(payload, options=TextOptions())
        assert isinstance(res_t, PlainText)
        assert view == "plain"
        out = res_t.text
    return out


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


def test_cli_console_script_parity_and_json_determinism(tmp_path: Path) -> None:
    cli_bin = _doc_extract_bin()
    parity_specs: tuple[tuple[str, str, str, str], ...] = (
        ("pdf_kv_wrapped_and_stream_split", "ebrd.pdf", "pdf", "plain"),
        (
            "html_article_markdown_links_tables_time",
            "post.html",
            "html",
            "primary_article",
        ),
        ("docx_field_codes_lists_endnotes_media", "brief.docx", "docx", "markdown"),
        ("xlsx_boe_spot_curve_sparse_and_hidden", "boe.xlsx", "xlsx", "plain"),
        ("pptx_slides_hidden_labels_stale_meta", "deck.pptx", "pptx", "plain"),
        ("xml_ustreasury_odata_atom_feed", "treasury.xml", "xml", "canonical"),
        ("zip_boe_gilt_multi_epoch", "boe.zip", "zip", "plain"),
        ("text_valid_utf8", "notice.txt", "text", "plain"),
    )

    files: list[tuple[str, str, str, Path, bytes]] = []
    commands: list[list[str]] = []
    for key, filename, fmt, view in parity_specs:
        payload = build_synthetic_fixture(key)
        target = tmp_path / filename
        target.write_bytes(payload)
        files.append((key, fmt, view, target, payload))
        commands.append([cli_bin, "--view", view, str(target)])
        commands.append([cli_bin, "--view", "json", str(target)])
    # Repeat JSON runs on PDF and HTML to assert cross-process determinism
    commands.append([cli_bin, "--view", "json", str(files[0][3])])
    commands.append([cli_bin, "--view", "json", str(files[1][3])])

    with ThreadPoolExecutor(max_workers=8) as pool:
        procs = list(pool.map(_run_subprocess, commands))

    json_outputs: dict[str, str] = {}
    for idx, (_key, fmt, view, _target, payload) in enumerate(files):
        view_proc = procs[idx * 2]
        json_proc = procs[idx * 2 + 1]
        assert view_proc.returncode == 0, f"{fmt}/{view}: {view_proc.stderr}"
        assert view_proc.stderr == "", f"{fmt}/{view} leaked stderr: {view_proc.stderr}"
        expected = _expected_api_view(fmt, view, payload)
        expected_out = (
            expected if not expected or expected.endswith("\n") else f"{expected}\n"
        )
        assert view_proc.stdout == expected_out, f"CLI/API mismatch on {fmt}/{view}"

        assert json_proc.returncode == 0, f"{fmt}/json: {json_proc.stderr}"
        assert json_proc.stderr == "", f"{fmt}/json leaked stderr: {json_proc.stderr}"
        parsed = json.loads(json_proc.stdout)
        assert set(parsed) == {"format", "intake_notices", "result"}
        assert parsed["format"] == fmt
        assert parsed["intake_notices"] == []
        assert "outcome" in parsed["result"]
        json_outputs[fmt] = json_proc.stdout

    pdf_repeat, html_repeat = procs[-2], procs[-1]
    assert (
        pdf_repeat.returncode == 0
        and pdf_repeat.stderr == ""
        and pdf_repeat.stdout == json_outputs["pdf"]
    )
    assert (
        html_repeat.returncode == 0
        and html_repeat.stderr == ""
        and html_repeat.stdout == json_outputs["html"]
    )


def test_cli_console_script_hints_os_paths_and_stream_purity(tmp_path: Path) -> None:
    cli_bin = _doc_extract_bin()

    # Extensionless Bronze-style blob resolved via --hint (both matching and mismatched)
    bronze_blob = tmp_path / "08ddf8674e2bf78b"
    bronze_blob.write_bytes(build_synthetic_fixture("html_us_ascii_utf8_pound"))

    # Filename with spaces, em-dash, and non-ASCII Unicode characters
    unicode_pdf = tmp_path / "02-04-2025 CHF 125,000,000 \u2014 r\u00e9sum\u00e9.pdf"
    unicode_pdf.write_bytes(build_synthetic_fixture("pdf_kv_wrapped_and_stream_split"))

    corrupt_pdf = tmp_path / "corrupt.pdf"
    corrupt_pdf.write_bytes(b"%PDF-1.4\ncorrupt-body\n")
    valid_txt = tmp_path / "plain.txt"
    valid_txt.write_bytes(b"Hello\n")
    symlink_txt = tmp_path / "symlink.txt"
    symlink_txt.symlink_to(valid_txt)
    broken_link = tmp_path / "broken.txt"
    broken_link.symlink_to(tmp_path / "does-not-exist.txt")
    missing_file = tmp_path / "missing.pdf"
    challenge_html = tmp_path / "challenge.html"
    challenge_html.write_bytes(build_synthetic_fixture("html_cloudflare_challenge"))
    xml_file = tmp_path / "feed.xml"
    xml_file.write_bytes(build_synthetic_fixture("xml_valid_standalone"))
    zip_file = tmp_path / "bundle.zip"
    zip_file.write_bytes(build_synthetic_fixture("zip_general_multi"))

    fifo_path: Path | None = None
    if hasattr(os, "mkfifo"):
        fifo_path = tmp_path / "pipe.txt"
        os.mkfifo(fifo_path)

    # Cold startup check on --version
    t0 = time.perf_counter()
    ver_proc = _run_subprocess([cli_bin, "--version"])
    assert (time.perf_counter() - t0) < 2.0
    assert ver_proc.returncode == 0
    assert ver_proc.stderr == ""
    assert "doc-extract " in ver_proc.stdout

    ok_cases: list[tuple[list[str], str]] = [
        ([cli_bin], "usage: doc-extract"),
        (
            [cli_bin, "--hint", "text/html", "--view", "plain", str(bronze_blob)],
            "\u00a3250,000",
        ),
        (
            [cli_bin, "--hint", "text/html", "--view", "summary", str(bronze_blob)],
            "intake_notices: none",
        ),
        (
            [cli_bin, "--hint", "application/pdf", "--view", "json", str(bronze_blob)],
            "hint_mismatch_notice",
        ),
        (
            [cli_bin, "--view", "plain", str(unicode_pdf)],
            "1 Issuer:\tEuropean Bank for Reconstruction and Development",
        ),
    ]
    fail_cases: list[tuple[list[str], int, str]] = [
        ([cli_bin, str(missing_file)], 1, "unsafe_filesystem_path"),
        ([cli_bin, str(tmp_path)], 1, "unsafe_filesystem_path"),
        ([cli_bin, str(symlink_txt)], 1, "unsafe_filesystem_path"),
        ([cli_bin, str(broken_link)], 1, "unsafe_filesystem_path"),
        (
            [cli_bin, "--format", "pdf", str(corrupt_pdf)],
            1,
            "corrupt_or_empty_document",
        ),
        ([cli_bin, "--disallow-xml", str(xml_file)], 1, "disallowed_format"),
        (
            [cli_bin, "--format", "html", "--fail-on-unusable", str(challenge_html)],
            1,
            "script_shell_only",
        ),
        (
            [cli_bin, "--format", "zip", "--view", "canonical", str(zip_file)],
            1,
            "unsupported_view",
        ),
        ([cli_bin, "--view", "json"], 2, "required: path"),
        ([cli_bin, "--unknown-flag"], 2, "unrecognized arguments"),
    ]
    if fifo_path is not None:
        fail_cases.append(([cli_bin, str(fifo_path)], 1, "unsafe_filesystem_path"))

    all_cmds = [cmd for cmd, _ in ok_cases] + [cmd for cmd, _, _ in fail_cases]
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(_run_subprocess, all_cmds))

    for (cmd, expected_sub), proc in zip(
        ok_cases, results[: len(ok_cases)], strict=True
    ):
        assert proc.returncode == 0, f"{cmd}: {proc.stderr}"
        assert proc.stderr == "", f"{cmd} wrote stderr: {proc.stderr}"
        assert expected_sub in proc.stdout, f"{cmd} missing {expected_sub!r}"

    for (cmd, expected_rc, err_sub), proc in zip(
        fail_cases, results[len(ok_cases) :], strict=True
    ):
        assert proc.returncode == expected_rc, (
            f"{cmd}: rc={proc.returncode} err={proc.stderr}"
        )
        assert proc.stdout == "", f"{cmd} polluted stdout: {proc.stdout!r}"
        assert err_sub in proc.stderr.lower(), (
            f"{cmd} missing {err_sub!r} in stderr: {proc.stderr!r}"
        )


def test_cli_base_stdlib_only_environment_without_extras(tmp_path: Path) -> None:
    """Verify base doc-extract CLI runs stdlib formats and fails cleanly on optional extras with zero site-packages."""
    src_dir = str(Path(__file__).resolve().parents[1] / "src")
    samples: dict[str, Path] = {}
    for fmt, key, name in (
        ("text", "text_valid_utf8", "notes.txt"),
        ("zip", "zip_boe_gilt_multi_epoch", "boe.zip"),
        ("pdf", "pdf_minimal_digital", "sample.pdf"),
        ("html", "html_article_landmarks_jsonld", "article.html"),
        ("docx", "docx_tracked_revisions", "doc.docx"),
        ("xlsx", "xlsx_swapped_book_a", "book.xlsx"),
        ("pptx", "pptx_slides_hidden_labels_stale_meta", "deck.pptx"),
        ("xml", "xml_valid_standalone", "feed.xml"),
    ):
        path = tmp_path / name
        path.write_bytes(build_synthetic_fixture(key))
        samples[fmt] = path

    def _run_no_site(argv: list[str]) -> subprocess.CompletedProcess[str]:
        code = (
            "import sys\n"
            f"sys.path.insert(0, {src_dir!r})\n"
            "for dep in ('lxml', 'pypdf', 'pypdfium2', 'cryptography'):\n"
            "    try:\n"
            "        __import__(dep)\n"
            "    except ModuleNotFoundError:\n"
            "        pass\n"
            "    else:\n"
            "        raise AssertionError(f'unexpected third-party dep visible: {dep}')\n"
            "from doc_extract.cli import main\n"
            f"raise SystemExit(main({argv!r}))\n"
        )
        return _run_subprocess([sys.executable, "-I", "-S", "-c", code])

    ok_argvs: list[tuple[list[str], str]] = [
        (["--help"], "usage: doc-extract"),
        (["--version"], "doc-extract "),
        (["--format", "text", "--view", "plain", str(samples["text"])], "principal"),
        (["--format", "zip", "--view", "json", str(samples["zip"])], "2025 to present"),
        ([str(samples["text"])], "format: text"),
        ([str(samples["zip"])], "format: zip"),
    ]
    extra_formats = ("pdf", "html", "docx", "xlsx", "pptx", "xml")
    extra_argvs = [["--format", fmt, str(samples[fmt])] for fmt in extra_formats]

    all_argvs = [a for a, _ in ok_argvs] + extra_argvs
    with ThreadPoolExecutor(max_workers=8) as pool:
        procs = list(pool.map(_run_no_site, all_argvs))

    for (argv, needle), proc in zip(ok_argvs, procs[: len(ok_argvs)], strict=True):
        assert proc.returncode == 0, f"{argv}: {proc.stderr}"
        assert proc.stderr == "", f"{argv} stderr: {proc.stderr}"
        assert needle in proc.stdout

    for fmt, proc in zip(extra_formats, procs[len(ok_argvs) :], strict=True):
        assert proc.returncode == 1, f"{fmt}: expected rc=1, got {proc.returncode}"
        assert proc.stdout == "", f"{fmt} polluted stdout: {proc.stdout!r}"
        assert "missing_optional_dependency" in proc.stderr
        assert f"doc-extract[{fmt}]" in proc.stderr


def test_cli_pdf_json_serializes_bbox_and_outlines(tmp_path: Path) -> None:
    pdf_path = tmp_path / "split.pdf"
    pdf_path.write_bytes(build_synthetic_fixture("pdf_split_table_multipage"))
    proc = _run_subprocess(
        [_doc_extract_bin(), "--format", "pdf", "--view", "json", str(pdf_path)]
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    res = payload["result"]
    assert "outlines" in res
    assert isinstance(res["outlines"], list)
    assert res["tables"]
    assert isinstance(res["tables"][0]["bbox"], list)
    assert len(res["tables"][0]["bbox"]) == 4
