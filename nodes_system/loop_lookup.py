"""Deterministic loop candidate discovery, condition building, and validation."""

from __future__ import annotations

import re
from typing import Any, Dict, FrozenSet, List, Optional, Set, Tuple

from .constants import VALID_IDENT_RE, VALID_PAIR_RE
from .cpp_lexer import normalize_cpp_type
from .godot_safety import check_stl_container_godot_safety
from .node_lookup import (
    _strip_type_modifiers,
    collect_available_file_pairs,
    collect_available_types,
    filter_lookup_candidates,
)

MODAL_LOOP_OPTIONS: List[str] = ["for_each", "for_index", "while", "auto"]
LOOP_MODAL_FIELD_ORDER: List[str] = [
    "file_pair", "name", "collection", "iterator_type",
    "iterator_var", "condition", "description",
]
DETERMINISTIC_LOOP_FIELDS: FrozenSet[str] = frozenset(
    {"file_pair", "collection", "iterator_type", "iterator_var", "condition"}
)
CONDITION_OPERATORS: Tuple[str, ...] = ("<", "<=", ">", ">=", "==", "!=")
CONDITION_COMPOSE_PREFIX: str = "[Compose: <symbol> <op> <value>]"

_SUPPORTED_LOOP_TYPES: FrozenSet[str] = frozenset(
    {"for_each", "for_index", "while", "do_while", "auto"}
)
_LOOP_TYPE_ALIASES: Dict[str, str] = {"range_for": "for_each", "agent": "auto"}
_INTEGRAL_TYPES: Tuple[str, ...] = (
    "size_t", "int", "uint64_t", "int64_t", "uint32_t", "int32_t",
    "unsigned int", "long", "unsigned long", "long long", "unsigned long long",
    "short", "unsigned short", "uint16_t", "int16_t", "uint8_t", "int8_t", "ptrdiff_t",
)
_INTEGRAL_TYPE_SET: FrozenSet[str] = frozenset(_INTEGRAL_TYPES)
_NUMERIC_TYPE_SET: FrozenSet[str] = _INTEGRAL_TYPE_SET | {"float", "double", "long double"}
_CPP_KEYWORDS: FrozenSet[str] = frozenset({
    "auto", "bool", "break", "case", "char", "class", "const", "continue", "default",
    "do", "double", "else", "enum", "extern", "false", "float", "for", "if", "inline",
    "int", "long", "namespace", "nullptr", "private", "protected", "public", "return",
    "short", "signed", "sizeof", "static", "struct", "switch", "this", "true",
    "unsigned", "using", "virtual", "void", "volatile", "while",
})

_AUTO_INDEX_COND_RE = re.compile(
    r"^[A-Za-z_][A-Za-z0-9_]*\s*<\s*(?:[A-Za-z_][A-Za-z0-9_]*\.size\(\)|\d+)$"
)
_INDEX_COMPARE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\s*(?:<=|>=|<|>)\s*\S+")
_NUM_LITERAL_RE = re.compile(r"^-?\d+(?:\.\d+)?[fFuUlL]*$")
_COMPARE_OP_RE = re.compile(r"(<=|>=|==|!=|<<|>>|<|>|=)")

__all__ = [
    "MODAL_LOOP_OPTIONS", "LOOP_MODAL_FIELD_ORDER", "DETERMINISTIC_LOOP_FIELDS",
    "CONDITION_OPERATORS", "CONDITION_COMPOSE_PREFIX",
    "collect_loop_collections", "collect_loop_iterator_types",
    "collect_loop_iterator_vars", "collect_loop_bool_symbols",
    "collect_loop_condition_lhs_symbols", "collect_loop_condition_rhs_values",
    "collect_loop_conditions", "get_loop_field_candidates",
    "build_structured_condition", "validate_loop_condition",
    "resolve_agent_loop_type", "adjust_loop_fields_on_change",
    "validate_and_adjust_loop_fields",
]


def _normalize_loop_type_token(loop_type: Optional[str]) -> str:
    raw = (loop_type or "").strip().lower()
    return _LOOP_TYPE_ALIASES.get(raw, raw)


def _strip_cv_ref_type(type_str: str) -> str:
    s = normalize_cpp_type(type_str or "")
    while s:
        prev = s
        s = re.sub(r"^(?:const|volatile)(?:\s+|$)", "", s).strip()
        s = re.sub(r"(?:(?<![A-Za-z0-9_])(?:const|volatile)|&)+$", "", s).strip()
        if s == prev:
            break
    return s


