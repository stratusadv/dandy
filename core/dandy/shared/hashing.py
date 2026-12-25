from __future__ import annotations

import hashlib
import json
import re
from collections import deque
from pathlib import PurePath
from typing import Any, Callable

from pydantic_core import PydanticSerializationError

SHALLOW_STRING_KEEP = 32

# measured: above this raw length, shallow canonicalization avoids splitting the
# entire multi-MB payload into one giant list of words in memory.
_SHALLOW_FAST_THRESHOLD = SHALLOW_STRING_KEEP * 32
_FOLD_CHUNK_SIZE = 65_536
_WHITESPACE_RE = re.compile(r'\s')

HASH_LENGTH = 32


def dump_model(model_dump: Callable[..., Any]) -> Any:
    """A bound JSON-mode ``model_dump`` with a python-mode fallback.

    Dynamic seam: a model dump is arbitrary pydantic state, so neither the
    callable's return nor the fallback shape is a type this layer can name.

    Some state (for example, an ``Ellipsis`` placeholder inside a schema) is
    not JSON-serializable, so when JSON mode fails the raw python-mode dump
    is used and ``canonicalize`` handles whatever it returns. Pass the
    unoverridden dump (``super().model_dump``) when the class's own
    ``model_dump`` reshapes state for the wire.
    """
    try:
        return model_dump(mode='json')
    except (TypeError, ValueError, PydanticSerializationError):
        return model_dump()


def _shallow_fold_large_string(value: str) -> str:
    if _WHITESPACE_RE.search(value) is None:
        return f'{len(value)}:{value[:SHALLOW_STRING_KEEP]}...{value[-SHALLOW_STRING_KEEP:]}'

    # measured: streaming in fixed chunks keeps peak memory O(1) while matching
    # `' '.join(value.split())` character-for-character.
    max_unfolded = SHALLOW_STRING_KEEP * 2
    total_non_ws = 0
    word_count = 0
    prev_was_non_ws = False
    head_parts: list[str] = []
    head_len = 0
    tail_parts: deque[str] = deque()
    tail_len = 0

    for start in range(0, len(value), _FOLD_CHUNK_SIZE):
        chunk = value[start : start + _FOLD_CHUNK_SIZE]
        words = chunk.split()
        if not words:
            prev_was_non_ws = False
            continue

        merged_first = prev_was_non_ws and not chunk[0].isspace()
        for word_index, word in enumerate(words):
            total_non_ws += len(word)
            if word_index == 0 and merged_first:
                piece = word
            else:
                word_count += 1
                piece = f' {word}' if word_count > 1 else word

            if head_len < max_unfolded:
                need = max_unfolded - head_len
                head_parts.append(piece[:need])
                head_len += min(len(piece), need)

            tail_parts.append(piece)
            tail_len += len(piece)
            while tail_len > SHALLOW_STRING_KEEP and len(tail_parts) > 1:
                if tail_len - len(tail_parts[0]) >= SHALLOW_STRING_KEEP:
                    tail_len -= len(tail_parts.popleft())
                else:
                    break

        prev_was_non_ws = not chunk[-1].isspace()

    if word_count == 0:
        return ''

    folded_len = total_non_ws + word_count - 1
    head_text = ''.join(head_parts)
    if folded_len <= max_unfolded:
        return head_text

    tail_text = ''.join(tail_parts)[-SHALLOW_STRING_KEEP:]
    return f'{folded_len}:{head_text[:SHALLOW_STRING_KEEP]}...{tail_text}'


def _shallow_fold_string(value: str) -> str:
    if len(value) > _SHALLOW_FAST_THRESHOLD:
        return _shallow_fold_large_string(value)

    folded = ' '.join(value.split())

    if len(folded) > SHALLOW_STRING_KEEP * 2:
        return f'{len(folded)}:{folded[:SHALLOW_STRING_KEEP]}...{folded[-SHALLOW_STRING_KEEP:]}'

    return folded


def canonicalize(value: Any, shallow: bool = False) -> Any:
    """Reduce a value to a deterministic JSON-serializable form.

    Dynamic seam: the hashable universe is arbitrary user and model state, so
    input and output shapes are open-ended by construction.

    Whitespace runs in strings fold to a single space, dict keys stringify,
    sets and frozensets sort, paths become strings, classes reduce to their
    module and qualname, and nested Dandy objects (anything carrying a
    ``deep_hash``) stand in as their class name plus digest. In the shallow
    level, long strings additionally reduce to a length plus head and tail
    fingerprint, keeping the digest cheap over large payloads.
    """
    if isinstance(value, str):
        value = _shallow_fold_string(value) if shallow else ' '.join(value.split())

    elif isinstance(value, dict):
        value = {str(key): canonicalize(item, shallow) for key, item in value.items()}

    elif isinstance(value, (list, tuple)):
        value = [canonicalize(item, shallow) for item in value]

    elif isinstance(value, (set, frozenset)):
        value = sorted((canonicalize(item, shallow) for item in value), key=repr)

    elif isinstance(value, type):
        value = {'__module__': value.__module__, '__qualname__': value.__qualname__}

    elif isinstance(value, PurePath):
        value = str(value)

    elif hasattr(value, 'deep_hash'):
        digest = getattr(value, 'shallow_hash' if shallow else 'deep_hash')()
        value = {'__qualname__': value.__class__.__qualname__, '__digest__': digest}

    elif hasattr(value, 'model_dump'):
        value = canonicalize(dump_model(value.model_dump), shallow)

    return value


def _digest(payload: Any) -> str:
    # Dynamic seam: the payload is whatever canonicalize produced for arbitrary
    # state, serialized here rather than typed.
    try:
        serialized = json.dumps(payload, sort_keys=True, separators=(',', ':'), default=repr)
    except (TypeError, ValueError):
        serialized = repr(payload)

    return hashlib.sha256(serialized.encode('utf-8')).hexdigest()[:HASH_LENGTH]


class HashMixin:
    """Two-level state hashing for duplicate detection and cache keys.

    ``shallow_hash`` is the cheap level: the full structure of the state with
    every long string reduced to a length plus head and tail fingerprint, so
    it stays fast over large payloads and can be counted at volume.
    ``deep_hash`` is the exact level: a digest of the fully canonicalized
    state, so two objects share one deep hash only when they hold the same
    state. ``__hash__`` follows the deep level, which makes mixin classes
    usable in sets and as dict keys (plain pydantic models are unhashable, so
    this is what makes them keyable at all). Equality is left to each class's
    own semantics, so for duplicate detection compare ``deep_hash()`` values
    directly rather than relying on set or dict membership alone.
    """

    def hash_state(self) -> Any:
        """The state that both hash levels digest.

        Dynamic seam: the state is whatever the mixed-in object holds, so its
        shape is open-ended by construction.

        Pydantic models dump to their JSON-mode field values; anything else
        falls back to its instance attributes. Subclasses override this when
        the object's identity lives in class attributes or when the model's
        own dump method reshapes state (for example, to the wire shape).
        """
        if hasattr(self, 'model_dump'):
            return dump_model(self.model_dump)

        return vars(self)

    def shallow_hash(self) -> str:
        """Cheap state digest for high-volume duplicate counting."""
        return _digest([self.__class__.__qualname__, canonicalize(self.hash_state(), shallow=True)])

    def deep_hash(self) -> str:
        """Exact state digest: equal state hashes equal, changed state does not."""
        state = canonicalize(self.hash_state(), shallow=False)
        return _digest([self.__class__.__qualname__, state])

    def __hash__(self) -> int:
        return hash(self.deep_hash())
