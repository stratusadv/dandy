from dataclasses import dataclass
import math

import pygame


@dataclass(frozen=True)
class CausticsPreset:
    intensity: float
    speed: float


CAUSTICS_PRESETS: dict[str, CausticsPreset] = {
    'gentle': CausticsPreset(intensity=0.22, speed=0.65),
    'lagoon': CausticsPreset(intensity=0.38, speed=0.95),
    'deep': CausticsPreset(intensity=0.54, speed=1.22),
}


def caustics_preset_for_level(level: str) -> CausticsPreset | None:
    return CAUSTICS_PRESETS.get(level.strip().lower())


CAUSTICS_FRAGMENT_SHADER_SOURCE = """
#version 330 core
uniform vec2 u_resolution;
uniform float u_time;
uniform float u_scale;
uniform int u_is_light;
uniform float u_intensity;
uniform float u_speed;

in vec2 v_pos;
out vec4 f_color;

float hash21(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}

vec2 hash22(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973));
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.xx + p3.yz) * p3.zy);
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

vec2 value_noise2(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    vec2 a = hash22(i);
    vec2 b = hash22(i + vec2(1.0, 0.0));
    vec2 c = hash22(i + vec2(0.0, 1.0));
    vec2 d = hash22(i + vec2(1.0, 1.0));
    return mix(mix(a, b, u.x), mix(c, d, u.x), u.y);
}

// Smooth organic 2-octave FBM domain warp so caustic webs flow like real water
vec2 water_warp(vec2 p, float t) {
    vec2 w1 = value_noise2(p * 0.72 + vec2(t * 0.22, -t * 0.16)) - 0.5;
    vec2 w2 = value_noise2(p * 1.55 + w1 * 1.1 + vec2(-t * 0.31, t * 0.21)) - 0.5;
    return p + w1 * 0.85 + w2 * 0.34;
}

// Seam-free animated cellular water caustics (seeds stay inside [0.14, 0.86], so [-1, 1] is exact)
float voronoi_caustic(vec2 p, float t) {
    vec2 n = floor(p);
    vec2 f = fract(p);
    float d1_sq = 64.0;
    float d2_sq = 64.0;
    for (int j = -1; j <= 1; j++) {
        for (int i = -1; i <= 1; i++) {
            vec2 g = vec2(float(i), float(j));
            vec2 o = hash22(n + g);
            // Smoothly orbit each wave-crest seed inside [0.14, 0.86] of its cell
            vec2 seed = 0.5 + 0.36 * sin(t * (0.72 + 0.48 * o.yx) + 6.2831853 * o);
            vec2 r = g + seed - f;
            float d_sq = dot(r, r);
            if (d_sq < d1_sq) {
                d2_sq = d1_sq;
                d1_sq = d_sq;
            } else if (d_sq < d2_sq) {
                d2_sq = d_sq;
            }
        }
    }
    float d1 = sqrt(d1_sq);
    float d2 = sqrt(d2_sq);
    // Delicate sunlit refraction filaments along Voronoi wave boundaries + soft luminous nodes
    float edge_dist = d2 - d1;
    float filament = exp(-8.5 * edge_dist) * smoothstep(0.12, 0.58, d1);
    float pool_glow = pow(clamp(d1 * 0.92, 0.0, 1.0), 3.4) * 0.55;
    return clamp(filament * 0.92 + pool_glow, 0.0, 1.0);
}

void main() {
    if (u_intensity <= 0.001) {
        discard;
    }
    float scale = max(0.5, u_scale);
    float t = u_time * u_speed;

    // Two non-axis-aligned, counter-drifting, organically warped caustic layers (zero grid alignment)
    vec2 base_p = v_pos / (155.0 * scale);
    mat2 rot1 = mat2(0.9135, -0.4067, 0.4067, 0.9135);   // ~24 deg
    mat2 rot2 = mat2(0.7431,  0.6691, -0.6691, 0.7431);  // ~-42 deg

    vec2 p1 = water_warp(rot1 * base_p + vec2(t * 0.09, -t * 0.06), t * 0.85);
    vec2 p2 = water_warp(rot2 * (base_p * 1.48) + vec2(-t * 0.07 + 7.3, t * 0.08 - 4.1), t * 0.70);

    float c1 = voronoi_caustic(p1, t * 0.95);
    float c2 = voronoi_caustic(p2, t * 0.78);

    // Subtle slow dappled water-depth shimmer so transitions fade organically into silence
    float shimmer = 0.78 + 0.22 * value_noise(base_p * 0.65 + vec2(t * 0.14, t * 0.09));
    float web = clamp((c1 * 0.72 + c2 * 0.46 + c1 * c2 * 0.45) * shimmer, 0.0, 1.0);

    // Pure smooth falloff to 0.0 — no hard threshold edge
    float alpha = web * u_intensity * ((u_is_light != 0) ? 0.34 : 0.30);
    if (alpha <= 0.001) {
        discard;
    }

    vec3 deep_col = (u_is_light != 0) ? vec3(0.08, 0.50, 0.66) : vec3(0.24, 0.78, 0.92);
    vec3 crest_col = (u_is_light != 0) ? vec3(0.04, 0.38, 0.58) : vec3(0.74, 0.97, 1.00);
    vec3 col = mix(deep_col, crest_col, smoothstep(0.18, 0.92, web));
    f_color = vec4(col, clamp(alpha, 0.0, 0.62));
}
"""


