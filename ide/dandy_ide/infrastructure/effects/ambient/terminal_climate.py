from __future__ import annotations

from dataclasses import dataclass
import math
from typing import TYPE_CHECKING

import pygame

if TYPE_CHECKING:
    from collections.abc import Mapping
    from dandy_ide.application.ide_service import IdeService


IGNITION_TEMPERATURE = 0.25
FREEZE_SECONDS = 28.0
COOL_FROM_FIRE_SECONDS = 8.0
THAW_SECONDS = 6.0
WARM_SECONDS = 5.0
BLAZE_GROWTH_SECONDS = 34.0
MAX_STEP_DELTA_SECONDS = 0.5
STATIC_IDLE_TEMPERATURE = -0.85
STATIC_ACTIVE_TEMPERATURE = 0.85
MINIMUM_VISIBLE_TEMPERATURE = 0.005

_CPU_FIELD_CACHE_LIMIT = 4
_CPU_FIELD_CACHE: dict[tuple[object, ...], pygame.Surface] = {}
_CPU_OVERLAY_SCRATCH: tuple[tuple[int, int], pygame.Surface] | None = None
_NOISE_TABLE: tuple[float, ...] = tuple(
    (math.sin(index * 127.1 + 311.7) * 43758.5453123) % 1.0 for index in range(256)
)


def _scratch_overlay(size: tuple[int, int]) -> pygame.Surface:
    global _CPU_OVERLAY_SCRATCH  # noqa: PLW0603
    if _CPU_OVERLAY_SCRATCH is not None and _CPU_OVERLAY_SCRATCH[0] == size:
        surface = _CPU_OVERLAY_SCRATCH[1]
        surface.fill((0, 0, 0, 0))
        return surface
    surface = pygame.Surface(size, pygame.SRCALPHA)
    _CPU_OVERLAY_SCRATCH = (size, surface)
    return surface


@dataclass(frozen=True)
class TerminalClimatePreset:
    ice_intensity: float
    fire_intensity: float
    blaze_height: float
    rate_scale: float


TERMINAL_CLIMATE_PRESETS: dict[str, TerminalClimatePreset] = {
    'subtle': TerminalClimatePreset(
        ice_intensity=0.72, fire_intensity=0.74, blaze_height=0.68, rate_scale=0.85
    ),
    'normal': TerminalClimatePreset(
        ice_intensity=0.96, fire_intensity=1.00, blaze_height=1.00, rate_scale=1.00
    ),
    'intense': TerminalClimatePreset(
        ice_intensity=1.18, fire_intensity=1.18, blaze_height=1.38, rate_scale=1.25
    ),
}


def terminal_climate_preset_for_level(level: str) -> TerminalClimatePreset | None:
    return TERMINAL_CLIMATE_PRESETS.get(level.strip().lower())


def resolve_terminal_climate_activity(ide: IdeService) -> int:
    """Count currently active agents across Planning and Discover workers."""
    discover_workers = max(
        ide.discover.active_worker_count, ide.discover.library.running_chat_count
    )
    return max(0, ide.planning.active_worker_count + discover_workers)


def resolve_terminal_rect(rects: Mapping[str, object] | None) -> pygame.Rect | None:
    """Extract the bottom Terminal rectangle from the current scene layout."""
    if not rects:
        return None
    terminal_section = rects.get('terminal')
    if not isinstance(terminal_section, dict):
        terminal_section = rects.get('agent_console')
    if not isinstance(terminal_section, dict):
        return None
    rect = terminal_section.get('rect')
    if isinstance(rect, pygame.Rect) and rect.width > 0 and rect.height > 0:
        return rect.copy()
    return None


def terminal_climate_bounds(
    console_rect: pygame.Rect | None,
    *,
    temperature: float,
    preset: TerminalClimatePreset,
    scale: float,
    resolution: tuple[int, int],
) -> pygame.Rect | None:
    """Compute tight screen-space bounds covering all visible Agent Climate pixels."""
    if (
        console_rect is None
        or console_rect.width <= 0
        or console_rect.height <= 0
        or abs(temperature) <= MINIMUM_VISIBLE_TEMPERATURE
    ):
        return None
    resolved_scale = max(0.5, float(scale))
    width, height = resolution
    if temperature < 0.0:
        top_pad = math.ceil(26.0 * resolved_scale)
    else:
        heat = min(1.0, float(temperature))
        fire = _smoothstep(0.22, 1.0, heat)
        max_blaze = (18.0 + 136.0 * (fire**1.15)) * resolved_scale * preset.blaze_height
        max_spark_reach = max(36.0 * resolved_scale, max_blaze * 1.65 + 26.0 * resolved_scale)
        top_pad = math.ceil(max_spark_reach + 16.0 * resolved_scale)

    left = max(0, console_rect.left - 2)
    right = min(width, console_rect.right + 2)
    top = max(0, console_rect.top - top_pad)
    bottom = min(height, console_rect.bottom + 2)
    if right <= left or bottom <= top:
        return None
    return pygame.Rect(left, top, right - left, bottom - top)


