from pathlib import Path
from typing import Any

from dandy.domain.tool.tool import BaseTool
from dandy_ide.domain.agent import DiscoverWorkspaceAction
from dandy_ide.domain.palette import discover_just_recipes, is_valid_just_recipe_name
from dandy_ide.infrastructure.intelligence.tools.ide.inspection_tools import (
    find_plan_in_snapshot,
    find_spec_in_snapshot,
)

VALID_IDE_ACTIONS: frozenset[str] = frozenset(
    {
        'validate_criteria',
        'generate_plans',
        'answer_question',
        'acknowledge_deviation',
        'approve_spec',
        'approve_plan',
        'cancel_approval',
        'halt_agent',
        'resume_spec',
        'resume_plan',
        'promote_spec',
        'demote_spec',
        'archive_spec',
        'unarchive_spec',
        'navigate',
    }
)

VALID_NAVIGATE_PANELS: frozenset[str] = frozenset({'explore', 'discover', 'spec'})
VALID_NAVIGATE_VIEWS: frozenset[str] = frozenset({'changes', 'history', 'terminal'})


# Dynamic seam: IDE workspace snapshot dictionaries passed across Discover tool boundaries.
def _available_just_recipes(
    project_root: Path | None, snapshot: dict[str, Any]
) -> dict[str, dict[str, Any]]:
    resolved_root = project_root
    if resolved_root is None:
        raw_root = str((snapshot.get('project') or {}).get('root') or '').strip()
        if raw_root:
            resolved_root = Path(raw_root)
    if resolved_root is not None:
        discovered = discover_just_recipes(resolved_root)
        if discovered:
            return {
                recipe.name: {
                    'name': recipe.name,
                    'doc': recipe.doc,
                    'parameters': list(recipe.parameters),
                    'has_required_parameters': recipe.has_required_parameters,
                }
                for recipe in discovered
            }
    raw_recipes = snapshot.get('just_recipes') or ()
    return {
        str(entry['name']): dict(entry)
        for entry in raw_recipes
        if isinstance(entry, dict) and entry.get('name')
    }


