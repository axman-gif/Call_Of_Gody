"""Screen-space toolbar, submenus, legend, warning banner, and modal re-exports."""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional, Tuple

from pyray import *

from .constants import FILE_PAIR_PALETTE, TOOLBAR_HEIGHT, hex_to_color
from .font_manager import measure_text_width
from .gui_modals import (
    MODAL_KIND_OPTIONS,
    MODAL_LOOP_OPTIONS,
    OverlayState,
    _wrap_modal_lines,
    compute_modal_field_rects,
    draw_node_description_tooltip,
    draw_overlay_button,
    draw_text_modal,
    draw_ui_text,
    handle_modal_keyboard,
    hit_test_text_modal,
    is_text_modal_open,
    make_overlay_state,
    open_overlay_state,
)

FONT_SIZE_PRESETS = (10, 12, 14, 16, 18, 20, 24)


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
    elif active_overlay == "edit_node":
        mw, mh = 540.0, 230.0
    elif has_desc or active_overlay in ("add_node", "add_loop", None):
        mw, mh = 540.0, 440.0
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
        "Edit Desc",
        active_overlay == "edit_node" or bool(selected_node_id),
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


__all__ = [
    "MODAL_KIND_OPTIONS",
    "MODAL_LOOP_OPTIONS",
    "FONT_SIZE_PRESETS",
    "OverlayState",
    "make_overlay_state",
    "is_text_modal_open",
    "set_warning",
    "clear_expired_warning",
    "open_overlay_state",
    "compute_toolbar_rects",
    "compute_overlay_rects",
    "compute_modal_field_rects",
    "_wrap_modal_lines",
    "hit_test_toolbar",
    "hit_test_fonts_submenu",
    "hit_test_colors_submenu",
    "hit_test_text_modal",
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
