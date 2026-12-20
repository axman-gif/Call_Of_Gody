# `Call_Of_Gody` Architecture Mapping & Multi-Agent Workflow Plan

> **PLANNING-ONLY DELIVERABLE (R1 GATE)**
> This document (`a:\Call_Of_Gody\arch_plan.md`) is a **planning-only** deliverable.
> - **No** source or header files in `include/` or `src/` were modified.
> - **No** tool or convention files (`agents.md`, `arch_map.json`, `arch.py`) were created.
> - **Work pauses here** after delivering `arch_plan.md`. No implementation begins until the user explicitly confirms to proceed with the keyword **`potato`**.

---

## 1. Purpose & Repository Context

`Call_Of_Gody` is a **Godot 4.7 C++17 GDExtension** (`libcall_of_gody.dll` / `.so` / `.dylib`) targeting Vulkan (`CMakeLists.txt`, `call_of_gody.gdextension`). Its gameplay logic originates from `CallOfRay` (C++17 + raylib) and `Call_Of_Pyray` (Python + raylib), translated into Godot's `Node2D` lifecycle (`_ready`, `_process`, `_draw`) while preserving Pythonic, raylib-friendly C++ readability.

### Build System & Auto-Discovery (Observed)
- `CMakeLists.txt` sets `CMAKE_CXX_STANDARD 17` and automatically discovers all headers and sources via:
  ```cmake
  file(GLOB_RECURSE PROJECT_SOURCES CONFIGURE_DEPENDS
      "${CMAKE_CURRENT_SOURCE_DIR}/src/*.cpp"
      "${CMAKE_CURRENT_SOURCE_DIR}/include/*.hpp"
  )
  ```
- Adding a new `<name>.hpp` / `<name>.cpp` pair in `include/` and `src/` requires **no** edits to `CMakeLists.txt`.
- Canonical build commands (for future implementation phases after `potato`):
  - Configure: `cmake -B build -G Ninja -DCMAKE_BUILD_TYPE=Release`
  - Build: `cmake --build build`

### Goals of This Plan (R1–R4)
1. **R1 (Scope Gate)**: Deliver only `arch_plan.md`, keep the repository untouched, and pause until `potato`.
2. **R2 (Subagent Coordination & Central JSON Map)**: Assign one subagent per `.hpp`/`.cpp` file pair and maintain a central architecture map (`arch_map.json`) instead of embedding annotations in `.hpp` files, preventing duplicate helpers and unnecessary full-file reads.
3. **R3 (`agents.md` Conventions)**: Define C++ syntax, naming, and design conventions tailored to a Python + raylib developer (~90% understood syntax), and reconcile drift in existing `.agents/` docs.
4. **R4 (`arch.py` GUI & CLI)**: Build a raylib Python (`from pyray import *`) ComfyUI-style node-graph GUI that updates `arch_map.json`, plus a read-only CLI (`--command` / `--commands` / `--comand`) and an internal source-vs-JSON diff command (`--diff`).

---

## 2. Verified Inventory of All 6 Existing `.hpp` / `.cpp` File Pairs

Every symbol, include, container, and signature below was verified directly against `a:\Call_Of_Gody\include\*` and `a:\Call_Of_Gody\src\*`.

### Pair 1: `settings` (`include/settings.hpp` & `src/settings.cpp`)
- **Role**: Leaf configuration module holding global viewport metrics, color palette, gameplay tuning, and system flags.
- **Includes**:
  - `.hpp`: `<godot_cpp/variant/color.hpp>`
  - `.cpp`: `"settings.hpp"`
- **Classes / Structs / Enums**: None.
- **Extern Globals & Containers**:
  - Environment: `float WIDTH` (`1280.0f`), `float HEIGHT` (`720.0f`), `int FPS` (`0`)
  - Palette (`const Color`): `WHITE_C`, `PINK_C`, `GREEN_C`, `BLACK_C`, `RED_C`, `YELLOW_C`, `BLUE_C`, `PURPLE_C`
  - Fixed C-array container: `const Color SKIN_COLORS[5]`
  - Gameplay parameters: `int fontsize` (`14`), `int fontsize2` (`18`), `int my_size` (`25`)
  - Enemy parameters: `int starting_life` (`200`), `int starting_zombies` (`5`)
  - System flags: `float global_angle` (`0.0f`), `bool game_over` (`false`)
- **Cross-File Dependencies**: Included by `src/assets.cpp`, `src/entities.cpp`, and `src/arena.cpp`. Depends on no other project pair.

### Pair 2: `utils` (`include/utils.hpp` & `src/utils.cpp`)
- **Role**: Math/trigonometry helpers, distance/collision primitives, RNG, path helpers, `TIMER`, and keyboard `CONTROLS`.
- **Includes**:
  - `.hpp`: `<bitset>`, `<godot_cpp/variant/string.hpp>`, `<godot_cpp/variant/vector2.hpp>`
  - `.cpp`: `"utils.hpp"`, `"assets.hpp"`, `<godot_cpp/classes/global_constants.hpp>`, `<godot_cpp/classes/input.hpp>`, `<godot_cpp/core/math.hpp>`, `<godot_cpp/variant/utility_functions.hpp>`, `<algorithm>`, `<utility>`
- **Enum**:
  - `enum Action`: `TURN_L`, `TURN_R`, `FORWARD`, `BACKWARD`, `PLUS`, `MINUS`, `SEEK`, `SHOTGUN`, `RIFLE`, `RESET`, `QUIT` (11 values, indexed `0..10`)
- **Classes & Structs**:
  - `class TIMER`:
    - Members: `float time = 0.0f`, `float trigger = 0.0f`, `float limit = 1000.0f`
    - Methods: `TIMER() = default`, `TIMER(float t)`, `void update(float dt)`, `bool ready() const`, `void reset()`
  - `struct CONTROLS`:
    - Containers: `std::bitset<11> prev`, `std::bitset<11> inputs`
    - Methods: `CONTROLS()`, `void get_input()`, `void reset()`, `bool is_active(Action action) const`, `bool is_released(Action action) const`
