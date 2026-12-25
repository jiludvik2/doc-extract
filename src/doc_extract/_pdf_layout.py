"""Private geometric row, gutter, and prose-column layout helpers for ``doc_extract.pdf``."""

from __future__ import annotations

import bisect
import itertools
from dataclasses import dataclass
from typing import TypeAlias

Box: TypeAlias = tuple[float, float, float, float]
_RowEdges: TypeAlias = tuple[list[list[float]], list[list[float]], list[list[float]]]


@dataclass(slots=True)
class TextFrag:
    """Single upright text fragment with PDF user-space bounding box."""

    text: str
    x0: float
    y0: float
    x1: float
    y1: float


def merge_boxes(a: Box, b: Box) -> Box:
    """Return the axis-aligned union bounding box of two rectangles."""
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def group_rows(frags: list[TextFrag]) -> list[list[TextFrag]]:
    """Group upright fragments into top-to-bottom horizontal rows sorted left-to-right."""
    ordered = sorted(frags, key=lambda f: (-((f.y0 + f.y1) * 0.5), f.x0))
    rows: list[list[TextFrag]] = []
    cur: list[TextFrag] = []
    cur_y, cur_y0 = 0.0, 0.0
    for frag in ordered:
        f_mid_y = (frag.y0 + frag.y1) * 0.5
        if cur and abs(f_mid_y - cur_y) > 2.5 and abs(frag.y0 - cur_y0) > 2.0:
            rows.append(sorted(cur, key=lambda f: f.x0))
            cur, cur_y, cur_y0 = [frag], f_mid_y, frag.y0
        else:
            if not cur:
                cur_y, cur_y0 = f_mid_y, frag.y0
            cur.append(frag)
    if cur:
        rows.append(sorted(cur, key=lambda f: f.x0))
    return rows


def _is_gutter_candidate(
    rows: list[list[TextFrag]], all_frags: list[TextFrag], mid: float
) -> bool:
    if any(f.x0 < mid < f.x1 for f in all_frags):
        return False
    left = [t for r in rows if (t := " ".join(f.text for f in r if f.x1 <= mid))]
    right = [t for r in rows if (t := " ".join(f.text for f in r if f.x0 >= mid))]
    if len(left) < 4 or len(right) < 4:
        return False
    if sum(1 for t in left if t.rstrip().endswith(":")) * 3 >= len(left):
        return False
    lwc, rwc = (
        sorted(len(t.split()) for t in left),
        sorted(len(t.split()) for t in right),
    )
    return lwc[len(lwc) // 2] >= 5 and rwc[len(rwc) // 2] >= 5


def detect_prose_gutter(rows: list[list[TextFrag]]) -> float | None:
    """Detect a clean vertical two-column prose gutter x-coordinate, if present."""
    all_frags = [f for row in rows for f in row]
    if len(all_frags) < 8:
        return None
    xs = sorted(
        {round(f.x0, 1) for f in all_frags} | {round(f.x1, 1) for f in all_frags}
    )
    best_gap, best_mid = 0.0, 0.0
    for a, b in itertools.pairwise(xs):
        if (b - a) >= 20.0 and (b - a) > best_gap:
            mid = (a + b) * 0.5
            if _is_gutter_candidate(rows, all_frags, mid):
                best_gap, best_mid = b - a, mid
    return best_mid if best_gap >= 20.0 else None


def _has_near(xs: list[float], x: float, min_n: int) -> bool:
    return (bisect.bisect_right(xs, x + 1.0) - bisect.bisect_left(xs, x - 1.0)) >= min_n


def _nbr_col_aligned(
    rows: list[list[TextFrag]],
    nbr_xs: _RowEdges,
    idx: int,
    col_i: int,
    prev: TextFrag,
) -> bool:
    row, frag = rows[idx], rows[idx][col_i]
    rx0, rx1, rix1 = nbr_xs
    is_inner = col_i < len(row) - 1
    is_num = (
        len(row) == 2
        and len(frag.text.split()) <= 3
        and any(c.isdigit() for c in frag.text)
    )
    for n in (idx - 1, idx + 1):
        if not (0 <= n < len(rows)) or len(rows[n]) < 2:
            continue
        r = rows[n]
        if (
            _has_near(rx0[n], frag.x0, 1)
            or _has_near(rx1[n], prev.x1, 1)
            or (is_inner and _has_near(rix1[n], frag.x1, 1))
            or (
                is_num
                and len(r) == 2
                and (r[1].x0 - r[0].x1) >= 22.0
                and abs(r[1].x1 - frag.x1) <= 1.0
                and abs(r[0].y0 - row[0].y0) <= 24.0
                and not r[0].text.rstrip().endswith(":")
            )
        ):
            return True
    return False


def merge_unaligned_prose_gaps(rows: list[list[TextFrag]]) -> list[list[TextFrag]]:
    """Merge non-tabular wide inline gaps while preserving aligned table columns."""
    rx0 = [sorted(f.x0 for f in r[1:]) if len(r) >= 2 else [] for r in rows]
    rx1 = [sorted(f.x1 for f in r[:-1]) if len(r) >= 2 else [] for r in rows]
    rix1 = [sorted(f.x1 for f in r[1:-1]) if len(r) >= 3 else [] for r in rows]
    x0_xs, x1_xs, ix1_xs = (sorted(x for xs in g for x in xs) for g in (rx0, rx1, rix1))
    nbr_xs: _RowEdges = (rx0, rx1, rix1)
    out: list[list[TextFrag]] = []
    for idx, row in enumerate(rows):
        if len(row) < 2:
            out.append(row)
            continue
        merged, last_i = [row[0]], len(row) - 1
        for col_i, frag in enumerate(row[1:], start=1):
            prev = merged[-1]
            if (
                (frag.x0 - prev.x1) >= 22.0
                or (len(row) == 2 and prev.text.rstrip().endswith(":"))
                or _nbr_col_aligned(rows, nbr_xs, idx, col_i, prev)
                or _has_near(x0_xs, frag.x0, 4)
                or _has_near(x1_xs, prev.x1, 4)
                or (col_i < last_i and _has_near(ix1_xs, frag.x1, 4))
            ):
                merged.append(frag)
                continue
            box = merge_boxes(
                (prev.x0, prev.y0, prev.x1, prev.y1),
                (frag.x0, frag.y0, frag.x1, frag.y1),
            )
            merged[-1] = TextFrag(f"{prev.text} {frag.text}", *box)
        out.append(merged)
    return out


def needs_kv_regroup(rows: list[list[TextFrag]]) -> bool:
    """Return True when vertical key/value blocks need horizontal row regrouping."""
    ys = [(r[0].y0 + r[0].y1) * 0.5 for r in rows]
    for j in range(1, len(ys)):
        if ys[j] <= ys[j - 1] + 10.0:
            continue
        k = j + 1
        while k < len(rows) and ys[k] <= ys[k - 1] + 5.0 and ys[k] >= ys[j - 1] - 15.0:
            k += 1
        lo, hi = min(ys[j:k]) - 10.0, max(ys[j:k]) + 10.0
        pre = [rows[i] for i in range(j) if lo <= ys[i] <= hi]
        kv = sum(
            1
            for r in pre
            if r[-1].text.rstrip().endswith(":")
            and len(" ".join(f.text for f in r).split()) <= 10
        )
        if (
            kv >= 3
            and kv * 2 >= len(pre)
            and max(f.x1 for r in pre for f in r)
            <= min(f.x0 for r in rows[j:k] for f in r) + 2.0
        ):
            return True
    return False
