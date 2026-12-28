from pathlib import Path

import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.infrastructure.file_repository import FileDocumentRepository
from dandy_ide.infrastructure.file_tree import DiskFileTreeRepository
from dandy_ide.infrastructure.noop_runners import NoopAgentRunner, NoopBotRunner
from dandy_ide.infrastructure.system_stats import ProcStatsRepository
from dandy_ide.presentation.workspace_app import WorkspaceApp


def test_clicking_diagram_source_button_toggles_between_diagram_and_source(tmp_path: Path) -> None:
    service = IdeService(
        project_root=tmp_path,
        stats_repository=ProcStatsRepository(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=NoopAgentRunner(),
        bot_runner=NoopBotRunner(),
    )
    chat = service.discover.create_chat('Flow')
    chat.add_user_message('Draw a flow')
    chat.add_assistant_message(
        '```mermaid\nflowchart LR\n    A[Start] --> B[End]\n```',
        mark_unread=False,
    )
    service.select_discover_chat(chat.id)
    service.select_panel('discover')
    service.discover.set_focus_area('chat')

    app = WorkspaceApp(fps=0, service=service)
    try:
        app.run_frame(0.5)
        assert app._last_layout is not None
        toggle_buttons = app._last_layout['widgets']['discover'].get('diagram_toggle_buttons', [])
        assert len(toggle_buttons) == 1
        diagram_key, toggle_rect = toggle_buttons[0]
        assert diagram_key not in service.discover.library.diagram_source_keys

        pygame.event.post(
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, {'pos': toggle_rect.center, 'button': 1})
        )
        app.run_frame(0.05)
        assert diagram_key in service.discover.library.diagram_source_keys

        toggle_buttons_after = app._last_layout['widgets']['discover'].get(
            'diagram_toggle_buttons', []
        )
        assert len(toggle_buttons_after) == 1
        pygame.event.post(
            pygame.event.Event(
                pygame.MOUSEBUTTONDOWN, {'pos': toggle_buttons_after[0][1].center, 'button': 1}
            )
        )
        app.run_frame(0.05)
        assert diagram_key not in service.discover.library.diagram_source_keys
    finally:
        pygame.quit()


def test_diagram_modal_opens_pans_with_arrows_and_mouse_zooms_and_closes(tmp_path: Path) -> None:
    service = IdeService(
        project_root=tmp_path,
        stats_repository=ProcStatsRepository(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=NoopAgentRunner(),
        bot_runner=NoopBotRunner(),
    )
    tall_flowchart = '\n'.join(
        [
            'flowchart TD',
            '    N1([Start Request]) --> N2[Parse Headers & Auth]',
            '    N2 --> N3{Valid Token?}',
            '    N3 -->|Yes| N4[Load Workspace Graph]',
            '    N3 -->|No| N5[Return 401 Unauthorized]',
            '    N4 --> N6[Run Planner Pipeline]',
            '    N6 --> N7[Verify Completion Criteria]',
            '    N7 --> N8[(Persist SQLite WAL)]',
            '    N8 --> N9[Emit Telemetry Beat]',
            '    N9 --> N10([Send Response])',
        ]
    )
    chat = service.discover.create_chat('Tall Flow')
    chat.add_user_message('Draw a tall flow')
    chat.add_assistant_message(f'```mermaid\n{tall_flowchart}\n```', mark_unread=False)
    service.select_discover_chat(chat.id)
    service.select_panel('discover')
    service.discover.set_focus_area('chat')

    app = WorkspaceApp(size=(900, 560), fps=0, service=service)
    try:
        app.run_frame(0.5)
        assert app._last_layout is not None
        expand_buttons = app._last_layout['widgets']['discover'].get('diagram_expand_buttons', [])
        assert expand_buttons
        _src, _title, expand_rect = expand_buttons[0]

        pygame.event.post(
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, {'pos': expand_rect.center, 'button': 1})
        )
        app.run_frame(0.05)
        modal_state = service.workspace.inspected_diagram
        assert modal_state is not None
        assert modal_state.max_scroll_y > 0.0
        modal_rect = app._last_layout['diagram_inspector']['rect']
        win_w, win_h = app.screen.get_size()
        assert modal_rect.left == modal_rect.top
        assert (win_w - modal_rect.right) == modal_rect.top
        assert (win_h - modal_rect.bottom) == modal_rect.top

        pygame.event.post(
            pygame.event.Event(pygame.KEYDOWN, {'key': pygame.K_DOWN, 'mod': 0, 'unicode': ''})
        )
        app.run_frame(0.05)
        assert modal_state.scroll_y > 0.0
        after_down = modal_state.scroll_y

        app.handle_scroll(-1, app._last_layout['diagram_inspector']['body'].center)
        app.run_frame(0.05)
        assert modal_state.scroll_y > after_down

        pygame.event.post(
            pygame.event.Event(pygame.KEYDOWN, {'key': pygame.K_EQUALS, 'mod': 0, 'unicode': '='})
        )
        app.run_frame(0.05)
        assert modal_state.zoom == 1.25

        pygame.event.post(
            pygame.event.Event(pygame.KEYDOWN, {'key': pygame.K_s, 'mod': 0, 'unicode': 's'})
        )
        app.run_frame(0.05)
        assert modal_state.show_source is True

        pygame.event.post(
            pygame.event.Event(pygame.KEYDOWN, {'key': pygame.K_ESCAPE, 'mod': 0, 'unicode': ''})
        )
        app.run_frame(0.05)
        assert service.workspace.inspected_diagram is None
    finally:
        pygame.quit()


