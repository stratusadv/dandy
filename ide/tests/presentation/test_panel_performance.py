import time
from pathlib import Path

import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.agent import ActivityBeat, AgentResult, BotResult
from dandy_ide.domain.explorer import EXPLORE_MODE_CHANGES, FileNode
from dandy_ide.domain.workspace import SystemStats
from dandy_ide.infrastructure.image.repository import FileImageRepository
from dandy_ide.infrastructure.workspace_renderer.widgets import Painter
from dandy_ide.presentation.workspace_app import WorkspaceApp
from tests.fakes import (
    StubAgentRunner,
    StubBotRunner,
    StubCodeRepository,
    StubDocumentRepository,
    StubFileTreeRepository,
)


class _FakeStatsRepo:
    def read(self) -> SystemStats:
        return SystemStats(memory=42.0, processor_percent=28.0)


class _FakeTreeRepo(StubFileTreeRepository):
    def __init__(self, root: Path, files: list[Path]) -> None:
        self._root = root
        self._files = files

    def build_tree(self, path: str, *, expanded_paths=()) -> FileNode:
        return FileNode(
            name=self._root.name or 'project',
            path=str(self._root),
            is_dir=True,
            children=tuple(
                FileNode(name=file_path.name, path=str(file_path), is_dir=False)
                for file_path in self._files
            ),
        )


class _FakeDocRepo(StubDocumentRepository):
    def __init__(self, contents: dict[str, str]) -> None:
        self._contents = contents

    def load(self, path: str) -> str:
        return self._contents.get(path, 'x = 1\n')

    def save(self, path: str, text: str) -> None:
        self._contents[path] = text


class _CountingCodeRepo(StubCodeRepository):
    def __init__(self) -> None:
        self.status_calls = 0
        self.diff_calls = 0

    def current_branch(self) -> str | None:
        return 'main'

    def porcelain_status(self) -> str | None:
        self.status_calls += 1
        return ' M module_0.py\n M module_1.py\n'

    def diff(self, path: str | None = None, staged: bool = False) -> str:
        self.diff_calls += 1
        return f'@@ -1,1 +1,1 @@\n-old\n+new in {path}\n'

    def diff_head(self, relative_path: str) -> str:
        self.diff_calls += 1
        return f'@@ -1,1 +1,1 @@\n-old\n+new in {relative_path}\n'

    def read_head_file(self, relative_path: str) -> str | None:
        return 'old\n'


class _NullAgent(StubAgentRunner):
    pass


class _NullBot(StubBotRunner):
    def poll(self, job_id: str) -> BotResult | None:
        return BotResult(success=True, kind='zero_state', facts=('Python 3.13', 'Fast renderer'))


def _build_populated_app(tmp_path: Path) -> tuple[WorkspaceApp, _CountingCodeRepo]:
    files: list[Path] = []
    contents: dict[str, str] = {}
    sample_source = '\n'.join(
        f'def function_{index}(value: int) -> int:\n    return value + {index}'
        for index in range(120)
    )
    for index in range(14):
        file_path = tmp_path / f'module_{index}.py'
        file_path.write_text(sample_source, encoding='utf-8')
        files.append(file_path)
        contents[str(file_path)] = sample_source

    code_repo = _CountingCodeRepo()
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=_FakeStatsRepo(),
        tree_repository=_FakeTreeRepo(tmp_path, files),
        document_repository=_FakeDocRepo(contents),
        code_repository=code_repo,
        agent_runner=_NullAgent(),
        bot_runner=_NullBot(),
    )
    for file_path in files[:10]:
        ide.explorer.open_file(str(file_path))

    spec = ide.create_spec('Maintain smooth 60 FPS frame budget across every panel transition')
    spec.complete_zero_state([f'Architecture fact #{index}' for index in range(10)])
    ide.add_criterion('Panel slides stay under 16.6ms average', spec.id)
    ide.add_criterion('No synchronous git stalls between non-Explore panels', spec.id)
    for plan_index in range(4):
        plan = ide.create_plan(
            f'Plan {plan_index}', f'Planned state description for plan {plan_index} ' * 4, spec.id
        )
        for task_index in range(5):
            ide.create_task(f'Task {task_index} instructions', plan.id)
    for chat_index in range(8):
        chat = ide.create_discover_chat(f'Discover Chat {chat_index}')
        for turn_index in range(4):
            chat.add_user_message(f'Question {turn_index} about module architecture')
            chat.add_assistant_message(
                f'Look at [module_0.py](ide://file/module_0.py#L10) and [Changes](ide://changes).'
            )

    app = WorkspaceApp(size=(1440, 900), fps=0, service=ide)
    return app, code_repo


