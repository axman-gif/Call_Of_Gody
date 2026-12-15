#pragma once

#include <godot_cpp/variant/color.hpp>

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
