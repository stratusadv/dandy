import contextlib
import math
import os
from array import array
from dataclasses import dataclass

from dandy_ide.domain.events import FeedbackEvent

SAMPLE_RATE = 44100


@dataclass(frozen=True)
class VoiceNote:
    frequency: float
    onset_ms: float = 0.0
    duration_ms: float = 70.0
    volume: float = 0.12
    partials: tuple[tuple[float, float, float], ...] = (
        (1.0, 1.0, 5.5),
        (2.0, 0.18, 16.0),
        (3.0, 0.04, 30.0),
    )
    click_gain: float = 0.16
    pitch_bend_ratio: float = 1.0


def synthesize_voice(notes: tuple[VoiceNote, ...]) -> bytes:
    if not notes:
        return b''
    total_ms = max(note.onset_ms + note.duration_ms for note in notes) + 4.0
    total_samples = max(1, int(SAMPLE_RATE * total_ms / 1000.0))
    mix = [0.0] * total_samples

    for note in notes:
        start = int(SAMPLE_RATE * note.onset_ms / 1000.0)
        count = max(1, int(SAMPLE_RATE * note.duration_ms / 1000.0))
        attack_samples = max(1, int(SAMPLE_RATE * 0.0065))
        click_samples = max(1, int(SAMPLE_RATE * 0.0038))
        base_amp = max(0.0, min(note.volume, 0.35))
        phase = 0.0

        for i in range(count):
            idx = start + i
            if idx >= total_samples:
                break
            progress = i / count
            attack = (
                0.5 * (1.0 - math.cos(math.pi * i / attack_samples)) if i < attack_samples else 1.0
            )
            tail = (1.0 - progress) / 0.10 if progress > 0.90 else 1.0

            glide = 1.0 + (note.pitch_bend_ratio - 1.0) * progress
            inst_freq = note.frequency * glide
            phase += 2.0 * math.pi * inst_freq / SAMPLE_RATE

            body = 0.0
            norm = 0.0
            for mult, gain, decay_rate in note.partials:
                env = math.exp(-decay_rate * progress)
                body += gain * env * math.sin(phase * mult)
                norm += gain
            if norm > 0.0:
                body /= norm

            transient = 0.0
            if note.click_gain > 0.0 and i < click_samples:
                cp = i / click_samples
                transient = (
                    note.click_gain
                    * 0.7
                    * math.sin(math.pi * cp) ** 1.5
                    * math.sin(2.0 * math.pi * (note.frequency * 2.6) * (i / SAMPLE_RATE))
                )

            mix[idx] += base_amp * attack * tail * (body + transient)

    alpha = 1.0 - math.exp(-2.0 * math.pi * 4200.0 / SAMPLE_RATE)
    filtered = 0.0
    for i in range(total_samples):
        filtered += alpha * (mix[i] - filtered)
        mix[i] = filtered

    samples = array('h')
    for val in mix:
        shaped = math.tanh(val)
        samples.append(max(-32767, min(32767, int(shaped * 32767))))
    return samples.tobytes()


