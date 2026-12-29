#pragma once

#include "settings.hpp"
#include "utils.hpp"
#include <godot_cpp/variant/color.hpp>

#include <map>
#include <string>
#include <variant>
#include <vector>

using namespace godot;

struct Explosion {
  Vector2 pos;
  bool active = true;
  TIMER timer = TIMER(500.0f);
  float damage = 250.0f;
  float size_r = 100.0f;
  float opacity = 1.0f;
  Color color = YELLOW_C;

  Explosion(Vector2 start_pos, float sz, float dmg);
  bool collision(Vector2 t_pos, int t_size) const;
  void update(float dt);
  void draw() const;
};

struct Bullet {
  Vector2 pos;
  float angle = 0.0f;
  bool seeking = false;
  bool active = true;
  float seek_d = 150.0f;
  bool has_target = false;
  Vector2 target_pos;
  float size_r = 5.0f;
  float damage = 70.0f;
  float speed = 1200.0f;
  int units = 0;
  int penetration = 2;

  Bullet(Vector2 start_pos, float ang, bool seek, float dmg);
  void move(float dt);
  void track_closest(Vector2 z_pos);
  void seek(float dt, Vector2 t_pos);
  void draw() const;
  bool collision(Vector2 t_pos, int t_size) const;
};

struct Weapon {
  String name;
  String sfx_key;
  float fire_rate = 1.0f;
  float initial_fire_rate = 1.0f;
  float fire_rate_step = 1.0f;
  float min_fire_rate = 1.0f;
  int pellets = 1;
  float damage = 70.0f;
  float angle_drift = 2.0f;
  float sfx_delay_threshold = 10.0f;
  float sfx_fast_delay_ms = 50.0f;
  float sfx_max_time_ms = 200.0f;
  bool sfx_scale_max_time = false;
  TIMER timer;
  bool fired = false;
  bool clipping = false;

  Weapon() = default;
  Weapon(String weap_name, String sound_key, float rate, float rate_step,
         float min_rate, int pellet_count, float dmg, float drift,
         float delay_threshold = 10.0f, float fast_delay_ms = 50.0f,
         float max_time_ms = 200.0f, bool scale_max_time = false);
  void shoot(Vector2 muzzle_pos, float aim_angle, bool seeking, int &mag);
  void adjust_fire_rate(float delta);
  void reset();
};

struct Ammo {
  Vector2 pos;
  int mag = 50;
  float size_r = 25.0f;
  String type = "rifle";
  float speed = 500.0f;
  bool active = true;

  Ammo() = default;
  Ammo(Vector2 start_pos, String t = "Rifle");
  void draw() const;
  bool collision(Vector2 t_pos, int t_size) const;
  void seek(Vector2 t_pos, int seek_d, float dt);
};

class Enemy {
public:
  int life = 200;
  int sprite_idx = 0;
  Vector2 pos;
  float size_r = 25.0f;
  Color color;
  float speed = 150.0f;
  float detect_d = 200.0f;
  float drop_chance = 8.0f;
  bool active = true;
  grid_cell location;

  Enemy(int spr);
  void draw() const;
  void draw_label() const;
  void chasing(Vector2 player_pos, float frame);
};

class Character {
public:
  Vector2 pos;
  float angle = 0.0f;
  Vector2 sight;
  float speed = 300.0f;
  float angle_spd = 180.0f;
  int mag = 1000;
  int magnet = 100;
  float size = 25.0f;
  grid_cell location;

  int slot_n = 1;
  std::map<int, Weapon> weapons;

  bool seeking = false;
  TIMER general_timer = TIMER(20.0f);
  CONTROLS actions;

  Character() = default;
  Character(Vector2 start_pos);
  void load_weapons(const String &csv_path);
  void update(float frametime);
  void draw(float w, float h) const;
  void switch_weapon();
  void handle_input(float dt);
};

extern std::vector<Bullet> active_bullets;
extern std::vector<Enemy> enemies;
extern std::vector<Ammo> active_ammo;
extern std::vector<Explosion> explosions;
