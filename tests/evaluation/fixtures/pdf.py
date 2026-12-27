"""Deterministic synthetic PDF 1.4 fixture builders covering fidelity and safety cases."""

from __future__ import annotations

import hashlib
import struct
import zlib
from collections.abc import Callable, Sequence

from tests.evaluation.fixtures._containers import cached_fixture

_PDF_PADDING = bytes.fromhex(
    "28bf4e5e4e758a4164004e56fffa01082e2e00b6d0683e802f0ca9fe6453697a"
)
_ENCRYPT_FILE_ID = b"doc-extract-ev01"

_TINY_GRAY_JPEG_HEX = (
    "ffd8ffe000104a46494600010101006000600000ffdb00430002010101010102"
    "0101010202020202040302020202050404030406050606060506060607090806"
    "0709070606080b08090a0a0a0a0a06080b0c0b0a0c090a0a0affc2000b080001"
    "000101011100ffc40014000100000000000000000000000000000000ffda0008"
    "0101000000017fffc400141001000000000000000000000000000000ffda0008"
    "0101000105027fffc400141001000000000000000000000000000000ffda0008"
    "010100063f027fffc400141001000000000000000000000000000000ffda0008"
    "010100013f217fffda00080101000000107fffc4001410010000000000000000"
    "000000000000ffda0008010100013f107fffd9"
)

_TINY_GRAY_JPEG = bytes.fromhex(_TINY_GRAY_JPEG_HEX)
_TINY_FLATE_PIXEL = zlib.compress(b"\x80", level=9)


def _pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_pdf(
    objects: Sequence[bytes],
    *,
    root_obj: int = 1,
    encrypt_obj: int | None = None,
    file_id: bytes | None = None,
) -> bytes:
    """Assemble valid PDF 1.4 bytes with exact object byte offsets and xref."""
    chunks: list[bytes] = [b"%PDF-1.4\n"]
    offsets: list[int] = [0]
    cursor = len(chunks[0])
    for index, body in enumerate(objects, start=1):
        entry = f"{index} 0 obj\n".encode("ascii") + body + b"\nendobj\n"
        offsets.append(cursor)
        chunks.append(entry)
        cursor += len(entry)
    xref_offset = cursor
    total_objs = len(objects) + 1
    xref_lines = [
        f"xref\n0 {total_objs}\n0000000000 65535 f \n".encode("ascii"),
        *(f"{offset:010d} 00000 n \n".encode("ascii") for offset in offsets[1:]),
    ]
    encrypt_entry = f"/Encrypt {encrypt_obj} 0 R" if encrypt_obj is not None else ""
    id_entry = f"/ID[<{file_id.hex()}><{file_id.hex()}>]" if file_id is not None else ""
    trailer = (
        f"trailer\n<</Size {total_objs}/Root {root_obj} 0 R{encrypt_entry}{id_entry}>>\n"
        f"startxref\n{xref_offset}\n%%EOF\n"
    ).encode("ascii")
    return b"".join([*chunks, *xref_lines, trailer])


def _rc4(key: bytes, data: bytes) -> bytes:
    s = list(range(256))
    j = 0
    for i in range(256):
        j = (j + s[i] + key[i % len(key)]) & 0xFF
        s[i], s[j] = s[j], s[i]
    out = bytearray(len(data))
    i = 0
    j = 0
    for idx, byte in enumerate(data):
        i = (i + 1) & 0xFF
        j = (j + s[i]) & 0xFF
        s[i], s[j] = s[j], s[i]
        out[idx] = byte ^ s[(s[i] + s[j]) & 0xFF]
    return bytes(out)


def _pad_pdf_pw(password: bytes) -> bytes:
    return (password + _PDF_PADDING)[:32]


def _build_encrypted_pdf(text: str, *, user_pw: bytes, owner_pw: bytes) -> bytes:
    """Build a deterministic ISO 32000-1 /V 1 /R 2 (40-bit RC4) encrypted PDF."""
    perm = -4
    owner_key = _rc4(
        hashlib.md5(_pad_pdf_pw(owner_pw or user_pw)).digest()[:5],
        _pad_pdf_pw(user_pw),
    )
    file_key = hashlib.md5(
        _pad_pdf_pw(user_pw) + owner_key + struct.pack("<i", perm) + _ENCRYPT_FILE_ID
    ).digest()[:5]
    user_key = _rc4(file_key, _PDF_PADDING)
    obj_key = hashlib.md5(file_key + (5).to_bytes(3, "little") + b"\x00\x00").digest()[
        :10
    ]
    encrypted_stream = _rc4(obj_key, _text_block([(72, 720, text)]))
    encrypt_dict = (
        f"<</Filter/Standard/V 1/R 2/Length 40/P {perm}"
        f"/O<{owner_key.hex()}>/U<{user_key.hex()}>>>"
    ).encode("ascii")
    objects: list[bytes] = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
        _font_obj(),
        _stream_obj(encrypted_stream),
        encrypt_dict,
    ]
    return build_pdf(objects, encrypt_obj=6, file_id=_ENCRYPT_FILE_ID)


def _font_obj() -> bytes:
    return b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"


def _stream_obj(content: bytes, *, extra_dict: str = "") -> bytes:
    header = f"<</Length {len(content)}{extra_dict}>>\nstream\n".encode("ascii")
    return header + content + b"\nendstream"


def _simple_page_pdf(
    content_stream: bytes,
    *,
    annots_ref: str = "",
    xobjects_ref: str = "",
    names_ref: str = "",
    extra_objs: Sequence[bytes] = (),
) -> bytes:
    resources = "/Font<</F1 4 0 R>>" + xobjects_ref
    page_dict = f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<<{resources}>>/Contents 5 0 R{annots_ref}>>"
    catalog = f"<</Type/Catalog/Pages 2 0 R{names_ref}>>".encode("ascii")
    base: list[bytes] = [
        catalog,
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        page_dict.encode("ascii"),
        _font_obj(),
        content_stream,
    ]
    return build_pdf([*base, *extra_objs])


def _text_block(lines: Sequence[tuple[int, int, str]]) -> bytes:
    ops = [b"BT /F1 11 Tf"]
    for x, y, text in lines:
        ops.append(f"1 0 0 1 {x} {y} Tm ({_pdf_escape(text)}) Tj".encode("latin-1"))
    ops.append(b"ET")
    return b"\n".join(ops)


def pdf_two_column_summary() -> bytes:
    """EBRD-style two-column SUMMARY OF THE NOTES keeping label-value pairs aligned."""
    stream = _text_block(
        [
            (72, 740, "PRICING SUPPLEMENT"),
            (72, 720, "SUMMARY OF THE NOTES"),
            (72, 690, "1 Specified Currency:"),
            (280, 690, "EUR"),
            (72, 670, "2 Aggregate Nominal Amount:"),
            (280, 670, "EUR 25,000,000"),
            (72, 650, "3 Issue Date:"),
            (280, 650, "1 August 2025"),
            (72, 630, "ISIN:"),
            (280, 630, "XS3030091329"),
        ]
    )
    return _simple_page_pdf(_stream_obj(stream))


def pdf_split_table_multipage() -> bytes:
    """Two-page PDF splitting one logical terms table across physical pages 1 and 2."""
    p1 = _stream_obj(
        _text_block(
            [
                (72, 740, "PROVISIONS RELATING TO REDEMPTION"),
                (72, 90, "23 Final Redemption Amount of each Note:"),
                (300, 90, "See Formula Note where the"),
            ]
        )
    )
    p2 = _stream_obj(
        _text_block(
            [
                (300, 740, "index applies to redemption amount"),
                (72, 710, "24 Early Redemption Amount:"),
                (300, 710, "100.00 per cent."),
            ]
        )
    )
    objects: list[bytes] = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R 4 0 R]/Count 2>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 5 0 R>>>>/Contents 6 0 R>>",
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 5 0 R>>>>/Contents 7 0 R>>",
        _font_obj(),
        p1,
        p2,
    ]
    return build_pdf(objects)


def pdf_zero_page_tiny() -> bytes:
    """Exact 69-byte degenerate PDF with zero pages matching funding-data tiny.pdf."""
    return b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"


def _image_xobject(
    data: bytes,
    *,
    width: int = 1,
    height: int = 1,
    filter_name: str,
) -> bytes:
    header = (
        f"<</Type/XObject/Subtype/Image/Width {width}/Height {height}"
        f"/ColorSpace/DeviceGray/BitsPerComponent 8/Filter/{filter_name}/Length {len(data)}>>\nstream\n"
    ).encode("ascii")
    return header + data + b"\nendstream"


def pdf_letterhead_scan() -> bytes:
    """Scanned PDF with small digital letterhead over a >=50% DCTDecode raster XObject."""
    content = (
        b"q 580 0 0 700 16 20 cm /Im1 Do Q\n"
        + _text_block([(72, 760, "Company Letterhead")])
        + b"\n"
    )
    img_obj = _image_xobject(_TINY_GRAY_JPEG, filter_name="DCTDecode")
    return _simple_page_pdf(
        _stream_obj(content),
        xobjects_ref="/XObject<</Im1 6 0 R>>",
        extra_objs=[img_obj],
    )


def pdf_inline_raster_formula() -> bytes:
    """Digital prospectus page with ~1.7% page-area inline raster SOFR formula image."""
    content = (
        _text_block(
            [
                (
                    72,
                    700,
                    "Compounded SOFR will be calculated by the Calculation Agent as follows:",
                ),
                (72, 600, "Where d means the number of calendar days."),
            ]
        )
        + b"\nq 190 0 0 43 72 640 cm /ImF1 Do Q\n"
    )
    img_obj = _image_xobject(_TINY_FLATE_PIXEL, filter_name="FlateDecode")
    return _simple_page_pdf(
        _stream_obj(content),
        xobjects_ref="/XObject<</ImF1 6 0 R>>",
        extra_objs=[img_obj],
    )


def pdf_strikeout_annotation() -> bytes:
    """Digital PDF with StrikeOut annotation crossing out 'UK ' in underlying bytes."""
    content = _text_block(
        [(72, 720, "UK MiFIR product governance / Eligible counterparties")]
    )
    annot = (
        b"<</Type/Annot/Subtype/StrikeOut/Rect[72 715 90 732]"
        b"/QuadPoints[72 732 90 732 72 715 90 715]/T(REVIEWER)/Subj(Cross-Out)>>"
    )
    return _simple_page_pdf(
        _stream_obj(content),
        annots_ref="/Annots[6 0 R]",
        extra_objs=[annot],
    )


def pdf_tiled_signatures() -> bytes:
    """Digital PDF page embedding 90 tiny signature strip placements of one XObject."""
    placements = [
        f"q 6 0 0 1 {72 + (i % 15) * 8} {120 + (i // 15) * 4} cm /ImSig Do Q".encode(
            "ascii"
        )
        for i in range(90)
    ]
    content = (
        _text_block([(72, 720, "Signed on behalf of the Issuer:")])
        + b"\n"
        + b"\n".join(placements)
    )
    img_obj = _image_xobject(_TINY_FLATE_PIXEL, filter_name="FlateDecode")
    return _simple_page_pdf(
        _stream_obj(content),
        xobjects_ref="/XObject<</ImSig 6 0 R>>",
        extra_objs=[img_obj],
    )


