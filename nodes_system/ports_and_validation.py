"""Port resolution, node card layout height, frame caches, and connection validation."""

from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from .constants import (
    CARD_DEFAULT_WIDTH,
    CARD_MIN_DESC_WIDTH,
    CARD_MIN_PORT_GAP,
    DEFAULT_CHAR_WIDTH_RATIO,
    DESC_MAX_LINES,
    HEADER_HEIGHT,
    LOOP_PORT_NAMES,
    NODE_PAD_X,
    PORT_ROW_HEIGHT,
)
from .font_manager import estimate_headless_text_width, pop_last_grapheme, split_graphemes
from .godot_safety import (
    STL_CONTAINER_NAMES,
    is_stl_container_type,
    validate_connection_godot_safety,
)

MeasureTextFn = Callable[[str, float], float]

_MAP_CONTAINERS = frozenset(
    {
        "std::unordered_map",
        "std::map",
        "std::multimap",
        "std::unordered_multimap",
    }
)


def _default_measure_text(text: str, size: float) -> float:
    """Deterministic fallback text width estimator when no font metric fn is supplied."""
    return estimate_headless_text_width(text, size)


def compute_layout_metrics(font_size: float = 14.0) -> Dict[str, float]:
    """Compute scaled layout metrics for node headers, ports, pills, and descriptions."""
    fs = max(10.0, float(font_size))
    header_height = max(HEADER_HEIGHT, fs + 12.0)
    port_font = max(10.0, fs - 2.0)
    port_row_height = max(PORT_ROW_HEIGHT, port_font + 8.0)
    badge_font = max(10.0, fs - 3.0)
    pill_height = max(18.0, badge_font + 6.0)
    pill_row_height = pill_height + 6.0
    top_pad = max(12.0, port_row_height * 0.6)
    port_gap = max(CARD_MIN_PORT_GAP, fs * 1.5)
    desc_font = max(10.0, fs - 2.0)
    desc_line_height = desc_font + 4.0
    return {
        "font_size": fs,
        "header_height": header_height,
        "port_font": port_font,
        "port_row_height": port_row_height,
        "badge_font": badge_font,
        "pill_height": pill_height,
        "pill_row_height": pill_row_height,
        "top_pad": top_pad,
        "port_gap": port_gap,
        "desc_font": desc_font,
        "desc_line_height": desc_line_height,
    }


def wrap_description_lines(
    description: str,
    max_width: float,
    font_size: float,
    measure_text: Optional[MeasureTextFn] = None,
) -> List[str]:
    """Word-wrap `description` to `max_width`, capped at `DESC_MAX_LINES` with `...`."""
    text = (description or "").strip()
    if not text:
        return []
    mfn = measure_text or _default_measure_text
    limit_w = max(20.0, float(max_width))
    lines: List[str] = []
    for para in text.splitlines():
        words = para.split()
        if not words:
            continue
        current = ""
        for word in words:
            cand = f"{current} {word}" if current else word
            if mfn(cand, font_size) <= limit_w:
                current = cand
                continue
            if current:
                lines.append(current)
                current = ""
            if mfn(word, font_size) <= limit_w:
                current = word
            else:
                chunk = ""
                for ch in split_graphemes(word):
                    if chunk and mfn(chunk + ch, font_size) > limit_w:
                        lines.append(chunk)
                        chunk = ch
                    else:
                        chunk += ch
                current = chunk
        if current:
            lines.append(current)
    if len(lines) > DESC_MAX_LINES:
        lines = lines[:DESC_MAX_LINES]
        tail = lines[-1].rstrip()
        while tail and mfn(tail + "...", font_size) > limit_w:
            tail = pop_last_grapheme(tail).rstrip()
        lines[-1] = (tail + "...") if tail else "..."
    return lines


