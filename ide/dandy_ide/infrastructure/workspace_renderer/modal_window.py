from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import pygame

from dandy_ide.domain.animation import SlideTransition
from dandy_ide.infrastructure.workspace_renderer.constants import ICON_HEADER_PX
from dandy_ide.infrastructure.workspace_renderer.geometry import clamp_to_window
from dandy_ide.infrastructure.workspace_renderer.metrics import Metrics
from dandy_ide.infrastructure.workspace_renderer.planning_rows import draw_theme_button
from dandy_ide.infrastructure.workspace_renderer.widgets import EDGE_STROKE_WIDTH, Painter

MODAL_BACKDROP_ALPHA = 152
MODAL_CORNER_RADIUS_PX = 8
MODAL_BORDER_STROKE_PX = 2
MODAL_PADDING_PX = 14
MODAL_HEADER_HEIGHT_PX = 42
MODAL_CLOSE_SIZE_PX = 26
MODAL_CLOSE_RADIUS_PX = 5
MODAL_BODY_RADIUS_PX = 6
MODAL_NAV_BUTTON_WIDTH_PX = 78
MODAL_METADATA_HEIGHT_PX = 68
MODAL_DEFAULT_WIDTH_PX = 760
MODAL_DEFAULT_HEIGHT_PX = 540


@dataclass(frozen=True)
class ModalShellGeometry:
    rect: pygame.Rect
    pad: int
    header_height: int
    close_button: pygame.Rect
    footer_y: int
    prev_button: pygame.Rect
    next_button: pygame.Rect
    content_top: int


def modal_shell_geometry(
    size: tuple[int, int],
    metrics: Metrics,
    *,
    preferred_width: int = MODAL_DEFAULT_WIDTH_PX,
    preferred_height: int = MODAL_DEFAULT_HEIGHT_PX,
    min_width: int = 320,
    min_height: int = 260,
) -> ModalShellGeometry:
    width, height = size
    pad = metrics.scaled_pixels(MODAL_PADDING_PX)
    modal_w = min(metrics.scaled_pixels(preferred_width), width - 2 * metrics.padding)
    modal_h = min(
        metrics.scaled_pixels(preferred_height),
        height - metrics.top_bar_height - 2 * metrics.padding,
    )
    rect = pygame.Rect(0, 0, max(min_width, modal_w), max(min_height, modal_h))
    rect.centerx = width // 2
    rect.centery = metrics.top_bar_height + (height - metrics.top_bar_height) // 2
    rect = clamp_to_window(rect, size, metrics.padding)

    header_h = metrics.scaled_pixels(MODAL_HEADER_HEIGHT_PX)
    close_size = metrics.scaled_pixels(MODAL_CLOSE_SIZE_PX)
    close_btn = pygame.Rect(
        rect.right - pad - close_size,
        rect.top + (header_h - close_size) // 2,
        close_size,
        close_size,
    )

    btn_h = metrics.button_height
    footer_y = rect.bottom - pad - btn_h
    nav_w = metrics.scaled_pixels(MODAL_NAV_BUTTON_WIDTH_PX)
    prev_btn = pygame.Rect(rect.left + pad, footer_y, nav_w, btn_h)
    next_btn = pygame.Rect(prev_btn.right + metrics.gap, footer_y, nav_w, btn_h)
    content_top = rect.top + header_h + metrics.scaled_pixels(MODAL_METADATA_HEIGHT_PX)
    return ModalShellGeometry(
        rect=rect,
        pad=pad,
        header_height=header_h,
        close_button=close_btn,
        footer_y=footer_y,
        prev_button=prev_btn,
        next_button=next_btn,
        content_top=content_top,
    )


def blend_color(
    first: tuple[int, int, int], second: tuple[int, int, int], ratio: float
) -> tuple[int, int, int]:
    return (
        round(first[0] + (second[0] - first[0]) * ratio),
        round(first[1] + (second[1] - first[1]) * ratio),
        round(first[2] + (second[2] - first[2]) * ratio),
    )


