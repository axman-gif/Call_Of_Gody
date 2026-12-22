"""Headless read-only query & swarm CLI commands for `nodes_system`."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from .constants import DEFAULT_MAP_PATH, ROOT_DIR, load_arch_map
from .cpp_diff import compute_source_vs_json_diff, run_diff_cli
from .cpp_scanner import scan_cpp_codebase
from .loop_lookup import resolve_agent_loop_type
from .ports_and_validation import find_invalid_connections

__all__ = [
    "_read_lines_range",
    "_match_nodes",
    "_is_const_method",
    "_print_node_report",
    "_compute_pair_waves",
    "_generate_cpp_stub",
    "compute_swarm_plan",
    "run_swarm_cli",
    "run_command_cli",
]


def _normalize_desc(desc: Any) -> str:
    """Collapse newlines and repeated whitespace in a description for single-line output."""
    return " ".join(str(desc or "").split())


def _build_invalid_edge_map(arch_data: Dict[str, Any]) -> Dict[int, str]:
    """Map `id(edge)` -> validation error reason for every invalid edge in `arch_data`."""
    return {id(c): err for c, err in find_invalid_connections(arch_data)}


def _read_lines_range(
    file_path: Path, line_range: Optional[List[int]], context: int = 0
) -> Tuple[Optional[Tuple[int, int]], str]:
    """Read an inclusive 1-based line range from `file_path` with optional `context` lines."""
    if not line_range or not file_path.exists():
        return None, ""
    lines = file_path.read_text(encoding="utf-8").splitlines()
    start = max(1, int(line_range[0]) - context)
    end = min(len(lines), int(line_range[1]) + context)
    snippet = "\n".join(f"{ln:4d} | {lines[ln - 1]}" for ln in range(start, end + 1))
    return (start, end), snippet


def _match_nodes(query: str, nodes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Return nodes matching `query` by exact ID, suffix/name, or partial substring."""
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


def _is_const_method(
    node: Dict[str, Any], hpp_rel: Optional[str], root_dir: Path
) -> bool:
    """Return True if a method node's `.hpp` declaration has a trailing `const` qualifier."""
    if node.get("kind") != "method":
        return False
    hpp_lines = node.get("source_ref", {}).get("hpp_lines")
    if not hpp_rel or not hpp_lines:
        return False
    hpp_path = root_dir / hpp_rel
    if not hpp_path.exists():
        return False
    lines = hpp_path.read_text(encoding="utf-8").splitlines()
    s = max(1, int(hpp_lines[0]))
    e = min(len(lines), int(hpp_lines[1]))
    decl = " ".join(lines[s - 1 : e])
    return bool(re.search(r"\)\s*const\b", decl))


def _print_node_report(
    node: Dict[str, Any],
    arch_data: Dict[str, Any],
    root_dir: Path,
    mode: str = "lookup",
    invalid_map: Optional[Dict[int, str]] = None,
) -> None:
    """Print a detailed CLI report for `node`, including source snippets, members, and edges."""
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
        const_suffix = " const" if _is_const_method(node, hpp_rel, root_dir) else ""
        print(f"Signature: {ret_str}{node['name']}({p_str}){const_suffix}")
    if node.get("enum_values"):
        print(f"Enum Values: {', '.join(node['enum_values'])}")
    desc = str(node.get("description") or "").strip()
    if desc:
        print(f"Description: {desc}")
    if node.get("stage"):
        print(f"Stage: {node['stage']}")
    if node.get("loop_info"):
        print(f"Loop Info: {json.dumps(node['loop_info'])}")
    if node.get("loops"):
        print(f"Annotated Loops ({len(node['loops'])}): {json.dumps(node['loops'])}")

    if mode == "add":
        if hpp_rel and hpp_lines:
            ins_line = hpp_lines[1]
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
    inv_map = _build_invalid_edge_map(arch_data) if invalid_map is None else invalid_map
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
            inv = inv_map.get(id(c))
            inv_tag = f" [INVALID: {inv}]" if inv else ""
            print(
                f"  <- {c['from_node']} [{c['from_port']} -> {c['to_port']}] "
                f"({c['data_type']}, {c['relation']}) [{fmt_file(c['from_node'])}]{inv_tag}"
            )
    else:
        print("  (none)")

    print(f"Downstream Callees / Outputs ({len(downstream)}):")
    if downstream:
        for c in downstream:
            inv = inv_map.get(id(c))
            inv_tag = f" [INVALID: {inv}]" if inv else ""
            print(
                f"  -> {c['to_node']} [{c['from_port']} -> {c['to_port']}] "
                f"({c['data_type']}, {c['relation']}) [{fmt_file(c['to_node'])}]{inv_tag}"
            )
    else:
        print("  (none)")


