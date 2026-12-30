from dataclasses import dataclass

from dandy_ide.application.ide_service import IdeService
from dandy_ide.infrastructure.workspace_renderer.geometry import SceneLayout, ScrollbarHandle


@dataclass(frozen=True)
class ActiveScrollbarDrag:
    target: str
    orientation: str
    track_start: int
    track_span: int
    thumb_span: int
    grab_offset: float
    max_scroll: float
    extra: int = 0


def allowed_scrollbar_targets(rects: SceneLayout) -> set[str] | None:
    """Return the restricted scrollbar targets when a top-most modal/dropdown is open.

    Returns ``None`` when no modal/dropdown blocks the workspace (all panel & console
    scrollbars are eligible).
    """
    if rects['debug_inspector'] is not None:
        return {'debug_list_v', 'debug_detail_v'}
    if rects['repo_search'] is not None:
        return {'repo_search'}
    if rects['palette'] is not None:
        return {'palette'}
    if rects['question_inspector'] is not None:
        return {'question_inspector'}
    if rects['deviation_inspector'] is not None:
        return {'deviation_inspector'}
    if rects['diagram_inspector'] is not None:
        return {'diagram_inspector_v', 'diagram_inspector_h'}
    if rects['keymap'] is not None:
        return set()
    if rects['settings'] is not None:
        return {'settings'}
    if rects['branch_dropdown'] is not None:
        return {'branch_dropdown'}
    if (
        rects['project_dropdown'] is not None
        or rects['connection_dropdown'] is not None
        or rects['system_dropdown'] is not None
    ):
        return set()
    return None


def hit_test_scrollbar(
    scrollbars: list[ScrollbarHandle],
    position: tuple[int, int],
    *,
    allowed_targets: set[str] | None = None,
) -> ScrollbarHandle | None:
    if allowed_targets is not None and not allowed_targets:
        return None
    for handle in reversed(scrollbars):
        if allowed_targets is not None and handle.target not in allowed_targets:
            continue
        if handle.max_scroll > 0.0 and handle.hit_rect.collidepoint(position):
            return handle
    return None


def begin_scrollbar_drag(
    handle: ScrollbarHandle, position: tuple[int, int]
) -> tuple[ActiveScrollbarDrag, bool]:
    """Start dragging a scrollbar.

    Returns ``(drag, clicked_track)`` where ``clicked_track`` is ``True`` when the
    user clicked the track outside the thumb (so the view should jump immediately).
    """
    is_horizontal = handle.orientation == 'horizontal'
    pointer_axis = position[0] if is_horizontal else position[1]
    track_start = handle.track.left if is_horizontal else handle.track.top
    track_span = handle.track.width if is_horizontal else handle.track.height
    thumb_start = handle.thumb.left if is_horizontal else handle.thumb.top
    thumb_span = handle.thumb.width if is_horizontal else handle.thumb.height

    thumb_hit = (
        handle.thumb.inflate(0, max(0, handle.hit_rect.height - handle.thumb.height))
        if is_horizontal
        else handle.thumb.inflate(max(0, handle.hit_rect.width - handle.thumb.width), 0)
    )
    if thumb_hit.collidepoint(position):
        grab_offset = float(pointer_axis - thumb_start)
        clicked_track = False
    else:
        grab_offset = thumb_span / 2.0
        clicked_track = True

    return (
        ActiveScrollbarDrag(
            target=handle.target,
            orientation=handle.orientation,
            track_start=track_start,
            track_span=track_span,
            thumb_span=thumb_span,
            grab_offset=grab_offset,
            max_scroll=handle.max_scroll,
            extra=handle.extra,
        ),
        clicked_track,
    )


def scroll_value_for_pointer(drag: ActiveScrollbarDrag, position: tuple[int, int]) -> float:
    pointer_axis = position[0] if drag.orientation == 'horizontal' else position[1]
    travel = max(1, drag.track_span - drag.thumb_span)
    thumb_pos = pointer_axis - drag.grab_offset - drag.track_start
    fraction = max(0.0, min(1.0, thumb_pos / float(travel)))
    return fraction * drag.max_scroll


