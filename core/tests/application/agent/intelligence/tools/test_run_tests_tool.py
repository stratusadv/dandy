import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from dandy.application.agent.intelligence.tools.testing.discovery import resolve_test_command
from dandy.application.agent.intelligence.tools.testing.run_tests_tool import RunTestsTool
from dandy.application.agent.session import session


class TestResolveTestCommand(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.project = Path(self.temp_directory_context.name)

    def tearDown(self) -> None:
        self.temp_directory_context.cleanup()

    def test_explicit_setting_wins(self) -> None:
        (self.project / 'justfile').write_text('test:\n\tpytest\n')

        resolved = resolve_test_command(self.project, configured={'test': 'custom-runner --quick'})

        self.assertEqual(resolved.command, ['custom-runner --quick'])
        self.assertIn('TEST_COMMANDS', resolved.source)

    def test_justfile_recipe_is_preferred_over_pytest(self) -> None:
        (self.project / 'justfile').write_text('default:\n\tjust --list\ntest:\n\tpytest .\n')
        (self.project / 'tests').mkdir()

        resolved = resolve_test_command(self.project)

        self.assertEqual(resolved.command, ['just', 'test'])
        self.assertTrue(resolved.accepts_target)

    def test_justfile_recipe_with_arguments_is_found(self) -> None:
        (self.project / 'justfile').write_text('test target:\n\tpytest {{ target }}\n')

        resolved = resolve_test_command(self.project)

        self.assertEqual(resolved.command, ['just', 'test'])

    def test_prefixed_recipe_is_found(self) -> None:
        (self.project / 'justfile').write_text('@test:\n\tpytest\n')

        resolved = resolve_test_command(self.project)

        self.assertEqual(resolved.command, ['just', 'test'])

    def test_pytest_detected_from_tests_directory(self) -> None:
        (self.project / 'tests').mkdir()

        resolved = resolve_test_command(self.project)

        self.assertIn('-m', resolved.command)
        self.assertIn('pytest', resolved.command)
        self.assertIn('pytest', resolved.source)

    def test_pytest_detected_from_pyproject(self) -> None:
        (self.project / 'pyproject.toml').write_text('[project]\ndependencies = ["pytest"]\n')

        resolved = resolve_test_command(self.project)

        self.assertIn('pytest', resolved.command)

    def test_npm_test_script(self) -> None:
        (self.project / 'package.json').write_text(json.dumps({'scripts': {'test': 'vitest run'}}))

        resolved = resolve_test_command(self.project)

        self.assertEqual(resolved.command, ['npm', 'test'])
        self.assertFalse(resolved.accepts_target)

    def test_nothing_detected_returns_none(self) -> None:
        (self.project / 'README.md').write_text('hi\n')

        self.assertIsNone(resolve_test_command(self.project))

    def test_lint_preset_finds_lint_recipe(self) -> None:
        (self.project / 'justfile').write_text('test:\n\tpytest\nlint:\n\truff check .\n')

        resolved = resolve_test_command(self.project, preset='lint')

        self.assertEqual(resolved.command, ['just', 'lint'])


class TestRunTestsTool(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.original_project_base_path = session.project_base_path
        session.project_base_path = Path(self.temp_directory_context.name)

    def tearDown(self) -> None:
        session.project_base_path = self.original_project_base_path
        self.temp_directory_context.cleanup()

    @mock.patch('dandy.domain.tool.tool.run_subprocess')
    def test_explicit_command_bypasses_discovery(self, mock_run: mock.MagicMock) -> None:
        mock_run.return_value = 'Exit code: 0\nok'

        result = RunTestsTool().handle(command='make check', preset='nonsense')

        self.assertEqual(result, 'Exit code: 0\nok')
        command = mock_run.call_args.kwargs['command']
        self.assertEqual(command, 'make check')

    @mock.patch('dandy.domain.tool.tool.run_subprocess')
    def test_target_is_appended_to_discovered_command(self, mock_run: mock.MagicMock) -> None:
        (session.project_base_path / 'justfile').write_text('test:\n\tpytest\n')
        mock_run.return_value = 'Exit code: 0\nok'

        RunTestsTool().handle(target='tests/unit')

        command = mock_run.call_args.kwargs['command']
        self.assertEqual(command, ['just', 'test', 'tests/unit'])
        self.assertFalse(mock_run.call_args.kwargs['use_shell'])

    @mock.patch('dandy.domain.tool.tool.run_subprocess')
    def test_setting_overrides_justfile(self, mock_run: mock.MagicMock) -> None:
        (session.project_base_path / 'justfile').write_text('test:\n\tpytest\n')
        mock_run.return_value = 'Exit code: 0\nok'

        with mock.patch(
            'dandy.application.agent.intelligence.tools.testing.run_tests_tool'
            '.configured_test_commands',
            return_value={'test': 'custom test'},
        ):
            RunTestsTool().handle()

        command = mock_run.call_args.kwargs['command']
        self.assertEqual(command, 'custom test')

    def test_unknown_preset_without_command_is_refused(self) -> None:
        result = RunTestsTool().handle(preset='fuzz')

        self.assertIn('unknown preset', result)

    @mock.patch(
        'dandy.application.agent.intelligence.tools.testing.run_tests_tool'
        '.configured_test_commands',
        return_value={},
    )
    def test_undiscoverable_project_reports_helpfully(self, _mock: mock.MagicMock) -> None:
        (session.project_base_path / 'README.md').write_text('hi\n')

        result = RunTestsTool().handle()

        self.assertIn('could not detect', result)

    def test_failure_annotation_lists_failing_tests(self) -> None:
        output = (
            'Exit code: 1\n'
            '==== FAILURES ====\n'
            'detail about the failure\n'
            'FAILED tests/test_a.py::test_one - AssertionError\n'
            'FAILED tests/test_a.py::test_one - AssertionError\n'
            'FAILED tests/test_b.py::test_two - ValueError\n'
            '2 failed, 10 passed\n'
        )

        annotated = RunTestsTool._annotate(output)

        self.assertTrue(annotated.startswith('Failing tests:\n'))
        summary = annotated.split('\n\n', 1)[0]
        self.assertEqual(summary.count('FAILED tests/test_a.py::test_one'), 1)
        self.assertIn('FAILED tests/test_b.py::test_two', summary)
        self.assertIn('2 failed, 10 passed', annotated)

    def test_success_output_is_not_annotated(self) -> None:
        output = 'Exit code: 0\n20 passed\n'

        self.assertEqual(RunTestsTool._annotate(output), output)
