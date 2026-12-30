from collections import Counter
import os
from pathlib import Path

import pygame

from dandy_ide.domain.explorer import Explorer
from dandy_ide.domain.workspace import PanelViewState
from dandy_ide.infrastructure.workspace_renderer.code_view import (
    code_line_height,
    draw_code_viewport,
)
from dandy_ide.infrastructure.workspace_renderer.constants import ICON_MICRO_PX, ICON_ROW_PX
from dandy_ide.infrastructure.workspace_renderer.explore_diff import (
    draw_change_header_controls,
    draw_changes_list,
    draw_commit_panel,
    draw_diff_viewer,
    draw_history_list,
    git_status_color_role,
)
from dandy_ide.infrastructure.workspace_renderer.explore_image import (
    draw_image_header_controls,
    draw_image_viewer,
)
from dandy_ide.infrastructure.workspace_renderer.explore_markdown import draw_markdown_reader
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    PanelWidgets,
    TextViewportMetrics,
    hovered_vertical_row_index,
)
from dandy_ide.infrastructure.workspace_renderer.planning_rows import draw_detail_header
from dandy_ide.infrastructure.workspace_renderer.widgets import Painter


def draw(
    painter: Painter,
    panel_rect: pygame.Rect,
    widgets: PanelWidgets,
    explorer: Explorer,
    active_field: str | None = None,
    buffer: str = '',
    cursor: int | None = None,
    mouse_pos: tuple[int, int] | None = None,
    dragging_splitter: bool = False,
    agent_running: bool = False,
    pulse_clock: float = 0.0,
) -> None:
    view_state: PanelViewState = widgets['view_state']
    theme = painter.theme
    accent = theme.panel('explore')

    if view_state == PanelViewState.COMPACT:
        _draw_compact(painter, panel_rect, widgets, explorer, accent, mouse_pos=mouse_pos)
        return

    tree_pane: pygame.Rect = widgets['tree_pane']
    viewer_pane: pygame.Rect = widgets['viewer_pane']
    splitter: pygame.Rect = widgets['splitter']
    splitter_hot = dragging_splitter or (mouse_pos is not None and splitter.collidepoint(mouse_pos))

    pygame.draw.rect(painter.surface, theme.surface, tree_pane)
    pygame.draw.rect(painter.surface, theme.background, viewer_pane)
    pygame.draw.line(
        painter.surface,
        accent if splitter_hot else theme.border,
        (tree_pane.right, tree_pane.top),
        (tree_pane.right, tree_pane.bottom),
        2 if splitter_hot else 1,
    )

    if explorer.is_history_mode:
        draw_history_list(painter, widgets, explorer, accent, mouse_pos=mouse_pos)
    elif explorer.is_changes_mode:
        draw_changes_list(painter, widgets, explorer, accent, mouse_pos=mouse_pos)
        draw_commit_panel(
            painter,
            widgets,
            explorer,
            accent,
            active_field=active_field,
            buffer=buffer,
            cursor=cursor,
            mouse_pos=mouse_pos,
        )
    else:
        _draw_file_action_bar(
            painter,
            widgets,
            explorer,
            accent,
            active_field=active_field,
            buffer=buffer,
            cursor=cursor,
        )
        _draw_file_tree(painter, widgets, explorer, accent, mouse_pos=mouse_pos)
        _draw_delete_banner(painter, widgets, explorer, mouse_pos=mouse_pos)

    if explorer.is_showing_diff:
        draw_diff_viewer(painter, widgets, explorer, accent, mouse_pos=mouse_pos)
        return

    if explorer.is_previewing_image:
        draw_image_viewer(painter, widgets, explorer, accent, mouse_pos=mouse_pos)
        return

    _draw_source_viewer(
        painter,
        widgets,
        explorer,
        accent,
        active_field=active_field,
        buffer=buffer,
        cursor=cursor,
        mouse_pos=mouse_pos,
        agent_running=agent_running,
        pulse_clock=pulse_clock,
    )


def _root_prefix(root_path: str | None) -> str | None:
    if not root_path:
        return None
    normalized = root_path.rstrip('/\\')
    if not normalized:
        return os.sep
    return normalized + os.sep


def _relative_posix_path(file_path: str, root_prefix: str | None) -> str | None:
    if root_prefix is None:
        return None
    if file_path.startswith(root_prefix):
        relative = file_path[len(root_prefix) :]
        return relative.replace('\\', '/') if '\\' in relative else relative
    return None


def _draw_file_action_bar(
    painter: Painter,
    widgets: PanelWidgets,
    explorer: Explorer,
    accent: tuple[int, int, int],
    *,
    active_field: str | None = None,
    buffer: str = '',
    cursor: int | None = None,
) -> None:
    bar: pygame.Rect | None = widgets.get('file_action_bar')
    input_rect: pygame.Rect | None = widgets.get('file_action_input')
    if bar is None or input_rect is None:
        return
    theme = painter.theme
    painter.box(bar, border=accent, fill=theme.overlay)
    pad = painter.scaled_pixels(6)
    root_prefix = _root_prefix(explorer.root.path if explorer.root is not None else None)
    if explorer.file_action_mode == 'rename':
        src_name = (
            Path(explorer.file_action_source_path).name if explorer.file_action_source_path else ''
        )
        heading = f'Rename {src_name}' if src_name else 'Rename'
        placeholder = 'New name...'
        is_active = active_field == 'explore_rename'
    else:
        target_dir = explorer.file_action_target_dir or ''
        rel_dir = _relative_posix_path(target_dir, root_prefix) if target_dir else None
        heading = f'New in {rel_dir}/' if rel_dir else 'New in project root'
        placeholder = 'file.py or folder/'
        is_active = active_field == 'explore_new_file'
    label_rect = pygame.Rect(
        bar.left + pad,
        bar.top + painter.scaled_pixels(4),
        max(20, bar.width - 2 * pad),
        painter.scaled_pixels(16),
    )
    painter.clipped(heading, label_rect, accent, small=True, pad=0, font=painter.hint_font)
    painter.field(
        input_rect,
        buffer if is_active else '',
        active=is_active,
        placeholder=placeholder,
        cursor=cursor if is_active else None,
    )


