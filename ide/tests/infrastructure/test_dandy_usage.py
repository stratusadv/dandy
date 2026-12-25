from dataclasses import dataclass, field

from dandy_ide.infrastructure.intelligence.usage import DandyUsageMonitor


@dataclass
class FakeAttr:
    key: str
    value: object


@dataclass
class FakeEvent:
    id: str
    object_name: str
    callable_name: str
    type: str
    start_time: float
    token_usage: int = 0
    attributes: list[FakeAttr] = field(default_factory=list)


def test_usage_monitor_drains_llm_requests_responses_and_tool_calls_once() -> None:
    events: list[FakeEvent] = [
        FakeEvent(
            id="old-1",
            object_name="LLM Service",
            callable_name="Response",
            type="response",
            start_time=0.5,
            token_usage=999,
        )
    ]
    monitor = DandyUsageMonitor(event_snapshot=lambda: list(events))

    initial = monitor.drain()
    assert initial.turns == 0
    assert initial.input_tokens == 0
    assert initial.output_tokens == 0
    assert initial.tokens == 0

    events.append(
        FakeEvent(
            id="ev-1",
            object_name="LLM Service",
            callable_name="Request",
            type="request",
            start_time=1.0,
            token_usage=1200,
        )
    )
    events.append(
        FakeEvent(
            id="ev-1",
            object_name="LLM Service",
            callable_name="Response",
            type="response",
            start_time=1.4,
            token_usage=150,
        )
    )
    events.append(
        FakeEvent(
            id="ev-1",
            object_name="LLM Tool Service",
            callable_name="Tool Call",
            type="response",
            start_time=1.41,
            token_usage=0,
            attributes=[
                FakeAttr("Name", "read_file"),
                FakeAttr("Arguments", '{"path": "dandy_ide/domain/agent.py"}'),
            ],
        )
    )
    events.append(
        FakeEvent(
            id="ev-1",
            object_name="LLM Service",
            callable_name="Success",
            type="success",
            start_time=1.45,
            token_usage=500,
        )
    )

    delta = monitor.drain()
    assert delta.turns == 1
    assert delta.input_tokens == 1200
    assert delta.output_tokens > 150
    assert delta.tokens == delta.input_tokens + delta.output_tokens

    second = monitor.drain()
    assert second.turns == 0
    assert second.input_tokens == 0
    assert second.output_tokens == 0
    assert second.tokens == 0


def test_usage_monitor_reset_cursor_skips_unseen_events() -> None:
    events: list[FakeEvent] = []
    monitor = DandyUsageMonitor(event_snapshot=lambda: list(events))

    events.append(
        FakeEvent(
            id="ev-2",
            object_name="LLM Service",
            callable_name="Response",
            type="response",
            start_time=2.0,
            token_usage=300,
        )
    )
    monitor.reset_cursor()

    delta = monitor.drain()
    assert delta.turns == 0
    assert delta.tokens == 0


def test_usage_monitor_subscribes_directly_to_recorder_listeners() -> None:
    from dandy.infrastructure.recorder.events import Event, EventType
    from dandy.infrastructure.recorder.recorder import Recorder

    monitor = DandyUsageMonitor()
    try:
        assert Recorder.should_capture() is True

        Recorder.add_event(
            Event(
                id="live-1",
                object_name="LLM Service",
                callable_name="Request",
                type=EventType.REQUEST,
                token_usage=800,
            )
        )
        Recorder.add_event(
            Event(
                id="live-1",
                object_name="LLM Service",
                callable_name="Response",
                type=EventType.RESPONSE,
                token_usage=250,
            )
        )

        delta = monitor.drain()
        assert delta.turns == 1
        assert delta.input_tokens == 800
        assert delta.output_tokens == 250
        assert delta.tokens == 1050

        second = monitor.drain()
        assert second.turns == 0
        assert second.tokens == 0
    finally:
        monitor.close()

    Recorder.add_event(
        Event(
            id="live-2",
            object_name="LLM Service",
            callable_name="Response",
            type=EventType.RESPONSE,
            token_usage=500,
        )
    )
    assert monitor.drain().tokens == 0
