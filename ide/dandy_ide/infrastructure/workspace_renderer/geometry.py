from collections.abc import Sequence
from dataclasses import dataclass
from typing import TypedDict

import pygame

from dandy_ide.domain.workspace import PanelViewState
from dandy_ide.infrastructure.workspace_renderer.metrics import Metrics


class ExploreWidgets(TypedDict, total=False):
    view_state: PanelViewState
    compact_recent_mode: str
    compact_recent_area: pygame.Rect
    compact_recent_rows: list[tuple[str, pygame.Rect]]
    compact_recent_capacity: int
    compact_recent_scroll: int
    compact_changes_footer: pygame.Rect | None
    tree_pane: pygame.Rect
    splitter: pygame.Rect
    viewer_pane: pygame.Rect
    mode_files: pygame.Rect
    mode_changes: pygame.Rect
    mode_history: pygame.Rect | None
    new_file: pygame.Rect | None
    search: pygame.Rect
    file_action_bar: pygame.Rect | None
    file_action_input: pygame.Rect | None
    tree_list: pygame.Rect
    list_total: int
    list_capacity: int
    list_scroll: int
    tree_rows: list[tuple[str, bool, pygame.Rect]]
    tree_row_actions: dict[str, tuple[pygame.Rect, pygame.Rect]]
    delete_banner: pygame.Rect | None
    delete_confirm: pygame.Rect | None
    delete_cancel: pygame.Rect | None
    change_rows: list[tuple[str, str, pygame.Rect]]
    change_row_actions: dict[str, tuple[pygame.Rect, pygame.Rect | None, pygame.Rect]]
    section_actions: list[tuple[str, pygame.Rect]]
    repo_op_banner: pygame.Rect | None
    repo_op_continue: pygame.Rect | None
    repo_op_abort: pygame.Rect | None
    git_init_btn: pygame.Rect | None
    commit_rows: list[tuple[str, pygame.Rect]]
    history_load_more: pygame.Rect | None
    commit_panel: pygame.Rect | None
    commit_input: pygame.Rect | None
    commit_ai_btn: pygame.Rect | None
    commit_amend_btn: pygame.Rect | None
    commit_submit_btn: pygame.Rect | None
    commit_undo_btn: pygame.Rect | None
    discard_banner: pygame.Rect | None
    discard_confirm: pygame.Rect | None
    discard_cancel: pygame.Rect | None
    viewer_header: pygame.Rect
    diff_view_toggle: pygame.Rect | None
    diff_split_toggle: pygame.Rect | None
    stage_lines_btn: pygame.Rect | None
    prev_hunk: pygame.Rect | None
    next_hunk: pygame.Rect | None
    stage_hunk: pygame.Rect | None
    discard_hunk: pygame.Rect | None
    inline_hunk_buttons: list[tuple[int, pygame.Rect, pygame.Rect | None]]
    conflict_ours: pygame.Rect | None
    conflict_theirs: pygame.Rect | None
    conflict_resolved: pygame.Rect | None
    commit_action_branch: pygame.Rect | None
    commit_action_cherry: pygame.Rect | None
    commit_action_revert: pygame.Rect | None
    commit_files_bar: pygame.Rect | None
    commit_file_chips: list[tuple[str | None, pygame.Rect]]
    gutter_peek_bar: pygame.Rect | None
    gutter_peek_prev: pygame.Rect | None
    gutter_peek_next: pygame.Rect | None
    gutter_peek_revert: pygame.Rect | None
    gutter_peek_close: pygame.Rect | None
    image_zoom_in: pygame.Rect | None
    image_zoom_reset: pygame.Rect | None
    image_zoom_out: pygame.Rect | None
    image_backdrop: pygame.Rect | None
    image_source_toggle: pygame.Rect | None
    md_mode_read: pygame.Rect | None
    md_mode_source: pygame.Rect | None
    md_outline_toggle: pygame.Rect | None
    edit_toggle: pygame.Rect | None
    edit_save: pygame.Rect | None
    edit_done: pygame.Rect | None
    link_buttons: list[tuple[object, pygame.Rect]]
    diagram_toggle_buttons: list[tuple[str, pygame.Rect]]
    diagram_expand_buttons: list[tuple[str, str, pygame.Rect]]
    markdown_checkboxes: list[tuple[int, pygame.Rect]]
    markdown_blocks: list[tuple[int, pygame.Rect]]
    markdown_outline_rows: list[tuple[int, pygame.Rect]]
    markdown_doc_area: pygame.Rect | None
    conflict_bar: pygame.Rect | None
    conflict_reload: pygame.Rect | None
    conflict_keep: pygame.Rect | None
    unsaved_bar: pygame.Rect | None
    unsaved_save: pygame.Rect | None
    unsaved_discard: pygame.Rect | None
    unsaved_cancel: pygame.Rect | None
    find_bar: pygame.Rect | None
    find_input: pygame.Rect | None
    find_case: pygame.Rect | None
    find_prev: pygame.Rect | None
    find_next: pygame.Rect | None
    find_close: pygame.Rect | None
    goto_bar: pygame.Rect | None
    goto_input: pygame.Rect | None
    goto_submit: pygame.Rect | None
    goto_close: pygame.Rect | None
    viewer_body: pygame.Rect
    image_canvas: pygame.Rect | None
    gutter: pygame.Rect
    code_area: pygame.Rect
    h_scrollbar: pygame.Rect


