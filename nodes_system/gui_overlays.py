"""Screen-space toolbar, submenus, legend, warning banner, tooltips, and modal dialogs."""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional, Tuple, Union

from pyray import *

from .constants import FILE_PAIR_PALETTE, TOOLBAR_HEIGHT, hex_to_color
from .font_manager import draw_text_with_fallback, measure_text_width, split_graphemes
from .gui_text_edit import (
    BACKSPACE_INITIAL_DELAY,
    compute_backspace_repeat_interval,
    compute_multiline_scroll_line,
    compute_multiline_selection_rects,
    compute_single_line_selection_span,
    compute_single_line_view,
    cursor_from_multiline_click,
    cursor_from_single_line_click,
    cursor_to_line_col,
    delete_at_cursor,
    delete_before_cursor,
    delete_selection,
    delete_word_before_cursor,
    get_selected_text,
    insert_text_at_cursor,
    is_cursor_blink_visible,
    move_cursor_end,
    move_cursor_home,
    move_cursor_left,
    move_cursor_right,
    move_cursor_vertical,
    normalize_selection,
    replace_selection,
    wrap_modal_lines_with_spans,
)
from .loop_lookup import adjust_loop_fields_on_change
from .modal_state import (
    DEFAULT_DESC_WRAP_W,
    DESC_FONT_SIZE,
    DESC_LINE_H,
    MODAL_KIND_OPTIONS,
    MODAL_LOOP_OPTIONS,
    POPUP_MAX_ROWS,
    OverlayState,
    apply_selected_suggestion,
    clamp_popup_scroll,
    clear_field_selection,
    get_cursor,
    get_field_selection,
    is_deterministic_modal_field,
    is_lookup_field,
    is_loop_modal,
    is_text_modal_open,
    make_overlay_state,
    open_overlay_state,
    refresh_autocomplete,
    refresh_param_validation,
    reset_condition_compose,
    reset_modal_interaction_state,
    resolve_edit_overlay_kind,
    scroll_popup_by,
    sync_desc_scroll,
)
from .node_lookup import validate_parameters_text

FONT_SIZE_PRESETS: Tuple[int, ...] = (10, 12, 14, 16, 18, 20, 24)

_LOOKUP_BTN_W = 24.0
_POPUP_ROW_H = 22.0
_POPUP_PAD_Y = 4.0
_SEL_HIGHLIGHT_COLOR = Color(58, 110, 185, 190)


def _read_sanitized_clipboard(is_multiline: bool) -> str:
    """Read clipboard text and sanitize control characters for single- or multi-line input."""
    try:
        raw_clip: Any = get_clipboard_text()
    except Exception:
        raw_clip = ""
    if isinstance(raw_clip, bytes):
        raw_clip = raw_clip.decode("utf-8", errors="ignore")
    clip = str(raw_clip or "").replace("\r\n", "\n").replace("\r", "\n")
    cleaned = "".join(ch for ch in clip if ch == "\n" or (ord(ch) >= 32 and ord(ch) != 127))
    return cleaned if is_multiline else cleaned.replace("\n", " ")


def _drain_chars() -> None:
    """Drain pending Raylib character queue events."""
    while get_char_pressed() != 0:
        pass


def _close_popup(state: OverlayState, reset_compose: bool = True) -> None:
    """Close autocomplete popup and optionally reset structured condition compose."""
    state.autocomplete_open, state.autocomplete_idx, state.popup_scroll_offset = False, -1, 0
    if reset_compose:
        reset_condition_compose(state)


def _apply_nav_selection(state: OverlayState, cur_key: str, cur_pos: int, shift_held: bool) -> None:
    """Anchor selection on Shift-navigation or clear selection on plain navigation."""
    if shift_held:
        if state.modal_selection_anchors.get(cur_key) is None:
            state.modal_selection_anchors[cur_key] = cur_pos
    else:
        clear_field_selection(state, cur_key)


def _insert_or_replace(
    cur_text: str, cur_pos: int, state: OverlayState, cur_key: str, inserted: str
) -> Tuple[str, int]:
    """Insert `inserted` at `cur_pos`, replacing any active selection first."""
    sel = normalize_selection(cur_text, state.modal_selection_anchors.get(cur_key), cur_pos)
    if sel is not None:
        clear_field_selection(state, cur_key)
        return replace_selection(cur_text, sel[0], sel[1], inserted)
    return insert_text_at_cursor(cur_text, cur_pos, inserted)


def _is_optional_deterministic_field(state: OverlayState, fkey: str) -> bool:
    """Return True if `fkey` is an optional deterministic loop field that can be cleared."""
    if not is_deterministic_modal_field(state.active_overlay, fkey):
        return False
    ltype = (state.modal_fields.get("loop_type") or "for_each").strip().lower()
    if fkey == "collection":
        return ltype in ("while", "do_while", "auto", "agent")
    if fkey == "condition":
        return ltype in ("for_each", "range_for", "auto", "agent")
    return False


def _apply_single_backspace(
    cur_text: str, cur_pos: int, state: OverlayState, cur_key: str, ctrl_held: bool, is_deterministic: bool
) -> Tuple[str, int, bool]:
    """Apply one backspace deletion step respecting selections, Ctrl+Backspace, and deterministic fields."""
    if is_deterministic:
        if _is_optional_deterministic_field(state, cur_key) and (cur_text != "" or cur_pos != 0):
            clear_field_selection(state, cur_key)
            return "", 0, True
        return cur_text, cur_pos, False

    sel = normalize_selection(cur_text, state.modal_selection_anchors.get(cur_key), cur_pos)
    if sel is not None:
        clear_field_selection(state, cur_key)
        new_t, new_c = delete_selection(cur_text, sel[0], sel[1])
        return new_t, new_c, True
    if ctrl_held:
        new_t, new_c = delete_word_before_cursor(cur_text, cur_pos)
        return new_t, new_c, (new_t != cur_text or new_c != cur_pos)
    new_t, new_c = delete_before_cursor(cur_text, cur_pos)
    return new_t, new_c, (new_t != cur_text or new_c != cur_pos)


def set_warning(state: OverlayState, msg: str, duration: float = 4.5, now: Optional[float] = None) -> None:
    """Set a timed warning banner message."""
    cur_t = time.monotonic() if now is None else now
    state.warning_msg = msg
    state.warning_deadline = cur_t + duration


def clear_expired_warning(state: OverlayState, now: Optional[float] = None) -> None:
    """Clear `state.warning_msg` once its deadline has elapsed."""
    if state.warning_msg:
        cur_t = time.monotonic() if now is None else now
        if cur_t >= state.warning_deadline:
            state.warning_msg = ""


def compute_toolbar_rects(sw: float) -> Dict[str, Rectangle]:
    """Compute screen-space rectangles for the 2-row compact toolbar."""
    return {
        "toolbar": Rectangle(0.0, 0.0, sw, TOOLBAR_HEIGHT),
        "minus": Rectangle(174.0, 6.0, 28.0, 28.0),
        "plus": Rectangle(252.0, 6.0, 28.0, 28.0),
        "fit": Rectangle(288.0, 6.0, 68.0, 28.0),
        "hl": Rectangle(364.0, 6.0, 156.0, 28.0),
        "legend": Rectangle(528.0, 6.0, 94.0, 28.0),
        "fonts": Rectangle(630.0, 6.0, 70.0, 28.0),
        "colors": Rectangle(708.0, 6.0, 74.0, 28.0),
        "save": Rectangle(sw - 86.0, 6.0, 74.0, 28.0),
        "add_stage": Rectangle(12.0, 38.0, 68.0, 28.0),
        "ren_stage": Rectangle(86.0, 38.0, 66.0, 28.0),
        "del_stage": Rectangle(158.0, 38.0, 76.0, 28.0),
        "add_node": Rectangle(246.0, 38.0, 66.0, 28.0),
        "add_loop": Rectangle(318.0, 38.0, 64.0, 28.0),
        "edit_node": Rectangle(388.0, 38.0, 76.0, 28.0),
        "del_node": Rectangle(470.0, 38.0, 76.0, 28.0),
        "del_edge": Rectangle(552.0, 38.0, 76.0, 28.0),
    }