- **Free Functions**:
  - `Vector2 rotate_pt(Vector2 center, float angle, float length)`
  - `Vector2 move_pt(Vector2 point, float movement, float angle)`
  - `Vector2 chase(Vector2 target_pos, Vector2 entity_pos, float movement)`
  - `float two_points_distance(Vector2 p1, Vector2 p2)`
  - `bool out_of_range(Vector2 position, float limit_x, float limit_y)`
  - `bool distance_trigger(Vector2 target_pos, Vector2 entity_pos, float trigger_distance)`
  - `int get_random_value(int min_val, int max_val)`
  - `int random_sprite()`
  - `bool happened(float chance)`
  - `String name_from_path(const String &res_path)`
- **Cross-File Dependencies**: `include/utils.hpp` is included by `include/entities.hpp`, `src/entities.cpp`, `src/assets.cpp`, and `src/arena.cpp`. Internally, `src/utils.cpp` includes `"assets.hpp"` to call `input()` inside `CONTROLS::get_input()`.

### Pair 3: `assets` (`include/assets.hpp` & `src/assets.cpp`)
- **Role**: Isolates all Godot engine singletons, pointer/instance-ID plumbing, texture/atlas stitching, font loading, and `AudioStreamPlayer` management so gameplay files stay clean and dot-syntax-only.
- **Includes**:
  - `.hpp`: `<cstdint>`, `<godot_cpp/classes/engine.hpp>`, `<godot_cpp/classes/font.hpp>`, `<godot_cpp/classes/input.hpp>`, `<godot_cpp/classes/node2d.hpp>`, `<godot_cpp/classes/ref.hpp>`, `<godot_cpp/classes/rendering_server.hpp>`, `<godot_cpp/classes/texture2d.hpp>`, `<godot_cpp/variant/rect2.hpp>`, `<godot_cpp/variant/string.hpp>`, `<godot_cpp/variant/vector2.hpp>`
  - `.cpp`: `"assets.hpp"`, `"settings.hpp"`, `"utils.hpp"`, `<godot_cpp/classes/atlas_texture.hpp>`, `<godot_cpp/classes/audio_stream.hpp>`, `<godot_cpp/classes/audio_stream_ogg_vorbis.hpp>`, `<godot_cpp/classes/audio_stream_player.hpp>`, `<godot_cpp/classes/global_constants.hpp>`, `<godot_cpp/classes/image.hpp>`, `<godot_cpp/classes/image_texture.hpp>`, `<godot_cpp/classes/node.hpp>`, `<godot_cpp/classes/object.hpp>`, `<godot_cpp/classes/resource_loader.hpp>`, `<godot_cpp/classes/scene_tree.hpp>`, `<godot_cpp/classes/theme_db.hpp>`, `<godot_cpp/core/memory.hpp>`, `<godot_cpp/core/object.hpp>`, `<godot_cpp/variant/color.hpp>`, `<godot_cpp/variant/node_path.hpp>`, `<godot_cpp/variant/rect2i.hpp>`, `<godot_cpp/variant/vector2i.hpp>`, `<algorithm>`, `<cmath>`
- **Classes / Structs / Enums**: None.
- **Extern Globals & Containers**:
  - `Ref<Texture2D> zombie_atlas`
  - Fixed C-arrays: `Rect2 zombie_rects[2]`, `Ref<Texture2D> zombie_sprites[2]`
  - `Ref<Texture2D> player_sprite`, `Ref<Texture2D> Gun`, `Vector2 gun_half_size`, `Ref<Texture2D> ammo_box`, `Ref<Font> default_font`
  - Internal `.cpp` statics: `static uint64_t active_arena_id = 0`, `static Node2D *current_canvas_ptr = nullptr`
- **Public Functions**:
  - Engine/Arena/Canvas helpers:
    - `Engine &engine()`, `Input &input()`, `RenderingServer &renderer()`
    - `void set_active_arena(uint64_t node_id)`, `void clear_active_arena()`
    - `void set_active_canvas(uint64_t node_id)`, `void clear_active_canvas()`, `Node2D &active_canvas()`
    - `void quit_scene()`, `String get_graphics_api_version()`, `float get_text_width(const String &text, int size)`
  - Audio helpers:
    - `uint64_t create_audio_player(const String &res_path, float volume_linear)`
    - `void audio_play(uint64_t player_id)`, `void audio_stop(uint64_t player_id)`, `bool audio_is_playing(uint64_t player_id)`, `void audio_set_pitch(uint64_t player_id, float pitch)`
  - Asset lifecycle: `void load_assets()`, `void unload_assets()`
- **Internal `.cpp` `static` Helpers**:
  - `find_audio_player(uint64_t)`, `load_ogg_asset(const String &)`, `make_fallback_texture(const String &, int, Color)`, `load_texture_asset(const String &)`, `load_image_from_texture_asset(const String &)`
- **Cross-File Dependencies**: Uses `settings` (`my_size`, `GREEN_C`, `BLUE_C`, `BLACK_C`, `SKIN_COLORS`) and `utils` (`name_from_path`). Used by `utils`, `entities`, `arena`, and `register_types`.

### Pair 4: `entities` (`include/entities.hpp` & `src/entities.cpp`)
- **Role**: Gameplay entity types (`Bullet`, `Ammo`, `Enemy`, `Character`, `SFX`) and global entity pools/state containers.
- **Includes**:
  - `.hpp`: `"utils.hpp"`, `<godot_cpp/variant/color.hpp>`, `<cstdint>`, `<string>`, `<unordered_map>`, `<vector>`
  - `.cpp`: `"entities.hpp"`, `"assets.hpp"`, `"settings.hpp"`, `"utils.hpp"`, `<godot_cpp/classes/global_constants.hpp>`, `<godot_cpp/core/math.hpp>`, `<algorithm>`, `<cmath>`, `<utility>`
