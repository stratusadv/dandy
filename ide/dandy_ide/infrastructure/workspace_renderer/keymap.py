import pygame

from dandy_ide.application.keymap_service import KeymapService
from dandy_ide.infrastructure.workspace_renderer.geometry import KeymapWidgets
from dandy_ide.infrastructure.workspace_renderer.widgets import Painter


def draw(painter: Painter, widgets: KeymapWidgets, keymap: KeymapService) -> None:
    theme = painter.theme
    painter.dim_backdrop(alpha=110)

    rect = widgets['rect']
    painter.box(rect, border=theme.border_strong, fill=theme.overlay)
    painter.text(
        'Keybindings',
        (rect.left + painter.scaled_pixels(12), rect.top + painter.scaled_pixels(10)),
        theme.text,
    )

    for command, row_rect in widgets['rows']:
        capturing = keymap.capturing == command
        border = theme.accent if capturing else theme.border
        painter.list_row(row_rect, border, selected=capturing)

        chord_text = (
            'Press key... (Esc cancels)'
            if capturing
            else (keymap.chord_display(command) or 'Unbound')
        )
        chord_color = theme.accent if capturing else theme.muted
        chord_surf = painter.glyphs(painter.small_font, chord_text, chord_color)
        title_r = pygame.Rect(
            row_rect.left,
            row_rect.top,
            max(10, row_rect.width - chord_surf.get_width() - painter.scaled_pixels(18)),
            row_rect.height,
        )
        painter.clipped(keymap.title(command), title_r, theme.text, small=True, pad=8)
        painter.surface.blit(
            chord_surf,
            (
                row_rect.right - chord_surf.get_width() - painter.scaled_pixels(10),
                row_rect.centery - chord_surf.get_height() // 2,
            ),
        )

    painter.button(widgets['reset'], 'Reset defaults', theme.muted)
