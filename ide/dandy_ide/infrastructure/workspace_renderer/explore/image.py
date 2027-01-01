import os
from pathlib import Path

import pygame

from dandy_ide.domain.explorer import (
    IMAGE_BACKDROP_DARK,
    IMAGE_BACKDROP_LIGHT,
    Explorer,
    ImagePreview,
)
from dandy_ide.infrastructure.workspace_renderer.explore.diff import draw_change_header_controls
from dandy_ide.infrastructure.workspace_renderer.geometry import PanelWidgets
from dandy_ide.infrastructure.workspace_renderer.planning.rows import draw_detail_header
from dandy_ide.infrastructure.workspace_renderer.widgets import Painter

COMFORTABLE_VECTOR_LOGICAL_PIXELS = 280.0


def compute_image_fit_scale(
    preview: ImagePreview, canvas_rect: pygame.Rect, ui_scale: float = 1.0
) -> float:
    comfortable_pixels = COMFORTABLE_VECTOR_LOGICAL_PIXELS * max(0.5, ui_scale)
    return preview.effective_scale(
        canvas_rect.width, canvas_rect.height, comfortable_vector_pixels=comfortable_pixels
    )


def _relative_display_path(file_path: str, root_path: str | None) -> str:
    if not root_path:
        return file_path
    normalized_root = root_path.rstrip('/\\')
    prefix = (normalized_root + os.sep) if normalized_root else os.sep
    if file_path.startswith(prefix):
        return file_path[len(prefix) :]
    return Path(file_path).name or file_path


def _fit_header_path(painter: Painter, relative_name: str, available_width: int) -> str:
    if (
        available_width > 0
        and painter._measure_text(painter.small_font, relative_name) <= available_width
    ):
        return relative_name
    return Path(relative_name).name or relative_name


def draw_image_header_controls(
    painter: Painter,
    widgets: PanelWidgets,
    explorer: Explorer,
    accent: tuple[int, int, int],
    *,
    right_bound: int,
    display_scale: float | None = None,
    mouse_pos: tuple[int, int] | None = None,
) -> int:
    preview = explorer.image_preview
    if preview is None:
        return right_bound
    theme = painter.theme
    radius = painter.scaled_pixels(4)

    zoom_in_rect: pygame.Rect | None = widgets.get('image_zoom_in')
    if zoom_in_rect is not None:
        hot = mouse_pos is not None and zoom_in_rect.collidepoint(mouse_pos)
        painter.box(
            zoom_in_rect,
            border=accent if hot else theme.border,
            fill=theme.box if hot else theme.surface,
            radius=radius,
        )
        painter.centered('+', zoom_in_rect, accent if hot else theme.text, small=True)
        right_bound = min(right_bound, zoom_in_rect.left - painter.scaled_pixels(6))

    zoom_reset_rect: pygame.Rect | None = widgets.get('image_zoom_reset')
    if zoom_reset_rect is not None:
        hot = mouse_pos is not None and zoom_reset_rect.collidepoint(mouse_pos)
        painter.box(
            zoom_reset_rect,
            border=accent if hot else theme.border,
            fill=theme.box if hot else theme.surface,
            radius=radius,
        )
        painter.centered(
            preview.zoom_label(display_scale),
            zoom_reset_rect,
            accent if hot else theme.text,
            small=True,
        )
        right_bound = min(right_bound, zoom_reset_rect.left - painter.scaled_pixels(6))

    zoom_out_rect: pygame.Rect | None = widgets.get('image_zoom_out')
    if zoom_out_rect is not None:
        hot = mouse_pos is not None and zoom_out_rect.collidepoint(mouse_pos)
        painter.box(
            zoom_out_rect,
            border=accent if hot else theme.border,
            fill=theme.box if hot else theme.surface,
            radius=radius,
        )
        painter.centered('-', zoom_out_rect, accent if hot else theme.text, small=True)
        right_bound = min(right_bound, zoom_out_rect.left - painter.scaled_pixels(8))

    backdrop_rect: pygame.Rect | None = widgets.get('image_backdrop')
    if backdrop_rect is not None:
        hot = mouse_pos is not None and backdrop_rect.collidepoint(mouse_pos)
        painter.box(
            backdrop_rect,
            border=accent if hot else theme.border,
            fill=theme.box if hot else theme.surface,
            radius=radius,
        )
        painter.centered(
            preview.backdrop_label, backdrop_rect, accent if hot else theme.text, small=True
        )
        right_bound = min(right_bound, backdrop_rect.left - painter.scaled_pixels(8))

    source_toggle_rect: pygame.Rect | None = widgets.get('image_source_toggle')
    if source_toggle_rect is not None:
        hot = mouse_pos is not None and source_toggle_rect.collidepoint(mouse_pos)
        toggle_label = 'Preview' if preview.show_source else 'Source'
        painter.button(
            source_toggle_rect, toggle_label, accent if hot else theme.text, primary=False
        )
        right_bound = min(right_bound, source_toggle_rect.left - painter.scaled_pixels(8))

    return right_bound


