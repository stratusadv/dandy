import pygame

from dandy_ide.domain.planning import WorkStatus
from dandy_ide.infrastructure.workspace_renderer.constants import BORDER_RADIUS, ICON_BUTTON_PX
from dandy_ide.infrastructure.workspace_renderer.widgets import (
    EDGE_STROKE_WIDTH,
    HAIRLINE_WIDTH,
    Painter,
)

ROW_CORNER_RADIUS = 4


def draw_status_dot(
    painter: Painter,
    center: tuple[int, int],
    status: WorkStatus,
    *,
    archived: bool = False,
    radius_px: int = 3,
) -> None:
    theme = painter.theme
    radius = max(2, painter.scaled_pixels(radius_px))
    if archived:
        pygame.draw.circle(painter.surface, theme.color('status_archived'), center, radius, 1)
        return
    color = theme.status(status.value)
    if status == WorkStatus.PLANNING:
        pygame.draw.circle(painter.surface, color, center, radius, 1)
        return
    pygame.draw.circle(painter.surface, color, center, radius)


def draw_list_section_divider(painter: Painter, label: str, divider_rect: pygame.Rect) -> None:
    theme = painter.theme
    pad_left = painter.scaled_pixels(4)
    label_rect = pygame.Rect(
        divider_rect.left + pad_left,
        divider_rect.bottom - painter.scaled_pixels(15),
        max(16, divider_rect.width - pad_left),
        painter.scaled_pixels(14),
    )
    painter.clipped(label, label_rect, theme.muted, small=True, pad=0, font=painter.hint_font)
    label_width = painter._measure_text(painter.hint_font, label)
    line_left = label_rect.left + label_width + painter.scaled_pixels(6)
    line_right = divider_rect.right - painter.scaled_pixels(2)
    if line_right > line_left + painter.scaled_pixels(6):
        line_y = label_rect.centery
        pygame.draw.line(
            painter.surface, theme.border, (line_left, line_y), (line_right, line_y), 1
        )


def draw_list_row_bg(
    painter: Painter,
    rect: pygame.Rect,
    *,
    selected: bool,
    focused: bool,  # noqa: ARG001
    hovered: bool,
    accent: tuple[int, int, int],  # noqa: ARG001
) -> None:
    theme = painter.theme
    radius = painter.scaled_pixels(ROW_CORNER_RADIUS)
    if selected:
        pygame.draw.rect(painter.surface, theme.selected_row, rect, border_radius=radius)
    elif hovered:
        pygame.draw.rect(painter.surface, theme.box, rect, border_radius=radius)


def draw_progress_rail(
    painter: Painter,
    rect: pygame.Rect,
    completed: int,
    total: int,
    *,
    color: tuple[int, int, int] | None = None,
    draw_track: bool = False,
    inset_px: int = ROW_CORNER_RADIUS,
) -> None:
    if total <= 0:
        return
    ratio = max(0.0, min(1.0, completed / total))
    pad = painter.scaled_pixels(inset_px)
    bar_height = EDGE_STROKE_WIDTH
    track = pygame.Rect(
        rect.left + pad, rect.bottom - bar_height, max(6, rect.width - 2 * pad), bar_height
    )
    if draw_track:
        pygame.draw.rect(painter.surface, painter.theme.border, track)
    if ratio > 0.0:
        fill_width = max(painter.scaled_pixels(4), round(track.width * ratio))
        fill_color = color if color is not None else painter.theme.color('status_complete')
        pygame.draw.rect(
            painter.surface, fill_color, (track.left, track.top, fill_width, bar_height)
        )


def draw_detail_header(
    painter: Painter,
    header_rect: pygame.Rect,
    *,
    focused: bool,
    accent: tuple[int, int, int] | None = None,  # noqa: ARG001
) -> None:
    theme = painter.theme
    pygame.draw.rect(painter.surface, theme.surface, header_rect)
    if focused:
        rail_height = painter.scaled_pixels(EDGE_STROKE_WIDTH)
        pygame.draw.rect(
            painter.surface,
            theme.accent,
            (header_rect.left, header_rect.bottom - rail_height, header_rect.width, rail_height),
        )
    else:
        pygame.draw.line(
            painter.surface,
            theme.border,
            (header_rect.left, header_rect.bottom),
            (header_rect.right, header_rect.bottom),
            HAIRLINE_WIDTH,
        )


