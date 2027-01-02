import pygame

from dandy_ide.infrastructure.workspace_renderer.widgets import Painter

FILE_ICON_GLYPHS: dict[str, tuple[str, str]] = {
    'dir': ('▸', 'muted'),
    'dir_open': ('▾', 'muted'),
    'python': ('py', 'code_definition'),
    'javascript': ('js', 'code_definition'),
    'typescript': ('ts', 'panel_explore'),
    'json': ('{}', 'code_string'),
    'markdown': ('md', 'panel_plan'),
    'config': ('cf', 'code_comment'),
    'shell': ('sh', 'panel_task'),
    'html': ('<>', 'panel_build'),
    'css': ('#', 'panel_explore'),
    'sql': ('db', 'code_number'),
    'clike': ('c', 'code_keyword'),
    'rust': ('rs', 'panel_build'),
    'go': ('go', 'code_number'),
    'image': ('im', 'code_keyword'),
    'git': ('gt', 'panel_build'),
    'text': ('tx', 'muted'),
    'file': ('··', 'muted'),
}


def draw_spinner_icon(
    painter: Painter,
    center: tuple[int, int],
    size: int,
    angle_degrees: float,
    color: tuple[int, int, int],
    active: bool = False,
) -> None:
    icon_name = 'ui/spinner_active' if active else 'ui/spinner'
    painter.icon(icon_name, center, max(12, size), color, angle=angle_degrees)


def draw_gear_icon(
    painter: Painter, center: tuple[int, int], size: int, color: tuple[int, int, int]
) -> None:
    painter.icon('ui/gear', center, max(12, size), color)


def draw_keyboard_icon(painter: Painter, rect: pygame.Rect, color: tuple[int, int, int]) -> None:
    size = max(12, min(rect.width, rect.height) - painter.scaled_pixels(8))
    painter.icon('ui/keyboard', rect.center, size, color)


def draw_git_branch_icon(
    painter: Painter, center: tuple[int, int], size: int, color: tuple[int, int, int]
) -> None:
    painter.icon('ui/git_branch', center, max(12, size), color)


def draw_refresh_icon(
    painter: Painter, center: tuple[int, int], size: int, color: tuple[int, int, int]
) -> None:
    painter.icon('ui/refresh', center, max(12, size), color)


def draw_file_icon(painter: Painter, icon_key: str, badge_rect: pygame.Rect) -> None:
    icon_name = f'files/{icon_key}'
    fallback_glyph, fallback_role = FILE_ICON_GLYPHS.get(icon_key, ('··', 'icon'))
    color_role = painter.icons.default_role(icon_name, fallback=fallback_role)
    icon_color = painter.theme.color(color_role)
    icon_size = max(
        12,
        min(
            badge_rect.width - painter.scaled_pixels(4),
            badge_rect.height - painter.scaled_pixels(6),
            painter.scaled_pixels(14),
        ),
    )
    if not painter.icon(icon_name, badge_rect.center, icon_size, icon_color):
        painter.centered(fallback_glyph, badge_rect, icon_color, small=True)


def draw_panel_icon(
    painter: Painter, panel_id: str, center: tuple[int, int], size: int, color: tuple[int, int, int]
) -> bool:
    return painter.icon(f'panels/{panel_id}', center, max(11, size), color)
