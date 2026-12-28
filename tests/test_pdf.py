"""Wave 2 comprehensive unit and feature tests for ``doc_extract.pdf``."""

from __future__ import annotations

import base64
import io
import time
import zlib
from pathlib import Path

import pypdf
import pytest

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


def _build_stream_pdf(
    extra_stream: bytes,
    *,
    filter_str: str,
    subtype: str | None = None,
    as_contents: bool = True,
    as_embedded: bool = False,
) -> bytes:
    st_dict = f"<</Filter{filter_str}/Length {len(extra_stream)}"
    if subtype:
        st_dict += f"/Subtype{subtype}"
    st_dict += ">>\nstream\n" + extra_stream.decode("latin-1") + "\nendstream"
    objs = [
        b"<</Type/Catalog/Pages 2 0 R"
        + (b"/Names 6 0 R" if as_embedded else b"")
        + b">>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        (
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents "
            + (b"5 0 R>>" if as_contents else b"5 0 R/Names 6 0 R>>")
        ),
        _font_obj(),
        st_dict.encode("latin-1")
        if as_contents
        else _stream_obj(_text_block([(72, 720, "Safe text")])),
    ]
    if as_embedded:
        objs.append(b"<</EmbeddedFiles<</Names[(bomb.txt) 7 0 R]>>>>")
        objs.append(b"<</Type/Filespec/F(bomb.txt)/EF<</F 8 0 R>>>>")
        objs.append(st_dict.encode("latin-1"))
    return build_pdf(objs)


def test_pdf_review_security_and_geometry_regressions() -> None:
    # 1. /Subtype /Image spoofing on /Contents and /EmbeddedFile cannot bypass budget or allowlist
    spoof_bytes = zlib.compress(b"BT /F1 12 Tf 72 720 Td (Hi) Tj ET" + b" " * 4096)
    spoof_contents = _build_stream_pdf(
        spoof_bytes, filter_str="/FlateDecode", subtype="/Image", as_contents=True
    )
    err_sp_c = extract_pdf(
        spoof_contents, options=PdfOptions(max_decoded_stream_bytes=512)
    )
    assert isinstance(err_sp_c, PdfFailure)
    assert err_sp_c.error_code == "pdf_decoded_budget_exceeded"

    spoof_emb = _build_stream_pdf(
        b"\xff\xd8\xff\xd9",
        filter_str="/DCTDecode",
        subtype="/Image",
        as_contents=False,
        as_embedded=True,
    )
    err_sp_e = extract_pdf(spoof_emb)
    assert isinstance(err_sp_e, PdfFailure)
    assert err_sp_e.error_code == "disallowed_pdf_filter"

    # 2. Chained filter bomb, RLE bomb, and owner-encrypted Flate bomb fail bounded
    chained = zlib.compress(zlib.compress(b" " * 4096))
    err_chain = extract_pdf(
        _build_stream_pdf(chained, filter_str="[/FlateDecode /FlateDecode]"),
        options=PdfOptions(max_decoded_stream_bytes=512),
    )
    assert isinstance(err_chain, PdfFailure)
    assert err_chain.error_code == "pdf_decoded_budget_exceeded"

    rle_bomb = bytes([129, 65]) * 10
    err_rle = extract_pdf(
        _build_stream_pdf(rle_bomb, filter_str="/RunLengthDecode"),
        options=PdfOptions(max_decoded_stream_bytes=512),
    )
    assert isinstance(err_rle, PdfFailure)
    assert err_rle.error_code == "pdf_decoded_budget_exceeded"

    writer = pypdf.PdfWriter()
    pg = writer.add_blank_page(612, 792)
    enc_st = pypdf.generic.StreamObject()
    enc_st.set_data(b" " * 4096)
    enc_st[pypdf.generic.NameObject("/Filter")] = pypdf.generic.NameObject(
        "/FlateDecode"
    )
    enc_st._data = zlib.compress(b" " * 4096)
    pg[pypdf.generic.NameObject("/Contents")] = writer._add_object(enc_st)
    writer.encrypt("", "owner-secret", algorithm="RC4-128")
    buf = io.BytesIO()
    writer.write(buf)
    err_enc = extract_pdf(
        buf.getvalue(), options=PdfOptions(max_decoded_stream_bytes=512)
    )
    assert isinstance(err_enc, PdfFailure)
    assert err_enc.error_code == "pdf_decoded_budget_exceeded"

    # 3. /ObjStm disallowed filter fails cleanly before page catalog read
    objstm_pdf = build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]>>",
            b"<</Type/ObjStm/N 1/First 4/Filter/CustomBombDecode/Length 4>>\nstream\n1 0 \nendstream",
        ]
    )
    err_ostm = extract_pdf(objstm_pdf)
    assert isinstance(err_ostm, PdfFailure)
    assert err_ostm.error_code == "disallowed_pdf_filter"

    # 4. Rotated /Rotate 270 landscape table keeps row/col order and StrikeOut preserves words
    rot_stream = (
        b"BT /F1 12 Tf "
        b"0 -1 1 0 500 500 Tm (Row1Label) Tj "
        b"0 -1 1 0 500 200 Tm (100.0) Tj "
        b"0 -1 1 0 400 500 Tm (Row2Label) Tj "
        b"0 -1 1 0 400 200 Tm (200.0) Tj "
        b"ET"
    )
    rot_pdf = build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/Rotate 270/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(rot_stream),
        ]
    )
    res_rot = extract_pdf(rot_pdf)
    assert isinstance(res_rot, PdfDocument)
    assert "Row1Label\t100.0\nRow2Label\t200.0" in res_rot.plain_reading_order

    rot_strike_pdf = build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/Rotate 270/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Annots[6 0 R]/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(rot_stream),
            b"<</Type/Annot/Subtype/StrikeOut/Rect[390 150 420 220]>>",
        ]
    )
    res_rot_s = extract_pdf(rot_strike_pdf)
    assert isinstance(res_rot_s, PdfDocument)
    assert "Row1Label\t100.0\nRow2Label" in res_rot_s.plain_reading_order
    assert "200.0" not in res_rot_s.plain_reading_order
    assert [g.code for g in res_rot_s.gaps] == ["strikeout_annotation"]

    # 5. Multi-quad /StrikeOut covers both quads without leaking second line
    mq_stream = _text_block([(72, 720, "DropOne KeepA"), (72, 680, "DropTwo KeepB")])
    mq_annot = (
        b"<</Type/Annot/Subtype/StrikeOut/Rect[70 675 125 732]"
        b"/QuadPoints[72 732 120 732 72 715 120 715 72 692 120 692 72 675 120 675]>>"
    )
    mq_pdf = build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Annots[6 0 R]/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(mq_stream),
            mq_annot,
        ]
    )
    res_mq = extract_pdf(mq_pdf)
    assert isinstance(res_mq, PdfDocument)
    assert "DropOne" not in res_mq.plain_reading_order
    assert "DropTwo" not in res_mq.plain_reading_order
    assert (
        "KeepA" in res_mq.plain_reading_order and "KeepB" in res_mq.plain_reading_order
    )

    # 6. Literal string "(Q) Tj" does not corrupt CTM stack before raster Do + unicode_codepoints spans
    ctm_str_stream = (
        _text_block([(72, 760, "Q & A Summary £100")])
        + b"\nq 580 0 0 700 16 20 cm BT /F1 1 Tf 0 0 Td (Q) Tj ET /Im1 Do Q\n"
    )
    tiny_px = _image_xobject(
        b"x\x9cc\x00\x00\x00\x01\x00\x01", filter_name="FlateDecode"
    )
    res_ctm = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>/XObject<</Im1 6 0 R>>>>/Contents 5 0 R>>",
                _font_obj(),
                _stream_obj(ctm_str_stream),
                tiny_px,
            ]
        ),
        options=PdfOptions(span_basis="unicode_codepoints"),
    )
    assert isinstance(res_ctm, PdfDocument)
    assert res_ctm.pages[0].raster_coverage_ratio >= 0.50
    assert res_ctm.pages[0].is_image_dominated is True
    assert res_ctm.outcome == "needs_ocr"
    sp = res_ctm.text_spans[0]
    assert sp.basis == "unicode_codepoints"
    assert res_ctm.plain_reading_order[sp.start : sp.end].startswith("Q & A Summary")

    # 7. Non-BMP surrogate char (U+1D465 italic x via Type0/ToUnicode) aligns box under StrikeOut
    cmap = (
        b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
        b"/CMapType 2 def 1 begincodespacerange <0000> <FFFF> endcodespacerange\n"
        b"2 beginbfchar <0001> <D835DC65> <0002> <0042> endbfchar\n"
        b"endcmap CMapName currentdict /CMap defineresource pop end end"
    )
    nonbmp_pdf = build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F0 4 0 R>>>>/Annots[9 0 R]/Contents 8 0 R>>",
            b"<</Type/Font/Subtype/Type0/BaseFont/Helvetica/Encoding/Identity-H/DescendantFonts[5 0 R]/ToUnicode 7 0 R>>",
            b"<</Type/Font/Subtype/CIDFontType2/BaseFont/Helvetica/CIDSystemInfo<</Registry(Adobe)/Ordering(Identity)/Supplement 0>>/FontDescriptor 6 0 R/W[0[500 500 500]]>>",
            b"<</Type/FontDescriptor/FontName/Helvetica/Flags 32/FontBBox[0 -200 1000 900]/ItalicAngle 0/Ascent 750/Descent -200/CapHeight 700/StemV 80>>",
            _stream_obj(cmap),
            _stream_obj(
                b"BT /F0 12 Tf 72 720 Td <00010002> Tj 200 0 Td <00010002> Tj ET"
            ),
            b"<</Type/Annot/Subtype/StrikeOut/Rect[260 710 320 735]>>",
        ]
    )
    res_nb = extract_pdf(nonbmp_pdf)
    assert isinstance(res_nb, PdfDocument)
    assert "\U0001d465B" in res_nb.plain_reading_order
    assert res_nb.outcome == "partial"
    assert [g.code for g in res_nb.gaps] == ["strikeout_annotation"]

    # 8. Unpaired UTF-16 surrogate in /ToUnicode does not crash span UTF-8 encoding
    lone_cmap = (
        b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
        b"/CMapType 2 def 1 begincodespacerange <0000> <FFFF> endcodespacerange\n"
        b"2 beginbfchar <0001> <D835> <0002> <004F> endbfchar\n"
        b"endcmap CMapName currentdict /CMap defineresource pop end end"
    )
    lone_pdf = build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F0 4 0 R>>>>/Annots[9 0 R]/Contents 8 0 R>>",
            b"<</Type/Font/Subtype/Type0/BaseFont/Helvetica/Encoding/Identity-H/DescendantFonts[5 0 R]/ToUnicode 7 0 R>>",
            b"<</Type/Font/Subtype/CIDFontType2/BaseFont/Helvetica/CIDSystemInfo<</Registry(Adobe)/Ordering(Identity)/Supplement 0>>/FontDescriptor 6 0 R/W[0[500 500 500]]>>",
            b"<</Type/FontDescriptor/FontName/Helvetica/Flags 32/FontBBox[0 -200 1000 900]/ItalicAngle 0/Ascent 750/Descent -200/CapHeight 700/StemV 80>>",
            _stream_obj(lone_cmap),
            _stream_obj(b"BT /F0 12 Tf 72 720 Td <00010002> Tj ET"),
            b"<</Type/Annot/Subtype/StrikeOut/Rect[20 20 30 30]>>",
        ]
    )
    res_lone = extract_pdf(lone_pdf)
    assert isinstance(res_lone, PdfDocument)
    assert "O" in res_lone.plain_reading_order
    assert len(res_lone.text_spans) >= 1

    # 9. Valid /LZWDecode (>512 codes -> bit width increment) + LZW bomb rejection
    lzw_lines = [
        f"({' '.join(f'Token{j:03d}-{chr(65 + j % 26)}{chr(97 + (j * 7) % 26)}' for j in range(row, row + 7))}) Tj 0 -16 Td"
        for row in range(0, 280, 7)
    ]
    lzw_plain = b"BT /F1 8 Tf 72 760 Td " + " ".join(lzw_lines).encode("ascii") + b" ET"
    lzw_encoded = pypdf.filters._LzwCodec().encode(lzw_plain)  # type: ignore[attr-defined]
    lzw_stream = (
        f"<</Filter/LZWDecode/Length {len(lzw_encoded)}>>\nstream\n".encode("ascii")
        + lzw_encoded
        + b"\nendstream"
    )
    res_lzw = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
                _font_obj(),
                lzw_stream,
            ]
        )
    )
    assert isinstance(res_lzw, PdfDocument)
    assert res_lzw.outcome == "usable"
    assert res_lzw.decoded_stream_bytes == len(lzw_plain)
    assert "Token000-Aa" in res_lzw.plain_reading_order
    assert "Token279-" in res_lzw.plain_reading_order

    lzw_bomb_data = pypdf.filters._LzwCodec().encode(b"A" * 20_000)  # type: ignore[attr-defined]
    res_lzw_bomb = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
                _font_obj(),
                f"<</Filter/LZWDecode/Length {len(lzw_bomb_data)}>>\nstream\n".encode(
                    "ascii"
                )
                + lzw_bomb_data
                + b"\nendstream",
            ]
        ),
        options=PdfOptions(max_decoded_stream_bytes=4096),
    )
    assert isinstance(res_lzw_bomb, PdfFailure)
    assert res_lzw_bomb.error_code == "pdf_decoded_budget_exceeded"

    # 10. Valid /ASCII85Decode (with z quad) and invalid overflow tuples fail closed
    a85_prefix = _text_block([(72, 720, "ASCII85 Revenue 42m")]) + b"\n%"
    a85_pad = (4 - len(a85_prefix) % 4) % 4
    a85_plain = a85_prefix + b" " * a85_pad + b"\x00\x00\x00\x00"
    a85_data = base64.a85encode(a85_plain, adobe=False) + b"~>"
    assert b"z" in a85_data
    res_a85 = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
                _font_obj(),
                f"<</Filter/ASCII85Decode/Length {len(a85_data)}>>\nstream\n".encode(
                    "ascii"
                )
                + a85_data
                + b"\nendstream",
            ]
        )
    )
    assert isinstance(res_a85, PdfDocument)
    assert "ASCII85 Revenue 42m" in res_a85.plain_reading_order
    assert res_a85.decoded_stream_bytes == len(a85_plain)

    for bad_a85 in (b"uuuuu~>", b"u~>"):
        res_bad_a85 = extract_pdf(
            build_pdf(
                [
                    b"<</Type/Catalog/Pages 2 0 R>>",
                    b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                    b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R>>",
                    f"<</Filter/ASCII85Decode/Length {len(bad_a85)}>>\nstream\n".encode(
                        "ascii"
                    )
                    + bad_a85
                    + b"\nendstream",
                ]
            )
        )
        assert isinstance(res_bad_a85, PdfFailure)
        assert res_bad_a85.error_code == "corrupt_or_empty_document"

    # 11. 24pt display heading with descenders does not split mid-word across orientations
    big_pdf_0 = build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(b"BT /F1 24 Tf 72 720 Td (Top gap gym Qty) Tj ET"),
        ]
    )
    res_big_0 = extract_pdf(big_pdf_0)
    assert isinstance(res_big_0, PdfDocument)
    assert "Top gap gym Qty" in res_big_0.plain_reading_order
    assert res_big_0.tables == ()

    big_pdf_270 = build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/Rotate 270/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(b"BT /F1 24 Tf 100 100 Td (Top gap gym Qty) Tj ET"),
        ]
    )
    res_big_270 = extract_pdf(big_pdf_270)
    assert isinstance(res_big_270, PdfDocument)
    assert "Top gap gym Qty" in res_big_270.plain_reading_order
    assert res_big_270.tables == ()

    # 12. Indirect /Contents array with spoofed /Subtype /Image is caught
    big_bomb = zlib.compress(b"A" * 200_000, level=9)
    res_ind_arr = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R>>",
                b"[5 0 R]",
                f"<</Subtype/Image/Filter/FlateDecode/Length {len(big_bomb)}>>\nstream\n".encode(
                    "ascii"
                )
                + big_bomb
                + b"\nendstream",
            ]
        ),
        options=PdfOptions(max_decoded_stream_bytes=4096),
    )
    assert isinstance(res_ind_arr, PdfFailure)
    assert res_ind_arr.error_code == "pdf_decoded_budget_exceeded"


