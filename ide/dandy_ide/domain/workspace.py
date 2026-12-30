from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from dandy_ide.domain.agent import AgentMetrics
from dandy_ide.domain.animation import (
    PulseState,
    SlideTransition,
    SmoothScroll,
    SpinnerState,
    clamp,
    ease_out_cubic,
    smooth_damp,
)
from dandy_ide.domain.exceptions import UnknownPanelUsageError

if TYPE_CHECKING:
    from dandy_ide.domain.diagnostics.state import DebugInspectorState

PANEL_IDS: tuple[str, ...] = ('explore', 'discover', 'spec', 'plan')

INSPECTOR_ADVANCE_DELAY_SECONDS: float = 0.5


@dataclass
class PendingInspectorAdvance:
    """Delayed auto-advance (or close) after answering a question or acknowledging a deviation."""

    source_id: str
    target_id: str | None
    target_task_id: str | None = None
    remaining: float = INSPECTOR_ADVANCE_DELAY_SECONDS


class PanelViewState(StrEnum):
    COMPACT = 'compact'
    INFO = 'info'
    FULL = 'full'


PANEL_RULES: dict[str, dict[str, PanelViewState]] = {
    'explore': {
        'explore': PanelViewState.FULL,
        'discover': PanelViewState.COMPACT,
        'spec': PanelViewState.COMPACT,
        'plan': PanelViewState.COMPACT,
    },
    'discover': {
        'explore': PanelViewState.COMPACT,
        'discover': PanelViewState.FULL,
        'spec': PanelViewState.INFO,
        'plan': PanelViewState.COMPACT,
    },
    'spec': {
        'explore': PanelViewState.COMPACT,
        'discover': PanelViewState.COMPACT,
        'spec': PanelViewState.FULL,
        'plan': PanelViewState.INFO,
    },
    'plan': {
        'explore': PanelViewState.COMPACT,
        'discover': PanelViewState.COMPACT,
        'spec': PanelViewState.INFO,
        'plan': PanelViewState.FULL,
    },
}

COMPACT_RATIO = 0.10
INFO_RATIO = 0.18
TRANSITION_SECONDS = 0.24
STATS_WINDOW_SECONDS = 8.0
STATS_SMOOTH_TIME = 0.65
PRESSURE_CPU_WEIGHT = 0.80
PRESSURE_MEMORY_WEIGHT = 0.20


@dataclass(frozen=True)
class SystemStats:
    memory: float = 0.0
    processor_percent: float = 0.0
    network: float = 0.0
    network_down: float = 0.0
    network_up: float = 0.0
    memory_used_gb: float = 0.0
    memory_total_gb: float = 0.0
    load_average: float = 0.0

    @property
    def pressure(self) -> float:
        mem_ratio = self.memory / 100.0 if self.memory > 1.0 else self.memory
        cpu_ratio = self.processor_percent / 100.0
        return clamp(
            round(cpu_ratio * PRESSURE_CPU_WEIGHT + mem_ratio * PRESSURE_MEMORY_WEIGHT, 6), 0.0, 1.0
        )

    @property
    def pressure_label(self) -> str:
        level = self.pressure
        if level <= 0.40:
            return 'Nominal'
        if level <= 0.60:
            return 'Moderate'
        if level <= 0.75:
            return 'Elevated'
        return 'High'


@dataclass
class _StatsVelocities:
    memory: float = 0.0
    processor_percent: float = 0.0
    network: float = 0.0
    network_down: float = 0.0
    network_up: float = 0.0
    memory_used_gb: float = 0.0
    load_average: float = 0.0

    @property
    def is_moving(self) -> bool:
        return (
            self.memory != 0.0
            or self.processor_percent != 0.0
            or self.network != 0.0
            or self.network_down != 0.0
            or self.network_up != 0.0
            or self.memory_used_gb != 0.0
            or self.load_average != 0.0
        )


