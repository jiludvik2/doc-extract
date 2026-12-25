"""Wave 1 tests for standalone ``doc_extract.unwrap`` and ``doc_extract.sniff``."""

from __future__ import annotations

import bz2
import io
import lzma
from pathlib import Path

from doc_extract.sniff import SniffFailure, SniffOptions, SniffResult, sniff_format
from doc_extract.unwrap import (
    UnwrapFailure,
    UnwrapOptions,
    UnwrapResult,
    unwrap_single_layer,
)
from tests.evaluation.fixtures._containers import build_gzip_bytes
from tests.evaluation.fixtures.archives import (
    gz_bomb_stream,
    gz_nested_double,
    gz_single_html,
    gz_single_pdf,
    gz_wrapping_rar,
    gz_wrapping_tar,
    html_cp1252_fallback,
    html_us_ascii_utf8_pound,
    html_utf16_spoof,
    legacy_doc_ole2,
    macro_xlsm,
    rar4_magic,
    rar5_magic,
    tar_archive,
    text_binary_hint_404,
    text_invalid_utf8,
    text_valid_utf8,
    xhtml_doctype_admit,
    xml_valid_standalone,
    zip_esef_canonical,
)
from tests.evaluation.fixtures.pdf import pdf_minimal_digital


def test_unwrap_single_layer_gz_bz2_xz_and_passthrough(tmp_path: Path) -> None:
    # TF-17 & TF-18 composable unwrap + external notice retention
    res_html = unwrap_single_layer(
        gz_single_html(), declared_hint="fca_nsm-00a1fdc7.gz"
    )
    assert isinstance(res_html, UnwrapResult)
    assert res_html.wrapper == "gzip"
    assert res_html.remaining_hint is None
    assert res_html.compression_notice == "gzip"
    sniffed_html = sniff_format(res_html.payload, declared_hint=res_html.remaining_hint)
    assert sniffed_html == SniffResult(
        target_format="html", remaining_hint=None, hint_mismatch_notice=None
    )

    res_pdf = unwrap_single_layer(gz_single_pdf(), declared_hint="report.pdf.gz")
    assert isinstance(res_pdf, UnwrapResult)
    assert res_pdf.wrapper == "gzip"
    assert res_pdf.remaining_hint == "report.pdf"
    assert res_pdf.compression_notice == "gzip"
    sniffed_pdf = sniff_format(res_pdf.payload, declared_hint=res_pdf.remaining_hint)
    assert sniffed_pdf == SniffResult(
        target_format="pdf", remaining_hint="report.pdf", hint_mismatch_notice=None
    )

    # bz2 and xz single-layer unwrap
    bz_bytes = bz2.compress(b"Hello bz2")
    res_bz = unwrap_single_layer(bz_bytes, declared_hint="application/x-bzip2")
    assert isinstance(res_bz, UnwrapResult)
    assert res_bz.wrapper == "bz2"
    assert res_bz.payload == b"Hello bz2"
    assert res_bz.remaining_hint is None

    xz_bytes = lzma.compress(b"Hello xz")
    res_xz = unwrap_single_layer(xz_bytes, declared_hint="notes.txt.xz")
    assert isinstance(res_xz, UnwrapResult)
    assert res_xz.wrapper == "xz"
    assert res_xz.payload == b"Hello xz"
    assert res_xz.remaining_hint == "notes.txt"

    # Passthrough preserves file path without buffering
    raw_file = tmp_path / "plain.txt"
    raw_file.write_bytes(text_valid_utf8())
    pass_res = unwrap_single_layer(raw_file, declared_hint=".txt")
    assert pass_res == UnwrapResult(
        payload=raw_file, wrapper=None, remaining_hint=".txt", compression_notice=None
    )


