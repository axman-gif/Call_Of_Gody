"""Pure-Python candidate discovery, parameter cursor analysis, and type validation."""

from __future__ import annotations

import re
from typing import Any, Dict, FrozenSet, List, Optional, Set, Tuple

from .constants import VALID_IDENT_RE, VALID_PAIR_RE
from .cpp_lexer import _find_matching, _split_type_and_name, normalize_cpp_type
from .font_manager import split_graphemes
from .godot_safety import (
    GODOT_UNSAFE_CLASSES,
    GODOT_VALUE_TYPES,
    PROJECT_GODOT_CLASSES,
    STL_CONTAINER_NAMES,
    STL_WRAPPER_TEMPLATES,
    check_stl_container_godot_safety,
    is_ref_smart_pointer,
)

NODE_MODAL_FIELD_ORDER: List[str] = [
    "file_pair", "name", "parent", "return_type", "parameters", "description",
]

LOOKUP_FIELDS: FrozenSet[str] = frozenset({"file_pair", "parent", "return_type", "parameters"})

BUILTIN_CPP_TYPES: Tuple[str, ...] = (
    "void", "bool", "char", "unsigned char", "short", "unsigned short",
    "int", "unsigned int", "long", "unsigned long", "long long", "unsigned long long",
    "float", "double", "long double", "size_t",
    "int8_t", "int16_t", "int32_t", "int64_t",
    "uint8_t", "uint16_t", "uint32_t", "uint64_t",
    "std::string", "auto",
)

PROJECT_CPP_TYPES: Tuple[str, ...] = (
    "Vector2", "Vector3", "Color", "Rect2", "Rectangle", "String", "Node2D",
    "Image", "Texture2D", "AudioStream", "AudioStreamPlayer", "Font",
    "Engine", "Input", "RenderingServer",
    "GDExtensionBool", "GDExtensionClassLibraryPtr",
    "GDExtensionInitialization *", "GDExtensionInterfaceGetProcAddress",
    "ModuleInitializationLevel",
)

CONTAINER_TYPE_PREFIXES: FrozenSet[str] = STL_CONTAINER_NAMES | frozenset({"Ref"})

_EXCLUDED_PLACEHOLDER_TYPES: FrozenSet[str] = frozenset({"container", "enum", "Ref<T>"})

_COMMON_QUALIFIED_TYPES: Tuple[str, ...] = (
    "const String &", "std::vector<int>", "std::vector<float>",
    "std::unordered_map<std::string, bool>", "Ref<Texture2D>", "Ref<Image>", "void *",
)

_PREFIX_ONLY_KEYWORDS: FrozenSet[str] = frozenset({"const", "volatile", "struct", "enum", "class"})
_SIGN_KEYWORDS: FrozenSet[str] = frozenset({"unsigned", "signed"})
_SIZE_KEYWORDS: FrozenSet[str] = frozenset({"long", "short"})
_SIGN_CONT_WORDS: Tuple[str, ...] = ("char", "short", "int", "long", "double")
_SIZE_CONT_WORDS: Tuple[str, ...] = ("int", "long", "double")
_PRIMITIVE_TYPE_WORDS: FrozenSet[str] = frozenset(
    {"void", "bool", "char", "short", "int", "long", "float", "double", "auto"}
)

__all__ = [
    "NODE_MODAL_FIELD_ORDER", "LOOKUP_FIELDS", "BUILTIN_CPP_TYPES",
    "PROJECT_CPP_TYPES", "CONTAINER_TYPE_PREFIXES",
    "collect_available_file_pairs", "collect_available_parents",
    "collect_available_types", "filter_lookup_candidates",
    "extract_param_segment_at_cursor", "get_field_lookup_suggestions",
    "apply_lookup_selection", "validate_parameters_text",
    "validate_node_modal_fields",
]


def _edit_distance(a: str, b: str, max_dist: int = 2) -> int:
    """Compute bounded Levenshtein distance, returning `max_dist + 1` when exceeded."""
    if a == b:
        return 0
    la, lb = len(a), len(b)
    if abs(la - lb) > max_dist:
        return max_dist + 1
    if la == 0 or lb == 0:
        return max(la, lb)
    prev = list(range(lb + 1))
    for i, ca in enumerate(a, 1):
        curr = [i]
        row_min = i
        for j, cb in enumerate(b, 1):
            val = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + (0 if ca == cb else 1))
            curr.append(val)
            if val < row_min:
                row_min = val
        if row_min > max_dist:
            return max_dist + 1
        prev = curr
    return prev[-1]


