# `Call_Of_Gody` Architecture Map System (`arch.py` & `nodes_system/`)

## 1. Purpose & Design Goals

`arch.py` and the `nodes_system/` package provide a centralized, visual architecture map and read-only analysis toolchain for **`Call_Of_Gody`**, backed by `arch_map.json`. Rather than forcing human developers or AI agents to scan entire header and source trees before every change, the system maintains a synchronized, queryable model of how file pairs, classes, functions, containers, loops, and execution stages connect.

Key design goals:

- **Clean C++ Headers**: Keep all architecture metadata, stage groupings, descriptions, and dependency links in `arch_map.json` so `include/*.hpp` files remain free of graph tags or agent annotations.
- **Error Prevention Before Coding**: Surface parameter orders, return types, container types, and cross-file dependencies up front so contributors do not duplicate helpers or invert arguments across similar signatures (such as `Bullet::collision(int t_size, Vector2 t_pos)` vs. `Ammo::collision(Vector2 t_pos, int t_size)`).
- **Visual-First Planning**: Allow developers to design new file pairs, nodes, structured loops, and stage groupings visually on a 2D node-graph canvas, then translate those planned edits into dependency-ordered C++ updates.
- **Safe Multi-Agent Parallelism**: Partition the C++17 codebase by `.hpp`/`.cpp` file pair and compute SCC-condensed dependency waves so subagents can work in parallel without colliding on shared files.
- **Workspace Hygiene**: Disable Python bytecode generation (`sys.dont_write_bytecode = True`) at startup and use atomic file writes (`os.replace`) so neither CLI queries nor GUI edits leave `__pycache__` clutter or corrupt `arch_map.json`.

---

## 2. System Architecture & Live Codebase Inventory

The tool pairs a thin root launcher (`arch.py`, `97` lines, enforced `<= 250` lines) with **19 cohesive package files** in `nodes_system/` (`__init__.py` plus 18 domain modules) arranged in a strict acyclic DAG across **Waves 1–8**, backed by `arch_map.json`.

### Dual Operating Modes

- **Interactive GUI Mode (`python arch.py`)**: Launches a Raylib-powered 2D node-graph editor (`init_window` isolated strictly inside `nodes_system/gui_app.py:run_gui()`) for inspecting, organizing, authoring, and validating `arch_map.json`, persisting edits atomically.
- **Headless Read-Only CLI Mode (`--command` / `--commands` / `--comand`, `--diff`)**: Runs terminal lookups, source-vs-map drift audits, and `/teamwork/swarm` execution plans without opening a window or modifying `arch_map.json`, `include/`, or `src/`.

### Acyclic Module Layout (`nodes_system/` Waves 1–8 & `arch.py`)

Every module in `nodes_system/` and `arch.py` enforces **explicit interface contracts** (`from __future__ import annotations`, module docstring, explicit `__all__`, complete parameter/return type annotations, and public docstrings) and flexible single-responsibility modularity (~200–1,200 lines soft guideline):

