#pragma once

#include <cstdint>

#include <godot_cpp/classes/engine.hpp>
#include <godot_cpp/classes/font.hpp>
#include <godot_cpp/classes/input.hpp>
#include <godot_cpp/classes/node2d.hpp>
#include <godot_cpp/classes/ref.hpp>
#include <godot_cpp/classes/rendering_server.hpp>
#include <godot_cpp/classes/texture2d.hpp>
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

// --- Shared Visual Assets ---
extern Ref<Texture2D> zombie_atlas;
extern Rect2 zombie_rects[2];
extern Ref<Texture2D> zombie_sprites[2];
extern Ref<Texture2D> player_sprite;
extern Ref<Texture2D> Gun;
extern Vector2 gun_half_size;
extern Ref<Texture2D> ammo_box;
extern Ref<Font> default_font;

void load_assets();
void unload_assets();
