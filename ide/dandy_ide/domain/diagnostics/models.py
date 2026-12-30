from dataclasses import dataclass

DEBUG_TAB_OVERVIEW = 'overview'
DEBUG_TAB_LOGS = 'logs'
DEBUG_TAB_CONSOLE = 'console'
DEBUG_TAB_PROCESSES = 'processes'
DEBUG_TAB_FLIGHT = 'flight'
DEBUG_TAB_STATE = 'state'
DEBUG_TAB_WORKSPACE = 'workspace'

DEBUG_TABS: tuple[tuple[str, str], ...] = (
    (DEBUG_TAB_OVERVIEW, 'Overview'),
    (DEBUG_TAB_LOGS, 'Logs & Failures'),
    (DEBUG_TAB_CONSOLE, 'Agent Console'),
    (DEBUG_TAB_PROCESSES, 'Processes'),
    (DEBUG_TAB_FLIGHT, 'LLM Flight'),
    (DEBUG_TAB_STATE, 'State & Perf'),
    (DEBUG_TAB_WORKSPACE, 'Workspace'),
)

DEBUG_TAB_IDS: tuple[str, ...] = tuple(tab_id for tab_id, _label in DEBUG_TABS)

CONSOLE_TAB_FILTERS: tuple[tuple[str, str], ...] = (
    ('all', 'All'),
    ('tools', 'Tools'),
    ('narration', 'Narration'),
    ('deviations', 'Deviations'),
    ('system', 'System'),
)

LOGS_FILTERS: tuple[tuple[str, str], ...] = (
    ('all', 'All'),
    ('error', 'Errors'),
    ('pylog', 'Py Logs'),
    ('applog', 'App Log'),
    ('console', 'Console'),
)

PROCESS_FILTERS: tuple[tuple[str, str], ...] = (
    ('all', 'All'),
    ('worker', 'Workers'),
    ('thread', 'Threads'),
    ('subprocess', 'Subprocesses'),
    ('stack', 'Stacks'),
)

FLIGHT_FILTERS: tuple[tuple[str, str], ...] = (
    ('all', 'All'),
    ('failures', 'Failures'),
    ('requests', 'LLM'),
    ('tools', 'Tools'),
    ('dumps', 'Saved Dumps'),
)

WORKSPACE_FILTERS: tuple[tuple[str, str], ...] = (
    ('all', 'All'),
    ('summary', 'Summary'),
    ('specs', 'Specs & Plans'),
    ('chats', 'Discover'),
    ('sqlite', 'SQLite'),
    ('json', 'Raw JSON'),
)

SUB_FILTERS_BY_TAB: dict[str, tuple[tuple[str, str], ...]] = {
    DEBUG_TAB_LOGS: LOGS_FILTERS,
    DEBUG_TAB_CONSOLE: CONSOLE_TAB_FILTERS,
    DEBUG_TAB_PROCESSES: PROCESS_FILTERS,
    DEBUG_TAB_FLIGHT: FLIGHT_FILTERS,
    DEBUG_TAB_WORKSPACE: WORKSPACE_FILTERS,
}


@dataclass(frozen=True)
class ConsoleDebugItem:
    timestamp: str
    kind: str
    badge: str
    source: str
    message: str
    detail: str = ''
    plan_id: str | None = None
    task_id: str | None = None
    session_key: str | None = None
    is_dangerous: bool = False


@dataclass(frozen=True)
class DiagnosticRecord:
    timestamp: str
    level: str
    source: str
    message: str
    detail: str = ''
    category: str = 'pylog'


@dataclass(frozen=True)
class ProcessEntry:
    category: str
    name: str
    status: str
    summary: str
    detail: str = ''
    active: bool = False


@dataclass(frozen=True)
class FlightEventItem:
    event_id: str
    event_type: str
    object_name: str
    callable_name: str
    run_time_seconds: float
    token_usage: int
    summary: str
    detail: str = ''
    is_error: bool = False
    is_dump: bool = False


@dataclass(frozen=True)
class FramePerfSnapshot:
    sample_count: int = 0
    avg_frame_ms: float = 0.0
    p95_frame_ms: float = 0.0
    max_frame_ms: float = 0.0
    avg_draw_ms: float = 0.0
    draw_ratio: float = 0.0
    glyph_cache_size: int = 0
    wrap_cache_size: int = 0
    block_cache_size: int = 0
    presenter_backend: str = 'unknown'
    gpu_accelerated: bool = False
    window_size: tuple[int, int] = (0, 0)
    active_effects: tuple[str, ...] = ()


@dataclass(frozen=True)
class KeyValueRow:
    section: str
    label: str
    value: str
    detail: str = ''
    severity: str = 'normal'


@dataclass(frozen=True)
class WorkspaceInspectItem:
    category: str
    title: str
    badge: str
    summary: str
    detail: str = ''


@dataclass(frozen=True)
class DebugRowView:
    badge: str
    title: str
    subtitle: str
    detail: str
    severity: str = 'normal'


@dataclass(frozen=True)
class DebugSnapshot:
    captured_at: str
    ide_version: str
    python_version: str
    platform_label: str
    project_root: str
    error_count: int
    active_worker_count: int
    flight_event_count: int
    flight_error_count: int
    thread_count: int
    overview_rows: tuple[KeyValueRow, ...]
    log_records: tuple[DiagnosticRecord, ...]
    process_entries: tuple[ProcessEntry, ...]
    flight_items: tuple[FlightEventItem, ...]
    state_rows: tuple[KeyValueRow, ...]
    workspace_items: tuple[WorkspaceInspectItem, ...]
    frame_perf: FramePerfSnapshot
    console_items: tuple[ConsoleDebugItem, ...] = ()
    thread_stacks_captured: bool = False
    live_debug_logging: bool = False