def resolve_node_ports(
    node: Dict[str, Any], connections: List[Dict[str, Any]]
) -> Tuple[List[Dict[str, str]], List[Dict[str, str]]]:
    """Resolve left (input) and right (output/member) ports per SPEC §3.3."""
    nid = node["id"]
    kind = node.get("kind", "")
    left_ports: List[Dict[str, str]] = []
    left_seen: Set[str] = set()
    right_ports: List[Dict[str, str]] = []
    right_seen: Set[str] = set()

    if kind == "loop":
        loop_info = node.get("loop_info") or {}
        for pid, lbl, dtype in (
            ("loop_in", "loop_in: flow", "flow"),
            (
                "collection",
                f"collection: {loop_info.get('collection') or 'container'}",
                "container",
            ),
            ("condition", "condition: bool", "bool"),
        ):
            left_seen.add(pid)
            left_ports.append({"id": pid, "label": lbl, "type": dtype})

        iter_var = loop_info.get("iterator_var") or "item"
        iter_type = str(loop_info.get("iterator_type") or "").strip() or "auto"
        for pid, lbl, dtype in (
            ("item_out", f"item_out ({iter_var})", iter_type),
            ("index_out", "index_out: size_t", "size_t"),
            ("body", "body: flow", "flow"),
            ("loop_out", "loop_out: flow", "flow"),
            ("symbol", "symbol", "loop"),
        ):
            right_seen.add(pid)
            right_ports.append({"id": pid, "label": lbl, "type": dtype})
    else:
        for p in node.get("parameters", []):
            pname = p["name"]
            if pname not in left_seen:
                left_seen.add(pname)
                left_ports.append(
                    {"id": pname, "label": f"{pname}: {p['type']}", "type": p["type"]}
                )

        if kind in ("global", "container"):
            vname = node.get("name", "")
            if vname and vname not in left_seen:
                vtype = "container"
                if node.get("members"):
                    vtype = node["members"][0].get("type", vtype)
                left_seen.add(vname)
                left_ports.append(
                    {"id": vname, "label": f"{vname}: {vtype}", "type": vtype}
                )

        if "callee" not in left_seen:
            left_seen.add("callee")
            left_ports.append({"id": "callee", "label": "callee", "type": "void"})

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
                    "type": str(ret_type or kind or "void"),
                }
            )

    for c in connections:
        if c.get("to_node") == nid:
            tp = c.get("to_port", "")
            if tp and tp not in left_seen:
                left_seen.add(tp)
                dtype = c.get("data_type", "void")
                left_ports.append({"id": tp, "label": tp, "type": dtype})
        if c.get("from_node") == nid:
            fp = c.get("from_port", "")
            if fp and fp not in right_seen:
                right_seen.add(fp)
                dtype = c.get("data_type", "void")
                right_ports.append({"id": fp, "label": fp, "type": dtype})

    return left_ports, right_ports


def _get_node_loop_pills(node: Dict[str, Any]) -> List[str]:
    """Collect display strings for loop indicator pills on a node card."""
    pills: List[str] = []
    if node.get("kind") == "loop":
        li = node.get("loop_info") or {}
        ltype = li.get("loop_type", "for_each")
        coll = (
            li.get("collection") or li.get("condition") or li.get("iterator_var") or ""
        )
        pills.append(f"LOOP: {ltype} {coll}".strip())
    for lp in node.get("loops", []) or []:
        ltype = lp.get("loop_type", "for_each")
        coll = (
            lp.get("collection") or lp.get("condition") or lp.get("iterator_var") or ""
        )
        pills.append(f"LOOP: {ltype} {coll}".strip())
    return pills


def _get_node_container_tags(node: Dict[str, Any]) -> List[str]:
    """Collect display strings for container pills on a node card."""
    cont_tags: List[str] = []
    for cont in node.get("containers", []):
        if cont.get("capacity") is not None:
            cont_tags.append(f"{cont['name']}[{cont['capacity']}]")
        else:
            cont_tags.append(
                f"{cont['container_type']}<{','.join(cont.get('element_or_kv_types', []))}>"
            )
    return cont_tags


def _estimate_pill_rows(
    tags: List[str],
    card_width: float,
    badge_font: float = 11.0,
    measure_text: Optional[MeasureTextFn] = None,
) -> int:
    """Estimate wrapped pill row count for a node card of `card_width`."""
    if not tags:
        return 0
    mfn = measure_text or _default_measure_text
    rows = 1
    x = 10.0
    max_x = max(180.0, float(card_width) - 8.0)
    for tag in tags:
        est_w = mfn(tag, badge_font) + 10.0
        if x > 10.0 and x + est_w > max_x:
            rows += 1
            x = 10.0
        x += est_w + 6.0
    return rows