def _is_integral_type(type_str: str) -> bool:
    return _strip_cv_ref_type(type_str) in _INTEGRAL_TYPE_SET


def _is_numeric_type(type_str: str) -> bool:
    return _strip_cv_ref_type(type_str) in _NUMERIC_TYPE_SET


def _is_bool_type(type_str: str) -> bool:
    return _strip_cv_ref_type(type_str) == "bool"


def _default_elem_type_for_container(cont: Dict[str, Any]) -> str:
    ctype = str(cont.get("container_type") or "").strip()
    elems = [normalize_cpp_type(str(e)) for e in cont.get("element_or_kv_types", []) if str(e).strip()]
    if ctype in ("std::unordered_map", "std::map", "std::multimap", "std::unordered_multimap"):
        return f"std::pair<const {elems[0]}, {elems[1]}>" if len(elems) >= 2 else "const auto &"
    if ctype == "std::bitset":
        return "bool"
    return elems[0] if elems else "const auto &"


def _iter_iterable_containers(arch_data: Dict[str, Any]) -> List[Dict[str, Any]]:
    data = arch_data if isinstance(arch_data, dict) else {}
    out: List[Dict[str, Any]] = []
    for node in data.get("nodes", []):
        if not isinstance(node, dict):
            continue
        fpair = str(node.get("file_pair") or "").strip()
        for c in node.get("containers", []):
            if not isinstance(c, dict):
                continue
            ctype = str(c.get("container_type") or "").strip()
            cname = str(c.get("name") or "").strip()
            if not cname or ctype == "Ref":
                continue
            out.append({
                "name": cname, "container_type": ctype,
                "element_or_kv_types": list(c.get("element_or_kv_types") or []),
                "capacity": c.get("capacity"), "file_pair": fpair,
                "has_size": ctype != "c_array",
                "has_empty": ctype not in ("c_array", "std::bitset"),
                "default_iterator_type": _default_elem_type_for_container(c),
            })
    return out


def _get_container_meta(arch_data: Dict[str, Any], collection: str) -> Optional[Dict[str, Any]]:
    target = (collection or "").strip()
    return next((c for c in _iter_iterable_containers(arch_data) if c["name"] == target), None) if target else None


def _iter_existing_loops(arch_data: Dict[str, Any]) -> List[Dict[str, Any]]:
    data = arch_data if isinstance(arch_data, dict) else {}
    out: List[Dict[str, Any]] = []
    for node in data.get("nodes", []):
        if not isinstance(node, dict):
            continue
        if node.get("kind") == "loop" and isinstance(node.get("loop_info"), dict):
            out.append(node["loop_info"])
        out.extend(lp for lp in node.get("loops", []) if isinstance(lp, dict))
    return out


def collect_loop_collections(
    arch_data: Dict[str, Any], file_pair: str = "", loop_type: str = ""
) -> List[str]:
    """Return iterable container/C-array names from `arch_data` (excluding `Ref`)."""
    target_pair = (file_pair or "").strip()
    same_pair: Set[str] = set()
    other_pair: Set[str] = set()
    for c in _iter_iterable_containers(arch_data):
        (same_pair if target_pair and c["file_pair"] == target_pair else other_pair).add(c["name"])
    ordered = sorted(same_pair, key=lambda s: (s.lower(), s)) + sorted(
        other_pair - same_pair, key=lambda s: (s.lower(), s)
    )
    if _normalize_loop_type_token(loop_type) in ("while", "do_while", "auto") and "" not in ordered:
        ordered.append("")
    return ordered


def collect_loop_iterator_types(
    arch_data: Dict[str, Any], collection: str = "", loop_type: str = "for_each"
) -> List[str]:
    """Return prioritized valid C++ iterator types from `arch_data`."""
    lt = _normalize_loop_type_token(loop_type) or "for_each"
    avail = collect_available_types(arch_data, include_void=False)
    if lt == "for_index":
        found = [t for t in _INTEGRAL_TYPES if t in avail or t in ("size_t", "int", "uint64_t", "int64_t")]
        found.extend(t for t in avail if _is_integral_type(t))
        return list(dict.fromkeys(found))

    prio: List[str] = []
    meta = _get_container_meta(arch_data, collection)
    if meta is not None:
        elem_t = meta["default_iterator_type"]
        prio.append(elem_t)
        base = _strip_cv_ref_type(elem_t)
        if base and base != "auto":
            if base != elem_t:
                prio.append(base)
            prio.extend([f"const {base} &", f"{base} &"])

    if lt in ("while", "do_while"):
        prio.extend(["bool", "auto", "int", "size_t"])
    elif lt == "auto":
        prio.extend(["const auto &", "auto", "auto &", "size_t", "int", "bool"])
    else:
        prio.extend(["const auto &", "auto", "auto &"])

    prio.extend(c["default_iterator_type"] for c in _iter_iterable_containers(arch_data))
    return list(dict.fromkeys(prio + avail))


