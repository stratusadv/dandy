from dataclasses import dataclass
from enum import StrEnum


class FeedbackEvent(StrEnum):
    PANEL_SWITCH = 'panel_switch'
    NAVIGATE = 'navigate'
    SELECT = 'select'
    CREATE = 'create'
    COMPLETE = 'complete'
    SPEC_COMPLETE = 'spec_complete'
    DEVIATION = 'deviation'
    ERROR = 'error'
    REORDER_UP = 'reorder_up'
    REORDER_DOWN = 'reorder_down'
    OPEN_OVERLAY = 'open_overlay'
    CLOSE_OVERLAY = 'close_overlay'
    TERMINAL_BELL = 'terminal_bell'


class NotificationKind(StrEnum):
    SPEC_COMPLETE = 'spec_complete'
    PLAN_COMPLETE = 'plan_complete'
    QUESTIONS_READY = 'questions_ready'
    DEVIATION = 'deviation'
    DISCOVER_REPLY = 'discover_reply'
    ERROR = 'error'


class NotificationUrgency(StrEnum):
    LOW = 'low'
    NORMAL = 'normal'
    CRITICAL = 'critical'


@dataclass(frozen=True)
class Notification:
    kind: NotificationKind
    title: str
    body: str
    urgency: NotificationUrgency = NotificationUrgency.NORMAL
