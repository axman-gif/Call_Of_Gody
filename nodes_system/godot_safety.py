"""Godot Object/Node/Resource STL container memory-safety classification helpers."""

from __future__ import annotations

import re
from typing import Any, Dict, FrozenSet, List, Optional, Set, Tuple

from .cpp_lexer import _find_matching, _split_top_level, normalize_cpp_type

STL_CONTAINER_NAMES: FrozenSet[str] = frozenset(
    {
        "std::vector",
        "std::unordered_map",
        "std::map",
        "std::set",
        "std::unordered_set",
        "std::multimap",
        "std::multiset",
        "std::unordered_multimap",
        "std::unordered_multiset",
        "std::deque",
        "std::list",
        "std::forward_list",
        "std::array",
        "std::stack",
        "std::queue",
        "std::priority_queue",
        "std::bitset",
    }
)

STL_WRAPPER_TEMPLATES: FrozenSet[str] = frozenset(
    {
        "std::pair",
        "std::tuple",
        "std::optional",
        "std::variant",
        "std::unique_ptr",
        "std::shared_ptr",
        "std::weak_ptr",
    }
)

GODOT_VALUE_TYPES: FrozenSet[str] = frozenset(
    {
        "Vector2",
        "Vector2i",
        "Vector3",
        "Vector3i",
        "Vector4",
        "Vector4i",
        "Color",
        "Rect2",
        "Rect2i",
        "Transform2D",
        "Transform3D",
        "Basis",
        "Quaternion",
        "Projection",
        "Plane",
        "AABB",
        "String",
        "StringName",
        "NodePath",
        "RID",
        "Callable",
        "Signal",
        "Variant",
        "Array",
        "Dictionary",
        "PackedByteArray",
        "PackedInt32Array",
        "PackedInt64Array",
        "PackedFloat32Array",
        "PackedFloat64Array",
        "PackedStringArray",
        "PackedVector2Array",
        "PackedVector3Array",
        "PackedColorArray",
        "PackedVector4Array",
        "ObjectID",
        "Rectangle",
    }
)

_NON_REFCOUNTED_GODOT_CLASSES: FrozenSet[str] = frozenset(
    {
        "Object",
        "Node",
        "CanvasItem",
        "Node2D",
        "Node3D",
        "Spatial",
        "Control",
        "Viewport",
        "SubViewport",
        "Window",
        "MainLoop",
        "SceneTree",
        "Engine",
        "Input",
        "RenderingServer",
        "ThemeDB",
        "ResourceLoader",
        "MeshInstance",
        "MeshInstance2D",
        "MeshInstance3D",
        "AudioStreamPlayer",
        "AudioStreamPlayer2D",
        "AudioStreamPlayer3D",
        "Sprite2D",
        "Sprite3D",
        "AnimatedSprite2D",
        "AnimatedSprite3D",
        "Camera2D",
        "Camera3D",
        "CollisionShape2D",
        "CollisionShape3D",
        "Area2D",
        "Area3D",
        "StaticBody2D",
        "StaticBody3D",
        "RigidBody2D",
        "RigidBody3D",
        "CharacterBody2D",
        "CharacterBody3D",
        "Timer",
        "CanvasLayer",
        "Label",
        "Button",
        "RichTextLabel",
        "LineEdit",
        "TextEdit",
        "Panel",
        "Container",
        "BoxContainer",
        "HBoxContainer",
        "VBoxContainer",
        "Light2D",
        "PointLight2D",
        "DirectionalLight2D",
        "DirectionalLight3D",
        "OmniLight3D",
        "SpotLight3D",
        "GPUParticles2D",
        "GPUParticles3D",
        "CPUParticles2D",
        "CPUParticles3D",
        "RayCast2D",
        "RayCast3D",
        "TileMap",
        "TileMapLayer",
    }
)

_REFCOUNTED_GODOT_CLASSES: FrozenSet[str] = frozenset(
    {
        "RefCounted",
        "Resource",
        "Tween",
        "AnimationPlayer",
        "AnimationTree",
        "AudioStream",
        "AudioStreamOGG",
        "AudioStreamOggVorbis",
        "AudioStreamWAV",
        "AudioStreamMP3",
        "Texture",
        "Texture2D",
        "Texture3D",
        "Image",
        "ImageTexture",
        "AtlasTexture",
        "Font",
        "FontFile",
        "SystemFont",
        "Mesh",
        "ArrayMesh",
        "Shader",
        "Material",
        "ShaderMaterial",
        "StandardMaterial3D",
        "PackedScene",
        "Script",
        "GDScript",
        "StyleBox",
        "StyleBoxFlat",
        "Theme",
        "World2D",
        "World3D",
        "Environment",
        "InputEvent",
    }
)