def pdf_subword_uri_links() -> bytes:
    """Digital PDF carrying 200 sub-word Link/URI annotations without splitting words."""
    content = _text_block(
        [(72, 720, "European Bank for Reconstruction and Development")]
    )
    link_refs = " ".join(f"{6 + i} 0 R" for i in range(200))
    annots = [
        (
            f"<</Type/Annot/Subtype/Link/Rect[{72 + i} 715 {73 + i} 730]"
            f"/A<</S/URI/URI(https://originmarkets.com/?tags=content_tag_{i:03d})>>>>"
        ).encode("ascii")
        for i in range(200)
    ]
    return _simple_page_pdf(
        _stream_obj(content),
        annots_ref=f"/Annots[{link_refs}]",
        extra_objs=annots,
    )


def pdf_disallowed_filter() -> bytes:
    """PDF using a disallowed custom stream filter that must fail closed."""
    content = _stream_obj(
        _text_block([(72, 720, "Hidden")]), extra_dict="/Filter/CustomBombDecode"
    )
    return _simple_page_pdf(content)


@cached_fixture
def pdf_flate_bomb_65mib() -> bytes:
    """PDF whose FlateDecode stream expands to 65 MiB (> 64 MiB decoded budget)."""
    compressed = zlib.compress(b" " * (65 * 1024 * 1024), level=1)
    content = _stream_obj(compressed, extra_dict="/Filter/FlateDecode")
    return _simple_page_pdf(content)


def pdf_embedded_attachment() -> bytes:
    """Digital PDF carrying a single-hop /EmbeddedFiles attachment descriptor."""
    content = _stream_obj(_text_block([(72, 720, "Base Pricing Supplement Document")]))
    filespec = b"<</Type/Filespec/F(terms.txt)/EF<</F 7 0 R>>>>"
    embedded = _stream_obj(b"Attached terms payload\n", extra_dict="/Type/EmbeddedFile")
    names_tree = b"<</EmbeddedFiles<</Names[(terms.txt) 6 0 R]>>>>"
    return _simple_page_pdf(
        content,
        names_ref="/Names 8 0 R",
        extra_objs=[filespec, embedded, names_tree],
    )


@cached_fixture
def pdf_scale_100p() -> bytes:
    """Deterministic 100-page digital PDF for throughput and memory scaling baselines."""
    page_objs: list[bytes] = []
    stream_objs: list[bytes] = []
    kids: list[str] = []
    first_page_id = 4
    first_stream_id = first_page_id + 100
    for idx in range(100):
        page_id = first_page_id + idx
        stream_id = first_stream_id + idx
        kids.append(f"{page_id} 0 R")
        page_objs.append(
            f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 3 0 R>>>>/Contents {stream_id} 0 R>>".encode(
                "ascii"
            )
        )
        rows = [
            (
                72,
                740 - r * 18,
                f"Page {idx + 1} Row {r + 1}: Amount {1000 + idx * 10 + r}.00 GBP",
            )
            for r in range(8)
        ]
        stream_objs.append(_stream_obj(_text_block(rows)))
    objects: list[bytes] = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        f"<</Type/Pages/Kids[{' '.join(kids)}]/Count 100>>".encode("ascii"),
        _font_obj(),
        *page_objs,
        *stream_objs,
    ]
    return build_pdf(objects)


def pdf_minimal_digital() -> bytes:
    """Clean 1-page valid digital PDF with exact xref/startxref offsets."""
    return _simple_page_pdf(
        _stream_obj(_text_block([(72, 720, "Minimal digital PDF body")]))
    )


def pdf_owner_encrypted() -> bytes:
    """Owner-permissions-only RC4 PDF unlockable with empty user password."""
    return _build_encrypted_pdf(
        "Owner-restricted disclosure text",
        user_pw=b"",
        owner_pw=b"owner-secret",
    )


def _two_page_pdf(
    p1_stream: bytes,
    p2_stream: bytes,
    *,
    p2_xobjects_ref: str = "",
    extra_objs: Sequence[bytes] = (),
) -> bytes:
    """Build a valid 2-page PDF with shared /F1 Helvetica font and optional p2 XObjects."""
    p2_resources = f"/Font<</F1 3 0 R>>{p2_xobjects_ref}"
    objects: list[bytes] = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[4 0 R 5 0 R]/Count 2>>",
        _font_obj(),
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 3 0 R>>>>/Contents 6 0 R>>",
        (
            f"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]"
            f"/Resources<<{p2_resources}>>/Contents 7 0 R>>"
        ).encode("ascii"),
        p1_stream,
        p2_stream,
        *extra_objs,
    ]
    return build_pdf(objects)


def pdf_annual_report_statements() -> bytes:
    """Two-page synthetic annual report carrying income statement and balance sheet figures."""
    p1 = _stream_obj(
        _text_block(
            [
                (72, 740, "ACME HOLDINGS PLC - ANNUAL REPORT 2025"),
                (72, 718, "Consolidated Income Statement"),
                (72, 700, "For the year ended 31 December 2025 (GBP m)"),
                (72, 672, "Line item"),
                (290, 672, "Note"),
                (370, 672, "2025"),
                (460, 672, "2024"),
                (72, 650, "Revenue"),
                (290, 650, "3"),
                (370, 650, "2,150.4"),
                (460, 650, "1,980.0"),
                (72, 632, "Cost of sales"),
                (370, 632, "(1,420.2)"),
                (460, 632, "(1,310.5)"),
                (72, 614, "Operating profit"),
                (370, 614, "580.2"),
                (460, 614, "490.8"),
                (72, 596, "Finance costs"),
                (290, 596, "6"),
                (370, 596, "(42.5)"),
                (460, 596, "(38.0)"),
                (72, 578, "Profit before tax"),
                (370, 578, "537.7"),
                (460, 578, "452.8"),
                (72, 560, "Basic earnings per share"),
                (290, 560, "8"),
                (370, 560, "42.5p"),
                (460, 560, "36.1p"),
            ]
        )
    )
    p2 = _stream_obj(
        _text_block(
            [
                (72, 740, "Consolidated Balance Sheet"),
                (72, 720, "As at 31 December 2025 (GBP m)"),
                (72, 692, "Line item"),
                (370, 692, "2025"),
                (460, 692, "2024"),
                (72, 670, "Total assets"),
                (370, 670, "4,812.0"),
                (460, 670, "4,530.5"),
                (72, 652, "Total liabilities"),
                (370, 652, "(2,910.4)"),
                (460, 652, "(2,825.0)"),
                (72, 634, "Net assets"),
                (370, 634, "1,901.6"),
                (460, 634, "1,705.5"),
            ]
        )
    )
    return _two_page_pdf(p1, p2)


def pdf_annual_report_figures_and_charts() -> bytes:
    """Two-page annual report with vector KPI bar-chart callouts (p1) and >=50% raster chart (p2)."""
    p1_content = (
        b"0.2 0.4 0.7 rg 90 480 40 90 re f 170 480 40 105 re f 250 480 40 120 re f 0 g\n"
        + _text_block(
            [
                (72, 740, "Figure 1: Revenue Bridge 2023-2025 (GBP m)"),
                (90, 460, "2023: 1,810"),
                (170, 460, "2024: 1,980"),
                (250, 460, "2025: 2,150"),
                (72, 420, "YoY growth: +8.6%"),
                (250, 420, "RoTE: 11.3%"),
            ]
        )
    )
    p2_content = (
        _text_block(
            [
                (72, 740, "Figure 2: Divisional Margin Trajectory"),
                (72, 718, "Embedded raster chart figure requiring visual review."),
            ]
        )
        + b"\nq 500 0 0 520 56 140 cm /ImChart Do Q\n"
    )
    img_obj = _image_xobject(_TINY_GRAY_JPEG, filter_name="DCTDecode")
    return _two_page_pdf(
        _stream_obj(p1_content),
        _stream_obj(p2_content),
        p2_xobjects_ref="/XObject<</ImChart 8 0 R>>",
        extra_objs=[img_obj],
    )


def pdf_issb_sustainability_report() -> bytes:
    """Two-page synthetic ISSB IFRS S1/S2 sustainability report with vector table & raster pathway."""
    p1 = _stream_obj(
        _text_block(
            [
                (72, 750, "SUSTAINABILITY AND CLIMATE REPORT 2025 - IFRS S1 & IFRS S2"),
                (72, 730, "Governance: Board Sustainability Committee"),
                (
                    72,
                    712,
                    "Executive remuneration linked to climate targets: 15% of 2025-2027 LTIP",
                ),
                (72, 686, "GHG Inventory (tCO2e, operational control, GHG Protocol)"),
                (72, 666, "Scope / Metric"),
                (370, 666, "2025"),
                (460, 666, "2024"),
                (72, 646, "Scope 1 direct emissions"),
                (370, 646, "14,250"),
                (460, 646, "15,800"),
                (72, 628, "Scope 2 location-based"),
                (370, 628, "38,400"),
                (460, 628, "42,100"),
                (72, 610, "Scope 2 market-based"),
                (370, 610, "4,120"),
                (460, 610, "6,350"),
                (72, 592, "Scope 3 Category 15 financed emissions"),
                (370, 592, "612,000"),
                (460, 592, "645,500"),
                (72, 574, "Total Scope 1, 2 (location-based) and 3"),
                (370, 574, "664,650"),
                (460, 574, "703,400"),
                (72, 546, "Internal carbon price: USD 95 / tCO2e"),
                (
                    72,
                    528,
                    "Climate transition capital deployment: GBP 185.0m (18.5% of CapEx)",
                ),
                (
                    72,
                    510,
                    "Assets vulnerable to transition risk: GBP 410.0m (9.2% of total assets)",
                ),
            ]
        )
    )
    p2_content = (
        _text_block(
            [
                (
                    72,
                    744,
                    "Net-zero target: 2050 (2019 base year: 780,000 tCO2e; 2030 interim: -50% gross Scope 1 and 2)",
                ),
                (
                    72,
                    724,
                    "Carbon credits: 0 retired in 2025; gross target excludes offsets",
                ),
                (
                    72,
                    704,
                    "Scenarios: IEA NZE 2050 (1.5C) and NGFS Delayed Transition (2.0C)",
                ),
                (72, 680, "Figure 1: Emissions Pathway 2019-2050"),
            ]
        )
        + b"\nq 500 0 0 520 56 140 cm /ImChart Do Q\n"
    )
    img_obj = _image_xobject(_TINY_GRAY_JPEG, filter_name="DCTDecode")
    return _two_page_pdf(
        p1,
        _stream_obj(p2_content),
        p2_xobjects_ref="/XObject<</ImChart 8 0 R>>",
        extra_objs=[img_obj],
    )


def pdf_user_locked() -> bytes:
    """User-password-locked RC4 PDF that must fail closed."""
    return _build_encrypted_pdf(
        "User-locked secret text",
        user_pw=b"user-secret",
        owner_pw=b"owner-secret",
    )