def compute_node_render_width(
    node: Dict[str, Any],
    left_ports: List[Dict[str, str]],
    right_ports: List[Dict[str, str]],
    font_size: float = 14.0,
    measure_text: Optional[MeasureTextFn] = None,
) -> float:
    """Compute non-overlapping card width from full title, badges, port labels, pills, and description."""
    metrics = compute_layout_metrics(font_size)
    mfn = measure_text or _default_measure_text
    fs = metrics["font_size"]
    badge_fs = metrics["badge_font"]
    port_fs = metrics["port_font"]
    port_gap = metrics["port_gap"]

    title = str(node.get("name", node.get("id", "")))
    if node.get("parent"):
        parent_short = str(node["parent"]).split("::")[-1]
        title = f"{parent_short}::{title}"
    title_w = mfn(title, fs)
    kind_txt = "LOOP" if node.get("kind") == "loop" else str(node.get("kind", ""))
    badges_w = mfn(kind_txt, badge_fs) + 12.0
    if node.get("manual", False):
        man_fs = max(10.0, fs - 4.0)
        badges_w += mfn("MANUAL", man_fs) + 10.0 + 4.0
    req_w = 10.0 + title_w + 14.0 + badges_w + 8.0

    n_rows = max(len(left_ports), len(right_ports))
    for idx in range(n_rows):
        lp_lbl = left_ports[idx]["label"] if idx < len(left_ports) else ""
        rp_lbl = right_ports[idx]["label"] if idx < len(right_ports) else ""
        lw = mfn(lp_lbl, port_fs) if lp_lbl else 0.0
        rw = mfn(rp_lbl, port_fs) if rp_lbl else 0.0
        if lp_lbl and rp_lbl:
            row_w = 12.0 + lw + port_gap + rw + 12.0
        else:
            row_w = 12.0 + max(lw, rw) + 24.0
        if row_w > req_w:
            req_w = row_w

    for tag in _get_node_container_tags(node) + _get_node_loop_pills(node):
        pill_w = mfn(tag, badge_fs) + 12.0
        if pill_w + 20.0 > req_w:
            req_w = pill_w + 20.0

    if str(node.get("description") or "").strip():
        req_w = max(req_w, CARD_MIN_DESC_WIDTH)

    base_w = float(node.get("gui", {}).get("width", CARD_DEFAULT_WIDTH))
    return max(base_w, req_w)


def compute_node_render_height(
    node: Dict[str, Any],
    left_ports: List[Dict[str, str]],
    right_ports: List[Dict[str, str]],
    font_size: float = 14.0,
    measure_text: Optional[MeasureTextFn] = None,
    render_width: Optional[float] = None,
) -> float:
    """Compute final rendered card height including ports, pills, and wrapped description."""
    metrics = compute_layout_metrics(font_size)
    g = node.get("gui", {})
    base_h = float(g.get("height", 96.0))
    if g.get("collapsed", False):
        return metrics["header_height"] + 8.0
    n_rows = max(len(left_ports), len(right_ports), 1)
    nw = (
        float(render_width)
        if render_width is not None
        else compute_node_render_width(
            node, left_ports, right_ports, font_size=font_size, measure_text=measure_text
        )
    )

    cont_rows = _estimate_pill_rows(
        _get_node_container_tags(node), nw, metrics["badge_font"], measure_text
    )
    loop_rows = _estimate_pill_rows(
        _get_node_loop_pills(node), nw, metrics["badge_font"], measure_text
    )
    desc = str(node.get("description") or "").strip()
    desc_lines = (
        wrap_description_lines(
            desc, max(40.0, nw - 20.0), metrics["desc_font"], measure_text
        )
        if desc
        else []
    )
    desc_block_h = (
        len(desc_lines) * metrics["desc_line_height"] + 6.0 if desc_lines else 0.0
    )
    needed = (
        metrics["header_height"]
        + metrics["top_pad"]
        + n_rows * metrics["port_row_height"]
        + (cont_rows + loop_rows) * metrics["pill_row_height"]
        + desc_block_h
        + 10.0
    )
    return max(base_h, needed)


def compute_node_render_size(
    node: Dict[str, Any],
    connections: List[Dict[str, Any]],
    font_size: float = 14.0,
    measure_text: Optional[MeasureTextFn] = None,
) -> Tuple[float, float]:
    """Return `(render_width, render_height)` for a node card."""
    left_ports, right_ports = resolve_node_ports(node, connections)
    rw = compute_node_render_width(
        node, left_ports, right_ports, font_size=font_size, measure_text=measure_text
    )
    rh = compute_node_render_height(
        node,
        left_ports,
        right_ports,
        font_size=font_size,
        measure_text=measure_text,
        render_width=rw,
    )
    return rw, rh


