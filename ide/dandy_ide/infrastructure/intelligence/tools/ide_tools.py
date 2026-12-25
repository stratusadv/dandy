from typing import Any

from dandy.domain.tool.tool import BaseTool
from dandy_ide.domain.agent import DiscoverWorkspaceAction

VALID_IDE_ACTIONS: frozenset[str] = frozenset(
    {
        'validate_criteria',
        'generate_plans',
        'answer_question',
        'acknowledge_deviation',
        'approve_plan',
        'cancel_approval',
        'halt_agent',
        'resume_plan',
        'promote_spec',
        'demote_spec',
        'archive_spec',
        'unarchive_spec',
        'navigate',
    }
)


# Dynamic seam: ide_snapshot is a JSON-serializable state snapshot dict passed from the IDE thread.
def _find_spec_in_snapshot(snapshot: dict[str, Any], raw_ref: str) -> dict[str, Any] | None:
    specs: list[dict[str, Any]] = list(snapshot.get('specs') or ())
    if not specs:
        return None
    cleaned = str(raw_ref or '').strip()
    if not cleaned:
        selected_id = str((snapshot.get('workspace') or {}).get('selected_spec_id') or '')
        if selected_id:
            for spec in specs:
                if spec.get('id') == selected_id:
                    return spec
        for spec in specs:
            if not spec.get('archived'):
                return spec
        return specs[0]
    for spec in specs:
        if spec.get('id') == cleaned:
            return spec
    lowered = cleaned.casefold()
    for spec in specs:
        if (
            str(spec.get('title') or '').casefold() == lowered
            or str(spec.get('name') or '').casefold() == lowered
        ):
            return spec
    for spec in specs:
        if (
            lowered in str(spec.get('title') or '').casefold()
            or lowered in str(spec.get('end_state') or '').casefold()
        ):
            return spec
    return None


