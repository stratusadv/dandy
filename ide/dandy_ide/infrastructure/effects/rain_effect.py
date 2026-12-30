from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import math
import struct

import pygame

MAX_RAIN_LEDGES = 48

RainLedge = tuple[float, float, float, float]


@dataclass(frozen=True)
class RainPreset:
    density: float
    speed: float
    wind: float
    streak_len: float
    splash_scale: float
    opacity: float
    storm: float


RAIN_LEVEL_PRESETS: dict[str, RainPreset] = {
    'light': RainPreset(
        density=0.22,
        speed=470.0,
        wind=0.08,
        streak_len=20.0,
        splash_scale=0.78,
        opacity=0.68,
        storm=0.0,
    ),
    'normal': RainPreset(
        density=0.48,
        speed=660.0,
        wind=0.14,
        streak_len=30.0,
        splash_scale=1.00,
        opacity=0.86,
        storm=0.0,
    ),
    'heavy': RainPreset(
        density=0.78,
        speed=880.0,
        wind=0.23,
        streak_len=42.0,
        splash_scale=1.22,
        opacity=0.98,
        storm=0.25,
    ),
    'storm': RainPreset(
        density=1.00,
        speed=1140.0,
        wind=0.35,
        streak_len=56.0,
        splash_scale=1.45,
        opacity=1.12,
        storm=1.00,
    ),
}


def rain_preset_for_level(level: str) -> RainPreset | None:
    return RAIN_LEVEL_PRESETS.get(level.strip().lower())


def pack_rain_ledges(ledges: Sequence[RainLedge]) -> tuple[int, bytes]:
    count = min(len(ledges), MAX_RAIN_LEDGES)
    values: list[float] = []
    for idx in range(MAX_RAIN_LEDGES):
        if idx < count:
            left, right, top, weight = ledges[idx]
            values.extend((float(left), float(right), float(top), float(weight)))
        else:
            values.extend((0.0, 0.0, -9999.0, 0.0))
    return count, struct.pack(f'{MAX_RAIN_LEDGES * 4}f', *values)


