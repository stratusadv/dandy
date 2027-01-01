import pygame

from dandy_ide.domain.explorer import CHANGE_SCOPE_STAGED, Explorer, GitChangeItem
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
    target_panel_width: int | None = None,
) -> PanelWidgets:
    if view_state != PanelViewState.FULL:
        return _compact_widgets(panel_rect, view_state, explorer, metrics)

    pad = metrics.scaled_pixels(PANEL_LIST_PADDING)
    gap = metrics.gap
    scaled_tree_width = metrics.scaled_pixels(explorer.tree_width)
    max_tree = max(metrics.scaled_pixels(160), panel_rect.width - metrics.scaled_pixels(220))
    tree_w = max(metrics.scaled_pixels(150), min(scaled_tree_width, max_tree))

    effective_target_width = (
        max(panel_rect.width, target_panel_width)
        if target_panel_width is not None
        else panel_rect.width
    )
    target_max_tree = max(
        metrics.scaled_pixels(160), effective_target_width - metrics.scaled_pixels(220)
    )
    target_tree_w = max(metrics.scaled_pixels(150), min(scaled_tree_width, target_max_tree))
    target_viewer_width = max(0, effective_target_width - target_tree_w - 1)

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

    new_file: pygame.Rect | None = None
    mode_history: pygame.Rect | None = None
    if header_rect is not None:
        cell_width = header_rect.height
        search_rect = pygame.Rect(
            header_rect.left, header_rect.top, tree_pane.width, header_rect.height
        )
        if header_rect.width >= cell_width * 2:
            new_file = pygame.Rect(
                header_rect.right - cell_width, header_rect.top, cell_width, header_rect.height
            )
        right_limit = new_file.left if new_file is not None else header_rect.right
        selector_left = search_rect.right + 1
        mode_files = pygame.Rect(selector_left, header_rect.top, cell_width, header_rect.height)
        mode_changes = pygame.Rect(
            mode_files.right, header_rect.top, cell_width, header_rect.height
        )
        if explorer.git_changes.is_git_repo and mode_changes.right + cell_width <= right_limit:
            mode_history = pygame.Rect(
                mode_changes.right, header_rect.top, cell_width, header_rect.height
            )
    else:
        cell_width = metrics.scaled_pixels(26)
        search_rect = pygame.Rect(
            tree_pane.left, tree_pane.top, tree_pane.width, metrics.input_height
        )
        mode_files = pygame.Rect(search_rect.right + 1, tree_pane.top, cell_width, cell_width)
        mode_changes = pygame.Rect(mode_files.right, tree_pane.top, cell_width, cell_width)
        if explorer.git_changes.is_git_repo:
            mode_history = pygame.Rect(mode_changes.right, tree_pane.top, cell_width, cell_width)

    commit_panel: pygame.Rect | None = None
    commit_input: pygame.Rect | None = None
    commit_ai_btn: pygame.Rect | None = None
    commit_amend_btn: pygame.Rect | None = None
    commit_submit_btn: pygame.Rect | None = None
    commit_undo_btn: pygame.Rect | None = None
    discard_banner: pygame.Rect | None = None
    discard_confirm: pygame.Rect | None = None
    discard_cancel: pygame.Rect | None = None
    repo_op_banner: pygame.Rect | None = None
    repo_op_continue: pygame.Rect | None = None
    repo_op_abort: pygame.Rect | None = None
    file_action_bar: pygame.Rect | None = None
    file_action_input: pygame.Rect | None = None
    delete_banner: pygame.Rect | None = None
    delete_confirm: pygame.Rect | None = None
    delete_cancel: pygame.Rect | None = None

    list_top = tree_pane.top + pad
    list_bottom = tree_pane.bottom - pad
    if (
        explorer.is_changes_mode
        and explorer.git_changes.is_git_repo
        and explorer.git_changes.repo_state.is_in_operation
    ):
        op_h = metrics.scaled_pixels(48)
        if list_bottom - list_top >= op_h + metrics.scaled_pixels(48):
            repo_op_banner = pygame.Rect(
                tree_pane.left + pad, list_top, max(40, tree_pane.width - 2 * pad), op_h
            )
            b_pad = metrics.scaled_pixels(5)
            b_h = metrics.scaled_pixels(20)
            b_y = repo_op_banner.bottom - b_pad - b_h
            b_gap = metrics.scaled_pixels(5)
            b_inner = max(20, repo_op_banner.width - 2 * b_pad)
            abort_w = max(metrics.scaled_pixels(44), (b_inner - b_gap) // 2)
            repo_op_abort = pygame.Rect(repo_op_banner.left + b_pad, b_y, abort_w, b_h)
            repo_op_continue = pygame.Rect(
                repo_op_abort.right + b_gap,
                b_y,
                max(metrics.scaled_pixels(44), b_inner - b_gap - abort_w),
                b_h,
            )
            list_top = repo_op_banner.bottom + gap
    if (
        not explorer.is_changes_mode
        and not explorer.is_history_mode
        and explorer.file_action_mode in ('create', 'rename')
    ):
        action_label_h = metrics.scaled_pixels(16)
        action_pad = metrics.scaled_pixels(6)
        action_h = (
            action_pad
            + action_label_h
            + metrics.scaled_pixels(3)
            + metrics.input_height
            + action_pad
        )
        if list_bottom - list_top >= action_h + metrics.scaled_pixels(36):
            file_action_bar = pygame.Rect(
                tree_pane.left + pad, list_top, max(40, tree_pane.width - 2 * pad), action_h
            )
            file_action_input = pygame.Rect(
                file_action_bar.left + action_pad,
                file_action_bar.bottom - action_pad - metrics.input_height,
                max(30, file_action_bar.width - 2 * action_pad),
                metrics.input_height,
            )
            list_top = file_action_bar.bottom + gap

    if (
        not explorer.is_changes_mode
        and not explorer.is_history_mode
        and explorer.pending_delete_path is not None
    ):
        banner_h = metrics.scaled_pixels(52)
        if list_bottom - banner_h >= list_top + metrics.scaled_pixels(28):
            banner_top = list_bottom - banner_h
            delete_banner = pygame.Rect(
                tree_pane.left + pad, banner_top, max(40, tree_pane.width - 2 * pad), banner_h
            )
            b_pad = metrics.scaled_pixels(6)
            b_h = metrics.scaled_pixels(22)
            b_y = delete_banner.bottom - b_pad - b_h
            b_gap = metrics.scaled_pixels(6)
            b_inner = max(20, delete_banner.width - 2 * b_pad)
            c_w = max(metrics.scaled_pixels(48), (b_inner - b_gap) // 2)
            delete_cancel = pygame.Rect(delete_banner.left + b_pad, b_y, c_w, b_h)
            delete_confirm = pygame.Rect(
                delete_cancel.right + b_gap,
                b_y,
                max(metrics.scaled_pixels(48), b_inner - b_gap - c_w),
                b_h,
            )
            list_bottom = delete_banner.top - gap
    if explorer.is_changes_mode and explorer.git_changes.is_git_repo:
        commit_btn_h = metrics.scaled_pixels(24)
        commit_input_h = metrics.scaled_pixels(50)
        commit_inner_gap = metrics.scaled_pixels(6)
        commit_h = commit_input_h + commit_inner_gap + commit_btn_h + metrics.scaled_pixels(8)
        if list_bottom - commit_h >= list_top + metrics.scaled_pixels(48):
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
            btn_gap = metrics.scaled_pixels(4)
            ai_w = metrics.scaled_pixels(26)
            commit_ai_btn = pygame.Rect(commit_panel.left, btn_y, ai_w, commit_btn_h)
            left_cursor = commit_ai_btn.right + btn_gap
            if (
                explorer.git_changes.repo_state.head_exists
                and commit_panel.width >= metrics.scaled_pixels(185)
            ):
                amend_w = metrics.scaled_pixels(44)
                commit_amend_btn = pygame.Rect(left_cursor, btn_y, amend_w, commit_btn_h)
                left_cursor = commit_amend_btn.right + btn_gap
            right_cursor = commit_panel.right
            if (
                explorer.git_changes.repo_state.head_exists
                and commit_panel.width >= metrics.scaled_pixels(225)
            ):
                undo_w = metrics.scaled_pixels(40)
                commit_undo_btn = pygame.Rect(right_cursor - undo_w, btn_y, undo_w, commit_btn_h)
                right_cursor = commit_undo_btn.left - btn_gap
            commit_submit_btn = pygame.Rect(
                left_cursor, btn_y, max(40, right_cursor - left_cursor), commit_btn_h
            )
            list_bottom = commit_panel.top - gap

        if (
            explorer.git_changes.pending_discard_key is not None
            or explorer.git_changes.pending_discard_hunk is not None
            or explorer.git_changes.pending_undo_commit
        ):
            banner_h = metrics.scaled_pixels(52)
            if list_bottom - banner_h >= list_top + metrics.scaled_pixels(28):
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
        list_top,
        max(40, tree_pane.width - 2 * pad),
        max(0, list_bottom - list_top),
    )

    tree_rows: list[tuple[str, bool, pygame.Rect]] = []
    tree_row_actions: dict[str, tuple[pygame.Rect, pygame.Rect]] = {}
    change_rows: list[tuple[str, str, pygame.Rect]] = []
    change_row_actions: dict[str, tuple[pygame.Rect, pygame.Rect | None, pygame.Rect]] = {}
    section_actions: list[tuple[str, pygame.Rect]] = []
    commit_rows: list[tuple[str, pygame.Rect]] = []
    history_load_more: pygame.Rect | None = None
    scrollbar_lane = metrics.scaled_pixels(10)
    list_total = 0
    list_capacity = 0
    list_scroll = 0
    if explorer.is_history_mode:
        row_h = metrics.scaled_pixels(EXPLORE_ROW_HEIGHT)
        row_gap = metrics.scaled_pixels(EXPLORE_ROW_GAP)
        commits = explorer.git_changes.filtered_commits()
        extra_load_row = 1 if explorer.git_changes.history_has_more else 0
        list_total = len(commits) + extra_load_row
        list_capacity = max(1, (tree_list_rect.height + row_gap) // max(1, row_h + row_gap))
        max_scroll = max(0, list_total - list_capacity)
        list_scroll = min(explorer.git_changes.commit_list_scroll, max_scroll)
        row_width = max(
            40, tree_list_rect.width - (scrollbar_lane if list_total > list_capacity else 0)
        )
        cursor_y = tree_list_rect.top
        for commit in commits[list_scroll:]:
            if cursor_y + row_h > tree_list_rect.bottom:
                break
            commit_rows.append(
                (commit.sha, pygame.Rect(tree_list_rect.left, cursor_y, row_width, row_h))
            )
            cursor_y += row_h + row_gap
        if explorer.git_changes.history_has_more and cursor_y + row_h <= tree_list_rect.bottom:
            history_load_more = pygame.Rect(tree_list_rect.left, cursor_y, row_width, row_h)
    elif explorer.is_changes_mode:
        section_height = metrics.scaled_pixels(EXPLORE_ROW_HEIGHT)
        item_height = metrics.scaled_pixels(EXPLORE_ROW_HEIGHT)
        row_gap = metrics.scaled_pixels(EXPLORE_ROW_GAP)
        act_size = metrics.scaled_pixels(16)
        act_gap = metrics.scaled_pixels(2)
        act_pad = metrics.scaled_pixels(3)
        visible_changes = explorer.git_changes.visible_rows()
        list_total = len(visible_changes)
        list_capacity = max(1, (tree_list_rect.height + row_gap) // max(1, item_height + row_gap))
        max_scroll = max(0, list_total - list_capacity)
        list_scroll = min(explorer.git_changes.list_scroll, max_scroll)
        row_width = max(
            40, tree_list_rect.width - (scrollbar_lane if list_total > list_capacity else 0)
        )
        cursor_y = tree_list_rect.top
        for offset_index, (row_kind, payload) in enumerate(visible_changes[list_scroll:]):
            if row_kind == 'section' and offset_index > 0:
                cursor_y += metrics.scaled_pixels(4)
            row_height = section_height if row_kind == 'section' else item_height
            if cursor_y + row_height > tree_list_rect.bottom:
                break
            identifier = payload.key if isinstance(payload, GitChangeItem) else str(payload)
            row_rect = pygame.Rect(tree_list_rect.left, cursor_y, row_width, row_height)
            change_rows.append((row_kind, identifier, row_rect))
            if row_kind == 'section':
                sec_act_size = metrics.scaled_pixels(18)
                action_kind = 'unstage_all' if str(payload).startswith('STAGED') else 'stage_all'
                section_actions.append(
                    (
                        action_kind,
                        pygame.Rect(
                            row_rect.right - sec_act_size - metrics.scaled_pixels(2),
                            row_rect.centery - sec_act_size // 2,
                            sec_act_size,
                            sec_act_size,
                        ),
                    )
                )
            elif isinstance(payload, GitChangeItem) and row_rect.width >= metrics.scaled_pixels(
                120
            ):
                btn_y = row_rect.centery - act_size // 2
                stage_rect = pygame.Rect(
                    row_rect.right - act_pad - act_size, btn_y, act_size, act_size
                )
                if payload.scope != CHANGE_SCOPE_STAGED:
                    discard_rect: pygame.Rect | None = pygame.Rect(
                        stage_rect.left - act_gap - act_size, btn_y, act_size, act_size
                    )
                    open_rect = pygame.Rect(
                        discard_rect.left - act_gap - act_size, btn_y, act_size, act_size
                    )
                else:
                    discard_rect = None
                    open_rect = pygame.Rect(
                        stage_rect.left - act_gap - act_size, btn_y, act_size, act_size
                    )
                change_row_actions[identifier] = (stage_rect, discard_rect, open_rect)
            cursor_y += row_height + row_gap
    else:
        row_h = metrics.scaled_pixels(EXPLORE_ROW_HEIGHT)
        row_gap = metrics.scaled_pixels(EXPLORE_ROW_GAP)
        act_size = metrics.scaled_pixels(16)
        act_gap = metrics.scaled_pixels(2)
        act_pad = metrics.scaled_pixels(4)
        visible = explorer.visible_rows()
        list_total = len(visible)
        list_capacity = max(1, (tree_list_rect.height + row_gap) // max(1, row_h + row_gap))
        max_scroll = max(0, list_total - list_capacity)
        list_scroll = min(explorer.tree_scroll, max_scroll)
        row_width = max(
            40, tree_list_rect.width - (scrollbar_lane if list_total > list_capacity else 0)
        )
        y = tree_list_rect.top
        for node, _depth in visible[list_scroll:]:
            if y + row_h > tree_list_rect.bottom:
                break
            row_rect = pygame.Rect(tree_list_rect.left, y, row_width, row_h)
            tree_rows.append((node.path, node.is_dir, row_rect))
            if row_rect.width >= metrics.scaled_pixels(120):
                btn_y = row_rect.centery - act_size // 2
                delete_rect = pygame.Rect(
                    row_rect.right - act_pad - act_size, btn_y, act_size, act_size
                )
                rename_rect = pygame.Rect(
                    delete_rect.left - act_gap - act_size, btn_y, act_size, act_size
                )
                tree_row_actions[node.path] = (rename_rect, delete_rect)
            y += row_h + row_gap

    viewer_header = pygame.Rect(
        viewer_pane.left, viewer_pane.top, viewer_pane.width, metrics.detail_header_height
    )

    diff_view_toggle: pygame.Rect | None = None
    diff_split_toggle: pygame.Rect | None = None
    stage_lines_btn: pygame.Rect | None = None
    prev_hunk: pygame.Rect | None = None
    next_hunk: pygame.Rect | None = None
    stage_hunk: pygame.Rect | None = None
    discard_hunk: pygame.Rect | None = None
    conflict_ours: pygame.Rect | None = None
    conflict_theirs: pygame.Rect | None = None
    conflict_resolved: pygame.Rect | None = None
    commit_action_branch: pygame.Rect | None = None
    commit_action_cherry: pygame.Rect | None = None
    commit_action_revert: pygame.Rect | None = None
    button_height = metrics.scaled_pixels(22)
    button_y = viewer_header.centery - button_height // 2
    right_edge = viewer_header.right - metrics.scaled_pixels(8)
    selected_change = explorer.git_changes.selected_item() if explorer.is_changes_mode else None
    selected_commit = explorer.git_changes.selected_commit() if explorer.is_history_mode else None

    if selected_commit is not None:
        if viewer_header.width > metrics.scaled_pixels(260):
            split_w = metrics.scaled_pixels(58)
            diff_split_toggle = pygame.Rect(right_edge - split_w, button_y, split_w, button_height)
            right_edge = diff_split_toggle.left - metrics.scaled_pixels(6)
        if viewer_header.width > metrics.scaled_pixels(420):
            act_gap = metrics.scaled_pixels(4)
            rev_w = metrics.scaled_pixels(48)
            pick_w = metrics.scaled_pixels(40)
            br_w = metrics.scaled_pixels(52)
            commit_action_revert = pygame.Rect(right_edge - rev_w, button_y, rev_w, button_height)
            commit_action_cherry = pygame.Rect(
                commit_action_revert.left - act_gap - pick_w, button_y, pick_w, button_height
            )
            commit_action_branch = pygame.Rect(
                commit_action_cherry.left - act_gap - br_w, button_y, br_w, button_height
            )
            right_edge = commit_action_branch.left - metrics.scaled_pixels(6)
    elif selected_change is not None:
        toggle_width = metrics.scaled_pixels(48)
        if viewer_header.width > toggle_width + metrics.scaled_pixels(90):
            diff_view_toggle = pygame.Rect(
                right_edge - toggle_width, button_y, toggle_width, button_height
            )
            right_edge = diff_view_toggle.left - metrics.scaled_pixels(6)
            if (
                explorer.is_showing_diff
                and not explorer.git_changes.active_diff.is_binary
                and viewer_header.width > metrics.scaled_pixels(280)
            ):
                split_w = metrics.scaled_pixels(58)
                diff_split_toggle = pygame.Rect(
                    right_edge - split_w, button_y, split_w, button_height
                )
                right_edge = diff_split_toggle.left - metrics.scaled_pixels(6)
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
                    explorer.git_changes.has_stageable_line_selection()
                    and viewer_header.width > metrics.scaled_pixels(360)
                ):
                    lines_w = metrics.scaled_pixels(58)
                    stage_lines_btn = pygame.Rect(
                        right_edge - lines_w, button_y, lines_w, button_height
                    )
                    right_edge = stage_lines_btn.left - metrics.scaled_pixels(6)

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
    md_mode_read: pygame.Rect | None = None
    md_mode_source: pygame.Rect | None = None
    md_outline_toggle: pygame.Rect | None = None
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
            if explorer.is_reading_markdown and explorer.is_dirty:
                save_w = metrics.scaled_pixels(50)
                if right_edge - viewer_header.left > save_w + min_title_reserve:
                    edit_save = pygame.Rect(right_edge - save_w, button_y, save_w, button_height)
                    right_edge = edit_save.left - metrics.scaled_pixels(6)

    if explorer.is_markdown_file:
        min_title_reserve = metrics.scaled_pixels(90)
        read_w = metrics.scaled_pixels(44)
        source_w = metrics.scaled_pixels(54)
        if right_edge - viewer_header.left > read_w + source_w + min_title_reserve:
            md_mode_source = pygame.Rect(right_edge - source_w, button_y, source_w, button_height)
            md_mode_read = pygame.Rect(
                md_mode_source.left - read_w, button_y, read_w, button_height
            )
            right_edge = md_mode_read.left - metrics.scaled_pixels(6)
        if explorer.is_reading_markdown:
            outline_w = metrics.scaled_pixels(56)
            if right_edge - viewer_header.left > outline_w + min_title_reserve:
                md_outline_toggle = pygame.Rect(
                    right_edge - outline_w, button_y, outline_w, button_height
                )
                right_edge = md_outline_toggle.left - metrics.scaled_pixels(6)

    viewer_body_top = viewer_header.bottom + 1
    commit_files_bar: pygame.Rect | None = None
    commit_file_chips: list[tuple[str | None, pygame.Rect]] = []
    if (
        explorer.is_history_mode
        and selected_commit is not None
        and (explorer.git_changes.active_commit_files or explorer.git_changes.active_commit_body)
        and viewer_pane.height > metrics.detail_header_height + metrics.scaled_pixels(90)
    ):
        body_extra = metrics.scaled_pixels(20) if explorer.git_changes.active_commit_body else 0
        files_bar_h = metrics.scaled_pixels(28) + body_extra
        commit_files_bar = pygame.Rect(
            viewer_pane.left, viewer_body_top, viewer_pane.width, files_bar_h
        )
        chip_y = commit_files_bar.top + body_extra + metrics.scaled_pixels(4)
        chip_h = metrics.scaled_pixels(20)
        chip_x = commit_files_bar.left + metrics.scaled_pixels(8)
        chip_gap = metrics.scaled_pixels(4)
        chip_limit = commit_files_bar.right - metrics.scaled_pixels(8)
        if len(explorer.git_changes.active_commit_files) > 1:
            all_w = metrics.scaled_pixels(58)
            if chip_x + all_w <= chip_limit:
                commit_file_chips.append((None, pygame.Rect(chip_x, chip_y, all_w, chip_h)))
                chip_x += all_w + chip_gap
        for commit_file in explorer.git_changes.active_commit_files:
            short_name = commit_file.path.rsplit('/', 1)[-1]
            chip_w = min(
                metrics.scaled_pixels(160), metrics.scaled_pixels(max(52, len(short_name) * 7 + 22))
            )
            if chip_x + chip_w > chip_limit:
                break
            commit_file_chips.append(
                (commit_file.path, pygame.Rect(chip_x, chip_y, chip_w, chip_h))
            )
            chip_x += chip_w + chip_gap
        viewer_body_top = commit_files_bar.bottom + 1

    gutter_peek_bar: pygame.Rect | None = None
    gutter_peek_prev: pygame.Rect | None = None
    gutter_peek_next: pygame.Rect | None = None
    gutter_peek_revert: pygame.Rect | None = None
    gutter_peek_close: pygame.Rect | None = None
    if (
        not explorer.is_showing_diff
        and not explorer.is_previewing_image
        and explorer.peeked_gutter_hunk_line is not None
        and explorer.gutter_changes.hunk_at_line(explorer.peeked_gutter_hunk_line) is not None
        and viewer_pane.height > metrics.detail_header_height + metrics.scaled_pixels(120)
    ):
        peek_hunk = explorer.gutter_changes.hunk_at_line(explorer.peeked_gutter_hunk_line)
        preview_rows = min(4, max(1, len(peek_hunk.old_lines))) if peek_hunk is not None else 1
        peek_header_h = metrics.scaled_pixels(26)
        peek_h = (
            peek_header_h + preview_rows * metrics.scaled_pixels(16) + metrics.scaled_pixels(10)
        )
        gutter_peek_bar = pygame.Rect(viewer_pane.left, viewer_body_top, viewer_pane.width, peek_h)
        pb_h = metrics.scaled_pixels(20)
        pb_y = gutter_peek_bar.top + (peek_header_h - pb_h) // 2
        pb_gap = metrics.scaled_pixels(4)
        close_w = metrics.scaled_pixels(22)
        step_w = metrics.scaled_pixels(22)
        rev_w = metrics.scaled_pixels(58)
        gutter_peek_close = pygame.Rect(
            gutter_peek_bar.right - metrics.scaled_pixels(8) - close_w, pb_y, close_w, pb_h
        )
        gutter_peek_next = pygame.Rect(gutter_peek_close.left - pb_gap - step_w, pb_y, step_w, pb_h)
        gutter_peek_prev = pygame.Rect(gutter_peek_next.left - pb_gap - step_w, pb_y, step_w, pb_h)
        gutter_peek_revert = pygame.Rect(gutter_peek_prev.left - pb_gap - rev_w, pb_y, rev_w, pb_h)
        viewer_body_top = gutter_peek_bar.bottom + 1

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
    git_init_btn: pygame.Rect | None = None
    if explorer.is_changes_mode and not explorer.git_changes.is_git_repo:
        init_w = min(
            metrics.scaled_pixels(190), max(80, viewer_body.width - metrics.scaled_pixels(24))
        )
        init_h = metrics.scaled_pixels(28)
        if viewer_body.height >= metrics.scaled_pixels(80):
            git_init_btn = pygame.Rect(
                viewer_body.centerx - init_w // 2,
                viewer_body.centery + metrics.scaled_pixels(16),
                init_w,
                init_h,
            )
    canvas_pad = metrics.scaled_pixels(18)
    image_canvas = pygame.Rect(
        viewer_body.left + canvas_pad,
        viewer_body.top + canvas_pad,
        max(1, viewer_body.width - 2 * canvas_pad),
        max(1, viewer_body.height - 2 * canvas_pad),
    )
    settled_viewer_width = max(viewer_body.width, target_viewer_width)
    target_image_canvas = pygame.Rect(
        viewer_body.left + canvas_pad,
        viewer_body.top + canvas_pad,
        max(1, settled_viewer_width - 2 * canvas_pad),
        image_canvas.height,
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
        'mode_files': mode_files,
        'mode_changes': mode_changes,
        'mode_history': mode_history,
        'new_file': new_file,
        'search': search_rect,
        'file_action_bar': file_action_bar,
        'file_action_input': file_action_input,
        'tree_list': tree_list_rect,
        'list_total': list_total,
        'list_capacity': list_capacity,
        'list_scroll': list_scroll,
        'tree_rows': tree_rows,
        'tree_row_actions': tree_row_actions,
        'delete_banner': delete_banner,
        'delete_confirm': delete_confirm,
        'delete_cancel': delete_cancel,
        'change_rows': change_rows,
        'change_row_actions': change_row_actions,
        'section_actions': section_actions,
        'repo_op_banner': repo_op_banner,
        'repo_op_continue': repo_op_continue,
        'repo_op_abort': repo_op_abort,
        'git_init_btn': git_init_btn,
        'commit_rows': commit_rows,
        'history_load_more': history_load_more,
        'commit_panel': commit_panel,
        'commit_input': commit_input,
        'commit_ai_btn': commit_ai_btn,
        'commit_amend_btn': commit_amend_btn,
        'commit_submit_btn': commit_submit_btn,
        'commit_undo_btn': commit_undo_btn,
        'discard_banner': discard_banner,
        'discard_confirm': discard_confirm,
        'discard_cancel': discard_cancel,
        'viewer_header': viewer_header,
        'diff_view_toggle': diff_view_toggle,
        'diff_split_toggle': diff_split_toggle,
        'stage_lines_btn': stage_lines_btn,
        'prev_hunk': prev_hunk,
        'next_hunk': next_hunk,
        'stage_hunk': stage_hunk,
        'discard_hunk': discard_hunk,
        'inline_hunk_buttons': [],
        'conflict_ours': conflict_ours,
        'conflict_theirs': conflict_theirs,
        'conflict_resolved': conflict_resolved,
        'commit_action_branch': commit_action_branch,
        'commit_action_cherry': commit_action_cherry,
        'commit_action_revert': commit_action_revert,
        'commit_files_bar': commit_files_bar,
        'commit_file_chips': commit_file_chips,
        'gutter_peek_bar': gutter_peek_bar,
        'gutter_peek_prev': gutter_peek_prev,
        'gutter_peek_next': gutter_peek_next,
        'gutter_peek_revert': gutter_peek_revert,
        'gutter_peek_close': gutter_peek_close,
        'image_zoom_in': image_zoom_in,
        'image_zoom_reset': image_zoom_reset,
        'image_zoom_out': image_zoom_out,
        'image_backdrop': image_backdrop,
        'image_source_toggle': image_source_toggle,
        'md_mode_read': md_mode_read,
        'md_mode_source': md_mode_source,
        'md_outline_toggle': md_outline_toggle,
        'edit_toggle': edit_toggle,
        'edit_save': edit_save,
        'edit_done': edit_done,
        'link_buttons': [],
        'diagram_toggle_buttons': [],
        'diagram_expand_buttons': [],
        'markdown_checkboxes': [],
        'markdown_blocks': [],
        'markdown_outline_rows': [],
        'markdown_doc_area': None,
        'target_viewer_width': target_viewer_width,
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
        'target_image_canvas': target_image_canvas,
        'gutter': gutter,
        'code_area': code_area,
        'h_scrollbar': h_scrollbar,
    }
