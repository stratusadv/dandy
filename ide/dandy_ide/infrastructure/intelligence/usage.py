from collections import deque
from collections.abc import Callable, Sequence
import threading

from dandy.infrastructure.recorder.recorder import Recorder
from dandy.infrastructure.recorder.usage import extract_event_usage
from dandy_ide.domain.agent import AgentUsageDelta

_MAX_SEEN_KEYS = 2000
_EventKey = tuple[str, str, str, float]


def _event_type_name(event: object) -> str:
    raw = getattr(event, 'type', '')
    value = getattr(raw, 'value', raw)
    return str(value).lower()


def _event_key(event: object) -> _EventKey:
    return (
        str(getattr(event, 'id', '')),
        _event_type_name(event),
        str(getattr(event, 'callable_name', '')),
        float(getattr(event, 'start_time', 0.0) or 0.0),
    )


class DandyUsageMonitor:
    """Tracks incremental LLM turns and token usage via first-class ``Recorder`` listeners.

    In normal operation, subscribes directly to ``Recorder.add_listener`` so
    each frame's ``drain()`` is O(1) with zero reflection or polling. An
    optional ``event_snapshot`` callable is still accepted for deterministic
    snapshot-based tests.
    """

    def __init__(self, event_snapshot: Callable[[], Sequence[object]] | None = None) -> None:
        self._event_snapshot = event_snapshot
        self._lock = threading.Lock()
        self._turns = 0
        self._input_tokens = 0
        self._output_tokens = 0
        self._unsubscribe: Callable[[], None] | None = None
        self._seen_order: deque[_EventKey] = deque()
        self._seen_keys: set[_EventKey] = set()

        if self._event_snapshot is None:
            self._unsubscribe = Recorder.add_listener(self._on_event)
        else:
            self.reset_cursor()

    def _on_event(self, event: object) -> None:
        usage = extract_event_usage(event)
        if usage.turns == 0 and usage.input_tokens == 0 and usage.output_tokens == 0:
            return
        with self._lock:
            self._turns += usage.turns
            self._input_tokens += usage.input_tokens
            self._output_tokens += usage.output_tokens

    def reset_cursor(self) -> None:
        if self._event_snapshot is None:
            with self._lock:
                self._turns = 0
                self._input_tokens = 0
                self._output_tokens = 0
            return
        for event in self._event_snapshot():
            self._remember(_event_key(event))

    def drain(self) -> AgentUsageDelta:
        if self._event_snapshot is None:
            with self._lock:
                delta = AgentUsageDelta(
                    turns=self._turns,
                    input_tokens=self._input_tokens,
                    output_tokens=self._output_tokens,
                )
                self._turns = 0
                self._input_tokens = 0
                self._output_tokens = 0
            return delta

        turns = 0
        input_tokens = 0
        output_tokens = 0
        for event in self._event_snapshot():
            key = _event_key(event)
            if key in self._seen_keys:
                continue
            self._remember(key)
            usage = extract_event_usage(event)
            turns += usage.turns
            input_tokens += usage.input_tokens
            output_tokens += usage.output_tokens
        return AgentUsageDelta(turns=turns, input_tokens=input_tokens, output_tokens=output_tokens)

    def close(self) -> None:
        unsubscribe = self._unsubscribe
        self._unsubscribe = None
        if unsubscribe is not None:
            unsubscribe()

    def _remember(self, key: _EventKey) -> None:
        if key in self._seen_keys:
            return
        self._seen_keys.add(key)
        self._seen_order.append(key)
        while len(self._seen_order) > _MAX_SEEN_KEYS:
            evicted = self._seen_order.popleft()
            self._seen_keys.discard(evicted)
