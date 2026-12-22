#!/usr/bin/env python3
"""Cross-platform system font discovery, SFNT metadata parsing, and GUI font loading."""

from __future__ import annotations

import os
import struct as _struct
import sys
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from pyray import *

from . import constants as _constants

MIN_ASCII_GLYPH_COVERAGE: int = int(
    getattr(_constants, "MIN_ASCII_GLYPH_COVERAGE", 95)
)

_ASCII_START = 0x20
_ASCII_END = 0x7E
_SFNT_TAGS = (b"\x00\x01\x00\x00", b"OTTO", b"true", b"typ1")
_IGNORED_TEXT_CODEPOINTS = frozenset({0xFE0E, 0xFE0F, 0x200D})
_FALLBACK_BASE_SIZE = 24

_attempted_codepoints: Set[int] = set()
_fallback_loaded_cps: Dict[str, Set[int]] = {}
_fallback_cache: List[Tuple[str, Font]] = []

__all__ = [
    "MIN_ASCII_GLYPH_COVERAGE",
    "_decode_sfnt_name",
    "_parse_sfnt_names_from_bytes",
    "_infer_font_from_filename",
    "count_ascii_glyphs_from_bytes",
    "count_ascii_glyphs",
    "font_has_full_ascii",
    "get_system_font_dirs",
    "discover_system_fonts",
    "group_fonts_by_family",
    "_load_gui_font",
    "split_graphemes",
    "pop_last_grapheme",
    "estimate_headless_text_width",
    "unload_fallback_emoji_font",
    "draw_text_with_fallback",
    "measure_text_width",
]


