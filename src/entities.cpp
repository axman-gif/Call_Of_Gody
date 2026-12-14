#include "entities.hpp"
#include "settings.hpp"
#include "utils.hpp"

#include <godot_cpp/core/math.hpp>

#include <algorithm>
#include <cmath>
#include <string>
#include <utility>

std::vector<Bullet> active_bullets;
std::vector<Enemy> enemies;
std::vector<Ammo> active_ammo;
std::unordered_map<std::string, bool> plays;

Bullet::Bullet(godot::Vector2 pos, float ang, bool seek, int n, int dmg) {
  position = pos;
  angle = ang;
  seeking = seek;
  seek_d = 150.0f;
  index = n;
  size_r = 5;
  damage = dmg;
  speed = two_points_distance({0.0f, 0.0f}, {WIDTH, HEIGHT});
  units = 0;
  penetration = 2;
}

void Bullet::move(float dt) {
  float movement = speed * dt;
  position = move_pt(position, movement, angle);
}

bool Bullet::collision(int size, godot::Vector2 t_pos) const {
  return distance_trigger(t_pos, position, static_cast<float>(size + size_r));
}

void Bullet::seek(float dt, godot::Vector2 t_pos) {
  if (distance_trigger(t_pos, position, seek_d)) {
    float movement = speed * dt;
    position = chase(t_pos, position, movement);
  } else {
    float movement = speed * dt;
    position = move_pt(position, movement, angle);
  }
}

void Bullet::draw(godot::Node2D &canvas) const {
  canvas.draw_circle(position, static_cast<float>(size_r), YELLOW_C);
}

Ammo::Ammo(godot::Vector2 pos, std::string t) {
  position = pos;
  mag = 50;
  size_r = 25;
  type = std::move(t);
  speed = 500.0f;
}

bool Ammo::collision(godot::Vector2 t_pos, int t_size) const {
  return distance_trigger(t_pos, position, static_cast<float>(size_r + t_size));
}

void Ammo::draw(godot::Node2D &canvas) const {
  if (ammo_box.is_valid()) {
    godot::Vector2 draw_pos(position.x - static_cast<float>(size_r),
                            position.y - static_cast<float>(size_r));
    canvas.draw_texture(ammo_box, draw_pos, WHITE_C);
  } else {
    canvas.draw_circle(position, static_cast<float>(size_r), BLUE_C);
  }
}

void Ammo::seek(godot::Vector2 t_pos, int seek_d, float dt) {
  if (distance_trigger(t_pos, position, static_cast<float>(seek_d))) {
    float movement = speed * dt;
    position = chase(t_pos, position, movement);
  }
}

Enemy::Enemy(int spr) {
  int max_x = std::max(1, static_cast<int>(100.0f * WIDTH));
  int max_y = std::max(1, static_cast<int>(100.0f * HEIGHT));
  position = {static_cast<float>(get_random_value(0, max_x)) / 100.0f,
              static_cast<float>(get_random_value(0, max_y)) / 100.0f};
  size_r = my_size;
  life = starting_life;
  sprite_idx = spr;
  color = GREEN_C;
  speed = 150.0f;
  detect_d = 200.0f;
  drop_chance = 7.0f;
}

void Enemy::chasing(godot::Vector2 player_pos, float frame) {
  float step = speed * frame / 1000.0f;
  if (distance_trigger(position, player_pos, detect_d)) {
    position = chase(player_pos, position, step);
  }
}

void Enemy::draw(godot::Node2D &canvas) const {
  if (zombie_atlas.is_valid()) {
    godot::Rect2 src_rect = zombie_rects[sprite_idx];
    godot::Rect2 dest_rect(position.x - static_cast<float>(size_r),
                           position.y - static_cast<float>(size_r),
                           src_rect.size.x, src_rect.size.y);
    canvas.draw_texture_rect_region(zombie_atlas, dest_rect, src_rect, WHITE_C);
  } else {
    canvas.draw_circle(position, static_cast<float>(size_r), color);
  }
}

void Enemy::draw_label(godot::Node2D &canvas,
                       const godot::Ref<godot::Font> &font) const {
  if (font.is_null()) {
    return;
  }

  const godot::Font &font_obj = *font.ptr();
  godot::String label = godot::String::num_int64(life);
  godot::Vector2 text_size = font_obj.get_string_size(
      label, godot::HORIZONTAL_ALIGNMENT_LEFT, -1.0f, fontsize);
  godot::Vector2 text_pos(position.x - text_size.x / 2.0f,
                          position.y + static_cast<float>(size_r + 5 + fontsize));
  canvas.draw_string(font, text_pos, label, godot::HORIZONTAL_ALIGNMENT_LEFT,
                     -1.0f, fontsize, YELLOW_C);
}

