"""Bounded deterministic PDF /Outlines (bookmark/TOC) extraction."""

from __future__ import annotations

from dataclasses import dataclass

import pypdf
import pypdf.generic

from doc_extract._pdf.streams import (
    PYPDF_READ_ERRORS,
    resolve_indirect,
    safe_resolve,
)

_MAX_NAMED_DEST_NODES = 1_024
_MAX_NAMED_DEST_ENTRIES = 8_192


@dataclass(frozen=True, slots=True)
class PdfOutlineEntry:
    """Single bookmark/TOC entry in flat pre-order document outline traversal."""

    title: str
    page_number: int | None
    level: int


@dataclass(frozen=True, slots=True)
class OutlineLimits:
    """Traversal bounds for deterministic outline extraction."""

    max_entries: int = 2_000
    max_depth: int = 16


def _ref_key(raw: object, obj: object) -> tuple[int, int]:
    if isinstance(raw, pypdf.generic.IndirectObject):
        return (int(raw.idnum), int(raw.generation or 0))
    return (id(obj), 0)


def _build_page_ref_map(reader: pypdf.PdfReader) -> dict[tuple[int, int], int]:
    ref_map: dict[tuple[int, int], int] = {}
    try:
        pages = reader.pages
    except PYPDF_READ_ERRORS:
        return ref_map
    for pno, page in enumerate(pages, start=1):
        iref = getattr(page, "indirect_reference", None)
        if isinstance(iref, pypdf.generic.IndirectObject):
            ref_map[(int(iref.idnum), int(iref.generation or 0))] = pno
    return ref_map


def _load_classic_dests(
    catalog: pypdf.generic.DictionaryObject, out: dict[str, object]
) -> None:
    dests = safe_resolve(catalog.get("/Dests"))
    if not isinstance(dests, pypdf.generic.DictionaryObject):
        return
    for key in dests:
        if len(out) >= _MAX_NAMED_DEST_ENTRIES:
            return
        name = str(key).lstrip("/")
        try:
            out.setdefault(name, dests.raw_get(key))
        except PYPDF_READ_ERRORS:
            continue


def _read_name_tree_node(
    node: pypdf.generic.DictionaryObject,
    out: dict[str, object],
    stack: list[pypdf.generic.DictionaryObject],
) -> None:
    arr = safe_resolve(node.get("/Names"))
    if isinstance(arr, pypdf.generic.ArrayObject):
        for idx in range(0, len(arr) - 1, 2):
            if len(out) >= _MAX_NAMED_DEST_ENTRIES:
                return
            key_obj = safe_resolve(arr[idx])
            if key_obj is not None:
                out.setdefault(str(key_obj), arr[idx + 1])
    kids = safe_resolve(node.get("/Kids"))
    if isinstance(kids, pypdf.generic.ArrayObject):
        for kid in reversed(list(kids)):
            resolved = safe_resolve(kid)
            if isinstance(resolved, pypdf.generic.DictionaryObject):
                stack.append(resolved)


def _load_name_tree_dests(
    catalog: pypdf.generic.DictionaryObject, out: dict[str, object]
) -> None:
    names_dict = safe_resolve(catalog.get("/Names"))
    if not isinstance(names_dict, pypdf.generic.DictionaryObject):
        return
    root = safe_resolve(names_dict.get("/Dests"))
    if not isinstance(root, pypdf.generic.DictionaryObject):
        return
    stack: list[pypdf.generic.DictionaryObject] = [root]
    seen: set[int] = set()
    nodes = 0
    while (
        stack and nodes < _MAX_NAMED_DEST_NODES and len(out) < _MAX_NAMED_DEST_ENTRIES
    ):
        node = stack.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        nodes += 1
        _read_name_tree_node(node, out, stack)


