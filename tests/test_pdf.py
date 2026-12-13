"""Wave 2 comprehensive unit and feature tests for ``doc_extract.pdf``."""

from __future__ import annotations

import time
from pathlib import Path

from doc_extract.pdf import (
    PdfDocument,
    PdfFailure,
    PdfOptions,
    extract_attachment,
    extract_pdf,
)
from tests.evaluation.fixtures.archives import (
    gz_single_html,
    text_valid_utf8,
    zip_general_multi,
)
from tests.evaluation.fixtures.pdf import (
    _font_obj,
    _image_xobject,
    _stream_obj,
    _text_block,
    build_pdf,
    pdf_annual_report_figures_and_charts,
    pdf_annual_report_statements,
    pdf_disallowed_filter,
    pdf_embedded_attachment,
    pdf_flate_bomb_65mib,
    pdf_inline_raster_formula,
    pdf_issb_sustainability_report,
    pdf_letterhead_scan,
    pdf_minimal_digital,
    pdf_owner_encrypted,
    pdf_scale_100p,
    pdf_split_table_multipage,
    pdf_strikeout_annotation,
    pdf_subword_uri_links,
    pdf_tiled_signatures,
    pdf_two_column_summary,
    pdf_user_locked,
    pdf_zero_page_tiny,
)


def test_pdf_security_filters_budget_locks_and_tiny_fast_fail(tmp_path: Path) -> None:
    # TF-08: Disallowed PDF stream filter
    err08 = extract_pdf(pdf_disallowed_filter())
    assert isinstance(err08, PdfFailure)
    assert err08.error_code == "disallowed_pdf_filter"

    # TF-09: > 64 MiB FlateDecode bomb bounded rejection
    err09 = extract_pdf(pdf_flate_bomb_65mib())
    assert isinstance(err09, PdfFailure)
    assert err09.error_code == "pdf_decoded_budget_exceeded"

    # TF-32: Zero-page 69-byte tiny.pdf fails cleanly and fast
    tiny = pdf_zero_page_tiny()
    assert isinstance(extract_pdf(tiny), PdfFailure)
    t0 = time.perf_counter()
    err32 = extract_pdf(tiny)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert isinstance(err32, PdfFailure)
    assert err32.error_code == "corrupt_or_empty_document"
    assert elapsed_ms < 250.0

    # TF-70 & TF-71: Owner-encrypted opens with notice; user-locked fails closed
    res70 = extract_pdf(pdf_owner_encrypted())
    assert isinstance(res70, PdfDocument)
    assert res70.outcome == "usable"
    assert res70.metadata.owner_permissions is True
    assert "owner_permissions_notice" in res70.metadata.computed_notices
    assert "Owner-restricted disclosure text" in res70.plain_reading_order

    err71 = extract_pdf(pdf_user_locked())
    assert isinstance(err71, PdfFailure)
    assert err71.error_code == "locked_or_unsafe"

    # Wrong formats fail with typed_target_mismatch
    for wrong in (
        b"<html><body>Hi</body></html>",
        zip_general_multi(),
        gz_single_html(),
        text_valid_utf8(),
    ):
        err_wrong = extract_pdf(wrong)
        assert isinstance(err_wrong, PdfFailure)
        assert err_wrong.error_code == "typed_target_mismatch"

    # Unsafe symlink rejected via _security.fs
    target = tmp_path / "real.pdf"
    target.write_bytes(pdf_minimal_digital())
    sym = tmp_path / "link.pdf"
    sym.symlink_to(target)
    err_sym = extract_pdf(sym)
    assert isinstance(err_sym, PdfFailure)
    assert err_sym.error_code == "unsafe_filesystem_path"