def draw_ghost_button(
    painter: Painter,
    rect: pygame.Rect,
    label: str,
    *,
    color: tuple[int, int, int] | None = None,
    hovered: bool = False,
    disabled: bool = False,
    icon_name: str | None = None,
    border: tuple[int, int, int] | None = None,
    fill: tuple[int, int, int] | None = None,
) -> None:
    theme = painter.theme
    default_color = theme.icon if icon_name is not None else theme.text
    content_color = (
        (theme.icon_muted if icon_name is not None else theme.muted)
        if disabled
        else (color if color is not None else default_color)
    )
    if hovered and not disabled and color is None:
        content_color = theme.icon_active if icon_name is not None else theme.text
    bg = fill if fill is not None else (theme.box if hovered and not disabled else None)
    radius = painter.scaled_pixels(ROW_CORNER_RADIUS)
    if bg is not None:
        pygame.draw.rect(painter.surface, bg, rect, border_radius=radius)
    if border is not None:
        pygame.draw.rect(painter.surface, border, rect, width=HAIRLINE_WIDTH, border_radius=radius)
    if icon_name is None:
        painter.centered(label, rect, content_color, small=True)
        return
    icon_size = painter.scaled_pixels(ICON_BUTTON_PX)
    if not label:
        painter.icon(icon_name, rect.center, icon_size, content_color)
        return
    icon_gap = painter.scaled_pixels(4)
    label_width = painter.text_width(label, small=True)
    total_width = icon_size + icon_gap + label_width
    inner_pad = painter.scaled_pixels(5)
    if total_width <= max(0, rect.width - 2 * inner_pad):
        start_x = rect.centerx - total_width // 2
        painter.icon(icon_name, (start_x + icon_size // 2, rect.centery), icon_size, content_color)
        image = painter.glyphs(painter.small_font, label, content_color)
        painter.surface.blit(
            image, (start_x + icon_size + icon_gap, rect.centery - image.get_height() // 2)
        )
    else:
        painter.icon(icon_name, rect.center, icon_size, content_color)


def draw_theme_button(
    painter: Painter,
    rect: pygame.Rect,
    label: str,
    *,
    solid: bool = False,
    hovered: bool = False,
    active: bool = False,
    disabled: bool = False,
    icon_name: str | None = None,
) -> None:
    """Render a consistent themed solid or outline button with uniform colors and typography."""
    theme = painter.theme
    radius = painter.scaled_pixels(BORDER_RADIUS)
    if disabled:
        fill = theme.surface
        border = theme.border
        content_color = theme.muted
    elif solid:
        fill = theme.accent
        border = theme.accent
        content_color = theme.contrast_ink(theme.accent)
    else:
        fill = theme.selected_row if active else (theme.box if hovered else theme.surface)
        border = theme.accent if (active or hovered) else theme.border_strong
        content_color = theme.accent if active else theme.text

    painter.box(rect, border=border, fill=fill, radius=radius, stroke=HAIRLINE_WIDTH)

    if icon_name is None:
        if label:
            painter.centered(label, rect, content_color, small=True)
        return

    icon_size = painter.scaled_pixels(ICON_BUTTON_PX)
    if not label:
        painter.icon(icon_name, rect.center, icon_size, content_color)
        return

    icon_gap = painter.scaled_pixels(5)
    inner_pad = painter.scaled_pixels(6)
    label_width = painter.text_width(label, small=True)
    total_width = icon_size + icon_gap + label_width
    available_width = max(0, rect.width - 2 * inner_pad)
    if total_width <= available_width:
        start_x = rect.centerx - total_width // 2
        painter.icon(icon_name, (start_x + icon_size // 2, rect.centery), icon_size, content_color)
        image = painter.glyphs(painter.small_font, label, content_color)
        painter.surface.blit(
            image, (start_x + icon_size + icon_gap, rect.centery - image.get_height() // 2)
        )
    else:
        icon_x = rect.left + inner_pad + icon_size // 2
        painter.icon(icon_name, (icon_x, rect.centery), icon_size, content_color)
        text_left = icon_x + icon_size // 2 + icon_gap
        text_rect = pygame.Rect(
            text_left, rect.top, max(0, rect.right - inner_pad - text_left), rect.height
        )
        painter.clipped(label, text_rect, content_color, small=True, pad=0)


def draw_segmented_option(
    painter: Painter,
    container_rect: pygame.Rect,
    segments: tuple[tuple[str, str, pygame.Rect], ...],
    selected_key: str,
    *,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    """Render a themed segmented option switcher matching Settings segmented controls."""
    theme = painter.theme
    outer_radius = painter.scaled_pixels(BORDER_RADIUS)
    inner_radius = painter.scaled_pixels(ROW_CORNER_RADIUS)
    painter.box(container_rect, border=theme.border, fill=theme.surface, radius=outer_radius)
    for key, label, seg_rect in segments:
        is_selected = key == selected_key
        is_hovered = mouse_pos is not None and seg_rect.collidepoint(mouse_pos)
        inner_rect = seg_rect.inflate(-2, -2)
        if is_selected:
            painter.box(
                inner_rect, border=theme.accent, fill=theme.selected_row, radius=inner_radius
            )
            text_color = theme.accent
        elif is_hovered:
            pygame.draw.rect(painter.surface, theme.box, inner_rect, border_radius=inner_radius)
            text_color = theme.text
        else:
            text_color = theme.muted
        painter.centered(label, seg_rect, text_color, small=True)


def draw_section_divider(painter: Painter, left: int, right: int, y: int) -> None:
    pygame.draw.line(painter.surface, painter.theme.border, (left, y), (right, y), HAIRLINE_WIDTH)