class DiscoverWidgets(TypedDict, total=False):
    view_state: PanelViewState
    compact_area: pygame.Rect
    new_chat: pygame.Rect
    toggle_archived: pygame.Rect
    sidebar_pane: pygame.Rect
    chat_pane: pygame.Rect
    search: pygame.Rect
    list_area: pygame.Rect
    list_total: int
    list_capacity: int
    chat_rows: list[tuple[str, pygame.Rect]]
    section_dividers: list[tuple[str, pygame.Rect]]
    chat_header: pygame.Rect
    messages_area: pygame.Rect
    target_messages_width: int
    pending_image_bar: pygame.Rect
    attach_image: pygame.Rect
    input: pygame.Rect
    send: pygame.Rect
    remove_pending_image_buttons: list[tuple[int, pygame.Rect]]
    remove_pending_file_buttons: list[tuple[int, pygame.Rect]]
    link_buttons: list[tuple[object, pygame.Rect]]
    diagram_toggle_buttons: list[tuple[str, pygame.Rect]]
    diagram_expand_buttons: list[tuple[str, str, pygame.Rect]]
    user_message_rects: list[tuple[int, pygame.Rect]]


class SpecWidgets(TypedDict, total=False):
    view_state: PanelViewState
    compact_area: pygame.Rect
    compact_rows: list[tuple[str, pygame.Rect]]
    new_spec: pygame.Rect
    toggle_archived: pygame.Rect
    search: pygame.Rect
    list_pane: pygame.Rect
    detail_pane: pygame.Rect
    detail_viewport: pygame.Rect
    detail_total: int
    detail_capacity: int
    detail_scroll: int
    edit_end_state_span: tuple[int, int] | None
    edit_context_span: tuple[int, int] | None
    target_inner_width: int
    target_card_width: int
    spec_rows: list[tuple[str, pygame.Rect]]
    section_dividers: list[tuple[str, pygame.Rect]]
    spec_list_area: pygame.Rect
    spec_list_total: int
    spec_list_capacity: int
    spec_list_scroll: int
    detail_header: pygame.Rect
    new_end_state_header: pygame.Rect
    new_spec_name_header: pygame.Rect
    new_spec_images_header: pygame.Rect
    end_state_field: pygame.Rect
    spec_name_field: pygame.Rect
    attach_spec_image: pygame.Rect
    spec_pending_image_bar: pygame.Rect
    remove_spec_image_buttons: list[tuple[int, pygame.Rect]]
    remove_spec_file_buttons: list[tuple[int, pygame.Rect]]
    submit_spec: pygame.Rect
    spec_mode_switch: pygame.Rect
    spec_mode_auto: pygame.Rect
    spec_mode_quick: pygame.Rect
    spec_mode_full: pygame.Rect
    spec_images_header: pygame.Rect
    spec_images_box: pygame.Rect
    divider_spec_images_y: int
    divider_timing_y: int
    timing_header: pygame.Rect
    timing_box: pygame.Rect
    timing_rows: list[tuple[str, str]]
    all_archived: bool
    archive_btn: pygame.Rect
    remake_btn: pygame.Rect
    ask_questions: pygame.Rect
    convert_to_full: pygame.Rect
    generate_plans: pygame.Rect
    status_btn: pygame.Rect
    duration_pill: pygame.Rect
    quick_badge: pygame.Rect
    edit_spec_name: pygame.Rect
    source_chat_btn: pygame.Rect
    completion_summary_header: pygame.Rect
    completion_summary_box: pygame.Rect
    completion_summary_markdown: object | None
    divider_summary_end_y: int
    end_state_header: pygame.Rect
    end_state_box: pygame.Rect
    divider_end_zero_y: int
    divider_criteria_context_y: int
    classifying_header: pygame.Rect
    classifying_box: pygame.Rect
    question_banner: pygame.Rect
    question_action: pygame.Rect
    context_header: pygame.Rect
    context_box: pygame.Rect
    divider_context_next_y: int
    quick_summary_header: pygame.Rect
    quick_summary_box: pygame.Rect
    zero_state_header: pygame.Rect
    regenerate_zero_state: pygame.Rect
    zero_state_box: pygame.Rect
    divider_zero_criteria_y: int
    criteria_header: pygame.Rect
    validate_criteria: pygame.Rect
    suggest_criteria: pygame.Rect
    criteria_box: pygame.Rect
    criteria_rows: list[tuple[int, pygame.Rect]]
    criteria_row_lines: dict[int, list[str]]
    criteria_markdown: dict[int, object]
    end_state_markdown: object | None
    zero_state_markdown: object | None
    context_markdown: object | None
    link_buttons: list[tuple[object, pygame.Rect]]
    diagram_toggle_buttons: list[tuple[str, pygame.Rect]]
    diagram_expand_buttons: list[tuple[str, str, pygame.Rect]]
    criteria_total: int
    criteria_capacity: int
    criteria_scroll: int
    criterion_field: pygame.Rect
    add_criterion: pygame.Rect


