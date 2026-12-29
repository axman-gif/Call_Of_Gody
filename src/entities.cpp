#include "entities.hpp"
#include "assets.hpp"
#include "settings.hpp"
#include "utils.hpp"

#include <godot_cpp/classes/global_constants.hpp>
#include <godot_cpp/core/math.hpp>
#include <godot_cpp/variant/utility_functions.hpp>

#include <algorithm>
#include <cmath>
#include <utility>

using namespace godot;

std::vector<Bullet> active_bullets;
std::vector<Enemy> enemies;
std::vector<Ammo> active_ammo;
std::vector<Explosion> explosions;

Explosion::Explosion(Vector2 start_pos, float sz, float dmg) {
  pos = start_pos;
  size_r = sz;
  damage = dmg;
};

bool Explosion::collision(Vector2 t_pos, int t_size) const {
  return distance_trigger(t_pos, pos, static_cast<float>(size_r + t_size));
};

void Explosion::update(float dt) {
  timer.update(dt);
  float n_opacity = (timer.time / timer.trigger);
  color.a = 1.0f * n_opacity;
};

void Explosion::draw() const {
  active_canvas().draw_circle(pos, size_r, color);
};

Bullet::Bullet(Vector2 start_pos, float ang, bool seek, float dmg) {
  pos = start_pos;
  angle = ang;
  seeking = seek;
  seek_d = 150.0f;
  size_r = 5;
  damage = dmg;
  // speed = two_points_distance({0.0f, 0.0f}, {WIDTH, HEIGHT});
  units = 0;
  penetration = 2;
}

void Bullet::move(float dt) {
  float movement = speed * dt;
  pos = move_pt(pos, movement, angle);
}

bool Bullet::collision(Vector2 t_pos, int t_size) const {
  return distance_trigger(t_pos, pos, static_cast<float>(t_size + size_r));
}

