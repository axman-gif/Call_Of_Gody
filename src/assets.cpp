#include "assets.hpp"
#include "settings.hpp"
#include "utils.hpp"

#include <godot_cpp/classes/atlas_texture.hpp>
#include <godot_cpp/classes/audio_stream.hpp>
#include <godot_cpp/classes/audio_stream_ogg_vorbis.hpp>
#include <godot_cpp/classes/audio_stream_player.hpp>
#include <godot_cpp/classes/dir_access.hpp>
#include <godot_cpp/classes/file_access.hpp>
#include <godot_cpp/classes/global_constants.hpp>
#include <godot_cpp/classes/image.hpp>
#include <godot_cpp/classes/image_texture.hpp>
#include <godot_cpp/classes/node.hpp>
#include <godot_cpp/classes/object.hpp>
#include <godot_cpp/classes/resource_loader.hpp>
#include <godot_cpp/classes/scene_tree.hpp>
#include <godot_cpp/classes/theme_db.hpp>
#include <godot_cpp/core/memory.hpp>
#include <godot_cpp/core/object.hpp>
#include <godot_cpp/variant/color.hpp>
#include <godot_cpp/variant/node_path.hpp>
#include <godot_cpp/variant/rect2i.hpp>
#include <godot_cpp/variant/utility_functions.hpp>
#include <godot_cpp/variant/variant.hpp>
#include <godot_cpp/variant/vector2i.hpp>

#include <algorithm>
#include <cmath>
#include <exception>
#include <set>

using namespace godot;

// --- Shared Visual Assets ---
Ref<Texture2D> zombie_atlas;
std::vector<Rect2> zombie_rects;
std::vector<Ref<Texture2D>> zombie_sprites;
Ref<Texture2D> player_sprite;
Ref<Texture2D> Gun;
Vector2 gun_half_size;
Ref<Texture2D> ammo_box;
Ref<Font> default_font;

// --- Discovered Asset Registries & Stream Cache ---
std::map<String, String> config_paths;
std::map<String, String> texture_paths;
std::map<String, String> bgm_paths;
std::map<String, String> sfx_paths;
std::map<String, Ref<Texture2D>> textures;
static std::map<String, Ref<AudioStream>> audio_streams;

// =============================================================================
// Godot Engine Plumbing (All Low-Level Pointer Handling Isolated Here)
// =============================================================================

static uint64_t active_arena_id = 0;
static Node2D *current_canvas_ptr = nullptr;

Engine &engine() { return *Engine::get_singleton(); }
Input &input() { return *Input::get_singleton(); }
RenderingServer &renderer() { return *RenderingServer::get_singleton(); }

void set_active_arena(uint64_t node_id) { active_arena_id = node_id; }

void clear_active_arena() { active_arena_id = 0; }

void set_active_canvas(uint64_t node_id) {
  current_canvas_ptr = Object::cast_to<Node2D>(ObjectDB::get_instance(node_id));
}

void clear_active_canvas() { current_canvas_ptr = nullptr; }

Node2D &active_canvas() { return *current_canvas_ptr; }

void quit_scene() {
  if (active_arena_id == 0) {
    return;
  }
  Node *node_ptr =
      Object::cast_to<Node>(ObjectDB::get_instance(active_arena_id));
  if (node_ptr != nullptr) {
    Node &node = *node_ptr;
    SceneTree *tree_ptr = node.get_tree();
    if (tree_ptr != nullptr) {
      SceneTree &tree = *tree_ptr;
      tree.quit();
    }
  }
}

String get_graphics_api_version() {
  RenderingServer *rs_ptr = RenderingServer::get_singleton();
  if (rs_ptr == nullptr) {
    return "Unknown";
  }

  RenderingServer &rs = *rs_ptr;
  String driver = rs.get_current_rendering_driver_name();
  String api_ver = rs.get_video_adapter_api_version();
  String gpu_name = rs.get_video_adapter_name();

  String combined = driver;
  if (!api_ver.is_empty()) {
    combined += String(" ") + api_ver;
  }
  if (!gpu_name.is_empty()) {
    combined += String(" (") + gpu_name + String(")");
  }

  return combined.is_empty() ? String("Unknown") : combined;
}

