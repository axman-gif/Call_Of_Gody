#include "utils.hpp"

#include <godot_cpp/classes/audio_stream_ogg_vorbis.hpp>
#include <godot_cpp/classes/global_constants.hpp>
#include <godot_cpp/classes/image.hpp>
#include <godot_cpp/classes/image_texture.hpp>
#include <godot_cpp/classes/input.hpp>
#include <godot_cpp/classes/resource_loader.hpp>
#include <godot_cpp/core/math.hpp>
#include <godot_cpp/variant/rect2i.hpp>
#include <godot_cpp/variant/utility_functions.hpp>
#include <godot_cpp/variant/vector2i.hpp>

#include <algorithm>
#include <cmath>
#include <cstdarg>
#include <cstdio>

godot::Ref<godot::AudioStream> auto_fire;
godot::Ref<godot::AudioStream> single_shot;
godot::Ref<godot::AudioStream> shotgun;
godot::Ref<godot::AudioStream> BGM_music;
godot::Ref<godot::AudioStream> zombie_death;
godot::Ref<godot::AudioStream> empty_mag;

godot::Ref<godot::Texture2D> zombie_atlas;
godot::Rect2 zombie_rects[2];
godot::Ref<godot::Texture2D> player_sprite;
godot::Ref<godot::Texture2D> Gun;
godot::Ref<godot::Texture2D> ammo_box;

godot::Vector2 rotate_pt(godot::Vector2 center, float angle, float length) {
  float rad = godot::Math::deg_to_rad(angle);
  float x = center.x + std::sin(rad) * length;
  float y = center.y - std::cos(rad) * length;
  return {x, y};
}

godot::Vector2 move_pt(godot::Vector2 point, float movement, float angle) {
  float rad = godot::Math::deg_to_rad(angle);
  float x = point.x + movement * std::sin(rad);
  float y = point.y - movement * std::cos(rad);
  return {x, y};
}

godot::Vector2 chase(godot::Vector2 target_pos, godot::Vector2 entity_pos,
                     float movement) {
  float dx = target_pos.x - entity_pos.x;
  float dy = target_pos.y - entity_pos.y;
  float dist = std::hypot(dx, dy);
  if (dist <= 1.0f) {
    return entity_pos;
  }
  return {entity_pos.x + ((dx / dist) * movement),
          entity_pos.y + ((dy / dist) * movement)};
}

float two_points_distance(godot::Vector2 p1, godot::Vector2 p2) {
  return std::hypot(p1.x - p2.x, p1.y - p2.y);
}

bool out_of_range(godot::Vector2 position, float limit_x, float limit_y) {
  return (position.x > limit_x || position.x < 0.0f || position.y > limit_y ||
          position.y < 0.0f);
}

bool distance_trigger(godot::Vector2 target_pos, godot::Vector2 entity_pos,
                      float trigger_distance) {
  float dx = target_pos.x - entity_pos.x;
  float dy = target_pos.y - entity_pos.y;
  float distance = dx * dx + dy * dy;
  return distance < (trigger_distance * trigger_distance);
}

int get_random_value(int min_val, int max_val) {
  if (min_val > max_val) {
    std::swap(min_val, max_val);
  }
  return static_cast<int>(godot::UtilityFunctions::randi_range(min_val, max_val));
}

int random_sprite() { return get_random_value(0, 1); }

