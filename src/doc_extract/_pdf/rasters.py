"""Private PDF Form XObject recursion, CTM raster coverage, and strikeout helpers."""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Literal, TypeAlias

import pypdf
import pypdf.generic

from doc_extract._pdf.streams import (
    PYPDF_READ_ERRORS,
    StreamPreflightError,
    decode_stream_bounded,
    resolve_indirect,
    stream_filters,
    to_float,
)

AffineMatrix: TypeAlias = tuple[float, float, float, float, float, float]
Box: TypeAlias = tuple[float, float, float, float]
RasterGapCode: TypeAlias = Literal[
    "suppression_summary", "image_dominated", "inline_raster_omission"
]

_OP_SCAN_RE = re.compile(
    rb"(?<![^\x00\t\n\x0c\r ()<>[\]{}%])(?:cm|q|Q)(?![^\x00\t\n\x0c\r ()<>[\]{}/%])"
    rb"|(/[^\x00\t\n\x0c\r ()<>[\]{}/%]+)[\x00\t\n\x0c\r ]+Do(?![^\x00\t\n\x0c\r ()<>[\]{}/%])"
)
_PDF_NUM_RE = re.compile(rb"^[-+]?(?:\d+\.?\d*|\.\d+)$")
_PDF_WS_BYTES = frozenset(b"\x00\t\n\x0c\r ")
_PDF_DELIM_BYTES = frozenset(b"\x00\t\n\x0c\r []()<>/{}%")
_STRIP_SPECIAL_RE = re.compile(rb"[%(<]")
_LINE_END_RE = re.compile(rb"[\r\n]")


@dataclass(frozen=True, slots=True)
class RasterGapSpec:
    """Page-level raster omission descriptor carrying optional raw user-space bounds."""

    code: RasterGapCode
    message: str
    count: int | None = None
    bbox: Box | None = None


@dataclass(slots=True)
class ImagePlacement:
    """Single CTM-transformed raster placement clipped to the page CropBox."""

    asset_key: tuple[str, str]
    rect: Box


@dataclass(slots=True)
class FormScanBudget:
    """Per-document Form XObject expansion budget and memoized image-presence cache."""

    max_bytes: int
    max_depth: int
    bytes_used: int = 0
    expansions: int = 0
    has_image_cache: dict[tuple[int, int], bool] = field(default_factory=dict)
    charged_forms: set[tuple[int, int]] = field(default_factory=set)


@dataclass(slots=True)
class FormScanCtx:
    """Recursive traversal context for scanning content streams for ``/Image`` draws."""

    xobjs: pypdf.generic.DictionaryObject
    cropbox: Box
    budget: FormScanBudget
    placements: list[ImagePlacement]
    depth: int = 0
    visiting: frozenset[tuple[int, int]] = frozenset()


def normalize_box(raw_box: object, fallback: Box = (0.0, 0.0, 612.0, 792.0)) -> Box:
    """Normalize a PDF rectangle array into ``(x0, y0, x1, y1)`` with ordered bounds."""
    if not isinstance(raw_box, (list, tuple)):
        return fallback
    try:
        vals = [float(x) for x in raw_box]
    except (ValueError, TypeError):
        return fallback
    if len(vals) < 4:
        return fallback
    x0, y0, x1, y1 = vals[0], vals[1], vals[2], vals[3]
    return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


def intersect_boxes(a: Box, b: Box) -> Box:
    """Intersect two PDF boxes, falling back to ``a`` when disjoint."""
    ix0, iy0 = max(a[0], b[0]), max(a[1], b[1])
    ix1, iy1 = min(a[2], b[2]), min(a[3], b[3])
    return (ix0, iy0, ix1, iy1) if ix1 > ix0 and iy1 > iy0 else a


def union_bounds(rects: list[Box]) -> Box | None:
    """Return the axis-aligned envelope enclosing all rectangles, or None if empty."""
    if not rects:
        return None
    return (
        min(r[0] for r in rects),
        min(r[1] for r in rects),
        max(r[2] for r in rects),
        max(r[3] for r in rects),
    )


