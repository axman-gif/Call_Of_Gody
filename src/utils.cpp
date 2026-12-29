#include "utils.hpp"
#include "assets.hpp"
#include "settings.hpp"

#include <godot_cpp/classes/global_constants.hpp>
#include <godot_cpp/classes/input.hpp>
#include <godot_cpp/core/math.hpp>
#include <godot_cpp/variant/utility_functions.hpp>

#include <algorithm>
#include <utility>

using namespace godot;
// =============================================================================
// General Helpers
// =============================================================================
// Note: `remove_dead<T>` is a header-only template defined in include/utils.hpp
// so it automatically supports any entity vector with `bool alive`.

// =============================================================================
// Math & Gameplay Utilities
// =============================================================================

Vector2 rotate_pt(Vector2 center, float angle, float length) {
  float rad = Math::deg_to_rad(angle);
  float x = center.x + Math::sin(rad) * length;
  float y = center.y - Math::cos(rad) * length;
  return {x, y};
}

Vector2 move_pt(Vector2 point, float movement, float angle) {
  float rad = Math::deg_to_rad(angle);
  float x = point.x + movement * Math::sin(rad);
  float y = point.y - movement * Math::cos(rad);
  return {x, y};
}

Vector2 chase(Vector2 target_pos, Vector2 entity_pos, float movement) {
  float dx = target_pos.x - entity_pos.x;
  float dy = target_pos.y - entity_pos.y;
  float dist = static_cast<float>(target_pos.distance_to(entity_pos));
  if (dist < 1.0f) {
    return entity_pos;
  }
  if (dist <= movement) {
    return target_pos;
  }
  return {entity_pos.x + ((dx / dist) * movement),
          entity_pos.y + ((dy / dist) * movement)};
}
grid_cell locate_grid(Vector2 self_pos) {
  int x = static_cast<int>(self_pos.x / cell_size);
  int y = static_cast<int>(self_pos.y / cell_size);
  return {x, y};
}
float two_points_distance(Vector2 p1, Vector2 p2) { return p1.distance_to(p2); }

bool out_of_range(Vector2 position, float limit_x, float limit_y) {
  return (position.x > limit_x || position.x < 0.0f || position.y > limit_y ||
          position.y < 0.0f);
}

bool distance_trigger(Vector2 target_pos, Vector2 entity_pos,
                      float trigger_distance) {
  float distance = target_pos.distance_squared_to(entity_pos);
  return distance < (trigger_distance * trigger_distance);
}

int get_random_value(int min_val, int max_val) {
  if (min_val > max_val) {
    std::swap(min_val, max_val);
  }
  return static_cast<int>(UtilityFunctions::randi_range(min_val, max_val));
}

int random_sprite() {
  if (zombie_sprites.size() <= 1) {
    return 0;
  }
  return get_random_value(0, static_cast<int>(zombie_sprites.size()) - 1);
}

bool happened(float chance) {
  int test = static_cast<int>(chance * 100.0f);
  return test > get_random_value(0, 10'000);
}

String name_from_path(const String &res_path) {
  return res_path.get_file().get_basename();
}

// =============================================================================
// TIMER & CONTROLS
// =============================================================================

TIMER::TIMER(float t) {
  time = 0.0f;
  trigger = t;
  limit = std::max(1000.0f, t);
}

void TIMER::update(float dt) {
  if (time <= std::max(limit, trigger)) {
    time += dt;
  }
}

bool TIMER::ready() const { return time >= trigger; }

void TIMER::reset() { time = 0.0f; }

CONTROLS::CONTROLS() {
  prev.reset();
  inputs.reset();
}

void CONTROLS::get_input() {
  Input &inpt = input();

  if (inpt.is_key_pressed(KEY_LEFT)) {
    inputs.set(ACT_LEFT);
  }
  if (inpt.is_key_pressed(KEY_RIGHT)) {
    inputs.set(ACT_RIGHT);
  }
  if (inpt.is_key_pressed(KEY_UP)) {
    inputs.set(ACT_UP);
  }
  if (inpt.is_key_pressed(KEY_DOWN)) {
    inputs.set(ACT_DOWN);
  }
  if (inpt.is_key_pressed(KEY_KP_ADD) || inpt.is_key_pressed(KEY_EQUAL) ||
      inpt.is_key_pressed(KEY_PLUS)) {
    inputs.set(ACT_PLUS);
  }
  if (inpt.is_key_pressed(KEY_KP_SUBTRACT) || inpt.is_key_pressed(KEY_MINUS)) {
    inputs.set(ACT_MINUS);
  }
  if (inpt.is_key_pressed(KEY_SPACE)) {
    inputs.set(ACT_SPACE);
  }
  if (inpt.is_key_pressed(KEY_A)) {
    inputs.set(ACT_A);
  }
  if (inpt.is_key_pressed(KEY_S)) {
    inputs.set(ACT_S);
  }
  if (inpt.is_key_pressed(KEY_F)) {
    inputs.set(ACT_F);
  }
  if (inpt.is_key_pressed(KEY_R)) {
    inputs.set(ACT_R);
  }
  if (inpt.is_key_pressed(KEY_Q)) {
    inputs.set(ACT_Q);
  }
  if (inpt.is_key_pressed(KEY_Z)) {
    inputs.set(ACT_Z);
  }
  if (inpt.is_key_pressed(KEY_X)) {
    inputs.set(ACT_X);
  }
  if (inpt.is_key_pressed(KEY_C)) {
    inputs.set(ACT_C);
  }
  if (inpt.is_key_pressed(KEY_1)) {
    inputs.set(ACT_1);
  }
  if (inpt.is_key_pressed(KEY_2)) {
    inputs.set(ACT_2);
  }
  if (inpt.is_key_pressed(KEY_3)) {
    inputs.set(ACT_3);
  }
  if (inpt.is_key_pressed(KEY_4)) {
    inputs.set(ACT_4);
  }
}

void CONTROLS::reset() {
  prev = inputs;
  inputs.reset();
}

bool CONTROLS::is_active(Action action) const { return inputs.test(action); }

bool CONTROLS::is_released(Action action) const {
  return prev.test(action) && !inputs.test(action);
}
