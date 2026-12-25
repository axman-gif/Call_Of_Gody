"""C++17 comment-stripping, tokenization, and type/declaration lexer helpers."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set, Tuple

__all__ = [
    "strip_comments_preserve_newlines",
    "extract_includes",
    "_blank_preprocessor_lines",
    "_line_of_offset",
    "_find_matching",
    "_split_top_level",
    "normalize_cpp_type",
    "parse_container_from_type",
    "_split_type_and_name",
    "_parse_parameter_list",
    "_strip_leading_storage",
    "_iter_top_level_items",
    "_parse_var_stmt",
    "_parse_func_header",
    "_extract_local_containers_from_body",
]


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
    """Extract ordered unique `(local_includes, system_includes)` from `#include` lines."""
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
    """Replace `#...` preprocessor lines with spaces while preserving line numbers."""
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
    """Return the 1-based line number for character `offset` in `text`."""
    return text.count("\n", 0, offset) + 1


def _find_matching(text: str, open_idx: int, open_ch: str, close_ch: str) -> int:
    """Return the matching `close_ch` index for `open_ch` at `open_idx`, or -1."""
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
    """Split `text` by `sep` at nesting depth 0 outside strings and brackets."""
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
    """Normalize whitespace, `godot::` prefixes, template spacing, and `&`/`*` tokens."""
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
    """Extract container metadata dict for `std::vector`, `unordered_map`, `map`, `bitset`, C-array, or `Ref<T>`."""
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
    m = re.match(r"^std::map<(.+)>$", norm_type)
    if m:
        kv = [normalize_cpp_type(x) for x in _split_top_level(m.group(1), ",")]
        return {
            "name": var_name,
            "container_type": "std::map",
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
    """Parse a C++ parameter list into `[{"name": ..., "type": ...}]`, stripping defaults."""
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

            if ch == ";":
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
    """Extract local STL container and fixed C-array declarations from a function body."""
    containers: List[Dict[str, Any]] = []
    seen: Set[str] = set()
    # Match `std::vector<...> name`, `std::unordered_map<...> name`, `std::map<...> name`, `std::bitset<N> name`
    for m in re.finditer(
        r"\b(std::(?:vector|unordered_map|map|bitset)\s*<[^;{}()]+>)\s+([A-Za-z_][A-Za-z0-9_]*)",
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
