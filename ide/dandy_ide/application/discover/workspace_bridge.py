from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from dandy_ide.domain.agent import DiscoverWorkspaceAction
    from dandy_ide.application.ide_service import IdeService

from dandy_ide.domain.discover import IdeLink
from dandy_ide.domain.exceptions import DandyExternalError, DandyUsageError
from dandy_ide.domain.explorer import EXPLORE_MODE_CHANGES, EXPLORE_MODE_HISTORY
from dandy_ide.domain.palette import discover_just_recipes
from dandy_ide.domain.planning import Plan, Specification, WorkStatus
from dandy_ide.domain.planning.timing import WorkTiming, format_duration, format_local_timestamp
from dandy_ide.domain.workspace import PANEL_IDS

MAX_CONSOLE_SNAPSHOT_ENTRIES = 40
MAX_TASK_OUTPUT_CHARS = 4000
MAX_EDITOR_UNSAVED_CHARS = 16000
MAX_EDITOR_SELECTION_CHARS = 4000
MAX_DIFF_PREVIEW_CHARS = 8000
MAX_CHAT_SNAPSHOT_COUNT = 25
MAX_ARCHIVED_SPEC_SNAPSHOT_COUNT = 20
MAX_CHAT_MESSAGES_SNAPSHOT = 24
MAX_CHAT_MESSAGE_CHARS = 600
MAX_TERMINAL_SNAPSHOT_LINES = 400


def _serialize_timing(timing: WorkTiming | None) -> dict[str, Any] | None:
    if timing is None or not timing.has_data:
        return None
    active_secs = timing.effective_active_seconds()
    wall_secs = timing.wall_seconds()
    return {
        'created': format_local_timestamp(timing.created_at) if timing.created_at else '',
        'started': format_local_timestamp(timing.started_at) if timing.started_at else '',
        'completed': format_local_timestamp(timing.completed_at) if timing.completed_at else '',
        'active_seconds': round(active_secs, 1),
        'active_duration': format_duration(active_secs) if active_secs > 0.0 else '',
        'wall_seconds': round(wall_secs, 1) if wall_secs is not None else None,
        'wall_duration': (
            format_duration(wall_secs) if wall_secs is not None and wall_secs > 0.0 else ''
        ),
    }


def _relative_or_raw(path: str | None, root: str) -> str | None:
    if not path:
        return None
    try:
        return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
    except (OSError, ValueError):
        return path


# Dynamic seam: serialized IDE state snapshots are JSON-compatible dicts passed to Discover tools.


def _serialize_plan(
    plan: Plan, *, selected_plan_id: str | None, include_task_outputs: bool = True
) -> dict[str, Any]:
    tasks_data: list[dict[str, Any]] = []
    for task in plan.tasks:
        output_text = ''
        if include_task_outputs:
            output_text = task.output.strip()
            if len(output_text) > MAX_TASK_OUTPUT_CHARS:
                output_text = (
                    output_text[: MAX_TASK_OUTPUT_CHARS - 24].rstrip() + '\n… (output truncated)'
                )
        tasks_data.append(
            {
                'id': task.id,
                'instructions': task.instructions,
                'status': task.status.value,
                'status_label': task.status.label,
                'archived': task.archived,
                'scouting': task.scouting,
                'output': output_text,
                'timing': _serialize_timing(task.timing),
                'deviations': [
                    {'id': dev.id, 'summary': dev.summary, 'acknowledged': dev.acknowledged}
                    for dev in task.deviations
                ],
            }
        )
    return {
        'id': plan.id,
        'name': plan.name,
        'planned_state': plan.planned_state,
        'status': plan.status.value,
        'status_label': plan.status.label,
        'archived': plan.archived,
        'selected': plan.id == selected_plan_id,
        'verifying': plan.verifying,
        'checkpoint_sha': plan.checkpoint_sha or '',
        'sentinel_summary': plan.sentinel_summary,
        'approval_countdown': round(plan.approval_countdown, 1),
        'steering_notes': list(plan.steering_notes),
        'completed_task_count': plan.completed_task_count,
        'active_task_count': len(plan.active_tasks),
        'unacknowledged_deviation_count': len(plan.unacknowledged_deviations),
        'timing': _serialize_timing(plan.timing),
        'tasks': tasks_data,
    }