def test_unwrap_failure_boundaries_nested_bomb_trailing_and_unsafe(
    tmp_path: Path,
) -> None:
    # TF-19 nested gzip
    nested_res = unwrap_single_layer(gz_nested_double(), declared_hint="nested.html.gz")
    assert isinstance(nested_res, UnwrapFailure)
    assert nested_res.error_code == "nested_compression"

    # Multi-member trailing compressed stream must also reject as nested_compression
    multi_gz = build_gzip_bytes(b"first") + build_gzip_bytes(b"second")
    multi_res = unwrap_single_layer(multi_gz)
    assert isinstance(multi_res, UnwrapFailure)
    assert multi_res.error_code == "nested_compression"

    # Trailing garbage after valid gzip rejects cleanly
    trailing_res = unwrap_single_layer(build_gzip_bytes(b"ok") + b"junk")
    assert isinstance(trailing_res, UnwrapFailure)
    assert trailing_res.error_code == "corrupt_or_empty_archive"

    # TF-20 gzip bomb
    bomb_res = unwrap_single_layer(gz_bomb_stream(), declared_hint=".gz")
    assert isinstance(bomb_res, UnwrapFailure)
    assert bomb_res.error_code == "compression_budget_exceeded"

    # Tight max_compressed_bytes
    comp_res = unwrap_single_layer(
        build_gzip_bytes(b"abcd" * 20),
        options=UnwrapOptions(max_compressed_bytes=10),
    )
    assert isinstance(comp_res, UnwrapFailure)
    assert comp_res.error_code == "compression_budget_exceeded"

    # Truncated gzip
    trunc_res = unwrap_single_layer(b"\x1f\x8b\x08\x00\x00\x00")
    assert isinstance(trunc_res, UnwrapFailure)
    assert trunc_res.error_code == "corrupt_or_empty_archive"

    # Unsafe symlink blocked by _security.fs
    target = tmp_path / "t.gz"
    target.write_bytes(gz_single_html())
    sym = tmp_path / "sym.gz"
    sym.symlink_to(target)
    sym_res = unwrap_single_layer(sym)
    assert isinstance(sym_res, UnwrapFailure)
    assert sym_res.error_code == "unsafe_filesystem_path"


def test_unwrap_to_sniff_rar_and_tar_preserve_external_notice() -> None:
    # TF-21 & TF-22
    for raw, hint in (
        (gz_wrapping_rar(), "archive.rar.gz"),
        (gz_wrapping_tar(), "bundle.tar.gz"),
    ):
        unwrapped = unwrap_single_layer(raw, declared_hint=hint)
        assert isinstance(unwrapped, UnwrapResult)
        assert unwrapped.compression_notice == "gzip"
        sniffed = sniff_format(
            unwrapped.payload, declared_hint=unwrapped.remaining_hint
        )
        assert isinstance(sniffed, SniffFailure)
        assert sniffed.error_code == "unsupported_archive"


def test_sniff_normative_table_1_matrix() -> None:
    # TF-01 valid text, TF-10 invalid UTF-8, TF-12 cp1252 HTML, TF-14 404 + .pdf
    assert sniff_format(text_valid_utf8(), declared_hint=".txt") == SniffResult(
        target_format="text", remaining_hint=".txt", hint_mismatch_notice=None
    )
    bad_utf8 = sniff_format(text_invalid_utf8(), declared_hint=".txt")
    assert isinstance(bad_utf8, SniffFailure)
    assert bad_utf8.error_code == "invalid_utf8"

    assert sniff_format(html_cp1252_fallback(), declared_hint=".html") == SniffResult(
        target_format="html", remaining_hint=".html", hint_mismatch_notice=None
    )
    err_404 = sniff_format(text_binary_hint_404(), declared_hint=".pdf")
    assert isinstance(err_404, SniffFailure)
    assert err_404.error_code == "incompatible_text_for_binary_hint"

    # TF-13 BOMless UTF-16LE HTML vs raw BOMless UTF-16LE text
    assert sniff_format(html_utf16_spoof(), declared_hint=".html") == SniffResult(
        target_format="html", remaining_hint=".html", hint_mismatch_notice=None
    )
    raw_utf16_fail = sniff_format("Plain notice".encode("utf-16-le"))
    assert isinstance(raw_utf16_fail, SniffFailure)
    assert raw_utf16_fail.error_code == "invalid_encoding"

    # TF-15 legacy OLE2, TF-16 macro XLSM, TF-27..29 unsupported archives, TF-74 XML policy
    for sample, hint, opts, expected_err in (
        (gz_single_html(), ".gz", SniffOptions(), "requires_unwrap"),
        (legacy_doc_ole2(), ".doc", SniffOptions(), "disallowed_format"),
        (macro_xlsm(), ".xlsm", SniffOptions(), "disallowed_format"),
        (rar5_magic(), ".rar", SniffOptions(), "unsupported_archive"),
        (rar4_magic(), ".zip", SniffOptions(), "unsupported_archive"),
        (tar_archive(), ".tar", SniffOptions(), "unsupported_archive"),
        (
            xml_valid_standalone(),
            ".bin",
            SniffOptions(allow_standalone_xml=False),
            "disallowed_format",
        ),
    ):
        res = sniff_format(sample, declared_hint=hint, options=opts)
        assert isinstance(res, SniffFailure), f"Expected failure for {expected_err}"
        assert res.error_code == expected_err

    # TF-74 admitted when allow_standalone_xml=True
    assert sniff_format(xml_valid_standalone(), declared_hint=".bin") == SniffResult(
        target_format="xml", remaining_hint=".bin", hint_mismatch_notice=None
    )
    assert sniff_format(xhtml_doctype_admit(), declared_hint=".xhtml") == SniffResult(
        target_format="html", remaining_hint=".xhtml", hint_mismatch_notice=None
    )
    assert sniff_format(zip_esef_canonical(), declared_hint=".zip") == SniffResult(
        target_format="zip", remaining_hint=".zip", hint_mismatch_notice=None
    )


