"""World-space canvas rendering and hit-testing helpers (grid, stages, edges, node cards)."""

from __future__ import annotations

import math
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from pyray import (
    Camera2D,
    Color,
    Font,
    Rectangle,
    Vector2,
    check_collision_point_circle,
    check_collision_point_rec,
    draw_circle,
    draw_circle_lines,
    draw_line_ex,
    draw_rectangle_rounded,
    draw_rectangle_rounded_lines_ex,
    draw_spline_segment_bezier_cubic,
    draw_triangle,
    get_screen_to_world_2d,
)

from .constants import (
    CARD_DEFAULT_WIDTH,
    PORT_RADIUS,
    STAGE_TITLE_HEIGHT,
    TOOLBAR_HEIGHT,
    hex_to_color,
    type_to_color,
)
from .font_manager import measure_text_width
from .ports_and_validation import (
    MeasureTextFn,
    _get_node_container_tags,
    _get_node_loop_pills,
    compute_layout_metrics,
    compute_node_render_width,
    get_port_world_positions,
    resolve_node_ports,
    validate_connection,
    wrap_description_lines,
)

__all__ = [
    "DrawTextFn",
    "PortCacheEntry",
    "_eval_cubic_bezier",
    "_draw_bezier_arrow",
    "_sample_bezier_distance",
    "draw_world_grid",
    "draw_stages",
    "draw_connections",
    "draw_node_cards",
    "_find_hover_link_target",
    "_hit_test_port",
    "_hit_test_edge",
    "hit_test_node_card",
]

DrawTextFn = Callable[[str, float, float, float, Color], None]
PortCacheEntry = Tuple[
    Dict[str, Tuple[float, float, str]],
    Dict[str, Tuple[float, float, str]],
    float,
]


def _eval_cubic_bezier(
    p1: Vector2, c2: Vector2, c3: Vector2, p4: Vector2, t: float
) -> Vector2:
    """Evaluate a cubic Bezier curve at parameter `t` in `[0, 1]`."""
    mt = 1.0 - t
    bx = (
        mt * mt * mt * p1.x
        + 3.0 * mt * mt * t * c2.x
        + 3.0 * mt * t * t * c3.x
        + t * t * t * p4.x
    )
    by = (
        mt * mt * mt * p1.y
        + 3.0 * mt * mt * t * c2.y
        + 3.0 * mt * t * t * c3.y
        + t * t * t * p4.y
    )
    return Vector2(bx, by)


def _draw_bezier_arrow(
    p1: Vector2,
    p4: Vector2,
    thick: float,
    color: Color,
    zoom: float,
    dashed: bool = False,
) -> None:
    """Draw a cubic Bezier connection wire with a directional arrowhead at `p4`."""
    span = max(40.0, abs(p4.x - p1.x) * 0.45)
    c2 = Vector2(p1.x + span, p1.y)
    c3 = Vector2(p4.x - span, p4.y)
    if dashed:
        steps = 18
        for idx in range(0, steps, 2):
            pa = _eval_cubic_bezier(p1, c2, c3, p4, idx / steps)
            pb = _eval_cubic_bezier(p1, c2, c3, p4, min(1.0, (idx + 1) / steps))
            draw_line_ex(pa, pb, thick, color)
        ring_r = max(8.5, PORT_RADIUS + 3.0)
        draw_circle_lines(int(round(p1.x)), int(round(p1.y)), ring_r, color)
        draw_circle_lines(int(round(p4.x)), int(round(p4.y)), ring_r, color)
    else:
        draw_spline_segment_bezier_cubic(p1, c2, c3, p4, thick, color)

    # Tangent at t=1 is along (p4 - c3)
    dx = p4.x - c3.x
    dy = p4.y - c3.y
    mag = math.hypot(dx, dy)
    if mag < 1e-4:
        dx, dy, mag = 1.0, 0.0, 1.0
    ux, uy = dx / mag, dy / mag
    px, py = -uy, ux
    head_len = max(8.0, 9.0 / max(0.5, min(1.5, zoom)))
    head_w = head_len * 0.55
    tip = p4
    base_x = p4.x - ux * head_len
    base_y = p4.y - uy * head_len
    v2 = Vector2(base_x + px * head_w, base_y + py * head_w)
    v3 = Vector2(base_x - px * head_w, base_y - py * head_w)
    draw_triangle(tip, v3, v2, color)