- **Structs & Classes**:
  - `struct Bullet`:
    - Members: `Vector2 pos`, `float angle = 0.0f`, `bool seeking = false`, `float seek_d = 150.0f`, `int index = 0`, `int size_r = 5`, `int damage = 70`, `float speed = 0.0f`, `int units = 0`, `int penetration = 2`
    - Methods: `Bullet(Vector2 start_pos, float ang, bool seek, int n, int dmg)`, `void move(float dt)`, `void seek(float dt, Vector2 t_pos)`, `void draw() const`, `bool collision(int t_size, Vector2 t_pos) const`
  - `struct Ammo`:
    - Members: `Vector2 pos`, `int mag = 50`, `int size_r = 25`, `std::string type = "rifle"`, `float speed = 500.0f`
    - Methods: `Ammo(Vector2 start_pos, std::string t)`, `void draw() const`, `bool collision(Vector2 t_pos, int t_size) const`, `void seek(Vector2 t_pos, int seek_d, float dt)`
  - `class Enemy`:
    - Members: `int life = 200`, `int sprite_idx = 0`, `Vector2 pos`, `int size_r = 25`, `Color color`, `float speed = 150.0f`, `float detect_d = 200.0f`, `float drop_chance = 7.0f`
    - Methods: `Enemy(int spr)`, `void draw() const`, `void draw_label() const`, `void chasing(Vector2 player_pos, float frame)`
  - `class Character`:
    - Members: `Vector2 pos`, `float angle = 0.0f`, `Vector2 sight`, `float speed = 300.0f`, `float angle_spd = 180.0f`, `int mag = 1000`, `int magnet = 100`, `int size = 25`, `float r_fire_rate = 10.0f`, `TIMER rifle_timer`, `int rifle_accuracy = 2`, `float s_fire_rate = 0.5f`, `TIMER shotgun_timer`, `int shotgun_accuracy = 6`, `bool seeking = false`, `TIMER general_timer`, `CONTROLS actions`
    - Methods: `Character() = default`, `Character(Vector2 start_pos)`, `void update(float frametime)`, `void draw(float w, float h) const`, `void handle_input(float dt)`
  - `class SFX`:
    - Members: `String name`, `uint64_t player_id = 0`, `TIMER timer`, `float length = 1000.0f`, `float delay = 0.0f`, `float pitch = 1.0f`
    - Methods: `SFX() = default`, `SFX(const String &res_path, float volume = 1.0f, float del = 0.0f, float len = 1000.0f)`, `void update(float frame)`, `void change_pitch()`, `void play()`, `void play_sfx()`, `void stop(float max_time)`, `bool is_playing() const`
- **Extern Containers**:
  - `std::vector<Bullet> active_bullets`
  - `std::vector<Enemy> enemies`
  - `std::vector<Ammo> active_ammo`
  - `std::unordered_map<std::string, bool> plays`
- **Cross-File Dependencies**: Depends on `utils` (`TIMER`, `CONTROLS`, `Action`, `move_pt`, `distance_trigger`, `chase`, `two_points_distance`, `rotate_pt`, `get_random_value`, `random_sprite`, `name_from_path`), `assets` (`active_canvas`, `ammo_box`, `zombie_sprites`, `default_font`, `get_text_width`, `player_sprite`, `Gun`, `gun_half_size`, `create_audio_player`, `audio_set_pitch`, `audio_play`, `audio_stop`, `audio_is_playing`), and `settings` (`WIDTH`, `HEIGHT`, `YELLOW_C`, `GREEN_C`, `BLACK_C`, `my_size`, `starting_life`, `starting_zombies`, `fontsize`, `game_over`). Included by `include/arena.hpp`.

### Pair 5: `arena` (`include/arena.hpp` & `src/arena.cpp`)
- **Role**: Main `Node2D` scene class (`CallOfGodyArena`) driving `_ready()`, `_process(double delta)`, `_draw()`, and `cleanup()`.
- **Includes**:
  - `.hpp`: `"entities.hpp"`, `<godot_cpp/classes/node2d.hpp>`, `<godot_cpp/variant/string.hpp>`, `<string>`, `<unordered_map>`
  - `.cpp`: `"arena.hpp"`, `"assets.hpp"`, `"settings.hpp"`, `"utils.hpp"`, `<godot_cpp/variant/rect2.hpp>`, `<godot_cpp/variant/variant.hpp>`, `<algorithm>`, `<cmath>`, `<cstddef>`, `<utility>`, `<vector>`
- **Class**: `godot::CallOfGodyArena : public Node2D` (`GDCLASS(CallOfGodyArena, Node2D)`)
- **Members & Containers**:
  - `Character player`, `SFX bgm`
  - `std::unordered_map<std::string, SFX> SFXS`
  - `String graphics_api_version = "Unknown"`, `float frame = 0.0f`, `float last_frame_ms = 16.6f`, `bool initialized = false`
  - Local container in `_draw()`: `std::vector<String> hud_lines`
- **Methods**:
  - `CallOfGodyArena() = default`, `~CallOfGodyArena() override`
  - `void cleanup()`, `static void _bind_methods()`
  - `void _ready() override`, `void _exit_tree() override`, `void _process(double delta) override`, `void _draw() override`
- **Cross-File Dependencies**: Orchestrates `entities`, `assets`, `settings`, and `utils`. Registered by `register_types`.

### Pair 6: `register_types` (`include/register_types.hpp` & `src/register_types.cpp`)
- **Role**: Godot GDExtension module initialization/termination and `ClassDB` registration.
- **Includes**:
  - `.hpp`: `<godot_cpp/core/class_db.hpp>`
  - `.cpp`: `"register_types.hpp"`, `"arena.hpp"`, `"assets.hpp"`, `<gdextension_interface.h>`, `<godot_cpp/core/defs.hpp>`, `<godot_cpp/godot.hpp>`
