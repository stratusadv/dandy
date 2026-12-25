import uuid
from dataclasses import dataclass
from datetime import datetime, UTC

from dandy_ide.domain.serialization import JsonObject


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec='seconds')


@dataclass
class Deviation:
    id: str
    summary: str
    acknowledged: bool = False
    created_at: str = ''

    def __post_init__(self) -> None:
        if not self.created_at:
            self.created_at = _utc_now()

    @classmethod
    def create(cls, summary: str) -> 'Deviation':
        cleaned = summary.strip()
        return cls(
            id=uuid.uuid4().hex[:12], summary=cleaned, acknowledged=False, created_at=_utc_now()
        )

    def acknowledge(self) -> None:
        self.acknowledged = True

    def unacknowledge(self) -> None:
        self.acknowledged = False

    def to_dict(self) -> JsonObject:
        return {
            'id': self.id,
            'summary': self.summary,
            'acknowledged': self.acknowledged,
            'created_at': self.created_at,
        }

    @classmethod
    def from_dict(cls, data: JsonObject) -> 'Deviation':
        return cls(
            id=str(data.get('id') or uuid.uuid4().hex[:12]),
            summary=str(data.get('summary') or ''),
            acknowledged=bool(data.get('acknowledged', False)),
            created_at=str(data.get('created_at') or _utc_now()),
        )
