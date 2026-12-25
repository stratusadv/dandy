import pytest

from dandy_ide.domain.exceptions import (
    DeviationUnacknowledgedUsageError,
    InvalidPlanUsageError,
    InvalidSpecificationUsageError,
)
from dandy_ide.domain.planning import (
    Plan,
    Specification,
    SpecificationLibrary,
    Task,
    WorkStatus,
    next_status,
    parse_status,
)


def test_work_status_contains_all_glossary_states() -> None:
    expected = {
        "planning",
        "reviewing",
        "approved",
        "in_progress",
        "attention",
        "halted",
        "errored",
        "complete",
    }
    assert {status.value for status in WorkStatus} == expected
    assert parse_status("In Progress") == WorkStatus.IN_PROGRESS
    assert parse_status("Attention") == WorkStatus.ATTENTION
    assert parse_status("Needs Attention") == WorkStatus.ATTENTION
    assert WorkStatus.ATTENTION.label == "Attention"
    assert next_status(WorkStatus.PLANNING) == WorkStatus.REVIEWING
    assert next_status(WorkStatus.COMPLETE) == WorkStatus.PLANNING


def test_specification_validity_and_plan_ordering() -> None:
    spec = Specification.create("Build a crisp sliding 4-panel IDE")
    assert spec.status == WorkStatus.PLANNING
    assert not spec.is_valid

    with pytest.raises(InvalidSpecificationUsageError):
        spec.add_plan("Phase 1", "Core ready")

    spec.add_criterion("All 4 panels follow panel rules")
    assert not spec.is_valid

    spec.begin_zero_state()
    assert spec.zero_state_working
    spec.complete_zero_state(["Python 3.13 project", "pygame-ce installed"])
    assert spec.zero_state_ready
    assert not spec.zero_state_working
    assert spec.is_valid

    plan_one = spec.add_plan("Domain", "Domain entities defined")
    plan_two = spec.add_plan("Renderer", "All 4 panels rendered")
    plan_three = spec.add_plan("MCP", "Headless MCP tools wired")
    assert [plan.id for plan in spec.plans] == [plan_one.id, plan_two.id, plan_three.id]

    assert spec.promote_plan(plan_three.id) is True
    assert [plan.id for plan in spec.plans] == [plan_one.id, plan_three.id, plan_two.id]
    assert spec.promote_plan(plan_one.id) is False

    assert spec.demote_plan(plan_one.id) is True
    assert [plan.id for plan in spec.plans] == [plan_three.id, plan_one.id, plan_two.id]
    assert spec.demote_plan(plan_two.id) is False


def test_plan_validation_and_deviation_blocks_completion() -> None:
    plan = Plan.create("Core", "")
    assert not plan.is_valid
    with pytest.raises(InvalidPlanUsageError):
        plan.add_task("Implement core loop")

    plan.update(planned_state="Core loop passes tests")
    assert plan.is_valid
    task_one = plan.add_task("Implement core loop")
    task_two = plan.add_task("Verify edge cases")
    assert task_one.status == WorkStatus.PLANNING
    assert task_two.instructions == "Verify edge cases"

    deviation = task_one.record_deviation(
        "Found deprecated API, used modern replacement"
    )
    assert plan.has_unacknowledged_deviations
    assert not plan.can_complete

    with pytest.raises(DeviationUnacknowledgedUsageError):
        plan.set_status(WorkStatus.COMPLETE)

    task_one.acknowledge_deviation(deviation.id)
    assert not plan.has_unacknowledged_deviations
    assert plan.can_complete
    plan.set_status(WorkStatus.COMPLETE)
    assert plan.status == WorkStatus.COMPLETE

    task_one.unacknowledge_deviation(deviation.id)
    assert deviation.acknowledged is False
    assert plan.has_unacknowledged_deviations
    assert not plan.can_complete


def test_library_serialization_round_trip() -> None:
    library = SpecificationLibrary()
    spec = library.create_spec("Ship full MCP control")
    spec.add_criterion("Supports HTTP and stdio")
    spec.complete_zero_state(["FastMCP 2.x installed"])
    plan = spec.add_plan("Server", "All tools registered")
    task = plan.add_task("Wire tools")
    deviation = task.record_deviation("Adjusted screenshot default size")
    task.status = WorkStatus.IN_PROGRESS

    raw = library.to_dict()
    restored = SpecificationLibrary.from_dict(raw)
    assert len(restored.specifications) == 1
    restored_spec = restored.selected_spec
    assert restored_spec is not None and restored_spec.is_valid
    restored_plan = restored_spec.selected_plan
    assert restored_plan is not None and restored_plan.name == "Server"
    restored_task = restored_plan.selected_task
    assert restored_task is not None
    assert restored_task.status == WorkStatus.HALTED
    assert len(restored_task.deviations) == 1
    assert restored_task.deviations[0].id == deviation.id
    assert not restored_task.deviations[0].acknowledged