def pdf_kv_wrapped_and_stream_split() -> bytes:
    """funding-data EBRD regression: wrapped KV table, Word stream-split KV, and narrow-gap right-aligned numbers."""
    p1_entries = [
        (72, 740, "1 Issuer:"),
        (260, 740, "European Bank for Reconstruction and Development"),
        (260, 726, "with principal office at Five Bank Street London"),
        (260, 712, "acting under its Global Medium Term Note Programme"),
        (72, 692, "2 Specified Currency:"),
        (260, 692, "Sterling (GBP) payable in cleared funds in London"),
        (260, 678, "subject to the Settlement Disruption Event clause"),
        (260, 664, "set out in Annex A to this Pricing Supplement"),
        (72, 644, "3 Type of Note:"),
        (260, 644, "Fixed Rate Global Notes consolidated as one series"),
        (260, 630, "with the existing tranches issued in February 2025"),
        (260, 616, "and March 2025 under the same ISIN code"),
        (72, 596, "4 Issue Date:"),
        (260, 596, "1 April 2025 with accrued interest from February"),
        (260, 582, "calculated on an Actual/Actual ICMA day count"),
        (260, 568, "up to but excluding the stated Issue Date"),
        (72, 548, "5 Maturity Date:"),
        (260, 548, "19 October 2028 subject to Business Day Convention"),
        (260, 534, "for payment purposes only without interest adjustment"),
        (72, 514, "6 Form of Note:"),
        (260, 514, "Registered Global Note deposited with common depositary"),
        (260, 500, "for Euroclear Bank SA/NV and Clearstream Banking"),
    ]
    # Word-exported stream order: left-column labels emitted top-to-bottom BEFORE right-column values,
    # followed by a 3-column financial block with narrow (<22 pt) label-to-number gap and right-aligned numbers.
    p2_kv = _text_block(
        [
            (72, 740, "(b) Fixed Interest Dates:"),
            (72, 720, "(f) Business Day Convention:"),
            (72, 700, "17 Zero Coupon Notes:"),
            (72, 680, "18 Floating Rate Notes:"),
            (300, 740, "2 June and 2 December"),
            (300, 720, "Following Business Day Convention"),
            (300, 700, "Not Applicable"),
            (300, 680, "Not Applicable"),
        ]
    )
    p2_fin = (
        b"\nBT /F1 10 Tf "
        b"1 0 0 1 72 620 Tm (Metric) Tj 1 0 0 1 170 620 Tm (FY24) Tj 1 0 0 1 230 620 Tm (FY25) Tj "
        b"1 0 0 1 72 604 Tm (Revenue) Tj 1 0 0 1 169 604 Tm (1,234) Tj 1 0 0 1 229 604 Tm (1,456) Tj "
        b"1 0 0 1 72 588 Tm (Operating profit) Tj 1 0 0 1 156.5 588 Tm ((12,345)) Tj 1 0 0 1 216.5 588 Tm ((11,234)) Tj "
        b"1 0 0 1 72 572 Tm (Net income) Tj 1 0 0 1 183 572 Tm (85) Tj 1 0 0 1 243 572 Tm (92) Tj ET"
    )
    return _two_page_pdf(
        _stream_obj(_text_block(p1_entries)), _stream_obj(p2_kv + p2_fin)
    )


def pdf_justified_prose_and_strikeout_punct() -> bytes:
    """funding-data regression: justified prose wide gaps and StrikeOut quote+comma alignment."""
    stream = (
        b"BT /F1 10 Tf "
        b"1 0 0 1 72 740 Tm (UK MiFIR product governance) Tj "
        b'1 0 0 1 72 710 Tm (firm") Tj -1 Ts (,) Tj '
        b'0 Ts ( "manufacturer" or "distributor" for MiFIR.) Tj '
        b"1 0 0 1 72 680 Tm (The Notes) Tj 1 0 0 1 134 680 Tm (will constitute) Tj "
        b"1 0 0 1 214 680 Tm (intermediated securities) Tj "
        b"1 0 0 1 72 664 Tm (deposited with) Tj 1 0 0 1 154 664 Tm (the Intermediary) Tj "
        b"1 0 0 1 240 664 Tm (under Swiss law.) Tj "
        b"ET"
    )
    return build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R/Annots[6 0 R]>>",
            _font_obj(),
            _stream_obj(stream),
            b"<</Type/Annot/Subtype/StrikeOut/Rect[70 738 88 752]>>",
        ]
    )


def pdf_soft_hyphen_text_char() -> bytes:
    """funding-data regression: PDFium U+FFFE soft-hyphen sentinel normalized on fast (_append_frag) and char-assembled paths."""
    cmap = (
        b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
        b"/CMapType 2 def 1 begincodespacerange <0000> <FFFF> endcodespacerange\n"
        b"5 beginbfchar <0001> <004E> <0002> <006F> <0003> <006E> <0004> <FFFE> <0005> <0053> endbfchar\n"
        b"endcmap CMapName currentdict /CMap defineresource pop end end"
    )
    # Page 1: Type1 end-of-line hyphen emits U+FFFE in get_text_range with len == count_chars -> _append_frag fast path.
    p1_stream = _stream_obj(
        b"BT /F1 12 Tf 1 0 0 1 72 720 Tm (Non-) Tj 1 0 0 1 72 706 Tm (Syndicated) Tj ET"
    )
    # Page 2: Type0 <FFFE> + /StrikeOut forces _assemble_char_frags char-assembled path.
    p2_stream = _stream_obj(
        b"BT /F0 12 Tf 1 0 0 1 72 740 Tm <00010002> Tj "
        b"1 0 0 1 72 710 Tm <00010002000300040005> Tj ET"
    )
    return build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R 4 0 R]/Count 2>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 5 0 R>>>>/Contents 10 0 R>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F0 6 0 R>>>>/Contents 11 0 R/Annots[12 0 R]>>",
            _font_obj(),
            b"<</Type/Font/Subtype/Type0/BaseFont/Helvetica/Encoding/Identity-H/DescendantFonts[7 0 R]/ToUnicode 9 0 R>>",
            b"<</Type/Font/Subtype/CIDFontType2/BaseFont/Helvetica/CIDSystemInfo<</Registry(Adobe)/Ordering(Identity)/Supplement 0>>/FontDescriptor 8 0 R/W[0[500 500 500 500 500 500]]>>",
            b"<</Type/FontDescriptor/FontName/Helvetica/Flags 32/FontBBox[0 -200 1000 900]/ItalicAngle 0/Ascent 750/Descent -200/CapHeight 700/StemV 80>>",
            _stream_obj(cmap),
            p1_stream,
            p2_stream,
            b"<</Type/Annot/Subtype/StrikeOut/Rect[70 738 92 754]>>",
        ]
    )


def pdf_adversarial_mediabox_clipping_and_degenerate() -> bytes:
    """Adversarial PDF: page 1 clips text outside /MediaBox [0 0 612 792]; page 2 recovers degenerate /MediaBox [0 0 0 0]."""
    p1 = _stream_obj(
        _text_block(
            [
                (72, 720, "CANARY_INSIDE_MEDIABOX"),
                (800, 720, "SECRET_OUTSIDE_MEDIABOX"),
            ]
        )
    )
    p2 = _stream_obj(_text_block([(72, 720, "CANARY_ZERO_MEDIABOX")]))
    return build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R 4 0 R]/Count 2>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 5 0 R>>>>/Contents 6 0 R>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 0 0]/Resources<</Font<</F1 5 0 R>>>>/Contents 7 0 R>>",
            _font_obj(),
            p1,
            p2,
        ]
    )


def pdf_out_of_order_stream_and_multi_y() -> bytes:
    """Synthetic PDF: footer emitted first, header last, and vertically distinct rows sharing a stream block."""
    stream = (
        b"BT /F1 10 Tf "
        b"1 0 0 1 295 30 Tm (9) Tj "
        b"1 0 0 1 72 740 Tm (STATEMENT OF CHANGES) Tj "
        b"1 0 0 1 72 680 Tm (Alpha row) Tj 1 0 0 1 260 680 Tm (100.0) Tj "
        b"1 0 0 1 72 666 Tm (Beta row) Tj 1 0 0 1 260 666 Tm (200.0) Tj "
        b"1 0 0 1 72 652 Tm (Gamma row) Tj 1 0 0 1 260 652 Tm (300.0) Tj "
        b"1 0 0 1 72 700 Tm (Description) Tj 1 0 0 1 260 700 Tm (Amount) Tj "
        b"ET"
    )
    return build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(stream),
        ]
    )


def pdf_wrapped_kv_with_baseline_offset() -> bytes:
    """Synthetic EBRD-style KV table with wrapped keys, wrapped values, and slight baseline offset."""
    stream = (
        b"BT /F1 9 Tf "
        b"1 0 0 1 72 740 Tm (23) Tj 1 0 0 1 95 740 Tm ((a)) Tj "
        b"1 0 0 1 120 740 Tm (Final Redemption Amount per) Tj "
        b"1 0 0 1 300 743 Tm (100 per cent. per Specified Denomination,) Tj "
        b"1 0 0 1 120 728 Tm (Specified Denomination other) Tj "
        b"1 0 0 1 300 731 Tm (subject to Issuer option provisions above.) Tj "
        b"1 0 0 1 120 716 Tm (than Indexed or Formula Note) Tj "
        b"1 0 0 1 120 704 Tm (redemption amount:) Tj "
        b"1 0 0 1 95 680 Tm ((b)) Tj "
        b"1 0 0 1 120 680 Tm (Final Redemption Amount for) Tj "
        b"1 0 0 1 300 680 Tm (Not Applicable) Tj "
        b"1 0 0 1 120 668 Tm (Indexed Note:) Tj "
        b"1 0 0 1 72 642 Tm (24) Tj 1 0 0 1 120 642 Tm (Instalment Note:) Tj "
        b"1 0 0 1 300 642 Tm (Not Applicable) Tj "
        b"1 0 0 1 72 618 Tm (25) Tj 1 0 0 1 120 618 Tm (Early Redemption Amount:) Tj "
        b"1 0 0 1 300 618 Tm (Condition 5(d) applies) Tj "
        b"ET"
    )
    return build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(stream),
        ]
    )


def pdf_mixed_banner_and_multicolumn_bands() -> bytes:
    """Synthetic PDF: full-width header/footer around a 2-column prose body band."""
    lines = [
        (72, 760, "ANNUAL GOVERNANCE AND STRATEGY REPORT FULL WIDTH HEADER BANNER"),
        (72, 720, "Left column opens the operational review summary here."),
        (72, 706, "Left column continues describing cash generation now."),
        (72, 692, "Left column details capital allocation priorities well."),
        (72, 678, "Left column finishes the first section cleanly today."),
        (330, 720, "Right column begins the risk governance commentary."),
        (330, 706, "Right column covers audit committee oversight work."),
        (330, 692, "Right column notes compliance with listing standards."),
        (330, 678, "Right column closes the second section cleanly now."),
        (72, 620, "FULL WIDTH FOOTER DISCLAIMER LINE ACROSS THE BOTTOM OF PAGE"),
    ]
    return build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(
                b"BT /F1 8 Tf "
                + b" ".join(
                    f"1 0 0 1 {x} {y} Tm ({txt}) Tj".encode("ascii")
                    for x, y, txt in lines
                )
                + b" ET"
            ),
        ]
    )