def _sample_bezier_distance(pt: Vector2, p1: Vector2, p4: Vector2) -> float:
    """Compute approximate minimum Euclidean distance from `pt` to a connection curve."""
    span = max(40.0, abs(p4.x - p1.x) * 0.45)
    c2 = Vector2(p1.x + span, p1.y)
    c3 = Vector2(p4.x - span, p4.y)
    best = float("inf")
    steps = 20
    for i in range(steps + 1):
        bp = _eval_cubic_bezier(p1, c2, c3, p4, i / steps)
        d = math.hypot(pt.x - bp.x, pt.y - bp.y)
        if d < best:
            best = d
    return best


def draw_world_grid(
    camera: Camera2D,
    sw: float,
    sh: float,
    toolbar_height: float = TOOLBAR_HEIGHT,
) -> None:
    """Draw the world-space zoom-scaled background grid inside `begin_mode_2d`."""
    top_left_w = get_screen_to_world_2d(Vector2(0.0, toolbar_height), camera)
    bot_right_w = get_screen_to_world_2d(Vector2(sw, sh), camera)
    grid_step = 40.0
    if camera.zoom < 0.35:
        grid_step = 160.0
    elif camera.zoom < 0.65:
        grid_step = 80.0

    gx_start = math.floor(top_left_w.x / grid_step) * grid_step
    gy_start = math.floor(top_left_w.y / grid_step) * grid_step
    line_thick = 1.0 / max(0.05, camera.zoom)

    gx = gx_start
    while gx <= bot_right_w.x:
        is_major = abs(round(gx / (grid_step * 4.0)) * (grid_step * 4.0) - gx) < 0.5
        col = Color(38, 44, 58, 255) if is_major else Color(26, 30, 40, 255)
        draw_line_ex(
            Vector2(gx, top_left_w.y), Vector2(gx, bot_right_w.y), line_thick, col
        )
        gx += grid_step

    gy = gy_start
    while gy <= bot_right_w.y:
        is_major = abs(round(gy / (grid_step * 4.0)) * (grid_step * 4.0) - gy) < 0.5
        col = Color(38, 44, 58, 255) if is_major else Color(26, 30, 40, 255)
        draw_line_ex(
            Vector2(top_left_w.x, gy), Vector2(bot_right_w.x, gy), line_thick, col
        )
        gy += grid_step


def draw_stages(
    stages: List[Dict[str, Any]],
    nodes: List[Dict[str, Any]],
    selected_stage_id: Optional[str],
    draw_ui_text: DrawTextFn,
    font_size: float,
) -> None:
    """Draw stage group squares behind edges and node cards."""
    stage_counts: Dict[str, int] = {}
    for n in nodes:
        st_id = n.get("stage")
        if st_id:
            stage_counts[st_id] = stage_counts.get(st_id, 0) + 1

    for st in stages:
        sid = st.get("id", "")
        sx = float(st.get("x", 0.0))
        sy = float(st.get("y", 0.0))
        sw_st = float(st.get("width", 420.0))
        sh_st = float(st.get("height", 320.0))
        st_hex = st.get("color", "#457B9D")
        is_st_sel = sid == selected_stage_id
        st_rec = Rectangle(sx, sy, sw_st, sh_st)

        draw_rectangle_rounded(st_rec, 0.02, 6, hex_to_color(st_hex, 28))
        draw_rectangle_rounded(
            Rectangle(sx, sy, sw_st, STAGE_TITLE_HEIGHT),
            0.06,
            6,
            hex_to_color(st_hex, 170 if is_st_sel else 125),
        )
        st_border = (
            Color(255, 209, 102, 255) if is_st_sel else hex_to_color(st_hex, 190)
        )
        draw_rectangle_rounded_lines_ex(
            st_rec, 0.02, 6, 2.4 if is_st_sel else 1.4, st_border
        )

        order_n = st.get("order", 1)
        sname = str(st.get("name", sid))
        enc_count = stage_counts.get(sid, 0)
        if sname.startswith(f"{order_n}."):
            st_title = f"{sname}  ({enc_count})"
        else:
            st_title = f"{order_n}. {sname}  ({enc_count})"
        draw_ui_text(
            st_title,
            sx + 10.0,
            sy + 7.0,
            max(13.0, font_size),
            Color(246, 250, 255, 245),
        )

        # Bottom-right 14x14 resize grip
        g_sz = 14.0
        draw_triangle(
            Vector2(sx + sw_st - 2.0, sy + sh_st - g_sz - 2.0),
            Vector2(sx + sw_st - g_sz - 2.0, sy + sh_st - 2.0),
            Vector2(sx + sw_st - 2.0, sy + sh_st - 2.0),
            hex_to_color(st_hex, 210),
        )


