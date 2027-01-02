import json
import sqlite3
import threading
from pathlib import Path

from dandy_ide.domain.agent import AgentMetrics
from dandy_ide.domain.chat import Chat, ChatLibrary
from dandy_ide.domain.planning import (
    Deviation,
    Plan,
    Specification,
    SpecificationLibrary,
    SpecQuestion,
    Task,
    WorkStatus,
)
from dandy_ide.infrastructure.sqlite_state import SqliteStateRepository


def _rich_workspace_payload(project_root: str) -> dict:
    active_spec = Specification(
        id='spec-1',
        name='SQLite Store',
        end_state='Persist workspace state in WAL SQLite',
        criteria=['WAL enabled', 'Crash-safe writes'],
        zero_state=['JSON file exists'],
        zero_state_ready=True,
        status=WorkStatus.APPROVED,
        plans=[
            Plan(
                id='plan-1',
                name='Core Schema',
                planned_state='Relational tables live',
                status=WorkStatus.COMPLETE,
                tasks=[
                    Task(
                        id='task-1',
                        instructions='Create schema',
                        status=WorkStatus.COMPLETE,
                        deviations=[
                            Deviation(id='dev-1', summary='Added index', acknowledged=True)
                        ],
                        output='Schema created.',
                    )
                ],
                selected_task_id='task-1',
                checkpoint_sha='abc123',
            )
        ],
        selected_plan_id='plan-1',
        questions=[
            SpecQuestion(
                id='q-1',
                question='Use WAL mode?',
                context='Concurrency',
                options=('Yes', 'No'),
                answer='Yes',
            )
        ],
        completed_criteria=[0],
    )
    archived_spec = Specification(
        id='spec-old',
        name='Archived Spec',
        end_state='Old feature',
        status=WorkStatus.COMPLETE,
        archived=True,
    )
    spec_lib = SpecificationLibrary(
        specifications=[active_spec, archived_spec], selected_spec_id='spec-1'
    )

    chat_active = Chat.create(title='Architecture', now=100.0)
    chat_active.add_user_message('How should we store state?', now=101.0)
    chat_active.add_assistant_message('Use SQLite WAL mode.', now=102.0)

    chat_archived = Chat.create(title='Old Chat', now=50.0)
    chat_archived.archived = True
    chat_archived.add_user_message('Old question', now=51.0)

    chat_library = ChatLibrary(
        chats=[chat_active, chat_archived], selected_chat_id=chat_active.id, sidebar_width=240
    )

    metrics = AgentMetrics(total_turns=12, total_input_tokens=5000, total_output_tokens=1200)

    entry = spec_lib.to_dict()
    entry['chat'] = chat_library.to_dict()
    entry['tree_width'] = 280
    entry['console_height'] = 190
    entry['recent_files'] = ['src/app.py', 'README.md']
    entry['agent_metrics'] = metrics.to_dict()
    entry['active_panel'] = 'build'
    entry['explore_mode'] = 'changes'
    entry['console_open'] = True

    return {'last_project': project_root, 'projects': {project_root: entry}}


def test_sqlite_state_uses_wal_mode_and_round_trips_full_workspace(tmp_path: Path) -> None:
    db_path = tmp_path / '.dandy' / 'ide' / 'workspace.db'
    repo = SqliteStateRepository(db_path)
    assert repo.load() == {}
    assert not db_path.exists()

    project_root = str(tmp_path)
    payload = _rich_workspace_payload(project_root)
    repo.save(payload)

    assert db_path.is_file()
    assert repo.journal_mode() == 'wal'

    reloaded = repo.load()
    assert reloaded == payload


def test_sqlite_state_lazy_loading_excludes_archived_and_fetches_on_demand(tmp_path: Path) -> None:
    db_path = tmp_path / 'workspace.db'
    repo = SqliteStateRepository(db_path)
    project_root = str(tmp_path)
    payload = _rich_workspace_payload(project_root)
    repo.save(payload)

    active_only = repo.load(include_archived=False)
    active_specs = active_only['projects'][project_root]['specifications']
    active_chats = active_only['projects'][project_root]['chat']['chats']
    assert [spec['id'] for spec in active_specs] == ['spec-1']
    assert len(active_chats) == 1
    assert active_chats[0]['title'] == 'Architecture'

    archived_specs = repo.load_archived_specifications(project_root)
    assert [spec['id'] for spec in archived_specs] == ['spec-old']

    chat_id = active_chats[0]['id']
    messages = repo.load_chat_messages(project_root, chat_id)
    assert len(messages) == 2
    assert messages[0]['content'] == 'How should we store state?'
    assert messages[1]['content'] == 'Use SQLite WAL mode.'


def test_sqlite_state_migrates_existing_workspace_json_non_destructively(tmp_path: Path) -> None:
    json_path = tmp_path / 'workspace.json'
    db_path = tmp_path / 'workspace.db'
    project_root = str(tmp_path)
    payload = _rich_workspace_payload(project_root)
    json_path.write_text(json.dumps(payload), encoding='utf-8')

    repo = SqliteStateRepository(db_path, legacy_json_paths=(json_path,))
    loaded = repo.load()

    assert loaded == payload
    assert db_path.is_file()
    assert json_path.is_file()