void Bullet::track_closest(Vector2 z_pos) {
  // 1. Ignore zombies outside seek range
  if (!distance_trigger(z_pos, pos, seek_d)) {
    return;
  }

  // 2. If we don't have a target yet, lock onto this zombie
  if (!has_target) {
    target_pos = z_pos;
    has_target = true;
    return;
  }

  // 3. Otherwise, switch only if this zombie is closer than our current target
  float new_dist = two_points_distance(z_pos, pos);
  float curr_dist = two_points_distance(target_pos, pos);
  if (new_dist < curr_dist) {
    target_pos = z_pos;
  }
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

Weapon::Weapon(String weap_name, String sound_key, float rate, float rate_step,
               float min_rate, int pellet_count, float dmg, float drift,
               float delay_threshold, float fast_delay_ms, float max_time_ms,
               bool scale_max_time) {
  name = weap_name;
  sfx_key = sound_key;
  min_fire_rate = std::max(0.1f, min_rate);
  fire_rate = std::max(min_fire_rate, rate);
  initial_fire_rate = fire_rate;
  fire_rate_step = rate_step;
  pellets = std::max(1, pellet_count);
  damage = dmg;
  angle_drift = drift;
  sfx_delay_threshold = delay_threshold;
  sfx_fast_delay_ms = fast_delay_ms;
  sfx_max_time_ms = max_time_ms;
  sfx_scale_max_time = scale_max_time;
  timer = TIMER(1000.0f / fire_rate);
  timer.time = timer.trigger;
  fired = false;
  clipping = false;
}

void Weapon::shoot(Vector2 muzzle_pos, float aim_angle, bool seeking,
                   int &mag) {
  fired = false;
  clipping = false;
  if (mag <= 0) {
    clipping = true;
    return;
  }
  if (!timer.ready()) {
    return;
  }

  for (int n = 0; n < pellets && mag > 0; n++) {
    mag -= 1;
    float spread = static_cast<float>(get_random_value(
                       static_cast<int>(-3.0f * angle_drift * 100.0f),
                       static_cast<int>(3.0f * angle_drift * 100.0f))) /
                   100.0f;
    active_bullets.push_back(
        Bullet(muzzle_pos, aim_angle + spread, seeking, damage));
  }
  fired = true;
  timer.reset();
}

void Weapon::adjust_fire_rate(float delta) {
  fire_rate = std::max(min_fire_rate, fire_rate + delta);
  timer.trigger = 1000.0f / fire_rate;
}

void Weapon::reset() {
  fire_rate = initial_fire_rate;
  timer = TIMER(1000.0f / fire_rate);
  timer.time = timer.trigger;
  fired = false;
  clipping = false;
}

Ammo::Ammo(Vector2 start_pos, String t) {
  pos = start_pos;
  mag = 50;
  size_r = 25;
  type = t;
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
  location = locate_grid(pos);
}

void Enemy::chasing(Vector2 player_pos, float frame) {
  float step = speed * frame / 1000.0f;
  if (distance_trigger(pos, player_pos, detect_d)) {
    pos = chase(player_pos, pos, step);
  }
  location = locate_grid(pos);
  grid[location.y][location.x] = 1;
}

void Enemy::draw() const {
  if (zombie_sprites.empty()) {
    return;
  }
  int count = static_cast<int>(zombie_sprites.size());
  int idx = (sprite_idx >= 0 && sprite_idx < count) ? sprite_idx : 0;
  active_canvas().draw_texture(zombie_sprites[idx],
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
  slot_n = 1;
  load_weapons("res://src/CONFIGS/weapon_configs.csv");
  seeking = false;
  general_timer = TIMER(10.0f);
  actions = CONTROLS();
  location = locate_grid(pos);
}

void Character::load_weapons(const String &csv_path) {
  weapons.clear();

  std::vector<CsvRow> rows = read_csv_data_rows(csv_path);
  for (const CsvRow &row : rows) {
    if (row.columns.size() != 13) {
      UtilityFunctions::push_error(vformat(
          "Invalid weapon CSV row in %s:%d (expected 13 columns, got %d)",
          csv_path, row.line_number, static_cast<int64_t>(row.columns.size())));
      continue;
    }

    String slot_str = row.columns[0].strip_edges();
    String name_str = row.columns[1].strip_edges();
    String sfx_str = row.columns[2].strip_edges();
    if (!slot_str.is_valid_int() || name_str.is_empty() || sfx_str.is_empty()) {
      UtilityFunctions::push_error(
          vformat("Invalid slot/name/sfx_key in %s:%d | %s", csv_path,
                  row.line_number, row.raw_line));
      continue;
    }

    int slot = static_cast<int>(slot_str.to_int());
    if (slot < 1 || slot > 4) {
      UtilityFunctions::push_error(
          vformat("Weapon slot out of range (1..4) in %s:%d: %d", csv_path,
                  row.line_number, slot));
      continue;
    }

    String rate_str = row.columns[3].strip_edges();
    String step_str = row.columns[4].strip_edges();
    String min_rate_str = row.columns[5].strip_edges();
    String pellets_str = row.columns[6].strip_edges();
    String damage_str = row.columns[7].strip_edges();
    String drift_str = row.columns[8].strip_edges();
    String delay_thr_str = row.columns[9].strip_edges();
    String fast_delay_str = row.columns[10].strip_edges();
    String max_time_str = row.columns[11].strip_edges();
    String scale_str = row.columns[12].strip_edges().to_lower();

    bool numbers_ok =
        rate_str.is_valid_float() && step_str.is_valid_float() &&
        min_rate_str.is_valid_float() && pellets_str.is_valid_int() &&
        damage_str.is_valid_int() && drift_str.is_valid_float() &&
        delay_thr_str.is_valid_float() && fast_delay_str.is_valid_float() &&
        max_time_str.is_valid_float();
    bool scale_valid = (scale_str == "true" || scale_str == "1" ||
                        scale_str == "false" || scale_str == "0");
    if (!numbers_ok || !scale_valid) {
      UtilityFunctions::push_error(
          vformat("Invalid numeric/bool field in %s:%d | %s", csv_path,
                  row.line_number, row.raw_line));
      continue;
    }

    bool scale_max_time = (scale_str == "true" || scale_str == "1");
    weapons[slot] =
        Weapon(name_str, sfx_str, static_cast<float>(rate_str.to_float()),
               static_cast<float>(step_str.to_float()),
               static_cast<float>(min_rate_str.to_float()),
               static_cast<int>(pellets_str.to_int()),
               static_cast<int>(damage_str.to_int()),
               static_cast<float>(drift_str.to_float()),
               static_cast<float>(delay_thr_str.to_float()),
               static_cast<float>(fast_delay_str.to_float()),
               static_cast<float>(max_time_str.to_float()), scale_max_time);
  }

  if (weapons.empty()) {
    UtilityFunctions::push_warning(
        vformat("No valid weapons loaded from %s; using defaults", csv_path));
    weapons[1] = Weapon("Rifle", "Game_machine_gun", 10.0f, 1.0f, 1.0f, 1, 70,
                        2.0f, 10.0f, 50.0f, 100.0f, false);
    weapons[2] = Weapon("Shotgun", "shotgun_echo", 0.5f, 0.1f, 0.1f, 5, 70,
                        6.0f, 5.0f, 50.0f, 200.0f, true);
  }

  if (weapons.count(slot_n) == 0) {
    slot_n = (*weapons.begin()).first;
  }
}

void Character::update(float frametime) {
  for (auto &entry : weapons) {
    entry.second.timer.update(frametime);
  }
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
void Character::switch_weapon() {
  if (actions.is_released(ACT_1) && weapons.count(1) > 0) {
    slot_n = 1;
  }
  if (actions.is_released(ACT_2) && weapons.count(2) > 0) {
    slot_n = 2;
  }
  if (actions.is_released(ACT_3) && weapons.count(3) > 0) {
    slot_n = 3;
  }
  if (actions.is_released(ACT_4) && weapons.count(4) > 0) {
    slot_n = 4;
  }
}

void Character::handle_input(float dt) {
  for (auto &entry : weapons) {
    entry.second.fired = false;
    entry.second.clipping = false;
  }
  switch_weapon();

  if (actions.is_released(ACT_Q)) {
    game_over = true;
  }
  if (actions.is_released(ACT_R)) {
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
    for (auto &entry : weapons) {
      entry.second.reset();
    }
  }
  if (actions.is_active(ACT_PLUS) && !actions.is_active(ACT_F)) {
    for (int n = 0; n < 100; n++) {
      enemies.push_back(Enemy(random_sprite()));
    }
  }
  if (actions.is_active(ACT_LEFT) && !actions.is_active(ACT_RIGHT)) {
    angle -= angle_spd * dt;
    angle = std::fmod(angle, 360.0f);
    sight = rotate_pt(pos, angle, static_cast<float>(my_size * 2));
  }
  if (actions.is_active(ACT_RIGHT) && !actions.is_active(ACT_LEFT)) {
    angle += angle_spd * dt;
    angle = std::fmod(angle, 360.0f);
    sight = rotate_pt(pos, angle, static_cast<float>(my_size * 2));
  }
  if (actions.is_active(ACT_UP)) {
    pos = move_pt(pos, speed * dt, angle);
    sight = rotate_pt(pos, angle, static_cast<float>(my_size * 2));
    location = locate_grid(pos);
  }
  if (actions.is_active(ACT_DOWN)) {
    pos = move_pt(pos, -speed * dt, angle);
    sight = rotate_pt(pos, angle, static_cast<float>(my_size * 2));
    location = locate_grid(pos);
  }

  if (actions.is_released(ACT_A)) {
    seeking = !seeking;
  }

  if (weapons.count(slot_n) > 0) {
    Weapon &curr = weapons.at(slot_n);
    if (actions.is_active(ACT_F)) {
      curr.shoot(sight, angle, seeking, mag);
    }
    if (actions.is_active(ACT_F) && actions.is_active(ACT_PLUS) &&
        general_timer.ready()) {
      curr.adjust_fire_rate(curr.fire_rate_step);
    }
    if (actions.is_active(ACT_F) && actions.is_active(ACT_MINUS) &&
        general_timer.ready()) {
      curr.adjust_fire_rate(-curr.fire_rate_step);
    }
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
