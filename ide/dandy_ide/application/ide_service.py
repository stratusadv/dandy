from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager, suppress
from pathlib import Path
import shlex
import sys
import time
from typing import Any, TYPE_CHECKING
from urllib.parse import unquote

from dandy_ide.application.code_service import CodeService
from dandy_ide.application.console_service import ConsoleService
from dandy_ide.application.discover.service import DiscoverService
from dandy_ide.application.discover.workspace_bridge import (
    apply_discover_workspace_actions,
    build_discover_ide_snapshot,
    resolve_plan_reference,
    resolve_spec_reference,
)
from dandy_ide.application.explorer_service import ExplorerService
from dandy_ide.application.git_workflow_service import GitFeedback, GitWorkflowService
from dandy_ide.application.keymap_service import KeymapService
from dandy_ide.application.palette_service import PaletteService
from dandy_ide.application.planning.service import PlanningService
from dandy_ide.application.terminal_service import TerminalService
from dandy_ide.application.workspace_service import WorkspaceService
from dandy_ide.domain.agent import (
    AGENT_ROLES,
    OPTIONAL_AGENT_ROLES,
    ActivityBeat,
    AgentMetrics,
    ConnectionInfo,
    ConnectionStatus,
    LlmConfigValues,
    sanitize_agent_config_overrides,
)
from dandy_ide.domain.console import ConsoleEntry, ConsoleEntryKind
from dandy_ide.domain.discover.blocks import extract_chat_blocks
from dandy_ide.domain.discover import DiscoverChat, DiscoverLibrary, IdeLink, deduplicate_ide_links
from dandy_ide.domain.events import (
    FeedbackEvent,
    Notification,
    NotificationKind,
    NotificationUrgency,
)
from dandy_ide.domain.exceptions import (
    DandyExternalError,
    DandyUsageError,
    DeviationUnacknowledgedUsageError,
    InvalidPlanUsageError,
    SpecQuestionsUnansweredUsageError,
)
from dandy_ide.domain.explorer import (
    EXPLORE_MODE_CHANGES,
    EXPLORE_MODE_FILES,
    EXPLORE_MODE_HISTORY,
    GitChangeItem,
    GitStatusResult,
    parse_unified_diff,
)
from dandy_ide.domain.keymap import KeyChord, Keymap, display_spelling
from dandy_ide.domain.navigation import NavigationHistory, NavigationLocation
from dandy_ide.domain.ports import ActionWorker, ReadWorker, StatusWorker
from dandy_ide.domain.palette import (
    PaletteCategory,
    PaletteItem,
    discover_just_recipes,
    is_valid_just_recipe_name,
)
from dandy_ide.domain.planning import (
    SPEC_MODE_AUTO,
    Deviation,
    Plan,
    SpecQuestion,
    SpecTension,
    Specification,
    SpecificationLibrary,
    Task,
    WorkStatus,
    next_manual_status,
    normalize_spec_mode,
)
from dandy_ide.domain.project import Project
from dandy_ide.domain.repositories import (
    AgentRunner,
    BotRunner,
    CodeRepository,
    CodeSearchRepository,
    ConnectionMonitor,
    DesktopNotifier,
    DocumentRepository,
    FileTreeRepository,
    ImageAttachmentStore,
    ImageRepository,
    KeymapRepository,
    LlmConfigRepository,
    PtySpawner,
    RecentProjectsRepository,
    SentinelRunner,
    SettingsRepository,
    SoundPlayer,
    StateRepository,
    StatsRepository,
    ThemeRepository,
    UsageMonitor,
    WorkspaceLockPort,
    DiagnosticsPort,
)
from dandy_ide.domain.settings import DEFAULT_REFRESH_RATE, MINIMUM_UI_SCALE, WorkspaceSettings
from dandy_ide.domain.theme import DEFAULT_MODE, Theme, build_theme, normalize_mode, parse_overrides
from dandy_ide.domain.workspace import (
    PANEL_IDS,
    DiagramModalState,
    InspectableBlock,
    PendingInspectorAdvance,
    SystemStats,
    Workspace,
)

if TYPE_CHECKING:
    from dandy_ide.application.diagnostics_service import DiagnosticsService
    from dandy_ide.domain.serialization import JsonObject

CONNECTION_REFRESH_SECONDS = 5.0
GIT_CHANGES_REFRESH_SECONDS = 4.0
GIT_BACKGROUND_REFRESH_SECONDS = 8.0
GIT_STATUS_POLL_WAKE_SECONDS = 0.1
NOTICE_DURATION_SECONDS = 4.0
NOTICE_FADE_SECONDS = 0.65


class _NullSoundPlayer:
    def play(self, _event: FeedbackEvent) -> None:
        return None


class _NullDesktopNotifier:
    def notify(self, _notification: Notification) -> None:
        return None


_NOTIFICATION_PREVIEW_COPY: dict[NotificationKind, tuple[str, str, NotificationUrgency]] = {
    NotificationKind.SPEC_COMPLETE: (
        'Spec Complete',
        'All completion criteria validated and passing',
        NotificationUrgency.NORMAL,
    ),
    NotificationKind.PLAN_COMPLETE: (
        'Plan Complete',
        'Execution plan finished all tasks',
        NotificationUrgency.NORMAL,
    ),
    NotificationKind.QUESTIONS_READY: (
        'Questions Ready',
        'Clarifying questions are waiting for your answers',
        NotificationUrgency.NORMAL,
    ),
    NotificationKind.DEVIATION: (
        'Deviation Recorded',
        'A task recorded a deviation that needs attention',
        NotificationUrgency.NORMAL,
    ),
    NotificationKind.DISCOVER_REPLY: (
        'Discover Reply',
        'Your Discover assistant finished responding',
        NotificationUrgency.NORMAL,
    ),
    NotificationKind.ERROR: (
        'Error Alert',
        'A background task halted or reported an error',
        NotificationUrgency.CRITICAL,
    ),
}


class _StaticConnectionMonitor:
    def check(self, _project_root: str) -> ConnectionInfo:
        return ConnectionInfo()


