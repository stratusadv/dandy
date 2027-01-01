from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import math
import time
from typing import TYPE_CHECKING

import pygame

from dandy_ide.infrastructure.effects.ambient import (
    DEFAULT_SYNAPSE_ACCENT,
    DataGoblinSnapshot,
    SynapseBolt,
    render_autumn_breeze_cpu,
    render_caustics_cpu,
    render_data_goblin_cpu,
    render_desk_moths_cpu,
    render_koi_pond_cpu,
    render_synapse_cpu,
    render_terminal_climate_cpu,
    resolve_ambient_focus_target,
    resolve_terminal_climate_activity,
    resolve_terminal_rect,
    simulate_data_goblin_preview,
)
from dandy_ide.infrastructure.effects.rain_effect import (
    RainLedge,
    extract_rain_ledges,
    render_rain_effect_cpu,
)
from dandy_ide.infrastructure.effects.retro_neon import (
    render_retro_neon_cpu,
    resolve_retro_neon_focus_rect,
)
from dandy_ide.infrastructure.workspace_renderer.constants import BORDER_RADIUS

if TYPE_CHECKING:
    from dandy_ide.application.ide_service import IdeService


_SHADER_TIME_ORIGIN: float = time.monotonic()
_RAIN_LEDGE_CACHE: tuple[object | None, tuple[int, int], float, tuple[RainLedge, ...]] | None = None


def shader_time_seconds() -> float:
    """Elapsed seconds since process startup, kept near zero for float32 GLSL precision."""
    return max(0.0, time.monotonic() - _SHADER_TIME_ORIGIN)


def _cached_rain_ledges(
    rects: Mapping[str, object] | None, viewport_size: tuple[int, int], scale: float
) -> tuple[RainLedge, ...]:
    global _RAIN_LEDGE_CACHE  # noqa: PLW0603
    if (
        _RAIN_LEDGE_CACHE is not None
        and _RAIN_LEDGE_CACHE[0] is rects
        and _RAIN_LEDGE_CACHE[1] == viewport_size
        and _RAIN_LEDGE_CACHE[2] == scale
    ):
        return _RAIN_LEDGE_CACHE[3]
    ledges = extract_rain_ledges(rects, viewport_size, scale=scale)
    _RAIN_LEDGE_CACHE = (rects, viewport_size, scale, ledges)
    return ledges


@dataclass(frozen=True)
class ShaderEffect:
    kind: str
    rect: pygame.Rect
    intensity: float = 1.0
    radius: float = float(BORDER_RADIUS)
    time: float = 0.0
    scale: float = 1.0
    light_mode: bool = False
    clip_rect: pygame.Rect | None = None
    level: str = ''
    ledges: tuple[RainLedge, ...] = ()
    mouse: tuple[float, float] | None = None
    focus_rect: pygame.Rect | None = None
    synapse_bolts: tuple[SynapseBolt, ...] = ()
    accent_color: tuple[int, int, int] = DEFAULT_SYNAPSE_ACCENT
    climate_temperature: float = 0.0
    climate_flame_phase: float | None = None
    console_rect: pygame.Rect | None = None
    data_goblin: DataGoblinSnapshot | None = None


def flame_quad_rect(effect: ShaderEffect) -> pygame.Rect:
    scale = max(0.5, effect.scale)
    pad_x = max(8, round(11.0 * scale))
    pad_top = max(24, round(32.0 * scale))
    pad_bottom = max(5, round(7.0 * scale))
    return pygame.Rect(
        effect.rect.left - pad_x,
        effect.rect.top - pad_top,
        effect.rect.width + 2 * pad_x,
        effect.rect.height + pad_top + pad_bottom,
    )