def _draw_delete_banner(
    painter: Painter,
    widgets: PanelWidgets,
    explorer: Explorer,
    *,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    banner: pygame.Rect | None = widgets.get('delete_banner')
    target_path = explorer.pending_delete_path
    if banner is None or not target_path:
        return
    theme = painter.theme
    danger = theme.color('status_errored')
    painter.box(banner, border=danger, fill=theme.overlay)
    name = Path(target_path).name or target_path
    if explorer.pending_delete_is_dir:
        count = explorer.pending_delete_child_count
        if count >= 500:
            label = f'Delete {name}/ (500+ items)?'
        elif count > 0:
            suffix = 'item' if count == 1 else 'items'
            label = f'Delete {name}/ ({count} {suffix})?'
        else:
            label = f'Delete {name}/?'
    else:
        label = f'Delete {name}?'
    painter.clipped(
        label,
        pygame.Rect(
            banner.left + painter.scaled_pixels(6),
            banner.top + painter.scaled_pixels(4),
            max(20, banner.width - painter.scaled_pixels(12)),
            painter.scaled_pixels(18),
        ),
        danger,
        small=True,
        pad=0,
    )
    cancel_rect: pygame.Rect | None = widgets.get('delete_cancel')
    confirm_rect: pygame.Rect | None = widgets.get('delete_confirm')
    if cancel_rect is not None:
        cancel_hot = mouse_pos is not None and cancel_rect.collidepoint(mouse_pos)
        painter.button(
            cancel_rect, 'Cancel', theme.text if cancel_hot else theme.muted, hovered=cancel_hot
        )
    if confirm_rect is not None:
        confirm_hot = mouse_pos is not None and confirm_rect.collidepoint(mouse_pos)
        painter.button(confirm_rect, 'Delete', danger, primary=True, hovered=confirm_hot)


def _draw_file_tree(
    painter: Painter,
    widgets: PanelWidgets,
    explorer: Explorer,
    accent: tuple[int, int, int],  # noqa: ARG001
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    theme = painter.theme
    root_prefix = _root_prefix(explorer.root.path if explorer.root is not None else None)
    status_by_path = explorer.git_changes.status_by_path
    directory_status_by_path = explorer.git_changes.directory_status_by_path
    visible = explorer.visible_rows()
    scroll_offset = int(widgets.get('list_scroll', explorer.tree_scroll))
    indent_step = painter.scaled_pixels(14)
    row_gap = painter.scaled_pixels(1)
    arrow_width = painter.scaled_pixels(ICON_MICRO_PX)
    arrow_size = painter.scaled_pixels(ICON_MICRO_PX)
    folder_icon_size = painter.scaled_pixels(ICON_ROW_PX)
    default_folder_color = theme.color(painter.icons.default_role('files/dir', fallback='icon'))
    default_chevron_color = theme.color(
        painter.icons.default_role('ui/chevron_right', fallback='icon_muted')
    )

    row_actions = widgets.get('tree_row_actions', {})
    action_icon_px = painter.scaled_pixels(11)
    drawn_rows = list(zip(visible[scroll_offset:], widgets['tree_rows'], strict=False))
    hovered_tree_idx = hovered_vertical_row_index(
        mouse_pos, [r for _p, _d, r in widgets['tree_rows']]
    )
    for local_index, ((node, depth), (_path, _is_dir, row_rect)) in enumerate(drawn_rows):
        is_selected = node.path in (explorer.selected_path, explorer.selected_file)
        is_pending_delete = node.path == explorer.pending_delete_path
        is_hovered = local_index == hovered_tree_idx
        if is_pending_delete:
            pygame.draw.rect(
                painter.surface, theme.box, row_rect, border_radius=painter.scaled_pixels(4)
            )
            pygame.draw.rect(
                painter.surface,
                theme.color('status_errored'),
                row_rect,
                width=1,
                border_radius=painter.scaled_pixels(4),
            )
        elif is_selected:
            pygame.draw.rect(
                painter.surface,
                theme.selected_row,
                row_rect,
                border_radius=painter.scaled_pixels(4),
            )
        elif is_hovered:
            pygame.draw.rect(
                painter.surface, theme.box, row_rect, border_radius=painter.scaled_pixels(4)
            )

        base_x = row_rect.left + painter.scaled_pixels(6)
        next_depth = (
            visible[scroll_offset + local_index + 1][1]
            if scroll_offset + local_index + 1 < len(visible)
            else 0
        )
        for ancestor_depth in range(depth):
            guide_x = base_x + ancestor_depth * indent_step + arrow_width // 2
            continues_below = next_depth > ancestor_depth
            line_bottom = row_rect.bottom + row_gap if continues_below else row_rect.bottom - 1
            pygame.draw.line(
                painter.surface, theme.border, (guide_x, row_rect.top), (guide_x, line_bottom), 1
            )

        git_status: str | None = None
        is_ignored = False
        if root_prefix is not None:
            relative_key = _relative_posix_path(node.path, root_prefix)
            if relative_key is not None:
                if node.is_dir:
                    git_status = directory_status_by_path.get(relative_key)
                else:
                    git_status = status_by_path.get(relative_key)
                is_ignored = explorer.git_changes.is_ignored(relative_key)

        git_color = (
            theme.color(git_status_color_role(git_status)) if git_status is not None else None
        )
        ignored_color = theme.color('git_ignored')

        indent = depth * indent_step
        if node.is_dir:
            is_open = (node.path in explorer.expanded) or (next_depth > depth)
            arrow_rect = pygame.Rect(base_x + indent, row_rect.top, arrow_width, row_rect.height)
            arrow_color = (
                ignored_color if (is_ignored and git_color is None) else default_chevron_color
            )
            chevron_name = 'ui/chevron_down' if is_open else 'ui/chevron_right'
            if not painter.icon(chevron_name, arrow_rect.center, arrow_size, arrow_color):
                painter.centered('▾' if is_open else '▸', arrow_rect, arrow_color, small=True)
            icon_center = (
                arrow_rect.right + painter.scaled_pixels(2) + folder_icon_size // 2,
                row_rect.centery,
            )
            icon_name = 'files/dir_open' if is_open else 'files/dir'
            if git_color is not None:
                folder_icon_color = git_color
            elif is_ignored:
                folder_icon_color = ignored_color
            else:
                folder_icon_color = default_folder_color
            if painter.icon(icon_name, icon_center, folder_icon_size, folder_icon_color):
                name_left = (
                    arrow_rect.right
                    + painter.scaled_pixels(2)
                    + folder_icon_size
                    + painter.scaled_pixels(5)
                )
            else:
                name_left = arrow_rect.right + painter.scaled_pixels(4)
        else:
            name_left = base_x + indent + arrow_width + painter.scaled_pixels(2)

        actions = row_actions.get(node.path) if is_hovered else None
        name_right = (
            actions[0].left - painter.scaled_pixels(4)
            if actions is not None
            else row_rect.right - painter.scaled_pixels(4)
        )
        name_rect = pygame.Rect(
            name_left, row_rect.top, max(0, name_right - name_left), row_rect.height
        )
        if is_pending_delete:
            name_color = theme.color('status_errored')
        elif git_color is not None:
            name_color = git_color
        elif is_ignored:
            name_color = theme.muted if (is_selected or is_hovered) else ignored_color
        else:
            name_color = theme.text
        painter.clipped(node.name, name_rect, name_color, small=True, pad=0)
        if actions is not None:
            rename_rect, delete_rect = actions
            rn_hot = mouse_pos is not None and rename_rect.collidepoint(mouse_pos)
            dl_hot = mouse_pos is not None and delete_rect.collidepoint(mouse_pos)
            if rn_hot:
                pygame.draw.rect(
                    painter.surface,
                    theme.selected_row,
                    rename_rect,
                    border_radius=painter.scaled_pixels(3),
                )
            painter.icon(
                'ui/edit',
                rename_rect.center,
                action_icon_px,
                theme.accent if rn_hot else theme.icon_muted,
            )
            if dl_hot:
                pygame.draw.rect(
                    painter.surface,
                    theme.selected_row,
                    delete_rect,
                    border_radius=painter.scaled_pixels(3),
                )
            painter.icon(
                'ui/close',
                delete_rect.center,
                action_icon_px,
                theme.color('status_errored') if dl_hot else theme.icon_muted,
            )

    list_area: pygame.Rect | None = widgets.get('tree_list')
    list_total = int(widgets.get('list_total', 0))
    list_capacity = int(widgets.get('list_capacity', 0))
    if list_area is not None and list_capacity > 0 and list_total > list_capacity:
        tree_pane: pygame.Rect | None = widgets.get('tree_pane')
        hot = mouse_pos is not None and tree_pane is not None and tree_pane.collidepoint(mouse_pos)
        painter._draw_vertical_scrollbar(
            list_area,
            list_total,
            list_capacity,
            scroll_offset,
            thumb_color=theme.accent if hot else None,
            scroll_target='explore_tree',
        )


def _draw_source_viewer(
    painter: Painter,
    widgets: PanelWidgets,
    explorer: Explorer,
    accent: tuple[int, int, int],
    *,
    active_field: str | None = None,
    buffer: str = '',
    cursor: int | None = None,
    mouse_pos: tuple[int, int] | None = None,
    agent_running: bool = False,
    pulse_clock: float = 0.0,  # noqa: ARG001
) -> None:
    theme = painter.theme
    vh: pygame.Rect = widgets['viewer_header']
    draw_detail_header(
        painter, vh, focused=(explorer.focus_area == 'viewer' or explorer.is_editing)
    )

    header_right_bound = (
        draw_change_header_controls(painter, widgets, explorer, accent, mouse_pos=mouse_pos)
        if explorer.is_changes_mode
        else vh.right - painter.scaled_pixels(10)
    )
    if explorer.image_preview is not None:
        header_right_bound = draw_image_header_controls(
            painter, widgets, explorer, accent, right_bound=header_right_bound, mouse_pos=mouse_pos
        )

    edit_done: pygame.Rect | None = widgets.get('edit_done')
    edit_save: pygame.Rect | None = widgets.get('edit_save')
    edit_toggle: pygame.Rect | None = widgets.get('edit_toggle')
    if explorer.is_editing and edit_done is not None and edit_save is not None:
        done_hot = mouse_pos is not None and edit_done.collidepoint(mouse_pos)
        save_hot = mouse_pos is not None and edit_save.collidepoint(mouse_pos)
        painter.button(edit_done, 'Done', theme.text if done_hot else theme.muted, hovered=done_hot)
        painter.button(
            edit_save,
            'Save',
            theme.accent if explorer.is_dirty else theme.muted,
            primary=explorer.is_dirty,
            disabled=not explorer.is_dirty and not explorer.external_conflict,
            hovered=save_hot and (explorer.is_dirty or explorer.external_conflict),
        )
        header_right_bound = min(header_right_bound, edit_save.left - painter.scaled_pixels(6))
    else:
        if edit_toggle is not None:
            edit_hot = mouse_pos is not None and edit_toggle.collidepoint(mouse_pos)
            if edit_hot:
                pygame.draw.rect(
                    painter.surface, theme.box, edit_toggle, border_radius=painter.scaled_pixels(4)
                )
                pygame.draw.rect(
                    painter.surface,
                    theme.border,
                    edit_toggle,
                    width=1,
                    border_radius=painter.scaled_pixels(4),
                )
            painter.icon(
                'ui/edit',
                edit_toggle.center,
                painter.scaled_pixels(12),
                accent if edit_hot else theme.icon_muted,
            )
            header_right_bound = min(
                header_right_bound, edit_toggle.left - painter.scaled_pixels(6)
            )
        if edit_save is not None and explorer.is_dirty:
            save_hot = mouse_pos is not None and edit_save.collidepoint(mouse_pos)
            painter.button(edit_save, 'Save', theme.accent, primary=True, hovered=save_hot)
            header_right_bound = min(header_right_bound, edit_save.left - painter.scaled_pixels(6))

    md_outline_toggle: pygame.Rect | None = widgets.get('md_outline_toggle')
    if md_outline_toggle is not None and explorer.is_reading_markdown:
        outline_on = explorer.markdown_reader.outline_open
        outline_hot = mouse_pos is not None and md_outline_toggle.collidepoint(mouse_pos)
        painter.box(
            md_outline_toggle,
            border=accent if (outline_on or outline_hot) else theme.border,
            fill=theme.selected_row
            if outline_on
            else (theme.box if outline_hot else theme.surface),
            radius=painter.scaled_pixels(4),
        )
        painter.centered(
            'Outline',
            md_outline_toggle,
            accent if (outline_on or outline_hot) else theme.muted,
            small=True,
        )
        header_right_bound = min(
            header_right_bound, md_outline_toggle.left - painter.scaled_pixels(6)
        )

    md_mode_read: pygame.Rect | None = widgets.get('md_mode_read')
    md_mode_source: pygame.Rect | None = widgets.get('md_mode_source')
    if md_mode_read is not None and md_mode_source is not None and explorer.is_markdown_file:
        seg_rect = md_mode_read.union(md_mode_source)
        radius = painter.scaled_pixels(4)
        is_read = explorer.is_reading_markdown
        read_hot = mouse_pos is not None and md_mode_read.collidepoint(mouse_pos)
        source_hot = mouse_pos is not None and md_mode_source.collidepoint(mouse_pos)
        painter.box(seg_rect, border=theme.border, fill=theme.surface, radius=radius)
        active_rect = md_mode_read if is_read else md_mode_source
        pygame.draw.rect(
            painter.surface,
            theme.selected_row,
            active_rect.inflate(-2, -2),
            border_radius=max(1, radius - 1),
        )
        painter.centered(
            'Read',
            md_mode_read,
            accent if is_read else (theme.text if read_hot else theme.muted),
            small=True,
        )
        painter.centered(
            'Source',
            md_mode_source,
            accent if not is_read else (theme.text if source_hot else theme.muted),
            small=True,
        )
        header_right_bound = min(header_right_bound, seg_rect.left - painter.scaled_pixels(6))

    line_h = code_line_height(painter)
    viewer_body: pygame.Rect = widgets['viewer_body']
    gutter: pygame.Rect = widgets['gutter']
    code_area: pygame.Rect = widgets['code_area']
    total_lines = len(explorer.lines)
    scroll = explorer.scroll_offset
    first_line = int(scroll)
    visible_lines = viewer_body.height // max(line_h, 1) + 2

    space_w = painter.space_width(painter.code_font)
    code_left_pad = painter.scaled_pixels(8)
    code_right_pad = painter.scaled_pixels(22)
    code_origin_x = code_area.left + code_left_pad
    code_viewport_width = max(1, code_area.width - code_left_pad - code_right_pad)
    visible_columns = max(1, code_viewport_width // space_w)
    needs_horizontal_bar = (
        explorer.selected_file is not None
        and explorer.unavailable_file is None
        and explorer.max_line_length > visible_columns
    )
    max_horizontal_scroll = (
        float(max(0, explorer.max_line_length - visible_columns + 4))
        if needs_horizontal_bar
        else 0.0
    )
    effective_horizontal_scroll = min(
        max(0.0, explorer.horizontal_scroll_offset), max_horizontal_scroll
    )
    scroll_x_pixels = round(effective_horizontal_scroll * space_w)

    if explorer.selected_file:
        root_prefix = _root_prefix(explorer.root.path if explorer.root is not None else None)
        rel_name = (
            _relative_posix_path(explorer.selected_file, root_prefix)
            or Path(explorer.selected_file).name
            or explorer.selected_file
        )
        if explorer.unavailable_file is None and explorer.content:
            copy_size = max(14, min(vh.height - 4, painter.scaled_pixels(20)))
            copy_rect = pygame.Rect(
                header_right_bound - copy_size, vh.centery - copy_size // 2, copy_size, copy_size
            )
            if copy_rect.left > vh.left + painter.scaled_pixels(40):
                has_sel = explorer.has_viewer_selection
                copy_payload = explorer.selected_viewer_text()
                copy_notice = 'Copied selection' if has_sel else 'Copied file to clipboard'
                painter.copy_button(
                    copy_rect,
                    copy_payload,
                    copy_notice,
                    scope='explore',
                    mouse_pos=mouse_pos,
                    accent=accent,
                )
                header_right_bound = copy_rect.left - painter.scaled_pixels(6)
        if explorer.is_editing:
            cur = explorer.editor_cursor
            dirty_seg = ' · Unsaved' if explorer.is_dirty else ''
            agent_seg = ' · Agent active' if agent_running else ''
            meta = f'Editing · Ln {cur.line + 1}, Col {cur.column + 1}{dirty_seg}{agent_seg}'
        elif explorer.is_reading_markdown:
            dirty_seg = ' · Unsaved' if explorer.is_dirty else ''
            reloaded_segment = ' · Reloaded' if explorer.reloaded_notice_remaining > 0.0 else ''
            meta = f'markdown · {total_lines} lines{dirty_seg}{reloaded_segment}'
        elif total_lines > 0:
            pct = round(min(1.0, (scroll + 1.0) / max(1.0, float(total_lines))) * 100)
            column_segment = (
                f' · Col {int(effective_horizontal_scroll) + 1}'
                if effective_horizontal_scroll >= 1.0
                else ''
            )
            reloaded_segment = ' · Reloaded' if explorer.reloaded_notice_remaining > 0.0 else ''
            browse_in_view = first_line <= explorer.browse_line < first_line + visible_lines
            display_line = explorer.browse_line if browse_in_view else first_line
            meta = (
                f'{explorer.language} · Ln {display_line + 1}/{total_lines}'
                f'{column_segment} · {pct}%{reloaded_segment}'
            )
        else:
            meta = f'{explorer.language} · 0 lines'
        meta_color = (
            theme.warning
            if (explorer.is_dirty or explorer.external_conflict)
            else (accent if explorer.is_editing else theme.muted)
        )
        meta_surf = painter.glyphs(painter.small_font, meta, meta_color)
        dirty_dot_reserve = painter.scaled_pixels(12) if explorer.is_dirty else 0
        title_width = (
            header_right_bound - vh.left - meta_surf.get_width() - painter.scaled_pixels(12)
        )
        show_meta = title_width >= painter.scaled_pixels(80)
        title_rect = pygame.Rect(
            vh.left + dirty_dot_reserve,
            vh.top,
            max(
                10, (title_width if show_meta else header_right_bound - vh.left) - dirty_dot_reserve
            ),
            vh.height,
        )
        sel_span = explorer.selected_line_range
        if sel_span is not None:
            lo_line, hi_line = sel_span[0] + 1, sel_span[1] + 1
            path_ref = (
                f'{rel_name}:{lo_line}' if lo_line == hi_line else f'{rel_name}:{lo_line}-{hi_line}'
            )
        elif explorer.is_editing:
            path_ref = f'{rel_name}:{explorer.editor_cursor.line + 1}'
        else:
            path_ref = rel_name
        path_text_w = min(
            title_rect.width - painter.scaled_pixels(10),
            painter.text_width(rel_name, small=True) + painter.scaled_pixels(8),
        )
        path_hit = pygame.Rect(
            title_rect.left + painter.scaled_pixels(6),
            vh.top + painter.scaled_pixels(2),
            max(10, path_text_w),
            max(10, vh.height - painter.scaled_pixels(4)),
        )
        path_hovered = mouse_pos is not None and path_hit.collidepoint(mouse_pos)
        painter.register_copy_target(path_hit, path_ref, f'Copied path {path_ref}', scope='explore')
        if explorer.is_dirty:
            dot_radius = max(3, painter.scaled_pixels(3))
            pygame.draw.circle(
                painter.surface,
                theme.warning,
                (vh.left + painter.scaled_pixels(12), vh.centery),
                dot_radius,
            )
        if path_hovered:
            pygame.draw.rect(
                painter.surface, theme.box, path_hit, border_radius=painter.scaled_pixels(4)
            )
        painter.clipped(
            rel_name,
            title_rect,
            accent if path_hovered else (theme.warning if explorer.is_dirty else theme.text),
            small=True,
            pad=10,
        )
        if show_meta:
            painter.surface.blit(
                meta_surf,
                (
                    header_right_bound - meta_surf.get_width(),
                    vh.centery - meta_surf.get_height() // 2,
                ),
            )
    else:
        painter.clipped('Select a file to read', vh, theme.muted, small=True, pad=10)

    gutter_peek_bar: pygame.Rect | None = widgets.get('gutter_peek_bar')
    if gutter_peek_bar is not None and explorer.peeked_gutter_hunk_line is not None:
        peek_hunk = explorer.gutter_changes.hunk_at_line(explorer.peeked_gutter_hunk_line)
        if peek_hunk is not None:
            pygame.draw.rect(painter.surface, theme.surface, gutter_peek_bar)
            pygame.draw.line(
                painter.surface,
                theme.accent,
                (gutter_peek_bar.left, gutter_peek_bar.bottom),
                (gutter_peek_bar.right, gutter_peek_bar.bottom),
                1,
            )
            peek_header_h = painter.scaled_pixels(26)
            p_rev: pygame.Rect = widgets['gutter_peek_revert']
            p_prev: pygame.Rect = widgets['gutter_peek_prev']
            p_next: pygame.Rect = widgets['gutter_peek_next']
            p_close: pygame.Rect = widgets['gutter_peek_close']
            hunk_title = (
                f'Git {peek_hunk.kind} · Ln {peek_hunk.new_start}'
                if peek_hunk.new_start == peek_hunk.new_end
                else f'Git {peek_hunk.kind} · Ln {peek_hunk.new_start}-{peek_hunk.new_end}'
            )
            painter.clipped(
                hunk_title,
                pygame.Rect(
                    gutter_peek_bar.left + painter.scaled_pixels(10),
                    gutter_peek_bar.top,
                    max(20, p_rev.left - gutter_peek_bar.left - painter.scaled_pixels(16)),
                    peek_header_h,
                ),
                accent,
                small=True,
                pad=0,
            )
            painter.button(
                p_rev,
                'Revert',
                theme.color('status_errored'),
                hovered=mouse_pos is not None and p_rev.collidepoint(mouse_pos),
                disabled=not peek_hunk.raw_patch,
            )
            painter.button(
                p_prev,
                '↑',
                theme.text,
                hovered=mouse_pos is not None and p_prev.collidepoint(mouse_pos),
            )
            painter.button(
                p_next,
                '↓',
                theme.text,
                hovered=mouse_pos is not None and p_next.collidepoint(mouse_pos),
            )
            painter.button(
                p_close,
                '×',
                theme.muted,
                hovered=mouse_pos is not None and p_close.collidepoint(mouse_pos),
            )
            preview_y = gutter_peek_bar.top + peek_header_h + painter.scaled_pixels(2)
            preview_row_h = painter.scaled_pixels(16)
            preview_lines = (
                peek_hunk.old_lines[:4] if peek_hunk.old_lines else ('(newly added lines)',)
            )
            for preview_text in preview_lines:
                row_r = pygame.Rect(
                    gutter_peek_bar.left + painter.scaled_pixels(10),
                    preview_y,
                    max(20, gutter_peek_bar.width - painter.scaled_pixels(20)),
                    preview_row_h,
                )
                if peek_hunk.old_lines:
                    pygame.draw.rect(
                        painter.surface, theme.color('diff_remove_bg'), row_r, border_radius=2
                    )
                    painter.clipped(
                        f'- {preview_text}',
                        row_r,
                        theme.color('git_deleted'),
                        small=True,
                        pad=4,
                        font=painter.code_font,
                    )
                else:
                    painter.clipped(
                        preview_text, row_r, theme.muted, small=True, pad=4, font=painter.hint_font
                    )
                preview_y += preview_row_h

    conflict_bar: pygame.Rect | None = widgets.get('conflict_bar')
    if conflict_bar is not None:
        pygame.draw.rect(painter.surface, theme.surface, conflict_bar)
        pygame.draw.line(
            painter.surface,
            theme.warning,
            (conflict_bar.left, conflict_bar.bottom),
            (conflict_bar.right, conflict_bar.bottom),
            1,
        )
        c_reload: pygame.Rect = widgets['conflict_reload']
        c_keep: pygame.Rect = widgets['conflict_keep']
        msg_rect = pygame.Rect(
            conflict_bar.left + painter.scaled_pixels(10),
            conflict_bar.top,
            max(20, c_reload.left - conflict_bar.left - painter.scaled_pixels(18)),
            conflict_bar.height,
        )
        painter.clipped(
            'File changed on disk while editing', msg_rect, theme.warning, small=True, pad=0
        )
        painter.button(
            c_reload,
            'Reload',
            theme.warning,
            primary=True,
            hovered=mouse_pos is not None and c_reload.collidepoint(mouse_pos),
        )
        painter.button(
            c_keep,
            'Keep Mine',
            theme.text,
            hovered=mouse_pos is not None and c_keep.collidepoint(mouse_pos),
        )

    unsaved_bar: pygame.Rect | None = widgets.get('unsaved_bar')
    if unsaved_bar is not None:
        pygame.draw.rect(painter.surface, theme.surface, unsaved_bar)
        pygame.draw.line(
            painter.surface,
            theme.warning,
            (unsaved_bar.left, unsaved_bar.bottom),
            (unsaved_bar.right, unsaved_bar.bottom),
            1,
        )
        u_save: pygame.Rect = widgets['unsaved_save']
        u_discard: pygame.Rect = widgets['unsaved_discard']
        u_cancel: pygame.Rect = widgets['unsaved_cancel']
        msg_rect = pygame.Rect(
            unsaved_bar.left + painter.scaled_pixels(10),
            unsaved_bar.top,
            max(20, u_save.left - unsaved_bar.left - painter.scaled_pixels(18)),
            unsaved_bar.height,
        )
        unsaved_prompt = (
            'Unsaved changes — save before quitting?'
            if explorer.pending_unsaved_action == ('quit', '')
            else 'Unsaved changes in file'
        )
        painter.clipped(unsaved_prompt, msg_rect, theme.warning, small=True, pad=0)
        painter.button(
            u_save,
            'Save',
            theme.accent,
            primary=True,
            hovered=mouse_pos is not None and u_save.collidepoint(mouse_pos),
        )
        painter.button(
            u_discard,
            'Discard',
            theme.color('status_errored'),
            hovered=mouse_pos is not None and u_discard.collidepoint(mouse_pos),
        )
        painter.button(
            u_cancel,
            'Cancel',
            theme.muted,
            hovered=mouse_pos is not None and u_cancel.collidepoint(mouse_pos),
        )

    find_bar: pygame.Rect | None = widgets.get('find_bar')
    if find_bar is not None:
        pygame.draw.rect(painter.surface, theme.surface, find_bar)
        pygame.draw.line(
            painter.surface,
            theme.border,
            (find_bar.left, find_bar.bottom),
            (find_bar.right, find_bar.bottom),
            1,
        )
        find_input: pygame.Rect = widgets['find_input']
        find_case: pygame.Rect = widgets['find_case']
        find_prev: pygame.Rect = widgets['find_prev']
        find_next: pygame.Rect = widgets['find_next']
        find_close: pygame.Rect = widgets['find_close']
        find_active = active_field == 'explore_find'
        find_val = buffer if find_active else explorer.in_file_search.query
        painter.field(
            find_input,
            find_val,
            active=find_active,
            placeholder='Find in file...',
            cursor=cursor if find_active else None,
        )
        count_label = explorer.in_file_search.status_label
        if count_label:
            count_rect = pygame.Rect(
                find_input.right + painter.scaled_pixels(4),
                find_bar.top,
                max(10, find_case.left - find_input.right - painter.scaled_pixels(8)),
                find_bar.height,
            )
            count_color = theme.color('status_errored') if count_label == '0/0' else theme.muted
            painter.clipped(count_label, count_rect, count_color, small=True, pad=0)
        painter.button(
            find_case,
            'Aa',
            theme.accent if explorer.in_file_search.case_sensitive else theme.muted,
            primary=explorer.in_file_search.case_sensitive,
            hovered=mouse_pos is not None and find_case.collidepoint(mouse_pos),
        )
        painter.button(
            find_prev,
            '‹',
            theme.muted,
            hovered=mouse_pos is not None and find_prev.collidepoint(mouse_pos),
        )
        painter.button(
            find_next,
            '›',
            theme.muted,
            hovered=mouse_pos is not None and find_next.collidepoint(mouse_pos),
        )
        painter.button(
            find_close,
            '×',
            theme.muted,
            hovered=mouse_pos is not None and find_close.collidepoint(mouse_pos),
        )

    goto_bar: pygame.Rect | None = widgets.get('goto_bar')
    if goto_bar is not None:
        pygame.draw.rect(painter.surface, theme.surface, goto_bar)
        pygame.draw.line(
            painter.surface,
            theme.border,
            (goto_bar.left, goto_bar.bottom),
            (goto_bar.right, goto_bar.bottom),
            1,
        )
        goto_input: pygame.Rect = widgets['goto_input']
        goto_submit: pygame.Rect = widgets['goto_submit']
        goto_close: pygame.Rect = widgets['goto_close']
        goto_active = active_field == 'explore_goto_line'
        goto_val = buffer if goto_active else explorer.goto_line.query
        placeholder = f'Go to line (1–{total_lines})...' if total_lines > 0 else 'Go to line...'
        painter.field(
            goto_input,
            goto_val,
            active=goto_active,
            placeholder=placeholder,
            cursor=cursor if goto_active else None,
        )
        painter.button(
            goto_submit,
            'Go',
            theme.accent,
            primary=True,
            hovered=mouse_pos is not None and goto_submit.collidepoint(mouse_pos),
        )
        painter.button(
            goto_close,
            '×',
            theme.muted,
            hovered=mouse_pos is not None and goto_close.collidepoint(mouse_pos),
        )

    if explorer.is_reading_markdown:
        draw_markdown_reader(painter, widgets, explorer, accent, mouse_pos=mouse_pos)
        return

    pygame.draw.rect(painter.surface, theme.surface, gutter)
    pygame.draw.line(
        painter.surface, theme.border, (gutter.right, gutter.top), (gutter.right, gutter.bottom), 1
    )

    if explorer.unavailable_file is not None:
        painter.centered(
            f'Unable to Display {explorer.unavailable_file}', code_area, theme.muted, small=False
        )
        return
    if not explorer.selected_file:
        painter.centered(
            'Use arrow keys or click a file to inspect', code_area, theme.muted, small=True
        )
        return

    frac_offset = int((scroll - first_line) * line_h)
    bottom_reserve = painter.scaled_pixels(12) if needs_horizontal_bar else 0
    top_pad = painter.scaled_pixels(8)
    draw_code_viewport(
        painter,
        viewer_body,
        gutter,
        code_area,
        explorer.lines,
        explorer.language,
        first_line=first_line,
        visible_lines=visible_lines,
        fractional_offset=frac_offset,
        scroll_x_pixels=scroll_x_pixels,
        top_padding=top_pad,
        code_left_pad=code_left_pad,
        code_right_pad=code_right_pad,
        bottom_reserve=bottom_reserve,
        gutter_changes=explorer.gutter_changes,
        include_git_indicator=True,
        blame_lines=explorer.git_changes.blame_lines if explorer.git_changes.show_blame else None,
        selected_line_range=explorer.selected_line_range,
        text_selection=explorer.text_selection,
        search_matches_by_line=explorer.in_file_search.matches_by_line(),
        cursor_pos=explorer.editor_cursor if explorer.is_editing else None,
        cursor_visible=explorer.editor_cursor_visible if explorer.is_editing else False,
        caret_visual=explorer.editor_caret_visual if explorer.is_editing else None,
        active_line=None if explorer.is_editing else explorer.browse_line,
        active_line_focused=explorer.focus_area == 'viewer',
    )
    if total_lines > 0:
        painter.register_text_viewport(
            TextViewportMetrics(
                surface='code',
                body_rect=viewer_body.copy(),
                text_rect=code_area.copy(),
                gutter_rect=gutter.copy(),
                origin_x=code_origin_x,
                origin_y=viewer_body.top + top_pad,
                line_height=line_h,
                char_width=space_w,
                scroll_y=scroll,
                scroll_x_pixels=scroll_x_pixels,
                total_lines=total_lines,
            )
        )

    vertical_track_h = max(0, viewer_body.height - bottom_reserve)
    if total_lines > 0 and vertical_track_h > 20:
        visible_ratio = min(1.0, (vertical_track_h / max(line_h, 1)) / max(total_lines, 1))
        if visible_ratio < 1.0:
            bar_h = max(painter.scaled_pixels(22), int(vertical_track_h * visible_ratio))
            max_scroll = max(1.0, total_lines - 1)
            bar_y = viewer_body.top + int(
                (vertical_track_h - bar_h) * min(1.0, scroll / max_scroll)
            )
            bar_w = painter.scaled_pixels(4)
            v_track = pygame.Rect(
                code_area.right - bar_w - 3, viewer_body.top, bar_w, vertical_track_h
            )
            v_thumb = pygame.Rect(v_track.left, bar_y, bar_w, bar_h)
            v_hot = painter.active_scrollbar == 'explore_viewer_v' or (
                mouse_pos is not None
                and v_track.inflate(painter.scaled_pixels(10), 0).collidepoint(mouse_pos)
            )
            bar_col = (
                theme.accent if (v_hot or explorer.focus_area == 'viewer') else theme.border_strong
            )
            pygame.draw.rect(painter.surface, bar_col, v_thumb, border_radius=2)
            painter.register_scrollbar(
                'explore_viewer_v',
                v_track,
                v_thumb,
                max_scroll=max_scroll,
                current_scroll=scroll,
                orientation='vertical',
            )

    if needs_horizontal_bar and 'h_scrollbar' in widgets:
        track: pygame.Rect = widgets['h_scrollbar']
        if track.width > 20:
            bar_h = painter.scaled_pixels(4)
            bar_y = track.bottom - bar_h - painter.scaled_pixels(3)
            visible_x_ratio = min(1.0, visible_columns / max(1, explorer.max_line_length))
            thumb_w = max(painter.scaled_pixels(24), int(track.width * visible_x_ratio))
            thumb_x = track.left + int(
                (track.width - thumb_w)
                * min(1.0, effective_horizontal_scroll / max(1.0, max_horizontal_scroll))
            )
            bar_hot = painter.active_scrollbar == 'explore_viewer_h' or (
                mouse_pos is not None and track.collidepoint(mouse_pos)
            )
            bar_col = (
                theme.accent
                if (explorer.focus_area == 'viewer' or bar_hot)
                else theme.border_strong
            )
            h_track = pygame.Rect(track.left, bar_y, track.width, bar_h)
            h_thumb = pygame.Rect(thumb_x, bar_y, thumb_w, bar_h)
            pygame.draw.rect(painter.surface, theme.surface, h_track, border_radius=2)
            pygame.draw.rect(painter.surface, bar_col, h_thumb, border_radius=2)
            painter.register_scrollbar(
                'explore_viewer_h',
                h_track,
                h_thumb,
                max_scroll=max_horizontal_scroll,
                current_scroll=effective_horizontal_scroll,
                orientation='horizontal',
                extra=visible_columns,
                hit_rect=track,
            )


def _draw_compact_scrollbar(
    painter: Painter,
    list_area: pygame.Rect,
    total_count: int,
    capacity: int,
    effective_scroll: int,
    accent: tuple[int, int, int],  # noqa: ARG001
    mouse_pos: tuple[int, int] | None,
) -> None:
    if capacity <= 0 or total_count <= capacity or list_area.height <= painter.scaled_pixels(8):
        return
    theme = painter.theme
    track_width = max(2, painter.scaled_pixels(3))
    track_rect = pygame.Rect(
        list_area.right - track_width, list_area.top, track_width, list_area.height
    )
    visible_ratio = min(1.0, capacity / max(1, total_count))
    thumb_height = max(painter.scaled_pixels(18), int(track_rect.height * visible_ratio))
    max_scroll = max(1, total_count - capacity)
    scroll_fraction = min(1.0, effective_scroll / max_scroll)
    thumb_y = track_rect.top + int((track_rect.height - thumb_height) * scroll_fraction)
    thumb_rect = pygame.Rect(track_rect.left, thumb_y, track_rect.width, thumb_height)
    area_hovered = painter.active_scrollbar == 'explore_compact_recent' or (
        mouse_pos is not None and list_area.collidepoint(mouse_pos)
    )
    thumb_color = theme.accent if area_hovered else theme.border_strong
    pygame.draw.rect(painter.surface, theme.box, track_rect, border_radius=1)
    pygame.draw.rect(painter.surface, thumb_color, thumb_rect, border_radius=1)
    painter.register_scrollbar(
        'explore_compact_recent',
        track_rect,
        thumb_rect,
        max_scroll=float(max_scroll),
        current_scroll=float(effective_scroll),
        orientation='vertical',
    )


def _draw_compact(
    painter: Painter,
    panel_rect: pygame.Rect,
    widgets: PanelWidgets,
    explorer: Explorer,
    accent: tuple[int, int, int],
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    theme = painter.theme
    pygame.draw.rect(painter.surface, theme.surface, panel_rect)

    list_area: pygame.Rect = widgets['compact_recent_area']
    recent_rows: list[tuple[str, pygame.Rect]] = widgets.get('compact_recent_rows', [])
    capacity: int = widgets.get('compact_recent_capacity', 0)
    effective_scroll: int = widgets.get('compact_recent_scroll', 0)
    footer_rect: pygame.Rect | None = widgets.get('compact_changes_footer')

    if explorer.is_changes_mode:
        change_items = explorer.git_changes.recent_items()
        if not change_items:
            if list_area.height >= painter.scaled_pixels(18) and list_area.width > 0:
                painter.clipped(
                    'No recent changes',
                    pygame.Rect(
                        list_area.left,
                        list_area.top + painter.scaled_pixels(2),
                        list_area.width,
                        painter.scaled_pixels(20),
                    ),
                    theme.muted,
                    small=True,
                    pad=2,
                )
        else:
            name_counts = Counter(item.name for item in change_items)
            visible_items = change_items[effective_scroll : effective_scroll + capacity]
            hovered_recent_idx = hovered_vertical_row_index(mouse_pos, [r for _k, r in recent_rows])
            for row_idx, (change_item, (_key, row_rect)) in enumerate(
                zip(visible_items, recent_rows, strict=False)
            ):
                parent_name = Path(change_item.path).parent.name
                label = (
                    f'{parent_name}/{change_item.name}'
                    if name_counts[change_item.name] > 1 and parent_name
                    else change_item.name
                )
                is_active = change_item.key == explorer.git_changes.selected_key
                is_hovered = row_idx == hovered_recent_idx
                if is_active:
                    pygame.draw.rect(
                        painter.surface,
                        theme.selected_row,
                        row_rect,
                        border_radius=painter.scaled_pixels(4),
                    )
                elif is_hovered:
                    pygame.draw.rect(
                        painter.surface, theme.box, row_rect, border_radius=painter.scaled_pixels(4)
                    )

                status_color = theme.color(git_status_color_role(change_item.status_code))
                text_left = row_rect.left + painter.scaled_pixels(6)
                text_right = row_rect.right - painter.scaled_pixels(4)
                text_width = max(0, text_right - text_left)

                if (
                    name_counts[change_item.name] > 1
                    and parent_name
                    and text_width >= painter.scaled_pixels(90)
                ):
                    name_surf = painter.glyphs(painter.small_font, change_item.name, status_color)
                    max_name_width = min(
                        name_surf.get_width() + painter.scaled_pixels(4), text_width
                    )
                    name_rect = pygame.Rect(
                        text_left, row_rect.top, max_name_width, row_rect.height
                    )
                    painter.clipped(change_item.name, name_rect, status_color, small=True, pad=0)
                    dir_left = name_rect.right + painter.scaled_pixels(4)
                    dir_width = max(0, text_right - dir_left)
                    if dir_width >= painter.scaled_pixels(20):
                        dir_rect = pygame.Rect(dir_left, row_rect.top, dir_width, row_rect.height)
                        painter.clipped(parent_name, dir_rect, theme.muted, small=True, pad=0)
                else:
                    text_rect = pygame.Rect(text_left, row_rect.top, text_width, row_rect.height)
                    painter.clipped(label, text_rect, status_color, small=True, pad=0)

            _draw_compact_scrollbar(
                painter, list_area, len(change_items), capacity, effective_scroll, accent, mouse_pos
            )
    else:
        recent_files = explorer.recent_files
        if not recent_files:
            if list_area.height >= painter.scaled_pixels(18) and list_area.width > 0:
                painter.clipped(
                    'No recent files',
                    pygame.Rect(
                        list_area.left,
                        list_area.top + painter.scaled_pixels(2),
                        list_area.width,
                        painter.scaled_pixels(20),
                    ),
                    theme.muted,
                    small=True,
                    pad=2,
                )
        else:
            root_prefix = _root_prefix(explorer.root.path if explorer.root is not None else None)
            status_by_path = explorer.git_changes.status_by_path
            name_counts = Counter(Path(candidate).name or candidate for candidate in recent_files)
            hovered_file_idx = hovered_vertical_row_index(mouse_pos, [r for _p, r in recent_rows])
            for row_idx, (file_path, row_rect) in enumerate(recent_rows):
                file_name = Path(file_path).name or file_path
                parent_name = Path(file_path).parent.name
                label = (
                    f'{parent_name}/{file_name}'
                    if name_counts[file_name] > 1 and parent_name
                    else file_name
                )
                is_active = file_path == explorer.selected_file
                is_hovered = row_idx == hovered_file_idx
                if is_active:
                    pygame.draw.rect(
                        painter.surface,
                        theme.selected_row,
                        row_rect,
                        border_radius=painter.scaled_pixels(4),
                    )
                elif is_hovered:
                    pygame.draw.rect(
                        painter.surface, theme.box, row_rect, border_radius=painter.scaled_pixels(4)
                    )

                git_badge: str | None = None
                is_ignored = False
                if root_prefix is not None:
                    relative_key = _relative_posix_path(file_path, root_prefix)
                    if relative_key is not None:
                        if status_by_path:
                            git_badge = status_by_path.get(relative_key)
                        is_ignored = explorer.git_changes.is_ignored(relative_key)

                if git_badge is not None:
                    text_color = theme.color(git_status_color_role(git_badge))
                elif is_ignored:
                    text_color = (
                        theme.muted if (is_active or is_hovered) else theme.color('git_ignored')
                    )
                else:
                    text_color = theme.text
                text_left = row_rect.left + painter.scaled_pixels(6)
                text_rect = pygame.Rect(
                    text_left,
                    row_rect.top,
                    max(0, row_rect.right - text_left - painter.scaled_pixels(4)),
                    row_rect.height,
                )
                painter.clipped(label, text_rect, text_color, small=True, pad=0)

            _draw_compact_scrollbar(
                painter, list_area, len(recent_files), capacity, effective_scroll, accent, mouse_pos
            )

    if footer_rect is not None:
        _draw_compact_mode_footer(
            painter,
            footer_rect,
            'Recent Changes' if explorer.is_changes_mode else 'Recent Files',
            mouse_pos=mouse_pos,
        )


def _draw_compact_mode_footer(
    painter: Painter,
    footer_rect: pygame.Rect,
    label: str,
    *,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    if footer_rect.height <= 0 or footer_rect.width <= 0:
        return
    theme = painter.theme
    hovered = mouse_pos is not None and footer_rect.collidepoint(mouse_pos)
    pygame.draw.rect(painter.surface, theme.box if hovered else theme.surface, footer_rect)
    pygame.draw.line(
        painter.surface,
        theme.border,
        (footer_rect.left, footer_rect.top - 1),
        (footer_rect.right, footer_rect.top - 1),
        1,
    )
    text_color = theme.text if hovered else painter.hint_color()
    label_surface = painter.glyphs(painter.hint_font, label, text_color)
    if label_surface.get_width() <= footer_rect.width - painter.scaled_pixels(8):
        painter.surface.blit(label_surface, label_surface.get_rect(center=footer_rect.center))
    else:
        painter.clipped(
            label,
            footer_rect,
            text_color,
            small=True,
            pad=painter.scaled_pixels(4),
            font=painter.hint_font,
        )
