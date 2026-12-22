"""Graph mutation helpers for manual nodes, edges, deletion, and selection highlights."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from .constants import LOOP_PORT_NAMES, ROOT_DIR, VALID_IDENT_RE, VALID_PAIR_RE
from .cpp_lexer import _parse_parameter_list, parse_container_from_type
from .layout_stages import assign_file_pair_color, rename_stage, sync_stage_membership
from .loop_lookup import validate_and_adjust_loop_fields
from .node_lookup import validate_node_modal_fields
from .ports_and_validation import (
    compute_node_render_height,
    resolve_node_ports,
    validate_connection,
)

__all__ = [
    "create_manual_connection_checked",
    "create_manual_connection",
    "add_manual_node",
    "edit_node",
    "edit_loop_node",
    "submit_modal_form",
    "update_node_description",
    "delete_node",
    "delete_connection",
    "apply_selection_highlight",
    "toggle_highlight_mode",
    "_parse_modal_parameters",
]


def _normalize_loop_info(loop_info: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Normalize `loop_info` fields and preserve `iterator_type` / `resolved_loop_type`."""
    li = dict(loop_info or {})
    ltype = str(li.get("loop_type") or "for_each").strip() or "for_each"
    resolved = str(li.get("resolved_loop_type") or "").strip()
    eff_type = resolved or ltype
    default_itype = "bool" if eff_type in ("while", "do_while") else ("size_t" if eff_type == "for_index" else "auto")
    ivar_raw = str(li.get("iterator_var") or "").strip()
    if eff_type in ("while", "do_while") or (ltype == "auto" and "iterator_var" in li and not ivar_raw):
        ivar: Optional[str] = ivar_raw or None
    else:
        ivar = ivar_raw or "item"
    out: Dict[str, Any] = {
        "loop_type": ltype,
        "collection": str(li.get("collection") or "").strip() or None,
        "iterator_type": str(li.get("iterator_type") or "").strip() or default_itype,
        "iterator_var": ivar,
        "condition": str(li.get("condition") or "").strip() or None,
    }
    if resolved:
        out["resolved_loop_type"] = resolved
    return out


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
        node["loop_info"] = _normalize_loop_info(loop_info)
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


