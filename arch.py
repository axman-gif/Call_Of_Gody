#!/usr/bin/env python3
"""Call_Of_Gody Architecture Map GUI & Headless CLI (`arch.py`).

Interactive ComfyUI-style node-graph editor (via `from pyray import *`) and
headless read-only CLI (`--command`/`--commands`/`--comand`, `--diff`) backed by
`arch_map.json`.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import struct as _struct
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from pyray import *

ROOT_DIR = Path(__file__).resolve().parent
DEFAULT_MAP_PATH = ROOT_DIR / "arch_map.json"

TOOLBAR_HEIGHT = 44.0
MIN_ZOOM = 0.15
MAX_ZOOM = 3.0
FIT_MAX_ZOOM = 2.0
PORT_RADIUS = 6.0
PORT_HIT_RADIUS = 11.0
HEADER_HEIGHT = 28.0
PORT_ROW_HEIGHT = 20.0
NODE_PAD_X = 12.0


# =============================================================================
# Atomic Persistence & Pure Math / Graph Helpers
# =============================================================================


def load_arch_map(json_path: Path = DEFAULT_MAP_PATH) -> Dict[str, Any]:
    with open(json_path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_arch_map_atomic(
    data: Dict[str, Any], json_path: Path = DEFAULT_MAP_PATH
) -> None:
    """Atomically write `arch_map.json` in UTF-8 with indent=2 + trailing newline."""
    json_path = Path(json_path)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Optional[str] = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(json_path.parent),
            prefix=f".{json_path.stem}_",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp_path = tmp.name
            json.dump(data, tmp, indent=2, ensure_ascii=False)
            tmp.write("\n")
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp_path, str(json_path))
        tmp_path = None
    finally:
        if tmp_path is not None and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def clamp_zoom(zoom: float, min_z: float = MIN_ZOOM, max_z: float = MAX_ZOOM) -> float:
    return max(min_z, min(max_z, float(zoom)))


def apply_cursor_anchored_zoom(
    cam_x: float,
    cam_y: float,
    cam_zoom: float,
    new_zoom: float,
    anchor_screen_x: float,
    anchor_screen_y: float,
) -> Tuple[float, float, float]:
    """Zoom keeping the world point under (anchor_screen_x, anchor_screen_y) fixed.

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


def compute_fit_camera(
    nodes: List[Dict[str, Any]],
    viewport_w: float,
    viewport_h: float,
    toolbar_h: float = TOOLBAR_HEIGHT,
    padding: float = 48.0,
) -> Tuple[float, float, float]:
    """Return `(cam_x, cam_y, zoom)` fitting all nodes inside canvas below toolbar."""
    avail_w = max(100.0, float(viewport_w))
    avail_h = max(100.0, float(viewport_h) - float(toolbar_h))
    if not nodes:
        return 0.0, -float(toolbar_h), 1.0

    min_x = float("inf")
    min_y = float("inf")
    max_x = float("-inf")
    max_y = float("-inf")
    for n in nodes:
        g = n.get("gui", {})
        nx = float(g.get("x", 0.0))
        ny = float(g.get("y", 0.0))
        nw = float(g.get("width", 260.0))
        nh = float(g.get("height", 120.0))
        min_x = min(min_x, nx)
        min_y = min(min_y, ny)
        max_x = max(max_x, nx + nw)
        max_y = max(max_y, ny + nh)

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


def resolve_node_ports(
    node: Dict[str, Any], connections: List[Dict[str, Any]]
) -> Tuple[List[Dict[str, str]], List[Dict[str, str]]]:
    """Resolve left (input) and right (output/member) ports per SPEC §3.3."""
    nid = node["id"]
    left_ports: List[Dict[str, str]] = []
    left_seen: Set[str] = set()

    for p in node.get("parameters", []):
        pname = p["name"]
        if pname not in left_seen:
            left_seen.add(pname)
            left_ports.append(
                {"id": pname, "label": f"{pname}: {p['type']}", "type": p["type"]}
            )

    if "callee" not in left_seen:
        left_seen.add("callee")
        left_ports.append({"id": "callee", "label": "callee", "type": "void"})

    for c in connections:
        if c.get("to_node") == nid:
            tp = c.get("to_port", "")
            if tp and tp not in left_seen:
                left_seen.add(tp)
                dtype = c.get("data_type", "void")
                left_ports.append({"id": tp, "label": tp, "type": dtype})

    right_ports: List[Dict[str, str]] = []
    right_seen: Set[str] = set()

    ret_type = node.get("return_type")
    if ret_type is not None:
        right_seen.add("return")
        right_ports.append(
            {"id": "return", "label": f"return: {ret_type}", "type": str(ret_type)}
        )

    for m in node.get("members", []):
        mname = m["name"]
        if mname not in right_seen:
            right_seen.add(mname)
            right_ports.append(
                {"id": mname, "label": f"{mname}: {m['type']}", "type": m["type"]}
            )

    for cont in node.get("containers", []):
        cname = cont["name"]
        if cname not in right_seen:
            right_seen.add(cname)
            right_ports.append(
                {
                    "id": cname,
                    "label": f"{cname}: {cont['container_type']}",
                    "type": "container",
                }
            )

    if "symbol" not in right_seen:
        right_seen.add("symbol")
        right_ports.append(
            {
                "id": "symbol",
                "label": "symbol",
                "type": str(ret_type or node.get("kind", "void")),
            }
        )

    for c in connections:
        if c.get("from_node") == nid:
            fp = c.get("from_port", "")
            if fp and fp not in right_seen:
                right_seen.add(fp)
                dtype = c.get("data_type", "void")
                right_ports.append({"id": fp, "label": fp, "type": dtype})

    return left_ports, right_ports


def compute_node_render_height(
    node: Dict[str, Any], left_ports: List[Dict[str, str]], right_ports: List[Dict[str, str]]
) -> float:
    base_h = float(node.get("gui", {}).get("height", 120.0))
    if node.get("gui", {}).get("collapsed", False):
        return HEADER_HEIGHT + 8.0
    n_rows = max(len(left_ports), len(right_ports), 1)
    cont_count = len(node.get("containers", []))
    pill_rows = (cont_count + 1) // 2 if cont_count > 0 else 0
    needed = HEADER_HEIGHT + 16.0 + n_rows * PORT_ROW_HEIGHT + pill_rows * 24.0 + 10.0
    return max(base_h, needed)


def get_port_world_positions(
    node: Dict[str, Any], connections: List[Dict[str, Any]]
) -> Tuple[Dict[str, Tuple[float, float, str]], Dict[str, Tuple[float, float, str]], float]:
    """Return `(left_pos_map, right_pos_map, render_height)` in world coordinates."""
    left_ports, right_ports = resolve_node_ports(node, connections)
    render_h = compute_node_render_height(node, left_ports, right_ports)
    g = node.get("gui", {})
    nx = float(g.get("x", 0.0))
    ny = float(g.get("y", 0.0))
    nw = float(g.get("width", 260.0))

    left_map: Dict[str, Tuple[float, float, str]] = {}
    right_map: Dict[str, Tuple[float, float, str]] = {}

    if g.get("collapsed", False):
        cy = ny + render_h * 0.5
        for p in left_ports:
            left_map[p["id"]] = (nx, cy, p["type"])
        for p in right_ports:
            right_map[p["id"]] = (nx + nw, cy, p["type"])
        return left_map, right_map, render_h

    start_y = ny + HEADER_HEIGHT + 16.0
    for idx, p in enumerate(left_ports):
        left_map[p["id"]] = (nx, start_y + idx * PORT_ROW_HEIGHT, p["type"])
    for idx, p in enumerate(right_ports):
        right_map[p["id"]] = (nx + nw, start_y + idx * PORT_ROW_HEIGHT, p["type"])

    return left_map, right_map, render_h


def create_manual_connection(
    data: Dict[str, Any],
    from_node: str,
    from_port: str,
    from_side: str,
    to_node: str,
    to_port: str,
    to_side: str,
) -> Optional[Dict[str, Any]]:
    """Create a directed manual edge normalized from output (`right`) to input (`left`)."""
    if from_node == to_node and from_port == to_port and from_side == to_side:
        return None
    if from_side == to_side:
        return None
    if from_side == "left" and to_side == "right":
        from_node, to_node = to_node, from_node
        from_port, to_port = to_port, from_port

    nodes_by_id = {n["id"]: n for n in data.get("nodes", [])}
    if from_node not in nodes_by_id or to_node not in nodes_by_id:
        return None

    for existing in data.get("connections", []):
        if (
            existing.get("from_node") == from_node
            and existing.get("from_port") == from_port
            and existing.get("to_node") == to_node
            and existing.get("to_port") == to_port
        ):
            return None

    conns = data.setdefault("connections", [])
    left_p, right_p = resolve_node_ports(nodes_by_id[from_node], conns)
    src_type = "void"
    for p in right_p:
        if p["id"] == from_port:
            src_type = p["type"]
            break
    if src_type == "void":
        to_left, _ = resolve_node_ports(nodes_by_id[to_node], conns)
        for p in to_left:
            if p["id"] == to_port and p["type"] != "void":
                src_type = p["type"]
                break

    relation = "call" if to_port == "callee" else "param_flow"
    existing_ids = {c.get("id", "") for c in conns}
    idx = len(conns) + 1
    while f"manual_edge_{idx:03d}" in existing_ids:
        idx += 1

    edge = {
        "id": f"manual_edge_{idx:03d}",
        "from_node": from_node,
        "from_port": from_port,
        "to_node": to_node,
        "to_port": to_port,
        "data_type": src_type,
        "relation": relation,
        "highlighted": False,
        "manual": True,
    }
    conns.append(edge)
    return edge


def delete_connection(data: Dict[str, Any], edge_id: str) -> bool:
    conns = data.get("connections", [])
    before = len(conns)
    data["connections"] = [c for c in conns if c.get("id") != edge_id]
    return len(data["connections"]) < before


def apply_selection_highlight(
    data: Dict[str, Any],
    selected_node_id: Optional[str],
    selected_edge_id: Optional[str],
) -> None:
    ui_state = data.setdefault("ui_state", {})
    mode = ui_state.get("highlight_mode", "keep")
    conns = data.get("connections", [])
    if mode != "keep" or (selected_node_id is None and selected_edge_id is None):
        for c in conns:
            c["highlighted"] = False
        return

    for c in conns:
        if selected_edge_id is not None:
            c["highlighted"] = c.get("id") == selected_edge_id
        elif selected_node_id is not None:
            c["highlighted"] = (
                c.get("from_node") == selected_node_id
                or c.get("to_node") == selected_node_id
            )


def toggle_highlight_mode(
    data: Dict[str, Any],
    selected_node_id: Optional[str] = None,
    selected_edge_id: Optional[str] = None,
) -> str:
    ui_state = data.setdefault("ui_state", {})
    current = ui_state.get("highlight_mode", "keep")
    new_mode = "off" if current == "keep" else "keep"
    ui_state["highlight_mode"] = new_mode
    if selected_node_id is None:
        selected_node_id = ui_state.get("selected_node_id")
    apply_selection_highlight(data, selected_node_id, selected_edge_id)
    return new_mode


# =============================================================================
# Color Helpers
# =============================================================================


def hex_to_color(hex_str: str, alpha: int = 255) -> Color:
    s = (hex_str or "#8892A0").strip().lstrip("#")
    if len(s) == 6:
        r = int(s[0:2], 16)
        g = int(s[2:4], 16)
        b = int(s[4:6], 16)
        return Color(r, g, b, alpha)
    if len(s) == 8:
        r = int(s[0:2], 16)
        g = int(s[2:4], 16)
        b = int(s[4:6], 16)
        a = int(s[6:8], 16)
        return Color(r, g, b, min(alpha, a))
    return Color(136, 146, 160, alpha)


def type_to_color(
    data_type: str, color_codes: Dict[str, Any], alpha: int = 255
) -> Color:
    types_map = color_codes.get("types", {})
    dt = (data_type or "").strip()
    if dt in types_map:
        return hex_to_color(types_map[dt], alpha)
    if dt.startswith("Ref<"):
        return hex_to_color(types_map.get("Ref<T>", "#B5179E"), alpha)
    if (
        dt.startswith("std::vector")
        or dt.startswith("std::unordered_map")
        or dt.startswith("std::bitset")
        or "[" in dt
        or dt == "container"
    ):
        return hex_to_color(types_map.get("container", "#FFB703"), alpha)
    if "Action" in dt:
        return hex_to_color(types_map.get("enum", "#FB8500"), alpha)
    stripped = re.sub(r"\bconst\b", "", dt).replace("&", "").replace("*", "").strip()
    if stripped in types_map:
        return hex_to_color(types_map[stripped], alpha)
    return Color(165, 178, 200, alpha)


# =============================================================================
# Cross-Platform System Font Discovery & TTF/OTF Name Parsing
# =============================================================================


def _decode_sfnt_name(raw: bytes, platform_id: int) -> str:
    if platform_id in (0, 3):
        return raw.decode("utf-16-be", errors="ignore").strip("\x00").strip()
    return raw.decode("latin-1", errors="ignore").strip("\x00").strip()


