#include "settings.hpp"
#include <vector>
using namespace godot;

// --- Environment Configurations ---
float WIDTH = 1280.0f;
float HEIGHT = 720.0f;
int FPS = 0; // 0 = uncapped

// --- Color Palette (Normalized RGBA) ---
const Color WHITE_C = {255.0f / 255.0f, 255.0f / 255.0f, 255.0f / 255.0f, 1.0f};
const Color PINK_C = {255.0f / 255.0f, 150.0f / 255.0f, 255.0f / 255.0f, 1.0f};
const Color GREEN_C = {0.0f / 255.0f, 150.0f / 255.0f, 0.0f / 255.0f, 1.0f};
const Color BLACK_C = {0.0f / 255.0f, 0.0f / 255.0f, 0.0f / 255.0f, 1.0f};
const Color RED_C = {255.0f / 255.0f, 0.0f / 255.0f, 0.0f / 255.0f, 1.0f};
const Color YELLOW_C = {255.0f / 255.0f, 220.0f / 255.0f, 0.0f / 255.0f, 1.0f};
const Color BLUE_C = {0.0f / 255.0f, 0.0f / 255.0f, 255.0f / 255.0f, 1.0f};
const Color PURPLE_C = {255.0f / 255.0f, 0.0f / 255.0f, 255.0f / 255.0f, 1.0f};

const Color SKIN_COLORS[5] = {
    {141.0f / 255.0f, 85.0f / 255.0f, 36.0f / 255.0f, 1.0f},
    {198.0f / 255.0f, 134.0f / 255.0f, 66.0f / 255.0f, 1.0f},
    {224.0f / 255.0f, 172.0f / 255.0f, 105.0f / 255.0f, 1.0f},
    {241.0f / 255.0f, 194.0f / 255.0f, 125.0f / 255.0f, 1.0f},
    {255.0f / 255.0f, 219.0f / 255.0f, 172.0f / 255.0f, 1.0f}};

// --- Gameplay Parameters ---
int fontsize = 14;
int fontsize2 = 18;
int my_size = 25;

// --- Enemy Configurations ---
int starting_life = 200;
int starting_zombies = 5;

// --- System & Initialization Flags ---
float global_angle = 0.0f;
bool game_over = false;
float cell_size = 200.0f;
float width_cells = 0.0f;
float height_cells = 0.0f;

std::vector<std::vector<int>> grid;
std::vector<int> row;
void init_grid(int w, int h) {
  grid.clear();
  for (int y = 0; y < h; y++) {
    row.clear();
    for (int x = 0; x < w; x++) {
      row.push_back(0);
    }
    grid.push_back(row);
  }
}

void clear_enemies(std::vector<std::vector<int>> &map) {
  for (size_t y = 0; y < map.size(); y++) {
    for (size_t x = 0; x < map[y].size(); x++) {
      if (map[y][x] == 1) {
        map[y][x] = 0;
      }
    }
  }
}