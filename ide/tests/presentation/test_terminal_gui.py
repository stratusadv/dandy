import json
from pathlib import Path

import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.theme import DEFAULT_THEME
from dandy_ide.infrastructure.connection_monitor import DefaultConnectionMonitor
from dandy_ide.infrastructure.file.repository import FileDocumentRepository
from dandy_ide.infrastructure.file.tree import DiskFileTreeRepository
from dandy_ide.infrastructure.git.code_repository import GitCodeRepository
from dandy_ide.infrastructure.image.repository import FileImageRepository
from dandy_ide.infrastructure.json.settings import JsonSettingsRepository
from dandy_ide.infrastructure.noop_runners import NoopAgentRunner, NoopBotRunner
from dandy_ide.infrastructure.state_paths import settings_schema_path
from dandy_ide.infrastructure.system.stats import ProcStatsRepository
from dandy_ide.infrastructure.terminal import NoopPtySpawner
from dandy_ide.presentation.workspace_app import WorkspaceApp


class _FakeClipboard:
    def __init__(self, initial: str = '') -> None:
        self.text = initial

    def get_text(self) -> str:
        return self.text

    def set_text(self, text: str) -> bool:
        self.text = text
        return True


def _make_terminal_app(
    tmp_path: Path,
    *,
    clipboard: _FakeClipboard | None = None,
    settings_repo: JsonSettingsRepository | None = None,
) -> tuple[WorkspaceApp, IdeService, NoopPtySpawner, _FakeClipboard]:
    spawner = NoopPtySpawner()
    clip = clipboard if clipboard is not None else _FakeClipboard()
    service = IdeService(
        project_root=tmp_path,
        stats_repository=ProcStatsRepository(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=NoopAgentRunner(),
        bot_runner=NoopBotRunner(),
        code_repository=GitCodeRepository(tmp_path),
        image_repository=FileImageRepository(),
        connection_monitor=DefaultConnectionMonitor(probe_network=False),
        settings_repository=settings_repo,
        pty_spawner=spawner,
        theme=DEFAULT_THEME,
    )
    service.settings.set('animations', False)
    app = WorkspaceApp(size=(1280, 720), fps=0, service=service, clipboard=clip)
    app.run_frame(0.016)
    return app, service, spawner, clip


def test_terminal_focused_key_passthrough_escape_hatches_and_sdl2_dedup(tmp_path: Path) -> None:
    app, service, spawner, clip = _make_terminal_app(
        tmp_path, clipboard=_FakeClipboard('echo hi\n')
    )
    try:
        # Open & focus with Ctrl+`
        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(
                    pygame.KEYDOWN, key=pygame.K_BACKQUOTE, mod=pygame.KMOD_CTRL, unicode=''
                )
            ],
        )
        assert service.terminal.is_open is True
        assert service.terminal.is_focused is True
        assert len(spawner.spawned) == 1
        proc = spawner.spawned[0]

        # Typing panel hotkeys ('e', '2', 'd') + Escape + Ctrl+C passes straight to PTY (no panel switch / close)
        initial_panel = service.workspace.active_panel
        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(pygame.KEYDOWN, key=pygame.K_2, mod=0, unicode='2'),
                pygame.event.Event(pygame.TEXTINPUT, text='2'),  # Must deduplicate!
                pygame.event.Event(pygame.KEYDOWN, key=pygame.K_d, mod=0, unicode='d'),
                pygame.event.Event(pygame.TEXTINPUT, text='d'),  # Must deduplicate!
                pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode=''),
                pygame.event.Event(
                    pygame.KEYDOWN, key=pygame.K_c, mod=pygame.KMOD_CTRL, unicode=''
                ),
            ],
        )
        assert service.workspace.active_panel == initial_panel
        assert service.terminal.is_open is True
        assert proc.written == [b'2', b'd', b'\x1b', b'\x03']

        # Bracketed paste via Ctrl+Shift+V wraps payload when ?2004h is enabled
        proc.push_output(b'\x1b[?2004h')
        app.run_frame(0.016)
        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(
                    pygame.KEYDOWN,
                    key=pygame.K_v,
                    mod=pygame.KMOD_CTRL | pygame.KMOD_SHIFT,
                    unicode='',
                )
            ],
        )
        assert proc.written[-1] == b'\x1b[200~echo hi\r\x1b[201~'

        # Escape hatches: new tab (Ctrl+Shift+T), split (Ctrl+Shift+\), maximize (Ctrl+Shift+M), search (Ctrl+Shift+F)
        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(
                    pygame.KEYDOWN,
                    key=pygame.K_t,
                    mod=pygame.KMOD_CTRL | pygame.KMOD_SHIFT,
                    unicode='',
                ),
                pygame.event.Event(
                    pygame.KEYDOWN,
                    key=pygame.K_BACKSLASH,
                    mod=pygame.KMOD_CTRL | pygame.KMOD_SHIFT,
                    unicode='',
                ),
                pygame.event.Event(
                    pygame.KEYDOWN,
                    key=pygame.K_m,
                    mod=pygame.KMOD_CTRL | pygame.KMOD_SHIFT,
                    unicode='',
                ),
            ],
        )
        assert len(service.terminal.tabs) == 2
        assert service.terminal.active_tab is not None
        assert len(service.terminal.active_tab.panes) == 2
        assert service.terminal.is_maximized is True
        assert app._last_layout is not None
        assert app._last_layout['terminal']['rect'].height > 500

        # Alt+Left cycles active split pane
        before_pane = service.terminal.active_pane.pane_id
        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(
                    pygame.KEYDOWN, key=pygame.K_LEFT, mod=pygame.KMOD_ALT, unicode=''
                )
            ],
        )
        assert service.terminal.active_pane is not None
        assert service.terminal.active_pane.pane_id != before_pane

        # Ctrl+Shift+F opens search bar and focuses terminal_search field
        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(
                    pygame.KEYDOWN,
                    key=pygame.K_f,
                    mod=pygame.KMOD_CTRL | pygame.KMOD_SHIFT,
                    unicode='',
                )
            ],
        )
        assert service.terminal.workspace.search.open is True
        assert app.active_field == 'terminal_search'
    finally:
        app.close()


