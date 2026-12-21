"""Camera math, stage-square CRUD, and file-pair color assignment for `nodes_system`."""

from __future__ import annotations

import math
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

from .constants import (
    FILE_PAIR_PALETTE,
    FIT_MAX_ZOOM,
    MAX_ZOOM,
    MIN_ZOOM,
    STAGE_TITLE_HEIGHT,
    TOOLBAR_HEIGHT,
)
from .ports_and_validation import compute_node_render_size


def clamp_zoom(
    zoom: float, min_z: float = MIN_ZOOM, max_z: float = MAX_ZOOM
) -> float:
    """Clamp camera zoom factor into `[min_z, max_z]`."""
    return max(min_z, min(max_z, float(zoom)))


def apply_cursor_anchored_zoom(
    cam_x: float,
    cam_y: float,
    cam_zoom: float,
    new_zoom: float,
    anchor_screen_x: float,
    anchor_screen_y: float,
) -> Tuple[float, float, float]:
    """Zoom keeping the world point under `(anchor_screen_x, anchor_screen_y)` fixed.

    Assumes `camera.offset == Vector2(0.0, 0.0)` so `screen = (world - target) * zoom`.
    """
    old_zoom = clamp_zoom(cam_zoom)
    target_zoom = clamp_zoom(new_zoom)
    if abs(target_zoom - old_zoom) < 1e-9:
        return cam_x, cam_y, old_zoom

    world_x = cam_x + anchor_screen_x / old_zoom
    world_y = cam_y + anchor_screen_y / old_zoom
    new_cam_x = world_x - anchor_screen_x / target_zoom
    new_cam_y = world_y - anchor_screen_y / target_zoom
    return new_cam_x, new_cam_y, target_zoom


def _resolve_node_size(
    node: Dict[str, Any],
    node_sizes: Optional[Dict[str, Tuple[float, float]]] = None,
) -> Tuple[float, float]:
    """Return `(width, height)` for `node` from `node_sizes` or `node['gui']` defaults."""
    g = node.get("gui") or {}
    nid = str(node.get("id", ""))
    if node_sizes is not None and nid in node_sizes:
        w, h = node_sizes[nid]
        return float(w), float(h)
    return float(g.get("width", 260.0)), float(g.get("height", 120.0))


def compute_fit_camera(
    nodes: List[Dict[str, Any]],
    viewport_w: float,
    viewport_h: float,
    toolbar_h: float = TOOLBAR_HEIGHT,
    padding: float = 48.0,
    stages: Optional[List[Dict[str, Any]]] = None,
    node_sizes: Optional[Dict[str, Tuple[float, float]]] = None,
) -> Tuple[float, float, float]:
    """Return `(cam_x, cam_y, zoom)` fitting all nodes (and optional stages) below toolbar."""
    avail_w = max(100.0, float(viewport_w))
    avail_h = max(100.0, float(viewport_h) - float(toolbar_h))
    stage_list = stages or []
    if not nodes and not stage_list:
        return 0.0, -float(toolbar_h), 1.0

    min_x = float("inf")
    min_y = float("inf")
    max_x = float("-inf")
    max_y = float("-inf")
    for n in nodes:
        g = n.get("gui") or {}
        nx = float(g.get("x", 0.0))
        ny = float(g.get("y", 0.0))
        nw, nh = _resolve_node_size(n, node_sizes)
        min_x = min(min_x, nx)
        min_y = min(min_y, ny)
        max_x = max(max_x, nx + nw)
        max_y = max(max_y, ny + nh)
    for st in stage_list:
        sx = float(st.get("x", 0.0))
        sy = float(st.get("y", 0.0))
        sw = float(st.get("width", 420.0))
        sh = float(st.get("height", 320.0))
        min_x = min(min_x, sx)
        min_y = min(min_y, sy)
        max_x = max(max_x, sx + sw)
        max_y = max(max_y, sy + sh)

    bbox_w = max(1.0, max_x - min_x)
    bbox_h = max(1.0, max_y - min_y)
    inner_w = max(40.0, avail_w - 2.0 * padding)
    inner_h = max(40.0, avail_h - 2.0 * padding)
    zoom = clamp_zoom(min(inner_w / bbox_w, inner_h / bbox_h), MIN_ZOOM, FIT_MAX_ZOOM)

    center_wx = (min_x + max_x) * 0.5
    center_wy = (min_y + max_y) * 0.5
    screen_cx = avail_w * 0.5
    screen_cy = float(toolbar_h) + avail_h * 0.5

    cam_x = center_wx - screen_cx / zoom
    cam_y = center_wy - screen_cy / zoom
    return cam_x, cam_y, zoom