def _parse_sfnt_names_from_bytes(buf: bytes) -> Tuple[Optional[str], Optional[str]]:
    if len(buf) < 12:
        return None, None
    tag = buf[:4]
    offset = 0
    if tag == b"ttcf":
        if len(buf) < 16:
            return None, None
        num_fonts = _struct.unpack_from(">I", buf, 8)[0]
        if num_fonts < 1:
            return None, None
        offset = _struct.unpack_from(">I", buf, 12)[0]
        if offset + 12 > len(buf):
            return None, None
        tag = buf[offset : offset + 4]

    if tag not in (b"\x00\x01\x00\x00", b"OTTO", b"true", b"typ1"):
        return None, None

    num_tables = _struct.unpack_from(">H", buf, offset + 4)[0]
    name_offset = None
    name_length = None
    for i in range(num_tables):
        rec_off = offset + 12 + i * 16
        if rec_off + 16 > len(buf):
            break
        t_tag = buf[rec_off : rec_off + 4]
        if t_tag == b"name":
            name_offset = _struct.unpack_from(">I", buf, rec_off + 8)[0]
            name_length = _struct.unpack_from(">I", buf, rec_off + 12)[0]
            break

    if name_offset is None or name_length is None or name_offset + 6 > len(buf):
        return None, None

    count = _struct.unpack_from(">H", buf, name_offset + 2)[0]
    str_off = _struct.unpack_from(">H", buf, name_offset + 4)[0]
    storage_base = name_offset + str_off

    names: Dict[Tuple[int, int], str] = {}
    for i in range(count):
        rec = name_offset + 6 + i * 12
        if rec + 12 > len(buf):
            break
        platform_id, _enc_id, _lang_id, name_id, length, str_rel = _struct.unpack_from(
            ">HHHHHH", buf, rec
        )
        if name_id not in (1, 2, 16, 17):
            continue
        start = storage_base + str_rel
        end = start + length
        if end > len(buf) or length <= 0:
            continue
        decoded = _decode_sfnt_name(buf[start:end], platform_id)
        if decoded:
            key = (name_id, 0 if platform_id == 3 else (1 if platform_id == 0 else 2))
            if key not in names:
                names[key] = decoded

    def pick(nid: int) -> Optional[str]:
        for prio in (0, 1, 2):
            if (nid, prio) in names:
                return names[(nid, prio)]
        return None

    family = pick(16) or pick(1)
    style = pick(17) or pick(2)
    return family, style


def _infer_font_from_filename(path: Path) -> Tuple[str, str]:
    stem = path.stem.replace("_", " ").replace("-", " ").strip()
    tokens = stem.split()
    style_words = {
        "Bold",
        "Italic",
        "Oblique",
        "Regular",
        "Light",
        "Medium",
        "Semibold",
        "SemiBold",
        "Black",
        "Thin",
        "Condensed",
    }
    found_styles = [t for t in tokens if t in style_words]
    family_tokens = [t for t in tokens if t not in style_words]
    family = " ".join(family_tokens) if family_tokens else stem or path.stem
    style = " ".join(found_styles) if found_styles else "Regular"
    return family, style


def get_system_font_dirs() -> List[Path]:
    dirs: List[Path] = []
    if sys.platform.startswith("win"):
        windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot")
        if windir:
            dirs.append(Path(windir) / "Fonts")
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            dirs.append(Path(local_app) / "Microsoft" / "Windows" / "Fonts")
    elif sys.platform == "darwin":
        dirs.extend(
            [
                Path("/System/Library/Fonts"),
                Path("/Library/Fonts"),
                Path.home() / "Library" / "Fonts",
            ]
        )
    else:
        dirs.extend(
            [
                Path("/usr/share/fonts"),
                Path("/usr/local/share/fonts"),
                Path.home() / ".local" / "share" / "fonts",
                Path.home() / ".fonts",
            ]
        )
    return [d for d in dirs if d.exists() and d.is_dir()]


def discover_system_fonts(
    extra_dirs: Optional[List[Path]] = None,
) -> List[Dict[str, str]]:
    """Discover `.ttf` and `.otf` system fonts cleanly across Windows/Linux/macOS."""
    search_dirs = list(extra_dirs) if extra_dirs is not None else get_system_font_dirs()
    entries: List[Dict[str, str]] = [
        {"family": "Default", "style": "Regular", "path": ""}
    ]
    seen: Set[Tuple[str, str]] = {("default", "regular")}

    for root in search_dirs:
        if not root.exists():
            continue
        try:
            candidates = sorted(root.rglob("*"))
        except OSError:
            continue
        for fp in candidates:
            if not fp.is_file():
                continue
            if fp.suffix.lower() not in (".ttf", ".otf"):
                continue
            family: Optional[str] = None
            style: Optional[str] = None
            try:
                with open(fp, "rb") as f:
                    header = f.read(131072)
                family, style = _parse_sfnt_names_from_bytes(header)
            except OSError:
                continue
            if not family:
                family, fallback_style = _infer_font_from_filename(fp)
                style = style or fallback_style
            if not style:
                style = "Regular"

            key = (family.lower(), style.lower())
            if key in seen:
                continue
            seen.add(key)
            entries.append({"family": family, "style": style, "path": str(fp)})

    entries[1:] = sorted(
        entries[1:], key=lambda item: (item["family"].lower(), item["style"].lower())
    )
    return entries


def group_fonts_by_family(
    fonts: List[Dict[str, str]],
) -> Dict[str, List[Dict[str, str]]]:
    grouped: Dict[str, List[Dict[str, str]]] = {}
    for item in fonts:
        grouped.setdefault(item["family"], []).append(item)
    return grouped


# =============================================================================
# C++17 Source Scanner & Source-vs-JSON Diff Engine (SPEC §3 & §5.3)
# =============================================================================


def strip_comments_preserve_newlines(src: str) -> str:
    """Strip `//` and `/* */` comments while preserving exact line numbers and literals."""
    out: List[str] = []
    n = len(src)
    i = 0
    while i < n:
        ch = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            out.append("  ")
            i += 2
            while i < n and src[i] != "\n":
                out.append(" ")
                i += 1
        elif ch == "/" and nxt == "*":
            out.append("  ")
            i += 2
            while i < n:
                if src[i] == "*" and i + 1 < n and src[i + 1] == "/":
                    out.append("  ")
                    i += 2
                    break
                out.append("\n" if src[i] == "\n" else " ")
                i += 1
        elif ch == '"':
            out.append(ch)
            i += 1
            while i < n:
                c = src[i]
                out.append(c)
                i += 1
                if c == "\\" and i < n:
                    out.append(src[i])
                    i += 1
                elif c == '"':
                    break
        elif ch == "'" and not (i > 0 and (src[i - 1].isalnum() or src[i - 1] == "_")):
            out.append(ch)
            i += 1
            while i < n:
                c = src[i]
                out.append(c)
                i += 1
                if c == "\\" and i < n:
                    out.append(src[i])
                    i += 1
                elif c == "'":
                    break
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def extract_includes(raw_text: str) -> Tuple[List[str], List[str]]:
    local_incs: List[str] = []
    sys_incs: List[str] = []
    for line in raw_text.splitlines():
        m = re.match(r'^\s*#\s*include\s*([<"])([^>"]+)[>"]', line)
        if not m:
            continue
        delim, path_str = m.group(1), m.group(2).strip()
        if delim == '"':
            if path_str not in local_incs:
                local_incs.append(path_str)
        else:
            if path_str not in sys_incs:
                sys_incs.append(path_str)
    return local_incs, sys_incs


def _blank_preprocessor_lines(clean_text: str) -> str:
    lines = clean_text.splitlines(keepends=True)
    out: List[str] = []
    for line in lines:
        if re.match(r"^\s*#", line):
            nl = "\n" if line.endswith("\n") else ""
            out.append(" " * (len(line) - len(nl)) + nl)
        else:
            out.append(line)
    return "".join(out)


def _line_of_offset(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _find_matching(text: str, open_idx: int, open_ch: str, close_ch: str) -> int:
    depth = 0
    n = len(text)
    i = open_idx
    while i < n:
        c = text[i]
        if c == '"':
            i += 1
            while i < n:
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == '"':
                    i += 1
                    break
                i += 1
            continue
        if c == "'" and not (i > 0 and (text[i - 1].isalnum() or text[i - 1] == "_")):
            i += 1
            while i < n:
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == "'":
                    i += 1
                    break
                i += 1
            continue
        if c == open_ch:
            depth += 1
        elif c == close_ch:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def _split_top_level(text: str, sep: str = ",") -> List[str]:
    parts: List[str] = []
    buf: List[str] = []
    p_depth = 0
    b_depth = 0
    c_depth = 0
    a_depth = 0
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == '"' or (
            ch == "'" and not (i > 0 and (text[i - 1].isalnum() or text[i - 1] == "_"))
        ):
            q = ch
            buf.append(ch)
            i += 1
            while i < n:
                buf.append(text[i])
                if text[i] == "\\" and i + 1 < n:
                    i += 1
                    buf.append(text[i])
                elif text[i] == q:
                    i += 1
                    break
                i += 1
            continue
        if ch == "(":
            p_depth += 1
        elif ch == ")" and p_depth > 0:
            p_depth -= 1
        elif ch == "[":
            b_depth += 1
        elif ch == "]" and b_depth > 0:
            b_depth -= 1
        elif ch == "{":
            c_depth += 1
        elif ch == "}" and c_depth > 0:
            c_depth -= 1
        elif ch == "<" and p_depth == 0 and c_depth == 0:
            a_depth += 1
        elif ch == ">" and a_depth > 0 and p_depth == 0 and c_depth == 0:
            a_depth -= 1

        if (
            ch == sep
            and p_depth == 0
            and b_depth == 0
            and c_depth == 0
            and a_depth == 0
        ):
            parts.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
        i += 1

    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def normalize_cpp_type(raw_type: str) -> str:
    t = " ".join(raw_type.strip().split())
    t = re.sub(r"\bgodot::", "", t)
    t = re.sub(r"\s*<\s*", "<", t)
    t = re.sub(r"\s*>\s*", ">", t)
    t = re.sub(r"\s*,\s*", ", ", t)
    t = re.sub(r"\s*([&*])\s*", r" \1", t)
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r">\s+([&*])", r"> \1", t)
    t = re.sub(r"([&*])\s+([A-Za-z_])", r"\1 \2", t)
    return t


def parse_container_from_type(
    var_name: str, norm_type: str, scope: str
) -> Optional[Dict[str, Any]]:
    m = re.match(r"^std::vector<(.+)>$", norm_type)
    if m:
        return {
            "name": var_name,
            "container_type": "std::vector",
            "element_or_kv_types": [normalize_cpp_type(m.group(1))],
            "capacity": None,
            "scope": scope,
        }
    m = re.match(r"^std::unordered_map<(.+)>$", norm_type)
    if m:
        kv = [normalize_cpp_type(x) for x in _split_top_level(m.group(1), ",")]
        return {
            "name": var_name,
            "container_type": "std::unordered_map",
            "element_or_kv_types": kv,
            "capacity": None,
            "scope": scope,
        }
    m = re.match(r"^std::bitset<(\d+)>$", norm_type)
    if m:
        return {
            "name": var_name,
            "container_type": "std::bitset",
            "element_or_kv_types": ["bool"],
            "capacity": int(m.group(1)),
            "scope": scope,
        }
    m = re.match(r"^(.+?)\s*\[(\d+)\]$", norm_type)
    if m:
        elem = normalize_cpp_type(m.group(1))
        return {
            "name": var_name,
            "container_type": "c_array",
            "element_or_kv_types": [elem],
            "capacity": int(m.group(2)),
            "scope": scope,
        }
    if scope in ("global", "member"):
        m = re.match(r"^Ref<(.+)>$", norm_type)
        if m:
            return {
                "name": var_name,
                "container_type": "Ref",
                "element_or_kv_types": [normalize_cpp_type(m.group(1))],
                "capacity": None,
                "scope": scope,
            }
    return None


def _split_type_and_name(decl: str) -> Tuple[str, str, Optional[str]]:
    """Split `<Type> <name>[N]` into `(norm_type, name, capacity_str_or_none)`."""
    s = " ".join(decl.strip().split())
    arr_m = re.search(r"\[(\d+)\]\s*$", s)
    arr_suffix = ""
    cap_str = None
    if arr_m:
        cap_str = arr_m.group(1)
        arr_suffix = f" [{cap_str}]"
        s = s[: arr_m.start()].strip()

    m = re.search(r"([A-Za-z_~][A-Za-z0-9_]*)\s*$", s)
    if not m:
        return normalize_cpp_type(s + arr_suffix), "", cap_str
    name = m.group(1)
    type_part = s[: m.start()].strip()
    norm = normalize_cpp_type(type_part)
    if arr_suffix:
        norm = f"{norm}{arr_suffix}"
    return norm, name, cap_str


def _parse_parameter_list(param_text: str) -> List[Dict[str, str]]:
    text = param_text.strip()
    if not text or text == "void":
        return []
    params: List[Dict[str, str]] = []
    for raw in _split_top_level(text, ","):
        # Strip default value `= ...`
        eq_idx = -1
        p_depth = 0
        a_depth = 0
        for idx, ch in enumerate(raw):
            if ch == "(":
                p_depth += 1
            elif ch == ")":
                p_depth -= 1
            elif ch == "<":
                a_depth += 1
            elif ch == ">":
                a_depth -= 1
            elif ch == "=" and p_depth == 0 and a_depth == 0:
                eq_idx = idx
                break
        no_def = raw[:eq_idx].strip() if eq_idx != -1 else raw.strip()
        ptype, pname, _ = _split_type_and_name(no_def)
        params.append({"name": pname, "type": ptype})
    return params