def get_port_world_positions(
    node: Dict[str, Any],
    connections: List[Dict[str, Any]],
    font_size: float = 14.0,
    measure_text: Optional[MeasureTextFn] = None,
) -> Tuple[
    Dict[str, Tuple[float, float, str]],
    Dict[str, Tuple[float, float, str]],
    float,
]:
    """Return `(left_pos_map, right_pos_map, render_height)` in world coordinates."""
    metrics = compute_layout_metrics(font_size)
    left_ports, right_ports = resolve_node_ports(node, connections)
    rw = compute_node_render_width(
        node, left_ports, right_ports, font_size=font_size, measure_text=measure_text
    )
    render_h = compute_node_render_height(
        node,
        left_ports,
        right_ports,
        font_size=font_size,
        measure_text=measure_text,
        render_width=rw,
    )
    g = node.get("gui", {})
    nx = float(g.get("x", 0.0))
    ny = float(g.get("y", 0.0))

    left_map: Dict[str, Tuple[float, float, str]] = {}
    right_map: Dict[str, Tuple[float, float, str]] = {}

    if g.get("collapsed", False):
        cy = ny + render_h * 0.5
        for p in left_ports:
            left_map[p["id"]] = (nx, cy, p["type"])
        for p in right_ports:
            right_map[p["id"]] = (nx + rw, cy, p["type"])
        return left_map, right_map, render_h

    start_y = ny + metrics["header_height"] + metrics["top_pad"]
    row_h = metrics["port_row_height"]
    for idx, p in enumerate(left_ports):
        left_map[p["id"]] = (nx, start_y + idx * row_h, p["type"])
    for idx, p in enumerate(right_ports):
        right_map[p["id"]] = (nx + rw, start_y + idx * row_h, p["type"])

    return left_map, right_map, render_h


def rebuild_frame_caches(
    nodes: List[Dict[str, Any]],
    conns: List[Dict[str, Any]],
    font_size: float = 14.0,
    measure_text: Optional[MeasureTextFn] = None,
) -> Tuple[
    Dict[
        str,
        Tuple[
            Dict[str, Tuple[float, float, str]],
            Dict[str, Tuple[float, float, str]],
            float,
        ],
    ],
    Dict[str, Dict[str, Any]],
]:
    """Build fresh `(port_cache, nodes_by_id)` lookup maps for all current nodes."""
    nodes_by_id: Dict[str, Dict[str, Any]] = {}
    port_cache: Dict[
        str,
        Tuple[
            Dict[str, Tuple[float, float, str]],
            Dict[str, Tuple[float, float, str]],
            float,
        ],
    ] = {}
    for n in nodes:
        nid = n.get("id")
        if nid:
            nodes_by_id[nid] = n
            port_cache[nid] = get_port_world_positions(
                n, conns, font_size=font_size, measure_text=measure_text
            )
    return port_cache, nodes_by_id


def _format_container_type(cont: Dict[str, Any]) -> Tuple[str, Optional[str]]:
    """Format a structured container entry into `(full_type_str, element_type)`."""
    ctype = str(cont.get("container_type", "") or "").strip()
    elems = cont.get("element_or_kv_types", []) or []
    cap = cont.get("capacity")
    if ctype == "std::bitset" and cap is not None:
        return f"std::bitset<{cap}>", "bool"
    if ctype == "c_array" and elems and cap is not None:
        return f"{elems[0]} [{cap}]", elems[0]
    if ctype == "Ref" and elems:
        return f"Ref<{elems[0]}>", elems[0]
    if ctype == "std::array" and elems:
        if cap is not None:
            return f"std::array<{elems[0]}, {cap}>", elems[0]
        if len(elems) >= 2:
            return f"std::array<{elems[0]}, {elems[1]}>", elems[0]
        return f"std::array<{elems[0]}>", elems[0]
    if ctype in _MAP_CONTAINERS and len(elems) >= 2:
        return f"{ctype}<{elems[0]}, {elems[1]}>", elems[1]
    if ctype in STL_CONTAINER_NAMES and elems:
        joined = ", ".join(str(e) for e in elems)
        return f"{ctype}<{joined}>", elems[-1]
    return "container", elems[0] if elems else None


def _strip_cv_ref(t: str) -> str:
    """Strip leading/inline `const` and `&` qualifiers and collapse whitespace."""
    s = re.sub(r"\bconst\b", "", (t or "").strip())
    s = s.replace("&", "").strip()
    return " ".join(s.split())


