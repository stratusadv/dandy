from bisect import bisect_right
from dataclasses import dataclass
from functools import lru_cache
import unicodedata

VARIATION_SELECTOR_TEXT = 0xFE0E
VARIATION_SELECTOR_EMOJI = 0xFE0F
ZERO_WIDTH_JOINER = 0x200D
COMBINING_ENCLOSING_KEYCAP = 0x20E3
REGIONAL_INDICATOR_START = 0x1F1E6
REGIONAL_INDICATOR_END = 0x1F1FF
SKIN_TONE_START = 0x1F3FB
SKIN_TONE_END = 0x1F3FF
BLACK_FLAG = 0x1F3F4
TAG_START = 0xE0020
TAG_END = 0xE007E
CANCEL_TAG = 0xE007F
KEYCAP_BASES = frozenset({ord('#'), ord('*'), *range(ord('0'), ord('9') + 1)})

# provider-documented: Unicode UCD emoji-data.txt default-emoji merged ranges.
DEFAULT_EMOJI_RANGES: tuple[tuple[int, int], ...] = (
    (0x231A, 0x231B),
    (0x23E9, 0x23EC),
    (0x23F0, 0x23F0),
    (0x23F3, 0x23F3),
    (0x25FD, 0x25FE),
    (0x2614, 0x2615),
    (0x2648, 0x2653),
    (0x267F, 0x267F),
    (0x2693, 0x2693),
    (0x26A1, 0x26A1),
    (0x26AA, 0x26AB),
    (0x26BD, 0x26BE),
    (0x26C4, 0x26C5),
    (0x26CE, 0x26CE),
    (0x26D4, 0x26D4),
    (0x26EA, 0x26EA),
    (0x26F2, 0x26F3),
    (0x26F5, 0x26F5),
    (0x26FA, 0x26FA),
    (0x26FD, 0x26FD),
    (0x2705, 0x2705),
    (0x270A, 0x270B),
    (0x2728, 0x2728),
    (0x274C, 0x274C),
    (0x274E, 0x274E),
    (0x2753, 0x2755),
    (0x2757, 0x2757),
    (0x2795, 0x2797),
    (0x27B0, 0x27B0),
    (0x27BF, 0x27BF),
    (0x2B1B, 0x2B1C),
    (0x2B50, 0x2B50),
    (0x2B55, 0x2B55),
    (0x1F004, 0x1F004),
    (0x1F0CF, 0x1F0CF),
    (0x1F18E, 0x1F18E),
    (0x1F191, 0x1F19A),
    (0x1F1E6, 0x1F1FF),
    (0x1F201, 0x1F201),
    (0x1F21A, 0x1F21A),
    (0x1F22F, 0x1F22F),
    (0x1F232, 0x1F236),
    (0x1F238, 0x1F23A),
    (0x1F250, 0x1F251),
    (0x1F300, 0x1F320),
    (0x1F32D, 0x1F335),
    (0x1F337, 0x1F37C),
    (0x1F37E, 0x1F393),
    (0x1F3A0, 0x1F3CA),
    (0x1F3CF, 0x1F3D3),
    (0x1F3E0, 0x1F3F0),
    (0x1F3F4, 0x1F3F4),
    (0x1F3F8, 0x1F43E),
    (0x1F440, 0x1F440),
    (0x1F442, 0x1F4FC),
    (0x1F4FF, 0x1F53D),
    (0x1F54B, 0x1F54E),
    (0x1F550, 0x1F567),
    (0x1F57A, 0x1F57A),
    (0x1F595, 0x1F596),
    (0x1F5A4, 0x1F5A4),
    (0x1F5FB, 0x1F64F),
    (0x1F680, 0x1F6C5),
    (0x1F6CC, 0x1F6CC),
    (0x1F6D0, 0x1F6D2),
    (0x1F6D5, 0x1F6D9),
    (0x1F6DC, 0x1F6DF),
    (0x1F6EB, 0x1F6EC),
    (0x1F6F4, 0x1F6FC),
    (0x1F7E0, 0x1F7EB),
    (0x1F7F0, 0x1F7F0),
    (0x1F90C, 0x1F93A),
    (0x1F93C, 0x1F945),
    (0x1F947, 0x1F9FF),
    (0x1FA70, 0x1FA7C),
    (0x1FA80, 0x1FAC6),
    (0x1FAC8, 0x1FAC8),
    (0x1FACC, 0x1FADD),
    (0x1FADF, 0x1FAEB),
    (0x1FAEF, 0x1FAFA),
)

