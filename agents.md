# `Call_Of_Gody` AI Agent & Developer Conventions (`agents.md`)

`Call_Of_Gody` is a **Godot 4.7 C++17 GDExtension** (`libcall_of_gody`) running on Vulkan, ported from **CallOfRay** (C++17 + raylib) and **Call_Of_Pyray** (Python + raylib).  
This guide is the authoritative rulebook for human contributors and AI agents editing C++ or coordinating across modules.

---

## 1. Mandatory C++17 Coding Rules

### 1.1 Zero-Arrow-Operator Rule (`->` Strictly Forbidden)
- **Never write `->`** anywhere in `include/` or `src/`.
- Always convert pointers or `Ref<T>` handles into local C++ references and call methods with `.` dot syntax:
  - **Raw pointer (`T *`)**:
    ```cpp
    Node *node_ptr = Object::cast_to<Node>(ObjectDB::get_instance(active_arena_id));
    if (node_ptr != nullptr) {
      Node &node = *node_ptr;
      SceneTree *tree_ptr = node.get_tree();
      if (tree_ptr != nullptr) {
        SceneTree &tree = *tree_ptr;
        tree.quit();
      }
    }
    ```
  - **Godot smart reference (`Ref<T>`)**:
    ```cpp
    if (Gun.is_valid()) {
      const Texture2D &gun_tex = *Gun.ptr();
      gun_half_size = {static_cast<float>(gun_tex.get_width()) / 2.0f,
                       static_cast<float>(gun_tex.get_height()) / 2.0f};
    }
    ```
- **Isolate Pointer / ID Plumbing in `src/assets.cpp`**: Keep `ObjectDB::get_instance`, `Object::cast_to`, `get_singleton()`, `memnew`, and raw pointer null-checks inside `src/assets.cpp`. Expose clean reference-returning or ID-based helpers (`engine()`, `input()`, `renderer()`, `active_canvas()`, `create_audio_player(...)`, `audio_play(player_id)`) so gameplay code in `utils.cpp`, `entities.cpp`, and `arena.cpp` stays 100% dot-syntax and Python-readable.

### 1.2 In-Class Default Member Initializers (No Colon Initializer Lists)
- Declare default member values directly inside the `struct` or `class` body in `.hpp`:
  ```cpp
  struct Bullet {
    Vector2 pos;
    float angle = 0.0f;
    bool seeking = false;
    int size_r = 5;
    int damage = 70;
    // ...
  };
  ```
- In `.cpp` constructor bodies, assign runtime arguments using normal `{ ... }` statements—**never** use C++ colon initializer lists (`: pos(start_pos), angle(ang)`):
  ```cpp
  Bullet::Bullet(Vector2 start_pos, float ang, bool seek, int n, int dmg) {
    pos = start_pos;
    angle = ang;
    seeking = seek;
    index = n;
    damage = dmg;
    speed = two_points_distance({0.0f, 0.0f}, {WIDTH, HEIGHT});
  }
  ```

### 1.3 Naming, Pythonic Entity Methods & Performance Idioms
- **Entity Methods**: Keep concise Pythonic methods matching `Call_Of_Pyray`:
  - `Bullet`: `.move(float dt)`, `.seek(float dt, Vector2 t_pos)`, `.draw() const`, `.collision(int t_size, Vector2 t_pos) const`
  - `Ammo`: `.draw() const`, `.collision(Vector2 t_pos, int t_size) const`, `.seek(Vector2 t_pos, int seek_d, float dt)`
  - `Enemy`: `.draw() const`, `.draw_label() const`, `.chasing(Vector2 player_pos, float frame)`
  - `Character`: `.update(float frametime)`, `.draw(float w, float h) const`, `.handle_input(float dt)`
  - `SFX`: `.update(float frame)`, `.change_pitch()`, `.play()`, `.play_sfx()`, `.stop(float max_time)`, `.is_playing() const`
