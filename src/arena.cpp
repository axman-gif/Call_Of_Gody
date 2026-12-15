#include "arena.hpp"

#include <godot_cpp/classes/engine.hpp>
#include <godot_cpp/classes/font.hpp>
#include <godot_cpp/classes/rendering_server.hpp>
#include <godot_cpp/classes/scene_tree.hpp>
#include <godot_cpp/classes/theme_db.hpp>
#include <godot_cpp/classes/viewport.hpp>
#include <godot_cpp/core/class_db.hpp>
#include <godot_cpp/core/memory.hpp>
#include <godot_cpp/variant/rect2.hpp>
#include <godot_cpp/variant/string.hpp>

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <string>
#include <utility>
#include <vector>

using namespace godot;

namespace godot {

CallOfGodyArena::~CallOfGodyArena() { cleanup(); }

void CallOfGodyArena::cleanup() {
  active_bullets.clear();
  enemies.clear();
  active_ammo.clear();
  plays.clear();
  SFXS.clear();

  bgm_player = nullptr;
  rifle_player = nullptr;
  shotgun_player = nullptr;
  pistol_player = nullptr;
  death_player = nullptr;
  clipping_player = nullptr;

  if (initialized) {
    unload_assets();
    initialized = false;
  }
}

AudioStreamPlayer *CallOfGodyArena::create_audio_channel(const char *node_name,
                                                         float volume_linear) {
  AudioStreamPlayer *channel_ptr = memnew(AudioStreamPlayer);
  AudioStreamPlayer &channel = *channel_ptr;

  channel.set_name(String(node_name));
  float volume_db =
      (volume_linear > 0.001f) ? (20.0f * std::log10(volume_linear)) : -80.0f;
  channel.set_volume_db(volume_db);

  add_child(channel_ptr);
  return channel_ptr;
}

void CallOfGodyArena::_ready() {
  game_over = false;
  active_bullets.clear();
  enemies.clear();
  active_ammo.clear();
  plays.clear();

  // Read real viewport dimensions first (important on Android screens)
  Rect2 viewport_rect = get_viewport_rect();
  if (viewport_rect.size.x > 0.0f && viewport_rect.size.y > 0.0f) {
    WIDTH = viewport_rect.size.x;
    HEIGHT = viewport_rect.size.y;
  }

  load_assets();
  initialized = true;

  // Query active graphics driver (Vulkan on Desktop/Mobile or GLES3 on Android)
  RenderingServer *rs_ptr = RenderingServer::get_singleton();
  if (rs_ptr != nullptr) {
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

    CharString utf8 = combined.utf8();
    graphics_api_version =
        (utf8.get_data() != nullptr) ? utf8.get_data() : "Unknown";
  }

  rifle_player = create_audio_channel("SFX_Rifle", 0.6f);
  pistol_player = create_audio_channel("SFX_Pistol", 0.5f);
  shotgun_player = create_audio_channel("SFX_Shotgun", 0.3f);
  death_player = create_audio_channel("SFX_ZombieDeath", 0.7f);
  clipping_player = create_audio_channel("SFX_EmptyMag", 0.7f);
  bgm_player = create_audio_channel("BGM_DarkFuture", 1.0f);

  if (bgm_player != nullptr && BGM_music.is_valid()) {
    AudioStreamPlayer &bgm = *bgm_player;
    bgm.set_stream(BGM_music);
  }

  Vector2 center = {WIDTH / 2.0f, HEIGHT / 2.0f};
  player = Character(center);
  for (int n = 0; n < starting_zombies; n++) {
    enemies.push_back(Enemy(random_sprite()));
  }

  SFXS["rifle"] = SFX(auto_fire, rifle_player, 10.0f, 1000.0f);
  SFXS["shotgun"] = SFX(shotgun, shotgun_player, 50.0f, 1000.0f);
  SFXS["pistol"] = SFX(single_shot, pistol_player, 0.0f, 1000.0f);
  SFXS["death"] = SFX(zombie_death, death_player, 250.0f, 1000.0f);
  SFXS["clipping"] = SFX(empty_mag, clipping_player, 125.0f, 1000.0f);

  plays["rifle"] = false;
  plays["shotgun"] = false;
  plays["pistol"] = false;
  plays["death"] = false;
  plays["clipping"] = false;

  Engine *engine_ptr = Engine::get_singleton();
  bool in_editor =
      (engine_ptr != nullptr) ? (*engine_ptr).is_editor_hint() : false;
  if (!in_editor && bgm_player != nullptr && BGM_music.is_valid()) {
    AudioStreamPlayer &bgm = *bgm_player;
    bgm.play();
  }

  queue_redraw();
}

void CallOfGodyArena::_exit_tree() { cleanup(); }

void CallOfGodyArena::_process(double delta) {
  Rect2 viewport_rect = get_viewport_rect();
  if (viewport_rect.size.x > 0.0f && viewport_rect.size.y > 0.0f) {
    WIDTH = viewport_rect.size.x;
    HEIGHT = viewport_rect.size.y;
  }

  Engine *engine_ptr = Engine::get_singleton();
  bool in_editor =
      (engine_ptr != nullptr) ? (*engine_ptr).is_editor_hint() : false;
  if (in_editor) {
    queue_redraw();
    return;
  }

  if (bgm_player != nullptr && BGM_music.is_valid()) {
    AudioStreamPlayer &bgm = *bgm_player;
    if (!bgm.is_playing()) {
      bgm.play();
    }
  }

  last_frame_ms = static_cast<float>(delta) * 1000.0f;
  frame = std::min(last_frame_ms, 1000.0f / 60.0f);
  float dt = frame / 1000.0f;

  player.update(frame);
  player.actions.get_input();

  // Reset plays
  for (auto &play : plays) {
    play.second = false;
  }

  player.handle_input(dt);

  if (game_over) {
    SceneTree *tree_ptr = get_tree();
    if (tree_ptr != nullptr) {
      SceneTree &tree = *tree_ptr;
      tree.quit();
    }
    return;
  }

  for (auto &zombie : enemies) {
    zombie.chasing(player.position, frame);
  }

  // Collisions
  for (size_t i = 0; i < active_bullets.size();) {
    auto &b = active_bullets[i];
    bool remove_bullet = false;

    if (out_of_range(b.position, WIDTH, HEIGHT)) {
      remove_bullet = true;
    } else {
      if (enemies.empty()) {
        b.move(dt);
      } else {
        // Closest zombie
        size_t closest_idx = 0;
        float closest = two_points_distance(b.position, enemies[0].position);
        for (size_t j = 1; j < enemies.size(); j++) {
          auto &e = enemies[j];
          float d = two_points_distance(b.position, e.position);
          if (d < closest) {
            closest = d;
            closest_idx = j;
          }
        }
        auto &z = enemies[closest_idx];
        if (b.seeking) {
          b.seek(dt, z.position);
        } else {
          b.move(dt);
        }
        if (b.collision(z.size_r, z.position)) {
          z.life -= b.damage;
          remove_bullet = true;
          if (z.life <= 0) {
            plays["death"] = true;
            if (happened(z.drop_chance)) {
              active_ammo.push_back(Ammo(z.position, "rifle"));
            }
            enemies.erase(enemies.begin() + closest_idx);
          }
        }
      }
    }

    if (remove_bullet) {
      active_bullets.erase(active_bullets.begin() + i);
    } else {
      i += 1;
    }
  }

  // Ammo-player collisions
  for (size_t a = 0; a < active_ammo.size();) {
    Ammo &ammo = active_ammo[a];

    ammo.seek(player.position, player.magnet, dt);
    if (ammo.collision(player.position, player.size)) {
      player.mag += ammo.mag;
      std::swap(active_ammo[a], active_ammo.back());
      active_ammo.pop_back();
    } else {
      a += 1;
    }
  }

  // Dynamic Delays
  if (player.r_fire_rate > 10.0f) {
    SFXS["rifle"].delay = 50.0f;
  }
  if (player.r_fire_rate <= 10.0f) {
    SFXS["rifle"].delay = 0.0f;
  }
  if (player.s_fire_rate > 5.0f) {
    SFXS["shotgun"].delay = 50.0f;
  }
  if (player.s_fire_rate <= 5.0f) {
    SFXS["shotgun"].delay = 0.0f;
  }

  // Play sounds
  for (auto &play : plays) {
    SFXS[play.first].update(frame);
    float max_time = 200.0f;
    if (play.second) {
      SFXS[play.first].change_pitch();
      SFXS[play.first].play_sfx();
    }
    if (play.first == "rifle") {
      max_time = 100.0f;
    }
    if (play.first == "shotgun") {
      max_time = 200.0f;
      if (player.s_fire_rate <= 4.9f && player.s_fire_rate >= 0.1f) {
        max_time = 1000.0f / player.s_fire_rate;
      }
    }
    if (play.first == "death") {
      max_time = SFXS[play.first].length;
    }

    SFXS[play.first].stop(max_time);
  }

  player.actions.reset();
  queue_redraw();
}

void CallOfGodyArena::_draw() {
  draw_rect(Rect2(0.0f, 0.0f, WIDTH, HEIGHT), RED_C, true);

  player.draw(*this, WIDTH, HEIGHT);

  Ref<Font> default_font;
  ThemeDB *theme_db_ptr = ThemeDB::get_singleton();
  if (theme_db_ptr != nullptr) {
    ThemeDB &theme_db = *theme_db_ptr;
    default_font = theme_db.get_fallback_font();
  }

  for (const auto &ammo : active_ammo) {
    ammo.draw(*this);
  }
  for (const auto &bullet : active_bullets) {
    bullet.draw(*this);
  }
  for (const auto &zombie : enemies) {
    zombie.draw(*this);
  }
  /*for (const auto &zombie : enemies) {
    zombie.draw_label(*this, default_font);
  }*/

  if (default_font.is_null()) {
    return;
  }
  const Font &font_obj = *default_font.ptr();

  String txt2 =
      text_format("Last frame took %d ms, bullets: %d", static_cast<int>(frame),
                  static_cast<int>(active_bullets.size()));
  Vector2 txt2_size = font_obj.get_string_size(txt2, HORIZONTAL_ALIGNMENT_LEFT,
                                               -1.0f, fontsize2);
  draw_string(default_font,
              Vector2(WIDTH / 2.0f - txt2_size.x / 2.0f,
                      HEIGHT / 2.0f + 20.0f + fontsize2),
              txt2, HORIZONTAL_ALIGNMENT_LEFT, -1.0f, fontsize2, YELLOW_C);

  if (!enemies.empty()) {
    float closest_dist = std::hypot(WIDTH, HEIGHT);
    for (const auto &z : enemies) {
      float d = two_points_distance(z.position, player.position);
      if (d < closest_dist) {
        closest_dist = d;
      }
    }
    String txt1 = text_format("Stay away! closest zombie: %d",
                              static_cast<int>(closest_dist));
    Vector2 txt1_size = font_obj.get_string_size(
        txt1, HORIZONTAL_ALIGNMENT_LEFT, -1.0f, fontsize2);
    draw_string(default_font,
                Vector2(WIDTH / 2.0f - txt1_size.x / 2.0f,
                        HEIGHT / 2.0f - 20.0f + fontsize2),
                txt1, HORIZONTAL_ALIGNMENT_LEFT, -1.0f, fontsize2, YELLOW_C);
  }

  // HUD
  draw_rect(Rect2(0.0f, 0.0f, 380.0f, 185.0f),
            Color(0.0f, 0.0f, 0.0f, 150.0f / 255.0f), true);

  int current_fps = 0;
  Engine *engine_ptr = Engine::get_singleton();
  if (engine_ptr != nullptr) {
    Engine &engine = *engine_ptr;
    current_fps = static_cast<int>(engine.get_frames_per_second());
  }

  std::vector<String> hud_lines = {
      text_format("FPS: %d", current_fps),
      text_format("Enemies: %d", static_cast<int>(enemies.size())),
      text_format("Fire Rates - Rifle: %.1f | Shotgun: %.1f",
                  player.r_fire_rate, player.s_fire_rate),
      text_format("Seeking (A): %s", player.seeking ? "ON" : "OFF"),
      text_format("Frame: %.1f ms", last_frame_ms),
      text_format("Bullets: %d", static_cast<int>(active_bullets.size())),
      text_format("Mag: %d", player.mag),
      text_format("API: %s", graphics_api_version.c_str())};

  for (size_t i = 0; i < hud_lines.size(); i++) {
    if (i != 6) {
      draw_string(default_font,
                  Vector2(10.0f, 5.0f + static_cast<float>(i * 23 + fontsize)),
                  hud_lines[i], HORIZONTAL_ALIGNMENT_LEFT, -1.0f, fontsize,
                  WHITE_C);
    } else {
      draw_string(
          default_font, Vector2(200.0f, 5.0f + static_cast<float>(fontsize)),
          hud_lines[6], HORIZONTAL_ALIGNMENT_LEFT, -1.0f, fontsize, WHITE_C);
    }
  }
}

void CallOfGodyArena::_bind_methods() {}

} // namespace godot
