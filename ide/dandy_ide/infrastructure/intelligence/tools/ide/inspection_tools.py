from collections.abc import Callable
import contextlib
from typing import Any

from dandy.domain.tool.tool import BaseTool
from dandy_ide.infrastructure.diagnostics.exporter import redact_debug_value
from dandy_ide.infrastructure.diagnostics.sink import get_diagnostic_sink

# Dynamic seam: ide_snapshot is a JSON-serializable state snapshot dict passed from the IDE thread.
TerminalReader = Callable[..., dict[str, Any]]


def find_spec_in_snapshot(snapshot: dict[str, Any], raw_ref: str) -> dict[str, Any] | None:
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


def find_plan_in_snapshot(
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
        selected_spec = find_spec_in_snapshot(snapshot, '')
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


def find_task_in_snapshot(
    snapshot: dict[str, Any], task_id: str
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]] | None:
    cleaned = str(task_id or '').strip()
    if not cleaned:
        return None
    for spec in list(snapshot.get('specs') or ()):
        for plan in list(spec.get('plans') or ()):
            for task in list(plan.get('tasks') or ()):
                if task.get('id') == cleaned:
                    return spec, plan, task
    return None


def _format_timing_line(timing: object) -> str:
    if not isinstance(timing, dict):
        return ''
    parts: list[str] = []
    if timing.get('active_duration'):
        parts.append(f'active {timing["active_duration"]}')
    if timing.get('wall_duration'):
        parts.append(f'wall {timing["wall_duration"]}')
    if timing.get('started'):
        parts.append(f'started {timing["started"]}')
    if timing.get('completed'):
        parts.append(f'completed {timing["completed"]}')
    elif timing.get('created') and not parts:
        parts.append(f'created {timing["created"]}')
    return ' | '.join(parts)


def _format_spec_detail(spec: dict[str, Any]) -> str:
    lines: list[str] = [
        f'Spec: {spec.get("title", "Untitled")} (id={spec.get("id")}, link: ide://spec/{spec.get("id")})',
        f'Kind: {spec.get("kind", "full")} | Status: {spec.get("status_label", spec.get("status"))}'
        + (' | ARCHIVED' if spec.get('archived') else '')
        + (' | SELECTED' if spec.get('selected') else ''),
    ]
    timing_line = _format_timing_line(spec.get('timing'))
    if timing_line:
        lines.append(f'Timing: {timing_line}')

    flags: list[str] = []
    for flag_key, label in (
        ('classifying', 'classifying'),
        ('zero_state_working', 'gathering_zero_state'),
        ('asking_questions', 'asking_questions'),
        ('suggesting_criteria', 'suggesting_criteria'),
        ('generating_plans', 'generating_plans'),
        ('validating_criteria', 'validating_criteria'),
        ('can_validate_criteria', 'ready_to_validate'),
    ):
        if spec.get(flag_key):
            flags.append(label)
    if flags:
        lines.append(f'Flags: {", ".join(flags)}')

    completion_summary = str(spec.get('completion_summary') or '').strip()
    if completion_summary:
        lines.append(f'\nCompletion Summary:\n{completion_summary}')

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
        p_timing = _format_timing_line(plan.get('timing'))
        timing_note = f' ({p_timing})' if p_timing else ''
        lines.append(
            f'- {plan.get("name")} (id={plan.get("id")}, link: ide://plan/{plan.get("id")}){arch}{verifying}: '
            f'{plan.get("status_label")} — {plan.get("completed_task_count")}/{plan.get("active_task_count")} tasks{dev_note}{timing_note}'
        )
    return '\n'.join(lines)