def collect_loop_iterator_vars(
    arch_data: Dict[str, Any], collection: str = "", loop_type: str = "for_each"
) -> List[str]:
    """Return existing `arch_data` loop iterator names and parameter/member identifiers."""
    target_coll = (collection or "").strip()
    lt = _normalize_loop_type_token(loop_type) or "for_each"
    m_same, m_other, s_type, o_loops = set(), set(), set(), set()

    for lp in _iter_existing_loops(arch_data):
        ivar = str(lp.get("iterator_var") or "").strip()
        if not ivar or not VALID_IDENT_RE.match(ivar) or ivar in _CPP_KEYWORDS:
            continue
        lp_coll = str(lp.get("collection") or "").strip()
        lp_lt = _normalize_loop_type_token(str(lp.get("loop_type") or ""))
        if target_coll and lp_coll == target_coll:
            (m_same if lp_lt == lt else m_other).add(ivar)
        elif lp_lt == lt:
            s_type.add(ivar)
        else:
            o_loops.add(ivar)

    other_idents: Set[str] = set()
    for node in (arch_data if isinstance(arch_data, dict) else {}).get("nodes", []):
        if not isinstance(node, dict):
            continue
        for item in list(node.get("parameters", [])) + list(node.get("members", [])):
            if isinstance(item, dict):
                ident = str(item.get("name") or "").strip()
                if ident and VALID_IDENT_RE.match(ident) and ident not in _CPP_KEYWORDS:
                    other_idents.add(ident)

    ordered: List[str] = []
    for bucket in (m_same, m_other, s_type, o_loops, other_idents):
        ordered.extend(sorted(bucket, key=lambda s: (s.lower(), s)))
    return list(dict.fromkeys(ordered))


def _collect_symbol_table(
    arch_data: Dict[str, Any], collection: str = "", iterator_var: str = "", loop_type: str = ""
) -> Dict[str, str]:
    """Map valid condition LHS/RHS symbol expressions in `arch_data` to `'bool'` or `'numeric'`."""
    symbols: Dict[str, str] = {}
    data = arch_data if isinstance(arch_data, dict) else {}
    struct_fields: Dict[str, List[Tuple[str, str]]] = {}

    for node in data.get("nodes", []):
        if not isinstance(node, dict):
            continue
        nkind, nname = str(node.get("kind") or ""), str(node.get("name") or "").strip()
        if nkind == "global":
            for m in node.get("members", []):
                if isinstance(m, dict):
                    mname, mtype = str(m.get("name") or nname).strip(), str(m.get("type") or "")
                    if _is_bool_type(mtype):
                        symbols[mname] = "bool"
                    elif _is_numeric_type(mtype):
                        symbols[mname] = "numeric"
        elif nkind in ("class", "struct") and nname:
            f_list: List[Tuple[str, str]] = []
            for m in node.get("members", []):
                if not isinstance(m, dict):
                    continue
                mname, mtype = str(m.get("name") or "").strip(), str(m.get("type") or "")
                if mname and (_is_bool_type(mtype) or _is_numeric_type(mtype)):
                    tag = "bool" if _is_bool_type(mtype) else "numeric"
                    symbols[f"{nname}.{mname}"] = tag
                    f_list.append((mname, tag))
            struct_fields[nname] = f_list
        elif nkind in ("function", "method") and nname:
            rtype = str(node.get("return_type") or "")
            if not (_is_bool_type(rtype) or _is_numeric_type(rtype)):
                continue
            tag = "bool" if _is_bool_type(rtype) else "numeric"
            parent = str(node.get("parent") or "").strip()
            sym = f"{parent.rsplit('::', 1)[-1]}::{nname}" if (nkind == "method" and parent) else nname
            symbols[sym] = tag
            if not node.get("parameters"):
                symbols[f"{sym}()"] = tag

    for c in _iter_iterable_containers(data):
        if c["has_size"]:
            symbols[f"{c['name']}.size()"] = "numeric"
        if c["has_empty"]:
            symbols[f"{c['name']}.empty()"] = "bool"

    lt = _normalize_loop_type_token(loop_type)
    ivar = (iterator_var or "").strip()
    meta = _get_container_meta(data, collection)
    if ivar and VALID_IDENT_RE.match(ivar) and ivar not in _CPP_KEYWORDS:
        is_index_loop = lt == "for_index" or (
            lt == "auto" and resolve_agent_loop_type("auto", collection, "", "", data) == "for_index"
        )
        if is_index_loop or lt == "":
            symbols[ivar] = "numeric"
        elif meta is not None:
            elem_base = _strip_cv_ref_type(meta["default_iterator_type"])
            if _is_numeric_type(elem_base):
                symbols[ivar] = "numeric"
            elif _is_bool_type(elem_base):
                symbols[ivar] = "bool"
        if meta is not None and not is_index_loop:
            elem_base = _strip_cv_ref_type(meta["default_iterator_type"])
            for mname, mtag in struct_fields.get(elem_base, []):
                symbols[f"{ivar}.{mname}"] = mtag

    for lp in _iter_existing_loops(data):
        if _normalize_loop_type_token(str(lp.get("loop_type") or "")) == "for_index":
            lp_iv = str(lp.get("iterator_var") or "").strip()
            if lp_iv and lp_iv not in symbols:
                symbols[lp_iv] = "numeric"
    return symbols


