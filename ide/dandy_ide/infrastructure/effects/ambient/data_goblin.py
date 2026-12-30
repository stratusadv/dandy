from __future__ import annotations

from dataclasses import dataclass
import math
import struct

import pygame

MAX_GOBLINS = 3
MAX_BINARY_PARTICLES = 56
_FOCUS_RETARGET_DISTANCE_PX = 34.0
_WAYPOINT_ARRIVAL_RADIUS_PX = 10.0
_BINARY_GRAVITY_PX_PER_SEC2 = 150.0


@dataclass(frozen=True)
class DataGoblinPreset:
    count: int
    walk_speed: float
    dig_duration_min: float
    dig_duration_max: float
    trail_spacing: float
    dig_emit_interval: float
    particle_lifetime_scale: float
    binary_intensity: float
    wander_radius: float
    size: float
    intensity: float


DATA_GOBLIN_PRESETS: dict[str, DataGoblinPreset] = {
    'prospector': DataGoblinPreset(
        count=1,
        walk_speed=108.0,
        dig_duration_min=1.0,
        dig_duration_max=1.6,
        trail_spacing=46.0,
        dig_emit_interval=0.36,
        particle_lifetime_scale=0.68,
        binary_intensity=0.62,
        wander_radius=120.0,
        size=0.96,
        intensity=0.92,
    ),
    'hoarder': DataGoblinPreset(
        count=1,
        walk_speed=142.0,
        dig_duration_min=1.9,
        dig_duration_max=2.9,
        trail_spacing=17.0,
        dig_emit_interval=0.11,
        particle_lifetime_scale=1.10,
        binary_intensity=1.00,
        wander_radius=162.0,
        size=1.08,
        intensity=1.00,
    ),
    'swarm': DataGoblinPreset(
        count=3,
        walk_speed=150.0,
        dig_duration_min=1.4,
        dig_duration_max=2.4,
        trail_spacing=21.0,
        dig_emit_interval=0.15,
        particle_lifetime_scale=0.95,
        binary_intensity=0.95,
        wander_radius=184.0,
        size=0.96,
        intensity=1.00,
    ),
}


def data_goblin_preset_for_level(level: str) -> DataGoblinPreset | None:
    return DATA_GOBLIN_PRESETS.get(level.strip().lower())


@dataclass(frozen=True)
class GoblinSprite:
    x: float
    y: float
    facing: float
    digging: bool
    phase: float
    size: float
    tint_index: int


@dataclass(frozen=True)
class BinaryParticle:
    x: float
    y: float
    bit: int
    age: float
    lifetime: float
    dug: bool
    size: float
    seed: float

    @property
    def life_progress(self) -> float:
        if self.lifetime <= 0.0:
            return 1.0
        return max(0.0, min(1.0, self.age / self.lifetime))


@dataclass(frozen=True)
class DataGoblinSnapshot:
    goblins: tuple[GoblinSprite, ...] = ()
    particles: tuple[BinaryParticle, ...] = ()


@dataclass
class _GoblinActor:
    x: float
    y: float
    waypoint_x: float
    waypoint_y: float
    facing: float
    digging: bool
    dig_remaining: float
    phase: float
    step_distance: float
    dig_emit_elapsed: float
    tint_index: int
    hop_counter: int = 0


@dataclass
class _LiveBinaryParticle:
    x: float
    y: float
    velocity_x: float
    velocity_y: float
    bit: int
    age: float
    lifetime: float
    dug: bool
    size: float
    seed: float


def _hash_unit(value: float) -> float:
    raw = math.sin(value * 127.1 + 311.7) * 43758.5453123
    return raw - math.floor(raw)


def _clamp_point(
    point_x: float, point_y: float, viewport_size: tuple[int, int], margin: float
) -> tuple[float, float]:
    width = max(1.0, float(viewport_size[0]))
    height = max(1.0, float(viewport_size[1]))
    safe_margin_x = min(margin, width * 0.42)
    safe_margin_y = min(margin, height * 0.42)
    clamped_x = max(safe_margin_x, min(width - safe_margin_x, point_x))
    clamped_y = max(safe_margin_y, min(height - safe_margin_y, point_y))
    return (clamped_x, clamped_y)