| Module | Wave | Responsibility |
|---|---|---|
| `nodes_system/constants.py` | Wave 1 (leaf) | `ROOT_DIR`, `DEFAULT_MAP_PATH`, layout/UI constants, identifier regexes, palette, atomic JSON I/O, color helpers |
| `nodes_system/undo_redo.py` | Wave 1 (leaf) | Self-contained 20-step `UndoRedoManager` snapshot engine |
| `nodes_system/cpp_lexer.py` | Wave 1 (leaf) | Comment-preserving C++17 tokenization, `#include` extraction, type normalization, container/signature/local parsing |
| `nodes_system/font_manager.py` | Wave 2 | Cross-platform OS font discovery, SFNT `name`/`cmap` parsing, ASCII coverage checks, grapheme helpers, fallback symbol rendering |
| `nodes_system/godot_safety.py` | Wave 2 | Godot `Object`/`Node`/`RefCounted` STL memory-safety classifier (`validate_connection_godot_safety`, container checks) |
| `nodes_system/cpp_scanner.py` | Wave 2 | Multi-file C++17 `.hpp`/`.cpp` symbol and call-graph AST extractor (`scan_cpp_codebase`) |
| `nodes_system/gui_text_edit.py` | Wave 3 | Pure-Python grapheme-safe cursor movement, selection ranges, line wrapping, and click-to-cursor math |
| `nodes_system/ports_and_validation.py` | Wave 3 | Port resolution, card sizing, `rebuild_frame_caches`, type compatibility, `validate_connection`, `find_invalid_connections` |
| `nodes_system/node_lookup.py` | Wave 3 | Pure-Python node modal candidate discovery, parameter cursor analysis, and field validation |
| `nodes_system/layout_stages.py` | Wave 4 | Camera zoom/fit math, stage box CRUD, spatial membership sync, non-overlapping reflow, file-pair colors |
| `nodes_system/loop_lookup.py` | Wave 4 | Deterministic loop candidate discovery, structured condition builder, `resolve_agent_loop_type`, loop validation |
| `nodes_system/cpp_diff.py` | Wave 4 | Source-vs-JSON architectural drift comparison (`compute_source_vs_json_diff`, `run_diff_cli`) |
| `nodes_system/gui_canvas.py` | Wave 4 | World-space rendering (grid, stage boxes, cubic Bezier wires, node cards) and hit-testing |
| `nodes_system/modal_state.py` | Wave 5 | Pure-Python headless modal state machine (`OverlayState`, autocomplete, condition compose, selection anchors) |
| `nodes_system/node_mutations.py` | Wave 5 | Graph mutations (`add_manual_node`, `edit_node`, `edit_loop_node`, `submit_modal_form`, `delete_node`, `create_manual_connection_checked`, highlight toggles) |
| `nodes_system/cli_commands.py` | Wave 5 | Read-only `--command` / `--commands` / `--comand` and `--command swarm` planning engine |
| `nodes_system/gui_overlays.py` | Wave 6 | Screen-space toolbar, Fonts/Colors submenus, legend, warning banner, tooltips, and modal dialog rendering/input |
| `nodes_system/gui_app.py` | Wave 7 | Interactive Raylib event loop (`run_gui`), `sync_caches()` synchronization, LMB/keyboard state machine (sole `init_window` caller) |
| `nodes_system/__init__.py` | Wave 8 (facade) | Explicit package re-exports (`_PACKAGE_EXPORTS` + `_PYRAY_EXPORTS`) |
| `arch.py` *(root, `<= 250` lines)* | Wave 8 (entrypoint) | Thin CLI/GUI entrypoint, backward-compatible `__all__` exports, and `pyray` monkeypatch propagation via `_GUI_SUBMODULES` |

### Live `arch_map.json` Inventory (`6` File Pairs, `118` Nodes, `6` Stages, `338` Connections)

The live map models all 6 C++17 `.hpp`/`.cpp` file pairs and 6 ordered execution stages of the `Call_Of_Gody` GDExtension:

| File Pair | Header & Source | Nodes | Primary Responsibility |
|---|---|---|---|
| `settings` | `include/settings.hpp`, `src/settings.cpp` | 19 | Window dimensions, FPS cap, colors (`SKIN_COLORS[5]`), gameplay constants, global state flags |
| `utils` | `include/utils.hpp`, `src/utils.cpp` | 22 | Math/geometry helpers (`rotate_pt`, `move_pt`, `chase`, `distance_trigger`), `TIMER`, `Action` enum (11 keys), `std::bitset<11>` `CONTROLS` |
| `assets` | `include/assets.hpp`, `src/assets.cpp` | 33 | Godot singleton & pointer/ID isolation (`engine()`, `input()`, `renderer()`, `active_canvas()`, audio player IDs, `load_assets()`, `unload_assets()`) |
| `entities` | `include/entities.hpp`, `src/entities.cpp` | 33 | Gameplay structs/classes (`Bullet`, `Ammo`, `Enemy`, `Character`, `SFX`) and entity pools |
| `arena` | `include/arena.hpp`, `src/arena.cpp` | 8 | `CallOfGodyArena` (`Node2D`) lifecycle (`_ready`, `_exit_tree`, `_process`, `_draw`, `cleanup`) |
| `register_types` | `include/register_types.hpp`, `src/register_types.cpp` | 3 | GDExtension initialization/teardown (`GDREGISTER_CLASS(CallOfGodyArena)`, `unload_assets()`) |

Visual stages in `arch_map.json` organize these pairs left-to-right:

