from __future__ import annotations

from dataclasses import dataclass
import math
import struct
from typing import TYPE_CHECKING

import pygame

from dandy_ide.domain.workspace import PANEL_IDS
from dandy_ide.infrastructure.ambient_effects.desk_moths import resolve_moth_focus_target

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from dandy_ide.application.ide_service import IdeService

MAX_SYNAPSE_BOLTS = 8
MAX_SYNAPSE_SEGMENTS = 24
MIN_SYNAPSE_JUMP_PX = 18.0
DEFAULT_SYNAPSE_ACCENT: tuple[int, int, int] = (96, 165, 250)


@dataclass(frozen=True)
class SynapsePreset:
    mode: int
    duration: float
    travel_fraction: float
    intensity: float
    glow: float


SYNAPSE_PRESETS: dict[str, SynapsePreset] = {
    'pulse': SynapsePreset(mode=1, duration=0.68, travel_fraction=0.26, intensity=0.88, glow=1.00),
    'circuit': SynapsePreset(
        mode=2, duration=0.78, travel_fraction=0.30, intensity=0.92, glow=1.06
    ),
    'surge': SynapsePreset(mode=3, duration=0.86, travel_fraction=0.26, intensity=1.00, glow=1.18),
}


def synapse_preset_for_level(level: str) -> SynapsePreset | None:
    return SYNAPSE_PRESETS.get(level.strip().lower())


@dataclass(frozen=True)
class SynapseBolt:
    origin: tuple[float, float]
    target: tuple[float, float]
    born_at: float
    duration: float
    seed: float = 0.0


@dataclass(frozen=True)
class SynapseSegment:
    x0: float
    y0: float
    x1: float
    y1: float
    head_t: float
    fade: float
    is_terminal: bool
    seed: float


class SynapseTracker:
    """Tracks UI focus jumps and maintains the active ring buffer of Synapse laser bolts."""

    def __init__(self, *, max_bolts: int = MAX_SYNAPSE_BOLTS) -> None:
        self._max_bolts = max(1, int(max_bolts))
        self._last_anchor: tuple[float, float] | None = None
        self._last_focus_key: object | None = None
        self._bolts: list[SynapseBolt] = []
        self._jump_counter: int = 0

    def reset(self) -> None:
        self._last_anchor = None
        self._last_focus_key = None
        self._bolts.clear()

    @property
    def last_anchor(self) -> tuple[float, float] | None:
        return self._last_anchor

    def has_live_bolts(self, now: float) -> bool:
        self._prune(now)
        return bool(self._bolts)

    def step(
        self,
        target: tuple[float, float] | None,
        *,
        now: float,
        level: str,
        focus_key: object | None = None,
        scale: float = 1.0,
        animated: bool = True,
    ) -> tuple[SynapseBolt, ...]:
        preset = synapse_preset_for_level(level)
        if preset is None or not animated:
            self.reset()
            return ()

        self._prune(now)
        if target is not None:
            key_changed = focus_key is None or focus_key != self._last_focus_key
            if self._last_anchor is not None and key_changed:
                dx = target[0] - self._last_anchor[0]
                dy = target[1] - self._last_anchor[1]
                threshold = MIN_SYNAPSE_JUMP_PX * max(0.5, float(scale))
                if math.hypot(dx, dy) >= threshold:
                    self._jump_counter += 1
                    seed = ((self._jump_counter * 1.6180339887) % 1.0) * 6.2831853
                    self._bolts.append(
                        SynapseBolt(
                            origin=self._last_anchor,
                            target=target,
                            born_at=now,
                            duration=preset.duration,
                            seed=seed,
                        )
                    )
                    if len(self._bolts) > self._max_bolts:
                        self._bolts = self._bolts[-self._max_bolts :]
            self._last_anchor = target
            self._last_focus_key = focus_key

        return tuple(self._bolts)

    def _prune(self, now: float) -> None:
        if not self._bolts:
            return
        self._bolts = [
            bolt for bolt in self._bolts if 0.0 <= (now - bolt.born_at) < max(0.05, bolt.duration)
        ]


