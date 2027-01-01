from dataclasses import dataclass

from dandy_ide.domain.palette.categories import PaletteCategory

_PATH_SEPARATORS: frozenset[str] = frozenset({'/', '\\'})
_WORD_SEPARATORS: frozenset[str] = frozenset({'_', '-', '.', ' ', ':', '(', '[', '{'})
_ALL_SEPARATORS: frozenset[str] = _PATH_SEPARATORS | _WORD_SEPARATORS

_EXPLICIT_CATEGORY_PREFIXES: tuple[tuple[str, PaletteCategory], ...] = (
    ('file:', PaletteCategory.FILE),
    ('f:', PaletteCategory.FILE),
    ('chat:', PaletteCategory.CHAT),
    ('c:', PaletteCategory.CHAT),
    ('spec:', PaletteCategory.SPEC),
    ('s:', PaletteCategory.SPEC),
    ('plan:', PaletteCategory.PLAN),
    ('p:', PaletteCategory.PLAN),
    ('task:', PaletteCategory.TASK),
    ('t:', PaletteCategory.TASK),
    ('dev:', PaletteCategory.DEVIATION),
    ('d:', PaletteCategory.DEVIATION),
    ('cmd:', PaletteCategory.COMMAND),
    ('set:', PaletteCategory.SETTING),
)

_MAX_DP_TOKEN_LENGTH = 32
_MAX_DP_TEXT_LENGTH = 160
_MAX_DP_TOTAL_POSITIONS = 40
_ASCII_CHAR_BITS: tuple[int, ...] = tuple(1 << code for code in range(128))


def text_char_mask(text_lower: str) -> int:
    """Compute a 128-bit ASCII presence mask for O(1) non-match rejection."""
    mask = 0
    bits = _ASCII_CHAR_BITS
    for character in text_lower:
        code = ord(character)
        if code < 128:
            mask |= bits[code]
    return mask


@dataclass(frozen=True)
class ParsedPaletteQuery:
    raw: str
    text: str
    tokens: tuple[str, ...]
    category_override: PaletteCategory | None = None
    line_number: int | None = None


@dataclass(frozen=True)
class PaletteMatch:
    score: int
    title_positions: tuple[int, ...] = ()
    subtitle_positions: tuple[int, ...] = ()


def _split_line_suffix(raw_text: str) -> tuple[str, int | None]:
    stripped = raw_text.strip()
    if not stripped:
        return ('', None)
    colon_index = stripped.rfind(':')
    if colon_index == -1:
        return (stripped, None)
    suffix = stripped[colon_index + 1 :].strip()
    if not suffix or not suffix.isdigit():
        return (stripped, None)
    line_number = int(suffix)
    if line_number <= 0:
        return (stripped, None)
    before = stripped[:colon_index].strip()
    return (before, line_number)


def parse_palette_query(raw_query: str) -> ParsedPaletteQuery:
    stripped = raw_query.strip()
    if not stripped:
        return ParsedPaletteQuery(raw=raw_query, text='', tokens=())

    category_override: PaletteCategory | None = None
    remainder = stripped
    if remainder.startswith('>'):
        category_override = PaletteCategory.COMMAND
        remainder = remainder[1:].lstrip()
    elif remainder.startswith(','):
        category_override = PaletteCategory.SETTING
        remainder = remainder[1:].lstrip()
    else:
        lowered = remainder.lower()
        for prefix, category in _EXPLICIT_CATEGORY_PREFIXES:
            if lowered.startswith(prefix):
                category_override = category
                remainder = remainder[len(prefix) :].lstrip()
                break

    line_number: int | None = None
    if category_override in (None, PaletteCategory.FILE):
        before_line, parsed_line = _split_line_suffix(remainder)
        if parsed_line is not None:
            line_number = parsed_line
            remainder = before_line
            if category_override is None:
                category_override = PaletteCategory.FILE

    normalized_text = remainder.strip().lower()
    tokens = tuple(part for part in normalized_text.split() if part)
    return ParsedPaletteQuery(
        raw=raw_query,
        text=normalized_text,
        tokens=tokens,
        category_override=category_override,
        line_number=line_number,
    )