def _serialize_spec(
    spec: Specification, *, selected_spec_id: str | None, include_task_outputs: bool = True
) -> dict[str, Any]:
    return {
        'id': spec.id,
        'name': spec.name,
        'title': spec.title,
        'kind': spec.kind.value,
        'status': spec.status.value,
        'status_label': spec.status.label,
        'archived': spec.archived,
        'selected': spec.id == selected_spec_id,
        'end_state': spec.end_state,
        'completion_summary': spec.completion_summary,
        'context': spec.context,
        'source_chat_id': spec.source_chat_id or '',
        'timing': _serialize_timing(spec.timing),
        'zero_state': list(spec.zero_state),
        'zero_state_ready': spec.zero_state_ready,
        'zero_state_working': spec.zero_state_working,
        'classifying': spec.classifying,
        'asking_questions': spec.asking_questions,
        'checking_tensions': spec.checking_tensions,
        'suggesting_criteria': spec.suggesting_criteria,
        'generating_plans': spec.generating_plans,
        'validating_criteria': spec.validating_criteria,
        'can_revise': spec.can_revise,
        'can_validate_criteria': spec.can_validate_criteria,
        'all_plans_complete': spec.all_plans_complete,
        'all_criteria_complete': spec.all_criteria_complete,
        'unanswered_question_count': spec.unanswered_question_count,
        'open_tension_count': spec.open_tension_count,
        'unacknowledged_deviation_count': spec.unacknowledged_deviation_count,
        'criteria': [
            {'index': index, 'text': text, 'validated': spec.is_criterion_complete(index)}
            for index, text in enumerate(spec.criteria)
        ],
        'questions': [
            {
                'id': item.id,
                'question': item.question,
                'context': item.context,
                'options': list(item.options),
                'answered': item.answered,
                'answer': item.answer or '',
            }
            for item in spec.questions
        ],
        'tensions': [item.to_dict() for item in spec.tensions],
        'plans': [
            _serialize_plan(
                plan,
                selected_plan_id=spec.selected_plan_id,
                include_task_outputs=include_task_outputs,
            )
            for plan in spec.plans
        ],
    }