def test_terminal_mouse_links_profiles_dividers_restart_and_tui_mouse_mode(tmp_path: Path) -> None:
    target_file = tmp_path / 'module.py'
    target_file.write_text('\n'.join(f'line_{i} = {i}' for i in range(1, 30)), encoding='utf-8')

    app, service, spawner, _clip = _make_terminal_app(tmp_path)
    try:
        service.toggle_terminal(open_state=True)
        pane = service.terminal.active_pane
        assert pane is not None
        spawner.spawned[0].push_output(b'FAIL module.py:12:3 assertion failed\r\n')
        app.run_frame(0.016)

        # 1. Profile menu popover opens and spawns chosen profile tab
        assert app._last_layout is not None
        profile_btn = app._last_layout['terminal']['profile_button']
        assert profile_btn is not None
        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=profile_btn.center),
                pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=profile_btn.center),
            ],
        )
        assert service.terminal.drawer.profile_menu_open is True
        assert app._last_layout['terminal']['profile_rows']
        second_profile_rect = app._last_layout['terminal']['profile_rows'][1][2]
        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(
                    pygame.MOUSEBUTTONDOWN, button=1, pos=second_profile_rect.center
                ),
                pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=second_profile_rect.center),
            ],
        )
        assert len(service.terminal.tabs) == 2
        assert service.terminal.drawer.profile_menu_open is False

        # Switch back to tab 0
        service.terminal.select_tab(service.terminal.tabs[0].tab_id)
        app.run_frame(0.016)

        # 2. Split pane and drag vertical divider
        service.terminal.split_active_pane()
        app.run_frame(0.016)
        div_rect = app._last_layout['terminal']['dividers'][0][1]
        body_rect = app._last_layout['terminal']['body']
        assert body_rect is not None
        target_x = body_rect.left + int(body_rect.width * 0.30)
        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=div_rect.center),
                pygame.event.Event(
                    pygame.MOUSEMOTION, pos=(target_x, div_rect.centery), buttons=(1, 0, 0)
                ),
                pygame.event.Event(
                    pygame.MOUSEBUTTONUP, button=1, pos=(target_x, div_rect.centery)
                ),
            ],
        )
        assert service.terminal.active_tab is not None
        assert 0.25 <= service.terminal.active_tab.split_ratios[0] <= 0.35

        # 3. TUI mouse reporting (?1000h + ?1006h) forwards SGR press/release to PTY
        left_pane_geom = app._last_layout['terminal']['panes'][0]
        spawner.spawned[0].push_output(b'\x1b[?1000h\x1b[?1006h')
        app.run_frame(0.016)
        spawner.spawned[0].written.clear()
        click_pos = (
            left_pane_geom['text_rect'].left + left_pane_geom['cell_width'] * 2 + 1,
            left_pane_geom['text_rect'].top + 2,
        )
        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=click_pos),
                pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=click_pos),
            ],
        )
        assert any(seq.startswith(b'\x1b[<0;3;1M') for seq in spawner.spawned[0].written)
        assert any(seq.startswith(b'\x1b[<0;3;1m') for seq in spawner.spawned[0].written)

        # Disable mouse reporting on left split pane and verify exiting a split pane auto-closes it
        spawner.spawned[0].push_output(b'\x1b[?1000l')
        spawner.spawned[0].mark_exited(0)
        app.run_frame(0.016)
        assert service.terminal.active_tab is not None
        assert len(service.terminal.active_tab.panes) == 1
        remaining_pane = service.terminal.active_pane
        assert remaining_pane is not None
        assert remaining_pane.pane_id != pane.pane_id
        assert remaining_pane.exited is False

        # Exiting the sole pane of tab 0 while tab 1 is open auto-closes tab 0 and focuses tab 1
        spawner.spawned[2].mark_exited(0)
        app.run_frame(0.016)
        assert len(service.terminal.tabs) == 1
        last_pane = service.terminal.active_pane
        assert last_pane is not None
        assert last_pane.exited is False

        # Exiting the sole remaining tab keeps it open with a clickable Restart button
        spawner.spawned[1].mark_exited(1)
        app.run_frame(0.016)
        assert last_pane.exited is True
        restart_btn = app._last_layout['terminal']['panes'][0]['restart_button']
        assert restart_btn is not None
        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=restart_btn.center),
                pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=restart_btn.center),
            ],
        )
        assert last_pane.exited is False

        # 4. Open file link jumps straight to Explore at line 12 and blurs terminal
        assert service.open_terminal_link(str(target_file), line_number=12) is True
        assert service.workspace.active_panel == 'explore'
        assert service.explorer.explorer.selected_file == str(target_file.resolve())
        assert service.terminal.is_focused is False
    finally:
        app.close()