_EVENT_VOICES: dict[FeedbackEvent, tuple[VoiceNote, ...]] = {
    FeedbackEvent.NAVIGATE: (
        VoiceNote(
            frequency=659.25,
            duration_ms=24.0,
            volume=0.075,
            partials=((1.0, 1.0, 14.0), (2.75, 0.14, 32.0)),
            click_gain=0.28,
        ),
    ),
    FeedbackEvent.PANEL_SWITCH: (
        VoiceNote(
            frequency=329.63,
            onset_ms=0.0,
            duration_ms=78.0,
            volume=0.10,
            click_gain=0.14,
            pitch_bend_ratio=1.02,
        ),
        VoiceNote(frequency=493.88, onset_ms=26.0, duration_ms=88.0, volume=0.09, click_gain=0.08),
    ),
    FeedbackEvent.SELECT: (
        VoiceNote(frequency=523.25, onset_ms=0.0, duration_ms=68.0, volume=0.11, click_gain=0.22),
        VoiceNote(frequency=783.99, onset_ms=18.0, duration_ms=75.0, volume=0.085, click_gain=0.06),
    ),
    FeedbackEvent.CREATE: (
        VoiceNote(frequency=440.0, onset_ms=0.0, duration_ms=85.0, volume=0.10, click_gain=0.15),
        VoiceNote(frequency=554.37, onset_ms=28.0, duration_ms=95.0, volume=0.10, click_gain=0.10),
        VoiceNote(
            frequency=659.25, onset_ms=56.0, duration_ms=115.0, volume=0.095, click_gain=0.06
        ),
    ),
    FeedbackEvent.COMPLETE: (
        VoiceNote(frequency=523.25, onset_ms=0.0, duration_ms=110.0, volume=0.10, click_gain=0.12),
        VoiceNote(
            frequency=659.25, onset_ms=36.0, duration_ms=125.0, volume=0.105, click_gain=0.08
        ),
        VoiceNote(frequency=783.99, onset_ms=72.0, duration_ms=160.0, volume=0.11, click_gain=0.05),
    ),
    FeedbackEvent.SPEC_COMPLETE: (
        VoiceNote(
            frequency=523.25,
            onset_ms=0.0,
            duration_ms=260.0,
            volume=0.10,
            partials=((1.0, 1.0, 4.6), (2.0, 0.20, 12.0), (3.0, 0.05, 22.0)),
            click_gain=0.14,
        ),
        VoiceNote(
            frequency=587.33,
            onset_ms=110.0,
            duration_ms=260.0,
            volume=0.105,
            partials=((1.0, 1.0, 4.6), (2.0, 0.20, 12.0), (3.0, 0.05, 22.0)),
            click_gain=0.12,
        ),
        VoiceNote(
            frequency=659.25,
            onset_ms=220.0,
            duration_ms=300.0,
            volume=0.11,
            partials=((1.0, 1.0, 4.4), (2.0, 0.22, 11.5), (3.0, 0.05, 22.0)),
            click_gain=0.11,
        ),
        VoiceNote(
            frequency=783.99,
            onset_ms=330.0,
            duration_ms=380.0,
            volume=0.115,
            partials=((1.0, 1.0, 4.0), (2.0, 0.22, 11.0), (3.0, 0.06, 20.0)),
            click_gain=0.10,
        ),
        VoiceNote(
            frequency=880.00,
            onset_ms=460.0,
            duration_ms=360.0,
            volume=0.10,
            partials=((1.0, 1.0, 4.2), (2.0, 0.20, 11.0), (3.0, 0.05, 20.0)),
            click_gain=0.09,
        ),
        VoiceNote(
            frequency=1046.50,
            onset_ms=580.0,
            duration_ms=620.0,
            volume=0.115,
            partials=((1.0, 1.0, 3.2), (2.0, 0.24, 9.0), (3.0, 0.06, 18.0)),
            click_gain=0.08,
        ),
        VoiceNote(
            frequency=261.63,
            onset_ms=740.0,
            duration_ms=1200.0,
            volume=0.105,
            partials=((1.0, 1.0, 2.3), (2.0, 0.16, 7.5), (3.0, 0.04, 15.0)),
            click_gain=0.05,
        ),
        VoiceNote(
            frequency=392.00,
            onset_ms=780.0,
            duration_ms=1140.0,
            volume=0.09,
            partials=((1.0, 1.0, 2.5), (2.0, 0.18, 8.0), (3.0, 0.04, 16.0)),
            click_gain=0.05,
        ),
        VoiceNote(
            frequency=659.25,
            onset_ms=825.0,
            duration_ms=1100.0,
            volume=0.095,
            partials=((1.0, 1.0, 2.7), (2.0, 0.20, 8.5), (3.0, 0.05, 16.0)),
            click_gain=0.05,
        ),
        VoiceNote(
            frequency=783.99,
            onset_ms=870.0,
            duration_ms=1050.0,
            volume=0.085,
            partials=((1.0, 1.0, 2.9), (2.0, 0.20, 9.0), (3.0, 0.05, 18.0)),
            click_gain=0.04,
        ),
        VoiceNote(
            frequency=987.77,
            onset_ms=915.0,
            duration_ms=980.0,
            volume=0.065,
            partials=((1.0, 1.0, 3.2), (2.0, 0.22, 9.5)),
            click_gain=0.04,
        ),
        VoiceNote(
            frequency=1174.66,
            onset_ms=965.0,
            duration_ms=920.0,
            volume=0.055,
            partials=((1.0, 1.0, 3.4), (2.0, 0.20, 10.0)),
            click_gain=0.03,
        ),
        VoiceNote(
            frequency=1046.50,
            onset_ms=1030.0,
            duration_ms=920.0,
            volume=0.085,
            partials=((1.0, 1.0, 2.8), (2.0, 0.18, 8.5)),
            click_gain=0.04,
        ),
    ),
    FeedbackEvent.DEVIATION: (
        VoiceNote(
            frequency=466.16,
            onset_ms=0.0,
            duration_ms=65.0,
            volume=0.11,
            partials=((1.0, 1.0, 8.0), (2.4, 0.13, 22.0)),
            click_gain=0.24,
        ),
        VoiceNote(
            frequency=349.23,
            onset_ms=68.0,
            duration_ms=95.0,
            volume=0.12,
            partials=((1.0, 1.0, 7.0), (2.4, 0.10, 20.0)),
            click_gain=0.20,
        ),
    ),
    FeedbackEvent.ERROR: (
        VoiceNote(
            frequency=196.0,
            onset_ms=0.0,
            duration_ms=90.0,
            volume=0.12,
            partials=((1.0, 1.0, 9.0), (1.42, 0.20, 18.0)),
            click_gain=0.18,
            pitch_bend_ratio=0.92,
        ),
    ),
    FeedbackEvent.REORDER_UP: (
        VoiceNote(
            frequency=523.25, duration_ms=42.0, volume=0.095, click_gain=0.24, pitch_bend_ratio=1.12
        ),
    ),
    FeedbackEvent.REORDER_DOWN: (
        VoiceNote(
            frequency=523.25, duration_ms=42.0, volume=0.095, click_gain=0.24, pitch_bend_ratio=0.88
        ),
    ),
    FeedbackEvent.OPEN_OVERLAY: (
        VoiceNote(frequency=440.0, onset_ms=0.0, duration_ms=55.0, volume=0.075, click_gain=0.08),
        VoiceNote(frequency=659.25, onset_ms=16.0, duration_ms=70.0, volume=0.075, click_gain=0.05),
    ),
    FeedbackEvent.CLOSE_OVERLAY: (
        VoiceNote(frequency=493.88, onset_ms=0.0, duration_ms=45.0, volume=0.07, click_gain=0.06),
        VoiceNote(frequency=329.63, onset_ms=16.0, duration_ms=58.0, volume=0.07, click_gain=0.05),
    ),
    FeedbackEvent.TERMINAL_BELL: (
        VoiceNote(
            frequency=1046.50,
            onset_ms=0.0,
            duration_ms=145.0,
            volume=0.11,
            partials=((1.0, 1.0, 5.2), (2.0, 0.28, 9.5), (3.0, 0.08, 16.0)),
            click_gain=0.18,
        ),
    ),
}