def build_discover_ide_snapshot(ide: IdeService) -> tuple[str, dict[str, Any]]:
    """Build a compact prompt header plus a thread-safe full IDE state snapshot."""
    library = ide.planning.library
    selected_spec = library.selected_spec
    selected_plan = library.selected_plan
    selected_spec_id = selected_spec.id if selected_spec is not None else None
    selected_plan_id = selected_plan.id if selected_plan is not None else None

    # measured: cap archived specs in the Discover snapshot (keeping all active specs + selected
    # spec + most recent archived specs) to prevent O(all historical plans/tasks) stalls per turn.
    active_specs = library.active_specs
    archived_specs = library.archived_specs
    capped_archived: list[Specification] = []
    if selected_spec is not None and selected_spec.archived:
        capped_archived.append(selected_spec)
    for archived_spec in archived_specs:
        if len(capped_archived) >= MAX_ARCHIVED_SPEC_SNAPSHOT_COUNT:
            break
        if selected_spec_id is None or archived_spec.id != selected_spec_id:
            capped_archived.append(archived_spec)

    serialized_specs = [
        _serialize_spec(spec, selected_spec_id=selected_spec_id, include_task_outputs=True)
        for spec in active_specs
    ] + [
        _serialize_spec(
            spec,
            selected_spec_id=selected_spec_id,
            include_task_outputs=(spec.id == selected_spec_id),
        )
        for spec in capped_archived
    ]

    explorer = ide.explorer.explorer
    git_changes = explorer.git_changes
    repo_state = git_changes.repo_state
    changed_files = [
        {'path': item.path, 'status': item.status_code, 'scope': item.scope}
        for item in git_changes.items[:60]
    ]
    open_file = _relative_or_raw(explorer.selected_file, ide.project.root)

    cursor_pos = explorer.editor_cursor if explorer.is_editing else explorer.browse_cursor
    selected_text_raw = explorer.selected_viewer_text()
    if len(selected_text_raw) > MAX_EDITOR_SELECTION_CHARS:
        selected_text_raw = (
            selected_text_raw[: MAX_EDITOR_SELECTION_CHARS - 20] + '\n… (selection truncated)'
        )
    unsaved_content = ''
    if explorer.is_dirty:
        raw_buffer = explorer.content
        if len(raw_buffer) > MAX_EDITOR_UNSAVED_CHARS:
            unsaved_content = (
                raw_buffer[: MAX_EDITOR_UNSAVED_CHARS - 24] + '\n… (unsaved buffer truncated)'
            )
        else:
            unsaved_content = raw_buffer
    diff_preview = ''
    if explorer.is_changes_mode and git_changes.active_diff_raw:
        raw_diff = git_changes.active_diff_raw
        diff_preview = (
            raw_diff[: MAX_DIFF_PREVIEW_CHARS - 20] + '\n… (diff truncated)'
            if len(raw_diff) > MAX_DIFF_PREVIEW_CHARS
            else raw_diff
        )
    elif explorer.is_history_mode and git_changes.active_commit_header:
        commit_parts = [git_changes.active_commit_header]
        if git_changes.active_commit_body:
            commit_parts.append(git_changes.active_commit_body)
        if git_changes.active_commit_files:
            commit_parts.append(
                'Files:\n'
                + '\n'.join(
                    f'  {f.status_code} {f.path} (+{f.additions}/-{f.deletions})'
                    for f in git_changes.active_commit_files[:40]
                )
            )
        combined_commit = '\n\n'.join(commit_parts)
        diff_preview = (
            combined_commit[: MAX_DIFF_PREVIEW_CHARS - 20] + '\n… (commit truncated)'
            if len(combined_commit) > MAX_DIFF_PREVIEW_CHARS
            else combined_commit
        )
    selected_range = explorer.selected_line_range
    editor_snapshot: dict[str, Any] = {
        'open_file': open_file or '',
        'explorer_mode': explorer.mode,
        'focus_area': explorer.focus_area,
        'is_editing': explorer.is_editing,
        'is_dirty': explorer.is_dirty,
        'external_conflict': explorer.external_conflict,
        'cursor_line': cursor_pos.line + 1,
        'cursor_column': cursor_pos.column + 1,
        'visible_start_line': max(1, round(explorer.active_scroll_offset) + 1),
        'total_lines': len(explorer.lines),
        'selected_line_range': (
            [selected_range[0] + 1, selected_range[1] + 1] if selected_range is not None else None
        ),
        'selected_text': selected_text_raw,
        'unsaved_content': unsaved_content,
        'selected_change_key': git_changes.selected_key or '',
        'selected_commit_sha': git_changes.selected_commit_sha or '',
        'active_diff_preview': diff_preview,
    }

    active_task_info: dict[str, str] | None = None
    active_ctx = ide.planning.active_task_context()
    if active_ctx is not None:
        plan_name, instructions, _session = active_ctx
        active_task_info = {'plan_name': plan_name, 'instructions': instructions}

    recent_console = [
        {
            'timestamp': entry.timestamp,
            'kind': entry.kind.value,
            'source': entry.source,
            'message': entry.message,
        }
        for entry in ide.console.console.entries[-MAX_CONSOLE_SNAPSHOT_ENTRIES:]
    ]

    selected_chat_id = ide.discover.library.selected_chat_id
    all_chats = list(ide.discover.library.active_chats) + [
        c for c in ide.discover.library.chats if c.archived
    ]
    serialized_chats: list[dict[str, Any]] = []
    for chat in all_chats[:MAX_CHAT_SNAPSHOT_COUNT]:
        serialized_messages = [
            {
                'role': msg.role,
                'content': (
                    msg.content[: MAX_CHAT_MESSAGE_CHARS - 12].rstrip() + '… (trimmed)'
                    if len(msg.content) > MAX_CHAT_MESSAGE_CHARS
                    else msg.content
                ),
            }
            for msg in chat.messages[-MAX_CHAT_MESSAGES_SNAPSHOT:]
        ]
        serialized_chats.append(
            {
                'id': chat.id,
                'title': chat.title,
                'running': chat.running,
                'archived': chat.archived,
                'selected': chat.id == selected_chat_id,
                'message_count': len(chat.messages),
                'messages': serialized_messages,
            }
        )

    connection = ide.connection
    connection_snapshot: dict[str, Any] = {
        'status': connection.status.value,
        'label': connection.label,
        'provider': connection.provider,
        'host': connection.host,
        'detail': connection.detail,
        'models': [{'role': role, 'model': model} for role, model in connection.models],
        'available_configs': [
            {'name': cfg_name, 'model': model} for cfg_name, model in connection.available_configs
        ],
        'role_overrides': dict(ide.workspace.agent_config_overrides),
        'mcp_servers': list(connection.mcp_servers),
        'skills': list(connection.skills),
    }

    settings_keys = ide.settings.keys()
    settings_snapshot: list[dict[str, Any]] = [
        {
            'key': key,
            'title': ide.settings.label(key),
            'value': ide.settings.get(key),
            'display': ide.settings.display(key),
        }
        for key in settings_keys
        if not key.startswith('keybindings.')
    ]
    keybindings_snapshot = ide.keymap.keymap.bindings()

    open_specs_count = len(library.open_specs)
    completed_specs_count = len(library.completed_specs)
    unanswered_questions = sum(spec.unanswered_question_count for spec in library.active_specs)
    unack_deviations = sum(spec.unacknowledged_deviation_count for spec in library.active_specs)

    snapshot: dict[str, Any] = {
        'project': {
            'name': ide.project.name,
            'root': ide.project.root,
            'git_branch': ide.project.git_branch or '',
            'is_git_repo': git_changes.is_git_repo,
            'ahead': git_changes.ahead_behind.ahead,
            'behind': git_changes.ahead_behind.behind,
            'dirty_change_count': len(git_changes.items),
            'changed_files': changed_files,
            'repo_state': {
                'is_in_operation': repo_state.is_in_operation,
                'operation_label': repo_state.operation_label,
                'is_detached': repo_state.is_detached,
                'stash_count': len(git_changes.stashes) or repo_state.stash_count,
                'branch_count': len(git_changes.branches),
            },
        },
        'workspace': {
            'active_panel': ide.workspace.active_panel,
            'open_file': open_file or '',
            'explorer_mode': explorer.mode,
            'agent_running': ide.planning.is_agent_running,
            'active_task': active_task_info,
            'queued_task_count': ide.planning.queued_task_count,
            'active_worker_count': (
                ide.planning.active_worker_count + ide.discover.active_worker_count
            ),
            'resumable_plan_id': ide.planning.resumable_plan_id or '',
            'selected_spec_id': selected_spec_id or '',
            'selected_plan_id': selected_plan_id or '',
            'open_spec_count': open_specs_count,
            'completed_spec_count': completed_specs_count,
            'archived_spec_count': library.archived_spec_count,
            'unanswered_question_count': unanswered_questions,
            'unacknowledged_deviation_count': unack_deviations,
            'challenge_level': ide.settings.challenge_level,
            'agent_metrics': ide.workspace.agent_metrics.to_dict(),
            'connection': connection_snapshot,
        },
        'editor': editor_snapshot,
        'specs': serialized_specs,
        'console': recent_console,
        'terminal': ide.terminal.snapshot_for_agent(max_lines=MAX_TERMINAL_SNAPSHOT_LINES),
        'just_recipes': [
            {
                'name': recipe.name,
                'doc': recipe.doc,
                'parameters': list(recipe.parameters),
                'has_required_parameters': recipe.has_required_parameters,
                'group': recipe.group,
            }
            for recipe in discover_just_recipes(ide.project.root)
        ],
        'chats': serialized_chats,
        'settings': settings_snapshot,
        'keybindings': keybindings_snapshot,
    }

    summary_parts = [f'Project: {ide.project.name} ({ide.project.root})']
    if ide.project.git_branch:
        summary_parts.append(f'Branch: {ide.project.git_branch} ({len(git_changes.items)} dirty)')
    if open_file:
        summary_parts.append(f'Open file: {open_file}')
    summary_parts.append(f'Specs: {open_specs_count} open, {completed_specs_count} completed')
    if selected_spec is not None:
        summary_parts.append(
            f"Selected spec: '{selected_spec.title}' [id={selected_spec.id}, {selected_spec.kind.value}, {selected_spec.status.label}]"
        )
    else:
        summary_parts.append('Selected spec: none')
    if selected_plan is not None:
        summary_parts.append(
            f"Selected plan: '{selected_plan.name}' [id={selected_plan.id}, {selected_plan.status.label}, {selected_plan.completed_task_count}/{len(selected_plan.active_tasks)} tasks]"
        )
    else:
        summary_parts.append('Selected plan: none')
    if active_task_info is not None:
        summary_parts.append(
            f"Active coding task: '{active_task_info['plan_name']}' — {active_task_info['instructions'][:80]}"
        )
    if unanswered_questions:
        summary_parts.append(f'Pending spec questions: {unanswered_questions}')
    if unack_deviations:
        summary_parts.append(f'Unacknowledged deviations: {unack_deviations}')

    return '; '.join(summary_parts), snapshot