def wrap_paragraphs(
    painter: Painter, font: pygame.font.Font, text: str, max_width: int
) -> list[str]:
    wrapped: list[str] = []
    paragraphs = text.splitlines() or ['']
    for paragraph in paragraphs:
        if not paragraph.strip():
            wrapped.append('')
            continue
        lines = painter._wrap(paragraph, max_width, font, max_lines=None)
        wrapped.extend(lines or [''])
    return wrapped or ['']


def _compact_timezone_label(local_datetime: datetime) -> str:
    timezone_name = (local_datetime.tzname() or '').strip()
    if not timezone_name:
        return ''
    if len(timezone_name) <= 6 and ' ' not in timezone_name:
        return timezone_name
    initials = ''.join(word[0].upper() for word in timezone_name.split() if word)
    if len(initials) >= 2:
        return initials
    return local_datetime.strftime('%z')


def format_timestamp(raw_timestamp: str) -> str:
    cleaned = raw_timestamp.strip()
    if not cleaned:
        return ''
    try:
        parsed_datetime = datetime.fromisoformat(cleaned)
    except ValueError:
        return cleaned.replace('T', ' ')
    if parsed_datetime.tzinfo is None:
        parsed_datetime = parsed_datetime.replace(tzinfo=UTC)
    local_datetime = parsed_datetime.astimezone()
    formatted = local_datetime.strftime('%Y-%m-%d %H:%M:%S')
    timezone_label = _compact_timezone_label(local_datetime)
    return f'{formatted} {timezone_label}' if timezone_label else formatted


def resolve_animated_border_color(
    current_color: tuple[int, int, int],
    outgoing_color: tuple[int, int, int] | None,
    slide: SlideTransition | None,
) -> tuple[int, int, int]:
    if slide is not None and slide.active and outgoing_color is not None:
        return blend_color(outgoing_color, current_color, slide.eased)
    return current_color


