"""Deterministic synthetic fixtures for encoding, compression, sniffing, and archives."""

from __future__ import annotations

import io
import stat
import struct
import tarfile
import zipfile
from collections.abc import Callable

from tests.evaluation.fixtures._containers import (
    FIXED_ZIP_TIME,
    build_gzip_bytes,
    build_zip_bytes,
    cached_fixture,
)
from tests.evaluation.fixtures.office import xlsx_boe_spot_curve_sparse_and_hidden
from tests.evaluation.fixtures.pdf import pdf_minimal_digital, pdf_owner_encrypted


def text_valid_utf8() -> bytes:
    """Clean UTF-8 plain text containing multi-byte currency symbols."""
    return "Regular UTF-8 notice: £125,000.00 principal — verified.\n".encode()


def text_invalid_utf8() -> bytes:
    """Plain text containing invalid UTF-8 sequences that must fail without U+FFFD."""
    return b"Valid prefix\n\x80\xffInvalid continuation bytes\n"


def text_binary_hint_404() -> bytes:
    """Plain-text HTTP error body sent with a binary hint (e.g. .pdf)."""
    return b"404 Not Found\nAccess Denied by Origin Firewall\n"


def html_utf16_spoof() -> bytes:
    """Un-BOMed UTF-16LE markup paired with an incompatible narrow 8-bit charset hint."""
    header = '<meta charset="us-ascii"><p>Spoofed UTF-16LE notice GBP 100</p>'
    return header.encode("utf-16-le")


def html_cp1252_fallback() -> bytes:
    """Valid Windows-1252 markup lacking UTF-8 validity and multi-byte NUL patterns."""
    return (
        b"<!doctype html><html><body>"
        b"<p>Dividend amount: \xa31.25 per share \x96 declared.</p>"
        b"</body></html>"
    )


def html_us_ascii_utf8_pound() -> bytes:
    """HTML declaring charset=us-ascii while embedding valid UTF-8 pound signs."""
    return (
        b'<!doctype html><html><head><meta charset="us-ascii"></head>'
        b"<body><p>Consolidated fee cap: \xc2\xa3250,000 per annum.</p></body></html>"
    )


def xml_doctype_reject() -> bytes:
    """Standalone generic XML carrying a forbidden DOCTYPE entity declaration."""
    return (
        b'<?xml version="1.0" encoding="utf-8"?>\n'
        b'<!DOCTYPE report [<!ENTITY secret "leak">]>\n'
        b"<ExtractivesReport><Item>&secret;</Item></ExtractivesReport>\n"
    )


def xml_valid_standalone() -> bytes:
    """Valid standalone generic XML without DOCTYPE for policy-disable checks."""
    return (
        b'<?xml version="1.0" encoding="utf-8"?>\n'
        b"<ExtractivesReport><Item>Revenue 100</Item></ExtractivesReport>\n"
    )


def xhtml_doctype_admit() -> bytes:
    """Valid XHTML iXBRL-style document starting with a benign HTML DOCTYPE prolog."""
    return (
        b"<!DOCTYPE html>\n"
        b'<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Filing</title></head>'
        b"<body><p>Admitted XHTML body 100.00</p></body></html>\n"
    )


def legacy_doc_ole2() -> bytes:
    """Legacy binary OLE2 compound document header (.doc, policy-disallowed)."""
    return b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + (b"\x00" * 504)