def _strip_type_modifiers(type_str: str) -> str:
    """Strip outer cv-qualifiers, pointers, references, and array suffixes."""
    s = re.sub(r"\s*\[\d*\]\s*$", "", (type_str or "").strip())
    s = re.sub(r"\b(?:const|volatile)\b", "", s).replace("&", "").replace("*", "")
    return " ".join(s.split())


def _format_container_entry(cont: Dict[str, Any]) -> Optional[str]:
    """Format a structured container entry into a concrete C++ type string."""
    ctype = str(cont.get("container_type") or "").strip()
    elems = [str(e).strip() for e in cont.get("element_or_kv_types", []) if str(e).strip()]
    cap = cont.get("capacity")
    if ctype == "std::vector" and elems:
        return f"std::vector<{elems[0]}>"
    if ctype == "std::unordered_map" and len(elems) >= 2:
        return f"std::unordered_map<{elems[0]}, {elems[1]}>"
    if ctype == "std::map" and len(elems) >= 2:
        return f"std::map<{elems[0]}, {elems[1]}>"
    if ctype == "std::bitset" and cap is not None:
        return f"std::bitset<{cap}>"
    if ctype == "c_array" and elems and cap is not None:
        return f"{elems[0]} [{cap}]"
    if ctype == "Ref" and elems and elems[0] != "T":
        return f"Ref<{elems[0]}>"
    return None


def collect_available_file_pairs(arch_data: Dict[str, Any]) -> List[str]:
    """Return sorted union of known `file_pair` stems from `arch_data`."""
    pairs: Set[str] = set()
    data = arch_data if isinstance(arch_data, dict) else {}
    for src_dict in (
        data.get("file_pairs"),
        (data.get("ui_state") or {}).get("color_codes", {}).get("file_pairs"),
    ):
        if isinstance(src_dict, dict):
            pairs.update(str(k).strip() for k in src_dict if str(k).strip())
    for node in data.get("nodes", []):
        if isinstance(node, dict) and node.get("file_pair"):
            s = str(node["file_pair"]).strip()
            if s:
                pairs.add(s)
    return sorted(pairs)


def collect_available_parents(
    arch_data: Dict[str, Any], file_pair: Optional[str] = None
) -> List[str]:
    """Return sorted `class`/`struct` node IDs, prioritizing matching `file_pair`."""
    data = arch_data if isinstance(arch_data, dict) else {}
    target_pair = (file_pair or "").strip()
    same_pair: Set[str] = set()
    other_pair: Set[str] = set()
    for node in data.get("nodes", []):
        if not isinstance(node, dict) or node.get("kind") not in ("class", "struct"):
            continue
        nid = str(node.get("id") or "").strip()
        if not nid:
            continue
        if target_pair and str(node.get("file_pair") or "").strip() == target_pair:
            same_pair.add(nid)
        else:
            other_pair.add(nid)
    return sorted(same_pair, key=lambda s: (s.lower(), s)) + sorted(
        other_pair, key=lambda s: (s.lower(), s)
    )


def collect_available_types(
    arch_data: Dict[str, Any], include_void: bool = True
) -> List[str]:
    """Collect deduplicated sorted C++, Godot, and project types from `arch_data`."""
    data = arch_data if isinstance(arch_data, dict) else {}
    found: Set[str] = set()

    def _add_type(raw_t: Optional[str]) -> None:
        if not raw_t:
            return
        t = normalize_cpp_type(str(raw_t))
        if not t or t in _EXCLUDED_PLACEHOLDER_TYPES or (not include_void and t == "void"):
            return
        found.add(t)

    for t in (*BUILTIN_CPP_TYPES, *PROJECT_CPP_TYPES, *_COMMON_QUALIFIED_TYPES):
        _add_type(t)

    types_map = (data.get("ui_state") or {}).get("color_codes", {}).get("types")
    if isinstance(types_map, dict):
        for t in types_map:
            _add_type(t)

    for node in data.get("nodes", []):
        if not isinstance(node, dict):
            continue
        if node.get("kind") in ("class", "struct", "enum") and node.get("name"):
            _add_type(str(node["name"]))
        _add_type(node.get("return_type"))
        for p in node.get("parameters", []):
            if isinstance(p, dict):
                _add_type(p.get("type"))
        for m in node.get("members", []):
            if isinstance(m, dict):
                _add_type(m.get("type"))
        for c in node.get("containers", []):
            if isinstance(c, dict):
                _add_type(_format_container_entry(c))

    return sorted(found, key=lambda s: (s.lower(), s))


