# `.agents` Knowledge Base for Call Of Gody

Welcome to the **`.agents`** directory of **Call Of Gody**.

This folder helps human developers and AI coding assistants understand the repository's architecture, beginner-friendly Pythonic C++17 conventions, path-agnostic build/IDE setup, and strict coding rules. For the authoritative multi-agent workflow and `arch.py` coordination protocol, see [`../agents.md`](../agents.md).

## Documentation Map

### Files Inside `.agents/`

| File | Scope & Contents |
|---|---|
| [`CODE_STYLE_AND_KEYBOARD_RULES.md`](./CODE_STYLE_AND_KEYBOARD_RULES.md) | Mandatory **Zero-Arrow-Operator Rule** (`->` forbidden in `include/` and `src/`; dot `.` syntax via references only), in-class default member initializers, pointer/ID isolation in `src/assets.cpp`, entity methods (`.move()`, `.seek()`, `.chasing()`, `.collision()`, `.draw()`), Godot `vformat(...)` / `String::num_int64(...)`, and the 11-key `Action` + `std::bitset<11>` `CONTROLS` struct (`prev` + `inputs`). |
| [`ARCHITECTURE_AND_TRANSLATION_GUIDE.md`](./ARCHITECTURE_AND_TRANSLATION_GUIDE.md) | File-by-file architecture breakdown across all 6 live `.hpp`/`.cpp` pairs (`settings`, `utils`, `assets`, `entities`, `arena`, `register_types`) in `Call_Of_Gody` (Godot 4.7 C++17 GDExtension on **Vulkan**), plus `.clangd` (`CompilationDatabase: build`), `CMakeLists.txt` (`CMAKE_EXPORT_COMPILE_COMMANDS ON`, `GLOB_RECURSE`), `arch_map.json`, and `arch.py`. |

### Repository-Wide Guides & Tooling Docs

| File | Purpose |
|---|---|
| [`../README.md`](../README.md) | Project overview, gameplay controls, tuned defaults, build/run steps, and repository directory layout. |
| [`../agents.md`](../agents.md) | Authoritative C++17 rules, raylib-to-Godot mental model, `.agents/` reconciliation notes, and `/teamwork/swarm` protocols for both C++ and `nodes_system/`. |
| [`../arch_plan.md`](../arch_plan.md) | Design and feature guide for the visual architecture map system (`arch.py`, `nodes_system/`, `arch_map.json`), GUI shortcuts, validation guardrails, and CLI/swarm workflows. |
| [`../GODOT_CPP_DOT_VS_ARROW_GRIMOIRE.md`](../GODOT_CPP_DOT_VS_ARROW_GRIMOIRE.md) | Pedagogical side-by-side reference comparing dot (`.`) vs. arrow (`->`) syntax across Godot 4.7 C++ subsystems. |

> **Historical Note**: [`GODOT_CPP_DOT_VS_ARROW_GRIMOIRE.md`](../GODOT_CPP_DOT_VS_ARROW_GRIMOIRE.md) is preserved primarily as a side-by-side pedagogical guide for reading external arrow-based Godot C++ tutorials alongside `Call_Of_Gody`'s dot-only style; always check [`../agents.md`](../agents.md), these `.agents/` guides, and `arch_map.json` for exact live codebase APIs.

## Visual Architecture Graph & `/teamwork/swarm` CLI (`arch.py` + `nodes_system/`)

- **Interactive GUI (`python arch.py`)**: Edit stage boxes, structured loop nodes (`for_each`, `for_index`, `while`, `do_while`, `auto`), custom per-pair colors, node additions/deletions, and type- and Godot-STL-safety-validated connections on a Raylib canvas saved atomically to `arch_map.json`.
- **Read-Only CLI & Swarm Planning**: Run `python -B arch.py --command swarm` (aliases `--commands`, `--comand`, `sync`, `plan`) to plan dependency-ordered parallel C++ updates from GUI edits, query `stages` / `stage <name>` / `loops` / `<symbol>` / `pair <name>` / `add` / `modify` / `delete`, and run `python -B arch.py --diff` to verify C++-to-JSON synchronization (`6` file pairs, `118` nodes, `6` stages, `338` connections). See [`../agents.md`](../agents.md) (§5.3–§5.4) for the full CLI reference.
- **Modular `nodes_system/` Subsystems**: `arch.py` (`<= 250` lines) delegates to **19 cohesive package files** in `nodes_system/` (18 domain modules across Waves 1–8 plus `__init__.py`), governed by **flexible single-responsibility modularity** (~200–1,200 lines soft guideline), **explicit interface contracts** (module docstrings, `__all__`, complete type annotations, and public docstrings), and contract-first context loading. When updating `nodes_system/` via `/teamwork/swarm`, assign one subagent per `nodes_system/<sub_system>.py` across dependency waves (`§6` in [`../agents.md`](../agents.md)).

## Offline Documentation Viewer (`index.html` & `scripts/sync_docs.py`)

- **Local Viewer (`index.html`)**: Self-contained Markdown documentation viewer displaying every project-authored `.md` file in the repository directly over `file://` (via an embedded manifest) or via browser folder re-scanning.
- **Manifest Sync (`scripts/sync_docs.py`)**: After editing any `.md` file, refresh or verify the embedded bundle:

```powershell
python -B scripts/sync_docs.py
python -B scripts/sync_docs.py --check
```
