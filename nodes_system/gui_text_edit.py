"""Grapheme-safe cursor text editing, wrapping, click-to-cursor, and blink helpers."""

from __future__ import annotations

import time
from typing import List, Optional, Tuple

from pyray import Font

from .font_manager import measure_text_width, split_graphemes

__all__ = [
    "BACKSPACE_INITIAL_DELAY",
    "BACKSPACE_BASE_INTERVAL",
    "BACKSPACE_MIN_INTERVAL",
    "BACKSPACE_ACCEL_RATE",
    "clamp_cursor",
    "insert_text_at_cursor",
    "delete_before_cursor",
    "delete_at_cursor",
    "delete_word_before_cursor",
    "normalize_selection",
    "get_selected_text",
    "delete_selection",
    "replace_selection",
    "compute_backspace_repeat_interval",
    "move_cursor_left",
    "move_cursor_right",
    "move_cursor_home",
    "move_cursor_end",
    "wrap_modal_lines_with_spans",
    "cursor_to_line_col",
    "compute_multiline_scroll_line",
    "move_cursor_vertical",
    "compute_single_line_view",
    "compute_single_line_selection_span",
    "compute_multiline_selection_rects",
    "cursor_from_single_line_click",
    "cursor_from_multiline_click",
    "is_cursor_blink_visible",
]

BACKSPACE_INITIAL_DELAY: float = 0.35
BACKSPACE_BASE_INTERVAL: float = 0.12
BACKSPACE_MIN_INTERVAL: float = 0.015
BACKSPACE_ACCEL_RATE: float = 3.5

_WORD_BREAK_CLUSTERS = frozenset((" ", "\t", "\n"))


def clamp_cursor(text: str, cursor: int) -> int:
    """Clamp `cursor` to `[0, len(split_graphemes(text))]`."""
    clusters = split_graphemes(str(text or ""))
    return max(0, min(int(cursor), len(clusters)))


def insert_text_at_cursor(text: str, cursor: int, inserted: str) -> Tuple[str, int]:
    """Insert `inserted` at grapheme index `cursor`, keeping combining clusters atomic."""
    raw = str(text or "")
    ins = str(inserted or "")
    clusters = split_graphemes(raw)
    c = max(0, min(int(cursor), len(clusters)))
    if not ins:
        return raw, c
    left = "".join(clusters[:c])
    right = "".join(clusters[c:])
    new_text = left + ins + right
    new_cursor = len(split_graphemes(left + ins))
    return new_text, new_cursor


def delete_before_cursor(text: str, cursor: int) -> Tuple[str, int]:
    """Delete the grapheme cluster immediately before `cursor` (`Backspace`)."""
    raw = str(text or "")
    clusters = split_graphemes(raw)
    c = max(0, min(int(cursor), len(clusters)))
    if c <= 0:
        return raw, 0
    new_clusters = clusters[: c - 1] + clusters[c:]
    return "".join(new_clusters), c - 1


def delete_at_cursor(text: str, cursor: int) -> Tuple[str, int]:
    """Delete the grapheme cluster at `cursor` (`Delete`)."""
    raw = str(text or "")
    clusters = split_graphemes(raw)
    c = max(0, min(int(cursor), len(clusters)))
    if c >= len(clusters):
        return raw, len(clusters)
    new_clusters = clusters[:c] + clusters[c + 1 :]
    return "".join(new_clusters), c


def normalize_selection(text: str, anchor: Optional[int], cursor: int) -> Optional[Tuple[int, int]]:
    """Clamp `(anchor, cursor)` to grapheme bounds and return `(start, end)` or `None`."""
    if anchor is None:
        return None
    clusters = split_graphemes(str(text or ""))
    total = len(clusters)
    a = max(0, min(int(anchor), total))
    c = max(0, min(int(cursor), total))
    if a == c:
        return None
    return (min(a, c), max(a, c))