def test_project_switch_preserves_terminal_sessions_and_palette_commands_and_climate_migration(
    tmp_path: Path,
) -> None:
    proj_a = tmp_path / 'proj_a'
    proj_b = tmp_path / 'proj_b'
    proj_a.mkdir()
    proj_b.mkdir()
    script = proj_a / 'hello.py'
    script.write_text('print("hello")\n', encoding='utf-8')

    # Seed legacy settings.json with old `agent_climate` key to verify migration -> `terminal_climate`
    values_path = tmp_path / 'settings.json'
    values_path.write_text(json.dumps({'effects': {'agent_climate': 'intense'}}), encoding='utf-8')
    settings_repo = JsonSettingsRepository(settings_schema_path(), values_path)

    app, service, spawner, _clip = _make_terminal_app(proj_a, settings_repo=settings_repo)
    try:
        assert service.settings.terminal_climate == 'intense'

        # Execute Command Palette actions: run file in terminal + open Agent Console in Debug Inspector
        service.explorer_open_file(str(script))
        service.open_command_palette()
        run_item = next(
            item for item in service.palette.filtered() if item.target_id == 'terminal_run_file'
        )
        service.execute_palette_item(run_item)
        assert service.terminal.is_open is True
        assert len(spawner.spawned) == 1
        assert any(b'hello.py' in chunk for chunk in spawner.spawned[0].written)

        service.open_command_palette()
        console_item = next(
            item for item in service.palette.filtered() if item.target_id == 'agent_console'
        )
        service.execute_palette_item(console_item)
        assert service.workspace.debug_inspector is not None
        assert service.workspace.debug_inspector.active_tab == 'console'
        service.close_debug_inspector()

        # Switch to proj_b and back to proj_a: proj_a's terminal stays alive & restores cleanly
        pane_a_id = service.terminal.active_pane.pane_id
        assert service.switch_project(str(proj_b)) is True
        assert service.terminal.active_pane is not None
        assert service.terminal.active_pane.pane_id != pane_a_id
        assert spawner.spawned[0].is_alive is True

        assert service.switch_project(str(proj_a)) is True
        assert service.terminal.active_pane is not None
        assert service.terminal.active_pane.pane_id == pane_a_id
    finally:
        app.close()

    # All project PTYs closed cleanly on app shutdown
    assert all(not proc.is_alive for proc in spawner.spawned)