def test_panel_switching_stays_within_60fps_frame_budget_and_skips_idle_redraws(
    tmp_path: Path,
) -> None:
    app, _code_repo = _build_populated_app(tmp_path)
    try:
        for panel in ('discover', 'spec', 'explore'):
            app.service.select_panel(panel)
            for _ in range(4):
                app.run_frame(0.016)

        rasterize_calls_before = len(app.renderer.painter.icons._surface_cache)
        frame_times_ms: list[float] = []
        for panel in ('discover', 'spec', 'explore'):
            app.service.select_panel(panel)
            for _ in range(18):
                started = time.perf_counter()
                app.run_frame(0.016)
                frame_times_ms.append((time.perf_counter() - started) * 1000.0)

        ordered = sorted(frame_times_ms)
        avg_ms = sum(frame_times_ms) / len(frame_times_ms)
        p95_ms = ordered[int(len(ordered) * 0.95)]

        assert avg_ms < 16.67, (
            f'Average panel-slide frame time {avg_ms:.2f}ms exceeded 60fps budget'
        )
        assert p95_ms < 22.0, f'p95 panel-slide frame time {p95_ms:.2f}ms too slow'
        assert len(app.renderer.painter.icons._surface_cache) == rasterize_calls_before

        app.service.tick(6.0)
        app.run_frame(0.016)
        settled_frames = app.frames_rendered
        for _ in range(5):
            app.run_frame(0.016)
        assert app.frames_rendered == settled_frames
    finally:
        pygame.quit()


def test_hopping_between_non_explore_panels_does_not_run_synchronous_git_refresh(
    tmp_path: Path,
) -> None:
    app, code_repo = _build_populated_app(tmp_path)
    try:
        app.service.explorer_set_mode(EXPLORE_MODE_CHANGES)
        app.run_frame(0.016)
        status_after_changes = code_repo.status_calls

        app.service.select_panel('discover')
        app.service.select_panel('spec')
        app.service.step_panel(-1)
        assert code_repo.status_calls == status_after_changes

        app.service.select_panel('explore')
        assert code_repo.status_calls == status_after_changes + 1
    finally:
        pygame.quit()


def test_panel_slide_avoids_per_row_pathlib_relative_to_allocations(
    tmp_path: Path, monkeypatch
) -> None:
    app, _code_repo = _build_populated_app(tmp_path)
    try:
        app.run_frame(0.016)
        relative_to_calls = 0
        original_relative_to = Path.relative_to

        def _counting_relative_to(self: Path, *args, **kwargs) -> Path:
            nonlocal relative_to_calls
            relative_to_calls += 1
            return original_relative_to(self, *args, **kwargs)

        monkeypatch.setattr(Path, 'relative_to', _counting_relative_to)
        for panel in ('discover', 'spec', 'explore'):
            app.service.select_panel(panel)
            for _ in range(6):
                app.run_frame(0.016)

        assert relative_to_calls == 0
    finally:
        pygame.quit()


def test_busy_discover_chat_focus_slide_stays_smooth_and_caches_layout(tmp_path: Path) -> None:
    app, _code_repo = _build_populated_app(tmp_path)
    try:
        busy_chat = app.service.create_discover_chat('Busy Architecture Session')
        long_reply = (
            'Detailed architectural walkthrough of the workspace renderer, domain layer, '
            'and input routing across modules. Inspect [module_0.py](ide://file/module_0.py#L12) '
            'and [Changes](ide://changes).\n\n'
        ) * 6
        for turn_index in range(35):
            busy_chat.add_user_message(
                f'Turn {turn_index}: Trace panel layout and caching behavior.'
            )
            busy_chat.add_assistant_message(f'Turn {turn_index}:\n{long_reply}', mark_unread=False)
        app.service.select_discover_chat(busy_chat.id)
        app.service.select_panel('explore')
        app.run_frame(0.016)

        app.renderer.painter._chat_layout_cache.clear()
        app.service.select_panel('discover')
        frame_times_ms: list[float] = []
        for _ in range(18):
            started = time.perf_counter()
            app.run_frame(0.016)
            frame_times_ms.append((time.perf_counter() - started) * 1000.0)

        avg_ms = sum(frame_times_ms) / len(frame_times_ms)
        max_ms = max(frame_times_ms)
        assert avg_ms < 16.67, f'Busy Discover slide avg {avg_ms:.2f}ms exceeded 60fps budget'
        assert max_ms < 25.0, f'Busy Discover slide max {max_ms:.2f}ms too slow'
        assert len(app.renderer.painter._chat_layout_cache) == 1
    finally:
        pygame.quit()


