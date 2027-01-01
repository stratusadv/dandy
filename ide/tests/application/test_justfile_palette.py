from pathlib import Path

from dandy_ide.application.discover.workspace_bridge import (
    apply_discover_workspace_actions,
    build_discover_ide_snapshot,
)
from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.agent import AgentResult, BotResult, DiscoverWorkspaceAction
from dandy_ide.domain.explorer import FileNode
from dandy_ide.domain.palette import (
    PaletteCategory,
    discover_just_recipes,
    find_project_justfile,
    parse_justfile,
)
from dandy_ide.domain.workspace import SystemStats
from dandy_ide.infrastructure.intelligence.tools.ide.tools import (
    build_ide_action_tools,
    build_ide_inspection_tools,
)
from dandy_ide.infrastructure.terminal import NoopPtySpawner


class _FakeStats:
    def read(self) -> SystemStats:
        return SystemStats()


class _FakeTree:
    def build_tree(self, path: str, *, expanded_paths=()) -> FileNode:
        return FileNode(name=Path(path).name or 'repo', path=path, is_dir=True, children=())

    def load_directory(self, directory: str, *, depth_limit: int = 2) -> tuple[FileNode, ...]:
        return ()

    def list_files(self, path: str) -> tuple[str, ...]:
        return ()


class _FakeDocs:
    def read(self, path: str) -> str:
        return ''

    def write(self, path: str, content: str) -> None:
        return None


class _FakeAgent:
    has_pending_workers = False

    def start(self, *args, **kwargs) -> str:
        return 'run-1'

    def poll(self, run_id: str) -> AgentResult | None:
        return None

    def drain_activity(self):
        return []

    def stop(self) -> None:
        return None

    def steer(self, note: str) -> None:
        return None

    def reset_session(self, session_key=None) -> None:
        return None

    def close(self, wait_timeout: float = 2.0) -> None:
        return None


class _FakeBot:
    has_pending_workers = False

    def poll(self, job_id: str) -> BotResult | None:
        return None

    def drain_activity(self, channel: str = 'discover'):
        return []

    def close(self, wait_timeout: float = 2.0) -> None:
        return None


def _make_ide(project_root: Path) -> tuple[IdeService, NoopPtySpawner]:
    spawner = NoopPtySpawner()
    service = IdeService(
        project_root=project_root,
        stats_repository=_FakeStats(),
        tree_repository=_FakeTree(),
        document_repository=_FakeDocs(),
        agent_runner=_FakeAgent(),
        bot_runner=_FakeBot(),
        pty_spawner=spawner,
    )
    service.settings.animations = False
    return service, spawner


def test_parse_justfile_extracts_recipes_docs_params_groups_and_aliases() -> None:
    content = """\
set shell := ["sh", "-c"]
version := "1.0.0"
multiline := '''
not-a-recipe:
    echo ignored
'''

# Run unit tests
[group('test')]
test-core *args:
    pytest {{args}}

@lint:
    ruff check .

[doc('Deploy to environment')]
deploy env='staging':
    ./deploy.sh {{env}}

# Tag and publish release
release tag +notes:
    ./release.sh {{tag}} {{notes}}

[private]
secret-task:
    echo hidden

_internal_helper:
    echo also hidden

test-all: test-core lint

alias t := test-core
alias _h := _internal_helper
"""
    recipes = parse_justfile(content)
    by_name = {recipe.name: recipe for recipe in recipes}

    assert [recipe.name for recipe in recipes] == [
        'test-core',
        'lint',
        'deploy',
        'release',
        'test-all',
        't',
    ]
    assert 'not-a-recipe' not in by_name
    assert 'secret-task' not in by_name
    assert '_internal_helper' not in by_name
    assert '_h' not in by_name

    assert by_name['test-core'].doc == 'Run unit tests'
    assert by_name['test-core'].group == 'test'
    assert by_name['test-core'].parameters == ('*args',)
    assert by_name['test-core'].has_required_parameters is False

    assert by_name['lint'].parameters == ()
    assert by_name['lint'].has_required_parameters is False

    assert by_name['deploy'].doc == 'Deploy to environment'
    assert by_name['deploy'].has_required_parameters is False

    assert by_name['release'].doc == 'Tag and publish release'
    assert by_name['release'].parameters == ('tag', '+notes')
    assert by_name['release'].has_required_parameters is True

    assert by_name['test-all'].parameters == ()
    assert by_name['test-all'].has_required_parameters is False

    assert by_name['t'].alias_target == 'test-core'
    assert by_name['t'].doc == 'Alias for test-core'
    assert by_name['t'].has_required_parameters is False


def test_discover_just_recipes_handles_missing_and_alternate_filenames(tmp_path: Path) -> None:
    assert find_project_justfile(tmp_path) is None
    assert discover_just_recipes(tmp_path) == ()

    alt_file = tmp_path / 'Justfile'
    alt_file.write_text('build:\n    echo build\n', encoding='utf-8')
    assert find_project_justfile(tmp_path) == alt_file
    assert [recipe.name for recipe in discover_just_recipes(tmp_path)] == ['build']


def test_repo_root_justfile_parses_expected_recipes() -> None:
    repo_root = Path(__file__).resolve().parents[3]
    recipes = discover_just_recipes(repo_root)
    names = {recipe.name for recipe in recipes}
    for expected in ('setup', 'lint', 'smoke', 'test-core', 'test-ide', 'test-all', 'visual'):
        assert expected in names