class PlanWidgets(TypedDict, total=False):
    view_state: PanelViewState
    compact_area: pygame.Rect
    compact_rows: list[tuple[str, pygame.Rect]]
    locked: bool
    open_spec: pygame.Rect
    new_plan: pygame.Rect
    toggle_archived: pygame.Rect
    search: pygame.Rect
    list_pane: pygame.Rect
    detail_pane: pygame.Rect
    detail_viewport: pygame.Rect
    detail_total: int
    detail_capacity: int
    detail_scroll: int
    edit_state_span: tuple[int, int] | None
    target_inner_width: int
    target_card_width: int
    plan_rows: list[tuple[str, pygame.Rect]]
    section_dividers: list[tuple[str, pygame.Rect]]
    plan_list_area: pygame.Rect
    plan_list_total: int
    plan_list_capacity: int
    plan_list_scroll: int
    detail_header: pygame.Rect
    new_plan_name_header: pygame.Rect
    new_plan_state_header: pygame.Rect
    new_plan_name: pygame.Rect
    new_plan_state: pygame.Rect
    submit_plan: pygame.Rect
    all_archived: bool
    archive_btn: pygame.Rect
    generate_tasks: pygame.Rect
    halt_agent: pygame.Rect
    cancel_approval_btn: pygame.Rect
    approve_btn: pygame.Rect
    status_btn: pygame.Rect
    duration_pill: pygame.Rect
    edit_plan_name: pygame.Rect
    plan_state_header: pygame.Rect
    checkpoint_rollback: pygame.Rect
    checkpoint_diff: pygame.Rect
    edit_plan_state: pygame.Rect
    divider_state_tasks_y: int
    divider_timing_y: int
    timing_header: pygame.Rect
    timing_box: pygame.Rect
    timing_rows: list[tuple[str, str]]
    new_task_input: pygame.Rect
    add_task: pygame.Rect
    steering_visible: bool
    steer_input: pygame.Rect
    steer_send: pygame.Rect
    steer_notes_rect: pygame.Rect
    rollback_banner: pygame.Rect
    rollback_cancel: pygame.Rect
    rollback_confirm: pygame.Rect
    task_deviation_banners: dict[str, pygame.Rect]
    task_deviation_acks: dict[str, pygame.Rect]
    tasks_header: pygame.Rect
    toggle_archived_tasks: pygame.Rect
    toggle_steer: pygame.Rect
    tasks_list_area: pygame.Rect
    task_rows: list[tuple[str, pygame.Rect]]
    task_row_lines: dict[str, list[str]]
    task_markdown: dict[str, object]
    plan_state_markdown: object | None
    link_buttons: list[tuple[object, pygame.Rect]]
    diagram_toggle_buttons: list[tuple[str, pygame.Rect]]
    diagram_expand_buttons: list[tuple[str, str, pygame.Rect]]
    tasks_total: int
    tasks_capacity: int
    tasks_scroll: int
    selected_task_span: tuple[int, int] | None