float get_text_width(const String &text, int size) {
  if (default_font.is_null()) {
    return 0.0f;
  }
  const Font &font_obj = *default_font.ptr();
  return font_obj.get_string_size(text, HORIZONTAL_ALIGNMENT_LEFT, -1.0f, size)
      .x;
}

static AudioStreamPlayer *find_audio_player(uint64_t player_id) {
  if (player_id == 0) {
    return nullptr;
  }
  return Object::cast_to<AudioStreamPlayer>(ObjectDB::get_instance(player_id));
}

static Ref<AudioStream> load_ogg_asset(const String &res_path) {
  ResourceLoader *loader_ptr = ResourceLoader::get_singleton();
  if (loader_ptr != nullptr) {
    ResourceLoader &loader = *loader_ptr;
    if (loader.exists(res_path)) {
      Ref<AudioStream> imported_audio = loader.load(res_path);
      if (imported_audio.is_valid()) {
        return imported_audio;
      }
    }
  }
  return AudioStreamOggVorbis::load_from_file(res_path);
}

uint64_t create_audio_player(const String &res_path, float volume_linear) {
  if (active_arena_id == 0) {
    return 0;
  }
  Node *parent_ptr =
      Object::cast_to<Node>(ObjectDB::get_instance(active_arena_id));
  if (parent_ptr == nullptr) {
    return 0;
  }
  Node &parent = *parent_ptr;

  String base_name = name_from_path(res_path);
  String node_name = base_name;
  if (res_path.contains("/BGMs/")) {
    node_name = String("bgm_") + base_name;
  } else if (res_path.contains("/SFXs/")) {
    node_name = String("sfx_") + base_name;
  }
  Node *existing_ptr = parent.get_node_or_null(NodePath(node_name));
  AudioStreamPlayer *channel_ptr =
      Object::cast_to<AudioStreamPlayer>(existing_ptr);

  if (channel_ptr == nullptr) {
    channel_ptr = memnew(AudioStreamPlayer);
    AudioStreamPlayer &new_channel = *channel_ptr;
    new_channel.set_name(node_name);
    parent.add_child(channel_ptr);
  }

  AudioStreamPlayer &channel = *channel_ptr;
  float volume_db =
      (volume_linear > 0.001f) ? (20.0f * std::log10(volume_linear)) : -80.0f;
  channel.set_volume_db(volume_db);

  Ref<AudioStream> stream;
  auto cached_it = audio_streams.find(res_path);
  if (cached_it != audio_streams.end()) {
    stream = (*cached_it).second;
  } else {
    stream = load_ogg_asset(res_path);
  }
  if (stream.is_valid()) {
    channel.set_stream(stream);
  }

  return channel.get_instance_id();
}

void audio_play(uint64_t player_id) {
  AudioStreamPlayer *player_ptr = find_audio_player(player_id);
  if (player_ptr != nullptr) {
    AudioStreamPlayer &player = *player_ptr;
    if (player.get_stream().is_valid()) {
      player.play();
    }
  }
}

void audio_stop(uint64_t player_id) {
  AudioStreamPlayer *player_ptr = find_audio_player(player_id);
  if (player_ptr != nullptr) {
    AudioStreamPlayer &player = *player_ptr;
    player.stop();
  }
}

bool audio_is_playing(uint64_t player_id) {
  AudioStreamPlayer *player_ptr = find_audio_player(player_id);
  if (player_ptr != nullptr) {
    AudioStreamPlayer &player = *player_ptr;
    return player.is_playing();
  }
  return false;
}

