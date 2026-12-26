from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.workspace import PanelViewState
from dandy_ide.infrastructure.workspace_renderer.geometry import PanelWidgets
from dandy_ide.presentation.input_routing.outcome import (
    ActivateField,
    CommitField,
    HandledClick,
    RoutingOutcome,
)


def handle_click(
    position: tuple[int, int], widgets: PanelWidgets, service: IdeService
) -> RoutingOutcome:
    view_state: PanelViewState = widgets['view_state']
    if view_state != PanelViewState.FULL:
        for chat_id, row_rect in widgets.get('chat_rows', []):
            if row_rect.collidepoint(position):
                with service.navigation_transaction():
                    service.select_discover_chat(chat_id)
                    service.select_panel('discover')
                    service.discover.set_focus_area('chat')
                return ActivateField('discover_input', '')
        service.select_panel('discover')
        service.discover.set_focus_area('sidebar')
        return HandledClick()

    if 'toggle_archived' in widgets and widgets['toggle_archived'].collidepoint(position):
        service.toggle_show_archived('discover')
        return HandledClick()

    if 'new_chat' in widgets and widgets['new_chat'].collidepoint(position):
        service.create_discover_chat()
        return ActivateField('discover_input', '')

    if 'search' in widgets and widgets['search'].collidepoint(position):
        service.discover.set_focus_area('sidebar')
        return ActivateField('discover_search', service.discover.library.search_query)

    for chat_id, row_rect in widgets.get('chat_rows', []):
        if row_rect.collidepoint(position):
            service.discover.set_focus_area('sidebar')
            service.select_discover_chat(chat_id)
            return HandledClick()

    for diagram_key, toggle_rect in widgets.get('diagram_toggle_buttons', []):
        if toggle_rect.collidepoint(position):
            service.discover.toggle_diagram_source(diagram_key)
            return HandledClick()

    for link, chip_rect in widgets.get('link_buttons', []):
        if chip_rect.collidepoint(position):
            service.open_ide_link(link)
            return HandledClick()

    for source_text, title_text, expand_rect in widgets.get('diagram_expand_buttons', []):
        if expand_rect.collidepoint(position):
            service.open_diagram_inspector(source_text, title_text)
            return HandledClick()

    if 'send' in widgets and widgets['send'].collidepoint(position):
        return CommitField()

    if 'input' in widgets and widgets['input'].collidepoint(position):
        service.discover.set_focus_area('chat')
        return ActivateField('discover_input', '')

    if 'chat_pane' in widgets and widgets['chat_pane'].collidepoint(position):
        service.discover.set_focus_area('chat')
        return HandledClick()

    return HandledClick()