def sync_stage_membership(
    data: Dict[str, Any],
    node_sizes: Optional[Dict[str, Tuple[float, float]]] = None,
) -> None:
    """Assign each node's `stage` from spatial center containment inside `stages`."""
    stages = data.get("stages", [])
    for n in data.get("nodes", []):
        g = n.get("gui") or {}
        nw, nh = _resolve_node_size(n, node_sizes)
        cx = float(g.get("x", 0.0)) + nw * 0.5
        cy = float(g.get("y", 0.0)) + nh * 0.5
        matches: List[Tuple[float, int, str]] = []
        for st in stages:
            sx = float(st.get("x", 0.0))
            sy = float(st.get("y", 0.0))
            sw = float(st.get("width", 0.0))
            sh = float(st.get("height", 0.0))
            if sx <= cx <= sx + sw and sy <= cy <= sy + sh:
                area = max(1.0, sw * sh)
                order = int(st.get("order", 0))
                sid = str(st.get("id", ""))
                matches.append((area, -order, sid))
        if matches:
            matches.sort()
            n["stage"] = matches[0][2]
        else:
            n["stage"] = None


def add_stage(
    data: Dict[str, Any],
    name: Optional[str] = None,
    x: float = 0.0,
    y: float = 0.0,
    width: float = 420.0,
    height: float = 320.0,
    color: Optional[str] = None,
) -> Dict[str, Any]:
    """Create a new stage box in `data['stages']` and refresh stage membership."""
    stages = data.setdefault("stages", [])
    next_order = max([int(s.get("order", 0)) for s in stages], default=0) + 1
    existing_ids = {s.get("id", "") for s in stages}
    idx = next_order
    while f"stage_{idx:02d}" in existing_ids:
        idx += 1
    sid = f"stage_{idx:02d}"
    stage_name = (name or "").strip() or f"Stage {next_order}"
    chosen_color = color or FILE_PAIR_PALETTE[(next_order - 1) % len(FILE_PAIR_PALETTE)]
    st = {
        "id": sid,
        "name": stage_name,
        "order": next_order,
        "x": round(float(x), 2),
        "y": round(float(y), 2),
        "width": round(max(220.0, float(width)), 2),
        "height": round(max(140.0, float(height)), 2),
        "color": chosen_color,
    }
    stages.append(st)
    sync_stage_membership(data)
    return st


def rename_stage(data: Dict[str, Any], stage_id: str, new_name: str) -> bool:
    """Rename a stage by `stage_id`; returns `True` if found and updated."""
    clean = new_name.strip()
    if not clean:
        return False
    for st in data.get("stages", []):
        if st.get("id") == stage_id:
            st["name"] = clean
            return True
    return False


def delete_stage(data: Dict[str, Any], stage_id: str) -> bool:
    """Remove a stage by `stage_id`, clear references, and resync membership."""
    stages = data.get("stages", [])
    before = len(stages)
    data["stages"] = [s for s in stages if s.get("id") != stage_id]
    if len(data["stages"]) == before:
        return False
    for n in data.get("nodes", []):
        if n.get("stage") == stage_id:
            n["stage"] = None
    sync_stage_membership(data)
    return True


def move_stage(
    data: Dict[str, Any],
    stage_id: str,
    dx: float,
    dy: float,
    move_enclosed_nodes: bool = True,
) -> bool:
    """Translate a stage by `(dx, dy)` and optionally move its enclosed nodes."""
    target = None
    for st in data.get("stages", []):
        if st.get("id") == stage_id:
            target = st
            break
    if target is None:
        return False
    target["x"] = round(float(target.get("x", 0.0)) + dx, 2)
    target["y"] = round(float(target.get("y", 0.0)) + dy, 2)
    if move_enclosed_nodes:
        for n in data.get("nodes", []):
            if n.get("stage") == stage_id:
                g = n.setdefault("gui", {})
                g["x"] = round(float(g.get("x", 0.0)) + dx, 2)
                g["y"] = round(float(g.get("y", 0.0)) + dy, 2)
    else:
        sync_stage_membership(data)
    return True