class _DestResolver:
    def __init__(self, reader: pypdf.PdfReader) -> None:
        self._reader = reader
        self._page_map = _build_page_ref_map(reader)
        self._named: dict[str, object] | None = None

    def _named_dests(self) -> dict[str, object]:
        if self._named is not None:
            return self._named
        found: dict[str, object] = {}
        try:
            catalog = resolve_indirect(self._reader.trailer.get("/Root"))
        except PYPDF_READ_ERRORS:
            self._named = found
            return found
        if isinstance(catalog, pypdf.generic.DictionaryObject):
            _load_classic_dests(catalog, found)
            _load_name_tree_dests(catalog, found)
        self._named = found
        return found

    def resolve_dest(self, raw_dest: object) -> int | None:
        target = safe_resolve(raw_dest)
        if isinstance(
            target, (pypdf.generic.TextStringObject, pypdf.generic.ByteStringObject)
        ):
            target = safe_resolve(self._named_dests().get(str(target)))
        elif isinstance(target, pypdf.generic.NameObject):
            target = safe_resolve(self._named_dests().get(str(target).lstrip("/")))
        if isinstance(target, pypdf.generic.DictionaryObject):
            target = safe_resolve(target.get("/D"))
        if not isinstance(target, pypdf.generic.ArrayObject) or len(target) == 0:
            return None
        first_raw = list.__getitem__(target, 0)
        if isinstance(first_raw, pypdf.generic.IndirectObject):
            return self._page_map.get(
                (int(first_raw.idnum), int(first_raw.generation or 0))
            )
        if isinstance(first_raw, pypdf.generic.NumberObject):
            idx = int(first_raw)
            return idx + 1 if 0 <= idx < len(self._page_map) else None
        return None


def _item_page_number(
    node: pypdf.generic.DictionaryObject, resolver: _DestResolver
) -> int | None:
    if "/Dest" in node:
        try:
            return resolver.resolve_dest(node.raw_get("/Dest"))
        except PYPDF_READ_ERRORS:
            return None
    action = safe_resolve(node.get("/A"))
    if not isinstance(action, pypdf.generic.DictionaryObject):
        return None
    if str(safe_resolve(action.get("/S")) or "") != "/GoTo" or "/D" not in action:
        return None
    try:
        return resolver.resolve_dest(action.raw_get("/D"))
    except PYPDF_READ_ERRORS:
        return None


def _clean_title(node: pypdf.generic.DictionaryObject) -> str:
    raw = safe_resolve(node.get("/Title"))
    if raw is None:
        return ""
    return " ".join(str(raw).replace("\ufffe", "-").split())


def _safe_raw_ref(
    node: pypdf.generic.DictionaryObject, key: str
) -> tuple[object, pypdf.generic.DictionaryObject] | None:
    if key not in node:
        return None
    try:
        raw = node.raw_get(key)
        resolved = resolve_indirect(raw)
    except PYPDF_READ_ERRORS:
        return None
    return (
        (raw, resolved)
        if isinstance(resolved, pypdf.generic.DictionaryObject)
        else None
    )


def _first_outline_item(
    reader: pypdf.PdfReader,
) -> tuple[object, pypdf.generic.DictionaryObject] | None:
    try:
        catalog = resolve_indirect(reader.trailer.get("/Root"))
        if not isinstance(catalog, pypdf.generic.DictionaryObject):
            return None
        outlines_pair = _safe_raw_ref(catalog, "/Outlines")
    except PYPDF_READ_ERRORS:
        return None
    if outlines_pair is None:
        return None
    return _safe_raw_ref(outlines_pair[1], "/First")


def _push_outline_neighbors(
    node: pypdf.generic.DictionaryObject,
    level: int,
    max_depth: int,
    stack: list[tuple[tuple[int, int], pypdf.generic.DictionaryObject, int]],
) -> None:
    if (nxt := _safe_raw_ref(node, "/Next")) is not None:
        stack.append((_ref_key(nxt[0], nxt[1]), nxt[1], level))
    if level + 1 < max_depth and (child := _safe_raw_ref(node, "/First")) is not None:
        stack.append((_ref_key(child[0], child[1]), child[1], level + 1))


def extract_outlines(
    reader: pypdf.PdfReader, limits: OutlineLimits = OutlineLimits()
) -> tuple[PdfOutlineEntry, ...]:
    """Extract PDF ``/Outlines`` in bounded, cycle-safe flat pre-order."""
    if limits.max_entries <= 0 or limits.max_depth <= 0:
        return ()
    first_pair = _first_outline_item(reader)
    if first_pair is None:
        return ()
    resolver = _DestResolver(reader)
    entries: list[PdfOutlineEntry] = []
    visited: set[tuple[int, int]] = set()
    stack: list[tuple[tuple[int, int], pypdf.generic.DictionaryObject, int]] = [
        (_ref_key(first_pair[0], first_pair[1]), first_pair[1], 0)
    ]
    while stack and len(entries) < limits.max_entries:
        key, node, level = stack.pop()
        if key in visited:
            continue
        visited.add(key)
        title = _clean_title(node)
        page_num = _item_page_number(node, resolver)
        if title:
            entries.append(PdfOutlineEntry(title, page_num, level))
        _push_outline_neighbors(node, level, limits.max_depth, stack)
    return tuple(entries)
