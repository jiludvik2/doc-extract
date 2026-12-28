"""Private PDFium page angle, orthogonal chrome, and vector-rule extraction helpers."""

from __future__ import annotations

import ctypes
import math
from collections import Counter
from typing import TypeAlias

import pypdfium2

from doc_extract._pdf.layout import TextFrag
from doc_extract._pdf.tables import PageRules

Box: TypeAlias = tuple[float, float, float, float]


def rotate_box_upright(box: Box, rotation: int) -> Box:
    """Rotate a PDF user-space bounding box into upright reading coordinates."""
    x0, y0, x1, y1 = box
    rot = rotation % 360
    if rot == 90:
        return (y0, -x1, y1, -x0)
    if rot == 180:
        return (-x1, -y1, -x0, -y0)
    return (-y1, x0, -y0, x1) if rot == 270 else box


def to_upright_page_box(upright_box: Box, ucbox: Box) -> Box:
    """Translate an upright bounding box into clamped CropBox-relative PDF points."""
    max_w = max(ucbox[2] - ucbox[0], 0.0)
    max_h = max(ucbox[3] - ucbox[1], 0.0)
    x0 = min(max(upright_box[0] - ucbox[0], 0.0), max_w)
    y0 = min(max(upright_box[1] - ucbox[1], 0.0), max_h)
    x1 = min(max(upright_box[2] - ucbox[0], x0), max_w)
    y1 = min(max(upright_box[3] - ucbox[1], y0), max_h)
    return (round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2))


def snap_cardinal_angle(raw_rad: float) -> int | None:
    """Snap a PDFium character angle in radians to {0, 90, 180, 270} within ±15°."""
    deg = math.degrees(raw_rad) % 360.0
    for target in (0, 90, 180, 270):
        diff = abs(deg - target)
        if min(diff, 360.0 - diff) <= 15.0:
            return target
    return None


def detect_page_angles(
    tp: pypdfium2.PdfTextPage, n_chars: int, fallback_rot: int
) -> tuple[int, int, bool]:
    """Return ``(dominant_angle, effective_rotation, has_orthogonal_text)``."""
    raw = tp.raw
    get_uni = pypdfium2.raw.FPDFText_GetUnicode
    get_ang = pypdfium2.raw.FPDFText_GetCharAngle
    counts: Counter[int] = Counter()
    total = 0
    for idx in range(n_chars):
        code = int(get_uni(raw, idx))
        if code <= 32:
            continue
        total += 1
        card = snap_cardinal_angle(float(get_ang(raw, idx)))
        if card is not None:
            counts[card] += 1
    if total == 0 or not counts:
        return (360 - fallback_rot) % 360, fallback_rot, False
    dom_ang, dom_cnt = counts.most_common(1)[0]
    if dom_cnt * 5 < total * 3:
        return (360 - fallback_rot) % 360, fallback_rot, False
    eff_rot = (360 - dom_ang) % 360
    ortho_set = ((dom_ang + 90) % 360, (dom_ang + 270) % 360)
    has_ortho = any(counts.get(a, 0) >= 3 for a in ortho_set)
    return dom_ang, eff_rot, has_ortho


def join_ortho_row(frags: list[TextFrag]) -> str:
    """Join rotated margin-chrome fragments on one upright line with clean spacing."""
    if not frags:
        return ""
    parts = [frags[0].text]
    prev = frags[0]
    for frag in frags[1:]:
        gap = frag.x0 - prev.x1
        no_space = (
            gap <= 1.2
            or prev.text.endswith(("\u2014", "\u2013", "-"))
            or frag.text.startswith(("\u2014", "\u2013", "-"))
        )
        parts.append(frag.text if no_space else f" {frag.text}")
        prev = frag
    return "".join(parts)


def wide_raw_gap(b1: Box, b2: Box) -> bool:
    """Return True when two character boxes have a wide horizontal or vertical gap."""
    sep_x = max(b1[0], b2[0]) - min(b1[2], b2[2])
    sep_y = max(b1[1], b2[1]) - min(b1[3], b2[3])
    if sep_x <= 12.0 and sep_y <= 12.0:
        return False
    lim = max(
        12.0,
        max(b1[2] - b1[0], b1[3] - b1[1], b2[2] - b2[0], b2[3] - b2[1], 0.0) * 1.1,
    )
    return sep_x > lim or sep_y > lim


