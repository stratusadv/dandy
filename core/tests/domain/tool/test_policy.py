import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dandy.application.agent.intelligence.tools.command.command_tool import RunCommandTool
from dandy.application.agent.intelligence.tools.file.read_file_tool import ReadFileTool
from dandy.application.agent.intelligence.tools.file.write_file_tool import WriteFileTool
from dandy.application.agent.intelligence.tools.testing.run_tests_tool import RunTestsTool
from dandy.application.coding.coding_agent import CodingAgent
from dandy.application.coding.intelligence.bots.coding_bot import CodingBot
from dandy.application.coding.toolset import build_coding_toolset
from dandy.domain.tool.policy import ToolPolicy
from dandy.domain.tool.tool import BaseTool, is_read_only_tool
from dandy.infrastructure.http.intel import HttpResponseIntel


class _EchoPathTool(BaseTool):
    name = 'echo_path'
    description = 'Echo a path.'
    path_parameters = ('file_path',)

    def handle(self, file_path: str = '') -> str:
        return f'ok:{file_path}'


class TestToolPolicyAndCodingHostApi(unittest.TestCase):
    def test_tool_policy_confines_single_and_batch_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'project'
            outside = Path(tmp) / 'outside.txt'
            temp_dir = Path(tmp) / 'scratch'
            root.mkdir()
            temp_dir.mkdir()

            policy = ToolPolicy.for_project(root, temp_root=temp_dir)
            read_tool = ReadFileTool()

            self.assertIsNone(policy.evaluate(read_tool, {'file_path': 'src/app.py'}))
            self.assertIsNone(policy.evaluate(read_tool, {'file_path': str(temp_dir / 'a.txt')}))

            denied_single = policy.evaluate(read_tool, {'file_path': str(outside)})
            self.assertIsNotNone(denied_single)
            self.assertIn('outside', denied_single or '')

            denied_batch = policy.evaluate(read_tool, {'file_paths': f'ok.py, {outside}'})
            self.assertIsNotNone(denied_batch)
            self.assertIn('outside', denied_batch or '')

    def test_tool_policy_confirm_dangerous_and_before_call(self) -> None:
        cmd_tool = RunCommandTool()
        denied_policy = ToolPolicy(confirm_dangerous=lambda _tool, _args: False)
        self.assertIn('denied', denied_policy.evaluate(cmd_tool, {'command': 'ls'}) or '')

        allowed_policy = ToolPolicy(
            confirm_dangerous=lambda _tool, _args: True,
            before_call=lambda tool, _args: f'blocked:{tool.name}',
        )
        self.assertEqual(
            allowed_policy.evaluate(cmd_tool, {'command': 'ls'}), 'blocked:run_command'
        )

    def test_is_read_only_and_build_coding_toolset(self) -> None:
        self.assertTrue(is_read_only_tool(ReadFileTool))
        self.assertTrue(ReadFileTool().is_read_only)
        self.assertFalse(is_read_only_tool(WriteFileTool))
        self.assertFalse(WriteFileTool().is_read_only)

        read_only = build_coding_toolset(read_only=True, include_web=False)
        names = {t.name for t in read_only}
        self.assertIn('read_file', names)
        self.assertNotIn('write_file', names)
        self.assertNotIn('run_command', names)
        self.assertNotIn('job_output', names)

        with_restricted_tests = build_coding_toolset(
            read_only=True,
            include_web=False,
            include_run_tests=True,
            allow_custom_test_command=False,
        )
        test_tool = next(t for t in with_restricted_tests if isinstance(t, RunTestsTool))
        self.assertIn('disabled', test_tool.handle(command='rm -rf /'))

    def test_coding_agent_accepts_custom_bot_tools_and_tool_policy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'repo'
            outside = Path(tmp) / 'secret.txt'
            root.mkdir()
            custom_bot = CodingBot(interactive=False, project_base_path=root)
            policy = ToolPolicy.for_project(root, allow_temp_dir=False)

            agent = CodingAgent(
                bot=custom_bot,
                tools=[_EchoPathTool],
                max_tool_rounds=3,
                tool_policy=policy,
                project_base_path=root,
                register_mcp=False,
            )
            self.assertIs(agent.bot, custom_bot)
            self.assertEqual(agent.max_tool_rounds, 3)
            self.assertIs(agent.tool_policy, policy)

            outside_args = f'{{"file_path": "{outside.as_posix()}"}}'
            responses = [
                HttpResponseIntel(
                    status_code=200,
                    json_data={
                        'choices': [
                            {
                                'message': {
                                    'content': None,
                                    'tool_calls': [
                                        {
                                            'id': 'call_1',
                                            'type': 'function',
                                            'function': {
                                                'name': 'echo_path',
                                                'arguments': outside_args,
                                            },
                                        }
                                    ],
                                }
                            }
                        ]
                    },
                ),
                HttpResponseIntel(
                    status_code=200,
                    json_data={'choices': [{'message': {'content': '{"text": "denied cleanly"}'}}]},
                ),
            ]
            with mock.patch(
                'dandy.infrastructure.http.connector.HttpConnector.request_to_response',
                side_effect=responses,
            ):
                result = agent.turn('Try reading outside.')

            self.assertEqual(result.text, 'denied cleanly')
            tool_messages = [m for m in agent.history.messages if m.role == 'tool']
            self.assertEqual(len(tool_messages), 1)
            self.assertIn('outside', str(tool_messages[0].content))

    def test_agent_sanitize_history_drops_incomplete_trailing_round(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            agent = CodingAgent(project_base_path=tmp, register_mcp=False)
            agent.history.add_message(role='user', text='hello')
            agent.history.add_message(
                role='assistant',
                tool_calls=[
                    {
                        'id': 'c1',
                        'type': 'function',
                        'function': {'name': 'read_file', 'arguments': '{}'},
                    }
                ],
            )
            dropped = agent.sanitize_history()
            self.assertEqual(dropped, 1)
            self.assertEqual(len(agent.history.messages), 1)
