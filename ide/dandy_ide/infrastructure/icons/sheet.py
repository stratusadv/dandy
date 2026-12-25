import argparse
import math
import os
from collections import defaultdict
from pathlib import Path

import pygame

from dandy_ide.domain.theme import build_theme
from dandy_ide.infrastructure.fonts import load_font
from dandy_ide.infrastructure.icons.loader import (
    IconDescriptor,
    SvgIconLibrary,
    default_icon_library,
)

DEFAULT_SHEET_OUTPUT = Path('screenshots') / 'icons_sheet.png'

_COLUMNS = 5
_OUTER_PADDING = 24
_HEADER_HEIGHT = 54
_SECTION_HEADER_HEIGHT = 32
_TILE_WIDTH = 244
_TILE_HEIGHT = 136
_TILE_GAP = 14
_ZOOM_BOX_SIZE = 76
_ZOOM_ICON_SIZE = 60
_MEDIUM_ICON_SIZE = 24
_SMALL_ICON_SIZE = 16


def _filter_descriptors(
    descriptors: tuple[IconDescriptor, ...], only: list[str] | None
) -> list[IconDescriptor]:
    if not only:
        return list(descriptors)
    patterns = [pattern.strip().lower() for pattern in only if pattern.strip()]
    if not patterns:
        return list(descriptors)
    matched: list[IconDescriptor] = []
    for descriptor in descriptors:
        lower_name = descriptor.name.lower()
        if any(
            lower_name == pattern or lower_name.startswith(f'{pattern}/') or pattern in lower_name
            for pattern in patterns
        ):
            matched.append(descriptor)
    return matched


def _draw_alignment_grid(
    surface: pygame.Surface,
    rect: pygame.Rect,
    grid_color: tuple[int, int, int],
    axis_color: tuple[int, int, int],
) -> None:
    step = 8
    for offset_x in range(rect.left + step, rect.right, step):
        pygame.draw.line(
            surface, grid_color, (offset_x, rect.top + 1), (offset_x, rect.bottom - 1), 1
        )
    for offset_y in range(rect.top + step, rect.bottom, step):
        pygame.draw.line(
            surface, grid_color, (rect.left + 1, offset_y), (rect.right - 1, offset_y), 1
        )
    pygame.draw.line(
        surface, axis_color, (rect.centerx, rect.top + 1), (rect.centerx, rect.bottom - 1), 1
    )
    pygame.draw.line(
        surface, axis_color, (rect.left + 1, rect.centery), (rect.right - 1, rect.centery), 1
    )