def _semantic_focus_key(
    rects: Mapping[str, object] | None, ide: IdeService, *, active_field: str | None = None
) -> tuple[object, ...]:
    """Build a stable semantic identity for the currently focused UI element."""
    if rects:
        if isinstance(rects.get('palette'), dict):
            selected_item = ide.palette.palette.selected_item()
            return ('palette', selected_item.id if selected_item is not None else None)
        if isinstance(rects.get('repo_search'), dict):
            return ('repo_search', ide.explorer.explorer.repo_search.selected_index)
        if isinstance(rects.get('question_inspector'), dict):
            return ('question_inspector', ide.workspace.inspected_question_id)
        if isinstance(rects.get('deviation_inspector'), dict):
            return ('deviation_inspector', ide.workspace.inspected_deviation_id)
        settings_modal = rects.get('settings')
        if isinstance(settings_modal, dict):
            return ('settings', settings_modal.get('active_top_category'))
        if isinstance(rects.get('keymap'), dict):
            return ('keymap', True)

    active_panel = ide.workspace.active_panel
    if active_panel == 'explore':
        explorer = ide.explorer.explorer
        if active_field:
            return ('explore', 'field', active_field)
        if explorer.is_history_mode:
            return ('explore', 'history', explorer.git_changes.selected_commit_sha)
        if explorer.is_changes_mode:
            return ('explore', 'changes', explorer.git_changes.selected_key)
        if explorer.focus_area == 'viewer':
            return ('explore', 'viewer', explorer.selected_file)
        return ('explore', 'tree', explorer.selected_path)
    if active_panel == 'discover':
        library = ide.discover.library
        if active_field:
            return ('discover', 'field', active_field)
        sel_chat = library.selected_chat
        return ('discover', library.focus_area, sel_chat.id if sel_chat is not None else None)
    if active_panel == 'spec':
        if active_field:
            return ('spec', 'field', active_field)
        sel_spec = ide.planning.library.selected_spec
        return (
            'spec',
            ide.workspace.spec_focus_area,
            sel_spec.id if sel_spec is not None else None,
        )
    if active_panel == 'plan':
        if active_field:
            return ('plan', 'field', active_field)
        sel_plan = ide.planning.library.selected_plan
        sel_task = sel_plan.selected_task_id if sel_plan is not None else None
        return (
            'plan',
            ide.workspace.plan_focus_area,
            sel_plan.id if sel_plan is not None else None,
            sel_task if ide.workspace.plan_focus_area == 'tasks' else None,
        )
    return (active_panel, active_field)


def _project_into_settled_panel(
    point: tuple[float, float], rects: Mapping[str, object], ide: IdeService
) -> tuple[float, float]:
    """Project a sliding panel point into the panel's final resting horizontal slot."""
    if not ide.workspace.is_panel_transitioning:
        return point
    for modal_key in (
        'palette',
        'repo_search',
        'question_inspector',
        'deviation_inspector',
        'settings',
        'keymap',
    ):
        if isinstance(rects.get(modal_key), dict):
            return point

    panels = rects.get('panels')
    if not isinstance(panels, dict):
        return point
    active_panel = ide.workspace.active_panel
    current_rect = panels.get(active_panel)
    if not isinstance(current_rect, pygame.Rect) or current_rect.width <= 0:
        return point

    top_bar = rects.get('top_bar')
    total_width = (
        int(top_bar.right)
        if isinstance(top_bar, pygame.Rect) and top_bar.right > 0
        else max((r.right for r in panels.values() if isinstance(r, pygame.Rect)), default=0)
    )
    if total_width <= 0:
        return point

    target_widths = ide.workspace.target_widths(total_width)
    target_left = 0
    for panel_id in PANEL_IDS:
        if panel_id == active_panel:
            break
        target_left += target_widths[panel_id]
    target_w = max(1, target_widths.get(active_panel, current_rect.width))

    rel_x = point[0] - float(current_rect.left)
    is_panel_center = abs(point[0] - float(current_rect.centerx)) <= 1.5
    in_detail_pane = (
        (active_panel == 'explore' and ide.explorer.explorer.focus_area == 'viewer')
        or (active_panel == 'discover' and ide.discover.library.focus_area == 'chat')
        or (active_panel == 'spec' and ide.workspace.spec_focus_area == 'detail')
        or (active_panel == 'plan' and ide.workspace.plan_focus_area == 'tasks')
    )
    if is_panel_center or in_detail_pane:
        ratio = max(0.0, min(1.0, rel_x / max(1.0, float(current_rect.width))))
        projected_x = float(target_left) + ratio * float(target_w)
    else:
        projected_x = float(target_left) + rel_x
    pad = min(16.0, target_w * 0.25)
    settled_x = max(float(target_left) + pad, min(float(target_left + target_w) - pad, projected_x))
    return (settled_x, point[1])


