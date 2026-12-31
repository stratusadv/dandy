from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import math
from typing import TYPE_CHECKING

import pygame

if TYPE_CHECKING:
    from dandy_ide.application.ide_service import IdeService


@dataclass(frozen=True)
class RetroNeonPreset:
    mode: int
    intensity: float
    speed: float


RETRO_NEON_PRESETS: dict[str, RetroNeonPreset] = {
    'arcade': RetroNeonPreset(mode=1, intensity=0.52, speed=0.78),
    'outrun': RetroNeonPreset(mode=2, intensity=0.76, speed=1.18),
    'cyberpunk': RetroNeonPreset(mode=3, intensity=0.92, speed=1.55),
}


def retro_neon_preset_for_level(level: str) -> RetroNeonPreset | None:
    return RETRO_NEON_PRESETS.get(level.strip().lower())


def resolve_retro_neon_focus_rect(
    rects: Mapping[str, object] | None, ide: IdeService
) -> pygame.Rect | None:
    """Return the active modal or focused panel rect for the chasing neon laser border."""
    if not rects:
        return None
    for key in (
        'palette',
        'repo_search',
        'question_inspector',
        'tension_inspector',
        'deviation_inspector',
        'settings',
        'keymap',
        'project_dropdown',
        'branch_dropdown',
        'connection_dropdown',
        'system_dropdown',
    ):
        node = rects.get(key)
        if isinstance(node, Mapping):
            modal_rect = node.get('rect')
            if (
                isinstance(modal_rect, pygame.Rect)
                and modal_rect.width > 12
                and modal_rect.height > 12
            ):
                return modal_rect
        elif isinstance(node, pygame.Rect) and node.width > 12 and node.height > 12:
            return node

    panels = rects.get('panels')
    if isinstance(panels, Mapping):
        active_panel = ide.workspace.active_panel
        panel_rect = panels.get(active_panel)
        if isinstance(panel_rect, pygame.Rect) and panel_rect.width > 12 and panel_rect.height > 12:
            return panel_rect
    return None


