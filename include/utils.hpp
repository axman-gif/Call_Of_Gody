#pragma once

#include <bitset>

#include <godot_cpp/classes/audio_stream.hpp>
#include <godot_cpp/classes/ref.hpp>
#include <godot_cpp/classes/texture2d.hpp>
#include <godot_cpp/variant/rect2.hpp>
#include <godot_cpp/variant/string.hpp>
#include <godot_cpp/variant/vector2.hpp>

using namespace godot;

Vector2 rotate_pt(Vector2 center, float angle, float length);
Vector2 move_pt(Vector2 point, float movement, float angle);
Vector2 chase(Vector2 target_pos, Vector2 entity_pos,
              float movement);
float two_points_distance(Vector2 p1, Vector2 p2);
bool out_of_range(Vector2 position, float limit_x, float limit_y);
bool distance_trigger(Vector2 target_pos, Vector2 entity_pos,
                      float trigger_distance);
int get_random_value(int min_val, int max_val);
int random_sprite();
bool happened(float chance);
String text_format(const char *fmt, ...);

extern Ref<AudioStream> auto_fire;
extern Ref<AudioStream> single_shot;
extern Ref<AudioStream> shotgun;
extern Ref<AudioStream> BGM_music;
extern Ref<AudioStream> zombie_death;
extern Ref<AudioStream> empty_mag;

extern Ref<Texture2D> zombie_atlas;
extern Rect2 zombie_rects[2];
extern Ref<Texture2D> player_sprite;
extern Ref<Texture2D> Gun;
extern Ref<Texture2D> ammo_box;

void load_assets();
void unload_assets();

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