1. `stage_01_config` — **1. Config & Settings** (`order=1`)
2. `stage_02_assets` — **2. Engine & Assets** (`order=2`)
3. `stage_03_utils` — **3. Math, Input & Timers** (`order=3`)
4. `stage_04_entities` — **4. Gameplay Entities** (`order=4`)
5. `stage_05_arena` — **5. Game Loop (Arena)** (`order=5`)
6. `stage_06_bootstrap` — **6. GDExtension Entry** (`order=6`)

---

## 3. Interactive Node-Graph Editor Features (GUI Mode)

In GUI mode (`python arch.py`), the editor opens a `1280x840` resizable Raylib canvas reflecting `arch_map.json` in real time.

### Canvas, Node Cards & Connections

- **Color-Coded Node Cards**: Each symbol or loop renders as a card colored by its owning file pair, displaying input/output ports, container and loop badges/pills, and wrapped descriptions.
- **Type-Colored Cubic Bezier Wires**: Directed dependencies render as smooth Bezier curves colored by data/flow type, with directional arrowheads, selection emphasis, and `[INVALID]` warning styling when mismatched.
- **Mouse Interactions**:
  - **Pan**: Drag empty canvas space with the left mouse button (`LMB`).
  - **Drag Nodes & Wire Ports**: Drag node cards to reposition them, or drag from any port to a compatible target port to create a validated connection.
  - **Select & Double-Click**: Click a node, edge, or stage header to select it; double-click a node card to edit it or double-click a stage header to rename it.
  - **Hover Tooltips & Warning Banners**: Hover over ports/links to inspect type compatibility, hover over nodes to read full descriptions, and click warning banners to dismiss them early.

### Toolbar Controls & Keyboard Shortcuts

The two-row top toolbar exposes zoom (`-`, `+`, `Fit`), highlighting (`HL`), `Legend`, `Fonts`, `Colors`, `Save`, stage actions (`Add Stage`, `Ren Stage`, `Del Stage`), and node/edge actions (`Add Node`, `Add Loop`, `Edit`, `Del Node`, `Del Edge`).

| Shortcut | Action |
|---|---|
| `H` | Toggle dependency highlight mode (`keep` vs. `off`) |
| `R` | Fit-All camera framing across active nodes and stages |
| `L` | Toggle the screen-space color legend panel |
| `E` | Open the edit modal for the currently selected node or loop |
| `Delete` / `Backspace` | Delete the currently selected edge, node, or stage |
| `Escape` | Close the active submenu/modal or dismiss the warning banner |
| `Ctrl+Z` | Undo last mutation (20-step history stack) |
| `Ctrl+Y` or `Ctrl+Shift+Z` | Redo last undone mutation |
| `+` / `=` / `-` / Mouse Wheel | Cursor-anchored zoom in/out |
| `Shift` + Drag Stage Header | Move a stage container without moving its enclosed nodes |

### Viewport Reflow & Stage Containers

- **Non-Overlapping Layout Reflow**: Automatic reflow (`ensure_non_overlapping_layout`) prevents node cards from stacking after font-size or layout changes.
- **Stage Containers**: Create, rename, resize (bottom-right corner grip), drag, and delete stage boxes. Moving a stage shifts its enclosed nodes (unless `Shift` is held), and dragging or resizing automatically syncs `stage` membership in `arch_map.json`.

### In-Place Modal Authoring & Structured Loops

- **Node Modals (`Add Node` / `Edit Node`)**: Select from `MODAL_KIND_OPTIONS` (`function`, `method`, `class`, `struct`, `global`, `container`, `enum`, `loop`) with live parameter validation and context-aware lookup dropdowns for `file_pair`, parent types, and C++ types.
- **Structured Loop Modals (`Add Loop` / `Edit Loop`)**: Supports `for_each`, `for_index`, `while`, `do_while`, and `auto` loop modes (`MODAL_LOOP_OPTIONS`: `for_each`, `for_index`, `while`, `auto`), deterministic collection/iterator suggestions, and a `[Compose: <symbol> <op> <value>]` structured condition builder (`<`, `<=`, `>`, `>=`, `==`, `!=`).
- **Grapheme-Safe Text Editing**: Modal inputs support Unicode grapheme-aware cursor movement, `Shift` range selection, `Ctrl+Backspace` word deletion, accelerating backspace repeat, multiline wrapping/scrolling, and sanitized `Ctrl+V` paste.

### Fonts, Colors & Atomic Persistence

