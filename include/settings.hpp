#pragma once

#include <godot_cpp/variant/color.hpp>
#include <vector>
using namespace godot;

// --- Environment Configurations ---
extern float WIDTH;
extern float HEIGHT;
extern int FPS;

// --- Color Palette (RGBA) ---
extern const Color WHITE_C;
extern const Color PINK_C;
extern const Color GREEN_C;
extern const Color BLACK_C;
extern const Color RED_C;
extern const Color YELLOW_C;
extern const Color BLUE_C;
extern const Color PURPLE_C;
extern const Color SKIN_COLORS[5];

// --- Gameplay Parameters ---
extern int fontsize;
extern int fontsize2;
extern int my_size; // Avoids conflict with std::size

// --- Enemy Configurations ---
extern int starting_life;
extern int starting_zombies;

// --- System & Initialization Flags ---
extern float global_angle;
extern bool game_over;

// --- Grid System ---
struct grid_cell {
  int x;
  int y;
};

extern float cell_size, width_cells, height_cells;
extern std::vector<std::vector<int>> grid;
extern std::vector<int> row;
void init_grid(int w = 100, int h = 100);
void clear_enemies(std::vector<std::vector<int>> &map);