def filter_lookup_candidates(
    query: str,
    candidates: List[str],
    limit: int = 8,
    allow_fuzzy: bool = True,
) -> List[str]:
    """Filter and deterministically rank candidates across exact, prefix, fuzzy, and substring tiers."""
    if limit <= 0:
        return []
    deduped = list(dict.fromkeys(candidates))
    q = (query or "").strip().lower()
    if not q:
        return deduped[:limit]

    tier1: List[str] = []
    tier2: List[str] = []
    tier3: List[str] = []
    for c in deduped:
        cl = c.lower()
        short_l = cl.rsplit("::", 1)[-1] if "::" in cl else cl
        if cl == q:
            tier1.append(c)
        elif cl.startswith(q) or ("::" in cl and short_l.startswith(q)):
            tier2.append(c)
        elif q in cl:
            tier3.append(c)

    tier4: List[str] = []
    if not tier1 and not tier2 and allow_fuzzy and len(q) >= 3:
        scored: List[Tuple[int, int, str, str]] = []
        for c in deduped:
            cl = c.lower()
            forms = [cl, _strip_type_modifiers(c).lower()]
            if "::" in cl:
                forms.append(cl.rsplit("::", 1)[-1])
            dists = [_edit_distance(q, f, 2) for f in forms if f]
            best_d = min(dists) if dists else 3
            if best_d <= 2:
                scored.append((best_d, len(c), cl, c))
        scored.sort()
        tier4 = [item[3] for item in scored]

    return list(dict.fromkeys(tier1 + tier2 + tier4 + tier3))[:limit]


def _build_grapheme_index_maps(text: str) -> Tuple[List[str], List[int], List[int]]:
    """Return `(clusters, g_to_c, c_to_g)` for exact char <-> grapheme mapping."""
    clusters = split_graphemes(text)
    g_to_c: List[int] = [0]
    c_to_g: List[int] = [0] * (len(text) + 1)
    c_pos = 0
    for g_idx, cl in enumerate(clusters):
        for off in range(len(cl)):
            c_to_g[c_pos + off] = g_idx
        c_pos += len(cl)
        g_to_c.append(c_pos)
    c_to_g[len(text)] = len(clusters)
    return clusters, g_to_c, c_to_g


def _scan_top_level(text: str, target: str) -> List[int]:
    """Return char indices of `target` outside `(...)`, `[...]`, `{...}`, `<...>`, and quotes."""
    hits: List[int] = []
    p_d = b_d = c_d = a_d = 0
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch in ('"', "'"):
            q = ch
            i += 1
            while i < n:
                if text[i] == "\\" and i + 1 < n:
                    i += 2
                    continue
                if text[i] == q:
                    i += 1
                    break
                i += 1
            continue
        if ch == target and p_d == 0 and b_d == 0 and c_d == 0 and a_d == 0:
            hits.append(i)
        elif ch == "(":
            p_d += 1
        elif ch == ")" and p_d > 0:
            p_d -= 1
        elif ch == "[":
            b_d += 1
        elif ch == "]" and b_d > 0:
            b_d -= 1
        elif ch == "{":
            c_d += 1
        elif ch == "}" and c_d > 0:
            c_d -= 1
        elif ch == "<" and p_d == 0 and c_d == 0:
            a_d += 1
        elif ch == ">" and a_d > 0 and p_d == 0 and c_d == 0:
            a_d -= 1
        i += 1
    return hits


def _top_level_comma_spans(text: str) -> List[Tuple[int, int]]:
    """Return char-offset `(start, end)` spans for comma-separated parameter segments."""
    commas = _scan_top_level(text, ",")
    spans: List[Tuple[int, int]] = []
    prev = 0
    for idx in commas:
        spans.append((prev, idx))
        prev = idx + 1
    spans.append((prev, len(text)))
    return spans