PanelWidgets = ExploreWidgets | DiscoverWidgets | SpecWidgets | PlanWidgets


@dataclass(frozen=True)
class ScrollbarHandle:
    target: str
    track: pygame.Rect
    thumb: pygame.Rect
    hit_rect: pygame.Rect
    max_scroll: float
    current_scroll: float
    orientation: str = 'vertical'
    extra: int = 0


@dataclass(frozen=True)
class CopyTarget:
    rect: pygame.Rect
    text: str
    notice: str
    scope: str


@dataclass(frozen=True)
class TextViewportMetrics:
    surface: str
    body_rect: pygame.Rect
    text_rect: pygame.Rect
    gutter_rect: pygame.Rect | None
    origin_x: int
    origin_y: int
    line_height: int
    char_width: int
    scroll_y: float
    scroll_x_pixels: int
    total_lines: int
    visible_first_index: int = 0


@dataclass(frozen=True)
class SelectableRunHit:
    text: str
    text_start: int
    text_end: int
    rect: pygame.Rect
    text_left: int
    font_kind: str


@dataclass(frozen=True)
class SelectableLineHit:
    item_id: str
    rect: pygame.Rect
    runs: tuple[SelectableRunHit, ...]
    line_start: int
    line_end: int


@dataclass(frozen=True)
class SelectableDocumentGeometry:
    surface: str
    scope_id: str
    clip_rect: pygame.Rect
    ordered_items: tuple[tuple[str, str], ...]
    lines: tuple[SelectableLineHit, ...]


class SettingsDropdownWidgets(TypedDict):
    key: str
    trigger: pygame.Rect
    menu_rect: pygame.Rect
    items: list[tuple[str, pygame.Rect]]
    scroll_offset: int
    max_scroll: int
    scrollbar_track: pygame.Rect | None
    scrollbar_thumb: pygame.Rect | None


class SettingsWidgets(TypedDict):
    rect: pygame.Rect
    header: pygame.Rect
    close: pygame.Rect
    sidebar: pygame.Rect
    categories: list[tuple[str, pygame.Rect]]
    content_pane: pygame.Rect
    back_button: pygame.Rect | None
    reset_keymap_button: pygame.Rect | None
    viewport: pygame.Rect
    rows: list[tuple[str, pygame.Rect]]
    control_rects: dict[str, pygame.Rect]
    sound_play_buttons: dict[str, pygame.Rect]
    notification_test_buttons: dict[str, pygame.Rect]
    segmented_options: dict[str, list[tuple[str, pygame.Rect]]]
    dropdown: SettingsDropdownWidgets | None
    content_height: int
    max_scroll: int
    scrollbar_track: pygame.Rect | None
    scrollbar_thumb: pygame.Rect | None
    active_category: str | None
    active_top_category: str | None