class TerminalClimateTracker:
    """Tracks the thermal state of the bottom Agent Console from frozen (-1) to roaring fire (+1)."""

    def __init__(self, *, initial_temperature: float = 0.0) -> None:
        self._temperature: float = max(-1.0, min(1.0, float(initial_temperature)))
        self._flame_phase: float = 0.0
        self._last_step_at: float | None = None

    @property
    def temperature(self) -> float:
        return self._temperature

    @property
    def flame_phase(self) -> float:
        return self._flame_phase

    def reset(self) -> None:
        self._temperature = 0.0
        self._flame_phase = 0.0
        self._last_step_at = None

    def set_temperature(self, value: float, *, now: float | None = None) -> float:
        self._temperature = max(-1.0, min(1.0, float(value)))
        if self._temperature <= 0.0:
            self._flame_phase = 0.0
        if now is not None:
            self._last_step_at = now
        return self._temperature

    def step(self, *, active_workers: int, now: float, level: str, animated: bool = True) -> float:
        preset = terminal_climate_preset_for_level(level)
        if preset is None:
            self.reset()
            return 0.0

        if not animated:
            self._temperature = (
                STATIC_ACTIVE_TEMPERATURE if active_workers > 0 else STATIC_IDLE_TEMPERATURE
            )
            if self._temperature <= 0.0:
                self._flame_phase = 0.0
            self._last_step_at = now
            return self._temperature

        if self._last_step_at is None:
            self._last_step_at = now
            return self._temperature

        remaining = max(0.0, min(MAX_STEP_DELTA_SECONDS, now - self._last_step_at))
        self._last_step_at = now
        if remaining <= 0.0:
            return self._temperature

        previous_temperature = self._temperature
        if active_workers > 0:
            worker_boost = 1.0 + 0.25 * min(active_workers - 1, 4)
            rate_scale = preset.rate_scale * worker_boost
            self._temperature = self._advance_heating(self._temperature, remaining, rate_scale)
        else:
            self._temperature = self._advance_cooling(
                self._temperature, remaining, preset.rate_scale
            )

        if self._temperature > 0.0:
            midpoint_heat = max(0.0, 0.5 * (max(0.0, previous_temperature) + self._temperature))
            midpoint_fire = _smoothstep(0.22, 1.0, midpoint_heat)
            self._flame_phase += remaining * (2.6 + 2.2 * midpoint_fire)
        else:
            self._flame_phase = 0.0
        return self._temperature

    @staticmethod
    def _advance_heating(temperature: float, remaining: float, rate_scale: float) -> float:
        current = temperature
        time_left = remaining

        if current < 0.0 and time_left > 0.0:
            thaw_rate = (1.0 / THAW_SECONDS) * rate_scale
            time_to_zero = (0.0 - current) / thaw_rate
            if time_left >= time_to_zero:
                current = 0.0
                time_left -= time_to_zero
            else:
                return min(0.0, current + thaw_rate * time_left)

        if current < IGNITION_TEMPERATURE and time_left > 0.0:
            warm_rate = (IGNITION_TEMPERATURE / WARM_SECONDS) * rate_scale
            time_to_ignition = (IGNITION_TEMPERATURE - current) / warm_rate
            if time_left >= time_to_ignition:
                current = IGNITION_TEMPERATURE
                time_left -= time_to_ignition
            else:
                return min(IGNITION_TEMPERATURE, current + warm_rate * time_left)

        if current < 1.0 and time_left > 0.0:
            blaze_rate = ((1.0 - IGNITION_TEMPERATURE) / BLAZE_GROWTH_SECONDS) * rate_scale
            current = min(1.0, current + blaze_rate * time_left)

        return current

    @staticmethod
    def _advance_cooling(temperature: float, remaining: float, rate_scale: float) -> float:
        current = temperature
        time_left = remaining

        if current > 0.0 and time_left > 0.0:
            cool_rate = (1.0 / COOL_FROM_FIRE_SECONDS) * rate_scale
            time_to_zero = current / cool_rate
            if time_left >= time_to_zero:
                current = 0.0
                time_left -= time_to_zero
            else:
                return max(0.0, current - cool_rate * time_left)

        if current > -1.0 and time_left > 0.0:
            freeze_rate = (1.0 / FREEZE_SECONDS) * rate_scale
            current = max(-1.0, current - freeze_rate * time_left)

        return current


