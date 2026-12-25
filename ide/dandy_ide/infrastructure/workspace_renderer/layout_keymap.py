import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    KeymapWidgets,
    clamp_to_window,
    overlay_button,
)
from dandy_ide.infrastructure.workspace_renderer.metrics import Metrics


def widgets(size: tuple[int, int], ide: IdeService, metrics: Metrics) -> KeymapWidgets:
    width, height = size
    commands = ide.keymap.commands()
    max_h = height - 2 * metrics.padding
    desired_h = (
        metrics.overlay_panel_header
        + len(commands) * (metrics.keymap_row_height + metrics.keymap_gap)
        + metrics.overlay_panel_footer
    )
    rect = pygame.Rect(
        0, 0, min(metrics.keymap_width, width - 2 * metrics.padding), min(desired_h, max_h)
    )
    rect.center = (width // 2, height // 2)
    rect = clamp_to_window(rect, size, metrics.padding)

    rows: list[tuple[str, pygame.Rect]] = []
    y = rect.top + metrics.overlay_panel_header
    limit = rect.bottom - metrics.overlay_panel_footer
    for command in commands:
        if y + metrics.keymap_row_height > limit:
            break
        rows.append(
            (
                command,
                pygame.Rect(
                    rect.left + metrics.padding,
                    y,
                    rect.width - 2 * metrics.padding,
                    metrics.keymap_row_height,
                ),
            )
        )
        y += metrics.keymap_row_height + metrics.keymap_gap

    return {'rect': rect, 'rows': rows, 'reset': overlay_button(rect, metrics)}
