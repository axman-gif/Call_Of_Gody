# `.agents` Knowledge Base for Call Of Gody

Welcome to the **`.agents`** directory of **Call Of Gody**.

This folder helps human learners and AI coding assistants understand the architecture, beginner-friendly Pythonic C++17 conventions, path-agnostic build/IDE configuration, and strict coding rules of this repository. For the top-level workflow and `arch.py` multi-agent protocol, see [`../agents.md`](../agents.md).

## Files in `.agents/`

1. **[`CODE_STYLE_AND_KEYBOARD_RULES.md`](./CODE_STYLE_AND_KEYBOARD_RULES.md)**
   - Explains the mandatory **Zero-Arrow-Operator Rule** (`->` is strictly forbidden in all project C++ source files; only `.` dot syntax via C++ references is allowed).
   - Documents the live Pythonic (`Call_Of_Pyray`-inspired) C++17 conventions: in-class default initializers instead of constructor colon-initializer lists, pointer/ID isolation in `src/assets.cpp`, entity methods (`.move()`, `.seek()`, `.chasing()`, `.collision()`, `.draw()`), Godot `vformat(...)` / `String::num_int64(...)`, and the `Action` + `std::bitset<11>` `CONTROLS` struct (`prev` + `inputs`).
2. **[`ARCHITECTURE_AND_TRANSLATION_GUIDE.md`](./ARCHITECTURE_AND_TRANSLATION_GUIDE.md)**
   - File-by-file mapping across all 6 live `.hpp`/`.cpp` pairs (`settings`, `utils`, `assets`, `entities`, `arena`, `register_types`), showing how `CallOfRay` (C++17 raylib) and `Call_Of_Pyray` (Python) map to `Call_Of_Gody` (Godot 4.7 C++17 GDExtension running on **Vulkan**).
   - Explains how `.clangd` (`CompilationDatabase: build`), `CMakeLists.txt` (`CMAKE_EXPORT_COMPILE_COMMANDS ON` + `GLOB_RECURSE`), `arch_map.json`, and `arch.py` provide path-agnostic IDE, build, and multi-agent coordination support.

## Visual Architecture Graph & `/teamwork/swarm` CLI (`arch.py` + `nodes_system/`)

- **GUI (`python arch.py`)**: Edit stages, loop nodes, custom per-pair colors, node additions/deletions, and type-validated connections directly in the node graph—saved atomically to `arch_map.json`.
- **Swarm & CLI Queries**: Use `python arch.py --command swarm` (aliases `--commands`, `--comand`, `sync`, `plan`) to plan dependency-ordered parallel C++ updates from GUI changes, `stages` / `stage <name>` / `loops` / `<symbol>` / `pair <name>` / `add` / `modify` / `delete` for read-only lookups, and `python arch.py --diff` to verify C++-to-JSON synchronization. See [`../agents.md`](../agents.md) (§5.3–§5.4) for the full `/teamwork/swarm` workflow and CLI reference table.
- **Modular `nodes_system/` Subsystems**: `arch.py` (`<= 250` lines) delegates to 19 cohesive package files in `nodes_system/` (18 domain modules plus `__init__.py`) governed by flexible single-responsibility modularity (~200–1,200 lines soft guideline), explicit interface contracts (`__all__`, complete type annotations, docstrings), and contract-first context loading. When modifying the node system itself via `/teamwork/swarm`, assign one subagent per `nodes_system/<sub_system>.py` across dependency waves (`§6` in [`../agents.md`](../agents.md)).

> **Historical Note**: [`GODOT_CPP_DOT_VS_ARROW_GRIMOIRE.md`](../GODOT_CPP_DOT_VS_ARROW_GRIMOIRE.md) is preserved as a side-by-side pedagogical reference for `.` vs `->` syntax; see [`../agents.md`](../agents.md) and these `.agents/` guides for the current live codebase APIs.