def _draw_backdrop(
    painter: Painter, image_rect: pygame.Rect, visible_rect: pygame.Rect, backdrop: str
) -> None:
    if visible_rect.width <= 0 or visible_rect.height <= 0:
        return
    theme = painter.theme
    if backdrop == IMAGE_BACKDROP_DARK:
        pygame.draw.rect(painter.surface, theme.color('image_mat_dark'), visible_rect)
        return
    if backdrop == IMAGE_BACKDROP_LIGHT:
        pygame.draw.rect(painter.surface, theme.color('image_mat_light'), visible_rect)
        return

    cell_size = max(6, painter.scaled_pixels(10))
    tile = painter.images.checker_tile(
        cell_size,
        theme.color('image_checker_a'),
        theme.color('image_checker_b'),
        target_surface=painter.surface,
    )
    tile_span = tile.get_width()
    start_x = image_rect.left + ((visible_rect.left - image_rect.left) // tile_span) * tile_span
    start_y = image_rect.top + ((visible_rect.top - image_rect.top) // tile_span) * tile_span
    previous_clip = painter.surface.get_clip()
    painter.surface.set_clip(visible_rect)
    try:
        y_cursor = start_y
        while y_cursor < visible_rect.bottom:
            x_cursor = start_x
            while x_cursor < visible_rect.right:
                painter.surface.blit(tile, (x_cursor, y_cursor))
                x_cursor += tile_span
            y_cursor += tile_span
    finally:
        painter.surface.set_clip(previous_clip)


def _draw_pan_indicators(
    painter: Painter,
    viewer_body: pygame.Rect,
    image_rect: pygame.Rect,
    preview: ImagePreview,
    accent: tuple[int, int, int],  # noqa: ARG001
    focused: bool,
    *,
    settled_viewer_width: int | None = None,
) -> None:
    theme = painter.theme
    bar_color = theme.accent if focused else theme.border_strong
    bar_thickness = painter.scaled_pixels(4)
    effective_viewer_width = (
        max(viewer_body.width, settled_viewer_width)
        if settled_viewer_width is not None
        else viewer_body.width
    )

    if image_rect.height > viewer_body.height and viewer_body.height > 24:
        max_pan_y = max(1.0, (image_rect.height - viewer_body.height) / 2.0)
        ratio_y = min(1.0, viewer_body.height / float(max(1, image_rect.height)))
        track_height = max(1, viewer_body.height - painter.scaled_pixels(16))
        thumb_height = max(painter.scaled_pixels(22), int(track_height * ratio_y))
        progress_y = (max_pan_y - preview.pan_y) / (2.0 * max_pan_y)
        progress_y = max(0.0, min(1.0, progress_y))
        thumb_y = (
            viewer_body.top
            + painter.scaled_pixels(8)
            + int((track_height - thumb_height) * progress_y)
        )
        pygame.draw.rect(
            painter.surface,
            bar_color,
            (
                viewer_body.right - bar_thickness - painter.scaled_pixels(4),
                thumb_y,
                bar_thickness,
                thumb_height,
            ),
            border_radius=2,
        )

    if image_rect.width > effective_viewer_width and viewer_body.width > 24:
        max_pan_x = max(1.0, (image_rect.width - effective_viewer_width) / 2.0)
        ratio_x = min(1.0, effective_viewer_width / float(max(1, image_rect.width)))
        track_width = max(1, viewer_body.width - painter.scaled_pixels(20))
        thumb_width = max(painter.scaled_pixels(24), int(track_width * ratio_x))
        progress_x = (max_pan_x - preview.pan_x) / (2.0 * max_pan_x)
        progress_x = max(0.0, min(1.0, progress_x))
        thumb_x = (
            viewer_body.left
            + painter.scaled_pixels(8)
            + int((track_width - thumb_width) * progress_x)
        )
        pygame.draw.rect(
            painter.surface,
            bar_color,
            (
                thumb_x,
                viewer_body.bottom - bar_thickness - painter.scaled_pixels(4),
                thumb_width,
                bar_thickness,
            ),
            border_radius=2,
        )


def draw_image_viewer(
    painter: Painter,
    widgets: PanelWidgets,
    explorer: Explorer,
    accent: tuple[int, int, int],
    mouse_pos: tuple[int, int] | None = None,
    *,
    interactive_resize: bool = False,
) -> None:
    preview = explorer.image_preview
    if preview is None:
        return
    theme = painter.theme
    viewer_header: pygame.Rect = widgets['viewer_header']
    viewer_body: pygame.Rect = widgets['viewer_body']
    canvas_rect: pygame.Rect = widgets.get('image_canvas') or viewer_body
    # measured: lock fit-to-canvas sizing to the settled target panel width during focus slides so
    # raster and SVG previews hit ImageSurfaceCache instead of re-scaling/re-rasterizing every frame.
    fit_canvas_rect: pygame.Rect = widgets.get('target_image_canvas') or canvas_rect
    settled_viewer_width = max(
        viewer_body.width, int(widgets.get('target_viewer_width', viewer_body.width))
    )

    draw_detail_header(painter, viewer_header, focused=(explorer.focus_area == 'viewer'))

    display_scale = compute_image_fit_scale(preview, fit_canvas_rect, painter.scale)
    target_width, target_height = preview.target_dimensions(
        fit_canvas_rect.width,
        fit_canvas_rect.height,
        comfortable_vector_pixels=COMFORTABLE_VECTOR_LOGICAL_PIXELS * max(0.5, painter.scale),
    )

    header_right_bound = (
        draw_change_header_controls(painter, widgets, explorer, accent, mouse_pos=mouse_pos)
        if explorer.is_changes_mode
        else viewer_header.right - painter.scaled_pixels(10)
    )
    header_right_bound = draw_image_header_controls(
        painter,
        widgets,
        explorer,
        accent,
        right_bound=header_right_bound,
        display_scale=display_scale,
        mouse_pos=mouse_pos,
    )

    relative_name = _relative_display_path(
        preview.path, explorer.root.path if explorer.root is not None else None
    )

    meta_text = preview.summary_meta(display_scale=display_scale)
    meta_surface = painter.glyphs(painter.small_font, meta_text, theme.muted)
    title_width = (
        header_right_bound
        - viewer_header.left
        - meta_surface.get_width()
        - painter.scaled_pixels(12)
    )
    show_meta = title_width >= painter.scaled_pixels(100)
    title_rect = pygame.Rect(
        viewer_header.left,
        viewer_header.top,
        max(10, title_width if show_meta else header_right_bound - viewer_header.left),
        viewer_header.height,
    )
    display_path = _fit_header_path(
        painter, relative_name, title_rect.width - painter.scaled_pixels(20)
    )
    painter.clipped(display_path, title_rect, theme.text, small=True, pad=10)
    if show_meta:
        painter.surface.blit(
            meta_surface,
            (
                header_right_bound - meta_surface.get_width(),
                viewer_header.centery - meta_surface.get_height() // 2,
            ),
        )

    pygame.draw.rect(painter.surface, theme.color('console_surface'), viewer_body)

    if target_width <= 0 or target_height <= 0:
        painter.centered(
            f'Unable to Display {Path(preview.path).name}', viewer_body, theme.muted, small=False
        )
        return

    image_surface = painter.images.surface_for(
        preview,
        target_width,
        target_height,
        theme,
        target_surface=painter.surface,
        fast_scale=interactive_resize,
    )
    if image_surface is None:
        painter.centered(
            f'Unable to Display {Path(preview.path).name}', viewer_body, theme.muted, small=False
        )
        return

    drawn_width, drawn_height = image_surface.get_size()
    preview.clamp_pan(drawn_width, drawn_height, settled_viewer_width, viewer_body.height)

    image_rect = pygame.Rect(0, 0, drawn_width, drawn_height)
    image_rect.center = (
        canvas_rect.centerx + round(preview.pan_x),
        canvas_rect.centery + round(preview.pan_y),
    )

    previous_clip = painter.surface.get_clip()
    painter.surface.set_clip(viewer_body)
    try:
        visible_image_rect = image_rect.clip(viewer_body)
        if visible_image_rect.width > 0 and visible_image_rect.height > 0:
            surface_needs_backdrop = (
                bool(image_surface.get_flags() & pygame.SRCALPHA)
                or image_surface.get_colorkey() is not None
            )
            if surface_needs_backdrop:
                _draw_backdrop(painter, image_rect, visible_image_rect, preview.backdrop)
            source_area = visible_image_rect.move(-image_rect.left, -image_rect.top)
            painter.surface.blit(image_surface, visible_image_rect.topleft, area=source_area)
        frame_rect = image_rect.inflate(2, 2)
        pygame.draw.rect(painter.surface, theme.border_strong, frame_rect, width=1)
    finally:
        painter.surface.set_clip(previous_clip)

    _draw_pan_indicators(
        painter,
        viewer_body,
        image_rect,
        preview,
        accent,
        focused=(explorer.focus_area == 'viewer'),
        settled_viewer_width=settled_viewer_width,
    )