def pdf_list_markers_justified_and_bare_heading() -> bytes:
    """Synthetic PDF: hanging-indent bullets/clauses and justified prose merge; bare numbered heading keeps tab."""
    stream = (
        b"BT /F1 9 Tf "
        b"1 0 0 1 72 740 Tm (4) Tj 1 0 0 1 115 740 Tm (REASONS FOR THE OFFER) Tj "
        b"1 0 0 1 72 716 Tm (4.) Tj 1 0 0 1 102 716 Tm (GRANT OF AWARDS) Tj "
        b"1 0 0 1 72 696 Tm (4.1) Tj 1 0 0 1 102 696 Tm (Subject to Dealing Restrictions the Committee may grant awards.) Tj "
        b"1 0 0 1 72 676 Tm ((a)) Tj 1 0 0 1 102 676 Tm (whether the Award is a Share Award or Option) Tj "
        b"1 0 0 1 72 652 Tm (-) Tj 1 0 0 1 92 652 Tm (Renewable energy projects such as solar generation.) Tj "
        b"1 0 0 1 72 630 Tm (Rehabilitation) Tj 1 0 0 1 170 630 Tm (of) Tj 1 0 0 1 220 630 Tm (transmission) Tj 1 0 0 1 324.9 630 Tm (networks) Tj "
        b"1 0 0 1 72 614 Tm (Modernisation) Tj 1 0 0 1 165 614 Tm (of) Tj 1 0 0 1 210 614 Tm (industrial) Tj 1 0 0 1 328.4 614 Tm (facilities) Tj "
        b"1 0 0 1 72 598 Tm (Construction) Tj 1 0 0 1 160 598 Tm (of) Tj 1 0 0 1 215 598 Tm (renewable) Tj 1 0 0 1 329.6 598 Tm (stations) Tj "
        b"1 0 0 1 72 582 Tm (Upgrading) Tj 1 0 0 1 155 582 Tm (of) Tj 1 0 0 1 218 582 Tm (storage) Tj 1 0 0 1 327.4 582 Tm (capacity) Tj "
        b"ET"
    )
    return build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(stream),
        ]
    )


def pdf_sparse_numeric_table_and_ordinal() -> bytes:
    """Synthetic PDF: 5-column numeric table with blank cells preserved and raised '3rd' ordinal kept inline."""
    stream = (
        b"BT /F1 10 Tf "
        b"1 0 0 1 72 740 Tm (This supplement \\(the 3) Tj "
        b"/F1 8 Tf 1 0 0 1 171.5 742 Tm (rd Supplementary Prospectus\\)) Tj "
        b"/F1 9 Tf "
        b"1 0 0 1 72 700 Tm (Security) Tj 1 0 0 1 220 700 Tm (Nominal) Tj "
        b"1 0 0 1 300 700 Tm (Cost) Tj 1 0 0 1 370 700 Tm (Fair Value) Tj 1 0 0 1 460 700 Tm (Weight) Tj "
        b"1 0 0 1 72 680 Tm (Alpha Loan) Tj 1 0 0 1 220 680 Tm (369.3) Tj "
        b"1 0 0 1 300 680 Tm (310.8) Tj 1 0 0 1 370 680 Tm (90.5) Tj 1 0 0 1 460 680 Tm (2.85%) Tj "
        b"1 0 0 1 72 664 Tm (Beta Bond) Tj 1 0 0 1 220 664 Tm (150.0) Tj "
        b"1 0 0 1 300 664 Tm (140.2) Tj 1 0 0 1 370 664 Tm (142.1) Tj 1 0 0 1 460 664 Tm (4.10%) Tj "
        b"1 0 0 1 72 648 Tm (Gamma Note) Tj 1 0 0 1 220 648 Tm (80.0) Tj "
        b"1 0 0 1 300 648 Tm (75.5) Tj 1 0 0 1 370 648 Tm (79.0) Tj 1 0 0 1 460 648 Tm (1.90%) Tj "
        b"1 0 0 1 72 632 Tm (Tech Equity) Tj "
        b"1 0 0 1 300 632 Tm (105.9) Tj 1 0 0 1 370 632 Tm (102.9) Tj 1 0 0 1 460 632 Tm (3.23%) Tj "
        b"1 0 0 1 72 616 Tm (Biotech Equity) Tj "
        b"1 0 0 1 300 616 Tm (125.1) Tj 1 0 0 1 370 616 Tm (33.8) Tj 1 0 0 1 460 616 Tm (1.07%) Tj "
        b"ET"
    )
    return build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(stream),
        ]
    )


def pdf_tight_gap_financial_table_and_sparse_cells() -> bytes:
    """Synthetic PDF: tight 7-9pt numeric column gaps, wide right-aligned label gap, and blank cells."""
    stream = (
        b"BT /F1 7 Tf "
        b"1 0 0 1 48 720 Tm (Sector) Tj "
        b"1 0 0 1 200 720 Tm (2024) Tj 1 0 0 1 232 720 Tm (2025) Tj "
        b"1 0 0 1 264 720 Tm (2026) Tj 1 0 0 1 296 720 Tm (Delta) Tj "
        b"1 0 0 1 48 706 Tm (Energy and water) Tj "
        b"1 0 0 1 196 706 Tm (17,010) Tj 1 0 0 1 228 706 Tm (20,915) Tj "
        b"1 0 0 1 260 706 Tm (20,757) Tj 1 0 0 1 298 706 Tm (5%) Tj "
        b"1 0 0 1 48 692 Tm (Power utilities) Tj "
        b"1 0 0 1 196 692 Tm (15,401) Tj 1 0 0 1 228 692 Tm (18,800) Tj "
        b"1 0 0 1 260 692 Tm (18,800) Tj 1 0 0 1 298 692 Tm (4%) Tj "
        b"1 0 0 1 48 678 Tm (Water utilities) Tj "
        b"1 0 0 1 200 678 Tm (1,503) Tj "
        b"1 0 0 1 264 678 Tm (1,957) Tj 1 0 0 1 298 678 Tm (2%) Tj "
        b"1 0 0 1 48 664 Tm (Metals and mining) Tj "
        b"1 0 0 1 200 664 Tm (1,210) Tj 1 0 0 1 232 664 Tm (1,450) Tj "
        b"1 0 0 1 264 664 Tm (1,620) Tj 1 0 0 1 298 664 Tm (3%) Tj "
        b"ET"
    )
    return build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(stream),
        ]
    )


def pdf_stacked_headers_wrapped_labels_and_boxed_grid() -> bytes:
    """Synthetic PDF: boxed vector-rule table plus stacked headers and wrapped row labels."""
    stream = (
        # Boxed 3-col x 2-row table (y=730, 690, 630; x=50, 210, 390, 530)
        b"0.5 w 50 730 m 530 730 l S 50 690 m 530 690 l S 50 630 m 530 630 l S "
        b"50 630 m 50 730 l S 210 630 m 210 730 l S 390 630 m 390 730 l S 530 630 m 530 730 l S "
        b"BT /F1 9 Tf "
        b"1 0 0 1 60 708 Tm (INDEX) Tj 1 0 0 1 220 708 Tm (CHANGE) Tj 1 0 0 1 400 714 Tm (EFFECTIVE DATE) Tj "
        b"1 0 0 1 400 700 Tm ((OPEN)) Tj "
        b"1 0 0 1 60 668 Tm (Europe All) Tj 1 0 0 1 60 652 Tm (Companies) Tj "
        b"1 0 0 1 220 668 Tm (Spin-off company) Tj 1 0 0 1 220 652 Tm (added to index) Tj "
        b"1 0 0 1 400 660 Tm (02-NOV-2026) Tj "
        # Borderless table with stacked header and wrapped two-line row label
        b"1 0 0 1 350 560 Tm (Share-based) Tj "
        b"1 0 0 1 210 546 Tm (Note) Tj 1 0 0 1 275 546 Tm (Retained) Tj 1 0 0 1 350 546 Tm (Reserve) Tj 1 0 0 1 430 546 Tm (Total) Tj "
        b"1 0 0 1 50 530 Tm (As of 1 January 2024) Tj 1 0 0 1 275 530 Tm (2,032.0) Tj 1 0 0 1 350 530 Tm (71.0) Tj 1 0 0 1 430 530 Tm (2,103.0) Tj "
        b"1 0 0 1 50 516 Tm (Profit and total comprehensive) Tj "
        b"1 0 0 1 50 504 Tm (income for the year) Tj 1 0 0 1 275 504 Tm (352.2) Tj 1 0 0 1 350 504 Tm (-) Tj 1 0 0 1 430 504 Tm (352.2) Tj "
        b"1 0 0 1 50 490 Tm (Cash dividends) Tj 1 0 0 1 210 490 Tm (12) Tj 1 0 0 1 275 490 Tm ((21.7)) Tj 1 0 0 1 350 490 Tm (-) Tj 1 0 0 1 430 490 Tm ((21.7)) Tj "
        b"ET"
    )
    return build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(stream),
        ]
    )


def pdf_rotated_270_horizontal_table_and_ortho_tabs() -> bytes:
    """Synthetic PDF: /Rotate 270 page with upright user-space table plus vertical margin tabs."""
    stream = (
        b"BT /F1 9 Tf "
        b"1 0 0 1 50 540 Tm (Year) Tj 1 0 0 1 180 540 Tm (2025) Tj 1 0 0 1 260 540 Tm (2026) Tj 1 0 0 1 340 540 Tm (2027) Tj "
        b"1 0 0 1 50 522 Tm (Mine Development) Tj 1 0 0 1 180 522 Tm (5.4) Tj 1 0 0 1 260 522 Tm (10.6) Tj 1 0 0 1 340 522 Tm (12.0) Tj "
        b"1 0 0 1 50 504 Tm (Mine Equipment) Tj 1 0 0 1 180 504 Tm (12.4) Tj 1 0 0 1 260 504 Tm (2.7) Tj 1 0 0 1 340 504 Tm (1.5) Tj "
        b"1 0 0 1 50 486 Tm (Infrastructure) Tj 1 0 0 1 180 486 Tm (2.9) Tj 1 0 0 1 260 486 Tm (8.4) Tj 1 0 0 1 340 486 Tm (3.2) Tj "
        # Vertical right-margin section tabs (baseline along -y, ang=90)
        b"0 -1 1 0 800 540 Tm (Strategic Report 01-73) Tj "
        b"0 -1 1 0 800 360 Tm (Financial Statements 74-120) Tj "
        b"ET"
    )
    return build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 842 595]/Rotate 270/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(stream),
        ]
    )