GODOT_UNSAFE_CLASSES: FrozenSet[str] = _NON_REFCOUNTED_GODOT_CLASSES | _REFCOUNTED_GODOT_CLASSES

PROJECT_GODOT_CLASSES: FrozenSet[str] = frozenset({"CallOfGodyArena"})

_PROJECT_NON_GODOT_STRUCTS: FrozenSet[str] = frozenset(
    {"Bullet", "Enemy", "Ammo", "Character", "SFX", "TIMER", "CONTROLS"}
)

_GODOT_UNSAFE_SUFFIXES: Tuple[str, ...] = (
    "2D",
    "3D",
    "MeshInstance",
    "AudioStreamPlayer",
    "Texture",
    "Material",
    "Resource",
    "Shader",
    "Viewport",
    "AnimationPlayer",
    "Sprite",
    "Collider",
)

_NON_REFCOUNTED_SUFFIXES: Tuple[str, ...] = (
    "MeshInstance",
    "AudioStreamPlayer",
    "Viewport",
    "AnimationPlayer",
    "Sprite2D",
    "Sprite3D",
    "Area2D",
    "Area3D",
    "Body2D",
    "Body3D",
    "Shape2D",
    "Shape3D",
    "Camera2D",
    "Camera3D",
    "Light2D",
    "Light3D",
    "Particles2D",
    "Particles3D",
    "RayCast2D",
    "RayCast3D",
    "Collider",
)

__all__ = [
    "STL_CONTAINER_NAMES",
    "STL_WRAPPER_TEMPLATES",
    "GODOT_VALUE_TYPES",
    "GODOT_UNSAFE_CLASSES",
    "PROJECT_GODOT_CLASSES",
    "is_stl_container_type",
    "extract_stl_container_args",
    "is_ref_smart_pointer",
    "is_godot_value_type",
    "is_unsafe_godot_element_type",
    "check_stl_container_godot_safety",
    "validate_connection_godot_safety",
]


def _strip_outer_decorators(type_str: str, strip_ptr: bool = False) -> str:
    """Strip outer cv-qualifiers, references, and optionally pointers without touching `<...>`."""
    s = normalize_cpp_type(type_str or "")
    tail_pattern = (
        r"(?:(?<![A-Za-z0-9_])(?:const|volatile)|[*&])+$"
        if strip_ptr
        else r"(?:(?<![A-Za-z0-9_])(?:const|volatile)|&)+$"
    )
    while s:
        prev = s
        s = re.sub(r"^(?:const|volatile)(?:\s+|$)", "", s).strip()
        s = re.sub(tail_pattern, "", s).strip()
        if s == prev:
            break
    return s


def _strip_outer_pointers(type_str: str) -> Tuple[str, bool]:
    """Strip outer `*`, `&`, `const`, `volatile` and report whether any outer `*` existed."""
    no_cv_ref = _strip_outer_decorators(type_str, strip_ptr=False)
    stripped = _strip_outer_decorators(no_cv_ref, strip_ptr=True)
    has_ptr = stripped != no_cv_ref and "*" in no_cv_ref[len(stripped) :]
    if not has_ptr and "*" in no_cv_ref:
        # Check if `*` sits outside any `<...>` template arguments (e.g., `Node * const`).
        stripped_all = _strip_outer_decorators(type_str, strip_ptr=True)
        has_ptr = "*" in no_cv_ref and stripped_all != no_cv_ref
        return stripped_all, has_ptr
    return stripped, has_ptr


def _parse_template_call(norm_or_stripped: str) -> Optional[Tuple[str, List[str]]]:
    """Parse `TemplateName<arg1, arg2, ...>` only when `<` matches the final `>`."""
    s = norm_or_stripped.strip()
    lt = s.find("<")
    if lt <= 0:
        return None
    name = s[:lt].strip()
    if not re.match(r"^[A-Za-z_][A-Za-z0-9_:]*$", name):
        return None
    close_idx = _find_matching(s, lt, "<", ">")
    if close_idx != len(s) - 1:
        return None
    inner = s[lt + 1 : close_idx].strip()
    args = [normalize_cpp_type(a) for a in _split_top_level(inner, ",") if a.strip()]
    return name, args