- **Watch Parameter Order**: `Bullet::collision(int t_size, Vector2 t_pos)` and `Ammo::collision(Vector2 t_pos, int t_size)` have opposite parameter orders. Always check `arch.py --command` before calling or refactoring.
- **Containers & Removal**:
  - Use `std::vector<T>`, `std::unordered_map<K, V>`, `std::bitset<N>`, and fixed C-arrays (`const Color SKIN_COLORS[5]`, `Rect2 zombie_rects[2]`, `Ref<Texture2D> zombie_sprites[2]`).
  - Use squared-distance checks (`distance_trigger` -> `distance_squared_to`) to avoid `sqrt` in hot collision/seek loops.
  - Prefer $O(1)$ swap-and-pop (`std::swap(v[i], v.back()); v.pop_back();`, as used for `active_ammo`) for new unordered entity pools. (Note: `enemies` and `active_bullets` in `src/arena.cpp` currently use `erase(begin() + idx)`.)
- **String Formatting**: Use Godot's `vformat(...)` (as in `src/arena.cpp`) or `String::num_int64(...)` (as in `src/entities.cpp`) rather than raw `char` buffers or `std::snprintf`.

---

## 2. C++17 for a Python + raylib Developer (~90% Familiar + ~10% Guide)

About ~90% of `Call_Of_Gody` C++17 maps directly to Python + raylib (`for (auto &z : enemies)`, `struct`/`class` methods, `std::vector`, `std::unordered_map`, `if/else`, `float`/`int`/`bool`). Here is the remaining ~10% you will see in `.hpp` and `.cpp` files:

| C++17 Construct | Meaning in Python / Mental Model | Example in `Call_Of_Gody` |
|---|---|---|
| `T &ref` (Reference) | An alias to the original object (no copy made—like Python object binding). Assigning to `ref` mutates the original. | `for (auto &zombie : enemies)` in `src/arena.cpp`; `Node2D &canvas = active_canvas();` |
| `const` | Read-only guarantee. On a parameter (`const String &s`), avoids copying while forbidding mutation. On a method (`bool ready() const;`), guarantees the method does not modify `this`. | `void Bullet::draw() const;`, `String name_from_path(const String &res_path);` |
| `static_cast<T>(x)` | Explicit, compiler-checked type conversion—equivalent to Python's `float(x)` or `int(x)`. | `static_cast<float>(t_size + size_r)` in `src/entities.cpp` |
| `extern` | Declares a global variable or container in `.hpp` ("this exists somewhere") whose single actual storage lives in one `.cpp` file. | `extern float WIDTH;` in `include/settings.hpp`, defined once as `float WIDTH = 1280.0f;` in `src/settings.cpp` |
| `.hpp` vs `.cpp` split | `.hpp` is the public table of contents (declarations, structs/classes, `extern` globals); `.cpp` holds the actual function/method bodies and global storage. | `include/entities.hpp` + `src/entities.cpp` |
| `GDCLASS(Cls, Base)` | Godot macro that registers `Cls` as a Godot `Base` subclass (enabling `_ready`, `_process`, `_draw`, and `GDREGISTER_CLASS`). | `GDCLASS(CallOfGodyArena, Node2D)` in `include/arena.hpp` |

**Avoid** complex template metaprogramming, custom operator overloading, multiple inheritance, raw pointer arithmetic outside `src/assets.cpp`, and overly clever nested lambdas where a named helper function is clearer.

---

## 3. raylib-to-Godot Mental Model Table

