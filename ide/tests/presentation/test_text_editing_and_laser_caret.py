from __future__ import annotations

import os
import time
from typing import TYPE_CHECKING

import pygame
import pytest

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.workspace import SystemStats
from dandy_ide.infrastructure.clipboard import MemoryClipboard
from dandy_ide.infrastructure.file.repository import FileDocumentRepository
from dandy_ide.infrastructure.file.tree import DiskFileTreeRepository
from dandy_ide.infrastructure.workspace_renderer.laser_caret import LaserCaretTracker
from dandy_ide.presentation.input_routing import text_entry
from dandy_ide.presentation.workspace_app import WorkspaceApp
from tests.fakes import StubAgentRunner, StubBotRunner

if TYPE_CHECKING:
    from pathlib import Path


class _FakeStats:
    def read(self) -> SystemStats:
        return SystemStats(processor_percent=12.0, memory=24.0)


@pytest.fixture()
def app_fixture(tmp_path: Path):
    os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
    os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')
    repo = tmp_path / 'project'
    repo.mkdir()
    (repo / 'alpha.py').write_text('x = 1\n', encoding='utf-8')
    service = IdeService(
        project_root=str(repo),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        code_repository=None,
        stats_repository=_FakeStats(),
        agent_runner=StubAgentRunner(),
        bot_runner=StubBotRunner(),
    )
    clipboard = MemoryClipboard()
    app = WorkspaceApp(fps=0, service=service, clipboard=clipboard)
    app.run_frame(0.016)
    try:
        yield app, service, clipboard
    finally:
        app.close()


def _key(key_code: int, *, mod: int = 0, text: str = '') -> pygame.event.Event:
    return pygame.event.Event(pygame.KEYDOWN, key=key_code, mod=mod, unicode=text)


def _type_text(app: WorkspaceApp, value: str) -> None:
    events = [_key(ord(ch) if ord(ch) < 128 else 0, text=ch) for ch in value]
    app.run_frame(0.016, pending_events=events)


def test_text_entry_helpers_paste_word_span_and_line_start() -> None:
    assert text_entry.sanitize_pasted_text('hello\n', multiline=False) == 'hello'
    assert text_entry.sanitize_pasted_text('  first  \n\n  second \r\n', multiline=False) == (
        'first second'
    )
    assert text_entry.sanitize_pasted_text('  keep spaces  ', multiline=False) == '  keep spaces  '
    assert text_entry.sanitize_pasted_text('a\r\nb\n', multiline=True) == 'a\nb\n'

    sample = 'hello world_123!'
    assert text_entry.word_span_at(sample, 1) == (0, 5)
    assert text_entry.word_span_at(sample, 8) == (6, 15)
    assert text_entry.word_span_at(sample, 15) == (15, 16)

    assert text_entry.delete_to_line_start_at_cursor('alpha beta', 6) == ('beta', 0)
    assert text_entry.delete_to_line_start_at_cursor('line1\nline2 end', 11) == ('line1\n end', 6)


def test_laser_caret_tracker_glides_snaps_and_blinks() -> None:
    tracker = LaserCaretTracker()
    tracker.update_target('field:search', 100.0, 50.0, animated=True)
    assert not tracker.is_gliding
    assert tracker.head_x == 100.0
    assert tracker.trail_x == 100.0

    tracker.update_target('field:search', 220.0, 50.0, animated=True)
    assert tracker.is_gliding
    tracker.tick(0.02, animated=True)
    assert 100.0 < tracker.trail_x < tracker.head_x < 220.0
    assert tracker.is_visible

    for _ in range(80):
        tracker.tick(0.02, animated=True)
    assert not tracker.is_gliding
    assert tracker.head_x == 220.0
    assert tracker.trail_x == 220.0

    tracker.update_target('command_palette', 40.0, 30.0, animated=True)
    assert not tracker.is_gliding
    assert tracker.head_x == 40.0

    tracker.tick(1.2, animated=True)
    assert not tracker.is_visible
    assert tracker.seconds_until_next_blink_flip() is not None