FLAME_VERTEX_SHADER_SOURCE = """
#version 330 core
uniform vec2 u_resolution;
uniform vec4 u_quad_rect;
out vec2 v_pos;

void main() {
    vec2 corners[6] = vec2[6](
        vec2(0.0, 0.0),
        vec2(1.0, 0.0),
        vec2(1.0, 1.0),
        vec2(0.0, 0.0),
        vec2(1.0, 1.0),
        vec2(0.0, 1.0)
    );
    vec2 corner = corners[gl_VertexID];
    vec2 pixel = u_quad_rect.xy + corner * u_quad_rect.zw;
    v_pos = pixel;
    vec2 ndc = vec2(
        (pixel.x / max(u_resolution.x, 1.0)) * 2.0 - 1.0,
        1.0 - (pixel.y / max(u_resolution.y, 1.0)) * 2.0
    );
    gl_Position = vec4(ndc, 0.0, 1.0);
}
"""


FLAME_FRAGMENT_SHADER_SOURCE = """
#version 330 core
uniform vec4 u_button_rect;
uniform vec4 u_quad_rect;
uniform float u_radius;
uniform float u_time;
uniform float u_intensity;
uniform float u_scale;
uniform int u_is_light;
in vec2 v_pos;
out vec4 f_color;

float hash21(vec2 p) {
    p = fract(p * vec2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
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
        p = p * 2.05 + vec2(17.3, 9.1);
        amp *= 0.5;
    }
    return value;
}

float sd_rounded_box(vec2 p, vec2 b, float r) {
    vec2 q = abs(p) - b + vec2(r);
    return min(max(q.x, q.y), 0.0) + length(max(q, 0.0)) - r;
}

void main() {
    float scale = max(0.5, u_scale);
    float intensity = clamp(u_intensity, 0.0, 1.2);
    if (intensity <= 0.001) {
        discard;
    }

    vec2 half_size = u_button_rect.zw * 0.5;
    vec2 center = u_button_rect.xy + half_size;
    vec2 p = v_pos - center;
    float dist = sd_rounded_box(p, half_size, u_radius);

    // Distance to outer quad border so flames always fade cleanly before quad edges.
    vec2 quad_local = v_pos - u_quad_rect.xy;
    vec2 edge_dist = min(quad_local, u_quad_rect.zw - quad_local);
    float edge_fade = smoothstep(0.0, 5.0 * scale, min(edge_dist.x, edge_dist.y));

    // Normalized position relative to button top edge for upward-licking tongues.
    float above_top = max(0.0, -p.y - half_size.y);
    float x_norm = p.x / max(half_size.x, 1.0);
    float crown = clamp(1.0 - 0.34 * x_norm * x_norm, 0.25, 1.0);
    float top_weight = smoothstep(-half_size.y * 0.15, half_size.y * 0.85, -p.y);

    // Domain-warped upward-scrolling noise with sharper horizontal licks for distinct flame tongues.
    float curl = sin(p.y * (0.17 / scale) + u_time * 4.8 + p.x * (0.09 / scale)) * 2.4 * scale;
    vec2 n_uv = vec2((p.x + curl * top_weight) / (9.0 * scale), p.y / (18.0 * scale) + u_time * 3.1);
    float n1 = fbm(n_uv);
    float n2 = fbm(n_uv * vec2(2.1, 1.35) + vec2(3.7, u_time * 2.2));
    float flame_noise = mix(n1, n2, 0.45);

    // Directional reach: tall lively tongues above the top edge, tighter warm glow on sides & bottom.
    float top_reach = (20.0 + 11.0 * intensity) * scale * crown;
    float side_reach = (4.5 + 2.5 * intensity) * scale;
    float reach = mix(side_reach, top_reach, top_weight);

    // Taper flame width as tongues rise into crisp flickering tips.
    float rise_ratio = clamp(above_top / max(top_reach, 1.0), 0.0, 1.5);
    float tongue_shape = pow(clamp(flame_noise, 0.0, 1.0), 0.85);
    float effective_dist = dist - (tongue_shape - 0.28) * reach * (0.85 + 0.48 * top_weight);
    float outer_flame = 1.0 - smoothstep(-0.4 * scale, reach * 0.72, effective_dist);
    outer_flame *= smoothstep(1.12, 0.14, rise_ratio + (0.56 - tongue_shape) * 0.85);

    // Crisp rim glow right on the button border (keeps interior text untouched).
    float outside_mask = smoothstep(-1.2 * scale, 0.8 * scale, dist);
    float inner_rim = smoothstep(-3.0 * scale, 0.0, dist) * (1.0 - smoothstep(0.0, 1.2 * scale, dist));
    float base_glow = exp(-max(dist, 0.0) / (4.5 * scale)) * (0.55 + 0.35 * flame_noise);

    float density = clamp(
        (outer_flame * 0.92 + base_glow * 0.55) * outside_mask + inner_rim * 0.38,
        0.0,
        1.0
    );
    density *= edge_fade * intensity;

    if (density <= 0.008) {
        discard;
    }

    // Temperature ramp: crimson ember -> vivid fire orange -> bright gold -> white-hot core.
    float heat = clamp(density * (0.82 + 0.42 * flame_noise) + inner_rim * 0.35, 0.0, 1.0);
    vec3 c_ember = vec3(0.76, 0.11, 0.02);
    vec3 c_orange = vec3(1.00, 0.38, 0.04);
    vec3 c_gold = vec3(1.00, 0.78, 0.14);
    vec3 c_core = vec3(1.00, 0.96, 0.74);

    vec3 color = mix(c_ember, c_orange, smoothstep(0.0, 0.36, heat));
    color = mix(color, c_gold, smoothstep(0.32, 0.72, heat));
    color = mix(color, c_core, smoothstep(0.68, 0.98, heat));

    float alpha = clamp(pow(density, 0.78) * 0.95, 0.0, 0.96);
    if (u_is_light != 0) {
        // Richer ember saturation on bright backgrounds so flames read cleanly without washing out.
        color = mix(color, vec3(0.92, 0.24, 0.02), 0.18 * (1.0 - heat));
        alpha = clamp(pow(density, 0.82) * 0.88, 0.0, 0.90);
    }

    f_color = vec4(color, alpha);
}
"""