def _compute_pair_waves(arch_data: Dict[str, Any]) -> Tuple[List[List[str]], List[List[str]]]:
    """Compute dependency-ordered parallel waves across `file_pair`s via Tarjan SCC condensation."""
    pairs = sorted(arch_data.get("file_pairs", {}).keys())
    if not pairs:
        return [], []

    nodes_by_id = {n["id"]: n for n in arch_data.get("nodes", [])}
    # If pair A uses pair B (edge A -> B), pair B should be built before pair A.
    deps: Dict[str, Set[str]] = {p: set() for p in pairs}
    for c in arch_data.get("connections", []):
        fn = nodes_by_id.get(c.get("from_node", ""))
        tn = nodes_by_id.get(c.get("to_node", ""))
        if not fn or not tn:
            continue
        fp = fn["file_pair"]
        tp = tn["file_pair"]
        if fp != tp and fp in deps and tp in deps:
            deps[fp].add(tp)

    layer_prio = {
        "settings": 0,
        "assets": 1,
        "utils": 2,
        "entities": 3,
        "arena": 4,
        "register_types": 5,
    }

    def pair_sort_key(p: str) -> Tuple[int, str]:
        return (layer_prio.get(p, 10), p)

    # Tarjan's SCC over `deps`
    index_counter = 0
    indices: Dict[str, int] = {}
    lowlink: Dict[str, int] = {}
    stack: List[str] = []
    on_stack: Set[str] = set()
    sccs: List[List[str]] = []

    def strongconnect(v: str) -> None:
        nonlocal index_counter
        indices[v] = index_counter
        lowlink[v] = index_counter
        index_counter += 1
        stack.append(v)
        on_stack.add(v)

        for w in sorted(deps[v], key=pair_sort_key):
            if w not in indices:
                strongconnect(w)
                lowlink[v] = min(lowlink[v], lowlink[w])
            elif w in on_stack:
                lowlink[v] = min(lowlink[v], indices[w])

        if lowlink[v] == indices[v]:
            comp: List[str] = []
            while True:
                w = stack.pop()
                on_stack.remove(w)
                comp.append(w)
                if w == v:
                    break
            comp.sort(key=pair_sort_key)
            sccs.append(comp)

    for p in sorted(pairs, key=pair_sort_key):
        if p not in indices:
            strongconnect(p)

    comp_of: Dict[str, int] = {}
    for cid, comp in enumerate(sccs):
        for p in comp:
            comp_of[p] = cid

    # Build condensed DAG: if pair p depends on dep d, comp(d) -> comp(p)
    dag_adj: Dict[int, Set[int]] = {cid: set() for cid in range(len(sccs))}
    indegree: Dict[int, int] = {cid: 0 for cid in range(len(sccs))}
    for p in pairs:
        cp = comp_of[p]
        for d in deps[p]:
            cd = comp_of[d]
            if cd != cp and cp not in dag_adj[cd]:
                dag_adj[cd].add(cp)
                indegree[cp] += 1

    # Levelized topological waves (parallelizable groups)
    waves: List[List[str]] = []
    ready = sorted([cid for cid, deg in indegree.items() if deg == 0], key=lambda cid: pair_sort_key(sccs[cid][0]))
    while ready:
        wave_pairs: List[str] = []
        next_ready: List[int] = []
        for cid in ready:
            wave_pairs.extend(sccs[cid])
            for nxt in dag_adj[cid]:
                indegree[nxt] -= 1
                if indegree[nxt] == 0:
                    next_ready.append(nxt)
        wave_pairs.sort(key=pair_sort_key)
        waves.append(wave_pairs)
        ready = sorted(next_ready, key=lambda cid: pair_sort_key(sccs[cid][0]))

    cycles = [c for c in sccs if len(c) > 1]
    return waves, cycles


