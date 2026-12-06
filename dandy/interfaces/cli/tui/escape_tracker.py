from time import perf_counter

from dandy.shared.constants import DOUBLE_ESCAPE_WINDOW_SECONDS


class EscapeTracker:
    """Whether escape presses form a double escape inside the stop window.

    Two escape presses that arrive within ``DOUBLE_ESCAPE_WINDOW_SECONDS`` of
    each other are the CLI's stop gesture: while a turn runs it stops the run,
    and at the prompt it exits the REPL. Presses further apart are unrelated
    single escapes, and any other keystroke between them breaks the pair.

    The keystroke text is fed in as blessed delivers it, so a quick double press
    arriving as the combined ESC-ESC keystroke counts as two presses. Once a
    pair completes, the tracker stays completed and never reports again, so a
    user hammering the key sees exactly one stop gesture.
    """

    def __init__(self, window_seconds: float = DOUBLE_ESCAPE_WINDOW_SECONDS) -> None:
        self.window_seconds: float = window_seconds
        self._press_count: int = 0
        self._first_press_at: float | None = None
        self._completed: bool = False

    @property
    def completed(self) -> bool:
        """Whether a double escape has already been reported."""
        return self._completed

    def reset(self) -> None:
        """Forget any pending press and any completed pair."""
        self._press_count: int = 0
        self._first_press_at = None
        self._completed = False

    def press(self, key_text: str, now: float | None = None) -> bool:
        """Feed one keystroke; return True on the press that completes a pair.

        `now` is injectable for tests and defaults to ``perf_counter()``.
        """
        if self._completed:
            return False

        if key_text.strip('\x1b') != '':
            self.reset()
            return False

        escape_count = key_text.count('\x1b')

        if escape_count == 0:
            return False

        timestamp = perf_counter() if now is None else now

        if self._first_press_at is None or timestamp - self._first_press_at > self.window_seconds:
            self._first_press_at = timestamp
            self._press_count: int = 0

        self._press_count += escape_count

        if self._press_count >= 2:
            self._completed = True

            return True

        return False
