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

> **Historical Note**: [`GODOT_CPP_DOT_VS_ARROW_GRIMOIRE.md`](../GODOT_CPP_DOT_VS_ARROW_GRIMOIRE.md) is preserved as a side-by-side pedagogical reference for `.` vs `->` syntax; see [`../agents.md`](../agents.md) and these `.agents/` guides for the current live codebase APIs.