- **Classes / Structs / Enums / Containers**: None.
- **Functions**:
  - `void initialize_call_of_gody_module(ModuleInitializationLevel p_level)`
  - `void uninitialize_call_of_gody_module(ModuleInitializationLevel p_level)`
  - `extern "C" GDExtensionBool GDE_EXPORT call_of_gody_library_init(GDExtensionInterfaceGetProcAddress p_get_proc_address, GDExtensionClassLibraryPtr p_library, GDExtensionInitialization *r_initialization)`
- **Cross-File Dependencies**: Registers `CallOfGodyArena` (`include/arena.hpp`); calls `unload_assets()` (`include/assets.hpp`) on teardown.

---

## 3. Verified Concrete Dependency Trace: `Bullet::collision` -> `distance_trigger`

This trace demonstrates the exact cross-file, parameter-level mapping that `arch_map.json` and `arch.py` must capture so any agent can edit or call `Bullet::collision` without reading unrelated files or mixing up parameter orders.

1. **Caller in `src/arena.cpp` (`CallOfGodyArena::_process`, line 150)**:
   - Iterates `active_bullets` (`b`) and finds closest `Enemy &z` in `enemies`.
   - Calls:
     ```cpp
     if (b.collision(z.size_r, z.pos))
     ```
   - Argument mapping: `z.size_r` (`int`) -> `t_size`, `z.pos` (`Vector2`) -> `t_pos`.

2. **Declaration & Struct Members in `include/entities.hpp` (`struct Bullet`, lines 14–31)**:
   - Member `Vector2 pos;` (line 15)
   - Member `int size_r = 5;` (line 20)
   - Method declaration:
     ```cpp
     bool collision(int t_size, Vector2 t_pos) const;
     ```
     (line 30)
   - **Important Parameter-Order Contrast**: In the same file (`include/entities.hpp`, line 42), `Ammo::collision` has the **reversed** parameter order:
     ```cpp
     bool collision(Vector2 t_pos, int t_size) const;
     ```
     Recording exact ordered `parameters: [{name, type}, ...]` and directed parameter connections in `arch_map.json` prevents agents from swapping `(int, Vector2)` and `(Vector2, int)`.

3. **Definition in `src/entities.cpp` (`Bullet::collision`, lines 38–40)**:
   ```cpp
   bool Bullet::collision(int t_size, Vector2 t_pos) const {
     return distance_trigger(t_pos, pos, static_cast<float>(t_size + size_r));
   }
   ```
   - Data flow into `distance_trigger`:
     - `Bullet::collision` parameter `t_pos` (`Vector2`) -> `distance_trigger` parameter `target_pos` (`Vector2`)
     - `Bullet` member `pos` (`Vector2`) -> `distance_trigger` parameter `entity_pos` (`Vector2`)
     - Expression `static_cast<float>(t_size + size_r)` (`int` param `t_size` + `int` member `size_r` cast to `float`) -> `distance_trigger` parameter `trigger_distance` (`float`)

4. **Callee Declaration & Definition in `include/utils.hpp` (lines 16–17) & `src/utils.cpp` (lines 50–54)**:
   ```cpp
   bool distance_trigger(Vector2 target_pos, Vector2 entity_pos,
                         float trigger_distance) {
     float distance = target_pos.distance_squared_to(entity_pos);
     return distance < (trigger_distance * trigger_distance);
   }
   ```
   - Returns `bool` back through `Bullet::collision` to `CallOfGodyArena::_process`.

---

## 4. R2: Per-File-Pair Subagent Coordination & Central JSON Map (`arch_map.json`)

### 4.1 Per-File-Pair Subagent Ownership Model
- **One Subagent Per File Pair**: Every `<name>.hpp` + `<name>.cpp` pair in `include/` and `src/` is owned by a dedicated subagent:
  1. `settings` (`include/settings.hpp`, `src/settings.cpp`)
  2. `utils` (`include/utils.hpp`, `src/utils.cpp`)
  3. `assets` (`include/assets.hpp`, `src/assets.cpp`)
  4. `entities` (`include/entities.hpp`, `src/entities.cpp`)
  5. `arena` (`include/arena.hpp`, `src/arena.cpp`)
  6. `register_types` (`include/register_types.hpp`, `src/register_types.cpp`)
  - Any future module (e.g., `weapons`, `hud`, `spawner`) gets its own `<name>.hpp`/`<name>.cpp` pair and corresponding subagent.
- **Clean Headers Rule**: `.hpp` files remain **100% clean** C++ headers—never inject graph comments, node IDs, JSON tags, or coordination metadata into `.hpp` files. All architecture metadata lives exclusively in `arch_map.json`.
- **Context-Minimal Lookup (No Full-File Reading & No Duplicate Code)**:
  - Before writing or modifying code, a subagent queries `arch_map.json` via `arch.py --command ...` (read-only CLI) to inspect existing helpers, signatures, parameter order, containers, and callers/callees.
  - Example: If `arena` needs a new enemy collision check, the `arena` subagent checks `arch_map.json` -> sees `entities::Bullet::collision` and `utils::distance_trigger` already exist -> avoids duplicating distance math and coordinates only the needed interface change with the `entities` / `utils` subagents.
- **Coordination Flow**:
  - **Top-down requirement tracing**: `arena` -> `entities` -> `utils` / `assets` (and `settings`), following real call dependencies.
  - **Parallel execution**: Once `arch_map.json` signatures/contracts are agreed, disjoint file-pair subagents can edit their `.hpp`/`.cpp` pairs in parallel without merge conflicts.
  - **Sync**: Each pair subagent updates only its own pair's `file_pairs`, `nodes`, and `connections` entries in `arch_map.json` (or verifies them with `arch.py --diff`).

### 4.2 Central JSON Architecture Map Schema (`arch_map.json`)

`a:\Call_Of_Gody\arch_map.json` is the single source of truth for both multi-agent lookup and the `arch.py` GUI.

