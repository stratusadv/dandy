from __future__ import annotations

import json
import shutil
import subprocess
import time
from copy import deepcopy
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from dandy.infrastructure.http.intel import HttpResponseIntel
from dandy.shared.context import project_context_scope
from dandy.shared.prompt_cache import prompt_cache_key
from dandy_ide.infrastructure.intelligence.agent_runner import DandyAgentRunner
from dandy_ide.infrastructure.intelligence.agents import (
    IdeCodingAgent,
    IdeDiscoverAgent,
    IdeScoutAgent,
    IdeValidatorAgent,
)
from dandy_ide.infrastructure.intelligence.prompts.coding_prompts import (
    EXECUTION_MODE_FULL,
    EXECUTION_MODE_QUICK,
)


def _wire_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(',', ':'))


def _tool_names(body: dict[str, Any]) -> list[str]:
    return [tool['function']['name'] for tool in body.get('tools') or []]


def _tool_calls_response(calls: list[tuple[str, str, str]]) -> HttpResponseIntel:
    return HttpResponseIntel(
        status_code=200,
        json_data={
            'choices': [
                {
                    'message': {
                        'content': None,
                        'tool_calls': [
                            {
                                'id': call_id,
                                'type': 'function',
                                'function': {'name': name, 'arguments': arguments},
                            }
                            for name, arguments, call_id in calls
                        ],
                    }
                }
            ]
        },
    )


def _content_response(content: str) -> HttpResponseIntel:
    return HttpResponseIntel(
        status_code=200, json_data={'choices': [{'message': {'content': content}}]}
    )


def _make_recorder(responses: list[HttpResponseIntel]) -> tuple[list[dict[str, Any]], Any]:
    recorded: list[dict[str, Any]] = []
    queue = list(responses)

    def fake_request(request_intel: Any) -> HttpResponseIntel:
        recorded.append(deepcopy(request_intel.json_data))
        return queue.pop(0)

    return recorded, fake_request


def _assert_kv_cache_integrity(
    recorded: list[dict[str, Any]],
    *,
    require_cache_key: bool = True,
    allow_tool_growth: bool = True,
    allow_system_change_at: set[int] | None = None,
) -> None:
    """Enforce byte-exact wire prefix stability across consecutive LLM requests."""
    assert len(recorded) >= 2, f'Expected >= 2 requests, got {len(recorded)}.'
    allowed_system_changes = allow_system_change_at or set()

    first_key = recorded[0].get('prompt_cache_key')
    if require_cache_key:
        assert isinstance(first_key, str) and first_key.strip(), (
            f'Missing prompt_cache_key on request 0: {first_key!r}'
        )

    for index in range(1, len(recorded)):
        prev = recorded[index - 1]
        curr = recorded[index]

        assert curr.get('model') == prev.get('model'), (
            f'Request {index} changed model: {prev.get("model")!r} -> {curr.get("model")!r}'
        )
        assert curr.get('prompt_cache_key') == first_key, (
            f'Request {index} changed prompt_cache_key: '
            f'{first_key!r} -> {curr.get("prompt_cache_key")!r}'
        )

        prev_tools = prev.get('tools') or []
        curr_tools = curr.get('tools') or []
        if allow_tool_growth:
            assert len(curr_tools) >= len(prev_tools), (
                f'Request {index} shrank tools: {_tool_names(prev)} -> {_tool_names(curr)}'
            )
            assert _wire_json(curr_tools[: len(prev_tools)]) == _wire_json(prev_tools), (
                f'Request {index} mutated/reordered tools: '
                f'{_tool_names(prev)} -> {_tool_names(curr)}'
            )
        else:
            assert _wire_json(curr_tools) == _wire_json(prev_tools), (
                f'Request {index} changed tools: {_tool_names(prev)} -> {_tool_names(curr)}'
            )

        prev_messages = prev.get('messages') or []
        curr_messages = curr.get('messages') or []
        assert len(curr_messages) > len(prev_messages), (
            f'Request {index} did not extend messages '
            f'({len(prev_messages)} -> {len(curr_messages)})'
        )

        start_idx = 1 if index in allowed_system_changes else 0
        if start_idx == 0:
            assert _wire_json(curr_messages[0]) == _wire_json(prev_messages[0]), (
                f'Request {index} mutated messages[0] (system prompt), breaking KV cache.'
            )

        for msg_idx in range(start_idx, len(prev_messages)):
            assert _wire_json(curr_messages[msg_idx]) == _wire_json(prev_messages[msg_idx]), (
                f'Request {index} mutated earlier message[{msg_idx}] '
                f'(role={prev_messages[msg_idx].get("role")!r}), breaking KV cache.'
            )