def collect_loop_bool_symbols(arch_data: Dict[str, Any]) -> List[str]:
    """Return boolean globals, struct/class members, and bool-returning callables in `arch_data`."""
    g_list, m_list, f_list = [], [], []
    for node in (arch_data if isinstance(arch_data, dict) else {}).get("nodes", []):
        if not isinstance(node, dict):
            continue
        nkind, nname = str(node.get("kind") or ""), str(node.get("name") or "").strip()
        if nkind == "global":
            for m in node.get("members", []):
                if isinstance(m, dict) and _is_bool_type(str(m.get("type") or "")):
                    mname = str(m.get("name") or nname).strip()
                    if mname:
                        g_list.extend([f"!{mname}", mname])
        elif nkind in ("class", "struct") and nname:
            for m in node.get("members", []):
                if isinstance(m, dict) and _is_bool_type(str(m.get("type") or "")):
                    mname = str(m.get("name") or "").strip()
                    if mname:
                        m_list.extend([f"{nname}.{mname}", f"!{nname}.{mname}"])
        elif nkind in ("function", "method") and nname and _is_bool_type(str(node.get("return_type") or "")):
            parent = str(node.get("parent") or "").strip()
            f_list.append(f"{parent.rsplit('::', 1)[-1]}::{nname}" if (nkind == "method" and parent) else nname)
    return list(dict.fromkeys(
        g_list + sorted(m_list, key=lambda s: (s.lstrip("!").lower(), s)) + sorted(f_list, key=lambda s: (s.lower(), s))
    ))


def collect_loop_condition_lhs_symbols(
    arch_data: Dict[str, Any], collection: str = "", iterator_var: str = "", loop_type: str = ""
) -> List[str]:
    """Return valid LHS symbols from `arch_data` for structured condition building."""
    sym_table = _collect_symbol_table(arch_data, collection, iterator_var, loop_type)
    prio: List[str] = []
    ivar, coll = (iterator_var or "").strip(), (collection or "").strip()
    if ivar and ivar in sym_table:
        prio.append(ivar)
    if coll:
        prio.extend(s for s in (f"{coll}.size()", f"{coll}.empty()") if s in sym_table)
    if ivar:
        prio.extend(k for k in sorted(sym_table) if k.startswith(f"{ivar}."))
    rest = sorted(
        (k for k in sym_table if not k.endswith("()") or k.endswith((".size()", ".empty()"))),
        key=lambda s: (s.lower(), s),
    )
    return list(dict.fromkeys(prio + rest))


def _extract_existing_loop_bounds(arch_data: Dict[str, Any]) -> List[str]:
    bounds: List[str] = []
    for lp in _iter_existing_loops(arch_data):
        m = re.search(r"(?:<=|>=|==|!=|<|>)\s*(.+)$", str(lp.get("condition") or "").strip())
        if m and m.group(1).strip() not in bounds:
            bounds.append(m.group(1).strip())
    return bounds


