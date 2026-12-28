import pytest

from dandy_ide.domain.agent import AgentMetrics
from dandy_ide.domain.exceptions import UnknownPanelUsageError
from dandy_ide.domain.workspace import (
    PANEL_IDS,
    PANEL_RULES,
    PanelViewState,
    SystemStats,
    SystemStatsTracker,
    Workspace,
)


def test_panel_rules_match_design_specification() -> None:
    assert PANEL_IDS == ('explore', 'discover', 'spec', 'plan')

    assert PANEL_RULES['explore'] == {
        'explore': PanelViewState.FULL,
        'discover': PanelViewState.COMPACT,
        'spec': PanelViewState.COMPACT,
        'plan': PanelViewState.COMPACT,
    }
    assert PANEL_RULES['discover'] == {
        'explore': PanelViewState.COMPACT,
        'discover': PanelViewState.FULL,
        'spec': PanelViewState.INFO,
        'plan': PanelViewState.COMPACT,
    }
    assert PANEL_RULES['spec'] == {
        'explore': PanelViewState.COMPACT,
        'discover': PanelViewState.COMPACT,
        'spec': PanelViewState.FULL,
        'plan': PanelViewState.INFO,
    }
    assert PANEL_RULES['plan'] == {
        'explore': PanelViewState.COMPACT,
        'discover': PanelViewState.COMPACT,
        'spec': PanelViewState.INFO,
        'plan': PanelViewState.FULL,
    }


def test_workspace_widths_sum_to_total_and_animate() -> None:
    ws = Workspace(active_panel='explore', transition_seconds=0.2)
    initial = ws.widths(1280)
    assert sum(initial.values()) == 1280
    assert initial['explore'] > initial['discover'] == initial['spec'] == initial['plan']

    assert ws.select('plan', animate=True) is True
    ws.tick(0.1)
    mid = ws.widths(1280)
    assert sum(mid.values()) == 1280

    ws.tick(0.2)
    done = ws.widths(1280)
    assert sum(done.values()) == 1280
    assert done['plan'] > done['spec'] > done['explore'] == done['discover']


def test_unknown_panel_raises() -> None:
    ws = Workspace()
    with pytest.raises(UnknownPanelUsageError):
        ws.select('nonexistent')


def test_system_stats_pressure_and_spinner() -> None:
    low = SystemStats(memory=40.0, processor_percent=40.0)
    moderate = SystemStats(memory=60.0, processor_percent=60.0)
    elevated = SystemStats(memory=75.0, processor_percent=75.0)
    high = SystemStats(memory=76.0, processor_percent=76.0)
    assert low.pressure == pytest.approx(0.40)
    assert high.pressure == pytest.approx(0.76)
    assert low.pressure_label == 'Nominal'
    assert moderate.pressure_label == 'Moderate'
    assert elevated.pressure_label == 'Elevated'
    assert high.pressure_label == 'High'

    idle_typical_ram = SystemStats(memory=33.0, processor_percent=10.0)
    busy_cpu_typical_ram = SystemStats(memory=33.0, processor_percent=90.0)
    high_ram_idle_cpu = SystemStats(memory=80.0, processor_percent=10.0)
    assert idle_typical_ram.pressure == pytest.approx(0.146)
    assert idle_typical_ram.pressure_label == 'Nominal'
    assert busy_cpu_typical_ram.pressure == pytest.approx(0.786)
    assert busy_cpu_typical_ram.pressure_label == 'High'
    assert high_ram_idle_cpu.pressure == pytest.approx(0.24)
    assert high_ram_idle_cpu.pressure_label == 'Nominal'

    ws = Workspace()
    assert ws.system_dropdown_open is False
    initial_angle = ws.spinner.angle_degrees
    ws.spinner.record_turn()
    ws.spinner.record_turn()
    ws.tick(0.5, active_workers=1)
    assert ws.spinner.current_tps > 0.0
    assert ws.spinner.angle_degrees != initial_angle


def test_system_stats_tracker_averages_eight_second_window_and_lerps() -> None:
    tracker = SystemStatsTracker(
        initial=SystemStats(memory=20.0, processor_percent=10.0, network=0.0), window_seconds=8.0
    )
    assert tracker.displayed.memory == 20.0
    assert tracker.is_animating is False

    for sample_memory, sample_cpu in ((40.0, 30.0), (60.0, 50.0), (80.0, 70.0)):
        tracker.tick(2.0, animated=True)
        tracker.record(
            SystemStats(memory=sample_memory, processor_percent=sample_cpu, network=100.0)
        )
    assert tracker.target.memory == 50.0
    assert tracker.target.processor_percent == 40.0
    assert tracker.is_animating is True

    tracker.tick(2.0, animated=True)
    tracker.record(SystemStats(memory=100.0, processor_percent=90.0, network=100.0))
    assert tracker.target.memory == 70.0
    assert tracker.target.processor_percent == 60.0

    before = tracker.displayed.memory
    tracker.tick(0.1, animated=True)
    assert before < tracker.displayed.memory < tracker.target.memory

    for _ in range(40):
        tracker.tick(0.1, animated=True)
    assert tracker.displayed.memory == tracker.target.memory
    assert tracker.displayed.processor_percent == tracker.target.processor_percent
    assert tracker.is_animating is False


