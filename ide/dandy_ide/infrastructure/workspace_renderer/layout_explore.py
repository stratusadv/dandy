import pygame

from dandy_ide.domain.explorer import (
    CHANGE_SCOPE_STAGED,
    CHANGE_SCOPE_UNTRACKED,
    Explorer,
    GitChangeItem,
)
from dandy_ide.domain.workspace import PanelViewState
from dandy_ide.infrastructure.workspace_renderer.geometry import PanelWidgets
from dandy_ide.infrastructure.workspace_renderer.metrics import Metrics

EXPLORE_ROW_HEIGHT = 20
EXPLORE_ROW_GAP = 1
PANEL_LIST_PADDING = 6
PANEL_LIST_TOP_PADDING = PANEL_LIST_PADDING


def _compact_widgets(
    panel_rect: pygame.Rect, view_state: PanelViewState, explorer: Explorer, metrics: Metrics
) -> PanelWidgets:
    pad_x = min(metrics.scaled_pixels(PANEL_LIST_PADDING), max(0, panel_rect.width // 2))
    pad_y = min(metrics.scaled_pixels(PANEL_LIST_PADDING), max(0, panel_rect.height // 2))
    inner_left = panel_rect.left + pad_x
    inner_width = max(0, panel_rect.width - 2 * pad_x)

    compact_changes_footer: pygame.Rect | None = None
    footer_height = metrics.panel_footer_height
    footer_top = panel_rect.bottom - footer_height
    if footer_top - 1 >= panel_rect.top + pad_y:
        compact_changes_footer = pygame.Rect(
            panel_rect.left, footer_top, panel_rect.width, footer_height
        )

    list_bottom = (
        compact_changes_footer.top - 1 - pad_y
        if compact_changes_footer is not None
        else panel_rect.bottom - pad_y
    )
    list_top = min(list_bottom, panel_rect.top + pad_y)
    list_height = max(0, list_bottom - list_top)
    compact_recent_area = pygame.Rect(inner_left, list_top, inner_width, list_height)

    row_height = metrics.scaled_pixels(EXPLORE_ROW_HEIGHT)
    row_gap = metrics.scaled_pixels(EXPLORE_ROW_GAP)
    row_step = row_height + row_gap
    compact_recent_capacity = (
        0 if list_height < row_height else 1 + (list_height - row_height) // row_step
    )

    if explorer.is_changes_mode:
        identifiers = tuple(item.key for item in explorer.git_changes.recent_items())
        raw_scroll = explorer.recent_changes_scroll
    else:
        identifiers = explorer.recent_files
        raw_scroll = explorer.recent_files_scroll

    is_scrollable = compact_recent_capacity > 0 and len(identifiers) > compact_recent_capacity
    max_scroll = (
        max(0, len(identifiers) - compact_recent_capacity) if compact_recent_capacity > 0 else 0
    )
    effective_scroll = max(0, min(raw_scroll, max_scroll))
    scrollbar_reserve = metrics.scaled_pixels(5) if is_scrollable else 0
    row_width = max(0, inner_width - scrollbar_reserve)

    compact_recent_rows: list[tuple[str, pygame.Rect]] = []
    cursor_y = compact_recent_area.top
    for identifier in identifiers[effective_scroll : effective_scroll + compact_recent_capacity]:
        if cursor_y + row_height > compact_recent_area.bottom:
            break
        compact_recent_rows.append(
            (identifier, pygame.Rect(inner_left, cursor_y, row_width, row_height))
        )
        cursor_y += row_step

    return {
        'view_state': view_state,
        'compact_recent_mode': explorer.mode,
        'compact_recent_area': compact_recent_area,
        'compact_recent_rows': compact_recent_rows,
        'compact_recent_capacity': compact_recent_capacity,
        'compact_recent_scroll': effective_scroll,
        'compact_changes_footer': compact_changes_footer,
    }


def widgets(
    panel_rect: pygame.Rect,
    view_state: PanelViewState,
    explorer: Explorer,
    metrics: Metrics,
    *,
    header_rect: pygame.Rect | None = None,
) -> PanelWidgets:
    if view_state != PanelViewState.FULL:
        return _compact_widgets(panel_rect, view_state, explorer, metrics)

    pad = metrics.scaled_pixels(PANEL_LIST_PADDING)
    gap = metrics.gap
    scaled_tree_width = metrics.scaled_pixels(explorer.tree_width)
    max_tree = max(metrics.scaled_pixels(160), panel_rect.width - metrics.scaled_pixels(220))
    tree_w = max(metrics.scaled_pixels(150), min(scaled_tree_width, max_tree))

    tree_pane = pygame.Rect(panel_rect.left, panel_rect.top, tree_w, panel_rect.height)
    splitter = pygame.Rect(
        tree_pane.right - metrics.splitter_hit_width // 2,
        panel_rect.top,
        metrics.splitter_hit_width,
        panel_rect.height,
    )
    viewer_pane = pygame.Rect(
        tree_pane.right + 1,
        panel_rect.top,
        max(0, panel_rect.right - tree_pane.right - 1),
        panel_rect.height,
    )

    mode_height = metrics.scaled_pixels(26)
    mode_total_width = max(40, tree_pane.width - 2 * pad)
    mode_top = tree_pane.top + pad
    mode_history: pygame.Rect | None = None
    if explorer.git_changes.is_git_repo and header_rect is not None:
        cell_width = header_rect.height
        if header_rect.width >= cell_width * 2:
            mode_history = pygame.Rect(
                header_rect.right - cell_width, header_rect.top, cell_width, header_rect.height
            )
    mode_switch = pygame.Rect(tree_pane.left + pad, mode_top, mode_total_width, mode_height)
    files_width = max(36, round(mode_total_width * 0.42))
    mode_files = pygame.Rect(mode_switch.left, mode_switch.top, files_width, mode_switch.height)
    mode_changes = pygame.Rect(
        mode_files.right,
        mode_switch.top,
        max(36, mode_switch.right - mode_files.right),
        mode_switch.height,
    )

    search_rect = pygame.Rect(
        tree_pane.left + pad,
        mode_switch.bottom + gap,
        max(40, tree_pane.width - 2 * pad),
        metrics.input_height,
    )

    commit_panel: pygame.Rect | None = None
    commit_input: pygame.Rect | None = None
    commit_ai_btn: pygame.Rect | None = None
    commit_submit_btn: pygame.Rect | None = None
    commit_undo_btn: pygame.Rect | None = None
    discard_banner: pygame.Rect | None = None
    discard_confirm: pygame.Rect | None = None
    discard_cancel: pygame.Rect | None = None

    list_bottom = tree_pane.bottom - pad
    if explorer.is_changes_mode and explorer.git_changes.is_git_repo:
        commit_btn_h = metrics.scaled_pixels(26)
        commit_input_h = metrics.input_height
        commit_inner_gap = metrics.scaled_pixels(6)
        commit_h = commit_input_h + commit_inner_gap + commit_btn_h + metrics.scaled_pixels(8)
        if list_bottom - commit_h >= search_rect.bottom + gap + metrics.scaled_pixels(48):
            commit_top = list_bottom - commit_h
            commit_panel = pygame.Rect(
                tree_pane.left + pad, commit_top, max(40, tree_pane.width - 2 * pad), commit_h
            )
            commit_input = pygame.Rect(
                commit_panel.left,
                commit_panel.top + metrics.scaled_pixels(8),
                commit_panel.width,
                commit_input_h,
            )
            btn_y = commit_input.bottom + commit_inner_gap
            btn_gap = metrics.scaled_pixels(5)
            ai_w = metrics.scaled_pixels(28)
            commit_ai_btn = pygame.Rect(commit_panel.left, btn_y, ai_w, commit_btn_h)
            undo_w = 0
            if (
                explorer.git_changes.ahead_behind.ahead > 0
                and commit_panel.width >= metrics.scaled_pixels(180)
            ):
                undo_w = metrics.scaled_pixels(46)
                commit_undo_btn = pygame.Rect(
                    commit_panel.right - undo_w, btn_y, undo_w, commit_btn_h
                )
            submit_left = commit_ai_btn.right + btn_gap
            submit_right = (
                commit_undo_btn.left - btn_gap
                if commit_undo_btn is not None
                else commit_panel.right
            )
            commit_submit_btn = pygame.Rect(
                submit_left, btn_y, max(40, submit_right - submit_left), commit_btn_h
            )
            list_bottom = commit_panel.top - gap

        if (
            explorer.git_changes.pending_discard_key is not None
            or explorer.git_changes.pending_discard_hunk is not None
        ):
            banner_h = metrics.scaled_pixels(52)
            if list_bottom - banner_h >= search_rect.bottom + gap + metrics.scaled_pixels(28):
                banner_top = list_bottom - banner_h
                discard_banner = pygame.Rect(
                    tree_pane.left + pad, banner_top, max(40, tree_pane.width - 2 * pad), banner_h
                )
                b_pad = metrics.scaled_pixels(6)
                b_h = metrics.scaled_pixels(22)
                b_y = discard_banner.bottom - b_pad - b_h
                b_gap = metrics.scaled_pixels(6)
                b_inner = max(20, discard_banner.width - 2 * b_pad)
                c_w = max(metrics.scaled_pixels(48), (b_inner - b_gap) // 2)
                discard_cancel = pygame.Rect(discard_banner.left + b_pad, b_y, c_w, b_h)
                discard_confirm = pygame.Rect(
                    discard_cancel.right + b_gap,
                    b_y,
                    max(metrics.scaled_pixels(48), b_inner - b_gap - c_w),
                    b_h,
                )
                list_bottom = discard_banner.top - gap

    tree_list_rect = pygame.Rect(
        tree_pane.left + pad,
        search_rect.bottom + gap,
        max(40, tree_pane.width - 2 * pad),
        max(0, list_bottom - search_rect.bottom - gap),
    )

    tree_rows: list[tuple[str, bool, pygame.Rect]] = []
    change_rows: list[tuple[str, str, pygame.Rect]] = []
    section_actions: list[tuple[str, pygame.Rect]] = []
    commit_rows: list[tuple[str, pygame.Rect]] = []
    if explorer.is_history_mode:
        row_h = metrics.scaled_pixels(EXPLORE_ROW_HEIGHT)
        row_gap = metrics.scaled_pixels(EXPLORE_ROW_GAP)
        commits = explorer.git_changes.filtered_commits()
        cursor_y = tree_list_rect.top
        for commit in commits[explorer.git_changes.commit_list_scroll :]:
            if cursor_y + row_h > tree_list_rect.bottom:
                break
            commit_rows.append(
                (
                    commit.sha,
                    pygame.Rect(tree_list_rect.left, cursor_y, tree_list_rect.width, row_h),
                )
            )
            cursor_y += row_h + row_gap
    elif explorer.is_changes_mode:
        section_height = metrics.scaled_pixels(EXPLORE_ROW_HEIGHT)
        item_height = metrics.scaled_pixels(EXPLORE_ROW_HEIGHT)
        row_gap = metrics.scaled_pixels(EXPLORE_ROW_GAP)
        visible_changes = explorer.git_changes.visible_rows()
        cursor_y = tree_list_rect.top
        for offset_index, (row_kind, payload) in enumerate(
            visible_changes[explorer.git_changes.list_scroll :]
        ):
            if row_kind == 'section' and offset_index > 0:
                cursor_y += metrics.scaled_pixels(4)
            row_height = section_height if row_kind == 'section' else item_height
            if cursor_y + row_height > tree_list_rect.bottom:
                break
            identifier = payload.key if isinstance(payload, GitChangeItem) else str(payload)
            row_rect = pygame.Rect(tree_list_rect.left, cursor_y, tree_list_rect.width, row_height)
            change_rows.append((row_kind, identifier, row_rect))
            if row_kind == 'section':
                act_size = metrics.scaled_pixels(18)
                action_kind = 'unstage_all' if str(payload).startswith('STAGED') else 'stage_all'
                section_actions.append(
                    (
                        action_kind,
                        pygame.Rect(
                            row_rect.right - act_size - metrics.scaled_pixels(2),
                            row_rect.centery - act_size // 2,
                            act_size,
                            act_size,
                        ),
                    )
                )
            cursor_y += row_height + row_gap
    else:
        row_h = metrics.scaled_pixels(EXPLORE_ROW_HEIGHT)
        row_gap = metrics.scaled_pixels(EXPLORE_ROW_GAP)
        visible = explorer.visible_rows()
        y = tree_list_rect.top
        for node, _depth in visible[explorer.tree_scroll :]:
            if y + row_h > tree_list_rect.bottom:
                break
            tree_rows.append(
                (
                    node.path,
                    node.is_dir,
                    pygame.Rect(tree_list_rect.left, y, tree_list_rect.width, row_h),
                )
            )
            y += row_h + row_gap

    viewer_header = pygame.Rect(
        viewer_pane.left, viewer_pane.top, viewer_pane.width, metrics.detail_header_height
    )

    diff_view_toggle: pygame.Rect | None = None
    prev_hunk: pygame.Rect | None = None
    next_hunk: pygame.Rect | None = None
    stage_hunk: pygame.Rect | None = None
    discard_hunk: pygame.Rect | None = None
    conflict_ours: pygame.Rect | None = None
    conflict_theirs: pygame.Rect | None = None
    conflict_resolved: pygame.Rect | None = None
    button_height = metrics.scaled_pixels(22)
    button_y = viewer_header.centery - button_height // 2
    right_edge = viewer_header.right - metrics.scaled_pixels(8)
    selected_change = explorer.git_changes.selected_item() if explorer.is_changes_mode else None
    if selected_change is not None:
        toggle_width = metrics.scaled_pixels(54)
        if viewer_header.width > toggle_width + metrics.scaled_pixels(90):
            diff_view_toggle = pygame.Rect(
                right_edge - toggle_width, button_y, toggle_width, button_height
            )
            right_edge = diff_view_toggle.left - metrics.scaled_pixels(6)
            if selected_change.status_code == 'U' and viewer_header.width > metrics.scaled_pixels(
                300
            ):
                res_w = metrics.scaled_pixels(62)
                side_w = metrics.scaled_pixels(48)
                c_gap = metrics.scaled_pixels(4)
                conflict_resolved = pygame.Rect(right_edge - res_w, button_y, res_w, button_height)
                conflict_theirs = pygame.Rect(
                    conflict_resolved.left - c_gap - side_w, button_y, side_w, button_height
                )
                conflict_ours = pygame.Rect(
                    conflict_theirs.left - c_gap - side_w, button_y, side_w, button_height
                )
                right_edge = conflict_ours.left - metrics.scaled_pixels(6)
            elif (
                explorer.is_showing_diff
                and len(explorer.git_changes.active_diff.hunk_indices) > 0
                and viewer_header.width > metrics.scaled_pixels(240)
            ):
                step_size = metrics.scaled_pixels(22)
                step_gap = metrics.scaled_pixels(4)
                next_hunk = pygame.Rect(right_edge - step_size, button_y, step_size, button_height)
                prev_hunk = pygame.Rect(
                    next_hunk.left - step_gap - step_size, button_y, step_size, button_height
                )
                right_edge = prev_hunk.left - metrics.scaled_pixels(6)
                if (
                    selected_change.scope != CHANGE_SCOPE_UNTRACKED
                    and viewer_header.width > metrics.scaled_pixels(360)
                ):
                    if selected_change.scope != CHANGE_SCOPE_STAGED:
                        discard_hunk = pygame.Rect(
                            right_edge - step_size, button_y, step_size, button_height
                        )
                        right_edge = discard_hunk.left - step_gap
                    stage_w = metrics.scaled_pixels(54)
                    stage_hunk = pygame.Rect(right_edge - stage_w, button_y, stage_w, button_height)
                    right_edge = stage_hunk.left - metrics.scaled_pixels(6)

    image_zoom_in: pygame.Rect | None = None
    image_zoom_reset: pygame.Rect | None = None
    image_zoom_out: pygame.Rect | None = None
    image_backdrop: pygame.Rect | None = None
    image_source_toggle: pygame.Rect | None = None
    if explorer.image_preview is not None and not explorer.is_showing_diff:
        min_title_reserve = metrics.scaled_pixels(90)
        if explorer.is_previewing_image:
            step_size = metrics.scaled_pixels(22)
            reset_width = metrics.scaled_pixels(48)
            control_gap = metrics.scaled_pixels(4)
            zoom_group_width = step_size * 2 + reset_width + control_gap * 2
            if right_edge - viewer_header.left > zoom_group_width + min_title_reserve:
                image_zoom_in = pygame.Rect(
                    right_edge - step_size, button_y, step_size, button_height
                )
                image_zoom_reset = pygame.Rect(
                    image_zoom_in.left - control_gap - reset_width,
                    button_y,
                    reset_width,
                    button_height,
                )
                image_zoom_out = pygame.Rect(
                    image_zoom_reset.left - control_gap - step_size,
                    button_y,
                    step_size,
                    button_height,
                )
                right_edge = image_zoom_out.left - metrics.scaled_pixels(6)
            backdrop_width = metrics.scaled_pixels(50)
            if right_edge - viewer_header.left > backdrop_width + min_title_reserve:
                image_backdrop = pygame.Rect(
                    right_edge - backdrop_width, button_y, backdrop_width, button_height
                )
                right_edge = image_backdrop.left - metrics.scaled_pixels(6)
        if explorer.image_preview.has_source:
            source_width = metrics.scaled_pixels(62)
            if right_edge - viewer_header.left > source_width + min_title_reserve:
                image_source_toggle = pygame.Rect(
                    right_edge - source_width, button_y, source_width, button_height
                )
                right_edge = image_source_toggle.left - metrics.scaled_pixels(6)

    edit_toggle: pygame.Rect | None = None
    edit_save: pygame.Rect | None = None
    edit_done: pygame.Rect | None = None
    if not explorer.is_showing_diff and explorer.can_edit_viewer():
        min_title_reserve = metrics.scaled_pixels(90)
        if explorer.is_editing:
            done_w = metrics.scaled_pixels(48)
            save_w = metrics.scaled_pixels(50)
            e_gap = metrics.scaled_pixels(4)
            if right_edge - viewer_header.left > done_w + save_w + e_gap + min_title_reserve:
                edit_done = pygame.Rect(right_edge - done_w, button_y, done_w, button_height)
                edit_save = pygame.Rect(
                    edit_done.left - e_gap - save_w, button_y, save_w, button_height
                )
                right_edge = edit_save.left - metrics.scaled_pixels(6)
        else:
            edit_w = metrics.scaled_pixels(22)
            if right_edge - viewer_header.left > edit_w + min_title_reserve:
                edit_toggle = pygame.Rect(right_edge - edit_w, button_y, edit_w, button_height)
                right_edge = edit_toggle.left - metrics.scaled_pixels(6)

    viewer_body_top = viewer_header.bottom + 1
    conflict_bar: pygame.Rect | None = None
    conflict_reload: pygame.Rect | None = None
    conflict_keep: pygame.Rect | None = None
    unsaved_bar: pygame.Rect | None = None
    unsaved_save: pygame.Rect | None = None
    unsaved_discard: pygame.Rect | None = None
    unsaved_cancel: pygame.Rect | None = None
    if (
        not explorer.is_showing_diff
        and not explorer.is_previewing_image
        and (explorer.external_conflict or explorer.pending_unsaved_action is not None)
        and viewer_pane.height > metrics.detail_header_height + metrics.scaled_pixels(80)
    ):
        bar_h = metrics.scaled_pixels(34)
        bar_pad_x = metrics.scaled_pixels(8)
        bar_btn_h = metrics.scaled_pixels(22)
        bar_gap = metrics.scaled_pixels(5)
        guard_rect = pygame.Rect(viewer_pane.left, viewer_body_top, viewer_pane.width, bar_h)
        guard_btn_y = guard_rect.centery - bar_btn_h // 2
        if explorer.external_conflict:
            conflict_bar = guard_rect
            keep_w = metrics.scaled_pixels(84)
            reload_w = metrics.scaled_pixels(64)
            conflict_keep = pygame.Rect(
                guard_rect.right - bar_pad_x - keep_w, guard_btn_y, keep_w, bar_btn_h
            )
            conflict_reload = pygame.Rect(
                conflict_keep.left - bar_gap - reload_w, guard_btn_y, reload_w, bar_btn_h
            )
        else:
            unsaved_bar = guard_rect
            cancel_w = metrics.scaled_pixels(58)
            discard_w = metrics.scaled_pixels(64)
            save_w = metrics.scaled_pixels(54)
            unsaved_cancel = pygame.Rect(
                guard_rect.right - bar_pad_x - cancel_w, guard_btn_y, cancel_w, bar_btn_h
            )
            unsaved_discard = pygame.Rect(
                unsaved_cancel.left - bar_gap - discard_w, guard_btn_y, discard_w, bar_btn_h
            )
            unsaved_save = pygame.Rect(
                unsaved_discard.left - bar_gap - save_w, guard_btn_y, save_w, bar_btn_h
            )
        viewer_body_top = guard_rect.bottom + 1
    find_bar: pygame.Rect | None = None
    find_input: pygame.Rect | None = None
    find_case: pygame.Rect | None = None
    find_prev: pygame.Rect | None = None
    find_next: pygame.Rect | None = None
    find_close: pygame.Rect | None = None
    goto_bar: pygame.Rect | None = None
    goto_input: pygame.Rect | None = None
    goto_submit: pygame.Rect | None = None
    goto_close: pygame.Rect | None = None
    if (
        not explorer.is_showing_diff
        and not explorer.is_previewing_image
        and (explorer.in_file_search.open or explorer.goto_line.open)
        and viewer_pane.height > metrics.detail_header_height + metrics.scaled_pixels(80)
    ):
        bar_h = metrics.scaled_pixels(34)
        bar_pad_x = metrics.scaled_pixels(8)
        bar_btn_h = metrics.scaled_pixels(22)
        bar_gap = metrics.scaled_pixels(4)
        bar_rect = pygame.Rect(viewer_pane.left, viewer_body_top, viewer_pane.width, bar_h)
        bar_btn_y = bar_rect.centery - bar_btn_h // 2
        if explorer.in_file_search.open:
            find_bar = bar_rect
            close_w = metrics.scaled_pixels(22)
            step_w = metrics.scaled_pixels(22)
            case_w = metrics.scaled_pixels(28)
            count_w = metrics.scaled_pixels(52)
            find_close = pygame.Rect(
                bar_rect.right - bar_pad_x - close_w, bar_btn_y, close_w, bar_btn_h
            )
            find_next = pygame.Rect(
                find_close.left - bar_gap - step_w, bar_btn_y, step_w, bar_btn_h
            )
            find_prev = pygame.Rect(find_next.left - bar_gap - step_w, bar_btn_y, step_w, bar_btn_h)
            find_case = pygame.Rect(find_prev.left - bar_gap - case_w, bar_btn_y, case_w, bar_btn_h)
            input_right = find_case.left - bar_gap - count_w
            find_input = pygame.Rect(
                bar_rect.left + bar_pad_x,
                bar_rect.top + metrics.scaled_pixels(4),
                max(60, input_right - (bar_rect.left + bar_pad_x)),
                max(18, bar_rect.height - metrics.scaled_pixels(8)),
            )
        else:
            goto_bar = bar_rect
            close_w = metrics.scaled_pixels(22)
            go_w = metrics.scaled_pixels(40)
            goto_close = pygame.Rect(
                bar_rect.right - bar_pad_x - close_w, bar_btn_y, close_w, bar_btn_h
            )
            goto_submit = pygame.Rect(goto_close.left - bar_gap - go_w, bar_btn_y, go_w, bar_btn_h)
            goto_input = pygame.Rect(
                bar_rect.left + bar_pad_x,
                bar_rect.top + metrics.scaled_pixels(4),
                max(60, goto_submit.left - bar_gap - (bar_rect.left + bar_pad_x)),
                max(18, bar_rect.height - metrics.scaled_pixels(8)),
            )
        viewer_body_top = bar_rect.bottom + 1

    viewer_body = pygame.Rect(
        viewer_pane.left,
        viewer_body_top,
        viewer_pane.width,
        max(0, viewer_pane.bottom - viewer_body_top),
    )
    canvas_pad = metrics.scaled_pixels(18)
    image_canvas = pygame.Rect(
        viewer_body.left + canvas_pad,
        viewer_body.top + canvas_pad,
        max(1, viewer_body.width - 2 * canvas_pad),
        max(1, viewer_body.height - 2 * canvas_pad),
    )
    gutter_width = metrics.scaled_pixels(84) if explorer.is_showing_diff else metrics.gutter_width
    gutter = pygame.Rect(viewer_body.left, viewer_body.top, gutter_width, viewer_body.height)
    code_area = pygame.Rect(
        gutter.right + 1,
        viewer_body.top,
        max(0, viewer_body.right - gutter.right - 1),
        viewer_body.height,
    )
    scrollbar_hit_height = metrics.scaled_pixels(12)
    h_scrollbar = pygame.Rect(
        code_area.left + metrics.scaled_pixels(6),
        code_area.bottom - scrollbar_hit_height,
        max(0, code_area.width - metrics.scaled_pixels(20)),
        scrollbar_hit_height,
    )

    return {
        'view_state': view_state,
        'tree_pane': tree_pane,
        'splitter': splitter,
        'viewer_pane': viewer_pane,
        'mode_switch': mode_switch,
        'mode_files': mode_files,
        'mode_changes': mode_changes,
        'mode_history': mode_history,
        'search': search_rect,
        'tree_list': tree_list_rect,
        'tree_rows': tree_rows,
        'change_rows': change_rows,
        'section_actions': section_actions,
        'commit_rows': commit_rows,
        'commit_panel': commit_panel,
        'commit_input': commit_input,
        'commit_ai_btn': commit_ai_btn,
        'commit_submit_btn': commit_submit_btn,
        'commit_undo_btn': commit_undo_btn,
        'discard_banner': discard_banner,
        'discard_confirm': discard_confirm,
        'discard_cancel': discard_cancel,
        'viewer_header': viewer_header,
        'diff_view_toggle': diff_view_toggle,
        'prev_hunk': prev_hunk,
        'next_hunk': next_hunk,
        'stage_hunk': stage_hunk,
        'discard_hunk': discard_hunk,
        'conflict_ours': conflict_ours,
        'conflict_theirs': conflict_theirs,
        'conflict_resolved': conflict_resolved,
        'image_zoom_in': image_zoom_in,
        'image_zoom_reset': image_zoom_reset,
        'image_zoom_out': image_zoom_out,
        'image_backdrop': image_backdrop,
        'image_source_toggle': image_source_toggle,
        'edit_toggle': edit_toggle,
        'edit_save': edit_save,
        'edit_done': edit_done,
        'conflict_bar': conflict_bar,
        'conflict_reload': conflict_reload,
        'conflict_keep': conflict_keep,
        'unsaved_bar': unsaved_bar,
        'unsaved_save': unsaved_save,
        'unsaved_discard': unsaved_discard,
        'unsaved_cancel': unsaved_cancel,
        'find_bar': find_bar,
        'find_input': find_input,
        'find_case': find_case,
        'find_prev': find_prev,
        'find_next': find_next,
        'find_close': find_close,
        'goto_bar': goto_bar,
        'goto_input': goto_input,
        'goto_submit': goto_submit,
        'goto_close': goto_close,
        'viewer_body': viewer_body,
        'image_canvas': image_canvas,
        'gutter': gutter,
        'code_area': code_area,
        'h_scrollbar': h_scrollbar,
    }
