"""Wave 2 unit and feature tests for ``docx``, ``xlsx``, and ``pptx`` modules."""

from __future__ import annotations

import hashlib
from pathlib import Path

from doc_extract.docx import (
    DocxDocument,
    DocxFailure,
    DocxOptions,
    extract_docx,
    extract_embedding as extract_docx_embedding,
)
from doc_extract.pptx import (
    PptxDeck,
    PptxFailure,
    PptxOptions,
    extract_embedding as extract_pptx_embedding,
    extract_pptx,
)
from doc_extract.xlsx import (
    XlsxFailure,
    XlsxGovernanceLabel,
    XlsxOptions,
    XlsxWorkbook,
    extract_xlsx,
)
from tests.evaluation.fixtures._containers import build_gzip_bytes, build_zip_bytes
from tests.evaluation.fixtures.archives import (
    legacy_doc_ole2,
    macro_xlsm,
    zip_general_multi,
)
from tests.evaluation.fixtures.office import (
    docx_alternate_content_and_separators,
    docx_embedded_xlsx,
    docx_tracked_revisions,
    docx_two_sections_inverted_headers,
    docx_xxe_doctype,
    docx_zip_bomb_17mib,
    pptx_chart_and_smartart,
    pptx_slides_hidden_labels_stale_meta,
    pptx_zero_slide_master,
    xlsx_date_epoch_1904,
    xlsx_date_epochs,
    xlsx_inflated_dimension_and_labels,
    xlsx_issb_esg_databook,
    xlsx_scale_5000_rows,
    xlsx_swapped_book_a,
    xlsx_swapped_book_b,
    xlsx_visibility_and_comments,
    xlsx_xxe_doctype,
)


def _slice_utf8(text: str, start: int, end: int) -> str:
    return text.encode("utf-8")[start:end].decode("utf-8")


def _build_multi_parity_docx() -> bytes:
    ct = (
        b'<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        b'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        b'<Default Extension="xml" ContentType="application/xml"/></Types>'
    )
    rels = (
        b'<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        b'<Relationship Id="rHDef" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="hdef.xml"/>'
        b'<Relationship Id="rH1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="hfirst.xml"/>'
        b'<Relationship Id="rHE" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="heven.xml"/>'
        b'<Relationship Id="rFDef" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" Target="fdef.xml"/>'
        b"</Relationships>"
    )
    doc = (
        b'<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        b'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><w:body>'
        b"<w:p><w:pPr><w:sectPr>"
        b'<w:headerReference w:type="default" r:id="rHDef"/>'
        b'<w:headerReference w:type="first" r:id="rH1"/>'
        b'<w:headerReference w:type="even" r:id="rHE"/>'
        b'<w:footerReference w:type="default" r:id="rFDef"/>'
        b"</w:sectPr></w:pPr><w:r><w:t>Sec 1 \xc2\xa310</w:t></w:r></w:p>"
        b"<w:p><w:r><w:t>Sec 2 inherits</w:t></w:r></w:p><w:sectPr/>"
        b"</w:body></w:document>"
    )
    core = (
        b'<?xml version="1.0"?><cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        b'xmlns:dc="http://purl.org/dc/elements/1.1/">'
        b"<dc:title>Multi Parity</dc:title><dc:creator>Doc Author</dc:creator>"
        b"</cp:coreProperties>"
    )
    comments = (
        b'<?xml version="1.0"?><w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        b'<w:comment w:id="7"><w:p><w:r><w:t>Audit review note</w:t></w:r></w:p></w:comment>'
        b"</w:comments>"
    )
    return build_zip_bytes(
        [
            ("[Content_Types].xml", ct),
            ("docProps/core.xml", core),
            ("word/document.xml", doc),
            ("word/_rels/document.xml.rels", rels),
            ("word/comments.xml", comments),
            (
                "word/hdef.xml",
                b'<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:p><w:r><w:t>DefaultHdr</w:t></w:r></w:p></w:hdr>',
            ),
            (
                "word/hfirst.xml",
                b'<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:p><w:r><w:t>FirstHdr</w:t></w:r></w:p></w:hdr>',
            ),
            (
                "word/heven.xml",
                b'<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:p><w:r><w:t>EvenHdr</w:t></w:r></w:p></w:hdr>',
            ),
            (
                "word/fdef.xml",
                b'<w:ftr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:p><w:r><w:t>DefaultFtr</w:t></w:r></w:p></w:ftr>',
            ),
        ]
    )


def test_docx_sections_revisions_alternate_content_and_hop2(tmp_path: Path) -> None:
    # TF-40 inverted header2/header1 section binding + nested table
    doc40 = extract_docx(docx_two_sections_inverted_headers())
    assert isinstance(doc40, DocxDocument)
    assert doc40.outcome == "usable"
    assert len(doc40.sections) == 2
    assert doc40.sections[0].headers_footers[0].text == "Amounts in pence"
    assert doc40.sections[1].headers_footers[0].text == "Amounts in pounds"
    order_tokens = (
        "Amounts in pence",
        "NestedCellPence",
        "Provisional figures",
        "Amounts in pounds",
        "Audited figures",
    )
    positions = [doc40.plain_reading_order.index(tok) for tok in order_tokens]
    assert positions == sorted(positions)

    # Parity inheritance, declared metadata, comments, and UTF-8 spans
    multi = extract_docx(_build_multi_parity_docx())
    assert isinstance(multi, DocxDocument)
    assert multi.metadata.declared.title == "Multi Parity"
    assert multi.metadata.declared.author == "Doc Author"
    assert multi.comments == (("7", "Audit review note"),)
    sec1_parities = {
        (hf.area, hf.parity): hf for hf in multi.sections[0].headers_footers
    }
    sec2_parities = {
        (hf.area, hf.parity): hf for hf in multi.sections[1].headers_footers
    }
    assert not sec1_parities[("header", "default")].is_linked_to_previous
    assert sec2_parities[("header", "first_page")].is_linked_to_previous
    assert sec2_parities[("header", "even_page")].is_linked_to_previous
    sliced = "".join(
        _slice_utf8(multi.plain_reading_order, s.start, s.end) for s in multi.text_spans
    )
    assert "Sec 1 £10" in sliced

    # TF-41 w:ins kept, w:del excluded
    doc41 = extract_docx(
        docx_tracked_revisions(), options=DocxOptions(include_markdown=True)
    )
    assert isinstance(doc41, DocxDocument)
    assert doc41.outcome == "partial"
    assert "Amended coupon 5.25%" in doc41.plain_reading_order
    assert "Original coupon 4.00%" not in doc41.plain_reading_order
    assert doc41.markdown is not None
    assert "Original coupon 4.00%" not in doc41.markdown
    assert [g.code for g in doc41.gaps] == ["suppressed_deleted_revisions"]

    # TF-42 mc:AlternateContent dedup + separator footnotes dropped
    doc42 = extract_docx(docx_alternate_content_and_separators())
    assert isinstance(doc42, DocxDocument)
    assert doc42.plain_reading_order.count("Call Notice Box") == 1
    assert doc42.footnotes == ()

    # TF-43 Hop-1 DocxEmbedding + Hop-2 extract_embedding via regular file
    docx_file = tmp_path / "host.docx"
    docx_file.write_bytes(docx_embedded_xlsx())
    doc43 = extract_docx(docx_file)
    assert isinstance(doc43, DocxDocument)
    assert doc43.outcome == "partial"
    expected_sha = "95b6fff4746128124239067e2104d41d8f471b7119d773c3b83fc544e7505885"
    assert doc43.embeddings[0].locator == "word/embeddings/schedule.xlsx"
    assert doc43.embeddings[0].sha256 == expected_sha
    assert [g.code for g in doc43.gaps] == ["embedded_document_not_expanded"]

    emb = extract_docx_embedding(
        docx_file,
        locator="word/embeddings/schedule.xlsx",
        expected_sha256=expected_sha,
    )
    assert isinstance(emb, bytes)
    assert hashlib.sha256(emb).hexdigest() == expected_sha

    miss_emb = extract_docx_embedding(docx_file, locator="word/embeddings/none.xlsx")
    assert isinstance(miss_emb, DocxFailure)
    assert miss_emb.error_code == "artifact_not_found"


