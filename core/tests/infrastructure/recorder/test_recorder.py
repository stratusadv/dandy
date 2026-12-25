import json
import tempfile
from pathlib import Path
from unittest import TestCase, mock

from dandy.application.bot.bot import Bot
from dandy.domain.intel.intel import BaseIntel
from dandy.domain.message.history import MessageHistory
from dandy.domain.request.request import LlmRequestBody
from dandy.infrastructure.recorder.decorators import (
    recorder_to_html_file,
    recorder_to_json_file,
    recorder_to_markdown_file,
)
from dandy.infrastructure.recorder.diligence_events import recorder_add_llm_diligence_event
from dandy.infrastructure.recorder.events import Event, EventAttribute, EventType
from dandy.infrastructure.recorder.store import EventStore
from dandy.infrastructure.recorder.exceptions import RecorderUsageError
from dandy.infrastructure.recorder.flight import arm_flight_recording, save_flight_recording
from dandy.infrastructure.recorder.llm_events import recorder_add_llm_request_event
from dandy.infrastructure.recorder.recorder import Recorder
from dandy.shared.constants import RECORDING_POSTFIX_NAME
from tests.consts import live_llm_test

RENDERER_AND_EXTENSIONS = (('html', '.html'), ('json', '.json'), ('markdown', '.md'))

RECORDING_NAME = 'test_recorder'

RECORDING_OUTPUT_FILE_PATH = Path(
    Recorder.get_default_recording_path(), f'{RECORDING_NAME}{RECORDING_POSTFIX_NAME}'
)


def get_capital_intel(country: str) -> BaseIntel:
    capital_city_intel = Bot().llm.prompt_to_intel(
        prompt=f'Please tell me just the name only of the city that is the capital of {country}?'
    )

    return Bot().llm.prompt_to_intel(
        prompt=f'Please describe the following city: {capital_city_intel.text}'
    )


class TestRecorder(TestCase):
    @classmethod
    def setUpClass(cls):
        for _, extension in RENDERER_AND_EXTENSIONS:
            if Path(RECORDING_OUTPUT_FILE_PATH.with_suffix(extension)).is_file():
                Path(RECORDING_OUTPUT_FILE_PATH.with_suffix(extension)).unlink()

    @live_llm_test
    def test_recorder(self):

        Recorder.start_recording(RECORDING_NAME)

        _ = get_capital_intel('Canada')

        Recorder.stop_recording(RECORDING_NAME)

        self.assertNotEqual(Recorder.to_html_str(RECORDING_NAME), '')

    @live_llm_test
    def test_record_to_html_file_decorator(self):
        @recorder_to_html_file(RECORDING_NAME)
        def html_function():
            _ = get_capital_intel('Canada')

        html_function()

        with open(RECORDING_OUTPUT_FILE_PATH.with_suffix('.html'), 'r') as f:
            self.assertNotEqual(f.read(), '')

    @live_llm_test
    def test_record_to_json_file_decorator(self):
        @recorder_to_json_file(RECORDING_NAME)
        def json_function():
            _ = get_capital_intel('Canada')

        json_function()

        with open(RECORDING_OUTPUT_FILE_PATH.with_suffix('.json'), 'r') as f:
            self.assertNotEqual(f.read(), '')

    @live_llm_test
    def test_record_to_md_file_decorator(self):
        @recorder_to_markdown_file(RECORDING_NAME)
        def markdown_function():
            _ = get_capital_intel('Canada')

        markdown_function()

        with open(RECORDING_OUTPUT_FILE_PATH.with_suffix('.md'), 'r') as f:
            self.assertNotEqual(f.read(), '')

    def test_no_event_recording(self):
        Recorder.start_recording(RECORDING_NAME)
        Recorder.stop_recording(RECORDING_NAME)

        self.assertNotEqual(Recorder.to_html_str(RECORDING_NAME), '')

    @live_llm_test
    def test_recording_to_str(self):
        Recorder.start_recording(RECORDING_NAME)

        _ = get_capital_intel('Canada')

        Recorder.stop_recording(RECORDING_NAME)

        for renderer, _ in RENDERER_AND_EXTENSIONS:
            render_method = getattr(Recorder, f'to_{renderer}_str')
            self.assertNotEqual(render_method(RECORDING_NAME), '')
            self.assertIsNotNone(render_method(RECORDING_NAME))

    @live_llm_test
    def test_recorder_to_file_with_emoji(self):
        Recorder.start_recording(RECORDING_NAME)

        _ = Bot().llm.prompt_to_intel(
            # This another prompt that seems to freeze the LLM indefinitely !!!
            # prompt='How many countries are in the 🌎? please respond with emojis!',
            prompt='How many countries are in the 🌎? please respond with numbers and emojis!'
        )

        Recorder.stop_recording(RECORDING_NAME)

        for renderer, extension in RENDERER_AND_EXTENSIONS:
            render_method = getattr(Recorder, f'to_{renderer}_file')

            render_method(RECORDING_NAME, Recorder.get_default_recording_path())

            with open(
                RECORDING_OUTPUT_FILE_PATH.with_suffix(extension), 'r', encoding='utf-8'
            ) as f:
                self.assertNotEqual(f.read(), '')

    def test_invalid_recorder_name_throws_critical_exception(self):
        Recorder.start_recording(RECORDING_NAME)
        Recorder.stop_recording(RECORDING_NAME)

        Recorder.check_recording_is_valid(RECORDING_NAME)

        invalid_recorder_name = f'invalid_{RECORDING_NAME}'

        with self.assertRaises(RecorderUsageError):
            Recorder.check_recording_is_valid(invalid_recorder_name)


