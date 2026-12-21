"""Graph mutation helpers for manual nodes, edges, deletion, and selection highlights."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from .constants import LOOP_PORT_NAMES, ROOT_DIR, VALID_IDENT_RE, VALID_PAIR_RE
from .cpp_lexer import _parse_parameter_list, parse_container_from_type
from .layout_stages import assign_file_pair_color, sync_stage_membership
from .ports_and_validation import (
    compute_node_render_height,
    resolve_node_ports,
    validate_connection,
)

__all__ = [
    "create_manual_connection_checked",
    "create_manual_connection",
    "add_manual_node",
    "update_node_description",
    "delete_node",
    "delete_connection",
    "apply_selection_highlight",
    "toggle_highlight_mode",
    "_parse_modal_parameters",
]


def create_manual_connection_checked(
    data: Dict[str, Any],
    from_node: str,
    from_port: str,
    from_side: str,
    to_node: str,
    to_port: str,
    to_side: str,
) -> Tuple[Optional[Dict[str, Any]], str]:
    """Validate and create a directed manual edge normalized from output (`right`) to input (`left`)."""
    if from_node == to_node and from_port == to_port and from_side == to_side:
        return None, "invalid connection: cannot connect port to itself"
    if from_side == to_side:
        return None, "invalid connection: connect an output port to an input port"
    if from_side == "left" and to_side == "right":
        from_node, to_node = to_node, from_node
        from_port, to_port = to_port, from_port

    ok, err = validate_connection(
        data,
        from_node,
        from_port,
        to_node,
        to_port,
        check_duplicates=True,
        allow_existing=False,
    )
    if not ok:
        return None, err

    nodes_by_id = {n["id"]: n for n in data.get("nodes", [])}
    conns = data.setdefault("connections", [])
    _, right_p = resolve_node_ports(nodes_by_id[from_node], conns)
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

    if (
        nodes_by_id[from_node].get("kind") == "loop"
        or nodes_by_id[to_node].get("kind") == "loop"
        or from_port in LOOP_PORT_NAMES
        or to_port in LOOP_PORT_NAMES
    ):
        relation = (
            "loop_back"
            if (from_port in ("body", "loop_out") or to_port == "loop_in")
            else "param_flow"
        )
    elif to_port == "callee":
        relation = "call"
    else:
        relation = "param_flow"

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
    return edge, ""


def create_manual_connection(
    data: Dict[str, Any],
    from_node: str,
    from_port: str,
    from_side: str,
    to_node: str,
    to_port: str,
    to_side: str,
) -> Optional[Dict[str, Any]]:
    """Backward-compatible wrapper returning the created edge or `None` on invalid connection."""
    edge, _err = create_manual_connection_checked(
        data, from_node, from_port, from_side, to_node, to_port, to_side
    )
    return edge


def add_manual_node(
    data: Dict[str, Any],
    file_pair: str,
    kind: str,
    name: str,
    parent: Optional[str] = None,
    return_type: Optional[str] = None,
    parameters: Optional[List[Dict[str, str]]] = None,
    loop_info: Optional[Dict[str, Any]] = None,
    x: Optional[float] = None,
    y: Optional[float] = None,
    description: Optional[str] = None,
) -> Tuple[Optional[Dict[str, Any]], str]:
    """Add a GUI-planned manual node (`manual: true`) and initialize new `file_pair` if needed."""
    pair = (file_pair or "").strip()
    sym = (name or "").strip()
    if not VALID_PAIR_RE.match(pair):
        return None, "Invalid file_pair stem: must match ^[A-Za-z_][A-Za-z0-9_]*$"
    if not VALID_IDENT_RE.match(sym):
        return None, "Invalid node name: must be a valid C++ identifier"

    valid_kinds = {
        "function",
        "method",
        "class",
        "struct",
        "enum",
        "global",
        "container",
        "loop",
    }
    nkind = kind.strip().lower() if kind else "function"
    if nkind not in valid_kinds:
        return None, f"Invalid node kind: {kind}"

    file_pairs = data.setdefault("file_pairs", {})
    if pair not in file_pairs:
        file_pairs[pair] = {
            "hpp": f"include/{pair}.hpp",
            "cpp": f"src/{pair}.cpp",
            "subagent_role": f"{pair} pair owner",
            "includes": {
                "hpp_local": [],
                "hpp_system": [],
                "cpp_local": [f"{pair}.hpp"],
                "cpp_system": [],
            },
        }
        assign_file_pair_color(data, pair)
    else:
        pair_colors = (
            data.setdefault("ui_state", {})
            .setdefault("color_codes", {})
            .setdefault("file_pairs", {})
        )
        if pair not in pair_colors:
            assign_file_pair_color(data, pair)

    parent_id: Optional[str] = None
    if parent and parent.strip():
        p_raw = parent.strip()
        parent_id = p_raw if "::" in p_raw else f"{pair}::{p_raw}"
        nid = f"{parent_id}::{sym}"
    else:
        nid = f"{pair}::{sym}"

    existing_ids = {n["id"] for n in data.get("nodes", [])}
    if nid in existing_ids:
        return None, f"Node `{nid}` already exists"

    ret_t: Optional[str]
    if nkind in ("class", "struct", "enum", "global", "container", "loop"):
        ret_t = None
    else:
        ret_t = (return_type or "").strip() or "void"

    pos_x = 120.0 if x is None else float(x)
    pos_y = 120.0 if y is None else float(y)
    desc_clean = (description or "").strip()
    node: Dict[str, Any] = {
        "id": nid,
        "file_pair": pair,
        "kind": nkind,
        "name": sym,
        "parent": parent_id,
        "visibility": "public",
        "return_type": ret_t,
        "parameters": list(parameters or []),
        "members": [],
        "containers": [],
        "enum_values": [],
        "description": "",
        "stage": None,
        "manual": True,
        "source_ref": {"hpp_lines": None, "cpp_lines": None},
        "gui": {
            "x": round(pos_x, 2),
            "y": round(pos_y, 2),
            "width": 280.0,
            "height": 140.0,
            "color_key": pair,
            "collapsed": False,
        },
    }
    if nkind == "loop":
        li = dict(loop_info or {})
        node["loop_info"] = {
            "loop_type": li.get("loop_type") or "for_each",
            "collection": li.get("collection") or None,
            "iterator_var": li.get("iterator_var") or "item",
            "condition": li.get("condition") or None,
        }
    if nkind in ("global", "container"):
        vtype = (return_type or "").strip() or (
            "std::vector<int>" if nkind == "container" else "int"
        )
        node["members"] = [{"name": sym, "type": vtype, "default_value": None}]
        cont = parse_container_from_type(sym, vtype, "global")
        if cont is not None:
            node["containers"] = [cont]

    lports, rports = resolve_node_ports(node, data.get("connections", []))
    node["gui"]["height"] = compute_node_render_height(node, lports, rports)
    node["description"] = desc_clean
    data.setdefault("nodes", []).append(node)
    sync_stage_membership(data)
    return node, ""


def update_node_description(
    data: Dict[str, Any], node_id: str, description: str
) -> Tuple[bool, str]:
    """Update a node's `description` field without permanently bloating `gui['height']`."""
    for n in data.get("nodes", []):
        if n.get("id") == node_id:
            n["description"] = (description or "").strip()
            return True, ""
    return False, f"Node `{node_id}` not found"


