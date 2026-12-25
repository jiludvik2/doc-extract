"""Wave 2 unit and feature tests for ``text``, ``zip``, and ``xml`` modules."""

from __future__ import annotations

import hashlib
from pathlib import Path

from doc_extract.text import (
    PlainText,
    TextFailure,
    TextOptions,
    TextSpan,
    extract_text,
)
from doc_extract.xml import (
    XmlDocument,
    XmlFailure,
    XmlOptions,
    extract_xml,
)
from doc_extract.zip import (
    ZipFailure,
    ZipInventory,
    ZipOptions,
    extract_member,
    extract_zip_inventory,
)
from tests.evaluation.fixtures._containers import build_gzip_bytes, build_zip_bytes
from tests.evaluation.fixtures.archives import (
    gz_single_html,
    legacy_doc_ole2,
    rar4_magic,
    rar5_magic,
    tar_archive,
    text_invalid_utf8,
    text_valid_utf8,
    xhtml_doctype_admit,
    xml_doctype_reject,
    xml_valid_standalone,
    zip_case_collision,
    zip_esef_canonical,
    zip_forged_bomb,
    zip_general_multi,
    zip_partial_encrypted,
    zip_symlink_entry,
    zip_traversal_path,
    zip_zero_entry,
)
from tests.evaluation.fixtures.pdf import pdf_minimal_digital


def test_text_valid_spans_determinism_and_file_path(tmp_path: Path) -> None:
    payload = text_valid_utf8()
    res_bytes = extract_text(payload)
    res_codepoints = extract_text(
        payload, options=TextOptions(span_basis="unicode_codepoints")
    )
    assert isinstance(res_bytes, PlainText)
    assert isinstance(res_codepoints, PlainText)
    assert res_bytes.outcome == "usable"
    assert "£125,000.00 principal — verified." in res_bytes.text
    assert res_bytes == extract_text(payload)

    span_b = res_bytes.text_spans[0]
    span_c = res_codepoints.text_spans[0]
    assert span_b == TextSpan(
        start=0, end=len(res_bytes.text.encode("utf-8")), basis="utf8_bytes"
    )
    assert span_c == TextSpan(
        start=0, end=len(res_codepoints.text), basis="unicode_codepoints"
    )
    assert span_b.end > span_c.end

    fpath = tmp_path / "notice.txt"
    fpath.write_bytes(payload)
    assert extract_text(fpath) == res_bytes

    sym = tmp_path / "sym.txt"
    sym.symlink_to(fpath)
    sym_res = extract_text(sym)
    assert isinstance(sym_res, TextFailure)
    assert sym_res.error_code == "unsafe_filesystem_path"


def test_text_failures_and_empty_static_modes() -> None:
    # TF-10 invalid UTF-8 without U+FFFD
    bad_utf8 = extract_text(text_invalid_utf8())
    assert isinstance(bad_utf8, TextFailure)
    assert bad_utf8.error_code == "invalid_utf8"

    for sample in (
        pdf_minimal_digital(),
        zip_general_multi(),
        gz_single_html(),
        legacy_doc_ole2(),
        rar5_magic(),
        tar_archive(),
        b"<!DOCTYPE html><html><body>hi</body></html>",
        b"<!-- c --><html><body>hi</body></html>",
        b'<?xml version="1.0"?><Root/>',
        b"abc\x00def",
        b"abc\x07def",
    ):
        err = extract_text(sample)
        assert isinstance(err, TextFailure)
        assert err.error_code == "typed_target_mismatch"

    for bom_sample in (
        "hi".encode("utf-16"),
        b"\xff\xfe\x00\x00h\x00\x00\x00",
    ):
        enc_err = extract_text(bom_sample)
        assert isinstance(enc_err, TextFailure)
        assert enc_err.error_code == "invalid_encoding"

    # Empty text Normative Table 2 modes
    empty_allow = extract_text(b"", options=TextOptions(allow_empty_static=True))
    assert empty_allow == PlainText(outcome="usable", text="", text_spans=(), gaps=())

    empty_fail = extract_text(
        b"   \r\n",
        options=TextOptions(
            allow_empty_static=False, escalation_policy="fail_on_unusable"
        ),
    )
    assert isinstance(empty_fail, TextFailure)
    assert empty_fail.error_code == "empty_static"

    empty_partial = extract_text(b"")
    assert isinstance(empty_partial, PlainText)
    assert empty_partial.outcome == "partial"
    assert [g.code for g in empty_partial.gaps] == ["empty_static"]


