import random
import re
import string
from typing import Any, Iterable

from pydantic import ValidationError

# Cap in characters for external output fed back into the model's
# conversation: command output, tool results, and large file, search, and
# listing results are all limited to this length so one oversized result can
# never blow past the context window.
#
# This is the framework's context-budget constant. Raising it lets the agent
# see more of a file or command per call (far fewer paging calls) at the cost of
# a heavier conversation: every round's result stays verbatim in the history
# until compaction, and compaction triggers at COMPACTION_TRIGGER_RATIO (0.80)
# of CONTEXT_SIZE. Keep this comfortably under that budget (about 52000 tokens
# for the 65536-token DEFAULT_CONTEXT_WINDOW, and code estimates at roughly
# 0.25 tokens per character) or one result alone will trip compaction every
# round.
OUTPUT_CHARACTER_LIMIT = 20_000


def pascal_to_title_case(pascal_case_string: str) -> str:
    return ' '.join(re.findall(r'[A-Z]?[a-z]+|[A-Z]+(?=[A-Z]|$)', pascal_case_string)).title()


def generate_recorder_event_id() -> str:
    alphabet = string.ascii_uppercase + string.digits
    return ''.join(random.choices(alphabet, k=4))


def pydantic_validation_error_to_str(error: ValidationError) -> str:
    return error.__str__()


def _collect_markdown_parts(python_obj: Any, parts: list[str], level: int) -> None:
    if isinstance(python_obj, dict):
        for key, value in python_obj.items():
            if level <= 6:
                parts.append(f'{"#" * level} {key}\n\n')
            else:
                parts.append(f'**{key}**\n\n')

            if isinstance(value, dict):
                _collect_markdown_parts(value, parts, level + 1)

            elif isinstance(value, list):
                for item in value:
                    _collect_markdown_parts(item, parts, level + 1)

            else:
                parts.append(f'{value}\n\n')

    elif isinstance(python_obj, Iterable) and not isinstance(python_obj, str):
        for item in python_obj:
            _collect_markdown_parts(item, parts, level)

    else:
        parts.append(f'{python_obj}\n\n')


def python_obj_to_markdown(python_obj: Any, markdown_str: str = '', level: int = 2) -> str:
    parts: list[str] = [markdown_str] if markdown_str else []
    _collect_markdown_parts(python_obj, parts, level)
    return ''.join(parts)


def truncate_output(
    text: str, limit: int = OUTPUT_CHARACTER_LIMIT, marker: str = '\n... (truncated)'
) -> str:
    """Cap `text` at `limit` characters without splitting a line mid-way.

    When the text is longer than `limit`, it is cut to `limit` characters and
    trimmed back to the start of the last complete line (when a newline falls
    before the cut), then `marker` is appended. Text that already fits is
    returned unchanged.
    """
    if len(text) <= limit:
        return text

    kept = text[:limit]

    newline_position = kept.rfind('\n')

    if newline_position > 0:
        kept = kept[:newline_position]

    return kept + marker


def truncate_output_keep_ends(
    text: str,
    limit: int = OUTPUT_CHARACTER_LIMIT,
    head_fraction: float = 0.4,
    extra_omitted: int = 0,
) -> str:
    """Cap `text` at `limit` characters, keeping the first and the last lines.

    Command output (test runners, linters, builds) puts its failure summary at
    the end, so head-only truncation hides exactly what the model needs to
    read and forces every caller to pipe through 'tail'. This variant keeps a
    head slice (about `head_fraction` of the limit) and a tail slice, both
    trimmed to complete lines where possible, with a marker between them
    naming how many characters were omitted. Text that already fits is
    returned unchanged.
    """
    if len(text) <= limit and extra_omitted <= 0:
        return text

    head_budget = int(limit * head_fraction)
    tail_budget = limit - head_budget

    head = text[:head_budget]

    head_newline = head.rfind('\n')

    if head_newline > 0:
        head = head[:head_newline]

    tail = text[-tail_budget:]

    tail_newline = tail.find('\n')

    if 0 <= tail_newline < len(tail) - 1:
        tail = tail[tail_newline + 1 :]

    omitted = max(0, len(text) - len(head) - len(tail)) + max(0, extra_omitted)

    return f'{head}\n... ({omitted} characters omitted) ...\n{tail}'