class SystemStatsTracker:
    def __init__(
        self,
        initial: SystemStats | None = None,
        window_seconds: float = STATS_WINDOW_SECONDS,
        smooth_time: float = STATS_SMOOTH_TIME,
    ) -> None:
        self.window_seconds = max(0.0, window_seconds)
        self.smooth_time = max(1e-4, smooth_time)
        self._clock = 0.0
        seed = initial if initial is not None else SystemStats()
        self._samples: list[tuple[float, SystemStats]] = [(0.0, seed)]
        self.target: SystemStats = seed
        self.displayed: SystemStats = seed
        self._velocities = _StatsVelocities()

    @property
    def is_animating(self) -> bool:
        return self.displayed != self.target or self._velocities.is_moving

    def reset(self, stats: SystemStats) -> None:
        self._samples = [(self._clock, stats)]
        self.target = stats
        self.displayed = stats
        self._velocities = _StatsVelocities()

    def record(self, sample: SystemStats, *, snap: bool = False) -> SystemStats:
        self._samples.append((self._clock, sample))
        cutoff = self._clock - self.window_seconds
        retained = [
            (timestamp, reading) for timestamp, reading in self._samples if timestamp > cutoff
        ]
        self._samples = retained or [(self._clock, sample)]
        self.target = self._average_samples()
        if snap:
            self.displayed = self.target
            self._velocities = _StatsVelocities()
        return self.displayed

    def tick(self, dt: float, *, animated: bool = True) -> SystemStats:
        dt = max(dt, 0.0)
        self._clock += dt
        if not animated:
            self.displayed = self.target
            self._velocities = _StatsVelocities()
            return self.displayed
        if (not self.is_animating) or dt <= 0.0:
            return self.displayed
        v = self._velocities
        memory, v.memory = smooth_damp(
            self.displayed.memory,
            self.target.memory,
            v.memory,
            dt,
            smooth_time=self.smooth_time,
            epsilon=0.05,
            minimum=0.0,
        )
        processor_percent, v.processor_percent = smooth_damp(
            self.displayed.processor_percent,
            self.target.processor_percent,
            v.processor_percent,
            dt,
            smooth_time=self.smooth_time,
            epsilon=0.05,
            minimum=0.0,
        )
        network, v.network = smooth_damp(
            self.displayed.network,
            self.target.network,
            v.network,
            dt,
            smooth_time=self.smooth_time,
            epsilon=0.05,
            minimum=0.0,
        )
        network_down, v.network_down = smooth_damp(
            self.displayed.network_down,
            self.target.network_down,
            v.network_down,
            dt,
            smooth_time=self.smooth_time,
            epsilon=0.05,
            minimum=0.0,
        )
        network_up, v.network_up = smooth_damp(
            self.displayed.network_up,
            self.target.network_up,
            v.network_up,
            dt,
            smooth_time=self.smooth_time,
            epsilon=0.05,
            minimum=0.0,
        )
        memory_used_gb, v.memory_used_gb = smooth_damp(
            self.displayed.memory_used_gb,
            self.target.memory_used_gb,
            v.memory_used_gb,
            dt,
            smooth_time=self.smooth_time,
            epsilon=0.01,
            minimum=0.0,
        )
        load_average, v.load_average = smooth_damp(
            self.displayed.load_average,
            self.target.load_average,
            v.load_average,
            dt,
            smooth_time=self.smooth_time,
            epsilon=0.005,
            minimum=0.0,
        )
        self.displayed = SystemStats(
            memory=memory,
            processor_percent=processor_percent,
            network=network,
            network_down=network_down,
            network_up=network_up,
            memory_used_gb=memory_used_gb,
            memory_total_gb=self.target.memory_total_gb,
            load_average=load_average,
        )
        return self.displayed

    def _average_samples(self) -> SystemStats:
        count = len(self._samples)
        latest = self._samples[-1][1]
        return SystemStats(
            memory=sum(sample.memory for _, sample in self._samples) / count,
            processor_percent=sum(sample.processor_percent for _, sample in self._samples) / count,
            network=sum(sample.network for _, sample in self._samples) / count,
            network_down=sum(sample.network_down for _, sample in self._samples) / count,
            network_up=sum(sample.network_up for _, sample in self._samples) / count,
            memory_used_gb=sum(sample.memory_used_gb for _, sample in self._samples) / count,
            memory_total_gb=latest.memory_total_gb,
            load_average=sum(sample.load_average for _, sample in self._samples) / count,
        )


def target_ratios_for(active_panel: str) -> dict[str, float]:
    rules = PANEL_RULES[active_panel]
    ratios: dict[str, float] = {}
    used = 0.0
    full_panel = active_panel
    for panel_id, state in rules.items():
        if state == PanelViewState.COMPACT:
            ratios[panel_id] = COMPACT_RATIO
            used += COMPACT_RATIO
        elif state == PanelViewState.INFO:
            ratios[panel_id] = INFO_RATIO
            used += INFO_RATIO
        else:
            full_panel = panel_id
    ratios[full_panel] = max(0.0, 1.0 - used)
    return ratios