def test_zip_esef_general_zero_entry_and_hop2(tmp_path: Path) -> None:
    # TF-23 general multi-file ZIP
    gen = extract_zip_inventory(zip_general_multi())
    assert isinstance(gen, ZipInventory)
    assert gen.outcome == "partial"
    assert gen.entry_count == 2
    assert all(e.role == "member" for e in gen.entries)
    assert [g.code for g in gen.gaps] == ["embedded_document_not_expanded"]

    # TF-24 ESEF ZIP canonical_report vs viewer_wrapper & Hop-2 pull
    esef_bytes = zip_esef_canonical()
    esef_file = tmp_path / "esef.zip"
    esef_file.write_bytes(esef_bytes)
    esef = extract_zip_inventory(esef_file)
    assert isinstance(esef, ZipInventory)
    assert esef.outcome == "partial"
    roles = {e.locator: e.role for e in esef.entries}
    assert roles == {
        "META-INF/catalog.xml": "manifest",
        "reports/company-T01.xhtml": "canonical_report",
        "reports/company_viewer.html": "viewer_wrapper",
    }

    expected_sha = "9e9cfdb32dadb8e2e726861736678b2dce243beb71f01782fba58cda1f25f056"
    pulled = extract_member(
        esef_file, locator="reports/company-T01.xhtml", expected_sha256=expected_sha
    )
    assert isinstance(pulled, bytes)
    assert hashlib.sha256(pulled).hexdigest() == expected_sha
    assert b"Canonical ESEF T01 Report" in pulled

    missing = extract_member(esef_file, locator="reports/missing.xhtml")
    assert isinstance(missing, ZipFailure)
    assert missing.error_code == "artifact_not_found"

    bad_sha = extract_member(
        esef_file, locator="reports/company-T01.xhtml", expected_sha256="0" * 64
    )
    assert isinstance(bad_sha, ZipFailure)
    assert bad_sha.error_code == "sha256_mismatch"

    # TF-25 zero-entry ZIP
    zero = extract_zip_inventory(zip_zero_entry())
    assert isinstance(zero, ZipInventory)
    assert zero.outcome == "partial"
    assert zero.entry_count == 0
    assert [g.code for g in zero.gaps] == ["empty_archive"]


def test_zip_security_and_unsupported_archive_failures() -> None:
    for payload, expected_err in (
        (zip_forged_bomb(), "zip_bomb_or_budget_exceeded"),
        (zip_traversal_path(), "unsafe_archive_path"),
        (zip_symlink_entry(), "unsafe_archive_symlink"),
        (zip_case_collision(), "duplicate_case_entry"),
        (zip_partial_encrypted(), "locked_or_unsafe"),
        (rar5_magic(), "unsupported_archive"),
        (rar4_magic(), "unsupported_archive"),
        (tar_archive(), "unsupported_archive"),
        (gz_single_html(), "typed_target_mismatch"),
        (pdf_minimal_digital(), "typed_target_mismatch"),
        (b"plain text", "typed_target_mismatch"),
        (b"", "corrupt_or_empty_archive"),
        (b"PK\x03\x04broken", "corrupt_or_empty_archive"),
    ):
        err = extract_zip_inventory(payload)
        assert isinstance(err, ZipFailure)
        assert err.error_code == expected_err

    # Hop-2 failure parity (TF-02..TF-04, TF-26)
    for payload, locator, expected_err in (
        (zip_forged_bomb(), "payload.txt", "zip_bomb_or_budget_exceeded"),
        (zip_traversal_path(), "../escape.txt", "unsafe_archive_path"),
        (zip_symlink_entry(), "link.txt", "unsafe_archive_symlink"),
        (zip_partial_encrypted(), "secret.txt", "locked_or_unsafe"),
        (rar5_magic(), "a.txt", "unsupported_archive"),
        (b"plain", "a.txt", "typed_target_mismatch"),
    ):
        mem_err = extract_member(payload, locator=locator)
        assert isinstance(mem_err, ZipFailure)
        assert mem_err.error_code == expected_err

    # Cumulative uncompressed budget check across multiple members
    multi_big = build_zip_bytes([("a.bin", b"A" * 60_000), ("b.bin", b"B" * 60_000)])
    budget_err = extract_zip_inventory(
        multi_big, options=ZipOptions(max_total_uncompressed_bytes=100_000)
    )
    assert isinstance(budget_err, ZipFailure)
    assert budget_err.error_code == "zip_bomb_or_budget_exceeded"