def _draw_tile(
    surface: pygame.Surface,
    tile_rect: pygame.Rect,
    descriptor: IconDescriptor,
    library: SvgIconLibrary,
    title_font: pygame.font.Font,
    small_font: pygame.font.Font,
) -> None:
    dark_theme = build_theme('dark')
    light_theme = build_theme('light')

    pygame.draw.rect(surface, dark_theme.surface, tile_rect, border_radius=8)
    border_color = dark_theme.accent if descriptor.source == 'override' else dark_theme.border
    pygame.draw.rect(surface, border_color, tile_rect, width=1, border_radius=8)

    short_name = descriptor.name.split('/', 1)[1] if '/' in descriptor.name else descriptor.name
    label_surface = title_font.render(short_name, True, dark_theme.text)
    surface.blit(label_surface, (tile_rect.left + 10, tile_rect.top + 8))

    role_text = descriptor.default_role
    if descriptor.source == 'override':
        role_text = f'OVR · {role_text}'
    role_color = dark_theme.accent if descriptor.source == 'override' else dark_theme.muted
    role_surface = small_font.render(role_text, True, role_color)
    max_role_x = tile_rect.right - 10 - role_surface.get_width()
    if max_role_x > tile_rect.left + 14 + label_surface.get_width():
        surface.blit(role_surface, (max_role_x, tile_rect.top + 10))

    zoom_rect = pygame.Rect(tile_rect.left + 10, tile_rect.top + 34, _ZOOM_BOX_SIZE, _ZOOM_BOX_SIZE)
    pygame.draw.rect(surface, dark_theme.background, zoom_rect, border_radius=6)
    _draw_alignment_grid(
        surface, zoom_rect, grid_color=dark_theme.surface, axis_color=dark_theme.border
    )
    pygame.draw.rect(surface, dark_theme.border, zoom_rect, width=1, border_radius=6)

    dark_role_color = dark_theme.color(descriptor.default_role)
    light_role_color = light_theme.color(descriptor.default_role)

    zoomed = library.surface(descriptor.name, _ZOOM_ICON_SIZE, dark_role_color, theme=dark_theme)
    if zoomed is not None:
        surface.blit(zoomed, zoomed.get_rect(center=zoom_rect.center))

    swatch_left = zoom_rect.right + 10
    swatch_width = tile_rect.right - 10 - swatch_left
    swatch_height = 35

    dark_swatch = pygame.Rect(swatch_left, zoom_rect.top, swatch_width, swatch_height)
    pygame.draw.rect(surface, dark_theme.box, dark_swatch, border_radius=6)
    pygame.draw.rect(surface, dark_theme.border, dark_swatch, width=1, border_radius=6)
    dark_tag = small_font.render('D', True, dark_theme.muted)
    surface.blit(dark_tag, (dark_swatch.left + 8, dark_swatch.centery - dark_tag.get_height() // 2))

    dark_med = library.surface(
        descriptor.name, _MEDIUM_ICON_SIZE, dark_role_color, theme=dark_theme
    )
    dark_small = library.surface(
        descriptor.name, _SMALL_ICON_SIZE, dark_role_color, theme=dark_theme
    )
    if dark_med is not None:
        surface.blit(
            dark_med, dark_med.get_rect(center=(dark_swatch.left + 44, dark_swatch.centery))
        )
    if dark_small is not None:
        surface.blit(
            dark_small, dark_small.get_rect(center=(dark_swatch.left + 84, dark_swatch.centery))
        )

    light_swatch = pygame.Rect(
        swatch_left, zoom_rect.bottom - swatch_height, swatch_width, swatch_height
    )
    pygame.draw.rect(surface, light_theme.surface, light_swatch, border_radius=6)
    pygame.draw.rect(surface, light_theme.border, light_swatch, width=1, border_radius=6)
    light_tag = small_font.render('L', True, light_theme.muted)
    surface.blit(
        light_tag, (light_swatch.left + 8, light_swatch.centery - light_tag.get_height() // 2)
    )

    light_med = library.surface(
        descriptor.name, _MEDIUM_ICON_SIZE, light_role_color, theme=light_theme
    )
    light_small = library.surface(
        descriptor.name, _SMALL_ICON_SIZE, light_role_color, theme=light_theme
    )
    if light_med is not None:
        surface.blit(
            light_med, light_med.get_rect(center=(light_swatch.left + 44, light_swatch.centery))
        )
    if light_small is not None:
        surface.blit(
            light_small, light_small.get_rect(center=(light_swatch.left + 84, light_swatch.centery))
        )

    path_note = small_font.render(descriptor.name, True, dark_theme.muted)
    surface.blit(path_note, (tile_rect.left + 10, zoom_rect.bottom + 7))


def render_icon_sheet(
    output_path: str | Path = DEFAULT_SHEET_OUTPUT,
    *,
    library: SvgIconLibrary | None = None,
    only: list[str] | None = None,
    columns: int = _COLUMNS,
) -> tuple[Path, int]:
    pygame.font.init()
    icon_library = library if library is not None else default_icon_library()
    matched = _filter_descriptors(icon_library.descriptors(), only)
    grouped: dict[str, list[IconDescriptor]] = defaultdict(list)
    for descriptor in matched:
        grouped[descriptor.category].append(descriptor)

    preferred_order = ('ui', 'panels', 'files')
    ordered_categories = [category for category in preferred_order if category in grouped] + sorted(
        category for category in grouped if category not in preferred_order
    )

    active_columns = max(1, min(columns, max(1, len(matched))))
    sheet_width = (
        _OUTER_PADDING * 2 + active_columns * _TILE_WIDTH + max(0, active_columns - 1) * _TILE_GAP
    )
    sheet_width = max(sheet_width, 640)

    total_height = _OUTER_PADDING * 2 + _HEADER_HEIGHT
    if not ordered_categories:
        total_height += 64
    else:
        for category in ordered_categories:
            rows = math.ceil(len(grouped[category]) / active_columns)
            total_height += (
                _SECTION_HEADER_HEIGHT + rows * _TILE_HEIGHT + max(0, rows - 1) * _TILE_GAP + 16
            )

    dark_theme = build_theme('dark')
    surface = pygame.Surface((sheet_width, total_height))
    surface.fill(dark_theme.background)

    header_font = load_font(18)
    section_font = load_font(15)
    title_font = load_font(13)
    small_font = load_font(11)

    overrides_count = sum(1 for item in matched if item.source == 'override')
    title = header_font.render(
        f'Dandy IDE SVG Icon Sheet  ({len(matched)} icons, {overrides_count} overrides)',
        True,
        dark_theme.text,
    )
    subtitle = small_font.render(
        'Left: 60px on 8px alignment grid  ·  Right: 24px & 16px native swatches on Dark (D) & Light (L) themes',
        True,
        dark_theme.muted,
    )
    surface.blit(title, (_OUTER_PADDING, _OUTER_PADDING))
    surface.blit(subtitle, (_OUTER_PADDING, _OUTER_PADDING + 26))
    pygame.draw.line(
        surface,
        dark_theme.border,
        (_OUTER_PADDING, _OUTER_PADDING + _HEADER_HEIGHT - 6),
        (sheet_width - _OUTER_PADDING, _OUTER_PADDING + _HEADER_HEIGHT - 6),
        1,
    )

    cursor_y = _OUTER_PADDING + _HEADER_HEIGHT
    if not ordered_categories:
        empty_label = section_font.render(
            'No icons matched the requested filter.', True, dark_theme.muted
        )
        surface.blit(empty_label, (_OUTER_PADDING, cursor_y + 12))
    else:
        for category in ordered_categories:
            items = grouped[category]
            section_label = section_font.render(
                f'{category.upper()}  ({len(items)})', True, dark_theme.accent
            )
            surface.blit(section_label, (_OUTER_PADDING, cursor_y + 6))
            cursor_y += _SECTION_HEADER_HEIGHT
            for index, descriptor in enumerate(items):
                row_index = index // active_columns
                column_index = index % active_columns
                tile_x = _OUTER_PADDING + column_index * (_TILE_WIDTH + _TILE_GAP)
                tile_y = cursor_y + row_index * (_TILE_HEIGHT + _TILE_GAP)
                tile_rect = pygame.Rect(tile_x, tile_y, _TILE_WIDTH, _TILE_HEIGHT)
                _draw_tile(surface, tile_rect, descriptor, icon_library, title_font, small_font)
            rows = math.ceil(len(items) / active_columns)
            cursor_y += rows * _TILE_HEIGHT + max(0, rows - 1) * _TILE_GAP + 16

    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    pygame.image.save(surface, str(destination))
    return destination, len(matched)


def main(argv: list[str] | None = None) -> int:
    os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
    os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')
    parser = argparse.ArgumentParser(description='Render the Dandy IDE SVG icon contact sheet.')
    parser.add_argument(
        '--output', type=Path, default=DEFAULT_SHEET_OUTPUT, help='Destination PNG file path.'
    )
    parser.add_argument(
        '--only',
        nargs='*',
        default=None,
        help='Optional icon names or category prefixes to include (e.g. ui files/python).',
    )
    parser.add_argument('--columns', type=int, default=_COLUMNS, help='Number of tiles per row.')
    parsed_args = parser.parse_args(argv)
    written_path, count = render_icon_sheet(
        parsed_args.output, only=parsed_args.only, columns=parsed_args.columns
    )
    print(f'Rendered {count} icons -> {written_path}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
