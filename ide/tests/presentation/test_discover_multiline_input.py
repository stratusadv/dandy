import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.workspace import SystemStats
from dandy_ide.infrastructure.file.repository import FileDocumentRepository
from dandy_ide.infrastructure.file.tree import DiskFileTreeRepository
from dandy_ide.infrastructure.noop_runners import NoopAgentRunner, NoopBotRunner
from dandy_ide.infrastructure.workspace_renderer.layout.discover import DISCOVER_INPUT_MAX_LINES
from dandy_ide.infrastructure.workspace_renderer.metrics import metrics_for_scale
from dandy_ide.presentation.workspace_app import WorkspaceApp


class _FakeStatsRepo:
    def read(self) -> SystemStats:
        return SystemStats()


def _make_app(tmp_path):
    service = IdeService(
        project_root=tmp_path,
        stats_repository=_FakeStatsRepo(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=NoopAgentRunner(),
        bot_runner=NoopBotRunner(),
    )
    app = WorkspaceApp(size=(1280, 800), fps=0, service=service)
    return app, service


def test_discover_multiline_input_grows_up_to_4_lines_and_sends(tmp_path):
    app, service = _make_app(tmp_path)
    try:
        service.select_panel('discover')
        chat = service.discover.library.create_chat('Composer Test')
        service.select_discover_chat(chat.id)
        service.tick(1.0)
        app.run_frame(0.016)
        assert app._last_layout is not None

        metrics = metrics_for_scale(service.settings.ui_scale)
        initial_discover = app._last_layout['widgets']['discover']
        base_input = initial_discover['input']
        assert base_input.height == metrics.input_height

        # Click composer to activate discover_input.
        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=base_input.center),
                pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=base_input.center),
            ],
        )
        assert app.active_field == 'discover_input'

        # Single line keeps base height.
        app.buffer = 'First line'
        app.cursor = len(app.buffer)
        app.run_frame(0.016)
        assert app._last_layout is not None
        h1 = app._last_layout['widgets']['discover']['input'].height
        assert h1 == metrics.input_height

        # Shift+Enter adds line 2 -> box grows upward, buttons stay bottom-aligned.
        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(
                    pygame.KEYDOWN, key=pygame.K_RETURN, mod=pygame.KMOD_SHIFT, unicode='\r'
                )
            ],
        )
        assert app.buffer == 'First line\n'
        app.buffer = 'First line\nSecond line'
        app.cursor = len(app.buffer)
        app.run_frame(0.016)
        w2 = app._last_layout['widgets']['discover']
        h2 = w2['input'].height
        assert h2 > h1
        assert w2['input'].bottom == base_input.bottom
        assert w2['send'].bottom == w2['input'].bottom
        assert w2['attach_image'].bottom == w2['input'].bottom
        assert w2['messages_area'].bottom < w2['input'].top

        # 3 lines -> grows again.
        app.buffer = 'Line 1\nLine 2\nLine 3'
        app.cursor = len(app.buffer)
        app.run_frame(0.016)
        h3 = app._last_layout['widgets']['discover']['input'].height
        assert h3 > h2

        # 4 lines -> reaches max height.
        app.buffer = 'Line 1\nLine 2\nLine 3\nLine 4'
        app.cursor = len(app.buffer)
        app.run_frame(0.016)
        h4 = app._last_layout['widgets']['discover']['input'].height
        assert h4 > h3
        assert DISCOVER_INPUT_MAX_LINES == 4

        # 6 lines -> stays capped at exact 4-line height.
        app.buffer = 'Line 1\nLine 2\nLine 3\nLine 4\nLine 5\nLine 6'
        app.cursor = len(app.buffer)
        app.run_frame(0.016)
        w6 = app._last_layout['widgets']['discover']
        assert w6['input'].height == h4
        assert w6['input_line_count'] == 6
        assert w6['messages_area'].bottom < w6['input'].top

        # Enter sends the multiline message and collapses composer back to 1 line.
        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN, mod=0, unicode='\r')
            ],
        )
        assert app.buffer == ''
        assert chat.messages[-1].content == 'Line 1\nLine 2\nLine 3\nLine 4\nLine 5\nLine 6'
        assert app._last_layout['widgets']['discover']['input'].height == metrics.input_height
    finally:
        app.presenter.release()
        pygame.quit()


def test_discover_multiline_input_grows_on_soft_wrap_without_newlines(tmp_path):
    app, service = _make_app(tmp_path)
    try:
        service.select_panel('discover')
        chat = service.discover.library.create_chat('Soft Wrap')
        service.select_discover_chat(chat.id)
        service.tick(1.0)
        app.run_frame(0.016)
        assert app._last_layout is not None

        metrics = metrics_for_scale(service.settings.ui_scale)
        base_input = app._last_layout['widgets']['discover']['input']
        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=base_input.center),
                pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=base_input.center),
            ],
        )
        app.buffer = ' '.join(['multiline'] * 40)
        app.cursor = len(app.buffer)
        app.run_frame(0.016)
        w = app._last_layout['widgets']['discover']
        assert w['input_line_count'] >= 2
        assert w['input'].height > metrics.input_height
    finally:
        app.presenter.release()
        pygame.quit()