def test_alt_up_and_alt_down_move_focus_between_panel_and_open_terminal(tmp_path: Path) -> None:
    app, service, spawner, _clip = _make_terminal_app(tmp_path)
    try:
        service.select_panel('build')
        app.run_frame(0.016)
        assert service.workspace.active_panel == 'build'

        # Open and focus terminal via Ctrl+`
        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(
                    pygame.KEYDOWN, key=pygame.K_BACKQUOTE, mod=pygame.KMOD_CTRL, unicode=''
                )
            ],
        )
        assert service.terminal.is_open is True
        assert service.terminal.is_focused is True
        proc = spawner.spawned[0]

        # Alt+Up blurs terminal back to the last active panel ('spec') WITHOUT collapsing it
        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(pygame.KEYDOWN, key=pygame.K_UP, mod=pygame.KMOD_ALT, unicode='')
            ],
        )
        assert service.terminal.is_open is True
        assert service.terminal.is_focused is False
        assert service.workspace.active_panel == 'build'
        assert proc.written == []

        # Panel hotkeys work again immediately while terminal stays visible
        app.run_frame(
            0.016,
            pending_events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_e, mod=0, unicode='e')],
        )
        assert service.workspace.active_panel == 'explore'
        assert service.terminal.is_open is True
        assert service.terminal.is_focused is False

        # Alt+Down jumps focus back down into the open terminal
        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(
                    pygame.KEYDOWN, key=pygame.K_DOWN, mod=pygame.KMOD_ALT, unicode=''
                )
            ],
        )
        assert service.terminal.is_open is True
        assert service.terminal.is_focused is True

        # Typing now goes back to the PTY
        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(pygame.KEYDOWN, key=pygame.K_x, mod=0, unicode='x'),
                pygame.event.Event(pygame.TEXTINPUT, text='x'),
            ],
        )
        assert proc.written == [b'x']
    finally:
        app.close()


def test_terminal_alt_f_search_80_percent_splitter_drag_bell_and_header_cleanup(
    tmp_path: Path,
) -> None:
    from dandy_ide.domain.events import FeedbackEvent
    from dandy_ide.infrastructure.sound import _EVENT_VOICES, synthesize_voice

    assert FeedbackEvent.TERMINAL_BELL in _EVENT_VOICES
    assert len(synthesize_voice(_EVENT_VOICES[FeedbackEvent.TERMINAL_BELL])) > 0

    app, service, spawner, _clip = _make_terminal_app(tmp_path)
    recorded_events: list[FeedbackEvent] = []
    original_emit = service.emit
    service.emit = lambda event: (recorded_events.append(event), original_emit(event))[1]  # type: ignore[method-assign]
    try:
        service.toggle_terminal(open_state=True)
        app.run_frame(0.016)
        assert app._last_layout is not None
        term_widgets = app._last_layout['terminal']
        assert 'clear_button' not in term_widgets
        assert 'maximize_button' not in term_widgets
        assert term_widgets['tabs']
        assert term_widgets['tabs'][0][2].left == term_widgets['header'].left

        # BEL character triggers FeedbackEvent.TERMINAL_BELL
        spawner.spawned[0].push_output(b'ding\x07\r\n')
        app.run_frame(0.016)
        assert FeedbackEvent.TERMINAL_BELL in recorded_events

        # Alt+F opens in-terminal search safely
        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(pygame.KEYDOWN, key=pygame.K_f, mod=pygame.KMOD_ALT, unicode='')
            ],
        )
        assert service.terminal.workspace.search.open is True
        assert app.active_field == 'terminal_search'

        # Dragging splitter up expands terminal up to 80% of window height
        splitter = app._last_layout['terminal']['splitter']
        assert splitter is not None
        viewport_h = app.screen.get_height()
        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=splitter.center),
                pygame.event.Event(
                    pygame.MOUSEMOTION, pos=(splitter.centerx, 20), buttons=(1, 0, 0)
                ),
                pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=(splitter.centerx, 20)),
            ],
        )
        app.run_frame(0.016)
        final_height = app._last_layout['terminal']['rect'].height
        assert abs(final_height - int(viewport_h * 0.80)) <= 4
    finally:
        app.close()


