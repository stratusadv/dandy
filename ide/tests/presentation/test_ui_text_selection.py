import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.console import ConsoleEntry, ConsoleEntryKind
from dandy_ide.domain.workspace import SystemStats
from dandy_ide.infrastructure.file_repository import FileDocumentRepository
from dandy_ide.infrastructure.file_tree import DiskFileTreeRepository
from dandy_ide.infrastructure.noop_runners import NoopAgentRunner, NoopBotRunner
from dandy_ide.presentation.workspace_app import WorkspaceApp


class _FakeStatsRepo:
    def read(self) -> SystemStats:
        return SystemStats()


class _FakeClipboard:
    def __init__(self) -> None:
        self.text = ''

    def get_text(self) -> str:
        return self.text

    def set_text(self, text: str) -> None:
        self.text = text


def _make_app(tmp_path):
    (tmp_path / 'notes.md').write_text(
        '# Rocket Notes 🚀\n\nAlpha bravo charlie delta echo.\n\n- [ ] Task item\n',
        encoding='utf-8',
    )
    (tmp_path / 'emoji_code.py').write_text('label = "Hi 👨\u200d👩\u200d👧\u200d👦 ok"\n', encoding='utf-8')
    service = IdeService(
        project_root=tmp_path,
        stats_repository=_FakeStatsRepo(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=NoopAgentRunner(),
        bot_runner=NoopBotRunner(),
    )
    clipboard = _FakeClipboard()
    app = WorkspaceApp(size=(1280, 800), fps=0, service=service, clipboard=clipboard)
    return app, service, clipboard


def _drag(app: WorkspaceApp, start: tuple[int, int], end: tuple[int, int]) -> None:
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=start),
            pygame.event.Event(pygame.MOUSEMOTION, pos=end, rel=(end[0] - start[0], end[1] - start[1])),
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=end),
        ],
    )


def _press_ctrl_c(app: WorkspaceApp) -> None:
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_c, mod=pygame.KMOD_CTRL, unicode='')
        ],
    )


def _press_ctrl_a(app: WorkspaceApp) -> None:
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_a, mod=pygame.KMOD_CTRL, unicode='')
        ],
    )


def test_discover_cross_message_drag_select_and_copy_with_emoji(tmp_path):
    app, service, clipboard = _make_app(tmp_path)
    try:
        service.select_panel('discover')
        chat = service.discover.library.create_chat('Emoji Chat')
        chat.add_user_message('Ship 🚀 feature with 🇺🇸 flag')
        chat.add_assistant_message('Confirmed ✅ ready with `inline_fn()` and 👨\u200d👩\u200d👧\u200d👦!')
        service.select_discover_chat(chat.id)
        service.tick(1.0)
        app.run_frame(0.016)
        assert app._last_layout is not None

        doc = app._last_layout['selectable_documents']['discover']
        assert len(doc.lines) >= 2
        first_line = doc.lines[0]
        last_line = doc.lines[-1]
        _drag(
            app,
            (first_line.rect.left + 2, first_line.rect.centery),
            (last_line.rect.right - 2, last_line.rect.centery),
        )
        assert app._ui_text_selection is not None
        assert not app._ui_text_selection.is_empty

        _press_ctrl_c(app)
        assert '🚀' in clipboard.text
        assert '🇺🇸' in clipboard.text
        assert '✅' in clipboard.text
        assert 'inline_fn()' in clipboard.text
        assert '👨\u200d👩\u200d👧\u200d👦' in clipboard.text
        assert '\n\n' in clipboard.text
    finally:
        app.presenter.release()
        pygame.quit()


def test_spec_drag_selects_without_editing_while_clean_click_edits(tmp_path):
    app, service, clipboard = _make_app(tmp_path)
    try:
        spec = service.planning.create_spec(
            'Render color 🚀 emoji cleanly across panels',
            str(tmp_path),
            name='Emoji Support',
            mode='full',
            context='Discussed Twemoji zip architecture.',
        )
        service.select_spec(spec.id)
        service.select_panel('spec')
        service.tick(1.0)
        app.run_frame(0.016)
        assert app._last_layout is not None

        doc = app._last_layout['selectable_documents']['spec']
        end_line = next(line for line in doc.lines if line.item_id == 'spec:end_state')
        _drag(
            app,
            (end_line.rect.left + 2, end_line.rect.centery),
            (end_line.rect.right - 2, end_line.rect.centery),
        )
        assert app.active_field is None
        assert app._ui_text_selection is not None
        _press_ctrl_c(app)
        assert '🚀' in clipboard.text

        # First clean click clears the selection without jumping straight into edit mode.
        click_pos = (end_line.rect.left + 12, end_line.rect.centery)
        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=click_pos),
                pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=click_pos),
            ],
        )
        assert app._ui_text_selection is None
        assert app.active_field is None

        # Second clean click (at a different spot so it isn't a double-click) opens inline edit mode.
        second_click_pos = (end_line.rect.left + 48, end_line.rect.centery)
        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=second_click_pos),
                pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=second_click_pos),
            ],
        )
        assert app.active_field == 'spec_edit_end_state'
    finally:
        app.presenter.release()
        pygame.quit()