void audio_set_pitch(uint64_t player_id, float pitch) {
  AudioStreamPlayer *player_ptr = find_audio_player(player_id);
  if (player_ptr != nullptr) {
    AudioStreamPlayer &player = *player_ptr;
    player.set_pitch_scale(pitch);
  }
}

void clear_audio_player(uint64_t player_id) {
  AudioStreamPlayer *player_ptr = find_audio_player(player_id);
  if (player_ptr != nullptr) {
    AudioStreamPlayer &player = *player_ptr;
    player.stop();
    player.set_stream(Ref<AudioStream>());
    player.queue_free();
  }
}

// =============================================================================
// SFX Audio Wrapper
// =============================================================================

SFX::SFX(const String &res_path, float volume, float del, float len,
         bool should_play) {
  name = name_from_path(res_path);
  player_id = create_audio_player(res_path, volume);
  delay = del;
  length = len;
  timer = TIMER(del);
  timer.time = del;
  timer.limit = std::max(1000.0f, len);
  pitch = 1.0f;
  play = should_play;
}

void SFX::update(float frame) {
  timer.trigger = delay;
  timer.update(frame);
}

void SFX::change_pitch() {
  pitch = static_cast<float>(get_random_value(95, 105)) / 100.0f;
  audio_set_pitch(player_id, pitch);
}

void SFX::play_bgm() { audio_play(player_id); }

void SFX::play_sfx() {
  if (timer.ready()) {
    audio_play(player_id);
    timer.reset();
  }
}

void SFX::stop(float max_time) {
  if (max_time > 0.0f && timer.time >= max_time && is_playing()) {
    audio_stop(player_id);
    timer.reset();
  } else if (max_time == 0.0f && is_playing()) {
    audio_stop(player_id);
  }
}

bool SFX::is_playing() const { return audio_is_playing(player_id); }

// =============================================================================
// Generic Directory Scanning, Strict CSV Parsing & Audio Configs
// =============================================================================

static bool has_extension(const String &ext,
                          const std::vector<String> &allowed_extensions) {
  for (const String &allowed : allowed_extensions) {
    if (ext == allowed) {
      return true;
    }
  }
  return false;
}

static bool is_ignored_sidecar_extension(const String &ext) {
  return ext == "uid" || ext == "md" || ext == "translation" || ext == "txt" ||
         ext == "csv";
}

static std::vector<String>
scan_asset_directory(const String &dir_path,
                     const std::vector<String> &allowed_extensions,
                     bool warn_on_unexpected) {
  std::set<String> discovered;

  Ref<DirAccess> dir_ref = DirAccess::open(dir_path);
  if (dir_ref.is_null()) {
    UtilityFunctions::push_warning(
        vformat("Failed to open asset directory: %s", dir_path));
    return {};
  }

  DirAccess &dir = *dir_ref.ptr();
  PackedStringArray files = dir.get_files();
  for (int64_t i = 0; i < files.size(); i++) {
    const String &file_name = files[i];
    String effective_name = file_name;
    String ext = file_name.get_extension().to_lower();
    bool from_import = false;

    // Exported Android/PCK builds may list <asset>.<ext>.import instead of the
    // raw source file while ResourceLoader still resolves res://.../<asset>.<ext>
    if (ext == "import") {
      from_import = true;
      effective_name = file_name.get_basename();
      ext = effective_name.get_extension().to_lower();
    }

    if (has_extension(ext, allowed_extensions)) {
      discovered.insert(dir_path.path_join(effective_name));
      continue;
    }

    if (!from_import && warn_on_unexpected &&
        !is_ignored_sidecar_extension(ext)) {
      UtilityFunctions::push_warning(
          vformat("Skipping unsupported asset in %s: %s", dir_path, file_name));
    }
  }

  return std::vector<String>(discovered.begin(), discovered.end());
}