def pdf_broken_tounicode_cmap_mojibake() -> bytes:
    """Synthetic PDF: /Type0 /Identity-H font without /ToUnicode emitting C0 control-char mojibake."""
    # Emit 40 bytes of ASCII control codes (<01>..<19>) via unmapped Identity-H CIDFont.
    hex_codes = b"".join(f"{(i % 25) + 1:04x}".encode("ascii") for i in range(40))
    stream = (
        b"BT /F1 10 Tf 1 0 0 1 72 720 Tm (Readable Header Line) Tj "
        b"/F2 10 Tf 1 0 0 1 72 690 Tm <" + hex_codes + b"> Tj ET"
    )
    type0 = (
        b"<</Type/Font/Subtype/Type0/BaseFont/BrokenIdentity+Sans"
        b"/Encoding/Identity-H/DescendantFonts[7 0 R]>>"
    )
    cidfont = (
        b"<</Type/Font/Subtype/CIDFontType2/BaseFont/BrokenIdentity+Sans"
        b"/CIDSystemInfo<</Registry(Adobe)/Ordering(Identity)/Supplement 0>>"
        b"/DW 500>>"
    )
    return build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R/F2 6 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(stream),
            type0,
            cidfont,
        ]
    )


def pdf_sliced_inline_raster_letterhead() -> bytes:
    """Synthetic PDF: 10 distinct small /Image XObjects (<0.012 each) summing to >=0.012 union coverage."""
    cmds: list[bytes] = [
        b"BT /F1 10 Tf 1 0 0 1 72 720 Tm (Shareholder letter body text.) Tj ET"
    ]
    objs: list[bytes] = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
    ]
    xobj_refs: list[bytes] = []
    # Page area = 612*792 = 484,704 pt^2. Each 40x30 tile = 1,200 pt^2 (ratio=0.00248 < 0.012).
    # 10 non-overlapping tiles = 12,000 pt^2 (union ratio=0.02476 >= 0.012).
    for idx in range(10):
        obj_id = 6 + idx
        name = f"/Im{idx}"
        x = 50 + idx * 45
        cmds.append(f"q 40 0 0 30 {x} 745 cm {name} Do Q".encode("ascii"))
        xobj_refs.append(f"{name} {obj_id} 0 R".encode("ascii"))
    objs.append(
        b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>/XObject<<"
        + b" ".join(xobj_refs)
        + b">>>>/Contents 5 0 R>>"
    )
    objs.append(_font_obj())
    objs.append(_stream_obj(b"\n".join(cmds)))
    objs.extend(
        _image_xobject(bytes([idx * 20]), filter_name="FlateDecode")
        for idx in range(10)
    )
    return build_pdf(objs)


def pdf_subsection_gap_empty_column_table() -> bytes:
    """Synthetic PDF: 5-col financial table bridged by 20pt sub-section header with empty col 2."""
    stream = (
        b"BT /F1 9 Tf "
        b"1 0 0 1 48 730 Tm (Description) Tj 1 0 0 1 250 730 Tm (Nominal) Tj "
        b"1 0 0 1 320 730 Tm (Cost) Tj 1 0 0 1 390 730 Tm (Fair Value) Tj 1 0 0 1 470 730 Tm (% Assets) Tj "
        b"1 0 0 1 48 712 Tm (Senior Secured Loans) Tj 1 0 0 1 250 712 Tm (369.3) Tj "
        b"1 0 0 1 320 712 Tm (310.8) Tj 1 0 0 1 390 712 Tm (90.5) Tj 1 0 0 1 470 712 Tm (2.85%) Tj "
        # 20pt gap above sub-section header (breaks <=16pt heuristic if not bridged)
        b"1 0 0 1 48 683 Tm (Listed Stock) Tj "
        b"1 0 0 1 48 669 Tm (US Technology) Tj "
        b"1 0 0 1 320 669 Tm (105.9) Tj 1 0 0 1 390 669 Tm (102.9) Tj 1 0 0 1 470 669 Tm (3.23%) Tj "
        b"1 0 0 1 48 655 Tm (UK Biotechnology) Tj "
        b"1 0 0 1 320 655 Tm (125.1) Tj 1 0 0 1 390 655 Tm (33.8) Tj 1 0 0 1 470 655 Tm (1.07%) Tj "
        b"1 0 0 1 48 641 Tm (Norway Financials) Tj "
        b"1 0 0 1 320 641 Tm (20.4) Tj 1 0 0 1 390 641 Tm (16.1) Tj 1 0 0 1 470 641 Tm (0.51%) Tj "
        b"ET"
    )
    return build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(stream),
        ]
    )


def pdf_landscape_dual_table_total_gutter() -> bytes:
    """Synthetic PDF: landscape dual-table spread with Total column close to left panel."""
    rows_l = [
        ("External sales", "724", "381", "133", "15", "1,253"),
        ("Inter-segment", "12", "0", "0", "4", "16"),
        ("Total revenue", "736", "381", "133", "19", "1,269"),
        ("Operating profit", "210", "95", "40", "5", "350"),
        ("Segment EBITDA", "280", "120", "55", "8", "463"),
    ]
    rows_r = [
        ("Capital expenditure", "138", "43", "39", "8", "228"),
        ("Current assets", "29", "113", "53", "2", "197"),
        ("Non-current assets", "608", "139", "365", "47", "1,159"),
        ("Total assets", "775", "295", "457", "57", "1,584"),
        ("Total liabilities", "120", "88", "62", "14", "284"),
    ]
    # Left panel x: 40..405 (Total at 377..405, intra-gap to adj at 360->377 is 17pt).
    # Right panel x: 428..795 (alpha labels start at 428, true gutter 405->428 is 23pt).
    parts = [b"BT /F1 8 Tf "]
    parts.append(
        b"1 0 0 1 130 520 Tm (MineA) Tj 1 0 0 1 185 520 Tm (MineB) Tj "
        b"1 0 0 1 240 520 Tm (MineC) Tj 1 0 0 1 295 520 Tm (Other) Tj 1 0 0 1 377 520 Tm (Total) Tj "
        b"1 0 0 1 520 520 Tm (MineA) Tj 1 0 0 1 575 520 Tm (MineB) Tj "
        b"1 0 0 1 630 520 Tm (MineC) Tj 1 0 0 1 685 520 Tm (Other) Tj 1 0 0 1 760 520 Tm (Total) Tj "
    )
    for i, (rl, rr) in enumerate(zip(rows_l, rows_r, strict=True)):
        y = 500 - i * 16
        parts.append(
            f"1 0 0 1 40 {y} Tm ({rl[0]}) Tj "
            f"1 0 0 1 130 {y} Tm ({rl[1]}) Tj 1 0 0 1 185 {y} Tm ({rl[2]}) Tj "
            f"1 0 0 1 240 {y} Tm ({rl[3]}) Tj 1 0 0 1 295 {y} Tm ({rl[4]}) Tj "
            f"1 0 0 1 377 {y} Tm ({rl[5]}) Tj "
            f"1 0 0 1 428 {y} Tm ({rr[0]}) Tj "
            f"1 0 0 1 520 {y} Tm ({rr[1]}) Tj 1 0 0 1 575 {y} Tm ({rr[2]}) Tj "
            f"1 0 0 1 630 {y} Tm ({rr[3]}) Tj 1 0 0 1 685 {y} Tm ({rr[4]}) Tj "
            f"1 0 0 1 760 {y} Tm ({rr[5]}) Tj ".encode("ascii")
        )
    parts.append(b"ET")
    return build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 842 595]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(b"".join(parts)),
        ]
    )


def pdf_sidebar_next_to_year_table() -> bytes:
    """Synthetic PDF: ragged-right left sidebar beside a 7-year wide numeric returns table."""
    parts = [b"BT /F1 8 Tf "]
    sidebar = [
        (700, "NAV PERFORMANCE"),
        (672, "Global Fund NAV"),
        (644, "per Share"),
        (630, "Monthly performance in %"),
        (616, "net of fees and expenses"),
    ]
    for y, txt in sidebar:
        parts.append(f"1 0 0 1 25 {y} Tm ({txt}) Tj ".encode("ascii"))
    parts.append(
        b"1 0 0 1 146 714 Tm (USD) Tj 1 0 0 1 200 714 Tm (Jan) Tj 1 0 0 1 250 714 Tm (Feb) Tj "
        b"1 0 0 1 300 714 Tm (Mar) Tj 1 0 0 1 350 714 Tm (Apr) Tj 1 0 0 1 400 714 Tm (May) Tj "
        b"1 0 0 1 450 714 Tm (Jun) Tj 1 0 0 1 510 714 Tm (YTD) Tj "
    )
    for idx in range(7):
        y = 700 - idx * 14
        yr = 2014 + idx
        parts.append(
            f"1 0 0 1 146 {y} Tm ({yr}) Tj 1 0 0 1 200 {y} Tm (1.{idx}) Tj "
            f"1 0 0 1 250 {y} Tm (2.{idx}) Tj 1 0 0 1 300 {y} Tm (0.{idx}) Tj "
            f"1 0 0 1 350 {y} Tm (-0.{idx}) Tj 1 0 0 1 400 {y} Tm (1.5) Tj "
            f"1 0 0 1 450 {y} Tm (0.9) Tj 1 0 0 1 510 {y} Tm (5.{idx}) Tj ".encode(
                "ascii"
            )
        )
    parts.append(b"1 0 0 1 25 580 Tm (Footer disclaimer spanning full width) Tj ")
    parts.append(b"1 0 0 1 550 580 Tm (4) Tj ET")
    return build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(b"".join(parts)),
        ]
    )


def pdf_ebrd_kv_wave3_and_justified_prose() -> bytes:
    """Synthetic PDF: Wave-3 KV edge cases (offset value, paragraph break, justified key, Dealer:) plus prose."""
    stream = (
        b"BT /F1 8 Tf "
        # Full-width justified prose above table (gap ~5.5pt around split_x=296 must NOT split)
        b"1 0 0 1 72 752 Tm (Solely for the purposes of the manufacturer product approval) Tj "
        b"1 0 0 1 290 752 Tm (process and target market assessment completed here.) Tj "
        b"1 0 0 1 72 738 Tm (distribution of the Notes to eligible counterparties and) Tj "
        b"1 0 0 1 278 738 Tm (professional clients is appropriate in all channels.) Tj "
        # Item (a) with 15pt intra-cell right-column paragraph break
        b"1 0 0 1 117 704 Tm ((a)) Tj 1 0 0 1 151 704 Tm (Fixed Rate:) Tj "
        b"1 0 0 1 296 704 Tm (25.00 per cent. per annum payable annually.) Tj "
        b"1 0 0 1 296 683 Tm (For the avoidance of doubt, paid in USD.) Tj "
        # Item (e)/(f) vertical baseline offset (value 4pt below (e), 4.5pt above (f))
        b"1 0 0 1 117 654 Tm ((e)) Tj 1 0 0 1 151 654 Tm (Fixed Day Count Fraction:) Tj "
        b"1 0 0 1 296 643 Tm (Actual/Actual (ICMA)) Tj "
        b"1 0 0 1 117 636 Tm ((f)) Tj 1 0 0 1 151 636 Tm (Business Day Convention:) Tj "
        b"1 0 0 1 296 623 Tm (Modified Following Business Day Convention) Tj "
        # Item 27 justified split inside key ('names'   'and') and key wrapping below value ('Dealer:')
        b"1 0 0 1 83 590 Tm (27) Tj 1 0 0 1 118 590 Tm (If Syndicated, names) Tj "
        b"1 0 0 1 251 590 Tm (and) Tj 1 0 0 1 296 590 Tm (BNP Paribas) Tj "
        b"1 0 0 1 118 577 Tm (addresses of Managers or) Tj 1 0 0 1 296 577 Tm (16 rue des Italiens) Tj "
        b"1 0 0 1 118 564 Tm (address of the) Tj 1 0 0 1 296 567 Tm (75009 Paris) Tj "
        b"1 0 0 1 118 552 Tm (Dealer:) Tj "
        # Standard anchor rows establishing split_x=296
        b"1 0 0 1 83 520 Tm (28) Tj 1 0 0 1 118 520 Tm (Syndication Agreement:) Tj 1 0 0 1 296 520 Tm (Not Applicable) Tj "
        b"1 0 0 1 83 502 Tm (29) Tj 1 0 0 1 118 502 Tm (Stabilising Manager:) Tj 1 0 0 1 296 502 Tm (Not Applicable) Tj "
        b"ET"
    )
    return build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(stream),
        ]
    )