def get_selected_text(text: str, start_g: int, end_g: int) -> str:
    """Return the selected substring addressed by grapheme indices `[start_g, end_g)`."""
    clusters = split_graphemes(str(text or ""))
    total = len(clusters)
    s = max(0, min(int(start_g), total))
    e = max(s, min(int(end_g), total))
    return "".join(clusters[s:e])


def delete_selection(text: str, start_g: int, end_g: int) -> Tuple[str, int]:
    """Delete grapheme range `[start_g, end_g)` and return `(new_text, start_g)`."""
    clusters = split_graphemes(str(text or ""))
    total = len(clusters)
    s = max(0, min(int(start_g), total))
    e = max(s, min(int(end_g), total))
    return "".join(clusters[:s] + clusters[e:]), s


def replace_selection(text: str, start_g: int, end_g: int, replacement: str) -> Tuple[str, int]:
    """Replace grapheme range `[start_g, end_g)` with `replacement` and advance cursor."""
    clusters = split_graphemes(str(text or ""))
    total = len(clusters)
    s = max(0, min(int(start_g), total))
    e = max(s, min(int(end_g), total))
    rep = str(replacement or "")
    new_text = "".join(clusters[:s]) + rep + "".join(clusters[e:])
    return new_text, s + len(split_graphemes(rep))


def delete_word_before_cursor(text: str, cursor: int) -> Tuple[str, int]:
    """Delete the preceding word (after skipping trailing whitespace) before `cursor`."""
    raw = str(text or "")
    clusters = split_graphemes(raw)
    c = max(0, min(int(cursor), len(clusters)))
    if c <= 0:
        return raw, 0
    idx = c
    while idx > 0 and clusters[idx - 1] in _WORD_BREAK_CLUSTERS:
        idx -= 1
    while idx > 0 and clusters[idx - 1] not in _WORD_BREAK_CLUSTERS:
        idx -= 1
    return "".join(clusters[:idx] + clusters[c:]), idx


def compute_backspace_repeat_interval(hold_seconds: float) -> float:
    """Return monotonically accelerating repeat interval (seconds) for held `Backspace`."""
    held = float(hold_seconds)
    if held < BACKSPACE_INITIAL_DELAY:
        return BACKSPACE_BASE_INTERVAL
    elapsed_repeat = held - BACKSPACE_INITIAL_DELAY
    return max(
        BACKSPACE_MIN_INTERVAL,
        BACKSPACE_BASE_INTERVAL / (1.0 + BACKSPACE_ACCEL_RATE * elapsed_repeat),
    )


def move_cursor_left(text: str, cursor: int) -> int:
    """Move cursor one grapheme cluster left, clamped to 0."""
    c = clamp_cursor(text, cursor)
    return max(0, c - 1)


def move_cursor_right(text: str, cursor: int) -> int:
    """Move cursor one grapheme cluster right, clamped to end of `text`."""
    clusters = split_graphemes(str(text or ""))
    c = max(0, min(int(cursor), len(clusters)))
    return min(len(clusters), c + 1)


def move_cursor_home(text: str, cursor: int, multiline: bool = False) -> int:
    """Move cursor to start of text, or start of current `\\n`-delimited line when `multiline=True`."""
    clusters = split_graphemes(str(text or ""))
    c = max(0, min(int(cursor), len(clusters)))
    if not multiline:
        return 0
    idx = c
    while idx > 0 and clusters[idx - 1] != "\n":
        idx -= 1
    return idx


def move_cursor_end(text: str, cursor: int, multiline: bool = False) -> int:
    """Move cursor to end of text, or end of current `\\n`-delimited line when `multiline=True`."""
    clusters = split_graphemes(str(text or ""))
    c = max(0, min(int(cursor), len(clusters)))
    if not multiline:
        return len(clusters)
    idx = c
    n = len(clusters)
    while idx < n and clusters[idx] != "\n":
        idx += 1
    return idx


def _measure(active_font: Optional[Font], text: str, font_size: float) -> float:
    if not text:
        return 0.0
    return float(measure_text_width(active_font, text, float(font_size)))