def _tokenize_param_decl(decl: str) -> List[Tuple[str, str, int, int]]:
    """Tokenize a parameter declaration into `(kind, text, start_c, end_c)`."""
    tokens: List[Tuple[str, str, int, int]] = []
    i, n = 0, len(decl)
    while i < n:
        if decl[i].isspace():
            i += 1
        elif decl[i] in ("*", "&"):
            start = i
            i += 2 if (decl[i] == "&" and i + 1 < n and decl[i + 1] == "&") else 1
            tokens.append(("ptr_ref", decl[start:i], start, i))
        elif decl[i] == "[":
            start = i
            i += 1
            while i < n and decl[i] != "]":
                i += 1
            if i < n:
                i += 1
            tokens.append(("array", decl[start:i], start, i))
        elif decl[i].isalpha() or decl[i] in ("_", "~"):
            start = i
            while i < n and (decl[i].isalnum() or decl[i] in ("_", ":")):
                i += 1
            if i < n and decl[i] == "<":
                a_d = 1
                i += 1
                while i < n and a_d > 0:
                    a_d += 1 if decl[i] == "<" else (-1 if decl[i] == ">" else 0)
                    i += 1
            tokens.append(("word", decl[start:i], start, i))
        else:
            tokens.append(("other", decl[i], i, i + 1))
            i += 1
    return tokens


def extract_param_segment_at_cursor(text: str, cursor_g: int) -> Dict[str, Any]:
    """Analyze the full parameter segment at `cursor_g` for type lookup & replacement."""
    clusters, g_to_c, c_to_g = _build_grapheme_index_maps(text)
    cg = max(0, min(len(clusters), int(cursor_g)))
    c_cursor = g_to_c[cg]

    spans = _top_level_comma_spans(text)
    seg_start_c, seg_end_c = next(
        ((s, e) for s, e in spans if s <= c_cursor <= e), spans[-1]
    )
    seg_start_g, seg_end_g = c_to_g[seg_start_c], c_to_g[seg_end_c]
    seg_raw = text[seg_start_c:seg_end_c]
    rel_c = c_cursor - seg_start_c

    eq_hits = _scan_top_level(seg_raw, "=")
    eq_rel = eq_hits[0] if eq_hits else -1
    if eq_rel != -1 and rel_c > eq_rel:
        return {
            "seg_start_g": seg_start_g, "seg_end_g": seg_end_g,
            "type_start_g": cg, "type_end_g": cg,
            "type_query": "", "editing_type": False,
        }

    decl_raw = seg_raw[:eq_rel] if eq_rel != -1 else seg_raw
    toks = _tokenize_param_decl(decl_raw)
    if not toks:
        return {
            "seg_start_g": seg_start_g, "seg_end_g": seg_end_g,
            "type_start_g": cg, "type_end_g": cg,
            "type_query": "", "editing_type": True,
        }

    idx = 0
    while idx < len(toks) and toks[idx][0] == "word" and toks[idx][1] in _PREFIX_ONLY_KEYWORDS:
        idx += 1

    if idx == len(toks):
        ts_c, te_c = seg_start_c + toks[0][2], seg_start_c + len(decl_raw)
        return {
            "seg_start_g": seg_start_g, "seg_end_g": seg_end_g,
            "type_start_g": c_to_g[ts_c], "type_end_g": c_to_g[te_c],
            "type_query": decl_raw[toks[0][2] :].strip(), "editing_type": True,
        }

    incomplete_prefix = False
    while idx < len(toks) and toks[idx][0] == "word":
        w = toks[idx][1]
        if w in _SIGN_KEYWORDS:
            idx += 1
            if idx == len(toks):
                incomplete_prefix = True
                break
            if toks[idx][0] == "word" and any(pw.startswith(toks[idx][1]) for pw in _SIGN_CONT_WORDS):
                continue
            break
        if w in _SIZE_KEYWORDS:
            idx += 1
            if idx == len(toks):
                incomplete_prefix = decl_raw.endswith((" ", "\t"))
                break
            if toks[idx][0] == "word" and any(pw.startswith(toks[idx][1]) for pw in _SIZE_CONT_WORDS):
                continue
            break
        idx += 1
        break

    base_end_rel = toks[idx - 1][3]
    dec_start = idx
    while idx < len(toks) and (
        toks[idx][0] == "ptr_ref"
        or (toks[idx][0] == "word" and toks[idx][1] in ("const", "volatile"))
    ):
        idx += 1
    dec_end_rel = toks[idx - 1][3] if idx > dec_start else base_end_rel
    has_param = idx < len(toks)

    if incomplete_prefix and idx == dec_start and not has_param:
        ts_c, te_c = seg_start_c + toks[0][2], seg_start_c + len(decl_raw)
        return {
            "seg_start_g": seg_start_g, "seg_end_g": seg_end_g,
            "type_start_g": c_to_g[ts_c], "type_end_g": c_to_g[te_c],
            "type_query": decl_raw[toks[0][2] :].strip(), "editing_type": True,
        }

    if has_param:
        editing = rel_c <= base_end_rel
        t_end_rel = base_end_rel
    elif dec_end_rel > base_end_rel:
        if (decl_raw.endswith((" ", "\t")) and rel_c > dec_end_rel) or (base_end_rel < rel_c < dec_end_rel):
            editing = False
            t_end_rel = dec_end_rel
        else:
            editing = True
            t_end_rel = dec_end_rel if rel_c > base_end_rel else base_end_rel
    else:
        editing = rel_c <= base_end_rel
        t_end_rel = base_end_rel

    ts_c, te_c = seg_start_c + toks[0][2], seg_start_c + t_end_rel
    return {
        "seg_start_g": seg_start_g, "seg_end_g": seg_end_g,
        "type_start_g": c_to_g[ts_c], "type_end_g": c_to_g[te_c],
        "type_query": text[ts_c:te_c].strip() if editing else "",
        "editing_type": editing,
    }


