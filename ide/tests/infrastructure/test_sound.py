import struct

from dandy_ide.domain.events import FeedbackEvent
from dandy_ide.infrastructure.sound import (
    _EVENT_VOICES,
    SAMPLE_RATE,
    ProceduralSoundPlayer,
    synthesize_voice,
)


def test_every_feedback_event_synthesizes_non_empty_pcm() -> None:
    for event in FeedbackEvent:
        voice = _EVENT_VOICES[event]
        pcm = synthesize_voice(voice)
        assert len(pcm) > 0
        assert len(pcm) % 2 == 0


def test_spec_complete_celebration_sound_lasts_about_two_seconds() -> None:
    pcm = synthesize_voice(_EVENT_VOICES[FeedbackEvent.SPEC_COMPLETE])
    duration_seconds = (len(pcm) // 2) / SAMPLE_RATE
    assert 1.75 <= duration_seconds <= 2.15
    samples = struct.unpack(f'<{len(pcm) // 2}h', pcm)
    peak = max(abs(sample) for sample in samples)
    assert 2000 < peak < 32767


def test_sound_player_is_safe_in_headless_dummy_audio() -> None:
    player = ProceduralSoundPlayer(enabled=True)
    for event in FeedbackEvent:
        player.play(event)