def _resolve_loop_type(
    li: Dict[str, Any], arch_data: Optional[Dict[str, Any]] = None
) -> Tuple[str, str]:
    """Return `(raw_loop_type, resolved_loop_type)` using `resolve_agent_loop_type`."""
    raw_lt = str(li.get("loop_type") or "for_each").strip() or "for_each"
    pre = str(li.get("resolved_loop_type") or "").strip()
    target = pre if (pre and pre not in ("auto", "agent")) else raw_lt
    resolved = resolve_agent_loop_type(
        target, str(li.get("collection") or ""), str(li.get("iterator_type") or ""),
        str(li.get("condition") or ""), arch_data,
    )
    return raw_lt, resolved


def _generate_cpp_stub(
    node: Dict[str, Any], arch_data: Optional[Dict[str, Any]] = None
) -> Tuple[str, str]:
    """Generate Zero-Arrow-Operator + in-class initializer C++17 `.hpp` and `.cpp` stubs."""
    kind = node.get("kind", "function")
    name = node.get("name", "unnamed")
    parent = node.get("parent")
    ret = node.get("return_type") or "void"
    params = node.get("parameters", [])
    p_sig = ", ".join(f"{p.get('type', 'auto')} {p.get('name', 'arg')}".strip() for p in params)

    if kind == "loop":
        li = node.get("loop_info") or {}
        raw_ltype, ltype = _resolve_loop_type(li, arch_data)
        coll = str(li.get("collection") or "").strip()
        itype = str(li.get("iterator_type") or "").strip()
        ivar = str(li.get("iterator_var") or "").strip()
        cond = str(li.get("condition") or "").strip()
        tag = f"{raw_ltype} -> {ltype}" if raw_ltype != ltype else ltype
        hdr = f"// Loop `{name}` ({tag}) — Zero-Arrow dot syntax\n"
        if ltype == "for_each":
            eff_coll, eff_ivar = coll or "items", ivar or "item"
            eff_t = "auto &" if (not itype or itype == "auto") else itype
            decl = f"{eff_t}{eff_ivar}" if eff_t.endswith(("&", "*")) else f"{eff_t} {eff_ivar}"
            cpp = f"{hdr}for ({decl} : {eff_coll}) {{\n  // {eff_ivar}.update(...);\n}}"
        elif ltype == "for_index":
            eff_coll, eff_ivar = coll or "items", ivar or "i"
            eff_t = "size_t" if (not itype or itype in ("auto", "const auto &", "auto &")) else itype
            eff_cond = cond or f"{eff_ivar} < {eff_coll}.size()"
            body = f"auto &elem = {eff_coll}[{eff_ivar}];" if coll else "..."
            cpp = f"{hdr}for ({eff_t} {eff_ivar} = 0; {eff_cond}; {eff_ivar}++) {{\n  // {body}\n}}"
        elif ltype == "do_while":
            eff_cond = cond or (f"!{coll}.empty()" if coll else "running")
            cpp = f"{hdr}do {{\n  // ...\n}} while ({eff_cond});"
        else:
            eff_cond = cond or (f"!{coll}.empty()" if coll else "running")
            cpp = f"{hdr}while ({eff_cond}) {{\n  // ...\n}}"
        return "// (loop lives inside enclosing function body in .cpp)", cpp

    if kind in ("class", "struct"):
        kw = kind
        hpp = f"{kw} {name} {{\n"
        if kw == "class":
            hpp += "public:\n"
        for m in node.get("members", []):
            dv = f" = {m['default_value']}" if m.get("default_value") is not None else ""
            hpp += f"  {m['type']} {m['name']}{dv};\n"
        hpp += f"  {name}() = default;\n}};"
        return hpp, f"// Define {name} methods in .cpp using dot `.` syntax (no `->`)"

    if kind in ("global", "container"):
        mem = (node.get("members") or [{"name": name, "type": "int", "default_value": "0"}])[0]
        mtype = mem.get("type", "int")
        dv = f" = {mem['default_value']}" if mem.get("default_value") is not None else ""
        return f"extern {mtype} {name};", f"{mtype} {name}{dv};"

    if kind == "method" and parent:
        cls_name = parent.split("::")[-1]
        hpp = f"{ret} {name}({p_sig});"
        cpp = f"{ret} {cls_name}::{name}({p_sig}) {{\n  // Use dot `.` syntax only (`->` forbidden)\n}}"
        return hpp, cpp

    hpp = f"{ret} {name}({p_sig});"
    cpp = f"{ret} {name}({p_sig}) {{\n  // Use dot `.` syntax only (`->` forbidden)\n}}"
    return hpp, cpp