def _has_godot_unsafe_suffix(core: str) -> bool:
    """Return True if an unseen class name has a Godot Object/Node/Resource suffix."""
    if not core or core in GODOT_VALUE_TYPES or core in _PROJECT_NON_GODOT_STRUCTS:
        return False
    return any(core.endswith(suffix) for suffix in _GODOT_UNSAFE_SUFFIXES)


def _collect_arch_godot_info(
    arch_data: Optional[Dict[str, Any]],
) -> Tuple[Set[str], Set[str]]:
    """Collect project classes in `arch_data` that inherit Godot classes via `base_class`."""
    all_godot: Set[str] = set()
    non_refcounted: Set[str] = set()
    if not isinstance(arch_data, dict):
        return all_godot, non_refcounted

    base_by_name: Dict[str, str] = {}
    for node in arch_data.get("nodes", []):
        if not isinstance(node, dict):
            continue
        name = str(node.get("name") or "").strip()
        base = str(node.get("base_class") or "").strip()
        if name and base:
            base_by_name[name] = base

    for name in base_by_name:
        cur = base_by_name[name]
        visited: Set[str] = {name}
        while cur and cur not in visited:
            visited.add(cur)
            short = cur.rsplit("::", 1)[-1]
            if short in _NON_REFCOUNTED_GODOT_CLASSES or short in PROJECT_GODOT_CLASSES:
                all_godot.add(name)
                non_refcounted.add(name)
                break
            if short in GODOT_UNSAFE_CLASSES or _has_godot_unsafe_suffix(short):
                all_godot.add(name)
                if any(short.endswith(sfx) for sfx in _NON_REFCOUNTED_SUFFIXES):
                    non_refcounted.add(name)
                break
            cur = base_by_name.get(short, "")
    return all_godot, non_refcounted


def extract_stl_container_args(type_str: str) -> Optional[Tuple[str, List[str]]]:
    """Extract `(container_name, args)` for STL containers after stripping outer qualifiers."""
    stripped = _strip_outer_decorators(type_str or "", strip_ptr=True)
    parsed = _parse_template_call(stripped)
    if parsed is None:
        return None
    cname, args = parsed
    if cname in STL_CONTAINER_NAMES:
        return cname, args
    return None


def is_stl_container_type(type_str: str) -> bool:
    """Return True if `type_str` denotes a recognized C++ STL container type."""
    stripped = _strip_outer_decorators(type_str or "", strip_ptr=True)
    if stripped in STL_CONTAINER_NAMES:
        return True
    return extract_stl_container_args(type_str) is not None


def is_godot_value_type(type_str: str) -> bool:
    """Return True if `type_str` is a non-pointer Godot value type (optionally cv/ref)."""
    stripped = _strip_outer_decorators(type_str or "", strip_ptr=False)
    if "*" in stripped or "[" in stripped:
        return False
    short = stripped.rsplit("::", 1)[-1]
    return stripped in GODOT_VALUE_TYPES or short in GODOT_VALUE_TYPES


def is_ref_smart_pointer(type_str: str) -> bool:
    """Return True for safe non-pointer `Ref<T>` smart pointers to Resource/RefCounted types."""
    stripped = _strip_outer_decorators(type_str or "", strip_ptr=False)
    if "*" in stripped:
        return False
    parsed = _parse_template_call(stripped)
    if parsed is None or parsed[0] != "Ref" or len(parsed[1]) != 1:
        return False
    inner = parsed[1][0]
    if "*" in inner or "&" in inner:
        return False
    inner_base = _strip_outer_decorators(inner, strip_ptr=False)
    if not inner_base:
        return False
    short = inner_base.rsplit("::", 1)[-1]
    if short in _NON_REFCOUNTED_GODOT_CLASSES or short in PROJECT_GODOT_CLASSES:
        return False
    if short in GODOT_VALUE_TYPES:
        return False
    if any(short.endswith(sfx) for sfx in _NON_REFCOUNTED_SUFFIXES):
        return False
    return True


def _is_known_godot_type_name(
    core: str,
    has_godot_ns: bool,
    arch_godot: Set[str],
) -> bool:
    """Return True if `core` names a Godot class, Godot value type, or Godot-derived class."""
    short = core.rsplit("::", 1)[-1]
    if short in GODOT_UNSAFE_CLASSES or short in PROJECT_GODOT_CLASSES:
        return True
    if short in GODOT_VALUE_TYPES or short in arch_godot:
        return True
    if _has_godot_unsafe_suffix(short):
        return True
    if has_godot_ns and short not in _PROJECT_NON_GODOT_STRUCTS:
        return True
    return False