def pdf_justified_bullet_margin_tails() -> bytes:
    """Synthetic PDF: justified bullet lines flushing short lowercase prepositions to right margin."""
    stream = (
        b"BT /F1 9 Tf "
        b"1 0 0 1 310 700 Tm (-) Tj 1 0 0 1 329 700 Tm (Rehabilitation) Tj 1 0 0 1 495 700 Tm (of) Tj "
        b"1 0 0 1 329 686 Tm (transmission infrastructure) Tj 1 0 0 1 495 686 Tm (to) Tj "
        b"1 0 0 1 310 670 Tm (-) Tj 1 0 0 1 329 670 Tm (Modernisation) Tj 1 0 0 1 495 670 Tm (of) Tj "
        b"1 0 0 1 329 656 Tm (municipal water systems) Tj 1 0 0 1 495 656 Tm (to) Tj "
        b"1 0 0 1 329 642 Tm (improve drinking water quality and access) Tj "
        b"ET"
    )
    return build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(stream),
        ]
    )


def pdf_precutover_short_filter_aliases_and_xml_crypt() -> bytes:
    fl_data = zlib.compress(_text_block([(72, 720, "Short alias Flate 987,654")]))
    fl_stream = (
        f"<</Length {len(fl_data)}/Filter/Fl>>\nstream\n".encode("ascii")
        + fl_data
        + b"\nendstream"
    )
    xmp = b"<x:xmpmeta/>"
    xml_crypt = (
        f"<</Type/Metadata/Subtype/XML/Filter/Crypt/DecodeParms<</Name/Identity>>/Length {len(xmp)}>>\nstream\n".encode(
            "ascii"
        )
        + xmp
        + b"\nendstream"
    )
    return build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R/Metadata 6 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            fl_stream,
            xml_crypt,
        ]
    )


def pdf_microscope_cropbox_subfrags_table_barrier_sup() -> bytes:
    stream = (
        b"BT /F1 10 Tf "
        b"1 0 0 1 60 730 Tm (Subject to the terms of this circular, holders of ordinary shares may elect cash.) Tj "
        b"1 0 0 1 60 714 Tm (The board considered the proposal in year 2020) Tj "
        b"/F1 6 Tf 1 0 0 1 273 718 Tm (2) Tj "
        b"/F1 10 Tf 1 0 0 1 280 714 Tm (on the 3) Tj "
        b"/F1 6 Tf 1 0 0 1 317 718 Tm (rd) Tj "
        b"/F1 10 Tf 1 0 0 1 327 714 Tm (meeting date.) Tj "
        b"/F1 9 Tf "
        b"1 0 0 1 60 660 Tm (Division) Tj 1 0 0 1 255 660 Tm (2025) Tj 1 0 0 1 320 660 Tm (2024) Tj "
        b"1 0 0 1 385 660 Tm (2023) Tj 1 0 0 1 450 660 Tm (Change) Tj "
        b"1 0 0 1 60 644 Tm (North Region) Tj 1 0 0 1 255 644 Tm (19,150) Tj 1 0 0 1 320 644 Tm (18,240) Tj "
        b"1 0 0 1 385 644 Tm (17,110) Tj 1 0 0 1 450 644 Tm (5.0%) Tj "
        b"1 0 0 1 60 628 Tm (South Region) Tj 1 0 0 1 255 628 Tm (24,310) Tj 1 0 0 1 320 628 Tm (22,900) Tj "
        b"1 0 0 1 385 628 Tm (21,450) Tj 1 0 0 1 450 628 Tm (-%) Tj "
        b"1 0 0 1 60 612 Tm (Total Group) Tj 1 0 0 1 255 612 Tm (43,460) Tj 1 0 0 1 320 612 Tm (41,140) Tj "
        b"1 0 0 1 385 612 Tm (38,560) Tj 1 0 0 1 450 612 Tm (5.6%) Tj "
        b"/F1 9 Tf "
        b"1 0 0 1 60 540 Tm (Left narrative opens with context) Tj "
        b"1 0 0 1 60 526 Tm (and continues down the left side) Tj "
        b"1 0 0 1 60 512 Tm (for several consecutive lines here) Tj "
        b"1 0 0 1 60 498 Tm (before wrapping cleanly at the end.) Tj "
        b"1 0 0 1 320 540 Tm (Right narrative explains the basis) Tj "
        b"1 0 0 1 320 526 Tm (of preparation across both columns) Tj "
        b"1 0 0 1 320 512 Tm (without slicing the full-width table) Tj "
        b"1 0 0 1 320 498 Tm (that appears directly above it.) Tj "
        b"/F1 8 Tf "
        b"1 0 0 1 60 40 Tm (Annual Report and Accounts 2026) Tj "
        b"1 0 0 1 495 40 Tm (Page 14) Tj "
        b"ET"
    )
    return build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]/CropBox[10 10 602 782]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(stream),
        ]
    )


def pdf_wave4_spread_and_wide_table_integrity() -> bytes:
    spread = (
        b"BT /F1 9 Tf "
        b"1 0 0 1 40 760 Tm (Operating Summary) Tj "
        b"1 0 0 1 40 736 Tm (Segment) Tj 1 0 0 1 260 736 Tm (2025) Tj 1 0 0 1 340 736 Tm (2024) Tj 1 0 0 1 420 736 Tm (Change) Tj "
        b"1 0 0 1 40 718 Tm (North Division) Tj 1 0 0 1 260 718 Tm (1,428) Tj 1 0 0 1 340 718 Tm (1,314) Tj 1 0 0 1 420 718 Tm (8.7%) Tj "
        b"1 0 0 1 40 700 Tm (South Division) Tj 1 0 0 1 260 700 Tm (2,027) Tj 1 0 0 1 340 700 Tm (1,566) Tj 1 0 0 1 420 700 Tm (29.4%) Tj "
        b"1 0 0 1 40 682 Tm (Central Ops) Tj 1 0 0 1 260 682 Tm (540) Tj 1 0 0 1 340 682 Tm (510) Tj 1 0 0 1 420 682 Tm (5.9%) Tj "
        b"1 0 0 1 40 664 Tm (Total Profit) Tj 1 0 0 1 260 664 Tm (3,995) Tj 1 0 0 1 340 664 Tm (3,390) Tj 1 0 0 1 420 664 Tm (17.8%) Tj "
        b"1 0 0 1 650 760 Tm (Basis of Preparation) Tj "
        b"1 0 0 1 650 736 Tm (The consolidated accounts are prepared in accordance with) Tj "
        b"1 0 0 1 650 718 Tm (international accounting standards for the reporting year.) Tj "
        b"1 0 0 1 650 700 Tm (Management assessed liquidity across stress scenarios and) Tj "
        b"1 0 0 1 650 682 Tm (confirmed adequate headroom over the twelve month horizon.) Tj "
        b"1 0 0 1 650 664 Tm (No material uncertainties were identified by the directors.) Tj "
        b"1 0 0 1 650 646 Tm (All comparative figures follow consistent recognition rules.) Tj "
        b"ET"
    )
    portrait = (
        b"BT /F1 9 Tf "
        b"1 0 0 1 45 770 Tm (Subsidiary Directory) Tj "
        b"1 0 0 1 45 752 Tm (Entity Name) Tj 1 0 0 1 235 752 Tm (Class) Tj 1 0 0 1 285 752 Tm (Held) Tj 1 0 0 1 335 752 Tm (Registered Office) Tj "
        b"1 0 0 1 45 736 Tm (Alpha Holdings Limited) Tj 1 0 0 1 235 736 Tm (OS) Tj 1 0 0 1 285 736 Tm (100%) Tj 1 0 0 1 335 736 Tm (10 Bishopsgate, London EC2N 4BQ) Tj "
        b"1 0 0 1 45 720 Tm (Beta Services Limited) Tj 1 0 0 1 235 720 Tm (OS) Tj 1 0 0 1 285 720 Tm (100%) Tj 1 0 0 1 335 720 Tm (20 Moorgate, London EC2R 6DA) Tj "
        b"1 0 0 1 45 704 Tm (Gamma Capital Limited) Tj 1 0 0 1 235 704 Tm (OS) Tj 1 0 0 1 285 704 Tm (100%) Tj 1 0 0 1 335 704 Tm (30 Cannon Street, London EC4M 6XH) Tj "
        b"1 0 0 1 45 688 Tm (Delta Ventures Limited) Tj 1 0 0 1 235 688 Tm (LPI) Tj 1 0 0 1 285 688 Tm (75%) Tj 1 0 0 1 335 688 Tm (40 Bank Street, London E14 5NR) Tj "
        b"1 0 0 1 45 672 Tm (Epsilon Group Limited) Tj 1 0 0 1 235 672 Tm (OS) Tj 1 0 0 1 285 672 Tm (100%) Tj 1 0 0 1 335 672 Tm (50 Finsbury Square, London EC2A 1HD) Tj "
        b"1 0 0 1 45 620 Tm (For illustrative purposes, examples of how the consolidation affects shareholders are below.) Tj "
        b"1 0 0 1 60 595 Tm (Existing) Tj 1 0 0 1 230 595 Tm (New Shares) Tj 1 0 0 1 400 595 Tm (Proceeds) Tj "
        b"1 0 0 1 60 578 Tm (100) Tj 1 0 0 1 230 578 Tm (90) Tj 1 0 0 1 400 578 Tm (15.00) Tj "
        b"1 0 0 1 60 561 Tm (1,000) Tj 1 0 0 1 230 561 Tm (900) Tj 1 0 0 1 400 561 Tm (150.00) Tj "
        b"1 0 0 1 45 538 Tm (Although the number of shares will be reduced, each holder retains the exact same proportion.) Tj "
        b"1 0 0 1 45 40 Tm (Strategic report) Tj 1 0 0 1 180 40 Tm (Governance) Tj 1 0 0 1 320 40 Tm (Financials) Tj 1 0 0 1 510 40 Tm (283) Tj "
        b"ET"
    )
    return build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R 4 0 R]/Count 2>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 1191 842]/Resources<</Font<</F1 5 0 R>>>>/Contents 6 0 R>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 5 0 R>>>>/Contents 7 0 R>>",
            _font_obj(),
            _stream_obj(spread),
            _stream_obj(portrait),
        ]
    )