def resize_stage(
    data: Dict[str, Any],
    stage_id: str,
    new_width: float,
    new_height: float,
    min_w: float = 220.0,
    min_h: float = 140.0,
) -> bool:
    """Resize a stage box clamped to `(min_w, min_h)` and resync membership."""
    for st in data.get("stages", []):
        if st.get("id") == stage_id:
            st["width"] = round(max(min_w, float(new_width)), 2)
            st["height"] = round(max(min_h, float(new_height)), 2)
            sync_stage_membership(data)
            return True
    return False


def assign_file_pair_color(
    data: Dict[str, Any], pair_name: str, color_hex: Optional[str] = None
) -> str:
    """Assign (or auto-pick) a palette color for `pair_name` across `ui_state` and nodes."""
    ui_state = data.setdefault("ui_state", {})
    color_codes = ui_state.setdefault("color_codes", {})
    pair_colors = color_codes.setdefault("file_pairs", {})
    if color_hex:
        chosen = color_hex
    elif pair_name in pair_colors:
        chosen = pair_colors[pair_name]
    else:
        used = {v.upper() for v in pair_colors.values()}
        chosen = next(
            (c for c in FILE_PAIR_PALETTE if c.upper() not in used),
            FILE_PAIR_PALETTE[len(pair_colors) % len(FILE_PAIR_PALETTE)],
        )
    pair_colors[pair_name] = chosen
    for n in data.get("nodes", []):
        if n.get("file_pair") == pair_name:
            n.setdefault("gui", {})["color_key"] = pair_name
    return chosen


_DEFAULT_PAIR_STAGE_MAP = {
    "settings": "stage_01_config",
    "assets": "stage_02_assets",
    "utils": "stage_03_utils",
    "entities": "stage_04_entities",
    "arena": "stage_05_arena",
    "register_types": "stage_06_bootstrap",
}


def _resolve_orphan_stage_id(
    node: Dict[str, Any],
    valid_stage_ids: set[str],
    pair_to_stage: Dict[str, str],
    stages: List[Dict[str, Any]],
) -> Optional[str]:
    """Find the best matching stage id for an orphan node by `file_pair`."""
    fp = str(node.get("file_pair") or "").strip()
    if fp:
        default_sid = _DEFAULT_PAIR_STAGE_MAP.get(fp)
        if default_sid and default_sid in valid_stage_ids:
            return default_sid
        if fp in pair_to_stage and pair_to_stage[fp] in valid_stage_ids:
            return pair_to_stage[fp]
        fp_low = fp.lower()
        for st in stages:
            sid = str(st.get("id", ""))
            sname = str(st.get("name", ""))
            if fp_low in sid.lower() or fp_low in sname.lower():
                return sid
    return None


def _partition_balanced_columns(
    items: List[Tuple[int, Dict[str, Any], bool]],
    heights: List[float],
    node_gap_y: float,
    max_col_height: float,
) -> List[List[Tuple[int, Dict[str, Any], bool]]]:
    """Split a contiguous list of nodes into balanced columns under `max_col_height`."""
    count = len(items)
    if count <= 1:
        return [items] if items else []
    total_h = sum(heights) + max(0, count - 1) * node_gap_y
    if total_h <= max_col_height:
        return [items]

    pref: List[float] = [0.0]
    for h in heights:
        pref.append(pref[-1] + h)

    def slice_h(i: int, j: int) -> float:
        return (pref[j] - pref[i]) + max(0, j - i - 1) * node_gap_y

    def solve_k(num_cols: int) -> Tuple[float, List[int]]:
        inf = float("inf")
        dp = [[inf] * (count + 1) for _ in range(num_cols + 1)]
        split = [[0] * (count + 1) for _ in range(num_cols + 1)]
        dp[0][0] = 0.0
        for c in range(1, num_cols + 1):
            for j in range(c, count + 1):
                best_val = inf
                best_i = c - 1
                for i in range(c - 1, j):
                    cur = max(dp[c - 1][i], slice_h(i, j))
                    if cur < best_val:
                        best_val = cur
                        best_i = i
                dp[c][j] = best_val
                split[c][j] = best_i
        bounds = [count]
        cur_j = count
        for c in range(num_cols, 0, -1):
            cur_j = split[c][cur_j]
            bounds.append(cur_j)
        bounds.reverse()
        return dp[num_cols][count], bounds

    num_cols = min(count, max(2, int(math.ceil(total_h / max(1.0, max_col_height)))))
    best_max, best_bounds = solve_k(num_cols)
    max_single = max(heights)
    while best_max > max_col_height and num_cols < count and max_single <= max_col_height:
        num_cols += 1
        cand_max, cand_bounds = solve_k(num_cols)
        if cand_max < best_max:
            best_max = cand_max
            best_bounds = cand_bounds
        if best_max <= max_col_height:
            break

    return [
        items[best_bounds[idx] : best_bounds[idx + 1]]
        for idx in range(len(best_bounds) - 1)
    ]