static void scan_config_files(const String &assets_root) {
  config_paths.clear();

  const String suffix = "_configs.csv";
  std::vector<String> csv_files =
      scan_asset_directory(assets_root, {"csv"}, false);
  for (const String &full_path : csv_files) {
    String file_name = full_path.get_file();
    if (file_name.to_lower().ends_with(suffix)) {
      int64_t bank_len = file_name.length() - suffix.length();
      if (bank_len > 0) {
        String bank_name = file_name.substr(0, bank_len);
        config_paths[bank_name] = full_path;
      }
    }
  }
}

String get_config_path(const String &bank_name) {
  auto it = config_paths.find(bank_name);
  if (it != config_paths.end()) {
    return (*it).second;
  }
  return String();
}

Ref<Texture2D> get_texture(const String &key) {
  auto it = textures.find(key);
  if (it != textures.end()) {
    return (*it).second;
  }
  return Ref<Texture2D>();
}

static PackedStringArray split_csv_line(const String &line) {
  PackedStringArray columns;
  String current;
  bool in_quotes = false;
  int64_t len = line.length();

  for (int64_t i = 0; i < len; i++) {
    char32_t ch = line[i];
    if (ch == '\r') {
      continue;
    }
    if (ch == '"') {
      if (in_quotes && (i + 1) < len && line[i + 1] == '"') {
        current += String::chr('"');
        i += 1;
      } else {
        in_quotes = !in_quotes;
      }
    } else if (ch == ',' && !in_quotes) {
      columns.push_back(current);
      current = String();
    } else {
      current += String::chr(ch);
    }
  }
  columns.push_back(current);
  return columns;
}

std::vector<CsvRow> read_csv_data_rows(const String &res_path) {
  std::vector<CsvRow> rows;

  Ref<FileAccess> file_ref = FileAccess::open(res_path, FileAccess::READ);
  if (file_ref.is_null()) {
    UtilityFunctions::push_error(
        vformat("Failed to open CSV config file: %s", res_path));
    return rows;
  }

  FileAccess &file = *file_ref.ptr();
  bool header_skipped = false;
  int line_number = 0;
  while (!file.eof_reached()) {
    String raw_line = file.get_line();
    line_number += 1;

    String trimmed = raw_line.strip_edges();
    if (trimmed.is_empty() || trimmed.begins_with("#")) {
      continue;
    }
    if (!header_skipped) {
      header_skipped = true;
      continue;
    }

    CsvRow row;
    row.line_number = line_number;
    row.raw_line = raw_line;
    row.columns = split_csv_line(raw_line);
    rows.push_back(row);
  }

  return rows;
}

static bool parse_strict_float(const String &raw, float &out_value) {
  String s = raw.strip_edges();
  if (s.is_empty() || !s.is_valid_float()) {
    return false;
  }
  float parsed = static_cast<float>(s.to_float());
  if (!std::isfinite(parsed)) {
    return false;
  }
  out_value = parsed;
  return true;
}

static bool parse_strict_int(const String &raw, int &out_value) {
  String s = raw.strip_edges();
  if (s.is_empty() || !s.is_valid_int()) {
    return false;
  }
  out_value = static_cast<int>(s.to_int());
  return true;
}

static bool parse_strict_bool(const String &raw, bool &out_value) {
  String s = raw.strip_edges().to_lower();
  if (s == "true" || s == "1") {
    out_value = true;
    return true;
  }
  if (s == "false" || s == "0") {
    out_value = false;
    return true;
  }
  return false;
}

static bool parse_fallback_color(const String &raw, Color &out_color) {
  String s = raw.strip_edges();
  String lower = s.to_lower();
  if (lower == "white") {
    out_color = WHITE_C;
    return true;
  }
  if (lower == "pink") {
    out_color = PINK_C;
    return true;
  }
  if (lower == "green") {
    out_color = GREEN_C;
    return true;
  }
  if (lower == "black") {
    out_color = BLACK_C;
    return true;
  }
  if (lower == "red") {
    out_color = RED_C;
    return true;
  }
  if (lower == "yellow") {
    out_color = YELLOW_C;
    return true;
  }
  if (lower == "blue") {
    out_color = BLUE_C;
    return true;
  }
  if (lower == "purple") {
    out_color = PURPLE_C;
    return true;
  }
  if (lower == "skin") {
    out_color = SKIN_COLORS[2];
    return true;
  }
  if (!s.is_empty() && Color::html_is_valid(s)) {
    out_color = Color::html(s);
    return true;
  }
  return false;
}

