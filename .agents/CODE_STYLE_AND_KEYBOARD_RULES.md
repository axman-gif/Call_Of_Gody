# Code Style, Pedagogical & Keyboard Rules for AI Agents

Whenever you (an AI assistant or human contributor) explain, modify, or add C++ code in `Call_Of_Gody`, you **MUST** obey the following project rules (see also [`../agents.md`](../agents.md)):

## 1. The Arrow Operator (`->`) is Strictly Forbidden in Source Code
- **Why**: Due to keyboard layout ergonomics and Pythonic readability, typing `->` is avoided across the entire codebase.
- **How to write C++ without it**:
  - For raw pointers returned by Godot APIs (like `godot::Input::get_singleton()`, `get_tree()`, or `memnew(godot::AudioStreamPlayer)`), dereference the pointer into a C++ reference variable (`T &ref = *ptr;`) and use the **dot (`.`) operator** for all method calls and member accesses:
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
  - For Godot reference-counted handles (`godot::Ref<T>`), call `.ptr()` with the dot operator and dereference it into a C++ reference (`T &obj = *my_ref.ptr();`):
    ```cpp
    if (Gun.is_valid()) {
      const Texture2D &gun_tex = *Gun.ptr();
      gun_half_size = {static_cast<float>(gun_tex.get_width()) / 2.0f,
                       static_cast<float>(gun_tex.get_height()) / 2.0f};
    }
    ```
  - Keep all low-level pointer/ID plumbing (`ObjectDB::get_instance`, `Object::cast_to`, `get_singleton()`, `memnew`) isolated inside `src/assets.cpp`, exposing clean dot-friendly helpers (`engine()`, `input()`, `renderer()`, `active_canvas()`, `audio_play(player_id)`).
- **Historical Reference Note**: [`GODOT_CPP_DOT_VS_ARROW_GRIMOIRE.md`](../GODOT_CPP_DOT_VS_ARROW_GRIMOIRE.md) intentionally shows Version A (`.` syntax) and Version B (`->` syntax) side-by-side as a historical pedagogical comparison.

## 2. Mirror `Call_Of_Pyray` (Python) & `CallOfRay` Readability Without Sacrificing Performance
- **In-Class Default Member Initializers**: Initialize struct/class members directly in `.hpp` declarations (`float speed = 300.0f;`, `uint64_t player_id = 0;`, `float drop_chance = 7.0f;`) and use normal assignments inside `.cpp` constructor bodies `{ ... }` rather than C++ colon initializer lists (`: a(1), b(2)`).
- **Entity Methods**: Keep clean Pythonic methods on entities (`Bullet::move`, `Bullet::seek`, `Bullet::collision`, `Bullet::draw`, `Ammo::seek`, `Ammo::collision`, `Ammo::draw`, `Enemy::chasing`, `Enemy::draw`, `Enemy::draw_label`, `Character::update`, `Character::draw`, `Character::handle_input`, `SFX::update`, `SFX::play_sfx`, etc.) so `src/arena.cpp` stays concise.
  - Note the live parameter orders: `Bullet::collision(int t_size, Vector2 t_pos) const` vs. `Ammo::collision(Vector2 t_pos, int t_size) const`.
  - Entity `.draw()` methods (`Bullet::draw()`, `Ammo::draw()`, `Enemy::draw()`, `Enemy::draw_label()`) take no parameters and draw via `active_canvas()`, while `Character::draw(float w, float h) const` takes `(w, h)` and draws via `active_canvas()`.
- **Bitset Input Controller (`CONTROLS` + `Action`)**: `include/utils.hpp` defines `enum Action` (11 keys: `TURN_L`, `TURN_R`, `FORWARD`, `BACKWARD`, `PLUS`, `MINUS`, `SEEK`, `SHOTGUN`, `RIFLE`, `RESET`, `QUIT`) and `struct CONTROLS` backed by `std::bitset<11> prev` and `std::bitset<11> inputs`, exposing `is_active(Action)` and `is_released(Action)` (with no `TIMER` inside `CONTROLS`).
- **String Formatting**: Use Godot's built-in `vformat(...)` (as in `src/arena.cpp`) and `String::num_int64(...)` (as in `src/entities.cpp`) instead of `char buf[64]; std::snprintf(...)`.
- **Keep All C++17 & Vulkan Optimizations**: Maintain contiguous `std::vector<T>` pools, squared-distance checks (`distance_squared_to`), runtime-stitched `zombie_atlas` + `AtlasTexture` (`zombie_sprites[2]`), and $O(1)$ swap-and-pop removal (`std::swap(v[i], v.back()); v.pop_back();`, as used for `active_ammo`; note `enemies` and `active_bullets` currently use `erase(begin() + idx)` in `src/arena.cpp`).

## 3. Clean Headers & Multi-Agent Architecture Map (`arch_map.json` + `arch.py`)
- Never embed graph tags, node IDs, or agent coordination comments inside `.hpp` files; all architecture metadata lives in `arch_map.json`.
- Before editing C++, query `python arch.py --command "<symbol_or_intent>"` to inspect exact signatures, line ranges, containers, and callers/callees.
- After editing C++, run `python arch.py --diff` to verify `include/` and `src/` remain synchronized with `arch_map.json`.

## 4. Keep All Configs 100% Path-Agnostic (Zero Hardcoded Drive Letters)
- Never hardcode drive letters or user-specific paths in `.clangd`, `CMakeLists.txt`, `arch_map.json`, `arch.py`, `agents.md`, or `.agents/*.md`.
- `.clangd` uses `CompilationDatabase: build` with `-xc++` and `-std=c++17`, paired with `CMakeLists.txt` (`set(CMAKE_EXPORT_COMPILE_COMMANDS ON)`) so `build/compile_commands.json` drives `clangd` path-agnostically for every header and source file.
- `CMakeLists.txt` uses `file(GLOB_RECURSE PROJECT_SOURCES CONFIGURE_DEPENDS ...)` so new `.cpp` and `.hpp` pairs in `src/` and `include/` are discovered automatically.

## 5. Everything Must Be in English
- All source code, identifiers, comments, commit messages, and Markdown documentation must be written in clear, pedagogical English.
