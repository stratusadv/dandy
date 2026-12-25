from dandy.application.coding.toolset import build_coding_toolset
from dandy.domain.tool.tool import BaseTool, ToolType
from dandy_ide.domain.agent import GeneratedPlanDraft


def build_validation_report_tools(
    criteria_count: int,
    verified_sink: list[int],
    plan_sink: list[GeneratedPlanDraft],
    evidence_sink: dict[int, str] | None = None,
) -> list[type[BaseTool]]:
    class MarkCriterionVerifiedTool(BaseTool):
        name = 'mark_criterion_verified'
        description = (
            'Record a 0-based completion criterion index as verified complete '
            'after checking concrete evidence in the repository or test suite.'
        )
        action_label = 'Verified Criterion'
        can_mutate_state = False
        can_affect_system = False

        def action_output(self, **kwargs: object) -> str:
            index = kwargs.get('index')
            return f'Criterion [{index}]'

        def handle(self, index: int, evidence: str = '') -> str:
            if isinstance(index, bool) or not isinstance(index, int):
                return 'Error: criterion `index` must be an integer.'
            if criteria_count <= 0 or index < 0 or index >= criteria_count:
                upper = max(0, criteria_count - 1)
                return f'Error: criterion index {index} is out of range (expected 0..{upper}).'
            cleaned_evidence = str(evidence or '').strip()
            if not cleaned_evidence:
                return (
                    'Error: provide concrete `evidence` (observed files, symbols, '
                    'diff lines, or test results) before marking a criterion verified.'
                )
            if evidence_sink is not None:
                evidence_sink[index] = cleaned_evidence
            if index in verified_sink:
                return f'Criterion [{index}] already recorded as verified.'
            verified_sink.append(index)
            verified_sink.sort()
            return f'Recorded criterion [{index}] as verified.'

    class ProposeFollowUpPlanTool(BaseTool):
        name = 'propose_follow_up_plan'
        description = (
            'Propose a follow-up Plan (created in Planning status awaiting user '
            'approval) to address one or more completion criteria that are still '
            'incomplete, missing, or failing verification.'
        )
        action_label = 'Drafting Follow-Up Plan'
        can_mutate_state = False
        can_affect_system = False

        def action_output(self, **kwargs: object) -> str:
            name = str(kwargs.get('name') or '').strip()
            return name[:60] or 'Follow-Up Plan'

        def handle(self, name: str, planned_state: str = '', tasks: list[str] | None = None) -> str:
            cleaned_name = str(name or '').strip()
            if not cleaned_name:
                return 'Error: follow-up plan `name` must be non-empty.'
            cleaned_state = str(planned_state or '').strip() or f'Complete {cleaned_name}'
            cleaned_tasks = tuple(
                str(task).strip()
                for task in (tasks or [])
                if isinstance(task, str) and str(task).strip()
            )
            if not cleaned_tasks:
                return 'Error: follow-up plan must include at least one concrete task in `tasks`.'
            plan_sink.append(
                GeneratedPlanDraft(
                    name=cleaned_name, planned_state=cleaned_state, tasks=cleaned_tasks
                )
            )
            return (
                f"Queued follow-up plan '{cleaned_name}' (Planning status) with "
                f'{len(cleaned_tasks)} task(s).'
            )

    return [MarkCriterionVerifiedTool, ProposeFollowUpPlanTool]


def build_validator_tools(
    *,
    vision_enabled: bool,
    criteria_count: int,
    verified_sink: list[int],
    plan_sink: list[GeneratedPlanDraft],
    evidence_sink: dict[int, str] | None = None,
) -> list[ToolType]:
    selected_tools = build_coding_toolset(
        read_only=True,
        include_web=False,
        include_browser=False,
        include_vision=vision_enabled,
        include_audio=False,
        include_run_tests=True,
        allow_custom_test_command=False,
    )
    selected_tools.extend(
        build_validation_report_tools(
            criteria_count=criteria_count,
            verified_sink=verified_sink,
            plan_sink=plan_sink,
            evidence_sink=evidence_sink,
        )
    )
    return selected_tools