def compute_overlay_rects(
    sw: float,
    active_overlay: Optional[str] = None,
    modal_field_order: Optional[List[str]] = None,
) -> Dict[str, Rectangle]:
    """Compute screen-space rectangles for submenus, modal, and warning banner."""
    fonts_panel = Rectangle(min(sw - 380.0, 630.0), TOOLBAR_HEIGHT + 4.0, 370.0, 412.0)
    fonts_list = Rectangle(fonts_panel.x + 10.0, fonts_panel.y + 52.0, 350.0, 196.0)
    colors_panel = Rectangle(min(sw - 410.0, 680.0), TOOLBAR_HEIGHT + 4.0, 400.0, 320.0)
    colors_list = Rectangle(colors_panel.x + 10.0, colors_panel.y + 38.0, 380.0, 270.0)
    has_desc = "description" in (modal_field_order or [])
    if active_overlay == "rename_stage":
        mw, mh = 460.0, 190.0
    elif has_desc or active_overlay in ("add_node", "add_loop", "edit_node", "edit_loop", None):
        mw, mh = 560.0, 464.0
    else:
        mw, mh = 460.0, 340.0
    modal_rec = Rectangle((sw - mw) * 0.5, TOOLBAR_HEIGHT + 40.0, mw, mh)
    warn_rec = Rectangle(12.0, TOOLBAR_HEIGHT + 8.0, min(sw - 260.0, 660.0), 32.0)
    return {
        "fonts_panel": fonts_panel,
        "fonts_list": fonts_list,
        "colors_panel": colors_panel,
        "colors_list": colors_list,
        "modal": modal_rec,
        "warning_banner": warn_rec,
    }


def compute_modal_field_rects(
    modal_rec: Rectangle,
    active_overlay_or_order: Optional[Union[str, List[str]]],
    modal_field_order: Optional[List[str]] = None,
) -> List[Tuple[str, Rectangle]]:
    """Compute `(field_key, rect)` pairs shared by `draw_text_modal` and `hit_test_text_modal`."""
    if modal_field_order is None and isinstance(active_overlay_or_order, list):
        active_overlay, field_order = None, active_overlay_or_order
    else:
        active_overlay = active_overlay_or_order if isinstance(active_overlay_or_order, str) else None
        field_order = modal_field_order or []

    fy = modal_rec.y + 42.0
    if active_overlay in ("add_node", "edit_node"):
        fy += 58.0
    elif is_loop_modal(active_overlay):
        fy += 32.0

    field_x = modal_rec.x + 130.0
    field_w = max(180.0, modal_rec.width - 150.0)
    out: List[Tuple[str, Rectangle]] = []
    for fkey in field_order:
        h = 76.0 if fkey == "description" else 24.0
        out.append((fkey, Rectangle(field_x, fy, field_w, h)))
        fy += (h + 8.0) if fkey == "description" else 32.0
    return out


def compute_lookup_toggle_rect(frec: Rectangle) -> Rectangle:
    """Compute the `v` dropdown toggle button rectangle on the right edge of `frec`."""
    return Rectangle(frec.x + frec.width - _LOOKUP_BTN_W, frec.y, _LOOKUP_BTN_W, frec.height)


def compute_autocomplete_popup_rect(modal_rec: Rectangle, state: OverlayState) -> Optional[Rectangle]:
    """Compute the floating autocomplete dropdown rectangle if open with suggestions."""
    if (
        not state.autocomplete_open
        or not state.autocomplete_suggestions
        or state.active_overlay not in ("add_node", "edit_node", "add_loop", "edit_loop")
        or not state.modal_field_order
    ):
        return None
    idx = max(0, min(state.modal_active_idx, len(state.modal_field_order) - 1))
    target_key = state.autocomplete_field or state.modal_field_order[idx]
    if not is_lookup_field(state.active_overlay, target_key):
        return None
    f_rects = compute_modal_field_rects(modal_rec, state.active_overlay, state.modal_field_order)
    anchor_rec = next((frec for fkey, frec in f_rects if fkey == target_key), None)
    if anchor_rec is None:
        return None
    vis_count = min(len(state.autocomplete_suggestions), POPUP_MAX_ROWS)
    return Rectangle(
        anchor_rec.x, anchor_rec.y + anchor_rec.height + 2.0,
        anchor_rec.width, vis_count * _POPUP_ROW_H + _POPUP_PAD_Y * 2.0,
    )


def _wrap_modal_lines(
    text: str, max_width: float, font_size: float, active_font: Optional[Font] = None
) -> List[str]:
    """Word-wrap `text` into display lines fitting `max_width` without truncation."""
    raw = str(text or "")
    return [ln for ln, _sg, _eg in wrap_modal_lines_with_spans(raw, max_width, font_size, active_font)] if raw else []


def hit_test_toolbar(
    mouse: Vector2,
    rects: Dict[str, Rectangle],
    selected_stage_id: Optional[str],
    selected_node_id: Optional[str],
    selected_edge_id: Optional[str],
) -> Optional[str]:
    """Return clicked toolbar button action key or None."""
    checks: List[Tuple[str, bool]] = [
        ("minus", True),
        ("plus", True),
        ("fit", True),
        ("hl", True),
        ("legend", True),
        ("fonts", True),
        ("colors", True),
        ("add_stage", True),
        ("ren_stage", bool(selected_stage_id)),
        ("del_stage", bool(selected_stage_id)),
        ("add_node", True),
        ("add_loop", True),
        ("edit_node", bool(selected_node_id)),
        ("del_node", bool(selected_node_id)),
        ("del_edge", bool(selected_edge_id)),
        ("save", True),
    ]
    for key, enabled in checks:
        if enabled and check_collision_point_rec(mouse, rects[key]):
            return key
    return None