def collect_loop_condition_rhs_values(
    arch_data: Dict[str, Any], lhs: str = "", collection: str = "", loop_type: str = ""
) -> List[str]:
    """Return type-compatible RHS values from `arch_data` for structured conditions."""
    sym_table = _collect_symbol_table(arch_data, collection, "", loop_type)
    lhs_clean = (lhs or "").strip()
    lhs_kind = sym_table.get(lhs_clean, "")
    if not lhs_kind and lhs_clean.startswith("!") and sym_table.get(lhs_clean[1:].strip()) == "bool":
        lhs_kind = "bool"

    if lhs_kind == "bool":
        bs = sorted((k for k, v in sym_table.items() if v == "bool" and not k.endswith("()")), key=lambda s: (s.lower(), s))
        return list(dict.fromkeys(["false", "true"] + bs))

    prio: List[str] = []
    meta = _get_container_meta(arch_data, collection)
    if meta is not None:
        if meta["has_size"]:
            prio.append(f"{meta['name']}.size()")
        if meta.get("capacity") is not None:
            prio.append(str(meta["capacity"]))
    prio.extend(b for b in _extract_existing_loop_bounds(arch_data) if b not in ("true", "false"))
    prio.extend(["0", "1"])
    for c in _iter_iterable_containers(arch_data):
        if c["has_size"]:
            prio.append(f"{c['name']}.size()")
        if c.get("capacity") is not None:
            prio.append(str(c["capacity"]))
    num_syms = sorted((k for k, v in sym_table.items() if v == "numeric" and not k.endswith("()")), key=lambda s: (s.lower(), s))
    out = prio + num_syms + (["false", "true"] if not lhs_kind else [])
    return list(dict.fromkeys(out))


def collect_loop_conditions(
    arch_data: Dict[str, Any], collection: str = "", iterator_var: str = "", loop_type: str = ""
) -> List[str]:
    """Combine direct bool symbols, existing loop conditions, and structured presets."""
    lt = _normalize_loop_type_token(loop_type)
    coll = (collection or "").strip()
    ivar = (iterator_var or "").strip() or "i"
    meta = _get_container_meta(arch_data, coll)

    prio: List[str] = []
    if lt in ("for_index", "auto") and meta is not None:
        if meta["has_size"]:
            prio.append(f"{ivar} < {coll}.size()")
        elif meta.get("capacity") is not None:
            prio.append(f"{ivar} < {meta['capacity']}")

    ex_match, ex_other = [], []
    for lp in _iter_existing_loops(arch_data):
        cond = str(lp.get("condition") or "").strip()
        if cond:
            (ex_match if coll and str(lp.get("collection") or "").strip() == coll else ex_other).append(cond)

    bool_syms = collect_loop_bool_symbols(arch_data)
    presets: List[str] = []
    if meta is not None:
        if meta["has_empty"]:
            presets.append(f"!{coll}.empty()")
        if meta["has_size"]:
            presets.append(f"{coll}.size() > 0")
    sym_table = _collect_symbol_table(arch_data, coll, ivar, lt)
    if "game_over" in sym_table:
        presets.append("game_over == false")
    if "CallOfGodyArena.initialized" in sym_table:
        presets.append("CallOfGodyArena.initialized == true")
    if "starting_zombies" in sym_table and lt in ("for_index", "auto", ""):
        presets.append(f"{ivar} < starting_zombies")

    combined = (bool_syms + presets + ex_match + ex_other) if lt in ("while", "do_while") else (prio + ex_match + presets + bool_syms + ex_other)
    return list(dict.fromkeys(combined))


def get_loop_field_candidates(
    field_key: str, fields: Dict[str, str], arch_data: Dict[str, Any],
    query: str = "", limit: Optional[int] = None,
) -> List[str]:
    """Return deterministic `arch_map.json` candidates for any deterministic loop modal field."""
    fpair = (fields.get("file_pair") or "").strip()
    ltype = (fields.get("loop_type") or "for_each").strip()
    coll = (fields.get("collection") or "").strip()
    ivar = (fields.get("iterator_var") or "").strip()

    if field_key == "file_pair":
        raw = collect_available_file_pairs(arch_data)
    elif field_key == "collection":
        raw = collect_loop_collections(arch_data, file_pair=fpair, loop_type=ltype)
    elif field_key == "iterator_type":
        raw = collect_loop_iterator_types(arch_data, collection=coll, loop_type=ltype)
    elif field_key == "iterator_var":
        raw = collect_loop_iterator_vars(arch_data, collection=coll, loop_type=ltype)
    elif field_key == "condition":
        raw = [CONDITION_COMPOSE_PREFIX] + collect_loop_conditions(
            arch_data, collection=coll, iterator_var=ivar, loop_type=ltype
        )
    else:
        return []

    max_items = len(raw) if limit is None else max(0, int(limit))
    if not (query or "").strip():
        return raw[:max_items]
    return filter_lookup_candidates(query, raw, limit=max_items or 1, allow_fuzzy=True)


