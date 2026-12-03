from datetime import UTC, datetime

from pydantic import BaseModel, Field

from dandy.infrastructure.recorder.events import EventStore


class Recording(BaseModel):
    name: str
    is_running: bool = False
    start_datetime: datetime = Field(default_factory=lambda: datetime.now(UTC))
    stop_datetime: datetime = Field(default_factory=lambda: datetime.now(UTC))
    token_usage: int = 0
    run_time_seconds: float = 0.0
    event_count: int = 0
    event_store: EventStore = Field(default_factory=EventStore)

    def clear(self) -> None:
        self.start_datetime = datetime.now(UTC)
        self.stop_datetime = datetime.now(UTC)
        self.token_usage = 0
        self.run_time_seconds = 0.0
        self.event_count = 0
        self.event_store.events.clear()

    def start(self) -> None:
        self.start_datetime = datetime.now(UTC)
        self.is_running = True

    def stop(self) -> None:
        self.stop_datetime = datetime.now(UTC)
        self.run_time_seconds = self.event_store.events_total_run_time
        self.token_usage = self.event_store.events_total_token_usage
        self.event_count = self.event_store.event_count
        self.is_running = False
