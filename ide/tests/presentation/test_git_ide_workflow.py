from pathlib import Path
import subprocess

import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.ports import GitActionResult
from dandy_ide.domain.workspace import SystemStats
from dandy_ide.infrastructure.file.repository import FileDocumentRepository
from dandy_ide.infrastructure.file.tree import DiskFileTreeRepository
from dandy_ide.infrastructure.git.code_repository import GitCodeRepository
from dandy_ide.infrastructure.noop_runners import NoopAgentRunner, NoopBotRunner
from dandy_ide.infrastructure.workspace_renderer.layout.layout import layout
from dandy_ide.presentation.workspace_app import WorkspaceApp


class _LocalStatsRepo:
    def read(self) -> SystemStats:
        return SystemStats(processor_percent=12.0, memory=0.3)


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True)


def _init_sample_repo(tmp_path: Path) -> None:
    _git(tmp_path, 'init', '-q', '-b', 'main')
    _git(tmp_path, 'config', 'user.email', 'test@example.com')
    _git(tmp_path, 'config', 'user.name', 'Test User')
    lines = [f'line_{i} = {i}\n' for i in range(1, 22)]
    (tmp_path / 'app.py').write_text(''.join(lines), encoding='utf-8')
    (tmp_path / 'notes.md').write_text('# Notes\n', encoding='utf-8')
    _git(tmp_path, 'add', '.')
    _git(tmp_path, 'commit', '-q', '-m', 'Initial commit')


def _make_app(tmp_path: Path, *, action_worker=None) -> tuple[IdeService, WorkspaceApp]:
    service = IdeService(
        project_root=tmp_path,
        stats_repository=_LocalStatsRepo(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=NoopAgentRunner(),
        bot_runner=NoopBotRunner(),
        code_repository=GitCodeRepository(tmp_path),
        action_worker=action_worker,
    )
    app = WorkspaceApp(fps=0, service=service)
    return service, app


def _post_click(pos: tuple[int, int]) -> None:
    pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=pos))
    pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=pos))


def _post_key(key: int, unicode: str = '', mod: int = 0) -> None:
    pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=key, unicode=unicode, mod=mod))


def test_unstage_all_section_button_and_per_file_hover_actions(tmp_path: Path) -> None:
    _init_sample_repo(tmp_path)
    (tmp_path / 'app.py').write_text('line_1 = 99\n', encoding='utf-8')
    (tmp_path / 'notes.md').write_text('# Updated\n', encoding='utf-8')
    _git(tmp_path, 'add', 'app.py')

    service, app = _make_app(tmp_path)
    try:
        service.explorer_set_mode('changes')
        app.run_frame(0.016)
        assert service.explorer.explorer.git_changes.staged_count == 1

        rects = layout(app.screen.get_size(), service)
        explore_w = rects['widgets']['explore']
        unstage_rect = next(
            rect for kind, rect in explore_w['section_actions'] if kind == 'unstage_all'
        )
        _post_click(unstage_rect.center)
        app.run_frame(0.016)
        assert service.explorer.explorer.git_changes.staged_count == 0

        rects = layout(app.screen.get_size(), service)
        explore_w = rects['widgets']['explore']
        stage_btn, discard_btn, _open_btn = explore_w['change_row_actions']['unstaged:app.py']
        _post_click(stage_btn.center)
        app.run_frame(0.016)
        assert service.explorer.explorer.git_changes.staged_count == 1
        assert discard_btn is not None
    finally:
        pygame.quit()


def test_inline_hunk_buttons_stage_second_hunk_and_split_diff_toggle(tmp_path: Path) -> None:
    _init_sample_repo(tmp_path)
    lines = [f'line_{i} = {i}\n' for i in range(1, 22)]
    lines[1] = 'line_2 = 200\n'
    lines[18] = 'line_19 = 1900\n'
    (tmp_path / 'app.py').write_text(''.join(lines), encoding='utf-8')

    service, app = _make_app(tmp_path)
    try:
        service.explorer_set_mode('changes')
        app.run_frame(0.016)
        inline_buttons = app._last_layout['widgets']['explore']['inline_hunk_buttons']
        assert len(inline_buttons) == 2

        _hunk_idx, stage_hunk_2_rect, _discard_rect = inline_buttons[1]
        _post_click(stage_hunk_2_rect.center)
        app.run_frame(0.016)
        assert '+line_19 = 1900' in service.code.diff('app.py', staged=True)
        assert '+line_2 = 200' not in service.code.diff('app.py', staged=True)

        split_rect = app._last_layout['widgets']['explore']['diff_split_toggle']
        assert split_rect is not None
        _post_click(split_rect.center)
        app.run_frame(0.016)
        assert service.explorer.explorer.git_changes.diff_side_by_side is True
    finally:
        pygame.quit()


