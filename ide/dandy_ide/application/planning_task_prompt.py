from pathlib import Path

from dandy_ide.domain.planning.plan import Plan
from dandy_ide.domain.planning.specification import Specification
from dandy_ide.domain.planning.status import WorkStatus
from dandy_ide.domain.planning.task import Task, TaskBrief

_MAX_VALIDATOR_TASK_SUMMARY_CHARS = 360
_MAX_VALIDATOR_TASK_INSTRUCTION_CHARS = 120

_DEVIATION_RULE_LINE = (
    '- Emit `DEVIATION: <summary>` ONLY for unmet requirements, meaningful spec/UX/API '
    'departures, unresolvable same-line conflicts, missing external dependencies, or '
    'left-behind workarounds. Do NOT emit `DEVIATION:` for concurrent edits on unrelated '
    'files, already-done work, routine implementation adjustments, self-resolved retries, '
    'or unrelated test failures (mention those in normal prose instead).'
)


def format_scout_brief(brief: TaskBrief | None, project_root: str) -> str:
    if brief is None or not brief.summary.strip():
        return ''
    root = Path(project_root).resolve() if project_root else None
    stale_files: list[str] = []
    if root is not None:
        for relative_path, saved_mtime_ns, saved_size in brief.file_stamps:
            candidate = root / relative_path
            try:
                stat_result = candidate.stat()
            except OSError:
                stale_files.append(relative_path)
                continue
            if (
                int(stat_result.st_mtime_ns) != saved_mtime_ns
                or int(stat_result.st_size) != saved_size
            ):
                stale_files.append(relative_path)
    parts = ['Scout Briefing (Pre-Researched Read-Only Context):\n' + brief.summary.strip()]
    if brief.suggested_tests:
        parts.append(
            'Suggested targeted tests:\n'
            + '\n'.join(f'- {test_path}' for test_path in brief.suggested_tests)
        )
    if stale_files:
        parts.append(
            'Note — these scouted files changed during the prior task; re-read before editing:\n'
            + '\n'.join(f'- {path}' for path in stale_files)
        )
    return '\n\n'.join(parts)


def _execution_rules_block(*, is_final_plan_task: bool, warm_session: bool = False) -> str:
    if is_final_plan_task:
        verification_line = (
            '- Add or update tests covering the behavior you changed and run targeted tests '
            'for touched code. Sentinel runs plan-wide verification automatically once this '
            'plan finishes.'
        )
    else:
        verification_line = (
            '- Run targeted checks only if quick and directly relevant to this step (another '
            'task immediately follows in this plan, and Sentinel runs plan-wide verification '
            'once all plan tasks finish).'
        )
    lines = [
        'Full Spec execution rules:',
        (
            '- Keep changes clean and proportional to the Current Task Instructions, reusing '
            'files and discoveries already read in this session.'
        ),
        (
            '- Batch independent reads, multi-hunk `edit_file` calls (`edits=[...]`), and '
            'chained shell checks instead of single-line micro-edits across many turns.'
        ),
        (
            '- On docs-only tasks, verify with lightweight doc, link, or size checks rather '
            'than running unrelated code test suites, and never temporarily revert unrelated '
            'dirty files to debug background failures.'
        ),
        verification_line,
    ]
    if not warm_session:
        lines.append(_DEVIATION_RULE_LINE)
    return '\n'.join(lines)