static void log_csv_row_error(const String &csv_path, const CsvRow &row,
                              const String &reason) {
  UtilityFunctions::push_error(vformat("Malformed CSV row in %s:%d (%s) | %s",
                                       csv_path, row.line_number, reason,
                                       row.raw_line));
}

static void scan_audio_directory(const String &dir_path,
                                 std::map<String, String> &target_map) {
  target_map.clear();

  std::vector<String> audio_files =
      scan_asset_directory(dir_path, {"ogg"}, true);
  for (const String &full_path : audio_files) {
    Ref<AudioStream> stream;
    bool valid_stream = false;
    try {
      stream = load_ogg_asset(full_path);
      valid_stream = stream.is_valid() &&
                     Object::cast_to<AudioStream>(stream.ptr()) != nullptr;
    } catch (const std::exception &err) {
      UtilityFunctions::push_warning(
          vformat("Exception loading audio asset %s: %s", full_path,
                  String(err.what())));
      continue;
    } catch (...) {
      UtilityFunctions::push_warning(
          vformat("Unknown error loading audio asset %s", full_path));
      continue;
    }

    if (!valid_stream) {
      UtilityFunctions::push_warning(
          vformat("Skipping invalid audio asset: %s", full_path));
      continue;
    }

    String key = name_from_path(full_path);
    audio_streams[full_path] = stream;
    target_map[key] = full_path;
  }
}

static void load_audio_assets() {
  audio_streams.clear();
  scan_audio_directory("res://assets/BGMs", bgm_paths);
  scan_audio_directory("res://assets/SFXs", sfx_paths);
}

void load_audio_bank(const String &bank_name,
                     const std::map<String, String> &discovered_paths,
                     std::map<String, SFX> &out_map) {
  out_map.clear();

  String csv_path = get_config_path(bank_name);
  if (csv_path.is_empty()) {
    UtilityFunctions::push_warning(vformat(
        "No %s_configs.csv found in res://assets; using defaults", bank_name));
  } else {
    std::vector<CsvRow> rows = read_csv_data_rows(csv_path);
    for (const CsvRow &row : rows) {
      if (row.columns.size() != 6) {
        log_csv_row_error(
            csv_path, row,
            vformat("expected exactly 6 columns, got %d",
                    static_cast<int64_t>(row.columns.size())));
        continue;
      }

      String key = row.columns[0].strip_edges();
      if (key.is_empty()) {
        log_csv_row_error(csv_path, row, "empty file_name column");
        continue;
      }

      auto discovered_it = discovered_paths.find(key);
      if (discovered_it == discovered_paths.end()) {
        UtilityFunctions::push_warning(
            vformat("Skipping audio config '%s' in %s:%d: no matching .ogg",
                    key, csv_path, row.line_number));
        continue;
      }

      float volume = 1.0f;
      if (!parse_strict_float(row.columns[2], volume) || volume < 0.0f ||
          volume > 1.0f) {
        log_csv_row_error(csv_path, row,
                          vformat("invalid volume '%s' (expected 0.0..1.0)",
                                  row.columns[2].strip_edges()));
        continue;
      }

      float delay = 0.0f;
      if (!parse_strict_float(row.columns[3], delay) || delay < 0.0f) {
        log_csv_row_error(csv_path, row,
                          vformat("invalid delay_ms '%s' (expected >= 0)",
                                  row.columns[3].strip_edges()));
        continue;
      }

      float length = 1000.0f;
      if (!parse_strict_float(row.columns[4], length) || length < 0.0f) {
        log_csv_row_error(csv_path, row,
                          vformat("invalid length_ms '%s' (expected >= 0)",
                                  row.columns[4].strip_edges()));
        continue;
      }

      bool play_flag = false;
      if (!parse_strict_bool(row.columns[5], play_flag)) {
        log_csv_row_error(csv_path, row,
                          vformat("invalid play flag '%s' (expected true/false)",
                                  row.columns[5].strip_edges()));
        continue;
      }

      out_map[key] =
          SFX((*discovered_it).second, volume, delay, length, play_flag);
    }
  }

  for (const auto &entry : discovered_paths) {
    if (out_map.count(entry.first) == 0) {
      out_map[entry.first] = SFX(entry.second);
    }
  }
}