def test_multiline_commit_amend_and_undo_restores_message(tmp_path: Path) -> None:
    _init_sample_repo(tmp_path)
    (tmp_path / 'app.py').write_text('changed = True\n', encoding='utf-8')

    service, app = _make_app(tmp_path)
    try:
        service.explorer_set_mode('changes')
        app.run_frame(0.016)
        _post_key(pygame.K_SPACE, ' ')
        app.run_frame(0.016)

        _post_key(pygame.K_c, 'c')
        app.run_frame(0.016)
        for ch in 'Subject line':
            _post_key(ord(ch.lower()), ch)
        _post_key(pygame.K_RETURN, '\r', mod=pygame.KMOD_SHIFT)
        _post_key(pygame.K_RETURN, '\r', mod=pygame.KMOD_SHIFT)
        for ch in 'Body line':
            _post_key(ord(ch.lower()), ch)
        _post_key(pygame.K_RETURN, '\r', mod=pygame.KMOD_CTRL)
        app.run_frame(0.016)
        assert service.explorer.explorer.git_changes.items == ()
        assert 'Body line' in service.code.last_commit_message()

        undo_btn = app._last_layout['widgets']['explore']['commit_undo_btn']
        assert undo_btn is not None
        _post_click(undo_btn.center)
        app.run_frame(0.016)
        assert service.explorer.explorer.git_changes.pending_undo_commit is True

        confirm_btn = app._last_layout['widgets']['explore']['discard_confirm']
        assert confirm_btn is not None
        _post_click(confirm_btn.center)
        app.run_frame(0.016)
        assert 'Subject line' in service.explorer.explorer.git_changes.commit_message
        assert service.explorer.explorer.git_changes.staged_count == 1
    finally:
        pygame.quit()


def test_async_dirty_checkout_reopens_branch_dropdown_for_stash_confirm(tmp_path: Path) -> None:
    _init_sample_repo(tmp_path)
    _git(tmp_path, 'checkout', '-q', '-b', 'other')
    (tmp_path / 'app.py').write_text('other_branch = 1\n', encoding='utf-8')
    _git(tmp_path, 'add', 'app.py')
    _git(tmp_path, 'commit', '-q', '-m', 'other change')
    _git(tmp_path, 'checkout', '-q', 'main')
    (tmp_path / 'app.py').write_text('dirty_local = 1\n', encoding='utf-8')

    class _ManualActionWorker:
        def __init__(self) -> None:
            self._queued: list[GitActionResult] = []
            self._busy = False
            self._label = ''

        @property
        def busy(self) -> bool:
            return self._busy

        @property
        def active_label(self) -> str:
            return self._label

        def submit(self, action, label, work) -> bool:
            self._busy = True
            self._label = label
            self._queued.append(work())
            return True

        def collect(self) -> list[GitActionResult]:
            out = list(self._queued)
            self._queued.clear()
            self._busy = False
            self._label = ''
            return out

        def close(self, join_timeout: float = 2.0) -> None:
            return None

    worker = _ManualActionWorker()
    service, app = _make_app(tmp_path, action_worker=worker)
    try:
        service.toggle_branch_dropdown()
        assert service.workspace.branch_dropdown_open is True
        service.git_checkout_branch('other')
        assert service.workspace.branch_dropdown_open is True
        app.run_frame(0.016)
        assert service.explorer.explorer.git_changes.pending_stash_switch_branch == 'other'
        assert service.workspace.branch_dropdown_open is True
    finally:
        pygame.quit()


def test_history_file_chips_gutter_peek_and_git_init_cta(tmp_path: Path) -> None:
    non_git_dir = tmp_path / 'fresh'
    non_git_dir.mkdir()
    (non_git_dir / 'hello.py').write_text('print("hi")\n', encoding='utf-8')

    service, app = _make_app(non_git_dir)
    try:
        service.explorer_set_mode('changes')
        app.run_frame(0.016)
        assert service.explorer.explorer.git_changes.is_git_repo is False
        init_btn = app._last_layout['widgets']['explore']['git_init_btn']
        assert init_btn is not None
        _post_click(init_btn.center)
        app.run_frame(0.016)
        assert service.explorer.explorer.git_changes.is_git_repo is True
    finally:
        pygame.quit()

    repo_dir = tmp_path / 'repo'
    repo_dir.mkdir()
    _init_sample_repo(repo_dir)
    (repo_dir / 'app.py').write_text(
        'line_1 = 999\n' + ''.join(f'line_{i} = {i}\n' for i in range(2, 22)), encoding='utf-8'
    )
    service2, app2 = _make_app(repo_dir)
    try:
        service2.explorer_open_file(str(repo_dir / 'app.py'))
        app2.run_frame(0.016)
        assert service2.explorer_peek_gutter_hunk(1) is True
        app2.run_frame(0.016)
        assert app2._last_layout['widgets']['explore']['gutter_peek_bar'] is not None

        service2.explorer_toggle_history()
        app2.run_frame(0.016)
        chips = app2._last_layout['widgets']['explore']['commit_file_chips']
        assert len(chips) >= 2
    finally:
        pygame.quit()


