from dandy.domain.tool.tool import BaseTool
from dandy_ide.domain.agent import GeneratedPlanDraft, GeneratedSpecDraft


def build_workspace_draft_tools(
    spec_sink: list[GeneratedSpecDraft], plan_sink: list[GeneratedPlanDraft]
) -> list[type]:
    class CreateSpecTool(BaseTool):
        name = 'create_spec'
        description = (
            'Create a new Dandy IDE Specification when explicitly instructed by the user. '
            'Keep `end_state` focused on the desired outcome, and capture everything already '
            'researched or agreed in this conversation inside `context` (root cause, agreed '
            'approach, exact target files/symbols/line ranges, and settled constraints) so '
            'downstream planning and coding agents do not re-research the solution. '
            "Set `mode` to 'quick', 'full', or 'auto' (default 'auto'), optionally pass a "
            'concise `name`, verified `zero_state` facts, completion `criteria`, key '
            '`files` inspected, and `suggested_tests`.'
        )
        action_label = 'Drafting Spec'
        can_mutate_state = False
        can_affect_system = False

        def action_output(self, **kwargs: object) -> str:
            name = str(kwargs.get('name') or '').strip()
            end_state = str(kwargs.get('end_state') or '').strip()
            return (name or end_state)[:60] or 'New Spec'

        def handle(
            self,
            end_state: str,
            criteria: list[str] | None = None,
            name: str = '',
            mode: str = 'auto',
            context: str = '',
            zero_state: list[str] | None = None,
            files: list[str] | None = None,
            suggested_tests: list[str] | None = None,
        ) -> str:
            cleaned_end_state = str(end_state or '').strip()
            if not cleaned_end_state:
                return 'Error: end_state must be non-empty.'
            cleaned_name = str(name or '').strip()
            normalized_mode = str(mode or 'auto').strip().lower()
            if normalized_mode not in ('auto', 'quick', 'full'):
                normalized_mode = 'auto'
            cleaned_context = str(context or '').strip()
            cleaned_criteria = tuple(
                str(criterion).strip()
                for criterion in (criteria or [])
                if isinstance(criterion, str) and str(criterion).strip()
            )
            cleaned_zero_state = tuple(
                str(fact).strip()
                for fact in (zero_state or [])
                if isinstance(fact, str) and str(fact).strip()
            )
            cleaned_files = tuple(
                dict.fromkeys(
                    str(path).strip()
                    for path in (files or [])
                    if isinstance(path, str) and str(path).strip()
                )
            )
            cleaned_tests = tuple(
                dict.fromkeys(
                    str(test).strip()
                    for test in (suggested_tests or [])
                    if isinstance(test, str) and str(test).strip()
                )
            )
            spec_sink.append(
                GeneratedSpecDraft(
                    end_state=cleaned_end_state,
                    criteria=cleaned_criteria,
                    name=cleaned_name,
                    mode=normalized_mode,
                    context=cleaned_context,
                    zero_state=cleaned_zero_state,
                    files=cleaned_files,
                    suggested_tests=cleaned_tests,
                )
            )
            details: list[str] = []
            if normalized_mode != 'auto':
                details.append(f'{normalized_mode} mode')
            if cleaned_criteria:
                details.append(f'{len(cleaned_criteria)} criteria')
            if cleaned_context:
                details.append('with discovery context')
            if cleaned_files:
                details.append(f'{len(cleaned_files)} file(s)')
            detail_str = ', '.join(details) if details else '0 criteria'
            label = cleaned_name or cleaned_end_state[:80]
            return f'Queued Specification ({detail_str}): {label}'

    class CreatePlanTool(BaseTool):
        name = 'create_plan'
        description = (
            'Create a new Dandy IDE Plan (in Planning status, awaiting user approval) '
            'under the selected Specification (or a specific `spec_id`) when explicitly '
            'instructed by the user. Provide a concise `name`, clear `planned_state`, '
            'and ordered `tasks`.'
        )
        action_label = 'Drafting Plan'
        can_mutate_state = False
        can_affect_system = False

        def action_output(self, **kwargs: object) -> str:
            name = str(kwargs.get('name') or '').strip()
            return name[:60] or 'New Plan'

        def handle(
            self,
            name: str,
            planned_state: str = '',
            tasks: list[str] | None = None,
            spec_id: str = '',
        ) -> str:
            cleaned_name = name.strip()
            if not cleaned_name:
                return 'Error: plan name must be non-empty.'
            cleaned_state = planned_state.strip() or f'Complete {cleaned_name}'
            cleaned_tasks = tuple(str(task).strip() for task in (tasks or []) if str(task).strip())
            cleaned_spec_id = str(spec_id or '').strip()
            plan_sink.append(
                GeneratedPlanDraft(
                    name=cleaned_name,
                    planned_state=cleaned_state,
                    tasks=cleaned_tasks,
                    spec_id=cleaned_spec_id,
                )
            )
            return (
                f"Queued Plan '{cleaned_name}' ({len(cleaned_tasks)} task(s)); "
                'it will remain in Planning status until approved.'
            )

    return [CreateSpecTool, CreatePlanTool]