// =============================================================================
// Texture & Dynamic Zombie Atlas Loading
// =============================================================================

struct TextureConfigEntry {
  String file_name;
  String role;
  int fallback_size = 0;
  Color fallback_color = WHITE_C;
};

static Ref<Texture2D> make_fallback_texture(const String &name, int size,
                                            Color color) {
  int safe_size = std::max(1, size);
  Ref<Image> img_ref =
      Image::create_empty(safe_size, safe_size, false, Image::FORMAT_RGBA8);
  if (img_ref.is_valid()) {
    Image &img = *img_ref.ptr();
    img.fill(color);
    Ref<ImageTexture> tex = ImageTexture::create_from_image(img_ref);
    if (tex.is_valid()) {
      ImageTexture &tex_obj = *tex.ptr();
      tex_obj.set_name(name);
    }
    return tex;
  }
  return Ref<Texture2D>();
}

static Ref<Texture2D> load_texture_asset(const String &res_path) {
  ResourceLoader *loader_ptr = ResourceLoader::get_singleton();
  if (loader_ptr != nullptr) {
    ResourceLoader &loader = *loader_ptr;
    if (loader.exists(res_path)) {
      Ref<Texture2D> imported_tex = loader.load(res_path);
      if (imported_tex.is_valid()) {
        return imported_tex;
      }
    }
  }

  Ref<Image> img = Image::load_from_file(res_path);
  if (img.is_valid()) {
    return ImageTexture::create_from_image(img);
  }
  return Ref<Texture2D>();
}

static Ref<Image> extract_rgba8_image(const Ref<Texture2D> &tex_ref) {
  if (tex_ref.is_null()) {
    return Ref<Image>();
  }
  const Texture2D &tex = *tex_ref.ptr();
  Ref<Image> img_ref = tex.get_image();
  if (img_ref.is_null()) {
    return Ref<Image>();
  }

  Image &img = *img_ref.ptr();
  // Android VRAM-compressed textures (ETC2/ASTC) must be decompressed before
  // convert/blit
  if (img.is_compressed()) {
    img.decompress();
  }
  if (img.get_format() != Image::FORMAT_RGBA8) {
    img.convert(Image::FORMAT_RGBA8);
  }
  return img_ref;
}

static Ref<Texture2D> find_texture_case_insensitive(const String &target_key) {
  String target_lower = target_key.to_lower();
  for (const auto &entry : textures) {
    if (entry.first.to_lower() == target_lower) {
      return entry.second;
    }
  }
  return Ref<Texture2D>();
}