def hit_test_fonts_submenu(
    mouse: Vector2,
    panel_rec: Rectangle,
    list_rec: Rectangle,
    cur_font: Dict[str, Any],
    family_names: List[str],
    grouped_fonts: Dict[str, List[Dict[str, str]]],
    fonts_scroll_y: float,
) -> Optional[Dict[str, Any]]:
    """Return updated font config dict if a font control was clicked, else None."""
    if check_collision_point_rec(mouse, list_rec):
        rel_y = mouse.y - list_rec.y + fonts_scroll_y
        idx = int(rel_y // 24.0)
        if 0 <= idx < len(family_names):
            fam = family_names[idx]
            styles = grouped_fonts[fam]
            chosen = next((st for st in styles if st["style"].lower() == "regular"), styles[0])
            new_cfg = dict(cur_font)
            new_cfg.update({"family": chosen["family"], "style": chosen["style"], "path": chosen["path"]})
            return new_cfg
        return None

    cur_fam = cur_font.get("family", "Default")
    styles = grouped_fonts.get(cur_fam, [])
    sx, sy = panel_rec.x + 10.0, panel_rec.y + 256.0
    for idx, st in enumerate(styles):
        if idx > 0 and idx % 4 == 0:
            sx = panel_rec.x + 10.0
            sy += 26.0
        s_rec = Rectangle(sx, sy, 82.0, 22.0)
        if sy <= panel_rec.y + 332.0 and check_collision_point_rec(mouse, s_rec):
            new_cfg = dict(cur_font)
            new_cfg.update({"style": st["style"], "path": st["path"]})
            return new_cfg
        sx += 88.0

    sz_minus = Rectangle(panel_rec.x + 10.0, panel_rec.y + 344.0, 30.0, 24.0)
    sz_plus = Rectangle(panel_rec.x + 76.0, panel_rec.y + 344.0, 30.0, 24.0)
    if check_collision_point_rec(mouse, sz_minus):
        new_cfg = dict(cur_font)
        new_cfg["size"] = max(10, int(new_cfg.get("size", 14)) - 1)
        return new_cfg
    if check_collision_point_rec(mouse, sz_plus):
        new_cfg = dict(cur_font)
        new_cfg["size"] = min(32, int(new_cfg.get("size", 14)) + 1)
        return new_cfg

    px, py = panel_rec.x + 10.0, panel_rec.y + 376.0
    for preset in FONT_SIZE_PRESETS:
        if check_collision_point_rec(mouse, Rectangle(px, py, 42.0, 24.0)):
            new_cfg = dict(cur_font)
            new_cfg["size"] = preset
            return new_cfg
        px += 48.0
    return None


def hit_test_colors_submenu(
    mouse: Vector2,
    list_rec: Rectangle,
    pair_list: List[str],
    colors_scroll_y: float,
) -> Optional[Tuple[str, str]]:
    """Return `(pair_name, hex_color)` if a palette swatch was clicked, else None."""
    if not check_collision_point_rec(mouse, list_rec):
        return None
    for idx, pname in enumerate(pair_list):
        iy = list_rec.y + idx * 32.0 - colors_scroll_y
        if iy + 28.0 < list_rec.y or iy > list_rec.y + list_rec.height:
            continue
        sx = list_rec.x + 146.0
        for sw_hex in FILE_PAIR_PALETTE:
            if check_collision_point_rec(mouse, Rectangle(sx, iy + 5.0, 16.0, 16.0)):
                return pname, sw_hex
            sx += 19.0
    return None


def is_modal_or_popup_hit(mouse: Vector2, modal_rec: Rectangle, state: OverlayState) -> bool:
    """Return True if `mouse` hits either `modal_rec` or an open autocomplete popup."""
    if check_collision_point_rec(mouse, modal_rec):
        return True
    popup_rec = compute_autocomplete_popup_rect(modal_rec, state)
    return popup_rec is not None and check_collision_point_rec(mouse, popup_rec)


def hit_test_text_modal(
    mouse: Vector2, modal_rec: Rectangle, active_overlay: Optional[str], modal_field_order: List[str]
) -> Tuple[Optional[str], Optional[int], Optional[Tuple[str, str]]]:
    """Hit-test modal chips, text fields, and Submit/Cancel buttons."""
    fy = modal_rec.y + 42.0
    field_update: Optional[Tuple[str, str]] = None
    if active_overlay in ("add_node", "edit_node"):
        kx = modal_rec.x + 16.0
        for idx, kopt in enumerate(MODAL_KIND_OPTIONS):
            if check_collision_point_rec(mouse, Rectangle(kx + (idx % 4) * 106.0, fy + (idx // 4) * 26.0, 100.0, 22.0)):
                field_update = ("kind", kopt)
                break
    elif is_loop_modal(active_overlay):
        lx = modal_rec.x + 16.0
        for idx, lopt in enumerate(MODAL_LOOP_OPTIONS):
            if check_collision_point_rec(mouse, Rectangle(lx + idx * 132.0, fy, 124.0, 24.0)):
                field_update = ("loop_type", lopt)
                break

    new_active_idx: Optional[int] = None
    for fidx, (_fkey, frec) in enumerate(compute_modal_field_rects(modal_rec, active_overlay, modal_field_order)):
        if check_collision_point_rec(mouse, frec):
            new_active_idx = fidx
            break

    btn_ok = Rectangle(modal_rec.x + modal_rec.width - 180.0, modal_rec.y + modal_rec.height - 40.0, 80.0, 28.0)
    btn_cancel = Rectangle(modal_rec.x + modal_rec.width - 92.0, modal_rec.y + modal_rec.height - 40.0, 76.0, 28.0)
    if check_collision_point_rec(mouse, btn_ok):
        return "submit", new_active_idx, field_update
    if check_collision_point_rec(mouse, btn_cancel):
        return "cancel", new_active_idx, field_update
    return None, new_active_idx, field_update


def _open_field_popup(state: OverlayState, fkey: str, arch_data: Dict[str, Any]) -> None:
    """Open autocomplete dropdown for `fkey` and populate candidate rows."""
    reset_condition_compose(state)
    state.popup_scroll_offset = 0
    refresh_autocomplete(state, arch_data, auto_open=False)
    state.autocomplete_open = bool(state.autocomplete_suggestions)
    state.autocomplete_field = fkey if state.autocomplete_open else ""
    state.autocomplete_idx = -1
    clamp_popup_scroll(state, POPUP_MAX_ROWS)


def handle_modal_click(
    mouse: Vector2,
    modal_rec: Rectangle,
    state: OverlayState,
    arch_data: Dict[str, Any],
    active_font: Optional[Font] = None,
) -> Optional[str]:
    """Process a mouse click inside a text modal or its autocomplete popup."""
    popup_rec = compute_autocomplete_popup_rect(modal_rec, state)
    if popup_rec is not None and check_collision_point_rec(mouse, popup_rec):
        offset = clamp_popup_scroll(state, POPUP_MAX_ROWS)
        vis_items = state.autocomplete_suggestions[offset : offset + POPUP_MAX_ROWS]
        rel_y = mouse.y - (popup_rec.y + _POPUP_PAD_Y)
        if rel_y >= 0.0 and state.modal_field_order:
            item_idx = int(rel_y // _POPUP_ROW_H)
            if 0 <= item_idx < len(vis_items):
                idx = max(0, min(state.modal_active_idx, len(state.modal_field_order) - 1))
                target_key = state.autocomplete_field or state.modal_field_order[idx]
                apply_selected_suggestion(state, target_key, vis_items[item_idx], arch_data)
        state.dragging_text_field = None
        return None

    field_rects = compute_modal_field_rects(modal_rec, state.active_overlay, state.modal_field_order)
    for fidx, (fkey, frec) in enumerate(field_rects):
        if is_lookup_field(state.active_overlay, fkey) and check_collision_point_rec(mouse, compute_lookup_toggle_rect(frec)):
            was_same_open = state.autocomplete_open and state.autocomplete_field == fkey
            if fidx != state.modal_active_idx and 0 <= state.modal_active_idx < len(state.modal_field_order):
                clear_field_selection(state, state.modal_field_order[state.modal_active_idx])
            state.modal_active_idx, state.dragging_text_field = fidx, None
            if was_same_open:
                _close_popup(state)
            else:
                _open_field_popup(state, fkey, arch_data)
            state.cursor_blink_epoch = time.monotonic()
            return None

    btn_action, new_idx, field_update = hit_test_text_modal(
        mouse, modal_rec, state.active_overlay, state.modal_field_order
    )
    if field_update is not None:
        state.modal_fields[field_update[0]] = field_update[1]
        _close_popup(state)
        if is_loop_modal(state.active_overlay) and field_update[0] == "loop_type":
            state.modal_fields.update(adjust_loop_fields_on_change(state.modal_fields, "loop_type", arch_data))
            for dep_k in ("iterator_type", "iterator_var", "condition"):
                state.modal_cursors[dep_k] = len(split_graphemes(state.modal_fields.get(dep_k, "")))
                clear_field_selection(state, dep_k)
            refresh_autocomplete(state, arch_data, auto_open=False)
        else:
            refresh_param_validation(state, arch_data)
        state.cursor_blink_epoch = time.monotonic()

    if new_idx is not None and 0 <= new_idx < len(field_rects):
        switched = new_idx != state.modal_active_idx
        if switched and 0 <= state.modal_active_idx < len(state.modal_field_order):
            clear_field_selection(state, state.modal_field_order[state.modal_active_idx])
        state.modal_active_idx = new_idx
        if switched:
            _close_popup(state)
        fkey, frec = field_rects[new_idx]
        val, prev_cursor = state.modal_fields.get(fkey, ""), get_cursor(state, fkey)
        shift_held = is_key_down(KEY_LEFT_SHIFT) or is_key_down(KEY_RIGHT_SHIFT)
        if fkey == "description":
            new_pos = cursor_from_multiline_click(
                val, mouse.x - (frec.x + 6.0), mouse.y - (frec.y + 5.0),
                frec.width - 12.0, DESC_LINE_H, state.desc_scroll_line, DESC_FONT_SIZE, active_font,
            )
        else:
            text_max_w = frec.width - 12.0 - (_LOOKUP_BTN_W if is_lookup_field(state.active_overlay, fkey) else 0.0)
            _disp, _cx, vis_start_g = compute_single_line_view(val, prev_cursor, text_max_w, DESC_FONT_SIZE, active_font)
            new_pos = cursor_from_single_line_click(
                val, mouse.x - (frec.x + 6.0), text_max_w, DESC_FONT_SIZE, active_font, vis_start_g=vis_start_g
            )
        if shift_held and not switched:
            if state.modal_selection_anchors.get(fkey) is None:
                state.modal_selection_anchors[fkey] = prev_cursor
        else:
            state.modal_selection_anchors[fkey] = new_pos
        state.modal_cursors[fkey] = new_pos
        state.dragging_text_field = fkey
        if is_deterministic_modal_field(state.active_overlay, fkey):
            _open_field_popup(state, fkey, arch_data)
        else:
            refresh_autocomplete(state, arch_data, auto_open=False)
        state.cursor_blink_epoch = time.monotonic()
    elif btn_action is None and field_update is None:
        _close_popup(state)
        state.dragging_text_field = None
    elif btn_action is not None:
        state.dragging_text_field = None

    return btn_action


def handle_modal_drag(
    mouse: Vector2, modal_rec: Rectangle, state: OverlayState, active_font: Optional[Font] = None
) -> None:
    """Extend selection for `state.dragging_text_field` with edge-overshoot scrolling."""
    fkey = state.dragging_text_field
    if not fkey or not is_text_modal_open(state.active_overlay):
        return
    field_rects = compute_modal_field_rects(modal_rec, state.active_overlay, state.modal_field_order)
    frec = next((r for k, r in field_rects if k == fkey), None)
    if frec is None:
        return
    val, cur_pos = state.modal_fields.get(fkey, ""), get_cursor(state, fkey)
    if state.modal_selection_anchors.get(fkey) is None:
        state.modal_selection_anchors[fkey] = cur_pos
    total = len(split_graphemes(val))

    if fkey == "description":
        max_w = frec.width - 12.0
        max_vis = max(1, int((frec.height - 8.0) // DESC_LINE_H))
        spans = wrap_modal_lines_with_spans(val, max_w, DESC_FONT_SIZE, active_font)
        rel_x = max(0.0, min(max_w, mouse.x - (frec.x + 6.0)))
        rel_y = mouse.y - (frec.y + 5.0)
        if rel_y < 0.0:
            new_pos = cursor_from_multiline_click(val, rel_x, 0.0, max_w, DESC_LINE_H, max(0, state.desc_scroll_line - 1), DESC_FONT_SIZE, active_font)
        elif rel_y >= max_vis * DESC_LINE_H:
            new_pos = cursor_from_multiline_click(val, rel_x, 0.0, max_w, DESC_LINE_H, min(len(spans) - 1, state.desc_scroll_line + max_vis), DESC_FONT_SIZE, active_font)
        else:
            new_pos = cursor_from_multiline_click(val, rel_x, rel_y, max_w, DESC_LINE_H, state.desc_scroll_line, DESC_FONT_SIZE, active_font)
        state.modal_cursors[fkey] = new_pos
        sync_desc_scroll(state, max_w, max_vis, active_font)
    else:
        text_max_w = frec.width - 12.0 - (_LOOKUP_BTN_W if is_lookup_field(state.active_overlay, fkey) else 0.0)
        vis_text, _cx, vis_start_g = compute_single_line_view(val, cur_pos, text_max_w, DESC_FONT_SIZE, active_font)
        vis_end_g = vis_start_g + len(split_graphemes(vis_text))
        rel_x = mouse.x - (frec.x + 6.0)
        if rel_x < 0.0 and vis_start_g > 0:
            new_pos = max(0, vis_start_g - 1)
        elif rel_x > text_max_w and vis_end_g < total:
            new_pos = min(total, vis_end_g + 1)
        else:
            new_pos = cursor_from_single_line_click(val, rel_x, text_max_w, DESC_FONT_SIZE, active_font, vis_start_g=vis_start_g)
        state.modal_cursors[fkey] = new_pos
    state.cursor_blink_epoch = time.monotonic()


def handle_modal_keyboard(
    state: OverlayState, arch_data: Optional[Dict[str, Any]] = None, dt: Optional[float] = None
) -> Optional[str]:
    """Process keyboard input for an open text modal; returns `'submit'`, `'cancel'`, or None."""
    if is_key_pressed(KEY_ESCAPE):
        _drain_chars()
        if state.condition_compose_step > 0:
            reset_condition_compose(state)
            refresh_autocomplete(state, arch_data, auto_open=True)
            state.cursor_blink_epoch = time.monotonic()
            return None
        if state.autocomplete_open:
            _close_popup(state, reset_compose=False)
            state.cursor_blink_epoch = time.monotonic()
            return None
        state.active_overlay = None
        reset_modal_interaction_state(state, clear_selections=True)
        return "cancel"

    shift_held = is_key_down(KEY_LEFT_SHIFT) or is_key_down(KEY_RIGHT_SHIFT)
    ctrl_held = is_key_down(KEY_LEFT_CONTROL) or is_key_down(KEY_RIGHT_CONTROL)

    if is_key_pressed(KEY_TAB) and state.modal_field_order:
        _drain_chars()
        prev_idx = max(0, min(state.modal_active_idx, len(state.modal_field_order) - 1))
        clear_field_selection(state, state.modal_field_order[prev_idx])
        state.modal_active_idx = (state.modal_active_idx + (-1 if shift_held else 1)) % len(state.modal_field_order)
        _close_popup(state)
        reset_modal_interaction_state(state, clear_selections=False)
        refresh_autocomplete(state, arch_data, auto_open=False)
        state.cursor_blink_epoch = time.monotonic()
        return None

    if not state.modal_field_order:
        _drain_chars()
        return "submit" if (is_key_pressed(KEY_ENTER) or is_key_pressed(KEY_KP_ENTER)) else None

    state.modal_active_idx = max(0, min(state.modal_active_idx, len(state.modal_field_order) - 1))
    cur_key = state.modal_field_order[state.modal_active_idx]
    is_lookup = is_lookup_field(state.active_overlay, cur_key)
    is_deterministic = is_deterministic_modal_field(state.active_overlay, cur_key)
    is_multiline = cur_key == "description"

    if is_key_pressed(KEY_ENTER) or is_key_pressed(KEY_KP_ENTER):
        _drain_chars()
        if state.autocomplete_open and 0 <= state.autocomplete_idx < len(state.autocomplete_suggestions):
            target_key = state.autocomplete_field or cur_key
            apply_selected_suggestion(state, target_key, state.autocomplete_suggestions[state.autocomplete_idx], arch_data)
            return None
        if is_multiline and shift_held:
            cur_text, cur_pos = state.modal_fields.get(cur_key, ""), get_cursor(state, cur_key)
            new_t, new_c = _insert_or_replace(cur_text, cur_pos, state, cur_key, "\n")
            state.modal_fields[cur_key], state.modal_cursors[cur_key] = new_t, new_c
            sync_desc_scroll(state)
            state.cursor_blink_epoch = time.monotonic()
            return None
        return "submit"

    if ctrl_held and is_key_pressed(KEY_SPACE) and is_lookup:
        _drain_chars()
        refresh_autocomplete(state, arch_data, auto_open=False)
        if state.autocomplete_open:
            _close_popup(state)
        elif state.autocomplete_suggestions:
            state.autocomplete_open, state.autocomplete_field = True, cur_key
            state.autocomplete_idx, state.popup_scroll_offset = -1, 0
        state.cursor_blink_epoch = time.monotonic()
        return None

    touched = edited = nav_popup = False
    cur_text, cur_pos = state.modal_fields.get(cur_key, ""), get_cursor(state, cur_key)

    if ctrl_held and is_key_pressed(KEY_A):
        state.modal_selection_anchors[cur_key] = 0
        cur_pos = len(split_graphemes(cur_text))
        state.modal_cursors[cur_key] = cur_pos
        touched = True

    if ctrl_held and is_key_pressed(KEY_C):
        sel = normalize_selection(cur_text, state.modal_selection_anchors.get(cur_key), cur_pos)
        if sel is not None:
            set_clipboard_text(get_selected_text(cur_text, sel[0], sel[1]))

    if ctrl_held and is_key_pressed(KEY_X) and not is_deterministic:
        sel = normalize_selection(cur_text, state.modal_selection_anchors.get(cur_key), cur_pos)
        if sel is not None:
            set_clipboard_text(get_selected_text(cur_text, sel[0], sel[1]))
            cur_text, cur_pos = delete_selection(cur_text, sel[0], sel[1])
            clear_field_selection(state, cur_key)
            touched = edited = True

    if is_key_pressed(KEY_LEFT):
        sel = normalize_selection(cur_text, state.modal_selection_anchors.get(cur_key), cur_pos)
        _apply_nav_selection(state, cur_key, cur_pos, shift_held)
        cur_pos = move_cursor_left(cur_text, cur_pos) if (shift_held or sel is None) else sel[0]
        touched = True
    if is_key_pressed(KEY_RIGHT):
        sel = normalize_selection(cur_text, state.modal_selection_anchors.get(cur_key), cur_pos)
        _apply_nav_selection(state, cur_key, cur_pos, shift_held)
        cur_pos = move_cursor_right(cur_text, cur_pos) if (shift_held or sel is None) else sel[1]
        touched = True
    if is_key_pressed(KEY_HOME):
        _apply_nav_selection(state, cur_key, cur_pos, shift_held)
        cur_pos = move_cursor_home(cur_text, cur_pos, multiline=is_multiline)
        touched = True
    if is_key_pressed(KEY_END):
        _apply_nav_selection(state, cur_key, cur_pos, shift_held)
        cur_pos = move_cursor_end(cur_text, cur_pos, multiline=is_multiline)
        touched = True

    up_pressed, down_pressed = is_key_pressed(KEY_UP), is_key_pressed(KEY_DOWN)
    if up_pressed or down_pressed:
        if is_lookup:
            if arch_data is not None:
                refresh_autocomplete(state, arch_data, auto_open=False)
            if state.autocomplete_suggestions:
                n_sugs = len(state.autocomplete_suggestions)
                if down_pressed:
                    state.autocomplete_idx = 0 if (not state.autocomplete_open or state.autocomplete_idx < 0) else (state.autocomplete_idx + 1) % n_sugs
                else:
                    state.autocomplete_idx = (n_sugs - 1) if (not state.autocomplete_open or state.autocomplete_idx < 0) else (state.autocomplete_idx - 1) % n_sugs
                state.autocomplete_open, state.autocomplete_field = True, cur_key
                clamp_popup_scroll(state, POPUP_MAX_ROWS)
                touched = nav_popup = True
        elif is_multiline:
            _apply_nav_selection(state, cur_key, cur_pos, shift_held)
            cur_pos = move_cursor_vertical(cur_text, cur_pos, -1 if up_pressed else 1, DEFAULT_DESC_WRAP_W, DESC_FONT_SIZE)
            touched = True

    step_dt = float(dt) if dt is not None else float(get_frame_time() or (1.0 / 60.0))
    step_dt = step_dt if step_dt > 0.0 else (1.0 / 60.0)
    if is_key_pressed(KEY_BACKSPACE):
        cur_text, cur_pos, did_del = _apply_single_backspace(cur_text, cur_pos, state, cur_key, ctrl_held, is_deterministic)
        if did_del:
            touched = edited = True
        state.backspace_hold_active, state.backspace_hold_elapsed, state.backspace_repeat_accum = True, 0.0, 0.0
    elif is_key_down(KEY_BACKSPACE):
        if not state.backspace_hold_active:
            state.backspace_hold_active, state.backspace_hold_elapsed, state.backspace_repeat_accum = True, 0.0, 0.0
        state.backspace_hold_elapsed += step_dt
        if state.backspace_hold_elapsed >= BACKSPACE_INITIAL_DELAY:
            state.backspace_repeat_accum += step_dt
            erasures = 0
            while erasures < 64:
                interval = compute_backspace_repeat_interval(state.backspace_hold_elapsed)
                if state.backspace_repeat_accum < interval:
                    break
                state.backspace_repeat_accum -= interval
                cur_text, cur_pos, did_del = _apply_single_backspace(cur_text, cur_pos, state, cur_key, ctrl_held, is_deterministic)
                if not did_del:
                    break
                touched = edited = True
                erasures += 1
    else:
        state.backspace_hold_active, state.backspace_hold_elapsed, state.backspace_repeat_accum = False, 0.0, 0.0

    if is_key_pressed(KEY_DELETE):
        if is_deterministic:
            if _is_optional_deterministic_field(state, cur_key) and (cur_text != "" or cur_pos != 0):
                cur_text, cur_pos = "", 0
                clear_field_selection(state, cur_key)
                touched = edited = True
        else:
            sel = normalize_selection(cur_text, state.modal_selection_anchors.get(cur_key), cur_pos)
            if sel is not None:
                cur_text, cur_pos = delete_selection(cur_text, sel[0], sel[1])
                clear_field_selection(state, cur_key)
                touched = edited = True
            else:
                new_t, new_c = delete_at_cursor(cur_text, cur_pos)
                if new_t != cur_text or new_c != cur_pos:
                    cur_text, cur_pos = new_t, new_c
                    touched = edited = True

    if ctrl_held and is_key_pressed(KEY_V) and not is_deterministic:
        cleaned = _read_sanitized_clipboard(is_multiline)
        if cleaned:
            cur_text, cur_pos = _insert_or_replace(cur_text, cur_pos, state, cur_key, cleaned)
            touched = edited = True

    while True:
        cp = get_char_pressed()
        if cp == 0:
            break
        if ctrl_held or is_deterministic:
            continue
        if cp >= 32 and cp != 127:
            cur_text, cur_pos = _insert_or_replace(cur_text, cur_pos, state, cur_key, chr(cp))
            touched = edited = True

    if touched:
        state.modal_fields[cur_key] = cur_text
        state.modal_cursors[cur_key] = cur_pos
        state.cursor_blink_epoch = time.monotonic()
        if is_multiline:
            sync_desc_scroll(state)
        if edited:
            if is_loop_modal(state.active_overlay):
                if arch_data is not None and _is_optional_deterministic_field(state, cur_key):
                    state.modal_fields.update(adjust_loop_fields_on_change(state.modal_fields, cur_key, arch_data))
                refresh_autocomplete(state, arch_data, auto_open=False)
            else:
                refresh_autocomplete(state, arch_data, auto_open=True)
                refresh_param_validation(state, arch_data)
        elif is_lookup and not nav_popup:
            refresh_autocomplete(state, arch_data, auto_open=False)

    return None


def handle_overlay_wheel(
    mouse: Vector2,
    wheel: float,
    overlay_rects: Dict[str, Rectangle],
    family_names: List[str],
    pair_list: List[str],
    state: OverlayState,
) -> bool:
    """Scroll active submenu list on mousewheel; returns True if consumed."""
    if state.active_overlay == "fonts" and check_collision_point_rec(mouse, overlay_rects["fonts_list"]):
        state.fonts_scroll_y -= wheel * 28.0
        max_scroll = max(0.0, len(family_names) * 24.0 - overlay_rects["fonts_list"].height)
        state.fonts_scroll_y = max(0.0, min(max_scroll, state.fonts_scroll_y))
        return True
    if state.active_overlay == "colors" and check_collision_point_rec(mouse, overlay_rects["colors_list"]):
        state.colors_scroll_y -= wheel * 28.0
        max_c_scroll = max(0.0, len(pair_list) * 32.0 - overlay_rects["colors_list"].height)
        state.colors_scroll_y = max(0.0, min(max_c_scroll, state.colors_scroll_y))
        return True
    return False


def draw_ui_text(active_font: Font, txt: str, x: float, y: float, size: float, col: Color) -> None:
    """Draw screen-space text using `active_font` with emoji/symbol fallback."""
    draw_text_with_fallback(active_font, txt, x, y, size, col)


def draw_overlay_button(
    active_font: Font, mouse: Vector2, rec: Rectangle, label: str, active: bool = False, danger: bool = False
) -> None:
    """Render a rounded toolbar/modal button with hover highlight."""
    bg = Color(142, 52, 52, 255) if danger else (Color(68, 92, 132, 255) if active else Color(42, 48, 62, 255))
    if check_collision_point_rec(mouse, rec):
        bg = Color(172, 66, 66, 255) if danger else Color(80, 108, 154, 255)
    draw_rectangle_rounded(rec, 0.2, 4, bg)
    draw_rectangle_rounded_lines_ex(rec, 0.2, 4, 1.0, Color(92, 104, 128, 255))
    tw = measure_text_width(active_font, label, 12.5)
    draw_ui_text(active_font, label, rec.x + (rec.width - tw) * 0.5, rec.y + 7.0, 12.5, Color(236, 242, 252, 255))


def draw_toolbar(
    active_font: Font,
    sw: float,
    mouse: Vector2,
    rects: Dict[str, Rectangle],
    camera_zoom: float,
    ui_state: Dict[str, Any],
    active_overlay: Optional[str],
    selected_node_id: Optional[str],
    selected_edge_id: Optional[str],
    selected_stage_id: Optional[str],
) -> None:
    """Render the 2-row compact top toolbar and selection status readout."""
    draw_rectangle_rec(rects["toolbar"], Color(24, 27, 36, 250))
    draw_line(0, int(TOOLBAR_HEIGHT), int(sw), int(TOOLBAR_HEIGHT), Color(60, 68, 86, 255))
    draw_ui_text(active_font, "Call_Of_Gody Arch", 12.0, 12.0, 15.0, Color(240, 244, 252, 255))

    draw_overlay_button(active_font, mouse, rects["minus"], "-")
    draw_ui_text(active_font, f"{int(round(camera_zoom * 100))}%", 206.0, 13.0, 13.5, Color(210, 220, 238, 255))
    draw_overlay_button(active_font, mouse, rects["plus"], "+")
    draw_overlay_button(active_font, mouse, rects["fit"], "Fit (R)")
    hl_mode = str(ui_state.get("highlight_mode", "keep"))
    draw_overlay_button(active_font, mouse, rects["hl"], f"Highlight: {hl_mode.upper()} (H)", hl_mode == "keep")
    draw_overlay_button(active_font, mouse, rects["legend"], "Legend (L)", bool(ui_state.get("legend_visible", True)))
    draw_overlay_button(active_font, mouse, rects["fonts"], "Fonts", active_overlay == "fonts")
    draw_overlay_button(active_font, mouse, rects["colors"], "Colors", active_overlay == "colors")
    draw_overlay_button(active_font, mouse, rects["save"], "Save")

    draw_overlay_button(active_font, mouse, rects["add_stage"], "+ Stage")
    draw_overlay_button(active_font, mouse, rects["ren_stage"], "Rename", bool(selected_stage_id))
    draw_overlay_button(active_font, mouse, rects["del_stage"], "Del Stage", False, danger=bool(selected_stage_id))
    draw_overlay_button(active_font, mouse, rects["add_node"], "+ Node", active_overlay == "add_node")
    draw_overlay_button(active_font, mouse, rects["add_loop"], "+ Loop", active_overlay == "add_loop")
    draw_overlay_button(
        active_font,
        mouse,
        rects["edit_node"],
        "Edit Node",
        active_overlay in ("edit_node", "edit_loop") or bool(selected_node_id),
    )
    draw_overlay_button(active_font, mouse, rects["del_node"], "Del Node", False, danger=bool(selected_node_id))
    draw_overlay_button(active_font, mouse, rects["del_edge"], "Del Edge", False, danger=bool(selected_edge_id))

    sel_status = ""
    if selected_node_id:
        sel_status = f"Node: {selected_node_id}"
    elif selected_edge_id:
        sel_status = f"Edge: {selected_edge_id}"
    elif selected_stage_id:
        sel_status = f"Stage: {selected_stage_id} (drag title; Shift=frame only)"
    if sel_status:
        draw_ui_text(active_font, sel_status[:72], 640.0, 45.0, 12.0, Color(185, 200, 225, 230))


def draw_hover_link_tooltip(
    active_font: Font, mouse: Vector2, hover_link_target: Optional[Tuple[Any, ...]]
) -> None:
    """Render red `'invalid connection'` cursor tooltip when hovering an invalid port."""
    if hover_link_target is not None and not hover_link_target[5]:
        tip_txt = "invalid connection"
        tip_w = measure_text_width(active_font, tip_txt, 13.0) + 16.0
        tip_rec = Rectangle(mouse.x + 14.0, mouse.y - 26.0, tip_w, 24.0)
        draw_rectangle_rounded(tip_rec, 0.25, 4, Color(180, 32, 32, 245))
        draw_rectangle_rounded_lines_ex(tip_rec, 0.25, 4, 1.0, Color(255, 140, 140, 255))
        draw_ui_text(active_font, tip_txt, tip_rec.x + 8.0, tip_rec.y + 5.0, 13.0, Color(255, 245, 245, 255))


def draw_node_description_tooltip(
    active_font: Font, mouse: Vector2, hovered_node: Optional[Dict[str, Any]], sw: float = 1280.0, sh: float = 840.0
) -> None:
    """Render full wrapped `description` tooltip when hovering a node with non-empty description."""
    if hovered_node is None:
        return
    desc = str(hovered_node.get("description") or "").strip()
    if not desc:
        return
    font_sz, line_h = 12.5, 16.0
    lines = _wrap_modal_lines(desc, 340.0, font_sz, active_font)
    if not lines:
        return
    tip_w = max(160.0, min(364.0, max(measure_text_width(active_font, ln, font_sz) for ln in lines) + 20.0))
    tip_h = len(lines) * line_h + 14.0
    tx = min(max(8.0, mouse.x + 16.0), max(8.0, float(sw) - tip_w - 8.0))
    ty = min(max(TOOLBAR_HEIGHT + 4.0, mouse.y + 18.0), max(TOOLBAR_HEIGHT + 4.0, float(sh) - tip_h - 8.0))
    tip_rec = Rectangle(tx, ty, tip_w, tip_h)
    draw_rectangle_rounded(tip_rec, 0.08, 6, Color(22, 26, 36, 245))
    draw_rectangle_rounded_lines_ex(tip_rec, 0.08, 6, 1.2, Color(96, 114, 148, 255))
    for i, ln in enumerate(lines):
        draw_ui_text(active_font, ln, tx + 10.0, ty + 7.0 + i * line_h, font_sz, Color(230, 238, 250, 255))


def draw_warning_banner(active_font: Font, warn_rec: Rectangle, warning_msg: str) -> None:
    """Render the timed/dismissible red warning banner below the toolbar."""
    if not warning_msg:
        return
    draw_rectangle_rounded(warn_rec, 0.15, 6, Color(150, 28, 28, 245))
    draw_rectangle_rounded_lines_ex(warn_rec, 0.15, 6, 1.4, Color(255, 110, 110, 255))
    draw_ui_text(active_font, warning_msg[:88], warn_rec.x + 12.0, warn_rec.y + 8.0, 13.5, Color(255, 245, 245, 255))


def draw_legend_panel(active_font: Font, sw: float, ui_state: Dict[str, Any]) -> None:
    """Render the toggleable File Pairs & Types color legend panel."""
    if not ui_state.get("legend_visible", True):
        return
    color_codes = ui_state.get("color_codes", {})
    pair_colors = color_codes.get("file_pairs", {})
    types_map = color_codes.get("types", {})
    leg_w = 230.0
    leg_h = 34.0 + (len(pair_colors) + len(types_map)) * 20.0 + 26.0
    leg_x = sw - leg_w - 14.0
    leg_y = TOOLBAR_HEIGHT + 14.0
    leg_rec = Rectangle(leg_x, leg_y, leg_w, leg_h)
    draw_rectangle_rounded(leg_rec, 0.04, 6, Color(24, 28, 38, 232))
    draw_rectangle_rounded_lines_ex(leg_rec, 0.04, 6, 1.0, Color(72, 82, 102, 255))
    cy = leg_y + 10.0
    draw_ui_text(active_font, "File Pairs", leg_x + 12.0, cy, 13.0, Color(240, 244, 252, 255))
    cy += 20.0
    for pk, phex in pair_colors.items():
        draw_rectangle(int(leg_x + 14), int(cy + 2), 12, 12, hex_to_color(phex))
        draw_ui_text(active_font, pk, leg_x + 34.0, cy, 12.0, Color(215, 222, 235, 245))
        cy += 20.0
    cy += 6.0
    draw_ui_text(active_font, "Types & Containers", leg_x + 12.0, cy, 13.0, Color(240, 244, 252, 255))
    cy += 20.0
    for tk, thex in types_map.items():
        draw_rectangle(int(leg_x + 14), int(cy + 2), 12, 12, hex_to_color(thex))
        draw_ui_text(active_font, tk, leg_x + 34.0, cy, 12.0, Color(215, 222, 235, 245))
        cy += 20.0


def draw_fonts_submenu(
    active_font: Font,
    mouse: Vector2,
    panel_rec: Rectangle,
    list_rec: Rectangle,
    cur_font: Dict[str, Any],
    family_names: List[str],
    grouped_fonts: Dict[str, List[Dict[str, str]]],
    fonts_scroll_y: float,
) -> None:
    """Render the scrollable Fonts submenu with wrapped style chips and size presets."""
    draw_rectangle_rounded(panel_rec, 0.03, 6, Color(26, 30, 42, 248))
    draw_rectangle_rounded_lines_ex(panel_rec, 0.03, 6, 1.2, Color(96, 112, 140, 255))
    draw_ui_text(
        active_font,
        f"Font: {cur_font['family']} ({cur_font['style']}, {cur_font['size']}px)",
        panel_rec.x + 12.0,
        panel_rec.y + 10.0,
        13.0,
        Color(240, 244, 252, 255),
    )
    draw_ui_text(
        active_font,
        f"Discovered Families ({len(family_names)}) - Scroll:",
        panel_rec.x + 12.0,
        panel_rec.y + 30.0,
        12.0,
        Color(175, 186, 206, 255),
    )

    draw_rectangle_rec(list_rec, Color(18, 21, 29, 255))
    begin_scissor_mode(int(list_rec.x), int(list_rec.y), int(list_rec.width), int(list_rec.height))
    for idx, fam in enumerate(family_names):
        iy = list_rec.y + idx * 24.0 - fonts_scroll_y
        if iy + 24.0 < list_rec.y or iy > list_rec.y + list_rec.height:
            continue
        if fam == cur_font["family"]:
            draw_rectangle(int(list_rec.x + 2), int(iy + 1), int(list_rec.width - 4), 22, Color(64, 90, 134, 230))
        draw_ui_text(active_font, fam[:34], list_rec.x + 8.0, iy + 4.0, 13.0, Color(230, 236, 248, 255))
    end_scissor_mode()

    styles = grouped_fonts.get(cur_font["family"], [])
    sx, sy = panel_rec.x + 10.0, panel_rec.y + 256.0
    for idx, st in enumerate(styles):
        if idx > 0 and idx % 4 == 0:
            sx = panel_rec.x + 10.0
            sy += 26.0
        if sy > panel_rec.y + 322.0:
            break
        draw_overlay_button(
            active_font, mouse, Rectangle(sx, sy, 82.0, 22.0), st["style"][:10], st["style"] == cur_font["style"]
        )
        sx += 88.0

    draw_overlay_button(active_font, mouse, Rectangle(panel_rec.x + 10.0, panel_rec.y + 344.0, 30.0, 24.0), "-")
    draw_ui_text(active_font, f"{cur_font['size']}px", panel_rec.x + 44.0, panel_rec.y + 348.0, 13.0, Color(235, 240, 250, 255))
    draw_overlay_button(active_font, mouse, Rectangle(panel_rec.x + 76.0, panel_rec.y + 344.0, 30.0, 24.0), "+")
    px, py = panel_rec.x + 10.0, panel_rec.y + 376.0
    for preset in FONT_SIZE_PRESETS:
        draw_overlay_button(active_font, mouse, Rectangle(px, py, 42.0, 24.0), str(preset), int(cur_font["size"]) == preset)
        px += 48.0


def draw_colors_submenu(
    active_font: Font,
    panel_rec: Rectangle,
    list_rec: Rectangle,
    arch_data: Dict[str, Any],
    colors_scroll_y: float,
) -> None:
    """Render the scrollable File-Pair color picker submenu."""
    pair_colors = arch_data.get("ui_state", {}).get("color_codes", {}).get("file_pairs", {})
    pair_list = sorted(set(arch_data.get("file_pairs", {}).keys()) | set(pair_colors.keys()))
    draw_rectangle_rounded(panel_rec, 0.03, 6, Color(26, 30, 42, 248))
    draw_rectangle_rounded_lines_ex(panel_rec, 0.03, 6, 1.2, Color(96, 112, 140, 255))
    draw_ui_text(
        active_font,
        "File Pair Node Colors (consistent across pair)",
        panel_rec.x + 12.0,
        panel_rec.y + 12.0,
        13.0,
        Color(240, 244, 252, 255),
    )
    draw_rectangle_rec(list_rec, Color(18, 21, 29, 255))
    begin_scissor_mode(int(list_rec.x), int(list_rec.y), int(list_rec.width), int(list_rec.height))
    for idx, pname in enumerate(pair_list):
        iy = list_rec.y + idx * 32.0 - colors_scroll_y
        if iy + 28.0 < list_rec.y or iy > list_rec.y + list_rec.height:
            continue
        cur_hex = pair_colors.get(pname, "#457B9D")
        draw_rectangle(int(list_rec.x + 8), int(iy + 6), 16, 16, hex_to_color(cur_hex))
        draw_ui_text(active_font, pname[:16], list_rec.x + 30.0, iy + 7.0, 12.5, Color(230, 236, 248, 255))
        sx = list_rec.x + 146.0
        for sw_hex in FILE_PAIR_PALETTE:
            draw_rectangle(int(sx), int(iy + 5), 16, 16, hex_to_color(sw_hex))
            if sw_hex.upper() == cur_hex.upper():
                draw_rectangle_lines(int(sx - 1), int(iy + 4), 18, 18, Color(255, 255, 255, 255))
            sx += 19.0
    end_scissor_mode()


def draw_text_modal(
    active_font: Font,
    mouse: Vector2,
    modal_rec: Rectangle,
    active_overlay: Optional[str],
    modal_fields: Dict[str, str],
    modal_field_order: List[str],
    modal_active_idx: int,
    modal_error: str,
    arch_data: Optional[Dict[str, Any]] = None,
    overlay_state: Optional[OverlayState] = None,
    cursor_visible: Optional[bool] = None,
) -> None:
    """Render `+ Node`, `+ Loop`, `Edit Node`, `Edit Loop`, or `Rename Stage` modal."""
    if not is_text_modal_open(active_overlay):
        return
    draw_rectangle_rounded(modal_rec, 0.03, 6, Color(26, 30, 42, 252))
    draw_rectangle_rounded_lines_ex(modal_rec, 0.03, 6, 1.5, Color(110, 132, 172, 255))
    titles = {
        "add_node": "Add Node (manual: true)", "add_loop": "Add Loop Node (manual: true)",
        "edit_node": "Edit Node", "edit_loop": "Edit Loop Node", "rename_stage": "Rename Stage",
    }
    draw_ui_text(active_font, titles.get(active_overlay or "", "Edit"), modal_rec.x + 16.0, modal_rec.y + 12.0, 15.0, Color(245, 248, 255, 255))

    fy = modal_rec.y + 42.0
    if active_overlay in ("add_node", "edit_node"):
        kx = modal_rec.x + 16.0
        for idx, kopt in enumerate(MODAL_KIND_OPTIONS):
            draw_overlay_button(active_font, mouse, Rectangle(kx + (idx % 4) * 106.0, fy + (idx // 4) * 26.0, 100.0, 22.0), kopt, modal_fields.get("kind") == kopt)
    elif is_loop_modal(active_overlay):
        lx = modal_rec.x + 16.0
        for idx, lopt in enumerate(MODAL_LOOP_OPTIONS):
            draw_overlay_button(active_font, mouse, Rectangle(lx + idx * 132.0, fy, 124.0, 24.0), lopt, modal_fields.get("loop_type") == lopt)

    caret_on = bool(cursor_visible) if cursor_visible is not None else is_cursor_blink_visible(overlay_state.cursor_blink_epoch if overlay_state is not None else 0.0)
    param_err = overlay_state.param_validation_error if overlay_state is not None else ""
    if not param_err and arch_data is not None and active_overlay in ("add_node", "edit_node"):
        raw_p = modal_fields.get("parameters", "").strip()
        if raw_p:
            vres = validate_parameters_text(raw_p, arch_data)
            if not vres.get("valid"):
                param_err = str(vres.get("error") or "")

    for fidx, (fkey, frec) in enumerate(compute_modal_field_rects(modal_rec, active_overlay, modal_field_order)):
        draw_ui_text(active_font, f"{fkey}:", modal_rec.x + 16.0, frec.y + 5.0, 13.0, Color(200, 212, 232, 255))
        is_focus = fidx == modal_active_idx
        draw_rectangle_rec(frec, Color(16, 19, 27, 255))
        bcol = (Color(255, 165, 65, 255) if is_focus else Color(220, 120, 50, 255)) if (fkey == "parameters" and param_err) else (Color(120, 175, 255, 255) if is_focus else Color(68, 78, 98, 255))
        draw_rectangle_lines(int(frec.x), int(frec.y), int(frec.width), int(frec.height), bcol)

        val = modal_fields.get(fkey, "")
        cursor_g = get_cursor(overlay_state, fkey) if overlay_state is not None else len(split_graphemes(val))
        sel = get_field_selection(overlay_state, fkey) if overlay_state is not None else None
        if fkey == "description":
            max_vis = max(1, int((frec.height - 8.0) // DESC_LINE_H))
            c_line, c_px, spans = cursor_to_line_col(val, cursor_g, frec.width - 12.0, DESC_FONT_SIZE, active_font)
            cur_scroll = overlay_state.desc_scroll_line if overlay_state is not None else max(0, len(spans) - max_vis)
            scroll_line = compute_multiline_scroll_line(c_line, cur_scroll, max_vis, len(spans))
            if overlay_state is not None:
                overlay_state.desc_scroll_line = scroll_line
            if sel is not None:
                for vis_row, sx, sw in compute_multiline_selection_rects(val, sel[0], sel[1], frec.width - 12.0, scroll_line, max_vis, DESC_FONT_SIZE, active_font):
                    draw_rectangle_rec(Rectangle(frec.x + 6.0 + sx, frec.y + 4.0 + vis_row * DESC_LINE_H, max(4.0, sw), 15.0), _SEL_HIGHLIGHT_COLOR)
            for li, (ln, _sg, _eg) in enumerate(spans[scroll_line : scroll_line + max_vis]):
                if ln:
                    draw_ui_text(active_font, ln, frec.x + 6.0, frec.y + 5.0 + li * DESC_LINE_H, DESC_FONT_SIZE, Color(240, 246, 255, 255))
            if is_focus and caret_on and 0 <= (c_line - scroll_line) < max_vis:
                cx = min(frec.x + frec.width - 5.0, frec.x + 6.0 + c_px)
                draw_rectangle_rec(Rectangle(cx, frec.y + 4.0 + (c_line - scroll_line) * DESC_LINE_H, 2.0, 15.0), Color(235, 245, 255, 255))
        else:
            is_lookup = is_lookup_field(active_overlay, fkey)
            text_max_w = frec.width - 12.0 - (_LOOKUP_BTN_W if is_lookup else 0.0)
            disp, c_px, _vs = compute_single_line_view(val, cursor_g, text_max_w, DESC_FONT_SIZE, active_font)
            if sel is not None:
                span = compute_single_line_selection_span(val, cursor_g, sel[0], sel[1], text_max_w, DESC_FONT_SIZE, active_font)
                if span is not None:
                    draw_rectangle_rec(Rectangle(frec.x + 6.0 + span[0], frec.y + 4.0, max(4.0, span[1]), 16.0), _SEL_HIGHLIGHT_COLOR)
            draw_ui_text(active_font, disp, frec.x + 6.0, frec.y + 4.0, DESC_FONT_SIZE, Color(240, 246, 255, 255))
            if is_focus and caret_on:
                draw_rectangle_rec(Rectangle(min(frec.x + 6.0 + text_max_w, frec.x + 6.0 + c_px), frec.y + 4.0, 2.0, 16.0), Color(235, 245, 255, 255))
            if is_lookup:
                trec = compute_lookup_toggle_rect(frec)
                is_pop = overlay_state is not None and overlay_state.autocomplete_open and overlay_state.autocomplete_field == fkey
                tog_bg = Color(68, 92, 132, 255) if is_pop else (Color(52, 62, 84, 255) if check_collision_point_rec(mouse, trec) else Color(32, 38, 52, 255))
                draw_rectangle_rec(trec, tog_bg)
                draw_rectangle_lines(int(trec.x), int(trec.y), int(trec.width), int(trec.height), Color(74, 86, 110, 255))
                draw_ui_text(active_font, "v", trec.x + 8.0, trec.y + 4.0, 12.5, Color(215, 226, 245, 255))

    if param_err:
        draw_ui_text(active_font, param_err[:72], modal_rec.x + 16.0, modal_rec.y + modal_rec.height - 90.0, 12.0, Color(255, 184, 84, 255))
    if modal_error:
        draw_ui_text(active_font, modal_error[:72], modal_rec.x + 16.0, modal_rec.y + modal_rec.height - 66.0, 12.5, Color(255, 110, 110, 255))

    ok_lbl = "Apply" if active_overlay in ("rename_stage", "edit_node", "edit_loop") else "Create"
    draw_overlay_button(active_font, mouse, Rectangle(modal_rec.x + modal_rec.width - 180.0, modal_rec.y + modal_rec.height - 40.0, 80.0, 28.0), ok_lbl, True)
    draw_overlay_button(active_font, mouse, Rectangle(modal_rec.x + modal_rec.width - 92.0, modal_rec.y + modal_rec.height - 40.0, 76.0, 28.0), "Cancel")

    if overlay_state is not None:
        popup_rec = compute_autocomplete_popup_rect(modal_rec, overlay_state)
        if popup_rec is not None:
            draw_rectangle_rounded(popup_rec, 0.04, 4, Color(22, 26, 38, 252))
            draw_rectangle_rounded_lines_ex(popup_rec, 0.04, 4, 1.2, Color(105, 145, 210, 255))
            offset = clamp_popup_scroll(overlay_state, POPUP_MAX_ROWS)
            for i, sug in enumerate(overlay_state.autocomplete_suggestions[offset : offset + POPUP_MAX_ROWS]):
                r_rec = Rectangle(popup_rec.x + 3.0, popup_rec.y + _POPUP_PAD_Y + i * _POPUP_ROW_H, popup_rec.width - 6.0, _POPUP_ROW_H)
                if (offset + i) == overlay_state.autocomplete_idx or check_collision_point_rec(mouse, r_rec):
                    draw_rectangle_rec(r_rec, Color(58, 86, 134, 240))
                draw_ui_text(active_font, sug[:52], r_rec.x + 6.0, r_rec.y + 4.0, 12.5, Color(235, 242, 255, 255))


__all__ = [
    "MODAL_KIND_OPTIONS",
    "MODAL_LOOP_OPTIONS",
    "FONT_SIZE_PRESETS",
    "OverlayState",
    "make_overlay_state",
    "is_text_modal_open",
    "is_loop_modal",
    "resolve_edit_overlay_kind",
    "set_warning",
    "clear_expired_warning",
    "open_overlay_state",
    "clamp_popup_scroll",
    "scroll_popup_by",
    "compute_toolbar_rects",
    "compute_overlay_rects",
    "compute_modal_field_rects",
    "compute_lookup_toggle_rect",
    "compute_autocomplete_popup_rect",
    "_wrap_modal_lines",
    "hit_test_toolbar",
    "hit_test_fonts_submenu",
    "hit_test_colors_submenu",
    "hit_test_text_modal",
    "is_modal_or_popup_hit",
    "handle_modal_click",
    "handle_modal_drag",
    "handle_modal_keyboard",
    "handle_overlay_wheel",
    "draw_ui_text",
    "draw_overlay_button",
    "draw_toolbar",
    "draw_hover_link_tooltip",
    "draw_node_description_tooltip",
    "draw_warning_banner",
    "draw_legend_panel",
    "draw_fonts_submenu",
    "draw_colors_submenu",
    "draw_text_modal",
]
