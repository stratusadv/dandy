from __future__ import annotations

from dataclasses import dataclass
import math

import pygame

MAX_AUTUMN_BREEZE_LEAVES = 18
_LEAF_SPAWN_PAD_PX = 46.0
_LEAF_SWAY_PX = 14.0
_LEAF_HALF_LENGTH_PX = 11.0
_LEAF_HALF_WIDTH_PX = 5.2
_LEAF_ALPHA_GAIN = 0.92

_DARK_LEAF_PALETTE: tuple[tuple[int, int, int], ...] = (
    (237, 168, 71),
    (199, 105, 59),
    (240, 199, 97),
    (150, 145, 69),
)
_LIGHT_LEAF_PALETTE: tuple[tuple[int, int, int], ...] = (
    (176, 112, 38),
    (150, 71, 41),
    (186, 145, 51),
    (112, 115, 51),
)
_DARK_VEIN_RGB = (128, 84, 34)
_LIGHT_VEIN_RGB = (96, 60, 22)

_LEAF_OUTLINE: tuple[tuple[float, float], ...] = (
    (1.0, 0.0),
    (0.66, 0.40),
    (0.18, 0.58),
    (-0.34, 0.46),
    (-1.0, 0.0),
    (-0.34, -0.46),
    (0.18, -0.58),
    (0.66, -0.40),
)


@dataclass(frozen=True)
class AutumnBreezePreset:
    count: int
    opacity: float
    speed: float
    wind: float
    size: float


AUTUMN_BREEZE_PRESETS: dict[str, AutumnBreezePreset] = {
    'off': AutumnBreezePreset(count=0, opacity=0.0, speed=1.0, wind=1.0, size=1.0),
    'breeze': AutumnBreezePreset(count=6, opacity=0.62, speed=0.86, wind=0.62, size=0.94),
    'gust': AutumnBreezePreset(count=11, opacity=0.68, speed=1.00, wind=1.00, size=1.00),
    'squall': AutumnBreezePreset(count=18, opacity=0.74, speed=1.18, wind=1.42, size=1.06),
}


def autumn_breeze_preset_for_level(level: str) -> AutumnBreezePreset | None:
    return AUTUMN_BREEZE_PRESETS.get(level.strip().lower())


