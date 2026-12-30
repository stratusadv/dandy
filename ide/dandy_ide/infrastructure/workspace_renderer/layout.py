from typing import TYPE_CHECKING

import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.terminal.session import TERMINAL_MAX_HEIGHT_RATIO
from dandy_ide.domain.workspace import PANEL_IDS, PanelViewState
from dandy_ide.infrastructure.workspace_renderer.geometry import PanelWidgets, SceneLayout
from dandy_ide.infrastructure.workspace_renderer.layout_console import widgets as console_widgets
from dandy_ide.infrastructure.workspace_renderer.layout_terminal import widgets as terminal_widgets
from dandy_ide.infrastructure.workspace_renderer.layout_discover import widgets as discover_widgets
from dandy_ide.infrastructure.workspace_renderer.layout_explore import widgets as explore_widgets
from dandy_ide.infrastructure.workspace_renderer.layout_overlays import (
    branch_dropdown_widgets,
    connection_dropdown_widgets,
    deviation_inspector_widgets,
    diagram_inspector_widgets,
    palette_widgets,
    project_dropdown_widgets,
    question_inspector_widgets,
    repo_search_widgets,
    system_dropdown_widgets,
)
from dandy_ide.infrastructure.workspace_renderer.layout_plan import widgets as plan_widgets
from dandy_ide.infrastructure.workspace_renderer.layout_settings import widgets as settings_widgets
from dandy_ide.infrastructure.workspace_renderer.layout_spec import widgets as spec_widgets
from dandy_ide.infrastructure.workspace_renderer.metrics import metrics_for_scale

if TYPE_CHECKING:
    from dandy_ide.infrastructure.workspace_renderer.widgets import Painter