def get_field_lookup_suggestions(
    field_key: str,
    text: str,
    cursor_g: int,
    arch_data: Dict[str, Any],
    file_pair: Optional[str] = None,
    limit: int = 8,
) -> List[str]:
    """Return deterministically ranked autocomplete suggestions for `field_key`."""
    if field_key == "file_pair":
        return filter_lookup_candidates(text, collect_available_file_pairs(arch_data), limit=limit)
    if field_key == "parent":
        return filter_lookup_candidates(
            text, collect_available_parents(arch_data, file_pair=file_pair), limit=limit
        )
    if field_key == "return_type":
        return filter_lookup_candidates(
            text, collect_available_types(arch_data, include_void=True), limit=limit
        )
    if field_key == "parameters":
        info = extract_param_segment_at_cursor(text, cursor_g)
        if not info["editing_type"]:
            return []
        return filter_lookup_candidates(
            info["type_query"], collect_available_types(arch_data, include_void=False), limit=limit
        )
    return []


def apply_lookup_selection(
    field_key: str, text: str, cursor_g: int, chosen: str
) -> Tuple[str, int]:
    """Apply `chosen` suggestion to `field_key`, returning `(new_text, new_cursor_g)`."""
    if field_key != "parameters":
        return chosen, len(split_graphemes(chosen))
    info = extract_param_segment_at_cursor(text, cursor_g)
    clusters = split_graphemes(text)
    ts = max(0, min(len(clusters), int(info["type_start_g"])))
    te = max(ts, min(len(clusters), int(info["type_end_g"])))
    prefix, suffix = "".join(clusters[:ts]), "".join(clusters[te:])
    needs_space = (not suffix) or (not suffix[0].isspace() and suffix[0] not in ("*", "&", "["))
    inserted = chosen + (" " if needs_space else "")
    return prefix + inserted + suffix, len(split_graphemes(prefix + inserted))


def _strip_outer_qualifiers(norm_type: str) -> str:
    """Strip outer cv-qualifiers and pointer/reference decorators without altering `<...>` inner args."""
    s = norm_type.strip()
    while True:
        prev = s
        s = re.sub(r"^(?:const|volatile)(?:\s+|$)", "", s).strip()
        s = re.sub(r"(?:(?<![A-Za-z0-9_])(?:const|volatile)|[*&])+$", "", s).strip()
        if s == prev:
            break
    return s


def _split_template_call(core: str) -> Optional[Tuple[str, List[str], bool]]:
    """Split `Template<a, b>` into `(name, args, has_empty_arg)` when `<` matches final `>`."""
    s = core.strip()
    lt = s.find("<")
    if lt <= 0:
        return None
    tname = s[:lt].strip()
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_:]*$", tname):
        return None
    close_idx = _find_matching(s, lt, "<", ">")
    if close_idx != len(s) - 1:
        return None
    inner = s[lt + 1 : close_idx].strip()
    if not inner:
        return tname, [], True
    args = [inner[s_c:e_c].strip() for s_c, e_c in _top_level_comma_spans(inner)]
    return tname, args, any(not a for a in args)