AUTUMN_BREEZE_FRAGMENT_SHADER_SOURCE = """
#version 330 core
uniform vec2 u_resolution;
uniform float u_time;
uniform float u_scale;
uniform int u_is_light;
uniform int u_count;
uniform float u_opacity;
uniform float u_speed;
uniform float u_wind;
uniform float u_size;

in vec2 v_pos;
out vec4 f_color;

const int MAX_LEAVES = 18;

float leaf_hash(float a, float b) {
    vec3 p3 = fract(vec3(a, b, a + b) * vec3(0.1031, 0.1030, 0.0973));
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}

vec3 leaf_color(float shade, int is_light) {
    int band = int(clamp(shade * 4.0, 0.0, 3.0));
    if (is_light != 0) {
        if (band == 0) {
            return vec3(0.69, 0.44, 0.15);
        }
        if (band == 1) {
            return vec3(0.59, 0.28, 0.16);
        }
        if (band == 2) {
            return vec3(0.73, 0.57, 0.20);
        }
        return vec3(0.44, 0.45, 0.20);
    }
    if (band == 0) {
        return vec3(0.93, 0.66, 0.28);
    }
    if (band == 1) {
        return vec3(0.78, 0.41, 0.23);
    }
    if (band == 2) {
        return vec3(0.94, 0.78, 0.38);
    }
    return vec3(0.59, 0.57, 0.27);
}

// One deterministic leaf pose keyed by hash(leaf index, fall cycle) derived from u_time.
void leaf_pose(
    int leaf_index,
    float t,
    vec2 res,
    float scale,
    float wind,
    out vec2 position,
    out float angle,
    out float leaf_scale,
    out float fade,
    out float shade
) {
    float fi = float(leaf_index);
    float stable = leaf_hash(fi, 0.0);
    float cycles = t * (0.22 + 0.16 * stable) + stable;
    float idx = floor(cycles);
    float frac = cycles - idx;
    float h1 = leaf_hash(fi, idx + 1.0);
    float h2 = leaf_hash(fi, idx + 7.0);
    float h3 = leaf_hash(fi, idx + 13.0);
    float pad = 46.0 * scale;
    float overscan = 0.25 * res.x;
    float span = res.x + 2.0 * overscan;
    float sway = sin(t * 1.9 + h2 * 6.2831853) * 14.0 * scale;
    float drift = ((h3 - 0.5) * 0.30 + wind * 1.10) * res.x;
    float x = mod(h1 * span + drift * frac, span) - overscan + sway;
    float y = -pad + frac * (res.y + 2.0 * pad);
    position = vec2(x, y);
    float align = clamp(wind * 0.75, 0.0, 0.90);
    angle = h2 * 6.2831853 * (1.0 - align)
        + frac * (1.6 + 2.4 * h3) * 3.1415926 * (1.0 - 0.60 * align);
    leaf_scale = (0.72 + 0.56 * h3) * scale;
    fade = smoothstep(0.0, 0.10, frac) * (1.0 - smoothstep(0.90, 1.0, frac));
    shade = h2;
}

void main() {
    if (u_count <= 0 || u_opacity <= 0.001) {
        discard;
    }
    float scale = max(0.5, u_scale) * u_size;
    float t = u_time * u_speed;
    vec3 out_rgb = vec3(0.0);
    float out_a = 0.0;

    for (int i = 0; i < MAX_LEAVES; i++) {
        if (i >= u_count) {
            break;
        }
        vec2 pos;
        float angle;
        float lscale;
        float fade;
        float shade;
        leaf_pose(i, t, u_resolution, scale, u_wind, pos, angle, lscale, fade, shade);
        if (fade <= 0.01) {
            continue;
        }
        float half_len = 11.0 * lscale;
        float half_wid = 5.2 * lscale;
        vec2 rel = v_pos - pos;
        float bound = half_len * 2.2;
        if (dot(rel, rel) > bound * bound) {
            continue;
        }
        float ca = cos(angle);
        float sa = sin(angle);
        vec2 lp = vec2(rel.x * ca + rel.y * sa, -rel.x * sa + rel.y * ca);
        if (abs(lp.x) > half_len || abs(lp.y) > half_wid) {
            continue;
        }
        float along = lp.x / half_len;
        float taper = 1.0 - along * along;
        float width_at = half_wid * (0.30 + 0.70 * taper) * (0.55 + 0.45 * taper);
        float mask = 1.0 - smoothstep(width_at - 0.9 * lscale, width_at + 0.7 * lscale, abs(lp.y));
        if (mask <= 0.01) {
            continue;
        }
        vec3 leaf_rgb = leaf_color(shade, u_is_light);
        float vein = 1.0 - smoothstep(0.0, 0.9 * lscale, abs(lp.y));
        leaf_rgb = mix(leaf_rgb, leaf_rgb * 0.62, vein * 0.55 * taper);
        float leaf_alpha = mask * u_opacity * fade * 0.92;
        out_rgb = mix(out_rgb, leaf_rgb, clamp(leaf_alpha / max(out_a + leaf_alpha, 0.001), 0.0, 1.0));
        out_a = max(out_a, leaf_alpha);
    }

    if (out_a <= 0.004) {
        discard;
    }
    f_color = vec4(out_rgb, clamp(out_a, 0.0, 0.85));
}
"""


@dataclass(frozen=True)
class _LeafPose:
    x: float
    y: float
    angle: float
    leaf_scale: float
    fade: float
    shade: float


