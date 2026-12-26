"""Deterministic synthetic DOCX, XLSX, and PPTX fixtures for fidelity and scale."""

from __future__ import annotations

from collections.abc import Callable

from tests.evaluation.fixtures._containers import build_zip_bytes, cached_fixture

_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_OFFICE_DOC_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

_SS_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"

_P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
_A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
_C_NS = "http://schemas.openxmlformats.org/drawingml/2006/chart"
_A16_NS = "http://schemas.microsoft.com/office/drawing/2014/main"

_TINY_1PX_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
    "890000000d49444154789c6360606060000000050001a5f645400000000049454e44ae426082"
)


def _root_rels(target: str) -> bytes:
    xml = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rId1" Type="{_OFFICE_DOC_REL}/officeDocument" Target="{target}"/>'
        f"</Relationships>"
    )
    return xml.encode("utf-8")


def _wrap_xlsx(
    workbook_xml: str,
    workbook_rels: str,
    sheets: list[tuple[str, str]],
    *,
    extra_entries: list[tuple[str, bytes]] | None = None,
    extra_overrides: str = "",
) -> bytes:
    sheet_cts = "".join(
        f'<Override PartName="/xl/{name}" '
        f'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        for name, _ in sheets
    )
    ct = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<Types xmlns="{_CT_NS}">'
        f'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        f'<Default Extension="xml" ContentType="application/xml"/>'
        f'<Override PartName="/xl/workbook.xml" '
        f'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        f"{sheet_cts}{extra_overrides}</Types>"
    )
    entries: list[tuple[str, bytes]] = [
        ("[Content_Types].xml", ct.encode("utf-8")),
        ("_rels/.rels", _root_rels("xl/workbook.xml")),
        ("xl/workbook.xml", workbook_xml.encode("utf-8")),
        ("xl/_rels/workbook.xml.rels", workbook_rels.encode("utf-8")),
        *[(f"xl/{name}", xml.encode("utf-8")) for name, xml in sheets],
    ]
    if extra_entries:
        entries.extend(extra_entries)
    deduped = list(dict(entries).items())
    return build_zip_bytes(deduped)


