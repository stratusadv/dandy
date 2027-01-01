from __future__ import annotations

from typing import TYPE_CHECKING

from dandy_ide.domain.console import ConsoleEntryKind
from dandy_ide.domain.events import FeedbackEvent, Notification, NotificationKind
from dandy_ide.domain.exceptions import EntityNotFoundUsageError
from dandy_ide.domain.planning import Plan, SpecKind, TaskBrief, WorkStatus

if TYPE_CHECKING:
    from dandy_ide.application.planning.service import PlanningService, PollSummary


class SpecPrepCoordinator:
    """Owns async spec-authoring job registries and their poll handlers.

    Keeps classification, zero-state analysis, clarifying questions, criteria
    suggestion, plan/task generation, and deviation-fix planning separated from
    live plan/task execution inside ``PlanningService``.
    """

    def __init__(self, planning: PlanningService) -> None:
        self._planning = planning
        self.classification_jobs: dict[str, str] = {}
        self.classification_raw_input: dict[str, str] = {}
        self.zero_state_jobs: dict[str, str] = {}
        self.zero_state_force_name: set[str] = set()
        self.zero_state_refine_end_state: dict[str, str] = {}
        self.question_jobs: dict[str, str] = {}
        self.followup_question_jobs: set[str] = set()
        self.tension_jobs: dict[str, str] = {}
        self.criteria_suggest_jobs: dict[str, str] = {}
        self.plans_gen_jobs: dict[str, str] = {}
        self.tasks_gen_jobs: dict[str, tuple[str, str]] = {}
        self.deviation_fix_jobs: dict[str, tuple[str, str, str, str]] = {}

    @property
    def active_job_count(self) -> int:
        return (
            len(self.classification_jobs)
            + len(self.zero_state_jobs)
            + len(self.question_jobs)
            + len(self.tension_jobs)
            + len(self.criteria_suggest_jobs)
            + len(self.plans_gen_jobs)
            + len(self.tasks_gen_jobs)
            + len(self.deviation_fix_jobs)
        )

    def clear(self) -> None:
        self.classification_jobs.clear()
        self.classification_raw_input.clear()
        self.zero_state_jobs.clear()
        self.zero_state_force_name.clear()
        self.zero_state_refine_end_state.clear()
        self.question_jobs.clear()
        self.followup_question_jobs.clear()
        self.tension_jobs.clear()
        self.criteria_suggest_jobs.clear()
        self.plans_gen_jobs.clear()
        self.tasks_gen_jobs.clear()
        self.deviation_fix_jobs.clear()

    def drop_zero_state_jobs_for(self, spec_id: str) -> None:
        stale_ids = [
            job_id for job_id, owner_id in self.zero_state_jobs.items() if owner_id == spec_id
        ]
        for job_id in stale_ids:
            del self.zero_state_jobs[job_id]
            self.zero_state_force_name.discard(job_id)
            self.zero_state_refine_end_state.pop(job_id, None)

    def drop_question_jobs_for(self, spec_id: str) -> None:
        stale_ids = [
            job_id for job_id, owner_id in self.question_jobs.items() if owner_id == spec_id
        ]
        for job_id in stale_ids:
            del self.question_jobs[job_id]
            self.followup_question_jobs.discard(job_id)

    def drop_tension_jobs_for(self, spec_id: str) -> None:
        stale_ids = [
            job_id for job_id, owner_id in self.tension_jobs.items() if owner_id == spec_id
        ]
        for job_id in stale_ids:
            del self.tension_jobs[job_id]

    def drop_spec_jobs(self, spec_id: str) -> None:
        self.drop_zero_state_jobs_for(spec_id)
        self.drop_question_jobs_for(spec_id)
        self.drop_tension_jobs_for(spec_id)
        stale_dev_fix_ids = [
            candidate
            for candidate, (owner_spec_id, _p, _t, _d) in self.deviation_fix_jobs.items()
            if owner_spec_id == spec_id
        ]
        for job_id in stale_dev_fix_ids:
            del self.deviation_fix_jobs[job_id]
        for mapping in (self.classification_jobs, self.criteria_suggest_jobs, self.plans_gen_jobs):
            stale_ids = [job_id for job_id, owner_id in mapping.items() if owner_id == spec_id]
            for job_id in stale_ids:
                del mapping[job_id]
                self.classification_raw_input.pop(job_id, None)
        stale_task_gen_ids = [
            job_id
            for job_id, (owner_spec_id, _plan_id) in self.tasks_gen_jobs.items()
            if owner_spec_id == spec_id
        ]
        for job_id in stale_task_gen_ids:
            del self.tasks_gen_jobs[job_id]

    def poll_all(self, summary: PollSummary, project_root: str) -> None:
        self.poll_classification_jobs(summary, project_root)
        self.poll_zero_state_jobs(summary, project_root)
        self.poll_question_jobs(summary, project_root)
        self.poll_tension_jobs(summary)
        self.poll_criteria_suggest_jobs(summary)
        self.poll_plans_gen_jobs(summary, project_root)
        self.poll_tasks_gen_jobs(summary)
        self.poll_deviation_fix_jobs(summary, project_root)

    def poll_classification_jobs(self, summary: PollSummary, project_root: str) -> None:
        planning = self._planning
        for job_id, spec_id in list(self.classification_jobs.items()):
            result = planning._bot.poll(job_id)
            if result is None:
                continue
            del self.classification_jobs[job_id]
            original_input = self.classification_raw_input.pop(job_id, None)
            summary.changed = True
            summary.turns_recorded += 1
            try:
                spec = planning.library.find_spec(spec_id)
            except EntityNotFoundUsageError:
                continue
            spec.classifying = False
            if result.success and result.spec_name:
                spec.apply_generated_name(result.spec_name, force=False)
            converted_end_state = False
            if (
                result.success
                and result.end_state
                and original_input is not None
                and spec.end_state == original_input
            ):
                spec.apply_generated_end_state(result.end_state)
                converted_end_state = True
            if result.success and result.is_quick is True:
                spec.classification_reason = result.classification_reason
                if result.questions:
                    spec.kind = SpecKind.QUICK
                    spec.pending_quick_approval = True
                    for draft in result.questions:
                        spec.add_question(
                            draft.question, context=draft.context, options=draft.options
                        )
                    planning._reconcile_spec_attention(spec)
                    question_count = spec.unanswered_question_count
                    summary.events.append(FeedbackEvent.DEVIATION)
                    q_key = planning._hint_lookup('spec_questions')
                    q_suffix = f' — press {q_key} to answer' if q_key else ''
                    summary.notice = (
                        f"Quick spec '{spec.title}' has {question_count} question"
                        f'{"s" if question_count != 1 else ""}{q_suffix}'
                    )
                    planning._log_console(
                        ConsoleEntryKind.BOT,
                        'Questions',
                        f"Holding quick spec '{spec.title}' for {question_count} clarifying question"
                        f'{"s" if question_count != 1 else ""}',
                    )
                else:
                    planning._activate_quick_spec(spec, summary=summary)
            else:
                spec.kind = SpecKind.FULL
                reason = result.classification_reason if result.success else ''
                spec.classification_reason = reason
                if spec.zero_state_ready and spec.zero_state:
                    planning._log_console(
                        ConsoleEntryKind.BOT,
                        'Triage',
                        f"Classified '{spec.title}' as Full — using {len(spec.zero_state)} pre-verified fact(s) from Discover",
                    )
                    if not spec.has_unanswered_questions:
                        if not spec.criteria and spec.can_suggest_criteria:
                            planning._start_suggest_criteria_job(spec, project_root)
                        elif planning._mark_spec_ready_for_approval(spec):
                            summary.notice = (
                                f"Spec '{spec.title}' ready — review criteria and click Approve"
                            )
                    if spec.can_revise and not spec.archived:
                        planning.maybe_start_spec_tensions(spec, project_root)
                else:
                    detail = (
                        f"Classified '{spec.title}' as Full ({reason}) — gathering zero state"
                        if reason
                        else f"Defaulting '{spec.title}' to Full spec — gathering zero state"
                    )
                    planning._start_zero_state_job(
                        spec,
                        project_root,
                        force_name=False,
                        refine_end_state=not converted_end_state,
                        console_message=detail,
                    )

    def poll_zero_state_jobs(self, summary: PollSummary, project_root: str) -> None:
        planning = self._planning
        for job_id, spec_id in list(self.zero_state_jobs.items()):
            result = planning._bot.poll(job_id)
            if result is None:
                continue
            del self.zero_state_jobs[job_id]
            force_name = job_id in self.zero_state_force_name
            self.zero_state_force_name.discard(job_id)
            original_input = self.zero_state_refine_end_state.pop(job_id, None)
            summary.changed = True
            summary.turns_recorded += 1
            try:
                spec = planning.library.find_spec(spec_id)
            except EntityNotFoundUsageError:
                continue
            if result.success and result.facts:
                if (
                    result.end_state
                    and original_input is not None
                    and spec.end_state == original_input
                ):
                    spec.apply_generated_end_state(result.end_state)
                spec.complete_zero_state(list(result.facts))
                if spec.id not in planning._pending_spec_briefs and (
                    result.scout_summary.strip() or result.scout_files
                ):
                    brief_text = result.scout_summary.strip() or '\n'.join(
                        f'- {fact}' for fact in result.facts
                    )
                    planning._pending_spec_briefs[spec.id] = TaskBrief(
                        summary=brief_text,
                        file_stamps=tuple(result.scout_files),
                        suggested_tests=tuple(result.scout_tests),
                    )
                if result.spec_name:
                    spec.apply_generated_name(result.spec_name, force=force_name)
                added_questions = 0
                for draft in result.questions:
                    before = len(spec.questions)
                    spec.add_question(draft.question, context=draft.context, options=draft.options)
                    if len(spec.questions) > before:
                        added_questions += 1
                summary.events.append(
                    FeedbackEvent.DEVIATION if added_questions > 0 else FeedbackEvent.COMPLETE
                )
                if added_questions > 0:
                    planning._reconcile_spec_attention(spec)
                    question_count = spec.unanswered_question_count
                    summary.notifications.append(
                        Notification(
                            kind=NotificationKind.QUESTIONS_READY,
                            title='Questions Ready',
                            body=(
                                f'{question_count} clarifying question'
                                f"{'s' if question_count != 1 else ''} waiting on '{spec.title}'"
                            ),
                        )
                    )
                    q_key = planning._hint_lookup('spec_questions')
                    q_suffix = f' — press {q_key}' if q_key else ''
                    summary.notice = (
                        f'Zero state ready ({len(spec.zero_state)} facts · '
                        f'{question_count} question{"s" if question_count != 1 else ""}{q_suffix})'
                    )
                    planning._log_console(
                        ConsoleEntryKind.BOT,
                        'Questions',
                        f'Raised {added_questions} clarifying question'
                        f"{'s' if added_questions != 1 else ''} for '{spec.title}'",
                    )
                else:
                    added_criteria = 0
                    if not spec.criteria and not spec.has_unanswered_questions and result.criteria:
                        seen_criteria: set[str] = set()
                        for criterion_text in result.criteria:
                            cleaned_criterion = criterion_text.strip()
                            key = cleaned_criterion.casefold()
                            if cleaned_criterion and key not in seen_criteria:
                                spec.add_criterion(cleaned_criterion)
                                seen_criteria.add(key)
                                added_criteria += 1
                    criteria_suggested = False
                    if (
                        added_criteria == 0
                        and spec.can_suggest_criteria
                        and not spec.criteria
                        and not spec.has_unanswered_questions
                    ):
                        criteria_suggested = (
                            planning._start_suggest_criteria_job(spec, project_root) is not None
                        )
                    ready_for_approval = False
                    if not criteria_suggested:
                        ready_for_approval = planning._mark_spec_ready_for_approval(spec)
                    if added_criteria > 0 and ready_for_approval:
                        summary.notice = (
                            f'Zero state ready ({len(spec.zero_state)} facts · '
                            f'{added_criteria} criteria) — click Approve to start'
                        )
                    elif added_criteria > 0:
                        summary.notice = (
                            f'Zero state ready ({len(spec.zero_state)} facts · '
                            f'{added_criteria} criteria)'
                        )
                    elif criteria_suggested:
                        summary.notice = (
                            f'Zero state ready ({len(spec.zero_state)} facts)'
                            ' — suggesting completion criteria...'
                        )
                    elif ready_for_approval:
                        summary.notice = f'Zero state ready ({len(spec.zero_state)} facts) — click Approve to start'
                    else:
                        summary.notice = f'Zero state ready ({len(spec.zero_state)} facts)'
                planning._log_console(
                    ConsoleEntryKind.BOT,
                    'Zero State',
                    f"Ready for '{spec.title}' ({len(spec.zero_state)} facts)",
                )
                if spec.can_revise and not spec.is_quick and not spec.archived:
                    planning.maybe_start_spec_tensions(spec, project_root)
            else:
                spec.zero_state_working = False
                summary.events.append(FeedbackEvent.ERROR)
                error_text = result.error or 'Failed to gather zero state'
                summary.notice = error_text
                planning._log_console(ConsoleEntryKind.ERROR, 'Zero State', error_text)

    def poll_question_jobs(self, summary: PollSummary, project_root: str) -> None:
        planning = self._planning
        for job_id, spec_id in list(self.question_jobs.items()):
            result = planning._bot.poll(job_id)
            if result is None:
                continue
            del self.question_jobs[job_id]
            is_followup = job_id in self.followup_question_jobs
            self.followup_question_jobs.discard(job_id)
            summary.changed = True
            summary.turns_recorded += 1
            try:
                spec = planning.library.find_spec(spec_id)
            except EntityNotFoundUsageError:
                continue
            spec.asking_questions = False
            if result.success:
                added = 0
                for draft in result.questions:
                    before = len(spec.questions)
                    spec.add_question(draft.question, context=draft.context, options=draft.options)
                    if len(spec.questions) > before:
                        added += 1
                if added > 0:
                    planning._reconcile_spec_attention(spec)
                    summary.events.append(FeedbackEvent.DEVIATION)
                    kind_label = 'follow-up' if is_followup else 'clarifying'
                    summary.notifications.append(
                        Notification(
                            kind=NotificationKind.QUESTIONS_READY,
                            title='Questions Ready',
                            body=(
                                f'{added} {kind_label} question{"s" if added != 1 else ""} '
                                f"waiting on '{spec.title}'"
                            ),
                        )
                    )
                    q_key = planning._hint_lookup('spec_questions')
                    q_suffix = f' — press {q_key} to answer' if q_key else ''
                    summary.notice = (
                        f'{added} {kind_label} question{"s" if added != 1 else ""} '
                        f'{"raised" if is_followup else "added"}{q_suffix}'
                    )
                    planning._log_console(
                        ConsoleEntryKind.BOT,
                        'Questions',
                        f"Added {added} {kind_label} question{'s' if added != 1 else ''} for '{spec.title}'",
                    )
                elif is_followup and not spec.has_unanswered_questions and not spec.archived:
                    quick_activated, criteria_suggested, ready_for_approval = (
                        planning._finalize_answered_spec(spec, project_root)
                    )
                    summary.events.append(FeedbackEvent.COMPLETE)
                    if quick_activated:
                        summary.notice = f"Answers clear — quick spec '{spec.title}' auto-approved"
                    elif criteria_suggested:
                        summary.notice = 'Answers clear — suggesting completion criteria...'
                    elif ready_for_approval:
                        summary.notice = (
                            f"Spec '{spec.title}' ready — review criteria and click Approve"
                        )
                    else:
                        summary.notice = 'All spec questions answered'
                    planning._log_console(
                        ConsoleEntryKind.BOT,
                        'Questions',
                        f"Answers clear for '{spec.title}' — no follow-up questions",
                    )
                else:
                    summary.events.append(FeedbackEvent.COMPLETE)
                    summary.notice = 'Spec looks clear — no new questions'
                    planning._log_console(
                        ConsoleEntryKind.BOT,
                        'Questions',
                        f"No remaining ambiguities found for '{spec.title}'",
                    )
            else:
                summary.events.append(FeedbackEvent.ERROR)
                error_text = result.error or 'Failed to generate clarifying questions'
                planning._log_console(ConsoleEntryKind.ERROR, 'Questions', error_text)
                if is_followup and not spec.has_unanswered_questions and not spec.archived:
                    planning._finalize_answered_spec(spec, project_root)
                    summary.notice = f'{error_text} — continuing with recorded answers'
                else:
                    summary.notice = error_text

    def poll_tension_jobs(self, summary: PollSummary) -> None:
        planning = self._planning
        for job_id, spec_id in list(self.tension_jobs.items()):
            result = planning._bot.poll(job_id)
            if result is None:
                continue
            del self.tension_jobs[job_id]
            summary.changed = True
            summary.turns_recorded += 1
            try:
                spec = planning.library.find_spec(spec_id)
            except EntityNotFoundUsageError:
                continue
            spec.checking_tensions = False
            if result.success and result.tensions:
                added = 0
                for draft in result.tensions:
                    before = len(spec.tensions)
                    spec.add_tension(
                        kind=draft.kind,
                        claim=draft.claim,
                        evidence=draft.evidence,
                        proposed_end_state=draft.proposed_end_state,
                        proposed_criteria=draft.proposed_criteria,
                    )
                    if len(spec.tensions) > before:
                        added += 1
                if added > 0:
                    summary.events.append(FeedbackEvent.SELECT)
                    if summary.notice is None:
                        summary.notice = (
                            f'{added} design tension{"s" if added != 1 else ""} '
                            f"surfaced on '{spec.title}'"
                        )
                    planning._log_console(
                        ConsoleEntryKind.BOT,
                        'Crucible',
                        f"Surfaced {added} design tension{'s' if added != 1 else ''} for '{spec.title}'",
                    )
            elif not result.success and result.error:
                planning._log_console(ConsoleEntryKind.ERROR, 'Crucible', result.error)

    def poll_criteria_suggest_jobs(self, summary: PollSummary) -> None:
        planning = self._planning
        for job_id, spec_id in list(self.criteria_suggest_jobs.items()):
            result = planning._bot.poll(job_id)
            if result is None:
                continue
            del self.criteria_suggest_jobs[job_id]
            summary.changed = True
            summary.turns_recorded += 1
            try:
                spec = planning.library.find_spec(spec_id)
            except EntityNotFoundUsageError:
                continue
            spec.suggesting_criteria = False
            if result.success and result.criteria:
                existing_lower = {item.strip().casefold() for item in spec.criteria}
                added = 0
                for criterion in result.criteria:
                    cleaned = criterion.strip()
                    if cleaned and cleaned.casefold() not in existing_lower:
                        spec.add_criterion(cleaned)
                        existing_lower.add(cleaned.casefold())
                        added += 1
                if added > 0:
                    ready_for_approval = planning._mark_spec_ready_for_approval(spec)
                    summary.events.append(FeedbackEvent.COMPLETE)
                    if ready_for_approval:
                        summary.notice = (
                            f'Suggested {added} completion criteri'
                            f'{"on" if added == 1 else "a"} — review and click Approve to start'
                        )
                    else:
                        summary.notice = (
                            f'Suggested {added} completion criteri{"on" if added == 1 else "a"}'
                        )
                    planning._log_console(
                        ConsoleEntryKind.BOT,
                        'Criteria',
                        f'Suggested {added} completion criteri'
                        f"{'on' if added == 1 else 'a'} for '{spec.title}'",
                    )
            elif not result.success and result.error:
                planning._log_console(ConsoleEntryKind.ERROR, 'Criteria', result.error)

    def poll_plans_gen_jobs(self, summary: PollSummary, project_root: str) -> None:
        planning = self._planning
        for job_id, spec_id in list(self.plans_gen_jobs.items()):
            result = planning._bot.poll(job_id)
            if result is None:
                continue
            del self.plans_gen_jobs[job_id]
            summary.changed = True
            summary.turns_recorded += 1
            try:
                spec = planning.library.find_spec(spec_id)
            except EntityNotFoundUsageError:
                continue
            spec.generating_plans = False
            should_auto_run = planning._consume_auto_run_spec(spec.id)
            if result.success and result.plans:
                planning._apply_generated_plans(spec, result)
                summary.events.append(FeedbackEvent.COMPLETE)
                if should_auto_run and not spec.archived:
                    started = planning._start_next_incomplete_plan(spec, project_root)
                    if started > 0:
                        summary.notice = (
                            f'Generated {len(result.plans)} plan(s) — starting execution'
                        )
                    else:
                        summary.notice = f'Generated {len(result.plans)} plan(s) and tasks'
                else:
                    summary.notice = f'Generated {len(result.plans)} plan(s) and tasks'
                planning._log_console(
                    ConsoleEntryKind.BOT,
                    'Planner',
                    f"Generated {len(result.plans)} plan(s) for '{spec.title}'",
                )
            elif result.success and result.already_complete:
                validation_job = planning.start_criteria_validation(
                    spec, project_root, allow_empty_plans=True
                )
                summary.events.append(FeedbackEvent.COMPLETE)
                if validation_job is not None:
                    summary.notice = f"'{spec.title}' looks already satisfied — validating completion criteria..."
                    planning._log_console(
                        ConsoleEntryKind.BOT,
                        'Planner',
                        f"No new plans needed for '{spec.title}' — handed off to Criteria Validator",
                    )
                else:
                    summary.notice = f"No additional plans needed for '{spec.title}'"
                    planning._log_console(
                        ConsoleEntryKind.BOT, 'Planner', f"No new plans needed for '{spec.title}'"
                    )
            else:
                if should_auto_run or (
                    spec.status == WorkStatus.APPROVED and not spec.active_plans
                ):
                    spec.status = WorkStatus.REVIEWING if spec.is_valid else WorkStatus.PLANNING
                    spec.timing.pause()
                summary.events.append(FeedbackEvent.ERROR)
                error_text = result.error or 'Failed to generate plans'
                summary.notice = error_text
                planning._log_console(ConsoleEntryKind.ERROR, 'Planner', error_text)

    def poll_tasks_gen_jobs(self, summary: PollSummary) -> None:
        planning = self._planning
        for job_id, (spec_id, plan_id) in list(self.tasks_gen_jobs.items()):
            result = planning._bot.poll(job_id)
            if result is None:
                continue
            del self.tasks_gen_jobs[job_id]
            summary.changed = True
            summary.turns_recorded += 1
            try:
                spec = planning.library.find_spec(spec_id)
                plan = spec.find_plan(plan_id)
            except EntityNotFoundUsageError:
                continue
            plan.generating_tasks = False
            if result.success and result.tasks:
                for instructions in result.tasks:
                    if instructions.strip():
                        plan.add_task(instructions)
                summary.events.append(FeedbackEvent.COMPLETE)
                summary.notice = f'Generated {len(result.tasks)} task(s) for {plan.name}'
                planning._log_console(
                    ConsoleEntryKind.BOT,
                    'Planner',
                    f"Generated {len(result.tasks)} task(s) for '{plan.name}'",
                    plan_id=plan.id,
                )
            else:
                summary.events.append(FeedbackEvent.ERROR)
                error_text = result.error or 'Failed to generate tasks'
                summary.notice = error_text
                planning._log_console(
                    ConsoleEntryKind.ERROR, 'Planner', error_text, plan_id=plan.id
                )

    def poll_deviation_fix_jobs(self, summary: PollSummary, project_root: str = '') -> None:
        planning = self._planning
        for job_id, (spec_id, plan_id, task_id, _deviation_id) in list(
            self.deviation_fix_jobs.items()
        ):
            result = planning._bot.poll(job_id)
            if result is None:
                continue
            del self.deviation_fix_jobs[job_id]
            summary.changed = True
            summary.turns_recorded += 1
            try:
                spec = planning.library.find_spec(spec_id)
            except EntityNotFoundUsageError:
                continue
            if result.success and result.plans:
                created_plans: list[Plan] = []
                for draft in result.plans:
                    new_plan = spec.add_plan(draft.name, draft.planned_state)
                    for instructions in draft.tasks:
                        if instructions.strip():
                            new_plan.add_task(instructions)
                    created_plans.append(new_plan)
                if created_plans:
                    spec.selected_plan_id = created_plans[0].id
                    started = (
                        planning.run_plan(project_root, created_plans[0].id)
                        if not spec.archived and project_root
                        else 0
                    )
                    summary.events.append(FeedbackEvent.CREATE)
                    if started > 0:
                        summary.notice = f"Created & running fix plan '{created_plans[0].name}' in '{spec.title}'"
                    else:
                        if not any(
                            plan.status == WorkStatus.IN_PROGRESS for plan in spec.active_plans
                        ):
                            spec.status = WorkStatus.REVIEWING
                        summary.notice = (
                            f"Created fix plan '{created_plans[0].name}' in '{spec.title}'"
                        )
                    planning._log_console(
                        ConsoleEntryKind.BOT,
                        'Planner',
                        f"Created deviation fix plan '{created_plans[0].name}' in '{spec.title}'",
                        plan_id=created_plans[0].id,
                        task_id=task_id,
                    )
            else:
                error_text = result.error or 'Nothing to fix for this deviation'
                summary.events.append(FeedbackEvent.ERROR)
                summary.notifications.append(
                    Notification(
                        kind=NotificationKind.ERROR, title='Deviation Fix Error', body=error_text
                    )
                )
                summary.notice = error_text
                planning._log_console(
                    ConsoleEntryKind.ERROR, 'Planner', error_text, plan_id=plan_id, task_id=task_id
                )