def _parse_cmap_subtable_codepoints(
    cmap_buf: bytes, sub_off: int, wanted: Optional[Set[int]] = None
) -> Set[int]:
    """Return covered codepoints (ASCII 0x20..0x7E when `wanted` is None) mapped to gid != 0."""
    buf_len = len(cmap_buf)
    if sub_off < 0 or sub_off + 2 > buf_len:
        return set()

    fmt = _struct.unpack_from(">H", cmap_buf, sub_off)[0]
    if fmt == 14:
        return set()

    covered: Set[int] = set()
    ascii_only = wanted is None
    if fmt == 0:
        if sub_off + 6 > buf_len:
            return covered
        cps = range(_ASCII_START, _ASCII_END + 1) if ascii_only else [c for c in wanted if 0 <= c < 256]
        for cp in cps:
            idx = sub_off + 6 + cp
            if idx < buf_len and cmap_buf[idx] != 0:
                covered.add(cp)
        return covered

    if fmt == 4:
        if sub_off + 14 > buf_len:
            return covered
        seg_count = _struct.unpack_from(">H", cmap_buf, sub_off + 6)[0] // 2
        if seg_count <= 0:
            return covered
        end_off = sub_off + 14
        start_off = end_off + 2 * seg_count + 2
        delta_off = start_off + 2 * seg_count
        range_off = delta_off + 2 * seg_count
        if range_off + 2 * seg_count > buf_len:
            return covered
        bmp_wanted = [c for c in wanted if c <= 0xFFFF] if not ascii_only else []
        for i in range(seg_count):
            end_c = _struct.unpack_from(">H", cmap_buf, end_off + 2 * i)[0]
            start_c = _struct.unpack_from(">H", cmap_buf, start_off + 2 * i)[0]
            if start_c == 0xFFFF and end_c == 0xFFFF:
                break
            if ascii_only and (end_c < _ASCII_START or start_c > _ASCII_END):
                continue
            id_delta = _struct.unpack_from(">h", cmap_buf, delta_off + 2 * i)[0]
            rpos = range_off + 2 * i
            id_roff = _struct.unpack_from(">H", cmap_buf, rpos)[0]
            cps = (
                range(max(start_c, _ASCII_START), min(end_c, _ASCII_END) + 1)
                if ascii_only
                else [c for c in bmp_wanted if start_c <= c <= end_c]
            )
            for cp in cps:
                if id_roff == 0:
                    gid = (cp + id_delta) & 0xFFFF
                else:
                    g_off = rpos + id_roff + 2 * (cp - start_c)
                    if g_off + 2 > buf_len:
                        continue
                    raw_gid = _struct.unpack_from(">H", cmap_buf, g_off)[0]
                    gid = (raw_gid + id_delta) & 0xFFFF if raw_gid != 0 else 0
                if gid != 0:
                    covered.add(cp)
        return covered

    if fmt in (6, 10):
        hdr_need, rec_off = (10, 6) if fmt == 6 else (20, 12)
        if sub_off + hdr_need > buf_len:
            return covered
        first_c, count_c = _struct.unpack_from(">HH" if fmt == 6 else ">II", cmap_buf, sub_off + rec_off)
        if count_c <= 0:
            return covered
        hi_c = first_c + count_c - 1
        cps = range(max(first_c, _ASCII_START), min(hi_c, _ASCII_END) + 1) if ascii_only else [c for c in wanted if first_c <= c <= hi_c]
        for cp in cps:
            off = sub_off + hdr_need + 2 * (cp - first_c)
            if off + 2 <= buf_len and _struct.unpack_from(">H", cmap_buf, off)[0] != 0:
                covered.add(cp)
        return covered

    if fmt in (12, 13):
        if sub_off + 16 > buf_len:
            return covered
        num_groups = _struct.unpack_from(">I", cmap_buf, sub_off + 12)[0]
        g_base = sub_off + 16
        for g in range(min(num_groups, max(0, (buf_len - g_base) // 12))):
            start_c, end_c, base_gid = _struct.unpack_from(">III", cmap_buf, g_base + 12 * g)
            if ascii_only:
                if end_c < _ASCII_START or start_c > _ASCII_END:
                    continue
                lo, hi = max(start_c, _ASCII_START), min(end_c, _ASCII_END)
                if fmt == 13 and base_gid != 0:
                    covered.update(range(lo, hi + 1))
                elif fmt == 12:
                    covered.update(cp for cp in range(lo, hi + 1) if base_gid + (cp - start_c) != 0)
            else:
                for cp in wanted:
                    if start_c <= cp <= end_c and (base_gid if fmt == 13 else base_gid + (cp - start_c)) != 0:
                        covered.add(cp)
        return covered

    return covered


def _collect_cmap_codepoints(cmap_buf: bytes, wanted: Optional[Set[int]] = None) -> Set[int]:
    """Collect covered codepoints across valid Unicode cmap subtables."""
    if len(cmap_buf) < 4:
        return set()
    _version, num_tables = _struct.unpack_from(">HH", cmap_buf, 0)
    max_tables = min(num_tables, max(0, (len(cmap_buf) - 4) // 8))
    covered: Set[int] = set()
    for i in range(max_tables):
        platform_id, encoding_id, sub_off = _struct.unpack_from(">HHI", cmap_buf, 4 + 8 * i)
        if platform_id == 0 or (platform_id == 3 and encoding_id in (1, 10)):
            covered.update(_parse_cmap_subtable_codepoints(cmap_buf, sub_off, wanted))
    return covered


def _count_ascii_in_cmap_table(cmap_buf: bytes) -> int:
    """Count covered printable ASCII codepoints across valid Unicode cmap subtables."""
    return len(_collect_cmap_codepoints(cmap_buf, None))


def _read_cmap_table_bytes(font_path: Path) -> Optional[bytes]:
    """Read raw `cmap` table bytes from an SFNT/TTC file, or None on unreadable/non-SFNT."""
    try:
        with open(font_path, "rb") as f:
            hdr = f.read(16)
            if len(hdr) < 12:
                return None
            offset = 0
            tag = hdr[:4]
            if tag == b"ttcf":
                if len(hdr) < 16 or _struct.unpack_from(">I", hdr, 8)[0] < 1:
                    return None
                offset = _struct.unpack_from(">I", hdr, 12)[0]
                f.seek(offset)
                sfnt_hdr = f.read(12)
                if len(sfnt_hdr) < 12:
                    return None
                tag = sfnt_hdr[:4]
            else:
                sfnt_hdr = hdr[:12]
            if tag not in _SFNT_TAGS:
                return None
            num_tables = _struct.unpack_from(">H", sfnt_hdr, 4)[0]
            if num_tables <= 0 or num_tables > 512:
                return None
            f.seek(offset + 12)
            dir_bytes = f.read(num_tables * 16)
            cmap_off: Optional[int] = None
            cmap_len: Optional[int] = None
            for i in range(len(dir_bytes) // 16):
                rec_off = i * 16
                if dir_bytes[rec_off : rec_off + 4] == b"cmap":
                    cmap_off, cmap_len = _struct.unpack_from(">II", dir_bytes, rec_off + 8)
                    break
            if cmap_off is None or cmap_len is None or cmap_len < 4:
                return b""
            f.seek(cmap_off)
            return f.read(min(cmap_len, 16 * 1024 * 1024))
    except OSError:
        return None


def count_ascii_glyphs_from_bytes(buf: bytes) -> int:
    """Count printable ASCII glyphs (0x20..0x7E) from SFNT/TTC or raw `cmap` bytes."""
    if len(buf) < 4:
        return 0

    tag = buf[:4]
    offset = 0
    if tag == b"ttcf":
        if len(buf) < 16:
            return 0
        num_fonts = _struct.unpack_from(">I", buf, 8)[0]
        if num_fonts < 1:
            return 0
        offset = _struct.unpack_from(">I", buf, 12)[0]
        if offset + 12 > len(buf):
            return 0
        tag = buf[offset : offset + 4]

    if tag in _SFNT_TAGS:
        if offset + 12 > len(buf):
            return 0
        num_tables = _struct.unpack_from(">H", buf, offset + 4)[0]
        for i in range(num_tables):
            rec_off = offset + 12 + i * 16
            if rec_off + 16 > len(buf):
                break
            if buf[rec_off : rec_off + 4] == b"cmap":
                cmap_off, cmap_len = _struct.unpack_from(">II", buf, rec_off + 8)
                if cmap_off >= len(buf) or cmap_len < 4:
                    return 0
                cmap_end = min(len(buf), cmap_off + cmap_len)
                return _count_ascii_in_cmap_table(buf[cmap_off:cmap_end])
        return 0

    # Fallback: treat as standalone `cmap` table slice (version == 0).
    version = _struct.unpack_from(">H", buf, 0)[0]
    if version == 0:
        return _count_ascii_in_cmap_table(buf)
    return 0


def count_ascii_glyphs(font_path: Path) -> int:
    """Read only the SFNT header, table directory, and `cmap` slice to count ASCII glyphs."""
    cmap_slice = _read_cmap_table_bytes(font_path)
    return _count_ascii_in_cmap_table(cmap_slice) if cmap_slice else 0


def font_has_full_ascii(
    font_path: Path, min_coverage: int = MIN_ASCII_GLYPH_COVERAGE
) -> bool:
    """Return True if `font_path` maps at least `min_coverage` printable ASCII glyphs."""
    return count_ascii_glyphs(Path(font_path)) >= int(min_coverage)


def _decode_sfnt_name(raw: bytes, platform_id: int) -> str:
    """Decode an SFNT `name` record payload according to its platform encoding."""
    if platform_id in (0, 3):
        return raw.decode("utf-16-be", errors="ignore").strip("\x00").strip()
    return raw.decode("latin-1", errors="ignore").strip("\x00").strip()


def _parse_sfnt_names_from_bytes(buf: bytes) -> Tuple[Optional[str], Optional[str]]:
    """Extract `(family, style)` from an SFNT/TTC `name` table in `buf`."""
    if len(buf) < 12:
        return None, None
    tag = buf[:4]
    offset = 0
    if tag == b"ttcf":
        if len(buf) < 16:
            return None, None
        num_fonts = _struct.unpack_from(">I", buf, 8)[0]
        if num_fonts < 1:
            return None, None
        offset = _struct.unpack_from(">I", buf, 12)[0]
        if offset + 12 > len(buf):
            return None, None
        tag = buf[offset : offset + 4]

    if tag not in (b"\x00\x01\x00\x00", b"OTTO", b"true", b"typ1"):
        return None, None

    num_tables = _struct.unpack_from(">H", buf, offset + 4)[0]
    name_offset = None
    name_length = None
    for i in range(num_tables):
        rec_off = offset + 12 + i * 16
        if rec_off + 16 > len(buf):
            break
        t_tag = buf[rec_off : rec_off + 4]
        if t_tag == b"name":
            name_offset = _struct.unpack_from(">I", buf, rec_off + 8)[0]
            name_length = _struct.unpack_from(">I", buf, rec_off + 12)[0]
            break

    if name_offset is None or name_length is None or name_offset + 6 > len(buf):
        return None, None

    count = _struct.unpack_from(">H", buf, name_offset + 2)[0]
    str_off = _struct.unpack_from(">H", buf, name_offset + 4)[0]
    storage_base = name_offset + str_off

    names: Dict[Tuple[int, int], str] = {}
    for i in range(count):
        rec = name_offset + 6 + i * 12
        if rec + 12 > len(buf):
            break
        platform_id, _enc_id, _lang_id, name_id, length, str_rel = _struct.unpack_from(
            ">HHHHHH", buf, rec
        )
        if name_id not in (1, 2, 16, 17):
            continue
        start = storage_base + str_rel
        end = start + length
        if end > len(buf) or length <= 0:
            continue
        decoded = _decode_sfnt_name(buf[start:end], platform_id)
        if decoded:
            key = (name_id, 0 if platform_id == 3 else (1 if platform_id == 0 else 2))
            if key not in names:
                names[key] = decoded

    def pick(nid: int) -> Optional[str]:
        for prio in (0, 1, 2):
            if (nid, prio) in names:
                return names[(nid, prio)]
        return None

    family = pick(16) or pick(1)
    style = pick(17) or pick(2)
    return family, style


def _infer_font_from_filename(path: Path) -> Tuple[str, str]:
    """Infer `(family, style)` from a font filename stem when SFNT names are absent."""
    stem = path.stem.replace("_", " ").replace("-", " ").strip()
    style_words = {"Bold", "Italic", "Oblique", "Regular", "Light", "Medium", "Semibold", "SemiBold", "Black", "Thin", "Condensed"}
    tokens = stem.split()
    found_styles = [t for t in tokens if t in style_words]
    family_tokens = [t for t in tokens if t not in style_words]
    return (" ".join(family_tokens) if family_tokens else stem or path.stem), (" ".join(found_styles) if found_styles else "Regular")


def get_system_font_dirs() -> List[Path]:
    """Return existing OS font search directories for Windows, macOS, and Linux."""
    dirs: List[Path] = []
    if sys.platform.startswith("win"):
        for env_key, sub in (("WINDIR", ("Fonts",)), ("SystemRoot", ("Fonts",)), ("LOCALAPPDATA", ("Microsoft", "Windows", "Fonts"))):
            val = os.environ.get(env_key)
            if val:
                dirs.append(Path(val).joinpath(*sub))
                if env_key == "WINDIR":
                    break
    elif sys.platform == "darwin":
        dirs.extend([Path("/System/Library/Fonts"), Path("/Library/Fonts"), Path.home() / "Library" / "Fonts"])
    else:
        dirs.extend([Path("/usr/share/fonts"), Path("/usr/local/share/fonts"), Path.home() / ".local" / "share" / "fonts", Path.home() / ".fonts"])
    return [d for d in dirs if d.exists() and d.is_dir()]


def discover_system_fonts(
    extra_dirs: Optional[List[Path]] = None,
) -> List[Dict[str, str]]:
    """Discover `.ttf` and `.otf` system fonts cleanly across Windows/Linux/macOS."""
    search_dirs = list(extra_dirs) if extra_dirs is not None else get_system_font_dirs()
    entries: List[Dict[str, str]] = [
        {"family": "Default", "style": "Regular", "path": ""}
    ]
    seen: Set[Tuple[str, str]] = {("default", "regular")}

    for root in search_dirs:
        if not root.exists():
            continue
        try:
            candidates = sorted(root.rglob("*"))
        except OSError:
            continue
        for fp in candidates:
            if not fp.is_file():
                continue
            if fp.suffix.lower() not in (".ttf", ".otf"):
                continue
            if count_ascii_glyphs(fp) < MIN_ASCII_GLYPH_COVERAGE:
                continue
            family: Optional[str] = None
            style: Optional[str] = None
            try:
                with open(fp, "rb") as f:
                    header = f.read(131072)
                family, style = _parse_sfnt_names_from_bytes(header)
            except OSError:
                continue
            if not family:
                family, fallback_style = _infer_font_from_filename(fp)
                style = style or fallback_style
            if not style:
                style = "Regular"

            key = (family.lower(), style.lower())
            if key in seen:
                continue
            seen.add(key)
            entries.append({"family": family, "style": style, "path": str(fp)})

    entries[1:] = sorted(
        entries[1:], key=lambda item: (item["family"].lower(), item["style"].lower())
    )
    return entries


def group_fonts_by_family(
    fonts: List[Dict[str, str]],
) -> Dict[str, List[Dict[str, str]]]:
    """Group discovered font metadata dictionaries by font `family` name."""
    grouped: Dict[str, List[Dict[str, str]]] = {}
    for item in fonts:
        grouped.setdefault(item["family"], []).append(item)
    return grouped


def _load_gui_font(
    font_cfg: Dict[str, Any], system_fonts: List[Dict[str, str]]
) -> Tuple[Font, bool, Dict[str, Any]]:
    """Load the configured GUI `Font` (or fall back to default), returning `(font, is_custom, normalized_cfg)`."""
    cfg = font_cfg if isinstance(font_cfg, dict) else {}
    try:
        size = max(10, min(32, int(14 if cfg.get("size", 14) is None else cfg.get("size", 14))))
    except (TypeError, ValueError):
        size = 14
    family = str(cfg.get("family", "Default")) if cfg.get("family", "Default") is not None else "Default"
    style = str(cfg.get("style", "Regular")) if cfg.get("style", "Regular") is not None else "Regular"
    candidate_path = str(cfg.get("path", "")) if cfg.get("path", "") is not None else ""

    if family == "Default" and not candidate_path:
        return get_font_default(), False, {"family": "Default", "style": "Regular", "size": size, "path": ""}

    if not candidate_path or not os.path.isfile(candidate_path):
        for f in system_fonts:
            if f["family"].lower() == family.lower() and f["style"].lower() == style.lower():
                candidate_path = f["path"]
                break
        if (not candidate_path or not os.path.isfile(candidate_path)) and family != "Default":
            for f in system_fonts:
                if f["family"].lower() == family.lower() and f["path"]:
                    candidate_path, style = f["path"], f["style"]
                    break

    if candidate_path and os.path.isfile(candidate_path) and font_has_full_ascii(Path(candidate_path)):
        loaded: Optional[Font] = None
        try:
            loaded = load_font_ex(candidate_path, size, None, 0)
        except Exception:
            loaded = None
        if loaded is not None:
            tex = getattr(loaded, "texture", None)
            tex_id = getattr(tex, "id", 0) if tex is not None else 0
            try:
                valid = bool(is_font_valid(loaded)) and getattr(loaded, "glyphCount", 0) > 0 and tex_id > 0
            except Exception:
                valid = False
            if valid:
                try:
                    set_texture_filter(loaded.texture, TEXTURE_FILTER_BILINEAR)
                except Exception:
                    pass
                return loaded, True, {"family": family, "style": style, "size": size, "path": candidate_path}
            try:
                unload_font(loaded)
            except Exception:
                pass
    return get_font_default(), False, {"family": "Default", "style": "Regular", "size": size, "path": ""}


def split_graphemes(text: str) -> List[str]:
    """Split `text` into atomic grapheme clusters (variation selectors, ZWJ, combining marks)."""
    if not text:
        return []
    if text.isascii():
        return list(text)
    clusters: List[str] = []
    join_next = False
    for ch in text:
        cp = ord(ch)
        if join_next and clusters:
            clusters[-1] += ch
            join_next = cp == 0x200D
            continue
        if clusters and (
            cp in _IGNORED_TEXT_CODEPOINTS
            or (0x1F3FB <= cp <= 0x1F3FF)
            or unicodedata.category(ch) in ("Mn", "Mc", "Me")
        ):
            clusters[-1] += ch
            join_next = cp == 0x200D
        else:
            clusters.append(ch)
            join_next = False
    return clusters


def pop_last_grapheme(text: str) -> str:
    """Remove the trailing grapheme cluster from `text`."""
    if not text:
        return ""
    if text.isascii():
        return text[:-1]
    clusters = split_graphemes(text)
    return "".join(clusters[:-1]) if clusters else ""


def estimate_headless_text_width(text: str, font_size: float) -> float:
    """Deterministic width estimate when headless, handling emoji and ignored selectors."""
    if not text:
        return 0.0
    fs = float(font_size)
    ratio = float(getattr(_constants, "DEFAULT_CHAR_WIDTH_RATIO", 0.62))
    if text.isascii():
        return len(text) * fs * ratio
    total = 0.0
    for ch in text:
        cp = ord(ch)
        if cp in _IGNORED_TEXT_CODEPOINTS:
            continue
        if cp >= 0x1F000 or (0x2600 <= cp <= 0x27BF) or (0x2B00 <= cp <= 0x2BFF):
            total += fs * 1.5
        else:
            total += fs * ratio
    return total


def _find_emoji_fallback_font_paths() -> List[str]:
    """Return existing system fallback symbol/emoji font paths in priority order."""
    paths: List[str] = []
    seen: Set[str] = set()

    def _add(p: Path) -> None:
        if p.is_file() and str(p) not in seen:
            seen.add(str(p))
            paths.append(str(p))

    if sys.platform.startswith("win"):
        for env_key, sub in (("WINDIR", ("Fonts",)), ("SystemRoot", ("Fonts",)), ("LOCALAPPDATA", ("Microsoft", "Windows", "Fonts"))):
            val = os.environ.get(env_key)
            if val:
                for fname in ("seguiemj.ttf", "seguisym.ttf", "segoeui.ttf"):
                    _add(Path(val).joinpath(*sub) / fname)
    elif sys.platform == "darwin":
        for r in (Path("/System/Library/Fonts"), Path("/Library/Fonts"), Path.home() / "Library" / "Fonts"):
            for fname in ("Apple Symbols.ttf", "Arial Unicode.ttf", "Supplemental/Arial Unicode.ttf"):
                _add(r / fname)
    else:
        targets = ("DejaVuSans.ttf", "Symbola.ttf", "NotoSansSymbols2-Regular.ttf", "NotoSansSymbols-Regular.ttf")
        found: Dict[str, Path] = {}
        for r in get_system_font_dirs():
            try:
                for fp in r.rglob("*.ttf"):
                    if fp.name in targets and fp.name not in found:
                        found[fp.name] = fp
            except OSError:
                continue
        for fname in targets:
            if fname in found:
                _add(found[fname])
    return paths


def _extract_mapped_codepoints(font_path: Path, wanted: Set[int]) -> Optional[Set[int]]:
    """Return subset of `wanted` mapped in SFNT `cmap`, or None if file cannot be parsed."""
    if not wanted:
        return set()
    cmap_buf = _read_cmap_table_bytes(font_path)
    if cmap_buf is None:
        return None
    return _collect_cmap_codepoints(cmap_buf, wanted) if cmap_buf else set()


def _font_has_codepoint(font: Optional[Font], cp: int) -> bool:
    """Return True if `font` is valid and maps `cp` to a non-empty glyph."""
    if font is None:
        return False
    try:
        gcount = int(getattr(font, "glyphCount", 0))
        if not is_font_valid(font) or gcount <= 0:
            return False
        idx = int(get_glyph_index(font, cp))
        if idx < 0 or idx >= gcount or int(font.glyphs[idx].value) != cp:
            return False
        rec, info = get_glyph_atlas_rec(font, cp), get_glyph_info(font, cp)
        return float(getattr(rec, "width", 0.0)) > 0.0 or float(getattr(info, "advanceX", 0.0)) > 0.0
    except Exception:
        return False


def unload_fallback_emoji_font() -> None:
    """Unload cached fallback emoji/symbol fonts and reset lookup caches."""
    global _fallback_cache, _fallback_loaded_cps, _attempted_codepoints
    for _fpath, fb in _fallback_cache:
        try:
            unload_font(fb)
        except Exception:
            pass
    _fallback_cache, _fallback_loaded_cps, _attempted_codepoints = [], {}, set()


def _ensure_fallback_for_text(active_font: Optional[Font], text: str) -> None:
    """Load any unattempted non-ASCII codepoints from `text` into `_fallback_cache` once."""
    needed = {ord(ch) for ch in text if not ch.isascii() and ord(ch) not in _IGNORED_TEXT_CODEPOINTS}
    unseen = {
        cp for cp in needed
        if cp not in _attempted_codepoints
        and not _font_has_codepoint(active_font, cp)
        and not any(_font_has_codepoint(fb, cp) for _p, fb in _fallback_cache)
    }
    if not unseen:
        return
    try:
        if not is_window_ready():
            return
    except Exception:
        return
    _attempted_codepoints.update(unseen)
    remaining = set(unseen)
    for fpath in _find_emoji_fallback_font_paths():
        existing_cps = _fallback_loaded_cps.get(fpath, set())
        cand_cps = existing_cps | remaining
        mapped = _extract_mapped_codepoints(Path(fpath), cand_cps)
        usable = mapped if mapped is not None else cand_cps
        if not (usable - existing_cps):
            continue
        target_cps = sorted(usable)
        fb: Optional[Font] = None
        try:
            cp_buf = ffi.new("int[]", target_cps)
            fb = load_font_ex(fpath, _FALLBACK_BASE_SIZE, ffi.cast("int *", cp_buf), len(target_cps))
        except Exception:
            fb = None
        if fb is None:
            continue
        tex_id = getattr(getattr(fb, "texture", None), "id", 0)
        try:
            valid = bool(is_font_valid(fb)) and int(getattr(fb, "glyphCount", 0)) > 0 and tex_id > 0
        except Exception:
            valid = False
        if not valid:
            try:
                unload_font(fb)
            except Exception:
                pass
            continue
        try:
            set_texture_filter(fb.texture, TEXTURE_FILTER_BILINEAR)
        except Exception:
            pass
        for i, (cached_path, old_fb) in enumerate(_fallback_cache):
            if cached_path == fpath:
                try:
                    unload_font(old_fb)
                except Exception:
                    pass
                _fallback_cache[i] = (fpath, fb)
                break
        else:
            _fallback_cache.append((fpath, fb))
        _fallback_loaded_cps[fpath] = set(target_cps)
        remaining = {cp for cp in remaining if not any(_font_has_codepoint(f2, cp) for _p2, f2 in _fallback_cache)}
        if not remaining:
            break


def _resolve_fallback_font(cp: int) -> Optional[Font]:
    for _fpath, fb in _fallback_cache:
        if _font_has_codepoint(fb, cp):
            return fb
    return None


def _compute_text_segments(
    active_font: Optional[Font], text: str, font_size: float
) -> List[Tuple[str, Optional[Font], str, float]]:
    """Partition non-ASCII `text` into `(kind, font, payload, advance_x)` segments."""
    fs = float(font_size)
    _ensure_fallback_for_text(active_font, text)
    segments: List[Tuple[str, Optional[Font], str, float]] = []
    active_buf: List[str] = []

    def _flush_active() -> None:
        if not active_buf:
            return
        run = "".join(active_buf)
        active_buf.clear()
        adv = 0.0
        if active_font is not None:
            try:
                adv = float(measure_text_ex(active_font, run, fs, 1.0).x)
            except Exception:
                adv = 0.0
        segments.append(("active", active_font, run, (adv if adv > 0.0 else estimate_headless_text_width(run, fs)) + 1.0))

    for ch in text:
        cp = ord(ch)
        if cp in _IGNORED_TEXT_CODEPOINTS:
            continue
        if _font_has_codepoint(active_font, cp):
            active_buf.append(ch)
            continue
        _flush_active()
        fb = _resolve_fallback_font(cp)
        if fb is not None:
            try:
                scale = fs / float(getattr(fb, "baseSize", _FALLBACK_BASE_SIZE) or _FALLBACK_BASE_SIZE)
                info, rec = get_glyph_info(fb, cp), get_glyph_atlas_rec(fb, cp)
                adv = max(float(info.advanceX) * scale, float(rec.width) * scale) + 1.0
            except Exception:
                adv = estimate_headless_text_width(ch, fs)
            segments.append(("fallback", fb, ch, adv))
        else:
            segments.append(("missing", active_font, ch, estimate_headless_text_width(ch, fs)))
    _flush_active()
    return segments


def draw_text_with_fallback(
    active_font: Optional[Font],
    text: str,
    x: float,
    y: float,
    font_size: float,
    color: Color,
) -> None:
    """Draw `text` using `active_font`, falling back per-codepoint for emoji/symbols."""
    if not text:
        return
    fs = float(font_size)
    if text.isascii():
        if active_font is not None:
            draw_text_ex(active_font, text, Vector2(x, y), fs, 1.0, color)
        return
    cur_x = float(x)
    for kind, fnt, payload, adv in _compute_text_segments(active_font, text, fs):
        if kind == "active" and fnt is not None:
            draw_text_ex(fnt, payload, Vector2(cur_x, y), fs, 1.0, color)
        elif kind == "fallback" and fnt is not None:
            draw_text_codepoint(fnt, ord(payload), Vector2(cur_x, y), fs, color)
        elif kind == "missing" and fnt is not None:
            draw_text_ex(fnt, payload, Vector2(cur_x, y), fs, 1.0, color)
        cur_x += adv


def measure_text_width(
    active_font: Optional[Font], text: str, font_size: float
) -> float:
    """Measure rendered text width with fallback glyph support and headless fallback."""
    if not text:
        return 0.0
    fs = float(font_size)
    if text.isascii():
        if active_font is not None and getattr(active_font, "glyphCount", 0) > 0:
            try:
                measured = measure_text_ex(active_font, text, fs, 1.0).x
                if measured > 0.0:
                    return float(measured)
            except Exception:
                pass
        return estimate_headless_text_width(text, fs)

    if active_font is None or getattr(active_font, "glyphCount", 0) <= 0:
        return estimate_headless_text_width(text, fs)
    try:
        if not is_window_ready() or not is_font_valid(active_font):
            return estimate_headless_text_width(text, fs)
    except Exception:
        return estimate_headless_text_width(text, fs)

    segments = _compute_text_segments(active_font, text, fs)
    if not segments:
        return 0.0
    return float(sum(seg[3] for seg in segments))