def extract_rain_ledges(
    rects: Mapping[str, object] | None, viewport_size: tuple[int, int], scale: float = 1.0
) -> tuple[RainLedge, ...]:
    """Extract horizontal top ledges of visible UI elements where raindrops collide and splash."""
    width, height = max(1, int(viewport_size[0])), max(1, int(viewport_size[1]))
    s = max(0.5, float(scale))
    min_ledge_width = 24.0 * s
    candidates: list[RainLedge] = []

    def _add_rect(rect: object, weight: float, *, inset: float = 2.0) -> None:
        if not isinstance(rect, pygame.Rect):
            return
        if rect.width < min_ledge_width or rect.height < 6:
            return
        top = float(rect.top)
        if top < 8.0 * s or top > float(height) - 2.0:
            return
        left = max(0.0, float(rect.left) + inset * s)
        right = min(float(width), float(rect.right) - inset * s)
        if right - left < min_ledge_width:
            return
        candidates.append((left, right, top, max(0.05, min(1.0, weight))))

    if rects:
        modal_open = False
        for modal_key in (
            'palette',
            'repo_search',
            'question_inspector',
            'deviation_inspector',
            'keymap',
            'settings',
        ):
            modal = rects.get(modal_key)
            if isinstance(modal, Mapping):
                modal_open = True
                _add_rect(modal.get('rect'), 0.88, inset=4.0)
                for inner_key in (
                    'body',
                    'answer_field',
                    'input_rect',
                    'query_input',
                    'reset_keymap_button',
                    'submit_button',
                    'acknowledge',
                ):
                    _add_rect(modal.get(inner_key), 0.45, inset=3.0)
                for row_key in ('rows', 'categories'):
                    row_items = modal.get(row_key)
                    if isinstance(row_items, list):
                        for item in row_items[:6]:
                            if isinstance(item, tuple) and len(item) >= 2:
                                _add_rect(item[1], 0.30, inset=3.0)

        for drop_key in (
            'project_dropdown',
            'branch_dropdown',
            'connection_dropdown',
            'system_dropdown',
        ):
            dropdown = rects.get(drop_key)
            if isinstance(dropdown, Mapping):
                _add_rect(dropdown.get('rect'), 0.80, inset=3.0)

        headers = rects.get('headers')
        if isinstance(headers, Mapping):
            header_weight = 0.22 if modal_open else 0.30
            for header_rect in headers.values():
                _add_rect(header_rect, header_weight, inset=2.0)

        console = rects.get('terminal') or rects.get('agent_console')
        if isinstance(console, Mapping):
            _add_rect(console.get('header'), 0.86, inset=2.0)

        panel_widgets = rects.get('widgets')
        if isinstance(panel_widgets, Mapping):
            dim_factor = 0.55 if modal_open else 1.0
            for panel_map in panel_widgets.values():
                if not isinstance(panel_map, Mapping):
                    continue
                for box_key, base_w in (
                    ('search', 0.50),
                    ('search_input', 0.50),
                    ('input', 0.62),
                    ('input_field', 0.62),
                    ('send', 0.65),
                    ('send_button', 0.65),
                    ('new_chat_button', 0.52),
                    ('question_banner', 0.64),
                    ('criterion_field', 0.58),
                    ('criterion_input', 0.58),
                    ('add_criterion', 0.56),
                    ('add_criterion_button', 0.56),
                    ('generate_plans', 0.58),
                    ('approve_btn', 0.62),
                    ('approve_button', 0.62),
                    ('steer_input', 0.58),
                    ('new_task_input', 0.58),
                    ('task_input', 0.58),
                    ('commit_input', 0.56),
                    ('commit_btn', 0.60),
                    ('changes_btn', 0.48),
                    ('files_btn', 0.48),
                ):
                    _add_rect(panel_map.get(box_key), base_w * dim_factor, inset=3.0)

                user_bubbles = panel_map.get('user_message_rects')
                if isinstance(user_bubbles, list):
                    for bubble_rect in user_bubbles[:8]:
                        _add_rect(bubble_rect, 0.72 * dim_factor, inset=5.0)

                for list_key, max_items, base_w in (
                    ('cards', 6, 0.52),
                    ('spec_rows', 6, 0.52),
                    ('plan_rows', 6, 0.52),
                    ('chat_rows', 5, 0.44),
                    ('task_rows', 5, 0.44),
                    ('compact_rows', 4, 0.36),
                ):
                    items = panel_map.get(list_key)
                    if isinstance(items, list):
                        for item in items[:max_items]:
                            if isinstance(item, tuple) and len(item) >= 2:
                                _add_rect(item[1], base_w * dim_factor, inset=3.0)

    candidates.append((0.0, float(width), float(height) - 2.0 * s, 0.92))

    y_tol = 6.0 * s
    candidates.sort(key=lambda item: (item[2], -item[3], -(item[1] - item[0])))
    deduped: list[RainLedge] = []
    for cand in candidates:
        c_left, c_right, c_top, c_weight = cand
        merged = False
        for idx, existing in enumerate(deduped):
            e_left, e_right, e_top, e_weight = existing
            if abs(c_top - e_top) <= y_tol:
                overlap = min(c_right, e_right) - max(c_left, e_left)
                min_span = min(c_right - c_left, e_right - e_left)
                if overlap > 0.5 * min_span:
                    deduped[idx] = (
                        min(c_left, e_left),
                        max(c_right, e_right),
                        min(c_top, e_top),
                        max(c_weight, e_weight),
                    )
                    merged = True
                    break
        if not merged:
            deduped.append(cand)

    if len(deduped) > MAX_RAIN_LEDGES:
        floor_ledge = deduped[-1]
        interior = deduped[:-1]
        interior.sort(key=lambda item: (-item[3], item[2]))
        chosen = interior[: MAX_RAIN_LEDGES - 1]
        chosen.append(floor_ledge)
        chosen.sort(key=lambda item: item[2])
        deduped = chosen

    return tuple(deduped)