def test_compact_discover_running_dot_stays_static_with_zero_idle_redraws(tmp_path: Path) -> None:
    app, _code_repo = _build_populated_app(tmp_path)
    try:
        app.service.select_panel('explore')
        app.service.tick(6.0)
        chat = app.service.discover.library.active_chats[0]
        chat.running = True
        app.service.workspace.pulse_clock = 0.01
        app.run_frame(0.0)
        initial_renders = app.frames_rendered

        for _ in range(12):
            app.run_frame(0.15)
        assert app.frames_rendered == initial_renders
    finally:
        pygame.quit()


def test_full_spec_focus_slide_stays_smooth_and_caches_wraps(tmp_path: Path) -> None:
    app, _code_repo = _build_populated_app(tmp_path)
    try:
        rich_spec = app.service.create_spec(
            '\n\n'.join(
                f'Paragraph {paragraph}: Maintain crisp layout geometry, cached text wrapping, '
                f'and additive Unicode glyph measurement across every Explore, Discover, Spec, '
                f'and Plan transition.'
                for paragraph in range(1, 5)
            ),
            name='Full Spec Performance Regression Target',
        )
        rich_spec.complete_zero_state(
            [
                f'Fact {index + 1}: Module dandy_ide/infrastructure/workspace_renderer/module_{index}.py '
                f'caches wraps at settled target panel widths.'
                for index in range(25)
            ]
        )
        for index in range(8):
            app.service.add_criterion(
                f'Criterion {index + 1}: Spec slide stays smooth without per-frame reflow or font.size stalls.',
                rich_spec.id,
            )
        app.service.select_spec(rich_spec.id)
        app.service.select_panel('explore')
        app.service.tick(1.0)
        app.run_frame(0.016)

        app.renderer.painter._wrap_cache.clear()
        app.service.select_panel('spec')
        frame_times_ms: list[float] = []
        for _ in range(18):
            started = time.perf_counter()
            app.run_frame(0.016)
            frame_times_ms.append((time.perf_counter() - started) * 1000.0)

        avg_ms = sum(frame_times_ms) / len(frame_times_ms)
        max_ms = max(frame_times_ms)
        assert avg_ms < 16.67, f'Full Spec slide avg {avg_ms:.2f}ms exceeded 60fps budget'
        assert max_ms < 25.0, f'Full Spec slide max {max_ms:.2f}ms too slow'
        assert len(app.renderer.painter._wrap_cache) <= 12
    finally:
        pygame.quit()


def test_explore_markdown_reader_focus_slide_stays_smooth_and_caches_measure(
    tmp_path: Path,
) -> None:
    sections = [
        (
            f'## Section {index}: Architecture 🚀\n\n'
            f'Paragraph for section {index} describing **Markdown reader** layout stability '
            f'with `inline_symbol_{index}()` and smooth 60fps panel transitions.\n\n'
            f'- Bullet item 1 for section {index}\n'
            f'- [x] Checklist item for section {index}\n\n'
            f'| Column | Value |\n'
            f'| --- | --- |\n'
            f'| Module | `mod_{index}` |\n\n'
            f'```python\n'
            f'def handler_{index}(x: int) -> int:\n'
            f'    return x + {index}\n'
            f'```\n'
        )
        for index in range(1, 20)
    ]
    md_path = tmp_path / 'GUIDE.md'
    md_path.write_text('# Multi-Page Guide\n\n' + '\n'.join(sections), encoding='utf-8')

    app, _code_repo = _build_populated_app(tmp_path)
    try:
        app.service.explorer_open_file(str(md_path))
        app.service.select_panel('explore')
        app.service.tick(1.0)
        app.run_frame(0.016)
        assert app.service.explorer.explorer.is_reading_markdown is True

        app.service.select_panel('spec')
        app.service.tick(1.0)
        app.run_frame(0.016)

        cached_before = len(app.renderer.painter._markdown_measure_cache)
        app.service.select_panel('explore')
        frame_times_ms: list[float] = []
        for _ in range(18):
            started = time.perf_counter()
            app.run_frame(0.016)
            frame_times_ms.append((time.perf_counter() - started) * 1000.0)

        avg_ms = sum(frame_times_ms) / len(frame_times_ms)
        max_ms = max(frame_times_ms)
        assert avg_ms < 16.67, f'Explore Markdown slide avg {avg_ms:.2f}ms exceeded 60fps budget'
        assert max_ms < 25.0, f'Explore Markdown slide max {max_ms:.2f}ms too slow'
        assert len(app.renderer.painter._markdown_measure_cache) == cached_before
    finally:
        pygame.quit()