def test_discover_o_hotkey_opens_most_recent_block_first_and_alt_left_right_step(
    tmp_path: Path,
) -> None:
    service = IdeService(
        project_root=tmp_path,
        stats_repository=ProcStatsRepository(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=NoopAgentRunner(),
        bot_runner=NoopBotRunner(),
    )
    chat = service.discover.create_chat('Multi-Block Chat')
    chat.add_user_message('Explain architecture and show code')
    chat.add_assistant_message(
        (
            'First diagram:\n\n'
            '```mermaid\n'
            'flowchart TD\n'
            '    A[Start] --> B[End]\n'
            '```\n\n'
            'Implementation snippet:\n\n'
            '```python\n'
            'def run() -> int:\n'
            '    return 42\n'
            '```'
        ),
        mark_unread=False,
    )
    chat.add_user_message('Now show sequence')
    chat.add_assistant_message(
        '```mermaid\nsequenceDiagram\n    UI->>Worker: Run\n    Worker-->>UI: Done\n```',
        mark_unread=False,
    )
    service.select_panel('spec')
    service.select_panel('discover')
    service.select_discover_chat(chat.id)
    service.discover.set_focus_area('chat')

    app = WorkspaceApp(size=(1000, 640), fps=0, service=service)
    try:
        app.run_frame(0.5)
        pygame.event.post(
            pygame.event.Event(pygame.KEYDOWN, {'key': pygame.K_o, 'mod': 0, 'unicode': 'o'})
        )
        app.run_frame(0.05)
        state = service.workspace.inspected_diagram
        assert state is not None
        assert len(state.blocks) == 3
        assert state.block_index == 0
        assert state.title == 'Sequence'
        assert state.is_diagram is True

        pygame.event.post(
            pygame.event.Event(
                pygame.KEYDOWN, {'key': pygame.K_UP, 'mod': pygame.KMOD_ALT, 'unicode': ''}
            )
        )
        pygame.event.post(
            pygame.event.Event(
                pygame.KEYDOWN, {'key': pygame.K_DOWN, 'mod': pygame.KMOD_ALT, 'unicode': ''}
            )
        )
        app.run_frame(0.05)
        assert state.block_index == 0

        pygame.event.post(
            pygame.event.Event(
                pygame.KEYDOWN, {'key': pygame.K_RIGHT, 'mod': pygame.KMOD_ALT, 'unicode': ''}
            )
        )
        app.run_frame(0.05)
        assert state.block_index == 1
        assert state.language == 'python'
        assert state.is_diagram is False
        assert state.show_source is True

        pygame.event.post(
            pygame.event.Event(
                pygame.KEYDOWN, {'key': pygame.K_RIGHT, 'mod': pygame.KMOD_ALT, 'unicode': ''}
            )
        )
        app.run_frame(0.05)
        assert state.block_index == 2
        assert state.title == 'Flowchart · TD'
        assert state.is_diagram is True
        assert state.show_source is False

        pygame.event.post(
            pygame.event.Event(
                pygame.KEYDOWN, {'key': pygame.K_LEFT, 'mod': pygame.KMOD_ALT, 'unicode': ''}
            )
        )
        app.run_frame(0.05)
        assert state.block_index == 1

        pygame.event.post(
            pygame.event.Event(
                pygame.KEYDOWN, {'key': pygame.K_LEFT, 'mod': pygame.KMOD_ALT, 'unicode': ''}
            )
        )
        app.run_frame(0.05)
        assert state.block_index == 0
        assert service.workspace.active_panel == 'discover'

        pygame.event.post(
            pygame.event.Event(pygame.KEYDOWN, {'key': pygame.K_ESCAPE, 'mod': 0, 'unicode': ''})
        )
        app.run_frame(0.05)
        assert service.workspace.inspected_diagram is None

        pygame.event.post(
            pygame.event.Event(pygame.KEYDOWN, {'key': pygame.K_b, 'mod': 0, 'unicode': 'b'})
        )
        app.run_frame(0.05)
        assert service.workspace.inspected_diagram is None
        assert service.workspace.active_panel == 'spec'
    finally:
        pygame.quit()


def test_spec_and_plan_render_markdown_and_clickable_links(tmp_path: Path) -> None:
    target_file = tmp_path / 'runner.py'
    target_file.write_text('def step_one():\n    return 1\n', encoding='utf-8')

    service = IdeService(
        project_root=tmp_path,
        stats_repository=ProcStatsRepository(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=NoopAgentRunner(),
        bot_runner=NoopBotRunner(),
    )
    spec = service.create_spec(
        'Render **Markdown** cleanly with `inline_code` and `runner.py:2` references.',
        name='Rich Markdown Spec',
    )
    spec.context = (
        '### Agreed Approach\n'
        '- Reuse `draw_markdown` in `spec.py` and `plan.py`\n'
        '- Support clickable links like [runner.py](ide://file/runner.py#L2)'
    )
    spec.complete_zero_state(['Verified `runner.py:1` exports `step_one`'])
    service.add_criterion('Inline `code` and **bold** render in criteria', spec.id)
    plan = service.create_plan(
        'Markdown Integration Plan',
        'Render **Planned State** with `measure_markdown` and jump via `runner.py:2`.',
        spec_id=spec.id,
    )
    service.create_task('Update `plan.py` to draw **Markdown** tasks at `runner.py:1`.', plan.id)
    service.select_spec(spec.id)
    service.select_plan(plan.id)
    service.select_panel('spec')

    app = WorkspaceApp(size=(1280, 820), fps=0, service=service)
    try:
        app.run_frame(0.5)
        assert app._last_layout is not None
        spec_widgets = app._last_layout['widgets']['spec']
        assert spec_widgets.get('end_state_markdown') is not None
        assert spec_widgets.get('zero_state_markdown') is not None
        assert spec_widgets.get('context_markdown') is not None
        assert len(spec_widgets.get('criteria_markdown', {})) == 1
        spec_links = spec_widgets.get('link_buttons', [])
        assert spec_links

        _link, link_rect = spec_links[0]
        pygame.event.post(
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, {'pos': link_rect.center, 'button': 1})
        )
        app.run_frame(0.05)
        assert service.workspace.active_panel == 'explore'
        assert service.explorer.explorer.selected_path is not None
        assert Path(service.explorer.explorer.selected_path).name == 'runner.py'

        service.select_panel('plan')
        app.run_frame(0.5)
        plan_widgets = app._last_layout['widgets']['plan']
        assert plan_widgets.get('plan_state_markdown') is not None
        assert len(plan_widgets.get('task_markdown', {})) == 1
        assert plan_widgets.get('link_buttons')
    finally:
        pygame.quit()
