from collections.abc import Mapping
from dataclasses import dataclass
import math
from typing import TYPE_CHECKING

import pygame

if TYPE_CHECKING:
    from dandy_ide.application.ide_service import IdeService

AMBIENT_VERTEX_SHADER_SOURCE = """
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


@dataclass(frozen=True)
class DeskMothsPreset:
    count: int
    glow: float
    size: float


DESK_MOTHS_PRESETS: dict[str, DeskMothsPreset] = {
    'single': DeskMothsPreset(count=1, glow=0.95, size=1.05),
    'pair': DeskMothsPreset(count=2, glow=1.00, size=1.00),
    'flock': DeskMothsPreset(count=5, glow=1.05, size=0.94),
}


def desk_moths_preset_for_level(level: str) -> DeskMothsPreset | None:
    return DESK_MOTHS_PRESETS.get(level.strip().lower())


def _rect_center(rect: object) -> tuple[float, float] | None:
    if isinstance(rect, pygame.Rect) and rect.width > 0 and rect.height > 0:
        return (float(rect.centerx), float(rect.centery))
    return None


def resolve_moth_focus_target(
    rects: Mapping[str, object] | None, ide: 'IdeService', *, active_field: str | None = None
) -> tuple[float, float] | None:
    """Resolve the keyboard-focused list item or active UI surface that Desk Moths orbit."""
    if not rects:
        return None

    palette = rects.get('palette')
    if isinstance(palette, Mapping):
        selected_item = ide.palette.palette.selected_item()
        rows = palette.get('rows')
        if selected_item is not None and isinstance(rows, list):
            for item_id, row_rect in rows:
                if item_id == selected_item.id:
                    center = _rect_center(row_rect)
                    if center is not None:
                        return center
        center = _rect_center(palette.get('input_rect')) or _rect_center(palette.get('rect'))
        if center is not None:
            return center

    repo_search = rects.get('repo_search')
    if isinstance(repo_search, Mapping):
        sel_idx = ide.explorer.explorer.repo_search.selected_index
        rows = repo_search.get('rows')
        if isinstance(rows, list):
            for match_idx, row_rect in rows:
                if match_idx == sel_idx:
                    center = _rect_center(row_rect)
                    if center is not None:
                        return center
        center = _rect_center(repo_search.get('query_input')) or _rect_center(
            repo_search.get('rect')
        )
        if center is not None:
            return center

    q_insp = rects.get('question_inspector')
    if isinstance(q_insp, Mapping):
        center = _rect_center(q_insp.get('answer_field')) or _rect_center(q_insp.get('rect'))
        if center is not None:
            return center

    d_insp = rects.get('deviation_inspector')
    if isinstance(d_insp, Mapping):
        center = _rect_center(d_insp.get('acknowledge')) or _rect_center(d_insp.get('rect'))
        if center is not None:
            return center

    settings_modal = rects.get('settings')
    if isinstance(settings_modal, Mapping):
        active_cat = settings_modal.get('active_top_category')
        cats = settings_modal.get('categories')
        if isinstance(cats, list):
            for cat_key, cat_rect in cats:
                if cat_key == active_cat:
                    center = _rect_center(cat_rect)
                    if center is not None:
                        return center
        center = _rect_center(settings_modal.get('rect'))
        if center is not None:
            return center

    keymap_modal = rects.get('keymap')
    if isinstance(keymap_modal, Mapping):
        center = _rect_center(keymap_modal.get('rect'))
        if center is not None:
            return center

    active_panel = ide.workspace.active_panel
    all_widgets = rects.get('widgets')
    panel_w = all_widgets.get(active_panel) if isinstance(all_widgets, Mapping) else None

    if isinstance(panel_w, Mapping):
        if active_panel == 'explore':
            explorer = ide.explorer.explorer
            if active_field == 'explore_search':
                center = _rect_center(panel_w.get('search')) or _rect_center(
                    panel_w.get('search_input')
                )
                if center is not None:
                    return center
            if explorer.is_history_mode:
                sel_sha = explorer.git_changes.selected_commit_sha
                commits = panel_w.get('commit_rows')
                if isinstance(commits, list):
                    for sha, row_rect in commits:
                        if sha == sel_sha:
                            center = _rect_center(row_rect)
                            if center is not None:
                                return center
            elif explorer.is_changes_mode:
                sel_key = explorer.git_changes.selected_key
                changes = panel_w.get('change_rows')
                if isinstance(changes, list):
                    for row_kind, identifier, row_rect in changes:
                        if row_kind != 'section' and identifier == sel_key:
                            center = _rect_center(row_rect)
                            if center is not None:
                                return center
            elif explorer.focus_area == 'viewer':
                center = _rect_center(panel_w.get('code_area'))
                if center is not None:
                    return center
            else:
                sel_path = explorer.selected_path
                tree_rows = panel_w.get('tree_rows')
                if isinstance(tree_rows, list):
                    for path, _is_dir, row_rect in tree_rows:
                        if path == sel_path:
                            center = _rect_center(row_rect)
                            if center is not None:
                                return center

        elif active_panel == 'discover':
            library = ide.discover.library
            if active_field == 'discover_input':
                center = _rect_center(panel_w.get('input'))
                if center is not None:
                    return center
            if active_field == 'discover_search':
                center = _rect_center(panel_w.get('search'))
                if center is not None:
                    return center
            if library.focus_area == 'chat':
                user_bubbles = panel_w.get('user_message_rects')
                if isinstance(user_bubbles, list) and user_bubbles:
                    center = _rect_center(user_bubbles[-1])
                    if center is not None:
                        return center
                center = _rect_center(panel_w.get('input')) or _rect_center(
                    panel_w.get('messages_area')
                )
                if center is not None:
                    return center
            sel_chat = library.selected_chat
            chat_rows = panel_w.get('chat_rows')
            if sel_chat is not None and isinstance(chat_rows, list):
                for chat_id, row_rect in chat_rows:
                    if chat_id == sel_chat.id:
                        center = _rect_center(row_rect)
                        if center is not None:
                            return center

        elif active_panel == 'spec':
            selected_spec = ide.planning.library.selected_spec
            if active_field == 'spec_search':
                center = _rect_center(panel_w.get('search'))
                if center is not None:
                    return center
            if active_field == 'spec_criterion':
                center = _rect_center(panel_w.get('criterion_field')) or _rect_center(
                    panel_w.get('criterion_input')
                )
                if center is not None:
                    return center
            if ide.workspace.spec_focus_area == 'detail' and selected_spec is not None:
                if selected_spec.has_unanswered_questions:
                    center = _rect_center(panel_w.get('question_banner'))
                    if center is not None:
                        return center
                center = _rect_center(panel_w.get('end_state_box')) or _rect_center(
                    panel_w.get('detail_header')
                )
                if center is not None:
                    return center
            cards = panel_w.get('cards')
            if selected_spec is not None and isinstance(cards, list):
                for spec_id, card_rect in cards:
                    if spec_id == selected_spec.id:
                        center = _rect_center(card_rect)
                        if center is not None:
                            return center

        elif active_panel == 'plan':
            selected_plan = ide.planning.library.selected_plan
            if active_field == 'plan_search':
                center = _rect_center(panel_w.get('search'))
                if center is not None:
                    return center
            if active_field == 'plan_steer':
                center = _rect_center(panel_w.get('steer_input'))
                if center is not None:
                    return center
            if active_field == 'plan_task_input':
                center = _rect_center(panel_w.get('new_task_input')) or _rect_center(
                    panel_w.get('task_input')
                )
                if center is not None:
                    return center
            if ide.workspace.plan_focus_area == 'tasks' and selected_plan is not None:
                sel_task_id = selected_plan.selected_task_id
                task_rows = panel_w.get('task_rows')
                if sel_task_id is not None and isinstance(task_rows, list):
                    for task_id, row_rect, *_rest in task_rows:
                        if task_id == sel_task_id:
                            center = _rect_center(row_rect)
                            if center is not None:
                                return center
            plan_rows = panel_w.get('plan_rows')
            if selected_plan is not None and isinstance(plan_rows, list):
                for plan_id, row_rect, *_rest in plan_rows:
                    if plan_id == selected_plan.id:
                        center = _rect_center(row_rect)
                        if center is not None:
                            return center
            cards = panel_w.get('cards')
            if selected_plan is not None and isinstance(cards, list):
                for plan_id, card_rect in cards:
                    if plan_id == selected_plan.id:
                        center = _rect_center(card_rect)
                        if center is not None:
                            return center

    panels = rects.get('panels')
    if isinstance(panels, Mapping):
        center = _rect_center(panels.get(active_panel))
        if center is not None:
            return center
    return None


DESK_MOTHS_FRAGMENT_SHADER_SOURCE = """
#version 330 core
uniform vec2 u_resolution;
uniform float u_time;
uniform float u_scale;
uniform int u_is_light;
uniform int u_count;
uniform float u_glow;
uniform float u_size;
uniform vec2 u_mouse;
uniform int u_mouse_active;