def build_structured_condition(
    lhs: str, op: str, rhs: str, arch_data: Dict[str, Any],
    collection: str = "", iterator_var: str = "", loop_type: str = "",
) -> Tuple[bool, str, str]:
    """Validate and format `<lhs> <op> <rhs>` against `arch_data` symbols and types."""
    lhs_s, op_s, rhs_s = (lhs or "").strip(), (op or "").strip(), (rhs or "").strip()
    if not lhs_s:
        return False, "Condition left-hand side symbol cannot be empty", ""
    if op_s not in CONDITION_OPERATORS:
        return False, f"Invalid condition operator '{op_s}': expected {', '.join(CONDITION_OPERATORS)}", ""
    if not rhs_s:
        return False, f"Incomplete condition syntax: missing right-hand side after '{op_s}'", ""

    sym_table = _collect_symbol_table(arch_data, collection, iterator_var, loop_type)
    lhs_kind = sym_table.get(lhs_s)
    if lhs_kind is None:
        return False, f"Unknown or non-comparable condition symbol '{lhs_s}' in arch_map.json", ""

    if lhs_kind == "bool":
        if op_s not in ("==", "!="):
            return False, f"Operator '{op_s}' is invalid for boolean symbol '{lhs_s}'", ""
        if rhs_s not in ("true", "false") and sym_table.get(rhs_s) != "bool":
            return False, f"Type mismatch: '{rhs_s}' is not compatible with boolean '{lhs_s}'", ""
        return True, "", f"{lhs_s} {op_s} {rhs_s}"

    if rhs_s in ("true", "false") or sym_table.get(rhs_s) == "bool":
        return False, f"Type mismatch: boolean '{rhs_s}' is not compatible with numeric '{lhs_s}'", ""
    if not _NUM_LITERAL_RE.match(rhs_s) and sym_table.get(rhs_s) != "numeric":
        return False, f"Unknown or incompatible right-hand side '{rhs_s}' for numeric '{lhs_s}'", ""
    return True, "", f"{lhs_s} {op_s} {rhs_s}"


def validate_loop_condition(
    condition: str, arch_data: Dict[str, Any],
    collection: str = "", iterator_var: str = "", loop_type: str = "",
) -> Tuple[bool, str]:
    """Validate `condition` against `arch_data` bool symbols, loop conditions, or `<lhs> <op> <rhs>`."""
    cond = (condition or "").strip()
    lt = _normalize_loop_type_token(loop_type)
    if not cond:
        return (False, f"Condition is required for '{lt}' loops") if lt in ("while", "do_while", "for_index") else (True, "")

    sym_table = _collect_symbol_table(arch_data, collection, iterator_var, loop_type)
    bare = cond[1:].strip() if cond.startswith("!") else cond
    bare_no_call = bare[:-2].strip() if bare.endswith("()") and not bare.endswith((".size()", ".empty()")) else bare
    if sym_table.get(bare) == "bool" or sym_table.get(bare_no_call) == "bool":
        return True, ""
    if cond in set(collect_loop_conditions(arch_data, collection, iterator_var, loop_type)):
        return True, ""

    matches = list(_COMPARE_OP_RE.finditer(cond))
    if len(matches) != 1:
        return False, f"Invalid or unknown condition '{cond}': select an arch_map.json bool symbol or '<symbol> <op> <value>'"

    m = matches[0]
    op_tok, lhs_tok, rhs_tok = m.group(1), cond[: m.start()].strip(), cond[m.end() :].strip()
    if op_tok not in CONDITION_OPERATORS:
        return False, f"Invalid condition operator '{op_tok}' in '{cond}'"
    if not lhs_tok:
        return False, f"Incomplete condition syntax: missing left-hand side before '{op_tok}'"
    if not rhs_tok:
        return False, f"Incomplete condition syntax: missing right-hand side after '{op_tok}'"

    ok, err, _fmt = build_structured_condition(
        lhs_tok, op_tok, rhs_tok, arch_data, collection=collection, iterator_var=iterator_var, loop_type=loop_type
    )
    return ok, err