class DataGoblinTracker:
    """Simulates wandering Data Goblins that track focus, drop binary trails, and dig up bits."""

    def __init__(self, *, max_particles: int = MAX_BINARY_PARTICLES) -> None:
        self._max_particles = max(8, int(max_particles))
        self._actors: list[_GoblinActor] = []
        self._particles: list[_LiveBinaryParticle] = []
        self._last_time: float | None = None
        self._last_focus_key: object | None = None
        self._anchor: tuple[float, float] | None = None
        self._bit_counter: int = 0

    def reset(self) -> None:
        self._actors.clear()
        self._particles.clear()
        self._last_time = None
        self._last_focus_key = None
        self._anchor = None

    @property
    def anchor(self) -> tuple[float, float] | None:
        return self._anchor

    def step(
        self,
        target: tuple[float, float] | None,
        *,
        now: float,
        level: str,
        viewport_size: tuple[int, int],
        focus_key: object | None = None,
        scale: float = 1.0,
        animated: bool = True,
    ) -> DataGoblinSnapshot:
        preset = data_goblin_preset_for_level(level)
        if preset is None:
            self.reset()
            return DataGoblinSnapshot()

        resolved_scale = max(0.5, float(scale))
        margin = 26.0 * resolved_scale
        fallback_anchor = (viewport_size[0] * 0.52, viewport_size[1] * 0.46)
        resolved_target = (
            _clamp_point(target[0], target[1], viewport_size, margin)
            if target is not None
            else (self._anchor if self._anchor is not None else fallback_anchor)
        )

        focus_jumped = self._detect_focus_jump(
            resolved_target, focus_key=focus_key, scale=resolved_scale
        )
        self._anchor = resolved_target
        self._last_focus_key = focus_key

        self._sync_actor_count(
            preset=preset,
            anchor=resolved_target,
            viewport_size=viewport_size,
            scale=resolved_scale,
            margin=margin,
        )

        if focus_jumped:
            self._retarget_actors_for_focus(
                anchor=resolved_target,
                viewport_size=viewport_size,
                scale=resolved_scale,
                margin=margin,
            )

        if self._last_time is None or not animated:
            self._last_time = now
            return self._build_snapshot(preset)

        delta_seconds = max(0.0, min(0.1, now - self._last_time))
        self._last_time = now
        if delta_seconds <= 0.0:
            return self._build_snapshot(preset)

        self._advance_particles(delta_seconds, scale=resolved_scale)
        for actor_index, actor in enumerate(self._actors):
            self._advance_actor(
                actor,
                actor_index=actor_index,
                delta_seconds=delta_seconds,
                preset=preset,
                anchor=resolved_target,
                viewport_size=viewport_size,
                scale=resolved_scale,
                margin=margin,
            )
        return self._build_snapshot(preset)

    def _detect_focus_jump(
        self, resolved_target: tuple[float, float], *, focus_key: object | None, scale: float
    ) -> bool:
        if self._anchor is None:
            return False
        if focus_key is not None and focus_key != self._last_focus_key:
            return True
        distance = math.hypot(
            resolved_target[0] - self._anchor[0], resolved_target[1] - self._anchor[1]
        )
        return distance >= _FOCUS_RETARGET_DISTANCE_PX * scale

    def _sync_actor_count(
        self,
        *,
        preset: DataGoblinPreset,
        anchor: tuple[float, float],
        viewport_size: tuple[int, int],
        scale: float,
        margin: float,
    ) -> None:
        while len(self._actors) > preset.count:
            self._actors.pop()
        while len(self._actors) < preset.count:
            actor_index = len(self._actors)
            spawn_angle = actor_index * 2.15 + 0.75
            spawn_distance = (62.0 + actor_index * 26.0) * scale
            spawn_x, spawn_y = _clamp_point(
                anchor[0] + math.cos(spawn_angle) * spawn_distance,
                anchor[1] + math.sin(spawn_angle) * (spawn_distance * 0.65),
                viewport_size,
                margin,
            )
            waypoint_x, waypoint_y = self._pick_waypoint(
                anchor=anchor,
                actor_index=actor_index,
                hop_counter=1,
                radius_min=20.0 * scale,
                radius_max=max(44.0, preset.wander_radius * 0.55) * scale,
                viewport_size=viewport_size,
                margin=margin,
            )
            facing = 1.0 if waypoint_x >= spawn_x else -1.0
            self._actors.append(
                _GoblinActor(
                    x=spawn_x,
                    y=spawn_y,
                    waypoint_x=waypoint_x,
                    waypoint_y=waypoint_y,
                    facing=facing,
                    digging=False,
                    dig_remaining=0.0,
                    phase=actor_index * 1.4,
                    step_distance=0.0,
                    dig_emit_elapsed=0.0,
                    tint_index=actor_index % MAX_GOBLINS,
                    hop_counter=1,
                )
            )

    def _retarget_actors_for_focus(
        self,
        *,
        anchor: tuple[float, float],
        viewport_size: tuple[int, int],
        scale: float,
        margin: float,
    ) -> None:
        for actor_index, actor in enumerate(self._actors):
            actor.hop_counter += 1
            spread_radius = (18.0 + actor_index * 22.0) * scale
            angle = actor_index * 2.094 + _hash_unit(actor.hop_counter * 3.7 + actor_index) * 1.4
            target_x, target_y = _clamp_point(
                anchor[0] + math.cos(angle) * spread_radius,
                anchor[1] + math.sin(angle) * (spread_radius * 0.65),
                viewport_size,
                margin,
            )
            actor.waypoint_x = target_x
            actor.waypoint_y = target_y
            actor.digging = False
            actor.dig_remaining = 0.0
            if abs(target_x - actor.x) > 1.0:
                actor.facing = 1.0 if target_x >= actor.x else -1.0

    def _pick_waypoint(
        self,
        *,
        anchor: tuple[float, float],
        actor_index: int,
        hop_counter: int,
        radius_min: float,
        radius_max: float,
        viewport_size: tuple[int, int],
        margin: float,
    ) -> tuple[float, float]:
        seed_base = hop_counter * 7.13 + actor_index * 19.37 + 1.25
        angle = _hash_unit(seed_base) * math.tau
        radius = radius_min + _hash_unit(seed_base + 2.91) * max(1.0, radius_max - radius_min)
        raw_x = anchor[0] + math.cos(angle) * radius
        raw_y = anchor[1] + math.sin(angle) * (radius * 0.72)
        return _clamp_point(raw_x, raw_y, viewport_size, margin)

    def _advance_actor(
        self,
        actor: _GoblinActor,
        *,
        actor_index: int,
        delta_seconds: float,
        preset: DataGoblinPreset,
        anchor: tuple[float, float],
        viewport_size: tuple[int, int],
        scale: float,
        margin: float,
    ) -> None:
        if actor.digging:
            actor.phase += delta_seconds * 13.5
            actor.dig_remaining -= delta_seconds
            actor.dig_emit_elapsed += delta_seconds
            while actor.dig_emit_elapsed >= preset.dig_emit_interval:
                actor.dig_emit_elapsed -= preset.dig_emit_interval
                self._spawn_dug_particle(
                    actor, scale=scale, lifetime_scale=preset.particle_lifetime_scale
                )
            if actor.dig_remaining <= 0.0:
                actor.digging = False
                actor.hop_counter += 1
                next_x, next_y = self._pick_waypoint(
                    anchor=anchor,
                    actor_index=actor_index,
                    hop_counter=actor.hop_counter,
                    radius_min=42.0 * scale,
                    radius_max=preset.wander_radius * scale,
                    viewport_size=viewport_size,
                    margin=margin,
                )
                actor.waypoint_x = next_x
                actor.waypoint_y = next_y
                actor.step_distance = 0.0
            return

        delta_x = actor.waypoint_x - actor.x
        delta_y = actor.waypoint_y - actor.y
        distance = math.hypot(delta_x, delta_y)
        arrival_radius = _WAYPOINT_ARRIVAL_RADIUS_PX * scale
        if distance <= arrival_radius:
            actor.x = actor.waypoint_x
            actor.y = actor.waypoint_y
            actor.digging = True
            duration_t = _hash_unit(actor.hop_counter * 11.7 + actor_index * 5.3)
            actor.dig_remaining = preset.dig_duration_min + duration_t * (
                preset.dig_duration_max - preset.dig_duration_min
            )
            actor.dig_emit_elapsed = preset.dig_emit_interval
            actor.phase = 0.0
            return

        dir_x = delta_x / distance
        dir_y = delta_y / distance
        perp_x = -dir_y
        perp_y = dir_x
        distance_boost = 1.0 + min(1.35, distance / max(1.0, 260.0 * scale))
        speed = preset.walk_speed * scale * distance_boost
        move_distance = min(distance, speed * delta_seconds)
        wobble_strength = min(1.0, distance / (46.0 * scale)) * 0.24
        wobble = math.sin(actor.phase * 0.85 + actor_index * 1.9) * wobble_strength
        step_x = (dir_x + perp_x * wobble) * move_distance
        step_y = (dir_y + perp_y * wobble) * move_distance
        next_x, next_y = _clamp_point(actor.x + step_x, actor.y + step_y, viewport_size, margin)
        actual_step = math.hypot(next_x - actor.x, next_y - actor.y)
        if abs(next_x - actor.x) > 0.25:
            actor.facing = 1.0 if next_x >= actor.x else -1.0
        actor.x = next_x
        actor.y = next_y
        actor.phase += delta_seconds * (10.5 + distance_boost * 2.2)
        actor.step_distance += actual_step

        trail_step = preset.trail_spacing * scale
        while actor.step_distance >= trail_step:
            actor.step_distance -= trail_step
            self._spawn_trail_particle(
                actor, scale=scale, lifetime_scale=preset.particle_lifetime_scale
            )

    def _spawn_trail_particle(
        self, actor: _GoblinActor, *, scale: float, lifetime_scale: float
    ) -> None:
        self._bit_counter += 1
        seed = _hash_unit(self._bit_counter * 1.6180339)
        bit = 1 if _hash_unit(self._bit_counter * 3.17 + actor.x * 0.03) >= 0.5 else 0
        jitter_x = (seed - 0.5) * 6.0 * scale
        jitter_y = (_hash_unit(self._bit_counter * 4.71) - 0.5) * 4.0 * scale
        self._append_particle(
            _LiveBinaryParticle(
                x=actor.x - actor.facing * 5.0 * scale + jitter_x,
                y=actor.y + 6.0 * scale + jitter_y,
                velocity_x=(seed - 0.5) * 5.0 * scale,
                velocity_y=-6.5 * scale,
                bit=bit,
                age=0.0,
                lifetime=(2.35 + seed * 0.65) * lifetime_scale,
                dug=False,
                size=0.88 + seed * 0.18,
                seed=seed * math.tau,
            )
        )

    def _spawn_dug_particle(
        self, actor: _GoblinActor, *, scale: float, lifetime_scale: float
    ) -> None:
        self._bit_counter += 1
        seed_a = _hash_unit(self._bit_counter * 2.39 + actor.phase * 0.13)
        seed_b = _hash_unit(self._bit_counter * 5.13 + actor.y * 0.02)
        bit = 1 if _hash_unit(self._bit_counter * 7.41 + actor.x * 0.05) >= 0.5 else 0
        spray_x = (seed_a - 0.5) * 98.0 * scale + actor.facing * 12.0 * scale
        spray_y = -(62.0 + seed_b * 44.0) * scale
        self._append_particle(
            _LiveBinaryParticle(
                x=actor.x + actor.facing * 6.0 * scale,
                y=actor.y + 5.0 * scale,
                velocity_x=spray_x,
                velocity_y=spray_y,
                bit=bit,
                age=0.0,
                lifetime=(1.25 + seed_b * 0.45) * lifetime_scale,
                dug=True,
                size=1.04 + seed_a * 0.22,
                seed=seed_a * math.tau,
            )
        )

    def _append_particle(self, particle: _LiveBinaryParticle) -> None:
        self._particles.append(particle)
        if len(self._particles) > self._max_particles:
            self._particles = self._particles[-self._max_particles :]

    def _advance_particles(self, delta_seconds: float, *, scale: float) -> None:
        alive: list[_LiveBinaryParticle] = []
        gravity = _BINARY_GRAVITY_PX_PER_SEC2 * scale
        for particle in self._particles:
            particle.age += delta_seconds
            if particle.age >= particle.lifetime:
                continue
            particle.x += particle.velocity_x * delta_seconds
            particle.y += particle.velocity_y * delta_seconds
            if particle.dug:
                particle.velocity_y += gravity * delta_seconds
                particle.velocity_x *= max(0.0, 1.0 - 0.55 * delta_seconds)
            alive.append(particle)
        self._particles = alive

    def _build_snapshot(self, preset: DataGoblinPreset) -> DataGoblinSnapshot:
        goblins = tuple(
            GoblinSprite(
                x=actor.x,
                y=actor.y,
                facing=actor.facing,
                digging=actor.digging,
                phase=actor.phase,
                size=preset.size,
                tint_index=actor.tint_index,
            )
            for actor in self._actors
        )
        particles = tuple(
            BinaryParticle(
                x=particle.x,
                y=particle.y,
                bit=particle.bit,
                age=particle.age,
                lifetime=particle.lifetime,
                dug=particle.dug,
                size=particle.size,
                seed=particle.seed,
            )
            for particle in self._particles
        )
        return DataGoblinSnapshot(goblins=goblins, particles=particles)


