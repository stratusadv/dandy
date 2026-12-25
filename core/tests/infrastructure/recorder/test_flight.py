import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from dandy.infrastructure.recorder.events import Event, EventType
from dandy.infrastructure.recorder.flight import arm_flight_recording, save_flight_recording
from dandy.infrastructure.recorder.recorder import FLIGHT_RECORDER_EVENT_LIMIT, Recorder


def _event(index: int) -> Event:
    return Event(
        id=f'event-{index}', object_name='Bot', callable_name='Process', type=EventType.REQUEST
    )


class TestFlightRecorderBuffer(TestCase):
    def setUp(self) -> None:
        Recorder.flight_events.clear()
        self.addCleanup(Recorder.flight_events.clear)

    def test_events_are_buffered_without_a_running_recording(self) -> None:
        Recorder.add_event(_event(1))

        self.assertEqual(len(Recorder.flight_events), 1)
        self.assertFalse(Recorder.is_recording())

    def test_buffer_is_bounded_to_the_newest_events(self) -> None:
        for index in range(FLIGHT_RECORDER_EVENT_LIMIT + 10):
            Recorder.add_event(_event(index))

        self.assertEqual(len(Recorder.flight_events), FLIGHT_RECORDER_EVENT_LIMIT)
        self.assertEqual(Recorder.flight_events[0].id, 'event-10')

    def test_arming_capture_opens_the_event_builder_gates(self) -> None:
        arm_flight_recording()
        self.addCleanup(setattr, Recorder, 'capture_flight_events', False)

        self.assertTrue(Recorder.should_capture())


class TestSaveFlightRecording(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.project_base_path = Path(self.temp_directory_context.name)
        Recorder.flight_events.clear()
        self.addCleanup(Recorder.flight_events.clear)

    def tearDown(self) -> None:
        self.temp_directory_context.cleanup()

    def test_writes_the_buffered_events_to_a_log_file(self) -> None:
        Recorder.add_event(_event(1))

        file_path = save_flight_recording(self.project_base_path, 'my-session', 'turn-2')

        self.assertEqual(
            file_path,
            Path(self.project_base_path, '.dandy', 'logs', 'flight-my-session-turn-2.json'),
        )

        payload = json.loads(file_path.read_text(encoding='utf-8'))

        self.assertEqual(payload['session'], 'my-session')
        self.assertEqual(payload['label'], 'turn-2')
        self.assertEqual(payload['events'][0]['id'], 'event-1')

    def test_empty_buffer_returns_none(self) -> None:
        self.assertIsNone(save_flight_recording(self.project_base_path, 'my-session', 'turn-2'))

    def test_unnamed_session_gets_a_safe_file_name(self) -> None:
        Recorder.add_event(_event(1))

        file_path = save_flight_recording(self.project_base_path, None, 'init')

        self.assertEqual(file_path.name, 'flight-session-init.json')

    def test_unwritable_path_returns_none_without_raising(self) -> None:
        Recorder.add_event(_event(1))
        blocker_path = Path(self.project_base_path, '.dandy')
        blocker_path.write_text('a file, not a directory', encoding='utf-8')

        self.assertIsNone(save_flight_recording(self.project_base_path, 'my-session', 'turn-2'))
