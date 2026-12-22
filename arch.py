#!/usr/bin/env python3
"""Call_Of_Gody Architecture Map GUI & Headless CLI (`arch.py`).

Thin facade over `nodes_system/` providing the interactive ComfyUI-style
node-graph editor (via `from pyray import *`) and headless read-only CLI
(`--command`/`--commands`/`--comand`, `--diff`) backed by `arch_map.json`.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
from pathlib import Path
from typing import Any, List, Optional, Tuple

from pyray import *
from nodes_system import *
from nodes_system import (
    __all__ as _NODES_SYSTEM_ALL,
    font_manager as _font_manager,
    gui_app as _gui_app,
    gui_canvas as _gui_canvas,
    gui_overlays as _gui_overlays,
    gui_text_edit as _gui_text_edit,
)

_GUI_SUBMODULES = (
    _gui_app,
    _gui_canvas,
    _gui_overlays,
    _gui_text_edit,
    _font_manager,
)

__all__ = list(_NODES_SYSTEM_ALL) + ["build_arg_parser", "main"]


def run_gui(json_path: Path = DEFAULT_MAP_PATH) -> None:
    """Launch the interactive GUI, propagating any `arch` namespace overrides."""
    arch_ns = globals()
    saved: List[Tuple[Any, str, Any]] = []
    try:
        for mod in _GUI_SUBMODULES:
            for name, orig in list(mod.__dict__.items()):
                if name.startswith("__") or name in ("annotations", "run_gui"):
                    continue
                if name in arch_ns and arch_ns[name] is not orig:
                    saved.append((mod, name, orig))
                    setattr(mod, name, arch_ns[name])
        _gui_app.run_gui(json_path)
    finally:
        for mod, name, orig in reversed(saved):
            setattr(mod, name, orig)


def build_arg_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser for `--command` and `--diff` modes."""
    parser = argparse.ArgumentParser(
        description="Call_Of_Gody Architecture Map GUI and Headless CLI"
    )
    parser.add_argument(
        "--command",
        "--commands",
        "--comand",
        dest="command",
        nargs="+",
        help="Read-only query command (e.g. Bullet::collision, pair entities, add Bullet, diff)",
    )
    parser.add_argument(
        "--diff",
        action="store_true",
        help="Compare live include/ and src/ C++ code against arch_map.json (read-only)",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    """Dispatch `arch.py` CLI queries, diff checks, or the interactive GUI."""
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.diff:
        return run_diff_cli(DEFAULT_MAP_PATH, ROOT_DIR)

    if args.command:
        cmd_str = " ".join(args.command).strip()
        return run_command_cli(cmd_str, DEFAULT_MAP_PATH, ROOT_DIR)

    run_gui(DEFAULT_MAP_PATH)
    return 0


if __name__ == "__main__":
    sys.exit(main())
