from pathlib import Path

from dandy import Bot
from dandy.shared.settings.load import get_agent_llm_config
from dandy_ide.infrastructure.intelligence.intel.planning import (
    CriteriaSuggestionIntel,
    DeviationFixPlanIntel,
    PlansAndTasksIntel,
    PlanTasksIntel,
    SpecClassificationIntel,
    SpecQuestionsIntel,
    ZeroStateIntel,
)
from dandy_ide.infrastructure.intelligence.prompts.planning_prompts import (
    classify_spec_prompt,
    deviation_fix_plan_prompt,
    plan_tasks_prompt,
    plans_and_tasks_prompt,
    spec_questions_prompt,
    suggest_criteria_prompt,
    zero_state_prompt,
)


class _ConfiguredStructuredBot(Bot):
    cli_task: str = 'SIMPLE'

    def __init__(self, *, config_name: str | None = None, **kwargs: object) -> None:
        self._config_override = config_name
        super().__init__(**kwargs)

    def __post_init__(self) -> None:
        super().__post_init__()
        self.llm_config = (
            self._config_override
            if self._config_override is not None
            else get_agent_llm_config(self.cli_task)
        )


class SpecClassifierBot(_ConfiguredStructuredBot):
    cli_task = 'SIMPLE'
    intel_class = SpecClassificationIntel
    role = 'Engineering Triage Classifier & Spec Shaper'
    task = (
        'Convert free-form user input into a clear declarative end state and '
        'classify it as a Quick Spec or Full Spec against explicit scope criteria.'
    )

    def process(
        self,
        *,
        snapshot: str,
        end_state: str,
        spec_context: str = '',
        image_file_paths: list[Path] | None = None,
    ) -> SpecClassificationIntel:
        return self.llm.prompt_to_intel(
            prompt=classify_spec_prompt(
                snapshot=snapshot, end_state=end_state, spec_context=spec_context
            ),
            intel_class=SpecClassificationIntel,
            image_file_paths=image_file_paths or None,
        )


class ZeroStateBot(_ConfiguredStructuredBot):
    cli_task = 'THINKING'
    intel_class = ZeroStateIntel
    role = 'Senior Software Architect & Project Analyst'
    task = (
        'Shape free-form user input into a clear desired end state, concise spec '
        'name, and concrete zero-state facts grounded in the project snapshot.'
    )

    def process(
        self,
        *,
        snapshot: str,
        end_state: str,
        spec_context: str = '',
        image_file_paths: list[Path] | None = None,
    ) -> ZeroStateIntel:
        return self.llm.prompt_to_intel(
            prompt=zero_state_prompt(
                snapshot=snapshot, end_state=end_state, spec_context=spec_context
            ),
            intel_class=ZeroStateIntel,
            image_file_paths=image_file_paths or None,
        )


class SpecQuestionsBot(_ConfiguredStructuredBot):
    cli_task = 'THINKING'
    intel_class = SpecQuestionsIntel
    role = 'Senior Product Engineer & Specification Reviewer'
    task = (
        'Ask clarifying questions ONLY for genuine user-owned decisions that are '
        'impossible to discover from the codebase, conventions, or existing answers; '
        'default to returning an empty list whenever the spec is actionable.'
    )
    guidelines = (
        'Return `[]` by default. Only raise a question when a user-facing behavior, '
        'scope boundary, business rule, or external contract genuinely cannot be '
        'inferred from the repository or prior decisions. Never ask about internal '
        'implementation details, naming, file layout, or minor defaults.'
    )

    def process(
        self,
        *,
        snapshot: str,
        end_state: str,
        zero_state: list[str],
        existing_questions: list[tuple[str, str | None]],
        spec_context: str = '',
        is_followup: bool = False,
        image_file_paths: list[Path] | None = None,
    ) -> SpecQuestionsIntel:
        return self.llm.prompt_to_intel(
            prompt=spec_questions_prompt(
                snapshot=snapshot,
                end_state=end_state,
                zero_state=zero_state,
                existing_questions=existing_questions,
                spec_context=spec_context,
                is_followup=is_followup,
            ),
            intel_class=SpecQuestionsIntel,
            image_file_paths=image_file_paths or None,
        )


