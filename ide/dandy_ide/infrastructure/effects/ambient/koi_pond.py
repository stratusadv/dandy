from dataclasses import dataclass
import math

import pygame


@dataclass(frozen=True)
class KoiPondPreset:
    count: int
    opacity: float
    speed: float


KOI_POND_PRESETS: dict[str, KoiPondPreset] = {
    'quiet': KoiPondPreset(count=2, opacity=0.40, speed=0.82),
    'pond': KoiPondPreset(count=4, opacity=0.46, speed=1.00),
    'lively': KoiPondPreset(count=7, opacity=0.50, speed=1.16),
}


def koi_pond_preset_for_level(level: str) -> KoiPondPreset | None:
    return KOI_POND_PRESETS.get(level.strip().lower())


KOI_POND_FRAGMENT_SHADER_SOURCE = """
#version 330 core
uniform vec2 u_resolution;
uniform float u_time;
uniform float u_scale;
uniform int u_is_light;
uniform int u_count;
uniform float u_opacity;
uniform float u_speed;

in vec2 v_pos;
out vec4 f_color;

float hash21(vec2 p) {
    p = fract(p * vec2(127.34, 456.21));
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

vec2 koi_path_point(int idx, float t, vec2 res) {
    float fi = float(idx);
    float s = 0.21 + 0.045 * mod(fi * 1.618, 1.0);
    float ph = fi * 1.93 + 0.45;
    float a = t * s + ph;
    float cx = 0.50 + 0.37 * sin(a + sin(a * 0.47 + fi) * 0.62);
    float cy = 0.50 + 0.36 * cos(a * 0.78 + fi * 1.37);
    return vec2(cx * res.x, cy * res.y);
}

// Smooth hydrodynamic koi half-width from snout (s=0) to tail peduncle (s=1)
float koi_half_width(float s) {
    if (s <= 0.0 || s >= 1.0) {
        return 0.0;
    }
    if (s < 0.26) {
        float u = pow(s / 0.26, 0.68);
        return 10.6 * sin(u * 1.5707963);
    }
    float v = (s - 0.26) / 0.74;
    return 10.6 * pow(max(0.0, 1.0 - v), 1.48) + 1.5 * (1.0 - v);
}

// Smooth continuous traveling spine wave + natural cornering curve
float koi_spine_bend(float s, float t, float fi, float turn_bend) {
    float swim_freq = 4.6 + mod(fi * 1.13, 1.1);
    float wave = sin(t * swim_freq - s * 4.5 + fi * 1.8) * (0.55 + 7.2 * s * s);
    float corner = turn_bend * s * s * 16.0;
    return wave + corner;
}

// Evaluate continuous body + veil fins mask in fish-local space (nose=+28, peduncle=-32, tail tip=-52)
void eval_koi_shape(
    vec2 local_p,
    float t,
    float fi,
    float turn_bend,
    bool include_dorsal,
    out float body_mask,
    out float fin_mask,
    out float dorsal_mask,
    out float s_out,
    out float ny_out,
    out float hw_out
) {
    float lx = local_p.x;
    float ly = local_p.y;
    if (lx > 36.0 || lx < -58.0 || abs(ly) > 38.0) {
        body_mask = 0.0;
        fin_mask = 0.0;
        dorsal_mask = 0.0;
        s_out = 0.0;
        ny_out = 0.0;
        hw_out = 0.0;
        return;
    }
    float s_raw = (28.0 - lx) / 60.0;
    float s_clamped = clamp(s_raw, 0.0, 1.38);
    float bend = koi_spine_bend(s_clamped, t, fi, turn_bend);
    float ny = ly - bend;
    s_out = clamp(s_raw, 0.0, 1.0);
    ny_out = ny;

    // 1. Sleek continuous sculpted body
    float hw = koi_half_width(s_raw);
    hw_out = hw;
    float end_cap = smoothstep(-0.02, 0.03, s_raw) * (1.0 - smoothstep(0.96, 1.03, s_raw));
    body_mask = (1.0 - smoothstep(hw - 1.15, hw + 0.95, abs(ny))) * end_cap;

    // 2. Broad sweeping fan-shaped pectoral fins at shoulders (rounded teardrop lobe, no clipped tips)
    float pec = 0.0;
    float sh_bend = koi_spine_bend(0.26, t, fi, turn_bend);
    float row_wave = sin(t * 3.8 + fi * 2.1) * 2.0;
    for (int side = -1; side <= 1; side += 2) {
        float fside = float(side);
        float p_side = (ly - sh_bend) * fside;
        if (p_side > 4.0 && p_side < 27.5) {
            float span = clamp((p_side - 5.5) / 21.0, 0.0, 1.0);
            float arch = sin(pow(span, 0.72) * 3.1415926);
            // Swept-back curved centerline + smooth leaf/fan chord tapering to a rounded tip
            float mid_x = 10.0 - span * 11.2 - span * span * 2.8 + row_wave * span;
            float half_chord = 0.8 + 5.3 * arch;
            float dx = lx - mid_x;
            float x_inside = 1.0 - smoothstep(half_chord - 1.35, half_chord + 1.15, abs(dx));
            float tip_fade = (1.0 - smoothstep(0.86, 1.0, span)) * smoothstep(0.0, 0.16, span);
            float rays = 0.90 + 0.10 * sin((dx / max(half_chord, 1.0)) * 6.5 + span * 2.2);
            pec = max(pec, x_inside * tip_fade * rays);
        }
    }

    // 3. Smaller swept rounded pelvic/ventral fins (tucked smoothly under mid-body)
    float pelv = 0.0;
    float pv_bend = koi_spine_bend(0.54, t, fi, turn_bend);
    for (int side = -1; side <= 1; side += 2) {
        float fside = float(side);
        float p_side = (ly - pv_bend) * fside;
        if (p_side > 2.0 && p_side < 15.0) {
            float span = clamp((p_side - 3.0) / 11.2, 0.0, 1.0);
            float arch = sin(pow(span, 0.74) * 3.1415926);
            float mid_x = -6.0 - span * 7.8;
            float half_chord = 0.5 + 3.1 * arch;
            float dx = lx - mid_x;
            float x_inside = 1.0 - smoothstep(half_chord - 1.1, half_chord + 1.0, abs(dx));
            float tip_fade = (1.0 - smoothstep(0.85, 1.0, span)) * smoothstep(0.0, 0.18, span);
            pelv = max(pelv, x_inside * tip_fade);
        }
    }

    // 4. Flowing forked gossamer veil caudal tail (s_raw in [0.96, 1.38]) with rounded swallowtail lobes
    float caudal = 0.0;
    if (s_raw > 0.94 && s_raw < 1.42) {
        float ts = (s_raw - 0.96) / 0.42;
        float tail_whip = sin(t * (4.6 + mod(fi * 1.13, 1.1)) - 5.2 + fi * 1.8) * ts * 4.4;
        float ty = ny - tail_whip;
        float spread = 1.7 + pow(max(0.0, ts), 0.78) * 13.8;
        float rel_y = abs(ty) / max(spread, 1.0);
        // Each lobe reaches slightly farther than the center notch and tapers roundly at outer edge
        float lobe_len = 0.68 + 0.34 * sin(clamp(rel_y, 0.0, 1.0) * 3.1415926 * 0.88);
        float outer = 1.0 - smoothstep(spread - 1.5, spread + 1.2, abs(ty));
        float tip_soft = (1.0 - smoothstep(lobe_len - 0.16, lobe_len + 0.04, ts)) * smoothstep(-0.04, 0.08, ts);
        float rays = 0.87 + 0.13 * sin((ty / max(spread, 1.0)) * 14.0);
        caudal = outer * tip_soft * rays;
    }

    // 5. Undulating translucent dorsal fin ribbon along the back ridge (s in [0.28, 0.74])
    dorsal_mask = 0.0;
    if (include_dorsal && s_raw > 0.28 && s_raw < 0.74) {
        float ds = (s_raw - 0.28) / 0.46;
        float dorsal_sway = sin(t * (4.6 + mod(fi * 1.13, 1.1)) - s_raw * 4.5 - 0.7 + fi * 1.8) * 2.2;
        float d_w = (1.3 + 2.1 * sin(ds * 3.1415926));
        dorsal_mask = (1.0 - smoothstep(d_w * 0.4, d_w + 0.9, abs(ny - dorsal_sway)))
                    * sin(ds * 3.1415926);
    }

    fin_mask = max(max(pec * 0.74, pelv * 0.56), caudal * 0.84);
}

void main() {
    if (u_count <= 0 || u_opacity <= 0.001) {
        discard;
    }
    float scale = max(0.5, u_scale);
    float t = u_time * u_speed;
    vec3 out_rgb = vec3(0.0);
    float out_a = 0.0;

    for (int i = 0; i < 7; i++) {
        if (i >= u_count) {
            break;
        }
        float fi = float(i);
        float fish_scale = (0.78 + 0.30 * mod(fi * 0.618, 1.0)) * scale;
        vec2 center = koi_path_point(i, t, u_resolution);

        // Quick bounding reject around the fish + wake ripples
        vec2 delta_center = v_pos - center;
        float koi_bound = 125.0 * fish_scale;
        if (dot(delta_center, delta_center) > koi_bound * koi_bound) {
            continue;
        }

        // Heading & smooth turning curvature from tangent samples
        vec2 p_ahead = koi_path_point(i, t + 0.06, u_resolution);
        vec2 p_behind = koi_path_point(i, t - 0.06, u_resolution);
        vec2 p_far = koi_path_point(i, t - 0.20, u_resolution);
        vec2 fwd = normalize(p_ahead - p_behind + vec2(0.0001, 0.0));
        vec2 right = vec2(-fwd.y, fwd.x);
        vec2 prev_fwd = normalize(p_behind - p_far + vec2(0.0001, 0.0));
        float turn_bend = clamp(dot(prev_fwd, right) * 2.4, -0.65, 0.65);

        // Soft concentric pond-surface wake ripples trailing gently behind the koi
        for (int r_idx = 0; r_idx < 2; r_idx++) {
            float rp = fract(t * 0.30 + fi * 0.31 + float(r_idx) * 0.5);
            vec2 r_center = koi_path_point(i, t - 0.35 - rp * 1.15, u_resolution);
            float r_rad = (12.0 + rp * 48.0) * fish_scale;
            float rd = abs(length(v_pos - r_center) - r_rad);
            float ring = (1.0 - smoothstep(0.0, 1.8 * scale, rd)) * (1.0 - rp) * (1.0 - rp) * 0.17;
            if (ring > 0.004) {
                vec3 r_col = (u_is_light != 0) ? vec3(0.16, 0.44, 0.58) : vec3(0.54, 0.84, 0.94);
                float ra = ring * u_opacity;
                out_rgb = mix(out_rgb, r_col, clamp(ra / max(out_a + ra, 0.001), 0.0, 1.0));
                out_a = max(out_a, ra);
            }
        }

        // Soft submerged pond-floor drop shadow offset down-right for 3D water depth
        vec2 sh_rel = (v_pos - (center + vec2(7.0, 9.0) * fish_scale)) / fish_scale;
        vec2 sh_local = vec2(dot(sh_rel, fwd), dot(sh_rel, right));
        if (sh_local.x <= 36.0 && sh_local.x >= -58.0 && abs(sh_local.y) <= 38.0) {
            float sh_body, sh_fin, sh_dors, sh_s, sh_ny, sh_hw;
            eval_koi_shape(
                sh_local, t, fi, turn_bend, false, sh_body, sh_fin, sh_dors, sh_s, sh_ny, sh_hw
            );
            float sh_mask = max(sh_body, sh_fin * 0.65);
            if (sh_mask > 0.01) {
                vec3 sh_col = (u_is_light != 0) ? vec3(0.10, 0.16, 0.22) : vec3(0.01, 0.04, 0.07);
                float sa = sh_mask * u_opacity * (u_is_light != 0 ? 0.34 : 0.48);
                out_rgb = mix(out_rgb, sh_col, clamp(sa / max(out_a + sa, 0.001), 0.0, 1.0));
                out_a = max(out_a, sa);
            }
        }

        // Fish-local coordinates
        vec2 rel = delta_center / fish_scale;
        vec2 local_p = vec2(dot(rel, fwd), dot(rel, right));
        if (local_p.x > 36.0 || local_p.x < -58.0 || abs(local_p.y) > 38.0) {
            continue;
        }
        float body_mask, fin_mask, dorsal_mask, s_pos, ny, hw;
        eval_koi_shape(
            local_p, t, fi, turn_bend, true, body_mask, fin_mask, dorsal_mask, s_pos, ny, hw
        );

        // Delicate whisker barbels at snout (lx ~ 26..33)
        float barbels = 0.0;
        if (local_p.x > 24.0 && local_p.x < 33.0) {
            float bx = (local_p.x - 24.5) / 8.0;
            float by = abs(ny) - (2.4 + bx * 4.4);
            barbels = (1.0 - smoothstep(0.0, 0.85, abs(by))) * (1.0 - smoothstep(0.75, 1.0, bx)) * 0.65;
        }

        float total_mask = max(max(body_mask, fin_mask), barbels);
        if (total_mask > 0.01) {
            // Organic 2D marbled koi coloration in continuous fish-local (s, ny) space
            int variety = i % 4;
            vec2 pat_uv = vec2(s_pos * 4.8 + fi * 3.1, ny * 0.14 + fi * 1.7);
            float n1 = value_noise(pat_uv);
            float n2 = value_noise(pat_uv * 2.1 + vec2(5.3, -2.9));
            float marble = n1 * 0.68 + n2 * 0.32;

            vec3 base_col;
            vec3 mark_col;
            if (variety == 0) {
                // Kohaku: luminous pearl-white with bold vermilion-red organic saddles
                base_col = vec3(0.96, 0.95, 0.91);
                mark_col = vec3(0.94, 0.32, 0.13);
                float patch_m = smoothstep(0.46, 0.56, marble);
                base_col = mix(base_col, mark_col, patch_m);
            } else if (variety == 1) {
                // Yamabuki Ogon: shimmering golden-amber koi
                base_col = vec3(0.96, 0.77, 0.24);
                mark_col = vec3(0.98, 0.56, 0.12);
                base_col = mix(base_col, mark_col, smoothstep(0.42, 0.68, marble) * 0.65);
            } else if (variety == 2) {
                // Showa / Sanke: warm ivory with vermilion patches & sumi-ink black accents
                base_col = vec3(0.94, 0.91, 0.85);
                vec3 red_p = vec3(0.90, 0.26, 0.14);
                vec3 sumi = vec3(0.11, 0.13, 0.17);
                float red_m = smoothstep(0.45, 0.56, marble);
                float ink_m = smoothstep(0.64, 0.72, value_noise(pat_uv * 1.6 + vec2(11.7, 4.2)));
                base_col = mix(base_col, red_p, red_m);
                base_col = mix(base_col, sumi, ink_m * 0.92);
            } else {
                // Tancho: snow-white koi with iconic crimson crown jewel on forehead
                base_col = vec3(0.95, 0.96, 0.98);
                float crown_d = length(vec2((s_pos - 0.14) * 52.0, ny));
                float crown = 1.0 - smoothstep(3.4, 4.6, crown_d);
                base_col = mix(base_col, vec3(0.92, 0.18, 0.14), crown);
            }

            // Cylindrical 3D dorsal shading: brighter back ridge, gently shaded flanks
            float flank_ratio = clamp(abs(ny) / max(hw, 1.0), 0.0, 1.0);
            float cyl_shade = 1.08 - 0.26 * flank_ratio * flank_ratio;
            vec3 koi_rgb = clamp(base_col * cyl_shade, 0.0, 1.0);

            // Tiny glossy dark eyes on both sides of the head
            float eye_d = length(vec2(local_p.x - 21.0, abs(ny) - 5.2));
            float eye_mask = 1.0 - smoothstep(1.0, 1.75, eye_d);
            koi_rgb = mix(koi_rgb, vec3(0.06, 0.07, 0.09), eye_mask * body_mask * 0.92);

            // Gossamer translucent fins & undulating dorsal ridge highlight
            vec3 fin_rgb = (variety == 1) ? vec3(0.99, 0.86, 0.50) : vec3(0.94, 0.95, 0.97);
            vec3 final_koi = mix(fin_rgb, koi_rgb, body_mask);
            final_koi = mix(final_koi, fin_rgb, dorsal_mask * body_mask * 0.34);

            if (u_is_light != 0) {
                final_koi = mix(final_koi, final_koi * 0.84, 0.24);
            }

            float alpha_weight = (body_mask > 0.35) ? 1.12 : 0.72;
            float fa = total_mask * u_opacity * alpha_weight;
            out_rgb = mix(out_rgb, final_koi, clamp(fa / max(out_a + fa, 0.001), 0.0, 1.0));
            out_a = max(out_a, fa);
        }
    }

    if (out_a <= 0.005) {
        discard;
    }
    f_color = vec4(out_rgb, clamp(out_a, 0.0, 0.80));
}
"""