def test_command_palette_exposes_justfile_recipes_and_runs_each_in_new_terminal(
    tmp_path: Path,
) -> None:
    service, spawner = _make_ide(tmp_path)

    # Without a justfile, no Just commands appear.
    service.open_command_palette(category=PaletteCategory.COMMAND)
    assert not any(item.id.startswith('command:just:') for item in service.palette.filtered())
    service.close_command_palette()

    # Create a project-root justfile and re-open the palette.
    (tmp_path / 'justfile').write_text(
        '# Run full lint suite\n'
        'lint:\n'
        '    ruff check .\n\n'
        'test *args:\n'
        '    pytest {{args}}\n\n'
        'release version:\n'
        '    echo {{version}}\n',
        encoding='utf-8',
    )

    # Open an existing terminal tab first to prove just recipes open a NEW tab.
    service.terminal.open(animated=False, focus=True, ensure_tab=True)
    assert len(service.terminal.tabs) == 1

    service.open_command_palette(category=PaletteCategory.COMMAND)
    service.palette_set_query('just lint')
    filtered = service.palette.filtered()
    assert filtered
    assert filtered[0].title == 'Just: lint'
    assert filtered[0].subtitle == 'Just · Run full lint suite'

    result = service.execute_palette_item(filtered[0])
    assert result == 'Running just lint in new terminal'
    assert service.terminal.is_open is True
    assert service.terminal.is_focused is True
    assert len(service.terminal.tabs) == 2
    assert service.terminal.active_tab is not None
    assert service.terminal.active_tab.title == 'just lint'
    assert spawner.spawned[-1].written == [b'just lint\r']
    assert spawner.spawn_requests[-1]['cwd'] == str(tmp_path.resolve())

    # Recipes with required parameters open a new terminal with the command pre-filled.
    service.open_command_palette(category=PaletteCategory.COMMAND)
    service.palette_set_query('just release')
    release_items = service.palette.filtered()
    assert release_items
    assert release_items[0].title == 'Just: release'

    prep_result = service.execute_palette_item(release_items[0])
    assert prep_result == 'Prepared just release in new terminal — enter arguments'
    assert len(service.terminal.tabs) == 3
    assert service.terminal.active_tab is not None
    assert service.terminal.active_tab.title == 'just release'
    assert spawner.spawned[-1].written == [b'just release ']

    # Unsafe / invalid recipe names are rejected without spawning a terminal.
    tabs_before = len(service.terminal.tabs)
    assert service.execute_command('just_recipe:lint; rm -rf /') is None
    assert len(service.terminal.tabs) == tabs_before


def test_discover_chat_tools_inspect_and_run_justfile_recipes_in_new_terminal(
    tmp_path: Path,
) -> None:
    service, spawner = _make_ide(tmp_path)

    # Without a justfile, run_just_command reports a clear error.
    _summary, empty_snapshot = build_discover_ide_snapshot(service)
    empty_sink: list[DiscoverWorkspaceAction] = []
    empty_tools = {
        tool_cls.name: tool_cls()
        for tool_cls in build_ide_action_tools(empty_sink, empty_snapshot, project_root=tmp_path)
    }
    assert 'no project-root justfile' in empty_tools['run_just_command'].handle('lint')
    assert empty_sink == []

    # Add a justfile and rebuild snapshot + tools.
    (tmp_path / 'justfile').write_text(
        '# Run visual suite\n'
        'visual *args:\n'
        '    echo visual {{args}}\n\n'
        'release tag:\n'
        '    echo release {{tag}}\n',
        encoding='utf-8',
    )
    _summary, snapshot = build_discover_ide_snapshot(service)
    inspection_tools = {
        tool_cls.name: tool_cls() for tool_cls in build_ide_inspection_tools(snapshot)
    }
    status_text = inspection_tools['get_ide_status'].handle()
    assert 'Justfile recipes (2): visual, release' in status_text

    action_sink: list[DiscoverWorkspaceAction] = []
    action_tools = {
        tool_cls.name: tool_cls()
        for tool_cls in build_ide_action_tools(action_sink, snapshot, project_root=tmp_path)
    }
    run_just = action_tools['run_just_command']

    # Unknown recipe lists available recipes and queues nothing.
    unknown_msg = run_just.handle('nonexistent')
    assert 'not defined' in unknown_msg
    assert 'visual, release' in unknown_msg
    assert action_sink == []

    # Valid recipe with arguments (and leading 'just ' prefix tolerated) queues action cleanly.
    queued_msg = run_just.handle('just visual', args=['--only', 'my scenario'])
    assert 'Queued `just visual --only my scenario`' in queued_msg
    assert len(action_sink) == 1

    # Recipe with required argument passed explicitly executes immediately when applied.
    queued_rel = run_just.handle('release', args=['v3.0.1'])
    assert 'Queued `just release v3.0.1`' in queued_rel
    assert len(action_sink) == 2

    applied, _links = apply_discover_workspace_actions(service, tuple(action_sink))
    assert applied == 2
    assert service.terminal.is_open is True
    assert service.terminal.is_focused is True
    assert len(service.terminal.tabs) == 2
    assert service.terminal.tabs[0].title == 'just visual'
    assert spawner.spawned[0].written == [b"just visual --only 'my scenario'\r"]
    assert service.terminal.tabs[1].title == 'just release'
    assert spawner.spawned[1].written == [b'just release v3.0.1\r']
