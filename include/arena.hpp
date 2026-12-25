#pragma once

#include "assets.hpp"
#include "entities.hpp"

#include <godot_cpp/classes/node2d.hpp>
#include <godot_cpp/variant/string.hpp>

#include <map>
#include <vector>

using namespace godot;

namespace godot {

class CallOfGodyArena : public Node2D {
  GDCLASS(CallOfGodyArena, Node2D)

private:
  Character player;
  std::map<String, SFX> SFXS;
  std::map<String, SFX> BGMs;
  String graphics_api_version = "Unknown";
  float frame = 0.0f;
  float last_frame_ms = 16.6f;
  bool initialized = false;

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
