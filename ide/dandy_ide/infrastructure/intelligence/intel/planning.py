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
    tasks: list[str] = []


class PlansAndTasksIntel(BaseIntel):
    plans: list[PlanDraftIntel] = []
    already_complete: bool = False


class PlanTasksIntel(BaseIntel):
    tasks: list[str]


class DeviationFixPlanIntel(BaseIntel):
    has_fix: bool = True
    reason: str = ''
    plan: PlanDraftIntel | None = None
