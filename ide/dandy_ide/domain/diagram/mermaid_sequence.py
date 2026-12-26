import re

from dandy_ide.domain.diagram.models import (
    ParticipantKind,
    SequenceActivationSpan,
    SequenceArrowKind,
    SequenceBlock,
    SequenceBlockKind,
    SequenceDiagram,
    SequenceEvent,
    SequenceLineStyle,
    SequenceMessage,
    SequenceNote,
    SequenceNotePosition,
    SequenceParticipant,
    SequenceSection,
)
from dandy_ide.domain.discover.links import IdeLink, find_file_line_references

_HEADER_PATTERN = re.compile(r'^sequenceDiagram\b', re.IGNORECASE)
_PARTICIPANT_PATTERN = re.compile(
    r'^(participant|actor)\s+([A-Za-z0-9_.-]+)(?:\s+as\s+(.+))?$', re.IGNORECASE
)
_ACTIVATE_PATTERN = re.compile(r'^(activate|deactivate)\s+([A-Za-z0-9_.-]+)\s*$', re.IGNORECASE)
_NOTE_PATTERN = re.compile(
    r'^note\s+(left\s+of|right\s+of|over)\s+([^:]+?)\s*:\s*(.*)$', re.IGNORECASE
)
_BLOCK_START_PATTERN = re.compile(r'^(loop|alt|opt|par|rect)\b\s*(.*)$', re.IGNORECASE)
_BLOCK_SECTION_PATTERN = re.compile(r'^(else|and)\b\s*(.*)$', re.IGNORECASE)
_MESSAGE_PATTERN = re.compile(
    r'^([A-Za-z0-9_.-]+?)\s*(-->>|-->|--x|--\)|->>|->|-x|-\))\s*([+-])?\s*([A-Za-z0-9_.-]+)\s*:\s*(.*)$'
)
_BR_PATTERN = re.compile(r'<br\s*/?>', re.IGNORECASE)


def _strip_comment(line: str) -> str:
    comment_index = line.find('%%')
    if comment_index != -1:
        return line[:comment_index]
    return line


def _clean_text(raw_text: str) -> str:
    cleaned = _BR_PATTERN.sub('\n', raw_text.strip())
    cleaned = cleaned.replace('\\n', '\n')
    cleaned = cleaned.replace('&quot;', '"').replace('&lt;', '<').replace('&gt;', '>')
    cleaned = cleaned.replace('&amp;', '&')
    lines = [part.strip() for part in cleaned.splitlines()]
    return '\n'.join(part for part in lines if part)


def _infer_label_link(label: str) -> IdeLink | None:
    references = find_file_line_references(label)
    if references:
        return references[0][2]
    return None


def _parse_arrow(token: str) -> tuple[SequenceLineStyle, SequenceArrowKind]:
    style: SequenceLineStyle = 'dashed' if token.startswith('--') else 'solid'
    if token.endswith('x'):
        return style, 'cross'
    if token.endswith(')'):
        return style, 'open'
    return style, 'arrow'


