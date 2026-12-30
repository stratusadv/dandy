from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from dandy.application.agent.intelligence.tools import (
    CODE_EDITING_TOOLS,
    CreateDirectoryTool,
    DeleteFileTool,
    EditFileTool,
    ListDirectoryTool,
    ReadFileTool,
    SearchAndReplaceTool,
    WriteFileTool,
)
from dandy.application.agent.intelligence.tools.file.scan import walk_project_files
from dandy.application.agent.session import session
from dandy.shared.utils import OUTPUT_CHARACTER_LIMIT


class TestCodeEditingTools(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.temp_directory_path = Path(self.temp_directory_context.name)
        self.original_project_base_path = session.project_base_path
        session.project_base_path = self.temp_directory_path

    def tearDown(self) -> None:
        session.project_base_path = self.original_project_base_path
        self.temp_directory_context.cleanup()

    def test_code_editing_tools_listing(self):
        self.assertEqual(len(CODE_EDITING_TOOLS), 7)

        tool_names = {tool().name for tool in CODE_EDITING_TOOLS}

        self.assertEqual(
            tool_names,
            {
                'list_directory',
                'read_file',
                'write_file',
                'edit_file',
                'delete_file',
                'create_directory',
                'search_and_replace',
            },
        )

    def test_can_mutate_state_flags_mutating_tools(self) -> None:
        self.assertTrue(WriteFileTool().can_mutate_state)
        self.assertTrue(EditFileTool().can_mutate_state)
        self.assertTrue(DeleteFileTool().can_mutate_state)
        self.assertTrue(CreateDirectoryTool().can_mutate_state)
        self.assertFalse(ReadFileTool().can_mutate_state)
        self.assertFalse(ListDirectoryTool().can_mutate_state)

    def test_write_file_creates_parent_directories(self):
        result = WriteFileTool().handle(file_path='nested/dir/example.txt', content='hello world')

        self.assertTrue(result.startswith('Successfully wrote'))
        self.assertIn('1 line(s) (11 bytes)', result)
        self.assertTrue(Path(self.temp_directory_path, 'nested', 'dir', 'example.txt').is_file())

    def test_read_file_with_line_numbers(self):
        target_path = Path(self.temp_directory_path, 'example.txt')
        target_path.write_text('first line\nsecond line\nthird line\n')

        result = ReadFileTool().handle(file_path='example.txt')

        self.assertIn('1 | first line', result)
        self.assertIn('2 | second line', result)
        self.assertIn('3 | third line', result)

    def test_read_file_line_range(self):
        target_path = Path(self.temp_directory_path, 'example.txt')
        target_path.write_text('1\n2\n3\n4\n5\n')

        result = ReadFileTool().handle(file_path='example.txt', start_line=2, end_line=4)

        self.assertIn('2 | 2', result)
        self.assertIn('4 | 4', result)
        self.assertNotIn('1 | 1', result)
        self.assertNotIn('5 | 5', result)

    def test_read_file_missing_returns_error(self):
        result = ReadFileTool().handle(file_path='missing.txt')

        self.assertIn('does not exist', result)

    def test_read_file_handles_empty_zero_byte_file_cleanly(self) -> None:
        Path(self.temp_directory_path, 'empty.txt').write_text('')

        result = ReadFileTool().handle(file_path='empty.txt')

        self.assertIn('empty', result)
        self.assertNotIn('Error:', result)

    def test_read_file_caps_huge_single_line_and_skips_full_scan_for_huge_files(self) -> None:
        target_path = Path(self.temp_directory_path, 'minified.js')
        target_path.write_text('x' * (OUTPUT_CHARACTER_LIMIT * 3))

        result = ReadFileTool().handle(file_path='minified.js')
        self.assertLess(len(result), OUTPUT_CHARACTER_LIMIT + 200)
        self.assertIn('truncated', result)

        # Simulate a multi-GB file: count_lines and read must not scan past cap.
        small_path = Path(self.temp_directory_path, 'pretend_huge.log')
        small_path.write_text('line 1\n' * 500)
        fake_stat = mock.Mock(st_size=500 * 1024 * 1024)
        with (
            mock.patch.object(Path, 'stat', return_value=fake_stat),
            mock.patch.object(Path, 'is_file', return_value=True),
        ):
            counted = ReadFileTool().handle(file_path='pretend_huge.log', count_lines=True)
            self.assertIn('line count capped', counted)

            read_result = ReadFileTool().handle(file_path='pretend_huge.log')
            self.assertIn('1 | line 1', read_result)

    def test_read_file_caps_long_output(self) -> None:
        target_path = Path(self.temp_directory_path, 'big.txt')
        target_path.write_text('\n'.join(f'line number {i} with padding' for i in range(1, 3001)))

        result = ReadFileTool().handle(file_path='big.txt')

        self.assertLess(len(result), OUTPUT_CHARACTER_LIMIT + 200)
        self.assertIn('1 | line number 1 with padding', result)
        self.assertIn('... (truncated', result)
        self.assertIn('3000 lines', result)
        self.assertIn('start_line and end_line', result)
        self.assertNotIn('3000 |', result)

    def test_read_file_short_output_is_not_capped(self) -> None:
        target_path = Path(self.temp_directory_path, 'small.txt')
        target_path.write_text('one\ntwo\nthree\n')

        result = ReadFileTool().handle(file_path='small.txt')

        self.assertNotIn('truncated', result)
        self.assertIn('3 | three', result)

    def test_read_file_batch_has_per_file_headers(self) -> None:
        Path(self.temp_directory_path, 'a.txt').write_text('alpha\n')
        Path(self.temp_directory_path, 'b.txt').write_text('beta\ngamma\n')

        result = ReadFileTool().handle(file_paths='a.txt, b.txt')

        self.assertIn('--- a.txt ---', result)
        self.assertIn('--- b.txt ---', result)
        self.assertIn('1 | alpha', result)
        self.assertIn('2 | gamma', result)

    def test_read_file_batch_reports_missing_path_per_file(self) -> None:
        Path(self.temp_directory_path, 'a.txt').write_text('alpha\n')

        result = ReadFileTool().handle(file_paths='a.txt, gone.txt')

        self.assertIn('1 | alpha', result)
        self.assertIn('gone.txt" does not exist', result)

    def test_read_file_batch_of_one_behaves_like_single(self) -> None:
        Path(self.temp_directory_path, 'a.txt').write_text('alpha\n')

        self.assertEqual(
            ReadFileTool().handle(file_paths='a.txt'), ReadFileTool().handle(file_path='a.txt')
        )

    def test_read_file_count_lines_mode(self) -> None:
        Path(self.temp_directory_path, 'a.txt').write_text('one\ntwo\nthree\n')
        Path(self.temp_directory_path, 'b.txt').write_text('solo\n')

        result = ReadFileTool().handle(file_paths='a.txt,b.txt', count_lines=True)

        self.assertIn('a.txt: 3 lines', result)
        self.assertIn('b.txt: 1 lines', result)
        self.assertNotIn('| one', result)

    def test_read_file_requires_a_path(self) -> None:
        result = ReadFileTool().handle()

        self.assertIn('provide file_path or file_paths', result)

    def test_walk_project_files_works_when_root_lives_under_excluded_parent_name(self) -> None:
        workspace = self.temp_directory_path / '.venv' / 'my_project'
        (workspace / 'src').mkdir(parents=True)
        (workspace / 'src' / 'app.py').write_text('x = 1\n')
        (workspace / 'node_modules' / 'dep').mkdir(parents=True)
        (workspace / 'node_modules' / 'dep' / 'skip.js').write_text('y = 2\n')

        found = [path.name for path in walk_project_files(workspace)]

        self.assertEqual(found, ['app.py'])

    def test_search_and_replace_dry_run_changes_nothing(self) -> None:
        target = Path(self.temp_directory_path, 'code.py')
        target.write_text('OldName = 1\nuse OldName here\n')
        other = Path(self.temp_directory_path, 'notes.md')
        other.write_text('OldName mentioned once\n')

        result = SearchAndReplaceTool().handle(query='OldName', replacement='NewName')

        self.assertIn('Dry run', result)
        self.assertIn('code.py: 2', result)
        self.assertIn('notes.md: 1', result)
        self.assertIn('total: 3 occurrence(s) in 2 file(s)', result)
        self.assertIn('OldName', target.read_text())
        self.assertIn('OldName', other.read_text())

    def test_search_and_replace_apply_replaces_every_occurrence(self) -> None:
        target = Path(self.temp_directory_path, 'code.py')
        target.write_text('OldName = 1\nuse OldName here\n')

        result = SearchAndReplaceTool().handle(
            query='OldName', replacement='NewName', dry_run=False
        )

        self.assertIn('2 replaced', result)
        self.assertEqual(target.read_text(), 'NewName = 1\nuse NewName here\n')

    def test_search_and_replace_include_scopes_files(self) -> None:
        Path(self.temp_directory_path, 'code.py').write_text('OldName\n')
        Path(self.temp_directory_path, 'notes.md').write_text('OldName\n')

        result = SearchAndReplaceTool().handle(
            query='OldName', replacement='NewName', include='*.py', dry_run=False
        )

        self.assertIn('code.py', result)
        self.assertNotIn('notes.md', result)
        self.assertEqual(Path(self.temp_directory_path, 'code.py').read_text(), 'NewName\n')
        self.assertEqual(Path(self.temp_directory_path, 'notes.md').read_text(), 'OldName\n')

    def test_search_and_replace_skips_binary_files(self) -> None:
        Path(self.temp_directory_path, 'blob.bin').write_bytes(b'OldName\x00\x01')
        Path(self.temp_directory_path, 'text.py').write_text('OldName\n')

        result = SearchAndReplaceTool().handle(query='OldName', replacement='NewName')

        self.assertNotIn('blob.bin', result)
        self.assertIn('text.py: 1', result)

    def test_search_and_replace_no_occurrences(self) -> None:
        Path(self.temp_directory_path, 'a.py').write_text('nothing\n')

        result = SearchAndReplaceTool().handle(query='Absent', replacement='Whatever')

        self.assertIn('No occurrences', result)

    def test_search_and_replace_empty_query_is_refused(self) -> None:
        result = SearchAndReplaceTool().handle(query='', replacement='x')

        self.assertIn('must not be empty', result)

    def test_search_and_replace_preserves_trailing_newline(self) -> None:
        target = Path(self.temp_directory_path, 'a.py')
        target.write_text('OldName\n')

        SearchAndReplaceTool().handle(query='OldName', replacement='N', dry_run=False)

        self.assertEqual(target.read_text(), 'N\n')

    def test_edit_file_rejects_empty_old_string(self) -> None:
        target_path = Path(self.temp_directory_path, 'example.txt')
        target_path.write_text('foo bar')

        result = EditFileTool().handle(file_path='example.txt', old_string='', new_string='x')

        self.assertIn('old_string must not be empty', result)
        self.assertEqual(target_path.read_text(), 'foo bar')

    def test_edit_file_single_replacement(self):
        target_path = Path(self.temp_directory_path, 'example.txt')
        target_path.write_text('foo bar baz')

        result = EditFileTool().handle(file_path='example.txt', old_string='foo', new_string='qux')

        self.assertIn('1 replacement', result)
        self.assertIn('line 1', result)
        self.assertIn('"foo"', result)
        self.assertEqual(target_path.read_text(), 'qux bar baz')

    def test_edit_file_multiline_replacement_reports_line_range(self):
        target_path = Path(self.temp_directory_path, 'example.txt')
        target_path.write_text('alpha\none two\nthree\nomega\n')

        result = EditFileTool().handle(
            file_path='example.txt', old_string='one two\nthree', new_string='replaced'
        )

        self.assertIn('1 replacement', result)
        self.assertIn('lines 2-3', result)
        self.assertIn('"one two"', result)
        self.assertEqual(target_path.read_text(), 'alpha\nreplaced\nomega\n')

    def test_distinct_edits_to_one_file_return_distinct_results(self):
        target_path = Path(self.temp_directory_path, 'example.txt')
        target_path.write_text('alpha\nbeta\ngamma\n')

        first = EditFileTool().handle(file_path='example.txt', old_string='alpha', new_string='one')
        second = EditFileTool().handle(
            file_path='example.txt', old_string='gamma', new_string='three'
        )

        self.assertNotEqual(first, second)

    def test_repeated_noop_edit_returns_identical_result(self):
        target_path = Path(self.temp_directory_path, 'example.txt')
        target_path.write_text('foo bar')

        first = EditFileTool().handle(file_path='example.txt', old_string='foo', new_string='foo')
        second = EditFileTool().handle(file_path='example.txt', old_string='foo', new_string='foo')

        self.assertEqual(first, second)

    def test_edit_file_not_found_returns_error(self):
        target_path = Path(self.temp_directory_path, 'example.txt')
        target_path.write_text('foo bar')

        result = EditFileTool().handle(
            file_path='example.txt', old_string='missing', new_string='baz'
        )

        self.assertIn('was not found', result)
        self.assertEqual(target_path.read_text(), 'foo bar')

    def test_edit_file_ambiguous_without_replace_all_returns_error(self):
        target_path = Path(self.temp_directory_path, 'example.txt')
        target_path.write_text('foo foo foo')

        result = EditFileTool().handle(file_path='example.txt', old_string='foo', new_string='bar')

        self.assertIn('found 3 times', result)
        self.assertEqual(target_path.read_text(), 'foo foo foo')

    def test_edit_file_replace_all(self):
        target_path = Path(self.temp_directory_path, 'example.txt')
        target_path.write_text('foo foo foo')

        result = EditFileTool().handle(
            file_path='example.txt', old_string='foo', new_string='bar', replace_all=True
        )

        self.assertIn('3 replacement', result)
        self.assertIn('line 1', result)
        self.assertIn('"foo"', result)
        self.assertEqual(target_path.read_text(), 'bar bar bar')

    def test_edit_file_batch_applies_every_edit_in_order(self):
        target_path = Path(self.temp_directory_path, 'example.txt')
        target_path.write_text('alpha\nbeta\ngamma\n')

        result = EditFileTool().handle(
            file_path='example.txt',
            edits=[
                {'old_string': 'alpha', 'new_string': 'one'},
                {'old_string': 'gamma', 'new_string': 'three'},
            ],
        )

        self.assertIn('Applied 2 edits (2 replacements)', result)
        self.assertIn('edit 1: 1 replacement(s) (line 1: "alpha")', result)
        self.assertIn('edit 2: 1 replacement(s) (line 3: "gamma")', result)
        self.assertIn('file now 3 lines, 15 bytes', result)
        self.assertEqual(target_path.read_text(), 'one\nbeta\nthree\n')

    def test_edit_file_batch_sees_earlier_edits(self):
        target_path = Path(self.temp_directory_path, 'example.txt')
        target_path.write_text('count = 1\n')

        EditFileTool().handle(
            file_path='example.txt',
            edits=[
                {'old_string': 'count = 1', 'new_string': 'counter = 1'},
                {'old_string': 'counter = 1', 'new_string': 'counter = 2'},
            ],
        )

        self.assertEqual(target_path.read_text(), 'counter = 2\n')

    def test_edit_file_batch_reports_ambiguous_edit_without_writing(self):
        target_path = Path(self.temp_directory_path, 'example.txt')
        target_path.write_text('alpha\nbeta\nbeta\n')

        result = EditFileTool().handle(
            file_path='example.txt',
            edits=[
                {'old_string': 'alpha', 'new_string': 'one'},
                {'old_string': 'beta', 'new_string': 'two'},
            ],
        )

        self.assertIn('edit 2 of 2', result)
        self.assertIn('found 2 times', result)
        self.assertIn('left unchanged', result)
        self.assertEqual(target_path.read_text(), 'alpha\nbeta\nbeta\n')

    def test_edit_file_batch_replace_all_per_edit(self):
        target_path = Path(self.temp_directory_path, 'example.txt')
        target_path.write_text('foo foo bar\n')

        result = EditFileTool().handle(
            file_path='example.txt',
            edits=[{'old_string': 'foo', 'new_string': 'baz', 'replace_all': True}],
        )

        self.assertIn('2 replacement(s)', result)
        self.assertIn('line 1', result)
        self.assertEqual(target_path.read_text(), 'baz baz bar\n')

    def test_edit_file_batch_of_two_with_replace_all(self):
        target_path = Path(self.temp_directory_path, 'example.txt')
        target_path.write_text('foo foo bar\n')

        result = EditFileTool().handle(
            file_path='example.txt',
            edits=[
                {'old_string': 'foo', 'new_string': 'baz', 'replace_all': True},
                {'old_string': 'bar', 'new_string': 'qux'},
            ],
        )

        self.assertIn('Applied 2 edits (3 replacements)', result)
        self.assertEqual(target_path.read_text(), 'baz baz qux\n')

    def test_edit_file_batch_rejects_mixing_with_single_edit_arguments(self):
        target_path = Path(self.temp_directory_path, 'example.txt')
        target_path.write_text('alpha\n')

        result = EditFileTool().handle(
            file_path='example.txt',
            old_string='alpha',
            new_string='one',
            edits=[{'old_string': 'alpha', 'new_string': 'one'}],
        )

        self.assertIn('not both', result)
        self.assertEqual(target_path.read_text(), 'alpha\n')

    def test_edit_file_batch_with_no_single_edit_arguments_is_valid(self):
        target_path = Path(self.temp_directory_path, 'example.txt')
        target_path.write_text('alpha\n')

        result = EditFileTool().handle(
            file_path='example.txt', edits=[{'old_string': 'alpha', 'new_string': 'one'}]
        )

        self.assertIn('Applied', result)
        self.assertEqual(target_path.read_text(), 'one\n')

    def test_edit_file_batch_schema_lets_replace_all_default(self):
        schema = EditFileTool().to_function_dict()['function']['parameters']

        edit_schema = schema['$defs']['FileEdit']

        self.assertEqual(edit_schema['required'], ['old_string', 'new_string'])
        self.assertIn('replace_all', edit_schema['properties'])
        self.assertNotIn('edits', schema['required'])
        self.assertEqual(schema['required'], ['file_path'])

    def test_edit_file_batch_action_output_names_the_edit_count(self):
        self.assertEqual(
            EditFileTool().action_output(file_path='a.txt', edits=[{}, {}, {}]), 'a.txt (3 edits)'
        )

    def test_delete_file(self):
        target_path = Path(self.temp_directory_path, 'example.txt')
        target_path.write_text('delete me')

        result = DeleteFileTool().handle(file_path='example.txt')

        self.assertIn('Deleted', result)
        self.assertFalse(target_path.exists())

    def test_create_directory(self):
        result = CreateDirectoryTool().handle(directory_path='nested/dir')

        self.assertIn('Created', result)
        self.assertTrue(Path(self.temp_directory_path, 'nested', 'dir').is_dir())

    def test_list_directory(self):
        Path(self.temp_directory_path, 'first.txt').write_text('a')
        Path(self.temp_directory_path, 'nested').mkdir()
        Path(self.temp_directory_path, 'nested', 'second.txt').write_text('b')

        result = ListDirectoryTool().handle(path='', recursive=True)

        self.assertIn('first.txt', result)
        self.assertIn('nested/second.txt', result)

    def test_list_directory_caps_long_output(self) -> None:
        for index in range(900):
            Path(self.temp_directory_path, f'file_number_{index:04d}_with_padding.txt').write_text(
                'x'
            )

        result = ListDirectoryTool().handle(path='')

        self.assertLess(len(result), OUTPUT_CHARACTER_LIMIT + 200)
        self.assertIn('... (truncated)', result)

    def test_absolute_path_outside_project_is_allowed(self):
        outside_directory = TemporaryDirectory()
        self.addCleanup(outside_directory.cleanup)
        outside_file = Path(outside_directory.name, 'outside.txt')

        result = WriteFileTool().handle(file_path=str(outside_file), content='written outside')

        self.assertTrue(result.startswith('Successfully wrote'))
        self.assertEqual(outside_file.read_text(), 'written outside')

    def test_file_tools_provide_action_labels_and_outputs(self):
        labels = [
            ReadFileTool().action_label,
            WriteFileTool().action_label,
            EditFileTool().action_label,
            DeleteFileTool().action_label,
            CreateDirectoryTool().action_label,
            ListDirectoryTool().action_label,
        ]

        for label in labels:
            self.assertIsInstance(label, str)
            self.assertTrue(label)

        self.assertEqual(ReadFileTool().action_label, 'Viewing')
        self.assertEqual(ReadFileTool().action_output(file_path='a.txt'), 'a.txt')
        self.assertEqual(
            ReadFileTool().action_output(file_path='a.txt', start_line=5, end_line=10),
            'a.txt lines 5-10',
        )
        self.assertEqual(WriteFileTool().action_label, 'Writing')
        self.assertEqual(WriteFileTool().action_output(file_path='b.txt'), 'b.txt')
        self.assertEqual(EditFileTool().action_label, 'Editing')
        self.assertEqual(
            EditFileTool().action_output(file_path='c.txt', replace_all=True), 'c.txt everywhere'
        )
        self.assertEqual(DeleteFileTool().action_label, 'Deleting')
        self.assertEqual(DeleteFileTool().action_output(file_path='d.txt'), 'd.txt')
        self.assertEqual(CreateDirectoryTool().action_label, 'Creating directory')
        self.assertEqual(CreateDirectoryTool().action_output(directory_path='e'), 'e')
        self.assertEqual(ListDirectoryTool().action_label, 'Listing')
        self.assertEqual(
            ListDirectoryTool().action_output(path='f', recursive=True), 'f recursively'
        )
