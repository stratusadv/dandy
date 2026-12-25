import re
import uuid
from dataclasses import dataclass
from datetime import datetime, UTC

from dandy_ide.domain.serialization import JsonObject

_CHOICE_CONJUNCTION_RE = re.compile(
    r'^(?:\s*(?:,\s*(?:and|or)\b|,|&|\+|/|\band\b|\bor\b)\s*)', re.IGNORECASE
)
_LEADING_CHOICE_TOKEN_RE = re.compile(
    r'^(?:(option|choice)\s+|(#))?([1-4])(?!(?:\.\d|\d))(\s*[.)])?', re.IGNORECASE
)
_LEADING_LIST_PREFIX_RE = re.compile(r'^(?:options|choices)\s+', re.IGNORECASE)
_LEADING_BOUNDARY_RE = re.compile(
    r'^(?:$|\r?\n|,(?!\d)|[ \t]*[;:\-–—(]|[ \t]+(?:but|with|plus|also|and|or|except|unless|without|then|however|while)\b)',
    re.IGNORECASE,
)
_EXPLICIT_PLURAL_RE = re.compile(
    r'\b(?:options|choices)\s+([1-4](?:\s*(?:,\s*(?:and|or)\b|,|&|\+|/|\band\b|\bor\b)\s*#?[1-4])+)(?!\d)',
    re.IGNORECASE,
)
_EXPLICIT_SINGLE_RE = re.compile(
    r'(?:\b(?:option|choice)\s+|(?<![\w#])#)([1-4])(?!(?:\.\d|\d))', re.IGNORECASE
)
_INLINE_DIGIT_RE = re.compile(r'#?([1-4])(?!(?:\.\d|\d))')


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec='seconds')