def _seed_valid_spec(service: IdeService, tmp_path, end_state: str, name: str):
    spec = service.planning.create_spec(end_state, str(tmp_path), name=name, mode='full')
    spec.criteria = ['Criterion 1']
    spec.zero_state = ['Baseline fact']
    spec.zero_state_ready = True
    return spec


def test_plan_drag_select_and_ctrl_a_copy(tmp_path):
    app, service, clipboard = _make_app(tmp_path)
    try:
        spec = _seed_valid_spec(service, tmp_path, 'Emoji spec', 'Emoji')
        plan = service.planning.create_plan('Emoji Plan', 'Ship ✨ emoji rendering')
        plan.add_task('Add Twemoji 🚀 archive loader')
        service.select_spec(spec.id)
        service.select_plan(plan.id)
        service.select_panel('plan')
        service.tick(1.0)
        app.run_frame(0.016)
        assert app._last_layout is not None

        _press_ctrl_a(app)
        assert app._ui_text_selection is not None
        _press_ctrl_c(app)
        assert 'Ship ✨ emoji rendering' in clipboard.text
        assert 'Add Twemoji 🚀 archive loader' in clipboard.text
    finally:
        app.presenter.release()
        pygame.quit()


def test_explore_markdown_reader_drag_double_click_word_and_margin_edit(tmp_path):
    app, service, clipboard = _make_app(tmp_path)
    try:
        service.select_panel('explore')
        service.explorer_open_file(str(tmp_path / 'notes.md'))
        service.tick(1.0)
        app.run_frame(0.016)
        assert app._last_layout is not None

        doc = app._last_layout['selectable_documents']['explore_markdown']
        prose_line = next(
            line for line in doc.lines if any('Alpha' in run.text for run in line.runs)
        )
        word_pos = (prose_line.rect.left + 8, prose_line.rect.centery)
        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=word_pos),
                pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=word_pos),
                pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=word_pos),
                pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=word_pos),
            ],
        )
        assert service.explorer.explorer.is_editing is False
        assert app._ui_text_selection is not None
        _press_ctrl_c(app)
        assert clipboard.text == 'Alpha'
    finally:
        app.presenter.release()
        pygame.quit()


def test_deviation_inspector_drag_select_and_escape_clears_before_closing(tmp_path):
    app, service, clipboard = _make_app(tmp_path)
    try:
        spec = _seed_valid_spec(service, tmp_path, 'Spec', 'Spec')
        plan = service.planning.create_plan('Plan', 'Planned state')
        task = plan.add_task('Task 1')
        deviation = task.record_deviation('Unexpected emoji 🚀 overflow in footer bar')
        service.select_spec(spec.id)
        service.select_plan(plan.id)
        service.select_panel('plan')
        service.inspect_deviation(deviation.id)
        service.tick(1.0)
        app.run_frame(0.016)
        assert app._last_layout is not None

        doc = app._last_layout['selectable_documents']['deviation_inspector']
        line = doc.lines[0]
        _drag(
            app,
            (line.rect.left + 2, line.rect.centery),
            (line.rect.right - 2, line.rect.centery),
        )
        assert app._ui_text_selection is not None
        _press_ctrl_c(app)
        assert 'Unexpected emoji 🚀 overflow' in clipboard.text

        # First Esc clears the text selection without closing the modal.
        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode='')
            ],
        )
        assert app._ui_text_selection is None
        assert service.workspace.inspected_deviation_id == deviation.id

        # Second Esc closes the modal.
        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode='')
            ],
        )
        assert service.workspace.inspected_deviation_id is None
    finally:
        app.presenter.release()
        pygame.quit()


def test_discover_tabbed_code_block_selection_and_wrapped_deviation_copy(tmp_path):
    app, service, clipboard = _make_app(tmp_path)
    try:
        service.select_panel('discover')
        chat = service.discover.library.create_chat('Tabs Code')
        chat.add_assistant_message('```go\n\tfmt.Println("🚀")\n```')
        service.select_discover_chat(chat.id)
        service.tick(1.0)
        app.run_frame(0.016)
        assert app._last_layout is not None

        doc = app._last_layout['selectable_documents']['discover']
        code_line = next(line for line in doc.lines if any(r.font_kind == 'code' for r in line.runs))
        _drag(
            app,
            (code_line.rect.left + 1, code_line.rect.centery),
            (code_line.rect.right - 1, code_line.rect.centery),
        )
        _press_ctrl_c(app)
        assert '\tfmt.Println("🚀")' == clipboard.text

        # Console Ctrl+A supersedes any prior Discover selection.
        service.console.console.append(
            ConsoleEntry('12:00:00', ConsoleEntryKind.NARRATION, 'Agent', 'Console line ✅')
        )
        service.toggle_agent_console(open_state=True)
        service.tick(1.0)
        app.run_frame(0.016)
        _press_ctrl_a(app)
        app.run_frame(0.016)
        assert app._ui_text_selection is None
        _press_ctrl_c(app)
        assert 'Console line ✅' in clipboard.text
    finally:
        app.presenter.release()
        pygame.quit()