def test_pdf_reading_order_tables_attachments_and_scale() -> None:
    # TF-30: Aligned key-value two-column table without Markdown markers
    res30 = extract_pdf(
        pdf_two_column_summary(), options=PdfOptions(include_markdown=True)
    )
    assert isinstance(res30, PdfDocument)
    assert res30.outcome == "usable"
    assert "#" not in res30.plain_reading_order
    assert "**" not in res30.plain_reading_order
    pos_curr = res30.plain_reading_order.index("1 Specified Currency:")
    pos_eur = res30.plain_reading_order.index("EUR", pos_curr)
    pos_nom = res30.plain_reading_order.index("2 Aggregate Nominal Amount:", pos_eur)
    pos_amt = res30.plain_reading_order.index("EUR 25,000,000", pos_nom)
    pos_isin = res30.plain_reading_order.index("ISIN:", pos_amt)
    assert res30.plain_reading_order.index("XS3030091329", pos_isin) > pos_isin
    assert res30.markdown is not None

    # True multi-column prose layout reads left column top-to-bottom before right column
    prose_cols = _stream_obj(
        _text_block(
            [
                (72, 740, "Left column paragraph line one continues here."),
                (72, 720, "Left column line two finishes the first idea."),
                (72, 700, "Left column line three covers details."),
                (72, 680, "Left column line four closes section A."),
                (330, 745, "Right column begins section B after left."),
                (330, 725, "Right column second sentence stays on right."),
                (330, 705, "Right column third sentence follows cleanly."),
                (330, 685, "Right column closes the page."),
            ]
        )
    )
    prose_pdf = build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            prose_cols,
        ]
    )
    res_prose = extract_pdf(prose_pdf)
    assert isinstance(res_prose, PdfDocument)
    assert res_prose.plain_reading_order.index(
        "Left column line four"
    ) < res_prose.plain_reading_order.index("Right column begins")

    # TF-31: Cross-page split table linking
    res31 = extract_pdf(pdf_split_table_multipage())
    assert isinstance(res31, PdfDocument)
    assert res31.outcome == "usable"
    assert len(res31.pages) == 2
    assert "23 Final Redemption Amount" in res31.pages[0].plain_text
    assert "index applies to redemption amount" in res31.pages[1].plain_text
    assert len(res31.tables) == 1
    assert res31.tables[0].page_numbers == (1, 2)

    # TF-37: Subword URI annotations do not break words
    res37 = extract_pdf(pdf_subword_uri_links())
    assert isinstance(res37, PdfDocument)
    assert res37.outcome == "usable"
    assert (
        "European Bank for Reconstruction and Development" in res37.plain_reading_order
    )

    # TF-38: /EmbeddedFiles Hop-2 artifact pull and SHA-256 check
    src38 = pdf_embedded_attachment()
    res38 = extract_pdf(src38)
    assert isinstance(res38, PdfDocument)
    assert res38.outcome == "partial"
    assert "Base Pricing Supplement Document" in res38.plain_reading_order
    assert [a.locator for a in res38.attachments] == ["terms.txt"]
    assert [g.code for g in res38.gaps] == ["embedded_document_not_expanded"]
    expected_sha = "a44e2e1f6c75085ff26fa05bd6d9b1c0f075a3b647b117dbef143b4442ff2033"
    assert res38.attachments[0].sha256 == expected_sha
    assert (
        extract_attachment(src38, locator="terms.txt", expected_sha256=expected_sha)
        == b"Attached terms payload\n"
    )
    assert isinstance(
        extract_attachment(src38, locator="terms.txt", expected_sha256="0" * 64),
        PdfFailure,
    )
    assert isinstance(extract_attachment(src38, locator="missing.txt"), PdfFailure)

    # TF-39: 100-page scale and framing-free PdfSpan verification
    res39 = extract_pdf(pdf_scale_100p())
    assert isinstance(res39, PdfDocument)
    assert res39.outcome == "usable"
    assert len(res39.pages) == 100
    assert "Page 1 Row 1: Amount 1000.00 GBP" in res39.pages[0].plain_text
    assert "Page 100 Row 8: Amount 1997.00 GBP" in res39.pages[99].plain_text
    assert "[Page 1]" in res39.plain_reading_order
    raw_bytes = res39.plain_reading_order.encode("utf-8")
    for sp in res39.text_spans[:25]:
        seg = raw_bytes[sp.start : sp.end].decode("utf-8")
        assert "[Page " not in seg


