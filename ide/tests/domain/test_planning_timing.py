from dandy_ide.domain.planning import (
    Plan,
    Specification,
    Task,
    WorkTiming,
    format_duration,
    format_local_timestamp,
)


def test_format_duration_ranges() -> None:
    assert format_duration(0.0) == '0s'
    assert format_duration(-5.0) == '0s'
    assert format_duration(0.4) == '<1s'
    assert format_duration(42.2) == '42s'
    assert format_duration(198.0) == '3m 18s'
    assert format_duration(3840.0) == '1h 04m'


def test_format_local_timestamp_handles_missing_and_valid_epochs() -> None:
    assert format_local_timestamp(None) == '—'
    assert format_local_timestamp(0.0) == '—'
    rendered = format_local_timestamp(1_767_024_000.0)
    assert rendered != '—'
    assert ':' in rendered


def test_work_timing_tracks_active_time_across_pause_and_resume() -> None:
    timing = WorkTiming.created_now(now=1000.0)
    assert timing.created_at == 1000.0
    assert timing.started_at is None
    assert timing.wall_seconds(now=1050.0) is None

    timing.mark_started(now=1010.0)
    assert timing.started_at == 1010.0
    assert timing.effective_active_seconds(now=1040.0) == 30.0

    timing.pause(now=1040.0)
    assert timing.active_seconds == 30.0
    assert timing.active_since is None
    assert timing.effective_active_seconds(now=2000.0) == 30.0

    timing.mark_started(now=2000.0)
    timing.mark_completed(now=2025.0)
    assert timing.completed_at == 2025.0
    assert timing.active_seconds == 55.0
    assert timing.wall_seconds() == 1015.0


def test_planning_models_round_trip_timing_and_completion_summary() -> None:
    spec = Specification.create('Concise end state', name='Timing Spec')
    spec.add_criterion('Everything works')
    spec.complete_zero_state(['Fact 1'])
    spec.completion_summary = 'Implemented timing and verified all checks.'
    spec.timing = WorkTiming(
        created_at=1000.0,
        started_at=1010.0,
        completed_at=1210.0,
        active_seconds=120.0,
    )
    plan = spec.add_plan('Core Plan', 'Core done')
    plan.sentinel_summary = 'Passed (just smoke, pytest)'
    plan.timing = WorkTiming(
        created_at=1005.0,
        started_at=1010.0,
        completed_at=1150.0,
        active_seconds=100.0,
    )
    task = plan.add_task('Wire timing')
    task.timing = WorkTiming(
        created_at=1006.0,
        started_at=1010.0,
        completed_at=1090.0,
        active_seconds=80.0,
    )

    payload = spec.to_dict()
    restored = Specification.from_dict(payload)
    assert restored.completion_summary == 'Implemented timing and verified all checks.'
    assert restored.timing.created_at == 1000.0
    assert restored.timing.started_at == 1010.0
    assert restored.timing.completed_at == 1210.0
    assert restored.timing.active_seconds == 120.0
    assert restored.timing.active_since is None
    assert restored.plans[0].sentinel_summary == 'Passed (just smoke, pytest)'
    assert restored.plans[0].timing.active_seconds == 100.0
    assert restored.plans[0].tasks[0].timing.active_seconds == 80.0


def test_backward_compatible_deserialization_without_timing_or_summary() -> None:
    legacy = Specification.from_dict(
        {
            'id': 'legacy-1',
            'name': 'Legacy',
            'end_state': 'Old spec',
            'plans': [
                {
                    'id': 'plan-1',
                    'name': 'Old Plan',
                    'planned_state': 'Old state',
                    'tasks': [{'id': 'task-1', 'instructions': 'Old task'}],
                }
            ],
        }
    )
    assert legacy.completion_summary == ''
    assert not legacy.timing.has_data
    assert isinstance(legacy.plans[0], Plan)
    assert not legacy.plans[0].timing.has_data
    assert isinstance(legacy.plans[0].tasks[0], Task)
    assert not legacy.plans[0].tasks[0].timing.has_data