_CPU_CAUSTICS_CACHE_LIMIT = 4
_CPU_CAUSTICS_CACHE: dict[tuple[object, ...], pygame.Surface] = {}


def _hash22_cpu(ix: int, iy: int) -> tuple[float, float]:
    px = (ix * 0.1031) % 1.0
    py = (iy * 0.1030) % 1.0
    pz = (ix * 0.0973) % 1.0
    d = px * (py + 33.33) + py * (pz + 33.33) + pz * (px + 33.33)
    px += d
    py += d
    pz += d
    return (((px + py) * pz) % 1.0, ((px + pz) * py) % 1.0)


def _build_voronoi_seed_grid(
    min_cx: int, max_cx: int, min_cy: int, max_cy: int, time_val: float
) -> tuple[list[float], list[float], int]:
    span_x = max_cx - min_cx + 1
    span_y = max_cy - min_cy + 1
    total = span_x * span_y
    seeds_x = [0.0] * total
    seeds_y = [0.0] * total
    math_sin = math.sin
    two_pi = 6.2831853
    for offset_y in range(span_y):
        cell_y = min_cy + offset_y
        row_base = offset_y * span_x
        for offset_x in range(span_x):
            cell_x = min_cx + offset_x
            ox, oy = _hash22_cpu(cell_x, cell_y)
            index = row_base + offset_x
            seeds_x[index] = (
                cell_x + 0.5 + 0.36 * math_sin(time_val * (0.72 + 0.48 * oy) + two_pi * ox)
            )
            seeds_y[index] = (
                cell_y + 0.5 + 0.36 * math_sin(time_val * (0.72 + 0.48 * ox) + two_pi * oy)
            )
    return (seeds_x, seeds_y, span_x)


