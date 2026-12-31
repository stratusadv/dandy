import uuid
from dataclasses import dataclass, field

from dandy_ide.domain.exceptions import EntityNotFoundUsageError, InvalidSpecificationUsageError
from dandy_ide.domain.planning.classification import SpecKind, parse_spec_kind
from dandy_ide.domain.planning.deviation import Deviation
from dandy_ide.domain.planning.plan import Plan
from dandy_ide.domain.planning.question import SpecQuestion
from dandy_ide.domain.planning.status import WorkStatus, is_legacy_archived_status, parse_status
from dandy_ide.domain.planning.task import Task
from dandy_ide.domain.planning.tension import (
    TENSION_RESOLUTION_ADOPTED,
    TENSION_RESOLUTION_COUNTERED,
    SpecTension,
)
from dandy_ide.domain.planning.timing import WorkTiming
from dandy_ide.domain.serialization import JsonObject


@dataclass
class Specification:
    id: str
    end_state: str
    name: str = ''
    name_customized: bool = False
    criteria: list[str] = field(default_factory=list)
    zero_state: list[str] = field(default_factory=list)
    zero_state_ready: bool = False
    zero_state_working: bool = False
    generating_plans: bool = False
    status: WorkStatus = WorkStatus.PLANNING
    plans: list[Plan] = field(default_factory=list)
    selected_plan_id: str | None = None
    archived: bool = False
    completed_criteria: list[int] = field(default_factory=list)
    validating_criteria: bool = False
    kind: SpecKind = SpecKind.FULL
    classifying: bool = False
    classification_reason: str = ''
    questions: list[SpecQuestion] = field(default_factory=list)
    asking_questions: bool = False
    tensions: list[SpecTension] = field(default_factory=list)
    checking_tensions: bool = False
    suggesting_criteria: bool = False
    pending_quick_approval: bool = False
    context: str = ''
    source_chat_id: str | None = None
    image_paths: list[str] = field(default_factory=list)
    file_paths: list[str] = field(default_factory=list)
    plan_search_query: str = ''
    completion_summary: str = ''
    timing: WorkTiming = field(default_factory=WorkTiming)

    @classmethod
    def create(
        cls,
        end_state: str,
        name: str = '',
        *,
        kind: SpecKind = SpecKind.FULL,
        context: str = '',
        source_chat_id: str | None = None,
        image_paths: list[str] | tuple[str, ...] = (),
        file_paths: list[str] | tuple[str, ...] = (),
    ) -> 'Specification':
        cleaned = end_state.strip()
        if not cleaned:
            error_message = 'Specification end state cannot be empty'
            raise ValueError(error_message)
        cleaned_name = name.strip()
        cleaned_chat_id = (
            source_chat_id.strip()
            if isinstance(source_chat_id, str) and source_chat_id.strip()
            else None
        )
        cleaned_images = list(
            dict.fromkeys(
                str(path).strip() for path in image_paths if isinstance(path, str) and path.strip()
            )
        )
        cleaned_files = list(
            dict.fromkeys(
                str(path).strip() for path in file_paths if isinstance(path, str) and path.strip()
            )
        )
        return cls(
            id=uuid.uuid4().hex[:12],
            end_state=cleaned,
            name=cleaned_name,
            name_customized=bool(cleaned_name),
            status=WorkStatus.PLANNING,
            kind=kind,
            context=context.strip(),
            source_chat_id=cleaned_chat_id,
            image_paths=cleaned_images,
            file_paths=cleaned_files,
            timing=WorkTiming.created_now(),
        )

    @property
    def is_quick(self) -> bool:
        return self.kind == SpecKind.QUICK

    def convert_to_full(self) -> None:
        self.kind = SpecKind.FULL
        self.classifying = False
        self.classification_reason = ''
        self.pending_quick_approval = False

    @property
    def default_name(self) -> str:
        first_line = self.end_state.splitlines()[0].strip() if self.end_state else 'Untitled Spec'
        return first_line[:64]

    @property
    def title(self) -> str:
        cleaned_name = self.name.strip()
        if cleaned_name:
            return cleaned_name[:64] + ('…' if len(cleaned_name) > 64 else '')
        first_line = self.end_state.splitlines()[0].strip() if self.end_state else 'Untitled Spec'
        return first_line[:64] + ('…' if len(first_line) > 64 else '')

    @property
    def can_revise(self) -> bool:
        return not self.archived and not self.plans and not self.generating_plans

    def update(
        self, *, name: str | None = None, end_state: str | None = None, context: str | None = None
    ) -> bool:
        if self.archived:
            error_message = 'Restore specification before editing'
            raise InvalidSpecificationUsageError(error_message)
        end_state_changed = False
        if end_state is not None:
            if not self.can_revise:
                error_message = 'Cannot edit end state after plans have been generated'
                raise InvalidSpecificationUsageError(error_message)
            cleaned_end = end_state.strip()
            if not cleaned_end:
                error_message = 'Specification end state cannot be empty'
                raise ValueError(error_message)
            end_state_changed = cleaned_end != self.end_state
            self.end_state = cleaned_end
        if name is not None:
            cleaned_name = name.strip()
            self.name = cleaned_name
            self.name_customized = bool(cleaned_name)
        if context is not None:
            self.context = context.strip()
        return end_state_changed

    def apply_generated_name(self, generated_name: str, *, force: bool = False) -> None:
        cleaned = ' '.join(generated_name.split()).strip(' "\'`.,:;!?')
        if not cleaned:
            return
        if force or not self.name_customized:
            self.name = cleaned
            if force:
                self.name_customized = False

    def apply_generated_end_state(self, generated_end_state: str) -> bool:
        cleaned = generated_end_state.strip()
        if not cleaned or not self.can_revise:
            return False
        if cleaned == self.end_state:
            return False
        self.end_state = cleaned
        return True

    @property
    def is_valid(self) -> bool:
        if self.is_quick:
            return bool(self.end_state.strip())
        return bool(
            self.end_state.strip() and self.criteria and self.zero_state_ready and self.zero_state
        )

    @property
    def open_plans(self) -> list[Plan]:
        return [
            plan for plan in self.plans if not plan.archived and plan.status != WorkStatus.COMPLETE
        ]

    @property
    def completed_plans(self) -> list[Plan]:
        return [
            plan for plan in self.plans if not plan.archived and plan.status == WorkStatus.COMPLETE
        ]

    @property
    def active_plans(self) -> list[Plan]:
        return [plan for plan in self.plans if not plan.archived]

    @property
    def archived_plans(self) -> list[Plan]:
        return [plan for plan in self.plans if plan.archived]

    @property
    def archived_plan_count(self) -> int:
        return len(self.archived_plans)

    def visible_plans(self, include_archived: bool = False) -> list[Plan]:
        ordered = self.open_plans + self.completed_plans
        if include_archived:
            ordered = ordered + self.archived_plans
        needle = self.plan_search_query.strip().lower()
        if not needle:
            return ordered
        return [
            plan
            for plan in ordered
            if needle in plan.name.lower()
            or needle in plan.planned_state.lower()
            or any(needle in task.instructions.lower() for task in plan.tasks)
        ]

    @property
    def selected_plan(self) -> Plan | None:
        if self.selected_plan_id is not None:
            for plan in self.plans:
                if plan.id == self.selected_plan_id:
                    return plan
        active = self.active_plans
        return active[0] if active else None

    def reconcile_selection(self, include_archived: bool) -> None:
        visible = self.visible_plans(include_archived=include_archived)
        if not visible:
            self.selected_plan_id = None
            return
        if self.selected_plan_id is not None and any(
            plan.id == self.selected_plan_id for plan in visible
        ):
            return
        self.selected_plan_id = visible[0].id

    @property
    def all_deviations(self) -> list[tuple[Plan, Task, Deviation]]:
        return [
            (plan, task, deviation)
            for plan in self.active_plans
            for task, deviation in plan.all_deviations
        ]

    @property
    def unacknowledged_deviations(self) -> list[tuple[Plan, Task, Deviation]]:
        return [
            (plan, task, deviation)
            for plan, task, deviation in self.all_deviations
            if not deviation.acknowledged
        ]

    @property
    def unacknowledged_deviation_count(self) -> int:
        return sum(len(plan.unacknowledged_deviations) for plan in self.active_plans)

    @property
    def first_checkpoint_sha(self) -> str:
        return next(
            (plan.checkpoint_sha for plan in self.active_plans if plan.checkpoint_sha.strip()), ''
        )

    @property
    def has_approval_countdown(self) -> bool:
        return any(
            plan.status == WorkStatus.APPROVED and plan.approval_countdown > 0.0
            for plan in self.active_plans
        )

    @property
    def active_countdown_seconds(self) -> float:
        return min(
            (
                plan.approval_countdown
                for plan in self.active_plans
                if plan.status == WorkStatus.APPROVED and plan.approval_countdown > 0.0
            ),
            default=0.0,
        )

    @property
    def active_steering_notes(self) -> list[str]:
        return [note for plan in self.active_plans for note in plan.steering_notes]

    @property
    def completed_plan_count(self) -> int:
        return sum(1 for plan in self.active_plans if plan.status == WorkStatus.COMPLETE)

    @property
    def completed_task_count(self) -> int:
        return sum(plan.completed_task_count for plan in self.active_plans)

    @property
    def total_task_count(self) -> int:
        return sum(len(plan.active_tasks) for plan in self.active_plans)

    @property
    def is_verifying_plan(self) -> bool:
        return any(plan.verifying for plan in self.active_plans)

    @property
    def is_executing(self) -> bool:
        return (
            self.generating_plans
            or self.validating_criteria
            or any(
                plan.status == WorkStatus.IN_PROGRESS or plan.verifying
                for plan in self.active_plans
            )
        )

    @property
    def can_approve(self) -> bool:
        if (
            self.archived
            or self.status == WorkStatus.COMPLETE
            or self.classifying
            or self.zero_state_working
            or self.asking_questions
            or self.suggesting_criteria
            or self.is_executing
            or self.has_unanswered_questions
            or self.has_approval_countdown
            or not self.is_valid
        ):
            return False
        if not self.active_plans:
            return True
        return any(plan.status != WorkStatus.COMPLETE for plan in self.active_plans)

    @property
    def unanswered_questions(self) -> list[SpecQuestion]:
        return [item for item in self.questions if not item.answered]

    @property
    def open_tensions(self) -> list[SpecTension]:
        return [item for item in self.tensions if item.is_open]

    @property
    def open_tension_count(self) -> int:
        return sum(1 for item in self.tensions if item.is_open)

    @property
    def has_open_tensions(self) -> bool:
        return any(item.is_open for item in self.tensions)

    def add_tension(
        self,
        kind: str,
        claim: str,
        *,
        evidence: tuple[str, ...] | list[str] = (),
        proposed_end_state: str = '',
        proposed_criteria: tuple[str, ...] | list[str] = (),
    ) -> SpecTension:
        cleaned_claim = ' '.join(claim.strip().split())
        lowered = cleaned_claim.lower()
        for existing in self.tensions:
            if existing.claim.lower() == lowered:
                return existing
        tension = SpecTension.create(
            kind,
            cleaned_claim,
            evidence=evidence,
            proposed_end_state=proposed_end_state,
            proposed_criteria=proposed_criteria,
        )
        self.tensions.append(tension)
        return tension

    def find_tension(self, tension_id: str) -> SpecTension:
        for item in self.tensions:
            if item.id == tension_id:
                return item
        error_message = f'tension not found: {tension_id}'
        raise EntityNotFoundUsageError(error_message)

    def adopt_tension(self, tension_id: str) -> SpecTension:
        tension = self.find_tension(tension_id)
        if tension.proposed_end_state.strip() and self.can_revise:
            self.end_state = tension.proposed_end_state.strip()
        for criterion in tension.proposed_criteria:
            cleaned = criterion.strip()
            if cleaned and not any(
                existing.lower() == cleaned.lower() for existing in self.criteria
            ):
                self.criteria.append(cleaned)
        tension.resolution = TENSION_RESOLUTION_ADOPTED
        return tension

    def counter_tension(self, tension_id: str, reason: str = '') -> SpecTension:
        tension = self.find_tension(tension_id)
        tension.resolution = TENSION_RESOLUTION_COUNTERED
        tension.counter_reason = reason.strip()
        return tension

    @property
    def answered_questions(self) -> list[SpecQuestion]:
        return [item for item in self.questions if item.answered]

    @property
    def unanswered_question_count(self) -> int:
        return sum(1 for item in self.questions if not item.answered)

    @property
    def has_unanswered_questions(self) -> bool:
        return any(not item.answered for item in self.questions)

    @property
    def decisions_summary(self) -> list[tuple[str, str]]:
        return [
            (item.question, item.answer)
            for item in self.questions
            if item.answered and item.answer is not None
        ]

    def add_question(
        self, question: str, *, context: str = '', options: tuple[str, ...] | list[str] = ()
    ) -> SpecQuestion:
        cleaned = question.strip()
        normalized = ' '.join(cleaned.split()).casefold()
        for existing in self.questions:
            if ' '.join(existing.question.split()).casefold() == normalized:
                return existing
        item = SpecQuestion.create(cleaned, context=context, options=options)
        self.questions.append(item)
        return item

    def find_question(self, question_id: str) -> SpecQuestion:
        for item in self.questions:
            if item.id == question_id:
                return item
        error_message = f'Question not found: {question_id}'
        raise EntityNotFoundUsageError(error_message)

    def answer_question(self, question_id: str, answer: str) -> SpecQuestion:
        item = self.find_question(question_id)
        item.answer_with(answer)
        return item

    def clear_unanswered_questions(self) -> None:
        self.questions = [item for item in self.questions if item.answered]

    @property
    def all_plans_complete(self) -> bool:
        active = self.active_plans
        return bool(active) and all(plan.status == WorkStatus.COMPLETE for plan in active)

    @property
    def all_criteria_complete(self) -> bool:
        if not self.criteria:
            return False
        completed = set(self.completed_criteria)
        return all(index in completed for index in range(len(self.criteria)))

    @property
    def can_validate_criteria(self) -> bool:
        return (
            not self.archived
            and not self.is_quick
            and not self.validating_criteria
            and bool(self.criteria)
            and not self.all_criteria_complete
            and self.all_plans_complete
            and self.unacknowledged_deviation_count == 0
        )

    @property
    def can_suggest_criteria(self) -> bool:
        return (
            not self.archived
            and not self.is_quick
            and self.can_revise
            and self.zero_state_ready
            and not self.classifying
            and not self.zero_state_working
            and not self.suggesting_criteria
        )

    def is_criterion_complete(self, index: int) -> bool:
        return index in self.completed_criteria

    def mark_criterion_complete(self, index: int, complete: bool = True) -> None:
        if index < 0 or index >= len(self.criteria):
            return
        if complete:
            if index not in self.completed_criteria:
                self.completed_criteria.append(index)
                self.completed_criteria.sort()
        elif index in self.completed_criteria:
            self.completed_criteria.remove(index)

    def archive(self) -> None:
        self.archived = True

    def unarchive(self) -> None:
        self.archived = False

    def set_archived(self, archived: bool) -> None:
        self.archived = archived

    def add_criterion(self, criterion: str) -> str:
        cleaned = criterion.strip()
        if not cleaned:
            error_message = 'Criterion cannot be empty'
            raise ValueError(error_message)
        self.criteria.append(cleaned)
        return cleaned

    def remove_criterion(self, index: int) -> str:
        if index < 0 or index >= len(self.criteria):
            error_message = f'criterion index out of range: {index}'
            raise IndexError(error_message)
        return self.criteria.pop(index)

    def begin_zero_state(self) -> None:
        self.zero_state.clear()
        self.zero_state_working = True
        self.zero_state_ready = False

    def complete_zero_state(self, facts: list[str]) -> None:
        self.zero_state = [fact.strip() for fact in facts if fact.strip()]
        self.zero_state_working = False
        self.zero_state_ready = bool(self.zero_state)

    def set_status(self, status: WorkStatus) -> None:
        self.status = status

    def add_plan(self, name: str, planned_state: str = '') -> Plan:
        if not self.is_valid:
            error_message = 'Specification must have end state, criteria, and completed zero state before adding plans'
            raise InvalidSpecificationUsageError(error_message)
        plan = Plan.create(name, planned_state)
        self.plans.append(plan)
        self.selected_plan_id = plan.id
        return plan

    def select_plan(self, plan_id: str) -> Plan:
        plan = self.find_plan(plan_id)
        self.selected_plan_id = plan.id
        return plan

    def find_plan(self, plan_id: str) -> Plan:
        for plan in self.plans:
            if plan.id == plan_id:
                return plan
        error_message = f'plan not found: {plan_id}'
        raise EntityNotFoundUsageError(error_message)

    def plan_index(self, plan_id: str) -> int:
        for index, plan in enumerate(self.plans):
            if plan.id == plan_id:
                return index
        error_message = f'plan not found: {plan_id}'
        raise EntityNotFoundUsageError(error_message)

    def promote_plan(self, plan_id: str) -> bool:
        index = self.plan_index(plan_id)
        plan = self.plans[index]
        if plan.archived or plan.status == WorkStatus.COMPLETE:
            return False
        previous_open_index = next(
            (
                candidate_index
                for candidate_index in range(index - 1, -1, -1)
                if not self.plans[candidate_index].archived
                and self.plans[candidate_index].status != WorkStatus.COMPLETE
            ),
            None,
        )
        if previous_open_index is None:
            return False
        self.plans[previous_open_index], self.plans[index] = (
            self.plans[index],
            self.plans[previous_open_index],
        )
        return True

    def demote_plan(self, plan_id: str) -> bool:
        index = self.plan_index(plan_id)
        plan = self.plans[index]
        if plan.archived or plan.status == WorkStatus.COMPLETE:
            return False
        next_open_index = next(
            (
                candidate_index
                for candidate_index in range(index + 1, len(self.plans))
                if not self.plans[candidate_index].archived
                and self.plans[candidate_index].status != WorkStatus.COMPLETE
            ),
            None,
        )
        if next_open_index is None:
            return False
        self.plans[next_open_index], self.plans[index] = (
            self.plans[index],
            self.plans[next_open_index],
        )
        return True

    def remove_plan(self, plan_id: str) -> None:
        index = self.plan_index(plan_id)
        del self.plans[index]
        if self.selected_plan_id == plan_id:
            active = self.active_plans
            self.selected_plan_id = active[min(index, len(active) - 1)].id if active else None

    def to_dict(self) -> JsonObject:
        return {
            'id': self.id,
            'name': self.name,
            'name_customized': self.name_customized,
            'end_state': self.end_state,
            'criteria': list(self.criteria),
            'zero_state': list(self.zero_state),
            'zero_state_ready': self.zero_state_ready,
            'status': self.status.value,
            'plans': [plan.to_dict() for plan in self.plans],
            'selected_plan_id': self.selected_plan_id,
            'archived': self.archived,
            'completed_criteria': list(self.completed_criteria),
            'kind': self.kind.value,
            'classification_reason': self.classification_reason,
            'questions': [item.to_dict() for item in self.questions],
            **({'tensions': [item.to_dict() for item in self.tensions]} if self.tensions else {}),
            'pending_quick_approval': self.pending_quick_approval,
            'context': self.context,
            'source_chat_id': self.source_chat_id,
            **({'image_paths': list(self.image_paths)} if self.image_paths else {}),
            **({'file_paths': list(self.file_paths)} if self.file_paths else {}),
            **(
                {'completion_summary': self.completion_summary}
                if self.completion_summary.strip()
                else {}
            ),
            **({'timing': self.timing.to_dict()} if self.timing.has_data else {}),
        }

    @classmethod
    def from_dict(cls, data: JsonObject) -> 'Specification':
        raw_criteria = data.get('criteria')
        raw_zero = data.get('zero_state')
        raw_plans = data.get('plans')
        criteria = [
            str(c)
            for c in (raw_criteria if isinstance(raw_criteria, list) else [])
            if str(c).strip()
        ]
        zero_state = [
            str(z) for z in (raw_zero if isinstance(raw_zero, list) else []) if str(z).strip()
        ]
        plans = [
            Plan.from_dict(item)
            for item in (raw_plans if isinstance(raw_plans, list) else [])
            if isinstance(item, dict)
        ]
        raw_status = data.get('status')
        legacy_archived = is_legacy_archived_status(raw_status)
        status = (
            WorkStatus.COMPLETE
            if legacy_archived
            else parse_status(raw_status, WorkStatus.PLANNING)
        )
        archived = bool(data.get('archived', False)) or legacy_archived
        raw_completed = data.get('completed_criteria')
        completed_criteria = sorted(
            {
                int(index)
                for index in (raw_completed if isinstance(raw_completed, list) else [])
                if isinstance(index, int) and 0 <= index < len(criteria)
            }
        )
        selected_plan_id = data.get('selected_plan_id')
        raw_name = data.get('name')
        parsed_name = str(raw_name).strip() if isinstance(raw_name, str) else ''
        name_customized = bool(data.get('name_customized', bool(parsed_name)))
        raw_reason = data.get('classification_reason')
        classification_reason = str(raw_reason).strip() if isinstance(raw_reason, str) else ''
        raw_questions = data.get('questions')
        questions = [
            SpecQuestion.from_dict(item)
            for item in (raw_questions if isinstance(raw_questions, list) else [])
            if isinstance(item, dict) and str(item.get('question') or '').strip()
        ]
        raw_tensions = data.get('tensions')
        tensions = [
            SpecTension.from_dict(item)
            for item in (raw_tensions if isinstance(raw_tensions, list) else [])
            if isinstance(item, dict) and str(item.get('claim') or '').strip()
        ]
        raw_context = data.get('context')
        parsed_context = raw_context.strip() if isinstance(raw_context, str) else ''
        raw_source_chat = data.get('source_chat_id')
        parsed_source_chat = (
            raw_source_chat.strip()
            if isinstance(raw_source_chat, str) and raw_source_chat.strip()
            else None
        )
        raw_images = data.get('image_paths')
        parsed_images = [
            str(item).strip()
            for item in (raw_images if isinstance(raw_images, list) else [])
            if isinstance(item, str) and item.strip()
        ]
        raw_files = data.get('file_paths')
        parsed_files = [
            str(item).strip()
            for item in (raw_files if isinstance(raw_files, list) else [])
            if isinstance(item, str) and item.strip()
        ]
        raw_completion_summary = data.get('completion_summary')
        parsed_completion_summary = (
            raw_completion_summary.strip() if isinstance(raw_completion_summary, str) else ''
        )
        parsed_timing = WorkTiming.from_dict(data.get('timing'))
        spec = cls(
            id=str(data.get('id') or uuid.uuid4().hex[:12]),
            end_state=str(data.get('end_state') or ''),
            name=parsed_name,
            name_customized=name_customized,
            criteria=criteria,
            zero_state=zero_state,
            zero_state_ready=bool(data.get('zero_state_ready', bool(zero_state))),
            status=status,
            plans=plans,
            selected_plan_id=str(selected_plan_id) if isinstance(selected_plan_id, str) else None,
            archived=archived,
            completed_criteria=completed_criteria,
            kind=parse_spec_kind(data.get('kind')),
            classification_reason=classification_reason,
            questions=questions,
            tensions=tensions,
            pending_quick_approval=bool(data.get('pending_quick_approval', False)),
            context=parsed_context,
            source_chat_id=parsed_source_chat,
            image_paths=parsed_images,
            file_paths=parsed_files,
            completion_summary=parsed_completion_summary,
            timing=parsed_timing,
        )
        if spec.selected_plan_id and not any(p.id == spec.selected_plan_id for p in spec.plans):
            active = spec.active_plans
            spec.selected_plan_id = active[0].id if active else None
        if not spec.archived:
            any_running = any(plan.status == WorkStatus.IN_PROGRESS for plan in spec.active_plans)
            any_attention = any(plan.status == WorkStatus.ATTENTION for plan in spec.active_plans)
            if (
                spec.has_unanswered_questions
                and spec.status in (WorkStatus.PLANNING, WorkStatus.IN_PROGRESS)
            ) or (any_attention and not any_running and spec.status == WorkStatus.IN_PROGRESS):
                spec.status = WorkStatus.ATTENTION
            elif (
                spec.status == WorkStatus.IN_PROGRESS
                and not any_running
                and spec.all_plans_complete
            ):
                if spec.unacknowledged_deviation_count > 0:
                    spec.status = WorkStatus.ATTENTION
                elif spec.is_quick or not spec.criteria or spec.all_criteria_complete:
                    spec.status = WorkStatus.COMPLETE
                else:
                    spec.status = WorkStatus.ATTENTION
        if spec.status == WorkStatus.IN_PROGRESS:
            spec.status = WorkStatus.HALTED
        return spec
