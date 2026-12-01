from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from dandy.interfaces.cli.tui.input_history import INPUT_HISTORY_ENTRY_LIMIT, InputHistory


class TestInputHistory(TestCase):
    def setUp(self) -> None:
        self.history = InputHistory()

    def test_an_empty_history_records_nothing(self) -> None:
        self.assertIsNone(self.history.previous('draft'))
        self.assertIsNone(self.history.next())

    def test_previous_walks_from_the_newest_entry_back(self) -> None:
        self.history.push('first')
        self.history.push('second')

        self.assertEqual(self.history.previous(''), 'second')
        self.assertEqual(self.history.previous('second'), 'first')

    def test_next_walks_back_down_to_the_newest_entry(self) -> None:
        self.history.push('first')
        self.history.push('second')
        self.history.previous('')
        self.history.previous('second')

        self.assertEqual(self.history.next(), 'second')

    def test_the_walk_bottoms_out_below_the_newest_entry(self) -> None:
        self.history.push('only')
        self.assertEqual(self.history.previous(''), 'only')

        self.assertEqual(self.history.next(), '')
        self.assertIsNone(self.history.next())

    def test_the_draft_is_restored_when_the_walk_comes_back_down(self) -> None:
        self.history.push('older')

        self.assertEqual(self.history.previous('my draft'), 'older')
        self.assertEqual(self.history.next(), 'my draft')

    def test_walking_past_the_oldest_entry_keeps_it_on_screen(self) -> None:
        self.history.push('oldest')

        self.assertEqual(self.history.previous(''), 'oldest')
        self.assertIsNone(self.history.previous('oldest'))

    def test_blank_inputs_are_never_recorded(self) -> None:
        self.history.push('   ')

        self.assertEqual(self.history.entries, [])

    def test_a_repeated_entry_is_recorded_once(self) -> None:
        self.history.push('same')
        self.history.push('same')

        self.assertEqual(self.history.entries, ['same'])

    def test_pushing_resets_an_in_progress_walk(self) -> None:
        self.history.push('first')
        self.history.push('second')
        self.history.previous('')
        self.history.push('third')

        self.assertEqual(self.history.previous(''), 'third')


class TestInputHistoryStorage(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.addCleanup(self.temp_directory_context.cleanup)
        self.storage_path = Path(self.temp_directory_context.name) / 'input_history.json'

    def test_pushed_entries_survive_a_fresh_history_on_the_same_file(self) -> None:
        history = InputHistory()
        history.attach_storage(self.storage_path)
        history.push('first')
        history.push('second')

        restored = InputHistory()
        restored.attach_storage(self.storage_path)

        self.assertEqual(restored.entries, ['first', 'second'])
        self.assertEqual(restored.previous(''), 'second')
        self.assertEqual(restored.previous('second'), 'first')

    def test_a_push_after_reload_appends_to_the_saved_list(self) -> None:
        history = InputHistory()
        history.attach_storage(self.storage_path)
        history.push('first')

        restored = InputHistory()
        restored.attach_storage(self.storage_path)
        restored.push('second')

        again = InputHistory()
        again.attach_storage(self.storage_path)

        self.assertEqual(again.entries, ['first', 'second'])

    def test_the_saved_list_is_capped_at_the_entry_limit(self) -> None:
        history = InputHistory()
        history.attach_storage(self.storage_path)

        for index in range(INPUT_HISTORY_ENTRY_LIMIT + 5):
            history.push(f'entry {index}')

        restored = InputHistory()
        restored.attach_storage(self.storage_path)

        self.assertEqual(len(restored.entries), INPUT_HISTORY_ENTRY_LIMIT)
        self.assertEqual(restored.entries[0], 'entry 5')
        self.assertEqual(restored.entries[-1], f'entry {INPUT_HISTORY_ENTRY_LIMIT + 4}')

    def test_a_missing_file_starts_empty_and_the_first_push_creates_it(self) -> None:
        history = InputHistory()
        history.attach_storage(self.storage_path)

        self.assertEqual(history.entries, [])

        history.push('first')

        self.assertTrue(self.storage_path.exists())

    def test_a_broken_file_never_raises_and_starts_empty(self) -> None:
        self.storage_path.write_text('not json at all', encoding='utf-8')

        history = InputHistory()
        history.attach_storage(self.storage_path)

        self.assertEqual(history.entries, [])

    def test_non_list_and_non_string_payloads_are_ignored(self) -> None:
        self.storage_path.write_text('{"entries": ["first"]}', encoding='utf-8')

        history = InputHistory()
        history.attach_storage(self.storage_path)

        self.assertEqual(history.entries, [])

        self.storage_path.write_text('["first", 42, "", "  ", "second"]', encoding='utf-8')
        history.attach_storage(self.storage_path)

        self.assertEqual(history.entries, ['first', 'second'])

    def test_an_unwritable_location_never_raises(self) -> None:
        blocker = Path(self.temp_directory_context.name) / 'blocker'
        blocker.write_text('a file, not a directory', encoding='utf-8')

        history = InputHistory()
        history.attach_storage(blocker / 'input_history.json')
        history.push('first')

        self.assertEqual(history.entries, ['first'])
