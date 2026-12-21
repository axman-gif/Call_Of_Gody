"""20-step undo/redo snapshot manager for `nodes_system`."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

MAX_UNDO_STEPS = 20

__all__ = ["MAX_UNDO_STEPS", "UndoRedoManager"]


@dataclass
class UndoRedoManager:
    """Manages bounded undo/redo snapshots of graph data and selection state."""

    max_steps: int = MAX_UNDO_STEPS
    undo_stack: List[Dict[str, Any]] = field(default_factory=list)
    redo_stack: List[Dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.max_steps = max(0, int(self.max_steps))

    def capture_snapshot(
        self,
        arch_data: Dict[str, Any],
        selected_node_id: Optional[str] = None,
        selected_edge_id: Optional[str] = None,
        selected_stage_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Deep-copy graph data, color codes, and selection (excluding viewport prefs)."""
        ui_state = arch_data.get("ui_state")
        if not isinstance(ui_state, dict):
            ui_state = {}
        color_codes = ui_state.get("color_codes", {})
        if not isinstance(color_codes, dict):
            color_codes = {}
        return {
            "nodes": copy.deepcopy(arch_data.get("nodes", [])),
            "connections": copy.deepcopy(arch_data.get("connections", [])),
            "stages": copy.deepcopy(arch_data.get("stages", [])),
            "file_pairs": copy.deepcopy(arch_data.get("file_pairs", {})),
            "color_codes": copy.deepcopy(color_codes),
            "selected_node_id": selected_node_id,
            "selected_edge_id": selected_edge_id,
            "selected_stage_id": selected_stage_id,
        }

    def push_snapshot(self, snapshot: Dict[str, Any]) -> None:
        """Push a pre-captured snapshot onto `undo_stack`, clearing `redo_stack`."""
        self.undo_stack.append(snapshot)
        self.redo_stack.clear()
        while len(self.undo_stack) > self.max_steps:
            self.undo_stack.pop(0)

    def record_before_edit(
        self,
        arch_data: Dict[str, Any],
        selected_node_id: Optional[str] = None,
        selected_edge_id: Optional[str] = None,
        selected_stage_id: Optional[str] = None,
    ) -> None:
        """Capture `arch_data` and selection state before an edit and push to undo."""
        self.push_snapshot(
            self.capture_snapshot(
                arch_data,
                selected_node_id=selected_node_id,
                selected_edge_id=selected_edge_id,
                selected_stage_id=selected_stage_id,
            )
        )

    def _restore_snapshot(
        self, arch_data: Dict[str, Any], snapshot: Dict[str, Any]
    ) -> Tuple[Optional[str], Optional[str], Optional[str]]:
        """Restore graph collections and `color_codes` in-place from `snapshot`."""
        for key in ("nodes", "connections", "stages"):
            restored_list = copy.deepcopy(snapshot.get(key, []))
            existing_list = arch_data.get(key)
            if isinstance(existing_list, list):
                existing_list[:] = restored_list
            else:
                arch_data[key] = restored_list

        restored_pairs = copy.deepcopy(snapshot.get("file_pairs", {}))
        existing_pairs = arch_data.get("file_pairs")
        if isinstance(existing_pairs, dict):
            existing_pairs.clear()
            existing_pairs.update(restored_pairs)
        else:
            arch_data["file_pairs"] = restored_pairs

        ui_state = arch_data.get("ui_state")
        if not isinstance(ui_state, dict):
            ui_state = {}
            arch_data["ui_state"] = ui_state

        restored_colors = copy.deepcopy(snapshot.get("color_codes", {}))
        existing_colors = ui_state.get("color_codes")
        if isinstance(existing_colors, dict):
            existing_colors.clear()
            existing_colors.update(restored_colors)
        else:
            ui_state["color_codes"] = restored_colors

        sel_node = snapshot.get("selected_node_id")
        sel_edge = snapshot.get("selected_edge_id")
        sel_stage = snapshot.get("selected_stage_id")
        ui_state["selected_node_id"] = sel_node
        return (sel_node, sel_edge, sel_stage)

    def undo(
        self,
        arch_data: Dict[str, Any],
        selected_node_id: Optional[str] = None,
        selected_edge_id: Optional[str] = None,
        selected_stage_id: Optional[str] = None,
    ) -> Optional[Tuple[Optional[str], Optional[str], Optional[str]]]:
        """Revert to the most recent undo snapshot and push current state to redo."""
        if not self.undo_stack:
            return None
        current = self.capture_snapshot(
            arch_data,
            selected_node_id=selected_node_id,
            selected_edge_id=selected_edge_id,
            selected_stage_id=selected_stage_id,
        )
        self.redo_stack.append(current)
        while len(self.redo_stack) > self.max_steps:
            self.redo_stack.pop(0)
        target = self.undo_stack.pop()
        return self._restore_snapshot(arch_data, target)

    def redo(
        self,
        arch_data: Dict[str, Any],
        selected_node_id: Optional[str] = None,
        selected_edge_id: Optional[str] = None,
        selected_stage_id: Optional[str] = None,
    ) -> Optional[Tuple[Optional[str], Optional[str], Optional[str]]]:
        """Re-apply the most recent redo snapshot and push current state to undo."""
        if not self.redo_stack:
            return None
        current = self.capture_snapshot(
            arch_data,
            selected_node_id=selected_node_id,
            selected_edge_id=selected_edge_id,
            selected_stage_id=selected_stage_id,
        )
        self.undo_stack.append(current)
        while len(self.undo_stack) > self.max_steps:
            self.undo_stack.pop(0)
        target = self.redo_stack.pop()
        return self._restore_snapshot(arch_data, target)

    def can_undo(self) -> bool:
        """Return True if at least one undo step is available."""
        return bool(self.undo_stack)

    def can_redo(self) -> bool:
        """Return True if at least one redo step is available."""
        return bool(self.redo_stack)

    def clear(self) -> None:
        """Clear both undo and redo stacks."""
        self.undo_stack.clear()
        self.redo_stack.clear()