Character::Character(godot::Vector2 pos) {
  position = pos;
  angle = 0.0f;
  sight = rotate_pt(position, angle, static_cast<float>(my_size) * 2.0f);
  speed = 300.0f;
  mag = 1000;
  magnet = 100;
  angle_spd = 180.0f;
  size = 25;

  r_fire_rate = 10.0f;
  rifle_timer = TIMER(1000.0f / r_fire_rate);
  rifle_timer.time = rifle_timer.trigger;
  rifle_accuracy = 2;

  s_fire_rate = 0.5f;
  shotgun_timer = TIMER(1000.0f / s_fire_rate);
  shotgun_timer.time = shotgun_timer.trigger;
  shotgun_accuracy = 6;
  seeking = false;
  a_pressed_last = false;

  general_timer = TIMER(10.0f);
  actions = CONTROLS();
}

void Character::update(float frametime) {
  rifle_timer.update(frametime);
  shotgun_timer.update(frametime);
  general_timer.update(frametime);
}

void Character::draw(godot::Node2D &canvas, float w, float h) const {
  godot::Vector2 direction = rotate_pt(position, angle, std::hypot(w, h));
  canvas.draw_line(position, direction, BLACK_C, 2.0f);

  if (player_sprite.is_valid()) {
    godot::Vector2 sprite_pos(position.x - static_cast<float>(my_size),
                              position.y - static_cast<float>(my_size));
    canvas.draw_texture(player_sprite, sprite_pos, WHITE_C);
  } else {
    canvas.draw_circle(position, static_cast<float>(my_size), SKIN_COLORS[2]);
  }

  if (Gun.is_valid()) {
    const godot::Texture2D &gun_tex = *Gun.ptr();
    godot::Vector2 origin_offset(-static_cast<float>(gun_tex.get_width()) / 2.0f,
                                 -static_cast<float>(gun_tex.get_height()) / 2.0f);
    canvas.draw_set_transform(sight, godot::Math::deg_to_rad(angle),
                              godot::Vector2(1.0f, 1.0f));
    canvas.draw_texture(Gun, origin_offset, WHITE_C);
    canvas.draw_set_transform(godot::Vector2(0.0f, 0.0f), 0.0f,
                              godot::Vector2(1.0f, 1.0f));
  }
}