def _strip_leading_storage(stmt: str) -> Tuple[str, bool, bool]:
    """Return `(rest, is_extern, is_static)`."""
    s = stmt.strip()
    is_extern = False
    is_static = False
    while True:
        if s.startswith("extern "):
            is_extern = True
            s = s[7:].strip()
        elif s.startswith("static "):
            is_static = True
            s = s[7:].strip()
        elif s.startswith("inline "):
            s = s[7:].strip()
        elif s.startswith("GDE_EXPORT "):
            s = s[11:].strip()
        else:
            break
    s = re.sub(r"\bGDE_EXPORT\b", "", s).strip()
    return s, is_extern, is_static


def _iter_top_level_items(
    text: str, start: int, end: int
) -> List[Tuple[str, int, int, Optional[int]]]:
    """Tokenize declarations/definitions in `[start, end)` preserving offsets.

    Returns list of `(kind, stmt_start, stmt_end, body_open_brace_or_none)`:
    - `"semi"`: ends with `;`, `body_open=None`
    - `"block"`: ends at matching `}` (plus optional `;` if class/struct/enum), `body_open` is `{` idx
    - `"label"`: access specifier (`public:`, `private:`, `protected:`)
    """
    items: List[Tuple[str, int, int, Optional[int]]] = []
    i = start
    cur_start: Optional[int] = None
    p_depth = 0
    b_depth = 0

    while i < end:
        ch = text[i]
        if cur_start is None:
            if ch.isspace():
                i += 1
                continue
            cur_start = i

        if ch == '"':
            i += 1
            while i < end:
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == '"':
                    i += 1
                    break
                i += 1
            continue
        if ch == "'" and not (i > 0 and (text[i - 1].isalnum() or text[i - 1] == "_")):
            i += 1
            while i < end:
                if text[i] == "\\":
                    i += 2
                    continue
                if text[i] == "'":
                    i += 1
                    break
                i += 1
            continue

        if ch == "(":
            p_depth += 1
            i += 1
            continue
        if ch == ")" and p_depth > 0:
            p_depth -= 1
            i += 1
            continue
        if ch == "[":
            b_depth += 1
            i += 1
            continue
        if ch == "]" and b_depth > 0:
            b_depth -= 1
            i += 1
            continue

        if p_depth == 0 and b_depth == 0:
            if ch == ":" and (i + 1 >= end or text[i + 1] != ":"):
                prefix = text[cur_start:i].strip()
                if prefix in ("public", "private", "protected"):
                    items.append(("label", cur_start, i + 1, None))
                    cur_start = None
                    i += 1
                    continue
                # Handle `GDCLASS(Cls, Base)\n\nprivate:` where macro has no `;`
                lbl_m = re.search(r"(?:^|\s)(public|private|protected)\s*$", prefix)
                if lbl_m and "GDCLASS(" in prefix:
                    lbl_start = cur_start + lbl_m.start(1)
                    items.append(("label", lbl_start, i + 1, None))
                    cur_start = None
                    i += 1
                    continue

            if ch == ";" :
                items.append(("semi", cur_start, i + 1, None))
                cur_start = None
                i += 1
                continue

            if ch == "{":
                close_idx = _find_matching(text, i, "{", "}")
                if close_idx == -1:
                    break
                # Check if `= { ... };` initializer or `class/struct/enum { ... };`
                head = text[cur_start:i].strip()
                has_eq = "=" in head and not re.search(r"\boperator\s*=", head)
                after = close_idx + 1
                while after < end and text[after].isspace():
                    after += 1
                if has_eq:
                    # Wait for trailing `;`
                    i = close_idx + 1
                    continue
                if after < end and text[after] == ";":
                    items.append(("block", cur_start, after + 1, i))
                    cur_start = None
                    i = after + 1
                    continue
                items.append(("block", cur_start, close_idx + 1, i))
                cur_start = None
                i = close_idx + 1
                continue

        i += 1

    return items


def _parse_var_stmt(
    stmt: str,
) -> Optional[Tuple[str, str, Optional[str]]]:
    """Parse `Type name [= default];` -> `(norm_type, var_name, default_val)`."""
    s = stmt.rstrip(";").strip()
    eq_idx = -1
    p_depth = 0
    a_depth = 0
    c_depth = 0
    for idx, ch in enumerate(s):
        if ch == "(":
            p_depth += 1
        elif ch == ")":
            p_depth -= 1
        elif ch == "<":
            a_depth += 1
        elif ch == ">":
            a_depth -= 1
        elif ch == "{":
            c_depth += 1
        elif ch == "}":
            c_depth -= 1
        elif ch == "=" and p_depth == 0 and a_depth == 0 and c_depth == 0:
            eq_idx = idx
            break
    default_val: Optional[str] = None
    if eq_idx != -1:
        lhs = s[:eq_idx].strip()
        rhs = " ".join(s[eq_idx + 1 :].strip().split())
        default_val = rhs
    else:
        lhs = s
    norm_type, name, _ = _split_type_and_name(lhs)
    if not name:
        return None
    return norm_type, name, default_val


def _parse_func_header(
    header: str, class_name: Optional[str] = None
) -> Optional[Tuple[str, Optional[str], Optional[str], List[Dict[str, str]]]]:
    """Parse function/method signature without body/semicolon.

    Returns `(qual_or_name, owner_class, return_type_or_None, params)`.
    """
    h = " ".join(header.strip().split())
    open_p = h.find("(")
    if open_p == -1:
        return None
    close_p = _find_matching(h, open_p, "(", ")")
    if close_p == -1:
        return None

    before_paren = h[:open_p].strip()
    param_str = h[open_p + 1 : close_p]
    params = _parse_parameter_list(param_str)

    # Qualified `Class::Method` or `~Class` or `Method`
    m = re.search(r"((?:[A-Za-z_][A-Za-z0-9_]*::)*~?[A-Za-z_][A-Za-z0-9_]*)\s*$", before_paren)
    if not m:
        return None
    full_name = m.group(1)
    ret_part = before_paren[: m.start()].strip()
    ret_part, _, _ = _strip_leading_storage(ret_part)
    ret_part = re.sub(r"\bvirtual\b", "", ret_part).strip()

    owner: Optional[str] = class_name
    short_name = full_name
    if "::" in full_name:
        owner, short_name = full_name.rsplit("::", 1)
        if "::" in owner:
            owner = owner.rsplit("::", 1)[-1]

    is_ctor_or_dtor = False
    if short_name.startswith("~"):
        is_ctor_or_dtor = True
    elif owner is not None and short_name == owner:
        is_ctor_or_dtor = True

    return_type: Optional[str] = None if is_ctor_or_dtor else normalize_cpp_type(ret_part)
    return short_name, owner, return_type, params


def _extract_local_containers_from_body(body: str) -> List[Dict[str, Any]]:
    containers: List[Dict[str, Any]] = []
    seen: Set[str] = set()
    # Match `std::vector<...> name`, `std::unordered_map<...> name`, `std::bitset<N> name`
    for m in re.finditer(
        r"\b(std::(?:vector|unordered_map|bitset)\s*<[^;{}()]+>)\s+([A-Za-z_][A-Za-z0-9_]*)",
        body,
    ):
        norm_t = normalize_cpp_type(m.group(1))
        vname = m.group(2)
        if vname not in seen:
            c = parse_container_from_type(vname, norm_t, "local")
            if c is not None:
                seen.add(vname)
                containers.append(c)

    # Match local fixed C-arrays like `const String zombie_paths[2] = ...;`
    for line in body.splitlines():
        s = line.strip()
        if not s or s.startswith("return "):
            continue
        m = re.match(
            r"^(?:const\s+)?(?:[A-Za-z_][A-Za-z0-9_:<>]*\s+)+([A-Za-z_][A-Za-z0-9_]*)\s*\[(\d+)\]\s*(?:=|;)",
            s,
        )
        if m:
            vname = m.group(1)
            if vname in seen:
                continue
            lhs = s[: m.start(2) - 1].strip()
            # Reconstruct full declaration up to `]`
            decl_part = s[: m.end(2) + 1]
            norm_t, parsed_name, _ = _split_type_and_name(decl_part)
            if parsed_name:
                c = parse_container_from_type(parsed_name, norm_t, "local")
                if c is not None:
                    seen.add(parsed_name)
                    containers.append(c)
    return containers