def _get_or_compute_ports(
    nid: Optional[str],
    port_cache: Dict[str, PortCacheEntry],
    nodes_by_id: Dict[str, Dict[str, Any]],
    conns: List[Dict[str, Any]],
    font_size: float = 14.0,
    measure_text: Optional[MeasureTextFn] = None,
) -> Optional[PortCacheEntry]:
    """Safely look up `port_cache` by `.get(nid)`, lazily computing on cache miss."""
    if not nid:
        return None
    cached = port_cache.get(nid)
    if cached is None:
        node = nodes_by_id.get(nid)
        if node is None:
            return None
        cached = get_port_world_positions(
            node, conns, font_size=font_size, measure_text=measure_text
        )
        port_cache[nid] = cached
    return cached


def draw_connections(
    conns: List[Dict[str, Any]],
    port_cache: Dict[str, PortCacheEntry],
    nodes_by_id: Dict[str, Dict[str, Any]],
    ui_state: Dict[str, Any],
    selected_edge_id: Optional[str],
    color_codes: Dict[str, Any],
    camera: Camera2D,
    linking_from: Optional[Tuple[str, str, str]] = None,
    hover_link_target: Optional[Tuple[Any, ...]] = None,
    mouse: Optional[Vector2] = None,
    invalid_edge_ids: Optional[Set[str]] = None,
) -> None:
    """Draw all connection Bezier arrows (dimmed first, highlighted on top) and live link preview."""
    hl_mode = ui_state.get("highlight_mode", "keep")
    has_any_hl = hl_mode == "keep" and any(c.get("highlighted", False) for c in conns)

    for pass_top in (False, True):
        for c in conns:
            eid = c.get("id")
            is_invalid = bool(invalid_edge_ids and eid in invalid_edge_ids)
            is_hl = bool(c.get("highlighted", False)) and hl_mode == "keep"
            draw_on_top = is_hl or is_invalid
            if draw_on_top != pass_top:
                continue
            fn = c.get("from_node")
            tn = c.get("to_node")
            frm_entry = _get_or_compute_ports(fn, port_cache, nodes_by_id, conns)
            to_entry = _get_or_compute_ports(tn, port_cache, nodes_by_id, conns)
            if frm_entry is None or to_entry is None:
                continue

            _, frm_r, _ = frm_entry
            to_l, _, _ = to_entry
            fp = c.get("from_port", "")
            tp = c.get("to_port", "")
            fpos = frm_r.get(fp)
            tpos = to_l.get(tp)
            if fpos is None or tpos is None:
                continue
            fx, fy, _ = fpos
            tx, ty, _ = tpos

            if is_invalid:
                invalid_thick = 4.4 if eid == selected_edge_id else 3.8
                _draw_bezier_arrow(
                    Vector2(fx, fy),
                    Vector2(tx, ty),
                    invalid_thick + 2.4,
                    Color(255, 59, 48, 95),
                    camera.zoom,
                    dashed=False,
                )
                _draw_bezier_arrow(
                    Vector2(fx, fy),
                    Vector2(tx, ty),
                    invalid_thick,
                    Color(255, 59, 48, 255),
                    camera.zoom,
                    dashed=True,
                )
                continue

            if eid == selected_edge_id:
                alpha = 255
                thick = 3.6
            elif is_hl:
                alpha = 248
                thick = 3.1
            elif has_any_hl:
                alpha = 42
                thick = 1.4
            else:
                alpha = 205
                thick = 2.1

            is_loop_wire = (
                c.get("relation") == "loop_back"
                or nodes_by_id.get(fn or "", {}).get("kind") == "loop"
                or nodes_by_id.get(tn or "", {}).get("kind") == "loop"
            )
            if is_loop_wire and c.get("relation") == "loop_back":
                edge_col = Color(255, 183, 3, alpha)
            else:
                edge_col = type_to_color(c.get("data_type", ""), color_codes, alpha)

            _draw_bezier_arrow(
                Vector2(fx, fy),
                Vector2(tx, ty),
                thick,
                edge_col,
                camera.zoom,
                dashed=is_loop_wire,
            )

    # Live link preview while dragging from a port
    if linking_from is not None and mouse is not None:
        fn_id, fp_id, f_side = linking_from
        entry = _get_or_compute_ports(fn_id, port_cache, nodes_by_id, conns)
        if entry is not None:
            lmap, rmap, _ = entry
            src_pos = (rmap if f_side == "right" else lmap).get(fp_id)
            if src_pos is not None:
                wm = get_screen_to_world_2d(mouse, camera)
                end_pt = wm
                prev_col = Color(255, 220, 120, 230)
                if hover_link_target is not None:
                    end_pt = Vector2(hover_link_target[3], hover_link_target[4])
                    if hover_link_target[5]:
                        prev_col = Color(90, 235, 150, 245)
                    else:
                        prev_col = Color(255, 59, 48, 255)
                p_a = Vector2(src_pos[0], src_pos[1])
                if f_side == "right":
                    _draw_bezier_arrow(p_a, end_pt, 2.8, prev_col, camera.zoom)
                else:
                    _draw_bezier_arrow(end_pt, p_a, 2.8, prev_col, camera.zoom)


