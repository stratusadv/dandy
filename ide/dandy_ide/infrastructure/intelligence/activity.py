import queue

from dandy_ide.domain.agent import ActivityBeat, extract_deviations


def drain_beats(pending_beats: queue.Queue) -> list[ActivityBeat]:
    drained_beats: list[ActivityBeat] = []
    while True:
        try:
            beat = pending_beats.get_nowait()
        except queue.Empty:
            break
        description = str(getattr(beat, 'description', '') or '')
        kind = str(getattr(beat, 'kind', '') or '')
        deviations = extract_deviations(description) if kind == 'narration' else ()
        deviation = deviations[0] if deviations else None
        drained_beats.append(
            ActivityBeat(
                label=str(getattr(beat, 'label', '') or ''),
                description=description,
                kind=kind,
                can_mutate_state=bool(getattr(beat, 'can_mutate_state', False)),
                is_dangerous=bool(getattr(beat, 'is_dangerous', False)),
                can_affect_system=bool(getattr(beat, 'can_affect_system', False)),
                deviation=deviation,
            )
        )
    return drained_beats