def _build_quick_task_prompt(spec: Specification, plan: Plan, task: Task, project_root: str) -> str:
    sections = [
        f'Project directory: {project_root}\nOperate strictly inside this project directory.',
        f'Quick Spec: {spec.title}',
        f'Current Task Instructions:\n{task.instructions}',
    ]
    if spec.context.strip():
        sections.append(f'Discovery Context (Agreed Approach & Findings):\n{spec.context.strip()}')
    if spec.image_paths:
        image_lines = '\n'.join(f'- {path}' for path in spec.image_paths)
        sections.append(
            f'Attached Reference Images (inspect with `view_image` if needed):\n{image_lines}'
        )
    if spec.file_paths:
        file_lines = '\n'.join(f'- {path}' for path in spec.file_paths)
        sections.append(f'Attached Reference Files (read with file tools if needed):\n{file_lines}')
    brief_block = format_scout_brief(task.brief, project_root)
    if brief_block:
        sections.append(brief_block)
    if spec.decisions_summary:
        decision_lines = '\n'.join(
            f'- Q: {question}\n  A: {answer}' for question, answer in spec.decisions_summary
        )
        sections.append(f'Spec Decisions (User Clarifications):\n{decision_lines}')
    if plan.steering_notes:
        guidance_lines = '\n'.join(f'- {note}' for note in plan.steering_notes)
        sections.append(f'User Steering Guidance:\n{guidance_lines}')
    sections.append(
        'Quick Spec execution rules:\n'
        '- Make the smallest, most direct edit that satisfies the request. '
        'Do not refactor sibling modules, rename shared constants, or clean up unrelated code.\n'
        '- Keep research brief and batch tool calls: read target files together, apply edits '
        'cohesively (using `edit_file` `edits=[...]` when touching multiple spots in one file), '
        'and run 1–2 batched verification commands rather than checking one item per turn.\n'
        '- Run only the relevant test(s) covering the code you changed. '
        'Skip full-suite runs, ad-hoc `/tmp` probe scripts when existing tests cover the '
        'behavior, and extra repository-wide verification steps unless strictly necessary.\n'
        '- Never re-run or debug pre-existing failures in untouched test files — verify your '
        'own scope once and mention unrelated failures briefly in prose.\n'
        f'{_DEVIATION_RULE_LINE}'
    )
    return '\n\n'.join(sections)


def _upcoming_plan_tasks(plan: Plan, current_task_id: str) -> list[str]:
    upcoming: list[str] = []
    seen_current = False
    for sibling in plan.active_tasks:
        if sibling.id == current_task_id:
            seen_current = True
            continue
        if seen_current and sibling.status != WorkStatus.COMPLETE:
            upcoming.append(f'- [later] {sibling.instructions}')
    return upcoming


def _build_warm_delta_task_prompt(
    plan: Plan,
    task: Task,
    project_root: str,
    *,
    plan_changed_in_session: bool,
    is_final_plan_task: bool,
) -> str:
    sections: list[str] = []
    if plan_changed_in_session:
        sections.append(
            f'Next Plan in this Specification: {plan.name}\nPlanned State: {plan.planned_state}'
        )
    else:
        sections.append(f'Continuing Plan: {plan.name}')
    sections.append(f'Current Task Instructions:\n{task.instructions}')
    brief_block = format_scout_brief(task.brief, project_root)
    if brief_block:
        sections.append(brief_block)
    if plan.steering_notes:
        guidance_lines = '\n'.join(f'- {note}' for note in plan.steering_notes)
        sections.append(f'User Steering Guidance:\n{guidance_lines}')
    upcoming_lines = _upcoming_plan_tasks(plan, task.id)
    if upcoming_lines:
        sections.append(
            'Upcoming tasks in this Plan (do not implement these yet unless strictly required):\n'
            + '\n'.join(upcoming_lines)
        )
    sections.append(
        _execution_rules_block(is_final_plan_task=is_final_plan_task, warm_session=True)
    )
    return '\n\n'.join(sections)


