"""Wave 1 tests for ``doc_extract._security`` helpers and import isolation."""

from __future__ import annotations

import ast
import hashlib
import io
import os
import struct
import subprocess
import sys
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from lxml import etree

from doc_extract._security.error import SecurityError
from doc_extract._security.fs import open_regular_source
from doc_extract._security.xml import (
    create_hardened_xml_parser,
    iterparse_xml_stream,
    scan_prolog_for_doctype,
)
from doc_extract._security.zip import (
    ZipLimits,
    classify_pk_container,
    normalize_and_validate_entries,
    normalize_entry_name,
    read_verified_zip_member,
    stream_entry_verified,
)
from doc_extract.sniff import SniffFailure, sniff_format
from tests.evaluation.fixtures._containers import build_zip_bytes
from tests.evaluation.fixtures.archives import (
    macro_xlsm,
    xml_doctype_reject,
    zip_case_collision,
    zip_esef_canonical,
    zip_forged_bomb,
    zip_partial_encrypted,
    zip_symlink_entry,
    zip_traversal_path,
)
from tests.evaluation.fixtures.office import (
    docx_xxe_doctype,
    docx_zip_bomb_17mib,
    xlsx_xxe_doctype,
)

SRC_PKG = Path(__file__).resolve().parents[1] / "src" / "doc_extract"


def _check_no_lxml_import(target: str) -> tuple[str, subprocess.CompletedProcess[str]]:
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            f"import {target}, sys; assert 'lxml' not in sys.modules",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    return target, proc


def test_security_init_and_lazy_import_isolation() -> None:
    """Importing fs, zip, unwrap, or sniff must never load lxml."""
    targets = (
        "doc_extract._security",
        "doc_extract._security.error",
        "doc_extract._security.fs",
        "doc_extract._security.zip",
        "doc_extract.unwrap",
        "doc_extract.sniff",
    )
    with ThreadPoolExecutor(max_workers=len(targets)) as pool:
        results = list(pool.map(_check_no_lxml_import, targets))
    for target, proc in results:
        assert proc.returncode == 0, f"{target} loaded lxml: {proc.stderr}"


def test_wave1_ast_import_isolation() -> None:
    """Verify strict downward-only import graph across Wave 1 modules."""
    sec_init = SRC_PKG / "_security" / "__init__.py"
    init_tree = ast.parse(sec_init.read_text())
    init_imports = [
        node
        for node in ast.walk(init_tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        and not (isinstance(node, ast.ImportFrom) and node.module == "__future__")
    ]
    assert init_imports == []

    allowed_local_deps: dict[str, set[str]] = {
        "error": set(),
        "fs": {"error"},
        "zip": {"error", "fs"},
        "xml": {"error"},
    }
    for mod_name, allowed in allowed_local_deps.items():
        tree = ast.parse((SRC_PKG / "_security" / f"{mod_name}.py").read_text())
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.ImportFrom)
                and node.module
                and "doc_extract" in node.module
            ):
                assert node.module.startswith("doc_extract._security."), node.module
                sub = node.module.removeprefix("doc_extract._security.")
                assert sub in allowed, f"_security.{mod_name} imported {node.module}"
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith("doc_extract"), alias.name
                    if mod_name != "xml":
                        assert not alias.name.startswith("lxml"), alias.name

    unwrap_text = (SRC_PKG / "unwrap.py").read_text()
    sniff_text = (SRC_PKG / "sniff.py").read_text()
    assert "doc_extract.sniff" not in unwrap_text
    assert "doc_extract.unwrap" not in sniff_text
    assert "lxml" not in unwrap_text
    assert "lxml" not in sniff_text


def test_fs_rejects_symlinks_directories_fifos_missing_and_nul(tmp_path: Path) -> None:
    regular = tmp_path / "ok.txt"
    regular.write_bytes(b"hello")
    symlink = tmp_path / "sym.txt"
    symlink.symlink_to(regular)
    fifo = tmp_path / "pipe.fifo"
    os.mkfifo(fifo)

    for unsafe in (symlink, tmp_path, fifo, tmp_path / "missing.txt", f"{regular}\x00"):
        with (
            pytest.raises(SecurityError) as exc_info,
            open_regular_source(unsafe, max_input_bytes=1024),
        ):
            pass
        assert exc_info.value.code == "unsafe_filesystem_path"


def test_fs_size_limit_bytes_and_file(tmp_path: Path) -> None:
    big_file = tmp_path / "big.bin"
    big_file.write_bytes(b"a" * 100)
    with (
        pytest.raises(SecurityError) as file_exc,
        open_regular_source(big_file, max_input_bytes=50),
    ):
        pass
    assert file_exc.value.code == "input_size_exceeded"

    with (
        pytest.raises(SecurityError) as bytes_exc,
        open_regular_source(b"x" * 51, max_input_bytes=50),
    ):
        pass
    assert bytes_exc.value.code == "input_size_exceeded"

    with open_regular_source(big_file, max_input_bytes=100) as opened:
        assert opened.from_filesystem is True
        assert opened.byte_length == 100
        assert opened.stream.read(5) == b"aaaaa"


