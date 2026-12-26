from dandy_ide.domain.diagram.models import (
    DiagramRect,
    LaidOutActivation,
    LaidOutLifeline,
    LaidOutSequence,
    LaidOutSequenceBlock,
    LaidOutSequenceMessage,
    LaidOutSequenceNote,
    SequenceDiagram,
    SequenceMessage,
    SequenceNote,
    TextMeasurer,
)
from dandy_ide.domain.diagram.text_wrap import wrap_diagram_text

_OUTER_MARGIN = 18.0
_HEADER_PAD_X = 14.0
_HEADER_PAD_Y = 8.0
_MIN_HEADER_WIDTH = 84.0
_MAX_HEADER_TEXT_WIDTH = 132.0
_ACTOR_ICON_HEIGHT = 24.0
_MIN_COL_GAP = 24.0
_MAX_MSG_LABEL_WIDTH = 144.0
_MAX_NOTE_TEXT_WIDTH = 172.0
_NOTE_PAD_X = 10.0
_NOTE_PAD_Y = 7.0
_EVENT_TOP_MARGIN = 22.0
_MESSAGE_ROW_GAP = 18.0
_SELF_LOOP_WIDTH = 34.0
_SELF_LOOP_HEIGHT = 22.0
_BLOCK_HEADER_HEIGHT = 22.0
_BLOCK_SECTION_GAP = 24.0
_BLOCK_PAD_X = 14.0
_BLOCK_PAD_BOTTOM = 12.0
_ACTIVATION_WIDTH = 10.0
_FOOTER_THRESHOLD = 4