#### Top-Level Schema
```json
{
  "schema_version": "1.0",
  "project": "Call_Of_Gody",
  "ui_state": {
    "camera": { "x": 0.0, "y": 0.0, "zoom": 1.0 },
    "font": { "family": "Consolas", "style": "Regular", "size": 14, "path": "" },
    "highlight_mode": "keep",
    "selected_node_id": null,
    "legend_visible": true,
    "color_codes": {
      "file_pairs": {
        "settings": "#6C757D",
        "utils": "#2A9D8F",
        "assets": "#E76F51",
        "entities": "#E9C46A",
        "arena": "#457B9D",
        "register_types": "#8E5EA2"
      },
      "types": {
        "Vector2": "#4CC9F0",
        "float": "#4895EF",
        "int": "#4361EE",
        "bool": "#F72585",
        "String": "#F9C74F",
        "std::string": "#F9844A",
        "Color": "#90BE6D",
        "Rect2": "#43AA8B",
        "Ref<T>": "#B5179E",
        "Node2D": "#7209B7",
        "container": "#FFB703",
        "enum": "#FB8500"
      }
    }
  },
  "file_pairs": {
    "<pair_name>": {
      "hpp": "include/<pair_name>.hpp",
      "cpp": "src/<pair_name>.cpp",
      "subagent_role": "<pair_name> pair owner",
      "includes": {
        "hpp_local": [],
        "hpp_system": [],
        "cpp_local": [],
        "cpp_system": []
      }
    }
  },
  "nodes": [
    {
      "id": "<pair>::<symbol_or_qualified_name>",
      "file_pair": "<pair_name>",
      "kind": "class | struct | enum | function | method | global | container",
      "name": "<short_name>",
      "parent": "<parent_node_id_or_null>",
      "return_type": "<type_or_null>",
      "parameters": [
        { "name": "<param_name>", "type": "<param_type>" }
      ],
      "members": [
        { "name": "<member_name>", "type": "<member_type>", "default_value": "<literal_or_null>" }
      ],
      "containers": [
        {
          "name": "<var_name>",
          "container_type": "std::vector | std::unordered_map | std::bitset | c_array | Ref",
          "element_or_kv_types": ["<T_or_K>", "<V_optional>"],
          "capacity": "<N_or_null>",
          "scope": "global | member | local"
        }
      ],
      "enum_values": [],
      "source_ref": {
        "hpp_lines": [1, 1],
        "cpp_lines": [1, 1]
      },
      "gui": {
        "x": 0.0,
        "y": 0.0,
        "width": 280.0,
        "height": 160.0,
        "color_key": "<pair_name>",
        "collapsed": false
      }
    }
  ],
  "connections": [
    {
      "id": "<unique_edge_id>",
      "from_node": "<source_node_id>",
      "from_port": "<member | param | return | symbol>",
      "to_node": "<target_node_id>",
      "to_port": "<param | member | callee>",
      "data_type": "<type_string>",
      "relation": "param_flow | member_read | member_write | call | include | container_element",
      "highlighted": false
    }
  ]
}
```

#### Concrete JSON Excerpt: `Bullet::collision` -> `distance_trigger`
```json
{
  "nodes": [
    {
      "id": "entities::Bullet",
      "file_pair": "entities",
      "kind": "struct",
      "name": "Bullet",
      "parent": null,
      "return_type": null,
      "parameters": [],
      "members": [
        { "name": "pos", "type": "Vector2", "default_value": null },
        { "name": "angle", "type": "float", "default_value": "0.0f" },
        { "name": "seeking", "type": "bool", "default_value": "false" },
        { "name": "seek_d", "type": "float", "default_value": "150.0f" },
        { "name": "index", "type": "int", "default_value": "0" },
        { "name": "size_r", "type": "int", "default_value": "5" },
        { "name": "damage", "type": "int", "default_value": "70" },
        { "name": "speed", "type": "float", "default_value": "0.0f" },
        { "name": "units", "type": "int", "default_value": "0" },
        { "name": "penetration", "type": "int", "default_value": "2" }
      ],
      "containers": [],
      "enum_values": [],
      "source_ref": { "hpp_lines": [14, 31], "cpp_lines": [20, 54] },
      "gui": { "x": 620.0, "y": 120.0, "width": 280.0, "height": 260.0, "color_key": "entities", "collapsed": false }
    },
    {
      "id": "entities::Bullet::collision",
      "file_pair": "entities",
      "kind": "method",
      "name": "collision",
      "parent": "entities::Bullet",
      "return_type": "bool",
      "parameters": [
        { "name": "t_size", "type": "int" },
        { "name": "t_pos", "type": "Vector2" }
      ],
      "members": [],
      "containers": [],
      "enum_values": [],
      "source_ref": { "hpp_lines": [30, 30], "cpp_lines": [38, 40] },
      "gui": { "x": 940.0, "y": 160.0, "width": 260.0, "height": 130.0, "color_key": "entities", "collapsed": false }
    },
    {
      "id": "utils::distance_trigger",
      "file_pair": "utils",
      "kind": "function",
      "name": "distance_trigger",
      "parent": null,
      "return_type": "bool",
      "parameters": [
        { "name": "target_pos", "type": "Vector2" },
        { "name": "entity_pos", "type": "Vector2" },
        { "name": "trigger_distance", "type": "float" }
      ],
      "members": [],
      "containers": [],
      "enum_values": [],
      "source_ref": { "hpp_lines": [16, 17], "cpp_lines": [50, 54] },
      "gui": { "x": 1280.0, "y": 160.0, "width": 280.0, "height": 140.0, "color_key": "utils", "collapsed": false }
    }
  ],
  "connections": [
    {
      "id": "e_arena_bullet_collision_size",
      "from_node": "arena::CallOfGodyArena::_process",
      "from_port": "z.size_r",
      "to_node": "entities::Bullet::collision",
      "to_port": "t_size",
      "data_type": "int",
      "relation": "param_flow",
      "highlighted": false
    },
    {
      "id": "e_arena_bullet_collision_pos",
      "from_node": "arena::CallOfGodyArena::_process",
      "from_port": "z.pos",
      "to_node": "entities::Bullet::collision",
      "to_port": "t_pos",
      "data_type": "Vector2",
      "relation": "param_flow",
      "highlighted": false
    },
    {
      "id": "e_bullet_collision_to_dist_target",
      "from_node": "entities::Bullet::collision",
      "from_port": "t_pos",
      "to_node": "utils::distance_trigger",
      "to_port": "target_pos",
      "data_type": "Vector2",
      "relation": "param_flow",
      "highlighted": false
    },
    {
      "id": "e_bullet_pos_to_dist_entity",
      "from_node": "entities::Bullet",
      "from_port": "pos",
      "to_node": "utils::distance_trigger",
      "to_port": "entity_pos",
      "data_type": "Vector2",
      "relation": "member_read",
      "highlighted": false
    },
    {
      "id": "e_bullet_size_to_dist_trigger",
      "from_node": "entities::Bullet::collision",
      "from_port": "t_size + Bullet::size_r",
      "to_node": "utils::distance_trigger",
      "to_port": "trigger_distance",
      "data_type": "float",
      "relation": "param_flow",
      "highlighted": false
    }
  ]
}
```