def test_zip_security_hazards_and_hop2_verification() -> None:
    # TF-03, TF-04, TF-05, TF-26
    hazard_cases: list[tuple[bytes, str, str]] = [
        (zip_traversal_path(), "../escape.txt", "unsafe_archive_path"),
        (zip_symlink_entry(), "link.txt", "unsafe_archive_symlink"),
        (zip_partial_encrypted(), "secret.txt", "locked_or_unsafe"),
    ]
    for payload, locator, expected in hazard_cases:
        with pytest.raises(SecurityError) as exc_info:
            read_verified_zip_member(
                payload, locator=locator, expected_sha256=None, limits=ZipLimits()
            )
        assert exc_info.value.code == expected

    with (
        pytest.raises(SecurityError) as dup_exc,
        zipfile.ZipFile(io.BytesIO(zip_case_collision()), mode="r") as zf,
    ):
        normalize_and_validate_entries(zf, max_entries=100)
    assert dup_exc.value.code == "duplicate_case_entry"

    for bad_path in ("/etc/passwd", "C:\\foo.txt", "a\\b.txt", "a/../b.txt", "a\x00b"):
        with pytest.raises(SecurityError) as path_exc:
            normalize_entry_name(bad_path)
        assert path_exc.value.code == "unsafe_archive_path"

    # TF-02 forged central-directory size bomb
    with pytest.raises(SecurityError) as bomb_exc:
        read_verified_zip_member(
            zip_forged_bomb(),
            locator="payload.txt",
            expected_sha256=None,
            limits=ZipLimits(),
        )
    assert bomb_exc.value.code == "zip_bomb_or_budget_exceeded"

    # TF-45 17 MiB DOCX member > 16 MiB ZipLimits default
    with pytest.raises(SecurityError) as mem_exc:
        read_verified_zip_member(
            docx_zip_bomb_17mib(),
            locator="word/media/padding.xml",
            expected_sha256=None,
            limits=ZipLimits(),
        )
    assert mem_exc.value.code == "zip_bomb_or_budget_exceeded"

    # Ratio cap without forged header (1.2 MiB zeros expanding cleanly > 100x)
    honest_bomb = build_zip_bytes([("zeros.bin", b"\x00" * (1_200 * 1024))])
    with pytest.raises(SecurityError) as ratio_exc:
        read_verified_zip_member(
            honest_bomb,
            locator="zeros.bin",
            expected_sha256=None,
            limits=ZipLimits(max_member_bytes=64 * 1024 * 1024),
        )
    assert ratio_exc.value.code == "zip_bomb_or_budget_exceeded"

    # Max entries bound
    with (
        pytest.raises(SecurityError) as cnt_exc,
        zipfile.ZipFile(io.BytesIO(zip_esef_canonical()), mode="r") as zf,
    ):
        normalize_and_validate_entries(zf, max_entries=2)
    assert cnt_exc.value.code == "zip_bomb_or_budget_exceeded"


def test_zip_hop2_digest_bzip2_and_crc_verification() -> None:
    archive = zip_esef_canonical()
    member_bytes = read_verified_zip_member(
        archive,
        locator="reports/company-T01.xhtml",
        expected_sha256=None,
        limits=ZipLimits(),
    )
    digest = hashlib.sha256(member_bytes).hexdigest()
    assert b"Canonical ESEF T01 Report" in member_bytes
    assert (
        read_verified_zip_member(
            archive,
            locator="reports/company-T01.xhtml",
            expected_sha256=digest,
            limits=ZipLimits(),
        )
        == member_bytes
    )

    with pytest.raises(SecurityError) as sha_exc:
        read_verified_zip_member(
            archive,
            locator="reports/company-T01.xhtml",
            expected_sha256="0" * 64,
            limits=ZipLimits(),
        )
    assert sha_exc.value.code == "sha256_mismatch"

    with pytest.raises(SecurityError) as miss_exc:
        read_verified_zip_member(
            archive,
            locator="reports/nonexistent.xhtml",
            expected_sha256=None,
            limits=ZipLimits(),
        )
    assert miss_exc.value.code == "artifact_not_found"

    # ZIP_BZIP2 valid streaming and corrupted-CRC detection
    bz_zip = build_zip_bytes(
        [("bz.txt", b"Hello bzip2 zip member\n" * 20)],
        compress_type=zipfile.ZIP_BZIP2,
    )
    got_bz = read_verified_zip_member(
        bz_zip, locator="bz.txt", expected_sha256=None, limits=ZipLimits()
    )
    assert got_bz == b"Hello bzip2 zip member\n" * 20

    # Corrupt CRC on ZIP_STORED member
    raw = bytearray(
        build_zip_bytes([("c.txt", b"abc")], compress_type=zipfile.ZIP_STORED)
    )
    cd = raw.find(b"PK\x01\x02")
    raw[cd + 16] ^= 0xFF
    with zipfile.ZipFile(io.BytesIO(bytes(raw)), mode="r") as zf:
        with pytest.raises(SecurityError) as crc_exc:
            stream_entry_verified(
                zf, zf.infolist()[0], limits=ZipLimits(), collect_bytes=False
            )
        assert crc_exc.value.code == "corrupt_or_empty_archive"