bool happened(float chance) {
  int test = static_cast<int>(chance * 100.0f);
  return test > get_random_value(0, 10'000);
}

godot::String text_format(const char *fmt, ...) {
  char buffer[512];
  buffer[0] = '\0';
  va_list args;
  va_start(args, fmt);
  std::vsnprintf(buffer, sizeof(buffer), fmt, args);
  va_end(args);
  return godot::String(buffer);
}

static godot::Ref<godot::Texture2D> load_texture_asset(const char *res_path) {
  godot::ResourceLoader *loader_ptr = godot::ResourceLoader::get_singleton();
  if (loader_ptr != nullptr) {
    godot::ResourceLoader &loader = *loader_ptr;
    godot::String path(res_path);
    if (loader.exists(path)) {
      godot::Ref<godot::Texture2D> imported_tex = loader.load(path);
      if (imported_tex.is_valid()) {
        return imported_tex;
      }
    }
  }

  godot::Ref<godot::Image> img =
      godot::Image::load_from_file(godot::String(res_path));
  if (img.is_valid()) {
    return godot::ImageTexture::create_from_image(img);
  }
  return godot::Ref<godot::Texture2D>();
}

static godot::Ref<godot::Image>
load_image_from_texture_asset(const char *res_path) {
  godot::Ref<godot::Texture2D> tex_ref = load_texture_asset(res_path);
  if (tex_ref.is_valid()) {
    const godot::Texture2D &tex = *tex_ref.ptr();
    return tex.get_image();
  }
  return godot::Image::load_from_file(godot::String(res_path));
}

static godot::Ref<godot::AudioStream> load_ogg_asset(const char *res_path) {
  godot::ResourceLoader *loader_ptr = godot::ResourceLoader::get_singleton();
  if (loader_ptr != nullptr) {
    godot::ResourceLoader &loader = *loader_ptr;
    godot::String path(res_path);
    if (loader.exists(path)) {
      godot::Ref<godot::AudioStream> imported_audio = loader.load(path);
      if (imported_audio.is_valid()) {
        return imported_audio;
      }
    }
  }
  return godot::AudioStreamOggVorbis::load_from_file(godot::String(res_path));
}

void load_assets() {
  auto_fire = load_ogg_asset("res://assets/Game_machine_gun.ogg");
  single_shot = load_ogg_asset("res://assets/Gun_shot.ogg");
  shotgun = load_ogg_asset("res://assets/shotgun_echo.ogg");
  BGM_music = load_ogg_asset("res://assets/Dark_future.ogg");
  zombie_death = load_ogg_asset("res://assets/Zombie_Killed.ogg");
  empty_mag = load_ogg_asset("res://assets/Gun_Clipping.ogg");

  godot::Ref<godot::Image> z1_ref =
      load_image_from_texture_asset("res://assets/zombie_face_male.png");
  godot::Ref<godot::Image> z2_ref =
      load_image_from_texture_asset("res://assets/zombie_face_female.png");

  if (z1_ref.is_valid() && z2_ref.is_valid()) {
    godot::Image &z1 = *z1_ref.ptr();
    godot::Image &z2 = *z2_ref.ptr();

    // Android VRAM-compressed textures (ETC2/ASTC) must be decompressed before convert/blit
    if (z1.is_compressed()) {
      z1.decompress();
    }
    if (z2.is_compressed()) {
      z2.decompress();
    }
    if (z1.get_format() != godot::Image::FORMAT_RGBA8) {
      z1.convert(godot::Image::FORMAT_RGBA8);
    }
    if (z2.get_format() != godot::Image::FORMAT_RGBA8) {
      z2.convert(godot::Image::FORMAT_RGBA8);
    }

    int z1_w = z1.get_width();
    int z1_h = z1.get_height();
    int z2_w = z2.get_width();
    int z2_h = z2.get_height();

    int atlas_w = z1_w + z2_w;
    int atlas_h = std::max(z1_h, z2_h);

    godot::Ref<godot::Image> atlas_img_ref = godot::Image::create_empty(
        atlas_w, atlas_h, false, godot::Image::FORMAT_RGBA8);

    if (atlas_img_ref.is_valid()) {
      godot::Image &atlas_img = *atlas_img_ref.ptr();
      atlas_img.fill({0.0f, 0.0f, 0.0f, 0.0f});

      zombie_rects[0] = {0.0f, 0.0f, static_cast<float>(z1_w),
                         static_cast<float>(z1_h)};
      zombie_rects[1] = {static_cast<float>(z1_w), 0.0f,
                         static_cast<float>(z2_w), static_cast<float>(z2_h)};

      atlas_img.blit_rect(z1_ref, godot::Rect2i(0, 0, z1_w, z1_h),
                          godot::Vector2i(0, 0));
      atlas_img.blit_rect(z2_ref, godot::Rect2i(0, 0, z2_w, z2_h),
                          godot::Vector2i(z1_w, 0));

      zombie_atlas = godot::ImageTexture::create_from_image(atlas_img_ref);
    }
  }

  ammo_box = load_texture_asset("res://assets/Ammo.png");
  player_sprite = load_texture_asset("res://assets/player.png");
  Gun = load_texture_asset("res://assets/Gun.png");
}

void unload_assets() {
  auto_fire.unref();
  single_shot.unref();
  shotgun.unref();
  BGM_music.unref();
  zombie_death.unref();
  empty_mag.unref();

  zombie_atlas.unref();
  ammo_box.unref();
  player_sprite.unref();
  Gun.unref();
}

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
  godot::Input *input_ptr = godot::Input::get_singleton();
  if (input_ptr == nullptr) {
    return;
  }
  godot::Input &input = *input_ptr;

  if (input.is_key_pressed(godot::KEY_LEFT)) {
    inputs.set(TURN_L);
  }
  if (input.is_key_pressed(godot::KEY_RIGHT)) {
    inputs.set(TURN_R);
  }
  if (input.is_key_pressed(godot::KEY_UP)) {
    inputs.set(FORWARD);
  }
  if (input.is_key_pressed(godot::KEY_DOWN)) {
    inputs.set(BACKWARD);
  }
  if (input.is_key_pressed(godot::KEY_KP_ADD) ||
      input.is_key_pressed(godot::KEY_EQUAL) ||
      input.is_key_pressed(godot::KEY_PLUS)) {
    inputs.set(PLUS);
  }
  if (input.is_key_pressed(godot::KEY_KP_SUBTRACT) ||
      input.is_key_pressed(godot::KEY_MINUS)) {
    inputs.set(MINUS);
  }
  if (input.is_key_pressed(godot::KEY_A)) {
    inputs.set(SEEK);
  }
  if (input.is_key_pressed(godot::KEY_S)) {
    inputs.set(SHOTGUN);
  }
  if (input.is_key_pressed(godot::KEY_F)) {
    inputs.set(RIFLE);
  }
  if (input.is_key_pressed(godot::KEY_R)) {
    inputs.set(RESET);
  }
  if (input.is_key_pressed(godot::KEY_Q)) {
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