def test_archive_preserves_status_children_and_deviations_independently() -> None:
    library = SpecificationLibrary()
    spec_active = library.create_spec("Active Specification")
    spec_active.add_criterion("Works cleanly")
    spec_active.complete_zero_state(["Facts ready"])
    spec_archived = library.create_spec("Archived Specification")
    spec_archived.add_criterion("Retains status")
    spec_archived.complete_zero_state(["Facts ready"])
    spec_archived.status = WorkStatus.REVIEWING

    plan_one = spec_active.add_plan("Plan One", "State 1")
    plan_two = spec_active.add_plan("Plan Two", "State 2")
    plan_three = spec_active.add_plan("Plan Three", "State 3")
    plan_two.status = WorkStatus.APPROVED

    task_one = plan_one.add_task("Task 1")
    task_two = plan_one.add_task("Task 2")
    task_two.status = WorkStatus.HALTED
    deviation = task_two.record_deviation("Waiting on API review")
    assert plan_one.has_unacknowledged_deviations is True

    task_two.archive()
    assert task_two.archived is True
    assert task_two.status == WorkStatus.HALTED
    assert len(task_two.deviations) == 1
    assert plan_one.active_tasks == [task_one]
    assert plan_one.archived_tasks == [task_two]
    assert plan_one.visible_tasks(include_archived=False) == [task_one]
    assert plan_one.visible_tasks(include_archived=True) == [task_one, task_two]
    assert plan_one.has_unacknowledged_deviations is False
    assert plan_one.can_complete is True

    task_two.unarchive()
    assert task_two.archived is False
    assert task_two.status == WorkStatus.HALTED
    assert task_two.deviations[0].id == deviation.id
    assert plan_one.has_unacknowledged_deviations is True

    plan_two.archive()
    assert plan_two.archived is True
    assert plan_two.status == WorkStatus.APPROVED
    assert spec_active.active_plans == [plan_one, plan_three]
    assert spec_active.archived_plans == [plan_two]
    assert spec_active.visible_plans(include_archived=True) == [
        plan_one,
        plan_three,
        plan_two,
    ]
    assert spec_active.promote_plan(plan_two.id) is False
    assert spec_active.demote_plan(plan_two.id) is False
    assert spec_active.promote_plan(plan_three.id) is True
    assert [plan.id for plan in spec_active.active_plans] == [
        plan_three.id,
        plan_one.id,
    ]

    spec_archived.archive()
    assert library.active_specs == [spec_active]
    assert library.archived_specs == [spec_archived]
    assert library.visible_specs(include_archived=False) == [spec_active]
    assert library.visible_specs(include_archived=True) == [spec_active, spec_archived]
    library.selected_spec_id = spec_archived.id
    library.reconcile_selection(include_archived=False)
    assert library.selected_spec_id == spec_active.id

    restored = SpecificationLibrary.from_dict(library.to_dict())
    restored_archived = restored.find_spec(spec_archived.id)
    assert restored_archived is not None
    assert restored_archived.archived is True
    assert restored_archived.status == WorkStatus.REVIEWING
    restored_active = restored.find_spec(spec_active.id)
    assert restored_active is not None
    restored_plan_two = restored_active.find_plan(plan_two.id)
    assert restored_plan_two is not None
    assert restored_plan_two.archived is True
    assert restored_plan_two.status == WorkStatus.APPROVED


def test_legacy_archived_status_migrates_to_archived_flag() -> None:
    task = Task.from_dict(
        {"id": "t-legacy", "instructions": "Old task", "status": "archived"}
    )
    assert task.archived is True
    assert task.status == WorkStatus.COMPLETE

    plan = Plan.from_dict(
        {
            "id": "p-legacy",
            "name": "Old plan",
            "planned_state": "Done",
            "status": "archived",
            "tasks": [],
        }
    )
    assert plan.archived is True
    assert plan.status == WorkStatus.COMPLETE

    spec = Specification.from_dict(
        {
            "id": "s-legacy",
            "end_state": "Old spec",
            "status": "archived",
            "criteria": ["Done"],
            "zero_state": ["Fact"],
            "zero_state_ready": True,
            "plans": [],
        }
    )
    assert spec.archived is True
    assert spec.status == WorkStatus.COMPLETE


