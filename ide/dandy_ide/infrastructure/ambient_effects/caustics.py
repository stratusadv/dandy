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

vec2 hash22(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973));
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.xx + p3.yz) * p3.zy);
}

float value_noise(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    float a = hash22(i).x;
    float b = hash22(i + vec2(1.0, 0.0)).x;
    float c = hash22(i + vec2(0.0, 1.0)).x;
    float d = hash22(i + vec2(1.0, 1.0)).x;
    return mix(mix(a, b, u.x), mix(c, d, u.x), u.y);
}

// Smooth organic 2-octave FBM domain warp so caustic webs flow like real water
vec2 water_warp(vec2 p, float t) {
    vec2 w1 = vec2(
        value_noise(p * 0.72 + vec2(t * 0.22, -t * 0.16)),
        value_noise(p * 0.72 + vec2(-t * 0.18 + 5.7, t * 0.24 + 3.1))
    ) - 0.5;
    vec2 w2 = vec2(
        value_noise(p * 1.55 + w1 * 1.1 + vec2(-t * 0.31, t * 0.21)),
        value_noise(p * 1.55 + w1 * 1.1 + vec2(t * 0.26 + 9.2, -t * 0.28 + 1.4))
    ) - 0.5;
    return p + w1 * 0.85 + w2 * 0.34;
}

// Seam-free animated cellular water caustics (seeds stay inside [0.14, 0.86], so [-1, 1] is exact)
float voronoi_caustic(vec2 p, float t) {
    vec2 n = floor(p);
    vec2 f = fract(p);
    float d1 = 8.0;
    float d2 = 8.0;
    for (int j = -1; j <= 1; j++) {
        for (int i = -1; i <= 1; i++) {
            vec2 g = vec2(float(i), float(j));
            vec2 o = hash22(n + g);
            // Smoothly orbit each wave-crest seed inside [0.14, 0.86] of its cell
            vec2 seed = 0.5 + 0.36 * sin(t * (0.72 + 0.48 * o.yx) + 6.2831853 * o);
            vec2 r = g + seed - f;
            float d = length(r);
            if (d < d1) {
                d2 = d1;
                d1 = d;
            } else if (d < d2) {
                d2 = d;
            }
        }
    }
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


def _hash22_cpu(ix: int, iy: int) -> tuple[float, float]:
    px = (ix * 0.1031) % 1.0
    py = (iy * 0.1030) % 1.0
    pz = (ix * 0.0973) % 1.0
    d = px * (py + 33.33) + py * (pz + 33.33) + pz * (px + 33.33)
    px += d
    py += d
    pz += d
    return (((px + py) * pz) % 1.0, ((px + pz) * py) % 1.0)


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
    s = max(0.5, float(scale))
    t = time_seconds * preset.speed

    grid_w, grid_h = 84, 52
    low = pygame.Surface((grid_w, grid_h), pygame.SRCALPHA)
    deep_rgb = (20, 128, 168) if light_mode else (62, 198, 234)
    crest_rgb = (10, 98, 148) if light_mode else (188, 246, 255)
    alpha_scale = preset.intensity * (92.0 if light_mode else 84.0)
    inv_span = 1.0 / (155.0 * s)

    rot1_c, rot1_s = 0.9135, 0.4067
    rot2_c, rot2_s = 0.7431, -0.6691
    seed_cache_1: dict[tuple[int, int], tuple[float, float]] = {}
    seed_cache_2: dict[tuple[int, int], tuple[float, float]] = {}

    def _seed(
        cache: dict[tuple[int, int], tuple[float, float]], cx: int, cy: int, tt: float
    ) -> tuple[float, float]:
        key = (cx, cy)
        val = cache.get(key)
        if val is None:
            ox, oy = _hash22_cpu(cx, cy)
            sx = 0.5 + 0.36 * math.sin(tt * (0.72 + 0.48 * oy) + 6.2831853 * ox)
            sy = 0.5 + 0.36 * math.sin(tt * (0.72 + 0.48 * ox) + 6.2831853 * oy)
            val = (cx + sx, cy + sy)
            cache[key] = val
        return val

    def _voronoi_cpu(
        px: float, py: float, cache: dict[tuple[int, int], tuple[float, float]], tt: float
    ) -> float:
        nx = math.floor(px)
        ny = math.floor(py)
        d1 = 8.0
        d2 = 8.0
        for dy in (-1, 0, 1):
            cy = ny + dy
            for dx in (-1, 0, 1):
                cx = nx + dx
                sx, sy = _seed(cache, cx, cy, tt)
                d = math.hypot(sx - px, sy - py)
                if d < d1:
                    d2 = d1
                    d1 = d
                elif d < d2:
                    d2 = d
        filament = math.exp(-7.5 * (d2 - d1)) * min(1.0, max(0.0, (d1 - 0.12) / 0.46))
        pool_glow = (min(1.0, d1 * 0.92) ** 3.2) * 0.52
        return min(1.0, filament * 0.90 + pool_glow)

    low.lock()
    try:
        for gy in range(grid_h):
            by = ((gy + 0.5) / grid_h) * height * inv_span
            for gx in range(grid_w):
                bx = ((gx + 0.5) / grid_w) * width * inv_span
                wx = (
                    math.sin(by * 1.15 + bx * 0.48 + t * 0.42) * 0.24
                    + math.cos(by * 0.62 - bx * 0.95 - t * 0.31) * 0.16
                )
                wy = (
                    math.cos(bx * 1.08 - by * 0.54 - t * 0.38) * 0.24
                    + math.sin(bx * 0.71 + by * 0.88 + t * 0.29) * 0.16
                )

                p1x = (bx * rot1_c - by * rot1_s) + wx + t * 0.09
                p1y = (bx * rot1_s + by * rot1_c) + wy - t * 0.06
                p2x = (bx * rot2_c - by * rot2_s) * 1.48 - wx * 0.85 - t * 0.07 + 7.3
                p2y = (bx * rot2_s + by * rot2_c) * 1.48 + wy * 0.85 + t * 0.08 - 4.1

                c1 = _voronoi_cpu(p1x, p1y, seed_cache_1, t * 0.95)
                c2 = _voronoi_cpu(p2x, p2y, seed_cache_2, t * 0.78)
                web = min(1.0, c1 * 0.70 + c2 * 0.46 + c1 * c2 * 0.42)
                a = round(web * alpha_scale)
                if a > 0:
                    mix_k = min(1.0, max(0.0, (web - 0.18) / 0.74))
                    r = round(deep_rgb[0] + (crest_rgb[0] - deep_rgb[0]) * mix_k)
                    g = round(deep_rgb[1] + (crest_rgb[1] - deep_rgb[1]) * mix_k)
                    b = round(deep_rgb[2] + (crest_rgb[2] - deep_rgb[2]) * mix_k)
                    low.set_at((gx, gy), (r, g, b, min(160, a)))
    finally:
        low.unlock()

    scaled = pygame.transform.smoothscale(low, (width, height))
    surface.blit(scaled, (0, 0))
