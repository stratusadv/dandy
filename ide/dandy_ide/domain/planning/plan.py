import uuid
from dataclasses import dataclass, field

from dandy_ide.domain.exceptions import (
    DeviationUnacknowledgedUsageError,
    EntityNotFoundUsageError,
    InvalidPlanUsageError,
)
from dandy_ide.domain.planning.deviation import Deviation
from dandy_ide.domain.planning.status import WorkStatus, is_legacy_archived_status, parse_status
from dandy_ide.domain.planning.task import Task
from dandy_ide.domain.planning.timing import WorkTiming
from dandy_ide.domain.serialization import JsonObject

PLAN_APPROVAL_DELAY_SECONDS = 5.0
MAX_SENTINEL_RETRIES = 2


@dataclass
class Plan:
    id: str
    name: str
    planned_state: str = ''
    status: WorkStatus = WorkStatus.PLANNING
    tasks: list[Task] = field(default_factory=list)
    selected_task_id: str | None = None
    generating_tasks: bool = False
    archived: bool = False
    approval_countdown: float = 0.0
    steering_notes: list[str] = field(default_factory=list)
    checkpoint_sha: str = ''
    verifying: bool = False
    sentinel_retries: int = 0
    sentinel_summary: str = ''
    timing: WorkTiming = field(default_factory=WorkTiming)

    @classmethod
    def create(cls, name: str, planned_state: str = '') -> 'Plan':
        cleaned_name = name.strip()
        if not cleaned_name:
            error_message = 'Plan name cannot be empty'
            raise ValueError(error_message)
        return cls(
            id=uuid.uuid4().hex[:12],
            name=cleaned_name,
            planned_state=planned_state.strip(),
            status=WorkStatus.PLANNING,
            timing=WorkTiming.created_now(),
        )

    @property
    def is_valid(self) -> bool:
        return bool(self.name.strip() and self.planned_state.strip())

    @property
    def active_tasks(self) -> list[Task]:
        return [task for task in self.tasks if not task.archived]

    @property
    def archived_tasks(self) -> list[Task]:
        return [task for task in self.tasks if task.archived]

    @property
    def archived_task_count(self) -> int:
        return len(self.archived_tasks)

    def visible_tasks(self, include_archived: bool = False) -> list[Task]:
        if include_archived:
            return self.active_tasks + self.archived_tasks
        return self.active_tasks

    @property
    def selected_task(self) -> Task | None:
        if self.selected_task_id is not None:
            for task in self.tasks:
                if task.id == self.selected_task_id:
                    return task
        active = self.active_tasks
        return active[0] if active else None

    def reconcile_selection(self, include_archived: bool) -> None:
        visible = self.visible_tasks(include_archived=include_archived)
        if not visible:
            self.selected_task_id = None
            return
        if self.selected_task_id is not None and any(
            task.id == self.selected_task_id for task in visible
        ):
            return
        self.selected_task_id = visible[0].id

    @property
    def all_deviations(self) -> list[tuple[Task, Deviation]]:
        return [(task, deviation) for task in self.active_tasks for deviation in task.deviations]

    @property
    def unacknowledged_deviations(self) -> list[tuple[Task, Deviation]]:
        return [(task, dev) for task, dev in self.all_deviations if not dev.acknowledged]

    @property
    def has_unacknowledged_deviations(self) -> bool:
        return any(task.has_unacknowledged_deviations for task in self.active_tasks)

    @property
    def can_complete(self) -> bool:
        return not self.has_unacknowledged_deviations

    @property
    def completed_task_count(self) -> int:
        return sum(1 for task in self.active_tasks if task.status == WorkStatus.COMPLETE)

    @property
    def active_task_count(self) -> int:
        return sum(1 for task in self.active_tasks if task.status == WorkStatus.IN_PROGRESS)

    def archive(self) -> None:
        self.archived = True

    def unarchive(self) -> None:
        self.archived = False

    def set_archived(self, archived: bool) -> None:
        self.archived = archived

    def update(self, name: str | None = None, planned_state: str | None = None) -> None:
        if name is not None:
            cleaned = name.strip()
            if cleaned:
                self.name = cleaned
        if planned_state is not None:
            self.planned_state = planned_state.strip()

    def set_status(self, status: WorkStatus) -> None:
        if status == WorkStatus.COMPLETE and self.has_unacknowledged_deviations:
            count = len(self.unacknowledged_deviations)
            error_message = (
                f'Cannot mark plan complete: {count} deviation(s) require acknowledgement'
            )
            raise DeviationUnacknowledgedUsageError(error_message)
        self.status = status

    def add_task(self, instructions: str) -> Task:
        if not self.is_valid:
            error_message = 'Plan must have a name and planned state before adding tasks'
            raise InvalidPlanUsageError(error_message)
        task = Task.create(instructions)
        self.tasks.append(task)
        self.selected_task_id = task.id
        return task

    def select_task(self, task_id: str) -> Task:
        task = self.find_task(task_id)
        self.selected_task_id = task.id
        return task

    def find_task(self, task_id: str) -> Task:
        for task in self.tasks:
            if task.id == task_id:
                return task
        error_message = f'task not found: {task_id}'
        raise EntityNotFoundUsageError(error_message)

    def task_index(self, task_id: str) -> int:
        for index, task in enumerate(self.tasks):
            if task.id == task_id:
                return index
        error_message = f'task not found: {task_id}'
        raise EntityNotFoundUsageError(error_message)

    def promote_task(self, task_id: str) -> bool:
        index = self.task_index(task_id)
        if self.tasks[index].archived:
            return False
        previous_active_index = next(
            (
                candidate
                for candidate in range(index - 1, -1, -1)
                if not self.tasks[candidate].archived
            ),
            None,
        )
        if previous_active_index is None:
            return False
        self.tasks[previous_active_index], self.tasks[index] = (
            self.tasks[index],
            self.tasks[previous_active_index],
        )
        return True

    def demote_task(self, task_id: str) -> bool:
        index = self.task_index(task_id)
        if self.tasks[index].archived:
            return False
        next_active_index = next(
            (
                candidate
                for candidate in range(index + 1, len(self.tasks))
                if not self.tasks[candidate].archived
            ),
            None,
        )
        if next_active_index is None:
            return False
        self.tasks[next_active_index], self.tasks[index] = (
            self.tasks[index],
            self.tasks[next_active_index],
        )
        return True

    def remove_task(self, task_id: str) -> None:
        for index, task in enumerate(self.tasks):
            if task.id == task_id:
                del self.tasks[index]
                if self.selected_task_id == task_id:
                    active = self.active_tasks
                    self.selected_task_id = (
                        active[min(index, len(active) - 1)].id if active else None
                    )
                return
        error_message = f'task not found: {task_id}'
        raise EntityNotFoundUsageError(error_message)

    def add_steering_note(self, note: str) -> str:
        cleaned = note.strip()
        if cleaned:
            self.steering_notes.append(cleaned)
        return cleaned

    def drain_steering_notes(self) -> tuple[str, ...]:
        drained = tuple(self.steering_notes)
        self.steering_notes.clear()
        return drained

    def next_queued_task(self) -> Task | None:
        for task in self.active_tasks:
            if task.status in (WorkStatus.PLANNING, WorkStatus.REVIEWING, WorkStatus.APPROVED):
                return task
        return None

    def to_dict(self) -> JsonObject:
        return {
            'id': self.id,
            'name': self.name,
            'planned_state': self.planned_state,
            'status': self.status.value,
            'tasks': [task.to_dict() for task in self.tasks],
            'selected_task_id': self.selected_task_id,
            'archived': self.archived,
            'checkpoint_sha': self.checkpoint_sha,
            **(
                {'sentinel_summary': self.sentinel_summary} if self.sentinel_summary.strip() else {}
            ),
            **({'timing': self.timing.to_dict()} if self.timing.has_data else {}),
        }

    @classmethod
    def from_dict(cls, data: JsonObject) -> 'Plan':
        raw_tasks = data.get('tasks')
        tasks = [
            Task.from_dict(item)
            for item in (raw_tasks if isinstance(raw_tasks, list) else [])
            if isinstance(item, dict)
        ]
        raw_status = data.get('status')
        legacy_archived = is_legacy_archived_status(raw_status)
        status = (
            WorkStatus.COMPLETE
            if legacy_archived
            else parse_status(raw_status, WorkStatus.PLANNING)
        )
        if status == WorkStatus.IN_PROGRESS:
            status = WorkStatus.HALTED
        archived = bool(data.get('archived', False)) or legacy_archived
        approval_countdown = (
            PLAN_APPROVAL_DELAY_SECONDS if status == WorkStatus.APPROVED and not archived else 0.0
        )
        selected_task_id = data.get('selected_task_id')
        raw_checkpoint = data.get('checkpoint_sha')
        checkpoint_sha = str(raw_checkpoint).strip() if isinstance(raw_checkpoint, str) else ''
        raw_sentinel_summary = data.get('sentinel_summary')
        sentinel_summary = (
            raw_sentinel_summary.strip() if isinstance(raw_sentinel_summary, str) else ''
        )
        parsed_timing = WorkTiming.from_dict(data.get('timing'))
        plan = cls(
            id=str(data.get('id') or uuid.uuid4().hex[:12]),
            name=str(data.get('name') or ''),
            planned_state=str(data.get('planned_state') or ''),
            status=status,
            tasks=tasks,
            selected_task_id=str(selected_task_id) if isinstance(selected_task_id, str) else None,
            archived=archived,
            approval_countdown=approval_countdown,
            checkpoint_sha=checkpoint_sha,
            sentinel_summary=sentinel_summary,
            timing=parsed_timing,
        )
        if plan.selected_task_id and not any(t.id == plan.selected_task_id for t in plan.tasks):
            active = plan.active_tasks
            plan.selected_task_id = active[0].id if active else None
        active_tasks = plan.active_tasks
        if (
            bool(active_tasks)
            and all(task.status == WorkStatus.COMPLETE for task in active_tasks)
            and plan.has_unacknowledged_deviations
            and plan.status in (WorkStatus.HALTED, WorkStatus.REVIEWING, WorkStatus.IN_PROGRESS)
        ):
            plan.status = WorkStatus.ATTENTION
        return plan