class KeymapWidgets(TypedDict):
    rect: pygame.Rect
    rows: list[tuple[str, pygame.Rect]]
    reset: pygame.Rect


class PaletteWidgets(TypedDict):
    rect: pygame.Rect
    input: pygame.Rect
    filter_bar: pygame.Rect
    category_chips: list[tuple[str | None, str, pygame.Rect]]
    list_area: pygame.Rect
    rows: list[tuple[str, pygame.Rect]]
    footer: pygame.Rect
    total_count: int
    visible_capacity: int
    scroll_offset: int


class RepoSearchWidgets(TypedDict):
    rect: pygame.Rect
    input: pygame.Rect
    case_button: pygame.Rect
    status_bar: pygame.Rect
    list_area: pygame.Rect
    rows: list[tuple[int, pygame.Rect]]
    footer: pygame.Rect
    total_count: int
    visible_capacity: int
    scroll_offset: int


class DeviationInspectorWidgets(TypedDict):
    rect: pygame.Rect
    body: pygame.Rect
    close: pygame.Rect
    prev_button: pygame.Rect
    next_button: pygame.Rect
    explain: pygame.Rect
    plan_fix: pygame.Rect
    acknowledge: pygame.Rect


class QuestionInspectorWidgets(TypedDict):
    rect: pygame.Rect
    body: pygame.Rect
    close: pygame.Rect
    prev_button: pygame.Rect
    next_button: pygame.Rect
    recommended_button: pygame.Rect
    submit_button: pygame.Rect
    answer_field: pygame.Rect


class DiagramInspectorWidgets(TypedDict):
    rect: pygame.Rect
    body: pygame.Rect
    close: pygame.Rect
    zoom_out: pygame.Rect
    zoom_reset: pygame.Rect
    zoom_in: pygame.Rect
    source_toggle: pygame.Rect
    copy_button: pygame.Rect
    link_buttons: list[tuple[object, pygame.Rect]]


class DebugInspectorWidgets(TypedDict):
    rect: pygame.Rect
    close: pygame.Rect
    debug_logging_button: pygame.Rect
    pause_button: pygame.Rect
    refresh_button: pygame.Rect
    copy_report_button: pygame.Rect
    export_button: pygame.Rect
    tabs: list[tuple[str, str, pygame.Rect]]
    kpi_cards: list[pygame.Rect]
    filter_chips: list[tuple[str, str, pygame.Rect]]
    action_buttons: list[tuple[str, str, pygame.Rect]]
    search: pygame.Rect
    list_rect: pygame.Rect
    list_rows: list[tuple[int, pygame.Rect]]
    detail_rect: pygame.Rect
    detail_header_height: int
    detail_copy_button: pygame.Rect
    footer_rect: pygame.Rect


class ProjectDropdownWidgets(TypedDict):
    rect: pygame.Rect
    confirming: bool
    recent_rows: list[tuple[str, pygame.Rect]]
    recent_remove_buttons: list[tuple[str, pygame.Rect]]
    open_path_input: pygame.Rect | None
    open_path_btn: pygame.Rect | None
    reset: pygame.Rect | None
    cancel_reset: pygame.Rect | None
    confirm_reset: pygame.Rect | None