def test_specification_name_revision_and_plan_lock() -> None:
    spec = Specification.create("Build instant fuzzy jump across modules")
    assert spec.name == ""
    assert spec.name_customized is False
    assert spec.title == "Build instant fuzzy jump across modules"
    assert spec.can_revise is True

    spec.apply_generated_name("  \"Fuzzy Symbol Jump.\"  ")
    assert spec.name == "Fuzzy Symbol Jump"
    assert spec.title == "Fuzzy Symbol Jump"
    assert spec.name_customized is False

    changed = spec.update(end_state="Build instant fuzzy jump across Python & TS modules")
    assert changed is True
    assert spec.end_state == "Build instant fuzzy jump across Python & TS modules"

    spec.update(name="Custom Spec Name")
    assert spec.name == "Custom Spec Name"
    assert spec.name_customized is True
    spec.apply_generated_name("Ignored Auto Name", force=False)
    assert spec.name == "Custom Spec Name"
    spec.apply_generated_name("Regenerated Spec Name", force=True)
    assert spec.name == "Regenerated Spec Name"
    assert spec.name_customized is False

    spec.add_criterion("Jumps in under 50ms")
    spec.complete_zero_state(["Python codebase with pygame renderer"])
    spec.add_plan("Index Symbols", "In-memory symbol index ready")
    assert spec.can_revise is False

    with pytest.raises(InvalidSpecificationUsageError):
        spec.update(end_state="Too late to change end state")

    spec.update(name="Renamed After Planning")
    assert spec.title == "Renamed After Planning"
    assert spec.name_customized is True

    restored = Specification.from_dict(spec.to_dict())
    assert restored.name == "Renamed After Planning"
    assert restored.name_customized is True

    spec.archive()
    assert spec.can_revise is False
    with pytest.raises(InvalidSpecificationUsageError):
        spec.update(name="Blocked while archived")


def test_reloaded_approved_plan_restores_approval_countdown() -> None:
    from dandy_ide.domain.planning import PLAN_APPROVAL_DELAY_SECONDS

    active_approved = Plan.from_dict(
        {
            "id": "p-approved",
            "name": "Queued Plan",
            "planned_state": "Ready to run",
            "status": "approved",
            "tasks": [],
        }
    )
    assert active_approved.status == WorkStatus.APPROVED
    assert active_approved.approval_countdown == PLAN_APPROVAL_DELAY_SECONDS

    archived_approved = Plan.from_dict(
        {
            "id": "p-archived",
            "name": "Archived Plan",
            "planned_state": "Archived",
            "status": "approved",
            "archived": True,
            "tasks": [],
        }
    )
    assert archived_approved.approval_countdown == 0.0

    planning = Plan.from_dict(
        {
            "id": "p-planning",
            "name": "Draft Plan",
            "planned_state": "Draft",
            "status": "planning",
            "tasks": [],
        }
    )
    assert planning.approval_countdown == 0.0


def test_quick_specification_validity_conversion_and_serialization() -> None:
    from dandy_ide.domain.planning import SpecKind, Specification

    quick = Specification.create("Fix typo in top bar label", kind=SpecKind.QUICK)
    assert quick.is_quick is True
    assert quick.is_valid is True
    assert quick.criteria == []
    assert quick.zero_state == []
    quick.classification_reason = "Single-file copy tweak"

    restored = Specification.from_dict(quick.to_dict())
    assert restored.kind == SpecKind.QUICK
    assert restored.is_quick is True
    assert restored.classification_reason == "Single-file copy tweak"

    legacy = Specification.from_dict({"id": "old", "end_state": "Legacy feature"})
    assert legacy.kind == SpecKind.FULL
    assert legacy.is_quick is False
    assert legacy.is_valid is False

    restored.convert_to_full()
    assert restored.kind == SpecKind.FULL
    assert restored.classification_reason == ""
    assert restored.is_valid is False