def layout_sequence(diagram: SequenceDiagram, measure: TextMeasurer) -> LaidOutSequence:
    participants = diagram.participants
    participant_index = {participant.id: idx for idx, participant in enumerate(participants)}
    column_count = len(participants)

    header_boxes: list[tuple[float, float, tuple[str, ...]]] = []
    max_header_height = 0.0
    for participant in participants:
        lines, text_w, text_h = wrap_diagram_text(
            participant.label, _MAX_HEADER_TEXT_WIDTH, measure
        )
        box_w = max(_MIN_HEADER_WIDTH, text_w + 2.0 * _HEADER_PAD_X)
        extra_actor = _ACTOR_ICON_HEIGHT + 4.0 if participant.kind == 'actor' else 0.0
        box_h = max(32.0, text_h + 2.0 * _HEADER_PAD_Y + extra_actor)
        header_boxes.append((box_w, box_h, lines))
        max_header_height = max(max_header_height, box_h)

    col_gaps = [_MIN_COL_GAP for _ in range(max(0, column_count - 1))]
    extra_left_margin = 0.0
    extra_right_margin = 0.0

    measured_event_labels: list[tuple[tuple[str, ...], float, float]] = []
    for event in diagram.events:
        if isinstance(event, SequenceMessage):
            lines, text_w, text_h = wrap_diagram_text(event.label, _MAX_MSG_LABEL_WIDTH, measure)
            measured_event_labels.append((lines, text_w, text_h))
            sender_idx = participant_index[event.sender]
            receiver_idx = participant_index[event.receiver]
            if sender_idx == receiver_idx:
                needed_right = _SELF_LOOP_WIDTH + text_w + 18.0
                if sender_idx == column_count - 1:
                    extra_right_margin = max(
                        extra_right_margin, needed_right - header_boxes[sender_idx][0] * 0.5
                    )
                else:
                    min_gap = needed_right - (
                        header_boxes[sender_idx][0] * 0.5 + header_boxes[sender_idx + 1][0] * 0.5
                    )
                    col_gaps[sender_idx] = max(col_gaps[sender_idx], min_gap)
            else:
                left_idx = min(sender_idx, receiver_idx)
                right_idx = max(sender_idx, receiver_idx)
                span_center_distance = (
                    header_boxes[left_idx][0] * 0.5
                    + header_boxes[right_idx][0] * 0.5
                    + sum(header_boxes[mid][0] for mid in range(left_idx + 1, right_idx))
                    + sum(col_gaps[gap_i] for gap_i in range(left_idx, right_idx))
                )
                required_distance = text_w + 32.0
                if required_distance > span_center_distance:
                    deficit = required_distance - span_center_distance
                    per_gap = deficit / (right_idx - left_idx)
                    for gap_i in range(left_idx, right_idx):
                        col_gaps[gap_i] += per_gap
        else:
            lines, text_w, text_h = wrap_diagram_text(event.text, _MAX_NOTE_TEXT_WIDTH, measure)
            measured_event_labels.append((lines, text_w, text_h))
            note_w = text_w + 2.0 * _NOTE_PAD_X
            target_indices = [
                participant_index[pid] for pid in event.participant_ids if pid in participant_index
            ]
            if not target_indices:
                continue
            if event.position == 'left':
                col_i = target_indices[0]
                if col_i == 0:
                    extra_left_margin = max(
                        extra_left_margin, note_w + 16.0 - header_boxes[0][0] * 0.5
                    )
                else:
                    needed = (
                        note_w
                        + 24.0
                        - (header_boxes[col_i - 1][0] * 0.5 + header_boxes[col_i][0] * 0.5)
                    )
                    col_gaps[col_i - 1] = max(col_gaps[col_i - 1], needed)
            elif event.position == 'right':
                col_i = target_indices[-1]
                if col_i == column_count - 1:
                    extra_right_margin = max(
                        extra_right_margin, note_w + 16.0 - header_boxes[col_i][0] * 0.5
                    )
                else:
                    needed = (
                        note_w
                        + 24.0
                        - (header_boxes[col_i][0] * 0.5 + header_boxes[col_i + 1][0] * 0.5)
                    )
                    col_gaps[col_i] = max(col_gaps[col_i], needed)
            elif len(target_indices) == 1:
                col_i = target_indices[0]
                half_overflow = note_w * 0.5 - header_boxes[col_i][0] * 0.5
                if half_overflow > 0:
                    if col_i == 0:
                        extra_left_margin = max(extra_left_margin, half_overflow + 6.0)
                    if col_i == column_count - 1:
                        extra_right_margin = max(extra_right_margin, half_overflow + 6.0)

    block_margin = _BLOCK_PAD_X if diagram.blocks else 0.0
    col_x_centers: list[float] = []
    header_rects: list[DiagramRect] = []
    cursor_x = _OUTER_MARGIN + block_margin + extra_left_margin
    header_top = _OUTER_MARGIN

    for col_i, (box_w, _box_h, _lines) in enumerate(header_boxes):
        if col_i > 0:
            cursor_x += col_gaps[col_i - 1]
        header_rect = DiagramRect(cursor_x, header_top, box_w, max_header_height)
        header_rects.append(header_rect)
        col_x_centers.append(header_rect.center_x)
        cursor_x += box_w

    lifeline_top = header_top + max_header_height
    cursor_y = lifeline_top + _EVENT_TOP_MARGIN

    block_starts: dict[int, list[int]] = {}
    block_ends: dict[int, list[int]] = {}
    section_starts: dict[int, list[tuple[int, str]]] = {}
    for block_idx, block in enumerate(diagram.blocks):
        block_starts.setdefault(block.start_event, []).append(block_idx)
        block_ends.setdefault(block.end_event, []).append(block_idx)
        for section in block.sections:
            section_starts.setdefault(section.event_index, []).append((block_idx, section.label))

    block_top_ys: dict[int, float] = {}
    block_bottom_ys: dict[int, float] = {}
    block_dividers: dict[int, list[tuple[str, float]]] = {
        idx: [] for idx in range(len(diagram.blocks))
    }

    event_anchor_ys: list[float] = []
    laid_out_messages: list[LaidOutSequenceMessage] = []
    laid_out_notes: list[LaidOutSequenceNote] = []

    for event_index, event in enumerate(diagram.events):
        for block_idx in block_starts.get(event_index, ()):
            block_top_ys[block_idx] = cursor_y - 6.0
            cursor_y += _BLOCK_HEADER_HEIGHT + 12.0

        for block_idx, section_label in section_starts.get(event_index, ()):
            divider_y = cursor_y - 4.0
            block_dividers[block_idx].append((section_label, divider_y))
            cursor_y += _BLOCK_SECTION_GAP

        lines, text_w, text_h = measured_event_labels[event_index]
        if isinstance(event, SequenceMessage):
            sender_x = col_x_centers[participant_index[event.sender]]
            receiver_x = col_x_centers[participant_index[event.receiver]]
            is_self = event.sender == event.receiver
            if is_self:
                arrow_y = cursor_y + 4.0
                event_anchor_ys.append(arrow_y)
                label_rect: DiagramRect | None = None
                if lines:
                    label_rect = DiagramRect(
                        sender_x + _SELF_LOOP_WIDTH + 8.0,
                        arrow_y + (_SELF_LOOP_HEIGHT - text_h) * 0.5,
                        text_w + 4.0,
                        text_h + 2.0,
                    )
                laid_out_messages.append(
                    LaidOutSequenceMessage(
                        message=event,
                        start_x=sender_x,
                        end_x=sender_x,
                        y=arrow_y,
                        label_lines=lines,
                        label_rect=label_rect,
                        is_self=True,
                        loop_height=_SELF_LOOP_HEIGHT,
                        loop_width=_SELF_LOOP_WIDTH,
                    )
                )
                cursor_y = arrow_y + max(_SELF_LOOP_HEIGHT, text_h) + _MESSAGE_ROW_GAP
            else:
                arrow_y = cursor_y + (text_h + 6.0 if lines else 8.0)
                event_anchor_ys.append(arrow_y)
                label_rect = None
                if lines:
                    mid_x = (sender_x + receiver_x) * 0.5
                    label_rect = DiagramRect(
                        mid_x - text_w * 0.5 - 3.0,
                        arrow_y - text_h - 6.0,
                        text_w + 6.0,
                        text_h + 2.0,
                    )
                laid_out_messages.append(
                    LaidOutSequenceMessage(
                        message=event,
                        start_x=sender_x,
                        end_x=receiver_x,
                        y=arrow_y,
                        label_lines=lines,
                        label_rect=label_rect,
                        is_self=False,
                    )
                )
                cursor_y = arrow_y + _MESSAGE_ROW_GAP
        elif isinstance(event, SequenceNote):
            note_w = max(64.0, text_w + 2.0 * _NOTE_PAD_X)
            note_h = max(26.0, text_h + 2.0 * _NOTE_PAD_Y)
            target_xs = [
                col_x_centers[participant_index[pid]]
                for pid in event.participant_ids
                if pid in participant_index
            ]
            if not target_xs:
                target_xs = [col_x_centers[0]]
            if event.position == 'left':
                note_x = target_xs[0] - note_w - 12.0
            elif event.position == 'right':
                note_x = target_xs[-1] + 12.0
            else:
                span_left = min(target_xs)
                span_right = max(target_xs)
                if len(target_xs) > 1:
                    note_w = max(note_w, (span_right - span_left) + 28.0)
                note_x = (span_left + span_right) * 0.5 - note_w * 0.5
            note_rect = DiagramRect(note_x, cursor_y, note_w, note_h)
            event_anchor_ys.append(note_rect.center_y)
            laid_out_notes.append(
                LaidOutSequenceNote(note=event, rect=note_rect, label_lines=lines)
            )
            cursor_y = note_rect.bottom + _MESSAGE_ROW_GAP

        for block_idx in block_ends.get(event_index, ()):
            block_bottom_ys[block_idx] = cursor_y - 4.0
            cursor_y += _BLOCK_PAD_BOTTOM

    lifeline_bottom = cursor_y + 8.0
    show_footers = len(diagram.events) >= _FOOTER_THRESHOLD

    laid_out_lifelines: list[LaidOutLifeline] = []
    for col_i, participant in enumerate(participants):
        header_rect = header_rects[col_i]
        footer_rect = (
            DiagramRect(header_rect.x, lifeline_bottom, header_rect.width, header_rect.height)
            if show_footers
            else None
        )
        laid_out_lifelines.append(
            LaidOutLifeline(
                participant=participant,
                header_rect=header_rect,
                footer_rect=footer_rect,
                label_lines=header_boxes[col_i][2],
                center_x=col_x_centers[col_i],
                lifeline_top=lifeline_top,
                lifeline_bottom=lifeline_bottom,
            )
        )

    laid_out_activations: list[LaidOutActivation] = []
    for span in diagram.activations:
        col_i = participant_index.get(span.participant_id)
        if col_i is None or not event_anchor_ys:
            continue
        start_idx = max(0, min(span.start_event, len(event_anchor_ys) - 1))
        end_idx = max(start_idx, min(span.end_event, len(event_anchor_ys) - 1))
        top_y = event_anchor_ys[start_idx] - 4.0
        bottom_y = max(top_y + 14.0, event_anchor_ys[end_idx] + 6.0)
        offset_x = span.depth * 4.0
        act_rect = DiagramRect(
            col_x_centers[col_i] - _ACTIVATION_WIDTH * 0.5 + offset_x,
            top_y,
            _ACTIVATION_WIDTH,
            bottom_y - top_y,
        )
        laid_out_activations.append(
            LaidOutActivation(participant_id=span.participant_id, rect=act_rect)
        )

    laid_out_blocks: list[LaidOutSequenceBlock] = []
    block_left = header_rects[0].left - _BLOCK_PAD_X if header_rects else _OUTER_MARGIN
    block_right = header_rects[-1].right + _BLOCK_PAD_X if header_rects else _OUTER_MARGIN + 100.0
    for block_idx, block in enumerate(diagram.blocks):
        if block_idx not in block_top_ys or block_idx not in block_bottom_ys:
            continue
        top_y = block_top_ys[block_idx]
        bottom_y = block_bottom_ys[block_idx]
        block_rect = DiagramRect(block_left, top_y, block_right - block_left, bottom_y - top_y)
        tag_text = block.kind
        tag_w, tag_h = measure(tag_text)
        header_rect = DiagramRect(
            block_rect.left,
            block_rect.top,
            float(tag_w) + 18.0,
            max(_BLOCK_HEADER_HEIGHT, float(tag_h) + 6.0),
        )
        laid_out_blocks.append(
            LaidOutSequenceBlock(
                block=block,
                rect=block_rect,
                header_rect=header_rect,
                dividers=tuple(block_dividers.get(block_idx, ())),
            )
        )

    max_right = max(
        [rect.right for rect in header_rects]
        + [block.rect.right for block in laid_out_blocks]
        + [note.rect.right for note in laid_out_notes]
        + [msg.label_rect.right for msg in laid_out_messages if msg.label_rect is not None],
        default=120.0,
    )
    min_left = min(
        [rect.left for rect in header_rects]
        + [block.rect.left for block in laid_out_blocks]
        + [note.rect.left for note in laid_out_notes],
        default=_OUTER_MARGIN,
    )
    shift_x = max(0.0, _OUTER_MARGIN - min_left)

    def _shift_rect(rect: DiagramRect) -> DiagramRect:
        return DiagramRect(rect.x + shift_x, rect.y, rect.width, rect.height)

    if shift_x > 0.0:
        laid_out_lifelines = [
            LaidOutLifeline(
                participant=item.participant,
                header_rect=_shift_rect(item.header_rect),
                footer_rect=_shift_rect(item.footer_rect) if item.footer_rect else None,
                label_lines=item.label_lines,
                center_x=item.center_x + shift_x,
                lifeline_top=item.lifeline_top,
                lifeline_bottom=item.lifeline_bottom,
            )
            for item in laid_out_lifelines
        ]
        laid_out_activations = [
            LaidOutActivation(participant_id=item.participant_id, rect=_shift_rect(item.rect))
            for item in laid_out_activations
        ]
        laid_out_messages = [
            LaidOutSequenceMessage(
                message=item.message,
                start_x=item.start_x + shift_x,
                end_x=item.end_x + shift_x,
                y=item.y,
                label_lines=item.label_lines,
                label_rect=_shift_rect(item.label_rect) if item.label_rect else None,
                is_self=item.is_self,
                loop_height=item.loop_height,
                loop_width=item.loop_width,
            )
            for item in laid_out_messages
        ]
        laid_out_notes = [
            LaidOutSequenceNote(
                note=item.note, rect=_shift_rect(item.rect), label_lines=item.label_lines
            )
            for item in laid_out_notes
        ]
        laid_out_blocks = [
            LaidOutSequenceBlock(
                block=item.block,
                rect=_shift_rect(item.rect),
                header_rect=_shift_rect(item.header_rect),
                dividers=item.dividers,
            )
            for item in laid_out_blocks
        ]

    total_width = max_right + shift_x + _OUTER_MARGIN + extra_right_margin * 0.25
    total_height = (
        lifeline_bottom + max_header_height if show_footers else lifeline_bottom
    ) + _OUTER_MARGIN
    return LaidOutSequence(
        width=total_width,
        height=total_height,
        lifelines=tuple(laid_out_lifelines),
        activations=tuple(laid_out_activations),
        messages=tuple(laid_out_messages),
        notes=tuple(laid_out_notes),
        blocks=tuple(laid_out_blocks),
    )