# provider-documented: Unicode UCD emoji-data.txt Extended_Pictographic merged ranges.
EXTENDED_PICTOGRAPHIC_RANGES: tuple[tuple[int, int], ...] = (
    (0x00A9, 0x00A9),
    (0x00AE, 0x00AE),
    (0x203C, 0x203C),
    (0x2049, 0x2049),
    (0x2122, 0x2122),
    (0x2139, 0x2139),
    (0x2194, 0x2199),
    (0x21A9, 0x21AA),
    (0x231A, 0x231B),
    (0x2328, 0x2328),
    (0x23CF, 0x23CF),
    (0x23E9, 0x23F3),
    (0x23F8, 0x23FA),
    (0x24C2, 0x24C2),
    (0x25AA, 0x25AB),
    (0x25B6, 0x25B6),
    (0x25C0, 0x25C0),
    (0x25FB, 0x25FE),
    (0x2600, 0x2604),
    (0x260E, 0x260E),
    (0x2611, 0x2611),
    (0x2614, 0x2615),
    (0x2618, 0x2618),
    (0x261D, 0x261D),
    (0x2620, 0x2620),
    (0x2622, 0x2623),
    (0x2626, 0x2626),
    (0x262A, 0x262A),
    (0x262E, 0x262F),
    (0x2638, 0x263A),
    (0x2640, 0x2640),
    (0x2642, 0x2642),
    (0x2648, 0x2653),
    (0x265F, 0x2660),
    (0x2663, 0x2663),
    (0x2665, 0x2666),
    (0x2668, 0x2668),
    (0x267B, 0x267B),
    (0x267E, 0x267F),
    (0x2692, 0x2697),
    (0x2699, 0x2699),
    (0x269B, 0x269C),
    (0x26A0, 0x26A1),
    (0x26A7, 0x26A7),
    (0x26AA, 0x26AB),
    (0x26B0, 0x26B1),
    (0x26BD, 0x26BE),
    (0x26C4, 0x26C5),
    (0x26C8, 0x26C8),
    (0x26CE, 0x26CF),
    (0x26D1, 0x26D1),
    (0x26D3, 0x26D4),
    (0x26E9, 0x26EA),
    (0x26F0, 0x26F5),
    (0x26F7, 0x26FA),
    (0x26FD, 0x26FD),
    (0x2702, 0x2702),
    (0x2705, 0x2705),
    (0x2708, 0x270D),
    (0x270F, 0x270F),
    (0x2712, 0x2712),
    (0x2714, 0x2714),
    (0x2716, 0x2716),
    (0x271D, 0x271D),
    (0x2721, 0x2721),
    (0x2728, 0x2728),
    (0x2733, 0x2734),
    (0x2744, 0x2744),
    (0x2747, 0x2747),
    (0x274C, 0x274C),
    (0x274E, 0x274E),
    (0x2753, 0x2755),
    (0x2757, 0x2757),
    (0x2763, 0x2764),
    (0x2795, 0x2797),
    (0x27A1, 0x27A1),
    (0x27B0, 0x27B0),
    (0x27BF, 0x27BF),
    (0x2934, 0x2935),
    (0x2B05, 0x2B07),
    (0x2B1B, 0x2B1C),
    (0x2B50, 0x2B50),
    (0x2B55, 0x2B55),
    (0x3030, 0x3030),
    (0x303D, 0x303D),
    (0x3297, 0x3297),
    (0x3299, 0x3299),
    (0x1F004, 0x1F004),
    (0x1F02C, 0x1F02F),
    (0x1F094, 0x1F09F),
    (0x1F0AF, 0x1F0B0),
    (0x1F0C0, 0x1F0C0),
    (0x1F0CF, 0x1F0D0),
    (0x1F0F6, 0x1F0FF),
    (0x1F170, 0x1F171),
    (0x1F17E, 0x1F17F),
    (0x1F18E, 0x1F18E),
    (0x1F191, 0x1F19A),
    (0x1F1AF, 0x1F1E5),
    (0x1F201, 0x1F20F),
    (0x1F21A, 0x1F21A),
    (0x1F22F, 0x1F22F),
    (0x1F232, 0x1F23A),
    (0x1F23C, 0x1F23F),
    (0x1F249, 0x1F25F),
    (0x1F266, 0x1F321),
    (0x1F324, 0x1F393),
    (0x1F396, 0x1F397),
    (0x1F399, 0x1F39B),
    (0x1F39E, 0x1F3F0),
    (0x1F3F3, 0x1F3F5),
    (0x1F3F7, 0x1F3FA),
    (0x1F400, 0x1F4FD),
    (0x1F4FF, 0x1F53D),
    (0x1F549, 0x1F54E),
    (0x1F550, 0x1F567),
    (0x1F56F, 0x1F570),
    (0x1F573, 0x1F57A),
    (0x1F587, 0x1F587),
    (0x1F58A, 0x1F58D),
    (0x1F590, 0x1F590),
    (0x1F595, 0x1F596),
    (0x1F5A4, 0x1F5A5),
    (0x1F5A8, 0x1F5A8),
    (0x1F5B1, 0x1F5B2),
    (0x1F5BC, 0x1F5BC),
    (0x1F5C2, 0x1F5C4),
    (0x1F5D1, 0x1F5D3),
    (0x1F5DC, 0x1F5DE),
    (0x1F5E1, 0x1F5E1),
    (0x1F5E3, 0x1F5E3),
    (0x1F5E8, 0x1F5E8),
    (0x1F5EF, 0x1F5EF),
    (0x1F5F3, 0x1F5F3),
    (0x1F5FA, 0x1F64F),
    (0x1F680, 0x1F6C5),
    (0x1F6CB, 0x1F6D2),
    (0x1F6D5, 0x1F6E5),
    (0x1F6E9, 0x1F6E9),
    (0x1F6EB, 0x1F6F0),
    (0x1F6F3, 0x1F6FF),
    (0x1F7DC, 0x1F7F0),
    (0x1F80C, 0x1F80F),
    (0x1F848, 0x1F84F),
    (0x1F85A, 0x1F85F),
    (0x1F888, 0x1F88F),
    (0x1F8AE, 0x1F8AF),
    (0x1F8BC, 0x1F8BF),
    (0x1F8C2, 0x1F8CF),
    (0x1F8D9, 0x1F8FF),
    (0x1F90C, 0x1F93A),
    (0x1F93C, 0x1F945),
    (0x1F947, 0x1F9FF),
    (0x1FA58, 0x1FA5F),
    (0x1FA6E, 0x1FAFF),
    (0x1FC00, 0x1FFFD),
)

