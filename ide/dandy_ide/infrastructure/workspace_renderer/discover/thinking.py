import math
from dataclasses import dataclass

import pygame

from dandy_ide.infrastructure.workspace_renderer.widgets import Painter

_SUPERSAMPLE = 2
THINKING_BASE_WIDTH_PX = 132.0
THINKING_GROWTH_PX_PER_SECOND = 10.0
_STREAM_ORIGIN_PX = 28.0
_STREAM_RIGHT_PAD_PX = 4.0
_BASE_STREAM_LEN_PX = 100.0
_SPARK_STRIDE_PX = 128.0
_MOTE_STRIDE_PX = 112.0
_EDGE_FADE_IN_PX = 22.0
_EDGE_FADE_OUT_PX = 32.0
_WAKE_STEP_PX = 4.0
_RIBBON_SAMPLE_STEP_PX = 4.0


def thinking_indicator_width(max_width: int, scale: float, thinking_elapsed: float = 0.0) -> int:
    """Compute sparkle indicator width: starts at 132px and grows 10px/sec up to panel edge."""
    logical_width = THINKING_BASE_WIDTH_PX + THINKING_GROWTH_PX_PER_SECOND * max(
        0.0, thinking_elapsed
    )
    desired_px = round(logical_width * max(0.5, scale))
    return min(max(0, max_width), desired_px)


@dataclass(frozen=True)
class _SparkSpec:
    phase: float
    speed_px: float
    y_bias: float
    arc_lift: float
    wave_amp: float
    wave_freq: float
    radius: float
    color_slot: int
    twinkle_freq: float
    spin_rate: float


_SPARKS: tuple[_SparkSpec, ...] = (
    _SparkSpec(0.06, 38.0, -0.10, 0.34, 0.14, 1.35, 3.8, 0, 5.4, 0.65),
    _SparkSpec(0.24, 33.0, 0.12, 0.28, 0.18, 1.10, 3.1, 1, 6.1, -0.55),
    _SparkSpec(0.43, 44.0, -0.04, 0.42, 0.12, 1.60, 4.2, 2, 4.9, 0.48),
    _SparkSpec(0.61, 35.0, 0.16, 0.26, 0.16, 1.25, 2.8, 0, 6.8, -0.70),
    _SparkSpec(0.79, 41.0, -0.14, 0.38, 0.15, 1.45, 3.5, 1, 5.7, 0.58),
    _SparkSpec(0.92, 31.0, 0.06, 0.32, 0.13, 1.05, 2.5, 2, 7.2, -0.42),
)

_MICRO_MOTES: tuple[tuple[float, float, float, float, int], ...] = (
    (0.15, 48.0, -0.26, 1.5, 1),
    (0.51, 42.0, 0.24, 1.3, 0),
    (0.83, 52.0, -0.06, 1.4, 2),
)


def _blend_rgb(
    first: tuple[int, int, int], second: tuple[int, int, int], ratio: float
) -> tuple[int, int, int]:
    clamped = max(0.0, min(1.0, ratio))
    return (
        round(first[0] + (second[0] - first[0]) * clamped),
        round(first[1] + (second[1] - first[1]) * clamped),
        round(first[2] + (second[2] - first[2]) * clamped),
    )


def _is_light_surface(color: tuple[int, int, int]) -> bool:
    return (0.299 * color[0] + 0.587 * color[1] + 0.114 * color[2]) > 140.0


def _stream_edge_fade(x_px: float, stream_len_logical: float) -> float:
    """Smooth 0..1 envelope in world-pixel space so growing length never shifts interior particles."""
    if x_px <= 0.0 or x_px >= stream_len_logical or stream_len_logical <= 0.0:
        return 0.0
    fade_in = min(1.0, x_px / _EDGE_FADE_IN_PX)
    fade_out = min(1.0, (stream_len_logical - x_px) / _EDGE_FADE_OUT_PX)
    return math.sin(fade_in * (math.pi * 0.5)) * math.sin(fade_out * (math.pi * 0.5))


