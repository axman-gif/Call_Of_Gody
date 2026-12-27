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
  ACT_LEFT,
  ACT_RIGHT,
  ACT_UP,
  ACT_DOWN,
  ACT_PLUS,
  ACT_MINUS,
  ACT_A,
  ACT_S,
  ACT_F,
  ACT_R,
  ACT_Q,
  ACT_1,
  ACT_2,
  ACT_3,
  ACT_4,
  TOTAL_ACTIONS
};

struct CONTROLS {
  CONTROLS();
  void get_input();
  void reset();

  bool is_active(Action action) const;
  bool is_released(Action action) const;
  std::bitset<TOTAL_ACTIONS> prev;
  std::bitset<TOTAL_ACTIONS> inputs;
};