def resolve_agent_loop_type(
    loop_type: str, collection: str, iterator_type: str, condition: str,
    arch_data: Optional[Dict[str, Any]] = None,
) -> str:
    """Resolve `'auto'`/`'agent'`/`'range_for'` into concrete C++ loop strategy."""
    lt = _normalize_loop_type_token(loop_type) or "auto"
    if lt != "auto":
        return lt
    coll = (collection or "").strip()
    if not coll:
        return "while"
    meta = _get_container_meta(arch_data or {}, coll) if arch_data else None
    if meta is not None and meta["container_type"] == "std::bitset":
        return "for_index"
    if _is_integral_type(normalize_cpp_type(iterator_type or "")):
        return "for_index"
    if _INDEX_COMPARE_RE.match((condition or "").strip()):
        return "for_index"
    return "for_each"


def adjust_loop_fields_on_change(
    fields: Dict[str, str], changed_key: str, arch_data: Dict[str, Any]
) -> Dict[str, str]:
    """Adjust dependent loop modal fields (`iterator_type`, `condition`, `iterator_var`) on edit."""
    out = dict(fields)
    raw_lt = _normalize_loop_type_token(out.get("loop_type") or "for_each") or "for_each"
    coll = (out.get("collection") or "").strip()
    if coll == "(none)":
        coll = ""
        out["collection"] = ""
    ivar = (out.get("iterator_var") or "").strip()
    itype = normalize_cpp_type(out.get("iterator_type") or "")
    cond = (out.get("condition") or "").strip()

    eff_lt = resolve_agent_loop_type(raw_lt, coll, "" if changed_key == "loop_type" else itype, cond, arch_data)
    meta = _get_container_meta(arch_data, coll)
    elem_t = meta["default_iterator_type"] if meta is not None else "const auto &"

    if changed_key in ("loop_type", "collection", "iterator_var"):
        if eff_lt == "for_index":
            if changed_key == "loop_type" or not _is_integral_type(itype):
                out["iterator_type"] = "size_t"
            if not ivar:
                cands = collect_loop_iterator_vars(arch_data, coll, "for_index")
                ivar = cands[0] if cands else "i"
                out["iterator_var"] = ivar
            if meta is not None and (not cond or _AUTO_INDEX_COND_RE.match(cond)):
                if meta["has_size"]:
                    out["condition"] = f"{ivar} < {coll}.size()"
                elif meta.get("capacity") is not None:
                    out["condition"] = f"{ivar} < {meta['capacity']}"
        elif eff_lt == "for_each":
            if changed_key in ("loop_type", "collection") or not itype or _is_integral_type(itype):
                out["iterator_type"] = elem_t
            if not ivar:
                cands = collect_loop_iterator_vars(arch_data, coll, "for_each")
                if cands:
                    out["iterator_var"] = cands[0]
            if changed_key == "loop_type" and _AUTO_INDEX_COND_RE.match(cond):
                out["condition"] = ""
        elif eff_lt in ("while", "do_while") and changed_key == "loop_type":
            if not itype or itype == elem_t or _is_integral_type(itype):
                out["iterator_type"] = "bool"
            if _AUTO_INDEX_COND_RE.match(cond):
                out["condition"] = ""
    return out


def _is_valid_loop_iterator_type(itype: str, arch_data: Dict[str, Any]) -> bool:
    norm = normalize_cpp_type(itype)
    if not norm or not check_stl_container_godot_safety(norm, arch_data)[0]:
        return False
    avail = set(collect_available_types(arch_data, include_void=False))
    extra = {"auto", "const auto &", "auto &"} | {c["default_iterator_type"] for c in _iter_iterable_containers(arch_data)}
    if norm in avail or norm in extra:
        return True
    base = _strip_cv_ref_type(norm)
    return base in avail or base in extra


