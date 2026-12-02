import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from dandy.application.agent.cli.cli_agent import CliAgent
from dandy.application.agent.session import session
from tests.application.agent.intelligence.llm_responses import content_response, tool_call_response


class TestShellRitualsBecomeStructuredCalls(TestCase):
    """One agent turn performing seven formerly-shell rituals in tools.

    The scripted model calls read_file (batched), search_files (grep
    include mode), search_and_replace (apply), run_tests (justfile
    discovery), git_log, run_command background, and job_output — every
    formerly-hand-written shell workflow completed as a structured call
    whose result the next request must carry.
    """

    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.temp_directory_path = Path(self.temp_directory_context.name)
        self.original_project_base_path = session.project_base_path
        session.project_base_path = self.temp_directory_path

        Path(self.temp_directory_path, 'a.py').write_text('OldName = 1\nuse OldName\n')
        Path(self.temp_directory_path, 'b.py').write_text('OldName = 2\n')
        Path(self.temp_directory_path, 'justfile').write_text('test:\n\techo OldName found\n')

        self.agent = CliAgent()

    def tearDown(self) -> None:
        session.project_base_path = self.original_project_base_path
        self.temp_directory_context.cleanup()

    def _tool_results_in_final_request(self, mock_post_request: mock.MagicMock) -> str:
        request_intel = mock_post_request.call_args_list[-1].kwargs['request_intel']

        return '\n'.join(
            message['content']
            for message in request_intel.json_data['messages']
            if message['role'] == 'tool' and isinstance(message['content'], str)
        )

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_seven_shell_rituals_run_as_structured_tool_calls(
        self, mock_post_request: mock.MagicMock
    ) -> None:
        from dandy.shared.jobs import job_registry

        static_responses = {
            # 1. batched read_file replaces 'cat a.py b.py'
            0: tool_call_response('read_file', '{"file_paths": "a.py, b.py"}'),
            # 2. search_files include mode replaces "grep -rn OldName --include='*.py'"
            1: tool_call_response(
                'search_files', '{"query": "OldName", "include": "*.py", "count": true}'
            ),
            # 3. search_and_replace apply replaces a sed -i loop
            2: tool_call_response(
                'search_and_replace',
                json.dumps(
                    {
                        'query': 'OldName',
                        'replacement': 'NewName',
                        'include': '*.py',
                        'dry_run': False,
                    }
                ),
            ),
            # 4. run_tests replaces the env-export + pytest + tail pipeline
            3: tool_call_response('run_tests', '{}'),
            # 5. git_log replaces 'git log --oneline -5'
            4: tool_call_response('git_log', '{"limit": 5}'),
            # 6. background run_command replaces nohup + polling sleep + tail
            5: tool_call_response(
                'run_command', '{"command": "echo hi from the job", "background": true}'
            ),
            7: content_response('{"text": "All seven steps completed."}'),
        }

        call_number = 0
        started_job_id = None

        def respond(*_args: object, **_kwargs: object) -> object:
            nonlocal call_number, started_job_id

            if call_number == 6:
                started_job_id = max(int(job.job_id) for job in job_registry.list_jobs())
                call_number += 1

                return tool_call_response('job_output', json.dumps({'job_id': started_job_id}))

            response = static_responses[call_number]
            call_number += 1

            return response

        mock_post_request.side_effect = respond

        result = self.agent.turn('Do the seven rituals without shell commands')

        self.assertEqual(result.text, 'All seven steps completed.')

        tool_results = self._tool_results_in_final_request(mock_post_request)

        self.assertIn('--- a.py ---', tool_results)
        self.assertIn('--- b.py ---', tool_results)
        self.assertIn('a.py: 2', tool_results)
        self.assertIn('total: 3', tool_results)
        self.assertIn('2 replaced', tool_results)
        self.assertIn('OldName', tool_results)
        self.assertIn(f'job {started_job_id}', tool_results)
        self.assertIn('NewName = 1', Path(self.temp_directory_path, 'a.py').read_text())
        self.assertIn('NewName = 2', Path(self.temp_directory_path, 'b.py').read_text())