void Character::handle_input(float dt) {
  if (actions.is_released(QUIT)) {
    game_over = true;
  }
  if (actions.is_released(RESET)) {
    position = {WIDTH / 2.0f, HEIGHT / 2.0f};
    angle = 0.0f;
    sight = rotate_pt(position, angle, static_cast<float>(my_size) * 2.0f);
    enemies.clear();
    for (int n = 0; n < starting_zombies; n++) {
      enemies.push_back(Enemy(random_sprite()));
    }
    active_bullets.clear();
    active_ammo.clear();
    mag = 1'000;
    r_fire_rate = 10.0f;
    rifle_timer.trigger = (1'000.0f / r_fire_rate);
    s_fire_rate = 0.5f;
    shotgun_timer.trigger = (1'000.0f / s_fire_rate);
  }
  if (actions.is_active(PLUS) && !actions.is_active(RIFLE) &&
      !actions.is_active(SHOTGUN)) {
    for (int n = 0; n < 100; n++) {
      enemies.push_back(Enemy(random_sprite()));
    }
  }
  if (actions.is_active(TURN_L) && !actions.is_active(TURN_R)) {
    angle -= angle_spd * dt;
    angle = std::fmod(angle, 360.0f);
    sight = rotate_pt(position, angle, static_cast<float>(my_size * 2));
  }
  if (actions.is_active(TURN_R) && !actions.is_active(TURN_L)) {
    angle += angle_spd * dt;
    angle = std::fmod(angle, 360.0f);
    sight = rotate_pt(position, angle, static_cast<float>(my_size * 2));
  }
  if (actions.is_active(FORWARD)) {
    position = move_pt(position, speed * dt, angle);
    sight = rotate_pt(position, angle, static_cast<float>(my_size * 2));
  }
  if (actions.is_active(BACKWARD)) {
    position = move_pt(position, -speed * dt, angle);
    sight = rotate_pt(position, angle, static_cast<float>(my_size * 2));
  }

  if (actions.is_released(SEEK)) {
    seeking = !seeking;
  }

  if (actions.is_active(RIFLE) && rifle_timer.ready() && mag > 0) {
    mag -= 1;
    if (mag < 0) {
      mag = 0;
    } else {
      plays["rifle"] = true;
    }
    float drift = angle +
                  (static_cast<float>(get_random_value(
                       -3 * rifle_accuracy * 100, 3 * rifle_accuracy * 100)) /
                   100.0f);
    active_bullets.push_back(Bullet(
        sight, drift, seeking, static_cast<int>(active_bullets.size()), 70));
    rifle_timer.reset();
  }

  if (actions.is_active(SHOTGUN) && shotgun_timer.ready() && mag > 0) {
    plays["shotgun"] = true;
    for (int n = 0; n < 5; n++) {
      if (mag <= 0) {
        break;
      }
      mag -= 1;
      float drift =
          angle + (static_cast<float>(get_random_value(
                       -3 * shotgun_accuracy * 100, 3 * shotgun_accuracy * 100)) /
                   100.0f);
      active_bullets.push_back(Bullet(
          sight, drift, seeking, static_cast<int>(active_bullets.size()), 70));
    }
    shotgun_timer.reset();
  }

  if ((actions.is_active(RIFLE) || actions.is_active(SHOTGUN)) && mag <= 0) {
    plays["clipping"] = true;
  }
  if (actions.is_active(RIFLE) && actions.is_active(PLUS) &&
      general_timer.ready()) {
    r_fire_rate += 1.0f;
    rifle_timer.trigger = 1000.0f / r_fire_rate;
  }
  if (actions.is_active(RIFLE) && actions.is_active(MINUS) &&
      r_fire_rate > 1.0f && general_timer.ready()) {
    r_fire_rate = std::max(1.0f, r_fire_rate - 1.0f);
    rifle_timer.trigger = 1000.0f / r_fire_rate;
  }
  if (actions.is_active(SHOTGUN) && actions.is_active(PLUS) &&
      general_timer.ready()) {
    s_fire_rate += 0.1f;
    shotgun_timer.trigger = 1000.0f / s_fire_rate;
  }
  if (actions.is_active(SHOTGUN) && actions.is_active(MINUS) &&
      s_fire_rate > 0.1f && general_timer.ready()) {
    s_fire_rate = std::max(0.1f, s_fire_rate - 0.1f);
    shotgun_timer.trigger = 1000.0f / s_fire_rate;
  }

  if (position.x > WIDTH) {
    position.x = WIDTH;
  }
  if (position.x < 0.0f) {
    position.x = 0.0f;
  }
  if (position.y > HEIGHT) {
    position.y = HEIGHT;
  }
  if (position.y < 0.0f) {
    position.y = 0.0f;
  }

  if (general_timer.ready()) {
    general_timer.reset();
  }
}

SFX::SFX(const godot::Ref<godot::AudioStream> &s,
         godot::AudioStreamPlayer *node, float del, float len) {
  soundtrack = s;
  player_node = node;
  delay = del;
  length = len;
  timer = TIMER(del);
  timer.time = del;
  timer.limit = std::max(1000.0f, len);
  pitch = 1.0f;

  if (player_node != nullptr && soundtrack.is_valid()) {
    godot::AudioStreamPlayer &audio_player = *player_node;
    audio_player.set_stream(soundtrack);
  }
}

void SFX::update(float frame) {
  timer.trigger = delay;
  timer.update(frame);
}

void SFX::change_pitch() {
  pitch = static_cast<float>(get_random_value(95, 105)) / 100.0f;
  if (player_node != nullptr) {
    godot::AudioStreamPlayer &audio_player = *player_node;
    audio_player.set_pitch_scale(pitch);
  }
}

void SFX::play_sfx() {
  if (timer.ready()) {
    if (player_node != nullptr && soundtrack.is_valid()) {
      godot::AudioStreamPlayer &audio_player = *player_node;
      audio_player.play();
    }
    timer.reset();
  }
}

void SFX::stop(float max_time) {
  if (player_node == nullptr) {
    return;
  }
  godot::AudioStreamPlayer &audio_player = *player_node;

  if (max_time > 0.0f && timer.time >= max_time && audio_player.is_playing()) {
    audio_player.stop();
    timer.reset();
  } else if (max_time == 0.0f && audio_player.is_playing()) {
    audio_player.stop();
  }
}