def test_pdf_wave3_fidelity_and_triage_regressions() -> None:
    # 1. Zero-text vector/raster scan page (>=1024 B content without BT) -> needs_ocr
    vector_scan_ops = b"0.1 w\n" + b"10 10 m 200 200 l S\n" * 60
    assert len(vector_scan_ops) >= 1024 and b"BT" not in vector_scan_ops
    res_vec = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R>>",
                _stream_obj(vector_scan_ops),
            ]
        )
    )
    assert isinstance(res_vec, PdfDocument)
    assert res_vec.outcome == "needs_ocr"
    assert any(g.code == "image_dominated" for g in res_vec.gaps)

    # 2. >=20 distinct micro-tile XObjects consolidate cleanly via suppression_summary
    img_data = zlib.compress(b"\x80", level=9)
    tile_xobjs = [
        _image_xobject(img_data, filter_name="FlateDecode") for _ in range(22)
    ]
    tile_refs = " ".join(f"/ImT{i} {6 + i} 0 R" for i in range(22))
    tile_ops = "\n".join(
        f"q 6 0 0 4 {72 + (i % 6) * 8} {120 + (i // 6) * 6} cm /ImT{i} Do Q"
        for i in range(22)
    ).encode("ascii")
    res_tiles = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                (
                    f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]"
                    f"/Resources<</Font<</F1 4 0 R>>/XObject<<{tile_refs}>>>>/Contents 5 0 R>>"
                ).encode("ascii"),
                _font_obj(),
                _stream_obj(
                    _text_block([(72, 720, "Signed micro tiles")]) + b"\n" + tile_ops
                ),
                *tile_xobjs,
            ]
        )
    )
    assert isinstance(res_tiles, PdfDocument)
    assert res_tiles.outcome == "partial"
    assert any(g.code == "suppression_summary" for g in res_tiles.gaps)
    assert not any(g.code == "inline_raster_omission" for g in res_tiles.gaps)

    # 3. Small decorative logo (< 0.012 page area) stays usable without inline omission gap
    res_logo = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>/XObject<</Logo 6 0 R>>>>/Contents 5 0 R>>",
                _font_obj(),
                _stream_obj(
                    _text_block([(72, 700, "Quarterly Note with small header logo.")])
                    + b"\nq 60 0 0 50 72 730 cm /Logo Do Q\n"
                ),
                _image_xobject(img_data, filter_name="FlateDecode"),
            ]
        )
    )
    assert isinstance(res_logo, PdfDocument)
    assert res_logo.outcome == "usable"
    assert res_logo.gaps == ()

    # 4. Separate Td/Tm spans preserve bold-like amount tokens and two-column prose order
    col_stream = _text_block(
        [
            (72, 720, "Left column paragraph one opens with Principal EUR"),
            (250, 720, "25,000,000"),
            (72, 705, "Left column paragraph two explains the coupon rate schedule."),
            (
                72,
                690,
                "Left column paragraph three covers redemption conditions cleanly.",
            ),
            (
                72,
                675,
                "Left column paragraph four confirms settlement conventions today.",
            ),
            (
                420,
                705,
                "Right column section starts with distinct governance disclosures.",
            ),
            (
                420,
                690,
                "Right column paragraph two lists additional covenants and dates.",
            ),
            (
                420,
                675,
                "Right column paragraph three details paying agent contact points.",
            ),
            (
                420,
                660,
                "Right column paragraph four closes the right column summary block.",
            ),
        ]
    )
    res_cols = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 800 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
                _font_obj(),
                _stream_obj(col_stream),
            ]
        )
    )
    assert isinstance(res_cols, PdfDocument)
    assert "25,000,000" in res_cols.plain_reading_order
    l_end = res_cols.plain_reading_order.find("Left column paragraph four")
    r_start = res_cols.plain_reading_order.find("Right column section starts")
    assert 0 <= l_end < r_start

    # 5. Non-BMP table without /StrikeOut preserves PdfTable and column tabs
    nb_cmap = (
        b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
        b"/CMapType 2 def 1 begincodespacerange <0000> <FFFF> endcodespacerange\n"
        b"2 beginbfchar <0001> <D835DC65> <0002> <0042> endbfchar\n"
        b"endcmap CMapName currentdict /CMap defineresource pop end end"
    )
    nb_tbl_pdf = build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F0 4 0 R>>>>/Contents 8 0 R>>",
            b"<</Type/Font/Subtype/Type0/BaseFont/Helvetica/Encoding/Identity-H/DescendantFonts[5 0 R]/ToUnicode 7 0 R>>",
            b"<</Type/Font/Subtype/CIDFontType2/BaseFont/Helvetica/CIDSystemInfo<</Registry(Adobe)/Ordering(Identity)/Supplement 0>>/FontDescriptor 6 0 R/W[0[500 500 500]]>>",
            b"<</Type/FontDescriptor/FontName/Helvetica/Flags 32/FontBBox[0 -200 1000 900]/ItalicAngle 0/Ascent 750/Descent -200/CapHeight 700/StemV 80>>",
            _stream_obj(nb_cmap),
            _stream_obj(
                b"BT /F0 12 Tf 1 0 0 1 72 720 Tm <00010002> Tj "
                b"1 0 0 1 272 720 Tm <00020002> Tj "
                b"1 0 0 1 72 700 Tm <00020002> Tj "
                b"1 0 0 1 272 700 Tm <00020002> Tj ET"
            ),
        ]
    )
    res_nb_tbl = extract_pdf(nb_tbl_pdf)
    assert isinstance(res_nb_tbl, PdfDocument)
    assert "\U0001d465B\tBB" in res_nb_tbl.plain_reading_order
    assert len(res_nb_tbl.tables) == 1
    assert res_nb_tbl.tables[0].rows == (("\U0001d465B", "BB"), ("BB", "BB"))

    # 6. Vertically staggered two-column prose preserves column-major order without false tables
    staggered = _text_block(
        [
            (72, 740, "Left column opening paragraph line one."),
            (320, 732, "Right column opening paragraph line one."),
            (72, 720, "Left column continuation line two."),
            (320, 712, "Right column continuation line two."),
            (72, 700, "Left column continuation line three."),
            (320, 692, "Right column continuation line three."),
            (72, 680, "Left column closing line four."),
            (320, 672, "Right column closing line four."),
        ]
    )
    res_stag = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
                _font_obj(),
                _stream_obj(staggered),
            ]
        )
    )
    assert isinstance(res_stag, PdfDocument)
    assert res_stag.tables == ()
    s_l4 = res_stag.plain_reading_order.find("Left column closing line four.")
    s_r1 = res_stag.plain_reading_order.find("Right column opening paragraph line one.")
    assert 0 <= s_l4 < s_r1


def test_pdf_kv_columns_justified_prose_and_soft_hyphen_regressions() -> None:
    def _one_page(stream: bytes, extra_page_dict: bytes = b"") -> bytes:
        return build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                (
                    b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]"
                    b"/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R"
                    + extra_page_dict
                    + b">>"
                ),
                _font_obj(),
                _stream_obj(stream),
            ]
        )

    # 1. Two-column key-value table with multi-line wrapped right-column values
    # must stay row-paired (never decoupled as two-column newspaper prose).
    kv_wrapped = _text_block(
        [
            (72, 740, "SUMMARY OF THE NOTES"),
            (72, 710, "1 Specified Currency:"),
            (320, 710, "Argentine Peso (ARS), the"),
            (320, 696, "lawful currency of the Republic"),
            (320, 682, "of Argentina, provided that all"),
            (320, 668, "payments shall be made in USD"),
            (72, 650, "2 Nominal Amount:"),
            (320, 650, "ARS 15,000,000,000"),
            (72, 632, "3 Type of Note:"),
            (320, 632, "Zero Coupon"),
            (72, 614, "4 Issue Date:"),
            (320, 614, "7 April 2025"),
            (72, 596, "5 Issue Price:"),
            (320, 596, "71.94 per cent. of the Nominal"),
            (320, 582, "Amount payable in USD"),
            (72, 564, "6 Maturity Date:"),
            (320, 564, "7 April 2026, subject to"),
            (320, 550, "provisions set out in Annex A"),
        ]
    )
    res_kv = extract_pdf(_one_page(kv_wrapped))
    assert isinstance(res_kv, PdfDocument)
    txt_kv = res_kv.plain_reading_order
    p1 = txt_kv.index("1 Specified Currency:")
    p1v = txt_kv.index("Argentine Peso (ARS)", p1)
    p2 = txt_kv.index("2 Nominal Amount:", p1v)
    p2v = txt_kv.index("ARS 15,000,000,000", p2)
    p6 = txt_kv.index("6 Maturity Date:", p2v)
    assert txt_kv.index("7 April 2026", p6) > p6

    # 2. Stream-order key-value table (left labels emitted before right values
    # at matching y-coordinates) reunites each label with its value.
    kv_stream_split = _text_block(
        [
            (72, 720, "17 Zero Coupon Notes:"),
            (72, 700, "(a) Accrual Yield:"),
            (72, 680, "(b) Reference Price:"),
            (72, 660, "(c) Amortised Face Amount:"),
            (72, 640, "(d) Business Day Convention:"),
            (320, 720, "Applicable"),
            (320, 700, "4.145 per cent. per annum"),
            (320, 680, "19.70 per cent. of Nominal Amount"),
            (320, 660, "Not Applicable"),
            (320, 640, "Following Business Day"),
        ]
    )
    res_split = extract_pdf(_one_page(kv_stream_split))
    assert isinstance(res_split, PdfDocument)
    assert "17 Zero Coupon Notes:\tApplicable" in res_split.plain_reading_order
    assert (
        "(a) Accrual Yield:\t4.145 per cent. per annum" in res_split.plain_reading_order
    )
    assert (
        "(d) Business Day Convention:\tFollowing Business Day"
        in res_split.plain_reading_order
    )

    # 3. Justified prose with 14-18pt unaligned inter-word gaps emits spaces, not tabs.
    justified = (
        b"BT /F1 10 Tf "
        b"1 0 0 1 72 720 Tm (the) Tj 1 0 0 1 103 720 Tm (Notes) Tj "
        b"1 0 0 1 146 720 Tm (will) Tj 1 0 0 1 177 720 Tm (constitute) Tj "
        b"1 0 0 1 72 704 Tm (securities) Tj 1 0 0 1 132 704 Tm (under) Tj "
        b"1 0 0 1 175 704 Tm (Swiss) Tj 1 0 0 1 217 704 Tm (law.) Tj "
        b"ET"
    )
    res_just = extract_pdf(_one_page(justified))
    assert isinstance(res_just, PdfDocument)
    assert "the Notes will constitute" in res_just.plain_reading_order
    assert "securities under Swiss law." in res_just.plain_reading_order
    assert "\t" not in res_just.plain_reading_order
    assert res_just.tables == ()

    # 4. Struck-out page keeps quote+comma+quote prose on one fragment (no spurious tabs).
    quote_stream = (
        b"BT /F1 10 Tf "
        b"1 0 0 1 72 740 Tm (UK MiFIR product governance) Tj "
        b'1 0 0 1 72 710 Tm (firm") Tj -1 Ts (,) Tj '
        b'0 Ts ( "manufacturer" or "distributor") Tj '
        b"ET"
    )
    strike_pdf = build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R/Annots[6 0 R]>>",
            _font_obj(),
            _stream_obj(quote_stream),
            b"<</Type/Annot/Subtype/StrikeOut/Rect[70 738 88 752]>>",
        ]
    )
    res_strike = extract_pdf(strike_pdf)
    assert isinstance(res_strike, PdfDocument)
    assert "UK MiFIR" not in res_strike.plain_reading_order
    assert 'firm", "manufacturer" or "distributor"' in res_strike.plain_reading_order
    assert "\t" not in res_strike.plain_reading_order

    # 5. PDFium U+FFFE soft-hyphen sentinel normalizes cleanly to ASCII hyphen '-'.
    sh_cmap = (
        b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
        b"/CMapType 2 def 1 begincodespacerange <0000> <FFFF> endcodespacerange\n"
        b"4 beginbfchar <0001> <004E> <0002> <006F> <0003> <FFFE> <0004> <0053> endbfchar\n"
        b"endcmap CMapName currentdict /CMap defineresource pop end end"
    )
    sh_pdf = build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F0 4 0 R>>>>/Contents 8 0 R>>",
            b"<</Type/Font/Subtype/Type0/BaseFont/Helvetica/Encoding/Identity-H/DescendantFonts[5 0 R]/ToUnicode 7 0 R>>",
            b"<</Type/Font/Subtype/CIDFontType2/BaseFont/Helvetica/CIDSystemInfo<</Registry(Adobe)/Ordering(Identity)/Supplement 0>>/FontDescriptor 6 0 R/W[0[500 500 500 500 500]]>>",
            b"<</Type/FontDescriptor/FontName/Helvetica/Flags 32/FontBBox[0 -200 1000 900]/ItalicAngle 0/Ascent 750/Descent -200/CapHeight 700/StemV 80>>",
            _stream_obj(sh_cmap),
            _stream_obj(b"BT /F0 12 Tf 1 0 0 1 72 720 Tm <0001000200030004> Tj ET"),
        ]
    )
    res_sh = extract_pdf(sh_pdf)
    assert isinstance(res_sh, PdfDocument)
    assert "No-S" in res_sh.plain_reading_order
    assert "\ufffe" not in res_sh.plain_reading_order

    # 6. Struck-out path also normalizes U+FFFE soft-hyphen via _assemble_char_frags.
    sh_strike_pdf = build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F0 4 0 R>>>>/Contents 8 0 R/Annots[9 0 R]>>",
            b"<</Type/Font/Subtype/Type0/BaseFont/Helvetica/Encoding/Identity-H/DescendantFonts[5 0 R]/ToUnicode 7 0 R>>",
            b"<</Type/Font/Subtype/CIDFontType2/BaseFont/Helvetica/CIDSystemInfo<</Registry(Adobe)/Ordering(Identity)/Supplement 0>>/FontDescriptor 6 0 R/W[0[500 500 500 500 500]]>>",
            b"<</Type/FontDescriptor/FontName/Helvetica/Flags 32/FontBBox[0 -200 1000 900]/ItalicAngle 0/Ascent 750/Descent -200/CapHeight 700/StemV 80>>",
            _stream_obj(sh_cmap),
            _stream_obj(
                b"BT /F0 12 Tf 1 0 0 1 72 740 Tm <00010002> Tj "
                b"1 0 0 1 72 710 Tm <0001000200030004> Tj ET"
            ),
            b"<</Type/Annot/Subtype/StrikeOut/Rect[70 738 90 754]>>",
        ]
    )
    res_sh_s = extract_pdf(sh_strike_pdf)
    assert isinstance(res_sh_s, PdfDocument)
    assert "No-S" in res_sh_s.plain_reading_order
    assert "\ufffe" not in res_sh_s.plain_reading_order

    # 7. Left-aligned labels + right-aligned numbers (3-col & 2-col) preserve all columns
    # even when a long label narrows the Col 0 -> Col 1 gap below 22 pt.
    from doc_extract.pdf import _merge_unaligned_prose_gaps, _TextFrag

    fin_rows_3col = [
        [
            _TextFrag("Metric", 72, 740, 102, 750),
            _TextFrag("FY24", 180, 740, 205, 750),
            _TextFrag("FY25", 240, 740, 265, 750),
        ],
        [
            _TextFrag("Revenue", 72, 720, 112, 730),
            _TextFrag("1,234", 178, 720, 205, 730),
            _TextFrag("1,456", 238, 720, 265, 730),
        ],
        [
            _TextFrag("Operating profit", 72, 700, 148, 710),
            _TextFrag("(12,345)", 165, 700, 205, 710),
            _TextFrag("(11,234)", 225, 700, 265, 710),
        ],
        [
            _TextFrag("Net income", 72, 680, 122, 690),
            _TextFrag("85", 192, 680, 205, 690),
            _TextFrag("92", 252, 680, 265, 690),
        ],
    ]
    merged_3 = _merge_unaligned_prose_gaps(fin_rows_3col)
    assert [tuple(f.text for f in r) for r in merged_3] == [
        ("Metric", "FY24", "FY25"),
        ("Revenue", "1,234", "1,456"),
        ("Operating profit", "(12,345)", "(11,234)"),
        ("Net income", "85", "92"),
    ]
    fin_rows_2col = [
        [
            _TextFrag("Revenue", 72, 720, 112, 730),
            _TextFrag("1,234", 178, 720, 205, 730),
        ],
        [
            _TextFrag("Operating profit", 72, 700, 148, 710),
            _TextFrag("(12,345)", 165, 700, 205, 710),
        ],
        [
            _TextFrag("Net income", 72, 680, 122, 690),
            _TextFrag("85", 192, 680, 205, 690),
        ],
    ]
    merged_2 = _merge_unaligned_prose_gaps(fin_rows_2col)
    assert [tuple(f.text for f in r) for r in merged_2] == [
        ("Revenue", "1,234"),
        ("Operating profit", "(12,345)"),
        ("Net income", "85"),
    ]

    # 8. Column-major 2-column prose with full-width header and 3 short colon subheadings
    # stays column-major (does not falsely trigger KV y-regrouping).
    two_col_with_header = _text_block(
        [
            (
                72,
                760,
                "ANNUAL REPORT 2025 STRATEGIC REVIEW AND FINANCIAL GOVERNANCE SUMMARY",
            ),
            (72, 730, "1. Overview:"),
            (72, 716, "The company achieved strong revenue growth across all"),
            (72, 702, "core business segments during the fiscal year ended."),
            (72, 688, "Operating margins expanded by forty basis points."),
            (72, 674, "2. Liquidity:"),
            (72, 660, "Available cash balances remained well above internal"),
            (72, 646, "prudential buffers throughout every reporting period."),
            (72, 632, "3. Outlook:"),
            (72, 618, "Management expects resilient customer demand to hold"),
            (72, 604, "steady into the coming financial year ahead."),
            (370, 730, "Right column begins governance commentary for board"),
            (370, 716, "oversight committees that met quarterly to review"),
            (370, 702, "capital allocation, audit findings, and risk controls."),
            (370, 688, "Independent directors confirmed compliance with all"),
            (370, 674, "applicable listing rules and statutory obligations."),
            (370, 660, "Shareholder engagement sessions covered remuneration"),
            (370, 646, "alignment and long-term sustainability milestones."),
            (370, 632, "Further disclosures appear in the appendix notes."),
            (370, 618, "External auditors issued an unmodified opinion on"),
            (370, 604, "the consolidated financial statements for the year."),
        ]
    )
    res_2c = extract_pdf(_one_page(two_col_with_header))
    assert isinstance(res_2c, PdfDocument)
    assert res_2c.tables == ()
    assert res_2c.plain_reading_order.index(
        "steady into the coming financial year ahead."
    ) < res_2c.plain_reading_order.index("Right column begins governance commentary")

    # 9. Full-width 2-col header + justified prose at same right margin still merges prose,
    # and exact +/-1.0 pt alignment works across half-integer boundaries (100.5 vs 101.5).
    hdr_and_prose = [
        [
            _TextFrag("Issuer:", 72.0, 760.0, 110.0, 770.0),
            _TextFrag("ACME Bank AG", 460.0, 760.0, 540.0, 770.0),
        ],
        [
            _TextFrag("Date:", 72.0, 745.0, 102.0, 755.0),
            _TextFrag("7 April 2025", 470.0, 745.0, 540.0, 755.0),
        ],
        [
            _TextFrag("The Notes constitute direct", 72.0, 700.0, 310.0, 710.0),
            _TextFrag(
                "unsubordinated obligations of the Issuer.", 325.0, 700.0, 540.0, 710.0
            ),
        ],
        [
            _TextFrag("Payments shall be made", 72.0, 686.0, 290.0, 696.0),
            _TextFrag(
                "without deduction for withholding taxes.", 306.0, 686.0, 540.0, 696.0
            ),
        ],
    ]
    merged_hp = _merge_unaligned_prose_gaps(hdr_and_prose)
    assert [len(r) for r in merged_hp] == [2, 2, 1, 1]
    assert (
        merged_hp[2][0].text
        == "The Notes constitute direct unsubordinated obligations of the Issuer."
    )

    half_int_rows = [
        [
            _TextFrag("RowA", 72.0, 720.0, 85.0, 730.0),
            _TextFrag("10", 100.5, 720.0, 115.0, 730.0),
        ],
        [
            _TextFrag("RowB", 72.0, 706.0, 88.0, 716.0),
            _TextFrag("20", 101.5, 706.0, 116.0, 716.0),
        ],
    ]
    half_int_unaligned = [
        [
            _TextFrag("RowA", 72.0, 720.0, 85.0, 730.0),
            _TextFrag("10", 100.5, 720.0, 115.0, 730.0),
        ],
        [
            _TextFrag("RowB", 72.0, 706.0, 88.0, 716.0),
            _TextFrag("20", 101.6, 706.0, 116.1, 716.0),
        ],
    ]
    assert [len(r) for r in _merge_unaligned_prose_gaps(half_int_rows)] == [2, 2]
    assert [len(r) for r in _merge_unaligned_prose_gaps(half_int_unaligned)] == [1, 1]

    # 10. Aligned 1,000-row x 10-fragment table & 1.05pt-offset dense page run in O(N log N) time.
    import time

    aligned_dense = [
        [
            _TextFrag(
                f"c{c}",
                50.0 + c * 40.0,
                2000.0 - r * 2.0,
                72.0 + c * 40.0,
                2008.0 - r * 2.0,
            )
            for c in range(10)
        ]
        for r in range(1000)
    ]
    offset_dense = [
        [
            _TextFrag(
                f"w{c}",
                50.0 + c * 40.0 + (1.05 if r % 2 else 0.0),
                2000.0 - r * 2.0,
                72.0 + c * 40.0 + (1.05 if r % 2 else 0.0),
                2008.0 - r * 2.0,
            )
            for c in range(10)
        ]
        for r in range(1000)
    ]
    t0 = time.perf_counter()
    res_ad = _merge_unaligned_prose_gaps(aligned_dense)
    res_od = _merge_unaligned_prose_gaps(offset_dense)
    assert (time.perf_counter() - t0) < 0.25
    assert all(len(r) == 10 for r in res_ad)
    assert all(len(r) == 10 for r in res_od)