def compute_swarm_plan(
    arch_data: Dict[str, Any], root_dir: Path = ROOT_DIR
) -> Dict[str, Any]:
    """Compute bidirectional JSON-to-C++ deltas and dependency-ordered parallel waves."""
    diff = compute_source_vs_json_diff(arch_data, root_dir)
    scanned = scan_cpp_codebase(root_dir)
    src_nodes = scanned["nodes"]
    src_pairs = scanned["file_pairs"]

    json_nodes = {n["id"]: n for n in arch_data.get("nodes", [])}
    json_pairs = arch_data.get("file_pairs", {})
    json_conns = arch_data.get("connections", [])

    add_pairs = [p for p in sorted(json_pairs.keys()) if p not in src_pairs]
    add_nodes = [
        n
        for n in arch_data.get("nodes", [])
        if n["id"] not in src_nodes or n.get("manual", False) or n.get("kind") == "loop"
    ]
    add_conns = [
        c
        for c in json_conns
        if c.get("manual", False)
        or c.get("from_node") not in src_nodes
        or c.get("to_node") not in src_nodes
    ]

    delete_nodes = [src_nodes[nid] for nid in sorted(src_nodes.keys()) if nid not in json_nodes]
    modify_items = list(diff["SIGNATURE_MISMATCH"])
    waves, cycles = _compute_pair_waves(arch_data)
    node_descriptions = {
        n["id"]: _normalize_desc(n.get("description"))
        for n in arch_data.get("nodes", [])
        if _normalize_desc(n.get("description"))
    }
    invalid_connections = [
        {
            "id": c.get("id", "<unnamed>"),
            "from_node": c.get("from_node"),
            "from_port": c.get("from_port"),
            "to_node": c.get("to_node"),
            "to_port": c.get("to_port"),
            "reason": err,
        }
        for c, err in find_invalid_connections(arch_data)
    ]

    return {
        "add_pairs": add_pairs,
        "add_nodes": add_nodes,
        "add_conns": add_conns,
        "delete_nodes": delete_nodes,
        "delete_items": diff["MISSING_IN_JSON"],
        "modify_items": modify_items,
        "waves": waves,
        "cycles": cycles,
        "node_descriptions": node_descriptions,
        "invalid_connections": invalid_connections,
    }