| Python / raylib Concept | `Call_Of_Gody` Godot 4.7 Equivalent | Live File Location |
|---|---|---|
| `while (!WindowShouldClose())` | `CallOfGodyArena::_process(double delta)` + `queue_redraw()` + `_draw()` | `src/arena.cpp` |
| `CloseWindow()` | `quit_scene()` -> `node.get_tree()` -> `tree.quit()` | `src/assets.cpp`, `src/arena.cpp` |
| `GetFrameTime()` | `delta` (seconds) clamped to `frame = min(delta * 1000.0f, 1000.0f / 60.0f)` ms; `dt = frame / 1000.0f` | `src/arena.cpp` |
| `GetScreenWidth()` / `GetScreenHeight()` | `get_viewport_rect().size` synced into `WIDTH` and `HEIGHT` | `src/arena.cpp` |
| `GetFPS()` | `engine().get_frames_per_second()` | `src/assets.cpp`, `src/arena.cpp` |
| `glGetString(...)` | `get_graphics_api_version()` via `RenderingServer` | `src/assets.cpp` |
| `ClearBackground(RED_C)` | `draw_rect(Rect2(0.0f, 0.0f, WIDTH, HEIGHT), RED_C, true)` | `src/arena.cpp` |
| `DrawCircleV(pos, r, col)` | `active_canvas().draw_circle(pos, size_r, YELLOW_C)` | `src/entities.cpp` |
| `DrawLineEx(p1, p2, thick, col)` | `canvas.draw_line(pos, direction, BLACK_C, 2.0f)` | `src/entities.cpp` |
| `DrawTextureV` / `DrawTexturePro` | `active_canvas().draw_texture(...)` and `canvas.draw_set_transform(sight, Math::deg_to_rad(angle))` | `src/entities.cpp` |
| `LoadImage` + `ImageDraw` + `LoadTextureFromImage` | `load_assets()` stitches `zombie_atlas` via `Image::create_empty` + `blit_rect` + `ImageTexture::create_from_image` + `AtlasTexture` (`zombie_sprites[2]`) | `src/assets.cpp` |
| `LoadSound` / `PlaySound` / `StopSound` / `IsSoundPlaying` | `SFX` holding `uint64_t player_id` backed by `create_audio_player`, `audio_play`, `audio_stop`, `audio_is_playing`, `audio_set_pitch` | `src/assets.cpp`, `src/entities.cpp` |
| `TextFormat(...)` / f-strings | Godot `vformat("...", ...)` and `String::num_int64(...)` | `src/arena.cpp`, `src/entities.cpp` |
| `MeasureText(txt, size)` / `DrawText(...)` | `get_text_width(text, size)` / `draw_string(default_font, pos, text, HORIZONTAL_ALIGNMENT_LEFT, -1.0f, size, color)` | `src/assets.cpp`, `src/entities.cpp`, `src/arena.cpp` |
| `IsKeyDown` / `IsKeyReleased` | `CONTROLS::is_active(Action)` / `CONTROLS::is_released(Action)` backed by `std::bitset<11> prev, inputs` | `include/utils.hpp`, `src/utils.cpp` |
| `GetRandomValue(min, max)` | `get_random_value(min_val, max_val)` (`UtilityFunctions::randi_range`) | `src/utils.cpp` |

---

## 4. `.agents/` Documentation Reconciliation & Historical Reference Notes

The `.agents/` docs (`README.md`, `CODE_STYLE_AND_KEYBOARD_RULES.md`, `ARCHITECTURE_AND_TRANSLATION_GUIDE.md`) have been updated to match the live codebase across all six previously observed drifts:

1. **`vformat` / `String::num_int64` vs `text_format`**: There is no `text_format(...)` helper in `include/utils.hpp`. Live code uses Godot `vformat(...)` in `src/arena.cpp` and `String::num_int64(...)` in `src/entities.cpp`.
2. **No `paused` or `mute` toggles yet**: Neither `Action`, `CONTROLS`, nor `CallOfGodyArena` (`_process` / `_draw`) implements `paused` (`P`), `mute` (`M`), or a pause overlay.
3. **`CONTROLS` uses `enum Action` + `std::bitset<11>`**: `include/utils.hpp` defines `enum Action` (11 keys: `TURN_L`, `TURN_R`, `FORWARD`, `BACKWARD`, `PLUS`, `MINUS`, `SEEK`, `SHOTGUN`, `RIFLE`, `RESET`, `QUIT`) and `struct CONTROLS` with `std::bitset<11> prev` and `std::bitset<11> inputs`—not a 2-map `std::unordered_map<std::string, bool>` design.
4. **`assets.hpp`/`assets.cpp` separation & `.draw()` signatures**: All Godot singletons, `active_canvas()`, `load_assets()`, `unload_assets()`, textures, `default_font`, and `AudioStreamPlayer` ID helpers live in `include/assets.hpp` & `src/assets.cpp` (not `utils`). Entity `.draw()` methods (`Bullet::draw()`, `Ammo::draw()`, `Enemy::draw()`, `Enemy::draw_label()`) take zero arguments and use `active_canvas()`, while `Character::draw(float w, float h)` takes `(w, h)`.
5. **Entity method, member, & container details**:
   - `Bullet::seek(float dt, Vector2 t_pos)` and `Ammo::seek(Vector2 t_pos, int seek_d, float dt)` (not `chasing`).
   - `Bullet::collision(int t_size, Vector2 t_pos)` vs `Ammo::collision(Vector2 t_pos, int t_size)` (swapped argument order).
   - `Enemy::chasing(Vector2 player_pos, float frame)` (no `Enemy::collision`).
   - `Enemy::drop_chance = 7.0f` is a member of `Enemy` in `include/entities.hpp` (not `settings::chance`).
   - `SFX` stores `uint64_t player_id = 0` (managed via `assets.cpp`), not a raw `AudioStreamPlayer *` member.
   - `active_ammo` uses `std::swap` + `pop_back()`, whereas `enemies` and `active_bullets` currently use `erase(begin() + idx)` in `src/arena.cpp`.
