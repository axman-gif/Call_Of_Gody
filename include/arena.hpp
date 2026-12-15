#pragma once

#include "entities.hpp"
#include "settings.hpp"
#include "utils.hpp"

#include <godot_cpp/classes/audio_stream_player.hpp>
#include <godot_cpp/classes/node2d.hpp>

#include <string>
#include <unordered_map>

using namespace godot;

namespace godot {

class CallOfGodyArena : public Node2D {
  GDCLASS(CallOfGodyArena, Node2D)

private:
  Character player;
  std::unordered_map<std::string, SFX> SFXS;

  AudioStreamPlayer *bgm_player = nullptr;
  AudioStreamPlayer *rifle_player = nullptr;
  AudioStreamPlayer *shotgun_player = nullptr;
  AudioStreamPlayer *pistol_player = nullptr;
  AudioStreamPlayer *death_player = nullptr;
  AudioStreamPlayer *clipping_player = nullptr;

  std::string graphics_api_version = "Unknown";
  float frame = 0.0f;
  float last_frame_ms = 16.6f;
  bool initialized = false;

  AudioStreamPlayer *create_audio_channel(const char *node_name,
                                          float volume_linear);
  void cleanup();

protected:
  static void _bind_methods();

public:
  CallOfGodyArena() = default;
  ~CallOfGodyArena() override;

  void _ready() override;
  void _exit_tree() override;
  void _process(double delta) override;
  void _draw() override;
};

} // namespace godot