RETRO_NEON_FRAGMENT_SHADER_SOURCE = """
#version 330 core
uniform vec2 u_resolution;
uniform float u_time;
uniform float u_scale;
uniform int u_is_light;
uniform float u_intensity;
uniform float u_speed;
uniform int u_mode;
uniform vec4 u_focus_rect;

in vec2 v_pos;
out vec4 f_color;

float hash11(float p) {
    p = fract(p * 0.1031);
    p *= p + 33.33;
    p *= p + p;
    return fract(p);
}

float hash21(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}

// Piecewise-linear faceted synthwave mountain silhouette framing the central sun canyon
float mountain_ridge(float nx, float freq, float seed) {
    float x = nx * freq + seed;
    float i = floor(x);
    float f = fract(x);
    float h0 = hash11(i + seed * 13.7);
    float h1 = hash11(i + 1.0 + seed * 13.7);
    // Sharp triangular peaks with subtle sub-facets
    float tri = mix(h0, h1, f);
    float sub = abs(fract(x * 2.0) - 0.5) * 0.28;
    // Carve an iconic racing canyon valley down the center (nx ~ 0) so the sunset shines through
    float canyon = smoothstep(0.06, 0.34, abs(nx));
    float flank = 0.25 + 0.75 * canyon;
    return (0.04 + (tri * 0.85 + sub) * 0.145) * flank;
}

// Cyberpunk megacity skyline towers rising near the horizon flanks
float city_skyline(float nx, out float bldg_id, out float bldg_u) {
    float cols = 38.0;
    float cx = (nx + 0.5) * cols;
    bldg_id = floor(cx);
    bldg_u = fract(cx);
    float rnd = hash11(bldg_id * 17.3 + 4.1);
    float rnd2 = hash11(bldg_id * 31.7 + 9.2);
    // Leave a clear corridor in the dead center for the sun/highway horizon
    float canyon = smoothstep(0.07, 0.20, abs(nx));
    float has_tower = step(0.32, rnd) * canyon;
    float h = (0.028 + pow(rnd2, 1.35) * 0.105) * has_tower;
    // Slight rooftop antenna spire on taller towers
    if (rnd2 > 0.72 && abs(bldg_u - 0.5) < 0.08 && has_tower > 0.5) {
        h += 0.022;
    }
    return h;
}

void main() {
    if (u_intensity <= 0.001 || u_mode <= 0) {
        discard;
    }
    vec2 res = max(u_resolution, vec2(1.0));
    float scale = max(0.5, u_scale);
    vec2 uv = v_pos / res;
    float aspect = res.x / res.y;
    float t = u_time * u_speed;

    // Signature synthwave / cyberpunk palettes (adapted cleanly for Dark and Light themes)
    vec3 col_magenta = (u_is_light != 0) ? vec3(0.84, 0.08, 0.52) : vec3(1.00, 0.14, 0.68);
    vec3 col_cyan    = (u_is_light != 0) ? vec3(0.02, 0.58, 0.76) : vec3(0.08, 0.94, 1.00);
    vec3 col_violet  = (u_is_light != 0) ? vec3(0.46, 0.14, 0.78) : vec3(0.56, 0.16, 1.00);
    vec3 col_gold    = (u_is_light != 0) ? vec3(0.95, 0.52, 0.06) : vec3(1.00, 0.84, 0.24);
    vec3 col_coral   = (u_is_light != 0) ? vec3(0.92, 0.22, 0.30) : vec3(1.00, 0.34, 0.36);

    float horizon_y = 0.625;
    float nx = uv.x - 0.5;
    vec3 neon_rgb = vec3(0.0);
    float neon_a = 0.0;

    // -----------------------------------------------------------------------
    // 1. Atmospheric twilight horizon glow + upper starfield & cruising comets
    // -----------------------------------------------------------------------
    float dist_h = abs(uv.y - horizon_y);
    float horiz_glow = exp(-dist_h * 11.0);
    vec3 horiz_col = (u_mode == 3)
        ? mix(col_magenta, col_cyan, 0.35 + 0.25 * sin(uv.x * 4.0 + t * 0.4))
        : mix(col_magenta, col_violet, smoothstep(0.0, 0.26, abs(nx)));
    float bg_glow_a = horiz_glow * (0.17 + 0.07 * float(u_mode == 3)) * u_intensity;
    neon_rgb += horiz_col * bg_glow_a;
    neon_a = max(neon_a, bg_glow_a);

    if (uv.y < horizon_y) {
        // Twinkling upper twilight starfield (subtle pinpoint stars so code stays clean)
        vec2 star_cell = floor(v_pos / (52.0 * scale));
        vec2 star_f = fract(v_pos / (52.0 * scale));
        float s_rnd = hash21(star_cell);
        if (s_rnd > 0.76) {
            vec2 s_pos = vec2(hash21(star_cell + 19.3), hash21(star_cell + 41.7)) * 0.65 + 0.175;
            float sd = length((star_f - s_pos) * 52.0);
            float twinkle = 0.45 + 0.55 * sin(t * (1.8 + 3.2 * s_rnd) + s_rnd * 42.0);
            float star_core = exp(-sd * sd * 0.55) * twinkle * smoothstep(horizon_y, 0.10, uv.y);
            vec3 star_col = (s_rnd > 0.90) ? col_cyan : ((s_rnd > 0.83) ? col_magenta : vec3(0.95, 0.96, 1.0));
            float sa = star_core * 0.42 * u_intensity;
            neon_rgb += star_col * sa;
            neon_a = max(neon_a, sa);
        }

        // Occasional sleek sky light-cycle comets cruising across the upper sky
        if (u_mode >= 2) {
            for (int c_i = 0; c_i < 2; c_i++) {
                float fi = float(c_i);
                float cy = (0.14 + 0.22 * fi) * res.y + sin(t * 0.25 + fi * 3.1) * 14.0 * scale;
                float dir = (c_i == 0) ? 1.0 : -1.0;
                float cycle = fract(t * (0.085 + 0.03 * fi) + fi * 0.47);
                float head_x = (dir > 0.0) ? mix(-0.18, 1.25, cycle) * res.x : mix(1.18, -0.25, cycle) * res.x;
                float trail_len = (110.0 + 45.0 * fi) * scale;
                float dx_behind = (head_x - v_pos.x) * dir;
                float dy_c = abs(v_pos.y - cy);
                if (dx_behind >= -4.0 * scale && dx_behind <= trail_len && dy_c < 8.0 * scale) {
                    float along = 1.0 - smoothstep(0.0, trail_len, max(0.0, dx_behind));
                    float tip = smoothstep(-4.0 * scale, 1.5 * scale, dx_behind);
                    float core = exp(-dy_c * dy_c / max(1.0, 2.2 * scale * scale)) * along * along * tip;
                    float head_flare = exp(-length(v_pos - vec2(head_x, cy)) / (5.5 * scale));
                    vec3 c_col = (c_i == 0) ? col_cyan : col_magenta;
                    float ca = (core * 0.52 + head_flare * 0.58) * u_intensity;
                    neon_rgb += mix(c_col, vec3(1.0), head_flare * 0.6) * ca;
                    neon_a = max(neon_a, ca);
                }
            }
        }

        // -------------------------------------------------------------------
        // 2. Iconic Sliced Outrun Sunset Sun
        // -------------------------------------------------------------------
        vec2 sun_center = vec2(0.5, horizon_y - 0.105);
        float sun_r = 0.165;
        vec2 sun_d = vec2((uv.x - sun_center.x) * aspect, uv.y - sun_center.y);
        float sun_dist = length(sun_d);

        // Soft solar atmospheric halo behind the sun
        float sun_halo = exp(-max(0.0, sun_dist - sun_r * 0.85) * 9.5) * 0.34 * u_intensity;
        vec3 halo_col = (u_mode == 3) ? mix(col_magenta, col_coral, 0.5) : mix(col_coral, col_magenta, 0.6);
        neon_rgb += halo_col * sun_halo;
        neon_a = max(neon_a, sun_halo * 0.85);

        if (sun_dist < sun_r + 0.012) {
            float sun_edge = 1.0 - smoothstep(sun_r - 0.004, sun_r + 0.004, sun_dist);
            float sy = clamp((uv.y - (sun_center.y - sun_r)) / (2.0 * sun_r), 0.0, 1.0);
            // Molten gold -> hot tangerine -> neon rose-magenta
            vec3 sun_col = mix(col_gold, col_coral, smoothstep(0.12, 0.62, sy));
            sun_col = mix(sun_col, col_magenta, smoothstep(0.58, 0.96, sy));

            // Classic retro horizontal scan-slices widening toward the bottom of the sun
            float slice_mask = 1.0;
            if (sy > 0.38) {
                float s_norm = (sy - 0.38) / 0.62;
                float scroll = (u_mode >= 2) ? fract(t * 0.18) : 0.0;
                float stripe_phase = fract(s_norm * 7.5 - scroll);
                float gap_width = 0.08 + s_norm * 0.44;
                slice_mask = smoothstep(gap_width - 0.04, gap_width + 0.04, stripe_phase);
            }
            float sun_strength = (u_mode == 1) ? 0.34 : ((u_mode == 2) ? 0.56 : 0.48);
            float sa = sun_edge * slice_mask * sun_strength * u_intensity;
            neon_rgb += sun_col * sa;
            neon_a = max(neon_a, sa);
        }

        // -------------------------------------------------------------------
        // 3. Layered Wireframe Synthwave Mountains (+ Cyberpunk Skyline)
        // -------------------------------------------------------------------
        float y_above = horizon_y - uv.y;
        if (y_above < 0.24) {
            float h_far = mountain_ridge(nx, 7.5, 2.3);
            float h_near = mountain_ridge(nx, 11.0, 8.7) * 0.78;

            // Subtle dark-violet mountain mass veil + glowing electric ridgeline
            float far_edge = abs(y_above - h_far);
            float near_edge = abs(y_above - h_near);
            float px_y = 1.0 / res.y;

            if (y_above < h_far) {
                // Subtle diagonal wireframe triangulation on far peaks
                float mesh_a = abs(fract((nx * 24.0 + y_above * 28.0)) - 0.5);
                float mesh_b = abs(fract((nx * 24.0 - y_above * 28.0)) - 0.5);
                float wire = (1.0 - smoothstep(0.0, 0.055, min(mesh_a, mesh_b))) * 0.22;
                float fill_a = 0.10 * u_intensity;
                neon_rgb += (col_violet * (fill_a + wire * 0.42 * u_intensity));
                neon_a = max(neon_a, fill_a + wire * 0.35 * u_intensity);
            }
            float far_rim = exp(-far_edge / (2.4 * px_y * scale)) * 0.62 * u_intensity;
            neon_rgb += col_magenta * far_rim;
            neon_a = max(neon_a, far_rim * 0.85);

            if (y_above < h_near) {
                float mesh_n = abs(fract((nx * 32.0 + y_above * 38.0)) - 0.5);
                float wire_n = (1.0 - smoothstep(0.0, 0.05, mesh_n)) * 0.24;
                neon_rgb += col_cyan * wire_n * 0.32 * u_intensity;
                neon_a = max(neon_a, wire_n * 0.28 * u_intensity);
            }
            float near_rim = exp(-near_edge / (2.0 * px_y * scale)) * 0.72 * u_intensity;
            neon_rgb += col_cyan * near_rim;
            neon_a = max(neon_a, near_rim * 0.85);

            // Cyberpunk Mode: Neo-Tokyo Skyline Towers & Neon Window Grids
            if (u_mode == 3 && y_above < 0.18) {
                float b_id, b_u;
                float city_h = city_skyline(nx, b_id, b_u);
                if (city_h > 0.005 && y_above < city_h) {
                    float roof_rim = exp(-abs(y_above - city_h) / (1.8 * px_y * scale));
                    float side_rim = exp(-min(b_u, 1.0 - b_u) * 26.0);
                    // Tiny glowing neon windows in tower grid
                    float win_x = fract(b_u * 4.0);
                    float win_y = fract(y_above * 190.0);
                    float win_cell = hash21(vec2(b_id * 5.0 + floor(b_u * 4.0), floor(y_above * 190.0)));
                    float win_on = step(0.62, win_cell)
                        * step(0.24, win_x) * step(win_x, 0.76)
                        * step(0.28, win_y) * step(win_y, 0.72);
                    vec3 win_col = (win_cell > 0.86) ? col_gold : ((win_cell > 0.74) ? col_magenta : col_cyan);
                    float tower_edge = max(roof_rim * 0.65, side_rim * 0.38);
                    float wa = (tower_edge * 0.52 + win_on * 0.46) * u_intensity;
                    neon_rgb += mix(col_cyan, win_col, win_on) * wa;
                    neon_a = max(neon_a, wa * 0.9);
                }
            }
        }
    }

    // -----------------------------------------------------------------------
    // 4. Infinite 3D Perspective Synthwave Neon Racer Highway & Grid
    // -----------------------------------------------------------------------
    if (uv.y >= horizon_y) {
        float dy = (uv.y - horizon_y) / max(0.001, 1.0 - horizon_y);
        float z = 1.0 / (dy + 0.036);
        float road_x = nx * aspect * z * 1.95;
        float road_z = z * 0.92 - t * 2.2;

        // Analytical screen-space anti-aliasing via fwidth so the horizon never moires
        vec2 grid_p = vec2(road_x, road_z);
        vec2 fw = max(fwidth(grid_p), vec2(0.004));
        vec2 dist_line = abs(fract(grid_p - 0.5) - 0.5) / fw;
        float line_x = 1.0 - smoothstep(0.0, 1.45 * scale, dist_line.x);
        float line_z = 1.0 - smoothstep(0.0, 1.45 * scale, dist_line.y);
        // Soft neon tube bloom around grid lines
        float bloom_x = exp(-dist_line.x * 0.24) * 0.34;
        float bloom_z = exp(-dist_line.y * 0.24) * 0.34;

        float fog = smoothstep(0.0, 0.14, dy) * (1.0 - 0.18 * dy);
        float grid_core = max(line_x, line_z) * fog;
        float grid_bloom = max(bloom_x, bloom_z) * fog;

        // Center Outrun Highway Lane Rails (|road_x| ~ 1.5) & Rushing Speed Chevrons
        float rail_dist = abs(abs(road_x) - 1.5) / max(fw.x, 0.01);
        float rail_core = (1.0 - smoothstep(0.0, 2.2 * scale, rail_dist)) * fog;
        float rail_bloom = exp(-rail_dist * 0.18) * 0.45 * fog;

        // Rushing speed-boost chevrons down the center racing lane
        float chev = 0.0;
        if (abs(road_x) < 1.25 && u_mode >= 2) {
            float cz = fract(z * 0.55 - t * 2.4 + abs(road_x) * 0.42);
            float chev_band = (1.0 - smoothstep(0.0, 0.09, abs(cz - 0.5)))
                            * (1.0 - smoothstep(0.55, 1.15, abs(road_x)));
            chev = chev_band * fog * 0.48;
        }

        // Autonomous Tron / Outrun Light-Cycle Racer Trails streaking along highway lanes!
        vec3 racer_rgb = vec3(0.0);
        float racer_a = 0.0;
        if (u_mode >= 2) {
            int racer_count = (u_mode == 3) ? 4 : 3;
            for (int r_i = 0; r_i < 4; r_i++) {
                if (r_i >= racer_count) {
                    break;
                }
                float fr = float(r_i);
                float lane_x = (r_i == 0) ? -0.72 : ((r_i == 1) ? 0.72 : ((r_i == 2) ? -2.45 : 2.45));
                float r_speed = 0.38 + 0.16 * mod(fr * 1.37, 1.0);
                float r_prog = fract(t * r_speed + fr * 0.29);
                // Perspective z-position rushing toward the viewer (from far z=18 to near z=1.2)
                float head_z = mix(17.0, 1.1, pow(r_prog, 1.35));
                float dz_behind = z - head_z;
                float trail_z = 4.2;
                if (dz_behind >= -0.25 && dz_behind <= trail_z) {
                    float lx_d = abs(road_x - lane_x);
                    if (lx_d < 0.85) {
                        float along = 1.0 - smoothstep(0.0, trail_z, max(0.0, dz_behind));
                        float tip = smoothstep(-0.25, 0.10, dz_behind);
                        float beam = exp(-lx_d * lx_d * 28.0) * along * along * tip;
                        float core_wire = exp(-lx_d * lx_d * 140.0) * along * tip;
                        float flare = exp(-length(vec2(lx_d * 3.8, dz_behind * 1.6)) * 2.6);
                        vec3 r_col = (r_i % 2 == 0) ? col_cyan : ((r_i == 3) ? col_gold : col_magenta);
                        float ra = (beam * 0.78 + core_wire * 0.55 + flare * 0.95) * fog * u_intensity;
                        racer_rgb += mix(r_col, vec3(1.0), clamp(flare * 0.72 + core_wire * 0.45, 0.0, 1.0)) * ra;
                        racer_a = max(racer_a, ra);
                    }
                }
            }
        }

        // Color blend: magenta-violet outer synth grid, electric cyan highway rails & chevrons
        vec3 grid_col = (u_mode == 3)
            ? mix(col_cyan, col_magenta, smoothstep(0.8, 3.2, abs(road_x)))
            : mix(col_magenta, col_violet, smoothstep(1.5, 5.0, abs(road_x)));
        vec3 rail_col = (u_mode == 3) ? col_magenta : col_cyan;

        float ga = (grid_core * 0.62 + grid_bloom * 0.36) * u_intensity;
        float ra_rail = (rail_core * 0.78 + rail_bloom * 0.42 + chev) * u_intensity;
        neon_rgb += grid_col * ga + rail_col * ra_rail + racer_rgb;
        neon_a = max(neon_a, max(max(ga, ra_rail), racer_a));

        // Subtle reflective sunset shimmer down the center highway corridor
        float road_reflect = exp(-abs(nx) * 9.5) * exp(-dy * 4.5) * 0.24 * u_intensity;
        neon_rgb += mix(col_coral, col_magenta, dy) * road_reflect;
        neon_a = max(neon_a, road_reflect);
    }

    // Crisp luminous horizon laser beam
    float horizon_beam = exp(-dist_h * res.y / (2.2 * scale)) * 0.85 * u_intensity;
    vec3 beam_col = mix(col_magenta, col_cyan, 0.35 + 0.35 * sin(uv.x * 6.28318 - t * 1.4));
    neon_rgb += mix(beam_col, vec3(1.0), 0.35) * horizon_beam;
    neon_a = max(neon_a, horizon_beam * 0.85);

    // -----------------------------------------------------------------------
    // 5. Interactive Focused-Panel Chasing Dual-Beam Neon Laser Perimeter
    // -----------------------------------------------------------------------
    if (u_focus_rect.z > 12.0 && u_focus_rect.w > 12.0) {
        vec2 f_min = max(u_focus_rect.xy, vec2(1.0 * scale));
        vec2 f_max = min(u_focus_rect.xy + u_focus_rect.zw, res - vec2(1.0 * scale));
        vec2 f_size = max(f_max - f_min, vec2(1.0));
        vec2 f_center = f_min + f_size * 0.5;
        vec2 f_half = f_size * 0.5;
        vec2 q = abs(v_pos - f_center) - f_half;
        float box_sd = length(max(q, 0.0)) + min(max(q.x, q.y), 0.0);
        float edge_d = abs(box_sd);

        if (edge_d < 22.0 * scale) {
            // Parameterize perimeter u in [0, 1) smoothly around the focused panel
            float perim = 2.0 * (f_size.x + f_size.y);
            vec2 rel = clamp(v_pos - f_min, vec2(0.0), f_size);
            float d_top = abs(v_pos.y - f_min.y);
            float d_right = abs(v_pos.x - f_max.x);
            float d_bot = abs(v_pos.y - f_max.y);
            float d_left = abs(v_pos.x - f_min.x);
            float min_side = min(min(d_top, d_bot), min(d_left, d_right));
            float arc = 0.0;
            if (min_side == d_top) {
                arc = rel.x;
            } else if (min_side == d_right) {
                arc = f_size.x + rel.y;
            } else if (min_side == d_bot) {
                arc = f_size.x + f_size.y + (f_size.x - rel.x);
            } else {
                arc = 2.0 * f_size.x + f_size.y + (f_size.y - rel.y);
            }
            float pu = arc / max(perim, 1.0);

            // Two opposing high-voltage neon energy bolts chasing around the active panel
            float p1 = fract(t * 0.22);
            float p2 = fract(p1 + 0.5);
            float dist1 = min(abs(pu - p1), 1.0 - abs(pu - p1));
            float dist2 = min(abs(pu - p2), 1.0 - abs(pu - p2));
            float bolt1 = exp(-dist1 * 18.0);
            float bolt2 = exp(-dist2 * 18.0);

            // Crisp glowing corner L-brackets at all 4 panel corners
            float corner_prox = step(min(rel.x, f_size.x - rel.x), 18.0 * scale)
                              * step(min(rel.y, f_size.y - rel.y), 18.0 * scale);

            float wire = 1.0 - smoothstep(0.0, 1.65 * scale, edge_d);
            float halo = exp(-edge_d / (5.5 * scale)) * 0.42;

            float pulse_strength = 0.24 + 0.76 * max(bolt1, bolt2) + corner_prox * 0.35;
            vec3 border_col = mix(
                col_cyan,
                col_magenta,
                clamp(bolt2 / max(bolt1 + bolt2, 0.001), 0.0, 1.0)
            );
            // Hot white-core center on the peak of each laser bolt
            vec3 bolt_core = mix(border_col, vec3(1.0), max(bolt1, bolt2) * wire * 0.55);

            float fa = (wire * 0.78 + halo * 0.52) * pulse_strength * u_intensity;
            neon_rgb += bolt_core * fa;
            neon_a = max(neon_a, fa);
        }
    }

    // -----------------------------------------------------------------------
    // 6. Cyberpunk Holographic Laser Sweep & Subtle Viewport Edge Neon Wash
    // -----------------------------------------------------------------------
    if (u_mode == 3) {
        float sweep_y = fract(t * 0.14) * 1.35 - 0.15;
        float sd = abs(uv.y - sweep_y);
        float sweep = exp(-sd * 48.0) * 0.22 * u_intensity;
        neon_rgb += col_cyan * sweep;
        neon_a = max(neon_a, sweep * 0.8);
    }

    // Delicate dual-tone corner neon ambient tube glow (magenta bottom-left, cyan top-right)
    float bl_corner = exp(-length(vec2(uv.x, 1.0 - uv.y)) * 3.8) * 0.16 * u_intensity;
    float tr_corner = exp(-length(vec2(1.0 - uv.x, uv.y)) * 3.8) * 0.14 * u_intensity;
    neon_rgb += col_magenta * bl_corner + col_cyan * tr_corner;
    neon_a = max(neon_a, max(bl_corner, tr_corner));

    // Faint phosphor micro-scan shimmer confined strictly to the neon glow itself
    float micro_scan = 0.92 + 0.08 * sin(v_pos.y * 3.14159 / max(1.0, scale));
    float final_a = clamp(neon_a * micro_scan, 0.0, (u_is_light != 0) ? 0.56 : 0.72);
    if (final_a <= 0.002) {
        discard;
    }
    vec3 final_rgb = clamp(neon_rgb / max(neon_a, 0.001), 0.0, 1.0);
    f_color = vec4(final_rgb, final_a);
}
"""