_NOISE_TABLE: tuple[float, ...] = tuple(
    (math.sin(index * 127.1 + 311.7) * 43758.5453123) % 1.0 for index in range(256)
)
_CPU_FLAME_CACHE: dict[tuple[int, int, int, int, float, float, bool, int], pygame.Surface] = {}
_CPU_FLAME_CACHE_LIMIT = 8


def _value_noise(x: float, y: float) -> float:
    ix = math.floor(x)
    iy = math.floor(y)
    fx = x - ix
    fy = y - iy
    ux = fx * fx * (3.0 - 2.0 * fx)
    uy = fy * fy * (3.0 - 2.0 * fy)
    ix0 = ix & 255
    ix1 = (ix + 1) & 255
    iy0 = (iy * 57) & 255
    iy1 = ((iy + 1) * 57) & 255
    table = _NOISE_TABLE
    a = table[(ix0 + iy0) & 255]
    b = table[(ix1 + iy0) & 255]
    c = table[(ix0 + iy1) & 255]
    d = table[(ix1 + iy1) & 255]
    return (a + (b - a) * ux) * (1.0 - uy) + (c + (d - c) * ux) * uy


def _fbm_cpu(x: float, y: float) -> float:
    v0 = _value_noise(x, y)
    v1 = _value_noise(x * 2.05 + 17.3, y * 2.05 + 9.1)
    return 0.65 * v0 + 0.35 * v1


def _smoothstep(edge0: float, edge1: float, x: float) -> float:
    if edge1 == edge0:
        return 1.0 if x >= edge1 else 0.0
    t = max(0.0, min(1.0, (x - edge0) / (edge1 - edge0)))
    return t * t * (3.0 - 2.0 * t)