def _is_container_type_str(t: str) -> bool:
    """Return True if `t` denotes a container or Ref<T> type string."""
    s = (t or "").strip()
    if not s:
        return False
    if s == "container" or "[" in s:
        return True
    stripped = _strip_cv_ref(s)
    if s.startswith("Ref<") or stripped.startswith("Ref<"):
        return True
    if is_stl_container_type(s):
        return True
    return any(
        stripped == prefix or stripped.startswith(f"{prefix}<")
        for prefix in STL_CONTAINER_NAMES
    )


def _are_types_compatible(
    src_type: str, dst_type: str, src_elem: Optional[str] = None
) -> bool:
    """Check whether `src_type` (or container element `src_elem`) can bind to `dst_type`."""
    s = (src_type or "").strip()
    d = (dst_type or "").strip()
    if not s or not d:
        return False

    # Control-flow & callable-symbol restrictions
    if s in ("flow", "callable_symbol", "loop") or d in (
        "flow",
        "callable_symbol",
        "loop",
    ):
        return s == d or (d == "flow" and s in ("flow", "callable_symbol"))

    if s == "void" or d == "void":
        return s == d

    s_base = _strip_cv_ref(s)
    d_base = _strip_cv_ref(d)

    if s == "auto" or d == "auto" or s_base == "auto" or d_base == "auto":
        return True

    if d == "container":
        return _is_container_type_str(s) or src_elem is not None

    if s == "container":
        return _is_container_type_str(d)

    if s == d:
        return True

    if s_base == d_base:
        # Avoid silent pointer-vs-value mismatch unless both are pointers
        if ("*" in s) == ("*" in d):
            return True

    # Safe numeric widening (never widen `bool` into numeric/vector types!)
    widening_map = {
        "int": {"float", "double", "int"},
        "size_t": {"int", "float", "double", "size_t", "uint64_t"},
        "float": {"double", "float"},
    }
    if s_base in widening_map and d_base in widening_map[s_base]:
        return True

    # Container element binding (e.g. `const String [2]` -> `const String &`)
    if src_elem:
        if _are_types_compatible(src_elem, d, None):
            return True

    return False


