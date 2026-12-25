"""Shared constants, atomic JSON persistence, and color helpers for `nodes_system`."""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional

from pyray import Color

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_MAP_PATH = ROOT_DIR / "arch_map.json"

TOOLBAR_HEIGHT = 72.0
MIN_ZOOM = 0.15
MAX_ZOOM = 3.0
FIT_MAX_ZOOM = 2.0
PORT_RADIUS = 6.0
PORT_HIT_RADIUS = 11.0
HEADER_HEIGHT = 28.0
STAGE_TITLE_HEIGHT = 30.0
PORT_ROW_HEIGHT = 20.0
NODE_PAD_X = 12.0
MIN_ASCII_GLYPH_COVERAGE = 95
DESC_MAX_LINES = 4
CARD_MIN_PORT_GAP = 24.0
CARD_DEFAULT_WIDTH = 260.0
CARD_MIN_DESC_WIDTH = 320.0
DEFAULT_CHAR_WIDTH_RATIO = 0.62

VALID_PAIR_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
VALID_IDENT_RE = re.compile(r"^~?[A-Za-z_][A-Za-z0-9_]*$")

FILE_PAIR_PALETTE = [
    "#6C757D",
    "#2A9D8F",
    "#E76F51",
    "#E9C46A",
    "#457B9D",
    "#8E5EA2",
    "#E63946",
    "#06D6A0",
    "#118AB2",
    "#F77F00",
    "#9B5DE5",
    "#00BBF9",
]

LOOP_PORT_NAMES = {
    "loop_in",
    "collection",
    "condition",
    "item_out",
    "index_out",
    "body",
    "loop_out",
}


def load_arch_map(json_path: Path = DEFAULT_MAP_PATH) -> Dict[str, Any]:
    """Load `arch_map.json` as a UTF-8 JSON dictionary."""
    with open(json_path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_arch_map_atomic(
    data: Dict[str, Any], json_path: Path = DEFAULT_MAP_PATH
) -> None:
    """Atomically write `arch_map.json` in UTF-8 with indent=2 + trailing newline."""
    json_path = Path(json_path)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Optional[str] = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(json_path.parent),
            prefix=f".{json_path.stem}_",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp_path = tmp.name
            json.dump(data, tmp, indent=2, ensure_ascii=False)
            tmp.write("\n")
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp_path, str(json_path))
        tmp_path = None
    finally:
        if tmp_path is not None and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def hex_to_color(hex_str: str, alpha: int = 255) -> Color:
    """Convert a #RRGGBB or #RRGGBBAA hex string into a raylib `Color`."""
    s = (hex_str or "#8892A0").strip().lstrip("#")
    if len(s) == 6:
        r = int(s[0:2], 16)
        g = int(s[2:4], 16)
        b = int(s[4:6], 16)
        return Color(r, g, b, alpha)
    if len(s) == 8:
        r = int(s[0:2], 16)
        g = int(s[2:4], 16)
        b = int(s[4:6], 16)
        a = int(s[6:8], 16)
        return Color(r, g, b, min(alpha, a))
    return Color(136, 146, 160, alpha)


def type_to_color(
    data_type: str, color_codes: Dict[str, Any], alpha: int = 255
) -> Color:
    """Map a C++ or graph data type string to a raylib `Color` via `color_codes`."""
    types_map = color_codes.get("types", {})
    dt = (data_type or "").strip()
    if dt in types_map:
        return hex_to_color(types_map[dt], alpha)
    if dt.startswith("Ref<"):
        return hex_to_color(types_map.get("Ref<T>", "#B5179E"), alpha)
    if (
        dt.startswith("std::vector")
        or dt.startswith("std::unordered_map")
        or dt.startswith("std::map")
        or dt.startswith("std::bitset")
        or "[" in dt
        or dt == "container"
    ):
        return hex_to_color(types_map.get("container", "#FFB703"), alpha)
    if "Action" in dt:
        return hex_to_color(types_map.get("enum", "#FB8500"), alpha)
    stripped = re.sub(r"\bconst\b", "", dt).replace("&", "").replace("*", "").strip()
    if stripped in types_map:
        return hex_to_color(types_map[stripped], alpha)
    return Color(165, 178, 200, alpha)


__all__ = [
    "ROOT_DIR",
    "DEFAULT_MAP_PATH",
    "TOOLBAR_HEIGHT",
    "MIN_ZOOM",
    "MAX_ZOOM",
    "FIT_MAX_ZOOM",
    "PORT_RADIUS",
    "PORT_HIT_RADIUS",
    "HEADER_HEIGHT",
    "STAGE_TITLE_HEIGHT",
    "PORT_ROW_HEIGHT",
    "NODE_PAD_X",
    "MIN_ASCII_GLYPH_COVERAGE",
    "DESC_MAX_LINES",
    "CARD_MIN_PORT_GAP",
    "CARD_DEFAULT_WIDTH",
    "CARD_MIN_DESC_WIDTH",
    "DEFAULT_CHAR_WIDTH_RATIO",
    "VALID_PAIR_RE",
    "VALID_IDENT_RE",
    "FILE_PAIR_PALETTE",
    "LOOP_PORT_NAMES",
    "load_arch_map",
    "save_arch_map_atomic",
    "hex_to_color",
    "type_to_color",
]
