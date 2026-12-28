from dandy_ide.application.ide_service import IdeService
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    SceneLayout,
    hovered_vertical_row_index,
)
from dandy_ide.presentation.input_routing.outcome import (
    HandledClick,
    RoutingOutcome,
    StartConsoleSplitterDrag,
    StartTextSelectionDrag,
)


def handle_click(
    position: tuple[int, int], rects: SceneLayout, service: IdeService
) -> RoutingOutcome:
    widgets = rects['agent_console']
    splitter = widgets['splitter']
    if widgets['expanded'] and splitter is not None and splitter.collidepoint(position):
        return StartConsoleSplitterDrag()

    if not widgets['rect'].collidepoint(position):
        return None

    if widgets['halt'] is not None and widgets['halt'].collidepoint(position):
        service.halt_agent()
        return HandledClick()

    if widgets['resume'] is not None and widgets['resume'].collidepoint(position):
        service.resume_agent()
        return HandledClick()

    if not widgets['expanded'] or not service.console.console.open:
        service.toggle_agent_console(open_state=True)
        return HandledClick()

    if widgets['clear'] is not None and widgets['clear'].collidepoint(position):
        service.clear_agent_console()
        return HandledClick()

    if widgets['follow'] is not None and widgets['follow'].collidepoint(position):
        service.toggle_agent_console_follow(max(1, widgets['visible_rows']))
        return HandledClick()

    for filter_name, pill_rect in widgets['filter_buttons']:
        if pill_rect.collidepoint(position):
            service.set_agent_console_filter(filter_name)
            return HandledClick()

    if widgets['header'].collidepoint(position):
        service.toggle_agent_console(open_state=False)
        return HandledClick()

    filtered = service.console.console.filtered_entries()
    console_vp = rects.get('text_viewports', {}).get('console')
    entry_rows = widgets['entry_rows']
    hit_entry = hovered_vertical_row_index(position, [r for _idx, r in entry_rows])
    if hit_entry is not None:
        entry_index, _row_rect = entry_rows[hit_entry]
        if 0 <= entry_index < len(filtered):
            in_message = console_vp is not None and console_vp.text_rect.collidepoint(position)
            if in_message:
                return StartTextSelectionDrag(surface='console', line_mode=False)
            service.console.console.select_entry(entry_index)
            service.jump_to_console_entry(filtered[entry_index])
            return StartTextSelectionDrag(surface='console', line_mode=True)

    return HandledClick()