def edit_node(
    data: Dict[str, Any],
    node_id: str,
    file_pair: str,
    kind: str,
    name: str,
    parent: Optional[str] = None,
    return_type: Optional[str] = None,
    parameters: Optional[List[Dict[str, str]]] = None,
    loop_info: Optional[Dict[str, Any]] = None,
    description: Optional[str] = None,
    root_dir: Path = ROOT_DIR,
) -> Tuple[Optional[Dict[str, Any]], str]:
    """Update an existing node in place and cascade ID/edge/child/pair changes."""
    nodes = data.get("nodes", [])
    target = next((n for n in nodes if n.get("id") == node_id), None)
    if target is None:
        return None, f"Node `{node_id}` not found"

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

    children_by_parent: Dict[str, List[Dict[str, Any]]] = {}
    for n in nodes:
        p = n.get("parent")
        if p:
            children_by_parent.setdefault(p, []).append(n)

    descendant_nodes: List[Dict[str, Any]] = []
    descendant_ids: Set[str] = set()
    queue: List[str] = [node_id]
    while queue:
        cur_pid = queue.pop(0)
        for child in children_by_parent.get(cur_pid, []):
            cid = child.get("id", "")
            if cid and cid != node_id and cid not in descendant_ids:
                descendant_ids.add(cid)
                descendant_nodes.append(child)
                queue.append(cid)

    new_parent_id: Optional[str] = None
    if parent and parent.strip():
        p_raw = parent.strip()
        new_parent_id = p_raw if "::" in p_raw else f"{pair}::{p_raw}"
        if new_parent_id == node_id or new_parent_id in descendant_ids:
            return (
                None,
                "Invalid parent: cannot parent a node to itself or its descendant",
            )

    new_id = f"{new_parent_id}::{sym}" if new_parent_id else f"{pair}::{sym}"
    id_map: Dict[str, str] = {node_id: new_id}
    for child in descendant_nodes:
        old_cid = child["id"]
        old_cparent = child["parent"]
        mapped_parent = id_map[old_cparent]
        id_map[old_cid] = f"{mapped_parent}::{child['name']}"

    existing_ids = {n["id"] for n in nodes}
    non_cascaded_ids = existing_ids - set(id_map.keys())
    seen_new_ids: Set[str] = set()
    for new_k in id_map.values():
        if new_k in non_cascaded_ids or new_k in seen_new_ids:
            return None, f"Node `{new_k}` already exists"
        seen_new_ids.add(new_k)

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

    old_pair = target.get("file_pair", "")
    old_kind = target.get("kind", "")
    old_name = target.get("name", "")

    gui = target.setdefault("gui", {})
    target["id"] = new_id
    target["file_pair"] = pair
    target["kind"] = nkind
    target["name"] = sym
    target["parent"] = new_parent_id
    gui["color_key"] = pair

    if nkind in ("function", "method"):
        target["return_type"] = (return_type or "").strip() or "void"
        target["parameters"] = list(parameters or [])
        target.pop("loop_info", None)
        if old_kind in ("global", "container"):
            members = target.get("members") or []
            if len(members) == 1 and members[0].get("name") == old_name:
                target["members"] = []
            containers = target.get("containers") or []
            if containers and all(c.get("name") == old_name for c in containers):
                target["containers"] = []
    elif nkind in ("global", "container"):
        target["return_type"] = None
        target["parameters"] = []
        existing_members = target.get("members") or []
        default_value = (
            existing_members[0].get("default_value") if existing_members else None
        )
        vtype = (return_type or "").strip() or (
            "std::vector<int>" if nkind == "container" else "int"
        )
        target["members"] = [
            {"name": sym, "type": vtype, "default_value": default_value}
        ]
        cont = parse_container_from_type(sym, vtype, "global")
        target["containers"] = [cont] if cont is not None else []
        target.pop("loop_info", None)
    elif nkind == "loop":
        target["return_type"] = None
        target["parameters"] = []
        if loop_info is not None:
            target["loop_info"] = _normalize_loop_info(loop_info)
        elif "loop_info" not in target or not isinstance(target.get("loop_info"), dict):
            target["loop_info"] = _normalize_loop_info(None)
        else:
            target["loop_info"] = _normalize_loop_info(target.get("loop_info"))
    else:
        target["return_type"] = None
        target["parameters"] = list(parameters or [])
        target.setdefault("members", [])
        target.setdefault("containers", [])
        target.setdefault("enum_values", [])
        target.pop("loop_info", None)

    if new_id != node_id or old_pair != pair:
        for child in descendant_nodes:
            old_cid = child["id"]
            old_cparent = child["parent"]
            child["parent"] = id_map[old_cparent]
            child["id"] = id_map[old_cid]
            if old_pair != pair and child.get("file_pair") == old_pair:
                child["file_pair"] = pair
                child.setdefault("gui", {})["color_key"] = pair

        for conn in data.get("connections", []):
            fn = conn.get("from_node")
            tn = conn.get("to_node")
            if fn in id_map:
                conn["from_node"] = id_map[fn]
            if tn in id_map:
                conn["to_node"] = id_map[tn]

        ui_state = data.setdefault("ui_state", {})
        sel_id = ui_state.get("selected_node_id")
        if sel_id in id_map:
            ui_state["selected_node_id"] = id_map[sel_id]

    target["description"] = ""
    lports, rports = resolve_node_ports(target, data.get("connections", []))
    gui["height"] = compute_node_render_height(target, lports, rports)
    target["description"] = (description or "").strip()

    if old_pair and old_pair != pair:
        if not any(n.get("file_pair") == old_pair for n in nodes):
            hpp_exists = (root_dir / "include" / f"{old_pair}.hpp").exists()
            cpp_exists = (root_dir / "src" / f"{old_pair}.cpp").exists()
            if not hpp_exists and not cpp_exists:
                data.get("file_pairs", {}).pop(old_pair, None)
                (
                    data.setdefault("ui_state", {})
                    .get("color_codes", {})
                    .get("file_pairs", {})
                    .pop(old_pair, None)
                )

    sync_stage_membership(data)
    return target, ""


def edit_loop_node(
    data: Dict[str, Any],
    node_id: str,
    file_pair: str,
    name: str,
    loop_info: Dict[str, Any],
    description: Optional[str] = None,
    root_dir: Path = ROOT_DIR,
) -> Tuple[bool, str, Optional[str]]:
    """Update an existing `loop` node while preserving parent, visibility, source_ref, and layout."""
    target = next((n for n in data.get("nodes", []) if n.get("id") == node_id), None)
    if target is None or target.get("kind") != "loop":
        return False, "Edit Loop only edits existing loop nodes", None

    prev_vis, prev_manual, prev_ref = target.get("visibility", "public"), target.get("manual"), target.get("source_ref")
    updated, err = edit_node(
        data, node_id, file_pair=file_pair, kind="loop", name=name,
        parent=target.get("parent"), loop_info=_normalize_loop_info(loop_info),
        description=description, root_dir=root_dir,
    )
    if updated is None:
        return False, err, None
    updated["visibility"] = prev_vis
    if prev_manual is not None:
        updated["manual"] = prev_manual
    if prev_ref is not None:
        updated["source_ref"] = prev_ref
    return True, "", str(updated["id"])


