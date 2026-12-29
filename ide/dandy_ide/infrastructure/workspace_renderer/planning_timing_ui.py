from __future__ import annotations

from typing import TYPE_CHECKING

import pygame

from dandy_ide.domain.planning.timing import WorkTiming, format_duration, format_local_timestamp
from dandy_ide.infrastructure.workspace_renderer.markdown import draw_markdown
from dandy_ide.infrastructure.workspace_renderer.planning_rows import ROW_CORNER_RADIUS

if TYPE_CHECKING:
    from dandy_ide.domain.planning.plan import Plan
    from dandy_ide.domain.planning.specification import Specification
    from dandy_ide.infrastructure.workspace_renderer.markdown_measure import MeasuredMarkdown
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
    chevron = '▾' if expanded else '▸'
    pill_text = format_timing_pill_label(timing)
    header_label = f'{chevron} TIMING · {pill_text}' if pill_text else f'{chevron} TIMING'
    if header_hovered:
        pygame.draw.rect(
            painter.surface,
            theme.surface,
            header_rect.inflate(painter.scaled_pixels(6), painter.scaled_pixels(2)),
            border_radius=painter.scaled_pixels(ROW_CORNER_RADIUS),
        )
    painter.clipped(
        header_label,
        header_rect,
        accent if header_hovered else theme.muted,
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
    box_rect: pygame.Rect | None,
    *,
    summary_text: str,
    measured_md: MeasuredMarkdown | None,
    expanded: bool,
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
    complete_color = theme.status('complete')
    header_hovered = in_viewport and mouse_pos is not None and header_rect.collidepoint(mouse_pos)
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
            accent=complete_color,
            clip_rect=clip_rect,
            icon_px=11,
        )
        label_right = copy_rect.left - painter.scaled_pixels(4)

    label_rect = pygame.Rect(
        header_rect.left,
        header_rect.top,
        max(10, label_right - header_rect.left),
        header_rect.height,
    )
    if header_hovered:
        pygame.draw.rect(
            painter.surface,
            theme.surface,
            label_rect.inflate(painter.scaled_pixels(6), painter.scaled_pixels(2)),
            border_radius=painter.scaled_pixels(ROW_CORNER_RADIUS),
        )
    chevron = '▾' if expanded else '▸'
    painter.clipped(
        f'{chevron} COMPLETION SUMMARY',
        label_rect,
        accent if header_hovered else complete_color,
        small=True,
        pad=0,
        font=painter.hint_font,
    )
    if not expanded or box_rect is None:
        return

    painter.box(
        box_rect,
        border=complete_color,
        fill=theme.surface,
        radius=painter.scaled_pixels(ROW_CORNER_RADIUS),
    )
    inset_x = painter.scaled_pixels(8)
    inset_y = painter.scaled_pixels(6)
    inner_rect = pygame.Rect(
        box_rect.left + inset_x,
        box_rect.top + inset_y,
        max(20, box_rect.width - 2 * inset_x),
        max(12, box_rect.height - 2 * inset_y),
    )
    if measured_md is not None:
        draw_markdown(
            painter,
            measured_md,
            inner_rect.left,
            inner_rect.top,
            inner_rect.width,
            clip_rect,
            base_color=theme.text,
            inline_code_bg=theme.box,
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
        painter.clipped(summary_text, inner_rect, theme.text, small=True, pad=0)