def _sd_rounded_box(px: float, py: float, bx: float, by: float, r: float) -> float:
    qx = abs(px) - bx + r
    qy = abs(py) - by + r
    outside = math.hypot(max(qx, 0.0), max(qy, 0.0))
    inside = min(max(qx, qy), 0.0)
    return outside + inside - r


def render_flame_effect_cpu(surface: pygame.Surface, effect: ShaderEffect) -> None:
    """Fast low-res SDF + FBM flame fallback (~0.3ms) for CPU & headless PNG rendering."""
    intensity = max(0.0, min(1.2, effect.intensity))
    if intensity <= 0.001 or effect.rect.width <= 0 or effect.rect.height <= 0:
        return

    quad = flame_quad_rect(effect)
    scale = max(0.5, effect.scale)
    frame_bucket = int(effect.time * 24.0)
    cache_key = (
        quad.width,
        quad.height,
        effect.rect.width,
        effect.rect.height,
        round(effect.radius, 1),
        round(intensity, 2),
        effect.light_mode,
        frame_bucket,
    )
    scaled = _CPU_FLAME_CACHE.get(cache_key)
    if scaled is None:
        grid_w = 26
        grid_h = 18
        low_res = pygame.Surface((grid_w, grid_h), pygame.SRCALPHA)

        half_w = effect.rect.width * 0.5
        half_h = effect.rect.height * 0.5
        center_x = effect.rect.left + half_w
        center_y = effect.rect.top + half_h
        radius = min(effect.radius, half_w, half_h)
        t = frame_bucket / 24.0

        top_reach_base = (20.0 + 11.0 * intensity) * scale
        side_reach = (4.5 + 2.5 * intensity) * scale
        inv_x = 1.0 / (9.0 * scale)
        inv_y = 1.0 / (18.0 * scale)
        edge_span = 5.0 * scale
        curl_freq_y = 0.17 / scale
        curl_freq_x = 0.09 / scale
        curl_amp = 2.4 * scale

        step_x = quad.width / float(grid_w)
        step_y = quad.height / float(grid_h)

        low_res.lock()
        try:
            for gy in range(grid_h):
                local_y = (gy + 0.5) * step_y
                edge_y = min(local_y, quad.height - local_y)
                py = quad.top + local_y - center_y
                above_top = max(0.0, -py - half_h)
                top_weight = _smoothstep(-half_h * 0.15, half_h * 0.85, -py)

                for gx in range(grid_w):
                    local_x = (gx + 0.5) * step_x
                    edge_fade = _smoothstep(
                        0.0, edge_span, min(local_x, quad.width - local_x, edge_y)
                    )
                    if edge_fade <= 0.01:
                        continue

                    px = quad.left + local_x - center_x
                    dist = _sd_rounded_box(px, py, half_w, half_h, radius)

                    x_norm = px / max(half_w, 1.0)
                    crown = max(0.25, min(1.0, 1.0 - 0.34 * x_norm * x_norm))
                    top_reach = top_reach_base * crown
                    reach = side_reach + (top_reach - side_reach) * top_weight

                    curl = math.sin(py * curl_freq_y + t * 4.8 + px * curl_freq_x) * curl_amp
                    nx = (px + curl * top_weight) * inv_x
                    ny = py * inv_y + t * 3.1
                    flame_noise = _fbm_cpu(nx, ny)
                    tongue_shape = max(0.0, min(1.0, flame_noise)) ** 0.85

                    rise_ratio = max(0.0, min(1.5, above_top / max(top_reach, 1.0)))
                    effective_dist = dist - (tongue_shape - 0.28) * reach * (
                        0.85 + 0.48 * top_weight
                    )
                    outer_flame = 1.0 - _smoothstep(-0.4 * scale, reach * 0.72, effective_dist)
                    outer_flame *= _smoothstep(
                        1.12, 0.14, rise_ratio + (0.56 - tongue_shape) * 0.85
                    )

                    outside_mask = _smoothstep(-1.2 * scale, 0.8 * scale, dist)
                    inner_rim = _smoothstep(-3.0 * scale, 0.0, dist) * (
                        1.0 - _smoothstep(0.0, 1.2 * scale, dist)
                    )
                    base_glow = math.exp(-max(dist, 0.0) / (4.5 * scale)) * (
                        0.55 + 0.35 * flame_noise
                    )

                    density = min(
                        1.0,
                        max(
                            0.0,
                            (outer_flame * 0.92 + base_glow * 0.55) * outside_mask
                            + inner_rim * 0.38,
                        ),
                    )
                    density *= edge_fade * intensity
                    if density <= 0.015:
                        continue

                    heat = min(
                        1.0, max(0.0, density * (0.82 + 0.42 * flame_noise) + inner_rim * 0.35)
                    )
                    t1 = _smoothstep(0.0, 0.36, heat)
                    r = 0.76 + (1.00 - 0.76) * t1
                    g = 0.11 + (0.38 - 0.11) * t1
                    b = 0.02 + (0.04 - 0.02) * t1

                    t2 = _smoothstep(0.32, 0.72, heat)
                    g += (0.78 - g) * t2
                    b += (0.14 - b) * t2

                    t3 = _smoothstep(0.68, 0.98, heat)
                    g += (0.96 - g) * t3
                    b += (0.74 - b) * t3

                    if effect.light_mode:
                        tint = 0.18 * (1.0 - heat)
                        r += (0.92 - r) * tint
                        g += (0.24 - g) * tint
                        b += (0.02 - b) * tint
                        alpha = min(0.90, max(0.0, (density**0.82) * 0.88))
                    else:
                        alpha = min(0.96, max(0.0, (density**0.78) * 0.95))

                    low_res.set_at(
                        (gx, gy),
                        (
                            round(r * 255.0),
                            round(g * 255.0),
                            round(b * 255.0),
                            round(alpha * 255.0),
                        ),
                    )
        finally:
            low_res.unlock()

        scaled = pygame.transform.smoothscale(low_res, (quad.width, quad.height))
        if len(_CPU_FLAME_CACHE) >= _CPU_FLAME_CACHE_LIMIT:
            _CPU_FLAME_CACHE.clear()
        _CPU_FLAME_CACHE[cache_key] = scaled
    if effect.clip_rect is not None:
        previous_clip = surface.get_clip()
        surface.set_clip(effect.clip_rect)
        try:
            surface.blit(scaled, quad.topleft)
        finally:
            surface.set_clip(previous_clip)
    else:
        surface.blit(scaled, quad.topleft)