DIAGRAM_MODAL_MIN_ZOOM = 0.5
DIAGRAM_MODAL_MAX_ZOOM = 2.5
DIAGRAM_MODAL_ZOOM_STEP = 0.25


@dataclass(frozen=True)
class InspectableBlock:
    source: str
    title: str
    language: str = 'plain'
    is_diagram: bool = False


@dataclass
class DiagramModalState:
    source: str
    title: str = 'Diagram'
    language: str = 'plain'
    is_diagram: bool = True
    blocks: tuple[InspectableBlock, ...] = ()
    block_index: int = 0
    scroll_x: float = 0.0
    scroll_y: float = 0.0
    zoom: float = 1.0
    show_source: bool = False
    max_scroll_x: float = 0.0
    max_scroll_y: float = 0.0

    def pan(self, delta_x: float, delta_y: float) -> None:
        self.scroll_x = max(0.0, min(self.max_scroll_x, self.scroll_x + delta_x))
        self.scroll_y = max(0.0, min(self.max_scroll_y, self.scroll_y + delta_y))

    def clamp_scroll(self, max_scroll_x: float, max_scroll_y: float) -> None:
        self.max_scroll_x = max(0.0, max_scroll_x)
        self.max_scroll_y = max(0.0, max_scroll_y)
        self.scroll_x = max(0.0, min(self.max_scroll_x, self.scroll_x))
        self.scroll_y = max(0.0, min(self.max_scroll_y, self.scroll_y))

    def adjust_zoom(self, delta: float) -> float:
        updated = round((self.zoom + delta) / DIAGRAM_MODAL_ZOOM_STEP) * DIAGRAM_MODAL_ZOOM_STEP
        self.zoom = max(DIAGRAM_MODAL_MIN_ZOOM, min(DIAGRAM_MODAL_MAX_ZOOM, updated))
        return self.zoom

    def reset_view(self) -> None:
        self.zoom = 1.0
        self.scroll_x = 0.0
        self.scroll_y = 0.0

    def step_block(self, delta: int) -> bool:
        total = len(self.blocks)
        if total <= 1:
            return False
        next_index = (self.block_index + delta) % total
        chosen = self.blocks[next_index]
        self.block_index = next_index
        self.source = chosen.source
        self.title = chosen.title
        self.language = chosen.language
        self.is_diagram = chosen.is_diagram
        self.show_source = not chosen.is_diagram
        self.zoom = 1.0
        self.scroll_x = 0.0
        self.scroll_y = 0.0
        self.max_scroll_x = 0.0
        self.max_scroll_y = 0.0
        return True