_DEFAULT_EMOJI_STARTS = tuple(start for start, _end in DEFAULT_EMOJI_RANGES)
_EXTENDED_PICTOGRAPHIC_STARTS = tuple(start for start, _end in EXTENDED_PICTOGRAPHIC_RANGES)


@dataclass(frozen=True)
class TextSegment:
    text: str
    start: int
    end: int
    is_emoji: bool
    emoji_key: str | None = None


def _in_ranges(
    code_point: int, ranges: tuple[tuple[int, int], ...], starts: tuple[int, ...]
) -> bool:
    slot = bisect_right(starts, code_point) - 1
    if slot < 0:
        return False
    range_start, range_end = ranges[slot]
    return range_start <= code_point <= range_end


def is_default_emoji_glyph(code_point: int) -> bool:
    return _in_ranges(code_point, DEFAULT_EMOJI_RANGES, _DEFAULT_EMOJI_STARTS)


def is_extended_pictographic(code_point: int) -> bool:
    return _in_ranges(code_point, EXTENDED_PICTOGRAPHIC_RANGES, _EXTENDED_PICTOGRAPHIC_STARTS)


def is_regional_indicator(code_point: int) -> bool:
    return REGIONAL_INDICATOR_START <= code_point <= REGIONAL_INDICATOR_END