def _xlsx_swapped_book(*, swapped: bool) -> bytes:
    # Alpha: formula =10/200 (cached 0.05, fmt 0%) vs Beta: literal 0.05 (fmt "£"0.00)
    a_style, b_style = ("1", "2") if not swapped else ("2", "1")
    a_cell = (
        f'<c r="A1" s="{a_style}"><f>10/200</f><v>0.05</v></c>'
        if not swapped
        else f'<c r="A1" s="{a_style}"><v>0.05</v></c>'
    )
    b_cell = (
        f'<c r="A1" s="{b_style}"><v>0.05</v></c>'
        if not swapped
        else f'<c r="A1" s="{b_style}"><f>10/200</f><v>0.05</v></c>'
    )
    styles = (
        f'<?xml version="1.0"?><styleSheet xmlns="{_SS_NS}">'
        f'<numFmts count="2"><numFmt numFmtId="164" formatCode="0%"/><numFmt numFmtId="165" formatCode="&quot;£&quot;0.00"/></numFmts>'
        f'<fonts count="1"><font/></fonts>'
        f'<fills count="1"><fill><patternFill patternType="none"/></fill></fills>'
        f'<borders count="1"><border/></borders>'
        f'<cellXfs count="3"><xf numFmtId="0"/><xf numFmtId="164"/><xf numFmtId="165"/></cellXfs>'
        f"</styleSheet>"
    )
    sheet1 = (
        f'<?xml version="1.0"?><worksheet xmlns="{_SS_NS}"><sheetData>'
        f'<row r="1">{a_cell}'
        f'<c r="B1" t="inlineStr"><is><t>00123</t></is></c>'
        f'<c r="C1"><v>123</v></c></row>'
        f'<row r="2"><c r="A2" t="inlineStr"><is><t>Not Applicable</t></is></c></row>'
        f"</sheetData></worksheet>"
    )
    sheet2 = (
        f'<?xml version="1.0"?><worksheet xmlns="{_SS_NS}"><sheetData>'
        f'<row r="1">{b_cell}</row>'
        f"</sheetData></worksheet>"
    )
    wb = (
        f'<?xml version="1.0"?><workbook xmlns="{_SS_NS}" xmlns:r="{_R_NS}"><sheets>'
        f'<sheet name="Alpha" sheetId="1" r:id="rId1"/>'
        f'<sheet name="Beta" sheetId="2" r:id="rId2"/>'
        f"</sheets></workbook>"
    )
    rels = (
        f'<?xml version="1.0"?><Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rId1" Type="{_OFFICE_DOC_REL}/worksheet" Target="worksheets/sheet1.xml"/>'
        f'<Relationship Id="rId2" Type="{_OFFICE_DOC_REL}/worksheet" Target="worksheets/sheet2.xml"/>'
        f'<Relationship Id="rId3" Type="{_OFFICE_DOC_REL}/styles" Target="styles.xml"/>'
        f"</Relationships>"
    )
    return _wrap_xlsx(
        wb,
        rels,
        [("worksheets/sheet1.xml", sheet1), ("worksheets/sheet2.xml", sheet2)],
        extra_entries=[("xl/styles.xml", styles.encode("utf-8"))],
        extra_overrides=(
            '<Override PartName="/xl/styles.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        ),
    )


def xlsx_swapped_book_a() -> bytes:
    """XLSX book A pairing formula 10/200 (0%) on Alpha with literal £0.05 on Beta."""
    return _xlsx_swapped_book(swapped=False)


def xlsx_swapped_book_b() -> bytes:
    """XLSX book B swapping Alpha and Beta values while keeping identical floats."""
    return _xlsx_swapped_book(swapped=True)


def _xlsx_date_fixture(*, epoch_1904: bool) -> bytes:
    styles = (
        f'<?xml version="1.0"?><styleSheet xmlns="{_SS_NS}">'
        f'<numFmts count="1"><numFmt numFmtId="164" formatCode="d\\ mmmm\\ yyyy"/></numFmts>'
        f'<fonts count="1"><font/></fonts>'
        f'<fills count="1"><fill><patternFill patternType="none"/></fill></fills>'
        f'<borders count="1"><border/></borders>'
        f'<cellXfs count="2"><xf numFmtId="0"/><xf numFmtId="164"/></cellXfs></styleSheet>'
    )
    wb_pr = '<workbookPr date1904="1"/>' if epoch_1904 else '<workbookPr date1904="0"/>'
    wb = (
        f'<?xml version="1.0"?><workbook xmlns="{_SS_NS}" xmlns:r="{_R_NS}">{wb_pr}'
        f'<sheets><sheet name="Dates" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    sheet = (
        f'<?xml version="1.0"?><worksheet xmlns="{_SS_NS}"><sheetData>'
        f'<row r="1"><c r="A1" s="1"><v>59</v></c><c r="B1" s="1"><v>60</v></c></row>'
        f'<row r="2"><c r="A2" s="1"><f>60+0.5</f><v>60.5</v></c><c r="B2" s="1"><v>45658</v></c></row>'
        f"</sheetData></worksheet>"
    )
    rels = (
        f'<?xml version="1.0"?><Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rId1" Type="{_OFFICE_DOC_REL}/worksheet" Target="worksheets/sheet1.xml"/>'
        f'<Relationship Id="rId2" Type="{_OFFICE_DOC_REL}/styles" Target="styles.xml"/>'
        f"</Relationships>"
    )
    return _wrap_xlsx(
        wb,
        rels,
        [("worksheets/sheet1.xml", sheet)],
        extra_entries=[("xl/styles.xml", styles.encode("utf-8"))],
        extra_overrides=(
            '<Override PartName="/xl/styles.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        ),
    )


def xlsx_date_epochs() -> bytes:
    """1900-epoch workbook containing serials 59, 60 (fictitious leap day), 60.5, and 45658."""
    return _xlsx_date_fixture(epoch_1904=False)


def xlsx_date_epoch_1904() -> bytes:
    """1904-epoch workbook where serial 60 maps to 1 March 1904."""
    return _xlsx_date_fixture(epoch_1904=True)


def xlsx_visibility_and_comments() -> bytes:
    """Workbook mixing visible, hidden, and veryHidden sheets plus legacy cell comments."""
    wb = (
        f'<?xml version="1.0"?><workbook xmlns="{_SS_NS}" xmlns:r="{_R_NS}"><sheets>'
        f'<sheet name="Summary" sheetId="1" state="visible" r:id="rId1"/>'
        f'<sheet name="Rate" sheetId="2" state="hidden" r:id="rId2"/>'
        f'<sheet name="InternalCalc" sheetId="3" state="veryHidden" r:id="rId3"/>'
        f"</sheets></workbook>"
    )
    rels = (
        f'<?xml version="1.0"?><Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rId1" Type="{_OFFICE_DOC_REL}/worksheet" Target="worksheets/sheet1.xml"/>'
        f'<Relationship Id="rId2" Type="{_OFFICE_DOC_REL}/worksheet" Target="worksheets/sheet2.xml"/>'
        f'<Relationship Id="rId3" Type="{_OFFICE_DOC_REL}/worksheet" Target="worksheets/sheet3.xml"/>'
        f"</Relationships>"
    )
    s1 = f'<?xml version="1.0"?><worksheet xmlns="{_SS_NS}"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>PublicMetric</t></is></c></row><row r="2"><c r="B2"><v>42.5</v></c></row></sheetData></worksheet>'
    s2 = f'<?xml version="1.0"?><worksheet xmlns="{_SS_NS}"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>HiddenRateValue</t></is></c></row></sheetData></worksheet>'
    s3 = f'<?xml version="1.0"?><worksheet xmlns="{_SS_NS}"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>VeryHiddenSecretValue</t></is></c></row></sheetData></worksheet>'
    s1_rels = (
        f'<?xml version="1.0"?><Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rId1" Type="{_OFFICE_DOC_REL}/comments" Target="../comments1.xml"/>'
        f"</Relationships>"
    )
    comments = (
        f'<?xml version="1.0"?><comments xmlns="{_SS_NS}">'
        f"<authors><author>Analyst</author></authors>"
        f'<commentList><comment ref="B2" authorId="0"><text><t>Provisional audited estimate</t></text></comment></commentList>'
        f"</comments>"
    )
    return _wrap_xlsx(
        wb,
        rels,
        [
            ("worksheets/sheet1.xml", s1),
            ("worksheets/sheet2.xml", s2),
            ("worksheets/sheet3.xml", s3),
        ],
        extra_entries=[
            ("xl/worksheets/_rels/sheet1.xml.rels", s1_rels.encode("utf-8")),
            ("xl/comments1.xml", comments.encode("utf-8")),
        ],
        extra_overrides=(
            '<Override PartName="/xl/comments1.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.comments+xml"/>'
        ),
    )


def xlsx_inflated_dimension_and_labels() -> bytes:
    """Workbook declaring XFD1048576 inflated dimension alongside sensitivity LabelInfo."""
    wb = (
        f'<?xml version="1.0"?><workbook xmlns="{_SS_NS}" xmlns:r="{_R_NS}"><sheets>'
        f'<sheet name="Instrument" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    rels = (
        f'<?xml version="1.0"?><Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rId1" Type="{_OFFICE_DOC_REL}/worksheet" Target="worksheets/sheet1.xml"/>'
        f"</Relationships>"
    )
    sheet = (
        f'<?xml version="1.0"?><worksheet xmlns="{_SS_NS}">'
        f'<dimension ref="A1:XFD1048576"/>'
        f'<sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>ISIN</t></is></c>'
        f'<c r="B1" t="inlineStr"><is><t>GB00BMH19X50</t></is></c></row></sheetData></worksheet>'
    )
    label_xml = b'<?xml version="1.0"?><clbl:labelList xmlns:clbl="http://schemas.microsoft.com/office/2020/mipLabelMetadata"><clbl:label id="CONFIDENTIAL" enabled="1" name="Confidential"/></clbl:labelList>'
    root_rels_with_label = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rId1" Type="{_OFFICE_DOC_REL}/officeDocument" Target="xl/workbook.xml"/>'
        f'<Relationship Id="rIdLbl" Type="http://schemas.microsoft.com/office/2020/mipLabelMetadata" Target="docMetadata/LabelInfo.xml"/>'
        f"</Relationships>"
    )
    return _wrap_xlsx(
        wb,
        rels,
        [("worksheets/sheet1.xml", sheet)],
        extra_entries=[
            ("_rels/.rels", root_rels_with_label.encode("utf-8")),
            ("docMetadata/LabelInfo.xml", label_xml),
        ],
    )


def xlsx_xxe_doctype() -> bytes:
    """Workbook carrying a forbidden DOCTYPE inside xl/workbook.xml."""
    wb = '<?xml version="1.0"?><!DOCTYPE workbook [<!ENTITY e "x">]><workbook/>'
    rels = f'<?xml version="1.0"?><Relationships xmlns="{_REL_NS}"/>'
    return _wrap_xlsx(
        wb,
        rels,
        [
            (
                "worksheets/sheet1.xml",
                f'<?xml version="1.0"?><worksheet xmlns="{_SS_NS}"/>',
            )
        ],
    )


@cached_fixture
def xlsx_scale_5000_rows() -> bytes:
    """Deterministic 5,000-row x 10-column (50,000 cells) workbook for scale tests."""
    wb = (
        f'<?xml version="1.0"?><workbook xmlns="{_SS_NS}" xmlns:r="{_R_NS}"><sheets>'
        f'<sheet name="Instruments" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    rels = (
        f'<?xml version="1.0"?><Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rId1" Type="{_OFFICE_DOC_REL}/worksheet" Target="worksheets/sheet1.xml"/>'
        f"</Relationships>"
    )
    row_xml = [
        f'<row r="{r}">'
        f'<c r="A{r}"><v>{r * 10}</v></c><c r="B{r}"><v>{r * 10 + 1}</v></c>'
        f'<c r="C{r}"><v>{r * 10 + 2}</v></c><c r="D{r}"><v>{r * 10 + 3}</v></c>'
        f'<c r="E{r}"><v>{r * 10 + 4}</v></c><c r="F{r}"><v>{r * 10 + 5}</v></c>'
        f'<c r="G{r}"><v>{r * 10 + 6}</v></c><c r="H{r}"><v>{r * 10 + 7}</v></c>'
        f'<c r="I{r}"><v>{r * 10 + 8}</v></c><c r="J{r}"><v>{r * 10 + 9}</v></c>'
        f"</row>"
        for r in range(1, 5001)
    ]
    sheet = f'<?xml version="1.0"?><worksheet xmlns="{_SS_NS}"><sheetData>{"".join(row_xml)}</sheetData></worksheet>'
    return _wrap_xlsx(wb, rels, [("worksheets/sheet1.xml", sheet)])


def _wrap_docx(
    document_xml: str,
    doc_rels: str,
    *,
    extra_entries: list[tuple[str, bytes]] | None = None,
    extra_overrides: str = "",
) -> bytes:
    ct = (
        f'<?xml version="1.0" encoding="UTF-8"?><Types xmlns="{_CT_NS}">'
        f'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        f'<Default Extension="xml" ContentType="application/xml"/>'
        f'<Default Extension="xlsx" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"/>'
        f'<Override PartName="/word/document.xml" '
        f'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        f"{extra_overrides}</Types>"
    )
    entries: list[tuple[str, bytes]] = [
        ("[Content_Types].xml", ct.encode("utf-8")),
        ("_rels/.rels", _root_rels("word/document.xml")),
        ("word/document.xml", document_xml.encode("utf-8")),
        ("word/_rels/document.xml.rels", doc_rels.encode("utf-8")),
    ]
    if extra_entries:
        entries.extend(extra_entries)
    deduped = list(dict(entries).items())
    return build_zip_bytes(deduped)


def docx_two_sections_inverted_headers() -> bytes:
    """Multi-section DOCX inverting header2/header1 numbering with nested cell table."""
    doc = (
        f'<?xml version="1.0"?><w:document xmlns:w="{_W_NS}" xmlns:r="{_R_NS}"><w:body>'
        f"<w:tbl><w:tr><w:tc><w:p><w:r><w:t>250</w:t></w:r></w:p>"
        f"<w:tbl><w:tr><w:tc><w:p><w:r><w:t>NestedCellPence</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
        f"</w:tc></w:tr></w:tbl>"
        f"<w:p><w:pPr><w:sectPr>"
        f'<w:headerReference w:type="default" r:id="rIdHdr2"/>'
        f'<w:footerReference w:type="default" r:id="rIdFtr2"/>'
        f"</w:sectPr></w:pPr><w:r><w:t>Section One End</w:t></w:r></w:p>"
        f"<w:tbl><w:tr><w:tc><w:p><w:r><w:t>250</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
        f'<w:sectPr><w:headerReference w:type="default" r:id="rIdHdr1"/>'
        f'<w:footerReference w:type="default" r:id="rIdFtr1"/></w:sectPr>'
        f"</w:body></w:document>"
    )
    rels = (
        f'<?xml version="1.0"?><Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rIdHdr1" Type="{_OFFICE_DOC_REL}/header" Target="header1.xml"/>'
        f'<Relationship Id="rIdHdr2" Type="{_OFFICE_DOC_REL}/header" Target="header2.xml"/>'
        f'<Relationship Id="rIdFtr1" Type="{_OFFICE_DOC_REL}/footer" Target="footer1.xml"/>'
        f'<Relationship Id="rIdFtr2" Type="{_OFFICE_DOC_REL}/footer" Target="footer2.xml"/>'
        f"</Relationships>"
    )
    hdr1 = f'<?xml version="1.0"?><w:hdr xmlns:w="{_W_NS}"><w:p><w:r><w:t>Amounts in pounds</w:t></w:r></w:p></w:hdr>'
    hdr2 = f'<?xml version="1.0"?><w:hdr xmlns:w="{_W_NS}"><w:p><w:r><w:t>Amounts in pence</w:t></w:r></w:p></w:hdr>'
    ftr1 = f'<?xml version="1.0"?><w:ftr xmlns:w="{_W_NS}"><w:p><w:r><w:t>Audited figures</w:t></w:r></w:p></w:ftr>'
    ftr2 = f'<?xml version="1.0"?><w:ftr xmlns:w="{_W_NS}"><w:p><w:r><w:t>Provisional figures</w:t></w:r></w:p></w:ftr>'
    overrides = (
        '<Override PartName="/word/header1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>'
        '<Override PartName="/word/header2.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.header+xml"/>'
        '<Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>'
        '<Override PartName="/word/footer2.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footer+xml"/>'
    )
    return _wrap_docx(
        doc,
        rels,
        extra_entries=[
            ("word/header1.xml", hdr1.encode("utf-8")),
            ("word/header2.xml", hdr2.encode("utf-8")),
            ("word/footer1.xml", ftr1.encode("utf-8")),
            ("word/footer2.xml", ftr2.encode("utf-8")),
        ],
        extra_overrides=overrides,
    )


def docx_tracked_revisions() -> bytes:
    """DOCX carrying w:ins and w:del tracked changes for clean view suppression."""
    doc = (
        f'<?xml version="1.0"?><w:document xmlns:w="{_W_NS}"><w:body>'
        f"<w:p><w:r><w:t>Rate clause: </w:t></w:r>"
        f'<w:del w:id="1" w:author="Ed"><w:r><w:delText>Original coupon 4.00%</w:delText></w:r></w:del>'
        f'<w:ins w:id="2" w:author="Ed"><w:r><w:t>Amended coupon 5.25%</w:t></w:r></w:ins>'
        f"</w:p></w:body></w:document>"
    )
    return _wrap_docx(doc, f'<?xml version="1.0"?><Relationships xmlns="{_REL_NS}"/>')


def docx_alternate_content_and_separators() -> bytes:
    """DOCX mixing mc:AlternateContent Choice/Fallback with separator-only footnotes."""
    doc = (
        f'<?xml version="1.0"?><w:document xmlns:w="{_W_NS}" xmlns:mc="{_MC_NS}"><w:body>'
        f'<mc:AlternateContent><mc:Choice Requires="wps">'
        f"<w:p><w:r><w:t>Call Notice Box</w:t></w:r></w:p></mc:Choice>"
        f"<mc:Fallback><w:p><w:r><w:t>Call Notice Box</w:t></w:r></w:p></mc:Fallback>"
        f"</mc:AlternateContent></w:body></w:document>"
    )
    rels = (
        f'<?xml version="1.0"?><Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rId1" Type="{_OFFICE_DOC_REL}/footnotes" Target="footnotes.xml"/>'
        f"</Relationships>"
    )
    footnotes = (
        f'<?xml version="1.0"?><w:footnotes xmlns:w="{_W_NS}">'
        f'<w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:t>SeparatorBoilerplateMustDrop</w:t></w:r></w:p></w:footnote>'
        f'<w:footnote w:type="continuationSeparator" w:id="0"><w:p><w:r><w:t>ContinuationSeparatorMustDrop</w:t></w:r></w:p></w:footnote>'
        f"</w:footnotes>"
    )
    return _wrap_docx(
        doc,
        rels,
        extra_entries=[("word/footnotes.xml", footnotes.encode("utf-8"))],
        extra_overrides=(
            '<Override PartName="/word/footnotes.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml"/>'
        ),
    )


def docx_embedded_xlsx() -> bytes:
    """DOCX hosting an embedded schedule.xlsx under word/embeddings/."""
    doc = f'<?xml version="1.0"?><w:document xmlns:w="{_W_NS}"><w:body><w:p><w:r><w:t>Host DOCX referencing schedule workbook.</w:t></w:r></w:p></w:body></w:document>'
    rels = (
        f'<?xml version="1.0"?><Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rId1" Type="{_OFFICE_DOC_REL}/package" Target="embeddings/schedule.xlsx"/>'
        f"</Relationships>"
    )
    return _wrap_docx(
        doc,
        rels,
        extra_entries=[("word/embeddings/schedule.xlsx", xlsx_swapped_book_a())],
    )


def docx_xxe_doctype() -> bytes:
    """DOCX whose word/document.xml declares a forbidden DOCTYPE entity."""
    doc = '<?xml version="1.0"?><!DOCTYPE document [<!ENTITY xxe "leak">]><w:document/>'
    return _wrap_docx(doc, f'<?xml version="1.0"?><Relationships xmlns="{_REL_NS}"/>')


@cached_fixture
def docx_zip_bomb_17mib() -> bytes:
    """DOCX containing a 17 MiB padding XML member exceeding the 16 MiB OOXML member cap."""
    doc = f'<?xml version="1.0"?><w:document xmlns:w="{_W_NS}"><w:body><w:p><w:r><w:t>OK</w:t></w:r></w:p></w:body></w:document>'
    rels = f'<?xml version="1.0"?><Relationships xmlns="{_REL_NS}"/>'
    bomb_xml = b"<padding>" + (b" " * (17 * 1024 * 1024)) + b"</padding>"
    return _wrap_docx(doc, rels, extra_entries=[("word/media/padding.xml", bomb_xml)])


def _wrap_pptx(
    pres_xml: str,
    pres_rels: str,
    extra_entries: list[tuple[str, bytes]],
    extra_overrides: str,
    *,
    app_xml: str = '<?xml version="1.0"?><Properties><Slides>1</Slides></Properties>',
) -> bytes:
    ct = (
        f'<?xml version="1.0" encoding="UTF-8"?><Types xmlns="{_CT_NS}">'
        f'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        f'<Default Extension="xml" ContentType="application/xml"/>'
        f'<Default Extension="png" ContentType="image/png"/>'
        f'<Default Extension="svg" ContentType="image/svg+xml"/>'
        f'<Default Extension="xlsx" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"/>'
        f'<Override PartName="/ppt/presentation.xml" '
        f'ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>'
        f'<Override PartName="/docProps/app.xml" '
        f'ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>'
        f"{extra_overrides}</Types>"
    )
    entries: list[tuple[str, bytes]] = [
        ("[Content_Types].xml", ct.encode("utf-8")),
        ("_rels/.rels", _root_rels("ppt/presentation.xml")),
        ("docProps/app.xml", app_xml.encode("utf-8")),
        ("ppt/presentation.xml", pres_xml.encode("utf-8")),
        ("ppt/_rels/presentation.xml.rels", pres_rels.encode("utf-8")),
        *extra_entries,
    ]
    return build_zip_bytes(entries)


def pptx_slides_hidden_labels_stale_meta() -> bytes:
    """Rich PPTX with visible/hidden slides, display label '9', grpSp, uFill, cxnSp, svgBlip, notes, stale app.xml."""
    pres = (
        f'<?xml version="1.0"?><p:presentation xmlns:p="{_P_NS}" xmlns:r="{_R_NS}" xmlns:p14="http://schemas.microsoft.com/office/powerpoint/2010/main">'
        f'<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rIdM1"/></p:sldMasterIdLst>'
        f'<p:sldIdLst><p:sldId id="256" r:id="rIdS1"/><p:sldId id="257" r:id="rIdS2"/></p:sldIdLst>'
        f'<p:extLst><p:ext><p14:sectionLst><p14:section name="S1"><p14:sldIdLst><p14:sldId id="9999"/></p14:sldIdLst></p14:section></p14:sectionLst></p:ext></p:extLst>'
        f"</p:presentation>"
    )
    pres_rels = (
        f'<?xml version="1.0"?><Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rIdM1" Type="{_OFFICE_DOC_REL}/slideMaster" Target="slideMasters/slideMaster1.xml"/>'
        f'<Relationship Id="rIdS1" Type="{_OFFICE_DOC_REL}/slide" Target="slides/slide1.xml"/>'
        f'<Relationship Id="rIdS2" Type="{_OFFICE_DOC_REL}/slide" Target="slides/slide2.xml"/>'
        f"</Relationships>"
    )
    slide1 = (
        f'<?xml version="1.0"?><p:sld xmlns:p="{_P_NS}" xmlns:a="{_A_NS}" xmlns:r="{_R_NS}" xmlns:a16="{_A16_NS}">'
        f'<p:cSld><p:spTree><p:grpSp><p:sp><p:txBody><a:p><a:r><a:rPr><a:uFill><a:solidFill><a:srgbClr val="FF0000"/></a:solidFill></a:uFill></a:rPr>'
        f"<a:t>Grouped Key Finding</a:t></a:r></a:p></p:txBody></p:sp></p:grpSp>"
        f"<p:cxnSp><p:spPr/></p:cxnSp>"
        f'<p:pic><p:blipFill><a:blip r:embed="rIdPng"><a:extLst><a:ext uri="{{96DAC541-7B7A-43D3-8B79-37D633B846F1}}"><a16:svgBlip r:embed="rIdSvg"/></a:ext></a:extLst></a:blip></p:blipFill></p:pic>'
        f"</p:spTree></p:cSld></p:sld>"
    )
    slide2 = (
        f'<?xml version="1.0"?><p:sld show="0" xmlns:p="{_P_NS}" xmlns:a="{_A_NS}">'
        f"<p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>9 Hidden Appendix Slide</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>"
    )
    s1_rels = (
        f'<?xml version="1.0"?><Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rIdNote1" Type="{_OFFICE_DOC_REL}/notesSlide" Target="../notesSlides/notesSlide1.xml"/>'
        f'<Relationship Id="rIdPng" Type="{_OFFICE_DOC_REL}/image" Target="../media/icon1.png"/>'
        f'<Relationship Id="rIdSvg" Type="{_OFFICE_DOC_REL}/image" Target="../media/icon1.svg"/>'
        f"</Relationships>"
    )
    notes1 = f'<?xml version="1.0"?><p:notes xmlns:p="{_P_NS}" xmlns:a="{_A_NS}"><p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>Speaker note context</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:notes>'
    master1 = f'<?xml version="1.0"?><p:sldMaster xmlns:p="{_P_NS}" xmlns:a="{_A_NS}"><p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>Master Confidential Chrome</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sldMaster>'
    extra = [
        ("ppt/slideMasters/slideMaster1.xml", master1.encode("utf-8")),
        ("ppt/slides/slide1.xml", slide1.encode("utf-8")),
        ("ppt/slides/_rels/slide1.xml.rels", s1_rels.encode("utf-8")),
        ("ppt/slides/slide2.xml", slide2.encode("utf-8")),
        ("ppt/notesSlides/notesSlide1.xml", notes1.encode("utf-8")),
        ("ppt/media/icon1.png", _TINY_1PX_PNG),
        (
            "ppt/media/icon1.svg",
            b'<svg xmlns="http://www.w3.org/2000/svg"><circle r="1"/></svg>',
        ),
    ]
    overrides = (
        '<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>'
        '<Override PartName="/ppt/slides/slide1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
        '<Override PartName="/ppt/slides/slide2.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
        '<Override PartName="/ppt/notesSlides/notesSlide1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"/>'
    )
    return _wrap_pptx(
        pres,
        pres_rels,
        extra,
        overrides,
        app_xml='<?xml version="1.0"?><Properties><Slides>14</Slides></Properties>',
    )


def pptx_zero_slide_master() -> bytes:
    """Zero-slide PPTX master template carrying layout boilerplate only."""
    pres = (
        f'<?xml version="1.0"?><p:presentation xmlns:p="{_P_NS}" xmlns:r="{_R_NS}">'
        f'<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rIdM1"/></p:sldMasterIdLst>'
        f"</p:presentation>"
    )
    pres_rels = (
        f'<?xml version="1.0"?><Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rIdM1" Type="{_OFFICE_DOC_REL}/slideMaster" Target="slideMasters/slideMaster1.xml"/>'
        f"</Relationships>"
    )
    master1 = f'<?xml version="1.0"?><p:sldMaster xmlns:p="{_P_NS}" xmlns:a="{_A_NS}"><p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>EBRD Master Layout Header</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sldMaster>'
    return _wrap_pptx(
        pres,
        pres_rels,
        [("ppt/slideMasters/slideMaster1.xml", master1.encode("utf-8"))],
        '<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>',
        app_xml='<?xml version="1.0"?><Properties><Slides>0</Slides></Properties>',
    )


def pptx_chart_and_smartart() -> bytes:
    """PPTX holding a native chart backed by embeddings/chart1.xlsx plus SmartArt XML."""
    pres = (
        f'<?xml version="1.0"?><p:presentation xmlns:p="{_P_NS}" xmlns:r="{_R_NS}">'
        f'<p:sldIdLst><p:sldId id="256" r:id="rIdS1"/></p:sldIdLst></p:presentation>'
    )
    pres_rels = (
        f'<?xml version="1.0"?><Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rIdS1" Type="{_OFFICE_DOC_REL}/slide" Target="slides/slide1.xml"/>'
        f"</Relationships>"
    )
    slide1 = f'<?xml version="1.0"?><p:sld xmlns:p="{_P_NS}" xmlns:a="{_A_NS}"><p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>Revenue Chart Slide</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>'
    s1_rels = (
        f'<?xml version="1.0"?><Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rIdC1" Type="{_OFFICE_DOC_REL}/chart" Target="../charts/chart1.xml"/>'
        f'<Relationship Id="rIdD1" Type="{_OFFICE_DOC_REL}/diagramData" Target="../diagrams/data1.xml"/>'
        f"</Relationships>"
    )
    chart1 = (
        f'<?xml version="1.0"?><c:chartSpace xmlns:c="{_C_NS}" xmlns:r="{_R_NS}"><c:chart><c:plotArea><c:barChart>'
        f'<c:ser><c:cat><c:strRef><c:strCache><c:pt idx="0"><c:v>2025</c:v></c:pt></c:strCache></c:strRef></c:cat>'
        f'<c:val><c:numRef><c:numCache><c:pt idx="0"><c:v>125.5</c:v></c:pt></c:numCache></c:numRef></c:val>'
        f"</c:ser></c:barChart></c:plotArea></c:chart>"
        f'<c:externalData r:id="rIdXlsx"/></c:chartSpace>'
    )
    chart1_rels = (
        f'<?xml version="1.0"?><Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rIdXlsx" Type="{_OFFICE_DOC_REL}/package" Target="../embeddings/chart1.xlsx"/>'
        f"</Relationships>"
    )
    diagram_xml = b'<?xml version="1.0"?><dgm:dataModel xmlns:dgm="http://schemas.openxmlformats.org/drawingml/2006/diagram"><dgm:ptLst><dgm:pt modelId="1"><dgm:t>Step A</dgm:t></dgm:pt></dgm:ptLst></dgm:dataModel>'
    extra = [
        ("ppt/slides/slide1.xml", slide1.encode("utf-8")),
        ("ppt/slides/_rels/slide1.xml.rels", s1_rels.encode("utf-8")),
        ("ppt/charts/chart1.xml", chart1.encode("utf-8")),
        ("ppt/charts/_rels/chart1.xml.rels", chart1_rels.encode("utf-8")),
        ("ppt/embeddings/chart1.xlsx", xlsx_swapped_book_a()),
        ("ppt/diagrams/data1.xml", diagram_xml),
    ]
    overrides = (
        '<Override PartName="/ppt/slides/slide1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
        '<Override PartName="/ppt/charts/chart1.xml" ContentType="application/vnd.openxmlformats-officedocument.drawingml.chart+xml"/>'
        '<Override PartName="/ppt/diagrams/data1.xml" ContentType="application/vnd.openxmlformats-officedocument.drawingml.diagramData+xml"/>'
    )
    return _wrap_pptx(pres, pres_rels, extra, overrides)


def xlsx_issb_esg_databook() -> bytes:
    """Structured ISSB IFRS S2 GHG inventory & targets workbook with hidden audit sheet."""
    styles = (
        f'<?xml version="1.0"?><styleSheet xmlns="{_SS_NS}">'
        f'<numFmts count="2"><numFmt numFmtId="164" formatCode="0.0%"/><numFmt numFmtId="165" formatCode="0%"/></numFmts>'
        f'<fonts count="1"><font/></fonts>'
        f'<fills count="1"><fill><patternFill patternType="none"/></fill></fills>'
        f'<borders count="1"><border/></borders>'
        f'<cellXfs count="3"><xf numFmtId="0"/><xf numFmtId="164"/><xf numFmtId="165"/></cellXfs>'
        f"</styleSheet>"
    )
    wb = (
        f'<?xml version="1.0"?><workbook xmlns="{_SS_NS}" xmlns:r="{_R_NS}"><sheets>'
        f'<sheet name="GHG_Inventory" sheetId="1" r:id="rId1"/>'
        f'<sheet name="Transition_Targets" sheetId="2" r:id="rId2"/>'
        f'<sheet name="Restatement_Audit" sheetId="3" state="hidden" r:id="rId3"/>'
        f"</sheets></workbook>"
    )
    rels = (
        f'<?xml version="1.0"?><Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rId1" Type="{_OFFICE_DOC_REL}/worksheet" Target="worksheets/sheet1.xml"/>'
        f'<Relationship Id="rId2" Type="{_OFFICE_DOC_REL}/worksheet" Target="worksheets/sheet2.xml"/>'
        f'<Relationship Id="rId3" Type="{_OFFICE_DOC_REL}/worksheet" Target="worksheets/sheet3.xml"/>'
        f'<Relationship Id="rId4" Type="{_OFFICE_DOC_REL}/styles" Target="styles.xml"/>'
        f"</Relationships>"
    )
    headers = ("Metric", "ISSB_Ref", "Unit", "FY2025", "FY2024", "YoY_Formula")
    metrics: list[tuple[str, str, str, str, str, str | None]] = [
        (
            "Scope 1 Gross",
            "IFRS S2 29(a)(i)(1)",
            "tCO2e",
            "<v>14250</v>",
            "<v>15800</v>",
            "<f>(D2-E2)/E2</f><v>-0.0981</v>",
        ),
        (
            "Scope 2 Location-Based",
            "IFRS S2 29(a)(i)(2)",
            "tCO2e",
            "<v>38400</v>",
            "<v>42100</v>",
            "<f>(D3-E3)/E3</f><v>-0.0879</v>",
        ),
        (
            "Scope 2 Market-Based",
            "IFRS S2 29(a)(v)",
            "tCO2e",
            "<v>4120</v>",
            "<v>6350</v>",
            "<f>(D4-E4)/E4</f><v>-0.3512</v>",
        ),
        (
            "Scope 3 Cat 15 Financed",
            "IFRS S2 29(a)(vi)(2)",
            "tCO2e",
            "<v>612000</v>",
            "<v>645500</v>",
            "<f>(D5-E5)/E5</f><v>-0.0519</v>",
        ),
        (
            "Internal Carbon Price",
            "IFRS S2 29(e)",
            "USD/tCO2e",
            "<v>95</v>",
            "<v>85</v>",
            "<f>(D6-E6)/E6</f><v>0.1176</v>",
        ),
        (
            "Climate-Linked LTIP Weight",
            "IFRS S2 29(g)",
            "percent",
            '<c r="D7" s="2"><v>0.15</v></c>',
            '<c r="E7" s="2"><v>0.10</v></c>',
            None,
        ),
    ]
    s1_body: list[str] = [
        '<row r="1">'
        + "".join(
            f'<c r="{col}1" t="inlineStr"><is><t>{hdr}</t></is></c>'
            for col, hdr in zip(("A", "B", "C", "D", "E", "F"), headers, strict=True)
        )
        + "</row>"
    ]
    for idx, (metric, ref, unit, fy25, fy24, fml) in enumerate(metrics, start=2):
        d_cell = fy25 if fy25.startswith("<c ") else f'<c r="D{idx}">{fy25}</c>'
        e_cell = fy24 if fy24.startswith("<c ") else f'<c r="E{idx}">{fy24}</c>'
        f_cell = f'<c r="F{idx}" s="1">{fml}</c>' if fml is not None else ""
        s1_body.append(
            f'<row r="{idx}">'
            f'<c r="A{idx}" t="inlineStr"><is><t>{metric}</t></is></c>'
            f'<c r="B{idx}" t="inlineStr"><is><t>{ref}</t></is></c>'
            f'<c r="C{idx}" t="inlineStr"><is><t>{unit}</t></is></c>'
            f"{d_cell}{e_cell}{f_cell}</row>"
        )
    s1 = f'<?xml version="1.0"?><worksheet xmlns="{_SS_NS}"><sheetData>{"".join(s1_body)}</sheetData></worksheet>'
    s2 = (
        f'<?xml version="1.0"?><worksheet xmlns="{_SS_NS}"><sheetData>'
        f'<row r="1"><c r="A1" t="inlineStr"><is><t>TargetMetric</t></is></c><c r="B1" t="inlineStr"><is><t>Value</t></is></c><c r="C1" t="inlineStr"><is><t>Note</t></is></c></row>'
        f'<row r="2"><c r="A2" t="inlineStr"><is><t>Base Year</t></is></c><c r="B2"><v>2019</v></c><c r="C2" t="inlineStr"><is><t>Pre-transition baseline</t></is></c></row>'
        f'<row r="3"><c r="A3" t="inlineStr"><is><t>Target Year</t></is></c><c r="B3"><v>2030</v></c><c r="C3" t="inlineStr"><is><t>Interim gross milestone</t></is></c></row>'
        f'<row r="4"><c r="A4" t="inlineStr"><is><t>Gross Scope 1+2 Reduction</t></is></c><c r="B4" s="2"><v>-0.50</v></c><c r="C4" t="inlineStr"><is><t>Excludes carbon credits</t></is></c></row>'
        f'<row r="5"><c r="A5" t="inlineStr"><is><t>Carbon Credits Retired</t></is></c><c r="B5"><v>0</v></c><c r="C5" t="inlineStr"><is><t>Literal zero offsets retired</t></is></c></row>'
        f"</sheetData></worksheet>"
    )
    s3 = (
        f'<?xml version="1.0"?><worksheet xmlns="{_SS_NS}"><sheetData>'
        f'<row r="1"><c r="A1" t="inlineStr"><is><t>PriorRestatement2024Hidden</t></is></c><c r="B1"><v>699999</v></c></row>'
        f"</sheetData></worksheet>"
    )
    return _wrap_xlsx(
        wb,
        rels,
        [
            ("worksheets/sheet1.xml", s1),
            ("worksheets/sheet2.xml", s2),
            ("worksheets/sheet3.xml", s3),
        ],
        extra_entries=[("xl/styles.xml", styles.encode("utf-8"))],
        extra_overrides=(
            '<Override PartName="/xl/styles.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        ),
    )


def docx_field_codes_lists_endnotes_media() -> bytes:
    """deck-builder regression DOCX: field codes, active/zero numPr lists, moveFrom/moveTo, endnotes, media."""
    doc = (
        f'<?xml version="1.0"?><w:document xmlns:w="{_W_NS}" xmlns:r="{_R_NS}"><w:body>'
        f'<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Executive Brief</w:t></w:r></w:p>'
        f'<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        f'<w:r><w:instrText> TOC \\o "1-3" \\h \\z \\u </w:instrText></w:r>'
        f'<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        f"<w:r><w:t>Section Overview</w:t></w:r>"
        f'<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
        f"<w:p><w:r><w:instrText> PAGEREF _Toc123 \\* MERGEFORMAT </w:instrText></w:r>"
        f'<w:r><w:delInstrText> HYPERLINK "https://stale.invalid" </w:delInstrText></w:r>'
        f"<w:r><w:t>Visible Field Result</w:t></w:r></w:p>"
        f'<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr>'
        f"<w:r><w:t>First active bullet point</w:t></w:r></w:p>"
        f'<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="0"/></w:numPr></w:pPr>'
        f"<w:r><w:t>Unbulleted zero numId paragraph</w:t></w:r></w:p>"
        f'<w:p><w:moveFrom w:id="1"><w:r><w:t>OldMovedAwayClause</w:t></w:r></w:moveFrom>'
        f'<w:moveTo w:id="2"><w:r><w:t>RetainedMovedToClause</w:t></w:r></w:moveTo></w:p>'
        f"</w:body></w:document>"
    )
    endnotes = (
        f'<?xml version="1.0"?><w:endnotes xmlns:w="{_W_NS}">'
        f'<w:endnote w:type="separator" w:id="-1"><w:p><w:r><w:t>endnoteSeparator</w:t></w:r></w:p></w:endnote>'
        f'<w:endnote w:id="1"><w:p><w:r><w:t>Endnote source methodology note.</w:t></w:r></w:p></w:endnote>'
        f"</w:endnotes>"
    )
    rels = (
        f'<?xml version="1.0"?><Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rIdEn" Type="{_OFFICE_DOC_REL}/endnotes" Target="endnotes.xml"/>'
        f"</Relationships>"
    )
    return _wrap_docx(
        doc,
        rels,
        extra_entries=[
            ("word/endnotes.xml", endnotes.encode("utf-8")),
            ("word/media/chart.png", _TINY_1PX_PNG),
        ],
        extra_overrides=(
            '<Override PartName="/word/endnotes.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.endnotes+xml"/>'
        ),
    )


def _excel_col_ref(col_1based: int) -> str:
    chars: list[str] = []
    idx = col_1based
    while idx > 0:
        idx, rem = divmod(idx - 1, 26)
        chars.append(chr(65 + rem))
    return "".join(reversed(chars))


def xlsx_boe_spot_curve_sparse_and_hidden() -> bytes:
    """market-data BoE regression: hidden sheet + sparse rows/cols + 1900 date serial + cached formula."""
    styles = (
        f'<?xml version="1.0"?><styleSheet xmlns="{_SS_NS}">'
        f'<cellXfs count="2"><xf numFmtId="0"/><xf numFmtId="14" applyNumberFormat="1"/></cellXfs>'
        f"</styleSheet>"
    )
    wb = (
        f'<?xml version="1.0"?><workbook xmlns="{_SS_NS}" xmlns:r="{_R_NS}"><sheets>'
        f'<sheet name="1. hidden" sheetId="1" state="hidden" r:id="rId1"/>'
        f'<sheet name="4. spot curve" sheetId="2" r:id="rId2"/>'
        f"</sheets></workbook>"
    )
    rels = (
        f'<?xml version="1.0"?><Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rId1" Type="{_OFFICE_DOC_REL}/worksheet" Target="worksheets/sheet1.xml"/>'
        f'<Relationship Id="rId2" Type="{_OFFICE_DOC_REL}/worksheet" Target="worksheets/sheet2.xml"/>'
        f'<Relationship Id="rId3" Type="{_OFFICE_DOC_REL}/styles" Target="styles.xml"/>'
        f"</Relationships>"
    )
    hidden_sheet = (
        f'<?xml version="1.0"?><worksheet xmlns="{_SS_NS}"><sheetData>'
        f'<row r="1"><c r="A1" t="inlineStr"><is><t>HiddenBoEControlMustDrop</t></is></c></row>'
        f"</sheetData></worksheet>"
    )
    # Row 3 intentionally omitted (sparse), row 8 skips cols B and C.
    spot_sheet = (
        f'<?xml version="1.0"?><worksheet xmlns="{_SS_NS}"><sheetData>'
        f'<row r="1"><c r="A1" t="inlineStr"><is><t>Bank of England Gilt Nominal Spot Curve</t></is></c></row>'
        f'<row r="4"><c r="A4" t="inlineStr"><is><t>Years:</t></is></c>'
        f'<c r="B4"><v>0.5</v></c><c r="C4"><v>1.5</v></c><c r="D4"><v>5.0</v></c>'
        f'<c r="E4"><v>10.0</v></c><c r="F4"><v>20.0</v></c></row>'
        f'<row r="5"><c r="A5" t="inlineStr"><is><t>Date</t></is></c></row>'
        f'<row r="6"><c r="A6" s="1"><v>45659</v></c>'
        f'<c r="B6"><f>1+3.45</f><v>4.45</v></c><c r="C6"><f>1+2</f></c>'
        f'<c r="D6" t="b"><v>1</v></c><c r="E6" t="e"><v>#N/A</v></c>'
        f'<c r="F6" t="inlineStr"><is><t>n/a</t></is></c></row>'
        f'<row r="8"><c r="A8" t="inlineStr"><is><t>03/01/2025</t></is></c>'
        f'<c r="D8"><v>4.20</v></c></row>'
        f"</sheetData></worksheet>"
    )
    return _wrap_xlsx(
        wb,
        rels,
        [
            ("worksheets/sheet1.xml", hidden_sheet),
            ("worksheets/sheet2.xml", spot_sheet),
        ],
        extra_entries=[("xl/styles.xml", styles.encode("utf-8"))],
        extra_overrides=(
            '<Override PartName="/xl/styles.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        ),
    )


@cached_fixture
def xlsx_boe_spot_curve_scale() -> bytes:
    """market-data BoE production-scale benchmark: 390 dates x 80 maturities (31,673 cells)."""
    styles = (
        f'<?xml version="1.0"?><styleSheet xmlns="{_SS_NS}">'
        f'<cellXfs count="2"><xf numFmtId="0"/><xf numFmtId="14" applyNumberFormat="1"/></cellXfs>'
        f"</styleSheet>"
    )
    wb = (
        f'<?xml version="1.0"?><workbook xmlns="{_SS_NS}" xmlns:r="{_R_NS}"><sheets>'
        f'<sheet name="4. spot curve" sheetId="1" r:id="rId1"/>'
        f"</sheets></workbook>"
    )
    rels = (
        f'<?xml version="1.0"?><Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rId1" Type="{_OFFICE_DOC_REL}/worksheet" Target="worksheets/sheet1.xml"/>'
        f'<Relationship Id="rId2" Type="{_OFFICE_DOC_REL}/styles" Target="styles.xml"/>'
        f"</Relationships>"
    )
    col_refs = [_excel_col_ref(i + 2) for i in range(80)]
    mat_cells = ['<c r="A4" t="inlineStr"><is><t>Years:</t></is></c>'] + [
        f'<c r="{col_refs[i]}4"><v>{(i + 1) * 0.5}</v></c>' for i in range(80)
    ]
    rows_xml = [
        '<row r="1"><c r="A1" t="inlineStr"><is><t>Bank of England Gilt Nominal Spot Curve</t></is></c></row>',
        f'<row r="4">{"".join(mat_cells)}</row>',
        '<row r="5"><c r="A5" t="inlineStr"><is><t>Date</t></is></c></row>',
    ]
    for day_idx in range(390):
        rnum = 6 + day_idx
        cells = [f'<c r="A{rnum}" s="1"><v>{45659 + day_idx}</v></c>'] + [
            f'<c r="{col_refs[i]}{rnum}"><v>{4.0 + i * 0.01:.4f}</v></c>'
            for i in range(80)
        ]
        rows_xml.append(f'<row r="{rnum}">{"".join(cells)}</row>')
    sheet = f'<?xml version="1.0"?><worksheet xmlns="{_SS_NS}"><sheetData>{"".join(rows_xml)}</sheetData></worksheet>'
    return _wrap_xlsx(
        wb,
        rels,
        [("worksheets/sheet1.xml", sheet)],
        extra_entries=[("xl/styles.xml", styles.encode("utf-8"))],
        extra_overrides=(
            '<Override PartName="/xl/styles.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        ),
    )


def docx_adversarial_revisions_fallback_and_tables() -> bytes:
    """Adversarial DOCX: *PrChange suppression, empty mc:Choice fallback, cell textbox, and w:ins/w:sdt table wrappers."""
    doc_xml = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<w:document xmlns:w="{_W_NS}" xmlns:r="{_R_NS}" '
        f'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
        f'xmlns:v="urn:schemas-microsoft-com:vml"><w:body>'
        f"<w:p>"
        f'<w:pPr><w:pPrChange w:id="1" w:author="QA"><w:pPr><w:rPr>'
        f"<w:t>SECRET_PPRCHANGE_LEAK</w:t></w:rPr></w:pPr></w:pPrChange></w:pPr>"
        f'<w:r><w:rPr><w:rPrChange w:id="2" w:author="QA"><w:rPr>'
        f"<w:t>SECRET_RPRCHANGE_LEAK</w:t></w:rPr></w:rPrChange></w:rPr>"
        f"<w:t>CANARY_DOCX_HOST</w:t></w:r>"
        f'<mc:AlternateContent><mc:Choice Requires="wps"><w:drawing/></mc:Choice>'
        f"<mc:Fallback><w:pict><v:shape><v:textbox><w:txbxContent>"
        f"<w:p><w:r><w:t>CANARY_MC_FALLBACK</w:t></w:r></w:p>"
        f"</w:txbxContent></v:textbox></v:shape></w:pict></mc:Fallback>"
        f"</mc:AlternateContent></w:p>"
        f"<w:tbl>"
        f"<w:tr><w:tc><w:p><w:r><w:t>CANARY_CELL_BASE</w:t></w:r>"
        f"<w:r><w:pict><v:shape><v:textbox><w:txbxContent>"
        f"<w:p><w:r><w:t>CANARY_CELL_TXBX</w:t></w:r></w:p>"
        f"</w:txbxContent></v:textbox></v:shape></w:pict></w:r></w:p></w:tc>"
        f"<w:sdt><w:sdtContent><w:tc><w:p><w:r><w:t>CANARY_TC_SDT</w:t></w:r></w:p></w:tc>"
        f"</w:sdtContent></w:sdt></w:tr>"
        f'<w:ins w:id="3"><w:tr><w:tc><w:p><w:r><w:t>CANARY_TR_INS</w:t></w:r></w:p></w:tc></w:tr></w:ins>'
        f'<w:del w:id="4"><w:tr><w:tc><w:p><w:r><w:t>SECRET_TR_DEL</w:t></w:r></w:p></w:tc></w:tr></w:del>'
        f"</w:tbl></w:body></w:document>"
    )
    return _wrap_docx(
        doc_xml,
        f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{_REL_NS}"/>',
    )


def xlsx_adversarial_leading_equals_formula() -> bytes:
    """Adversarial XLSX: formula text carrying a leading '=' must render '=B1+1 (31)', never '==B1+1'."""
    wb = (
        f'<?xml version="1.0"?><workbook xmlns="{_SS_NS}" xmlns:r="{_R_NS}"><sheets>'
        f'<sheet name="Formulas" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    rels = (
        f'<?xml version="1.0"?><Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rId1" Type="{_OFFICE_DOC_REL}/worksheet" Target="worksheets/sheet1.xml"/>'
        f"</Relationships>"
    )
    sheet = (
        f'<?xml version="1.0"?><worksheet xmlns="{_SS_NS}"><sheetData>'
        f'<row r="1"><c r="A1"><v>10</v></c><c r="A2"><v>20</v></c>'
        f'<c r="B1"><f>SUM(A1:A2)</f><v>30</v></c>'
        f'<c r="C1"><f>=B1+1</f><v>31</v></c></row>'
        f"</sheetData></worksheet>"
    )
    return _wrap_xlsx(wb, rels, [("worksheets/sheet1.xml", sheet)])


def pptx_adversarial_fallback_and_comments() -> bytes:
    """Adversarial PPTX: empty mc:Choice falling back to mc:Fallback plus slide comments."""
    slide_xml = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<p:sld xmlns:p="{_P_NS}" xmlns:a="{_A_NS}" xmlns:r="{_R_NS}" '
        f'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006">'
        f"<p:cSld><p:spTree>"
        f"<p:sp><p:txBody><a:p><a:r><a:t>CANARY_PPT_HOST</a:t></a:r></a:p></p:txBody></p:sp>"
        f'<mc:AlternateContent><mc:Choice Requires="p14"><p:sp/></mc:Choice>'
        f"<mc:Fallback><p:sp><p:txBody><a:p><a:r><a:t>CANARY_PPT_FALLBACK</a:t></a:r></a:p></p:txBody></p:sp>"
        f"</mc:Fallback></mc:AlternateContent>"
        f"</p:spTree></p:cSld></p:sld>"
    )
    slide_rels = (
        f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rIdC1" Type="{_OFFICE_DOC_REL}/comments" Target="../comments/comment1.xml"/>'
        f"</Relationships>"
    )
    comment_xml = (
        f'<?xml version="1.0" encoding="UTF-8"?><p:cmLst xmlns:p="{_P_NS}">'
        f'<p:cm authorId="0" idx="1"><p:text>CANARY_PPT_COMMENT</p:text></p:cm>'
        f"</p:cmLst>"
    )
    pres = (
        f'<?xml version="1.0" encoding="UTF-8"?><p:presentation xmlns:p="{_P_NS}" xmlns:r="{_R_NS}">'
        f'<p:sldIdLst><p:sldId id="256" r:id="rId1"/></p:sldIdLst></p:presentation>'
    )
    pres_rels = (
        f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rId1" Type="{_OFFICE_DOC_REL}/slide" Target="slides/slide1.xml"/>'
        f"</Relationships>"
    )
    ct = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>'
        '<Override PartName="/ppt/slides/slide1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
        '<Override PartName="/ppt/comments/comment1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.comments+xml"/>'
        "</Types>"
    )
    return build_zip_bytes(
        [
            ("[Content_Types].xml", ct.encode("utf-8")),
            ("_rels/.rels", _root_rels("ppt/presentation.xml")),
            ("ppt/presentation.xml", pres.encode("utf-8")),
            ("ppt/_rels/presentation.xml.rels", pres_rels.encode("utf-8")),
            ("ppt/slides/slide1.xml", slide_xml.encode("utf-8")),
            ("ppt/slides/_rels/slide1.xml.rels", slide_rels.encode("utf-8")),
            ("ppt/comments/comment1.xml", comment_xml.encode("utf-8")),
        ]
    )


def docx_wave_c_numbering_ptab_defs_hf() -> bytes:
    """Wave C regression: styles.xml/numbering.xml counters, H5/H6 clause demotion, ptab, wrapped defs, and HF dedup."""
    ct = (
        b'<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        b'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        b'<Default Extension="xml" ContentType="application/xml"/></Types>'
    )
    rels = (
        f'<?xml version="1.0"?><Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rH1" Type="{_OFFICE_DOC_REL}/header" Target="h1.xml"/>'
        f'<Relationship Id="rH2" Type="{_OFFICE_DOC_REL}/header" Target="h2.xml"/>'
        f'<Relationship Id="rF1" Type="{_OFFICE_DOC_REL}/footer" Target="f1.xml"/>'
        f"</Relationships>"
    ).encode()
    styles = (
        f'<?xml version="1.0"?><w:styles xmlns:w="{_W_NS}">'
        '<w:style w:type="paragraph" w:styleId="Heading1"><w:pPr>'
        '<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr><w:outlineLvl w:val="0"/></w:pPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading5"><w:basedOn w:val="Heading1"/><w:pPr>'
        '<w:numPr><w:ilvl w:val="1"/><w:numId w:val="1"/></w:numPr><w:outlineLvl w:val="4"/></w:pPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading6"><w:pPr>'
        '<w:numPr><w:ilvl w:val="2"/><w:numId w:val="1"/></w:numPr><w:outlineLvl w:val="5"/></w:pPr></w:style>'
        "</w:styles>"
    ).encode()
    numbering = (
        f'<?xml version="1.0"?><w:numbering xmlns:w="{_W_NS}">'
        '<w:abstractNum w:abstractNumId="0">'
        '<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/><w:lvlText w:val="%1."/></w:lvl>'
        '<w:lvl w:ilvl="1"><w:start w:val="1"/><w:numFmt w:val="decimal"/><w:lvlText w:val="%1.%2"/></w:lvl>'
        '<w:lvl w:ilvl="2"><w:start w:val="1"/><w:numFmt w:val="lowerLetter"/><w:lvlText w:val="(%3)"/></w:lvl>'
        "</w:abstractNum>"
        '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>'
        '<w:num w:numId="2"><w:abstractNumId w:val="0"/>'
        '<w:lvlOverride w:ilvl="0"><w:startOverride w:val="10"/></w:lvlOverride></w:num>'
        '<w:num w:numId="6"><w:abstractNumId w:val="0"/>'
        '<w:lvlOverride w:ilvl="0"><w:startOverride w:val="1"/></w:lvlOverride></w:num>'
        "</w:numbering>"
    ).encode()
    doc_xml = (
        f'<?xml version="1.0"?><w:document xmlns:w="{_W_NS}" xmlns:r="{_R_NS}"><w:body>'
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/><w:numPr><w:ilvl w:val="0"/><w:numId w:val="6"/></w:numPr></w:pPr><w:r><w:t>Definitions</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="Heading5"/></w:pPr><w:r><w:t>Subject to sub-clause (a), options apply;</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="Heading6"/></w:pPr><w:r><w:t>the holder qualifies or</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Eligibility</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="2"/></w:numPr></w:pPr><w:r><w:t>Override item</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:ind w:left="3600" w:hanging="2880"/></w:pPr>'
        '<w:r><w:t>"Key Feature of the</w:t></w:r><w:r><w:tab/></w:r><w:r><w:t>a key feature under</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:ind w:left="3600" w:hanging="2880"/></w:pPr>'
        '<w:r><w:t>Scheme"</w:t></w:r><w:r><w:tab/></w:r><w:r><w:t>paragraph 40B(8);</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:ind w:left="720"/></w:pPr>'
        '<w:r><w:t>"Schedule 3</w:t></w:r><w:r><w:tab/></w:r><w:r><w:t xml:space="preserve">a scheme meeting </w:t></w:r>'
        '<w:r><w:t>Option"</w:t></w:r><w:r><w:tab/></w:r><w:r><w:t>Parts 2 to 7;</w:t></w:r></w:p>'
        '<w:sectPr><w:headerReference w:type="default" r:id="rH1"/>'
        '<w:headerReference w:type="first" r:id="rH2"/>'
        '<w:footerReference w:type="default" r:id="rF1"/></w:sectPr>'
        "</w:body></w:document>"
    ).encode()
    hdr = f'<w:hdr xmlns:w="{_W_NS}"><w:p><w:r><w:t>CONFIDENTIAL</w:t></w:r></w:p></w:hdr>'.encode()
    ftr = f'<w:ftr xmlns:w="{_W_NS}"><w:p><w:r><w:t>DOC_REF_5</w:t></w:r><w:r><w:ptab/></w:r><w:r><w:t>21</w:t></w:r></w:p></w:ftr>'.encode()
    return build_zip_bytes(
        [
            ("[Content_Types].xml", ct),
            ("word/document.xml", doc_xml),
            ("word/_rels/document.xml.rels", rels),
            ("word/styles.xml", styles),
            ("word/numbering.xml", numbering),
            ("word/h1.xml", hdr),
            ("word/h2.xml", hdr),
            ("word/f1.xml", ftr),
        ]
    )


def pptx_wave_d_visual_order_groups() -> bytes:
    """Wave D regression: out-of-order footer shape and DrawingML grpSp transform propagation."""
    slide_xml = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<p:sld xmlns:p="{_P_NS}" xmlns:a="{_A_NS}" xmlns:r="{_R_NS}">'
        "<p:cSld><p:spTree>"
        "<p:sp><p:spPr><a:xfrm><a:off x='500000' y='800000'/></a:xfrm></p:spPr>"
        "<p:txBody><a:p><a:r><a:t>Title Line</a:t></a:r></a:p></p:txBody></p:sp>"
        "<p:sp><p:spPr><a:xfrm><a:off x='500000' y='6400000'/></a:xfrm></p:spPr>"
        "<p:txBody><a:p><a:r><a:t>Footer Note</a:t></a:r></a:p></p:txBody></p:sp>"
        "<p:grpSp><p:grpSpPr><a:xfrm><a:off x='500000' y='2400000'/><a:ext cx='4000000' cy='2000000'/>"
        "<a:chOff x='0' y='0'/><a:chExt cx='2000000' cy='1000000'/></a:xfrm></p:grpSpPr>"
        "<p:sp><p:spPr><a:xfrm><a:off x='1000000' y='100000'/></a:xfrm></p:spPr>"
        "<p:txBody><a:p><a:r><a:t>Grouped Right</a:t></a:r></a:p></p:txBody></p:sp>"
        "<p:sp><p:spPr><a:xfrm><a:off x='0' y='100000'/></a:xfrm></p:spPr>"
        "<p:txBody><a:p><a:r><a:t>Grouped Left</a:t></a:r></a:p></p:txBody></p:sp>"
        "</p:grpSp>"
        "<p:sp><p:spPr><a:xfrm><a:off x='500000' y='4200000'/></a:xfrm></p:spPr>"
        "<p:txBody><a:p><a:r><a:t>Card A Header</a:t></a:r></a:p></p:txBody></p:sp>"
        "<p:sp><p:spPr><a:xfrm><a:off x='500000' y='4600000'/></a:xfrm></p:spPr>"
        "<p:txBody><a:p><a:r><a:t>Card A Body</a:t></a:r></a:p></p:txBody></p:sp>"
        "<p:sp><p:spPr><a:xfrm><a:off x='4500000' y='4200000'/></a:xfrm></p:spPr>"
        "<p:txBody><a:p><a:r><a:t>Card B Header</a:t></a:r></a:p></p:txBody></p:sp>"
        "<p:sp><p:spPr><a:xfrm><a:off x='4500000' y='4600000'/></a:xfrm></p:spPr>"
        "<p:txBody><a:p><a:r><a:t>Card B Body</a:t></a:r></a:p></p:txBody></p:sp>"
        "</p:spTree></p:cSld></p:sld>"
    )
    pres = (
        f'<?xml version="1.0" encoding="UTF-8"?><p:presentation xmlns:p="{_P_NS}" xmlns:r="{_R_NS}">'
        '<p:sldIdLst><p:sldId id="256" r:id="rId1"/></p:sldIdLst></p:presentation>'
    )
    pres_rels = (
        f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rId1" Type="{_OFFICE_DOC_REL}/slide" Target="slides/slide1.xml"/>'
        "</Relationships>"
    )
    ct = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>'
        '<Override PartName="/ppt/slides/slide1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
        "</Types>"
    )
    return build_zip_bytes(
        [
            ("[Content_Types].xml", ct.encode("utf-8")),
            ("_rels/.rels", _root_rels("ppt/presentation.xml")),
            ("ppt/presentation.xml", pres.encode("utf-8")),
            ("ppt/_rels/presentation.xml.rels", pres_rels.encode("utf-8")),
            ("ppt/slides/slide1.xml", slide_xml.encode("utf-8")),
        ]
    )


