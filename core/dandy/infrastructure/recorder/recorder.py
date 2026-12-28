import contextlib
import threading
from collections import deque
from collections.abc import Callable
from pathlib import Path

from dandy.infrastructure.recorder.events import Event
from dandy.infrastructure.recorder.exceptions import RecorderUsageError
from dandy.infrastructure.recorder.recording import Recording
from dandy.infrastructure.recorder.renderer.html import HtmlRecordingRenderer
from dandy.infrastructure.recorder.renderer.json import JsonRecordingRenderer
from dandy.infrastructure.recorder.renderer.markdown import MarkdownRecordingRenderer
from dandy.infrastructure.recorder.renderer.renderer import BaseRecordingRenderer
from dandy.shared.constants import (
    DANDY_LOCAL_DIRECTORY_NAME,
    RECORDING_DEFAULT_NAME,
    RECORDING_OUTPUT_DIRECTORY,
)
from dandy.shared.settings import settings
from dandy.shared.singleton import Singleton

# verified-live: without the in-memory flight buffer, post-mortem failure dumps
# hold no LLM request/response/retry events at all, because they are written
# after a failed turn, when no formal recording runs.
FLIGHT_RECORDER_EVENT_LIMIT = 500

EventListener = Callable[[Event], None]


class Recorder(Singleton):
    _lock: threading.RLock = threading.RLock()
    recordings: dict[str, Recording] = {}
    flight_events: deque[Event] = deque(maxlen=FLIGHT_RECORDER_EVENT_LIMIT)
    _listeners: list[EventListener] = []
    # verified-live: without this flag the event builders keep the flight buffer
    # empty while no recording runs, so hosts arm it at startup via arm_flight_recording().
    capture_flight_events: bool = False
    renderers: dict[str, type[BaseRecordingRenderer]] = {
        'html': HtmlRecordingRenderer,
        'json': JsonRecordingRenderer,
        'markdown': MarkdownRecordingRenderer,
    }

    @classmethod
    def add_listener(cls, listener: EventListener) -> Callable[[], None]:
        """Subscribe ``listener`` to live recorder events and return an unsubscribe callback."""
        with cls._lock:
            if listener not in cls._listeners:
                cls._listeners.append(listener)

        def unsubscribe() -> None:
            cls.remove_listener(listener)

        return unsubscribe

    @classmethod
    def remove_listener(cls, listener: EventListener) -> None:
        """Unsubscribe a previously registered event listener."""
        with cls._lock:
            cls._listeners = [existing for existing in cls._listeners if existing is not listener]

    @classmethod
    def clear_listeners(cls) -> None:
        """Remove all registered event listeners."""
        with cls._lock:
            cls._listeners.clear()

    @classmethod
    def should_capture(cls) -> bool:
        """Whether events are worth building: recording, flight capture, or listeners active."""
        with cls._lock:
            has_listeners = bool(cls._listeners)
        return cls.is_recording() or cls.capture_flight_events or has_listeners

    @classmethod
    def snapshot_flight_events(cls) -> list[Event]:
        """Return a thread-safe snapshot of the bounded flight recorder buffer."""
        with cls._lock:
            return list(cls.flight_events)

    @classmethod
    def clear_flight_events(cls) -> None:
        """Clear the in-memory flight recorder buffer (e.g., on project switch)."""
        with cls._lock:
            cls.flight_events.clear()

    @classmethod
    def add_event(cls, event: Event) -> None:
        with cls._lock:
            cls.flight_events.append(event)

            for recording in cls.recordings.values():
                if recording.is_running:
                    # measured: a shared Event object let overlapping recordings
                    # overwrite each other's incremental run_time_seconds.
                    recording.event_store.add_event(event.model_copy())

            listeners = list(cls._listeners)

        for listener in listeners:
            # Declared best-effort boundary: telemetry callbacks must never
            # interrupt or fail the LLM/tool call they observe.
            with contextlib.suppress(Exception):
                listener(event)

    @classmethod
    def check_recording_is_valid(cls, recording_name: str = RECORDING_DEFAULT_NAME) -> None:
        with cls._lock:
            if recording_name not in cls.recordings:
                choices_message = ''

                if cls.recordings:
                    choices_message = f' Choices are {list(cls.recordings.keys())}'

                message = f'Recording "{recording_name}" does not exist. {choices_message}'
                raise RecorderUsageError(message)

    @classmethod
    def delete_all_recordings(cls) -> None:
        with cls._lock:
            cls.recordings.clear()

    @classmethod
    def delete_recording(
        cls, recording_name: str = RECORDING_DEFAULT_NAME, missing_ok: bool = False
    ) -> None:
        with cls._lock:
            if missing_ok and recording_name not in cls.recordings:
                return
            cls.check_recording_is_valid(recording_name)
            del cls.recordings[recording_name]

    @classmethod
    def get_default_recording_path(cls) -> Path:
        return Path(settings.BASE_PATH, DANDY_LOCAL_DIRECTORY_NAME, RECORDING_OUTPUT_DIRECTORY)

    @classmethod
    def get_recording(cls, recording_name: str = RECORDING_DEFAULT_NAME) -> Recording:
        with cls._lock:
            cls.check_recording_is_valid(recording_name)
            recording = cls.recordings[recording_name]
            if recording.is_running:
                return recording.model_copy(deep=True)
            return recording

    @classmethod
    def is_recording(cls) -> bool:
        with cls._lock:
            return any(recording.is_running for recording in cls.recordings.values())

    @classmethod
    def start_recording(cls, recording_name: str = RECORDING_DEFAULT_NAME) -> None:
        with cls._lock:
            cls.recordings[recording_name] = Recording(name=recording_name)
            cls.recordings[recording_name].start()

    @classmethod
    def stop_recording(cls, recording_name: str = RECORDING_DEFAULT_NAME) -> None:
        with cls._lock:
            cls.check_recording_is_valid(recording_name)
            cls.recordings[recording_name].stop()

    @classmethod
    def stop_all_recording(cls) -> None:
        with cls._lock:
            for recording in cls.recordings.values():
                recording.stop()

    @classmethod
    def _render(
        cls,
        to_file: bool,
        renderer: str,
        recording_name: str = RECORDING_DEFAULT_NAME,
        path: Path | str | None = None,
    ) -> str | None:
        if path is None:
            path = cls.get_default_recording_path()

        if renderer not in cls.renderers:
            message = (
                f'Renderer "{renderer}" does not exist. Choices are {list(cls.renderers.keys())}'
            )
            raise RecorderUsageError(message)

        with cls._lock:
            cls.check_recording_is_valid(recording_name)
            recording = cls.recordings[recording_name]
            if recording.is_running:
                recording = recording.model_copy(deep=True)

        if to_file:
            if not getattr(settings, 'ALLOW_RECORDING_TO_FILE', False):
                message = (
                    'Writing recordings to disk is disabled '
                    '(set ALLOW_RECORDING_TO_FILE = True in settings to enable).'
                )
                raise RecorderUsageError(message)
            cls.renderers[renderer](recording=recording).to_file(path)
        else:
            return cls.renderers[renderer](recording=recording).to_str()

        return None

    @classmethod
    def to_file(cls, recording_name: str, renderer: str, path: Path | str) -> None:
        return cls._render(
            to_file=True, renderer=renderer, recording_name=recording_name, path=path
        )

    @classmethod
    def _to_str(cls, recording_name: str, renderer: str) -> str:
        return cls._render(to_file=False, renderer=renderer, recording_name=recording_name)

    @classmethod
    def to_html_file(
        cls, recording_name: str = RECORDING_DEFAULT_NAME, path: Path | str | None = None
    ) -> None:
        if path is None:
            path = cls.get_default_recording_path()

        cls.to_file(recording_name, 'html', path)

    @classmethod
    def to_html_str(cls, recording_name: str = RECORDING_DEFAULT_NAME) -> str:
        return cls._to_str(recording_name, 'html')

    @classmethod
    def to_json_file(
        cls, recording_name: str = RECORDING_DEFAULT_NAME, path: Path | str | None = None
    ) -> None:
        if path is None:
            path = cls.get_default_recording_path()

        cls.to_file(recording_name, 'json', path)

    @classmethod
    def to_json_str(cls, recording_name: str = RECORDING_DEFAULT_NAME) -> str:
        return cls._to_str(recording_name, 'json')

    @classmethod
    def to_markdown_file(
        cls, recording_name: str = RECORDING_DEFAULT_NAME, path: Path | str | None = None
    ) -> None:
        if path is None:
            path = cls.get_default_recording_path()

        cls.to_file(recording_name, 'markdown', path)

    @classmethod
    def to_markdown_str(cls, recording_name: str = RECORDING_DEFAULT_NAME) -> str:
        return cls._to_str(recording_name, 'markdown')