@dataclass
class SpecQuestion:
    id: str
    question: str
    context: str = ''
    options: tuple[str, ...] = ()
    answer: str | None = None
    created_at: str = ''
    answered_at: str | None = None

    def __post_init__(self) -> None:
        if not self.created_at:
            self.created_at = _utc_now()
        if not isinstance(self.options, tuple):
            self.options = tuple(str(opt).strip() for opt in self.options if str(opt).strip())

    @property
    def answered(self) -> bool:
        return self.answer is not None and bool(self.answer.strip())

    @property
    def recommended_option(self) -> str | None:
        return self.options[0] if self.options else None

    @classmethod
    def create(
        cls, question: str, *, context: str = '', options: tuple[str, ...] | list[str] = ()
    ) -> 'SpecQuestion':
        cleaned_question = question.strip()
        if not cleaned_question:
            error_message = 'Specification question cannot be empty'
            raise ValueError(error_message)
        cleaned_options = tuple(
            str(option).strip() for option in options if isinstance(option, str) and option.strip()
        )[:4]
        return cls(
            id=uuid.uuid4().hex[:12],
            question=cleaned_question,
            context=context.strip(),
            options=cleaned_options,
            answer=None,
            created_at=_utc_now(),
            answered_at=None,
        )

    def _resolve_with_indices(self, raw_text: str) -> tuple[str, tuple[int, ...]]:
        cleaned = raw_text.strip()
        if not cleaned or not self.options:
            return cleaned, ()

        lowered = cleaned.casefold()
        for idx, option in enumerate(self.options):
            if lowered == option.casefold():
                return option, (idx,)

        matched_indices: list[int] = []
        option_count = len(self.options)

        def _record(option_index: int) -> str:
            if option_index not in matched_indices:
                matched_indices.append(option_index)
            return self.options[option_index]

        pos = 0
        had_explicit_prefix = False
        prefix_match = _LEADING_LIST_PREFIX_RE.match(cleaned)
        if prefix_match is not None:
            pos = prefix_match.end()
            had_explicit_prefix = True

        parts: list[str] = []
        leading_indices: list[int] = []
        first_match = _LEADING_CHOICE_TOKEN_RE.match(cleaned[pos:])
        leading_end = 0
        if first_match is not None:
            first_idx = int(first_match.group(3)) - 1
            if 0 <= first_idx < option_count:
                explicit_marker = bool(
                    had_explicit_prefix
                    or first_match.group(1)
                    or first_match.group(2)
                    or first_match.group(4)
                )
                leading_indices.append(first_idx)
                parts.append(self.options[first_idx])
                cursor = pos + first_match.end()
                while True:
                    conj_match = _CHOICE_CONJUNCTION_RE.match(cleaned[cursor:])
                    if conj_match is None:
                        break
                    after_conj = cursor + conj_match.end()
                    next_match = _LEADING_CHOICE_TOKEN_RE.match(cleaned[after_conj:])
                    if next_match is None:
                        break
                    next_idx = int(next_match.group(3)) - 1
                    if not (0 <= next_idx < option_count):
                        break
                    if next_match.group(1) or next_match.group(2) or next_match.group(4):
                        explicit_marker = True
                    parts.append(conj_match.group(0))
                    parts.append(self.options[next_idx])
                    leading_indices.append(next_idx)
                    cursor = after_conj + next_match.end()

                remainder = cleaned[cursor:]
                boundary_ok = bool(_LEADING_BOUNDARY_RE.match(remainder)) or (
                    explicit_marker
                    and (not remainder or remainder[0].isspace() or remainder[0] in ',;:-–—(')
                )
                if boundary_ok:
                    leading_end = cursor
                    for idx in leading_indices:
                        if idx not in matched_indices:
                            matched_indices.append(idx)

        if leading_end > 0:
            head = ''.join(parts)
            tail = cleaned[leading_end:]
            if (
                tail
                and tail[0] == ' '
                and _LEADING_CHOICE_TOKEN_RE.match(cleaned[pos:])
                and cleaned[:leading_end].rstrip().endswith(('.', ')'))
            ):
                tail = ' —' + tail
        else:
            head = ''
            tail = cleaned

        def _replace_plural(match: re.Match[str]) -> str:
            segment = match.group(1)
            local_indices: list[int] = []

            def _sub_digit(num_match: re.Match[str]) -> str:
                idx = int(num_match.group(1)) - 1
                if 0 <= idx < option_count:
                    local_indices.append(idx)
                    return _record(idx)
                return num_match.group(0)

            replaced = _INLINE_DIGIT_RE.sub(_sub_digit, segment)
            return replaced if local_indices else match.group(0)

        def _replace_single(match: re.Match[str]) -> str:
            idx = int(match.group(1)) - 1
            if 0 <= idx < option_count:
                return _record(idx)
            return match.group(0)

        tail = _EXPLICIT_PLURAL_RE.sub(_replace_plural, tail)
        tail = _EXPLICIT_SINGLE_RE.sub(_replace_single, tail)
        resolved = (head + tail).strip()
        return resolved, tuple(matched_indices)

    def resolve_answer(self, raw_text: str) -> str:
        resolved, _indices = self._resolve_with_indices(raw_text)
        return resolved

    def referenced_option_indices(self, raw_text: str) -> tuple[int, ...]:
        cleaned = raw_text.strip()
        if not cleaned or not self.options:
            return ()
        _resolved, indices = self._resolve_with_indices(cleaned)
        found = list(indices)
        lowered = cleaned.casefold()
        for idx, option in enumerate(self.options):
            if idx not in found and len(option) >= 3 and option.casefold() in lowered:
                found.append(idx)
        return tuple(found)

    def answer_with(self, text: str) -> None:
        cleaned = self.resolve_answer(text)
        if not cleaned:
            error_message = 'Question answer cannot be empty'
            raise ValueError(error_message)
        self.answer = cleaned
        self.answered_at = _utc_now()

    def to_dict(self) -> JsonObject:
        return {
            'id': self.id,
            'question': self.question,
            'context': self.context,
            'options': list(self.options),
            'answer': self.answer,
            'created_at': self.created_at,
            'answered_at': self.answered_at,
        }

    @classmethod
    def from_dict(cls, data: JsonObject) -> 'SpecQuestion':
        raw_options = data.get('options')
        options = (
            tuple(
                str(item).strip() for item in raw_options if isinstance(item, str) and item.strip()
            )[:4]
            if isinstance(raw_options, list)
            else ()
        )
        raw_answer = data.get('answer')
        answer = (
            str(raw_answer).strip() if isinstance(raw_answer, str) and raw_answer.strip() else None
        )
        raw_answered_at = data.get('answered_at')
        answered_at = (
            str(raw_answered_at) if isinstance(raw_answered_at, str) and raw_answered_at else None
        )
        return cls(
            id=str(data.get('id') or uuid.uuid4().hex[:12]),
            question=str(data.get('question') or '').strip(),
            context=str(data.get('context') or '').strip(),
            options=options,
            answer=answer,
            created_at=str(data.get('created_at') or _utc_now()),
            answered_at=answered_at,
        )