def draw_node_cards(
    nodes: List[Dict[str, Any]],
    conns: List[Dict[str, Any]],
    port_cache: Dict[str, PortCacheEntry],
    selected_node_id: Optional[str],
    pair_colors: Dict[str, str],
    color_codes: Dict[str, Any],
    draw_ui_text: DrawTextFn,
    active_font: Font,
    font_size: float,
    measure_text: Optional[MeasureTextFn] = None,
) -> None:
    """Draw all ComfyUI-style node cards, ports, container pills, loop pills, and descriptions."""
    metrics = compute_layout_metrics(font_size)
    measure_fn: MeasureTextFn = (
        measure_text
        if measure_text is not None
        else lambda s, fs: measure_text_width(active_font, s, fs)
    )
    fs = metrics["font_size"]
    header_h = metrics["header_height"]
    port_font = metrics["port_font"]
    badge_fs = metrics["badge_font"]
    pill_h = metrics["pill_height"]
    pill_row_h = metrics["pill_row_height"]

    for n in nodes:
        nid = n["id"]
        g = n.get("gui", {})
        nx = float(g.get("x", 0.0))
        ny = float(g.get("y", 0.0))
        is_collapsed = bool(g.get("collapsed", False))

        left_ports, right_ports = resolve_node_ports(n, conns)
        nw = compute_node_render_width(
            n, left_ports, right_ports, font_size=fs, measure_text=measure_fn
        )

        cached = port_cache.get(nid)
        if cached is None:
            cached = get_port_world_positions(
                n, conns, font_size=fs, measure_text=measure_fn
            )
            port_cache[nid] = cached
        else:
            lmap_chk, rmap_chk, _ = cached
            stale_width = (
                not is_collapsed
                and bool(right_ports)
                and abs((rmap_chk.get(right_ports[0]["id"], (0.0, 0.0, ""))[0] - nx) - nw)
                > 0.5
            )
            if (
                any(p["id"] not in lmap_chk for p in left_ports)
                or any(p["id"] not in rmap_chk for p in right_ports)
                or stale_width
            ):
                cached = get_port_world_positions(
                    n, conns, font_size=fs, measure_text=measure_fn
                )
                port_cache[nid] = cached
        lmap, rmap, rh = cached

        is_sel = nid == selected_node_id
        card_rec = Rectangle(nx, ny, nw, rh)
        draw_rectangle_rounded(card_rec, 0.06, 8, Color(30, 34, 44, 245))

        hdr_hex = pair_colors.get(n.get("file_pair", ""), "#457B9D")
        if n.get("kind") == "loop":
            hdr_hex = "#FB8500"
        hdr_col = hex_to_color(hdr_hex, 235)
        draw_rectangle_rounded(Rectangle(nx, ny, nw, header_h), 0.14, 6, hdr_col)

        border_col = (
            Color(255, 209, 102, 255) if is_sel else Color(72, 82, 102, 255)
        )
        border_thick = 2.4 if is_sel else 1.2
        draw_rectangle_rounded_lines_ex(card_rec, 0.06, 8, border_thick, border_col)

        # Full Title & Scaled Badges (`LOOP` / `MANUAL` / `kind`)
        title = str(n.get("name", nid))
        if n.get("parent"):
            parent_short = str(n["parent"]).split("::")[-1]
            title = f"{parent_short}::{title}"
        title_y = ny + max(4.0, (header_h - fs) * 0.5)
        draw_ui_text(title, nx + 10.0, title_y, fs, Color(250, 252, 255, 255))

        kind_txt = "LOOP" if n.get("kind") == "loop" else str(n.get("kind", ""))
        badge_x = nx + nw - 6.0
        badge_y = ny + max(3.0, (header_h - pill_h) * 0.5)
        kind_w = measure_fn(kind_txt, badge_fs) + 12.0
        badge_x -= kind_w
        badge_rec = Rectangle(badge_x, badge_y, kind_w, pill_h)
        draw_rectangle_rounded(badge_rec, 0.35, 4, Color(18, 22, 30, 190))
        draw_ui_text(
            kind_txt,
            badge_rec.x + 6.0,
            badge_rec.y + max(2.0, (pill_h - badge_fs) * 0.5),
            badge_fs,
            Color(255, 210, 120, 245)
            if n.get("kind") == "loop"
            else Color(225, 232, 245, 240),
        )
        if n.get("manual", False):
            man_txt = "MANUAL"
            man_fs = max(10.0, fs - 4.0)
            man_w = measure_fn(man_txt, man_fs) + 10.0
            badge_x -= man_w + 4.0
            m_rec = Rectangle(badge_x, badge_y, man_w, pill_h)
            draw_rectangle_rounded(m_rec, 0.35, 4, Color(130, 52, 48, 215))
            draw_ui_text(
                man_txt,
                m_rec.x + 5.0,
                m_rec.y + max(2.0, (pill_h - man_fs) * 0.5),
                man_fs,
                Color(255, 235, 235, 250),
            )

        if is_collapsed:
            continue

        # Left & Right ports (full non-truncated labels aligned with port_cache)
        for idx, p in enumerate(left_ports):
            p_pos = lmap.get(p["id"])
            if p_pos is None:
                continue
            px, py, ptype = p_pos
            expected_py = (
                ny + header_h + metrics["top_pad"] + idx * metrics["port_row_height"]
            )
            draw_y = py if abs(py - expected_py) < 0.5 else expected_py
            pcol = type_to_color(ptype, color_codes)
            draw_circle(int(round(px)), int(round(draw_y)), PORT_RADIUS, pcol)
            draw_ui_text(
                p["label"],
                px + 10.0,
                draw_y - port_font * 0.5,
                port_font,
                Color(208, 216, 230, 240),
            )

        for idx, p in enumerate(right_ports):
            p_pos = rmap.get(p["id"])
            if p_pos is None:
                continue
            px, py, ptype = p_pos
            expected_py = (
                ny + header_h + metrics["top_pad"] + idx * metrics["port_row_height"]
            )
            draw_y = py if abs(py - expected_py) < 0.5 else expected_py
            pcol = type_to_color(ptype, color_codes)
            draw_circle(int(round(px)), int(round(draw_y)), PORT_RADIUS, pcol)
            lbl = p["label"]
            lw = measure_fn(lbl, port_font)
            draw_ui_text(
                lbl,
                px - 10.0 - lw,
                draw_y - port_font * 0.5,
                port_font,
                Color(208, 216, 230, 240),
            )

        # Container pills, Loop pills, and wrapped Description block
        cont_tags = _get_node_container_tags(n)
        loop_pills = _get_node_loop_pills(n)
        desc = str(n.get("description") or "").strip()
        n_rows = max(len(left_ports), len(right_ports), 1)
        cur_y = ny + header_h + metrics["top_pad"] + n_rows * metrics["port_row_height"]
        max_pill_x = nx + max(180.0, nw - 8.0)

        if cont_tags:
            pill_x = nx + 10.0
            cont_hex = color_codes.get("types", {}).get("container", "#FFB703")
            pill_col = hex_to_color(cont_hex, 55)
            pill_border = hex_to_color(cont_hex, 200)
            for tag in cont_tags:
                tw = measure_fn(tag, badge_fs) + 10.0
                if pill_x > nx + 10.0 and pill_x + tw > max_pill_x:
                    pill_x = nx + 10.0
                    cur_y += pill_row_h
                prec = Rectangle(pill_x, cur_y, tw, pill_h)
                draw_rectangle_rounded(prec, 0.35, 4, pill_col)
                draw_rectangle_rounded_lines_ex(prec, 0.35, 4, 1.0, pill_border)
                draw_ui_text(
                    tag,
                    prec.x + 5.0,
                    prec.y + max(2.0, (pill_h - badge_fs) * 0.5),
                    badge_fs,
                    Color(255, 224, 130, 255),
                )
                pill_x += tw + 6.0
            cur_y += pill_row_h

        if loop_pills:
            pill_x = nx + 10.0
            lp_bg = hex_to_color("#FB8500", 65)
            lp_bd = hex_to_color("#FB8500", 220)
            for tag_s in loop_pills:
                tw = measure_fn(tag_s, badge_fs) + 10.0
                if pill_x > nx + 10.0 and pill_x + tw > max_pill_x:
                    pill_x = nx + 10.0
                    cur_y += pill_row_h
                prec = Rectangle(pill_x, cur_y, tw, pill_h)
                draw_rectangle_rounded(prec, 0.35, 4, lp_bg)
                draw_rectangle_rounded_lines_ex(prec, 0.35, 4, 1.0, lp_bd)
                draw_ui_text(
                    tag_s,
                    prec.x + 5.0,
                    prec.y + max(2.0, (pill_h - badge_fs) * 0.5),
                    badge_fs,
                    Color(255, 210, 140, 255),
                )
                pill_x += tw + 6.0
            cur_y += pill_row_h

        if desc:
            desc_fs = metrics["desc_font"]
            desc_lh = metrics["desc_line_height"]
            desc_lines = wrap_description_lines(
                desc, max(40.0, nw - 20.0), desc_fs, measure_fn
            )
            if desc_lines:
                desc_box_h = len(desc_lines) * desc_lh + 6.0
                desc_rec = Rectangle(
                    nx + 8.0, cur_y, max(40.0, nw - 16.0), desc_box_h
                )
                draw_rectangle_rounded(desc_rec, 0.12, 4, Color(22, 26, 35, 220))
                draw_rectangle_rounded_lines_ex(
                    desc_rec, 0.12, 4, 1.0, Color(62, 72, 92, 200)
                )
                for li, line in enumerate(desc_lines):
                    draw_ui_text(
                        line,
                        nx + 12.0,
                        cur_y + 3.0 + li * desc_lh,
                        desc_fs,
                        Color(186, 198, 218, 235),
                    )