---

## 5. R3: Planned `agents.md` Coding & Design Conventions

`a:\Call_Of_Gody\agents.md` will be written for a developer with a **Python + raylib** background (~90% understood C++ syntax), giving clear rules so any AI agent writes idiomatic `Call_Of_Gody` C++17 code without surprising syntax.

### 5.1 Mandatory C++ Style Rules
1. **Zero-Arrow-Operator Rule (`->` Strictly Forbidden)**:
   - Never use `->` in `include/` or `src/`.
   - Always dereference raw pointers into references (`T &ref = *ptr;`) and `Ref<T>` into references (`T &obj = *my_ref.ptr();`), then use `.` dot syntax—just like Python and Godot `Ref` helpers in `src/assets.cpp`.
   - Keep all low-level Godot pointer/instance-ID plumbing isolated inside `src/assets.cpp`.
2. **In-Class Default Member Initializers (No Colon Initializer Lists)**:
   - Declare defaults directly in `.hpp` (`float speed = 300.0f;`, `int size_r = 5;`).
   - Initialize runtime values with normal assignments inside `.cpp` constructor bodies `{ pos = start_pos; ... }` rather than C++ `: pos(start_pos), ...` initializer lists.
3. **Pythonic Entity Methods & Game Loop**:
   - Keep clean method names on entities (`.move()`, `.seek()`, `.chasing()`, `.collision()`, `.draw()`, `.update()`, `.handle_input()`) so `src/arena.cpp` reads cleanly like `Call_Of_Pyray`.
4. **~90% Python + raylib Familiarity Subset**:
   - **Prefer**: `std::vector<T>`, `std::unordered_map<K, V>`, `std::bitset<N>`, `std::string` / Godot `String`, range-for loops (`for (auto &z : enemies)`), `struct`/`class` with public defaults, `O(1)` swap-and-pop removal (`std::swap(v[i], v.back()); v.pop_back();`), and squared-distance checks (`distance_squared_to`).
   - **Avoid**: complex template metaprogramming, custom operator overloading, multiple inheritance, heavy nested lambdas where named helpers are clearer, and raw pointer arithmetic outside `src/assets.cpp`.
   - **Quick Reference for the Remaining ~10% C++ Syntax**: Explain concisely in `agents.md` what `&` (reference/alias, no copy), `const` (read-only guarantee), `static_cast<T>(x)` (explicit Python `float(x)`/`int(x)`), `extern` (shared global across `.cpp` files), `.hpp`/`.cpp` declaration-vs-definition split, and `GDCLASS(Class, Base)` mean.

### 5.2 raylib-to-Godot Mental Model Table (for `agents.md`)
| Python / raylib Concept | `Call_Of_Gody` Equivalent | File Location |
|---|---|---|
| `DrawCircleV(pos, r, color)` | `active_canvas().draw_circle(pos, size_r, YELLOW_C)` | `src/entities.cpp` |
| `DrawTextureV(tex, pos, WHITE)` | `active_canvas().draw_texture(tex, pos)` | `src/entities.cpp` |
| `DrawLineEx(...)` | `canvas.draw_line(pos, direction, BLACK_C, 2.0f)` | `src/entities.cpp` |
| `TextFormat("...", ...)` | Godot `vformat("...", ...)` | `src/arena.cpp` |
| `IsKeyDown` / `IsKeyReleased` | `CONTROLS::is_active(Action)` / `CONTROLS::is_released(Action)` (`std::bitset<11> inputs` + `prev`) | `include/utils.hpp`, `src/utils.cpp` |
| `while (!WindowShouldClose())` | `CallOfGodyArena::_process(double delta)` + `_draw()` | `src/arena.cpp` |

### 5.3 Reconciliation Notes for Existing `.agents/` Docs
During planning, four concrete mismatches were observed between `.agents/` (`README.md`, `CODE_STYLE_AND_KEYBOARD_RULES.md`, `ARCHITECTURE_AND_TRANSLATION_GUIDE.md`) and the actual C++ codebase. `agents.md` (and a post-`potato` `.agents/` cleanup task) must reconcile these explicitly:
1. **`text_format(...)` vs `vformat(...)`**: `.agents/` mentions `text_format(...)` in `utils.hpp`, whereas the real code uses Godot's built-in `vformat(...)` in `src/arena.cpp` (and `String::num_int64` in `src/entities.cpp`).
2. **`paused` / `mute` toggles**: `.agents/ARCHITECTURE_AND_TRANSLATION_GUIDE.md` mentions `paused` (`P`) and `mute` (`M`), which are not implemented in `Action`, `CONTROLS`, or `arena.cpp` yet.
3. **`CONTROLS` representation**: `.agents/` describes a "2-map (`inputs` + `released`)" design, whereas the real `CONTROLS` in `include/utils.hpp` uses two `std::bitset<11>` fields (`prev` and `inputs`) with `is_active(Action)` and `is_released(Action)`.
4. **`.draw()` signatures & asset loader location**: `.agents/` describes `.draw(godot::Node2D &canvas)` and places `load_assets`/`unload_assets` in `utils`, whereas the real codebase places asset/audio/canvas helpers in `assets.hpp`/`assets.cpp` and uses `active_canvas()` inside parameterless `.draw()` methods (`Bullet::draw()`, `Ammo::draw()`, `Enemy::draw()`, except `Character::draw(float w, float h)`).

