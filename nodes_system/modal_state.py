"""Pure-Python modal overlay state, lifecycle routing, and field/popup helpers."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from .font_manager import split_graphemes
from .gui_text_edit import (
    clamp_cursor,
    compute_multiline_scroll_line,
    cursor_to_line_col,
    normalize_selection,
)
from .loop_lookup import (
    CONDITION_COMPOSE_PREFIX,
    CONDITION_OPERATORS,
    DETERMINISTIC_LOOP_FIELDS,
    LOOP_MODAL_FIELD_ORDER,
    MODAL_LOOP_OPTIONS,
    adjust_loop_fields_on_change,
    build_structured_condition,
    collect_loop_bool_symbols,
    collect_loop_collections,
    collect_loop_condition_lhs_symbols,
    collect_loop_condition_rhs_values,
    collect_loop_iterator_types,
    collect_loop_iterator_vars,
    get_loop_field_candidates,
)
from .node_lookup import (
    LOOKUP_FIELDS,
    NODE_MODAL_FIELD_ORDER,
    apply_lookup_selection,
    collect_available_file_pairs,
    get_field_lookup_suggestions,
    validate_parameters_text,
)

MODAL_KIND_OPTIONS: List[str] = [
    "function",
    "method",
    "class",
    "struct",
    "global",
    "container",
    "enum",
    "loop",
]

POPUP_MAX_ROWS: int = 8
DESC_LINE_H: float = 16.0
DESC_FONT_SIZE: float = 13.0
DEFAULT_DESC_WRAP_W: float = 398.0
DEFAULT_DESC_MAX_VIS: int = 4

_LOOP_MODAL_TYPES = ("add_loop", "edit_loop")
_NODE_MODAL_TYPES = ("add_node", "edit_node")

__all__ = [
    "MODAL_KIND_OPTIONS",
    "MODAL_LOOP_OPTIONS",
    "POPUP_MAX_ROWS",
    "DESC_LINE_H",
    "DESC_FONT_SIZE",
    "DEFAULT_DESC_WRAP_W",
    "DEFAULT_DESC_MAX_VIS",
    "OverlayState",
    "make_overlay_state",
    "is_text_modal_open",
    "is_loop_modal",
    "get_modal_field_order",
    "is_deterministic_modal_field",
    "is_lookup_field",
    "resolve_edit_overlay_kind",
    "reset_condition_compose",
    "reset_modal_interaction_state",
    "get_cursor",
    "clear_field_selection",
    "get_field_selection",
    "sync_desc_scroll",
    "clamp_popup_scroll",
    "scroll_popup_by",
    "refresh_param_validation",
    "refresh_autocomplete",
    "apply_selected_suggestion",
    "open_overlay_state",
]


@dataclass
class OverlayState:
    """Mutable screen-space overlay, submenu scroll, warning, and modal state."""

    active_overlay: Optional[str] = None
    fonts_scroll_y: float = 0.0
    colors_scroll_y: float = 0.0
    warning_msg: str = ""
    warning_deadline: float = 0.0
    modal_fields: Dict[str, str] = field(default_factory=dict)
    modal_field_order: List[str] = field(default_factory=list)
    modal_active_idx: int = 0
    modal_error: str = ""
    modal_cursors: Dict[str, int] = field(default_factory=dict)
    cursor_blink_epoch: float = 0.0
    desc_scroll_line: int = 0
    autocomplete_open: bool = False
    autocomplete_idx: int = -1
    autocomplete_suggestions: List[str] = field(default_factory=list)
    autocomplete_field: str = ""
    param_validation_error: str = ""
    modal_selection_anchors: Dict[str, Optional[int]] = field(default_factory=dict)
    dragging_text_field: Optional[str] = None
    backspace_hold_active: bool = False
    backspace_hold_elapsed: float = 0.0
    backspace_repeat_accum: float = 0.0
    popup_scroll_offset: int = 0
    condition_compose_step: int = 0
    condition_compose_lhs: str = ""
    condition_compose_op: str = ""


def make_overlay_state() -> OverlayState:
    """Construct a fresh `OverlayState` instance."""
    return OverlayState()


def is_text_modal_open(active_overlay: Optional[str]) -> bool:
    """Return True when a keyboard-capturing text modal is open."""
    return active_overlay in ("add_node", "add_loop", "edit_node", "edit_loop", "rename_stage")


def is_loop_modal(active_overlay: Optional[str]) -> bool:
    """Return True when `active_overlay` is either `'add_loop'` or `'edit_loop'`."""
    return active_overlay in _LOOP_MODAL_TYPES


def get_modal_field_order(active_overlay: Optional[str]) -> List[str]:
    """Return ordered field keys for `active_overlay`."""
    if active_overlay in _NODE_MODAL_TYPES:
        return list(NODE_MODAL_FIELD_ORDER)
    if active_overlay in _LOOP_MODAL_TYPES:
        return list(LOOP_MODAL_FIELD_ORDER)
    if active_overlay == "rename_stage":
        return ["name"]
    return []


def is_deterministic_modal_field(active_overlay: Optional[str], fkey: str) -> bool:
    """Return True when `fkey` is locked to `arch_map.json` deterministic candidates."""
    return active_overlay in _LOOP_MODAL_TYPES and fkey in DETERMINISTIC_LOOP_FIELDS


def is_lookup_field(active_overlay: Optional[str], fkey: str) -> bool:
    """Return True when `fkey` exposes a dropdown/autocomplete candidate list."""
    if active_overlay in _NODE_MODAL_TYPES:
        return fkey in LOOKUP_FIELDS
    if active_overlay in _LOOP_MODAL_TYPES:
        return fkey in DETERMINISTIC_LOOP_FIELDS
    return False


def resolve_edit_overlay_kind(
    arch_data: Dict[str, Any], selected_node_id: Optional[str]
) -> Optional[str]:
    """Return `'edit_loop'` for loop nodes, `'edit_node'` for non-loop nodes, else `None`."""
    if not selected_node_id:
        return None
    nodes = arch_data.get("nodes", []) if isinstance(arch_data, dict) else []
    sel_node = next(
        (n for n in nodes if isinstance(n, dict) and n.get("id") == selected_node_id),
        None,
    )
    if sel_node is None:
        return None
    return "edit_loop" if sel_node.get("kind") == "loop" else "edit_node"


def reset_condition_compose(state: OverlayState) -> None:
    """Reset the 3-step structured condition composition state."""
    state.condition_compose_step = 0
    state.condition_compose_lhs = ""
    state.condition_compose_op = ""


def reset_modal_interaction_state(
    state: OverlayState, clear_selections: bool = True
) -> None:
    """Reset transient selection, drag, backspace-hold, popup-scroll, and compose state."""
    state.dragging_text_field = None
    state.backspace_hold_active = False
    state.backspace_hold_elapsed = 0.0
    state.backspace_repeat_accum = 0.0
    state.popup_scroll_offset = 0
    reset_condition_compose(state)
    if clear_selections:
        state.modal_selection_anchors.clear()


def get_cursor(state: OverlayState, fkey: str) -> int:
    """Return clamped grapheme cursor position for `fkey`, initializing at end if absent."""
    text = state.modal_fields.get(fkey, "")
    if fkey not in state.modal_cursors:
        pos = len(split_graphemes(text))
        state.modal_cursors[fkey] = pos
        return pos
    pos = clamp_cursor(text, state.modal_cursors[fkey])
    state.modal_cursors[fkey] = pos
    return pos


def clear_field_selection(state: OverlayState, fkey: str) -> None:
    """Clear selection anchor for `fkey`."""
    state.modal_selection_anchors[fkey] = None


def get_field_selection(state: OverlayState, fkey: str) -> Optional[Tuple[int, int]]:
    """Return normalized `(start_g, end_g)` selection range for `fkey`, or `None`."""
    text = state.modal_fields.get(fkey, "")
    cursor = get_cursor(state, fkey)
    anchor = state.modal_selection_anchors.get(fkey)
    return normalize_selection(text, anchor, cursor)


def sync_desc_scroll(
    state: OverlayState,
    max_width: float = DEFAULT_DESC_WRAP_W,
    max_vis: int = DEFAULT_DESC_MAX_VIS,
    active_font: Optional[Any] = None,
) -> None:
    """Keep the `description` cursor line visible inside the multiline viewport."""
    desc_text = state.modal_fields.get("description", "")
    c_line, _c_px, spans = cursor_to_line_col(
        desc_text, get_cursor(state, "description"), max_width, DESC_FONT_SIZE, active_font
    )
    state.desc_scroll_line = compute_multiline_scroll_line(
        c_line, state.desc_scroll_line, max_vis, len(spans)
    )


def clamp_popup_scroll(state: OverlayState, max_rows: int = POPUP_MAX_ROWS) -> int:
    """Clamp `popup_scroll_offset` and ensure `autocomplete_idx` remains visible."""
    total = len(state.autocomplete_suggestions)
    vis = max(1, int(max_rows))
    max_scroll = max(0, total - vis)
    offset = max(0, min(int(state.popup_scroll_offset), max_scroll))
    idx = state.autocomplete_idx
    if 0 <= idx < total:
        if idx < offset:
            offset = idx
        elif idx >= offset + vis:
            offset = min(max_scroll, idx - vis + 1)
    state.popup_scroll_offset = offset
    return offset


def scroll_popup_by(
    state: OverlayState, delta_rows: int, max_rows: int = POPUP_MAX_ROWS
) -> int:
    """Scroll popup list by `delta_rows`, clamped to available suggestion bounds."""
    total = len(state.autocomplete_suggestions)
    vis = max(1, int(max_rows))
    max_scroll = max(0, total - vis)
    state.popup_scroll_offset = max(
        0, min(max_scroll, int(state.popup_scroll_offset) + int(delta_rows))
    )
    return state.popup_scroll_offset


def refresh_param_validation(
    state: OverlayState, arch_data: Optional[Dict[str, Any]]
) -> None:
    """Recompute live parameter validation error for `add_node` and `edit_node`."""
    if arch_data is None or state.active_overlay not in _NODE_MODAL_TYPES:
        state.param_validation_error = ""
        return
    raw_params = state.modal_fields.get("parameters", "").strip()
    if not raw_params:
        state.param_validation_error = ""
        return
    res = validate_parameters_text(raw_params, arch_data)
    state.param_validation_error = "" if res.get("valid") else str(res.get("error") or "")


def _loop_condition_compose_candidates(
    state: OverlayState, arch_data: Dict[str, Any]
) -> List[str]:
    """Return candidates for the active step of structured condition composition."""
    coll = state.modal_fields.get("collection", "")
    ivar = state.modal_fields.get("iterator_var", "")
    ltype = state.modal_fields.get("loop_type", "for_each")
    if state.condition_compose_step == 1:
        return collect_loop_condition_lhs_symbols(
            arch_data, collection=coll, iterator_var=ivar, loop_type=ltype
        )
    if state.condition_compose_step == 2:
        lhs = state.condition_compose_lhs.strip()
        bool_syms = set(collect_loop_bool_symbols(arch_data))
        if lhs in bool_syms or lhs.endswith(".empty()"):
            return ["==", "!="]
        rhs_cands = collect_loop_condition_rhs_values(
            arch_data, lhs=lhs, collection=coll, loop_type=ltype
        )
        if rhs_cands and all(v in ("true", "false") or v in bool_syms for v in rhs_cands):
            return ["==", "!="]
        return list(CONDITION_OPERATORS)
    if state.condition_compose_step == 3:
        return collect_loop_condition_rhs_values(
            arch_data, lhs=state.condition_compose_lhs, collection=coll, loop_type=ltype
        )
    return []


def refresh_autocomplete(
    state: OverlayState, arch_data: Optional[Dict[str, Any]], auto_open: bool = False
) -> None:
    """Refresh dropdown/autocomplete candidates for the currently focused modal field."""
    if (
        state.active_overlay not in (*_NODE_MODAL_TYPES, *_LOOP_MODAL_TYPES)
        or not state.modal_field_order
    ):
        state.autocomplete_suggestions = []
        state.autocomplete_open = False
        state.autocomplete_idx = -1
        state.autocomplete_field = ""
        state.popup_scroll_offset = 0
        reset_condition_compose(state)
        return

    idx = max(0, min(state.modal_active_idx, len(state.modal_field_order) - 1))
    cur_key = state.modal_field_order[idx]
    if not is_lookup_field(state.active_overlay, cur_key):
        state.autocomplete_suggestions = []
        state.autocomplete_open = False
        state.autocomplete_idx = -1
        state.autocomplete_field = ""
        state.popup_scroll_offset = 0
        reset_condition_compose(state)
        return

    if arch_data is None:
        return

    if state.active_overlay in _NODE_MODAL_TYPES:
        sugs = get_field_lookup_suggestions(
            cur_key,
            state.modal_fields.get(cur_key, ""),
            get_cursor(state, cur_key),
            arch_data,
            file_pair=state.modal_fields.get("file_pair", ""),
        )
    else:
        if cur_key == "condition" and state.condition_compose_step > 0:
            sugs = _loop_condition_compose_candidates(state, arch_data)
        else:
            sugs = get_loop_field_candidates(
                cur_key, state.modal_fields, arch_data, query="", limit=None
            )

    state.autocomplete_suggestions = sugs
    state.autocomplete_field = cur_key if sugs else ""
    if not sugs:
        state.autocomplete_open = False
        state.autocomplete_idx = -1
        state.popup_scroll_offset = 0
    else:
        if state.autocomplete_idx >= len(sugs):
            state.autocomplete_idx = len(sugs) - 1
        if auto_open:
            state.autocomplete_open = True
            state.autocomplete_idx = -1
            state.popup_scroll_offset = 0
        clamp_popup_scroll(state)


def apply_selected_suggestion(
    state: OverlayState,
    fkey: str,
    chosen: str,
    arch_data: Optional[Dict[str, Any]],
) -> None:
    """Apply `chosen` lookup or deterministic candidate to `fkey` and update state."""
    if state.active_overlay in _LOOP_MODAL_TYPES:
        if fkey == "condition" and state.condition_compose_step == 0 and chosen == CONDITION_COMPOSE_PREFIX:
            state.condition_compose_step = 1
            state.condition_compose_lhs = ""
            state.condition_compose_op = ""
            refresh_autocomplete(state, arch_data, auto_open=True)
            state.cursor_blink_epoch = time.monotonic()
            return
        if fkey == "condition" and state.condition_compose_step == 1:
            state.condition_compose_lhs = chosen
            state.condition_compose_step = 2
            refresh_autocomplete(state, arch_data, auto_open=True)
            state.cursor_blink_epoch = time.monotonic()
            return
        if fkey == "condition" and state.condition_compose_step == 2:
            state.condition_compose_op = chosen
            state.condition_compose_step = 3
            refresh_autocomplete(state, arch_data, auto_open=True)
            state.cursor_blink_epoch = time.monotonic()
            return
        if fkey == "condition" and state.condition_compose_step == 3 and arch_data is not None:
            ok, err, formatted = build_structured_condition(
                state.condition_compose_lhs,
                state.condition_compose_op,
                chosen,
                arch_data,
                collection=state.modal_fields.get("collection", ""),
                iterator_var=state.modal_fields.get("iterator_var", ""),
                loop_type=state.modal_fields.get("loop_type", "for_each"),
            )
            if ok:
                state.modal_fields["condition"] = formatted
                state.modal_cursors["condition"] = len(split_graphemes(formatted))
                state.modal_selection_anchors["condition"] = None
                state.modal_error = ""
            else:
                state.modal_error = err
            reset_condition_compose(state)
            state.autocomplete_open = False
            state.autocomplete_idx = -1
            state.popup_scroll_offset = 0
            refresh_autocomplete(state, arch_data, auto_open=False)
            state.cursor_blink_epoch = time.monotonic()
            return

        val = "" if chosen == "(none)" else chosen
        state.modal_fields[fkey] = val
        state.modal_cursors[fkey] = len(split_graphemes(val))
        state.modal_selection_anchors[fkey] = None
        if arch_data is not None and fkey in ("collection", "iterator_var"):
            adjusted = adjust_loop_fields_on_change(state.modal_fields, fkey, arch_data)
            state.modal_fields.update(adjusted)
            for dep_k in ("iterator_type", "iterator_var", "condition"):
                state.modal_cursors[dep_k] = len(split_graphemes(state.modal_fields.get(dep_k, "")))
                state.modal_selection_anchors[dep_k] = None
        reset_condition_compose(state)
        state.autocomplete_open = False
        state.autocomplete_idx = -1
        state.popup_scroll_offset = 0
        refresh_autocomplete(state, arch_data, auto_open=False)
        state.cursor_blink_epoch = time.monotonic()
        return

    new_text, new_pos = apply_lookup_selection(
        fkey, state.modal_fields.get(fkey, ""), get_cursor(state, fkey), chosen
    )
    state.modal_fields[fkey] = new_text
    state.modal_cursors[fkey] = new_pos
    state.modal_selection_anchors[fkey] = None
    state.autocomplete_open = False
    state.autocomplete_idx = -1
    state.popup_scroll_offset = 0
    refresh_autocomplete(state, arch_data, auto_open=False)
    refresh_param_validation(state, arch_data)
    state.cursor_blink_epoch = time.monotonic()


def _seed_add_loop_fields(
    arch_data: Dict[str, Any], sel_node: Optional[Dict[str, Any]]
) -> Dict[str, str]:
    """Deterministically seed `+ Loop` fields strictly from `arch_data`."""
    pairs = collect_available_file_pairs(arch_data)
    sel_pair = str(sel_node.get("file_pair") or "").strip() if sel_node else ""
    if sel_pair and sel_pair in pairs:
        default_pair = sel_pair
    elif "arena" in pairs:
        default_pair = "arena"
    else:
        default_pair = pairs[0] if pairs else ""

    colls = [
        c
        for c in collect_loop_collections(arch_data, file_pair=default_pair, loop_type="for_each")
        if c
    ]
    default_coll = "enemies" if "enemies" in colls else (colls[0] if colls else "")
    itypes = collect_loop_iterator_types(
        arch_data, collection=default_coll, loop_type="for_each"
    )
    default_itype = itypes[0] if itypes else "const auto &"
    ivars = collect_loop_iterator_vars(
        arch_data, collection=default_coll, loop_type="for_each"
    )
    default_ivar = "z" if "z" in ivars else (ivars[0] if ivars else "")
    return {
        "file_pair": default_pair,
        "loop_type": "for_each",
        "name": "new_loop",
        "collection": default_coll,
        "iterator_type": default_itype,
        "iterator_var": default_ivar,
        "condition": "",
        "description": "",
    }


def _seed_edit_loop_fields(
    arch_data: Dict[str, Any], sel_node: Dict[str, Any]
) -> Dict[str, str]:
    """Pre-fill `Edit Loop` fields from an existing `loop` node and `loop_info`."""
    linfo = sel_node.get("loop_info") if isinstance(sel_node.get("loop_info"), dict) else {}
    raw_lt = str(linfo.get("loop_type") or "for_each").strip().lower() or "for_each"
    if raw_lt == "range_for":
        raw_lt = "for_each"
    elif raw_lt == "agent":
        raw_lt = "auto"
    coll = str(linfo.get("collection") or "").strip()
    itype = str(linfo.get("iterator_type") or "").strip()
    if not itype:
        itypes = collect_loop_iterator_types(arch_data, collection=coll, loop_type=raw_lt)
        itype = itypes[0] if itypes else "const auto &"
    return {
        "file_pair": str(sel_node.get("file_pair") or ""),
        "loop_type": raw_lt,
        "name": str(sel_node.get("name") or ""),
        "collection": coll,
        "iterator_type": itype,
        "iterator_var": str(linfo.get("iterator_var") or ""),
        "condition": str(linfo.get("condition") or ""),
        "description": str(sel_node.get("description") or ""),
    }


def open_overlay_state(
    state: OverlayState,
    kind: Optional[str],
    arch_data: Dict[str, Any],
    selected_node_id: Optional[str] = None,
    selected_stage_id: Optional[str] = None,
) -> None:
    """Open `kind` mutually exclusively, routing edit modals and seeding fields."""
    if state.active_overlay == kind and kind in ("fonts", "colors"):
        state.active_overlay = None
        return

    nodes = arch_data.get("nodes", []) if isinstance(arch_data, dict) else []
    sel_node = (
        next((n for n in nodes if isinstance(n, dict) and n.get("id") == selected_node_id), None)
        if selected_node_id
        else None
    )

    if kind == "edit_node" and sel_node is not None and sel_node.get("kind") == "loop":
        kind = "edit_loop"
    elif kind == "edit_loop" and (sel_node is None or sel_node.get("kind") != "loop"):
        state.active_overlay = None
        state.modal_fields = {}
        state.modal_field_order = []
        state.modal_cursors = {}
        state.modal_error = ""
        state.param_validation_error = ""
        state.autocomplete_open = False
        state.autocomplete_idx = -1
        state.autocomplete_suggestions = []
        state.autocomplete_field = ""
        reset_modal_interaction_state(state, clear_selections=True)
        state.warning_msg = "Edit Loop only edits existing loop nodes"
        state.warning_deadline = time.monotonic() + 4.5
        return

    state.active_overlay = kind
    state.modal_error = ""
    state.modal_active_idx = 0
    state.cursor_blink_epoch = time.monotonic()
    state.desc_scroll_line = 0
    state.autocomplete_open = False
    state.autocomplete_idx = -1
    state.autocomplete_suggestions = []
    state.autocomplete_field = ""
    state.param_validation_error = ""
    reset_modal_interaction_state(state, clear_selections=True)

    if kind == "add_node":
        default_pair = sel_node.get("file_pair", "entities") if sel_node else "entities"
        state.modal_fields = {
            "file_pair": default_pair,
            "kind": "function",
            "name": "new_symbol",
            "parent": "",
            "return_type": "void",
            "parameters": "",
            "description": "",
        }
        state.modal_field_order = list(NODE_MODAL_FIELD_ORDER)
    elif kind == "add_loop":
        state.modal_fields = _seed_add_loop_fields(arch_data, sel_node)
        state.modal_field_order = list(LOOP_MODAL_FIELD_ORDER)
    elif kind == "edit_node":
        nkind = str(sel_node.get("kind") or "function") if sel_node else "function"
        if sel_node and nkind in ("global", "container"):
            members = sel_node.get("members") or []
            first_m = members[0] if members and isinstance(members[0], dict) else {}
            ret_val = str(first_m.get("type") or "")
        else:
            ret_val = str(sel_node.get("return_type") or "") if sel_node else ""
        params_val = ", ".join(
            f"{p.get('type', '')} {p.get('name', '')}".strip()
            for p in (sel_node.get("parameters") or [] if sel_node else [])
            if isinstance(p, dict)
        )
        state.modal_fields = {
            "file_pair": str(sel_node.get("file_pair") or "") if sel_node else "",
            "kind": nkind,
            "name": str(sel_node.get("name") or "") if sel_node else "",
            "parent": str(sel_node.get("parent") or "") if sel_node else "",
            "return_type": ret_val,
            "parameters": params_val,
            "description": str(sel_node.get("description") or "") if sel_node else "",
        }
        state.modal_field_order = list(NODE_MODAL_FIELD_ORDER)
    elif kind == "edit_loop":
        assert sel_node is not None
        state.modal_fields = _seed_edit_loop_fields(arch_data, sel_node)
        state.modal_field_order = list(LOOP_MODAL_FIELD_ORDER)
    elif kind == "rename_stage":
        stages = arch_data.get("stages", []) if isinstance(arch_data, dict) else []
        cur_st = next((s for s in stages if isinstance(s, dict) and s.get("id") == selected_stage_id), None)
        state.modal_fields = {"name": str(cur_st.get("name", "")) if cur_st else ""}
        state.modal_field_order = ["name"]
    else:
        state.modal_fields = {}
        state.modal_field_order = []

    if is_text_modal_open(kind):
        state.modal_cursors = {
            k: len(split_graphemes(state.modal_fields.get(k, "")))
            for k in state.modal_field_order
        }
        state.modal_selection_anchors = {k: None for k in state.modal_field_order}
        if kind in (*_NODE_MODAL_TYPES, *_LOOP_MODAL_TYPES):
            refresh_autocomplete(state, arch_data, auto_open=False)
            state.autocomplete_open = False
            state.autocomplete_idx = -1
            state.popup_scroll_offset = 0
            refresh_param_validation(state, arch_data)
    else:
        state.modal_cursors = {}
        state.modal_selection_anchors = {}
