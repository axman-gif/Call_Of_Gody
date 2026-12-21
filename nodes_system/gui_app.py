"""Main interactive Raylib GUI application loop for `nodes_system`."""

from __future__ import annotations

import math
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from pyray import (
    Camera2D, Color, FLAG_MSAA_4X_HINT, FLAG_WINDOW_RESIZABLE,
    KEY_BACKSPACE, KEY_DELETE, KEY_E, KEY_EQUAL, KEY_ESCAPE, KEY_H, KEY_KP_ADD,
    KEY_KP_SUBTRACT, KEY_L, KEY_LEFT_CONTROL, KEY_LEFT_SHIFT, KEY_MINUS, KEY_R,
    KEY_RIGHT_CONTROL, KEY_RIGHT_SHIFT, KEY_Y, KEY_Z, MOUSE_BUTTON_LEFT,
    Rectangle, Vector2,
    begin_drawing, begin_mode_2d, check_collision_point_rec,
    clear_background, close_window, end_drawing, end_mode_2d,
    get_mouse_position, get_mouse_wheel_move, get_screen_height,
    get_screen_to_world_2d, get_screen_width, init_window, is_key_down,
    is_key_pressed, is_mouse_button_down, is_mouse_button_pressed,
    is_mouse_button_released, set_config_flags, set_target_fps, unload_font,
    window_should_close,
)

from .constants import (
    DEFAULT_MAP_PATH, PORT_HIT_RADIUS, ROOT_DIR, STAGE_TITLE_HEIGHT,
    TOOLBAR_HEIGHT, load_arch_map, save_arch_map_atomic,
)
from .font_manager import (
    _load_gui_font, discover_system_fonts, draw_text_with_fallback,
    group_fonts_by_family, measure_text_width, unload_fallback_emoji_font,
)
from .gui_canvas import (
    PortCacheEntry, draw_connections, draw_node_cards, draw_stages,
    draw_world_grid,
)
from .gui_hit_test import (
    _find_hover_link_target, _hit_test_edge, _hit_test_port,
    hit_test_node_card,
)
from .gui_overlays import (
    clear_expired_warning, compute_overlay_rects, compute_toolbar_rects,
    draw_colors_submenu, draw_fonts_submenu, draw_hover_link_tooltip,
    draw_legend_panel, draw_node_description_tooltip, draw_text_modal,
    draw_toolbar, draw_warning_banner, handle_modal_keyboard,
    handle_overlay_wheel, hit_test_colors_submenu, hit_test_fonts_submenu,
    hit_test_text_modal, hit_test_toolbar, is_text_modal_open,
    make_overlay_state, open_overlay_state, set_warning,
)
from .layout_stages import (
    add_stage, apply_cursor_anchored_zoom, assign_file_pair_color, clamp_zoom,
    compute_fit_camera, delete_stage, ensure_non_overlapping_layout,
    move_stage, rename_stage, sync_stage_membership,
)
from .node_mutations import (
    _parse_modal_parameters, add_manual_node, apply_selection_highlight,
    create_manual_connection_checked, delete_connection, delete_node,
    toggle_highlight_mode, update_node_description,
)
from .ports_and_validation import (
    compute_node_render_size, find_invalid_connections, rebuild_frame_caches,
)
from .undo_redo import MAX_UNDO_STEPS, UndoRedoManager

__all__ = ["run_gui"]


