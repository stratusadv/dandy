from dandy_ide.domain.exceptions import EntityNotFoundUsageError
from dandy_ide.domain.planning.classification import SpecKind
from dandy_ide.domain.planning.plan import Plan
from dandy_ide.domain.planning.specification import Specification
from dandy_ide.domain.planning.status import WorkStatus
from dandy_ide.domain.planning.task import Task
from dandy_ide.domain.planning.tension import ProjectAxiom
from dandy_ide.domain.serialization import JsonObject


class SpecificationLibrary:
    def __init__(
        self,
        specifications: list[Specification] | None = None,
        selected_spec_id: str | None = None,
        axioms: list[ProjectAxiom] | None = None,
    ) -> None:
        self.specifications: list[Specification] = list(specifications or [])
        self.axioms: list[ProjectAxiom] = list(axioms or [])
        self.selected_spec_id: str | None = selected_spec_id
        self.search_query: str = ''
        if self.selected_spec_id is None and self.active_specs:
            self.selected_spec_id = self.active_specs[0].id
        elif self.selected_spec_id and not any(
            spec.id == self.selected_spec_id for spec in self.specifications
        ):
            self.selected_spec_id = self.active_specs[0].id if self.active_specs else None

    @property
    def open_specs(self) -> list[Specification]:
        return [
            spec
            for spec in self.specifications
            if not spec.archived and spec.status != WorkStatus.COMPLETE
        ]

    @property
    def completed_specs(self) -> list[Specification]:
        return [
            spec
            for spec in self.specifications
            if not spec.archived and spec.status == WorkStatus.COMPLETE
        ]

    @property
    def active_specs(self) -> list[Specification]:
        return self.open_specs + self.completed_specs

    @property
    def archived_specs(self) -> list[Specification]:
        return [spec for spec in self.specifications if spec.archived]

    @property
    def archived_spec_count(self) -> int:
        return len(self.archived_specs)

    def visible_specs(self, include_archived: bool = False) -> list[Specification]:
        ordered = self.active_specs + self.archived_specs if include_archived else self.active_specs
        needle = self.search_query.strip().lower()
        if not needle:
            return ordered
        return [
            spec
            for spec in ordered
            if needle in spec.title.lower()
            or needle in spec.name.lower()
            or needle in spec.end_state.lower()
            or any(needle in criterion.lower() for criterion in spec.criteria)
        ]

    @property
    def selected_spec(self) -> Specification | None:
        if self.selected_spec_id is not None:
            for spec in self.specifications:
                if spec.id == self.selected_spec_id:
                    return spec
        active = self.active_specs
        return active[0] if active else None

    def reconcile_selection(self, include_archived: bool) -> None:
        visible = self.visible_specs(include_archived=include_archived)
        if not visible:
            self.selected_spec_id = None
            return
        if self.selected_spec_id is not None and any(
            spec.id == self.selected_spec_id for spec in visible
        ):
            return
        self.selected_spec_id = visible[0].id

    @property
    def selected_plan(self) -> Plan | None:
        spec = self.selected_spec
        return spec.selected_plan if spec is not None else None

    @property
    def selected_task(self) -> Task | None:
        plan = self.selected_plan
        return plan.selected_task if plan is not None else None

    def create_spec(
        self,
        end_state: str,
        name: str = '',
        *,
        kind: SpecKind = SpecKind.FULL,
        context: str = '',
        source_chat_id: str | None = None,
        image_paths: list[str] | tuple[str, ...] = (),
        file_paths: list[str] | tuple[str, ...] = (),
    ) -> Specification:
        spec = Specification.create(
            end_state,
            name=name,
            kind=kind,
            context=context,
            source_chat_id=source_chat_id,
            image_paths=image_paths,
            file_paths=file_paths,
        )
        self.specifications.insert(0, spec)
        self.selected_spec_id = spec.id
        return spec

    def spec_index(self, spec_id: str) -> int:
        for index, spec in enumerate(self.specifications):
            if spec.id == spec_id:
                return index
        error_message = f'specification not found: {spec_id}'
        raise EntityNotFoundUsageError(error_message)

    def promote_spec(self, spec_id: str) -> bool:
        index = self.spec_index(spec_id)
        spec = self.specifications[index]
        if spec.archived or spec.status == WorkStatus.COMPLETE:
            return False
        previous_open_index = next(
            (
                candidate_index
                for candidate_index in range(index - 1, -1, -1)
                if not self.specifications[candidate_index].archived
                and self.specifications[candidate_index].status != WorkStatus.COMPLETE
            ),
            None,
        )
        if previous_open_index is None:
            return False
        self.specifications[previous_open_index], self.specifications[index] = (
            self.specifications[index],
            self.specifications[previous_open_index],
        )
        return True

    def demote_spec(self, spec_id: str) -> bool:
        index = self.spec_index(spec_id)
        spec = self.specifications[index]
        if spec.archived or spec.status == WorkStatus.COMPLETE:
            return False
        next_open_index = next(
            (
                candidate_index
                for candidate_index in range(index + 1, len(self.specifications))
                if not self.specifications[candidate_index].archived
                and self.specifications[candidate_index].status != WorkStatus.COMPLETE
            ),
            None,
        )
        if next_open_index is None:
            return False
        self.specifications[next_open_index], self.specifications[index] = (
            self.specifications[index],
            self.specifications[next_open_index],
        )
        return True

    def select_spec(self, spec_id: str) -> Specification:
        spec = self.find_spec(spec_id)
        self.selected_spec_id = spec.id
        return spec

    def find_spec(self, spec_id: str) -> Specification:
        for spec in self.specifications:
            if spec.id == spec_id:
                return spec
        error_message = f'specification not found: {spec_id}'
        raise EntityNotFoundUsageError(error_message)

    def remove_spec(self, spec_id: str) -> None:
        for index, spec in enumerate(self.specifications):
            if spec.id == spec_id:
                del self.specifications[index]
                if self.selected_spec_id == spec_id:
                    active = self.active_specs
                    self.selected_spec_id = (
                        active[min(index, len(active) - 1)].id if active else None
                    )
                return
        error_message = f'specification not found: {spec_id}'
        raise EntityNotFoundUsageError(error_message)

    def locate_plan(self, plan_id: str) -> tuple[Specification, Plan]:
        for spec in self.specifications:
            for plan in spec.plans:
                if plan.id == plan_id:
                    return spec, plan
        error_message = f'plan not found: {plan_id}'
        raise EntityNotFoundUsageError(error_message)

    def locate_task(self, task_id: str) -> tuple[Specification, Plan, Task]:
        for spec in self.specifications:
            for plan in spec.plans:
                for task in plan.tasks:
                    if task.id == task_id:
                        return spec, plan, task
        error_message = f'task not found: {task_id}'
        raise EntityNotFoundUsageError(error_message)

    def locate_deviation(self, deviation_id: str) -> tuple[Specification, Plan, Task, str]:
        for spec in self.specifications:
            for plan in spec.plans:
                for task in plan.tasks:
                    for dev in task.deviations:
                        if dev.id == deviation_id:
                            return spec, plan, task, dev.id
        error_message = f'deviation not found: {deviation_id}'
        raise EntityNotFoundUsageError(error_message)

    def locate_question(self, question_id: str) -> tuple[Specification, str]:
        for spec in self.specifications:
            for question in spec.questions:
                if question.id == question_id:
                    return spec, question.id
        error_message = f'question not found: {question_id}'
        raise EntityNotFoundUsageError(error_message)

    def locate_tension(self, tension_id: str) -> tuple[Specification, str]:
        for spec in self.specifications:
            for tension in spec.tensions:
                if tension.id == tension_id:
                    return spec, tension.id
        error_message = f'tension not found: {tension_id}'
        raise EntityNotFoundUsageError(error_message)

    def add_axiom(self, statement: str, *, source: str = 'manual') -> ProjectAxiom:
        cleaned = ' '.join(statement.strip().split())
        lowered = cleaned.lower()
        for existing in self.axioms:
            if existing.statement.lower() == lowered:
                return existing
        axiom = ProjectAxiom.create(cleaned, source=source)
        self.axioms.append(axiom)
        return axiom

    def remove_axiom(self, axiom_id: str) -> ProjectAxiom:
        for index, axiom in enumerate(self.axioms):
            if axiom.id == axiom_id:
                return self.axioms.pop(index)
        error_message = f'axiom not found: {axiom_id}'
        raise EntityNotFoundUsageError(error_message)

    @property
    def axiom_statements(self) -> list[str]:
        return [axiom.statement for axiom in self.axioms if axiom.statement.strip()]

    def to_dict(self) -> JsonObject:
        return {
            'specifications': [spec.to_dict() for spec in self.specifications],
            'selected_spec_id': self.selected_spec_id,
            **({'axioms': [axiom.to_dict() for axiom in self.axioms]} if self.axioms else {}),
        }

    @classmethod
    def from_dict(cls, data: JsonObject) -> 'SpecificationLibrary':
        raw_specs = data.get('specifications')
        specs = [
            Specification.from_dict(item)
            for item in (raw_specs if isinstance(raw_specs, list) else [])
            if isinstance(item, dict)
        ]
        raw_axioms = data.get('axioms')
        axioms = [
            ProjectAxiom.from_dict(item)
            for item in (raw_axioms if isinstance(raw_axioms, list) else [])
            if isinstance(item, dict) and str(item.get('statement') or '').strip()
        ]
        selected_spec_id = data.get('selected_spec_id')
        return cls(
            specifications=specs,
            selected_spec_id=str(selected_spec_id) if isinstance(selected_spec_id, str) else None,
            axioms=axioms,
        )