def _closest_col_for_x(
    line_clusters: List[str],
    rel_x: float,
    font_size: float,
    active_font: Optional[Font],
) -> int:
    """Return local grapheme offset `[0, len(line_clusters)]` nearest to `rel_x`."""
    if not line_clusters or rel_x <= 0.0:
        return 0
    prev_w = 0.0
    prefix = ""
    for i, g in enumerate(line_clusters):
        prefix += g
        next_w = _measure(active_font, prefix, font_size)
        if rel_x <= next_w:
            return i if (rel_x - prev_w) < (next_w - rel_x) else i + 1
        prev_w = next_w
    return len(line_clusters)


def wrap_modal_lines_with_spans(
    text: str,
    max_width: float,
    font_size: float,
    active_font: Optional[Font] = None,
) -> List[Tuple[str, int, int]]:
    """Wrap `text` on grapheme boundaries returning `(line_str, start_g, end_g)` spans."""
    raw = str(text or "")
    if not raw:
        return [("", 0, 0)]

    clusters = split_graphemes(raw)
    total = len(clusters)
    limit = max(24.0, float(max_width))
    spans: List[Tuple[str, int, int]] = []

    para_start = 0
    while para_start <= total:
        para_end = para_start
        while para_end < total and clusters[para_end] != "\n":
            para_end += 1

        if para_end == para_start:
            spans.append(("", para_start, para_start))
        else:
            line_start = para_start
            while line_start < para_end:
                end_fit = line_start
                buf = ""
                while end_fit < para_end:
                    cand = buf + clusters[end_fit]
                    if end_fit > line_start and _measure(active_font, cand, font_size) > limit:
                        break
                    buf = cand
                    end_fit += 1

                if end_fit >= para_end:
                    spans.append(("".join(clusters[line_start:para_end]), line_start, para_end))
                    break

                break_idx = end_fit
                if clusters[end_fit] != " " and clusters[end_fit - 1] != " ":
                    search = end_fit - 1
                    while search > line_start and clusters[search - 1] != " ":
                        search -= 1
                    if search > line_start:
                        break_idx = search

                spans.append(("".join(clusters[line_start:break_idx]), line_start, break_idx))
                line_start = break_idx

        if para_end >= total:
            break
        para_start = para_end + 1

    return spans


def cursor_to_line_col(
    text: str,
    cursor: int,
    max_width: float,
    font_size: float,
    active_font: Optional[Font] = None,
) -> Tuple[int, float, List[Tuple[str, int, int]]]:
    """Map grapheme `cursor` to `(line_idx, pixel_x_from_left, spans)`."""
    raw = str(text or "")
    clusters = split_graphemes(raw)
    c = max(0, min(int(cursor), len(clusters)))
    spans = wrap_modal_lines_with_spans(raw, max_width, font_size, active_font)

    matched_idx = 0
    for idx, (_ln, start_g, end_g) in enumerate(spans):
        if start_g <= c <= end_g:
            matched_idx = idx
        elif c > end_g:
            matched_idx = idx

    _ln, start_g, _end_g = spans[matched_idx]
    prefix = "".join(clusters[start_g:c])
    px = _measure(active_font, prefix, font_size)
    return matched_idx, px, spans


def compute_multiline_scroll_line(
    cursor_line: int,
    cur_scroll: int,
    max_vis: int,
    total_lines: int,
) -> int:
    """Keep `cursor_line` inside `[scroll, scroll + max_vis - 1]` deterministically."""
    vis = max(1, int(max_vis))
    tot = max(1, int(total_lines))
    max_scroll = max(0, tot - vis)
    scroll = max(0, min(int(cur_scroll), max_scroll))
    c_line = max(0, min(int(cursor_line), tot - 1))
    if c_line < scroll:
        scroll = c_line
    elif c_line >= scroll + vis:
        scroll = min(max_scroll, c_line - vis + 1)
    return max(0, min(scroll, max_scroll))


