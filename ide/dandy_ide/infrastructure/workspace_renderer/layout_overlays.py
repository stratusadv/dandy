import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.agent import AGENT_ROLES, OPTIONAL_AGENT_ROLES
from dandy_ide.domain.palette import PALETTE_FILTER_ORDER, PaletteCategory
from dandy_ide.infrastructure.workspace_renderer.constants import PALETTE_MAX_HEIGHT_RATIO
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    BranchDropdownWidgets,
    ConnectionDropdownWidgets,
    DeviationInspectorWidgets,
    DiagramInspectorWidgets,
    PaletteWidgets,
    ProjectDropdownWidgets,
    QuestionInspectorWidgets,
    RepoSearchWidgets,
    SystemDropdownWidgets,
    clamp_to_window,
)
from dandy_ide.infrastructure.workspace_renderer.metrics import Metrics
from dandy_ide.infrastructure.workspace_renderer.modal_window import (
    MODAL_CLOSE_SIZE_PX,
    MODAL_HEADER_HEIGHT_PX,
    MODAL_PADDING_PX,
    modal_shell_geometry,
)

_PALETTE_CHIP_LABELS: dict[PaletteCategory | None, str] = {
    None: 'All',
    PaletteCategory.FILE: 'Files',
    PaletteCategory.CHAT: 'Chats',
    PaletteCategory.SPEC: 'Specs',
    PaletteCategory.PLAN: 'Plans',
    PaletteCategory.TASK: 'Tasks',
    PaletteCategory.DEVIATION: 'Deviations',
    PaletteCategory.COMMAND: 'Cmds',
    PaletteCategory.SETTING: 'Settings',
}

_PALETTE_FILTER_CHIPS: tuple[tuple[str | None, str], ...] = tuple(
    (cat.value if cat is not None else None, _PALETTE_CHIP_LABELS[cat])
    for cat in PALETTE_FILTER_ORDER
)