def test_pdf_vlm_microscope_layout_helpers() -> None:
    """Cover doc_extract._pdf.layout helpers: numeric-table gutter rejection, ordinals, and sparse columns."""
    from doc_extract._pdf import layout as lay

    # Wide multi-column numeric table must NOT be split vertically by split_prose_column_bands.
    fin_rows = [
        [
            lay.TextFrag(
                f"Row{i} item label", 40.0, 700.0 - i * 14.0, 120.0, 710.0 - i * 14.0
            ),
            lay.TextFrag("100", 140.0, 700.0 - i * 14.0, 165.0, 710.0 - i * 14.0),
            lay.TextFrag("200", 180.0, 700.0 - i * 14.0, 205.0, 710.0 - i * 14.0),
            lay.TextFrag("300", 220.0, 700.0 - i * 14.0, 245.0, 710.0 - i * 14.0),
            lay.TextFrag("400", 290.0, 700.0 - i * 14.0, 315.0, 710.0 - i * 14.0),
            lay.TextFrag("500", 330.0, 700.0 - i * 14.0, 355.0, 710.0 - i * 14.0),
            lay.TextFrag("600", 370.0, 700.0 - i * 14.0, 395.0, 710.0 - i * 14.0),
            lay.TextFrag("700", 410.0, 700.0 - i * 14.0, 435.0, 710.0 - i * 14.0),
        ]
        for i in range(6)
    ]
    assert lay.split_prose_column_bands(fin_rows) == fin_rows

    # Unbalanced left/right split (e.g. 8 wrapped key lines vs 4 short values) must NOT split.
    unbal = [
        [
            lay.TextFrag(
                f"Wrapped key phrase line {i} text{':' if i == 7 else ''}",
                72.0,
                700.0 - i * 12.0,
                220.0,
                709.0 - i * 12.0,
            ),
            *(
                [
                    lay.TextFrag(
                        "Right value line text here now",
                        300.0,
                        700.0 - i * 12.0,
                        460.0,
                        709.0 - i * 12.0,
                    )
                ]
                if i < 4
                else []
            ),
        ]
        for i in range(8)
    ]
    assert lay.split_prose_column_bands(unbal) == unbal

    # Tight ordinal merges ('3' + 'rd ...') while digit+digit superscript ('6.0' + '3') stays separated.
    ord_row = [
        lay.TextFrag('the "3', 72.0, 700.0, 110.0, 710.0),
        lay.TextFrag('rd Supplementary"', 110.8, 702.0, 200.0, 710.0),
    ]
    num_sup_row = [
        lay.TextFrag("6.0", 72.0, 680.0, 90.0, 690.0),
        lay.TextFrag("3", 90.5, 683.0, 96.0, 690.0),
    ]
    merged_inline = lay.merge_tight_inline_frags([ord_row, num_sup_row])
    assert [f.text for f in merged_inline[0]] == ['the "3rd Supplementary"']
    assert [f.text for f in merged_inline[1]] == ["6.0", "3"]

    # Sparse numeric rows keep empty slots without shifting columns left.
    sparse_table = [
        [
            lay.TextFrag("Alpha", 72.0, 700.0, 110.0, 710.0),
            lay.TextFrag("10.0", 160.0, 700.0, 185.0, 710.0),
            lay.TextFrag("20.0", 220.0, 700.0, 245.0, 710.0),
            lay.TextFrag("30.0", 280.0, 700.0, 305.0, 710.0),
        ],
        [
            lay.TextFrag("Beta", 72.0, 686.0, 105.0, 696.0),
            lay.TextFrag("11.0", 160.0, 686.0, 185.0, 696.0),
            lay.TextFrag("21.0", 220.0, 686.0, 245.0, 696.0),
            lay.TextFrag("31.0", 280.0, 686.0, 305.0, 696.0),
        ],
        [
            lay.TextFrag("Gamma", 72.0, 672.0, 112.0, 682.0),
            lay.TextFrag("12.0", 160.0, 672.0, 185.0, 682.0),
            lay.TextFrag("22.0", 220.0, 672.0, 245.0, 682.0),
            lay.TextFrag("32.0", 280.0, 672.0, 305.0, 682.0),
        ],
        [
            lay.TextFrag("Delta", 72.0, 658.0, 105.0, 668.0),
            lay.TextFrag("23.0", 220.0, 658.0, 245.0, 668.0),
            lay.TextFrag("33.0", 280.0, 658.0, 305.0, 668.0),
        ],
    ]
    aligned = lay.align_numeric_table_columns(sparse_table)
    assert aligned[3] == ["Delta", "", "23.0", "33.0"]

    # Justified prose right-margin alignment merges wide gaps without touching tables.
    just_rows = [
        [
            lay.TextFrag("Rehabilitation", 72.0, 700.0, 150.0, 710.0),
            lay.TextFrag("of", 190.0, 700.0, 200.0, 710.0),
            lay.TextFrag("networks", 240.0, 700.0, 300.0, 710.0),
        ],
        [
            lay.TextFrag("Modernisation", 72.0, 686.0, 148.0, 696.0),
            lay.TextFrag("of", 195.0, 686.0, 205.0, 696.0),
            lay.TextFrag("plants", 250.0, 686.0, 300.0, 696.0),
        ],
        [
            lay.TextFrag("Construction", 72.0, 672.0, 145.0, 682.0),
            lay.TextFrag("of", 188.0, 672.0, 198.0, 682.0),
            lay.TextFrag("stations", 248.0, 672.0, 300.0, 682.0),
        ],
        [
            lay.TextFrag("Upgrading", 72.0, 658.0, 130.0, 668.0),
            lay.TextFrag("of", 182.0, 658.0, 192.0, 668.0),
            lay.TextFrag("capacity", 242.0, 658.0, 300.0, 668.0),
        ],
    ]
    merged_just = lay.merge_unaligned_prose_gaps(just_rows)
    assert [f.text for f in merged_just[0]] == ["Rehabilitation of networks"]

    # Dense 1,000-row layout pipeline stays fast (O(N log N)).
    big_rows = [
        [
            lay.TextFrag(
                f"label{r}", 40.0, 2000.0 - r * 12.0, 100.0, 2009.0 - r * 12.0
            ),
            lay.TextFrag("1,234", 160.0, 2000.0 - r * 12.0, 190.0, 2009.0 - r * 12.0),
            lay.TextFrag("5,678", 240.0, 2000.0 - r * 12.0, 270.0, 2009.0 - r * 12.0),
            lay.TextFrag("9.1%", 320.0, 2000.0 - r * 12.0, 350.0, 2009.0 - r * 12.0),
        ]
        for r in range(1000)
    ]
    t1 = time.perf_counter()
    out_big = lay.align_numeric_table_columns(
        lay.merge_list_markers(
            lay.coalesce_wrapped_kv_rows(
                lay.merge_unaligned_prose_gaps(lay.split_prose_column_bands(big_rows))
            )
        )
    )
    assert (time.perf_counter() - t1) < 0.50
    assert len(out_big) == 1000
    assert all(len(r) == 4 for r in out_big)

    # Narrow fragment sitting on KV split_x must never be duplicated across columns.
    kv_rows = [
        [
            lay.TextFrag("Key A:", 72.0, 740.0, 120.0, 750.0),
            lay.TextFrag("Val A", 300.0, 740.0, 340.0, 750.0),
        ],
        [
            lay.TextFrag("Key B:", 72.0, 720.0, 120.0, 730.0),
            lay.TextFrag("Val B", 300.0, 720.0, 340.0, 730.0),
        ],
        [
            lay.TextFrag("Key C:", 72.0, 700.0, 120.0, 710.0),
            lay.TextFrag("Val C", 300.0, 700.0, 340.0, 710.0),
        ],
        [
            lay.TextFrag("-", 298.5, 658.0, 301.5, 668.0),
            lay.TextFrag("after", 310.0, 658.0, 350.0, 668.0),
        ],
    ]
    coalesced_kv = lay.coalesce_wrapped_kv_rows(kv_rows)
    flat_tokens = [tok for r in coalesced_kv for f in r for tok in f.text.split()]
    assert flat_tokens.count("-") == 1

    # Single dense row of 2,000 slightly staggered fragments stays fast (no O(N^2) scan).
    staggered_row = [
        lay.TextFrag(
            f"t{i}",
            i * 10.0,
            500.0 + (2.0 if i == 0 else 0.0) + (0.2 if i % 2 else 0.0),
            i * 10.0 + 6.0,
            508.0 + (2.0 if i == 0 else 0.0) + (0.2 if i % 2 else 0.0),
        )
        for i in range(2000)
    ]
    t2 = time.perf_counter()
    grouped_stagger = lay.group_rows(staggered_row)
    assert (time.perf_counter() - t2) < 0.25
    assert sum(len(r) for r in grouped_stagger) == 2000

    # Zero-width fragment sitting exactly on a prose gutter midpoint is not duplicated.
    zw_band = [
        [
            lay.TextFrag(
                "Left column prose line words one",
                72.0,
                700.0 - i * 12.0,
                200.0,
                709.0 - i * 12.0,
            ),
            *(
                [lay.TextFrag("|", 250.0, 700.0 - i * 12.0, 250.0, 709.0 - i * 12.0)]
                if i == 0
                else []
            ),
            lay.TextFrag(
                "Right column prose line words one",
                300.0,
                700.0 - i * 12.0,
                440.0,
                709.0 - i * 12.0,
            ),
        ]
        for i in range(5)
    ]
    zw_out = lay.split_prose_column_bands(zw_band)
    assert sum(1 for r in zw_out for f in r if f.text == "|") == 1


def test_row_span_index_exactness_and_scaling() -> None:
    """Verify _RowSpanIndex against review counterexamples, brute-force fuzzing, and RTL scaling."""
    import random
    import time

    from doc_extract._pdf import layout as lay

    # Counterexample A: narrow interval [25, 26] must not mask wide [0, 20].
    idx_a = lay._RowSpanIndex()
    idx_a.add(0.0, 20.0)
    idx_a.add(25.0, 26.0)
    assert idx_a.has_wide_overlap(10.0, 28.0) is True

    # Counterexample B: right-edge wide interval [25, 35] with overlap == 2.0 must not mask [0, 20].
    idx_b = lay._RowSpanIndex()
    idx_b.add(0.0, 20.0)
    idx_b.add(25.0, 35.0)
    assert idx_b.has_wide_overlap(10.0, 27.0) is True

    # Counterexample C: zero-width [20, 20] at strict boundary q1 - min_ov must not mask [10, 12].
    idx_c = lay._RowSpanIndex()
    idx_c.add(10.0, 12.0)
    idx_c.add(20.0, 20.0)
    assert idx_c.has_near_overlap(11.0, 19.0) is True
    idx_c2 = lay._RowSpanIndex()
    idx_c2.add(10.0, 12.0)
    assert idx_c2.has_near_overlap(13.0, 15.0) is False

    # Seeded differential fuzz test across ascending, descending, random, zero-width, and chunk splits.
    def _merge(ivs: list[tuple[float, float]]) -> list[tuple[float, float]]:
        out: list[tuple[float, float]] = []
        for lo, hi in sorted(ivs):
            if out and out[-1][1] >= lo:
                out[-1] = (out[-1][0], max(out[-1][1], hi))
            else:
                out.append((lo, hi))
        return out

    rng = random.Random(42)
    idx = lay._RowSpanIndex()
    raw_ref: list[tuple[float, float]] = []
    wide_ref: list[tuple[float, float]] = []
    for step in range(1000):
        mode = step % 4
        if mode == 0:
            lo = float(step * 3)
            hi = lo + rng.choice([0.0, 0.5, 2.0, 5.0])
        elif mode == 1:
            lo = float((1000 - step) * 3)
            hi = lo + rng.choice([0.0, 1.0, 3.0, 8.0])
        else:
            lo = float(rng.randint(-50, 3100))
            hi = lo + rng.choice([0.0, 0.5, 1.5, 2.0, 2.5, 10.0, 40.0])
        idx.add(lo, hi)
        raw_ref.append((lo, hi))
        if hi - lo > 2.0:
            wide_ref.append((lo, hi))
        if step % 10 == 9:
            merged_raw = _merge(raw_ref)
            merged_wide = _merge(wide_ref)
            for _ in range(5):
                q0 = float(rng.randint(-60, 3150))
                q1 = q0 + rng.choice([0.0, 1.0, 2.0, 2.5, 6.0, 25.0])
                exp_near = any(min(q1, b) - max(q0, a) > -1.0 for a, b in merged_raw)
                exp_wide = any(min(q1, b) - max(q0, a) > 2.0 for a, b in merged_wide)
                assert idx.has_near_overlap(q0, q1) is exp_near
                assert idx.has_wide_overlap(q0, q1) is exp_wide

    # Right-to-left descending arrival across 4,000 fragments on one row stays fast (O(N log N)).
    rtl_row = [
        lay.TextFrag(
            f"r{i}",
            (4000 - i) * 10.0,
            500.0 - i * 0.0005,
            (4000 - i) * 10.0 + 6.0,
            508.0 - i * 0.0005,
        )
        for i in range(4000)
    ]
    t0 = time.perf_counter()
    grouped_rtl = lay.group_rows(rtl_row)
    assert (time.perf_counter() - t0) < 0.25
    assert sum(len(r) for r in grouped_rtl) == 4000