def test_side_by_side_hunk_jump_commit_buffer_sync_and_gutter_revert(tmp_path: Path) -> None:
    _init_sample_repo(tmp_path)
    lines = [f'line_{i} = {i}\n' for i in range(1, 22)]
    lines[1] = 'line_2 = 200\n'
    lines[18] = 'line_19 = 1900\n'
    (tmp_path / 'app.py').write_text(''.join(lines), encoding='utf-8')

    service, app = _make_app(tmp_path)
    try:
        service.explorer_set_mode('changes')
        app.run_frame(0.016)
        service.explorer_toggle_diff_side_by_side()
        changes = service.explorer.explorer.git_changes
        assert changes.current_hunk_position() == (1, 2)
        target_row = service.explorer_jump_hunk(1)
        assert target_row is not None and target_row > 0
        assert changes.current_hunk_position() == (2, 2)

        _post_key(pygame.K_c, 'c')
        app.run_frame(0.016)
        assert app.active_field == 'git_commit_message'
        assert app.buffer == ''
        service.git_toggle_amend()
        app.run_frame(0.016)
        assert app.buffer == 'Initial commit'

        service.explorer_set_mode('files')
        service.explorer_open_file(str(tmp_path / 'app.py'))
        app.run_frame(0.016)
        assert service.explorer_peek_gutter_hunk(2) is True
        assert service.explorer_revert_peeked_gutter_hunk() is True
        reverted_text = (tmp_path / 'app.py').read_text(encoding='utf-8')
        assert 'line_2 = 2\n' in reverted_text
        assert 'line_19 = 1900\n' in reverted_text
    finally:
        pygame.quit()


def test_branch_dropdown_refresh_button_and_external_commit_auto_refresh(tmp_path: Path) -> None:
    from dandy_ide.application.ide_service import GIT_BACKGROUND_REFRESH_SECONDS

    remote_dir = tmp_path / 'remote.git'
    remote_dir.mkdir()
    _git(remote_dir, 'init', '--bare', '-q')

    repo_dir = tmp_path / 'repo'
    repo_dir.mkdir()
    _init_sample_repo(repo_dir)
    _git(repo_dir, 'remote', 'add', 'origin', str(remote_dir))
    _git(repo_dir, 'push', '-q', '-u', 'origin', 'main')

    service, app = _make_app(repo_dir)
    try:
        service.select_panel('discover')
        app.run_frame(0.016)
        assert service.explorer.explorer.git_changes.ahead_behind.ahead == 0

        (repo_dir / 'external.txt').write_text('external commit 1\n', encoding='utf-8')
        _git(repo_dir, 'add', 'external.txt')
        _git(repo_dir, 'commit', '-q', '-m', 'External commit 1')

        service.toggle_branch_dropdown()
        app.run_frame(0.016)
        assert service.workspace.branch_dropdown_open is True
        assert service.explorer.explorer.git_changes.ahead_behind.ahead == 1

        _git(repo_dir, 'push', '-q', 'origin', 'main')
        assert service.explorer.explorer.git_changes.ahead_behind.ahead == 1

        branch_dropdown = app._last_layout['branch_dropdown']
        assert branch_dropdown is not None
        _post_click(branch_dropdown['refresh'].center)
        app.run_frame(0.016)
        assert service.explorer.explorer.git_changes.ahead_behind.ahead == 0
        assert 'clean' in service.notice.lower() or 'refreshed' in service.notice.lower()

        service.close_branch_dropdown()
        (repo_dir / 'external.txt').write_text('external commit 2\n', encoding='utf-8')
        _git(repo_dir, 'add', 'external.txt')
        _git(repo_dir, 'commit', '-q', '-m', 'External commit 2')

        service.tick(GIT_BACKGROUND_REFRESH_SECONDS)
        assert service.explorer.explorer.git_changes.ahead_behind.ahead == 1
    finally:
        pygame.quit()


def test_diff_side_by_side_preference_persists_across_ide_restarts(tmp_path: Path) -> None:
    from dandy_ide.infrastructure.sqlite_state import SqliteStateRepository

    repo_dir = tmp_path / 'repo'
    repo_dir.mkdir()
    _init_sample_repo(repo_dir)
    (repo_dir / 'app.py').write_text('line_1 = 999\n', encoding='utf-8')
    state_repo = SqliteStateRepository(tmp_path / 'workspace.db')

    def _open_service() -> IdeService:
        return IdeService(
            project_root=repo_dir,
            stats_repository=_LocalStatsRepo(),
            tree_repository=DiskFileTreeRepository(),
            document_repository=FileDocumentRepository(),
            code_repository=GitCodeRepository(repo_dir),
            agent_runner=NoopAgentRunner(),
            bot_runner=NoopBotRunner(),
            state_repository=state_repo,
        )

    first = _open_service()
    first.explorer_set_mode('changes')
    assert first.explorer.explorer.git_changes.diff_side_by_side is False
    assert first.explorer_toggle_diff_side_by_side() is True
    first.close()

    reopened = _open_service()
    assert reopened.explorer.explorer.mode == 'changes'
    assert reopened.explorer.explorer.git_changes.diff_side_by_side is True
    assert reopened.explorer_toggle_diff_side_by_side() is False
    reopened.close()

    reopened_again = _open_service()
    assert reopened_again.explorer.explorer.mode == 'changes'
    assert reopened_again.explorer.explorer.git_changes.diff_side_by_side is False
    reopened_again.close()