def test_sqlite_state_incremental_updates_and_deletions_preserve_consistency(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / 'workspace.db'
    repo = SqliteStateRepository(db_path)
    project_root = str(tmp_path)
    payload = _rich_workspace_payload(project_root)
    repo.save(payload)

    payload['projects'][project_root]['specifications'][0]['plans'][0]['tasks'][0]['output'] = (
        'Updated output'
    )
    payload['projects'][project_root]['specifications'].pop()
    payload['projects'][project_root]['agent_metrics']['total_turns'] = 13
    repo.save(payload)

    reloaded = repo.load()
    assert reloaded == payload

    conn = sqlite3.connect(str(db_path))
    try:
        assert conn.execute('SELECT COUNT(*) FROM specifications;').fetchone()[0] == 1
        assert conn.execute('SELECT COUNT(*) FROM tasks;').fetchone()[0] == 1
        assert (
            conn.execute(
                "SELECT metric_value FROM agent_metrics WHERE metric_key = 'total_turns';"
            ).fetchone()[0]
            == 13
        )
    finally:
        conn.close()


def test_sqlite_state_supports_concurrent_gui_writes_and_mcp_reads(tmp_path: Path) -> None:
    db_path = tmp_path / 'workspace.db'
    writer_repo = SqliteStateRepository(db_path)
    reader_repo = SqliteStateRepository(db_path)
    project_root = str(tmp_path)
    payload = _rich_workspace_payload(project_root)
    writer_repo.save(payload)

    errors: list[BaseException] = []
    reads_completed = 0

    def writer() -> None:
        try:
            for turn in range(1, 25):
                payload['projects'][project_root]['agent_metrics']['total_turns'] = turn
                writer_repo.save(payload)
        except BaseException as exc:
            errors.append(exc)

    def reader() -> None:
        nonlocal reads_completed
        try:
            for _ in range(30):
                snapshot = reader_repo.load()
                assert 'projects' in snapshot
                reads_completed += 1
        except BaseException as exc:
            errors.append(exc)

    t_write = threading.Thread(target=writer)
    t_read = threading.Thread(target=reader)
    t_write.start()
    t_read.start()
    t_write.join(timeout=10.0)
    t_read.join(timeout=10.0)

    assert errors == []
    assert reads_completed == 30
    assert reader_repo.load()['projects'][project_root]['agent_metrics']['total_turns'] == 24
    writer_repo.close()
    reader_repo.close()


def test_sqlite_state_save_project_isolates_siblings_and_invalidates_on_external_write(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / 'workspace.db'
    repo_a = SqliteStateRepository(db_path)
    repo_b = SqliteStateRepository(db_path)
    try:
        proj_a = str(tmp_path / 'proj_a')
        proj_b = str(tmp_path / 'proj_b')
        entry_a = _rich_workspace_payload(proj_a)['projects'][proj_a]
        entry_b = _rich_workspace_payload(proj_b)['projects'][proj_b]

        repo_a.save_project(proj_a, entry_a, last_project=proj_a)
        repo_a.save_project(proj_b, entry_b, last_project=proj_b)

        # Updating proj_a via save_project preserves proj_b untouched.
        entry_a['tree_width'] = 333
        repo_a.save_project(proj_a, entry_a, last_project=proj_a)
        assert repo_a.load_project(proj_a)['tree_width'] == 333
        assert repo_a.load_project(proj_b)['tree_width'] == 280

        # External write via a second connection invalidates repo_a's cached rows cleanly.
        entry_a_ext = repo_b.load_project(proj_a)
        entry_a_ext['tree_width'] = 410
        repo_b.save_project(proj_a, entry_a_ext, last_project=proj_a)
        assert repo_a.load_project(proj_a)['tree_width'] == 410

        entry_a['tree_width'] = 420
        repo_a.save_project(proj_a, entry_a, last_project=proj_a)
        assert repo_b.load_project(proj_a)['tree_width'] == 420
    finally:
        repo_a.close()
        repo_b.close()


def test_sqlite_state_enforces_foreign_keys_and_cascades_chat_deletes(tmp_path: Path) -> None:
    db_path = tmp_path / 'workspace.db'
    project_root = str(tmp_path)
    payload = _rich_workspace_payload(project_root)

    repo = SqliteStateRepository(db_path)
    try:
        repo.save(payload)
        loaded = repo.load_project(project_root)
        assert loaded['active_panel'] == 'build'
        chat_id = loaded['chat']['selected_chat_id']
        assert len(loaded['chat']['chats']) == 2
    finally:
        repo.close()

    verify_conn = sqlite3.connect(str(db_path))
    try:
        verify_conn.execute('PRAGMA foreign_keys = ON;')
        assert verify_conn.execute('PRAGMA user_version;').fetchone()[0] == 1
        assert verify_conn.execute('PRAGMA foreign_key_check;').fetchall() == []
        verify_conn.execute(
            'DELETE FROM chats WHERE project_key = ? AND id = ?;', (project_root, chat_id)
        )
        assert (
            verify_conn.execute(
                'SELECT COUNT(*) FROM chat_messages WHERE project_key = ? AND chat_id = ?;',
                (project_root, chat_id),
            ).fetchone()[0]
            == 0
        )
    finally:
        verify_conn.close()


def test_sqlite_state_creates_missing_tables_even_when_user_version_matches(tmp_path: Path) -> None:
    db_path = tmp_path / 'workspace.db'
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            """
            CREATE TABLE workspace_meta (key TEXT PRIMARY KEY, value_json TEXT NOT NULL);
            CREATE TABLE project_meta (
                project_key TEXT NOT NULL,
                key TEXT NOT NULL,
                value_json TEXT NOT NULL,
                PRIMARY KEY (project_key, key)
            );
            PRAGMA user_version = 1;
            """
        )
        conn.commit()
    finally:
        conn.close()

    repo = SqliteStateRepository(db_path)
    try:
        assert repo.load() == {}
    finally:
        repo.close()
