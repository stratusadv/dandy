from pathlib import Path
import subprocess

import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.workspace import SystemStats
from dandy_ide.infrastructure.file_repository import FileDocumentRepository
from dandy_ide.infrastructure.file_tree import DiskFileTreeRepository
from dandy_ide.infrastructure.git_code_repository import GitCodeRepository
from dandy_ide.infrastructure.workspace_renderer import layout
from dandy_ide.presentation.workspace_app import WorkspaceApp
from tests.fakes import StubAgentRunner, StubBotRunner


class _StatsRepo:
    def read(self) -> SystemStats:
        return SystemStats(memory=20.0, processor_percent=10.0)


def _post_click(pos: tuple[int, int]) -> None:
    pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=pos))
    pygame.event.post(pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=pos))


def _post_key(key: int, unicode_char: str = '', mod: int = 0) -> None:
    pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=key, mod=mod, unicode=unicode_char))


def _post_text(text: str) -> None:
    pygame.event.post(pygame.event.Event(pygame.TEXTINPUT, text=text))


def test_header_filter_inputs_align_with_lists_and_filter_spec_and_plan(tmp_path: Path) -> None:
    (tmp_path / 'main.py').write_text('print("hi")\n', encoding='utf-8')
    subprocess.run(['git', 'init'], cwd=tmp_path, check=True, capture_output=True)
    subprocess.run(['git', 'config', 'user.email', 'test@example.com'], cwd=tmp_path, check=True)
    subprocess.run(['git', 'config', 'user.name', 'Test User'], cwd=tmp_path, check=True)
    subprocess.run(['git', 'add', '.'], cwd=tmp_path, check=True)
    subprocess.run(['git', 'commit', '-m', 'Initial commit'], cwd=tmp_path, check=True)
    (tmp_path / 'main.py').write_text('print("changed")\n', encoding='utf-8')

    service = IdeService(
        project_root=tmp_path,
        stats_repository=_StatsRepo(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        code_repository=GitCodeRepository(str(tmp_path)),
        agent_runner=StubAgentRunner(),
        bot_runner=StubBotRunner(),
    )
    app = WorkspaceApp(size=(1280, 720), service=service)
    try:
        # 1. Explore titlebar: flush filter + square Files / Git Changes / Git History buttons.
        service.select_panel('explore')
        service.tick(1.0)
        app.run_frame(0.016)
        rects = layout(app.screen.get_size(), service)
        eh = rects['headers']['explore']
        ew = rects['widgets']['explore']
        assert eh.contains(ew['search'])
        assert ew['search'].width == ew['tree_pane'].width
        assert ew['mode_files'].left == ew['search'].right + 1
        assert ew['mode_changes'].left == ew['mode_files'].right
        assert ew['mode_history'] is not None
        assert ew['mode_history'].left == ew['mode_changes'].right
        assert ew['mode_files'].width == ew['mode_files'].height == eh.height

        # Clicking each mode icon switches Explore mode cleanly.
        _post_click(ew['mode_changes'].center)
        app.run_frame(0.016)
        assert service.explorer.explorer.is_changes_mode is True

        _post_click(ew['mode_history'].center)
        app.run_frame(0.016)
        assert service.explorer.explorer.is_history_mode is True

        _post_click(ew['mode_files'].center)
        app.run_frame(0.016)
        assert service.explorer.explorer.mode == 'files'

        # 2. Spec titlebar filter via click & typing.
        s1 = service.create_spec('Add keyboard shortcuts', name='Keyboard Shortcuts')
        s2 = service.create_spec('Implement shader caustics', name='Water Caustics')
        for sp in (s1, s2):
            sp.complete_zero_state(['Ready'])
            service.add_criterion('Done', sp.id)
        service.select_panel('spec')
        service.tick(1.0)
        app.run_frame(0.016)
        rects = layout(app.screen.get_size(), service)
        sh = rects['headers']['spec']
        sw = rects['widgets']['spec']
        assert sh.contains(sw['search'])
        assert sw['search'].width == sw['list_pane'].width

        _post_click(sw['search'].center)
        app.run_frame(0.016)
        assert app.active_field == 'spec_search'
        _post_text('Caustics')
        app.run_frame(0.016)
        assert [s.id for s in service.planning.library.visible_specs()] == [s2.id]
        service.set_spec_search('')

        # 3. Plan titlebar filter via '/' hotkey.
        service.select_spec(s1.id)
        p1 = service.create_plan('Alpha Plan', 'Alpha state', spec_id=s1.id)
        p2 = service.create_plan('Beta Plan', 'Beta state', spec_id=s1.id)
        service.select_panel('plan')
        service.tick(1.0)
        app.run_frame(0.016)
        rects = layout(app.screen.get_size(), service)
        ph = rects['headers']['plan']
        pw = rects['widgets']['plan']
        assert ph.contains(pw['search'])
        assert pw['search'].width == pw['list_pane'].width

        _post_key(pygame.K_SLASH, '/')
        app.run_frame(0.016)
        assert app.active_field == 'plan_search'
        _post_text('Beta')
        app.run_frame(0.016)
        assert [p.id for p in s1.visible_plans()] == [p2.id]
        assert p1.id not in [p.id for p in s1.visible_plans()]
    finally:
        pygame.quit()