def test_docx_markdown_headings_interleaving_and_gfm_tables() -> None:
    ct = (
        b'<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        b'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        b'<Default Extension="xml" ContentType="application/xml"/></Types>'
    )
    doc = (
        b'<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
        b'<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Annual Filing</w:t></w:r></w:p>'
        b"<w:p><w:r><w:t>Introductory paragraph.</w:t></w:r></w:p>"
        b"<w:tbl><w:tr>"
        b"<w:tc><w:p><w:r><w:t>Col A</w:t></w:r></w:p></w:tc>"
        b"<w:tc><w:p><w:r><w:t>Col B</w:t></w:r></w:p></w:tc>"
        b"</w:tr><w:tr>"
        b"<w:tc><w:p><w:r><w:t>A | B</w:t></w:r></w:p></w:tc>"
        b"<w:tc><w:p><w:r><w:t>100</w:t></w:r></w:p></w:tc>"
        b"</w:tr></w:tbl>"
        b"<w:p><w:r><w:t>Trailing paragraph after table.</w:t></w:r></w:p>"
        b'<w:p><w:pPr><w:pStyle w:val="Heading 2"/></w:pPr><w:r><w:t>Appendix Notes</w:t></w:r></w:p>'
        b"<w:sectPr/></w:body></w:document>"
    )
    docx_bytes = build_zip_bytes(
        [("[Content_Types].xml", ct), ("word/document.xml", doc)]
    )
    parsed = extract_docx(docx_bytes, options=DocxOptions(include_markdown=True))
    assert isinstance(parsed, DocxDocument)

    # Framing-free plain_reading_order retains interleaving without Markdown tokens.
    assert "#" not in parsed.plain_reading_order
    assert "| Col A |" not in parsed.plain_reading_order
    plain_tokens = (
        "Annual Filing",
        "Introductory paragraph.",
        "Col A\tCol B",
        "Trailing paragraph after table.",
        "Appendix Notes",
    )
    plain_positions = [parsed.plain_reading_order.index(tok) for tok in plain_tokens]
    assert plain_positions == sorted(plain_positions)

    md = parsed.markdown
    assert md is not None
    expected_table = "| Col A | Col B |\n| --- | --- |\n| A \\| B | 100 |"
    assert expected_table in md
    assert "| Col A | Col B |\n\n| --- | --- |" not in md
    md_tokens = (
        "## Section 1",
        "# Annual Filing",
        "Introductory paragraph.",
        expected_table,
        "Trailing paragraph after table.",
        "## Appendix Notes",
    )
    md_positions = [md.index(tok) for tok in md_tokens]
    assert md_positions == sorted(md_positions)


def test_docx_excludes_field_instr_text_and_renders_markdown_list_bullets() -> None:
    ct = (
        b'<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        b'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        b'<Default Extension="xml" ContentType="application/xml"/></Types>'
    )
    w_ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    doc_xml = (
        f'<?xml version="1.0"?><w:document xmlns:w="{w_ns}"><w:body>'
        '<w:p><w:pPr><w:pStyle w:val="Heading2"/>'
        '<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr>'
        "<w:r><w:t>Numbered Heading</w:t></w:r></w:p>"
        '<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr>'
        "<w:r><w:t>See </w:t></w:r>"
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        "<w:r><w:instrText> REF _Ref135129694 \\r \\h \\* MERGEFORMAT </w:instrText></w:r>"
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        "<w:r><w:t>Rule 4.2</w:t></w:r>"
        '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
        "<w:r><w:delInstrText>PAGEREF _Toc1</w:delInstrText></w:r></w:p>"
        '<w:p><w:pPr><w:numPr><w:numId w:val=" 0 "/></w:numPr></w:pPr>'
        '<w:fldSimple w:instr="PAGE \\* Arabic"><w:r><w:t>Page 7</w:t></w:r></w:fldSimple></w:p>'
        '<w:p><w:pPr><w:numPr><w:numId w:val=""/></w:numPr></w:pPr>'
        "<w:r><w:t>Empty numId</w:t></w:r></w:p>"
        '<w:p><w:pPr><w:numPr><w:numberingChange w:id="1"/></w:numPr></w:pPr>'
        "<w:r><w:t>Revision only numPr</w:t></w:r></w:p>"
        "<w:p><w:pPr><w:numPr/></w:pPr>"
        "<w:r><w:t>Bare numPr</w:t></w:r></w:p>"
        "<w:sectPr/></w:body></w:document>"
    ).encode()
    docx_bytes = build_zip_bytes(
        [("[Content_Types].xml", ct), ("word/document.xml", doc_xml)]
    )
    parsed = extract_docx(docx_bytes, options=DocxOptions(include_markdown=True))
    assert isinstance(parsed, DocxDocument)
    assert parsed.outcome == "usable"
    for stream in (
        parsed.plain_reading_order,
        parsed.canonical_structured,
        parsed.markdown or "",
    ):
        assert "Rule 4.2" in stream
        assert "Page 7" in stream
        assert "MERGEFORMAT" not in stream
        assert "_Ref135129694" not in stream
        assert "PAGEREF" not in stream
        assert "Arabic" not in stream

    assert "- See Rule 4.2" not in parsed.plain_reading_order
    assert "- See Rule 4.2" not in parsed.canonical_structured
    sliced = "".join(
        _slice_utf8(parsed.plain_reading_order, s.start, s.end)
        for s in parsed.text_spans
    )
    assert "See Rule 4.2" in sliced
    assert "Page 7" in sliced
    assert parsed.markdown is not None
    assert "## Numbered Heading" in parsed.markdown
    assert "- ## Numbered Heading" not in parsed.markdown
    assert "- See Rule 4.2" in parsed.markdown
    assert "- Page 7" not in parsed.markdown
    assert "- Empty numId" not in parsed.markdown
    assert "- Revision only numPr" not in parsed.markdown
    assert "- Bare numPr" not in parsed.markdown


