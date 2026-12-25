import pygame

from dandy_ide.domain.explorer import (
    CHANGE_SCOPE_STAGED,
    CHANGE_SCOPE_UNTRACKED,
    DIFF_KIND_ADD,
    DIFF_KIND_HUNK,
    DIFF_KIND_META,
    DIFF_KIND_REMOVE,
    Explorer,
    GitChangeItem,
    is_image_path,
)
from dandy_ide.infrastructure.workspace_renderer.code_view import code_line_height, draw_code_line
from dandy_ide.infrastructure.workspace_renderer.constants import ICON_BUTTON_PX
from dandy_ide.infrastructure.workspace_renderer.geometry import PanelWidgets, TextViewportMetrics
from dandy_ide.infrastructure.workspace_renderer.planning_rows import draw_detail_header
from dandy_ide.infrastructure.workspace_renderer.widgets import Painter


def git_status_color_role(status_code: str) -> str:
    if status_code in ('A', '?', 'C'):
        return 'git_added'
    if status_code in ('D', 'U'):
        return 'git_deleted'
    return 'git_modified'


def _scope_color_role(scope: str) -> str:
    if scope == CHANGE_SCOPE_STAGED:
        return 'git_added'
    if scope == CHANGE_SCOPE_UNTRACKED:
        return 'panel_explore'
    return 'git_modified'


def _draw_segment_label(
    painter: Painter, text: str, rect: pygame.Rect, color: tuple[int, int, int]
) -> None:
    text_width = painter.small_font.size(text)[0]
    if text_width <= rect.width - painter.scaled_pixels(8):
        painter.centered(text, rect, color, small=True)
    else:
        painter.clipped(text, rect, color, small=True, pad=4)