RAIN_VERTEX_SHADER_SOURCE = """
#version 330 core
out vec2 v_pos;
uniform vec2 u_resolution;

void main() {
    vec2 positions[3] = vec2[3](
        vec2(-1.0, -1.0),
        vec2( 3.0, -1.0),
        vec2(-1.0,  3.0)
    );
    vec2 ndc = positions[gl_VertexID];
    vec2 uv = ndc * 0.5 + 0.5;
    v_pos = vec2(uv.x * u_resolution.x, (1.0 - uv.y) * u_resolution.y);
    gl_Position = vec4(ndc, 0.0, 1.0);
}
"""


RAIN_FRAGMENT_SHADER_SOURCE = f"""
#version 330 core
#define MAX_LEDGES {MAX_RAIN_LEDGES}

uniform vec2 u_resolution;
uniform float u_time;
uniform float u_scale;
uniform int u_is_light;
uniform float u_density;
uniform float u_speed;
uniform float u_wind;
uniform float u_streak_len;
uniform float u_splash_scale;
uniform float u_opacity;
uniform float u_storm;
uniform int u_ledge_count;
uniform vec4 u_ledges[MAX_LEDGES];

in vec2 v_pos;
out vec4 f_color;

float hash21(vec2 p) {{
    p = fract(p * vec2(127.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}}

float find_hit_ledge_y(float drop_sx, float col_id, float cycle, float layer_id, float stop_y, float max_y) {{
    for (int i = 0; i < MAX_LEDGES; i++) {{
        if (i >= u_ledge_count) {{
            break;
        }}
        vec4 ledge = u_ledges[i];
        if (ledge.z >= stop_y) {{
            break;
        }}
        float hit_x = drop_sx + u_wind * ledge.z;
        if (hit_x >= ledge.x && hit_x <= ledge.y) {{
            float roll = hash21(vec2(col_id * 1.37 + float(i) * 19.13, cycle * 7.31 + layer_id * 3.17));
            if (roll < ledge.w) {{
                return ledge.z;
            }}
        }}
    }}
    return max_y;
}}

int find_first_splash_ledge(float min_ledge_y) {{
    int low = 0;
    int high = u_ledge_count;
    for (int step_idx = 0; step_idx < 6; step_idx++) {{
        int mid = (low + high) >> 1;
        if (mid < u_ledge_count && u_ledges[mid].z < min_ledge_y) {{
            low = mid + 1;
        }} else {{
            high = mid;
        }}
    }}
    return low;
}}

void eval_rain_layer(
    vec2 pixel,
    float scale,
    float layer_id,
    float col_spacing,
    float speed_mult,
    float len_mult,
    float alpha_mult,
    float width_px,
    bool collides,
    inout float streak_alpha,
    inout float streak_bright
) {{
    float span_y = u_resolution.y + 140.0 * scale;
    float sx = pixel.x - u_wind * pixel.y;
    float base_col = floor(sx / col_spacing);
    float half_w = width_px * scale;
    float max_dist_x = half_w + 1.5 * scale;
    // measured: jitter keeps drop_sx inside [0.16, 0.84] of each column, so neighbor columns only need checking near edges.
    float neighbor_margin = max_dist_x - 0.16 * col_spacing;
    float local_sx = sx - base_col * col_spacing;
    int dc_min = (local_sx < neighbor_margin) ? -1 : 0;
    int dc_max = ((col_spacing - local_sx) < neighbor_margin) ? 1 : 0;

    for (int dc = dc_min; dc <= dc_max; dc++) {{
        float col = base_col + float(dc);
        float col_seed = hash21(vec2(col * 0.73 + layer_id * 31.7, layer_id * 11.3 + 4.1));
        if (col_seed > u_density) {{
            continue;
        }}

        float speed_var = 0.84 + 0.34 * hash21(vec2(col * 1.19, layer_id * 17.9 + 2.3));
        float drop_speed = u_speed * speed_mult * speed_var * scale;
        float phase = hash21(vec2(col * 2.41 + 9.7, layer_id * 23.1 + 5.7));
        float travel = u_time * (drop_speed / max(span_y, 1.0)) + phase;
        float cycle = floor(travel);
        float frac_y = fract(travel);

        float jitter = (hash21(vec2(col * 3.13, cycle * 5.71 + layer_id * 13.3)) - 0.5) * 0.68;
        float drop_sx = (col + 0.5 + jitter) * col_spacing;
        float dist_x = abs(sx - drop_sx);
        if (dist_x > max_dist_x) {{
            continue;
        }}

        float head_y = frac_y * span_y - 60.0 * scale;
        float len_var = 0.76 + 0.52 * hash21(vec2(col * 4.17, cycle * 9.13 + layer_id));
        float drop_len = u_streak_len * len_mult * len_var * scale;
        float tail_y = head_y - drop_len;

        if (pixel.y < tail_y || pixel.y > head_y) {{
            continue;
        }}

        float hit_y = span_y + 200.0;
        if (collides) {{
            hit_y = find_hit_ledge_y(drop_sx, col, cycle, layer_id, pixel.y, hit_y);
            if (pixel.y > hit_y) {{
                continue;
            }}
        }}

        float along = clamp((pixel.y - tail_y) / max(drop_len, 1.0), 0.0, 1.0);
        float radial = 1.0 - smoothstep(half_w * 0.35, half_w + 0.8 * scale, dist_x);
        float head_fade = 1.0 - smoothstep(0.86, 1.0, along);
        float tail_fade = pow(along, 1.45);
        float contrib = radial * tail_fade * (0.45 + 0.55 * head_fade) * alpha_mult;
        streak_alpha = max(streak_alpha, contrib);
        streak_bright = max(streak_bright, contrib * along);
    }}
}}

void eval_ledge_splashes(
    vec2 pixel,
    float scale,
    float layer_id,
    float col_spacing,
    float speed_mult,
    float splash_mult,
    int start_idx,
    inout float splash_alpha,
    inout float splash_bright
) {{
    float span_y = u_resolution.y + 140.0 * scale;
    float reach_y = 22.0 * scale * u_splash_scale;
    float reach_x = 18.0 * scale * u_splash_scale;
    float splash_dur = (0.24 + 0.08 * u_splash_scale);

    for (int i = start_idx; i < MAX_LEDGES; i++) {{
        if (i >= u_ledge_count) {{
            break;
        }}
        vec4 ledge = u_ledges[i];
        // u_ledges is sorted ascending by ledge.z, so once ledges pass pixel.y + reach_y none remain.
        if (ledge.z > pixel.y + reach_y) {{
            break;
        }}
        if (pixel.y > ledge.z + 3.5 * scale) {{
            continue;
        }}
        if (pixel.x < ledge.x - reach_x || pixel.x > ledge.y + reach_x) {{
            continue;
        }}

        float sx_ledge = pixel.x - u_wind * ledge.z;
        float base_col = floor(sx_ledge / col_spacing);

        for (int dc = -1; dc <= 1; dc++) {{
            float col = base_col + float(dc);
            float col_seed = hash21(vec2(col * 0.73 + layer_id * 31.7, layer_id * 11.3 + 4.1));
            if (col_seed > u_density) {{
                continue;
            }}

            float speed_var = 0.84 + 0.34 * hash21(vec2(col * 1.19, layer_id * 17.9 + 2.3));
            float drop_speed = u_speed * speed_mult * speed_var * scale;
            float phase = hash21(vec2(col * 2.41 + 9.7, layer_id * 23.1 + 5.7));
            float travel = u_time * (drop_speed / max(span_y, 1.0)) + phase;
            float cycle = floor(travel);
            float frac_y = fract(travel);

            float jitter = (hash21(vec2(col * 3.13, cycle * 5.71 + layer_id * 13.3)) - 0.5) * 0.68;
            float drop_sx = (col + 0.5 + jitter) * col_spacing;
            float hit_x = drop_sx + u_wind * ledge.z;
            if (hit_x < ledge.x || hit_x > ledge.y || abs(pixel.x - hit_x) > reach_x) {{
                continue;
            }}

            float head_y = frac_y * span_y - 60.0 * scale;
            float age = (head_y - ledge.z) / max(drop_speed, 1.0);
            if (age < 0.0 || age > splash_dur) {{
                continue;
            }}

            float actual_hit_y = find_hit_ledge_y(drop_sx, col, cycle, layer_id, ledge.z + 0.5, span_y + 200.0);
            if (abs(actual_hit_y - ledge.z) > 0.5) {{
                continue;
            }}

            float p = age / splash_dur;
            float fade = (1.0 - p) * (1.0 - p);

            // 1. Expanding micro-ripple along the UI ledge surface
            float ripple_rx = (1.6 + (6.8 * u_splash_scale) * pow(p, 0.65)) * scale;
            float ripple_ry = (1.4 + 0.6 * (1.0 - p)) * scale;
            vec2 rp = vec2((pixel.x - hit_x) / max(ripple_rx, 0.5), (pixel.y - ledge.z) / max(ripple_ry, 0.5));
            float r_dist2 = dot(rp, rp);
            if (r_dist2 < 4.0) {{
                float r_dist = sqrt(r_dist2);
                float ripple_ring = (1.0 - smoothstep(0.55, 1.15, abs(r_dist - 0.78))) * smoothstep(0.0, 0.12, p);
                float ripple_core = (1.0 - smoothstep(0.0, 1.0, r_dist)) * (1.0 - smoothstep(0.0, 0.45, p));
                float r_val = (ripple_ring * 0.65 + ripple_core * 0.85) * fade * splash_mult;
                splash_alpha = max(splash_alpha, r_val);
                splash_bright = max(splash_bright, r_val * 0.9);
            }}

            // 2. Three ballistic micro-droplets popping up and outward from the impact point
            float g = 320.0 * scale;
            float s1 = hash21(vec2(col * 5.3, cycle * 3.1 + layer_id));
            float s2 = hash21(vec2(col * 8.1, cycle * 6.7 + layer_id));
            float s3 = hash21(vec2(col * 2.9, cycle * 11.3 + layer_id));

            vec2 v0 = vec2(-(24.0 + 20.0 * s1) * u_splash_scale * scale, (52.0 + 26.0 * s2) * u_splash_scale * scale);
            vec2 v1 = vec2( (24.0 + 20.0 * s2) * u_splash_scale * scale, (50.0 + 28.0 * s3) * u_splash_scale * scale);
            vec2 v2 = vec2( ((s3 - 0.5) * 26.0) * u_splash_scale * scale, (68.0 + 26.0 * s1) * u_splash_scale * scale);

            float drop_r = (1.45 - 0.45 * p) * scale;
            float max_drop_r = drop_r + 0.75 * scale;
            float max_drop_r2 = max_drop_r * max_drop_r;
            float half_g_age2 = 0.5 * g * age * age;
            for (int d = 0; d < 3; d++) {{
                vec2 vel = (d == 0) ? v0 : ((d == 1) ? v1 : v2);
                float dx = hit_x + vel.x * age;
                float dy = ledge.z - max(0.0, vel.y * age - half_g_age2);
                vec2 dvec = pixel - vec2(dx, dy);
                float dist2 = dot(dvec, dvec);
                if (dist2 < max_drop_r2) {{
                    float dot_val = (1.0 - smoothstep(drop_r * 0.25, max_drop_r, sqrt(dist2))) * fade * splash_mult;
                    splash_alpha = max(splash_alpha, dot_val * 1.12);
                    splash_bright = max(splash_bright, dot_val * 1.25);
                }}
            }}
        }}
    }}
}}

void main() {{
    if (u_density <= 0.001 || u_opacity <= 0.001) {{
        discard;
    }}
    float scale = max(0.5, u_scale);
    float streak_alpha = 0.0;
    float streak_bright = 0.0;
    float splash_alpha = 0.0;
    float splash_bright = 0.0;

    // Layer 0: soft background rain (no ledge collision for parallax depth)
    eval_rain_layer(
        v_pos, scale, 0.0, 18.0 * scale, 0.68, 0.72, 0.24, 0.75, false,
        streak_alpha, streak_bright
    );
    // Layer 1: mid foreground rain (collides with UI ledges)
    eval_rain_layer(
        v_pos, scale, 1.0, 15.0 * scale, 1.00, 1.00, 0.40, 0.95, true,
        streak_alpha, streak_bright
    );
    // Layer 2: near crisp rain (collides with UI ledges)
    eval_rain_layer(
        v_pos, scale, 2.0, 21.0 * scale, 1.24, 1.18, 0.52, 1.18, true,
        streak_alpha, streak_bright
    );

    // Ledge-impact splashes for colliding layers (single binary search shared by both layers)
    if (u_ledge_count > 0) {{
        float splash_reach_y = 22.0 * scale * u_splash_scale;
        int splash_start = find_first_splash_ledge(v_pos.y - 3.5 * scale);
        if (splash_start < u_ledge_count && u_ledges[splash_start].z <= v_pos.y + splash_reach_y) {{
            eval_ledge_splashes(
                v_pos, scale, 1.0, 15.0 * scale, 1.00, 0.76, splash_start,
                splash_alpha, splash_bright
            );
            eval_ledge_splashes(
                v_pos, scale, 2.0, 21.0 * scale, 1.24, 0.94, splash_start,
                splash_alpha, splash_bright
            );
        }}
    }}

    // Subtle wind-swept atmospheric mist and soft distant sheet-lightning sheen in Storm mode
    float storm_mist = 0.0;
    if (u_storm > 0.01) {{
        float band = sin((v_pos.x * 0.006 - v_pos.y * 0.012) / scale + u_time * 2.1) * 0.5 + 0.5;
        float band2 = sin((v_pos.x * 0.011 + v_pos.y * 0.007) / scale - u_time * 1.4) * 0.5 + 0.5;
        storm_mist = band * band2 * 0.036 * u_storm;
        float flash_cycle = fract(u_time * 0.13);
        float flash_delta = (flash_cycle - 0.18) * 28.0;
        float flash_pulse = exp(-(flash_delta * flash_delta)) * 0.045 * u_storm;
        storm_mist += flash_pulse;
    }}

    float combined_alpha = clamp(
        (max(streak_alpha, splash_alpha) * u_opacity) + storm_mist,
        0.0,
        0.85
    );
    if (combined_alpha <= 0.004) {{
        discard;
    }}

    float highlight = clamp(max(streak_bright, splash_bright), 0.0, 1.0);
    vec3 rain_col;
    vec3 splash_col;
    if (u_is_light != 0) {{
        // Crisp cool slate-blue that stays readable on bright paper/cyan backgrounds.
        rain_col = vec3(0.24, 0.44, 0.68);
        splash_col = vec3(0.14, 0.36, 0.64);
        combined_alpha = clamp(combined_alpha * 1.08, 0.0, 0.78);
    }} else {{
        // Cool translucent silver-cyan rain with bright pearl-blue impact droplets.
        rain_col = vec3(0.62, 0.80, 0.96);
        splash_col = vec3(0.86, 0.95, 1.00);
    }}

    vec3 final_rgb = mix(rain_col, splash_col, smoothstep(0.15, 0.85, highlight));
    f_color = vec4(final_rgb, combined_alpha);
}}
"""