def test_system_stats_tracker_lerps_separate_network_down_and_up() -> None:
    tracker = SystemStatsTracker(
        initial=SystemStats(network=0.0, network_down=0.0, network_up=0.0), window_seconds=8.0
    )
    tracker.tick(2.0, animated=True)
    tracker.record(SystemStats(network=150.0, network_down=100.0, network_up=50.0))
    assert tracker.target.network_down == 50.0
    assert tracker.target.network_up == 25.0
    assert tracker.is_animating is True

    for _ in range(40):
        tracker.tick(0.1, animated=True)
    assert tracker.displayed.network_down == pytest.approx(50.0)
    assert tracker.displayed.network_up == pytest.approx(25.0)
    assert tracker.is_animating is False


def test_agent_metrics_tracks_totals_active_rates_and_roundtrips() -> None:
    metrics = AgentMetrics(window_seconds=8.0)
    assert metrics.total_turns == 0
    assert metrics.total_input_tokens == 0
    assert metrics.total_output_tokens == 0
    assert metrics.total_tokens == 0
    assert metrics.is_animating is False

    assert metrics.record(turns=4, input_tokens=6400, output_tokens=1600, snap=True) is True
    assert metrics.total_turns == 4
    assert metrics.total_input_tokens == 6400
    assert metrics.total_output_tokens == 1600
    assert metrics.total_tokens == 8000
    assert metrics.turns_per_second == pytest.approx(0.5)
    assert metrics.input_tokens_per_second == pytest.approx(800.0)
    assert metrics.output_tokens_per_second == pytest.approx(200.0)
    assert metrics.tokens_per_second == pytest.approx(1000.0)
    assert metrics.is_animating is True

    restored = AgentMetrics.from_dict(metrics.to_dict())
    assert restored.total_turns == 4
    assert restored.total_input_tokens == 6400
    assert restored.total_output_tokens == 1600
    assert restored.total_tokens == 8000
    assert restored.turns_per_second == 0.0
    assert restored.input_tokens_per_second == 0.0
    assert restored.output_tokens_per_second == 0.0
    assert restored.tokens_per_second == 0.0

    legacy = AgentMetrics.from_dict({'total_turns': 7, 'total_tokens': 5200})
    assert legacy.total_turns == 7
    assert legacy.total_input_tokens == 5200
    assert legacy.total_output_tokens == 0
    assert legacy.total_tokens == 5200

    metrics.tick(8.1, animated=True)
    assert metrics.target_turns_per_second == 0.0
    assert metrics.target_input_tokens_per_second == 0.0
    assert metrics.target_output_tokens_per_second == 0.0
    assert metrics.target_tokens_per_second == 0.0
    for _ in range(30):
        metrics.tick(0.1, animated=True)
    assert metrics.turns_per_second > 0.0
    assert metrics.input_tokens_per_second > 0.0
    for _ in range(400):
        metrics.tick(0.1, animated=True)
    assert metrics.turns_per_second == 0.0
    assert metrics.input_tokens_per_second == 0.0
    assert metrics.output_tokens_per_second == 0.0
    assert metrics.tokens_per_second == 0.0
    assert metrics.total_turns == 4
    assert metrics.total_input_tokens == 6400
    assert metrics.total_output_tokens == 1600
    assert metrics.total_tokens == 8000
    assert metrics.is_animating is False

    metrics.reset()
    assert metrics.total_turns == 0
    assert metrics.total_input_tokens == 0
    assert metrics.total_output_tokens == 0
    assert metrics.total_tokens == 0


def test_system_stats_smooth_damp_eases_in_gently_and_is_framerate_independent() -> None:
    from dandy_ide.domain.animation import smooth_damp

    # Starting from rest, critically damped spring accelerates softly (step 2 > step 1)
    # rather than snapping at peak velocity on frame 1, and moves < 10% in the first 100ms.
    tracker = SystemStatsTracker(initial=SystemStats(processor_percent=0.0))
    tracker.record(SystemStats(processor_percent=100.0))
    assert tracker.target.processor_percent == 50.0

    tracker.tick(0.05, animated=True)
    step_1 = tracker.displayed.processor_percent
    tracker.tick(0.05, animated=True)
    step_2 = tracker.displayed.processor_percent - step_1
    assert 0.0 < step_1 < step_2
    assert tracker.displayed.processor_percent < 0.10 * tracker.target.processor_percent

    # Frame-rate independence: one 0.5s step matches fifty 0.01s steps.
    single_val, single_vel = smooth_damp(0.0, 100.0, 0.0, 0.5, smooth_time=0.65)
    stepped_val, stepped_vel = 0.0, 0.0
    for _ in range(50):
        stepped_val, stepped_vel = smooth_damp(
            stepped_val, 100.0, stepped_vel, 0.01, smooth_time=0.65
        )
    assert single_val == pytest.approx(stepped_val, rel=1e-6)
    assert single_vel == pytest.approx(stepped_vel, rel=1e-6)

    # No overshoot past target or below 0.
    val, vel = 0.0, 0.0
    for _ in range(120):
        val, vel = smooth_damp(val, 100.0, vel, 0.05, smooth_time=0.65, minimum=0.0)
        assert 0.0 <= val <= 100.0
    assert val == 100.0
    assert vel == 0.0


def test_agent_metrics_default_window_stays_steady_between_slow_turns() -> None:
    metrics = AgentMetrics()
    assert metrics.window_seconds >= 30.0
    assert metrics.decay_smooth_time > metrics.smooth_time

    metrics.record(turns=1, input_tokens=3000, output_tokens=600)
    for _ in range(120):
        metrics.tick(0.1, animated=True)
    # After a 12-second pause between LLM turns, throughput remains non-zero instead of bouncing to 0.
    assert metrics.turns_per_second > 0.0
    assert metrics.input_tokens_per_second > 50.0
    assert metrics.output_tokens_per_second > 10.0