def docx_microscope_gridspan_cell_numpr_sup() -> bytes:
    """Microscope regression: gridBefore/gridSpan/gridAfter, table-cell numPr, sup digits, and PUA."""
    ct = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        b'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        b'<Default Extension="xml" ContentType="application/xml"/>'
        b'<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        b'<Override PartName="/word/numbering.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/>'
        b"</Types>"
    )
    rels = (
        f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{_REL_NS}">'
        f'<Relationship Id="rNum" Type="{_OFFICE_DOC_REL}/numbering" Target="numbering.xml"/>'
        "</Relationships>"
    ).encode()
    numbering = (
        f'<w:numbering xmlns:w="{_W_NS}">'
        '<w:abstractNum w:abstractNumId="1"><w:lvl w:ilvl="0">'
        '<w:start w:val="1"/><w:numFmt w:val="lowerLetter"/><w:lvlText w:val="%1)"/>'
        "</w:lvl></w:abstractNum>"
        '<w:abstractNum w:abstractNumId="2"><w:lvl w:ilvl="0">'
        '<w:numFmt w:val="bullet"/><w:lvlText w:val="\uf0b7"/>'
        "</w:lvl></w:abstractNum>"
        '<w:num w:numId="1"><w:abstractNumId w:val="1"/></w:num>'
        '<w:num w:numId="2"><w:abstractNumId w:val="2"/></w:num>'
        "</w:numbering>"
    ).encode()
    doc_xml = (
        f'<w:document xmlns:w="{_W_NS}"><w:body>'
        "<w:tbl>"
        "<w:tr><w:trPr><w:gridBefore w:val='1'/><w:gridAfter w:val='1'/></w:trPr>"
        "<w:tc><w:tcPr><w:gridSpan w:val='2'/></w:tcPr>"
        "<w:p><w:r><w:t>Summary</w:t></w:r></w:p></w:tc></w:tr>"
        "<w:tr>"
        "<w:tc><w:p><w:pPr><w:numPr><w:ilvl w:val='0'/><w:numId w:val='1'/></w:numPr></w:pPr></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>First item</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>100</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>200</w:t></w:r></w:p></w:tc>"
        "</w:tr>"
        "<w:tr>"
        "<w:tc><w:p><w:pPr><w:numPr><w:ilvl w:val='0'/><w:numId w:val='1'/></w:numPr></w:pPr></w:p></w:tc>"
        "<w:tc><w:p><w:pPr><w:numPr><w:ilvl w:val='0'/><w:numId w:val='2'/></w:numPr></w:pPr>"
        "<w:r><w:t>Nested point</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>150</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>250</w:t></w:r></w:p></w:tc>"
        "</w:tr>"
        "</w:tbl>"
        "<w:p><w:r><w:t>Year 2020</w:t></w:r>"
        "<w:r><w:rPr><w:vertAlign w:val='superscript'/></w:rPr><w:t>2</w:t></w:r>"
        "<w:r><w:t xml:space='preserve'> and 3</w:t></w:r>"
        "<w:r><w:rPr><w:vertAlign w:val='superscript'/></w:rPr><w:t>rd</w:t></w:r>"
        "<w:r><w:t xml:space='preserve'> \uf0b7 clean\ue003</w:t></w:r></w:p>"
        "</w:body></w:document>"
    ).encode()
    return build_zip_bytes(
        [
            ("[Content_Types].xml", ct),
            ("word/document.xml", doc_xml),
            ("word/_rels/document.xml.rels", rels),
            ("word/numbering.xml", numbering),
        ]
    )