def parse_mermaid_sequence(source: str) -> SequenceDiagram | None:
    raw_lines = source.splitlines()
    body_start = -1
    for line_index, raw_line in enumerate(raw_lines):
        cleaned = _strip_comment(raw_line).strip()
        if not cleaned:
            continue
        if _HEADER_PATTERN.match(cleaned) is None:
            return None
        body_start = line_index + 1
        break

    if body_start < 0:
        return None

    participant_order: list[str] = []
    participant_map: dict[str, SequenceParticipant] = {}
    events: list[SequenceEvent] = []
    block_stack: list[tuple[SequenceBlockKind, str, int, list[SequenceSection]]] = []
    completed_blocks: list[SequenceBlock] = []
    active_stacks: dict[str, list[int]] = {}
    activation_spans: list[SequenceActivationSpan] = []
    autonumber = False
    message_counter = 0

    def _ensure_participant(
        participant_id: str, *, label: str | None = None, kind: ParticipantKind | None = None
    ) -> None:
        existing = participant_map.get(participant_id)
        if existing is None:
            resolved_label = label or participant_id
            resolved_kind: ParticipantKind = kind if kind is not None else 'participant'
            participant_order.append(participant_id)
            participant_map[participant_id] = SequenceParticipant(
                id=participant_id,
                label=resolved_label,
                kind=resolved_kind,
                ide_link=_infer_label_link(resolved_label),
            )
            return
        updated_label = label or existing.label
        updated_kind = kind if kind is not None else existing.kind
        participant_map[participant_id] = SequenceParticipant(
            id=participant_id,
            label=updated_label,
            kind=updated_kind,
            ide_link=existing.ide_link or _infer_label_link(updated_label),
        )

    def _push_activation(participant_id: str, event_index: int) -> None:
        stack = active_stacks.setdefault(participant_id, [])
        stack.append(event_index)

    def _pop_activation(participant_id: str, event_index: int) -> None:
        stack = active_stacks.get(participant_id)
        if not stack:
            return
        depth = len(stack) - 1
        start_event = stack.pop()
        activation_spans.append(
            SequenceActivationSpan(
                participant_id=participant_id,
                start_event=start_event,
                end_event=max(start_event, event_index),
                depth=depth,
            )
        )

    for raw_line in raw_lines[body_start:]:
        cleaned = _strip_comment(raw_line).strip()
        if not cleaned:
            continue
        lowered = cleaned.lower()

        if lowered == 'autonumber':
            autonumber = True
            continue

        if lowered.startswith(('title', 'box ', 'create ', 'destroy ', 'link ', 'links ')):
            continue

        if lowered == 'end':
            if block_stack:
                kind, label, start_event, sections = block_stack.pop()
                if len(events) > start_event:
                    completed_blocks.append(
                        SequenceBlock(
                            kind=kind,
                            label=label,
                            start_event=start_event,
                            end_event=len(events) - 1,
                            sections=tuple(sections),
                        )
                    )
            continue

        section_match = _BLOCK_SECTION_PATTERN.match(cleaned)
        if section_match is not None and block_stack:
            section_label = _clean_text(section_match.group(2))
            block_stack[-1][3].append(SequenceSection(label=section_label, event_index=len(events)))
            continue

        block_match = _BLOCK_START_PATTERN.match(cleaned)
        if block_match is not None:
            raw_kind = block_match.group(1).lower()
            block_kind: SequenceBlockKind = raw_kind  # type: ignore[assignment]
            block_label = _clean_text(block_match.group(2))
            block_stack.append((block_kind, block_label, len(events), []))
            continue

        participant_match = _PARTICIPANT_PATTERN.match(cleaned)
        if participant_match is not None:
            raw_kind = participant_match.group(1).lower()
            kind: ParticipantKind = 'actor' if raw_kind == 'actor' else 'participant'
            participant_id = participant_match.group(2)
            raw_alias = participant_match.group(3)
            label = _clean_text(raw_alias) if raw_alias else participant_id
            _ensure_participant(participant_id, label=label, kind=kind)
            continue

        activate_match = _ACTIVATE_PATTERN.match(cleaned)
        if activate_match is not None:
            action = activate_match.group(1).lower()
            target_id = activate_match.group(2)
            _ensure_participant(target_id)
            if action == 'activate':
                _push_activation(target_id, max(0, len(events) - 1) if events else 0)
            else:
                _pop_activation(target_id, max(0, len(events) - 1))
            continue

        note_match = _NOTE_PATTERN.match(cleaned)
        if note_match is not None:
            raw_pos = note_match.group(1).lower()
            position: SequenceNotePosition = (
                'left' if 'left' in raw_pos else ('right' if 'right' in raw_pos else 'over')
            )
            raw_targets = [item.strip() for item in note_match.group(2).split(',') if item.strip()]
            note_text = _clean_text(note_match.group(3))
            if raw_targets and note_text:
                for target_id in raw_targets:
                    _ensure_participant(target_id)
                events.append(
                    SequenceNote(
                        participant_ids=tuple(raw_targets), position=position, text=note_text
                    )
                )
            continue

        message_match = _MESSAGE_PATTERN.match(cleaned)
        if message_match is not None:
            sender = message_match.group(1)
            arrow_token = message_match.group(2)
            activation_flag = message_match.group(3) or ''
            receiver = message_match.group(4)
            raw_label = message_match.group(5)
            _ensure_participant(sender)
            _ensure_participant(receiver)
            line_style, arrow_kind = _parse_arrow(arrow_token)
            message_label = _clean_text(raw_label)
            if autonumber:
                message_counter += 1
                message_label = (
                    f'{message_counter}. {message_label}'
                    if message_label
                    else f'{message_counter}.'
                )
            event_index = len(events)
            events.append(
                SequenceMessage(
                    sender=sender,
                    receiver=receiver,
                    label=message_label,
                    style=line_style,
                    arrow=arrow_kind,
                    activate_target=activation_flag == '+',
                    deactivate_source=activation_flag == '-',
                )
            )
            if activation_flag == '+':
                _push_activation(receiver, event_index)
            elif activation_flag == '-':
                _pop_activation(sender, event_index)

    last_event_index = max(0, len(events) - 1)
    while block_stack:
        kind, label, start_event, sections = block_stack.pop()
        if len(events) > start_event:
            completed_blocks.append(
                SequenceBlock(
                    kind=kind,
                    label=label,
                    start_event=start_event,
                    end_event=last_event_index,
                    sections=tuple(sections),
                )
            )

    for participant_id, stack in active_stacks.items():
        while stack:
            depth = len(stack) - 1
            start_event = stack.pop()
            activation_spans.append(
                SequenceActivationSpan(
                    participant_id=participant_id,
                    start_event=start_event,
                    end_event=max(start_event, last_event_index),
                    depth=depth,
                )
            )

    if not participant_order or not events:
        return None

    return SequenceDiagram(
        participants=tuple(participant_map[pid] for pid in participant_order),
        events=tuple(events),
        blocks=tuple(completed_blocks),
        activations=tuple(activation_spans),
    )