def resolve_synapse_focus(
    rects: Mapping[str, object] | None, ide: IdeService, *, active_field: str | None = None
) -> tuple[tuple[object, ...] | None, tuple[float, float] | None]:
    """Resolve the semantic focus key and settled screen target for Synapse jumps."""
    if not rects:
        return (None, None)

    point = resolve_moth_focus_target(rects, ide, active_field=active_field)
    if point is None:
        return (None, None)
    key = _semantic_focus_key(rects, ide, active_field=active_field)
    settled_point = _project_into_settled_panel(point, rects, ide)
    return (key, settled_point)


def route_synapse_polyline(
    origin: tuple[float, float], target: tuple[float, float], *, mode: int
) -> tuple[tuple[float, float], ...]:
    """Build the control points from ``origin`` to ``target`` for the active Synapse mode."""
    x0, y0 = origin
    x1, y1 = target
    if mode != 2:
        return (origin, target)

    dx = x1 - x0
    dy = y1 - y0
    adx = abs(dx)
    ady = abs(dy)
    if min(adx, ady) < 10.0:
        return (origin, target)

    # 45-degree chamfered PCB/circuit trace: straight run + crisp 45-degree elbow into target.
    if adx >= ady:
        diag = ady
        sx = 1.0 if dx >= 0.0 else -1.0
        bend_x = x1 - sx * diag
        if abs(bend_x - x0) < 6.0:
            return (origin, target)
        return (origin, (bend_x, y0), target)

    diag = adx
    sy = 1.0 if dy >= 0.0 else -1.0
    bend_y = y1 - sy * diag
    if abs(bend_y - y0) < 6.0:
        return (origin, target)
    return (origin, (x0, bend_y), target)


def expand_synapse_segments(
    bolts: Sequence[SynapseBolt], *, now: float, preset: SynapsePreset
) -> tuple[SynapseSegment, ...]:
    """Expand live Synapse bolts into timed, render-ready polyline segments."""
    segments: list[SynapseSegment] = []
    travel_frac = max(0.08, min(0.85, preset.travel_fraction))

    for bolt in bolts:
        age = now - bolt.born_at
        if age < 0.0 or age >= bolt.duration or bolt.duration <= 0.0:
            continue
        norm_age = age / bolt.duration
        # Fast eased photon travel across the full path during the first travel_frac of life.
        raw_travel = min(1.0, norm_age / travel_frac)
        eased_travel = 1.0 - (1.0 - raw_travel) ** 3
        # Smooth phosphor decay after arrival (holds bright briefly, then fades cleanly).
        if norm_age <= travel_frac:
            fade = 0.85 + 0.15 * raw_travel
        else:
            tail_t = (norm_age - travel_frac) / max(1e-4, 1.0 - travel_frac)
            fade = (1.0 - tail_t) ** 1.65

        points = route_synapse_polyline(bolt.origin, bolt.target, mode=preset.mode)
        leg_lengths = [
            max(1e-4, math.hypot(points[i + 1][0] - points[i][0], points[i + 1][1] - points[i][1]))
            for i in range(len(points) - 1)
        ]
        total_length = sum(leg_lengths)
        if total_length <= 1e-3:
            continue

        covered = 0.0
        for idx, leg_len in enumerate(leg_lengths):
            start_frac = covered / total_length
            end_frac = (covered + leg_len) / total_length
            covered += leg_len
            if eased_travel <= start_frac:
                continue
            head_t = min(1.0, (eased_travel - start_frac) / max(1e-4, end_frac - start_frac))
            segments.append(
                SynapseSegment(
                    x0=points[idx][0],
                    y0=points[idx][1],
                    x1=points[idx + 1][0],
                    y1=points[idx + 1][1],
                    head_t=head_t,
                    fade=fade,
                    is_terminal=(idx == len(leg_lengths) - 1),
                    seed=bolt.seed + idx * 1.37,
                )
            )

    if len(segments) > MAX_SYNAPSE_SEGMENTS:
        segments = segments[-MAX_SYNAPSE_SEGMENTS:]
    return tuple(segments)