class IdeService:
    def __init__(
        self,
        project_root: str | Path,
        stats_repository: StatsRepository,
        tree_repository: FileTreeRepository,
        document_repository: DocumentRepository,
        agent_runner: AgentRunner,
        bot_runner: BotRunner,
        code_repository: CodeRepository | None = None,
        image_repository: ImageRepository | None = None,
        attachment_store: ImageAttachmentStore | None = None,
        search_repository: CodeSearchRepository | None = None,
        connection_monitor: ConnectionMonitor | None = None,
        state_repository: StateRepository | None = None,
        settings_repository: SettingsRepository | None = None,
        theme_repository: ThemeRepository | None = None,
        keymap_repository: KeymapRepository | None = None,
        recent_projects_repository: RecentProjectsRepository | None = None,
        llm_config_repository: LlmConfigRepository | None = None,
        code_repository_factory: Callable[[Path], CodeRepository] | None = None,
        state_repository_factory: Callable[[Path], StateRepository] | None = None,
        sound_player: SoundPlayer | None = None,
        desktop_notifier: DesktopNotifier | None = None,
        status_worker: StatusWorker | None = None,
        action_worker: ActionWorker | None = None,
        read_worker: ReadWorker | None = None,
        sentinel_runner: SentinelRunner | None = None,
        usage_monitor: UsageMonitor | None = None,
        workspace_lock: WorkspaceLockPort | None = None,
        diagnostics_factory: Callable[[], DiagnosticsPort] | None = None,
        pty_spawner: PtySpawner | None = None,
        theme: Theme | None = None,
        detected_scale_factor: float = MINIMUM_UI_SCALE,
        detected_theme_mode: str = DEFAULT_MODE,
        detected_refresh_rate: int = DEFAULT_REFRESH_RATE,
        save_debounce_seconds: float = 0.0,
    ) -> None:
        self._state_repository = state_repository
        self._save_debounce_seconds = max(0.0, float(save_debounce_seconds))
        self._state_dirty: bool = False
        self._save_debounce_remaining: float = 0.0
        self._closed: bool = False
        self._quit_requested: bool = False
        self._settings_repository = settings_repository
        self._theme_repository = theme_repository
        self._recent_projects_repository = recent_projects_repository
        self._llm_config_repository = llm_config_repository
        self._code_repository_factory = code_repository_factory
        self._state_repository_factory = state_repository_factory
        self._recent_projects: tuple[str, ...] = (
            recent_projects_repository.load() if recent_projects_repository is not None else ()
        )
        self._agent = agent_runner
        self._bot = bot_runner
        self._attachment_store: ImageAttachmentStore | None = attachment_store
        self._connection_monitor: ConnectionMonitor = (
            connection_monitor or _StaticConnectionMonitor()
        )
        self._usage_monitor: UsageMonitor | None = usage_monitor
        self._workspace_lock: WorkspaceLockPort | None = workspace_lock
        self._diagnostics_factory: Callable[[], DiagnosticsPort] | None = diagnostics_factory
        self._diagnostics_service: DiagnosticsService | None = None
        self._diagnostics_runtime_metrics_provider: Callable[[], dict[str, object]] | None = None
        self._sound_player: SoundPlayer = sound_player or _NullSoundPlayer()
        self._desktop_notifier: DesktopNotifier = desktop_notifier or _NullDesktopNotifier()
        self._window_focused: bool = True
        self._status_worker: StatusWorker | None = status_worker
        self._read_worker: ReadWorker | None = read_worker
        self._last_applied_sequence: int = 0
        self._pending_git_notify: bool = False
        self._connection_elapsed = 0.0
        self._git_changes_elapsed = 0.0
        self._file_reload_elapsed = 0.0
        self.notice: str = ''
        self._notice_remaining: float = 0.0
        self._pending_window_actions: list[str] = []
        self._navigation_history = NavigationHistory()
        self._nav_tx_depth: int = 0
        self._restoring_navigation: bool = False

        settings = self._load_settings(
            detected_scale_factor, detected_theme_mode, detected_refresh_rate
        )
        self._fixed_theme = theme
        self._theme_overrides: dict[str, tuple[int, int, int]] = {}
        self._cached_theme_mode: str | None = None
        self._cached_theme: Theme | None = None
        if theme is None:
            theme_state = theme_repository.load_theme() if theme_repository is not None else {}
            self._theme_overrides = parse_overrides(theme_state.get('colors'))
            self._seed_theme_choice(settings, theme_state)

        self.workspace_service = WorkspaceService(stats_repository, settings=settings)
        self.explorer = ExplorerService(
            tree_repository,
            document_repository,
            code_repository=code_repository,
            image_repository=image_repository,
            search_repository=search_repository,
        )
        self.code = CodeService(code_repository) if code_repository is not None else None
        self.keymap = KeymapService(
            Keymap.from_mapping(keymap_repository.load())
            if keymap_repository is not None
            else Keymap(),
            keymap_repository,
        )
        settings.bind_chord_resolver(self.chord_label)

        self.console = ConsoleService()
        self.git = GitWorkflowService(
            self.explorer,
            self.console,
            self._bot,
            code=self.code,
            action_worker=action_worker,
            hint_lookup=self.chord_hint,
        )
        self.discover = DiscoverService(self._bot, console=self.console.console)
        self.planning = PlanningService(
            self._agent,
            self._bot,
            console=self.console.console,
            head_sha_provider=lambda: self.code.head_sha() if self.code is not None else None,
            sentinel_runner=sentinel_runner,
            challenge_level_provider=lambda: self.settings.challenge_level,
            hint_lookup=self.chord_hint,
        )
        self.palette = PaletteService()

        branch = self.code.current_branch() if self.code is not None else None
        self.project = Project.from_path(project_root, git_branch=branch)
        self.terminal = TerminalService(
            project_root=self.project.root,
            spawner=pty_spawner,
            scrollback_lines=settings.terminal_scrollback_lines,
            default_profile=settings.terminal_shell_profile,
            cursor_blink=settings.terminal_cursor_blink,
            auto_activate_venv=settings.terminal_auto_activate_venv,
        )
        set_terminal_reader = getattr(self._bot, 'set_terminal_reader', None)
        if callable(set_terminal_reader):
            set_terminal_reader(self.terminal.snapshot_for_agent)
        self._sync_terminal_settings()
        self._record_recent_project(self.project.root)
        self._load_state()
        self._sync_runtime_llm_config()
        self.explorer.load_project(
            self.project.root,
            defer_index=self._status_worker is not None,
            defer_git=self._status_worker is not None,
        )
        if self._status_worker is not None:
            self.explorer.explorer.git_changes.is_git_repo = branch is not None
        self.refresh_connection()
        self._surface_startup_notices()

    @property
    def workspace(self) -> Workspace:
        return self.workspace_service.workspace

    @property
    def settings(self) -> WorkspaceSettings:
        return self.workspace_service.settings

    @property
    def stats(self) -> SystemStats:
        return self.workspace_service.stats

    @property
    def agent_metrics(self) -> AgentMetrics:
        return self.workspace.agent_metrics

    @property
    def connection(self) -> ConnectionInfo:
        return self.workspace_service.connection

    @property
    def theme(self) -> Theme:
        if self._fixed_theme is not None:
            return self._fixed_theme
        mode = self.settings.theme_mode
        if self._cached_theme is None or self._cached_theme_mode != mode:
            self._cached_theme = build_theme(mode, self._theme_overrides)
            self._cached_theme_mode = mode
        return self._cached_theme

    @property
    def activity(self) -> list[ActivityBeat]:
        return self.planning.activity

    @property
    def notice_alpha(self) -> float:
        if not self.notice or self._notice_remaining <= 0.0:
            return 0.0
        if self._notice_remaining >= NOTICE_FADE_SECONDS:
            return 1.0
        return max(0.0, min(1.0, self._notice_remaining / NOTICE_FADE_SECONDS))

    def emit(self, event: FeedbackEvent) -> None:
        if self.settings.is_sound_enabled(event):
            self._sound_player.play(event)

    def preview_sound(self, event: FeedbackEvent) -> None:
        """Audition a feedback sound directly (used by the Settings -> Sounds play buttons)."""
        self._sound_player.play(event)

    @property
    def window_focused(self) -> bool:
        return self._window_focused

    def set_window_focused(self, focused: bool) -> None:
        self._window_focused = bool(focused)

    def _project_scoped_notification(self, notification: Notification) -> Notification:
        prefix = f'{self.project.name} — ' if self.project.name else ''
        title = (
            notification.title
            if not prefix or notification.title.startswith(prefix)
            else f'{prefix}{notification.title}'
        )
        return Notification(
            kind=notification.kind,
            title=title,
            body=notification.body,
            urgency=notification.urgency,
        )

    def notify(self, notification: Notification) -> bool:
        """Deliver an OS desktop notification when enabled by settings and focus state."""
        if not self.settings.is_notification_enabled(
            notification.kind, window_focused=self._window_focused
        ):
            return False
        self._desktop_notifier.notify(self._project_scoped_notification(notification))
        return True

    def preview_notification(self, kind: NotificationKind) -> None:
        """Send a sample OS desktop notification directly (Settings -> Notifications test button)."""
        title, body, urgency = _NOTIFICATION_PREVIEW_COPY.get(
            kind,
            ('Notification Test', 'Desktop notifications are working', NotificationUrgency.NORMAL),
        )
        self._desktop_notifier.notify(
            self._project_scoped_notification(
                Notification(kind=kind, title=title, body=body, urgency=urgency)
            )
        )

    def show_notice(self, text: str) -> None:
        self.notice = text
        self._notice_remaining = NOTICE_DURATION_SECONDS

    def _record_recent_project(self, path: str) -> None:
        normalized = str(Path(path).expanduser().resolve())
        if self._recent_projects_repository is not None:
            self._recent_projects = self._recent_projects_repository.record(normalized)
        else:
            existing = [item for item in self._recent_projects if item != normalized]
            self._recent_projects = tuple([normalized, *existing][:12])

    def remove_recent_project(self, path: str) -> bool:
        cleaned = path.strip()
        if not cleaned:
            return False
        before = self._recent_projects
        if self._recent_projects_repository is not None:
            self._recent_projects = self._recent_projects_repository.remove(cleaned)
        else:
            target_keys = self._recent_path_keys(cleaned)
            self._recent_projects = tuple(
                item
                for item in self._recent_projects
                if self._recent_path_keys(item).isdisjoint(target_keys)
            )
        if self._recent_projects == before:
            return False
        self.emit(FeedbackEvent.SELECT)
        return True

    @staticmethod
    def _recent_path_keys(path: str) -> set[str]:
        expanded = Path(path).expanduser()
        keys = {path, str(expanded)}
        with suppress(OSError):
            keys.add(str(expanded.resolve()))
        return keys

    def recent_projects(self, *, include_current: bool = False) -> tuple[str, ...]:
        current = str(Path(self.project.root).resolve())
        if include_current:
            return self._recent_projects
        return tuple(item for item in self._recent_projects if str(Path(item).resolve()) != current)

    def switch_project(self, raw_path: str) -> bool:
        cleaned = raw_path.strip()
        if not cleaned:
            return False
        candidate = Path(cleaned).expanduser()
        if not candidate.is_absolute():
            candidate = Path(self.project.root) / candidate
        try:
            resolved = candidate.resolve()
        except OSError:
            self.show_notice(f'Invalid folder path: {cleaned}')
            self.emit(FeedbackEvent.ERROR)
            return False
        if not resolved.is_dir():
            self.show_notice(f'Folder not found: {cleaned}')
            self.emit(FeedbackEvent.ERROR)
            return False
        if self._workspace_lock is not None and not self._workspace_lock.switch_project(resolved):
            pid_hint = (
                f' (PID {self._workspace_lock.holder_pid})'
                if self._workspace_lock.holder_pid
                else ''
            )
            self.show_notice(f'Project already open in another Dandy IDE window{pid_hint}')
            self.emit(FeedbackEvent.ERROR)
            return False
        if self.planning.is_agent_running:
            self.halt_agent()
        self._flush_state()
        if self._state_repository_factory is not None:
            previous_state_repo = self._state_repository
            if previous_state_repo is not None:
                close_fn = getattr(previous_state_repo, 'close', None)
                if callable(close_fn):
                    close_fn()
            self._state_repository = self._state_repository_factory(resolved)
        new_code_repo = (
            self._code_repository_factory(resolved)
            if self._code_repository_factory is not None
            else None
        )
        self._reset_project_scoped_state()
        self.open_project(resolved, code_repository=new_code_repo, load_persisted_state=True)
        if self._status_worker is not None:
            self.trigger_git_refresh()
        self.workspace.project_dropdown_open = False
        self.workspace.project_reset_confirming = False
        self._flush_state()
        self.show_notice(f'Switched project to {self.project.name}')
        return True

    def _reset_project_scoped_state(self) -> None:
        self.planning.reset()
        self.discover.reset()
        self.explorer.explorer.set_recent_files([])
        self.palette.reset_history()
        self.explorer.set_mode(EXPLORE_MODE_FILES)
        self.workspace.agent_metrics = AgentMetrics()
        self.workspace.inspected_deviation_id = None
        self.workspace.inspected_question_id = None
        self.workspace.inspected_tension_id = None
        self.workspace.tension_counter_draft = ''
        self.workspace.tension_inspector_scroll = 0
        self.workspace.tension_slide.clear()
        self.workspace.pending_tension_advance = None
        self.workspace.inspected_diagram = None
        self.workspace.show_archived_specs = False
        self.workspace.show_archived_chats = False
        self.workspace.spec_plans_expanded = False
        self.workspace.spec_steering_open = False
        self.workspace.pending_spec_rollback_id = None
        self.workspace.agent_config_overrides = {}
        self.workspace.connection_role_picker = None
        self.console.collapse(animated=False)
        if self._usage_monitor is not None:
            self._usage_monitor.reset_cursor()

    def open_project(
        self,
        path: str | Path,
        code_repository: CodeRepository | None = None,
        *,
        load_persisted_state: bool = False,
    ) -> Project:
        if code_repository is not None:
            self.code = CodeService(code_repository)
            self.explorer.set_code_repository(code_repository)
            self.git.set_code_service(self.code)
        branch = self.code.current_branch() if self.code is not None else None
        self.project = Project.from_path(path, git_branch=branch)
        self.terminal.set_project_root(self.project.root)
        self._navigation_history.clear()
        self._record_recent_project(self.project.root)
        if load_persisted_state:
            self._load_state()
        self._sync_runtime_llm_config()
        self.explorer.load_project(
            self.project.root,
            defer_index=self._status_worker is not None,
            defer_git=self._status_worker is not None,
        )
        if self._status_worker is not None:
            self.explorer.explorer.git_changes.is_git_repo = branch is not None
        self.refresh_connection()
        self.emit(FeedbackEvent.SELECT)
        return self.project

    def refresh_connection(self) -> ConnectionInfo:
        self.workspace_service.connection = self._connection_monitor.check(self.project.root)
        return self.workspace_service.connection

    def refresh_stats(self) -> SystemStats:
        return self.workspace_service.refresh_stats()

    def _git_refresh_interval(self) -> float | None:
        if (
            self.explorer.explorer.is_changes_mode
            or self.planning.is_agent_running
            or self.workspace.branch_dropdown_open
        ):
            return GIT_CHANGES_REFRESH_SECONDS
        if self.code is not None and self.explorer.explorer.git_changes.is_git_repo:
            return GIT_BACKGROUND_REFRESH_SECONDS
        return None

    def _should_auto_refresh_git_changes(self) -> bool:
        return self.explorer.explorer.is_changes_mode or self.planning.is_agent_running

    @property
    def can_navigate_back(self) -> bool:
        return self._navigation_history.can_go_back

    def current_navigation_location(self) -> NavigationLocation:
        explorer = self.explorer.explorer
        discover_lib = self.discover.library
        spec = self.planning.library.selected_spec
        viewer_line = max(0, round(explorer.active_scroll_offset))
        return NavigationLocation(
            panel=self.workspace.active_panel,
            explore_mode=explorer.mode,
            explore_focus_area=explorer.focus_area,
            file_path=explorer.selected_file,
            change_key=explorer.git_changes.selected_key,
            commit_sha=explorer.git_changes.selected_commit_sha,
            viewer_line=viewer_line,
            chat_id=discover_lib.selected_chat_id,
            discover_focus_area=discover_lib.focus_area,
            spec_id=spec.id if spec is not None else None,
            spec_focus_area=self.workspace.spec_focus_area,
        )

    @contextmanager
    def navigation_transaction(self) -> Iterator[None]:
        if self._restoring_navigation:
            yield
            return
        is_outer = self._nav_tx_depth == 0
        before = self.current_navigation_location() if is_outer else None
        self._nav_tx_depth += 1
        try:
            yield
        finally:
            self._nav_tx_depth -= 1
            if is_outer and before is not None and not self._restoring_navigation:
                after = self.current_navigation_location()
                self._navigation_history.record_transition(before, after)

    def _restore_navigation_location(
        self, target: NavigationLocation, *, current_panel: str
    ) -> bool:
        if target.panel == 'explore':
            explorer = self.explorer.explorer
            if target.explore_mode == EXPLORE_MODE_FILES:
                self.explorer.set_mode(EXPLORE_MODE_FILES)
                if target.file_path is not None and target.file_path != explorer.selected_file:
                    opened = self.explorer.open_file(target.file_path)
                    if not opened and current_panel == 'explore':
                        return False
                if target.file_path is not None and target.viewer_line > 0:
                    self.explorer.jump_to(target.viewer_line, animated=self.settings.animations)
            elif target.explore_mode == EXPLORE_MODE_CHANGES:
                self.explorer.set_mode(EXPLORE_MODE_CHANGES)
                if target.change_key is not None:
                    selected = self.explorer.select_change(target.change_key)
                    if selected is None and current_panel == 'explore':
                        return False
            elif target.explore_mode == EXPLORE_MODE_HISTORY:
                self.explorer.set_mode(EXPLORE_MODE_HISTORY)
                if target.commit_sha is not None:
                    selected_commit = self.explorer.select_commit(target.commit_sha)
                    if selected_commit is None and current_panel == 'explore':
                        return False
            explorer.focus_area = target.explore_focus_area
            self.select_panel('explore')
            return True

        if target.panel == 'discover':
            if target.chat_id is not None:
                try:
                    chat = self.discover.select_chat(target.chat_id)
                except DandyUsageError:
                    if current_panel == 'discover':
                        return False
                else:
                    if chat.archived:
                        self.workspace.show_archived_chats = True
            self.discover.library.focus_area = target.discover_focus_area
            self.select_panel('discover')
            return True

        if target.panel == 'spec':
            if target.spec_id is not None:
                try:
                    spec = self.planning.select_spec(target.spec_id)
                except DandyUsageError:
                    if current_panel == 'spec':
                        return False
                else:
                    self._reveal_archived_ancestors(spec=spec)
            self.workspace.spec_focus_area = target.spec_focus_area
            self.select_panel('spec')
            return True

        return False

    def navigate_back(self) -> bool:
        if not self._navigation_history.can_go_back:
            return False
        before = self.current_navigation_location()
        self._restoring_navigation = True
        try:
            while True:
                target = self._navigation_history.pop()
                if target is None:
                    return False
                if target.same_target(before):
                    continue
                if not self._restore_navigation_location(target, current_panel=before.panel):
                    continue
                after = self.current_navigation_location()
                if after.same_target(before):
                    continue
                self._save_state()
                if after.panel == before.panel:
                    self.emit(FeedbackEvent.NAVIGATE)
                return True
        finally:
            self._restoring_navigation = False

    def select_panel(self, panel: str) -> bool:
        with self.navigation_transaction():
            changed = self.workspace_service.select_panel(panel)
            if panel == 'discover' and self.discover.library.selected_chat is not None:
                self.discover.library.selected_chat.mark_read()
            if changed:
                self._git_changes_elapsed = 0.0
                if panel == 'explore':
                    self.explorer.refresh_tree()
                    if self._should_auto_refresh_git_changes():
                        self.explorer_refresh_git_changes()
                self.emit(FeedbackEvent.PANEL_SWITCH)
            return changed

    def step_panel(self, delta: int) -> bool:
        with self.navigation_transaction():
            changed = self.workspace_service.step_panel(delta)
            if changed:
                self._git_changes_elapsed = 0.0
                if self.workspace.active_panel == 'explore':
                    self.explorer.refresh_tree()
                    if self._should_auto_refresh_git_changes():
                        self.explorer_refresh_git_changes()
                self.emit(FeedbackEvent.PANEL_SWITCH)
            return changed

    @property
    def keymap_open(self) -> bool:
        return self.settings.open and self.settings.active_top_category() == 'keybindings'

    def toggle_settings(self) -> bool:
        opened = self.workspace_service.toggle_settings()
        self.keymap.cancel_capture()
        if opened:
            self.palette.close()
            self.emit(FeedbackEvent.OPEN_OVERLAY)
        else:
            self.emit(FeedbackEvent.CLOSE_OVERLAY)
        return opened

    def close_settings(self) -> None:
        self.keymap.cancel_capture()
        self.workspace_service.close_settings()
        self.emit(FeedbackEvent.CLOSE_OVERLAY)

    def toggle_project_dropdown(self) -> bool:
        opened = self.workspace_service.toggle_project_dropdown()
        if opened:
            self.keymap.cancel_capture()
            self.palette.close()
            self.workspace.inspected_deviation_id = None
            self.workspace.inspected_question_id = None
            self.workspace.inspected_tension_id = None
            self.emit(FeedbackEvent.OPEN_OVERLAY)
        else:
            self.emit(FeedbackEvent.CLOSE_OVERLAY)
        return opened

    def close_project_dropdown(self) -> None:
        if self.workspace.project_dropdown_open:
            self.workspace_service.close_project_dropdown()
            self.emit(FeedbackEvent.CLOSE_OVERLAY)

    def arm_workspace_reset(self) -> None:
        if self.workspace.project_dropdown_open:
            self.workspace_service.arm_workspace_reset()
            self.emit(FeedbackEvent.SELECT)

    def cancel_workspace_reset(self) -> None:
        if self.workspace.project_reset_confirming:
            self.workspace_service.cancel_workspace_reset()
            self.emit(FeedbackEvent.CLOSE_OVERLAY)

    def reset_workspace(self) -> None:
        self.workspace_service.close_project_dropdown()
        self.workspace_service.close_branch_dropdown()
        self.workspace_service.close_settings()
        self.workspace_service.close_connection_dropdown()
        self.workspace_service.close_system_dropdown()
        self.keymap.cancel_capture()
        self.palette.close()
        self.workspace.inspected_deviation_id = None
        self.workspace.deviation_inspector_scroll = 0
        self.workspace.pending_deviation_advance = None
        self.workspace.inspected_question_id = None
        self.workspace.question_inspector_scroll = 0
        self.workspace.question_slide.clear()
        self.workspace.pending_question_advance = None
        self.workspace.inspected_tension_id = None
        self.workspace.tension_counter_draft = ''
        self.workspace.tension_inspector_scroll = 0
        self.workspace.tension_slide.clear()
        self.workspace.pending_tension_advance = None
        self.workspace.inspected_diagram = None
        self.workspace.spec_detail_scroll = 0
        self.workspace.spec_plans_expanded = False
        self.workspace.spec_steering_open = False
        self.workspace.pending_spec_rollback_id = None
        self.workspace.spec_create_mode = SPEC_MODE_AUTO
        self.clear_spec_pending_images()
        self.workspace.reset_count += 1
        self.workspace.show_archived_chats = False
        self.workspace.show_archived_specs = False
        self.workspace.agent_metrics.reset()
        if self._usage_monitor is not None:
            self._usage_monitor.reset_cursor()
        self.planning.reset()
        self.discover.reset()
        self.console.reset()
        self.explorer.reset(self.project.root)
        self._navigation_history.clear()
        self.workspace_service.select_panel('explore')
        self._save_state()
        self.emit(FeedbackEvent.COMPLETE)
        self.show_notice('Workspace reset')

    def toggle_branch_dropdown(self) -> bool:
        opened = self.workspace_service.toggle_branch_dropdown()
        if opened:
            self.keymap.cancel_capture()
            self.palette.close()
            self.workspace.inspected_deviation_id = None
            self.workspace.inspected_question_id = None
            changes = self.explorer.explorer.git_changes
            changes.pending_stash_switch_branch = None
            changes.pending_delete_branch = None
            changes.pending_drop_stash = None
            changes.branch_dropdown_selected_index = 0
            if self.project.git_branch:
                if self._status_worker is not None and self.code is not None:
                    self.trigger_git_refresh()
                    if self._read_worker is not None:
                        code = self.code
                        self._read_worker.submit(
                            'branches_and_stashes',
                            lambda: (code.list_branches(), code.list_stashes()),
                        )
                else:
                    self.explorer_refresh_git_changes(notify=False)
                    self.explorer.refresh_branches()
                    self.explorer.refresh_stashes()
            elif self._status_worker is not None and self.code is not None:
                self.trigger_git_refresh()
            self.emit(FeedbackEvent.OPEN_OVERLAY)
        else:
            changes = self.explorer.explorer.git_changes
            changes.pending_stash_switch_branch = None
            changes.pending_delete_branch = None
            changes.pending_drop_stash = None
            self.emit(FeedbackEvent.CLOSE_OVERLAY)
        return opened

    def close_branch_dropdown(self) -> None:
        if self.workspace.branch_dropdown_open:
            self.workspace_service.close_branch_dropdown()
            changes = self.explorer.explorer.git_changes
            changes.pending_stash_switch_branch = None
            changes.pending_delete_branch = None
            changes.pending_drop_stash = None
            self.emit(FeedbackEvent.CLOSE_OVERLAY)

    def _close_overlays_for_block_modal(self) -> None:
        self.workspace_service.close_project_dropdown()
        self.workspace_service.close_branch_dropdown()
        self.workspace_service.close_connection_dropdown()
        self.workspace_service.close_system_dropdown()
        self.workspace_service.close_settings()
        self.keymap.cancel_capture()
        self.palette.close()
        self.explorer.explorer.repo_search.close()
        self.workspace.inspected_deviation_id = None
        self.workspace.inspected_question_id = None

    def open_diagram_inspector(self, source: str, title: str = 'Diagram') -> None:
        if not source.strip():
            return
        self._close_overlays_for_block_modal()
        chat_blocks = extract_chat_blocks(self.discover.library.selected_chat)
        matched_index = -1
        for idx, candidate in enumerate(chat_blocks):
            if candidate.source == source:
                matched_index = idx
                break
        if matched_index >= 0:
            chosen = chat_blocks[matched_index]
            self.workspace.inspected_diagram = DiagramModalState(
                source=chosen.source,
                title=chosen.title,
                language=chosen.language,
                is_diagram=chosen.is_diagram,
                blocks=chat_blocks,
                block_index=matched_index,
                show_source=not chosen.is_diagram,
            )
        else:
            fallback = InspectableBlock(
                source=source, title=title or 'Diagram', language='plain', is_diagram=True
            )
            self.workspace.inspected_diagram = DiagramModalState(
                source=fallback.source,
                title=fallback.title,
                language=fallback.language,
                is_diagram=True,
                blocks=(fallback,),
                block_index=0,
                show_source=False,
            )
        self.emit(FeedbackEvent.OPEN_OVERLAY)

    def open_latest_discover_block(self) -> bool:
        chat_blocks = extract_chat_blocks(self.discover.library.selected_chat)
        if not chat_blocks:
            self.show_notice('No blocks in this chat')
            self.emit(FeedbackEvent.ERROR)
            return False
        self._close_overlays_for_block_modal()
        chosen = chat_blocks[0]
        self.workspace.inspected_diagram = DiagramModalState(
            source=chosen.source,
            title=chosen.title,
            language=chosen.language,
            is_diagram=chosen.is_diagram,
            blocks=chat_blocks,
            block_index=0,
            show_source=not chosen.is_diagram,
        )
        self.emit(FeedbackEvent.OPEN_OVERLAY)
        return True

    def step_diagram_inspector(self, delta: int) -> bool:
        state = self.workspace.inspected_diagram
        if state is None:
            return False
        if not state.step_block(delta):
            return False
        self.emit(FeedbackEvent.NAVIGATE)
        return True

    def close_diagram_inspector(self) -> None:
        if self.workspace.inspected_diagram is not None:
            self.workspace.inspected_diagram = None
            self.emit(FeedbackEvent.CLOSE_OVERLAY)

    def pan_diagram_inspector(self, delta_x: float, delta_y: float) -> None:
        state = self.workspace.inspected_diagram
        if state is None:
            return
        state.pan(delta_x, delta_y)

    def zoom_diagram_inspector(self, delta: float) -> None:
        state = self.workspace.inspected_diagram
        if state is None or not state.is_diagram:
            return
        state.adjust_zoom(delta)
        self.emit(FeedbackEvent.SELECT)

    def reset_diagram_inspector_zoom(self) -> None:
        state = self.workspace.inspected_diagram
        if state is None or not state.is_diagram:
            return
        state.reset_view()
        self.emit(FeedbackEvent.SELECT)

    def toggle_diagram_inspector_source(self) -> None:
        state = self.workspace.inspected_diagram
        if state is None or not state.is_diagram:
            return
        state.show_source = not state.show_source
        state.scroll_x = 0.0
        state.scroll_y = 0.0
        self.emit(FeedbackEvent.SELECT)

    def set_debug_runtime_metrics_provider(
        self, provider: Callable[[], dict[str, object]] | None
    ) -> None:
        self._diagnostics_runtime_metrics_provider = provider
        if self._diagnostics_service is not None:
            port = getattr(self._diagnostics_service, '_port', None)
            setter = getattr(port, 'set_runtime_metrics_provider', None)
            if callable(setter):
                setter(provider)

    @property
    def diagnostics(self) -> 'DiagnosticsService':
        if self._diagnostics_service is None:
            from dandy_ide.application.diagnostics_service import DiagnosticsService

            port = self._diagnostics_factory() if self._diagnostics_factory is not None else None
            if port is not None and self._diagnostics_runtime_metrics_provider is not None:
                setter = getattr(port, 'set_runtime_metrics_provider', None)
                if callable(setter):
                    setter(self._diagnostics_runtime_metrics_provider)
            self._diagnostics_service = DiagnosticsService(self, port)
        return self._diagnostics_service

    def toggle_debug_inspector(self) -> bool:
        return self.diagnostics.toggle()

    def open_debug_inspector(self) -> None:
        self.diagnostics.open()

    def close_debug_inspector(self) -> None:
        if self.workspace.debug_inspector is not None:
            self.diagnostics.close()

    def _apply_git_feedback(self, feedback: GitFeedback) -> bool:
        if feedback.open_branch_dropdown and not self.workspace.branch_dropdown_open:
            self.workspace_service.toggle_branch_dropdown()
        elif feedback.close_branch_dropdown and self.workspace.branch_dropdown_open:
            self.workspace_service.close_branch_dropdown()

        if feedback.open_changes:
            self.select_panel('explore')
            self.explorer.explorer.set_mode(EXPLORE_MODE_CHANGES)

        if self._status_worker is not None and (
            feedback.refresh_branch or feedback.refresh_changes
        ):
            self.trigger_git_refresh()
            if feedback.refresh_branch and self._read_worker is not None and self.code is not None:
                code = self.code
                self._read_worker.submit(
                    'branches_and_stashes', lambda: (code.list_branches(), code.list_stashes())
                )
        else:
            if feedback.refresh_branch and self.code is not None:
                self.project = Project.from_path(
                    self.project.root, git_branch=self.code.current_branch()
                )
                self.explorer.explorer.git_changes.ahead_behind = self.code.ahead_behind()
                if self.workspace.branch_dropdown_open:
                    self.explorer.refresh_branches()
                    self.explorer.refresh_stashes()
            if feedback.refresh_branch or feedback.refresh_changes:
                self.explorer.refresh_tree()
            if feedback.refresh_changes:
                self.explorer.refresh_git_changes()
        if feedback.refresh_history and self.explorer.explorer.is_history_mode:
            self._trigger_history_refresh()
        if feedback.notice:
            self.show_notice(feedback.notice)
        if feedback.event is not None:
            self.emit(feedback.event)
        return feedback.ok

    def _trigger_history_refresh(self, *, limit: int | None = None) -> None:
        target_limit = (
            limit if limit is not None else self.explorer.explorer.git_changes.history_limit
        )
        self.explorer.explorer.git_changes.history_limit = target_limit
        if self._read_worker is not None and self.code is not None:
            code = self.code
            self._read_worker.submit(
                'history_log', lambda: (target_limit, code.log(limit=target_limit + 1))
            )
            return
        self.explorer.refresh_history(limit=target_limit)

    def _trigger_commit_detail_load(self, sha: str) -> None:
        if self._read_worker is not None and self.code is not None:
            code = self.code
            self._read_worker.submit('commit_detail', lambda: (sha, code.show_commit_detail(sha)))
            return
        self.explorer.load_selected_commit()

    def _trigger_blame_refresh(self) -> None:
        changes = self.explorer.explorer.git_changes
        if not changes.show_blame:
            changes.blame_lines = {}
            return
        selected_file = self.explorer.explorer.selected_file
        root = self.explorer.explorer.root
        if selected_file is None or root is None or self.code is None or not changes.is_git_repo:
            changes.blame_lines = {}
            return
        try:
            relative_path = Path(selected_file).relative_to(Path(root.path)).as_posix()
        except ValueError:
            changes.blame_lines = {}
            return
        if self._read_worker is not None:
            code = self.code
            self._read_worker.submit('blame', lambda: (selected_file, code.blame(relative_path)))
            return
        self.explorer.refresh_open_file_blame()

    def git_init_repo(self) -> bool:
        return self._apply_git_feedback(self.git.init_repo())

    def git_stage_path(self, path: str) -> bool:
        return self._apply_git_feedback(self.git.stage_path(path))

    def git_unstage_path(self, path: str) -> bool:
        return self._apply_git_feedback(self.git.unstage_path(path))

    def git_toggle_stage_selected(self) -> bool:
        return self._apply_git_feedback(self.git.toggle_stage_selected())

    def git_stage_all(self) -> bool:
        return self._apply_git_feedback(self.git.stage_all())

    def git_unstage_all(self) -> bool:
        return self._apply_git_feedback(self.git.unstage_all())

    def git_arm_discard_selected(self) -> bool:
        return self._apply_git_feedback(self.git.arm_discard_selected())

    def git_arm_discard_key(self, key: str) -> bool:
        return self._apply_git_feedback(self.git.arm_discard_key(key))

    def git_cancel_discard(self) -> None:
        self.git.cancel_discard()

    def git_confirm_discard(self) -> bool:
        return self._apply_git_feedback(self.git.confirm_discard())

    def git_toggle_stage_hunk(self, hunk_ordinal: int) -> bool:
        return self._apply_git_feedback(self.git.toggle_stage_hunk(hunk_ordinal))

    def git_toggle_stage_current_hunk(self) -> bool:
        return self._apply_git_feedback(self.git.toggle_stage_current_hunk())

    def git_toggle_stage_selected_lines(self) -> bool:
        return self._apply_git_feedback(self.git.toggle_stage_selected_lines())

    def git_arm_discard_hunk(self, hunk_ordinal: int) -> bool:
        return self._apply_git_feedback(self.git.arm_discard_hunk(hunk_ordinal))

    def git_arm_discard_current_hunk(self) -> bool:
        return self._apply_git_feedback(self.git.arm_discard_current_hunk())

    def git_resolve_conflict(self, path: str, strategy: str) -> bool:
        return self._apply_git_feedback(self.git.resolve_conflict(path, strategy))

    def git_toggle_amend(self) -> bool:
        return self._apply_git_feedback(self.git.toggle_amend_mode())

    def git_set_commit_message(self, message: str) -> None:
        self.explorer.explorer.git_changes.commit_message = message

    def git_draft_commit_message(self) -> bool:
        spec = self.planning.library.selected_spec
        plan = self.planning.library.selected_plan
        context_parts: list[str] = [f'Project: {self.project.name}']
        if spec is not None:
            context_parts.append(f'Spec: {spec.title}')
        if plan is not None:
            context_parts.append(f'Plan: {plan.name}')
        return self._apply_git_feedback(self.git.start_ai_commit_message('; '.join(context_parts)))

    def git_commit(
        self,
        message: str | None = None,
        *,
        stage_all_if_empty: bool = True,
        amend: bool | None = None,
    ) -> bool:
        return self._apply_git_feedback(
            self.git.commit(message, stage_all_if_empty=stage_all_if_empty, amend=amend)
        )

    def git_arm_undo_last_commit(self) -> bool:
        return self._apply_git_feedback(self.git.arm_undo_last_commit())

    def git_undo_last_commit(self) -> bool:
        return self._apply_git_feedback(self.git.undo_last_commit())

    def git_checkout_branch(self, name: str, *, stash_first: bool = False) -> bool:
        return self._apply_git_feedback(self.git.checkout_branch(name, stash_first=stash_first))

    def git_cancel_stash_switch(self) -> None:
        self.explorer.explorer.git_changes.pending_stash_switch_branch = None
        self.emit(FeedbackEvent.NAVIGATE)

    def git_create_branch(self, name: str) -> bool:
        return self._apply_git_feedback(self.git.create_branch(name))

    def git_create_branch_at_commit(self, sha: str, name: str | None = None) -> bool:
        branch_name = name or f'from-{sha[:7]}'
        return self._apply_git_feedback(self.git.create_branch_at(branch_name, sha))

    def git_arm_delete_branch(self, name: str) -> None:
        changes = self.explorer.explorer.git_changes
        if changes.pending_delete_branch == name:
            self.git_delete_branch(name)
            return
        changes.pending_delete_branch = name
        self.show_notice(f"Click × again to delete branch '{name}'")
        self.emit(FeedbackEvent.DEVIATION)

    def git_delete_branch(self, name: str, *, force: bool = False) -> bool:
        return self._apply_git_feedback(self.git.delete_branch(name, force=force))

    def git_merge_branch(self, name: str) -> bool:
        return self._apply_git_feedback(self.git.merge_branch(name))

    def git_rebase_branch(self, name: str) -> bool:
        return self._apply_git_feedback(self.git.rebase_branch(name))

    def git_abort_operation(self) -> bool:
        return self._apply_git_feedback(self.git.abort_operation())

    def git_continue_operation(self) -> bool:
        return self._apply_git_feedback(self.git.continue_operation())

    def git_create_spec_branch(self) -> bool:
        spec = self.planning.library.selected_spec
        if spec is None:
            self.show_notice('Select a Spec first to create a spec branch')
            self.emit(FeedbackEvent.ERROR)
            return False
        return self._apply_git_feedback(self.git.create_spec_branch(spec.title))

    def git_fetch(self) -> bool:
        return self._apply_git_feedback(self.git.fetch())

    def git_pull(self, *, rebase: bool = False) -> bool:
        return self._apply_git_feedback(self.git.pull(rebase=rebase))

    def git_push(self, *, force_with_lease: bool = False) -> bool:
        return self._apply_git_feedback(self.git.push(force_with_lease=force_with_lease))

    def git_stash(self, message: str = '') -> bool:
        return self._apply_git_feedback(self.git.stash(message))

    def git_stash_pop(self, ref: str = '') -> bool:
        return self._apply_git_feedback(self.git.stash_pop(ref))

    def git_stash_apply(self, ref: str = '') -> bool:
        return self._apply_git_feedback(self.git.stash_apply(ref))

    def git_arm_drop_stash(self, ref: str) -> None:
        changes = self.explorer.explorer.git_changes
        if changes.pending_drop_stash == ref:
            self.git_stash_drop(ref)
            return
        changes.pending_drop_stash = ref
        self.show_notice(f'Click × again to drop {ref}')
        self.emit(FeedbackEvent.DEVIATION)

    def git_stash_drop(self, ref: str) -> bool:
        return self._apply_git_feedback(self.git.stash_drop(ref))

    def git_preview_stash(self, ref: str) -> bool:
        if self.code is None:
            return False
        self.select_panel('explore')
        self.explorer.explorer.set_mode(EXPLORE_MODE_CHANGES)
        self.explorer.explorer.git_changes.show_diff = True
        self.close_branch_dropdown()
        if self._read_worker is not None:
            code = self.code
            self._read_worker.submit('stash_show', lambda: (ref, code.stash_show(ref)))
            self.show_notice(f'Loading {ref}…')
            self.emit(FeedbackEvent.SELECT)
            return True
        try:
            diff_text = self.code.stash_show(ref)
        except Exception as error:
            # Declared UI boundary (verified-live): malformed stash refs surface as notices.
            self.show_notice(str(error))
            self.emit(FeedbackEvent.ERROR)
            return False
        self.explorer.preview_stash_diff(ref, diff_text)
        self.show_notice(f'Previewing {ref}')
        self.emit(FeedbackEvent.SELECT)
        return True

    def git_revert_commit(self, sha: str) -> bool:
        return self._apply_git_feedback(self.git.revert_commit(sha))

    def git_cherry_pick(self, sha: str) -> bool:
        return self._apply_git_feedback(self.git.cherry_pick(sha))

    def git_set_branch_dropdown_tab(self, tab: str) -> None:
        changes = self.explorer.explorer.git_changes
        changes.branch_dropdown_tab = tab
        changes.branch_dropdown_selected_index = 0
        changes.branch_dropdown_scroll = 0
        changes.pending_delete_branch = None
        changes.pending_drop_stash = None
        if tab == 'stashes' and self.code is not None and not changes.stashes:
            self.explorer.refresh_stashes()
        self.emit(FeedbackEvent.NAVIGATE)

    def explorer_toggle_diff_side_by_side(self) -> bool:
        split = self.explorer.explorer.git_changes.toggle_diff_side_by_side()
        self._save_state()
        self.show_notice('Side-by-side diff' if split else 'Unified diff')
        self.emit(FeedbackEvent.SELECT)
        return split

    def explorer_toggle_blame(self) -> bool:
        changes = self.explorer.explorer.git_changes
        changes.show_blame = not changes.show_blame
        if changes.show_blame:
            self._trigger_blame_refresh()
            self.show_notice('Inline git blame enabled')
        else:
            changes.blame_lines = {}
            self.show_notice('Inline git blame hidden')
        self.emit(FeedbackEvent.SELECT)
        return changes.show_blame

    def explorer_peek_gutter_hunk(self, line_number: int) -> bool:
        hunk = self.explorer.peek_gutter_hunk(line_number)
        self.emit(FeedbackEvent.SELECT if hunk is not None else FeedbackEvent.NAVIGATE)
        return hunk is not None

    def explorer_close_gutter_peek(self) -> None:
        if self.explorer.explorer.peeked_gutter_hunk_line is not None:
            self.explorer.explorer.peeked_gutter_hunk_line = None
            self.emit(FeedbackEvent.CLOSE_OVERLAY)

    def explorer_jump_gutter_hunk(self, direction: int) -> int | None:
        target_line = self.explorer.jump_gutter_hunk(direction, animated=self.settings.animations)
        if target_line is not None:
            self.emit(FeedbackEvent.NAVIGATE)
        else:
            self.show_notice('No git changes in this file')
            self.emit(FeedbackEvent.ERROR)
        return target_line

    def explorer_revert_peeked_gutter_hunk(self) -> bool:
        hunk = self.explorer.active_peeked_gutter_hunk()
        selected_file = self.explorer.explorer.selected_file
        if hunk is None or not selected_file:
            return False
        if self.explorer.explorer.is_dirty:
            self.show_notice('Save or discard unsaved edits before reverting hunk')
            self.emit(FeedbackEvent.ERROR)
            return False
        ok = self._apply_git_feedback(
            self.git.revert_gutter_hunk(hunk.raw_patch, Path(selected_file).name)
        )
        if ok:
            self.explorer.explorer.peeked_gutter_hunk_line = None
            self.explorer.open_file(selected_file, preserve_scroll=True)
        return ok

    def explorer_open_change_path_in_files(self, relative_path: str) -> bool:
        opened = self.explorer.open_change_path_in_files(relative_path)
        if opened:
            self.explorer.explorer.focus_area = 'viewer'
            self.emit(FeedbackEvent.SELECT)
        else:
            self.emit(FeedbackEvent.ERROR)
        return opened

    def explorer_select_commit_file(self, path: str | None) -> None:
        self.explorer.select_commit_file(path)
        self.emit(FeedbackEvent.SELECT)

    def explorer_load_more_history(self) -> None:
        next_limit = self.explorer.explorer.git_changes.history_limit + 200
        self._trigger_history_refresh(limit=next_limit)
        self.emit(FeedbackEvent.NAVIGATE)

    def on_window_focus_gained(self) -> None:
        self._window_focused = True
        if self.code is not None:
            self.trigger_git_refresh()
            if self.explorer.explorer.is_history_mode:
                self._trigger_history_refresh()

    def explorer_toggle_history(self) -> str:
        with self.navigation_transaction():
            self.select_panel('explore')
            explorer = self.explorer.explorer
            if explorer.is_history_mode:
                return_mode = (
                    explorer.history_return_mode
                    if explorer.history_return_mode in (EXPLORE_MODE_FILES, EXPLORE_MODE_CHANGES)
                    else EXPLORE_MODE_FILES
                )
                chosen = self.explorer.explorer.set_mode(return_mode)
                if chosen == EXPLORE_MODE_CHANGES:
                    self.trigger_git_refresh()
                explorer.focus_area = (
                    explorer.history_return_focus_area
                    if explorer.history_return_focus_area in ('tree', 'viewer')
                    else 'tree'
                )
            else:
                explorer.history_return_mode = (
                    explorer.mode
                    if explorer.mode in (EXPLORE_MODE_FILES, EXPLORE_MODE_CHANGES)
                    else EXPLORE_MODE_FILES
                )
                explorer.history_return_focus_area = (
                    explorer.focus_area if explorer.focus_area in ('tree', 'viewer') else 'tree'
                )
                chosen = self.explorer.explorer.set_mode(EXPLORE_MODE_HISTORY)
                self._trigger_history_refresh()
                explorer.focus_area = 'tree'
            self.emit(FeedbackEvent.SELECT)
            return chosen

    def explorer_select_commit(self, sha: str) -> bool:
        with self.navigation_transaction():
            async_load = self._read_worker is not None and self.code is not None
            selected = self.explorer.select_commit(sha, load_detail=not async_load)
            if selected is not None and async_load:
                self._trigger_commit_detail_load(selected.sha)
            self.emit(FeedbackEvent.SELECT if selected is not None else FeedbackEvent.ERROR)
            return selected is not None

    def explorer_move_commit(self, delta: int) -> bool:
        with self.navigation_transaction():
            async_load = self._read_worker is not None and self.code is not None
            selected = self.explorer.move_commit_selection(delta, load_detail=not async_load)
            if selected is not None:
                if async_load:
                    self._trigger_commit_detail_load(selected.sha)
                self.emit(FeedbackEvent.NAVIGATE)
                return True
            return False

    def _seed_llm_drafts(self) -> LlmConfigValues:
        if self._llm_config_repository is not None:
            values = self._llm_config_repository.load(self.project.root)
        else:
            models = dict(self.connection.models)
            values = LlmConfigValues(
                host='' if self.connection.host == '(unset)' else self.connection.host,
                api_key='',
                default_model=models.get('DEFAULT', ''),
                thinking_model=models.get('THINKING', '') or models.get('DEFAULT', ''),
            )
        self.workspace.llm_draft_host = values.host
        self.workspace.llm_draft_api_key = values.api_key
        self.workspace.llm_draft_default_model = values.default_model
        self.workspace.llm_draft_thinking_model = values.thinking_model
        return values

    def toggle_connection_dropdown(self) -> bool:
        opened = self.workspace_service.toggle_connection_dropdown()
        if opened:
            self.keymap.cancel_capture()
            self.palette.close()
            self.workspace.inspected_deviation_id = None
            self.workspace.inspected_question_id = None
            info = self.refresh_connection()
            self._seed_llm_drafts()
            self.workspace.connection_role_picker = None
            self.workspace.connection_editing = info.status != ConnectionStatus.CONNECTED
            self.emit(FeedbackEvent.OPEN_OVERLAY)
        else:
            self.workspace.connection_editing = False
            self.workspace.connection_role_picker = None
            self.workspace.llm_draft_api_key = ''
            self.emit(FeedbackEvent.CLOSE_OVERLAY)
        return opened

    def toggle_connection_editing(self, editing: bool | None = None) -> bool:
        target = (not self.workspace.connection_editing) if editing is None else editing
        if target:
            self._seed_llm_drafts()
            self.workspace.connection_role_picker = None
        self.workspace.connection_editing = target
        self.emit(FeedbackEvent.NAVIGATE)
        return target

    def _sync_runtime_llm_config(self) -> None:
        if self._llm_config_repository is None:
            return
        applier = getattr(self._llm_config_repository, 'apply_workspace_overrides', None)
        if callable(applier):
            applier(self.project.root, dict(self.workspace.agent_config_overrides))

    def _prune_stale_role_overrides(self, info: ConnectionInfo) -> bool:
        available = {name for name, _ in info.available_configs}
        if not available:
            return False
        changed = False
        for role, target in list(self.workspace.agent_config_overrides.items()):
            if target is not None and target not in available:
                del self.workspace.agent_config_overrides[role]
                changed = True
        return changed

    def effective_role_assignment(self, role: str) -> tuple[str | None, bool, str]:
        """Return ``(config_name_or_none, is_workspace_override, model_name)`` for ``role``."""
        upper_role = role.upper()
        info = self.connection
        model_by_config = dict(info.available_configs)
        default_map = dict(info.default_agent_config)
        if upper_role in self.workspace.agent_config_overrides:
            override = self.workspace.agent_config_overrides[upper_role]
            if override is None and upper_role in OPTIONAL_AGENT_ROLES:
                return (None, True, '')
            if isinstance(override, str) and (not model_by_config or override in model_by_config):
                return (override, True, model_by_config.get(override, ''))
        default_cfg = default_map.get(upper_role)
        if default_cfg is None:
            return (None, False, '')
        return (default_cfg, False, model_by_config.get(default_cfg, ''))

    def toggle_connection_role_picker(self, role: str) -> str | None:
        upper_role = role.upper()
        if upper_role not in AGENT_ROLES:
            return None
        if self.workspace.connection_role_picker == upper_role:
            self.workspace.connection_role_picker = None
        else:
            self.workspace.connection_role_picker = upper_role
        self.emit(FeedbackEvent.NAVIGATE)
        return self.workspace.connection_role_picker

    def set_workspace_role_config(self, role: str, config_name: str | None) -> bool:
        upper_role = role.upper()
        if upper_role not in AGENT_ROLES:
            return False
        if config_name is None:
            if upper_role not in OPTIONAL_AGENT_ROLES:
                return False
            self.workspace.agent_config_overrides[upper_role] = None
            label = 'Disabled'
        else:
            cleaned = sanitize_agent_config_overrides({upper_role: config_name}).get(upper_role)
            if not cleaned:
                return False
            self.workspace.agent_config_overrides[upper_role] = cleaned
            label = cleaned
        self.workspace.connection_role_picker = None
        self._sync_runtime_llm_config()
        self._save_state()
        self.show_notice(f'Workspace {upper_role.title()} model → {label}')
        self.emit(FeedbackEvent.SELECT)
        return True

    def clear_workspace_role_config(self, role: str) -> bool:
        upper_role = role.upper()
        removed = self.workspace.agent_config_overrides.pop(upper_role, '__MISSING__')
        self.workspace.connection_role_picker = None
        if removed == '__MISSING__':
            return False
        self._sync_runtime_llm_config()
        self._save_state()
        self.show_notice(f'Workspace {upper_role.title()} model → Config default')
        self.emit(FeedbackEvent.SELECT)
        return True

    def reset_workspace_role_configs(self) -> bool:
        if not self.workspace.agent_config_overrides:
            return False
        self.workspace.agent_config_overrides.clear()
        self.workspace.connection_role_picker = None
        self._sync_runtime_llm_config()
        self._save_state()
        self.show_notice('Workspace models reset to config defaults')
        self.emit(FeedbackEvent.SELECT)
        return True

    def reload_llm_config(self, *, announce: bool = True) -> ConnectionInfo:
        info = self.refresh_connection()
        if self._prune_stale_role_overrides(info):
            self._save_state()
        self._sync_runtime_llm_config()
        if announce:
            count = len(info.available_configs)
            self.show_notice(
                f'Reloaded LLM config ({count} model config{"s" if count != 1 else ""})'
            )
            self.emit(FeedbackEvent.SELECT)
        return info

    def open_global_dandy_config(self) -> bool:
        if self._llm_config_repository is None:
            return False
        ensurer = getattr(self._llm_config_repository, 'ensure_global_json_config', None)
        if not callable(ensurer):
            return False
        try:
            config_path = ensurer()
        except OSError as error:
            self.show_notice(f'Could not open global dandy.json: {error}')
            self.emit(FeedbackEvent.ERROR)
            return False
        self.workspace_service.close_connection_dropdown()
        self.workspace.connection_editing = False
        self.select_panel('explore')
        self.explorer.set_mode(EXPLORE_MODE_FILES)
        self.explorer.open_file(str(config_path))
        self.explorer.begin_edit()
        save_key = self.chord_hint('editor_save')
        save_hint = f'save ({save_key})' if save_key else 'save'
        self.show_notice(f'Opened ~/.config/dandy/dandy.json — {save_hint} to reload')
        self.emit(FeedbackEvent.SELECT)
        return True

    def save_llm_config(
        self,
        *,
        host: str | None = None,
        api_key: str | None = None,
        default_model: str | None = None,
        thinking_model: str | None = None,
    ) -> ConnectionInfo:
        if host is not None:
            self.workspace.llm_draft_host = host
        if api_key is not None:
            self.workspace.llm_draft_api_key = api_key
        if default_model is not None:
            self.workspace.llm_draft_default_model = default_model
        if thinking_model is not None:
            self.workspace.llm_draft_thinking_model = thinking_model
        values = LlmConfigValues(
            host=self.workspace.llm_draft_host.strip(),
            api_key=self.workspace.llm_draft_api_key.strip(),
            default_model=self.workspace.llm_draft_default_model.strip(),
            thinking_model=(
                self.workspace.llm_draft_thinking_model.strip()
                or self.workspace.llm_draft_default_model.strip()
            ),
        )
        if self._llm_config_repository is not None:
            try:
                self._llm_config_repository.save(values)
            except OSError as error:
                self.show_notice(f'Failed to save LLM config: {error}')
                self.emit(FeedbackEvent.ERROR)
                return self.connection
        info = self.reload_llm_config(announce=False)
        if info.status == ConnectionStatus.CONNECTED:
            self.workspace.connection_editing = False
            self.show_notice(f'Saved credentials to ~/.config/dandy/.env ({info.provider})')
            self.emit(FeedbackEvent.SELECT)
        else:
            self.show_notice('Saved config — still disconnected; check host/key')
            self.emit(FeedbackEvent.ERROR)
        return info

    def toggle_system_dropdown(self) -> bool:
        opened = self.workspace_service.toggle_system_dropdown()
        if opened:
            self.keymap.cancel_capture()
            self.palette.close()
            self.workspace.inspected_deviation_id = None
            self.workspace.inspected_question_id = None
            self.refresh_stats()
            self.emit(FeedbackEvent.OPEN_OVERLAY)
        else:
            self.emit(FeedbackEvent.CLOSE_OVERLAY)
        return opened

    def toggle_keymap_panel(self) -> bool:
        if self.keymap_open:
            self.close_keymap_panel()
            return False
        self.open_keymap_panel()
        return self.keymap_open

    def open_keymap_panel(self) -> None:
        if not self.settings.open:
            self.workspace_service.toggle_settings()
        self.workspace_service.close_project_dropdown()
        self.workspace_service.close_branch_dropdown()
        self.workspace_service.close_connection_dropdown()
        self.workspace_service.close_system_dropdown()
        self.palette.close()
        self.workspace.inspected_deviation_id = None
        self.workspace.inspected_question_id = None
        self.keymap.cancel_capture()
        if self.settings.holds('keybindings') is not None:
            self.settings.select_group('keybindings')
            self.settings.focus_rows()
        self.emit(FeedbackEvent.OPEN_OVERLAY)

    def close_keymap_panel(self) -> None:
        self.keymap.cancel_capture()
        if self.settings.open:
            self.workspace_service.close_settings()
        self.emit(FeedbackEvent.CLOSE_OVERLAY)

    def _sync_terminal_settings(self) -> None:
        self.terminal.apply_settings(
            shell_profile=self.settings.terminal_shell_profile,
            scrollback_lines=self.settings.terminal_scrollback_lines,
            cursor_style=self.settings.terminal_cursor_style,
            cursor_blink=self.settings.terminal_cursor_blink,
            auto_activate_venv=self.settings.terminal_auto_activate_venv,
        )

    def open_agent_console_in_debug(self) -> None:
        from dandy_ide.domain.diagnostics.models import DEBUG_TAB_CONSOLE

        self.diagnostics.open()
        self.diagnostics.select_tab(DEBUG_TAB_CONSOLE)

    def toggle_terminal(self, open_state: bool | None = None) -> bool:
        animated = self.settings.animations
        if open_state is None:
            opened = self.terminal.toggle(animated=animated)
        elif open_state:
            self.terminal.open(animated=animated, focus=True, ensure_tab=True)
            opened = True
        else:
            self.terminal.collapse(animated=animated)
            opened = False
        self.emit(FeedbackEvent.OPEN_OVERLAY if opened else FeedbackEvent.CLOSE_OVERLAY)
        return opened

    def set_terminal_height(self, height: int) -> int:
        actual = self.terminal.set_height(height)
        self._save_state(immediate=False)
        return actual

    def toggle_terminal_maximized(self) -> bool:
        maximized = self.terminal.toggle_maximized()
        self.emit(FeedbackEvent.SELECT)
        return maximized

    def open_terminal_in_directory(self, directory: str, *, new_tab: bool = True) -> None:
        self.terminal.open_in_directory(directory, new_tab=new_tab)
        self.emit(FeedbackEvent.OPEN_OVERLAY)

    def run_file_in_terminal(self, file_path: str) -> None:
        self.terminal.run_file(file_path)
        self.emit(FeedbackEvent.CREATE)
        self.show_notice(f'Running {Path(file_path).name} in terminal')

    def run_just_recipe_in_terminal(self, recipe_name: str, args: Sequence[str] = ()) -> str | None:
        if not is_valid_just_recipe_name(recipe_name):
            self.show_notice(f'Invalid just recipe: {recipe_name}')
            self.emit(FeedbackEvent.ERROR)
            return None
        cleaned_args = [str(arg) for arg in args if str(arg).strip()]
        matching = next(
            (
                recipe
                for recipe in discover_just_recipes(self.project.root)
                if recipe.name == recipe_name
            ),
            None,
        )
        execute = bool(cleaned_args) or matching is None or not matching.has_required_parameters
        if cleaned_args:
            if sys.platform == 'win32':
                quoted_args = ' '.join(
                    f'"{arg.replace(chr(34), chr(92) + chr(34))}"'
                    if any(character.isspace() for character in arg)
                    else arg
                    for arg in cleaned_args
                )
            else:
                quoted_args = ' '.join(shlex.quote(arg) for arg in cleaned_args)
            command = f'just {recipe_name} {quoted_args}'
        else:
            command = f'just {recipe_name}'
        tab_title = f'just {recipe_name}'
        self.terminal.run_command_in_new_tab(
            command, title=tab_title, execute=execute, animated=self.settings.animations
        )
        self.emit(FeedbackEvent.CREATE)
        notice = (
            f'Running {command} in new terminal'
            if execute
            else f'Prepared {command} in new terminal — enter arguments'
        )
        self.show_notice(notice)
        return notice

    def open_terminal_link(self, target_path: str, *, line_number: int | None = None) -> bool:
        try:
            resolved = Path(target_path).resolve()
            root = Path(self.project.root).resolve()
        except OSError:
            return False
        if not resolved.is_file() or not resolved.is_relative_to(root):
            return False
        self.terminal.blur()
        self.select_panel('explore')
        self.explorer.set_mode(EXPLORE_MODE_FILES)
        self.explorer_open_file(str(resolved))
        if line_number is not None and line_number > 0:
            self.explorer.submit_goto_line(str(line_number))
        self.emit(FeedbackEvent.SELECT)
        return True

    def toggle_agent_console(self, open_state: bool | None = None) -> bool:
        animated = self.settings.animations
        if open_state is None:
            opened = self.console.toggle(animated=animated)
        elif open_state:
            self.console.expand(animated=animated)
            opened = True
        else:
            self.console.collapse(animated=animated)
            opened = False
        self.emit(FeedbackEvent.OPEN_OVERLAY if opened else FeedbackEvent.CLOSE_OVERLAY)
        return opened

    def set_agent_console_height(self, height: int) -> int:
        actual = self.console.set_height(height)
        self._save_state(immediate=False)
        return actual

    def set_agent_console_filter(self, filter_name: str) -> str:
        chosen = self.console.set_filter(filter_name)
        self.emit(FeedbackEvent.NAVIGATE)
        return chosen

    def cycle_agent_console_filter(self) -> str:
        chosen = self.console.cycle_filter()
        self.emit(FeedbackEvent.NAVIGATE)
        return chosen

    def clear_agent_console(self) -> None:
        self.console.clear()
        self.emit(FeedbackEvent.SELECT)

    def scroll_agent_console(self, delta: float, visible_rows: int) -> None:
        self.console.scroll(delta, visible_rows, animated=self.settings.animations)

    def toggle_agent_console_follow(self, visible_rows: int) -> bool:
        following = self.console.toggle_follow(visible_rows, animated=self.settings.animations)
        self.emit(FeedbackEvent.SELECT)
        return following

    def _reveal_archived_ancestors(
        self,
        *,
        spec: Specification | None = None,
        plan: Plan | None = None,
        task: Task | None = None,
    ) -> None:
        _ = (plan, task)
        if spec is not None and spec.archived:
            self.workspace.show_archived_specs = True

    def jump_to_console_entry(self, entry: ConsoleEntry) -> bool:
        try:
            if entry.task_id is not None:
                spec, plan, task = self.planning.library.locate_task(entry.task_id)
                self._reveal_archived_ancestors(spec=spec, plan=plan, task=task)
                self.planning.select_task(entry.task_id)
                self.workspace.spec_plans_expanded = True
                self.select_panel('spec')
                self.set_spec_focus_area('detail')
                self.emit(FeedbackEvent.SELECT)
                return True
            if entry.plan_id is not None:
                spec, plan = self.planning.library.locate_plan(entry.plan_id)
                self._reveal_archived_ancestors(spec=spec, plan=plan)
                self.planning.select_plan(entry.plan_id)
                self.workspace.spec_plans_expanded = True
                self.select_panel('spec')
                self.set_spec_focus_area('detail')
                self.emit(FeedbackEvent.SELECT)
                return True
        except DandyUsageError:
            return False
        return False

    def open_command_palette(self, category: PaletteCategory | None = None) -> None:
        self.workspace_service.close_settings()
        self.workspace_service.close_project_dropdown()
        self.workspace_service.close_branch_dropdown()
        self.workspace_service.close_connection_dropdown()
        self.workspace_service.close_system_dropdown()
        self.keymap.cancel_capture()
        self.workspace.inspected_deviation_id = None
        self.workspace.inspected_question_id = None
        items = self.palette.build_items(
            self.explorer.explorer,
            self.planning.library,
            self.settings,
            self.keymap.keymap,
            self.project.root,
            discover=self.discover.library,
            recent_projects=self.recent_projects(),
            active_panel=self.workspace.active_panel,
        )
        self.palette.open(items, category=category)
        self.emit(FeedbackEvent.OPEN_OVERLAY)

    def close_command_palette(self) -> None:
        self.palette.close()
        self.emit(FeedbackEvent.CLOSE_OVERLAY)

    def palette_set_query(self, query: str, cursor: int | None = None) -> None:
        self.palette.set_query(query, cursor=cursor)

    def palette_set_cursor(self, cursor: int, *, extend_selection: bool = False) -> None:
        self.palette.set_cursor(cursor, extend_selection=extend_selection)

    def palette_set_selection(self, anchor: int | None, cursor: int) -> None:
        self.palette.set_selection(anchor, cursor)

    def palette_set_category(self, category: PaletteCategory | None) -> None:
        self.palette.set_category_filter(category)
        self.emit(FeedbackEvent.NAVIGATE)

    def palette_cycle_category(self, delta: int = 1) -> PaletteCategory | None:
        category = self.palette.cycle_category(delta)
        self.emit(FeedbackEvent.NAVIGATE)
        return category

    def palette_move(self, delta: int, visible_rows: int = 10) -> bool:
        moved = self.palette.move(delta, visible_rows=visible_rows)
        if moved:
            self.emit(FeedbackEvent.NAVIGATE)
        return moved

    def palette_scroll(
        self, delta: float, visible_rows: int = 10, *, animated: bool = False
    ) -> int:
        return self.palette.scroll_by(delta, visible_rows=visible_rows, animated=animated)

    def execute_palette_item(self, item: PaletteItem | None = None) -> str | None:
        parsed_query = self.palette.palette.parsed_query
        line_number = parsed_query.line_number
        if (
            item is None
            and line_number is not None
            and not parsed_query.text
            and self.explorer.explorer.selected_file
        ):
            self.palette.palette.trigger_impact(f'Line {line_number}')
            self.palette.close()
            with self.navigation_transaction():
                self.select_panel('explore')
                self.explorer.set_mode(EXPLORE_MODE_FILES)
                jumped = self.explorer.submit_goto_line(str(line_number))
            if jumped is not None:
                self.emit(FeedbackEvent.SELECT)
                self.show_notice(f'Jumped to line {jumped}')
                return f'Jumped to line {jumped}'
            self.emit(FeedbackEvent.ERROR)
            return None

        chosen = item if item is not None else self.palette.selected_item()
        if chosen is None:
            return None
        self.palette.record_use(chosen.id)
        self.palette.palette.trigger_impact(chosen.title)
        self.palette.close()
        self.emit(FeedbackEvent.SELECT)
        self._save_state(immediate=False)

        if chosen.category == PaletteCategory.FILE:
            with self.navigation_transaction():
                self.select_panel('explore')
                self.explorer.set_mode(EXPLORE_MODE_FILES)
                opened = self.explorer.open_file(chosen.target_id)
                jumped_line: int | None = None
                if opened and line_number is not None:
                    jumped_line = self.explorer.submit_goto_line(str(line_number))
                if opened:
                    self._save_state()
            if jumped_line is not None:
                self.show_notice(f'Opened {chosen.title}:{jumped_line}')
                return f'Opened {chosen.title}:{jumped_line}'
            return f'Opened {chosen.title}'
        if chosen.category == PaletteCategory.CHAT:
            with self.navigation_transaction():
                chat = self.select_discover_chat(chosen.target_id)
                if chat.archived:
                    self.workspace.show_archived_chats = True
                self.select_panel('discover')
            return f'Opened chat: {chat.title}'
        if chosen.category == PaletteCategory.SPEC:
            with self.navigation_transaction():
                spec = self.planning.select_spec(chosen.target_id)
                self._reveal_archived_ancestors(spec=spec)
                self.select_panel('spec')
                self.set_spec_focus_area('detail')
            return f'Selected spec: {chosen.title}'
        if chosen.category == PaletteCategory.PLAN:
            with self.navigation_transaction():
                spec, plan = self.planning.library.locate_plan(chosen.target_id)
                self._reveal_archived_ancestors(spec=spec, plan=plan)
                self.planning.select_plan(chosen.target_id)
                self.workspace.spec_plans_expanded = True
                self.select_panel('spec')
                self.set_spec_focus_area('detail')
            return f'Selected plan: {chosen.title}'
        if chosen.category == PaletteCategory.TASK:
            with self.navigation_transaction():
                spec, plan, task = self.planning.library.locate_task(chosen.target_id)
                self._reveal_archived_ancestors(spec=spec, plan=plan, task=task)
                self.planning.select_task(chosen.target_id)
                self.workspace.spec_plans_expanded = True
                self.select_panel('spec')
                self.set_spec_focus_area('detail')
            return f'Selected task: {chosen.title}'
        if chosen.category == PaletteCategory.DEVIATION:
            self.select_panel('spec')
            self.inspect_deviation(chosen.target_id)
            return 'Opened deviation inspector'
        if chosen.category == PaletteCategory.SETTING:
            self.select_setting(chosen.target_id)
            return f'{self.settings.label(chosen.target_id)}: {self.settings.display(chosen.target_id)}'
        if chosen.category == PaletteCategory.COMMAND:
            return self.execute_command(chosen.target_id)
        return None

    def execute_command(self, command_id: str) -> str | None:
        if command_id == 'panel_explore':
            self.select_panel('explore')
            return 'Focused Explore'
        if command_id == 'panel_discover':
            self.select_panel('discover')
            return 'Focused Discover'
        if command_id == 'panel_spec':
            self.select_panel('spec')
            return 'Focused Spec'
        if command_id == 'navigate_back':
            if self.navigate_back():
                return f'Back to {self.workspace.active_panel.title()}'
            return None
        if command_id == 'explore_changes':
            mode = self.explorer_toggle_changes()
            return (
                'Opened Explore Git Changes'
                if mode == EXPLORE_MODE_CHANGES
                else 'Switched Explore to Files'
            )
        if command_id == 'find_in_file':
            self.explorer_open_find()
            return 'Opened Find in File'
        if command_id == 'search_in_files':
            self.open_repo_search()
            return 'Opened Project Search'
        if command_id == 'goto_line':
            self.explorer_open_goto_line()
            return 'Opened Go to Line'
        if command_id.startswith('project_switch:'):
            target = command_id[len('project_switch:') :]
            if self.switch_project(target):
                return f'Switched to {self.project.name}'
            return None
        if command_id == 'command_palette':
            self.open_command_palette()
            return 'Opened Command Palette'
        if command_id == 'command_palette_commands':
            self.open_command_palette(category=PaletteCategory.COMMAND)
            return 'Opened Command Palette (Commands)'
        if command_id == 'promote_plan':
            if self.promote_spec():
                return 'Promoted spec'
            return None
        if command_id == 'demote_plan':
            if self.demote_spec():
                return 'Demoted spec'
            return None
        if command_id == 'archive_item':
            if self.toggle_archive_selected():
                return self.notice or 'Updated archive state'
            return None
        if command_id == 'toggle_archived':
            if self.workspace.active_panel in ('discover', 'spec'):
                showing = self.toggle_show_archived(self.workspace.active_panel)
                return 'Showing archived items' if showing else 'Hid archived items'
            return None
        if command_id == 'settings':
            self.toggle_settings()
            return 'Toggled Settings'
        if command_id == 'keybindings':
            self.toggle_keymap_panel()
            return 'Toggled Keymap'
        if command_id == 'debug_inspector':
            opened = self.toggle_debug_inspector()
            return 'Opened Debug Inspector' if opened else 'Closed Debug Inspector'
        if command_id == 'terminal':
            opened = self.toggle_terminal()
            return 'Opened Terminal' if opened else 'Collapsed Terminal'
        if command_id == 'terminal_new_tab':
            self.terminal.open(animated=self.settings.animations, focus=True, ensure_tab=False)
            self.terminal.new_tab()
            return 'Opened new terminal tab'
        if command_id == 'terminal_split':
            self.terminal.open(animated=self.settings.animations, focus=True, ensure_tab=True)
            pane = self.terminal.split_active_pane()
            return 'Split terminal pane' if pane is not None else 'Maximum split panes reached'
        if command_id == 'terminal_search':
            self.terminal.open_search()
            return 'Opened terminal search'
        if command_id == 'terminal_clear':
            self.terminal.clear_active_pane()
            return 'Cleared terminal'
        if command_id == 'terminal_maximize':
            maximized = self.toggle_terminal_maximized()
            return 'Maximized Terminal' if maximized else 'Restored Terminal height'
        if command_id == 'terminal_open_here':
            target = (
                self.explorer.explorer.selected_path
                or self.explorer.explorer.selected_file
                or self.project.root
            )
            self.open_terminal_in_directory(target, new_tab=True)
            return f'Opened terminal in {Path(target).name or target}'
        if command_id == 'terminal_run_file':
            selected_file = self.explorer.explorer.selected_file
            if not selected_file:
                self.show_notice('Select a file in Explore first')
                self.emit(FeedbackEvent.ERROR)
                return None
            self.run_file_in_terminal(selected_file)
            return f'Running {Path(selected_file).name}'
        if command_id.startswith('just_recipe:'):
            recipe_name = command_id[len('just_recipe:') :]
            return self.run_just_recipe_in_terminal(recipe_name)
        if command_id == 'agent_console':
            self.open_agent_console_in_debug()
            return 'Opened Agent Console in Debug Inspector'
        if command_id == 'maximize_window':
            self.request_window_action('maximize_window')
            return 'Toggled Window Maximize'
        if command_id == 'toggle_full_screen':
            self.request_window_action('toggle_full_screen')
            return 'Toggled Full Screen'
        if command_id == 'ui_zoom_in':
            scale = self.zoom_ui_scale(1)
            return f'UI Scale: {round(scale * 100)}%'
        if command_id == 'ui_zoom_out':
            scale = self.zoom_ui_scale(-1)
            return f'UI Scale: {round(scale * 100)}%'
        if command_id == 'ui_zoom_reset':
            scale = self.reset_ui_scale()
            return f'UI Scale: Auto ({round(scale * 100)}%)'
        if command_id == 'git_init':
            self.git_init_repo()
            return self.notice or 'Initialized git repository'
        if command_id == 'git_stage_all':
            self.git_stage_all()
            return self.notice or 'Staged all'
        if command_id == 'git_unstage_all':
            self.git_unstage_all()
            return self.notice or 'Unstaged all'
        if command_id == 'git_ai_commit_message':
            self.select_panel('explore')
            self.explorer_set_mode(EXPLORE_MODE_CHANGES)
            self.git_draft_commit_message()
            return self.notice or 'Drafting commit message'
        if command_id == 'git_commit':
            self.select_panel('explore')
            self.explorer_set_mode(EXPLORE_MODE_CHANGES)
            if self.explorer.explorer.git_changes.commit_message.strip():
                self.git_commit()
            else:
                commit_key = self.chord_hint('git_commit')
                commit_cta = (
                    f'Press {commit_key} in Explore Changes to enter commit message'
                    if commit_key
                    else 'Enter a commit message in Explore Changes'
                )
                self.show_notice(commit_cta)
            return self.notice or 'Git Commit'
        if command_id == 'git_toggle_amend':
            self.select_panel('explore')
            self.explorer_set_mode(EXPLORE_MODE_CHANGES)
            self.git_toggle_amend()
            return self.notice or 'Toggled Amend'
        if command_id == 'git_undo_commit':
            self.git_undo_last_commit()
            return self.notice or 'Undid last commit'
        if command_id == 'git_branches':
            self.toggle_branch_dropdown()
            return 'Opened Branches'
        if command_id == 'git_fetch':
            self.git_fetch()
            return self.notice or 'Fetching'
        if command_id == 'git_pull':
            self.git_pull()
            return self.notice or 'Pulling'
        if command_id == 'git_pull_rebase':
            self.git_pull(rebase=True)
            return self.notice or 'Pulling (rebase)'
        if command_id == 'git_push':
            self.git_push()
            return self.notice or 'Pushing'
        if command_id == 'git_push_force_with_lease':
            self.git_push(force_with_lease=True)
            return self.notice or 'Force pushing'
        if command_id == 'git_stash':
            self.git_stash()
            return self.notice or 'Stashed'
        if command_id == 'git_stash_pop':
            self.git_stash_pop()
            return self.notice or 'Popped stash'
        if command_id == 'git_history':
            self.explorer_toggle_history()
            return 'Opened Commit History'
        if command_id == 'git_toggle_side_by_side':
            self.explorer_toggle_diff_side_by_side()
            return self.notice or 'Toggled Diff Layout'
        if command_id == 'git_toggle_blame':
            self.explorer_toggle_blame()
            return self.notice or 'Toggled Blame'
        if command_id == 'git_continue_operation':
            self.git_continue_operation()
            return self.notice or 'Continuing git operation'
        if command_id == 'git_abort_operation':
            self.git_abort_operation()
            return self.notice or 'Aborting git operation'
        if command_id == 'git_spec_branch':
            self.git_create_spec_branch()
            return self.notice or 'Created Spec Branch'
        return None

    def request_window_action(self, action: str) -> None:
        self._pending_window_actions.append(action)

    def drain_window_actions(self) -> list[str]:
        actions = list(self._pending_window_actions)
        self._pending_window_actions.clear()
        return actions

    def select_setting(self, key: str) -> None:
        if self.settings.is_group(key):
            self.keymap.cancel_capture()
            self.settings.select_group(key)
            self.emit(FeedbackEvent.NAVIGATE)
            return
        linked_command = self.settings.chord_command(key)
        if linked_command is not None:
            self.settings.close_dropdown()
            resolved_key = self.settings.holds(key) or key
            if '.' in resolved_key:
                parent_group = resolved_key.rsplit('.', 1)[0]
                if self.settings.active_category() != parent_group:
                    self.settings.select_group(parent_group)
                self.settings.focus_rows(resolved_key)
            elif self.settings.holds('keybindings') is not None and not self.keymap_open:
                self.settings.select_group('keybindings')
                self.settings.focus_rows(resolved_key)
            self.begin_rebind(linked_command)
            return
        self.settings.close_dropdown()
        self.workspace_service.adjust_setting(key)
        self._save_settings()
        self.emit(FeedbackEvent.SELECT)

    def set_setting_value(self, key: str, value: str | bool) -> None:
        if self.settings.is_group(key) or self.settings.is_inactive(key):
            return
        self.settings.set(key, value)
        self.settings.close_dropdown()
        self._save_settings()
        self.emit(FeedbackEvent.SELECT)

    def toggle_setting_dropdown(self, key: str) -> bool:
        opened = self.settings.toggle_dropdown(key)
        self.emit(FeedbackEvent.NAVIGATE)
        return opened

    def close_setting_dropdown(self) -> bool:
        closed = self.settings.close_dropdown()
        if closed:
            self.emit(FeedbackEvent.NAVIGATE)
        return closed

    def settings_step_category(self, delta: int) -> bool:
        self.keymap.cancel_capture()
        if self.settings.step_category(delta):
            self.emit(FeedbackEvent.NAVIGATE)
            return True
        return False

    def settings_step_row(self, delta: int) -> bool:
        if self.settings.step_row(delta):
            self.emit(FeedbackEvent.NAVIGATE)
            return True
        return False

    def settings_jump_row(self, *, to_end: bool) -> bool:
        if self.settings.jump_row(to_end=to_end):
            self.emit(FeedbackEvent.NAVIGATE)
            return True
        return False

    def settings_focus_rows(self) -> bool:
        if self.settings.focus_rows():
            self.emit(FeedbackEvent.NAVIGATE)
            return True
        return False

    def settings_focus_categories(self) -> bool:
        if len(self.settings.menu) > 1:
            self.settings.leave()
            self.settings.focus_rows()
            self.emit(FeedbackEvent.NAVIGATE)
            return True
        if self.settings.focus_area != 'categories':
            self.settings.focus_categories()
            self.emit(FeedbackEvent.NAVIGATE)
            return True
        return False

    def settings_toggle_focus_area(self) -> None:
        if self.settings.focus_area == 'rows':
            self.settings.focus_categories()
            self.emit(FeedbackEvent.NAVIGATE)
            return
        if self.settings.focus_rows():
            self.emit(FeedbackEvent.NAVIGATE)

    def settings_step_dropdown(self, delta: int) -> bool:
        if self.settings.step_dropdown_highlight(delta):
            self.emit(FeedbackEvent.NAVIGATE)
            return True
        return False

    def settings_jump_dropdown(self, *, to_end: bool) -> bool:
        if self.settings.jump_dropdown_highlight(to_end=to_end):
            self.emit(FeedbackEvent.NAVIGATE)
            return True
        return False

    def settings_activate_focused(self) -> bool:
        if self.settings.open_dropdown is not None:
            option = self.settings.highlighted_dropdown_option()
            if option is None:
                self.close_setting_dropdown()
                return False
            self.set_setting_value(self.settings.open_dropdown, option)
            return True
        if self.settings.focus_area == 'categories':
            return self.settings_focus_rows()
        key = self.settings.focused_key
        if key is None:
            return self.settings_focus_rows()
        if self.settings.is_group(key):
            self.settings.select_group(key)
            self.settings.focus_rows()
            self.emit(FeedbackEvent.NAVIGATE)
            return True
        if self.settings.is_inactive(key):
            return False
        if self.settings.is_dropdown_choice(key):
            self.toggle_setting_dropdown(key)
            return True
        self.select_setting(key)
        return True

    def settings_adjust_focused(self, delta: int) -> bool:
        if self.settings.focus_area != 'rows' or self.settings.focused_key is None:
            return False
        key = self.settings.focused_key
        if self.settings.is_group(key):
            if delta > 0:
                self.settings.select_group(key)
                self.settings.focus_rows()
                self.emit(FeedbackEvent.NAVIGATE)
                return True
            return False
        if self.settings.is_inactive(key):
            return False
        if self.settings.kind(key) == 'choice':
            if self.settings.step_choice(key, delta):
                self._save_settings()
                self.emit(FeedbackEvent.SELECT)
                return True
            return True
        return False

    def settings_preview_focused(self) -> bool:
        if self.settings.focus_area != 'rows' or self.settings.focused_key is None:
            return False
        key = self.settings.focused_key
        if self.settings.is_inactive(key):
            return False
        event = self.settings.sound_event(key)
        if event is not None:
            self.preview_sound(event)
            return True
        kind = self.settings.notification_kind(key)
        if kind is not None:
            self.preview_notification(kind)
            return True
        return False

    def zoom_ui_scale(self, direction: int) -> float:
        before = self.settings.ui_scale
        after = self.settings.step_ui_scale(direction)
        self._save_settings()
        pct = round(after * 100)
        if abs(after - before) > 1e-4:
            self.show_notice(f'UI scale: {pct}%')
            self.emit(FeedbackEvent.SELECT)
        else:
            bound = 'max' if direction > 0 else 'min'
            self.show_notice(f'UI scale: {pct}% ({bound})')
            self.emit(FeedbackEvent.NAVIGATE)
        return after

    def reset_ui_scale(self) -> float:
        scale = self.settings.reset_ui_scale()
        self._save_settings()
        pct = round(scale * 100)
        self.show_notice(f'UI scale: Auto ({pct}%)')
        self.emit(FeedbackEvent.SELECT)
        return scale

    def update_detected_display(
        self, *, scale_factor: float | None = None, refresh_rate: int | None = None
    ) -> bool:
        changed = False
        if scale_factor is not None and self.settings.set_detected_scale_factor(scale_factor):
            changed = True
        if refresh_rate is not None and self.settings.set_detected_refresh_rate(refresh_rate):
            changed = True
        return changed

    def chord_display(self, command: str) -> str:
        return self.keymap.chord_display(command)

    def chord_label(self, command: str) -> str:
        return display_spelling(self.keymap.chord_display(command))

    def chord_hint(self, command: str) -> str:
        return self.keymap.primary_hint(command)

    def _focus_keymap_row(self, command: str) -> None:
        if not self.keymap_open:
            return
        setting_key = self.settings.key_for_command(command)
        if setting_key is None:
            return
        parent_group = setting_key.rsplit('.', 1)[0]
        if self.settings.active_category() != parent_group:
            self.settings.select_group(parent_group)
        self.settings.focus_rows(setting_key)

    def begin_rebind(self, command: str) -> None:
        self.keymap.begin_capture(command)
        if self.keymap.capturing is not None:
            self._focus_keymap_row(command)
        self.emit(FeedbackEvent.NAVIGATE)

    def begin_add_rebind(self, command: str) -> None:
        self.keymap.begin_add_capture(command)
        if self.keymap.capturing is not None:
            self._focus_keymap_row(command)
        self.emit(FeedbackEvent.NAVIGATE)

    def remove_last_keybinding(self, command: str) -> bool:
        removed = self.keymap.remove_last_binding(command)
        if removed:
            self.emit(FeedbackEvent.SELECT)
        return removed

    def unbind_keybinding(self, command: str) -> bool:
        unbound = self.keymap.unbind(command)
        if unbound:
            self.emit(FeedbackEvent.SELECT)
        return unbound

    def apply_rebind(self, chord: KeyChord | None) -> bool:
        ok = self.keymap.apply_capture(chord)
        self.emit(FeedbackEvent.SELECT if ok else FeedbackEvent.ERROR)
        return ok

    def cancel_rebind(self) -> None:
        self.keymap.cancel_capture()

    def reset_keymap(self) -> None:
        self.keymap.reset()
        self.emit(FeedbackEvent.SELECT)

    def _guard_dirty_explorer(self, action: tuple[str, str]) -> bool:
        if not self.explorer.explorer.is_dirty:
            return False
        self.explorer.explorer.pending_unsaved_action = action
        self.emit(FeedbackEvent.NAVIGATE)
        self.show_notice('Unsaved changes — save or discard first')
        return True

    def explorer_begin_edit(
        self, *, visible_lines: int | None = None, cursor_line: int | None = None
    ) -> bool:
        if self.workspace.active_panel != 'explore':
            self.select_panel('explore')
        ok, message = self.explorer.begin_edit(visible_lines=visible_lines, cursor_line=cursor_line)
        if not ok:
            if message:
                self.show_notice(message)
            self.emit(FeedbackEvent.ERROR)
            return False
        self.emit(FeedbackEvent.SELECT)
        if self.planning.is_agent_running:
            self.show_notice('Quick Edit active (agent running — disk guard enabled)')
        return True

    def explorer_start_create_entry(self, target_dir: str | None = None) -> bool:
        if self.workspace.active_panel != 'explore':
            self.select_panel('explore')
        if self.explorer.explorer.is_changes_mode or self.explorer.explorer.is_history_mode:
            self.explorer_set_mode(EXPLORE_MODE_FILES)
        ok, message = self.explorer.start_create_entry(target_dir=target_dir)
        if not ok:
            if message:
                self.show_notice(message)
            self.emit(FeedbackEvent.ERROR)
            return False
        self.emit(FeedbackEvent.NAVIGATE)
        return True

    def explorer_commit_create_entry(self, raw_name: str) -> bool:
        ok, message, _created_path, _is_dir = self.explorer.commit_create_entry(raw_name)
        if not ok:
            if message:
                self.show_notice(message)
            self.emit(FeedbackEvent.ERROR)
            return False
        self.trigger_git_refresh()
        if message:
            self.show_notice(message)
        self.emit(FeedbackEvent.COMPLETE)
        return True

    def explorer_start_rename_entry(self, source_path: str | None = None) -> tuple[bool, str]:
        if self.workspace.active_panel != 'explore':
            self.select_panel('explore')
        if self.explorer.explorer.is_changes_mode or self.explorer.explorer.is_history_mode:
            self.explorer_set_mode(EXPLORE_MODE_FILES)
        ok, message, initial_name = self.explorer.start_rename_entry(source_path=source_path)
        if not ok:
            if message:
                self.show_notice(message)
            self.emit(FeedbackEvent.ERROR)
            return (False, '')
        self.emit(FeedbackEvent.NAVIGATE)
        return (True, initial_name)

    def explorer_commit_rename_entry(self, raw_new_name: str) -> bool:
        ok, message, _new_path = self.explorer.commit_rename_entry(raw_new_name)
        if not ok:
            if message:
                self.show_notice(message)
            self.emit(FeedbackEvent.ERROR)
            return False
        self.trigger_git_refresh()
        if message:
            self.show_notice(message)
        self.emit(FeedbackEvent.COMPLETE)
        return True

    def explorer_cancel_file_action(self) -> None:
        self.explorer.cancel_file_action()

    def explorer_arm_delete_entry(self, target_path: str | None = None) -> bool:
        ok, message = self.explorer.arm_delete_entry(target_path=target_path)
        if not ok:
            if message:
                self.show_notice(message)
            self.emit(FeedbackEvent.ERROR)
            return False
        self.emit(FeedbackEvent.NAVIGATE)
        return True

    def explorer_confirm_delete_entry(self) -> bool:
        ok, message = self.explorer.confirm_delete_entry()
        if not ok:
            if message:
                self.show_notice(message)
            self.emit(FeedbackEvent.ERROR)
            return False
        self.trigger_git_refresh()
        if message:
            self.show_notice(message)
        self.emit(FeedbackEvent.SELECT)
        return True

    def explorer_cancel_delete_entry(self) -> None:
        self.explorer.cancel_delete_entry()
        self.emit(FeedbackEvent.NAVIGATE)

    def explorer_save_file(self, *, force: bool = False) -> bool:
        ok, message = self.explorer.save_active_file(force=force)
        if not ok:
            self.show_notice(message)
            self.emit(FeedbackEvent.ERROR)
            return False
        self.trigger_git_refresh()
        active_path = self.explorer.explorer.selected_file or ''
        saved_name = Path(active_path).name if active_path else ''
        if saved_name in ('dandy.json', '.env', 'dandy.env', 'development.env', 'dev.env'):
            self.reload_llm_config(announce=False)
            self.show_notice(f'{message} · reloaded LLM config')
        else:
            self.show_notice(message)
        self.emit(FeedbackEvent.COMPLETE)
        return True

    def _finish_exit_explorer_edit(self) -> None:
        explorer = self.explorer.explorer
        return_to_read = (
            explorer.is_markdown_file and explorer.markdown_reader.return_to_read_on_exit
        )
        cursor_line = explorer.editor_cursor.line
        explorer.exit_edit_mode()
        if return_to_read:
            explorer.markdown_reader.return_to_read_on_exit = False
            explorer.markdown_reader.set_view_mode('read')
            explorer.markdown_reader.top_visible_line = max(0, cursor_line)
            explorer.markdown_reader.pending_scroll_to_line = max(0, cursor_line)

    def explorer_request_exit_edit(self) -> bool:
        explorer = self.explorer.explorer
        if not explorer.is_editing:
            return False
        if explorer.is_dirty:
            explorer.pending_unsaved_action = ('exit_edit', '')
            self.emit(FeedbackEvent.NAVIGATE)
            self.show_notice('Unsaved changes — save or discard before exiting')
            return False
        self._finish_exit_explorer_edit()
        self.emit(FeedbackEvent.NAVIGATE)
        return True

    def explorer_set_markdown_view_mode(self, mode: str) -> str:
        resolved = self.explorer.set_markdown_view_mode(mode)
        self._save_state()
        self.emit(FeedbackEvent.SELECT)
        return resolved

    def explorer_toggle_markdown_view_mode(self) -> str:
        resolved = self.explorer.toggle_markdown_view_mode()
        self._save_state()
        self.emit(FeedbackEvent.SELECT)
        return resolved

    def explorer_toggle_markdown_outline(self) -> bool:
        is_open = self.explorer.toggle_markdown_outline()
        self._save_state()
        self.emit(FeedbackEvent.NAVIGATE)
        return is_open

    def explorer_jump_markdown_line(self, source_line: int) -> int:
        line = self.explorer.jump_markdown_line(source_line)
        self.emit(FeedbackEvent.NAVIGATE)
        return line

    def explorer_toggle_markdown_checkbox(self, source_line: int) -> bool:
        ok, message = self.explorer.toggle_markdown_checkbox(source_line)
        if not ok:
            if message:
                self.show_notice(message)
                self.emit(FeedbackEvent.ERROR)
            return False
        self.trigger_git_refresh()
        self.emit(FeedbackEvent.SELECT)
        return True

    def explorer_toggle_markdown_diagram_source(self, diagram_key: str) -> bool:
        showing_source = self.explorer.explorer.markdown_reader.toggle_diagram_source(diagram_key)
        self.emit(FeedbackEvent.NAVIGATE)
        return showing_source

    def _run_pending_unsaved_action(self, action: tuple[str, str]) -> None:
        kind, payload = action
        if kind == 'exit_edit':
            self._finish_exit_explorer_edit()
        elif kind == 'open_file' and payload:
            self.explorer.explorer.exit_edit_mode()
            self.explorer_open_file(payload)
        elif kind == 'mode' and payload:
            self.explorer.explorer.exit_edit_mode()
            self.explorer_set_mode(payload)
        elif kind == 'toggle_changes':
            self.explorer.explorer.exit_edit_mode()
            self.explorer_toggle_changes()
        elif kind == 'quit':
            self._finish_exit_explorer_edit()
            self._quit_requested = True

    def request_quit(self) -> bool:
        """Guard interactive quit when Quick Edit has unsaved file modifications.

        Returns True when the IDE should exit immediately, or False when the
        unsaved-changes prompt was surfaced to let the user save, discard, or
        press quit a second time to force exit.
        """
        explorer = self.explorer.explorer
        if not explorer.is_dirty:
            return True
        if explorer.pending_unsaved_action == ('quit', ''):
            explorer.pending_unsaved_action = None
            return True
        self._close_overlays_for_block_modal()
        self.terminal.blur()
        self.select_panel('explore')
        explorer.focus_area = 'viewer'
        explorer.pending_unsaved_action = ('quit', '')
        self.show_notice('Unsaved changes — save, discard, or quit again to exit')
        self.emit(FeedbackEvent.DEVIATION)
        return False

    def consume_quit_requested(self) -> bool:
        requested = self._quit_requested
        self._quit_requested = False
        return requested

    def explorer_resolve_unsaved(self, choice: str) -> bool:
        explorer = self.explorer.explorer
        pending = explorer.pending_unsaved_action
        if choice == 'cancel':
            explorer.pending_unsaved_action = None
            self.emit(FeedbackEvent.NAVIGATE)
            return True
        if choice == 'save':
            if not self.explorer_save_file():
                return False
            explorer.pending_unsaved_action = None
            if pending is not None:
                self._run_pending_unsaved_action(pending)
            return True
        if choice == 'discard':
            self.explorer.discard_active_edits()
            explorer.pending_unsaved_action = None
            self.show_notice('Discarded unsaved edits')
            self.emit(FeedbackEvent.NAVIGATE)
            if pending is not None:
                self._run_pending_unsaved_action(pending)
            return True
        return False

    def explorer_resolve_disk_conflict(self, choice: str) -> bool:
        if choice == 'reload':
            ok = self.explorer.reload_active_file_from_disk()
            if ok:
                self.show_notice('Reloaded file from disk')
                self.emit(FeedbackEvent.SELECT)
            else:
                self.emit(FeedbackEvent.ERROR)
            return ok
        if choice == 'keep':
            self.explorer.keep_local_edits_over_disk()
            save_key = self.chord_hint('editor_save')
            save_suffix = f' — press {save_key} to overwrite disk' if save_key else ''
            self.show_notice(f'Kept local edits{save_suffix}')
            self.emit(FeedbackEvent.NAVIGATE)
            return True
        return False

    def explorer_open_file(self, path: str) -> bool:
        if self.explorer.explorer.selected_file != path and self._guard_dirty_explorer(
            ('open_file', path)
        ):
            return False
        with self.navigation_transaction():
            ok = self.explorer.open_file(path)
            if ok:
                self._save_state(immediate=False)
                if self.explorer.explorer.git_changes.show_blame:
                    self._trigger_blame_refresh()
            self.emit(FeedbackEvent.SELECT if ok else FeedbackEvent.ERROR)
            return ok

    def explorer_open_recent_file(self, file_path: str) -> bool:
        if self.explorer.explorer.selected_file != file_path and self._guard_dirty_explorer(
            ('open_file', file_path)
        ):
            self.select_panel('explore')
            return False
        with self.navigation_transaction():
            self.explorer.set_mode(EXPLORE_MODE_FILES)
            opened = self.explorer.open_file(file_path)
            if opened:
                self.explorer.explorer.focus_area = 'viewer'
                self._save_state(immediate=False)
            changed_panel = self.select_panel('explore')
            if not opened:
                self.emit(FeedbackEvent.ERROR)
            elif not changed_panel:
                self.emit(FeedbackEvent.SELECT)
            return opened

    def explorer_open_recent_change(self, key: str) -> bool:
        if self._guard_dirty_explorer(('mode', EXPLORE_MODE_CHANGES)):
            self.select_panel('explore')
            return False
        with self.navigation_transaction():
            self.explorer.explorer.set_mode(EXPLORE_MODE_CHANGES)
            changed_panel = self.select_panel('explore')
            if not changed_panel:
                self.explorer_refresh_git_changes()
            selected = self.explorer.select_change(key)
            if selected is not None:
                self.explorer.explorer.focus_area = 'viewer'
            if selected is None:
                self.emit(FeedbackEvent.ERROR)
            elif not changed_panel:
                self.emit(FeedbackEvent.SELECT)
            return selected is not None

    def explorer_activate_selected(self) -> str | None:
        node = (
            self.explorer.explorer.selected_node()
            if not self.explorer.explorer.is_changes_mode
            else None
        )
        if (
            node is not None
            and not node.is_dir
            and node.path != self.explorer.explorer.selected_file
            and self._guard_dirty_explorer(('open_file', node.path))
        ):
            return None
        with self.navigation_transaction():
            activated_kind = self.explorer.activate_selected()
            if activated_kind == 'file':
                self._save_state(immediate=False)
            return activated_kind

    def explorer_expand_selected(self) -> str | None:
        node = self.explorer.explorer.selected_node()
        if (
            node is not None
            and not node.is_dir
            and node.path != self.explorer.explorer.selected_file
            and self._guard_dirty_explorer(('open_file', node.path))
        ):
            return None
        with self.navigation_transaction():
            expanded_kind = self.explorer.expand_selected()
            if expanded_kind == 'file':
                self._save_state(immediate=False)
            return expanded_kind

    def explorer_set_tree_width(self, width: int) -> int:
        res = self.explorer.set_tree_width(width)
        self._save_state(immediate=False)
        return res

    def explorer_set_mode(self, mode: str) -> str:
        if mode not in (
            self.explorer.explorer.mode,
            EXPLORE_MODE_FILES,
        ) and self._guard_dirty_explorer(('mode', mode)):
            return self.explorer.explorer.mode
        with self.navigation_transaction():
            chosen = self.explorer.explorer.set_mode(mode)
            self._git_changes_elapsed = 0.0
            if chosen == EXPLORE_MODE_CHANGES:
                if self._status_worker is None and self.code is not None:
                    self.project = Project.from_path(
                        self.project.root, git_branch=self.code.current_branch()
                    )
                self.trigger_git_refresh()
            elif chosen == EXPLORE_MODE_HISTORY:
                self._trigger_history_refresh()
            self.emit(FeedbackEvent.NAVIGATE)
            return chosen

    def explorer_toggle_changes(self) -> str:
        if not self.explorer.explorer.is_changes_mode and self._guard_dirty_explorer(
            ('toggle_changes', '')
        ):
            self.select_panel('explore')
            return self.explorer.explorer.mode
        with self.navigation_transaction():
            if self.workspace.active_panel != 'explore':
                already_changes = self.explorer.explorer.is_changes_mode
                self.explorer.explorer.set_mode(EXPLORE_MODE_CHANGES)
                self.select_panel('explore')
                if not already_changes:
                    self._git_changes_elapsed = 0.0
                return EXPLORE_MODE_CHANGES
            chosen = self.explorer.explorer.toggle_mode()
            self._git_changes_elapsed = 0.0
            if chosen == EXPLORE_MODE_CHANGES and self.code is not None:
                self.project = Project.from_path(
                    self.project.root, git_branch=self.code.current_branch()
                )
            if chosen == EXPLORE_MODE_CHANGES:
                self.trigger_git_refresh()
            self.emit(FeedbackEvent.NAVIGATE)
            return chosen

    def explorer_open_find(self) -> None:
        if self.workspace.active_panel != 'explore':
            self.select_panel('explore')
        if self.explorer.explorer.is_showing_diff:
            self.explorer.explorer.set_mode(EXPLORE_MODE_FILES)
        self.explorer.open_in_file_find()
        self.explorer.explorer.focus_area = 'viewer'
        self.emit(FeedbackEvent.NAVIGATE)

    def explorer_close_find(self) -> None:
        self.explorer.close_in_file_find()
        self.emit(FeedbackEvent.CLOSE_OVERLAY)

    def explorer_set_find_query(self, query: str) -> None:
        self.explorer.set_in_file_find_query(query)

    def explorer_toggle_find_case(self) -> None:
        self.explorer.toggle_in_file_find_case()
        self.emit(FeedbackEvent.SELECT)

    def explorer_step_find(self, delta: int) -> bool:
        moved = self.explorer.step_in_file_find(delta)
        self.emit(FeedbackEvent.NAVIGATE if moved else FeedbackEvent.ERROR)
        return moved

    def explorer_open_goto_line(self) -> None:
        if self.workspace.active_panel != 'explore':
            self.select_panel('explore')
        if self.explorer.explorer.is_showing_diff:
            self.explorer.explorer.set_mode(EXPLORE_MODE_FILES)
        self.explorer.open_goto_line()
        self.explorer.explorer.focus_area = 'viewer'
        self.emit(FeedbackEvent.NAVIGATE)

    def explorer_close_goto_line(self) -> None:
        self.explorer.close_goto_line()
        self.emit(FeedbackEvent.CLOSE_OVERLAY)

    def explorer_submit_goto_line(self, raw_value: str) -> int | None:
        line_number = self.explorer.submit_goto_line(raw_value)
        if line_number is not None:
            self.emit(FeedbackEvent.SELECT)
            self.show_notice(f'Jumped to line {line_number}')
        else:
            self.emit(FeedbackEvent.ERROR)
        return line_number

    def open_repo_search(self) -> None:
        self.close_command_palette()
        self.workspace_service.close_project_dropdown()
        self.workspace_service.close_branch_dropdown()
        self.workspace_service.close_connection_dropdown()
        self.workspace_service.close_system_dropdown()
        self.explorer.open_repo_search()
        self.emit(FeedbackEvent.OPEN_OVERLAY)

    def close_repo_search(self) -> None:
        self.explorer.close_repo_search()
        self.emit(FeedbackEvent.CLOSE_OVERLAY)

    def set_repo_search_query(self, query: str) -> None:
        self.explorer.set_repo_search_query(query)

    def toggle_repo_search_case(self) -> None:
        self.explorer.toggle_repo_search_case()
        self.emit(FeedbackEvent.SELECT)

    def move_repo_search(self, delta: int, *, visible_rows: int = 10) -> None:
        self.explorer.move_repo_search(delta, visible_rows=visible_rows)
        self.emit(FeedbackEvent.NAVIGATE)

    def activate_repo_search_match(self, index: int | None = None) -> bool:
        with self.navigation_transaction():
            activated = self.explorer.activate_repo_search_match(index)
            if activated:
                self.select_panel('explore')
                self.emit(FeedbackEvent.SELECT)
            else:
                self.emit(FeedbackEvent.ERROR)
            return activated

    def explorer_refresh(self, notify: bool = False) -> int:
        self.explorer.refresh_tree()
        return self.explorer_refresh_git_changes(notify=notify)

    def git_refresh_status(self, *, notify: bool = True) -> None:
        self._git_changes_elapsed = 0.0
        if self._status_worker is not None:
            if notify:
                self._pending_git_notify = True
                self.show_notice('Refreshing git status')
            self.trigger_git_refresh()
            if self.code is not None and self._read_worker is not None:
                code = self.code
                self._read_worker.submit(
                    'branches_and_stashes', lambda: (code.list_branches(), code.list_stashes())
                )
        else:
            self.explorer_refresh_git_changes(notify=notify)
            if self.code is not None:
                self.explorer.refresh_branches()
                self.explorer.refresh_stashes()
        if self.explorer.explorer.is_history_mode:
            self._trigger_history_refresh()

    def explorer_refresh_git_changes(self, notify: bool = False) -> int:
        self._git_changes_elapsed = 0.0
        if self._status_worker is not None:
            if notify:
                self._pending_git_notify = True
            self.trigger_git_refresh()
            if notify:
                self.show_notice('Refreshing git status')
            return len(self.explorer.explorer.git_changes.items)
        if self.code is not None:
            self.project = Project.from_path(
                self.project.root, git_branch=self.code.current_branch()
            )
        items = self.explorer.refresh_git_changes()
        if notify:
            self._announce_git_changes(items)
        return len(items)

    def _announce_git_changes(self, items: tuple[GitChangeItem, ...]) -> None:
        self.emit(FeedbackEvent.NAVIGATE)
        if not self.explorer.explorer.git_changes.is_git_repo:
            self.show_notice('Project is not a git repository')
        elif not items:
            self.show_notice('Git working tree is clean')
        else:
            suffix = 'change' if len(items) == 1 else 'changes'
            self.show_notice(f'Refreshed git status ({len(items)} {suffix})')

    def trigger_git_refresh(self, root: str | Path | None = None) -> None:
        if self._status_worker is None:
            self.explorer_refresh_git_changes()
            return
        if self._status_worker.pending:
            return
        self._git_changes_elapsed = 0.0
        target_root = self.project.root if root is None else str(root)
        self._status_worker.trigger(target_root)

    def poll(self, now: float | None = None) -> None:
        self.terminal.poll()
        if self.terminal.consume_bell_triggered():
            self.emit(FeedbackEvent.TERMINAL_BELL)
        if self._status_worker is not None:
            reference = time.monotonic() if now is None else now
            for result in self._status_worker.collect():
                self._apply_status_result(result, reference)
        if self._read_worker is not None:
            for read_result in self._read_worker.collect():
                self._apply_read_result(read_result)

    def _apply_read_result(self, read_result: object) -> None:
        from dandy_ide.domain.ports import GitReadResult

        if not isinstance(read_result, GitReadResult):
            return
        if read_result.error:
            if read_result.key == 'stash_show':
                self.show_notice(read_result.error)
                self.emit(FeedbackEvent.ERROR)
            return
        payload = read_result.payload
        changes = self.explorer.explorer.git_changes
        if (
            read_result.key == 'branches_and_stashes'
            and isinstance(payload, tuple)
            and len(payload) == 2
        ):
            branches, stashes = payload
            changes.branches = branches
            changes.stashes = stashes
        elif read_result.key == 'history_log' and isinstance(payload, tuple) and len(payload) == 2:
            requested_limit, commits = payload
            self.explorer.apply_history_commits(commits, requested_limit=requested_limit)
            selected = changes.selected_commit()
            if selected is not None:
                self._trigger_commit_detail_load(selected.sha)
        elif (
            read_result.key == 'commit_detail' and isinstance(payload, tuple) and len(payload) == 2
        ):
            sha, detail = payload
            header, body, name_status, numstat, raw_diff = detail
            self.explorer.apply_commit_detail(
                sha,
                header=header,
                body=body,
                name_status=name_status,
                numstat=numstat,
                raw_diff=raw_diff,
            )
        elif read_result.key == 'stash_show' and isinstance(payload, tuple) and len(payload) == 2:
            ref, diff_text = payload
            self.explorer.preview_stash_diff(ref, diff_text)
            self.show_notice(f'Previewing {ref}')
        elif read_result.key == 'blame' and isinstance(payload, tuple) and len(payload) == 2:
            file_path, blame_map = payload
            if self.explorer.explorer.selected_file == file_path and changes.show_blame:
                changes.blame_lines = blame_map

    def _apply_status_result(self, result: GitStatusResult, _now: float) -> bool:
        if result.sequence <= self._last_applied_sequence:
            return False
        if result.root != self.project.root:
            self._last_applied_sequence = result.sequence
            return False
        self._last_applied_sequence = result.sequence
        items = self.explorer.apply_status_result(result)
        self._git_changes_elapsed = 0.0
        if result.branch is not None and result.branch != self.project.git_branch:
            self.project = Project.from_path(self.project.root, git_branch=result.branch)
        elif self.explorer.explorer.is_changes_mode and self.code is not None:
            self.project = Project.from_path(
                self.project.root, git_branch=self.code.current_branch()
            )
        if self._pending_git_notify:
            self._pending_git_notify = False
            self._announce_git_changes(items)
        return True

    def explorer_select_change(self, key: str) -> bool:
        with self.navigation_transaction():
            selected = self.explorer.select_change(key)
            self.emit(FeedbackEvent.SELECT if selected is not None else FeedbackEvent.ERROR)
            return selected is not None

    def explorer_move_change(self, delta: int) -> bool:
        with self.navigation_transaction():
            selected = self.explorer.move_change_selection(delta)
            if selected is not None:
                self.emit(FeedbackEvent.NAVIGATE)
                return True
            return False

    def explorer_toggle_change_view(self) -> bool:
        show_diff = self.explorer.toggle_change_view_mode()
        self.emit(FeedbackEvent.SELECT)
        return show_diff

    def explorer_jump_hunk(self, direction: int) -> int | None:
        target = self.explorer.jump_hunk(direction, animated=self.settings.animations)
        self.emit(FeedbackEvent.NAVIGATE if target is not None else FeedbackEvent.ERROR)
        return target

    def explorer_open_selected_change_in_files(self) -> bool:
        with self.navigation_transaction():
            opened = self.explorer.open_selected_change_in_files()
            if opened:
                self._save_state()
            self.emit(FeedbackEvent.SELECT if opened else FeedbackEvent.ERROR)
            return opened

    def explorer_zoom_image(
        self, direction: int, reference_scale: float | None = None
    ) -> float | None:
        new_zoom = (
            self.explorer.zoom_image_in(reference_scale=reference_scale)
            if direction > 0
            else self.explorer.zoom_image_out(reference_scale=reference_scale)
        )
        if new_zoom is not None:
            self.emit(FeedbackEvent.NAVIGATE)
        return new_zoom

    def explorer_reset_image_zoom(self, fit: bool = True) -> None:
        if self.explorer.explorer.image_preview is None:
            return
        self.explorer.reset_image_zoom(fit=fit)
        self.emit(FeedbackEvent.NAVIGATE)

    def explorer_toggle_image_fit(self) -> str | None:
        mode = self.explorer.toggle_image_fit()
        if mode is not None:
            self.emit(FeedbackEvent.SELECT)
        return mode

    def explorer_pan_image(
        self, delta_x: float, delta_y: float, animated: bool | None = None
    ) -> None:
        use_animation = self.settings.animations if animated is None else animated
        self.explorer.pan_image(delta_x, delta_y, animated=use_animation)

    def explorer_cycle_image_backdrop(self) -> str | None:
        backdrop = self.explorer.cycle_image_backdrop()
        if backdrop is not None:
            self.emit(FeedbackEvent.SELECT)
        return backdrop

    def explorer_toggle_image_source(self) -> bool | None:
        showing_source = self.explorer.toggle_image_source()
        if showing_source is not None:
            self.emit(FeedbackEvent.SELECT)
        return showing_source

    def set_spec_create_mode(self, mode: str) -> str:
        normalized = normalize_spec_mode(mode)
        self.workspace.spec_create_mode = normalized
        self.emit(FeedbackEvent.NAVIGATE)
        return normalized

    def attach_spec_image(self, source_path: str) -> str | None:
        staged = self._stage_image_file(source_path)
        if staged is None:
            return None
        if self.workspace.add_pending_spec_image(staged):
            self.emit(FeedbackEvent.CREATE)
            self.show_notice(f'Attached {Path(staged).name}')
        return staged

    def attach_spec_image_bytes(self, image_bytes: bytes, *, extension: str = '.png') -> str | None:
        staged = self._stage_image_bytes(image_bytes, extension=extension, prefix='spec')
        if staged is None:
            return None
        if self.workspace.add_pending_spec_image(staged):
            self.emit(FeedbackEvent.CREATE)
            self.show_notice(f'Pasted image {Path(staged).name}')
        return staged

    def attach_spec_file(self, source_path: str) -> str | None:
        staged = self._stage_text_file(source_path)
        if staged is None:
            return None
        if self.workspace.add_pending_spec_file(staged):
            self.emit(FeedbackEvent.CREATE)
            self.show_notice(f'Attached {Path(staged).name}')
        return staged

    def attach_spec_pasted_text(self, text: str) -> str | None:
        staged = self._stage_pasted_text(text, prefix='spec_paste')
        if staged is None:
            return None
        if self.workspace.add_pending_spec_file(staged):
            self.emit(FeedbackEvent.CREATE)
            line_count = text.count('\n') + 1
            self.show_notice(f'Attached large paste ({line_count:,} lines, {len(text):,} chars)')
        return staged

    def attach_spec_dropped_file(self, source_path: str) -> str | None:
        staged = self._stage_dropped_attachment(source_path)
        if staged is None:
            return None
        rel_path, kind = staged
        added = (
            self.workspace.add_pending_spec_image(rel_path)
            if kind == 'image'
            else self.workspace.add_pending_spec_file(rel_path)
        )
        if added:
            self.emit(FeedbackEvent.CREATE)
            self.show_notice(f'Attached {Path(rel_path).name}')
        return rel_path

    def remove_spec_pending_image(self, index: int) -> bool:
        removed = self.workspace.remove_pending_spec_image(index)
        if removed is None:
            return False
        self.emit(FeedbackEvent.NAVIGATE)
        return True

    def remove_spec_pending_file(self, index: int) -> bool:
        removed = self.workspace.remove_pending_spec_file(index)
        if removed is None:
            return False
        self.emit(FeedbackEvent.NAVIGATE)
        return True

    def clear_spec_pending_images(self) -> None:
        self.workspace.clear_pending_spec_images()
        self.workspace.clear_pending_spec_files()

    def attach_discover_image(self, source_path: str) -> str | None:
        staged = self._stage_image_file(source_path)
        if staged is None:
            return None
        if self.discover.library.add_pending_image(staged):
            self.emit(FeedbackEvent.CREATE)
            self.show_notice(f'Attached {Path(staged).name}')
        return staged

    def attach_discover_image_bytes(
        self, image_bytes: bytes, *, extension: str = '.png'
    ) -> str | None:
        staged = self._stage_image_bytes(image_bytes, extension=extension, prefix='discover')
        if staged is None:
            return None
        if self.discover.library.add_pending_image(staged):
            self.emit(FeedbackEvent.CREATE)
            self.show_notice(f'Pasted image {Path(staged).name}')
        return staged

    def attach_discover_file(self, source_path: str) -> str | None:
        staged = self._stage_text_file(source_path)
        if staged is None:
            return None
        if self.discover.library.add_pending_file(staged):
            self.emit(FeedbackEvent.CREATE)
            self.show_notice(f'Attached {Path(staged).name}')
        return staged

    def attach_discover_pasted_text(self, text: str) -> str | None:
        staged = self._stage_pasted_text(text, prefix='pasted')
        if staged is None:
            return None
        if self.discover.library.add_pending_file(staged):
            self.emit(FeedbackEvent.CREATE)
            line_count = text.count('\n') + 1
            self.show_notice(f'Attached large paste ({line_count:,} lines, {len(text):,} chars)')
        return staged

    def attach_discover_dropped_file(self, source_path: str) -> str | None:
        staged = self._stage_dropped_attachment(source_path)
        if staged is None:
            return None
        rel_path, kind = staged
        added = (
            self.discover.library.add_pending_image(rel_path)
            if kind == 'image'
            else self.discover.library.add_pending_file(rel_path)
        )
        if added:
            self.emit(FeedbackEvent.CREATE)
            self.show_notice(f'Attached {Path(rel_path).name}')
        return rel_path

    def remove_discover_pending_image(self, index: int) -> bool:
        removed = self.discover.library.remove_pending_image(index)
        if removed is None:
            return False
        self.emit(FeedbackEvent.NAVIGATE)
        return True

    def remove_discover_pending_file(self, index: int) -> bool:
        removed = self.discover.library.remove_pending_file(index)
        if removed is None:
            return False
        self.emit(FeedbackEvent.NAVIGATE)
        return True

    def _stage_image_file(self, source_path: str) -> str | None:
        if self._attachment_store is None:
            self.show_notice('Image attachments are unavailable')
            self.emit(FeedbackEvent.ERROR)
            return None
        try:
            return self._attachment_store.stage_image(source_path, self.project.root)
        except (DandyUsageError, DandyExternalError, OSError) as error:
            self.show_notice(str(error))
            self.emit(FeedbackEvent.ERROR)
            return None

    def _stage_image_bytes(
        self, image_bytes: bytes, *, extension: str = '.png', prefix: str = 'pasted'
    ) -> str | None:
        if self._attachment_store is None:
            self.show_notice('Image attachments are unavailable')
            self.emit(FeedbackEvent.ERROR)
            return None
        try:
            return self._attachment_store.stage_image_bytes(
                image_bytes, self.project.root, extension=extension, prefix=prefix
            )
        except (DandyUsageError, DandyExternalError, OSError) as error:
            self.show_notice(str(error))
            self.emit(FeedbackEvent.ERROR)
            return None

    def _stage_text_file(self, source_path: str) -> str | None:
        if self._attachment_store is None:
            self.show_notice('File attachments are unavailable')
            self.emit(FeedbackEvent.ERROR)
            return None
        try:
            return self._attachment_store.stage_text_file(source_path, self.project.root)
        except (DandyUsageError, DandyExternalError, OSError) as error:
            self.show_notice(str(error))
            self.emit(FeedbackEvent.ERROR)
            return None

    def _stage_pasted_text(self, text: str, *, prefix: str = 'pasted') -> str | None:
        if self._attachment_store is None:
            self.show_notice('File attachments are unavailable')
            self.emit(FeedbackEvent.ERROR)
            return None
        try:
            return self._attachment_store.stage_pasted_text(text, self.project.root, prefix=prefix)
        except (DandyUsageError, DandyExternalError, OSError) as error:
            self.show_notice(str(error))
            self.emit(FeedbackEvent.ERROR)
            return None

    def _stage_dropped_attachment(self, source_path: str) -> tuple[str, str] | None:
        if self._attachment_store is None:
            self.show_notice('Attachments are unavailable')
            self.emit(FeedbackEvent.ERROR)
            return None
        try:
            return self._attachment_store.stage_attachment(source_path, self.project.root)
        except (DandyUsageError, DandyExternalError, OSError) as error:
            self.show_notice(str(error))
            self.emit(FeedbackEvent.ERROR)
            return None

    def create_spec(
        self,
        end_state: str,
        name: str = '',
        *,
        mode: str = SPEC_MODE_AUTO,
        image_paths: tuple[str, ...] = (),
        file_paths: tuple[str, ...] = (),
    ) -> Specification:
        staged_images = self.workspace.clear_pending_spec_images()
        staged_files = self.workspace.clear_pending_spec_files()
        merged_images = tuple(dict.fromkeys((*staged_images, *image_paths)))
        merged_files = tuple(dict.fromkeys((*staged_files, *file_paths)))
        spec = self.planning.create_spec(
            end_state,
            self.project.root,
            name=name,
            mode=mode,
            image_paths=merged_images,
            file_paths=merged_files,
        )
        self.workspace.spec_list_scroll = 0
        self.workspace.spec_detail_scroll = 0
        self.workspace.spec_create_mode = SPEC_MODE_AUTO
        self._save_state()
        self.emit(FeedbackEvent.CREATE)
        if spec.is_quick:
            self.show_notice('Quick spec created — auto-approved, starting in 5s')
        elif spec.classifying:
            self.show_notice('Spec created — classifying scope...')
        else:
            self.show_notice('Spec created - gathering zero state...')
        return spec

    def convert_spec_to_full(self, spec_id: str | None = None) -> Specification:
        try:
            spec = self.planning.convert_spec_to_full(self.project.root, spec_id=spec_id)
        except DandyUsageError as error:
            self.show_notice(str(error))
            self.emit(FeedbackEvent.ERROR)
            raise
        self.workspace.spec_detail_scroll = 0
        self._save_state()
        self.emit(FeedbackEvent.SELECT)
        self.show_notice(f"Converted '{spec.title[:36]}' to Full spec — gathering zero state")
        return spec

    def update_spec(
        self,
        *,
        name: str | None = None,
        end_state: str | None = None,
        context: str | None = None,
        regenerate_zero_state: bool = True,
        spec_id: str | None = None,
    ) -> Specification:
        previous_end_state: str | None = None
        try:
            target = self.planning.resolve_spec(spec_id)
            previous_end_state = target.end_state
            spec = self.planning.update_spec(
                name=name,
                end_state=end_state,
                context=context,
                project_root=self.project.root,
                regenerate_zero_state=regenerate_zero_state,
                spec_id=spec_id,
            )
        except DandyUsageError as error:
            self.show_notice(str(error))
            self.emit(FeedbackEvent.ERROR)
            raise
        end_changed = end_state is not None and spec.end_state != previous_end_state
        if end_changed:
            self.workspace.spec_detail_scroll = 0
        self._save_state()
        if end_changed and spec.zero_state_working:
            self.emit(FeedbackEvent.CREATE)
            self.show_notice('End state updated — regenerating zero state...')
        elif context is not None and name is None and end_state is None:
            self.emit(FeedbackEvent.SELECT)
            self.show_notice(
                'Discovery context updated' if spec.context else 'Discovery context cleared'
            )
        elif name is not None and end_state is None:
            self.emit(FeedbackEvent.SELECT)
            self.show_notice('Spec name updated' if spec.name else 'Spec name reset to auto')
        else:
            self.emit(FeedbackEvent.SELECT)
            self.show_notice('Spec updated')
        return spec

    def open_spec_source_chat(self, spec_id: str | None = None) -> bool:
        with self.navigation_transaction():
            try:
                spec = self.planning.resolve_spec(spec_id)
            except DandyUsageError:
                return False
            if not spec.source_chat_id:
                return False
            try:
                chat = self.select_discover_chat(spec.source_chat_id)
            except DandyUsageError:
                self.show_notice('Original Discover chat is no longer available')
                self.emit(FeedbackEvent.ERROR)
                return False
            if chat.archived:
                self.workspace.show_archived_chats = True
            self.select_panel('discover')
            self.show_notice(f'Opened Discover chat: {chat.title}')
            return True

    def regenerate_spec_zero_state(
        self, spec_id: str | None = None, *, regenerate_name: bool = True
    ) -> str:
        try:
            job_id = self.planning.regenerate_zero_state(
                self.project.root, spec_id=spec_id, regenerate_name=regenerate_name
            )
        except DandyUsageError as error:
            self.show_notice(str(error))
            self.emit(FeedbackEvent.ERROR)
            raise
        self.workspace.spec_detail_scroll = 0
        self._save_state()
        self.emit(FeedbackEvent.CREATE)
        self.show_notice(
            'Regenerating zero state & spec name...'
            if regenerate_name
            else 'Regenerating zero state...'
        )
        return job_id

    def remake_spec(self, spec_id: str | None = None) -> Specification:
        try:
            removed = self.planning.remake_spec(spec_id=spec_id)
        except DandyUsageError as error:
            self.show_notice(str(error))
            self.emit(FeedbackEvent.ERROR)
            raise
        self.workspace.spec_detail_scroll = 0
        self._reconcile_archive_selection('spec')
        self._save_state()
        self.emit(FeedbackEvent.CLOSE_OVERLAY)
        esc_key = self.chord_hint('escape')
        esc_suffix = f' or press {esc_key} to discard' if esc_key else ''
        self.show_notice(f'Remaking spec — revise end state{esc_suffix}')
        return removed

    def select_spec(self, spec_id: str) -> Specification:
        with self.navigation_transaction():
            spec = self.planning.select_spec(spec_id)
            self.workspace.spec_detail_scroll = 0
            self.workspace.spec_steering_open = False
            self.workspace.pending_spec_rollback_id = None
            self._save_state()
            self.emit(FeedbackEvent.NAVIGATE)
            return spec

    def step_spec(self, delta: int) -> Specification | None:
        specs = self.planning.library.visible_specs(
            include_archived=self.workspace.show_archived_specs
        )
        if not specs:
            return None
        current = self.planning.library.selected_spec
        idx = next((i for i, s in enumerate(specs) if current and s.id == current.id), 0)
        next_idx = (idx + delta) % len(specs)
        if specs[next_idx] is current and len(specs) > 1:
            return current
        return self.select_spec(specs[next_idx].id)

    def remove_spec(self, spec_id: str) -> None:
        self.planning.remove_spec(spec_id)
        self._save_state()
        self.emit(FeedbackEvent.CLOSE_OVERLAY)

    def promote_spec(self, spec_id: str | None = None) -> bool:
        try:
            moved = self.planning.promote_spec(spec_id=spec_id)
        except DandyUsageError:
            return False
        if moved:
            self._save_state()
            self.emit(FeedbackEvent.REORDER_UP)
        return moved

    def demote_spec(self, spec_id: str | None = None) -> bool:
        try:
            moved = self.planning.demote_spec(spec_id=spec_id)
        except DandyUsageError:
            return False
        if moved:
            self._save_state()
            self.emit(FeedbackEvent.REORDER_DOWN)
        return moved

    def add_criterion(self, text: str, spec_id: str | None = None) -> str:
        item = self.planning.add_criterion(text, spec_id=spec_id)
        self._save_state()
        self.emit(FeedbackEvent.CREATE)
        return item

    def remove_criterion(self, index: int, spec_id: str | None = None) -> str:
        removed = self.planning.remove_criterion(index, spec_id=spec_id)
        self._save_state()
        self.emit(FeedbackEvent.NAVIGATE)
        return removed

    def set_spec_status(self, status: WorkStatus, spec_id: str | None = None) -> Specification:
        spec = self.planning.set_spec_status(status, spec_id=spec_id)
        self._save_state()
        self.emit(FeedbackEvent.COMPLETE if status == WorkStatus.COMPLETE else FeedbackEvent.SELECT)
        return spec

    def cycle_spec_status(self) -> Specification | None:
        spec = self.planning.library.selected_spec
        if spec is None:
            return None
        return self.set_spec_status(next_manual_status(spec.status), spec.id)

    def set_spec_archived(self, archived: bool, spec_id: str | None = None) -> Specification:
        try:
            spec = self.planning.set_spec_archived(archived, spec_id=spec_id)
        except DandyUsageError as error:
            self.show_notice(str(error))
            self.emit(FeedbackEvent.ERROR)
            raise
        if archived:
            self._reconcile_archive_selection('spec')
            self.show_notice(f"Archived spec '{spec.title[:36]}' ({spec.status.label} preserved)")
        else:
            self.planning.library.selected_spec_id = spec.id
            self.show_notice(f"Restored spec '{spec.title[:36]}' ({spec.status.label})")
        self._save_state()
        self.emit(FeedbackEvent.SELECT)
        return spec

    def ask_spec_questions(self, spec_id: str | None = None) -> str | None:
        job_id = self.planning.ask_spec_questions(self.project.root, spec_id=spec_id)
        if job_id is None:
            self.show_notice('Clarifying questions unavailable')
            return None
        self.emit(FeedbackEvent.CREATE)
        self.show_notice('Checking spec for clarifying questions...')
        return job_id

    def suggest_spec_criteria(self, spec_id: str | None = None) -> str | None:
        try:
            job_id = self.planning.suggest_spec_criteria(self.project.root, spec_id=spec_id)
        except DandyUsageError as error:
            self.show_notice(str(error))
            self.emit(FeedbackEvent.ERROR)
            return None
        if job_id is None:
            self.show_notice('Criteria suggestion unavailable')
            return None
        self.emit(FeedbackEvent.CREATE)
        self.show_notice('Drafting suggested completion criteria...')
        return job_id

    def generate_plans_and_tasks(self, spec_id: str | None = None) -> str:
        try:
            job_id = self.planning.generate_plans_and_tasks(self.project.root, spec_id=spec_id)
        except SpecQuestionsUnansweredUsageError as error:
            self.show_notice(str(error))
            self.emit(FeedbackEvent.ERROR)
            raise
        self.emit(FeedbackEvent.CREATE)
        self.show_notice('Back-planning: generating plans and tasks...')
        return job_id

    def approve_spec(self, spec_id: str | None = None) -> Specification:
        try:
            spec = self.planning.approve_spec(self.project.root, spec_id=spec_id)
        except DandyUsageError as error:
            self.show_notice(str(error))
            self.emit(FeedbackEvent.ERROR)
            raise
        self._save_state()
        self.emit(FeedbackEvent.CREATE)
        if spec.generating_plans:
            self.show_notice(f"Approved '{spec.title[:36]}' — generating plans and starting...")
        else:
            self.show_notice(f"Approved '{spec.title[:36]}' — running execution")
        return spec

    def cancel_spec_approval(self, spec_id: str | None = None) -> Specification:
        spec = self.planning.cancel_spec_approval(spec_id=spec_id)
        self._save_state()
        self.emit(FeedbackEvent.SELECT)
        self.show_notice(f"Cancelled approval for '{spec.title[:36]}'")
        return spec

    def resume_spec(self, spec_id: str | None = None) -> int:
        try:
            started = self.planning.resume_spec(self.project.root, spec_id=spec_id)
        except DandyUsageError as error:
            self.show_notice(str(error))
            self.emit(FeedbackEvent.ERROR)
            return 0
        if started:
            self._save_state()
            self.emit(FeedbackEvent.CREATE)
            self.show_notice('Resumed spec execution')
        return started

    def steer_spec(self, note: str, spec_id: str | None = None) -> str:
        try:
            cleaned = self.planning.steer_spec(note, spec_id=spec_id)
        except DandyUsageError as error:
            self.show_notice(str(error))
            self.emit(FeedbackEvent.ERROR)
            return ''
        if cleaned:
            self._save_state()
            self.emit(FeedbackEvent.CREATE)
            self.show_notice(f'Guidance sent: {cleaned[:54]}')
        return cleaned

    def set_spec_search(self, query: str) -> None:
        self.planning.library.search_query = query
        self.workspace.spec_list_scroll = 0

    def create_plan(self, name: str, planned_state: str = '', spec_id: str | None = None) -> Plan:
        plan = self.planning.create_plan(name, planned_state, spec_id=spec_id)
        self._save_state()
        self.emit(FeedbackEvent.CREATE)
        return plan

    def select_plan(self, plan_id: str, spec_id: str | None = None) -> Plan:
        with self.navigation_transaction():
            plan = self.planning.select_plan(plan_id, spec_id=spec_id)
            self._save_state()
            self.emit(FeedbackEvent.NAVIGATE)
            return plan

    def step_plan(self, delta: int) -> Plan | None:
        spec = self.planning.library.selected_spec
        if spec is None:
            return None
        plans = spec.visible_plans(include_archived=False)
        if not plans:
            return None
        current = spec.selected_plan
        idx = next((i for i, p in enumerate(plans) if current and p.id == current.id), 0)
        next_idx = (idx + delta) % len(plans)
        return self.select_plan(plans[next_idx].id, spec.id)

    def update_plan(
        self, name: str | None = None, planned_state: str | None = None, plan_id: str | None = None
    ) -> Plan:
        plan = self.planning.update_plan(name=name, planned_state=planned_state, plan_id=plan_id)
        self._save_state()
        self.emit(FeedbackEvent.SELECT)
        return plan

    def promote_plan(self, plan_id: str | None = None) -> bool:
        try:
            moved = self.planning.promote_plan(plan_id=plan_id)
        except DandyUsageError:
            return False
        if moved:
            self._save_state()
            self.emit(FeedbackEvent.REORDER_UP)
        return moved

    def demote_plan(self, plan_id: str | None = None) -> bool:
        try:
            moved = self.planning.demote_plan(plan_id=plan_id)
        except DandyUsageError:
            return False
        if moved:
            self._save_state()
            self.emit(FeedbackEvent.REORDER_DOWN)
        return moved

    def set_plan_status(self, status: WorkStatus, plan_id: str | None = None) -> Plan:
        try:
            plan = self.planning.set_plan_status(
                status, plan_id=plan_id, project_root=self.project.root
            )
        except DeviationUnacknowledgedUsageError as err:
            self.show_notice(str(err))
            self.emit(FeedbackEvent.DEVIATION)
            raise
        if status == WorkStatus.APPROVED and plan.approval_countdown > 0.0:
            self.show_notice(
                f"Plan '{plan.name}' approved — starting in {int(plan.approval_countdown)}s"
            )
        self._save_state()
        self.emit(FeedbackEvent.COMPLETE if status == WorkStatus.COMPLETE else FeedbackEvent.SELECT)
        return plan

    def cycle_plan_status(self) -> Plan | None:
        plan = self.planning.library.selected_plan
        if plan is None:
            return None
        try:
            return self.set_plan_status(next_manual_status(plan.status), plan.id)
        except DeviationUnacknowledgedUsageError:
            return None

    def approve_plan(self, plan_id: str | None = None) -> Plan:
        return self.set_plan_status(WorkStatus.APPROVED, plan_id=plan_id)

    def cancel_plan_approval(self, plan_id: str | None = None) -> Plan:
        plan = self.planning.cancel_plan_approval(plan_id=plan_id)
        self._save_state()
        self.emit(FeedbackEvent.SELECT)
        self.show_notice(f"Cancelled approval for '{plan.name[:36]}'")
        return plan

    def _resolve_spec_for_checkpoint(self, spec_id: str | None = None) -> Specification | None:
        if spec_id is not None:
            try:
                return self.planning.library.find_spec(spec_id)
            except DandyUsageError:
                return None
        return self.planning.library.selected_spec

    def view_spec_checkpoint_diff(self, spec_id: str | None = None) -> bool:
        spec = self._resolve_spec_for_checkpoint(spec_id)
        checkpoint_sha = spec.first_checkpoint_sha if spec is not None else ''
        if spec is None or not checkpoint_sha:
            self.show_notice('No checkpoint recorded for this spec')
            self.emit(FeedbackEvent.ERROR)
            return False
        if self.code is None:
            self.show_notice('Git repository unavailable')
            self.emit(FeedbackEvent.ERROR)
            return False
        short_sha = checkpoint_sha[:7]
        try:
            raw_diff = self.code.diff_since(checkpoint_sha)
        except (DandyUsageError, DandyExternalError) as error:
            self.show_notice(str(error))
            self.emit(FeedbackEvent.ERROR)
            return False
        if not raw_diff.strip():
            self.show_notice(f'No changes since checkpoint {short_sha}')
            self.emit(FeedbackEvent.NAVIGATE)
            return False
        self.explorer.explorer.set_mode(EXPLORE_MODE_CHANGES)
        self.explorer.explorer.git_changes.show_diff = True
        self.explorer.explorer.git_changes.active_diff_raw = raw_diff
        self.explorer.explorer.git_changes.set_diff(parse_unified_diff(raw_diff), 'diff')
        self.select_panel('explore')
        self.explorer.explorer.focus_area = 'viewer'
        self.show_notice(f'Spec diff since checkpoint {short_sha}')
        self.emit(FeedbackEvent.SELECT)
        return True

    def arm_spec_rollback(self, spec_id: str | None = None) -> bool:
        spec = self._resolve_spec_for_checkpoint(spec_id)
        if spec is None or not spec.first_checkpoint_sha:
            self.show_notice('No checkpoint recorded for this spec')
            self.emit(FeedbackEvent.ERROR)
            return False
        self.workspace.pending_spec_rollback_id = spec.id
        self.emit(FeedbackEvent.NAVIGATE)
        return True

    def cancel_spec_rollback(self) -> None:
        if self.workspace.pending_spec_rollback_id is not None:
            self.workspace.pending_spec_rollback_id = None
            self.emit(FeedbackEvent.CLOSE_OVERLAY)

    def confirm_spec_rollback(self, spec_id: str | None = None) -> bool:
        target_id = spec_id if spec_id is not None else self.workspace.pending_spec_rollback_id
        spec = self._resolve_spec_for_checkpoint(target_id)
        self.workspace.pending_spec_rollback_id = None
        checkpoint_sha = spec.first_checkpoint_sha if spec is not None else ''
        if spec is None or not checkpoint_sha:
            self.show_notice('No checkpoint recorded for this spec')
            self.emit(FeedbackEvent.ERROR)
            return False
        if self.code is None:
            self.show_notice('Git repository unavailable')
            self.emit(FeedbackEvent.ERROR)
            return False
        if self.planning.is_agent_running:
            self.halt_agent()
        short_sha = checkpoint_sha[:7]
        try:
            self.code.rollback_to(checkpoint_sha)
        except (DandyUsageError, DandyExternalError) as error:
            self.show_notice(f'Rollback failed: {error}')
            self.emit(FeedbackEvent.ERROR)
            return False
        spec.completed_criteria.clear()
        spec.completion_summary = ''
        spec.timing.reset_completion()
        spec.timing.pause()
        if spec.is_quick:
            for plan in spec.active_plans:
                plan.checkpoint_sha = ''
                plan.status = WorkStatus.PLANNING
                plan.approval_countdown = 0.0
                for task in plan.active_tasks:
                    task.status = WorkStatus.PLANNING
            spec.status = WorkStatus.PLANNING
        else:
            spec.plans.clear()
            spec.selected_plan_id = None
            spec.status = WorkStatus.REVIEWING if spec.is_valid else WorkStatus.PLANNING
        self.console.log(
            ConsoleEntryKind.SYSTEM, 'Spec', f"Rolled back '{spec.title}' to checkpoint {short_sha}"
        )
        self.explorer.refresh()
        self.trigger_git_refresh()
        self._save_state()
        self.show_notice(f'Rolled back to checkpoint {short_sha}')
        self.emit(FeedbackEvent.SELECT)
        return True

    def set_plan_archived(self, archived: bool, plan_id: str | None = None) -> Plan:
        try:
            plan = self.planning.set_plan_archived(
                archived, plan_id=plan_id, project_root=self.project.root
            )
        except DandyUsageError as error:
            self.show_notice(str(error))
            self.emit(FeedbackEvent.ERROR)
            raise
        spec, _ = self.planning.library.locate_plan(plan.id)
        if archived:
            spec.reconcile_selection(include_archived=False)
            selected_plan = self.planning.library.selected_plan
            if selected_plan is not None:
                selected_plan.reconcile_selection(include_archived=False)
            self.show_notice(f"Archived plan '{plan.name[:36]}' ({plan.status.label} preserved)")
        else:
            spec.selected_plan_id = plan.id
            self.show_notice(f"Restored plan '{plan.name[:36]}' ({plan.status.label})")
        self._save_state()
        self.emit(FeedbackEvent.SELECT)
        return plan

    def validate_spec_criteria(self, spec_id: str | None = None) -> str | None:
        try:
            spec = self.planning.resolve_spec(spec_id)
        except DandyUsageError:
            return None
        if spec.archived:
            self.show_notice('Restore spec before validating criteria')
            self.emit(FeedbackEvent.ERROR)
            return None
        if spec.is_quick:
            self.show_notice('Quick specs skip criteria validation')
            self.emit(FeedbackEvent.NAVIGATE)
            return None
        if spec.validating_criteria:
            self.show_notice('Criteria validation is already running')
            self.emit(FeedbackEvent.NAVIGATE)
            return None
        if not spec.criteria:
            self.show_notice('Add completion criteria before validating')
            self.emit(FeedbackEvent.ERROR)
            return None
        if spec.all_criteria_complete:
            self.show_notice('All completion criteria are already validated')
            self.emit(FeedbackEvent.NAVIGATE)
            return None
        if not spec.all_plans_complete:
            self.show_notice('Complete all active plans before validating criteria')
            self.emit(FeedbackEvent.ERROR)
            return None
        if spec.unacknowledged_deviation_count > 0:
            self.show_notice('Acknowledge pending deviations before validating criteria')
            self.emit(FeedbackEvent.DEVIATION)
            return None
        job_id = self.planning.validate_spec_criteria(self.project.root, spec.id)
        if job_id is None:
            self.show_notice('Criteria validator is unavailable')
            self.emit(FeedbackEvent.ERROR)
            return None
        remaining = len(spec.criteria) - len(spec.completed_criteria)
        self._save_state()
        self.emit(FeedbackEvent.CREATE)
        self.show_notice(
            f'Validating {remaining} outstanding {"criterion" if remaining == 1 else "criteria"}...'
        )
        return job_id

    def generate_plan_tasks(self, plan_id: str | None = None) -> str:
        job_id = self.planning.generate_plan_tasks(self.project.root, plan_id=plan_id)
        self.emit(FeedbackEvent.CREATE)
        self.show_notice('Generating tasks for plan...')
        return job_id

    def create_task(self, instructions: str, plan_id: str | None = None) -> Task:
        task = self.planning.create_task(instructions, plan_id=plan_id)
        self._save_state()
        self.emit(FeedbackEvent.CREATE)
        return task

    def select_task(self, task_id: str) -> Task:
        with self.navigation_transaction():
            task = self.planning.select_task(task_id)
            self._save_state()
            self.emit(FeedbackEvent.NAVIGATE)
            return task

    def step_task(self, delta: int) -> Task | None:
        plan = self.planning.library.selected_plan
        if plan is None:
            return None
        tasks = plan.visible_tasks(include_archived=False)
        if not tasks:
            return None
        current = plan.selected_task
        idx = next((i for i, t in enumerate(tasks) if current and t.id == current.id), 0)
        next_idx = (idx + delta) % len(tasks)
        return self.select_task(tasks[next_idx].id)

    def set_task_status(self, status: WorkStatus, task_id: str | None = None) -> Task:
        task = self.planning.set_task_status(
            status, task_id=task_id, project_root=self.project.root
        )
        self._save_state()
        self.emit(FeedbackEvent.COMPLETE if status == WorkStatus.COMPLETE else FeedbackEvent.SELECT)
        return task

    def cycle_task_status(self) -> Task | None:
        task = self.planning.library.selected_task
        if task is None:
            return None
        return self.set_task_status(next_manual_status(task.status), task.id)

    def update_task(self, instructions: str, task_id: str | None = None) -> Task:
        task = self.planning.update_task(instructions, task_id=task_id)
        self._save_state()
        self.emit(FeedbackEvent.SELECT)
        return task

    def promote_task(self, task_id: str | None = None) -> bool:
        try:
            moved = self.planning.promote_task(task_id=task_id)
        except DandyUsageError:
            return False
        if moved:
            self._save_state()
            self.emit(FeedbackEvent.REORDER_UP)
        return moved

    def demote_task(self, task_id: str | None = None) -> bool:
        try:
            moved = self.planning.demote_task(task_id=task_id)
        except DandyUsageError:
            return False
        if moved:
            self._save_state()
            self.emit(FeedbackEvent.REORDER_DOWN)
        return moved

    def set_task_archived(self, archived: bool, task_id: str | None = None) -> Task:
        try:
            task = self.planning.set_task_archived(archived, task_id=task_id)
        except DandyUsageError as error:
            self.show_notice(str(error))
            self.emit(FeedbackEvent.ERROR)
            raise
        _spec, plan, _ = self.planning.library.locate_task(task.id)
        if archived:
            plan.reconcile_selection(include_archived=False)
            self.show_notice(f'Archived task ({task.status.label} preserved)')
        else:
            plan.selected_task_id = task.id
            self.show_notice(f'Restored task ({task.status.label})')
        self._save_state()
        self.emit(FeedbackEvent.SELECT)
        return task

    def toggle_archive_selected(self) -> bool:
        active_panel = self.workspace.active_panel
        try:
            if active_panel == 'discover':
                chat = self.discover.library.selected_chat
                if chat is None:
                    return False
                include_archived = self.workspace.show_archived_chats
                visible_before = self.discover.library.visible_chats(
                    include_archived=include_archived
                )
                previous_index = next(
                    (index for index, item in enumerate(visible_before) if item.id == chat.id), None
                )
                self.discover.library.set_chat_archived(chat.id, not chat.archived)
                self.discover.library.reconcile_selection(
                    include_archived=include_archived, preferred_index=previous_index
                )
                self._save_state()
                self.emit(FeedbackEvent.SELECT)
                self.show_notice(
                    f"Archived chat '{chat.title[:36]}'"
                    if chat.archived
                    else f"Restored chat '{chat.title[:36]}'"
                )
                return True
            if active_panel == 'spec':
                spec = self.planning.library.selected_spec
                if spec is None:
                    return False
                self.set_spec_archived(not spec.archived, spec.id)
                return True
        except DandyUsageError:
            return False
        return False

    def set_show_archived(self, panel_id: str, visible: bool) -> bool:
        actual = self.workspace.set_show_archived(panel_id, visible)
        self._reconcile_archive_selection(panel_id)
        self.emit(FeedbackEvent.NAVIGATE)
        return actual

    def toggle_show_archived(self, panel_id: str | None = None) -> bool:
        target_panel = panel_id if panel_id is not None else self.workspace.active_panel
        if target_panel not in ('discover', 'spec'):
            return False
        actual = self.workspace.toggle_show_archived(target_panel)
        self._reconcile_archive_selection(target_panel)
        self.emit(FeedbackEvent.NAVIGATE)
        return actual

    def _reconcile_archive_selection(self, panel_id: str) -> None:
        if panel_id == 'discover':
            self.discover.library.reconcile_selection(
                include_archived=self.workspace.show_archived_chats
            )
            return
        if panel_id == 'spec':
            self.planning.library.reconcile_selection(
                include_archived=self.workspace.show_archived_specs
            )
            spec = self.planning.library.selected_spec
            if spec is not None:
                spec.reconcile_selection(include_archived=False)
            plan = self.planning.library.selected_plan
            if plan is not None:
                plan.reconcile_selection(include_archived=False)

    def run_task(self, task_id: str | None = None) -> Task:
        task = self.planning.run_task(self.project.root, task_id=task_id)
        self._save_state()
        self.emit(FeedbackEvent.CREATE)
        self.show_notice('Agent started task')
        return task

    def run_plan(self, plan_id: str | None = None) -> int:
        started = self.planning.run_plan(self.project.root, plan_id=plan_id)
        if started:
            self._save_state()
            self.emit(FeedbackEvent.CREATE)
            self.show_notice(f'Agent running {started} task(s)')
        return started

    def halt_agent(self) -> bool:
        halted = self.planning.halt_agent()
        if halted:
            self._save_state()
            self.emit(FeedbackEvent.CLOSE_OVERLAY)
            self.show_notice('Agent halted')
        return halted

    def resume_agent(self, plan_id: str | None = None) -> int:
        try:
            started = self.planning.resume_plan(self.project.root, plan_id=plan_id)
        except DandyUsageError as error:
            self.show_notice(str(error))
            self.emit(FeedbackEvent.ERROR)
            return 0
        if started:
            self._save_state()
            self.emit(FeedbackEvent.CREATE)
            self.show_notice(f'Resumed agent ({started} task(s))')
        return started

    def has_stuck_background_workers(self) -> bool:
        return bool(self._agent.has_pending_workers or self._bot.has_pending_workers)

    @staticmethod
    def _run_close_step(action: Callable[[], object]) -> None:
        try:
            action()
        except Exception:
            # Declared best-effort boundary (verified-live): a failure in one shutdown step must never skip remaining teardown.
            return

    @staticmethod
    def _close_with_timeout(target: object, timeout: float, *, kwarg: str) -> None:
        close_fn = getattr(target, 'close', None)
        if not callable(close_fn):
            return
        try:
            close_fn(**{kwarg: timeout})
        except TypeError:
            close_fn()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._run_close_step(self.close_debug_inspector)
        self._run_close_step(self.planning.halt_agent)
        self._run_close_step(self._flush_state)

        self._run_close_step(self.git.request_stop)
        if self._status_worker is not None:
            stop_status = getattr(self._status_worker, 'request_stop', None)
            if callable(stop_status):
                self._run_close_step(stop_status)
        if self._read_worker is not None:
            stop_read = getattr(self._read_worker, 'request_stop', None)
            if callable(stop_read):
                self._run_close_step(stop_read)

        self._run_close_step(self.terminal.close)
        self._run_close_step(self.planning.close)

        deadline = time.monotonic() + 2.5

        def _remaining_timeout(cap: float) -> float:
            return max(0.05, min(cap, deadline - time.monotonic()))

        self._run_close_step(
            lambda: self._close_with_timeout(
                self._agent, _remaining_timeout(1.5), kwarg='wait_timeout'
            )
        )
        self._run_close_step(
            lambda: self._close_with_timeout(
                self._bot, _remaining_timeout(1.2), kwarg='wait_timeout'
            )
        )
        self._run_close_step(
            lambda: self._close_with_timeout(
                self.git, _remaining_timeout(0.8), kwarg='join_timeout'
            )
        )
        if self._usage_monitor is not None:
            self._run_close_step(self._usage_monitor.close)
        if self._status_worker is not None:
            status_worker = self._status_worker
            self._run_close_step(
                lambda: self._close_with_timeout(
                    status_worker, _remaining_timeout(0.6), kwarg='join_timeout'
                )
            )
        if self._read_worker is not None:
            read_worker = self._read_worker
            self._run_close_step(
                lambda: self._close_with_timeout(
                    read_worker, _remaining_timeout(0.6), kwarg='join_timeout'
                )
            )
        if self._state_repository is not None:
            close_repo = getattr(self._state_repository, 'close', None)
            if callable(close_repo):
                self._run_close_step(close_repo)

    def record_deviation(self, summary: str, task_id: str | None = None) -> Deviation:
        dev = self.planning.record_deviation(summary, task_id=task_id)
        self._save_state()
        self.emit(FeedbackEvent.DEVIATION)
        return dev

    def acknowledge_deviation(self, deviation_id: str) -> Deviation:
        dev = self.planning.acknowledge_deviation(deviation_id, project_root=self.project.root)
        self._save_state()
        self.emit(FeedbackEvent.COMPLETE)
        return dev

    def unacknowledge_deviation(self, deviation_id: str) -> Deviation:
        dev = self.planning.unacknowledge_deviation(deviation_id)
        self._save_state()
        self.emit(FeedbackEvent.SELECT)
        return dev

    def acknowledge_next_deviation(self) -> Deviation | None:
        spec = self.planning.library.selected_spec
        if spec is None:
            return None
        pending = spec.unacknowledged_deviations
        if not pending:
            return None
        _plan, _task, next_dev = pending[0]
        dev = self.acknowledge_deviation(next_dev.id)
        remaining = spec.unacknowledged_deviation_count
        if remaining == 0:
            self.show_notice('All deviations on spec acknowledged')
        else:
            self.show_notice(f'Deviation acknowledged ({remaining} remaining)')
        return dev

    def inspect_deviation(self, deviation_id: str | None = None) -> Deviation | None:
        target_deviation: Deviation | None = None
        if deviation_id is not None:
            try:
                spec, plan, task, found_id = self.planning.library.locate_deviation(deviation_id)
            except DandyUsageError:
                return None
            self._reveal_archived_ancestors(spec=spec, plan=plan, task=task)
            self.planning.select_task(task.id)
            target_deviation = next((dev for dev in task.deviations if dev.id == found_id), None)
        else:
            spec = self.planning.library.selected_spec
            if spec is not None and spec.all_deviations:
                pending = spec.unacknowledged_deviations
                _chosen_plan, chosen_task, chosen_dev = (
                    pending[0] if pending else spec.all_deviations[0]
                )
                self.planning.select_task(chosen_task.id)
                target_deviation = chosen_dev
        if target_deviation is None:
            self.show_notice('No deviations to inspect')
            return None
        self.workspace_service.close_settings()
        self.workspace_service.close_connection_dropdown()
        self.workspace_service.close_system_dropdown()
        self.keymap.cancel_capture()
        self.palette.close()
        self.workspace.inspected_question_id = None
        self.workspace.pending_question_advance = None
        self.workspace.inspected_tension_id = None
        self.workspace.tension_counter_draft = ''
        self.workspace.tension_inspector_scroll = 0
        self.workspace.tension_slide.clear()
        self.workspace.pending_tension_advance = None
        self.workspace.inspected_deviation_id = target_deviation.id
        self.workspace.deviation_inspector_scroll = 0
        self.workspace.deviation_slide.clear()
        self.workspace.pending_deviation_advance = None
        self.emit(FeedbackEvent.OPEN_OVERLAY)
        return target_deviation

    def close_deviation_inspector(self) -> None:
        if self.workspace.inspected_deviation_id is None:
            return
        self.workspace.inspected_deviation_id = None
        self.workspace.deviation_inspector_scroll = 0
        self.workspace.pending_deviation_advance = None
        self.workspace.inspected_question_id = None
        self.workspace.question_inspector_scroll = 0
        self.workspace.pending_question_advance = None
        self.workspace.question_slide.clear()
        self.workspace.deviation_slide.clear()
        self.emit(FeedbackEvent.CLOSE_OVERLAY)

    def _spec_deviation_entries(
        self, spec: Specification, plan: Plan, task: Task
    ) -> list[tuple[Plan, Task, Deviation]]:
        if task.archived or plan.archived:
            return [(plan, task, dev) for dev in task.deviations]
        return spec.all_deviations

    def deviation_context_for(
        self, deviation_id: str
    ) -> tuple[Specification, Plan, Task, Deviation, int, int] | None:
        try:
            spec, plan, task, found_id = self.planning.library.locate_deviation(deviation_id)
        except DandyUsageError:
            return None
        deviation = next((dev for dev in task.deviations if dev.id == found_id), None)
        if deviation is None:
            return None
        all_entries = self._spec_deviation_entries(spec, plan, task)
        position = next(
            (
                index
                for index, (_pair_plan, _pair_task, pair_dev) in enumerate(all_entries)
                if pair_dev.id == deviation.id
            ),
            0,
        )
        return spec, plan, task, deviation, position, len(all_entries)

    def inspected_deviation_context(
        self,
    ) -> tuple[Specification, Plan, Task, Deviation, int, int] | None:
        deviation_id = self.workspace.inspected_deviation_id
        if deviation_id is None:
            return None
        context = self.deviation_context_for(deviation_id)
        if context is None:
            self.workspace.inspected_deviation_id = None
            self.workspace.deviation_slide.clear()
        return context

    def step_inspected_deviation(self, delta: int) -> Deviation | None:
        self.workspace.pending_deviation_advance = None
        context = self.inspected_deviation_context()
        if context is None:
            return None
        spec, plan, task, current_deviation, position, total = context
        if total <= 1:
            return current_deviation
        all_entries = self._spec_deviation_entries(spec, plan, task)
        _next_plan, next_task, next_deviation = all_entries[(position + delta) % total]
        if next_deviation.id != current_deviation.id:
            self.workspace.deviation_slide.start(
                outgoing_id=current_deviation.id,
                direction=1 if delta >= 0 else -1,
                outgoing_scroll=self.workspace.deviation_inspector_scroll,
                outgoing_acknowledged=current_deviation.acknowledged,
                animate=self.settings.animations,
            )
        self.planning.select_task(next_task.id)
        self.workspace.inspected_deviation_id = next_deviation.id
        self.workspace.deviation_inspector_scroll = 0
        self.emit(FeedbackEvent.NAVIGATE)
        return next_deviation

    def acknowledge_inspected_deviation(self, *, advance: bool = True) -> Deviation | None:
        context = self.inspected_deviation_context()
        if context is None:
            return None
        spec, plan, task, deviation, position, _total = context
        if not deviation.acknowledged:
            self.acknowledge_deviation(deviation.id)
        all_entries = self._spec_deviation_entries(spec, plan, task)
        remaining_entries = [
            (entry_plan, entry_task, entry_dev)
            for entry_plan, entry_task, entry_dev in all_entries
            if not entry_dev.acknowledged
        ]
        if not remaining_entries:
            self.show_notice('All deviations on spec acknowledged')
            return deviation
        self.show_notice(f'Deviation acknowledged ({len(remaining_entries)} remaining on spec)')
        if advance:
            total = len(all_entries)
            for offset in range(1, total + 1):
                _cand_plan, candidate_task, candidate_dev = all_entries[(position + offset) % total]
                if not candidate_dev.acknowledged:
                    self.workspace.pending_deviation_advance = PendingInspectorAdvance(
                        source_id=deviation.id,
                        target_id=candidate_dev.id,
                        target_task_id=candidate_task.id,
                    )
                    break
        return deviation

    def unacknowledge_inspected_deviation(self) -> Deviation | None:
        self.workspace.pending_deviation_advance = None
        context = self.inspected_deviation_context()
        if context is None:
            return None
        spec, _plan, _task, deviation, _position, _total = context
        if deviation.acknowledged:
            self.unacknowledge_deviation(deviation.id)
        unack_count = spec.unacknowledged_deviation_count
        self.show_notice(f'Deviation unacknowledged ({unack_count} unacknowledged on spec)')
        return deviation

    def toggle_inspected_deviation_acknowledged(self, *, advance: bool = True) -> Deviation | None:
        context = self.inspected_deviation_context()
        if context is None:
            return None
        _spec, _plan, _task, deviation, _position, _total = context
        if deviation.acknowledged:
            return self.unacknowledge_inspected_deviation()
        return self.acknowledge_inspected_deviation(advance=advance)

    def plan_deviation_fix(self, deviation_id: str | None = None) -> str:
        target_id = deviation_id or self.workspace.inspected_deviation_id
        if target_id is None:
            error_message = 'No deviation selected to fix'
            raise InvalidPlanUsageError(error_message)
        job_id = self.planning.plan_deviation_fix(target_id, self.project.root)
        self.emit(FeedbackEvent.CREATE)
        self.show_notice('Planning fix for deviation…')
        self._save_state()
        return job_id

    def plan_inspected_deviation_fix(self) -> str | None:
        try:
            return self.plan_deviation_fix()
        except DandyUsageError as error:
            error_message = str(error)
            self.emit(FeedbackEvent.ERROR)
            self.show_notice(error_message)
            self.console.log(ConsoleEntryKind.ERROR, 'Planner', error_message)
            return None

    def explain_deviation(self, deviation_id: str | None = None) -> DiscoverChat:
        target_id = deviation_id or self.workspace.inspected_deviation_id
        context = self.deviation_context_for(target_id) if target_id is not None else None
        if context is None:
            error_message = 'No deviation selected to explain'
            raise InvalidPlanUsageError(error_message)
        spec, plan, task, deviation, _position, _total = context
        self.close_deviation_inspector()
        with self.navigation_transaction():
            chat_title = f'Explain deviation: {plan.name}'
            if len(chat_title) > 64:
                chat_title = chat_title[:63].rstrip() + '…'
            chat = self.create_discover_chat(title=chat_title)
            self.select_panel('discover')
            self.discover.set_focus_area('chat')
            prompt = '\n'.join(
                [
                    'Please explain this deviation and what is going on in the codebase.',
                    '',
                    f'- **Spec:** {spec.title}',
                    f'- **Plan:** {plan.name}',
                    f'- **Task:** {task.instructions}',
                    f'- **Status:** {"Acknowledged" if deviation.acknowledged else "Unacknowledged"}',
                    f'- **Deviation:** {deviation.summary}',
                    '',
                    (
                        'Inspect the relevant files and explain in plain language what happened, '
                        'why this deviation was flagged, whether it is a real issue or benign, '
                        'and what I should do next.'
                    ),
                ]
            )
            self.send_discover_message(prompt, chat_id=chat.id, include_pending_attachments=False)
        self.show_notice('Explaining deviation in Discover…')
        return chat

    def explain_inspected_deviation(self) -> DiscoverChat | None:
        try:
            return self.explain_deviation()
        except DandyUsageError as error:
            error_message = str(error)
            self.emit(FeedbackEvent.ERROR)
            self.show_notice(error_message)
            self.console.log(ConsoleEntryKind.ERROR, 'Discover', error_message)
            return None

    def scroll_deviation_inspector(self, delta_lines: float, *, animated: bool = False) -> None:
        if self.workspace.inspected_deviation_id is None:
            return
        self.workspace.smooth_scroll_by('deviation_inspector', delta_lines, animated=animated)

    def check_spec_tensions(self, spec_id: str | None = None) -> str | None:
        try:
            job_id = self.planning.check_spec_tensions(self.project.root, spec_id=spec_id)
        except DandyUsageError as error:
            self.show_notice(str(error))
            self.emit(FeedbackEvent.ERROR)
            return None
        if job_id is None:
            self.show_notice('Crucible tension check unavailable (check Challenge Level setting)')
            return None
        self._save_state()
        self.emit(FeedbackEvent.SELECT)
        self.show_notice('Checking spec for design tensions…')
        return job_id

    def inspect_spec_tension(
        self, tension_id: str | None = None, spec_id: str | None = None
    ) -> SpecTension | None:
        target_spec: Specification | None = None
        target_tension: SpecTension | None = None
        if tension_id is not None:
            try:
                found_spec, found_id = self.planning.library.locate_tension(tension_id)
            except DandyUsageError:
                return None
            self._reveal_archived_ancestors(spec=found_spec)
            self.planning.select_spec(found_spec.id)
            target_spec = found_spec
            target_tension = next((t for t in found_spec.tensions if t.id == found_id), None)
        else:
            if spec_id is not None:
                try:
                    target_spec = self.planning.library.find_spec(spec_id)
                except DandyUsageError:
                    target_spec = None
            else:
                target_spec = self.planning.library.selected_spec
            if target_spec is not None and target_spec.tensions:
                open_items = target_spec.open_tensions
                target_tension = open_items[0] if open_items else target_spec.tensions[0]
        if target_spec is None or target_tension is None:
            self.show_notice('No design tensions to inspect')
            return None
        self.workspace_service.close_settings()
        self.workspace_service.close_project_dropdown()
        self.workspace_service.close_branch_dropdown()
        self.workspace_service.close_connection_dropdown()
        self.workspace_service.close_system_dropdown()
        self.keymap.cancel_capture()
        self.palette.close()
        self.workspace.inspected_deviation_id = None
        self.workspace.pending_deviation_advance = None
        self.workspace.inspected_question_id = None
        self.workspace.pending_question_advance = None
        self.workspace.inspected_tension_id = target_tension.id
        self.workspace.tension_counter_draft = ''
        self.workspace.tension_inspector_scroll = 0
        self.workspace.tension_slide.clear()
        self.workspace.pending_tension_advance = None
        self.emit(FeedbackEvent.OPEN_OVERLAY)
        return target_tension

    def close_tension_inspector(self) -> None:
        if self.workspace.inspected_tension_id is None:
            return
        self.workspace.inspected_tension_id = None
        self.workspace.tension_counter_draft = ''
        self.workspace.tension_inspector_scroll = 0
        self.workspace.tension_slide.clear()
        self.workspace.pending_tension_advance = None
        self.emit(FeedbackEvent.CLOSE_OVERLAY)

    def tension_context_for(
        self, tension_id: str
    ) -> tuple[Specification, SpecTension, int, int] | None:
        try:
            spec, found_id = self.planning.library.locate_tension(tension_id)
        except DandyUsageError:
            return None
        tension = next((t for t in spec.tensions if t.id == found_id), None)
        if tension is None:
            return None
        position = next((i for i, t in enumerate(spec.tensions) if t.id == tension.id), 0)
        return spec, tension, position, len(spec.tensions)

    def inspected_tension_context(self) -> tuple[Specification, SpecTension, int, int] | None:
        tension_id = self.workspace.inspected_tension_id
        if tension_id is None:
            return None
        context = self.tension_context_for(tension_id)
        if context is None:
            self.workspace.inspected_tension_id = None
            self.workspace.tension_slide.clear()
        return context

    def step_inspected_tension(self, delta: int) -> SpecTension | None:
        self.workspace.pending_tension_advance = None
        context = self.inspected_tension_context()
        if context is None:
            return None
        spec, current_tension, position, total = context
        if total <= 1:
            return current_tension
        next_tension = spec.tensions[(position + delta) % total]
        if next_tension.id != current_tension.id:
            self.workspace.tension_slide.start(
                outgoing_id=current_tension.id,
                direction=1 if delta >= 0 else -1,
                outgoing_scroll=self.workspace.tension_inspector_scroll,
                outgoing_acknowledged=not current_tension.is_open,
                animate=self.settings.animations,
            )
        self.workspace.inspected_tension_id = next_tension.id
        self.workspace.tension_counter_draft = ''
        self.workspace.tension_inspector_scroll = 0
        self.emit(FeedbackEvent.NAVIGATE)
        return next_tension

    def scroll_tension_inspector(self, delta_lines: float, *, animated: bool = False) -> None:
        if self.workspace.inspected_tension_id is None:
            return
        self.workspace.smooth_scroll_by('tension_inspector', delta_lines, animated=animated)

    def _advance_or_close_tension_inspector(
        self, spec: Specification, resolved_tension_id: str
    ) -> None:
        if self.workspace.inspected_tension_id != resolved_tension_id:
            return
        self.workspace.tension_counter_draft = ''
        total = len(spec.tensions)
        current_pos = next(
            (index for index, item in enumerate(spec.tensions) if item.id == resolved_tension_id), 0
        )
        next_target_id: str | None = None
        for offset in range(1, total + 1):
            candidate = spec.tensions[(current_pos + offset) % total]
            if candidate.is_open:
                next_target_id = candidate.id
                break
        self.workspace.pending_tension_advance = PendingInspectorAdvance(
            source_id=resolved_tension_id, target_id=next_target_id
        )

    def adopt_spec_tension(
        self, tension_id: str | None = None, *, spec_id: str | None = None
    ) -> SpecTension | None:
        target_id = tension_id or self.workspace.inspected_tension_id
        if target_id is None:
            self.show_notice('No design tension selected')
            self.emit(FeedbackEvent.ERROR)
            return None
        try:
            spec, tension = self.planning.adopt_spec_tension(target_id, spec_id=spec_id)
        except DandyUsageError as error:
            self.show_notice(str(error))
            self.emit(FeedbackEvent.ERROR)
            return None
        self._save_state()
        self.emit(FeedbackEvent.COMPLETE)
        self.show_notice(f"Adopted {tension.kind_label} into '{spec.title}'")
        self._advance_or_close_tension_inspector(spec, tension.id)
        return tension

    def counter_spec_tension(
        self, tension_id: str | None = None, reason: str = '', *, spec_id: str | None = None
    ) -> SpecTension | None:
        target_id = tension_id or self.workspace.inspected_tension_id
        if target_id is None:
            self.show_notice('No design tension selected')
            self.emit(FeedbackEvent.ERROR)
            return None
        try:
            spec, tension = self.planning.counter_spec_tension(target_id, reason, spec_id=spec_id)
        except (DandyUsageError, ValueError) as error:
            self.show_notice(str(error))
            self.emit(FeedbackEvent.ERROR)
            return None
        self._save_state()
        self.emit(FeedbackEvent.SELECT)
        self.show_notice(f'Held ground on {tension.kind_label}')
        self._advance_or_close_tension_inspector(spec, tension.id)
        return tension

    def spar_spec_tension(self, tension_id: str | None = None) -> DiscoverChat | None:
        target_id = tension_id or self.workspace.inspected_tension_id
        context = self.tension_context_for(target_id) if target_id is not None else None
        if context is None:
            self.show_notice('No design tension selected to spar on')
            self.emit(FeedbackEvent.ERROR)
            return None
        spec, tension, _position, _total = context
        self.close_tension_inspector()
        with self.navigation_transaction():
            chat_title = f'Spar: {spec.title}'
            if len(chat_title) > 64:
                chat_title = chat_title[:63].rstrip() + '…'
            chat = self.create_discover_chat(title=chat_title)
            self.select_panel('discover')
            self.discover.set_focus_area('chat')
            prompt_lines = [
                f'Let us stress-test this **{tension.kind_label}** tension raised on spec **{spec.title}**.',
                '',
                f'- **Spec End State:** {spec.end_state}',
                f'- **Tension Claim:** {tension.claim}',
            ]
            if tension.evidence:
                prompt_lines.append('- **Evidence:**')
                prompt_lines.extend(f'  - {item}' for item in tension.evidence)
            if tension.proposed_end_state:
                prompt_lines.append(f'- **Proposed End State:** {tension.proposed_end_state}')
            prompt_lines.extend(
                [
                    '',
                    (
                        'Challenge my assumptions honestly: inspect the evidence in the codebase, '
                        'compare my current framing against this tension, and help me decide '
                        'whether to evolve the spec, hold my ground, '
                        'or explore a bolder third path.'
                    ),
                ]
            )
            self.send_discover_message(
                '\n'.join(prompt_lines), chat_id=chat.id, include_pending_attachments=False
            )
        self.show_notice('Opened tension in Discover to spar…')
        return chat

    def inspect_spec_question(
        self, question_id: str | None = None, spec_id: str | None = None
    ) -> SpecQuestion | None:
        target_spec: Specification | None = None
        target_question: SpecQuestion | None = None
        if question_id is not None:
            try:
                found_spec, found_id = self.planning.library.locate_question(question_id)
            except DandyUsageError:
                return None
            self._reveal_archived_ancestors(spec=found_spec)
            self.planning.select_spec(found_spec.id)
            target_spec = found_spec
            target_question = next((q for q in found_spec.questions if q.id == found_id), None)
        else:
            if spec_id is not None:
                try:
                    target_spec = self.planning.library.find_spec(spec_id)
                except DandyUsageError:
                    target_spec = None
            else:
                target_spec = self.planning.library.selected_spec
            if target_spec is not None and target_spec.questions:
                pending = target_spec.unanswered_questions
                target_question = pending[0] if pending else target_spec.questions[0]
        if target_spec is None or target_question is None:
            self.show_notice('No spec questions to inspect')
            return None
        self.workspace_service.close_settings()
        self.workspace_service.close_project_dropdown()
        self.workspace_service.close_branch_dropdown()
        self.workspace_service.close_connection_dropdown()
        self.workspace_service.close_system_dropdown()
        self.keymap.cancel_capture()
        self.palette.close()
        self.workspace.inspected_deviation_id = None
        self.workspace.pending_deviation_advance = None
        self.workspace.inspected_tension_id = None
        self.workspace.tension_counter_draft = ''
        self.workspace.tension_inspector_scroll = 0
        self.workspace.tension_slide.clear()
        self.workspace.pending_tension_advance = None
        self.workspace.inspected_question_id = target_question.id
        self.workspace.question_inspector_scroll = 0
        self.workspace.question_slide.clear()
        self.workspace.pending_question_advance = None
        self.emit(FeedbackEvent.OPEN_OVERLAY)
        return target_question

    def close_question_inspector(self) -> None:
        if self.workspace.inspected_question_id is None:
            return
        self.workspace.inspected_question_id = None
        self.workspace.question_inspector_scroll = 0
        self.workspace.question_slide.clear()
        self.workspace.pending_question_advance = None
        self.emit(FeedbackEvent.CLOSE_OVERLAY)

    def question_context_for(
        self, question_id: str
    ) -> tuple[Specification, SpecQuestion, int, int] | None:
        try:
            spec, found_id = self.planning.library.locate_question(question_id)
        except DandyUsageError:
            return None
        question = next((q for q in spec.questions if q.id == found_id), None)
        if question is None:
            return None
        position = next((i for i, q in enumerate(spec.questions) if q.id == question.id), 0)
        return spec, question, position, len(spec.questions)

    def inspected_question_context(self) -> tuple[Specification, SpecQuestion, int, int] | None:
        question_id = self.workspace.inspected_question_id
        if question_id is None:
            return None
        context = self.question_context_for(question_id)
        if context is None:
            self.workspace.inspected_question_id = None
            self.workspace.question_slide.clear()
        return context

    def step_inspected_question(self, delta: int) -> SpecQuestion | None:
        self.workspace.pending_question_advance = None
        context = self.inspected_question_context()
        if context is None:
            return None
        spec, current_question, position, total = context
        if total <= 1:
            return current_question
        next_question = spec.questions[(position + delta) % total]
        if next_question.id != current_question.id:
            self.workspace.question_slide.start(
                outgoing_id=current_question.id,
                direction=1 if delta >= 0 else -1,
                outgoing_scroll=self.workspace.question_inspector_scroll,
                outgoing_acknowledged=current_question.answered,
                animate=self.settings.animations,
            )
        self.workspace.inspected_question_id = next_question.id
        self.workspace.question_inspector_scroll = 0
        self.emit(FeedbackEvent.NAVIGATE)
        return next_question

    def scroll_question_inspector(self, delta_lines: float, *, animated: bool = False) -> None:
        if self.workspace.inspected_question_id is None:
            return
        self.workspace.smooth_scroll_by('question_inspector', delta_lines, animated=animated)

    def answer_spec_question(
        self, question_id: str, answer: str, *, spec_id: str | None = None, advance: bool = True
    ) -> SpecQuestion | None:
        cleaned = answer.strip()
        if not cleaned:
            self.show_notice('Answer cannot be empty')
            self.emit(FeedbackEvent.ERROR)
            return None
        context = self.question_context_for(question_id)
        previous_position = context[2] if context is not None else 0
        try:
            spec, question, quick_activated, criteria_suggested, followup_checking = (
                self.planning.answer_spec_question(
                    question_id, cleaned, self.project.root, spec_id=spec_id
                )
            )
        except (DandyUsageError, ValueError) as error:
            self.show_notice(str(error))
            self.emit(FeedbackEvent.ERROR)
            return None
        self._save_state()
        self.emit(FeedbackEvent.COMPLETE)

        remaining = spec.unanswered_questions
        if not remaining:
            if followup_checking:
                self.show_notice('Answers recorded — checking for follow-up questions...')
            elif quick_activated:
                self.show_notice(
                    f"All questions answered — quick spec '{spec.title}' auto-approved"
                )
            elif criteria_suggested:
                self.show_notice('All questions answered — suggesting completion criteria...')
            elif spec.generating_plans:
                self.show_notice('All questions answered — generating plans...')
            else:
                self.show_notice('All spec questions answered')
            if advance and self.workspace.inspected_question_id == question.id:
                self.workspace.pending_question_advance = PendingInspectorAdvance(
                    source_id=question.id, target_id=None
                )
            return question

        self.show_notice(f'Question answered ({len(remaining)} remaining)')
        if advance and self.workspace.inspected_question_id == question.id:
            total = len(spec.questions)
            for offset in range(1, total + 1):
                candidate = spec.questions[(previous_position + offset) % total]
                if not candidate.answered:
                    self.workspace.pending_question_advance = PendingInspectorAdvance(
                        source_id=question.id, target_id=candidate.id
                    )
                    break
        return question

    def answer_inspected_question_with_option(self, option_index: int = 0) -> SpecQuestion | None:
        context = self.inspected_question_context()
        if context is None:
            return None
        spec, question, _pos, _total = context
        if not question.options:
            return None
        if not (0 <= option_index < len(question.options)):
            return None
        return self.answer_spec_question(
            question.id, question.options[option_index], spec_id=spec.id, advance=True
        )

    def use_recommended_question_answer(self) -> SpecQuestion | None:
        context = self.inspected_question_context()
        if context is None:
            return None
        spec, question, _pos, _total = context
        recommended = question.recommended_option or 'Use recommended default'
        return self.answer_spec_question(question.id, recommended, spec_id=spec.id, advance=True)

    def scroll_spec_detail(
        self, delta: float, *, max_scroll: int | None = None, animated: bool = False
    ) -> int:
        return self.workspace.smooth_scroll_by(
            'spec_detail',
            delta,
            max_scroll=float(max_scroll) if max_scroll is not None else None,
            animated=animated,
        )

    def scroll_spec_detail_to(
        self, offset: float, *, max_scroll: int | None = None, animated: bool = False
    ) -> int:
        return self.workspace.smooth_scroll_to(
            'spec_detail',
            offset,
            max_scroll=float(max_scroll) if max_scroll is not None else None,
            animated=animated,
        )

    def _clamp_scroll(self, current: int, delta: int, max_scroll: int | None) -> int:
        updated = max(0, current + delta)
        if max_scroll is not None:
            updated = min(max(0, max_scroll), updated)
        return updated

    def scroll_spec_list(
        self, delta: float, *, max_scroll: int | None = None, animated: bool = False
    ) -> int:
        return self.workspace.smooth_scroll_by(
            'spec_list',
            delta,
            max_scroll=float(max_scroll) if max_scroll is not None else None,
            animated=animated,
        )

    def scroll_spec_list_to(
        self, offset: float, *, max_scroll: int | None = None, animated: bool = False
    ) -> int:
        return self.workspace.smooth_scroll_to(
            'spec_list',
            offset,
            max_scroll=float(max_scroll) if max_scroll is not None else None,
            animated=animated,
        )

    def set_spec_focus_area(self, area: str) -> None:
        self.workspace.spec_focus_area = 'detail' if area == 'detail' else 'list'

    def toggle_spec_focus_area(self) -> str:
        next_area = 'detail' if self.workspace.spec_focus_area == 'list' else 'list'
        self.workspace.spec_focus_area = next_area
        self.emit(FeedbackEvent.NAVIGATE)
        return next_area

    def steer_plan(self, note: str, plan_id: str | None = None) -> str:
        cleaned = self.planning.steer_plan(note, plan_id=plan_id)
        if cleaned:
            self._save_state()
            self.emit(FeedbackEvent.CREATE)
            self.show_notice(f'Guidance sent: {cleaned[:54]}')
        return cleaned

    def create_discover_chat(self, title: str = 'New Chat') -> DiscoverChat:
        chat = self.discover.create_chat(title=title)
        self._save_state()
        self.emit(FeedbackEvent.CREATE)
        return chat

    def select_discover_chat(self, chat_id: str) -> DiscoverChat:
        with self.navigation_transaction():
            chat = self.discover.select_chat(chat_id)
            self._save_state()
            self.emit(FeedbackEvent.NAVIGATE)
            return chat

    def step_discover_chat(self, delta: int) -> DiscoverChat | None:
        chats = self.discover.library.visible_chats(
            include_archived=self.workspace.show_archived_chats
        )
        if not chats:
            return None
        current = self.discover.library.selected_chat
        index = next((i for i, item in enumerate(chats) if current and item.id == current.id), 0)
        next_index = (index + delta) % len(chats)
        return self.select_discover_chat(chats[next_index].id)

    def send_discover_message(
        self,
        text: str,
        *,
        chat_id: str | None = None,
        image_paths: tuple[str, ...] = (),
        file_paths: tuple[str, ...] = (),
        include_pending_attachments: bool = True,
    ) -> DiscoverChat | None:
        staged_images = (
            self.discover.library.clear_pending_images() if include_pending_attachments else ()
        )
        staged_files = (
            self.discover.library.clear_pending_files() if include_pending_attachments else ()
        )
        merged_images = tuple(dict.fromkeys((*staged_images, *image_paths)))
        merged_files = tuple(dict.fromkeys((*staged_files, *file_paths)))
        context, ide_snapshot = build_discover_ide_snapshot(self)
        sent = self.discover.send_message(
            text,
            context,
            self.project.root,
            chat_id=chat_id,
            ide_snapshot=ide_snapshot,
            image_paths=merged_images,
            file_paths=merged_files,
            challenge_level=self.settings.challenge_level,
        )
        if sent is None:
            for path in staged_images:
                self.discover.library.add_pending_image(path)
            for path in staged_files:
                self.discover.library.add_pending_file(path)
            return None
        self._save_state()
        self.emit(FeedbackEvent.CREATE)
        return self.discover.library.selected_chat

    def create_spec_from_discover(self, chat_id: str | None = None) -> Specification | None:
        chat = (
            self.discover.library.find_chat(chat_id)
            if chat_id is not None
            else self.discover.library.selected_chat
        )
        if chat is None:
            return None
        summary = chat.messages[-1].content.strip() if chat.messages else chat.title
        end_state = summary[:280].strip() or chat.title
        spec = self.create_spec(end_state)
        self.select_panel('spec')
        return spec

    def create_plan_from_discover(
        self, chat_id: str | None = None, spec_id: str | None = None
    ) -> Plan | None:
        chat = (
            self.discover.library.find_chat(chat_id)
            if chat_id is not None
            else self.discover.library.selected_chat
        )
        spec = (
            self.planning.library.find_spec(spec_id)
            if spec_id is not None
            else self.planning.library.selected_spec
        )
        if chat is None or spec is None:
            self.show_notice('Select a Spec first to create a Plan from Discover')
            return None
        planned_state = (
            chat.messages[-1].content.strip()[:280]
            if chat.messages
            else f'Implement outcomes discussed in {chat.title}'
        )
        plan = self.create_plan(chat.title[:60], planned_state, spec_id=spec.id)
        self.workspace.spec_plans_expanded = True
        self.select_panel('spec')
        self.set_spec_focus_area('detail')
        return plan

    def _resolve_project_file_path(self, raw_target: str) -> Path | None:
        raw = unquote(raw_target).strip().replace('\\', '/')
        if not raw:
            return None
        project_root = Path(self.project.root).resolve()
        candidate = Path(raw)
        if not candidate.is_absolute():
            active_file = self.explorer.explorer.selected_file
            if active_file:
                rel_to_file = (Path(active_file).parent / candidate).resolve()
                if rel_to_file.is_relative_to(project_root) and self.explorer.has_readable_path(
                    str(rel_to_file)
                ):
                    return rel_to_file
        direct = (candidate if candidate.is_absolute() else project_root / candidate).resolve()
        if not direct.is_relative_to(project_root):
            return None
        if self.explorer.has_readable_path(str(direct)):
            return direct
        cleaned = raw.removeprefix('./')
        project_prefix = f'{project_root.name}/'
        if cleaned.startswith(project_prefix):
            trimmed = (project_root / cleaned[len(project_prefix) :]).resolve()
            if trimmed.is_relative_to(project_root) and self.explorer.has_readable_path(
                str(trimmed)
            ):
                return trimmed
        normalized_suffix = cleaned.lstrip('/').rstrip('/')
        if not normalized_suffix:
            return None
        suffix_with_sep = f'/{normalized_suffix}'
        matches: list[Path] = []
        for node in self.explorer.explorer.searchable_files():
            node_posix = node.path.replace('\\', '/')
            if (
                node_posix == str(direct).replace('\\', '/')
                or node.name == normalized_suffix
                or node_posix.endswith(suffix_with_sep)
            ):
                resolved = Path(node.path).resolve()
                if resolved.is_relative_to(project_root):
                    matches.append(resolved)
        if matches:
            matches.sort(key=lambda item: (len(item.parts), str(item)))
            return matches[0]
        return None

    def _resolve_chat_reference(self, raw_ref: str) -> DiscoverChat | None:
        cleaned = unquote(raw_ref).strip()
        if not cleaned:
            return None
        for chat in self.discover.library.chats:
            if chat.id == cleaned:
                return chat
        lowered = cleaned.casefold()
        for chat in self.discover.library.chats:
            if chat.title.casefold() == lowered:
                return chat
        for chat in self.discover.library.chats:
            if lowered in chat.title.casefold():
                return chat
        return None

    def _resolve_task_reference(self, raw_ref: str) -> tuple[Specification, Plan, Task] | None:
        cleaned = unquote(raw_ref).strip()
        if not cleaned:
            return None
        with suppress(DandyUsageError):
            return self.planning.library.locate_task(cleaned)
        lowered = cleaned.casefold()
        for spec in self.planning.library.specifications:
            for plan in spec.plans:
                for task in plan.tasks:
                    if lowered in task.instructions.casefold():
                        return spec, plan, task
        return None

    def _resolve_deviation_reference(
        self, raw_ref: str
    ) -> tuple[Specification, Plan, Task, str] | None:
        cleaned = unquote(raw_ref).strip()
        if not cleaned:
            return None
        with suppress(DandyUsageError):
            return self.planning.library.locate_deviation(cleaned)
        return None

    def _resolve_setting_reference(self, raw_ref: str) -> str | None:
        cleaned = unquote(raw_ref).strip()
        if not cleaned:
            return ''
        normalized = cleaned.replace('/', '.')
        return self.settings.holds(normalized)

    def _canonicalize_ide_link(self, link: IdeLink) -> IdeLink | None:
        if link.kind == 'file':
            resolved_path = self._resolve_project_file_path(link.target)
            if resolved_path is None:
                return None
            project_root = Path(self.project.root).resolve()
            try:
                relative_target = resolved_path.relative_to(project_root).as_posix()
            except ValueError:
                relative_target = link.target
            return IdeLink(
                label=link.label,
                kind='file',
                target=relative_target,
                line=link.line,
                end_line=link.end_line,
            )
        if link.kind == 'changes':
            return IdeLink(label=link.label or 'Changes', kind='changes', target='')
        if link.kind == 'chat':
            chat = self._resolve_chat_reference(link.target)
            if chat is None:
                return None
            return IdeLink(label=link.label or chat.title, kind='chat', target=chat.id)
        if link.kind == 'spec':
            if not link.target.strip():
                return None
            spec = resolve_spec_reference(self, link.target)
            if spec is None:
                return None
            return IdeLink(label=link.label or spec.title, kind='spec', target=spec.id)
        if link.kind == 'plan':
            if not link.target.strip():
                return None
            located_plan = resolve_plan_reference(self, link.target)
            if located_plan is None:
                return None
            _spec, plan = located_plan
            return IdeLink(label=link.label or plan.name, kind='plan', target=plan.id)
        if link.kind == 'task':
            located_task = self._resolve_task_reference(link.target)
            if located_task is None:
                return None
            _spec, _plan, task = located_task
            return IdeLink(label=link.label or 'Task', kind='task', target=task.id)
        if link.kind == 'deviation':
            located_dev = self._resolve_deviation_reference(link.target)
            if located_dev is None:
                return None
            _spec, _plan, _task, deviation_id = located_dev
            return IdeLink(label=link.label or 'Deviation', kind='deviation', target=deviation_id)
        if link.kind == 'setting':
            resolved_setting = self._resolve_setting_reference(link.target)
            if resolved_setting is None:
                return None
            return IdeLink(
                label=link.label or (resolved_setting or 'Settings'),
                kind='setting',
                target=resolved_setting,
            )
        return None

    def _sanitize_discover_links(self, raw_links: Sequence[IdeLink]) -> tuple[IdeLink, ...]:
        valid_links: list[IdeLink] = []
        for link in raw_links:
            canonical = self._canonicalize_ide_link(link)
            if canonical is not None:
                valid_links.append(canonical)
        return deduplicate_ide_links(valid_links)

    def open_ide_link(self, link: IdeLink) -> bool:
        with self.navigation_transaction():
            return self._open_ide_link_body(link)

    def _open_ide_link_body(self, link: IdeLink) -> bool:
        try:
            if link.kind == 'file':
                full_path = self._resolve_project_file_path(link.target)
                if full_path is None:
                    self.show_notice(f'File not found: {link.target}')
                    self.emit(FeedbackEvent.ERROR)
                    return False
                self.select_panel('explore')
                self.explorer.set_mode(EXPLORE_MODE_FILES)
                if full_path.is_dir():
                    revealed = self.explorer.reveal_directory(str(full_path))
                    if revealed:
                        self.show_notice(f'Opened folder {full_path.name}/')
                        self._save_state()
                    return revealed
                opened = self.explorer.open_file(str(full_path))
                if opened:
                    self.explorer.explorer.select_path(str(full_path))
                    if link.line is not None and link.line > 0:
                        target_index = max(0, link.line - 1)
                        if self.explorer.explorer.is_reading_markdown:
                            self.explorer.jump_markdown_line(target_index)
                        else:
                            self.explorer.jump_to(target_index, animated=self.settings.animations)
                            self.explorer.explorer.select_viewer_line(target_index, extend=False)
                            if link.end_line is not None and link.end_line > link.line:
                                self.explorer.explorer.select_viewer_line(
                                    max(target_index, link.end_line - 1), extend=True
                                )
                        self.explorer.explorer.focus_area = 'viewer'
                        line_desc = (
                            f'{link.line}-{link.end_line}'
                            if link.end_line is not None and link.end_line > link.line
                            else str(link.line)
                        )
                        self.show_notice(f'Opened {full_path.name}:{line_desc}')
                    self._save_state()
                else:
                    self.show_notice(f'Could not open file: {link.target}')
                    self.emit(FeedbackEvent.ERROR)
                return opened
            if link.kind == 'changes':
                self.select_panel('explore')
                self.explorer_set_mode(EXPLORE_MODE_CHANGES)
                return True
            if link.kind == 'chat':
                chat = self._resolve_chat_reference(link.target)
                if chat is None:
                    self.show_notice(f'Chat not found: {link.target}')
                    self.emit(FeedbackEvent.ERROR)
                    return False
                self.select_discover_chat(chat.id)
                if chat.archived:
                    self.workspace.show_archived_chats = True
                self.select_panel('discover')
                return True
            if link.kind == 'spec':
                spec = resolve_spec_reference(self, link.target) if link.target.strip() else None
                if spec is None:
                    self.show_notice(f'Spec not found: {link.target}')
                    self.emit(FeedbackEvent.ERROR)
                    return False
                self.planning.select_spec(spec.id)
                self._reveal_archived_ancestors(spec=spec)
                self.select_panel('spec')
                return True
            if link.kind == 'plan':
                located_plan = (
                    resolve_plan_reference(self, link.target) if link.target.strip() else None
                )
                if located_plan is None:
                    self.show_notice(f'Plan not found: {link.target}')
                    self.emit(FeedbackEvent.ERROR)
                    return False
                spec, plan = located_plan
                self._reveal_archived_ancestors(spec=spec, plan=plan)
                self.planning.select_plan(plan.id)
                self.workspace.spec_plans_expanded = True
                self.select_panel('spec')
                self.set_spec_focus_area('detail')
                return True
            if link.kind == 'task':
                located_task = self._resolve_task_reference(link.target)
                if located_task is None:
                    self.show_notice(f'Task not found: {link.target}')
                    self.emit(FeedbackEvent.ERROR)
                    return False
                spec, plan, task = located_task
                self._reveal_archived_ancestors(spec=spec, plan=plan, task=task)
                self.planning.select_task(task.id)
                self.workspace.spec_plans_expanded = True
                self.select_panel('spec')
                self.set_spec_focus_area('detail')
                return True
            if link.kind == 'deviation':
                located_dev = self._resolve_deviation_reference(link.target)
                if located_dev is None:
                    self.show_notice(f'Deviation not found: {link.target}')
                    self.emit(FeedbackEvent.ERROR)
                    return False
                spec, _plan, _task, deviation_id = located_dev
                self._reveal_archived_ancestors(spec=spec)
                self.select_panel('spec')
                return self.inspect_deviation(deviation_id) is not None
            if link.kind == 'setting':
                resolved = self._resolve_setting_reference(link.target)
                if resolved is None:
                    self.show_notice(f'Setting not found: {link.target}')
                    self.emit(FeedbackEvent.ERROR)
                    return False
                if not self.settings.open:
                    self.toggle_settings()
                if resolved:
                    if self.settings.is_group(resolved):
                        self.settings.open_group(resolved)
                    elif '.' in resolved:
                        self.settings.open_group(resolved.rsplit('.', 1)[0])
                        self.settings.focus_rows(resolved)
                return True
        except (DandyUsageError, DandyExternalError):
            self.emit(FeedbackEvent.ERROR)
            return False
        return False

    def has_active_motion(self) -> bool:
        if (
            self.workspace.is_animating
            or self.workspace_service.is_stats_animating
            or self.settings.is_animating
            or self.discover.library.is_animating
        ):
            return True
        if self.workspace.system_dropdown_open and self.workspace.agent_metrics.is_animating:
            return True
        if self.explorer.explorer.is_animating:
            return True
        if self.palette.palette.is_animating:
            return True
        if self.console.console.is_animating or self.terminal.drawer.is_animating:
            return True
        active_terminal_tab = self.terminal.active_tab
        if active_terminal_tab is not None and any(
            pane.bell_pulse.active for pane in active_terminal_tab.panes
        ):
            return True
        if (
            self.planning.active_worker_count > 0
            or self.planning.has_pending_approval_countdown
            or self.git.is_busy
        ):
            return True
        if self.notice and 0.0 < self._notice_remaining <= NOTICE_FADE_SECONDS:
            return True
        selected_spec = self.planning.library.selected_spec
        if selected_spec is not None and (
            selected_spec.classifying
            or selected_spec.zero_state_working
            or selected_spec.asking_questions
            or selected_spec.checking_tensions
            or selected_spec.suggesting_criteria
            or selected_spec.validating_criteria
            or selected_spec.generating_plans
            or selected_spec.is_executing
            or selected_spec.has_approval_countdown
        ):
            return True
        selected_chat = self.discover.library.selected_chat
        return bool(
            self.workspace.active_panel == 'discover'
            and selected_chat is not None
            and selected_chat.running
        )

    def next_idle_wake_seconds(self) -> float:
        candidates = [
            self.workspace_service.seconds_until_next_stats(),
            max(0.0, CONNECTION_REFRESH_SECONDS - self._connection_elapsed),
        ]
        git_refresh_interval = self._git_refresh_interval()
        if git_refresh_interval is not None:
            candidates.append(max(0.0, git_refresh_interval - self._git_changes_elapsed))
        if self._status_worker is not None and self._status_worker.pending:
            candidates.append(GIT_STATUS_POLL_WAKE_SECONDS)
        if self._read_worker is not None and self._read_worker.pending:
            candidates.append(GIT_STATUS_POLL_WAKE_SECONDS)
        if self.discover.is_running or self.discover.library.running_chat_count > 0:
            candidates.append(0.25)
        if self._state_dirty:
            candidates.append(max(0.0, self._save_debounce_remaining))
        if self.notice and self._notice_remaining > NOTICE_FADE_SECONDS:
            candidates.append(self._notice_remaining - NOTICE_FADE_SECONDS)
        elif self.notice and self._notice_remaining > 0.0:
            candidates.append(self._notice_remaining)
        if self.terminal.is_focused and self.settings.terminal_cursor_blink:
            candidates.append(0.18)
        if self.terminal.has_live_processes:
            candidates.append(0.10)
        if self.workspace.pending_deviation_advance is not None:
            candidates.append(max(0.0, self.workspace.pending_deviation_advance.remaining))
        if self.workspace.pending_question_advance is not None:
            candidates.append(max(0.0, self.workspace.pending_question_advance.remaining))
        if self.workspace.pending_tension_advance is not None:
            candidates.append(max(0.0, self.workspace.pending_tension_advance.remaining))
        return max(0.0, min(candidates))

    def _tick_pending_inspector_advances(self, dt: float) -> None:
        pending_dev = self.workspace.pending_deviation_advance
        if pending_dev is not None:
            if self.workspace.inspected_deviation_id != pending_dev.source_id:
                self.workspace.pending_deviation_advance = None
            else:
                pending_dev.remaining -= dt
                if pending_dev.remaining <= 0.0:
                    self.workspace.pending_deviation_advance = None
                    context = self.deviation_context_for(pending_dev.source_id)
                    if context is not None:
                        _spec, plan, task, source_dev, position, _total = context
                        all_pairs = (
                            [(task, dev) for dev in task.deviations]
                            if task.archived
                            else plan.all_deviations
                        )
                        target_pair: tuple[Task, Deviation] | None = None
                        if pending_dev.target_id is not None:
                            target_pair = next(
                                (
                                    (pair_task, pair_dev)
                                    for pair_task, pair_dev in all_pairs
                                    if pair_dev.id == pending_dev.target_id
                                    and not pair_dev.acknowledged
                                ),
                                None,
                            )
                        if target_pair is None and all_pairs:
                            total = len(all_pairs)
                            for offset in range(1, total + 1):
                                cand_task, cand_dev = all_pairs[(position + offset) % total]
                                if not cand_dev.acknowledged:
                                    target_pair = (cand_task, cand_dev)
                                    break
                        if target_pair is not None:
                            next_task, next_dev = target_pair
                            if next_dev.id != source_dev.id:
                                self.workspace.deviation_slide.start(
                                    outgoing_id=source_dev.id,
                                    direction=1,
                                    outgoing_scroll=self.workspace.deviation_inspector_scroll,
                                    outgoing_acknowledged=source_dev.acknowledged,
                                    animate=self.settings.animations,
                                )
                            self.planning.select_task(next_task.id)
                            self.workspace.inspected_deviation_id = next_dev.id
                            self.workspace.deviation_inspector_scroll = 0

        pending_q = self.workspace.pending_question_advance
        if pending_q is not None:
            if self.workspace.inspected_question_id != pending_q.source_id:
                self.workspace.pending_question_advance = None
            else:
                pending_q.remaining -= dt
                if pending_q.remaining <= 0.0:
                    self.workspace.pending_question_advance = None
                    context = self.question_context_for(pending_q.source_id)
                    if context is None:
                        self.close_question_inspector()
                        return
                    spec, source_q, position, total = context
                    next_question: SpecQuestion | None = None
                    if pending_q.target_id is not None:
                        next_question = next(
                            (
                                q
                                for q in spec.questions
                                if q.id == pending_q.target_id and not q.answered
                            ),
                            None,
                        )
                    if next_question is None and total > 0:
                        for offset in range(1, total + 1):
                            candidate = spec.questions[(position + offset) % total]
                            if not candidate.answered:
                                next_question = candidate
                                break
                    if next_question is not None:
                        if next_question.id != source_q.id:
                            self.workspace.question_slide.start(
                                outgoing_id=source_q.id,
                                direction=1,
                                outgoing_scroll=self.workspace.question_inspector_scroll,
                                outgoing_acknowledged=source_q.answered,
                                animate=self.settings.animations,
                            )
                        self.workspace.inspected_question_id = next_question.id
                        self.workspace.question_inspector_scroll = 0
                    else:
                        self.close_question_inspector()

        pending_tension = self.workspace.pending_tension_advance
        if pending_tension is not None:
            if self.workspace.inspected_tension_id != pending_tension.source_id:
                self.workspace.pending_tension_advance = None
            else:
                pending_tension.remaining -= dt
                if pending_tension.remaining <= 0.0:
                    self.workspace.pending_tension_advance = None
                    context = self.tension_context_for(pending_tension.source_id)
                    if context is None:
                        self.close_tension_inspector()
                        return
                    spec, source_tension, position, total = context
                    next_tension: SpecTension | None = None
                    if pending_tension.target_id is not None:
                        next_tension = next(
                            (
                                tension
                                for tension in spec.tensions
                                if tension.id == pending_tension.target_id and tension.is_open
                            ),
                            None,
                        )
                    if next_tension is None and total > 0:
                        for offset in range(1, total + 1):
                            candidate = spec.tensions[(position + offset) % total]
                            if candidate.is_open:
                                next_tension = candidate
                                break
                    if next_tension is not None:
                        if next_tension.id != source_tension.id:
                            self.workspace.tension_slide.start(
                                outgoing_id=source_tension.id,
                                direction=1,
                                outgoing_scroll=self.workspace.tension_inspector_scroll,
                                outgoing_acknowledged=not source_tension.is_open,
                                animate=self.settings.animations,
                            )
                        self.workspace.inspected_tension_id = next_tension.id
                        self.workspace.tension_counter_draft = ''
                        self.workspace.tension_inspector_scroll = 0
                    else:
                        self.close_tension_inspector()

    def tick(self, dt: float) -> None:
        dt = max(dt, 0.0)
        if self.workspace.debug_inspector is not None:
            self.diagnostics.tick(dt)
        if self._notice_remaining > 0.0:
            self._notice_remaining = max(0.0, self._notice_remaining - dt)
            if self._notice_remaining == 0.0:
                self.notice = ''

        if self._read_worker is not None:
            for read_result in self._read_worker.collect():
                self._apply_read_result(read_result)
        for git_fb in self.git.poll_actions():
            self._apply_git_feedback(git_fb)
            if not git_fb.ok and git_fb.notice:
                self.notify(
                    Notification(
                        kind=NotificationKind.ERROR,
                        title='Git Action Failed',
                        body=git_fb.notice,
                        urgency=NotificationUrgency.CRITICAL,
                    )
                )

        approval_poll = self.planning.tick_approvals(dt, self.project.root)
        for event in approval_poll.events:
            self.emit(event)
        if approval_poll.notice:
            self.show_notice(approval_poll.notice)
        if approval_poll.changed:
            self._save_state()

        state_saved = False
        poll = self.planning.poll(self.project.root)
        if self._usage_monitor is None:
            if poll.turns_recorded > 0:
                self.workspace_service.record_agent_usage(turns=poll.turns_recorded)
        else:
            for _ in range(poll.turns_recorded):
                self.workspace_service.record_agent_turn()
        for event in poll.events:
            self.emit(event)
        for notification in poll.notifications:
            self.notify(notification)
        if poll.notice:
            self.show_notice(poll.notice)
        if poll.changed:
            self._save_state()
            state_saved = True
            self.explorer.refresh_tree()
            self.explorer_refresh_git_changes()

        discover_completed = self.discover.poll(active_panel=self.workspace.active_panel)
        if discover_completed:
            created_specs = 0
            created_plans = 0
            applied_actions = 0
            for outcome in discover_completed:
                if self._usage_monitor is None:
                    self.workspace_service.record_agent_usage(turns=1)
                else:
                    self.workspace_service.record_agent_turn()
                extra_links: list[IdeLink] = []
                target_spec = self.planning.library.selected_spec
                for spec_draft in outcome.specs:
                    seeded_brief = self.planning.build_seeded_task_brief(
                        self.project.root,
                        files=spec_draft.files,
                        suggested_tests=spec_draft.suggested_tests,
                    )
                    draft_mode = (
                        'full' if outcome.plans and spec_draft.mode == 'auto' else spec_draft.mode
                    )
                    new_spec = self.planning.create_spec(
                        spec_draft.end_state,
                        self.project.root,
                        name=spec_draft.name,
                        mode=draft_mode,
                        context=spec_draft.context,
                        source_chat_id=outcome.chat_id,
                        initial_zero_state=spec_draft.zero_state,
                        initial_brief=seeded_brief,
                    )
                    for criterion in spec_draft.criteria:
                        if criterion.strip():
                            self.planning.add_criterion(criterion, new_spec.id)
                    if outcome.plans and not new_spec.is_quick:
                        if not new_spec.criteria:
                            self.planning.add_criterion(f'Achieve: {new_spec.title}', new_spec.id)
                        if not new_spec.zero_state_ready:
                            new_spec.complete_zero_state(['Scoped from Discover conversation'])
                    target_spec = new_spec
                    self.workspace.spec_list_scroll = 0
                    created_specs += 1
                    extra_links.append(
                        IdeLink(label=new_spec.title, kind='spec', target=new_spec.id)
                    )
                if outcome.plans:
                    for plan_draft in outcome.plans:
                        plan_spec = (
                            resolve_spec_reference(self, plan_draft.spec_id)
                            if plan_draft.spec_id.strip()
                            else target_spec
                        )
                        if plan_spec is None or not plan_spec.is_valid:
                            continue
                        pending_brief = self.planning.consume_pending_spec_brief(plan_spec.id)
                        new_plan = self.planning.create_plan(
                            plan_draft.name, plan_draft.planned_state, spec_id=plan_spec.id
                        )
                        for instructions in plan_draft.tasks:
                            if instructions.strip():
                                created_task = self.planning.create_task(instructions, new_plan.id)
                                if pending_brief is not None:
                                    created_task.brief = pending_brief
                                    pending_brief = None
                        created_plans += 1
                        extra_links.append(
                            IdeLink(label=new_plan.name, kind='plan', target=new_plan.id)
                        )
                if outcome.actions:
                    action_count, action_links = apply_discover_workspace_actions(
                        self, outcome.actions
                    )
                    applied_actions += action_count
                    extra_links.extend(action_links)
                with suppress(DandyUsageError):
                    replied_chat = self.discover.library.find_chat(outcome.chat_id)
                    existing_links = (
                        replied_chat.messages[-1].links
                        if replied_chat.messages and replied_chat.messages[-1].role == 'assistant'
                        else ()
                    )
                    sanitized_links = self._sanitize_discover_links((*existing_links, *extra_links))
                    self.discover.set_last_assistant_links(outcome.chat_id, sanitized_links)
            if created_specs or created_plans or applied_actions:
                parts: list[str] = []
                if created_specs:
                    parts.append(f'{created_specs} spec(s)')
                if created_plans:
                    parts.append(f'{created_plans} plan(s)')
                if applied_actions:
                    parts.append(f'{applied_actions} IDE action(s)')
                self.show_notice(f'Discover applied {", ".join(parts)}')
            self._save_state()
            state_saved = True
            self.emit(FeedbackEvent.COMPLETE)
            for outcome in discover_completed:
                if outcome.success:
                    chat_label = outcome.chat_title or 'Discover'
                    self.notify(
                        Notification(
                            kind=NotificationKind.DISCOVER_REPLY,
                            title=f'Discover Reply · {chat_label}',
                            body=outcome.reply_preview or 'Assistant finished replying',
                        )
                    )
                else:
                    self.notify(
                        Notification(
                            kind=NotificationKind.ERROR,
                            title='Discover Error',
                            body=outcome.reply_preview or 'Discover request failed',
                            urgency=NotificationUrgency.CRITICAL,
                        )
                    )

        if self.discover.poll_titles():
            self._save_state()
            state_saved = True

        if self._usage_monitor is not None:
            usage_delta = self._usage_monitor.drain()
            if usage_delta.has_usage and (
                self.workspace_service.record_agent_usage(
                    turns=usage_delta.turns,
                    input_tokens=usage_delta.input_tokens,
                    output_tokens=usage_delta.output_tokens,
                )
                and not state_saved
            ):
                self._save_state(immediate=False)

        if self._state_dirty:
            self._save_debounce_remaining = max(0.0, self._save_debounce_remaining - dt)
            if self._save_debounce_remaining <= 0.0:
                self._flush_state()

        active_workers = self.planning.active_worker_count + self.discover.active_worker_count
        self.workspace_service.tick(dt, active_workers=active_workers)
        self._tick_pending_inspector_advances(dt)
        self.discover.tick(dt, animated=self.settings.animations)
        self.explorer.tick(dt, animated=self.settings.animations)
        self.palette.tick(dt, animated=self.settings.animations)
        self.console.tick(dt, animated=self.settings.animations)
        self._sync_terminal_settings()
        self.terminal.tick(dt, animated=self.settings.animations)

        self._connection_elapsed += dt
        if self._connection_elapsed >= CONNECTION_REFRESH_SECONDS:
            self._connection_elapsed = 0.0
            self.refresh_connection()

        git_refresh_interval = self._git_refresh_interval()
        if git_refresh_interval is not None:
            self._git_changes_elapsed += dt
            if self._git_changes_elapsed >= git_refresh_interval:
                self._git_changes_elapsed = 0.0
                self.explorer_refresh_git_changes()
        else:
            self._git_changes_elapsed = 0.0

        self._file_reload_elapsed += dt
        if self._file_reload_elapsed >= 0.75:
            self._file_reload_elapsed = 0.0
            self.explorer.poll_active_file_reload()

    # Dynamic seam: JSON-serializable workspace state snapshot persisted to storage.
    def snapshot(self) -> dict[str, Any]:
        spec = self.planning.library.selected_spec
        plan = self.planning.library.selected_plan
        task = self.planning.library.selected_task
        selected_change = self.explorer.explorer.git_changes.selected_item()
        return {
            'project': {
                'root': self.project.root,
                'name': self.project.name,
                'git_branch': self.project.git_branch,
            },
            'workspace': {
                'active_panel': self.workspace.active_panel,
                'view_states': {p: self.workspace.view_state(p).value for p in PANEL_IDS},
                'pressure': round(self.stats.pressure, 3),
                'network_down_kbps': round(self.stats.network_down, 1),
                'network_up_kbps': round(self.stats.network_up, 1),
                'turns_per_second': round(self.workspace.spinner.current_tps, 2),
                'agent_metrics': {
                    'total_turns': self.workspace.agent_metrics.total_turns,
                    'total_input_tokens': self.workspace.agent_metrics.total_input_tokens,
                    'total_output_tokens': self.workspace.agent_metrics.total_output_tokens,
                    'total_tokens': self.workspace.agent_metrics.total_tokens,
                    'turns_per_second': round(self.workspace.agent_metrics.turns_per_second, 2),
                    'input_tokens_per_second': round(
                        self.workspace.agent_metrics.input_tokens_per_second, 1
                    ),
                    'output_tokens_per_second': round(
                        self.workspace.agent_metrics.output_tokens_per_second, 1
                    ),
                    'tokens_per_second': round(self.workspace.agent_metrics.tokens_per_second, 1),
                },
                'inspected_deviation_id': self.workspace.inspected_deviation_id,
                'inspected_question_id': self.workspace.inspected_question_id,
                'connection': {
                    'status': self.connection.status.value,
                    'label': self.connection.label,
                    'provider': self.connection.provider,
                    'models': dict(self.connection.models),
                    'skills': list(self.connection.skills),
                    'mcp_servers': list(self.connection.mcp_servers),
                },
            },
            'explorer': {
                'mode': self.explorer.explorer.mode,
                'selected_file': self.explorer.explorer.selected_file,
                'search_query': self.explorer.explorer.active_search_query,
                'tree_width': self.explorer.explorer.tree_width,
                'scroll': round(self.explorer.explorer.active_scroll_offset, 2),
                'git_repo': self.explorer.explorer.git_changes.is_git_repo,
                'change_count': len(self.explorer.explorer.git_changes.items),
                'selected_change': (selected_change.key if selected_change is not None else None),
                'show_diff': self.explorer.explorer.git_changes.show_diff,
                'is_image': self.explorer.explorer.image_preview is not None,
                'image_preview': (
                    self.explorer.explorer.image_preview.to_dict()
                    if self.explorer.explorer.image_preview is not None
                    else None
                ),
            },
            'discover': {
                'chat_count': len(self.discover.library.chats),
                'active_chat_count': len(self.discover.library.active_chats),
                'archived_chat_count': self.discover.library.archived_chat_count,
                'selected_chat_id': self.discover.library.selected_chat_id,
                'running_chat_count': self.discover.library.running_chat_count,
                'unread_chat_count': self.discover.library.unread_chat_count,
            },
            'planning': {
                'spec_count': len(self.planning.library.specifications),
                'active_spec_count': len(self.planning.library.active_specs),
                'archived_spec_count': self.planning.library.archived_spec_count,
                'show_archived_specs': self.workspace.show_archived_specs,
                'selected_spec_id': spec.id if spec else None,
                'unanswered_question_count': (spec.unanswered_question_count if spec else 0),
                'selected_plan_id': plan.id if plan else None,
                'selected_task_id': task.id if task else None,
                'agent_running': self.planning.is_agent_running,
                'active_workers': self.planning.active_worker_count,
            },
            'terminal': self.terminal.snapshot_for_agent(max_lines=40),
            'agent_console': {
                'open': self.console.console.open,
                'height': self.console.console.expanded_height,
                'filter': self.console.console.active_filter,
                'follow_tail': self.console.console.follow_tail,
                'entry_count': len(self.console.console.entries),
                'unread_count': self.console.console.unread_count,
                'unread_errors': self.console.console.unread_errors,
            },
            'overlays': {
                'palette_open': self.palette.palette.open,
                'settings_open': self.settings.open,
                'keymap_open': self.keymap_open,
                'connection_open': self.workspace.connection_dropdown_open,
                'system_open': self.workspace.system_dropdown_open,
                'project_open': self.workspace.project_dropdown_open,
                'branch_open': self.workspace.branch_dropdown_open,
            },
            'notice': self.notice,
        }

    def _load_settings(
        self,
        detected_scale_factor: float,
        detected_theme_mode: str,
        detected_refresh_rate: int = DEFAULT_REFRESH_RATE,
    ) -> WorkspaceSettings:
        if self._settings_repository is None:
            return WorkspaceSettings(
                detected_scale_factor=detected_scale_factor,
                detected_theme_mode=detected_theme_mode,
                detected_refresh_rate=detected_refresh_rate,
            )
        loaded_values = self._settings_repository.load_values()
        effects_values = loaded_values.get('effects')
        if (
            isinstance(effects_values, dict)
            and 'agent_climate' in effects_values
            and 'terminal_climate' not in effects_values
        ):
            effects_values = dict(effects_values)
            effects_values['terminal_climate'] = effects_values.pop('agent_climate')
            loaded_values = dict(loaded_values)
            loaded_values['effects'] = effects_values
        return WorkspaceSettings(
            schema=self._settings_repository.load_schema(),
            values=loaded_values,
            detected_scale_factor=detected_scale_factor,
            detected_theme_mode=detected_theme_mode,
            detected_refresh_rate=detected_refresh_rate,
        )

    # Dynamic seam: hand-edited theme.json payload.
    def _seed_theme_choice(self, settings: WorkspaceSettings, theme_state: dict[str, Any]) -> None:
        legacy_mode = theme_state.get('mode')
        if legacy_mode is None or settings.has_value('theme'):
            return
        settings.set('theme', normalize_mode(legacy_mode))

    def _save_settings(self) -> None:
        if self._settings_repository is not None:
            self._settings_repository.save_values(self.settings.values())

    def _surface_startup_notices(self) -> None:
        for repo in (self._state_repository, self._settings_repository):
            if repo is None:
                continue
            notice = repo.consume_recovery_notice()
            if isinstance(notice, str) and notice.strip():
                self.show_notice(notice)
                return
        resumable_id = self.planning.resumable_plan_id
        if resumable_id is not None:
            with suppress(DandyUsageError):
                _spec, plan = self.planning.library.locate_plan(resumable_id)
                self.show_notice(f"Halted plan '{plan.name}' ready to resume")

    def _load_state(self) -> None:
        if self._state_repository is None:
            return
        load_project = getattr(self._state_repository, 'load_project', None)
        project_data: JsonObject = {}
        if callable(load_project):
            loaded_entry = load_project(self.project.root)
            if isinstance(loaded_entry, dict):
                project_data = loaded_entry
        else:
            data = self._state_repository.load()
            projects = data.get('projects')
            if isinstance(projects, dict):
                raw = projects.get(self.project.root)
                if isinstance(raw, dict):
                    project_data = raw
            elif 'specifications' in data:
                project_data = data
        if project_data:
            self.planning.library = SpecificationLibrary.from_dict(project_data)
            self._reconcile_archive_selection('spec')
            raw_discover = project_data.get('discover')
            if isinstance(raw_discover, dict):
                self.discover.library = DiscoverLibrary.from_dict(raw_discover)
                self.discover.library.reconcile_selection(
                    include_archived=self.workspace.show_archived_chats
                )
            tree_width = project_data.get('tree_width')
            if isinstance(tree_width, int):
                self.explorer.set_tree_width(tree_width)
            console_height = project_data.get('console_height')
            if isinstance(console_height, int):
                self.console.set_height(console_height)
            terminal_height = project_data.get('terminal_height')
            if isinstance(terminal_height, int):
                self.terminal.set_height(terminal_height)
            recent_files = project_data.get('recent_files')
            if isinstance(recent_files, list):
                self.explorer.explorer.set_recent_files(
                    [entry for entry in recent_files if isinstance(entry, str)]
                )
            self.palette.load_history(project_data.get('palette_history'))
            raw_agent_metrics = project_data.get('agent_metrics')
            if isinstance(raw_agent_metrics, dict):
                self.workspace.agent_metrics = AgentMetrics.from_dict(raw_agent_metrics)
            saved_panel = project_data.get('active_panel')
            if saved_panel == 'plan':
                saved_panel = 'spec'
            if isinstance(saved_panel, str) and saved_panel in PANEL_IDS:
                self.workspace_service.select_panel(saved_panel)
            saved_diff_split = project_data.get('diff_side_by_side')
            if isinstance(saved_diff_split, bool):
                self.explorer.explorer.git_changes.diff_side_by_side = saved_diff_split
            saved_mode = project_data.get('explore_mode')
            if isinstance(saved_mode, str) and saved_mode in (
                EXPLORE_MODE_FILES,
                EXPLORE_MODE_CHANGES,
                EXPLORE_MODE_HISTORY,
            ):
                self.explorer.set_mode(saved_mode)
            saved_console_open = project_data.get('console_open')
            if isinstance(saved_console_open, bool):
                if saved_console_open:
                    self.console.expand(animated=False)
                else:
                    self.console.collapse(animated=False)
            saved_md_outline = project_data.get('markdown_outline_open')
            if isinstance(saved_md_outline, bool):
                self.explorer.explorer.markdown_reader.outline_open = saved_md_outline
            saved_md_view_mode = project_data.get('markdown_view_mode')
            if isinstance(saved_md_view_mode, str):
                self.explorer.explorer.markdown_reader.set_view_mode(saved_md_view_mode)
            self.workspace.agent_config_overrides = sanitize_agent_config_overrides(
                project_data.get('agent_config_overrides')
            )

    def flush_state(self) -> bool:
        if not self._state_dirty:
            return False
        self._flush_state()
        return True

    def _save_state(self, *, immediate: bool = True) -> None:
        if self._state_repository is None:
            return
        if immediate or self._save_debounce_seconds <= 0.0:
            self._flush_state()
            return
        self._state_dirty = True
        if self._save_debounce_remaining <= 0.0:
            self._save_debounce_remaining = self._save_debounce_seconds

    def _flush_state(self) -> None:
        self._state_dirty = False
        self._save_debounce_remaining = 0.0
        if self._state_repository is None:
            return
        entry = self.planning.library.to_dict()
        entry['discover'] = self.discover.library.to_dict()
        entry['tree_width'] = self.explorer.explorer.tree_width
        entry['console_height'] = self.console.console.expanded_height
        entry['terminal_height'] = self.terminal.drawer.expanded_height
        entry['recent_files'] = list(self.explorer.explorer.recent_files)
        entry['palette_history'] = self.palette.export_history()
        entry['agent_metrics'] = self.workspace.agent_metrics.to_dict()
        entry['active_panel'] = self.workspace.active_panel
        entry['explore_mode'] = self.explorer.explorer.mode
        entry['diff_side_by_side'] = self.explorer.explorer.git_changes.diff_side_by_side
        entry['console_open'] = self.console.console.open
        entry['markdown_outline_open'] = self.explorer.explorer.markdown_reader.outline_open
        entry['markdown_view_mode'] = self.explorer.explorer.markdown_reader.view_mode
        if self.workspace.agent_config_overrides:
            entry['agent_config_overrides'] = sanitize_agent_config_overrides(
                self.workspace.agent_config_overrides
            )
        save_project = getattr(self._state_repository, 'save_project', None)
        if callable(save_project):
            # measured: single-project incremental save avoids reloading the entire SQLite DB
            # (~25-70ms) before every state flush on large workspaces.
            save_project(self.project.root, entry, last_project=self.project.root)
            return
        existing = self._state_repository.load()
        projects = existing.get('projects')
        if not isinstance(projects, dict):
            projects = {}
        projects[self.project.root] = entry
        self._state_repository.save({'last_project': self.project.root, 'projects': projects})