def test_top_bar_shows_init_git_dropdown_when_not_a_git_repo(tmp_path: Path) -> None:
    app, service, _spawner, _clip = _make_terminal_app(tmp_path)
    try:
        assert service.project.git_branch is None
        app.run_frame(0.016)
        assert app._last_layout is not None
        branch_button = app._last_layout['branch_button']
        assert branch_button is not None

        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=branch_button.center),
                pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=branch_button.center),
            ],
        )
        assert service.workspace.branch_dropdown_open is True
        assert app._last_layout['branch_dropdown'] is not None
        assert app._last_layout['branch_dropdown']['init_repo'] is not None
    finally:
        app.close()


def test_missing_glyph_fallback_avoids_tofu_box_and_debug_inspector_rows_and_space(
    tmp_path: Path,
) -> None:
    import sqlite3

    from dandy_ide.domain.theme import Theme
    from dandy_ide.infrastructure.diagnostics.collector import _collect_state_rows
    from dandy_ide.infrastructure.diagnostics.workspace_inspector import _inspect_sqlite
    from dandy_ide.infrastructure.fonts import font_supported_codepoints, load_font
    from dandy_ide.infrastructure.workspace_renderer import WorkspaceRenderer

    # 1. Global missing-glyph fallback: Inter lacks U+25BE ('▾'), Painter must route to fallback font
    pygame.init()
    try:
        inter_font = load_font(14, family='Inter')
        inter_cps = font_supported_codepoints(inter_font)
        assert inter_cps is not None
        assert ord('▾') not in inter_cps

        surface = pygame.Surface((200, 60))
        renderer = WorkspaceRenderer(surface)
        renderer.painter.theme = Theme('dark')
        runs = renderer.painter._iter_render_runs(inter_font, 'Label ▾\ufe0f ok')
        # Orphaned FE0F stripped; '▾' routed to bundled fallback font instead of primary Inter
        assert all('\ufe0f' not in seg for _kind, seg in runs)
        chevron_runs = [(kind, seg) for kind, seg in runs if '▾' in seg]
        assert chevron_runs == [('fallback', '▾')]
    finally:
        pygame.quit()

    # 2. Debug Inspector SQLite last-50-rows summary + State & Perf total .dandy space usage row
    dandy_dir = tmp_path / '.dandy'
    db_path = dandy_dir / 'ide' / 'workspace.db'
    db_path.parent.mkdir(parents=True, exist_ok=True)
    (dandy_dir / 'sample.log').write_text('x' * 2048, encoding='utf-8')

    conn = sqlite3.connect(db_path)
    conn.execute('CREATE TABLE items (id INTEGER PRIMARY KEY, label TEXT)')
    conn.executemany(
        'INSERT INTO items (id, label) VALUES (?, ?)', [(idx, f'row-{idx}') for idx in range(1, 76)]
    )
    conn.commit()
    conn.close()

    sqlite_items = _inspect_sqlite(db_path)
    summary_item = next(item for item in sqlite_items if item.title == 'SQLite Store Summary')
    table_item = next(item for item in sqlite_items if item.title == 'Table: items')
    assert 'row-75' in summary_item.detail
    assert 'row-26' in summary_item.detail
    assert 'row-25,' not in summary_item.detail
    assert 'Last 50 of 75 rows' in table_item.detail
    assert 'row-75' in table_item.detail

    app, service, _spawner, _clip = _make_terminal_app(tmp_path)
    try:
        from dandy_ide.domain.diagnostics.models import FramePerfSnapshot

        state_rows = _collect_state_rows(service, tmp_path, FramePerfSnapshot())
        assert state_rows[-1].label == 'Total .dandy Space Usage'
        assert 'KB' in state_rows[-1].value or 'B' in state_rows[-1].value
        assert 'Project .dandy' in state_rows[-1].detail
    finally:
        app.close()