def _process_cpp_items(
    text: str,
    start: int,
    end: int,
    pair_name: str,
    is_hpp: bool,
    parsed_nodes: Dict[str, Dict[str, Any]],
    body_map: Dict[str, str],
) -> None:
    items = _iter_top_level_items(text, start, end)
    for kind, s_start, s_end, body_open in items:
        stmt = text[s_start:s_end]
        stripped = stmt.strip()
        if not stripped:
            continue
        if stripped.startswith("using namespace ") or stripped.startswith("using "):
            continue

        # Handle `namespace godot { ... }` or `extern "C" { ... }`
        if kind == "block" and body_open is not None:
            head = text[s_start:body_open].strip()
            if re.match(r"^namespace\b", head) or re.match(r'^extern\s+"C"\s*$', head):
                _process_cpp_items(
                    text,
                    body_open + 1,
                    s_end - 1,
                    pair_name,
                    is_hpp,
                    parsed_nodes,
                    body_map,
                )
                continue

        l_start = _line_of_offset(text, s_start)
        l_end = _line_of_offset(text, s_end - 1)

        if is_hpp:
            if kind == "block" and body_open is not None:
                head = text[s_start:body_open].strip()
                close_brace = _find_matching(text, body_open, "{", "}")
                if close_brace == -1:
                    close_brace = s_end - 1
                # Enum
                em = re.match(r"^enum\s+(?:class\s+)?([A-Za-z_][A-Za-z0-9_]*)", head)
                if em:
                    ename = em.group(1)
                    nid = f"{pair_name}::{ename}"
                    enum_body = text[body_open + 1 : close_brace]
                    vals: List[str] = []
                    for ev in _split_top_level(enum_body, ","):
                        ev_name = ev.split("=")[0].strip()
                        if ev_name:
                            vals.append(ev_name)
                    parsed_nodes[nid] = {
                        "id": nid,
                        "file_pair": pair_name,
                        "kind": "enum",
                        "name": ename,
                        "parent": None,
                        "visibility": "public",
                        "return_type": None,
                        "parameters": [],
                        "members": [],
                        "containers": [],
                        "enum_values": vals,
                        "source_ref": {"hpp_lines": [l_start, l_end], "cpp_lines": None},
                    }
                    continue

                # Class / Struct
                cm = re.match(
                    r"^(class|struct)\s+([A-Za-z_][A-Za-z0-9_]*)", head
                )
                if cm:
                    ckind = cm.group(1)
                    cname = cm.group(2)
                    cls_id = f"{pair_name}::{cname}"
                    cur_vis = "private" if ckind == "class" else "public"
                    members: List[Dict[str, Any]] = []
                    containers: List[Dict[str, Any]] = []

                    inner_items = _iter_top_level_items(
                        text, body_open + 1, close_brace
                    )
                    for ikind, is_s, is_e, ibody in inner_items:
                        istmt = text[is_s:is_e].strip()
                        if ikind == "label":
                            cur_vis = istmt.rstrip(":").strip()
                            continue
                        if not istmt or istmt.startswith("GDCLASS("):
                            continue
                        # Skip GDCLASS macro attached before `private:`
                        if "GDCLASS(" in istmt:
                            istmt = re.sub(
                                r"GDCLASS\s*\([^)]*\)\s*", "", istmt
                            ).strip()
                            if not istmt:
                                continue
                            # Recompute start line past GDCLASS(...)
                            gd_m = re.search(r"GDCLASS\s*\([^)]*\)\s*", text[is_s:is_e])
                            if gd_m:
                                is_s += gd_m.end()

                        il_start = _line_of_offset(text, is_s)
                        il_end = _line_of_offset(text, is_e - 1)

                        if "(" in istmt and (
                            re.search(r"\)\s*(?:const|override|final|=\s*default)?\s*;?$", istmt)
                        ):
                            # Check if function/method vs member initialized with `()`
                            if re.search(r"=\s*default\s*;$", istmt):
                                continue
                            # Ensure it's not a variable `Type name(args);` — methods have no `=` before `(`
                            before_p = istmt[: istmt.find("(")]
                            if "=" not in before_p:
                                parsed_m = _parse_func_header(
                                    istmt.rstrip(";"), class_name=cname
                                )
                                if parsed_m:
                                    mname, _owner, ret_t, params = parsed_m
                                    mid = f"{cls_id}::{mname}"
                                    parsed_nodes[mid] = {
                                        "id": mid,
                                        "file_pair": pair_name,
                                        "kind": "method",
                                        "name": mname,
                                        "parent": cls_id,
                                        "visibility": cur_vis,
                                        "return_type": ret_t,
                                        "parameters": params,
                                        "members": [],
                                        "containers": [],
                                        "enum_values": [],
                                        "source_ref": {
                                            "hpp_lines": [il_start, il_end],
                                            "cpp_lines": None,
                                        },
                                    }
                                    continue

                        # Member variable
                        if ikind == "semi":
                            mv = _parse_var_stmt(istmt)
                            if mv:
                                mtype, mname, mdef = mv
                                members.append(
                                    {
                                        "name": mname,
                                        "type": mtype,
                                        "default_value": mdef,
                                    }
                                )
                                cont = parse_container_from_type(
                                    mname, mtype, "member"
                                )
                                if cont is not None:
                                    containers.append(cont)

                    parsed_nodes[cls_id] = {
                        "id": cls_id,
                        "file_pair": pair_name,
                        "kind": ckind,
                        "name": cname,
                        "parent": None,
                        "visibility": "public",
                        "return_type": None,
                        "parameters": [],
                        "members": members,
                        "containers": containers,
                        "enum_values": [],
                        "source_ref": {"hpp_lines": [l_start, l_end], "cpp_lines": None},
                    }
                    continue

            elif kind == "semi":
                core, is_ext, is_stat = _strip_leading_storage(stripped)
                if is_ext:
                    vg = _parse_var_stmt(core)
                    if vg:
                        gtype, gname, gdef = vg
                        nid = f"{pair_name}::{gname}"
                        cont = parse_container_from_type(gname, gtype, "global")
                        nkind = (
                            "container"
                            if cont is not None and cont["container_type"] != "Ref"
                            else "global"
                        )
                        parsed_nodes[nid] = {
                            "id": nid,
                            "file_pair": pair_name,
                            "kind": nkind,
                            "name": gname,
                            "parent": None,
                            "visibility": "public",
                            "return_type": None,
                            "parameters": [],
                            "members": [
                                {
                                    "name": gname,
                                    "type": gtype,
                                    "default_value": gdef,
                                }
                            ],
                            "containers": [cont] if cont is not None else [],
                            "enum_values": [],
                            "source_ref": {
                                "hpp_lines": [l_start, l_end],
                                "cpp_lines": None,
                            },
                        }
                elif "(" in core:
                    pf = _parse_func_header(core.rstrip(";"))
                    if pf:
                        fname, owner, ret_t, params = pf
                        if owner is None:
                            nid = f"{pair_name}::{fname}"
                            parsed_nodes[nid] = {
                                "id": nid,
                                "file_pair": pair_name,
                                "kind": "function",
                                "name": fname,
                                "parent": None,
                                "visibility": "internal" if is_stat else "public",
                                "return_type": ret_t,
                                "parameters": params,
                                "members": [],
                                "containers": [],
                                "enum_values": [],
                                "source_ref": {
                                    "hpp_lines": [l_start, l_end],
                                    "cpp_lines": None,
                                },
                            }
        else:
            # `.cpp` definitions
            if kind == "block" and body_open is not None:
                head = text[s_start:body_open].strip()
                head_core, _is_ext, is_stat = _strip_leading_storage(head)
                pf = _parse_func_header(head_core)
                if pf:
                    fname, owner, ret_t, params = pf
                    if owner is not None:
                        cls_id = f"{pair_name}::{owner}"
                        nid = f"{cls_id}::{fname}"
                        nkind = "method"
                    else:
                        cls_id = None
                        nid = f"{pair_name}::{fname}"
                        nkind = "function"

                    body_txt = text[body_open + 1 : s_end - 1]
                    local_conts = _extract_local_containers_from_body(body_txt)
                    body_map[nid] = body_txt

                    if nid in parsed_nodes:
                        existing = parsed_nodes[nid]
                        existing["source_ref"]["cpp_lines"] = [l_start, l_end]
                        if local_conts:
                            existing["containers"] = local_conts
                    else:
                        parsed_nodes[nid] = {
                            "id": nid,
                            "file_pair": pair_name,
                            "kind": nkind,
                            "name": fname,
                            "parent": cls_id,
                            "visibility": "internal" if is_stat else "public",
                            "return_type": ret_t,
                            "parameters": params,
                            "members": [],
                            "containers": local_conts,
                            "enum_values": [],
                            "source_ref": {
                                "hpp_lines": None,
                                "cpp_lines": [l_start, l_end],
                            },
                        }
            elif kind == "semi":
                core, _is_ext, is_stat = _strip_leading_storage(stripped)
                vg = _parse_var_stmt(core)
                if vg:
                    gtype, gname, gdef = vg
                    nid = f"{pair_name}::{gname}"
                    if nid in parsed_nodes:
                        parsed_nodes[nid]["source_ref"]["cpp_lines"] = [l_start, l_end]
                        if gdef is not None and parsed_nodes[nid]["members"]:
                            parsed_nodes[nid]["members"][0]["default_value"] = gdef
                    else:
                        cont = parse_container_from_type(gname, gtype, "global")
                        nkind = (
                            "container"
                            if cont is not None and cont["container_type"] != "Ref"
                            else "global"
                        )
                        parsed_nodes[nid] = {
                            "id": nid,
                            "file_pair": pair_name,
                            "kind": nkind,
                            "name": gname,
                            "parent": None,
                            "visibility": "internal" if is_stat else "public",
                            "return_type": None,
                            "parameters": [],
                            "members": [
                                {
                                    "name": gname,
                                    "type": gtype,
                                    "default_value": gdef,
                                }
                            ],
                            "containers": [cont] if cont is not None else [],
                            "enum_values": [],
                            "source_ref": {
                                "hpp_lines": None,
                                "cpp_lines": [l_start, l_end],
                            },
                        }


def _strip_type_decorators(t: str) -> str:
    s = re.sub(r"\bconst\b", "", t or "").replace("&", "").replace("*", "").strip()
    return s