def test_explore_image_viewer_focus_slide_stays_smooth_and_caches_surface(tmp_path: Path) -> None:
    raster_surface = pygame.Surface((2560, 1440), pygame.SRCALPHA)
    raster_surface.fill((30, 80, 140, 220))
    pygame.draw.circle(raster_surface, (240, 200, 60, 255), (1280, 720), 420)
    png_path = tmp_path / 'hero_scene.png'
    pygame.image.save(raster_surface, str(png_path))

    svg_path = tmp_path / 'diagram.svg'
    svg_circles = ''.join(
        f'<circle cx="{(index * 17) % 24}" cy="{(index * 13) % 24}" r="2" '
        f'stroke="currentColor" fill="none"/>'
        for index in range(36)
    )
    svg_path.write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">{svg_circles}</svg>',
        encoding='utf-8',
    )

    ide = IdeService(
        project_root=tmp_path,
        stats_repository=_FakeStatsRepo(),
        tree_repository=_FakeTreeRepo(tmp_path, [png_path, svg_path]),
        document_repository=_FakeDocRepo({str(svg_path): svg_path.read_text(encoding='utf-8')}),
        image_repository=FileImageRepository(),
        code_repository=_CountingCodeRepo(),
        agent_runner=_NullAgent(),
        bot_runner=_NullBot(),
    )
    app = WorkspaceApp(size=(1440, 900), fps=0, service=ide)
    try:
        for image_path in (png_path, svg_path):
            assert app.service.explorer_open_file(str(image_path)) is True
            app.service.select_panel('explore')
            app.service.tick(1.0)
            app.run_frame(0.016)
            assert app.service.explorer.explorer.is_previewing_image is True

            app.service.select_panel('spec')
            app.service.tick(1.0)
            app.run_frame(0.016)

            cached_before = len(app.renderer.painter.images._scaled_cache)
            app.service.select_panel('explore')
            frame_times_ms: list[float] = []
            for _ in range(18):
                started = time.perf_counter()
                app.run_frame(0.016)
                frame_times_ms.append((time.perf_counter() - started) * 1000.0)

            avg_ms = sum(frame_times_ms) / len(frame_times_ms)
            max_ms = max(frame_times_ms)
            assert avg_ms < 16.67, (
                f'Explore image ({image_path.name}) slide avg {avg_ms:.2f}ms exceeded 60fps budget'
            )
            assert max_ms < 25.0, (
                f'Explore image ({image_path.name}) slide max {max_ms:.2f}ms too slow'
            )
            assert len(app.renderer.painter.images._scaled_cache) == cached_before
    finally:
        pygame.quit()