def pdf_wave4_dot_leaders_table() -> bytes:
    stream = (
        b"BT /F1 9 Tf "
        b"1 0 0 1 50 740 Tm (Line Item) Tj 1 0 0 1 340 740 Tm (2025) Tj 1 0 0 1 420 740 Tm (2024) Tj "
        b"1 0 0 1 50 722 Tm (Corrugated Packaging) Tj 1 0 0 1 200 722 Tm (.) Tj 1 0 0 1 220 722 Tm (.) Tj 1 0 0 1 240 722 Tm (.) Tj 1 0 0 1 260 722 Tm (.) Tj 1 0 0 1 340 722 Tm (47.9) Tj 1 0 0 1 420 722 Tm (41.2) Tj "
        b"1 0 0 1 50 704 Tm (Restructuring Costs) Tj 1 0 0 1 200 704 Tm (.) Tj 1 0 0 1 220 704 Tm (.) Tj 1 0 0 1 240 704 Tm (.) Tj 1 0 0 1 260 704 Tm (.) Tj 1 0 0 1 340 704 Tm (13.0) Tj 1 0 0 1 420 704 Tm (9.4) Tj "
        b"1 0 0 1 50 686 Tm (Total Segment Result) Tj 1 0 0 1 200 686 Tm (.) Tj 1 0 0 1 220 686 Tm (.) Tj 1 0 0 1 240 686 Tm (.) Tj 1 0 0 1 260 686 Tm (.) Tj 1 0 0 1 340 686 Tm (60.9) Tj 1 0 0 1 420 686 Tm (50.6) Tj "
        b"ET"
    )
    return build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 4 0 R>>>>/Contents 5 0 R>>",
            _font_obj(),
            _stream_obj(stream),
        ]
    )


def pdf_wave5_tight_subcols_wrapped_rows_and_units() -> bytes:
    p1 = (
        b"q 0.5 w "
        b"162 560 m 162 670 l S 194 560 m 194 670 l S 225 560 m 225 670 l S "
        b"256 560 m 256 670 l S 288 560 m 288 670 l S Q "
        b"BT /F1 9 Tf "
        b"1 0 0 1 45 705 Tm (Comparative disclosure (2024: $1.7 million) precedes the schedule.) Tj "
        b"1 0 0 1 45 660 Tm (Committee) Tj 1 0 0 1 120 660 Tm (Total) Tj "
        b"1 0 0 1 170 660 Tm (NO.) Tj 1 0 0 1 204 660 Tm (%) Tj "
        b"1 0 0 1 232 660 Tm (NO.) Tj 1 0 0 1 266 660 Tm (%) Tj "
        b"1 0 0 1 300 660 Tm (Male) Tj 1 0 0 1 345 660 Tm (Female) Tj "
        b"1 0 0 1 45 640 Tm (Group Board) Tj 1 0 0 1 125 640 Tm (12) Tj "
        b"1 0 0 1 175 640 Tm (2 Board members of diverse background) Tj "
        b"1 0 0 1 305 640 Tm (8) Tj 1 0 0 1 350 640 Tm (4) Tj "
        b"1 0 0 1 45 620 Tm (Group ExCo) Tj 1 0 0 1 125 620 Tm (10) Tj "
        b"1 0 0 1 218 620 Tm (n/a) Tj "
        b"1 0 0 1 305 620 Tm (9) Tj 1 0 0 1 350 620 Tm (1) Tj "
        b"1 0 0 1 45 600 Tm (Regional ExCo) Tj 1 0 0 1 125 600 Tm (11) Tj "
        b"1 0 0 1 175 600 Tm (3) Tj 1 0 0 1 199 600 Tm (27%) Tj "
        b"/F1 5 Tf 1 0 0 1 218 604 Tm (2) Tj /F1 9 Tf "
        b"1 0 0 1 236 600 Tm (8) Tj 1 0 0 1 262 600 Tm (73%) Tj "
        b"1 0 0 1 305 600 Tm (9) Tj 1 0 0 1 350 600 Tm (2) Tj "
        b"1 0 0 1 45 580 Tm (Division ExCo) Tj 1 0 0 1 125 580 Tm (10) Tj "
        b"1 0 0 1 218 580 Tm (n/a) Tj "
        b"1 0 0 1 305 580 Tm (6) Tj 1 0 0 1 350 580 Tm (4) Tj "
        b"1 0 0 1 45 562 Tm (2) Tj "
        b"1 0 0 1 60 562 Tm (In this context the footnote describes statutory reporting definitions across regional committees.) Tj "
        b"ET"
    )
    p2 = (
        b"BT /F1 8 Tf "
        b"1 0 0 1 40 740 Tm (Site Name) Tj 1 0 0 1 180 740 Tm (Town) Tj "
        b"1 0 0 1 260 740 Tm (Year) Tj 1 0 0 1 310 740 Tm (Area) Tj "
        b"1 0 0 1 370 740 Tm (Patients) Tj 1 0 0 1 430 740 Tm (Rent) Tj "
        b"1 0 0 1 40 724 Tm (Bonnyrigg Centre) Tj 1 0 0 1 180 724 Tm (Bonnyrigg) Tj "
        b"1 0 0 1 260 724 Tm (2005) Tj 1 0 0 1 310 724 Tm (4,083) Tj "
        b"1 0 0 1 370 724 Tm (22,977) Tj 1 0 0 1 430 724 Tm (97%) Tj "
        b"1 0 0 1 40 710 Tm (Buckshaw Clinic) Tj 1 0 0 1 180 710 Tm (Buckshaw) Tj "
        b"1 0 0 1 180 700 Tm (Village) Tj 1 0 0 1 260 700 Tm (2021) Tj "
        b"1 0 0 1 310 700 Tm (2,415) Tj 1 0 0 1 370 700 Tm (10,200) Tj "
        b"1 0 0 1 430 700 Tm (91%) Tj "
        b"1 0 0 1 40 684 Tm (Harrogate Clinic) Tj 1 0 0 1 180 684 Tm (Harrogate) Tj "
        b"1 0 0 1 260 684 Tm (2010) Tj 1 0 0 1 310 684 Tm (3,978) Tj "
        b"1 0 0 1 370 684 Tm (18,500) Tj 1 0 0 1 430 684 Tm (88%) Tj "
        b"1 0 0 1 40 668 Tm (Appendix C) Tj "
        b"1 0 0 1 40 652 Tm (Region) Tj 1 0 0 1 120 652 Tm (Count) Tj "
        b"1 0 0 1 165 652 Tm (Rent) Tj 1 0 0 1 210 652 Tm (WAULT) Tj "
        b"1 0 0 1 260 652 Tm (Floor) Tj 1 0 0 1 310 652 Tm (Value) Tj "
        b"1 0 0 1 360 652 Tm (Small) Tj 1 0 0 1 405 652 Tm (Mid) Tj "
        b"1 0 0 1 445 652 Tm (Large) Tj 1 0 0 1 495 652 Tm (Mega) Tj "
        b"1 0 0 1 40 638 Tm (North) Tj 1 0 0 1 120 638 Tm (140) Tj "
        b"1 0 0 1 165 638 Tm (35.1) Tj 1 0 0 1 210 638 Tm (11.6) Tj "
        b"1 0 0 1 260 638 Tm (163,707) Tj 1 0 0 1 310 638 Tm (602.0) Tj "
        b"1 0 0 1 360 638 Tm (8.4) Tj 1 0 0 1 405 638 Tm (260.9) Tj "
        b"1 0 0 1 445 638 Tm (137.2) Tj 1 0 0 1 495 638 Tm (195.5) Tj "
        b"1 0 0 1 40 624 Tm (Midlands) Tj 1 0 0 1 120 624 Tm (106) Tj "
        b"1 0 0 1 165 624 Tm (32.9) Tj 1 0 0 1 210 624 Tm (13.1) Tj "
        b"1 0 0 1 260 624 Tm (144,867) Tj 1 0 0 1 310 624 Tm (584.2) Tj "
        b"1 0 0 1 360 624 Tm (2.7) Tj 1 0 0 1 405 624 Tm (190.6) Tj "
        b"1 0 0 1 445 624 Tm (169.4) Tj 1 0 0 1 495 624 Tm (221.5) Tj "
        b"1 0 0 1 40 610 Tm (South) Tj 1 0 0 1 120 610 Tm (116) Tj "
        b"1 0 0 1 165 610 Tm (31.9) Tj 1 0 0 1 210 610 Tm (13.8) Tj "
        b"1 0 0 1 260 610 Tm (133,053) Tj 1 0 0 1 310 610 Tm (570.3) Tj "
        b"1 0 0 1 360 610 Tm (7.9) Tj 1 0 0 1 405 610 Tm (207.2) Tj "
        b"1 0 0 1 445 610 Tm (156.3) Tj 1 0 0 1 495 610 Tm (198.9) Tj "
        b"ET"
    )
    return build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R 4 0 R]/Count 2>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 5 0 R>>>>/Contents 6 0 R>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 5 0 R>>>>/Contents 7 0 R>>",
            _font_obj(),
            _stream_obj(p1),
            _stream_obj(p2),
        ]
    )


