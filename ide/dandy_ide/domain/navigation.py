from dataclasses import dataclass

MAX_NAVIGATION_HISTORY = 64


@dataclass(frozen=True)
class NavigationLocation:
    panel: str
    explore_mode: str = 'files'
    explore_focus_area: str = 'tree'
    file_path: str | None = None
    change_key: str | None = None
    commit_sha: str | None = None
    viewer_line: int = 0
    chat_id: str | None = None
    discover_focus_area: str = 'list'
    spec_id: str | None = None
    spec_focus_area: str = 'list'
    plan_id: str | None = None
    task_id: str | None = None
    plan_focus_area: str = 'plans'

    def target_key(self) -> tuple[object, ...]:
        """Identity of the logical panel + item target (ignoring transient scroll offsets)."""
        if self.panel == 'explore':
            if self.explore_mode == 'changes':
                return ('explore', 'changes', self.change_key)
            if self.explore_mode == 'history':
                return ('explore', 'history', self.commit_sha)
            return ('explore', 'files', self.file_path)
        if self.panel == 'discover':
            return ('discover', self.chat_id)
        if self.panel == 'spec':
            return ('spec', self.spec_id)
        if self.panel == 'plan':
            return (
                'plan',
                self.spec_id,
                self.plan_id,
                self.task_id if self.plan_focus_area == 'tasks' else None,
            )
        return (self.panel,)

    def same_target(self, other: 'NavigationLocation') -> bool:
        return self.target_key() == other.target_key()


class NavigationHistory:
    def __init__(self, max_entries: int = MAX_NAVIGATION_HISTORY) -> None:
        self._max_entries = max(1, max_entries)
        self._stack: list[NavigationLocation] = []

    @property
    def can_go_back(self) -> bool:
        return bool(self._stack)

    @property
    def depth(self) -> int:
        return len(self._stack)

    def entries(self) -> tuple[NavigationLocation, ...]:
        return tuple(self._stack)

    def record_transition(self, before: NavigationLocation, after: NavigationLocation) -> bool:
        if before.same_target(after):
            return False
        if self._stack and self._stack[-1].same_target(before):
            self._stack[-1] = before
            return True
        self._stack.append(before)
        if len(self._stack) > self._max_entries:
            del self._stack[: len(self._stack) - self._max_entries]
        return True

    def pop(self) -> NavigationLocation | None:
        if not self._stack:
            return None
        return self._stack.pop()

    def clear(self) -> None:
        self._stack.clear()