def _koi_path_point_cpu(
    fish_index: int, elapsed_seconds: float, viewport_size: tuple[int, int]
) -> tuple[float, float]:
    speed_factor = 0.21 + 0.045 * ((fish_index * 1.618) % 1.0)
    phase = fish_index * 1.93 + 0.45
    angle = elapsed_seconds * speed_factor + phase
    cx = 0.50 + 0.37 * math.sin(angle + math.sin(angle * 0.47 + fish_index) * 0.62)
    cy = 0.50 + 0.36 * math.cos(angle * 0.78 + fish_index * 1.37)
    return (cx * float(viewport_size[0]), cy * float(viewport_size[1]))


def _koi_half_width_cpu(s: float) -> float:
    if s <= 0.0 or s >= 1.0:
        return 0.0
    if s < 0.26:
        return 10.6 * math.sin(((s / 0.26) ** 0.68) * (math.pi * 0.5))
    v = (s - 0.26) / 0.74
    return 10.6 * (max(0.0, 1.0 - v) ** 1.48) + 1.5 * (1.0 - v)


def _koi_spine_bend_cpu(
    spine_fraction: float, elapsed_seconds: float, fish_index: int, turn_bend: float
) -> float:
    swim_freq = 4.6 + ((fish_index * 1.13) % 1.1)
    wave = math.sin(elapsed_seconds * swim_freq - spine_fraction * 4.5 + fish_index * 1.8) * (
        0.55 + 7.2 * spine_fraction * spine_fraction
    )
    return wave + turn_bend * spine_fraction * spine_fraction * 16.0


