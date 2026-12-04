from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from dandy.application.agent.cli.intelligence.bots.coding_bot import CodingBot
from dandy.application.agent.session import session
from tests.application.agent.intelligence.llm_responses import content_response, tool_call_response


class TestCodingBotToolLoop(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.temp_directory_path = Path(self.temp_directory_context.name)
        self.original_project_base_path = session.project_base_path
        session.project_base_path = self.temp_directory_path

    def tearDown(self) -> None:
        session.project_base_path = self.original_project_base_path
        self.temp_directory_context.cleanup()

    def test_coding_bot_system_prompt_includes_the_environment_section(self) -> None:
        (self.temp_directory_path / 'main.py').touch()

        system_prompt = CodingBot().llm.build_system_prompt()

        self.assertIn('## Environment', system_prompt)
        self.assertIn(str(self.temp_directory_path), system_prompt)

    def test_coding_bot_system_prompt_omits_json_schema_constraints(self) -> None:
        bot = CodingBot()
        system_prompt = bot.llm.build_system_prompt()

        self.assertNotIn('## Constraints', system_prompt)
        self.assertNotIn('Your response must be valid JSON', system_prompt)
        self.assertIn('### Response Style', system_prompt)
        self.assertIn('concise Markdown', system_prompt)

    def test_coding_bot_orders_the_six_section_template(self) -> None:
        (self.temp_directory_path / 'AGENTS.md').write_text(
            '# AGENTS.md\n\n## Build\n\nUse just test.', encoding='utf-8'
        )

        system_prompt = CodingBot().llm.build_system_prompt()

        role_index = system_prompt.index('## Role')
        task_index = system_prompt.index('## Task')
        guidelines_index = system_prompt.index('## Guidelines')
        workflow_index = system_prompt.index('### Workflow')
        response_style_index = system_prompt.index('### Response Style')
        project_index = system_prompt.index('## Project Instructions')
        environment_index = system_prompt.index('## Environment')

        self.assertLess(role_index, task_index)
        self.assertLess(task_index, guidelines_index)
        self.assertLess(guidelines_index, workflow_index)
        self.assertLess(workflow_index, response_style_index)
        self.assertLess(response_style_index, project_index)
        self.assertLess(project_index, environment_index)

    def test_coding_bot_embeds_agents_md_demoted_under_its_own_section(self) -> None:
        (self.temp_directory_path / 'AGENTS.md').write_text(
            '# AGENTS.md\n\nGuidance here.\n\n## Build\n\nUse just test.\n', encoding='utf-8'
        )

        system_prompt = CodingBot().llm.build_system_prompt()

        self.assertNotIn('# AGENTS.md', system_prompt)
        self.assertIn('#### Build', system_prompt)
        self.assertIn('direct user instructions override them', system_prompt)

    def test_coding_bot_omits_the_project_instructions_section_without_agents_md(self) -> None:
        system_prompt = CodingBot().llm.build_system_prompt()

        self.assertNotIn('## Project Instructions', system_prompt)
        self.assertIn('## Environment', system_prompt)

    def test_coding_bot_prompt_adapts_to_non_interactive_mode(self) -> None:
        interactive_prompt = CodingBot(interactive=True).llm.build_system_prompt()
        non_interactive_prompt = CodingBot(interactive=False).llm.build_system_prompt()

        self.assertIn('Only use question', interactive_prompt)
        self.assertNotIn('Only use question', non_interactive_prompt)
        self.assertIn('No user is available', non_interactive_prompt)
        self.assertIn('do not stop to ask for confirmation', interactive_prompt)

    def test_coding_bot_prompt_gates_vision_and_audio_guidance(self) -> None:
        default_prompt = CodingBot().llm.build_system_prompt()
        vision_prompt = CodingBot(vision=True).llm.build_system_prompt()
        audio_prompt = CodingBot(audio=True).llm.build_system_prompt()

        self.assertNotIn('view_image', default_prompt)
        self.assertNotIn('listen_audio', default_prompt)

        self.assertIn('view_image', vision_prompt)
        self.assertIn('screenshot', vision_prompt)
        self.assertNotIn('listen_audio', vision_prompt)

        self.assertIn('listen_audio', audio_prompt)
        self.assertNotIn('view_image', audio_prompt)

    def test_coding_bot_guidelines_recommend_smoke_testing(self) -> None:
        system_prompt = CodingBot().llm.build_system_prompt()

        self.assertIn('Smoke test whenever it is accessible', system_prompt)

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_coding_bot_reads_then_edits_a_file(self, mock_post_request: mock.MagicMock) -> None:
        target_path = Path(self.temp_directory_path, 'sample.txt')
        target_path.write_text('hello world')

        mock_post_request.side_effect = [
            tool_call_response('read_file', '{"file_path": "sample.txt"}'),
            tool_call_response(
                'edit_file',
                '{"file_path": "sample.txt", "old_string": "hello world", '
                '"new_string": "hello dandy"}',
            ),
            content_response('{"text": "Updated sample.txt to greet Dandy."}'),
        ]

        result = CodingBot().process('Update sample.txt to greet Dandy')

        self.assertEqual(result.text, 'Updated sample.txt to greet Dandy.')
        self.assertEqual(target_path.read_text(), 'hello dandy')

    @mock.patch('dandy.infrastructure.http.connector.HttpConnector.request_to_response')
    def test_coding_bot_creates_a_new_file(self, mock_post_request: mock.MagicMock) -> None:
        mock_post_request.side_effect = [
            tool_call_response(
                'write_file', '{"file_path": "nested/new_file.txt", "content": "brand new file"}'
            ),
            content_response('{"text": "Created nested/new_file.txt."}'),
        ]

        result = CodingBot().process('Create nested/new_file.txt with the text brand new file')

        self.assertEqual(result.text, 'Created nested/new_file.txt.')
        self.assertEqual(
            Path(self.temp_directory_path, 'nested', 'new_file.txt').read_text(), 'brand new file'
        )
