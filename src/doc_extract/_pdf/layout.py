"""Private geometric row, gutter, prose-column, KV, and table layout helpers."""

from __future__ import annotations

import bisect
import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import TypeAlias

Box: TypeAlias = tuple[float, float, float, float]
_RowEdges: TypeAlias = tuple[list[list[float]], list[list[float]], list[list[float]]]

_BULLET_MARKERS = frozenset(
    {
        "\u2022",
        "\u00b7",
        "-",
        "\u2013",
        "\u25aa",
        "\u25e6",
        "\u25cb",
        "\u25a0",
        "\u25a1",
        "*",
        "\u27a2",
        "\u27a4",
    }
)
_LIST_CLAUSE_RE = re.compile(
    r"^(?:\d+(?:\.\d+)+\.?|\d+\.|[A-Za-z]\.|\([a-z0-9ivx]{1,4}\))$"
)
_ORDINAL_START_RE = re.compile(r"^(?:st|nd|rd|th)(?:\b|[\s,.;:)\]])", re.IGNORECASE)
_SUBLIST_START_RE = re.compile(
    r"^(?:[\u2022\u00b7\-\u2013\u25aa\u25e6\u25cb\u25a0\u25a1*\u27a2\u27a4]\s|[a-z]\.\s|o\s|\([ivx0-9a-z]{1,4}\)\s)"
)
_NUMERIC_OR_UNIT_RE = re.compile(
    r"^(?:[-\u2013\u2014]+%?|"
    r"[£$€¥₦]?[-+\u2013\u2014]?\(?\d[\d,.\s]*%?\)?%?[A-Za-z]{0,2}|"
    r"[£$€¥₦]?[-+\u2013\u2014]?\(?\d[\d,.]*(?:%|\)%?|%\))\s+\d{1,2}|"
    r"[£$€¥₦][A-Za-z]?|%|Note|n/a)$",
    re.IGNORECASE,
)


@dataclass(slots=True)
class TextFrag:
    """Single upright text fragment with PDF user-space bounding box."""

    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    sub_frags: tuple[tuple[str, float, float], ...] = ()


@dataclass(slots=True)
class _KvEntry:
    leading: list[TextFrag]
    key_parts: list[str]
    key_box: Box
    key_closed: bool
    key_x0: float
    val_parts: list[str]
    val_box: Box | None
    last_y0: float
    last_key_y0: float
    last_val_y0: float | None


def merge_boxes(a: Box, b: Box) -> Box:
    """Return the axis-aligned union bounding box of two rectangles."""
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def _frag_box(f: TextFrag) -> Box:
    return (f.x0, f.y0, f.x1, f.y1)


class _DisjointSpans:
    """Chunked sorted disjoint [lo, hi] intervals for O(log K) insert and overlap queries."""

    __slots__ = ("chunks", "starts")

    def __init__(self) -> None:
        self.starts: list[float] = []
        self.chunks: list[list[tuple[float, float]]] = []

    def add(self, lo: float, hi: float) -> None:
        if not self.chunks:
            self.starts.append(lo)
            self.chunks.append([(lo, hi)])
            return
        ci = max(0, bisect.bisect_right(self.starts, lo) - 1)
        if ci > 0 and self.chunks[ci - 1][-1][1] >= lo:
            ci -= 1
        while ci + 1 < len(self.chunks) and self.starts[ci + 1] <= hi:
            self.chunks[ci].extend(self.chunks.pop(ci + 1))
            self.starts.pop(ci + 1)
        chunk = self.chunks[ci]
        i = bisect.bisect_left(chunk, (lo, -math.inf))
        if i > 0 and chunk[i - 1][1] >= lo:
            i -= 1
        j = i
        while j < len(chunk) and chunk[j][0] <= hi:
            lo = min(lo, chunk[j][0])
            hi = max(hi, chunk[j][1])
            j += 1
        chunk[i:j] = [(lo, hi)]
        self.starts[ci] = chunk[0][0]
        while len(chunk) > 256:
            mid = len(chunk) // 2
            right = chunk[mid:]
            del chunk[mid:]
            self.chunks.insert(ci + 1, right)
            self.starts.insert(ci + 1, right[0][0])
            ci += 1
            chunk = right

    def has_overlap(self, q0: float, q1: float, min_ov: float) -> bool:
        if not self.chunks or (min_ov >= 0.0 and q1 - q0 <= min_ov):
            return False
        target = q1 - min_ov
        ci = bisect.bisect_left(self.starts, target) - 1
        if ci < 0:
            return False
        chunk = self.chunks[ci]
        k = bisect.bisect_left(chunk, (target, -math.inf)) - 1
        lo, hi = chunk[k]
        return (min(q1, hi) - max(q0, lo)) > min_ov


class _RowSpanIndex:
    """Exact O(log K) near-overlap (>-1pt) and wide-overlap (>2pt) row span index."""

    __slots__ = ("raw", "wide")

    def __init__(self) -> None:
        self.raw = _DisjointSpans()
        self.wide = _DisjointSpans()

    def add(self, q0: float, q1: float) -> None:
        self.raw.add(q0, q1)
        if q1 - q0 > 2.0:
            self.wide.add(q0, q1)

    def has_near_overlap(self, q0: float, q1: float) -> bool:
        return self.raw.has_overlap(q0, q1, -1.0)

    def has_wide_overlap(self, q0: float, q1: float) -> bool:
        return self.wide.has_overlap(q0, q1, 2.0)