def test_pdf_wave2_table_grid_orientation_triage_and_cli_json() -> None:
    """Cover Wave 2 helpers: 2000x15 scaling, rotation math, CMap contrast, and CLI JSON."""
    import json
    import math
    import time

    from doc_extract import cli
    from doc_extract._pdf import (
        geom as pdf_geom,
        layout as pdf_lay,
        tables as pdf_tbl,
        triage as pdf_triage,
    )
    from tests.evaluation.fixtures.pdf import (
        pdf_broken_tounicode_cmap_mojibake,
        pdf_rotated_270_horizontal_table_and_ortho_tabs,
        pdf_sliced_inline_raster_letterhead,
        pdf_stacked_headers_wrapped_labels_and_boxed_grid,
        pdf_tight_gap_financial_table_and_sparse_cells,
    )

    # 1. Rotation snapping across cardinal angles and diagonal rejection.
    assert pdf_geom.snap_cardinal_angle(0.0) == 0
    assert pdf_geom.snap_cardinal_angle(math.radians(90.0)) == 90
    assert pdf_geom.snap_cardinal_angle(math.radians(-90.0)) == 270
    assert pdf_geom.snap_cardinal_angle(math.radians(179.0)) == 180
    assert pdf_geom.snap_cardinal_angle(math.radians(45.0)) is None

    # 2. Upright box rotation preserves width/height across all 4 quadrants.
    box = (10.0, 20.0, 50.0, 80.0)
    assert pdf_geom.rotate_box_upright(box, 0) == box
    r90 = pdf_geom.rotate_box_upright(box, 90)
    assert (r90[2] - r90[0], r90[3] - r90[1]) == (60.0, 40.0)
    r180 = pdf_geom.rotate_box_upright(box, 180)
    assert (r180[2] - r180[0], r180[3] - r180[1]) == (40.0, 60.0)
    r270 = pdf_geom.rotate_box_upright(box, 270)
    assert (r270[2] - r270[0], r270[3] - r270[1]) == (60.0, 40.0)

    # 3. O(N log N) dense table stress test (2,000 rows x 15 columns) and empty/degenerate guards.
    assert pdf_tbl.reconstruct_tables([], page_width=612.0) == []
    assert pdf_tbl.split_panel_spreads([], page_width=842.0) == [[]]
    dense_rows = [
        [
            pdf_lay.TextFrag(
                f"Row{r}", 40.0, 30000.0 - r * 14.0, 80.0, 30010.0 - r * 14.0
            ),
            *[
                pdf_lay.TextFrag(
                    f"{r * 10 + c}",
                    100.0 + c * 32.0,
                    30000.0 - r * 14.0,
                    122.0 + c * 32.0,
                    30010.0 - r * 14.0,
                )
                for c in range(14)
            ],
        ]
        for r in range(2000)
    ]
    t0 = time.perf_counter()
    rebuilt = pdf_tbl.reconstruct_tables(dense_rows, page_width=612.0)
    assert (time.perf_counter() - t0) < 0.75
    assert len(rebuilt) == 2000
    assert len(rebuilt[0]) == 15

    # 4. CMap mojibake triage: zero false positives on clean Cyrillic, Greek, accented Latin, math, and short text.
    clean_samples = (
        "Финансовый отчёт за 2025 год. Прибыль составила 1 250 млн рублей.",
        "\u0391\u03c0\u03bf\u03bb\u03bf\u03b3\u03b9\u03c3\u03bc\u03cc\u03c2 \u03b5\u03c4\u03b1\u03b9\u03c1\u03b5\u03af\u03b1\u03c2 \u03b3\u03b9\u03b1 \u03c4\u03bf \u03ad\u03c4\u03bf\u03c2 2025. \u0388\u03c3\u03bf\u03b4\u03b1 \u20ac12,5 \u03b5\u03ba\u03b1\u03c4.",
        "Résumé exécutif: sociétés françaises, naïve café, ₦500m, £1,200m, ∑xᵢ ≤ β.",
        "短い日本語テキストとEnglish text mixed together cleanly.",
        "\x01\x02\x03",  # Too short (<20 chars)
    )
    for sample in clean_samples:
        assert (
            pdf_triage.detect_broken_text_encoding(sample, has_unmapped_font=True)
            is None
        )
        assert (
            pdf_triage.detect_broken_text_encoding(sample, has_unmapped_font=False)
            is None
        )

    # Positive cases: unmapped font + Cn/Mn/Cc and standalone extreme U+FFFD.
    assert (
        pdf_triage.detect_broken_text_encoding(
            "A" * 40 + "\x01" * 20, has_unmapped_font=True
        )
        is not None
    )
    assert (
        pdf_triage.detect_broken_text_encoding(
            "A" * 40 + "\ufffd" * 10, has_unmapped_font=False
        )
        is not None
    )

    # 5. End-to-end checks on all 5 graduated Wave 2 fixtures.
    res116 = extract_pdf(pdf_tight_gap_financial_table_and_sparse_cells())
    assert isinstance(res116, PdfDocument) and res116.outcome == "usable"
    assert "Energy and water\t17,010\t20,915\t20,757\t5%" in res116.plain_reading_order
    assert "Water utilities\t1,503\t\t1,957\t2%" in res116.plain_reading_order

    res117 = extract_pdf(pdf_stacked_headers_wrapped_labels_and_boxed_grid())
    assert isinstance(res117, PdfDocument) and res117.outcome == "usable"
    assert "INDEX\tCHANGE\tEFFECTIVE DATE (OPEN)" in res117.plain_reading_order
    assert (
        "Profit and total comprehensive income for the year\t\t352.2\t-\t352.2"
        in res117.plain_reading_order
    )

    res118 = extract_pdf(pdf_rotated_270_horizontal_table_and_ortho_tabs())
    assert isinstance(res118, PdfDocument) and res118.outcome == "usable"
    assert "Mine Development\t5.4\t10.6\t12.0" in res118.plain_reading_order
    assert (
        "Strategic Report 01-73 Financial Statements 74-120"
        in res118.plain_reading_order
    )

    res119 = extract_pdf(pdf_broken_tounicode_cmap_mojibake())
    assert isinstance(res119, PdfDocument) and res119.outcome == "partial"
    assert [g.code for g in res119.gaps] == ["broken_text_encoding"]

    res120 = extract_pdf(pdf_sliced_inline_raster_letterhead())
    assert isinstance(res120, PdfDocument) and res120.outcome == "partial"
    assert [g.code for g in res120.gaps] == ["inline_raster_omission"]

    # 6. CLI --view json serializes broken_text_encoding gap cleanly.
    import tempfile
    from pathlib import Path

    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
        tf.write(pdf_broken_tounicode_cmap_mojibake())
        tmp_path = Path(tf.name)
    try:
        import io
        from contextlib import redirect_stdout

        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli.main(["--format", "pdf", "--view", "json", str(tmp_path)])
        assert rc == 0
        payload = json.loads(buf.getvalue())["result"]
        assert payload["outcome"] == "partial"
        assert any(g["code"] == "broken_text_encoding" for g in payload["gaps"])
    finally:
        tmp_path.unlink(missing_ok=True)


