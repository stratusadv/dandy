from dataclasses import dataclass, field

from dandy_ide.domain.diagnostics.models import (
    DEBUG_TAB_CONSOLE,
    DEBUG_TAB_FLIGHT,
    DEBUG_TAB_IDS,
    DEBUG_TAB_LOGS,
    DEBUG_TAB_OVERVIEW,
    DEBUG_TAB_PROCESSES,
    DEBUG_TAB_STATE,
    DEBUG_TAB_WORKSPACE,
    SUB_FILTERS_BY_TAB,
    ConsoleDebugItem,
    DebugRowView,
    DebugSnapshot,
    FlightEventItem,
)

_CONSOLE_KINDS_BY_FILTER: dict[str, frozenset[str]] = {
    'tools': frozenset({'tool', 'write', 'shell'}),
    'narration': frozenset({'narration', 'bot'}),
    'deviations': frozenset({'deviation', 'error'}),
    'system': frozenset({'task', 'system', 'bot', 'error'}),
}


def _console_item_matches_filter(item: ConsoleDebugItem, active_filter: str) -> bool:
    if active_filter == 'all':
        return True
    allowed = _CONSOLE_KINDS_BY_FILTER.get(active_filter)
    return True if allowed is None else item.kind in allowed


def _severity_for_console(item: ConsoleDebugItem) -> str:
    if item.kind == 'error':
        return 'error'
    if item.kind == 'deviation' or (item.kind == 'shell' and item.is_dangerous):
        return 'warn'
    return 'normal'


DEFAULT_REFRESH_INTERVAL_SECONDS = 1.0


def _matches_query(row: DebugRowView, lowered_query: str) -> bool:
    if not lowered_query:
        return True
    return (
        lowered_query in row.title.lower()
        or lowered_query in row.subtitle.lower()
        or lowered_query in row.badge.lower()
        or lowered_query in row.detail.lower()
    )


def _flight_matches_filter(item: FlightEventItem, active_filter: str) -> bool:
    if active_filter == 'all':
        return True
    if active_filter == 'failures':
        return item.is_error or item.event_type in {'failure', 'retry', 'warning'}
    if active_filter == 'requests':
        return item.event_type in {'request', 'response', 'result', 'run'} and not item.is_dump
    if active_filter == 'tools':
        lowered = f'{item.object_name} {item.callable_name}'.lower()
        return 'tool' in lowered and not item.is_dump
    if active_filter == 'dumps':
        return item.is_dump
    return True


def _badge_for_log_level(level: str) -> str:
    upper = level.upper()
    if upper == 'WARNING':
        return 'WARN'
    if upper == 'CRITICAL':
        return 'CRIT'
    if upper == 'EXCEPTION':
        return 'EXC'
    return upper[:6]


def _severity_for_log_level(level: str) -> str:
    upper = level.upper()
    if upper in {'ERROR', 'CRITICAL', 'EXCEPTION', 'FAIL'}:
        return 'error'
    if upper in {'WARNING', 'WARN', 'DEV'}:
        return 'warn'
    return 'normal'


def _severity_for_flight(item: FlightEventItem) -> str:
    if item.is_error or item.event_type == 'failure':
        return 'error'
    if item.event_type in {'retry', 'warning'}:
        return 'warn'
    if item.event_type == 'success':
        return 'ok'
    return 'normal'


def _assign_stable_keys(rows: list[DebugRowView], *, newest_first: bool) -> list[DebugRowView]:
    if not rows:
        return rows
    counts: dict[str, int] = {}
    ordered_indices = range(len(rows) - 1, -1, -1) if newest_first else range(len(rows))
    keyed: list[DebugRowView | None] = [None] * len(rows)
    for index in ordered_indices:
        row = rows[index]
        occurrence = counts.get(row.key, 0)
        counts[row.key] = occurrence + 1
        keyed[index] = DebugRowView(
            badge=row.badge,
            title=row.title,
            subtitle=row.subtitle,
            detail=row.detail,
            severity=row.severity,
            key=f'{row.key}#{occurrence}',
        )
    return [row for row in keyed if row is not None]