def draw_modal_shell(
    painter: Painter,
    rect: pygame.Rect,
    close_rect: pygame.Rect,
    *,
    title: str,
    icon_name: str,
    icon_color: tuple[int, int, int],
    border_color: tuple[int, int, int],
    position: int = 0,
    total: int = 0,
    outgoing_position: int | None = None,
    slide: SlideTransition | None = None,
    mouse_pos: tuple[int, int] | None = None,
    right_reserve: int = 0,
) -> pygame.Rect:
    """Draw the standard inspector modal frame: dim backdrop, 2px rounded animated border,
    header divider, gliding segmented position bar, icon/title, and rounded close button.

    Returns the header rectangle.
    """
    theme = painter.theme
    painter.dim_backdrop(alpha=MODAL_BACKDROP_ALPHA)

    painter.box(
        rect,
        border=border_color,
        fill=theme.overlay,
        radius=painter.scaled_pixels(MODAL_CORNER_RADIUS_PX),
        stroke=MODAL_BORDER_STROKE_PX,
    )

    pad = painter.scaled_pixels(MODAL_PADDING_PX)
    header_height = painter.scaled_pixels(MODAL_HEADER_HEIGHT_PX)
    header_rect = pygame.Rect(rect.left, rect.top, rect.width, header_height)
    pygame.draw.line(
        painter.surface,
        theme.border,
        (rect.left + 1, header_rect.bottom),
        (rect.right - 1, header_rect.bottom),
        1,
    )

    if total > 0:
        track_left = rect.left + 2
        track_right = rect.right - 2
        track_w = max(1, track_right - track_left)
        segment_w = track_w / total
        if slide is not None and slide.active and outgoing_position is not None:
            visual_pos = outgoing_position + (position - outgoing_position) * slide.eased
        else:
            visual_pos = float(position)
        bar_left = max(track_left, round(track_left + visual_pos * segment_w))
        bar_right = min(track_right, round(track_left + (visual_pos + 1.0) * segment_w))
        bar_w = max(1, bar_right - bar_left)
        pygame.draw.rect(
            painter.surface,
            border_color,
            (bar_left, header_rect.bottom - EDGE_STROKE_WIDTH + 1, bar_w, EDGE_STROKE_WIDTH),
        )

    icon_size = painter.scaled_pixels(ICON_HEADER_PX)
    icon_center = (rect.left + pad + icon_size // 2, header_rect.centery)
    painter.icon(icon_name, icon_center, icon_size, icon_color)

    title_x = rect.left + pad + icon_size + painter.scaled_pixels(8)
    title_rect = pygame.Rect(
        title_x,
        header_rect.top,
        max(20, close_rect.left - right_reserve - title_x - painter.scaled_pixels(8)),
        header_rect.height,
    )
    painter.clipped(title, title_rect, theme.text, pad=0)

    close_hovered = mouse_pos is not None and close_rect.collidepoint(mouse_pos)
    painter.box(
        close_rect,
        border=theme.accent if close_hovered else theme.border,
        fill=theme.box if close_hovered else theme.surface,
        radius=painter.scaled_pixels(MODAL_CLOSE_RADIUS_PX),
    )
    painter.icon(
        'ui/close',
        close_rect.center,
        painter.scaled_pixels(13),
        theme.icon_active if close_hovered else theme.icon_muted,
    )
    return header_rect


def draw_modal_slide(
    painter: Painter,
    rect: pygame.Rect,
    header_bottom: int,
    clip_bottom: int,
    slide: SlideTransition | None,
    *,
    has_outgoing: bool,
    draw_outgoing: Callable[[int], None],
    draw_incoming: Callable[[int], int],
) -> int:
    """Clip and render horizontal slide transition between outgoing and incoming modal bodies."""
    if slide is not None and slide.active and has_outgoing:
        travel = rect.width
        eased = slide.eased
        outgoing_dx = round(-slide.direction * eased * travel)
        incoming_dx = round(slide.direction * (1.0 - eased) * travel)
        clip_rect = pygame.Rect(
            rect.left + 2,
            header_bottom + 1,
            max(0, rect.width - 4),
            max(0, clip_bottom - header_bottom),
        )
        previous_clip = painter.surface.get_clip()
        painter.surface.set_clip(
            previous_clip.clip(clip_rect) if previous_clip is not None else clip_rect
        )
        try:
            draw_outgoing(outgoing_dx)
            return draw_incoming(incoming_dx)
        finally:
            painter.surface.set_clip(previous_clip)
    return draw_incoming(0)


def draw_modal_metadata_strip(
    painter: Painter,
    rect: pygame.Rect,
    header_bottom: int,
    *,
    pill_label: str,
    pill_color: tuple[int, int, int],
    pill_width_px: int = 126,
    timestamp: str = '',
    context_text: str = '',
    range_label: str = '',
    offset_x: int = 0,
) -> None:
    """Draw the standardized two-row metadata strip below the modal header."""
    theme = painter.theme
    pad = painter.scaled_pixels(MODAL_PADDING_PX)
    shifted_left = rect.left + offset_x
    shifted_right = rect.right + offset_x

    meta_top = header_bottom + painter.scaled_pixels(10)
    pill_w = painter.scaled_pixels(pill_width_px)
    pill_h = painter.scaled_pixels(22)
    status_pill = pygame.Rect(shifted_left + pad, meta_top, pill_w, pill_h)
    painter.pill(status_pill, pill_label, pill_color)

    formatted_ts = format_timestamp(timestamp)
    if formatted_ts:
        ts_surf = painter.glyphs(painter.small_font, formatted_ts, theme.muted)
        ts_x = shifted_right - pad - ts_surf.get_width()
        if ts_x > status_pill.right + painter.scaled_pixels(10):
            painter.surface.blit(ts_surf, (ts_x, status_pill.centery - ts_surf.get_height() // 2))

    context_y = status_pill.bottom + painter.scaled_pixels(8)
    context_h = painter.scaled_pixels(20)
    range_reserve = 0
    if range_label:
        range_surf = painter.glyphs(painter.small_font, range_label, theme.muted)
        range_reserve = range_surf.get_width() + painter.scaled_pixels(12)
        painter.surface.blit(
            range_surf,
            (
                shifted_right - pad - range_surf.get_width(),
                context_y + (context_h - range_surf.get_height()) // 2,
            ),
        )
    if context_text:
        context_w = max(20, rect.width - 2 * pad - range_reserve)
        painter.clipped(
            context_text,
            pygame.Rect(shifted_left + pad, context_y, context_w, context_h),
            theme.muted,
            small=True,
            pad=0,
        )


def draw_modal_body_box(painter: Painter, body_rect: pygame.Rect) -> None:
    theme = painter.theme
    painter.box(
        body_rect,
        border=theme.border,
        fill=theme.field,
        radius=painter.scaled_pixels(MODAL_BODY_RADIUS_PX),
    )


def draw_modal_scrollbar(
    painter: Painter,
    body_rect: pygame.Rect,
    *,
    total_lines: int,
    visible_lines: int,
    scroll: int,
    scroll_target: str | None = None,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    if total_lines <= visible_lines:
        return
    theme = painter.theme
    max_scroll = max(1, total_lines - visible_lines)
    track_w = max(4, painter.scaled_pixels(6))
    track_x = body_rect.right - painter.scaled_pixels(6) - track_w
    track_y = body_rect.top + painter.scaled_pixels(8)
    track_h = max(20, body_rect.height - painter.scaled_pixels(16))
    track_rect = pygame.Rect(track_x, track_y, track_w, track_h)
    pygame.draw.rect(painter.surface, theme.surface, track_rect, border_radius=track_w // 2)
    thumb_h = max(painter.scaled_pixels(22), int(track_h * (visible_lines / total_lines)))
    scroll_ratio = max(0.0, min(1.0, scroll / max_scroll))
    thumb_y = track_y + int((track_h - thumb_h) * scroll_ratio)
    thumb_rect = pygame.Rect(track_x, thumb_y, track_w, thumb_h)
    bar_hot = (scroll_target is not None and painter.active_scrollbar == scroll_target) or (
        mouse_pos is not None
        and track_rect.inflate(painter.scaled_pixels(10), 0).collidepoint(mouse_pos)
    )
    pygame.draw.rect(
        painter.surface,
        theme.accent if bar_hot else theme.border_strong,
        thumb_rect,
        border_radius=track_w // 2,
    )
    if scroll_target is not None:
        painter.register_scrollbar(
            scroll_target,
            track_rect,
            thumb_rect,
            max_scroll=float(max_scroll),
            current_scroll=float(scroll),
            orientation='vertical',
        )


def _fit_hint_segments(
    painter: Painter, font: pygame.font.Font, hint_text: str, max_width: int
) -> str | None:
    if painter._measure_text(font, hint_text) <= max_width:
        return hint_text
    parts = [part.strip() for part in hint_text.split('·') if part.strip()]
    while len(parts) > 1:
        parts.pop()
        candidate = ' · '.join(parts)
        if painter._measure_text(font, candidate) <= max_width:
            return candidate
    if parts and painter._measure_text(font, parts[0]) <= max_width:
        return parts[0]
    return None


def draw_modal_footer_nav(
    painter: Painter,
    prev_rect: pygame.Rect,
    next_rect: pygame.Rect,
    *,
    total: int,
    right_bound: int,
    hint_text: str,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    theme = painter.theme
    can_step = total > 1
    draw_theme_button(
        painter,
        prev_rect,
        '← Prev',
        solid=False,
        disabled=not can_step,
        hovered=can_step and mouse_pos is not None and prev_rect.collidepoint(mouse_pos),
    )
    draw_theme_button(
        painter,
        next_rect,
        'Next →',
        solid=False,
        disabled=not can_step,
        hovered=can_step and mouse_pos is not None and next_rect.collidepoint(mouse_pos),
    )

    hint_left = next_rect.right + painter.scaled_pixels(12)
    hint_width = right_bound - hint_left - painter.scaled_pixels(12)
    if hint_width > painter.scaled_pixels(80) and hint_text:
        hint_rect = pygame.Rect(hint_left, prev_rect.top, hint_width, prev_rect.height)
        active_font = painter.small_font
        fitted: str | None = None
        if painter._measure_text(active_font, hint_text) <= hint_width:
            fitted = hint_text
        elif painter._measure_text(painter.hint_font, hint_text) <= hint_width:
            active_font = painter.hint_font
            fitted = hint_text
        else:
            active_font = painter.hint_font
            fitted = _fit_hint_segments(painter, active_font, hint_text, hint_width)
        if fitted:
            image = painter.glyphs(active_font, fitted, theme.muted)
            painter.surface.blit(image, image.get_rect(center=hint_rect.center))