def simulate_data_goblin_preview(
    *,
    level: str,
    target: tuple[float, float],
    viewport_size: tuple[int, int],
    scale: float = 1.0,
    duration_seconds: float = 4.2,
    steps: int = 84,
) -> DataGoblinSnapshot:
    """Run a short deterministic simulation to produce a rich static preview snapshot."""
    tracker = DataGoblinTracker()
    snapshot = DataGoblinSnapshot()
    step_count = max(1, int(steps))
    step_dt = max(0.01, duration_seconds / float(step_count))
    current_time = 0.0
    for _step_index in range(step_count):
        snapshot = tracker.step(
            target,
            now=current_time,
            level=level,
            viewport_size=viewport_size,
            focus_key=('preview', target),
            scale=scale,
            animated=True,
        )
        current_time += step_dt
    return snapshot


def pack_data_goblin_uniforms(
    snapshot: DataGoblinSnapshot,
) -> tuple[int, bytes, bytes, int, bytes, bytes]:
    """Pack active Data Goblins and binary particles into fixed-size GLSL vec4 arrays."""
    goblins = list(snapshot.goblins[:MAX_GOBLINS])
    goblin_count = len(goblins)
    goblin_floats: list[float] = []
    goblin_meta_floats: list[float] = []
    for goblin in goblins:
        goblin_floats.extend(
            (float(goblin.x), float(goblin.y), float(goblin.facing), float(goblin.size))
        )
        goblin_meta_floats.extend(
            (1.0 if goblin.digging else 0.0, float(goblin.phase), float(goblin.tint_index), 0.0)
        )
    goblin_pad = MAX_GOBLINS - goblin_count
    if goblin_pad > 0:
        goblin_floats.extend((0.0, 0.0, 1.0, 1.0) * goblin_pad)
        goblin_meta_floats.extend((0.0, 0.0, 0.0, 0.0) * goblin_pad)

    particles = list(snapshot.particles[:MAX_BINARY_PARTICLES])
    particle_count = len(particles)
    particle_floats: list[float] = []
    particle_meta_floats: list[float] = []
    for particle in particles:
        particle_floats.extend(
            (
                float(particle.x),
                float(particle.y),
                float(particle.bit),
                float(particle.life_progress),
            )
        )
        particle_meta_floats.extend(
            (1.0 if particle.dug else 0.0, float(particle.size), float(particle.seed), 0.0)
        )
    particle_pad = MAX_BINARY_PARTICLES - particle_count
    if particle_pad > 0:
        particle_floats.extend((0.0, 0.0, 0.0, 1.0) * particle_pad)
        particle_meta_floats.extend((0.0, 1.0, 0.0, 0.0) * particle_pad)

    return (
        goblin_count,
        struct.pack(f'<{MAX_GOBLINS * 4}f', *goblin_floats),
        struct.pack(f'<{MAX_GOBLINS * 4}f', *goblin_meta_floats),
        particle_count,
        struct.pack(f'<{MAX_BINARY_PARTICLES * 4}f', *particle_floats),
        struct.pack(f'<{MAX_BINARY_PARTICLES * 4}f', *particle_meta_floats),
    )


