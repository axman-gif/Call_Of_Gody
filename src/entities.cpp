#include "entities.hpp"
#include "assets.hpp"
#include "settings.hpp"
#include "utils.hpp"

#include <godot_cpp/classes/global_constants.hpp>
#include <godot_cpp/core/math.hpp>

#include <algorithm>
#include <cmath>
#include <utility>

using namespace godot;

std::vector<Bullet> active_bullets;
std::vector<Enemy> enemies;
std::vector<Ammo> active_ammo;
std::unordered_map<std::string, bool> plays;

Bullet::Bullet(Vector2 start_pos, float ang, bool seek, int n, int dmg) {
  pos = start_pos;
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
  pos = move_pt(pos, movement, angle);
}

bool Bullet::collision(int t_size, Vector2 t_pos) const {
  return distance_trigger(t_pos, pos, static_cast<float>(t_size + size_r));
}

void Bullet::seek(float dt, Vector2 t_pos) {
  if (distance_trigger(t_pos, pos, seek_d)) {
    float movement = speed * dt;
    pos = chase(t_pos, pos, movement);
  } else {
    float movement = speed * dt;
    pos = move_pt(pos, movement, angle);
  }
}

void Bullet::draw() const {
  active_canvas().draw_circle(pos, size_r, YELLOW_C);
}

Ammo::Ammo(Vector2 start_pos, std::string t) {
  pos = start_pos;
  mag = 50;
  size_r = 25;
  type = std::move(t);
  speed = 500.0f;
}

bool Ammo::collision(Vector2 t_pos, int t_size) const {
  return distance_trigger(t_pos, pos, static_cast<float>(size_r + t_size));
}

void Ammo::draw() const {
  active_canvas().draw_texture(ammo_box, {pos.x - size_r, pos.y - size_r});
}

void Ammo::seek(Vector2 t_pos, int seek_d, float dt) {
  if (distance_trigger(t_pos, pos, static_cast<float>(seek_d))) {
    float movement = speed * dt;
    pos = chase(t_pos, pos, movement);
  }
}

Enemy::Enemy(int spr) {
  int max_x = std::max(1, static_cast<int>(100.0f * WIDTH));
  int max_y = std::max(1, static_cast<int>(100.0f * HEIGHT));
  pos = {static_cast<float>(get_random_value(0, max_x)) / 100.0f,
         static_cast<float>(get_random_value(0, max_y)) / 100.0f};
  size_r = my_size;
  life = starting_life;
  sprite_idx = spr;
  color = GREEN_C;
  speed = 150.0f;
  detect_d = 200.0f;
  drop_chance = 7.0f;
}

void Enemy::chasing(Vector2 player_pos, float frame) {
  float step = speed * frame / 1000.0f;
  if (distance_trigger(pos, player_pos, detect_d)) {
    pos = chase(player_pos, pos, step);
  }
}

void Enemy::draw() const {
  active_canvas().draw_texture(zombie_sprites[sprite_idx],
                               {pos.x - size_r, pos.y - size_r});
}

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

Character::Character(Vector2 start_pos) {
  pos = start_pos;
  angle = 0.0f;
  sight = rotate_pt(pos, angle, static_cast<float>(my_size) * 2.0f);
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

  general_timer = TIMER(10.0f);
  actions = CONTROLS();
}

void Character::update(float frametime) {
  rifle_timer.update(frametime);
  shotgun_timer.update(frametime);
  general_timer.update(frametime);
}

void Character::draw(float w, float h) const {
  Node2D &canvas = active_canvas();
  Vector2 direction = rotate_pt(pos, angle, std::hypot(w, h));
  canvas.draw_line(pos, direction, BLACK_C, 2.0f);
  canvas.draw_texture(player_sprite, {pos.x - my_size, pos.y - my_size});
  canvas.draw_set_transform(sight, Math::deg_to_rad(angle));
  canvas.draw_texture(Gun, -gun_half_size);
  canvas.draw_set_transform({0.0f, 0.0f});
}

void Character::handle_input(float dt) {
  if (actions.is_released(QUIT)) {
    game_over = true;
  }
  if (actions.is_released(RESET)) {
    pos = {WIDTH / 2.0f, HEIGHT / 2.0f};
    angle = 0.0f;
    sight = rotate_pt(pos, angle, static_cast<float>(my_size) * 2.0f);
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
    sight = rotate_pt(pos, angle, static_cast<float>(my_size * 2));
  }
  if (actions.is_active(TURN_R) && !actions.is_active(TURN_L)) {
    angle += angle_spd * dt;
    angle = std::fmod(angle, 360.0f);
    sight = rotate_pt(pos, angle, static_cast<float>(my_size * 2));
  }
  if (actions.is_active(FORWARD)) {
    pos = move_pt(pos, speed * dt, angle);
    sight = rotate_pt(pos, angle, static_cast<float>(my_size * 2));
  }
  if (actions.is_active(BACKWARD)) {
    pos = move_pt(pos, -speed * dt, angle);
    sight = rotate_pt(pos, angle, static_cast<float>(my_size * 2));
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
    float drift =
        angle + (static_cast<float>(get_random_value(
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
          angle +
          (static_cast<float>(get_random_value(-3 * shotgun_accuracy * 100,
                                               3 * shotgun_accuracy * 100)) /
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

  if (pos.x > WIDTH) {
    pos.x = WIDTH;
  }
  if (pos.x < 0.0f) {
    pos.x = 0.0f;
  }
  if (pos.y > HEIGHT) {
    pos.y = HEIGHT;
  }
  if (pos.y < 0.0f) {
    pos.y = 0.0f;
  }

  if (general_timer.ready()) {
    general_timer.reset();
  }
}

SFX::SFX(const String &res_path, float volume, float del, float len) {
  name = name_from_path(res_path);
  player_id = create_audio_player(res_path, volume);
  delay = del;
  length = len;
  timer = TIMER(del);
  timer.time = del;
  timer.limit = std::max(1000.0f, len);
  pitch = 1.0f;
}

void SFX::update(float frame) {
  timer.trigger = delay;
  timer.update(frame);
}

void SFX::change_pitch() {
  pitch = static_cast<float>(get_random_value(95, 105)) / 100.0f;
  audio_set_pitch(player_id, pitch);
}

void SFX::play() { audio_play(player_id); }

void SFX::play_sfx() {
  if (timer.ready()) {
    audio_play(player_id);
    timer.reset();
  }
}

void SFX::stop(float max_time) {
  if (max_time > 0.0f && timer.time >= max_time && is_playing()) {
    audio_stop(player_id);
    timer.reset();
  } else if (max_time == 0.0f && is_playing()) {
    audio_stop(player_id);
  }
}

bool SFX::is_playing() const { return audio_is_playing(player_id); }