def _smoothstep(edge_0: float, edge_1: float, value: float) -> float:
    if edge_0 == edge_1:
        return 0.0 if value < edge_0 else 1.0
    ratio = (value - edge_0) / (edge_1 - edge_0)
    clamped = max(0.0, min(1.0, ratio))
    return clamped * clamped * (3.0 - 2.0 * clamped)


def _leaf_hash(first: float, second: float) -> float:
    first_frac = (first * 0.1031) % 1.0
    second_frac = (second * 0.1030) % 1.0
    third_frac = ((first + second) * 0.0973) % 1.0
    delta = (
        first_frac * (second_frac + 33.33)
        + second_frac * (third_frac + 33.33)
        + third_frac * (first_frac + 33.33)
    )
    first_frac += delta
    second_frac += delta
    third_frac += delta
    return ((first_frac + second_frac) * third_frac) % 1.0


def _leaf_pose(
    leaf_index: int,
    elapsed_seconds: float,
    viewport_size: tuple[int, int],
    scale: float,
    wind: float,
) -> _LeafPose:
    width = float(viewport_size[0])
    height = float(viewport_size[1])
    leaf_float = float(leaf_index)
    stable = _leaf_hash(leaf_float, 0.0)
    cycles = elapsed_seconds * (0.22 + 0.16 * stable) + stable
    cycle_index = math.floor(cycles)
    frac = cycles - cycle_index
    position_hash = _leaf_hash(leaf_float, cycle_index + 1.0)
    shade_hash = _leaf_hash(leaf_float, cycle_index + 7.0)
    drift_hash = _leaf_hash(leaf_float, cycle_index + 13.0)
    pad = _LEAF_SPAWN_PAD_PX * scale
    overscan = 0.25 * width
    span = width + 2.0 * overscan
    sway = math.sin(elapsed_seconds * 1.9 + shade_hash * 6.2831853) * _LEAF_SWAY_PX * scale
    drift = ((drift_hash - 0.5) * 0.30 + wind * 1.10) * width
    leaf_x = (position_hash * span + drift * frac) % span - overscan + sway
    leaf_y = -pad + frac * (height + 2.0 * pad)
    align = max(0.0, min(0.90, wind * 0.75))
    angle = shade_hash * 6.2831853 * (1.0 - align) + frac * (1.6 + 2.4 * drift_hash) * 3.1415926 * (
        1.0 - 0.60 * align
    )
    leaf_scale = (0.72 + 0.56 * drift_hash) * scale
    fade = _smoothstep(0.0, 0.10, frac) * (1.0 - _smoothstep(0.90, 1.0, frac))
    return _LeafPose(
        x=leaf_x, y=leaf_y, angle=angle, leaf_scale=leaf_scale, fade=fade, shade=shade_hash
    )


def _leaf_palette_band(shade: float) -> int:
    return min(3, max(0, int(shade * 4.0)))


def autumn_breeze_bounds(
    *, level: str, time_seconds: float, resolution: tuple[int, int], scale: float = 1.0
) -> pygame.Rect | None:
    """Compute tight screen-space bounds covering every visible drifting leaf."""
    preset = autumn_breeze_preset_for_level(level)
    if preset is None or preset.count <= 0:
        return None
    width, height = resolution
    if width <= 0 or height <= 0:
        return None
    resolved_scale = max(0.5, float(scale)) * preset.size
    elapsed = time_seconds * preset.speed
    min_x = float(width)
    min_y = float(height)
    max_x = 0.0
    max_y = 0.0
    for leaf_index in range(preset.count):
        pose = _leaf_pose(leaf_index, elapsed, resolution, resolved_scale, preset.wind)
        if pose.fade <= 0.01:
            continue
        pad = _LEAF_SWAY_PX * resolved_scale + _LEAF_HALF_LENGTH_PX * pose.leaf_scale
        if pose.x + pad <= 0.0 or pose.x - pad >= width:
            continue
        min_x = min(min_x, pose.x - pad)
        max_x = max(max_x, pose.x + pad)
        min_y = min(min_y, pose.y - pad)
        max_y = max(max_y, pose.y + pad)
    left = max(0, math.floor(min_x))
    top = max(0, math.floor(min_y))
    right = min(width, math.ceil(max_x))
    bottom = min(height, math.ceil(max_y))
    if right <= left or bottom <= top:
        return None
    return pygame.Rect(left, top, right - left, bottom - top)