def pdf_wave5_asymmetric_spreads_and_glossary_panels() -> bytes:
    bs_lines = [
        b"BT /F1 8 Tf ",
        b"1 0 0 1 178 548 Tm (Consolidated Balance Sheet Assets) Tj "
        b"1 0 0 1 608 548 Tm (Consolidated Balance Sheet Equity) Tj "
        b"1 0 0 1 178 525 Tm (EURm) Tj 1 0 0 1 450 525 Tm (Notes) Tj "
        b"1 0 0 1 490 525 Tm (30 Sep 2025) Tj 1 0 0 1 552 525 Tm (30 Sep 2024) Tj "
        b"1 0 0 1 608 525 Tm (EURm) Tj 1 0 0 1 880 525 Tm (Notes) Tj "
        b"1 0 0 1 920 525 Tm (30 Sep 2025) Tj 1 0 0 1 982 525 Tm (30 Sep 2024) Tj ",
    ]
    left_bs = [
        ("Goodwill", "(12)", "2,970.6", "2,993.1"),
        ("Intangibles", "(13)", "507.6", "498.6"),
        ("Equipment", "(14)", "3,400.9", "3,159.3"),
        ("Lease assets", "(15)", "2,971.5", "3,009.2"),
        ("Receivables", "(16)", "131.6", "308.7"),
        ("Tax assets", "(17)", "17.2", "9.6"),
        ("Cash balance", "(18)", "812.0", "740.5"),
    ]
    right_bs = [
        ("Share capital", "(24)", "1,785.2", "1,099.4"),
        ("Capital reserve", "(25)", "6,085.9", "5,249.6"),
        ("Revenue reserve", "(26)", "-8,432.7", "-8,525.7"),
        ("Minority equity", "(27)", "787.3", "667.3"),
        ("Pension debt", "(28)", "568.2", "901.9"),
        ("Other debt", "(29)", "755.0", "763.6"),
        ("Trade payables", "(30)", "1,323.2", "1,665.5"),
        ("Accrued items", "(31)", "410.0", "390.0"),
        ("Tax payable", "(32)", "95.0", "88.0"),
        ("Total equity", "(33)", "3,377.1", "2,299.6"),
    ]
    for idx, (lbl, nt, v1, v2) in enumerate(left_bs):
        y = 505 - idx * 14
        bs_lines.append(
            f"1 0 0 1 178 {y} Tm ({lbl}) Tj 1 0 0 1 455 {y} Tm ({nt}) Tj "
            f"1 0 0 1 502 {y} Tm ({v1}) Tj 1 0 0 1 564 {y} Tm ({v2}) Tj ".encode(
                "ascii"
            )
        )
    for idx, (lbl, nt, v1, v2) in enumerate(right_bs):
        y = 505 - idx * 14
        bs_lines.append(
            f"1 0 0 1 608 {y} Tm ({lbl}) Tj 1 0 0 1 885 {y} Tm ({nt}) Tj "
            f"1 0 0 1 932 {y} Tm ({v1}) Tj 1 0 0 1 994 {y} Tm ({v2}) Tj ".encode(
                "ascii"
            )
        )
    bs_lines.append(b"ET")

    asym_lines = [
        b"BT /F1 8 Tf ",
        b"1 0 0 1 50 545 Tm (Finance review summary) Tj "
        b"1 0 0 1 305 545 Tm (Profit and margin summary) Tj "
        b"1 0 0 1 50 510 Tm (Regional Sales) Tj 1 0 0 1 150 510 Tm (FY25) Tj 1 0 0 1 215 510 Tm (Q425) Tj ",
        b"1 0 0 1 305 510 Tm (Profit and Margin) Tj 1 0 0 1 535 510 Tm (2025) Tj 1 0 0 1 700 510 Tm (2024) Tj ",
        b"1 0 0 1 495 496 Tm (IFRS) Tj 1 0 0 1 545 496 Tm (Adjustments) Tj 1 0 0 1 610 496 Tm (Adjusted) Tj "
        b"1 0 0 1 665 496 Tm (IFRS) Tj 1 0 0 1 715 496 Tm (Adjustments) Tj 1 0 0 1 775 496 Tm (Adjusted) Tj ",
    ]
    for idx, (reg, f1, f2) in enumerate(
        [
            ("EMEA", "9%", "7%"),
            ("North America", "6%", "4%"),
            ("Latin America", "3%", "2%"),
            ("Asia Pacific", "11%", "8%"),
            ("Total Region", "8%", "6%"),
            ("Core Sales", "7%", "5%"),
            ("Other Sales", "2%", "1%"),
        ]
    ):
        y = 480 - idx * 18
        asym_lines.append(
            f"1 0 0 1 50 {y} Tm ({reg}) Tj 1 0 0 1 150 {y} Tm ({f1}) Tj 1 0 0 1 215 {y} Tm ({f2}) Tj ".encode(
                "ascii"
            )
        )
    for idx, (m, a, b, c, d, e, f) in enumerate(
        [
            ("Sales", "1,699.4", "-", "1,699.4", "1,628.1", "-", "1,628.1"),
            ("Cost of sales", "(953.7)", "-", "(953.7)", "(894.2)", "-", "(894.2)"),
            ("Gross profit", "745.7", "-", "745.7", "733.9", "-", "733.9"),
            (
                "Operating profit",
                "110.1",
                "(185.2)",
                "295.3",
                "227.5",
                "(52.2)",
                "279.7",
            ),
            ("Finance cost", "(29.5)", "-", "(29.5)", "(20.0)", "-", "(20.0)"),
            (
                "Profit before tax",
                "80.6",
                "(185.2)",
                "265.8",
                "207.5",
                "(52.2)",
                "259.7",
            ),
            (
                "Profit after tax",
                "64.7",
                "(142.0)",
                "206.7",
                "159.6",
                "(40.6)",
                "200.2",
            ),
            ("Net margin", "3.8%", "-8.4%", "12.2%", "9.8%", "-2.5%", "12.3%"),
        ]
    ):
        y = 474 - idx * 15
        asym_lines.append(
            f"1 0 0 1 305 {y} Tm ({m}) Tj 1 0 0 1 495 {y} Tm ({a}) Tj "
            f"1 0 0 1 555 {y} Tm ({b}) Tj 1 0 0 1 610 {y} Tm ({c}) Tj "
            f"1 0 0 1 665 {y} Tm ({d}) Tj 1 0 0 1 725 {y} Tm ({e}) Tj "
            f"1 0 0 1 775 {y} Tm ({f}) Tj ".encode("ascii")
        )
    asym_lines.append(b"ET")

    rep_lines = [
        b"BT /F1 8 Tf ",
        b"1 0 0 1 64 740 Tm (S/No) Tj 1 0 0 1 92 740 Tm (Beneficiary) Tj "
        b"1 0 0 1 233 740 Tm (S/No) Tj 1 0 0 1 261 740 Tm (Beneficiary) Tj "
        b"1 0 0 1 402 740 Tm (S/No) Tj 1 0 0 1 430 740 Tm (Beneficiary) Tj ",
    ]
    for idx in range(8):
        y = 724 - idx * 14
        rep_lines.append(
            f"1 0 0 1 64 {y} Tm ({101 + idx}) Tj 1 0 0 1 92 {y} Tm (Holder Alpha {idx}) Tj "
            f"1 0 0 1 233 {y} Tm ({201 + idx}) Tj 1 0 0 1 261 {y} Tm (Holder Beta {idx}) Tj "
            f"1 0 0 1 402 {y} Tm ({301 + idx}) Tj 1 0 0 1 430 {y} Tm (Holder Gamma {idx}) Tj ".encode(
                "ascii"
            )
        )
    rep_lines.append(b"ET")

    return build_pdf(
        [
            b"<</Type/Catalog/Pages 2 0 R>>",
            b"<</Type/Pages/Kids[3 0 R 4 0 R 5 0 R]/Count 3>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 1058 595]/Resources<</Font<</F1 6 0 R>>>>/Contents 7 0 R>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 842 595]/Resources<</Font<</F1 6 0 R>>>>/Contents 8 0 R>>",
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Resources<</Font<</F1 6 0 R>>>>/Contents 9 0 R>>",
            _font_obj(),
            _stream_obj(b"".join(bs_lines)),
            _stream_obj(b"".join(asym_lines)),
            _stream_obj(b"".join(rep_lines)),
        ]
    )


PDF_FIXTURES: dict[str, Callable[[], bytes]] = {
    "pdf_two_column_summary": pdf_two_column_summary,
    "pdf_split_table_multipage": pdf_split_table_multipage,
    "pdf_zero_page_tiny": pdf_zero_page_tiny,
    "pdf_letterhead_scan": pdf_letterhead_scan,
    "pdf_inline_raster_formula": pdf_inline_raster_formula,
    "pdf_strikeout_annotation": pdf_strikeout_annotation,
    "pdf_tiled_signatures": pdf_tiled_signatures,
    "pdf_subword_uri_links": pdf_subword_uri_links,
    "pdf_disallowed_filter": pdf_disallowed_filter,
    "pdf_flate_bomb_65mib": pdf_flate_bomb_65mib,
    "pdf_embedded_attachment": pdf_embedded_attachment,
    "pdf_scale_100p": pdf_scale_100p,
    "pdf_minimal_digital": pdf_minimal_digital,
    "pdf_owner_encrypted": pdf_owner_encrypted,
    "pdf_user_locked": pdf_user_locked,
    "pdf_annual_report_statements": pdf_annual_report_statements,
    "pdf_annual_report_figures_and_charts": pdf_annual_report_figures_and_charts,
    "pdf_issb_sustainability_report": pdf_issb_sustainability_report,
    "pdf_kv_wrapped_and_stream_split": pdf_kv_wrapped_and_stream_split,
    "pdf_justified_prose_and_strikeout_punct": pdf_justified_prose_and_strikeout_punct,
    "pdf_soft_hyphen_text_char": pdf_soft_hyphen_text_char,
    "pdf_adversarial_mediabox_clipping_and_degenerate": pdf_adversarial_mediabox_clipping_and_degenerate,
    "pdf_out_of_order_stream_and_multi_y": pdf_out_of_order_stream_and_multi_y,
    "pdf_wrapped_kv_with_baseline_offset": pdf_wrapped_kv_with_baseline_offset,
    "pdf_mixed_banner_and_multicolumn_bands": pdf_mixed_banner_and_multicolumn_bands,
    "pdf_list_markers_justified_and_bare_heading": pdf_list_markers_justified_and_bare_heading,
    "pdf_sparse_numeric_table_and_ordinal": pdf_sparse_numeric_table_and_ordinal,
    "pdf_tight_gap_financial_table_and_sparse_cells": pdf_tight_gap_financial_table_and_sparse_cells,
    "pdf_stacked_headers_wrapped_labels_and_boxed_grid": pdf_stacked_headers_wrapped_labels_and_boxed_grid,
    "pdf_rotated_270_horizontal_table_and_ortho_tabs": pdf_rotated_270_horizontal_table_and_ortho_tabs,
    "pdf_broken_tounicode_cmap_mojibake": pdf_broken_tounicode_cmap_mojibake,
    "pdf_sliced_inline_raster_letterhead": pdf_sliced_inline_raster_letterhead,
    "pdf_subsection_gap_empty_column_table": pdf_subsection_gap_empty_column_table,
    "pdf_landscape_dual_table_total_gutter": pdf_landscape_dual_table_total_gutter,
    "pdf_sidebar_next_to_year_table": pdf_sidebar_next_to_year_table,
    "pdf_ebrd_kv_wave3_and_justified_prose": pdf_ebrd_kv_wave3_and_justified_prose,
    "pdf_justified_bullet_margin_tails": pdf_justified_bullet_margin_tails,
    "pdf_precutover_short_filter_aliases_and_xml_crypt": pdf_precutover_short_filter_aliases_and_xml_crypt,
    "pdf_microscope_cropbox_subfrags_table_barrier_sup": pdf_microscope_cropbox_subfrags_table_barrier_sup,
    "pdf_wave4_spread_and_wide_table_integrity": pdf_wave4_spread_and_wide_table_integrity,
    "pdf_wave4_dot_leaders_table": pdf_wave4_dot_leaders_table,
    "pdf_wave5_tight_subcols_wrapped_rows_and_units": pdf_wave5_tight_subcols_wrapped_rows_and_units,
    "pdf_wave5_asymmetric_spreads_and_glossary_panels": pdf_wave5_asymmetric_spreads_and_glossary_panels,
}
