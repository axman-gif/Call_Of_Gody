#include "arena.hpp"
#include "assets.hpp"
#include "settings.hpp"
#include "utils.hpp"

#include <godot_cpp/variant/rect2.hpp>
#include <godot_cpp/variant/variant.hpp>

#include <algorithm>
#include <cmath>
#include <cstddef>
#include <map>
#include <utility>
#include <vector>

using namespace godot;

namespace godot {

CallOfGodyArena::~CallOfGodyArena() { cleanup(); }

void CallOfGodyArena::cleanup() {
  active_bullets.clear();
  enemies.clear();
  active_ammo.clear();
  for (auto &entry : BGMs) {
    entry.second.stop(0.0f);
    clear_audio_player(entry.second.player_id);
  }
  for (auto &entry : SFXS) {
    entry.second.stop(0.0f);
    clear_audio_player(entry.second.player_id);
  }
  BGMs.clear();
  SFXS.clear();
  clear_active_arena();

  if (initialized) {
    unload_assets();
    initialized = false;
  }
}

void CallOfGodyArena::_ready() {
  game_over = false;
  active_bullets.clear();
  enemies.clear();
  active_ammo.clear();
  BGMs.clear();
  SFXS.clear();

  // Read real viewport dimensions first (important on Android screens)
  Rect2 viewport_rect = get_viewport_rect();
  if (viewport_rect.size.x > 0.0f && viewport_rect.size.y > 0.0f) {
    WIDTH = viewport_rect.size.x;
    HEIGHT = viewport_rect.size.y;
  }

  set_active_arena(get_instance_id());
  load_assets();
  initialized = true;
  graphics_api_version = get_graphics_api_version();

  Vector2 center = {WIDTH / 2.0f, HEIGHT / 2.0f};
  player = Character(center);
  for (int n = 0; n < starting_zombies; n++) {
    enemies.push_back(Enemy(random_sprite()));
  }

  load_audio_bank("BGMs", bgm_paths, BGMs);
  load_audio_bank("SFXs", sfx_paths, SFXS);

  if (!engine().is_editor_hint()) {
    for (auto &entry : BGMs) {
      SFX &bgm = entry.second;
      if (bgm.play) {
        bgm.play_bgm();
      }
    }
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

  if (engine().is_editor_hint()) {
    queue_redraw();
    return;
  }

  for (auto &entry : BGMs) {
    SFX &bgm = entry.second;
    if (bgm.play && !bgm.is_playing()) {
      bgm.play_bgm();
    }
  }

  last_frame_ms = static_cast<float>(delta) * 1000.0f;
  frame = std::min(last_frame_ms, 1000.0f / 60.0f);
  float dt = frame / 1000.0f;

  player.update(frame);
  player.actions.get_input();

  // Reset SFX triggers
  for (auto &entry : SFXS) {
    entry.second.play = false;
  }

  player.handle_input(dt);

  if (game_over) {
    quit_scene();
    return;
  }

  if (player.sfx_rifle && SFXS.count("Game_machine_gun") > 0) {
    SFXS["Game_machine_gun"].play = true;
  }
  if (player.sfx_shotgun && SFXS.count("shotgun_echo") > 0) {
    SFXS["shotgun_echo"].play = true;
  }
  if (player.sfx_clipping && SFXS.count("Gun_Clipping") > 0) {
    SFXS["Gun_Clipping"].play = true;
  }

  for (auto &zombie : enemies) {
    zombie.chasing(player.pos, frame);
  }

  // Collisions
  for (size_t i = 0; i < active_bullets.size();) {
    auto &b = active_bullets[i];
    bool remove_bullet = false;

    if (out_of_range(b.pos, WIDTH, HEIGHT)) {
      remove_bullet = true;
    } else {
      if (enemies.empty()) {
        b.move(dt);
      } else {
        // Closest zombie
        size_t closest_idx = 0;
        float closest = two_points_distance(b.pos, enemies[0].pos);
        for (size_t j = 1; j < enemies.size(); j++) {
          auto &e = enemies[j];
          float d = two_points_distance(b.pos, e.pos);
          if (d < closest) {
            closest = d;
            closest_idx = j;
          }
        }
        auto &z = enemies[closest_idx];
        if (b.seeking) {
          b.seek(dt, z.pos);
        } else {
          b.move(dt);
        }
        if (b.collision(z.size_r, z.pos)) {
          z.life -= b.damage;
          remove_bullet = true;
          if (z.life <= 0) {
            if (SFXS.count("Zombie_Killed") > 0) {
              SFXS["Zombie_Killed"].play = true;
            }
            if (happened(z.drop_chance)) {
              active_ammo.push_back(Ammo(z.pos, "rifle"));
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

    ammo.seek(player.pos, player.magnet, dt);
    if (ammo.collision(player.pos, player.size)) {
      player.mag += ammo.mag;
      std::swap(active_ammo[a], active_ammo.back());
      active_ammo.pop_back();
    } else {
      a += 1;
    }
  }

  // Dynamic Delays
  if (SFXS.count("Game_machine_gun") > 0) {
    SFXS["Game_machine_gun"].delay =
        (player.r_fire_rate > 10.0f) ? 50.0f : 0.0f;
  }
  if (SFXS.count("shotgun_echo") > 0) {
    SFXS["shotgun_echo"].delay = (player.s_fire_rate > 5.0f) ? 50.0f : 0.0f;
  }

  // Play sounds
  for (auto &entry : SFXS) {
    const String &key = entry.first;
    SFX &sfx = entry.second;
    sfx.update(frame);
    float max_time = 200.0f; // miliseconds
    if (sfx.play) {
      sfx.change_pitch();
      sfx.play_sfx();
    }
    if (key == "Game_machine_gun") {
      max_time = 100.0f;
    } else if (key == "shotgun_echo") {
      max_time = 200.0f;
      if (player.s_fire_rate <= 4.9f && player.s_fire_rate >= 0.1f) {
        max_time = 1000.0f / player.s_fire_rate;
      }
    } else if (key == "Zombie_Killed") {
      max_time = sfx.length;
    }

    sfx.stop(max_time);
  }

  player.actions.reset();
  queue_redraw();
}

void CallOfGodyArena::_draw() {
  set_active_canvas(get_instance_id());

  draw_rect(Rect2(0.0f, 0.0f, WIDTH, HEIGHT), RED_C, true);

  player.draw(WIDTH, HEIGHT);

  for (const auto &ammo : active_ammo) {
    ammo.draw();
  }
  for (const auto &bullet : active_bullets) {
    bullet.draw();
  }
  for (const auto &zombie : enemies) {
    zombie.draw();
  }
  /*for (const auto &zombie : enemies) {
    zombie.draw_label();
  }*/

  if (default_font.is_null()) {
    clear_active_canvas();
    return;
  }

  String txt2 =
      vformat("Last frame took %d ms, bullets: %d", static_cast<int>(frame),
              static_cast<int>(active_bullets.size()));
  float txt2_w = get_text_width(txt2, fontsize2);
  draw_string(
      default_font,
      Vector2(WIDTH / 2.0f - txt2_w / 2.0f, HEIGHT / 2.0f + 20.0f + fontsize2),
      txt2, HORIZONTAL_ALIGNMENT_LEFT, -1.0f, fontsize2, YELLOW_C);

  if (!enemies.empty()) {
    float closest_dist = std::hypot(WIDTH, HEIGHT);
    for (const auto &z : enemies) {
      float d = two_points_distance(z.pos, player.pos);
      if (d < closest_dist) {
        closest_dist = d;
      }
    }
    String txt1 = vformat("Stay away! closest zombie: %d",
                          static_cast<int>(closest_dist));
    float txt1_w = get_text_width(txt1, fontsize2);
    draw_string(default_font,
                Vector2(WIDTH / 2.0f - txt1_w / 2.0f,
                        HEIGHT / 2.0f - 20.0f + fontsize2),
                txt1, HORIZONTAL_ALIGNMENT_LEFT, -1.0f, fontsize2, YELLOW_C);
  }

  // HUD
  draw_rect(Rect2(0.0f, 0.0f, 380.0f, 185.0f),
            Color(0.0f, 0.0f, 0.0f, 150.0f / 255.0f), true);

  int current_fps = static_cast<int>(engine().get_frames_per_second());

  std::vector<String> hud_lines = {
      vformat("FPS: %d", current_fps),
      vformat("Enemies: %d", static_cast<int>(enemies.size())),
      vformat("Fire Rates - Rifle: %.1f | Shotgun: %.1f", player.r_fire_rate,
              player.s_fire_rate),
      vformat("Seeking (A): %s", player.seeking ? "ON" : "OFF"),
      vformat("Frame: %.1f ms", last_frame_ms),
      vformat("Bullets: %d", static_cast<int>(active_bullets.size())),
      vformat("Mag: %d", player.mag),
      vformat("API: %s", graphics_api_version)};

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

  clear_active_canvas();
}

void CallOfGodyArena::_bind_methods() {}

} // namespace godot
