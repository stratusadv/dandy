from dandy_ide.domain.agent import ActivityBeat
from dandy_ide.domain.console import (
    CONSOLE_DEFAULT_HEIGHT,
    AgentConsole,
    ConsoleEntry,
    ConsoleEntryKind,
    console_entry_from_beat,
    current_timestamp,
)


class ConsoleService:
    def __init__(self, console: AgentConsole | None = None) -> None:
        self.console: AgentConsole = console if console is not None else AgentConsole()

    def toggle(self, animated: bool = True) -> bool:
        return self.console.toggle(animated=animated)

    def expand(self, animated: bool = True) -> bool:
        return self.console.expand(animated=animated)

    def collapse(self, animated: bool = True) -> bool:
        return self.console.collapse(animated=animated)

    def set_height(self, height: int) -> int:
        return self.console.set_expanded_height(height)

    def set_filter(self, filter_name: str) -> str:
        return self.console.set_filter(filter_name)

    def cycle_filter(self) -> str:
        return self.console.cycle_filter()

    def clear(self) -> None:
        self.console.clear()

    def reset(self) -> None:
        self.console.clear()
        self.console.collapse(animated=False)
        self.console.set_expanded_height(CONSOLE_DEFAULT_HEIGHT)
        self.console.set_filter('all')
        self.console.follow_tail = True

    def scroll(self, delta: float, visible_rows: int, animated: bool = True) -> None:
        self.console.scroll(delta, visible_rows, animated=animated)

    def jump_to_top(self, animated: bool = True) -> None:
        self.console.jump_to_top(animated=animated)

    def jump_to_bottom(self, visible_rows: int, animated: bool = True) -> None:
        self.console.jump_to_bottom(visible_rows, animated=animated)

    def toggle_follow(self, visible_rows: int, animated: bool = True) -> bool:
        return self.console.toggle_follow(visible_rows, animated=animated)

    def log(
        self,
        kind: ConsoleEntryKind,
        source: str,
        message: str,
        *,
        plan_id: str | None = None,
        task_id: str | None = None,
        session_key: str | None = None,
    ) -> ConsoleEntry:
        entry = ConsoleEntry(
            timestamp=current_timestamp(),
            kind=kind,
            source=source,
            message=message.strip(),
            plan_id=plan_id,
            task_id=task_id,
            session_key=session_key,
        )
        self.console.append(entry)
        return entry

    def record_beat(
        self,
        beat: ActivityBeat,
        *,
        plan_id: str | None = None,
        task_id: str | None = None,
        session_key: str | None = None,
    ) -> ConsoleEntry:
        entry = console_entry_from_beat(
            beat, plan_id=plan_id, task_id=task_id, session_key=session_key
        )
        self.console.append(entry)
        return entry

    def tick(self, dt: float, animated: bool = True) -> None:
        self.console.tick(dt, animated=animated)