def test_xml_extraction_doctype_and_wrong_format_guards() -> None:
    doc = extract_xml(xml_valid_standalone())
    assert isinstance(doc, XmlDocument)
    assert doc.outcome == "usable"
    assert doc.root_tag == "ExtractivesReport"
    assert doc.metadata.encoding == "utf-8"
    assert "Revenue 100" in doc.plain_reading_order
    assert doc == extract_xml(xml_valid_standalone())

    # UTF-8 bytes vs unicode_codepoints spans
    multi_xml = '<?xml version="1.0"?><Report><Amount>£500</Amount></Report>'.encode()
    res_b = extract_xml(multi_xml)
    res_c = extract_xml(multi_xml, options=XmlOptions(span_basis="unicode_codepoints"))
    assert isinstance(res_b, XmlDocument)
    assert isinstance(res_c, XmlDocument)
    assert res_b.text_spans[0].end == len("£500".encode())
    assert res_c.text_spans[0].end == len("£500")

    # TF-06 DOCTYPE rejection + padded comment DOCTYPE
    padded = b'<?xml version="1.0"?><!-- ' + (b"X" * 70_000) + b" --><!DOCTYPE r><r/>"
    for bad in (xml_doctype_reject(), padded):
        err = extract_xml(bad)
        assert isinstance(err, XmlFailure)
        assert err.error_code == "forbidden_xml_doctype"

    for wrong in (
        b"<!DOCTYPE html><html><body>Hi</body></html>",
        xhtml_doctype_admit(),
        pdf_minimal_digital(),
        zip_general_multi(),
        build_gzip_bytes(xml_valid_standalone()),
        b"Just plain text",
    ):
        err = extract_xml(wrong)
        assert isinstance(err, XmlFailure)
        assert err.error_code == "typed_target_mismatch"

    for bad_syntax in (b"", b"   \n\t  ", b"<Root><Unclosed>"):
        err = extract_xml(bad_syntax)
        assert isinstance(err, XmlFailure)
        assert err.error_code == "corrupt_or_empty_document"

    # empty_static across <empty/> modes
    empty_xml = b'<?xml version="1.0"?><empty/>'
    allow = extract_xml(empty_xml, options=XmlOptions(allow_empty_static=True))
    assert isinstance(allow, XmlDocument)
    assert allow.outcome == "usable"
    assert allow.plain_reading_order == ""

    fail = extract_xml(
        empty_xml,
        options=XmlOptions(
            allow_empty_static=False, escalation_policy="fail_on_unusable"
        ),
    )
    assert isinstance(fail, XmlFailure)
    assert fail.error_code == "empty_static"

    partial = extract_xml(empty_xml)
    assert isinstance(partial, XmlDocument)
    assert partial.outcome == "partial"
    assert [g.code for g in partial.gaps] == ["empty_static"]