def active_spark_positions(
    pulse_clock: float, stream_len_logical: float
) -> list[tuple[int, int, float, float]]:
    """Return active (track_index, spark_id, x_px, fade) for all visible sparks.

    Positions live in constant-velocity world-pixel coordinates (`dx/dt = spec.speed_px > 0`)
    with persistent `spark_id` across stride wraps, completely independent of stream growth.
    """
    if stream_len_logical <= 0.0:
        return []
    results: list[tuple[int, int, float, float]] = []
    for track_index, spec in enumerate(_SPARKS):
        total_travel = pulse_clock * spec.speed_px + spec.phase * _SPARK_STRIDE_PX
        wrap_count = math.floor(total_travel / _SPARK_STRIDE_PX)
        base_x = total_travel - wrap_count * _SPARK_STRIDE_PX
        instance = 0
        while True:
            x_px = base_x + instance * _SPARK_STRIDE_PX
            if x_px >= stream_len_logical:
                break
            fade = _stream_edge_fade(x_px, stream_len_logical) ** 0.85
            if fade >= 0.04:
                spark_id = wrap_count - instance
                results.append((track_index, spark_id, x_px, fade))
            instance += 1
    return results


def _spark_position_px(
    spec: _SparkSpec,
    x_px: float,
    stream_start_x: float,
    scale_unit: float,
    center_y: float,
    half_height: float,
) -> tuple[float, float]:
    pos_x = stream_start_x + x_px * scale_unit
    launch_arch = math.exp(-(((x_px - 36.0) / 48.0) ** 2)) * spec.arc_lift
    drift_wave = (
        math.sin(
            x_px * (2.0 * math.pi * spec.wave_freq / _BASE_STREAM_LEN_PX) + spec.phase * 6.28318
        )
        * spec.wave_amp
    )
    pos_y = center_y + half_height * (spec.y_bias - launch_arch + drift_wave)
    return pos_x, pos_y


def _draw_four_point_star(
    canvas: pygame.Surface,
    center: tuple[float, float],
    outer_radius: float,
    inner_ratio: float,
    rotation_rad: float,
    color: tuple[int, int, int, int],
) -> None:
    cx, cy = center
    inner_radius = outer_radius * inner_ratio
    points: list[tuple[float, float]] = []
    for index in range(8):
        angle = rotation_rad + index * (math.pi / 4.0)
        radius = outer_radius if index % 2 == 0 else inner_radius
        points.append((cx + math.cos(angle) * radius, cy + math.sin(angle) * radius))
    pygame.draw.polygon(canvas, color, points)


def _draw_silk_ribbon(
    canvas: pygame.Surface,
    stream_start_x: float,
    stream_len_logical: float,
    scale_unit: float,
    center_y: float,
    amplitude: float,
    pulse_clock: float,
    speed_px: float,
    phase_offset: float,
    wavelength_px: float,
    color: tuple[int, int, int],
    peak_alpha: int,
    thickness: int,
) -> None:
    if stream_len_logical <= 1.0 or wavelength_px <= 0.0:
        return
    wavenumber = (2.0 * math.pi) / wavelength_px
    angular_speed = speed_px * wavenumber
    prev_point: tuple[float, float] | None = None
    x_px = 0.0
    while True:
        clamped_x = min(x_px, stream_len_logical)
        envelope = _stream_edge_fade(clamped_x, stream_len_logical)
        wave = math.sin(clamped_x * wavenumber - pulse_clock * angular_speed + phase_offset)
        x = stream_start_x + clamped_x * scale_unit
        y = center_y + wave * amplitude * (0.35 + 0.65 * envelope)
        if prev_point is not None:
            seg_alpha = round(peak_alpha * (envelope**1.35))
            if seg_alpha > 2:
                pygame.draw.line(
                    canvas,
                    (*color, seg_alpha),
                    (round(prev_point[0]), round(prev_point[1])),
                    (round(x), round(y)),
                    thickness,
                )
        prev_point = (x, y)
        if clamped_x >= stream_len_logical:
            break
        x_px += _RIBBON_SAMPLE_STEP_PX


