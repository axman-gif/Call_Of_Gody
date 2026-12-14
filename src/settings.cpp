#include "settings.hpp"

// --- Environment Configurations ---
float WIDTH = 1280.0f;
float HEIGHT = 720.0f;
int FPS = 0; // 0 = uncapped

// --- Color Palette (Normalized RGBA) ---
const godot::Color WHITE_C = {255.0f / 255.0f, 255.0f / 255.0f, 255.0f / 255.0f, 1.0f};
const godot::Color PINK_C = {255.0f / 255.0f, 150.0f / 255.0f, 255.0f / 255.0f, 1.0f};
const godot::Color GREEN_C = {0.0f / 255.0f, 150.0f / 255.0f, 0.0f / 255.0f, 1.0f};
const godot::Color BLACK_C = {0.0f / 255.0f, 0.0f / 255.0f, 0.0f / 255.0f, 1.0f};
const godot::Color RED_C = {255.0f / 255.0f, 0.0f / 255.0f, 0.0f / 255.0f, 1.0f};
const godot::Color YELLOW_C = {255.0f / 255.0f, 220.0f / 255.0f, 0.0f / 255.0f, 1.0f};
const godot::Color BLUE_C = {0.0f / 255.0f, 0.0f / 255.0f, 255.0f / 255.0f, 1.0f};
const godot::Color PURPLE_C = {255.0f / 255.0f, 0.0f / 255.0f, 255.0f / 255.0f, 1.0f};

const godot::Color SKIN_COLORS[5] = {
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