def move_cursor_vertical(
    text: str,
    cursor: int,
    delta_lines: int,
    max_width: float,
    font_size: float,
    active_font: Optional[Font] = None,
) -> int:
    """Move `cursor` vertically across wrapped lines while preserving horizontal alignment."""
    raw = str(text or "")
    clusters = split_graphemes(raw)
    c = max(0, min(int(cursor), len(clusters)))
    line_idx, target_x, spans = cursor_to_line_col(raw, c, max_width, font_size, active_font)
    new_line = max(0, min(len(spans) - 1, line_idx + int(delta_lines)))
    if new_line == line_idx:
        return c

    _ln, start_g, end_g = spans[new_line]
    line_clusters = clusters[start_g:end_g]
    local_col = _closest_col_for_x(line_clusters, target_x, font_size, active_font)
    target_g = start_g + local_col

    if (
        new_line + 1 < len(spans)
        and spans[new_line + 1][1] == end_g
        and end_g > start_g
        and target_g >= end_g
    ):
        target_g = end_g - 1
    return target_g


def compute_single_line_view(
    text: str,
    cursor: int,
    max_width: float,
    font_size: float,
    active_font: Optional[Font] = None,
) -> Tuple[str, float, int]:
    """Compute cursor-following horizontal slice `(visible_text, cursor_x_offset, vis_start_g)`."""
    raw = str(text or "")
    clusters = split_graphemes(raw)
    total = len(clusters)
    c = max(0, min(int(cursor), total))
    if total == 0:
        return "", 0.0, 0

    limit = max(8.0, float(max_width))
    if _measure(active_font, raw, font_size) <= limit:
        cx = _measure(active_font, "".join(clusters[:c]), font_size)
        return raw, cx, 0

    vis_start = c
    left_buf = ""
    while vis_start > 0:
        cand = clusters[vis_start - 1] + left_buf
        if _measure(active_font, cand, font_size) > limit:
            break
        left_buf = cand
        vis_start -= 1

    vis_end = c
    win_buf = left_buf
    while vis_end < total:
        cand = win_buf + clusters[vis_end]
        if vis_end > vis_start and _measure(active_font, cand, font_size) > limit:
            break
        win_buf = cand
        vis_end += 1

    cx = _measure(active_font, "".join(clusters[vis_start:c]), font_size)
    return win_buf, cx, vis_start


def compute_single_line_selection_span(
    text: str,
    cursor: int,
    sel_start: int,
    sel_end: int,
    max_width: float,
    font_size: float,
    active_font: Optional[Font] = None,
) -> Optional[Tuple[float, float]]:
    """Compute visible `(x_offset, width)` selection span for a single-line input, or `None`."""
    raw = str(text or "")
    clusters = split_graphemes(raw)
    total = len(clusters)
    s = max(0, min(int(sel_start), total))
    e = max(0, min(int(sel_end), total))
    if s >= e or total == 0:
        return None

    disp, _c_px, vis_start_g = compute_single_line_view(raw, cursor, max_width, font_size, active_font)
    vis_end_g = vis_start_g + len(split_graphemes(disp))
    clip_s = max(s, vis_start_g)
    clip_e = min(e, vis_end_g)
    if clip_s >= clip_e:
        return None

    limit = max(8.0, float(max_width))
    sx = max(0.0, min(limit, _measure(active_font, "".join(clusters[vis_start_g:clip_s]), font_size)))
    ex = max(sx, min(limit, _measure(active_font, "".join(clusters[vis_start_g:clip_e]), font_size)))
    if ex <= sx:
        return None
    return sx, ex - sx


