"""World-space hit-testing helpers for ports, edges, node cards, and link previews."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from pyray import (
    Rectangle,
    Vector2,
    check_collision_point_circle,
    check_collision_point_rec,
)

from .constants import CARD_DEFAULT_WIDTH
from .gui_canvas import PortCacheEntry, _sample_bezier_distance
from .ports_and_validation import get_port_world_positions, validate_connection

__all__ = [
    "_find_hover_link_target",
    "_hit_test_port",
    "_hit_test_edge",
    "hit_test_node_card",
]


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