def _find_hover_link_target(
    arch_data: Dict[str, Any],
    nodes: List[Dict[str, Any]],
    conns: List[Dict[str, Any]],
    port_cache: Dict[str, PortCacheEntry],
    linking_from: Tuple[str, str, str],
    world_m: Vector2,
    hit_r: float,
) -> Optional[Tuple[str, str, str, float, float, bool, str]]:
    """Find and validate a target port under `world_m` while dragging a wire."""
    fn_id, fp_id, f_side = linking_from
    t_side = "left" if f_side == "right" else "right"
    for n in reversed(nodes):
        cached = port_cache.get(n["id"]) or get_port_world_positions(n, conns)
        target_map = cached[0] if f_side == "right" else cached[1]
        for pid, (px, py, _pt) in target_map.items():
            if check_collision_point_circle(world_m, Vector2(px, py), hit_r):
                a_node, a_port = (
                    (fn_id, fp_id) if f_side == "right" else (n["id"], pid)
                )
                b_node, b_port = (
                    (n["id"], pid) if f_side == "right" else (fn_id, fp_id)
                )
                ok, err = validate_connection(
                    arch_data,
                    a_node,
                    a_port,
                    b_node,
                    b_port,
                    check_duplicates=True,
                    allow_existing=False,
                )
                return (n["id"], pid, t_side, px, py, ok, err)
    return None