def page_strikeout_boxes(page: pypdf.PageObject) -> list[Box]:
    """Extract PDF ``/StrikeOut`` annotation bounding boxes in user space."""
    boxes: list[Box] = []
    try:
        annots = resolve_indirect(page.get("/Annots"))
    except PYPDF_READ_ERRORS:
        return boxes
    if not isinstance(annots, pypdf.generic.ArrayObject):
        return boxes
    for a_ref in annots:
        try:
            a_obj = resolve_indirect(a_ref)
            if (
                not isinstance(a_obj, pypdf.generic.DictionaryObject)
                or str(a_obj.get("/Subtype") or "") != "/StrikeOut"
            ):
                continue
            qp = resolve_indirect(a_obj.get("/QuadPoints"))
            if isinstance(qp, pypdf.generic.ArrayObject) and len(qp) >= 8:
                for base in range(0, len(qp) - 7, 8):
                    c = [to_float(qp[base + k]) for k in range(8)]
                    boxes.append(
                        (min(c[0::2]), min(c[1::2]), max(c[0::2]), max(c[1::2]))
                    )
            elif (
                isinstance(
                    rect := resolve_indirect(a_obj.get("/Rect")),
                    pypdf.generic.ArrayObject,
                )
                and len(rect) >= 4
            ):
                boxes.append(normalize_box(rect))
        except PYPDF_READ_ERRORS:
            continue
    return boxes


def mul_affine(m1: AffineMatrix, m2: AffineMatrix) -> AffineMatrix:
    """Multiply two 2D PDF affine transformation matrices."""
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return (
        a1 * a2 + b1 * c2,
        a1 * b2 + b1 * d2,
        c1 * a2 + d1 * c2,
        c1 * b2 + d1 * d2,
        e1 * a2 + f1 * c2 + e2,
        e1 * b2 + f1 * d2 + f2,
    )


def transform_unit_square(ctm: AffineMatrix, cropbox: Box) -> Box | None:
    """Transform the unit image square through ``ctm`` and clip to ``cropbox``."""
    a, b, c, d, e, f = ctm
    px, py = (e, a + e, c + e, a + c + e), (f, b + f, d + f, b + d + f)
    ix0, iy0 = max(min(px), cropbox[0]), max(min(py), cropbox[1])
    ix1, iy1 = min(max(px), cropbox[2]), min(max(py), cropbox[3])
    return (ix0, iy0, ix1, iy1) if ix1 > ix0 and iy1 > iy0 else None


def obj_ref_key(raw_ref: object, fallback_obj: object) -> tuple[int, int]:
    """Return a stable ``(idnum, generation)`` key for indirect PDF objects."""
    if isinstance(raw_ref, pypdf.generic.IndirectObject):
        return (int(raw_ref.idnum), int(raw_ref.generation or 0))
    return (id(fallback_obj), 0)


def resource_xobjects(
    container: pypdf.generic.DictionaryObject | pypdf.PageObject,
) -> pypdf.generic.DictionaryObject | None:
    """Return a container's ``/Resources/XObject`` dictionary when present."""
    res = resolve_indirect(container.get("/Resources"))
    if not isinstance(res, pypdf.generic.DictionaryObject):
        return None
    xobj = resolve_indirect(res.get("/XObject"))
    return xobj if isinstance(xobj, pypdf.generic.DictionaryObject) else None


def xobj_child_has_image(
    child_ref: object,
    budget: FormScanBudget,
    depth: int,
    seen: set[tuple[int, int]],
) -> tuple[bool, bool]:
    """Check whether one XObject entry is or recursively references an ``/Image``."""
    try:
        child = resolve_indirect(child_ref)
    except PYPDF_READ_ERRORS:
        return False, False
    if not isinstance(child, pypdf.generic.StreamObject):
        return False, False
    sub = str(child.get("/Subtype") or "")
    if sub == "/Image":
        return True, False
    if sub != "/Form":
        return False, False
    ckey = obj_ref_key(child_ref, child)
    if depth + 1 >= budget.max_depth or ckey in seen:
        return False, True
    return form_has_image(child, ckey, budget, depth + 1, seen), False