def data_goblin_bounds(
    snapshot: DataGoblinSnapshot, *, scale: float, resolution: tuple[int, int]
) -> pygame.Rect | None:
    """Compute tight screen-space bounds covering all active Data Goblins and binary digits."""
    if not snapshot.goblins and not snapshot.particles:
        return None
    width, height = resolution
    if width <= 0 or height <= 0:
        return None
    resolved_scale = max(0.5, float(scale))
    goblin_pad = 38.0 * resolved_scale
    particle_pad = 16.0 * resolved_scale
    min_x = float(width)
    min_y = float(height)
    max_x = 0.0
    max_y = 0.0
    for goblin in snapshot.goblins:
        pad = goblin_pad * max(0.7, goblin.size)
        min_x = min(min_x, goblin.x - pad)
        max_x = max(max_x, goblin.x + pad)
        min_y = min(min_y, goblin.y - pad)
        max_y = max(max_y, goblin.y + pad)
    for particle in snapshot.particles:
        pad = particle_pad * max(0.7, particle.size)
        min_x = min(min_x, particle.x - pad)
        max_x = max(max_x, particle.x + pad)
        min_y = min(min_y, particle.y - pad)
        max_y = max(max_y, particle.y + pad)
    left = max(0, math.floor(min_x))
    top = max(0, math.floor(min_y))
    right = min(width, math.ceil(max_x))
    bottom = min(height, math.ceil(max_y))
    if right <= left or bottom <= top:
        return None
    return pygame.Rect(left, top, right - left, bottom - top)


