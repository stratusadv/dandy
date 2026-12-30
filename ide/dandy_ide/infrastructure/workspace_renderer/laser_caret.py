from __future__ import annotations

import math
from typing import TYPE_CHECKING

import pygame

from dandy_ide.domain.animation import smooth_approach
from dandy_ide.domain.explorer.editor import (
    CURSOR_BLINK_IDLE_DELAY,
    CURSOR_BLINK_PERIOD,
    CURSOR_HEAD_GLIDE_SPEED,
    CURSOR_TRAIL_GLIDE_SPEED,
)

if TYPE_CHECKING:
    from dandy_ide.infrastructure.workspace_renderer.widgets import Painter

_PIXEL_GLIDE_EPSILON = 0.35
_BEAM_MIN_DISTANCE_PX = 1.5
_MAX_GLIDE_DISTANCE_PX = 1400.0


def _blend_rgb(
    base: tuple[int, int, int], target: tuple[int, int, int], factor: float
) -> tuple[int, int, int]:
    return (
        round(base[0] + (target[0] - base[0]) * factor),
        round(base[1] + (target[1] - base[1]) * factor),
        round(base[2] + (target[2] - base[2]) * factor),
    )


class LaserCaretTracker:
    """Two-speed exponential screen-space caret glider shared by inputs, palette, and terminal."""

    def __init__(self) -> None:
        self.context_key: str | None = None
        self.target_x: float = 0.0
        self.target_y: float = 0.0
        self.head_x: float = 0.0
        self.head_y: float = 0.0
        self.trail_x: float = 0.0
        self.trail_y: float = 0.0
        self.idle_seconds: float = 0.0
        self._has_position: bool = False

    def clear_context(self) -> None:
        self.context_key = None
        self._has_position = False
        self.idle_seconds = 0.0

    def update_target(
        self, context_key: str, target_x: float, target_y: float, *, animated: bool = True
    ) -> None:
        tx = float(target_x)
        ty = float(target_y)
        changed_context = context_key != self.context_key or not self._has_position
        jump_dist = math.hypot(tx - self.head_x, ty - self.head_y) if self._has_position else 0.0
        if changed_context or not animated or jump_dist > _MAX_GLIDE_DISTANCE_PX:
            self.context_key = context_key
            self.target_x = tx
            self.target_y = ty
            self.head_x = tx
            self.head_y = ty
            self.trail_x = tx
            self.trail_y = ty
            self.idle_seconds = 0.0
            self._has_position = True
            return

        if abs(tx - self.target_x) > 0.25 or abs(ty - self.target_y) > 0.25:
            self.target_x = tx
            self.target_y = ty
            self.idle_seconds = 0.0

    def tick(self, dt: float, *, animated: bool = True) -> None:
        if not self._has_position:
            return
        step = max(0.0, float(dt))
        if not animated:
            self.head_x = self.target_x
            self.head_y = self.target_y
            self.trail_x = self.target_x
            self.trail_y = self.target_y
        else:
            self.head_x = smooth_approach(
                self.head_x, self.target_x, step, speed=CURSOR_HEAD_GLIDE_SPEED
            )
            self.head_y = smooth_approach(
                self.head_y, self.target_y, step, speed=CURSOR_HEAD_GLIDE_SPEED
            )
            self.trail_x = smooth_approach(
                self.trail_x, self.target_x, step, speed=CURSOR_TRAIL_GLIDE_SPEED
            )
            self.trail_y = smooth_approach(
                self.trail_y, self.target_y, step, speed=CURSOR_TRAIL_GLIDE_SPEED
            )
            if abs(self.head_x - self.target_x) <= _PIXEL_GLIDE_EPSILON:
                self.head_x = self.target_x
            if abs(self.head_y - self.target_y) <= _PIXEL_GLIDE_EPSILON:
                self.head_y = self.target_y
            if abs(self.trail_x - self.target_x) <= _PIXEL_GLIDE_EPSILON:
                self.trail_x = self.target_x
            if abs(self.trail_y - self.target_y) <= _PIXEL_GLIDE_EPSILON:
                self.trail_y = self.target_y
        if self.is_gliding:
            self.idle_seconds = 0.0
        else:
            self.idle_seconds += step

    @property
    def is_gliding(self) -> bool:
        if not self._has_position:
            return False
        return (
            abs(self.head_x - self.target_x) > _PIXEL_GLIDE_EPSILON
            or abs(self.head_y - self.target_y) > _PIXEL_GLIDE_EPSILON
            or abs(self.trail_x - self.target_x) > _PIXEL_GLIDE_EPSILON
            or abs(self.trail_y - self.target_y) > _PIXEL_GLIDE_EPSILON
        )

    @property
    def is_visible(self) -> bool:
        if not self._has_position:
            return True
        if self.is_gliding or self.idle_seconds < CURSOR_BLINK_IDLE_DELAY:
            return True
        phase = (self.idle_seconds - CURSOR_BLINK_IDLE_DELAY) % CURSOR_BLINK_PERIOD
        return phase < (CURSOR_BLINK_PERIOD * 0.52)

    def seconds_until_next_blink_flip(self) -> float | None:
        if not self._has_position:
            return None
        if self.is_gliding:
            return 0.016
        if self.idle_seconds < CURSOR_BLINK_IDLE_DELAY:
            return max(0.02, CURSOR_BLINK_IDLE_DELAY - self.idle_seconds + 0.005)
        phase = (self.idle_seconds - CURSOR_BLINK_IDLE_DELAY) % CURSOR_BLINK_PERIOD
        on_duration = CURSOR_BLINK_PERIOD * 0.52
        remaining = (on_duration - phase) if phase < on_duration else (CURSOR_BLINK_PERIOD - phase)
        return max(0.02, remaining + 0.005)