def submit_modal_form(
    arch_data: Dict[str, Any],
    overlay_kind: Optional[str],
    fields: Dict[str, str],
    loop_type: str = "for_each",
    node_kind: str = "function",
    selected_node_id: Optional[str] = None,
    selected_stage_id: Optional[str] = None,
    center_x: float = 120.0,
    center_y: float = 120.0,
    root_dir: Path = ROOT_DIR,
) -> Tuple[bool, str, Optional[str], bool]:
    """Validate and apply a modal submission purely without `gui_*` or `undo_redo` dependencies."""
    if overlay_kind in ("add_node", "edit_node"):
        if overlay_kind == "edit_node" and (not selected_node_id or not any(n.get("id") == selected_node_id for n in arch_data.get("nodes", []))):
            return False, "No node selected", None, False
        nkind = node_kind if node_kind != "function" else ((fields.get("kind") or "").strip() or "function")
        ok_v, err_v = validate_node_modal_fields({**fields, "kind": nkind}, arch_data)
        if not ok_v:
            return False, err_v, None, False
        params = _parse_modal_parameters(fields.get("parameters", ""))
        parent_arg, ret_arg = (fields.get("parent") or "").strip() or None, (fields.get("return_type") or "").strip() or None
        if overlay_kind == "add_node":
            linfo = {"loop_type": "for_each", "collection": "items", "iterator_type": "auto", "iterator_var": "item", "condition": None} if nkind == "loop" else None
            res, err = add_manual_node(
                arch_data, fields.get("file_pair", ""), nkind, fields.get("name", ""),
                parent=parent_arg, return_type=ret_arg, parameters=params,
                loop_info=linfo, x=center_x, y=center_y, description=fields.get("description", ""),
            )
        else:
            res, err = edit_node(
                arch_data, selected_node_id or "",
                file_pair=fields.get("file_pair", ""), kind=nkind, name=fields.get("name", ""),
                parent=parent_arg, return_type=ret_arg, parameters=params,
                description=fields.get("description", ""), root_dir=root_dir,
            )
        if res is None:
            return False, err, None, False
        new_id = str(res["id"])
        apply_selection_highlight(arch_data, new_id, None)
        return True, "", new_id, True

    if overlay_kind in ("add_loop", "edit_loop"):
        if overlay_kind == "edit_loop":
            sel_node = next((n for n in arch_data.get("nodes", []) if n.get("id") == selected_node_id), None) if selected_node_id else None
            if sel_node is None:
                return False, "No node selected", None, False
            if sel_node.get("kind") != "loop":
                return False, "Edit Loop only edits existing loop nodes", None, False
        eff_ltype = loop_type if loop_type != "for_each" else ((fields.get("loop_type") or "").strip() or "for_each")
        ok_v, err_v, norm_li = validate_and_adjust_loop_fields({**fields, "loop_type": eff_ltype}, arch_data)
        if not ok_v:
            return False, err_v, None, False
        if overlay_kind == "add_loop":
            node, err = add_manual_node(
                arch_data, fields.get("file_pair", ""), "loop", fields.get("name", ""),
                loop_info=norm_li, x=center_x, y=center_y, description=fields.get("description", ""),
            )
            if node is None:
                return False, err, None, False
            new_id: Optional[str] = str(node["id"])
        else:
            ok_e, err_e, new_id = edit_loop_node(
                arch_data, selected_node_id or "", file_pair=fields.get("file_pair", ""),
                name=fields.get("name", ""), loop_info=norm_li,
                description=fields.get("description", ""), root_dir=root_dir,
            )
            if not ok_e or new_id is None:
                return False, err_e, None, False
        apply_selection_highlight(arch_data, new_id, None)
        return True, "", new_id, True

    if overlay_kind == "rename_stage":
        new_nm = (fields.get("name") or "").strip()
        if not new_nm:
            return False, "Stage name cannot be empty", None, False
        cur_st = next((s for s in arch_data.get("stages", []) if s.get("id") == selected_stage_id), None)
        if cur_st is not None and str(cur_st.get("name", "")).strip() == new_nm:
            return True, "", selected_node_id, False
        if selected_stage_id and rename_stage(arch_data, selected_stage_id, new_nm):
            return True, "", selected_node_id, True
        return False, "No stage selected", None, False

    return False, f"Unsupported modal kind: {overlay_kind}", None, False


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