def apply_shader_effects_cpu(surface: pygame.Surface, effects: Sequence[ShaderEffect]) -> None:
    for effect in effects:
        if effect.kind == 'flame':
            render_flame_effect_cpu(surface, effect)
        elif effect.kind == 'caustics':
            render_caustics_cpu(
                surface,
                level=effect.level,
                time_seconds=effect.time,
                scale=effect.scale,
                light_mode=effect.light_mode,
            )
        elif effect.kind == 'autumn_breeze':
            render_autumn_breeze_cpu(
                surface,
                level=effect.level,
                time_seconds=effect.time,
                scale=effect.scale,
                light_mode=effect.light_mode,
            )
        elif effect.kind == 'koi_pond':
            render_koi_pond_cpu(
                surface,
                level=effect.level,
                time_seconds=effect.time,
                scale=effect.scale,
                light_mode=effect.light_mode,
            )
        elif effect.kind == 'retro_neon':
            render_retro_neon_cpu(
                surface,
                level=effect.level,
                time_seconds=effect.time,
                scale=effect.scale,
                light_mode=effect.light_mode,
                focus_rect=effect.focus_rect,
            )
        elif effect.kind == 'rain':
            render_rain_effect_cpu(
                surface,
                level=effect.level,
                time_seconds=effect.time,
                scale=effect.scale,
                light_mode=effect.light_mode,
                ledges=effect.ledges,
            )
        elif effect.kind == 'terminal_climate':
            render_terminal_climate_cpu(
                surface,
                level=effect.level,
                console_rect=effect.console_rect,
                temperature=effect.climate_temperature,
                time_seconds=effect.time,
                flame_phase=effect.climate_flame_phase,
                scale=effect.scale,
                light_mode=effect.light_mode,
            )
        elif effect.kind == 'desk_moths':
            render_desk_moths_cpu(
                surface,
                level=effect.level,
                time_seconds=effect.time,
                scale=effect.scale,
                light_mode=effect.light_mode,
                mouse_pos=effect.mouse,
            )
        elif effect.kind == 'synapse':
            render_synapse_cpu(
                surface,
                level=effect.level,
                bolts=effect.synapse_bolts,
                time_seconds=effect.time,
                scale=effect.scale,
                light_mode=effect.light_mode,
                accent_color=effect.accent_color,
                focus_pos=effect.mouse,
            )
        elif effect.kind == 'data_goblin' and effect.data_goblin is not None:
            render_data_goblin_cpu(
                surface,
                level=effect.level,
                snapshot=effect.data_goblin,
                scale=effect.scale,
                light_mode=effect.light_mode,
            )