# Dynamic seam: IDE workspace snapshot dictionary consumed by Discover agent tools.
def build_ide_action_tools(
    action_sink: list[DiscoverWorkspaceAction],
    ide_snapshot: dict[str, Any] | None = None,
    *,
    project_root: Path | None = None,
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
                matched = find_spec_in_snapshot(snapshot, resolved_id)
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
                matched = find_plan_in_snapshot(snapshot, resolved_id)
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
            "Supported `action` values: 'approve_spec', 'validate_criteria', 'generate_plans', "
            "'answer_question' (needs question_id + answer), 'acknowledge_deviation' "
            "(pass deviation_id or plan_id), 'approve_plan', 'cancel_approval', "
            "'halt_agent', 'resume_spec', 'resume_plan', 'promote_spec', 'demote_spec', "
            "'archive_spec', 'unarchive_spec', or 'navigate' (spec_id, plan_id, file_path + "
            "optional line, deviation_id, chat_id, setting_key, panel='explore'|'discover'|'spec', "
            "or target_view='changes'|'history'|'terminal')."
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
            chat_id: str = '',
            panel: str = '',
            target_view: str = '',
            setting_key: str = '',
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
            cleaned_panel = str(panel or '').strip().lower()
            cleaned_view = str(target_view or '').strip().lower()
            cleaned_setting = str(setting_key or '').strip()
            cleaned_chat_id = str(chat_id or '').strip()
            cleaned_deviation_id = str(deviation_id or '').strip()
            cleaned_file_path = str(file_path or '').strip()

            if cleaned_panel and cleaned_panel not in VALID_NAVIGATE_PANELS:
                return f"Error: unsupported panel '{cleaned_panel}'. Expected one of: " + ', '.join(
                    sorted(VALID_NAVIGATE_PANELS)
                )
            if cleaned_view and cleaned_view not in VALID_NAVIGATE_VIEWS:
                return (
                    f"Error: unsupported target_view '{cleaned_view}'. Expected one of: "
                    + ', '.join(sorted(VALID_NAVIGATE_VIEWS))
                )

            if snapshot:
                if resolved_spec_id:
                    matched_spec = find_spec_in_snapshot(snapshot, resolved_spec_id)
                    if matched_spec is None:
                        return f"Error: no specification matched '{resolved_spec_id}'."
                    resolved_spec_id = str(matched_spec.get('id') or resolved_spec_id)
                if resolved_plan_id:
                    matched_plan = find_plan_in_snapshot(snapshot, resolved_plan_id)
                    if matched_plan is None:
                        return f"Error: no plan matched '{resolved_plan_id}'."
                    resolved_plan_id = str(matched_plan[1].get('id') or resolved_plan_id)

            if normalized == 'answer_question' and (
                not str(question_id or '').strip() or not str(answer or '').strip()
            ):
                return 'Error: answer_question requires both `question_id` and `answer`.'
            if normalized == 'acknowledge_deviation' and not (
                cleaned_deviation_id or resolved_plan_id
            ):
                return 'Error: acknowledge_deviation requires `deviation_id` or `plan_id`.'
            if normalized == 'navigate' and not any(
                (
                    resolved_spec_id,
                    resolved_plan_id,
                    cleaned_file_path,
                    cleaned_deviation_id,
                    cleaned_chat_id,
                    cleaned_panel,
                    cleaned_view,
                    cleaned_setting,
                )
            ):
                return (
                    'Error: navigate requires spec_id, plan_id, file_path, deviation_id, '
                    'chat_id, panel, target_view, or setting_key.'
                )

            action_sink.append(
                DiscoverWorkspaceAction(
                    action=normalized,
                    spec_id=resolved_spec_id,
                    plan_id=resolved_plan_id,
                    question_id=str(question_id or '').strip(),
                    deviation_id=cleaned_deviation_id,
                    chat_id=cleaned_chat_id,
                    panel=cleaned_panel,
                    target_view=cleaned_view,
                    setting_key=cleaned_setting,
                    answer=str(answer or '').strip(),
                    file_path=cleaned_file_path,
                    line=line if isinstance(line, int) and not isinstance(line, bool) else None,
                )
            )
            return f"Queued IDE action '{normalized}'."

    class RunJustCommandTool(BaseTool):
        name = 'run_just_command'
        description = (
            'Run a recipe from the project root `justfile` in a new Dandy IDE integrated '
            'terminal tab when explicitly asked by the user. Pass the recipe `name` (such as '
            "'lint', 'smoke', 'test-core') and optional `args` list (for example "
            "`['--only', '51_explore_image_preview_png']`). Only recipes defined in the project "
            'root justfile can be run; omit `recipe` or pass an unknown name to see available '
            'recipes.'
        )
        action_label = 'Just Command'
        can_mutate_state = False
        can_affect_system = False

        def action_output(self, **kwargs: object) -> str:
            recipe_name = str(kwargs.get('recipe') or '').strip()
            return f'just {recipe_name}'[:48] if recipe_name else 'just'

        def handle(self, recipe: str, args: list[str] | None = None) -> str:
            available = _available_just_recipes(project_root, snapshot)
            if not available:
                return 'Error: no project-root justfile with runnable recipes was found.'
            cleaned_recipe = str(recipe or '').strip()
            if cleaned_recipe.startswith('just '):
                cleaned_recipe = cleaned_recipe[len('just ') :].strip()
            if not cleaned_recipe or not is_valid_just_recipe_name(cleaned_recipe):
                return (
                    f"Error: invalid just recipe '{cleaned_recipe}'. Available recipes: "
                    + ', '.join(available.keys())
                )
            matched = available.get(cleaned_recipe)
            if matched is None:
                return (
                    f"Error: recipe '{cleaned_recipe}' is not defined in the project justfile. "
                    'Available recipes: ' + ', '.join(available.keys())
                )
            cleaned_args = tuple(
                str(arg).strip() for arg in (args or []) if isinstance(arg, str) and arg.strip()
            )
            action_sink.append(
                DiscoverWorkspaceAction(
                    action='run_just_command', just_recipe=cleaned_recipe, just_args=cleaned_args
                )
            )
            display_cmd = (
                f'just {cleaned_recipe} {" ".join(cleaned_args)}'
                if cleaned_args
                else f'just {cleaned_recipe}'
            )
            if not cleaned_args and bool(matched.get('has_required_parameters')):
                params = ' '.join(str(parameter) for parameter in (matched.get('parameters') or ()))
                return (
                    f'Queued `{display_cmd}` in a new IDE terminal tab '
                    f'(pre-filled for required arguments: {params}).'
                )
            return f'Queued `{display_cmd}` to run in a new IDE terminal tab.'

    return [UpdateSpecTool, ManagePlanTool, TriggerIdeActionTool, RunJustCommandTool]
