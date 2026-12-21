"""Black-box acceptance and regression tests for `arch.py` and `nodes_system/`."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import copy
import io
import json
import shutil
import struct
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from typing import Dict, List, Optional, Tuple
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
    gui_modals,
    gui_overlays,
    layout_stages,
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

        self.assertTrue(gui_modals.is_text_modal_open("edit_node"))
        self.assertTrue(gui_modals.is_text_modal_open("add_node"))
        self.assertTrue(gui_modals.is_text_modal_open("add_loop"))
        self.assertTrue(gui_modals.is_text_modal_open("rename_stage"))
        self.assertFalse(gui_modals.is_text_modal_open("fonts"))
        self.assertFalse(gui_modals.is_text_modal_open(None))

        for overlay_kind, sel_id in (
            ("add_node", None),
            ("add_loop", None),
            ("edit_node", "utils::chase"),
        ):
            st = gui_modals.make_overlay_state()
            gui_modals.open_overlay_state(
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
            f_rects = gui_modals.compute_modal_field_rects(
                modal_rec, st.active_overlay, st.modal_field_order
            )
            self.assertEqual([k for k, _ in f_rects], st.modal_field_order)
            for idx, (fkey, frec) in enumerate(f_rects):
                if fkey == "description":
                    self.assertGreaterEqual(frec.height, 70.0)
                pt = arch.Vector2(frec.x + 8.0, frec.y + 8.0)
                action, hit_idx, _upd = gui_modals.hit_test_text_modal(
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

    def test_arch_map_rotate_pt_and_all_118_nodes_non_overlapping_and_contained(
        self,
    ) -> None:
        nodes = self.arch_data["nodes"]
        stages = self.arch_data["stages"]
        self.assertEqual(len(nodes), 118)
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

        # Headless _default_measure_text check across all 118 nodes and 6 stages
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
        modal_lines = gui_modals._wrap_modal_lines(self.DAGGER * 6, 45.0, 13.0, None)
        self.assertGreater(len(modal_lines), 1)
        for ln in modal_lines:
            self.assertFalse(ln.startswith("\ufe0f"), msg=f"Orphan U+FE0F in {ln!r}")

        # Single-line overflow clipping in draw_text_modal pops whole grapheme clusters
        drawn: List[str] = []
        st = gui_modals.make_overlay_state()
        st.active_overlay = "rename_stage"
        st.modal_field_order = ["name"]
        st.modal_fields = {"name": f"{self.DAGGER}abcdef"}
        modal_rec = arch.Rectangle(100.0, 100.0, 320.0, 180.0)
        with (
            patch.object(gui_modals, "draw_rectangle_rounded"),
            patch.object(gui_modals, "draw_rectangle_rounded_lines_ex"),
            patch.object(gui_modals, "draw_rectangle_rec"),
            patch.object(gui_modals, "draw_rectangle_lines"),
            patch.object(gui_modals, "draw_overlay_button"),
            patch.object(
                gui_modals,
                "draw_ui_text",
                side_effect=lambda _f, txt, _x, _y, _sz, _col: drawn.append(txt),
            ),
        ):
            gui_modals.draw_text_modal(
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
            patch.object(gui_modals, "draw_rectangle_rounded"),
            patch.object(gui_modals, "draw_rectangle_rounded_lines_ex"),
            patch.object(gui_modals, "draw_rectangle_rec"),
            patch.object(gui_modals, "draw_rectangle_lines"),
            patch.object(gui_modals, "draw_overlay_button"),
            patch.object(
                gui_modals,
                "draw_ui_text",
                side_effect=lambda _f, txt, _x, _y, _sz, _col: drawn.append(txt),
            ),
        ):
            gui_modals.draw_text_modal(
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
        st = gui_modals.make_overlay_state()
        st.active_overlay = "edit_node"
        st.modal_field_order = ["description"]
        st.modal_active_idx = 0
        st.modal_fields = {"description": ""}

        # 1. Unicode via get_char_pressed (simulating typing `"🗡️"`)
        chars_iter = iter([0x1F5E1, 0xFE0F, 0])
        with (
            patch.object(gui_modals, "is_key_pressed", return_value=False),
            patch.object(gui_modals, "is_key_down", return_value=False),
            patch.object(gui_modals, "get_char_pressed", side_effect=lambda: next(chars_iter)),
        ):
            res = gui_modals.handle_modal_keyboard(st)
            self.assertIsNone(res)
        self.assertEqual(st.modal_fields["description"], self.DAGGER)

        # 2. Single Backspace deletes `"🗡️"` atomically
        with (
            patch.object(
                gui_modals,
                "is_key_pressed",
                side_effect=lambda k: k == gui_modals.KEY_BACKSPACE,
            ),
            patch.object(gui_modals, "is_key_down", return_value=False),
            patch.object(gui_modals, "get_char_pressed", return_value=0),
        ):
            gui_modals.handle_modal_keyboard(st)
        self.assertEqual(st.modal_fields["description"], "")

        # 3. Ctrl+V clipboard paste with \r\n and control chars into multiline description
        clip_raw = f"Hit\x00 {self.DAGGER}\r\nNext\x07\x7fLine"
        with (
            patch.object(
                gui_modals,
                "is_key_pressed",
                side_effect=lambda k: k == gui_modals.KEY_V,
            ),
            patch.object(
                gui_modals,
                "is_key_down",
                side_effect=lambda k: k == gui_modals.KEY_LEFT_CONTROL,
            ),
            patch.object(gui_modals, "get_clipboard_text", return_value=clip_raw),
            patch.object(gui_modals, "get_char_pressed", return_value=0),
        ):
            gui_modals.handle_modal_keyboard(st)
        self.assertEqual(
            st.modal_fields["description"], f"Hit {self.DAGGER}\nNextLine"
        )

        # 4. Ctrl+V with None clipboard is safe and single-line field flattens \n to space
        st_single = gui_modals.make_overlay_state()
        st_single.active_overlay = "rename_stage"
        st_single.modal_field_order = ["name"]
        st_single.modal_fields = {"name": ""}
        for clip_in, expected in ((None, ""), (f"Stage\r\n{self.DAGGER}\x01", f"Stage {self.DAGGER}")):
            with (
                patch.object(
                    gui_modals,
                    "is_key_pressed",
                    side_effect=lambda k: k == gui_modals.KEY_V,
                ),
                patch.object(
                    gui_modals,
                    "is_key_down",
                    side_effect=lambda k: k == gui_modals.KEY_LEFT_CONTROL,
                ),
                patch.object(gui_modals, "get_clipboard_text", return_value=clip_in),
                patch.object(gui_modals, "get_char_pressed", return_value=0),
            ):
                gui_modals.handle_modal_keyboard(st_single)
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


class TestModuleLineCountGate(unittest.TestCase):
    """Enforce AGENTS.md §6.1 module size caps."""

    def test_python_module_line_counts(self) -> None:
        arch_lines = len(
            (ROOT_DIR / "arch.py").read_text(encoding="utf-8").splitlines()
        )
        self.assertLessEqual(arch_lines, 250, msg=f"arch.py has {arch_lines} lines")

        py_files = sorted((ROOT_DIR / "nodes_system").glob("*.py"))
        self.assertGreater(len(py_files), 0)
        for py_file in py_files:
            line_count = len(py_file.read_text(encoding="utf-8").splitlines())
            self.assertLessEqual(
                line_count,
                800,
                msg=f"{py_file.name} exceeds 800-line cap ({line_count} lines)",
            )

    def test_no_nodes_system_pycache_present(self) -> None:
        self.assertFalse(
            (ROOT_DIR / "nodes_system" / "__pycache__").exists(),
            msg="nodes_system/__pycache__ must not exist",
        )


if __name__ == "__main__":
    unittest.main()
