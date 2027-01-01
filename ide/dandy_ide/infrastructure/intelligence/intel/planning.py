from __future__ import annotations

from pydantic import model_validator

from dandy import BaseIntel


class QuestionDraftIntel(BaseIntel):
    question: str
    context: str = ''
    options: list[str] = []


class SpecClassificationIntel(BaseIntel):
    is_quick: bool = False
    spec_name: str = ''
    end_state: str = ''
    reason: str = ''
    questions: list[QuestionDraftIntel] = []


class ZeroStateIntel(BaseIntel):
    spec_name: str = ''
    end_state: str = ''
    facts: list[str]
    questions: list[QuestionDraftIntel] = []
    criteria: list[str] = []


class SpecQuestionsIntel(BaseIntel):
    questions: list[QuestionDraftIntel] = []


class TensionDraftIntel(BaseIntel):
    kind: str = 'blind_spot'
    claim: str = ''
    evidence: list[str] = []
    proposed_end_state: str = ''
    proposed_criteria: list[str] = []


class SpecTensionsIntel(BaseIntel):
    tensions: list[TensionDraftIntel] = []


class CriteriaSuggestionIntel(BaseIntel):
    criteria: list[str] = []


class PlanDraftIntel(BaseIntel):
    name: str
    planned_state: str
    tasks: list[str]


class PlansAndTasksIntel(BaseIntel):
    plans: list[PlanDraftIntel]
    already_complete: bool = False

    @model_validator(mode='after')
    def _require_plans_unless_already_complete(self) -> PlansAndTasksIntel:
        if not self.already_complete and not self.plans:
            error_message = (
                'plans must contain at least one concrete plan with tasks when '
                'already_complete is false.'
            )
            raise ValueError(error_message)
        return self


class PlanTasksIntel(BaseIntel):
    tasks: list[str]


class DeviationFixPlanIntel(BaseIntel):
    has_fix: bool = True
    reason: str = ''
    plan: PlanDraftIntel | None = None
