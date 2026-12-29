import uuid
from dataclasses import dataclass, field

from dandy_ide.domain.exceptions import EntityNotFoundUsageError
from dandy_ide.domain.planning.deviation import Deviation
from dandy_ide.domain.planning.status import WorkStatus, is_legacy_archived_status, parse_status
from dandy_ide.domain.planning.timing import WorkTiming
from dandy_ide.domain.serialization import JsonObject


@dataclass(frozen=True)
class TaskBrief:
    summary: str
    file_stamps: tuple[tuple[str, int, int], ...] = ()
    suggested_tests: tuple[str, ...] = ()


@dataclass
class Task:
    id: str
    instructions: str
    status: WorkStatus = WorkStatus.PLANNING
    deviations: list[Deviation] = field(default_factory=list)
    run_id: str | None = None
    output: str = ''
    archived: bool = False
    brief: TaskBrief | None = None
    scouting: bool = False
    timing: WorkTiming = field(default_factory=WorkTiming)

    @classmethod
    def create(cls, instructions: str) -> 'Task':
        cleaned = instructions.strip()
        if not cleaned:
            error_message = 'Task instructions cannot be empty'
            raise ValueError(error_message)
        return cls(
            id=uuid.uuid4().hex[:12],
            instructions=cleaned,
            status=WorkStatus.PLANNING,
            timing=WorkTiming.created_now(),
        )

    @property
    def unacknowledged_deviations(self) -> list[Deviation]:
        return [d for d in self.deviations if not d.acknowledged]

    @property
    def has_unacknowledged_deviations(self) -> bool:
        return any(not d.acknowledged for d in self.deviations)

    def archive(self) -> None:
        self.archived = True

    def unarchive(self) -> None:
        self.archived = False

    def set_archived(self, archived: bool) -> None:
        self.archived = archived

    def update(self, instructions: str) -> None:
        cleaned = instructions.strip()
        if not cleaned:
            error_message = 'Task instructions cannot be empty'
            raise ValueError(error_message)
        if cleaned != self.instructions:
            self.brief = None
            self.scouting = False
        self.instructions = cleaned

    def clear_brief(self) -> None:
        self.brief = None
        self.scouting = False

    def record_deviation(self, summary: str) -> Deviation:
        cleaned = summary.strip()
        if not cleaned:
            error_message = 'Deviation summary cannot be empty'
            raise ValueError(error_message)
        deviation = Deviation.create(cleaned)
        self.deviations.append(deviation)
        return deviation

    def acknowledge_deviation(self, deviation_id: str) -> Deviation:
        for deviation in self.deviations:
            if deviation.id == deviation_id:
                deviation.acknowledge()
                return deviation
        error_message = f'deviation not found: {deviation_id}'
        raise EntityNotFoundUsageError(error_message)

    def unacknowledge_deviation(self, deviation_id: str) -> Deviation:
        for deviation in self.deviations:
            if deviation.id == deviation_id:
                deviation.unacknowledge()
                return deviation
        error_message = f'deviation not found: {deviation_id}'
        raise EntityNotFoundUsageError(error_message)

    def acknowledge_all_deviations(self) -> int:
        count = 0
        for deviation in self.deviations:
            if not deviation.acknowledged:
                deviation.acknowledge()
                count += 1
        return count

    def to_dict(self) -> JsonObject:
        return {
            'id': self.id,
            'instructions': self.instructions,
            'status': self.status.value,
            'deviations': [d.to_dict() for d in self.deviations],
            'output': self.output,
            'archived': self.archived,
            **({'timing': self.timing.to_dict()} if self.timing.has_data else {}),
        }

    @classmethod
    def from_dict(cls, data: JsonObject) -> 'Task':
        raw_deviations = data.get('deviations')
        deviations = [
            Deviation.from_dict(item)
            for item in (raw_deviations if isinstance(raw_deviations, list) else [])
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
        return cls(
            id=str(data.get('id') or uuid.uuid4().hex[:12]),
            instructions=str(data.get('instructions') or ''),
            status=status,
            deviations=deviations,
            run_id=None,
            output=str(data.get('output') or ''),
            archived=archived,
            timing=WorkTiming.from_dict(data.get('timing')),
        )