def _format_plan_detail(
    spec: dict[str, Any], plan: dict[str, Any], *, task_id: str = '', full_output: bool = False
) -> str:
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
    timing_line = _format_timing_line(plan.get('timing'))
    if timing_line:
        lines.append(f'Timing: {timing_line}')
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
    target_task_id = str(task_id or '').strip()
    if target_task_id:
        tasks = [task for task in tasks if task.get('id') == target_task_id]
        if not tasks:
            return f"No task matched '{target_task_id}' in plan '{plan.get('name')}'."

    lines.append(f'\nTasks ({len(tasks)}):')
    if not tasks:
        lines.append('- None')
    show_full = bool(full_output or target_task_id)
    for idx, task in enumerate(tasks, start=1):
        arch = ' [ARCHIVED]' if task.get('archived') else ''
        t_timing = _format_timing_line(task.get('timing'))
        timing_note = f' ({t_timing})' if t_timing else ''
        lines.append(
            f'{idx}. [{task.get("status_label")}]{arch} (id={task.get("id")}, link: ide://task/{task.get("id")}){timing_note} '
            f'{task.get("instructions")}'
        )
        output = str(task.get('output') or '').strip()
        if output:
            if show_full:
                lines.append(f'   Output:\n{output}')
            else:
                preview = output.replace('\n', ' | ')
                if len(preview) > 600:
                    preview = preview[:597] + '...'
                lines.append(f'   Output: {preview}')
        for dev in task.get('deviations') or ():
            ack = 'ack' if dev.get('acknowledged') else 'UNACK'
            lines.append(
                f'   Deviation [{ack}] (id={dev.get("id")}, link: ide://deviation/{dev.get("id")}): {dev.get("summary")}'
            )
    return '\n'.join(lines)


def _format_numbered_lines(content: str, *, max_lines: int) -> str:
    raw_lines = content.splitlines()
    clipped = raw_lines[:max_lines]
    numbered = [f'{line_no:4d} | {line_text}' for line_no, line_text in enumerate(clipped, start=1)]
    if len(raw_lines) > max_lines:
        numbered.append(f'... ({len(raw_lines) - max_lines} more lines omitted)')
    return '\n'.join(numbered)