6. **IDE configuration (`.clangd` + `build/compile_commands.json`)**: The repository has **no** `compile_flags.txt`. IDE tooling uses `.clangd` (`CompilationDatabase: build`) together with `CMakeLists.txt` (`CMAKE_EXPORT_COMPILE_COMMANDS ON`).

> **Note on `GODOT_CPP_DOT_VS_ARROW_GRIMOIRE.md`**: Treat `GODOT_CPP_DOT_VS_ARROW_GRIMOIRE.md` as a **historical pedagogical reference** illustrating dot (`.`) vs. arrow (`->`) syntax side-by-side. Some of its early code examples predate the `assets.hpp`/`assets.cpp` split and `std::bitset<11>` `CONTROLS` refactor; always trust `arch_map.json`, `agents.md`, `.agents/*.md`, and the live `include/` + `src/` files for exact APIs.

---

## 5. Multi-Agent `arch.py` Workflow, `/teamwork/swarm` Coordination & Project Hygiene

### 5.1 Per-File-Pair Ownership & Clean Headers
- Each `<name>.hpp` + `<name>.cpp` pair in `include/` and `src/` has a single module owner (`settings`, `utils`, `assets`, `entities`, `arena`, `register_types`, plus any future pairs created via `arch.py`).
- **Clean `.hpp` Rule**: Never embed node IDs, JSON tags, graph metadata, or agent notes in `.hpp` files. All architecture metadata lives exclusively in `arch_map.json`.
- **CMake Auto-Discovery**: `CMakeLists.txt` uses `file(GLOB_RECURSE PROJECT_SOURCES CONFIGURE_DEPENDS "src/*.cpp" "include/*.hpp")`, so adding a new `<pair>.hpp` / `<pair>.cpp` pair requires no `CMakeLists.txt` edit.

### 5.2 Query-Before-Edit & Visual Graph Editing
1. **Before coding**: Query `arch_map.json` read-only via `arch.py` instead of scanning unrelated files or duplicating helpers:
   - `python arch.py --command "<symbol_or_intent>"` (aliases `--commands` and `--comand` are also supported)
   - Examples: `python arch.py --command "Bullet::collision"`, `python arch.py --command "pair entities"`, `python arch.py --command "add Bullet"`, `python arch.py --command "modify distance_trigger"`
2. **Edit only owned files**: Coordinate cross-pair interface changes via agreed signatures in `arch_map.json`.
3. **Interactive Visual Graph (`python arch.py`)**: Launch `python arch.py` to inspect or edit the architecture visually—drag/organize **stage squares**, add/connect **loop nodes**, add or destroy nodes (including new `file_pair`s), customize per-pair colors consistently, and wire **type-validated connections** (invalid connections such as `bool -> Vector2` are blocked with an `"invalid connection"` warning). Every GUI edit persists atomically to `arch_map.json`.
4. **After coding**: Verify compilation and source-to-map synchronization:
   - `cmake --build build`
   - `python arch.py --diff` (or `python arch.py --command diff`), ensuring exit code `0` and zero `[MISSING_IN_JSON]`, `[STALE_IN_JSON]`, or `[SIGNATURE_MISMATCH]` entries.