def run_swarm_cli(
    json_path: Path = DEFAULT_MAP_PATH, root_dir: Path = ROOT_DIR
) -> int:
    """Print the read-only `/teamwork/swarm` execution plan and return exit code `0`."""
    arch_data = load_arch_map(json_path)
    plan = compute_swarm_plan(arch_data, root_dir)
    json_pairs = arch_data.get("file_pairs", {})
    nodes = arch_data.get("nodes", [])
    conns = arch_data.get("connections", [])

    print("=" * 72)
    print("Call_Of_Gody /teamwork/swarm Execution Plan")
    print("=" * 72)

    print(f"[ADD_TO_CPP] (new pairs={len(plan['add_pairs'])}, planned nodes={len(plan['add_nodes'])}, planned edges={len(plan['add_conns'])})")
    if not plan["add_pairs"] and not plan["add_nodes"] and not plan["add_conns"]:
        print("  (none)")
    else:
        for p in plan["add_pairs"]:
            pm = json_pairs[p]
            print(f"  + New Pair `{p}`: create {pm.get('hpp')} & {pm.get('cpp')}")
        for n in plan["add_nodes"]:
            pm = json_pairs.get(n["file_pair"], {})
            hpp_stub, cpp_stub = _generate_cpp_stub(n, arch_data)
            ndesc = _normalize_desc(n.get("description"))
            print(f"  + Node `{n['id']}` [{n['kind']}] -> {pm.get('hpp') or '-'} / {pm.get('cpp') or '-'}")
            if ndesc:
                print(f"      Description: {ndesc}")
            print(f"      HPP stub: {hpp_stub.replace(chr(10), ' ')}")
            print(f"      CPP stub: {cpp_stub.replace(chr(10), ' ')}")
        for c in plan["add_conns"]:
            print(
                f"  + Edge `{c.get('id')}`: {c.get('from_node')} ({c.get('from_port')}) -> "
                f"{c.get('to_node')} ({c.get('to_port')}) [{c.get('data_type')}, {c.get('relation')}]"
            )

    print(f"\n[DELETE_FROM_CPP] ({len(plan['delete_items'])})")
    if not plan["delete_items"]:
        print("  (none)")
    else:
        for item in plan["delete_items"]:
            print(f"  - {item}")

    print(f"\n[MODIFY_CPP] ({len(plan['modify_items'])})")
    if not plan["modify_items"]:
        print("  (none)")
    else:
        for item in plan["modify_items"]:
            print(f"  ~ {item}")

    stages = sorted(arch_data.get("stages", []), key=lambda s: (int(s.get("order", 0)), str(s.get("id", ""))))
    print(f"\n[STAGE_GROUPINGS] ({len(stages)})")
    if not stages:
        print("  (none)")
    else:
        for st in stages:
            st_nodes = [n for n in nodes if n.get("stage") == st["id"]]
            st_pairs = sorted({n["file_pair"] for n in st_nodes})
            print(f"  * {st['id']} (`{st['name']}`, order={st.get('order')}): pairs={st_pairs}, nodes={len(st_nodes)}")

    print(f"\n[PARALLEL_WAVES] ({len(plan['waves'])} waves; condensed cycles={len(plan['cycles'])})")
    if plan["cycles"]:
        for cyc in plan["cycles"]:
            print(f"  ! Condensed dependency cycle (coordinate interfaces first): {' <-> '.join(cyc)}")
    for idx, w in enumerate(plan["waves"], 1):
        pair_details = []
        for p in w:
            pm = json_pairs.get(p, {})
            pair_details.append(f"{p} ({pm.get('hpp') or '-'}, {pm.get('cpp') or '-'})")
        print(f"  Wave {idx} (parallel): " + " | ".join(pair_details))

    # Cross-pair contracts summary
    cross_pairs: Set[Tuple[str, str]] = set()
    nodes_by_id = {n["id"]: n for n in nodes}
    for c in conns:
        fn = nodes_by_id.get(c.get("from_node", ""))
        tn = nodes_by_id.get(c.get("to_node", ""))
        if fn and tn and fn["file_pair"] != tn["file_pair"]:
            cross_pairs.add((fn["file_pair"], tn["file_pair"]))
    print(f"\n[CROSS_PAIR_CONTRACTS] ({len(cross_pairs)} pair dependencies)")
    for fp, tp in sorted(cross_pairs):
        print(f"  {fp} -> {tp}")

    node_descs = plan["node_descriptions"]
    print(f"\n[NODE_DESCRIPTIONS] ({len(node_descs)})")
    if not node_descs:
        print("  (none)")
    else:
        for nid, ndesc in node_descs.items():
            nkind = nodes_by_id.get(nid, {}).get("kind", "")
            print(f"  * {nid} [{nkind}]: {ndesc}")

    inv_conns = plan["invalid_connections"]
    print(f"\n[INVALID_CONNECTIONS] ({len(inv_conns)})")
    if not inv_conns:
        print("  (none)")
    else:
        for ic in inv_conns:
            print(
                f"  ! {ic['id']}: {ic['from_node']}:{ic['from_port']} -> "
                f"{ic['to_node']}:{ic['to_port']} [{ic['reason']}]"
            )

    print("\n[POST_SWARM_VERIFICATION]")
    print("  1. Follow agents.md rules (Zero-Arrow `->` forbidden; in-class default member initializers; clean .hpp)")
    print("  2. cmake --build build")
    print("  3. python arch.py --diff  (must exit 0)")
    return 0


