from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.workspace import PanelViewState
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    PanelWidgets,
    hovered_vertical_row_index,
)
from dandy_ide.presentation.input_routing.outcome import (
    ActivateField,
    CommitField,
    HandledClick,
    PickImageAttachment,
    RoutingOutcome,
)


def handle_click(
    position: tuple[int, int], widgets: PanelWidgets, service: IdeService
) -> RoutingOutcome:
    view_state: PanelViewState = widgets['view_state']
    if view_state != PanelViewState.FULL:
        chat_rows = widgets.get('chat_rows', [])
        hit_chat = hovered_vertical_row_index(position, [r for _id, r in chat_rows])
        if hit_chat is not None:
            chat_id, _row_rect = chat_rows[hit_chat]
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

    chat_rows = widgets.get('chat_rows', [])
    hit_chat = hovered_vertical_row_index(position, [r for _id, r in chat_rows])
    if hit_chat is not None:
        chat_id, _row_rect = chat_rows[hit_chat]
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

    for img_index, remove_rect in widgets.get('remove_pending_image_buttons', []):
        if remove_rect.collidepoint(position):
            service.remove_discover_pending_image(img_index)
            return HandledClick()

    for file_index, remove_rect in widgets.get('remove_pending_file_buttons', []):
        if remove_rect.collidepoint(position):
            service.remove_discover_pending_file(file_index)
            return HandledClick()

    if 'attach_image' in widgets and widgets['attach_image'].collidepoint(position):
        service.discover.set_focus_area('chat')
        return PickImageAttachment('discover')

    if 'send' in widgets and widgets['send'].collidepoint(position):
        return CommitField()

    if 'input' in widgets and widgets['input'].collidepoint(position):
        service.discover.set_focus_area('chat')
        return ActivateField('discover_input', '')

    if 'chat_pane' in widgets and widgets['chat_pane'].collidepoint(position):
        service.discover.set_focus_area('chat')
        return HandledClick()

    return HandledClick()