static std::vector<TextureConfigEntry> parse_texture_configs() {
  std::vector<TextureConfigEntry> entries;
  String csv_path = get_config_path("Textures");
  if (csv_path.is_empty()) {
    return entries;
  }

  std::vector<CsvRow> rows = read_csv_data_rows(csv_path);
  for (const CsvRow &row : rows) {
    if (row.columns.size() != 4) {
      log_csv_row_error(csv_path, row,
                        vformat("expected exactly 4 columns, got %d",
                                static_cast<int64_t>(row.columns.size())));
      continue;
    }

    String file_name = row.columns[0].strip_edges();
    String role = row.columns[1].strip_edges().to_lower();
    if (file_name.is_empty() || role.is_empty()) {
      log_csv_row_error(csv_path, row, "empty file_name or role column");
      continue;
    }

    int fallback_size = 0;
    if (!parse_strict_int(row.columns[2], fallback_size) || fallback_size < 0) {
      log_csv_row_error(csv_path, row,
                        vformat("invalid fallback_size '%s' (expected >= 0)",
                                row.columns[2].strip_edges()));
      continue;
    }

    Color fallback_color = WHITE_C;
    if (!parse_fallback_color(row.columns[3], fallback_color)) {
      log_csv_row_error(
          csv_path, row,
          vformat("invalid fallback_color '%s' (expected palette name or #hex)",
                  row.columns[3].strip_edges()));
      continue;
    }

    TextureConfigEntry entry;
    entry.file_name = file_name;
    entry.role = role;
    entry.fallback_size = fallback_size;
    entry.fallback_color = fallback_color;
    entries.push_back(entry);
  }

  return entries;
}

static void build_zombie_atlas(const std::vector<String> &zombie_keys) {
  zombie_atlas.unref();
  zombie_rects.clear();
  zombie_sprites.clear();

  if (zombie_keys.empty()) {
    zombie_sprites.push_back(
        make_fallback_texture("zombie_fallback", my_size * 2, GREEN_C));
    return;
  }

  std::vector<String> valid_keys;
  std::vector<Ref<Image>> images;
  int atlas_w = 0;
  int atlas_h = 0;

  for (const String &key : zombie_keys) {
    Ref<Texture2D> tex_ref = get_texture(key);
    if (tex_ref.is_null()) {
      tex_ref = make_fallback_texture(key, my_size * 2, GREEN_C);
      textures[key] = tex_ref;
    }

    Ref<Image> img_ref = extract_rgba8_image(tex_ref);
    if (img_ref.is_valid()) {
      const Image &img = *img_ref.ptr();
      atlas_w += img.get_width();
      atlas_h = std::max(atlas_h, img.get_height());
      valid_keys.push_back(key);
      images.push_back(img_ref);
    }
  }

  if (atlas_w > 0 && atlas_h > 0) {
    Ref<Image> atlas_img_ref =
        Image::create_empty(atlas_w, atlas_h, false, Image::FORMAT_RGBA8);
    if (atlas_img_ref.is_valid()) {
      Image &atlas_img = *atlas_img_ref.ptr();
      atlas_img.fill({0.0f, 0.0f, 0.0f, 0.0f});

      int x_offset = 0;
      for (size_t i = 0; i < images.size(); i++) {
        const Image &img = *images[i].ptr();
        int w = img.get_width();
        int h = img.get_height();
        Rect2 region = {static_cast<float>(x_offset), 0.0f,
                        static_cast<float>(w), static_cast<float>(h)};
        zombie_rects.push_back(region);
        atlas_img.blit_rect(images[i], Rect2i(0, 0, w, h),
                            Vector2i(x_offset, 0));
        x_offset += w;
      }

      zombie_atlas = ImageTexture::create_from_image(atlas_img_ref);

      // Wrap each region in an AtlasTexture backed by the single GPU atlas
      for (size_t i = 0; i < valid_keys.size(); i++) {
        Ref<AtlasTexture> sprite;
        sprite.instantiate();
        AtlasTexture &atlas_tex = *sprite.ptr();
        atlas_tex.set_name(valid_keys[i]);
        atlas_tex.set_atlas(zombie_atlas);
        atlas_tex.set_region(zombie_rects[i]);
        zombie_sprites.push_back(sprite);
        textures[valid_keys[i]] = sprite;
      }
      return;
    }
  }

  for (const String &key : zombie_keys) {
    Ref<Texture2D> tex_ref = get_texture(key);
    if (tex_ref.is_null()) {
      tex_ref = make_fallback_texture(key, my_size * 2, GREEN_C);
    }
    zombie_sprites.push_back(tex_ref);
  }
}