class BranchDropdownWidgets(TypedDict):
    rect: pygame.Rect
    refresh: pygame.Rect
    init_repo: pygame.Rect | None
    tab_branches: pygame.Rect | None
    tab_stashes: pygame.Rect | None
    fetch: pygame.Rect | None
    pull: pygame.Rect | None
    pull_rebase: pygame.Rect | None
    push: pygame.Rect | None
    filter_input: pygame.Rect | None
    branch_list_area: pygame.Rect | None
    branch_rows: list[tuple[str, pygame.Rect]]
    branch_row_actions: dict[str, tuple[pygame.Rect, pygame.Rect]]
    branch_total: int
    branch_capacity: int
    branch_scroll: int
    stash_rows: list[tuple[str, pygame.Rect]]
    stash_row_actions: dict[str, tuple[pygame.Rect, pygame.Rect, pygame.Rect]]
    new_branch_input: pygame.Rect | None
    create_branch: pygame.Rect | None
    stash: pygame.Rect | None
    stash_pop: pygame.Rect | None
    stash_confirm: pygame.Rect | None
    stash_cancel: pygame.Rect | None


class ConnectionDropdownWidgets(TypedDict):
    rect: pygame.Rect
    editing: bool
    edit_toggle: pygame.Rect
    refresh: pygame.Rect
    open_config: pygame.Rect | None
    reset_roles: pygame.Rect | None
    endpoint_rows: list[tuple[int, pygame.Rect]]
    role_rows: list[tuple[str, pygame.Rect]]
    role_options: list[tuple[str, str | None, bool, pygame.Rect]]
    save: pygame.Rect | None
    host_input: pygame.Rect | None
    api_key_input: pygame.Rect | None
    default_model_input: pygame.Rect | None
    thinking_model_input: pygame.Rect | None


class SystemDropdownWidgets(TypedDict):
    rect: pygame.Rect
    refresh: pygame.Rect


class TerminalPaneGeometry(TypedDict):
    pane_id: str
    rect: pygame.Rect
    text_rect: pygame.Rect
    scrollbar: pygame.Rect | None
    close_button: pygame.Rect | None
    restart_button: pygame.Rect | None
    columns: int
    rows: int
    cell_width: int
    cell_height: int


class TerminalWidgets(TypedDict):
    rect: pygame.Rect
    expanded: bool
    header: pygame.Rect
    splitter: pygame.Rect | None
    body: pygame.Rect | None
    tabs: list[tuple[str, str, pygame.Rect, pygame.Rect]]
    new_tab: pygame.Rect | None
    profile_button: pygame.Rect | None
    profile_menu: pygame.Rect | None
    profile_rows: list[tuple[str, str, pygame.Rect]]
    split_button: pygame.Rect | None
    search_button: pygame.Rect | None
    halt: pygame.Rect | None
    resume: pygame.Rect | None
    search_bar: pygame.Rect | None
    search_input: pygame.Rect | None
    search_case: pygame.Rect | None
    search_prev: pygame.Rect | None
    search_next: pygame.Rect | None
    search_close: pygame.Rect | None
    panes: list[TerminalPaneGeometry]
    dividers: list[tuple[int, pygame.Rect]]


class AgentConsoleWidgets(TypedDict):
    rect: pygame.Rect
    expanded: bool
    header: pygame.Rect
    splitter: pygame.Rect | None
    body: pygame.Rect | None
    halt: pygame.Rect | None
    resume: pygame.Rect | None
    copy: pygame.Rect | None
    clear: pygame.Rect | None
    follow: pygame.Rect | None
    filter_buttons: list[tuple[str, pygame.Rect]]
    entry_rows: list[tuple[int, pygame.Rect]]
    scrollbar: pygame.Rect | None
    visible_rows: int