def _is_boundary_at(text: str, index: int) -> bool:
    if index <= 0:
        return True
    previous = text[index - 1]
    current = text[index]
    if previous in _ALL_SEPARATORS:
        return True
    if previous.islower() and current.isupper():
        return True
    return previous.isalpha() != current.isalpha() and current.isalnum()


def _boundary_bonus(text: str, index: int) -> int:
    if index <= 0:
        return 48
    previous = text[index - 1]
    current = text[index]
    if previous in _PATH_SEPARATORS:
        return 42
    if previous in _WORD_SEPARATORS:
        return 36
    if previous.islower() and current.isupper():
        return 34
    if previous.isalpha() != current.isalpha() and current.isalnum():
        return 22
    return 0


def _score_fuzzy_subsequence(
    token: str, text: str, text_lower: str
) -> tuple[int, tuple[int, ...]] | None:
    token_len = len(token)
    text_len = len(text_lower)
    if token_len == 1:
        return None

    scan_index = 0
    greedy_positions: list[int] = []
    for character in token:
        found = text_lower.find(character, scan_index)
        if found == -1:
            return None
        greedy_positions.append(found)
        scan_index = found + 1

    if token_len > _MAX_DP_TOKEN_LENGTH or text_len > _MAX_DP_TEXT_LENGTH:
        span = greedy_positions[-1] - greedy_positions[0] + 1
        rough_score = max(90, 260 - min(120, span - token_len) - min(50, greedy_positions[0]))
        return (rough_score, tuple(greedy_positions))

    # measured: collect match positions via str.find and compute boundary bonuses only for
    # matched positions instead of scanning every character of the candidate string.
    match_lists: list[list[int]] = []
    boundary_cache: dict[int, int] = {}
    for character in token:
        positions: list[int] = []
        pos = text_lower.find(character)
        while pos != -1:
            positions.append(pos)
            if pos not in boundary_cache:
                boundary_cache[pos] = _boundary_bonus(text, pos)
            pos = text_lower.find(character, pos + 1)
        match_lists.append(positions)

    prev_positions = match_lists[0]
    prev_scores = [16 + boundary_cache[pos] - min(24, pos) for pos in prev_positions]
    backpointers: list[list[int]] = []

    for token_index in range(1, token_len):
        curr_positions = match_lists[token_index]
        curr_scores: list[int] = []
        curr_parents: list[int] = []
        for pos in curr_positions:
            best_score = -10_000_000
            best_parent = -1
            pos_bonus = boundary_cache[pos]
            for prev_idx, prev_pos in enumerate(prev_positions):
                if prev_pos >= pos:
                    break
                prev_val = prev_scores[prev_idx]
                if prev_val <= -9_000_000:
                    continue
                if pos == prev_pos + 1:
                    transition = 30
                else:
                    gap = pos - prev_pos - 1
                    transition = pos_bonus - min(18, gap * 2)
                candidate = prev_val + 16 + transition
                if candidate > best_score:
                    best_score = candidate
                    best_parent = prev_idx
            curr_scores.append(best_score)
            curr_parents.append(best_parent)
        backpointers.append(curr_parents)
        prev_positions = curr_positions
        prev_scores = curr_scores

    best_final_idx = -1
    best_final_score = -10_000_000
    for idx, score_val in enumerate(prev_scores):
        if score_val > best_final_score:
            best_final_score = score_val
            best_final_idx = idx
    if best_final_idx == -1 or best_final_score <= -9_000_000:
        return None

    positions_reversed = [match_lists[-1][best_final_idx]]
    cursor = best_final_idx
    for step in range(token_len - 2, -1, -1):
        cursor = backpointers[step][cursor]
        positions_reversed.append(match_lists[step][cursor])
    positions_reversed.reverse()

    per_char = best_final_score / token_len
    span_overhead = (positions_reversed[-1] - positions_reversed[0] + 1) - token_len
    span_penalty = min(90, span_overhead * 3)
    length_penalty = min(55, (text_len - token_len) // 2)
    normalized = max(60, min(485, round(120 + per_char * 6.5) - span_penalty - length_penalty))
    return (normalized, tuple(positions_reversed))


def score_text_match(token: str, text: str, text_lower: str) -> tuple[int, tuple[int, ...]] | None:
    token_len = len(token)
    text_len = len(text_lower)
    if token_len == 0 or token_len > text_len:
        return None

    first_found = text_lower.find(token)
    if first_found == -1:
        if token_len == 1:
            return None
        return _score_fuzzy_subsequence(token, text, text_lower)

    if token_len == text_len:
        return (1000, tuple(range(token_len)))

    last_sep = max(text_lower.rfind('/'), text_lower.rfind('\\'))
    dot_index = text_lower.rfind('.')
    if dot_index > last_sep + 1 and text_lower[last_sep + 1 : dot_index] == token:
        stem_start = last_sep + 1
        stem_base = 945 if last_sep == -1 else 910
        return (
            stem_base - min(60, text_len - token_len),
            tuple(range(stem_start, stem_start + token_len)),
        )

    best_substring_score: int | None = None
    best_substring_start = -1
    found = first_found
    length_penalty = min(65, text_len - token_len)
    while found != -1:
        end_pos = found + token_len
        ends_on_boundary = end_pos == text_len or _is_boundary_at(text, end_pos)
        if found == 0:
            candidate = 840 + (45 if ends_on_boundary else 0) - length_penalty
        elif text[found - 1] in _PATH_SEPARATORS:
            candidate = 795 + (40 if ends_on_boundary else 0) - length_penalty
        elif _is_boundary_at(text, found):
            candidate = 735 + (35 if ends_on_boundary else 0) - min(40, found) - length_penalty
        else:
            candidate = 520 + (20 if ends_on_boundary else 0) - min(50, found * 2) - length_penalty
        if best_substring_score is None or candidate > best_substring_score:
            best_substring_score = candidate
            best_substring_start = found
        found = text_lower.find(token, found + 1)

    return (
        best_substring_score if best_substring_score is not None else 0,
        tuple(range(best_substring_start, best_substring_start + token_len)),
    )


def _greedy_subsequence_bounds(
    token: str, text: str, text_lower: str
) -> tuple[int, int, int] | None:
    scan_index = 0
    first_position = -1
    last_position = -1
    greedy_bonus = 0
    previous_greedy = -2
    for character in token:
        found = text_lower.find(character, scan_index)
        if found == -1:
            return None
        if first_position == -1:
            first_position = found
        if found == previous_greedy + 1:
            greedy_bonus += 30
        else:
            greedy_bonus += _boundary_bonus(text, found)
        previous_greedy = found
        last_position = found
        scan_index = found + 1
    return first_position, last_position, greedy_bonus


def _collect_fuzzy_position_lists(
    token: str, text: str, text_lower: str
) -> tuple[list[list[int]], dict[int, int]] | None:
    match_lists: list[list[int]] = []
    boundary_cache: dict[int, int] = {}
    total_positions = 0
    for character in token:
        positions: list[int] = []
        position = text_lower.find(character)
        while position != -1:
            positions.append(position)
            total_positions += 1
            if total_positions > _MAX_DP_TOTAL_POSITIONS:
                return None
            if position not in boundary_cache:
                boundary_cache[position] = _boundary_bonus(text, position)
            position = text_lower.find(character, position + 1)
        match_lists.append(positions)
    return match_lists, boundary_cache


def _score_fuzzy_subsequence_value(token: str, text: str, text_lower: str) -> int | None:
    """Score-only fuzzy subsequence matcher avoiding highlight position allocations."""
    token_len = len(token)
    text_len = len(text_lower)
    if token_len == 1:
        return None

    greedy_bounds = _greedy_subsequence_bounds(token, text, text_lower)
    if greedy_bounds is None:
        return None
    first_position, last_position, greedy_bonus = greedy_bounds

    if token_len > _MAX_DP_TOKEN_LENGTH or text_len > _MAX_DP_TEXT_LENGTH:
        span = last_position - first_position + 1
        return max(90, 260 - min(120, span - token_len) - min(50, first_position))

    collected = _collect_fuzzy_position_lists(token, text, text_lower)
    if collected is None:
        span_overhead = (last_position - first_position + 1) - token_len
        span_penalty = min(90, span_overhead * 3)
        length_penalty = min(55, (text_len - token_len) // 2)
        per_char = (16 * token_len + greedy_bonus - min(24, first_position)) / token_len
        return max(60, min(485, round(120 + per_char * 6.5) - span_penalty - length_penalty))
    match_lists, boundary_cache = collected

    prev_positions = match_lists[0]
    prev_scores = [16 + boundary_cache[position] - min(24, position) for position in prev_positions]
    prev_starts = list(prev_positions)

    for token_index in range(1, token_len):
        curr_positions = match_lists[token_index]
        curr_scores: list[int] = []
        curr_starts: list[int] = []
        for position in curr_positions:
            best_score = -10_000_000
            best_start = position
            position_bonus = boundary_cache[position]
            for prev_index, prev_position in enumerate(prev_positions):
                if prev_position >= position:
                    break
                prev_val = prev_scores[prev_index]
                if prev_val <= -9_000_000:
                    continue
                if position == prev_position + 1:
                    transition = 30
                else:
                    gap = position - prev_position - 1
                    transition = position_bonus - min(18, gap * 2)
                candidate = prev_val + 16 + transition
                if candidate > best_score:
                    best_score = candidate
                    best_start = prev_starts[prev_index]
            curr_scores.append(best_score)
            curr_starts.append(best_start)
        prev_positions = curr_positions
        prev_scores = curr_scores
        prev_starts = curr_starts

    best_final_index = -1
    best_final_score = -10_000_000
    for index, score_val in enumerate(prev_scores):
        if score_val > best_final_score:
            best_final_score = score_val
            best_final_index = index
    if best_final_index == -1 or best_final_score <= -9_000_000:
        return None

    per_char = best_final_score / token_len
    span_overhead = (
        prev_positions[best_final_index] - prev_starts[best_final_index] + 1
    ) - token_len
    span_penalty = min(90, span_overhead * 3)
    length_penalty = min(55, (text_len - token_len) // 2)
    return max(60, min(485, round(120 + per_char * 6.5) - span_penalty - length_penalty))


def score_text_match_value(token: str, text: str, text_lower: str) -> int | None:
    """Score-only text match used by CommandPalette.filtered() to skip position tuple allocations."""
    token_len = len(token)
    text_len = len(text_lower)
    if token_len == 0 or token_len > text_len:
        return None

    first_found = text_lower.find(token)
    if first_found == -1:
        if token_len == 1:
            return None
        return _score_fuzzy_subsequence_value(token, text, text_lower)

    if token_len == text_len:
        return 1000

    last_sep = max(text_lower.rfind('/'), text_lower.rfind('\\'))
    dot_index = text_lower.rfind('.')
    if dot_index > last_sep + 1 and text_lower[last_sep + 1 : dot_index] == token:
        stem_base = 945 if last_sep == -1 else 910
        return stem_base - min(60, text_len - token_len)

    best_substring_score: int | None = None
    found = first_found
    length_penalty = min(65, text_len - token_len)
    while found != -1:
        end_pos = found + token_len
        ends_on_boundary = end_pos == text_len or _is_boundary_at(text, end_pos)
        if found == 0:
            candidate = 840 + (45 if ends_on_boundary else 0) - length_penalty
        elif text[found - 1] in _PATH_SEPARATORS:
            candidate = 795 + (40 if ends_on_boundary else 0) - length_penalty
        elif _is_boundary_at(text, found):
            candidate = 735 + (35 if ends_on_boundary else 0) - min(40, found) - length_penalty
        else:
            candidate = 520 + (20 if ends_on_boundary else 0) - min(50, found * 2) - length_penalty
        if best_substring_score is None or candidate > best_substring_score:
            best_substring_score = candidate
        found = text_lower.find(token, found + 1)

    return best_substring_score if best_substring_score is not None else 0


def score_palette_item_score(
    parsed: ParsedPaletteQuery,
    *,
    title: str,
    title_lower: str,
    subtitle: str,
    subtitle_lower: str,
    category_value: str,
    title_mask: int,
    subtitle_mask: int,
    category_mask: int,
    token_masks: tuple[int, ...],
    base_priority: int = 0,
) -> int | None:
    """Fast score-only palette matcher using precomputed ASCII bitmasks for O(1) rejection."""
    if not parsed.tokens:
        return 100 + base_priority

    total_token_score = 0
    all_in_title = True

    for token, token_mask in zip(parsed.tokens, token_masks, strict=True):
        is_path_token = '/' in token or '\\' in token
        best_score: int | None = None
        matched_title = False

        if not is_path_token and (title_mask & token_mask) == token_mask:
            title_score = score_text_match_value(token, title, title_lower)
            if title_score is not None:
                best_score = title_score
                matched_title = True

        if (
            subtitle
            and (subtitle_mask & token_mask) == token_mask
            and (is_path_token or best_score is None or best_score < 680)
        ):
            sub_raw_score = score_text_match_value(token, subtitle, subtitle_lower)
            if sub_raw_score is not None and (is_path_token or sub_raw_score >= 220):
                sub_weight = 0.95 if is_path_token else 0.68
                weighted_sub = round(sub_raw_score * sub_weight)
                if best_score is None or weighted_sub > best_score:
                    best_score = weighted_sub
                    matched_title = False

        if best_score is None and category_value and (category_mask & token_mask) == token_mask:
            category_score = score_text_match_value(token, category_value, category_value)
            if category_score is not None:
                best_score = round(category_score * 0.35)
                matched_title = False

        if best_score is None:
            return None

        total_token_score += best_score
        if not matched_title:
            all_in_title = False

    token_count = len(parsed.tokens)
    average_score = round(total_token_score / token_count)
    if token_count > 1:
        if all_in_title:
            average_score += 55
        if parsed.text in title_lower:
            average_score += 75
        elif parsed.text in subtitle_lower:
            average_score += 30

    return average_score + base_priority


def score_palette_item(
    parsed: ParsedPaletteQuery,
    *,
    title: str,
    title_lower: str,
    subtitle: str,
    subtitle_lower: str,
    category_value: str,
    base_priority: int = 0,
) -> PaletteMatch | None:
    if not parsed.tokens:
        return PaletteMatch(score=100 + base_priority)

    title_hits: set[int] = set()
    subtitle_hits: set[int] = set()
    total_token_score = 0
    all_in_title = True

    for token in parsed.tokens:
        is_path_token = '/' in token or '\\' in token
        title_match = score_text_match(token, title, title_lower) if not is_path_token else None

        best_score: int | None = None
        best_field = ''
        best_positions: tuple[int, ...] = ()

        if title_match is not None:
            best_score, best_positions = title_match
            best_field = 'title'

        # measured: non-path subtitle scores are capped at round(1000 * 0.68) == 680, so a strong
        # title match can skip scoring subtitle completely without changing ranking.
        if subtitle and (is_path_token or best_score is None or best_score < 680):
            subtitle_match = score_text_match(token, subtitle, subtitle_lower)
            if subtitle_match is not None:
                sub_raw_score, sub_positions = subtitle_match
                if is_path_token or sub_raw_score >= 220:
                    sub_weight = 0.95 if is_path_token else 0.68
                    weighted_sub = round(sub_raw_score * sub_weight)
                    if best_score is None or weighted_sub > best_score:
                        best_score = weighted_sub
                        best_field = 'subtitle'
                        best_positions = sub_positions

        if best_score is None and category_value:
            category_match = score_text_match(token, category_value, category_value)
            if category_match is not None:
                best_score = round(category_match[0] * 0.35)
                best_field = 'category'

        if best_score is None:
            return None

        total_token_score += best_score
        if best_field == 'title':
            title_hits.update(best_positions)
        else:
            all_in_title = False
            if best_field == 'subtitle':
                subtitle_hits.update(best_positions)

    token_count = len(parsed.tokens)
    average_score = round(total_token_score / token_count)
    if token_count > 1:
        if all_in_title:
            average_score += 55
        if parsed.text in title_lower:
            average_score += 75
        elif parsed.text in subtitle_lower:
            average_score += 30

    return PaletteMatch(
        score=average_score + base_priority,
        title_positions=tuple(sorted(title_hits)),
        subtitle_positions=tuple(sorted(subtitle_hits)),
    )


def match_positions(query: str, text: str) -> tuple[int, ...]:
    parsed = parse_palette_query(query)
    if not parsed.tokens or not text:
        return ()
    text_lower = text.lower()
    if len(parsed.tokens) == 1:
        matched = score_text_match(parsed.tokens[0], text, text_lower)
        return matched[1] if matched is not None else ()
    hits: set[int] = set()
    for token in parsed.tokens:
        matched = score_text_match(token, text, text_lower)
        if matched is not None:
            hits.update(matched[1])
    return tuple(sorted(hits))
