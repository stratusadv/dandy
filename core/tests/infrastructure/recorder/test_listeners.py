from unittest import TestCase

from dandy.infrastructure.recorder.events import Event, EventType
from dandy.infrastructure.recorder.recorder import Recorder


def _sample_event(event_id: str = 'ev-1', tokens: int = 42) -> Event:
    return Event(
        id=event_id,
        object_name='LLM Service',
        callable_name='Response',
        type=EventType.RESPONSE,
        token_usage=tokens,
    )


class TestRecorderListeners(TestCase):
    def setUp(self) -> None:
        self._prev_flight = Recorder.capture_flight_events
        Recorder.capture_flight_events = False
        Recorder.clear_listeners()

    def tearDown(self) -> None:
        Recorder.clear_listeners()
        Recorder.capture_flight_events = self._prev_flight

    def test_add_listener_enables_capture_delivers_events_and_unsubscribes(self) -> None:
        received: list[Event] = []
        self.assertFalse(Recorder.should_capture())

        unsubscribe = Recorder.add_listener(received.append)
        self.assertTrue(Recorder.should_capture())

        event = _sample_event('ev-10', 120)
        Recorder.add_event(event)
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0].id, 'ev-10')
        self.assertEqual(received[0].token_usage, 120)

        unsubscribe()
        self.assertFalse(Recorder.should_capture())

        Recorder.add_event(_sample_event('ev-11', 200))
        self.assertEqual(len(received), 1)

    def test_failing_listener_does_not_block_other_listeners(self) -> None:
        received: list[Event] = []

        def broken(_event: Event) -> None:
            message = 'listener exploded'
            raise RuntimeError(message)

        Recorder.add_listener(broken)
        Recorder.add_listener(received.append)

        Recorder.add_event(_sample_event('ev-12', 55))
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0].id, 'ev-12')
