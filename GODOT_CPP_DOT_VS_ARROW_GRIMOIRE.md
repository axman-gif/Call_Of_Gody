# The Godot 4.7 C++ Dual-Syntax Grimoire: Dot (`.`) vs. Arrow (`->`)

> A pedagogical reference to the Godot 4.7 C++ API (`godot-cpp`) featuring side-by-side syntax comparisons for every engine subsystem used in **Call Of Gody**.
>
> Back to [Main `README.md`](./README.md) | See also [Authoritative Conventions (`agents.md`)](./agents.md)

---

## Table of Contents

1. [Why Two Syntaxes? (The Philosophy Behind This Grimoire)](#why-two-syntaxes-the-philosophy-behind-this-grimoire)
2. [Raylib & Python to Godot 4.7 C++ Rosetta Stone](#raylib--python-to-godot-47-c-rosetta-stone)
3. [Core Rule: How to Turn Any Pointer or `Ref<T>` into Dot (`.`) Syntax](#core-rule-how-to-turn-any-pointer-or-reft-into-dot--syntax)
4. [Subsystem 1: Engine Singletons (`Input`, `Engine`, `RenderingServer`, `ThemeDB`)](#subsystem-1-engine-singletons-input-engine-renderingserver-themedb)
5. [Subsystem 2: Reference-Counted Resources (`Ref<Image>`, `Ref<Texture2D>`, `Ref<Font>`, `Ref<AudioStream>`)](#subsystem-2-reference-counted-resources-refimage-reftexture2d-reffont-refaudiostream)
6. [Subsystem 3: Dynamic Texture Atlas Stitching (`Image::blit_rect` & `AtlasTexture`)](#subsystem-3-dynamic-texture-atlas-stitching-imageblit_rect--atlastexture)
7. [Subsystem 4: SceneTree Nodes, `memnew`, and ID-Based Audio (`assets.cpp` & `SFX`)](#subsystem-4-scenetree-nodes-memnew-and-id-based-audio-assetscpp--sfx)
8. [Subsystem 5: 2D Vulkan Canvas Drawing (`CanvasItem::_draw`, Transforms, Shapes & Text)](#subsystem-5-2d-vulkan-canvas-drawing-canvasitem_draw-transforms-shapes--text)
9. [Subsystem 6: Bitset `CONTROLS` (`enum Action`) & Entity Methods](#subsystem-6-bitset-controls-enum-action--entity-methods)

---

## Why Two Syntaxes? (The Philosophy Behind This Grimoire)

In standard C++, whenever a function returns a **pointer** (such as `godot::Input *`) or a **smart reference wrapper** (such as `godot::Ref<godot::Texture2D>`), most documentation online uses the **arrow operator (`->`)** to call methods on that object.

However:
- On many international keyboard layouts, typing `->` repeatedly interrupts your coding flow.
- For developers coming from Python, using `.` everywhere makes C++ in `Call_Of_Gody` read much more like Python.

In **Call Of Gody**, **the arrow operator (`->`) is strictly forbidden anywhere in `include/` and `src/`**. All pointer dereferencing, singleton lookups, `ObjectDB::get_instance`, `Object::cast_to`, and `memnew` plumbing are isolated inside `src/assets.cpp`, while gameplay files (`utils.cpp`, `entities.cpp`, `arena.cpp`) stay 100% dot-syntax.

At the same time, official Godot C++ tutorials and engine headers frequently use `->`. This guide shows **both styles side by side**:
- **Version A — Dot (`.`) Syntax**: The reference-based style actually used in `Call Of Gody` (`include/` and `src/`).
- **Version B — Arrow (`->`) Syntax**: The external C++ pointer style shown solely so you can read third-party tutorials and translate them into Version A.

---

## Raylib & Python to Godot 4.7 C++ Rosetta Stone

How common **raylib** and **Python** game-loop primitives map to **Call Of Gody** (Godot 4.7 C++17):

| Raylib / Python Concept | Godot 4.7 C++ (`Call_Of_Gody`) | Live Location |
|---|---|---|
| `InitWindow(WIDTH, HEIGHT, ...)` | Configured in `project.godot` (`1280x720`, `Forward Plus`) + `CallOfGodyArena::_ready()` | `project.godot`, `src/arena.cpp` |
| `while (!WindowShouldClose())` | `CallOfGodyArena::_process(double delta)` + `queue_redraw()` + `_draw()` | `src/arena.cpp` |
| `CloseWindow()` | `quit_scene()` (`ObjectDB::get_instance` -> `node.get_tree()` -> `tree.quit()`) | `src/assets.cpp`, `src/arena.cpp` |
| `GetFrameTime()` | `delta` clamped to `frame = min(delta * 1000.0f, 1000.0f / 60.0f)` ms; `dt = frame / 1000.0f` | `src/arena.cpp` |
| `GetScreenWidth()` / `GetScreenHeight()` | `get_viewport_rect().size` synced into `WIDTH` and `HEIGHT` | `src/arena.cpp` |
| `GetFPS()` | `engine().get_frames_per_second()` | `src/assets.cpp`, `src/arena.cpp` |
| `glGetString(0x1F02)` | `get_graphics_api_version()` via `RenderingServer` | `src/assets.cpp`, `src/arena.cpp` |
| `GetRandomValue(min, max)` | `get_random_value(min_val, max_val)` (`UtilityFunctions::randi_range`) | `src/utils.cpp` |
| `TextFormat("FPS: %d", fps)` / `f"FPS: {fps}"` | Godot `vformat("FPS: %d", fps)` and `String::num_int64(life)` | `src/arena.cpp`, `src/entities.cpp` |
| `DEG2RAD` / `math.radians(angle)` | `Math::deg_to_rad(angle)` | `src/utils.cpp`, `src/entities.cpp` |
| `IsKeyDown(KEY_...)` | `input().is_key_pressed(KEY_...)` -> `actions.is_active(Action)` (`std::bitset<11> inputs`) | `src/utils.cpp`, `src/entities.cpp` |
| `IsKeyReleased(KEY_...)` | `prev.test(action) && !inputs.test(action)` -> `actions.is_released(Action)` | `src/utils.cpp`, `src/entities.cpp` |
| `LoadImage("assets/...")` | `ResourceLoader::load(...)` or `Image::load_from_file("res://assets/...")` | `src/assets.cpp` |
| `GenImageColor(w, h, BLANK)` | `Image::create_empty(w, h, false, Image::FORMAT_RGBA8)` + `atlas_img.fill(...)` | `src/assets.cpp` |
| `ImageDraw(&dst, src, sRec, dRec, WHITE)` | `atlas_img.blit_rect(src_ref, src_rect_i, dst_top_left_i)` | `src/assets.cpp` |
| `LoadTextureFromImage(img)` | `ImageTexture::create_from_image(img)` + `AtlasTexture` (`zombie_sprites[2]`) | `src/assets.cpp` |
| `LoadSound("assets/...")` | `ResourceLoader::load(...)` or `AudioStreamOggVorbis::load_from_file(...)` | `src/assets.cpp` |
| `PlaySound(s)` / `StopSound(s)` | `audio_play(player_id)` / `audio_stop(player_id)` wrapped by `SFX` | `src/assets.cpp`, `src/entities.cpp` |
| `IsSoundPlaying(s)` | `audio_is_playing(player_id)` via `SFX::is_playing() const` | `src/assets.cpp`, `src/entities.cpp` |
| `ClearBackground(RED_C)` | `draw_rect(Rect2(0.0f, 0.0f, WIDTH, HEIGHT), RED_C, true)` | `src/arena.cpp` |
| `DrawCircleV(pos, r, col)` | `active_canvas().draw_circle(pos, size_r, YELLOW_C)` | `src/entities.cpp` |
| `DrawLineEx(p1, p2, thick, col)` | `canvas.draw_line(pos, direction, BLACK_C, 2.0f)` | `src/entities.cpp` |
| `DrawTexture(tex, x, y, WHITE)` | `active_canvas().draw_texture(tex, Vector2(x, y))` | `src/entities.cpp` |
| `DrawTexturePro(Gun, ..., angle, ...)` | `canvas.draw_set_transform(sight, Math::deg_to_rad(angle))` + `canvas.draw_texture(Gun, -gun_half_size)` | `src/entities.cpp` |
| `MeasureText(txt, size)` | `get_text_width(text, size)` (`(*default_font.ptr()).get_string_size(...).x`) | `src/assets.cpp` |
| `DrawText(txt, x, y, size, col)` | `draw_string(default_font, pos, text, HORIZONTAL_ALIGNMENT_LEFT, -1.0f, size, col)` | `src/entities.cpp`, `src/arena.cpp` |

---

## Core Rule: How to Turn Any Pointer or `Ref<T>` into Dot (`.`) Syntax

In C++, `ptr->method()` is shorthand for `(*ptr).method()`. Binding a C++ reference (`T &ref = *ptr;`) once lets you write pure dot (`.`) calls across every subsequent line.

### Pattern 1: Raw Pointers (`T *`)

```cpp
// Version A: Dot (.) Operator via C++ Reference Binding (Used in Call Of Gody)
Input *input_ptr = Input::get_singleton();
if (input_ptr != nullptr) {
  Input &inpt = *input_ptr;
  bool left = inpt.is_key_pressed(KEY_LEFT);
  bool right = inpt.is_key_pressed(KEY_RIGHT);
}

// Version B: Arrow (->) Operator (External Tutorial Style — Forbidden in Call Of Gody)
Input *input_ptr = Input::get_singleton();
if (input_ptr != nullptr) {
  bool left = input_ptr->is_key_pressed(KEY_LEFT);
  bool right = input_ptr->is_key_pressed(KEY_RIGHT);
}
```

### Pattern 2: Godot Smart References (`Ref<T>`)

Godot's `Ref<T>` manages reference-counted resources (`Image`, `Texture2D`, `AudioStream`, `Font`). Calling `.ptr()` returns the underlying `T *`, which you dereference into a `const T &` or `T &` reference:

```cpp
// Version A: Dot (.) Operator via (*ref.ptr()) Reference Binding (Used in src/assets.cpp)
if (Gun.is_valid()) {
  const Texture2D &gun_tex = *Gun.ptr();
  gun_half_size = {static_cast<float>(gun_tex.get_width()) / 2.0f,
                   static_cast<float>(gun_tex.get_height()) / 2.0f};
}

// Version B: Arrow (->) Operator via Ref<T>::operator->() (External Tutorial Style)
if (Gun.is_valid()) {
  gun_half_size = {static_cast<float>(Gun->get_width()) / 2.0f,
                   static_cast<float>(Gun->get_height()) / 2.0f};
}
```

---

## Subsystem 1: Engine Singletons (`Input`, `Engine`, `RenderingServer`, `ThemeDB`)

In `Call Of Gody`, singleton pointer dereferencing lives in `include/assets.hpp` and `src/assets.cpp` (`engine()`, `input()`, `renderer()`, `get_graphics_api_version()`, and `load_assets()`). Gameplay code simply calls `engine().get_frames_per_second()` or `input().is_key_pressed(...)`.

### Version A: Dot (.) Operator Syntax (`src/assets.cpp`)

```cpp
Engine &engine() { return *Engine::get_singleton(); }
Input &input() { return *Input::get_singleton(); }
RenderingServer &renderer() { return *RenderingServer::get_singleton(); }

String get_graphics_api_version() {
  RenderingServer *rs_ptr = RenderingServer::get_singleton();
  if (rs_ptr == nullptr) {
    return "Unknown";
  }

  RenderingServer &rs = *rs_ptr;
  String driver = rs.get_current_rendering_driver_name();
  String api_ver = rs.get_video_adapter_api_version();
  String gpu_name = rs.get_video_adapter_name();
  return driver + String(" ") + api_ver + String(" (") + gpu_name + String(")");
}

// Inside load_assets() in src/assets.cpp:
ThemeDB *theme_db_ptr = ThemeDB::get_singleton();
if (theme_db_ptr != nullptr) {
  ThemeDB &theme_db = *theme_db_ptr;
  default_font = theme_db.get_fallback_font();
}
```

### Version B: Arrow (->) Operator Syntax (External Tutorial Style)

```cpp
int current_fps = static_cast<int>(Engine::get_singleton()->get_frames_per_second());

RenderingServer *rs_ptr = RenderingServer::get_singleton();
if (rs_ptr != nullptr) {
  String driver = rs_ptr->get_current_rendering_driver_name();
  String api_ver = rs_ptr->get_video_adapter_api_version();
  String gpu_name = rs_ptr->get_video_adapter_name();
}

ThemeDB *theme_db_ptr = ThemeDB::get_singleton();
if (theme_db_ptr != nullptr) {
  default_font = theme_db_ptr->get_fallback_font();
}
```

---

## Subsystem 2: Reference-Counted Resources (`Ref<Image>`, `Ref<Texture2D>`, `Ref<Font>`, `Ref<AudioStream>`)

Heavy assets inherit from `RefCounted` and are stored in `Ref<T>` globals declared in `include/assets.hpp` (`zombie_atlas`, `zombie_sprites[2]`, `player_sprite`, `Gun`, `ammo_box`, `default_font`). `src/assets.cpp` exposes `get_text_width(...)` and `active_canvas()` so `Enemy::draw_label() const` in `src/entities.cpp` stays completely free of raw pointers.

### Version A: Dot (.) Operator Syntax (`src/assets.cpp` & `src/entities.cpp`)

```cpp
// In src/assets.cpp:
float get_text_width(const String &text, int size) {
  if (default_font.is_null()) {
    return 0.0f;
  }
  const Font &font_obj = *default_font.ptr();
  return font_obj.get_string_size(text, HORIZONTAL_ALIGNMENT_LEFT, -1.0f, size).x;
}

// In src/entities.cpp:
void Enemy::draw_label() const {
  if (default_font.is_null()) {
    return;
  }
  String label = String::num_int64(life);
  Vector2 label_pos(pos.x - get_text_width(label, fontsize) / 2.0f,
                    pos.y + size_r + 5 + fontsize);
  active_canvas().draw_string(default_font, label_pos, label,
                              HORIZONTAL_ALIGNMENT_LEFT, -1.0f, fontsize,
                              YELLOW_C);
}
```

### Version B: Arrow (->) Operator Syntax (External Tutorial Style)

```cpp
void Enemy::draw_label(Node2D *canvas, const Ref<Font> &font) const {
  if (font.is_null() || canvas == nullptr) {
    return;
  }
  String label = String::num_int64(life);
  float width = font->get_string_size(label, HORIZONTAL_ALIGNMENT_LEFT, -1.0f, fontsize).x;
  Vector2 label_pos(pos.x - width / 2.0f, pos.y + size_r + 5 + fontsize);
  canvas->draw_string(font, label_pos, label, HORIZONTAL_ALIGNMENT_LEFT, -1.0f, fontsize, YELLOW_C);
}
```

---

## Subsystem 3: Dynamic Texture Atlas Stitching (`Image::blit_rect` & `AtlasTexture`)

In `src/assets.cpp`, `load_assets()` loads `zombie_face_male.png` and `zombie_face_female.png`, decompresses VRAM-compressed textures (such as Android ETC2/ASTC) before pixel manipulation, converts to `Image::FORMAT_RGBA8`, blits both faces side-by-side into `zombie_atlas`, and wraps each region in an `AtlasTexture` inside `zombie_sprites[2]`.

### Version A: Dot (.) Operator Syntax (`src/assets.cpp`)

```cpp
if (z1_ref.is_valid() && z2_ref.is_valid()) {
  Image &z1 = *z1_ref.ptr();
  Image &z2 = *z2_ref.ptr();

  if (z1.is_compressed()) { z1.decompress(); }
  if (z2.is_compressed()) { z2.decompress(); }
  if (z1.get_format() != Image::FORMAT_RGBA8) { z1.convert(Image::FORMAT_RGBA8); }
  if (z2.get_format() != Image::FORMAT_RGBA8) { z2.convert(Image::FORMAT_RGBA8); }

  int z1_w = z1.get_width();
  int z1_h = z1.get_height();
  int z2_w = z2.get_width();
  int z2_h = z2.get_height();

  Ref<Image> atlas_img_ref =
      Image::create_empty(z1_w + z2_w, std::max(z1_h, z2_h), false, Image::FORMAT_RGBA8);
  if (atlas_img_ref.is_valid()) {
    Image &atlas_img = *atlas_img_ref.ptr();
    atlas_img.fill({0.0f, 0.0f, 0.0f, 0.0f});
    zombie_rects[0] = {0.0f, 0.0f, static_cast<float>(z1_w), static_cast<float>(z1_h)};
    zombie_rects[1] = {static_cast<float>(z1_w), 0.0f, static_cast<float>(z2_w), static_cast<float>(z2_h)};
    atlas_img.blit_rect(z1_ref, Rect2i(0, 0, z1_w, z1_h), Vector2i(0, 0));
    atlas_img.blit_rect(z2_ref, Rect2i(0, 0, z2_w, z2_h), Vector2i(z1_w, 0));
    zombie_atlas = ImageTexture::create_from_image(atlas_img_ref);

    for (int i = 0; i < 2; i++) {
      Ref<AtlasTexture> sprite;
      sprite.instantiate();
      AtlasTexture &atlas_tex = *sprite.ptr();
      atlas_tex.set_name(name_from_path(zombie_paths[i]));
      atlas_tex.set_atlas(zombie_atlas);
      atlas_tex.set_region(zombie_rects[i]);
      zombie_sprites[i] = sprite;
    }
  }
}
```

### Version B: Arrow (->) Operator Syntax (External Tutorial Style)

```cpp
if (z1_ref.is_valid() && z2_ref.is_valid()) {
  if (z1_ref->is_compressed()) { z1_ref->decompress(); }
  if (z2_ref->is_compressed()) { z2_ref->decompress(); }
  if (z1_ref->get_format() != Image::FORMAT_RGBA8) { z1_ref->convert(Image::FORMAT_RGBA8); }
  if (z2_ref->get_format() != Image::FORMAT_RGBA8) { z2_ref->convert(Image::FORMAT_RGBA8); }

  int z1_w = z1_ref->get_width();
  int z1_h = z1_ref->get_height();
  int z2_w = z2_ref->get_width();
  int z2_h = z2_ref->get_height();

  Ref<Image> atlas_img_ref =
      Image::create_empty(z1_w + z2_w, std::max(z1_h, z2_h), false, Image::FORMAT_RGBA8);
  if (atlas_img_ref.is_valid()) {
    atlas_img_ref->fill({0.0f, 0.0f, 0.0f, 0.0f});
    atlas_img_ref->blit_rect(z1_ref, Rect2i(0, 0, z1_w, z1_h), Vector2i(0, 0));
    atlas_img_ref->blit_rect(z2_ref, Rect2i(0, 0, z2_w, z2_h), Vector2i(z1_w, 0));
    zombie_atlas = ImageTexture::create_from_image(atlas_img_ref);
  }
}
```

---

## Subsystem 4: SceneTree Nodes, `memnew`, and ID-Based Audio (`assets.cpp` & `SFX`)

Rather than storing raw `AudioStreamPlayer *` pointers inside `SFX`, `Call Of Gody` stores a `uint64_t player_id` (`Object::get_instance_id()`). `src/assets.cpp` isolates `memnew(AudioStreamPlayer)`, `parent.add_child(...)`, and `ObjectDB::get_instance(player_id)`, exposing clean ID helpers (`create_audio_player`, `audio_play`, `audio_stop`, `audio_is_playing`, `audio_set_pitch`) to `SFX` in `src/entities.cpp`.

### Version A: Dot (.) Operator Syntax (`src/assets.cpp` & `src/entities.cpp`)

```cpp
// In src/assets.cpp:
uint64_t create_audio_player(const String &res_path, float volume_linear) {
  Node *parent_ptr = Object::cast_to<Node>(ObjectDB::get_instance(active_arena_id));
  if (parent_ptr == nullptr) {
    return 0;
  }
  Node &parent = *parent_ptr;

  String node_name = name_from_path(res_path);
  AudioStreamPlayer *channel_ptr =
      Object::cast_to<AudioStreamPlayer>(parent.get_node_or_null(NodePath(node_name)));
  if (channel_ptr == nullptr) {
    channel_ptr = memnew(AudioStreamPlayer);
    AudioStreamPlayer &new_channel = *channel_ptr;
    new_channel.set_name(node_name);
    parent.add_child(channel_ptr);
  }

  AudioStreamPlayer &channel = *channel_ptr;
  float volume_db = (volume_linear > 0.001f) ? (20.0f * std::log10(volume_linear)) : -80.0f;
  channel.set_volume_db(volume_db);
  Ref<AudioStream> stream = load_ogg_asset(res_path);
  if (stream.is_valid()) {
    channel.set_stream(stream);
  }
  return channel.get_instance_id();
}

// In src/entities.cpp:
void SFX::play() { audio_play(player_id); }
bool SFX::is_playing() const { return audio_is_playing(player_id); }
```

### Version B: Arrow (->) Operator Syntax (External Tutorial Style)

```cpp
AudioStreamPlayer *create_audio_player_ptr(Node *parent, const String &res_path, float volume_linear) {
  AudioStreamPlayer *channel_ptr = memnew(AudioStreamPlayer);
  channel_ptr->set_name(name_from_path(res_path));
  float volume_db = (volume_linear > 0.001f) ? (20.0f * std::log10(volume_linear)) : -80.0f;
  channel_ptr->set_volume_db(volume_db);

  Ref<AudioStream> stream = AudioStreamOggVorbis::load_from_file(res_path);
  if (stream.is_valid()) {
    channel_ptr->set_stream(stream);
  }
  parent->add_child(channel_ptr);
  return channel_ptr;
}
```

---

## Subsystem 5: 2D Vulkan Canvas Drawing (`CanvasItem::_draw`, Transforms, Shapes & Text)

Inside `CallOfGodyArena::_draw()`, `set_active_canvas(get_instance_id())` registers the current `Node2D` canvas so entity `.draw()` methods in `src/entities.cpp` can draw directly onto `active_canvas()` using pure dot syntax.

### Version A: Dot (.) Operator Syntax (`src/entities.cpp`)

```cpp
void Character::draw(float w, float h) const {
  Node2D &canvas = active_canvas();
  Vector2 direction = rotate_pt(pos, angle, std::hypot(w, h));
  canvas.draw_line(pos, direction, BLACK_C, 2.0f);
  canvas.draw_texture(player_sprite, {pos.x - my_size, pos.y - my_size});
  canvas.draw_set_transform(sight, Math::deg_to_rad(angle));
  canvas.draw_texture(Gun, -gun_half_size);
  canvas.draw_set_transform({0.0f, 0.0f});
}
```

### Version B: Arrow (->) Operator Syntax (External Tutorial Style)

```cpp
void Character::draw(Node2D *canvas, float w, float h) const {
  Vector2 direction = rotate_pt(pos, angle, std::hypot(w, h));
  canvas->draw_line(pos, direction, BLACK_C, 2.0f);
  canvas->draw_texture(player_sprite, {pos.x - my_size, pos.y - my_size});
  canvas->draw_set_transform(sight, Math::deg_to_rad(angle));
  canvas->draw_texture(Gun, -gun_half_size);
  canvas->draw_set_transform({0.0f, 0.0f});
}
```

---

## Subsystem 6: Bitset `CONTROLS` (`enum Action`) & Entity Methods

Instead of string-keyed maps, `include/utils.hpp` and `src/utils.cpp` implement `CONTROLS` using `enum Action` (11 values: `TURN_L`, `TURN_R`, `FORWARD`, `BACKWARD`, `PLUS`, `MINUS`, `SEEK`, `SHOTGUN`, `RIFLE`, `RESET`, `QUIT`) and two `std::bitset<11>` bitsets (`prev` and `inputs`), giving $O(1)$ bit lookups without heap allocations:

```cpp
// src/utils.cpp:
void CONTROLS::get_input() {
  Input &inpt = input();
  if (inpt.is_key_pressed(KEY_LEFT)) { inputs.set(TURN_L); }
  if (inpt.is_key_pressed(KEY_A))    { inputs.set(SEEK); }
  // ... remaining Action keys ...
}

void CONTROLS::reset() {
  prev = inputs;
  inputs.reset();
}

bool CONTROLS::is_active(Action action) const { return inputs.test(action); }

bool CONTROLS::is_released(Action action) const {
  return prev.test(action) && !inputs.test(action);
}
```

Entity methods in `src/entities.cpp` keep concise Pythonic signatures while using `distance_trigger` (squared-distance checks). Note the parameter-order difference between `Bullet::collision` and `Ammo::collision`, and note that `Enemy` has `.chasing(...)` (no `Enemy::collision` method):

```cpp
// Bullet: move, seek, and collision(int t_size, Vector2 t_pos)
void Bullet::seek(float dt, Vector2 t_pos) {
  if (distance_trigger(t_pos, pos, seek_d)) {
    float movement = speed * dt;
    pos = chase(t_pos, pos, movement);
  } else {
    float movement = speed * dt;
    pos = move_pt(pos, movement, angle);
  }
}

bool Bullet::collision(int t_size, Vector2 t_pos) const {
  return distance_trigger(t_pos, pos, static_cast<float>(t_size + size_r));
}

// Ammo: seek and collision(Vector2 t_pos, int t_size) — swapped parameter order!
bool Ammo::collision(Vector2 t_pos, int t_size) const {
  return distance_trigger(t_pos, pos, static_cast<float>(size_r + t_size));
}

// Enemy: chasing(Vector2 player_pos, float frame)
void Enemy::chasing(Vector2 player_pos, float frame) {
  float step = speed * frame / 1000.0f;
  if (distance_trigger(pos, player_pos, detect_d)) {
    pos = chase(player_pos, pos, step);
  }
}
```

---

Back to [Call Of Gody Main `README.md`](./README.md)