def _init_git_repo(root: Path) -> None:
    (root / 'AGENTS.md').write_text('# Project Rules\nRun pytest before finishing.\n')
    (root / 'app.py').write_text('VALUE = 1\n')
    (root / 'pkg').mkdir()
    (root / 'pkg' / '__init__.py').write_text('')
    git = shutil.which('git') or 'git'
    base = [
        git,
        '-c',
        'user.name=test',
        '-c',
        'user.email=test@example.com',
        '-c',
        'commit.gpgsign=false',
    ]
    subprocess.run([*base, 'init', '-q', '-b', 'main'], cwd=root, check=True)
    subprocess.run([*base, 'add', '.'], cwd=root, check=True)
    subprocess.run([*base, 'commit', '-q', '-m', 'initial'], cwd=root, check=True)


def _build_ide_agent(kind: str, root: Path) -> Any:
    if kind == 'coding_full':
        return IdeCodingAgent(root, execution_mode=EXECUTION_MODE_FULL)
    if kind == 'coding_quick':
        return IdeCodingAgent(root, execution_mode=EXECUTION_MODE_QUICK)
    if kind == 'discover':
        return IdeDiscoverAgent(
            root,
            spec_sink=[],
            plan_sink=[],
            action_sink=[],
            ide_snapshot={'project': {'name': 'demo', 'root': str(root)}, 'workspace': {}},
        )
    if kind == 'scout':
        return IdeScoutAgent(root, brief_sink={})
    if kind == 'validator':
        return IdeValidatorAgent(
            root, criteria_count=2, verified_sink=[], plan_sink=[], evidence_sink={}
        )
    raise ValueError(f'Unknown agent kind: {kind}')


def _responses_for_agent(kind: str) -> list[HttpResponseIntel]:
    if kind in ('coding_full', 'coding_quick'):
        return [
            # Turn 1 Round 1: parallel read-only batch.
            _tool_calls_response(
                [
                    ('find_files', json.dumps({'pattern': '*.py'}), 'call_1'),
                    ('read_file', json.dumps({'path': 'app.py'}), 'call_2'),
                ]
            ),
            # Turn 1 Round 2: edit file (dirties git + triggers EditVerificationGuard).
            _tool_calls_response(
                [
                    (
                        'edit_file',
                        json.dumps(
                            {'path': 'app.py', 'old_string': 'VALUE = 1', 'new_string': 'VALUE = 2'}
                        ),
                        'call_3',
                    )
                ]
            ),
            # Turn 1 Round 3: premature final -> EditVerificationGuard injects reminder.
            _content_response('Updated VALUE to 2.'),
            # Turn 1 Round 4: final answer after verification guard nudge.
            _content_response('Verified VALUE = 2.'),
            # Turn 2 Round 1 & 2 (after reload_agents_md with dirty git tree).
            _tool_calls_response([('read_file', json.dumps({'path': 'app.py'}), 'call_4')]),
            _content_response('Confirmed VALUE = 2.'),
        ]
    if kind == 'discover':
        return [
            _tool_calls_response(
                [
                    ('find_files', json.dumps({'pattern': '*.py'}), 'call_1'),
                    ('get_ide_status', json.dumps({}), 'call_2'),
                ]
            ),
            _content_response('Discovery turn 1 complete.'),
            _tool_calls_response([('read_file', json.dumps({'path': 'app.py'}), 'call_3')]),
            _content_response('Discovery turn 2 complete.'),
        ]
    if kind == 'scout':
        return [
            _tool_calls_response(
                [
                    ('find_files', json.dumps({'pattern': '*.py'}), 'call_1'),
                    ('read_file', json.dumps({'path': 'app.py'}), 'call_2'),
                ]
            ),
            _tool_calls_response(
                [
                    (
                        'submit_task_brief',
                        json.dumps({'summary': 'app.py defines VALUE', 'files': ['app.py']}),
                        'call_3',
                    )
                ]
            ),
            _content_response('Brief submitted.'),
            _tool_calls_response([('read_file', json.dumps({'path': 'app.py'}), 'call_4')]),
            _content_response('Follow-up check complete.'),
        ]
    if kind == 'validator':
        return [
            _tool_calls_response(
                [
                    ('find_files', json.dumps({'pattern': '*.py'}), 'call_1'),
                    ('read_file', json.dumps({'path': 'app.py'}), 'call_2'),
                ]
            ),
            _tool_calls_response(
                [
                    (
                        'mark_criterion_verified',
                        json.dumps({'index': 0, 'evidence': 'app.py defines VALUE = 1'}),
                        'call_3',
                    )
                ]
            ),
            _content_response('Criterion 0 verified.'),
            _tool_calls_response([('read_file', json.dumps({'path': 'app.py'}), 'call_4')]),
            _content_response('Validation turn 2 complete.'),
        ]
    raise ValueError(f'Unknown agent kind: {kind}')