def _find_plan_in_snapshot(
    snapshot: dict[str, Any], raw_ref: str
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    specs: list[dict[str, Any]] = list(snapshot.get('specs') or ())
    cleaned = str(raw_ref or '').strip()
    if not cleaned:
        selected_plan_id = str((snapshot.get('workspace') or {}).get('selected_plan_id') or '')
        if selected_plan_id:
            for spec in specs:
                for plan in spec.get('plans') or ():
                    if plan.get('id') == selected_plan_id:
                        return spec, plan
        selected_spec = _find_spec_in_snapshot(snapshot, '')
        if selected_spec is not None:
            plans = list(selected_spec.get('plans') or ())
            if plans:
                return selected_spec, plans[0]
        return None
    for spec in specs:
        for plan in spec.get('plans') or ():
            if plan.get('id') == cleaned:
                return spec, plan
    lowered = cleaned.casefold()
    for spec in specs:
        for plan in spec.get('plans') or ():
            if str(plan.get('name') or '').casefold() == lowered:
                return spec, plan
    for spec in specs:
        for plan in spec.get('plans') or ():
            if lowered in str(plan.get('name') or '').casefold():
                return spec, plan
    return None


def _format_spec_detail(spec: dict[str, Any]) -> str:
    lines: list[str] = [
        f'Spec: {spec.get("title", "Untitled")} (id={spec.get("id")}, link: ide://spec/{spec.get("id")})',
        f'Kind: {spec.get("kind", "full")} | Status: {spec.get("status_label", spec.get("status"))}'
        + (' | ARCHIVED' if spec.get('archived') else '')
        + (' | SELECTED' if spec.get('selected') else ''),
    ]
    flags: list[str] = []
    if spec.get('classifying'):
        flags.append('classifying')
    if spec.get('zero_state_working'):
        flags.append('gathering_zero_state')
    if spec.get('asking_questions'):
        flags.append('asking_questions')
    if spec.get('suggesting_criteria'):
        flags.append('suggesting_criteria')
    if spec.get('generating_plans'):
        flags.append('generating_plans')
    if spec.get('validating_criteria'):
        flags.append('validating_criteria')
    if spec.get('can_validate_criteria'):
        flags.append('ready_to_validate')
    if flags:
        lines.append(f'Flags: {", ".join(flags)}')

    lines.append(f'\nEnd State:\n{spec.get("end_state", "")}')

    context = str(spec.get('context') or '').strip()
    if context:
        lines.append(f'\nDiscovery Context:\n{context}')

    zero_state = list(spec.get('zero_state') or ())
    if zero_state:
        lines.append('\nZero State:')
        lines.extend(f'- {fact}' for fact in zero_state)
    elif spec.get('kind') != 'quick':
        lines.append('\nZero State: (pending)')

    criteria = list(spec.get('criteria') or ())
    if criteria:
        verified = sum(1 for item in criteria if item.get('validated'))
        lines.append(f'\nCriteria ({verified}/{len(criteria)} validated):')
        for item in criteria:
            mark = 'x' if item.get('validated') else ' '
            lines.append(f'- [{mark}] ({item.get("index")}) {item.get("text")}')

    questions = list(spec.get('questions') or ())
    if questions:
        lines.append(f'\nQuestions ({len(questions)}):')
        for q in questions:
            q_state = f'Answered: {q.get("answer")}' if q.get('answered') else 'UNANSWERED'
            lines.append(f'- [id={q.get("id")}] {q.get("question")} — {q_state}')
            if q.get('options') and not q.get('answered'):
                lines.append(f'  Options: {", ".join(q.get("options"))}')

    plans = list(spec.get('plans') or ())
    lines.append(f'\nPlans ({len(plans)}):')
    if not plans:
        lines.append('- None')
    for plan in plans:
        arch = ' [ARCHIVED]' if plan.get('archived') else ''
        verifying = ' [VERIFYING]' if plan.get('verifying') else ''
        dev_count = int(plan.get('unacknowledged_deviation_count') or 0)
        dev_note = f', {dev_count} unack dev' if dev_count else ''
        lines.append(
            f'- {plan.get("name")} (id={plan.get("id")}, link: ide://plan/{plan.get("id")}){arch}{verifying}: '
            f'{plan.get("status_label")} — {plan.get("completed_task_count")}/{plan.get("active_task_count")} tasks{dev_note}'
        )
    return '\n'.join(lines)


def _format_plan_detail(spec: dict[str, Any], plan: dict[str, Any]) -> str:
    lines: list[str] = [
        f'Plan: {plan.get("name")} (id={plan.get("id")}, link: ide://plan/{plan.get("id")})',
        f'Spec: {spec.get("title")} (id={spec.get("id")}, link: ide://spec/{spec.get("id")})',
        f'Status: {plan.get("status_label")}'
        + (' | VERIFYING' if plan.get('verifying') else '')
        + (' | ARCHIVED' if plan.get('archived') else '')
        + (
            f' | Auto-starting in {plan.get("approval_countdown")}s'
            if float(plan.get('approval_countdown') or 0.0) > 0.0
            else ''
        ),
    ]
    if plan.get('checkpoint_sha'):
        lines.append(f'Checkpoint SHA: {str(plan.get("checkpoint_sha"))[:12]}')
    if plan.get('sentinel_summary'):
        lines.append(f'Sentinel: {plan.get("sentinel_summary")}')

    lines.append(f'\nPlanned State:\n{plan.get("planned_state", "")}')

    steering = list(plan.get('steering_notes') or ())
    if steering:
        lines.append('\nSteering Guidance:')
        lines.extend(f'- {note}' for note in steering)

    tasks = list(plan.get('tasks') or ())
    lines.append(f'\nTasks ({len(tasks)}):')
    if not tasks:
        lines.append('- None')
    for idx, task in enumerate(tasks, start=1):
        arch = ' [ARCHIVED]' if task.get('archived') else ''
        lines.append(
            f'{idx}. [{task.get("status_label")}]{arch} (id={task.get("id")}, link: ide://task/{task.get("id")}) '
            f'{task.get("instructions")}'
        )
        output = str(task.get('output') or '').strip()
        if output:
            preview = output.replace('\n', ' | ')[:260]
            lines.append(f'   Output: {preview}')
        for dev in task.get('deviations') or ():
            ack = 'ack' if dev.get('acknowledged') else 'UNACK'
            lines.append(
                f'   Deviation [{ack}] (id={dev.get("id")}, link: ide://deviation/{dev.get("id")}): {dev.get("summary")}'
            )
    return '\n'.join(lines)


def build_ide_inspection_tools(ide_snapshot: dict[str, Any] | None) -> list[type]:
    snapshot = ide_snapshot if isinstance(ide_snapshot, dict) else {}

    class GetIdeStatusTool(BaseTool):
        name = 'get_ide_status'
        description = (
            'Inspect live Dandy IDE workspace state: active panel, open file, git branch '
            'and changed files, active coding agent task & queue, pending questions or '
            'deviations across all specs, and recent Agent Console log entries.'
        )
        action_label = 'Inspecting IDE Status'
        can_mutate_state = False
        can_affect_system = False

        def action_output(self, **kwargs: object) -> str:  # noqa: ARG002
            return 'Workspace & Console'

        def handle(self, console_limit: int = 25) -> str:
            if not snapshot:
                return 'IDE workspace snapshot is unavailable.'
            project = snapshot.get('project') or {}
            ws = snapshot.get('workspace') or {}
            lines: list[str] = [
                f'Project: {project.get("name", "")} ({project.get("root", "")})',
                f'Active panel: {ws.get("active_panel", "")} | Explorer mode: {ws.get("explorer_mode", "")}'
                + (f' | Open file: {ws.get("open_file")}' if ws.get('open_file') else ''),
            ]
            if project.get('is_git_repo'):
                lines.append(
                    f'Git: branch `{project.get("git_branch") or "detached"}` '
                    f'(↑{project.get("ahead", 0)} ↓{project.get("behind", 0)}), '
                    f'{project.get("dirty_change_count", 0)} uncommitted change(s)'
                )
                changed = list(project.get('changed_files') or ())
                if changed:
                    lines.append(
                        'Changed files: '
                        + ', '.join(f'{c.get("status")} {c.get("path")}' for c in changed[:20])
                        + (f' (+{len(changed) - 20} more)' if len(changed) > 20 else '')
                    )
            active_task = ws.get('active_task')
            if isinstance(active_task, dict):
                lines.append(
                    f'Active coding task: [{active_task.get("plan_name")}] {active_task.get("instructions")}'
                )
            else:
                lines.append('Active coding task: idle')
            lines.append(
                f'Queue: {ws.get("queued_task_count", 0)} queued task(s) | '
                f'Active workers: {ws.get("active_worker_count", 0)}'
            )
            lines.append(
                f'Specs: {ws.get("open_spec_count", 0)} open, '
                f'{ws.get("completed_spec_count", 0)} completed, '
                f'{ws.get("archived_spec_count", 0)} archived | '
                f'Pending questions: {ws.get("unanswered_question_count", 0)} | '
                f'Unacknowledged deviations: {ws.get("unacknowledged_deviation_count", 0)}'
            )
            console_entries = list(snapshot.get('console') or ())
            limit = max(0, min(int(console_limit or 0), 40))
            if limit and console_entries:
                lines.append(f'\nRecent Agent Console ({min(limit, len(console_entries))}):')
                lines.extend(
                    f'- [{entry.get("timestamp")}] ({entry.get("kind")}) '
                    f'{entry.get("source")}: {entry.get("message")}'
                    for entry in console_entries[-limit:]
                )
            return '\n'.join(lines)

    class ListSpecsTool(BaseTool):
        name = 'list_specs'
        description = (
            'List Specifications in the Dandy IDE with IDs, kind (quick/full), status, '
            'criteria progress, plan counts, pending questions, and unacknowledged deviations.'
        )
        action_label = 'Listing Specs'
        can_mutate_state = False
        can_affect_system = False

        def action_output(self, **kwargs: object) -> str:
            return 'All Specs' if kwargs.get('include_archived') else 'Active Specs'

        def handle(self, include_archived: bool = False) -> str:
            specs: list[dict[str, Any]] = list(snapshot.get('specs') or ())
            filtered = [spec for spec in specs if include_archived or not spec.get('archived')]
            if not filtered:
                return 'No specifications found.'
            lines: list[str] = []
            for spec in filtered:
                criteria = list(spec.get('criteria') or ())
                verified = sum(1 for item in criteria if item.get('validated'))
                active_plans = [p for p in (spec.get('plans') or ()) if not p.get('archived')]
                done_plans = sum(1 for p in active_plans if p.get('status') == 'complete')
                tags: list[str] = [str(spec.get('kind', 'full'))]
                if spec.get('selected'):
                    tags.append('selected')
                if spec.get('archived'):
                    tags.append('archived')
                if spec.get('validating_criteria'):
                    tags.append('validating')
                elif spec.get('can_validate_criteria'):
                    tags.append('ready-to-validate')
                q_count = int(spec.get('unanswered_question_count') or 0)
                if q_count:
                    tags.append(f'{q_count}Q')
                dev_count = int(spec.get('unacknowledged_deviation_count') or 0)
                if dev_count:
                    tags.append(f'{dev_count} dev')
                lines.append(
                    f'- {spec.get("title")} (id={spec.get("id")}, link: ide://spec/{spec.get("id")}) '
                    f'[{", ".join(tags)}] — {spec.get("status_label")} | '
                    f'Criteria {verified}/{len(criteria)} | Plans {done_plans}/{len(active_plans)}'
                )
            return '\n'.join(lines)

    class InspectSpecTool(BaseTool):
        name = 'inspect_spec'
        description = (
            'Review all information inside a Specification: end state, discovery context, '
            'zero state facts, every completion criterion (validated or outstanding), '
            'questions & answers, and all plans. Leave `spec_id` empty for the selected spec, '
            'or pass a spec ID or title substring.'
        )
        action_label = 'Inspecting Spec'
        can_mutate_state = False
        can_affect_system = False

        def action_output(self, **kwargs: object) -> str:
            ref = str(kwargs.get('spec_id') or '').strip()
            return ref[:48] or 'Selected Spec'

        def handle(self, spec_id: str = '') -> str:
            spec = _find_spec_in_snapshot(snapshot, spec_id)
            if spec is None:
                return (
                    f"No specification matched '{spec_id}'."
                    if spec_id
                    else 'No specification selected.'
                )
            return _format_spec_detail(spec)

    class InspectPlanTool(BaseTool):
        name = 'inspect_plan'
        description = (
            'Review all information inside a Plan: parent spec, planned state, status, '
            'checkpoint SHA, sentinel summary, steering notes, and every task with its '
            'instructions, status, output preview, and deviations. Leave `plan_id` empty '
            'for the selected plan, or pass a plan ID or name substring.'
        )
        action_label = 'Inspecting Plan'
        can_mutate_state = False
        can_affect_system = False

        def action_output(self, **kwargs: object) -> str:
            ref = str(kwargs.get('plan_id') or '').strip()
            return ref[:48] or 'Selected Plan'

        def handle(self, plan_id: str = '') -> str:
            found = _find_plan_in_snapshot(snapshot, plan_id)
            if found is None:
                return f"No plan matched '{plan_id}'." if plan_id else 'No plan selected.'
            return _format_plan_detail(found[0], found[1])

    return [GetIdeStatusTool, ListSpecsTool, InspectSpecTool, InspectPlanTool]


def build_ide_action_tools(
    action_sink: list[DiscoverWorkspaceAction], ide_snapshot: dict[str, Any] | None = None
) -> list[type]:
    snapshot = ide_snapshot if isinstance(ide_snapshot, dict) else {}

    class UpdateSpecTool(BaseTool):
        name = 'update_spec'
        description = (
            'Modify an existing Dandy IDE Specification when explicitly asked by the user. '
            'Can rename (`name`), revise `end_state` (before plans exist), update Discovery '
            '`context`, add completion criteria (`add_criteria`), remove criteria by 0-based '
            'index (`remove_criteria_indices`), or convert a Quick spec to Full (`convert_to_full`).'
        )
        action_label = 'Updating Spec'
        can_mutate_state = False
        can_affect_system = False

        def action_output(self, **kwargs: object) -> str:
            return str(kwargs.get('name') or kwargs.get('spec_id') or 'Selected Spec')[:48]

        def handle(
            self,
            spec_id: str = '',
            name: str = '',
            end_state: str = '',
            context: str = '',
            add_criteria: list[str] | None = None,
            remove_criteria_indices: list[int] | None = None,
            convert_to_full: bool = False,
        ) -> str:
            resolved_id = str(spec_id or '').strip()
            if snapshot:
                matched = _find_spec_in_snapshot(snapshot, resolved_id)
                if matched is None:
                    return f"Error: no specification matched '{resolved_id}'."
                resolved_id = str(matched.get('id') or resolved_id)
                label = str(matched.get('title') or resolved_id)
            else:
                label = resolved_id or 'selected spec'
            cleaned_add = tuple(
                str(c).strip()
                for c in (add_criteria or [])
                if isinstance(c, str) and str(c).strip()
            )
            cleaned_remove = tuple(
                int(i)
                for i in (remove_criteria_indices or [])
                if isinstance(i, int) and not isinstance(i, bool) and i >= 0
            )
            if not any(
                (
                    str(name or '').strip(),
                    str(end_state or '').strip(),
                    str(context or '').strip(),
                    cleaned_add,
                    cleaned_remove,
                    bool(convert_to_full),
                )
            ):
                return 'Error: specify at least one field to update on the specification.'
            action_sink.append(
                DiscoverWorkspaceAction(
                    action='update_spec',
                    spec_id=resolved_id,
                    name=str(name or '').strip(),
                    end_state=str(end_state or '').strip(),
                    context=str(context or '').strip(),
                    add_criteria=cleaned_add,
                    remove_criteria_indices=cleaned_remove,
                    convert_to_full=bool(convert_to_full),
                )
            )
            return f"Queued update for Specification '{label}' (id={resolved_id})."

    class ManagePlanTool(BaseTool):
        name = 'manage_plan'
        description = (
            'Modify an existing Dandy IDE Plan when explicitly asked by the user. '
            "Use `operation='update'` (default) to rename, update `planned_state`, append "
            '`add_tasks`, or send live `steer_note` guidance; or set `operation` to '
            "'promote', 'demote', 'archive', or 'unarchive'."
        )
        action_label = 'Updating Plan'
        can_mutate_state = False
        can_affect_system = False

        def action_output(self, **kwargs: object) -> str:
            op = str(kwargs.get('operation') or 'update')
            ref = str(kwargs.get('plan_id') or 'Selected Plan')
            return f'{op}: {ref}'[:48]

        def handle(
            self,
            plan_id: str = '',
            operation: str = 'update',
            name: str = '',
            planned_state: str = '',
            add_tasks: list[str] | None = None,
            steer_note: str = '',
        ) -> str:
            op = str(operation or 'update').strip().lower()
            if op not in ('update', 'promote', 'demote', 'archive', 'unarchive'):
                return (
                    f"Error: unsupported operation '{op}'. Expected one of: "
                    'update, promote, demote, archive, unarchive.'
                )
            resolved_id = str(plan_id or '').strip()
            if snapshot:
                matched = _find_plan_in_snapshot(snapshot, resolved_id)
                if matched is None:
                    return f"Error: no plan matched '{resolved_id}'."
                resolved_id = str(matched[1].get('id') or resolved_id)
                label = str(matched[1].get('name') or resolved_id)
            else:
                label = resolved_id or 'selected plan'
            cleaned_tasks = tuple(
                str(t).strip() for t in (add_tasks or []) if isinstance(t, str) and str(t).strip()
            )
            if op == 'update' and not any(
                (
                    str(name or '').strip(),
                    str(planned_state or '').strip(),
                    cleaned_tasks,
                    str(steer_note or '').strip(),
                )
            ):
                return 'Error: provide name, planned_state, add_tasks, or steer_note for update.'
            action_sink.append(
                DiscoverWorkspaceAction(
                    action='manage_plan',
                    plan_id=resolved_id,
                    operation=op,
                    name=str(name or '').strip(),
                    planned_state=str(planned_state or '').strip(),
                    add_tasks=cleaned_tasks,
                    steer_note=str(steer_note or '').strip(),
                )
            )
            return f"Queued '{op}' for Plan '{label}' (id={resolved_id})."

    class TriggerIdeActionTool(BaseTool):
        name = 'trigger_ide_action'
        description = (
            'Trigger a Dandy IDE workflow action when explicitly asked by the user. '
            "Supported `action` values: 'validate_criteria', 'generate_plans', "
            "'answer_question' (needs question_id + answer), 'acknowledge_deviation' "
            "(pass deviation_id or plan_id), 'approve_plan', 'cancel_approval', "
            "'halt_agent', 'resume_plan', 'promote_spec', 'demote_spec', 'archive_spec', "
            "'unarchive_spec', or 'navigate' (spec_id, plan_id, or file_path + optional line)."
        )
        action_label = 'IDE Action'
        can_mutate_state = False
        can_affect_system = False

        def action_output(self, **kwargs: object) -> str:
            return str(kwargs.get('action') or 'action')[:48]

        def handle(
            self,
            action: str,
            spec_id: str = '',
            plan_id: str = '',
            question_id: str = '',
            deviation_id: str = '',
            answer: str = '',
            file_path: str = '',
            line: int | None = None,
        ) -> str:
            normalized = str(action or '').strip().lower()
            if normalized not in VALID_IDE_ACTIONS:
                return f"Error: unsupported action '{normalized}'. Valid actions: " + ', '.join(
                    sorted(VALID_IDE_ACTIONS)
                )
            resolved_spec_id = str(spec_id or '').strip()
            resolved_plan_id = str(plan_id or '').strip()
            if snapshot:
                if resolved_spec_id:
                    matched_spec = _find_spec_in_snapshot(snapshot, resolved_spec_id)
                    if matched_spec is None:
                        return f"Error: no specification matched '{resolved_spec_id}'."
                    resolved_spec_id = str(matched_spec.get('id') or resolved_spec_id)
                if resolved_plan_id:
                    matched_plan = _find_plan_in_snapshot(snapshot, resolved_plan_id)
                    if matched_plan is None:
                        return f"Error: no plan matched '{resolved_plan_id}'."
                    resolved_plan_id = str(matched_plan[1].get('id') or resolved_plan_id)

            if normalized == 'answer_question' and (
                not str(question_id or '').strip() or not str(answer or '').strip()
            ):
                return 'Error: answer_question requires both `question_id` and `answer`.'
            if normalized == 'acknowledge_deviation' and not (
                str(deviation_id or '').strip() or resolved_plan_id
            ):
                return 'Error: acknowledge_deviation requires `deviation_id` or `plan_id`.'
            if normalized == 'navigate' and not (
                resolved_spec_id or resolved_plan_id or str(file_path or '').strip()
            ):
                return 'Error: navigate requires `spec_id`, `plan_id`, or `file_path`.'

            action_sink.append(
                DiscoverWorkspaceAction(
                    action=normalized,
                    spec_id=resolved_spec_id,
                    plan_id=resolved_plan_id,
                    question_id=str(question_id or '').strip(),
                    deviation_id=str(deviation_id or '').strip(),
                    answer=str(answer or '').strip(),
                    file_path=str(file_path or '').strip(),
                    line=line if isinstance(line, int) and not isinstance(line, bool) else None,
                )
            )
            return f"Queued IDE action '{normalized}'."

    return [UpdateSpecTool, ManagePlanTool, TriggerIdeActionTool]