def test_docx_endnotes_tracked_moves_and_media_notices() -> None:
    ct = (
        b'<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        b'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        b'<Default Extension="xml" ContentType="application/xml"/>'
        b'<Default Extension="png" ContentType="image/png"/>'
        b'<Default Extension="svg" ContentType="image/svg+xml"/></Types>'
    )
    w_ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    footnotes = (
        f'<?xml version="1.0"?><w:footnotes xmlns:w="{w_ns}">'
        '<w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:t>Sep</w:t></w:r></w:p></w:footnote>'
        '<w:footnote w:id="1"><w:p><w:r><w:t>Footnote alpha</w:t></w:r></w:p></w:footnote>'
        "</w:footnotes>"
    ).encode()
    endnotes = (
        f'<?xml version="1.0"?><w:endnotes xmlns:w="{w_ns}">'
        '<w:endnote w:type="separator" w:id="-1"><w:p><w:r><w:t>EndSep</w:t></w:r></w:p></w:endnote>'
        '<w:endnote w:type="continuationSeparator" w:id="0"><w:p><w:r><w:t>ContSep</w:t></w:r></w:p></w:endnote>'
        '<w:endnote w:id="1"><w:p><w:r><w:t>Endnote citation</w:t></w:r></w:p></w:endnote>'
        "</w:endnotes>"
    ).encode()
    comments = (
        f'<?xml version="1.0"?><w:comments xmlns:w="{w_ns}">'
        '<w:comment w:id="2"><w:p><w:r><w:t>Comment beta</w:t></w:r></w:p></w:comment>'
        "</w:comments>"
    ).encode()
    doc_xml = (
        f'<?xml version="1.0"?><w:document xmlns:w="{w_ns}"><w:body>'
        "<w:p>"
        "<w:r><w:t>Keep </w:t></w:r>"
        "<w:moveFrom><w:r><w:t>OldInlineClause</w:t></w:r></w:moveFrom>"
        "<w:moveTo><w:r><w:t>MovedInlineClause</w:t></w:r></w:moveTo>"
        "<w:del><w:delText>DeletedToken</w:delText></w:del>"
        "</w:p>"
        "<w:moveFrom>"
        "<w:p><w:r><w:t>OldBlockParagraph</w:t></w:r>"
        "<w:txbxContent><w:p><w:r><w:t>OldTextbox</w:t></w:r></w:p></w:txbxContent>"
        "</w:p>"
        "</w:moveFrom>"
        "<w:moveTo>"
        "<w:p><w:r><w:t>MovedBlockParagraph</w:t></w:r></w:p>"
        "</w:moveTo>"
        "<w:sectPr/></w:body></w:document>"
    ).encode()

    full_docx = build_zip_bytes(
        [
            ("[Content_Types].xml", ct),
            ("word/document.xml", doc_xml),
            ("word/footnotes.xml", footnotes),
            ("word/endnotes.xml", endnotes),
            ("word/comments.xml", comments),
            ("word/media/chart1.png", b"\x89PNG\r\n\x1a\nfake"),
            ("word/media/logo.svg", b"<svg/>"),
        ]
    )
    parsed = extract_docx(full_docx, options=DocxOptions(include_markdown=True))
    assert isinstance(parsed, DocxDocument)
    assert parsed.footnotes == (("1", "Footnote alpha"),)
    assert parsed.endnotes == (("1", "Endnote citation"),)
    assert parsed.comments == (("2", "Comment beta"),)
    assert "EndSep" not in parsed.plain_reading_order
    assert "ContSep" not in parsed.plain_reading_order
    assert "MovedInlineClause" in parsed.plain_reading_order
    assert "MovedBlockParagraph" in parsed.plain_reading_order
    assert "OldInlineClause" not in parsed.plain_reading_order
    assert "OldBlockParagraph" not in parsed.plain_reading_order
    assert "OldTextbox" not in parsed.plain_reading_order
    assert "DeletedToken" not in parsed.plain_reading_order
    assert parsed.plain_reading_order.count("MovedInlineClause") == 1
    assert parsed.plain_reading_order.count("MovedBlockParagraph") == 1

    note_order = (
        "Footnote 1: Footnote alpha",
        "Endnote 1: Endnote citation",
        "Comment 2: Comment beta",
    )
    assert [parsed.plain_reading_order.index(t) for t in note_order] == sorted(
        parsed.plain_reading_order.index(t) for t in note_order
    )
    assert [parsed.canonical_structured.index(t) for t in note_order] == sorted(
        parsed.canonical_structured.index(t) for t in note_order
    )
    assert parsed.markdown is not None
    assert [parsed.markdown.index(t) for t in note_order] == sorted(
        parsed.markdown.index(t) for t in note_order
    )

    assert len(parsed.gaps) == 1
    assert parsed.gaps[0].code == "suppressed_deleted_revisions"
    assert parsed.gaps[0].count == 3
    assert "1 w:del tracked deletion(s)" in parsed.gaps[0].message
    assert "2 w:moveFrom tracked move source(s)" in parsed.gaps[0].message
    assert parsed.metadata.media_count == 2
    assert parsed.metadata.computed_notices == ("unextracted_media",)

    # Media alongside prose keeps outcome="usable" (no DocxGap noise for logos/images).
    prose_with_media = build_zip_bytes(
        [
            ("[Content_Types].xml", ct),
            (
                "word/document.xml",
                f'<?xml version="1.0"?><w:document xmlns:w="{w_ns}"><w:body>'
                "<w:p><w:r><w:t>Clean prose with logo.</w:t></w:r></w:p>"
                "<w:sectPr/></w:body></w:document>".encode(),
            ),
            ("word/media/logo.png", b"\x89PNG\r\n\x1a\nlogo"),
        ]
    )
    clean_media = extract_docx(prose_with_media)
    assert isinstance(clean_media, DocxDocument)
    assert clean_media.outcome == "usable"
    assert clean_media.gaps == ()
    assert clean_media.metadata.media_count == 1
    assert clean_media.metadata.computed_notices == ("unextracted_media",)

    # Media-only DOCX with zero prose still escalates as empty_static partial + notice.
    media_only = build_zip_bytes(
        [
            ("[Content_Types].xml", ct),
            (
                "word/document.xml",
                f'<?xml version="1.0"?><w:document xmlns:w="{w_ns}"><w:body>'
                "<w:sectPr/></w:body></w:document>".encode(),
            ),
            ("word/media/scan.png", b"\x89PNG\r\n\x1a\nscan"),
        ]
    )
    empty_media = extract_docx(media_only)
    assert isinstance(empty_media, DocxDocument)
    assert empty_media.outcome == "partial"
    assert [g.code for g in empty_media.gaps] == ["empty_static"]
    assert empty_media.metadata.media_count == 1
    assert empty_media.metadata.computed_notices == ("unextracted_media",)

    # Endnotes-only DOCX is usable, and malformed endnotes.xml fails closed.
    endnotes_only = build_zip_bytes(
        [
            ("[Content_Types].xml", ct),
            (
                "word/document.xml",
                f'<?xml version="1.0"?><w:document xmlns:w="{w_ns}"><w:body>'
                "<w:sectPr/></w:body></w:document>".encode(),
            ),
            ("word/endnotes.xml", endnotes),
        ]
    )
    end_doc = extract_docx(endnotes_only)
    assert isinstance(end_doc, DocxDocument)
    assert end_doc.outcome == "usable"
    assert end_doc.endnotes == (("1", "Endnote citation"),)

    bad_endnotes = build_zip_bytes(
        [
            ("[Content_Types].xml", ct),
            (
                "word/document.xml",
                f'<?xml version="1.0"?><w:document xmlns:w="{w_ns}"><w:body>'
                "<w:p><w:r><w:t>Body</w:t></w:r></w:p><w:sectPr/></w:body></w:document>".encode(),
            ),
            ("word/endnotes.xml", b"<w:endnotes><broken"),
        ]
    )
    bad_res = extract_docx(bad_endnotes)
    assert isinstance(bad_res, DocxFailure)
    assert bad_res.error_code == "corrupt_or_empty_document"