def validate_connection(
    arch_data: Dict[str, Any],
    from_node_id: str,
    from_port: str,
    to_node_id: str,
    to_port: str,
    check_duplicates: bool = True,
    allow_existing: bool = False,
) -> Tuple[bool, str]:
    """Validate a directed `from_node:from_port -> to_node:to_port` connection."""
    nodes_by_id = {n["id"]: n for n in arch_data.get("nodes", [])}
    if from_node_id not in nodes_by_id or to_node_id not in nodes_by_id:
        return False, "invalid connection: unknown source or target node"

    if from_node_id == to_node_id and from_port == to_port:
        return False, "invalid connection: cannot connect port to itself"

    conns = arch_data.get("connections", [])
    existing_match: Optional[Dict[str, Any]] = None
    for c in conns:
        if (
            c.get("from_node") == from_node_id
            and c.get("from_port") == from_port
            and c.get("to_node") == to_node_id
            and c.get("to_port") == to_port
        ):
            existing_match = c
            if check_duplicates:
                return False, "invalid connection: duplicate edge already exists"
            break

    fn = nodes_by_id[from_node_id]
    tn = nodes_by_id[to_node_id]

    # 1. Resolve outgoing source type
    src_type: Optional[str] = None
    src_elem: Optional[str] = None
    fkind = fn.get("kind", "")

    if fkind == "loop":
        if from_port == "item_out":
            loop_info = fn.get("loop_info") or {}
            src_type = str(loop_info.get("iterator_type") or "auto").strip() or "auto"
            coll_name = loop_info.get("collection") or ""
            for n in arch_data.get("nodes", []):
                for cont in n.get("containers", []):
                    if cont.get("name") == coll_name and cont.get(
                        "element_or_kv_types"
                    ):
                        src_elem = cont["element_or_kv_types"][-1]
                        break
        elif from_port == "index_out":
            src_type = "size_t"
        elif from_port in ("body", "loop_out"):
            src_type = "flow"
        elif from_port == "symbol":
            src_type = "loop"
    else:
        if from_port == "return":
            src_type = fn.get("return_type") or "void"
        if src_type is None:
            for p in fn.get("parameters", []):
                if p.get("name") == from_port:
                    src_type = p.get("type")
                    break
        if src_type is None:
            for cont in fn.get("containers", []):
                if cont.get("name") == from_port:
                    src_type, src_elem = _format_container_type(cont)
                    break
        if src_type is None:
            for m in fn.get("members", []):
                if m.get("name") == from_port:
                    src_type = m.get("type")
                    break
        if src_type is None and from_port == "symbol":
            if fkind == "enum":
                src_type = fn.get("name", "enum")
            elif fkind in ("global", "container"):
                if fn.get("containers"):
                    src_type, src_elem = _format_container_type(fn["containers"][0])
                elif fn.get("members"):
                    src_type = fn["members"][0].get("type", "void")
                else:
                    src_type = "container"
            elif fkind in ("class", "struct"):
                src_type = fn.get("name", "class")
            elif fkind in ("function", "method"):
                src_type = "callable_symbol"
            else:
                src_type = fkind or "void"

    if src_type is None and allow_existing and existing_match is not None:
        src_type = existing_match.get("data_type") or "void"
    if src_type is None:
        src_type = "void"

    # 2. Resolve target port types & check Godot STL container memory safety first
    dst_member_type: Optional[str] = None
    for m in tn.get("members", []):
        if m.get("name") == to_port:
            dst_member_type = m.get("type")
            break
    if dst_member_type is None:
        for cont in tn.get("containers", []):
            if cont.get("name") == to_port:
                dst_member_type, _ = _format_container_type(cont)
                break

    dst_type: Optional[str] = None
    for p in tn.get("parameters", []):
        if p.get("name") == to_port:
            dst_type = p.get("type")
            break
    if dst_type is None and allow_existing and existing_match is not None:
        dst_type = existing_match.get("data_type")

    safety_ok, safety_err = validate_connection_godot_safety(
        src_type,
        dst_member_type or dst_type,
        existing_data_type=(
            existing_match.get("data_type")
            if (allow_existing and existing_match is not None)
            else None
        ),
        arch_data=arch_data,
    )
    if not safety_ok:
        return False, f"invalid connection: {safety_err}"

    # 3. Check target port rules
    tkind = tn.get("kind", "")
    if tkind == "loop":
        if to_port == "loop_in":
            if src_type in ("flow", "callable_symbol"):
                return True, ""
            return False, f"invalid connection: cannot connect {src_type} -> flow"
        if to_port == "collection":
            if _are_types_compatible(src_type, "container", src_elem):
                return True, ""
            return False, f"invalid connection: cannot connect {src_type} -> container"
        if to_port == "condition":
            if _are_types_compatible(src_type, "bool", src_elem):
                return True, ""
            return False, f"invalid connection: cannot connect {src_type} -> bool"

    # Structural / member-access targets
    if to_port == "callee":
        return True, ""
    if to_port == "symbol" and tkind in ("class", "struct", "enum"):
        return True, ""

    if (
        tkind in ("global", "container", "class", "struct")
        and dst_member_type is not None
    ):
        if (
            allow_existing
            and existing_match is not None
            and existing_match.get("relation") in ("member_read", "member_write")
            and not existing_match.get("manual", False)
        ):
            return True, ""
        if _are_types_compatible(src_type, dst_member_type, src_elem):
            return True, ""
        return (
            False,
            f"invalid connection: cannot connect {src_type} -> {dst_member_type}",
        )

    if dst_type is None:
        return False, f"invalid connection: unknown target port `{to_port}`"

    if _are_types_compatible(src_type, dst_type, src_elem):
        return True, ""
    return False, f"invalid connection: cannot connect {src_type} -> {dst_type}"


def find_invalid_connections(
    arch_data: Dict[str, Any],
) -> List[Tuple[Dict[str, Any], str]]:
    """Audit all existing connections in `arch_data` and return `[(edge, err), ...]`."""
    invalid: List[Tuple[Dict[str, Any], str]] = []
    for c in arch_data.get("connections", []):
        ok, err = validate_connection(
            arch_data,
            str(c.get("from_node", "")),
            str(c.get("from_port", "")),
            str(c.get("to_node", "")),
            str(c.get("to_port", "")),
            check_duplicates=False,
            allow_existing=True,
        )
        if not ok:
            invalid.append((c, err))
    return invalid


__all__ = [
    "MeasureTextFn",
    "_default_measure_text",
    "compute_layout_metrics",
    "wrap_description_lines",
    "resolve_node_ports",
    "_get_node_loop_pills",
    "_get_node_container_tags",
    "_estimate_pill_rows",
    "compute_node_render_width",
    "compute_node_render_height",
    "compute_node_render_size",
    "get_port_world_positions",
    "rebuild_frame_caches",
    "_format_container_type",
    "_is_container_type_str",
    "_strip_cv_ref",
    "_are_types_compatible",
    "validate_connection",
    "find_invalid_connections",
]