def _viewport_size_from_layout(rects: Mapping[str, object] | None) -> tuple[int, int]:
    width = 0
    height = 0
    if rects:
        top_bar = rects.get('top_bar')
        if isinstance(top_bar, pygame.Rect):
            width = max(width, top_bar.right)
            height = max(height, top_bar.bottom)
        console = rects.get('terminal') or rects.get('agent_console')
        if isinstance(console, Mapping):
            c_rect = console.get('rect')
            if isinstance(c_rect, pygame.Rect):
                width = max(width, c_rect.right)
                height = max(height, c_rect.bottom)
        panels = rects.get('panels')
        if isinstance(panels, Mapping):
            for panel_rect in panels.values():
                if isinstance(panel_rect, pygame.Rect):
                    width = max(width, panel_rect.right)
                    height = max(height, panel_rect.bottom)
    return (max(1, width or 1280), max(1, height or 800))


def collect_workspace_shader_effects(
    rects: Mapping[str, object] | None,
    ide: 'IdeService',
    *,
    active_field: str | None = None,
    buffer: str = '',  # noqa: ARG001
    mouse_pos: tuple[int, int] | None = None,  # noqa: ARG001
    moth_target: tuple[float, float] | None = None,
    neon_focus_rect: pygame.Rect | None = None,
    synapse_bolts: Sequence[SynapseBolt] = (),
    synapse_focus: tuple[float, float] | None = None,
    terminal_climate_temperature: float | None = None,
    terminal_climate_flame_phase: float | None = None,
    data_goblin_snapshot: DataGoblinSnapshot | None = None,
    time_seconds: float | None = None,
) -> tuple[ShaderEffect, ...]:
    """Collect active per-widget and full-window GPU/CPU shader effects for the current frame."""
    settings = ide.settings
    has_synapse = settings.synapse_active and bool(synapse_bolts)
    if not (
        settings.caustics_active
        or settings.koi_pond_active
        or settings.autumn_breeze_active
        or settings.retro_neon_active
        or settings.rain_effect_active
        or settings.terminal_climate_active
        or settings.desk_moths_active
        or settings.data_goblin_active
        or has_synapse
    ):
        return ()

    viewport_size = _viewport_size_from_layout(rects)
    viewport_rect = pygame.Rect(0, 0, viewport_size[0], viewport_size[1])
    scale = settings.ui_scale
    is_light = ide.theme.is_light
    now = time_seconds if time_seconds is not None else shader_time_seconds()
    effects: list[ShaderEffect] = []

    if settings.caustics_active:
        effects.append(
            ShaderEffect(
                kind='caustics',
                rect=viewport_rect,
                level=settings.caustics,
                time=now,
                scale=scale,
                light_mode=is_light,
            )
        )
    if settings.autumn_breeze_active:
        effects.append(
            ShaderEffect(
                kind='autumn_breeze',
                rect=viewport_rect,
                level=settings.autumn_breeze,
                time=now,
                scale=scale,
                light_mode=is_light,
            )
        )
    if settings.koi_pond_active:
        effects.append(
            ShaderEffect(
                kind='koi_pond',
                rect=viewport_rect,
                level=settings.koi_pond,
                time=now,
                scale=scale,
                light_mode=is_light,
            )
        )
    if settings.retro_neon_active:
        resolved_focus = (
            neon_focus_rect
            if neon_focus_rect is not None
            else resolve_retro_neon_focus_rect(rects, ide)
        )
        effects.append(
            ShaderEffect(
                kind='retro_neon',
                rect=viewport_rect,
                level=settings.retro_neon,
                time=now,
                scale=scale,
                light_mode=is_light,
                focus_rect=resolved_focus,
            )
        )
    if settings.rain_effect_active:
        ledges = _cached_rain_ledges(rects, viewport_size, scale)
        effects.append(
            ShaderEffect(
                kind='rain',
                rect=viewport_rect,
                level=settings.rain_effect,
                time=now,
                scale=scale,
                light_mode=is_light,
                ledges=ledges,
            )
        )
    if settings.terminal_climate_active:
        console_rect = resolve_terminal_rect(rects)
        if console_rect is not None:
            resolved_temperature = (
                float(terminal_climate_temperature)
                if terminal_climate_temperature is not None
                else (0.85 if resolve_terminal_climate_activity(ide) > 0 else -0.85)
            )
            effects.append(
                ShaderEffect(
                    kind='terminal_climate',
                    rect=viewport_rect,
                    level=settings.terminal_climate,
                    time=now,
                    scale=scale,
                    light_mode=is_light,
                    climate_temperature=resolved_temperature,
                    climate_flame_phase=terminal_climate_flame_phase,
                    console_rect=console_rect,
                )
            )
    shared_focus: tuple[float, float] | None = None
    if settings.desk_moths_active or settings.data_goblin_active or has_synapse:
        shared_focus = resolve_ambient_focus_target(rects, ide, active_field=active_field)
    if settings.desk_moths_active:
        target = moth_target if moth_target is not None else shared_focus
        effects.append(
            ShaderEffect(
                kind='desk_moths',
                rect=viewport_rect,
                level=settings.desk_moths,
                time=now,
                scale=scale,
                light_mode=is_light,
                mouse=target,
            )
        )
    if settings.data_goblin_active:
        resolved_snapshot = (
            data_goblin_snapshot
            if data_goblin_snapshot is not None
            else simulate_data_goblin_preview(
                level=settings.data_goblin,
                target=(
                    shared_focus
                    if shared_focus is not None
                    else (viewport_size[0] * 0.52, viewport_size[1] * 0.46)
                ),
                viewport_size=viewport_size,
                scale=scale,
            )
        )
        effects.append(
            ShaderEffect(
                kind='data_goblin',
                rect=viewport_rect,
                level=settings.data_goblin,
                time=now,
                scale=scale,
                light_mode=is_light,
                mouse=shared_focus,
                data_goblin=resolved_snapshot,
            )
        )
    if has_synapse:
        resolved_synapse_focus = synapse_focus if synapse_focus is not None else shared_focus
        effects.append(
            ShaderEffect(
                kind='synapse',
                rect=viewport_rect,
                level=settings.synapse,
                time=now,
                scale=scale,
                light_mode=is_light,
                mouse=resolved_synapse_focus,
                synapse_bolts=tuple(synapse_bolts),
                accent_color=ide.theme.accent,
            )
        )
    return tuple(effects)