def test_large_workspace_with_archived_history_and_many_files_stays_responsive(
    tmp_path: Path,
) -> None:
    from dandy_ide.application.discover.workspace_bridge import (
        MAX_ARCHIVED_SPEC_SNAPSHOT_COUNT,
        build_discover_ide_snapshot,
    )
    from dandy_ide.domain.discover import DiscoverChat
    from dandy_ide.domain.explorer.tree import MAX_FILTERED_INDEX_MATCHES
    from dandy_ide.domain.planning import Plan, Specification, Task, WorkStatus
    from dandy_ide.infrastructure.sqlite_state import SqliteStateRepository

    db_path = tmp_path / '.dandy' / 'ide' / 'workspace.db'
    state_repo = SqliteStateRepository(db_path)
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=_FakeStatsRepo(),
        tree_repository=_FakeTreeRepo(tmp_path, []),
        document_repository=_FakeDocRepo({}),
        code_repository=_CountingCodeRepo(),
        state_repository=state_repo,
        agent_runner=_NullAgent(),
        bot_runner=_NullBot(),
    )
    try:
        ide._save_debounce_seconds = 999.0
        specs: list[Specification] = []
        for index in range(105):
            spec = Specification.create(f'End state {index}', name=f'Spec {index}')
            plan = Plan.create(f'Plan {index}', f'Planned {index}')
            task = Task.create(f'Task {index}')
            task.output = 'Completed output\n' * 6
            plan.tasks.append(task)
            spec.plans.append(plan)
            if index >= 5:
                spec.status = WorkStatus.COMPLETE
                spec.archived = True
            specs.append(spec)
        ide.planning.library.specifications = specs
        ide.planning.library.selected_spec_id = specs[0].id

        chats: list[DiscoverChat] = []
        for index in range(105):
            chat = DiscoverChat.create(f'Chat {index}', now=1_700_000_000.0 + index)
            chat.add_user_message(f'Question {index}')
            chat.add_assistant_message(f'Answer {index}', mark_unread=False)
            if index >= 5:
                chat.archived = True
            chats.append(chat)
        ide.discover.library.chats = chats
        ide.discover.library.selected_chat_id = chats[0].id

        indexed_files = [
            f'pkg_{index // 250}/mod_{(index // 25) % 10}/module_{index:04d}.py'
            for index in range(5000)
        ]
        ide.explorer.explorer.set_indexed_files(indexed_files)

        # Initial and incremental single-project SQLite saves preserve all archived items quickly.
        ide._flush_state()
        ide.planning.library.selected_spec_id = specs[1].id
        t_save = time.perf_counter()
        ide._flush_state()
        save_ms = (time.perf_counter() - t_save) * 1000.0
        assert save_ms < 80.0, f'Incremental SQLite save too slow: {save_ms:.1f}ms'
        reloaded = state_repo.load_project(ide.project.root)
        assert len(reloaded['specifications']) == 105
        assert len(reloaded['discover']['chats']) == 105

        # Broad file search over 5k files stays bounded and fast.
        t_search = time.perf_counter()
        ide.explorer.explorer.set_search('mod')
        matched_rows = ide.explorer.explorer.visible_rows()
        search_ms = (time.perf_counter() - t_search) * 1000.0
        assert search_ms < 40.0, f'Explore index search too slow: {search_ms:.1f}ms'
        matched_files = [node for node, _depth in matched_rows if not node.is_dir]
        assert len(matched_files) == MAX_FILTERED_INDEX_MATCHES

        # Discover IDE snapshot bounds archived specs while keeping all active specs.
        t_snap = time.perf_counter()
        _summary, snap = build_discover_ide_snapshot(ide)
        snap_ms = (time.perf_counter() - t_snap) * 1000.0
        assert snap_ms < 40.0, f'Discover snapshot too slow: {snap_ms:.1f}ms'
        assert len(snap['specs']) == 5 + MAX_ARCHIVED_SPEC_SNAPSHOT_COUNT

        # Command Palette keeps archived specs/chats searchable without archived child plan/task bloat.
        t_pal = time.perf_counter()
        ide.open_command_palette()
        pal_open_ms = (time.perf_counter() - t_pal) * 1000.0
        assert pal_open_ms < 80.0, f'Palette open too slow: {pal_open_ms:.1f}ms'
        palette_ids = {item.id for item in ide.palette.palette.items}
        assert f'spec:{specs[50].id}' in palette_ids
        assert f'plan:{specs[50].plans[0].id}' not in palette_ids
        assert f'task:{specs[50].plans[0].tasks[0].id}' not in palette_ids
        assert f'plan:{specs[0].plans[0].id}' in palette_ids

        t_query = time.perf_counter()
        ide.palette_set_query('module_042')
        pal_results = ide.palette.filtered()
        pal_query_ms = (time.perf_counter() - t_query) * 1000.0
        assert pal_query_ms < 80.0, f'Palette filter too slow: {pal_query_ms:.1f}ms'
        assert any(item.title == 'module_0420.py' for item in pal_results)
    finally:
        ide.close()