def test_sniff_tf72_tf73_mismatches_empty_inputs_and_determinism() -> None:
    # TF-72: PDF bytes with .html hint
    tf72 = sniff_format(pdf_minimal_digital(), declared_hint=".html")
    assert tf72 == SniffResult(
        target_format="pdf",
        remaining_hint=".html",
        hint_mismatch_notice="hint_mismatch_notice",
    )
    # TF-73: HTML bytes with .pdf hint
    tf73 = sniff_format(html_us_ascii_utf8_pound(), declared_hint=".pdf")
    assert tf73 == SniffResult(
        target_format="html",
        remaining_hint=".pdf",
        hint_mismatch_notice="hint_mismatch_notice",
    )

    # Empty input behavior across hint classes
    empty_pdf = sniff_format(b"", declared_hint=".pdf")
    assert isinstance(empty_pdf, SniffFailure)
    assert empty_pdf.error_code == "corrupt_or_empty_document"
    assert sniff_format(b"", declared_hint=".html") == SniffResult(
        target_format="html", remaining_hint=".html", hint_mismatch_notice=None
    )
    assert sniff_format(b"") == SniffResult(
        target_format="text", remaining_hint=None, hint_mismatch_notice=None
    )
    empty_xml_disallowed = sniff_format(
        b"",
        declared_hint=".xml",
        options=SniffOptions(allow_standalone_xml=False),
    )
    assert isinstance(empty_xml_disallowed, SniffFailure)
    assert empty_xml_disallowed.error_code == "disallowed_format"

    # Repeat determinism across identical invocations
    first = sniff_format(io.BytesIO(b"").getvalue())
    second = sniff_format(b"")
    assert first == second


def test_sniff_xml_disambiguation_and_notice_regressions() -> None:
    # Generic XML after <?xml?> with non-XHTML namespace and PI-less DTD prologs
    xml_ns = (
        b'<?xml version="1.0"?><section xmlns="urn:sec:filing">'
        b"<title>Item 1</title></section>"
    )
    xml_dtd = b"<!DOCTYPE report><ExtractivesReport/>"
    for sample in (xml_ns, xml_dtd):
        assert sniff_format(sample) == SniffResult(
            target_format="xml", remaining_hint=None, hint_mismatch_notice=None
        )
        blocked = sniff_format(sample, options=SniffOptions(allow_standalone_xml=False))
        assert isinstance(blocked, SniffFailure)
        assert blocked.error_code == "disallowed_format"

    # BOMless UTF-16LE HTML preserves hint_mismatch_notice on conflicting hint
    assert sniff_format(html_utf16_spoof(), declared_hint=".txt") == SniffResult(
        target_format="html",
        remaining_hint=".txt",
        hint_mismatch_notice="hint_mismatch_notice",
    )

    # disallow_macros=False avoids spurious mismatch on matching macro extensions
    assert sniff_format(
        macro_xlsm(),
        declared_hint=".xlsm",
        options=SniffOptions(disallow_macros=False),
    ) == SniffResult(
        target_format="xlsx", remaining_hint=".xlsm", hint_mismatch_notice=None
    )
    assert sniff_format(
        macro_xlsm(),
        declared_hint=".docm",
        options=SniffOptions(disallow_macros=False),
    ) == SniffResult(
        target_format="xlsx",
        remaining_hint=".docm",
        hint_mismatch_notice="hint_mismatch_notice",
    )

    # UTF-32 BOM HTML classifies cleanly
    utf32_html = "<!doctype html><html><body><p>ok</p></body></html>".encode("utf-32")
    assert sniff_format(utf32_html) == SniffResult(
        target_format="html", remaining_hint=None, hint_mismatch_notice=None
    )

    # HTML with >4 KiB leading comment looks ahead past 4 KiB head buffer cleanly
    long_comment_html = (
        b"<!-- " + (b"C" * 5000) + b" --><html><body><p>ok</p></body></html>"
    )
    assert sniff_format(long_comment_html) == SniffResult(
        target_format="html", remaining_hint=None, hint_mismatch_notice=None
    )
