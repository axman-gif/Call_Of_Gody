#pragma once

#include <bitset>

#include <godot_cpp/variant/string.hpp>
#include <godot_cpp/variant/vector2.hpp>

using namespace godot;

// --- Math & Utility Functions ---
Vector2 rotate_pt(Vector2 center, float angle, float length);
Vector2 move_pt(Vector2 point, float movement, float angle);
Vector2 chase(Vector2 target_pos, Vector2 entity_pos, float movement);
float two_points_distance(Vector2 p1, Vector2 p2);
bool out_of_range(Vector2 position, float limit_x, float limit_y);
bool distance_trigger(Vector2 target_pos, Vector2 entity_pos,
                      float trigger_distance);
int get_random_value(int min_val, int max_val);
int random_sprite();
bool happened(float chance);
String name_from_path(const String &res_path);

class TIMER {
public:
  float time = 0.0f;
  float trigger = 0.0f;
  float limit = 1000.0f;

  TIMER() = default;
  TIMER(float t);
  void update(float dt);
  bool ready() const;
  void reset();
};

enum Action {
  TURN_L,
  TURN_R,
  FORWARD,
  BACKWARD,
  PLUS,
  MINUS,
  SEEK,
  SHOTGUN,
  RIFLE,
  RESET,
  QUIT
};

struct CONTROLS {
  CONTROLS();
  void get_input();
  void reset();

  bool is_active(Action action) const;
  bool is_released(Action action) const;
  std::bitset<11> prev;
  std::bitset<11> inputs;
};