class CriteriaSuggestionBot(_ConfiguredStructuredBot):
    cli_task = 'SIMPLE'
    intel_class = CriteriaSuggestionIntel
    role = 'Senior QA & Specification Engineer'
    task = 'Draft concise, verifiable completion criteria incorporating user decisions.'

    def process(
        self,
        *,
        snapshot: str,
        end_state: str,
        zero_state: list[str],
        decisions: list[tuple[str, str]],
        existing_criteria: list[str],
        spec_context: str = '',
        image_file_paths: list[Path] | None = None,
    ) -> CriteriaSuggestionIntel:
        return self.llm.prompt_to_intel(
            prompt=suggest_criteria_prompt(
                snapshot=snapshot,
                end_state=end_state,
                zero_state=zero_state,
                decisions=decisions,
                existing_criteria=existing_criteria,
                spec_context=spec_context,
            ),
            intel_class=CriteriaSuggestionIntel,
            image_file_paths=image_file_paths or None,
        )


class PlansAndTasksBot(_ConfiguredStructuredBot):
    cli_task = 'THINKING'
    intel_class = PlansAndTasksIntel
    role = 'Senior Software Architect & Back Planner'
    task = (
        'Produce ordered implementation plans separated by concern and whatever concrete '
        'tasks each plan genuinely needs, grounded in the codebase.'
    )
    guidelines = (
        'Bias strongly toward minimalism: default to 1 focused plan (1-3 concise tasks) '
        'whenever one cohesive pass covers the spec. Only split into multiple plans for '
        'genuinely independent subsystems or checkpoints, and never create standalone '
        'testing, verification, or polish plans — Sentinel and the Criteria Validator '
        'handle verification and draft follow-up plans automatically if anything is missed.'
    )

    def process(
        self,
        *,
        snapshot: str,
        end_state: str,
        criteria: list[str],
        zero_state: list[str],
        decisions: list[tuple[str, str]] | None = None,
        spec_context: str = '',
        image_file_paths: list[Path] | None = None,
    ) -> PlansAndTasksIntel:
        return self.llm.prompt_to_intel(
            prompt=plans_and_tasks_prompt(
                snapshot=snapshot,
                end_state=end_state,
                criteria=criteria,
                zero_state=zero_state,
                decisions=decisions,
                spec_context=spec_context,
            ),
            intel_class=PlansAndTasksIntel,
            image_file_paths=image_file_paths or None,
        )


class PlanTasksBot(_ConfiguredStructuredBot):
    cli_task = 'THINKING'
    intel_class = PlanTasksIntel
    role = 'Senior Software Engineer & Task Planner'
    task = 'Break a plan into whatever ordered, concrete, verifiable tasks it genuinely needs.'
    guidelines = (
        'Use as many or as few tasks as the plan truly requires to reach its planned state '
        'cleanly — avoid artificial splitting or fixed task counts.'
    )

    def process(
        self,
        *,
        snapshot: str,
        end_state: str,
        plan_name: str,
        planned_state: str,
        decisions: list[tuple[str, str]] | None = None,
        spec_context: str = '',
        image_file_paths: list[Path] | None = None,
    ) -> PlanTasksIntel:
        return self.llm.prompt_to_intel(
            prompt=plan_tasks_prompt(
                snapshot=snapshot,
                end_state=end_state,
                plan_name=plan_name,
                planned_state=planned_state,
                decisions=decisions,
                spec_context=spec_context,
            ),
            intel_class=PlanTasksIntel,
            image_file_paths=image_file_paths or None,
        )


class DeviationFixPlanBot(_ConfiguredStructuredBot):
    cli_task = 'THINKING'
    intel_class = DeviationFixPlanIntel
    role = 'Senior Software Architect & Remediation Planner'
    task = (
        'Assess a recorded task deviation and draft a focused remediation plan with concrete '
        'tasks when fixable, or report that there is nothing to fix.'
    )
    guidelines = (
        'Only propose a fix plan when the deviation represents a concrete defect, skipped '
        'requirement, workaround, or divergence worth correcting. If there is nothing to fix, '
        'return `has_fix=false` with a concise `reason` and `plan=null`.'
    )

    def process(
        self,
        *,
        snapshot: str,
        spec_end_state: str,
        plan_name: str,
        plan_planned_state: str,
        task_instructions: str,
        deviation_summary: str,
        task_output: str = '',
        zero_state: list[str] | None = None,
        decisions: list[tuple[str, str]] | None = None,
        spec_context: str = '',
        image_file_paths: list[Path] | None = None,
    ) -> DeviationFixPlanIntel:
        return self.llm.prompt_to_intel(
            prompt=deviation_fix_plan_prompt(
                snapshot=snapshot,
                spec_end_state=spec_end_state,
                plan_name=plan_name,
                plan_planned_state=plan_planned_state,
                task_instructions=task_instructions,
                deviation_summary=deviation_summary,
                task_output=task_output,
                zero_state=zero_state,
                decisions=decisions,
                spec_context=spec_context,
            ),
            intel_class=DeviationFixPlanIntel,
            image_file_paths=image_file_paths or None,
        )