class Workspace:
    def __init__(
        self, active_panel: str = 'explore', transition_seconds: float = TRANSITION_SECONDS
    ) -> None:
        if active_panel not in PANEL_IDS:
            error_message = f'unknown panel: {active_panel}'
            raise UnknownPanelUsageError(error_message)
        self.active_panel = active_panel
        self.transition_seconds = transition_seconds
        self._from_ratios = target_ratios_for(active_panel)
        self._to_ratios = dict(self._from_ratios)
        self._progress = 1.0
        self.spinner = SpinnerState()
        self.agent_metrics = AgentMetrics()
        self.focus_pulse = PulseState(duration=0.34)
        self.project_dropdown_open = False
        self.project_reset_confirming = False
        self.reset_count: int = 0
        self.branch_dropdown_open = False
        self.spec_create_mode: str = 'auto'
        self.pending_spec_images: list[str] = []
        self.pending_spec_files: list[str] = []
        self.connection_dropdown_open = False
        self.connection_editing = False
        self.connection_role_picker: str | None = None
        self.agent_config_overrides: dict[str, str | None] = {}
        self.llm_draft_host: str = ''
        self.llm_draft_api_key: str = ''
        self.llm_draft_default_model: str = ''
        self.llm_draft_thinking_model: str = ''
        self.system_dropdown_open = False
        self.inspected_deviation_id: str | None = None
        self.deviation_slide = SlideTransition()
        self.pending_deviation_advance: PendingInspectorAdvance | None = None
        self.inspected_question_id: str | None = None
        self.question_slide = SlideTransition()
        self.pending_question_advance: PendingInspectorAdvance | None = None
        self.inspected_diagram: DiagramModalState | None = None
        self.debug_inspector: DebugInspectorState | None = None
        self.task_deviations_scroll: int = 0
        self._smooth_scrolls: dict[str, SmoothScroll] = {
            'deviation_inspector': SmoothScroll(),
            'question_inspector': SmoothScroll(),
            'spec_list': SmoothScroll(),
            'spec_detail': SmoothScroll(),
            'plan_list': SmoothScroll(),
            'plan_detail': SmoothScroll(),
        }
        self.spec_focus_area: str = 'list'
        self.plan_focus_area: str = 'plans'
        self.plan_steering_open: bool = False
        self.spec_timing_expanded: bool = False
        self.plan_timing_expanded: bool = False
        self.pending_plan_rollback_id: str | None = None
        self.show_archived_chats: bool = False
        self.show_archived_specs: bool = False
        self.show_archived_plans: bool = False
        self.show_archived_tasks: bool = False
        self.pulse_clock = 0.0

    def add_pending_spec_image(self, image_path: str) -> bool:
        cleaned = image_path.strip()
        if not cleaned or cleaned in self.pending_spec_images:
            return False
        self.pending_spec_images.append(cleaned)
        return True

    def remove_pending_spec_image(self, index: int) -> str | None:
        if 0 <= index < len(self.pending_spec_images):
            return self.pending_spec_images.pop(index)
        return None

    def clear_pending_spec_images(self) -> tuple[str, ...]:
        items = tuple(self.pending_spec_images)
        self.pending_spec_images.clear()
        return items

    def add_pending_spec_file(self, file_path: str) -> bool:
        cleaned = file_path.strip()
        if not cleaned or cleaned in self.pending_spec_files:
            return False
        self.pending_spec_files.append(cleaned)
        return True

    def remove_pending_spec_file(self, index: int) -> str | None:
        if 0 <= index < len(self.pending_spec_files):
            return self.pending_spec_files.pop(index)
        return None

    def clear_pending_spec_files(self) -> tuple[str, ...]:
        items = tuple(self.pending_spec_files)
        self.pending_spec_files.clear()
        return items

    def shows_archived(self, panel_id: str) -> bool:
        if panel_id == 'discover':
            return self.show_archived_chats
        if panel_id == 'spec':
            return self.show_archived_specs
        if panel_id == 'plan':
            return self.show_archived_plans
        if panel_id == 'task':
            return self.show_archived_tasks
        return False

    def set_show_archived(self, panel_id: str, visible: bool) -> bool:
        if panel_id == 'discover':
            self.show_archived_chats = visible
            return self.show_archived_chats
        if panel_id == 'spec':
            self.show_archived_specs = visible
            return self.show_archived_specs
        if panel_id == 'plan':
            self.show_archived_plans = visible
            return self.show_archived_plans
        if panel_id == 'task':
            self.show_archived_tasks = visible
            return self.show_archived_tasks
        error_message = f'panel does not support archives: {panel_id}'
        raise UnknownPanelUsageError(error_message)

    def toggle_show_archived(self, panel_id: str) -> bool:
        return self.set_show_archived(panel_id, not self.shows_archived(panel_id))

    @property
    def deviation_inspector_scroll(self) -> int:
        return self._smooth_scrolls['deviation_inspector'].int_value

    @deviation_inspector_scroll.setter
    def deviation_inspector_scroll(self, value: float) -> None:
        self._smooth_scrolls['deviation_inspector'].snap(value)

    @property
    def question_inspector_scroll(self) -> int:
        return self._smooth_scrolls['question_inspector'].int_value

    @question_inspector_scroll.setter
    def question_inspector_scroll(self, value: float) -> None:
        self._smooth_scrolls['question_inspector'].snap(value)

    @property
    def spec_list_scroll(self) -> int:
        return self._smooth_scrolls['spec_list'].int_value

    @spec_list_scroll.setter
    def spec_list_scroll(self, value: float) -> None:
        self._smooth_scrolls['spec_list'].snap(value)

    @property
    def spec_detail_scroll(self) -> int:
        return self._smooth_scrolls['spec_detail'].int_value

    @spec_detail_scroll.setter
    def spec_detail_scroll(self, value: float) -> None:
        self._smooth_scrolls['spec_detail'].snap(value)

    @property
    def plan_list_scroll(self) -> int:
        return self._smooth_scrolls['plan_list'].int_value

    @plan_list_scroll.setter
    def plan_list_scroll(self, value: float) -> None:
        self._smooth_scrolls['plan_list'].snap(value)

    @property
    def plan_detail_scroll(self) -> int:
        return self._smooth_scrolls['plan_detail'].int_value

    @plan_detail_scroll.setter
    def plan_detail_scroll(self, value: float) -> None:
        self._smooth_scrolls['plan_detail'].snap(value)

    def smooth_scroll_by(
        self, key: str, delta: float, *, max_scroll: float | None = None, animated: bool = False
    ) -> int:
        scroller = self._smooth_scrolls[key]
        scroller.scroll_by(delta, max_scroll=max_scroll, animated=animated)
        return scroller.int_value

    def smooth_scroll_to(
        self, key: str, value: float, *, max_scroll: float | None = None, animated: bool = False
    ) -> int:
        scroller = self._smooth_scrolls[key]
        scroller.scroll_to(value, max_scroll=max_scroll, animated=animated)
        return scroller.int_value

    def smooth_scroll_target(self, key: str) -> float:
        return self._smooth_scrolls[key].target

    @property
    def is_panel_transitioning(self) -> bool:
        return self._progress < 1.0

    @property
    def is_animating(self) -> bool:
        return (
            self._progress < 1.0
            or self.focus_pulse.active
            or self.deviation_slide.active
            or self.question_slide.active
            or self.spinner.is_active
            or any(scroller.is_animating for scroller in self._smooth_scrolls.values())
        )

    def view_state(self, panel: str) -> PanelViewState:
        if panel not in PANEL_IDS:
            error_message = f'unknown panel: {panel}'
            raise UnknownPanelUsageError(error_message)
        return PANEL_RULES[self.active_panel][panel]

    def is_compact(self, panel: str) -> bool:
        return self.view_state(panel) == PanelViewState.COMPACT

    def is_info(self, panel: str) -> bool:
        return self.view_state(panel) == PanelViewState.INFO

    def is_full(self, panel: str) -> bool:
        return self.view_state(panel) == PanelViewState.FULL

    def select(self, panel: str, animate: bool = True) -> bool:
        if panel not in PANEL_IDS:
            error_message = f'unknown panel: {panel}'
            raise UnknownPanelUsageError(error_message)
        if panel == self.active_panel:
            return False
        self._from_ratios = self.ratios()
        self.active_panel = panel
        self._to_ratios = target_ratios_for(panel)
        self._progress = 0.0 if animate and self.transition_seconds > 0 else 1.0
        if animate:
            self.focus_pulse.trigger(panel)
        return True

    def step_panel(self, delta: int, animate: bool = True) -> bool:
        index = PANEL_IDS.index(self.active_panel)
        next_index = max(0, min(len(PANEL_IDS) - 1, index + delta))
        return self.select(PANEL_IDS[next_index], animate=animate)

    def ratios(self) -> dict[str, float]:
        t = ease_out_cubic(self._progress)
        return {
            panel_id: self._from_ratios[panel_id]
            + (self._to_ratios[panel_id] - self._from_ratios[panel_id]) * t
            for panel_id in PANEL_IDS
        }

    def widths(self, total_width: int) -> dict[str, int]:
        current_ratios = self.ratios()
        widths = {panel_id: round(total_width * current_ratios[panel_id]) for panel_id in PANEL_IDS}
        remainder = total_width - sum(widths.values())
        widths[self.active_panel] += remainder
        return widths

    def target_widths(self, total_width: int) -> dict[str, int]:
        widths = {
            panel_id: round(total_width * self._to_ratios[panel_id]) for panel_id in PANEL_IDS
        }
        remainder = total_width - sum(widths.values())
        widths[self.active_panel] += remainder
        return widths

    def tick(self, dt: float, active_workers: int = 0, *, animated: bool = True) -> None:
        dt = max(dt, 0.0)
        self.pulse_clock += dt
        self.focus_pulse.tick(dt)
        self.deviation_slide.tick(dt)
        self.question_slide.tick(dt)
        if self._progress < 1.0 and self.transition_seconds > 0:
            self._progress = min(1.0, self._progress + dt / self.transition_seconds)
        self.spinner.tick(dt, active_workers=active_workers)
        self.agent_metrics.tick(dt, animated=animated)
        for scroller in self._smooth_scrolls.values():
            scroller.tick(dt, animated=animated)
