from pydantic import BaseModel, Field

from dandy.infrastructure.recorder.events import Event

# measured: a long-lived process holding a running recording grew one event at a
# time for its whole lifetime. The store keeps the newest events only; run times
# stay exact because they are computed against the previously stored event, and
# the renderer's totals then cover the retained window.
EVENT_STORE_LIMIT = 5_000


class EventStore(BaseModel):
    events: list[Event] = Field(default_factory=list)
    event_limit: int = EVENT_STORE_LIMIT

    def add_event(self, event: Event) -> Event:
        if not self.events:
            event.run_time_seconds = 0.0
            event.complete_run_time_seconds = 0.0
        else:
            event.calculate_run_time(self.events[-1])

        self.events.append(event)

        while self.event_limit > 0 and len(self.events) > self.event_limit:
            self.events.pop(0)

        return event

    def _calculate_event_run_times(self) -> None:
        if len(self.events) > 0:
            self.events[0].run_time_seconds = 0.0
            self.events[0].complete_run_time_seconds = 0.0
            for event_index in range(1, len(self.events)):
                self.events[event_index].calculate_run_time(self.events[event_index - 1])

    @property
    def event_count(self) -> int:
        return len(self.events)

    @property
    def events_total_run_time(self) -> float:
        return sum(event.run_time_seconds for event in self.events)

    @property
    def events_total_token_usage(self) -> int:
        return sum(event.token_usage for event in self.events)