in vec2 v_pos;
out vec4 f_color;

vec2 moth_orbit_offset(int idx, float t, float scale, int mouse_active) {
    float fi = float(idx);
    float orbit_rx = ((mouse_active != 0) ? (38.0 + fi * 22.0) : (96.0 + fi * 32.0)) * scale;
    float orbit_ry = ((mouse_active != 0) ? (22.0 + fi * 14.0) : (64.0 + fi * 24.0)) * scale;
    float speed = 0.68 + 0.14 * mod(fi * 1.73, 1.0);
    float ph = fi * 2.17 + 0.6;
    float a = t * speed + ph;
    return vec2(
        cos(a) * orbit_rx + sin(a * 2.15 + fi) * 24.0 * scale,
        sin(a * 1.32 + 0.4) * orbit_ry + cos(a * 2.6 - fi) * 16.0 * scale
    );
}

vec2 moth_safe_anchor(int idx, vec2 res, float scale, vec2 mouse_pos, int mouse_active) {
    float fi = float(idx);
    vec2 idle_anchors[5] = vec2[5](
        vec2(0.72, 0.28),
        vec2(0.32, 0.62),
        vec2(0.54, 0.38),
        vec2(0.80, 0.66),
        vec2(0.24, 0.30)
    );
    float orbit_rx = ((mouse_active != 0) ? (38.0 + fi * 22.0) : (96.0 + fi * 32.0)) * scale;
    float orbit_ry = ((mouse_active != 0) ? (22.0 + fi * 14.0) : (64.0 + fi * 24.0)) * scale;
    vec2 raw_anchor = (mouse_active != 0) ? mouse_pos : (idle_anchors[idx % 5] * res);
    vec2 pad = min(vec2(orbit_rx + 46.0 * scale, orbit_ry + 38.0 * scale), res * 0.45);
    return clamp(raw_anchor, pad, max(res - pad, pad));
}