def _collect_valid_base_types(arch_data: Dict[str, Any]) -> Set[str]:
    """Extract valid non-container base type names from built-ins and `arch_data`."""
    bases: Set[str] = set(GODOT_VALUE_TYPES) | set(GODOT_UNSAFE_CLASSES) | set(PROJECT_GODOT_CLASSES)

    def _register(t_str: str) -> None:
        norm = normalize_cpp_type(t_str)
        if not norm or norm in _EXCLUDED_PLACEHOLDER_TYPES or norm == "void":
            return
        core = _strip_outer_qualifiers(re.sub(r"\s*\[\d*\]\s*$", "", norm).strip())
        if not core or core in _EXCLUDED_PLACEHOLDER_TYPES or core == "void":
            return
        parsed = _split_template_call(core)
        if parsed is not None:
            tname, args, _ = parsed
            if tname == "std::bitset":
                return
            if tname == "std::array":
                if args:
                    _register(args[0])
                return
            if tname == "Ref":
                if args and args[0] != "T":
                    _register(args[0])
                return
            if tname in STL_CONTAINER_NAMES or tname in STL_WRAPPER_TEMPLATES:
                for arg in args:
                    _register(arg)
                return
        bases.add(core)

    for t in collect_available_types(arch_data, include_void=False):
        _register(t)
    return bases


def _closest_type_suggestion(bad: str, candidates: Set[str]) -> Optional[str]:
    """Find closest valid type within Levenshtein distance `<= 2`, if any."""
    q = (bad or "").strip().lower()
    if not q:
        return None
    scored = [
        (d, len(c), c.lower(), c)
        for c in candidates
        for d in (_edit_distance(q, c.lower(), 2),)
        if d <= 2
    ]
    if not scored:
        return None
    scored.sort()
    return scored[0][3]


def _validate_cpp_type(
    raw_type: str,
    base_types: Set[str],
    arch_data: Optional[Dict[str, Any]] = None,
) -> Tuple[bool, str, Optional[str]]:
    """Recursively validate a C++ parameter type expression and Godot STL safety."""
    norm = normalize_cpp_type(raw_type)
    if not norm:
        return False, "", None

    safe, safety_err = check_stl_container_godot_safety(norm, arch_data)
    if not safe:
        return False, safety_err, None

    no_arr = re.sub(r"\s*\[\d*\]\s*$", "", norm).strip()
    core = _strip_outer_qualifiers(no_arr)

    if core == "void":
        return (True, "", None) if "*" in no_arr else (False, "void", None)
    if not core or core in _EXCLUDED_PLACEHOLDER_TYPES:
        return False, core or norm, None

    parsed = _split_template_call(core)
    if parsed is not None:
        tname, args, has_empty = parsed
        if tname == "std::bitset":
            ok_bs = not has_empty and len(args) == 1 and args[0].isdigit() and int(args[0]) > 0
            return (True, "", None) if ok_bs else (False, core, None)
        if tname == "Ref":
            if has_empty or len(args) != 1:
                return False, core, None
            if not is_ref_smart_pointer(core):
                return (
                    False,
                    f"Unsafe Godot type '{core}': '{args[0]}' is not a valid RefCounted/Resource target for Ref<T>",
                    None,
                )
            return _validate_cpp_type(args[0], base_types, arch_data)
        if tname == "std::array":
            if has_empty or len(args) != 2 or not args[1].strip():
                return False, core, None
            return _validate_cpp_type(args[0], base_types, arch_data)
        if tname in ("std::map", "std::unordered_map", "std::multimap", "std::unordered_multimap", "std::pair"):
            if has_empty or len(args) != 2:
                return False, core, None
            for arg in args:
                ok, bad, sug = _validate_cpp_type(arg, base_types, arch_data)
                if not ok:
                    return False, bad, sug
            return True, "", None
        if tname in ("std::stack", "std::queue", "std::priority_queue"):
            if has_empty or not (1 <= len(args) <= 2):
                return False, core, None
            for arg in args:
                ok, bad, sug = _validate_cpp_type(arg, base_types, arch_data)
                if not ok:
                    return False, bad, sug
            return True, "", None
        if tname in STL_CONTAINER_NAMES or tname in ("std::optional", "std::unique_ptr", "std::shared_ptr", "std::weak_ptr"):
            if has_empty or len(args) != 1:
                return False, core, None
            return _validate_cpp_type(args[0], base_types, arch_data)
        if tname in ("std::tuple", "std::variant"):
            if has_empty or not args:
                return False, core, None
            for arg in args:
                ok, bad, sug = _validate_cpp_type(arg, base_types, arch_data)
                if not ok:
                    return False, bad, sug
            return True, "", None

    if core in base_types or ("::" in core and core.rsplit("::", 1)[-1] in base_types):
        return True, "", None
    return False, core, _closest_type_suggestion(core, base_types)