def compute_multiline_selection_rects(
    text: str,
    sel_start: int,
    sel_end: int,
    max_width: float,
    scroll_line: int,
    max_vis: int,
    font_size: float,
    active_font: Optional[Font] = None,
) -> List[Tuple[int, float, float]]:
    """Compute visible `(vis_row_idx, x_offset, width)` selection rects for multiline text."""
    raw = str(text or "")
    clusters = split_graphemes(raw)
    total = len(clusters)
    s = max(0, min(int(sel_start), total))
    e = max(0, min(int(sel_end), total))
    if s >= e or total == 0:
        return []

    spans = wrap_modal_lines_with_spans(raw, max_width, font_size, active_font)
    vis = max(1, int(max_vis))
    max_scroll = max(0, len(spans) - vis)
    scroll = max(0, min(int(scroll_line), max_scroll))
    limit = max(24.0, float(max_width))
    empty_line_w = max(4.0, float(font_size) * 0.35)

    rects: List[Tuple[int, float, float]] = []
    for vis_row, (_ln, sg, eg) in enumerate(spans[scroll : scroll + vis]):
        clip_s = max(s, sg)
        clip_e = min(e, eg)
        if clip_s < clip_e:
            sx = max(0.0, min(limit, _measure(active_font, "".join(clusters[sg:clip_s]), font_size)))
            ex = max(sx, min(limit, _measure(active_font, "".join(clusters[sg:clip_e]), font_size)))
            if ex > sx:
                rects.append((vis_row, sx, ex - sx))
        elif s <= eg < e and (sg == eg or (eg < total and clusters[eg] == "\n")):
            sx = max(0.0, min(limit, _measure(active_font, "".join(clusters[sg:eg]), font_size)))
            rects.append((vis_row, sx, empty_line_w))
    return rects


def cursor_from_single_line_click(
    text: str,
    rel_x: float,
    max_width: float,
    font_size: float,
    active_font: Optional[Font] = None,
    vis_start_g: int = 0,
) -> int:
    """Map single-line relative X click coordinate to global grapheme cursor index."""
    clusters = split_graphemes(str(text or ""))
    total = len(clusters)
    start_g = max(0, min(int(vis_start_g), total))
    if start_g >= total or rel_x <= 0.0:
        return start_g

    limit = max(8.0, float(max_width))
    end_g = start_g
    buf = ""
    while end_g < total:
        cand = buf + clusters[end_g]
        if end_g > start_g and _measure(active_font, cand, font_size) > limit:
            break
        buf = cand
        end_g += 1

    local_col = _closest_col_for_x(clusters[start_g:end_g], float(rel_x), font_size, active_font)
    return start_g + local_col


def cursor_from_multiline_click(
    text: str,
    rel_x: float,
    rel_y: float,
    max_width: float,
    line_h: float,
    scroll_line: int,
    font_size: float,
    active_font: Optional[Font] = None,
) -> int:
    """Map multiline relative `(rel_x, rel_y)` click coordinate to global grapheme cursor index."""
    raw = str(text or "")
    clusters = split_graphemes(raw)
    spans = wrap_modal_lines_with_spans(raw, max_width, font_size, active_font)
    lh = max(1.0, float(line_h))
    clicked_row = int(float(rel_y) // lh) if float(rel_y) >= 0.0 else 0
    target_line = max(0, min(len(spans) - 1, max(0, int(scroll_line)) + clicked_row))
    _ln, start_g, end_g = spans[target_line]
    local_col = _closest_col_for_x(clusters[start_g:end_g], float(rel_x), font_size, active_font)
    target_g = start_g + local_col
    if (
        target_line + 1 < len(spans)
        and spans[target_line + 1][1] == end_g
        and end_g > start_g
        and target_g >= end_g
    ):
        target_g = end_g - 1
    return target_g


def is_cursor_blink_visible(
    blink_epoch: float,
    now: Optional[float] = None,
    period: float = 1.0,
    on_ratio: float = 0.53,
) -> bool:
    """Return True during the visible phase of the cursor blink cycle."""
    cur_t = time.monotonic() if now is None else float(now)
    p = max(0.05, float(period))
    r = max(0.0, min(1.0, float(on_ratio)))
    elapsed = max(0.0, cur_t - float(blink_epoch))
    phase = (elapsed % p) / p
    return phase < r