class SceneLayout(TypedDict):
    top_bar: pygame.Rect
    project_button: pygame.Rect
    branch_button: pygame.Rect | None
    connection_button: pygame.Rect
    settings_button: pygame.Rect
    activity_icon: pygame.Rect
    headers: dict[str, pygame.Rect]
    panels: dict[str, pygame.Rect]
    footers: dict[str, pygame.Rect]
    widgets: dict[str, PanelWidgets]
    terminal: TerminalWidgets
    agent_console: AgentConsoleWidgets
    settings: SettingsWidgets | None
    keymap: KeymapWidgets | None
    palette: PaletteWidgets | None
    repo_search: RepoSearchWidgets | None
    deviation_inspector: DeviationInspectorWidgets | None
    question_inspector: QuestionInspectorWidgets | None
    diagram_inspector: DiagramInspectorWidgets | None
    debug_inspector: DebugInspectorWidgets | None
    project_dropdown: ProjectDropdownWidgets | None
    branch_dropdown: BranchDropdownWidgets | None
    connection_dropdown: ConnectionDropdownWidgets | None
    system_dropdown: SystemDropdownWidgets | None
    scrollbars: list[ScrollbarHandle]
    copy_targets: list[CopyTarget]
    text_viewports: dict[str, TextViewportMetrics]
    selectable_documents: dict[str, SelectableDocumentGeometry]


DEFAULT_ROW_GAP_BRIDGE_PX: int = 14


def vertical_row_hit_rect(
    rows: Sequence[pygame.Rect], index: int, *, max_gap: int = DEFAULT_ROW_GAP_BRIDGE_PX
) -> pygame.Rect:
    """Return the hit-test rect for ``rows[index]``, bridging small vertical gaps.

    Splits any inter-row vertical gap (``0 < gap <= max_gap``) between horizontally
    overlapping consecutive rows down the middle so moving or clicking between items
    never hits a dead 1px-6px gutter while preserving visual spacing and keeping
    larger section dividers untouched.
    """
    rect = rows[index]
    top = rect.top
    bottom = rect.bottom
    if index > 0:
        prev = rows[index - 1]
        gap_above = rect.top - prev.bottom
        if 0 < gap_above <= max_gap and prev.left < rect.right and rect.left < prev.right:
            top = prev.bottom + gap_above // 2
    if index + 1 < len(rows):
        nxt = rows[index + 1]
        gap_below = nxt.top - rect.bottom
        if 0 < gap_below <= max_gap and nxt.left < rect.right and rect.left < nxt.right:
            bottom = rect.bottom + gap_below // 2
    return pygame.Rect(rect.left, top, rect.width, max(0, bottom - top))


def hovered_vertical_row_index(
    position: tuple[int, int] | None,
    rows: Sequence[pygame.Rect],
    *,
    max_gap: int = DEFAULT_ROW_GAP_BRIDGE_PX,
) -> int | None:
    """Return the index of the row hit at ``position``, bridging small vertical gaps."""
    if position is None or not rows:
        return None
    for index in range(len(rows)):
        if vertical_row_hit_rect(rows, index, max_gap=max_gap).collidepoint(position):
            return index
    return None


def list_rows(area: pygame.Rect, count: int, row_height: int, gap: int) -> list[pygame.Rect]:
    rows: list[pygame.Rect] = []
    y = area.top
    for _ in range(count):
        if y + row_height > area.bottom:
            break
        rows.append(pygame.Rect(area.left, y, area.width, row_height))
        y += row_height + gap
    return rows


def overlay_button(panel_rect: pygame.Rect, metrics: Metrics) -> pygame.Rect:
    width = metrics.overlay_button_width
    height = metrics.overlay_button_height
    x = panel_rect.right - metrics.padding - width
    y = (
        panel_rect.bottom
        - metrics.overlay_panel_footer
        + (metrics.overlay_panel_footer - height) // 2
    )
    return pygame.Rect(x, y, width, height)


def clamp_to_window(rect: pygame.Rect, window_size: tuple[int, int], margin: int) -> pygame.Rect:
    width, height = window_size
    clamped = rect.copy()
    if clamped.right > width - margin:
        clamped.x = max(margin, width - margin - clamped.width)
    if clamped.left < margin:
        clamped.x = margin
    if clamped.bottom > height - margin:
        clamped.y = max(margin, height - margin - clamped.height)
    if clamped.top < margin:
        clamped.y = margin
    return clamped
