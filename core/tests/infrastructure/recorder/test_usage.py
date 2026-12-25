import unittest
from types import SimpleNamespace

from dandy.infrastructure.recorder.events import Event, EventAttribute, EventType
from dandy.infrastructure.recorder.usage import EventUsage, extract_event_usage


class TestRecorderEventUsage(unittest.TestCase):
    def test_extracts_llm_request_and_response_tokens(self) -> None:
        req = Event(
            id='e1',
            object_name='LLM Service',
            callable_name='Prompt To Intel',
            type=EventType.REQUEST,
            token_usage=120,
        )
        resp = Event(
            id='e1',
            object_name='LLM Service',
            callable_name='Prompt To Intel',
            type=EventType.RESPONSE,
            token_usage=45,
        )
        self.assertEqual(
            extract_event_usage(req), EventUsage(turns=0, input_tokens=120, output_tokens=0)
        )
        self.assertEqual(
            extract_event_usage(resp), EventUsage(turns=1, input_tokens=0, output_tokens=45)
        )
        self.assertTrue(EventUsage().is_empty)

    def test_extracts_tool_call_tokens_from_attributes_and_duck_objects(self) -> None:
        tool_event = Event(
            id='e2',
            object_name='LLM Tool Service',
            callable_name='Tool Call',
            type=EventType.RESPONSE,
            attributes=[
                EventAttribute(key='Name', value='read_file'),
                EventAttribute(key='Arguments', value='{"file_path": "README.md"}'),
            ],
        )
        usage = extract_event_usage(tool_event)
        self.assertEqual(usage.turns, 0)
        self.assertGreater(usage.output_tokens, 0)

        duck = SimpleNamespace(
            object_name='LLM Service',
            callable_name='Prompt To Intel',
            type='response',
            token_usage=33,
        )
        self.assertEqual(
            extract_event_usage(duck), EventUsage(turns=1, input_tokens=0, output_tokens=33)
        )
