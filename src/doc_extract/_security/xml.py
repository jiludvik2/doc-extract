"""Comment-safe XML prolog DOCTYPE scanner and hardened lxml factories."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import BinaryIO, Literal

from lxml import etree

from doc_extract._security.error import SecurityError


def _decode_bomless_unicode(head_bytes: bytes) -> str | None:
    if len(head_bytes) >= 4:
        if head_bytes[1:4] == b"\x00\x00\x00":
            return head_bytes.decode("utf-32-le", errors="ignore")
        if head_bytes[:3] == b"\x00\x00\x00":
            return head_bytes.decode("utf-32-be", errors="ignore")
    if len(head_bytes) >= 2:
        if head_bytes[1:2] == b"\x00":
            return head_bytes.decode("utf-16-le", errors="ignore")
        if head_bytes[:1] == b"\x00":
            return head_bytes.decode("utf-16-be", errors="ignore")
    return None


def _decode_prolog_head(head_bytes: bytes) -> str:
    # Check 4-byte UTF-32 BOMs BEFORE 2-byte UTF-16 BOMs (\xff\xfe prefix overlap).
    if head_bytes.startswith(b"\xff\xfe\x00\x00"):
        return head_bytes[4:].decode("utf-32-le", errors="ignore")
    if head_bytes.startswith(b"\x00\x00\xfe\xff"):
        return head_bytes[4:].decode("utf-32-be", errors="ignore")
    if head_bytes.startswith(b"\xef\xbb\xbf"):
        return head_bytes[3:].decode("utf-8", errors="ignore")
    if head_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
        return head_bytes.decode("utf-16", errors="ignore")
    bomless = _decode_bomless_unicode(head_bytes)
    if bomless is not None:
        return bomless
    return head_bytes.decode("latin-1")


def _skip_prolog_token(text: str, pos: int) -> tuple[int, bool]:
    if text.startswith("<?", pos):
        end = text.find("?>", pos + 2)
        return (end + 2, True) if end != -1 else (len(text), False)
    if text.startswith("<!--", pos):
        end = text.find("-->", pos + 4)
        return (end + 3, True) if end != -1 else (len(text), False)
    lower_slice = text[pos : pos + 9].lower()
    if lower_slice.startswith("<!doctype") or lower_slice.startswith("<!entity"):
        raise SecurityError(
            "forbidden_xml_doctype",
            "XML DOCTYPE or ENTITY declaration is forbidden",
        )
    return pos, False


def scan_prolog_for_doctype(head_bytes: bytes) -> None:
    """Reject ``<!DOCTYPE``/``<!ENTITY`` or unterminated prologs before root element."""
    text = _decode_prolog_head(head_bytes)
    pos = 0
    length = len(text)
    reached_root = False
    while pos < length:
        if text[pos].isspace():
            pos += 1
            continue
        if text[pos] != "<":
            reached_root = True
            break
        if text.startswith(("<?", "<!"), pos):
            pos, keep_going = _skip_prolog_token(text, pos)
            if not keep_going:
                break
            continue
        reached_root = True
        break
    if not reached_root:
        raise SecurityError(
            "forbidden_xml_doctype",
            "XML prolog did not terminate at a root element within scanned bytes",
        )


def create_hardened_xml_parser() -> etree.XMLParser:
    """Create a network-off, entity-free, non-huge-tree ``lxml`` XML parser."""
    return etree.XMLParser(
        resolve_entities=False,
        load_dtd=False,
        no_network=True,
        huge_tree=False,
    )


def iterparse_xml_stream(
    stream: BinaryIO,
    *,
    events: Iterable[Literal["start", "end"]] = ("start", "end"),
    tag: str | Iterable[str] | None = None,
) -> Iterator[tuple[str, etree._Element]]:
    """Create a hardened ``lxml.etree.iterparse`` iterator rejecting runtime DOCTYPE."""
    context = etree.iterparse(
        stream,
        events=events,
        tag=tag,
        resolve_entities=False,
        load_dtd=False,
        no_network=True,
        huge_tree=False,
    )
    checked_doctype = False
    for event, elem in context:
        if not checked_doctype:
            checked_doctype = True
            if elem.getroottree().docinfo.doctype:
                raise SecurityError(
                    "forbidden_xml_doctype",
                    "XML DOCTYPE declaration encountered during stream parse",
                )
        yield event, elem
    if (
        not checked_doctype
        and context.root is not None
        and context.root.getroottree().docinfo.doctype
    ):
        raise SecurityError(
            "forbidden_xml_doctype",
            "XML DOCTYPE declaration encountered during stream parse",
        )