def layout(
    size: tuple[int, int],
    ide: IdeService,
    creating_spec: bool = False,
    creating_plan: bool = False,
    active_field: str | None = None,
    painter: 'Painter | None' = None,
    buffer: str = '',
    discover_draft: str = '',
) -> SceneLayout:
    width, height = size
    metrics = metrics_for_scale(ide.settings.ui_scale)

    top_bar = pygame.Rect(0, 0, width, metrics.top_bar_height)

    icon_size = metrics.scaled_pixels(20)
    icon_gap = metrics.scaled_pixels(6)
    icon_y = top_bar.centery - icon_size // 2

    side_inset = metrics.scaled_pixels(6)
    activity_icon = pygame.Rect(width - side_inset - icon_size, icon_y, icon_size, icon_size)
    settings_button = pygame.Rect(
        activity_icon.left - icon_gap - icon_size, icon_y, icon_size, icon_size
    )

    connection_width = min(metrics.scaled_pixels(310), max(metrics.scaled_pixels(160), width // 3))
    connection_height = metrics.scaled_pixels(20)
    connection_button = pygame.Rect(
        0, top_bar.centery - connection_height // 2, connection_width, connection_height
    )
    connection_button.centerx = width // 2

    project_left = metrics.scaled_pixels(3)
    max_project_width = max(
        metrics.scaled_pixels(56), connection_button.left - project_left - metrics.scaled_pixels(12)
    )
    desired_project_width = metrics.scaled_pixels(max(68, min(220, len(ide.project.name) * 8 + 26)))
    project_width = min(desired_project_width, max_project_width)
    project_button = pygame.Rect(
        project_left, top_bar.centery - connection_height // 2, project_width, connection_height
    )

    branch_button: pygame.Rect | None = None
    branch_left = project_button.right + metrics.scaled_pixels(6)
    max_branch_width = connection_button.left - branch_left - metrics.scaled_pixels(8)
    if ide.project.git_branch:
        git_changes = ide.explorer.explorer.git_changes
        ab_text = git_changes.ahead_behind.badge_text
        op_label = (
            git_changes.repo_state.operation_label if git_changes.repo_state.is_in_operation else ''
        )
        extra_chars = (
            len(ab_text)
            + (1 if ab_text else 0)
            + (len(op_label) + 2 if op_label else 0)
            + (2 if git_changes.items else 0)
        )
        desired_branch_width = metrics.scaled_pixels(
            max(68, min(260, (len(ide.project.git_branch) + extra_chars) * 8 + 40))
        )
    else:
        desired_branch_width = metrics.scaled_pixels(94)
    if max_branch_width >= metrics.scaled_pixels(54):
        branch_button = pygame.Rect(
            branch_left,
            top_bar.centery - connection_height // 2,
            min(desired_branch_width, max_branch_width),
            connection_height,
        )

    window_top = top_bar.bottom + 1
    available_below_top = max(0, height - window_top)

    terminal_drawer = ide.terminal.drawer
    collapsed_height = min(metrics.console_collapsed_height, available_below_top)
    max_expanded = min(
        max(collapsed_height, available_below_top - 4),
        max(collapsed_height, int(height * TERMINAL_MAX_HEIGHT_RATIO)),
    )
    if terminal_drawer.maximized:
        expanded_height = max_expanded
    else:
        target_expanded = metrics.scaled_pixels(terminal_drawer.expanded_height)
        expanded_height = min(target_expanded, max_expanded)
    height_fraction = terminal_drawer.height_fraction()
    terminal_height = round(
        collapsed_height + (expanded_height - collapsed_height) * height_fraction
    )
    terminal_rect = pygame.Rect(0, height - terminal_height, width, terminal_height)
    terminal_layout = terminal_widgets(terminal_rect, ide, metrics, painter=painter)
    agent_console = console_widgets(terminal_rect, ide, metrics)

    window_height = max(0, terminal_rect.top - window_top)
    panel_widths = ide.workspace.widths(width)
    target_panel_widths = ide.workspace.target_widths(width)

    headers: dict[str, pygame.Rect] = {}
    panels: dict[str, pygame.Rect] = {}
    footers: dict[str, pygame.Rect] = {}
    widgets: dict[str, PanelWidgets] = {}
    footer_height = metrics.panel_footer_height

    cursor_x = 0
    for index, panel_id in enumerate(PANEL_IDS):
        panel_width = panel_widths[panel_id]
        usable_width = panel_width - 1 if index < len(PANEL_IDS) - 1 else panel_width
        header_rect = pygame.Rect(
            cursor_x, window_top, max(0, usable_width), metrics.panel_header_height
        )
        view_state = ide.workspace.view_state(panel_id)
        available_body_height = max(0, window_height - metrics.panel_header_height - 1)
        has_footer = view_state == PanelViewState.FULL or panel_id in ('discover', 'spec', 'plan')
        if has_footer and available_body_height > footer_height * 3:
            body_height = available_body_height - footer_height - 1
            body_rect = pygame.Rect(
                cursor_x, header_rect.bottom + 1, max(0, usable_width), max(0, body_height)
            )
            footers[panel_id] = pygame.Rect(
                cursor_x, body_rect.bottom + 1, max(0, usable_width), footer_height
            )
        else:
            body_rect = pygame.Rect(
                cursor_x, header_rect.bottom + 1, max(0, usable_width), available_body_height
            )
        headers[panel_id] = header_rect
        panels[panel_id] = body_rect

        usable_target_width = max(
            0,
            target_panel_widths[panel_id] - 1
            if index < len(PANEL_IDS) - 1
            else target_panel_widths[panel_id],
        )
        if panel_id == 'explore':
            widgets[panel_id] = explore_widgets(
                body_rect,
                view_state,
                ide.explorer.explorer,
                metrics,
                header_rect=header_rect,
                target_panel_width=usable_target_width,
            )
        elif panel_id == 'discover':
            widgets[panel_id] = discover_widgets(
                body_rect,
                header_rect,
                view_state,
                ide.discover.library,
                metrics,
                show_archived=ide.workspace.show_archived_chats,
                target_panel_width=usable_target_width,
                discover_buffer=buffer if active_field == 'discover_input' else discover_draft,
                painter=painter,
            )
        elif panel_id == 'spec':
            widgets[panel_id] = spec_widgets(
                body_rect,
                header_rect,
                view_state,
                ide.planning.library,
                metrics,
                creating_spec=creating_spec,
                show_archived=ide.workspace.show_archived_specs,
                target_panel_width=usable_target_width,
                list_scroll=ide.workspace.spec_list_scroll,
                detail_scroll=ide.workspace.spec_detail_scroll,
                active_field=active_field,
                painter=painter,
                diagram_source_keys=ide.discover.library.diagram_source_keys,
                timing_expanded=ide.workspace.spec_timing_expanded,
            )
        elif panel_id == 'plan':
            widgets[panel_id] = plan_widgets(
                body_rect,
                header_rect,
                view_state,
                ide.planning.library,
                metrics,
                creating_plan=creating_plan,
                agent_running=ide.planning.is_agent_running,
                show_archived=ide.workspace.show_archived_plans,
                show_archived_tasks=ide.workspace.show_archived_tasks,
                target_panel_width=usable_target_width,
                list_scroll=ide.workspace.plan_list_scroll,
                detail_scroll=ide.workspace.plan_detail_scroll,
                steering_open=ide.workspace.plan_steering_open,
                active_field=active_field,
                pending_rollback_plan_id=ide.workspace.pending_plan_rollback_id,
                painter=painter,
                diagram_source_keys=ide.discover.library.diagram_source_keys,
                timing_expanded=ide.workspace.plan_timing_expanded,
            )
        cursor_x += panel_width

    settings_layout = settings_widgets(ide.settings, metrics, size) if ide.settings.open else None

    keymap_layout = None
    palette_layout = palette_widgets(size, ide, metrics) if ide.palette.palette.open else None
    repo_search_layout = (
        repo_search_widgets(size, ide, metrics) if ide.explorer.explorer.repo_search.open else None
    )
    deviation_layout = (
        deviation_inspector_widgets(size, metrics)
        if ide.inspected_deviation_context() is not None
        else None
    )
    question_layout = (
        question_inspector_widgets(size, ide, metrics)
        if ide.inspected_question_context() is not None
        else None
    )
    diagram_layout = (
        diagram_inspector_widgets(size, metrics)
        if ide.workspace.inspected_diagram is not None
        else None
    )
    debug_layout = None
    if ide.workspace.debug_inspector is not None:
        from dandy_ide.infrastructure.workspace_renderer.debug_inspector.layout import (
            debug_inspector_widgets,
        )

        debug_layout = debug_inspector_widgets(size, ide, metrics)
    project_dropdown = (
        project_dropdown_widgets(size, project_button, ide, metrics)
        if ide.workspace.project_dropdown_open
        else None
    )
    branch_dropdown = (
        branch_dropdown_widgets(
            size, branch_button if branch_button is not None else project_button, ide, metrics
        )
        if ide.workspace.branch_dropdown_open
        else None
    )
    connection_dropdown = (
        connection_dropdown_widgets(size, connection_button, ide, metrics)
        if ide.workspace.connection_dropdown_open
        else None
    )
    system_dropdown = (
        system_dropdown_widgets(size, activity_icon, metrics)
        if ide.workspace.system_dropdown_open
        else None
    )

    return {
        'top_bar': top_bar,
        'project_button': project_button,
        'branch_button': branch_button,
        'connection_button': connection_button,
        'settings_button': settings_button,
        'activity_icon': activity_icon,
        'headers': headers,
        'panels': panels,
        'footers': footers,
        'widgets': widgets,
        'terminal': terminal_layout,
        'agent_console': agent_console,
        'settings': settings_layout,
        'keymap': keymap_layout,
        'palette': palette_layout,
        'repo_search': repo_search_layout,
        'deviation_inspector': deviation_layout,
        'question_inspector': question_layout,
        'diagram_inspector': diagram_layout,
        'debug_inspector': debug_layout,
        'project_dropdown': project_dropdown,
        'branch_dropdown': branch_dropdown,
        'connection_dropdown': connection_dropdown,
        'system_dropdown': system_dropdown,
        'scrollbars': [],
        'copy_targets': [],
        'text_viewports': {},
        'selectable_documents': {},
    }