def is_unsafe_godot_element_type(
    type_str: str, arch_data: Optional[Dict[str, Any]] = None
) -> Tuple[bool, str]:
    """Recursively check whether `type_str` is unsafe inside an STL container."""
    raw = (type_str or "").strip()
    if not raw:
        return False, ""

    has_godot_ns = bool(re.search(r"\bgodot::", raw))
    norm = normalize_cpp_type(raw)
    no_arr = re.sub(r"\s*\[\d*\]\s*$", "", norm).strip()
    core, has_ptr = _strip_outer_pointers(no_arr)
    arch_godot, arch_non_rc = _collect_arch_godot_info(arch_data)

    if has_ptr:
        parsed_ptr_target = _parse_template_call(core)
        if parsed_ptr_target is not None and parsed_ptr_target[0] == "Ref":
            return (
                True,
                f"raw pointer '{norm}' to Ref<T> is unsafe inside an STL container",
            )
        if _is_known_godot_type_name(core, has_godot_ns, arch_godot):
            return (
                True,
                f"raw Godot pointer '{norm}' is unsafe inside an STL container; "
                "use Ref<T> for Resources or Godot value types",
            )
        return False, ""

    parsed = _parse_template_call(core)
    if parsed is not None:
        tname, targs = parsed
        if tname == "Ref":
            if not is_ref_smart_pointer(no_arr):
                inner_lbl = targs[0] if targs else ""
                return (
                    True,
                    f"unsafe Ref<{inner_lbl}>: '{inner_lbl}' is not a valid "
                    "RefCounted/Resource target for Ref<T>",
                )
            inner_short = _strip_outer_decorators(targs[0], strip_ptr=False).rsplit(
                "::", 1
            )[-1]
            if inner_short in arch_non_rc:
                return (
                    True,
                    f"unsafe Ref<{inner_short}>: '{inner_short}' inherits a "
                    "non-RefCounted Godot class",
                )
            return False, ""

        if tname in STL_CONTAINER_NAMES or tname in STL_WRAPPER_TEMPLATES:
            if tname == "std::bitset":
                return False, ""
            check_args = targs[:1] if tname == "std::array" else targs
            for arg in check_args:
                if arg.strip().isdigit():
                    continue
                unsafe, reason = is_unsafe_godot_element_type(arg, arch_data)
                if unsafe:
                    return True, reason
            return False, ""

    if is_godot_value_type(core):
        return False, ""

    short = core.rsplit("::", 1)[-1]
    if (
        short in GODOT_UNSAFE_CLASSES
        or short in PROJECT_GODOT_CLASSES
        or short in arch_godot
        or _has_godot_unsafe_suffix(short)
    ):
        return (
            True,
            f"Godot Object/Node/Resource class '{short}' cannot be stored directly in an "
            "STL container; use Ref<T> for Resources or Godot value types",
        )

    return False, ""


def check_stl_container_godot_safety(
    type_str: str, arch_data: Optional[Dict[str, Any]] = None
) -> Tuple[bool, str]:
    """Validate that any STL container in `type_str` holds no unsafe Godot Object/Node/Resource types."""
    raw = (type_str or "").strip()
    if not raw:
        return True, ""
    no_arr = re.sub(r"\s*\[\d*\]\s*$", "", normalize_cpp_type(raw)).strip()
    extracted = extract_stl_container_args(no_arr)
    if extracted is None:
        return True, ""

    cname, args = extracted
    if cname == "std::bitset":
        return True, ""
    check_args = args[:1] if cname == "std::array" else args
    for arg in check_args:
        if arg.strip().isdigit():
            continue
        unsafe, reason = is_unsafe_godot_element_type(arg, arch_data)
        if unsafe:
            return (
                False,
                f"Unsafe Godot type '{arg}' in STL container '{no_arr}': {reason}",
            )
    return True, ""


def validate_connection_godot_safety(
    src_type: str,
    dst_type: str,
    existing_data_type: Optional[str] = None,
    arch_data: Optional[Dict[str, Any]] = None,
) -> Tuple[bool, str]:
    """Validate Godot STL memory safety across source, target, and existing edge types."""
    for candidate in (src_type, dst_type, existing_data_type):
        if not candidate:
            continue
        ok, err = check_stl_container_godot_safety(candidate, arch_data)
        if not ok:
            return False, err
    return True, ""