def test_terminal_bell_flash_follows_theme_and_covers_whole_body_not_header(tmp_path: Path) -> None:
    app, service, spawner, _clip = _make_terminal_app(tmp_path)
    try:
        service.toggle_terminal(open_state=True)
        pane = service.terminal.active_pane
        assert pane is not None
        spawner.spawned[0].push_output(b'rendered line on top row\r\n')
        app.run_frame(0.016)
        assert app._last_layout is not None

        for theme_mode in ('dark', 'rose_pine', 'light'):
            service.settings.set('appearance.theme', theme_mode)
            pane.bell_pulse.tick(1.0)
            app.run_frame(0.016)

            header = app._last_layout['terminal']['header']
            body = app._last_layout['terminal']['body']
            pane_geom = app._last_layout['terminal']['panes'][0]
            assert body is not None

            header_point = (header.centerx, header.centery)
            text_row_bg_point = (pane_geom['text_rect'].right - 6, pane_geom['text_rect'].top + 4)
            bottom_blank_point = (body.centerx, body.bottom - 10)

            header_before = app.screen.get_at(header_point)[:3]
            text_row_before = app.screen.get_at(text_row_bg_point)[:3]
            bottom_before = app.screen.get_at(bottom_blank_point)[:3]

            # Trigger BEL flash and render next frame
            spawner.spawned[0].push_output(b'\x07')
            app.run_frame(0.001)
            assert service.has_active_motion() is True

            header_after = app.screen.get_at(header_point)[:3]
            text_row_after = app.screen.get_at(text_row_bg_point)[:3]
            bottom_after = app.screen.get_at(bottom_blank_point)[:3]

            # Header (top bar) is unaffected
            assert header_after == header_before
            # Both the occupied text row AND blank lower body flash identically toward theme.accent
            assert text_row_after != text_row_before
            assert bottom_after != bottom_before
            assert text_row_after == bottom_after

            accent = service.theme.accent
            bg = service.theme.background
            for channel in range(3):
                if accent[channel] > bg[channel] + 15:
                    assert bottom_after[channel] > bottom_before[channel]
                elif accent[channel] < bg[channel] - 15:
                    assert bottom_after[channel] < bottom_before[channel]
    finally:
        app.close()


def test_terminal_tab_status_indicators_render_in_expanded_and_collapsed_bar(
    tmp_path: Path,
) -> None:
    app, service, spawner, _clip = _make_terminal_app(tmp_path)
    try:
        service.terminal.open(animated=False, focus=True, ensure_tab=True)
        tab_idle = service.terminal.tabs[0]
        tab_busy = service.terminal.new_tab(custom_title='just test-core')
        tab_err = service.terminal.new_tab(custom_title='just lint')
        service.terminal.select_tab(tab_idle.tab_id)

        spawner.spawned[1].foreground_busy = True
        spawner.spawned[2].push_output(b'\x1b]133;D;1\x07')
        app.run_frame(0.016)

        # Expanded tabs show green (idle), purple (busy), and red (error) circles
        term_w = app._last_layout['terminal']
        assert len(term_w['tabs']) == 3
        expected_colors = (
            service.theme.color('status_complete'),
            service.theme.color('status_in_progress'),
            service.theme.color('status_errored'),
        )
        for (_tab_id, _title, tab_rect, _close_rect), expected_rgb in zip(
            term_w['tabs'], expected_colors, strict=True
        ):
            dot_x = (
                tab_rect.left
                + app.renderer.painter.scaled_pixels(10)
                + max(3, app.renderer.painter.scaled_pixels(4))
            )
            assert app.screen.get_at((dot_x, tab_rect.centery))[:3] == expected_rgb

        # Collapse terminal: indicators remain visible and clicking a chip opens that tab
        service.terminal.collapse(animated=False)
        app.run_frame(0.016)
        collapsed_w = app._last_layout['terminal']
        assert collapsed_w['expanded'] is False
        assert len(collapsed_w['collapsed_tabs']) == 3
        for (_tab_id, _title, chip_rect), expected_rgb in zip(
            collapsed_w['collapsed_tabs'], expected_colors, strict=True
        ):
            dot_x = (
                chip_rect.left
                + app.renderer.painter.scaled_pixels(8)
                + max(3, app.renderer.painter.scaled_pixels(4))
            )
            assert app.screen.get_at((dot_x, chip_rect.centery))[:3] == expected_rgb

        # Clicking the 3rd collapsed chip (error tab) selects it and expands the terminal
        err_chip_center = collapsed_w['collapsed_tabs'][2][2].center
        pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=err_chip_center))
        pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=err_chip_center))
        app.run_frame(0.016)
        assert service.terminal.is_open is True
        assert service.terminal.active_tab is not None
        assert service.terminal.active_tab.tab_id == tab_err.tab_id
    finally:
        app.close()