def focus_scrollbar_target(target: str, service: IdeService) -> None:
    if target in ('explore_viewer_v', 'explore_viewer_h', 'explore_markdown_v'):
        service.explorer.explorer.focus_area = 'viewer'
    elif target in ('explore_tree', 'explore_changes_list', 'explore_history_list'):
        service.explorer.explorer.focus_area = 'tree'
    elif target == 'discover_messages':
        service.discover.set_focus_area('chat')
    elif target == 'discover_list':
        service.discover.set_focus_area('sidebar')
    elif target == 'spec_detail':
        service.set_spec_focus_area('detail')
    elif target == 'spec_list':
        service.set_spec_focus_area('list')
    elif target == 'plan_detail':
        service.set_plan_focus_area('tasks')
    elif target == 'plan_list':
        service.set_plan_focus_area('plans')


def apply_scrollbar_drag(
    drag: ActiveScrollbarDrag, position: tuple[int, int], service: IdeService
) -> None:
    value = scroll_value_for_pointer(drag, position)
    int_value = max(0, min(round(drag.max_scroll), round(value)))
    target = drag.target

    if target == 'explore_markdown_v':
        service.explorer.explorer.markdown_reader.jump_to(value, animated=False)
        return
    if target == 'explore_viewer_v':
        service.explorer.jump_to(value, animated=False)
        return
    if target == 'explore_viewer_h':
        service.explorer.jump_horizontal(value, animated=False, visible_columns=drag.extra)
        return
    if target == 'explore_compact_recent':
        explorer = service.explorer.explorer
        if explorer.is_changes_mode:
            explorer.recent_changes_scroll = int_value
        else:
            explorer.recent_files_scroll = int_value
        return
    if target == 'explore_tree':
        service.explorer.explorer.tree_scroll = int_value
        return
    if target == 'explore_changes_list':
        service.explorer.explorer.git_changes.list_scroll = int_value
        return
    if target == 'explore_history_list':
        service.explorer.explorer.git_changes.commit_list_scroll = int_value
        return
    if target == 'branch_dropdown':
        service.explorer.explorer.git_changes.branch_dropdown_scroll = int_value
        return
    if target == 'discover_list':
        service.discover.library.sidebar_scroll = int_value
        return
    if target == 'discover_messages':
        selected_chat = service.discover.library.selected_chat
        if selected_chat is not None:
            selected_chat.jump_to_scroll(value, max_scroll=drag.max_scroll)
        return
    if target.startswith('terminal:'):
        pane_id = target.removeprefix('terminal:')
        located = service.terminal.workspace.find_pane(pane_id)
        if located is not None:
            _tab, pane = located
            max_offset = pane.screen.scrollback_count
            clamped = max(0.0, min(drag.max_scroll, value))
            offset_from_bottom = max(0, min(max_offset, round(drag.max_scroll - clamped)))
            pane.scroll_offset = offset_from_bottom
            pane.follow_tail = offset_from_bottom == 0
        return
    if target == 'console':
        console = service.console.console
        clamped = max(0.0, min(drag.max_scroll, value))
        console.scroll_offset = clamped
        console.target_scroll_offset = clamped
        console.follow_tail = clamped >= drag.max_scroll - 0.5
        return
    if target == 'settings':
        service.settings.scroll_offset = int_value
        return
    if target == 'palette':
        service.palette.palette.scroll_offset = int_value
        return
    if target == 'repo_search':
        service.explorer.explorer.repo_search.scroll = int_value
        return
    if target == 'spec_list':
        service.workspace.spec_list_scroll = int_value
        return
    if target == 'spec_detail':
        service.workspace.spec_detail_scroll = int_value
        return
    if target == 'plan_list':
        service.workspace.plan_list_scroll = int_value
        return
    if target == 'plan_detail':
        service.workspace.plan_detail_scroll = int_value
        return
    if target == 'deviation_inspector':
        service.workspace.deviation_inspector_scroll = int_value
        return
    if target == 'question_inspector':
        service.workspace.question_inspector_scroll = int_value
        return
    if target == 'diagram_inspector_v' and service.workspace.inspected_diagram is not None:
        service.workspace.inspected_diagram.scroll_y = max(0.0, value)
        return
    if target == 'diagram_inspector_h' and service.workspace.inspected_diagram is not None:
        service.workspace.inspected_diagram.scroll_x = max(0.0, value)
        return
    if target == 'debug_list_v' and service.workspace.debug_inspector is not None:
        service.workspace.debug_inspector.list_scroll = max(0.0, min(drag.max_scroll, value))
        return
    if target == 'debug_detail_v' and service.workspace.debug_inspector is not None:
        service.workspace.debug_inspector.detail_scroll = max(0.0, min(drag.max_scroll, value))
        return