def build_task_prompt(
    spec: Specification,
    plan: Plan,
    task: Task,
    project_root: str,
    *,
    warm_session: bool = False,
    plan_changed_in_session: bool = False,
    is_final_plan_task: bool = True,
) -> str:
    if spec.is_quick:
        return _build_quick_task_prompt(spec, plan, task, project_root)
    if warm_session:
        return _build_warm_delta_task_prompt(
            plan,
            task,
            project_root,
            plan_changed_in_session=plan_changed_in_session,
            is_final_plan_task=is_final_plan_task,
        )

    criteria_lines = '\n'.join(f'- {criterion}' for criterion in spec.criteria) or '- None'
    zero_state_lines = '\n'.join(f'- {fact}' for fact in spec.zero_state) or '- None'
    completed_lines: list[str] = []
    upcoming_lines: list[str] = []
    seen_current = False
    for sibling in plan.active_tasks:
        if sibling.id == task.id:
            seen_current = True
            continue
        if sibling.status == WorkStatus.COMPLETE:
            completed_lines.append(f'- [done] {sibling.instructions}')
            completed_lines.extend(
                f'  - DEVIATION: {deviation.summary}' for deviation in sibling.deviations
            )
        elif seen_current:
            upcoming_lines.append(f'- [later] {sibling.instructions}')

    prior_plan_lines: list[str] = []
    for sibling_plan in spec.active_plans:
        if sibling_plan.id == plan.id:
            break
        if sibling_plan.status == WorkStatus.COMPLETE:
            done_tasks = [
                sibling_task.instructions
                for sibling_task in sibling_plan.active_tasks
                if sibling_task.status == WorkStatus.COMPLETE
            ]
            task_summary = (
                '; '.join(done_tasks[:5])
                + (f' (+{len(done_tasks) - 5} more)' if len(done_tasks) > 5 else '')
                if done_tasks
                else sibling_plan.planned_state
            )
            prior_plan_lines.append(f'- {sibling_plan.name}: {task_summary}')

    sections = [
        f'Project directory: {project_root}\nOperate strictly inside this project directory.',
        f'Specification End State:\n{spec.end_state}',
    ]
    if spec.context.strip():
        sections.append(f'Discovery Context (Agreed Approach & Findings):\n{spec.context.strip()}')
    if spec.image_paths:
        image_lines = '\n'.join(f'- {path}' for path in spec.image_paths)
        sections.append(
            f'Attached Reference Images (inspect with `view_image` if needed):\n{image_lines}'
        )
    if spec.file_paths:
        file_lines = '\n'.join(f'- {path}' for path in spec.file_paths)
        sections.append(f'Attached Reference Files (read with file tools if needed):\n{file_lines}')
    sections.extend(
        [f'Acceptance Criteria:\n{criteria_lines}', f'Zero State Facts:\n{zero_state_lines}']
    )
    if spec.decisions_summary:
        decision_lines = '\n'.join(
            f'- Q: {question}\n  A: {answer}' for question, answer in spec.decisions_summary
        )
        sections.append(f'Spec Decisions (User Clarifications):\n{decision_lines}')
    if prior_plan_lines:
        sections.append(
            'Earlier Completed Plans in this Specification:\n' + '\n'.join(prior_plan_lines)
        )
    sections.append(f'Plan: {plan.name}\nPlanned State: {plan.planned_state}')
    if completed_lines:
        sections.append('Already completed in this Plan:\n' + '\n'.join(completed_lines))
    sections.append(f'Current Task Instructions:\n{task.instructions}')
    brief_block = format_scout_brief(task.brief, project_root)
    if brief_block:
        sections.append(brief_block)
    if plan.steering_notes:
        guidance_lines = '\n'.join(f'- {note}' for note in plan.steering_notes)
        sections.append(f'User Steering Guidance:\n{guidance_lines}')
    if upcoming_lines:
        sections.append(
            'Upcoming tasks in this Plan (do not implement these yet unless strictly required):\n'
            + '\n'.join(upcoming_lines)
        )
    sections.append(
        _execution_rules_block(is_final_plan_task=is_final_plan_task, warm_session=False)
    )
    return '\n\n'.join(sections)


def collect_validator_context(spec: Specification) -> tuple[list[str], list[str]]:
    """Collect compact completed task summaries and passing Sentinel results for Validator."""
    task_summaries: list[str] = []
    sentinel_summaries: list[str] = []
    for plan in spec.active_plans:
        if plan.sentinel_summary.strip():
            sentinel_summaries.append(f'{plan.name}: {plan.sentinel_summary.strip()}')
        for task in plan.active_tasks:
            if task.status != WorkStatus.COMPLETE:
                continue
            cleaned_output = ' '.join(task.output.split())
            if not cleaned_output:
                continue
            if len(cleaned_output) > _MAX_VALIDATOR_TASK_SUMMARY_CHARS:
                cleaned_output = cleaned_output[:_MAX_VALIDATOR_TASK_SUMMARY_CHARS].rstrip() + '…'
            short_instructions = ' '.join(task.instructions.split())
            if len(short_instructions) > _MAX_VALIDATOR_TASK_INSTRUCTION_CHARS:
                short_instructions = (
                    short_instructions[:_MAX_VALIDATOR_TASK_INSTRUCTION_CHARS].rstrip() + '…'
                )
            task_summaries.append(f'[{plan.name}] {short_instructions} -> {cleaned_output}')
    return task_summaries, sentinel_summaries


def extract_quick_spec_completion_summary(spec: Specification) -> str:
    """Return the latest completed task summary for a Quick Spec."""
    for plan in reversed(spec.active_plans):
        for task in reversed(plan.active_tasks):
            if task.status == WorkStatus.COMPLETE and task.output.strip():
                return task.output.strip()
    return ''
