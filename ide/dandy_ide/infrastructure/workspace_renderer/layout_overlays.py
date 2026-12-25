import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.palette import PALETTE_FILTER_ORDER, PaletteCategory
from dandy_ide.infrastructure.workspace_renderer.constants import PALETTE_MAX_HEIGHT_RATIO
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    BranchDropdownWidgets,
    ConnectionDropdownWidgets,
    DeviationInspectorWidgets,
    PaletteWidgets,
    ProjectDropdownWidgets,
    QuestionInspectorWidgets,
    RepoSearchWidgets,
    SystemDropdownWidgets,
    clamp_to_window,
)
from dandy_ide.infrastructure.workspace_renderer.metrics import Metrics
from dandy_ide.infrastructure.workspace_renderer.modal_window import modal_shell_geometry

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
            'open_path_input': None,
            'open_path_btn': None,
            'reset': None,
            'cancel_reset': cancel_reset,
            'confirm_reset': confirm_reset,
        }

    cursor_y = rect.top + pad + title_height + path_height + divider_gap
    recent_rows: list[tuple[str, pygame.Rect]] = []
    if recent_list:
        section_h = metrics.scaled_pixels(16)
        row_h = metrics.scaled_pixels(30)
        row_gap = metrics.scaled_pixels(3)
        cursor_y += section_h + metrics.scaled_pixels(4)
        for project_path in recent_list:
            recent_rows.append(
                (project_path, pygame.Rect(rect.left + pad, cursor_y, inner_width, row_h))
            )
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
    dropdown_width = min(metrics.branch_dropdown_width, width - 2 * pad)
    header_h = metrics.scaled_pixels(20)
    sync_h = metrics.scaled_pixels(26)
    divider_gap = metrics.scaled_pixels(10)
    confirming_stash = changes.pending_stash_switch_branch is not None

    if confirming_stash:
        body_h = metrics.scaled_pixels(72)
        dropdown_height = (
            pad * 2 + header_h + gap + sync_h + divider_gap + body_h + gap + metrics.button_height
        )
    else:
        branches = changes.filtered_branches()
        visible_rows = max(1, min(7, len(branches)))
        row_h = metrics.scaled_pixels(26)
        row_gap = metrics.scaled_pixels(3)
        list_h = visible_rows * row_h + max(0, visible_rows - 1) * row_gap
        input_h = metrics.scaled_pixels(28)
        footer_h = metrics.scaled_pixels(26)
        dropdown_height = (
            pad * 2
            + header_h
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
    sync_y = rect.top + pad + header_h + gap
    sync_gap = metrics.scaled_pixels(6)
    sync_w = max(24, (inner_w - 2 * sync_gap) // 3)
    fetch_rect = pygame.Rect(inner_x, sync_y, sync_w, sync_h)
    pull_rect = pygame.Rect(fetch_rect.right + sync_gap, sync_y, sync_w, sync_h)
    push_rect = pygame.Rect(
        pull_rect.right + sync_gap,
        sync_y,
        max(24, inner_x + inner_w - (pull_rect.right + sync_gap)),
        sync_h,
    )

    if confirming_stash:
        btn_y = rect.bottom - pad - metrics.button_height
        cancel_w = max(metrics.scaled_pixels(64), int((inner_w - gap) * 0.38))
        confirm_w = max(metrics.scaled_pixels(80), inner_w - gap - cancel_w)
        cancel_rect = pygame.Rect(inner_x, btn_y, cancel_w, metrics.button_height)
        confirm_rect = pygame.Rect(cancel_rect.right + gap, btn_y, confirm_w, metrics.button_height)
        return {
            'rect': rect,
            'fetch': fetch_rect,
            'pull': pull_rect,
            'push': push_rect,
            'filter_input': None,
            'branch_rows': [],
            'new_branch_input': None,
            'create_branch': None,
            'stash': None,
            'stash_pop': None,
            'stash_confirm': confirm_rect,
            'stash_cancel': cancel_rect,
        }

    cursor_y = sync_y + sync_h + divider_gap
    input_h = metrics.scaled_pixels(28)
    filter_input = pygame.Rect(inner_x, cursor_y, inner_w, input_h)
    cursor_y = filter_input.bottom + gap

    row_h = metrics.scaled_pixels(26)
    row_gap = metrics.scaled_pixels(3)
    branches = changes.filtered_branches()
    scroll = max(0, min(changes.branch_dropdown_scroll, max(0, len(branches) - 7)))
    branch_rows: list[tuple[str, pygame.Rect]] = []
    for branch in branches[scroll : scroll + 7]:
        branch_rows.append((branch.name, pygame.Rect(inner_x, cursor_y, inner_w, row_h)))
        cursor_y += row_h + row_gap
    if not branch_rows:
        cursor_y += row_h + row_gap
    cursor_y = cursor_y - row_gap + divider_gap

    create_w = metrics.scaled_pixels(30)
    new_branch_input = pygame.Rect(
        inner_x, cursor_y, max(40, inner_w - create_w - metrics.scaled_pixels(6)), input_h
    )
    create_branch = pygame.Rect(
        new_branch_input.right + metrics.scaled_pixels(6), cursor_y, create_w, input_h
    )
    footer_h = metrics.scaled_pixels(26)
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
        'fetch': fetch_rect,
        'pull': pull_rect,
        'push': push_rect,
        'filter_input': filter_input,
        'branch_rows': branch_rows,
        'new_branch_input': new_branch_input,
        'create_branch': create_branch,
        'stash': stash_rect,
        'stash_pop': stash_pop_rect,
        'stash_confirm': None,
        'stash_cancel': None,
    }


def connection_dropdown_widgets(
    size: tuple[int, int], anchor: pygame.Rect, ide: IdeService, metrics: Metrics
) -> ConnectionDropdownWidgets:
    width, _ = size
    info = ide.connection
    editing = ide.workspace.connection_editing
    pad = metrics.padding
    gap = metrics.gap
    dw = min(max(metrics.connection_dropdown_width, metrics.scaled_pixels(360)), width - 2 * pad)

    if editing:
        header_h = metrics.scaled_pixels(40)
        label_h = metrics.scaled_pixels(16)
        input_h = metrics.scaled_pixels(28)
        field_gap = metrics.scaled_pixels(8)
        divider_gap = metrics.scaled_pixels(12)
        dh = (
            pad * 2
            + header_h
            + divider_gap
            + 4 * (label_h + metrics.scaled_pixels(2) + input_h)
            + 3 * field_gap
            + gap * 2
            + metrics.button_height
        )
    else:
        line_count = (
            6 + max(1, len(info.models)) + max(1, len(info.skills)) + max(1, len(info.mcp_servers))
        )
        dh = pad * 2 + line_count * metrics.scaled_pixels(20) + metrics.button_height + gap * 2

    rect = pygame.Rect(0, anchor.bottom + metrics.scaled_pixels(4), dw, dh)
    rect.centerx = anchor.centerx
    rect = clamp_to_window(rect, size, pad)

    inner_x = rect.left + pad
    inner_w = max(40, rect.width - 2 * pad)
    btn_y = rect.bottom - pad - metrics.button_height

    if editing:
        cursor_y = rect.top + pad + metrics.scaled_pixels(40) + metrics.scaled_pixels(12)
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
            'save': save_rect,
            'host_input': host_input,
            'api_key_input': api_key_input,
            'default_model_input': default_model_input,
            'thinking_model_input': thinking_model_input,
        }

    edit_w = max(metrics.scaled_pixels(88), (inner_w - gap) // 2)
    refresh_w = max(metrics.scaled_pixels(72), inner_w - gap - edit_w)
    edit_toggle = pygame.Rect(inner_x, btn_y, edit_w, metrics.button_height)
    refresh = pygame.Rect(edit_toggle.right + gap, btn_y, refresh_w, metrics.button_height)
    return {
        'rect': rect,
        'editing': False,
        'edit_toggle': edit_toggle,
        'refresh': refresh,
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
    ack_w = metrics.scaled_pixels(132)
    ack_btn = pygame.Rect(
        shell.rect.right - shell.pad - ack_w, shell.footer_y, ack_w, metrics.button_height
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