def axis_y_jump(b1: Box, b2: Box) -> bool:
    """Return True when two character boxes sit on non-overlapping vertical baselines."""
    if max(b1[1], b2[1]) < min(b1[3], b2[3]):
        return False
    max_h = max(b1[3] - b1[1], b2[3] - b2[1], 0.0)
    return abs((b1[1] + b1[3] - b2[1] - b2[3]) * 0.5) > max(4.0, max_h * 0.55)


def is_sub_frag_gap(prev_ch: str, nxt_ch: str, ub1: Box, ub2: Box) -> bool:
    """Return True when an inline gap warrants a finer table-grid sub-fragment split."""
    char_h = max(ub1[3] - ub1[1], ub2[3] - ub2[1], 1.0)
    if prev_ch == "%" and (nxt_ch.isdigit() or nxt_ch in ("(", "-")):
        ph = max(ub1[3] - ub1[1], 1.0)
        is_sup = (ub2[3] - ub2[1]) < 0.66 * ph and ub2[1] > ub1[1] + 0.36 * ph
        if not is_sup:
            return (ub2[0] - ub1[2]) >= max(3.4, 0.65 * char_h)
    is_prose_join = (nxt_ch.islower() and (prev_ch.isalnum() or prev_ch in "),.")) or (
        prev_ch == "1" and nxt_ch.isalpha()
    )
    min_sub_gap = max(6.0, 0.90 * char_h) if is_prose_join else max(4.2, 0.65 * char_h)
    return (ub2[0] - ub1[2]) >= min_sub_gap


def filter_offpage_rows(
    rows: list[list[TextFrag]], cbox: Box, rot: int
) -> list[list[TextFrag]]:
    """Drop text fragments wholly outside the upright page CropBox."""
    ux0, uy0, ux1, uy1 = rotate_box_upright(cbox, rot)
    if ux1 <= ux0 or uy1 <= uy0:
        return rows
    kept_rows: list[list[TextFrag]] = []
    for row in rows:
        kept = [
            f
            for f in row
            if not (
                f.x1 < ux0 - 0.5
                or f.x0 > ux1 + 0.5
                or f.y1 < uy0 - 0.5
                or f.y0 > uy1 + 0.5
            )
        ]
        if kept:
            kept_rows.append(kept)
    return kept_rows


def extract_page_rules(page: pypdfium2.PdfPage, rot: int) -> PageRules:
    """Extract thin axis-aligned vertical and horizontal PDF vector rules without rendering."""
    n_objs = int(pypdfium2.raw.FPDFPage_CountObjects(page.raw))
    if n_objs == 0 or n_objs > 5000:
        return PageRules()
    get_obj = pypdfium2.raw.FPDFPage_GetObject
    get_type = pypdfium2.raw.FPDFPageObj_GetType
    get_bounds = pypdfium2.raw.FPDFPageObj_GetBounds
    left, bottom, right, top = (ctypes.c_float() for _ in range(4))
    l_ref, b_ref = ctypes.byref(left), ctypes.byref(bottom)
    r_ref, t_ref = ctypes.byref(right), ctypes.byref(top)
    vlines: list[tuple[float, float, float]] = []
    hlines: list[tuple[float, float, float]] = []
    for oi in range(n_objs):
        obj = get_obj(page.raw, oi)
        if int(get_type(obj)) != 2:
            continue
        if not get_bounds(obj, l_ref, b_ref, r_ref, t_ref):
            continue
        ux0, uy0, ux1, uy1 = rotate_box_upright(
            (left.value, bottom.value, right.value, top.value), rot
        )
        w, h = ux1 - ux0, uy1 - uy0
        if w <= 2.5 and h >= 18.0:
            vlines.append(((ux0 + ux1) * 0.5, uy0, uy1))
        elif h <= 2.5 and w >= 35.0:
            hlines.append(((uy0 + uy1) * 0.5, ux0, ux1))
    return PageRules(tuple(vlines), tuple(hlines))
