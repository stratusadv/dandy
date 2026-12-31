from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING
import uuid

if TYPE_CHECKING:
    from dandy_ide.domain.serialization import JsonObject

TENSION_KIND_CONTRADICTION = 'contradiction'
TENSION_KIND_DEEPER_ROOT = 'deeper_root'
TENSION_KIND_ALIEN_ANGLE = 'alien_angle'
TENSION_KIND_BLIND_SPOT = 'blind_spot'

TENSION_KINDS: tuple[str, ...] = (
    TENSION_KIND_CONTRADICTION,
    TENSION_KIND_DEEPER_ROOT,
    TENSION_KIND_ALIEN_ANGLE,
    TENSION_KIND_BLIND_SPOT,
)

TENSION_KIND_LABELS: dict[str, str] = {
    TENSION_KIND_CONTRADICTION: 'Contradiction',
    TENSION_KIND_DEEPER_ROOT: 'Deeper Root',
    TENSION_KIND_ALIEN_ANGLE: 'Alien Angle',
    TENSION_KIND_BLIND_SPOT: 'Blind Spot',
}

TENSION_RESOLUTION_OPEN = 'open'
TENSION_RESOLUTION_ADOPTED = 'adopted'
TENSION_RESOLUTION_COUNTERED = 'countered'
TENSION_RESOLUTION_DEFERRED = 'deferred'

TENSION_RESOLUTIONS: frozenset[str] = frozenset(
    {
        TENSION_RESOLUTION_OPEN,
        TENSION_RESOLUTION_ADOPTED,
        TENSION_RESOLUTION_COUNTERED,
        TENSION_RESOLUTION_DEFERRED,
    }
)


def normalize_tension_kind(raw: object) -> str:
    cleaned = str(raw or '').strip().lower().replace(' ', '_').replace('-', '_')
    if cleaned in TENSION_KIND_LABELS:
        return cleaned
    return TENSION_KIND_BLIND_SPOT


def normalize_tension_resolution(raw: object) -> str:
    cleaned = str(raw or '').strip().lower()
    if cleaned in TENSION_RESOLUTIONS:
        return cleaned
    return TENSION_RESOLUTION_OPEN


@dataclass
class SpecTension:
    id: str
    kind: str
    claim: str
    evidence: tuple[str, ...] = ()
    proposed_end_state: str = ''
    proposed_criteria: tuple[str, ...] = ()
    resolution: str = TENSION_RESOLUTION_OPEN
    counter_reason: str = ''
    created_at: str = ''

    @classmethod
    def create(
        cls,
        kind: str,
        claim: str,
        *,
        evidence: tuple[str, ...] | list[str] = (),
        proposed_end_state: str = '',
        proposed_criteria: tuple[str, ...] | list[str] = (),
    ) -> SpecTension:
        cleaned_claim = ' '.join(claim.strip().split())
        if not cleaned_claim:
            error_message = 'Tension claim cannot be empty'
            raise ValueError(error_message)
        cleaned_evidence = tuple(
            dict.fromkeys(
                str(item).strip() for item in evidence if isinstance(item, str) and item.strip()
            )
        )
        cleaned_criteria = tuple(
            dict.fromkeys(
                str(item).strip()
                for item in proposed_criteria
                if isinstance(item, str) and item.strip()
            )
        )
        return cls(
            id=uuid.uuid4().hex[:12],
            kind=normalize_tension_kind(kind),
            claim=cleaned_claim,
            evidence=cleaned_evidence,
            proposed_end_state=proposed_end_state.strip(),
            proposed_criteria=cleaned_criteria,
            resolution=TENSION_RESOLUTION_OPEN,
            counter_reason='',
            created_at=datetime.now(UTC).isoformat(),
        )

    @property
    def is_open(self) -> bool:
        return self.resolution == TENSION_RESOLUTION_OPEN

    @property
    def kind_label(self) -> str:
        return TENSION_KIND_LABELS.get(self.kind, 'Blind Spot')

    @property
    def resolution_label(self) -> str:
        if self.resolution == TENSION_RESOLUTION_ADOPTED:
            return 'Adopted'
        if self.resolution == TENSION_RESOLUTION_COUNTERED:
            return 'Held Ground'
        if self.resolution == TENSION_RESOLUTION_DEFERRED:
            return 'Deferred'
        return 'Open'

    @property
    def has_proposal(self) -> bool:
        return bool(self.proposed_end_state.strip() or self.proposed_criteria)

    def to_dict(self) -> JsonObject:
        return {
            'id': self.id,
            'kind': self.kind,
            'claim': self.claim,
            'evidence': list(self.evidence),
            'proposed_end_state': self.proposed_end_state,
            'proposed_criteria': list(self.proposed_criteria),
            'resolution': self.resolution,
            'counter_reason': self.counter_reason,
            'created_at': self.created_at,
        }

    @classmethod
    def from_dict(cls, data: JsonObject) -> SpecTension:
        raw_evidence = data.get('evidence')
        evidence = tuple(
            str(item).strip()
            for item in (raw_evidence if isinstance(raw_evidence, list) else [])
            if isinstance(item, str) and item.strip()
        )
        raw_criteria = data.get('proposed_criteria')
        proposed_criteria = tuple(
            str(item).strip()
            for item in (raw_criteria if isinstance(raw_criteria, list) else [])
            if isinstance(item, str) and item.strip()
        )
        return cls(
            id=str(data.get('id') or uuid.uuid4().hex[:12]),
            kind=normalize_tension_kind(data.get('kind')),
            claim=str(data.get('claim') or '').strip(),
            evidence=evidence,
            proposed_end_state=str(data.get('proposed_end_state') or '').strip(),
            proposed_criteria=proposed_criteria,
            resolution=normalize_tension_resolution(data.get('resolution')),
            counter_reason=str(data.get('counter_reason') or '').strip(),
            created_at=str(data.get('created_at') or ''),
        )


@dataclass
class ProjectAxiom:
    id: str
    statement: str
    source: str = 'manual'
    created_at: str = ''

    @classmethod
    def create(cls, statement: str, *, source: str = 'manual') -> ProjectAxiom:
        cleaned = ' '.join(statement.strip().split())
        if not cleaned:
            error_message = 'Project axiom statement cannot be empty'
            raise ValueError(error_message)
        return cls(
            id=uuid.uuid4().hex[:12],
            statement=cleaned,
            source=str(source or 'manual').strip().lower() or 'manual',
            created_at=datetime.now(UTC).isoformat(),
        )

    def to_dict(self) -> JsonObject:
        return {
            'id': self.id,
            'statement': self.statement,
            'source': self.source,
            'created_at': self.created_at,
        }

    @classmethod
    def from_dict(cls, data: JsonObject) -> ProjectAxiom:
        return cls(
            id=str(data.get('id') or uuid.uuid4().hex[:12]),
            statement=str(data.get('statement') or '').strip(),
            source=str(data.get('source') or 'manual').strip().lower() or 'manual',
            created_at=str(data.get('created_at') or ''),
        )
