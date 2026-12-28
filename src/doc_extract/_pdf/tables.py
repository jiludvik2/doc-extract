"""Private O(N log N) PDF table-grid, rule-boxed, header, and label reconstruction helpers."""

from __future__ import annotations

import bisect
import heapq
import re
from collections import Counter
from dataclasses import dataclass
from typing import Final

from doc_extract._pdf.layout import TextFrag

_NUMERIC_CELL_RE: Final = re.compile(
    r"^(?:[-\u2013\u2014\u00fc\u2713\u2714]+%?|"
    r"[£$€¥₦]?[-+\u2013\u2014]?\(?\d[\d,.\s]*%?\)?%?[A-Za-z*†‡]{0,3}|"
    r"[£$€¥₦]?[-+\u2013\u2014]?\(?\d[\d,.]*(?:%|\)%?|%\))\s+\d{1,2}|"
    r"[£$€¥₦][A-Za-z]?|%|n/a|Note|\u2018000\u2019|\(000\)|'000'|<\s*[-+]?\d[\d.]*%?)$",
    re.IGNORECASE,
)
_CONTINUATION_END_RE: Final = re.compile(
    r"(?:\b(?:of|and|or|to|for|in|on|with|the|a|an|by|from|under|as|at|including|less|total)|[,-])$",
    re.IGNORECASE,
)
_UNIT_ONLY_RE: Final = re.compile(
    r"^(?:[£$€¥₦%]+|[£$€¥₦]m|[£$€¥₦]bn|[£$€¥₦]000|\$'000|\u2018000\u2019|US\$m|US\$000|tCO2e|ktCO2e|MtCO2e|per cent\.?|pa|\(?%\)?|\(?\u2018000\)?\(?\u2019000\)?)$",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class PageRules:
    """Thin axis-aligned PDF vector rules in upright page coordinates."""

    vlines: tuple[tuple[float, float, float], ...] = ()
    hlines: tuple[tuple[float, float, float], ...] = ()


@dataclass(frozen=True, slots=True)
class _BoxGrid:
    x_walls: tuple[float, ...]
    y_walls: tuple[float, ...]


def is_numeric_cell(text: str) -> bool:
    """Return True for numeric, dash, tick, currency, or compact percentage table tokens."""
    stripped = text.strip()
    return bool(stripped and _NUMERIC_CELL_RE.match(stripped))


_DOT_LEADER_RE: Final = re.compile(r"^[.\u2024\s]+$")
_SECTION_HEADING_RE: Final = re.compile(r"^(?:\d+(?:\.\d+)*\.\s+[A-Z]|[a-z]\)\s+[A-Z])")


def _strip_dot_leaders(frags: list[TextFrag]) -> list[TextFrag]:
    if sum(1 for f in frags if _DOT_LEADER_RE.match(f.text)) < 2:
        return frags
    return [f for f in frags if not _DOT_LEADER_RE.match(f.text)]


def expand_row_sub_frags(
    row: list[TextFrag], *, strip_leaders: bool = False
) -> list[TextFrag]:
    """Expand any TextFrag carrying finer sub-fragment spans into individual tokens."""
    if not any(len(f.sub_frags) >= 2 for f in row):
        return _strip_dot_leaders(row) if strip_leaders else row
    out: list[TextFrag] = []
    for frag in row:
        if len(frag.sub_frags) < 2:
            out.append(frag)
            continue
        for txt, sx0, sx1 in frag.sub_frags:
            if txt:
                out.append(TextFrag(txt, sx0, frag.y0, sx1, frag.y1))
    return _strip_dot_leaders(out) if strip_leaders else out


def _row_mid_y(row: list[TextFrag]) -> float:
    return (min(f.y0 for f in row) + max(f.y1 for f in row)) * 0.5


def _row_bounds(row: list[TextFrag]) -> tuple[float, float, float, float]:
    return (
        min(f.x0 for f in row),
        min(f.y0 for f in row),
        max(f.x1 for f in row),
        max(f.y1 for f in row),
    )


def _merge_1d_segments(
    segs: list[tuple[float, float, float]], *, coord_tol: float, gap_tol: float
) -> list[tuple[float, float, float]]:
    if not segs:
        return []
    ordered = sorted(segs, key=lambda s: (s[0], s[1]))
    clusters: list[list[tuple[float, float, float]]] = [[ordered[0]]]
    for seg in ordered[1:]:
        if abs(seg[0] - clusters[-1][0][0]) <= coord_tol:
            clusters[-1].append(seg)
        else:
            clusters.append([seg])
    merged: list[tuple[float, float, float]] = []
    for group in clusters:
        avg_c = sum(s[0] for s in group) / len(group)
        intervals = sorted((s[1], s[2]) for s in group)
        lo, hi = intervals[0]
        for a, b in intervals[1:]:
            if a <= hi + gap_tol:
                hi = max(hi, b)
            else:
                merged.append((avg_c, lo, hi))
                lo, hi = a, b
        merged.append((avg_c, lo, hi))
    return merged


def _split_spread_rows(
    rows: list[list[TextFrag]], mid: float
) -> tuple[list[list[TextFrag]], list[list[TextFrag]]]:
    left: list[list[TextFrag]] = []
    right: list[list[TextFrag]] = []
    for row in rows:
        lf = [f for f in row if (f.x0 + f.x1) * 0.5 <= mid]
        rf = [f for f in row if (f.x0 + f.x1) * 0.5 > mid]
        if lf:
            left.append(lf)
        if rf:
            right.append(rf)
    return left, right


def _is_alpha_label_frag(text: str) -> bool:
    stripped = text.strip()
    if not stripped or _UNIT_ONLY_RE.match(stripped) or is_numeric_cell(stripped):
        return False
    return sum(1 for ch in stripped if ch.isalpha()) >= 3


def _is_dual_table_band(band: list[list[TextFrag]], mid: float) -> bool:
    left, right = _split_spread_rows(band, mid)
    if len(left) < 4 or len(right) < 4:
        return False
    left_labels = sum(1 for r in left if _is_alpha_label_frag(r[0].text))
    right_labels = sum(1 for r in right if _is_alpha_label_frag(r[0].text))
    if left_labels < 3 or right_labels < 3:
        return False
    left_num = sum(
        1
        for r in left
        if sum(1 for f in expand_row_sub_frags(r) if is_numeric_cell(f.text)) >= 2
    )
    right_num = sum(
        1
        for r in right
        if sum(1 for f in expand_row_sub_frags(r) if is_numeric_cell(f.text)) >= 2
    )
    if left_num < 2 or right_num < 2:
        return False
    right_labeled_num = sum(
        1
        for r in right
        if _is_alpha_label_frag(r[0].text)
        and sum(1 for f in expand_row_sub_frags(r) if is_numeric_cell(f.text)) >= 1
    )
    return right_labeled_num >= 3 and right_labeled_num * 2 >= right_num


def _is_sidebar_table_band(band: list[list[TextFrag]], mid: float) -> bool:
    left, right = _split_spread_rows(band, mid)
    if len(left) < 4 or len(right) < 5:
        return False
    if any(len(expand_row_sub_frags(r)) > 2 for r in left):
        return False
    left_toks = [tok for r in left for tok in " ".join(f.text for f in r).split()]
    if not left_toks:
        return False
    non_num = sum(1 for t in left_toks if not is_numeric_cell(t))
    if non_num * 10 < len(left_toks) * 8:
        return False
    wide_right = sum(
        1
        for r in right
        if sum(1 for f in expand_row_sub_frags(r) if is_numeric_cell(f.text)) >= 5
    )
    if wide_right * 2 < len(right):
        return False
    right_ys = sorted(_row_mid_y(r) for r in right)
    left_ys = sorted(_row_mid_y(r) for r in left)
    aligned = sum(1 for r in left if _has_near_value(right_ys, _row_mid_y(r), 1.5))
    yr_rows = [r for r in right if _YEAR_RE.match(r[0].text.strip())]
    yr_labeled = sum(1 for r in yr_rows if _has_near_value(left_ys, _row_mid_y(r), 1.5))
    return aligned * 10 < len(left) * 3 or (
        wide_right >= 6
        and len(yr_rows) * 10 >= wide_right * 7
        and yr_labeled * 10 <= len(yr_rows) * 8
    )


def _has_near_value(sorted_vals: list[float], target: float, tol: float) -> bool:
    lo = bisect.bisect_left(sorted_vals, target - tol)
    hi = bisect.bisect_right(sorted_vals, target + tol)
    return hi > lo


def _gutter_candidates(rows: list[list[TextFrag]]) -> list[float]:
    buckets: Counter[int] = Counter()
    bucket_sums: dict[int, float] = {}
    spans: list[tuple[float, float]] = []
    for row in rows:
        exp = expand_row_sub_frags(row)
        if len(exp) < 2:
            continue
        for idx, frag in enumerate(exp):
            spans.append((frag.x0, frag.x1))
            if idx + 1 < len(exp) and exp[idx + 1].x0 - frag.x1 >= 10.0:
                mid = (frag.x1 + exp[idx + 1].x0) * 0.5
                key = round(mid / 3.0)
                buckets[key] += 1
                bucket_sums[key] = bucket_sums.get(key, 0.0) + mid
    cands = [bucket_sums[k] / c for k, c in buckets.most_common(24)]
    if spans:
        spans.sort()
        hi = spans[0][1]
        for x0, x1 in spans[1:]:
            if x0 - hi >= 10.0:
                cands.append((hi + x0) * 0.5)
            hi = max(hi, x1)
    return cands


def _sidebar_edge_candidates(
    all_frags: list[TextFrag], min_x: float, span: float
) -> list[float]:
    lo, hi = min_x + span * 0.14, min_x + span * 0.34
    counts: Counter[int] = Counter()
    sums: dict[int, float] = {}
    for f in all_frags:
        if lo <= f.x0 <= hi:
            key = round(f.x0 / 2.0)
            counts[key] += 1
            sums[key] = sums.get(key, 0.0) + f.x0
    return [sums[k] / c - 2.0 for k, c in counts.most_common(4) if c >= 4]


def _dual_split_rank(
    rows: list[list[TextFrag]], mid: float, frac: float
) -> tuple[int, int, float]:
    sc = _score_band_kind(rows, mid, kind="dual")
    if sc <= 0:
        return (0, 0, 0.0)
    alpha_leads = 0
    for row in rows:
        if any(
            f.x0 < mid - 0.5 and f.x1 > mid + 0.5 for f in expand_row_sub_frags(row)
        ):
            continue
        rf = [f for f in row if (f.x0 + f.x1) * 0.5 > mid]
        if rf and _is_alpha_label_frag(rf[0].text):
            alpha_leads += 1
    return (sc, alpha_leads, -abs(frac - 0.5))


def _find_spread_gutter(
    rows: list[list[TextFrag]], *, page_width: float
) -> tuple[float, str] | None:
    if len(rows) < 6:
        return None
    all_frags = [f for r in rows for f in expand_row_sub_frags(r)]
    if len(all_frags) < 20:
        return None
    min_x = min(f.x0 for f in all_frags)
    span = max(f.x1 for f in all_frags) - min_x
    if span < 350.0:
        return None
    best_dual: tuple[tuple[int, int, float], float] | None = None
    best_side: tuple[int, float] | None = None
    for mid in _gutter_candidates(rows) + _sidebar_edge_candidates(
        all_frags, min_x, span
    ):
        frac = (mid - min_x) / span
        if page_width >= 720.0 and 0.25 <= frac <= 0.75:
            rank = _dual_split_rank(rows, mid, frac)
            if rank[0] > 0 and (best_dual is None or rank > best_dual[0]):
                best_dual = (rank, mid)
        if 0.14 <= frac <= 0.34:
            sc = _score_band_kind(rows, mid, kind="sidebar")
            if sc > 0 and (best_side is None or sc > best_side[0]):
                best_side = (sc, mid)
    if best_dual is not None and (best_side is None or best_dual[0][0] >= best_side[0]):
        return (best_dual[1], "dual")
    return None if best_side is None else (best_side[1], "sidebar")


def _score_band_kind(rows: list[list[TextFrag]], mid: float, *, kind: str) -> int:
    band: list[list[TextFrag]] = []
    score = 0
    checker = _is_dual_table_band if kind == "dual" else _is_sidebar_table_band
    for row in rows:
        exp = expand_row_sub_frags(row)
        if any(f.x0 < mid - 0.5 and f.x1 > mid + 0.5 for f in exp):
            if band and checker(band, mid):
                score += len(band)
            band.clear()
        else:
            band.append(row)
    if band and checker(band, mid):
        score += len(band)
    return score


def _flush_spread_band(
    band: list[list[TextFrag]],
    cur_plain: list[list[TextFrag]],
    segments: list[list[list[TextFrag]]],
    mid: float,
    kind: str,
) -> None:
    if not band:
        return
    checker = _is_dual_table_band if kind == "dual" else _is_sidebar_table_band
    if checker(band, mid):
        if cur_plain:
            segments.append(list(cur_plain))
            cur_plain.clear()
        left, right = _split_spread_rows(band, mid)
        if left:
            segments.append(left)
        if right:
            segments.append(right)
    else:
        cur_plain.extend(band)
    band.clear()


def _group_header_segments(
    exp: list[TextFrag], *, min_gap: float = 10.0
) -> list[tuple[str, float, float]]:
    if not exp:
        return []
    segs: list[tuple[str, float, float]] = []
    cur_txt = [exp[0].text.strip()]
    cur_x0, cur_x1 = exp[0].x0, exp[0].x1
    for f in exp[1:]:
        if f.x0 - cur_x1 >= min_gap:
            segs.append((" ".join(cur_txt).lower(), cur_x0, cur_x1))
            cur_txt = [f.text.strip()]
            cur_x0, cur_x1 = f.x0, f.x1
        else:
            cur_txt.append(f.text.strip())
            cur_x1 = max(cur_x1, f.x1)
    segs.append((" ".join(cur_txt).lower(), cur_x0, cur_x1))
    return segs


def _panels_have_independent_labels(
    rows: list[list[TextFrag]], cuts: list[float]
) -> bool:
    n_panels = len(cuts) + 1
    panel_rows = [0] * n_panels
    panel_alpha = [0] * n_panels
    for r in rows:
        exp = expand_row_sub_frags(r)
        if any(any(f.x0 < cx - 0.5 and f.x1 > cx + 0.5 for f in exp) for cx in cuts):
            continue
        seen_p: set[int] = set()
        alpha_p: set[int] = set()
        for f in exp:
            p = bisect.bisect_right(cuts, (f.x0 + f.x1) * 0.5)
            seen_p.add(p)
            if _is_alpha_label_frag(f.text):
                alpha_p.add(p)
        for p in seen_p:
            panel_rows[p] += 1
        for p in alpha_p:
            panel_alpha[p] += 1
    return all(
        panel_rows[p] >= 6 and panel_alpha[p] * 10 >= panel_rows[p] * 6
        for p in range(n_panels)
    )


def _directory_band_rows(
    rows: list[list[TextFrag]],
    header_idx: int,
    boundary_x: float,
) -> list[list[TextFrag]]:
    band: list[list[TextFrag]] = [rows[header_idx]]
    for r in rows[header_idx + 1 :]:
        if (
            len(r) == 1
            and r[0].x0 < boundary_x - 10.0
            and r[0].x1 > boundary_x + 10.0
            and len(r[0].text.split()) >= 5
        ):
            break
        band.append(r)
    return band


def _widest_panel_gap(
    dir_rows: list[list[TextFrag]],
    lo_x: float,
    hi_x: float,
) -> float | None:
    frags = [
        f
        for r in dir_rows
        if len(r) >= 2 or not (r[0].x0 < lo_x - 20.0 and r[0].x1 > lo_x)
        for f in expand_row_sub_frags(r)
        if f.x1 >= lo_x - 20.0
        and f.x0 <= hi_x + 20.0
        and (f.x1 - f.x0) < (hi_x - lo_x + 120.0)
    ]
    if not frags:
        return None
    ivs = sorted((f.x0, f.x1) for f in frags)
    hi = ivs[0][1]
    best: tuple[float, float] | None = None
    for x0, x1 in ivs[1:]:
        if x0 - hi >= 6.0:
            mid = (hi + x0) * 0.5
            if lo_x <= mid <= hi_x and (best is None or (x0 - hi) > best[0]):
                best = (x0 - hi, mid)
        if x1 > hi:
            hi = x1
    return None if best is None else best[1]


def _cuts_for_repeating_unit(
    rows: list[list[TextFrag]],
    header_idx: int,
    segs: list[tuple[str, float, float]],
    k: int,
) -> list[float] | None:
    boundary_x = (segs[k - 1][2] + segs[k][1]) * 0.5
    dir_rows = _directory_band_rows(rows, header_idx, boundary_x)
    if len(dir_rows) < 7:
        return None
    n = len(segs)
    cuts: list[float] = []
    for i in range(k, n, k):
        cx = _widest_panel_gap(dir_rows, segs[i - 1][2], segs[i][1] + 2.0)
        if cx is None:
            return None
        cuts.append(cx)
    clean = all(
        sum(
            1
            for r in dir_rows
            if any(f.x0 < cx - 0.5 and f.x1 > cx + 0.5 for f in expand_row_sub_frags(r))
        )
        <= 1
        for cx in cuts
    )
    if clean and _panels_have_independent_labels(dir_rows, cuts):
        return cuts
    return None


def _row_repeating_cuts(
    rows: list[list[TextFrag]],
    header_idx: int,
    segs: list[tuple[str, float, float]],
) -> list[float] | None:
    n = len(segs)
    texts = [s[0] for s in segs]
    for k in range(1, n // 2 + 1):
        if n % k != 0 or n // k < 2:
            continue
        unit = texts[:k]
        if any(not t or is_numeric_cell(t) for t in unit) or (
            k == 1 and len(unit[0].split()) < 2
        ):
            continue
        if (
            all(texts[i : i + k] == unit for i in range(k, n, k))
            and (cuts := _cuts_for_repeating_unit(rows, header_idx, segs, k))
            is not None
        ):
            return cuts
    return None


def _find_repeating_panel_cuts(rows: list[list[TextFrag]]) -> list[float] | None:
    if len(rows) < 8:
        return None
    body_min_x = min(f.x0 for r in rows for f in expand_row_sub_frags(r))
    for h_idx, row in enumerate(rows[:6]):
        exp = expand_row_sub_frags(row)
        if not exp or exp[0].x0 > body_min_x + 25.0:
            continue
        segs = _group_header_segments(exp)
        if (
            len(segs) >= 2
            and (cuts := _row_repeating_cuts(rows, h_idx, segs)) is not None
        ):
            return cuts
    return None


def _bucket_row_by_cuts(
    exp: list[TextFrag], cuts: list[float]
) -> list[list[TextFrag]] | None:
    if any(any(f.x0 < cx - 0.5 and f.x1 > cx + 0.5 for f in exp) for cx in cuts):
        return None
    buckets: list[list[TextFrag]] = [[] for _ in range(len(cuts) + 1)]
    for f in exp:
        buckets[bisect.bisect_right(cuts, (f.x0 + f.x1) * 0.5)].append(f)
    return buckets


def _flush_panel_groups(
    out: list[list[list[TextFrag]]],
    panels: list[list[list[TextFrag]]],
    panel_rows: list[list[TextFrag]],
) -> list[list[list[TextFrag]]]:
    if panel_rows:
        if len(panel_rows) == 1:
            out.append(list(panel_rows))
        else:
            out.extend(p for p in panels if p)
        panel_rows.clear()
        return [[] for _ in panels]
    return panels


def _split_by_cuts(
    rows: list[list[TextFrag]], cuts: list[float]
) -> list[list[list[TextFrag]]]:
    out: list[list[list[TextFrag]]] = []
    panels: list[list[list[TextFrag]]] = [[] for _ in range(len(cuts) + 1)]
    panel_rows: list[list[TextFrag]] = []
    plain: list[list[TextFrag]] = []
    prev_panel_y0: float | None = None
    for row in rows:
        if prev_panel_y0 is not None and prev_panel_y0 - max(f.y1 for f in row) > 28.0:
            panels = _flush_panel_groups(out, panels, panel_rows)
            prev_panel_y0 = None
        buckets = _bucket_row_by_cuts(expand_row_sub_frags(row), cuts)
        if buckets is None or (not panel_rows and sum(1 for b in buckets if b) <= 1):
            if buckets is None:
                panels = _flush_panel_groups(out, panels, panel_rows)
                prev_panel_y0 = None
            plain.append(row)
            continue
        if plain:
            out.append(list(plain))
            plain.clear()
        for p_idx, b in enumerate(buckets):
            if b:
                panels[p_idx].append(b)
        panel_rows.append(row)
        prev_panel_y0 = min(f.y0 for f in row)
    _flush_panel_groups(out, panels, panel_rows)
    if plain:
        out.append(plain)
    return out or [rows]


def split_panel_spreads(
    rows: list[list[TextFrag]], *, page_width: float
) -> list[list[list[TextFrag]]]:
    """Partition multi-panel row bands into sequential non-overlapping reading segments."""
    rep_cuts = _find_repeating_panel_cuts(rows)
    if rep_cuts is not None:
        return _split_by_cuts(rows, rep_cuts)
    found = _find_spread_gutter(rows, page_width=page_width)
    if found is None:
        return [rows]
    mid, kind = found
    segments: list[list[list[TextFrag]]] = []
    cur_plain: list[list[TextFrag]] = []
    band: list[list[TextFrag]] = []
    for row in rows:
        exp = expand_row_sub_frags(row)
        if any(f.x0 < mid - 0.5 and f.x1 > mid + 0.5 for f in exp):
            _flush_spread_band(band, cur_plain, segments, mid, kind)
            cur_plain.append(row)
        else:
            band.append(row)
    _flush_spread_band(band, cur_plain, segments, mid, kind)
    if cur_plain:
        segments.append(list(cur_plain))
    return segments or [rows]


@dataclass(slots=True)
class _VLineSweep:
    v_sorted: list[tuple[float, float, float]]
    enter_order: list[int]
    enter_ptr: int
    exit_heap: list[tuple[float, int]]
    active_xs: list[float]
    active_ids: list[int]
    active_set: set[int]
    v_regs: list[list[int]]
    v_reg_sets: list[set[int]]


def _make_vline_sweep(vmerged: list[tuple[float, float, float]]) -> _VLineSweep:
    v_sorted = sorted(vmerged)
    n_v = len(v_sorted)
    return _VLineSweep(
        v_sorted=v_sorted,
        enter_order=sorted(range(n_v), key=lambda i: -v_sorted[i][2]),
        enter_ptr=0,
        exit_heap=[],
        active_xs=[],
        active_ids=[],
        active_set=set(),
        v_regs=[[] for _ in range(n_v)],
        v_reg_sets=[set() for _ in range(n_v)],
    )


def _advance_v_sweep(sweep: _VLineSweep, y: float) -> None:
    v_sorted = sweep.v_sorted
    enter_order = sweep.enter_order
    n_v = len(enter_order)
    while sweep.enter_ptr < n_v:
        v_idx = enter_order[sweep.enter_ptr]
        vx, vy0, vy1 = v_sorted[v_idx]
        if vy1 + 10.0 < y:
            break
        sweep.enter_ptr += 1
        if vy0 - 10.0 > y:
            continue
        pos = bisect.bisect_left(sweep.active_xs, vx)
        sweep.active_xs.insert(pos, vx)
        sweep.active_ids.insert(pos, v_idx)
        sweep.active_set.add(v_idx)
        heapq.heappush(sweep.exit_heap, (-vy0, v_idx))
    while sweep.exit_heap and -sweep.exit_heap[0][0] - 10.0 > y:
        _, v_idx = heapq.heappop(sweep.exit_heap)
        vx = v_sorted[v_idx][0]
        pos = bisect.bisect_left(sweep.active_xs, vx)
        while pos < len(sweep.active_ids) and sweep.active_ids[pos] != v_idx:
            pos += 1
        if pos < len(sweep.active_ids):
            sweep.active_xs.pop(pos)
            sweep.active_ids.pop(pos)
        sweep.active_set.discard(v_idx)
        sweep.v_regs[v_idx].clear()
        sweep.v_reg_sets[v_idx].clear()


def _h_overlap_ok(sx0: float, sx1: float, rx0: float, rx1: float) -> bool:
    ov = min(sx1, rx1) - max(sx0, rx0)
    return ov >= 0.7 * min(sx1 - sx0, rx1 - rx0)


def _find_matching_region(
    sweep: _VLineSweep,
    active_range: tuple[int, int],
    x_span: tuple[float, float],
    bounds: list[tuple[float, float]],
) -> int | None:
    lo, hi = active_range
    sx0, sx1 = x_span
    hits: dict[int, int] = {}
    for pos in range(lo, hi):
        for r_id in sweep.v_regs[sweep.active_ids[pos]]:
            cnt = hits.get(r_id, 0) + 1
            hits[r_id] = cnt
            if cnt == 2:
                rx0, rx1 = bounds[r_id]
                if _h_overlap_ok(sx0, sx1, rx0, rx1):
                    return r_id
    return None


def _register_region_vrange(
    sweep: _VLineSweep, r_id: int, x_lo: float, x_hi: float
) -> None:
    lo = bisect.bisect_left(sweep.active_xs, x_lo - 4.0)
    hi = bisect.bisect_right(sweep.active_xs, x_hi + 4.0)
    for pos in range(lo, hi):
        v_idx = sweep.active_ids[pos]
        rset = sweep.v_reg_sets[v_idx]
        if r_id not in rset:
            rset.add(r_id)
            sweep.v_regs[v_idx].append(r_id)


def _register_region_updates(
    sweep: _VLineSweep,
    r_id: int,
    old_bounds: tuple[float, float],
    new_bounds: tuple[float, float],
    old_epoch: int,
) -> None:
    old_rx0, old_rx1 = old_bounds
    new_rx0, new_rx1 = new_bounds
    if new_rx0 < old_rx0:
        _register_region_vrange(sweep, r_id, new_rx0, old_rx0)
    if new_rx1 > old_rx1:
        _register_region_vrange(sweep, r_id, old_rx1, new_rx1)
    lo = bisect.bisect_left(sweep.active_xs, new_rx0 - 4.0)
    hi = bisect.bisect_right(sweep.active_xs, new_rx1 + 4.0)
    if (sweep.enter_ptr - old_epoch) < (hi - lo):
        v_sorted = sweep.v_sorted
        for e_pos in range(old_epoch, sweep.enter_ptr):
            v_idx = sweep.enter_order[e_pos]
            if v_idx not in sweep.active_set:
                continue
            vx = v_sorted[v_idx][0]
            if (
                new_rx0 - 4.0 <= vx <= new_rx1 + 4.0
                and r_id not in sweep.v_reg_sets[v_idx]
            ):
                sweep.v_reg_sets[v_idx].add(r_id)
                sweep.v_regs[v_idx].append(r_id)
    else:
        _register_region_vrange(sweep, r_id, new_rx0, new_rx1)


def _cluster_connected_hlines(
    long_h: list[tuple[float, float, float]],
    vmerged: list[tuple[float, float, float]],
) -> list[list[tuple[float, float, float]]]:
    sweep = _make_vline_sweep(vmerged)
    regions: list[list[tuple[float, float, float]]] = []
    bounds: list[tuple[float, float]] = []
    reg_epoch: list[int] = []
    for seg in sorted(long_h, key=lambda s: -s[0]):
        y, sx0, sx1 = seg
        _advance_v_sweep(sweep, y)
        lo = bisect.bisect_left(sweep.active_xs, sx0 - 4.0)
        hi = bisect.bisect_right(sweep.active_xs, sx1 + 4.0)
        if hi - lo < 2:
            continue
        match_id = _find_matching_region(sweep, (lo, hi), (sx0, sx1), bounds)
        if match_id is not None:
            regions[match_id].append(seg)
            old_b = bounds[match_id]
            new_b = (min(old_b[0], sx0), max(old_b[1], sx1))
            bounds[match_id] = new_b
            _register_region_updates(sweep, match_id, old_b, new_b, reg_epoch[match_id])
            reg_epoch[match_id] = sweep.enter_ptr
        else:
            r_id = len(regions)
            regions.append([seg])
            bounds.append((sx0, sx1))
            reg_epoch.append(sweep.enter_ptr)
            for pos in range(lo, hi):
                v_idx = sweep.active_ids[pos]
                sweep.v_reg_sets[v_idx].add(r_id)
                sweep.v_regs[v_idx].append(r_id)
    return regions


def _region_to_box_grid(
    reg: list[tuple[float, float, float]],
    vmerged: list[tuple[float, float, float]],
) -> _BoxGrid | None:
    if len(reg) < 3:
        return None
    rx0, rx1 = min(s[1] for s in reg) - 4.0, max(s[2] for s in reg) + 4.0
    ry_bot, ry_top = min(s[0] for s in reg) - 4.0, max(s[0] for s in reg) + 4.0
    span_h = ry_top - ry_bot
    if span_h < 20.0:
        return None
    xs: list[float] = []
    for vx, vy0, vy1 in vmerged:
        if (
            rx0 <= vx <= rx1
            and (min(vy1, ry_top) - max(vy0, ry_bot)) >= 0.55 * span_h
            and (not xs or vx - xs[-1] >= 8.0)
        ):
            xs.append(vx)
    if len(xs) < 3:
        return None
    ys: list[float] = []
    for y in sorted({round(s[0], 1) for s in reg}, reverse=True):
        if not ys or ys[-1] - y >= 8.0:
            ys.append(y)
    return _BoxGrid(tuple(xs), tuple(ys)) if len(ys) >= 3 else None


def _detect_boxed_grids(rules: PageRules) -> list[_BoxGrid]:
    if len(rules.vlines) < 3 or len(rules.hlines) < 3:
        return []
    vmerged = _merge_1d_segments(list(rules.vlines), coord_tol=2.5, gap_tol=14.0)
    hmerged = _merge_1d_segments(list(rules.hlines), coord_tol=2.5, gap_tol=4.0)
    long_h = [(y, x0, x1) for y, x0, x1 in hmerged if x1 - x0 >= 120.0]
    if len(long_h) < 3:
        return []
    regions = _cluster_connected_hlines(long_h, vmerged)
    return [
        g for reg in regions if (g := _region_to_box_grid(reg, vmerged)) is not None
    ]


Box = tuple[float, float, float, float]


def _union_opt_box(a: Box | None, b: Box | None) -> Box | None:
    if a is None:
        return b
    if b is None:
        return a
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def _assign_boxed_table(
    rows: list[list[TextFrag]], grid: _BoxGrid
) -> tuple[list[list[str]], list[Box | None]]:
    k = len(grid.x_walls) - 1
    n_bands = len(grid.y_walls) - 1
    asc_y = [-y for y in grid.y_walls]
    bands: list[list[list[TextFrag]]] = [[] for _ in range(n_bands)]
    for row in rows:
        my = _row_mid_y(row)
        idx = bisect.bisect_right(asc_y, -my) - 1
        for b_idx in (idx - 1, idx, idx + 1):
            if (
                0 <= b_idx < n_bands
                and grid.y_walls[b_idx + 1] - 2.0 <= my <= grid.y_walls[b_idx] + 2.0
            ):
                bands[b_idx].append(row)
    out: list[list[str]] = []
    out_boxes: list[Box | None] = []
    for b_idx, band_rows in enumerate(bands):
        if not band_rows:
            continue
        cells: list[list[str]] = [[] for _ in range(k)]
        for row in band_rows:
            for frag in expand_row_sub_frags(row):
                mx = (frag.x0 + frag.x1) * 0.5
                col = bisect.bisect_right(grid.x_walls, mx) - 1
                col = max(0, min(k - 1, col))
                cells[col].append(frag.text)
        joined = [" ".join(c) for c in cells]
        if any(joined):
            out.append(joined)
            out_boxes.append(
                (
                    grid.x_walls[0],
                    grid.y_walls[b_idx + 1],
                    grid.x_walls[-1],
                    grid.y_walls[b_idx],
                )
            )
    return out, out_boxes


def _x_projection_intervals(frags: list[TextFrag]) -> list[tuple[float, float]]:
    if not frags:
        return []
    events: list[tuple[float, int]] = []
    for f in frags:
        if f.x1 > f.x0:
            events.append((f.x0, 1))
            events.append((f.x1, -1))
    events.sort(key=lambda e: (e[0], -e[1]))
    depth = 0
    start = 0.0
    ivs: list[tuple[float, float]] = []
    for x, delta in events:
        if depth == 0 and delta == 1:
            start = x
        depth += delta
        if depth == 0 and x > start:
            ivs.append((start, x))
    return ivs


def _is_body_table_row(exp_row: list[TextFrag]) -> bool:
    if len(exp_row) < 3:
        return False
    if exp_row[0].text.rstrip().endswith(":"):
        return False
    vals = exp_row[1:]
    num_hits = sum(1 for f in vals if is_numeric_cell(f.text))
    return num_hits * 2 >= len(vals)


def _merge_prose_intervals(
    ivs: list[tuple[float, float]], frags: list[TextFrag]
) -> list[tuple[float, float]]:
    if len(ivs) < 2:
        return ivs
    # Count numeric share inside each interval to avoid splitting prose descriptions.
    merged = [ivs[0]]
    for lo, hi in ivs[1:]:
        prev_lo, prev_hi = merged[-1]
        gap = lo - prev_hi
        if gap < 2.2:
            merged[-1] = (prev_lo, hi)
            continue
        if gap < 4.0:
            left_num = sum(
                1
                for f in frags
                if prev_lo <= (f.x0 + f.x1) * 0.5 <= prev_hi and is_numeric_cell(f.text)
            )
            right_num = sum(
                1
                for f in frags
                if lo <= (f.x0 + f.x1) * 0.5 <= hi and is_numeric_cell(f.text)
            )
            if left_num == 0 or right_num == 0:
                merged[-1] = (prev_lo, hi)
                continue
        merged.append((lo, hi))
    return merged


def _is_spanning_non_numeric_cell(frag: TextFrag) -> bool:
    return (
        not is_numeric_cell(frag.text)
        and len(frag.text.split()) >= 3
        and (frag.x1 - frag.x0) >= 45.0
    )


def _merge_x_spans(spans: list[tuple[float, float]]) -> list[tuple[float, float]]:
    if not spans:
        return []
    ordered = sorted(spans)
    merged = [ordered[0]]
    for x0, x1 in ordered[1:]:
        if x0 <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], x1))
        else:
            merged.append((x0, x1))
    return merged


