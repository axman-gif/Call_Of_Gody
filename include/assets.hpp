#pragma once

#include "utils.hpp"

#include <cstdint>
#include <map>
#include <vector>

#include <godot_cpp/classes/engine.hpp>
#include <godot_cpp/classes/font.hpp>
#include <godot_cpp/classes/input.hpp>
#include <godot_cpp/classes/node2d.hpp>
#include <godot_cpp/classes/ref.hpp>
#include <godot_cpp/classes/rendering_server.hpp>
#include <godot_cpp/classes/texture2d.hpp>
#include <godot_cpp/variant/packed_string_array.hpp>
#include <godot_cpp/variant/rect2.hpp>
#include <godot_cpp/variant/string.hpp>
#include <godot_cpp/variant/vector2.hpp>

using namespace godot;

// --- Godot Engine Helpers (Dot-Syntax Friendly) ---
Engine &engine();
Input &input();
RenderingServer &renderer();

void set_active_arena(uint64_t node_id);
void clear_active_arena();

void set_active_canvas(uint64_t node_id);
void clear_active_canvas();
Node2D &active_canvas();

void quit_scene();
String get_graphics_api_version();
float get_text_width(const String &text, int size);

// --- Audio Player Helpers (Used Internally by SFX) ---
uint64_t create_audio_player(const String &res_path, float volume_linear);
void audio_play(uint64_t player_id);
void audio_stop(uint64_t player_id);
bool audio_is_playing(uint64_t player_id);
void audio_set_pitch(uint64_t player_id, float pitch);
void clear_audio_player(uint64_t player_id);

struct SFX {
  String name;
  uint64_t player_id = 0;
  TIMER timer;
  float length = 1000.0f;
  float delay = 0.0f;
  float pitch = 1.0f;
  bool play = false;

  SFX() = default;
  SFX(const String &res_path, float volume = 1.0f, float del = 0.0f,
      float len = 1000.0f, bool should_play = false);
  void update(float frame);
  void change_pitch();
  void play_bgm();
  void play_sfx();
  void stop(float max_time);
  bool is_playing() const;
};

struct CsvRow {
  int line_number = 0;
  String raw_line;
  PackedStringArray columns;
};

// --- Discovered Asset & Config Registries ---
extern std::map<String, String> config_paths;
extern std::map<String, String> texture_paths;
extern std::map<String, String> bgm_paths;
extern std::map<String, String> sfx_paths;
extern std::map<String, Ref<Texture2D>> textures;

String get_config_path(const String &bank_name);
Ref<Texture2D> get_texture(const String &key);
std::vector<CsvRow> read_csv_data_rows(const String &res_path);
void load_audio_bank(const String &bank_name,
                     const std::map<String, String> &discovered_paths,
                     std::map<String, SFX> &out_map);

// --- Shared Visual Assets ---
extern Ref<Texture2D> zombie_atlas;
extern std::vector<Rect2> zombie_rects;
extern std::vector<Ref<Texture2D>> zombie_sprites;
extern Ref<Texture2D> player_sprite;
extern Ref<Texture2D> Gun;
extern Vector2 gun_half_size;
extern Ref<Texture2D> ammo_box;
extern Ref<Font> default_font;

void load_assets();
void unload_assets();