def test_docx_wave_c_numbering_ptab_defs_and_hf_dedup() -> None:
    ct = (
        b'<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        b'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        b'<Default Extension="xml" ContentType="application/xml"/></Types>'
    )
    w_ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    r_ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    rels = (
        b'<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        b'<Relationship Id="rH1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="h1.xml"/>'
        b'<Relationship Id="rH2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="h2.xml"/>'
        b'<Relationship Id="rF1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/footer" Target="f1.xml"/>'
        b"</Relationships>"
    )
    styles = (
        f'<?xml version="1.0"?><w:styles xmlns:w="{w_ns}">'
        '<w:style w:type="paragraph" w:styleId="Heading1"><w:pPr>'
        '<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr><w:outlineLvl w:val="0"/></w:pPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading5"><w:basedOn w:val="Heading1"/><w:pPr>'
        '<w:numPr><w:ilvl w:val="1"/><w:numId w:val="1"/></w:numPr><w:outlineLvl w:val="4"/></w:pPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading6"><w:pPr>'
        '<w:numPr><w:ilvl w:val="2"/><w:numId w:val="1"/></w:numPr><w:outlineLvl w:val="5"/></w:pPr></w:style>'
        "</w:styles>"
    ).encode()
    numbering = (
        f'<?xml version="1.0"?><w:numbering xmlns:w="{w_ns}">'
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
        f'<?xml version="1.0"?><w:document xmlns:w="{w_ns}" xmlns:r="{r_ns}"><w:body>'
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/><w:numPr><w:ilvl w:val="0"/><w:numId w:val="6"/></w:numPr></w:pPr><w:r><w:t>Definitions</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="Heading5"/></w:pPr><w:r><w:t>Subject to sub-clause (a), options apply;</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="Heading6"/></w:pPr><w:r><w:t>the holder qualifies or</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Eligibility</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/><w:numPr><w:ilvl w:val="1"/></w:numPr></w:pPr><w:r><w:t>Inherited numId sub-item</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:numPr><w:ilvl w:val="-2000000000"/><w:numId w:val="1"/></w:numPr></w:pPr><w:r><w:t>Negative ilvl guard</w:t></w:r></w:p>'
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
    hdr = f'<w:hdr xmlns:w="{w_ns}"><w:p><w:r><w:t>CONFIDENTIAL</w:t></w:r></w:p></w:hdr>'.encode()
    ftr = f'<w:ftr xmlns:w="{w_ns}"><w:p><w:r><w:t>DOC_REF_5</w:t></w:r><w:r><w:ptab/></w:r><w:r><w:t>21</w:t></w:r></w:p></w:ftr>'.encode()
    docx_bytes = build_zip_bytes(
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
    parsed = extract_docx(docx_bytes, options=DocxOptions(include_markdown=True))
    assert isinstance(parsed, DocxDocument)
    pl = parsed.plain_reading_order
    md = parsed.markdown or ""
    assert pl.count("CONFIDENTIAL") == 1
    assert md.count("CONFIDENTIAL") == 1
    assert "DOC_REF_5 21" in pl and "DOC_REF_521" not in pl
    assert "1. Definitions" in pl
    assert "1.1 Subject to sub-clause (a), options apply;" in pl
    assert "(a) the holder qualifies or" in pl
    assert "2. Eligibility" in pl
    assert "2.1 Inherited numId sub-item" in pl
    assert "Negative ilvl guard" in pl
    assert "10. Override item" in pl
    assert "# 1. Definitions" in md
    assert "##### " not in md and "###### " not in md
    assert '"Key Feature of the Scheme"\ta key feature under paragraph 40B(8);' in pl
    assert '"Schedule 3 Option"\ta scheme meeting Parts 2 to 7;' in pl


def test_docx_security_and_wrong_format_failures() -> None:
    assert (
        isinstance(res44 := extract_docx(docx_xxe_doctype()), DocxFailure)
        and res44.error_code == "forbidden_xml_doctype"
    )
    assert (
        isinstance(res45 := extract_docx(docx_zip_bomb_17mib()), DocxFailure)
        and res45.error_code == "zip_bomb_or_budget_exceeded"
    )

    docm = build_zip_bytes(
        [
            ("word/document.xml", b"<w:document/>"),
            ("word/vbaProject.bin", b"MACRO"),
        ]
    )
    for bad, expected in (
        (legacy_doc_ole2(), "disallowed_format"),
        (docm, "disallowed_format"),
        (zip_general_multi(), "typed_target_mismatch"),
        (xlsx_swapped_book_a(), "typed_target_mismatch"),
        (pptx_zero_slide_master(), "typed_target_mismatch"),
        (
            build_gzip_bytes(docx_two_sections_inverted_headers()),
            "typed_target_mismatch",
        ),
        (b"", "corrupt_or_empty_document"),
    ):
        err = extract_docx(bad)
        assert isinstance(err, DocxFailure)
        assert err.error_code == expected
        emb_err = extract_docx_embedding(bad, locator="word/embeddings/a.xlsx")
        assert isinstance(emb_err, DocxFailure)
        assert emb_err.error_code == expected


def test_xlsx_formulas_epochs_visibility_labels_and_scale(tmp_path: Path) -> None:
    # TF-50 & TF-51 swapped workbooks
    wb_a = extract_xlsx(xlsx_swapped_book_a())
    wb_b = extract_xlsx(xlsx_swapped_book_b())
    assert isinstance(wb_a, XlsxWorkbook)
    assert isinstance(wb_b, XlsxWorkbook)
    assert wb_a.sheets[0].rows[0][0].formula == "10/200"
    assert wb_a.sheets[0].rows[0][0].number_format == "0%"
    assert wb_a.sheets[0].rows[0][0].display_basis == "unrendered"
    assert wb_a.sheets[0].rows[0][1].value_kind == "string"
    assert wb_a.sheets[0].rows[0][1].cached_value == "00123"
    assert wb_a.sheets[0].rows[0][2].value_kind == "number"
    assert wb_b.sheets[0].rows[0][0].number_format == '"£"0.00'

    # TF-52 & TF-53 1900 vs 1904 date epochs
    wb_1900 = extract_xlsx(xlsx_date_epochs())
    wb_1904 = extract_xlsx(xlsx_date_epoch_1904())
    assert isinstance(wb_1900, XlsxWorkbook)
    assert isinstance(wb_1904, XlsxWorkbook)
    assert wb_1900.date_epoch == 1900
    assert not wb_1900.sheets[0].rows[0][0].is_1900_serial_60
    assert wb_1900.sheets[0].rows[0][1].is_1900_serial_60
    assert wb_1900.sheets[0].rows[1][0].is_1900_serial_60
    assert wb_1904.date_epoch == 1904
    assert not wb_1904.sheets[0].rows[0][1].is_1900_serial_60

    # TF-54 sheet visibility + comments + framing-free XlsxSpans
    wb_vis = extract_xlsx(
        xlsx_visibility_and_comments(), options=XlsxOptions(include_markdown=True)
    )
    assert isinstance(wb_vis, XlsxWorkbook)
    assert wb_vis.outcome == "partial"
    assert [s.visibility for s in wb_vis.sheets] == ["visible", "hidden", "very_hidden"]
    assert "HiddenRateValue" not in wb_vis.plain_reading_order
    assert "VeryHiddenSecretValue" not in wb_vis.plain_reading_order
    assert "Provisional audited estimate" in wb_vis.plain_reading_order
    assert wb_vis.markdown is not None
    assert "VeryHiddenSecretValue" not in wb_vis.markdown
    assert [g.code for g in wb_vis.gaps] == ["suppressed_hidden_sheets"]
    span_text = "".join(
        _slice_utf8(wb_vis.plain_reading_order, s.start, s.end)
        for s in wb_vis.text_spans
    )
    assert "[Sheet " not in span_text
    assert "PublicMetric" in span_text

    # TF-55 inflated dimension ignored + LabelInfo governance
    wb_lbl = extract_xlsx(xlsx_inflated_dimension_and_labels())
    assert isinstance(wb_lbl, XlsxWorkbook)
    assert wb_lbl.metadata.governance_labels == (
        XlsxGovernanceLabel(
            system="mip_label_info", label="Confidential", raw_id="CONFIDENTIAL"
        ),
    )

    # TF-57 uncapped 50k cells via path + caller max_cells / max_rows OPD-2 budget
    scale_path = tmp_path / "scale.xlsx"
    scale_path.write_bytes(xlsx_scale_5000_rows())
    wb_50k = extract_xlsx(scale_path)
    assert isinstance(wb_50k, XlsxWorkbook)
    assert wb_50k.outcome == "usable"
    assert "50009" in wb_50k.plain_reading_order

    wb_capped_cells = extract_xlsx(scale_path, options=XlsxOptions(max_cells=100))
    assert isinstance(wb_capped_cells, XlsxWorkbook)
    assert wb_capped_cells.outcome == "partial"
    assert [g.code for g in wb_capped_cells.gaps] == ["budget_limit"]

    wb_capped_rows = extract_xlsx(scale_path, options=XlsxOptions(max_rows=5))
    assert isinstance(wb_capped_rows, XlsxWorkbook)
    assert [g.code for g in wb_capped_rows.gaps] == ["budget_limit"]

    # TF-78 ISSB databook
    wb_issb = extract_xlsx(xlsx_issb_esg_databook())
    assert isinstance(wb_issb, XlsxWorkbook)
    assert wb_issb.outcome == "partial"
    assert "(D2-E2)/E2" in wb_issb.plain_reading_order
    assert "PriorRestatement2024Hidden" not in wb_issb.plain_reading_order
    assert "suppressed_hidden_sheets" in [g.code for g in wb_issb.gaps]


def test_xlsx_security_threaded_comments_and_wrong_formats() -> None:
    assert (
        isinstance(res56 := extract_xlsx(xlsx_xxe_doctype()), XlsxFailure)
        and res56.error_code == "forbidden_xml_doctype"
    )
    assert (
        isinstance(res16 := extract_xlsx(macro_xlsm()), XlsxFailure)
        and res16.error_code == "disallowed_format"
    )
    for bad, expected in (
        (legacy_doc_ole2(), "disallowed_format"),
        (zip_general_multi(), "typed_target_mismatch"),
        (docx_embedded_xlsx(), "typed_target_mismatch"),
        (build_gzip_bytes(xlsx_swapped_book_a()), "typed_target_mismatch"),
        (b"", "corrupt_or_empty_document"),
    ):
        err = extract_xlsx(bad)
        assert isinstance(err, XlsxFailure)
        assert err.error_code == expected

    # Hidden rows/cols + Excel 365 threaded comments
    threaded_xlsx = build_zip_bytes(
        [
            (
                "[Content_Types].xml",
                b'<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                b'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                b'<Default Extension="xml" ContentType="application/xml"/></Types>',
            ),
            (
                "xl/workbook.xml",
                b'<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                b'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                b'<sheets><sheet name="S1" sheetId="1" r:id="r1"/></sheets></workbook>',
            ),
            (
                "xl/_rels/workbook.xml.rels",
                b'<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                b'<Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
            ),
            (
                "xl/worksheets/_rels/sheet1.xml.rels",
                b'<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                b'<Relationship Id="rTc" Type="http://schemas.microsoft.com/office/2017/10/relationships/threadedComment" Target="../threadedComments/threadedComment1.xml"/></Relationships>',
            ),
            (
                "xl/persons/person.xml",
                b'<?xml version="1.0"?><personList><person id="{P1}" displayName="Reviewer One"/></personList>',
            ),
            (
                "xl/threadedComments/threadedComment1.xml",
                b'<?xml version="1.0"?><ThreadedComments><threadedComment ref="A2" personId="{P1}"><text>Check unit</text></threadedComment></ThreadedComments>',
            ),
            (
                "xl/worksheets/sheet1.xml",
                b'<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                b'<cols><col min="2" max="3" hidden="1"/></cols>'
                b'<sheetData><row r="1" hidden="1"><c r="A1"><v>10</v></c><c r="B1"><v/></c></row>'
                b'<row r="2"><c r="A2" t="inlineStr"><is><t>Val</t></is></c></row></sheetData></worksheet>',
            ),
        ]
    )
    wb = extract_xlsx(threaded_xlsx)
    assert isinstance(wb, XlsxWorkbook)
    sh = wb.sheets[0]
    assert sh.hidden_rows == (1,)
    assert sh.hidden_columns == ("B", "C")
    assert len(sh.rows[0]) == 1  # Trailing empty B1 trimmed
    assert sh.comments[0].author == "Reviewer One"
    assert sh.comments[0].is_threaded is True
    assert sh.comments[0].text == "Check unit"


def test_pptx_slides_masters_charts_and_hop2(tmp_path: Path) -> None:
    # TF-46 rich slide features, stale app.xml, dangling sectionLst, hidden slide
    deck46 = extract_pptx(
        pptx_slides_hidden_labels_stale_meta(),
        options=PptxOptions(include_markdown=True),
    )
    assert isinstance(deck46, PptxDeck)
    assert deck46.outcome == "partial"
    assert deck46.computed_slide_count == 2
    assert deck46.metadata.declared.declared_slide_count == 14
    assert "stale_app_xml" in deck46.metadata.computed_notices
    assert "dangling_section_list" in deck46.metadata.computed_notices
    assert "underline_color_fill" in deck46.metadata.computed_notices
    assert deck46.slides[0].paired_icon_count == 1
    assert deck46.slides[1].is_hidden is True
    assert "Grouped Key Finding" in deck46.plain_reading_order
    assert "Speaker note context" in deck46.plain_reading_order
    assert "Hidden Appendix Slide" not in deck46.plain_reading_order
    assert "Master Confidential Chrome" not in deck46.plain_reading_order
    assert [g.code for g in deck46.gaps] == [
        "suppressed_hidden_slides",
        "unextracted_diagram_connectors",
    ]
    span_text = "".join(
        _slice_utf8(deck46.plain_reading_order, s.start, s.end)
        for s in deck46.text_spans
    )
    assert "[Slide " not in span_text
    assert "Grouped Key Finding" in span_text

    # TF-47 & TF-48 zero-slide master across modes
    deck47 = extract_pptx(
        pptx_zero_slide_master(),
        options=PptxOptions(
            allow_empty_static=True, escalation_policy="fail_on_unusable"
        ),
    )
    assert isinstance(deck47, PptxDeck)
    assert deck47.outcome == "usable"
    assert "EBRD Master Layout Header" in deck47.plain_reading_order

    fail48 = extract_pptx(
        pptx_zero_slide_master(),
        options=PptxOptions(
            allow_empty_static=False, escalation_policy="fail_on_unusable"
        ),
    )
    assert isinstance(fail48, PptxFailure)
    assert fail48.error_code == "empty_static"

    partial48 = extract_pptx(pptx_zero_slide_master())
    assert isinstance(partial48, PptxDeck)
    assert partial48.outcome == "partial"
    assert partial48.plain_reading_order == ""
    assert [g.code for g in partial48.gaps] == ["empty_static"]

    # TF-49 chart series, SmartArt gap, and Hop-2 chart1.xlsx pull
    pptx_file = tmp_path / "charts.pptx"
    pptx_file.write_bytes(pptx_chart_and_smartart())
    deck49 = extract_pptx(pptx_file)
    assert isinstance(deck49, PptxDeck)
    assert "Revenue Chart Slide" in deck49.plain_reading_order
    assert "125.5" in deck49.plain_reading_order
    assert deck49.slides[0].charts[0].categories == ("2025",)
    assert deck49.embeddings[0].locator == "ppt/embeddings/chart1.xlsx"
    assert {g.code for g in deck49.gaps} == {
        "unextracted_diagram_connectors",
        "embedded_document_not_expanded",
    }

    chart_xlsx = extract_pptx_embedding(
        pptx_file,
        locator="ppt/embeddings/chart1.xlsx",
        expected_sha256=deck49.embeddings[0].sha256,
    )
    assert isinstance(chart_xlsx, bytes)
    assert len(chart_xlsx) == deck49.embeddings[0].size_bytes

    bad_sha = extract_pptx_embedding(
        pptx_file, locator="ppt/embeddings/chart1.xlsx", expected_sha256="0" * 64
    )
    assert isinstance(bad_sha, PptxFailure)
    assert bad_sha.error_code == "sha256_mismatch"

    missing = extract_pptx_embedding(pptx_file, locator="ppt/embeddings/missing.xlsx")
    assert isinstance(missing, PptxFailure)
    assert missing.error_code == "artifact_not_found"


def test_pptx_security_and_wrong_formats() -> None:
    pptm = build_zip_bytes(
        [
            ("ppt/presentation.xml", b"<p:presentation/>"),
            ("ppt/vbaProject.bin", b"MACRO"),
        ]
    )
    for bad, expected in (
        (legacy_doc_ole2(), "disallowed_format"),
        (pptm, "disallowed_format"),
        (zip_general_multi(), "typed_target_mismatch"),
        (docx_embedded_xlsx(), "typed_target_mismatch"),
        (xlsx_swapped_book_a(), "typed_target_mismatch"),
        (build_gzip_bytes(pptx_zero_slide_master()), "typed_target_mismatch"),
        (b"", "corrupt_or_empty_document"),
    ):
        err = extract_pptx(bad)
        assert isinstance(err, PptxFailure)
        assert err.error_code == expected
        emb_err = extract_pptx_embedding(bad, locator="ppt/embeddings/a.xlsx")
        assert isinstance(emb_err, PptxFailure)
        assert emb_err.error_code == expected

    # Display label placeholder (sldNum) and native slide table (<a:tbl>)
    labelled = build_zip_bytes(
        [
            (
                "[Content_Types].xml",
                b'<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                b'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                b'<Default Extension="xml" ContentType="application/xml"/></Types>',
            ),
            (
                "ppt/presentation.xml",
                b'<?xml version="1.0"?><p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                b'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                b'<p:sldIdLst><p:sldId id="256" r:id="r1"/></p:sldIdLst></p:presentation>',
            ),
            (
                "ppt/_rels/presentation.xml.rels",
                b'<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                b'<Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide1.xml"/></Relationships>',
            ),
            (
                "ppt/slides/slide1.xml",
                b'<?xml version="1.0"?><p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                b'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><p:cSld><p:spTree>'
                b'<p:sp><p:nvSpPr><p:cNvPr id="1" name="SNum"/><p:cNvSpPr/><p:nvPr><p:ph type="sldNum"/></p:nvPr></p:nvSpPr>'
                b"<p:txBody><a:p><a:r><a:t>9</a:t></a:r></a:p></p:txBody></p:sp>"
                b"<p:graphicFrame><a:graphic><a:graphicData><a:tbl>"
                b"<a:tr><a:tc><a:txBody><a:p><a:r><a:t>ColA</a:t></a:r></a:p></a:txBody></a:tc>"
                b"<a:tc><a:txBody><a:p><a:r><a:t>42</a:t></a:r></a:p></a:txBody></a:tc></a:tr>"
                b"</a:tbl></a:graphicData></a:graphic></p:graphicFrame>"
                b"</p:spTree></p:cSld></p:sld>",
            ),
        ]
    )
    deck_lbl = extract_pptx(labelled)
    assert isinstance(deck_lbl, PptxDeck)
    assert deck_lbl.slides[0].index == 1
    assert deck_lbl.slides[0].display_label == "9"
    assert deck_lbl.slides[0].tables == ((("ColA", "42"),),)
    assert "ColA\t42" in deck_lbl.plain_reading_order


def test_pptx_wave_d_visual_reading_order_and_group_transforms() -> None:
    ct = (
        b'<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        b'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        b'<Default Extension="xml" ContentType="application/xml"/></Types>'
    )
    slide_xml = (
        b'<?xml version="1.0"?><p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
        b'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><p:cSld><p:spTree>'
        b"<p:sp><p:spPr><a:xfrm><a:off x='500000' y='800000'/></a:xfrm></p:spPr>"
        b"<p:txBody><a:p><a:r><a:t>Title Line</a:t></a:r></a:p></p:txBody></p:sp>"
        b"<p:sp><p:spPr><a:xfrm><a:off x='500000' y='6400000'/></a:xfrm></p:spPr>"
        b"<p:txBody><a:p><a:r><a:t>Footer Note</a:t></a:r></a:p></p:txBody></p:sp>"
        b"<p:grpSp><p:grpSpPr><a:xfrm><a:off x='500000' y='2400000'/><a:ext cx='4000000' cy='2000000'/>"
        b"<a:chOff x='0' y='0'/><a:chExt cx='2000000' cy='1000000'/></a:xfrm></p:grpSpPr>"
        b"<p:sp><p:spPr><a:xfrm><a:off x='1000000' y='100000'/></a:xfrm></p:spPr>"
        b"<p:txBody><a:p><a:r><a:t>Grouped Right</a:t></a:r></a:p></p:txBody></p:sp>"
        b"<p:sp><p:spPr><a:xfrm><a:off x='0' y='100000'/></a:xfrm></p:spPr>"
        b"<p:txBody><a:p><a:r><a:t>Grouped Left</a:t></a:r></a:p></p:txBody></p:sp>"
        b"</p:grpSp>"
        b"<p:sp><p:spPr><a:xfrm><a:off x='500000' y='4200000'/></a:xfrm></p:spPr>"
        b"<p:txBody><a:p><a:r><a:t>Card A Header</a:t></a:r></a:p></p:txBody></p:sp>"
        b"<p:sp><p:spPr><a:xfrm><a:off x='500000' y='4600000'/></a:xfrm></p:spPr>"
        b"<p:txBody><a:p><a:r><a:t>Card A Body</a:t></a:r></a:p></p:txBody></p:sp>"
        b"<p:sp><p:spPr><a:xfrm><a:off x='4500000' y='4200000'/></a:xfrm></p:spPr>"
        b"<p:txBody><a:p><a:r><a:t>Card B Header</a:t></a:r></a:p></p:txBody></p:sp>"
        b"<p:sp><p:spPr><a:xfrm><a:off x='4500000' y='4600000'/></a:xfrm></p:spPr>"
        b"<p:txBody><a:p><a:r><a:t>Card B Body</a:t></a:r></a:p></p:txBody></p:sp>"
        b"</p:spTree></p:cSld></p:sld>"
    )
    deck_bytes = build_zip_bytes(
        [
            ("[Content_Types].xml", ct),
            (
                "ppt/presentation.xml",
                b'<?xml version="1.0"?><p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                b'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                b'<p:sldIdLst><p:sldId id="256" r:id="r1"/></p:sldIdLst></p:presentation>',
            ),
            (
                "ppt/_rels/presentation.xml.rels",
                b'<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                b'<Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide1.xml"/></Relationships>',
            ),
            ("ppt/slides/slide1.xml", slide_xml),
        ]
    )
    deck = extract_pptx(deck_bytes)
    assert isinstance(deck, PptxDeck)
    assert deck.slides[0].body_blocks == (
        "Title Line",
        "Grouped Left",
        "Grouped Right",
        "Card A Header",
        "Card A Body",
        "Card B Header",
        "Card B Body",
        "Footer Note",
    )

    deck_4_3 = build_zip_bytes(
        [
            ("[Content_Types].xml", ct),
            (
                "ppt/presentation.xml",
                b'<?xml version="1.0"?><p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                b'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                b'<p:sldSz cx="9144000" cy="5143500"/>'
                b'<p:sldIdLst><p:sldId id="256" r:id="r1"/></p:sldIdLst></p:presentation>',
            ),
            (
                "ppt/_rels/presentation.xml.rels",
                b'<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                b'<Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide1.xml"/></Relationships>',
            ),
            (
                "ppt/slides/slide1.xml",
                b'<?xml version="1.0"?><p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                b'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><p:cSld><p:spTree>'
                b"<p:sp><p:spPr><a:xfrm><a:off x='500000' y='4500000'/></a:xfrm></p:spPr>"
                b"<p:txBody><a:p><a:r><a:t>Short Footer</a:t></a:r></a:p></p:txBody></p:sp>"
                b"<p:sp><p:spPr><a:xfrm><a:off x='500000' y='2000000'/></a:xfrm></p:spPr>"
                b"<p:txBody><a:p><a:r><a:t>Short Body</a:t></a:r></a:p></p:txBody></p:sp>"
                b"</p:spTree></p:cSld></p:sld>",
            ),
        ]
    )
    res_4_3 = extract_pptx(deck_4_3)
    assert isinstance(res_4_3, PptxDeck)
    assert res_4_3.slides[0].body_blocks == ("Short Body", "Short Footer")

    deck_nonfinite = build_zip_bytes(
        [
            ("[Content_Types].xml", ct),
            (
                "ppt/presentation.xml",
                b'<?xml version="1.0"?><p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                b'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                + f'<p:sldSz cx="9144000" cy="{"9" * 400}"/>'.encode()
                + b'<p:sldIdLst><p:sldId id="256" r:id="r1"/></p:sldIdLst></p:presentation>',
            ),
            (
                "ppt/_rels/presentation.xml.rels",
                b'<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                b'<Relationship Id="r1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide1.xml"/></Relationships>',
            ),
            (
                "ppt/slides/slide1.xml",
                b'<?xml version="1.0"?><p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                b'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><p:cSld><p:spTree>'
                b"<p:sp><p:spPr><a:xfrm><a:off x='nan' y='100'/></a:xfrm></p:spPr>"
                b"<p:txBody><a:p><a:r><a:t>NaN Shape</a:t></a:r></a:p></p:txBody></p:sp>"
                b"<p:sp><p:spPr><a:xfrm><a:off x='inf' y='200'/></a:xfrm></p:spPr>"
                b"<p:txBody><a:p><a:r><a:t>Inf Shape</a:t></a:r></a:p></p:txBody></p:sp>"
                b"<p:sp><p:spPr><a:xfrm><a:off x='500000' y='1000000'/></a:xfrm></p:spPr>"
                b"<p:txBody><a:p><a:r><a:t>Valid Shape</a:t></a:r></a:p></p:txBody></p:sp>"
                b"</p:spTree></p:cSld></p:sld>",
            ),
        ]
    )
    res_nf = extract_pptx(deck_nonfinite)
    assert isinstance(res_nf, PptxDeck)
    assert res_nf.slides[0].body_blocks == ("NaN Shape", "Inf Shape", "Valid Shape")


def test_docx_microscope_gridspan_cell_numpr_sup_and_pua() -> None:
    from tests.evaluation.fixtures.office import docx_microscope_gridspan_cell_numpr_sup

    doc = extract_docx(docx_microscope_gridspan_cell_numpr_sup())
    assert isinstance(doc, DocxDocument)
    assert len(doc.sections) == 1
    assert doc.sections[0].tables == (
        (
            ("", "Summary", "", ""),
            ("a)", "First item", "100", "200"),
            ("b)", "- Nested point", "150", "250"),
        ),
    )
    assert "Year 2020 2 and 3rd \u2022 clean" in doc.plain_reading_order
    assert "20202" not in doc.plain_reading_order
    assert "\uf0b7" not in doc.plain_reading_order
    assert "\ue003" not in doc.plain_reading_order

    w_ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    rel_ns = "http://schemas.openxmlformats.org/package/2006/relationships"
    num_rel = (
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering"
    )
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
        f'<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="{rel_ns}">'
        f'<Relationship Id="rNum" Type="{num_rel}" Target="numbering.xml"/></Relationships>'
    ).encode()
    numbering = (
        f'<w:numbering xmlns:w="{w_ns}">'
        '<w:abstractNum w:abstractNumId="1"><w:lvl w:ilvl="0">'
        '<w:start w:val="1"/><w:numFmt w:val="lowerLetter"/><w:lvlText w:val="%1)"/>'
        '</w:lvl></w:abstractNum><w:num w:numId="1"><w:abstractNumId w:val="1"/></w:num></w:numbering>'
    ).encode()
    doc_xml = (
        f'<w:document xmlns:w="{w_ns}"><w:body>'
        "<w:p><w:r><w:t>Ref 2020</w:t></w:r>"
        "<w:r><w:rPr><w:vertAlign w:val='superscript'/></w:rPr><w:t>1</w:t></w:r>"
        "<w:r><w:rPr><w:vertAlign w:val='superscript'/></w:rPr><w:t>2</w:t></w:r>"
        "<w:r><w:t xml:space='preserve'> and 2021</w:t></w:r>"
        "<w:ins><w:r><w:rPr><w:vertAlign w:val='superscript'/></w:rPr><w:t>3</w:t></w:r></w:ins></w:p>"
        "<w:tbl>"
        "<w:tr><w:tc><w:tcPr><w:vMerge w:val='restart'/></w:tcPr>"
        "<w:p><w:pPr><w:numPr><w:ilvl w:val='0'/><w:numId w:val='1'/></w:numPr></w:pPr></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>Row1</w:t></w:r></w:p></w:tc></w:tr>"
        "<w:tr><w:tc><w:tcPr><w:vMerge/></w:tcPr>"
        "<w:p><w:pPr><w:numPr><w:ilvl w:val='0'/><w:numId w:val='1'/></w:numPr></w:pPr></w:p></w:tc>"
        "<w:tc><w:p><w:pPr><w:numPr><w:ilvl w:val='0'/><w:numId w:val='1'/></w:numPr></w:pPr>"
        "<w:del><w:r><w:delText>Gone</w:delText></w:r></w:del></w:p></w:tc></w:tr>"
        "<w:tr><w:tc><w:p><w:pPr><w:numPr><w:ilvl w:val='0'/><w:numId w:val='1'/></w:numPr></w:pPr></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>Row3</w:t></w:r></w:p></w:tc></w:tr>"
        "</w:tbl></w:body></w:document>"
    ).encode()
    edge = extract_docx(
        build_zip_bytes(
            [
                ("[Content_Types].xml", ct),
                ("word/document.xml", doc_xml),
                ("word/_rels/document.xml.rels", rels),
                ("word/numbering.xml", numbering),
            ]
        )
    )
    assert isinstance(edge, DocxDocument)
    assert "Ref 2020 12 and 2021 3" in edge.plain_reading_order
    assert "2020 1 2" not in edge.plain_reading_order
    assert edge.sections[0].tables == ((("a)", "Row1"), ("", ""), ("b)", "Row3")),)