IDE_AGENT_KINDS = ('coding_full', 'coding_quick', 'discover', 'scout', 'validator')


@pytest.mark.parametrize('kind', IDE_AGENT_KINDS)
def test_ide_agent_multi_round_and_multi_turn_preserves_kv_cache(tmp_path: Path, kind: str) -> None:
    _init_git_repo(tmp_path)
    responses = _responses_for_agent(kind)
    recorded, fake_request = _make_recorder(responses)

    with (
        mock.patch(
            'dandy.infrastructure.http.connector.HttpConnector.request_to_response',
            side_effect=fake_request,
        ),
        project_context_scope(tmp_path),
    ):
        agent = _build_ide_agent(kind, tmp_path)
        agent.turn('Turn 1 instructions.')
        # Dirty tracked file without changing AGENTS.md, then reload between turns.
        (tmp_path / 'app.py').write_text('VALUE = 42\n')
        agent.reload_agents_md()
        agent.turn('Turn 2 instructions.')

    assert len(recorded) == len(responses)
    _assert_kv_cache_integrity(recorded, require_cache_key=True, allow_tool_growth=False)
    assert recorded[0]['prompt_cache_key'] == prompt_cache_key(tmp_path, agent.bot.llm.config.name)


@pytest.mark.parametrize('kind', IDE_AGENT_KINDS)
def test_ide_agent_cross_session_fresh_instances_share_identical_prefix(
    tmp_path: Path, kind: str
) -> None:
    _init_git_repo(tmp_path)
    recorded, fake_request = _make_recorder(
        [_content_response('Session 1.'), _content_response('Session 2.')]
    )

    with (
        mock.patch(
            'dandy.infrastructure.http.connector.HttpConnector.request_to_response',
            side_effect=fake_request,
        ),
        project_context_scope(tmp_path),
    ):
        first = _build_ide_agent(kind, tmp_path)
        first.turn('Session 1.')

        # Dirty git working tree and add a nested file before starting a fresh agent.
        (tmp_path / 'app.py').write_text('VALUE = 99\n')
        (tmp_path / 'pkg' / 'extra.py').write_text('X = 1\n')

        second = _build_ide_agent(kind, tmp_path)
        second.turn('Session 2.')

    assert len(recorded) == 2
    assert _wire_json(recorded[0]['tools']) == _wire_json(recorded[1]['tools'])
    assert _wire_json(recorded[0]['messages'][0]) == _wire_json(recorded[1]['messages'][0])
    assert recorded[0]['model'] == recorded[1]['model']
    assert recorded[0]['prompt_cache_key'] == recorded[1]['prompt_cache_key']
    assert recorded[0]['prompt_cache_key']


