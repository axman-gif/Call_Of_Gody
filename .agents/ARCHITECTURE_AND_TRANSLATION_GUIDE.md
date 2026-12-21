# Architecture & Translation Guide: From `CallOfRay` & `Call_Of_Pyray` to `Call_Of_Gody` (Godot 4.7 C++17 / Vulkan)

This guide explains how the original raylib (`CallOfRay`) and Python (`Call_Of_Pyray`) projects map directly to Godot 4.7 C++17 (`Call_Of_Gody`). For coding rules and `arch.py` workflow commands, see [`../agents.md`](../agents.md) and [`CODE_STYLE_AND_KEYBOARD_RULES.md`](./CODE_STYLE_AND_KEYBOARD_RULES.md).

---

## 1. File-by-File Mapping (All 6 Live `.hpp` / `.cpp` Pairs)

| Original `CallOfRay` / `Call_Of_Pyray` File | Live `Call_Of_Gody` Pair | Role in the Project |
|---|---|---|
| `include/settings.hpp` & `src/settings.cpp` (`settings.py`) | `include/settings.hpp` & `src/settings.cpp` | Global viewport dimensions (`WIDTH`, `HEIGHT`, `FPS`), gameplay tuning (`fontsize`, `fontsize2`, `my_size`, `starting_life`, `starting_zombies`), system flags (`global_angle`, `game_over`), and normalized RGBA color palette (`WHITE_C`..`PURPLE_C`, `SKIN_COLORS[5]`). |
| `include/utils.hpp` & `src/utils.cpp` (`utils.py`) | `include/utils.hpp` & `src/utils.cpp` | Vector trigonometry and math (`rotate_pt`, `move_pt`, `chase`, `two_points_distance`, `out_of_range`, `distance_trigger`), RNG (`get_random_value`, `random_sprite`, `happened`), path helper (`name_from_path`), `TIMER`, `enum Action` (11 keys), and `struct CONTROLS` (`std::bitset<11> prev, inputs`). |
| *(Split out for Godot engine isolation)* | `include/assets.hpp` & `src/assets.cpp` | Isolates all Godot singletons (`engine()`, `input()`, `renderer()`), arena/canvas pointer-ID plumbing (`set_active_arena`, `clear_active_arena`, `set_active_canvas`, `clear_active_canvas`, `active_canvas()`, `quit_scene()`), Vulkan info (`get_graphics_api_version()`), text measurement (`get_text_width()`), `AudioStreamPlayer` ID helpers (`create_audio_player`, `audio_play`, `audio_stop`, `audio_is_playing`, `audio_set_pitch`), and asset lifecycle (`load_assets()`, `unload_assets()`, `zombie_atlas`, `zombie_rects[2]`, `zombie_sprites[2]`, `player_sprite`, `Gun`, `gun_half_size`, `ammo_box`, `default_font`). |
| `include/entities.hpp` & `src/entities.cpp` (`entities.py`) | `include/entities.hpp` & `src/entities.cpp` | Entity types `Bullet`, `Ammo`, `Enemy` (with `drop_chance = 7.0f`), `Character`, and `SFX` (holding `uint64_t player_id`), plus global pools `active_bullets`, `enemies`, `active_ammo`, and `plays`. Parameterless `.draw()` methods (and `Character::draw(float w, float h)`) render via `active_canvas()`. |
| `src/main.cpp` (`Call_Of_Pyray.py`) | `include/arena.hpp` & `src/arena.cpp` | Replaces `int main()` and `while (!WindowShouldClose())` with `godot::CallOfGodyArena` (`GDCLASS(CallOfGodyArena, Node2D)`), implementing `_ready()`, `_exit_tree()`, `_process(double delta)`, `_draw()`, and `cleanup()`. |
| *(N/A in raylib/Python)* | `include/register_types.hpp` & `src/register_types.cpp` | Registers `CallOfGodyArena` with Godot 4.7's `ClassDB` on `MODULE_INITIALIZATION_LEVEL_SCENE`, calls `unload_assets()` on module teardown, and exports `call_of_gody_library_init`. |
| *(N/A in raylib/Python)* | `.clangd`, `CMakeLists.txt`, `arch_map.json`, `arch.py` | Path-agnostic build (`CMAKE_EXPORT_COMPILE_COMMANDS ON`, `GLOB_RECURSE` over `src/*.cpp` and `include/*.hpp`), `clangd` navigation (`CompilationDatabase: build`), central JSON architecture map, and GUI/CLI tooling. |

---

## 2. How the Game Loop Works (`main()` vs. `CallOfGodyArena`)

In **Godot 4.7 C++ (`Call_Of_Gody`)**, the engine manages the Vulkan window and swapchain, calling lifecycle methods on `CallOfGodyArena`:

1. **`_ready()`**:
   - Resets `game_over`, `active_bullets`, `enemies`, `active_ammo`, and `plays`.
   - Reads real viewport dimensions from `get_viewport_rect()` into `WIDTH` and `HEIGHT`.
   - Calls `set_active_arena(get_instance_id())`, `load_assets()`, and `get_graphics_api_version()`.
   - Spawns `player` (`Character(center)`) and `starting_zombies` `Enemy` instances.
   - Initializes `bgm` and `SFXS` (`"rifle"`, `"shotgun"`, `"pistol"`, `"death"`, `"clipping"`), starts `bgm.play()` when not in editor hint mode, and calls `queue_redraw()`.
2. **`_process(double delta)`**:
   - Syncs `WIDTH`/`HEIGHT` from `get_viewport_rect()`, handles `engine().is_editor_hint()`, and keeps `bgm` looping.
   - Computes `last_frame_ms = delta * 1000.0f`, clamped `frame = min(last_frame_ms, 1000.0f / 60.0f)`, and `dt = frame / 1000.0f`.
   - Updates `player.update(frame)`, polls `player.actions.get_input()`, clears `plays`, and runs `player.handle_input(dt)` (handling movement, aiming, `SEEK` toggle on `A`, `RIFLE` on `F`, `SHOTGUN` on `S`, `RESET` on `R`, `QUIT` on `Q`, fire-rate adjustments on `PLUS`/`MINUS`, and debug enemy spawn on `PLUS`).
   - Calls `quit_scene()` if `game_over` is set.
   - Updates `zombie.chasing(player.pos, frame)`, processes bullet out-of-range checks, `b.seek(...)` / `b.move(...)`, `b.collision(z.size_r, z.pos)`, zombie death + `happened(z.drop_chance)` ammo drops, magnetic ammo (`ammo.seek(...)` + `ammo.collision(player.pos, player.size)` with swap-and-pop removal), dynamic `SFXS` delays/pitches/playback/stopping, calls `player.actions.reset()`, and calls `queue_redraw()`.
3. **`_draw()`**:
   - Binds the active canvas via `set_active_canvas(get_instance_id())` and clears it with `clear_active_canvas()` at the end.
   - Draws the `RED_C` background, `player.draw(WIDTH, HEIGHT)`, `active_ammo`, `active_bullets`, `enemies`, distance/bullet status text (`vformat(...)`), and the translucent HUD overlay (`FPS`, `Enemies`, `Fire Rates`, `Seeking (A)`, `Frame`, `Bullets`, `Mag`, `API`).
4. **`_exit_tree()` / `~CallOfGodyArena()`**:
   - Calls `cleanup()` to clear entity containers/maps, clear the active arena ID, and call `unload_assets()`.