def test_specification_apply_generated_end_state_respects_revision_lock() -> None:
    spec = Specification.create("Fix the login button so it disables while submitting")
    assert spec.apply_generated_end_state("   ") is False
    assert (
        spec.apply_generated_end_state(
            "The login submit button is disabled while an authentication request is in flight."
        )
        is True
    )
    assert (
        spec.end_state
        == "The login submit button is disabled while an authentication request is in flight."
    )
    assert spec.apply_generated_end_state(spec.end_state) is False

    spec.add_criterion("Button is disabled while request is active")
    spec.complete_zero_state(["Login form uses submit button"])
    spec.add_plan("Disable Button", "Button disabled during request")
    assert spec.apply_generated_end_state("Should not overwrite locked spec") is False
    assert (
        spec.end_state
        == "The login submit button is disabled while an authentication request is in flight."
    )


def test_specification_questions_answering_deduplication_and_serialization() -> None:
    from dandy_ide.domain.planning import SpecQuestion, SpecificationLibrary

    spec = Specification.create("Add offline workspace sync")
    assert spec.has_unanswered_questions is False
    assert spec.decisions_summary == []

    q1 = spec.add_question(
        "Which conflict resolution strategy should apply?",
        context="Full snapshots are overwritten today.",
        options=["Three-way merge", "Last-write-wins"],
    )
    q1_dup = spec.add_question("which conflict resolution strategy should apply?")
    assert q1_dup.id == q1.id
    assert len(spec.questions) == 1
    assert spec.unanswered_question_count == 1
    assert q1.recommended_option == "Three-way merge"

    q2 = spec.add_question("Sync Discover chats too?", options=["Active only", "Local only"])
    assert spec.unanswered_question_count == 2

    spec.answer_question(q1.id, "Three-way merge")
    assert q1.answered is True
    assert q1.answered_at is not None
    assert spec.unanswered_question_count == 1
    assert spec.decisions_summary == [
        ("Which conflict resolution strategy should apply?", "Three-way merge")
    ]

    lib = SpecificationLibrary(specifications=[spec], selected_spec_id=spec.id)
    found_spec, found_id = lib.locate_question(q2.id)
    assert found_spec.id == spec.id
    assert found_id == q2.id

    spec.pending_quick_approval = True
    restored = Specification.from_dict(spec.to_dict())
    assert restored.pending_quick_approval is True
    assert len(restored.questions) == 2
    assert isinstance(restored.questions[0], SpecQuestion)
    assert restored.questions[0].answered is True
    assert restored.questions[0].answer == "Three-way merge"
    assert restored.questions[1].answered is False
    assert restored.questions[1].options == ("Active only", "Local only")
    assert restored.status == WorkStatus.ATTENTION


def test_spec_question_resolves_typed_choices_combinations_and_custom_answers() -> None:
    from dandy_ide.domain.planning import SpecQuestion

    q = SpecQuestion.create(
        "Which conflict strategy should apply?",
        options=(
            "Three-way merge",
            "Last-write-wins",
            "Keep both versions",
        ),
    )

    assert q.resolve_answer("1") == "Three-way merge"
    assert q.resolve_answer("2.") == "Last-write-wins"
    assert q.resolve_answer("3)") == "Keep both versions"
    assert q.resolve_answer("#2") == "Last-write-wins"
    assert q.resolve_answer("option 1") == "Three-way merge"
    assert q.resolve_answer("Choice 3") == "Keep both versions"
    assert q.resolve_answer("three-way merge") == "Three-way merge"

    assert q.resolve_answer("1 and 3") == "Three-way merge and Keep both versions"
    assert q.resolve_answer("1, 2") == "Three-way merge, Last-write-wins"
    assert (
        q.resolve_answer("1, also prompt the user on binary files")
        == "Three-way merge, also prompt the user on binary files"
    )
    assert (
        q.resolve_answer("1 and 2 — add a toggle in Settings")
        == "Three-way merge and Last-write-wins — add a toggle in Settings"
    )
    assert (
        q.resolve_answer("1\nAlso log every merge to the console")
        == "Three-way merge\nAlso log every merge to the console"
    )
    assert (
        q.resolve_answer("1 but skip archived specs")
        == "Three-way merge but skip archived specs"
    )
    assert (
        q.resolve_answer("Start with option 1 then fall back to option 2")
        == "Start with Three-way merge then fall back to Last-write-wins"
    )
    assert (
        q.resolve_answer("Combine #1 and #3 with a backup copy")
        == "Combine Three-way merge and Keep both versions with a backup copy"
    )

    assert q.resolve_answer("Every 2 minutes") == "Every 2 minutes"
    assert q.resolve_answer("2 minutes") == "2 minutes"
    assert q.resolve_answer("3 retries with backoff") == "3 retries with backoff"
    assert q.resolve_answer("1,000 items max") == "1,000 items max"
    assert q.resolve_answer("1.5 seconds timeout") == "1.5 seconds timeout"
    assert q.resolve_answer("5") == "5"

    assert q.referenced_option_indices("1") == (0,)
    assert q.referenced_option_indices("1 and 3, plus a toggle") == (0, 2)
    assert q.referenced_option_indices("Every 2 minutes") == ()
    assert q.referenced_option_indices("Three-way merge with prompt") == (0,)

    q.answer_with("1, also keep a backup")
    assert q.answer == "Three-way merge, also keep a backup"


