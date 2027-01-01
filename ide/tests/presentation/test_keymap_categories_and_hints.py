from pathlib import Path
import subprocess

import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.keymap import parse_chord
from dandy_ide.domain.workspace import SystemStats
from dandy_ide.infrastructure.file.repository import FileDocumentRepository
from dandy_ide.infrastructure.file.tree import DiskFileTreeRepository
from dandy_ide.infrastructure.git.code_repository import GitCodeRepository
from dandy_ide.infrastructure.noop_runners import NoopAgentRunner, NoopBotRunner
from dandy_ide.infrastructure.workspace_renderer.panel_hints import panel_footer_hint
from dandy_ide.presentation.workspace_app import WorkspaceApp


class _LocalStatsRepo:
    def read(self) -> SystemStats:
        return SystemStats(processor_percent=10.0, memory=0.25)


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True)


def _make_git_project(tmp_path: Path) -> Path:
    repo = tmp_path / 'repo'
    repo.mkdir()
    _git(repo, 'init', '-q', '-b', 'main')
    _git(repo, 'config', 'user.email', 'test@example.com')
    _git(repo, 'config', 'user.name', 'Test User')
    (repo / 'app.py').write_text('value = 1\n', encoding='utf-8')
    (repo / 'notes.md').write_text('# Title\n\nhello\n', encoding='utf-8')
    _git(repo, 'add', '.')
    _git(repo, 'commit', '-q', '-m', 'Initial commit')
    (repo / 'app.py').write_text('value = 2\n', encoding='utf-8')
    return repo


def _make_app(root: Path) -> tuple[IdeService, WorkspaceApp]:
    service = IdeService(
        project_root=root,
        stats_repository=_LocalStatsRepo(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=NoopAgentRunner(),
        bot_runner=NoopBotRunner(),
        code_repository=GitCodeRepository(root),
    )
    app = WorkspaceApp(fps=0, service=service)
    return service, app


def _post_key(key: int, unicode: str = '', mod: int = 0) -> None:
    pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=key, unicode=unicode, mod=mod))


def test_panel_hints_show_top_keymap_and_follow_rebinds(tmp_path: Path) -> None:
    repo = _make_git_project(tmp_path)
    service, app = _make_app(repo)
    try:
        explore_hint = panel_footer_hint('explore', service)
        assert '1/2/3 panels' in explore_hint
        assert 'n new' in explore_hint
        assert 'F2 rename' in explore_hint

        service.keymap.keymap.rebind('panel_explore', parse_chord('e'))
        service.keymap.keymap.rebind('panel_discover', parse_chord('d'))
        service.keymap.keymap.rebind('panel_spec', parse_chord('s'))
        service.keymap.keymap.add_binding('panel_explore', parse_chord('1'))
        service.keymap.keymap.rebind('explore_new_file', parse_chord('alt+n'))

        updated_hint = panel_footer_hint('explore', service)
        assert 'e/d/s panels' in updated_hint
        assert 'Alt+N new' in updated_hint

        service.explorer_set_mode('changes')
        changes_hint = panel_footer_hint('explore', service)
        assert 'Space stage' in changes_hint
        assert 'Shift+S/U all' in changes_hint
        assert 's split' in changes_hint
    finally:
        pygame.quit()


def test_git_split_diff_and_markdown_shortcuts_are_not_shadowed(tmp_path: Path) -> None:
    repo = _make_git_project(tmp_path)
    service, app = _make_app(repo)
    try:
        # In Explore Changes mode, 's' toggles side-by-side diff instead of switching to Spec.
        service.explorer_set_mode('changes')
        app.run_frame(0.016)
        assert service.explorer.explorer.git_changes.diff_side_by_side is False
        _post_key(pygame.K_s, 's')
        app.run_frame(0.016)
        assert service.workspace.active_panel == 'explore'
        assert service.explorer.explorer.git_changes.diff_side_by_side is True

        # Primary key '3' still switches to Spec panel even from Changes mode.
        _post_key(pygame.K_3, '3')
        app.run_frame(0.016)
        assert service.workspace.active_panel == 'spec'

        # In Markdown Quick Edit, Ctrl+` wraps inline code and Ctrl+K inserts a link
        # without toggling Terminal or Keybindings.
        service.select_panel('explore')
        service.explorer_set_mode('files')
        service.explorer_open_file(str(repo / 'notes.md'))
        service.explorer_begin_edit()
        service.explorer.explorer.edit_move_cursor(edge='doc_end')
        app.run_frame(0.016)

        _post_key(pygame.K_BACKQUOTE, '`', mod=pygame.KMOD_CTRL)
        app.run_frame(0.016)
        assert service.terminal.is_open is False
        assert '``' in '\n'.join(service.explorer.explorer.lines)

        _post_key(pygame.K_k, 'k', mod=pygame.KMOD_CTRL)
        app.run_frame(0.016)
        assert service.keymap_open is False
        assert '](url)' in '\n'.join(service.explorer.explorer.lines)
    finally:
        pygame.quit()


def test_settings_keybindings_categories_and_add_key_button(tmp_path: Path) -> None:
    repo = _make_git_project(tmp_path)
    service, app = _make_app(repo)
    try:
        service.open_keymap_panel()
        app.run_frame(0.016)
        settings_w = app._last_layout['settings']
        assert settings_w is not None
        assert settings_w['active_category'] == 'keybindings'
        assert settings_w['reset_keymap_button'] is not None
        row_keys = [key for key, _rect in settings_w['rows']]
        assert 'keybindings.navigation' in row_keys
        assert 'keybindings.git' in row_keys

        # Click Navigation subcategory -> enters keybindings.navigation with add-key buttons.
        nav_rect = dict(settings_w['rows'])['keybindings.navigation']
        pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=nav_rect.center))
        pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=nav_rect.center))
        app.run_frame(0.016)

        settings_w = app._last_layout['settings']
        assert settings_w is not None
        assert settings_w['active_category'] == 'keybindings.navigation'
        assert settings_w['back_button'] is not None
        assert settings_w['reset_keymap_button'] is not None
        add_btn = settings_w['add_chord_buttons'].get('keybindings.navigation.panel_explore')
        assert add_btn is not None

        # Clicking '+' starts add-binding capture mode and appends the new key.
        pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=add_btn.center))
        pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=add_btn.center))
        app.run_frame(0.016)
        assert service.keymap.capturing == 'panel_explore'
        assert service.keymap.capturing_mode == 'add'

        _post_key(pygame.K_F1)
        app.run_frame(0.016)
        assert service.keymap.capturing is None
        assert service.keymap.chords_for('panel_explore')[-1].key == 'f1'
        assert service.chord_hint('panel_explore') == '1'

        # Lone modifier keydowns during capture do not abort capture before the real chord lands.
        service.begin_rebind('command_palette')
        app.run_frame(0.016)
        _post_key(pygame.K_LCTRL, mod=pygame.KMOD_CTRL)
        _post_key(pygame.K_LSHIFT, mod=pygame.KMOD_CTRL | pygame.KMOD_SHIFT)
        app.run_frame(0.016)
        assert service.keymap.capturing == 'command_palette'

        _post_key(pygame.K_k, 'K', mod=pygame.KMOD_CTRL | pygame.KMOD_SHIFT)
        app.run_frame(0.016)
        assert service.keymap.capturing is None
        assert service.keymap.chord_display('command_palette') == 'ctrl+shift+k'
        assert service.chord_hint('command_palette') == 'Ctrl+Shift+K'
    finally:
        pygame.quit()