def validate_parameters_text(raw: str, arch_data: Dict[str, Any]) -> Dict[str, Any]:
    """Validate comma-separated C++ parameter declarations against known/project types."""
    text = (raw or "").strip()
    if not text or text == "void":
        return {"valid": True, "error": "", "invalid_types": [], "parsed": []}

    segments: List[str] = []
    for s_c, e_c in _top_level_comma_spans(text):
        seg = text[s_c:e_c].strip()
        if not seg:
            return {
                "valid": False,
                "error": "Empty parameter declaration in parameter list",
                "invalid_types": [],
                "parsed": [],
            }
        segments.append(seg)

    base_types = _collect_valid_base_types(arch_data)
    parsed: List[Dict[str, str]] = []
    for seg in segments:
        eq_hits = _scan_top_level(seg, "=")
        no_def = seg[: eq_hits[0]].strip() if eq_hits else seg
        if not no_def:
            return {
                "valid": False,
                "error": "Empty parameter declaration before '='",
                "invalid_types": [],
                "parsed": [],
            }

        norm_type, pname, _ = _split_type_and_name(no_def)
        if not norm_type and pname:
            norm_type, pname = normalize_cpp_type(pname), ""
        elif norm_type and pname in ("const", "volatile", "unsigned", "signed"):
            norm_type, pname = normalize_cpp_type(no_def), ""
        elif norm_type and pname in _PRIMITIVE_TYPE_WORDS:
            last_w = norm_type.split()[-1] if norm_type.split() else ""
            if last_w in (_SIGN_KEYWORDS | _SIZE_KEYWORDS | {"const", "volatile"}):
                norm_type, pname = normalize_cpp_type(no_def), ""

        ok, bad, sug = _validate_cpp_type(norm_type, base_types, arch_data)
        if not ok:
            if bad.startswith("Unsafe Godot type "):
                msg = bad
            else:
                msg = f"Invalid parameter type '{bad}'" + (f" (did you mean '{sug}'?)" if sug else "")
            return {"valid": False, "error": msg, "invalid_types": [(bad, sug)], "parsed": []}
        if not pname:
            return {
                "valid": False,
                "error": f"Parameter type '{norm_type}' is missing a parameter name",
                "invalid_types": [],
                "parsed": [],
            }
        if not VALID_IDENT_RE.match(pname):
            return {
                "valid": False,
                "error": f"Invalid parameter name '{pname}': must be a valid C++ identifier",
                "invalid_types": [],
                "parsed": [],
            }
        parsed.append({"name": pname, "type": norm_type})

    return {"valid": True, "error": "", "invalid_types": [], "parsed": parsed}


def validate_node_modal_fields(fields: Dict[str, str], arch_data: Dict[str, Any]) -> Tuple[bool, str]:
    """Validate `add_node` / `edit_node` modal field inputs before mutation."""
    pair = (fields.get("file_pair") or "").strip()
    sym = (fields.get("name") or "").strip()
    kind = (fields.get("kind") or "function").strip().lower()
    valid_kinds = {"function", "method", "class", "struct", "enum", "global", "container", "loop"}

    if not VALID_PAIR_RE.match(pair):
        return False, "Invalid file_pair stem: must match ^[A-Za-z_][A-Za-z0-9_]*$"
    if not VALID_IDENT_RE.match(sym):
        return False, "Invalid node name: must be a valid C++ identifier"
    if kind not in valid_kinds:
        return False, f"Invalid node kind: {fields.get('kind')}"

    ret_t = (fields.get("return_type") or "").strip()
    if ret_t:
        ok_ret, err_ret = check_stl_container_godot_safety(ret_t, arch_data)
        if not ok_ret:
            return False, err_ret

    params_raw = (fields.get("parameters") or "").strip()
    if params_raw:
        res = validate_parameters_text(params_raw, arch_data)
        if not res["valid"]:
            return False, res["error"]
    return True, ""