class ProceduralSoundPlayer:
    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled
        self._ready = False
        self._failed = False
        self._sounds: dict[FeedbackEvent, object] = {}

    def _ensure_ready(self) -> bool:
        if not self.enabled or self._failed:
            return False
        if os.environ.get('SDL_AUDIODRIVER') == 'dummy':
            return False
        if self._ready:
            return True
        try:
            import pygame

            if not pygame.mixer.get_init():
                pygame.mixer.init(frequency=SAMPLE_RATE, size=-16, channels=1, buffer=512)
            self._ready = True
        except Exception:
            # Declared best-effort boundary (verified-live): missing or broken audio devices degrade silently.
            self._failed = True
            return False
        else:
            return True

    def _sound_for(self, event: FeedbackEvent) -> object | None:
        sound = self._sounds.get(event)
        if sound is not None:
            return sound
        voice = _EVENT_VOICES.get(event)
        if voice is None:
            return None
        try:
            import pygame

            pcm = synthesize_voice(voice)
            sound = pygame.mixer.Sound(buffer=pcm)
            self._sounds[event] = sound
        except Exception:
            # Declared best-effort boundary (verified-live): mixer synthesis failures degrade silently.
            return None
        else:
            return sound

    def play(self, event: FeedbackEvent) -> None:
        if not self._ensure_ready():
            return
        sound = self._sound_for(event)
        if sound is not None:
            # Declared best-effort boundary (verified-live): playback errors on hot-unplugged audio devices degrade silently.
            with contextlib.suppress(Exception):
                sound.play()  # type: ignore[attr-defined]
