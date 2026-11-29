import threading


class StopSignal:
    """A thread-safe, set-once stop flag shared across a running task.

    The CLI sets it when the user presses escape twice while a turn is running;
    the agent, tool loop, LLM connector, and subprocess helpers all poll it at
    safe checkpoints and stop the work, and pause through `wait` so a pause ends
    the moment a stop is requested.
    """

    def __init__(self) -> None:
        self._event = threading.Event()

    def is_set(self) -> bool:
        return self._event.is_set()

    def set(self) -> None:
        self._event.set()

    def clear(self) -> None:
        self._event.clear()

    def wait(self, timeout_seconds: float | None = None) -> bool:
        """Block until the signal is set, or until the timeout passes.

        Returns `True` when the signal is set, so a caller pausing between
        retries wakes on the stop request instead of finishing its pause.
        """
        return self._event.wait(timeout_seconds)


# Module-level singleton, mirroring the `session` singleton pattern. The CLI
# clears it before each turn and sets it on double-escape; every layer that
# needs to react to a stop imports and checks the same instance.
stop_signal = StopSignal()