def delete_node(
    data: Dict[str, Any], node_id: str, root_dir: Path = ROOT_DIR
) -> bool:
    """Remove a node (and child methods + incident edges); prune empty GUI-only `file_pair`s."""
    nodes = data.get("nodes", [])
    target = next((n for n in nodes if n.get("id") == node_id), None)
    if target is None:
        return False

    pair = target.get("file_pair", "")
    to_remove: Set[str] = {node_id}
    changed = True
    while changed:
        changed = False
        for n in nodes:
            if n.get("parent") in to_remove and n["id"] not in to_remove:
                to_remove.add(n["id"])
                changed = True

    data["nodes"] = [n for n in nodes if n.get("id") not in to_remove]
    data["connections"] = [
        c
        for c in data.get("connections", [])
        if c.get("from_node") not in to_remove and c.get("to_node") not in to_remove
    ]
    ui_state = data.setdefault("ui_state", {})
    if ui_state.get("selected_node_id") in to_remove:
        ui_state["selected_node_id"] = None

    # Prune empty GUI-only `file_pair` not backed by files on disk
    if pair and not any(n.get("file_pair") == pair for n in data["nodes"]):
        hpp_exists = (root_dir / "include" / f"{pair}.hpp").exists()
        cpp_exists = (root_dir / "src" / f"{pair}.cpp").exists()
        if not hpp_exists and not cpp_exists:
            data.get("file_pairs", {}).pop(pair, None)
            ui_state.get("color_codes", {}).get("file_pairs", {}).pop(pair, None)

    return True


def delete_connection(data: Dict[str, Any], edge_id: str) -> bool:
    """Remove an edge by `edge_id`; returns `True` if deleted."""
    conns = data.get("connections", [])
    before = len(conns)
    data["connections"] = [c for c in conns if c.get("id") != edge_id]
    return len(data["connections"]) < before


def apply_selection_highlight(
    data: Dict[str, Any],
    selected_node_id: Optional[str],
    selected_edge_id: Optional[str],
) -> None:
    """Update `highlighted` flags on edges based on `ui_state.highlight_mode`."""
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
    """Toggle `ui_state.highlight_mode` between `'keep'` and `'off'` and refresh edges."""
    ui_state = data.setdefault("ui_state", {})
    current = ui_state.get("highlight_mode", "keep")
    new_mode = "off" if current == "keep" else "keep"
    ui_state["highlight_mode"] = new_mode
    if selected_node_id is None:
        selected_node_id = ui_state.get("selected_node_id")
    apply_selection_highlight(data, selected_node_id, selected_edge_id)
    return new_mode


def _parse_modal_parameters(raw: str) -> List[Dict[str, str]]:
    """Parse comma-separated C++ parameter declarations from modal text input."""
    text = raw.strip()
    if not text:
        return []
    return _parse_parameter_list(text)