def test_single_line_field_standard_editing_undo_redo_and_small_paste(app_fixture) -> None:
    app, service, clipboard = app_fixture
    service.select_panel('explore')
    app.run_frame(0.016)

    app.run_frame(0.016, pending_events=[_key(pygame.K_SLASH, text='/')])
    assert app.active_field == 'explore_search'

    _type_text(app, 'alpha beta gamma')
    assert app.buffer == 'alpha beta gamma'
    assert app.cursor == len('alpha beta gamma')

    # Ctrl+Shift+Left selects 'gamma', Ctrl+C copies only selection, Delete removes it.
    app.run_frame(
        0.016,
        pending_events=[
            _key(pygame.K_LEFT, mod=pygame.KMOD_CTRL | pygame.KMOD_SHIFT),
            _key(pygame.K_c, mod=pygame.KMOD_CTRL),
        ],
    )
    assert clipboard.get_text() == 'gamma'
    app.run_frame(0.016, pending_events=[_key(pygame.K_DELETE)])
    assert app.buffer == 'alpha beta '

    # Ctrl+Z undoes deletion, Ctrl+Shift+Z redoes it.
    app.run_frame(0.016, pending_events=[_key(pygame.K_z, mod=pygame.KMOD_CTRL)])
    assert app.buffer == 'alpha beta gamma'
    app.run_frame(
        0.016, pending_events=[_key(pygame.K_z, mod=pygame.KMOD_CTRL | pygame.KMOD_SHIFT)]
    )
    assert app.buffer == 'alpha beta '

    # Ctrl+U clears to line start, Ctrl+Y / Ctrl+Z round-trip works.
    app.run_frame(0.016, pending_events=[_key(pygame.K_u, mod=pygame.KMOD_CTRL)])
    assert app.buffer == ''
    app.run_frame(0.016, pending_events=[_key(pygame.K_z, mod=pygame.KMOD_CTRL)])
    assert app.buffer == 'alpha beta '
    app.run_frame(0.016, pending_events=[_key(pygame.K_y, mod=pygame.KMOD_CTRL)])
    assert app.buffer == ''

    # Small multi-line paste with trailing newline collapses cleanly via Ctrl+Shift+V.
    clipboard.set_text('  short_one  \n  short_two \n')
    app.run_frame(
        0.016, pending_events=[_key(pygame.K_v, mod=pygame.KMOD_CTRL | pygame.KMOD_SHIFT)]
    )
    assert app.buffer == 'short_one short_two'

    # Ctrl+A + Shift+Delete cuts all; Shift+Insert pastes back.
    app.run_frame(
        0.016,
        pending_events=[
            _key(pygame.K_a, mod=pygame.KMOD_CTRL),
            _key(pygame.K_DELETE, mod=pygame.KMOD_SHIFT),
        ],
    )
    assert app.buffer == ''
    assert clipboard.get_text() == 'short_one short_two'
    app.run_frame(0.016, pending_events=[_key(pygame.K_INSERT, mod=pygame.KMOD_SHIFT)])
    assert app.buffer == 'short_one short_two'


def test_single_line_field_mouse_click_drag_double_and_triple_click(app_fixture) -> None:
    app, service, _clipboard = app_fixture
    service.select_panel('explore')
    app.run_frame(0.016)
    app.run_frame(0.016, pending_events=[_key(pygame.K_SLASH, text='/')])
    _type_text(app, 'alpha beta gamma')
    app.run_frame(0.016)

    hitbox = app.renderer.painter.active_field_hitbox
    assert hitbox is not None
    assert hitbox.field_name == 'explore_search'

    # Click inside 'beta' (between 'alpha ' and ' gamma').
    before_beta_w = app.renderer.painter._measure_text(hitbox.font, 'alpha be')
    click_y = hitbox.rect.centery
    click_x = hitbox.text_left + before_beta_w - hitbox.scroll_x
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(click_x, click_y)),
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=(click_x, click_y)),
        ],
    )
    assert 6 <= app.cursor <= 10
    assert app.selection_anchor is None

    # Double-click on 'beta' selects 'beta'.
    app._last_field_click_at = time.monotonic() - 1.0
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(click_x, click_y)),
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=(click_x, click_y)),
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(click_x, click_y)),
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=(click_x, click_y)),
        ],
    )
    assert text_entry.selected_text(app.buffer, app.selection_anchor, app.cursor) == 'beta'

    # Third click selects entire field.
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(click_x, click_y)),
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=(click_x, click_y)),
        ],
    )
    assert text_entry.selected_text(app.buffer, app.selection_anchor, app.cursor) == (
        'alpha beta gamma'
    )

    # Drag across 'alpha'.
    app._last_field_click_at = time.monotonic() - 1.0
    start_x = hitbox.text_left - hitbox.scroll_x
    end_x = (
        hitbox.text_left
        + app.renderer.painter._measure_text(hitbox.font, 'alpha')
        - hitbox.scroll_x
    )
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(start_x, click_y)),
            pygame.event.Event(
                pygame.MOUSEMOTION,
                pos=(end_x, click_y),
                rel=(end_x - start_x, 0),
                buttons=(1, 0, 0),
            ),
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=(end_x, click_y)),
        ],
    )
    assert text_entry.selected_text(app.buffer, app.selection_anchor, app.cursor) == 'alpha'


