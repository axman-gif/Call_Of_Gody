"""Source-vs-JSON architectural drift computation and diff CLI for `nodes_system`."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

from .constants import DEFAULT_MAP_PATH, ROOT_DIR, load_arch_map
from .cpp_scanner import scan_cpp_codebase
from .ports_and_validation import find_invalid_connections

__all__ = [
    "_canonical_containers",
    "compute_source_vs_json_diff",
    "run_diff_cli",
]


def _canonical_containers(conts: List[Dict[str, Any]]) -> List[Tuple[Any, ...]]:
    """Return a sorted canonical representation of container descriptors for diffing."""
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
    """Compare live `include/` + `src/` against `arch_map.json`."""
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
            missing.append(
                f"file_pair `{pair}` present on disk but missing in arch_map.json"
            )
            continue
        if pair not in src_pairs:
            stale.append(
                f"file_pair `{pair}` in arch_map.json missing from include/ and src/ (planned-in-GUI)"
            )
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
    # NOTE: Top-level `stages`, `node["stage"]`, `node["loops"]`, and `node["description"]` on synced C++ nodes are ignored here.
    for nid in sorted(set(src_nodes.keys()) | set(json_nodes.keys())):
        if nid not in json_nodes:
            missing.append(f"node `{nid}` ({src_nodes[nid]['kind']})")
            continue
        if nid not in src_nodes:
            jn = json_nodes[nid]
            tag = (
                " (planned-in-GUI)"
                if (jn.get("manual") or jn.get("kind") == "loop")
                else ""
            )
            stale.append(f"node `{nid}` ({jn.get('kind')}){tag}")
            continue

        sn = src_nodes[nid]
        jn = json_nodes[nid]

        if sn["kind"] != jn.get("kind"):
            mismatch.append(f"{nid}: kind `{jn.get('kind')}` != source `{sn['kind']}`")
        if sn["parent"] != jn.get("parent"):
            mismatch.append(
                f"{nid}: parent `{jn.get('parent')}` != source `{sn['parent']}`"
            )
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
        if s_ref.get("hpp_lines") != j_ref.get("hpp_lines") or s_ref.get(
            "cpp_lines"
        ) != j_ref.get("cpp_lines"):
            mismatch.append(f"{nid}: source_ref {j_ref} != source {s_ref}")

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
            if c.get("manual", False) and fn in json_nodes and tn in json_nodes:
                stale.append(
                    f"connection `{cid}` (`{fn}` -> `{tn}`) (planned-in-GUI)"
                )
            else:
                stale.append(
                    f"connection `{cid}` references missing node `{fn}` -> `{tn}`"
                )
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
            if t_node["kind"] in ("function", "method") and to_port not in (
                "callee",
                "in",
                "symbol",
            ):
                param_names = {p["name"] for p in t_node.get("parameters", [])}
                if to_port not in param_names:
                    mismatch.append(
                        f"connection `{cid}` param_flow to_port `{to_port}` missing on `{tn}`"
                    )

    invalid = find_invalid_connections(arch_data)
    invalid_connections = [
        f"connection `{c.get('id')}` (`{c.get('from_node')}:{c.get('from_port')}` -> `{c.get('to_node')}:{c.get('to_port')}`): {err}"
        for c, err in invalid
    ]

    return {
        "MISSING_IN_JSON": missing,
        "STALE_IN_JSON": stale,
        "SIGNATURE_MISMATCH": mismatch,
        "INVALID_CONNECTIONS": invalid_connections,
    }


def run_diff_cli(
    json_path: Path = DEFAULT_MAP_PATH, root_dir: Path = ROOT_DIR
) -> int:
    """Run the source-vs-JSON diff report and return exit code 0 if synchronized."""
    arch_data = load_arch_map(json_path)
    report = compute_source_vs_json_diff(arch_data, root_dir)
    total = sum(len(v) for v in report.values())

    for section in (
        "MISSING_IN_JSON",
        "STALE_IN_JSON",
        "SIGNATURE_MISMATCH",
        "INVALID_CONNECTIONS",
    ):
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