def test_pdf_rasters_strikeout_cropbox_spacers_forms_and_reports() -> None:
    # TF-33: Letterhead + >=50% raster -> needs_ocr / fail_on_unusable
    res33 = extract_pdf(pdf_letterhead_scan())
    assert isinstance(res33, PdfDocument)
    assert res33.outcome == "needs_ocr"
    assert res33.pages[0].is_image_dominated is True
    assert res33.pages[0].raster_coverage_ratio >= 0.50
    assert any(g.code == "image_dominated" for g in res33.gaps)

    fail33 = extract_pdf(
        pdf_letterhead_scan(),
        options=PdfOptions(escalation_policy="fail_on_unusable"),
    )
    assert isinstance(fail33, PdfFailure)
    assert fail33.error_code == "raster_dominated"

    # TF-34: ~1.7% inline formula -> partial + inline_raster_omission
    res34 = extract_pdf(pdf_inline_raster_formula())
    assert isinstance(res34, PdfDocument)
    assert res34.outcome == "partial"
    assert "Compounded SOFR will be calculated" in res34.plain_reading_order
    assert "Where d means the number of calendar days." in res34.plain_reading_order
    assert [g.code for g in res34.gaps] == ["inline_raster_omission"]

    # TF-35: /StrikeOut annotation excludes crossed text
    res35 = extract_pdf(pdf_strikeout_annotation())
    assert isinstance(res35, PdfDocument)
    assert res35.outcome == "partial"
    assert "MiFIR product governance" in res35.plain_reading_order
    assert "UK MiFIR" not in res35.plain_reading_order
    assert [g.code for g in res35.gaps] == ["strikeout_annotation"]

    # TF-36: 90 tiled micro-images consolidated into one suppression_summary gap
    res36 = extract_pdf(pdf_tiled_signatures())
    assert isinstance(res36, PdfDocument)
    assert res36.outcome == "partial"
    assert "Signed on behalf of the Issuer:" in res36.plain_reading_order
    assert [g.code for g in res36.gaps] == ["suppression_summary"]
    assert res36.gaps[0].count == 90

    # TF-76 & TF-77: annual report charts & ISSB S1/S2 sustainability PDF
    res76 = extract_pdf(pdf_annual_report_figures_and_charts())
    assert isinstance(res76, PdfDocument)
    assert res76.outcome == "partial"
    assert "2,150" in res76.pages[0].plain_text
    assert any(g.code == "image_dominated" for g in res76.gaps)

    res_stmt = extract_pdf(pdf_annual_report_statements())
    assert isinstance(res_stmt, PdfDocument)
    assert res_stmt.outcome == "usable"
    assert len(res_stmt.tables) == 2
    assert "GBP m" in res_stmt.tables[0].unit_qualifiers

    res77 = extract_pdf(pdf_issb_sustainability_report())
    assert isinstance(res77, PdfDocument)
    assert res77.outcome == "partial"
    assert "14,250" in res77.pages[0].plain_text
    assert "USD 95 / tCO2e" in res77.pages[0].plain_text
    assert any("tCO2e" in t.unit_qualifiers for t in res77.tables)
    assert any(g.code == "image_dominated" for g in res77.gaps)

    # Tight /CropBox clipping excludes out-of-box characters + emits cropbox_clipping
    crop_pdf = build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/CropBox[50 50 550 700]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(
                _text_block([(25, 730, "OUTSIDE MARGIN"), (100, 600, "INSIDE CROP")])
            ),
        ]
    )
    res_crop = extract_pdf(crop_pdf)
    assert isinstance(res_crop, PdfDocument)
    assert res_crop.outcome == "partial"
    assert "INSIDE CROP" in res_crop.plain_reading_order
    assert "OUTSIDE" not in res_crop.plain_reading_order
    assert [g.code for g in res_crop.gaps] == ["cropbox_clipping"]

    # <= 2pt spacer image (< 0.5% crop area) ignored cleanly -> usable
    spacer_pdf = build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>/XObject<</Sp 6 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(
                _text_block([(72, 700, "Clean page")])
                + b"\nq 1 0 0 1 72 680 cm /Sp Do Q\n"
            ),
            _image_xobject(b"\x00", filter_name="FlateDecode"),
        ]
    )
    res_spacer = extract_pdf(spacer_pdf)
    assert isinstance(res_spacer, PdfDocument)
    assert res_spacer.outcome == "usable"
    assert res_spacer.gaps == ()

    # Form XObject transform carries nested /Image -> inline_raster_omission
    form_obj = _stream_obj(
        b"q 200 0 0 40 0 0 cm /ImChild Do Q",
        extra_dict="/Type/XObject/Subtype/Form/BBox[0 0 300 100]/Resources<</XObject<</ImChild 7 0 R>>>>",
    )
    form_pdf = build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>/XObject<</Fm 6 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(
                _text_block([(72, 740, "Form page prose")])
                + b"\nq 1 0 0 1 72 600 cm /Fm Do Q\n"
            ),
            form_obj,
            _image_xobject(
                b"x\x9cc\x00\x00\x00\x01\x00\x01", filter_name="FlateDecode"
            ),
        ]
    )
    res_form = extract_pdf(form_pdf)
    assert isinstance(res_form, PdfDocument)
    assert res_form.outcome == "partial"
    assert [g.code for g in res_form.gaps] == ["inline_raster_omission"]
    assert extract_pdf(form_pdf) == res_form

    # Form XObject recursion depth limit stops nested image scan at depth=0
    res_depth0 = extract_pdf(form_pdf, options=PdfOptions(max_form_xobject_depth=0))
    assert isinstance(res_depth0, PdfDocument)
    assert res_depth0.outcome == "usable"
    assert res_depth0.gaps == ()

    # Blank non-raster page handles allow_empty_static and fail_on_unusable modes
    blank_pdf = build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]>>",
        ]
    )
    blank_allow = extract_pdf(blank_pdf, options=PdfOptions(allow_empty_static=True))
    assert isinstance(blank_allow, PdfDocument)
    assert blank_allow.outcome == "usable"

    blank_partial = extract_pdf(blank_pdf)
    assert isinstance(blank_partial, PdfDocument)
    assert blank_partial.outcome == "partial"
    assert [g.code for g in blank_partial.gaps] == ["empty_static"]

    blank_fail = extract_pdf(
        blank_pdf, options=PdfOptions(escalation_policy="fail_on_unusable")
    )
    assert isinstance(blank_fail, PdfFailure)
    assert blank_fail.error_code == "empty_static"