def _hit_test_port(
    nodes: List[Dict[str, Any]],
    conns: List[Dict[str, Any]],
    port_cache: Dict[str, PortCacheEntry],
    world_m: Vector2,
    hit_r: float,
) -> Optional[Tuple[str, str, str]]:
    """Return `(node_id, port_id, side)` for the topmost port at `world_m`, or None."""
    for n in reversed(nodes):
        lmap, rmap, _ = port_cache.get(n["id"]) or get_port_world_positions(n, conns)
        for pid, (px, py, _pt) in rmap.items():
            if check_collision_point_circle(world_m, Vector2(px, py), hit_r):
                return (n["id"], pid, "right")
        for pid, (px, py, _pt) in lmap.items():
            if check_collision_point_circle(world_m, Vector2(px, py), hit_r):
                return (n["id"], pid, "left")
    return None


def _hit_test_edge(
    conns: List[Dict[str, Any]],
    port_cache: Dict[str, PortCacheEntry],
    world_m: Vector2,
    zoom: float,
) -> Optional[str]:
    """Return closest connection ID within Bezier hit threshold, or None."""
    hit_edge: Optional[str] = None
    best_d = 9.0 / max(0.35, zoom)
    for c in conns:
        frm_e = port_cache.get(c.get("from_node") or "")
        to_e = port_cache.get(c.get("to_node") or "")
        if frm_e is None or to_e is None:
            continue
        fp, tp = c.get("from_port", ""), c.get("to_port", "")
        if fp not in frm_e[1] or tp not in to_e[0]:
            continue
        fx, fy, _ = frm_e[1][fp]
        tx, ty, _ = to_e[0][tp]
        d = _sample_bezier_distance(world_m, Vector2(fx, fy), Vector2(tx, ty))
        if d <= best_d:
            best_d = d
            hit_edge = c["id"]
    return hit_edge


def hit_test_node_card(
    world_pt: Vector2,
    nodes: List[Dict[str, Any]],
    node_sizes: Optional[Dict[str, Tuple[float, float]]] = None,
) -> Optional[Dict[str, Any]]:
    """Return the topmost node card containing `world_pt`, or None."""
    for n in reversed(nodes):
        g = n.get("gui") or {}
        nx = float(g.get("x", 0.0))
        ny = float(g.get("y", 0.0))
        nid = str(n.get("id", ""))
        if node_sizes is not None and nid in node_sizes:
            nw, nh = node_sizes[nid]
        else:
            nw = float(g.get("width", CARD_DEFAULT_WIDTH))
            nh = float(g.get("height", 120.0))
        if check_collision_point_rec(
            world_pt, Rectangle(nx, ny, float(nw), float(nh))
        ):
            return n
    return None
