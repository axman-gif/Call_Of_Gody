"""C++17 `.hpp`/`.cpp` codebase scanner for `nodes_system`."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from .constants import ROOT_DIR
from .cpp_lexer import (
    _blank_preprocessor_lines,
    _extract_local_containers_from_body,
    _find_matching,
    _iter_top_level_items,
    _line_of_offset,
    _parse_func_header,
    _parse_var_stmt,
    _split_top_level,
    _strip_leading_storage,
    extract_includes,
    normalize_cpp_type,
    parse_container_from_type,
    strip_comments_preserve_newlines,
)

__all__ = [
    "_process_cpp_items",
    "_strip_type_decorators",
    "_resolve_calls_for_bodies",
    "scan_cpp_codebase",
]


def _process_cpp_items(
    text: str,
    start: int,
    end: int,
    pair_name: str,
    is_hpp: bool,
    parsed_nodes: Dict[str, Dict[str, Any]],
    body_map: Dict[str, str],
) -> None:
    """Recursively parse top-level C++ declarations/definitions into `parsed_nodes` and `body_map`."""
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
    """Strip `const`, `&`, and `*` decorators from a C++ type string."""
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

    def _split_template_args(type_str: str, prefix: str) -> Optional[List[str]]:
        s = (type_str or "").strip()
        if not s.startswith(f"{prefix}<") or not s.endswith(">"):
            return None
        open_idx = len(prefix)
        if _find_matching(s, open_idx, "<", ">") != len(s) - 1:
            return None
        inner = s[open_idx + 1 : -1].strip()
        return [
            normalize_cpp_type(a) for a in _split_top_level(inner, ",") if a.strip()
        ]

    def element_type_of(container_type: str) -> Optional[str]:
        norm_c = normalize_cpp_type(container_type)
        args = _split_template_args(norm_c, "std::vector")
        if args:
            return _strip_type_decorators(args[0])
        for map_prefix in ("std::unordered_map", "std::map"):
            args = _split_template_args(norm_c, map_prefix)
            if args and len(args) >= 2:
                return _strip_type_decorators(args[1])
        m = re.match(r"^(.+?)\s*\[\d+\]$", norm_c)
        if m:
            return _strip_type_decorators(m.group(1))
        return None

    def map_kv_types_of(container_type: str) -> Optional[Tuple[str, str]]:
        norm_c = normalize_cpp_type(container_type)
        for map_prefix in ("std::unordered_map", "std::map"):
            args = _split_template_args(norm_c, map_prefix)
            if args and len(args) >= 2:
                return _strip_type_decorators(args[0]), _strip_type_decorators(args[1])
        return None

    def pair_member_type(pair_type: str, member_name: str) -> Optional[str]:
        if member_name not in ("first", "second"):
            return None
        norm_p = normalize_cpp_type(pair_type)
        args = _split_template_args(norm_p, "std::pair")
        if args and len(args) >= 2:
            return _strip_type_decorators(args[0] if member_name == "first" else args[1])
        return None

    def range_var_type_of(container_type: str) -> Optional[str]:
        kv = map_kv_types_of(container_type)
        if kv is not None:
            return f"std::pair<{kv[0]}, {kv[1]}>"
        return element_type_of(container_type)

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
            # `for (const auto &[k, v] : map_container)`
            sbm = re.match(
                r"^for\s*\(\s*(?:const\s+)?auto\s*[&*]?\s*\[\s*([A-Za-z_][A-Za-z0-9_]*)\s*,\s*([A-Za-z_][A-Za-z0-9_]*)\s*\]\s*:\s*([A-Za-z_][A-Za-z0-9_]*)",
                s,
            )
            if sbm:
                kname, vname, cname = sbm.group(1), sbm.group(2), sbm.group(3)
                kv = map_kv_types_of(var_env.get(cname, ""))
                if kv is not None:
                    var_env[kname] = kv[0]
                    var_env[vname] = kv[1]
                continue

            # `for (const auto &item : container)` or `for (auto &item : container)`
            fm = re.match(
                r"^for\s*\(\s*(?:const\s+)?auto\s*[&*]?\s*([A-Za-z_][A-Za-z0-9_]*)\s*:\s*([A-Za-z_][A-Za-z0-9_]*)",
                s,
            )
            if fm:
                vname, cname = fm.group(1), fm.group(2)
                ctype = var_env.get(cname, "")
                el = range_var_type_of(ctype)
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

            # `auto &x = entry.second;` (or `.first`)
            pm = re.match(
                r"^(?:const\s+)?auto\s*[&*]?\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*([A-Za-z_][A-Za-z0-9_]*)\s*\.\s*(first|second)\s*;",
                s,
            )
            if pm:
                vname, pname, pfield = pm.group(1), pm.group(2), pm.group(3)
                pt = pair_member_type(var_env.get(pname, ""), pfield)
                if pt:
                    var_env[vname] = pt
                continue

            # Explicit `Type name = ...` or `Type name(...)`
            tm = re.match(
                r"^(?:const\s+)?([A-Za-z_][A-Za-z0-9_:<>,\s]*?)\s+[&*]?\s*([A-Za-z_][A-Za-z0-9_]*)\s*(?:=|;|\()",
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
                        next_t = pair_member_type(cur_type, seg)
                        if next_t is None:
                            cls_n = classes_by_name.get(cur_type)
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