def _overlaps_merged_spans(
    frag: TextFrag,
    merged: list[tuple[float, float]],
    starts: list[float],
) -> bool:
    if not merged:
        return False
    idx = bisect.bisect_left(starts, frag.x1 - 1.0) - 1
    return idx >= 0 and merged[idx][1] > frag.x0 + 1.0


def _split_cuts_from_body_gaps(
    body_rows: list[list[TextFrag]], vlines_x: list[float]
) -> list[tuple[float, float]] | None:
    """Compute column tracks via X-projection plus zero-crossing numeric gap cuts."""
    # Exclude wide non-numeric Col-0 row labels and interior spanning notes overlapping
    # numeric columns from X-projection so long text cannot bridge adjacent numeric columns.
    num_merged = _merge_x_spans(
        [
            (f.x0, f.x1)
            for r in body_rows
            for f in r[1:]
            if is_numeric_cell(f.text) and f.text.strip().lower() != "n/a"
        ]
    )
    num_starts = [s[0] for s in num_merged]
    proj_frags: list[TextFrag] = []
    label_frags: list[TextFrag] = []
    for r in body_rows:
        num_cnt = sum(1 for f in r[1:] if is_numeric_cell(f.text))
        if r and not is_numeric_cell(r[0].text) and len(r) >= 2:
            label_frags.append(r[0])
            proj_frags.extend(
                f
                for f in r[1:]
                if not (
                    num_cnt >= 2
                    and _is_spanning_non_numeric_cell(f)
                    and _overlaps_merged_spans(f, num_merged, num_starts)
                )
            )
        else:
            proj_frags.extend(
                f
                for f in r
                if not (
                    num_cnt >= 2
                    and _is_spanning_non_numeric_cell(f)
                    and _overlaps_merged_spans(f, num_merged, num_starts)
                )
            )
    raw_ivs = _x_projection_intervals(proj_frags)
    ivs = _merge_prose_intervals(raw_ivs, proj_frags)
    if label_frags and ivs:
        lbl_lo = min(f.x0 for f in label_frags)
        first_data_lo = ivs[0][0]
        if lbl_lo < first_data_lo - 2.0:
            ivs = [(lbl_lo, first_data_lo - 1.0), *ivs]
        else:
            ivs = _merge_prose_intervals(
                _x_projection_intervals(proj_frags + label_frags),
                proj_frags + label_frags,
            )

    # Refine any interval that hides multiple aligned numeric columns across rows
    # (e.g. a single wider cell or narrow 4-11pt gap bridged by slightly staggered digits).
    final_tracks: list[tuple[float, float]] = []
    for iv_lo, iv_hi in ivs:
        sub = _refine_interval_by_gaps(body_rows, iv_lo, iv_hi, vlines_x)
        final_tracks.extend(sub)
    if len(final_tracks) < 2:
        return None
    return final_tracks