TERMINAL_CLIMATE_FRAGMENT_SHADER_SOURCE = """
#version 330 core
uniform vec2 u_resolution;
uniform float u_time;
uniform float u_scale;
uniform int u_is_light;
uniform vec4 u_console_rect;
uniform float u_temperature;
uniform float u_flame_phase;
uniform float u_ice_intensity;
uniform float u_fire_intensity;
uniform float u_blaze_height;

in vec2 v_pos;
out vec4 f_color;

float hash21(vec2 p) {
    p = fract(p * vec2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}

vec2 hash22(vec2 p) {
    float n = hash21(p);
    float m = hash21(p + vec2(37.17, 19.83));
    return vec2(n, m);
}

float value_noise(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    float a = hash21(i);
    float b = hash21(i + vec2(1.0, 0.0));
    float c = hash21(i + vec2(0.0, 1.0));
    float d = hash21(i + vec2(1.0, 1.0));
    return mix(mix(a, b, u.x), mix(c, d, u.x), u.y);
}

float fbm(vec2 p) {
    float value = 0.0;
    float amp = 0.52;
    for (int i = 0; i < 4; i++) {
        value += amp * value_noise(p);
        p = p * 2.04 + vec2(17.3, 9.1);
        amp *= 0.5;
    }
    return value;
}

vec2 voronoi_crystal(vec2 p) {
    vec2 cell = floor(p);
    vec2 frac = fract(p);
    float closest_sq = 64.0;
    float second_sq = 64.0;
    for (int oy = -1; oy <= 1; oy++) {
        for (int ox = -1; ox <= 1; ox++) {
            vec2 neighbor = vec2(float(ox), float(oy));
            vec2 jitter = 0.14 + 0.72 * hash22(cell + neighbor);
            vec2 diff = neighbor + jitter - frac;
            float dist_sq = dot(diff, diff);
            if (dist_sq < closest_sq) {
                second_sq = closest_sq;
                closest_sq = dist_sq;
            } else if (dist_sq < second_sq) {
                second_sq = dist_sq;
            }
        }
    }
    float closest = sqrt(closest_sq);
    float second = sqrt(second_sq);
    return vec2(closest, second - closest);
}

vec2 icicle_layer(float x_rel, float below_top, float spacing, float max_len, float ice, float seed_offset) {
    if (below_top < -1.0 || below_top > max_len + 2.0) {
        return vec2(0.0);
    }
    float cell_id = floor(x_rel / spacing);
    float local_x = x_rel - (cell_id + 0.5) * spacing;
    float r1 = hash21(vec2(cell_id + seed_offset, 11.7));
    float r2 = hash21(vec2(cell_id + seed_offset, 43.3));
    float r3 = hash21(vec2(cell_id + seed_offset, 79.1));

    if (r1 < 0.24) {
        return vec2(0.0);
    }

    float grow = smoothstep(0.14 + r2 * 0.26, 0.96, ice);
    if (grow <= 0.005) {
        return vec2(0.0);
    }

    float center_offset = (r3 - 0.5) * spacing * 0.42;
    float dx = local_x - center_offset;
    float icicle_len = max_len * (0.36 + 0.64 * r1) * grow;
    if (below_top > icicle_len) {
        return vec2(0.0);
    }

    float norm_y = clamp(below_top / max(icicle_len, 1.0), 0.0, 1.0);
    float half_base = spacing * (0.13 + 0.11 * r2) * (0.65 + 0.35 * grow);
    float wobble = sin(norm_y * 9.0 + r3 * 6.283) * half_base * 0.10 * (1.0 - norm_y);
    float half_w = half_base * pow(max(0.0, 1.0 - norm_y), 0.78) + wobble;

    float edge = 1.0 - smoothstep(half_w - 0.9, half_w + 0.9, abs(dx));
    float tip_fade = 1.0 - smoothstep(0.88, 1.0, norm_y);
    float body = edge * (0.45 + 0.55 * tip_fade);

    float spec_offset = (dx + half_w * 0.32) / max(half_w * 0.34, 0.8);
    float spec_x = exp(-(spec_offset * spec_offset));
    float glint = 0.65 + 0.35 * sin(u_time * 1.9 + cell_id * 2.7 + seed_offset);
    float spec = edge * spec_x * glint * (1.0 - 0.45 * norm_y);
    return vec2(body, spec);
}

vec4 shade_ice(float ice, float scale) {
    float left = u_console_rect.x;
    float top = u_console_rect.y;
    float width = max(1.0, u_console_rect.z);
    float height = max(1.0, u_console_rect.w);

    float x_rel = v_pos.x - left;
    float below_top = v_pos.y - top;
    float above = -below_top;

    if (above > 24.0 * scale || below_top > height + 1.0 || x_rel < -1.0 || x_rel > width + 1.0) {
        return vec4(0.0);
    }

    float fine_frost = fbm(vec2(x_rel, below_top) / (16.0 * scale) + vec2(3.1, 7.4));

    float density = 0.0;
    float spec_weight = 0.0;

    if (below_top >= 0.0) {
        vec2 crystal_uv = vec2(x_rel, below_top) / (26.0 * scale);
        vec2 crystal = voronoi_crystal(crystal_uv);
        float crack = 1.0 - smoothstep(0.02, 0.14, crystal.y);
        float facet = smoothstep(0.18, 0.72, crystal.x);
        float micro_frost = value_noise(vec2(x_rel, below_top) / (5.5 * scale));

        float d_top = below_top;
        float d_bottom = max(0.0, height - below_top);
        float d_left = max(0.0, x_rel);
        float d_right = max(0.0, width - x_rel);
        float d_side = min(d_left, d_right);
        float d_vert = min(d_top, d_bottom);

        float side_reach = max(48.0 * scale, width * 0.24) * ice;
        float vert_reach = max(16.0 * scale, height * 0.56) * ice;

        float side_creep = 1.0 - smoothstep(0.0, max(1.0, side_reach), d_side - (fine_frost - 0.45) * 44.0 * scale * ice);
        float vert_creep = 1.0 - smoothstep(0.0, max(1.0, vert_reach), d_vert - (fine_frost - 0.46) * 20.0 * scale * ice);
        float corner_creep = exp(-(d_side / max(1.0, 95.0 * scale) + d_vert / max(1.0, 42.0 * scale))) * smoothstep(0.05, 0.75, ice);
        float top_crust = exp(-d_top / max(1.0, (4.5 + 5.5 * ice) * scale)) * (0.46 + 0.36 * fine_frost);

        float edge_frost = max(max(side_creep, vert_creep), corner_creep);
        float center_sheet = smoothstep(0.45, 1.0, ice) * (0.16 + 0.14 * fine_frost + 0.12 * crack);
        float glaze = clamp(edge_frost * (0.44 + 0.30 * fine_frost) + center_sheet + top_crust * 0.36, 0.0, 0.86);

        float shimmer = 0.55 + 0.45 * sin(u_time * 1.4 + crystal.x * 11.0 + x_rel * (0.025 / scale));
        float crystal_veins = crack * smoothstep(0.15, 0.85, ice) * (0.26 + 0.48 * edge_frost);
        density = glaze * (0.72 + 0.28 * facet) + crystal_veins * 0.48;
        spec_weight = crystal_veins * (0.65 + 0.35 * shimmer) + top_crust * 0.52 + micro_frost * edge_frost * 0.22;

        float max_icicle_len = min(height * 0.72, (22.0 + 22.0 * smoothstep(32.0 * scale, 160.0 * scale, height)) * scale);
        if (ice > 0.14 && below_top <= max_icicle_len * 1.12 + 2.0) {
            vec2 ic1 = icicle_layer(x_rel, below_top, 20.0 * scale, max_icicle_len * 0.72, ice, 0.0);
            vec2 ic2 = icicle_layer(x_rel + 9.0 * scale, below_top, 34.0 * scale, max_icicle_len, ice, 19.3);
            vec2 ic3 = icicle_layer(x_rel + 17.0 * scale, below_top, 52.0 * scale, max_icicle_len * 1.12, ice, 53.7);
            float icicle_body = max(ic1.x, max(ic2.x, ic3.x));
            float icicle_spec = max(ic1.y, max(ic2.y, ic3.y));

            density = max(density, icicle_body * 0.72);
            spec_weight = max(spec_weight, icicle_spec * 0.92);
        }
    } else {
        float spike_noise = value_noise(vec2(x_rel / (7.5 * scale), 3.7)) * 0.65
            + value_noise(vec2(x_rel / (2.8 * scale), 11.2)) * 0.35;
        float lip_height = (2.5 + 8.5 * ice) * scale * (0.35 + 0.95 * spike_noise);
        float frost_lip = (1.0 - smoothstep(lip_height - 1.4 * scale, lip_height + 0.8 * scale, above)) * smoothstep(0.06, 0.65, ice);
        float mist = exp(-above / max(1.0, (6.0 + 12.0 * ice) * scale)) * (0.22 + 0.20 * fine_frost) * smoothstep(0.25, 1.0, ice);
        density = clamp(frost_lip * 0.78 + mist * 0.55, 0.0, 0.90);
        spec_weight = frost_lip * (0.68 + 0.32 * spike_noise);
    }

    float rim_line = exp(-abs(below_top) / max(1.0, 2.0 * scale)) * smoothstep(0.02, 0.55, ice);
    density = clamp((density + rim_line * 0.58) * u_ice_intensity, 0.0, 0.96);
    spec_weight = clamp((spec_weight + rim_line * 0.72) * u_ice_intensity, 0.0, 1.0);

    if (density <= 0.008) {
        return vec4(0.0);
    }

    vec3 deep_ice = u_is_light != 0 ? vec3(0.14, 0.44, 0.76) : vec3(0.24, 0.60, 0.88);
    vec3 mid_ice = u_is_light != 0 ? vec3(0.38, 0.72, 0.94) : vec3(0.62, 0.87, 0.99);
    vec3 frost_white = u_is_light != 0 ? vec3(0.84, 0.95, 1.00) : vec3(0.94, 0.99, 1.00);

    vec3 color = mix(deep_ice, mid_ice, clamp(density * 0.85 + fine_frost * 0.25, 0.0, 1.0));
    color = mix(color, frost_white, smoothstep(0.25, 0.92, spec_weight));

    float alpha = clamp(density * (u_is_light != 0 ? 0.66 : 0.72), 0.0, 0.82);
    return vec4(color, alpha);
}

vec4 shade_fire(float heat, float scale) {
    float left = u_console_rect.x;
    float top = u_console_rect.y;
    float width = max(1.0, u_console_rect.z);
    float height = max(1.0, u_console_rect.w);

    float x_rel = v_pos.x - left;
    float below_top = v_pos.y - top;
    float above = -below_top;

    float fire = smoothstep(0.22, 1.0, heat);
    float max_blaze = (18.0 + 136.0 * pow(fire, 1.15)) * scale * u_blaze_height;
    float max_spark_reach = max(36.0 * scale, max_blaze * 1.65 + 26.0 * scale);

    if (above > max_spark_reach + 14.0 * scale || below_top > height + 1.0 || x_rel < -1.0 || x_rel > width + 1.0) {
        return vec4(0.0);
    }

    float density = 0.0;
    float core_boost = 0.0;
    float spark_glow = 0.0;

    float border_pulse = 0.80 + 0.20 * sin(x_rel * (0.045 / scale) - u_time * 5.2 + value_noise(vec2(x_rel / (24.0 * scale), u_time * 2.1)) * 3.0);
    float rim_glow = exp(-abs(below_top) / max(1.0, (2.2 + 3.2 * heat) * scale)) * smoothstep(0.02, 0.35, heat) * border_pulse;

    if (below_top >= 0.0) {
        float under_reach = (10.0 + 22.0 * heat) * scale;
        float underglow = exp(-below_top / max(1.0, under_reach)) * (0.24 + 0.24 * fire) * border_pulse;
        float d_side = min(max(0.0, x_rel), max(0.0, width - x_rel));
        float corner_warmth = exp(-(d_side / max(1.0, 110.0 * scale) + below_top / max(1.0, 38.0 * scale))) * 0.26 * heat;
        density = clamp(rim_glow * 0.78 + underglow + corner_warmth, 0.0, 0.82);
        core_boost = rim_glow * (0.55 + 0.45 * fire);
    } else {
        float preheat_reach = (14.0 + 30.0 * heat) * scale;
        float shimmer_n = value_noise(vec2(x_rel / (22.0 * scale), above / (16.0 * scale) - u_time * 2.4));
        float heat_haze = exp(-above / max(1.0, preheat_reach)) * smoothstep(0.02, 0.38, heat) * (0.22 + 0.16 * shimmer_n);
        density = max(density, heat_haze + rim_glow * 0.85);
        core_boost = max(core_boost, rim_glow * (0.50 + 0.45 * fire));

        if (fire > 0.002 && above <= max_blaze * 1.38 + 12.0 * scale) {
            float wave = 0.64
                + 0.22 * sin(x_rel * (0.013 / scale) + u_time * 1.35)
                + 0.15 * sin(x_rel * (0.029 / scale) - u_time * 2.15)
                + 0.13 * value_noise(vec2(x_rel / (68.0 * scale), u_time * 0.75));
            float local_reach = max(10.0 * scale, max_blaze * clamp(wave, 0.36, 1.24));
            float rise_ratio = above / local_reach;

            float sway = sin(above * (0.065 / scale) - u_flame_phase * 1.45 + x_rel * (0.022 / scale)) * (5.5 + 8.5 * fire) * scale * clamp(rise_ratio, 0.0, 1.0);
            vec2 flame_uv = vec2((x_rel + sway) / (26.0 * scale), above / (42.0 * scale) - u_flame_phase);
            float n1 = fbm(flame_uv);
            float n2 = fbm(flame_uv * vec2(1.95, 1.35) + vec2(4.7, -u_flame_phase * 0.62));
            float flame_noise = mix(n1, n2, 0.46);

            float tongue = pow(clamp(flame_noise, 0.0, 1.0), 0.88);
            float body = smoothstep(0.96, 0.10, rise_ratio + (0.62 - tongue) * 0.92);
            body *= smoothstep(1.22, 0.25, rise_ratio);

            float inner_ratio = above / max(8.0 * scale, local_reach * 0.44);
            float inner_core = smoothstep(0.84, 0.08, inner_ratio + (0.58 - tongue) * 0.82);

            float flame_density = clamp(body * (0.74 + 0.34 * tongue), 0.0, 1.0) * smoothstep(0.0, 0.18, fire);
            density = max(density, flame_density * 0.88 + rim_glow * 0.58);
            core_boost = max(core_boost, inner_core * 0.68 * fire + rim_glow * 0.65);
        }

        if (fire > 0.08) {
            float spark_cell_w = 30.0 * scale;
            float spark_ceiling = 220.0 * scale * u_blaze_height;
            float base_col = floor(x_rel / spark_cell_w);
            for (int offset = -1; offset <= 1; offset++) {
                float col = base_col + float(offset);
                for (int lane = 0; lane < 2; lane++) {
                    float seed = hash21(vec2(col + float(lane) * 31.7, 17.3 + float(lane) * 9.1));
                    float speed = 0.24 + 0.30 * hash21(vec2(col, 51.2 + float(lane) * 13.7));
                    float life = fract(u_time * speed + seed);
                    float spark_y = life * spark_ceiling * (0.55 + 0.45 * seed);
                    float radius = (1.35 + 1.25 * (1.0 - life)) * scale;
                    float dy_spark = above - spark_y;
                    if (abs(dy_spark) > 3.2 * radius) {
                        continue;
                    }
                    float height_fade = smoothstep(max_spark_reach * 1.12, max_spark_reach * 0.45, spark_y);
                    if (height_fade <= 0.005) {
                        continue;
                    }
                    float drift = sin(life * 8.5 + seed * 12.0) * (10.0 * scale) * life;
                    float spark_x = (col + 0.18 + 0.64 * seed) * spark_cell_w + drift;
                    float dx_spark = x_rel - spark_x;
                    if (abs(dx_spark) > 3.2 * radius) {
                        continue;
                    }
                    float inv_r = 1.0 / max(0.7, radius);
                    float d2_norm = (dx_spark * dx_spark + dy_spark * dy_spark) * (inv_r * inv_r);
                    float twinkle = 0.65 + 0.35 * sin(u_time * 16.0 + seed * 31.0);
                    float fade = smoothstep(0.0, 0.10, life) * smoothstep(1.0, 0.28, life) * height_fade * smoothstep(0.08, 0.45, fire);
                    float s_core = exp(-d2_norm) * fade * twinkle;
                    spark_glow = max(spark_glow, s_core);
                }
            }
        }
    }

    density = clamp((density + spark_glow * 0.95) * u_fire_intensity, 0.0, 1.0);
    if (density <= 0.008) {
        return vec4(0.0);
    }

    float temp_ramp = clamp(density * 0.72 + core_boost * 0.55 + spark_glow * 0.65, 0.0, 1.0);
    vec3 c_ember = vec3(0.68, 0.07, 0.01);
    vec3 c_orange = vec3(1.00, 0.36, 0.03);
    vec3 c_gold = vec3(1.00, 0.78, 0.14);
    vec3 c_core = vec3(1.00, 0.96, 0.78);

    vec3 color = mix(c_ember, c_orange, smoothstep(0.0, 0.36, temp_ramp));
    color = mix(color, c_gold, smoothstep(0.32, 0.72, temp_ramp));
    color = mix(color, c_core, smoothstep(0.68, 0.98, temp_ramp));

    float alpha = clamp(pow(density, 0.84) * 0.84, 0.0, 0.88);
    if (u_is_light != 0) {
        color = mix(color, vec3(0.88, 0.18, 0.02), 0.24 * (1.0 - temp_ramp));
        alpha = clamp(pow(density, 0.86) * 0.80, 0.0, 0.84);
    }
    return vec4(color, alpha);
}

void main() {
    float scale = max(0.5, u_scale);
    if (abs(u_temperature) <= 0.005 || u_console_rect.z <= 0.5 || u_console_rect.w <= 0.5) {
        discard;
    }

    vec4 result = (u_temperature < 0.0)
        ? shade_ice(clamp(-u_temperature, 0.0, 1.0), scale)
        : shade_fire(clamp(u_temperature, 0.0, 1.0), scale);

    if (result.a <= 0.005) {
        discard;
    }
    f_color = result;
}
"""