def koi_pond_bounds(
    *, level: str, time_seconds: float, resolution: tuple[int, int], scale: float = 1.0
) -> pygame.Rect | None:
    """Compute tight screen-space bounds covering all active koi fish and wake ripples."""
    preset = koi_pond_preset_for_level(level)
    if preset is None or preset.count <= 0:
        return None
    width, height = resolution
    if width <= 0 or height <= 0:
        return None
    resolved_scale = max(0.5, float(scale))
    elapsed = time_seconds * preset.speed
    min_x = float(width)
    min_y = float(height)
    max_x = 0.0
    max_y = 0.0
    for fish_index in range(preset.count):
        fish_scale = (0.78 + 0.30 * ((fish_index * 0.618) % 1.0)) * resolved_scale
        pad = 128.0 * fish_scale
        center_x, center_y = _koi_path_point_cpu(fish_index, elapsed, resolution)
        min_x = min(min_x, center_x - pad)
        max_x = max(max_x, center_x + pad)
        min_y = min(min_y, center_y - pad)
        max_y = max(max_y, center_y + pad)
    left = max(0, math.floor(min_x))
    top = max(0, math.floor(min_y))
    right = min(width, math.ceil(max_x))
    bottom = min(height, math.ceil(max_y))
    if right <= left or bottom <= top:
        return None
    return pygame.Rect(left, top, right - left, bottom - top)