def _same_row(
    frag: TextFrag,
    spans: _RowSpanIndex,
    cur_mid_y: float,
    anchor: tuple[float, float],
) -> bool:
    anchor_y0, anchor_y1 = anchor
    f_mid_y = (frag.y0 + frag.y1) * 0.5
    base_match = abs(f_mid_y - cur_mid_y) <= 2.5 or abs(frag.y0 - anchor_y0) <= 2.0
    if base_match and not (
        abs(f_mid_y - cur_mid_y) > 1.5 and spans.has_wide_overlap(frag.x0, frag.x1)
    ):
        return True
    if spans.has_near_overlap(frag.x0, frag.x1):
        return False
    ov = min(frag.y1, anchor_y1) - max(frag.y0, anchor_y0)
    min_h = min(max(frag.y1 - frag.y0, 0.5), max(anchor_y1 - anchor_y0, 0.5))
    max_h = max(frag.y1 - frag.y0, anchor_y1 - anchor_y0, 1.0)
    min_ov_ratio = 0.55 if abs(f_mid_y - cur_mid_y) > 4.0 else 0.40
    return ov >= min_ov_ratio * min_h and abs(f_mid_y - cur_mid_y) <= max(
        5.5, 0.75 * max_h
    )


def group_rows(frags: list[TextFrag]) -> list[list[TextFrag]]:
    """Group upright fragments into top-to-bottom horizontal rows sorted left-to-right."""
    ordered = sorted(frags, key=lambda f: (-((f.y0 + f.y1) * 0.5), f.x0))
    rows: list[list[TextFrag]] = []
    cur: list[TextFrag] = []
    spans = _RowSpanIndex()
    cur_mid_y = 0.0
    anchor = (0.0, 0.0)
    for frag in ordered:
        if cur and not _same_row(frag, spans, cur_mid_y, anchor):
            rows.append(sorted(cur, key=lambda f: f.x0))
            cur = []
            spans = _RowSpanIndex()
        if not cur:
            cur_mid_y = (frag.y0 + frag.y1) * 0.5
            anchor = (frag.y0, frag.y1)
        cur.append(frag)
        spans.add(frag.x0, frag.x1)
    if cur:
        rows.append(sorted(cur, key=lambda f: f.x0))
    return rows


def _should_tight_merge(prev: TextFrag, frag: TextFrag) -> bool:
    gap = frag.x0 - prev.x1
    if gap < -1.5 or gap > 1.2 or not prev.text or not frag.text:
        return False
    if (prev.text[-1].isdigit() or prev.text[-1] in ("%", ")")) and frag.text[
        0
    ].isdigit():
        return False
    if prev.text[-1].isdigit() and _ORDINAL_START_RE.match(frag.text):
        return True
    prev_h = max(prev.y1 - prev.y0, 0.1)
    frag_h = max(frag.y1 - frag.y0, 0.1)
    return gap <= 0.9 and (frag.y0 > prev.y0 + 1.0 or frag_h < prev_h * 0.85)


def _merge_sub_frags(
    prev: TextFrag, frag: TextFrag, *, glue: str
) -> tuple[tuple[str, float, float], ...]:
    if glue == "":
        ps = prev.sub_frags if prev.sub_frags else ((prev.text, prev.x0, prev.x1),)
        fs = frag.sub_frags if frag.sub_frags else ((frag.text, frag.x0, frag.x1),)
        last_txt, last_x0, _ = ps[-1]
        first_txt, _, first_x1 = fs[0]
        return (*ps[:-1], (f"{last_txt}{first_txt}", last_x0, first_x1), *fs[1:])
    if not prev.sub_frags and not frag.sub_frags:
        gap = frag.x0 - prev.x1
        if gap < 6.0:
            return ()
        prev_last = prev.text.rsplit(None, 1)[-1] if prev.text.split() else ""
        frag_first = frag.text.split(None, 1)[0] if frag.text.split() else ""
        if gap < 12.0 and not (
            _is_numeric_or_unit_cell(prev_last) or _is_numeric_or_unit_cell(frag_first)
        ):
            return ()
    ps = prev.sub_frags if prev.sub_frags else ((prev.text, prev.x0, prev.x1),)
    fs = frag.sub_frags if frag.sub_frags else ((frag.text, frag.x0, frag.x1),)
    return (*ps, *fs)


def merge_tight_inline_frags(rows: list[list[TextFrag]]) -> list[list[TextFrag]]:
    """Rejoin tightly kerned ordinals and raised inline superscripts onto prior tokens."""
    out: list[list[TextFrag]] = []
    for row in rows:
        if len(row) < 2:
            out.append(row)
            continue
        merged = [row[0]]
        for frag in row[1:]:
            prev = merged[-1]
            if _should_tight_merge(prev, frag):
                box = merge_boxes(_frag_box(prev), _frag_box(frag))
                subs = _merge_sub_frags(prev, frag, glue="")
                merged[-1] = TextFrag(f"{prev.text}{frag.text}", *box, subs)
            else:
                merged.append(frag)
        out.append(merged)
    return out


def _has_numeric_heavy_side(left: list[str], right: list[str]) -> bool:
    for side in (left, right):
        toks = [tok for line in side for tok in line.split()]
        if (
            toks
            and sum(1 for tok in toks if _is_numeric_or_unit_cell(tok)) * 5
            >= len(toks) * 2
        ):
            return True
    return False


def _side_has_aligned_columns(side_rows: list[list[TextFrag]]) -> bool:
    multi_x0: Counter[int] = Counter()
    multi_x1: Counter[int] = Counter()
    multi_n = 0
    short_col_rows = 0
    for row in side_rows:
        spans: list[tuple[str, float, float]] = []
        for f in row:
            if f.sub_frags:
                spans.extend(f.sub_frags)
            else:
                spans.append((f.text, f.x0, f.x1))
        if spans:
            lead = spans[0][0].strip()
            if lead in _BULLET_MARKERS or _LIST_CLAUSE_RE.match(lead):
                spans = spans[1:]
        if len(spans) >= 2:
            multi_n += 1
            multi_x0[round(spans[1][1] / 3.0)] += 1
            multi_x1[round(spans[1][2] / 3.0)] += 1
            if any(len(t.split()) <= 2 for t, _, _ in spans):
                short_col_rows += 1
    if multi_n < 4 or multi_n * 5 < len(side_rows) * 2 or short_col_rows * 2 < multi_n:
        return False
    best_x0 = multi_x0.most_common(1)[0][1]
    best_x1 = multi_x1.most_common(1)[0][1]
    return max(best_x0, best_x1) >= 4 and max(best_x0, best_x1) * 5 >= multi_n * 2