def run_gui(json_path: Path = DEFAULT_MAP_PATH) -> None:
    """Launch the interactive `Call_Of_Gody` node-graph architecture editor."""
    arch_data = load_arch_map(json_path)
    ui_state = arch_data.setdefault("ui_state", {})
    cam_cfg = ui_state.setdefault("camera", {"x": 0.0, "y": 0.0, "zoom": 1.0})
    font_cfg = ui_state.setdefault(
        "font", {"family": "Default", "style": "Regular", "size": 14, "path": ""}
    )
    ui_state.setdefault("highlight_mode", "keep")
    ui_state.setdefault("legend_visible", True)
    color_codes = ui_state.setdefault("color_codes", {})
    pair_colors = color_codes.setdefault("file_pairs", {})
    arch_data.setdefault("stages", [])

    system_fonts = discover_system_fonts()
    grouped_fonts = group_fonts_by_family(system_fonts)
    family_names = list(grouped_fonts.keys())

    set_config_flags(FLAG_WINDOW_RESIZABLE | FLAG_MSAA_4X_HINT)
    init_window(1280, 840, "Call_Of_Gody Architecture Map (arch.py)")
    set_target_fps(60)

    active_font, is_custom_font, resolved_font_cfg = _load_gui_font(font_cfg, system_fonts)
    ui_state["font"] = resolved_font_cfg

    camera = Camera2D(
        Vector2(0.0, 0.0),
        Vector2(float(cam_cfg.get("x", 0.0)), float(cam_cfg.get("y", 0.0))),
        0.0,
        clamp_zoom(float(cam_cfg.get("zoom", 1.0))),
    )

    selected_node_id: Optional[str] = ui_state.get("selected_node_id")
    selected_edge_id: Optional[str] = None
    selected_stage_id: Optional[str] = None
    apply_selection_highlight(arch_data, selected_node_id, selected_edge_id)

    dragging_node_id: Optional[str] = None
    node_drag_moved = False
    dragging_stage_id: Optional[str] = None
    resizing_stage_id: Optional[str] = None
    stage_drag_moved = False
    last_stage_click_time = 0.0
    last_stage_click_id: Optional[str] = None
    last_node_click_time = 0.0
    last_node_click_id: Optional[str] = None

    panning_canvas = False
    pan_start_mouse = Vector2(0.0, 0.0)
    pan_moved = False
    last_mouse = Vector2(0.0, 0.0)

    linking_from: Optional[Tuple[str, str, str]] = None
    hover_link_target: Optional[Tuple[str, str, str, float, float, bool, str]] = None
    zoom_save_deadline: Optional[float] = None
    overlay_state = make_overlay_state()

    undo_mgr = UndoRedoManager(max_steps=MAX_UNDO_STEPS)
    pre_drag_snapshot: Optional[Dict[str, Any]] = None

    nodes: List[Dict[str, Any]] = []
    conns: List[Dict[str, Any]] = []
    stages: List[Dict[str, Any]] = []
    port_cache: Dict[str, PortCacheEntry] = {}
    nodes_by_id: Dict[str, Dict[str, Any]] = {}
    node_sizes: Dict[str, Tuple[float, float]] = {}
    invalid_edge_map: Dict[str, str] = {}
    invalid_edge_ids: Set[str] = set()

    def measure_fn(text: str, sz: float) -> float:
        return measure_text_width(active_font, text, sz)

    def cap_snap() -> Dict[str, Any]:
        return undo_mgr.capture_snapshot(
            arch_data, selected_node_id, selected_edge_id, selected_stage_id
        )

    def sync_caches() -> None:
        """Rebind list/color references, rebuild port/size caches, and sanitize stale IDs."""
        nonlocal nodes, conns, stages, port_cache, nodes_by_id
        nonlocal color_codes, pair_colors, node_sizes, invalid_edge_map, invalid_edge_ids
        nonlocal selected_node_id, selected_edge_id, selected_stage_id
        nonlocal dragging_node_id, dragging_stage_id, resizing_stage_id
        nonlocal node_drag_moved, stage_drag_moved, last_stage_click_id, last_node_click_id
        nonlocal linking_from, hover_link_target

        nodes = arch_data.setdefault("nodes", [])
        conns = arch_data.setdefault("connections", [])
        stages = arch_data.setdefault("stages", [])
        color_codes = ui_state.setdefault("color_codes", {})
        pair_colors = color_codes.setdefault("file_pairs", {})
        cur_fs = float(ui_state.get("font", {}).get("size", 14))
        port_cache, nodes_by_id = rebuild_frame_caches(
            nodes, conns, font_size=cur_fs, measure_text=measure_fn
        )
        node_sizes = {
            nid: compute_node_render_size(n, conns, font_size=cur_fs, measure_text=measure_fn)
            for nid, n in nodes_by_id.items()
        }
        invalid_edge_map = {
            str(e.get("id")): err
            for e, err in find_invalid_connections(arch_data)
            if e.get("id")
        }
        invalid_edge_ids = set(invalid_edge_map.keys())

        edge_ids = {c.get("id") for c in conns}
        stage_ids = {s.get("id") for s in stages}
        if selected_node_id is not None and selected_node_id not in nodes_by_id:
            selected_node_id = None
        if selected_edge_id is not None and selected_edge_id not in edge_ids:
            selected_edge_id = None
        if selected_stage_id is not None and selected_stage_id not in stage_ids:
            selected_stage_id = None
        if dragging_node_id is not None and dragging_node_id not in nodes_by_id:
            dragging_node_id, node_drag_moved = None, False
        if dragging_stage_id is not None and dragging_stage_id not in stage_ids:
            dragging_stage_id, stage_drag_moved = None, False
        if resizing_stage_id is not None and resizing_stage_id not in stage_ids:
            resizing_stage_id, stage_drag_moved = None, False
        if last_stage_click_id is not None and last_stage_click_id not in stage_ids:
            last_stage_click_id = None
        if last_node_click_id is not None and last_node_click_id not in nodes_by_id:
            last_node_click_id = None
        if linking_from is not None:
            fn_id, fp_id, f_side = linking_from
            entry = port_cache.get(fn_id)
            if entry is None or fp_id not in (entry[1] if f_side == "right" else entry[0]):
                linking_from = None
        if hover_link_target is not None:
            tn_id, tp_id, t_side = hover_link_target[0], hover_link_target[1], hover_link_target[2]
            entry = port_cache.get(tn_id)
            if entry is None or tp_id not in (entry[1] if t_side == "right" else entry[0]):
                hover_link_target = None

    sync_caches()
    if invalid_edge_ids:
        set_warning(overlay_state, f"Found {len(invalid_edge_ids)} invalid connection(s) in arch_map.json")

    def persist_state() -> None:
        ui_state["camera"] = {
            "x": round(float(camera.target.x), 3),
            "y": round(float(camera.target.y), 3),
            "zoom": round(float(camera.zoom), 4),
        }
        ui_state["selected_node_id"] = selected_node_id
        save_arch_map_atomic(arch_data, json_path)

    def switch_font(new_cfg: Dict[str, Any]) -> None:
        nonlocal active_font, is_custom_font
        pre_snap = cap_snap()
        new_f, new_custom, final_cfg = _load_gui_font(new_cfg, system_fonts)
        if is_custom_font:
            unload_font(active_font)
        active_font, is_custom_font = new_f, new_custom
        ui_state["font"] = final_cfg
        sync_caches()
        ensure_non_overlapping_layout(arch_data, node_sizes=node_sizes, reattach_orphans=False)
        sync_caches()
        if arch_data.get("nodes") != pre_snap["nodes"] or arch_data.get("stages") != pre_snap["stages"]:
            undo_mgr.push_snapshot(pre_snap)
        persist_state()

    def draw_ui_text(txt: str, x: float, y: float, size: float, col: Color) -> None:
        draw_text_with_fallback(active_font, txt, x, y, size, col)

    def delete_target(kind: str) -> bool:
        nonlocal selected_node_id, selected_edge_id, selected_stage_id
        pre_snap = cap_snap()
        if kind == "edge" and selected_edge_id and delete_connection(arch_data, selected_edge_id):
            selected_edge_id = None
        elif kind == "node" and selected_node_id and delete_node(arch_data, selected_node_id, ROOT_DIR):
            selected_node_id = None
        elif kind == "stage" and selected_stage_id and delete_stage(arch_data, selected_stage_id):
            selected_stage_id = None
        else:
            return False
        undo_mgr.push_snapshot(pre_snap)
        apply_selection_highlight(arch_data, selected_node_id, selected_edge_id)
        sync_caches()
        persist_state()
        return True

    def apply_restored_snapshot(restored: Optional[Tuple[Optional[str], Optional[str], Optional[str]]]) -> None:
        nonlocal selected_node_id, selected_edge_id, selected_stage_id
        nonlocal dragging_node_id, dragging_stage_id, resizing_stage_id
        nonlocal node_drag_moved, stage_drag_moved, linking_from, hover_link_target, pre_drag_snapshot
        if restored is None:
            return
        selected_node_id, selected_edge_id, selected_stage_id = restored
        dragging_node_id = dragging_stage_id = resizing_stage_id = None
        node_drag_moved = stage_drag_moved = False
        linking_from = hover_link_target = None
        pre_drag_snapshot = None
        apply_selection_highlight(arch_data, selected_node_id, selected_edge_id)
        sync_caches()
        persist_state()

    def submit_active_modal() -> None:
        nonlocal selected_node_id, selected_edge_id, selected_stage_id
        sw_cur, sh_cur = float(get_screen_width()), float(get_screen_height())
        center_w = get_screen_to_world_2d(
            Vector2(sw_cur * 0.5 - 140.0, TOOLBAR_HEIGHT + (sh_cur - TOOLBAR_HEIGHT) * 0.5 - 70.0),
            camera,
        )
        kind_open = overlay_state.active_overlay
        fields = overlay_state.modal_fields
        if kind_open in ("add_node", "add_loop"):
            if kind_open == "add_node":
                nkind = fields.get("kind", "function")
                params = _parse_modal_parameters(fields.get("parameters", ""))
                linfo = (
                    {"loop_type": "for_each", "collection": "items", "iterator_var": "item", "condition": None}
                    if nkind == "loop" else None
                )
                parent_arg, ret_arg = fields.get("parent", "") or None, fields.get("return_type", "") or None
            else:
                nkind, params, parent_arg, ret_arg = "loop", None, None, None
                linfo = {
                    "loop_type": fields.get("loop_type", "for_each"),
                    "collection": fields.get("collection", "").strip() or None,
                    "iterator_var": fields.get("iterator_var", "").strip() or "item",
                    "condition": fields.get("condition", "").strip() or None,
                }
            pre_snap = cap_snap()
            node, err = add_manual_node(
                arch_data, fields.get("file_pair", ""), nkind, fields.get("name", ""),
                parent=parent_arg, return_type=ret_arg, parameters=params,
                loop_info=linfo, x=center_w.x, y=center_w.y,
                description=fields.get("description", ""),
            )
            if node is None:
                overlay_state.modal_error = err
                return
            undo_mgr.push_snapshot(pre_snap)
            selected_node_id, selected_edge_id, selected_stage_id = node["id"], None, None
            apply_selection_highlight(arch_data, selected_node_id, None)
            overlay_state.active_overlay = None
            sync_caches()
            sync_stage_membership(arch_data, node_sizes=node_sizes)
            persist_state()
        elif kind_open == "edit_node":
            if not selected_node_id or selected_node_id not in nodes_by_id:
                overlay_state.modal_error = "No node selected"
                return
            new_desc = fields.get("description", "")
            cur_desc = str(nodes_by_id[selected_node_id].get("description") or "")
            if new_desc.strip() == cur_desc.strip():
                overlay_state.active_overlay = None
                return
            pre_snap = cap_snap()
            ok, err = update_node_description(arch_data, selected_node_id, new_desc)
            if not ok:
                overlay_state.modal_error = err
                return
            undo_mgr.push_snapshot(pre_snap)
            overlay_state.active_overlay = None
            sync_caches()
            persist_state()
        elif kind_open == "rename_stage":
            new_nm = fields.get("name", "").strip()
            if not new_nm:
                overlay_state.modal_error = "Stage name cannot be empty"
                return
            cur_st = next((s for s in stages if s.get("id") == selected_stage_id), None)
            if cur_st is not None and str(cur_st.get("name", "")).strip() == new_nm:
                overlay_state.active_overlay = None
                return
            pre_snap = cap_snap()
            if selected_stage_id and rename_stage(arch_data, selected_stage_id, new_nm):
                undo_mgr.push_snapshot(pre_snap)
                overlay_state.active_overlay = None
                sync_caches()
                persist_state()
            else:
                overlay_state.modal_error = "No stage selected"

    def handle_toolbar_action(action: str, sw: float, sh: float) -> None:
        nonlocal selected_node_id, selected_edge_id, selected_stage_id
        if action in ("minus", "plus"):
            factor = (1.0 / 1.15) if action == "minus" else 1.15
            cx, cy, cz = apply_cursor_anchored_zoom(
                camera.target.x, camera.target.y, camera.zoom, camera.zoom * factor,
                sw * 0.5, TOOLBAR_HEIGHT + (sh - TOOLBAR_HEIGHT) * 0.5,
            )
            camera.target, camera.zoom = Vector2(cx, cy), cz
            persist_state()
        elif action == "fit":
            cx, cy, cz = compute_fit_camera(nodes, sw, sh, TOOLBAR_HEIGHT, stages=stages, node_sizes=node_sizes)
            camera.target, camera.zoom = Vector2(cx, cy), cz
            persist_state()
        elif action == "hl":
            toggle_highlight_mode(arch_data, selected_node_id, selected_edge_id)
            persist_state()
        elif action == "legend":
            ui_state["legend_visible"] = not ui_state.get("legend_visible", True)
            persist_state()
        elif action in ("fonts", "colors", "add_node", "add_loop"):
            open_overlay_state(overlay_state, action, arch_data, selected_node_id, selected_stage_id)
        elif action == "edit_node" and selected_node_id:
            open_overlay_state(overlay_state, "edit_node", arch_data, selected_node_id, selected_stage_id)
        elif action == "ren_stage" and selected_stage_id:
            open_overlay_state(overlay_state, "rename_stage", arch_data, selected_node_id, selected_stage_id)
        elif action == "add_stage":
            cw = get_screen_to_world_2d(
                Vector2(sw * 0.5 - 210.0, TOOLBAR_HEIGHT + (sh - TOOLBAR_HEIGHT) * 0.5 - 160.0), camera
            )
            pre_snap = cap_snap()
            st = add_stage(arch_data, x=cw.x, y=cw.y, width=420.0, height=320.0)
            undo_mgr.push_snapshot(pre_snap)
            selected_stage_id, selected_node_id, selected_edge_id = st["id"], None, None
            apply_selection_highlight(arch_data, None, None)
            sync_caches()
            sync_stage_membership(arch_data, node_sizes=node_sizes)
            persist_state()
        elif action == "del_stage":
            delete_target("stage")
        elif action == "del_node":
            delete_target("node")
        elif action == "del_edge":
            delete_target("edge")
        elif action == "save":
            persist_state()

    try:
        while not window_should_close():
            sw, sh = float(get_screen_width()), float(get_screen_height())
            mouse = get_mouse_position()
            font_size = float(ui_state["font"].get("size", 14))
            sync_caches()
            clear_expired_warning(overlay_state)

            toolbar_rects = compute_toolbar_rects(sw)
            overlay_rects = compute_overlay_rects(
                sw, overlay_state.active_overlay, overlay_state.modal_field_order
            )
            text_modal_open = is_text_modal_open(overlay_state.active_overlay)

            if text_modal_open:
                if handle_modal_keyboard(overlay_state) == "submit":
                    submit_active_modal()
            else:
                ctrl_held = is_key_down(KEY_LEFT_CONTROL) or is_key_down(KEY_RIGHT_CONTROL)
                shift_held = is_key_down(KEY_LEFT_SHIFT) or is_key_down(KEY_RIGHT_SHIFT)

                if ctrl_held and is_key_pressed(KEY_Z) and not shift_held:
                    apply_restored_snapshot(
                        undo_mgr.undo(arch_data, selected_node_id, selected_edge_id, selected_stage_id)
                    )
                elif (ctrl_held and is_key_pressed(KEY_Y)) or (
                    ctrl_held and shift_held and is_key_pressed(KEY_Z)
                ):
                    apply_restored_snapshot(
                        undo_mgr.redo(arch_data, selected_node_id, selected_edge_id, selected_stage_id)
                    )

                if is_key_pressed(KEY_ESCAPE):
                    overlay_state.active_overlay = None
                    overlay_state.warning_msg = ""
                if not ctrl_held and is_key_pressed(KEY_E) and selected_node_id:
                    open_overlay_state(overlay_state, "edit_node", arch_data, selected_node_id, selected_stage_id)
                if not ctrl_held and is_key_pressed(KEY_R):
                    cx, cy, cz = compute_fit_camera(
                        nodes, sw, sh, TOOLBAR_HEIGHT, stages=stages, node_sizes=node_sizes
                    )
                    camera.target, camera.zoom = Vector2(cx, cy), cz
                    persist_state()
                if not ctrl_held and is_key_pressed(KEY_H):
                    toggle_highlight_mode(arch_data, selected_node_id, selected_edge_id)
                    persist_state()
                if not ctrl_held and is_key_pressed(KEY_L):
                    ui_state["legend_visible"] = not ui_state.get("legend_visible", True)
                    persist_state()
                if is_key_pressed(KEY_DELETE) or is_key_pressed(KEY_BACKSPACE):
                    if not delete_target("edge") and not delete_target("node"):
                        delete_target("stage")

                zoom_step = (
                    1 if (is_key_pressed(KEY_EQUAL) or is_key_pressed(KEY_KP_ADD))
                    else (-1 if (is_key_pressed(KEY_MINUS) or is_key_pressed(KEY_KP_SUBTRACT)) else 0)
                )
                if zoom_step != 0:
                    ax = mouse.x if mouse.y > TOOLBAR_HEIGHT else sw * 0.5
                    ay = mouse.y if mouse.y > TOOLBAR_HEIGHT else (TOOLBAR_HEIGHT + (sh - TOOLBAR_HEIGHT) * 0.5)
                    factor = 1.15 if zoom_step > 0 else (1.0 / 1.15)
                    nx, ny, nz = apply_cursor_anchored_zoom(
                        camera.target.x, camera.target.y, camera.zoom, camera.zoom * factor, ax, ay
                    )
                    camera.target, camera.zoom = Vector2(nx, ny), nz
                    persist_state()

            pair_list = sorted(set(arch_data.get("file_pairs", {}).keys()) | set(pair_colors.keys()))
            wheel = get_mouse_wheel_move()
            if abs(wheel) > 1e-4:
                if (
                    not handle_overlay_wheel(mouse, wheel, overlay_rects, family_names, pair_list, overlay_state)
                    and not is_text_modal_open(overlay_state.active_overlay)
                ):
                    nx, ny, nz = apply_cursor_anchored_zoom(
                        camera.target.x, camera.target.y, camera.zoom, camera.zoom * (1.12 ** wheel), mouse.x, mouse.y
                    )
                    camera.target, camera.zoom = Vector2(nx, ny), nz
                    zoom_save_deadline = time.monotonic() + 0.35

            if zoom_save_deadline is not None and time.monotonic() >= zoom_save_deadline:
                zoom_save_deadline = None
                persist_state()

            lmb_pressed = is_mouse_button_pressed(MOUSE_BUTTON_LEFT)
            lmb_down = is_mouse_button_down(MOUSE_BUTTON_LEFT)
            lmb_released = is_mouse_button_released(MOUSE_BUTTON_LEFT)

            if lmb_pressed:
                consumed = False
                if overlay_state.warning_msg and check_collision_point_rec(mouse, overlay_rects["warning_banner"]):
                    overlay_state.warning_msg = ""
                    consumed = True

                if not consumed and check_collision_point_rec(mouse, toolbar_rects["toolbar"]):
                    consumed = True
                    tb_action = hit_test_toolbar(
                        mouse, toolbar_rects, selected_stage_id, selected_node_id, selected_edge_id
                    )
                    if tb_action is not None:
                        handle_toolbar_action(tb_action, sw, sh)
                elif overlay_state.active_overlay == "fonts" and check_collision_point_rec(
                    mouse, overlay_rects["fonts_panel"]
                ):
                    consumed = True
                    new_cfg = hit_test_fonts_submenu(
                        mouse, overlay_rects["fonts_panel"], overlay_rects["fonts_list"],
                        ui_state["font"], family_names, grouped_fonts, overlay_state.fonts_scroll_y,
                    )
                    if new_cfg is not None:
                        switch_font(new_cfg)
                elif overlay_state.active_overlay == "colors" and check_collision_point_rec(
                    mouse, overlay_rects["colors_panel"]
                ):
                    consumed = True
                    picked = hit_test_colors_submenu(
                        mouse, overlay_rects["colors_list"], pair_list, overlay_state.colors_scroll_y
                    )
                    if picked is not None and str(pair_colors.get(picked[0], "")).upper() != picked[1].upper():
                        pre_snap = cap_snap()
                        assign_file_pair_color(arch_data, picked[0], picked[1])
                        undo_mgr.push_snapshot(pre_snap)
                        sync_caches()
                        persist_state()
                elif is_text_modal_open(overlay_state.active_overlay) and check_collision_point_rec(
                    mouse, overlay_rects["modal"]
                ):
                    consumed = True
                    btn_action, new_idx, field_update = hit_test_text_modal(
                        mouse, overlay_rects["modal"], overlay_state.active_overlay, overlay_state.modal_field_order
                    )
                    if field_update is not None:
                        overlay_state.modal_fields[field_update[0]] = field_update[1]
                    if new_idx is not None:
                        overlay_state.modal_active_idx = new_idx
                    if btn_action == "submit":
                        submit_active_modal()
                    elif btn_action == "cancel":
                        overlay_state.active_overlay = None

                if not consumed and overlay_state.active_overlay is not None:
                    overlay_state.active_overlay = None
                    consumed = True

                if not consumed:
                    world_m = get_screen_to_world_2d(mouse, camera)
                    hit_r = PORT_HIT_RADIUS / max(0.35, camera.zoom)
                    port_hit = _hit_test_port(nodes, conns, port_cache, world_m, hit_r)
                    if port_hit is not None:
                        linking_from = port_hit
                    else:
                        hit_node = hit_test_node_card(world_m, nodes, node_sizes=node_sizes)
                        if hit_node is not None:
                            now = time.monotonic()
                            is_dbl = last_node_click_id == hit_node["id"] and (now - last_node_click_time) < 0.35
                            if not is_dbl:
                                pre_drag_snapshot = cap_snap()
                            selected_node_id, selected_edge_id, selected_stage_id = hit_node["id"], None, None
                            apply_selection_highlight(arch_data, selected_node_id, None)
                            if is_dbl:
                                last_node_click_id = None
                                open_overlay_state(overlay_state, "edit_node", arch_data, selected_node_id, selected_stage_id)
                            else:
                                last_node_click_id, last_node_click_time = hit_node["id"], now
                                dragging_node_id, node_drag_moved = hit_node["id"], False
                        else:
                            hit_edge = _hit_test_edge(conns, port_cache, world_m, camera.zoom)
                            if hit_edge is not None:
                                selected_edge_id, selected_node_id, selected_stage_id = hit_edge, None, None
                                apply_selection_highlight(arch_data, None, selected_edge_id)
                                persist_state()
                            else:
                                hit_stage_action = False
                                grip_size = max(14.0, 14.0 / max(0.4, camera.zoom))
                                for st in reversed(stages):
                                    sx, sy = float(st.get("x", 0.0)), float(st.get("y", 0.0))
                                    sw_st, sh_st = float(st.get("width", 420.0)), float(st.get("height", 320.0))
                                    grip_rec = Rectangle(sx + sw_st - grip_size, sy + sh_st - grip_size, grip_size, grip_size)
                                    title_rec = Rectangle(sx, sy, sw_st, STAGE_TITLE_HEIGHT)
                                    if check_collision_point_rec(world_m, grip_rec):
                                        pre_drag_snapshot = cap_snap()
                                        selected_stage_id, selected_node_id, selected_edge_id = st["id"], None, None
                                        apply_selection_highlight(arch_data, None, None)
                                        resizing_stage_id, stage_drag_moved = st["id"], False
                                        hit_stage_action = True
                                        break
                                    if check_collision_point_rec(world_m, title_rec):
                                        now = time.monotonic()
                                        if last_stage_click_id == st["id"] and (now - last_stage_click_time) <= 0.35:
                                            selected_stage_id = st["id"]
                                            open_overlay_state(
                                                overlay_state, "rename_stage", arch_data, selected_node_id, selected_stage_id
                                            )
                                            last_stage_click_id = None
                                        else:
                                            pre_drag_snapshot = cap_snap()
                                            last_stage_click_id, last_stage_click_time = st["id"], now
                                            selected_stage_id, selected_node_id, selected_edge_id = st["id"], None, None
                                            apply_selection_highlight(arch_data, None, None)
                                            dragging_stage_id, stage_drag_moved = st["id"], False
                                        hit_stage_action = True
                                        break
                                if not hit_stage_action:
                                    panning_canvas, pan_start_mouse, pan_moved = True, mouse, False

            drag_moved_this_frame = False
            if lmb_down:
                dx, dy = mouse.x - last_mouse.x, mouse.y - last_mouse.y
                if dragging_node_id and dragging_node_id in nodes_by_id:
                    if abs(dx) > 0.01 or abs(dy) > 0.01:
                        g = nodes_by_id[dragging_node_id]["gui"]
                        g["x"] = round(float(g["x"]) + dx / camera.zoom, 2)
                        g["y"] = round(float(g["y"]) + dy / camera.zoom, 2)
                        node_drag_moved = drag_moved_this_frame = True
                elif dragging_stage_id:
                    if abs(dx) > 0.01 or abs(dy) > 0.01:
                        shift_held = is_key_down(KEY_LEFT_SHIFT) or is_key_down(KEY_RIGHT_SHIFT)
                        move_stage(
                            arch_data, dragging_stage_id, dx / camera.zoom, dy / camera.zoom,
                            move_enclosed_nodes=not shift_held,
                        )
                        stage_drag_moved = drag_moved_this_frame = True
                elif resizing_stage_id:
                    if abs(dx) > 0.01 or abs(dy) > 0.01:
                        st = next((s for s in stages if s.get("id") == resizing_stage_id), None)
                        if st is not None:
                            st["width"] = round(max(220.0, float(st.get("width", 420.0)) + dx / camera.zoom), 2)
                            st["height"] = round(max(140.0, float(st.get("height", 320.0)) + dy / camera.zoom), 2)
                            stage_drag_moved = drag_moved_this_frame = True
                elif panning_canvas:
                    if math.hypot(mouse.x - pan_start_mouse.x, mouse.y - pan_start_mouse.y) > 4.0:
                        pan_moved = True
                    camera.target.x -= dx / camera.zoom
                    camera.target.y -= dy / camera.zoom

            if drag_moved_this_frame:
                sync_caches()

            hover_link_target = None
            if linking_from is not None:
                hover_link_target = _find_hover_link_target(
                    arch_data, nodes, conns, port_cache, linking_from,
                    get_screen_to_world_2d(mouse, camera), PORT_HIT_RADIUS / max(0.35, camera.zoom),
                )

            if lmb_released:
                if linking_from is not None:
                    fn_id, fp_id, f_side = linking_from
                    if hover_link_target is not None:
                        tn_id, tp_id, t_side = hover_link_target[0], hover_link_target[1], hover_link_target[2]
                        pre_snap = cap_snap()
                        new_edge, err_msg = create_manual_connection_checked(
                            arch_data, fn_id, fp_id, f_side, tn_id, tp_id, t_side
                        )
                        if new_edge is not None:
                            undo_mgr.push_snapshot(pre_snap)
                            selected_edge_id, selected_node_id, selected_stage_id = new_edge["id"], None, None
                            apply_selection_highlight(arch_data, None, selected_edge_id)
                            sync_caches()
                            persist_state()
                        elif err_msg:
                            set_warning(overlay_state, err_msg)
                    linking_from = hover_link_target = None

                if dragging_node_id is not None:
                    if node_drag_moved:
                        if pre_drag_snapshot is not None:
                            undo_mgr.push_snapshot(pre_drag_snapshot)
                        sync_stage_membership(arch_data, node_sizes=node_sizes)
                        sync_caches()
                    pre_drag_snapshot = None
                    persist_state()
                    dragging_node_id, node_drag_moved = None, False

                if dragging_stage_id is not None or resizing_stage_id is not None:
                    if stage_drag_moved:
                        if pre_drag_snapshot is not None:
                            undo_mgr.push_snapshot(pre_drag_snapshot)
                        sync_stage_membership(arch_data, node_sizes=node_sizes)
                        sync_caches()
                    pre_drag_snapshot = None
                    persist_state()
                    dragging_stage_id = resizing_stage_id = None
                    stage_drag_moved = False

                if panning_canvas:
                    if not pan_moved:
                        selected_node_id = selected_edge_id = selected_stage_id = None
                        apply_selection_highlight(arch_data, None, None)
                    persist_state()
                    panning_canvas = False

            last_mouse = mouse

            hovered_desc_node: Optional[Dict[str, Any]] = None
            if (
                overlay_state.active_overlay is None
                and dragging_node_id is None
                and dragging_stage_id is None
                and resizing_stage_id is None
                and not panning_canvas
                and linking_from is None
                and mouse.y > TOOLBAR_HEIGHT
            ):
                cand_node = hit_test_node_card(get_screen_to_world_2d(mouse, camera), nodes, node_sizes=node_sizes)
                if cand_node is not None and str(cand_node.get("description") or "").strip():
                    hovered_desc_node = cand_node

            begin_drawing()
            clear_background(Color(18, 20, 26, 255))

            begin_mode_2d(camera)
            draw_world_grid(camera, sw, sh, TOOLBAR_HEIGHT)
            draw_stages(stages, nodes, selected_stage_id, draw_ui_text, font_size)
            draw_connections(
                conns, port_cache, nodes_by_id, ui_state, selected_edge_id,
                color_codes, camera, linking_from, hover_link_target, mouse,
                invalid_edge_ids=invalid_edge_ids,
            )
            draw_node_cards(
                nodes, conns, port_cache, selected_node_id, pair_colors,
                color_codes, draw_ui_text, active_font, font_size, measure_text=measure_fn,
            )
            end_mode_2d()

            draw_toolbar(
                active_font, sw, mouse, toolbar_rects, camera.zoom, ui_state,
                overlay_state.active_overlay, selected_node_id, selected_edge_id, selected_stage_id,
            )
            draw_hover_link_tooltip(active_font, mouse, hover_link_target)
            draw_node_description_tooltip(active_font, mouse, hovered_desc_node, sw, sh)
            draw_warning_banner(active_font, overlay_rects["warning_banner"], overlay_state.warning_msg)
            draw_legend_panel(active_font, sw, ui_state)

            if overlay_state.active_overlay == "fonts":
                draw_fonts_submenu(
                    active_font, mouse, overlay_rects["fonts_panel"], overlay_rects["fonts_list"],
                    ui_state["font"], family_names, grouped_fonts, overlay_state.fonts_scroll_y,
                )
            elif overlay_state.active_overlay == "colors":
                draw_colors_submenu(
                    active_font, overlay_rects["colors_panel"], overlay_rects["colors_list"],
                    arch_data, overlay_state.colors_scroll_y,
                )
            elif is_text_modal_open(overlay_state.active_overlay):
                draw_text_modal(
                    active_font, mouse, overlay_rects["modal"], overlay_state.active_overlay,
                    overlay_state.modal_fields, overlay_state.modal_field_order,
                    overlay_state.modal_active_idx, overlay_state.modal_error,
                )

            end_drawing()

        persist_state()
    finally:
        if is_custom_font:
            unload_font(active_font)
        unload_fallback_emoji_font()
        close_window()