def _smoothstep(edge0: float, edge1: float, value: float) -> float:
    if edge1 == edge0:
        return 1.0 if value >= edge1 else 0.0
    factor = max(0.0, min(1.0, (value - edge0) / (edge1 - edge0)))
    return factor * factor * (3.0 - 2.0 * factor)


def _hash21(x_coord: float, y_coord: float) -> float:
    px = (x_coord * 123.34) % 1.0
    py = (y_coord * 456.21) % 1.0
    dot_value = px * (px + 45.32) + py * (py + 45.32)
    px += dot_value
    py += dot_value
    return (px * py) % 1.0


def _value_noise_cpu(x_coord: float, y_coord: float) -> float:
    ix = math.floor(x_coord)
    iy = math.floor(y_coord)
    fx = x_coord - ix
    fy = y_coord - iy
    ux = fx * fx * (3.0 - 2.0 * fx)
    uy = fy * fy * (3.0 - 2.0 * fy)
    ix0 = ix & 255
    ix1 = (ix + 1) & 255
    iy0 = (iy * 57) & 255
    iy1 = ((iy + 1) * 57) & 255
    table = _NOISE_TABLE
    top_left = table[(ix0 + iy0) & 255]
    top_right = table[(ix1 + iy0) & 255]
    bottom_left = table[(ix0 + iy1) & 255]
    bottom_right = table[(ix1 + iy1) & 255]
    return (top_left + (top_right - top_left) * ux) * (1.0 - uy) + (
        bottom_left + (bottom_right - bottom_left) * ux
    ) * uy