def test_multiline_field_mouse_placement_and_drag(app_fixture) -> None:
    app, service, _clipboard = app_fixture
    service.settings.animations = False
    service.select_panel('discover')
    service.create_discover_chat('Test Chat')
    app.run_frame(0.016)
    app.apply_outcome(text_entry.ActivateField('discover_input', 'first line\nsecond line'))
    app.run_frame(0.016)

    hitbox = app.renderer.painter.active_field_hitbox
    assert hitbox is not None
    assert hitbox.field_name == 'discover_input'
    assert hitbox.multiline is True
    assert len(hitbox.visible_lines) >= 2

    line1_y = hitbox.top_offset + hitbox.line_height // 2
    line2_y = hitbox.top_offset + hitbox.line_height + hitbox.line_height // 2
    line1_x = hitbox.text_left + app.renderer.painter._measure_text(hitbox.font, 'fir')
    line2_x = hitbox.text_left + app.renderer.painter._measure_text(hitbox.font, 'sec')

    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(line1_x, line1_y)),
            pygame.event.Event(
                pygame.MOUSEMOTION,
                pos=(line2_x, line2_y),
                rel=(line2_x - line1_x, line2_y - line1_y),
                buttons=(1, 0, 0),
            ),
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=(line2_x, line2_y)),
        ],
    )
    selected = text_entry.selected_text(app.buffer, app.selection_anchor, app.cursor)
    assert selected == 'st line\nsec'


def test_command_palette_selection_editing_and_no_double_textinput(app_fixture) -> None:
    app, service, clipboard = app_fixture
    service.open_command_palette()
    app.run_frame(0.016)

    _type_text(app, 'alpha beta')
    palette = service.palette.palette
    assert palette.query == 'alpha beta'

    # Shift+Ctrl+Left selects 'beta', Ctrl+C copies only 'beta'.
    app.run_frame(
        0.016,
        pending_events=[
            _key(pygame.K_LEFT, mod=pygame.KMOD_CTRL | pygame.KMOD_SHIFT),
            _key(pygame.K_c, mod=pygame.KMOD_CTRL),
        ],
    )
    assert palette.selection_range == (6, 10)
    assert clipboard.get_text() == 'beta'

    # Ctrl+A + typing 'x' + SDL TEXTINPUT 'x' replaces selection once (never double-types 'xx').
    app.run_frame(
        0.016,
        pending_events=[
            _key(pygame.K_a, mod=pygame.KMOD_CTRL),
            _key(pygame.K_x, text='x'),
            pygame.event.Event(pygame.TEXTINPUT, text='x'),
        ],
    )
    assert palette.query == 'x'
    assert palette.selection_range is None

    # Mouse double-click on Command Palette query selects word.
    _type_text(app, 'yz hello')
    app.run_frame(0.016)
    hitbox = app.renderer.painter.active_field_hitbox
    assert hitbox is not None
    assert hitbox.field_name == 'command_palette'
    word_x = (
        hitbox.text_left
        + app.renderer.painter._measure_text(hitbox.font, 'xyz he')
        - hitbox.scroll_x
    )
    word_y = hitbox.rect.centery
    app._last_field_click_at = time.monotonic() - 1.0
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(word_x, word_y)),
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=(word_x, word_y)),
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(word_x, word_y)),
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=(word_x, word_y)),
        ],
    )
    assert palette.selection_range == (4, 9)


def test_laser_caret_glides_in_field_palette_and_terminal(app_fixture) -> None:
    app, service, _clipboard = app_fixture
    service.settings.animations = True

    # 1. Text input field glide
    service.select_panel('explore')
    app.run_frame(0.016)
    app.run_frame(0.016, pending_events=[_key(pygame.K_SLASH, text='/')])
    _type_text(app, 'hello world')
    app.run_frame(0.016)
    for _ in range(80):
        app.run_frame(0.02)
    tracker = app.renderer.painter.laser_caret
    assert tracker.context_key == 'field:explore_search'
    assert not tracker.is_gliding

    app.run_frame(0.016, pending_events=[_key(pygame.K_HOME)])
    assert tracker.is_gliding
    app.run_frame(0.02)
    assert abs(tracker.head_x - tracker.trail_x) > 2.0

    # 2. Command Palette glide
    service.open_command_palette()
    app.run_frame(0.016)
    _type_text(app, 'command palette test')
    app.run_frame(0.016)
    for _ in range(80):
        app.run_frame(0.02)
    assert tracker.context_key == 'command_palette'
    app.run_frame(0.016, pending_events=[_key(pygame.K_HOME)])
    assert tracker.is_gliding
    app.run_frame(0.02)
    assert abs(tracker.head_x - tracker.trail_x) > 2.0
    service.close_command_palette()
    app.run_frame(0.016)

    # 3. Terminal focused pane glide + no ping-pong when terminal_search opens
    app._blur_field()
    service.toggle_terminal(True)
    service.terminal.focus()
    pane = service.terminal.active_pane
    assert pane is not None
    app.run_frame(0.016)
    assert tracker.context_key == f'terminal:{pane.pane_id}'
    pane.feed_bytes(b'echo hello world')
    app.run_frame(0.016)
    assert tracker.is_gliding
    app.run_frame(0.02)
    assert abs(tracker.head_x - tracker.trail_x) > 2.0

    # Open terminal search: laser caret switches cleanly to field:terminal_search
    service.terminal.open_search()
    app.apply_outcome(text_entry.ActivateField('terminal_search', ''))
    app.run_frame(0.016)
    assert tracker.context_key == 'field:terminal_search'
    _type_text(app, 'hello')
    app.run_frame(0.016)
    assert tracker.context_key == 'field:terminal_search'
    assert tracker.is_gliding