def is_skin_tone_modifier(code_point: int) -> bool:
    return SKIN_TONE_START <= code_point <= SKIN_TONE_END


def _is_combining_mark(character: str) -> bool:
    return unicodedata.category(character) in ('Mn', 'Mc')


def emoji_filename_candidates(cluster: str) -> tuple[str, ...]:
    """Return ordered Twemoji archive key candidates (without `.svg`) for an emoji cluster."""
    code_points = [ord(character) for character in cluster]
    if not code_points:
        return ()
    has_zwj = ZERO_WIDTH_JOINER in code_points
    candidates: list[str] = []
    if has_zwj:
        exact_key = '-'.join(f'{code_point:x}' for code_point in code_points)
        candidates.append(exact_key)
    stripped_points = [
        code_point for code_point in code_points if code_point != VARIATION_SELECTOR_EMOJI
    ]
    if stripped_points:
        stripped_key = '-'.join(f'{code_point:x}' for code_point in stripped_points)
        if stripped_key not in candidates:
            candidates.append(stripped_key)
    if not has_zwj:
        exact_key = '-'.join(f'{code_point:x}' for code_point in code_points)
        if exact_key not in candidates:
            candidates.append(exact_key)
    return tuple(candidates)


def _match_emoji_cluster(text: str, start_index: int) -> int | None:
    """Return end index of a color emoji cluster at ``start_index``, or ``None``."""
    length = len(text)
    if start_index >= length:
        return None
    first_code = ord(text[start_index])

    if first_code in KEYCAP_BASES:
        cursor = start_index + 1
        if cursor < length and ord(text[cursor]) == VARIATION_SELECTOR_EMOJI:
            cursor += 1
        if cursor < length and ord(text[cursor]) == COMBINING_ENCLOSING_KEYCAP:
            return cursor + 1
        return None

    if is_regional_indicator(first_code):
        if start_index + 1 < length and is_regional_indicator(ord(text[start_index + 1])):
            return start_index + 2
        return None

    if first_code == BLACK_FLAG and start_index + 1 < length:
        tag_cursor = start_index + 1
        while tag_cursor < length and TAG_START <= ord(text[tag_cursor]) <= TAG_END:
            tag_cursor += 1
        if (
            tag_cursor > start_index + 1
            and tag_cursor < length
            and ord(text[tag_cursor]) == CANCEL_TAG
        ):
            return tag_cursor + 1

    if not (is_default_emoji_glyph(first_code) or is_extended_pictographic(first_code)):
        return None

    cursor = start_index + 1
    explicit_text_selector = False
    explicit_emoji_selector = False
    has_skin_tone = False
    has_zwj = False

    if cursor < length and ord(text[cursor]) == VARIATION_SELECTOR_TEXT:
        explicit_text_selector = True
        cursor += 1
    elif cursor < length and ord(text[cursor]) == VARIATION_SELECTOR_EMOJI:
        explicit_emoji_selector = True
        cursor += 1

    if cursor < length and is_skin_tone_modifier(ord(text[cursor])):
        has_skin_tone = True
        cursor += 1

    while cursor + 1 < length and ord(text[cursor]) == ZERO_WIDTH_JOINER:
        next_code = ord(text[cursor + 1])
        if not (is_default_emoji_glyph(next_code) or is_extended_pictographic(next_code)):
            break
        has_zwj = True
        cursor += 2
        if cursor < length and ord(text[cursor]) == VARIATION_SELECTOR_EMOJI:
            cursor += 1
        if cursor < length and is_skin_tone_modifier(ord(text[cursor])):
            cursor += 1

    if explicit_text_selector and not has_zwj:
        return None
    if not (
        is_default_emoji_glyph(first_code) or explicit_emoji_selector or has_skin_tone or has_zwj
    ):
        return None
    return cursor


