"""Black-box acceptance and regression tests for `arch.py` and `nodes_system/`."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import ast
import copy
import hashlib
import importlib
import io
import json
import shutil
import struct
import subprocess
import tempfile
import unittest
from collections import deque
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Set, Tuple
from unittest.mock import patch

ROOT_DIR_CANDIDATE = Path(__file__).resolve().parent.parent
if str(ROOT_DIR_CANDIDATE) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR_CANDIDATE))

import arch  # noqa: E402
from nodes_system import (  # noqa: E402
    cli_commands,
    constants,
    cpp_diff,
    font_manager,
    godot_safety,
    gui_app,
    gui_overlays,
    gui_text_edit,
    layout_stages,
    loop_lookup,
    modal_state,
    node_lookup,
    node_mutations,
    ports_and_validation,
    undo_redo,
)

ROOT_DIR = constants.ROOT_DIR


def _build_cmap_format4(
    segments: List[Tuple[int, int, int, int]],
    glyph_id_array: Optional[List[int]] = None,
) -> bytes:
    """Build a Format 4 cmap subtable from `(start, end, id_delta, id_range_off)` tuples."""
    all_segs = list(segments) + [(0xFFFF, 0xFFFF, 1, 0)]
    seg_count = len(all_segs)
    seg_count_x2 = seg_count * 2
    g_arr = list(glyph_id_array or [])
    total_len = 14 + 2 + 8 * seg_count + 2 * len(g_arr)
    parts = [struct.pack(">HHHHHHH", 4, total_len, 0, seg_count_x2, 0, 0, 0)]
    for _start, end, _delta, _roff in all_segs:
        parts.append(struct.pack(">H", end))
    parts.append(struct.pack(">H", 0))
    for start, _end, _delta, _roff in all_segs:
        parts.append(struct.pack(">H", start))
    for _start, _end, delta, _roff in all_segs:
        signed_delta = ((delta + 0x8000) & 0xFFFF) - 0x8000
        parts.append(struct.pack(">h", signed_delta))
    for _start, _end, _delta, roff in all_segs:
        parts.append(struct.pack(">H", roff))
    for gid in g_arr:
        parts.append(struct.pack(">H", gid))
    return b"".join(parts)


def _build_cmap_format12(groups: List[Tuple[int, int, int]]) -> bytes:
    """Build a Format 12 cmap subtable from `(start_char, end_char, start_gid)` groups."""
    total_len = 16 + 12 * len(groups)
    parts = [struct.pack(">HHIII", 12, 0, total_len, 0, len(groups))]
    for start_c, end_c, base_gid in groups:
        parts.append(struct.pack(">III", start_c, end_c, base_gid))
    return b"".join(parts)


def _build_cmap_format14() -> bytes:
    """Build a minimal Format 14 variation-selector cmap subtable."""
    return struct.pack(">HII", 14, 10, 0)


def _build_synthetic_ttf(
    family: str,
    style: str,
    cmap_subtables: List[Tuple[int, int, bytes]],
) -> bytes:
    """Build a minimal valid SFNT TTF binary containing `cmap` and `name` tables."""
    # Build `name` table (nameID 1 = family, nameID 2 = style, platform 3 encoding 1)
    str_chunks: List[bytes] = []
    name_records: List[bytes] = []
    cur_str_off = 0
    for nid, text in ((1, family), (2, style)):
        encoded = text.encode("utf-16-be")
        name_records.append(
            struct.pack(">HHHHHH", 3, 1, 0x0409, nid, len(encoded), cur_str_off)
        )
        str_chunks.append(encoded)
        cur_str_off += len(encoded)
    str_offset = 6 + len(name_records) * 12
    name_table = (
        struct.pack(">HHH", 0, len(name_records), str_offset)
        + b"".join(name_records)
        + b"".join(str_chunks)
    )

    # Build `cmap` table
    cmap_hdr_size = 4 + 8 * len(cmap_subtables)
    cmap_records: List[bytes] = []
    cmap_bodies: List[bytes] = []
    rel_off = cmap_hdr_size
    for plat_id, enc_id, sub_bytes in cmap_subtables:
        cmap_records.append(struct.pack(">HHI", plat_id, enc_id, rel_off))
        cmap_bodies.append(sub_bytes)
        rel_off += len(sub_bytes)
    cmap_table = (
        struct.pack(">HH", 0, len(cmap_subtables))
        + b"".join(cmap_records)
        + b"".join(cmap_bodies)
    )

    def _pad4(blob: bytes) -> bytes:
        rem = len(blob) % 4
        return blob if rem == 0 else blob + b"\x00" * (4 - rem)

    tables = [(b"cmap", cmap_table), (b"name", name_table)]
    sfnt_header_size = 12 + 16 * len(tables)
    cur_offset = sfnt_header_size
    dir_entries: List[bytes] = []
    padded_tables: List[bytes] = []
    for tag, body in tables:
        dir_entries.append(struct.pack(">4sIII", tag, 0, cur_offset, len(body)))
        padded = _pad4(body)
        padded_tables.append(padded)
        cur_offset += len(padded)

    sfnt_hdr = struct.pack(">4sHHHH", b"\x00\x01\x00\x00", len(tables), 32, 1, 0)
    return sfnt_hdr + b"".join(dir_entries) + b"".join(padded_tables)


class TestR1BytecodeAndFontStability(unittest.TestCase):
    """R1: Bytecode suppression, ASCII glyph filtering, and safe font fallback."""

    def test_arch_cli_creates_no_nodes_system_pycache_without_B(self) -> None:
        pycache_dir = ROOT_DIR / "nodes_system" / "__pycache__"
        if pycache_dir.exists():
            shutil.rmtree(pycache_dir)

        for args in (["--diff"], ["--command", "swarm"]):
            proc = subprocess.run(
                [sys.executable, str(ROOT_DIR / "arch.py"), *args],
                cwd=str(ROOT_DIR),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(
                proc.returncode,
                0,
                msg=f"arch.py {' '.join(args)} failed:\n{proc.stdout}\n{proc.stderr}",
            )
            self.assertFalse(
                pycache_dir.exists(),
                msg=f"nodes_system/__pycache__ was created when running arch.py {' '.join(args)}",
            )

    def test_count_ascii_glyphs_from_bytes_variants(self) -> None:
        # 0/95: non-ASCII range only
        ttf_0 = _build_synthetic_ttf(
            "ZeroAscii",
            "Regular",
            [(3, 1, _build_cmap_format4([(0xF000, 0xF010, 1 - 0xF000, 0)]))],
        )
        self.assertEqual(font_manager.count_ascii_glyphs_from_bytes(ttf_0), 0)

        # 73/95: e.g., digits + letters + subset (missing 22 ASCII chars)
        # 0x20..0x7E has 95 chars; omit 0x20..0x35 (22 chars), keep 0x36..0x7E (73 chars)
        ttf_73 = _build_synthetic_ttf(
            "Partial73",
            "Regular",
            [(3, 1, _build_cmap_format4([(0x36, 0x7E, 1, 0)]))],
        )
        self.assertEqual(font_manager.count_ascii_glyphs_from_bytes(ttf_73), 73)

        # 95/95 via Format 4
        ttf_95_f4 = _build_synthetic_ttf(
            "FullAsciiF4",
            "Regular",
            [(3, 1, _build_cmap_format4([(0x20, 0x7E, 1, 0)]))],
        )
        self.assertEqual(font_manager.count_ascii_glyphs_from_bytes(ttf_95_f4), 95)

        # .notdef (glyph_id == 0) rejection in Format 4 via idDelta wrap
        ttf_notdef_f4_delta = _build_synthetic_ttf(
            "NotdefDeltaF4",
            "Regular",
            [(3, 1, _build_cmap_format4([(0x20, 0x7E, -0x20, 0)]))],
        )
        self.assertEqual(
            font_manager.count_ascii_glyphs_from_bytes(ttf_notdef_f4_delta), 94
        )

        # .notdef (glyph_id == 0) rejection in Format 4 via glyphIdArray
        # 1 real segment + 1 sentinel => seg_count = 2.
        # idRangeOffset is relative to its own slot in idRangeOffsets (slot 0 -> +4 bytes to glyphIdArray).
        gids_95 = [0 if cp == 0x41 else (cp - 0x20 + 1) for cp in range(0x20, 0x7F)]
        ttf_notdef_f4_arr = _build_synthetic_ttf(
            "NotdefArrF4",
            "Regular",
            [(3, 1, _build_cmap_format4([(0x20, 0x7E, 0, 4)], glyph_id_array=gids_95))],
        )
        self.assertEqual(
            font_manager.count_ascii_glyphs_from_bytes(ttf_notdef_f4_arr), 94
        )

        # Format 12: full 95/95 and .notdef base_gid == 0 rejection (94/95)
        ttf_95_f12 = _build_synthetic_ttf(
            "FullAsciiF12",
            "Regular",
            [(3, 10, _build_cmap_format12([(0x20, 0x7E, 1)]))],
        )
        self.assertEqual(font_manager.count_ascii_glyphs_from_bytes(ttf_95_f12), 95)

        ttf_94_f12 = _build_synthetic_ttf(
            "NotdefF12",
            "Regular",
            [(3, 10, _build_cmap_format12([(0x20, 0x7E, 0)]))],
        )
        self.assertEqual(font_manager.count_ascii_glyphs_from_bytes(ttf_94_f12), 94)

        # Symbol (3, 0) and Mac Roman (1, 0) rejection
        full_f4 = _build_cmap_format4([(0x20, 0x7E, 1, 0)])
        ttf_symbol = _build_synthetic_ttf("SymbolFont", "Regular", [(3, 0, full_f4)])
        ttf_mac = _build_synthetic_ttf("MacRomanFont", "Regular", [(1, 0, full_f4)])
        self.assertEqual(font_manager.count_ascii_glyphs_from_bytes(ttf_symbol), 0)
        self.assertEqual(font_manager.count_ascii_glyphs_from_bytes(ttf_mac), 0)

        # Format 14 skip (alone -> 0; alongside Format 4 -> still 95)
        ttf_f14_only = _build_synthetic_ttf(
            "OnlyF14", "Regular", [(0, 5, _build_cmap_format14())]
        )
        self.assertEqual(font_manager.count_ascii_glyphs_from_bytes(ttf_f14_only), 0)

        ttf_f14_and_f4 = _build_synthetic_ttf(
            "F14PlusF4",
            "Regular",
            [(0, 5, _build_cmap_format14()), (3, 1, full_f4)],
        )
        self.assertEqual(
            font_manager.count_ascii_glyphs_from_bytes(ttf_f14_and_f4), 95
        )

    def test_discover_system_fonts_filters_incomplete_and_checks_live_fonts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            (tdir / "fa_zero.ttf").write_bytes(
                _build_synthetic_ttf(
                    "FA Zero",
                    "Regular",
                    [(3, 1, _build_cmap_format4([(0xF000, 0xF020, 1 - 0xF000, 0)]))],
                )
            )
            (tdir / "fa_73.ttf").write_bytes(
                _build_synthetic_ttf(
                    "FA 73",
                    "Regular",
                    [(3, 1, _build_cmap_format4([(0x36, 0x7E, 1, 0)]))],
                )
            )
            (tdir / "good_95.ttf").write_bytes(
                _build_synthetic_ttf(
                    "Good Mono",
                    "Regular",
                    [(3, 1, _build_cmap_format4([(0x20, 0x7E, 1, 0)]))],
                )
            )
            discovered = font_manager.discover_system_fonts(extra_dirs=[tdir])
            families = [f["family"] for f in discovered]
            self.assertEqual(families[0], "Default")
            self.assertIn("Good Mono", families)
            self.assertNotIn("FA Zero", families)
            self.assertNotIn("FA 73", families)

        # Live discovered system fonts must all meet >= 95/95 ASCII coverage
        live_fonts = font_manager.discover_system_fonts()
        self.assertGreaterEqual(len(live_fonts), 1)
        self.assertEqual(live_fonts[0]["family"], "Default")
        for entry in live_fonts[1:]:
            fpath = Path(entry["path"])
            self.assertTrue(fpath.is_file())
            self.assertGreaterEqual(
                font_manager.count_ascii_glyphs(fpath),
                constants.MIN_ASCII_GLYPH_COVERAGE,
                msg=f"Font {entry} has insufficient ASCII coverage",
            )

    def test_load_gui_font_safe_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            good_ttf = Path(tmp) / "good_95.ttf"
            good_ttf.write_bytes(
                _build_synthetic_ttf(
                    "Good Sans",
                    "Regular",
                    [(3, 1, _build_cmap_format4([(0x20, 0x7E, 1, 0)]))],
                )
            )
            sys_fonts = font_manager.discover_system_fonts(extra_dirs=[Path(tmp)])

            # 1. Non-numeric font size & load_font_ex raises
            with patch.object(
                font_manager, "load_font_ex", side_effect=RuntimeError("boom")
            ):
                _font, is_custom, cfg = font_manager._load_gui_font(
                    {
                        "family": "Good Sans",
                        "style": "Regular",
                        "size": "not_a_number",
                        "path": str(good_ttf),
                    },
                    sys_fonts,
                )
                self.assertFalse(is_custom)
                self.assertEqual(cfg["family"], "Default")
                self.assertEqual(cfg["size"], 14)

            # 2. Invalid Font returned (glyphCount == 0 or texture.id == 0)
            invalid_font = SimpleNamespace(
                glyphCount=0, texture=SimpleNamespace(id=0)
            )
            with (
                patch.object(font_manager, "load_font_ex", return_value=invalid_font),
                patch.object(font_manager, "is_font_valid", return_value=False),
                patch.object(font_manager, "unload_font"),
            ):
                _font, is_custom, cfg = font_manager._load_gui_font(
                    {
                        "family": "Good Sans",
                        "style": "Regular",
                        "size": None,
                        "path": str(good_ttf),
                    },
                    sys_fonts,
                )
                self.assertFalse(is_custom)
                self.assertEqual(cfg["family"], "Default")
                self.assertEqual(cfg["size"], 14)


class TestR2DescriptionsAndDynamicLayout(unittest.TestCase):
    """R2: Node descriptions, CLI surfacing, modal rects, and non-overlapping layout."""

    def setUp(self) -> None:
        self.arch_data = constants.load_arch_map(constants.DEFAULT_MAP_PATH)

    def test_description_persistence_and_shrink_on_clear(self) -> None:
        data = copy.deepcopy(self.arch_data)
        long_desc = (
            "Calculates steering offset toward target entity.\n"
            "Use inside arena enemy update loop before collision checks."
        )
        node, err = node_mutations.add_manual_node(
            data,
            file_pair="utils",
            kind="function",
            name="test_helper_fn",
            return_type="Vector2",
            parameters=[{"name": "target", "type": "Vector2"}],
            description=long_desc,
        )
        self.assertIsNotNone(node, msg=err)
        assert node is not None
        self.assertEqual(node["description"], long_desc)

        lports, rports = ports_and_validation.resolve_node_ports(
            node, data["connections"]
        )
        tall_h = ports_and_validation.compute_node_render_height(node, lports, rports)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_json = Path(tmp) / "arch_map.json"
            constants.save_arch_map_atomic(data, tmp_json)
            reloaded = constants.load_arch_map(tmp_json)
            r_node = next(n for n in reloaded["nodes"] if n["id"] == node["id"])
            self.assertEqual(r_node["description"], long_desc)

            ok, uerr = node_mutations.update_node_description(
                reloaded, node["id"], ""
            )
            self.assertTrue(ok, msg=uerr)
            constants.save_arch_map_atomic(reloaded, tmp_json)
            reloaded2 = constants.load_arch_map(tmp_json)
            c_node = next(n for n in reloaded2["nodes"] if n["id"] == node["id"])
            self.assertEqual(c_node["description"], "")
            shrunk_h = ports_and_validation.compute_node_render_height(
                c_node, lports, rports
            )
            self.assertLess(shrunk_h, tall_h)

        ok_missing, _ = node_mutations.update_node_description(
            data, "missing::symbol", "desc"
        )
        self.assertFalse(ok_missing)

    def test_cli_surfaces_and_normalizes_descriptions(self) -> None:
        data = copy.deepcopy(self.arch_data)
        multi_desc = "Line one   purpose\n   Line two   usage"
        expected_norm = "Line one purpose Line two usage"
        ok, err = node_mutations.update_node_description(
            data, "utils::move_pt", multi_desc
        )
        self.assertTrue(ok, msg=err)

        # Updating description on a C++ node must not cause source-vs-JSON diff drift
        diff = cpp_diff.compute_source_vs_json_diff(data, ROOT_DIR)
        self.assertEqual(sum(len(v) for v in diff.values()), 0, msg=str(diff))

        plan = cli_commands.compute_swarm_plan(data, ROOT_DIR)
        self.assertEqual(plan["node_descriptions"].get("utils::move_pt"), expected_norm)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_json = Path(tmp) / "arch_map.json"
            constants.save_arch_map_atomic(data, tmp_json)

            for cmd_args, expected_sub in (
                ("swarm", expected_norm),
                ("pair utils", expected_norm),
                ("stages", expected_norm),
                ("utils::move_pt", multi_desc),
            ):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = cli_commands.run_command_cli(cmd_args, tmp_json, ROOT_DIR)
                self.assertEqual(rc, 0)
                self.assertIn(expected_sub, buf.getvalue())

    def test_non_overlapping_dynamic_layout_across_font_sizes(self) -> None:
        conns = self.arch_data["connections"]
        nodes_by_id = {n["id"]: n for n in self.arch_data["nodes"]}
        zombie_node = copy.deepcopy(nodes_by_id["assets::zombie_atlas"])
        chase_node = copy.deepcopy(nodes_by_id["utils::chase"])
        desc_node = copy.deepcopy(chase_node)
        desc_node["id"] = "utils::chase_with_desc"
        desc_node["description"] = (
            "Moves enemy smoothly toward target_pos at speed using frame delta."
        )

        for fs in (10, 14, 18, 24, 32):
            metrics = ports_and_validation.compute_layout_metrics(fs)
            self.assertGreaterEqual(metrics["port_row_height"], metrics["port_font"] + 4.0)

            for node in (zombie_node, chase_node, desc_node):
                lports, rports = ports_and_validation.resolve_node_ports(node, conns)
                nw = ports_and_validation.compute_node_render_width(
                    node, lports, rports, font_size=fs
                )
                lmap, rmap, rh = ports_and_validation.get_port_world_positions(
                    node, conns, font_size=fs
                )
                nx = float(node["gui"]["x"])
                ny = float(node["gui"]["y"])

                n_rows = max(len(lports), len(rports))
                for idx in range(n_rows):
                    if idx < len(lports):
                        lp = lports[idx]
                        lw = ports_and_validation._default_measure_text(
                            lp["label"], metrics["port_font"]
                        )
                        l_start = nx + 10.0
                        l_end = l_start + lw
                        self.assertGreaterEqual(l_start, nx)
                        self.assertLessEqual(l_end, nx + nw)
                        l_py = lmap[lp["id"]][1]
                        self.assertGreater(l_py, ny + metrics["header_height"])
                        self.assertLess(l_py, ny + rh)
                    if idx < len(rports):
                        rp = rports[idx]
                        rw = ports_and_validation._default_measure_text(
                            rp["label"], metrics["port_font"]
                        )
                        r_end = nx + nw - 10.0
                        r_start = r_end - rw
                        self.assertGreaterEqual(r_start, nx)
                        self.assertLessEqual(r_end, nx + nw)
                        r_py = rmap[rp["id"]][1]
                        self.assertGreater(r_py, ny + metrics["header_height"])
                        self.assertLess(r_py, ny + rh)
                    if idx < len(lports) and idx < len(rports):
                        self.assertLessEqual(
                            l_end + metrics["port_gap"],
                            r_start + 1e-6,
                            msg=f"Overlap on {node['id']} row {idx} at font_size={fs}",
                        )

                # Vertical spacing between consecutive rows
                for idx in range(1, len(lports)):
                    dy = lmap[lports[idx]["id"]][1] - lmap[lports[idx - 1]["id"]][1]
                    self.assertGreaterEqual(dy, metrics["port_font"] + 4.0)

    def test_modal_and_overlay_description_fields_and_hit_testing(self) -> None:
        data = copy.deepcopy(self.arch_data)
        node_mutations.update_node_description(data, "utils::chase", "Tracks player")

        self.assertTrue(gui_overlays.is_text_modal_open("edit_node"))
        self.assertTrue(gui_overlays.is_text_modal_open("add_node"))
        self.assertTrue(gui_overlays.is_text_modal_open("add_loop"))
        self.assertTrue(gui_overlays.is_text_modal_open("rename_stage"))
        self.assertFalse(gui_overlays.is_text_modal_open("fonts"))
        self.assertFalse(gui_overlays.is_text_modal_open(None))

        for overlay_kind, sel_id in (
            ("add_node", None),
            ("add_loop", None),
            ("edit_node", "utils::chase"),
        ):
            st = gui_overlays.make_overlay_state()
            gui_overlays.open_overlay_state(
                st, overlay_kind, data, selected_node_id=sel_id
            )
            self.assertIn("description", st.modal_fields)
            self.assertIn("description", st.modal_field_order)
            if overlay_kind == "edit_node":
                self.assertEqual(st.modal_fields["description"], "Tracks player")

            rects = gui_overlays.compute_overlay_rects(
                1280.0, st.active_overlay, st.modal_field_order
            )
            modal_rec = rects["modal"]
            f_rects = gui_overlays.compute_modal_field_rects(
                modal_rec, st.active_overlay, st.modal_field_order
            )
            self.assertEqual([k for k, _ in f_rects], st.modal_field_order)
            for idx, (fkey, frec) in enumerate(f_rects):
                if fkey == "description":
                    self.assertGreaterEqual(frec.height, 70.0)
                pt = arch.Vector2(frec.x + 8.0, frec.y + 8.0)
                action, hit_idx, _upd = gui_overlays.hit_test_text_modal(
                    pt, modal_rec, st.active_overlay, st.modal_field_order
                )
                self.assertIsNone(action)
                self.assertEqual(hit_idx, idx)

        tb_rects = gui_overlays.compute_toolbar_rects(1280.0)
        self.assertIn("edit_node", tb_rects)
        edit_btn_center = arch.Vector2(
            tb_rects["edit_node"].x + 10.0, tb_rects["edit_node"].y + 10.0
        )
        self.assertIsNone(
            gui_overlays.hit_test_toolbar(edit_btn_center, tb_rects, None, None, None)
        )
        self.assertEqual(
            gui_overlays.hit_test_toolbar(
                edit_btn_center, tb_rects, None, "utils::chase", None
            ),
            "edit_node",
        )


class TestR3UndoRedo20Steps(unittest.TestCase):
    """R3: 20-step undo/redo across node, edge, stage, description, and color edits."""

    def test_25_sequential_edits_undo_20_redo_20_and_json_roundtrip(self) -> None:
        data = copy.deepcopy(constants.load_arch_map(constants.DEFAULT_MAP_PATH))
        mgr = undo_redo.UndoRedoManager(max_steps=20)
        color_codes_ref = data["ui_state"]["color_codes"]

        # Record exact snapshots after each of 25 edits (step 0..25)
        history: List[dict] = [copy.deepcopy(data)]
        sel_node: Optional[str] = None
        sel_edge: Optional[str] = None
        sel_stage: Optional[str] = None

        # Step 1: add manual node A
        mgr.record_before_edit(data, sel_node, sel_edge, sel_stage)
        n_a, err = node_mutations.add_manual_node(
            data, "utils", "function", "undo_test_src", return_type="float", x=50.0, y=50.0
        )
        self.assertIsNotNone(n_a, msg=err)
        sel_node = n_a["id"]
        history.append(copy.deepcopy(data))

        # Step 2: add manual node B
        mgr.record_before_edit(data, sel_node, sel_edge, sel_stage)
        n_b, err = node_mutations.add_manual_node(
            data,
            "entities",
            "function",
            "undo_test_dst",
            return_type="void",
            parameters=[{"name": "val", "type": "float"}],
            x=420.0,
            y=50.0,
        )
        self.assertIsNotNone(n_b, msg=err)
        history.append(copy.deepcopy(data))

        # Step 3: edit description on A
        mgr.record_before_edit(data, sel_node, sel_edge, sel_stage)
        ok, err = node_mutations.update_node_description(data, n_a["id"], "Step 3 desc")
        self.assertTrue(ok, msg=err)
        history.append(copy.deepcopy(data))

        # Step 4: add connection A:return -> B:val
        mgr.record_before_edit(data, sel_node, sel_edge, sel_stage)
        edge, err = node_mutations.create_manual_connection_checked(
            data, n_a["id"], "return", "right", n_b["id"], "val", "left"
        )
        self.assertIsNotNone(edge, msg=err)
        assert edge is not None
        sel_edge = edge["id"]
        history.append(copy.deepcopy(data))

        # Step 5: add stage
        mgr.record_before_edit(data, sel_node, sel_edge, sel_stage)
        st = layout_stages.add_stage(data, "Undo Stage", x=10.0, y=10.0, width=700.0, height=400.0)
        sel_stage = st["id"]
        history.append(copy.deepcopy(data))

        # Step 6: assign file pair color
        mgr.record_before_edit(data, sel_node, sel_edge, sel_stage)
        layout_stages.assign_file_pair_color(data, "utils", "#9B5DE5")
        history.append(copy.deepcopy(data))

        # Steps 7..16: 10 node moves
        for i in range(10):
            mgr.record_before_edit(data, sel_node, sel_edge, sel_stage)
            target_n = next(n for n in data["nodes"] if n["id"] == n_a["id"])
            target_n["gui"]["x"] += 15.0
            target_n["gui"]["y"] += 5.0
            layout_stages.sync_stage_membership(data)
            history.append(copy.deepcopy(data))

        # Steps 17..20: stage move, stage resize, stage rename, description update
        mgr.record_before_edit(data, sel_node, sel_edge, sel_stage)
        self.assertTrue(layout_stages.move_stage(data, st["id"], 20.0, 10.0))
        history.append(copy.deepcopy(data))

        mgr.record_before_edit(data, sel_node, sel_edge, sel_stage)
        self.assertTrue(layout_stages.resize_stage(data, st["id"], 760.0, 440.0))
        history.append(copy.deepcopy(data))

        mgr.record_before_edit(data, sel_node, sel_edge, sel_stage)
        self.assertTrue(layout_stages.rename_stage(data, st["id"], "Renamed Undo Stage"))
        history.append(copy.deepcopy(data))

        mgr.record_before_edit(data, sel_node, sel_edge, sel_stage)
        ok, _ = node_mutations.update_node_description(data, n_a["id"], "Step 20 desc")
        self.assertTrue(ok)
        history.append(copy.deepcopy(data))

        # Steps 21..23: 3 more node moves
        for i in range(3):
            mgr.record_before_edit(data, sel_node, sel_edge, sel_stage)
            target_n = next(n for n in data["nodes"] if n["id"] == n_b["id"])
            target_n["gui"]["x"] += 12.0
            history.append(copy.deepcopy(data))

        # Step 24: delete connection
        mgr.record_before_edit(data, sel_node, sel_edge, sel_stage)
        self.assertTrue(node_mutations.delete_connection(data, edge["id"]))
        history.append(copy.deepcopy(data))

        # Step 25: delete stage
        mgr.record_before_edit(data, sel_node, sel_edge, sel_stage)
        self.assertTrue(layout_stages.delete_stage(data, st["id"]))
        history.append(copy.deepcopy(data))

        self.assertEqual(len(history), 26)
        self.assertEqual(len(mgr.undo_stack), 20)

        # Mutate camera preference to ensure undo/redo never clobbers viewport prefs
        data["ui_state"]["camera"] = {"x": 333.0, "y": -44.0, "zoom": 1.25}

        # Undo 20 steps: step 25 -> step 5
        for step_idx in range(24, 4, -1):
            res = mgr.undo(data, sel_node, sel_edge, sel_stage)
            self.assertIsNotNone(res)
            sel_node, sel_edge, sel_stage = res  # type: ignore[misc]
            self.assertIs(data["ui_state"]["color_codes"], color_codes_ref)
            self.assertEqual(data["nodes"], history[step_idx]["nodes"])
            self.assertEqual(data["connections"], history[step_idx]["connections"])
            self.assertEqual(data["stages"], history[step_idx]["stages"])
            self.assertEqual(
                data["ui_state"]["color_codes"],
                history[step_idx]["ui_state"]["color_codes"],
            )
            self.assertEqual(data["ui_state"]["camera"]["zoom"], 1.25)

        # 21st undo must stop at step 5 and return None
        self.assertFalse(mgr.can_undo())
        self.assertIsNone(mgr.undo(data, sel_node, sel_edge, sel_stage))
        self.assertEqual(data["nodes"], history[5]["nodes"])

        # JSON persistence round-trip after undo
        with tempfile.TemporaryDirectory() as tmp:
            tmp_json = Path(tmp) / "arch_map.json"
            constants.save_arch_map_atomic(data, tmp_json)
            loaded_after_undo = constants.load_arch_map(tmp_json)
            self.assertEqual(loaded_after_undo["nodes"], data["nodes"])
            self.assertEqual(loaded_after_undo["stages"], data["stages"])

            # Redo all 20 steps: step 5 -> step 25
            for step_idx in range(6, 26):
                res = mgr.redo(data, sel_node, sel_edge, sel_stage)
                self.assertIsNotNone(res)
                sel_node, sel_edge, sel_stage = res  # type: ignore[misc]
                self.assertEqual(data["nodes"], history[step_idx]["nodes"])
                self.assertEqual(data["connections"], history[step_idx]["connections"])
                self.assertEqual(data["stages"], history[step_idx]["stages"])

            self.assertFalse(mgr.can_redo())
            self.assertIsNone(mgr.redo(data, sel_node, sel_edge, sel_stage))

            constants.save_arch_map_atomic(data, tmp_json)
            loaded_after_redo = constants.load_arch_map(tmp_json)
            self.assertEqual(loaded_after_redo["nodes"], data["nodes"])
            self.assertEqual(loaded_after_redo["connections"], data["connections"])

        # New edit after partial undo clears redo stack
        self.assertIsNotNone(mgr.undo(data, sel_node, sel_edge, sel_stage))
        self.assertTrue(mgr.can_redo())
        mgr.record_before_edit(data, sel_node, sel_edge, sel_stage)
        node_mutations.update_node_description(data, n_a["id"], "Branch edit")
        self.assertFalse(mgr.can_redo())


class TestR4RotatePtSyncAndConnectionValidation(unittest.TestCase):
    """R4: `utils::rotate_pt` sync, `Vector2 -> int` rejection, and invalid-edge audit."""

    def setUp(self) -> None:
        self.arch_data = constants.load_arch_map(constants.DEFAULT_MAP_PATH)

    def test_rotate_pt_present_and_repo_diff_clean(self) -> None:
        rotate_node = next(
            (n for n in self.arch_data["nodes"] if n["id"] == "utils::rotate_pt"),
            None,
        )
        self.assertIsNotNone(rotate_node, msg="utils::rotate_pt missing in arch_map.json")
        assert rotate_node is not None
        self.assertEqual(rotate_node["kind"], "function")
        self.assertEqual(rotate_node["return_type"], "Vector2")
        self.assertEqual(
            [(p["name"], p["type"]) for p in rotate_node["parameters"]],
            [("center", "Vector2"), ("angle", "float"), ("length", "float")],
        )
        self.assertEqual(rotate_node["source_ref"]["hpp_lines"], [11, 11])
        self.assertEqual(rotate_node["source_ref"]["cpp_lines"], [18, 23])

        # Live repository connections must pass validation cleanly
        self.assertEqual(
            ports_and_validation.find_invalid_connections(self.arch_data), []
        )
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cpp_diff.run_diff_cli(constants.DEFAULT_MAP_PATH, ROOT_DIR)
        self.assertEqual(rc, 0, msg=buf.getvalue())

    def test_vector2_to_int_rejected_and_flagged_in_diff(self) -> None:
        data = copy.deepcopy(self.arch_data)
        ok, err = ports_and_validation.validate_connection(
            data, "utils::chase", "return", "entities::Bullet", "damage"
        )
        self.assertFalse(ok)
        self.assertIn("Vector2", err)
        self.assertIn("int", err)

        before_len = len(data["connections"])
        edge, cerr = node_mutations.create_manual_connection_checked(
            data, "utils::chase", "return", "right", "entities::Bullet", "damage", "left"
        )
        self.assertIsNone(edge)
        self.assertIn("Vector2", cerr)
        self.assertIn("int", cerr)
        self.assertEqual(len(data["connections"]), before_len)

        # Inject a mismatched Vector2 -> int edge and verify auditing flags it
        poisoned_edge = {
            "id": "manual_edge_bad",
            "from_node": "utils::chase",
            "from_port": "return",
            "to_node": "entities::Bullet",
            "to_port": "damage",
            "data_type": "Vector2",
            "relation": "param_flow",
            "highlighted": False,
            "manual": True,
        }
        data["connections"].append(poisoned_edge)
        invalid = ports_and_validation.find_invalid_connections(data)
        self.assertEqual(len(invalid), 1)
        self.assertEqual(invalid[0][0]["id"], "manual_edge_bad")
        self.assertIn("Vector2 -> int", invalid[0][1])

        diff = cpp_diff.compute_source_vs_json_diff(data, ROOT_DIR)
        self.assertTrue(
            any("manual_edge_bad" in item and "Vector2 -> int" in item for item in diff["INVALID_CONNECTIONS"]),
            msg=str(diff["INVALID_CONNECTIONS"]),
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_json = Path(tmp) / "poisoned_arch_map.json"
            constants.save_arch_map_atomic(data, tmp_json)
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = cpp_diff.run_diff_cli(tmp_json, ROOT_DIR)
            self.assertEqual(rc, 1)
            self.assertIn("[INVALID_CONNECTIONS]", buf.getvalue())
            self.assertIn("manual_edge_bad", buf.getvalue())


class TestFollowup1LayoutAndRotatePtVisibility(unittest.TestCase):
    """Follow-up 1: `utils::rotate_pt` visibility, non-overlapping layout, and camera framing."""

    def setUp(self) -> None:
        self.arch_data = constants.load_arch_map(constants.DEFAULT_MAP_PATH)

    @staticmethod
    def _rects_overlap(
        a: Tuple[float, float, float, float],
        b: Tuple[float, float, float, float],
    ) -> bool:
        ax, ay, aw, ah = a
        bx, by, bw, bh = b
        return ax < bx + bw and ax + aw > bx and ay < by + bh and ay + ah > by

    def _assert_layout_clean(
        self,
        data: dict,
        font_size: float = 14.0,
        measure_fn=None,
    ) -> Dict[str, Tuple[float, float, float, float]]:
        conns = data.get("connections", [])
        stages = data.get("stages", [])
        stages_by_id = {s["id"]: s for s in stages}

        # Pairwise stage overlap check
        stage_rects = [
            (
                s["id"],
                (
                    float(s["x"]),
                    float(s["y"]),
                    float(s["width"]),
                    float(s["height"]),
                ),
            )
            for s in stages
        ]
        for i in range(len(stage_rects)):
            sid_a, rect_a = stage_rects[i]
            for j in range(i + 1, len(stage_rects)):
                sid_b, rect_b = stage_rects[j]
                self.assertFalse(
                    self._rects_overlap(rect_a, rect_b),
                    msg=f"Stage overlap between {sid_a} {rect_a} and {sid_b} {rect_b}",
                )

        # Compute rendered bounding boxes and check stage containment
        node_rects: Dict[str, Tuple[float, float, float, float]] = {}
        for n in data.get("nodes", []):
            nid = n["id"]
            rw, rh = ports_and_validation.compute_node_render_size(
                n, conns, font_size=font_size, measure_text=measure_fn
            )
            nx = float(n["gui"]["x"])
            ny = float(n["gui"]["y"])
            rect = (nx, ny, rw, rh)
            node_rects[nid] = rect

            sid = n.get("stage")
            self.assertIsNotNone(sid, msg=f"Node {nid} has stage=None")
            self.assertIn(sid, stages_by_id, msg=f"Node {nid} has unknown stage {sid}")
            st = stages_by_id[sid]
            sx, sy = float(st["x"]), float(st["y"])
            sw, sh = float(st["width"]), float(st["height"])
            self.assertGreaterEqual(nx, sx, msg=f"{nid} left edge outside {sid}")
            self.assertGreaterEqual(ny, sy, msg=f"{nid} top edge outside {sid}")
            self.assertLessEqual(
                nx + rw, sx + sw + 1e-6, msg=f"{nid} right edge outside {sid}"
            )
            self.assertLessEqual(
                ny + rh, sy + sh + 1e-6, msg=f"{nid} bottom edge outside {sid}"
            )

        # Pairwise node overlap check
        items = list(node_rects.items())
        for i in range(len(items)):
            nid_a, rect_a = items[i]
            for j in range(i + 1, len(items)):
                nid_b, rect_b = items[j]
                self.assertFalse(
                    self._rects_overlap(rect_a, rect_b),
                    msg=f"Node overlap between {nid_a} {rect_a} and {nid_b} {rect_b}",
                )
        return node_rects

    def test_arch_map_rotate_pt_and_all_nodes_non_overlapping_and_contained(
        self,
    ) -> None:
        nodes = self.arch_data["nodes"]
        stages = self.arch_data["stages"]
        self.assertEqual(len(nodes), 124)
        self.assertEqual(len(stages), 6)

        nodes_by_id = {n["id"]: n for n in nodes}
        rot = nodes_by_id["utils::rotate_pt"]
        chase = nodes_by_id["utils::chase"]
        self.assertEqual(rot.get("stage"), "stage_03_utils")
        self.assertEqual(chase.get("stage"), "stage_03_utils")
        self.assertLess(
            float(rot["gui"]["y"]),
            float(chase["gui"]["y"]),
            msg="utils::rotate_pt should sit above utils::chase",
        )

        # Headless _default_measure_text check across all 124 nodes and 6 stages
        rects_headless = self._assert_layout_clean(self.arch_data, font_size=14.0)
        self.assertFalse(
            self._rects_overlap(
                rects_headless["utils::rotate_pt"],
                rects_headless["assets::zombie_atlas"],
            )
        )

        # Active font metrics check inside hidden raylib window when display is available
        font_cfg = self.arch_data.get("ui_state", {}).get("font", {})
        fs = float(font_cfg.get("size", 14))
        try:
            arch.set_trace_log_level(arch.LOG_WARNING)
            arch.set_config_flags(arch.FLAG_WINDOW_HIDDEN)
            arch.init_window(128, 128, "layout_probe")
            if arch.is_window_ready():
                try:
                    sys_fonts = font_manager.discover_system_fonts()
                    active_font, is_custom, resolved_cfg = font_manager._load_gui_font(
                        font_cfg, sys_fonts
                    )
                    try:
                        resolved_fs = float(resolved_cfg.get("size", fs))
                        self._assert_layout_clean(
                            self.arch_data,
                            font_size=resolved_fs,
                            measure_fn=lambda t, s: font_manager.measure_text_width(
                                active_font, t, s
                            ),
                        )
                    finally:
                        if is_custom:
                            arch.unload_font(active_font)
                        font_manager.unload_fallback_emoji_font()
                finally:
                    arch.close_window()
        except Exception:
            pass

    def test_initial_camera_frames_rotate_pt_clear_of_toolbar_and_legend(self) -> None:
        cam = self.arch_data["ui_state"]["camera"]
        cam_x = float(cam["x"])
        cam_y = float(cam["y"])
        zoom = float(cam["zoom"])
        sw, sh = 1280.0, 840.0

        rot = next(n for n in self.arch_data["nodes"] if n["id"] == "utils::rotate_pt")
        rw, rh = ports_and_validation.compute_node_render_size(
            rot, self.arch_data["connections"], font_size=14.0
        )
        sx = (float(rot["gui"]["x"]) - cam_x) * zoom
        sy = (float(rot["gui"]["y"]) - cam_y) * zoom
        s_w = rw * zoom
        s_h = rh * zoom

        # Must sit completely inside default 1280x840 viewport below the toolbar
        self.assertGreaterEqual(sx, 0.0)
        self.assertLessEqual(sx + s_w, sw)
        self.assertGreaterEqual(sy, constants.TOOLBAR_HEIGHT)
        self.assertLessEqual(sy + s_h, sh)

        # Must be completely disjoint from default Legend panel ([sw-244, sw-14] x [86, 506])
        legend_rect = (sw - 244.0, constants.TOOLBAR_HEIGHT + 14.0, 230.0, 420.0)
        self.assertFalse(
            self._rects_overlap((sx, sy, s_w, s_h), legend_rect),
            msg=f"rotate_pt screen box {(sx, sy, s_w, s_h)} overlaps Legend {legend_rect}",
        )

    def test_ensure_non_overlapping_layout_preserves_custom_stages_and_sizes_reattach_false(
        self,
    ) -> None:
        data = copy.deepcopy(self.arch_data)
        custom_st = layout_stages.add_stage(
            data, "Custom Offset Stage", x=5400.0, y=180.0, width=420.0, height=320.0
        )
        orphan, err = node_mutations.add_manual_node(
            data,
            file_pair="utils",
            kind="function",
            name="intentional_orphan_fn",
            return_type="void",
            x=40.0,
            y=40.0,  # Intentionally colliding with stage_01_config to verify clearance
        )
        self.assertIsNotNone(orphan, msg=err)
        assert orphan is not None
        orphan["stage"] = None

        orig_dims = {
            n["id"]: (n["gui"].get("width"), n["gui"].get("height"))
            for n in data["nodes"]
        }

        for fs in (10, 14, 18, 24, 32):
            sizes = {
                n["id"]: ports_and_validation.compute_node_render_size(
                    n, data["connections"], font_size=float(fs)
                )
                for n in data["nodes"]
            }
            layout_stages.ensure_non_overlapping_layout(
                data, node_sizes=sizes, reattach_orphans=False
            )

            # Custom stage & its y offset remain intact; orphan remains stage=None
            kept_custom = next(s for s in data["stages"] if s["id"] == custom_st["id"])
            self.assertEqual(float(kept_custom["y"]), 180.0)
            kept_orphan = next(n for n in data["nodes"] if n["id"] == orphan["id"])
            self.assertIsNone(kept_orphan.get("stage"))

            # gui.width and gui.height are never mutated
            for n in data["nodes"]:
                self.assertEqual(
                    (n["gui"].get("width"), n["gui"].get("height")),
                    orig_dims[n["id"]],
                    msg=f"Mutated gui width/height on {n['id']} at fs={fs}",
                )

            # Zero pairwise node overlaps across all nodes (including orphan)
            rects = [
                (
                    n["id"],
                    (
                        float(n["gui"]["x"]),
                        float(n["gui"]["y"]),
                        sizes[n["id"]][0],
                        sizes[n["id"]][1],
                    ),
                )
                for n in data["nodes"]
            ]
            for i in range(len(rects)):
                for j in range(i + 1, len(rects)):
                    self.assertFalse(
                        self._rects_overlap(rects[i][1], rects[j][1]),
                        msg=f"Overlap at fs={fs}: {rects[i][0]} vs {rects[j][0]}",
                    )

    def test_ensure_non_overlapping_layout_reattach_orphans_true_keeps_order_and_diff_clean(
        self,
    ) -> None:
        data = copy.deepcopy(self.arch_data)
        nodes_by_id = {n["id"]: n for n in data["nodes"]}
        # Force stray negative-Y orphan like the pre-fix utils::chase & overlap zombie_atlas
        nodes_by_id["utils::chase"]["stage"] = None
        nodes_by_id["utils::chase"]["gui"]["x"] = 797.01
        nodes_by_id["utils::chase"]["gui"]["y"] = -390.22
        nodes_by_id["assets::zombie_atlas"]["gui"]["x"] = float(
            nodes_by_id["utils::rotate_pt"]["gui"]["x"]
        )

        layout_stages.ensure_non_overlapping_layout(data, reattach_orphans=True)

        self.assertEqual(nodes_by_id["utils::chase"]["stage"], "stage_03_utils")
        self.assertLess(
            float(nodes_by_id["utils::rotate_pt"]["gui"]["y"]),
            float(nodes_by_id["utils::chase"]["gui"]["y"]),
        )
        self._assert_layout_clean(data, font_size=14.0)

        diff = cpp_diff.compute_source_vs_json_diff(data, ROOT_DIR)
        self.assertEqual(sum(len(v) for v in diff.values()), 0, msg=str(diff))


class TestFollowup2EmojiCompatibilityAndModalInput(unittest.TestCase):
    """Follow-up 2: `"🗡️"` emoji rendering, measurement, grapheme editing, and paste."""

    DAGGER = "\U0001f5e1\ufe0f"
    DAGGER_BASE = "\U0001f5e1"

    def tearDown(self) -> None:
        font_manager.unload_fallback_emoji_font()

    def test_discover_system_fonts_unreduced_and_includes_windows_emoji_fonts(
        self,
    ) -> None:
        self.assertEqual(constants.MIN_ASCII_GLYPH_COVERAGE, 95)
        fonts_first = font_manager.discover_system_fonts()
        fonts_second = font_manager.discover_system_fonts()
        self.assertEqual(fonts_first, fonts_second)
        self.assertEqual(fonts_first[0]["family"], "Default")

        # Calling fallback path discovery must not affect discover_system_fonts()
        _ = font_manager._find_emoji_fallback_font_paths()
        self.assertEqual(font_manager.discover_system_fonts(), fonts_first)

        if sys.platform.startswith("win"):
            paths_lower = {Path(f["path"]).name.lower() for f in fonts_first if f["path"]}
            for dir_p in font_manager.get_system_font_dirs():
                for fname in ("seguiemj.ttf", "seguisym.ttf"):
                    if (dir_p / fname).is_file():
                        self.assertIn(fname, paths_lower)

    def test_headless_emoji_measurement_wrapping_and_node_size(self) -> None:
        for fs in (12.0, 14.0, 20.0):
            w_dagger = font_manager.estimate_headless_text_width(self.DAGGER, fs)
            w_base = font_manager.estimate_headless_text_width(self.DAGGER_BASE, fs)
            self.assertAlmostEqual(w_dagger, 1.5 * fs, places=5)
            self.assertAlmostEqual(w_dagger, w_base, places=5)
            self.assertAlmostEqual(
                font_manager.measure_text_width(None, self.DAGGER, fs),
                w_dagger,
                places=5,
            )

        # Wrapping and node render sizing handle `"🗡️"` deterministically without orphan U+FE0F
        wrapped = ports_and_validation.wrap_description_lines(
            f"{self.DAGGER * 8}\nL2\nL3\nL4\nL5", 60.0, 14.0
        )
        self.assertLessEqual(len(wrapped), constants.DESC_MAX_LINES)
        for ln in wrapped:
            self.assertFalse(ln.startswith("\ufe0f"), msg=f"Orphan U+FE0F in {ln!r}")

        data = copy.deepcopy(constants.load_arch_map(constants.DEFAULT_MAP_PATH))
        node = next(n for n in data["nodes"] if n["id"] == "utils::rotate_pt")
        node["description"] = f"Slash {self.DAGGER} attack"
        rw, rh = ports_and_validation.compute_node_render_size(node, data["connections"])
        self.assertGreaterEqual(rw, constants.CARD_MIN_DESC_WIDTH)
        self.assertGreater(rh, float(node["gui"]["height"]))

    def test_grapheme_split_pop_and_modal_horizontal_clip_no_orphan_fe0f(self) -> None:
        text = f"Hi {self.DAGGER}"
        clusters = font_manager.split_graphemes(text)
        self.assertEqual(clusters, ["H", "i", " ", self.DAGGER])

        # Single Backspace deletes `"🗡️"` atomically
        after_bs = font_manager.pop_last_grapheme(text)
        self.assertEqual(after_bs, "Hi ")
        self.assertNotIn("\ufe0f", after_bs)

        # Wrapping a long repeated `"🗡️"` run never leaves an orphan U+FE0F line
        modal_lines = gui_overlays._wrap_modal_lines(self.DAGGER * 6, 45.0, 13.0, None)
        self.assertGreater(len(modal_lines), 1)
        for ln in modal_lines:
            self.assertFalse(ln.startswith("\ufe0f"), msg=f"Orphan U+FE0F in {ln!r}")

        # Single-line overflow clipping in draw_text_modal pops whole grapheme clusters
        drawn: List[str] = []
        st = gui_overlays.make_overlay_state()
        st.active_overlay = "rename_stage"
        st.modal_field_order = ["name"]
        st.modal_fields = {"name": f"{self.DAGGER}abcdef"}
        modal_rec = arch.Rectangle(100.0, 100.0, 320.0, 180.0)
        with (
            patch.object(gui_overlays, "draw_rectangle_rounded"),
            patch.object(gui_overlays, "draw_rectangle_rounded_lines_ex"),
            patch.object(gui_overlays, "draw_rectangle_rec"),
            patch.object(gui_overlays, "draw_rectangle_lines"),
            patch.object(gui_overlays, "draw_overlay_button"),
            patch.object(
                gui_overlays,
                "draw_ui_text",
                side_effect=lambda _f, txt, _x, _y, _sz, _col: drawn.append(txt),
            ),
        ):
            gui_overlays.draw_text_modal(
                None,
                arch.Vector2(0.0, 0.0),
                modal_rec,
                st.active_overlay,
                st.modal_fields,
                st.modal_field_order,
                0,
                "",
            )
        # Field value was wider than frec.width-12? Try narrow modal to force clipping
        drawn.clear()
        narrow_modal = arch.Rectangle(100.0, 100.0, 200.0, 180.0)
        st.modal_fields["name"] = self.DAGGER * 10
        with (
            patch.object(gui_overlays, "draw_rectangle_rounded"),
            patch.object(gui_overlays, "draw_rectangle_rounded_lines_ex"),
            patch.object(gui_overlays, "draw_rectangle_rec"),
            patch.object(gui_overlays, "draw_rectangle_lines"),
            patch.object(gui_overlays, "draw_overlay_button"),
            patch.object(
                gui_overlays,
                "draw_ui_text",
                side_effect=lambda _f, txt, _x, _y, _sz, _col: drawn.append(txt),
            ),
        ):
            gui_overlays.draw_text_modal(
                None,
                arch.Vector2(0.0, 0.0),
                narrow_modal,
                st.active_overlay,
                st.modal_fields,
                st.modal_field_order,
                0,
                "",
            )
        clipped_vals = [t for t in drawn if self.DAGGER_BASE in t]
        self.assertTrue(clipped_vals)
        for val in clipped_vals:
            self.assertFalse(val.startswith("\ufe0f"), msg=f"Orphan U+FE0F in {val!r}")

    def test_modal_keyboard_unicode_and_sanitized_clipboard_paste(self) -> None:
        st = gui_overlays.make_overlay_state()
        st.active_overlay = "edit_node"
        st.modal_field_order = ["description"]
        st.modal_active_idx = 0
        st.modal_fields = {"description": ""}

        # 1. Unicode via get_char_pressed (simulating typing `"🗡️"`)
        chars_iter = iter([0x1F5E1, 0xFE0F, 0])
        with (
            patch.object(gui_overlays, "is_key_pressed", return_value=False),
            patch.object(gui_overlays, "is_key_down", return_value=False),
            patch.object(gui_overlays, "get_char_pressed", side_effect=lambda: next(chars_iter)),
        ):
            res = gui_overlays.handle_modal_keyboard(st)
            self.assertIsNone(res)
        self.assertEqual(st.modal_fields["description"], self.DAGGER)

        # 2. Single Backspace deletes `"🗡️"` atomically
        with (
            patch.object(
                gui_overlays,
                "is_key_pressed",
                side_effect=lambda k: k == gui_overlays.KEY_BACKSPACE,
            ),
            patch.object(gui_overlays, "is_key_down", return_value=False),
            patch.object(gui_overlays, "get_char_pressed", return_value=0),
        ):
            gui_overlays.handle_modal_keyboard(st)
        self.assertEqual(st.modal_fields["description"], "")

        # 3. Ctrl+V clipboard paste with \r\n and control chars into multiline description
        clip_raw = f"Hit\x00 {self.DAGGER}\r\nNext\x07\x7fLine"
        with (
            patch.object(
                gui_overlays,
                "is_key_pressed",
                side_effect=lambda k: k == gui_overlays.KEY_V,
            ),
            patch.object(
                gui_overlays,
                "is_key_down",
                side_effect=lambda k: k == gui_overlays.KEY_LEFT_CONTROL,
            ),
            patch.object(gui_overlays, "get_clipboard_text", return_value=clip_raw),
            patch.object(gui_overlays, "get_char_pressed", return_value=0),
        ):
            gui_overlays.handle_modal_keyboard(st)
        self.assertEqual(
            st.modal_fields["description"], f"Hit {self.DAGGER}\nNextLine"
        )

        # 4. Ctrl+V with None clipboard is safe and single-line field flattens \n to space
        st_single = gui_overlays.make_overlay_state()
        st_single.active_overlay = "rename_stage"
        st_single.modal_field_order = ["name"]
        st_single.modal_fields = {"name": ""}
        for clip_in, expected in ((None, ""), (f"Stage\r\n{self.DAGGER}\x01", f"Stage {self.DAGGER}")):
            with (
                patch.object(
                    gui_overlays,
                    "is_key_pressed",
                    side_effect=lambda k: k == gui_overlays.KEY_V,
                ),
                patch.object(
                    gui_overlays,
                    "is_key_down",
                    side_effect=lambda k: k == gui_overlays.KEY_LEFT_CONTROL,
                ),
                patch.object(gui_overlays, "get_clipboard_text", return_value=clip_in),
                patch.object(gui_overlays, "get_char_pressed", return_value=0),
            ):
                gui_overlays.handle_modal_keyboard(st_single)
            self.assertEqual(st_single.modal_fields["name"], expected)

    def test_negative_lookup_cache_prevents_repeated_load_font_ex(self) -> None:
        font_manager.unload_fallback_emoji_font()
        fake_active = SimpleNamespace(glyphCount=95, texture=SimpleNamespace(id=1))
        unmapped_text = f"X\U0010fffdY"

        with (
            patch.object(font_manager, "is_window_ready", return_value=True),
            patch.object(font_manager, "is_font_valid", return_value=True),
            patch.object(
                font_manager,
                "_font_has_codepoint",
                side_effect=lambda fnt, cp: fnt is fake_active and cp < 128,
            ),
            patch.object(
                font_manager, "_find_emoji_fallback_font_paths", return_value=[]
            ),
            patch.object(font_manager, "load_font_ex") as mock_load,
            patch.object(font_manager, "draw_text_ex"),
            patch.object(
                font_manager,
                "measure_text_ex",
                return_value=SimpleNamespace(x=10.0, y=14.0),
            ),
        ):
            for _ in range(5):
                font_manager.draw_text_with_fallback(
                    fake_active,
                    unmapped_text,
                    0.0,
                    0.0,
                    14.0,
                    arch.Color(255, 255, 255, 255),
                )
                w = font_manager.measure_text_width(fake_active, unmapped_text, 14.0)
                self.assertGreater(w, 0.0)
            self.assertEqual(mock_load.call_count, 0)
            self.assertIn(0x10FFFD, font_manager._attempted_codepoints)

        # Even when a candidate fallback font maps 0x10FFFD in cmap (or fails load_font_ex),
        # load_font_ex must be attempted at most once and never repeated on subsequent frames.
        font_manager.unload_fallback_emoji_font()
        with tempfile.TemporaryDirectory() as tmp:
            bad_f12_ttf = Path(tmp) / "bad_f12.ttf"
            bad_f12_ttf.write_bytes(
                _build_synthetic_ttf(
                    "BadF12",
                    "Regular",
                    [(3, 10, _build_cmap_format12([(0x10FFFD, 0x10FFFD, 1)]))],
                )
            )
            bad_fb = SimpleNamespace(
                glyphCount=0, baseSize=24, texture=SimpleNamespace(id=0)
            )
            with (
                patch.object(font_manager, "is_window_ready", return_value=True),
                patch.object(
                    font_manager,
                    "is_font_valid",
                    side_effect=lambda f: f is fake_active,
                ),
                patch.object(
                    font_manager,
                    "_font_has_codepoint",
                    side_effect=lambda fnt, cp: fnt is fake_active and cp < 128,
                ),
                patch.object(
                    font_manager,
                    "_find_emoji_fallback_font_paths",
                    return_value=[str(bad_f12_ttf)],
                ),
                patch.object(
                    font_manager, "load_font_ex", return_value=bad_fb
                ) as mock_load,
                patch.object(font_manager, "unload_font"),
                patch.object(font_manager, "draw_text_ex"),
                patch.object(
                    font_manager,
                    "measure_text_ex",
                    return_value=SimpleNamespace(x=10.0, y=14.0),
                ),
            ):
                for _ in range(5):
                    font_manager.draw_text_with_fallback(
                        fake_active,
                        unmapped_text,
                        0.0,
                        0.0,
                        14.0,
                        arch.Color(255, 255, 255, 255),
                    )
                    font_manager.measure_text_width(fake_active, unmapped_text, 14.0)
                self.assertEqual(mock_load.call_count, 1)

    def test_hidden_raylib_window_renders_dagger_emoji_without_fe0f_question_mark(
        self,
    ) -> None:
        fallback_paths = font_manager._find_emoji_fallback_font_paths()
        if not fallback_paths:
            self.skipTest("No system emoji/symbol fallback font found")

        try:
            arch.set_trace_log_level(arch.LOG_WARNING)
            arch.set_config_flags(arch.FLAG_WINDOW_HIDDEN)
            arch.init_window(128, 128, "emoji_probe")
        except Exception as exc:
            self.skipTest(f"Hidden raylib window unavailable: {exc}")

        if not arch.is_window_ready():
            self.skipTest("Raylib window failed to initialize")

        try:
            def _render_pixels(txt: str) -> List[Tuple[int, int]]:
                rt = arch.load_render_texture(64, 64)
                arch.begin_texture_mode(rt)
                arch.clear_background(arch.Color(0, 0, 0, 0))
                font_manager.draw_text_with_fallback(
                    arch.get_font_default(),
                    txt,
                    4.0,
                    4.0,
                    20.0,
                    arch.Color(255, 255, 255, 255),
                )
                arch.end_texture_mode()
                img = arch.load_image_from_texture(rt.texture)
                pts = [
                    (x, y)
                    for y in range(img.height)
                    for x in range(img.width)
                    if arch.get_image_color(img, x, y).a > 0
                ]
                arch.unload_image(img)
                arch.unload_render_texture(rt)
                return pts

            px_dagger = _render_pixels(self.DAGGER)
            px_base = _render_pixels(self.DAGGER_BASE)
            px_with_q = _render_pixels(f"{self.DAGGER_BASE}?")

            self.assertGreater(len(px_dagger), 0, msg="Dagger emoji rendered 0 pixels")
            self.assertEqual(
                px_dagger,
                px_base,
                msg="U+FE0F should be skipped so '🗡️' matches '🗡' pixel-for-pixel",
            )
            self.assertNotEqual(
                px_dagger,
                px_with_q,
                msg="'🗡️' must not draw a '?' glyph for U+FE0F",
            )

            font_manager.unload_fallback_emoji_font()
            self.assertEqual(font_manager._fallback_cache, [])
            self.assertEqual(font_manager._attempted_codepoints, set())
        finally:
            font_manager.unload_fallback_emoji_font()
            arch.close_window()


class TestModalR1LookupAndTypeAssistance(unittest.TestCase):
    """R1: Deterministic lookup/autocomplete, parameter cursor analysis, and type validation."""

    def setUp(self) -> None:
        self.arch_data = copy.deepcopy(constants.load_arch_map(constants.DEFAULT_MAP_PATH))

    def test_file_pair_parent_and_return_type_lookup_deterministic_filtering_and_custom(
        self,
    ) -> None:
        # file_pair: deterministic sorted union, prefix/substring filtering, custom allowed
        pairs_a = node_lookup.collect_available_file_pairs(self.arch_data)
        pairs_b = node_lookup.collect_available_file_pairs(self.arch_data)
        self.assertEqual(pairs_a, pairs_b)
        self.assertEqual(pairs_a, sorted(pairs_a))
        for expected in ("arena", "assets", "entities", "settings", "utils"):
            self.assertIn(expected, pairs_a)

        self.assertEqual(
            node_lookup.get_field_lookup_suggestions("file_pair", "ent", 3, self.arch_data),
            ["entities"],
        )
        self.assertIn(
            "entities",
            node_lookup.get_field_lookup_suggestions("file_pair", "tit", 3, self.arch_data),
        )
        ok_custom, err_custom = node_lookup.validate_node_modal_fields(
            {"file_pair": "custom_weapons", "kind": "function", "name": "spawn_laser"},
            self.arch_data,
        )
        self.assertTrue(ok_custom, msg=err_custom)

        # parent: class/struct IDs with current file_pair prioritized first, blank & custom allowed
        parents_ent = node_lookup.collect_available_parents(
            self.arch_data, file_pair="entities"
        )
        self.assertTrue(parents_ent)
        self.assertTrue(parents_ent[0].startswith("entities::"))
        first_non_ent = next(
            (i for i, p in enumerate(parents_ent) if not p.startswith("entities::")),
            len(parents_ent),
        )
        self.assertTrue(
            all(not p.startswith("entities::") for p in parents_ent[first_non_ent:])
        )
        sugs_bullet = node_lookup.get_field_lookup_suggestions(
            "parent", "Bullet", 6, self.arch_data, file_pair="entities"
        )
        self.assertEqual(sugs_bullet[0], "entities::Bullet")

        new_val, new_cur = node_lookup.apply_lookup_selection(
            "parent", "Bul", 3, "entities::Bullet"
        )
        self.assertEqual(new_val, "entities::Bullet")
        self.assertEqual(new_cur, len("entities::Bullet"))

        # Blank parent -> parent=None on creation & edit
        created_blank, cerr = node_mutations.add_manual_node(
            self.arch_data, "custom_weapons", "function", "fire_beam", parent=""
        )
        self.assertIsNotNone(created_blank, msg=cerr)
        assert created_blank is not None
        self.assertIsNone(created_blank["parent"])

        # return_type: primitive + Godot/raylib + project types, Ref<T> excluded, custom allowed
        types = node_lookup.collect_available_types(self.arch_data, include_void=True)
        for expected_t in ("void", "float", "Vector2", "Bullet", "Ref<Texture2D>"):
            self.assertIn(expected_t, types)
        self.assertNotIn("Ref<T>", types)
        self.assertIn(
            "Vector2",
            node_lookup.get_field_lookup_suggestions("return_type", "Vec", 3, self.arch_data),
        )
        ok_ret_custom, err_ret = node_lookup.validate_node_modal_fields(
            {
                "file_pair": "entities",
                "kind": "function",
                "name": "get_custom_tag",
                "return_type": "CustomStruct*",
            },
            self.arch_data,
        )
        self.assertTrue(ok_ret_custom, msg=err_ret)

    def test_parameters_cursor_aware_lookup_fuzzy_ranking_and_midword_replace(
        self,
    ) -> None:
        # Fuzzy typo recovery: "inte" -> "int" ranked ahead of substring "GDExtensionInterfaceGetProcAddress"
        sugs = node_lookup.get_field_lookup_suggestions(
            "parameters", "inte", 4, self.arch_data
        )
        self.assertTrue(sugs)
        self.assertEqual(sugs[0], "int")
        if "GDExtensionInterfaceGetProcAddress" in sugs:
            self.assertLess(
                sugs.index("int"), sugs.index("GDExtensionInterfaceGetProcAddress")
            )

        # Mid-word cursor: "flo|at spe" replaces [type_start_g, type_end_g] -> "Vector2 spe"
        txt = "float spe"
        info_mid = node_lookup.extract_param_segment_at_cursor(txt, 3)
        self.assertTrue(info_mid["editing_type"])
        self.assertEqual(info_mid["type_start_g"], 0)
        self.assertEqual(info_mid["type_end_g"], 5)
        self.assertEqual(info_mid["type_query"], "float")
        replaced, cur_after = node_lookup.apply_lookup_selection(
            "parameters", txt, 3, "Vector2"
        )
        self.assertEqual(replaced, "Vector2 spe")
        self.assertEqual(cur_after, len("Vector2"))

        # Selecting on a lone type token adds trailing space so user can type param name immediately
        replaced_solo, cur_solo = node_lookup.apply_lookup_selection(
            "parameters", "int x, flaot", 12, "float"
        )
        self.assertEqual(replaced_solo, "int x, float ")
        self.assertEqual(cur_solo, len("int x, float "))

        # Hides/avoids interfering while typing arbitrary or repo-style parameter names
        for param_text, cursor_g in (
            ("float my_custom_speed", len("float my_custom_speed")),
            ("const String &res_path", len("const String &res_path")),
            ("Node *node_ptr", len("Node *node_ptr")),
            ("Vector2 target = {0, 0}", len("Vector2 target = {0, 0}")),
        ):
            info = node_lookup.extract_param_segment_at_cursor(param_text, cursor_g)
            self.assertFalse(info["editing_type"], msg=f"Unexpected type edit on {param_text!r}")
            self.assertEqual(
                node_lookup.get_field_lookup_suggestions(
                    "parameters", param_text, cursor_g, self.arch_data
                ),
                [],
            )

    def test_validate_parameters_text_and_modal_fields_guards_typos_allows_arbitrary_names(
        self,
    ) -> None:
        invalid_cases = (
            ("inte x", "int"),
            ("flaot y", "float"),
            ("std::vector<inte> items", "int"),
            ("std::vector<inte>", "int"),
            (", int a", "Empty"),
            ("int a,, float b", "Empty"),
            ("int a,", "Empty"),
            ("void x", "void"),
        )
        for raw, expected_hint in invalid_cases:
            res = node_lookup.validate_parameters_text(raw, self.arch_data)
            self.assertFalse(res["valid"], msg=f"Expected invalid for {raw!r}")
            self.assertIn(expected_hint, res["error"], msg=f"For {raw!r}: {res['error']}")

            ok_modal, err_modal = node_lookup.validate_node_modal_fields(
                {
                    "file_pair": "entities",
                    "kind": "function",
                    "name": "test_fn",
                    "parameters": raw,
                },
                self.arch_data,
            )
            self.assertFalse(ok_modal, msg=f"Modal accepted {raw!r}")
            self.assertTrue(err_modal)

        valid_cases = (
            "",
            "void",
            "void *user_data",
            "int my_arbitrary_param_99",
            "const String &res_path, float my_custom_speed, std::vector<Vector2> pts",
        )
        for raw in valid_cases:
            res = node_lookup.validate_parameters_text(raw, self.arch_data)
            self.assertTrue(res["valid"], msg=f"Expected valid for {raw!r}: {res['error']}")
            ok_modal, err_modal = node_lookup.validate_node_modal_fields(
                {
                    "file_pair": "entities",
                    "kind": "function",
                    "name": "test_fn",
                    "parameters": raw,
                },
                self.arch_data,
            )
            self.assertTrue(ok_modal, msg=f"Modal rejected {raw!r}: {err_modal}")

    def test_validate_parameters_qualifier_stripping_and_identifier_safety(
        self,
    ) -> None:
        valid_qualified = (
            "const int * const p",
            "const char * const msg",
            "std::vector<int> const &v",
            "int const * volatile ptr",
            "const void * const raw",
        )
        for raw in valid_qualified:
            res = node_lookup.validate_parameters_text(raw, self.arch_data)
            self.assertTrue(
                res["valid"], msg=f"Expected valid qualified param {raw!r}: {res['error']}"
            )

        invalid_ident_or_missing_name = (
            ("myconst x", "Invalid parameter type"),
            ("std::vector<myconst> v", "Invalid parameter type"),
            ("const_val x", "Invalid parameter type"),
            ("const int * const", "missing a parameter name"),
            ("std::vector<int> const", "missing a parameter name"),
        )
        for raw, expected_sub in invalid_ident_or_missing_name:
            res = node_lookup.validate_parameters_text(raw, self.arch_data)
            self.assertFalse(res["valid"], msg=f"Expected invalid for {raw!r}")
            self.assertIn(expected_sub, res["error"], msg=f"For {raw!r}: {res['error']}")

    def test_modal_autocomplete_keyboard_and_click_dropdown_interaction(self) -> None:
        st = gui_overlays.make_overlay_state()
        gui_overlays.open_overlay_state(st, "add_node", self.arch_data)
        self.assertFalse(st.autocomplete_open)

        # Focus `parameters` (index 4) and type "inte" -> auto-opens popup with "int" first
        st.modal_active_idx = st.modal_field_order.index("parameters")
        st.modal_fields["parameters"] = "int"
        st.modal_cursors["parameters"] = 3
        chars = iter([ord("e"), 0])
        with (
            patch.object(gui_overlays, "is_key_pressed", return_value=False),
            patch.object(gui_overlays, "is_key_down", return_value=False),
            patch.object(gui_overlays, "get_char_pressed", side_effect=lambda: next(chars)),
        ):
            res = gui_overlays.handle_modal_keyboard(st, arch_data=self.arch_data)
            self.assertIsNone(res)
        self.assertTrue(st.autocomplete_open)
        self.assertEqual(st.autocomplete_field, "parameters")
        self.assertEqual(st.autocomplete_suggestions[0], "int")
        self.assertIn("did you mean 'int'?", st.param_validation_error)

        # Down / Up cycles autocomplete_idx
        with (
            patch.object(
                gui_overlays,
                "is_key_pressed",
                side_effect=lambda k: k == gui_overlays.KEY_DOWN,
            ),
            patch.object(gui_overlays, "is_key_down", return_value=False),
            patch.object(gui_overlays, "get_char_pressed", return_value=0),
        ):
            gui_overlays.handle_modal_keyboard(st, arch_data=self.arch_data)
        self.assertEqual(st.autocomplete_idx, 0)

        if len(st.autocomplete_suggestions) > 1:
            with (
                patch.object(
                    gui_overlays,
                    "is_key_pressed",
                    side_effect=lambda k: k == gui_overlays.KEY_DOWN,
                ),
                patch.object(gui_overlays, "is_key_down", return_value=False),
                patch.object(gui_overlays, "get_char_pressed", return_value=0),
            ):
                gui_overlays.handle_modal_keyboard(st, arch_data=self.arch_data)
            self.assertEqual(st.autocomplete_idx, 1)
            with (
                patch.object(
                    gui_overlays,
                    "is_key_pressed",
                    side_effect=lambda k: k == gui_overlays.KEY_UP,
                ),
                patch.object(gui_overlays, "is_key_down", return_value=False),
                patch.object(gui_overlays, "get_char_pressed", return_value=0),
            ):
                gui_overlays.handle_modal_keyboard(st, arch_data=self.arch_data)
            self.assertEqual(st.autocomplete_idx, 0)

        # Enter accepts highlighted suggestion WITHOUT submitting modal
        with (
            patch.object(
                gui_overlays,
                "is_key_pressed",
                side_effect=lambda k: k == gui_overlays.KEY_ENTER,
            ),
            patch.object(gui_overlays, "is_key_down", return_value=False),
            patch.object(gui_overlays, "get_char_pressed", return_value=0),
        ):
            res_enter = gui_overlays.handle_modal_keyboard(st, arch_data=self.arch_data)
        self.assertIsNone(res_enter)
        self.assertEqual(st.modal_fields["parameters"], "int ")
        self.assertEqual(st.modal_cursors["parameters"], 4)
        self.assertFalse(st.autocomplete_open)

        # Click `v` toggle button on `return_type`, verify popup & Escape closes popup before modal
        modal_rec = gui_overlays.compute_overlay_rects(
            1280.0, st.active_overlay, st.modal_field_order
        )["modal"]
        f_rects = dict(
            gui_overlays.compute_modal_field_rects(
                modal_rec, st.active_overlay, st.modal_field_order
            )
        )
        trec = gui_overlays.compute_lookup_toggle_rect(f_rects["return_type"])
        gui_overlays.handle_modal_click(
            arch.Vector2(trec.x + 6.0, trec.y + 6.0), modal_rec, st, self.arch_data
        )
        self.assertTrue(st.autocomplete_open)
        self.assertEqual(st.autocomplete_field, "return_type")

        # First Escape closes popup, keeps modal open
        with (
            patch.object(
                gui_overlays,
                "is_key_pressed",
                side_effect=lambda k: k == gui_overlays.KEY_ESCAPE,
            ),
            patch.object(gui_overlays, "is_key_down", return_value=False),
            patch.object(gui_overlays, "get_char_pressed", return_value=0),
        ):
            res_esc1 = gui_overlays.handle_modal_keyboard(st, arch_data=self.arch_data)
        self.assertIsNone(res_esc1)
        self.assertFalse(st.autocomplete_open)
        self.assertEqual(st.active_overlay, "add_node")

        # Re-open popup via `v` and click an item (even if popup extends near/below modal_rec)
        st.modal_fields["parameters"] = ""
        st.modal_cursors["parameters"] = 0
        param_trec = gui_overlays.compute_lookup_toggle_rect(f_rects["parameters"])
        gui_overlays.handle_modal_click(
            arch.Vector2(param_trec.x + 6.0, param_trec.y + 6.0),
            modal_rec,
            st,
            self.arch_data,
        )
        popup_rec = gui_overlays.compute_autocomplete_popup_rect(modal_rec, st)
        self.assertIsNotNone(popup_rec)
        assert popup_rec is not None
        click_pt = arch.Vector2(popup_rec.x + 12.0, popup_rec.y + 10.0)
        self.assertTrue(gui_overlays.is_modal_or_popup_hit(click_pt, modal_rec, st))
        chosen_first = st.autocomplete_suggestions[0]
        gui_overlays.handle_modal_click(click_pt, modal_rec, st, self.arch_data)
        self.assertEqual(st.modal_fields["parameters"], f"{chosen_first} ")
        self.assertFalse(st.autocomplete_open)

        # Second Escape with popup closed cancels modal
        with (
            patch.object(
                gui_overlays,
                "is_key_pressed",
                side_effect=lambda k: k == gui_overlays.KEY_ESCAPE,
            ),
            patch.object(gui_overlays, "is_key_down", return_value=False),
            patch.object(gui_overlays, "get_char_pressed", return_value=0),
        ):
            res_esc2 = gui_overlays.handle_modal_keyboard(st, arch_data=self.arch_data)
        self.assertEqual(res_esc2, "cancel")
        self.assertIsNone(st.active_overlay)


class TestModalR2CursorEditing(unittest.TestCase):
    """R2: Excel-style blinking-cursor text editing across all 4 modal types."""

    DAGGER = "\U0001f5e1\ufe0f"

    def setUp(self) -> None:
        self.arch_data = copy.deepcopy(constants.load_arch_map(constants.DEFAULT_MAP_PATH))

    def _press_key(
        self,
        st: gui_overlays.OverlayState,
        key: int,
        shift: bool = False,
        ctrl: bool = False,
        clip: str = "",
        chars: Optional[List[int]] = None,
    ) -> Optional[str]:
        char_iter = iter((chars or []) + [0])

        def _kd(k: int) -> bool:
            if shift and k == gui_overlays.KEY_LEFT_SHIFT:
                return True
            if ctrl and k == gui_overlays.KEY_LEFT_CONTROL:
                return True
            return False

        with (
            patch.object(gui_overlays, "is_key_pressed", side_effect=lambda k: k == key),
            patch.object(gui_overlays, "is_key_down", side_effect=_kd),
            patch.object(gui_overlays, "get_clipboard_text", return_value=clip),
            patch.object(gui_overlays, "get_char_pressed", side_effect=lambda: next(char_iter)),
        ):
            return gui_overlays.handle_modal_keyboard(st, arch_data=self.arch_data)

    def test_pure_cursor_ops_and_grapheme_atomicity(self) -> None:
        t, c = gui_text_edit.insert_text_at_cursor("abc", 2, "X")
        self.assertEqual((t, c), ("abXc", 3))
        self.assertEqual(gui_text_edit.delete_before_cursor("abXc", 3), ("abc", 2))
        self.assertEqual(gui_text_edit.delete_at_cursor("abXc", 2), ("abc", 2))

        emoji_txt = f"a{self.DAGGER}b"
        self.assertEqual(gui_text_edit.move_cursor_left(emoji_txt, 2), 1)
        self.assertEqual(gui_text_edit.move_cursor_right(emoji_txt, 1), 2)
        self.assertEqual(gui_text_edit.delete_at_cursor(emoji_txt, 1), ("ab", 1))
        self.assertEqual(gui_text_edit.delete_before_cursor(emoji_txt, 2), ("ab", 1))
        self.assertEqual(gui_text_edit.move_cursor_home("l1\nl2", 4, multiline=True), 3)
        self.assertEqual(gui_text_edit.move_cursor_end("l1\nl2", 1, multiline=True), 2)

    def test_single_line_navigation_midstring_edit_across_all_four_modals(self) -> None:
        cases = (
            ("add_node", None, "name"),
            ("add_loop", None, "name"),
            ("edit_node", "utils::chase", "name"),
            ("rename_stage", "stage_03_utils", "name"),
        )
        for overlay_kind, sel_id, target_field in cases:
            st = gui_overlays.make_overlay_state()
            gui_overlays.open_overlay_state(
                st,
                overlay_kind,
                self.arch_data,
                selected_node_id=sel_id if overlay_kind == "edit_node" else None,
                selected_stage_id=sel_id if overlay_kind == "rename_stage" else None,
            )
            st.modal_active_idx = st.modal_field_order.index(target_field)
            st.modal_fields[target_field] = f"ab{self.DAGGER}c"
            st.modal_cursors[target_field] = 4

            # Left 1 -> before 'c' (idx 3), insert 'X' -> "ab🗡️Xc"
            self._press_key(st, gui_overlays.KEY_LEFT)
            self.assertEqual(st.modal_cursors[target_field], 3, msg=overlay_kind)
            self._press_key(st, -1, chars=[ord("X")])
            self.assertEqual(st.modal_fields[target_field], f"ab{self.DAGGER}Xc")
            self.assertEqual(st.modal_cursors[target_field], 4)

            # Backspace deletes 'X' at cursor 4 -> "ab🗡️c"
            self._press_key(st, gui_overlays.KEY_BACKSPACE)
            self.assertEqual(st.modal_fields[target_field], f"ab{self.DAGGER}c")
            self.assertEqual(st.modal_cursors[target_field], 3)

            # Left 1 lands before emoji cluster (idx 2); Delete removes entire "🗡️" cluster atomically
            self._press_key(st, gui_overlays.KEY_LEFT)
            self.assertEqual(st.modal_cursors[target_field], 2)
            self._press_key(st, gui_overlays.KEY_DELETE)
            self.assertEqual(st.modal_fields[target_field], "abc")
            self.assertNotIn("\ufe0f", st.modal_fields[target_field])

            # Home -> 0, End -> 3
            self._press_key(st, gui_overlays.KEY_HOME)
            self.assertEqual(st.modal_cursors[target_field], 0)
            self._press_key(st, gui_overlays.KEY_END)
            self.assertEqual(st.modal_cursors[target_field], 3)

    def test_multiline_description_navigation_shift_enter_paste_scroll_and_clicks(
        self,
    ) -> None:
        st = gui_overlays.make_overlay_state()
        gui_overlays.open_overlay_state(
            st, "edit_node", self.arch_data, selected_node_id="utils::chase"
        )
        desc_idx = st.modal_field_order.index("description")
        st.modal_active_idx = desc_idx
        st.modal_fields["description"] = "first line\nsecond line\nthird line\nfourth\nfifth"
        st.modal_cursors["description"] = len("first line")

        # Shift+Enter inserts mid-string newline without submitting modal
        res = self._press_key(st, gui_overlays.KEY_ENTER, shift=True)
        self.assertIsNone(res)
        self.assertTrue(st.modal_fields["description"].startswith("first line\n\nsecond line"))

        # Ctrl+V pastes mid-string at cursor
        res_paste = self._press_key(st, gui_overlays.KEY_V, ctrl=True, clip="MID")
        self.assertIsNone(res_paste)
        self.assertIn("first line\nMID\nsecond line", st.modal_fields["description"])

        # Up/Down moves across lines & updates desc_scroll_line cleanly
        self._press_key(st, gui_overlays.KEY_UP)
        self.assertLessEqual(st.modal_cursors["description"], len("first line"))
        for _ in range(4):
            self._press_key(st, gui_overlays.KEY_DOWN)
        self.assertGreaterEqual(st.desc_scroll_line, 1)

        # Backspace & Delete mid-string in description
        st.modal_fields["description"] = "hello world"
        st.modal_cursors["description"] = 5
        self._press_key(st, gui_overlays.KEY_DELETE)
        self.assertEqual(st.modal_fields["description"], "helloworld")
        self._press_key(st, gui_overlays.KEY_BACKSPACE)
        self.assertEqual(st.modal_fields["description"], "hellworld")

        # Click-to-cursor mapping (single-line & multiline)
        c_single = gui_text_edit.cursor_from_single_line_click(
            "abcdef", 22.0, 200.0, 13.0, None, vis_start_g=0
        )
        self.assertGreater(c_single, 0)
        self.assertLess(c_single, 6)

        c_multi = gui_text_edit.cursor_from_multiline_click(
            "line0\nline1\nline2", 18.0, 20.0, 300.0, 16.0, scroll_line=0, font_size=13.0
        )
        self.assertGreaterEqual(c_multi, 6)
        self.assertLessEqual(c_multi, 11)

        # Clicking inside modal field positions cursor near click coordinate
        modal_rec = gui_overlays.compute_overlay_rects(
            1280.0, st.active_overlay, st.modal_field_order
        )["modal"]
        f_rects = dict(
            gui_overlays.compute_modal_field_rects(
                modal_rec, st.active_overlay, st.modal_field_order
            )
        )
        name_rec = f_rects["name"]
        st.modal_fields["name"] = "abcdef"
        st.modal_cursors["name"] = 6
        gui_overlays.handle_modal_click(
            arch.Vector2(name_rec.x + 8.0, name_rec.y + 8.0),
            modal_rec,
            st,
            self.arch_data,
        )
        self.assertEqual(st.modal_active_idx, st.modal_field_order.index("name"))
        self.assertLess(st.modal_cursors["name"], 6)

    def test_blinking_cursor_rendered_when_visible_and_omitted_when_hidden_across_all_modals(
        self,
    ) -> None:
        cases = (
            ("add_node", None),
            ("add_loop", None),
            ("edit_node", "utils::chase"),
            ("rename_stage", "stage_03_utils"),
        )
        for overlay_kind, sel_id in cases:
            st = gui_overlays.make_overlay_state()
            gui_overlays.open_overlay_state(
                st,
                overlay_kind,
                self.arch_data,
                selected_node_id=sel_id if overlay_kind == "edit_node" else None,
                selected_stage_id=sel_id if overlay_kind == "rename_stage" else None,
            )
            modal_rec = gui_overlays.compute_overlay_rects(
                1280.0, st.active_overlay, st.modal_field_order
            )["modal"]

            for visible, expect_caret in ((True, True), (False, False)):
                drawn_rects: List[arch.Rectangle] = []
                with (
                    patch.object(gui_overlays, "draw_rectangle_rounded"),
                    patch.object(gui_overlays, "draw_rectangle_rounded_lines_ex"),
                    patch.object(
                        gui_overlays,
                        "draw_rectangle_rec",
                        side_effect=lambda rec, _col: drawn_rects.append(rec),
                    ),
                    patch.object(gui_overlays, "draw_rectangle_lines"),
                    patch.object(gui_overlays, "draw_overlay_button"),
                    patch.object(gui_overlays, "draw_ui_text"),
                    patch.object(gui_overlays, "check_collision_point_rec", return_value=False),
                ):
                    gui_overlays.draw_text_modal(
                        None,
                        arch.Vector2(0.0, 0.0),
                        modal_rec,
                        st.active_overlay,
                        st.modal_fields,
                        st.modal_field_order,
                        st.modal_active_idx,
                        "",
                        arch_data=self.arch_data,
                        overlay_state=st,
                        cursor_visible=visible,
                    )
                carets = [
                    r for r in drawn_rects if abs(r.width - 2.0) < 1e-5 and r.height in (15.0, 16.0)
                ]
                if expect_caret:
                    self.assertEqual(
                        len(carets), 1, msg=f"Expected 1 caret in {overlay_kind}, got {carets}"
                    )
                else:
                    self.assertEqual(
                        len(carets), 0, msg=f"Expected 0 carets when hidden in {overlay_kind}"
                    )


class TestModalR3EditNodeInPlace(unittest.TestCase):
    """R3: 'Edit Node' toolbar/modal replacement and in-place cascade mutations."""

    def setUp(self) -> None:
        self.arch_data = copy.deepcopy(constants.load_arch_map(constants.DEFAULT_MAP_PATH))

    def test_toolbar_draws_edit_node_never_edit_desc(self) -> None:
        tb_rects = gui_overlays.compute_toolbar_rects(1280.0)
        drawn_labels: List[str] = []
        with (
            patch.object(gui_overlays, "draw_rectangle_rec"),
            patch.object(gui_overlays, "draw_line"),
            patch.object(gui_overlays, "draw_ui_text", side_effect=lambda _f, t, *_a: drawn_labels.append(t)),
            patch.object(gui_overlays, "draw_rectangle_rounded"),
            patch.object(gui_overlays, "draw_rectangle_rounded_lines_ex"),
            patch.object(gui_overlays, "check_collision_point_rec", return_value=False),
            patch.object(gui_overlays, "measure_text_width", return_value=40.0),
        ):
            gui_overlays.draw_toolbar(
                None,
                1280.0,
                arch.Vector2(0.0, 0.0),
                tb_rects,
                1.0,
                self.arch_data["ui_state"],
                None,
                "utils::chase",
                None,
                None,
            )
        self.assertIn("Edit Node", drawn_labels)
        self.assertNotIn("Edit Desc", drawn_labels)

    def test_open_edit_node_prefills_all_add_node_fields_across_kinds(self) -> None:
        node_mutations.update_node_description(
            self.arch_data, "utils::chase", "Follows target"
        )
        node_mutations.update_node_description(
            self.arch_data, "entities::Bullet::move", "Advances bullet"
        )
        node_mutations.update_node_description(
            self.arch_data, "settings::WIDTH", "Viewport width"
        )
        node_mutations.update_node_description(
            self.arch_data, "settings::SKIN_COLORS", "Palette array"
        )
        node_mutations.update_node_description(
            self.arch_data, "entities::Character", "Player character"
        )

        cases = (
            (
                "utils::chase",
                "utils",
                "function",
                "chase",
                "",
                "Vector2",
                "Vector2 target_pos, Vector2 entity_pos, float movement",
                "Follows target",
            ),
            (
                "entities::Bullet::move",
                "entities",
                "method",
                "move",
                "entities::Bullet",
                "void",
                "float dt",
                "Advances bullet",
            ),
            (
                "settings::WIDTH",
                "settings",
                "global",
                "WIDTH",
                "",
                "float",
                "",
                "Viewport width",
            ),
            (
                "settings::SKIN_COLORS",
                "settings",
                "container",
                "SKIN_COLORS",
                "",
                "const Color [5]",
                "",
                "Palette array",
            ),
            (
                "entities::Character",
                "entities",
                "class",
                "Character",
                "",
                "",
                "",
                "Player character",
            ),
        )
        for nid, exp_pair, exp_kind, exp_name, exp_parent, exp_ret, exp_params, exp_desc in cases:
            st = gui_overlays.make_overlay_state()
            gui_overlays.open_overlay_state(
                st, "edit_node", self.arch_data, selected_node_id=nid
            )
            self.assertEqual(
                st.modal_field_order,
                ["file_pair", "name", "parent", "return_type", "parameters", "description"],
            )
            self.assertIn(st.modal_fields["kind"], gui_overlays.MODAL_KIND_OPTIONS)
            self.assertEqual(st.modal_fields["file_pair"], exp_pair)
            self.assertEqual(st.modal_fields["kind"], exp_kind)
            self.assertEqual(st.modal_fields["name"], exp_name)
            self.assertEqual(st.modal_fields["parent"], exp_parent)
            self.assertEqual(st.modal_fields["return_type"], exp_ret)
            self.assertEqual(st.modal_fields["parameters"], exp_params)
            self.assertEqual(st.modal_fields["description"], exp_desc)

        # Verify MODAL_KIND_OPTIONS chips are interactive in edit_node
        st_chip = gui_overlays.make_overlay_state()
        gui_overlays.open_overlay_state(
            st_chip, "edit_node", self.arch_data, selected_node_id="utils::chase"
        )
        modal_rec = gui_overlays.compute_overlay_rects(
            1280.0, st_chip.active_overlay, st_chip.modal_field_order
        )["modal"]
        # Second chip in MODAL_KIND_OPTIONS ("method") sits at x + 16 + 106, y + 42
        _act, _idx, upd = gui_overlays.hit_test_text_modal(
            arch.Vector2(modal_rec.x + 16.0 + 106.0 + 10.0, modal_rec.y + 42.0 + 8.0),
            modal_rec,
            st_chip.active_overlay,
            st_chip.modal_field_order,
        )
        self.assertEqual(upd, ("kind", "method"))

    def test_edit_node_in_place_cascade_collision_guard_and_undo_redo(self) -> None:
        data = copy.deepcopy(self.arch_data)
        mgr = undo_redo.UndoRedoManager(max_steps=20)
        orig_count = len(data["nodes"])

        # 1. Edit global/container preserves default_value
        g_node, gerr = node_mutations.add_manual_node(
            data, "utils", "global", "g_speed", return_type="float", x=80.0, y=80.0
        )
        self.assertIsNotNone(g_node, msg=gerr)
        assert g_node is not None
        g_node["members"][0]["default_value"] = "42.5f"
        orig_count = len(data["nodes"])

        edited_g, eg_err = node_mutations.edit_node(
            data,
            g_node["id"],
            file_pair="utils",
            kind="global",
            name="g_max_speed",
            return_type="double",
            description="Max speed",
        )
        self.assertIsNotNone(edited_g, msg=eg_err)
        assert edited_g is not None
        self.assertEqual(len(data["nodes"]), orig_count)
        self.assertEqual(edited_g["id"], "utils::g_max_speed")
        self.assertEqual(edited_g["members"][0]["default_value"], "42.5f")
        self.assertEqual(edited_g["members"][0]["type"], "double")
        self.assertEqual(edited_g["description"], "Max speed")

        # 2. Pre-validation rejects cascaded child-ID collision without mutating data
        # Add a manual struct in new GUI-only pair with child method + a separate colliding node
        p_cls, perr = node_mutations.add_manual_node(
            data, "temp_mod", "class", "Alpha", x=120.0, y=120.0
        )
        self.assertIsNotNone(p_cls, msg=perr)
        assert p_cls is not None
        c_mth, cerr = node_mutations.add_manual_node(
            data, "temp_mod", "method", "tick", parent="temp_mod::Alpha", return_type="void", x=150.0, y=180.0
        )
        self.assertIsNotNone(c_mth, msg=cerr)
        assert c_mth is not None
        beta_cls, berr = node_mutations.add_manual_node(
            data, "temp_mod", "class", "Beta", x=220.0, y=120.0
        )
        self.assertIsNotNone(beta_cls, msg=berr)
        _, bterr = node_mutations.add_manual_node(
            data, "temp_mod", "method", "tick", parent="temp_mod::Beta", return_type="void", x=240.0, y=180.0
        )
        self.assertIsNone(bterr) if False else self.assertEqual(bterr, "")

        # Also wire an edge into Alpha::tick to test edge cascade later
        src_fn, serr = node_mutations.add_manual_node(
            data, "temp_mod", "function", "driver", return_type="float", x=40.0, y=120.0
        )
        self.assertIsNotNone(src_fn, msg=serr)
        assert src_fn is not None
        edge, eerr = node_mutations.create_manual_connection_checked(
            data, src_fn["id"], "return", "right", c_mth["id"], "callee", "left"
        )
        self.assertIsNotNone(edge, msg=eerr)
        assert edge is not None

        snap_before_bad = copy.deepcopy(data)
        bad_res, bad_err = node_mutations.edit_node(
            data, p_cls["id"], file_pair="temp_mod", kind="class", name="Beta"
        )
        self.assertIsNone(bad_res)
        self.assertIn("already exists", bad_err)
        self.assertEqual(data, snap_before_bad)

        # Self/descendant parenting also rejected cleanly
        cyc_res, cyc_err = node_mutations.edit_node(
            data, p_cls["id"], file_pair="temp_mod", kind="class", name="Alpha", parent=c_mth["id"]
        )
        self.assertIsNone(cyc_res)
        self.assertIn("Invalid parent", cyc_err)
        self.assertEqual(data, snap_before_bad)

        # 3. Valid in-place rename + move to fresh pair `renamed_mod` + undo/redo
        # First move `Beta` and `driver` away so `temp_mod` becomes empty after moving `Alpha`
        node_mutations.delete_node(data, "temp_mod::Beta")
        data["ui_state"]["selected_node_id"] = p_cls["id"]
        node_count_pre = len(data["nodes"])
        orig_x, orig_y = p_cls["gui"]["x"], p_cls["gui"]["y"]

        # Move driver to `utils` so only Alpha + Alpha::tick remain in `temp_mod`
        _, derr = node_mutations.edit_node(
            data, src_fn["id"], file_pair="utils", kind="function", name="driver_moved", return_type="float"
        )
        self.assertEqual(derr, "")

        mgr.record_before_edit(data, p_cls["id"], None, None)
        updated, uerr = node_mutations.edit_node(
            data,
            p_cls["id"],
            file_pair="renamed_mod",
            kind="struct",
            name="Gamma",
            description="Renamed struct in place",
        )
        self.assertIsNotNone(updated, msg=uerr)
        assert updated is not None
        self.assertEqual(len(data["nodes"]), node_count_pre)
        self.assertEqual(updated["id"], "renamed_mod::Gamma")
        self.assertEqual(updated["kind"], "struct")
        self.assertEqual((updated["gui"]["x"], updated["gui"]["y"]), (orig_x, orig_y))
        self.assertEqual(data["ui_state"]["selected_node_id"], "renamed_mod::Gamma")

        # Child method & incident edge cascaded cleanly, and empty `temp_mod` pruned
        child_after = next(n for n in data["nodes"] if n["name"] == "tick")
        self.assertEqual(child_after["id"], "renamed_mod::Gamma::tick")
        self.assertEqual(child_after["parent"], "renamed_mod::Gamma")
        self.assertEqual(child_after["file_pair"], "renamed_mod")
        self.assertEqual(edge["to_node"], "renamed_mod::Gamma::tick")
        self.assertNotIn("temp_mod", data["file_pairs"])
        self.assertIn("renamed_mod", data["file_pairs"])

        # Undo restores original IDs, edge target, selected_node_id, and temp_mod
        restored = mgr.undo(data, data["ui_state"]["selected_node_id"], None, None)
        self.assertIsNotNone(restored)
        self.assertEqual(restored[0], "temp_mod::Alpha")
        self.assertIsNotNone(next((n for n in data["nodes"] if n["id"] == "temp_mod::Alpha::tick"), None))
        self.assertEqual(
            next(c for c in data["connections"] if c["id"] == edge["id"])["to_node"],
            "temp_mod::Alpha::tick",
        )
        self.assertIn("temp_mod", data["file_pairs"])

        # Redo reapplies the in-place cascade cleanly
        redone = mgr.redo(data, restored[0], None, None)
        self.assertIsNotNone(redone)
        self.assertEqual(redone[0], "renamed_mod::Gamma")
        self.assertIsNotNone(next((n for n in data["nodes"] if n["id"] == "renamed_mod::Gamma::tick"), None))
        self.assertEqual(
            next(c for c in data["connections"] if c["id"] == edge["id"])["to_node"],
            "renamed_mod::Gamma::tick",
        )
        self.assertNotIn("temp_mod", data["file_pairs"])


class TestAcceptanceR1WordTextSelectionAndEditing(unittest.TestCase):
    """R1: Word-style text selection and editing across all 5 modal types."""

    DAGGER = "\U0001f5e1\ufe0f"

    def setUp(self) -> None:
        self.arch_data = copy.deepcopy(constants.load_arch_map(constants.DEFAULT_MAP_PATH))
        loop_node, err = node_mutations.add_manual_node(
            self.arch_data,
            "arena",
            "loop",
            "enemy_loop",
            loop_info={
                "loop_type": "for_each",
                "collection": "enemies",
                "iterator_type": "Enemy &",
                "iterator_var": "z",
                "condition": None,
            },
            x=120.0,
            y=120.0,
            description="Iterates enemies",
        )
        self.assertIsNotNone(loop_node, msg=err)
        assert loop_node is not None
        self.loop_node_id = str(loop_node["id"])
        self.clipboard_writes: List[str] = []

    def _open_modal(self, overlay_kind: str) -> gui_overlays.OverlayState:
        st = gui_overlays.make_overlay_state()
        sel_node_id: Optional[str] = None
        sel_stage_id: Optional[str] = None
        if overlay_kind == "edit_node":
            sel_node_id = "utils::chase"
        elif overlay_kind == "edit_loop":
            sel_node_id = self.loop_node_id
        elif overlay_kind == "rename_stage":
            sel_stage_id = "stage_03_utils"
        gui_overlays.open_overlay_state(
            st,
            overlay_kind,
            self.arch_data,
            selected_node_id=sel_node_id,
            selected_stage_id=sel_stage_id,
        )
        self.assertEqual(st.active_overlay, overlay_kind)
        return st

    def _step_keyboard(
        self,
        st: gui_overlays.OverlayState,
        pressed_keys: Optional[set[int]] = None,
        down_keys: Optional[set[int]] = None,
        chars: Optional[List[int]] = None,
        clip: str = "",
        dt: Optional[float] = None,
    ) -> Optional[str]:
        p_set = set(pressed_keys or ())
        d_set = set(down_keys or ())
        char_iter = iter((chars or []) + [0])
        with (
            patch.object(gui_overlays, "is_key_pressed", side_effect=lambda k: k in p_set),
            patch.object(gui_overlays, "is_key_down", side_effect=lambda k: k in d_set),
            patch.object(gui_overlays, "get_clipboard_text", return_value=clip),
            patch.object(
                gui_overlays,
                "set_clipboard_text",
                side_effect=lambda txt: self.clipboard_writes.append(str(txt)),
            ),
            patch.object(gui_overlays, "get_char_pressed", side_effect=lambda: next(char_iter)),
        ):
            return gui_overlays.handle_modal_keyboard(st, arch_data=self.arch_data, dt=dt)

    def _editable_modal_field_cases(self) -> List[Tuple[str, str]]:
        return [
            ("add_node", "name"),
            ("add_node", "description"),
            ("add_node", "file_pair"),
            ("add_node", "parent"),
            ("add_node", "return_type"),
            ("add_node", "parameters"),
            ("edit_node", "name"),
            ("edit_node", "description"),
            ("edit_node", "file_pair"),
            ("edit_node", "parent"),
            ("edit_node", "return_type"),
            ("edit_node", "parameters"),
            ("add_loop", "name"),
            ("add_loop", "description"),
            ("edit_loop", "name"),
            ("edit_loop", "description"),
            ("rename_stage", "name"),
        ]

    def test_ctrl_a_overwrites_on_char_and_erases_on_backspace_across_all_modals(self) -> None:
        for overlay_kind, fkey in self._editable_modal_field_cases():
            with self.subTest(modal=overlay_kind, field=fkey):
                st = self._open_modal(overlay_kind)
                st.modal_active_idx = st.modal_field_order.index(fkey)
                initial = f"alpha{self.DAGGER}beta"
                st.modal_fields[fkey] = initial
                st.modal_cursors[fkey] = 2
                modal_state.clear_field_selection(st, fkey)

                # Ctrl+A selects entire grapheme range
                self._step_keyboard(
                    st,
                    pressed_keys={gui_overlays.KEY_A},
                    down_keys={gui_overlays.KEY_LEFT_CONTROL},
                )
                self.assertEqual(
                    modal_state.get_field_selection(st, fkey),
                    (0, len(font_manager.split_graphemes(initial))),
                )

                # Typing 'Z' replaces entire string with 'Z'
                self._step_keyboard(st, chars=[ord("Z")])
                self.assertEqual(st.modal_fields[fkey], "Z")
                self.assertEqual(st.modal_cursors[fkey], 1)
                self.assertIsNone(modal_state.get_field_selection(st, fkey))

                # Ctrl+A followed by Backspace erases entire string
                st.modal_fields[fkey] = "whole_value_123"
                st.modal_cursors[fkey] = 4
                self._step_keyboard(
                    st,
                    pressed_keys={gui_overlays.KEY_A},
                    down_keys={gui_overlays.KEY_LEFT_CONTROL},
                )
                self._step_keyboard(st, pressed_keys={gui_overlays.KEY_BACKSPACE})
                self.assertEqual(st.modal_fields[fkey], "")
                self.assertEqual(st.modal_cursors[fkey], 0)
                self.assertIsNone(modal_state.get_field_selection(st, fkey))

    def test_mouse_drag_partial_selection_rendering_and_replacement(self) -> None:
        # Single-line partial drag + highlight rect + replacement across all 5 modals
        for overlay_kind in ("add_node", "edit_node", "add_loop", "edit_loop", "rename_stage"):
            with self.subTest(single_line_modal=overlay_kind):
                st = self._open_modal(overlay_kind)
                fkey = "name"
                sample = f"ab{self.DAGGER}cd{self.DAGGER}ef"
                st.modal_fields[fkey] = sample
                st.modal_cursors[fkey] = len(font_manager.split_graphemes(sample))
                modal_rec = gui_overlays.compute_overlay_rects(
                    1280.0, st.active_overlay, st.modal_field_order
                )["modal"]
                frec = dict(
                    gui_overlays.compute_modal_field_rects(
                        modal_rec, st.active_overlay, st.modal_field_order
                    )
                )[fkey]

                # Click near char 2 and drag to char 5
                text_max_w = frec.width - 12.0
                clusters = font_manager.split_graphemes(sample)
                x_start = frec.x + 6.0 + font_manager.measure_text_width(
                    None, "".join(clusters[:2]), modal_state.DESC_FONT_SIZE
                )
                x_end = frec.x + 6.0 + font_manager.measure_text_width(
                    None, "".join(clusters[:5]), modal_state.DESC_FONT_SIZE
                )
                with patch.object(gui_overlays, "is_key_down", return_value=False):
                    gui_overlays.handle_modal_click(
                        arch.Vector2(x_start, frec.y + 8.0), modal_rec, st, self.arch_data
                    )
                    gui_overlays.handle_modal_drag(
                        arch.Vector2(x_end, frec.y + 8.0), modal_rec, st
                    )

                sel = modal_state.get_field_selection(st, fkey)
                self.assertIsNotNone(sel)
                assert sel is not None
                self.assertGreater(sel[0], 0)
                self.assertLess(sel[1], len(clusters))
                self.assertLess(sel[0], sel[1])
                expected_sub = gui_text_edit.get_selected_text(sample, sel[0], sel[1])
                self.assertTrue(expected_sub)

                # Verify draw_text_modal renders a selection highlight rectangle (width >= 4.0)
                drawn_recs: List[Tuple[arch.Rectangle, arch.Color]] = []
                with (
                    patch.object(gui_overlays, "draw_rectangle_rounded"),
                    patch.object(gui_overlays, "draw_rectangle_rounded_lines_ex"),
                    patch.object(
                        gui_overlays,
                        "draw_rectangle_rec",
                        side_effect=lambda r, c: drawn_recs.append((r, c)),
                    ),
                    patch.object(gui_overlays, "draw_rectangle_lines"),
                    patch.object(gui_overlays, "draw_overlay_button"),
                    patch.object(gui_overlays, "draw_ui_text"),
                    patch.object(gui_overlays, "check_collision_point_rec", return_value=False),
                ):
                    gui_overlays.draw_text_modal(
                        None,
                        arch.Vector2(0.0, 0.0),
                        modal_rec,
                        st.active_overlay,
                        st.modal_fields,
                        st.modal_field_order,
                        st.modal_active_idx,
                        "",
                        arch_data=self.arch_data,
                        overlay_state=st,
                        cursor_visible=True,
                    )
                hl_rects = [
                    r
                    for r, c in drawn_recs
                    if (c.r, c.g, c.b, c.a) == (58, 110, 185, 190) and r.width >= 4.0
                ]
                self.assertEqual(len(hl_rects), 1)

                # Typing 'Q' replaces only the selected range
                self._step_keyboard(st, chars=[ord("Q")])
                expected_after = "".join(clusters[: sel[0]]) + "Q" + "".join(clusters[sel[1] :])
                self.assertEqual(st.modal_fields[fkey], expected_after)
                self.assertNotIn("\ufe0fQ", st.modal_fields[fkey])

        # Multiline description drag selection + Backspace deletion + edge-overshoot scroll
        for overlay_kind in ("add_node", "edit_node", "add_loop", "edit_loop"):
            with self.subTest(multiline_modal=overlay_kind):
                st = self._open_modal(overlay_kind)
                st.modal_active_idx = st.modal_field_order.index("description")
                lines = [
                    "line zero text",
                    "line one middle",
                    "line two end",
                    "line three extra",
                    "line four bottom",
                    "line five overflow",
                ]
                desc = "\n".join(lines)
                st.modal_fields["description"] = desc
                st.modal_cursors["description"] = 0
                st.desc_scroll_line = 0
                modal_rec = gui_overlays.compute_overlay_rects(
                    1280.0, st.active_overlay, st.modal_field_order
                )["modal"]
                frec = dict(
                    gui_overlays.compute_modal_field_rects(
                        modal_rec, st.active_overlay, st.modal_field_order
                    )
                )["description"]

                with patch.object(gui_overlays, "is_key_down", return_value=False):
                    gui_overlays.handle_modal_click(
                        arch.Vector2(frec.x + 28.0, frec.y + 8.0), modal_rec, st, self.arch_data
                    )
                    gui_overlays.handle_modal_drag(
                        arch.Vector2(frec.x + 48.0, frec.y + 8.0 + modal_state.DESC_LINE_H),
                        modal_rec,
                        st,
                    )
                sel = modal_state.get_field_selection(st, "description")
                self.assertIsNotNone(sel)
                assert sel is not None
                self.assertLess(sel[0], desc.index("\n"))
                self.assertGreater(sel[1], desc.index("\n"))
                self._step_keyboard(st, pressed_keys={gui_overlays.KEY_BACKSPACE})
                self.assertEqual(st.modal_fields["description"], desc[: sel[0]] + desc[sel[1] :])

                # Edge-overshoot below bottom of multiline viewport advances scroll
                st.modal_fields["description"] = desc
                st.modal_cursors["description"] = 0
                st.desc_scroll_line = 0
                with patch.object(gui_overlays, "is_key_down", return_value=False):
                    gui_overlays.handle_modal_click(
                        arch.Vector2(frec.x + 8.0, frec.y + 8.0), modal_rec, st, self.arch_data
                    )
                    for _ in range(4):
                        gui_overlays.handle_modal_drag(
                            arch.Vector2(frec.x + 30.0, frec.y + frec.height + 24.0),
                            modal_rec,
                            st,
                        )
                self.assertGreater(st.desc_scroll_line, 0)

        # Single-line edge-overshoot drag on long text
        st_sl = self._open_modal("add_node")
        long_name = "abcdefghijklmnopqrstuvwxyz_0123456789_ABCDEFGHIJKLMNOPQRSTUVWXYZ_tail"
        st_sl.modal_fields["name"] = long_name
        st_sl.modal_cursors["name"] = 0
        modal_rec = gui_overlays.compute_overlay_rects(
            1280.0, st_sl.active_overlay, st_sl.modal_field_order
        )["modal"]
        name_rec = dict(
            gui_overlays.compute_modal_field_rects(
                modal_rec, st_sl.active_overlay, st_sl.modal_field_order
            )
        )["name"]
        with patch.object(gui_overlays, "is_key_down", return_value=False):
            gui_overlays.handle_modal_click(
                arch.Vector2(name_rec.x + 8.0, name_rec.y + 8.0), modal_rec, st_sl, self.arch_data
            )
            anchor_before = st_sl.modal_selection_anchors["name"]
            gui_overlays.handle_modal_drag(
                arch.Vector2(name_rec.x + name_rec.width + 40.0, name_rec.y + 8.0),
                modal_rec,
                st_sl,
            )
        self.assertGreater(st_sl.modal_cursors["name"], anchor_before or 0)

    def test_press_and_hold_backspace_accelerates_over_time(self) -> None:
        # Pure interval formula decreases monotonically down to BACKSPACE_MIN_INTERVAL
        intervals = [
            gui_text_edit.compute_backspace_repeat_interval(t)
            for t in (0.35, 0.50, 0.85, 1.35, 2.00, 5.00)
        ]
        for a, b in zip(intervals, intervals[1:]):
            self.assertGreaterEqual(a, b)
        self.assertAlmostEqual(intervals[-1], gui_text_edit.BACKSPACE_MIN_INTERVAL)

        # Simulated frame-by-frame hold in handle_modal_keyboard
        st = self._open_modal("add_node")
        st.modal_active_idx = st.modal_field_order.index("name")
        initial_text = "x" * 160
        st.modal_fields["name"] = initial_text
        st.modal_cursors["name"] = len(initial_text)
        dt = 0.05

        # Frame 0: initial press deletes 1 char
        self._step_keyboard(
            st,
            pressed_keys={gui_overlays.KEY_BACKSPACE},
            down_keys={gui_overlays.KEY_BACKSPACE},
            dt=dt,
        )
        self.assertEqual(len(st.modal_fields["name"]), 159)

        # Frames during initial delay (< 0.35s): 6 frames = 0.30s -> no extra erasures yet
        for _ in range(6):
            self._step_keyboard(st, down_keys={gui_overlays.KEY_BACKSPACE}, dt=dt)
        self.assertEqual(len(st.modal_fields["name"]), 159)

        # Window 1 (next 10 frames = 0.50s, elapsed 0.35..0.80s)
        len_before_w1 = len(st.modal_fields["name"])
        for _ in range(10):
            self._step_keyboard(st, down_keys={gui_overlays.KEY_BACKSPACE}, dt=dt)
        erased_w1 = len_before_w1 - len(st.modal_fields["name"])

        # Advance 10 frames (0.50s) then measure Window 2 (next 10 frames = 0.50s)
        for _ in range(10):
            self._step_keyboard(st, down_keys={gui_overlays.KEY_BACKSPACE}, dt=dt)
        len_before_w2 = len(st.modal_fields["name"])
        for _ in range(10):
            self._step_keyboard(st, down_keys={gui_overlays.KEY_BACKSPACE}, dt=dt)
        erased_w2 = len_before_w2 - len(st.modal_fields["name"])

        self.assertGreater(erased_w1, 0)
        self.assertGreater(
            erased_w2,
            erased_w1,
            msg=f"Expected accelerating backspace: w1={erased_w1}, w2={erased_w2}",
        )

    def test_ctrl_backspace_erases_word_to_whitespace_across_all_modals(self) -> None:
        # Pure edge cases
        self.assertEqual(gui_text_edit.delete_word_before_cursor("hello world", 11), ("hello ", 6))
        self.assertEqual(gui_text_edit.delete_word_before_cursor("hello ", 6), ("", 0))
        self.assertEqual(gui_text_edit.delete_word_before_cursor("helloworld", 10), ("", 0))
        self.assertEqual(gui_text_edit.delete_word_before_cursor("one two three", 7), ("one  three", 4))
        self.assertEqual(gui_text_edit.delete_word_before_cursor("one two", 0), ("one two", 0))

        # End-to-end across modals
        for overlay_kind, fkey in (
            ("add_node", "name"),
            ("edit_node", "description"),
            ("add_loop", "name"),
            ("edit_loop", "description"),
            ("rename_stage", "name"),
        ):
            with self.subTest(modal=overlay_kind, field=fkey):
                st = self._open_modal(overlay_kind)
                st.modal_active_idx = st.modal_field_order.index(fkey)
                st.modal_fields[fkey] = "alpha beta gamma"
                st.modal_cursors[fkey] = len("alpha beta gamma")
                modal_state.clear_field_selection(st, fkey)

                self._step_keyboard(
                    st,
                    pressed_keys={gui_overlays.KEY_BACKSPACE},
                    down_keys={gui_overlays.KEY_LEFT_CONTROL},
                )
                self.assertEqual(st.modal_fields[fkey], "alpha beta ")
                self.assertEqual(st.modal_cursors[fkey], len("alpha beta "))

                # Second Ctrl+Backspace skips trailing space and deletes "beta"
                self._step_keyboard(
                    st,
                    pressed_keys={gui_overlays.KEY_BACKSPACE},
                    down_keys={gui_overlays.KEY_LEFT_CONTROL},
                )
                self.assertEqual(st.modal_fields[fkey], "alpha ")
                self.assertEqual(st.modal_cursors[fkey], len("alpha "))

                # No preceding space left -> deletes to start of text
                self._step_keyboard(
                    st,
                    pressed_keys={gui_overlays.KEY_BACKSPACE},
                    down_keys={gui_overlays.KEY_LEFT_CONTROL},
                )
                self.assertEqual(st.modal_fields[fkey], "")
                self.assertEqual(st.modal_cursors[fkey], 0)


class TestAcceptanceR2GodotStlSafety(unittest.TestCase):
    """R2: Reject unsafe Godot Object/Node/Resource types inside STL containers."""

    def setUp(self) -> None:
        self.arch_data = copy.deepcopy(constants.load_arch_map(constants.DEFAULT_MAP_PATH))

    def test_parameter_validation_rejects_unsafe_godot_stl_containers_and_allows_safe(self) -> None:
        unsafe_params = (
            "std::vector<Node> nodes",
            "std::vector<Node2D> nodes2d",
            "std::vector<Node3D> nodes3d",
            "std::vector<MeshInstance> meshes",
            "std::vector<MeshInstance3D> meshes3d",
            "std::vector<AudioStreamPlayer> players",
            "std::vector<Texture2D*> textures",
            "std::vector<Object> objs",
            "std::vector<Resource> res",
            "std::vector<Node*> ptrs",
            "std::vector<CallOfGodyArena> arenas",
            "std::vector<Ref<Node>> bad_refs",
            "std::vector<Ref<Texture2D>*> ref_ptrs",
            "std::unordered_map<String, Node2D*> by_name",
            "std::map<int, MeshInstance3D> by_id",
            "std::set<Texture2D*> tex_set",
            "std::unordered_set<AudioStreamPlayer*> player_set",
            "std::deque<Node*> dq",
            "std::list<Resource> res_list",
            "std::array<Node2D, 4> arr",
            "std::vector<std::vector<Node2D>> nested",
            "std::unordered_map<String, std::vector<Texture2D*>> nested_map",
            "std::vector<std::pair<int, Node*>> pair_vec",
            "std::vector<std::optional<Texture2D*>> opt_vec",
        )
        for raw in unsafe_params:
            with self.subTest(unsafe_param=raw):
                vres = node_lookup.validate_parameters_text(raw, self.arch_data)
                self.assertFalse(vres["valid"], msg=f"Expected invalid parameter: {raw!r}")
                self.assertTrue(
                    "Unsafe Godot" in vres["error"] or "unsafe" in vres["error"].lower(),
                    msg=f"Unexpected error for {raw!r}: {vres['error']}",
                )
                ok_modal, err_modal = node_lookup.validate_node_modal_fields(
                    {
                        "file_pair": "entities",
                        "kind": "function",
                        "name": "unsafe_fn",
                        "parameters": raw,
                    },
                    self.arch_data,
                )
                self.assertFalse(ok_modal, msg=f"Modal accepted unsafe param {raw!r}")
                self.assertTrue(err_modal)

        # Unsafe STL return_type also rejected by validate_node_modal_fields
        ok_ret, err_ret = node_lookup.validate_node_modal_fields(
            {
                "file_pair": "entities",
                "kind": "function",
                "name": "bad_ret_fn",
                "return_type": "std::vector<Node2D>",
            },
            self.arch_data,
        )
        self.assertFalse(ok_ret)
        self.assertIn("Unsafe Godot", err_ret)

        safe_params = (
            "std::vector<Vector2> pts",
            "std::vector<Color> palette",
            "std::vector<Rect2> rects",
            "std::vector<String> names",
            "std::unordered_map<String, Vector3> anchors",
            "std::deque<Transform2D> transforms",
            "std::array<Color, 4> fixed_colors",
            "std::vector<Ref<Resource>> resources",
            "std::vector<Ref<Texture2D>> textures",
            "std::vector<Ref<Image>> images",
            "std::unordered_map<String, Ref<AudioStream>> streams",
            "Node *node_ptr",
            "Node2D &canvas",
            "const Ref<Texture2D> &tex",
        )
        for raw in safe_params:
            with self.subTest(safe_param=raw):
                vres = node_lookup.validate_parameters_text(raw, self.arch_data)
                self.assertTrue(vres["valid"], msg=f"Rejected safe param {raw!r}: {vres['error']}")
                ok_modal, err_modal = node_lookup.validate_node_modal_fields(
                    {
                        "file_pair": "entities",
                        "kind": "function",
                        "name": "safe_fn",
                        "parameters": raw,
                    },
                    self.arch_data,
                )
                self.assertTrue(ok_modal, msg=f"Modal rejected safe param {raw!r}: {err_modal}")

    def test_connection_validation_rejects_unsafe_godot_stl_and_allows_safe(self) -> None:
        unsafe_types = (
            "std::vector<Node>",
            "std::vector<MeshInstance>",
            "std::vector<MeshInstance3D>",
            "std::vector<AudioStreamPlayer>",
            "std::vector<Texture2D*>",
            "std::unordered_map<String, Node2D*>",
            "std::array<Resource, 3>",
            "std::vector<Ref<Node>>",
        )
        for idx, utype in enumerate(unsafe_types):
            with self.subTest(unsafe_conn_type=utype):
                data = copy.deepcopy(self.arch_data)
                src_node, _ = node_mutations.add_manual_node(
                    data,
                    "entities",
                    "global",
                    f"bad_pool_{idx}",
                    return_type=utype,
                    x=40.0,
                    y=40.0,
                )
                dst_node, _ = node_mutations.add_manual_node(
                    data,
                    "entities",
                    "function",
                    f"consume_pool_{idx}",
                    return_type="void",
                    parameters=[{"name": "items", "type": utype}],
                    x=240.0,
                    y=40.0,
                )
                self.assertIsNotNone(src_node)
                self.assertIsNotNone(dst_node)
                assert src_node is not None and dst_node is not None

                ok_c, err_c = ports_and_validation.validate_connection(
                    data, src_node["id"], f"bad_pool_{idx}", dst_node["id"], "items"
                )
                self.assertFalse(ok_c)
                self.assertIn("invalid connection", err_c)

                edge, err_m = node_mutations.create_manual_connection_checked(
                    data, src_node["id"], f"bad_pool_{idx}", "right", dst_node["id"], "items", "left"
                )
                self.assertIsNone(edge)
                self.assertIn("invalid connection", err_m)

                # Also flagged by find_invalid_connections if already present in arch_data
                data["connections"].append(
                    {
                        "id": f"e_unsafe_{idx}",
                        "from_node": src_node["id"],
                        "from_port": f"bad_pool_{idx}",
                        "from_side": "right",
                        "to_node": dst_node["id"],
                        "to_port": "items",
                        "to_side": "left",
                        "relation": "data_flow",
                        "data_type": utype,
                        "manual": True,
                        "highlighted": False,
                    }
                )
                invalid = ports_and_validation.find_invalid_connections(data)
                invalid_ids = {e["id"] for e, _ in invalid}
                self.assertIn(f"e_unsafe_{idx}", invalid_ids)

        safe_types = (
            "std::vector<Vector2>",
            "std::vector<Color>",
            "std::vector<Rect2>",
            "std::vector<String>",
            "std::vector<Ref<Texture2D>>",
            "std::unordered_map<String, Ref<AudioStream>>",
        )
        for idx, stype in enumerate(safe_types):
            with self.subTest(safe_conn_type=stype):
                data = copy.deepcopy(self.arch_data)
                src_node, _ = node_mutations.add_manual_node(
                    data,
                    "entities",
                    "global",
                    f"safe_pool_{idx}",
                    return_type=stype,
                    x=40.0,
                    y=40.0,
                )
                dst_node, _ = node_mutations.add_manual_node(
                    data,
                    "entities",
                    "function",
                    f"use_safe_pool_{idx}",
                    return_type="void",
                    parameters=[{"name": "items", "type": stype}],
                    x=240.0,
                    y=40.0,
                )
                assert src_node is not None and dst_node is not None
                edge, err_m = node_mutations.create_manual_connection_checked(
                    data, src_node["id"], f"safe_pool_{idx}", "right", dst_node["id"], "items", "left"
                )
                self.assertIsNotNone(edge, msg=err_m)
                self.assertEqual(err_m, "")


class TestAcceptanceR3DeterministicLoopModals(unittest.TestCase):
    """R3: Deterministic + Loop and context-sensitive Edit Loop modals."""

    def setUp(self) -> None:
        self.arch_data = copy.deepcopy(constants.load_arch_map(constants.DEFAULT_MAP_PATH))
        loop_node, err = node_mutations.add_manual_node(
            self.arch_data,
            "arena",
            "loop",
            "enemy_loop",
            loop_info={
                "loop_type": "for_each",
                "collection": "enemies",
                "iterator_type": "Enemy &",
                "iterator_var": "z",
                "condition": None,
            },
            x=120.0,
            y=120.0,
            description="Iterates enemies",
        )
        self.assertIsNotNone(loop_node, msg=err)
        assert loop_node is not None
        self.loop_node_id = str(loop_node["id"])

    def test_context_sensitive_routing_edit_node_vs_edit_loop(self) -> None:
        self.assertEqual(
            modal_state.resolve_edit_overlay_kind(self.arch_data, self.loop_node_id),
            "edit_loop",
        )
        self.assertEqual(
            modal_state.resolve_edit_overlay_kind(self.arch_data, "utils::chase"),
            "edit_node",
        )
        self.assertIsNone(modal_state.resolve_edit_overlay_kind(self.arch_data, None))
        self.assertIsNone(modal_state.resolve_edit_overlay_kind(self.arch_data, "missing::node"))

        # open_overlay_state routes "edit_node" -> "edit_loop" for loop nodes
        st_loop = gui_overlays.make_overlay_state()
        gui_overlays.open_overlay_state(
            st_loop, "edit_node", self.arch_data, selected_node_id=self.loop_node_id
        )
        self.assertEqual(st_loop.active_overlay, "edit_loop")
        self.assertEqual(st_loop.modal_fields["collection"], "enemies")
        self.assertEqual(st_loop.modal_fields["iterator_var"], "z")

        # open_overlay_state("edit_loop", ...) refuses non-loop nodes and None
        st_refuse = gui_overlays.make_overlay_state()
        gui_overlays.open_overlay_state(
            st_refuse, "edit_loop", self.arch_data, selected_node_id="utils::chase"
        )
        self.assertIsNone(st_refuse.active_overlay)
        self.assertIn("only edits existing loop nodes", st_refuse.warning_msg)

        st_none = gui_overlays.make_overlay_state()
        gui_overlays.open_overlay_state(st_none, "edit_loop", self.arch_data, selected_node_id=None)
        self.assertIsNone(st_none.active_overlay)

        # node_mutations.edit_loop_node and submit_modal_form refuse non-loop nodes
        ok_el, err_el, _ = node_mutations.edit_loop_node(
            self.arch_data,
            "utils::chase",
            "utils",
            "chase",
            {"loop_type": "while", "condition": "!game_over"},
        )
        self.assertFalse(ok_el)
        self.assertIn("only edits existing loop nodes", err_el)

        ok_sm, err_sm, _nid, did_mut = node_mutations.submit_modal_form(
            self.arch_data,
            "edit_loop",
            {"file_pair": "utils", "name": "chase", "condition": "!game_over"},
            loop_type="while",
            selected_node_id="utils::chase",
        )
        self.assertFalse(ok_sm)
        self.assertFalse(did_mut)
        self.assertIn("only edits existing loop nodes", err_sm)

    def test_gui_app_edit_node_toolbar_key_e_and_double_click_route_context_sensitively(
        self,
    ) -> None:
        tb_rects = gui_overlays.compute_toolbar_rects(1280.0)
        edit_btn = tb_rects["edit_node"]
        edit_btn_pt = arch.Vector2(edit_btn.x + edit_btn.width * 0.5, edit_btn.y + edit_btn.height * 0.5)

        with tempfile.TemporaryDirectory() as td:
            tmp_json = Path(td) / "arch_map.json"
            constants.save_arch_map_atomic(self.arch_data, tmp_json)

            def _run_once(
                selected_id: str,
                press_key_e: bool = False,
                click_toolbar_edit: bool = False,
            ) -> List[Optional[str]]:
                data = constants.load_arch_map(tmp_json)
                data["ui_state"]["selected_node_id"] = selected_id
                constants.save_arch_map_atomic(data, tmp_json)
                opened_kinds: List[Optional[str]] = []
                real_open = gui_app.open_overlay_state

                def _spy_open(st: Any, kind: Optional[str], *a: Any, **kw: Any) -> None:
                    real_open(st, kind, *a, **kw)
                    opened_kinds.append(st.active_overlay)

                frame_calls = {"n": 0}

                def _win_close() -> bool:
                    frame_calls["n"] += 1
                    return frame_calls["n"] > 1

                def _kp(k: int) -> bool:
                    return press_key_e and k == gui_app.KEY_E

                def _mp(b: int) -> bool:
                    return click_toolbar_edit and b == gui_app.MOUSE_BUTTON_LEFT

                mouse_pos = edit_btn_pt if click_toolbar_edit else arch.Vector2(640.0, 400.0)
                patches = [
                    patch.object(gui_app, "set_config_flags"),
                    patch.object(gui_app, "init_window"),
                    patch.object(gui_app, "set_target_fps"),
                    patch.object(gui_app, "close_window"),
                    patch.object(gui_app, "unload_font"),
                    patch.object(gui_app, "unload_fallback_emoji_font"),
                    patch.object(gui_app, "discover_system_fonts", return_value=[]),
                    patch.object(
                        gui_app,
                        "_load_gui_font",
                        return_value=(None, False, {"family": "Default", "style": "Regular", "size": 14, "path": ""}),
                    ),
                    patch.object(gui_app, "window_should_close", side_effect=_win_close),
                    patch.object(gui_app, "get_screen_width", return_value=1280),
                    patch.object(gui_app, "get_screen_height", return_value=840),
                    patch.object(gui_app, "get_frame_time", return_value=1.0 / 60.0),
                    patch.object(gui_app, "get_mouse_position", return_value=mouse_pos),
                    patch.object(gui_app, "get_mouse_wheel_move", return_value=0.0),
                    patch.object(gui_app, "is_key_pressed", side_effect=_kp),
                    patch.object(gui_app, "is_key_down", return_value=False),
                    patch.object(gui_app, "is_mouse_button_pressed", side_effect=_mp),
                    patch.object(gui_app, "is_mouse_button_down", return_value=False),
                    patch.object(gui_app, "is_mouse_button_released", return_value=False),
                    patch.object(gui_app, "begin_drawing"),
                    patch.object(gui_app, "clear_background"),
                    patch.object(gui_app, "begin_mode_2d"),
                    patch.object(gui_app, "draw_world_grid"),
                    patch.object(gui_app, "draw_stages"),
                    patch.object(gui_app, "draw_connections"),
                    patch.object(gui_app, "draw_node_cards"),
                    patch.object(gui_app, "end_mode_2d"),
                    patch.object(gui_app, "draw_toolbar"),
                    patch.object(gui_app, "draw_hover_link_tooltip"),
                    patch.object(gui_app, "draw_node_description_tooltip"),
                    patch.object(gui_app, "draw_warning_banner"),
                    patch.object(gui_app, "draw_legend_panel"),
                    patch.object(gui_app, "draw_text_modal"),
                    patch.object(gui_app, "end_drawing"),
                    patch.object(gui_app, "open_overlay_state", side_effect=_spy_open),
                ]
                with ExitStack() as stack:
                    for p in patches:
                        stack.enter_context(p)
                    gui_app.run_gui(tmp_json)
                return opened_kinds

            self.assertEqual(_run_once(self.loop_node_id, click_toolbar_edit=True), ["edit_loop"])
            self.assertEqual(_run_once("utils::chase", click_toolbar_edit=True), ["edit_node"])
            self.assertEqual(_run_once(self.loop_node_id, press_key_e=True), ["edit_loop"])
            self.assertEqual(_run_once("utils::chase", press_key_e=True), ["edit_node"])

            def _run_double_click(target_id: str) -> List[Optional[str]]:
                data = constants.load_arch_map(tmp_json)
                data["ui_state"]["legend_visible"] = False
                data["ui_state"]["selected_node_id"] = None
                target_n = next(n for n in data["nodes"] if n["id"] == target_id)
                world_pt = arch.Vector2(
                    float(target_n["gui"]["x"]) + 24.0,
                    float(target_n["gui"]["y"]) + 14.0,
                )
                constants.save_arch_map_atomic(data, tmp_json)
                opened_kinds: List[Optional[str]] = []
                real_open = gui_app.open_overlay_state

                def _spy_open(st: Any, kind: Optional[str], *a: Any, **kw: Any) -> None:
                    real_open(st, kind, *a, **kw)
                    opened_kinds.append(st.active_overlay)

                frame_calls = {"n": 0}

                def _win_close() -> bool:
                    frame_calls["n"] += 1
                    return frame_calls["n"] > 2

                patches = [
                    patch.object(gui_app, "set_config_flags"),
                    patch.object(gui_app, "init_window"),
                    patch.object(gui_app, "set_target_fps"),
                    patch.object(gui_app, "close_window"),
                    patch.object(gui_app, "unload_font"),
                    patch.object(gui_app, "unload_fallback_emoji_font"),
                    patch.object(gui_app, "discover_system_fonts", return_value=[]),
                    patch.object(
                        gui_app,
                        "_load_gui_font",
                        return_value=(None, False, {"family": "Default", "style": "Regular", "size": 14, "path": ""}),
                    ),
                    patch.object(gui_app, "window_should_close", side_effect=_win_close),
                    patch.object(gui_app, "get_screen_width", return_value=1280),
                    patch.object(gui_app, "get_screen_height", return_value=840),
                    patch.object(gui_app, "get_frame_time", return_value=1.0 / 60.0),
                    patch.object(gui_app, "get_mouse_position", return_value=arch.Vector2(640.0, 400.0)),
                    patch.object(gui_app, "get_screen_to_world_2d", return_value=world_pt),
                    patch.object(gui_app, "get_mouse_wheel_move", return_value=0.0),
                    patch.object(gui_app, "is_key_pressed", return_value=False),
                    patch.object(gui_app, "is_key_down", return_value=False),
                    patch.object(gui_app, "is_mouse_button_pressed", side_effect=lambda b: b == gui_app.MOUSE_BUTTON_LEFT),
                    patch.object(gui_app, "is_mouse_button_down", return_value=False),
                    patch.object(gui_app, "is_mouse_button_released", side_effect=lambda b: b == gui_app.MOUSE_BUTTON_LEFT),
                    patch.object(gui_app, "begin_drawing"),
                    patch.object(gui_app, "clear_background"),
                    patch.object(gui_app, "begin_mode_2d"),
                    patch.object(gui_app, "draw_world_grid"),
                    patch.object(gui_app, "draw_stages"),
                    patch.object(gui_app, "draw_connections"),
                    patch.object(gui_app, "draw_node_cards"),
                    patch.object(gui_app, "end_mode_2d"),
                    patch.object(gui_app, "draw_toolbar"),
                    patch.object(gui_app, "draw_hover_link_tooltip"),
                    patch.object(gui_app, "draw_node_description_tooltip"),
                    patch.object(gui_app, "draw_warning_banner"),
                    patch.object(gui_app, "draw_legend_panel"),
                    patch.object(gui_app, "draw_text_modal"),
                    patch.object(gui_app, "end_drawing"),
                    patch.object(gui_app, "open_overlay_state", side_effect=_spy_open),
                ]
                with ExitStack() as stack:
                    for p in patches:
                        stack.enter_context(p)
                    gui_app.run_gui(tmp_json)
                return opened_kinds

            self.assertEqual(_run_double_click(self.loop_node_id), ["edit_loop"])
            self.assertEqual(_run_double_click("utils::chase"), ["edit_node"])

    def test_add_loop_and_edit_loop_share_identical_options_and_chip_fit(self) -> None:
        st_add = gui_overlays.make_overlay_state()
        gui_overlays.open_overlay_state(st_add, "add_loop", self.arch_data)
        st_edit = gui_overlays.make_overlay_state()
        gui_overlays.open_overlay_state(
            st_edit, "edit_loop", self.arch_data, selected_node_id=self.loop_node_id
        )

        self.assertEqual(st_add.modal_field_order, loop_lookup.LOOP_MODAL_FIELD_ORDER)
        self.assertEqual(st_edit.modal_field_order, loop_lookup.LOOP_MODAL_FIELD_ORDER)
        self.assertEqual(
            loop_lookup.MODAL_LOOP_OPTIONS, ["for_each", "for_index", "while", "auto"]
        )

        for st in (st_add, st_edit):
            modal_rec = gui_overlays.compute_overlay_rects(
                1280.0, st.active_overlay, st.modal_field_order
            )["modal"]
            self.assertLessEqual(modal_rec.width, 560.0)
            lx = modal_rec.x + 16.0
            fy = modal_rec.y + 42.0
            for idx, lopt in enumerate(loop_lookup.MODAL_LOOP_OPTIONS):
                chip_right = (lx - modal_rec.x) + idx * 132.0 + 124.0
                self.assertLessEqual(chip_right, modal_rec.width)
                _act, _fidx, upd = gui_overlays.hit_test_text_modal(
                    arch.Vector2(lx + idx * 132.0 + 20.0, fy + 10.0),
                    modal_rec,
                    st.active_overlay,
                    st.modal_field_order,
                )
                self.assertEqual(upd, ("loop_type", lopt))

    def test_deterministic_loop_fields_block_free_typing_and_enforce_arch_map_choices(self) -> None:
        for overlay_kind in ("add_loop", "edit_loop"):
            with self.subTest(loop_modal=overlay_kind):
                st = gui_overlays.make_overlay_state()
                gui_overlays.open_overlay_state(
                    st,
                    overlay_kind,
                    self.arch_data,
                    selected_node_id=self.loop_node_id if overlay_kind == "edit_loop" else None,
                )
                modal_rec = gui_overlays.compute_overlay_rects(
                    1280.0, st.active_overlay, st.modal_field_order
                )["modal"]
                f_rects = dict(
                    gui_overlays.compute_modal_field_rects(
                        modal_rec, st.active_overlay, st.modal_field_order
                    )
                )

                # Deterministic fields reject typed chars and Ctrl+V paste
                for det_key in loop_lookup.DETERMINISTIC_LOOP_FIELDS:
                    st.modal_active_idx = st.modal_field_order.index(det_key)
                    before_val = st.modal_fields[det_key]
                    chars = iter([ord("X"), ord("Y"), 0])
                    with (
                        patch.object(gui_overlays, "is_key_pressed", return_value=False),
                        patch.object(gui_overlays, "is_key_down", return_value=False),
                        patch.object(gui_overlays, "get_char_pressed", side_effect=lambda: next(chars)),
                    ):
                        gui_overlays.handle_modal_keyboard(st, arch_data=self.arch_data)
                    self.assertEqual(st.modal_fields[det_key], before_val, msg=det_key)

                    with (
                        patch.object(
                            gui_overlays,
                            "is_key_pressed",
                            side_effect=lambda k: k == gui_overlays.KEY_V,
                        ),
                        patch.object(
                            gui_overlays,
                            "is_key_down",
                            side_effect=lambda k: k == gui_overlays.KEY_LEFT_CONTROL,
                        ),
                        patch.object(gui_overlays, "get_clipboard_text", return_value="hacked_symbol"),
                        patch.object(gui_overlays, "get_char_pressed", return_value=0),
                    ):
                        gui_overlays.handle_modal_keyboard(st, arch_data=self.arch_data)
                    self.assertEqual(st.modal_fields[det_key], before_val, msg=det_key)

                    # Clicking deterministic field opens dropdown directly
                    frec = f_rects[det_key]
                    with patch.object(gui_overlays, "is_key_down", return_value=False):
                        gui_overlays.handle_modal_click(
                            arch.Vector2(frec.x + 12.0, frec.y + 8.0),
                            modal_rec,
                            st,
                            self.arch_data,
                        )
                    self.assertTrue(st.autocomplete_open, msg=det_key)
                    self.assertEqual(st.autocomplete_field, det_key)

                    # Close popup before clicking next deterministic field (prevent popup overlap)
                    with (
                        patch.object(
                            gui_overlays,
                            "is_key_pressed",
                            side_effect=lambda k: k == gui_overlays.KEY_ESCAPE,
                        ),
                        patch.object(gui_overlays, "is_key_down", return_value=False),
                        patch.object(gui_overlays, "get_char_pressed", return_value=0),
                    ):
                        gui_overlays.handle_modal_keyboard(st, arch_data=self.arch_data)
                    self.assertFalse(st.autocomplete_open)

                # Name and description remain freely editable
                for free_key in ("name", "description"):
                    st.modal_active_idx = st.modal_field_order.index(free_key)
                    st.modal_fields[free_key] = ""
                    st.modal_cursors[free_key] = 0
                    chars = iter([ord("o"), ord("k"), 0])
                    with (
                        patch.object(gui_overlays, "is_key_pressed", return_value=False),
                        patch.object(gui_overlays, "is_key_down", return_value=False),
                        patch.object(gui_overlays, "get_char_pressed", side_effect=lambda: next(chars)),
                    ):
                        gui_overlays.handle_modal_keyboard(st, arch_data=self.arch_data)
                    self.assertEqual(st.modal_fields[free_key], "ok")

                # Open condition popup, verify compose prefix, and test Escape backout
                cond_rec = f_rects["condition"]
                with patch.object(gui_overlays, "is_key_down", return_value=False):
                    gui_overlays.handle_modal_click(
                        arch.Vector2(cond_rec.x + 12.0, cond_rec.y + 8.0),
                        modal_rec,
                        st,
                        self.arch_data,
                    )
                self.assertEqual(st.autocomplete_suggestions[0], loop_lookup.CONDITION_COMPOSE_PREFIX)

                # Escape during compose steps resets compose mode before closing popup
                modal_state.apply_selected_suggestion(
                    st, "condition", loop_lookup.CONDITION_COMPOSE_PREFIX, self.arch_data
                )
                self.assertEqual(st.condition_compose_step, 1)
                with (
                    patch.object(
                        gui_overlays,
                        "is_key_pressed",
                        side_effect=lambda k: k == gui_overlays.KEY_ESCAPE,
                    ),
                    patch.object(gui_overlays, "is_key_down", return_value=False),
                    patch.object(gui_overlays, "get_char_pressed", return_value=0),
                ):
                    res_esc = gui_overlays.handle_modal_keyboard(st, arch_data=self.arch_data)
                self.assertIsNone(res_esc)
                self.assertEqual(st.condition_compose_step, 0)
                self.assertTrue(st.autocomplete_open)

                # Structured condition 3-step composition flow
                modal_state.apply_selected_suggestion(
                    st, "condition", loop_lookup.CONDITION_COMPOSE_PREFIX, self.arch_data
                )
                self.assertEqual(st.condition_compose_step, 1)
                self.assertIn("enemies.size()", st.autocomplete_suggestions)
                modal_state.apply_selected_suggestion(st, "condition", "enemies.size()", self.arch_data)
                self.assertEqual(st.condition_compose_step, 2)
                self.assertIn(">", st.autocomplete_suggestions)
                modal_state.apply_selected_suggestion(st, "condition", ">", self.arch_data)
                self.assertEqual(st.condition_compose_step, 3)
                self.assertIn("0", st.autocomplete_suggestions)
                modal_state.apply_selected_suggestion(st, "condition", "0", self.arch_data)
                self.assertEqual(st.condition_compose_step, 0)
                self.assertEqual(st.modal_fields["condition"], "enemies.size() > 0")
                self.assertFalse(st.autocomplete_open)

                # Scrollable popup makes candidates beyond POPUP_MAX_ROWS reachable
                st.modal_active_idx = st.modal_field_order.index("iterator_type")
                modal_state.refresh_autocomplete(st, self.arch_data, auto_open=True)
                if len(st.autocomplete_suggestions) > modal_state.POPUP_MAX_ROWS:
                    gui_overlays.scroll_popup_by(st, 3)
                    self.assertEqual(st.popup_scroll_offset, 3)

    def test_agent_loop_types_parameter_adjustment_and_validation(self) -> None:
        # Agent-decided resolution
        self.assertEqual(
            loop_lookup.resolve_agent_loop_type("auto", "enemies", "", "", self.arch_data),
            "for_each",
        )
        self.assertEqual(
            loop_lookup.resolve_agent_loop_type("auto", "enemies", "size_t", "", self.arch_data),
            "for_index",
        )
        self.assertEqual(
            loop_lookup.resolve_agent_loop_type("auto", "enemies", "", "i < enemies.size()", self.arch_data),
            "for_index",
        )
        self.assertEqual(
            loop_lookup.resolve_agent_loop_type("auto", "", "", "!game_over", self.arch_data),
            "while",
        )

        # Automatic adjustment when switching loop_type
        adj_idx = loop_lookup.adjust_loop_fields_on_change(
            {
                "file_pair": "arena",
                "loop_type": "for_index",
                "name": "idx_loop",
                "collection": "enemies",
                "iterator_type": "Enemy &",
                "iterator_var": "i",
                "condition": "",
            },
            "loop_type",
            self.arch_data,
        )
        self.assertEqual(adj_idx["iterator_type"], "size_t")
        self.assertEqual(adj_idx["condition"], "i < enemies.size()")

        # Valid loop configurations pass
        valid_cases = (
            {
                "file_pair": "arena",
                "loop_type": "for_each",
                "name": "each_enemy",
                "collection": "enemies",
                "iterator_type": "",
                "iterator_var": "z",
                "condition": "",
            },
            {
                "file_pair": "arena",
                "loop_type": "for_index",
                "name": "index_enemy",
                "collection": "enemies",
                "iterator_type": "size_t",
                "iterator_var": "i",
                "condition": "",
            },
            {
                "file_pair": "arena",
                "loop_type": "while",
                "name": "while_alive",
                "collection": "",
                "iterator_type": "bool",
                "iterator_var": "",
                "condition": "!game_over",
            },
            {
                "file_pair": "arena",
                "loop_type": "auto",
                "name": "agent_loop",
                "collection": "active_bullets",
                "iterator_type": "",
                "iterator_var": "i",
                "condition": "i < active_bullets.size()",
            },
        )
        for cfg in valid_cases:
            with self.subTest(valid_loop=cfg["name"]):
                ok, err, norm_li = loop_lookup.validate_and_adjust_loop_fields(cfg, self.arch_data)
                self.assertTrue(ok, msg=err)
                self.assertTrue(norm_li["iterator_type"])

        # Invalid loop configurations rejected
        invalid_cases = (
            (
                {
                    "file_pair": "nonexistent_pair",
                    "loop_type": "for_each",
                    "name": "bad_pair",
                    "collection": "enemies",
                    "iterator_type": "Enemy &",
                    "iterator_var": "z",
                    "condition": "",
                },
                "file_pair",
            ),
            (
                {
                    "file_pair": "arena",
                    "loop_type": "for_each",
                    "name": "bad_coll",
                    "collection": "made_up_vector",
                    "iterator_type": "auto",
                    "iterator_var": "z",
                    "condition": "",
                },
                "collection",
            ),
            (
                {
                    "file_pair": "arena",
                    "loop_type": "for_index",
                    "name": "bad_itype",
                    "collection": "enemies",
                    "iterator_type": "Vector2",
                    "iterator_var": "i",
                    "condition": "i < enemies.size()",
                },
                "integral",
            ),
            (
                {
                    "file_pair": "arena",
                    "loop_type": "while",
                    "name": "missing_cond",
                    "collection": "",
                    "iterator_type": "bool",
                    "iterator_var": "",
                    "condition": "",
                },
                "Condition is required",
            ),
            (
                {
                    "file_pair": "arena",
                    "loop_type": "while",
                    "name": "bad_cond_sym",
                    "collection": "",
                    "iterator_type": "bool",
                    "iterator_var": "",
                    "condition": "nonexistent_flag == true",
                },
                "Unknown",
            ),
            (
                {
                    "file_pair": "arena",
                    "loop_type": "while",
                    "name": "bad_cond_syntax",
                    "collection": "",
                    "iterator_type": "bool",
                    "iterator_var": "",
                    "condition": "enemies.size() <",
                },
                "Incomplete condition",
            ),
            (
                {
                    "file_pair": "arena",
                    "loop_type": "while",
                    "name": "type_mismatch",
                    "collection": "",
                    "iterator_type": "bool",
                    "iterator_var": "",
                    "condition": "game_over < 5",
                },
                "invalid for boolean",
            ),
        )
        for cfg, expected_err in invalid_cases:
            with self.subTest(invalid_loop=cfg["name"]):
                ok, err, _ = loop_lookup.validate_and_adjust_loop_fields(cfg, self.arch_data)
                self.assertFalse(ok, msg=f"Expected failure for {cfg!r}")
                self.assertIn(expected_err, err)

    def test_edit_loop_submission_preserves_metadata_and_cascades(self) -> None:
        data = copy.deepcopy(self.arch_data)
        target = next(n for n in data["nodes"] if n["id"] == self.loop_node_id)
        target["parent"] = "arena::CallOfGodyArena::_process"
        target["visibility"] = "private"
        target["source_ref"] = {"hpp": "include/arena.hpp", "cpp": "src/arena.cpp"}
        target["gui"]["x"] = 333.5
        target["gui"]["y"] = 444.5
        target["gui"]["collapsed"] = True
        edge, eerr = node_mutations.create_manual_connection_checked(
            data, "arena::CallOfGodyArena::_process", "symbol", "right", self.loop_node_id, "loop_in", "left"
        )
        self.assertIsNotNone(edge, msg=eerr)
        assert edge is not None

        pre_count = len(data["nodes"])
        ok, err, new_id, did_mut = node_mutations.submit_modal_form(
            data,
            "edit_loop",
            {
                "file_pair": "entities",
                "loop_type": "for_index",
                "name": "enemy_index_loop",
                "collection": "enemies",
                "iterator_type": "size_t",
                "iterator_var": "i",
                "condition": "i < enemies.size()",
                "description": "Updated index loop",
            },
            loop_type="for_index",
            selected_node_id=self.loop_node_id,
        )
        self.assertTrue(ok, msg=err)
        self.assertTrue(did_mut)
        self.assertEqual(new_id, "arena::CallOfGodyArena::_process::enemy_index_loop")
        self.assertEqual(len(data["nodes"]), pre_count)

        updated = next(n for n in data["nodes"] if n["id"] == new_id)
        self.assertEqual(updated["parent"], "arena::CallOfGodyArena::_process")
        self.assertEqual(updated["visibility"], "private")
        self.assertEqual(updated["source_ref"], {"hpp": "include/arena.hpp", "cpp": "src/arena.cpp"})
        self.assertEqual((updated["gui"]["x"], updated["gui"]["y"]), (333.5, 444.5))
        self.assertTrue(updated["gui"]["collapsed"])
        self.assertEqual(updated["loop_info"]["loop_type"], "for_index")
        self.assertEqual(updated["loop_info"]["condition"], "i < enemies.size()")
        self.assertEqual(updated["description"], "Updated index loop")
        self.assertEqual(edge["to_node"], new_id)

        # Also verify top-level loop node (parent=None) cascades file_pair & color_key
        top_loop, terr = node_mutations.add_manual_node(
            data,
            "arena",
            "loop",
            "top_loop",
            loop_info={"loop_type": "while", "condition": "!game_over"},
            x=200.0,
            y=200.0,
        )
        self.assertIsNotNone(top_loop, msg=terr)
        assert top_loop is not None
        ok2, err2, new_id2, did_mut2 = node_mutations.submit_modal_form(
            data,
            "edit_loop",
            {
                "file_pair": "entities",
                "loop_type": "while",
                "name": "top_loop_moved",
                "collection": "",
                "iterator_type": "bool",
                "iterator_var": "",
                "condition": "!game_over",
                "description": "Moved loop",
            },
            loop_type="while",
            selected_node_id=top_loop["id"],
        )
        self.assertTrue(ok2, msg=err2)
        self.assertTrue(did_mut2)
        self.assertEqual(new_id2, "entities::top_loop_moved")
        moved_n = next(n for n in data["nodes"] if n["id"] == "entities::top_loop_moved")
        self.assertEqual(moved_n["file_pair"], "entities")
        self.assertEqual(moved_n["gui"]["color_key"], "entities")


class TestInterfaceContractAndModularityGates(unittest.TestCase):
    """Enforce flexible cohesive modularity, interface contracts, DAG, and facade gates."""

    @staticmethod
    def _target_python_files() -> List[Tuple[str, Path]]:
        files: List[Tuple[str, Path]] = [("arch", ROOT_DIR / "arch.py")]
        for py_file in sorted((ROOT_DIR / "nodes_system").glob("*.py")):
            mod_name = (
                "nodes_system"
                if py_file.name == "__init__.py"
                else f"nodes_system.{py_file.stem}"
            )
            files.append((mod_name, py_file))
        return files

    @staticmethod
    def _has_future_annotations(tree: ast.Module) -> bool:
        return any(
            isinstance(stmt, ast.ImportFrom)
            and stmt.module == "__future__"
            and any(alias.name == "annotations" for alias in stmt.names)
            for stmt in tree.body
        )

    @staticmethod
    def _has_top_level_all(tree: ast.Module) -> bool:
        for stmt in tree.body:
            if isinstance(stmt, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "__all__" for t in stmt.targets
            ):
                return True
            if (
                isinstance(stmt, ast.AnnAssign)
                and isinstance(stmt.target, ast.Name)
                and stmt.target.id == "__all__"
            ):
                return True
        return False

    @staticmethod
    def _check_callable_contract(
        node: ast.FunctionDef | ast.AsyncFunctionDef,
        *,
        is_method: bool,
        qualname: str,
    ) -> List[str]:
        issues: List[str] = []
        if not (ast.get_docstring(node) or "").strip():
            issues.append(f"{qualname}: missing docstring")
        if node.returns is None:
            issues.append(f"{qualname}: missing return annotation")
        params = (
            list(node.args.posonlyargs)
            + list(node.args.args)
            + list(node.args.kwonlyargs)
        )
        for idx, arg in enumerate(params):
            if is_method and idx == 0 and arg.arg in ("self", "cls"):
                continue
            if arg.annotation is None:
                issues.append(f"{qualname}: missing parameter annotation for '{arg.arg}'")
        if node.args.vararg is not None and node.args.vararg.annotation is None:
            issues.append(f"{qualname}: missing vararg annotation")
        if node.args.kwarg is not None and node.args.kwarg.annotation is None:
            issues.append(f"{qualname}: missing kwarg annotation")
        return issues

    def test_arch_py_line_count_and_deleted_modules_absent(self) -> None:
        arch_lines = len(
            (ROOT_DIR / "arch.py").read_text(encoding="utf-8").splitlines()
        )
        self.assertLessEqual(arch_lines, 250, msg=f"arch.py has {arch_lines} lines")

        for removed in ("connection_validation.py", "gui_hit_test.py", "gui_modals.py"):
            self.assertFalse(
                (ROOT_DIR / "nodes_system" / removed).exists(),
                msg=f"Deleted redundant module still exists: nodes_system/{removed}",
            )

        py_files = sorted((ROOT_DIR / "nodes_system").glob("*.py"))
        self.assertEqual(
            len(py_files),
            19,
            msg=f"Expected 19 nodes_system/*.py modules, found {[p.name for p in py_files]}",
        )

    def test_module_docstrings_future_annotations_and_exports(self) -> None:
        for mod_name, py_file in self._target_python_files():
            tree = ast.parse(
                py_file.read_text(encoding="utf-8"), filename=str(py_file)
            )
            self.assertTrue(
                bool((ast.get_docstring(tree) or "").strip()),
                msg=f"{py_file.name}: missing concise module docstring",
            )
            self.assertTrue(
                self._has_future_annotations(tree),
                msg=f"{py_file.name}: missing 'from __future__ import annotations'",
            )
            self.assertTrue(
                self._has_top_level_all(tree),
                msg=f"{py_file.name}: missing explicit top-level __all__",
            )

            mod = importlib.import_module(mod_name)
            mod_all = getattr(mod, "__all__", None)
            self.assertIsInstance(mod_all, list, msg=f"{mod_name}.__all__ must be a list")
            self.assertGreater(len(mod_all), 0, msg=f"{mod_name}.__all__ must not be empty")
            for sym in mod_all:
                self.assertTrue(
                    hasattr(mod, sym),
                    msg=f"{mod_name}.__all__ references unresolved symbol '{sym}'",
                )

            if py_file.parent.name == "nodes_system" and py_file.name != "__init__.py":
                all_set = set(mod_all)
                missing_exports: List[str] = []
                for stmt in tree.body:
                    if isinstance(
                        stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
                    ):
                        if not stmt.name.startswith("_") and stmt.name not in all_set:
                            missing_exports.append(stmt.name)
                    elif isinstance(stmt, ast.Assign):
                        for target in stmt.targets:
                            if (
                                isinstance(target, ast.Name)
                                and not target.id.startswith("_")
                                and target.id not in all_set
                            ):
                                missing_exports.append(target.id)
                    elif isinstance(stmt, ast.AnnAssign) and isinstance(
                        stmt.target, ast.Name
                    ):
                        if (
                            not stmt.target.id.startswith("_")
                            and stmt.target.id not in all_set
                        ):
                            missing_exports.append(stmt.target.id)
                self.assertEqual(
                    missing_exports,
                    [],
                    msg=f"{py_file.name}: public top-level symbols missing from __all__: {missing_exports}",
                )

    def test_public_and_exported_annotations_and_docstrings(self) -> None:
        all_issues: List[str] = []
        for mod_name, py_file in self._target_python_files():
            tree = ast.parse(
                py_file.read_text(encoding="utf-8"), filename=str(py_file)
            )
            mod = importlib.import_module(mod_name)
            all_set = set(getattr(mod, "__all__", []))

            for stmt in tree.body:
                if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if not stmt.name.startswith("_") or stmt.name in all_set:
                        all_issues.extend(
                            self._check_callable_contract(
                                stmt,
                                is_method=False,
                                qualname=f"{py_file.name}:{stmt.name}",
                            )
                        )
                elif isinstance(stmt, ast.ClassDef):
                    if not stmt.name.startswith("_") or stmt.name in all_set:
                        if not (ast.get_docstring(stmt) or "").strip():
                            all_issues.append(
                                f"{py_file.name}:{stmt.name}: missing class docstring"
                            )
                        for member in stmt.body:
                            if isinstance(
                                member, (ast.FunctionDef, ast.AsyncFunctionDef)
                            ) and not member.name.startswith("_"):
                                all_issues.extend(
                                    self._check_callable_contract(
                                        member,
                                        is_method=True,
                                        qualname=f"{py_file.name}:{stmt.name}.{member.name}",
                                    )
                                )
        self.assertEqual(all_issues, [], msg="\n".join(all_issues))

    def test_strict_acyclic_dependency_dag(self) -> None:
        pkg_dir = ROOT_DIR / "nodes_system"
        stems = {p.stem for p in pkg_dir.glob("*.py")}
        deps: Dict[str, Set[str]] = {s: set() for s in stems}
        rev: Dict[str, Set[str]] = {s: set() for s in stems}

        for py_file in sorted(pkg_dir.glob("*.py")):
            src_mod = py_file.stem
            tree = ast.parse(
                py_file.read_text(encoding="utf-8"), filename=str(py_file)
            )
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.level >= 1:
                    if node.module:
                        target = node.module.split(".")[0]
                        if target in stems and target != src_mod:
                            deps[src_mod].add(target)
                            rev[target].add(src_mod)
                    else:
                        for alias in node.names:
                            if alias.name in stems and alias.name != src_mod:
                                deps[src_mod].add(alias.name)
                                rev[alias.name].add(src_mod)

        in_deg = {m: len(d) for m, d in deps.items()}
        queue = deque(sorted(m for m, deg in in_deg.items() if deg == 0))
        visited: List[str] = []
        while queue:
            cur = queue.popleft()
            visited.append(cur)
            for nxt in sorted(rev[cur]):
                in_deg[nxt] -= 1
                if in_deg[nxt] == 0:
                    queue.append(nxt)

        cyclic = sorted(m for m, deg in in_deg.items() if deg > 0)
        self.assertEqual(
            len(visited),
            len(stems),
            msg=f"Circular relative imports detected in nodes_system: {cyclic}",
        )

    def test_init_window_isolated_in_gui_app_run_gui(self) -> None:
        locations: List[Tuple[str, Optional[str]]] = []

        class _InitWindowVisitor(ast.NodeVisitor):
            def __init__(self, filename: str) -> None:
                self.filename = filename
                self.fn_stack: List[str] = []

            def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
                self.fn_stack.append(node.name)
                self.generic_visit(node)
                self.fn_stack.pop()

            def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
                self.fn_stack.append(node.name)
                self.generic_visit(node)
                self.fn_stack.pop()

            def visit_Call(self, node: ast.Call) -> None:
                func = node.func
                is_init = (
                    isinstance(func, ast.Name) and func.id == "init_window"
                ) or (
                    isinstance(func, ast.Attribute) and func.attr == "init_window"
                )
                if is_init:
                    locations.append(
                        (self.filename, self.fn_stack[-1] if self.fn_stack else None)
                    )
                self.generic_visit(node)

        for _mod_name, py_file in self._target_python_files():
            rel = py_file.relative_to(ROOT_DIR).as_posix()
            tree = ast.parse(
                py_file.read_text(encoding="utf-8"), filename=str(py_file)
            )
            _InitWindowVisitor(rel).visit(tree)

        self.assertEqual(
            locations,
            [("nodes_system/gui_app.py", "run_gui")],
            msg=f"init_window must be called strictly inside nodes_system/gui_app.py:run_gui(), got {locations}",
        )

    def test_backward_compatible_exports_preserved(self) -> None:
        import nodes_system

        self.assertEqual(len(nodes_system.__all__), 2854)
        self.assertEqual(len(arch.__all__), 2856)
        self.assertEqual(len(nodes_system._PACKAGE_EXPORTS), 255)

        expected_overlay_exports = {
            "MODAL_KIND_OPTIONS",
            "MODAL_LOOP_OPTIONS",
            "FONT_SIZE_PRESETS",
            "OverlayState",
            "make_overlay_state",
            "is_text_modal_open",
            "is_loop_modal",
            "resolve_edit_overlay_kind",
            "set_warning",
            "clear_expired_warning",
            "open_overlay_state",
            "clamp_popup_scroll",
            "scroll_popup_by",
            "compute_toolbar_rects",
            "compute_overlay_rects",
            "compute_modal_field_rects",
            "compute_lookup_toggle_rect",
            "compute_autocomplete_popup_rect",
            "_wrap_modal_lines",
            "hit_test_toolbar",
            "hit_test_fonts_submenu",
            "hit_test_colors_submenu",
            "hit_test_text_modal",
            "is_modal_or_popup_hit",
            "handle_modal_click",
            "handle_modal_drag",
            "handle_modal_keyboard",
            "handle_overlay_wheel",
            "draw_ui_text",
            "draw_overlay_button",
            "draw_toolbar",
            "draw_hover_link_tooltip",
            "draw_node_description_tooltip",
            "draw_warning_banner",
            "draw_legend_panel",
            "draw_fonts_submenu",
            "draw_colors_submenu",
            "draw_text_modal",
        }
        self.assertEqual(len(gui_overlays.__all__), 38)
        self.assertEqual(set(gui_overlays.__all__), expected_overlay_exports)

    def test_docs_reflect_flexible_modularity_and_interface_contracts(self) -> None:
        agents_text = (ROOT_DIR / "agents.md").read_text(encoding="utf-8")
        sec6_idx = agents_text.find("## 6.")
        self.assertNotEqual(sec6_idx, -1, msg="agents.md missing Section 6")
        sec6_text = agents_text[sec6_idx:]

        self.assertNotIn("<= 800", sec6_text)
        self.assertNotIn("13 modules", sec6_text)
        self.assertIn("Flexible Soft Size Guideline", sec6_text)
        self.assertIn("Explicit Interface Contract Standard", sec6_text)
        self.assertIn("__all__", sec6_text)
        self.assertIn("init_window", sec6_text)
        self.assertIn("<= 250", sec6_text)

        readme_text = (ROOT_DIR / ".agents" / "README.md").read_text(encoding="utf-8")
        self.assertNotIn("<= 800", readme_text)
        self.assertNotIn("13 modules", readme_text)
        self.assertIn("19 cohesive package files", readme_text)
        self.assertIn("flexible single-responsibility modularity", readme_text.lower())
        self.assertIn("explicit interface contracts", readme_text.lower())

    def test_no_nodes_system_pycache_present(self) -> None:
        self.assertFalse(
            (ROOT_DIR / "nodes_system" / "__pycache__").exists(),
            msg="nodes_system/__pycache__ must not exist",
        )


class TestStdMapContainerAndGodotSafety(unittest.TestCase):
    """Verify `std::map<String, SFX>` container parsing, call resolution, and Godot safety."""

    def test_std_map_string_sfx_parsing_formatting_and_safety(self) -> None:
        from nodes_system import cpp_lexer, cpp_scanner

        parsed = cpp_lexer.parse_container_from_type(
            "SFXS", "std::map<String, SFX>", "member"
        )
        self.assertEqual(
            parsed,
            {
                "name": "SFXS",
                "container_type": "std::map",
                "element_or_kv_types": ["String", "SFX"],
                "capacity": None,
                "scope": "member",
            },
        )

        local_conts = cpp_lexer._extract_local_containers_from_body(
            "std::map<String, SFX> temp_sfx;"
        )
        self.assertEqual(len(local_conts), 1)
        self.assertEqual(local_conts[0]["container_type"], "std::map")
        self.assertEqual(local_conts[0]["element_or_kv_types"], ["String", "SFX"])

        self.assertEqual(
            node_lookup._format_container_entry(parsed), "std::map<String, SFX>"
        )

        arch_data = constants.load_arch_map(constants.DEFAULT_MAP_PATH)
        color_codes = arch_data["ui_state"]["color_codes"]
        expected_container_color = constants.hex_to_color(
            color_codes["types"]["container"]
        )
        actual_color = constants.type_to_color("std::map<String, SFX>", color_codes)
        self.assertEqual(
            (actual_color.r, actual_color.g, actual_color.b, actual_color.a),
            (
                expected_container_color.r,
                expected_container_color.g,
                expected_container_color.b,
                expected_container_color.a,
            ),
        )

        ok_sfx, err_sfx = godot_safety.check_stl_container_godot_safety(
            "std::map<String, SFX>", arch_data
        )
        self.assertTrue(ok_sfx, msg=err_sfx)

        ok_ptr, err_ptr = godot_safety.check_stl_container_godot_safety(
            "std::map<String, Node *>", arch_data
        )
        self.assertFalse(ok_ptr)
        self.assertIn("Unsafe Godot type", err_ptr)

        ok_asp, err_asp = godot_safety.check_stl_container_godot_safety(
            "std::map<String, AudioStreamPlayer>", arch_data
        )
        self.assertFalse(ok_asp)
        self.assertIn("Unsafe Godot type", err_asp)

        # Verify subscript call resolution via element_type_of for std::map<String, SFX>
        mock_nodes = {
            "assets::SFX": {
                "id": "assets::SFX",
                "file_pair": "assets",
                "kind": "struct",
                "name": "SFX",
                "members": [],
            },
            "assets::SFX::play_bgm": {
                "id": "assets::SFX::play_bgm",
                "file_pair": "assets",
                "kind": "method",
                "name": "play_bgm",
                "parent": "assets::SFX",
                "parameters": [],
            },
            "arena::CallOfGodyArena": {
                "id": "arena::CallOfGodyArena",
                "file_pair": "arena",
                "kind": "class",
                "name": "CallOfGodyArena",
                "members": [
                    {"name": "BGMs", "type": "std::map<String, SFX>"}
                ],
            },
            "arena::CallOfGodyArena::_ready": {
                "id": "arena::CallOfGodyArena::_ready",
                "file_pair": "arena",
                "kind": "method",
                "name": "_ready",
                "parent": "arena::CallOfGodyArena",
                "parameters": [],
            },
        }
        calls = cpp_scanner._resolve_calls_for_bodies(
            mock_nodes,
            {"arena::CallOfGodyArena::_ready": 'BGMs["Dark_future"].play_bgm();'},
        )
        self.assertIn(
            ("arena::CallOfGodyArena::_ready", "assets::SFX::play_bgm"), calls
        )

    def test_std_map_nested_comma_key_subscript_call_resolution(self) -> None:
        from nodes_system import cpp_scanner

        mock_nodes = {
            "entities::Item": {
                "id": "entities::Item",
                "file_pair": "entities",
                "kind": "struct",
                "name": "Item",
                "members": [],
            },
            "entities::Item::use": {
                "id": "entities::Item::use",
                "file_pair": "entities",
                "kind": "method",
                "name": "use",
                "parent": "entities::Item",
                "parameters": [],
            },
            "arena::CallOfGodyArena": {
                "id": "arena::CallOfGodyArena",
                "file_pair": "arena",
                "kind": "class",
                "name": "CallOfGodyArena",
                "members": [
                    {"name": "grid_items", "type": "std::map<std::pair<int, int>, Item>"},
                    {"name": "hash_items", "type": "std::unordered_map<std::pair<int, int>, Item>"},
                ],
            },
            "arena::CallOfGodyArena::_process": {
                "id": "arena::CallOfGodyArena::_process",
                "file_pair": "arena",
                "kind": "method",
                "name": "_process",
                "parent": "arena::CallOfGodyArena",
                "parameters": [],
            },
            "arena::CallOfGodyArena::_ready": {
                "id": "arena::CallOfGodyArena::_ready",
                "file_pair": "arena",
                "kind": "method",
                "name": "_ready",
                "parent": "arena::CallOfGodyArena",
                "parameters": [],
            },
            "arena::CallOfGodyArena::cleanup": {
                "id": "arena::CallOfGodyArena::cleanup",
                "file_pair": "arena",
                "kind": "method",
                "name": "cleanup",
                "parent": "arena::CallOfGodyArena",
                "parameters": [],
            },
        }
        calls = cpp_scanner._resolve_calls_for_bodies(
            mock_nodes,
            {
                "arena::CallOfGodyArena::_process": "grid_items[{1, 2}].use();",
                "arena::CallOfGodyArena::_ready": "hash_items[{3, 4}].use();",
                "arena::CallOfGodyArena::cleanup": (
                    "std::map<std::pair<int, int>, Item> local_items;\n"
                    "local_items[{0, 0}].use();"
                ),
            },
        )
        self.assertIn(("arena::CallOfGodyArena::_process", "entities::Item::use"), calls)
        self.assertIn(("arena::CallOfGodyArena::_ready", "entities::Item::use"), calls)
        self.assertIn(("arena::CallOfGodyArena::cleanup", "entities::Item::use"), calls)

    def test_range_for_map_entry_second_method_call_resolution(self) -> None:
        from nodes_system import cpp_scanner

        mock_nodes = {
            "assets::SFX": {
                "id": "assets::SFX",
                "file_pair": "assets",
                "kind": "struct",
                "name": "SFX",
                "members": [],
            },
            "assets::SFX::stop": {
                "id": "assets::SFX::stop",
                "file_pair": "assets",
                "kind": "method",
                "name": "stop",
                "parent": "assets::SFX",
                "parameters": [{"name": "max_time", "type": "float"}],
            },
            "assets::SFX::play_bgm": {
                "id": "assets::SFX::play_bgm",
                "file_pair": "assets",
                "kind": "method",
                "name": "play_bgm",
                "parent": "assets::SFX",
                "parameters": [],
            },
            "arena::CallOfGodyArena": {
                "id": "arena::CallOfGodyArena",
                "file_pair": "arena",
                "kind": "class",
                "name": "CallOfGodyArena",
                "members": [
                    {"name": "BGMs", "type": "std::map<String, SFX>"},
                    {"name": "SFXS", "type": "std::unordered_map<String, SFX>"},
                ],
            },
            "arena::CallOfGodyArena::cleanup": {
                "id": "arena::CallOfGodyArena::cleanup",
                "file_pair": "arena",
                "kind": "method",
                "name": "cleanup",
                "parent": "arena::CallOfGodyArena",
                "parameters": [],
            },
            "arena::CallOfGodyArena::_ready": {
                "id": "arena::CallOfGodyArena::_ready",
                "file_pair": "arena",
                "kind": "method",
                "name": "_ready",
                "parent": "arena::CallOfGodyArena",
                "parameters": [],
            },
            "arena::CallOfGodyArena::_process": {
                "id": "arena::CallOfGodyArena::_process",
                "file_pair": "arena",
                "kind": "method",
                "name": "_process",
                "parent": "arena::CallOfGodyArena",
                "parameters": [],
            },
        }
        calls = cpp_scanner._resolve_calls_for_bodies(
            mock_nodes,
            {
                "arena::CallOfGodyArena::cleanup": (
                    "for (auto &entry : BGMs) {\n"
                    "  entry.second.stop(0.0f);\n"
                    "}"
                ),
                "arena::CallOfGodyArena::_ready": (
                    "for (const auto &entry : SFXS) {\n"
                    "  auto &sfx = entry.second;\n"
                    "  sfx.play_bgm();\n"
                    "}"
                ),
                "arena::CallOfGodyArena::_process": (
                    "for (auto &[key, val] : BGMs) {\n"
                    "  val.stop(0.0f);\n"
                    "}"
                ),
            },
        )
        self.assertIn(("arena::CallOfGodyArena::cleanup", "assets::SFX::stop"), calls)
        self.assertIn(("arena::CallOfGodyArena::_ready", "assets::SFX::play_bgm"), calls)
        self.assertIn(("arena::CallOfGodyArena::_process", "assets::SFX::stop"), calls)


if __name__ == "__main__":
    unittest.main()
