from __future__ import annotations

from typing import TYPE_CHECKING

import pygame

from dandy_ide.domain.planning.timing import WorkTiming, format_duration, format_local_timestamp
from dandy_ide.infrastructure.workspace_renderer.markdown.markdown import draw_markdown
from dandy_ide.infrastructure.workspace_renderer.planning.rows import ROW_CORNER_RADIUS

if TYPE_CHECKING:
    from dandy_ide.domain.planning.plan import Plan
    from dandy_ide.domain.planning.specification import Specification
    from dandy_ide.infrastructure.workspace_renderer.markdown.measure import MeasuredMarkdown
    from dandy_ide.infrastructure.workspace_renderer.metrics import Metrics
    from dandy_ide.infrastructure.workspace_renderer.widgets import Painter

_MAX_BREAKDOWN_LABEL_CHARS = 48


def format_timing_pill_label(timing: WorkTiming) -> str:
    """Compact duration string for header/row pills, or empty when no run timing exists."""
    active_seconds = timing.effective_active_seconds()
    if active_seconds > 0.0:
        return format_duration(active_seconds)
    wall_seconds = timing.wall_seconds()
    if wall_seconds is not None and wall_seconds > 0.0:
        return format_duration(wall_seconds)
    return ''


def _truncate_label(text: str, limit: int = _MAX_BREAKDOWN_LABEL_CHARS) -> str:
    single_line = ' '.join(text.split())
    if len(single_line) <= limit:
        return single_line
    return single_line[: limit - 1].rstrip() + '…'


def _base_timing_rows(timing: WorkTiming) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    if timing.created_at is not None:
        rows.append(('Created', format_local_timestamp(timing.created_at)))
    if timing.started_at is not None:
        rows.append(('Started', format_local_timestamp(timing.started_at)))
    if timing.completed_at is not None:
        rows.append(('Completed', format_local_timestamp(timing.completed_at)))
    active_seconds = timing.effective_active_seconds()
    if active_seconds > 0.0 or timing.started_at is not None:
        rows.append(('Active time', format_duration(active_seconds)))
    wall_seconds = timing.wall_seconds()
    if wall_seconds is not None:
        rows.append(('Wall time', format_duration(wall_seconds)))
    return rows


def build_spec_timing_rows(spec: Specification) -> list[tuple[str, str]]:
    rows = _base_timing_rows(spec.timing)
    for plan in spec.active_plans:
        pill = format_timing_pill_label(plan.timing)
        if pill:
            rows.append((f'Plan · {_truncate_label(plan.name, 36)}', pill))
    return rows


def build_plan_timing_rows(plan: Plan) -> list[tuple[str, str]]:
    rows = _base_timing_rows(plan.timing)
    for index, task in enumerate(plan.active_tasks, start=1):
        pill = format_timing_pill_label(task.timing)
        if pill:
            rows.append((f'Task {index} · {_truncate_label(task.instructions, 32)}', pill))
    return rows


def measure_timing_box_height(metrics: Metrics, row_count: int) -> int:
    row_height = metrics.scaled_pixels(18)
    pad_y = metrics.scaled_pixels(6)
    effective_rows = max(1, row_count)
    return 2 * pad_y + effective_rows * row_height