- **Fonts Submenu (`Fonts`)**: Discovers OS fonts across platforms, parses SFNT metadata, filters for full ASCII coverage, switches font family/style/size (`10`–`24` pt presets or `10`–`32` step buttons), triggers overlap-free reflow, and provides fallback symbol/emoji rendering.
- **Colors Submenu (`Colors`)**: Assigns consistent per-pair palette colors across cards, badges, and the toggleable legend.
- **Atomic Saves**: All persisted edits, camera coordinates, and UI preferences write through a temporary file and `os.replace` so `arch_map.json` stays valid even if interrupted.

---

## 4. Validation & Godot C++17 Memory-Safety Guardrails

The architecture map acts as an active correctness filter during both interactive editing and automated audits:

- **Real-Time Port & Wire Type Validation**: While dragging a wire between ports, `validate_connection` strips `const`/`volatile`/reference qualifiers and checks data/flow type compatibility, blocking invalid connections before creation. Existing maps with mismatched edges trigger startup warning banners and `[INVALID]` reports.
- **Godot C++17 STL Container Safety Checks**: `nodes_system/godot_safety.py` inspects container declarations (`std::vector`, `std::unordered_map`, `std::map`, `std::set`, `std::array`, etc.) and loop/node connections against Godot memory-management rules—flagging raw non-reference-counted Godot `Object`/`Node` derivatives or unwrapped `RefCounted` resources inside STL containers while allowing Godot value types (`Vector2`, `Color`, `Rect2`, `String`, etc.) and `Ref<T>`-wrapped resources.

---

## 5. Headless CLI & Multi-Agent `/teamwork/swarm` Workflow

Every CLI invocation is strictly read-only and accepts `--command` (plus aliases `--commands` and `--comand`, with quoted or unquoted multi-word queries) or `--diff`.

| CLI Command | Purpose |
|---|---|
| `python -B arch.py --command "<symbol>"` | Look up a node (`Bullet::collision`, `CallOfGodyArena::_process`) with `.hpp`/`.cpp` line ranges, snippets, members, containers, and upstream/downstream edges |
| `python -B arch.py --command "pair <name>"` | Summarize a file pair (`pair entities`), its includes, nodes, containers, and cross-pair connections |
| `python -B arch.py --command "add <target>"` | Inspect insertion line ranges, surrounding context, and connected symbols before adding code |
| `python -B arch.py --command "modify <symbol>"` | Inspect exact `.hpp`/`.cpp` snippets, parameter orders, and impacted callers/callees |
| `python -B arch.py --command "delete <symbol>"` | Inspect line ranges to remove and every dependent node/connection referencing the symbol |
| `python -B arch.py --command stages` | List all stage boxes ordered by `order` with coordinates, enclosed pairs, and node descriptions |
| `python -B arch.py --command "stage <name>"` | Filter stages by ID or substring and show enclosed nodes plus cross-stage edges |
| `python -B arch.py --command loops` | List GUI `"kind": "loop"` nodes and annotated C++ `loops` entries with wires and locations |
| `python -B arch.py --command swarm` *(aliases: `sync`, `plan`)* | Generate bidirectional `[ADD_TO_CPP]` / `[DELETE_FROM_CPP]` / `[MODIFY_CPP]` deltas, SCC-condensed parallel file-pair waves, and C++17 stubs |
| `python -B arch.py --diff` *(or `--command diff`)* | Audit live `include/*.hpp` and `src/*.cpp` against `arch_map.json`; exits `0` when synchronized and `1` on drift |

---

## 6. Verification Gates

Before finalizing changes to `arch.py`, `nodes_system/`, `arch_map.json`, or C++ file pairs, run:

```powershell
# 1. Verify C++ headers/sources match arch_map.json (must exit 0)
python -B arch.py --diff

# 2. Verify interface contracts, acyclic DAG, window isolation, and modularity gates
python -B -m unittest tests.test_nodes_system.TestInterfaceContractAndModularityGates

# 3. Run the full nodes_system unit test suite
python -B -m unittest tests/test_nodes_system.py
```

Additional project-wide invariants:

- **Zero Arrow Operators in C++**: Never use `->` in `include/` or `src/` (use local references and `.` dot syntax, isolating Godot pointer/ID plumbing in `src/assets.cpp`).
- **Clean Headers & Path-Agnostic Configs**: Keep graph metadata exclusively in `arch_map.json` and avoid hardcoded drive letters or user-specific paths anywhere in the repository.