DATA_GOBLIN_FRAGMENT_SHADER_SOURCE = f"""
#version 330 core
uniform vec2 u_resolution;
uniform float u_time;
uniform float u_scale;
uniform int u_is_light;
uniform float u_intensity;
uniform float u_binary_intensity;
uniform int u_goblin_count;
uniform vec4 u_goblins[{MAX_GOBLINS}];
uniform vec4 u_goblin_meta[{MAX_GOBLINS}];
uniform int u_particle_count;
uniform vec4 u_particles[{MAX_BINARY_PARTICLES}];
uniform vec4 u_particle_meta[{MAX_BINARY_PARTICLES}];

in vec2 v_pos;
out vec4 f_color;

float sd_segment(vec2 p, vec2 a, vec2 b) {{
    vec2 pa = p - a;
    vec2 ba = b - a;
    float h = clamp(dot(pa, ba) / max(dot(ba, ba), 0.0001), 0.0, 1.0);
    return length(pa - ba * h);
}}

float sd_ellipse(vec2 p, vec2 r) {{
    return (length(p / max(r, vec2(0.001))) - 1.0) * min(r.x, r.y);
}}

float sd_rounded_box(vec2 p, vec2 b, float r) {{
    vec2 q = abs(p) - b + vec2(r);
    return min(max(q.x, q.y), 0.0) + length(max(q, 0.0)) - r;
}}

float sd_digit_zero(vec2 p) {{
    float outer_d = sd_rounded_box(p, vec2(2.6, 3.9), 2.1);
    float inner_d = sd_rounded_box(p, vec2(1.15, 2.35), 0.95);
    return max(outer_d, -inner_d);
}}

float sd_digit_one(vec2 p) {{
    float stem = sd_segment(p, vec2(0.15, -3.5), vec2(0.15, 3.5)) - 0.72;
    float flag = sd_segment(p, vec2(0.15, -3.5), vec2(-1.65, -1.95)) - 0.62;
    float base = sd_segment(p, vec2(-1.7, 3.5), vec2(1.9, 3.5)) - 0.64;
    return min(min(stem, flag), base);
}}

vec4 blend_over(vec4 dst, vec3 src_rgb, float src_a) {{
    float a = clamp(src_a, 0.0, 1.0);
    if (a <= 0.003) {{
        return dst;
    }}
    vec3 out_rgb = src_rgb * a + dst.rgb * (1.0 - a);
    float out_a = a + dst.a * (1.0 - a);
    return vec4(out_rgb, out_a);
}}

void main() {{
    float scale = max(0.5, u_scale);
    vec4 accum = vec4(0.0);

    vec3 trail_col = (u_is_light != 0) ? vec3(0.68, 0.48, 0.06) : vec3(0.92, 0.72, 0.18);
    vec3 dug_col = (u_is_light != 0) ? vec3(0.76, 0.54, 0.05) : vec3(1.00, 0.82, 0.22);
    vec3 dug_core = (u_is_light != 0) ? vec3(0.56, 0.37, 0.03) : vec3(1.00, 0.96, 0.72);

    int p_count = min(u_particle_count, {MAX_BINARY_PARTICLES});
    for (int i = 0; i < {MAX_BINARY_PARTICLES}; i++) {{
        if (i >= p_count) {{
            break;
        }}
        vec4 pt = u_particles[i];
        vec4 meta = u_particle_meta[i];
        float progress = clamp(pt.w, 0.0, 1.0);
        if (progress >= 0.995) {{
            continue;
        }}
        float p_scale = max(0.55, meta.y) * scale;
        vec2 rel = v_pos - pt.xy;
        float bound = 10.0 * p_scale;
        if (abs(rel.x) > bound || abs(rel.y) > bound) {{
            continue;
        }}

        vec2 local = rel / p_scale;
        float digit_d = (pt.z > 0.5) ? sd_digit_one(local) : sd_digit_zero(local);
        float fade_in = smoothstep(0.0, 0.09, progress);
        float fade_out = 1.0 - smoothstep(0.52, 1.0, progress);
        float fade = fade_in * fade_out * u_intensity * u_binary_intensity;
        if (fade <= 0.005) {{
            continue;
        }}

        bool is_dug = meta.x > 0.5;
        float glyph = 1.0 - smoothstep(-0.18, 0.52, digit_d);
        float shimmer = 0.88 + 0.12 * sin(u_time * 4.2 + meta.z);
        float halo_window = smoothstep(9.2 * p_scale, 3.0 * p_scale, length(rel));
        float halo = exp(-max(digit_d, 0.0) / 2.2) * (is_dug ? 0.42 : 0.24) * shimmer * halo_window;
        vec3 base_rgb = is_dug ? dug_col : trail_col;
        vec3 glyph_rgb = is_dug ? mix(dug_col, dug_core, glyph * 0.65) : base_rgb;

        accum = blend_over(accum, base_rgb, halo * fade * (u_is_light != 0 ? 0.55 : 0.90));
        accum = blend_over(accum, glyph_rgb, glyph * fade * (is_dug ? 0.96 : 0.84));
    }}

    vec3 skin_palettes[3] = vec3[3](
        vec3(0.42, 0.78, 0.36),
        vec3(0.32, 0.76, 0.54),
        vec3(0.56, 0.78, 0.30)
    );
    vec3 cloak_palettes[3] = vec3[3](
        vec3(0.16, 0.34, 0.26),
        vec3(0.15, 0.30, 0.36),
        vec3(0.24, 0.32, 0.18)
    );

    int g_count = min(u_goblin_count, {MAX_GOBLINS});
    for (int g = 0; g < {MAX_GOBLINS}; g++) {{
        if (g >= g_count) {{
            break;
        }}
        vec4 gob = u_goblins[g];
        vec4 meta = u_goblin_meta[g];
        float g_scale = max(0.6, gob.w) * scale;
        vec2 rel = v_pos - gob.xy;
        float g_bound = 30.0 * g_scale;
        if (abs(rel.x) > g_bound || abs(rel.y) > g_bound) {{
            continue;
        }}

        float facing = (gob.z >= 0.0) ? 1.0 : -1.0;
        bool is_digging = meta.x > 0.5;
        float phase = meta.y;
        int tint_idx = int(floor(meta.z + 0.5)) % 3;

        float bob = is_digging ? (sin(phase * 2.0) * 1.1) : (-abs(sin(phase)) * 2.4);
        float lean = is_digging ? (0.18 + sin(phase * 2.0) * 0.12) : 0.05;
        vec2 p = vec2(rel.x * facing, rel.y - bob * g_scale) / g_scale;

        // Smooth radial falloff reaches zero well inside g_bound so no square clipping edge appears.
        float aura_dist = length(rel);
        float aura_radius = 25.0 * g_scale;
        float aura_window = smoothstep(aura_radius, aura_radius * 0.18, aura_dist);
        float aura =
            exp(-aura_dist / (13.5 * g_scale))
            * aura_window
            * (u_is_light != 0 ? 0.14 : 0.24)
            * u_intensity;
        accum = blend_over(accum, dug_col, aura);

        // Glowing dig mound beneath claws while digging.
        if (is_digging) {{
            float mound_d = sd_ellipse(vec2(p.x - 5.2, p.y - 9.2), vec2(5.6, 2.2));
            float mound = 1.0 - smoothstep(-0.3, 0.8, mound_d);
            float pulse = 0.65 + 0.35 * sin(phase * 2.4);
            vec3 mound_col = (u_is_light != 0) ? vec3(0.72, 0.52, 0.08) : vec3(0.94, 0.74, 0.20);
            accum = blend_over(accum, mound_col, mound * 0.68 * pulse * u_intensity);
        }}

        vec3 skin_col = skin_palettes[tint_idx];
        vec3 cloak_col = cloak_palettes[tint_idx];
        vec3 outline_col = (u_is_light != 0) ? vec3(0.08, 0.14, 0.10) : vec3(0.05, 0.10, 0.08);
        vec3 eye_col = (u_is_light != 0) ? vec3(0.95, 0.66, 0.08) : vec3(1.00, 0.88, 0.28);
        if (u_is_light != 0) {{
            skin_col *= 0.78;
            cloak_col *= 0.85;
        }}

        // Little bouncing feet.
        float stride = is_digging ? 0.0 : sin(phase) * 2.5;
        float foot_l = sd_ellipse(vec2(p.x + 2.4 - stride, p.y - 8.6), vec2(2.3, 1.4));
        float foot_r = sd_ellipse(vec2(p.x - 2.4 + stride, p.y - 8.6), vec2(2.3, 1.4));
        float feet_d = min(foot_l, foot_r);

        // Hunched little cloak / body.
        vec2 body_p = vec2(p.x - p.y * lean * 0.3, p.y - 3.6);
        float body_d = sd_ellipse(body_p, vec2(5.2, 5.0));

        // Mischievous head + pointy ears.
        vec2 head_center = vec2(0.8 + (is_digging ? 1.4 : 0.0), -2.8 + (is_digging ? 1.2 : 0.0));
        vec2 hp = p - head_center;
        float head_d = sd_ellipse(hp, vec2(4.7, 4.1));
        float ear_wiggle = sin(phase * 1.5) * 0.9;
        float ear_back = sd_segment(hp, vec2(-3.2, -0.8), vec2(-9.2, -3.2 + ear_wiggle))
            - mix(1.35, 0.38, clamp((-hp.x - 3.2) / 6.0, 0.0, 1.0));
        float ear_front = sd_segment(hp, vec2(2.8, -1.2), vec2(7.6, -3.8 - ear_wiggle * 0.7))
            - mix(1.15, 0.34, clamp((hp.x - 2.8) / 4.8, 0.0, 1.0));
        float ears_d = min(ear_back, ear_front);

        // Tiny animated digging arm + glint pick/claw.
        float arm_d = 99.0;
        float pick_d = 99.0;
        if (is_digging) {{
            float swing = sin(phase * 2.0);
            vec2 hand = vec2(6.4 + swing * 1.4, 4.4 + swing * 3.2);
            arm_d = sd_segment(p, vec2(2.2, 1.6), hand) - 1.15;
            pick_d = sd_segment(p, hand + vec2(-1.4, -1.4), hand + vec2(2.2, 2.2)) - 0.75;
        }} else {{
            float arm_swing = -sin(phase) * 1.8;
            arm_d = sd_segment(p, vec2(1.4, 1.6), vec2(4.5 + arm_swing, 4.4)) - 1.05;
        }}

        float silhouette_d = min(min(min(feet_d, body_d), min(head_d, ears_d)), min(arm_d, pick_d));
        float outline_mask = 1.0 - smoothstep(0.0, 1.15, silhouette_d);
        accum = blend_over(accum, outline_col, outline_mask * 0.92 * u_intensity);

        float feet_mask = 1.0 - smoothstep(-0.2, 0.55, feet_d);
        accum = blend_over(accum, cloak_col * 0.72, feet_mask * 0.95 * u_intensity);

        float body_mask = 1.0 - smoothstep(-0.2, 0.55, body_d);
        accum = blend_over(accum, cloak_col, body_mask * 0.96 * u_intensity);

        float ears_mask = 1.0 - smoothstep(-0.2, 0.55, ears_d);
        accum = blend_over(accum, skin_col * 0.92, ears_mask * 0.96 * u_intensity);

        float head_mask = 1.0 - smoothstep(-0.2, 0.55, head_d);
        accum = blend_over(accum, skin_col, head_mask * 0.98 * u_intensity);

        float arm_mask = 1.0 - smoothstep(-0.2, 0.55, arm_d);
        accum = blend_over(accum, skin_col * 0.88, arm_mask * 0.96 * u_intensity);

        if (is_digging) {{
            float pick_mask = 1.0 - smoothstep(-0.2, 0.55, pick_d);
            vec3 pick_col = (u_is_light != 0) ? vec3(0.32, 0.36, 0.42) : vec3(0.76, 0.88, 0.92);
            accum = blend_over(accum, pick_col, pick_mask * 0.98 * u_intensity);
        }}

        // Bright mischievous eyes facing travel/dig direction.
        float eye_a = 1.0 - smoothstep(0.65, 1.25, length(hp - vec2(1.4, -0.5)));
        float eye_b = 1.0 - smoothstep(0.55, 1.15, length(hp - vec2(3.4, -0.4)));
        float eyes_mask = max(eye_a, eye_b);
        accum = blend_over(accum, eye_col, eyes_mask * 0.98 * u_intensity);
    }}

    if (accum.a <= 0.004) {{
        discard;
    }}
    f_color = vec4(clamp(accum.rgb / max(accum.a, 0.001), 0.0, 1.0), clamp(accum.a, 0.0, 0.96));
}}
"""