def _hash11_cpu(p: float) -> float:
    x = (p * 0.1031) % 1.0
    x *= x + 33.33
    x *= x + x
    return x % 1.0


def _mountain_ridge_cpu(nx: float, freq: float, seed: float) -> float:
    x = nx * freq + seed
    i = math.floor(x)
    f = x - i
    h0 = _hash11_cpu(i + seed * 13.7)
    h1 = _hash11_cpu(i + 1.0 + seed * 13.7)
    tri = h0 + (h1 - h0) * f
    sub = abs(((x * 2.0) % 1.0) - 0.5) * 0.28
    canyon = max(0.0, min(1.0, (abs(nx) - 0.06) / 0.28))
    canyon = canyon * canyon * (3.0 - 2.0 * canyon)
    flank = 0.25 + 0.75 * canyon
    return (0.04 + (tri * 0.85 + sub) * 0.145) * flank


_CPU_NEON_OVERLAY_SCRATCH: tuple[tuple[int, int], pygame.Surface] | None = None


def _scratch_neon_overlay(size: tuple[int, int]) -> pygame.Surface:
    global _CPU_NEON_OVERLAY_SCRATCH  # noqa: PLW0603
    if _CPU_NEON_OVERLAY_SCRATCH is not None and _CPU_NEON_OVERLAY_SCRATCH[0] == size:
        surface = _CPU_NEON_OVERLAY_SCRATCH[1]
        surface.fill((0, 0, 0, 0))
        return surface
    surface = pygame.Surface(size, pygame.SRCALPHA)
    _CPU_NEON_OVERLAY_SCRATCH = (size, surface)
    return surface