def build_ide_inspection_tools(
    ide_snapshot: dict[str, Any] | None, *, terminal_reader: TerminalReader | None = None
) -> list[type]:
    snapshot = ide_snapshot if isinstance(ide_snapshot, dict) else {}

    class GetIdeStatusTool(BaseTool):
        name = 'get_ide_status'
        description = (
            'Inspect live Dandy IDE workspace state: active panel, open file & Quick Edit '
            'dirty state, git branch/operation/stashes/changed files, LLM connection & token '
            'usage, active coding agent task & queue, pending questions/deviations, recent '
            'errors, recent Agent Console entries, and terminal summary.'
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
            editor = snapshot.get('editor') or {}
            open_file = str(ws.get('open_file') or '')
            edit_tag = ''
            if editor.get('is_editing'):
                edit_tag = (
                    f' [QUICK EDIT DIRTY @ L{editor.get("cursor_line", 1)}]'
                    if editor.get('is_dirty')
                    else f' [QUICK EDIT @ L{editor.get("cursor_line", 1)}]'
                )
            lines: list[str] = [
                f'Project: {project.get("name", "")} ({project.get("root", "")})',
                f'Active panel: {ws.get("active_panel", "")} | Explorer mode: {ws.get("explorer_mode", "")}'
                + (f' | Open file: {open_file}{edit_tag}' if open_file else ''),
            ]
            if project.get('is_git_repo'):
                repo_state = project.get('repo_state') or {}
                extra_git: list[str] = []
                if repo_state.get('is_in_operation'):
                    extra_git.append(f'OP={repo_state.get("operation_label")}')
                if repo_state.get('is_detached'):
                    extra_git.append('DETACHED')
                stash_count = int(repo_state.get('stash_count') or 0)
                if stash_count:
                    extra_git.append(f'{stash_count} stash(es)')
                extra_suffix = f' [{", ".join(extra_git)}]' if extra_git else ''
                lines.append(
                    f'Git: branch `{project.get("git_branch") or "detached"}` '
                    f'(↑{project.get("ahead", 0)} ↓{project.get("behind", 0)}), '
                    f'{project.get("dirty_change_count", 0)} uncommitted change(s){extra_suffix}'
                )
                changed = list(project.get('changed_files') or ())
                if changed:
                    lines.append(
                        'Changed files: '
                        + ', '.join(f'{c.get("status")} {c.get("path")}' for c in changed[:20])
                        + (f' (+{len(changed) - 20} more)' if len(changed) > 20 else '')
                    )

            connection = ws.get('connection') or {}
            if connection:
                lines.append(
                    f'LLM: {connection.get("label") or connection.get("status", "unknown")} '
                    f'({connection.get("provider", "")} @ {connection.get("host", "")})'
                )

            metrics = ws.get('agent_metrics') or {}
            if metrics:
                total_turns = int(metrics.get('total_turns') or 0)
                in_tok = int(metrics.get('total_input_tokens') or 0)
                out_tok = int(metrics.get('total_output_tokens') or 0)
                if total_turns or in_tok or out_tok:
                    lines.append(
                        f'Agent metrics: {total_turns} turn(s), {in_tok:,} in / {out_tok:,} out tokens'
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

            error_records = [
                rec
                for rec in get_diagnostic_sink().snapshot()
                if rec.category == 'error' or rec.level.upper() in ('ERROR', 'CRITICAL')
            ]
            if error_records:
                lines.append(
                    f'Diagnostics: {len(error_records)} recent error(s) (use `get_ide_diagnostics` for details)'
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
            terminal_snap = snapshot.get('terminal')
            if isinstance(terminal_snap, dict):
                tab_count = int(terminal_snap.get('tab_count') or 0)
                lines.append(
                    f'\nTerminal: open={bool(terminal_snap.get("open"))} | '
                    f'{tab_count} tab(s) (use `read_terminal` for live output)'
                )
            just_recipes = list(snapshot.get('just_recipes') or ())
            if just_recipes:
                recipe_names = ', '.join(
                    str(item.get('name')) for item in just_recipes[:25] if item.get('name')
                )
                suffix = f' (+{len(just_recipes) - 25} more)' if len(just_recipes) > 25 else ''
                lines.append(
                    f'Justfile recipes ({len(just_recipes)}): {recipe_names}{suffix} '
                    '(use `run_just_command` to run in a new terminal tab)'
                )
            return '\n'.join(lines)

    class ListSpecsTool(BaseTool):
        name = 'list_specs'
        description = (
            'List Specifications in the Dandy IDE with IDs, kind (quick/full), status, '
            'timing, criteria progress, plan counts, pending questions, and unacknowledged deviations.'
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
                timing = spec.get('timing')
                if isinstance(timing, dict) and timing.get('active_duration'):
                    tags.append(str(timing['active_duration']))
                lines.append(
                    f'- {spec.get("title")} (id={spec.get("id")}, link: ide://spec/{spec.get("id")}) '
                    f'[{", ".join(tags)}] — {spec.get("status_label")} | '
                    f'Criteria {verified}/{len(criteria)} | Plans {done_plans}/{len(active_plans)}'
                )
            return '\n'.join(lines)

    class InspectSpecTool(BaseTool):
        name = 'inspect_spec'
        description = (
            'Review all information inside a Specification: completion summary, timing, '
            'end state, discovery context, zero state facts, every completion criterion '
            '(validated or outstanding), questions & answers, and all plans. Leave `spec_id` '
            'empty for the selected spec, or pass a spec ID or title substring.'
        )
        action_label = 'Inspecting Spec'
        can_mutate_state = False
        can_affect_system = False

        def action_output(self, **kwargs: object) -> str:
            ref = str(kwargs.get('spec_id') or '').strip()
            return ref[:48] or 'Selected Spec'

        def handle(self, spec_id: str = '') -> str:
            spec = find_spec_in_snapshot(snapshot, spec_id)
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
            'Review all information inside a Plan: parent spec, planned state, status, timing, '
            'checkpoint SHA, sentinel summary, steering notes, and every task with its '
            'instructions, status, output, and deviations. Leave `plan_id` empty for the '
            'selected plan, pass `task_id` to inspect a single task in full, or set '
            '`full_output=True` for untruncated task output.'
        )
        action_label = 'Inspecting Plan'
        can_mutate_state = False
        can_affect_system = False

        def action_output(self, **kwargs: object) -> str:
            ref = str(kwargs.get('task_id') or kwargs.get('plan_id') or '').strip()
            return ref[:48] or 'Selected Plan'

        def handle(self, plan_id: str = '', task_id: str = '', full_output: bool = False) -> str:
            cleaned_task = str(task_id or '').strip()
            if cleaned_task and not str(plan_id or '').strip():
                located_task = find_task_in_snapshot(snapshot, cleaned_task)
                if located_task is not None:
                    return _format_plan_detail(
                        located_task[0], located_task[1], task_id=cleaned_task, full_output=True
                    )
            found = find_plan_in_snapshot(snapshot, plan_id)
            if found is None:
                return f"No plan matched '{plan_id}'." if plan_id else 'No plan selected.'
            return _format_plan_detail(
                found[0], found[1], task_id=cleaned_task, full_output=bool(full_output)
            )

    class ReadTerminalTool(BaseTool):
        name = 'read_terminal'
        description = (
            'Read the live Dandy IDE integrated terminal tabs, split panes, working directories, '
            'exit statuses, and recent output lines (up to 400 lines). Optionally filter by '
            '`tab_id` or `pane_id`.'
        )
        action_label = 'Reading IDE Terminal'
        can_mutate_state = False
        can_affect_system = False

        def action_output(self, **kwargs: object) -> str:
            ref = str(kwargs.get('pane_id') or kwargs.get('tab_id') or '').strip()
            return ref[:48] or 'IDE Terminal Output'

        def handle(self, max_lines: int = 120, tab_id: str = '', pane_id: str = '') -> str:
            clamped_lines = max(1, min(int(max_lines or 120), 400))
            target_tab = str(tab_id or '').strip() or None
            target_pane = str(pane_id or '').strip() or None

            terminal_snap: dict[str, Any] | None = None
            if terminal_reader is not None:
                with contextlib.suppress(Exception):
                    # Declared best-effort boundary (verified-live): fall back to turn-start snapshot if live read fails.
                    live = terminal_reader(
                        max_lines=clamped_lines, tab_id=target_tab, pane_id=target_pane
                    )
                    if isinstance(live, dict):
                        terminal_snap = live
            if terminal_snap is None:
                raw_snap = snapshot.get('terminal')
                if isinstance(raw_snap, dict):
                    terminal_snap = raw_snap

            if not isinstance(terminal_snap, dict):
                return 'IDE terminal snapshot is unavailable.'
            tabs = list(terminal_snap.get('tabs') or ())
            if target_tab is not None:
                tabs = [tab for tab in tabs if tab.get('tab_id') == target_tab]
            if not tabs:
                return (
                    f"No terminal tab matched '{target_tab}'."
                    if target_tab is not None
                    else 'No terminal tabs are currently open in this project.'
                )
            sections: list[str] = [
                (
                    f'Terminal open={bool(terminal_snap.get("open"))} | '
                    f'Project: {terminal_snap.get("project_root", "")}'
                )
            ]
            matched_any_pane = False
            for tab in tabs:
                panes = list(tab.get('panes') or ())
                if target_pane is not None:
                    panes = [pane for pane in panes if pane.get('pane_id') == target_pane]
                if not panes:
                    continue
                matched_any_pane = True
                tab_marker = ' (active)' if tab.get('active') else ''
                sections.append(
                    f'\n=== Tab [{tab.get("tab_id")}] {tab.get("title", "Terminal")}{tab_marker} ==='
                )
                for pane in panes:
                    status = 'running' if pane.get('alive') else f'exited ({pane.get("exit_code")})'
                    sections.append(
                        f'--- Pane [{pane.get("pane_id")}] {pane.get("title", "")} '
                        f'cwd={pane.get("cwd", "")} ({status}) ---'
                    )
                    output_lines = str(pane.get('output', '')).splitlines()[-clamped_lines:]
                    sections.append('\n'.join(output_lines) if output_lines else '(empty)')
            if not matched_any_pane:
                return f"No terminal pane matched '{target_pane}'."
            return '\n'.join(sections)

    class InspectEditorContextTool(BaseTool):
        name = 'inspect_editor_context'
        description = (
            'Inspect what the user is currently viewing or editing in the Explore panel: '
            'open file, cursor line/column, visible line range, highlighted text selection, '
            'unsaved Quick Edit buffer contents (when dirty), or the active Git Change / '
            'Commit diff preview when in Changes or History mode.'
        )
        action_label = 'Inspecting Editor Context'
        can_mutate_state = False
        can_affect_system = False

        def action_output(self, **kwargs: object) -> str:  # noqa: ARG002
            return 'Active Editor & Selection'

        def handle(self, max_lines: int = 160) -> str:
            editor = snapshot.get('editor')
            if not isinstance(editor, dict):
                return 'Editor context snapshot is unavailable.'
            clamped_lines = max(20, min(int(max_lines or 160), 400))
            open_file = str(editor.get('open_file') or '')
            lines: list[str] = [
                f'Explorer mode: {editor.get("explorer_mode", "files")} | Focus: {editor.get("focus_area", "")}',
                f'Open file: {open_file or "(none)"}'
                + (
                    f' (link: ide://file/{open_file}#L{editor.get("cursor_line", 1)})'
                    if open_file
                    else ''
                ),
            ]
            if open_file:
                lines.append(
                    f'Editing: {bool(editor.get("is_editing"))} | Dirty (unsaved): {bool(editor.get("is_dirty"))} | '
                    f'External conflict: {bool(editor.get("external_conflict"))}'
                )
                lines.append(
                    f'Cursor: line {editor.get("cursor_line", 1)}, col {editor.get("cursor_column", 1)} | '
                    f'Visible from line {editor.get("visible_start_line", 1)} of {editor.get("total_lines", 0)}'
                )
            sel_range = editor.get('selected_line_range')
            selected_text = str(editor.get('selected_text') or '')
            if selected_text:
                range_label = (
                    f' (L{sel_range[0]}-L{sel_range[1]})'
                    if isinstance(sel_range, list) and len(sel_range) == 2
                    else ''
                )
                lines.append(f'\nSelected Text{range_label}:\n{selected_text}')
            unsaved_content = str(editor.get('unsaved_content') or '')
            if editor.get('is_dirty') and unsaved_content:
                lines.append(
                    '\nUnsaved Quick Edit Buffer (differs from disk):\n'
                    + _format_numbered_lines(unsaved_content, max_lines=clamped_lines)
                )
            if editor.get('selected_change_key'):
                lines.append(f'Selected Git change: {editor.get("selected_change_key")}')
            if editor.get('selected_commit_sha'):
                lines.append(f'Selected Git commit: {editor.get("selected_commit_sha")}')
            diff_preview = str(editor.get('active_diff_preview') or '')
            if diff_preview:
                diff_lines = diff_preview.splitlines()
                trimmed_diff = '\n'.join(diff_lines[:clamped_lines])
                if len(diff_lines) > clamped_lines:
                    trimmed_diff += f'\n... ({len(diff_lines) - clamped_lines} more lines)'
                lines.append(f'\nActive Diff / Commit View:\n{trimmed_diff}')
            return '\n'.join(lines)

    class InspectChatsTool(BaseTool):
        name = 'inspect_chats'
        description = (
            'List, search, or read prior Discover chats in this project so you can recall '
            'earlier decisions or link the user to a previous conversation (`ide://chat/<id>`). '
            'Leave `chat_id` and `query` empty to list chats; pass `chat_id` (or title substring) '
            'to read recent turns; or pass `query` to search across chat titles and messages.'
        )
        action_label = 'Inspecting Discover Chats'
        can_mutate_state = False
        can_affect_system = False

        def action_output(self, **kwargs: object) -> str:
            ref = str(kwargs.get('chat_id') or kwargs.get('query') or '').strip()
            return ref[:48] or 'Project Chats'

        def handle(
            self,
            chat_id: str = '',
            query: str = '',
            include_archived: bool = False,
            max_messages: int = 20,
        ) -> str:
            chats: list[dict[str, Any]] = list(snapshot.get('chats') or ())
            if not chats:
                return 'No Discover chats found in this project.'
            cleaned_id = str(chat_id or '').strip()
            cleaned_query = str(query or '').strip()
            clamped_msgs = max(1, min(int(max_messages or 20), 24))

            if cleaned_id:
                matched = next((c for c in chats if c.get('id') == cleaned_id), None)
                if matched is None:
                    lowered = cleaned_id.casefold()
                    matched = next(
                        (c for c in chats if lowered in str(c.get('title') or '').casefold()), None
                    )
                if matched is None:
                    return f"No Discover chat matched '{cleaned_id}'."
                header = (
                    f'Chat: {matched.get("title")} (id={matched.get("id")}, '
                    f'link: ide://chat/{matched.get("id")}) | '
                    f'{matched.get("message_count", 0)} total message(s)'
                    + (' | ARCHIVED' if matched.get('archived') else '')
                    + (' | CURRENT' if matched.get('selected') else '')
                )
                messages = list(matched.get('messages') or ())[-clamped_msgs:]
                if not messages:
                    return f'{header}\n(no messages)'
                body = [
                    f'{str(m.get("role", "?")).upper()}: {m.get("content", "")}' for m in messages
                ]
                return header + '\n\n' + '\n\n'.join(body)

            filtered = [c for c in chats if include_archived or not c.get('archived')]
            if cleaned_query:
                q_lower = cleaned_query.casefold()
                hits: list[str] = []
                for chat in filtered:
                    title = str(chat.get('title') or '')
                    matching_snippets: list[str] = []
                    for msg in list(chat.get('messages') or ()):
                        content = str(msg.get('content') or '')
                        if q_lower in content.casefold():
                            matching_snippets.append(
                                f'  [{msg.get("role")}] {content.replace(chr(10), " ")[:180]}'
                            )
                    if q_lower in title.casefold() or matching_snippets:
                        hits.append(
                            f'- {title} (id={chat.get("id")}, link: ide://chat/{chat.get("id")}) '
                            f'— {chat.get("message_count", 0)} msgs'
                        )
                        hits.extend(matching_snippets[:3])
                return '\n'.join(hits) if hits else f"No chats matched query '{cleaned_query}'."

            lines: list[str] = []
            for chat in filtered:
                tags: list[str] = []
                if chat.get('selected'):
                    tags.append('current')
                if chat.get('running'):
                    tags.append('running')
                if chat.get('archived'):
                    tags.append('archived')
                tag_str = f' [{", ".join(tags)}]' if tags else ''
                lines.append(
                    f'- {chat.get("title")} (id={chat.get("id")}, link: ide://chat/{chat.get("id")}){tag_str} '
                    f'— {chat.get("message_count", 0)} message(s)'
                )
            return '\n'.join(lines) if lines else 'No active Discover chats found.'

    class GetIdeDiagnosticsTool(BaseTool):
        name = 'get_ide_diagnostics'
        description = (
            'Inspect IDE diagnostics, recent errors/warnings, LLM connection & model role '
            'routing, and (when requested) current IDE settings (`ide://setting/<key>`) and '
            'keybindings. Use `filter_query` to narrow settings or keybindings by keyword.'
        )
        action_label = 'Inspecting IDE Diagnostics'
        can_mutate_state = False
        can_affect_system = False

        def action_output(self, **kwargs: object) -> str:
            query = str(kwargs.get('filter_query') or '').strip()
            return query[:48] or 'Diagnostics & Config'

        def handle(
            self,
            include_errors: bool = True,
            include_connection: bool = True,
            include_settings: bool = False,
            include_keybindings: bool = False,
            filter_query: str = '',
            error_limit: int = 20,
        ) -> str:
            sections: list[str] = []
            q_lower = str(filter_query or '').strip().casefold()

            if include_connection:
                ws = snapshot.get('workspace') or {}
                conn = ws.get('connection') or {}
                if conn:
                    conn_lines = [
                        '=== LLM Connection & Routing ===',
                        f'Status: {conn.get("label") or conn.get("status", "unknown")}',
                        f'Provider: {conn.get("provider", "")} | Host: {conn.get("host", "")}',
                    ]
                    if conn.get('detail'):
                        conn_lines.append(f'Detail: {conn.get("detail")}')
                    models = list(conn.get('models') or ())
                    if models:
                        conn_lines.append(
                            'Active models: '
                            + ', '.join(f'{m.get("role")}={m.get("model")}' for m in models)
                        )
                    configs = list(conn.get('available_configs') or ())
                    if configs:
                        conn_lines.append(
                            'Available configs: '
                            + ', '.join(f'{c.get("name")} ({c.get("model")})' for c in configs)
                        )
                    overrides = conn.get('role_overrides') or {}
                    if overrides:
                        conn_lines.append(
                            'Role overrides: '
                            + ', '.join(f'{role}->{cfg}' for role, cfg in overrides.items())
                        )
                    mcp_servers = list(conn.get('mcp_servers') or ())
                    if mcp_servers:
                        conn_lines.append(f'MCP servers: {", ".join(mcp_servers)}')
                    skills = list(conn.get('skills') or ())
                    if skills:
                        conn_lines.append(f'Loaded skills: {", ".join(skills)}')
                    sections.append('\n'.join(conn_lines))

            if include_errors:
                limit = max(1, min(int(error_limit or 20), 50))
                records = list(get_diagnostic_sink().snapshot())[-limit:]
                if q_lower:
                    records = [
                        rec
                        for rec in records
                        if q_lower in rec.message.casefold() or q_lower in rec.source.casefold()
                    ]
                err_lines = [f'=== Recent Diagnostics ({len(records)}) ===']
                if not records:
                    err_lines.append('(no recent warnings or errors recorded)')
                for rec in records:
                    redacted_msg = str(redact_debug_value(rec.message))
                    err_lines.append(
                        f'- [{rec.timestamp}] [{rec.level}] {rec.source}: {redacted_msg}'
                    )
                    if rec.detail:
                        first_detail = str(redact_debug_value(rec.detail)).splitlines()[-1][:200]
                        err_lines.append(f'  detail: {first_detail}')
                sections.append('\n'.join(err_lines))

            if include_settings or (q_lower and not include_keybindings):
                settings_list: list[dict[str, Any]] = list(snapshot.get('settings') or ())
                if q_lower:
                    settings_list = [
                        item
                        for item in settings_list
                        if q_lower in str(item.get('key') or '').casefold()
                        or q_lower in str(item.get('title') or '').casefold()
                    ]
                if settings_list:
                    set_lines = [f'=== IDE Settings ({len(settings_list)}) ===']
                    for item in settings_list[:60]:
                        key = item.get('key', '')
                        set_lines.append(
                            f'- {item.get("title")} (`{key}`, link: ide://setting/{key}): {item.get("display")}'
                        )
                    sections.append('\n'.join(set_lines))

            if include_keybindings or q_lower:
                bindings = snapshot.get('keybindings') or {}
                if isinstance(bindings, dict):
                    items = [
                        (cmd, chord)
                        for cmd, chord in bindings.items()
                        if not q_lower
                        or q_lower in str(cmd).casefold()
                        or q_lower in str(chord).casefold()
                    ]
                    if items:
                        kb_lines = [f'=== Keybindings ({len(items)}) ===']
                        for cmd, chord in items[:60]:
                            kb_lines.append(
                                f'- {cmd} (link: ide://setting/keybindings.{cmd}): `{chord}`'
                            )
                        sections.append('\n'.join(kb_lines))

            return (
                '\n\n'.join(sections)
                if sections
                else 'No diagnostics or configuration data available.'
            )

    return [
        GetIdeStatusTool,
        ListSpecsTool,
        InspectSpecTool,
        InspectPlanTool,
        ReadTerminalTool,
        InspectEditorContextTool,
        InspectChatsTool,
        GetIdeDiagnosticsTool,
    ]