def pack_synapse_segments(segments: Sequence[SynapseSegment]) -> tuple[int, bytes, bytes]:
    """Pack up to ``MAX_SYNAPSE_SEGMENTS`` into GLSL vec4 uniform arrays."""
    clamped = list(segments[:MAX_SYNAPSE_SEGMENTS])
    count = len(clamped)
    seg_floats: list[float] = []
    meta_floats: list[float] = []
    for seg in clamped:
        seg_floats.extend((float(seg.x0), float(seg.y0), float(seg.x1), float(seg.y1)))
        meta_floats.extend(
            (float(seg.head_t), float(seg.fade), 1.0 if seg.is_terminal else 0.0, float(seg.seed))
        )
    pad = MAX_SYNAPSE_SEGMENTS - count
    if pad > 0:
        seg_floats.extend((0.0, 0.0, 0.0, 0.0) * pad)
        meta_floats.extend((0.0, 0.0, 0.0, 0.0) * pad)
    return (
        count,
        struct.pack(f'<{MAX_SYNAPSE_SEGMENTS * 4}f', *seg_floats),
        struct.pack(f'<{MAX_SYNAPSE_SEGMENTS * 4}f', *meta_floats),
    )


def synapse_segments_bounds(
    segments: Sequence[SynapseSegment],
    *,
    scale: float,
    resolution: tuple[int, int],
    focus_pos: tuple[float, float] | None = None,
) -> pygame.Rect | None:
    """Compute tight screen-space bounds covering all active Synapse laser segments and sparks."""
    if not segments:
        return None
    width, height = resolution
    if width <= 0 or height <= 0:
        return None
    margin = 44.0 * max(0.5, float(scale))
    min_x = float(width)
    min_y = float(height)
    max_x = 0.0
    max_y = 0.0
    for segment in segments:
        end_x = segment.x0 + (segment.x1 - segment.x0) * segment.head_t
        end_y = segment.y0 + (segment.y1 - segment.y0) * segment.head_t
        min_x = min(min_x, segment.x0, end_x)
        max_x = max(max_x, segment.x0, end_x)
        min_y = min(min_y, segment.y0, end_y)
        max_y = max(max_y, segment.y0, end_y)
        if segment.is_terminal:
            min_x = min(min_x, segment.x1)
            max_x = max(max_x, segment.x1)
            min_y = min(min_y, segment.y1)
            max_y = max(max_y, segment.y1)
    if focus_pos is not None:
        min_x = min(min_x, focus_pos[0])
        max_x = max(max_x, focus_pos[0])
        min_y = min(min_y, focus_pos[1])
        max_y = max(max_y, focus_pos[1])
    left = max(0, math.floor(min_x - margin))
    top = max(0, math.floor(min_y - margin))
    right = min(width, math.ceil(max_x + margin))
    bottom = min(height, math.ceil(max_y + margin))
    if right <= left or bottom <= top:
        return None
    return pygame.Rect(left, top, right - left, bottom - top)