def validate_and_adjust_loop_fields(
    fields: Dict[str, str], arch_data: Dict[str, Any]
) -> Tuple[bool, str, Dict[str, Any]]:
    """Strictly validate loop modal fields against `arch_map.json` and normalize `loop_info`."""
    pair = (fields.get("file_pair") or "").strip()
    if not VALID_PAIR_RE.match(pair) or pair not in set(collect_available_file_pairs(arch_data)):
        return False, f"Invalid or unknown file_pair '{pair}': must exist in arch_map.json", {}

    name = (fields.get("name") or "").strip()
    if not VALID_IDENT_RE.match(name):
        return False, "Invalid loop name: must be a valid C++ identifier", {}

    raw_lt = _normalize_loop_type_token(fields.get("loop_type") or "for_each")
    if raw_lt not in _SUPPORTED_LOOP_TYPES:
        return False, f"Unknown loop_type '{fields.get('loop_type')}'", {}

    coll = (fields.get("collection") or "").strip()
    if coll == "(none)":
        coll = ""
    if coll and coll not in set(collect_loop_collections(arch_data)):
        return False, f"Unknown or non-iterable collection '{coll}' in arch_map.json", {}

    itype = normalize_cpp_type(fields.get("iterator_type") or "")
    ivar = (fields.get("iterator_var") or "").strip()
    cond = (fields.get("condition") or "").strip()
    resolved_lt = resolve_agent_loop_type(raw_lt, coll, itype, cond, arch_data)

    if resolved_lt == "for_each" and not coll:
        return False, "for_each loop requires an existing collection from arch_map.json", {}
    if resolved_lt == "for_index" and not coll and not cond:
        return False, "for_index loop requires a collection or condition", {}

    known_vars = set(collect_loop_iterator_vars(arch_data, coll, resolved_lt))
    if resolved_lt in ("for_each", "for_index"):
        if not ivar or not VALID_IDENT_RE.match(ivar) or ivar in _CPP_KEYWORDS:
            return False, f"Invalid or missing iterator_var '{ivar}' for '{resolved_lt}' loop", {}
        if ivar not in known_vars:
            return False, f"Unknown iterator_var '{ivar}': select an existing identifier from arch_map.json", {}
    elif ivar and (not VALID_IDENT_RE.match(ivar) or ivar in _CPP_KEYWORDS or ivar not in known_vars):
        return False, f"Unknown or invalid iterator_var '{ivar}' in arch_map.json", {}

    meta = _get_container_meta(arch_data, coll)
    if resolved_lt == "for_index":
        if not itype or itype in ("auto", "const auto &", "auto &"):
            itype = "size_t"
        elif not _is_integral_type(itype):
            return False, f"Invalid iterator_type '{itype}' for for_index loop: expected integral type (e.g. size_t or int)", {}
    elif resolved_lt == "for_each":
        elem_t = meta["default_iterator_type"] if meta is not None else "const auto &"
        if not itype:
            itype = elem_t
        else:
            ok_safe, safe_err = check_stl_container_godot_safety(itype, arch_data)
            if not ok_safe:
                return False, safe_err, {}
            if not _is_valid_loop_iterator_type(itype, arch_data):
                return False, f"Unknown iterator_type '{itype}' in arch_map.json", {}
            base_it, base_el = _strip_cv_ref_type(itype), _strip_cv_ref_type(elem_t)
            if meta is not None and base_it != "auto" and base_el != "auto":
                if _strip_type_modifiers(base_it) != _strip_type_modifiers(base_el):
                    return False, f"Incompatible iterator_type '{itype}' for collection '{coll}' (expected '{elem_t}' or 'const auto &')", {}
    else:
        if not itype:
            itype = "bool"
        else:
            ok_safe, safe_err = check_stl_container_godot_safety(itype, arch_data)
            if not ok_safe:
                return False, safe_err, {}
            if not _is_valid_loop_iterator_type(itype, arch_data):
                return False, f"Unknown iterator_type '{itype}' in arch_map.json", {}

    if resolved_lt == "for_index" and not cond and meta is not None:
        if meta["has_size"]:
            cond = f"{ivar} < {coll}.size()"
        elif meta.get("capacity") is not None:
            cond = f"{ivar} < {meta['capacity']}"

    ok_cond, cond_err = validate_loop_condition(
        cond, arch_data, collection=coll, iterator_var=ivar, loop_type=resolved_lt
    )
    if not ok_cond:
        return False, cond_err, {}

    return True, "", {
        "loop_type": raw_lt,
        "resolved_loop_type": resolved_lt,
        "collection": coll or None,
        "iterator_type": itype,
        "iterator_var": ivar or None,
        "condition": cond or None,
    }