def test_ide_coding_agent_skill_activation_preserves_tool_order_across_turns(
    tmp_path: Path,
) -> None:
    _init_git_repo(tmp_path)
    for skill_name in ('alpha', 'beta'):
        skill_dir = tmp_path / '.dandy' / 'skills' / skill_name
        skill_dir.mkdir(parents=True)
        (skill_dir / 'SKILL.md').write_text(
            f'---\nname: {skill_name}\ndescription: Skill {skill_name}.\n---\nUse {skill_name}.\n'
        )

    recorded, fake_request = _make_recorder(
        [
            _tool_calls_response([('activate_skill', '{"name": "beta"}', 'call_1')]),
            _tool_calls_response([('activate_skill', '{"name": "alpha"}', 'call_2')]),
            _content_response('Skills loaded.'),
            _content_response('Turn 2 answer.'),
        ]
    )

    with (
        mock.patch(
            'dandy.infrastructure.http.connector.HttpConnector.request_to_response',
            side_effect=fake_request,
        ),
        project_context_scope(tmp_path),
    ):
        agent = IdeCodingAgent(tmp_path, execution_mode=EXECUTION_MODE_FULL)
        agent.turn('Load beta then alpha.')
        agent.reload_agents_md()
        agent.turn('Follow-up question.')

    assert len(recorded) == 4
    _assert_kv_cache_integrity(recorded, require_cache_key=True, allow_tool_growth=True)
    assert 'activate_skill' in _tool_names(recorded[3])
    assert _wire_json(recorded[3]['tools']) == _wire_json(recorded[2]['tools'])


def test_dandy_agent_runner_preserves_kv_cache_across_turns_and_live_steering(
    tmp_path: Path,
) -> None:
    _init_git_repo(tmp_path)
    responses = [
        _tool_calls_response([('read_file', json.dumps({'path': 'app.py'}), 'call_1')]),
        _content_response('Turn 1 finished.'),
        _tool_calls_response([('read_file', json.dumps({'path': 'app.py'}), 'call_2')]),
        _content_response('Turn 2 finished.'),
    ]
    recorded: list[dict[str, Any]] = []
    runner = DandyAgentRunner(max_tool_rounds=10)

    def fake_request(request_intel: Any) -> HttpResponseIntel:
        call_index = len(recorded)
        recorded.append(deepcopy(request_intel.json_data))
        if call_index == 0:
            # Simulate a live user steering note arriving during Round 1.
            runner.steer('Stay strictly within app.py.')
        return responses[call_index]

    def wait_for_result(run_id: str) -> Any:
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            result = runner.poll(run_id)
            if result is not None:
                return result
            time.sleep(0.01)
        raise AssertionError('Timed out waiting for DandyAgentRunner turn.')

    with (
        mock.patch(
            'dandy_ide.infrastructure.intelligence.agent_runner.ensure_dandy_environment',
            return_value=None,
        ),
        mock.patch(
            'dandy.infrastructure.http.connector.HttpConnector.request_to_response',
            side_effect=fake_request,
        ),
    ):
        try:
            run_1 = runner.start(
                'Inspect app.py.',
                working_directory=str(tmp_path),
                session_key='plan-kv-test',
                execution_mode=EXECUTION_MODE_FULL,
            )
            res_1 = wait_for_result(run_1)
            assert res_1.success

            # Dirty git tree between turns while keeping AGENTS.md unchanged.
            (tmp_path / 'app.py').write_text('VALUE = 7\n')

            run_2 = runner.start(
                'Re-check app.py.',
                working_directory=str(tmp_path),
                session_key='plan-kv-test',
                execution_mode=EXECUTION_MODE_FULL,
            )
            res_2 = wait_for_result(run_2)
            assert res_2.success
        finally:
            runner.close()

    assert len(recorded) == 4
    _assert_kv_cache_integrity(recorded, require_cache_key=True, allow_tool_growth=False)
    assert any('Stay strictly within app.py.' in _wire_json(msg) for msg in recorded[1]['messages'])