def form_has_image(
    form_obj: pypdf.generic.StreamObject,
    ref_key: tuple[int, int],
    budget: FormScanBudget,
    depth: int = 0,
    visiting: set[tuple[int, int]] | None = None,
) -> bool:
    """Return True when a Form XObject subtree contains at least one ``/Image``."""
    if ref_key in budget.has_image_cache:
        return budget.has_image_cache[ref_key]
    seen = set() if visiting is None else set(visiting)
    if depth >= budget.max_depth or ref_key in seen:
        return False
    seen.add(ref_key)
    xobjs = resource_xobjects(form_obj)
    if xobjs is None:
        budget.has_image_cache[ref_key] = False
        return False
    inconclusive = False
    for child_key in xobjs:
        has_img, child_inc = xobj_child_has_image(
            xobjs.raw_get(child_key), budget, depth, seen
        )
        if has_img:
            budget.has_image_cache[ref_key] = True
            return True
        inconclusive = inconclusive or child_inc
    if not inconclusive:
        budget.has_image_cache[ref_key] = False
    return False


def form_matrix(form_obj: pypdf.generic.StreamObject) -> AffineMatrix:
    """Return a Form XObject's ``/Matrix`` or identity when absent/malformed."""
    mat = resolve_indirect(form_obj.get("/Matrix"))
    if not isinstance(mat, pypdf.generic.ArrayObject) or len(mat) < 6:
        return (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    try:
        v = tuple(to_float(mat[i]) for i in range(6))
    except PYPDF_READ_ERRORS:
        return (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    return (v[0], v[1], v[2], v[3], v[4], v[5])


def _skip_literal_string(data: bytes, pos: int, out: bytearray) -> int:
    start = pos - 1
    depth = 1
    n = len(data)
    while pos < n and depth > 0:
        ch = data[pos]
        if ch == 92:
            pos += 2
            continue
        if ch == 40:
            depth += 1
        elif ch == 41:
            depth -= 1
        pos += 1
    out.extend(b" " * (pos - start))
    return pos


def _skip_angle_bracket(data: bytes, pos: int, out: bytearray) -> int:
    if pos + 1 < len(data) and data[pos + 1] == 60:
        out.extend(b"<<")
        return pos + 2
    end = data.find(b">", pos + 1)
    stop = len(data) if end < 0 else end + 1
    out.extend(b" " * (stop - pos))
    return stop


def strip_pdf_strings_and_comments(stream_bytes: bytes) -> bytes:
    """Replace literal ``(...)``, hex ``<...>``, and ``%`` comments with spaces."""
    first = _STRIP_SPECIAL_RE.search(stream_bytes)
    if first is None:
        return stream_bytes
    out = bytearray()
    pos = 0
    n = len(stream_bytes)
    m: re.Match[bytes] | None = first
    while m is not None:
        idx = m.start()
        if idx > pos:
            out.extend(stream_bytes[pos:idx])
        b = stream_bytes[idx]
        if b == 37:
            eol = _LINE_END_RE.search(stream_bytes, idx + 1)
            stop = n if eol is None else eol.start()
            out.extend(b" " * (stop - idx))
            pos = stop
        elif b == 40:
            pos = _skip_literal_string(stream_bytes, idx + 1, out)
        else:
            pos = _skip_angle_bracket(stream_bytes, idx, out)
        m = _STRIP_SPECIAL_RE.search(stream_bytes, pos)
    if pos < n:
        out.extend(stream_bytes[pos:])
    return bytes(out)


def _record_image_xobject(
    xo: pypdf.generic.StreamObject,
    ref_key: tuple[int, int],
    cur_ctm: AffineMatrix,
    ctx: FormScanCtx,
) -> None:
    rect = transform_unit_square(cur_ctm, ctx.cropbox)
    if rect is None:
        return
    raw_bytes = getattr(xo, "_data", b"")
    digest = hashlib.sha256(
        raw_bytes if isinstance(raw_bytes, bytes) else b""
    ).hexdigest()
    ctx.placements.append(ImagePlacement((f"{ref_key[0]}:{ref_key[1]}", digest), rect))


def _expand_form_xobject(
    xo: pypdf.generic.StreamObject,
    ref_key: tuple[int, int],
    cur_ctm: AffineMatrix,
    ctx: FormScanCtx,
) -> None:
    if (
        ctx.depth >= ctx.budget.max_depth
        or ctx.budget.expansions >= 10_000
        or ref_key in ctx.visiting
        or not form_has_image(xo, ref_key, ctx.budget, ctx.depth)
    ):
        return
    ctx.budget.expansions += 1
    fdata = decode_stream_bounded(xo, stream_filters(xo), ctx.budget.max_bytes)
    if isinstance(fdata, StreamPreflightError):
        return
    if ref_key not in ctx.budget.charged_forms:
        if ctx.budget.bytes_used + len(fdata) > ctx.budget.max_bytes:
            return
        ctx.budget.bytes_used += len(fdata)
        ctx.budget.charged_forms.add(ref_key)
    child_ctx = FormScanCtx(
        resource_xobjects(xo) or ctx.xobjs,
        ctx.cropbox,
        ctx.budget,
        ctx.placements,
        ctx.depth + 1,
        ctx.visiting | {ref_key},
    )
    scan_stream_for_images(fdata, child_ctx, ctm0=mul_affine(form_matrix(xo), cur_ctm))


def _handle_do_operator(name: str, ctx: FormScanCtx, cur_ctm: AffineMatrix) -> None:
    if name not in ctx.xobjs:
        return
    try:
        xo_ref = ctx.xobjs.raw_get(name)
        xo = resolve_indirect(xo_ref)
    except PYPDF_READ_ERRORS:
        return
    if not isinstance(xo, pypdf.generic.StreamObject):
        return
    sub = str(xo.get("/Subtype") or "")
    ref_key = obj_ref_key(xo_ref, xo)
    if sub == "/Image":
        _record_image_xobject(xo, ref_key, cur_ctm, ctx)
    elif sub == "/Form":
        _expand_form_xobject(xo, ref_key, cur_ctm, ctx)


def _read_prev_six_floats(data: bytes, pos: int) -> AffineMatrix | None:
    idx = pos - 1
    nums: list[float] = []
    for _ in range(6):
        while idx >= 0 and data[idx] in _PDF_WS_BYTES:
            idx -= 1
        if idx < 0:
            return None
        end = idx + 1
        while idx >= 0 and data[idx] not in _PDF_DELIM_BYTES:
            idx -= 1
        token = data[idx + 1 : end]
        if not token or _PDF_NUM_RE.match(token) is None:
            return None
        nums.append(float(token))
    return (nums[5], nums[4], nums[3], nums[2], nums[1], nums[0])


def scan_stream_for_images(
    stream_bytes: bytes,
    ctx: FormScanCtx,
    *,
    ctm0: AffineMatrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0),
) -> None:
    """Walk PDF graphics state operators to collect CTM-scaled ``/Image`` placements."""
    if ctx.depth > ctx.budget.max_depth or not ctx.xobjs or b"Do" not in stream_bytes:
        return
    clean_bytes = strip_pdf_strings_and_comments(stream_bytes)
    stack: list[AffineMatrix] = [ctm0]
    for m in _OP_SCAN_RE.finditer(clean_bytes):
        tok = m.group(0)
        if tok == b"q":
            stack.append(stack[-1])
        elif tok == b"Q":
            if len(stack) > 1:
                stack.pop()
        elif m.group(1) is not None:
            name = m.group(1).decode("latin-1", errors="ignore")
            _handle_do_operator(name, ctx, stack[-1])
        else:
            mat = _read_prev_six_floats(clean_bytes, m.start())
            if mat is not None:
                stack[-1] = mul_affine(mat, stack[-1])


def union_rect_area(rects: list[Box]) -> float:
    """Compute exact union area of axis-aligned rectangles via vertical sweep."""
    if not rects:
        return 0.0
    xs = sorted({x for r in rects for x in (r[0], r[2])})
    total = 0.0
    for idx in range(len(xs) - 1):
        x0, x1 = xs[idx], xs[idx + 1]
        if x1 <= x0:
            continue
        intervals = sorted((r[1], r[3]) for r in rects if r[0] <= x0 and r[2] >= x1)
        if not intervals:
            continue
        cur_y0, cur_y1 = intervals[0]
        y_sum = 0.0
        for y0, y1 in intervals[1:]:
            if y0 <= cur_y1:
                cur_y1 = max(cur_y1, y1)
            else:
                y_sum += cur_y1 - cur_y0
                cur_y0, cur_y1 = y0, y1
        total += (x1 - x0) * (y_sum + (cur_y1 - cur_y0))
    return total


def _consolidate_tiles(
    placements: list[ImagePlacement], crop_area: float
) -> tuple[bool, Counter[tuple[str, str]], list[RasterGapSpec]]:
    counts = Counter(pl.asset_key for pl in placements)
    specs: list[RasterGapSpec] = []
    for key, cnt in counts.items():
        if cnt >= 10:
            rects = [pl.rect for pl in placements if pl.asset_key == key]
            specs.append(
                RasterGapSpec(
                    "suppression_summary",
                    f"Consolidated {cnt} repetitive tiles ({key[0]})",
                    count=cnt,
                    bbox=union_bounds(rects),
                )
            )
    micro_rects = [
        pl.rect
        for pl in placements
        if counts[pl.asset_key] < 10
        and max((pl.rect[2] - pl.rect[0]) * (pl.rect[3] - pl.rect[1]), 0.0) / crop_area
        < 0.005
    ]
    if len(micro_rects) >= 20:
        specs.append(
            RasterGapSpec(
                "suppression_summary",
                f"Consolidated {len(micro_rects)} micro-tiled placements",
                count=len(micro_rects),
                bbox=union_bounds(micro_rects),
            )
        )
    return len(micro_rects) >= 20, counts, specs


def classify_page_rasters(
    placements: list[ImagePlacement], crop_area: float
) -> tuple[float, bool, list[RasterGapSpec]]:
    """Classify clipped raster placements into coverage ratio, dominance flag, and gaps."""
    has_micro, counts, specs = _consolidate_tiles(placements, crop_area)
    non_spacers: list[Box] = []
    inline_hits = 0
    for pl in placements:
        if counts[pl.asset_key] >= 10:
            continue
        w, h = pl.rect[2] - pl.rect[0], pl.rect[3] - pl.rect[1]
        ratio = (w * h) / crop_area
        if ratio < 0.005 and (has_micro or min(w, h) <= 2.0):
            continue
        non_spacers.append(pl.rect)
        inline_hits += ratio >= 0.012
    cov = min(union_rect_area(non_spacers) / crop_area, 1.0)
    is_dom = cov >= 0.50
    if is_dom:
        specs.append(
            RasterGapSpec(
                "image_dominated",
                "Page raster coverage >= 50%",
                bbox=union_bounds(non_spacers),
            )
        )
    elif inline_hits > 0 or cov >= 0.012:
        specs.append(
            RasterGapSpec(
                "inline_raster_omission",
                "Page contains non-spacer inline raster image(s)",
                count=inline_hits or len(non_spacers),
                bbox=union_bounds(non_spacers),
            )
        )
    return cov, is_dom, specs
