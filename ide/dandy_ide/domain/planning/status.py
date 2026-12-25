from enum import StrEnum


class WorkStatus(StrEnum):
    PLANNING = 'planning'
    REVIEWING = 'reviewing'
    APPROVED = 'approved'
    IN_PROGRESS = 'in_progress'
    ATTENTION = 'attention'
    HALTED = 'halted'
    ERRORED = 'errored'
    COMPLETE = 'complete'

    @property
    def label(self) -> str:
        return STATUS_LABELS[self]


STATUS_LABELS: dict[WorkStatus, str] = {
    WorkStatus.PLANNING: 'Planning',
    WorkStatus.REVIEWING: 'Reviewing',
    WorkStatus.APPROVED: 'Approved',
    WorkStatus.IN_PROGRESS: 'In Progress',
    WorkStatus.ATTENTION: 'Attention',
    WorkStatus.HALTED: 'Halted',
    WorkStatus.ERRORED: 'Errored',
    WorkStatus.COMPLETE: 'Complete',
}

STATUS_ORDER: tuple[WorkStatus, ...] = tuple(WorkStatus)
MANUAL_STATUS_ORDER: tuple[WorkStatus, ...] = (
    WorkStatus.PLANNING,
    WorkStatus.REVIEWING,
    WorkStatus.APPROVED,
    WorkStatus.COMPLETE,
)


def is_legacy_archived_status(raw: object) -> bool:
    return isinstance(raw, str) and raw.strip().lower().replace(' ', '_') == 'archived'


def parse_status(raw: object, default: WorkStatus = WorkStatus.PLANNING) -> WorkStatus:
    if isinstance(raw, WorkStatus):
        return raw
    if isinstance(raw, str):
        normalized = raw.strip().lower().replace(' ', '_')
        if normalized in ('needs_attention', 'awaiting_input'):
            return WorkStatus.ATTENTION
        for status in WorkStatus:
            if status.value == normalized:
                return status
    return default


def next_status(current: WorkStatus) -> WorkStatus:
    index = STATUS_ORDER.index(current)
    return STATUS_ORDER[(index + 1) % len(STATUS_ORDER)]


def next_manual_status(current: WorkStatus) -> WorkStatus:
    if current not in MANUAL_STATUS_ORDER:
        return WorkStatus.PLANNING
    index = MANUAL_STATUS_ORDER.index(current)
    return MANUAL_STATUS_ORDER[(index + 1) % len(MANUAL_STATUS_ORDER)]