def _is_narrow_prose_columns(
    lf_ov: list[list[TextFrag]],
    rf_ov: list[list[TextFrag]],
    lwc: list[int],
    rwc: list[int],
) -> bool:
    if len(lf_ov) < 6 or len(rf_ov) < 6:
        return False
    if any(len(r) > 1 for r in lf_ov) or any(len(r) > 1 for r in rf_ov):
        return False
    l_w = max(f.x1 for r in lf_ov for f in r) - min(f.x0 for r in lf_ov for f in r)
    r_w = max(f.x1 for r in rf_ov for f in r) - min(f.x0 for r in rf_ov for f in r)
    return (
        l_w <= 155.0
        and r_w <= 155.0
        and lwc[len(lwc) // 2] >= 3
        and rwc[len(rwc) // 2] >= 3
    )


def _gutter_overlap_rows(
    lf_rows: list[list[TextFrag]], rf_rows: list[list[TextFrag]]
) -> tuple[list[list[TextFrag]], list[list[TextFrag]]]:
    ov_lo = (
        max(
            min(f.y0 for r in lf_rows for f in r), min(f.y0 for r in rf_rows for f in r)
        )
        - 16.0
    )
    ov_hi = (
        min(
            max(f.y1 for r in lf_rows for f in r), max(f.y1 for r in rf_rows for f in r)
        )
        + 16.0
    )
    return (
        [r for r in lf_rows if r[0].y1 >= ov_lo and r[0].y0 <= ov_hi],
        [r for r in rf_rows if r[0].y1 >= ov_lo and r[0].y0 <= ov_hi],
    )


def _is_gutter_band(band: list[list[TextFrag]], mid: float) -> bool:
    lf_rows = [lr for r in band if (lr := [f for f in r if (f.x0 + f.x1) * 0.5 <= mid])]
    rf_rows = [rr for r in band if (rr := [f for f in r if (f.x0 + f.x1) * 0.5 > mid])]
    if len(lf_rows) < 4 or len(rf_rows) < 4:
        return False
    lf_ov, rf_ov = _gutter_overlap_rows(lf_rows, rf_rows)
    lfc = sorted(len(lr) for lr in lf_rows)
    rfc = sorted(len(rr) for rr in rf_rows)
    if (
        len(lf_ov) < 3
        or len(rf_ov) < 3
        or lfc[len(lfc) // 2] > 2
        or rfc[len(rfc) // 2] > 2
    ):
        return False
    unm_r = _right_unmatched_y_count(lf_rows, rf_rows)
    unm_l = _right_unmatched_y_count(rf_rows, lf_rows)
    lo_n, hi_n = min(len(lf_rows), len(rf_rows)), max(len(lf_rows), len(rf_rows))
    desync_y = (
        unm_r >= 6
        and unm_r * 2 >= len(rf_rows)
        and unm_l >= 3
        and unm_l * 3 >= len(lf_rows)
        and hi_n * 2 <= 3 * lo_n
    )
    if not desync_y and (
        _side_has_aligned_columns(lf_rows) or _side_has_aligned_columns(rf_rows)
    ):
        return False
    left_all = [" ".join(f.text for f in lr) for lr in lf_rows]
    right_all = [" ".join(f.text for f in rr) for rr in rf_rows]
    colon_cnt = sum(1 for t in left_all if t.rstrip().endswith(":"))
    unbalanced = colon_cnt > 0 and hi_n * 2 > 3 * lo_n
    kv_like = colon_cnt * 3 >= len(left_all) or (
        left_all[-1].rstrip().endswith(":")
        and any(t.strip() == "Not Applicable" for t in right_all)
    )
    if unbalanced or kv_like or _has_numeric_heavy_side(left_all, right_all):
        return False
    lwc = sorted(len(" ".join(f.text for f in lr).split()) for lr in lf_ov)
    rwc = sorted(len(" ".join(f.text for f in rr).split()) for rr in rf_ov)
    min_w = 4 if desync_y else 5
    return (
        lwc[len(lwc) // 2] >= min_w and rwc[len(rwc) // 2] >= min_w
    ) or _is_narrow_prose_columns(lf_ov, rf_ov, lwc, rwc)


def _is_alpha_text(text: str) -> bool:
    s = text.strip()
    if not s or _is_numeric_or_unit_cell(s):
        return False
    return sum(1 for c in s if c.isalpha()) >= 3


def _merge_collinear_hlines(
    hlines: tuple[tuple[float, float, float], ...],
) -> list[tuple[float, float, float]]:
    if not hlines:
        return []
    ordered = sorted(hlines, key=lambda s: (s[0], s[1]))
    groups: list[list[tuple[float, float, float]]] = [[ordered[0]]]
    for seg in ordered[1:]:
        if abs(seg[0] - groups[-1][0][0]) <= 2.5:
            groups[-1].append(seg)
        else:
            groups.append([seg])
    merged: list[tuple[float, float, float]] = []
    for grp in groups:
        avg_y = sum(s[0] for s in grp) / len(grp)
        ivs = sorted((s[1], s[2]) for s in grp)
        lo, hi = ivs[0]
        for a, b in ivs[1:]:
            if a <= hi + 4.0:
                hi = max(hi, b)
            else:
                merged.append((avg_y, lo, hi))
                lo, hi = a, b
        merged.append((avg_y, lo, hi))
    return merged


def _right_unmatched_y_count(
    left_rows: list[list[TextFrag]], right_rows: list[list[TextFrag]]
) -> int:
    left_ys = sorted((r[0].y0 + r[0].y1) * 0.5 for r in left_rows)
    unmatched = 0
    for r in right_rows:
        ry = (r[0].y0 + r[0].y1) * 0.5
        lo = bisect.bisect_left(left_ys, ry - 3.0)
        hi = bisect.bisect_right(left_ys, ry + 3.0)
        if lo == hi:
            unmatched += 1
    return unmatched


def _right_half_is_independent_page(
    left_rows: list[list[TextFrag]],
    right_rows: list[list[TextFrag]],
    *,
    page_width: float,
) -> tuple[bool, int]:
    unmatched_y = _right_unmatched_y_count(left_rows, right_rows)
    if page_width < 1000.0:
        return unmatched_y >= 4, unmatched_y
    right_multi = sum(1 for r in right_rows if len(r) >= 2)
    right_prose = sum(
        1 for r in right_rows if len(" ".join(f.text for f in r).split()) >= 7
    )
    return (
        right_multi >= 4 or right_prose >= 4 or unmatched_y >= 4,
        unmatched_y,
    )


def _body_x_gaps(
    frags: list[TextFrag], lo_x: float, hi_x: float, min_gap: float
) -> list[tuple[float, float]]:
    if not frags:
        return []
    ivs = sorted((f.x0, f.x1) for f in frags)
    hi = ivs[0][1]
    out: list[tuple[float, float]] = []
    for x0, x1 in ivs[1:]:
        if x0 - hi >= min_gap:
            mid = (hi + x0) * 0.5
            if lo_x <= mid <= hi_x:
                out.append((x0 - hi, mid))
        if x1 > hi:
            hi = x1
    return out


@dataclass(frozen=True, slots=True)
class _FoldScanCtx:
    rows: list[list[TextFrag]]
    all_frags: list[TextFrag]
    page_x0: float
    page_width: float
    body_y: tuple[float, float]
    c_min_x: float
    c_span: float
    merged_h: list[tuple[float, float, float]]


def _is_valid_fold_split(
    ctx: _FoldScanCtx, fold_mid: float, *, is_asymmetric: bool
) -> bool:
    by0, by1 = ctx.body_y
    if sum(1 for f in ctx.all_frags if f.x0 < fold_mid < f.x1) > 2:
        return False
    cross_h = sum(
        1
        for hy, x0, x1 in ctx.merged_h
        if by0 <= hy <= by1 and x0 < fold_mid - 10.0 and x1 > fold_mid + 10.0
    )
    if cross_h >= 2:
        return False
    left_rows = [
        lr
        for r in ctx.rows
        if (lr := [f for f in r if (f.x0 + f.x1) * 0.5 <= fold_mid])
    ]
    right_rows = [
        rr for r in ctx.rows if (rr := [f for f in r if (f.x0 + f.x1) * 0.5 > fold_mid])
    ]
    if len(left_rows) < 6 or len(right_rows) < 6:
        return False
    right_alpha = sum(1 for r in right_rows if _is_alpha_text(r[0].text))
    right_num = sum(1 for r in right_rows if _is_numeric_or_unit_cell(r[0].text))
    if (
        right_alpha < 5
        or right_alpha * 2 < len(right_rows)
        or right_num * 3 > len(right_rows)
    ):
        return False
    indep, unmatched_y = _right_half_is_independent_page(
        left_rows, right_rows, page_width=ctx.page_width
    )
    return indep and not (
        is_asymmetric and (unmatched_y < 6 or right_alpha * 10 < len(right_rows) * 6)
    )


def _select_best_fold(
    ctx: _FoldScanCtx, raw_cands: list[tuple[float, float]]
) -> float | None:
    best_central: tuple[float, float] | None = None
    best_asym: tuple[float, float] | None = None
    seen: set[int] = set()
    for gap, mid in sorted(raw_cands, reverse=True):
        key = round(mid)
        if key in seen:
            continue
        seen.add(key)
        p_frac = (mid - ctx.page_x0) / ctx.page_width
        c_frac = (mid - ctx.c_min_x) / ctx.c_span
        is_central = (0.45 <= p_frac <= 0.55) or (0.45 <= c_frac <= 0.55)
        if not _is_valid_fold_split(ctx, mid, is_asymmetric=not is_central):
            continue
        if is_central:
            if best_central is None or gap > best_central[0]:
                best_central = (gap, mid)
        elif best_asym is None or gap > best_asym[0]:
            best_asym = (gap, mid)
    if best_central is not None:
        return best_central[1]
    return None if best_asym is None else best_asym[1]


def _detect_panel_fold(
    rows: list[list[TextFrag]],
    *,
    page_x0: float,
    page_width: float,
    page_y_span: tuple[float, float],
    hlines: tuple[tuple[float, float, float], ...] = (),
) -> float | None:
    all_frags = [f for r in rows for f in r]
    if len(all_frags) < 20:
        return None
    min_y = min(f.y0 for f in all_frags)
    max_y = max(f.y1 for f in all_frags)
    if max_y - min_y <= 100.0:
        return None
    py0, py1 = page_y_span
    page_h = py1 - py0
    body_y = (py0 + 0.08 * page_h, py0 + 0.88 * page_h)
    body = [f for f in all_frags if body_y[0] <= f.y0 and f.y1 <= body_y[1]]
    if len(body) < 16:
        return None
    c_min_x = min(f.x0 for f in body)
    c_span = max(f.x1 for f in body) - c_min_x
    if c_span < 350.0:
        return None
    ctx = _FoldScanCtx(
        rows=rows,
        all_frags=all_frags,
        page_x0=page_x0,
        page_width=page_width,
        body_y=body_y,
        c_min_x=c_min_x,
        c_span=c_span,
        merged_h=_merge_collinear_hlines(hlines),
    )
    raw_cands = _body_x_gaps(
        all_frags, page_x0 + 0.45 * page_width, page_x0 + 0.55 * page_width, 36.0
    ) + _body_x_gaps(body, c_min_x + 0.24 * c_span, c_min_x + 0.76 * c_span, 12.0)
    return _select_best_fold(ctx, raw_cands)


def detect_two_page_fold(
    rows: list[list[TextFrag]],
    *,
    page_box: Box,
    hlines: tuple[tuple[float, float, float], ...] = (),
) -> float | None:
    """Return a non-numeric-leading fold X coordinate inside a landscape sheet, or None."""
    page_x0, page_y0, page_x1, page_y1 = page_box
    page_width = page_x1 - page_x0
    page_height = page_y1 - page_y0
    if (
        len(rows) < 6
        or page_width < 720.0
        or page_height <= 0.0
        or page_width <= page_height * 1.25
    ):
        return None
    return _detect_panel_fold(
        rows,
        page_x0=page_x0,
        page_width=page_width,
        page_y_span=(page_y0, page_y1),
        hlines=hlines,
    )


def detect_subpanel_fold(
    rows: list[list[TextFrag]],
    *,
    page_x0: float,
    page_width: float,
    page_y_span: tuple[float, float] = (0.0, 595.0),
    hlines: tuple[tuple[float, float, float], ...] = (),
) -> float | None:
    """Return an interior fold X coordinate when a sub-panel meets width and gutter invariants."""
    if len(rows) < 6 or page_width < 460.0:
        return None
    return _detect_panel_fold(
        rows,
        page_x0=page_x0,
        page_width=page_width,
        page_y_span=page_y_span,
        hlines=hlines,
    )


def _is_gutter_barrier(row: list[TextFrag], mid: float) -> bool:
    if any(f.x0 < mid < f.x1 for f in row):
        return True
    spans: list[tuple[str, float, float]] = []
    for f in row:
        if f.sub_frags:
            spans.extend(f.sub_frags)
        else:
            spans.append((f.text, f.x0, f.x1))
    if len(spans) < 4:
        return False
    has_l = any((x0 + x1) * 0.5 <= mid for _, x0, x1 in spans)
    has_r = any((x0 + x1) * 0.5 > mid for _, x0, x1 in spans)
    if not (has_l and has_r):
        return False
    return sum(1 for t, _, _ in spans if _is_numeric_or_unit_cell(t)) >= 3


def _score_gutter_bands(rows: list[list[TextFrag]], mid: float) -> int:
    band: list[list[TextFrag]] = []
    score = 0
    for row in rows:
        if _is_gutter_barrier(row, mid):
            if band and _is_gutter_band(band, mid):
                score += len(band)
            band.clear()
        else:
            band.append(row)
    if band and _is_gutter_band(band, mid):
        score += len(band)
    return score


def _partition_gutter_bands(
    rows: list[list[TextFrag]], mid: float, depth: int
) -> list[list[TextFrag]]:
    out: list[list[TextFrag]] = []
    band: list[list[TextFrag]] = []

    def _flush() -> None:
        if not band:
            return
        if _is_gutter_band(band, mid):
            left_rows = [
                lr for r in band if (lr := [f for f in r if (f.x0 + f.x1) * 0.5 <= mid])
            ]
            right_rows = [
                rr for r in band if (rr := [f for f in r if (f.x0 + f.x1) * 0.5 > mid])
            ]
            out.extend(_split_prose_bands_recursive(left_rows, depth + 1))
            out.extend(_split_prose_bands_recursive(right_rows, depth + 1))
        else:
            out.extend(band)
        band.clear()

    for row in rows:
        if _is_gutter_barrier(row, mid):
            _flush()
            out.append(row)
        else:
            band.append(row)
    _flush()
    return out


def _candidate_gutters(rows: list[list[TextFrag]]) -> list[float]:
    all_frags = [f for row in rows for f in row]
    if len(all_frags) < 8:
        return []
    min_x = min(f.x0 for f in all_frags)
    max_x = max(f.x1 for f in all_frags)
    span = max_x - min_x
    if span < 80.0:
        return []
    lo_x, hi_x = min_x + 0.15 * span, min_x + 0.85 * span
    buckets: Counter[int] = Counter()
    bucket_sums: dict[int, float] = {}
    for row in rows:
        for idx in range(len(row) - 1):
            a, b = row[idx], row[idx + 1]
            if b.x0 - a.x1 >= 15.0:
                mid = (a.x1 + b.x0) * 0.5
                if lo_x <= mid <= hi_x:
                    key = round(mid / 2.0)
                    buckets[key] += 1
                    bucket_sums[key] = bucket_sums.get(key, 0.0) + mid
    cands = [bucket_sums[k] / cnt for k, cnt in buckets.most_common(12)]
    xs = sorted(
        {round(f.x0, 1) for f in all_frags} | {round(f.x1, 1) for f in all_frags}
    )
    edge_gaps = sorted(
        ((xs[i + 1] - xs[i], (xs[i] + xs[i + 1]) * 0.5) for i in range(len(xs) - 1)),
        reverse=True,
    )
    for gap, mid in edge_gaps[:6]:
        if gap >= 15.0 and lo_x <= mid <= hi_x:
            cands.append(mid)
    return cands


def _split_prose_bands_recursive(
    rows: list[list[TextFrag]], depth: int
) -> list[list[TextFrag]]:
    if depth >= 3 or len(rows) < 4:
        return rows
    best_mid: float | None = None
    best_score = 0
    for mid in _candidate_gutters(rows):
        score = _score_gutter_bands(rows, mid)
        if score > best_score:
            best_score = score
            best_mid = mid
    if best_mid is None:
        return rows
    return _partition_gutter_bands(rows, best_mid, depth)


def split_prose_column_bands(rows: list[list[TextFrag]]) -> list[list[TextFrag]]:
    """Split contiguous multi-column prose bands while preserving spanning headers/footers."""
    return _split_prose_bands_recursive(rows, 0)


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


def _is_justified_wide_gap(
    row: list[TextFrag],
    prev: TextFrag,
    frag: TextFrag,
    right_xs: list[float],
) -> bool:
    if prev.text.rstrip().endswith(":"):
        return False
    first_tok = frag.text.split()[0] if frag.text.split() else ""
    if _is_numeric_or_unit_cell(first_tok):
        return False
    if frag.x0 - prev.x1 >= 28.0 and not (
        frag.text and frag.text[0].islower() and not any(c.isdigit() for c in frag.text)
    ):
        return False
    if not _has_near(right_xs, row[-1].x1, 4):
        return False
    if len(row) >= 3:
        return True
    return bool(
        frag.text and frag.text[0].islower() and not any(c.isdigit() for c in frag.text)
    )


_JUSTIFIED_TAIL_WORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "in",
        "into",
        "is",
        "its",
        "of",
        "on",
        "or",
        "over",
        "per",
        "that",
        "the",
        "their",
        "to",
        "under",
        "upon",
        "via",
        "which",
        "who",
        "with",
    }
)


def _is_justified_margin_tail(
    row: list[TextFrag],
    prev: TextFrag,
    frag: TextFrag,
    right_xs: list[float],
    x0_xs: list[float],
) -> bool:
    if prev.text.rstrip().endswith(":"):
        return False
    prev_toks = prev.text.split()
    frag_toks = frag.text.split()
    if not prev_toks or not frag_toks or len(frag_toks) > 2:
        return False
    if _is_numeric_or_unit_cell(prev_toks[-1]) or _is_numeric_or_unit_cell(
        frag_toks[0]
    ):
        return False
    if not (
        frag.text[0].islower()
        and any(c.isalpha() for c in prev_toks[-1])
        and len(prev_toks[-1]) >= 3
        and not any(c.isdigit() for c in frag.text)
    ):
        return False
    if frag_toks[0] not in _JUSTIFIED_TAIL_WORDS and _has_near(x0_xs, frag.x0, 4):
        return False
    return _has_near(right_xs, row[-1].x1, 4)


def merge_unaligned_prose_gaps(rows: list[list[TextFrag]]) -> list[list[TextFrag]]:
    """Merge non-tabular wide inline gaps while preserving aligned table columns."""
    rx0 = [sorted(f.x0 for f in r[1:]) if len(r) >= 2 else [] for r in rows]
    rx1 = [sorted(f.x1 for f in r[:-1]) if len(r) >= 2 else [] for r in rows]
    rix1 = [sorted(f.x1 for f in r[1:-1]) if len(r) >= 3 else [] for r in rows]
    x0_xs, x1_xs, ix1_xs = (sorted(x for xs in g for x in xs) for g in (rx0, rx1, rix1))
    right_xs = sorted(r[-1].x1 for r in rows if r)
    nbr_xs: _RowEdges = (rx0, rx1, rix1)
    out: list[list[TextFrag]] = []
    for idx, row in enumerate(rows):
        if len(row) < 2:
            out.append(row)
            continue
        merged, last_i = [row[0]], len(row) - 1
        for col_i, frag in enumerate(row[1:], start=1):
            prev = merged[-1]
            global_aligned = (
                (len(row) == 2 and prev.text.rstrip().endswith(":"))
                or _has_near(x0_xs, frag.x0, 4)
                or _has_near(x1_xs, prev.x1, 4)
                or (col_i < last_i and _has_near(ix1_xs, frag.x1, 4))
            )
            aligned = global_aligned or _nbr_col_aligned(rows, nbr_xs, idx, col_i, prev)
            wide = (frag.x0 - prev.x1) >= 22.0
            if (
                aligned
                and not (
                    (col_i == last_i or not global_aligned)
                    and _is_justified_margin_tail(row, prev, frag, right_xs, x0_xs)
                )
            ) or (wide and not _is_justified_wide_gap(row, prev, frag, right_xs)):
                merged.append(frag)
                continue
            box = merge_boxes(_frag_box(prev), _frag_box(frag))
            subs = _merge_sub_frags(prev, frag, glue=" ")
            merged[-1] = TextFrag(f"{prev.text} {frag.text}", *box, subs)
        out.append(merged)
    return out


def _detect_kv_split_x(rows: list[list[TextFrag]]) -> float | None:
    buckets: Counter[int] = Counter()
    bucket_sums: dict[int, float] = {}
    colon_rows = 0
    for row in rows:
        has_colon = any(f.text.rstrip().endswith(":") for f in row)
        if has_colon:
            colon_rows += 1
        if len(row) < 2:
            continue
        for i in range(len(row) - 1):
            if (
                row[i].text.rstrip().endswith(":")
                and (row[i + 1].x0 - row[i].x1) >= 8.0
            ):
                x = row[i + 1].x0
                key = round(x / 2.0)
                buckets[key] += 1
                bucket_sums[key] = bucket_sums.get(key, 0.0) + x
    if not buckets:
        return None
    best_k, best_cnt = buckets.most_common(1)[0]
    split_x = bucket_sums[best_k] / best_cnt
    if best_cnt >= 3 or (best_cnt >= 2 and colon_rows >= 4 and split_x >= 180.0):
        return split_x
    return None


def _is_caps_banner(text: str) -> bool:
    return len(text) >= 12 and text.isupper()


def _starts_kv_entry(left: list[TextFrag], right: list[TextFrag]) -> bool:
    if not left:
        return False
    if right:
        return True
    last_txt = left[-1].text.rstrip()
    if last_txt.endswith(":"):
        return True
    if _is_caps_banner(" ".join(f.text for f in left)):
        return False
    return len(left) >= 2 and (
        left[0].text.rstrip(".").isdigit() or bool(_LIST_CLAUSE_RE.match(left[0].text))
    )


def _is_kv_marker(text: str) -> bool:
    stripped = text.strip()
    return bool(
        stripped in {"\u2022", "\u00b7", "-", "\u2013", "\u25aa", "\u25e6", "*"}
        or stripped.rstrip(".").isdigit()
        or _LIST_CLAUSE_RE.match(stripped)
    )


def _split_kv_left(left: list[TextFrag]) -> tuple[list[TextFrag], list[TextFrag]]:
    idx = 0
    while idx < len(left) - 1 and _is_kv_marker(left[idx].text):
        idx += 1
    return left[:idx], left[idx:]


def _new_kv_entry(left: list[TextFrag], right: list[TextFrag]) -> _KvEntry:
    leading, key_frags = _split_kv_left(left)
    key_box = _frag_box(key_frags[0])
    for f in key_frags[1:]:
        key_box = merge_boxes(key_box, _frag_box(f))
    key_parts = [f.text for f in key_frags]
    val_parts = [f.text for f in right]
    val_box = _frag_box(right[0]) if right else None
    for f in right[1:]:
        val_box = merge_boxes(val_box, _frag_box(f)) if val_box else _frag_box(f)
    last_y0 = min(f.y0 for f in left + right)
    last_key_y0 = min(f.y0 for f in key_frags)
    last_val_y0 = min(f.y0 for f in right) if right else None
    return _KvEntry(
        leading=leading,
        key_parts=key_parts,
        key_box=key_box,
        key_closed=key_frags[-1].text.rstrip().endswith(":"),
        key_x0=key_frags[0].x0,
        val_parts=val_parts,
        val_box=val_box,
        last_y0=last_y0,
        last_key_y0=last_key_y0,
        last_val_y0=last_val_y0,
    )


def _flush_kv_entry(entry: _KvEntry) -> list[TextFrag]:
    row = list(entry.leading)
    row.append(TextFrag(" ".join(entry.key_parts), *entry.key_box))
    if entry.val_parts and entry.val_box is not None:
        row.append(TextFrag(" ".join(entry.val_parts), *entry.val_box))
    return row


def _append_kv_right(entry: _KvEntry, right: list[TextFrag]) -> None:
    if not right:
        return
    entry.val_parts.extend(f.text for f in right)
    for f in right:
        entry.val_box = (
            _frag_box(f)
            if entry.val_box is None
            else merge_boxes(entry.val_box, _frag_box(f))
        )
    entry.last_val_y0 = min(f.y0 for f in right)


def _fold_kv_row(
    entry: _KvEntry,
    left: list[TextFrag],
    right: list[TextFrag],
) -> bool:
    all_nxt = left + right
    if not all_nxt:
        return False
    if left:
        if entry.last_key_y0 - max(f.y1 for f in left) > 10.0:
            return False
        left_txt = " ".join(f.text for f in left)
        if (
            entry.key_closed
            or left[0].x0 < entry.key_x0 - 4.0
            or _is_caps_banner(left_txt)
        ):
            return False
        entry.key_parts.extend(f.text for f in left)
        for f in left:
            entry.key_box = merge_boxes(entry.key_box, _frag_box(f))
        entry.last_key_y0 = min(f.y0 for f in left)
        if left_txt.rstrip().endswith(":"):
            entry.key_closed = True
    else:
        ref_y0 = entry.last_val_y0 if entry.last_val_y0 is not None else entry.last_y0
        aligned_val = entry.val_box is not None and (
            abs(right[0].x0 - entry.val_box[0]) <= 6.0
        )
        max_gap = 17.0 if aligned_val else 9.0
        if (
            not right
            or _SUBLIST_START_RE.match(right[0].text)
            or ref_y0 - max(f.y1 for f in right) > max_gap
        ):
            return False
    _append_kv_right(entry, right)
    entry.last_y0 = min(f.y0 for f in all_nxt)
    return True


def _split_row_at_kv_x(row: list[TextFrag], split_x: float) -> list[TextFrag] | None:
    out: list[TextFrag] = []
    for f in row:
        if not (f.x0 < split_x - 2.0 and f.x1 > split_x + 2.0):
            out.append(f)
            continue
        if len(f.sub_frags) < 2 or _is_caps_banner(f.text):
            return None
        left_sub = [s for s in f.sub_frags if (s[1] + s[2]) * 0.5 <= split_x]
        right_sub = [s for s in f.sub_frags if (s[1] + s[2]) * 0.5 > split_x]
        if (
            not left_sub
            or not right_sub
            or right_sub[0][1] - left_sub[-1][2] < 10.0
            or abs(right_sub[0][1] - split_x) > 4.0
        ):
            return None
        out.append(
            TextFrag(
                " ".join(s[0] for s in left_sub),
                left_sub[0][1],
                f.y0,
                left_sub[-1][2],
                f.y1,
            )
        )
        out.append(
            TextFrag(
                " ".join(s[0] for s in right_sub),
                right_sub[0][1],
                f.y0,
                right_sub[-1][2],
                f.y1,
            )
        )
    return out


def coalesce_wrapped_kv_rows(rows: list[list[TextFrag]]) -> list[list[TextFrag]]:
    """Coalesce multi-line wrapped key-value rows aligned on a recurring value x-edge."""
    split_x = _detect_kv_split_x(rows)
    if split_x is None:
        return rows
    out: list[list[TextFrag]] = []
    active: _KvEntry | None = None
    for row in rows:
        work_row: list[TextFrag] | None = row
        if any(f.x0 < split_x - 2.0 and f.x1 > split_x + 2.0 for f in row):
            work_row = _split_row_at_kv_x(row, split_x)
        if work_row is None:
            if active is not None:
                out.append(_flush_kv_entry(active))
                active = None
            out.append(row)
            continue
        left = [f for f in work_row if (f.x0 + f.x1) * 0.5 <= split_x]
        right = [f for f in work_row if (f.x0 + f.x1) * 0.5 > split_x]
        if active is not None and _fold_kv_row(active, left, right):
            continue
        if active is not None:
            out.append(_flush_kv_entry(active))
            active = None
        if _starts_kv_entry(left, right):
            active = _new_kv_entry(left, right)
        else:
            out.append(work_row)
    if active is not None:
        out.append(_flush_kv_entry(active))
    return out


def _neighbor_aligns_value(
    rows: list[list[TextFrag]], idx: int, target_x0: float
) -> bool:
    for n in (idx - 1, idx + 1):
        if (
            0 <= n < len(rows)
            and len(rows[n]) >= 3
            and any(abs(f.x0 - target_x0) <= 2.0 for f in rows[n])
        ):
            return True
    return False


def _should_merge_list_marker(rows: list[list[TextFrag]], idx: int) -> bool:
    row = rows[idx]
    if len(row) != 2:
        return False
    marker, body = row[0], row[1]
    gap = body.x0 - marker.x1
    if marker.text in _BULLET_MARKERS:
        return gap <= 45.0
    if not _LIST_CLAUSE_RE.match(marker.text) or gap > 55.0:
        return False
    if body.text.rstrip().endswith(":") or not any(c.isalpha() for c in body.text):
        return False
    return not _neighbor_aligns_value(rows, idx, body.x0)


def merge_list_markers(rows: list[list[TextFrag]]) -> list[list[TextFrag]]:
    """Rejoin hanging-indent bullets and punctuated legal clause markers to their text."""
    out: list[list[TextFrag]] = []
    for idx, row in enumerate(rows):
        if _should_merge_list_marker(rows, idx):
            box = merge_boxes(_frag_box(row[0]), _frag_box(row[1]))
            out.append([TextFrag(f"{row[0].text} {row[1].text}", *box)])
        else:
            out.append(row)
    return out


def _is_numeric_or_unit_cell(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return False
    return bool(_NUMERIC_OR_UNIT_RE.match(stripped))


def _fit_numeric_run_columns(
    run: list[list[TextFrag]],
) -> tuple[int, list[tuple[float, float]]] | None:
    max_k = max(len(r) for r in run)
    if max_k < 4:
        return None
    anchors = [r for r in run if len(r) == max_k]
    if len(anchors) < 3:
        return None
    if sum(1 for r in anchors if r[0].text.rstrip().endswith(":")) * 4 >= len(anchors):
        return None
    val_cells = [f.text for r in anchors for f in r[1:]]
    num_hits = sum(1 for t in val_cells if _is_numeric_or_unit_cell(t))
    if not val_cells or num_hits * 2 < len(val_cells):
        return None
    intervals = [
        (min(r[c].x0 for r in anchors), max(r[c].x1 for r in anchors))
        for c in range(max_k)
    ]
    for c in range(max_k - 1):
        if intervals[c][1] >= intervals[c + 1][0] + 2.0:
            return None
    return max_k, intervals


def _map_sparse_row(
    row: list[TextFrag], max_k: int, intervals: list[tuple[float, float]]
) -> list[str]:
    slots = [""] * max_k
    last_col = -1
    for frag in row:
        f_mid = (frag.x0 + frag.x1) * 0.5
        best_c = -1
        best_dist = float("inf")
        for c, (lo, hi) in enumerate(intervals):
            if frag.x1 < lo - 8.0 or frag.x0 > hi + 8.0:
                continue
            dist = abs(f_mid - (lo + hi) * 0.5)
            if dist < best_dist:
                best_dist = dist
                best_c = c
        if best_c <= last_col:
            return [f.text for f in row]
        slots[best_c] = frag.text
        last_col = best_c
    return slots


def _is_margin_tag(frag: TextFrag, margin_x: float) -> bool:
    return (
        frag.x0 >= margin_x
        and len(frag.text.split()) <= 4
        and not _is_numeric_or_unit_cell(frag.text)
    )


def _has_numeric_margin_cell(rows: list[list[TextFrag]], margin_x: float) -> bool:
    return any(
        f.x0 >= margin_x and _is_numeric_or_unit_cell(f.text)
        for row in rows
        if len(row) >= 2
        for f in row
    )


def _is_right_tag_row(row: list[TextFrag], margin_x: float) -> bool:
    last = row[-1]
    if not _is_margin_tag(last, margin_x):
        return False
    return len(row) == 1 or (last.x0 - row[-2].x1 >= 6.0)


def _count_margin_tag_rows(
    rows: list[list[TextFrag]], margin_x: float
) -> tuple[int, int]:
    tag_rows = 0
    prose_pairs = 0
    for row in rows:
        if not _is_right_tag_row(row, margin_x):
            continue
        tag_rows += 1
        if (
            len(row) >= 2
            and len(row[-2].text.split()) >= 7
            and not row[-2].text.rstrip().endswith(":")
        ):
            prose_pairs += 1
    return tag_rows, prose_pairs


def isolate_right_margin_tags(
    rows: list[list[TextFrag]], *, page_width: float, page_x0: float = 0.0
) -> tuple[list[list[TextFrag]], list[str]]:
    """Detach sparse far-right margin reference tags alongside wide wrapped prose lines."""
    if page_width <= 0.0 or len(rows) < 6:
        return rows, []
    margin_x = page_x0 + page_width * 0.88
    tag_rows, prose_pairs = _count_margin_tag_rows(rows, margin_x)
    if (
        prose_pairs < 3
        or tag_rows > len(rows) * 0.70
        or _has_numeric_margin_cell(rows, margin_x)
    ):
        return rows, []
    kept: list[list[TextFrag]] = []
    tags: list[str] = []
    for row in rows:
        if _is_right_tag_row(row, margin_x):
            if len(row) >= 2:
                kept.append(row[:-1])
            tags.append(row[-1].text)
        else:
            kept.append(row)
    return kept, tags


def align_numeric_table_columns(rows: list[list[TextFrag]]) -> list[list[str]]:
    """Preserve empty column slots inside contiguous numeric financial tables."""
    out: list[list[str]] = []
    idx, n = 0, len(rows)
    while idx < n:
        if len(rows[idx]) < 2:
            out.append([f.text for f in rows[idx]])
            idx += 1
            continue
        start = idx
        idx += 1
        while idx < n and len(rows[idx]) >= 2:
            prev_y0 = min(f.y0 for f in rows[idx - 1])
            cur_y1 = max(f.y1 for f in rows[idx])
            if prev_y0 - cur_y1 > 28.0:
                break
            idx += 1
        run = rows[start:idx]
        spec = _fit_numeric_run_columns(run)
        if spec is None:
            out.extend([f.text for f in r] for r in run)
            continue
        max_k, intervals = spec
        for r in run:
            if len(r) == max_k:
                out.append([f.text for f in r])
            else:
                out.append(_map_sparse_row(r, max_k, intervals))
    return out
