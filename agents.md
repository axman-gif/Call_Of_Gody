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

## 5. Multi-Agent `arch.py` Workflow & Project Hygiene

### 5.1 Per-File-Pair Ownership & Clean Headers
- Each `<name>.hpp` + `<name>.cpp` pair in `include/` and `src/` has a single module owner (`settings`, `utils`, `assets`, `entities`, `arena`, `register_types`, plus any future pairs).
- **Clean `.hpp` Rule**: Never embed node IDs, JSON tags, graph metadata, or agent notes in `.hpp` files. All architecture metadata lives exclusively in `arch_map.json`.
- **CMake Auto-Discovery**: `CMakeLists.txt` uses `file(GLOB_RECURSE PROJECT_SOURCES CONFIGURE_DEPENDS "src/*.cpp" "include/*.hpp")`, so adding a new pair requires no `CMakeLists.txt` edit.

### 5.2 Query-Before-Edit & Diff-After-Edit Protocol
1. **Before coding**: Query `arch_map.json` read-only via `arch.py` instead of scanning unrelated files or duplicating helpers:
   - `python arch.py --command "<symbol_or_intent>"` (aliases `--commands` and `--comand` are also supported)
   - Examples: `python arch.py --command "Bullet::collision"`, `python arch.py --command "pair entities"`, `python arch.py --command "add Bullet"`, `python arch.py --command "modify distance_trigger"`
2. **Edit only owned files**: Coordinate cross-pair interface changes via agreed signatures in `arch_map.json`.
3. **After coding**: Verify source-to-map synchronization:
   - `python arch.py --diff` (or `python arch.py --command diff`)
   - Update `arch_map.json` cleanly so `--diff` exits with code `0` and zero `[MISSING_IN_JSON]`, `[STALE_IN_JSON]`, or `[SIGNATURE_MISMATCH]` entries.
4. **Visual Graph Inspection**: Launch `python arch.py` to inspect or interactively adjust node layout and parameter-level connections in the ComfyUI-style GUI.

### 5.3 Path-Agnostic & English-Only Rules
- **Zero hardcoded drive letters or user-specific paths** in any config, script, or documentation file (`agents.md`, `.agents/*.md`, `arch_map.json`, `arch.py`, `.clangd`, `CMakeLists.txt`). Always resolve paths relative to the repository root.
- **English-only**: All C++ identifiers, comments, Python code, commit messages, and Markdown docs must be written in clear English.