def test_pk_classifier_macro_first_and_content_types_bomb() -> None:
    with zipfile.ZipFile(io.BytesIO(macro_xlsm()), mode="r") as zf:
        assert classify_pk_container(zf, max_entries=100) == "disallowed_macro"

    ct_macro = build_zip_bytes(
        [
            (
                "[Content_Types].xml",
                b'<Types><Override ContentType="application/vnd.ms-word.document.macroEnabled.main+xml"/></Types>',
            ),
            ("word/document.xml", b"<w:document/>"),
        ]
    )
    with zipfile.ZipFile(io.BytesIO(ct_macro), mode="r") as zf:
        assert classify_pk_container(zf, max_entries=100) == "disallowed_macro"

    ct_bomb = build_zip_bytes(
        [
            ("[Content_Types].xml", b"<Types>" + b" " * (1200 * 1024) + b"</Types>"),
            ("word/document.xml", b"<w:document/>"),
        ]
    )
    with zipfile.ZipFile(io.BytesIO(ct_bomb), mode="r") as zf:
        with pytest.raises(SecurityError) as ct_exc:
            classify_pk_container(zf, max_entries=100)
        assert ct_exc.value.code == "zip_bomb_or_budget_exceeded"

    # Forged Content_Types header size must also fail inside classify_pk_container
    forged_ct = bytearray(
        build_zip_bytes(
            [("[Content_Types].xml", b"<Types>" + b" " * 1024 + b"</Types>")]
        )
    )
    lh = forged_ct.find(b"PK\x03\x04")
    cd = forged_ct.find(b"PK\x01\x02")
    struct.pack_into("<I", forged_ct, lh + 22, 8)
    struct.pack_into("<I", forged_ct, cd + 24, 8)
    with zipfile.ZipFile(io.BytesIO(bytes(forged_ct)), mode="r") as zf:
        with pytest.raises(SecurityError) as forged_exc:
            classify_pk_container(zf, max_entries=100)
        assert forged_exc.value.code == "zip_bomb_or_budget_exceeded"