def draw_thinking_badge(
    painter: Painter, status_rect: pygame.Rect, pulse_clock: float, *, thinking_elapsed: float = 0.0
) -> None:
    theme = painter.theme
    safe_scale = max(0.5, painter.scale)
    max_logical_width = status_rect.width / safe_scale
    effective_logical_width = min(
        max_logical_width,
        THINKING_BASE_WIDTH_PX + THINKING_GROWTH_PX_PER_SECOND * max(0.0, thinking_elapsed),
    )
    card_width = min(
        status_rect.width,
        max(
            thinking_indicator_width(status_rect.width, safe_scale, thinking_elapsed),
            math.ceil(effective_logical_width * safe_scale),
        ),
    )
    card_height = min(status_rect.height, painter.scaled_pixels(38))
    if card_width < painter.scaled_pixels(56) or card_height < painter.scaled_pixels(22):
        return

    card_rect = pygame.Rect(
        status_rect.left, status_rect.centery - card_height // 2, card_width, card_height
    )
    discover_accent = theme.panel('discover')
    band_accent = theme.panel('spec')
    magic_accent = theme.color('status_in_progress')
    is_light = _is_light_surface(theme.background)

    ss = _SUPERSAMPLE
    hi_w = max(2, card_rect.width * ss)
    hi_h = max(2, card_rect.height * ss)
    overlay = painter.acquire_scratch_surface('discover_thinking_hi', hi_w, hi_h)

    hat_center_x_logical = card_rect.left + painter.scaled_pixels(16)
    hat_float_px = math.sin(pulse_clock * 2.05) * painter.scaled_pixels(1.5)
    hat_center_y_logical = card_rect.centery + hat_float_px - painter.scaled_pixels(1)
    hat_rel_x = (hat_center_x_logical - card_rect.left) * ss
    hat_rel_y = (hat_center_y_logical - card_rect.top) * ss

    float_norm = (math.sin(pulse_clock * 2.05) + 1.0) * 0.5
    shadow_w = round(painter.scaled_pixels(15) * ss * (0.86 + 0.18 * float_norm))
    shadow_h = max(2, round(painter.scaled_pixels(2.6) * ss))
    shadow_y = round((card_rect.height - painter.scaled_pixels(5)) * ss)
    shadow_alpha = round((32 if not is_light else 22) * (0.7 + 0.5 * float_norm))
    shadow_rgb = (0, 0, 0) if not is_light else _blend_rgb(theme.muted, discover_accent, 0.35)
    shadow_rect = pygame.Rect(
        round(hat_rel_x - shadow_w / 2), shadow_y - shadow_h // 2, shadow_w, shadow_h
    )
    pygame.draw.ellipse(overlay, (*shadow_rgb, shadow_alpha), shadow_rect)

    aura_pulse = 0.5 + 0.5 * math.sin(pulse_clock * 2.4)
    aura_center = (round(hat_rel_x), round(hat_rel_y - painter.scaled_pixels(0.5) * ss))
    for layer_radius_px, layer_factor in ((14.0, 0.42), (9.5, 0.65), (5.5, 0.85)):
        r = max(2, round(painter.scaled_pixels(layer_radius_px) * ss * (0.94 + 0.08 * aura_pulse)))
        a = round((16 if not is_light else 12) * layer_factor * (0.78 + 0.32 * aura_pulse))
        if a > 1:
            pygame.draw.circle(overlay, (*discover_accent, a), aura_center, r)

    scale_unit = safe_scale * ss
    stream_start_x = _STREAM_ORIGIN_PX * scale_unit
    stream_len_logical = max(
        0.0, effective_logical_width - _STREAM_ORIGIN_PX - _STREAM_RIGHT_PAD_PX
    )
    stream_center_y = hi_h * 0.54
    stream_half_h = hi_h * 0.30

    if stream_len_logical > 18.0:
        _draw_silk_ribbon(
            overlay,
            stream_start_x,
            stream_len_logical,
            scale_unit,
            stream_center_y,
            stream_half_h * 0.42,
            pulse_clock,
            speed_px=36.0,
            phase_offset=0.0,
            wavelength_px=92.0,
            color=discover_accent,
            peak_alpha=44 if not is_light else 56,
            thickness=max(1, round(1.1 * ss)),
        )
        _draw_silk_ribbon(
            overlay,
            stream_start_x + 4.0 * scale_unit,
            max(0.0, stream_len_logical - 6.0),
            scale_unit,
            stream_center_y,
            stream_half_h * 0.34,
            pulse_clock,
            speed_px=28.0,
            phase_offset=2.1,
            wavelength_px=74.0,
            color=magic_accent,
            peak_alpha=34 if not is_light else 44,
            thickness=max(1, round(0.95 * ss)),
        )

        triad = (discover_accent, band_accent, magic_accent)
        core_highlight = (255, 255, 255) if not is_light else theme.surface

        for track_index, spark_id, x_px, fade in active_spark_positions(
            pulse_clock, stream_len_logical
        ):
            spec = _SPARKS[track_index]
            id_phase = spark_id * 0.37
            twinkle = 0.78 + 0.22 * math.sin(
                pulse_clock * spec.twinkle_freq + (spec.phase + id_phase) * 11.0
            )
            intensity = fade * twinkle
            spark_color = triad[(spec.color_slot + spark_id) % 3]

            for trail_step in (3, 2, 1):
                trail_x_px = x_px - trail_step * _WAKE_STEP_PX
                if trail_x_px <= 1.0:
                    continue
                tx, ty = _spark_position_px(
                    spec, trail_x_px, stream_start_x, scale_unit, stream_center_y, stream_half_h
                )
                trail_fade = (_stream_edge_fade(trail_x_px, stream_len_logical) ** 0.9) * (
                    0.42 / trail_step
                )
                trail_alpha = round((150 if not is_light else 170) * trail_fade)
                trail_r = max(1, round(spec.radius * 0.26 * scale_unit * (1.1 - trail_step * 0.2)))
                if trail_alpha > 4:
                    pygame.draw.circle(
                        overlay, (*spark_color, trail_alpha), (round(tx), round(ty)), trail_r
                    )

            sx, sy = _spark_position_px(
                spec, x_px, stream_start_x, scale_unit, stream_center_y, stream_half_h
            )
            outer_r = spec.radius * scale_unit * (0.62 + 0.44 * intensity)
            glow_r = max(2, round(outer_r * 1.15))
            glow_alpha = round((54 if not is_light else 42) * intensity)
            if glow_alpha > 3:
                pygame.draw.circle(
                    overlay, (*spark_color, glow_alpha), (round(sx), round(sy)), glow_r
                )

            star_alpha = round((235 if not is_light else 245) * intensity)
            rotation = pulse_clock * spec.spin_rate + (spec.phase + id_phase) * math.pi
            _draw_four_point_star(
                overlay,
                (sx, sy),
                outer_r,
                inner_ratio=0.30,
                rotation_rad=rotation,
                color=(*spark_color, star_alpha),
            )
            core_alpha = round((175 if not is_light else 135) * intensity)
            if core_alpha > 10 and outer_r >= 2.2:
                pygame.draw.circle(
                    overlay,
                    (*core_highlight, core_alpha),
                    (round(sx), round(sy)),
                    max(1, round(outer_r * 0.24)),
                )

        for mote_phase, mote_speed_px, mote_y_bias, mote_r, color_slot in _MICRO_MOTES:
            total_travel = pulse_clock * mote_speed_px + mote_phase * _MOTE_STRIDE_PX
            wrap_count = math.floor(total_travel / _MOTE_STRIDE_PX)
            base_x = total_travel - wrap_count * _MOTE_STRIDE_PX
            instance = 0
            while True:
                x_px = base_x + instance * _MOTE_STRIDE_PX
                if x_px >= stream_len_logical:
                    break
                m_fade = _stream_edge_fade(x_px, stream_len_logical)
                if m_fade >= 0.08:
                    mote_id = wrap_count - instance
                    mx = stream_start_x + x_px * scale_unit
                    my = stream_center_y + stream_half_h * (
                        mote_y_bias - 0.14 * math.sin(x_px * 0.032 + mote_phase * 6.28318)
                    )
                    m_alpha = round((130 if not is_light else 155) * m_fade)
                    pygame.draw.circle(
                        overlay,
                        (*triad[(color_slot + mote_id) % 3], m_alpha),
                        (round(mx), round(my)),
                        max(1, round(mote_r * scale_unit)),
                    )
                instance += 1

    downsampled = painter.acquire_scratch_surface(
        'discover_thinking_lo', card_rect.width, card_rect.height
    )
    pygame.transform.smoothscale(overlay, card_rect.size, downsampled)
    painter.surface.blit(downsampled, card_rect.topleft)

    raw_tilt = math.sin(pulse_clock * 1.45 - 0.35) * 6.0 - 1.5
    quantized_tilt = round(raw_tilt * 2.0) / 2.0
    hat_size = painter.scaled_pixels(24)
    painter.icon(
        'ui/top_hat',
        (round(hat_center_x_logical), round(hat_center_y_logical)),
        hat_size,
        discover_accent,
        angle=quantized_tilt,
    )