@dataclass
class DebugInspectorState:
    active_tab: str = DEBUG_TAB_OVERVIEW
    sub_filters: dict[str, str] = field(
        default_factory=lambda: {
            DEBUG_TAB_LOGS: 'all',
            DEBUG_TAB_CONSOLE: 'all',
            DEBUG_TAB_PROCESSES: 'all',
            DEBUG_TAB_FLIGHT: 'all',
            DEBUG_TAB_WORKSPACE: 'all',
        }
    )
    search_query: str = ''
    selected_index: int = 0
    selected_row_key: str | None = None
    list_scroll: float = 0.0
    detail_scroll: float = 0.0
    max_list_scroll: float = 0.0
    max_detail_scroll: float = 0.0
    _list_row_step: float = 0.0
    paused: bool = False
    live_debug_logging: bool = False
    include_thread_stacks: bool = False
    refresh_interval_seconds: float = DEFAULT_REFRESH_INTERVAL_SECONDS
    refresh_elapsed: float = 0.0
    status_notice: str = ''
    status_notice_ttl: float = 0.0
    snapshot: DebugSnapshot | None = None
    version: int = 0

    def active_filter(self) -> str:
        return self.sub_filters.get(self.active_tab, 'all')

    def filter_choices(self) -> tuple[tuple[str, str], ...]:
        return SUB_FILTERS_BY_TAB.get(self.active_tab, ())

    def select_tab(self, tab_id: str) -> bool:
        if tab_id not in DEBUG_TAB_IDS or tab_id == self.active_tab:
            return False
        self.active_tab = tab_id
        self.selected_index = 0
        self.selected_row_key = None
        self.list_scroll = 0.0
        self.detail_scroll = 0.0
        rows = self.filtered_rows()
        if rows:
            self.selected_row_key = rows[0].key
        self.version += 1
        return True

    def step_tab(self, delta: int) -> bool:
        index = DEBUG_TAB_IDS.index(self.active_tab)
        next_tab = DEBUG_TAB_IDS[(index + delta) % len(DEBUG_TAB_IDS)]
        return self.select_tab(next_tab)

    def set_filter(self, filter_key: str) -> bool:
        choices = {key for key, _label in self.filter_choices()}
        if not choices or filter_key not in choices:
            return False
        if self.sub_filters.get(self.active_tab) == filter_key:
            return False
        self.sub_filters[self.active_tab] = filter_key
        self.selected_index = 0
        self.selected_row_key = None
        self.list_scroll = 0.0
        self.detail_scroll = 0.0
        rows = self.filtered_rows()
        if rows:
            self.selected_row_key = rows[0].key
        self.version += 1
        return True

    def set_search_query(self, query: str) -> None:
        if query == self.search_query:
            return
        self.search_query = query
        self.selected_index = 0
        self.selected_row_key = None
        self.list_scroll = 0.0
        self.detail_scroll = 0.0
        rows = self.filtered_rows()
        if rows:
            self.selected_row_key = rows[0].key
        self.version += 1

    def set_snapshot(self, snapshot: DebugSnapshot) -> None:
        previous_index = self.selected_index
        if self.selected_row_key is None and self.snapshot is not None:
            previous_rows = self.filtered_rows()
            if previous_rows:
                clamped_prev = max(0, min(previous_index, len(previous_rows) - 1))
                self.selected_row_key = previous_rows[clamped_prev].key

        self.snapshot = snapshot
        self.refresh_elapsed = 0.0
        rows = self.filtered_rows()
        if not rows:
            self.selected_index = 0
            self.selected_row_key = None
            self.detail_scroll = 0.0
        elif self.selected_row_key is not None:
            match_index = next(
                (idx for idx, row in enumerate(rows) if row.key == self.selected_row_key), None
            )
            if match_index is not None:
                index_delta = match_index - previous_index
                self.selected_index = match_index
                if index_delta != 0 and self._list_row_step > 0.0:
                    self.list_scroll = max(
                        0.0, self.list_scroll + index_delta * self._list_row_step
                    )
            else:
                self.selected_index = max(0, min(self.selected_index, len(rows) - 1))
                self.selected_row_key = rows[self.selected_index].key
                self.detail_scroll = 0.0
        else:
            self.selected_index = 0
            self.selected_row_key = rows[0].key
        self.version += 1

    def set_notice(self, message: str, *, ttl: float = 4.0) -> None:
        self.status_notice = message
        self.status_notice_ttl = max(0.0, ttl)
        self.version += 1

    def toggle_paused(self) -> bool:
        self.paused = not self.paused
        self.refresh_elapsed = 0.0
        self.version += 1
        return self.paused

    def select_row(self, index: int) -> None:
        rows = self.filtered_rows()
        if not rows:
            self.selected_index = 0
            self.selected_row_key = None
            return
        clamped = max(0, min(index, len(rows) - 1))
        new_key = rows[clamped].key
        changed = clamped != self.selected_index or new_key != self.selected_row_key
        self.selected_index = clamped
        self.selected_row_key = new_key
        if changed:
            self.detail_scroll = 0.0
            self.version += 1

    def step_selection(self, delta: int) -> None:
        self.select_row(self.selected_index + delta)

    def scroll_list(self, delta: float) -> None:
        updated = max(0.0, min(self.max_list_scroll, self.list_scroll + delta))
        if updated != self.list_scroll:
            self.list_scroll = updated
            self.version += 1

    def scroll_detail(self, delta: float) -> None:
        updated = max(0.0, min(self.max_detail_scroll, self.detail_scroll + delta))
        if updated != self.detail_scroll:
            self.detail_scroll = updated
            self.version += 1

    def clamp_scrolls(
        self, max_list_scroll: float, max_detail_scroll: float, *, row_step: float = 0.0
    ) -> None:
        self.max_list_scroll = max(0.0, max_list_scroll)
        self.max_detail_scroll = max(0.0, max_detail_scroll)
        if row_step > 0.0:
            self._list_row_step = row_step
        self.list_scroll = max(0.0, min(self.max_list_scroll, self.list_scroll))
        self.detail_scroll = max(0.0, min(self.max_detail_scroll, self.detail_scroll))

    def tick(self, dt: float) -> bool:
        dt = max(0.0, dt)
        if self.status_notice_ttl > 0.0:
            self.status_notice_ttl = max(0.0, self.status_notice_ttl - dt)
            if self.status_notice_ttl == 0.0 and self.status_notice:
                self.status_notice = ''
                self.version += 1
        if self.paused:
            return False
        self.refresh_elapsed += dt
        if self.refresh_elapsed >= self.refresh_interval_seconds:
            self.refresh_elapsed = 0.0
            return True
        return False

    def filtered_rows(self) -> list[DebugRowView]:
        snap = self.snapshot
        if snap is None:
            return []
        active_filter = self.active_filter()
        rows: list[DebugRowView] = []

        newest_first = False
        if self.active_tab == DEBUG_TAB_OVERVIEW:
            rows = [
                DebugRowView(
                    badge=row.section.upper(),
                    title=row.label,
                    subtitle=row.value,
                    detail=row.detail or f'{row.section} · {row.label}\n{row.value}',
                    severity=row.severity,
                    key=f'overview:{row.section}:{row.label}',
                )
                for row in snap.overview_rows
            ]
        elif self.active_tab == DEBUG_TAB_LOGS:
            newest_first = True
            for record in snap.log_records:
                if active_filter not in ('all', record.category):
                    continue
                detail_body = record.detail.strip()
                header = f'[{record.timestamp}] [{record.level}] {record.source}\n{record.message}'
                full_detail = f'{header}\n\n{detail_body}' if detail_body else header
                rows.append(
                    DebugRowView(
                        badge=_badge_for_log_level(record.level),
                        title=f'{record.timestamp}  {record.source}',
                        subtitle=record.message,
                        detail=full_detail,
                        severity=_severity_for_log_level(record.level),
                        key=(
                            f'log:{record.category}:{record.timestamp}:{record.level}:'
                            f'{record.source}:{record.message}'
                        ),
                    )
                )
        elif self.active_tab == DEBUG_TAB_CONSOLE:
            newest_first = True
            for item in snap.console_items:
                if not _console_item_matches_filter(item, active_filter):
                    continue
                detail_body = item.detail.strip()
                header = f'[{item.timestamp}] [{item.badge}] {item.source}\n{item.message}'
                full_detail = detail_body or header
                rows.append(
                    DebugRowView(
                        badge=item.badge[:8],
                        title=f'{item.timestamp}  {item.source}',
                        subtitle=item.message,
                        detail=full_detail,
                        severity=_severity_for_console(item),
                        key=(
                            f'console:{item.timestamp}:{item.kind}:{item.source}:'
                            f'{item.message}:{item.task_id or ""}'
                        ),
                    )
                )
        elif self.active_tab == DEBUG_TAB_PROCESSES:
            for entry in snap.process_entries:
                if active_filter not in ('all', entry.category):
                    continue
                severity = (
                    'ok'
                    if entry.active
                    else ('warn' if 'stuck' in entry.status.lower() else 'normal')
                )
                rows.append(
                    DebugRowView(
                        badge=entry.status.upper()[:8],
                        title=entry.name,
                        subtitle=entry.summary,
                        detail=entry.detail or f'{entry.name} ({entry.status})\n{entry.summary}',
                        severity=severity,
                        key=f'process:{entry.category}:{entry.name}',
                    )
                )
        elif self.active_tab == DEBUG_TAB_FLIGHT:
            newest_first = True
            for item in snap.flight_items:
                if not _flight_matches_filter(item, active_filter):
                    continue
                timing = f'{item.run_time_seconds:.2f}s' if item.run_time_seconds > 0 else '0.00s'
                tokens = f' · {item.token_usage} tok' if item.token_usage > 0 else ''
                rows.append(
                    DebugRowView(
                        badge=item.event_type.upper()[:8],
                        title=f'{item.object_name}.{item.callable_name}'.strip('.'),
                        subtitle=f'{timing}{tokens} · {item.summary}',
                        detail=item.detail or item.summary,
                        severity=_severity_for_flight(item),
                        key=f'flight:{item.event_id}:{item.event_type}:{int(item.is_dump)}',
                    )
                )
        elif self.active_tab == DEBUG_TAB_STATE:
            rows = [
                DebugRowView(
                    badge=row.section.upper(),
                    title=row.label,
                    subtitle=row.value,
                    detail=row.detail or f'{row.section} · {row.label}\n{row.value}',
                    severity=row.severity,
                    key=f'state:{row.section}:{row.label}',
                )
                for row in snap.state_rows
            ]
        elif self.active_tab == DEBUG_TAB_WORKSPACE:
            for ws_item in snap.workspace_items:
                if active_filter not in ('all', ws_item.category):
                    continue
                rows.append(
                    DebugRowView(
                        badge=ws_item.badge.upper()[:8],
                        title=ws_item.title,
                        subtitle=ws_item.summary,
                        detail=ws_item.detail or f'{ws_item.title}\n{ws_item.summary}',
                        severity='normal',
                        key=f'workspace:{ws_item.category}:{ws_item.badge}:{ws_item.title}',
                    )
                )

        rows = _assign_stable_keys(rows, newest_first=newest_first)
        lowered_query = self.search_query.strip().lower()
        if lowered_query:
            rows = [row for row in rows if _matches_query(row, lowered_query)]
        return rows

    def selected_row(self) -> DebugRowView | None:
        rows = self.filtered_rows()
        if not rows:
            return None
        index = max(0, min(self.selected_index, len(rows) - 1))
        return rows[index]