_CPU_AUTUMN_BREEZE_OVERLAY_SCRATCH: tuple[tuple[int, int], pygame.Surface] | None = None


def _scratch_autumn_breeze_overlay(size: tuple[int, int]) -> pygame.Surface:
    global _CPU_AUTUMN_BREEZE_OVERLAY_SCRATCH  # noqa: PLW0603
    if (
        _CPU_AUTUMN_BREEZE_OVERLAY_SCRATCH is not None
        and _CPU_AUTUMN_BREEZE_OVERLAY_SCRATCH[0] == size
    ):
        surface = _CPU_AUTUMN_BREEZE_OVERLAY_SCRATCH[1]
        surface.fill((0, 0, 0, 0))
        return surface
    surface = pygame.Surface(size, pygame.SRCALPHA)
    _CPU_AUTUMN_BREEZE_OVERLAY_SCRATCH = (size, surface)
    return surface


def render_autumn_breeze_cpu(
    surface: pygame.Surface,
    *,
    level: str,
    time_seconds: float,
    scale: float = 1.0,
    light_mode: bool = False,
) -> None:
    """Deterministic drifting-leaf CPU renderer matching the GLSL shader layout."""
    preset = autumn_breeze_preset_for_level(level)
    if preset is None or preset.count <= 0:
        return
    size = surface.get_size()
    if size[0] <= 0 or size[1] <= 0:
        return
    resolved_scale = max(0.5, float(scale)) * preset.size
    elapsed = time_seconds * preset.speed
    overlay = _scratch_autumn_breeze_overlay(size)
    palette = _LIGHT_LEAF_PALETTE if light_mode else _DARK_LEAF_PALETTE
    vein_rgb = _LIGHT_VEIN_RGB if light_mode else _DARK_VEIN_RGB

    for leaf_index in range(preset.count):
        pose = _leaf_pose(leaf_index, elapsed, size, resolved_scale, preset.wind)
        if pose.fade <= 0.01:
            continue
        half_len = _LEAF_HALF_LENGTH_PX * pose.leaf_scale
        half_wid = _LEAF_HALF_WIDTH_PX * pose.leaf_scale
        cos_a = math.cos(pose.angle)
        sin_a = math.sin(pose.angle)

        def _to_world(
            along: float,
            across: float,
            *,
            _origin_x: float = pose.x,
            _origin_y: float = pose.y,
            _cos_angle: float = cos_a,
            _sin_angle: float = sin_a,
            _half_len: float = half_len,
            _half_wid: float = half_wid,
        ) -> tuple[int, int]:
            local_x = along * _half_len
            local_y = across * _half_wid
            return (
                round(_origin_x + local_x * _cos_angle - local_y * _sin_angle),
                round(_origin_y + local_x * _sin_angle + local_y * _cos_angle),
            )

        alpha = round(255.0 * preset.opacity * pose.fade * _LEAF_ALPHA_GAIN)
        alpha = min(216, max(10, alpha))
        leaf_rgb = palette[_leaf_palette_band(pose.shade)]
        pygame.draw.polygon(
            overlay,
            (*leaf_rgb, alpha),
            [_to_world(along, across) for along, across in _LEAF_OUTLINE],
        )
        pygame.draw.line(
            overlay,
            (*vein_rgb, alpha),
            _to_world(0.92, 0.0),
            _to_world(-0.92, 0.0),
            max(1, round(1.4 * pose.leaf_scale)),
        )

    surface.blit(overlay, (0, 0))
