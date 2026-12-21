"""Modal dialogs, overlay state, shared UI button/text helpers, and node description tooltips."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple, Union

from pyray import *

from .constants import TOOLBAR_HEIGHT
from .font_manager import (
    draw_text_with_fallback,
    measure_text_width,
    pop_last_grapheme,
    split_graphemes,
)

MODAL_KIND_OPTIONS = ["function", "method", "class", "struct", "global", "container", "enum", "loop"]
MODAL_LOOP_OPTIONS = ["for_each", "for_index", "while"]


@dataclass
class OverlayState:
    """Mutable screen-space overlay, submenu scroll, warning, and modal state."""

    active_overlay: Optional[str] = None
    fonts_scroll_y: float = 0.0
    colors_scroll_y: float = 0.0
    warning_msg: str = ""
    warning_deadline: float = 0.0
    modal_fields: Dict[str, str] = field(default_factory=dict)
    modal_field_order: List[str] = field(default_factory=list)
    modal_active_idx: int = 0
    modal_error: str = ""


def make_overlay_state() -> OverlayState:
    """Construct a fresh `OverlayState` instance."""
    return OverlayState()


def is_text_modal_open(active_overlay: Optional[str]) -> bool:
    """Return True when a keyboard-capturing text modal is open."""
    return active_overlay in ("add_node", "add_loop", "edit_node", "rename_stage")


def open_overlay_state(
    state: OverlayState,
    kind: Optional[str],
    arch_data: Dict[str, Any],
    selected_node_id: Optional[str] = None,
    selected_stage_id: Optional[str] = None,
) -> None:
    """Open `kind` mutually exclusively, seeding modal fields when needed."""
    if state.active_overlay == kind and kind in ("fonts", "colors"):
        state.active_overlay = None
        return
    state.active_overlay = kind
    state.modal_error = ""
    state.modal_active_idx = 0
    if kind == "add_node":
        default_pair = "entities"
        if selected_node_id:
            sn = next((n for n in arch_data.get("nodes", []) if n.get("id") == selected_node_id), None)
            if sn:
                default_pair = sn.get("file_pair", default_pair)
        state.modal_fields = {
            "file_pair": default_pair,
            "kind": "function",
            "name": "new_symbol",
            "parent": "",
            "return_type": "void",
            "parameters": "",
            "description": "",
        }
        state.modal_field_order = ["file_pair", "name", "parent", "return_type", "parameters", "description"]
    elif kind == "add_loop":
        default_pair = "arena"
        if selected_node_id:
            sn = next((n for n in arch_data.get("nodes", []) if n.get("id") == selected_node_id), None)
            if sn:
                default_pair = sn.get("file_pair", default_pair)
        state.modal_fields = {
            "file_pair": default_pair,
            "loop_type": "for_each",
            "name": "new_loop",
            "collection": "enemies",
            "iterator_var": "z",
            "condition": "",
            "description": "",
        }
        state.modal_field_order = ["file_pair", "name", "collection", "iterator_var", "condition", "description"]
    elif kind == "edit_node":
        cur_node = next((n for n in arch_data.get("nodes", []) if n.get("id") == selected_node_id), None)
        state.modal_fields = {"description": str(cur_node.get("description") or "") if cur_node else ""}
        state.modal_field_order = ["description"]
    elif kind == "rename_stage":
        cur_st = next((s for s in arch_data.get("stages", []) if s.get("id") == selected_stage_id), None)
        state.modal_fields = {"name": cur_st.get("name", "") if cur_st else ""}
        state.modal_field_order = ["name"]
    else:
        state.modal_fields = {}
        state.modal_field_order = []


def draw_ui_text(active_font: Font, txt: str, x: float, y: float, size: float, col: Color) -> None:
    """Draw screen-space text using `active_font` with emoji/symbol fallback."""
    draw_text_with_fallback(active_font, txt, x, y, size, col)


def draw_overlay_button(
    active_font: Font,
    mouse: Vector2,
    rec: Rectangle,
    label: str,
    active: bool = False,
    danger: bool = False,
) -> None:
    """Render a rounded toolbar/modal button with hover highlight."""
    if danger:
        bg = Color(142, 52, 52, 255)
    elif active:
        bg = Color(68, 92, 132, 255)
    else:
        bg = Color(42, 48, 62, 255)
    if check_collision_point_rec(mouse, rec):
        bg = Color(172, 66, 66, 255) if danger else Color(80, 108, 154, 255)
    draw_rectangle_rounded(rec, 0.2, 4, bg)
    draw_rectangle_rounded_lines_ex(rec, 0.2, 4, 1.0, Color(92, 104, 128, 255))
    tw = measure_text_width(active_font, label, 12.5)
    draw_ui_text(active_font, label, rec.x + (rec.width - tw) * 0.5, rec.y + 7.0, 12.5, Color(236, 242, 252, 255))


def _wrap_modal_lines(
    text: str,
    max_width: float,
    font_size: float,
    active_font: Optional[Font] = None,
) -> List[str]:
    """Word-wrap `text` into display lines fitting `max_width` without truncation."""
    raw = str(text or "")
    if not raw:
        return []
    limit = max(24.0, float(max_width))
    lines: List[str] = []
    for para in raw.split("\n"):
        if not para:
            lines.append("")
            continue
        words = para.split(" ")
        cur = ""
        for word in words:
            cand = f"{cur} {word}" if cur else word
            if measure_text_width(active_font, cand, font_size) <= limit:
                cur = cand
                continue
            if cur:
                lines.append(cur)
                cur = ""
            if measure_text_width(active_font, word, font_size) <= limit:
                cur = word
            else:
                chunk = ""
                for ch in split_graphemes(word):
                    if chunk and measure_text_width(active_font, chunk + ch, font_size) > limit:
                        lines.append(chunk)
                        chunk = ch
                    else:
                        chunk += ch
                cur = chunk
        lines.append(cur)
    return lines


def compute_modal_field_rects(
    modal_rec: Rectangle,
    active_overlay_or_order: Optional[Union[str, List[str]]],
    modal_field_order: Optional[List[str]] = None,
) -> List[Tuple[str, Rectangle]]:
    """Compute `(field_key, rect)` pairs shared by `draw_text_modal` and `hit_test_text_modal`."""
    if modal_field_order is None and isinstance(active_overlay_or_order, list):
        active_overlay: Optional[str] = None
        field_order = active_overlay_or_order
    else:
        active_overlay = active_overlay_or_order if isinstance(active_overlay_or_order, str) else None
        field_order = modal_field_order or []

    fy = modal_rec.y + 42.0
    if active_overlay == "add_node":
        fy += 58.0
    elif active_overlay == "add_loop":
        fy += 32.0

    field_x = modal_rec.x + 130.0
    field_w = max(180.0, modal_rec.width - 150.0)
    out: List[Tuple[str, Rectangle]] = []
    for fkey in field_order:
        if fkey == "description":
            h = 76.0
            out.append((fkey, Rectangle(field_x, fy, field_w, h)))
            fy += h + 8.0
        else:
            h = 24.0
            out.append((fkey, Rectangle(field_x, fy, field_w, h)))
            fy += 32.0
    return out


def hit_test_text_modal(
    mouse: Vector2,
    modal_rec: Rectangle,
    active_overlay: Optional[str],
    modal_field_order: List[str],
) -> Tuple[Optional[str], Optional[int], Optional[Tuple[str, str]]]:
    """Hit-test modal chips, text fields, and Submit/Cancel buttons."""
    fy = modal_rec.y + 42.0
    field_update: Optional[Tuple[str, str]] = None
    if active_overlay == "add_node":
        kx = modal_rec.x + 16.0
        for idx, kopt in enumerate(MODAL_KIND_OPTIONS):
            krec = Rectangle(kx + (idx % 4) * 106.0, fy + (idx // 4) * 26.0, 100.0, 22.0)
            if check_collision_point_rec(mouse, krec):
                field_update = ("kind", kopt)
                break
    elif active_overlay == "add_loop":
        lx = modal_rec.x + 16.0
        for idx, lopt in enumerate(MODAL_LOOP_OPTIONS):
            if check_collision_point_rec(mouse, Rectangle(lx + idx * 140.0, fy, 132.0, 24.0)):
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


def handle_modal_keyboard(state: OverlayState) -> Optional[str]:
    """Process keyboard input for an open text modal; returns `'submit'`, `'cancel'`, or None."""
    if is_key_pressed(KEY_ESCAPE):
        state.active_overlay = None
        return "cancel"
    if is_key_pressed(KEY_TAB) and state.modal_field_order:
        state.modal_active_idx = (state.modal_active_idx + 1) % len(state.modal_field_order)
        return None
    if is_key_pressed(KEY_ENTER) or is_key_pressed(KEY_KP_ENTER):
        cur_key = state.modal_field_order[state.modal_active_idx] if state.modal_field_order else ""
        shift_held = is_key_down(KEY_LEFT_SHIFT) or is_key_down(KEY_RIGHT_SHIFT)
        if cur_key == "description" and shift_held:
            state.modal_fields[cur_key] = state.modal_fields.get(cur_key, "") + "\n"
            return None
        return "submit"
    if state.modal_field_order:
        cur_key = state.modal_field_order[state.modal_active_idx]
        if is_key_pressed(KEY_BACKSPACE):
            state.modal_fields[cur_key] = pop_last_grapheme(state.modal_fields.get(cur_key, ""))
        ctrl_held = is_key_down(KEY_LEFT_CONTROL) or is_key_down(KEY_RIGHT_CONTROL)
        if ctrl_held and is_key_pressed(KEY_V):
            raw_clip: Any = ""
            try:
                raw_clip = get_clipboard_text()
            except Exception:
                raw_clip = ""
            if isinstance(raw_clip, bytes):
                raw_clip = raw_clip.decode("utf-8", errors="ignore")
            clip = str(raw_clip or "").replace("\r\n", "\n").replace("\r", "\n")
            cleaned = "".join(
                ch for ch in clip
                if ch == "\n" or (ord(ch) >= 32 and ord(ch) != 127)
            )
            if cur_key != "description":
                cleaned = cleaned.replace("\n", " ")
            if cleaned:
                state.modal_fields[cur_key] = state.modal_fields.get(cur_key, "") + cleaned
        while True:
            cp = get_char_pressed()
            if cp == 0:
                break
            if cp >= 32 and cp != 127:
                state.modal_fields[cur_key] = state.modal_fields.get(cur_key, "") + chr(cp)
    return None


def draw_node_description_tooltip(
    active_font: Font,
    mouse: Vector2,
    hovered_node: Optional[Dict[str, Any]],
    sw: float = 1280.0,
    sh: float = 840.0,
) -> None:
    """Render full wrapped `description` tooltip when hovering a node with non-empty description."""
    if hovered_node is None:
        return
    desc = str(hovered_node.get("description") or "").strip()
    if not desc:
        return
    font_sz = 12.5
    line_h = 16.0
    lines = _wrap_modal_lines(desc, 340.0, font_sz, active_font)
    if not lines:
        return
    widest = max(measure_text_width(active_font, ln, font_sz) for ln in lines)
    tip_w = max(160.0, min(364.0, widest + 20.0))
    tip_h = len(lines) * line_h + 14.0
    tx = min(max(8.0, mouse.x + 16.0), max(8.0, float(sw) - tip_w - 8.0))
    ty = min(max(TOOLBAR_HEIGHT + 4.0, mouse.y + 18.0), max(TOOLBAR_HEIGHT + 4.0, float(sh) - tip_h - 8.0))
    tip_rec = Rectangle(tx, ty, tip_w, tip_h)
    draw_rectangle_rounded(tip_rec, 0.08, 6, Color(22, 26, 36, 245))
    draw_rectangle_rounded_lines_ex(tip_rec, 0.08, 6, 1.2, Color(96, 114, 148, 255))
    for i, ln in enumerate(lines):
        draw_ui_text(active_font, ln, tx + 10.0, ty + 7.0 + i * line_h, font_sz, Color(230, 238, 250, 255))


def draw_text_modal(
    active_font: Font,
    mouse: Vector2,
    modal_rec: Rectangle,
    active_overlay: Optional[str],
    modal_fields: Dict[str, str],
    modal_field_order: List[str],
    modal_active_idx: int,
    modal_error: str,
) -> None:
    """Render `+ Node`, `+ Loop`, `Edit Desc`, or `Rename Stage` modal dialog."""
    if not is_text_modal_open(active_overlay):
        return
    draw_rectangle_rounded(modal_rec, 0.03, 6, Color(26, 30, 42, 252))
    draw_rectangle_rounded_lines_ex(modal_rec, 0.03, 6, 1.5, Color(110, 132, 172, 255))
    titles = {
        "add_node": "Add Node (manual: true)",
        "add_loop": "Add Loop Node (manual: true)",
        "edit_node": "Edit Node Description",
        "rename_stage": "Rename Stage",
    }
    m_title = titles.get(active_overlay or "", "Edit")
    draw_ui_text(active_font, m_title, modal_rec.x + 16.0, modal_rec.y + 12.0, 15.0, Color(245, 248, 255, 255))

    fy = modal_rec.y + 42.0
    if active_overlay == "add_node":
        kx = modal_rec.x + 16.0
        for idx, kopt in enumerate(MODAL_KIND_OPTIONS):
            krec = Rectangle(kx + (idx % 4) * 106.0, fy + (idx // 4) * 26.0, 100.0, 22.0)
            draw_overlay_button(active_font, mouse, krec, kopt, modal_fields.get("kind") == kopt)
    elif active_overlay == "add_loop":
        lx = modal_rec.x + 16.0
        for idx, lopt in enumerate(MODAL_LOOP_OPTIONS):
            lrec = Rectangle(lx + idx * 140.0, fy, 132.0, 24.0)
            draw_overlay_button(active_font, mouse, lrec, lopt, modal_fields.get("loop_type") == lopt)

    for fidx, (fkey, frec) in enumerate(compute_modal_field_rects(modal_rec, active_overlay, modal_field_order)):
        draw_ui_text(active_font, f"{fkey}:", modal_rec.x + 16.0, frec.y + 5.0, 13.0, Color(200, 212, 232, 255))
        is_focus = fidx == modal_active_idx
        draw_rectangle_rec(frec, Color(16, 19, 27, 255))
        draw_rectangle_lines(
            int(frec.x),
            int(frec.y),
            int(frec.width),
            int(frec.height),
            Color(120, 175, 255, 255) if is_focus else Color(68, 78, 98, 255),
        )
        val = modal_fields.get(fkey, "")
        if fkey == "description":
            wrapped = _wrap_modal_lines(val, frec.width - 12.0, 13.0, active_font)
            max_vis = max(1, int((frec.height - 8.0) // 16.0))
            vis_lines = wrapped[-max_vis:] if len(wrapped) > max_vis else wrapped
            for li, ln in enumerate(vis_lines):
                draw_ui_text(active_font, ln, frec.x + 6.0, frec.y + 5.0 + li * 16.0, 13.0, Color(240, 246, 255, 255))
        else:
            clusters = split_graphemes(val)
            disp = val
            while len(clusters) > 1 and measure_text_width(active_font, disp, 13.0) > frec.width - 12.0:
                clusters.pop(0)
                disp = "".join(clusters)
            draw_ui_text(active_font, disp, frec.x + 6.0, frec.y + 4.0, 13.0, Color(240, 246, 255, 255))

    if modal_error:
        draw_ui_text(active_font, modal_error[:64], modal_rec.x + 16.0, modal_rec.y + modal_rec.height - 66.0, 12.5, Color(255, 110, 110, 255))

    btn_ok = Rectangle(modal_rec.x + modal_rec.width - 180.0, modal_rec.y + modal_rec.height - 40.0, 80.0, 28.0)
    btn_cancel = Rectangle(modal_rec.x + modal_rec.width - 92.0, modal_rec.y + modal_rec.height - 40.0, 76.0, 28.0)
    ok_lbl = "Apply" if active_overlay in ("rename_stage", "edit_node") else "Create"
    draw_overlay_button(active_font, mouse, btn_ok, ok_lbl, True)
    draw_overlay_button(active_font, mouse, btn_cancel, "Cancel")


__all__ = [
    "MODAL_KIND_OPTIONS",
    "MODAL_LOOP_OPTIONS",
    "OverlayState",
    "make_overlay_state",
    "is_text_modal_open",
    "open_overlay_state",
    "draw_ui_text",
    "draw_overlay_button",
    "_wrap_modal_lines",
    "compute_modal_field_rects",
    "hit_test_text_modal",
    "handle_modal_keyboard",
    "draw_node_description_tooltip",
    "draw_text_modal",
]
