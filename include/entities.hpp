#pragma once

#include "utils.hpp"

#include <godot_cpp/variant/color.hpp>

#include <cstdint>
#include <string>
#include <unordered_map>
#include <vector>

using namespace godot;

struct Bullet {
  Vector2 pos;
  float angle = 0.0f;
  bool seeking = false;
  float seek_d = 150.0f;
  int index = 0;
  int size_r = 5;
  int damage = 70;
  float speed = 0.0f;
  int units = 0;
  int penetration = 2;

  Bullet(Vector2 start_pos, float ang, bool seek, int n, int dmg);
  void move(float dt);
  void seek(float dt, Vector2 t_pos);
  void draw() const;
  bool collision(int t_size, Vector2 t_pos) const;
};

struct Ammo {
  Vector2 pos;
  int mag = 50;
  int size_r = 25;
  std::string type = "rifle";
  float speed = 500.0f;

  Ammo(Vector2 start_pos, std::string t);
  void draw() const;
  bool collision(Vector2 t_pos, int t_size) const;
  void seek(Vector2 t_pos, int seek_d, float dt);
};

class Enemy {
public:
  int life = 200;
  int sprite_idx = 0;
  Vector2 pos;
  int size_r = 25;
  Color color;
  float speed = 150.0f;
  float detect_d = 200.0f;
  float drop_chance = 7.0f;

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
  int size = 25;

  float r_fire_rate = 10.0f;
  TIMER rifle_timer;
  int rifle_accuracy = 2;

  float s_fire_rate = 0.5f;
  TIMER shotgun_timer;
  int shotgun_accuracy = 6;
  bool seeking = false;
  TIMER general_timer;
  CONTROLS actions;

  Character() = default;
  Character(Vector2 start_pos);
  void update(float frametime);
  void draw(float w, float h) const;
  void handle_input(float dt);
};

class SFX {
public:
  String name;
  uint64_t player_id = 0;
  TIMER timer;
  float length = 1000.0f;
  float delay = 0.0f;
  float pitch = 1.0f;

  SFX() = default;
  SFX(const String &res_path, float volume = 1.0f, float del = 0.0f,
      float len = 1000.0f);
  void update(float frame);
  void change_pitch();
  void play();
  void play_sfx();
  void stop(float max_time);
  bool is_playing() const;
};

extern std::vector<Bullet> active_bullets;
extern std::vector<Enemy> enemies;
extern std::vector<Ammo> active_ammo;
extern std::unordered_map<std::string, bool> plays;
