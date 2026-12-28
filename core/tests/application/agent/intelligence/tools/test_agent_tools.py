from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock
from zoneinfo import ZoneInfo

from dandy.application.agent.intelligence.tools import AGENT_TOOLS
from dandy.application.agent.intelligence.tools.clock.clock_tool import ClockTool
from dandy.application.agent.intelligence.tools.command.command_tool import RunCommandTool
from dandy.application.agent.intelligence.tools.git.git_diff_tool import GitDiffTool
from dandy.application.agent.intelligence.tools.git.git_log_tool import GitLogTool
from dandy.application.agent.intelligence.tools.git.git_show_tool import GitShowTool
from dandy.application.agent.intelligence.tools.git.git_status_tool import GitStatusTool
from dandy.application.agent.intelligence.tools.file.delete_file_tool import DeleteFileTool
from dandy.application.agent.intelligence.tools.file.search_tool import SearchFilesTool
from dandy.application.agent.intelligence.tools.file.write_file_tool import WriteFileTool
from dandy.application.agent.session import session
from dandy.shared.cancellation import stop_signal

_CLOCK_DATETIME = 'dandy.application.agent.intelligence.tools.clock.clock_tool.datetime'


class TestSearchFilesTool(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.temp_directory_path = Path(self.temp_directory_context.name)
        self.original_project_base_path = session.project_base_path
        session.project_base_path = self.temp_directory_path

    def tearDown(self) -> None:
        session.project_base_path = self.original_project_base_path
        self.temp_directory_context.cleanup()

    def test_search_plain_text_is_case_insensitive(self) -> None:
        Path(self.temp_directory_path, 'alpha.py').write_text('def hello_world():\n    pass\n')
        Path(self.temp_directory_path, 'nested').mkdir()
        Path(self.temp_directory_path, 'nested', 'beta.txt').write_text(
            'nothing here\nHELLO WORLD up here\n'
        )

        result = SearchFilesTool().handle(query='hello')

        self.assertIn('alpha.py:1: def hello_world():', result)
        self.assertIn('nested/beta.txt:2: HELLO WORLD up here', result)

    def test_search_with_regex(self) -> None:
        Path(self.temp_directory_path, 'sample.py').write_text(
            'value_1 = 1\nvalue_12 = 2\nother = 3\n'
        )

        result = SearchFilesTool().handle(query=r'value_\d+', use_regex=True)

        self.assertIn('sample.py:1: value_1 = 1', result)
        self.assertIn('sample.py:2: value_12 = 2', result)
        self.assertNotIn('other', result)

    def test_search_excludes_hidden_and_dependency_directories(self) -> None:
        Path(self.temp_directory_path, '.git').mkdir()
        Path(self.temp_directory_path, '.git', 'config').write_text('needle secret\n')
        Path(self.temp_directory_path, 'node_modules').mkdir()
        Path(self.temp_directory_path, 'node_modules', 'dep.js').write_text('needle here\n')
        Path(self.temp_directory_path, '.venv').mkdir()
        Path(self.temp_directory_path, '.venv', 'package.py').write_text('needle too\n')
        Path(self.temp_directory_path, 'real.py').write_text('needle match\n')

        result = SearchFilesTool().handle(query='needle')

        self.assertIn('real.py:1: needle match', result)
        self.assertNotIn('.git', result)
        self.assertNotIn('node_modules', result)
        self.assertNotIn('.venv', result)

    def test_search_no_matches(self) -> None:
        result = SearchFilesTool().handle(query='does not exist')

        self.assertIn('No matches found', result)

    def test_search_invalid_regex_returns_error(self) -> None:
        result = SearchFilesTool().handle(query='(', use_regex=True)

        self.assertIn('invalid regex', result)

    def test_search_path_must_be_a_directory(self) -> None:
        Path(self.temp_directory_path, 'file.txt').write_text('needle\n')

        result = SearchFilesTool().handle(query='needle', path='file.txt')

        self.assertIn('is not a directory', result)

    def test_search_outside_project_is_allowed(self) -> None:
        outside_directory = TemporaryDirectory()
        self.addCleanup(outside_directory.cleanup)
        Path(outside_directory.name, 'outside.txt').write_text('needle outside\n')

        result = SearchFilesTool().handle(query='needle', path=outside_directory.name)

        self.assertIn('needle outside', result)
        self.assertIn('outside.txt:1:', result)

    def test_search_include_glob_scopes_file_types(self) -> None:
        Path(self.temp_directory_path, 'code.py').write_text('needle in python\n')
        Path(self.temp_directory_path, 'notes.md').write_text('needle in markdown\n')

        result = SearchFilesTool().handle(query='needle', include='*.py')

        self.assertIn('code.py:1:', result)
        self.assertNotIn('notes.md', result)

    def test_search_files_only_lists_paths_once(self) -> None:
        Path(self.temp_directory_path, 'multi.txt').write_text('needle\nneedle again\n')
        Path(self.temp_directory_path, 'other.txt').write_text('a needle here\n')

        result = SearchFilesTool().handle(query='needle', files_only=True)

        self.assertEqual(sorted(result.splitlines()), ['multi.txt', 'other.txt'])

    def test_search_count_mode_totals_matches(self) -> None:
        Path(self.temp_directory_path, 'multi.txt').write_text('needle\nneedle again\nother\n')
        Path(self.temp_directory_path, 'single.txt').write_text('a needle here\n')

        result = SearchFilesTool().handle(query='needle', count=True)

        self.assertIn('multi.txt: 2', result)
        self.assertIn('single.txt: 1', result)
        self.assertIn('total: 3', result)

    def test_search_context_lines_show_surroundings(self) -> None:
        Path(self.temp_directory_path, 'ctx.py').write_text(
            'one\ntwo\nneedle\nthree\nfour\nsix\nseven\nneedle\nlast\n'
        )

        result = SearchFilesTool().handle(query='needle', context_lines=1)

        lines = result.splitlines()
        self.assertIn('ctx.py:2: two', lines)
        self.assertIn('ctx.py:3: needle', lines)
        self.assertIn('ctx.py:4: three', lines)
        self.assertIn('--', lines)

    def test_search_context_lines_merge_adjacent_windows(self) -> None:
        Path(self.temp_directory_path, 'near.py').write_text('needle\nneedle\nfar\nneedle\n')

        result = SearchFilesTool().handle(query='needle', context_lines=1)

        self.assertNotIn('--', result)

    def test_search_invert_returns_non_matching_lines(self) -> None:
        Path(self.temp_directory_path, 'inv.txt').write_text('keep\nDROP this\ndrop also\nkeep2\n')

        result = SearchFilesTool().handle(query='drop', invert=True)

        self.assertIn('inv.txt:1: keep', result)
        self.assertIn('inv.txt:4: keep2', result)
        self.assertNotIn('DROP', result)
        self.assertNotIn('drop also', result)

    def test_search_count_and_files_only_together_is_refused(self) -> None:
        Path(self.temp_directory_path, 'a.txt').write_text('needle\n')

        result = SearchFilesTool().handle(query='needle', count=True, files_only=True)

        self.assertIn('cannot be combined', result)

    def test_search_skips_binary_files(self) -> None:
        Path(self.temp_directory_path, 'blob.bin').write_bytes(b'needle\x00\x01\x02')
        Path(self.temp_directory_path, 'text.txt').write_text('needle\n')

        result = SearchFilesTool().handle(query='needle')

        self.assertIn('text.txt', result)
        self.assertNotIn('blob.bin', result)


class TestRunCommandTool(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.temp_directory_path = Path(self.temp_directory_context.name)
        self.original_project_base_path = session.project_base_path
        session.project_base_path = self.temp_directory_path

    def tearDown(self) -> None:
        session.project_base_path = self.original_project_base_path
        self.temp_directory_context.cleanup()

    @mock.patch('dandy.domain.tool.tool.run_subprocess')
    def test_run_command_executes_subprocess(self, mock_run_subprocess: mock.MagicMock) -> None:
        mock_run_subprocess.return_value = 'Exit code: 0\ncommand output'

        result = RunCommandTool().handle(command='ls -la')

        self.assertEqual(result, 'Exit code: 0\ncommand output')
        mock_run_subprocess.assert_called_once_with(
            command='ls -la',
            cwd=session.project_base_path,
            timeout_seconds=120,
            use_shell=True,
            stop_signal=stop_signal,
        )

    def test_action_output_strips_redundant_project_root_cd_variants(self) -> None:
        tool = RunCommandTool()
        project_root = self.temp_directory_path
        cases = [
            f'cd {project_root} && pytest -q',
            f'cd {project_root}/ && pytest -q',
            f'cd "{project_root}" && pytest -q',
            f"cd '{project_root}' && pytest -q",
            f'cd -- {project_root} && pytest -q',
            f'cd {project_root}; pytest -q',
            f'cd {project_root} ; pytest -q',
            'cd . && pytest -q',
            'cd ./ && pytest -q',
            f'  cd {project_root} && pytest -q',
        ]

        for command in cases:
            with self.subTest(command=command):
                self.assertEqual(tool.action_output(command=command), 'pytest -q')

    def test_action_output_strips_redundant_cd_with_spaces_in_project_path(self) -> None:
        spaced_project_root = self.temp_directory_path / 'my project'
        spaced_project_root.mkdir()
        session.project_base_path = spaced_project_root
        tool = RunCommandTool()
        escaped_path = str(spaced_project_root).replace(' ', r'\ ')

        for command in (
            f'cd "{spaced_project_root}" && ruff check',
            f"cd '{spaced_project_root}' && ruff check",
            f'cd {escaped_path} && ruff check',
        ):
            with self.subTest(command=command):
                self.assertEqual(tool.action_output(command=command), 'ruff check')

    def test_action_output_preserves_non_redundant_cd_and_standalone_cd(self) -> None:
        subdirectory = self.temp_directory_path / 'sub'
        subdirectory.mkdir()
        tool = RunCommandTool()
        cases = [
            'cd sub && pytest -q',
            f'cd {subdirectory} && pytest -q',
            'cd /tmp && pytest -q',
            f'cd {self.temp_directory_path}',
            f'cd {self.temp_directory_path} || echo failed',
            'pytest -q',
        ]

        for command in cases:
            with self.subTest(command=command):
                self.assertEqual(tool.action_output(command=command), command)

    def test_action_output_preserves_background_suffix_after_stripping_cd(self) -> None:
        tool = RunCommandTool()
        command = f'cd {self.temp_directory_path} && python -m http.server'

        self.assertEqual(
            tool.action_output(command=command, background=True),
            'python -m http.server (background)',
        )


class TestGitTools(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.temp_directory_path = Path(self.temp_directory_context.name)
        self.original_project_base_path = session.project_base_path
        session.project_base_path = self.temp_directory_path

    def tearDown(self) -> None:
        session.project_base_path = self.original_project_base_path
        self.temp_directory_context.cleanup()

    @mock.patch('dandy.domain.tool.tool.run_subprocess')
    def test_git_status_runs_short_status(self, mock_run_subprocess: mock.MagicMock) -> None:
        mock_run_subprocess.return_value = ' M file.py'

        result = GitStatusTool().handle()

        self.assertEqual(result, ' M file.py')
        kwargs = mock_run_subprocess.call_args.kwargs
        self.assertEqual(kwargs['command'][:1], ['git'])
        self.assertIn('core.fsmonitor=false', kwargs['command'])
        self.assertEqual(kwargs['command'][-2:], ['status', '--short'])
        self.assertEqual(kwargs['cwd'], session.project_base_path)
        self.assertEqual(kwargs['timeout_seconds'], 10)
        self.assertFalse(kwargs['use_shell'])
        self.assertIsNotNone(kwargs['stop_signal'])

    @mock.patch('dandy.domain.tool.tool.run_subprocess')
    def test_git_diff_whole_repository(self, mock_run_subprocess: mock.MagicMock) -> None:
        mock_run_subprocess.return_value = 'diff output'

        result = GitDiffTool().handle()

        self.assertEqual(result, 'diff output')
        kwargs = mock_run_subprocess.call_args.kwargs
        self.assertIn('core.fsmonitor=false', kwargs['command'])
        self.assertEqual(kwargs['command'][-3:], ['diff', '--no-ext-diff', '--no-textconv'])
        self.assertEqual(kwargs['cwd'], session.project_base_path)
        self.assertEqual(kwargs['timeout_seconds'], 10)
        self.assertFalse(kwargs['use_shell'])
        self.assertIsNotNone(kwargs['stop_signal'])

    @mock.patch('dandy.domain.tool.tool.run_subprocess')
    def test_git_diff_with_path(self, mock_run_subprocess: mock.MagicMock) -> None:
        Path(self.temp_directory_path, 'file.py').write_text('x = 1\n')

        GitDiffTool().handle(path='file.py')

        kwargs = mock_run_subprocess.call_args.kwargs
        self.assertEqual(
            kwargs['command'][-5:], ['diff', '--no-ext-diff', '--no-textconv', '--', 'file.py']
        )
        self.assertEqual(kwargs['cwd'], session.project_base_path)
        self.assertFalse(kwargs['use_shell'])

    @mock.patch('dandy.domain.tool.tool.run_subprocess')
    def test_git_diff_with_absolute_path_outside_project(
        self, mock_run_subprocess: mock.MagicMock
    ) -> None:
        outside_directory = TemporaryDirectory()
        self.addCleanup(outside_directory.cleanup)
        outside_file = Path(outside_directory.name, 'file.py')
        outside_file.write_text('x = 1\n')

        mock_run_subprocess.return_value = ''

        GitDiffTool().handle(path=str(outside_file))

        expected_path = str(outside_file.resolve())

        kwargs = mock_run_subprocess.call_args.kwargs
        self.assertEqual(
            kwargs['command'][-5:], ['diff', '--no-ext-diff', '--no-textconv', '--', expected_path]
        )

    @mock.patch('dandy.domain.tool.tool.run_subprocess')
    def test_git_log_default_history(self, mock_run_subprocess: mock.MagicMock) -> None:
        mock_run_subprocess.return_value = 'abc1234 some commit'

        result = GitLogTool().handle()

        self.assertEqual(result, 'abc1234 some commit')
        kwargs = mock_run_subprocess.call_args.kwargs
        self.assertIn('core.fsmonitor=false', kwargs['command'])
        self.assertEqual(kwargs['command'][-3:], ['log', '--oneline', '--max-count=25'])
        self.assertEqual(kwargs['cwd'], session.project_base_path)
        self.assertFalse(kwargs['use_shell'])

    @mock.patch('dandy.domain.tool.tool.run_subprocess')
    def test_git_log_with_filters(self, mock_run_subprocess: mock.MagicMock) -> None:
        mock_run_subprocess.return_value = ''

        GitLogTool().handle(limit=5, since='2026-11-01', path='dandy/shared')

        kwargs = mock_run_subprocess.call_args.kwargs
        self.assertEqual(
            kwargs['command'][-6:],
            ['log', '--oneline', '--max-count=5', '--since=2026-11-01', '--', 'dandy/shared'],
        )
        self.assertFalse(kwargs['use_shell'])

    @mock.patch('dandy.domain.tool.tool.run_subprocess')
    def test_git_log_limit_is_bounded(self, mock_run_subprocess: mock.MagicMock) -> None:
        GitLogTool().handle(limit=100000)

        command = mock_run_subprocess.call_args.kwargs['command']

        self.assertIn('--max-count=500', command)

    @mock.patch('dandy.domain.tool.tool.run_subprocess')
    def test_git_show_commit(self, mock_run_subprocess: mock.MagicMock) -> None:
        mock_run_subprocess.return_value = 'commit output'

        result = GitShowTool().handle(revision='HEAD~2')

        self.assertEqual(result, 'commit output')
        kwargs = mock_run_subprocess.call_args.kwargs
        self.assertIn('core.fsmonitor=false', kwargs['command'])
        self.assertEqual(
            kwargs['command'][-4:], ['show', '--no-ext-diff', '--no-textconv', 'HEAD~2']
        )

    @mock.patch('dandy.domain.tool.tool.run_subprocess')
    def test_git_show_file_at_revision(self, mock_run_subprocess: mock.MagicMock) -> None:
        mock_run_subprocess.return_value = 'file contents'

        GitShowTool().handle(revision='HEAD', file_path='dandy/shared/utils.py')

        kwargs = mock_run_subprocess.call_args.kwargs
        self.assertEqual(
            kwargs['command'][-4:],
            ['show', '--no-ext-diff', '--no-textconv', 'HEAD:dandy/shared/utils.py'],
        )

    def test_git_show_refuses_option_like_revision(self) -> None:
        result = GitShowTool().handle(revision='--help')

        self.assertIn('must be a commit-ish', result)


class TestClockTool(TestCase):
    def test_handle_returns_local_date_and_time(self) -> None:
        fixed_now = datetime(2026, 11, 13, 14, 35, 7, tzinfo=ZoneInfo('UTC'))

        with mock.patch(_CLOCK_DATETIME) as mock_datetime:
            mock_datetime.now.return_value = fixed_now

            result = ClockTool().handle()

        self.assertEqual(result, 'Friday, 2026-11-13 14:35:07 UTC')

    def test_handle_passes_requested_timezone(self) -> None:
        fixed_now = datetime(2026, 11, 13, 14, 35, 7, tzinfo=ZoneInfo('UTC'))

        def fake_now(tz: ZoneInfo | None = None) -> datetime:
            return fixed_now.astimezone(tz)

        with mock.patch(_CLOCK_DATETIME) as mock_datetime:
            mock_datetime.now.side_effect = fake_now

            result = ClockTool().handle(timezone='America/New_York')

        mock_datetime.now.assert_called_once_with(ZoneInfo('America/New_York'))
        self.assertEqual(result, 'Friday, 2026-11-13 09:35:07 EST')

    def test_handle_naive_local_time_is_reported_with_zone(self) -> None:
        # The naive datetime is the case under test: ClockTool localizes it.
        fixed_now = datetime(2026, 11, 13, 14, 35, 7)  # noqa: DTZ001

        with mock.patch(_CLOCK_DATETIME) as mock_datetime:
            mock_datetime.now.return_value = fixed_now

            result = ClockTool().handle()

        self.assertTrue(result.endswith(fixed_now.astimezone().tzname()))

    def test_handle_unknown_timezone_returns_error(self) -> None:
        result = ClockTool().handle(timezone='Not/AZone')

        self.assertIn('Error getting time', result)
        self.assertIn('Not/AZone', result)

    def test_clock_tool_is_part_of_agent_tools(self) -> None:
        self.assertIn(ClockTool, AGENT_TOOLS)


class TestToolActionLabelsAndOutputs(TestCase):
    def test_search_output_names_query_and_path(self) -> None:
        tool = SearchFilesTool()

        self.assertEqual(tool.action_label, 'Searching')
        self.assertEqual(tool.action_output(query='weather', path='src'), 'for "weather" in src')

    def test_search_output_defaults_to_project_root(self) -> None:
        self.assertEqual(SearchFilesTool().action_output(query='weather'), 'for "weather"')

    def test_run_command_output_names_the_command(self) -> None:
        tool = RunCommandTool()

        self.assertEqual(tool.action_label, 'Running')
        self.assertEqual(tool.action_output(command='pytest -q'), 'pytest -q')

    def test_git_labels_and_outputs_describe_the_action(self) -> None:
        self.assertEqual(GitStatusTool().action_label, 'Checking git status')
        self.assertEqual(GitStatusTool().action_output(), 'for the working tree')

        self.assertEqual(GitDiffTool().action_label, 'Showing git diff')
        self.assertIsNone(GitDiffTool().action_output())
        self.assertEqual(GitDiffTool().action_output(path='src/foo.py'), 'for src/foo.py')

    def test_clock_labels_and_outputs_describe_the_action(self) -> None:
        self.assertEqual(ClockTool().action_label, 'Getting current time')
        self.assertEqual(ClockTool().action_output(), 'system time')
        self.assertEqual(ClockTool().action_output(timezone='local'), 'system time')
        self.assertEqual(ClockTool().action_output(timezone='UTC'), 'in UTC')

    def test_can_mutate_state_flags_the_command_tool(self) -> None:
        self.assertTrue(RunCommandTool().can_mutate_state)
        self.assertFalse(GitStatusTool().can_mutate_state)
        self.assertFalse(GitDiffTool().can_mutate_state)
        self.assertFalse(ClockTool().can_mutate_state)

    def test_can_affect_system_flags_the_command_tool(self) -> None:
        self.assertTrue(RunCommandTool().can_affect_system)
        self.assertFalse(GitStatusTool().can_affect_system)
        self.assertFalse(GitDiffTool().can_affect_system)
        self.assertFalse(ClockTool().can_affect_system)
        self.assertFalse(WriteFileTool().can_affect_system)
        self.assertFalse(DeleteFileTool().can_affect_system)
