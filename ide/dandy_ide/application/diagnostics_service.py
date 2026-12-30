from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from dandy_ide.domain.diagnostics.models import DEBUG_TAB_PROCESSES
from dandy_ide.domain.diagnostics.report import format_debug_report_markdown
from dandy_ide.domain.diagnostics.state import DebugInspectorState
from dandy_ide.domain.events import FeedbackEvent

if TYPE_CHECKING:
    from dandy_ide.application.ide_service import IdeService
    from dandy_ide.domain.repositories import DiagnosticsPort


class DiagnosticsService:
    """Lazy-created application controller for the Debug Inspector modal."""

    def __init__(self, ide: IdeService, port: DiagnosticsPort | None) -> None:
        self._ide = ide
        self._port = port

    def _state(self) -> DebugInspectorState | None:
        return self._ide.workspace.debug_inspector

    def open(self) -> DebugInspectorState:
        state = self._state()
        if state is None:
            state = DebugInspectorState()
            self._ide.workspace.debug_inspector = state
            self._ide.emit(FeedbackEvent.OPEN_OVERLAY)
        self.refresh()
        return state

    def close(self) -> None:
        state = self._state()
        if state is None:
            return
        if state.live_debug_logging and self._port is not None:
            self._port.set_live_debug_logging(False)
        self._ide.workspace.debug_inspector = None
        self._ide.emit(FeedbackEvent.CLOSE_OVERLAY)

    def toggle(self) -> bool:
        if self._state() is not None:
            self.close()
            return False
        self.open()
        return True

    def refresh(self) -> None:
        state = self._state()
        if state is None or self._port is None:
            return
        snapshot = self._port.collect(
            self._ide,
            include_thread_stacks=state.include_thread_stacks,
            live_debug_logging=state.live_debug_logging,
        )
        state.set_snapshot(snapshot)

    def tick(self, dt: float) -> None:
        state = self._state()
        if state is None:
            return
        if state.tick(dt):
            self.refresh()

    def select_tab(self, tab_id: str) -> None:
        state = self._state()
        if state is not None and state.select_tab(tab_id):
            self._ide.emit(FeedbackEvent.NAVIGATE)

    def step_tab(self, delta: int) -> None:
        state = self._state()
        if state is not None and state.step_tab(delta):
            self._ide.emit(FeedbackEvent.NAVIGATE)

    def set_filter(self, filter_key: str) -> None:
        state = self._state()
        if state is not None and state.set_filter(filter_key):
            self._ide.emit(FeedbackEvent.SELECT)

    def set_search_query(self, query: str) -> None:
        state = self._state()
        if state is not None:
            state.set_search_query(query)

    def select_row(self, index: int) -> None:
        state = self._state()
        if state is not None:
            state.select_row(index)

    def step_selection(self, delta: int) -> None:
        state = self._state()
        if state is not None:
            state.step_selection(delta)

    def scroll_list(self, delta: float) -> None:
        state = self._state()
        if state is not None:
            state.scroll_list(delta)

    def scroll_detail(self, delta: float) -> None:
        state = self._state()
        if state is not None:
            state.scroll_detail(delta)

    def toggle_paused(self) -> None:
        state = self._state()
        if state is None:
            return
        paused = state.toggle_paused()
        state.set_notice('Auto-refresh paused' if paused else 'Auto-refresh resumed')
        self._ide.emit(FeedbackEvent.SELECT)

    def toggle_live_debug_logging(self) -> None:
        state = self._state()
        if state is None or self._port is None:
            return
        state.live_debug_logging = not state.live_debug_logging
        self._port.set_live_debug_logging(state.live_debug_logging)
        state.set_notice(
            'Live Python DEBUG logging enabled (reverts on close)'
            if state.live_debug_logging
            else 'Python logging restored to WARNING'
        )
        self.refresh()
        self._ide.emit(FeedbackEvent.SELECT)

    def capture_thread_stacks(self) -> None:
        state = self._state()
        if state is None:
            return
        state.include_thread_stacks = True
        state.select_tab(DEBUG_TAB_PROCESSES)
        state.set_filter('stack')
        self.refresh()
        state.set_notice('Captured live thread stack traces')
        self._ide.emit(FeedbackEvent.SELECT)

    def clear_recorded_errors(self) -> None:
        state = self._state()
        if state is None or self._port is None:
            return
        self._port.clear_recorded_errors()
        self.refresh()
        state.set_notice('Cleared in-memory diagnostic logs & errors')
        self._ide.emit(FeedbackEvent.SELECT)

    def save_flight_now(self) -> Path | None:
        state = self._state()
        if state is None or self._port is None:
            return None
        project_root = Path(self._ide.project.root).resolve()
        saved = self._port.save_flight_now(project_root)
        if saved is not None:
            state.set_notice(f'Saved flight log: {saved.name}')
            self.refresh()
            self._ide.emit(FeedbackEvent.COMPLETE)
        else:
            state.set_notice('No flight events in buffer to save')
            self._ide.emit(FeedbackEvent.ERROR)
        return saved

    def export_bundle(self) -> Path | None:
        state = self._state()
        if state is None or self._port is None:
            return None
        self.refresh()
        if state.snapshot is None:
            return None
        project_root = Path(self._ide.project.root).resolve()
        target = self._port.export_bundle(project_root, state.snapshot)
        state.set_notice(f'Exported redacted bundle: {target}')
        self._ide.emit(FeedbackEvent.COMPLETE)
        return target

    def report_markdown(self) -> str:
        state = self._state()
        if state is None or state.snapshot is None:
            return ''
        return format_debug_report_markdown(state.snapshot)

    def selected_detail_text(self) -> str:
        state = self._state()
        if state is None:
            return ''
        selected = state.selected_row()
        return selected.detail if selected is not None else ''