def macro_xlsm() -> bytes:
    """Macro-enabled .xlsm OOXML container carrying xl/vbaProject.bin."""
    return build_zip_bytes(
        [
            (
                "[Content_Types].xml",
                b'<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"></Types>',
            ),
            ("xl/workbook.xml", b'<?xml version="1.0"?><workbook/>'),
            ("xl/vbaProject.bin", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1MACRO"),
        ]
    )


def gz_single_html() -> bytes:
    """Single-stream gzip wrapper around valid HTML."""
    return build_gzip_bytes(html_us_ascii_utf8_pound(), filename="notice.html")


def gz_single_pdf() -> bytes:
    """Single-stream gzip wrapper around an owner-permissions-only encrypted PDF."""
    return build_gzip_bytes(pdf_owner_encrypted(), filename="report.pdf")


def gz_nested_double() -> bytes:
    """Nested gzip-inside-gzip payload that must fail Pass 2 wrapper limit."""
    return build_gzip_bytes(gz_single_html(), filename="nested.html.gz")


@cached_fixture
def gz_bomb_stream() -> bytes:
    """Compact gzip bomb expanding to 8 MiB of zeros."""
    return build_gzip_bytes(b"0" * (8 * 1024 * 1024), filename="bomb.txt")


def rar4_magic() -> bytes:
    """Minimal RAR4 signature payload."""
    return b"Rar!\x1a\x07\x00" + (b"\x00" * 32)


def rar5_magic() -> bytes:
    """Minimal RAR5 signature payload."""
    return b"Rar!\x1a\x07\x01\x00" + (b"\x00" * 32)


def tar_archive() -> bytes:
    """Minimal POSIX tar archive generated deterministically."""
    buf = io.BytesIO()
    content = b"Tar member content\n"
    with tarfile.open(fileobj=buf, mode="w") as tf:
        info = tarfile.TarInfo(name="notice.txt")
        info.size = len(content)
        info.mtime = 0
        tf.addfile(info, io.BytesIO(content))
    return buf.getvalue()


def gz_wrapping_rar() -> bytes:
    """Gzip stream wrapping a RAR5 archive (routes Pass 2 -> unsupported_archive)."""
    return build_gzip_bytes(rar5_magic(), filename="archive.rar")


def gz_wrapping_tar() -> bytes:
    """Gzip stream wrapping a tar archive (routes Pass 2 -> unsupported_archive)."""
    return build_gzip_bytes(tar_archive(), filename="bundle.tar")


def zip_general_multi() -> bytes:
    """Flat multi-file ZIP combining PDF and HTML documents."""
    return build_zip_bytes(
        [
            ("docs/announcement.html", html_us_ascii_utf8_pound()),
            ("docs/pricing.pdf", pdf_minimal_digital()),
        ]
    )


def zip_esef_canonical() -> bytes:
    """ESEF ZIP bundling META-INF catalog, canonical report XHTML, and viewer duplicate."""
    return build_zip_bytes(
        [
            ("META-INF/catalog.xml", b'<?xml version="1.0"?><catalog/>'),
            (
                "reports/company-T01.xhtml",
                b"<!DOCTYPE html><html><body><p>Canonical ESEF T01 Report</p></body></html>",
            ),
            (
                "reports/company_viewer.html",
                b"<!DOCTYPE html><html><body><p>Viewer Wrapper Copy</p></body></html>",
            ),
        ]
    )


def zip_zero_entry() -> bytes:
    """Syntactically valid ZIP archive containing zero member entries."""
    return build_zip_bytes([])


def zip_partial_encrypted() -> bytes:
    """Multi-file ZIP where one member carries bit-0 general-purpose encryption flag."""
    raw = bytearray(
        build_zip_bytes(
            [
                ("public.txt", b"Public note\n"),
                ("secret.txt", b"Encrypted note placeholder\n"),
            ],
            compress_type=zipfile.ZIP_STORED,
        )
    )
    marker = b"secret.txt"
    first = raw.find(marker)
    second = raw.find(marker, first + len(marker))
    # Set bit 0 (encrypted) in local file header (+6) and central directory (+8).
    local_hdr = raw.rfind(b"PK\x03\x04", 0, first)
    cd_hdr = raw.rfind(b"PK\x01\x02", 0, second)
    local_flags = struct.unpack_from("<H", raw, local_hdr + 6)[0] | 0x0001
    cd_flags = struct.unpack_from("<H", raw, cd_hdr + 8)[0] | 0x0001
    struct.pack_into("<H", raw, local_hdr + 6, local_flags)
    struct.pack_into("<H", raw, cd_hdr + 8, cd_flags)
    return bytes(raw)


def zip_traversal_path() -> bytes:
    """ZIP archive containing a parent-directory traversal member path."""
    return build_zip_bytes([("../escape.txt", b"traversal\n")])


def zip_symlink_entry() -> bytes:
    """ZIP archive containing a POSIX symlink member entry."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w") as archive:
        info = zipfile.ZipInfo(filename="link.txt", date_time=FIXED_ZIP_TIME)
        info.create_system = 3
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(info, b"/etc/passwd")
    return buf.getvalue()


def zip_case_collision() -> bytes:
    """ZIP archive containing two entries differing only by ASCII case."""
    return build_zip_bytes(
        [
            ("Report.xml", b"<Report>upper</Report>"),
            ("report.xml", b"<Report>lower</Report>"),
        ]
    )


@cached_fixture
def zip_forged_bomb() -> bytes:
    """ZIP whose headers claim 64 bytes while the DEFLATE stream expands to 2 MiB."""
    true_size = 2 * 1024 * 1024
    raw = bytearray(build_zip_bytes([("payload.txt", b"0" * true_size)]))
    local_hdr = raw.find(b"PK\x03\x04")
    cd_hdr = raw.find(b"PK\x01\x02")
    struct.pack_into("<I", raw, local_hdr + 22, 64)
    struct.pack_into("<I", raw, cd_hdr + 24, 64)
    return bytes(raw)


def zip_boe_gilt_multi_epoch() -> bytes:
    """market-data BoE multi-epoch ZIP wrapping prior and current gilt spot curve XLSX files."""
    current_xlsx = xlsx_boe_spot_curve_sparse_and_hidden()
    return build_zip_bytes(
        [
            ("glcnominalddata 2016 to 2024.xlsx", current_xlsx),
            ("glcnominalddata 2025 to present.xlsx", current_xlsx),
        ]
    )


def xml_ustreasury_odata_atom_feed() -> bytes:
    """market-data US Treasury OData Atom XML feed (UTF-8 BOM, 22 trading days x 13 tenors, m:null)."""
    entries: list[str] = []
    for day in range(1, 23):
        bc2 = (
            '<d:BC_2MONTH m:null="true"/>'
            if day == 2
            else "<d:BC_2MONTH>5.32</d:BC_2MONTH>"
        )
        entries.append(
            f'<entry><content type="application/xml"><m:properties>'
            f"<d:NEW_DATE>2025-01-{day:02d}T00:00:00</d:NEW_DATE>"
            f"<d:BC_1MONTH>5.34</d:BC_1MONTH>{bc2}<d:BC_3MONTH>5.30</d:BC_3MONTH>"
            f"<d:BC_4MONTH>5.25</d:BC_4MONTH><d:BC_6MONTH>5.15</d:BC_6MONTH>"
            f"<d:BC_1YEAR>4.80</d:BC_1YEAR><d:BC_2YEAR>4.35</d:BC_2YEAR>"
            f"<d:BC_3YEAR>4.30</d:BC_3YEAR><d:BC_5YEAR>4.38</d:BC_5YEAR>"
            f"<d:BC_7YEAR>4.48</d:BC_7YEAR><d:BC_10YEAR>4.57</d:BC_10YEAR>"
            f"<d:BC_20YEAR>4.86</d:BC_20YEAR><d:BC_30YEAR>4.78</d:BC_30YEAR>"
            f"</m:properties></content></entry>"
        )
    return (
        '\ufeff<?xml version="1.0" encoding="utf-8"?>'
        '<feed xmlns="http://www.w3.org/2005/Atom" '
        'xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices" '
        'xmlns:m="http://schemas.microsoft.com/ado/2007/08/dataservices/metadata">'
        + "".join(entries)
        + "</feed>\n"
    ).encode("utf-8")


def xml_ustreasury_empty_feed() -> bytes:
    """market-data US Treasury empty holiday-only Atom feed (zero entries)."""
    return (
        b'<?xml version="1.0" encoding="utf-8"?>\n'
        b'<feed xmlns="http://www.w3.org/2005/Atom"\n'
        b'      xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices"\n'
        b'      xmlns:m="http://schemas.microsoft.com/ado/2007/08/dataservices/metadata"/>\n'
    )


def xml_ustreasury_entity_bomb() -> bytes:
    """market-data T-29-01 XXE / billion-laughs entity-expansion Atom feed payload."""
    return (
        b'<?xml version="1.0" encoding="utf-8"?>\n'
        b'<!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;">]>\n'
        b'<feed xmlns="http://www.w3.org/2005/Atom"><entry>&lol2;</entry></feed>\n'
    )


def zip_adversarial_nul_filename() -> bytes:
    """Adversarial ZIP entry with embedded NUL byte in local/central filename."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zi = zipfile.ZipInfo("safeX.txt", date_time=FIXED_ZIP_TIME)
        zf.writestr(zi, b"payload")
    return buf.getvalue().replace(b"safeX.txt", b"safe\x00.txt")


def zip_adversarial_nfc_nfd_collision() -> bytes:
    """Adversarial ZIP archive with Unicode NFC vs NFD colliding member names."""
    return build_zip_bytes(
        [
            ("caf\u00e9.txt", b"nfc-payload"),
            ("cafe\u0301.txt", b"nfd-payload"),
        ]
    )


def zip_adversarial_posix_fifo() -> bytes:
    """Adversarial ZIP archive carrying a POSIX FIFO special-file entry mode."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zi = zipfile.ZipInfo("pipe.fifo", date_time=FIXED_ZIP_TIME)
        zi.create_system = 3
        zi.external_attr = (0o010644) << 16
        zf.writestr(zi, b"")
    return buf.getvalue()


@cached_fixture
def zip_adversarial_aggregate_ratio_bomb() -> bytes:
    """Adversarial ZIP with 4 x 950 KiB entries evading per-member 1 MiB ratio floor."""
    chunk = b"\x00" * (950 * 1024)
    return build_zip_bytes([(f"part_{i}.bin", chunk) for i in range(4)])


def zip_polyglot_stored_pdf() -> bytes:
    """Adversarial ZIP storing uncompressed %PDF-1.4 payload within first 1024 bytes."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as zf:
        zi = zipfile.ZipInfo("note.pdf", date_time=FIXED_ZIP_TIME)
        zf.writestr(zi, b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n")
    return buf.getvalue()


def text_mentions_pdf_header() -> bytes:
    """Adversarial plain UTF-8 prose quoting '%PDF-1.7' mid-line."""
    return b"Format notes: header begins with %PDF-1.7\nCANARY_PROSE_OK\n"


def xml_mixed_tail_comment_pdf_mention() -> bytes:
    """Adversarial XML with 5 KiB leading comment, mixed-content el.tail, and %PDF-1.7 text."""
    pad_comment = "<!-- " + ("C" * 5120) + " -->\n"
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        + pad_comment
        + "<doc><p>Alpha <b>Beta</b> Gamma</p><note>See %PDF-1.7 spec</note></doc>\n"
    ).encode("utf-8")


ARCHIVE_FIXTURES: dict[str, Callable[[], bytes]] = {
    "text_valid_utf8": text_valid_utf8,
    "text_invalid_utf8": text_invalid_utf8,
    "text_binary_hint_404": text_binary_hint_404,
    "html_utf16_spoof": html_utf16_spoof,
    "html_cp1252_fallback": html_cp1252_fallback,
    "html_us_ascii_utf8_pound": html_us_ascii_utf8_pound,
    "xml_doctype_reject": xml_doctype_reject,
    "xml_valid_standalone": xml_valid_standalone,
    "xhtml_doctype_admit": xhtml_doctype_admit,
    "legacy_doc_ole2": legacy_doc_ole2,
    "macro_xlsm": macro_xlsm,
    "gz_single_html": gz_single_html,
    "gz_single_pdf": gz_single_pdf,
    "gz_nested_double": gz_nested_double,
    "gz_bomb_stream": gz_bomb_stream,
    "gz_wrapping_rar": gz_wrapping_rar,
    "gz_wrapping_tar": gz_wrapping_tar,
    "zip_general_multi": zip_general_multi,
    "zip_esef_canonical": zip_esef_canonical,
    "zip_zero_entry": zip_zero_entry,
    "zip_partial_encrypted": zip_partial_encrypted,
    "zip_traversal_path": zip_traversal_path,
    "zip_symlink_entry": zip_symlink_entry,
    "zip_case_collision": zip_case_collision,
    "zip_forged_bomb": zip_forged_bomb,
    "zip_boe_gilt_multi_epoch": zip_boe_gilt_multi_epoch,
    "xml_ustreasury_odata_atom_feed": xml_ustreasury_odata_atom_feed,
    "xml_ustreasury_empty_feed": xml_ustreasury_empty_feed,
    "xml_ustreasury_entity_bomb": xml_ustreasury_entity_bomb,
    "zip_adversarial_nul_filename": zip_adversarial_nul_filename,
    "zip_adversarial_nfc_nfd_collision": zip_adversarial_nfc_nfd_collision,
    "zip_adversarial_posix_fifo": zip_adversarial_posix_fifo,
    "zip_adversarial_aggregate_ratio_bomb": zip_adversarial_aggregate_ratio_bomb,
    "zip_polyglot_stored_pdf": zip_polyglot_stored_pdf,
    "text_mentions_pdf_header": text_mentions_pdf_header,
    "xml_mixed_tail_comment_pdf_mention": xml_mixed_tail_comment_pdf_mention,
    "rar4_magic": rar4_magic,
    "rar5_magic": rar5_magic,
    "tar_archive": tar_archive,
}