def draw_laser_caret_beam(
    painter: Painter,
    *,
    head_x: float,
    head_y: float,
    trail_x: float,
    trail_y: float,
    caret_w: int,
    caret_h: int,
    clip_bounds: pygame.Rect,
    visible: bool = True,
    style: str = 'bar',
    block_alpha: int = 145,
    scratch_slot: str = 'caret_trail',
) -> None:
    """Render a stationary caret or its luminous two-stage laser glide ribbon."""
    theme = painter.theme
    cursor_color = theme.cursor
    safe_w = max(2, int(caret_w))
    safe_h = max(4, int(caret_h))

    dx = head_x - trail_x
    dy = head_y - trail_y
    dist = math.hypot(dx, dy)

    if dist < _BEAM_MIN_DISTANCE_PX:
        if not visible:
            return
        draw_x = round(head_x)
        draw_y = round(head_y)
        if not clip_bounds.colliderect(pygame.Rect(draw_x, draw_y, safe_w, safe_h)):
            return
        if style == 'block':
            block_surf = painter.acquire_scratch_surface(scratch_slot, safe_w, safe_h)
            block_surf.fill((*cursor_color, block_alpha))
            painter.surface.blit(block_surf, (draw_x, draw_y))
        elif style == 'underline':
            line_h = max(2, painter.scaled_pixels(2))
            pygame.draw.rect(
                painter.surface,
                cursor_color,
                pygame.Rect(draw_x, draw_y + safe_h - line_h, safe_w, line_h),
            )
        else:
            pygame.draw.rect(
                painter.surface, cursor_color, pygame.Rect(draw_x, draw_y, safe_w, safe_h)
            )
        return

    if clip_bounds.width <= 0 or clip_bounds.height <= 0:
        return

    pad = max(6, painter.scaled_pixels(8))
    min_x = math.floor(min(head_x, trail_x)) - pad
    max_x = math.ceil(max(head_x, trail_x) + safe_w) + pad
    min_y = math.floor(min(head_y, trail_y)) - pad
    max_y = math.ceil(max(head_y, trail_y) + safe_h) + pad
    box = pygame.Rect(min_x, min_y, max(1, max_x - min_x), max(1, max_y - min_y)).clip(clip_bounds)
    if box.width <= 0 or box.height <= 0:
        return

    overlay = painter.acquire_scratch_surface(scratch_slot, box.width, box.height)
    hx = head_x - box.left
    hy = head_y - box.top
    tx = trail_x - box.left
    ty = trail_y - box.top

    half_h = safe_h / 2.0
    h_cx = hx + safe_w * 0.5
    h_cy = hy + half_h
    t_cx = tx + safe_w * 0.5
    t_cy = ty + half_h

    is_light = theme.is_light
    glow_color = _blend_rgb(cursor_color, (255, 255, 255), 0.48 if not is_light else 0.42)
    body_color = _blend_rgb(cursor_color, (255, 255, 255), 0.56 if not is_light else 0.48)
    core_color = _blend_rgb(cursor_color, (255, 255, 255), 0.88 if not is_light else 0.78)
    glow_alpha = 36 if not is_light else 42
    far_ribbon_alpha = 44 if not is_light else 48
    near_ribbon_alpha = 90 if not is_light else 94
    far_core_alpha = 115 if not is_light else 110
    near_core_alpha = 215 if not is_light else 195

    m_cx = (t_cx + h_cx) * 0.5
    m_cy = (t_cy + h_cy) * 0.5

    nx = -dy / dist
    ny = dx / dist
    bloom_head_r = max(4.5, half_h * 0.62)
    bloom_tail_r = 1.2
    bloom_quad = [
        (t_cx + nx * bloom_tail_r, t_cy + ny * bloom_tail_r),
        (h_cx + nx * bloom_head_r, h_cy + ny * bloom_head_r),
        (h_cx - nx * bloom_head_r, h_cy - ny * bloom_head_r),
        (t_cx - nx * bloom_tail_r, t_cy - ny * bloom_tail_r),
    ]
    pygame.draw.polygon(overlay, (*glow_color, glow_alpha), bloom_quad)

    if abs(dx) >= 2.0:
        tail_h = max(1.0, half_h * 0.12)
        mid_h = half_h * 0.54
        far_quad = [
            (t_cx, t_cy - tail_h),
            (m_cx, m_cy - mid_h),
            (m_cx, m_cy + mid_h),
            (t_cx, t_cy + tail_h),
        ]
        near_quad = [
            (m_cx, m_cy - mid_h),
            (h_cx, h_cy - half_h),
            (h_cx, h_cy + half_h),
            (m_cx, m_cy + mid_h),
        ]
    else:
        head_w = max(2.2, safe_w * 1.35)
        mid_w = max(1.4, safe_w * 0.78)
        tail_w = 0.6
        far_quad = [
            (t_cx - tail_w, t_cy),
            (m_cx - mid_w, m_cy),
            (m_cx + mid_w, m_cy),
            (t_cx + tail_w, t_cy),
        ]
        near_quad = [
            (m_cx - mid_w, m_cy),
            (h_cx - head_w, h_cy),
            (h_cx + head_w, h_cy),
            (m_cx + mid_w, m_cy),
        ]
    pygame.draw.polygon(overlay, (*body_color, far_ribbon_alpha), far_quad)
    pygame.draw.polygon(overlay, (*body_color, near_ribbon_alpha), near_quad)

    core_width = max(2, painter.scaled_pixels(2))
    pygame.draw.line(
        overlay,
        (*core_color, far_core_alpha),
        (round(t_cx), round(t_cy)),
        (round(m_cx), round(m_cy)),
        max(1, core_width - 1),
    )
    pygame.draw.line(
        overlay,
        (*core_color, near_core_alpha),
        (round(m_cx), round(m_cy)),
        (round(h_cx), round(h_cy)),
        core_width,
    )

    if style == 'block':
        head_glow_rect = pygame.Rect(round(hx) - 2, round(hy) - 1, safe_w + 4, safe_h + 2)
        pygame.draw.rect(overlay, (*glow_color, 54), head_glow_rect, border_radius=2)
        pygame.draw.rect(
            overlay,
            (*cursor_color, min(255, block_alpha + 40)),
            (round(hx), round(hy), safe_w, safe_h),
        )
    elif style == 'underline':
        line_h = max(2, painter.scaled_pixels(2))
        head_glow_rect = pygame.Rect(
            round(hx) - 2, round(hy) + safe_h - line_h - 1, safe_w + 4, line_h + 2
        )
        pygame.draw.rect(overlay, (*glow_color, 64), head_glow_rect, border_radius=2)
        pygame.draw.rect(
            overlay, (*cursor_color, 255), (round(hx), round(hy) + safe_h - line_h, safe_w, line_h)
        )
    else:
        head_glow_rect = pygame.Rect(round(hx) - 2, round(hy) - 1, safe_w + 4, safe_h + 2)
        pygame.draw.rect(overlay, (*glow_color, 54), head_glow_rect, border_radius=2)
        blade_rect = pygame.Rect(round(hx), round(hy), safe_w, safe_h)
        pygame.draw.rect(overlay, (*cursor_color, 255), blade_rect)

    painter.surface.blit(overlay, box.topleft)
