# 🧟 Call Of Gody (Godot 4.7 C++17 / Vulkan Forward+)

[![Godot 4.7 GDExtension](https://img.shields.io/badge/Godot-4.7%20GDExtension-478CBF?style=flat-square&logo=godotengine&logoColor=white)](https://godotengine.org/)
[![C++17](https://img.shields.io/badge/C%2B%2B-17-00599C?style=flat-square&logo=cplusplus&logoColor=white)](https://en.cppreference.com/w/cpp/17)
[![Vulkan Forward+](https://img.shields.io/badge/Renderer-Vulkan%20Forward%2B-AC162C?style=flat-square&logo=vulkan&logoColor=white)](https://www.vulkan.org/)
[![Syntax: 100% Dot (.) | No ->](https://img.shields.io/badge/Syntax-100%25%20Dot%20%28.%29%20%7C%20No%20--%3E-2EA44F?style=flat-square)](./GODOT_CPP_DOT_VS_ARROW_GRIMOIRE.md)
[![CMake 3.17+](https://img.shields.io/badge/Build-CMake%203.17%2B-064F8C?style=flat-square&logo=cmake&logoColor=white)](https://cmake.org/)
[![Python 3.8+ Tooling](https://img.shields.io/badge/Tooling-Python%203.8%2B-3776AB?style=flat-square&logo=python&logoColor=white)](./arch_plan.md)
[![Platforms: Windows | Linux | macOS | Android](https://img.shields.io/badge/Platforms-Windows%20%7C%20Linux%20%7C%20macOS%20%7C%20Android-555555?style=flat-square)](./call_of_gody.gdextension)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-D22128?style=flat-square&logo=apache&logoColor=white)](./LICENSE)

> 🎯 High-performance, beginner-friendly 2D top-down zombie survival shooter built in [C++17](https://en.cppreference.com/w/cpp/17) with the official [Godot Engine](https://godotengine.org/) C++ API ([`godot-cpp`](https://github.com/godotengine/godot-cpp) / [GDExtension](https://docs.godotengine.org/en/stable/tutorials/scripting/cpp/gdextension_cpp_example.html)) powered by **[Vulkan](https://www.vulkan.org/)**.

| Project Attribute | Current Configuration |
|---|---|
| ⚙️ **Language Standard** | [C++17](https://en.cppreference.com/w/cpp/17) (`CXX_STANDARD 17`, `CXX_EXTENSIONS OFF`) |
| 🧩 **GDExtension Target** | `GODOTCPP_API_VERSION "4.7"` (`compatibility_minimum = "4.4"` in [`call_of_gody.gdextension`](./call_of_gody.gdextension)) |
| 🔥 **Project / Renderer** | [Godot](https://godotengine.org/) `4.8` / `Forward Plus` [Vulkan](https://www.vulkan.org/) ([`project.godot`](./project.godot), `1280x720` default viewport) |
| ⌨️ **C++ Syntax Policy** | 100% Dot (`.`) operator in [`include/`](./include/) and [`src/`](./src/) (`->` strictly forbidden — see [Grimoire](./GODOT_CPP_DOT_VS_ARROW_GRIMOIRE.md)) |
| 🗺️ **Architecture Map** | 6 C++17 file pairs, 118 nodes, 6 stages, 338 connections ([`arch_map.json`](./arch_map.json)) |
| 📜 **License** | [Apache License, Version 2.0](./LICENSE) |

---

## 🧭 Project Overview & Philosophy

**Call Of Gody** is a native 2D top-down zombie survival shooter implemented as a [Godot GDExtension](https://docs.godotengine.org/en/stable/tutorials/scripting/cpp/gdextension_cpp_example.html) (`libcall_of_gody`) using [`godot-cpp`](https://github.com/godotengine/godot-cpp) and the **[Vulkan](https://www.vulkan.org/) (`Forward+`)** rendering backend.

### ⌨️ Designed for C++ Beginners, Python/Raylib Developers & International Keyboards

1. **🚫 Strict Zero-Arrow Rule (`->` is Forbidden)**:
   Typing `->` on many international keyboard layouts interrupts coding flow. Every line of C++ in [`include/`](./include/) and [`src/`](./src/) uses **100% dot (`.`) syntax** via C++ reference binding (`Input &inpt = input(); inpt.is_key_pressed(...);`) and pointer dereferencing (`*ref.ptr()`). All low-level Godot singleton lookups, `ObjectDB::get_instance`, `Object::cast_to`, `memnew`, and raw pointer null-checks are isolated inside [`src/assets.cpp`](./src/assets.cpp).
2. **🐍 Python-Like Readability + ⚡ C++17 Performance** *(familiar to [Python](https://www.python.org/) & [raylib](https://www.raylib.com/) developers)*:
   - **Concise Entity Methods**: `Bullet`, `Ammo`, `Enemy`, `Character`, and `SFX` expose clean, Pythonic methods such as `.move(dt)`, `.seek(...)`, `.chasing(...)`, `.collision(...)`, `.update(...)`, and `.draw(...)`, keeping the main loop in [`src/arena.cpp`](./src/arena.cpp) short and readable.
   - **Bitset Input Controller (`CONTROLS`)**: [`include/utils.hpp`](./include/utils.hpp) defines `enum Action` (11 actions) and `struct CONTROLS` backed by `std::bitset<11> prev` and `std::bitset<11> inputs`, providing `is_active(Action)` (held) and `is_released(Action)` (single-frame release edge).
   - **Clean C++17 Idioms**: Uses in-class default member initializers (no constructor colon initializer lists), Godot `vformat(...)` and `String::num_int64(...)` for text formatting, contiguous `std::vector<T>` pools, squared-distance checks (`distance_squared_to` inside `distance_trigger`) to avoid `sqrt` in hot loops, and runtime `Image::blit_rect` + `AtlasTexture` stitching (`zombie_atlas`, `zombie_sprites[2]`).
   - **Pool Removal**: `active_ammo` uses $O(1)$ swap-and-pop (`std::swap(active_ammo[a], active_ammo.back()); active_ammo.pop_back();`), while `enemies` and `active_bullets` currently use `erase(begin() + idx)` in [`src/arena.cpp`](./src/arena.cpp).
3. **🛠️ Path-Agnostic IDE & Build Setup**:
   - Uses [`.clangd`](./.clangd) ([clangd](https://clangd.llvm.org/) — `CompilationDatabase: build`, `-xc++`, `-std=c++17`) paired with [`CMakeLists.txt`](./CMakeLists.txt) ([CMake](https://cmake.org/) — `CMAKE_EXPORT_COMPILE_COMMANDS ON`), containing zero hardcoded drive letters or user-specific paths.
   - [`CMakeLists.txt`](./CMakeLists.txt) uses `file(GLOB_RECURSE PROJECT_SOURCES CONFIGURE_DEPENDS "src/*.cpp" "include/*.hpp")` so adding a new `.hpp`/`.cpp` file pair requires no manual CMake edits.

---

## 📚 Documentation Hub & Companion Guides

| Document | Topic |
|---|---|
| 📖 [`README.md`](./README.md) | Main project overview, gameplay features, controls, defaults, build steps, and repo layout |
| 🪄 [`GODOT_CPP_DOT_VS_ARROW_GRIMOIRE.md`](./GODOT_CPP_DOT_VS_ARROW_GRIMOIRE.md) | Side-by-side pedagogical Godot C++ reference comparing Dot (`.`) vs. Arrow (`->`) syntax |
| 🗺️ [`arch_plan.md`](./arch_plan.md) | Architecture map system ([`arch.py`](./arch.py), [`nodes_system/`](./nodes_system/), [`arch_map.json`](./arch_map.json)) design, GUI, CLI & swarm |
| 🤖 [`agents.md`](./agents.md) | Authoritative AI agent & developer conventions, Zero-Arrow rule, and [`arch.py`](./arch.py) workflow |
| 🗂️ [`.agents/README.md`](./.agents/README.md) | Index of `.agents/` guides, repository documentation, and [`nodes_system/`](./nodes_system/) tooling |
| 🔄 [`.agents/ARCHITECTURE_AND_TRANSLATION_GUIDE.md`](./.agents/ARCHITECTURE_AND_TRANSLATION_GUIDE.md) | File-pair architecture map and raylib/Python-to-Godot 4.7 C++ game-loop guide for `Call_Of_Gody` |
| 📏 [`.agents/CODE_STYLE_AND_KEYBOARD_RULES.md`](./.agents/CODE_STYLE_AND_KEYBOARD_RULES.md) | Strict `.` dot syntax, C++17 rules, bitset `CONTROLS`, and [`arch.py`](./arch.py) hygiene |

> 🌐 To browse all Markdown documentation offline with a rendered table of contents and search filter, open [`index.html`](./index.html) directly in your browser (or regenerate its embedded manifest with `python -B scripts/sync_docs.py` via [`scripts/sync_docs.py`](./scripts/sync_docs.py)).

---

## ✨ Key Features

- 🎯 **Ballistics & Homing Bullets (*Seeking Mode*)**:
  - Projectiles spawn with randomized accuracy spread cones (`rifle_accuracy = 2` -> `±6°`, `shotgun_accuracy = 6` -> `±18°`).
  - Toggleable homing mode (<kbd>A</kbd> release): in-flight bullets check the closest zombie and, when within `Bullet::seek_d` (`150.0f`, `6 * my_size`), bend toward the target via `Bullet::seek(dt, z.pos)`.
- 🔫 **Dual Arsenal with Live Fire-Rate Tuning & Dynamic SFX**:
  - **Assault Rifle (<kbd>F</kbd>)**: Continuous automatic fire (`r_fire_rate = 10.0` shots/s default, `±6°` spread, consumes `1` bullet per shot). Plays `SFXS["rifle"]` (`pistol` is also preloaded in `SFXS` and `plays`, and [`src/arena.cpp`](./src/arena.cpp) dynamically switches `SFXS["rifle"].delay` between `50.0f` when `r_fire_rate > 10.0f` and `0.0f` when `r_fire_rate <= 10.0f`).
  - **Shotgun (<kbd>S</kbd>)**: 5-pellet buckshot spread (`s_fire_rate = 0.5` shots/s default, `±18°` spread, consumes up to `5` bullets). [`src/arena.cpp`](./src/arena.cpp) dynamically adjusts `SFXS["shotgun"].delay` around `s_fire_rate > 5.0f`.
  - **Real-Time Cadence Control**: Hold <kbd>F</kbd> or <kbd>S</kbd> together with <kbd>+</kbd> or <kbd>-</kbd> during combat to adjust weapon fire rates on the fly.
- 🧲 **Magnetic Loot Pickup & Dry-Fire Audio**:
  - Defeated zombies have a `7.0%` chance (`Enemy::drop_chance = 7.0f` in [`include/entities.hpp`](./include/entities.hpp) / [`src/entities.cpp`](./src/entities.cpp)) to drop an `Ammo` crate (`+50` rounds).
  - The survivor's magnetic field (`player.magnet = 100` px) pulls nearby crates into the player via `Ammo::seek(player.pos, player.magnet, dt)` and `Ammo::collision(player.pos, player.size)`.
  - Attempting to fire with `mag <= 0` triggers the dry-fire `clipping` sound (`SFXS["clipping"]`).
- 🧟 **Dynamic Zombie Swarm & Runtime Texture Atlas**:
  - `load_assets()` in [`src/assets.cpp`](./src/assets.cpp) loads [`zombie_face_male.png`](./assets/Textures/zombie_face_male.png) and [`zombie_face_female.png`](./assets/Textures/zombie_face_female.png), decompresses VRAM-compressed formats if needed (`is_compressed()` -> `decompress()`), converts to `Image::FORMAT_RGBA8`, stitches them into `zombie_atlas` via `Image::blit_rect`, uploads a single `ImageTexture`, and wraps each region in an `AtlasTexture` (`zombie_sprites[2]`). Fallback solid-color textures are generated automatically if any texture fails to load.
  - Zombies detect and chase the player within `Enemy::detect_d = 200.0f` via `Enemy::chasing(player.pos, frame)`. (`Enemy::draw_label()` is implemented in [`src/entities.cpp`](./src/entities.cpp) using `String::num_int64(life)` and is currently commented out in `CallOfGodyArena::_draw()`.)
- 📊 **Real-Time Vulkan HUD**:
  - Renders a translucent HUD panel showing **FPS**, **Enemies**, **Rifle & Shotgun Fire Rates**, **Seeking (A): ON/OFF**, **Frame (ms)**, **Bullets**, **Mag**, and **API** (graphics driver, API version, and GPU adapter from `get_graphics_api_version()`), plus center-screen frame/bullet and closest-zombie distance readouts.

---

## 🎮 Game Controls

All 11 inputs are polled in `CONTROLS::get_input()` ([`src/utils.cpp`](./src/utils.cpp)) using `enum Action` (`TURN_L`, `TURN_R`, `FORWARD`, `BACKWARD`, `PLUS`, `MINUS`, `SEEK`, `SHOTGUN`, `RIFLE`, `RESET`, `QUIT`) and evaluated in `Character::handle_input(float dt)` ([`src/entities.cpp`](./src/entities.cpp)).

| Key / Combination | Trigger Mode | Action Description |
|---|---|---|
| <kbd>Left</kbd> / <kbd>Right</kbd> Arrows | Held (`is_active`) | 🔄 Rotate survivor and aiming line counter-clockwise / clockwise (`180°/s`) |
| <kbd>Up</kbd> / <kbd>Down</kbd> Arrows | Held (`is_active`) | 🏃 Move forward / backward along the current aiming direction (`300 px/s`) |
| <kbd>F</kbd> | Held (`is_active`) | 🔫 Fire **Rifle** (`1` bullet per shot, `±6°` spread) |
| <kbd>S</kbd> | Held (`is_active`) | 💥 Fire **Shotgun** (5-pellet spread blast, `±18°` spread, up to `5` bullets) |
| <kbd>A</kbd> | On Release (`is_released`) | 🎯 Toggle homing bullets (**Seeking ON / OFF**) |
| <kbd>F</kbd> + <kbd>+</kbd> (`KP_ADD`, `=`, `+`) | Held (`is_active`) | ⬆️ Increase Rifle fire rate (`+1.0` shots/s) |
| <kbd>F</kbd> + <kbd>-</kbd> (`KP_SUBTRACT`, `-`) | Held (`is_active`) | ⬇️ Decrease Rifle fire rate (`-1.0` shots/s, min `1.0`) |
| <kbd>S</kbd> + <kbd>+</kbd> (`KP_ADD`, `=`, `+`) | Held (`is_active`) | ⬆️ Increase Shotgun fire rate (`+0.1` shots/s) |
| <kbd>S</kbd> + <kbd>-</kbd> (`KP_SUBTRACT`, `-`) | Held (`is_active`) | ⬇️ Decrease Shotgun fire rate (`-0.1` shots/s, min `0.1`) |
| <kbd>+</kbd> *(without <kbd>F</kbd> or <kbd>S</kbd>)* | Held (`is_active`) | 🧟 **Spawn Zombie Horde**: Spawns `100` new zombies at random positions |
| <kbd>R</kbd> | On Release (`is_released`) | 🔁 **Restart Match**: Resets zombies (`starting_zombies = 5`), bullets, ammo, fire rates, mag (`1000`), and player position |
| <kbd>Q</kbd> / Close Window | On Release (`is_released`) | 🚪 **Quit Game** cleanly via `quit_scene()` (`SceneTree::quit()`) |

---

## ⚙️ Default Gameplay & Engine Parameters

Defined in [`include/settings.hpp`](./include/settings.hpp), [`src/settings.cpp`](./src/settings.cpp), [`include/entities.hpp`](./include/entities.hpp), and [`src/entities.cpp`](./src/entities.cpp):

| C++ Variable | Default Value | Description |
|---|---|---|
| `WIDTH`, `HEIGHT` | `1280.0f × 720.0f` | 🖥️ Viewport dimensions synced each frame from `get_viewport_rect().size` |
| `player.speed` | `300.0f` px/s | 🏃 Survivor forward/backward movement speed |
| `player.angle_spd` | `180.0f` deg/s | 🔄 Survivor rotation speed |
| `player.mag` | `1000` | 📦 Initial ammunition count in magazine |
| `player.magnet` | `100` px | 🧲 Magnetic attraction radius for dropped ammo crates |
| `player.r_fire_rate` | `10.0f` shots/s | 🔫 Rifle fire rate (accuracy `2` -> `±6°`) |
| `player.s_fire_rate` | `0.5f` shots/s | 💥 Shotgun fire rate (accuracy `6` -> `±18°`, 5 pellets) |
| `player.seeking` | `false` (`OFF`) | 🎯 Homing bullet toggle (`Bullet::seek_d = 150.0f`, i.e. `6 * my_size`) |
| `Bullet::damage` | `70` | 💢 Damage dealt per bullet hit (`size_r = 5`, `penetration = 2`) |
| `starting_zombies` | `5` | 🧟 Number of zombies spawned at startup and on reset (<kbd>R</kbd>) |
| `starting_life` | `200` | ❤️ Starting HP per zombie (`Enemy::speed = 150.0f`, `Enemy::detect_d = 200.0f`) |
| `Enemy::drop_chance` | `7.0f` (`7.0%`) | 🎁 Probability for a killed zombie to drop an `Ammo` crate (`+50` rounds) |
| `RED_C` | `Color(1, 0, 0, 1)` | 🎨 Crimson arena background color |

---

## 🛠️ Building & Running the Project

### 📋 Prerequisites

- 🎮 **[Godot Engine 4.7+](https://godotengine.org/download/)** executable
- ⚙️ **[C++17 Compiler](https://en.cppreference.com/w/cpp/17)** ([MSYS2 MinGW-w64](https://www.msys2.org/) GCC, Clang, or MSVC)
- 🏗️ **[CMake 3.17+](https://cmake.org/)** and **[Ninja](https://ninja-build.org/)** (or Make / Visual Studio generator)
- 🐍 **[Python 3.8+](https://www.python.org/downloads/)** (for [`godot-cpp`](https://github.com/godotengine/godot-cpp) source builds if needed, and for [`arch.py`](./arch.py) / [`scripts/sync_docs.py`](./scripts/sync_docs.py))

### 🚀 Build Steps

1. **🔨 Configure and compile the C++17 GDExtension library**:
   ```powershell
   cmake -B build -G Ninja -DCMAKE_BUILD_TYPE=Release
   cmake --build build -j 8
   ```
   - [`CMakeLists.txt`](./CMakeLists.txt) exports `build/compile_commands.json` for [`.clangd`](./.clangd), uses prebuilt [MSYS2](https://www.msys2.org/) [`godot-cpp`](https://github.com/godotengine/godot-cpp) when available (or falls back to `build/godot-cpp-src`, `build/_deps/godot-cpp-src`, or `FetchContent`), and writes `bin/libcall_of_gody.dll` (or `.so` / `.dylib` on Linux/macOS; `bin/android/arm64-v8a/libcall_of_gody.so` on Android).
2. **▶️ Open or Play in Godot**:
   - Open the repository folder in [Godot](https://godotengine.org/) and press <kbd>F5</kbd> (**Play**) to run [`scenes/main.tscn`](./scenes/main.tscn).

---

## 🗺️ Architecture Map & Developer Tooling (`arch.py` & `nodes_system/`)

- 🧩 **Interactive Graph & CLI ([`arch.py`](./arch.py))**: A thin (`<= 250` lines) facade over 19 cohesive modules in [`nodes_system/`](./nodes_system/) backed by [`arch_map.json`](./arch_map.json) (6 file pairs, 118 nodes, 6 stages, 338 connections). See [`arch_plan.md`](./arch_plan.md) and [`agents.md`](./agents.md) for full details.
  - Run `python -B arch.py` to launch the [Raylib](https://www.raylib.com/) visual node-graph editor (supports stage containers, loop nodes, type-validated connections, Godot STL safety checks, <kbd>Ctrl</kbd>+<kbd>Z</kbd>/<kbd>Ctrl</kbd>+<kbd>Y</kbd> undo/redo, and atomic saves).
  - Run read-only queries before editing:
    ```powershell
    python -B arch.py --command "Bullet::collision"
    python -B arch.py --command "pair entities"
    python -B arch.py --command swarm
    python -B arch.py --diff
    ```
- 📖 **Documentation Viewer & Sync ([`index.html`](./index.html) & [`scripts/sync_docs.py`](./scripts/sync_docs.py))**:
  - `python -B scripts/sync_docs.py` scans all project-authored `.md` files and updates the embedded manifest inside [`index.html`](./index.html).
  - `python -B scripts/sync_docs.py --check` verifies [`index.html`](./index.html) matches all `.md` files on disk.

---

## 📁 Repository Directory Structure

```plaintext
Call_Of_Gody/
├── .agents/                                   # AI agent guides & translation docs
│   ├── README.md                              # Index of .agents/ and project docs
│   ├── ARCHITECTURE_AND_TRANSLATION_GUIDE.md  # File-pair architecture & raylib/Python -> Godot 4.7 guide
│   └── CODE_STYLE_AND_KEYBOARD_RULES.md       # Dot-syntax C++17 rules & bitset CONTROLS guide
├── assets/                                    # Game audio & textures (note: C++ loads "res://assets/<filename>" with fallback textures)
│   ├── BGMs/                                  # Background music tracks (.ogg + .import)
│   ├── SFXs/                                  # Weapon, dry-fire & zombie death SFX (.ogg + .import)
│   └── Textures/                              # Sprites & icons (.png, .ico + .import)
├── bin/                                       # Compiled GDExtension binaries (libcall_of_gody.dll, android/arm64-v8a/libcall_of_gody.so)
├── build/                                     # CMake build artifacts, compile_commands.json & extension_api.json
├── include/                                   # C++17 Header Files (.hpp)
│   ├── arena.hpp                              # CallOfGodyArena (GDCLASS Node2D) declaration
│   ├── assets.hpp                             # Godot singletons, active_canvas(), audio ID helpers & shared asset declarations
│   ├── entities.hpp                           # Bullet, Ammo, Enemy, Character & SFX declarations
│   ├── register_types.hpp                     # GDExtension module init/uninit declarations
│   ├── settings.hpp                           # Screen constants, color palette & tuning externs
│   └── utils.hpp                              # Math helpers, TIMER, enum Action & bitset CONTROLS
├── nodes_system/                              # Modular Python architecture-map package (19 modules across Waves 1-8)
├── scenes/
│   └── main.tscn                              # Main scene instantiating CallOfGodyArena
├── scripts/
│   └── sync_docs.py                           # Repo .md scanner & index.html manifest sync/check CLI
├── src/                                       # C++17 Implementation Files (.cpp)
│   ├── arena.cpp                              # _ready(), _exit_tree(), _process(), _draw() & Vulkan HUD
│   ├── assets.cpp                             # Isolated pointer/ID plumbing, audio helpers, load_assets() & unload_assets()
│   ├── entities.cpp                           # Entity methods (.move, .seek, .chasing, .collision, .draw) & SFX
│   ├── register_types.cpp                     # GDREGISTER_CLASS(CallOfGodyArena) & teardown unload_assets()
│   ├── settings.cpp                           # Normalized RGBA Colors & gameplay defaults
│   └── utils.cpp                              # Trigonometry, RNG, TIMER & 11-action bitset CONTROLS
├── tests/
│   ├── test_docs_viewer.py                    # Acceptance & CDP browser tests for index.html / scripts/sync_docs.py
│   └── test_nodes_system.py                   # Unit & contract suite for arch.py / nodes_system/
├── .clangd                                    # Path-agnostic clangd config pointing to CompilationDatabase: build
├── agents.md                                  # Authoritative developer & AI agent conventions
├── arch.py                                    # Architecture map GUI & headless CLI entrypoint
├── arch_map.json                              # Persistent architecture graph (file_pairs, nodes, stages, connections)
├── arch_plan.md                               # Architecture map system documentation
├── call_of_gody.gdextension                   # GDExtension library manifest (compatibility_minimum = "4.4")
├── CMakeLists.txt                             # CMake build script with GLOB_RECURSE auto-discovery
├── GODOT_CPP_DOT_VS_ARROW_GRIMOIRE.md         # Pedagogical Dot (.) vs. Arrow (->) Godot C++ guide
├── index.html                                 # Offline-capable internal Markdown documentation viewer
├── LICENSE                                    # Apache License 2.0
├── project.godot                              # Godot project configuration (Forward Plus, 1280x720)
└── README.md                                  # Main project documentation (this file)
```