def _hash21(px: float, py: float) -> float:
    x = (px * 127.34) % 1.0
    y = (py * 456.21) % 1.0
    d = x * (x + 45.32) + y * (y + 45.32)
    x += d
    y += d
    return (x * y) % 1.0


def _find_hit_ledge_cpu(
    drop_sx: float,
    col_id: float,
    cycle: float,
    layer_id: float,
    wind: float,
    ledges: Sequence[RainLedge],
) -> RainLedge | None:
    for idx, ledge in enumerate(ledges):
        left, right, top, weight = ledge
        hit_x = drop_sx + wind * top
        if left <= hit_x <= right:
            roll = _hash21(col_id * 1.37 + float(idx) * 19.13, cycle * 7.31 + layer_id * 3.17)
            if roll < weight:
                return ledge
    return None


_CPU_RAIN_OVERLAY_SCRATCH: tuple[tuple[int, int], pygame.Surface] | None = None


def _scratch_rain_overlay(size: tuple[int, int]) -> pygame.Surface:
    global _CPU_RAIN_OVERLAY_SCRATCH  # noqa: PLW0603
    if _CPU_RAIN_OVERLAY_SCRATCH is not None and _CPU_RAIN_OVERLAY_SCRATCH[0] == size:
        surface = _CPU_RAIN_OVERLAY_SCRATCH[1]
        surface.fill((0, 0, 0, 0))
        return surface
    surface = pygame.Surface(size, pygame.SRCALPHA)
    _CPU_RAIN_OVERLAY_SCRATCH = (size, surface)
    return surface