_CPU_KOI_OVERLAY_SCRATCH: tuple[tuple[int, int], pygame.Surface] | None = None


def _scratch_koi_overlay(size: tuple[int, int]) -> pygame.Surface:
    global _CPU_KOI_OVERLAY_SCRATCH  # noqa: PLW0603
    if _CPU_KOI_OVERLAY_SCRATCH is not None and _CPU_KOI_OVERLAY_SCRATCH[0] == size:
        surface = _CPU_KOI_OVERLAY_SCRATCH[1]
        surface.fill((0, 0, 0, 0))
        return surface
    surface = pygame.Surface(size, pygame.SRCALPHA)
    _CPU_KOI_OVERLAY_SCRATCH = (size, surface)
    return surface


def render_koi_pond_cpu(
    surface: pygame.Surface,
    *,
    level: str,
    time_seconds: float,
    scale: float = 1.0,
    light_mode: bool = False,
) -> None:
    """Smooth continuous curved silhouette Koi Pond CPU renderer matching the GLSL shader."""
    preset = koi_pond_preset_for_level(level)
    if preset is None:
        return
    size = surface.get_size()
    if size[0] <= 0 or size[1] <= 0:
        return
    s = max(0.5, float(scale))
    t = time_seconds * preset.speed
    overlay = _scratch_koi_overlay(size)
    ripple_rgb = (42, 112, 148) if light_mode else (138, 214, 240)

    for i in range(preset.count):
        fish_scale = (0.78 + 0.30 * ((i * 0.618) % 1.0)) * s
        cx, cy = _koi_path_point_cpu(i, t, size)

        for r_idx in range(2):
            rp = (t * 0.30 + i * 0.31 + r_idx * 0.5) % 1.0
            rx, ry = _koi_path_point_cpu(i, t - 0.35 - rp * 1.15, size)
            rad = max(3, round((10.0 + rp * 44.0) * fish_scale))
            ra = max(6, round(255.0 * (1.0 - rp) * (1.0 - rp) * 0.32 * preset.opacity))
            pygame.draw.circle(
                overlay, (*ripple_rgb, ra), (round(rx), round(ry)), rad, max(1, round(1.2 * s))
            )

        ax, ay = _koi_path_point_cpu(i, t + 0.06, size)
        bx, by = _koi_path_point_cpu(i, t - 0.06, size)
        fx0, fy0 = _koi_path_point_cpu(i, t - 0.20, size)
        dx, dy = ax - bx, ay - by
        dlen = math.hypot(dx, dy)
        fwd_x, fwd_y = (dx / dlen, dy / dlen) if dlen > 1e-4 else (1.0, 0.0)
        right_x, right_y = -fwd_y, fwd_x
        pdx, pdy = bx - fx0, by - fy0
        plen = math.hypot(pdx, pdy)
        pfwd_x, pfwd_y = (pdx / plen, pdy / plen) if plen > 1e-4 else (fwd_x, fwd_y)
        turn_bend = max(-0.65, min(0.65, (pfwd_x * right_x + pfwd_y * right_y) * 2.4))

        def _world(
            lx: float,
            ly: float,
            ox: float = 0.0,
            oy: float = 0.0,
            *,
            _cx: float = cx,
            _cy: float = cy,
            _fwd_x: float = fwd_x,
            _fwd_y: float = fwd_y,
            _right_x: float = right_x,
            _right_y: float = right_y,
            _scale: float = fish_scale,
        ) -> tuple[int, int]:
            wx = _cx + ox + (lx * _fwd_x + ly * _right_x) * _scale
            wy = _cy + oy + (lx * _fwd_y + ly * _right_y) * _scale
            return (round(wx), round(wy))

        stations = 22
        left_pts: list[tuple[int, int]] = []
        right_pts: list[tuple[int, int]] = []
        sh_left: list[tuple[int, int]] = []
        sh_right: list[tuple[int, int]] = []
        sh_ox, sh_oy = 7.0 * fish_scale, 9.0 * fish_scale

        for k in range(stations + 1):
            frac = k / float(stations)
            lx = 28.0 - frac * 60.0
            bend = _koi_spine_bend_cpu(frac, t, i, turn_bend)
            hw = _koi_half_width_cpu(frac)
            left_pts.append(_world(lx, bend + hw))
            right_pts.append(_world(lx, bend - hw))
            sh_left.append(_world(lx, bend + hw, sh_ox, sh_oy))
            sh_right.append(_world(lx, bend - hw, sh_ox, sh_oy))

        body_poly = left_pts + list(reversed(right_pts))
        shadow_poly = sh_left + list(reversed(sh_right))

        tail_whip = math.sin(t * (4.6 + ((i * 1.13) % 1.1)) - 5.2 + i * 1.8) * 4.2
        tail_base_bend = _koi_spine_bend_cpu(1.0, t, i, turn_bend)
        tail_tip_bend = _koi_spine_bend_cpu(1.36, t, i, turn_bend) + tail_whip
        tail_poly = [
            _world(-30.0, tail_base_bend + 2.0),
            _world(-42.0, tail_tip_bend + 11.5),
            _world(-52.0, tail_tip_bend + 14.5),
            _world(-45.5, tail_tip_bend + 2.2),
            _world(-43.0, tail_tip_bend),
            _world(-45.5, tail_tip_bend - 2.2),
            _world(-52.0, tail_tip_bend - 14.5),
            _world(-42.0, tail_tip_bend - 11.5),
            _world(-30.0, tail_base_bend - 2.0),
        ]

        sh_bend = _koi_spine_bend_cpu(0.26, t, i, turn_bend)
        pv_bend = _koi_spine_bend_cpu(0.54, t, i, turn_bend)
        row_wave = math.sin(t * 3.8 + i * 2.1) * 1.8
        pec_polys: list[list[tuple[int, int]]] = []
        pelv_polys: list[list[tuple[int, int]]] = []
        for side in (-1.0, 1.0):
            pec_polys.append(
                [
                    _world(14.0, sh_bend + side * 7.5),
                    _world(8.0 + row_wave * 0.5, sh_bend + side * 19.5),
                    _world(-0.5 + row_wave, sh_bend + side * 26.5),
                    _world(-8.5 + row_wave * 0.6, sh_bend + side * 21.0),
                    _world(4.0, sh_bend + side * 7.0),
                ]
            )
            pelv_polys.append(
                [
                    _world(-3.0, pv_bend + side * 4.5),
                    _world(-9.0, pv_bend + side * 13.5),
                    _world(-15.5, pv_bend + side * 11.0),
                    _world(-9.0, pv_bend + side * 4.0),
                ]
            )

        variety = i % 4
        if variety == 0:
            body_rgb = (245, 242, 232)
            mark_rgb = (240, 82, 34)
            fin_rgb = (242, 244, 248)
        elif variety == 1:
            body_rgb = (246, 198, 62)
            mark_rgb = (244, 146, 30)
            fin_rgb = (252, 222, 132)
        elif variety == 2:
            body_rgb = (240, 232, 218)
            mark_rgb = (232, 68, 36)
            fin_rgb = (238, 240, 245)
        else:
            body_rgb = (244, 246, 250)
            mark_rgb = (234, 46, 36)
            fin_rgb = (246, 248, 252)

        body_a = min(210, max(50, round(255.0 * preset.opacity * 1.12)))
        fin_a = max(30, round(body_a * 0.60))
        sh_a = max(18, round(255.0 * preset.opacity * (0.28 if light_mode else 0.42)))
        sh_rgb = (24, 38, 52) if light_mode else (4, 12, 20)

        pygame.draw.polygon(overlay, (*sh_rgb, sh_a), shadow_poly)

        for poly in (*pec_polys, *pelv_polys, tail_poly):
            pygame.draw.polygon(overlay, (*fin_rgb, fin_a), poly)

        pygame.draw.polygon(overlay, (*body_rgb, body_a), body_poly)

        if variety == 3:
            crown_bend = _koi_spine_bend_cpu(0.14, t, i, turn_bend)
            pygame.draw.circle(
                overlay,
                (*mark_rgb, min(225, body_a + 10)),
                _world(28.0 - 0.14 * 60.0, crown_bend),
                max(2, round(4.0 * fish_scale)),
            )
        else:
            patches = ((0.14, 0.36), (0.50, 0.72)) if variety != 1 else ((0.18, 0.56),)
            for p_start, p_end in patches:
                p_left: list[tuple[int, int]] = []
                p_right: list[tuple[int, int]] = []
                for step in range(7):
                    frac = p_start + (p_end - p_start) * (step / 6.0)
                    lx = 28.0 - frac * 60.0
                    bend = _koi_spine_bend_cpu(frac, t, i, turn_bend)
                    hw = _koi_half_width_cpu(frac) * 0.86
                    p_left.append(_world(lx, bend + hw))
                    p_right.append(_world(lx, bend - hw))
                pygame.draw.polygon(overlay, (*mark_rgb, body_a), p_left + list(reversed(p_right)))
            if variety == 2:
                ink_bend = _koi_spine_bend_cpu(0.42, t, i, turn_bend)
                pygame.draw.circle(
                    overlay,
                    (28, 34, 44, body_a),
                    _world(28.0 - 0.42 * 60.0, ink_bend + 2.0),
                    max(2, round(4.6 * fish_scale)),
                )

        dorsal_pts: list[tuple[int, int]] = []
        for k in range(8):
            frac = 0.28 + 0.46 * (k / 7.0)
            lx = 28.0 - frac * 60.0
            bend = _koi_spine_bend_cpu(frac, t, i, turn_bend)
            d_sway = math.sin(t * (4.6 + ((i * 1.13) % 1.1)) - frac * 4.5 - 0.7 + i * 1.8) * 2.0
            dorsal_pts.append(_world(lx, bend + d_sway))
        pygame.draw.lines(
            overlay,
            (*fin_rgb, max(35, round(body_a * 0.55))),
            False,
            dorsal_pts,
            max(2, round(2.4 * fish_scale)),
        )

        eye_bend = _koi_spine_bend_cpu(0.115, t, i, turn_bend)
        eye_r = max(1, round(1.5 * fish_scale))
        for side in (-1.0, 1.0):
            pygame.draw.circle(
                overlay,
                (16, 18, 24, min(230, body_a + 25)),
                _world(21.0, eye_bend + side * 5.0),
                eye_r,
            )
            pygame.draw.line(
                overlay,
                (*body_rgb, fin_a),
                _world(25.0, eye_bend + side * 2.4),
                _world(31.5, eye_bend + side * 6.2),
                max(1, round(1.0 * s)),
            )

    surface.blit(overlay, (0, 0))
