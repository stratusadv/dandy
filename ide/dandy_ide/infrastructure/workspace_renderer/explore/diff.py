import pygame

from dandy_ide.domain.explorer import (
    CHANGE_SCOPE_STAGED,
    CHANGE_SCOPE_UNTRACKED,
    DIFF_KIND_ADD,
    DIFF_KIND_FILE,
    DIFF_KIND_HUNK,
    DIFF_KIND_META,
    DIFF_KIND_REMOVE,
    DiffLine,
    Explorer,
    GitChangeItem,
    ParsedDiff,
    build_side_by_side_rows,
    is_image_path,
)
from dandy_ide.infrastructure.workspace_renderer.code_view import code_line_height, draw_code_line
from dandy_ide.infrastructure.workspace_renderer.constants import ICON_BUTTON_PX
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    PanelWidgets,
    TextViewportMetrics,
    hovered_vertical_row_index,
)
from dandy_ide.infrastructure.workspace_renderer.planning.rows import draw_detail_header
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


def _draw_repo_operation_banner(
    painter: Painter,
    widgets: PanelWidgets,
    explorer: Explorer,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    banner: pygame.Rect | None = widgets.get('repo_op_banner')
    if banner is None:
        return
    theme = painter.theme
    repo_state = explorer.git_changes.repo_state
    painter.box(banner, border=theme.warning, fill=theme.overlay)
    label = f'{repo_state.operation_label} in progress'
    painter.clipped(
        label,
        pygame.Rect(
            banner.left + painter.scaled_pixels(6),
            banner.top + painter.scaled_pixels(4),
            max(20, banner.width - painter.scaled_pixels(12)),
            painter.scaled_pixels(16),
        ),
        theme.warning,
        small=True,
        pad=0,
        font=painter.hint_font,
    )
    abort_rect: pygame.Rect | None = widgets.get('repo_op_abort')
    continue_rect: pygame.Rect | None = widgets.get('repo_op_continue')
    busy = explorer.git_changes.git_busy
    if abort_rect is not None:
        painter.button(
            abort_rect,
            'Abort',
            theme.color('status_errored'),
            hovered=mouse_pos is not None and abort_rect.collidepoint(mouse_pos),
            disabled=busy,
        )
    if continue_rect is not None:
        painter.button(
            continue_rect,
            'Continue',
            theme.color('git_added'),
            primary=not explorer.git_changes.has_conflicted_files,
            hovered=mouse_pos is not None and continue_rect.collidepoint(mouse_pos),
            disabled=busy,
        )


def draw_changes_list(
    painter: Painter,
    widgets: PanelWidgets,
    explorer: Explorer,
    accent: tuple[int, int, int],
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    theme = painter.theme
    changes = explorer.git_changes
    list_rect: pygame.Rect = widgets['tree_list']

    _draw_repo_operation_banner(painter, widgets, explorer, mouse_pos=mouse_pos)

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
    row_actions = widgets.get('change_row_actions', {})
    section_idx = 0
    change_rows = widgets['change_rows']
    list_scroll = int(widgets.get('list_scroll', changes.list_scroll))
    hovered_change_idx = hovered_vertical_row_index(
        mouse_pos, [row for _k, _id, row in change_rows]
    )
    action_icon_px = painter.scaled_pixels(11)

    for row_idx, ((row_kind, payload), (_layout_kind, _identifier, row_rect)) in enumerate(
        zip(visible[list_scroll:], change_rows, strict=False)
    ):
        if row_kind == 'section':
            action_rect: pygame.Rect | None = None
            action_kind = ''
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
        is_hovered = row_idx == hovered_change_idx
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

        actions = row_actions.get(payload.key) if is_hovered else None
        status_color = theme.color(git_status_color_role(payload.status_code))
        text_left = row_rect.left + painter.scaled_pixels(6)
        text_right = (
            actions[2].left - painter.scaled_pixels(4)
            if actions is not None
            else row_rect.right - painter.scaled_pixels(4)
        )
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

        if actions is not None:
            stage_rect, discard_rect, open_rect = actions
            open_hot = mouse_pos is not None and open_rect.collidepoint(mouse_pos)
            if open_hot:
                pygame.draw.rect(
                    painter.surface,
                    theme.selected_row,
                    open_rect,
                    border_radius=painter.scaled_pixels(3),
                )
            painter.icon(
                'files/file',
                open_rect.center,
                action_icon_px,
                accent if open_hot else theme.icon_muted,
            )
            if discard_rect is not None:
                discard_hot = mouse_pos is not None and discard_rect.collidepoint(mouse_pos)
                if discard_hot:
                    pygame.draw.rect(
                        painter.surface,
                        theme.selected_row,
                        discard_rect,
                        border_radius=painter.scaled_pixels(3),
                    )
                painter.centered(
                    '×',
                    discard_rect,
                    theme.color('status_errored') if discard_hot else theme.icon_muted,
                    small=True,
                )
            stage_hot = mouse_pos is not None and stage_rect.collidepoint(mouse_pos)
            if stage_hot:
                pygame.draw.rect(
                    painter.surface,
                    theme.selected_row,
                    stage_rect,
                    border_radius=painter.scaled_pixels(3),
                )
            is_staged = payload.scope == CHANGE_SCOPE_STAGED
            stage_glyph = '−' if is_staged else '+'
            stage_color = (
                (theme.warning if is_staged else theme.color('git_added'))
                if stage_hot
                else theme.icon_muted
            )
            painter.centered(stage_glyph, stage_rect, stage_color, small=True)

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
            list_scroll,
            thumb_color=theme.accent if hot else None,
            scroll_target='explore_changes_list',
        )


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
    changes = explorer.git_changes

    if explorer.is_history_mode:
        split_rect: pygame.Rect | None = widgets.get('diff_split_toggle')
        if split_rect is not None:
            split_hot = mouse_pos is not None and split_rect.collidepoint(mouse_pos)
            split_label = 'Unified' if changes.diff_side_by_side else 'Split'
            painter.button(
                split_rect,
                split_label,
                accent if (changes.diff_side_by_side or split_hot) else theme.muted,
                primary=changes.diff_side_by_side,
                hovered=split_hot,
            )
            right_bound = min(right_bound, split_rect.left - painter.scaled_pixels(6))
        for key, label, color in (
            ('commit_action_revert', 'Revert', theme.color('git_deleted')),
            ('commit_action_cherry', 'Pick', accent),
            ('commit_action_branch', 'Branch', theme.text),
        ):
            btn: pygame.Rect | None = widgets.get(key)
            if btn is not None:
                hot = mouse_pos is not None and btn.collidepoint(mouse_pos)
                painter.button(
                    btn,
                    label,
                    color if hot else theme.muted,
                    hovered=hot,
                    disabled=changes.git_busy,
                )
                right_bound = min(right_bound, btn.left - painter.scaled_pixels(6))
        return right_bound

    toggle_rect: pygame.Rect | None = widgets.get('diff_view_toggle')
    if toggle_rect is not None:
        toggle_label = 'File' if explorer.is_showing_diff else 'Diff'
        toggle_hot = mouse_pos is not None and toggle_rect.collidepoint(mouse_pos)
        painter.button(
            toggle_rect,
            toggle_label,
            accent if toggle_hot else theme.text,
            primary=False,
            hovered=toggle_hot,
        )
        right_bound = min(right_bound, toggle_rect.left - painter.scaled_pixels(6))

    split_rect = widgets.get('diff_split_toggle')
    if split_rect is not None:
        split_hot = mouse_pos is not None and split_rect.collidepoint(mouse_pos)
        split_label = 'Unified' if changes.diff_side_by_side else 'Split'
        painter.button(
            split_rect,
            split_label,
            accent if (changes.diff_side_by_side or split_hot) else theme.muted,
            primary=changes.diff_side_by_side,
            hovered=split_hot,
        )
        right_bound = min(right_bound, split_rect.left - painter.scaled_pixels(6))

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
        right_bound = min(right_bound, prev_hunk.left - painter.scaled_pixels(6))

    stage_lines_btn: pygame.Rect | None = widgets.get('stage_lines_btn')
    if stage_lines_btn is not None:
        selected = changes.selected_item()
        is_staged = selected is not None and selected.scope == CHANGE_SCOPE_STAGED
        sl_hot = mouse_pos is not None and stage_lines_btn.collidepoint(mouse_pos)
        painter.button(
            stage_lines_btn,
            '-Lines' if is_staged else '+Lines',
            theme.warning if is_staged else theme.color('git_added'),
            primary=True,
            hovered=sl_hot,
        )
        right_bound = min(right_bound, stage_lines_btn.left - painter.scaled_pixels(6))

    for key, label, color in (
        ('conflict_resolved', 'Resolved', theme.color('git_added')),
        ('conflict_theirs', 'Theirs', accent),
        ('conflict_ours', 'Ours', theme.warning),
    ):
        btn = widgets.get(key)
        if btn is not None:
            painter.button(
                btn,
                label,
                color,
                primary=(key == 'conflict_resolved'),
                hovered=mouse_pos is not None and btn.collidepoint(mouse_pos),
            )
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
        if changes.pending_undo_commit:
            label = 'Undo last commit (keep staged)?'
            confirm_label = 'Undo'
        elif changes.pending_discard_hunk is not None:
            label = f'Discard hunk {changes.pending_discard_hunk + 1}?'
            confirm_label = 'Discard'
        else:
            label = 'Discard selected file?'
            confirm_label = 'Discard'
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
        discard_cancel: pygame.Rect | None = widgets.get('discard_cancel')
        if discard_cancel is not None:
            painter.button(
                discard_cancel,
                'Cancel',
                theme.muted,
                hovered=mouse_pos is not None and discard_cancel.collidepoint(mouse_pos),
            )
        discard_confirm: pygame.Rect | None = widgets.get('discard_confirm')
        if discard_confirm is not None:
            painter.button(
                discard_confirm,
                confirm_label,
                theme.color('status_errored'),
                primary=True,
                hovered=mouse_pos is not None and discard_confirm.collidepoint(mouse_pos),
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
        display_value = buffer if input_active else changes.commit_message
        painter.wrapped_field(
            commit_input,
            display_value,
            active=input_active,
            placeholder=(
                'Drafting message…' if changes.generating_commit_message else 'Commit message (c)…'
            ),
            cursor=cursor if input_active else None,
        )
        subject_line = display_value.splitlines()[0] if display_value else ''
        if subject_line:
            subject_len = len(subject_line)
            counter_color = (
                theme.color('status_errored')
                if subject_len > 72
                else (theme.warning if subject_len > 50 else theme.muted)
            )
            counter_surf = painter.glyphs(painter.hint_font, f'{subject_len}/72', counter_color)
            painter.surface.blit(
                counter_surf,
                (
                    commit_input.right - counter_surf.get_width() - painter.scaled_pixels(5),
                    commit_input.bottom - counter_surf.get_height() - painter.scaled_pixels(3),
                ),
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
    amend_btn: pygame.Rect | None = widgets.get('commit_amend_btn')
    if amend_btn is not None:
        amend_hot = mouse_pos is not None and amend_btn.collidepoint(mouse_pos)
        painter.button(
            amend_btn,
            'Amend',
            theme.warning if changes.amend_mode else (theme.text if amend_hot else theme.muted),
            primary=changes.amend_mode,
            hovered=amend_hot,
            disabled=changes.git_busy,
        )
    submit_btn: pygame.Rect | None = widgets.get('commit_submit_btn')
    if submit_btn is not None:
        staged = changes.staged_count
        if changes.git_busy:
            label = changes.git_busy_label or 'Working…'
        elif changes.amend_mode:
            label = f'Amend ({staged})' if staged > 0 else 'Amend'
        elif staged > 0:
            label = f'Commit ({staged})'
        elif changes.items:
            label = 'Stage & Commit'
        else:
            label = 'Commit'
        can_commit = (bool(changes.items) or changes.amend_mode) and not changes.git_busy
        painter.button(
            submit_btn,
            label,
            theme.warning
            if changes.amend_mode
            else (theme.color('git_added') if staged > 0 else accent),
            primary=can_commit,
            disabled=not can_commit,
            hovered=mouse_pos is not None and submit_btn.collidepoint(mouse_pos) and can_commit,
        )
    undo_btn: pygame.Rect | None = widgets.get('commit_undo_btn')
    if undo_btn is not None:
        painter.button(
            undo_btn,
            'Undo',
            theme.warning if changes.pending_undo_commit else theme.muted,
            hovered=mouse_pos is not None and undo_btn.collidepoint(mouse_pos),
            disabled=changes.git_busy,
        )


def draw_history_list(
    painter: Painter,
    widgets: PanelWidgets,
    explorer: Explorer,
    accent: tuple[int, int, int],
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
    commits_by_sha = {commit.sha: commit for commit in commits}
    commit_rows = widgets.get('commit_rows', ())
    hovered_commit_idx = hovered_vertical_row_index(mouse_pos, [row for _sha, row in commit_rows])
    for row_idx, (sha, row_rect) in enumerate(commit_rows):
        commit = commits_by_sha.get(sha)
        if commit is None:
            continue
        is_selected = commit.sha == selected_sha
        is_hovered = row_idx == hovered_commit_idx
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
            dot_r = painter.indicator_dot_radius
            painter.indicator_dot((text_left + dot_r, row_rect.centery), theme.color('git_added'))
            text_left += dot_r * 2 + painter.scaled_pixels(5)
        elif commit.is_merge:
            merge_surf = painter.glyphs(painter.hint_font, '⎇', theme.muted)
            painter.surface.blit(
                merge_surf, (text_left, row_rect.centery - merge_surf.get_height() // 2)
            )
            text_left += merge_surf.get_width() + painter.scaled_pixels(4)

        time_surf = painter.glyphs(painter.hint_font, commit.relative_time, theme.muted)
        time_x = row_rect.right - time_surf.get_width() - painter.scaled_pixels(5)
        show_time = time_x > text_left + painter.scaled_pixels(64)
        right_edge = (
            time_x - painter.scaled_pixels(8)
            if show_time
            else row_rect.right - painter.scaled_pixels(5)
        )

        if commit.refs and right_edge - text_left >= painter.scaled_pixels(100):
            primary_ref = commit.refs[0]
            ref_label = primary_ref if len(primary_ref) <= 14 else f'{primary_ref[:13]}…'
            ref_w = min(
                painter.scaled_pixels(84),
                painter._measure_text(painter.hint_font, ref_label) + painter.scaled_pixels(8),
            )
            ref_h = painter.scaled_pixels(14)
            ref_rect = pygame.Rect(text_left, row_rect.centery - ref_h // 2, ref_w, ref_h)
            painter.box(
                ref_rect, border=accent, fill=theme.surface, radius=painter.scaled_pixels(3)
            )
            painter.clipped(ref_label, ref_rect, accent, small=True, pad=3, font=painter.hint_font)
            text_left = ref_rect.right + painter.scaled_pixels(5)

        painter.clipped(
            commit.subject,
            pygame.Rect(text_left, row_rect.top, max(10, right_edge - text_left), row_rect.height),
            theme.text if (is_selected or is_hovered) else theme.muted,
            small=True,
            pad=0,
        )
        if show_time:
            painter.surface.blit(
                time_surf, (time_x, row_rect.centery - time_surf.get_height() // 2)
            )

    load_more_rect: pygame.Rect | None = widgets.get('history_load_more')
    if load_more_rect is not None:
        lm_hot = mouse_pos is not None and load_more_rect.collidepoint(mouse_pos)
        painter.button(
            load_more_rect, 'Load more commits…', accent if lm_hot else theme.muted, hovered=lm_hot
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
            int(widgets.get('list_scroll', changes.commit_list_scroll)),
            thumb_color=theme.accent if hot else None,
            scroll_target='explore_history_list',
        )


def _draw_commit_files_bar(
    painter: Painter,
    widgets: PanelWidgets,
    explorer: Explorer,
    accent: tuple[int, int, int],
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    bar: pygame.Rect | None = widgets.get('commit_files_bar')
    if bar is None:
        return
    theme = painter.theme
    changes = explorer.git_changes
    pygame.draw.rect(painter.surface, theme.surface, bar)
    pygame.draw.line(
        painter.surface, theme.border, (bar.left, bar.bottom), (bar.right, bar.bottom), 1
    )

    if changes.active_commit_body:
        first_body_line = ' '.join(changes.active_commit_body.splitlines()).strip()
        body_rect = pygame.Rect(
            bar.left + painter.scaled_pixels(10),
            bar.top + painter.scaled_pixels(2),
            max(20, bar.width - painter.scaled_pixels(20)),
            painter.scaled_pixels(18),
        )
        painter.clipped(
            first_body_line, body_rect, theme.muted, small=True, pad=0, font=painter.hint_font
        )

    files_by_path = {entry.path: entry for entry in changes.active_commit_files}
    for file_path, chip_rect in widgets.get('commit_file_chips', ()):
        is_active = file_path == changes.selected_commit_file
        is_hot = mouse_pos is not None and chip_rect.collidepoint(mouse_pos)
        painter.box(
            chip_rect,
            border=accent if (is_active or is_hot) else theme.border,
            fill=theme.selected_row if is_active else (theme.box if is_hot else theme.background),
            radius=painter.scaled_pixels(4),
        )
        if file_path is None:
            label = f'All ({len(changes.active_commit_files)})'
            label_color = accent if is_active else (theme.text if is_hot else theme.muted)
        else:
            commit_file = files_by_path.get(file_path)
            short_name = file_path.rsplit('/', 1)[-1]
            label = short_name
            label_color = (
                theme.color(git_status_color_role(commit_file.status_code))
                if commit_file is not None
                else theme.text
            )
        painter.clipped(label, chip_rect, label_color, small=True, pad=5, font=painter.hint_font)


def _draw_word_spans(
    painter: Painter,
    diff_line: DiffLine,
    code_origin_x: int,
    row_y: int,
    line_height: int,
    clip_left: int,
    clip_right: int,
    scroll_x_pixels: int,
) -> None:
    if not diff_line.word_spans:
        return
    theme = painter.theme
    if diff_line.kind == DIFF_KIND_ADD:
        span_bg = theme.color('diff_add_word_bg')
    elif diff_line.kind == DIFF_KIND_REMOVE:
        span_bg = theme.color('diff_remove_word_bg')
    else:
        return
    for start_col, end_col in diff_line.word_spans:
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
        vis_left = max(clip_left, sx0)
        vis_right = min(clip_right, sx1)
        if vis_right > vis_left:
            pygame.draw.rect(
                painter.surface,
                span_bg,
                pygame.Rect(
                    vis_left, row_y + 1, max(2, vis_right - vis_left), max(2, line_height - 2)
                ),
                border_radius=2,
            )


def _draw_inline_hunk_actions(
    painter: Painter,
    widgets: PanelWidgets,
    hunk_ordinal: int,
    row_rect: pygame.Rect,
    *,
    is_staged: bool,
    can_stage: bool,
    accent: tuple[int, int, int],
    mouse_pos: tuple[int, int] | None = None,
) -> int:
    if not can_stage:
        return row_rect.right - painter.scaled_pixels(8)
    theme = painter.theme
    btn_h = max(14, row_rect.height - painter.scaled_pixels(2))
    btn_y = row_rect.centery - btn_h // 2
    btn_gap = painter.scaled_pixels(4)
    right_edge = row_rect.right - painter.scaled_pixels(12)

    discard_rect: pygame.Rect | None = None
    if not is_staged:
        discard_w = painter.scaled_pixels(20)
        discard_rect = pygame.Rect(right_edge - discard_w, btn_y, discard_w, btn_h)
        d_hot = mouse_pos is not None and discard_rect.collidepoint(mouse_pos)
        painter.box(
            discard_rect,
            border=theme.color('git_deleted') if d_hot else theme.border,
            fill=theme.box if d_hot else theme.surface,
            radius=painter.scaled_pixels(3),
        )
        painter.centered(
            '×', discard_rect, theme.color('git_deleted') if d_hot else theme.muted, small=True
        )
        right_edge = discard_rect.left - btn_gap

    stage_w = painter.scaled_pixels(54)
    stage_rect = pygame.Rect(right_edge - stage_w, btn_y, stage_w, btn_h)
    s_hot = mouse_pos is not None and stage_rect.collidepoint(mouse_pos)
    painter.box(
        stage_rect,
        border=accent if s_hot else theme.border,
        fill=theme.box if s_hot else theme.surface,
        radius=painter.scaled_pixels(3),
    )
    painter.centered(
        'Unstage' if is_staged else 'Stage',
        stage_rect,
        (theme.warning if is_staged else theme.color('git_added')) if s_hot else theme.text,
        small=True,
    )
    widgets['inline_hunk_buttons'].append((hunk_ordinal, stage_rect, discard_rect))
    return stage_rect.left - painter.scaled_pixels(8)


def _draw_side_by_side_diff(
    painter: Painter,
    widgets: PanelWidgets,
    explorer: Explorer,
    parsed_diff: ParsedDiff,
    language: str,
    accent: tuple[int, int, int],
    *,
    is_history: bool,
    can_stage_hunks: bool,
    is_staged_scope: bool,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    theme = painter.theme
    changes = explorer.git_changes
    viewer_body: pygame.Rect = widgets['viewer_body']
    rows = build_side_by_side_rows(parsed_diff)
    total_rows = len(rows)
    if total_rows == 0:
        painter.centered('No textual diff lines to display', viewer_body, theme.muted, small=True)
        return

    line_height = code_line_height(painter)
    scroll = changes.diff_scroll_offset
    first_row = int(scroll)
    visible_rows = viewer_body.height // max(line_height, 1) + 2
    frac_offset = int((scroll - first_row) * line_height)
    diff_top_pad = painter.scaled_pixels(6)

    half_width = max(40, (viewer_body.width - 1) // 2)
    left_pane = pygame.Rect(viewer_body.left, viewer_body.top, half_width, viewer_body.height)
    right_pane = pygame.Rect(
        left_pane.right + 1,
        viewer_body.top,
        max(40, viewer_body.right - left_pane.right - 1),
        viewer_body.height,
    )
    gutter_w = painter.scaled_pixels(46)
    left_gutter = pygame.Rect(left_pane.left, left_pane.top, gutter_w, left_pane.height)
    left_code = pygame.Rect(
        left_gutter.right + 1,
        left_pane.top,
        max(10, left_pane.right - left_gutter.right - 1),
        left_pane.height,
    )
    right_gutter = pygame.Rect(right_pane.left, right_pane.top, gutter_w, right_pane.height)
    right_code = pygame.Rect(
        right_gutter.right + 1,
        right_pane.top,
        max(10, right_pane.right - right_gutter.right - 1),
        right_pane.height,
    )

    pygame.draw.rect(painter.surface, theme.surface, left_gutter)
    pygame.draw.rect(painter.surface, theme.surface, right_gutter)
    pygame.draw.line(
        painter.surface,
        theme.border,
        (left_gutter.right, viewer_body.top),
        (left_gutter.right, viewer_body.bottom),
        1,
    )
    pygame.draw.line(
        painter.surface,
        theme.border_strong,
        (left_pane.right, viewer_body.top),
        (left_pane.right, viewer_body.bottom),
        1,
    )
    pygame.draw.line(
        painter.surface,
        theme.border,
        (right_gutter.right, viewer_body.top),
        (right_gutter.right, viewer_body.bottom),
        1,
    )

    space_width = painter.space_width(painter.code_font)
    code_pad = painter.scaled_pixels(6)
    scroll_x_pixels = round(max(0.0, changes.diff_horizontal_scroll_offset) * space_width)

    previous_clip = painter.surface.get_clip()
    painter.surface.set_clip(viewer_body)
    try:
        for row_offset in range(visible_rows):
            row_index = first_row + row_offset
            if row_index >= total_rows:
                break
            side_row = rows[row_index]
            row_y = viewer_body.top + diff_top_pad + row_offset * line_height - frac_offset
            full_row = pygame.Rect(viewer_body.left, row_y, viewer_body.width, line_height)
            text_y_center = row_y + line_height // 2

            if side_row.is_hunk and side_row.left is not None:
                pygame.draw.rect(painter.surface, theme.color('diff_hunk_bg'), full_row)
                pygame.draw.line(
                    painter.surface,
                    theme.border,
                    (viewer_body.left, row_y),
                    (viewer_body.right, row_y),
                    1,
                )
                text_right = _draw_inline_hunk_actions(
                    painter,
                    widgets,
                    side_row.hunk_ordinal or 0,
                    full_row,
                    is_staged=is_staged_scope,
                    can_stage=can_stage_hunks and not is_history,
                    accent=accent,
                    mouse_pos=mouse_pos,
                )
                painter.clipped(
                    side_row.left.text,
                    pygame.Rect(
                        viewer_body.left + painter.scaled_pixels(8),
                        row_y,
                        max(10, text_right - viewer_body.left - painter.scaled_pixels(8)),
                        line_height,
                    ),
                    accent,
                    small=True,
                    pad=0,
                )
                continue

            if side_row.is_meta and side_row.left is not None:
                if side_row.left.kind == DIFF_KIND_FILE:
                    pygame.draw.rect(painter.surface, theme.surface, full_row)
                    pygame.draw.line(
                        painter.surface,
                        theme.border,
                        (viewer_body.left, row_y),
                        (viewer_body.right, row_y),
                        1,
                    )
                    painter.clipped(
                        side_row.left.text,
                        pygame.Rect(
                            viewer_body.left + painter.scaled_pixels(10),
                            row_y,
                            max(10, viewer_body.width - painter.scaled_pixels(20)),
                            line_height,
                        ),
                        theme.text,
                        small=True,
                        pad=0,
                        font=painter.small_bold_font,
                    )
                else:
                    painter.clipped(
                        side_row.left.text,
                        pygame.Rect(
                            viewer_body.left + painter.scaled_pixels(10),
                            row_y,
                            max(10, viewer_body.width - painter.scaled_pixels(20)),
                            line_height,
                        ),
                        theme.muted,
                        small=True,
                        pad=0,
                    )
                continue

            for side_line, s_gutter, s_code, is_left_side in (
                (side_row.left, left_gutter, left_code, True),
                (side_row.right, right_gutter, right_code, False),
            ):
                g_row = pygame.Rect(s_gutter.left, row_y, s_gutter.width, line_height)
                c_row = pygame.Rect(s_code.left, row_y, s_code.width, line_height)
                if side_line is None:
                    pygame.draw.rect(painter.surface, theme.surface, c_row)
                    continue
                if side_line.kind == DIFF_KIND_REMOVE:
                    pygame.draw.rect(painter.surface, theme.color('diff_remove_gutter'), g_row)
                    pygame.draw.rect(painter.surface, theme.color('diff_remove_bg'), c_row)
                elif side_line.kind == DIFF_KIND_ADD:
                    pygame.draw.rect(painter.surface, theme.color('diff_add_gutter'), g_row)
                    pygame.draw.rect(painter.surface, theme.color('diff_add_bg'), c_row)

                line_no = side_line.old_line if is_left_side else side_line.new_line
                if line_no is not None:
                    num_color = (
                        theme.color('git_deleted')
                        if side_line.kind == DIFF_KIND_REMOVE
                        else (
                            theme.color('git_added')
                            if side_line.kind == DIFF_KIND_ADD
                            else theme.color('code_line_number')
                        )
                    )
                    num_surf = painter.glyphs(painter.code_font, str(line_no), num_color)
                    painter.surface.blit(
                        num_surf,
                        (
                            s_gutter.right - painter.scaled_pixels(6) - num_surf.get_width(),
                            text_y_center - num_surf.get_height() // 2,
                        ),
                    )

                origin_x = s_code.left + code_pad
                view_w = max(1, s_code.width - 2 * code_pad)
                _draw_word_spans(
                    painter,
                    side_line,
                    origin_x,
                    row_y,
                    line_height,
                    s_code.left,
                    s_code.right,
                    scroll_x_pixels,
                )
                draw_code_line(
                    painter,
                    side_line.text,
                    language,
                    pygame.Rect(origin_x, row_y, view_w, line_height),
                    space_width=space_width,
                    scroll_x_pixels=scroll_x_pixels,
                )
    finally:
        painter.surface.set_clip(previous_clip)

    if total_rows > 0 and viewer_body.height > 20:
        visible_ratio = min(1.0, (viewer_body.height / max(line_height, 1)) / max(total_rows, 1))
        if visible_ratio < 1.0:
            bar_height = max(painter.scaled_pixels(22), int(viewer_body.height * visible_ratio))
            max_scroll = max(1.0, total_rows - 1)
            bar_y = viewer_body.top + int(
                (viewer_body.height - bar_height) * min(1.0, scroll / max_scroll)
            )
            bar_width = painter.scaled_pixels(4)
            v_track = pygame.Rect(
                viewer_body.right - bar_width - 3, viewer_body.top, bar_width, viewer_body.height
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
    widgets['inline_hunk_buttons'] = []

    viewer_header: pygame.Rect = widgets['viewer_header']
    viewer_body: pygame.Rect = widgets['viewer_body']
    gutter: pygame.Rect = widgets['gutter']
    code_area: pygame.Rect = widgets['code_area']

    draw_detail_header(painter, viewer_header, focused=(explorer.focus_area == 'viewer'))

    right_bound = draw_change_header_controls(
        painter, widgets, explorer, accent, mouse_pos=mouse_pos
    )

    parsed_diff = changes.displayed_history_diff() if is_history else changes.active_diff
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
    has_selection = (
        selected_commit is not None
        if is_history
        else (selected is not None or changes.previewed_stash_ref is not None)
    )
    needs_horizontal_bar = (
        not changes.diff_side_by_side
        and has_selection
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
        or (not is_history and has_selection and not parsed_diff.is_binary)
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
        sha_width = painter._measure_text(painter.small_font, sha_label) + painter.scaled_pixels(12)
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
            painter._measure_text(painter.small_font, text) + painter.scaled_pixels(6)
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
    elif changes.previewed_stash_ref is not None:
        painter.clipped(
            f'Stash preview · {changes.previewed_stash_ref}',
            pygame.Rect(
                viewer_header.left + painter.scaled_pixels(10),
                viewer_header.top,
                max(20, right_bound - viewer_header.left - painter.scaled_pixels(16)),
                viewer_header.height,
            ),
            theme.warning,
            small=True,
            pad=0,
        )
    elif selected is not None:
        hunk_index, hunk_total = changes.current_hunk_position()
        meta_parts = []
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
        scope_width = painter._measure_text(
            painter.small_font, scope_label
        ) + painter.scaled_pixels(12)
        scope_height = painter.scaled_pixels(18)
        scope_rect = pygame.Rect(
            cursor_x, viewer_header.centery - scope_height // 2, scope_width, scope_height
        )
        if scope_rect.right < right_bound - painter.scaled_pixels(40):
            painter.pill(scope_rect, scope_label, scope_color, filled=False)
            cursor_x = scope_rect.right + painter.scaled_pixels(8)

        stat_parts = []
        if parsed_diff.additions > 0:
            stat_parts.append((f'+{parsed_diff.additions}', theme.color('git_added')))
        if parsed_diff.deletions > 0:
            stat_parts.append((f'-{parsed_diff.deletions}', theme.color('git_deleted')))
        stat_width = sum(
            painter._measure_text(painter.small_font, text) + painter.scaled_pixels(6)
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

    if is_history:
        _draw_commit_files_bar(painter, widgets, explorer, accent, mouse_pos=mouse_pos)

    if not changes.is_git_repo:
        init_btn: pygame.Rect | None = widgets.get('git_init_btn')
        msg_rect = pygame.Rect(
            viewer_body.left,
            viewer_body.centery - painter.scaled_pixels(16),
            viewer_body.width,
            painter.scaled_pixels(24),
        )
        painter.centered(
            'Initialize git in this project to inspect changes', msg_rect, theme.muted, small=True
        )
        if init_btn is not None:
            painter.button(
                init_btn,
                'Initialize Git Repository',
                accent,
                primary=True,
                hovered=mouse_pos is not None and init_btn.collidepoint(mouse_pos),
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
    elif not has_selection:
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
            view_key = painter.hint_key('git_toggle_view')
            view_msg = (
                f'Press {view_key} or click File to preview image'
                if view_key
                else 'Click File to preview image'
            )
            painter.centered(view_msg, hint_rect, theme.muted, small=True)
            return
        painter.centered(
            f'Binary file changed: {selected.name}', viewer_body, theme.muted, small=False
        )
        return

    if total_lines == 0:
        painter.centered('No textual diff lines to display', viewer_body, theme.muted, small=True)
        return

    active_language = (
        changes.active_commit_file_language
        if (is_history and changes.selected_commit_file is not None)
        else ('text' if is_history else changes.diff_language)
    )
    can_stage_hunks = (
        not is_history
        and changes.previewed_stash_ref is None
        and selected is not None
        and selected.scope != CHANGE_SCOPE_UNTRACKED
    )
    is_staged_scope = selected is not None and selected.scope == CHANGE_SCOPE_STAGED

    if changes.diff_side_by_side:
        _draw_side_by_side_diff(
            painter,
            widgets,
            explorer,
            parsed_diff,
            active_language,
            accent,
            is_history=is_history,
            can_stage_hunks=can_stage_hunks,
            is_staged_scope=is_staged_scope,
            mouse_pos=mouse_pos,
        )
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
    hunk_ordinal_by_line = {
        hunk_line: ordinal for ordinal, hunk_line in enumerate(parsed_diff.hunk_indices)
    }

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
            elif diff_line.kind == DIFF_KIND_FILE:
                pygame.draw.rect(painter.surface, theme.surface, gutter_row)
                pygame.draw.rect(painter.surface, theme.surface, code_row)
                pygame.draw.line(
                    painter.surface,
                    theme.border_strong,
                    (viewer_body.left, row_y),
                    (viewer_body.right, row_y),
                    1,
                )

            if diff_selection is not None and not diff_selection.is_empty:
                if diff_selection.line_mode:
                    low_line, high_line = diff_selection.line_range
                    if low_line <= line_index <= high_line:
                        pygame.draw.rect(painter.surface, theme.text_selection, code_row)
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
                                theme.text_selection,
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
                hunk_ordinal = hunk_ordinal_by_line.get(line_index, 0)
                text_right = _draw_inline_hunk_actions(
                    painter,
                    widgets,
                    hunk_ordinal,
                    code_row,
                    is_staged=is_staged_scope,
                    can_stage=can_stage_hunks,
                    accent=accent,
                    mouse_pos=mouse_pos,
                )
                hunk_rect = pygame.Rect(
                    code_origin_x, row_y, max(10, text_right - code_origin_x), line_height
                )
                painter.clipped(diff_line.text, hunk_rect, accent, small=True, pad=0)
                continue

            if diff_line.kind == DIFF_KIND_FILE:
                file_rect = pygame.Rect(code_origin_x, row_y, code_viewport_width, line_height)
                painter.clipped(
                    diff_line.text,
                    file_rect,
                    theme.text,
                    small=True,
                    pad=0,
                    font=painter.small_bold_font,
                )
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

            _draw_word_spans(
                painter,
                diff_line,
                code_origin_x,
                row_y,
                line_height,
                code_area.left,
                code_area.right,
                scroll_x_pixels,
            )

            line_rect = pygame.Rect(code_origin_x, row_y, code_viewport_width, line_height)
            draw_code_line(
                painter,
                diff_line.text,
                active_language,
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
