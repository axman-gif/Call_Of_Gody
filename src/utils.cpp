#include "utils.hpp"
#include "settings.hpp"

#include <godot_cpp/classes/atlas_texture.hpp>
#include <godot_cpp/classes/audio_stream.hpp>
#include <godot_cpp/classes/audio_stream_ogg_vorbis.hpp>
#include <godot_cpp/classes/audio_stream_player.hpp>
#include <godot_cpp/classes/global_constants.hpp>
#include <godot_cpp/classes/image.hpp>
#include <godot_cpp/classes/image_texture.hpp>
#include <godot_cpp/classes/node.hpp>
#include <godot_cpp/classes/object.hpp>
#include <godot_cpp/classes/resource_loader.hpp>
#include <godot_cpp/classes/scene_tree.hpp>
#include <godot_cpp/classes/theme_db.hpp>
#include <godot_cpp/core/math.hpp>
#include <godot_cpp/core/memory.hpp>
#include <godot_cpp/core/object.hpp>
#include <godot_cpp/variant/node_path.hpp>
#include <godot_cpp/variant/rect2i.hpp>
#include <godot_cpp/variant/utility_functions.hpp>
#include <godot_cpp/variant/vector2i.hpp>

#include <algorithm>
#include <utility>

using namespace godot;

// --- Shared Visual Assets ---
Ref<Texture2D> zombie_atlas;
Rect2 zombie_rects[2];
Ref<Texture2D> zombie_sprites[2];
Ref<Texture2D> player_sprite;
Ref<Texture2D> Gun;
Vector2 gun_half_size;
Ref<Texture2D> ammo_box;
Ref<Font> default_font;

// =============================================================================
// Math & Gameplay Utilities
// =============================================================================

Vector2 rotate_pt(Vector2 center, float angle, float length) {
  float rad = Math::deg_to_rad(angle);
  float x = center.x + Math::sin(rad) * length;
  float y = center.y - Math::cos(rad) * length;
  return {x, y};
}

Vector2 move_pt(Vector2 point, float movement, float angle) {
  float rad = Math::deg_to_rad(angle);
  float x = point.x + movement * Math::sin(rad);
  float y = point.y - movement * Math::cos(rad);
  return {x, y};
}

Vector2 chase(Vector2 target_pos, Vector2 entity_pos, float movement) {
  float dx = target_pos.x - entity_pos.x;
  float dy = target_pos.y - entity_pos.y;
  float dist = static_cast<float>(target_pos.distance_to(entity_pos));
  if (dist < 1.0f) {
    return entity_pos;
  }
  return {entity_pos.x + ((dx / dist) * movement),
          entity_pos.y + ((dy / dist) * movement)};
}

float two_points_distance(Vector2 p1, Vector2 p2) { return p1.distance_to(p2); }

bool out_of_range(Vector2 position, float limit_x, float limit_y) {
  return (position.x > limit_x || position.x < 0.0f || position.y > limit_y ||
          position.y < 0.0f);
}

bool distance_trigger(Vector2 target_pos, Vector2 entity_pos,
                      float trigger_distance) {
  float distance = target_pos.distance_squared_to(entity_pos);
  return distance < (trigger_distance * trigger_distance);
}

int get_random_value(int min_val, int max_val) {
  if (min_val > max_val) {
    std::swap(min_val, max_val);
  }
  return static_cast<int>(UtilityFunctions::randi_range(min_val, max_val));
}

int random_sprite() { return get_random_value(0, 1); }

