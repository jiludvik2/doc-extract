"""Pure-digital PDF CMap/ToUnicode text-encoding corruption triage helpers."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Final

import pypdf
import pypdf.errors
import pypdf.generic

_PYPDF_READ_ERRORS = (
    pypdf.errors.PyPdfError,
    NotImplementedError,
    ValueError,
    TypeError,
    KeyError,
    IndexError,
    EOFError,
    OverflowError,
    RecursionError,
    AttributeError,
)

_MIN_TEXT_CHARS: Final = 20
_MAX_FORM_DEPTH: Final = 4
_MAX_FONTS_CHECKED: Final = 256
_NORMAL_WS: Final = frozenset({" ", "\t", "\r", "\n"})


@dataclass(frozen=True, slots=True)
class _UnicodeStats:
    total: int
    cn: int
    mn: int
    cc: int
    rep: int
    ipa_ascii: int


def _resolve(obj: object) -> object:
    return obj.get_object() if isinstance(obj, pypdf.generic.IndirectObject) else obj


def _is_unmapped_identity_font(font_obj: object) -> bool:
    if not isinstance(font_obj, pypdf.generic.DictionaryObject):
        return False
    enc = str(_resolve(font_obj.get("/Encoding")) or "")
    if "Identity-H" not in enc and "Identity-V" not in enc:
        return False
    return "/ToUnicode" not in font_obj


def _fonts_dict_has_unmapped(fonts: object, budget: list[int]) -> bool:
    if not isinstance(fonts, pypdf.generic.DictionaryObject):
        return False
    for key in fonts:
        if budget[0] <= 0:
            return False
        budget[0] -= 1
        try:
            if _is_unmapped_identity_font(_resolve(fonts.raw_get(key))):
                return True
        except _PYPDF_READ_ERRORS:
            continue
    return False


def _iter_child_forms(
    res: pypdf.generic.DictionaryObject,
) -> list[pypdf.generic.StreamObject]:
    xobjs = _resolve(res.get("/XObject"))
    if not isinstance(xobjs, pypdf.generic.DictionaryObject):
        return []
    forms: list[pypdf.generic.StreamObject] = []
    for key in xobjs:
        try:
            xo = _resolve(xobjs.raw_get(key))
        except _PYPDF_READ_ERRORS:
            continue
        if (
            isinstance(xo, pypdf.generic.StreamObject)
            and str(xo.get("/Subtype") or "") == "/Form"
        ):
            forms.append(xo)
    return forms


def _scan_resources_for_unmapped_font(
    container: pypdf.generic.DictionaryObject | pypdf.PageObject,
    depth: int,
    seen: set[int],
    budget: list[int],
) -> bool:
    if depth > _MAX_FORM_DEPTH or id(container) in seen or budget[0] <= 0:
        return False
    seen.add(id(container))
    try:
        res = _resolve(container.get("/Resources"))
        if not isinstance(res, pypdf.generic.DictionaryObject):
            return False
        if _fonts_dict_has_unmapped(_resolve(res.get("/Font")), budget):
            return True
        if depth >= _MAX_FORM_DEPTH:
            return False
        return any(
            _scan_resources_for_unmapped_font(form, depth + 1, seen, budget)
            for form in _iter_child_forms(res)
        )
    except _PYPDF_READ_ERRORS:
        return False


def page_has_unmapped_identity_font(page: pypdf.PageObject) -> bool:
    """Return True when page or shallow Form XObject fonts use Identity-H/V without /ToUnicode."""
    return _scan_resources_for_unmapped_font(page, 0, set(), [_MAX_FONTS_CHECKED])


def _count_unicode_stats(text: str) -> _UnicodeStats:
    cn = mn = cc = rep = ipa_ascii = total = 0
    n = len(text)
    for i, ch in enumerate(text):
        if ch in _NORMAL_WS:
            continue
        total += 1
        if ch == "\ufffd":
            rep += 1
            continue
        code = ord(ch)
        if 0x0250 <= code <= 0x02AF and (
            (i > 0 and text[i - 1].isascii() and text[i - 1].isalpha())
            or (i + 1 < n and text[i + 1].isascii() and text[i + 1].isalpha())
        ):
            ipa_ascii += 1
        cat = unicodedata.category(ch)
        if cat == "Cn":
            cn += 1
        elif cat == "Mn":
            mn += 1
        elif cat == "Cc":
            cc += 1
    return _UnicodeStats(total, cn, mn, cc, rep, ipa_ascii)


def _unmapped_font_reason(stats: _UnicodeStats) -> str | None:
    if stats.cn >= 5 and stats.cn * 100 >= stats.total:
        return f"Unmapped Identity font with {stats.cn} unassigned codepoints"
    if stats.mn >= 20 and stats.mn * 20 >= stats.total:
        return f"Unmapped Identity font with {stats.mn} combining marks"
    if stats.cc >= 15 and stats.cc * 100 >= stats.total * 3:
        return f"Unmapped Identity font with {stats.cc} control characters"
    return None


def _general_encoding_reason(stats: _UnicodeStats) -> str | None:
    if stats.rep >= 5 and stats.rep * 50 >= stats.total:
        return f"Extracted text contains {stats.rep} replacement characters (U+FFFD)"
    if stats.cn >= 10 and stats.cn * 50 >= stats.total:
        return f"Extracted text contains {stats.cn} unassigned codepoints"
    if stats.cc >= 30 and stats.cc * 20 >= stats.total:
        return f"Extracted text contains {stats.cc} control characters"
    if stats.ipa_ascii >= 4 or (stats.ipa_ascii >= 2 and stats.cc >= 6):
        return (
            f"Mixed-font shifted encoding ({stats.ipa_ascii} IPA-in-ASCII glyphs, "
            f"{stats.cc} control characters)"
        )
    return None


def detect_broken_text_encoding(text: str, *, has_unmapped_font: bool) -> str | None:
    """Detect systematic CMap/ToUnicode mojibake without flagging valid non-Latin scripts."""
    stats = _count_unicode_stats(text)
    if stats.total < _MIN_TEXT_CHARS:
        return None
    if has_unmapped_font and (reason := _unmapped_font_reason(stats)) is not None:
        return reason
    return _general_encoding_reason(stats)