def run_command_cli(
    command_str: str,
    json_path: Path = DEFAULT_MAP_PATH,
    root_dir: Path = ROOT_DIR,
) -> int:
    """Dispatch a read-only `--command` / `--commands` / `--comand` CLI query."""
    q = command_str.strip()
    if not q:
        print("Empty command.", file=sys.stderr)
        return 2

    ql = q.lower()
    if ql == "diff":
        return run_diff_cli(json_path, root_dir)

    if ql in ("swarm", "sync", "plan"):
        return run_swarm_cli(json_path, root_dir)

    arch_data = load_arch_map(json_path)
    nodes = arch_data.get("nodes", [])
    file_pairs = arch_data.get("file_pairs", {})
    conns = arch_data.get("connections", [])
    stages = sorted(
        arch_data.get("stages", []),
        key=lambda s: (int(s.get("order", 0)), str(s.get("id", ""))),
    )

    if ql == "stages":
        print(f"Stages ({len(stages)}):")
        if not stages:
            print("  (none)")
        for st in stages:
            enclosed = [n for n in nodes if n.get("stage") == st["id"]]
            pairs = sorted({n["file_pair"] for n in enclosed})
            print(
                f"  - {st['id']}: `{st['name']}` (order={st.get('order')}, "
                f"rect=[{st.get('x')}, {st.get('y')}, {st.get('width')}, {st.get('height')}], "
                f"color={st.get('color')}, pairs={pairs}, nodes={len(enclosed)})"
            )
            for n in enclosed:
                ndesc = _normalize_desc(n.get("description"))
                desc_sfx = f" | desc: {ndesc}" if ndesc else ""
                print(f"      * {n['id']} [{n['kind']}]{desc_sfx}")
        return 0

    if ql == "loops":
        inv_map = _build_invalid_edge_map(arch_data)
        loop_nodes = [n for n in nodes if n.get("kind") == "loop"]
        annotated = [n for n in nodes if n.get("loops")]
        print(f"Loop Nodes ({len(loop_nodes)}):")
        if not loop_nodes:
            print("  (none)")
        for ln in loop_nodes:
            li = ln.get("loop_info") or {}
            raw_lt, res_lt = _resolve_loop_type(li, arch_data) if li.get("loop_type") else ("", "")
            res_sfx = f"->{res_lt}" if res_lt and res_lt != raw_lt else ""
            itype_sfx = f", iterator_type={li.get('iterator_type')}" if li.get("iterator_type") else ""
            ndesc = _normalize_desc(ln.get("description"))
            desc_sfx = f", desc: {ndesc}" if ndesc else ""
            print(
                f"  - {ln['id']} (pair={ln['file_pair']}, stage={ln.get('stage')}): "
                f"type={raw_lt}{res_sfx}, collection={li.get('collection')}, "
                f"iterator={li.get('iterator_var')}{itype_sfx}, condition={li.get('condition')}{desc_sfx}"
            )
            for c in conns:
                if c.get("from_node") == ln["id"] or c.get("to_node") == ln["id"]:
                    inv = inv_map.get(id(c))
                    inv_tag = f" [INVALID: {inv}]" if inv else ""
                    print(
                        f"      wire: {c.get('from_node')}:{c.get('from_port')} -> "
                        f"{c.get('to_node')}:{c.get('to_port')} [{c.get('relation')}]{inv_tag}"
                    )
        print(f"Annotated C++ Loops ({sum(len(n.get('loops', [])) for n in annotated)} across {len(annotated)} nodes):")
        if not annotated:
            print("  (none)")
        for an in annotated:
            pm = file_pairs.get(an["file_pair"], {})
            cpp_rel = pm.get("cpp") or "-"
            ndesc = _normalize_desc(an.get("description"))
            desc_sfx = f" | desc: {ndesc}" if ndesc else ""
            for lp in an.get("loops", []):
                print(
                    f"  - {an['id']} ({cpp_rel}:L{lp.get('line', '?')}): "
                    f"type={lp.get('loop_type')}, collection={lp.get('collection')}, "
                    f"iterator={lp.get('iterator_var')}, condition={lp.get('condition')}{desc_sfx}"
                )
        return 0

    # Intent prefix parsing: `pair <name>`, `stage <name>`, `add <target>`, `modify <symbol>`, `delete <symbol>`
    parts = q.split(None, 1)
    verb = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""

    if verb == "stage" and arg:
        al = arg.lower()
        matched_stages = [
            s for s in stages if s.get("id", "").lower() == al or s.get("name", "").lower() == al
        ]
        if not matched_stages:
            matched_stages = [
                s for s in stages if al in s.get("id", "").lower() or al in s.get("name", "").lower()
            ]
        if not matched_stages:
            print(f"No stage matched `{arg}`.", file=sys.stderr)
            return 2
        for st in matched_stages:
            enclosed = [n for n in nodes if n.get("stage") == st["id"]]
            enc_ids = {n["id"] for n in enclosed}
            print(
                f"Stage: {st['id']} (`{st['name']}`, order={st.get('order')}, "
                f"rect=[{st.get('x')}, {st.get('y')}, {st.get('width')}, {st.get('height')}], "
                f"color={st.get('color')})"
            )
            print(f"Enclosed Nodes ({len(enclosed)}):")
            for n in enclosed:
                ndesc = _normalize_desc(n.get("description"))
                desc_sfx = f" | desc: {ndesc}" if ndesc else ""
                print(f"  - {n['id']} [{n['kind']}] (pair={n['file_pair']}){desc_sfx}")
            cross = [
                c
                for c in conns
                if (c.get("from_node") in enc_ids) != (c.get("to_node") in enc_ids)
            ]
            inv_map = _build_invalid_edge_map(arch_data)
            print(f"Cross-Stage Edges ({len(cross)}):")
            for c in cross:
                inv = inv_map.get(id(c))
                inv_tag = f" [INVALID: {inv}]" if inv else ""
                print(
                    f"  - {c['from_node']}:{c['from_port']} -> {c['to_node']}:{c['to_port']} [{c['relation']}]{inv_tag}"
                )
        return 0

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
            ndesc = _normalize_desc(n.get("description"))
            desc_sfx = f" | desc: {ndesc}" if ndesc else ""
            print(
                f"  - {n['id']} [{n['kind']}] hpp={sr.get('hpp_lines')} cpp={sr.get('cpp_lines')}{desc_sfx}"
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
        inv_map = _build_invalid_edge_map(arch_data)
        print(f"Cross-Pair Connections ({len(cross)}):")
        for c in cross:
            inv = inv_map.get(id(c))
            inv_tag = f" [INVALID: {inv}]" if inv else ""
            print(
                f"  - {c['from_node']} ({c['from_port']}) -> {c['to_node']} ({c['to_port']}) [{c['relation']}]{inv_tag}"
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
        inv_map = _build_invalid_edge_map(arch_data)
        for n in matched:
            _print_node_report(n, arch_data, root_dir, mode="add", invalid_map=inv_map)
        return 0

    if verb in ("modify", "delete") and arg:
        matched = _match_nodes(arg, nodes)
        if not matched:
            print(f"No matching symbol for `{verb} {arg}`.", file=sys.stderr)
            return 2
        inv_map = _build_invalid_edge_map(arch_data)
        for n in matched:
            _print_node_report(n, arch_data, root_dir, mode=verb, invalid_map=inv_map)
        return 0

    matched = _match_nodes(q, nodes)
    if not matched:
        print(f"No symbol or command matched `{q}`.", file=sys.stderr)
        return 2
    inv_map = _build_invalid_edge_map(arch_data)
    for n in matched:
        _print_node_report(n, arch_data, root_dir, mode="lookup", invalid_map=inv_map)
    return 0