def render_retro_neon_cpu(
    surface: pygame.Surface,
    *,
    level: str,
    time_seconds: float,
    scale: float = 1.0,
    light_mode: bool = False,
    focus_rect: pygame.Rect | None = None,
) -> None:
    preset = retro_neon_preset_for_level(level)
    if preset is None:
        return
    width, height = surface.get_size()
    if width <= 0 or height <= 0:
        return

    s = max(0.5, float(scale))
    t = time_seconds * preset.speed
    mode = preset.mode
    intensity = preset.intensity
    horizon_y = round(height * 0.625)
    overlay = _scratch_neon_overlay((width, height))

    col_magenta = (214, 24, 134) if light_mode else (255, 36, 174)
    col_cyan = (8, 148, 194) if light_mode else (20, 240, 255)
    col_violet = (118, 36, 198) if light_mode else (142, 42, 255)
    col_gold = (242, 134, 18) if light_mode else (255, 214, 62)
    col_coral = (234, 56, 78) if light_mode else (255, 86, 92)

    glow_span = max(24, round(height * 0.16))
    for dy_band in range(-glow_span, glow_span + 1, max(2, round(3 * s))):
        yy = horizon_y + dy_band
        if 0 <= yy < height:
            falloff = math.exp(-abs(dy_band) / (glow_span * 0.38))
            ga = round(falloff * (44 if mode == 3 else 34) * intensity)
            if ga > 1:
                gcol = col_cyan if (mode == 3 and dy_band > 0) else col_magenta
                pygame.draw.line(
                    overlay, (*gcol, min(90, ga)), (0, yy), (width, yy), max(2, round(3 * s))
                )

    for i in range(42):
        sx = round(_hash11_cpu(i * 19.3 + 1.7) * width)
        sy = round(_hash11_cpu(i * 41.7 + 3.1) * (horizon_y * 0.84))
        twinkle = 0.5 + 0.5 * math.sin(t * (1.8 + (i % 5) * 0.55) + i * 2.1)
        sa = max(0, min(140, round(twinkle * 95 * intensity)))
        if sa <= 1:
            continue
        scol = col_cyan if i % 4 == 0 else (col_magenta if i % 4 == 1 else (240, 244, 255))
        pygame.draw.circle(overlay, (*scol, sa), (sx, sy), max(1, round(1.1 * s)))

    if mode >= 2:
        for c_i in range(2):
            cy = round((0.14 + 0.22 * c_i) * height + math.sin(t * 0.25 + c_i * 3.1) * 14.0 * s)
            direction = 1.0 if c_i == 0 else -1.0
            cycle = (t * (0.085 + 0.03 * c_i) + c_i * 0.47) % 1.0
            head_x = (
                (-0.18 + 1.43 * cycle) * width if direction > 0 else (1.18 - 1.43 * cycle) * width
            )
            tail_x = head_x - direction * (110.0 + 45.0 * c_i) * s
            ccol = col_cyan if c_i == 0 else col_magenta
            pygame.draw.line(
                overlay,
                (*ccol, round(92 * intensity)),
                (round(tail_x), cy),
                (round(head_x), cy),
                max(1, round(1.6 * s)),
            )
            pygame.draw.circle(
                overlay,
                (255, 255, 255, round(145 * intensity)),
                (round(head_x), cy),
                max(2, round(2.4 * s)),
            )

    sun_cx = width // 2
    sun_cy = round(height * (0.625 - 0.105))
    sun_r = max(24, round(height * 0.165))
    prev_clip = overlay.get_clip()
    overlay.set_clip(pygame.Rect(0, 0, width, horizon_y))
    try:
        for step_idx in range(8, 0, -1):
            frac = step_idx / 8.0
            rad = round(sun_r * (1.02 + frac * 0.55))
            ha = max(1, round((1.0 - frac * 0.78) * 11 * intensity))
            pygame.draw.circle(overlay, (*col_magenta, ha), (sun_cx, sun_cy), rad)
    finally:
        overlay.set_clip(prev_clip)
    sun_alpha_base = 82 if mode == 1 else (136 if mode == 2 else 118)
    scroll_phase = (t * 0.18) % 1.0 if mode >= 2 else 0.0
    step_y = max(1, round(1.5 * s))
    for dy_s in range(-sun_r, sun_r + 1, step_y):
        yy = sun_cy + dy_s
        if yy >= horizon_y or yy < 0:
            continue
        sy = (dy_s + sun_r) / max(1.0, 2.0 * sun_r)
        if sy > 0.38:
            s_norm = (sy - 0.38) / 0.62
            stripe_phase = (s_norm * 7.5 - scroll_phase) % 1.0
            gap_width = 0.08 + s_norm * 0.44
            if stripe_phase < gap_width:
                continue
        half_w = round(math.sqrt(max(0.0, float(sun_r * sun_r - dy_s * dy_s))))
        if half_w <= 0:
            continue
        if sy < 0.55:
            k = sy / 0.55
            sr = round(col_gold[0] + (col_coral[0] - col_gold[0]) * k)
            sg = round(col_gold[1] + (col_coral[1] - col_gold[1]) * k)
            sb = round(col_gold[2] + (col_coral[2] - col_gold[2]) * k)
        else:
            k = (sy - 0.55) / 0.45
            sr = round(col_coral[0] + (col_magenta[0] - col_coral[0]) * k)
            sg = round(col_coral[1] + (col_magenta[1] - col_coral[1]) * k)
            sb = round(col_coral[2] + (col_magenta[2] - col_coral[2]) * k)
        pygame.draw.line(
            overlay,
            (sr, sg, sb, round(sun_alpha_base * intensity)),
            (sun_cx - half_w, yy),
            (sun_cx + half_w, yy),
            step_y,
        )

    samples = 96
    far_pts: list[tuple[int, int]] = []
    near_pts: list[tuple[int, int]] = []
    for k in range(samples + 1):
        u = k / samples
        nx = u - 0.5
        px = round(u * width)
        y_far = round(horizon_y - _mountain_ridge_cpu(nx, 7.5, 2.3) * height)
        y_near = round(horizon_y - _mountain_ridge_cpu(nx, 11.0, 8.7) * 0.78 * height)
        far_pts.append((px, y_far))
        near_pts.append((px, y_near))

    far_poly = [(0, horizon_y), *far_pts, (width, horizon_y)]
    pygame.draw.polygon(overlay, (*col_violet, round(32 * intensity)), far_poly)
    pygame.draw.lines(
        overlay, (*col_magenta, round(135 * intensity)), False, far_pts, max(1, round(1.6 * s))
    )
    pygame.draw.lines(
        overlay, (*col_cyan, round(145 * intensity)), False, near_pts, max(1, round(1.5 * s))
    )

    if mode == 3:
        cols = 38
        col_w = width / cols
        for bi in range(cols):
            nx_b = (bi + 0.5) / cols - 0.5
            rnd = _hash11_cpu(bi * 17.3 + 4.1)
            rnd2 = _hash11_cpu(bi * 31.7 + 9.2)
            canyon = max(0.0, min(1.0, (abs(nx_b) - 0.07) / 0.13))
            if rnd < 0.32 or canyon <= 0.05:
                continue
            th = round((0.028 + (rnd2**1.35) * 0.105) * canyon * height)
            if th < 6:
                continue
            bx = round(bi * col_w)
            bw = max(4, round(col_w) - 1)
            rect_b = pygame.Rect(bx, horizon_y - th, bw, th)
            pygame.draw.rect(overlay, (*col_cyan, round(92 * intensity)), rect_b, 1)
            win_step_y = max(5, round(6 * s))
            for wy in range(rect_b.top + 4, horizon_y - 3, win_step_y):
                for wx_i in range(3):
                    w_seed = _hash11_cpu(bi * 13.1 + wy * 0.37 + wx_i * 7.7)
                    if w_seed > 0.62:
                        wcol = (
                            col_gold
                            if w_seed > 0.86
                            else (col_magenta if w_seed > 0.74 else col_cyan)
                        )
                        wx = rect_b.left + 3 + wx_i * max(3, (bw - 6) // 3)
                        pygame.draw.rect(
                            overlay,
                            (*wcol, round(120 * intensity)),
                            pygame.Rect(wx, wy, max(2, round(2 * s)), max(2, round(2 * s))),
                        )

    ground_h = max(1, height - horizon_y)
    aspect = width / max(1.0, float(height))
    vanish_x = width * 0.5

    z_scroll = (t * 2.2) % 1.0
    for iz in range(1, 24):
        z_val = (iz - z_scroll) / 0.92
        if z_val <= 0.05:
            continue
        dy = (1.0 / z_val) - 0.036
        if dy <= 0.008 or dy >= 1.02:
            continue
        yy = round(horizon_y + dy * ground_h)
        fog = min(1.0, dy / 0.16)
        la = round((85 + 65 * fog) * fog * intensity)
        lcol = col_cyan if mode == 3 else col_magenta
        pygame.draw.line(
            overlay, (*lcol, min(175, la)), (0, yy), (width, yy), max(1, round(1.2 * s))
        )

    for ix in range(-12, 13):
        is_rail = abs(ix) == 2
        road_x = ix * 0.75
        z_bot = 1.0 / 1.036
        z_top = 1.0 / 0.056
        x_bot = vanish_x + (road_x / (aspect * z_bot * 1.95)) * width
        x_top = vanish_x + (road_x / (aspect * z_top * 1.95)) * width
        if is_rail:
            rcol = col_magenta if mode == 3 else col_cyan
            pygame.draw.line(
                overlay,
                (*rcol, round(165 * intensity)),
                (round(x_top), horizon_y + round(0.02 * ground_h)),
                (round(x_bot), height),
                max(2, round(2.0 * s)),
            )
        else:
            gcol = col_cyan if (mode == 3 and abs(ix) <= 3) else col_magenta
            pygame.draw.line(
                overlay,
                (*gcol, round(95 * intensity)),
                (round(x_top), horizon_y + round(0.02 * ground_h)),
                (round(x_bot), height),
                max(1, round(1.1 * s)),
            )

    if mode >= 2:
        for ic in range(1, 9):
            z_c = (ic - ((t * 2.4) % 1.0)) / 0.55
            if z_c <= 0.4:
                continue
            dy_tip = (1.0 / z_c) - 0.036
            dy_wing = (1.0 / (z_c + 0.35)) - 0.036
            if dy_tip <= 0.03 or dy_tip >= 0.98 or dy_wing <= 0.01:
                continue
            y_tip = round(horizon_y + dy_tip * ground_h)
            y_wing = round(horizon_y + dy_wing * ground_h)
            half_span = round((0.85 / (aspect * z_c * 1.95)) * width)
            ccol = col_magenta if mode == 3 else col_cyan
            ca = round(min(1.0, dy_tip / 0.25) * 115 * intensity)
            pygame.draw.lines(
                overlay,
                (*ccol, ca),
                False,
                [
                    (int(vanish_x) - half_span, y_wing),
                    (int(vanish_x), y_tip),
                    (int(vanish_x) + half_span, y_wing),
                ],
                max(1, round(1.6 * s)),
            )

        racer_lanes = (-0.72, 0.72, -2.45, 2.45)[: (4 if mode == 3 else 3)]
        for r_i, lane_x in enumerate(racer_lanes):
            r_speed = 0.38 + 0.16 * ((r_i * 1.37) % 1.0)
            r_prog = (t * r_speed + r_i * 0.29) % 1.0
            head_z = 17.0 + (1.1 - 17.0) * (r_prog**1.35)
            tail_z = head_z + 4.2
            dy_h = (1.0 / head_z) - 0.036
            dy_t = (1.0 / tail_z) - 0.036
            if dy_h <= 0.02 or dy_h >= 1.0 or dy_t <= 0.0:
                continue
            xh = round(vanish_x + (lane_x / (aspect * head_z * 1.95)) * width)
            yh = round(horizon_y + dy_h * ground_h)
            xt = round(vanish_x + (lane_x / (aspect * tail_z * 1.95)) * width)
            yt = round(horizon_y + dy_t * ground_h)
            rcol = col_cyan if r_i % 2 == 0 else (col_gold if r_i == 3 else col_magenta)
            pygame.draw.line(
                overlay, (*rcol, round(165 * intensity)), (xt, yt), (xh, yh), max(2, round(2.4 * s))
            )
            pygame.draw.circle(
                overlay, (255, 255, 255, round(190 * intensity)), (xh, yh), max(2, round(2.8 * s))
            )

    pygame.draw.line(
        overlay,
        (*col_magenta, round(165 * intensity)),
        (0, horizon_y),
        (width, horizon_y),
        max(2, round(2.6 * s)),
    )
    pygame.draw.line(
        overlay,
        (255, 228, 248, round(150 * intensity)),
        (0, horizon_y),
        (width, horizon_y),
        max(1, round(1.0 * s)),
    )

    if focus_rect is not None and focus_rect.width > 12 and focus_rect.height > 12:
        inset = max(1, round(scale))
        fr = pygame.Rect(
            max(inset, focus_rect.left),
            max(inset, focus_rect.top),
            min(width - inset, focus_rect.right) - max(inset, focus_rect.left),
            min(height - inset, focus_rect.bottom) - max(inset, focus_rect.top),
        )
        pygame.draw.rect(
            overlay, (*col_cyan, round(48 * intensity)), fr.inflate(6, 6), max(2, round(3 * s))
        )
        pygame.draw.rect(overlay, (*col_cyan, round(118 * intensity)), fr, max(1, round(1.5 * s)))
        blen = max(10, round(18 * s))
        bw = max(2, round(2.2 * s))
        corners = (
            ((fr.left, fr.top + blen), (fr.left, fr.top), (fr.left + blen, fr.top), col_cyan),
            ((fr.right - blen, fr.top), (fr.right, fr.top), (fr.right, fr.top + blen), col_magenta),
            (
                (fr.right, fr.bottom - blen),
                (fr.right, fr.bottom),
                (fr.right - blen, fr.bottom),
                col_cyan,
            ),
            (
                (fr.left + blen, fr.bottom),
                (fr.left, fr.bottom),
                (fr.left, fr.bottom - blen),
                col_magenta,
            ),
        )
        for p_a, p_b, p_c, bcol in corners:
            pygame.draw.lines(overlay, (*bcol, round(205 * intensity)), False, (p_a, p_b, p_c), bw)

        perim = 2.0 * (fr.width + fr.height)
        for b_idx, bcol in ((0, col_cyan), (1, col_magenta)):
            pos_u = (t * 0.22 + b_idx * 0.5) % 1.0
            arc = pos_u * perim
            if arc < fr.width:
                bx, by = fr.left + arc, fr.top
            elif arc < fr.width + fr.height:
                bx, by = fr.right, fr.top + (arc - fr.width)
            elif arc < 2 * fr.width + fr.height:
                bx, by = fr.right - (arc - fr.width - fr.height), fr.bottom
            else:
                bx, by = fr.left, fr.bottom - (arc - 2 * fr.width - fr.height)
            pygame.draw.circle(
                overlay,
                (*bcol, round(110 * intensity)),
                (round(bx), round(by)),
                max(5, round(8 * s)),
            )
            pygame.draw.circle(
                overlay,
                (255, 255, 255, round(205 * intensity)),
                (round(bx), round(by)),
                max(2, round(2.8 * s)),
            )

    surface.blit(overlay, (0, 0))