def test_persisted_plan_with_finished_tasks_and_deviations_heals_to_attention() -> None:
    spec = Specification.create("Ship resilient sync")
    spec.add_criterion("Sync completes cleanly")
    spec.complete_zero_state(["Local storage present"])
    plan = spec.add_plan("Phase 1", "Core sync done")
    task = plan.add_task("Implement sync worker")
    task.status = WorkStatus.COMPLETE
    task.record_deviation("Used fallback SQLite journal mode")
    plan.status = WorkStatus.IN_PROGRESS
    spec.status = WorkStatus.IN_PROGRESS

    restored = Specification.from_dict(spec.to_dict())
    assert restored.plans[0].status == WorkStatus.ATTENTION
    assert restored.status == WorkStatus.ATTENTION


def test_spec_library_inserts_newest_at_top_reorders_open_specs_and_partitions_completed() -> (
    None
):
    library = SpecificationLibrary()
    first = library.create_spec("First spec", name="First")
    second = library.create_spec("Second spec", name="Second")
    third = library.create_spec("Third spec", name="Third")

    assert [spec.id for spec in library.active_specs] == [third.id, second.id, first.id]
    assert library.selected_spec_id == third.id

    second.set_status(WorkStatus.COMPLETE)
    assert [spec.id for spec in library.open_specs] == [third.id, first.id]
    assert [spec.id for spec in library.completed_specs] == [second.id]
    assert [spec.id for spec in library.active_specs] == [third.id, first.id, second.id]

    assert library.promote_spec(third.id) is False
    assert library.demote_spec(first.id) is False
    assert library.promote_spec(first.id) is True
    assert [spec.id for spec in library.open_specs] == [first.id, third.id]
    assert [spec.id for spec in library.active_specs] == [first.id, third.id, second.id]

    assert library.demote_spec(first.id) is True
    assert [spec.id for spec in library.open_specs] == [third.id, first.id]

    assert library.promote_spec(second.id) is False
    assert library.demote_spec(second.id) is False

    first.archive()
    assert library.promote_spec(first.id) is False
    assert library.demote_spec(first.id) is False
    assert [spec.id for spec in library.visible_specs(include_archived=False)] == [
        third.id,
        second.id,
    ]
    assert [spec.id for spec in library.visible_specs(include_archived=True)] == [
        third.id,
        second.id,
        first.id,
    ]

    restored = SpecificationLibrary.from_dict(library.to_dict())
    assert [spec.id for spec in restored.visible_specs(include_archived=True)] == [
        third.id,
        second.id,
        first.id,
    ]


def test_persisted_stuck_in_progress_spec_with_complete_plans_heals_on_reload() -> None:
    spec = Specification.create("Ship automated criteria validation", name="Auto Validation")
    spec.complete_zero_state(["Validator exists"])
    spec.add_criterion("First check")
    spec.add_criterion("Second check")
    spec.add_criterion("Third check")
    spec.mark_criterion_complete(0, True)
    plan = spec.add_plan("Follow-Up Plan", "Finish remaining checks")
    task = plan.add_task("Complete remaining checks")
    task.status = WorkStatus.COMPLETE
    plan.status = WorkStatus.COMPLETE
    spec.status = WorkStatus.IN_PROGRESS

    restored = Specification.from_dict(spec.to_dict())
    assert restored.status == WorkStatus.ATTENTION
    assert restored.can_validate_criteria is True

    spec.mark_criterion_complete(1, True)
    spec.mark_criterion_complete(2, True)
    restored_done = Specification.from_dict(spec.to_dict())
    assert restored_done.status == WorkStatus.COMPLETE
    assert restored_done.can_validate_criteria is False
