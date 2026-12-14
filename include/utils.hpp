#pragma once

#include <bitset>

#include <godot_cpp/classes/audio_stream.hpp>
#include <godot_cpp/classes/ref.hpp>
#include <godot_cpp/classes/texture2d.hpp>
#include <godot_cpp/variant/rect2.hpp>
#include <godot_cpp/variant/string.hpp>
#include <godot_cpp/variant/vector2.hpp>

godot::Vector2 rotate_pt(godot::Vector2 center, float angle, float length);
godot::Vector2 move_pt(godot::Vector2 point, float movement, float angle);
godot::Vector2 chase(godot::Vector2 target_pos, godot::Vector2 entity_pos,
                     float movement);
float two_points_distance(godot::Vector2 p1, godot::Vector2 p2);
bool out_of_range(godot::Vector2 position, float limit_x, float limit_y);
bool distance_trigger(godot::Vector2 target_pos, godot::Vector2 entity_pos,
                      float trigger_distance);
int get_random_value(int min_val, int max_val);
int random_sprite();
bool happened(float chance);
godot::String text_format(const char *fmt, ...);

extern godot::Ref<godot::AudioStream> auto_fire;
extern godot::Ref<godot::AudioStream> single_shot;
extern godot::Ref<godot::AudioStream> shotgun;
extern godot::Ref<godot::AudioStream> BGM_music;
extern godot::Ref<godot::AudioStream> zombie_death;
extern godot::Ref<godot::AudioStream> empty_mag;

extern godot::Ref<godot::Texture2D> zombie_atlas;
extern godot::Rect2 zombie_rects[2];
extern godot::Ref<godot::Texture2D> player_sprite;
extern godot::Ref<godot::Texture2D> Gun;
extern godot::Ref<godot::Texture2D> ammo_box;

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