def synapse_theme_palette(
    accent: tuple[int, int, int], *, light_mode: bool
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Derive primary laser glow & crisp core RGB triples (0..1) from the active theme accent."""
    r = max(0.0, min(1.0, accent[0] / 255.0))
    g = max(0.0, min(1.0, accent[1] / 255.0))
    b = max(0.0, min(1.0, accent[2] / 255.0))
    if light_mode:
        primary = (r * 0.88, g * 0.88, b * 0.88)
        core = (r * 0.58 + 0.42, g * 0.58 + 0.42, b * 0.58 + 0.42)
        return (primary, core)
    primary = (min(1.0, r * 1.06), min(1.0, g * 1.06), min(1.0, b * 1.06))
    core = (r * 0.28 + 0.72, g * 0.28 + 0.72, b * 0.28 + 0.72)
    return (primary, core)


SYNAPSE_FRAGMENT_SHADER_SOURCE = f"""
#version 330 core
uniform vec2 u_resolution;
uniform float u_time;
uniform float u_scale;
uniform int u_is_light;
uniform int u_mode;
uniform float u_intensity;
uniform float u_glow;
uniform vec3 u_accent;
uniform vec3 u_core;
uniform vec2 u_focus;
uniform int u_focus_active;
uniform int u_segment_count;
uniform vec4 u_segments[{MAX_SYNAPSE_SEGMENTS}];
uniform vec4 u_seg_meta[{MAX_SYNAPSE_SEGMENTS}];

in vec2 v_pos;
out vec4 f_color;

void main() {{
    float scale = max(0.5, u_scale);
    vec2 p = v_pos;

    vec3 accum_rgb = vec3(0.0);
    float accum_a = 0.0;

    int count = min(u_segment_count, {MAX_SYNAPSE_SEGMENTS});
    for (int i = 0; i < {MAX_SYNAPSE_SEGMENTS}; i++) {{
        if (i >= count) {{
            break;
        }}
        vec4 seg = u_segments[i];
        vec4 meta = u_seg_meta[i];
        vec2 a = seg.xy;
        vec2 b = seg.zw;
        float head_t = clamp(meta.x, 0.0, 1.0);
        float fade = clamp(meta.y, 0.0, 1.0);
        float is_terminal = meta.z;
        float seed = meta.w;

        if (fade <= 0.004 || head_t <= 0.002) {{
            continue;
        }}

        vec2 ab = b - a;
        float len2 = dot(ab, ab);
        if (len2 < 1.0) {{
            continue;
        }}
        float seg_len = sqrt(len2);
        vec2 active_b = a + ab * head_t;

        // Cheap axis-aligned bounding box early-out per segment.
        float margin = 38.0 * scale;
        vec2 bb_min = min(a, active_b) - vec2(margin);
        vec2 bb_max = max(a, active_b) + vec2(margin);
        if (p.x < bb_min.x || p.x > bb_max.x || p.y < bb_min.y || p.y > bb_max.y) {{
            continue;
        }}

        vec2 dir = ab / seg_len;
        vec2 perp = vec2(-dir.y, dir.x);
        float active_len = seg_len * head_t;
        vec2 pa = p - a;
        float proj = clamp(dot(pa, dir), 0.0, active_len);
        vec2 closest = a + dir * proj;
        float dist = length(p - closest);
        float t_along = proj / max(1.0, active_len);

        // Wake tapers slightly behind the leading head so the jump reads directionally.
        float wake = mix(0.42, 1.0, pow(t_along, 0.65));

        float core_w = (u_mode == 3 ? 1.55 : 1.35) * scale;
        float halo_w = (u_mode == 3 ? 8.8 : 7.0) * scale * u_glow;
        float d_core = dist / core_w;
        float core = exp(-(d_core * d_core));
        float halo = exp(-dist / halo_w) * 0.52;

        float beam_core = core * wake * fade * u_intensity;
        float beam_halo = halo * wake * fade * u_intensity;

        // Surge mode adds a crisp crackling secondary neural filament around the main laser.
        if (u_mode == 3) {{
            float env = sin(t_along * 3.14159265);
            float wave = (
                sin(t_along * 26.0 - u_time * 34.0 + seed) * 0.65
                + sin(t_along * 52.0 + u_time * 48.0 - seed * 1.7) * 0.35
            ) * (5.2 * scale) * env;
            float signed_perp = dot(p - closest, perp);
            float arc_dist = abs(signed_perp - wave);
            float d_arc = arc_dist / (1.05 * scale);
            float arc_core = exp(-(d_arc * d_arc)) * 0.72 * fade * env;
            float arc_halo = exp(-arc_dist / (4.4 * scale)) * 0.24 * fade * env;
            beam_core += arc_core * u_intensity;
            beam_halo += arc_halo * u_intensity;
        }}

        // Leading photon head orb while traveling.
        float head_dist = length(p - active_b);
        float head_boost = (head_t < 0.995) ? 1.0 : (0.55 * fade);
        float d_head = head_dist / (3.2 * scale);
        float head_core = exp(-(d_head * d_head)) * head_boost * fade * u_intensity;
        float head_halo = exp(-head_dist / (11.5 * scale * u_glow)) * 0.42 * head_boost * fade * u_intensity;

        // Origin / elbow synapse node glint.
        float origin_dist = length(p - a);
        float d_origin = origin_dist / (2.8 * scale);
        float node_glint = exp(-(d_origin * d_origin)) * 0.45 * fade * u_intensity;

        // Landing impact ring + optional Surge radial sparks at the terminal focus point.
        float ring_contrib = 0.0;
        float spark_contrib = 0.0;
        if (is_terminal > 0.5 && head_t >= 0.96) {{
            float land_d = length(p - b);
            float expand = 1.0 - fade;
            float ring_r = (5.0 + expand * 24.0) * scale;
            float ring_w = (1.65 * scale);
            float d_ring = (land_d - ring_r) / ring_w;
            ring_contrib = exp(-(d_ring * d_ring)) * fade * 0.78 * u_intensity;

            if (u_mode == 3 && land_d > 2.0 * scale && land_d < 34.0 * scale) {{
                vec2 rel = p - b;
                float ang = atan(rel.y, rel.x) + seed;
                float rays = pow(max(0.0, cos(ang * 6.0)), 14.0);
                float ray_r = (7.0 + expand * 22.0) * scale;
                float d_ray = (land_d - ray_r) / (5.5 * scale);
                float ray_env = exp(-(d_ray * d_ray));
                spark_contrib = rays * ray_env * fade * 0.85 * u_intensity;
            }}
        }}

        float c_weight = min(1.35, beam_core + head_core + node_glint + spark_contrib * 0.7);
        float h_weight = min(1.25, beam_halo + head_halo + ring_contrib + spark_contrib * 0.5);

        vec3 seg_rgb = u_accent * h_weight + u_core * c_weight;
        float seg_a = clamp(h_weight * 0.82 + c_weight * 0.92, 0.0, 1.0);
        accum_rgb += seg_rgb;
        accum_a = max(accum_a, seg_a);
    }}

    // Subtle crisp focus anchor lock while a recent jump is settling.
    if (u_focus_active != 0 && accum_a > 0.02) {{
        float fd = length(p - u_focus);
        float anchor_glow = exp(-pow(fd / (3.0 * scale), 2.0)) * 0.35 * accum_a;
        accum_rgb += u_core * anchor_glow;
        accum_a = max(accum_a, anchor_glow);
    }}

    if (accum_a <= 0.004) {{
        discard;
    }}

    vec3 out_rgb = clamp(accum_rgb / max(0.65, accum_a), 0.0, 1.0);
    float out_a = clamp(accum_a * (u_is_light != 0 ? 0.88 : 0.95), 0.0, 0.96);
    f_color = vec4(out_rgb, out_a);
}}
"""


def _scaled_rgb(rgb: tuple[float, float, float]) -> tuple[int, int, int]:
    return (
        max(0, min(255, round(rgb[0] * 255.0))),
        max(0, min(255, round(rgb[1] * 255.0))),
        max(0, min(255, round(rgb[2] * 255.0))),
    )


_CPU_SYNAPSE_OVERLAY_SCRATCH: tuple[tuple[int, int], pygame.Surface] | None = None


def _scratch_synapse_overlay(size: tuple[int, int]) -> pygame.Surface:
    global _CPU_SYNAPSE_OVERLAY_SCRATCH  # noqa: PLW0603
    if _CPU_SYNAPSE_OVERLAY_SCRATCH is not None and _CPU_SYNAPSE_OVERLAY_SCRATCH[0] == size:
        surface = _CPU_SYNAPSE_OVERLAY_SCRATCH[1]
        surface.fill((0, 0, 0, 0))
        return surface
    surface = pygame.Surface(size, pygame.SRCALPHA)
    _CPU_SYNAPSE_OVERLAY_SCRATCH = (size, surface)
    return surface


def render_synapse_cpu(
    surface: pygame.Surface,
    *,
    level: str,
    bolts: Sequence[SynapseBolt],
    time_seconds: float,
    scale: float = 1.0,
    light_mode: bool = False,
    accent_color: tuple[int, int, int] = DEFAULT_SYNAPSE_ACCENT,
    focus_pos: tuple[float, float] | None = None,
) -> None:
    """CPU/headless renderer for Synapse laser jumps matching the GLSL fragment shader."""
    preset = synapse_preset_for_level(level)
    if preset is None or not bolts:
        return

    segments = expand_synapse_segments(bolts, now=time_seconds, preset=preset)
    if not segments:
        return

    width, height = surface.get_size()
    if width <= 0 or height <= 0:
        return

    s = max(0.5, float(scale))
    primary_f, core_f = synapse_theme_palette(accent_color, light_mode=light_mode)
    primary = _scaled_rgb(primary_f)
    core = _scaled_rgb(core_f)

    overlay = _scratch_synapse_overlay((width, height))
    alpha_scale = (0.88 if light_mode else 0.96) * preset.intensity

    for seg in segments:
        ax, ay = seg.x0, seg.y0
        bx = seg.x0 + (seg.x1 - seg.x0) * seg.head_t
        by = seg.y0 + (seg.y1 - seg.y0) * seg.head_t
        fade = seg.fade
        if fade <= 0.01:
            continue

        p0 = (round(ax), round(ay))
        p1 = (round(bx), round(by))

        # Multi-pass translucent glow beam + crisp hot inner core.
        outer_w = max(4, round(9.5 * s * preset.glow))
        mid_w = max(2, round(4.5 * s * preset.glow))
        core_w = max(1, round(1.8 * s))

        outer_a = max(0, min(255, round(54 * fade * alpha_scale)))
        mid_a = max(0, min(255, round(128 * fade * alpha_scale)))
        core_a = max(0, min(255, round(235 * fade * alpha_scale)))

        pygame.draw.line(overlay, (*primary, outer_a), p0, p1, outer_w)
        pygame.draw.line(overlay, (*primary, mid_a), p0, p1, mid_w)
        pygame.draw.line(overlay, (*core, core_a), p0, p1, core_w)

        # Surge mode secondary electric filament polyline.
        if preset.mode == 3:
            dx = bx - ax
            dy = by - ay
            seg_len = math.hypot(dx, dy)
            if seg_len >= 12.0 * s:
                nx = -dy / seg_len
                ny = dx / seg_len
                steps = max(6, min(22, round(seg_len / (16.0 * s))))
                arc_pts: list[tuple[int, int]] = []
                for step_i in range(steps + 1):
                    t = step_i / float(steps)
                    env = math.sin(t * math.pi)
                    wave = (
                        (
                            math.sin(t * 26.0 - time_seconds * 34.0 + seg.seed) * 0.65
                            + math.sin(t * 52.0 + time_seconds * 48.0 - seg.seed * 1.7) * 0.35
                        )
                        * (5.2 * s)
                        * env
                    )
                    px = ax + dx * t + nx * wave
                    py = ay + dy * t + ny * wave
                    arc_pts.append((round(px), round(py)))
                arc_halo_a = max(0, min(255, round(86 * fade * alpha_scale)))
                arc_core_a = max(0, min(255, round(195 * fade * alpha_scale)))
                pygame.draw.lines(
                    overlay, (*primary, arc_halo_a), False, arc_pts, max(2, round(3.0 * s))
                )
                pygame.draw.lines(
                    overlay, (*core, arc_core_a), False, arc_pts, max(1, round(1.2 * s))
                )

        # Origin / elbow node dot.
        node_r = max(2, round(3.0 * s))
        node_a = max(0, min(255, round(130 * fade * alpha_scale)))
        pygame.draw.circle(overlay, (*core, node_a), p0, node_r)

        # Photon head orb.
        head_boost = 1.0 if seg.head_t < 0.995 else (0.65 * fade)
        head_halo_r = max(4, round(8.5 * s * preset.glow))
        head_core_r = max(2, round(3.2 * s))
        pygame.draw.circle(
            overlay,
            (*primary, max(0, min(255, round(96 * fade * head_boost * alpha_scale)))),
            p1,
            head_halo_r,
        )
        pygame.draw.circle(
            overlay,
            (*core, max(0, min(255, round(240 * fade * head_boost * alpha_scale)))),
            p1,
            head_core_r,
        )

        # Landing shockwave ring + Surge spark burst at terminal target.
        if seg.is_terminal and seg.head_t >= 0.96:
            expand = 1.0 - fade
            ring_r = max(4, round((5.0 + expand * 24.0) * s))
            ring_w = max(1, round(1.8 * s))
            ring_a = max(0, min(255, round(185 * fade * alpha_scale)))
            pygame.draw.circle(overlay, (*primary, ring_a), p1, ring_r, ring_w)
            if preset.mode == 3:
                spark_a = max(0, min(255, round(210 * fade * alpha_scale)))
                inner_r = (6.0 + expand * 12.0) * s
                outer_r = (13.0 + expand * 22.0) * s
                for ray_idx in range(6):
                    ang = seg.seed + ray_idx * (math.pi / 3.0)
                    ca = math.cos(ang)
                    sa = math.sin(ang)
                    sp0 = (round(bx + ca * inner_r), round(by + sa * inner_r))
                    sp1 = (round(bx + ca * outer_r), round(by + sa * outer_r))
                    pygame.draw.line(overlay, (*core, spark_a), sp0, sp1, max(1, round(1.4 * s)))

    if focus_pos is not None:
        fx, fy = round(focus_pos[0]), round(focus_pos[1])
        pygame.draw.circle(
            overlay,
            (*core, max(0, min(255, round(95 * alpha_scale)))),
            (fx, fy),
            max(2, round(3.0 * s)),
        )

    surface.blit(overlay, (0, 0))