def draw_timing_section(
    painter: Painter,
    header_rect: pygame.Rect,
    box_rect: pygame.Rect | None,
    *,
    timing: WorkTiming,
    rows: list[tuple[str, str]],
    expanded: bool,
    mouse_pos: tuple[int, int] | None,
    accent: tuple[int, int, int],
    in_viewport: bool,
) -> None:
    theme = painter.theme
    header_hovered = in_viewport and mouse_pos is not None and header_rect.collidepoint(mouse_pos)
    pill_text = format_timing_pill_label(timing)
    header_label = f'TIMING · {pill_text}' if pill_text else 'TIMING'
    label_color = accent if header_hovered else theme.muted
    if header_hovered:
        pygame.draw.rect(
            painter.surface,
            theme.surface,
            header_rect.inflate(painter.scaled_pixels(6), painter.scaled_pixels(2)),
            border_radius=painter.scaled_pixels(ROW_CORNER_RADIUS),
        )
    chevron_size = painter.scaled_pixels(11)
    chevron_icon = 'ui/chevron_down' if expanded else 'ui/chevron_right'
    chevron_center = (header_rect.left + chevron_size // 2, header_rect.centery)
    painter.icon(chevron_icon, chevron_center, chevron_size, label_color)
    text_left = header_rect.left + chevron_size + painter.scaled_pixels(4)
    painter.clipped(
        header_label,
        pygame.Rect(
            text_left, header_rect.top, max(10, header_rect.right - text_left), header_rect.height
        ),
        label_color,
        small=True,
        pad=0,
        font=painter.hint_font,
    )
    if not expanded or box_rect is None:
        return

    painter.box(
        box_rect,
        border=theme.border,
        fill=theme.surface,
        radius=painter.scaled_pixels(ROW_CORNER_RADIUS),
    )
    pad_x = painter.scaled_pixels(8)
    pad_y = painter.scaled_pixels(6)
    row_height = painter.scaled_pixels(18)
    row_y = box_rect.top + pad_y
    if not rows:
        painter.clipped(
            'No timing recorded yet',
            pygame.Rect(
                box_rect.left + pad_x, row_y, max(20, box_rect.width - 2 * pad_x), row_height
            ),
            theme.muted,
            small=True,
            pad=0,
            font=painter.hint_font,
        )
        return
    for key_label, value_label in rows:
        value_width = painter._measure_text(painter.hint_font, value_label) + painter.scaled_pixels(
            4
        )
        value_x = max(
            box_rect.left + pad_x + painter.scaled_pixels(60), box_rect.right - pad_x - value_width
        )
        key_width = max(20, value_x - (box_rect.left + pad_x) - painter.scaled_pixels(8))
        painter.clipped(
            key_label,
            pygame.Rect(box_rect.left + pad_x, row_y, key_width, row_height),
            theme.muted,
            small=True,
            pad=0,
            font=painter.hint_font,
        )
        painter.clipped(
            value_label,
            pygame.Rect(value_x, row_y, max(10, box_rect.right - pad_x - value_x), row_height),
            theme.text,
            small=True,
            pad=0,
            font=painter.hint_font,
        )
        row_y += row_height


def draw_completion_summary_section(
    painter: Painter,
    header_rect: pygame.Rect,
    box_rect: pygame.Rect,
    *,
    summary_text: str,
    measured_md: MeasuredMarkdown | None,
    target_width: int,
    archived: bool,
    mouse_pos: tuple[int, int] | None,
    accent: tuple[int, int, int],
    clip_rect: pygame.Rect,
    in_viewport: bool,
    link_buttons: list[tuple[object, pygame.Rect]],
    diagram_toggle_buttons: list[tuple[str, pygame.Rect]],
    diagram_expand_buttons: list[tuple[str, str, pygame.Rect]],
    selection_item_id: str | None = None,
    selection_span: tuple[int, int] | None = None,
    selection_collector: list[object] | None = None,
) -> None:
    theme = painter.theme
    label_right = header_rect.right
    copy_size = max(14, min(header_rect.height, painter.scaled_pixels(18)))
    copy_rect = pygame.Rect(
        label_right - copy_size, header_rect.centery - copy_size // 2, copy_size, copy_size
    )
    if copy_rect.left > header_rect.left + painter.scaled_pixels(80):
        painter.copy_button(
            copy_rect,
            summary_text,
            'Copied completion summary',
            scope='spec',
            mouse_pos=mouse_pos,
            accent=accent,
            clip_rect=clip_rect,
            icon_px=11,
        )
        label_right = copy_rect.left - painter.scaled_pixels(4)

    painter.clipped(
        'COMPLETION SUMMARY',
        pygame.Rect(
            header_rect.left,
            header_rect.top,
            max(10, label_right - header_rect.left),
            header_rect.height,
        ),
        theme.muted,
        small=True,
        pad=0,
        font=painter.hint_font,
    )

    if box_rect.bottom < clip_rect.top or box_rect.top > clip_rect.bottom:
        return
    base_color = theme.muted if archived else theme.text
    if measured_md is not None:
        draw_markdown(
            painter,
            measured_md,
            box_rect.left,
            box_rect.top,
            target_width,
            clip_rect,
            base_color=base_color,
            link_buttons=link_buttons,  # type: ignore[arg-type]
            diagram_toggle_buttons=diagram_toggle_buttons,
            diagram_expand_buttons=diagram_expand_buttons,
            mouse_pos=mouse_pos if in_viewport else None,
            copy_scope='spec',
            selection_item_id=selection_item_id,
            selection_span=selection_span,
            selection_collector=selection_collector,  # type: ignore[arg-type]
        )
    else:
        painter.clipped(summary_text, box_rect, base_color, small=True, pad=0)