def render_caustics_cpu(
    surface: pygame.Surface,
    *,
    level: str,
    time_seconds: float,
    scale: float = 1.0,
    light_mode: bool = False,
) -> None:
    preset = caustics_preset_for_level(level)
    if preset is None:
        return
    width, height = surface.get_size()
    if width <= 0 or height <= 0:
        return
    resolved_scale = max(0.5, float(scale))
    frame_bucket = int(time_seconds * 24.0)
    cache_key = (width, height, level, round(resolved_scale, 2), light_mode, frame_bucket)
    cached = _CPU_CAUSTICS_CACHE.get(cache_key)
    if cached is not None:
        surface.blit(cached, (0, 0))
        return

    elapsed = (frame_bucket / 24.0) * preset.speed
    grid_w, grid_h = 64, 40
    deep_r, deep_g, deep_b = (20, 128, 168) if light_mode else (62, 198, 234)
    crest_r, crest_g, crest_b = (10, 98, 148) if light_mode else (188, 246, 255)
    delta_r = crest_r - deep_r
    delta_g = crest_g - deep_g
    delta_b = crest_b - deep_b
    alpha_scale = preset.intensity * (92.0 if light_mode else 84.0)
    inv_span = 1.0 / (155.0 * resolved_scale)

    rot1_c, rot1_s = 0.9135, 0.4067
    rot2_c, rot2_s = 0.7431, -0.6691
    step_bx = (width * inv_span) / grid_w
    step_by = (height * inv_span) / grid_h

    coords_1x = [0.0] * (grid_w * grid_h)
    coords_1y = [0.0] * (grid_w * grid_h)
    coords_2x = [0.0] * (grid_w * grid_h)
    coords_2y = [0.0] * (grid_w * grid_h)

    math_sin = math.sin
    math_cos = math.cos
    math_floor = math.floor
    math_sqrt = math.sqrt
    math_exp = math.exp

    min_c1x = 1_000_000
    max_c1x = -1_000_000
    min_c1y = 1_000_000
    max_c1y = -1_000_000
    min_c2x = 1_000_000
    max_c2x = -1_000_000
    min_c2y = 1_000_000
    max_c2y = -1_000_000

    shift1_x = elapsed * 0.09
    shift1_y = -elapsed * 0.06
    shift2_x = -elapsed * 0.07 + 7.3
    shift2_y = elapsed * 0.08 - 4.1
    t_w1 = elapsed * 0.42
    t_w2 = elapsed * 0.31
    t_w3 = elapsed * 0.38
    t_w4 = elapsed * 0.29

    cell_cursor = 0
    for grid_y in range(grid_h):
        base_y = (grid_y + 0.5) * step_by
        for grid_x in range(grid_w):
            base_x = (grid_x + 0.5) * step_bx
            warp_x = (
                math_sin(base_y * 1.15 + base_x * 0.48 + t_w1) * 0.24
                + math_cos(base_y * 0.62 - base_x * 0.95 - t_w2) * 0.16
            )
            warp_y = (
                math_cos(base_x * 1.08 - base_y * 0.54 - t_w3) * 0.24
                + math_sin(base_x * 0.71 + base_y * 0.88 + t_w4) * 0.16
            )
            p1x = (base_x * rot1_c - base_y * rot1_s) + warp_x + shift1_x
            p1y = (base_x * rot1_s + base_y * rot1_c) + warp_y + shift1_y
            p2x = (base_x * rot2_c - base_y * rot2_s) * 1.48 - warp_x * 0.85 + shift2_x
            p2y = (base_x * rot2_s + base_y * rot2_c) * 1.48 + warp_y * 0.85 + shift2_y
            coords_1x[cell_cursor] = p1x
            coords_1y[cell_cursor] = p1y
            coords_2x[cell_cursor] = p2x
            coords_2y[cell_cursor] = p2y
            c1x = math_floor(p1x)
            c1y = math_floor(p1y)
            c2x = math_floor(p2x)
            c2y = math_floor(p2y)
            min_c1x = min(min_c1x, c1x)
            max_c1x = max(max_c1x, c1x)
            min_c1y = min(min_c1y, c1y)
            max_c1y = max(max_c1y, c1y)
            min_c2x = min(min_c2x, c2x)
            max_c2x = max(max_c2x, c2x)
            min_c2y = min(min_c2y, c2y)
            max_c2y = max(max_c2y, c2y)
            cell_cursor += 1

    min_c1x -= 1
    max_c1x += 1
    min_c1y -= 1
    max_c1y += 1
    min_c2x -= 1
    max_c2x += 1
    min_c2y -= 1
    max_c2y += 1

    seeds1_x, seeds1_y, span1_x = _build_voronoi_seed_grid(
        min_c1x, max_c1x, min_c1y, max_c1y, elapsed * 0.95
    )
    seeds2_x, seeds2_y, span2_x = _build_voronoi_seed_grid(
        min_c2x, max_c2x, min_c2y, max_c2y, elapsed * 0.78
    )

    pixels = bytearray(grid_w * grid_h * 4)
    total_cells = grid_w * grid_h
    for cell_index in range(total_cells):
        p1x = coords_1x[cell_index]
        p1y = coords_1y[cell_index]
        base_ox1 = math_floor(p1x) - min_c1x
        base_oy1 = math_floor(p1y) - min_c1y
        d1_sq = 64.0
        d2_sq = 64.0
        for dy in (-1, 0, 1):
            row = (base_oy1 + dy) * span1_x + base_ox1
            for dx in (-1, 0, 1):
                slot = row + dx
                diff_x = seeds1_x[slot] - p1x
                diff_y = seeds1_y[slot] - p1y
                dist_sq = diff_x * diff_x + diff_y * diff_y
                if dist_sq < d1_sq:
                    d2_sq = d1_sq
                    d1_sq = dist_sq
                elif dist_sq < d2_sq:
                    d2_sq = dist_sq
        d1 = math_sqrt(d1_sq)
        d2 = math_sqrt(d2_sq)
        edge1 = (d1 - 0.12) / 0.46
        if edge1 < 0.0:
            edge1 = 0.0
        elif edge1 > 1.0:
            edge1 = 1.0
        pool1 = d1 * 0.92
        pool1 = min(pool1, 1.0)
        c1 = math_exp(-7.5 * (d2 - d1)) * edge1 * 0.90 + (pool1**3.2) * 0.52
        c1 = min(c1, 1.0)

        p2x = coords_2x[cell_index]
        p2y = coords_2y[cell_index]
        base_ox2 = math_floor(p2x) - min_c2x
        base_oy2 = math_floor(p2y) - min_c2y
        d1_sq = 64.0
        d2_sq = 64.0
        for dy in (-1, 0, 1):
            row = (base_oy2 + dy) * span2_x + base_ox2
            for dx in (-1, 0, 1):
                slot = row + dx
                diff_x = seeds2_x[slot] - p2x
                diff_y = seeds2_y[slot] - p2y
                dist_sq = diff_x * diff_x + diff_y * diff_y
                if dist_sq < d1_sq:
                    d2_sq = d1_sq
                    d1_sq = dist_sq
                elif dist_sq < d2_sq:
                    d2_sq = dist_sq
        d1 = math_sqrt(d1_sq)
        d2 = math_sqrt(d2_sq)
        edge2 = (d1 - 0.12) / 0.46
        if edge2 < 0.0:
            edge2 = 0.0
        elif edge2 > 1.0:
            edge2 = 1.0
        pool2 = d1 * 0.92
        pool2 = min(pool2, 1.0)
        c2 = math_exp(-7.5 * (d2 - d1)) * edge2 * 0.90 + (pool2**3.2) * 0.52
        c2 = min(c2, 1.0)

        web = c1 * 0.70 + c2 * 0.46 + c1 * c2 * 0.42
        web = min(web, 1.0)
        alpha_byte = round(web * alpha_scale)
        if alpha_byte > 0:
            mix_k = (web - 0.18) / 0.74
            if mix_k < 0.0:
                mix_k = 0.0
            elif mix_k > 1.0:
                mix_k = 1.0
            byte_offset = cell_index * 4
            pixels[byte_offset] = round(deep_r + delta_r * mix_k)
            pixels[byte_offset + 1] = round(deep_g + delta_g * mix_k)
            pixels[byte_offset + 2] = round(deep_b + delta_b * mix_k)
            pixels[byte_offset + 3] = min(alpha_byte, 160)

    low = pygame.image.frombytes(bytes(pixels), (grid_w, grid_h), 'RGBA')
    scaled = pygame.transform.smoothscale(low, (width, height))
    if len(_CPU_CAUSTICS_CACHE) >= _CPU_CAUSTICS_CACHE_LIMIT:
        _CPU_CAUSTICS_CACHE.clear()
    _CPU_CAUSTICS_CACHE[cache_key] = scaled
    surface.blit(scaled, (0, 0))
