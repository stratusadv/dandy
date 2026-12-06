import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from unittest import TestCase, mock

from dandy.application.agent.exceptions import AgentExternalError, AgentUsageError
from dandy.application.agent.intel import AgentSession, SessionRecord
from dandy.application.agent.session_store import SessionStore
from dandy.domain.message.history import MessageHistory
from dandy.shared.files import write_to_file


def _make_session(request_text: str = 'Fix the login bug.') -> AgentSession:
    history = MessageHistory()
    history.add_message(role='system', text='You are helpful.')
    history.add_message(role='user', text=request_text)

    return AgentSession(messages=list(history.messages), last_request=request_text)


class TestSessionStore(TestCase):
    def setUp(self) -> None:
        self._temp_dir = tempfile.TemporaryDirectory()
        self.store = SessionStore(Path(self._temp_dir.name) / 'sessions')

    def tearDown(self) -> None:
        self._temp_dir.cleanup()

    def test_for_project_paths_sessions_under_project_dandy_dir(self) -> None:
        store = SessionStore.for_project(Path('/some/project'))

        self.assertEqual(store.sessions_path, Path('/some/project/.dandy/agent/sessions'))

    def test_save_and_load_round_trip(self) -> None:
        self.store.save('one', _make_session())

        session = self.store.load('one')

        self.assertEqual(session.last_request, 'Fix the login bug.')
        self.assertEqual([message.role for message in session.messages], ['system', 'user'])

    def test_save_keeps_created_at_and_bumps_updated_at(self) -> None:
        original_created_at = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
        existing = SessionRecord(
            name='one',
            created_at=original_created_at,
            updated_at=original_created_at,
            session=_make_session(),
        )
        write_to_file(self.store._record_path('one'), existing.model_dump_json())

        with mock.patch.object(
            SessionRecord, 'model_validate_json', wraps=SessionRecord.model_validate_json
        ) as spy_validate:
            record = self.store.save('one', _make_session('Second request.'))

        self.assertEqual(spy_validate.call_count, 0)
        self.assertEqual(record.created_at, original_created_at)
        self.assertGreater(record.updated_at, original_created_at)
        self.assertEqual(self.store.load('one').last_request, 'Second request.')

    def test_list_sessions_uses_stat_cache_and_prunes_deleted_files(self) -> None:
        self._write_record('one', updated_at=datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC))
        self._write_record('two', updated_at=datetime(2026, 1, 2, 0, 0, 0, tzinfo=UTC))

        first = self.store.list_sessions()
        self.assertEqual([record.name for record in first], ['two', 'one'])

        with mock.patch.object(
            SessionRecord, 'model_validate_json', wraps=SessionRecord.model_validate_json
        ) as spy_validate:
            second = self.store.list_sessions()

        self.assertEqual([record.name for record in second], ['two', 'one'])
        self.assertEqual(spy_validate.call_count, 0)

        self.store._record_path('one').unlink()
        third = self.store.list_sessions()
        self.assertEqual([record.name for record in third], ['two'])
        self.assertNotIn(self.store._record_path('one'), self.store._record_cache)

    def test_list_sessions_returns_isolated_copies_and_detects_inode_replacement(self) -> None:
        ts = datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC)
        first_record = SessionRecord(
            name='one', created_at=ts, updated_at=ts, session=_make_session('AAAA request.')
        )
        record_path = self.store._record_path('one')
        write_to_file(record_path, first_record.model_dump_json())

        listed = self.store.list_sessions()
        listed[0].session.last_request = 'MUTATED'
        self.assertEqual(self.store.list_sessions()[0].session.last_request, 'AAAA request.')

        orig_stat = record_path.stat()
        replacement_record = SessionRecord(
            name='one', created_at=ts, updated_at=ts, session=_make_session('BBBB request.')
        )
        temp_path = record_path.with_name('one.json.replacement')
        write_to_file(temp_path, replacement_record.model_dump_json())
        os.utime(temp_path, ns=(orig_stat.st_atime_ns, orig_stat.st_mtime_ns))
        temp_path.replace(record_path)

        reloaded = self.store.list_sessions()
        self.assertEqual(reloaded[0].session.last_request, 'BBBB request.')

    def test_save_leaves_no_temporary_file_behind(self) -> None:
        self.store.save('one', _make_session())

        self.assertEqual([path.name for path in self.store.sessions_path.iterdir()], ['one.json'])

    def test_save_uses_unique_temp_filenames(self) -> None:
        observed_paths: list[Path] = []
        original_write = write_to_file

        def spy_write(file_path: Path | str, content: str) -> None:
            observed_paths.append(Path(file_path))
            original_write(file_path, content)

        with mock.patch(
            'dandy.application.agent.session_store.write_to_file', side_effect=spy_write
        ):
            self.store.save('one', _make_session('First'))
            self.store.save('one', _make_session('Second'))

        self.assertEqual(len(observed_paths), 2)
        self.assertNotEqual(observed_paths[0], observed_paths[1])
        self.assertTrue(all(p.suffix == '.tmp' for p in observed_paths))

    def test_failed_write_keeps_the_previous_record_intact(self) -> None:
        self.store.save('one', _make_session())

        with (
            mock.patch(
                'dandy.application.agent.session_store.write_to_file',
                side_effect=OSError('disk full'),
            ),
            self.assertRaises(OSError),
        ):
            self.store.save('one', _make_session('Second request.'))

        self.assertEqual(self.store.load('one').last_request, 'Fix the login bug.')
        self.assertEqual([path.name for path in self.store.sessions_path.iterdir()], ['one.json'])

    def test_load_unknown_session_lists_available(self) -> None:
        self.store.save('one', _make_session())

        with self.assertRaises(AgentExternalError) as context:
            self.store.load('missing')

        self.assertIn('one', str(context.exception))

    def test_delete_removes_session_file(self) -> None:
        self.store.save('one', _make_session())

        self.store.delete('one')

        self.assertFalse(self.store._record_path('one').is_file())

    def test_delete_unknown_session_lists_available(self) -> None:
        self.store.save('one', _make_session())

        with self.assertRaises(AgentExternalError) as context:
            self.store.delete('missing')

        self.assertIn('one', str(context.exception))

    def test_latest_returns_most_recently_updated_name(self) -> None:
        self._write_record('older', updated_at=datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC))
        self._write_record('newer', updated_at=datetime(2026, 1, 2, 0, 0, 0, tzinfo=UTC))

        self.assertEqual(self.store.latest(), 'newer')

    def test_latest_is_none_when_empty(self) -> None:
        self.assertIsNone(self.store.latest())

    def test_list_sessions_is_newest_first_and_skips_corrupted_files(self) -> None:
        self._write_record('older', updated_at=datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC))
        self._write_record('newer', updated_at=datetime(2026, 1, 2, 0, 0, 0, tzinfo=UTC))
        write_to_file(self.store.sessions_path / 'broken.json', 'not json at all')

        names = [record.name for record in self.store.list_sessions()]

        self.assertEqual(names, ['newer', 'older'])

    def test_non_utf8_session_file_is_skipped_in_list_and_raises_external_error_on_load(
        self,
    ) -> None:
        self._write_record('valid', updated_at=datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC))
        corrupt_path = self.store.sessions_path / 'corrupt.json'
        corrupt_path.write_bytes(b'\xff\xfe\x80\x81')

        names = [record.name for record in self.store.list_sessions()]
        self.assertEqual(names, ['valid'])

        with self.assertRaises(AgentExternalError):
            self.store.load('corrupt')

    def test_resolve_selection_empty_means_latest(self) -> None:
        self._write_record('one', updated_at=datetime(2026, 1, 2, 0, 0, 0, tzinfo=UTC))

        self.assertIsNone(self.store.resolve_selection(''))
        self.assertIsNone(self.store.resolve_selection('   '))

    def test_resolve_selection_number_picks_most_recent_first(self) -> None:
        self._write_record('oldest', updated_at=datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC))
        self._write_record('middle', updated_at=datetime(2026, 1, 2, 0, 0, 0, tzinfo=UTC))
        self._write_record('newest', updated_at=datetime(2026, 1, 3, 0, 0, 0, tzinfo=UTC))

        self.assertEqual(self.store.resolve_selection('1'), 'newest')
        self.assertEqual(self.store.resolve_selection('2'), 'middle')
        self.assertEqual(self.store.resolve_selection('3'), 'oldest')

    def test_resolve_selection_unknown_number_lists_available(self) -> None:
        self._write_record('oldest', updated_at=datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC))
        self._write_record('newest', updated_at=datetime(2026, 1, 2, 0, 0, 0, tzinfo=UTC))

        for selection in ('0', '3', '99'):
            with self.assertRaises(AgentExternalError) as context:
                self.store.resolve_selection(selection)

            message = str(context.exception)
            self.assertIn(selection, message)
            self.assertIn('oldest', message)
            self.assertIn('newest', message)

    def test_resolve_selection_zero_is_not_a_row(self) -> None:
        self._write_record('0', updated_at=datetime(2026, 1, 2, 0, 0, 0, tzinfo=UTC))

        with self.assertRaises(AgentExternalError):
            self.store.resolve_selection('0')

    def test_display_name_strips_leading_date_prefix_and_title_cases(self) -> None:
        self.assertEqual(SessionStore.display_name('2026-11-02-10-00-fix-auth'), 'Fix Auth')
        self.assertEqual(SessionStore.display_name('2026-11-02-fix-auth'), 'Fix Auth')
        self.assertEqual(SessionStore.display_name('custom-name'), 'Custom Name')
        self.assertEqual(SessionStore.display_name('2026-11-02-10-00'), '2026 11 02 10 00')

    def test_resolve_selection_falls_back_to_exact_or_display_name(self) -> None:
        self._write_record('one', updated_at=datetime(2026, 1, 2, 0, 0, 0, tzinfo=UTC))
        self._write_record(
            '2026-11-02-10-00-fix-auth', updated_at=datetime(2026, 1, 3, 0, 0, 0, tzinfo=UTC)
        )

        self.assertEqual(self.store.resolve_selection('one'), 'one')
        self.assertEqual(self.store.resolve_selection('fix-auth'), '2026-11-02-10-00-fix-auth')
        self.assertEqual(self.store.resolve_selection('Fix Auth'), '2026-11-02-10-00-fix-auth')

    def test_resolve_selection_unknown_name_lists_available(self) -> None:
        self._write_record('one', updated_at=datetime(2026, 1, 2, 0, 0, 0, tzinfo=UTC))

        with self.assertRaises(AgentExternalError) as context:
            self.store.resolve_selection('missing')

        self.assertIn('missing', str(context.exception))
        self.assertIn('one', str(context.exception))

    def test_new_name_slugifies_request_text(self) -> None:
        name = self.store.new_name('Fix the Login, Bug!')

        self.assertEqual(name, f'{datetime.now(UTC).strftime("%Y-%m-%d-%H-%M")}-fix-the-login-bug')

    def test_new_name_keeps_ten_word_titles_and_clips_on_word_boundary(self) -> None:
        ten_word_title = 'Add Dependency Free Syntax Highlighting For Fenced Code Blocks In Cli'
        name = self.store.new_name(ten_word_title)

        self.assertTrue(
            name.endswith('-add-dependency-free-syntax-highlighting-for-fenced-code-blocks-in-cli')
        )
        self.assertEqual(SessionStore.display_name(name), ten_word_title)

        very_long = ' '.join(['configuration'] * 12)
        clipped = SessionStore.display_name(self.store.new_name(very_long))

        self.assertLessEqual(len(clipped), 100)
        self.assertTrue(clipped.endswith('Configuration'))

    def test_new_name_falls_back_for_empty_slug(self) -> None:
        name = self.store.new_name('!!!')

        self.assertEqual(name, f'{datetime.now(UTC).strftime("%Y-%m-%d-%H-%M")}-session')

    def test_new_name_avoids_collisions(self) -> None:
        base_name = self.store.new_name('Fix the login bug.')
        self.store.save(base_name, _make_session())

        second_name = self.store.new_name('Fix the login bug.')

        self.assertEqual(second_name, f'{base_name}-2')

    def test_save_rejects_path_traversal_names(self) -> None:
        for bad_name in ('', '.', '..', 'a/b', '../evil', '/abs/path'):
            with self.assertRaises(AgentUsageError):
                self.store.save(bad_name, _make_session())

    def test_load_and_delete_reject_path_traversal_names(self) -> None:
        outside = Path(self._temp_dir.name) / 'outside.json'
        write_to_file(outside, '{}')

        for bad_name in ('', '.', '..', 'a/b', '../outside', '/etc/passwd', 'a\\b'):
            with self.assertRaises(AgentUsageError):
                self.store.load(bad_name)
            with self.assertRaises(AgentUsageError):
                self.store.delete(bad_name)
            with self.assertRaises(AgentUsageError):
                self.store._load_record(bad_name)

        self.assertTrue(outside.is_file())

    def _write_record(self, name: str, updated_at: datetime) -> None:
        record = SessionRecord(
            name=name, created_at=updated_at, updated_at=updated_at, session=_make_session()
        )
        write_to_file(self.store._record_path(name), record.model_dump_json())

    def test_record_cache_stays_bounded_as_sessions_accumulate(self) -> None:
        from dandy.application.agent.session_store import SESSION_RECORD_CACHE_LIMIT

        for index in range(SESSION_RECORD_CACHE_LIMIT + 5):
            self._write_record(
                f'session-{index}', updated_at=datetime(2026, 1, 1, 0, 0, index, tzinfo=UTC)
            )

        records = self.store.list_sessions()

        self.assertEqual(len(records), SESSION_RECORD_CACHE_LIMIT + 5)
        self.assertLessEqual(len(self.store._record_cache), SESSION_RECORD_CACHE_LIMIT)
        self.assertEqual(records[0].name, f'session-{SESSION_RECORD_CACHE_LIMIT + 4}')