def test_xml_doctype_scanner_and_hardened_factories() -> None:
    # TF-06, TF-44, TF-56, plus UTF-32 variants and >64 KiB comment padding
    long_comment_padded = (
        b'<?xml version="1.0"?><!-- '
        + (b"A" * 70_000)
        + b' --><!DOCTYPE r [<!ENTITY a "b">]><r>&a;</r>'
    )
    unclosed_comment = b'<?xml version="1.0"?><!-- ' + (b"B" * 512)
    for dangerous in (
        xml_doctype_reject(),
        b'<?xml version="1.0"?>\n<!-- c -->\n<!DOCTYPE note>\n<note/>',
        "<?xml version='1.0'?><!DOCTYPE r><r/>".encode("utf-16-le"),
        "<?xml version='1.0'?><!DOCTYPE r><r/>".encode("utf-32"),
        "<?xml version='1.0'?><!DOCTYPE r><r/>".encode("utf-32-be"),
        "<?xml version='1.0'?><!DOCTYPE r><r/>".encode("utf-32-le"),
        b"\x00\x00\xfe\xff"
        + "<?xml version='1.0'?><!DOCTYPE r><r/>".encode("utf-32-be"),
        b"\xef\xbb\xbf<?xml version='1.0'?><!ENTITY x 'y'><r/>",
        long_comment_padded,
        unclosed_comment,
    ):
        with pytest.raises(SecurityError) as exc_info:
            scan_prolog_for_doctype(dangerous)
        assert exc_info.value.code == "forbidden_xml_doctype"

    with pytest.raises(SecurityError) as iter_exc:
        list(iterparse_xml_stream(io.BytesIO(long_comment_padded)))
    assert iter_exc.value.code == "forbidden_xml_doctype"

    for filtered_doc in (
        b"<!DOCTYPE worksheet><worksheet/>",
        b'<!DOCTYPE worksheet><worksheet><row r="1"/></worksheet>',
    ):
        with pytest.raises(SecurityError) as filtered_exc:
            list(
                iterparse_xml_stream(
                    io.BytesIO(filtered_doc),
                    events=("end",),
                    tag=("{*}row", "{*}col"),
                )
            )
        assert filtered_exc.value.code == "forbidden_xml_doctype"

    # Hardened XMLParser disables entity expansion and network DTD fetches
    hardened = create_hardened_xml_parser()
    parsed_dtd = etree.fromstring(xml_doctype_reject(), parser=hardened)
    assert parsed_dtd.findtext("Item") == ""

    with zipfile.ZipFile(io.BytesIO(docx_xxe_doctype()), mode="r") as zf:
        doc_xml = zf.read("word/document.xml")
    with pytest.raises(SecurityError) as docx_exc:
        scan_prolog_for_doctype(doc_xml)
    assert docx_exc.value.code == "forbidden_xml_doctype"

    with zipfile.ZipFile(io.BytesIO(xlsx_xxe_doctype()), mode="r") as zf:
        wb_xml = zf.read("xl/workbook.xml")
    with pytest.raises(SecurityError) as xlsx_exc:
        scan_prolog_for_doctype(wb_xml)
    assert xlsx_exc.value.code == "forbidden_xml_doctype"

    # Safe comments and CDATA must NOT false-positive
    safe_samples = (
        b'<?xml version="1.0"?><!-- <!DOCTYPE fake> --><Root><Item>ok</Item></Root>',
        b"<Root><![CDATA[<!DOCTYPE inside-cdata>]]></Root>",
    )
    for sample in safe_samples:
        scan_prolog_for_doctype(sample)
        parser = create_hardened_xml_parser()
        root = etree.fromstring(sample, parser=parser)
        assert root.tag == "Root"
        events = list(iterparse_xml_stream(io.BytesIO(sample)))
        assert events[-1][0] == "end"


def test_zip_forged_compress_size_negative_eocd_and_utf16_macro_regressions() -> None:
    # 1. Forged CD compress_size (single & multi-entry) cannot evade ratio cap
    for entries in (
        [("bomb.bin", b"\x00" * (2 * 1024 * 1024))],
        [("bomb.bin", b"\x00" * (2 * 1024 * 1024)), ("trailing.txt", b"safe trailing")],
    ):
        forged_cd = bytearray(build_zip_bytes(entries))
        cd_pos = forged_cd.find(b"PK\x01\x02")
        assert cd_pos != -1
        struct.pack_into("<I", forged_cd, cd_pos + 20, 1_500_000)
        with pytest.raises(SecurityError) as ratio_exc:
            read_verified_zip_member(
                bytes(forged_cd),
                locator="bomb.bin",
                expected_sha256=None,
                limits=ZipLimits(max_member_bytes=64 * 1024 * 1024),
            )
        assert ratio_exc.value.code == "zip_bomb_or_budget_exceeded"

    # 2. Negative header_offset from forged EOCD offset_cd must fail closed cleanly
    base_docx = bytearray(
        build_zip_bytes(
            [
                (
                    "[Content_Types].xml",
                    b'<Types><Default Extension="xml" ContentType="application/xml"/></Types>',
                ),
                ("word/document.xml", b"<w:document/>"),
            ]
        )
    )
    eocd = base_docx.rfind(b"PK\x05\x06")
    assert eocd != -1
    struct.pack_into("<I", base_docx, eocd + 16, 1_000_000)
    with pytest.raises(SecurityError) as neg_exc:
        read_verified_zip_member(
            bytes(base_docx),
            locator="word/document.xml",
            expected_sha256=None,
            limits=ZipLimits(),
        )
    assert neg_exc.value.code == "corrupt_or_empty_archive"
    sniff_neg = sniff_format(bytes(base_docx), declared_hint=".docx")
    assert isinstance(sniff_neg, SniffFailure)
    assert sniff_neg.error_code == "corrupt_or_empty_document"

    # 3. UTF-16 & UTF-32 [Content_Types].xml still trigger macro-first detection
    ct_body = (
        '<?xml version="1.0" encoding="utf-16"?>'
        '<Types><Override ContentType="application/vnd.ms-word.document.macroEnabled.main+xml"/></Types>'
    )
    for encoding in ("utf-16", "utf-16-le", "utf-32", "utf-32-be"):
        raw_zip = build_zip_bytes(
            [
                ("[Content_Types].xml", ct_body.encode(encoding)),
                ("word/document.xml", b"<w:document/>"),
            ]
        )
        with zipfile.ZipFile(io.BytesIO(raw_zip), mode="r") as zf:
            assert classify_pk_container(zf, max_entries=100) == "disallowed_macro"