def palette_widgets(size: tuple[int, int], ide: IdeService, metrics: Metrics) -> PaletteWidgets:
    width, height = size
    palette_state = ide.palette.palette
    all_items = ide.palette.filtered()
    total_count = len(all_items)

    pw = min(metrics.palette_width, width - 2 * metrics.padding)
    search_h = metrics.scaled_pixels(44)
    filter_h = metrics.scaled_pixels(30)
    footer_h = metrics.scaled_pixels(28)
    list_pad_y = metrics.scaled_pixels(6)
    row_h = metrics.palette_row_height
    row_gap = metrics.scaled_pixels(2)
    row_step = row_h + row_gap

    min_modal_h = search_h + filter_h + footer_h + row_h + 2 * list_pad_y
    target_max_h = round(height * PALETTE_MAX_HEIGHT_RATIO)
    max_modal_h = min(
        max(min_modal_h, height - 2 * metrics.padding), max(min_modal_h, target_max_h)
    )
    max_list_h = max(row_h, max_modal_h - search_h - filter_h - footer_h - 2 * list_pad_y)
    capacity = max(1, (max_list_h + row_gap) // max(1, row_step))
    visible_row_count = max(1, min(capacity, total_count)) if total_count > 0 else 1
    list_inner_h = visible_row_count * row_h + max(0, visible_row_count - 1) * row_gap
    if total_count == 0:
        list_inner_h = max(row_h, metrics.scaled_pixels(56))

    ph = min(max_modal_h, search_h + filter_h + 2 * list_pad_y + list_inner_h + footer_h)
    rect = pygame.Rect(0, 0, pw, ph)
    rect.centerx = width // 2
    rect.top = max(metrics.top_bar_height + metrics.scaled_pixels(24), int(height * 0.12))
    rect = clamp_to_window(rect, size, metrics.padding)

    input_rect = pygame.Rect(rect.left, rect.top, rect.width, search_h)
    filter_bar = pygame.Rect(rect.left, input_rect.bottom, rect.width, filter_h)
    footer_rect = pygame.Rect(rect.left, rect.bottom - footer_h, rect.width, footer_h)
    list_area = pygame.Rect(
        rect.left + metrics.scaled_pixels(8),
        filter_bar.bottom + list_pad_y,
        max(40, rect.width - metrics.scaled_pixels(16)),
        max(row_h, footer_rect.top - filter_bar.bottom - 2 * list_pad_y),
    )

    chip_h = metrics.scaled_pixels(20)
    chip_y = filter_bar.centery - chip_h // 2
    chip_x = filter_bar.left + metrics.scaled_pixels(10)
    chip_gap = metrics.scaled_pixels(4)
    chip_limit = filter_bar.right - metrics.scaled_pixels(10)
    category_chips: list[tuple[str | None, str, pygame.Rect]] = []
    for cat_key, label in _PALETTE_FILTER_CHIPS:
        chip_w = metrics.scaled_pixels(max(30, len(label) * 7 + 14))
        if chip_x + chip_w > chip_limit:
            break
        category_chips.append((cat_key, label, pygame.Rect(chip_x, chip_y, chip_w, chip_h)))
        chip_x += chip_w + chip_gap

    effective_capacity = max(1, min(capacity, (list_area.height + row_gap) // max(1, row_step)))
    max_scroll = max(0, total_count - effective_capacity)
    scroll_offset = max(0, min(palette_state.scroll_offset, max_scroll))
    needs_scrollbar = total_count > effective_capacity
    row_w = max(40, list_area.width - (metrics.scaled_pixels(10) if needs_scrollbar else 0))

    rows: list[tuple[str, pygame.Rect]] = []
    y = list_area.top
    for item in all_items[scroll_offset : scroll_offset + effective_capacity]:
        if y + row_h > list_area.bottom + 1:
            break
        rows.append((item.id, pygame.Rect(list_area.left, y, row_w, row_h)))
        y += row_step

    return {
        'rect': rect,
        'input': input_rect,
        'filter_bar': filter_bar,
        'category_chips': category_chips,
        'list_area': list_area,
        'rows': rows,
        'footer': footer_rect,
        'total_count': total_count,
        'visible_capacity': effective_capacity,
        'scroll_offset': scroll_offset,
    }


def repo_search_widgets(
    size: tuple[int, int], ide: IdeService, metrics: Metrics
) -> RepoSearchWidgets:
    width, height = size
    state = ide.explorer.explorer.repo_search
    total_count = len(state.matches)

    modal_w = min(metrics.scaled_pixels(680), width - 2 * metrics.padding)
    input_h = metrics.scaled_pixels(44)
    status_h = metrics.scaled_pixels(26)
    footer_h = metrics.scaled_pixels(26)
    list_pad_y = metrics.scaled_pixels(6)
    row_h = metrics.scaled_pixels(40)
    row_gap = metrics.scaled_pixels(3)
    row_step = row_h + row_gap

    min_modal_h = input_h + status_h + footer_h + row_h + 2 * list_pad_y
    target_max_h = round(height * PALETTE_MAX_HEIGHT_RATIO)
    max_modal_h = min(
        max(min_modal_h, height - 2 * metrics.padding), max(min_modal_h, target_max_h)
    )
    max_list_h = max(row_h, max_modal_h - input_h - status_h - footer_h - 2 * list_pad_y)
    capacity = max(1, (max_list_h + row_gap) // max(1, row_step))
    visible_count = max(1, min(capacity, total_count)) if total_count > 0 else 1
    list_inner_h = (
        visible_count * row_h + max(0, visible_count - 1) * row_gap
        if total_count > 0
        else max(row_h, metrics.scaled_pixels(64))
    )
    modal_h = min(max_modal_h, input_h + status_h + 2 * list_pad_y + list_inner_h + footer_h)

    rect = pygame.Rect(0, 0, modal_w, modal_h)
    rect.centerx = width // 2
    rect.top = max(metrics.top_bar_height + metrics.scaled_pixels(24), int(height * 0.12))
    rect = clamp_to_window(rect, size, metrics.padding)

    input_rect = pygame.Rect(rect.left, rect.top, rect.width, input_h)
    case_w = metrics.scaled_pixels(34)
    case_h = metrics.scaled_pixels(24)
    case_button = pygame.Rect(
        input_rect.right - metrics.scaled_pixels(10) - case_w,
        input_rect.centery - case_h // 2,
        case_w,
        case_h,
    )
    status_bar = pygame.Rect(rect.left, input_rect.bottom, rect.width, status_h)
    footer_rect = pygame.Rect(rect.left, rect.bottom - footer_h, rect.width, footer_h)
    list_area = pygame.Rect(
        rect.left + metrics.scaled_pixels(8),
        status_bar.bottom + list_pad_y,
        max(40, rect.width - metrics.scaled_pixels(16)),
        max(row_h, footer_rect.top - status_bar.bottom - 2 * list_pad_y),
    )

    effective_capacity = max(1, min(capacity, (list_area.height + row_gap) // max(1, row_step)))
    max_scroll = max(0, total_count - effective_capacity)
    scroll_offset = max(0, min(state.scroll, max_scroll))
    needs_scrollbar = total_count > effective_capacity
    row_w = max(40, list_area.width - (metrics.scaled_pixels(10) if needs_scrollbar else 0))

    rows: list[tuple[int, pygame.Rect]] = []
    y = list_area.top
    for match_index in range(scroll_offset, min(total_count, scroll_offset + effective_capacity)):
        if y + row_h > list_area.bottom + 1:
            break
        rows.append((match_index, pygame.Rect(list_area.left, y, row_w, row_h)))
        y += row_step

    return {
        'rect': rect,
        'input': input_rect,
        'case_button': case_button,
        'status_bar': status_bar,
        'list_area': list_area,
        'rows': rows,
        'footer': footer_rect,
        'total_count': total_count,
        'visible_capacity': effective_capacity,
        'scroll_offset': scroll_offset,
    }


def project_dropdown_widgets(
    size: tuple[int, int], anchor: pygame.Rect, ide: IdeService, metrics: Metrics
) -> ProjectDropdownWidgets:
    width, _ = size
    confirming = ide.workspace.project_reset_confirming
    dropdown_width = min(
        max(metrics.project_dropdown_width, metrics.scaled_pixels(320)), width - 2 * metrics.padding
    )
    pad = metrics.padding
    gap = metrics.gap
    title_height = metrics.scaled_pixels(20)
    path_height = metrics.scaled_pixels(18)
    divider_gap = metrics.scaled_pixels(12)
    recent_list = ide.recent_projects()[:5]

    if confirming:
        body_height = (
            metrics.scaled_pixels(20) + metrics.scaled_pixels(4) + metrics.scaled_pixels(58)
        )
        dropdown_height = (
            pad * 2
            + title_height
            + path_height
            + divider_gap
            + body_height
            + gap
            + metrics.button_height
        )
    else:
        section_h = metrics.scaled_pixels(16)
        row_h = metrics.scaled_pixels(30)
        row_gap = metrics.scaled_pixels(3)
        recent_block_h = (
            section_h
            + metrics.scaled_pixels(4)
            + len(recent_list) * row_h
            + max(0, len(recent_list) - 1) * row_gap
            + gap
            if recent_list
            else 0
        )
        open_input_h = metrics.scaled_pixels(28)
        reset_desc_h = metrics.scaled_pixels(24)
        dropdown_height = (
            pad * 2
            + title_height
            + path_height
            + divider_gap
            + recent_block_h
            + open_input_h
            + divider_gap
            + reset_desc_h
            + gap
            + metrics.button_height
        )

    rect = pygame.Rect(
        anchor.left, anchor.bottom + metrics.scaled_pixels(4), dropdown_width, dropdown_height
    )
    rect = clamp_to_window(rect, size, metrics.padding)

    inner_width = max(20, rect.width - 2 * pad)
    button_y = rect.bottom - pad - metrics.button_height
    if confirming:
        cancel_width = max(metrics.scaled_pixels(64), int((inner_width - gap) * 0.42))
        confirm_width = max(metrics.scaled_pixels(80), inner_width - gap - cancel_width)
        cancel_reset = pygame.Rect(rect.left + pad, button_y, cancel_width, metrics.button_height)
        confirm_reset = pygame.Rect(
            cancel_reset.right + gap, button_y, confirm_width, metrics.button_height
        )
        return {
            'rect': rect,
            'confirming': True,
            'recent_rows': [],
            'recent_remove_buttons': [],
            'open_path_input': None,
            'open_path_btn': None,
            'reset': None,
            'cancel_reset': cancel_reset,
            'confirm_reset': confirm_reset,
        }

    cursor_y = rect.top + pad + title_height + path_height + divider_gap
    recent_rows: list[tuple[str, pygame.Rect]] = []
    recent_remove_buttons: list[tuple[str, pygame.Rect]] = []
    if recent_list:
        section_h = metrics.scaled_pixels(16)
        row_h = metrics.scaled_pixels(30)
        row_gap = metrics.scaled_pixels(3)
        remove_size = metrics.scaled_pixels(20)
        remove_pad = metrics.scaled_pixels(4)
        cursor_y += section_h + metrics.scaled_pixels(4)
        for project_path in recent_list:
            row_rect = pygame.Rect(rect.left + pad, cursor_y, inner_width, row_h)
            remove_rect = pygame.Rect(
                row_rect.right - remove_pad - remove_size,
                row_rect.centery - remove_size // 2,
                remove_size,
                remove_size,
            )
            recent_rows.append((project_path, row_rect))
            recent_remove_buttons.append((project_path, remove_rect))
            cursor_y += row_h + row_gap
        cursor_y = cursor_y - row_gap + gap

    open_input_h = metrics.scaled_pixels(28)
    open_btn_w = metrics.scaled_pixels(52)
    open_path_input = pygame.Rect(
        rect.left + pad,
        cursor_y,
        max(40, inner_width - open_btn_w - metrics.scaled_pixels(6)),
        open_input_h,
    )
    open_path_btn = pygame.Rect(
        open_path_input.right + metrics.scaled_pixels(6), cursor_y, open_btn_w, open_input_h
    )
    reset_button = pygame.Rect(rect.left + pad, button_y, inner_width, metrics.button_height)
    return {
        'rect': rect,
        'confirming': False,
        'recent_rows': recent_rows,
        'recent_remove_buttons': recent_remove_buttons,
        'open_path_input': open_path_input,
        'open_path_btn': open_path_btn,
        'reset': reset_button,
        'cancel_reset': None,
        'confirm_reset': None,
    }


def branch_dropdown_widgets(
    size: tuple[int, int], anchor: pygame.Rect, ide: IdeService, metrics: Metrics
) -> BranchDropdownWidgets:
    width, _ = size
    changes = ide.explorer.explorer.git_changes
    pad = metrics.padding
    gap = metrics.gap
    dropdown_width = min(
        max(metrics.branch_dropdown_width, metrics.scaled_pixels(310)), width - 2 * pad
    )
    header_h = metrics.scaled_pixels(20)
    tabs_h = metrics.scaled_pixels(22)
    sync_h = metrics.scaled_pixels(24)
    divider_gap = metrics.scaled_pixels(8)

    if not ide.project.git_branch:
        body_height = metrics.scaled_pixels(46)
        dropdown_height = (
            pad * 2 + header_h + divider_gap + body_height + gap + metrics.button_height
        )
        rect = pygame.Rect(
            anchor.left, anchor.bottom + metrics.scaled_pixels(4), dropdown_width, dropdown_height
        )
        rect = clamp_to_window(rect, size, pad)
        inner_x = rect.left + pad
        inner_w = max(40, rect.width - 2 * pad)
        refresh_rect = pygame.Rect(inner_x + inner_w - header_h, rect.top + pad, header_h, header_h)
        init_repo_rect = pygame.Rect(
            inner_x, rect.bottom - pad - metrics.button_height, inner_w, metrics.button_height
        )
        return {
            'rect': rect,
            'refresh': refresh_rect,
            'init_repo': init_repo_rect,
            'tab_branches': None,
            'tab_stashes': None,
            'fetch': None,
            'pull': None,
            'pull_rebase': None,
            'push': None,
            'filter_input': None,
            'branch_list_area': None,
            'branch_rows': [],
            'branch_row_actions': {},
            'branch_total': 0,
            'branch_capacity': 0,
            'branch_scroll': 0,
            'stash_rows': [],
            'stash_row_actions': {},
            'new_branch_input': None,
            'create_branch': None,
            'stash': None,
            'stash_pop': None,
            'stash_confirm': None,
            'stash_cancel': None,
        }

    confirming_stash = changes.pending_stash_switch_branch is not None
    is_stashes_tab = changes.branch_dropdown_tab == 'stashes'
    visible_capacity = 7
    row_h = metrics.scaled_pixels(26)
    row_gap = metrics.scaled_pixels(3)
    input_h = metrics.scaled_pixels(26)
    footer_h = metrics.scaled_pixels(24)

    if confirming_stash:
        body_h = metrics.scaled_pixels(72)
        dropdown_height = (
            pad * 2 + header_h + gap + sync_h + divider_gap + body_h + gap + metrics.button_height
        )
    elif is_stashes_tab:
        visible_rows = max(1, min(visible_capacity, len(changes.stashes)))
        list_h = visible_rows * row_h + max(0, visible_rows - 1) * row_gap
        dropdown_height = (
            pad * 2
            + header_h
            + gap
            + tabs_h
            + gap
            + sync_h
            + divider_gap
            + list_h
            + divider_gap
            + footer_h
        )
    else:
        branches = changes.filtered_branches()
        visible_rows = max(1, min(visible_capacity, len(branches)))
        list_h = visible_rows * row_h + max(0, visible_rows - 1) * row_gap
        dropdown_height = (
            pad * 2
            + header_h
            + gap
            + tabs_h
            + gap
            + sync_h
            + divider_gap
            + input_h
            + gap
            + list_h
            + divider_gap
            + input_h
            + gap
            + footer_h
        )

    rect = pygame.Rect(
        anchor.left, anchor.bottom + metrics.scaled_pixels(4), dropdown_width, dropdown_height
    )
    rect = clamp_to_window(rect, size, pad)

    inner_x = rect.left + pad
    inner_w = max(40, rect.width - 2 * pad)
    refresh_rect = pygame.Rect(inner_x + inner_w - header_h, rect.top + pad, header_h, header_h)
    cursor_y = rect.top + pad + header_h + gap

    tab_branches: pygame.Rect | None = None
    tab_stashes: pygame.Rect | None = None
    if not confirming_stash:
        tab_half = max(40, inner_w // 2)
        tab_branches = pygame.Rect(inner_x, cursor_y, tab_half, tabs_h)
        tab_stashes = pygame.Rect(tab_branches.right, cursor_y, max(40, inner_w - tab_half), tabs_h)
        cursor_y = tab_branches.bottom + gap

    sync_y = cursor_y
    sync_gap = metrics.scaled_pixels(4)
    rebase_w = metrics.scaled_pixels(36) if inner_w >= metrics.scaled_pixels(230) else 0
    sync_remaining = inner_w - (rebase_w + sync_gap if rebase_w else 0)
    sync_w = max(24, (sync_remaining - 2 * sync_gap) // 3)
    fetch_rect = pygame.Rect(inner_x, sync_y, sync_w, sync_h)
    pull_rect = pygame.Rect(fetch_rect.right + sync_gap, sync_y, sync_w, sync_h)
    pull_rebase: pygame.Rect | None = None
    if rebase_w > 0:
        pull_rebase = pygame.Rect(pull_rect.right + sync_gap, sync_y, rebase_w, sync_h)
        push_left = pull_rebase.right + sync_gap
    else:
        push_left = pull_rect.right + sync_gap
    push_rect = pygame.Rect(push_left, sync_y, max(24, inner_x + inner_w - push_left), sync_h)

    if confirming_stash:
        btn_y = rect.bottom - pad - metrics.button_height
        cancel_w = max(metrics.scaled_pixels(64), int((inner_w - gap) * 0.38))
        confirm_w = max(metrics.scaled_pixels(80), inner_w - gap - cancel_w)
        cancel_rect = pygame.Rect(inner_x, btn_y, cancel_w, metrics.button_height)
        confirm_rect = pygame.Rect(cancel_rect.right + gap, btn_y, confirm_w, metrics.button_height)
        return {
            'rect': rect,
            'refresh': refresh_rect,
            'init_repo': None,
            'tab_branches': None,
            'tab_stashes': None,
            'fetch': fetch_rect,
            'pull': pull_rect,
            'pull_rebase': pull_rebase,
            'push': push_rect,
            'filter_input': None,
            'branch_list_area': None,
            'branch_rows': [],
            'branch_row_actions': {},
            'branch_total': 0,
            'branch_capacity': visible_capacity,
            'branch_scroll': 0,
            'stash_rows': [],
            'stash_row_actions': {},
            'new_branch_input': None,
            'create_branch': None,
            'stash': None,
            'stash_pop': None,
            'stash_confirm': confirm_rect,
            'stash_cancel': cancel_rect,
        }

    cursor_y = sync_y + sync_h + divider_gap

    if is_stashes_tab:
        stashes = changes.stashes
        total_stashes = len(stashes)
        scroll = max(
            0, min(changes.branch_dropdown_scroll, max(0, total_stashes - visible_capacity))
        )
        needs_scroll = total_stashes > visible_capacity
        row_w = max(40, inner_w - (metrics.scaled_pixels(8) if needs_scroll else 0))
        list_top = cursor_y
        stash_rows: list[tuple[str, pygame.Rect]] = []
        stash_row_actions: dict[str, tuple[pygame.Rect, pygame.Rect, pygame.Rect]] = {}
        act_w = metrics.scaled_pixels(36)
        drop_w = metrics.scaled_pixels(20)
        act_h = metrics.scaled_pixels(18)
        act_gap = metrics.scaled_pixels(3)
        for stash in stashes[scroll : scroll + visible_capacity]:
            row_rect = pygame.Rect(inner_x, cursor_y, row_w, row_h)
            stash_rows.append((stash.ref, row_rect))
            btn_y = row_rect.centery - act_h // 2
            drop_rect = pygame.Rect(
                row_rect.right - metrics.scaled_pixels(4) - drop_w, btn_y, drop_w, act_h
            )
            pop_rect = pygame.Rect(drop_rect.left - act_gap - act_w, btn_y, act_w, act_h)
            apply_rect = pygame.Rect(pop_rect.left - act_gap - act_w, btn_y, act_w, act_h)
            stash_row_actions[stash.ref] = (apply_rect, pop_rect, drop_rect)
            cursor_y += row_h + row_gap
        if not stash_rows:
            cursor_y += row_h + row_gap
        list_area = pygame.Rect(
            inner_x, list_top, inner_w, max(row_h, cursor_y - row_gap - list_top)
        )
        cursor_y = list_area.bottom + divider_gap
        stash_rect = pygame.Rect(inner_x, cursor_y, inner_w, footer_h)
        return {
            'rect': rect,
            'refresh': refresh_rect,
            'init_repo': None,
            'tab_branches': tab_branches,
            'tab_stashes': tab_stashes,
            'fetch': fetch_rect,
            'pull': pull_rect,
            'pull_rebase': pull_rebase,
            'push': push_rect,
            'filter_input': None,
            'branch_list_area': list_area,
            'branch_rows': [],
            'branch_row_actions': {},
            'branch_total': total_stashes,
            'branch_capacity': visible_capacity,
            'branch_scroll': scroll,
            'stash_rows': stash_rows,
            'stash_row_actions': stash_row_actions,
            'new_branch_input': None,
            'create_branch': None,
            'stash': stash_rect,
            'stash_pop': None,
            'stash_confirm': None,
            'stash_cancel': None,
        }

    filter_input = pygame.Rect(inner_x, cursor_y, inner_w, input_h)
    cursor_y = filter_input.bottom + gap

    branches = changes.filtered_branches()
    total_branches = len(branches)
    scroll = max(0, min(changes.branch_dropdown_scroll, max(0, total_branches - visible_capacity)))
    needs_scroll = total_branches > visible_capacity
    row_w = max(40, inner_w - (metrics.scaled_pixels(8) if needs_scroll else 0))
    list_top = cursor_y
    branch_rows: list[tuple[str, pygame.Rect]] = []
    branch_row_actions: dict[str, tuple[pygame.Rect, pygame.Rect]] = {}
    merge_w = metrics.scaled_pixels(48)
    del_w = metrics.scaled_pixels(20)
    act_h = metrics.scaled_pixels(18)
    act_gap = metrics.scaled_pixels(3)
    for branch in branches[scroll : scroll + visible_capacity]:
        row_rect = pygame.Rect(inner_x, cursor_y, row_w, row_h)
        branch_rows.append((branch.name, row_rect))
        if not branch.is_current and not branch.is_remote:
            btn_y = row_rect.centery - act_h // 2
            del_rect = pygame.Rect(
                row_rect.right - metrics.scaled_pixels(4) - del_w, btn_y, del_w, act_h
            )
            merge_rect = pygame.Rect(del_rect.left - act_gap - merge_w, btn_y, merge_w, act_h)
            branch_row_actions[branch.name] = (merge_rect, del_rect)
        cursor_y += row_h + row_gap
    if not branch_rows:
        cursor_y += row_h + row_gap
    list_area = pygame.Rect(inner_x, list_top, inner_w, max(row_h, cursor_y - row_gap - list_top))
    cursor_y = list_area.bottom + divider_gap

    create_w = metrics.scaled_pixels(30)
    new_branch_input = pygame.Rect(
        inner_x, cursor_y, max(40, inner_w - create_w - metrics.scaled_pixels(6)), input_h
    )
    create_branch = pygame.Rect(
        new_branch_input.right + metrics.scaled_pixels(6), cursor_y, create_w, input_h
    )
    footer_y = new_branch_input.bottom + gap
    half_w = max(36, (inner_w - sync_gap) // 2)
    stash_rect = pygame.Rect(inner_x, footer_y, half_w, footer_h)
    stash_pop_rect = pygame.Rect(
        stash_rect.right + sync_gap,
        footer_y,
        max(36, inner_x + inner_w - (stash_rect.right + sync_gap)),
        footer_h,
    )
    return {
        'rect': rect,
        'refresh': refresh_rect,
        'init_repo': None,
        'tab_branches': tab_branches,
        'tab_stashes': tab_stashes,
        'fetch': fetch_rect,
        'pull': pull_rect,
        'pull_rebase': pull_rebase,
        'push': push_rect,
        'filter_input': filter_input,
        'branch_list_area': list_area,
        'branch_rows': branch_rows,
        'branch_row_actions': branch_row_actions,
        'branch_total': total_branches,
        'branch_capacity': visible_capacity,
        'branch_scroll': scroll,
        'stash_rows': [],
        'stash_row_actions': {},
        'new_branch_input': new_branch_input,
        'create_branch': create_branch,
        'stash': stash_rect,
        'stash_pop': stash_pop_rect,
        'stash_confirm': None,
        'stash_cancel': None,
    }


def _role_picker_option_count(ide: IdeService, role: str | None) -> int:
    if role is None or role not in AGENT_ROLES:
        return 0
    # 1 for "Use Config Default" + (1 for "None / Disabled" on Vision/Audio) + available configs.
    count = 1 + (1 if role in OPTIONAL_AGENT_ROLES else 0) + len(ide.connection.available_configs)
    return min(8, count)


def connection_dropdown_widgets(
    size: tuple[int, int], anchor: pygame.Rect, ide: IdeService, metrics: Metrics
) -> ConnectionDropdownWidgets:
    width, height = size
    info = ide.connection
    editing = ide.workspace.connection_editing
    pad = metrics.padding
    gap = metrics.gap
    dw = min(max(metrics.connection_dropdown_width, metrics.scaled_pixels(410)), width - 2 * pad)

    if editing:
        header_h = metrics.scaled_pixels(40)
        security_h = metrics.scaled_pixels(16)
        label_h = metrics.scaled_pixels(16)
        input_h = metrics.scaled_pixels(28)
        field_gap = metrics.scaled_pixels(8)
        divider_gap = metrics.scaled_pixels(12)
        dh = (
            pad * 2
            + header_h
            + security_h
            + divider_gap
            + 4 * (label_h + metrics.scaled_pixels(2) + input_h)
            + 3 * field_gap
            + gap * 2
            + metrics.button_height
        )
    else:
        line_h = metrics.scaled_pixels(19)
        header_h = metrics.scaled_pixels(38)
        ep_section_h = metrics.scaled_pixels(18)
        ep_row_h = metrics.scaled_pixels(20)
        ep_row_gap = metrics.scaled_pixels(2)
        visible_ep_count = min(4, len(info.endpoints))
        endpoints_block_h = (
            ep_section_h
            + visible_ep_count * ep_row_h
            + max(0, visible_ep_count - 1) * ep_row_gap
            + metrics.scaled_pixels(8)
            if visible_ep_count > 0
            else 0
        )
        section_h = metrics.scaled_pixels(20)
        role_h = metrics.scaled_pixels(25)
        role_gap = metrics.scaled_pixels(3)
        option_h = metrics.scaled_pixels(22)
        option_gap = metrics.scaled_pixels(2)
        open_role = ide.workspace.connection_role_picker
        opt_count = _role_picker_option_count(ide, open_role)
        picker_block_h = (
            (metrics.scaled_pixels(6) + opt_count * option_h + max(0, opt_count - 1) * option_gap)
            if opt_count > 0
            else 0
        )
        roles_block_h = (
            section_h
            + len(AGENT_ROLES) * role_h
            + max(0, len(AGENT_ROLES) - 1) * role_gap
            + picker_block_h
        )
        mcp_count = max(1, min(3, len(info.mcp_servers)))
        info_block_h = (
            metrics.scaled_pixels(10)
            + line_h * 2  # SKILLS header + line
            + metrics.scaled_pixels(4)
            + line_h * (1 + mcp_count)  # MCP header + servers
        )
        dh = (
            pad * 2
            + header_h
            + metrics.scaled_pixels(8)
            + endpoints_block_h
            + roles_block_h
            + info_block_h
            + gap
            + metrics.button_height
        )
        max_h = max(metrics.scaled_pixels(240), height - anchor.bottom - pad * 2)
        dh = min(dh, max_h)

    rect = pygame.Rect(0, anchor.bottom + metrics.scaled_pixels(4), dw, dh)
    rect.centerx = anchor.centerx
    rect = clamp_to_window(rect, size, pad)

    inner_x = rect.left + pad
    inner_w = max(40, rect.width - 2 * pad)
    btn_y = rect.bottom - pad - metrics.button_height

    if editing:
        cursor_y = (
            rect.top
            + pad
            + metrics.scaled_pixels(40)
            + metrics.scaled_pixels(16)
            + metrics.scaled_pixels(12)
        )
        label_h = metrics.scaled_pixels(16)
        input_h = metrics.scaled_pixels(28)
        field_gap = metrics.scaled_pixels(8)

        host_input = pygame.Rect(
            inner_x, cursor_y + label_h + metrics.scaled_pixels(2), inner_w, input_h
        )
        cursor_y = host_input.bottom + field_gap
        api_key_input = pygame.Rect(
            inner_x, cursor_y + label_h + metrics.scaled_pixels(2), inner_w, input_h
        )
        cursor_y = api_key_input.bottom + field_gap
        default_model_input = pygame.Rect(
            inner_x, cursor_y + label_h + metrics.scaled_pixels(2), inner_w, input_h
        )
        cursor_y = default_model_input.bottom + field_gap
        thinking_model_input = pygame.Rect(
            inner_x, cursor_y + label_h + metrics.scaled_pixels(2), inner_w, input_h
        )

        back_w = max(metrics.scaled_pixels(64), int((inner_w - gap) * 0.34))
        save_w = max(metrics.scaled_pixels(96), inner_w - gap - back_w)
        edit_toggle = pygame.Rect(inner_x, btn_y, back_w, metrics.button_height)
        save_rect = pygame.Rect(edit_toggle.right + gap, btn_y, save_w, metrics.button_height)
        return {
            'rect': rect,
            'editing': True,
            'edit_toggle': edit_toggle,
            'refresh': save_rect,
            'open_config': None,
            'reset_roles': None,
            'endpoint_rows': [],
            'role_rows': [],
            'role_options': [],
            'save': save_rect,
            'host_input': host_input,
            'api_key_input': api_key_input,
            'default_model_input': default_model_input,
            'thinking_model_input': thinking_model_input,
        }

    header_h = metrics.scaled_pixels(38)
    ep_section_h = metrics.scaled_pixels(18)
    ep_row_h = metrics.scaled_pixels(20)
    ep_row_gap = metrics.scaled_pixels(2)
    section_h = metrics.scaled_pixels(20)
    role_h = metrics.scaled_pixels(25)
    role_gap = metrics.scaled_pixels(3)
    option_h = metrics.scaled_pixels(22)
    option_gap = metrics.scaled_pixels(2)

    content_limit = btn_y - gap
    cursor_y = rect.top + pad + header_h + metrics.scaled_pixels(8)

    endpoint_rows: list[tuple[int, pygame.Rect]] = []
    visible_endpoints = info.endpoints[:4]
    if visible_endpoints and cursor_y + ep_section_h + ep_row_h <= content_limit:
        cursor_y += ep_section_h
        for ep_idx, _ep in enumerate(visible_endpoints):
            if cursor_y + ep_row_h > content_limit:
                break
            ep_rect = pygame.Rect(inner_x, cursor_y, inner_w, ep_row_h)
            endpoint_rows.append((ep_idx, ep_rect))
            cursor_y = ep_rect.bottom + ep_row_gap
        if endpoint_rows:
            cursor_y = endpoint_rows[-1][1].bottom + metrics.scaled_pixels(8)

    reset_roles: pygame.Rect | None = None
    if ide.workspace.agent_config_overrides and cursor_y + section_h <= content_limit:
        reset_w = metrics.scaled_pixels(54)
        reset_h = metrics.scaled_pixels(18)
        reset_roles = pygame.Rect(inner_x + inner_w - reset_w, cursor_y, reset_w, reset_h)
    cursor_y += section_h

    role_rows: list[tuple[str, pygame.Rect]] = []
    role_options: list[tuple[str, str | None, bool, pygame.Rect]] = []
    open_role = ide.workspace.connection_role_picker

    for role in AGENT_ROLES:
        if cursor_y + role_h > content_limit:
            break
        row_rect = pygame.Rect(inner_x, cursor_y, inner_w, role_h)
        role_rows.append((role, row_rect))
        cursor_y = row_rect.bottom + role_gap

        if open_role == role:
            opt_indent = metrics.scaled_pixels(10)
            opt_x = inner_x + opt_indent
            opt_w = max(40, inner_w - opt_indent)
            cursor_y += metrics.scaled_pixels(2)
            choices: list[tuple[str | None, bool]] = [(None, True)]
            if role in OPTIONAL_AGENT_ROLES:
                choices.append((None, False))
            for cfg_name, _model_name in info.available_configs:
                choices.append((cfg_name, False))
            for opt_val, is_default_reset in choices[:8]:
                if cursor_y + option_h > content_limit:
                    break
                opt_rect = pygame.Rect(opt_x, cursor_y, opt_w, option_h)
                role_options.append((role, opt_val, is_default_reset, opt_rect))
                cursor_y = opt_rect.bottom + option_gap
            cursor_y += metrics.scaled_pixels(2)

    # 3 balanced footer buttons: Config | Credentials | Reload
    col_w = max(metrics.scaled_pixels(64), (inner_w - 2 * gap) // 3)
    open_config_rect = pygame.Rect(inner_x, btn_y, col_w, metrics.button_height)
    edit_toggle = pygame.Rect(open_config_rect.right + gap, btn_y, col_w, metrics.button_height)
    refresh_w = max(metrics.scaled_pixels(64), inner_x + inner_w - (edit_toggle.right + gap))
    refresh = pygame.Rect(edit_toggle.right + gap, btn_y, refresh_w, metrics.button_height)
    return {
        'rect': rect,
        'editing': False,
        'edit_toggle': edit_toggle,
        'refresh': refresh,
        'open_config': open_config_rect,
        'reset_roles': reset_roles,
        'endpoint_rows': endpoint_rows,
        'role_rows': role_rows,
        'role_options': role_options,
        'save': None,
        'host_input': None,
        'api_key_input': None,
        'default_model_input': None,
        'thinking_model_input': None,
    }


def system_dropdown_widgets(
    size: tuple[int, int], anchor: pygame.Rect, metrics: Metrics
) -> SystemDropdownWidgets:
    width, _ = size
    dropdown_width = min(metrics.system_dropdown_width, width - 2 * metrics.padding)
    header_height = metrics.scaled_pixels(22)
    divider_gap = metrics.scaled_pixels(10)
    metric_block_height = (
        metrics.scaled_pixels(18) + metrics.scaled_pixels(4) + metrics.scaled_pixels(7)
    )
    metric_gap = metrics.scaled_pixels(10)
    network_section_height = (
        metrics.scaled_pixels(18) + metrics.scaled_pixels(2) + 2 * metrics.scaled_pixels(20)
    )
    agent_stat_block_height = 2 * metrics.scaled_pixels(18)
    agent_stat_gap = metrics.scaled_pixels(6)
    agent_section_height = (
        metrics.scaled_pixels(20)
        + metrics.scaled_pixels(4)
        + 3 * agent_stat_block_height
        + 2 * agent_stat_gap
    )
    dropdown_height = (
        metrics.padding * 2
        + header_height
        + divider_gap
        + 2 * metric_block_height
        + 2 * metric_gap
        + network_section_height
        + divider_gap
        + agent_section_height
        + metrics.gap
        + metrics.button_height
    )
    rect = pygame.Rect(0, anchor.bottom + metrics.scaled_pixels(4), dropdown_width, dropdown_height)
    rect.right = anchor.right
    rect = clamp_to_window(rect, size, metrics.padding)

    button_y = rect.bottom - metrics.padding - metrics.button_height
    refresh = pygame.Rect(
        rect.left + metrics.padding,
        button_y,
        rect.width - 2 * metrics.padding,
        metrics.button_height,
    )
    return {'rect': rect, 'refresh': refresh}


def deviation_inspector_widgets(
    size: tuple[int, int], metrics: Metrics
) -> DeviationInspectorWidgets:
    shell = modal_shell_geometry(size, metrics)
    ack_w = metrics.scaled_pixels(126)
    ack_btn = pygame.Rect(
        shell.rect.right - shell.pad - ack_w, shell.footer_y, ack_w, metrics.button_height
    )
    plan_fix_w = metrics.scaled_pixels(90)
    explain_w = metrics.scaled_pixels(78)
    save_axiom_w = metrics.scaled_pixels(84)
    available_actions_w = max(160, ack_btn.left - shell.next_button.right - 4 * metrics.gap)
    desired_w = plan_fix_w + explain_w + save_axiom_w
    if desired_w > available_actions_w:
        scale_ratio = available_actions_w / max(1, desired_w)
        plan_fix_w = max(52, int(plan_fix_w * scale_ratio))
        explain_w = max(48, int(explain_w * scale_ratio))
        save_axiom_w = max(52, available_actions_w - plan_fix_w - explain_w)
    plan_fix_btn = pygame.Rect(
        ack_btn.left - metrics.gap - plan_fix_w, shell.footer_y, plan_fix_w, metrics.button_height
    )
    explain_btn = pygame.Rect(
        plan_fix_btn.left - metrics.gap - explain_w,
        shell.footer_y,
        explain_w,
        metrics.button_height,
    )
    save_axiom_btn = pygame.Rect(
        max(shell.next_button.right + metrics.gap, explain_btn.left - metrics.gap - save_axiom_w),
        shell.footer_y,
        save_axiom_w,
        metrics.button_height,
    )

    body_h = max(80, shell.footer_y - metrics.scaled_pixels(12) - shell.content_top)
    body_rect = pygame.Rect(
        shell.rect.left + shell.pad, shell.content_top, shell.rect.width - 2 * shell.pad, body_h
    )
    return {
        'rect': shell.rect,
        'body': body_rect,
        'close': shell.close_button,
        'prev_button': shell.prev_button,
        'next_button': shell.next_button,
        'save_axiom': save_axiom_btn,
        'explain': explain_btn,
        'plan_fix': plan_fix_btn,
        'acknowledge': ack_btn,
    }


def question_inspector_widgets(
    size: tuple[int, int],
    ide: IdeService,  # noqa: ARG001
    metrics: Metrics,
) -> QuestionInspectorWidgets:
    shell = modal_shell_geometry(size, metrics, preferred_height=560)
    btn_h = metrics.button_height

    submit_w = metrics.scaled_pixels(94)
    submit_btn = pygame.Rect(
        shell.rect.right - shell.pad - submit_w, shell.footer_y, submit_w, btn_h
    )
    rec_w = metrics.scaled_pixels(116)
    recommended_btn = pygame.Rect(
        max(shell.next_button.right + metrics.gap, submit_btn.left - metrics.gap - rec_w),
        shell.footer_y,
        min(rec_w, max(60, submit_btn.left - shell.next_button.right - 2 * metrics.gap)),
        btn_h,
    )

    inner_w = shell.rect.width - 2 * shell.pad
    available_h = max(0, shell.footer_y - shell.content_top - 2 * metrics.gap)
    preferred_answer_h = metrics.scaled_pixels(72)
    answer_h = min(preferred_answer_h, max(metrics.input_height, available_h // 3))
    answer_y = shell.footer_y - metrics.gap - answer_h
    answer_field = pygame.Rect(shell.rect.left + shell.pad, answer_y, inner_w, answer_h)

    body_bottom = answer_y - metrics.gap
    body_h = max(48, body_bottom - shell.content_top)
    body_rect = pygame.Rect(shell.rect.left + shell.pad, shell.content_top, inner_w, body_h)
    return {
        'rect': shell.rect,
        'body': body_rect,
        'close': shell.close_button,
        'prev_button': shell.prev_button,
        'next_button': shell.next_button,
        'recommended_button': recommended_btn,
        'submit_button': submit_btn,
        'answer_field': answer_field,
    }


def diagram_inspector_widgets(size: tuple[int, int], metrics: Metrics) -> DiagramInspectorWidgets:
    width, height = size
    outer_margin = metrics.top_bar_height + metrics.padding
    modal_w = max(420, width - 2 * outer_margin)
    modal_h = max(300, height - 2 * outer_margin)
    rect = pygame.Rect(0, 0, modal_w, modal_h)
    rect.center = (width // 2, height // 2)
    rect = clamp_to_window(rect, size, metrics.padding)

    pad = metrics.scaled_pixels(MODAL_PADDING_PX)
    header_h = metrics.scaled_pixels(MODAL_HEADER_HEIGHT_PX)
    close_size = metrics.scaled_pixels(MODAL_CLOSE_SIZE_PX)
    close_button = pygame.Rect(
        rect.right - pad - close_size,
        rect.top + (header_h - close_size) // 2,
        close_size,
        close_size,
    )
    btn_h = max(20, close_button.height)
    btn_y = close_button.top
    gap = metrics.scaled_pixels(6)

    copy_w = close_button.width
    copy_btn = pygame.Rect(close_button.left - gap - copy_w, btn_y, copy_w, btn_h)

    zoom_btn_w = metrics.scaled_pixels(26)
    zoom_reset_w = metrics.scaled_pixels(50)
    zoom_in_btn = pygame.Rect(copy_btn.left - gap - zoom_btn_w, btn_y, zoom_btn_w, btn_h)
    zoom_reset_btn = pygame.Rect(
        zoom_in_btn.left - metrics.scaled_pixels(3) - zoom_reset_w, btn_y, zoom_reset_w, btn_h
    )
    zoom_out_btn = pygame.Rect(
        zoom_reset_btn.left - metrics.scaled_pixels(3) - zoom_btn_w, btn_y, zoom_btn_w, btn_h
    )
    source_w = metrics.scaled_pixels(68)
    source_btn = pygame.Rect(zoom_out_btn.left - gap - source_w, btn_y, source_w, btn_h)

    body_pad = metrics.scaled_pixels(8)
    footer_h = metrics.scaled_pixels(24)
    body_top = rect.top + header_h + metrics.scaled_pixels(6)
    body_bottom = rect.bottom - footer_h - metrics.scaled_pixels(4)
    body_rect = pygame.Rect(
        rect.left + body_pad,
        body_top,
        max(120, rect.width - 2 * body_pad),
        max(120, body_bottom - body_top),
    )
    return {
        'rect': rect,
        'body': body_rect,
        'close': close_button,
        'zoom_out': zoom_out_btn,
        'zoom_reset': zoom_reset_btn,
        'zoom_in': zoom_in_btn,
        'source_toggle': source_btn,
        'copy_button': copy_btn,
        'link_buttons': [],
    }