bool happened(float chance) {
  int test = static_cast<int>(chance * 100.0f);
  return test > get_random_value(0, 10'000);
}

String name_from_path(const String &res_path) {
  return res_path.get_file().get_basename();
}

// =============================================================================
// Godot Engine Plumbing (All Low-Level Pointer Handling Isolated Here)
// =============================================================================

static uint64_t active_arena_id = 0;
static Node2D *current_canvas_ptr = nullptr;

Engine &engine() { return *Engine::get_singleton(); }
Input &input() { return *Input::get_singleton(); }
RenderingServer &renderer() { return *RenderingServer::get_singleton(); }

void set_active_arena(uint64_t node_id) { active_arena_id = node_id; }

void clear_active_arena() { active_arena_id = 0; }

void set_active_canvas(uint64_t node_id) {
  current_canvas_ptr = Object::cast_to<Node2D>(ObjectDB::get_instance(node_id));
}

void clear_active_canvas() { current_canvas_ptr = nullptr; }

Node2D &active_canvas() { return *current_canvas_ptr; }

void quit_scene() {
  if (active_arena_id == 0) {
    return;
  }
  Node *node_ptr =
      Object::cast_to<Node>(ObjectDB::get_instance(active_arena_id));
  if (node_ptr != nullptr) {
    Node &node = *node_ptr;
    SceneTree *tree_ptr = node.get_tree();
    if (tree_ptr != nullptr) {
      SceneTree &tree = *tree_ptr;
      tree.quit();
    }
  }
}

String get_graphics_api_version() {
  RenderingServer *rs_ptr = RenderingServer::get_singleton();
  if (rs_ptr == nullptr) {
    return "Unknown";
  }

  RenderingServer &rs = *rs_ptr;
  String driver = rs.get_current_rendering_driver_name();
  String api_ver = rs.get_video_adapter_api_version();
  String gpu_name = rs.get_video_adapter_name();

  String combined = driver;
  if (!api_ver.is_empty()) {
    combined += String(" ") + api_ver;
  }
  if (!gpu_name.is_empty()) {
    combined += String(" (") + gpu_name + String(")");
  }

  return combined.is_empty() ? String("Unknown") : combined;
}

float get_text_width(const String &text, int size) {
  if (default_font.is_null()) {
    return 0.0f;
  }
  const Font &font_obj = *default_font.ptr();
  return font_obj.get_string_size(text, HORIZONTAL_ALIGNMENT_LEFT, -1.0f, size)
      .x;
}

static AudioStreamPlayer *find_audio_player(uint64_t player_id) {
  if (player_id == 0) {
    return nullptr;
  }
  return Object::cast_to<AudioStreamPlayer>(ObjectDB::get_instance(player_id));
}

static Ref<AudioStream> load_ogg_asset(const String &res_path) {
  ResourceLoader *loader_ptr = ResourceLoader::get_singleton();
  if (loader_ptr != nullptr) {
    ResourceLoader &loader = *loader_ptr;
    if (loader.exists(res_path)) {
      Ref<AudioStream> imported_audio = loader.load(res_path);
      if (imported_audio.is_valid()) {
        return imported_audio;
      }
    }
  }
  return AudioStreamOggVorbis::load_from_file(res_path);
}

uint64_t create_audio_player(const String &res_path, float volume_linear) {
  if (active_arena_id == 0) {
    return 0;
  }
  Node *parent_ptr =
      Object::cast_to<Node>(ObjectDB::get_instance(active_arena_id));
  if (parent_ptr == nullptr) {
    return 0;
  }
  Node &parent = *parent_ptr;

  String node_name = name_from_path(res_path);
  Node *existing_ptr = parent.get_node_or_null(NodePath(node_name));
  AudioStreamPlayer *channel_ptr =
      Object::cast_to<AudioStreamPlayer>(existing_ptr);

  if (channel_ptr == nullptr) {
    channel_ptr = memnew(AudioStreamPlayer);
    AudioStreamPlayer &new_channel = *channel_ptr;
    new_channel.set_name(node_name);
    parent.add_child(channel_ptr);
  }

  AudioStreamPlayer &channel = *channel_ptr;
  float volume_db =
      (volume_linear > 0.001f) ? (20.0f * std::log10(volume_linear)) : -80.0f;
  channel.set_volume_db(volume_db);

  Ref<AudioStream> stream = load_ogg_asset(res_path);
  if (stream.is_valid()) {
    channel.set_stream(stream);
  }

  return channel.get_instance_id();
}

void audio_play(uint64_t player_id) {
  AudioStreamPlayer *player_ptr = find_audio_player(player_id);
  if (player_ptr != nullptr) {
    AudioStreamPlayer &player = *player_ptr;
    if (player.get_stream().is_valid()) {
      player.play();
    }
  }
}

void audio_stop(uint64_t player_id) {
  AudioStreamPlayer *player_ptr = find_audio_player(player_id);
  if (player_ptr != nullptr) {
    AudioStreamPlayer &player = *player_ptr;
    player.stop();
  }
}

bool audio_is_playing(uint64_t player_id) {
  AudioStreamPlayer *player_ptr = find_audio_player(player_id);
  if (player_ptr != nullptr) {
    AudioStreamPlayer &player = *player_ptr;
    return player.is_playing();
  }
  return false;
}

void audio_set_pitch(uint64_t player_id, float pitch) {
  AudioStreamPlayer *player_ptr = find_audio_player(player_id);
  if (player_ptr != nullptr) {
    AudioStreamPlayer &player = *player_ptr;
    player.set_pitch_scale(pitch);
  }
}

// =============================================================================
// Texture & Atlas Loading
// =============================================================================

static Ref<Texture2D> make_fallback_texture(const String &name, int size,
                                            Color color) {
  Ref<Image> img_ref =
      Image::create_empty(size, size, false, Image::FORMAT_RGBA8);
  if (img_ref.is_valid()) {
    Image &img = *img_ref.ptr();
    img.fill(color);
    Ref<ImageTexture> tex = ImageTexture::create_from_image(img_ref);
    if (tex.is_valid()) {
      ImageTexture &tex_obj = *tex.ptr();
      tex_obj.set_name(name);
    }
    return tex;
  }
  return Ref<Texture2D>();
}

static Ref<Texture2D> load_texture_asset(const String &res_path) {
  ResourceLoader *loader_ptr = ResourceLoader::get_singleton();
  if (loader_ptr != nullptr) {
    ResourceLoader &loader = *loader_ptr;
    if (loader.exists(res_path)) {
      Ref<Texture2D> imported_tex = loader.load(res_path);
      if (imported_tex.is_valid()) {
        return imported_tex;
      }
    }
  }

  Ref<Image> img = Image::load_from_file(res_path);
  if (img.is_valid()) {
    return ImageTexture::create_from_image(img);
  }
  return Ref<Texture2D>();
}

static Ref<Image> load_image_from_texture_asset(const String &res_path) {
  Ref<Texture2D> tex_ref = load_texture_asset(res_path);
  if (tex_ref.is_valid()) {
    const Texture2D &tex = *tex_ref.ptr();
    return tex.get_image();
  }
  return Image::load_from_file(res_path);
}

void load_assets() {
  ThemeDB *theme_db_ptr = ThemeDB::get_singleton();
  if (theme_db_ptr != nullptr) {
    ThemeDB &theme_db = *theme_db_ptr;
    default_font = theme_db.get_fallback_font();
  }

  const String zombie_paths[2] = {"res://assets/zombie_face_male.png",
                                  "res://assets/zombie_face_female.png"};
  Ref<Image> z1_ref = load_image_from_texture_asset(zombie_paths[0]);
  Ref<Image> z2_ref = load_image_from_texture_asset(zombie_paths[1]);

  if (z1_ref.is_valid() && z2_ref.is_valid()) {
    Image &z1 = *z1_ref.ptr();
    Image &z2 = *z2_ref.ptr();

    // Android VRAM-compressed textures (ETC2/ASTC) must be decompressed before
    // convert/blit
    if (z1.is_compressed()) {
      z1.decompress();
    }
    if (z2.is_compressed()) {
      z2.decompress();
    }
    if (z1.get_format() != Image::FORMAT_RGBA8) {
      z1.convert(Image::FORMAT_RGBA8);
    }
    if (z2.get_format() != Image::FORMAT_RGBA8) {
      z2.convert(Image::FORMAT_RGBA8);
    }

    int z1_w = z1.get_width();
    int z1_h = z1.get_height();
    int z2_w = z2.get_width();
    int z2_h = z2.get_height();

    int atlas_w = z1_w + z2_w;
    int atlas_h = std::max(z1_h, z2_h);

    Ref<Image> atlas_img_ref =
        Image::create_empty(atlas_w, atlas_h, false, Image::FORMAT_RGBA8);

    if (atlas_img_ref.is_valid()) {
      Image &atlas_img = *atlas_img_ref.ptr();
      atlas_img.fill({0.0f, 0.0f, 0.0f, 0.0f});

      zombie_rects[0] = {0.0f, 0.0f, static_cast<float>(z1_w),
                         static_cast<float>(z1_h)};
      zombie_rects[1] = {static_cast<float>(z1_w), 0.0f,
                         static_cast<float>(z2_w), static_cast<float>(z2_h)};

      atlas_img.blit_rect(z1_ref, Rect2i(0, 0, z1_w, z1_h), Vector2i(0, 0));
      atlas_img.blit_rect(z2_ref, Rect2i(0, 0, z2_w, z2_h), Vector2i(z1_w, 0));

      zombie_atlas = ImageTexture::create_from_image(atlas_img_ref);

      // Wrap each region in an AtlasTexture backed by the same single GPU atlas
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
  } else {
    for (int i = 0; i < 2; i++) {
      zombie_sprites[i] = make_fallback_texture(name_from_path(zombie_paths[i]),
                                                my_size * 2, GREEN_C);
    }
  }

  const String ammo_path = "res://assets/Ammo.png";
  ammo_box = load_texture_asset(ammo_path);
  if (ammo_box.is_null()) {
    ammo_box = make_fallback_texture(name_from_path(ammo_path), 50, BLUE_C);
  }

  const String player_path = "res://assets/player.png";
  player_sprite = load_texture_asset(player_path);
  if (player_sprite.is_null()) {
    player_sprite = make_fallback_texture(name_from_path(player_path),
                                          my_size * 2, SKIN_COLORS[2]);
  }

  const String gun_path = "res://assets/Gun.png";
  Gun = load_texture_asset(gun_path);
  if (Gun.is_valid()) {
    const Texture2D &gun_tex = *Gun.ptr();
    gun_half_size = {static_cast<float>(gun_tex.get_width()) / 2.0f,
                     static_cast<float>(gun_tex.get_height()) / 2.0f};
  } else {
    Gun = make_fallback_texture(name_from_path(gun_path), 16, BLACK_C);
    gun_half_size = {8.0f, 8.0f};
  }
}

void unload_assets() {
  clear_active_canvas();
  clear_active_arena();
  zombie_sprites[0].unref();
  zombie_sprites[1].unref();
  zombie_atlas.unref();
  ammo_box.unref();
  player_sprite.unref();
  Gun.unref();
  default_font.unref();
}

// =============================================================================
// TIMER & CONTROLS
// =============================================================================

TIMER::TIMER(float t) {
  time = 0.0f;
  trigger = t;
  limit = std::max(1000.0f, t);
}

void TIMER::update(float dt) {
  if (time <= std::max(limit, trigger)) {
    time += dt;
  }
}

bool TIMER::ready() const { return time >= trigger; }

void TIMER::reset() { time = 0.0f; }

CONTROLS::CONTROLS() {
  prev.reset();
  inputs.reset();
}

void CONTROLS::get_input() {
  Input &inpt = input();

  if (inpt.is_key_pressed(KEY_LEFT)) {
    inputs.set(TURN_L);
  }
  if (inpt.is_key_pressed(KEY_RIGHT)) {
    inputs.set(TURN_R);
  }
  if (inpt.is_key_pressed(KEY_UP)) {
    inputs.set(FORWARD);
  }
  if (inpt.is_key_pressed(KEY_DOWN)) {
    inputs.set(BACKWARD);
  }
  if (inpt.is_key_pressed(KEY_KP_ADD) || inpt.is_key_pressed(KEY_EQUAL) ||
      inpt.is_key_pressed(KEY_PLUS)) {
    inputs.set(PLUS);
  }
  if (inpt.is_key_pressed(KEY_KP_SUBTRACT) || inpt.is_key_pressed(KEY_MINUS)) {
    inputs.set(MINUS);
  }
  if (inpt.is_key_pressed(KEY_A)) {
    inputs.set(SEEK);
  }
  if (inpt.is_key_pressed(KEY_S)) {
    inputs.set(SHOTGUN);
  }
  if (inpt.is_key_pressed(KEY_F)) {
    inputs.set(RIFLE);
  }
  if (inpt.is_key_pressed(KEY_R)) {
    inputs.set(RESET);
  }
  if (inpt.is_key_pressed(KEY_Q)) {
    inputs.set(QUIT);
  }
}

void CONTROLS::reset() {
  prev = inputs;
  inputs.reset();
}

bool CONTROLS::is_active(Action action) const { return inputs.test(action); }

bool CONTROLS::is_released(Action action) const {
  return prev.test(action) && !inputs.test(action);
}