void main() {
    if (u_count <= 0) {
        discard;
    }
    float scale = max(0.5, u_scale);
    vec3 accum_rgb = vec3(0.0);
    float accum_a = 0.0;
    vec2 edge_min = vec2(18.0 * scale);
    vec2 edge_max = max(u_resolution - edge_min, vec2(20.0 * scale));
    float moth_r = 26.0 * scale * u_size;
    float moth_bound = moth_r * 1.65;
    float moth_bound2 = moth_bound * moth_bound;

    vec3 wing_palettes[5] = vec3[5](
        vec3(0.96, 0.88, 0.70),  // warm cream-ochre
        vec3(0.78, 0.92, 0.80),  // pale luna sage
        vec3(0.95, 0.80, 0.64),  // amber moth
        vec3(0.88, 0.84, 0.94),  // dusty lavender
        vec3(0.94, 0.91, 0.78)   // parchment ivory
    );

    for (int i = 0; i < 5; i++) {
        if (i >= u_count) {
            break;
        }
        float fi = float(i);
        vec2 safe_anchor = moth_safe_anchor(i, u_resolution, scale, u_mouse, u_mouse_active);
        vec2 offset_now = moth_orbit_offset(i, u_time, scale, u_mouse_active);
        vec2 pos = clamp(safe_anchor + offset_now, edge_min, edge_max);

        vec2 rel = v_pos - pos;
        float d_center2 = dot(rel, rel);
        float trail_bound = ((u_mouse_active != 0) ? (125.0 + fi * 28.0) : (185.0 + fi * 38.0)) * scale + moth_bound;
        if (d_center2 > trail_bound * trail_bound) {
            continue;
        }

        // Soft trailing golden dust motes
        for (int m = 1; m <= 4; m++) {
            float fm = float(m);
            vec2 m_pos = clamp(
                safe_anchor + moth_orbit_offset(i, u_time - fm * 0.13, scale, u_mouse_active),
                edge_min,
                edge_max
            );
            m_pos += vec2(sin(u_time * 3.0 + fm * 2.1 + fi), cos(u_time * 2.6 + fm * 1.7)) * 4.5 * scale;
            vec2 m_rel = v_pos - m_pos;
            float mr = (1.6 - fm * 0.22) * scale;
            float max_mr = mr + 1.2 * scale;
            float md2 = dot(m_rel, m_rel);
            if (md2 < max_mr * max_mr) {
                float ma = (1.0 - smoothstep(mr * 0.2, max_mr, sqrt(md2))) * (0.48 - fm * 0.09);
                if (ma > 0.005) {
                    vec3 dust_col = (u_is_light != 0) ? vec3(0.68, 0.48, 0.14) : vec3(1.0, 0.90, 0.64);
                    accum_rgb = mix(accum_rgb, dust_col, clamp(ma / max(accum_a + ma, 0.001), 0.0, 1.0));
                    accum_a = max(accum_a, ma);
                }
            }
        }

        // Quick bounding check before wing SDF and heading calculation
        if (d_center2 > moth_bound2) {
            continue;
        }
        float d_center = sqrt(d_center2);

        vec2 offset_prev = moth_orbit_offset(i, u_time - 0.04, scale, u_mouse_active);
        vec2 vel = offset_now - offset_prev;
        float vlen = length(vel);
        vec2 fwd = (vlen > 0.001) ? (vel / vlen) : vec2(1.0, 0.0);
        vec2 right = vec2(-fwd.y, fwd.x);

        // Warm subtle lantern glow around each moth
        float halo = exp(-d_center / (16.0 * scale * u_size)) * (u_is_light != 0 ? 0.10 : 0.22) * u_glow;
        vec3 halo_col = (u_is_light != 0) ? vec3(0.78, 0.56, 0.20) : vec3(1.0, 0.88, 0.58);
        if (halo > 0.004) {
            accum_rgb = mix(accum_rgb, halo_col, clamp(halo / max(accum_a + halo, 0.001), 0.0, 1.0));
            accum_a = max(accum_a, halo);
        }

        // Local coordinates: lx = forward along body, ly = lateral wing span
        float lx = dot(rel, fwd) / (scale * u_size);
        float ly = abs(dot(rel, right)) / (scale * u_size);

        // Animated flapping wing foreshortening
        float flap_freq = 13.5 + mod(fi * 2.3, 4.0);
        float flap = 0.34 + 0.66 * abs(sin(u_time * flap_freq + fi * 1.9));
        float wy = ly / max(flap, 0.22);

        // Forewing ellipse (slightly swept back)
        vec2 fw_p = vec2((lx - 1.2 + wy * 0.22) / 5.2, (wy - 6.8) / 6.4);
        float forewing = 1.0 - smoothstep(0.84, 1.04, length(fw_p));

        // Hindwing ellipse (tucked behind forewing)
        vec2 hw_p = vec2((lx + 4.2 + wy * 0.12) / 4.0, (wy - 4.4) / 4.2);
        float hindwing = 1.0 - smoothstep(0.82, 1.04, length(hw_p));

        float wings = max(forewing, hindwing * 0.92);

        // Fuzzy thorax/body along centerline
        vec2 body_p = vec2(lx / 6.4, ly / 1.55);
        float body = 1.0 - smoothstep(0.75, 1.08, length(body_p));

        // Delicate curved antennae extending forward
        float ant_d = abs(ly - (1.2 + max(0.0, lx - 5.2) * 0.55));
        float antennae = ((lx > 5.0 && lx < 10.5) ? (1.0 - smoothstep(0.35, 0.95, ant_d)) : 0.0) * 0.72;

        float moth_mask = max(max(wings * 0.86, body * 0.96), antennae);
        if (moth_mask > 0.01) {
            vec3 base_wing = wing_palettes[i % 5];
            vec3 body_col = vec3(0.36, 0.28, 0.20);
            if (u_is_light != 0) {
                base_wing = mix(base_wing * 0.62, vec3(0.42, 0.30, 0.16), 0.35);
                body_col = vec3(0.22, 0.16, 0.11);
            }
            // Subtle dark wingtip eyespot
            float eye_d = length(vec2(lx + 0.4, wy - 7.8));
            float eyespot = 1.0 - smoothstep(0.8, 1.9, eye_d);
            vec3 wing_col = mix(base_wing, body_col * 0.85, eyespot * 0.58);
            vec3 m_col = mix(wing_col, body_col, clamp(body + antennae * 0.6, 0.0, 1.0));
            accum_rgb = mix(accum_rgb, m_col, clamp(moth_mask / max(accum_a + moth_mask, 0.001), 0.0, 1.0));
            accum_a = max(accum_a, moth_mask * 0.90);
        }
    }

    if (accum_a <= 0.005) {
        discard;
    }
    f_color = vec4(accum_rgb, clamp(accum_a, 0.0, 0.92));
}
"""


def _moth_orbit_offset_cpu(
    moth_index: int, elapsed_seconds: float, scale: float, *, mouse_active: bool
) -> tuple[float, float]:
    if mouse_active:
        orbit_rx = (38.0 + moth_index * 22.0) * scale
        orbit_ry = (22.0 + moth_index * 14.0) * scale
    else:
        orbit_rx = (96.0 + moth_index * 32.0) * scale
        orbit_ry = (64.0 + moth_index * 24.0) * scale
    speed = 0.68 + 0.14 * ((moth_index * 1.73) % 1.0)
    phase = moth_index * 2.17 + 0.6
    angle = elapsed_seconds * speed + phase
    return (
        math.cos(angle) * orbit_rx + math.sin(angle * 2.15 + moth_index) * 24.0 * scale,
        math.sin(angle * 1.32 + 0.4) * orbit_ry + math.cos(angle * 2.6 - moth_index) * 16.0 * scale,
    )


def _moth_position_cpu(
    moth_index: int,
    elapsed_seconds: float,
    viewport_size: tuple[int, int],
    scale: float,
    mouse_pos: tuple[float, float] | None,
) -> tuple[float, float]:
    idle_anchors = ((0.72, 0.28), (0.32, 0.62), (0.54, 0.38), (0.80, 0.66), (0.24, 0.30))
    width, height = float(viewport_size[0]), float(viewport_size[1])
    mouse_active = mouse_pos is not None
    if mouse_pos is not None:
        raw_x, raw_y = mouse_pos
        orbit_rx = (38.0 + moth_index * 22.0) * scale
        orbit_ry = (22.0 + moth_index * 14.0) * scale
    else:
        fraction_x, fraction_y = idle_anchors[moth_index % 5]
        raw_x, raw_y = fraction_x * width, fraction_y * height
        orbit_rx = (96.0 + moth_index * 32.0) * scale
        orbit_ry = (64.0 + moth_index * 24.0) * scale
    pad_x = min(orbit_rx + 46.0 * scale, width * 0.45)
    pad_y = min(orbit_ry + 38.0 * scale, height * 0.45)
    anchor_x = max(pad_x, min(max(width - pad_x, pad_x), raw_x))
    anchor_y = max(pad_y, min(max(height - pad_y, pad_y), raw_y))
    off_x, off_y = _moth_orbit_offset_cpu(
        moth_index, elapsed_seconds, scale, mouse_active=mouse_active
    )
    edge = 18.0 * scale
    return (
        max(edge, min(max(width - edge, edge + 2.0), anchor_x + off_x)),
        max(edge, min(max(height - edge, edge + 2.0), anchor_y + off_y)),
    )


def desk_moths_bounds(
    *,
    level: str,
    time_seconds: float,
    resolution: tuple[int, int],
    scale: float = 1.0,
    mouse_pos: tuple[float, float] | None = None,
) -> pygame.Rect | None:
    """Compute tight screen-space bounds covering all active moths, halos, and dust trails."""
    preset = desk_moths_preset_for_level(level)
    if preset is None or preset.count <= 0:
        return None
    width, height = resolution
    if width <= 0 or height <= 0:
        return None
    resolved_scale = max(0.5, float(scale))
    moth_pad = 46.0 * resolved_scale * preset.size
    dust_pad = 10.0 * resolved_scale
    min_x = float(width)
    min_y = float(height)
    max_x = 0.0
    max_y = 0.0
    for moth_index in range(preset.count):
        pos_x, pos_y = _moth_position_cpu(
            moth_index, time_seconds, resolution, resolved_scale, mouse_pos
        )
        min_x = min(min_x, pos_x - moth_pad)
        max_x = max(max_x, pos_x + moth_pad)
        min_y = min(min_y, pos_y - moth_pad)
        max_y = max(max_y, pos_y + moth_pad)
        for mote_index in range(1, 5):
            mote_x, mote_y = _moth_position_cpu(
                moth_index, time_seconds - mote_index * 0.13, resolution, resolved_scale, mouse_pos
            )
            min_x = min(min_x, mote_x - dust_pad)
            max_x = max(max_x, mote_x + dust_pad)
            min_y = min(min_y, mote_y - dust_pad)
            max_y = max(max_y, mote_y + dust_pad)
    left = max(0, math.floor(min_x))
    top = max(0, math.floor(min_y))
    right = min(width, math.ceil(max_x))
    bottom = min(height, math.ceil(max_y))
    if right <= left or bottom <= top:
        return None
    return pygame.Rect(left, top, right - left, bottom - top)


_CPU_MOTHS_OVERLAY_SCRATCH: tuple[tuple[int, int], pygame.Surface] | None = None


def _scratch_moths_overlay(size: tuple[int, int]) -> pygame.Surface:
    global _CPU_MOTHS_OVERLAY_SCRATCH  # noqa: PLW0603
    if _CPU_MOTHS_OVERLAY_SCRATCH is not None and _CPU_MOTHS_OVERLAY_SCRATCH[0] == size:
        surface = _CPU_MOTHS_OVERLAY_SCRATCH[1]
        surface.fill((0, 0, 0, 0))
        return surface
    surface = pygame.Surface(size, pygame.SRCALPHA)
    _CPU_MOTHS_OVERLAY_SCRATCH = (size, surface)
    return surface


def render_desk_moths_cpu(
    surface: pygame.Surface,
    *,
    level: str,
    time_seconds: float,
    scale: float = 1.0,
    light_mode: bool = False,
    mouse_pos: tuple[float, float] | None = None,
) -> None:
    preset = desk_moths_preset_for_level(level)
    if preset is None:
        return
    size = surface.get_size()
    if size[0] <= 0 or size[1] <= 0:
        return
    s = max(0.5, float(scale))
    overlay = _scratch_moths_overlay(size)

    palettes_dark = (
        (245, 224, 178),
        (198, 235, 204),
        (242, 204, 163),
        (224, 214, 240),
        (240, 232, 199),
    )
    palettes_light = ((146, 108, 62), (88, 126, 94), (154, 104, 58), (118, 96, 140), (134, 114, 72))
    palettes = palettes_light if light_mode else palettes_dark
    body_rgb = (56, 40, 28) if light_mode else (98, 76, 54)
    dust_rgb = (176, 124, 36) if light_mode else (255, 230, 164)

    for i in range(preset.count):
        px, py = _moth_position_cpu(i, time_seconds, size, s, mouse_pos)
        now_ox, now_oy = _moth_orbit_offset_cpu(
            i, time_seconds, s, mouse_active=mouse_pos is not None
        )
        prev_ox, prev_oy = _moth_orbit_offset_cpu(
            i, time_seconds - 0.04, s, mouse_active=mouse_pos is not None
        )
        vx, vy = now_ox - prev_ox, now_oy - prev_oy
        vlen = math.hypot(vx, vy)
        fwd_x, fwd_y = (vx / vlen, vy / vlen) if vlen > 1e-3 else (1.0, 0.0)
        right_x, right_y = -fwd_y, fwd_x

        for m in range(1, 5):
            mx, my = _moth_position_cpu(i, time_seconds - m * 0.13, size, s, mouse_pos)
            mx += math.sin(time_seconds * 3.0 + m * 2.1 + i) * 4.5 * s
            my += math.cos(time_seconds * 2.6 + m * 1.7) * 4.5 * s
            mr = max(1, round((2.0 - m * 0.25) * s))
            ma = max(18, round(125 - m * 24))
            pygame.draw.circle(overlay, (*dust_rgb, ma), (round(mx), round(my)), mr)

        cx, cy = round(px), round(py)
        for ring_mult, ring_a in (
            (1.35, 8 if light_mode else 12),
            (0.95, 12 if light_mode else 18),
            (0.60, 16 if light_mode else 24),
        ):
            halo_r = max(4, round(18.0 * ring_mult * s * preset.size))
            pygame.draw.circle(overlay, (*dust_rgb, ring_a), (cx, cy), halo_r)

        flap_freq = 13.5 + ((i * 2.3) % 4.0)
        flap = 0.36 + 0.64 * abs(math.sin(time_seconds * flap_freq + i * 1.9))
        u = s * preset.size
        wing_rgb = palettes[i % len(palettes)]

        def _to_world(
            lx: float,
            ly: float,
            *,
            _px: float = px,
            _py: float = py,
            _fwd_x: float = fwd_x,
            _fwd_y: float = fwd_y,
            _right_x: float = right_x,
            _right_y: float = right_y,
            _scale: float = u,
        ) -> tuple[int, int]:
            wx = _px + (lx * _fwd_x + ly * _right_x) * _scale
            wy = _py + (lx * _fwd_y + ly * _right_y) * _scale
            return (round(wx), round(wy))

        for side in (-1.0, 1.0):
            fw_pts = [
                _to_world(3.2, side * 1.0 * flap),
                _to_world(5.6, side * 8.2 * flap),
                _to_world(0.5, side * 12.6 * flap),
                _to_world(-3.2, side * 9.8 * flap),
                _to_world(-1.8, side * 1.4 * flap),
            ]
            pygame.draw.polygon(overlay, (*wing_rgb, 212), fw_pts)
            hw_pts = [
                _to_world(-1.4, side * 1.2 * flap),
                _to_world(-3.0, side * 8.0 * flap),
                _to_world(-7.2, side * 6.4 * flap),
                _to_world(-6.4, side * 1.4 * flap),
            ]
            pygame.draw.polygon(overlay, (*wing_rgb, 185), hw_pts)
            eye_pos = _to_world(0.2, side * 7.6 * flap)
            pygame.draw.circle(overlay, (*body_rgb, 145), eye_pos, max(1, round(1.5 * u)))
            ant_a = _to_world(5.0, side * 0.9)
            ant_b = _to_world(9.6, side * 3.4)
            pygame.draw.line(overlay, (*body_rgb, 185), ant_a, ant_b, max(1, round(1.0 * s)))

        head_pt = _to_world(5.6, 0.0)
        tail_pt = _to_world(-6.2, 0.0)
        pygame.draw.line(overlay, (*body_rgb, 235), head_pt, tail_pt, max(2, round(3.0 * u)))

    surface.blit(overlay, (0, 0))