_CPU_GOBLIN_OVERLAY_SCRATCH: tuple[tuple[int, int], pygame.Surface] | None = None


def _scratch_goblin_overlay(size: tuple[int, int]) -> pygame.Surface:
    global _CPU_GOBLIN_OVERLAY_SCRATCH  # noqa: PLW0603
    if _CPU_GOBLIN_OVERLAY_SCRATCH is not None and _CPU_GOBLIN_OVERLAY_SCRATCH[0] == size:
        surface = _CPU_GOBLIN_OVERLAY_SCRATCH[1]
        surface.fill((0, 0, 0, 0))
        return surface
    surface = pygame.Surface(size, pygame.SRCALPHA)
    _CPU_GOBLIN_OVERLAY_SCRATCH = (size, surface)
    return surface


def _draw_binary_digit_cpu(
    overlay: pygame.Surface,
    *,
    center_x: float,
    center_y: float,
    bit: int,
    pixel_scale: float,
    color: tuple[int, int, int],
    alpha: int,
    halo_alpha: int,
) -> None:
    if alpha <= 2:
        return
    stroke = max(1, round(1.35 * pixel_scale))
    cx = round(center_x)
    cy = round(center_y)
    if halo_alpha > 4:
        halo_radius = max(3, round(5.0 * pixel_scale))
        pygame.draw.circle(overlay, (*color, halo_alpha), (cx, cy), halo_radius)
    if bit == 0:
        width = max(4, round(5.4 * pixel_scale))
        height = max(6, round(8.0 * pixel_scale))
        rect = pygame.Rect(cx - width // 2, cy - height // 2, width, height)
        pygame.draw.ellipse(overlay, (*color, alpha), rect, width=stroke)
    else:
        top_y = round(center_y - 3.6 * pixel_scale)
        bottom_y = round(center_y + 3.6 * pixel_scale)
        stem_x = round(center_x + 0.15 * pixel_scale)
        flag_x = round(center_x - 1.7 * pixel_scale)
        flag_y = round(center_y - 1.9 * pixel_scale)
        base_left = round(center_x - 1.7 * pixel_scale)
        base_right = round(center_x + 1.9 * pixel_scale)
        pygame.draw.line(overlay, (*color, alpha), (stem_x, top_y), (stem_x, bottom_y), stroke)
        pygame.draw.line(overlay, (*color, alpha), (stem_x, top_y), (flag_x, flag_y), stroke)
        pygame.draw.line(
            overlay, (*color, alpha), (base_left, bottom_y), (base_right, bottom_y), stroke
        )


def _draw_goblin_sprite_cpu(
    overlay: pygame.Surface,
    goblin: GoblinSprite,
    *,
    scale: float,
    light_mode: bool,
    intensity: float,
) -> None:
    unit = max(0.6, goblin.size) * scale
    facing = 1.0 if goblin.facing >= 0.0 else -1.0
    bob = (
        math.sin(goblin.phase * 2.0) * 1.1 if goblin.digging else -abs(math.sin(goblin.phase)) * 2.4
    )
    origin_x = goblin.x
    origin_y = goblin.y + bob * unit

    def _pt(local_x: float, local_y: float) -> tuple[int, int]:
        return (round(origin_x + local_x * facing * unit), round(origin_y + local_y * unit))

    skin_palettes = ((108, 200, 92), (82, 194, 138), (144, 199, 76))
    cloak_palettes = ((42, 86, 66), (38, 76, 92), (62, 82, 46))
    base_skin = skin_palettes[goblin.tint_index % len(skin_palettes)]
    base_cloak = cloak_palettes[goblin.tint_index % len(cloak_palettes)]
    if light_mode:
        skin_rgb = (
            round(base_skin[0] * 0.78),
            round(base_skin[1] * 0.78),
            round(base_skin[2] * 0.78),
        )
        cloak_rgb = (
            round(base_cloak[0] * 0.85),
            round(base_cloak[1] * 0.85),
            round(base_cloak[2] * 0.85),
        )
        outline_rgb = (20, 36, 26)
        eye_rgb = (242, 168, 20)
        aura_rgb = (194, 138, 13)
    else:
        skin_rgb = base_skin
        cloak_rgb = base_cloak
        outline_rgb = (12, 26, 20)
        eye_rgb = (255, 224, 72)
        aura_rgb = (255, 209, 56)

    # Subtle ambient glow behind goblin.
    for radius_mult, base_alpha in ((1.35, 16), (0.85, 26)):
        aura_alpha = max(4, min(255, round(base_alpha * (0.65 if light_mode else 1.0) * intensity)))
        pygame.draw.circle(
            overlay,
            (*aura_rgb, aura_alpha),
            (round(goblin.x), round(goblin.y)),
            max(4, round(15.0 * radius_mult * unit)),
        )

    if goblin.digging:
        mound_center = _pt(5.2, 9.2)
        mound_w = max(6, round(11.0 * unit))
        mound_h = max(3, round(4.4 * unit))
        mound_rect = pygame.Rect(
            mound_center[0] - mound_w // 2, mound_center[1] - mound_h // 2, mound_w, mound_h
        )
        mound_alpha = max(20, min(255, round(155 * intensity)))
        pygame.draw.ellipse(overlay, (*aura_rgb, mound_alpha), mound_rect)

    stride = 0.0 if goblin.digging else math.sin(goblin.phase) * 2.5
    foot_alpha = max(20, min(255, round(240 * intensity)))
    for foot_offset in (-2.4 - stride, 2.4 + stride):
        foot_pt = _pt(foot_offset, 8.6)
        pygame.draw.ellipse(
            overlay,
            (*outline_rgb, foot_alpha),
            pygame.Rect(
                foot_pt[0] - max(2, round(2.8 * unit)),
                foot_pt[1] - max(1, round(1.8 * unit)),
                max(4, round(5.6 * unit)),
                max(3, round(3.6 * unit)),
            ),
        )

    body_center = _pt(0.0, 3.6)
    body_w = max(6, round(10.6 * unit))
    body_h = max(6, round(10.0 * unit))
    body_rect = pygame.Rect(
        body_center[0] - body_w // 2, body_center[1] - body_h // 2, body_w, body_h
    )
    pygame.draw.ellipse(overlay, (*outline_rgb, 235), body_rect.inflate(2, 2))
    pygame.draw.ellipse(overlay, (*cloak_rgb, 244), body_rect)

    head_offset_x = 0.8 + (1.4 if goblin.digging else 0.0)
    head_offset_y = -2.8 + (1.2 if goblin.digging else 0.0)
    ear_wiggle = math.sin(goblin.phase * 1.5) * 0.9
    back_ear = [
        _pt(head_offset_x - 2.6, head_offset_y - 2.0),
        _pt(head_offset_x - 9.2, head_offset_y - 3.2 + ear_wiggle),
        _pt(head_offset_x - 3.0, head_offset_y + 0.6),
    ]
    front_ear = [
        _pt(head_offset_x + 2.2, head_offset_y - 2.2),
        _pt(head_offset_x + 7.6, head_offset_y - 3.8 - ear_wiggle * 0.7),
        _pt(head_offset_x + 2.8, head_offset_y + 0.2),
    ]
    pygame.draw.polygon(overlay, (*skin_rgb, 242), back_ear)
    pygame.draw.polygon(overlay, (*outline_rgb, 210), back_ear, width=1)
    pygame.draw.polygon(overlay, (*skin_rgb, 242), front_ear)
    pygame.draw.polygon(overlay, (*outline_rgb, 210), front_ear, width=1)

    head_center = _pt(head_offset_x, head_offset_y)
    head_w = max(6, round(9.4 * unit))
    head_h = max(6, round(8.2 * unit))
    head_rect = pygame.Rect(
        head_center[0] - head_w // 2, head_center[1] - head_h // 2, head_w, head_h
    )
    pygame.draw.ellipse(overlay, (*outline_rgb, 238), head_rect.inflate(2, 2))
    pygame.draw.ellipse(overlay, (*skin_rgb, 248), head_rect)

    if goblin.digging:
        swing = math.sin(goblin.phase * 2.0)
        hand_x = 6.4 + swing * 1.4
        hand_y = 4.4 + swing * 3.2
        pygame.draw.line(
            overlay, (*skin_rgb, 244), _pt(2.2, 1.6), _pt(hand_x, hand_y), max(2, round(2.2 * unit))
        )
        pick_rgb = (82, 92, 108) if light_mode else (194, 224, 235)
        pygame.draw.line(
            overlay,
            (*pick_rgb, 248),
            _pt(hand_x - 1.4, hand_y - 1.4),
            _pt(hand_x + 2.2, hand_y + 2.2),
            max(1, round(1.6 * unit)),
        )
    else:
        arm_swing = -math.sin(goblin.phase) * 1.8
        pygame.draw.line(
            overlay,
            (*skin_rgb, 240),
            _pt(1.4, 1.6),
            _pt(4.5 + arm_swing, 4.4),
            max(2, round(2.0 * unit)),
        )

    eye_radius = max(1, round(1.25 * unit))
    pygame.draw.circle(
        overlay, (*eye_rgb, 252), _pt(head_offset_x + 1.4, head_offset_y - 0.5), eye_radius
    )
    pygame.draw.circle(
        overlay,
        (*eye_rgb, 252),
        _pt(head_offset_x + 3.4, head_offset_y - 0.4),
        max(1, round(1.1 * unit)),
    )


def render_data_goblin_cpu(
    surface: pygame.Surface,
    *,
    level: str,
    snapshot: DataGoblinSnapshot,
    scale: float = 1.0,
    light_mode: bool = False,
) -> None:
    """CPU/headless renderer for Data Goblin matching the GLSL fragment shader."""
    preset = data_goblin_preset_for_level(level)
    if preset is None or (not snapshot.goblins and not snapshot.particles):
        return
    size = surface.get_size()
    if size[0] <= 0 or size[1] <= 0:
        return
    resolved_scale = max(0.5, float(scale))
    overlay = _scratch_goblin_overlay(size)

    trail_rgb = (173, 122, 15) if light_mode else (235, 184, 46)
    dug_rgb = (194, 138, 13) if light_mode else (255, 209, 56)

    for particle in snapshot.particles:
        progress = particle.life_progress
        if progress >= 0.995:
            continue
        fade_in = min(1.0, progress / 0.09) if progress < 0.09 else 1.0
        fade_out = 1.0 - max(0.0, (progress - 0.52) / 0.48) if progress > 0.52 else 1.0
        fade = fade_in * fade_out * preset.intensity * preset.binary_intensity
        if fade <= 0.01:
            continue
        color = dug_rgb if particle.dug else trail_rgb
        glyph_alpha = max(0, min(255, round(fade * (244 if particle.dug else 214))))
        halo_alpha = max(
            0, min(255, round(fade * (52 if particle.dug else 30) * (0.55 if light_mode else 1.0)))
        )
        _draw_binary_digit_cpu(
            overlay,
            center_x=particle.x,
            center_y=particle.y,
            bit=particle.bit,
            pixel_scale=max(0.55, particle.size) * resolved_scale,
            color=color,
            alpha=glyph_alpha,
            halo_alpha=halo_alpha,
        )

    for goblin in snapshot.goblins:
        _draw_goblin_sprite_cpu(
            overlay, goblin, scale=resolved_scale, light_mode=light_mode, intensity=preset.intensity
        )

    surface.blit(overlay, (0, 0))