@lru_cache(maxsize=512)
def _split_non_ascii_emoji_runs(text: str) -> tuple[TextSegment, ...]:
    segments: list[TextSegment] = []
    length = len(text)
    plain_start = 0
    cursor = 0
    while cursor < length:
        emoji_end = _match_emoji_cluster(text, cursor)
        if emoji_end is not None:
            if cursor > plain_start:
                segments.append(
                    TextSegment(
                        text=text[plain_start:cursor], start=plain_start, end=cursor, is_emoji=False
                    )
                )
            cluster_text = text[cursor:emoji_end]
            candidates = emoji_filename_candidates(cluster_text)
            segments.append(
                TextSegment(
                    text=cluster_text,
                    start=cursor,
                    end=emoji_end,
                    is_emoji=True,
                    emoji_key=candidates[0] if candidates else None,
                )
            )
            cursor = emoji_end
            plain_start = emoji_end
        else:
            cursor += 1

    if plain_start < length:
        segments.append(
            TextSegment(
                text=text[plain_start:length], start=plain_start, end=length, is_emoji=False
            )
        )
    return tuple(segments)


def split_emoji_runs(text: str) -> tuple[TextSegment, ...]:
    """Split ``text`` into alternating non-emoji text runs and single emoji cluster segments."""
    if not text:
        return ()
    if text.isascii():
        return (TextSegment(text=text, start=0, end=len(text), is_emoji=False),)
    return _split_non_ascii_emoji_runs(text)


def iter_grapheme_spans(text: str) -> list[tuple[int, int]]:
    """Return ``(start, end)`` character spans keeping emoji and combining sequences atomic."""
    if not text:
        return []
    length = len(text)
    if text.isascii():
        spans: list[tuple[int, int]] = []
        cursor = 0
        while cursor < length:
            if text[cursor] == '\r' and cursor + 1 < length and text[cursor + 1] == '\n':
                spans.append((cursor, cursor + 2))
                cursor += 2
            else:
                spans.append((cursor, cursor + 1))
                cursor += 1
        return spans

    spans = []
    cursor = 0
    while cursor < length:
        emoji_end = _match_emoji_cluster(text, cursor)
        if emoji_end is not None:
            spans.append((cursor, emoji_end))
            cursor = emoji_end
            continue
        if text[cursor] == '\r' and cursor + 1 < length and text[cursor + 1] == '\n':
            spans.append((cursor, cursor + 2))
            cursor += 2
            continue
        cluster_end = cursor + 1
        while cluster_end < length:
            next_char = text[cluster_end]
            next_code = ord(next_char)
            if next_code in (
                VARIATION_SELECTOR_TEXT,
                VARIATION_SELECTOR_EMOJI,
            ) or _is_combining_mark(next_char):
                cluster_end += 1
            else:
                break
        spans.append((cursor, cluster_end))
        cursor = cluster_end
    return spans


def previous_grapheme_index(text: str, index: int) -> int:
    clamped = max(0, min(index, len(text)))
    if clamped <= 0:
        return 0
    if text.isascii():
        if clamped >= 2 and text[clamped - 2 : clamped] == '\r\n':
            return clamped - 2
        return clamped - 1
    spans = iter_grapheme_spans(text)
    for span_start, span_end in spans:
        if span_start < clamped <= span_end:
            return span_start
    return 0


def next_grapheme_index(text: str, index: int) -> int:
    length = len(text)
    clamped = max(0, min(index, length))
    if clamped >= length:
        return length
    if text.isascii():
        if text[clamped : clamped + 2] == '\r\n':
            return clamped + 2
        return clamped + 1
    spans = iter_grapheme_spans(text)
    for span_start, span_end in spans:
        if span_start <= clamped < span_end:
            return span_end
    return length


def clamp_grapheme_boundary(text: str, index: int, *, prefer_right: bool = False) -> int:
    length = len(text)
    clamped = max(0, min(index, length))
    if clamped in (0, length) or text.isascii():
        return clamped
    for span_start, span_end in iter_grapheme_spans(text):
        if clamped in (span_start, span_end):
            return clamped
        if span_start < clamped < span_end:
            return span_end if prefer_right else span_start
    return clamped
