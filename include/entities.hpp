#pragma once

#include "utils.hpp"

#include <godot_cpp/classes/audio_stream.hpp>
#include <godot_cpp/classes/audio_stream_player.hpp>
#include <godot_cpp/classes/font.hpp>
#include <godot_cpp/classes/node2d.hpp>
#include <godot_cpp/classes/ref.hpp>
#include <godot_cpp/variant/color.hpp>
#include <godot_cpp/variant/vector2.hpp>

#include <string>
#include <unordered_map>
#include <vector>

struct Bullet {
  godot::Vector2 position;
  float angle = 0.0f;
  bool seeking = false;
  float seek_d = 150.0f;
  int index = 0;
  int size_r = 5;
  int damage = 70;
  float speed = 0.0f;
  int units = 0;
  int penetration = 2;

  Bullet(godot::Vector2 pos, float ang, bool seek, int n, int dmg);
  void move(float dt);
  void seek(float dt, godot::Vector2 t_pos);
  void draw(godot::Node2D &canvas) const;
  bool collision(int size, godot::Vector2 t_pos) const;
};

struct Ammo {
  godot::Vector2 position;
  int mag = 50;
  int size_r = 25;
  std::string type = "rifle";
  float speed = 500.0f;

  Ammo(godot::Vector2 pos, std::string t);
  void draw(godot::Node2D &canvas) const;
  bool collision(godot::Vector2 t_pos, int t_size) const;
  void seek(godot::Vector2 t_pos, int seek_d, float dt);
};

class Enemy {
public:
  int life = 200;
  int sprite_idx = 0;
  godot::Vector2 position;
  int size_r = 25;
  godot::Color color;
  float speed = 150.0f;
  float detect_d = 200.0f;
  float drop_chance = 7.0f;

  Enemy(int spr);
  void draw(godot::Node2D &canvas) const;
  void draw_label(godot::Node2D &canvas,
                  const godot::Ref<godot::Font> &font) const;
  void chasing(godot::Vector2 player_pos, float frame);
};

class Character {
public:
  godot::Vector2 position;
  float angle = 0.0f;
  godot::Vector2 sight;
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
  bool a_pressed_last = false;
  TIMER general_timer;
  CONTROLS actions;

  Character() = default;
  Character(godot::Vector2 pos);
  void update(float frametime);
  void draw(godot::Node2D &canvas, float w, float h) const;
  void handle_input(float dt);
};

class SFX {
public:
  TIMER timer;
  float length = 1000.0f;
  godot::Ref<godot::AudioStream> soundtrack;
  godot::AudioStreamPlayer *player_node = nullptr;
  float delay = 0.0f;
  float pitch = 1.0f;

  SFX() = default;
  SFX(const godot::Ref<godot::AudioStream> &s, godot::AudioStreamPlayer *node,
      float del, float len);
  void update(float frame);
  void change_pitch();
  void play_sfx();
  void stop(float max_time);
};

extern std::vector<Bullet> active_bullets;
extern std::vector<Enemy> enemies;
extern std::vector<Ammo> active_ammo;
extern std::unordered_map<std::string, bool> plays;