def test_pdf_wave2_review_regressions(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cover Wave 2 pinned-head review fixes: floor_idx, sweep-line clustering, angle index, and margin origin."""
    import math
    import time
    from collections.abc import Callable

    import pypdfium2

    from doc_extract import pdf as pdf_mod
    from doc_extract._pdf import layout as lay, tables as tbl

    # 1a. Two unboxed tables separated by a 5-year subtable header break where Table A
    # collapsed a wrapped row label must NOT have Table A's rows deleted by Table B.
    def _unboxed_row(label: str, vals: list[str], y: float) -> list[lay.TextFrag]:
        frags = [lay.TextFrag(label, 40.0, y, 160.0, y + 10.0)]
        for i, v in enumerate(vals):
            x = 200.0 + i * 55.0
            frags.append(lay.TextFrag(v, x, y, x + 36.0, y + 10.0))
        return frags

    two_unboxed = [
        _unboxed_row("Metric", ["2020", "2021", "2022", "2023", "2024"], 700.0),
        _unboxed_row("Alpha", ["10", "11", "12", "13", "14"], 686.0),
        _unboxed_row("Profit and", ["20", "21", "22", "23", "24"], 672.0),
        [lay.TextFrag("loss total", 40.0, 660.0, 120.0, 670.0)],
        _unboxed_row("Beta", ["30", "31", "32", "33", "34"], 646.0),
        _unboxed_row("Item", ["2019", "2020", "2021", "2022", "2023"], 626.0),
        _unboxed_row("Gamma", ["40", "41", "42", "43", "44"], 612.0),
        _unboxed_row("Delta", ["50", "51", "52", "53", "54"], 598.0),
    ]
    rebuilt_two = tbl.reconstruct_tables(two_unboxed)
    flat_two = "\n".join("\t".join(r) for r in rebuilt_two)
    assert "Alpha\t10\t11\t12\t13\t14" in flat_two
    assert "Profit and\t20\t21\t22\t23\t24" in flat_two
    assert "loss total" in flat_two
    assert "Beta\t30\t31\t32\t33\t34" in flat_two
    assert "Item\t2019\t2020\t2021\t2022\t2023" in flat_two
    assert "Gamma\t40\t41\t42\t43\t44" in flat_two
    assert "Delta\t50\t51\t52\t53\t54" in flat_two

    # 1b. Boxed table directly above unboxed table must NOT lose its trailing consumed row.
    boxed_rules = tbl.PageRules(
        vlines=((30.0, 640.0, 720.0), (180.0, 640.0, 720.0), (300.0, 640.0, 720.0)),
        hlines=(
            (720.0, 30.0, 300.0),
            (694.0, 30.0, 300.0),
            (668.0, 30.0, 300.0),
            (640.0, 30.0, 300.0),
        ),
    )
    mixed_rows = [
        [
            lay.TextFrag("Line1", 40.0, 702.0, 90.0, 712.0),
            lay.TextFrag("111", 200.0, 702.0, 230.0, 712.0),
        ],
        [
            lay.TextFrag("Line2", 40.0, 676.0, 90.0, 686.0),
            lay.TextFrag("222", 200.0, 676.0, 230.0, 686.0),
        ],
        [
            lay.TextFrag("Line3", 40.0, 650.0, 90.0, 660.0),
            lay.TextFrag("888", 200.0, 650.0, 230.0, 660.0),
        ],
        _unboxed_row("NextA", ["1", "2", "3", "4"], 638.0),
        _unboxed_row("NextB", ["5", "6", "7", "8"], 624.0),
        _unboxed_row("NextC", ["9", "10", "11", "12"], 610.0),
    ]
    rebuilt_mixed = tbl.reconstruct_tables(mixed_rows, boxed_rules)
    flat_mixed = "\n".join("\t".join(r) for r in rebuilt_mixed)
    assert "Line3\t888" in flat_mixed
    assert "NextA\t1\t2\t3\t4" in flat_mixed
    assert "NextC\t9\t10\t11\t12" in flat_mixed

    # 2. Sweep-line rule clustering scales well under dense unconnected & connected (500h, 500v).
    unconnected_rules = tbl.PageRules(
        vlines=tuple((10.0 + i * 2.0, 0.0, 4000.0) for i in range(500)),
        hlines=tuple((100.0 + i * 6.0, 10.0, 1000.0) for i in range(500)),
    )
    t0 = time.perf_counter()
    assert len(tbl._detect_boxed_grids(unconnected_rules)) == 1
    assert (time.perf_counter() - t0) < 0.25

    disjoint_rules = tbl.PageRules(
        vlines=tuple(
            (float(i * 10), float(i * 30), float(i * 30 + 25)) for i in range(500)
        ),
        hlines=tuple(
            (float(i * 30 + 10), float(i * 10), float(i * 10 + 140)) for i in range(500)
        ),
    )
    t1 = time.perf_counter()
    assert tbl._detect_boxed_grids(disjoint_rules) == []
    assert (time.perf_counter() - t1) < 0.25

    # 3. _chars_to_frags preserves exact PDFium char indices across skipped code==0 entries.
    glyphs = [
        (0, (0.0, 0.0, 0.0, 0.0), 0.0),
        (ord("A"), (10.0, 100.0, 20.0, 110.0), 0.0),
        (ord("B"), (500.0, 100.0, 510.0, 110.0), math.pi / 2),
    ]

    class _FakeTextPage:
        raw = object()

        def count_chars(self) -> int:
            return len(glyphs)

    def _fake_get_unicode(_raw: object, idx: int) -> int:
        return glyphs[idx][0]

    def _fake_make_charbox_reader(
        _tp: object,
    ) -> Callable[[int], tuple[float, float, float, float]]:
        return lambda idx: glyphs[idx][1]

    def _fake_get_angle(_raw: object, idx: int) -> float:
        return glyphs[idx][2]

    monkeypatch.setattr(pdf_mod, "_make_charbox_reader", _fake_make_charbox_reader)
    monkeypatch.setattr(pypdfium2.raw, "FPDFText_GetUnicode", _fake_get_unicode)
    monkeypatch.setattr(pypdfium2.raw, "FPDFText_GetCharAngle", _fake_get_angle)
    frags, ortho, _, _ = pdf_mod._chars_to_frags(
        _FakeTextPage(),
        (0.0, 0.0, 612.0, 792.0),
        [],
        0,
        ortho_angles=frozenset({90, 270}),
    )
    assert [f.text for f in frags] == ["A"]
    assert ortho == ["B"]

    # 4. isolate_right_margin_tags honors page_x0 for negative rotated and shifted CropBoxes.
    for x0 in (-612.0, 100.0):
        rows_shifted = [
            [
                lay.TextFrag(
                    "This is a wide body prose line spanning across the page",
                    x0 + 36.0,
                    700.0 - i * 14.0,
                    x0 + 480.0,
                    710.0 - i * 14.0,
                ),
                *(
                    [
                        lay.TextFrag(
                            f"p.{i + 1}",
                            x0 + 550.0,
                            700.0 - i * 14.0,
                            x0 + 585.0,
                            710.0 - i * 14.0,
                        )
                    ]
                    if i < 4
                    else []
                ),
            ]
            for i in range(7)
        ]
        kept, tags = lay.isolate_right_margin_tags(
            rows_shifted, page_width=612.0, page_x0=x0
        )
        assert tags == [f"p.{i + 1}" for i in range(4)]
        assert all(len(r) == 1 for r in kept)


def _pdf_with_outlines_variants() -> bytes:
    """Build 3-page PDF testing nested /Outlines, /Dest, /A /GoTo, /Dests, /Names/Dests, /URI, /JS."""
    p1_stream = _stream_obj(b"BT /F1 10 Tf 1 0 0 1 72 720 Tm (Page One) Tj ET")
    p2_stream = _stream_obj(b"BT /F1 10 Tf 1 0 0 1 72 720 Tm (Page Two) Tj ET")
    p3_stream = _stream_obj(b"BT /F1 10 Tf 1 0 0 1 72 720 Tm (Page Three) Tj ET")
    objs = [
        b"<</Type/Catalog/Pages 2 0 R/Outlines 10 0 R"
        b"/Dests<</sec3[5 0 R /Fit]>>"
        b"/Names<</Dests<</Names[(sec2)[4 0 R /Fit]]>>>>>>",
        b"<</Type/Pages/Kids[3 0 R 4 0 R 5 0 R]/Count 3>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 6 0 R>>>>/Contents 7 0 R>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 6 0 R>>>>/Contents 8 0 R>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 6 0 R>>>>/Contents 9 0 R>>",
        _font_obj(),
        p1_stream,
        p2_stream,
        p3_stream,
        b"<</Type/Outlines/First 11 0 R/Last 15 0 R/Count 5>>",
        b"<</Title(Chapter  1)/Parent 10 0 R/First 12 0 R/Last 12 0 R/Next 13 0 R/Dest[3 0 R /Fit]>>",
        b"<</Title(Section 1.1)/Parent 11 0 R/A<</S/GoTo/D(sec2)>>>>",
        b"<</Title(Chapter 2)/Parent 10 0 R/Prev 11 0 R/Next 14 0 R/Dest/sec3>>",
        b"<</Title(External Link)/Parent 10 0 R/Prev 13 0 R/Next 15 0 R/A<</S/URI/URI(https://example.invalid)>>>>",
        b"<</Title(Script Item)/Parent 10 0 R/Prev 14 0 R/A<</S/JavaScript/JS(app.alert(1))>>>>",
    ]
    return build_pdf(objs)


def _pdf_with_cyclic_outlines() -> bytes:
    objs = [
        b"<</Type/Catalog/Pages 2 0 R/Outlines 5 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 7 0 R>>",
        _font_obj(),
        b"<</Type/Outlines/First 6 0 R>>",
        b"<</Title(Loop Node)/Parent 5 0 R/First 6 0 R/Next 6 0 R/Dest[3 0 R /Fit]>>",
        _stream_obj(b"BT /F1 10 Tf 1 0 0 1 72 720 Tm (Loop body) Tj ET"),
    ]
    return build_pdf(objs)


def _pdf_four_pages_for_selection() -> bytes:
    objs: list[bytes] = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R 4 0 R 5 0 R 6 0 R]/Count 4>>",
    ]
    for idx in range(4):
        stream_id = 8 + idx
        objs.append(
            f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 7 0 R>>>>/Contents {stream_id} 0 R>>".encode(
                "ascii"
            )
        )
    objs.append(_font_obj())
    p1 = b"BT /F1 10 Tf 1 0 0 1 72 720 Tm (Intro page one) Tj ET"
    p2 = (
        b"BT /F1 9 Tf "
        b"1 0 0 1 72 700 Tm (Metric) Tj 1 0 0 1 300 700 Tm (Value) Tj "
        b"1 0 0 1 72 684 Tm (Alpha) Tj 1 0 0 1 300 684 Tm (100) Tj "
        b"1 0 0 1 72 668 Tm (Beta) Tj 1 0 0 1 300 668 Tm (200) Tj ET"
    )
    p3 = (
        b"BT /F1 9 Tf "
        b"1 0 0 1 72 700 Tm (Gamma) Tj 1 0 0 1 300 700 Tm (300) Tj "
        b"1 0 0 1 72 684 Tm (Delta) Tj 1 0 0 1 300 684 Tm (400) Tj ET"
    )
    p4 = b"BT /F1 10 Tf 1 0 0 1 72 720 Tm (Closing page four) Tj ET"
    objs.extend(_stream_obj(s) for s in (p1, p2, p3, p4))
    return build_pdf(objs)


def _pdf_malicious_page2_disallowed_filter() -> bytes:
    return build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R 4 0 R]/Count 2>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 5 0 R>>>>/Contents 6 0 R>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 5 0 R>>>>/Contents 7 0 R>>",
            _font_obj(),
            _stream_obj(b"BT /F1 10 Tf 1 0 0 1 72 720 Tm (Safe p1) Tj ET"),
            b"<</Filter/JBIG2Decode/Length 4>>\nstream\n0000\nendstream",
        ]
    )


def test_pdf_table_and_gap_bboxes_upright() -> None:
    from tests.evaluation.fixtures.pdf import (
        pdf_broken_tounicode_cmap_mojibake,
        pdf_rotated_270_horizontal_table_and_ortho_tabs,
        pdf_stacked_headers_wrapped_labels_and_boxed_grid,
    )

    doc_tbl = extract_pdf(pdf_stacked_headers_wrapped_labels_and_boxed_grid())
    assert isinstance(doc_tbl, PdfDocument)
    assert len(doc_tbl.tables) >= 1
    for tbl in doc_tbl.tables:
        assert tbl.bbox is not None
        x0, y0, x1, y1 = tbl.bbox
        assert 0.0 <= x0 < x1 <= 612.0
        assert 0.0 <= y0 < y1 <= 792.0
    assert doc_tbl.tables[0].bbox is not None
    assert doc_tbl.tables[0].bbox[0] == 50.0
    assert doc_tbl.tables[0].bbox[2] == 530.0
    assert doc_tbl.tables[0].bbox[3] == 730.0

    doc_rot = extract_pdf(pdf_rotated_270_horizontal_table_and_ortho_tabs())
    assert isinstance(doc_rot, PdfDocument)
    assert doc_rot.tables and doc_rot.tables[0].bbox is not None
    rx0, ry0, rx1, ry1 = doc_rot.tables[0].bbox
    assert 0.0 <= rx0 < rx1 <= 842.0
    assert 0.0 <= ry0 < ry1 <= 595.0

    doc_mp = extract_pdf(pdf_split_table_multipage())
    assert isinstance(doc_mp, PdfDocument)
    assert doc_mp.tables and doc_mp.tables[0].page_numbers == (1, 2)
    assert doc_mp.tables[0].bbox is not None

    shifted = build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[100 200 712 992]/CropBox[100 200 712 992]"
            b"/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(
                b"BT /F1 9 Tf "
                b"1 0 0 1 150 900 Tm (ColA) Tj 1 0 0 1 350 900 Tm (ColB) Tj "
                b"1 0 0 1 150 880 Tm (10) Tj 1 0 0 1 350 880 Tm (20) Tj ET"
            ),
        ]
    )
    doc_sh = extract_pdf(shifted)
    assert isinstance(doc_sh, PdfDocument)
    assert doc_sh.tables and doc_sh.tables[0].bbox is not None
    sx0, sy0, sx1, sy1 = doc_sh.tables[0].bbox
    assert 40.0 <= sx0 < sx1 <= 300.0
    assert 670.0 <= sy0 < sy1 <= 720.0

    for fixture_bytes, expected_code in (
        (pdf_inline_raster_formula(), "inline_raster_omission"),
        (pdf_letterhead_scan(), "image_dominated"),
        (pdf_tiled_signatures(), "suppression_summary"),
        (pdf_strikeout_annotation(), "strikeout_annotation"),
        (pdf_broken_tounicode_cmap_mojibake(), "broken_text_encoding"),
    ):
        gdoc = extract_pdf(fixture_bytes)
        assert isinstance(gdoc, PdfDocument)
        matched = [g for g in gdoc.gaps if g.code == expected_code]
        assert matched, f"missing gap {expected_code}"
        assert matched[0].bbox is not None
        gx0, gy0, gx1, gy1 = matched[0].bbox
        assert 0.0 <= gx0 < gx1 <= 612.0
        assert 0.0 <= gy0 < gy1 <= 792.0

    att_doc = extract_pdf(pdf_embedded_attachment())
    assert isinstance(att_doc, PdfDocument)
    assert any(
        g.code == "embedded_document_not_expanded" and g.bbox is None
        for g in att_doc.gaps
    )
    empty_doc = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Contents 4 0 R>>",
                _stream_obj(b""),
            ]
        )
    )
    assert isinstance(empty_doc, PdfDocument)
    assert any(g.code == "empty_static" and g.bbox is None for g in empty_doc.gaps)


def test_pdf_selective_page_numbers_and_security() -> None:
    pdf_bytes = _pdf_four_pages_for_selection()
    full = extract_pdf(pdf_bytes)
    assert isinstance(full, PdfDocument)

    sel = extract_pdf(pdf_bytes, options=PdfOptions(page_numbers=(4, 2, 4)))
    assert isinstance(sel, PdfDocument)
    assert [p.page_number for p in sel.pages] == [2, 4]
    full_by_p = {p.page_number: p for p in full.pages}
    for pg in sel.pages:
        assert pg.plain_text == full_by_p[pg.page_number].plain_text
        assert pg.digital_char_count == full_by_p[pg.page_number].digital_char_count
    assert "[Page 2]" in sel.canonical_structured
    assert "[Page 4]" in sel.canonical_structured
    assert "[Page 1]" not in sel.canonical_structured
    assert "[Page 3]" not in sel.canonical_structured

    sel_consec = extract_pdf(pdf_bytes, options=PdfOptions(page_numbers=(2, 3)))
    assert isinstance(sel_consec, PdfDocument)
    assert len(sel_consec.tables) == 1
    assert sel_consec.tables[0].page_numbers == (2, 3)

    for bad in ((), (0,), (-1,), (True,), (5,)):
        with pytest.raises(ValueError):
            extract_pdf(pdf_bytes, options=PdfOptions(page_numbers=bad))

    bad_p2 = _pdf_malicious_page2_disallowed_filter()
    res_bad = extract_pdf(bad_p2, options=PdfOptions(page_numbers=(1,)))
    assert isinstance(res_bad, PdfFailure)
    assert res_bad.error_code == "disallowed_pdf_filter"


def test_pdf_outlines_resolution_cycles_and_limits() -> None:
    raw = _pdf_with_outlines_variants()
    doc1 = extract_pdf(raw)
    doc2 = extract_pdf(raw)
    assert isinstance(doc1, PdfDocument) and isinstance(doc2, PdfDocument)
    assert doc1.outlines == doc2.outlines
    assert [(e.title, e.page_number, e.level) for e in doc1.outlines] == [
        ("Chapter 1", 1, 0),
        ("Section 1.1", 2, 1),
        ("Chapter 2", 3, 0),
        ("External Link", None, 0),
        ("Script Item", None, 0),
    ]

    cyc = extract_pdf(_pdf_with_cyclic_outlines())
    assert isinstance(cyc, PdfDocument)
    assert [(e.title, e.page_number, e.level) for e in cyc.outlines] == [
        ("Loop Node", 1, 0)
    ]

    cap_entries = extract_pdf(raw, options=PdfOptions(max_outline_entries=2))
    assert isinstance(cap_entries, PdfDocument)
    assert len(cap_entries.outlines) == 2
    cap_depth = extract_pdf(raw, options=PdfOptions(max_outline_depth=1))
    assert isinstance(cap_depth, PdfDocument)
    assert all(e.level == 0 for e in cap_depth.outlines)
    assert len(cap_depth.outlines) == 4


def test_wave3_review_regressions_guarded() -> None:
    from doc_extract._pdf.layout import TextFrag, merge_unaligned_prose_gaps

    labeled_parts = [
        b"BT /F1 8 Tf "
        b"1 0 0 1 30 714 Tm (Series) Tj 1 0 0 1 130 714 Tm (Year) Tj "
        b"1 0 0 1 180 714 Tm (Jan) Tj 1 0 0 1 225 714 Tm (Feb) Tj "
        b"1 0 0 1 270 714 Tm (Mar) Tj 1 0 0 1 315 714 Tm (Apr) Tj "
        b"1 0 0 1 360 714 Tm (May) Tj 1 0 0 1 405 714 Tm (Jun) Tj "
        b"1 0 0 1 455 714 Tm (YTD) Tj "
    ]
    names = ["Alpha", "Beta", "Gamma", "Delta", "Epsilon", "Zeta", "Eta"]
    for idx, name in enumerate(names):
        y = 700 - idx * 14
        yr = 2014 + idx
        labeled_parts.append(
            f"1 0 0 1 30 {y} Tm (Fund {name}) Tj 1 0 0 1 130 {y} Tm ({yr}) Tj "
            f"1 0 0 1 180 {y} Tm (1.{idx}) Tj 1 0 0 1 225 {y} Tm (2.{idx}) Tj "
            f"1 0 0 1 270 {y} Tm (0.{idx}) Tj 1 0 0 1 315 {y} Tm (-0.{idx}) Tj "
            f"1 0 0 1 360 {y} Tm (1.5) Tj 1 0 0 1 405 {y} Tm (0.9) Tj "
            f"1 0 0 1 455 {y} Tm (5.{idx}) Tj ".encode("ascii")
        )
    labeled_parts.append(b"ET")
    labeled_pdf = build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(b"".join(labeled_parts)),
        ]
    )
    labeled_doc = extract_pdf(labeled_pdf)
    assert isinstance(labeled_doc, PdfDocument)
    assert any(
        ln.startswith("Fund Alpha\t2014\t")
        for ln in labeled_doc.plain_reading_order.splitlines()
    )
    assert any(
        ln.startswith("Series\tYear\t")
        for ln in labeled_doc.plain_reading_order.splitlines()
    )

    status_stream = (
        b"BT /F1 8 Tf "
        b"1 0 0 1 72 720 Tm (Check description) Tj 1 0 0 1 160 720 Tm (Result) Tj "
        b"1 0 0 1 72 706 Tm (Ingress filter rules) Tj 1 0 0 1 160 706 Tm (pass) Tj "
        b"1 0 0 1 72 692 Tm (Storage rule check) Tj 1 0 0 1 160 692 Tm (pass) Tj "
        b"1 0 0 1 72 678 Tm (Audit trail check) Tj 1 0 0 1 160 678 Tm (pass) Tj "
        b"1 0 0 1 72 664 Tm (Daily job capture) Tj 1 0 0 1 160 664 Tm (pass) Tj "
        b"ET"
    )
    status_pdf = build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(status_stream),
        ]
    )
    status_doc = extract_pdf(status_pdf)
    assert isinstance(status_doc, PdfDocument)
    for prefix in (
        "Ingress filter rules\tpass",
        "Storage rule check\tpass",
        "Audit trail check\tpass",
        "Daily job capture\tpass",
    ):
        assert prefix in status_doc.plain_reading_order

    three_col = [
        [
            TextFrag("Alpha service", 72.0, 700.0, 140.0, 708.0),
            TextFrag("active", 155.0, 700.0, 180.0, 708.0),
            TextFrag("10.0", 220.0, 700.0, 240.0, 708.0),
        ],
        [
            TextFrag("Bravo service", 72.0, 686.0, 140.0, 694.0),
            TextFrag("closed", 155.0, 686.0, 180.0, 694.0),
            TextFrag("20.0", 220.0, 686.0, 240.0, 694.0),
        ],
        [
            TextFrag("Charlie task", 72.0, 672.0, 140.0, 680.0),
            TextFrag("paused", 155.0, 672.0, 180.0, 680.0),
            TextFrag("30.0", 220.0, 672.0, 240.0, 680.0),
        ],
        [
            TextFrag("Delta worker", 72.0, 658.0, 140.0, 666.0),
            TextFrag("active", 155.0, 658.0, 180.0, 666.0),
            TextFrag("40.0", 220.0, 658.0, 240.0, 666.0),
        ],
    ]
    merged_3 = merge_unaligned_prose_gaps(three_col)
    assert all(len(r) == 3 for r in merged_3)


def test_pdf_precutover_short_filter_aliases_xml_crypt_and_vector_scan() -> None:
    fl_data = zlib.compress(_text_block([(72, 720, "Short alias Flate text 987,654")]))
    fl_stream = (
        f"<</Length {len(fl_data)}/Filter/Fl>>\nstream\n".encode("ascii")
        + fl_data
        + b"\nendstream"
    )
    xmp_bytes = b"<x:xmpmeta/>"
    xml_crypt_stream = (
        f"<</Type/Metadata/Subtype/XML/Filter/Crypt/DecodeParms<</Name/Identity>>/Length {len(xmp_bytes)}>>\nstream\n".encode(
            "ascii"
        )
        + xmp_bytes
        + b"\nendstream"
    )
    pdf_ok = build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R/Metadata 6 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            fl_stream,
            xml_crypt_stream,
        ]
    )
    res_ok = extract_pdf(pdf_ok)
    assert isinstance(res_ok, PdfDocument)
    assert res_ok.outcome == "usable"
    assert "Short alias Flate text 987,654" in res_ok.plain_reading_order

    bad_crypt_stream = (
        f"<</Type/Metadata/Subtype/XML/Filter/Crypt/DecodeParms<</Name/StdCF>>/Length {len(xmp_bytes)}>>\nstream\n".encode(
            "ascii"
        )
        + xmp_bytes
        + b"\nendstream"
    )
    pdf_bad_crypt = build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R/Metadata 6 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            fl_stream,
            bad_crypt_stream,
        ]
    )
    res_bad = extract_pdf(pdf_bad_crypt)
    assert isinstance(res_bad, PdfFailure)
    assert res_bad.error_code == "disallowed_pdf_filter"

    non_xml_crypt = (
        f"<</Filter/Crypt/DecodeParms<</Name/Identity>>/Length {len(xmp_bytes)}>>\nstream\n".encode(
            "ascii"
        )
        + xmp_bytes
        + b"\nendstream"
    )
    pdf_non_xml = build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            non_xml_crypt,
        ]
    )
    res_non_xml = extract_pdf(pdf_non_xml)
    assert isinstance(res_non_xml, PdfFailure)
    assert res_non_xml.error_code == "disallowed_pdf_filter"

    img_data = zlib.compress(b"\x80", level=9)
    heavy_vectors = (
        _text_block([(72, 740, "Vector heavy page 12,345")])
        + b"\n"
        + (b"10.5 20.25 m 30.75 40.5 l 50.1 60.2 l S\n" * 4000)
        + b"q 300 0 0 200 72 400 cm /Im1 Do Q\n"
    )
    pdf_vec = build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>/XObject<</Im1 6 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(heavy_vectors),
            _image_xobject(img_data, filter_name="FlateDecode"),
        ]
    )
    res_vec = extract_pdf(pdf_vec)
    assert isinstance(res_vec, PdfDocument)
    assert "Vector heavy page 12,345" in res_vec.plain_reading_order
    assert any(g.code == "inline_raster_omission" for g in res_vec.gaps)

    # Spoofed /Contents with /Subtype /XML /Filter /Crypt must fail closed
    spoof_xml_crypt = (
        f"<</Subtype/XML/Filter/Crypt/DecodeParms<</Name/Identity>>/Length {len(xmp_bytes)}>>\nstream\n".encode(
            "ascii"
        )
        + xmp_bytes
        + b"\nendstream"
    )
    pdf_spoof_xml = build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            spoof_xml_crypt,
        ]
    )
    res_spoof_xml = extract_pdf(pdf_spoof_xml)
    assert isinstance(res_spoof_xml, PdfFailure)
    assert res_spoof_xml.error_code == "disallowed_pdf_filter"

    # Dangling indirect /DecodeParms on /Subtype /XML /Filter /Crypt must fail closed
    dangling_crypt = (
        f"<</Type/Metadata/Subtype/XML/Filter/Crypt/DecodeParms 99 0 R/Length {len(xmp_bytes)}>>\nstream\n".encode(
            "ascii"
        )
        + xmp_bytes
        + b"\nendstream"
    )
    pdf_dangling = build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R/Metadata 6 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            fl_stream,
            dangling_crypt,
        ]
    )
    res_dangling = extract_pdf(pdf_dangling)
    assert isinstance(res_dangling, PdfFailure)
    assert res_dangling.error_code == "disallowed_pdf_filter"

    # Long % comment between cm operands and /Q font resource name must not corrupt CTM
    long_comment_stream = (
        b"BT /Q 12 Tf 72 740 Td (Comment gap matrix 55,000) Tj ET\n"
        b"q 300.5%" + (b"x" * 180) + b"\n 0 0 200 72 400 cm /Im1 Do Q\n"
    )
    pdf_cm_gap = build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</Q 4 0 R>>/XObject<</Im1 6 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(long_comment_stream),
            _image_xobject(img_data, filter_name="FlateDecode"),
        ]
    )
    res_cm_gap = extract_pdf(pdf_cm_gap)
    assert isinstance(res_cm_gap, PdfDocument)
    assert "Comment gap matrix 55,000" in res_cm_gap.plain_reading_order
    assert any(g.code == "inline_raster_omission" for g in res_cm_gap.gaps)

    # Punctuated PDF Name tokens ending in Q/q (/GS-Q gs, /ABCDEF+Q) must not pop/push CTM
    gs_q_stream = (
        _text_block([(72, 740, "Punctuated name report 77,888")])
        + b"\nq 300 0 0 200 72 400 cm /GS-Q gs /ABCDEF+Q 10 Tf /Im1 Do Q\n"
    )
    pdf_gs_q = build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R/ABCDEF+Q 4 0 R>>/XObject<</Im1 6 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(gs_q_stream),
            _image_xobject(img_data, filter_name="FlateDecode"),
        ]
    )
    res_gs_q = extract_pdf(pdf_gs_q)
    assert isinstance(res_gs_q, PdfDocument)
    assert "Punctuated name report 77,888" in res_gs_q.plain_reading_order
    assert any(g.code == "inline_raster_omission" for g in res_gs_q.gaps)
    assert res_gs_q.pages[0].raster_coverage_ratio > 0.10
    import logging

    assert logging.getLogger("pypdf").propagate is True


def test_pdf_microscope_cropbox_subfrags_table_barrier_footer_and_sup() -> None:
    from tests.evaluation.fixtures.pdf import (
        pdf_microscope_cropbox_subfrags_table_barrier_sup,
    )

    doc = extract_pdf(pdf_microscope_cropbox_subfrags_table_barrier_sup())
    assert isinstance(doc, PdfDocument)
    assert len(doc.tables) == 1
    assert doc.tables[0].rows == (
        ("Division", "2025", "2024", "2023", "Change"),
        ("North Region", "19,150", "18,240", "17,110", "5.0%"),
        ("South Region", "24,310", "22,900", "21,450", "-%"),
        ("Total Group", "43,460", "41,140", "38,560", "5.6%"),
    )
    assert "year 2020 2 on the 3rd meeting date." in doc.plain_reading_order
    assert "20202" not in doc.plain_reading_order
    assert "Annual Report and Accounts 2026" in doc.plain_reading_order

    edge_stream = (
        b"BT /F1 10 Tf "
        b"1 0 0 1 60 720 Tm ( (2019) and (2018)) Tj "
        b"1 0 0 1 60 690 Tm (7) Tj "
        b"/F1 7.2 Tf 1 0 0 1 65.6 691.8 Tm (2) Tj "
        b"/F1 10 Tf 1 0 0 1 70 690 Tm (,310) Tj "
        b"ET"
    )
    edge_pdf = build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/CropBox[10 10 602 782]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(edge_stream),
        ]
    )
    edge_doc = extract_pdf(edge_pdf)
    assert isinstance(edge_doc, PdfDocument)
    assert "(2019) and (2018)" in edge_doc.plain_reading_order
    assert "( 2019)" not in edge_doc.plain_reading_order
    assert "72,310" in edge_doc.plain_reading_order
    assert "7 2,310" not in edge_doc.plain_reading_order

    from doc_extract.pdf import _is_running_footer_row

    assert _is_running_footer_row(("Annual Report", "Page 2024")) is True
    assert _is_running_footer_row(("Annual Report", "14")) is True
    assert _is_running_footer_row(("Category", "2024")) is False


def test_pdf_wave4_spread_wide_table_boundaries_dot_leaders_and_mixed_cmap() -> None:
    from doc_extract._pdf.triage import detect_broken_text_encoding
    from tests.evaluation.fixtures.pdf import (
        pdf_wave4_dot_leaders_table,
        pdf_wave4_spread_and_wide_table_integrity,
    )

    doc = extract_pdf(pdf_wave4_spread_and_wide_table_integrity())
    assert isinstance(doc, PdfDocument)
    assert len(doc.tables) == 3
    assert doc.tables[0].rows[0] == ("Segment", "2025", "2024", "Change")
    assert doc.tables[0].rows[-1] == ("Total Profit", "3,995", "3,390", "17.8%")
    assert doc.tables[1].rows[0] == (
        "Entity Name",
        "Class",
        "Held",
        "Registered Office",
    )
    assert len(doc.tables[1].rows) == 6
    assert doc.tables[2].rows == (
        ("Existing", "New Shares", "Proceeds"),
        ("100", "90", "15.00"),
        ("1,000", "900", "150.00"),
    )
    assert all(
        "Strategic report" not in " ".join(r) for t in doc.tables for r in t.rows
    )

    dot_doc = extract_pdf(pdf_wave4_dot_leaders_table())
    assert isinstance(dot_doc, PdfDocument)
    assert len(dot_doc.tables) == 1
    assert dot_doc.tables[0].rows == (
        ("Line Item", "2025", "2024"),
        ("Corrugated Packaging", "47.9", "41.2"),
        ("Restructuring Costs", "13.0", "9.4"),
        ("Total Segment Result", "60.9", "50.6"),
    )

    garbled = (
        "Normal executive summary paragraph with clean English text. " * 20
        + "e\u02a5orts on tKe part oI tKe *roup\x0f sta\u02a5 e\u02a6cac\\ \x15\x13\x14 "
        + "2tKerXQFOaVVL\u029eeGIaFtorVoILQMXr\\ \x11\x0e\x0f"
    )
    assert detect_broken_text_encoding(garbled, has_unmapped_font=False) is not None
    clean_en = "Consolidated revenue increased 8.7% to £3,995m in FY2025." * 10
    assert detect_broken_text_encoding(clean_en, has_unmapped_font=False) is None
    ipa_clean = (
        "Corporate overview (pronounced /\u02cc\u026ant\u0259\u02c8n\u00e6\u0283\u0259n\u0259l/) "
        "covering regional offices for Mallam A\u0253ubakar Ma\u0257aki and Nana \u0254heneba K\u025bn\u025b."
    )
    assert detect_broken_text_encoding(ipa_clean, has_unmapped_font=False) is None

    edge_tbl_p1 = (
        b"BT /F1 9 Tf "
        b"1 0 0 1 50 740 Tm (Director) Tj 1 0 0 1 170 740 Tm (Role) Tj 1 0 0 1 290 740 Tm (Committee) Tj 1 0 0 1 410 740 Tm (Meetings) Tj "
        b"1 0 0 1 50 722 Tm (Bob Jones) Tj 1 0 0 1 170 722 Tm (Executive) Tj 1 0 0 1 290 722 Tm (Board) Tj 1 0 0 1 410 722 Tm (8) Tj "
        b"1 0 0 1 50 704 Tm (Jane Doe) Tj 1 0 0 1 170 704 Tm (Non-Executive) Tj 1 0 0 1 290 704 Tm (Audit) Tj 1 0 0 1 410 704 Tm (6) Tj "
        b"ET"
    )
    edge_tbl_p2 = (
        b"BT /F1 9 Tf "
        b"1 0 0 1 50 760 Tm (Department) Tj 1 0 0 1 220 760 Tm (Headcount) Tj "
        b"1 0 0 1 50 742 Tm (Engineering) Tj 1 0 0 1 220 742 Tm (142) Tj "
        b"ET"
    )
    edge_tbl_pdf = build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R 4 0 R]/Count 2>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 5 0 R>>>>/Contents 6 0 R>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 5 0 R>>>>/Contents 7 0 R>>",
            _font_obj(),
            _stream_obj(edge_tbl_p1),
            _stream_obj(edge_tbl_p2),
        ]
    )
    edge_res = extract_pdf(edge_tbl_pdf)
    assert isinstance(edge_res, PdfDocument)
    assert len(edge_res.tables) == 2
    assert edge_res.tables[0].rows[-1] == ("Jane Doe", "Non-Executive", "Audit", "6")
    assert edge_res.tables[1].rows == (
        ("Department", "Headcount"),
        ("Engineering", "142"),
    )

    cont_p1 = (
        b"BT /F1 9 Tf "
        b"1 0 0 1 50 760 Tm (Metric) Tj 1 0 0 1 220 760 Tm (Count) Tj "
        b"1 0 0 1 50 742 Tm (Regions) Tj 1 0 0 1 220 742 Tm (5) Tj "
        b"ET"
    )
    cont_p2 = (
        b"BT /F1 9 Tf 1 0 0 1 50 760 Tm (Countries) Tj 1 0 0 1 220 760 Tm (8) Tj ET"
    )
    cont_res = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R 4 0 R]/Count 2>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 5 0 R>>>>/Contents 6 0 R>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 5 0 R>>>>/Contents 7 0 R>>",
                _font_obj(),
                _stream_obj(cont_p1),
                _stream_obj(cont_p2),
            ]
        )
    )
    assert isinstance(cont_res, PdfDocument)
    assert len(cont_res.tables) == 1
    assert cont_res.tables[0].rows[-1] == ("Countries", "8")

    a4_land = (
        b"BT /F1 9 Tf "
        b"1 0 0 1 40 520 Tm (Entity Name) Tj 1 0 0 1 220 520 Tm (Class) Tj 1 0 0 1 320 520 Tm (Held) Tj 1 0 0 1 450 520 Tm (Registered Office) Tj "
        b"1 0 0 1 40 502 Tm (Alpha Ltd) Tj 1 0 0 1 220 502 Tm (OS) Tj 1 0 0 1 320 502 Tm (100%) Tj 1 0 0 1 450 502 Tm (London EC2N) Tj "
        b"1 0 0 1 40 484 Tm (Beta Ltd) Tj 1 0 0 1 220 484 Tm (OS) Tj 1 0 0 1 320 484 Tm (100%) Tj 1 0 0 1 450 484 Tm (Manchester M1) Tj "
        b"1 0 0 1 40 466 Tm (Gamma Ltd) Tj 1 0 0 1 220 466 Tm (OS) Tj 1 0 0 1 320 466 Tm (100%) Tj 1 0 0 1 450 466 Tm (Bristol BS1) Tj "
        b"1 0 0 1 40 448 Tm (Delta Ltd) Tj 1 0 0 1 220 448 Tm (OS) Tj 1 0 0 1 320 448 Tm (100%) Tj 1 0 0 1 450 448 Tm (Leeds LS1) Tj "
        b"1 0 0 1 40 430 Tm (Epsilon Ltd) Tj 1 0 0 1 220 430 Tm (OS) Tj 1 0 0 1 320 430 Tm (100%) Tj 1 0 0 1 450 430 Tm (Edinburgh EH1) Tj "
        b"ET"
    )
    a4_res = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 842 595]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
                _font_obj(),
                _stream_obj(a4_land),
            ]
        )
    )
    assert isinstance(a4_res, PdfDocument)
    assert len(a4_res.tables) == 1
    assert a4_res.tables[0].rows[0] == (
        "Entity Name",
        "Class",
        "Held",
        "Registered Office",
    )

    ifrs_wrap = (
        b"BT /F1 9 Tf "
        b"1 0 0 1 330 756 Tm (31 December) Tj "
        b"1 0 0 1 280 740 Tm (Note) Tj 1 0 0 1 340 740 Tm (2025) Tj 1 0 0 1 410 740 Tm (2024) Tj "
        b"1 0 0 1 50 722 Tm (Operating profit) Tj 1 0 0 1 280 722 Tm (2) Tj 1 0 0 1 340 722 Tm (500.0) Tj 1 0 0 1 410 722 Tm (480.0) Tj "
        b"1 0 0 1 50 704 Tm (Total comprehensive income attributable to owners of) Tj "
        b"1 0 0 1 50 692 Tm (the parent) Tj 1 0 0 1 280 692 Tm (3) Tj 1 0 0 1 340 692 Tm (612.4) Tj 1 0 0 1 410 692 Tm (580.1) Tj "
        b"ET"
    )
    ifrs_res = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
                _font_obj(),
                _stream_obj(ifrs_wrap),
            ]
        )
    )
    assert isinstance(ifrs_res, PdfDocument)
    assert len(ifrs_res.tables) == 1
    assert any("31 December" in " ".join(r) for r in ifrs_res.tables[0].rows[:2])
    assert any("612.4" in r and "580.1" in r for r in ifrs_res.tables[0].rows)

    a4_6col = (
        b"BT /F1 9 Tf "
        b"1 0 0 1 40 520 Tm (Entity Name) Tj 1 0 0 1 180 520 Tm (Country) Tj 1 0 0 1 285 520 Tm (Class) Tj "
        b"1 0 0 1 430 520 Tm (Principal Activity) Tj 1 0 0 1 600 520 Tm (Held) Tj 1 0 0 1 700 520 Tm (Profit) Tj "
        b"1 0 0 1 40 502 Tm (Alpha Ltd) Tj 1 0 0 1 180 502 Tm (UK) Tj 1 0 0 1 285 502 Tm (OS) Tj "
        b"1 0 0 1 430 502 Tm (Holding company) Tj 1 0 0 1 600 502 Tm (100%) Tj 1 0 0 1 700 502 Tm (12.4) Tj "
        b"1 0 0 1 40 484 Tm (Beta Ltd) Tj 1 0 0 1 180 484 Tm (UK) Tj 1 0 0 1 285 484 Tm (OS) Tj "
        b"1 0 0 1 430 484 Tm (Retail banking) Tj 1 0 0 1 600 484 Tm (100%) Tj 1 0 0 1 700 484 Tm (18.1) Tj "
        b"1 0 0 1 40 466 Tm (Gamma Ltd) Tj 1 0 0 1 180 466 Tm (UK) Tj 1 0 0 1 285 466 Tm (OS) Tj "
        b"1 0 0 1 430 466 Tm (Asset management) Tj 1 0 0 1 600 466 Tm (100%) Tj 1 0 0 1 700 466 Tm (9.3) Tj "
        b"1 0 0 1 40 448 Tm (Delta Ltd) Tj 1 0 0 1 180 448 Tm (UK) Tj 1 0 0 1 285 448 Tm (OS) Tj "
        b"1 0 0 1 430 448 Tm (Insurance services) Tj 1 0 0 1 600 448 Tm (100%) Tj 1 0 0 1 700 448 Tm (7.5) Tj "
        b"1 0 0 1 40 430 Tm (Epsilon Ltd) Tj 1 0 0 1 180 430 Tm (UK) Tj 1 0 0 1 285 430 Tm (OS) Tj "
        b"1 0 0 1 430 430 Tm (Treasury funding) Tj 1 0 0 1 600 430 Tm (100%) Tj 1 0 0 1 700 430 Tm (4.2) Tj "
        b"ET"
    )
    a4_6_res = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 842 595]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
                _font_obj(),
                _stream_obj(a4_6col),
            ]
        )
    )
    assert isinstance(a4_6_res, PdfDocument)
    assert len(a4_6_res.tables) == 1
    assert len(a4_6_res.tables[0].rows[0]) == 6

    pv_stream = (
        b"BT /F1 9 Tf "
        b"1 0 0 1 50 760 Tm (Unique visitors) Tj 1 0 0 1 220 760 Tm (89) Tj "
        b"1 0 0 1 50 742 Tm (Page views) Tj 1 0 0 1 220 742 Tm (142) Tj "
        b"ET"
    )
    pv_res = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
                _font_obj(),
                _stream_obj(pv_stream),
            ]
        )
    )
    assert isinstance(pv_res, PdfDocument)
    assert len(pv_res.tables) == 1
    assert pv_res.tables[0].rows[-1] == ("Page views", "142")

    chrome_p1 = (
        b"BT /F1 9 Tf "
        b"1 0 0 1 50 800 Tm (Annual Report) Tj 1 0 0 1 500 800 Tm (14) Tj "
        b"1 0 0 1 50 40 Tm (Strategic report) Tj 1 0 0 1 180 40 Tm (Governance) Tj 1 0 0 1 320 40 Tm (Financials) Tj 1 0 0 1 500 40 Tm (14) Tj "
        b"ET"
    )
    chrome_p2 = (
        b"BT /F1 9 Tf "
        b"1 0 0 1 50 760 Tm (Segment) Tj 1 0 0 1 220 760 Tm (2025) Tj 1 0 0 1 310 760 Tm (2024) Tj 1 0 0 1 400 760 Tm (Change) Tj "
        b"1 0 0 1 50 742 Tm (Core) Tj 1 0 0 1 220 742 Tm (100) Tj 1 0 0 1 310 742 Tm (90) Tj 1 0 0 1 400 742 Tm (11%) Tj "
        b"ET"
    )
    chrome_res = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R 4 0 R]/Count 2>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 5 0 R>>>>/Contents 6 0 R>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 5 0 R>>>>/Contents 7 0 R>>",
                _font_obj(),
                _stream_obj(chrome_p1),
                _stream_obj(chrome_p2),
            ]
        )
    )
    assert isinstance(chrome_res, PdfDocument)
    assert len(chrome_res.tables) == 1
    assert chrome_res.tables[0].page_numbers == (2,)
    assert chrome_res.tables[0].rows[0] == ("Segment", "2025", "2024", "Change")

    tight_dot = (
        b"BT /F1 9 Tf "
        b"1 0 0 1 50 740 Tm (Line Item) Tj 1 0 0 1 340 740 Tm (2025) Tj 1 0 0 1 420 740 Tm (2024) Tj "
        b"1 0 0 1 50 722 Tm (Corrugated Packaging) Tj 1 0 0 1 155 722 Tm (.) Tj 1 0 0 1 163 722 Tm (.) Tj 1 0 0 1 171 722 Tm (.) Tj 1 0 0 1 179 722 Tm (.) Tj 1 0 0 1 340 722 Tm (47.9) Tj 1 0 0 1 420 722 Tm (41.2) Tj "
        b"1 0 0 1 50 704 Tm (Cash) Tj 1 0 0 1 155 704 Tm (.) Tj 1 0 0 1 163 704 Tm (.) Tj 1 0 0 1 171 704 Tm (.) Tj 1 0 0 1 179 704 Tm (.) Tj 1 0 0 1 340 704 Tm (13.0) Tj 1 0 0 1 420 704 Tm (9.4) Tj "
        b"ET"
    )
    tight_dot_res = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
                _font_obj(),
                _stream_obj(tight_dot),
            ]
        )
    )
    assert isinstance(tight_dot_res, PdfDocument)
    assert len(tight_dot_res.tables) == 1
    assert tight_dot_res.tables[0].rows == (
        ("Line Item", "2025", "2024"),
        ("Corrugated Packaging", "47.9", "41.2"),
        ("Cash", "13.0", "9.4"),
    )


def test_pdf_wave5_financial_validity_regressions() -> None:
    from doc_extract._pdf import geom as pdf_geom, layout as lay, tables as tbl
    from tests.evaluation.fixtures.pdf import (
        pdf_wave5_asymmetric_spreads_and_glossary_panels,
        pdf_wave5_tight_subcols_wrapped_rows_and_units,
    )

    doc137 = extract_pdf(pdf_wave5_tight_subcols_wrapped_rows_and_units())
    assert isinstance(doc137, PdfDocument)
    assert len(doc137.tables) == 3
    t_div, t_sites, t_appc = doc137.tables
    assert t_div.unit_qualifiers == ()
    assert len(t_div.rows) == 5
    assert ("Regional ExCo", "11", "3", "27% 2", "8", "73%", "9", "2") in t_div.rows
    assert not any("statutory reporting" in " ".join(r) for r in t_div.rows)
    assert len(t_sites.rows[0]) == 6
    assert (
        "Buckshaw Clinic",
        "Buckshaw Village",
        "2021",
        "2,415",
        "10,200",
        "91%",
    ) in t_sites.rows
    assert len(t_appc.rows[0]) == 10
    assert t_appc.rows[1][0] == "North" and t_appc.rows[1][-1] == "195.5"

    doc138 = extract_pdf(pdf_wave5_asymmetric_spreads_and_glossary_panels())
    assert isinstance(doc138, PdfDocument)
    p1_tbls = [t for t in doc138.tables if t.page_numbers == (1,)]
    assert len(p1_tbls) == 2
    assert len(p1_tbls[0].rows[0]) == 4 and len(p1_tbls[1].rows[0]) == 4
    assert ("Goodwill", "(12)", "2,970.6", "2,993.1") in p1_tbls[0].rows
    assert ("Share capital", "(24)", "1,785.2", "1,099.4") in p1_tbls[1].rows
    p2_tbls = [t for t in doc138.tables if t.page_numbers == (2,)]
    assert len(p2_tbls) == 2
    assert any(
        "Profit after tax" in r
        and "64.7" in r
        and "(142.0)" in r
        and "206.7" in r
        and "159.6" in r
        and "(40.6)" in r
        and "200.2" in r
        for r in p2_tbls[1].rows
    )
    p3_tbls = [t for t in doc138.tables if t.page_numbers == (3,)]
    assert len(p3_tbls) == 1
    assert len(p3_tbls[0].rows) == 27
    assert all(len(r) == 2 for r in p3_tbls[0].rows)

    zebra_stream = (
        b"q 0.5 w "
        b"92 500 m 92 552 l S 290 500 m 290 552 l S 420 500 m 420 552 l S 560 500 m 560 552 l S "
        b"92 552 m 560 552 l S 92 526 m 560 526 l S 92 500 m 560 500 l S Q "
        b"BT /F1 8 Tf "
        b"1 0 0 1 72 600 Tm (The poll results incorporating proxy votes lodged before the meeting are set out below.) Tj "
        b"1 0 0 1 72 586 Tm (All ordinary resolutions passed by the required majority of voting members.) Tj "
        b"1 0 0 1 300 572 Tm (For) Tj 1 0 0 1 430 572 Tm (Against) Tj 1 0 0 1 500 572 Tm (Total) Tj "
        b"1 0 0 1 72 560 Tm (No) Tj 1 0 0 1 100 560 Tm (Resolution) Tj 1 0 0 1 300 560 Tm (Votes) Tj 1 0 0 1 430 560 Tm (Votes) Tj 1 0 0 1 500 560 Tm (Cast) Tj "
        b"1 0 0 1 100 546 Tm (Approval of annual report) Tj "
        b"1 0 0 1 72 536 Tm (1.) Tj 1 0 0 1 300 536 Tm (436,268) Tj 1 0 0 1 430 536 Tm (4,237) Tj 1 0 0 1 500 536 Tm (440,505) Tj "
        b"1 0 0 1 100 520 Tm (Approval of remuneration) Tj "
        b"1 0 0 1 72 510 Tm (2.) Tj 1 0 0 1 300 510 Tm (432,954) Tj 1 0 0 1 430 510 Tm (3,533) Tj 1 0 0 1 500 510 Tm (436,487) Tj "
        b"1 0 0 1 72 488 Tm (3.) Tj 1 0 0 1 100 488 Tm (Audit appointment) Tj 1 0 0 1 300 488 Tm (435,100) Tj 1 0 0 1 430 488 Tm (1,200) Tj 1 0 0 1 500 488 Tm (436,300) Tj "
        b"ET"
    )
    zebra_res = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 650 620]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
                _font_obj(),
                _stream_obj(zebra_stream),
            ]
        )
    )
    assert isinstance(zebra_res, PdfDocument)
    assert len(zebra_res.tables) == 1
    assert any(
        "436,268" in r and "4,237" in r and "440,505" in r
        for r in zebra_res.tables[0].rows
    )

    gloss_lines = [b"BT /F1 8 Tf "]
    left_terms = [
        ("AGM", "Annual general meeting of shareholders"),
        ("CAPEX", "Capital expenditure on fixed assets"),
        ("EBITDA", "Earnings before interest and tax"),
        ("EPS", "Earnings per ordinary share"),
        ("GAAP", "Generally accepted accounting rules"),
        ("GHG", "Greenhouse gas emissions scope"),
        ("IFRS", "International financial reporting"),
        ("KPI", "Key performance indicator metric"),
    ]
    right_terms = [
        ("LTIP", "Long term incentive plan awards"),
        ("NAV", "Net asset value per share basis"),
        ("OEM", "Original equipment manufacturer"),
        ("ROCE", "Return on capital employed ratio"),
        ("RNS", "Regulatory news service release"),
        ("TSR", "Total shareholder return measure"),
        ("WAULT", "Weighted average unexpired lease"),
        ("YOY", "Year on year comparative change"),
    ]
    for idx, (term, desc) in enumerate(left_terms):
        y = 740 - idx * 24
        gloss_lines.append(
            f"1 0 0 1 50 {y} Tm ({term}) Tj 1 0 0 1 110 {y} Tm ({desc}) Tj ".encode(
                "ascii"
            )
        )
    for idx, (term, desc) in enumerate(right_terms):
        y = 728 - idx * 24
        gloss_lines.append(
            f"1 0 0 1 315 {y} Tm ({term}) Tj 1 0 0 1 375 {y} Tm ({desc}) Tj ".encode(
                "ascii"
            )
        )
    gloss_lines.append(b"ET")
    gloss_res = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
                _font_obj(),
                _stream_obj(b"".join(gloss_lines)),
            ]
        )
    )
    assert isinstance(gloss_res, PdfDocument)
    plain_g = gloss_res.plain_reading_order
    assert 0 <= plain_g.find("KPI") < plain_g.find("LTIP") < plain_g.find("YOY")

    pct_stream = (
        b"BT /F1 6 Tf "
        b"1 0 0 1 50 720 Tm (Metric) Tj 1 0 0 1 130 720 Tm (2023) Tj 1 0 0 1 154 720 Tm (2022) Tj 1 0 0 1 175 720 Tm (2021) Tj "
        b"1 0 0 1 50 708 Tm (Salary) Tj 1 0 0 1 130 708 Tm (947k) Tj 1 0 0 1 154 708 Tm (496k) Tj 1 0 0 1 175 708 Tm (733k) Tj "
        b"1 0 0 1 50 696 Tm (Bonus) Tj 1 0 0 1 128 696 Tm (31.5%) Tj 1 0 0 1 159.0 696 Tm (0%) Tj 1 0 0 1 171.2 696 Tm (33.9%) Tj "
        b"1 0 0 1 50 684 Tm (Delta) Tj 1 0 0 1 128 684 Tm (12.0%) Tj 1 0 0 1 159.0 684 Tm (0%) Tj 1 0 0 1 171.2 684 Tm ((4.5%)) Tj "
        b"ET"
    )
    pct_res = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
                _font_obj(),
                _stream_obj(pct_stream),
            ]
        )
    )
    assert isinstance(pct_res, PdfDocument)
    assert len(pct_res.tables) == 1
    assert ("Bonus", "31.5%", "0%", "33.9%") in pct_res.tables[0].rows
    assert ("Delta", "12.0%", "0%", "(4.5%)") in pct_res.tables[0].rows

    assert (
        pdf_geom.is_sub_frag_gap("%", "2", (0.0, 0.0, 6.0, 6.0), (9.0, 2.8, 11.5, 6.2))
        is False
    )

    paren_sup = (
        b"BT /F1 9 Tf "
        b"1 0 0 1 50 720 Tm (Diverse share (17%)) Tj "
        b"/F1 5 Tf 1 0 0 1 135 724 Tm (3) Tj ET"
    )
    paren_res = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
                _font_obj(),
                _stream_obj(paren_sup),
            ]
        )
    )
    assert isinstance(paren_res, PdfDocument)
    assert "(17%) 3" in paren_res.plain_reading_order
    assert "(17%)3" not in paren_res.plain_reading_order

    tight_rows = [
        [
            lay.TextFrag("27%", 100.0, 500.0, 118.0, 508.0),
            lay.TextFrag("2", 118.4, 503.0, 121.0, 508.2),
        ],
        [
            lay.TextFrag("(17%)", 100.0, 480.0, 122.0, 488.0),
            lay.TextFrag("3", 122.4, 483.0, 125.0, 488.2),
        ],
    ]
    tight_out = lay.merge_tight_inline_frags(tight_rows)
    assert [f.text for f in tight_out[0]] == ["27%", "2"]
    assert [f.text for f in tight_out[1]] == ["(17%)", "3"]

    narrow_rows = [
        [
            lay.TextFrag(
                "Andrew is Chairman of", 40.0, 700.0 - i * 12.0, 155.0, 709.0 - i * 12.0
            ),
            lay.TextFrag(
                "Steve is Chief Executive",
                175.0,
                700.0 - i * 12.0,
                290.0,
                709.0 - i * 12.0,
            ),
        ]
        for i in range(7)
    ]
    narrow_split = lay.split_prose_column_bands(narrow_rows)
    assert len(narrow_split) == 14
    assert all(len(r) == 1 for r in narrow_split)

    back_to_back = (
        b"BT /F1 8 Tf "
        b"1 0 0 1 40 740 Tm (Item) Tj 1 0 0 1 200 740 Tm (2025) Tj 1 0 0 1 260 740 Tm (2024) Tj "
        b"1 0 0 1 40 726 Tm (Cash flow A) Tj 1 0 0 1 200 726 Tm (10.0) Tj 1 0 0 1 260 726 Tm (9.0) Tj "
        b"1 0 0 1 40 712 Tm (Cash flow B) Tj 1 0 0 1 200 712 Tm (20.0) Tj 1 0 0 1 260 712 Tm (18.0) Tj "
        b"1 0 0 1 40 698 Tm (Cash flow C) Tj 1 0 0 1 200 698 Tm (30.0) Tj 1 0 0 1 260 698 Tm (27.0) Tj "
        b"1 0 0 1 40 660 Tm (Debt) Tj 1 0 0 1 130 660 Tm (Q1) Tj 1 0 0 1 180 660 Tm (Q2) Tj "
        b"1 0 0 1 230 660 Tm (Q3) Tj 1 0 0 1 280 660 Tm (Q4) Tj 1 0 0 1 330 660 Tm (Total) Tj "
        b"1 0 0 1 40 646 Tm (Loans) Tj 1 0 0 1 130 646 Tm (1.0) Tj 1 0 0 1 180 646 Tm (2.0) Tj "
        b"1 0 0 1 230 646 Tm (3.0) Tj 1 0 0 1 280 646 Tm (4.0) Tj 1 0 0 1 330 646 Tm (10.0) Tj "
        b"1 0 0 1 40 632 Tm (Bonds) Tj 1 0 0 1 130 632 Tm (5.0) Tj 1 0 0 1 180 632 Tm (6.0) Tj "
        b"1 0 0 1 230 632 Tm (7.0) Tj 1 0 0 1 280 632 Tm (8.0) Tj 1 0 0 1 330 632 Tm (26.0) Tj "
        b"1 0 0 1 40 618 Tm (Net) Tj 1 0 0 1 130 618 Tm (6.0) Tj 1 0 0 1 180 618 Tm (8.0) Tj "
        b"1 0 0 1 230 618 Tm (10.0) Tj 1 0 0 1 280 618 Tm (12.0) Tj 1 0 0 1 330 618 Tm (36.0) Tj "
        b"ET"
    )
    b2b_res = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
                _font_obj(),
                _stream_obj(back_to_back),
            ]
        )
    )
    assert isinstance(b2b_res, PdfDocument)
    assert [len(t.rows[0]) for t in b2b_res.tables] == [3, 6]

    three_panel = [b"BT /F1 8 Tf "]
    for idx in range(10):
        y1 = 500 - idx * 18
        y2 = 492 - idx * 16
        y3 = 486 - idx * 14
        three_panel.append(
            f"1 0 0 1 50 {y1} Tm (Col one bio line {idx} details governance experience) Tj "
            f"1 0 0 1 320 {y2} Tm (Col two bio line {idx} details committee background) Tj ".encode(
                "ascii"
            )
        )
        if idx == 0:
            three_panel.append(
                f"1 0 0 1 560 {y3} Tm (Director) Tj 1 0 0 1 650 {y3} Tm (Board) Tj "
                f"1 0 0 1 695 {y3} Tm (Audit) Tj 1 0 0 1 740 {y3} Tm (Rem) Tj ".encode(
                    "ascii"
                )
            )
        else:
            three_panel.append(
                f"1 0 0 1 560 {y3} Tm (Member {idx}) Tj 1 0 0 1 655 {y3} Tm (6) Tj "
                f"1 0 0 1 700 {y3} Tm (5) Tj 1 0 0 1 745 {y3} Tm (8) Tj ".encode(
                    "ascii"
                )
            )
    three_panel.append(b"ET")
    tp_res = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 842 595]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
                _font_obj(),
                _stream_obj(b"".join(three_panel)),
            ]
        )
    )
    assert isinstance(tp_res, PdfDocument)
    assert any(
        len(t.rows[0]) == 4 and ("Member 1", "6", "5", "8") in t.rows
        for t in tp_res.tables
    )

    same_y_dual = [
        [
            lay.TextFrag(
                f"LeftRow {i}", 40.0, 500.0 - i * 14.0, 120.0, 509.0 - i * 14.0
            ),
            lay.TextFrag(f"{i + 1}0", 150.0, 500.0 - i * 14.0, 175.0, 509.0 - i * 14.0),
            lay.TextFrag(f"{i + 2}0", 210.0, 500.0 - i * 14.0, 235.0, 509.0 - i * 14.0),
            lay.TextFrag(
                f"RightRow {i}", 300.0, 500.0 - i * 14.0, 410.0, 509.0 - i * 14.0
            ),
            lay.TextFrag(
                f"{i + 3}.1", 490.0, 500.0 - i * 14.0, 520.0, 509.0 - i * 14.0
            ),
            lay.TextFrag(
                f"{i + 4}.2", 590.0, 500.0 - i * 14.0, 620.0, 509.0 - i * 14.0
            ),
            lay.TextFrag(
                f"{i + 5}.3", 700.0, 500.0 - i * 14.0, 730.0, 509.0 - i * 14.0
            ),
        ]
        for i in range(6)
    ]
    assert len(tbl.split_panel_spreads(same_y_dual, page_width=842.0)) == 2


def test_pdf_wave5_review_counterexamples() -> None:
    from doc_extract._pdf import tables as tbl

    rep_right = [
        b"BT /F1 8 Tf ",
        b"1 0 0 1 82 740 Tm (No.) Tj 1 0 0 1 102 740 Tm (Beneficiary) Tj "
        b"1 0 0 1 251 740 Tm (No.) Tj 1 0 0 1 271 740 Tm (Beneficiary) Tj "
        b"1 0 0 1 420 740 Tm (No.) Tj 1 0 0 1 440 740 Tm (Beneficiary) Tj ",
    ]
    for idx in range(8):
        y = 724 - idx * 14
        rep_right.append(
            f"1 0 0 1 64 {y} Tm ({101 + idx}) Tj 1 0 0 1 102 {y} Tm (Holder Alpha {idx}) Tj "
            f"1 0 0 1 233 {y} Tm ({201 + idx}) Tj 1 0 0 1 271 {y} Tm (Holder Beta {idx}) Tj "
            f"1 0 0 1 402 {y} Tm ({301 + idx}) Tj 1 0 0 1 440 {y} Tm (Holder Gamma {idx}) Tj ".encode(
                "ascii"
            )
        )
    rep_right.append(
        b"1 0 0 1 64 585 Tm (All listed shareholdings are verified from the statutory register as of) Tj "
        b"1 0 0 1 64 573 Tm (31 December 2025.) Tj ET"
    )
    rep_res = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
                _font_obj(),
                _stream_obj(b"".join(rep_right)),
            ]
        )
    )
    assert isinstance(rep_res, PdfDocument)
    assert len(rep_res.tables) == 1
    assert all(len(r) == 2 for r in rep_res.tables[0].rows)
    assert ("101", "Holder Alpha 0") in rep_res.tables[0].rows
    assert ("201", "Holder Beta 0") in rep_res.tables[0].rows
    assert ("301", "Holder Gamma 0") in rep_res.tables[0].rows
    p_rep = rep_res.plain_reading_order
    assert (
        p_rep.find("Holder Gamma 7")
        < p_rep.find("All listed shareholdings")
        < p_rep.find("31 December 2025.")
    )

    vote_wrap = (
        b"BT /F1 8 Tf "
        b"1 0 0 1 50 740 Tm (No) Tj 1 0 0 1 85 740 Tm (Resolution) Tj 1 0 0 1 320 740 Tm (For) Tj 1 0 0 1 400 740 Tm (Against) Tj 1 0 0 1 480 740 Tm (Withheld) Tj "
        b"1 0 0 1 50 724 Tm (1) Tj 1 0 0 1 85 724 Tm (Approve annual report) Tj 1 0 0 1 320 724 Tm (436,268) Tj 1 0 0 1 400 724 Tm (4,237) Tj 1 0 0 1 480 724 Tm (120) Tj "
        b"1 0 0 1 50 708 Tm (2) Tj 1 0 0 1 85 708 Tm (Approve remuneration) Tj 1 0 0 1 320 708 Tm (432,954) Tj 1 0 0 1 400 708 Tm (3,533) Tj 1 0 0 1 480 708 Tm (95) Tj "
        b"1 0 0 1 50 692 Tm (3) Tj 1 0 0 1 85 692 Tm (Authorise the Directors to allot ordinary shares in) Tj "
        b"1 0 0 1 85 680 Tm (the Company up to aggregate nominal amount) Tj 1 0 0 1 320 680 Tm (410,500) Tj 1 0 0 1 400 680 Tm (25,900) Tj 1 0 0 1 480 680 Tm (87) Tj "
        b"1 0 0 1 50 664 Tm (4) Tj 1 0 0 1 85 664 Tm (Re-appoint external auditors) Tj 1 0 0 1 320 664 Tm (435,100) Tj 1 0 0 1 400 664 Tm (1,200) Tj 1 0 0 1 480 664 Tm (44) Tj "
        b"1 0 0 1 50 644 Tm (Notes) Tj 1 0 0 1 115 644 Tm (1 Total votes include discretionary proxy instructions received before cutoff.) Tj "
        b"ET"
    )
    vw_res = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
                _font_obj(),
                _stream_obj(vote_wrap),
            ]
        )
    )
    assert isinstance(vw_res, PdfDocument)
    assert len(vw_res.tables) == 1
    assert any(
        "435,100" in r and "1,200" in r and "44" in r for r in vw_res.tables[0].rows
    )
    assert not any("discretionary proxy" in " ".join(r) for r in vw_res.tables[0].rows)

    assert (
        tbl._can_fold_prefix_into_data(
            ["Balance Sheet", "", "As at 31 Dec", ""],
            ["", "Note", "2025", "2024"],
        )
        is False
    )
    assert (
        tbl._can_fold_prefix_into_data(
            ["Continuing", "", "Audited", ""],
            ["", "Revenue", "1,450.2", "1,320.8"],
        )
        is False
    )
    assert (
        tbl._can_fold_prefix_into_data(
            ["Buckshaw Clinic", "Buckshaw", "", "", "", ""],
            ["", "Village", "2021", "2,415", "10,200", "91%"],
        )
        is True
    )

    risk_lines = [
        b"BT /F1 8 Tf ",
        b"1 0 0 1 40 750 Tm (Principal risk item) Tj 1 0 0 1 190 750 Tm (Trend) Tj 1 0 0 1 280 750 Tm (Mitigation action across group) Tj ",
    ]
    for idx in range(5):
        y = 730 - idx * 42
        risk_lines.append(
            f"1 0 0 1 40 {y} Tm (Cyber security risk {idx}) Tj 1 0 0 1 190 {y} Tm (Stable) Tj "
            f"1 0 0 1 280 {y} Tm (Continuous monitoring of network perimeter controls) Tj "
            f"1 0 0 1 280 {y - 12} Tm (and independent penetration testing conducted twice) Tj "
            f"1 0 0 1 280 {y - 24} Tm (annually with board audit committee oversight.) Tj ".encode(
                "ascii"
            )
        )
    risk_lines.append(b"ET")
    risk_res = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
                _font_obj(),
                _stream_obj(b"".join(risk_lines)),
            ]
        )
    )
    assert isinstance(risk_res, PdfDocument)
    assert (
        "Cyber security risk 0\tStable\tContinuous monitoring"
        in risk_res.plain_reading_order
    )

    na_stream = (
        b"BT /F1 8 Tf "
        b"1 0 0 1 50 740 Tm (Metric) Tj 1 0 0 1 220 740 Tm (Current) Tj 1 0 0 1 300 740 Tm (Prior) Tj 1 0 0 1 380 740 Tm (Target) Tj "
        b"1 0 0 1 50 724 Tm (Scope 1) Tj 1 0 0 1 220 724 Tm (12.5) Tj 1 0 0 1 300 724 Tm (n/a) Tj 1 0 0 1 380 724 Tm (10.0) Tj "
        b"1 0 0 1 50 708 Tm (Scope 2) Tj 1 0 0 1 220 708 Tm (8.3) Tj 1 0 0 1 300 708 Tm (n/a) Tj 1 0 0 1 380 708 Tm (6.0) Tj "
        b"1 0 0 1 50 692 Tm (Scope 3) Tj 1 0 0 1 220 692 Tm (44.1) Tj 1 0 0 1 300 692 Tm (n/a) Tj 1 0 0 1 380 692 Tm (35.0) Tj "
        b"ET"
    )
    na_res = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
                _font_obj(),
                _stream_obj(na_stream),
            ]
        )
    )
    assert isinstance(na_res, PdfDocument)
    assert len(na_res.tables) == 1
    assert na_res.tables[0].rows[0] == ("Metric", "Current", "Prior", "Target")
    assert na_res.tables[0].rows[1] == ("Scope 1", "12.5", "n/a", "10.0")

    cred_lines = [
        b"q 0.5 w 50 496 m 1000 496 l S 50 355 m 1000 355 l S Q ",
        b"BT /F1 8 Tf ",
        b"1 0 0 1 50 504 Tm (Facility) Tj 1 0 0 1 210 504 Tm (Borrower) Tj 1 0 0 1 370 504 Tm (Maturity) Tj "
        b"1 0 0 1 550 504 Tm (Covenant Basis) Tj 1 0 0 1 760 504 Tm (Drawn GBPm) Tj 1 0 0 1 900 504 Tm (Limit GBPm) Tj ",
    ]
    for idx in range(7):
        y = 480 - idx * 18
        cred_lines.append(
            f"1 0 0 1 50 {y} Tm (RCF Tranche {idx}) Tj 1 0 0 1 210 {y} Tm (HoldCo Ltd) Tj 1 0 0 1 370 {y} Tm (2029) Tj "
            f"1 0 0 1 550 {y} Tm (Net Debt Leverage) Tj 1 0 0 1 760 {y} Tm ({100 + idx}.0) Tj 1 0 0 1 900 {y} Tm ({250 + idx}.0) Tj ".encode(
                "ascii"
            )
        )
    cred_lines.append(b"ET")
    cred_res = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 1058 595]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
                _font_obj(),
                _stream_obj(b"".join(cred_lines)),
            ]
        )
    )
    assert isinstance(cred_res, PdfDocument)
    assert len(cred_res.tables) == 1
    assert len(cred_res.tables[0].rows[0]) == 6
    assert (
        "RCF Tranche 0",
        "HoldCo Ltd",
        "2029",
        "Net Debt Leverage",
        "100.0",
        "250.0",
    ) in cred_res.tables[0].rows

    bond_stream = (
        b"BT /F1 7.5 Tf "
        b"1 0 0 1 40 740 Tm (Instrument) Tj 1 0 0 1 190 740 Tm (Currency) Tj "
        b"1 0 0 1 250 740 Tm (Year) Tj 1 0 0 1 310 740 Tm (Fair value) Tj "
        b"1 0 0 1 40 724 Tm (5.75% 375m bond) Tj 1 0 0 1 190 724 Tm (GBP) Tj "
        b"1 0 0 1 250 724 Tm (2022) Tj 1 0 0 1 310 724 Tm (394.6) Tj "
        b"1 0 0 1 40 708 Tm (3.25% 250m bond) Tj 1 0 0 1 190 708 Tm (GBP) Tj "
        b"1 0 0 1 250 708 Tm (2029) Tj 1 0 0 1 310 708 Tm (261.2) Tj "
        b"1 0 0 1 40 692 Tm (6.00% 150m note) Tj 1 0 0 1 190 692 Tm (EUR) Tj "
        b"1 0 0 1 250 692 Tm (2031) Tj 1 0 0 1 310 692 Tm (155.8) Tj "
        b"ET"
    )
    bond_res = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
                _font_obj(),
                _stream_obj(bond_stream),
            ]
        )
    )
    assert isinstance(bond_res, PdfDocument)
    assert len(bond_res.tables) == 1
    assert ("5.75% 375m bond", "GBP", "2022", "394.6") in bond_res.tables[0].rows

    rep_titled = [
        b"BT /F1 8 Tf ",
        b"1 0 0 1 64 762 Tm (Statutory Register of Principal Shareholders as at 31 December 2025) Tj ",
        b"1 0 0 1 82 740 Tm (No.) Tj 1 0 0 1 102 740 Tm (Beneficiary) Tj "
        b"1 0 0 1 251 740 Tm (No.) Tj 1 0 0 1 271 740 Tm (Beneficiary) Tj "
        b"1 0 0 1 420 740 Tm (No.) Tj 1 0 0 1 440 740 Tm (Beneficiary) Tj ",
    ]
    for idx in range(8):
        y = 724 - idx * 14
        rep_titled.append(
            f"1 0 0 1 64 {y} Tm ({101 + idx}) Tj 1 0 0 1 102 {y} Tm (Holder Alpha {idx}) Tj "
            f"1 0 0 1 233 {y} Tm ({201 + idx}) Tj 1 0 0 1 271 {y} Tm (Holder Beta {idx}) Tj "
            f"1 0 0 1 402 {y} Tm ({301 + idx}) Tj 1 0 0 1 440 {y} Tm (Holder Gamma {idx}) Tj ".encode(
                "ascii"
            )
        )
    rep_titled.append(
        b"1 0 0 1 64 612 Tm (109) Tj 1 0 0 1 102 612 Tm (Holder Alpha 8) Tj "
        b"1 0 0 1 64 585 Tm (All listed shareholdings are verified from the statutory register as of) Tj "
        b"1 0 0 1 64 573 Tm (31 December 2025 by the Company Secretary.) Tj ET"
    )
    rt_res = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
                _font_obj(),
                _stream_obj(b"".join(rep_titled)),
            ]
        )
    )
    assert isinstance(rt_res, PdfDocument)
    p_rt = rt_res.plain_reading_order
    assert (
        p_rt.find("Statutory Register")
        < p_rt.find("Holder Alpha 0")
        < p_rt.find("Holder Alpha 8")
        < p_rt.find("Holder Beta 0")
        < p_rt.find("Holder Gamma 7")
        < p_rt.find("31 December 2025 by the Company Secretary.")
    )

    sup_hdr = (
        b"BT /F1 8 Tf "
        b"1 0 0 1 50 740 Tm (Committee) Tj 1 0 0 1 200 740 Tm (Diverse Share) Tj 1 0 0 1 320 740 Tm (Target Share) Tj "
        b"1 0 0 1 50 727 Tm (Group Board) Tj 1 0 0 1 200 727 Tm (27%) Tj /F1 4.5 Tf 1 0 0 1 217 730.5 Tm (1) Tj "
        b"/F1 8 Tf 1 0 0 1 320 727 Tm (33%) Tj /F1 4.5 Tf 1 0 0 1 337 730.5 Tm (2) Tj "
        b"/F1 8 Tf 1 0 0 1 50 714 Tm (Audit Comm) Tj 1 0 0 1 200 714 Tm ((4.5%)) Tj 1 0 0 1 320 714 Tm (-8.4%) Tj "
        b"ET"
    )
    sh_res = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
                _font_obj(),
                _stream_obj(sup_hdr),
            ]
        )
    )
    assert isinstance(sh_res, PdfDocument)
    assert len(sh_res.tables) == 1
    assert sh_res.tables[0].rows[0] == ("Committee", "Diverse Share", "Target Share")
    assert sh_res.tables[0].rows[1] == ("Group Board", "27% 1", "33% 2")
    assert sh_res.tables[0].rows[2] == ("Audit Comm", "(4.5%)", "-8.4%")
    assert tbl.is_numeric_cell("(17%) 3") is True
    assert tbl.is_numeric_cell("(4.5%) 1") is True

    long_vote = (
        b"BT /F1 8 Tf "
        b"1 0 0 1 50 740 Tm (No) Tj 1 0 0 1 85 740 Tm (Resolution) Tj 1 0 0 1 360 740 Tm (For) Tj 1 0 0 1 430 740 Tm (Against) Tj 1 0 0 1 500 740 Tm (Withheld) Tj "
        b"1 0 0 1 50 724 Tm (1) Tj 1 0 0 1 85 724 Tm (Approve annual report) Tj 1 0 0 1 360 724 Tm (436,268) Tj 1 0 0 1 430 724 Tm (4,237) Tj 1 0 0 1 500 724 Tm (120) Tj "
        b"1 0 0 1 50 708 Tm (2) Tj 1 0 0 1 85 708 Tm (Approve remuneration) Tj 1 0 0 1 360 708 Tm (432,954) Tj 1 0 0 1 430 708 Tm (3,533) Tj 1 0 0 1 500 708 Tm (95) Tj "
        b"1 0 0 1 50 692 Tm (14) Tj 1 0 0 1 85 692 Tm (To authorise the Directors pursuant to Section 570 of the Companies Act to) Tj "
        b"1 0 0 1 85 680 Tm (allot equity securities up to aggregate nominal amount) Tj 1 0 0 1 360 680 Tm (410,500) Tj 1 0 0 1 430 680 Tm (25,900) Tj 1 0 0 1 500 680 Tm (87) Tj "
        b"1 0 0 1 50 664 Tm (15) Tj 1 0 0 1 85 664 Tm (Re-appoint external auditors) Tj 1 0 0 1 360 664 Tm (435,100) Tj 1 0 0 1 430 664 Tm (1,200) Tj 1 0 0 1 500 664 Tm (44) Tj "
        b"ET"
    )
    lv_res = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
                _font_obj(),
                _stream_obj(long_vote),
            ]
        )
    )
    assert isinstance(lv_res, PdfDocument)
    assert len(lv_res.tables) == 1
    assert any("Section 570" in " ".join(r) for r in lv_res.tables[0].rows)
    assert any(
        "410,500" in r and "25,900" in r and "87" in r for r in lv_res.tables[0].rows
    )

    rep_centered_body = [
        b"1 0 0 1 82 740 Tm (No.) Tj 1 0 0 1 102 740 Tm (Beneficiary) Tj "
        b"1 0 0 1 251 740 Tm (No.) Tj 1 0 0 1 271 740 Tm (Beneficiary) Tj "
        b"1 0 0 1 420 740 Tm (No.) Tj 1 0 0 1 440 740 Tm (Beneficiary) Tj ",
    ]
    for idx in range(8):
        y = 724 - idx * 14
        rep_centered_body.append(
            f"1 0 0 1 64 {y} Tm ({101 + idx}) Tj 1 0 0 1 102 {y} Tm (Holder Alpha {idx}) Tj "
            f"1 0 0 1 233 {y} Tm ({201 + idx}) Tj 1 0 0 1 271 {y} Tm (Holder Beta {idx}) Tj "
            f"1 0 0 1 402 {y} Tm ({301 + idx}) Tj 1 0 0 1 440 {y} Tm (Holder Gamma {idx}) Tj ".encode(
                "ascii"
            )
        )
    for pre_line, footer_line, expected_tok, expected_units in (
        (
            b"1 0 0 1 248 762 Tm (Principal Shareholders) Tj ",
            b"1 0 0 1 235 560 Tm (Annual Report 2025) Tj 1 0 0 1 445 560 Tm (Page 271) Tj ET",
            "Principal Shareholders",
            (),
        ),
        (
            b"1 0 0 1 450 762 Tm ((GBP m)) Tj ",
            b"1 0 0 1 64 560 Tm (270) Tj 1 0 0 1 102 560 Tm (Acme plc) Tj 1 0 0 1 235 560 Tm (Annual Report 2025) Tj ET",
            "(GBP m)",
            ("GBP m",),
        ),
    ):
        stream = b"".join(
            [
                b"BT /F1 8 Tf ",
                pre_line,
                *rep_centered_body,
                footer_line,
            ]
        )
        rc_res = extract_pdf(
            build_pdf(
                [
                    b"<</Type/Catalog/Pages 2 0 R>>",
                    b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                    b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
                    _font_obj(),
                    _stream_obj(stream),
                ]
            )
        )
        assert isinstance(rc_res, PdfDocument)
        assert len(rc_res.tables) == 1
        assert len(rc_res.tables[0].rows) == 27
        assert ("270", "Acme plc") not in rc_res.tables[0].rows
        assert rc_res.tables[0].unit_qualifiers == expected_units
        p_rc = rc_res.plain_reading_order
        assert (
            p_rc.find(expected_tok)
            < p_rc.find("Holder Alpha 0")
            < p_rc.find("Holder Beta 0")
            < p_rc.find("Holder Gamma 7")
            < p_rc.find("Annual Report 2025")
        )

    short_fn_stream = (
        b"BT /F1 8 Tf "
        b"1 0 0 1 57 740 Tm (Director) Tj 1 0 0 1 200 740 Tm (Granted) Tj 1 0 0 1 290 740 Tm (Vested) Tj 1 0 0 1 380 740 Tm (Lapsed) Tj "
        b"1 0 0 1 57 726 Tm (A. Smith) Tj 1 0 0 1 200 726 Tm (209,551) Tj 1 0 0 1 290 726 Tm (148,989) Tj 1 0 0 1 380 726 Tm (31,654) Tj "
        b"1 0 0 1 57 712 Tm (Total) Tj 1 0 0 1 200 712 Tm (684,764) Tj 1 0 0 1 290 712 Tm (372,197) Tj 1 0 0 1 380 712 Tm (181,880) Tj "
        b"1 0 0 1 57 696 Tm (1) Tj 1 0 0 1 70 696 Tm (The share price on the dealing day immediately preceding the grant date.) Tj "
        b"ET"
    )
    sf_res = extract_pdf(
        build_pdf(
            [
                b"<</Type/Catalog/Pages 2 0 R>>",
                b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
                b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
                _font_obj(),
                _stream_obj(short_fn_stream),
            ]
        )
    )
    assert isinstance(sf_res, PdfDocument)
    assert len(sf_res.tables) == 1
    assert len(sf_res.tables[0].rows) == 3
    assert not any("dealing day" in " ".join(r) for r in sf_res.tables[0].rows)
    assert "dealing day immediately preceding" in sf_res.plain_reading_order
