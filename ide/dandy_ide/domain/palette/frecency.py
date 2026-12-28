from dataclasses import dataclass
import math

from dandy_ide.domain.serialization import JsonObject

MAX_PALETTE_HISTORY_ENTRIES = 200
MAX_FRECENCY_BONUS = 140


@dataclass
class PaletteUsageEntry:
    count: int = 0
    last_seq: int = 0


class PaletteHistory:
    """Tracks item frecency (recency + frequency) for Command Palette ranking."""

    def __init__(self, *, max_entries: int = MAX_PALETTE_HISTORY_ENTRIES) -> None:
        self._max_entries = max(1, max_entries)
        self._seq: int = 0
        self._entries: dict[str, PaletteUsageEntry] = {}

    def record(self, item_id: str) -> None:
        cleaned = item_id.strip()
        if not cleaned:
            return
        self._seq += 1
        existing = self._entries.get(cleaned)
        if existing is None:
            self._entries[cleaned] = PaletteUsageEntry(count=1, last_seq=self._seq)
            self._evict_overflow()
        else:
            existing.count += 1
            existing.last_seq = self._seq

    def bonus(self, item_id: str) -> int:
        entry = self._entries.get(item_id)
        if entry is None or entry.count <= 0:
            return 0
        age = max(0, self._seq - entry.last_seq)
        recency_points = round(95.0 / (1.0 + age * 0.18))
        frequency_points = min(45, round(18.0 * math.log2(entry.count + 1)))
        return min(MAX_FRECENCY_BONUS, recency_points + frequency_points)

    def clear(self) -> None:
        self._seq = 0
        self._entries.clear()

    def to_dict(self) -> JsonObject:
        return {
            'seq': self._seq,
            'entries': {
                item_id: {'count': entry.count, 'last_seq': entry.last_seq}
                for item_id, entry in self._entries.items()
            },
        }

    def load_dict(self, data: object) -> None:
        self.clear()
        if not isinstance(data, dict):
            return
        raw_seq = data.get('seq', 0)
        if isinstance(raw_seq, int) and not isinstance(raw_seq, bool):
            self._seq = max(0, raw_seq)
        raw_entries = data.get('entries')
        if not isinstance(raw_entries, dict):
            return
        max_seen_seq = self._seq
        for raw_id, raw_entry in raw_entries.items():
            if not isinstance(raw_id, str) or not raw_id.strip() or not isinstance(raw_entry, dict):
                continue
            raw_count = raw_entry.get('count', 0)
            raw_last_seq = raw_entry.get('last_seq', 0)
            if (
                isinstance(raw_count, int)
                and not isinstance(raw_count, bool)
                and isinstance(raw_last_seq, int)
                and not isinstance(raw_last_seq, bool)
                and raw_count > 0
            ):
                clamped_seq = max(0, raw_last_seq)
                self._entries[raw_id.strip()] = PaletteUsageEntry(
                    count=raw_count, last_seq=clamped_seq
                )
                max_seen_seq = max(max_seen_seq, clamped_seq)
        self._seq = max(self._seq, max_seen_seq)
        self._evict_overflow()

    def _evict_overflow(self) -> None:
        if len(self._entries) <= self._max_entries:
            return
        ordered = sorted(
            self._entries.items(), key=lambda pair: (pair[1].last_seq, pair[1].count), reverse=True
        )
        self._entries = dict(ordered[: self._max_entries])