def resolve_spec_reference(ide: IdeService, raw_ref: str) -> Specification | None:
    library = ide.planning.library
    cleaned = raw_ref.strip()
    if not cleaned:
        return library.selected_spec
    for spec in library.specifications:
        if spec.id == cleaned:
            return spec
    lowered = cleaned.casefold()
    for spec in library.visible_specs(include_archived=True):
        if spec.title.casefold() == lowered or spec.name.casefold() == lowered:
            return spec
    for spec in library.visible_specs(include_archived=True):
        if lowered in spec.title.casefold() or lowered in spec.end_state.casefold():
            return spec
    return None


def resolve_plan_reference(ide: IdeService, raw_ref: str) -> tuple[Specification, Plan] | None:
    library = ide.planning.library
    cleaned = raw_ref.strip()
    if not cleaned:
        spec = library.selected_spec
        plan = library.selected_plan
        return (spec, plan) if spec is not None and plan is not None else None
    for spec in library.specifications:
        for plan in spec.plans:
            if plan.id == cleaned:
                return spec, plan
    lowered = cleaned.casefold()
    for spec in library.visible_specs(include_archived=True):
        for plan in spec.plans:
            if plan.name.casefold() == lowered:
                return spec, plan
    for spec in library.visible_specs(include_archived=True):
        for plan in spec.plans:
            if lowered in plan.name.casefold():
                return spec, plan
    return None