OFFICE_FIXTURES: dict[str, Callable[[], bytes]] = {
    "docx_two_sections_inverted_headers": docx_two_sections_inverted_headers,
    "docx_tracked_revisions": docx_tracked_revisions,
    "docx_alternate_content_and_separators": docx_alternate_content_and_separators,
    "docx_embedded_xlsx": docx_embedded_xlsx,
    "docx_field_codes_lists_endnotes_media": docx_field_codes_lists_endnotes_media,
    "docx_xxe_doctype": docx_xxe_doctype,
    "docx_zip_bomb_17mib": docx_zip_bomb_17mib,
    "xlsx_swapped_book_a": xlsx_swapped_book_a,
    "xlsx_swapped_book_b": xlsx_swapped_book_b,
    "xlsx_date_epochs": xlsx_date_epochs,
    "xlsx_date_epoch_1904": xlsx_date_epoch_1904,
    "xlsx_visibility_and_comments": xlsx_visibility_and_comments,
    "xlsx_inflated_dimension_and_labels": xlsx_inflated_dimension_and_labels,
    "xlsx_issb_esg_databook": xlsx_issb_esg_databook,
    "xlsx_xxe_doctype": xlsx_xxe_doctype,
    "xlsx_scale_5000_rows": xlsx_scale_5000_rows,
    "xlsx_boe_spot_curve_sparse_and_hidden": xlsx_boe_spot_curve_sparse_and_hidden,
    "xlsx_boe_spot_curve_scale": xlsx_boe_spot_curve_scale,
    "pptx_slides_hidden_labels_stale_meta": pptx_slides_hidden_labels_stale_meta,
    "pptx_zero_slide_master": pptx_zero_slide_master,
    "pptx_chart_and_smartart": pptx_chart_and_smartart,
    "docx_adversarial_revisions_fallback_and_tables": docx_adversarial_revisions_fallback_and_tables,
    "xlsx_adversarial_leading_equals_formula": xlsx_adversarial_leading_equals_formula,
    "pptx_adversarial_fallback_and_comments": pptx_adversarial_fallback_and_comments,
    "docx_wave_c_numbering_ptab_defs_hf": docx_wave_c_numbering_ptab_defs_hf,
    "pptx_wave_d_visual_order_groups": pptx_wave_d_visual_order_groups,
    "docx_microscope_gridspan_cell_numpr_sup": docx_microscope_gridspan_cell_numpr_sup,
}