def render_rain_effect_cpu(
    surface: pygame.Surface,
    *,
    level: str,
    time_seconds: float,
    scale: float = 1.0,
    light_mode: bool = False,
    ledges: Sequence[RainLedge] = (),
) -> None:
    """Fast analytic CPU/headless rain + UI-ledge splash renderer matching the GLSL shader."""
    preset = rain_preset_for_level(level)
    if preset is None:
        return
    width, height = surface.get_size()
    if width <= 0 or height <= 0:
        return

    s = max(0.5, float(scale))
    overlay = _scratch_rain_overlay((width, height))
    span_y = float(height) + 140.0 * s
    wind = preset.wind
    splash_dur = 0.24 + 0.08 * preset.splash_scale
    gravity = 320.0 * s

    if light_mode:
        streak_rgb = (58, 110, 174)
        splash_rgb = (36, 92, 164)
        alpha_boost = 1.08
    else:
        streak_rgb = (158, 204, 245)
        splash_rgb = (220, 242, 255)
        alpha_boost = 1.0

    if preset.storm > 0.01:
        tint_alpha = round(10 * preset.storm)
        tint_rgb = (150, 185, 220) if not light_mode else (105, 138, 176)
        overlay.fill((*tint_rgb, tint_alpha))

    layers = (
        (0.0, 18.0 * s, 0.68, 0.72, 0.28, max(1, round(1.0 * s)), False, 0.0),
        (1.0, 15.0 * s, 1.00, 1.00, 0.44, max(1, round(1.2 * s)), True, 0.80),
        (2.0, 21.0 * s, 1.24, 1.18, 0.56, max(1, round(1.6 * s)), True, 0.96),
    )

    min_sx = -wind * float(height) - 40.0 * s
    max_sx = float(width) + 40.0 * s

    for (
        layer_id,
        col_spacing,
        speed_mult,
        len_mult,
        alpha_mult,
        line_width,
        collides,
        splash_mult,
    ) in layers:
        col_start = math.floor(min_sx / col_spacing)
        col_end = math.ceil(max_sx / col_spacing)
        for col_int in range(col_start, col_end + 1):
            col = float(col_int)
            col_seed = _hash21(col * 0.73 + layer_id * 31.7, layer_id * 11.3 + 4.1)
            if col_seed > preset.density:
                continue

            speed_var = 0.84 + 0.34 * _hash21(col * 1.19, layer_id * 17.9 + 2.3)
            drop_speed = preset.speed * speed_mult * speed_var * s
            phase = _hash21(col * 2.41 + 9.7, layer_id * 23.1 + 5.7)
            travel = time_seconds * (drop_speed / max(span_y, 1.0)) + phase
            cycle = float(math.floor(travel))
            frac_y = travel - cycle

            jitter = (_hash21(col * 3.13, cycle * 5.71 + layer_id * 13.3) - 0.5) * 0.68
            drop_sx = (col + 0.5 + jitter) * col_spacing

            head_y = frac_y * span_y - 60.0 * s
            len_var = 0.76 + 0.52 * _hash21(col * 4.17, cycle * 9.13 + layer_id)
            drop_len = preset.streak_len * len_mult * len_var * s
            tail_y = head_y - drop_len

            hit_ledge = (
                _find_hit_ledge_cpu(drop_sx, col, cycle, layer_id, wind, ledges)
                if collides and ledges
                else None
            )
            hit_y = hit_ledge[2] if hit_ledge is not None else span_y + 200.0

            visible_head_y = min(head_y, hit_y)
            if visible_head_y > tail_y + 1.0 and visible_head_y > 0.0 and tail_y < float(height):
                x0 = drop_sx + wind * tail_y
                x1 = drop_sx + wind * visible_head_y
                xm = 0.55 * x0 + 0.45 * x1
                ym = 0.55 * tail_y + 0.45 * visible_head_y
                base_a = min(220, max(12, round(255.0 * alpha_mult * preset.opacity * alpha_boost)))
                tail_a = max(8, round(base_a * 0.45))
                pygame.draw.line(
                    overlay,
                    (*streak_rgb, tail_a),
                    (round(x0), round(tail_y)),
                    (round(xm), round(ym)),
                    max(1, line_width),
                )
                pygame.draw.line(
                    overlay,
                    (*streak_rgb, base_a),
                    (round(xm), round(ym)),
                    (round(x1), round(visible_head_y)),
                    max(1, line_width),
                )

            if hit_ledge is not None and splash_mult > 0.0:
                age = (head_y - hit_y) / max(drop_speed, 1.0)
                if 0.0 <= age <= splash_dur:
                    p = age / splash_dur
                    fade = (1.0 - p) * (1.0 - p)
                    hit_x = drop_sx + wind * hit_y
                    sp_a = min(
                        235,
                        max(14, round(255.0 * fade * splash_mult * preset.opacity * alpha_boost)),
                    )
                    rx = max(2, round((1.8 + 6.8 * preset.splash_scale * (p**0.65)) * s))
                    ry = max(1, round((1.5 + 0.6 * (1.0 - p)) * s))
                    ripple_rect = pygame.Rect(round(hit_x) - rx, round(hit_y) - ry, rx * 2, ry * 2)
                    pygame.draw.ellipse(
                        overlay,
                        (*splash_rgb, max(10, round(sp_a * 0.72))),
                        ripple_rect,
                        max(1, round(1.0 * s)),
                    )
                    s1 = _hash21(col * 5.3, cycle * 3.1 + layer_id)
                    s2 = _hash21(col * 8.1, cycle * 6.7 + layer_id)
                    s3 = _hash21(col * 2.9, cycle * 11.3 + layer_id)
                    velocities = (
                        (
                            -(24.0 + 20.0 * s1) * preset.splash_scale * s,
                            (52.0 + 26.0 * s2) * preset.splash_scale * s,
                        ),
                        (
                            (24.0 + 20.0 * s2) * preset.splash_scale * s,
                            (50.0 + 28.0 * s3) * preset.splash_scale * s,
                        ),
                        (
                            ((s3 - 0.5) * 26.0) * preset.splash_scale * s,
                            (68.0 + 26.0 * s1) * preset.splash_scale * s,
                        ),
                    )
                    drop_r = max(1, round((1.55 - 0.45 * p) * s))
                    for vx, vy in velocities:
                        dx = hit_x + vx * age
                        dy = hit_y - max(0.0, vy * age - 0.5 * gravity * age * age)
                        pygame.draw.circle(
                            overlay, (*splash_rgb, sp_a), (round(dx), round(dy)), drop_r
                        )

    surface.blit(overlay, (0, 0))