def _dedup_right_anchors(
    buckets: Counter[int], bucket_sums: dict[int, float]
) -> list[float]:
    anchors: list[float] = []
    for k, cnt in buckets.most_common():
        if cnt < 2:
            break
        rx = bucket_sums[k] / cnt
        if all(abs(rx - a) >= 14.0 for a in anchors):
            anchors.append(rx)
    anchors.sort()
    return anchors


def _gap_cut_between(
    sub_toks_by_row: list[list[TextFrag]], left_a: float, right_a: float
) -> float | None:
    gap_mids = [
        (toks[j].x1 + toks[j + 1].x0) * 0.5
        for toks in sub_toks_by_row
        for j in range(len(toks) - 1)
        if toks[j].x1 <= left_a + 3.0
        and toks[j + 1].x0 > toks[j].x1 + 2.5
        and left_a + 8.0 < toks[j + 1].x1 <= right_a + 3.0
    ]
    if len(gap_mids) < 2:
        return None
    gap_mids.sort()
    cand = gap_mids[len(gap_mids) // 2]
    cross = any(
        f.x0 < cand - 0.5 and f.x1 > cand + 0.5
        for toks in sub_toks_by_row
        for f in toks
    )
    return None if cross else cand


def _find_numeric_right_edge_cuts(
    body_rows: list[list[TextFrag]], lo: float, hi: float
) -> list[float]:
    sub_toks_by_row: list[list[TextFrag]] = []
    buckets: Counter[int] = Counter()
    bucket_sums: dict[int, float] = {}
    for row in body_rows:
        toks = [
            f
            for f in row
            if f.x0 >= lo - 0.5 and f.x1 <= hi + 0.5 and is_numeric_cell(f.text)
        ]
        if len(toks) >= 2:
            sub_toks_by_row.append(toks)
            for f in toks:
                k = round(f.x1 / 2.5)
                buckets[k] += 1
                bucket_sums[k] = bucket_sums.get(k, 0.0) + f.x1
    if len(sub_toks_by_row) < 3:
        return []
    anchors = _dedup_right_anchors(buckets, bucket_sums)
    if len(anchors) < 2:
        return []
    return [
        cut
        for a_idx in range(len(anchors) - 1)
        if (
            cut := _gap_cut_between(sub_toks_by_row, anchors[a_idx], anchors[a_idx + 1])
        )
        is not None
    ]


def _refine_interval_by_gaps(
    body_rows: list[list[TextFrag]], lo: float, hi: float, vlines_x: list[float]
) -> list[tuple[float, float]]:
    if hi - lo < 28.0:
        return [(lo, hi)]
    cuts = [
        vx
        for vx in vlines_x
        if lo + 6.0 <= vx <= hi - 6.0
        and not any(
            f.x0 < vx - 1.0
            and f.x1 > vx + 1.0
            and f.text.strip().lower() != "n/a"
            and not _is_spanning_non_numeric_cell(f)
            for r in body_rows
            for f in r
        )
    ]
    if not cuts:
        cuts = _find_numeric_right_edge_cuts(body_rows, lo, hi)
    if not cuts:
        return [(lo, hi)]
    cuts = sorted(set(cuts))
    tracks: list[tuple[float, float]] = []
    cur_lo = lo
    for cx in cuts:
        if cx - cur_lo >= 4.0:
            tracks.append((cur_lo, cx - 0.5))
            cur_lo = cx + 0.5
    if hi - cur_lo >= 4.0:
        tracks.append((cur_lo, hi))
    return tracks if len(tracks) >= 2 else [(lo, hi)]


def _map_row_to_tracks(
    exp_row: list[TextFrag],
    tracks: list[tuple[float, float]],
    bounds: list[float],
) -> list[str]:
    k = len(tracks)
    slots: list[list[str]] = [[] for _ in range(k)]
    for frag in exp_row:
        mx = (frag.x0 + frag.x1) * 0.5
        col = bisect.bisect_right(bounds, mx)
        col = max(0, min(k - 1, col))
        slots[col].append(frag.text)
    return [" ".join(s) for s in slots]


def _map_header_or_row(
    row: list[TextFrag],
    tracks: list[tuple[float, float]],
    bounds: list[float],
    *,
    is_header: bool,
) -> list[str]:
    if is_header and len(row) == 1 and not row[0].sub_frags:
        f = row[0]
        # Keep spanning text headers intact inside a single slot (their midpoint track).
        mx = (f.x0 + f.x1) * 0.5
        col = max(0, min(len(tracks) - 1, bisect.bisect_right(bounds, mx)))
        slots = [""] * len(tracks)
        slots[col] = f.text
        return slots
    return _map_row_to_tracks(
        expand_row_sub_frags(row, strip_leaders=True), tracks, bounds
    )


def _trim_empty_cols(grid_rows: list[list[str]]) -> list[list[str]]:
    if not grid_rows:
        return []
    k = len(grid_rows[0])
    keep = [c for c in range(k) if any(r[c] for r in grid_rows)]
    if len(keep) == k or not keep:
        return grid_rows
    return [[r[c] for c in keep] for r in grid_rows]


def _is_row_label_only(cells: list[str]) -> bool:
    return bool(cells[0]) and not any(cells[1:])


def _is_empty_label_data_row(cells: list[str]) -> bool:
    return not cells[0] and any(cells[1:])


def _looks_like_wrapped_label_prefix(prev_text: str, next_text: str) -> bool:
    if not prev_text or not next_text:
        return False
    if len(prev_text.split()) > 10:
        return False
    if next_text[0].islower():
        return True
    return bool(_CONTINUATION_END_RE.search(prev_text.rstrip()))


def _is_text_continuation_row(prev: list[str], cur: list[str]) -> bool:
    if not any(cur):
        return False
    non_empty = [i for i, c in enumerate(cur) if c]
    if any(is_numeric_cell(cur[i]) for i in non_empty):
        return False
    # Every non-empty cell in cur must sit under a non-empty, non-numeric cell in prev.
    for i in non_empty:
        if not prev[i] or is_numeric_cell(prev[i]):
            return False
    # Avoid merging section headers that sit alone in Col 0 above a blank data row.
    if len(non_empty) >= 2:
        return True
    first = cur[0]
    return bool(first) and (
        first[0].islower()
        or first.startswith(
            ("(", "\u2018", "'", "return ", "a ", "of ", "and ", "for ")
        )
    )


def _is_text_prefix_row(cells: list[str]) -> bool:
    if not cells or not cells[0]:
        return False
    non_empty = [c for c in cells if c]
    return len(non_empty) <= 2 and not any(is_numeric_cell(c) for c in non_empty)


def _can_fold_prefix_into_data(cur: list[str], nxt: list[str]) -> bool:
    if not _is_text_prefix_row(cur) or not _is_empty_label_data_row(nxt):
        return False
    return all(
        bool(nxt[c_idx]) and not is_numeric_cell(nxt[c_idx])
        for c_idx in range(1, len(cur))
        if cur[c_idx]
    )


def _fold_label_above_data(
    grid_rows: list[list[str]],
    row_ys: list[tuple[float, float]],
    boxes: list[Box | None],
    idx: int,
) -> tuple[list[str], tuple[float, float], Box | None, int]:
    cur, cur_y, cur_b = grid_rows[idx], row_ys[idx], boxes[idx]
    nxt = list(grid_rows[idx + 1])
    for c_idx, val in enumerate(cur):
        if val:
            nxt[c_idx] = f"{val} {nxt[c_idx]}" if nxt[c_idx] else val
    nxt_y = (row_ys[idx + 1][0], cur_y[1])
    nxt_b = _union_opt_box(cur_b, boxes[idx + 1])
    next_idx = idx + 2
    if (
        next_idx < len(grid_rows)
        and _is_row_label_only(grid_rows[next_idx])
        and grid_rows[next_idx][0][0].islower()
        and nxt_y[0] - row_ys[next_idx][1] <= 16.0
    ):
        nxt[0] = f"{nxt[0]} {grid_rows[next_idx][0]}"
        nxt_y = (row_ys[next_idx][0], nxt_y[1])
        nxt_b = _union_opt_box(nxt_b, boxes[next_idx])
        next_idx += 1
    return nxt, nxt_y, nxt_b, next_idx


def _bind_wrapped_table_rows(
    grid_rows: list[list[str]],
    row_ys: list[tuple[float, float]],
    row_boxes: list[Box | None] | None = None,
) -> tuple[list[list[str]], list[Box | None]]:
    boxes: list[Box | None] = (
        list(row_boxes) if row_boxes is not None else [None] * len(grid_rows)
    )
    if len(grid_rows) < 2:
        return grid_rows, boxes
    out: list[list[str]] = []
    out_ys: list[tuple[float, float]] = []
    out_boxes: list[Box | None] = []
    i = 0
    n = len(grid_rows)
    while i < n:
        cur, cur_y, cur_b = list(grid_rows[i]), row_ys[i], boxes[i]
        if (
            i + 1 < n
            and _can_fold_prefix_into_data(cur, grid_rows[i + 1])
            and cur_y[0] - row_ys[i + 1][1] <= 18.0
        ):
            nxt, nxt_y, nxt_b, i = _fold_label_above_data(grid_rows, row_ys, boxes, i)
            out.append(nxt)
            out_ys.append(nxt_y)
            out_boxes.append(nxt_b)
            continue
        if (
            i + 1 < n
            and _is_row_label_only(cur)
            and bool(grid_rows[i + 1][0])
            and any(grid_rows[i + 1][1:])
            and _looks_like_wrapped_label_prefix(cur[0], grid_rows[i + 1][0])
            and cur_y[0] - row_ys[i + 1][1] <= 16.0
        ):
            nxt = list(grid_rows[i + 1])
            nxt[0] = f"{cur[0]} {nxt[0]}"
            out.append(nxt)
            out_ys.append((row_ys[i + 1][0], cur_y[1]))
            out_boxes.append(_union_opt_box(cur_b, boxes[i + 1]))
            i += 2
            continue
        if (
            out
            and any(out[-1][1:])
            and _is_text_continuation_row(out[-1], cur)
            and out_ys[-1][0] - cur_y[1] <= 15.0
        ):
            for c_idx, val in enumerate(cur):
                if val:
                    out[-1][c_idx] = f"{out[-1][c_idx]} {val}"
            out_ys[-1] = (cur_y[0], out_ys[-1][1])
            out_boxes[-1] = _union_opt_box(out_boxes[-1], cur_b)
            i += 1
            continue
        out.append(cur)
        out_ys.append(cur_y)
        out_boxes.append(cur_b)
        i += 1
    return out, out_boxes


_CAPTION_SUBTITLE_RE: Final = re.compile(
    r"^(?:for the (?:year|period|six months|nine months|three months|quarter) ended|as at\b|table\s+\d|note\s*:)",
    re.IGNORECASE,
)


_FOOTNOTE_LEAD_RE: Final = re.compile(r"^(?:notes?|\d{1,2}|[*†‡§])$", re.IGNORECASE)


def _is_footnote_prose_row(row: list[TextFrag]) -> bool:
    exp = expand_row_sub_frags(row)
    if len(exp) != 2:
        return False
    lead = exp[0].text.strip()
    if not _FOOTNOTE_LEAD_RE.match(lead):
        return False
    tail = exp[1]
    txt = tail.text.strip()
    words = txt.split()
    alpha_words = sum(1 for w in words if any(c.isalpha() for c in w))
    if lead.lower() in ("note", "notes"):
        return (
            tail.x1 - exp[0].x0 >= 150.0
            and len(words) >= 6
            and alpha_words >= 5
            and txt.endswith(".")
        )
    min_span = 180.0 if txt.endswith(".") else 380.0
    if (
        tail.x1 - exp[0].x0 < min_span
        or len(words) < 7
        or (not txt.endswith(".") and _CONTINUATION_END_RE.search(txt))
    ):
        return False
    return alpha_words >= 6


def _is_prose_sentence_row(row: list[TextFrag]) -> bool:
    if _is_footnote_prose_row(row):
        return True
    if len(row) != 1 or row[0].x1 - row[0].x0 < 280.0:
        return False
    txt = row[0].text.strip()
    words = txt.split()
    if (
        len(words) < 7
        or (len(words) < 9 and not txt.endswith("."))
        or (_CONTINUATION_END_RE.search(txt) and len(words) < 11)
    ):
        return False
    exp_check = expand_row_sub_frags(row, strip_leaders=True)
    while len(exp_check) >= 2 and _FOOTNOTE_LEAD_RE.match(exp_check[0].text.strip()):
        exp_check = exp_check[1:]
    if any(is_numeric_cell(f.text) for f in exp_check):
        return False
    alpha_words = sum(1 for w in words if any(c.isalpha() for c in w))
    return alpha_words >= 6 and (
        len(exp_check) <= 4 or alpha_words * 10 >= len(words) * 7
    )


def _is_valid_single_frag_header(
    row: list[TextFrag], joined: str, grid_lo: float, tracks: list[tuple[float, float]]
) -> bool:
    rx0, _, rx1, _ = _row_bounds(row)
    if rx0 <= grid_lo + 15.0 and (
        _SECTION_HEADING_RE.match(joined) or _STRUCTURAL_BREAK_RE.match(joined)
    ):
        return False
    if len(row) != 1 or row[0].sub_frags:
        return True
    if rx0 <= grid_lo + 15.0 and rx1 > tracks[0][1] + 5.0:
        return False
    words = joined.split()
    return not (
        len(words) >= 4
        or (joined.endswith(".") and len(words) >= 3)
        or (joined.isupper() and len(words) >= 2)
    )


def _is_header_candidate_row(
    row: list[TextFrag],
    grid_lo: float,
    tracks: list[tuple[float, float]],
    *,
    next_y1: float,
) -> bool:
    if not row or _is_prose_sentence_row(row):
        return False
    rx0, ry0, rx1, _ = _row_bounds(row)
    if not (-4.0 <= ry0 - next_y1 <= 14.0):
        return False
    if rx0 < grid_lo - 10.0 or rx1 > tracks[-1][1] + 10.0:
        return False
    joined = " ".join(f.text for f in row).strip()
    if (
        not joined
        or joined.rstrip().endswith(":")
        or _CAPTION_SUBTITLE_RE.match(joined)
    ):
        return False
    return _is_valid_single_frag_header(row, joined, grid_lo, tracks)


def _find_header_start(
    rows: list[list[TextFrag]],
    run_start: int,
    tracks: list[tuple[float, float]],
    *,
    floor_idx: int = 0,
) -> int:
    grid_lo = tracks[0][0]
    hdr_start = run_start
    next_y1 = _row_bounds(rows[run_start])[3]
    for _ in range(5):
        cand_idx = hdr_start - 1
        if cand_idx < floor_idx or not _is_header_candidate_row(
            rows[cand_idx], grid_lo, tracks, next_y1=next_y1
        ):
            break
        hdr_start = cand_idx
        next_y1 = _row_bounds(rows[cand_idx])[3]
    return hdr_start


def _reconstruct_unboxed_run(
    rows: list[list[TextFrag]],
    run_start: int,
    run_end: int,
    vlines_x: list[float],
    *,
    floor_idx: int = 0,
) -> tuple[int, list[list[str]], list[Box | None]] | None:
    expanded = [
        expand_row_sub_frags(r, strip_leaders=True) for r in rows[run_start:run_end]
    ]
    body_rows = [er for er in expanded if _is_body_table_row(er)]
    colon_rows = sum(1 for er in expanded if er and er[0].text.rstrip().endswith(":"))
    if (
        len(body_rows) < 2
        or colon_rows * 4 >= len(expanded)
        or (len(body_rows) < 3 and max(len(er) for er in body_rows) < 4)
    ):
        return None
    tracks = _split_cuts_from_body_gaps(body_rows, vlines_x)
    if (
        tracks is None
        or len(tracks) < 2
        or (len(tracks) == 2 and max(len(r) for r in rows[run_start:run_end]) >= 2)
    ):
        return None
    hdr_start = _find_header_start(rows, run_start, tracks, floor_idx=floor_idx)
    bounds = [(tracks[i][1] + tracks[i + 1][0]) * 0.5 for i in range(len(tracks) - 1)]
    full_slice = rows[hdr_start:run_end]
    grid_rows = [
        _map_header_or_row(
            r,
            tracks,
            bounds,
            is_header=(hdr_start + offset < run_start),
        )
        for offset, r in enumerate(full_slice)
    ]
    if sum(1 for gr in grid_rows if sum(1 for c in gr if c) >= 2) < 2:
        return None
    row_boxes: list[Box | None] = [_row_bounds(r) for r in full_slice]
    row_ys = [(_row_bounds(r)[1], _row_bounds(r)[3]) for r in full_slice]
    bound_rows, bound_boxes = _bind_wrapped_table_rows(
        _trim_empty_cols(grid_rows), row_ys, row_boxes
    )
    return hdr_start, bound_rows, bound_boxes


_YEAR_RE: Final = re.compile(r"^(?:19|20)\d{2}[*†‡]?$")
_STRUCTURAL_BREAK_RE: Final = re.compile(
    r"^(?:appendix|schedule|section|table|part)\s+[a-z0-9]+$", re.IGNORECASE
)


def _is_subtable_header_break(row: list[TextFrag]) -> bool:
    exp = expand_row_sub_frags(row)
    if len(exp) >= 5 and sum(1 for f in exp if _YEAR_RE.match(f.text.strip())) >= 5:
        return True
    if 1 <= len(row) <= 3:
        joined = " ".join(f.text for f in row).strip()
        if len(row) == 1 and _STRUCTURAL_BREAK_RE.match(joined):
            return True
        letters = [c for c in joined if c.isalpha()]
        if (
            len(letters) >= 8
            and all(c.isupper() for c in letters)
            and not any(c.isdigit() for c in joined)
            and len(joined.split()) >= 2
        ):
            return True
    return False


def _collect_boxed_matches(
    rows: list[list[TextFrag]], boxed_grids: list[_BoxGrid]
) -> tuple[dict[int, tuple[list[list[str]], list[Box | None]]], set[int]]:
    boxed_by_start: dict[int, tuple[list[list[str]], list[Box | None]]] = {}
    consumed: set[int] = set()
    for grid in boxed_grids:
        y_bot, y_top = grid.y_walls[-1] - 2.0, grid.y_walls[0] + 2.0
        x_lo, x_hi = grid.x_walls[0] - 6.0, grid.x_walls[-1] + 6.0
        in_y = [
            i
            for i, r in enumerate(rows)
            if i not in consumed and y_bot <= _row_mid_y(r) <= y_top
        ]
        if any(
            (_row_bounds(rows[i])[0] < x_lo or _row_bounds(rows[i])[2] > x_hi)
            and _row_bounds(rows[i])[2] > grid.x_walls[0] + 10.0
            and _row_bounds(rows[i])[0] < grid.x_walls[-1] - 10.0
            for i in in_y
        ):
            continue
        matched_idx = [
            i
            for i in in_y
            if _row_bounds(rows[i])[0] >= x_lo and _row_bounds(rows[i])[2] <= x_hi
        ]
        if len(matched_idx) >= 2:
            boxed, b_boxes = _assign_boxed_table([rows[i] for i in matched_idx], grid)
            if len(boxed) >= 2:
                consumed.update(matched_idx)
                boxed_by_start[matched_idx[0]] = (boxed, b_boxes)
    return boxed_by_start, consumed


def _is_short_subsection_header(row: list[TextFrag]) -> bool:
    if len(expand_row_sub_frags(row)) >= 2:
        return False
    txt = row[0].text
    return len(txt.split()) <= 8 and ":" not in txt


def _subsection_bridges_to_data(
    rows: list[list[TextFrag]], idx: int, consumed: set[int]
) -> bool:
    nxt = idx + 1
    n = len(rows)
    for _ in range(2):
        if nxt >= n or nxt in consumed or _is_prose_sentence_row(rows[nxt]):
            return False
        if _row_bounds(rows[nxt - 1])[1] - _row_bounds(rows[nxt])[3] > 16.0:
            return False
        if len(expand_row_sub_frags(rows[nxt])) >= 2:
            return True
        if not _is_short_subsection_header(rows[nxt]):
            return False
        nxt += 1
    return False


def _scan_table_run_end(
    rows: list[list[TextFrag]], start: int, consumed: set[int]
) -> int:
    idx = start + 1
    n = len(rows)
    while idx < n and idx not in consumed:
        prev_y0 = _row_bounds(rows[idx - 1])[1]
        cur_y1 = _row_bounds(rows[idx])[3]
        gap = prev_y0 - cur_y1
        if (
            gap > 28.0
            or _is_prose_sentence_row(rows[idx])
            or (idx - start >= 4 and _is_subtable_header_break(rows[idx]))
        ):
            break
        if len(expand_row_sub_frags(rows[idx])) >= 2:
            idx += 1
            continue
        if _is_short_subsection_header(rows[idx]) and (
            gap <= 16.0
            or (gap <= 24.0 and _subsection_bridges_to_data(rows, idx, consumed))
        ):
            idx += 1
            continue
        break
    return idx


def _append_plain_rows(
    out: list[list[str]],
    out_boxes: list[Box | None],
    rows: list[list[TextFrag]],
) -> None:
    out.extend(
        [" ".join(f.text for f in r)]
        if _is_prose_sentence_row(r)
        else [f.text for f in r]
        for r in rows
    )
    out_boxes.extend(_row_bounds(r) if r else None for r in rows)


def _reconstruct_segment_tables(
    rows: list[list[TextFrag]],
    rules: PageRules,
    *,
    boxed_grids: list[_BoxGrid] | None = None,
) -> tuple[list[list[str]], list[Box | None]]:
    if not rows:
        return [], []
    grids = _detect_boxed_grids(rules) if boxed_grids is None else boxed_grids
    boxed_by_start, consumed = _collect_boxed_matches(rows, grids)
    vlines_x = sorted({round(v[0], 1) for v in rules.vlines})
    n, idx, floor_idx = len(rows), 0, 0
    out: list[list[str]] = []
    out_boxes: list[Box | None] = []
    while idx < n:
        if idx in boxed_by_start:
            b_rows, b_boxes = boxed_by_start[idx]
            out.extend(b_rows)
            out_boxes.extend(b_boxes)
            while idx < n and idx in consumed:
                idx += 1
            floor_idx = idx
            continue
        if idx in consumed:
            idx = floor_idx = idx + 1
            continue
        row = rows[idx]
        if (
            _is_prose_sentence_row(row)
            or (len(row) < 2 and len(expand_row_sub_frags(row)) < 3)
            or _CAPTION_SUBTITLE_RE.match(" ".join(f.text for f in row).strip())
            or (row and row[0].text.rstrip().endswith(":"))
        ):
            _append_plain_rows(out, out_boxes, [row])
            idx += 1
            continue
        run_limit = _scan_table_run_end(rows, idx, consumed)
        run_end = run_limit
        while run_end > idx and len(expand_row_sub_frags(rows[run_end - 1])) < 2:
            run_end -= 1
        rebuilt = _reconstruct_unboxed_run(
            rows, idx, run_end, vlines_x, floor_idx=floor_idx
        )
        if rebuilt is not None:
            hdr_start, grid_rows, grid_boxes = rebuilt
            if hdr_start < idx:
                del out[-(idx - hdr_start) :], out_boxes[-(idx - hdr_start) :]
            out.extend(grid_rows)
            out_boxes.extend(grid_boxes)
            idx = floor_idx = run_end
        else:
            _append_plain_rows(out, out_boxes, rows[idx:run_limit])
            idx = run_limit
    return out, out_boxes


def reconstruct_tables_with_boxes(
    rows: list[list[TextFrag]],
    rules: PageRules = PageRules(),
    *,
    page_width: float = 0.0,
) -> tuple[list[list[str]], list[Box | None]]:
    """Split multi-panel spreads and reconstruct table rows alongside upright bboxes."""
    if not rows:
        return [], []
    boxed_grids = _detect_boxed_grids(rules)
    if boxed_grids and _collect_boxed_matches(rows, boxed_grids)[0]:
        return _reconstruct_segment_tables(rows, rules, boxed_grids=boxed_grids)
    panels = split_panel_spreads(rows, page_width=page_width)
    out: list[list[str]] = []
    out_boxes: list[Box | None] = []
    for panel in panels:
        p_rows, p_boxes = _reconstruct_segment_tables(
            panel, rules, boxed_grids=boxed_grids
        )
        out.extend(p_rows)
        out_boxes.extend(p_boxes)
    return out, out_boxes


def reconstruct_tables(
    rows: list[list[TextFrag]],
    rules: PageRules = PageRules(),
    *,
    page_width: float = 0.0,
) -> list[list[str]]:
    """Split multi-panel spreads and reconstruct boxed and borderless table grids."""
    return reconstruct_tables_with_boxes(rows, rules, page_width=page_width)[0]