def draw_mode_switch(
    painter: Painter,
    widgets: PanelWidgets,
    explorer: Explorer,
    accent: tuple[int, int, int],
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    theme = painter.theme
    mode_switch: pygame.Rect = widgets['mode_switch']
    mode_files: pygame.Rect = widgets['mode_files']
    mode_changes: pygame.Rect = widgets['mode_changes']
    radius = painter.scaled_pixels(6)

    painter.box(mode_switch, border=theme.border, fill=theme.field, radius=radius)

    inset = painter.scaled_pixels(2)
    files_inner = mode_files.inflate(-inset * 2, -inset * 2)
    changes_inner = mode_changes.inflate(-inset * 2, -inset * 2)
    inner_radius = max(2, radius - 2)

    files_active = not explorer.is_changes_mode and not explorer.is_history_mode
    changes_active = explorer.is_changes_mode
    files_hot = mouse_pos is not None and mode_files.collidepoint(mouse_pos)
    changes_hot = mouse_pos is not None and mode_changes.collidepoint(mouse_pos)

    if files_active:
        painter.box(files_inner, border=accent, fill=theme.selected_row, radius=inner_radius)
    elif files_hot:
        pygame.draw.rect(painter.surface, theme.box, files_inner, border_radius=inner_radius)

    if changes_active:
        painter.box(changes_inner, border=accent, fill=theme.selected_row, radius=inner_radius)
    elif changes_hot:
        pygame.draw.rect(painter.surface, theme.box, changes_inner, border_radius=inner_radius)

    _draw_segment_label(
        painter, 'Files', files_inner, theme.text if files_active or files_hot else theme.muted
    )

    change_count = len(explorer.git_changes.items)
    changes_label = f'Changes ({change_count})' if change_count > 0 else 'Changes'
    changes_color = (
        theme.text
        if changes_active or changes_hot
        else (theme.color('git_modified') if change_count > 0 else theme.muted)
    )
    _draw_segment_label(painter, changes_label, changes_inner, changes_color)


def draw_changes_list(
    painter: Painter,
    widgets: PanelWidgets,
    explorer: Explorer,
    accent: tuple[int, int, int],  # noqa: ARG001
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    theme = painter.theme
    changes = explorer.git_changes
    list_rect: pygame.Rect = widgets['tree_list']

    if not changes.is_git_repo:
        painter.wrapped_text(list_rect, 'Not a git repository.', theme.muted, small=True, pad=6)
        return

    visible = changes.visible_rows()
    if not visible:
        empty_message = (
            'No matching changes.' if changes.search_query.strip() else 'Working tree clean.'
        )
        painter.wrapped_text(list_rect, empty_message, theme.muted, small=True, pad=6)
        return

    selected = changes.selected_item()
    selected_key = selected.key if selected is not None else None

    section_actions: list[tuple[str, pygame.Rect]] = widgets.get('section_actions', [])
    section_idx = 0
    for (row_kind, payload), (_layout_kind, _identifier, row_rect) in zip(
        visible[changes.list_scroll :], widgets['change_rows'], strict=False
    ):
        if row_kind == 'section':
            action_rect: pygame.Rect | None = None
            action_kind: str = ''
            if section_idx < len(section_actions):
                action_kind, action_rect = section_actions[section_idx]
                section_idx += 1
            label_right = (
                action_rect.left - painter.scaled_pixels(4)
                if action_rect is not None
                else row_rect.right
            )
            painter.clipped(
                str(payload),
                pygame.Rect(
                    row_rect.left,
                    row_rect.top,
                    max(10, label_right - row_rect.left),
                    row_rect.height,
                ),
                theme.muted,
                small=True,
                pad=4,
            )
            if action_rect is not None:
                act_hot = mouse_pos is not None and action_rect.collidepoint(mouse_pos)
                if act_hot:
                    pygame.draw.rect(
                        painter.surface,
                        theme.box,
                        action_rect,
                        border_radius=painter.scaled_pixels(3),
                    )
                glyph = '−' if action_kind == 'unstage_all' else '+'
                painter.centered(
                    glyph, action_rect, theme.text if act_hot else theme.muted, small=True
                )
            pygame.draw.line(
                painter.surface,
                theme.border,
                (row_rect.left + painter.scaled_pixels(4), row_rect.bottom - 1),
                (row_rect.right - painter.scaled_pixels(4), row_rect.bottom - 1),
                1,
            )
            continue

        if not isinstance(payload, GitChangeItem):
            continue

        is_selected = payload.key == selected_key
        is_hovered = mouse_pos is not None and row_rect.collidepoint(mouse_pos)
        if is_selected:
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

        status_color = theme.color(git_status_color_role(payload.status_code))
        text_left = row_rect.left + painter.scaled_pixels(6)
        text_right = row_rect.right - painter.scaled_pixels(4)
        text_width = max(0, text_right - text_left)
        name_color = status_color
        if payload.directory and text_width >= painter.scaled_pixels(120):
            name_surf = painter.glyphs(painter.small_font, payload.name, name_color)
            max_name_width = min(name_surf.get_width() + painter.scaled_pixels(6), text_width)
            name_rect = pygame.Rect(text_left, row_rect.top, max_name_width, row_rect.height)
            painter.clipped(payload.name, name_rect, name_color, small=True, pad=0)
            dir_left = name_rect.right + painter.scaled_pixels(4)
            dir_width = max(0, text_right - dir_left)
            if dir_width >= painter.scaled_pixels(28):
                dir_rect = pygame.Rect(dir_left, row_rect.top, dir_width, row_rect.height)
                painter.clipped(payload.directory, dir_rect, theme.muted, small=True, pad=0)
        else:
            name_rect = pygame.Rect(text_left, row_rect.top, text_width, row_rect.height)
            painter.clipped(payload.name, name_rect, name_color, small=True, pad=0)


def draw_change_header_controls(
    painter: Painter,
    widgets: PanelWidgets,
    explorer: Explorer,
    accent: tuple[int, int, int],
    mouse_pos: tuple[int, int] | None = None,
) -> int:
    viewer_header: pygame.Rect = widgets['viewer_header']
    right_bound = viewer_header.right - painter.scaled_pixels(10)
    theme = painter.theme

    toggle_rect: pygame.Rect | None = widgets.get('diff_view_toggle')
    if toggle_rect is not None:
        toggle_label = 'File' if explorer.is_showing_diff else 'Diff'
        toggle_hot = mouse_pos is not None and toggle_rect.collidepoint(mouse_pos)
        painter.button(
            toggle_rect, toggle_label, accent if toggle_hot else theme.text, primary=False
        )
        right_bound = min(right_bound, toggle_rect.left - painter.scaled_pixels(8))

    next_hunk: pygame.Rect | None = widgets.get('next_hunk')
    prev_hunk: pygame.Rect | None = widgets.get('prev_hunk')
    if next_hunk is not None and prev_hunk is not None:
        prev_hot = mouse_pos is not None and prev_hunk.collidepoint(mouse_pos)
        next_hot = mouse_pos is not None and next_hunk.collidepoint(mouse_pos)
        painter.box(
            prev_hunk,
            border=accent if prev_hot else theme.border,
            fill=theme.box if prev_hot else theme.surface,
            radius=painter.scaled_pixels(4),
        )
        painter.centered('↑', prev_hunk, accent if prev_hot else theme.text, small=True)
        painter.box(
            next_hunk,
            border=accent if next_hot else theme.border,
            fill=theme.box if next_hot else theme.surface,
            radius=painter.scaled_pixels(4),
        )
        painter.centered('↓', next_hunk, accent if next_hot else theme.text, small=True)
        right_bound = min(right_bound, prev_hunk.left - painter.scaled_pixels(8))

    discard_hunk: pygame.Rect | None = widgets.get('discard_hunk')
    if discard_hunk is not None:
        dh_hot = mouse_pos is not None and discard_hunk.collidepoint(mouse_pos)
        painter.box(
            discard_hunk,
            border=theme.color('git_deleted') if dh_hot else theme.border,
            fill=theme.box if dh_hot else theme.surface,
            radius=painter.scaled_pixels(4),
        )
        painter.centered(
            '×', discard_hunk, theme.color('git_deleted') if dh_hot else theme.muted, small=True
        )
        right_bound = min(right_bound, discard_hunk.left - painter.scaled_pixels(6))

    stage_hunk: pygame.Rect | None = widgets.get('stage_hunk')
    if stage_hunk is not None:
        selected = explorer.git_changes.selected_item()
        is_staged = selected is not None and selected.scope == CHANGE_SCOPE_STAGED
        sh_hot = mouse_pos is not None and stage_hunk.collidepoint(mouse_pos)
        painter.button(
            stage_hunk,
            '-Hunk' if is_staged else '+Hunk',
            accent if sh_hot else theme.text,
            primary=False,
        )
        right_bound = min(right_bound, stage_hunk.left - painter.scaled_pixels(8))

    for key, label, color in (
        ('conflict_resolved', 'Resolved', theme.color('git_added')),
        ('conflict_theirs', 'Theirs', accent),
        ('conflict_ours', 'Ours', theme.warning),
    ):
        btn: pygame.Rect | None = widgets.get(key)
        if btn is not None:
            painter.button(btn, label, color, primary=(key == 'conflict_resolved'))
            right_bound = min(right_bound, btn.left - painter.scaled_pixels(6))

    return right_bound


def draw_commit_panel(
    painter: Painter,
    widgets: PanelWidgets,
    explorer: Explorer,
    accent: tuple[int, int, int],
    *,
    active_field: str | None = None,
    buffer: str = '',
    cursor: int | None = None,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    theme = painter.theme
    changes = explorer.git_changes

    banner: pygame.Rect | None = widgets.get('discard_banner')
    if banner is not None:
        painter.box(banner, border=theme.warning, fill=theme.overlay)
        label = (
            'Discard current hunk?'
            if changes.pending_discard_hunk is not None
            else 'Discard selected file?'
        )
        painter.clipped(
            label,
            pygame.Rect(
                banner.left + painter.scaled_pixels(6),
                banner.top + painter.scaled_pixels(4),
                max(20, banner.width - painter.scaled_pixels(12)),
                painter.scaled_pixels(18),
            ),
            theme.warning,
            small=True,
            pad=0,
        )
        if widgets.get('discard_cancel') is not None:
            painter.button(widgets['discard_cancel'], 'Cancel', theme.muted)
        if widgets.get('discard_confirm') is not None:
            painter.button(
                widgets['discard_confirm'], 'Discard', theme.color('status_errored'), primary=True
            )

    commit_panel: pygame.Rect | None = widgets.get('commit_panel')
    if commit_panel is None:
        return
    pygame.draw.line(
        painter.surface,
        theme.border,
        (commit_panel.left, commit_panel.top),
        (commit_panel.right, commit_panel.top),
        1,
    )
    commit_input: pygame.Rect | None = widgets.get('commit_input')
    if commit_input is not None:
        input_active = active_field == 'git_commit_message'
        painter.field(
            commit_input,
            buffer if input_active else changes.commit_message,
            active=input_active,
            placeholder=(
                'Drafting message…'
                if changes.generating_commit_message
                else 'Commit message (c)...'
            ),
            cursor=cursor if input_active else None,
        )
    ai_btn: pygame.Rect | None = widgets.get('commit_ai_btn')
    if ai_btn is not None:
        ai_hot = mouse_pos is not None and ai_btn.collidepoint(mouse_pos)
        painter.box(
            ai_btn,
            border=accent if (ai_hot or changes.generating_commit_message) else theme.border,
            fill=theme.box if ai_hot else theme.surface,
            radius=painter.scaled_pixels(4),
        )
        if not painter.icon(
            'ui/sparkles',
            ai_btn.center,
            painter.scaled_pixels(ICON_BUTTON_PX),
            accent if (ai_hot or changes.generating_commit_message) else theme.icon,
        ):
            painter.centered('✦', ai_btn, accent, small=True)
    submit_btn: pygame.Rect | None = widgets.get('commit_submit_btn')
    if submit_btn is not None:
        staged = changes.staged_count
        if changes.git_busy:
            label = changes.git_busy_label or 'Working…'
        elif staged > 0:
            label = f'Commit ({staged})'
        elif changes.items:
            label = 'Stage & Commit'
        else:
            label = 'Commit'
        can_commit = bool(changes.items) and not changes.git_busy
        painter.button(
            submit_btn,
            label,
            theme.color('git_added') if staged > 0 else accent,
            primary=can_commit,
            disabled=not can_commit,
        )
    undo_btn: pygame.Rect | None = widgets.get('commit_undo_btn')
    if undo_btn is not None:
        painter.button(undo_btn, 'Undo', theme.muted, disabled=changes.git_busy)


def draw_history_list(
    painter: Painter,
    widgets: PanelWidgets,
    explorer: Explorer,
    accent: tuple[int, int, int],  # noqa: ARG001
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    theme = painter.theme
    changes = explorer.git_changes
    list_rect: pygame.Rect = widgets['tree_list']
    commits = changes.filtered_commits()
    if not commits:
        msg = 'No matching commits.' if changes.history_search_query.strip() else 'No commits yet.'
        painter.wrapped_text(list_rect, msg, theme.muted, small=True, pad=6)
        return
    selected = changes.selected_commit()
    selected_sha = selected.sha if selected is not None else None
    commits_by_sha = {c.sha: c for c in commits}
    for sha, row_rect in widgets.get('commit_rows', ()):
        commit = commits_by_sha.get(sha)
        if commit is None:
            continue
        is_selected = commit.sha == selected_sha
        is_hovered = mouse_pos is not None and row_rect.collidepoint(mouse_pos)
        if is_selected:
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
        text_left = row_rect.left + painter.scaled_pixels(6)
        if commit.unpushed:
            dot_r = painter.scaled_pixels(3)
            pygame.draw.circle(
                painter.surface,
                theme.color('git_added'),
                (text_left + dot_r, row_rect.centery),
                dot_r,
            )
            text_left += dot_r * 2 + painter.scaled_pixels(5)
        time_surf = painter.glyphs(painter.hint_font, commit.relative_time, theme.muted)
        time_x = row_rect.right - time_surf.get_width() - painter.scaled_pixels(4)
        show_time = time_x > text_left + painter.scaled_pixels(48)
        subject_right = (
            time_x - painter.scaled_pixels(4)
            if show_time
            else row_rect.right - painter.scaled_pixels(4)
        )
        painter.clipped(
            commit.subject,
            pygame.Rect(
                text_left, row_rect.top, max(10, subject_right - text_left), row_rect.height
            ),
            theme.text if (is_selected or is_hovered) else theme.muted,
            small=True,
            pad=0,
        )
        if show_time:
            painter.surface.blit(
                time_surf, (time_x, row_rect.centery - time_surf.get_height() // 2)
            )


def draw_diff_viewer(
    painter: Painter,
    widgets: PanelWidgets,
    explorer: Explorer,
    accent: tuple[int, int, int],
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    theme = painter.theme
    changes = explorer.git_changes
    is_history = explorer.is_history_mode
    selected = changes.selected_item() if not is_history else None
    selected_commit = changes.selected_commit() if is_history else None

    viewer_header: pygame.Rect = widgets['viewer_header']
    viewer_body: pygame.Rect = widgets['viewer_body']
    gutter: pygame.Rect = widgets['gutter']
    code_area: pygame.Rect = widgets['code_area']

    draw_detail_header(painter, viewer_header, focused=(explorer.focus_area == 'viewer'))

    right_bound = (
        viewer_header.right - painter.scaled_pixels(10)
        if is_history
        else draw_change_header_controls(painter, widgets, explorer, accent, mouse_pos=mouse_pos)
    )

    parsed_diff = changes.active_commit_diff if is_history else changes.active_diff
    total_lines = len(parsed_diff.lines)
    scroll = changes.diff_scroll_offset
    first_line = int(scroll)
    line_height = code_line_height(painter)
    visible_lines = viewer_body.height // max(line_height, 1) + 2

    space_width = painter.space_width(painter.code_font)
    code_left_pad = painter.scaled_pixels(10)
    code_right_pad = painter.scaled_pixels(22)
    code_origin_x = code_area.left + code_left_pad
    code_viewport_width = max(1, code_area.width - code_left_pad - code_right_pad)
    visible_columns = max(1, code_viewport_width // space_width)
    has_selection = selected_commit is not None if is_history else selected is not None
    needs_horizontal_bar = (
        has_selection
        and (is_history or changes.diff_unavailable_file is None)
        and parsed_diff.max_line_length > visible_columns
    )
    max_horizontal_scroll = (
        float(max(0, parsed_diff.max_line_length - visible_columns + 4))
        if needs_horizontal_bar
        else 0.0
    )
    effective_horizontal_scroll = min(
        max(0.0, changes.diff_horizontal_scroll_offset), max_horizontal_scroll
    )
    scroll_x_pixels = round(effective_horizontal_scroll * space_width)

    if total_lines > 0 and (
        (is_history and selected_commit is not None)
        or (not is_history and selected is not None and not parsed_diff.is_binary)
    ):
        copy_size = max(14, min(viewer_header.height - 4, painter.scaled_pixels(20)))
        copy_rect = pygame.Rect(
            right_bound - copy_size, viewer_header.centery - copy_size // 2, copy_size, copy_size
        )
        if copy_rect.left > viewer_header.left + painter.scaled_pixels(60):
            diff_payload = explorer.selected_diff_text()
            diff_notice = (
                'Copied diff selection'
                if explorer.has_diff_selection
                else 'Copied diff to clipboard'
            )
            painter.copy_button(
                copy_rect,
                diff_payload,
                diff_notice,
                scope='explore',
                mouse_pos=mouse_pos,
                accent=accent,
            )
            right_bound = copy_rect.left - painter.scaled_pixels(6)

    if is_history and selected_commit is not None:
        meta_parts: list[str] = []
        if selected_commit.author:
            meta_parts.append(selected_commit.author)
        if selected_commit.relative_time:
            meta_parts.append(selected_commit.relative_time)
        if total_lines > 0:
            meta_parts.append(f'Ln {first_line + 1}/{total_lines}')
        meta_text = ' · '.join(meta_parts)
        meta_surf = (
            painter.glyphs(painter.small_font, meta_text, theme.muted) if meta_text else None
        )
        meta_reserved = (
            meta_surf.get_width() + painter.scaled_pixels(12) if meta_surf is not None else 0
        )

        cursor_x = viewer_header.left + painter.scaled_pixels(10)
        sha_label = selected_commit.short_sha
        sha_color = theme.color('git_added') if selected_commit.unpushed else accent
        sha_width = painter.small_font.size(sha_label)[0] + painter.scaled_pixels(12)
        sha_height = painter.scaled_pixels(18)
        sha_rect = pygame.Rect(
            cursor_x, viewer_header.centery - sha_height // 2, sha_width, sha_height
        )
        if sha_rect.right < right_bound - painter.scaled_pixels(40):
            sha_hot = mouse_pos is not None and sha_rect.collidepoint(mouse_pos)
            painter.register_copy_target(
                sha_rect,
                selected_commit.sha,
                f'Copied commit {selected_commit.short_sha}',
                scope='explore',
            )
            painter.pill(sha_rect, sha_label, sha_color, filled=sha_hot)
            cursor_x = sha_rect.right + painter.scaled_pixels(8)

        stat_parts: list[tuple[str, tuple[int, int, int]]] = []
        if parsed_diff.additions > 0:
            stat_parts.append((f'+{parsed_diff.additions}', theme.color('git_added')))
        if parsed_diff.deletions > 0:
            stat_parts.append((f'-{parsed_diff.deletions}', theme.color('git_deleted')))
        stat_width = sum(
            painter.small_font.size(text)[0] + painter.scaled_pixels(6)
            for text, _color in stat_parts
        )
        stat_gap = painter.scaled_pixels(8) if stat_parts else 0

        available_for_title = right_bound - cursor_x - meta_reserved - stat_width - stat_gap
        if available_for_title < painter.scaled_pixels(90):
            meta_surf = None
            meta_reserved = 0
            available_for_title = right_bound - cursor_x - stat_width - stat_gap
        if available_for_title < painter.scaled_pixels(60):
            stat_parts = []
            stat_width = 0
            stat_gap = 0
            available_for_title = right_bound - cursor_x

        title_rect = pygame.Rect(
            cursor_x, viewer_header.top, max(10, available_for_title), viewer_header.height
        )
        painter.clipped(selected_commit.subject, title_rect, theme.text, small=True, pad=0)

        stat_x = right_bound - meta_reserved - stat_width
        for stat_text, stat_color in stat_parts:
            stat_surf = painter.glyphs(painter.small_font, stat_text, stat_color)
            painter.surface.blit(
                stat_surf, (stat_x, viewer_header.centery - stat_surf.get_height() // 2)
            )
            stat_x += stat_surf.get_width() + painter.scaled_pixels(6)

        if meta_surf is not None:
            painter.surface.blit(
                meta_surf,
                (
                    right_bound - meta_surf.get_width(),
                    viewer_header.centery - meta_surf.get_height() // 2,
                ),
            )
    elif selected is not None:
        hunk_index, hunk_total = changes.current_hunk_position()
        meta_parts: list[str] = []
        if hunk_total > 0:
            meta_parts.append(f'Hunk {hunk_index}/{hunk_total}')
        if total_lines > 0:
            meta_parts.append(f'Ln {first_line + 1}/{total_lines}')
        if effective_horizontal_scroll >= 1.0:
            meta_parts.append(f'Col {int(effective_horizontal_scroll) + 1}')
        meta_text = ' · '.join(meta_parts)
        meta_surf = (
            painter.glyphs(painter.small_font, meta_text, theme.muted) if meta_text else None
        )
        meta_reserved = (
            meta_surf.get_width() + painter.scaled_pixels(12) if meta_surf is not None else 0
        )

        cursor_x = viewer_header.left + painter.scaled_pixels(10)
        scope_label = selected.scope.upper()
        scope_color = theme.color(_scope_color_role(selected.scope))
        scope_width = painter.small_font.size(scope_label)[0] + painter.scaled_pixels(12)
        scope_height = painter.scaled_pixels(18)
        scope_rect = pygame.Rect(
            cursor_x, viewer_header.centery - scope_height // 2, scope_width, scope_height
        )
        if scope_rect.right < right_bound - painter.scaled_pixels(40):
            painter.pill(scope_rect, scope_label, scope_color, filled=False)
            cursor_x = scope_rect.right + painter.scaled_pixels(8)

        stat_parts: list[tuple[str, tuple[int, int, int]]] = []
        if parsed_diff.additions > 0:
            stat_parts.append((f'+{parsed_diff.additions}', theme.color('git_added')))
        if parsed_diff.deletions > 0:
            stat_parts.append((f'-{parsed_diff.deletions}', theme.color('git_deleted')))
        stat_width = sum(
            painter.small_font.size(text)[0] + painter.scaled_pixels(6)
            for text, _color in stat_parts
        )
        stat_gap = painter.scaled_pixels(8) if stat_parts else 0

        available_for_title = right_bound - cursor_x - meta_reserved - stat_width - stat_gap
        if available_for_title < painter.scaled_pixels(80):
            meta_surf = None
            meta_reserved = 0
            available_for_title = right_bound - cursor_x - stat_width - stat_gap
        if available_for_title < painter.scaled_pixels(60):
            stat_parts = []
            stat_width = 0
            stat_gap = 0
            available_for_title = right_bound - cursor_x

        title_text = (
            f'{selected.original_path} -> {selected.path}'
            if selected.original_path
            else selected.path
        )
        title_rect = pygame.Rect(
            cursor_x, viewer_header.top, max(10, available_for_title), viewer_header.height
        )
        path_text_w = min(
            title_rect.width, painter.text_width(title_text, small=True) + painter.scaled_pixels(8)
        )
        path_hit = pygame.Rect(
            title_rect.left,
            viewer_header.top + painter.scaled_pixels(2),
            max(10, path_text_w),
            max(10, viewer_header.height - painter.scaled_pixels(4)),
        )
        path_hot = mouse_pos is not None and path_hit.collidepoint(mouse_pos)
        painter.register_copy_target(
            path_hit, selected.path, f'Copied path {selected.path}', scope='explore'
        )
        if path_hot:
            pygame.draw.rect(
                painter.surface, theme.box, path_hit, border_radius=painter.scaled_pixels(4)
            )
        painter.clipped(
            title_text, title_rect, accent if path_hot else theme.text, small=True, pad=0
        )

        stat_x = right_bound - meta_reserved - stat_width
        for stat_text, stat_color in stat_parts:
            stat_surf = painter.glyphs(painter.small_font, stat_text, stat_color)
            painter.surface.blit(
                stat_surf, (stat_x, viewer_header.centery - stat_surf.get_height() // 2)
            )
            stat_x += stat_surf.get_width() + painter.scaled_pixels(6)

        if meta_surf is not None:
            painter.surface.blit(
                meta_surf,
                (
                    right_bound - meta_surf.get_width(),
                    viewer_header.centery - meta_surf.get_height() // 2,
                ),
            )
    else:
        if is_history:
            header_message = 'No commits yet' if changes.is_git_repo else 'Not a git repository'
        else:
            header_message = 'Working tree clean' if changes.is_git_repo else 'Not a git repository'
        painter.clipped(header_message, viewer_header, theme.muted, small=True, pad=10)

    if not changes.is_git_repo:
        painter.centered(
            'Initialize git in this project to inspect changes',
            viewer_body,
            theme.muted,
            small=True,
        )
        return

    if is_history:
        if selected_commit is None:
            empty_body = (
                'No commits match the active filter'
                if changes.history_search_query.strip()
                else 'No commits yet in this repository'
            )
            painter.centered(empty_body, viewer_body, theme.muted, small=True)
            return
    elif selected is None:
        empty_body = (
            'No changes match the active filter'
            if changes.search_query.strip()
            else 'All changes committed · working tree clean'
        )
        painter.centered(empty_body, viewer_body, theme.muted, small=True)
        return

    if not is_history and changes.diff_unavailable_file is not None:
        painter.centered(
            f'Unable to Display {changes.diff_unavailable_file}',
            viewer_body,
            theme.muted,
            small=False,
        )
        return

    if not is_history and parsed_diff.is_binary and selected is not None:
        if is_image_path(selected.path):
            heading_rect = pygame.Rect(
                viewer_body.left,
                viewer_body.centery - painter.scaled_pixels(20),
                viewer_body.width,
                painter.scaled_pixels(24),
            )
            hint_rect = pygame.Rect(
                viewer_body.left,
                viewer_body.centery + painter.scaled_pixels(6),
                viewer_body.width,
                painter.scaled_pixels(20),
            )
            painter.centered(
                f'Image file changed: {selected.name}', heading_rect, theme.text, small=False
            )
            painter.centered(
                'Press d or click File to preview image', hint_rect, theme.muted, small=True
            )
            return
        painter.centered(
            f'Binary file changed: {selected.name}', viewer_body, theme.muted, small=False
        )
        return

    if total_lines == 0:
        painter.centered('No textual diff lines to display', viewer_body, theme.muted, small=True)
        return

    pygame.draw.rect(painter.surface, theme.surface, gutter)
    pygame.draw.line(
        painter.surface, theme.border, (gutter.right, gutter.top), (gutter.right, gutter.bottom), 1
    )

    frac_offset = int((scroll - first_line) * line_height)
    bottom_reserve = painter.scaled_pixels(12) if needs_horizontal_bar else 0
    diff_clip_rect = pygame.Rect(
        viewer_body.left,
        viewer_body.top,
        viewer_body.width,
        max(0, viewer_body.height - bottom_reserve),
    )

    old_col_right = gutter.left + int(gutter.width * 0.42)
    new_col_right = gutter.left + int(gutter.width * 0.80)
    sign_center_x = gutter.left + int(gutter.width * 0.90)

    diff_top_pad = painter.scaled_pixels(6)
    diff_selection = changes.diff_selection
    previous_clip = painter.surface.get_clip()
    painter.surface.set_clip(diff_clip_rect)
    try:
        for row_index in range(visible_lines):
            line_index = first_line + row_index
            if line_index >= total_lines:
                break
            diff_line = parsed_diff.lines[line_index]
            row_y = viewer_body.top + diff_top_pad + row_index * line_height - frac_offset

            gutter_row = pygame.Rect(gutter.left, row_y, gutter.width, line_height)
            code_row = pygame.Rect(code_area.left, row_y, code_area.width, line_height)
            text_y_center = row_y + line_height // 2

            if diff_line.kind == DIFF_KIND_ADD:
                pygame.draw.rect(painter.surface, theme.color('diff_add_gutter'), gutter_row)
                pygame.draw.rect(painter.surface, theme.color('diff_add_bg'), code_row)
                rail_width = painter.scaled_pixels(2)
                pygame.draw.rect(
                    painter.surface,
                    theme.color('git_added'),
                    (code_area.left, row_y, rail_width, line_height),
                )
            elif diff_line.kind == DIFF_KIND_REMOVE:
                pygame.draw.rect(painter.surface, theme.color('diff_remove_gutter'), gutter_row)
                pygame.draw.rect(painter.surface, theme.color('diff_remove_bg'), code_row)
                rail_width = painter.scaled_pixels(2)
                pygame.draw.rect(
                    painter.surface,
                    theme.color('git_deleted'),
                    (code_area.left, row_y, rail_width, line_height),
                )
            elif diff_line.kind == DIFF_KIND_HUNK:
                pygame.draw.rect(painter.surface, theme.color('diff_hunk_bg'), gutter_row)
                pygame.draw.rect(painter.surface, theme.color('diff_hunk_bg'), code_row)
                pygame.draw.line(
                    painter.surface,
                    theme.border,
                    (viewer_body.left, row_y),
                    (viewer_body.right, row_y),
                    1,
                )

            if diff_selection is not None and not diff_selection.is_empty:
                if diff_selection.line_mode:
                    lo, hi = diff_selection.line_range
                    if lo <= line_index <= hi:
                        pygame.draw.rect(painter.surface, theme.selected_row, code_row)
                else:
                    col_span = diff_selection.line_column_span(line_index, len(diff_line.text))
                    if col_span is not None:
                        start_col, end_col = col_span
                        sx0 = (
                            code_origin_x
                            + painter._measure_text(painter.code_font, diff_line.text[:start_col])
                            - scroll_x_pixels
                        )
                        sx1 = (
                            code_origin_x
                            + painter._measure_text(painter.code_font, diff_line.text[:end_col])
                            - scroll_x_pixels
                        )
                        _sel_start, sel_end = diff_selection.ordered
                        if line_index < sel_end.line:
                            sx1 += space_width
                        vis_left = max(code_area.left, sx0)
                        vis_right = min(code_area.right, sx1)
                        if vis_right > vis_left:
                            pygame.draw.rect(
                                painter.surface,
                                theme.selected_row,
                                pygame.Rect(
                                    vis_left, row_y, max(2, vis_right - vis_left), line_height
                                ),
                                border_radius=2,
                            )

            if diff_line.kind == DIFF_KIND_HUNK:
                marker = painter.glyphs(painter.small_font, '@@', accent)
                painter.surface.blit(
                    marker,
                    (
                        gutter.centerx - marker.get_width() // 2,
                        text_y_center - marker.get_height() // 2,
                    ),
                )
                hunk_rect = pygame.Rect(code_origin_x, row_y, code_viewport_width, line_height)
                painter.clipped(diff_line.text, hunk_rect, accent, small=True, pad=0)
                continue

            if diff_line.kind == DIFF_KIND_META:
                meta_rect = pygame.Rect(code_origin_x, row_y, code_viewport_width, line_height)
                painter.clipped(diff_line.text, meta_rect, theme.muted, small=True, pad=0)
                continue

            if diff_line.old_line is not None:
                old_color = (
                    theme.color('git_deleted')
                    if diff_line.kind == DIFF_KIND_REMOVE
                    else theme.color('code_line_number')
                )
                old_surf = painter.glyphs(painter.code_font, str(diff_line.old_line), old_color)
                painter.surface.blit(
                    old_surf,
                    (
                        old_col_right - old_surf.get_width(),
                        text_y_center - old_surf.get_height() // 2,
                    ),
                )

            if diff_line.new_line is not None:
                new_color = (
                    theme.color('git_added')
                    if diff_line.kind == DIFF_KIND_ADD
                    else theme.color('code_line_number')
                )
                new_surf = painter.glyphs(painter.code_font, str(diff_line.new_line), new_color)
                painter.surface.blit(
                    new_surf,
                    (
                        new_col_right - new_surf.get_width(),
                        text_y_center - new_surf.get_height() // 2,
                    ),
                )

            if diff_line.kind == DIFF_KIND_ADD:
                sign_surf = painter.glyphs(painter.code_font, '+', theme.color('git_added'))
                painter.surface.blit(
                    sign_surf,
                    (
                        sign_center_x - sign_surf.get_width() // 2,
                        text_y_center - sign_surf.get_height() // 2,
                    ),
                )
            elif diff_line.kind == DIFF_KIND_REMOVE:
                sign_surf = painter.glyphs(painter.code_font, '-', theme.color('git_deleted'))
                painter.surface.blit(
                    sign_surf,
                    (
                        sign_center_x - sign_surf.get_width() // 2,
                        text_y_center - sign_surf.get_height() // 2,
                    ),
                )

            line_rect = pygame.Rect(code_origin_x, row_y, code_viewport_width, line_height)
            draw_code_line(
                painter,
                diff_line.text,
                'text' if is_history else changes.diff_language,
                line_rect,
                space_width=space_width,
                scroll_x_pixels=scroll_x_pixels,
            )
    finally:
        painter.surface.set_clip(previous_clip)

    if total_lines > 0:
        painter.register_text_viewport(
            TextViewportMetrics(
                surface='diff',
                body_rect=viewer_body.copy(),
                text_rect=code_area.copy(),
                gutter_rect=gutter.copy(),
                origin_x=code_origin_x,
                origin_y=viewer_body.top + diff_top_pad,
                line_height=line_height,
                char_width=space_width,
                scroll_y=scroll,
                scroll_x_pixels=scroll_x_pixels,
                total_lines=total_lines,
            )
        )

    vertical_track_height = max(0, viewer_body.height - bottom_reserve)
    if total_lines > 0 and vertical_track_height > 20:
        visible_ratio = min(
            1.0, (vertical_track_height / max(line_height, 1)) / max(total_lines, 1)
        )
        if visible_ratio < 1.0:
            bar_height = max(painter.scaled_pixels(22), int(vertical_track_height * visible_ratio))
            max_scroll = max(1.0, total_lines - 1)
            bar_y = viewer_body.top + int(
                (vertical_track_height - bar_height) * min(1.0, scroll / max_scroll)
            )
            bar_width = painter.scaled_pixels(4)
            v_track = pygame.Rect(
                code_area.right - bar_width - 3, viewer_body.top, bar_width, vertical_track_height
            )
            v_thumb = pygame.Rect(v_track.left, bar_y, bar_width, bar_height)
            v_hot = painter.active_scrollbar == 'explore_viewer_v' or (
                mouse_pos is not None
                and v_track.inflate(painter.scaled_pixels(10), 0).collidepoint(mouse_pos)
            )
            bar_color = (
                theme.accent if (v_hot or explorer.focus_area == 'viewer') else theme.border_strong
            )
            pygame.draw.rect(painter.surface, bar_color, v_thumb, border_radius=2)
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
            bar_height = painter.scaled_pixels(4)
            bar_y = track.bottom - bar_height - painter.scaled_pixels(3)
            visible_x_ratio = min(1.0, visible_columns / max(1, parsed_diff.max_line_length))
            thumb_width = max(painter.scaled_pixels(24), int(track.width * visible_x_ratio))
            thumb_x = track.left + int(
                (track.width - thumb_width)
                * min(1.0, effective_horizontal_scroll / max(1.0, max_horizontal_scroll))
            )
            bar_hot = painter.active_scrollbar == 'explore_viewer_h' or (
                mouse_pos is not None and track.collidepoint(mouse_pos)
            )
            bar_color = (
                theme.accent
                if (explorer.focus_area == 'viewer' or bar_hot)
                else theme.border_strong
            )
            h_track = pygame.Rect(track.left, bar_y, track.width, bar_height)
            h_thumb = pygame.Rect(thumb_x, bar_y, thumb_width, bar_height)
            pygame.draw.rect(painter.surface, theme.surface, h_track, border_radius=2)
            pygame.draw.rect(painter.surface, bar_color, h_thumb, border_radius=2)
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