class TestRecorderHermetic(TestCase):
    def setUp(self) -> None:
        self.recording_name = 'hermetic_recording'

    def tearDown(self) -> None:
        Recorder.delete_recording(self.recording_name, missing_ok=True)

    def make_event(
        self, event_id: str, event_type: EventType = EventType.SUCCESS, token_usage: int = 0
    ) -> Event:
        return Event(
            id=event_id,
            object_name='HermeticBot',
            callable_name='process',
            type=event_type,
            token_usage=token_usage,
        )

    def test_start_stop_recording_collects_events(self) -> None:
        Recorder.start_recording(self.recording_name)
        Recorder.add_event(self.make_event('evt-1'))
        Recorder.add_event(self.make_event('evt-2', EventType.FAILURE, token_usage=7))
        Recorder.stop_recording(self.recording_name)

        recording = Recorder.get_recording(self.recording_name)
        self.assertFalse(recording.is_running)
        self.assertEqual(recording.event_count, 2)
        self.assertEqual(recording.token_usage, 7)

        self.assertIn('HermeticBot', Recorder.to_html_str(self.recording_name))

        json_payload = json.loads(Recorder.to_json_str(self.recording_name))
        self.assertEqual(json_payload['event_count'], 2)
        self.assertEqual(len(json_payload['event_store']['events']), 2)

        self.assertIn('HermeticBot', Recorder.to_markdown_str(self.recording_name))

    def test_add_event_is_no_op_when_nothing_running(self) -> None:
        Recorder.add_event(self.make_event('evt-solo'))

        if self.recording_name in Recorder.recordings:
            self.assertEqual(Recorder.get_recording(self.recording_name).event_store.event_count, 0)

    def test_diligence_event_builder_records_event(self) -> None:
        Recorder.start_recording(self.recording_name)

        recorder_add_llm_diligence_event(
            event_id='evt-diligence',
            diligence_name='StopWordRemoval',
            event_attributes=[EventAttribute(key='removed', value=3)],
        )

        Recorder.stop_recording(self.recording_name)

        recording = Recorder.get_recording(self.recording_name)
        self.assertEqual(recording.event_count, 1)

        event = recording.event_store.events[0]
        self.assertEqual(event.id, 'evt-diligence')
        self.assertEqual(event.object_name, 'LLM Diligence')
        self.assertEqual(event.callable_name, 'StopWordRemoval')
        self.assertEqual(event.type, EventType.OTHER)
        self.assertEqual(event.attributes[0].key, 'removed')
        self.assertEqual(event.attributes[0].value, 3)

    def test_is_recording_reflects_running_recordings(self) -> None:
        Recorder.start_recording(self.recording_name)

        self.assertTrue(Recorder.is_recording())

        Recorder.stop_recording(self.recording_name)
        self.assertFalse(Recorder.get_recording(self.recording_name).is_running)

    def test_check_recording_is_valid_missing_raises(self) -> None:
        with self.assertRaises(RecorderUsageError) as context:
            Recorder.check_recording_is_valid('never_started_recording')

        self.assertIn('does not exist', str(context.exception))

    def test_check_recording_is_valid_missing_lists_existing_choices(self) -> None:
        Recorder.start_recording(RECORDING_NAME)
        self.addCleanup(Recorder.delete_all_recordings)

        with self.assertRaises(RecorderUsageError) as context:
            Recorder.check_recording_is_valid('never_started_recording')

        self.assertIn('Choices are [', str(context.exception))
        self.assertIn(RECORDING_NAME, str(context.exception))

    def test_delete_recording_removes_it(self) -> None:
        Recorder.start_recording(self.recording_name)

        Recorder.delete_recording(self.recording_name)

        with self.assertRaises(RecorderUsageError):
            Recorder.check_recording_is_valid(self.recording_name)

    def test_stop_recording_missing_raises(self) -> None:
        with self.assertRaises(RecorderUsageError):
            Recorder.stop_recording('never_started_recording')

    def test_invalid_renderer_raises(self) -> None:
        Recorder.start_recording(self.recording_name)

        with self.assertRaises(RecorderUsageError) as context:
            Recorder.to_file(self.recording_name, 'bogus', Path(tempfile.gettempdir()))

        self.assertIn('does not exist', str(context.exception))

    def test_to_file_renders_each_renderer(self) -> None:
        Recorder.start_recording(self.recording_name)
        Recorder.add_event(self.make_event('evt-1'))
        Recorder.stop_recording(self.recording_name)

        with tempfile.TemporaryDirectory() as temp_dir:
            recording = Recorder.get_recording(self.recording_name)

            for renderer in ('html', 'json', 'markdown'):
                extension = Recorder.renderers[renderer](recording=recording).file_extension

                Recorder.to_file(self.recording_name, renderer, Path(temp_dir))

                file_name = f'{self.recording_name}{RECORDING_POSTFIX_NAME}.{extension}'
                file_path = Path(temp_dir, file_name)
                self.assertTrue(file_path.is_file())
                self.assertNotEqual(file_path.read_text(encoding='utf-8'), '')

    def test_event_store_calculates_run_times_and_totals(self) -> None:
        event_store = EventStore()
        first_event = self.make_event('evt-1', token_usage=3)
        second_event = self.make_event('evt-2', token_usage=4)
        second_event.start_time = first_event.start_time + 0.5

        event_store.add_event(first_event)
        event_store.add_event(second_event)

        self.assertEqual(event_store.event_count, 2)
        self.assertEqual(first_event.run_time_seconds, 0.0)
        self.assertAlmostEqual(second_event.run_time_seconds, 0.5)
        self.assertAlmostEqual(event_store.events_total_run_time, 0.5)
        self.assertEqual(event_store.events_total_token_usage, 7)

    def test_event_store_keeps_only_the_newest_events(self) -> None:
        event_store = EventStore(event_limit=3)

        for index in range(6):
            event = self.make_event(f'evt-{index}')
            event.token_usage = index
            event_store.add_event(event)

        self.assertEqual(event_store.event_count, 3)
        self.assertEqual(event_store.events_total_token_usage, 3 + 4 + 5)
        self.assertTrue(all(event.run_time_seconds >= 0.0 for event in event_store.events))

    def test_event_store_limit_is_bounded_by_default(self) -> None:
        self.assertLessEqual(EventStore().event_limit, 10_000)

    def test_event_add_attribute_is_chainable(self) -> None:
        event = self.make_event('evt-1')

        result = event.add_attribute('Key', 'Value', is_dropdown=True).add_attribute('Other', 2)

        self.assertIs(result, event)
        self.assertEqual(event.attributes[0].key, 'Key')
        self.assertTrue(event.attributes[0].is_dropdown)
        self.assertEqual(event.attributes[1].value, 2)

    def test_recorder_file_decorator_renders_file_and_cleans_up(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:

            @recorder_to_html_file(path=Path(temp_dir))
            def decorated_function() -> str:
                Recorder.add_event(
                    Event(
                        id='evt-1', object_name='Decorated', callable_name='run', type=EventType.RUN
                    )
                )
                return 'done'

            self.assertEqual(decorated_function(), 'done')

            derived_name = (
                str(decorated_function.__qualname__)
                .replace('.', '_')
                .replace('<', '')
                .replace('>', '')
                .lower()
            )
            file_path = Path(temp_dir, f'{derived_name}{RECORDING_POSTFIX_NAME}.html')
            self.assertTrue(file_path.is_file())
            self.assertNotEqual(file_path.read_text(encoding='utf-8'), '')
            self.assertNotIn(derived_name, Recorder.recordings)

    def test_recording_clear_empties_event_store_and_counters(self) -> None:
        Recorder.start_recording(self.recording_name)
        Recorder.add_event(self.make_event('evt-1', token_usage=10))
        Recorder.stop_recording(self.recording_name)

        recording = Recorder.get_recording(self.recording_name)
        self.assertEqual(recording.event_store.event_count, 1)
        self.assertEqual(recording.token_usage, 10)

        recording.clear()

        self.assertEqual(recording.event_store.event_count, 0)
        self.assertEqual(recording.token_usage, 0)
        self.assertEqual(recording.event_count, 0)
        self.assertEqual(recording.run_time_seconds, 0.0)

    def test_recorder_file_decorator_cleans_up_when_to_file_raises(self) -> None:
        @recorder_to_html_file(recording_name='failing_to_file_test')
        def decorated_function() -> str:
            return 'ok'

        with (
            mock.patch.object(Recorder, 'to_file', side_effect=OSError('disk full')),
            self.assertRaises(OSError),
        ):
            decorated_function()

        self.assertNotIn('failing_to_file_test', Recorder.recordings)

    def test_html_renderer_does_not_corrupt_placeholders_inside_json(self) -> None:
        Recorder.start_recording(self.recording_name)
        event = self.make_event('evt-placeholder')
        event.add_attribute('note', 'literal __dandy_version__ token')
        Recorder.add_event(event)
        Recorder.stop_recording(self.recording_name)

        html = Recorder.to_html_str(self.recording_name)
        self.assertIn('literal __dandy_version__ token', html)

    def test_llm_request_event_clips_large_messages_without_full_dump_or_duplicate_attrs(
        self,
    ) -> None:
        history = MessageHistory()
        history.add_message(role='system', text='sys')
        history.add_message(role='user', text='x' * 10000)
        request_body = LlmRequestBody(model='probe', messages=history)
        request_body.response_format = None

        Recorder.start_recording(self.recording_name)
        recorder_add_llm_request_event(request_body, 'evt-large')
        Recorder.stop_recording(self.recording_name)

        recording = Recorder.get_recording(self.recording_name)
        attributes = recording.event_store.events[0].attributes
        user_attrs = [a for a in attributes if a.key == 'user']
        model_attrs = [a for a in attributes if a.key == 'model']
        self.assertEqual(len(user_attrs), 1)
        self.assertEqual(len(model_attrs), 1)
        self.assertIn('chars omitted', user_attrs[0].value)
        self.assertLess(len(user_attrs[0].value), 5000)

    def test_llm_request_event_names_only_the_newest_messages(self) -> None:
        history = MessageHistory()
        history.add_message(role='system', text='sys')
        for index in range(40):
            history.add_message(role='user', text=f'message {index}')
        request_body = LlmRequestBody(model='probe', messages=history)
        request_body.response_format = None

        Recorder.start_recording(self.recording_name)
        recorder_add_llm_request_event(request_body, 'evt-many')
        Recorder.stop_recording(self.recording_name)

        recording = Recorder.get_recording(self.recording_name)
        attributes = recording.event_store.events[0].attributes
        user_attrs = [attribute for attribute in attributes if attribute.key == 'user']
        notice_attrs = [attribute for attribute in attributes if attribute.key == 'Messages']

        self.assertLessEqual(len(user_attrs), 12)
        self.assertIn('message 39', [attribute.value for attribute in user_attrs])
        self.assertNotIn('message 0', [attribute.value for attribute in user_attrs])
        self.assertIn('message 29', [attribute.value for attribute in user_attrs])
        self.assertEqual(len(notice_attrs), 1)
        self.assertIn('earlier', notice_attrs[0].value)
        self.assertIn('are not shown', notice_attrs[0].value)

    def test_overlapping_recordings_keep_independent_event_timings(self) -> None:
        first_name = f'{self.recording_name}_a'
        second_name = f'{self.recording_name}_b'
        self.addCleanup(Recorder.delete_recording, first_name, True)
        self.addCleanup(Recorder.delete_recording, second_name, True)

        Recorder.start_recording(first_name)
        first_event = self.make_event('evt-shared')
        first_event.start_time = 10.0
        Recorder.add_event(first_event)

        Recorder.start_recording(second_name)
        second_event = self.make_event('evt-shared')
        second_event.start_time = 15.0
        Recorder.add_event(second_event)

        Recorder.stop_recording(first_name)
        Recorder.stop_recording(second_name)

        rec_a = Recorder.get_recording(first_name)
        rec_b = Recorder.get_recording(second_name)
        self.assertAlmostEqual(rec_a.event_store.events[1].run_time_seconds, 5.0)
        self.assertAlmostEqual(rec_b.event_store.events[0].run_time_seconds, 0.0)

    def test_save_flight_recording_snapshots_events_safely(self) -> None:
        original_capture = Recorder.capture_flight_events
        self.addCleanup(setattr, Recorder, 'capture_flight_events', original_capture)

        with Recorder._lock:
            Recorder.flight_events.clear()

        arm_flight_recording()
        Recorder.add_event(self.make_event('evt-flight'))
        snapshot = Recorder.snapshot_flight_events()
        self.assertEqual(len(snapshot), 1)

        with tempfile.TemporaryDirectory() as temp_dir:
            saved_path = save_flight_recording(Path(temp_dir), 'demo', 'turn-1')
            self.assertIsNotNone(saved_path)
            assert saved_path is not None
            self.assertTrue(saved_path.is_file())
            self.assertIn('HermeticBot', saved_path.read_text(encoding='utf-8'))