def _fbm_cpu(x_coord: float, y_coord: float) -> float:
    first = _value_noise_cpu(x_coord, y_coord)
    second = _value_noise_cpu(x_coord * 2.04 + 17.3, y_coord * 2.04 + 9.1)
    return 0.64 * first + 0.36 * second


def _build_ice_glaze_surface(
    console_rect: pygame.Rect,
    *,
    ice: float,
    preset: TerminalClimatePreset,
    scale: float,
    light_mode: bool,
    time_bucket: int,
) -> pygame.Surface:
    frost_pad = max(6, round(18.0 * scale))
    total_height = console_rect.height + frost_pad
    cache_key = (
        'ice',
        console_rect.width,
        console_rect.height,
        round(ice, 2),
        round(preset.ice_intensity, 2),
        round(scale, 2),
        light_mode,
        time_bucket,
    )
    cached = _CPU_FIELD_CACHE.get(cache_key)
    if cached is not None:
        return cached

    grid_w = max(48, min(120, console_rect.width // 12))
    grid_h = max(14, min(36, total_height // 5))
    pixels = bytearray(grid_w * grid_h * 4)

    step_x = console_rect.width / float(grid_w)
    step_y = total_height / float(grid_h)
    width = float(console_rect.width)
    height = float(console_rect.height)
    side_reach = max(1.0, max(48.0 * scale, width * 0.24) * ice)
    vert_reach = max(1.0, max(16.0 * scale, height * 0.56) * ice)
    inv_frost = 1.0 / (16.0 * scale)
    deep_r, deep_g, deep_b = (0.14, 0.44, 0.76) if light_mode else (0.24, 0.60, 0.88)
    mid_r, mid_g, mid_b = (0.38, 0.72, 0.94) if light_mode else (0.62, 0.87, 0.99)
    white_r, white_g, white_b = (0.84, 0.95, 1.00) if light_mode else (0.94, 0.99, 1.00)
    alpha_scale = 0.64 if light_mode else 0.70
    ice_intensity = preset.ice_intensity
    math_exp = math.exp
    corner_factor = _smoothstep(0.05, 0.75, ice)
    center_factor = _smoothstep(0.45, 1.0, ice)
    lip_factor = _smoothstep(0.06, 0.65, ice)
    mist_factor = _smoothstep(0.25, 1.0, ice)
    rim_factor = _smoothstep(0.02, 0.55, ice)
    inv_side_95 = 1.0 / max(1.0, 95.0 * scale)
    inv_vert_42 = 1.0 / max(1.0, 42.0 * scale)
    inv_top_crust = 1.0 / max(1.0, (4.5 + 5.5 * ice) * scale)
    inv_mist = 1.0 / max(1.0, (6.0 + 12.0 * ice) * scale)
    inv_rim_2 = 1.0 / max(1.0, 2.0 * scale)
    inv_spike_75 = 1.0 / (7.5 * scale)
    fbm_cpu = _fbm_cpu
    noise_cpu = _value_noise_cpu
    smoothstep = _smoothstep

    byte_offset = 0
    for grid_y in range(grid_h):
        local_y = (grid_y + 0.5) * step_y
        below_top = local_y - frost_pad
        above = -below_top
        rim_line = math_exp(-abs(below_top) * inv_rim_2) * rim_factor
        frost_y = below_top * inv_frost + 7.4
        top_crust_exp = math_exp(-below_top * inv_top_crust) if below_top >= 0.0 else 0.0
        mist_exp = math_exp(-above * inv_mist) * mist_factor if below_top < 0.0 else 0.0
        for grid_x in range(grid_w):
            x_rel = (grid_x + 0.5) * step_x
            fine_frost = fbm_cpu(x_rel * inv_frost + 3.1, frost_y)
            if below_top >= 0.0:
                side_distance = x_rel if x_rel < width - x_rel else max(0.0, width - x_rel)
                vertical_distance = (
                    below_top if below_top < height - below_top else max(0.0, height - below_top)
                )
                side_creep = 1.0 - smoothstep(
                    0.0, side_reach, side_distance - (fine_frost - 0.45) * 44.0 * scale * ice
                )
                vert_creep = 1.0 - smoothstep(
                    0.0, vert_reach, vertical_distance - (fine_frost - 0.46) * 20.0 * scale * ice
                )
                corner_creep = (
                    math_exp(-(side_distance * inv_side_95 + vertical_distance * inv_vert_42))
                    * corner_factor
                )
                top_crust = top_crust_exp * (0.46 + 0.36 * fine_frost)
                edge_frost = max(side_creep, vert_creep, corner_creep)
                center_sheet = center_factor * (0.16 + 0.15 * fine_frost)
                density = min(
                    0.86, edge_frost * (0.44 + 0.30 * fine_frost) + center_sheet + top_crust * 0.36
                )
                spec_weight = top_crust * 0.52 + edge_frost * fine_frost * 0.35
            else:
                spike_noise = noise_cpu(x_rel * inv_spike_75, 3.7)
                lip_height = (2.5 + 8.5 * ice) * scale * (0.35 + 0.95 * spike_noise)
                frost_lip = (
                    1.0 - smoothstep(lip_height - 1.4 * scale, lip_height + 0.8 * scale, above)
                ) * lip_factor
                mist = mist_exp * (0.22 + 0.20 * fine_frost)
                density = min(0.90, frost_lip * 0.78 + mist * 0.55)
                spec_weight = frost_lip * (0.68 + 0.32 * spike_noise)

            density = min(0.96, (density + rim_line * 0.58) * ice_intensity)
            if density > 0.015:
                spec_weight = min(1.0, (spec_weight + rim_line * 0.72) * ice_intensity)
                mid_factor = min(1.0, density * 0.85 + fine_frost * 0.25)
                spec_factor = smoothstep(0.25, 0.92, spec_weight)

                red = deep_r + (mid_r - deep_r) * mid_factor
                green = deep_g + (mid_g - deep_g) * mid_factor
                blue = deep_b + (mid_b - deep_b) * mid_factor
                red += (white_r - red) * spec_factor
                green += (white_g - green) * spec_factor
                blue += (white_b - blue) * spec_factor
                alpha = min(0.86, density * alpha_scale)
                pixels[byte_offset] = round(red * 255.0)
                pixels[byte_offset + 1] = round(green * 255.0)
                pixels[byte_offset + 2] = round(blue * 255.0)
                pixels[byte_offset + 3] = round(alpha * 255.0)
            byte_offset += 4

    low_res = pygame.image.frombytes(bytes(pixels), (grid_w, grid_h), 'RGBA')
    scaled = pygame.transform.smoothscale(low_res, (console_rect.width, total_height))
    if len(_CPU_FIELD_CACHE) >= _CPU_FIELD_CACHE_LIMIT:
        _CPU_FIELD_CACHE.clear()
    _CPU_FIELD_CACHE[cache_key] = scaled
    return scaled


def _draw_ice_crystals_and_icicles_cpu(
    surface: pygame.Surface,
    console_rect: pygame.Rect,
    *,
    ice: float,
    preset: TerminalClimatePreset,
    time_seconds: float,
    scale: float,
    light_mode: bool,
) -> None:
    frost_pad = max(6, round(18.0 * scale))
    overlay_top = max(0, console_rect.top - frost_pad)
    overlay_height = console_rect.bottom - overlay_top
    if overlay_height <= 0 or console_rect.width <= 0:
        return

    overlay = _scratch_overlay((console_rect.width, overlay_height))
    local_top = console_rect.top - overlay_top
    deep_rgb = (38, 118, 200) if light_mode else (72, 162, 232)
    mid_rgb = (108, 188, 242) if light_mode else (164, 224, 252)
    white_rgb = (224, 246, 255) if light_mode else (244, 252, 255)

    if ice > 0.14:
        crack_strength = _smoothstep(0.14, 0.95, ice) * min(1.2, preset.ice_intensity)
        crack_alpha = min(220, round(135 * crack_strength))
        branch_alpha = min(210, round(110 * crack_strength))
        step = max(44, round(68.0 * scale))
        columns = max(2, console_rect.width // step)
        for column_index in range(columns + 1):
            anchor_x = min(console_rect.width - 2, round(column_index * step + 10.0 * scale))
            seed = _hash21(float(column_index), 3.17)
            near_corner = (
                anchor_x < console_rect.width * 0.16 or anchor_x > console_rect.width * 0.84
            )
            max_reach = (
                min(console_rect.height * 0.82, (28.0 + 34.0 * seed) * scale)
                if near_corner
                else min(console_rect.height * 0.52, (12.0 + 22.0 * seed) * scale)
            )
            reach = max_reach * crack_strength
            if reach < 4.0:
                continue
            angle = math.pi * (0.28 + 0.44 * _hash21(float(column_index), 9.41))
            if anchor_x > console_rect.width * 0.5:
                angle = math.pi - angle
            tip_x = anchor_x + math.cos(angle) * reach
            tip_y = local_top + math.sin(angle) * reach
            pygame.draw.line(
                overlay,
                (*mid_rgb, crack_alpha),
                (anchor_x, local_top),
                (round(tip_x), round(tip_y)),
                max(1, round(1.3 * scale)),
            )
            mid_x = anchor_x + (tip_x - anchor_x) * 0.52
            mid_y = local_top + (tip_y - local_top) * 0.52
            for side_sign in (-1.0, 1.0):
                sub_angle = angle + side_sign * 0.58
                sub_len = reach * 0.44
                sub_x = mid_x + math.cos(sub_angle) * sub_len
                sub_y = mid_y + math.sin(sub_angle) * sub_len
                pygame.draw.line(
                    overlay,
                    (*white_rgb, branch_alpha),
                    (round(mid_x), round(mid_y)),
                    (round(sub_x), round(sub_y)),
                    1,
                )

    max_icicle_len = min(
        console_rect.height * 0.72,
        (22.0 + 22.0 * _smoothstep(32.0 * scale, 160.0 * scale, float(console_rect.height)))
        * scale,
    )
    for spacing_base, length_factor, seed_offset in (
        (20.0, 0.72, 0.0),
        (34.0, 1.00, 19.3),
        (52.0, 1.12, 53.7),
    ):
        spacing = max(12.0, spacing_base * scale)
        cell_count = int(console_rect.width / spacing) + 1
        for cell_index in range(cell_count):
            length_rand = _hash21(cell_index + seed_offset, 11.7)
            if length_rand < 0.24:
                continue
            width_rand = _hash21(cell_index + seed_offset, 43.3)
            offset_rand = _hash21(cell_index + seed_offset, 79.1)
            grow = _smoothstep(0.14 + width_rand * 0.26, 0.96, ice)
            if grow <= 0.02:
                continue
            center_x = (cell_index + 0.5) * spacing + (offset_rand - 0.5) * spacing * 0.42
            if center_x < 2.0 or center_x > console_rect.width - 2.0:
                continue
            icicle_len = max_icicle_len * length_factor * (0.36 + 0.64 * length_rand) * grow
            half_base = max(1.8, spacing * (0.13 + 0.11 * width_rand) * (0.65 + 0.35 * grow))
            tip_y = local_top + icicle_len
            polygon = [
                (round(center_x - half_base), local_top),
                (round(center_x + half_base), local_top),
                (round(center_x + half_base * 0.24), round(local_top + icicle_len * 0.62)),
                (round(center_x), round(tip_y)),
                (round(center_x - half_base * 0.28), round(local_top + icicle_len * 0.58)),
            ]
            body_alpha = min(
                180, round((102 + 38 * length_rand) * grow * min(1.2, preset.ice_intensity))
            )
            pygame.draw.polygon(overlay, (*deep_rgb, body_alpha), polygon)

            glint = 0.65 + 0.35 * math.sin(time_seconds * 1.9 + cell_index * 2.7 + seed_offset)
            highlight_polygon = [
                (round(center_x - half_base * 0.72), local_top),
                (round(center_x + half_base * 0.05), local_top),
                (round(center_x), round(tip_y)),
                (round(center_x - half_base * 0.34), round(local_top + icicle_len * 0.55)),
            ]
            spec_alpha = min(200, round(120 * glint * grow * min(1.2, preset.ice_intensity)))
            pygame.draw.polygon(overlay, (*mid_rgb, spec_alpha), highlight_polygon)
            pygame.draw.line(
                overlay,
                (*white_rgb, min(230, round(185 * glint * grow))),
                (round(center_x - half_base * 0.45), local_top),
                (round(center_x), round(tip_y)),
                1,
            )

    rim_alpha = min(235, round(190 * _smoothstep(0.02, 0.65, ice) * min(1.2, preset.ice_intensity)))
    pygame.draw.line(
        overlay,
        (*white_rgb, rim_alpha),
        (0, local_top),
        (console_rect.width, local_top),
        max(1, round(1.8 * scale)),
    )

    surface.blit(overlay, (console_rect.left, overlay_top))


def _build_fire_field_surface(
    console_rect: pygame.Rect,
    *,
    heat: float,
    fire: float,
    max_blaze: float,
    field_above: int,
    preset: TerminalClimatePreset,
    scale: float,
    light_mode: bool,
    time_seconds: float,
    flame_phase: float,
    time_bucket: int,
) -> pygame.Surface:
    total_height = console_rect.height + field_above
    cache_key = (
        'fire',
        console_rect.width,
        console_rect.height,
        field_above,
        round(heat, 3),
        round(preset.fire_intensity, 2),
        round(preset.blaze_height, 2),
        round(scale, 2),
        light_mode,
        time_bucket,
    )
    cached = _CPU_FIELD_CACHE.get(cache_key)
    if cached is not None:
        return cached

    grid_w = max(48, min(96, console_rect.width // 15))
    grid_h = max(16, min(34, total_height // 6))
    pixels = bytearray(grid_w * grid_h * 4)

    step_x = console_rect.width / float(grid_w)
    step_y = total_height / float(grid_h)
    width = float(console_rect.width)
    inv_under_reach = 1.0 / max(1.0, (10.0 + 22.0 * heat) * scale)
    inv_preheat_reach = 1.0 / max(1.0, (14.0 + 30.0 * heat) * scale)
    inv_rim_span = 1.0 / max(1.0, (2.2 + 3.2 * heat) * scale)
    heat_rim_factor = _smoothstep(0.02, 0.35, heat)
    heat_haze_factor = _smoothstep(0.02, 0.38, heat)
    fire_onset = _smoothstep(0.0, 0.18, fire)
    sway_amp = (5.5 + 8.5 * fire) * scale
    inv_x_26 = 1.0 / (26.0 * scale)
    inv_y_42 = 1.0 / (42.0 * scale)
    inv_x_22 = 1.0 / (22.0 * scale)
    inv_y_16 = 1.0 / (16.0 * scale)
    inv_side_110 = 1.0 / max(1.0, 110.0 * scale)
    inv_below_38 = 1.0 / max(1.0, 38.0 * scale)
    sway_y_freq = 0.065 / scale
    sway_x_freq = 0.022 / scale
    sway_phase = flame_phase * 1.45
    fire_intensity = preset.fire_intensity
    min_inner_reach = 8.0 * scale
    under_weight = 0.24 + 0.24 * fire
    core_rim_below = 0.55 + 0.45 * fire
    core_rim_above = 0.50 + 0.45 * fire
    math_exp = math.exp
    math_sin = math.sin
    fbm_cpu = _fbm_cpu
    noise_cpu = _value_noise_cpu
    smoothstep = _smoothstep

    x_positions: list[float] = []
    local_reaches: list[float] = []
    border_pulses: list[float] = []
    for grid_x in range(grid_w):
        x_rel = (grid_x + 0.5) * step_x
        x_positions.append(x_rel)
        wave = (
            0.64
            + 0.22 * math_sin(x_rel * (0.013 / scale) + time_seconds * 1.35)
            + 0.15 * math_sin(x_rel * (0.029 / scale) - time_seconds * 2.15)
            + 0.13 * noise_cpu(x_rel / (68.0 * scale), time_seconds * 0.75)
        )
        local_reaches.append(max(10.0 * scale, max_blaze * max(0.36, min(1.24, wave))))
        pulse_noise = noise_cpu(x_rel / (24.0 * scale), time_seconds * 2.1)
        border_pulses.append(
            0.80 + 0.20 * math_sin(x_rel * (0.045 / scale) - time_seconds * 5.2 + pulse_noise * 3.0)
        )

    byte_offset = 0
    for grid_y in range(grid_h):
        local_y = (grid_y + 0.5) * step_y
        below_top = local_y - field_above
        above = -below_top
        rim_exp = math_exp(-abs(below_top) * inv_rim_span) * heat_rim_factor
        if below_top >= 0.0:
            under_exp = math_exp(-below_top * inv_under_reach) * under_weight
            below_38 = below_top * inv_below_38
            haze_exp = 0.0
            shimmer_y = 0.0
            sway_y_term = 0.0
            flame_y_term = 0.0
        else:
            under_exp = 0.0
            below_38 = 0.0
            haze_exp = math_exp(-above * inv_preheat_reach) * heat_haze_factor
            shimmer_y = above * inv_y_16 - time_seconds * 2.4
            sway_y_term = above * sway_y_freq - sway_phase
            flame_y_term = above * inv_y_42 - flame_phase

        for grid_x in range(grid_w):
            x_rel = x_positions[grid_x]
            border_pulse = border_pulses[grid_x]
            rim_glow = rim_exp * border_pulse

            if below_top >= 0.0:
                underglow = under_exp * border_pulse
                side_distance = x_rel if x_rel < width - x_rel else max(0.0, width - x_rel)
                corner_warmth = math_exp(-(side_distance * inv_side_110 + below_38)) * 0.26 * heat
                density = min(0.82, rim_glow * 0.78 + underglow + corner_warmth)
                core_boost = rim_glow * core_rim_below
            else:
                shimmer_n = noise_cpu(x_rel * inv_x_22, shimmer_y) if haze_exp > 0.004 else 0.0
                density = haze_exp * (0.22 + 0.16 * shimmer_n) + rim_glow * 0.85
                core_boost = rim_glow * core_rim_above

                if fire > 0.002:
                    local_reach = local_reaches[grid_x]
                    if above <= local_reach * 1.25:
                        rise_ratio = above / local_reach
                        sway = (
                            math_sin(sway_y_term + x_rel * sway_x_freq)
                            * sway_amp
                            * (min(rise_ratio, 1.0))
                        )
                        flame_noise = fbm_cpu((x_rel + sway) * inv_x_26, flame_y_term)
                        tongue = (
                            0.0
                            if flame_noise <= 0.0
                            else (1.0 if flame_noise >= 1.0 else flame_noise**0.88)
                        )
                        body = smoothstep(0.96, 0.10, rise_ratio + (0.62 - tongue) * 0.92)
                        body *= smoothstep(1.22, 0.25, rise_ratio)
                        inner_reach = local_reach * 0.44
                        inner_reach = max(inner_reach, min_inner_reach)
                        inner_ratio = above / inner_reach
                        inner_core = smoothstep(0.84, 0.08, inner_ratio + (0.58 - tongue) * 0.82)
                        flame_density = min(1.0, body * (0.74 + 0.34 * tongue)) * fire_onset
                        cand_density = flame_density * 0.88 + rim_glow * 0.58
                        density = max(density, cand_density)
                        cand_core = inner_core * 0.68 * fire + rim_glow * 0.65
                        core_boost = max(core_boost, cand_core)

            density = min(1.0, density * fire_intensity)
            if density > 0.015:
                temp_ramp = min(1.0, density * 0.72 + core_boost * 0.55)
                orange_mix = smoothstep(0.0, 0.36, temp_ramp)
                red = 0.68 + 0.32 * orange_mix
                green = 0.07 + 0.29 * orange_mix
                blue = 0.01 + 0.02 * orange_mix

                gold_mix = smoothstep(0.32, 0.72, temp_ramp)
                green += (0.78 - green) * gold_mix
                blue += (0.14 - blue) * gold_mix

                core_mix = smoothstep(0.68, 0.98, temp_ramp)
                green += (0.96 - green) * core_mix
                blue += (0.78 - blue) * core_mix

                if light_mode:
                    tint = 0.24 * (1.0 - temp_ramp)
                    red += (0.88 - red) * tint
                    green += (0.18 - green) * tint
                    blue += (0.02 - blue) * tint
                    alpha = min(0.84, (density**0.86) * 0.80)
                else:
                    alpha = min(0.88, (density**0.84) * 0.84)

                pixels[byte_offset] = round(red * 255.0)
                pixels[byte_offset + 1] = round(green * 255.0)
                pixels[byte_offset + 2] = round(blue * 255.0)
                pixels[byte_offset + 3] = round(alpha * 255.0)
            byte_offset += 4

    low_res = pygame.image.frombytes(bytes(pixels), (grid_w, grid_h), 'RGBA')
    scaled = pygame.transform.smoothscale(low_res, (console_rect.width, total_height))
    if len(_CPU_FIELD_CACHE) >= _CPU_FIELD_CACHE_LIMIT:
        _CPU_FIELD_CACHE.clear()
    _CPU_FIELD_CACHE[cache_key] = scaled
    return scaled


def _draw_fire_sparks_cpu(
    surface: pygame.Surface,
    console_rect: pygame.Rect,
    *,
    heat: float,
    fire: float,
    max_spark_reach: float,
    preset: TerminalClimatePreset,
    time_seconds: float,
    scale: float,
    light_mode: bool,
) -> None:
    overlay_top = max(0, console_rect.top - round(max_spark_reach + 14.0 * scale))
    overlay_height = console_rect.bottom - overlay_top
    if overlay_height <= 0 or console_rect.width <= 0:
        return

    overlay = _scratch_overlay((console_rect.width, overlay_height))
    local_top = console_rect.top - overlay_top

    rim_intensity = _smoothstep(0.02, 0.45, heat) * min(1.2, preset.fire_intensity)
    rim_rgb = (255, 198, 76) if fire > 0.2 else (255, 112, 24)
    if light_mode and fire <= 0.2:
        rim_rgb = (224, 62, 12)
    pygame.draw.line(
        overlay,
        (*rim_rgb, min(235, round(190 * rim_intensity))),
        (0, local_top),
        (console_rect.width, local_top),
        max(1, round((1.5 + 1.2 * fire) * scale)),
    )

    if fire > 0.08:
        spark_cell_w = max(18.0, 30.0 * scale)
        spark_ceiling = 220.0 * scale * preset.blaze_height
        column_count = int(console_rect.width / spark_cell_w) + 1
        spark_presence = _smoothstep(0.08, 0.45, fire) * min(1.2, preset.fire_intensity)
        for column_index in range(column_count):
            for lane in range(2):
                seed = _hash21(column_index + lane * 31.7, 17.3 + lane * 9.1)
                speed = 0.24 + 0.30 * _hash21(float(column_index), 51.2 + lane * 13.7)
                life = (time_seconds * speed + seed) % 1.0
                spark_above = life * spark_ceiling * (0.55 + 0.45 * seed)
                height_fade = _smoothstep(
                    max_spark_reach * 1.12, max_spark_reach * 0.45, spark_above
                )
                if height_fade <= 0.01:
                    continue
                drift = math.sin(life * 8.5 + seed * 12.0) * (10.0 * scale) * life
                spark_x = round((column_index + 0.18 + 0.64 * seed) * spark_cell_w + drift)
                spark_y = round(local_top - spark_above)
                if not (0 <= spark_x < console_rect.width and 0 <= spark_y < overlay_height):
                    continue
                twinkle = 0.65 + 0.35 * math.sin(time_seconds * 16.0 + seed * 31.0)
                fade = (
                    _smoothstep(0.0, 0.10, life)
                    * _smoothstep(1.0, 0.28, life)
                    * height_fade
                    * spark_presence
                    * twinkle
                )
                if fade <= 0.03:
                    continue
                halo_radius = max(2, round((2.8 + 1.8 * (1.0 - life)) * scale))
                core_radius = max(1, round((1.0 + 0.7 * (1.0 - life)) * scale))
                halo_color = (226, 72, 10) if light_mode else (255, 110, 18)
                core_color = (255, 224, 130) if seed < 0.5 else (255, 244, 192)
                pygame.draw.circle(
                    overlay,
                    (*halo_color, min(115, round(72 * fade))),
                    (spark_x, spark_y),
                    halo_radius,
                )
                pygame.draw.circle(
                    overlay,
                    (*core_color, min(235, round(215 * fade))),
                    (spark_x, spark_y),
                    core_radius,
                )

    surface.blit(overlay, (console_rect.left, overlay_top))


def render_terminal_climate_cpu(
    surface: pygame.Surface,
    *,
    level: str,
    console_rect: pygame.Rect | None,
    temperature: float,
    time_seconds: float,
    flame_phase: float | None = None,
    scale: float = 1.0,
    light_mode: bool = False,
) -> None:
    """CPU/headless renderer for Agent Climate matching the GLSL fragment shader."""
    preset = terminal_climate_preset_for_level(level)
    if (
        preset is None
        or console_rect is None
        or console_rect.width <= 0
        or console_rect.height <= 0
        or abs(temperature) <= MINIMUM_VISIBLE_TEMPERATURE
    ):
        return

    resolved_scale = max(0.5, float(scale))
    clamped_temp = max(-1.0, min(1.0, float(temperature)))

    if clamped_temp < 0.0:
        ice = -clamped_temp
        frost_pad = max(6, round(18.0 * resolved_scale))
        glaze = _build_ice_glaze_surface(
            console_rect,
            ice=ice,
            preset=preset,
            scale=resolved_scale,
            light_mode=light_mode,
            time_bucket=int(time_seconds * 4.0),
        )
        surface.blit(glaze, (console_rect.left, console_rect.top - frost_pad))
        _draw_ice_crystals_and_icicles_cpu(
            surface,
            console_rect,
            ice=ice,
            preset=preset,
            time_seconds=time_seconds,
            scale=resolved_scale,
            light_mode=light_mode,
        )
        return

    heat = clamped_temp
    fire = _smoothstep(0.22, 1.0, heat)
    max_blaze = (18.0 + 136.0 * (fire**1.15)) * resolved_scale * preset.blaze_height
    field_above = min(console_rect.top, max(round(40.0 * resolved_scale), round(max_blaze * 1.32)))
    max_spark_reach = min(
        float(console_rect.top),
        max(36.0 * resolved_scale, max_blaze * 1.65 + 26.0 * resolved_scale),
    )
    resolved_flame_phase = flame_phase if flame_phase is not None else time_seconds * 3.8
    fire_field = _build_fire_field_surface(
        console_rect,
        heat=heat,
        fire=fire,
        max_blaze=max_blaze,
        field_above=field_above,
        preset=preset,
        scale=resolved_scale,
        light_mode=light_mode,
        time_seconds=time_seconds,
        flame_phase=resolved_flame_phase,
        time_bucket=int(time_seconds * 30.0),
    )
    surface.blit(fire_field, (console_rect.left, console_rect.top - field_above))
    _draw_fire_sparks_cpu(
        surface,
        console_rect,
        heat=heat,
        fire=fire,
        max_spark_reach=max_spark_reach,
        preset=preset,
        time_seconds=time_seconds,
        scale=resolved_scale,
        light_mode=light_mode,
    )
