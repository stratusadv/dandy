from dandy_ide.domain.agent import ConnectionInfo
from dandy_ide.domain.repositories import StatsRepository
from dandy_ide.domain.settings import WorkspaceSettings
from dandy_ide.domain.workspace import (
    STATS_WINDOW_SECONDS,
    SystemStats,
    SystemStatsTracker,
    Workspace,
)

STATS_REFRESH_SECONDS = 2.0


class WorkspaceService:
    def __init__(
        self,
        stats_repository: StatsRepository,
        workspace: Workspace | None = None,
        settings: WorkspaceSettings | None = None,
        stats_interval: float = STATS_REFRESH_SECONDS,
        stats_window: float = STATS_WINDOW_SECONDS,
    ) -> None:
        self.workspace = workspace if workspace is not None else Workspace()
        self.settings = settings if settings is not None else WorkspaceSettings()
        self._stats_repository = stats_repository
        self._stats_interval = stats_interval
        self._stats_elapsed = 0.0
        self._stats_tracker = SystemStatsTracker(
            initial=self._stats_repository.read(), window_seconds=stats_window
        )
        self.connection: ConnectionInfo = ConnectionInfo()

    @property
    def stats(self) -> SystemStats:
        return self._stats_tracker.displayed

    @stats.setter
    def stats(self, value: SystemStats) -> None:
        self._stats_tracker.reset(value)

    @property
    def target_stats(self) -> SystemStats:
        return self._stats_tracker.target

    @property
    def is_stats_animating(self) -> bool:
        return self._stats_tracker.is_animating

    def select_panel(self, panel: str) -> bool:
        return self.workspace.select(panel, animate=self.settings.animations)

    def step_panel(self, delta: int) -> bool:
        return self.workspace.step_panel(delta, animate=self.settings.animations)

    def toggle_settings(self) -> bool:
        self.settings.open = not self.settings.open
        if self.settings.open:
            self.settings.go_root()
            self.workspace.project_dropdown_open = False
            self.workspace.project_reset_confirming = False
            self.workspace.branch_dropdown_open = False
            self.workspace.connection_dropdown_open = False
            self.workspace.system_dropdown_open = False
        else:
            self.settings.close_dropdown()
        return self.settings.open

    def close_settings(self) -> None:
        self.settings.open = False
        self.settings.go_root()

    def toggle_project_dropdown(self) -> bool:
        self.workspace.project_dropdown_open = not self.workspace.project_dropdown_open
        self.workspace.project_reset_confirming = False
        if self.workspace.project_dropdown_open:
            self.settings.open = False
            self.workspace.branch_dropdown_open = False
            self.workspace.connection_dropdown_open = False
            self.workspace.system_dropdown_open = False
        return self.workspace.project_dropdown_open

    def close_project_dropdown(self) -> None:
        self.workspace.project_dropdown_open = False
        self.workspace.project_reset_confirming = False

    def toggle_branch_dropdown(self) -> bool:
        self.workspace.branch_dropdown_open = not self.workspace.branch_dropdown_open
        if self.workspace.branch_dropdown_open:
            self.settings.open = False
            self.workspace.project_dropdown_open = False
            self.workspace.project_reset_confirming = False
            self.workspace.connection_dropdown_open = False
            self.workspace.system_dropdown_open = False
        return self.workspace.branch_dropdown_open

    def close_branch_dropdown(self) -> None:
        self.workspace.branch_dropdown_open = False

    def arm_workspace_reset(self) -> None:
        if self.workspace.project_dropdown_open:
            self.workspace.project_reset_confirming = True

    def cancel_workspace_reset(self) -> None:
        self.workspace.project_reset_confirming = False

    def toggle_connection_dropdown(self) -> bool:
        self.workspace.connection_dropdown_open = not self.workspace.connection_dropdown_open
        if self.workspace.connection_dropdown_open:
            self.settings.open = False
            self.workspace.project_dropdown_open = False
            self.workspace.project_reset_confirming = False
            self.workspace.branch_dropdown_open = False
            self.workspace.system_dropdown_open = False
        return self.workspace.connection_dropdown_open

    def close_connection_dropdown(self) -> None:
        self.workspace.connection_dropdown_open = False
        self.workspace.connection_role_picker = None

    def toggle_system_dropdown(self) -> bool:
        self.workspace.system_dropdown_open = not self.workspace.system_dropdown_open
        if self.workspace.system_dropdown_open:
            self.settings.open = False
            self.workspace.project_dropdown_open = False
            self.workspace.project_reset_confirming = False
            self.workspace.branch_dropdown_open = False
            self.workspace.connection_dropdown_open = False
        return self.workspace.system_dropdown_open

    def close_system_dropdown(self) -> None:
        self.workspace.system_dropdown_open = False

    def refresh_stats(self) -> SystemStats:
        self._stats_elapsed = 0.0
        return self._stats_tracker.record(
            self._stats_repository.read(), snap=not self.settings.animations
        )

    def adjust_setting(self, key: str) -> None:
        kind = self.settings.kind(key)
        if kind == 'choice':
            self.settings.cycle(key)
        elif kind == 'boolean':
            self.settings.toggle(key)

    def record_agent_turn(self) -> None:
        self.workspace.spinner.record_turn()

    def record_agent_usage(
        self, *, turns: int = 0, input_tokens: int = 0, output_tokens: int = 0, tokens: int = 0
    ) -> bool:
        changed = self.workspace.agent_metrics.record(
            turns=turns,
            tokens=tokens,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            snap=not self.settings.animations,
        )
        for _ in range(min(max(0, turns), 20)):
            self.workspace.spinner.record_turn()
        return changed

    def seconds_until_next_stats(self) -> float:
        return max(0.0, self._stats_interval - self._stats_elapsed)

    def tick(self, dt: float, active_workers: int = 0) -> None:
        dt = max(dt, 0.0)
        self.workspace.tick(dt, active_workers=active_workers, animated=self.settings.animations)
        self.settings.tick(dt, animated=self.settings.animations)
        self._stats_elapsed += dt
        if self._stats_elapsed >= self._stats_interval:
            self._stats_elapsed = 0.0
            self._stats_tracker.tick(dt, animated=self.settings.animations)
            self._stats_tracker.record(
                self._stats_repository.read(), snap=not self.settings.animations
            )
            return
        self._stats_tracker.tick(dt, animated=self.settings.animations)