### 5.4 Multi-Agent, Path-Agnostic, & Language Rules in `agents.md`
- **Before coding**: Query `arch_map.json` via `python arch.py --command "<symbol_or_intent>"`; do not read unrelated files in full.
- **Clean `.hpp` rule**: Never write graph/agent notes in `.hpp` files.
- **After coding**: Run `python arch.py --diff` to verify `include/` and `src/` match `arch_map.json`, then update only the owned pair's JSON entries (or sync cleanly).
- **Path-agnostic & English-only**: Zero hardcoded drive letters in configs/scripts; all code, identifiers, comments, and docs in English.

---

## 6. R4: Planned `arch.py` Node-Graph GUI & CLI (`from pyray import *`)

`a:\Call_Of_Gody\arch.py` is a standalone Python 3 tool built with raylib Python (`from pyray import *`) that operates in two modes:
1. **Interactive ComfyUI-Style Node-Graph GUI** (default when launched without CLI-only flags: `python arch.py`)
2. **Headless CLI** (`--command` / `--commands` / `--comand` and `--diff`), which never opens a raylib window.

### 6.1 ComfyUI-Style Node-Graph GUI Specification
- **Data Binding**: Loads `arch_map.json` on startup and writes back GUI edits atomically (pretty-printed `indent=2`) so git diffs stay clean.
- **Visual Node Cards**:
  - Dark-canvas grid background (`draw_line` grid scaling smoothly with camera zoom).
  - Each symbol/module node renders as a rounded card (`draw_rectangle_rounded`) with:
    - Color-coded header bar by `file_pair` + badge for `kind` (`class`, `struct`, `enum`, `function`, `method`, `global`, `container`).
    - **Left ports (Inputs)**: function/method parameters (`name: type`) and incoming member/include dependencies.
    - **Right ports (Outputs & Members)**: return type (`return: type`), struct/class fields (`pos: Vector2`), enum values, and container slots (`vector<Bullet>`, `unordered_map<string, SFX>`, `bitset<11>`).
    - **Container Pills**: Explicit visual tags for `std::vector`, `std::unordered_map`, `std::bitset`, `Ref<T>`, and fixed C-arrays (`[2]`, `[5]`).
  - **Directed Connections**: Smooth cubic-bezier curves (`draw_spline_bezier_cubic` or segmented bezier) from `from_port` (right) to `to_port` (left) with directional arrowheads and type-colored wires.

#### Mandatory Controls & UI Features
1. **Zoom (`+` / `-` Keys & Mousewheel Cursor-Anchored Zoom)**:
   - **Mousewheel** (`get_mouse_wheel_move()`): Zooms smoothly around `get_mouse_position()`, keeping the world point directly under the mouse cursor fixed on screen:
     ```python
     # Screen -> World before zoom change, adjust zoom (clamped e.g. 0.15..3.0),
     # then adjust camera target/offset so world_under_cursor stays at mouse_pos.
     ```
   - **`+` and `-` Keys**: `KEY_EQUAL` / `KEY_KP_ADD` zooms in; `KEY_MINUS` / `KEY_KP_SUBTRACT` zooms out (anchored at cursor if over canvas, or viewport center).
2. **Left Mouse Button (LMB) Only for Node Grab/Move & Connections**:
   - **Grab & Move Nodes**: Pressing and dragging `MOUSE_BUTTON_LEFT` on a node header/body moves that node in world space (snapping/updating `gui.x`, `gui.y` and persisting to `arch_map.json` on release).
   - **Create Directed Connections**: Pressing `MOUSE_BUTTON_LEFT` on a port starts a live bezier wire preview to the mouse cursor; releasing `MOUSE_BUTTON_LEFT` over a compatible target port adds a new directed edge to `arch_map.json["connections"]`.
   - **Select / Inspect / Disconnect**: Clicking a node or wire with `MOUSE_BUTTON_LEFT` selects it (showing details/actions such as delete selected edge via toolbar button or `Delete`/`Backspace`), while dragging `MOUSE_BUTTON_LEFT` on empty canvas background pans the graph (or middle/right mouse pan as secondary convenience, keeping all node-move and connect interactions strictly LMB).
3. **Connection Highlight Toggles**:
   - Top toolbar toggle controls to:
     - **Keep Highlighted** (`highlight_mode = "keep"`): Clicking a node or edge locks/keeps its connected incoming & outgoing wires highlighted (bright high-alpha glow, thicker stroke, dimmed unrelated wires) until cleared or toggled.
     - **Disable Highlight** (`highlight_mode = "off"`): Disables all connection highlighting so every edge renders uniformly with no highlight emphasis.
   - Persists `ui_state.highlight_mode` and edge `highlighted` flags in `arch_map.json`.
4. **`R` Key (`KEY_R`) Fit & Center All Nodes**:
   - Computes the axis-aligned bounding box of all nodes (`min_x`, `min_y`, `max_x`, `max_y`), computes the uniform zoom factor that fits all nodes inside the viewport with comfortable padding (excluding the top toolbar), and centers the camera on the bounding-box midpoint.