static void load_default_font() {
  ThemeDB *theme_db_ptr = ThemeDB::get_singleton();
  if (theme_db_ptr != nullptr) {
    ThemeDB &theme_db = *theme_db_ptr;
    default_font = theme_db.get_fallback_font();
  }
}

static void load_textures() {
  texture_paths.clear();
  textures.clear();
  zombie_atlas.unref();
  zombie_rects.clear();
  zombie_sprites.clear();
  player_sprite.unref();
  Gun.unref();
  ammo_box.unref();
  gun_half_size = {8.0f, 8.0f};

  std::vector<String> image_files = scan_asset_directory(
      "res://assets/Textures", {"png", "webp", "jpg", "jpeg", "svg"}, true);
  for (const String &full_path : image_files) {
    Ref<Texture2D> tex = load_texture_asset(full_path);
    if (tex.is_null()) {
      UtilityFunctions::push_warning(
          vformat("Skipping invalid texture asset: %s", full_path));
      continue;
    }
    String key = name_from_path(full_path);
    texture_paths[key] = full_path;
    textures[key] = tex;
  }

  std::vector<TextureConfigEntry> configs = parse_texture_configs();
  std::vector<String> zombie_keys;
  std::set<String> zombie_key_set;

  for (const TextureConfigEntry &entry : configs) {
    Ref<Texture2D> tex = get_texture(entry.file_name);
    if (tex.is_null()) {
      int size =
          (entry.fallback_size > 0) ? entry.fallback_size : (my_size * 2);
      tex = make_fallback_texture(entry.file_name, size, entry.fallback_color);
      textures[entry.file_name] = tex;
    }

    if (entry.role == "zombie") {
      if (zombie_key_set.insert(entry.file_name).second) {
        zombie_keys.push_back(entry.file_name);
      }
    } else if (entry.role == "player") {
      player_sprite = tex;
    } else if (entry.role == "gun") {
      Gun = tex;
    } else if (entry.role == "ammo") {
      ammo_box = tex;
    }
  }

  // Auto-include any newly dropped unlisted zombie* texture in the atlas
  for (const auto &entry : textures) {
    if (entry.first.to_lower().begins_with("zombie") &&
        zombie_key_set.insert(entry.first).second) {
      zombie_keys.push_back(entry.first);
    }
  }

  build_zombie_atlas(zombie_keys);

  if (ammo_box.is_null()) {
    ammo_box = find_texture_case_insensitive("ammo");
  }
  if (ammo_box.is_null()) {
    ammo_box = make_fallback_texture("Ammo", 50, BLUE_C);
  }

  if (player_sprite.is_null()) {
    player_sprite = find_texture_case_insensitive("player");
  }
  if (player_sprite.is_null()) {
    player_sprite = make_fallback_texture("player", my_size * 2, SKIN_COLORS[2]);
  }

  if (Gun.is_null()) {
    Gun = find_texture_case_insensitive("gun");
  }
  if (Gun.is_null()) {
    Gun = make_fallback_texture("Gun", 16, BLACK_C);
  }
  if (Gun.is_valid()) {
    const Texture2D &gun_tex = *Gun.ptr();
    gun_half_size = {static_cast<float>(gun_tex.get_width()) / 2.0f,
                     static_cast<float>(gun_tex.get_height()) / 2.0f};
  }
}

void load_assets() {
  load_default_font();
  scan_config_files("res://assets");
  load_textures();
  load_audio_assets();
}

void unload_assets() {
  clear_active_canvas();
  clear_active_arena();
  config_paths.clear();
  texture_paths.clear();
  bgm_paths.clear();
  sfx_paths.clear();
  textures.clear();
  audio_streams.clear();
  zombie_sprites.clear();
  zombie_rects.clear();
  zombie_atlas.unref();
  ammo_box.unref();
  player_sprite.unref();
  Gun.unref();
  default_font.unref();
}