def _rects_overlap(
    ax: float,
    ay: float,
    aw: float,
    ah: float,
    bx: float,
    by: float,
    bw: float,
    bh: float,
) -> bool:
    """Return True when two axis-aligned rectangles strictly overlap."""
    return ax < bx + bw and ax + aw > bx and ay < by + bh and ay + ah > by


def ensure_non_overlapping_layout(
    data: Dict[str, Any],
    node_sizes: Optional[Dict[str, Tuple[float, float]]] = None,
    reattach_orphans: bool = False,
    pad_x: float = 28.0,
    pad_y: float = 22.0,
    stage_gap_x: float = 48.0,
    node_gap_y: float = 20.0,
    col_gap_x: float = 36.0,
    max_col_height: float = 2600.0,
) -> None:
    """Reflow stage columns and stage boxes so no nodes or stages overlap.

    Never mutates `node['gui']['width']` or `node['gui']['height']`.
    """
    nodes = data.get("nodes", [])
    stages = data.get("stages", [])
    conns = data.get("connections", [])

    resolved_sizes: Dict[str, Tuple[float, float]] = {}
    for n in nodes:
        nid = str(n.get("id", ""))
        if node_sizes is not None and nid in node_sizes:
            w, h = node_sizes[nid]
            resolved_sizes[nid] = (float(w), float(h))
        else:
            rw, rh = compute_node_render_size(n, conns)
            resolved_sizes[nid] = (float(rw), float(rh))

    sorted_stages = sorted(
        stages,
        key=lambda st: (int(st.get("order", 0)), str(st.get("id", ""))),
    )
    valid_stage_ids = {str(st.get("id", "")) for st in sorted_stages if st.get("id")}

    pair_counts: Dict[str, Counter[str]] = {}
    for n in nodes:
        sid = n.get("stage")
        fp = str(n.get("file_pair") or "").strip()
        if sid in valid_stage_ids and fp:
            pair_counts.setdefault(fp, Counter())[str(sid)] += 1
    pair_to_stage = {
        fp: cnt.most_common(1)[0][0] for fp, cnt in pair_counts.items() if cnt
    }

    stage_members: Dict[str, List[Tuple[int, Dict[str, Any], bool]]] = {
        sid: [] for sid in valid_stage_ids
    }
    ungrouped: List[Tuple[int, Dict[str, Any]]] = []

    for idx, n in enumerate(nodes):
        cur_sid = n.get("stage")
        if cur_sid in valid_stage_ids:
            stage_members[str(cur_sid)].append((idx, n, False))
        elif reattach_orphans:
            target_sid = _resolve_orphan_stage_id(
                n, valid_stage_ids, pair_to_stage, sorted_stages
            )
            if target_sid is not None and target_sid in stage_members:
                n["stage"] = target_sid
                stage_members[target_sid].append((idx, n, True))
            else:
                ungrouped.append((idx, n))
        else:
            ungrouped.append((idx, n))

    col_split_thresh = max(80.0, float(col_gap_x) * 2.0)
    running_min_x = 0.0

    for s_idx, st in enumerate(sorted_stages):
        sid = str(st.get("id", ""))
        members = stage_members.get(sid, [])

        if reattach_orphans:
            st_x = round(float(st.get("x", 32.0)), 2) if s_idx == 0 else running_min_x
            st_y = 20.0
        else:
            raw_x = round(float(st.get("x", 32.0)), 2)
            st_x = raw_x if s_idx == 0 else round(max(raw_x, running_min_x), 2)
            st_y = round(float(st.get("y", 20.0)), 2)

        if not members:
            st_w = round(max(220.0, float(st.get("width", 420.0))), 2)
            st_h = round(max(140.0, float(st.get("height", 320.0))), 2)
            st["x"] = st_x
            st["y"] = st_y
            st["width"] = st_w
            st["height"] = st_h
            running_min_x = math.ceil((st_x + st_w + stage_gap_x) * 100.0) / 100.0
            continue

        existing = [m for m in members if not m[2]]
        reattached = [m for m in members if m[2]]

        if existing:
            existing_sorted_x = sorted(
                existing,
                key=lambda m: float((m[1].get("gui") or {}).get("x", 0.0)),
            )
            cols: List[List[Tuple[int, Dict[str, Any], bool]]] = []
            col_anchors: List[float] = []
            for item in existing_sorted_x:
                nx = float((item[1].get("gui") or {}).get("x", 0.0))
                if not cols or (nx - col_anchors[-1]) > col_split_thresh:
                    cols.append([item])
                    col_anchors.append(nx)
                else:
                    cols[-1].append(item)
            for item in reattached:
                if len(cols) == 1:
                    cols[0].append(item)
                else:
                    nx = float((item[1].get("gui") or {}).get("x", 0.0))
                    best_c = min(
                        range(len(col_anchors)),
                        key=lambda ci: abs(nx - col_anchors[ci]),
                    )
                    cols[best_c].append(item)
        else:
            cols = [list(members)]

        for ci in range(len(cols)):
            if reattach_orphans:
                cols[ci].sort(key=lambda m: m[0])
            else:
                cols[ci].sort(
                    key=lambda m: (
                        float((m[1].get("gui") or {}).get("y", 0.0)),
                        m[0],
                    )
                )

        if len(cols) == 1:
            single_heights = [
                resolved_sizes[str(m[1].get("id", ""))][1] for m in cols[0]
            ]
            cols = _partition_balanced_columns(
                cols[0], single_heights, node_gap_y, max_col_height
            )

        cur_x = st_x + pad_x
        max_right = st_x + pad_x
        max_bottom = st_y + STAGE_TITLE_HEIGHT + pad_y
        for col in cols:
            col_w = max(
                resolved_sizes[str(m[1].get("id", ""))][0] for m in col
            )
            cur_y = st_y + STAGE_TITLE_HEIGHT + pad_y
            for _, node, _ in col:
                nid = str(node.get("id", ""))
                nw, nh = resolved_sizes[nid]
                g = node.get("gui")
                if not isinstance(g, dict):
                    g = {}
                    node["gui"] = g
                nx_val = round(cur_x, 2)
                ny_val = round(cur_y, 2)
                g["x"] = nx_val
                g["y"] = ny_val
                node["stage"] = sid
                max_right = max(max_right, nx_val + nw)
                max_bottom = max(max_bottom, ny_val + nh)
                cur_y += nh + node_gap_y
            cur_x += col_w + col_gap_x

        st_w = max(220.0, math.ceil((max_right + pad_x - st_x) * 100.0) / 100.0)
        st_h = max(140.0, math.ceil((max_bottom + pad_y - st_y) * 100.0) / 100.0)
        st["x"] = st_x
        st["y"] = st_y
        st["width"] = st_w
        st["height"] = st_h
        running_min_x = math.ceil((st_x + st_w + stage_gap_x) * 100.0) / 100.0

    # Keep ungrouped nodes clear of stage boxes and each other without hijacking them
    occupied_boxes: List[Tuple[float, float, float, float]] = [
        (
            float(st.get("x", 0.0)),
            float(st.get("y", 0.0)),
            float(st.get("width", 0.0)),
            float(st.get("height", 0.0)),
        )
        for st in sorted_stages
    ]
    for _, node in ungrouped:
        nid = str(node.get("id", ""))
        nw, nh = resolved_sizes[nid]
        g = node.get("gui")
        if not isinstance(g, dict):
            g = {}
            node["gui"] = g
        nx = round(float(g.get("x", 0.0)), 2)
        ny = round(float(g.get("y", 0.0)), 2)
        while True:
            blocker = next(
                (
                    b
                    for b in occupied_boxes
                    if _rects_overlap(nx, ny, nw, nh, b[0], b[1], b[2], b[3])
                ),
                None,
            )
            if blocker is None:
                break
            ny = math.ceil((blocker[1] + blocker[3] + node_gap_y) * 100.0) / 100.0
        g["x"] = nx
        g["y"] = ny
        occupied_boxes.append((nx, ny, nw, nh))

    sync_stage_membership(data, node_sizes=resolved_sizes)


__all__ = [
    "clamp_zoom",
    "apply_cursor_anchored_zoom",
    "compute_fit_camera",
    "sync_stage_membership",
    "ensure_non_overlapping_layout",
    "add_stage",
    "rename_stage",
    "delete_stage",
    "move_stage",
    "resize_stage",
    "assign_file_pair_color",
]