def apply_discover_workspace_actions(
    ide: IdeService, actions: tuple[DiscoverWorkspaceAction, ...]
) -> tuple[int, list[IdeLink]]:
    """Apply queued Discover workspace intents safely on the main IDE thread."""
    applied = 0
    links: list[IdeLink] = []

    for item in actions:
        kind = item.action.strip().lower()
        try:
            if kind == 'update_spec':
                spec = resolve_spec_reference(ide, item.spec_id)
                if spec is None:
                    continue
                did_change = False
                if item.convert_to_full and spec.is_quick and not spec.archived:
                    ide.convert_spec_to_full(spec.id)
                    did_change = True
                updated_name = item.name.strip() or None
                updated_end_state = (
                    item.end_state.strip() if item.end_state.strip() and spec.can_revise else None
                )
                updated_context = item.context.strip() or None
                if (
                    updated_name is not None
                    or updated_end_state is not None
                    or updated_context is not None
                ):
                    ide.update_spec(
                        spec_id=spec.id,
                        name=updated_name,
                        end_state=updated_end_state,
                        context=updated_context,
                    )
                    did_change = True
                for criterion_idx in sorted(set(item.remove_criteria_indices), reverse=True):
                    if 0 <= criterion_idx < len(spec.criteria):
                        ide.remove_criterion(criterion_idx, spec_id=spec.id)
                        did_change = True
                for criterion in item.add_criteria:
                    if criterion.strip():
                        ide.add_criterion(criterion.strip(), spec_id=spec.id)
                        did_change = True
                if did_change:
                    applied += 1
                    links.append(IdeLink(label=spec.title, kind='spec', target=spec.id))

            elif kind == 'manage_plan':
                located = resolve_plan_reference(ide, item.plan_id)
                if located is None:
                    continue
                _spec, plan = located
                op = (item.operation or 'update').strip().lower()
                did_change = False
                if op == 'promote':
                    did_change = bool(ide.promote_plan(plan.id))
                elif op == 'demote':
                    did_change = bool(ide.demote_plan(plan.id))
                elif op == 'archive':
                    ide.set_plan_archived(True, plan.id)
                    did_change = True
                elif op == 'unarchive':
                    ide.set_plan_archived(False, plan.id)
                    did_change = True
                else:
                    if item.name.strip() or item.planned_state.strip():
                        ide.update_plan(
                            name=item.name.strip() or None,
                            planned_state=item.planned_state.strip() or None,
                            plan_id=plan.id,
                        )
                        did_change = True
                    for task_text in item.add_tasks:
                        if task_text.strip():
                            ide.create_task(task_text.strip(), plan_id=plan.id)
                            did_change = True
                    if item.steer_note.strip():
                        ide.steer_plan(item.steer_note.strip(), plan_id=plan.id)
                        did_change = True
                if did_change:
                    applied += 1
                    links.append(IdeLink(label=plan.name, kind='plan', target=plan.id))

            elif kind == 'validate_criteria':
                spec = resolve_spec_reference(ide, item.spec_id)
                if spec is not None and ide.validate_spec_criteria(spec.id) is not None:
                    applied += 1
                    links.append(IdeLink(label=spec.title, kind='spec', target=spec.id))

            elif kind == 'generate_plans':
                spec = resolve_spec_reference(ide, item.spec_id)
                if spec is not None and spec.is_valid and not spec.archived:
                    ide.generate_plans_and_tasks(spec.id)
                    applied += 1
                    links.append(IdeLink(label=spec.title, kind='spec', target=spec.id))

            elif kind == 'answer_question':
                if item.question_id.strip() and item.answer.strip():
                    ide.answer_spec_question(
                        item.question_id.strip(),
                        item.answer.strip(),
                        spec_id=item.spec_id.strip() or None,
                    )
                    applied += 1
                    spec = resolve_spec_reference(ide, item.spec_id)
                    if spec is not None:
                        links.append(IdeLink(label=spec.title, kind='spec', target=spec.id))

            elif kind == 'acknowledge_deviation':
                if item.deviation_id.strip():
                    ide.acknowledge_deviation(item.deviation_id.strip())
                    applied += 1
                    links.append(
                        IdeLink(
                            label='Deviation', kind='deviation', target=item.deviation_id.strip()
                        )
                    )
                elif item.plan_id.strip():
                    located = resolve_plan_reference(ide, item.plan_id)
                    if located is not None:
                        _spec, plan = located
                        acked_any = False
                        for _task, dev in list(plan.unacknowledged_deviations):
                            ide.acknowledge_deviation(dev.id)
                            acked_any = True
                        if acked_any:
                            applied += 1
                            links.append(IdeLink(label=plan.name, kind='plan', target=plan.id))

            elif kind == 'approve_spec':
                spec = resolve_spec_reference(ide, item.spec_id)
                if spec is not None and not spec.archived and spec.status != WorkStatus.COMPLETE:
                    ide.approve_spec(spec.id)
                    applied += 1
                    links.append(IdeLink(label=spec.title, kind='spec', target=spec.id))

            elif kind == 'approve_plan':
                located = resolve_plan_reference(ide, item.plan_id)
                if located is not None:
                    _spec, plan = located
                    if not plan.archived and plan.status != WorkStatus.COMPLETE:
                        ide.approve_plan(plan.id)
                        applied += 1
                        links.append(IdeLink(label=plan.name, kind='plan', target=plan.id))

            elif kind == 'cancel_approval':
                if item.plan_id.strip():
                    located = resolve_plan_reference(ide, item.plan_id)
                    if located is not None:
                        _spec, plan = located
                        ide.cancel_plan_approval(plan.id)
                        applied += 1
                        links.append(IdeLink(label=plan.name, kind='plan', target=plan.id))
                else:
                    spec = resolve_spec_reference(ide, item.spec_id)
                    if spec is not None:
                        ide.cancel_spec_approval(spec.id)
                        applied += 1
                        links.append(IdeLink(label=spec.title, kind='spec', target=spec.id))

            elif kind == 'halt_agent':
                if ide.halt_agent():
                    applied += 1

            elif kind == 'resume_spec':
                spec = resolve_spec_reference(ide, item.spec_id)
                if spec is not None and ide.resume_spec(spec.id) > 0:
                    applied += 1
                    links.append(IdeLink(label=spec.title, kind='spec', target=spec.id))

            elif kind == 'resume_plan':
                located = (
                    resolve_plan_reference(ide, item.plan_id) if item.plan_id.strip() else None
                )
                target_plan_id = located[1].id if located is not None else None
                if ide.resume_agent(plan_id=target_plan_id) > 0:
                    applied += 1
                    if located is not None:
                        links.append(
                            IdeLink(label=located[1].name, kind='plan', target=located[1].id)
                        )

            elif kind in ('promote_spec', 'demote_spec', 'archive_spec', 'unarchive_spec'):
                spec = resolve_spec_reference(ide, item.spec_id)
                if spec is None:
                    continue
                if (kind == 'promote_spec' and ide.promote_spec(spec.id)) or (
                    kind == 'demote_spec' and ide.demote_spec(spec.id)
                ):
                    applied += 1
                elif kind == 'archive_spec':
                    ide.set_spec_archived(True, spec.id)
                    applied += 1
                elif kind == 'unarchive_spec':
                    ide.set_spec_archived(False, spec.id)
                    applied += 1
                links.append(IdeLink(label=spec.title, kind='spec', target=spec.id))

            elif kind == 'navigate':
                target_view = item.target_view.strip().lower()
                panel = item.panel.strip().lower()
                if item.setting_key.strip():
                    setting_key = item.setting_key.strip()
                    if ide.open_ide_link(
                        IdeLink(label=setting_key, kind='setting', target=setting_key)
                    ):
                        applied += 1
                        links.append(IdeLink(label=setting_key, kind='setting', target=setting_key))
                elif item.deviation_id.strip():
                    deviation_id = item.deviation_id.strip()
                    if ide.open_ide_link(
                        IdeLink(label='Deviation', kind='deviation', target=deviation_id)
                    ):
                        applied += 1
                        links.append(
                            IdeLink(label='Deviation', kind='deviation', target=deviation_id)
                        )
                elif item.chat_id.strip():
                    chat_id = item.chat_id.strip()
                    if ide.open_ide_link(IdeLink(label='Chat', kind='chat', target=chat_id)):
                        applied += 1
                        links.append(IdeLink(label='Chat', kind='chat', target=chat_id))
                elif target_view == 'terminal':
                    ide.toggle_terminal(open_state=True)
                    applied += 1
                elif target_view == 'changes':
                    ide.select_panel('explore')
                    ide.explorer_set_mode(EXPLORE_MODE_CHANGES)
                    applied += 1
                    links.append(IdeLink(label='Changes', kind='changes'))
                elif target_view == 'history':
                    ide.select_panel('explore')
                    ide.explorer_set_mode(EXPLORE_MODE_HISTORY)
                    applied += 1
                elif item.file_path.strip():
                    if ide.open_ide_link(
                        IdeLink(
                            label=Path(item.file_path.strip()).name,
                            kind='file',
                            target=item.file_path.strip(),
                            line=item.line,
                        )
                    ):
                        applied += 1
                elif item.plan_id.strip():
                    located = resolve_plan_reference(ide, item.plan_id)
                    if located is not None:
                        spec, plan = located
                        ide.select_plan(plan.id, spec_id=spec.id)
                        ide.workspace.spec_plans_expanded = True
                        ide.select_panel('spec')
                        ide.set_spec_focus_area('detail')
                        applied += 1
                        links.append(IdeLink(label=plan.name, kind='plan', target=plan.id))
                elif item.spec_id.strip():
                    spec = resolve_spec_reference(ide, item.spec_id)
                    if spec is not None:
                        ide.select_spec(spec.id)
                        ide.select_panel('spec')
                        applied += 1
                        links.append(IdeLink(label=spec.title, kind='spec', target=spec.id))
                elif panel == 'plan':
                    ide.workspace.spec_plans_expanded = True
                    ide.select_panel('spec')
                    applied += 1
                elif panel in PANEL_IDS:
                    ide.select_panel(panel)
                    applied += 1

            elif kind == 'run_just_command':
                recipe_name = item.just_recipe.strip()
                if (
                    recipe_name
                    and ide.run_just_recipe_in_terminal(recipe_name, item.just_args) is not None
                ):
                    applied += 1
        except (DandyUsageError, DandyExternalError, ValueError, IndexError):
            continue

    return applied, links