def _resolve_calls_for_bodies(
    parsed_nodes: Dict[str, Dict[str, Any]],
    body_map: Dict[str, str],
) -> Set[Tuple[str, str]]:
    """Deterministically extract cross-pair (and valid resolved) calls `(caller, callee)`."""
    funcs_by_name: Dict[str, str] = {}
    classes_by_name: Dict[str, Dict[str, Any]] = {}
    methods_by_class: Dict[str, Dict[str, str]] = {}
    globals_type: Dict[str, str] = {}

    for nid, n in parsed_nodes.items():
        kind = n["kind"]
        if kind == "function":
            funcs_by_name[n["name"]] = nid
        elif kind in ("class", "struct"):
            classes_by_name[n["name"]] = n
            methods_by_class.setdefault(n["name"], {})
        elif kind == "method" and n.get("parent"):
            parent_name = n["parent"].split("::")[-1]
            methods_by_class.setdefault(parent_name, {})[n["name"]] = nid
        elif kind in ("global", "container") and n.get("members"):
            globals_type[n["name"]] = n["members"][0]["type"]

    def element_type_of(container_type: str) -> Optional[str]:
        m = re.match(r"^std::vector<(.+)>$", container_type)
        if m:
            return _strip_type_decorators(m.group(1))
        m = re.match(r"^std::unordered_map<[^,]+,\s*(.+)>$", container_type)
        if m:
            return _strip_type_decorators(m.group(1))
        m = re.match(r"^(.+?)\s*\[\d+\]$", container_type)
        if m:
            return _strip_type_decorators(m.group(1))
        return None

    cpp_keywords = {
        "if",
        "for",
        "while",
        "switch",
        "return",
        "sizeof",
        "static_cast",
        "reinterpret_cast",
        "const_cast",
        "dynamic_cast",
        "catch",
    }

    calls: Set[Tuple[str, str]] = set()
    for caller_id, body in body_map.items():
        caller_node = parsed_nodes[caller_id]
        caller_pair = caller_node["file_pair"]

        var_env: Dict[str, str] = dict(globals_type)
        parent_id = caller_node.get("parent")
        if parent_id and parent_id in parsed_nodes:
            for m in parsed_nodes[parent_id].get("members", []):
                var_env[m["name"]] = m["type"]
        for p in caller_node.get("parameters", []):
            var_env[p["name"]] = _strip_type_decorators(p["type"])

        # Local typed declarations and `auto` container element bindings
        for line in body.splitlines():
            s = line.strip()
            if not s:
                continue
            # `for (const auto &item : container)` or `for (auto &item : container)`
            fm = re.match(
                r"^for\s*\(\s*(?:const\s+)?auto\s*[&*]?\s*([A-Za-z_][A-Za-z0-9_]*)\s*:\s*([A-Za-z_][A-Za-z0-9_]*)",
                s,
            )
            if fm:
                vname, cname = fm.group(1), fm.group(2)
                ctype = var_env.get(cname, "")
                el = element_type_of(ctype)
                if el:
                    var_env[vname] = el
                continue

            # `auto &x = vec[idx];`
            am = re.match(
                r"^(?:const\s+)?auto\s*[&*]?\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*([A-Za-z_][A-Za-z0-9_]*)\s*\[",
                s,
            )
            if am:
                vname, cname = am.group(1), am.group(2)
                ctype = var_env.get(cname, "")
                el = element_type_of(ctype)
                if el:
                    var_env[vname] = el
                continue

            # Explicit `Type name = ...` or `Type name(...)`
            tm = re.match(
                r"^(?:const\s+)?([A-Za-z_][A-Za-z0-9_:<>\s]*?)\s+[&*]?\s*([A-Za-z_][A-Za-z0-9_]*)\s*(?:=|;|\()",
                s,
            )
            if tm:
                raw_t, vname = tm.group(1).strip(), tm.group(2)
                if raw_t not in cpp_keywords and vname not in cpp_keywords:
                    norm_t = _strip_type_decorators(normalize_cpp_type(raw_t))
                    if norm_t in classes_by_name or norm_t.startswith("std::"):
                        var_env[vname] = norm_t

        # 1. `GDREGISTER_CLASS(ClassName)`
        for gm in re.finditer(r"\bGDREGISTER_CLASS\s*\(\s*([A-Za-z_][A-Za-z0-9_]*)\s*\)", body):
            cls_name = gm.group(1)
            if cls_name in classes_by_name:
                target_id = classes_by_name[cls_name]["id"]
                if parsed_nodes[target_id]["file_pair"] != caller_pair:
                    calls.add((caller_id, target_id))

        # 2. Subscripted or dotted method calls: `recv.method(...)` or `recv[k].method(...)`
        for mm in re.finditer(
            r"([A-Za-z_][A-Za-z0-9_]*(?:\s*\[[^\]]+\])?(?:\s*\.\s*[A-Za-z_][A-Za-z0-9_]*)*)\s*\.\s*([A-Za-z_][A-Za-z0-9_]*)\s*\(",
            body,
        ):
            chain = mm.group(1).strip()
            mname = mm.group(2)
            # Walk dotted chain segments at bracket depth 0 to find receiver type
            segs: List[str] = []
            seg_buf: List[str] = []
            b_d = 0
            for ch in chain:
                if ch == "[":
                    b_d += 1
                    seg_buf.append(ch)
                elif ch == "]" and b_d > 0:
                    b_d -= 1
                    seg_buf.append(ch)
                elif ch == "." and b_d == 0:
                    segs.append("".join(seg_buf).strip())
                    seg_buf = []
                else:
                    seg_buf.append(ch)
            if seg_buf:
                segs.append("".join(seg_buf).strip())
            cur_type: Optional[str] = None
            for seg in segs:
                sub_m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*\[", seg)
                if sub_m:
                    base_name = sub_m.group(1)
                    base_t = var_env.get(base_name, "")
                    cur_type = element_type_of(base_t)
                else:
                    if cur_type is None:
                        cur_type = _strip_type_decorators(var_env.get(seg, ""))
                    else:
                        cls_n = classes_by_name.get(cur_type)
                        next_t = None
                        if cls_n:
                            for mem in cls_n.get("members", []):
                                if mem["name"] == seg:
                                    next_t = _strip_type_decorators(mem["type"])
                                    break
                        cur_type = next_t
            if cur_type and cur_type in methods_by_class:
                target_id = methods_by_class[cur_type].get(mname)
                if target_id and parsed_nodes[target_id]["file_pair"] != caller_pair:
                    calls.add((caller_id, target_id))

        # 3. Direct function & constructor calls `ident(...)` (not preceded by `.` or `::`)
        for fm in re.finditer(r"(?<![.:])(?<!::)\b([A-Za-z_][A-Za-z0-9_]*)\s*\(", body):
            ident = fm.group(1)
            if ident in cpp_keywords:
                continue
            if ident in funcs_by_name:
                target_id = funcs_by_name[ident]
                if parsed_nodes[target_id]["file_pair"] != caller_pair:
                    calls.add((caller_id, target_id))
            elif ident in classes_by_name:
                ctor_id = methods_by_class.get(ident, {}).get(ident)
                if ctor_id and parsed_nodes[ctor_id]["file_pair"] != caller_pair:
                    # Distinguish parameterized / explicit ctor vs `SFX()` default ctor
                    after_open = body[fm.end() :]
                    close_rel = _find_matching("(" + after_open, 0, "(", ")")
                    arg_txt = after_open[: close_rel - 1].strip() if close_rel > 0 else ""
                    if arg_txt or not parsed_nodes[ctor_id]["parameters"]:
                        # Note: SFX() is defaulted; only SFX("...") calls parameterized SFX ctor
                        if arg_txt or ident == "CONTROLS":
                            calls.add((caller_id, ctor_id))

    return calls


def scan_cpp_codebase(root_dir: Path = ROOT_DIR) -> Dict[str, Any]:
    """Parse all `.hpp`/`.cpp` pairs in `include/` and `src/`."""
    inc_dir = root_dir / "include"
    src_dir = root_dir / "src"

    hpp_files = {p.stem: p for p in sorted(inc_dir.glob("*.hpp"))} if inc_dir.exists() else {}
    cpp_files = {p.stem: p for p in sorted(src_dir.glob("*.cpp"))} if src_dir.exists() else {}
    pair_names = sorted(set(hpp_files.keys()) | set(cpp_files.keys()))

    file_pairs: Dict[str, Any] = {}
    parsed_nodes: Dict[str, Dict[str, Any]] = {}
    body_map: Dict[str, str] = {}

    for pair in pair_names:
        hpp_path = hpp_files.get(pair)
        cpp_path = cpp_files.get(pair)

        hpp_local: List[str] = []
        hpp_sys: List[str] = []
        cpp_local: List[str] = []
        cpp_sys: List[str] = []

        if hpp_path and hpp_path.exists():
            raw_hpp = hpp_path.read_text(encoding="utf-8")
            hpp_local, hpp_sys = extract_includes(raw_hpp)
            clean_hpp = _blank_preprocessor_lines(strip_comments_preserve_newlines(raw_hpp))
            _process_cpp_items(
                clean_hpp, 0, len(clean_hpp), pair, True, parsed_nodes, body_map
            )

        if cpp_path and cpp_path.exists():
            raw_cpp = cpp_path.read_text(encoding="utf-8")
            cpp_local, cpp_sys = extract_includes(raw_cpp)
            clean_cpp = _blank_preprocessor_lines(strip_comments_preserve_newlines(raw_cpp))
            _process_cpp_items(
                clean_cpp, 0, len(clean_cpp), pair, False, parsed_nodes, body_map
            )

        file_pairs[pair] = {
            "hpp": f"include/{pair}.hpp" if hpp_path else None,
            "cpp": f"src/{pair}.cpp" if cpp_path else None,
            "includes": {
                "hpp_local": hpp_local,
                "hpp_system": hpp_sys,
                "cpp_local": cpp_local,
                "cpp_system": cpp_sys,
            },
        }

    # Aggregate class/struct cpp_lines across their defined methods
    for nid, node in parsed_nodes.items():
        if node["kind"] in ("class", "struct"):
            starts: List[int] = []
            ends: List[int] = []
            for mnode in parsed_nodes.values():
                if mnode.get("parent") == nid:
                    cl = mnode["source_ref"].get("cpp_lines")
                    if cl is not None:
                        starts.append(cl[0])
                        ends.append(cl[1])
            if starts:
                node["source_ref"]["cpp_lines"] = [min(starts), max(ends)]

    cross_calls = _resolve_calls_for_bodies(parsed_nodes, body_map)
    return {
        "file_pairs": file_pairs,
        "nodes": parsed_nodes,
        "cross_calls": cross_calls,
    }


def _canonical_containers(conts: List[Dict[str, Any]]) -> List[Tuple[Any, ...]]:
    return sorted(
        (
            c.get("name"),
            c.get("container_type"),
            tuple(c.get("element_or_kv_types", [])),
            c.get("capacity"),
            c.get("scope"),
        )
        for c in conts
    )


def compute_source_vs_json_diff(
    arch_data: Dict[str, Any], root_dir: Path = ROOT_DIR
) -> Dict[str, List[str]]:
    """Compare live `include/` + `src/` against `arch_map.json` per SPEC §5.3."""
    scanned = scan_cpp_codebase(root_dir)
    src_pairs = scanned["file_pairs"]
    src_nodes = scanned["nodes"]
    src_cross_calls: Set[Tuple[str, str]] = scanned["cross_calls"]

    json_pairs = arch_data.get("file_pairs", {})
    json_nodes = {n["id"]: n for n in arch_data.get("nodes", [])}
    json_conns = arch_data.get("connections", [])

    missing: List[str] = []
    stale: List[str] = []
    mismatch: List[str] = []

    # 1. File pairs & normalized includes
    for pair in sorted(set(src_pairs.keys()) | set(json_pairs.keys())):
        if pair not in json_pairs:
            missing.append(f"file_pair `{pair}` present on disk but missing in arch_map.json")
            continue
        if pair not in src_pairs:
            stale.append(f"file_pair `{pair}` in arch_map.json missing from include/ and src/")
            continue

        s_inc = src_pairs[pair]["includes"]
        j_inc = json_pairs[pair].get("includes", {})
        for bucket in ("hpp_local", "hpp_system", "cpp_local", "cpp_system"):
            s_set = set(s_inc.get(bucket, []))
            j_set = set(j_inc.get(bucket, []))
            for item in sorted(s_set - j_set):
                missing.append(f"{pair} {bucket} include `{item}`")
            for item in sorted(j_set - s_set):
                stale.append(f"{pair} {bucket} include `{item}`")

    # 2. Nodes, signatures, members, containers, enum_values, source_ref
    for nid in sorted(set(src_nodes.keys()) | set(json_nodes.keys())):
        if nid not in json_nodes:
            missing.append(f"node `{nid}` ({src_nodes[nid]['kind']})")
            continue
        if nid not in src_nodes:
            stale.append(f"node `{nid}` ({json_nodes[nid].get('kind')})")
            continue

        sn = src_nodes[nid]
        jn = json_nodes[nid]

        if sn["kind"] != jn.get("kind"):
            mismatch.append(f"{nid}: kind `{jn.get('kind')}` != source `{sn['kind']}`")
        if sn["parent"] != jn.get("parent"):
            mismatch.append(f"{nid}: parent `{jn.get('parent')}` != source `{sn['parent']}`")
        if sn["visibility"] != jn.get("visibility"):
            mismatch.append(
                f"{nid}: visibility `{jn.get('visibility')}` != source `{sn['visibility']}`"
            )
        if sn["return_type"] != jn.get("return_type"):
            mismatch.append(
                f"{nid}: return_type `{jn.get('return_type')}` != source `{sn['return_type']}`"
            )

        s_params = [(p["name"], p["type"]) for p in sn.get("parameters", [])]
        j_params = [(p.get("name"), p.get("type")) for p in jn.get("parameters", [])]
        if s_params != j_params:
            mismatch.append(f"{nid}: parameters {j_params} != source {s_params}")

        s_members = [(m["name"], m["type"]) for m in sn.get("members", [])]
        j_members = [(m.get("name"), m.get("type")) for m in jn.get("members", [])]
        if s_members != j_members:
            mismatch.append(f"{nid}: members {j_members} != source {s_members}")

        if sn.get("enum_values", []) != jn.get("enum_values", []):
            mismatch.append(
                f"{nid}: enum_values {jn.get('enum_values', [])} != source {sn.get('enum_values', [])}"
            )

        s_conts = _canonical_containers(sn.get("containers", []))
        j_conts = _canonical_containers(jn.get("containers", []))
        if s_conts != j_conts:
            mismatch.append(f"{nid}: containers {j_conts} != source {s_conts}")

        s_ref = sn["source_ref"]
        j_ref = jn.get("source_ref", {})
        if s_ref.get("hpp_lines") != j_ref.get("hpp_lines") or s_ref.get("cpp_lines") != j_ref.get("cpp_lines"):
            mismatch.append(
                f"{nid}: source_ref {j_ref} != source {s_ref}"
            )

    # 3. Connections coverage & stale-edge / param_flow port validation
    valid_call_rels = {"call", "param_flow", "member_read", "member_write"}
    for caller_id, callee_id in sorted(src_cross_calls):
        covered = False
        for c in json_conns:
            fn = c.get("from_node")
            tn = c.get("to_node")
            rel = c.get("relation")
            if tn != callee_id or rel not in valid_call_rels:
                continue
            if fn == caller_id:
                covered = True
                break
            fn_node = json_nodes.get(fn)
            if fn_node and fn_node.get("parent") == caller_id:
                covered = True
                break
            caller_node = src_nodes.get(caller_id)
            if caller_node and caller_node.get("parent") == fn:
                covered = True
                break
        if not covered:
            missing.append(f"cross-pair call `{caller_id}` -> `{callee_id}`")

    for c in json_conns:
        cid = c.get("id", "<unnamed>")
        fn = c.get("from_node")
        tn = c.get("to_node")
        rel = c.get("relation")
        if fn not in src_nodes or tn not in src_nodes:
            stale.append(f"connection `{cid}` references missing node `{fn}` -> `{tn}`")
            continue

        if rel == "call" and not c.get("manual", False):
            f_pair = src_nodes[fn]["file_pair"]
            t_pair = src_nodes[tn]["file_pair"]
            if f_pair != t_pair:
                has_match = (fn, tn) in src_cross_calls
                if not has_match:
                    for caller_c, callee_c in src_cross_calls:
                        if callee_c == tn and src_nodes[caller_c].get("parent") == fn:
                            has_match = True
                            break
                if not has_match:
                    stale.append(
                        f"connection `{cid}` (`{fn}` -> `{tn}`) has no matching C++ cross-pair call"
                    )

        if rel == "param_flow":
            t_node = src_nodes[tn]
            to_port = c.get("to_port", "")
            if (
                t_node["kind"] in ("function", "method")
                and to_port not in ("callee", "in", "symbol")
            ):
                param_names = {p["name"] for p in t_node.get("parameters", [])}
                if to_port not in param_names:
                    mismatch.append(
                        f"connection `{cid}` param_flow to_port `{to_port}` missing on `{tn}`"
                    )

    return {
        "MISSING_IN_JSON": missing,
        "STALE_IN_JSON": stale,
        "SIGNATURE_MISMATCH": mismatch,
    }


def run_diff_cli(
    json_path: Path = DEFAULT_MAP_PATH, root_dir: Path = ROOT_DIR
) -> int:
    arch_data = load_arch_map(json_path)
    report = compute_source_vs_json_diff(arch_data, root_dir)
    total = sum(len(v) for v in report.values())

    for section in ("MISSING_IN_JSON", "STALE_IN_JSON", "SIGNATURE_MISMATCH"):
        items = report[section]
        print(f"[{section}] ({len(items)})")
        if not items:
            print("  (none)")
        else:
            for item in items:
                print(f"  - {item}")

    if total == 0:
        print("SYNC OK: include/ and src/ match arch_map.json (0 issues).")
        return 0
    print(f"DRIFT DETECTED: {total} issue(s) found.")
    return 1


# =============================================================================
# Headless Read-Only Query CLI (`--command`, `--commands`, `--comand`)
# =============================================================================


def _read_lines_range(
    file_path: Path, line_range: Optional[List[int]], context: int = 0
) -> Tuple[Optional[Tuple[int, int]], str]:
    if not line_range or not file_path.exists():
        return None, ""
    lines = file_path.read_text(encoding="utf-8").splitlines()
    start = max(1, int(line_range[0]) - context)
    end = min(len(lines), int(line_range[1]) + context)
    snippet = "\n".join(f"{ln:4d} | {lines[ln - 1]}" for ln in range(start, end + 1))
    return (start, end), snippet


def _match_nodes(query: str, nodes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    q = query.strip()
    ql = q.lower()
    exact = [n for n in nodes if n["id"] == q]
    if exact:
        return exact
    exact_ci = [n for n in nodes if n["id"].lower() == ql]
    if exact_ci:
        return exact_ci
    suffix = [
        n
        for n in nodes
        if n["id"].lower().endswith(f"::{ql}") or n["name"].lower() == ql
    ]
    if suffix:
        return suffix
    partial = [
        n for n in nodes if ql in n["id"].lower() or ql in n["name"].lower()
    ]
    return partial


def _print_node_report(
    node: Dict[str, Any],
    arch_data: Dict[str, Any],
    root_dir: Path,
    mode: str = "lookup",
) -> None:
    nid = node["id"]
    pair = node["file_pair"]
    pair_meta = arch_data.get("file_pairs", {}).get(pair, {})
    hpp_rel = pair_meta.get("hpp")
    cpp_rel = pair_meta.get("cpp")
    sref = node.get("source_ref", {})
    hpp_lines = sref.get("hpp_lines")
    cpp_lines = sref.get("cpp_lines")

    print("=" * 72)
    print(f"Node: {nid}  [{node['kind']}]  (pair: {pair}, visibility: {node.get('visibility', 'public')})")
    if node.get("return_type") is not None or node.get("parameters"):
        p_str = ", ".join(f"{p['type']} {p['name']}".strip() for p in node.get("parameters", []))
        ret_str = f"{node['return_type']} " if node.get("return_type") is not None else ""
        print(f"Signature: {ret_str}{node['name']}({p_str})")
    if node.get("enum_values"):
        print(f"Enum Values: {', '.join(node['enum_values'])}")

    if mode == "add":
        if hpp_rel and hpp_lines:
            ins_line = hpp_lines[1] if node["kind"] in ("class", "struct") else hpp_lines[1]
            print(f"Insert Location (.hpp): {hpp_rel}:L{ins_line} (before closing brace / after declaration)")
            _, snip = _read_lines_range(root_dir / hpp_rel, [ins_line, ins_line], context=3)
            if snip:
                print(snip)
        if cpp_rel and cpp_lines:
            ins_cpp = cpp_lines[1]
            print(f"Insert Location (.cpp): {cpp_rel}:L{ins_cpp}")
            _, snip = _read_lines_range(root_dir / cpp_rel, [ins_cpp, ins_cpp], context=3)
            if snip:
                print(snip)
    else:
        if hpp_rel and hpp_lines:
            print(f"HPP: {hpp_rel}:{hpp_lines[0]}..{hpp_lines[1]}")
            _, snip = _read_lines_range(root_dir / hpp_rel, hpp_lines)
            if snip:
                print(snip)
        if cpp_rel and cpp_lines:
            print(f"CPP: {cpp_rel}:{cpp_lines[0]}..{cpp_lines[1]}")
            _, snip = _read_lines_range(root_dir / cpp_rel, cpp_lines)
            if snip:
                print(snip)

    members = node.get("members", [])
    containers = node.get("containers", [])
    print(f"Members ({len(members)}):")
    if members:
        for m in members:
            dv = f" = {m['default_value']}" if m.get("default_value") is not None else ""
            print(f"  - {m['name']}: {m['type']}{dv}")
    else:
        print("  (none)")

    print(f"Containers ({len(containers)}):")
    if containers:
        for c in containers:
            print(
                f"  - {c['name']}: {c['container_type']}<{', '.join(c.get('element_or_kv_types', []))}>"
                f" (capacity={c.get('capacity')}, scope={c.get('scope')})"
            )
    else:
        print("  (none)")

    nodes_by_id = {n["id"]: n for n in arch_data.get("nodes", [])}
    conns = arch_data.get("connections", [])
    upstream = [c for c in conns if c.get("to_node") == nid]
    downstream = [c for c in conns if c.get("from_node") == nid]

    def fmt_file(target_id: str) -> str:
        tn = nodes_by_id.get(target_id)
        if not tn:
            return "?"
        pm = arch_data.get("file_pairs", {}).get(tn["file_pair"], {})
        return f"{pm.get('hpp') or '-'} / {pm.get('cpp') or '-'}"

    print(f"Upstream Callers / Inputs ({len(upstream)}):")
    if upstream:
        for c in upstream:
            print(
                f"  <- {c['from_node']} [{c['from_port']} -> {c['to_port']}] "
                f"({c['data_type']}, {c['relation']}) [{fmt_file(c['from_node'])}]"
            )
    else:
        print("  (none)")

    print(f"Downstream Callees / Outputs ({len(downstream)}):")
    if downstream:
        for c in downstream:
            print(
                f"  -> {c['to_node']} [{c['from_port']} -> {c['to_port']}] "
                f"({c['data_type']}, {c['relation']}) [{fmt_file(c['to_node'])}]"
            )
    else:
        print("  (none)")


def run_command_cli(
    command_str: str,
    json_path: Path = DEFAULT_MAP_PATH,
    root_dir: Path = ROOT_DIR,
) -> int:
    q = command_str.strip()
    if not q:
        print("Empty command.", file=sys.stderr)
        return 2

    if q.lower() == "diff":
        return run_diff_cli(json_path, root_dir)

    arch_data = load_arch_map(json_path)
    nodes = arch_data.get("nodes", [])
    file_pairs = arch_data.get("file_pairs", {})
    conns = arch_data.get("connections", [])

    # Intent prefix parsing: `pair <name>`, `add <target>`, `modify <symbol>`, `delete <symbol>`
    parts = q.split(None, 1)
    verb = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""

    if verb == "pair" and arg:
        if arg not in file_pairs:
            print(f"Unknown file pair: {arg}", file=sys.stderr)
            return 2
        pm = file_pairs[arg]
        pair_nodes = [n for n in nodes if n["file_pair"] == arg]
        print(f"Pair: {arg} ({pm.get('subagent_role', '')})")
        print(f"Files: {pm.get('hpp')} | {pm.get('cpp')}")
        print(f"Includes: {json.dumps(pm.get('includes', {}))}")
        print(f"Nodes ({len(pair_nodes)}):")
        for n in pair_nodes:
            sr = n.get("source_ref", {})
            print(
                f"  - {n['id']} [{n['kind']}] hpp={sr.get('hpp_lines')} cpp={sr.get('cpp_lines')}"
            )
            if n.get("containers"):
                for c in n["containers"]:
                    print(f"      container: {c['name']} ({c['container_type']})")
        cross = [
            c
            for c in conns
            if (
                c["from_node"].startswith(f"{arg}::")
                != c["to_node"].startswith(f"{arg}::")
            )
        ]
        print(f"Cross-Pair Connections ({len(cross)}):")
        for c in cross:
            print(
                f"  - {c['from_node']} ({c['from_port']}) -> {c['to_node']} ({c['to_port']}) [{c['relation']}]"
            )
        return 0

    if verb == "add" and arg:
        if arg in file_pairs:
            pm = file_pairs[arg]
            for label, rel in (("HPP", pm.get("hpp")), ("CPP", pm.get("cpp"))):
                if rel and (root_dir / rel).exists():
                    lines = (root_dir / rel).read_text(encoding="utf-8").splitlines()
                    ins = len(lines) + 1
                    print(f"Insert Location ({label}): {rel}:L{ins} (EOF)")
                    _, snip = _read_lines_range(
                        root_dir / rel, [max(1, len(lines) - 3), len(lines)]
                    )
                    print(snip)
            return 0
        matched = _match_nodes(arg, nodes)
        if not matched:
            print(f"No matching target for `add {arg}`.", file=sys.stderr)
            return 2
        for n in matched:
            _print_node_report(n, arch_data, root_dir, mode="add")
        return 0

    if verb in ("modify", "delete") and arg:
        matched = _match_nodes(arg, nodes)
        if not matched:
            print(f"No matching symbol for `{verb} {arg}`.", file=sys.stderr)
            return 2
        for n in matched:
            _print_node_report(n, arch_data, root_dir, mode=verb)
        return 0

    matched = _match_nodes(q, nodes)
    if not matched:
        print(f"No symbol or command matched `{q}`.", file=sys.stderr)
        return 2
    for n in matched:
        _print_node_report(n, arch_data, root_dir, mode="lookup")
    return 0


# =============================================================================
# ComfyUI-Style Node-Graph GUI (`from pyray import *`)
# =============================================================================


def _draw_bezier_arrow(
    p1: Vector2,
    p4: Vector2,
    thick: float,
    color: Color,
    zoom: float,
) -> None:
    span = max(40.0, abs(p4.x - p1.x) * 0.45)
    c2 = Vector2(p1.x + span, p1.y)
    c3 = Vector2(p4.x - span, p4.y)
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
    span = max(40.0, abs(p4.x - p1.x) * 0.45)
    c2 = Vector2(p1.x + span, p1.y)
    c3 = Vector2(p4.x - span, p4.y)
    best = float("inf")
    steps = 20
    for i in range(steps + 1):
        t = i / steps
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
        d = math.hypot(pt.x - bx, pt.y - by)
        if d < best:
            best = d
    return best


def _load_gui_font(
    font_cfg: Dict[str, Any], system_fonts: List[Dict[str, str]]
) -> Tuple[Font, bool, Dict[str, Any]]:
    size = max(10, min(32, int(font_cfg.get("size", 14))))
    family = str(font_cfg.get("family", "Default"))
    style = str(font_cfg.get("style", "Regular"))
    path_str = str(font_cfg.get("path", ""))

    if family == "Default" and not path_str:
        return get_font_default(), False, {"family": "Default", "style": "Regular", "size": size, "path": ""}

    candidate_path = path_str
    if not candidate_path or not os.path.isfile(candidate_path):
        for f in system_fonts:
            if f["family"].lower() == family.lower() and f["style"].lower() == style.lower():
                candidate_path = f["path"]
                break
        if (not candidate_path or not os.path.isfile(candidate_path)) and family != "Default":
            for f in system_fonts:
                if f["family"].lower() == family.lower() and f["path"]:
                    candidate_path = f["path"]
                    style = f["style"]
                    break

    if candidate_path and os.path.isfile(candidate_path):
        loaded = load_font_ex(candidate_path, size, None, 0)
        if is_font_valid(loaded):
            set_texture_filter(loaded.texture, TEXTURE_FILTER_BILINEAR)
            return loaded, True, {"family": family, "style": style, "size": size, "path": candidate_path}

    return get_font_default(), False, {"family": "Default", "style": "Regular", "size": size, "path": ""}


def run_gui(json_path: Path = DEFAULT_MAP_PATH) -> None:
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

    system_fonts = discover_system_fonts()
    grouped_fonts = group_fonts_by_family(system_fonts)
    family_names = list(grouped_fonts.keys())

    set_config_flags(FLAG_WINDOW_RESIZABLE | FLAG_MSAA_4X_HINT)
    init_window(1440, 900, "Call_Of_Gody Architecture Map (arch.py)")
    set_target_fps(60)

    active_font, is_custom_font, resolved_font_cfg = _load_gui_font(
        font_cfg, system_fonts
    )
    ui_state["font"] = resolved_font_cfg

    camera = Camera2D(
        Vector2(0.0, 0.0),
        Vector2(float(cam_cfg.get("x", 0.0)), float(cam_cfg.get("y", 0.0))),
        0.0,
        clamp_zoom(float(cam_cfg.get("zoom", 1.0))),
    )

    selected_node_id: Optional[str] = ui_state.get("selected_node_id")
    selected_edge_id: Optional[str] = None
    apply_selection_highlight(arch_data, selected_node_id, selected_edge_id)

    dragging_node_id: Optional[str] = None
    node_drag_moved = False
    panning_canvas = False
    pan_start_mouse = Vector2(0.0, 0.0)
    pan_moved = False
    last_mouse = Vector2(0.0, 0.0)

    linking_from: Optional[Tuple[str, str, str]] = None  # (node_id, port_id, side)
    fonts_menu_open = False
    fonts_scroll_y = 0.0
    zoom_save_deadline: Optional[float] = None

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
        new_f, new_custom, final_cfg = _load_gui_font(new_cfg, system_fonts)
        if is_custom_font:
            unload_font(active_font)
        active_font = new_f
        is_custom_font = new_custom
        ui_state["font"] = final_cfg
        persist_state()

    def draw_ui_text(txt: str, x: float, y: float, size: float, col: Color) -> None:
        draw_text_ex(active_font, txt, Vector2(x, y), size, 1.0, col)

    try:
        while not window_should_close():
            sw = float(get_screen_width())
            sh = float(get_screen_height())
            mouse = get_mouse_position()
            font_size = float(ui_state["font"].get("size", 14))
            nodes = arch_data.get("nodes", [])
            conns = arch_data.get("connections", [])
            nodes_by_id = {n["id"]: n for n in nodes}

            # Compute UI rects (toolbar & fonts submenu)
            toolbar_rec = Rectangle(0.0, 0.0, sw, TOOLBAR_HEIGHT)
            btn_minus = Rectangle(180.0, 8.0, 30.0, 28.0)
            btn_plus = Rectangle(276.0, 8.0, 30.0, 28.0)
            btn_fit = Rectangle(318.0, 8.0, 74.0, 28.0)
            btn_hl = Rectangle(402.0, 8.0, 168.0, 28.0)
            btn_legend = Rectangle(580.0, 8.0, 102.0, 28.0)
            btn_fonts = Rectangle(692.0, 8.0, 90.0, 28.0)
            btn_del_edge = Rectangle(792.0, 8.0, 114.0, 28.0)
            btn_save = Rectangle(sw - 96.0, 8.0, 82.0, 28.0)

            fonts_panel_rec = Rectangle(692.0, TOOLBAR_HEIGHT + 4.0, 360.0, 380.0)
            fonts_list_rec = Rectangle(702.0, TOOLBAR_HEIGHT + 54.0, 340.0, 210.0)

            # Keyboard shortcuts
            if is_key_pressed(KEY_R):
                cx, cy, cz = compute_fit_camera(nodes, sw, sh, TOOLBAR_HEIGHT)
                camera.target = Vector2(cx, cy)
                camera.zoom = cz
                persist_state()

            if is_key_pressed(KEY_H):
                toggle_highlight_mode(arch_data, selected_node_id, selected_edge_id)
                persist_state()

            if is_key_pressed(KEY_L):
                ui_state["legend_visible"] = not ui_state.get("legend_visible", True)
                persist_state()

            if (is_key_pressed(KEY_DELETE) or is_key_pressed(KEY_BACKSPACE)) and selected_edge_id:
                if delete_connection(arch_data, selected_edge_id):
                    selected_edge_id = None
                    apply_selection_highlight(arch_data, selected_node_id, None)
                    persist_state()

            zoom_step = 0
            if is_key_pressed(KEY_EQUAL) or is_key_pressed(KEY_KP_ADD):
                zoom_step = 1
            elif is_key_pressed(KEY_MINUS) or is_key_pressed(KEY_KP_SUBTRACT):
                zoom_step = -1
            if zoom_step != 0:
                ax = mouse.x if mouse.y > TOOLBAR_HEIGHT else sw * 0.5
                ay = mouse.y if mouse.y > TOOLBAR_HEIGHT else (TOOLBAR_HEIGHT + (sh - TOOLBAR_HEIGHT) * 0.5)
                factor = 1.15 if zoom_step > 0 else (1.0 / 1.15)
                nx, ny, nz = apply_cursor_anchored_zoom(
                    camera.target.x, camera.target.y, camera.zoom, camera.zoom * factor, ax, ay
                )
                camera.target = Vector2(nx, ny)
                camera.zoom = nz
                persist_state()

            wheel = get_mouse_wheel_move()
            if abs(wheel) > 1e-4:
                if fonts_menu_open and check_collision_point_rec(mouse, fonts_list_rec):
                    fonts_scroll_y -= wheel * 28.0
                    max_scroll = max(0.0, len(family_names) * 24.0 - fonts_list_rec.height)
                    fonts_scroll_y = max(0.0, min(max_scroll, fonts_scroll_y))
                else:
                    factor = 1.12 ** wheel
                    nx, ny, nz = apply_cursor_anchored_zoom(
                        camera.target.x,
                        camera.target.y,
                        camera.zoom,
                        camera.zoom * factor,
                        mouse.x,
                        mouse.y,
                    )
                    camera.target = Vector2(nx, ny)
                    camera.zoom = nz
                    zoom_save_deadline = time.monotonic() + 0.35

            if zoom_save_deadline is not None and time.monotonic() >= zoom_save_deadline:
                zoom_save_deadline = None
                persist_state()

            # Precompute world port caches for hit-testing & rendering
            port_cache: Dict[str, Tuple[Dict[str, Tuple[float, float, str]], Dict[str, Tuple[float, float, str]], float]] = {}
            for n in nodes:
                port_cache[n["id"]] = get_port_world_positions(n, conns)

            # LMB-only interaction handling
            lmb_pressed = is_mouse_button_pressed(MOUSE_BUTTON_LEFT)
            lmb_down = is_mouse_button_down(MOUSE_BUTTON_LEFT)
            lmb_released = is_mouse_button_released(MOUSE_BUTTON_LEFT)

            if lmb_pressed:
                consumed = False
                if check_collision_point_rec(mouse, toolbar_rec):
                    consumed = True
                    if check_collision_point_rec(mouse, btn_minus):
                        cx, cy, cz = apply_cursor_anchored_zoom(
                            camera.target.x,
                            camera.target.y,
                            camera.zoom,
                            camera.zoom / 1.15,
                            sw * 0.5,
                            TOOLBAR_HEIGHT + (sh - TOOLBAR_HEIGHT) * 0.5,
                        )
                        camera.target = Vector2(cx, cy)
                        camera.zoom = cz
                        persist_state()
                    elif check_collision_point_rec(mouse, btn_plus):
                        cx, cy, cz = apply_cursor_anchored_zoom(
                            camera.target.x,
                            camera.target.y,
                            camera.zoom,
                            camera.zoom * 1.15,
                            sw * 0.5,
                            TOOLBAR_HEIGHT + (sh - TOOLBAR_HEIGHT) * 0.5,
                        )
                        camera.target = Vector2(cx, cy)
                        camera.zoom = cz
                        persist_state()
                    elif check_collision_point_rec(mouse, btn_fit):
                        cx, cy, cz = compute_fit_camera(nodes, sw, sh, TOOLBAR_HEIGHT)
                        camera.target = Vector2(cx, cy)
                        camera.zoom = cz
                        persist_state()
                    elif check_collision_point_rec(mouse, btn_hl):
                        toggle_highlight_mode(arch_data, selected_node_id, selected_edge_id)
                        persist_state()
                    elif check_collision_point_rec(mouse, btn_legend):
                        ui_state["legend_visible"] = not ui_state.get("legend_visible", True)
                        persist_state()
                    elif check_collision_point_rec(mouse, btn_fonts):
                        fonts_menu_open = not fonts_menu_open
                    elif selected_edge_id and check_collision_point_rec(mouse, btn_del_edge):
                        if delete_connection(arch_data, selected_edge_id):
                            selected_edge_id = None
                            apply_selection_highlight(arch_data, selected_node_id, None)
                            persist_state()
                    elif check_collision_point_rec(mouse, btn_save):
                        persist_state()

                elif fonts_menu_open and check_collision_point_rec(mouse, fonts_panel_rec):
                    consumed = True
                    # Family selection in scroll region
                    if check_collision_point_rec(mouse, fonts_list_rec):
                        rel_y = mouse.y - fonts_list_rec.y + fonts_scroll_y
                        idx = int(rel_y // 24.0)
                        if 0 <= idx < len(family_names):
                            fam = family_names[idx]
                            styles = grouped_fonts[fam]
                            chosen = styles[0]
                            for st in styles:
                                if st["style"].lower() == "regular":
                                    chosen = st
                                    break
                            new_cfg = dict(ui_state["font"])
                            new_cfg.update(
                                {
                                    "family": chosen["family"],
                                    "style": chosen["style"],
                                    "path": chosen["path"],
                                }
                            )
                            switch_font(new_cfg)
                    else:
                        # Style chips & size buttons inside fonts_panel_rec
                        cur_fam = ui_state["font"].get("family", "Default")
                        styles = grouped_fonts.get(cur_fam, [])
                        sx = fonts_panel_rec.x + 10.0
                        sy = fonts_panel_rec.y + 276.0
                        for st in styles[:4]:
                            s_rec = Rectangle(sx, sy, 78.0, 24.0)
                            if check_collision_point_rec(mouse, s_rec):
                                new_cfg = dict(ui_state["font"])
                                new_cfg.update(
                                    {"style": st["style"], "path": st["path"]}
                                )
                                switch_font(new_cfg)
                                break
                            sx += 84.0

                        # Size `-`, `+`, and presets
                        sz_minus = Rectangle(fonts_panel_rec.x + 10.0, fonts_panel_rec.y + 312.0, 30.0, 24.0)
                        sz_plus = Rectangle(fonts_panel_rec.x + 76.0, fonts_panel_rec.y + 312.0, 30.0, 24.0)
                        if check_collision_point_rec(mouse, sz_minus):
                            new_cfg = dict(ui_state["font"])
                            new_cfg["size"] = max(10, int(new_cfg.get("size", 14)) - 1)
                            switch_font(new_cfg)
                        elif check_collision_point_rec(mouse, sz_plus):
                            new_cfg = dict(ui_state["font"])
                            new_cfg["size"] = min(32, int(new_cfg.get("size", 14)) + 1)
                            switch_font(new_cfg)
                        else:
                            px = fonts_panel_rec.x + 10.0
                            py = fonts_panel_rec.y + 344.0
                            for preset in (10, 12, 14, 16, 18, 20, 24):
                                p_rec = Rectangle(px, py, 42.0, 24.0)
                                if check_collision_point_rec(mouse, p_rec):
                                    new_cfg = dict(ui_state["font"])
                                    new_cfg["size"] = preset
                                    switch_font(new_cfg)
                                    break
                                px += 48.0

                if not consumed:
                    fonts_menu_open = False
                    world_m = get_screen_to_world_2d(mouse, camera)

                    # 1. Check port hit (reverse node order so topmost wins)
                    hit_port = False
                    hit_r = PORT_HIT_RADIUS / max(0.35, camera.zoom)
                    for n in reversed(nodes):
                        lmap, rmap, _ = port_cache[n["id"]]
                        for pid, (px, py, _pt) in rmap.items():
                            if check_collision_point_circle(world_m, Vector2(px, py), hit_r):
                                linking_from = (n["id"], pid, "right")
                                hit_port = True
                                break
                        if hit_port:
                            break
                        for pid, (px, py, _pt) in lmap.items():
                            if check_collision_point_circle(world_m, Vector2(px, py), hit_r):
                                linking_from = (n["id"], pid, "left")
                                hit_port = True
                                break
                        if hit_port:
                            break

                    # 2. Check node card hit
                    if not hit_port:
                        hit_node: Optional[Dict[str, Any]] = None
                        for n in reversed(nodes):
                            g = n.get("gui", {})
                            _, _, rh = port_cache[n["id"]]
                            rec = Rectangle(float(g["x"]), float(g["y"]), float(g["width"]), rh)
                            if check_collision_point_rec(world_m, rec):
                                hit_node = n
                                break

                        if hit_node is not None:
                            selected_node_id = hit_node["id"]
                            selected_edge_id = None
                            apply_selection_highlight(arch_data, selected_node_id, None)
                            dragging_node_id = hit_node["id"]
                            node_drag_moved = False
                        else:
                            # 3. Check bezier wire hit
                            hit_edge: Optional[str] = None
                            best_d = 9.0 / max(0.35, camera.zoom)
                            for c in conns:
                                fn = c.get("from_node")
                                tn = c.get("to_node")
                                if fn not in port_cache or tn not in port_cache:
                                    continue
                                _, frm_r, _ = port_cache[fn]
                                to_l, _, _ = port_cache[tn]
                                if c.get("from_port") not in frm_r or c.get("to_port") not in to_l:
                                    continue
                                fx, fy, _ = frm_r[c["from_port"]]
                                tx, ty, _ = to_l[c["to_port"]]
                                d = _sample_bezier_distance(world_m, Vector2(fx, fy), Vector2(tx, ty))
                                if d <= best_d:
                                    best_d = d
                                    hit_edge = c["id"]

                            if hit_edge is not None:
                                selected_edge_id = hit_edge
                                selected_node_id = None
                                apply_selection_highlight(arch_data, None, selected_edge_id)
                                persist_state()
                            else:
                                panning_canvas = True
                                pan_start_mouse = mouse
                                pan_moved = False

            if lmb_down:
                dx = mouse.x - last_mouse.x
                dy = mouse.y - last_mouse.y
                if dragging_node_id and dragging_node_id in nodes_by_id:
                    if abs(dx) > 0.01 or abs(dy) > 0.01:
                        g = nodes_by_id[dragging_node_id]["gui"]
                        g["x"] = round(float(g["x"]) + dx / camera.zoom, 2)
                        g["y"] = round(float(g["y"]) + dy / camera.zoom, 2)
                        node_drag_moved = True
                elif panning_canvas:
                    if math.hypot(mouse.x - pan_start_mouse.x, mouse.y - pan_start_mouse.y) > 4.0:
                        pan_moved = True
                    camera.target.x -= dx / camera.zoom
                    camera.target.y -= dy / camera.zoom

            if lmb_released:
                if linking_from is not None:
                    world_m = get_screen_to_world_2d(mouse, camera)
                    hit_r = PORT_HIT_RADIUS / max(0.35, camera.zoom)
                    fn_id, fp_id, f_side = linking_from
                    created = False
                    for n in reversed(nodes):
                        lmap, rmap, _ = port_cache[n["id"]]
                        target_map = lmap if f_side == "right" else rmap
                        t_side = "left" if f_side == "right" else "right"
                        for pid, (px, py, _pt) in target_map.items():
                            if check_collision_point_circle(world_m, Vector2(px, py), hit_r):
                                new_edge = create_manual_connection(
                                    arch_data, fn_id, fp_id, f_side, n["id"], pid, t_side
                                )
                                if new_edge is not None:
                                    selected_edge_id = new_edge["id"]
                                    selected_node_id = None
                                    apply_selection_highlight(arch_data, None, selected_edge_id)
                                    persist_state()
                                created = True
                                break
                        if created:
                            break
                    linking_from = None

                if dragging_node_id is not None:
                    if node_drag_moved:
                        persist_state()
                    else:
                        persist_state()
                    dragging_node_id = None

                if panning_canvas:
                    if not pan_moved:
                        selected_node_id = None
                        selected_edge_id = None
                        apply_selection_highlight(arch_data, None, None)
                    persist_state()
                    panning_canvas = False

            last_mouse = mouse

            # =================================================================
            # Render Frame
            # =================================================================
            begin_drawing()
            clear_background(Color(18, 20, 26, 255))

            begin_mode_2d(camera)

            # World-space zoom-scaled background grid
            top_left_w = get_screen_to_world_2d(Vector2(0.0, TOOLBAR_HEIGHT), camera)
            bot_right_w = get_screen_to_world_2d(Vector2(sw, sh), camera)
            grid_step = 40.0
            if camera.zoom < 0.35:
                grid_step = 160.0
            elif camera.zoom < 0.65:
                grid_step = 80.0

            gx_start = math.floor(top_left_w.x / grid_step) * grid_step
            gy_start = math.floor(top_left_w.y / grid_step) * grid_step
            gx = gx_start
            while gx <= bot_right_w.x:
                is_major = abs(round(gx / (grid_step * 4.0)) * (grid_step * 4.0) - gx) < 0.5
                col = Color(38, 44, 58, 255) if is_major else Color(26, 30, 40, 255)
                draw_line_ex(Vector2(gx, top_left_w.y), Vector2(gx, bot_right_w.y), 1.0 / camera.zoom, col)
                gx += grid_step
            gy = gy_start
            while gy <= bot_right_w.y:
                is_major = abs(round(gy / (grid_step * 4.0)) * (grid_step * 4.0) - gy) < 0.5
                col = Color(38, 44, 58, 255) if is_major else Color(26, 30, 40, 255)
                draw_line_ex(Vector2(top_left_w.x, gy), Vector2(bot_right_w.x, gy), 1.0 / camera.zoom, col)
                gy += grid_step

            # Draw edges (dimmed first, highlighted on top)
            hl_mode = ui_state.get("highlight_mode", "keep")
            has_any_hl = hl_mode == "keep" and any(c.get("highlighted", False) for c in conns)

            for pass_hl in (False, True):
                for c in conns:
                    is_hl = bool(c.get("highlighted", False)) and hl_mode == "keep"
                    if is_hl != pass_hl:
                        continue
                    fn = c.get("from_node")
                    tn = c.get("to_node")
                    if fn not in port_cache or tn not in port_cache:
                        continue
                    _, frm_r, _ = port_cache[fn]
                    to_l, _, _ = port_cache[tn]
                    fp = c.get("from_port", "")
                    tp = c.get("to_port", "")
                    if fp not in frm_r or tp not in to_l:
                        continue
                    fx, fy, _ = frm_r[fp]
                    tx, ty, _ = to_l[tp]

                    if c.get("id") == selected_edge_id:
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

                    edge_col = type_to_color(c.get("data_type", ""), color_codes, alpha)
                    _draw_bezier_arrow(Vector2(fx, fy), Vector2(tx, ty), thick, edge_col, camera.zoom)

            # Live link preview while dragging from a port
            if linking_from is not None:
                fn_id, fp_id, f_side = linking_from
                if fn_id in port_cache:
                    lmap, rmap, _ = port_cache[fn_id]
                    src_pos = (rmap if f_side == "right" else lmap).get(fp_id)
                    if src_pos:
                        wm = get_screen_to_world_2d(mouse, camera)
                        p_a = Vector2(src_pos[0], src_pos[1])
                        if f_side == "right":
                            _draw_bezier_arrow(p_a, wm, 2.5, Color(255, 220, 120, 230), camera.zoom)
                        else:
                            _draw_bezier_arrow(wm, p_a, 2.5, Color(255, 220, 120, 230), camera.zoom)

            # Draw node cards
            for n in nodes:
                nid = n["id"]
                g = n.get("gui", {})
                nx = float(g.get("x", 0.0))
                ny = float(g.get("y", 0.0))
                nw = float(g.get("width", 260.0))
                lmap, rmap, rh = port_cache[nid]
                left_ports, right_ports = resolve_node_ports(n, conns)

                is_sel = nid == selected_node_id
                card_rec = Rectangle(nx, ny, nw, rh)
                draw_rectangle_rounded(card_rec, 0.06, 8, Color(30, 34, 44, 245))

                hdr_hex = pair_colors.get(n.get("file_pair", ""), "#457B9D")
                hdr_col = hex_to_color(hdr_hex, 235)
                draw_rectangle_rounded(
                    Rectangle(nx, ny, nw, HEADER_HEIGHT), 0.14, 6, hdr_col
                )

                border_col = Color(255, 209, 102, 255) if is_sel else Color(72, 82, 102, 255)
                border_thick = 2.4 if is_sel else 1.2
                draw_rectangle_rounded_lines_ex(card_rec, 0.06, 8, border_thick, border_col)

                # Title & kind badge
                title = n.get("name", nid)
                if n.get("parent"):
                    parent_short = n["parent"].split("::")[-1]
                    title = f"{parent_short}::{title}"
                draw_ui_text(title, nx + 10.0, ny + 6.0, font_size, Color(250, 252, 255, 255))

                kind_txt = str(n.get("kind", ""))
                kind_w = measure_text_ex(active_font, kind_txt, max(10.0, font_size - 3.0), 1.0).x
                badge_rec = Rectangle(nx + nw - kind_w - 16.0, ny + 5.0, kind_w + 10.0, 18.0)
                draw_rectangle_rounded(badge_rec, 0.35, 4, Color(18, 22, 30, 190))
                draw_ui_text(
                    kind_txt,
                    badge_rec.x + 5.0,
                    badge_rec.y + 2.0,
                    max(10.0, font_size - 3.0),
                    Color(225, 232, 245, 240),
                )

                # Left & Right ports
                port_font = max(10.0, font_size - 2.0)
                for p in left_ports:
                    px, py, ptype = lmap[p["id"]]
                    pcol = type_to_color(ptype, color_codes)
                    draw_circle(int(round(px)), int(round(py)), PORT_RADIUS, pcol)
                    draw_ui_text(
                        p["label"][:22],
                        px + 10.0,
                        py - port_font * 0.5,
                        port_font,
                        Color(208, 216, 230, 240),
                    )

                for p in right_ports:
                    px, py, ptype = rmap[p["id"]]
                    pcol = type_to_color(ptype, color_codes)
                    draw_circle(int(round(px)), int(round(py)), PORT_RADIUS, pcol)
                    lbl = p["label"][:22]
                    lw = measure_text_ex(active_font, lbl, port_font, 1.0).x
                    draw_ui_text(
                        lbl,
                        px - 10.0 - lw,
                        py - port_font * 0.5,
                        port_font,
                        Color(208, 216, 230, 240),
                    )

                # Container pills at bottom of card
                conts = n.get("containers", [])
                if conts:
                    n_rows = max(len(left_ports), len(right_ports), 1)
                    pill_y = ny + HEADER_HEIGHT + 16.0 + n_rows * PORT_ROW_HEIGHT + 4.0
                    pill_x = nx + 10.0
                    pill_col = hex_to_color(color_codes.get("types", {}).get("container", "#FFB703"), 55)
                    pill_border = hex_to_color(color_codes.get("types", {}).get("container", "#FFB703"), 200)
                    for idx, cont in enumerate(conts):
                        tag = f"{cont['container_type']}<{','.join(cont.get('element_or_kv_types', []))}>"
                        if cont.get("capacity") is not None:
                            tag = f"{cont['name']}[{cont['capacity']}]"
                        tag = tag[:28]
                        tw = measure_text_ex(active_font, tag, max(10.0, font_size - 3.0), 1.0).x + 10.0
                        if pill_x + tw > nx + nw - 8.0:
                            pill_x = nx + 10.0
                            pill_y += 22.0
                        prec = Rectangle(pill_x, pill_y, tw, 18.0)
                        draw_rectangle_rounded(prec, 0.35, 4, pill_col)
                        draw_rectangle_rounded_lines_ex(prec, 0.35, 4, 1.0, pill_border)
                        draw_ui_text(
                            tag,
                            prec.x + 5.0,
                            prec.y + 2.0,
                            max(10.0, font_size - 3.0),
                            Color(255, 224, 130, 255),
                        )
                        pill_x += tw + 6.0

            end_mode_2d()

            # =================================================================
            # Screen-Space Toolbar, Legend, and Fonts Submenu
            # =================================================================
            draw_rectangle_rec(toolbar_rec, Color(24, 27, 36, 250))
            draw_line(0, int(TOOLBAR_HEIGHT), int(sw), int(TOOLBAR_HEIGHT), Color(60, 68, 86, 255))
            draw_ui_text("Call_Of_Gody Arch", 14.0, 12.0, 15.0, Color(240, 244, 252, 255))

            def draw_btn(rec: Rectangle, label: str, active: bool = False) -> None:
                bg = Color(68, 92, 132, 255) if active else Color(42, 48, 62, 255)
                if check_collision_point_rec(mouse, rec):
                    bg = Color(80, 108, 154, 255)
                draw_rectangle_rounded(rec, 0.2, 4, bg)
                draw_rectangle_rounded_lines_ex(rec, 0.2, 4, 1.0, Color(92, 104, 128, 255))
                tw = measure_text_ex(active_font, label, 13.0, 1.0).x
                draw_ui_text(label, rec.x + (rec.width - tw) * 0.5, rec.y + 7.0, 13.0, Color(236, 242, 252, 255))

            draw_btn(btn_minus, "-")
            zoom_lbl = f"{int(round(camera.zoom * 100))}%"
            draw_ui_text(zoom_lbl, 220.0, 14.0, 14.0, Color(210, 220, 238, 255))
            draw_btn(btn_plus, "+")
            draw_btn(btn_fit, "Fit (R)")
            hl_label = f"Highlight: {ui_state.get('highlight_mode', 'keep').upper()} (H)"
            draw_btn(btn_hl, hl_label, ui_state.get("highlight_mode", "keep") == "keep")
            draw_btn(btn_legend, "Legend (L)", bool(ui_state.get("legend_visible", True)))
            draw_btn(btn_fonts, "Fonts", fonts_menu_open)
            if selected_edge_id:
                draw_btn(btn_del_edge, "Delete Edge", True)
            draw_btn(btn_save, "Save")

            # Color Legend Panel
            if ui_state.get("legend_visible", True):
                types_map = color_codes.get("types", {})
                leg_w = 230.0
                leg_h = 34.0 + (len(pair_colors) + len(types_map)) * 20.0 + 26.0
                leg_x = sw - leg_w - 14.0
                leg_y = TOOLBAR_HEIGHT + 14.0
                leg_rec = Rectangle(leg_x, leg_y, leg_w, leg_h)
                draw_rectangle_rounded(leg_rec, 0.04, 6, Color(24, 28, 38, 232))
                draw_rectangle_rounded_lines_ex(leg_rec, 0.04, 6, 1.0, Color(72, 82, 102, 255))
                cy = leg_y + 10.0
                draw_ui_text("File Pairs", leg_x + 12.0, cy, 13.0, Color(240, 244, 252, 255))
                cy += 20.0
                for pk, phex in pair_colors.items():
                    draw_rectangle(int(leg_x + 14), int(cy + 2), 12, 12, hex_to_color(phex))
                    draw_ui_text(pk, leg_x + 34.0, cy, 12.0, Color(215, 222, 235, 245))
                    cy += 20.0
                cy += 6.0
                draw_ui_text("Types & Containers", leg_x + 12.0, cy, 13.0, Color(240, 244, 252, 255))
                cy += 20.0
                for tk, thex in types_map.items():
                    draw_rectangle(int(leg_x + 14), int(cy + 2), 12, 12, hex_to_color(thex))
                    draw_ui_text(tk, leg_x + 34.0, cy, 12.0, Color(215, 222, 235, 245))
                    cy += 20.0

            # Fonts Submenu Dropdown
            if fonts_menu_open:
                draw_rectangle_rounded(fonts_panel_rec, 0.03, 6, Color(26, 30, 42, 248))
                draw_rectangle_rounded_lines_ex(fonts_panel_rec, 0.03, 6, 1.2, Color(96, 112, 140, 255))
                cur_font = ui_state["font"]
                draw_ui_text(
                    f"Font: {cur_font['family']} ({cur_font['style']}, {cur_font['size']}px)",
                    fonts_panel_rec.x + 12.0,
                    fonts_panel_rec.y + 12.0,
                    13.0,
                    Color(240, 244, 252, 255),
                )
                draw_ui_text(
                    f"Discovered Families ({len(family_names)}) - Scroll:",
                    fonts_panel_rec.x + 12.0,
                    fonts_panel_rec.y + 32.0,
                    12.0,
                    Color(175, 186, 206, 255),
                )

                draw_rectangle_rec(fonts_list_rec, Color(18, 21, 29, 255))
                begin_scissor_mode(
                    int(fonts_list_rec.x),
                    int(fonts_list_rec.y),
                    int(fonts_list_rec.width),
                    int(fonts_list_rec.height),
                )
                for idx, fam in enumerate(family_names):
                    iy = fonts_list_rec.y + idx * 24.0 - fonts_scroll_y
                    if iy + 24.0 < fonts_list_rec.y or iy > fonts_list_rec.y + fonts_list_rec.height:
                        continue
                    is_cur = fam == cur_font["family"]
                    if is_cur:
                        draw_rectangle(
                            int(fonts_list_rec.x + 2),
                            int(iy + 1),
                            int(fonts_list_rec.width - 4),
                            22,
                            Color(64, 90, 134, 230),
                        )
                    draw_ui_text(fam[:34], fonts_list_rec.x + 8.0, iy + 4.0, 13.0, Color(230, 236, 248, 255))
                end_scissor_mode()

                # Style chips
                styles = grouped_fonts.get(cur_font["family"], [])
                sx = fonts_panel_rec.x + 10.0
                sy = fonts_panel_rec.y + 276.0
                for st in styles[:4]:
                    s_rec = Rectangle(sx, sy, 78.0, 24.0)
                    draw_btn(s_rec, st["style"][:10], st["style"] == cur_font["style"])
                    sx += 84.0

                # Size controls
                draw_btn(Rectangle(fonts_panel_rec.x + 10.0, fonts_panel_rec.y + 312.0, 30.0, 24.0), "-")
                draw_ui_text(f"{cur_font['size']}px", fonts_panel_rec.x + 44.0, fonts_panel_rec.y + 316.0, 13.0, Color(235, 240, 250, 255))
                draw_btn(Rectangle(fonts_panel_rec.x + 76.0, fonts_panel_rec.y + 312.0, 30.0, 24.0), "+")
                px = fonts_panel_rec.x + 10.0
                py = fonts_panel_rec.y + 344.0
                for preset in (10, 12, 14, 16, 18, 20, 24):
                    draw_btn(Rectangle(px, py, 42.0, 24.0), str(preset), int(cur_font["size"]) == preset)
                    px += 48.0

            end_drawing()

        persist_state()
    finally:
        if is_custom_font:
            unload_font(active_font)
        close_window()


# =============================================================================
# Entry Point
# =============================================================================


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Call_Of_Gody Architecture Map GUI and Headless CLI"
    )
    parser.add_argument(
        "--command",
        "--commands",
        "--comand",
        dest="command",
        nargs="+",
        help="Read-only query command (e.g. Bullet::collision, pair entities, add Bullet, diff)",
    )
    parser.add_argument(
        "--diff",
        action="store_true",
        help="Compare live include/ and src/ C++ code against arch_map.json (read-only)",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.diff:
        return run_diff_cli(DEFAULT_MAP_PATH, ROOT_DIR)

    if args.command:
        cmd_str = " ".join(args.command).strip()
        return run_command_cli(cmd_str, DEFAULT_MAP_PATH, ROOT_DIR)

    run_gui(DEFAULT_MAP_PATH)
    return 0


if __name__ == "__main__":
    sys.exit(main())