5. **System Fonts Size & Style Submenu**:
   - Top toolbar `Fonts` button toggles a dropdown/panel submenu that:
     - Scans OS system font directories (`C:\Windows\Fonts` on Windows; `/usr/share/fonts` & `~/.local/share/fonts` on Linux; `/System/Library/Fonts` & `/Library/Fonts` on macOS) for `.ttf` / `.otf` files, grouping by font family and style (e.g., Regular, Bold, Italic, Mono).
     - Provides font size controls (`-` / `+` buttons and quick preset sizes e.g. `12, 14, 16, 18, 20, 24`).
     - Reloads the raylib `Font` cleanly via `load_font_ex` (unloading the previous custom font) and persists `{family, style, size, path}` into `arch_map.json["ui_state"]["font"]`.
6. **Color Codes & Legend**:
   - Consistent color palette stored in `arch_map.json["ui_state"]["color_codes"]`:
     - Node header colors distinguish the 6 file pairs (`settings`, `utils`, `assets`, `entities`, `arena`, `register_types`) and any new pairs.
     - Port & wire colors distinguish data types (`Vector2`, `float`, `int`, `bool`, `String`, `std::string`, `Color`, `Rect2`, `Ref<T>`, `Node2D`, `container`, `enum`).
   - Toggleable on-screen **Color Legend** panel showing every file-pair color and type/container color.

### 6.2 CLI Mode Specification

#### 1. Read-Only Lookup (`--command`, `--commands`, `--comand`)
- **All three flags** (`--command`, `--commands`, and the typo alias `--comand`) are registered in `argparse` and behave identically.
- **Strictly Read-Only**: Lookup queries must **never** modify `arch_map.json`, `include/`, or `src/`.
- **Supported Query Patterns**:
  - Symbol/Node lookup: e.g. `python arch.py --command "Bullet::collision"` or `--comand "distance_trigger"`
  - File-pair summary: e.g. `python arch.py --commands "pair entities"`
  - Intent-oriented edit guidance: e.g.
    - `add <Target>` (shows exact insertion location, enclosing class/namespace/file lines, and connected nodes/callers)
    - `modify <Symbol>` (shows exact declaration + definition snippet, line numbers, parameters/containers, and all upstream callers + downstream callees that would be impacted)
    - `delete <Symbol>` (shows exact declaration + definition lines to remove and every dependent connection/file that references it)
- **Output Contract**: Prints:
  1. Target node(s) and exact file paths + line numbers (`include/<name>.hpp:L..L`, `src/<name>.cpp:L..L`),
  2. Exact extracted code snippet(s) from those lines (never dumping unrelated files),
  3. Containers / members touched,
  4. Connected upstream callers/inputs and downstream callees/outputs/files from `arch_map.json`.

#### 2. Internal Source-vs-JSON Diff Command (`--diff` / `--command diff`)
- Accessible via `python arch.py --diff` (and `python arch.py --command diff` as an alias so agents using `--command` find it seamlessly).
- **Strictly Read-Only** by default: compares the live C++ codebase (`include/*.hpp`, `src/*.cpp`) directly against `arch_map.json`.
- **What the Parser Extracts & Compares**:
  - File pairs present on disk vs `arch_map.json["file_pairs"]`
  - `#include` directives (local vs Godot/STL)
  - `class` / `struct` / `enum` declarations and enum values
  - Member variables and global/extern variables
  - Containers (`std::vector<T>`, `std::unordered_map<K, V>`, `std::bitset<N>`, `Ref<T>`, fixed C-arrays `T[N]`)
  - Function and method signatures (return type, ordered parameter types & names)
  - Function/method call edges across pairs (e.g., `Bullet::collision` calling `distance_trigger`)
- **Diff Report Sections**:
  - `[MISSING_IN_JSON]`: Symbols, includes, containers, or connections present in `include/`/`src/` but absent from `arch_map.json`.
  - `[STALE_IN_JSON]`: Entries in `arch_map.json` that no longer exist in `include/`/`src/`.
  - `[SIGNATURE_MISMATCH]`: Return type, parameter count, parameter type, parameter order (e.g. `(int, Vector2)` vs `(Vector2, int)`), or container element type mismatches.
- **Exit Code**: Returns `0` when `include/` + `src/` match `arch_map.json`, and non-zero (`1`) when drift exists so agents and verification scripts can gate on synchronization.

---

## 7. Post-`potato` Implementation Roadmap (Do Not Execute Until Confirmed)

Once the user replies **`potato`**, implementation proceeds in disjoint, verifiable milestones:

1. **Milestone 1 — `a:\Call_Of_Gody\agents.md` (and `.agents/` alignment)**:
   - Author `agents.md` with the Zero-Arrow-Operator rule, Python + raylib ~90% C++ conventions, raylib-to-Godot table, `.agents/` reconciliation notes, and `arch.py` workflow commands.
2. **Milestone 2 — `a:\Call_Of_Gody\arch_map.json`**:
   - Populate the complete central JSON map for all 6 existing file pairs (`settings`, `utils`, `assets`, `entities`, `arena`, `register_types`), all classes/structs/enums/globals/containers, exact line ranges, and directed parameter-level connections (verified via `Bullet::collision` -> `distance_trigger` and every other cross-file edge).
3. **Milestone 3 — `a:\Call_Of_Gody\arch.py`**:
   - Implement the `from pyray import *` ComfyUI-style node-graph GUI (cursor-anchored wheel & `+`/`-` zoom, LMB-only node drag & port connection, connection highlight keep/disable toggles, `R` fit/center all, system fonts size/style submenu, color codes + legend, atomic JSON saves) and the headless CLI (`--command` / `--commands` / `--comand` read-only lookup and `--diff` source-vs-JSON verification).
4. **Milestone 4 — End-to-End Verification**:
   - Run `python arch.py --diff` (expects exit code `0`, zero drift), test `--command` / `--commands` / `--comand` on `Bullet::collision` and `CallOfGodyArena::_process`, and verify the `arch.py` GUI renders and persists JSON edits cleanly without touching `include/` or `src/`.

---

**STOP GATE**: Work is paused at this plan (`a:\Call_Of_Gody\arch_plan.md`). Reply **`potato`** to authorize implementing `agents.md`, `arch_map.json`, and `arch.py`.