### 5.3 `/teamwork/swarm` & GUI-to-Codebase Coordination Workflow
When a developer edits the architecture in the `python arch.py` GUI and then runs `/teamwork/swarm update the codebase` (or a similar `/command` swarm prompt), agents coordinate without file conflicts or broken builds by following this protocol:

1. **User Visual Edit -> Atomic Map Persistence**:
   - The user edits `arch_map.json` in `python arch.py` (organizing stage boxes, adding/wiring loop nodes, adding or deleting nodes, creating new `.hpp`/`.cpp` pairs with consistent colors, or adding/removing type-validated connections).
   - Every GUI change is written atomically to `arch_map.json`.
2. **Swarm Planning (`--command swarm`)**:
   - Before spawning or editing, the orchestrator runs `python arch.py --command swarm` (or `--comand swarm`, `sync`, `plan`) **read-only**.
   - `arch.py` compares `arch_map.json` against live `include/` and `src/` and outputs:
     - **Bidirectional GUI-to-C++ Deltas**:
       - `[ADD_TO_CPP]` (`STALE_IN_JSON` items: new `file_pairs`, `"manual": true` or `"kind": "loop"` nodes, and GUI-added connections present in `arch_map.json` but not yet implemented in C++).
       - `[DELETE_FROM_CPP]` (`MISSING_IN_JSON` items: symbols or edges still in C++ that were deleted from `arch_map.json` in the GUI).
       - `[MODIFY_CPP]` (`SIGNATURE_MISMATCH` items: return types, parameters, members, containers, or enum values updated in `arch_map.json`).
     - **Stage Groupings & Dependency-Ordered Parallel Waves**: Using SCC condensation (Tarjan's algorithm) with deterministic cycle breaking over `file_pair` dependencies, `arch.py` schedules independent/leaf pairs in parallel waves before dependents (for example: leaf/core pairs such as `settings`, `assets`, `utils` -> `entities` -> `arena` -> `register_types`, alongside any new pairs).
     - **Exact Locations & C++17 Stubs**: Target `.hpp`/`.cpp` paths, exact insertion/edit line ranges, cross-pair contracts, and C++17 stubs following the Zero-Arrow-Operator rule (`->` forbidden) and in-class default member initializers.
3. **Disjoint Per-Pair Subagent Execution**:
   - Assign **one subagent per `file_pair`** within each wave so concurrent subagents never edit the same `.hpp` or `.cpp` file.
   - Each subagent queries `python arch.py --command "<symbol_or_intent>"` (or `--comand ...`) before editing to inspect exact surrounding lines, parameter orders (e.g., `Bullet::collision(int, Vector2)` vs `Ammo::collision(Vector2, int)`), containers, and upstream/downstream callers/callees.
   - Each subagent edits **only** its assigned `include/<pair>.hpp` and `src/<pair>.cpp` (keeping `.hpp` clean of graph tags, isolating any low-level Godot pointer/ID plumbing in `src/assets.cpp`, using `.` dot syntax via references, and formatting strings with `vformat` / `String::num_int64`).
4. **Build & Final Sync Verification**:
   - Once all dependency waves complete, run `cmake --build build` (`CMakeLists.txt` automatically discovers any new `.hpp`/`.cpp` files via `GLOB_RECURSE`).
   - Refresh line ranges / implemented node flags in `arch_map.json` (clearing `"manual": true` once implemented) and run `python arch.py --diff`, verifying exit code `0` with zero drift.

### 5.4 `arch.py` CLI Reference (`--command` / `--commands` / `--comand` & `--diff`)

All `--command`, `--commands`, and `--comand` flags accept both quoted (`--command "add Bullet"`) and unquoted (`--command add Bullet`) multi-word queries and are **strictly read-only** (never modifying `arch_map.json`, `include/`, or `src/`):

| CLI Invocation | Purpose & Output |
|---|---|
| `python arch.py --command "<symbol>"` | Looks up a node (`Bullet::collision`, `distance_trigger`, `CallOfGodyArena::_process`), printing exact `.hpp`/`.cpp` paths and line ranges, extracted source snippets, `members` & `containers`, and upstream callers + downstream callees. |
| `python arch.py --command "pair <name>"` | Summarizes a file pair (`pair entities`), including files, normalized includes, all nodes with line ranges, containers, and cross-file connections. |
| `python arch.py --command "add <target>"` | Shows target file(s), exact insertion line range (e.g., struct/class closing brace or end of file), surrounding context snippet, existing members/containers, and connected nodes. |
| `python arch.py --command "modify <symbol>"` | Shows exact `.hpp` + `.cpp` snippets, line ranges, ordered parameters/types, members/containers, and all impacted upstream callers + downstream callees. |
| `python arch.py --command "delete <symbol>"` | Shows exact `.hpp` + `.cpp` line ranges to remove and every dependent node, connection, and file referencing that symbol. |
| `python arch.py --command swarm` *(aliases: `sync`, `plan`)* | Generates the `/teamwork/swarm` execution plan: `[ADD_TO_CPP]` / `[DELETE_FROM_CPP]` / `[MODIFY_CPP]` deltas, stage groupings, SCC-condensed parallel waves by `file_pair`, exact file/line targets, C++17 stubs, and post-edit verification steps. |
| `python arch.py --command stages` | Lists all visual stage squares ordered by `order`, showing bounding boxes, enclosed `file_pairs`, and contained nodes. |
| `python arch.py --command "stage <name>"` | Filters the stage listing to stages matching `<name>` (case-insensitive substring or ID). |
| `python arch.py --command loops` | Lists all GUI-modeled `"kind": "loop"` nodes and annotated C++ `loops` entries with locations, loop types, collections, iterators, and connected loop-back wires. |
| `python arch.py --diff` *(or `--command diff` / `--comand diff`)* | Audits live `include/*.hpp` and `src/*.cpp` against `arch_map.json`, reporting `[MISSING_IN_JSON]`, `[STALE_IN_JSON]`, and `[SIGNATURE_MISMATCH]`; exits `0` when synchronized and `1` on drift. |

*(Flags `--commands` and `--comand` are full aliases for `--command`, e.g., `python arch.py --comand swarm` or `python arch.py --commands "pair entities"`.)*

### 5.5 Path-Agnostic & English-Only Rules
- **Zero hardcoded drive letters or user-specific paths** in any config, script, or documentation file (`agents.md`, `.agents/*.md`, `arch_map.json`, `arch.py`, `nodes_system/*.py`, `.clangd`, `CMakeLists.txt`). Always resolve paths relative to the repository root (`Path(__file__).resolve().parent.parent` inside `nodes_system/`).
- **English-only**: All C++ identifiers, comments, Python code, commit messages, and Markdown docs must be written in clear English.

---

## 6. `/command` + `/swarm` / `/teamwork` Coordination for `nodes_system/` (Modular Python Node-Graph Tool)

The node-graph GUI and CLI live in the modular `nodes_system/` package, with `arch.py` kept at the repository root as a thin entrypoint and backward-compatible re-export facade (`<= 250` lines).

### 6.1 Cohesive Modularity, Size Guideline & Merge / Split / Erase Rules

- **Flexible Soft Size Guideline**: Aim for roughly **~200–1,200 lines** per cohesive `nodes_system/*.py` module (with `arch.py` kept thin at **`<= 250` lines**). Never split a module artificially at an arbitrary `800`-line threshold when doing so would fragment a single domain or create boilerplate forwarding shims.
- **Zero Circular Imports & Window Isolation**: Intra-package imports MUST form a strict acyclic DAG (Waves 1 -> 8), `sys.dont_write_bytecode = True` MUST remain active in `arch.py` and `nodes_system/__init__.py`, and `init_window` MUST stay isolated strictly inside `nodes_system/gui_app.py:run_gui()`.
- **Explicit Agent Decision Rules (Merge, Split, or Erase)**:
  1. **Merge together** when files share one cohesive domain or state and were separated purely by line count, or when one file mainly forwards/re-exports symbols from another (e.g., `connection_validation` + `ports_and_validation`, `gui_hit_test` + `gui_canvas`, `gui_modals` + `gui_overlays`).
  2. **Split apart** when a single file mixes orthogonal responsibilities or abstraction layers—such as pure-Python headless state/validation vs. Raylib screen/world rendering—where keeping them together bloats subagent context for unrelated edits.
  3. **Erase redundant files** when a module is superseded by a merge or reduced to a pure forwarding shim, after migrating internal imports, preserving backward-compatible `nodes_system/__init__.py` and `arch.py` re-exports, and updating any tests targeting removed internal module paths.

### 6.2 `nodes_system/` Module Map (19 Package Files + `arch.py`, Waves 1–8)

| File | Wave | Responsibility |
|---|---|---|
| `nodes_system/constants.py` | Wave 1 (leaf) | `ROOT_DIR`, `DEFAULT_MAP_PATH`, layout/UI constants, regex validators, palette, atomic JSON I/O, color helpers |
| `nodes_system/undo_redo.py` | Wave 1 (leaf) | Self-contained 20-step `UndoRedoManager` snapshot engine |
| `nodes_system/cpp_lexer.py` | Wave 1 (leaf) | Comment-preserving C++17 tokenization, `#include` extraction, type normalization, container/signature/local parsing |
| `nodes_system/font_manager.py` | Wave 2 | Cross-platform OS font discovery, SFNT `name`/`cmap` parsing, grapheme helpers, fallback symbol rendering |
| `nodes_system/godot_safety.py` | Wave 2 | Godot Object/Node/Resource STL memory-safety classifier (`validate_connection_godot_safety`, container checks) |
| `nodes_system/cpp_scanner.py` | Wave 2 | Multi-file C++17 `.hpp`/`.cpp` symbol/call AST extractor (`scan_cpp_codebase`) and per-body call resolution |
| `nodes_system/gui_text_edit.py` | Wave 3 | Pure grapheme-safe cursor, selection, line wrapping, and click-to-cursor math |
| `nodes_system/ports_and_validation.py` | Wave 3 | Port resolution, card sizing, `rebuild_frame_caches`, type compatibility, and `validate_connection` / `find_invalid_connections` |
| `nodes_system/node_lookup.py` | Wave 3 | Pure-Python node modal candidate discovery, parameter cursor analysis, and type validation |
| `nodes_system/layout_stages.py` | Wave 4 | Camera zoom/fit math, stage box CRUD, spatial membership sync, non-overlapping reflow, file-pair colors |
| `nodes_system/loop_lookup.py` | Wave 4 | Deterministic loop candidate discovery, structured condition builder, `resolve_agent_loop_type`, loop validation |
| `nodes_system/cpp_diff.py` | Wave 4 | Source-vs-JSON architectural drift comparison (`compute_source_vs_json_diff`, `run_diff_cli`) |
| `nodes_system/gui_canvas.py` | Wave 4 | World-space rendering (grid, stages, Bezier wires, node cards) and hit-testing (`hit_test_node_card`, `_hit_test_port`, `_hit_test_edge`) |
| `nodes_system/modal_state.py` | Wave 5 | Pure-Python headless modal state machine (`OverlayState`, autocomplete, condition compose, selection anchors) |
| `nodes_system/node_mutations.py` | Wave 5 | Graph mutations (`add_manual_node`, `edit_node`, `edit_loop_node`, `submit_modal_form`, `delete_node`, `create_manual_connection_checked`, highlight toggles) |
| `nodes_system/cli_commands.py` | Wave 5 | Read-only `--command` / `--commands` / `--comand` and `--command swarm` planning engine |
| `nodes_system/gui_overlays.py` | Wave 6 | Screen-space toolbar, Fonts/Colors submenus, legend, warning banner, tooltips, and modal dialog rendering/input |
| `nodes_system/gui_app.py` | Wave 7 | Interactive Raylib event loop (`run_gui`), `sync_caches()` synchronization, LMB/keyboard state machine (sole `init_window` caller) |
| `nodes_system/__init__.py` | Wave 8 (facade) | Explicit package re-exports (`_PACKAGE_EXPORTS` + `_PYRAY_EXPORTS`) |
| `arch.py` *(root, `<= 250` lines)* | Wave 8 (entrypoint) | Thin CLI/GUI entrypoint, backward-compatible `__all__` exports, and `pyray` monkeypatch propagation via `_GUI_SUBMODULES` |

### 6.3 Explicit Interface Contract Standard & Contract-First Subagent Protocol

Every `.py` file in `nodes_system/` and `arch.py` MUST satisfy the **Explicit Interface Contract Standard**:
1. **Module Docstring**: First top-level statement concisely states the module's single responsibility.
2. **Explicit `__all__`**: Defines module-level `__all__` with zero unresolved symbols; in non-facade `nodes_system/*.py` modules, every non-`_`-prefixed top-level `def`, `class`, and `Assign`/`AnnAssign` target (public constants & type aliases) MUST be listed in `__all__`.
3. **Complete Type Annotations**: Uses `from __future__ import annotations` with explicit parameter annotations (all args except `self`/`cls`) and explicit return annotations (`-> ...`, including `-> None`) on all public/`__all__` functions, classes, and methods.
4. **Concise Public Docstrings**: Every public/`__all__` function, class, and non-dunder public method has a non-empty concise docstring.

**Contract-First Subagent Context-Loading Rules**:
- **Read Contracts Before Bodies**: When modifying a module, subagents MUST inspect upstream dependencies via their **compact interface contracts first** (module docstring + `__all__` + public class/method/function signatures & docstrings) rather than guessing signatures or loading unrelated implementation bodies.
- **One Subagent Per `.py` File Per Wave**: Assign strictly one subagent per `nodes_system/<sub_system>.py` file within dependency-ordered Waves 1 -> 8 (`constants`/`undo_redo`/`cpp_lexer` -> `font_manager`/`godot_safety`/`cpp_scanner` -> `gui_text_edit`/`ports_and_validation`/`node_lookup` -> `layout_stages`/`loop_lookup`/`cpp_diff`/`gui_canvas` -> `modal_state`/`node_mutations`/`cli_commands` -> `gui_overlays` -> `gui_app` -> `nodes_system/__init__` & `arch`).
- **Protect C++ & Architecture Map**: Keep `include/`, `src/`, `CMakeLists.txt`, `.clangd`, and `arch_map.json` untouched unless explicitly authorized.
- **Preserve Facade & Runtime Safety**: Keep backward-compatible `arch.<symbol>` and `nodes_system.<symbol>` exports intact, keep `init_window` isolated in `gui_app.run_gui()`, and call `sync_caches()` / `rebuild_frame_caches` immediately after any mid-frame `arch_data` mutation or drag in `gui_app.py`.

```text
/teamwork/swarm Update nodes_system/ for <feature_or_redesign>:
- Assign one subagent per nodes_system/<sub_system>.py file (disjoint ownership, dependency waves 1 -> 8).
- Follow flexible cohesive modularity (~200-1,200 lines; merge/split/erase only for domain cohesion & context safety; arch.py <= 250 lines).
- Enforce Explicit Interface Contracts (module docstring, __all__, complete annotations, public docstrings) and contract-first context loading.
- Update nodes_system/__init__.py and arch.py in Wave 8, keep init_window inside gui_app.run_gui(), and run all mandatory verification gates.
```

### 6.4 Mandatory Automated Anti-Hallucination Verification Gates

1. **Interface-Contract, AST & Facade Gate**: Parse every `nodes_system/*.py` and `arch.py` (`python -B -m py_compile` + AST check): assert module docstrings, explicit `__all__` with zero unresolved symbols, every non-`_`-prefixed top-level symbol in non-facade modules exported in `__all__`, 100% parameter/return annotations and docstrings on all public/`__all__` callables & classes, zero circular imports across relative imports, `init_window` isolated strictly inside `gui_app.run_gui()`, `arch.py <= 250` lines, and zero `nodes_system/__pycache__`.
2. **CLI & Sync Gates**: Run `python arch.py --diff` (exit `0`), `python arch.py --command diff` (exit `0`), and read-only `--command` / `--comand` queries (`Bullet::collision`, `swarm`, `stages`, `loops`), confirming `arch_map.json` SHA-256 is unchanged and `include/` + `src/` are unmodified.
3. **Headless GUI & Cache-Safety Unit Gates**: Run `python -B -m unittest tests/test_nodes_system.py` covering `rebuild_frame_caches` / `sync_caches()`, `validate_connection`, `compute_fit_camera`, `save_arch_map_atomic`, modal/text/lookup/Godot-safety logic, and the automated interface-contract/modularity gates.
