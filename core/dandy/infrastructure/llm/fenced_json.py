import json
import re

_FENCE_PATTERN = re.compile(r'(?P<fence>`{3,}|~{3,})[^\n]*\n(?P<body>.*?)(?P=fence)', re.DOTALL)


def extract_single_code_fence_body(response_text: str) -> str | None:
    """Return the trimmed body when ``response_text`` has exactly one fenced code block."""
    match_iter = _FENCE_PATTERN.finditer(response_text)
    first_match = next(match_iter, None)

    if first_match is None or next(match_iter, None) is not None:
        return None

    return first_match.group('body').strip()


def extract_code_fence_json_body(response_text: str) -> str | None:
    """Return the body of a single fenced code block when it holds a JSON object.

    Live models sometimes wrap the final JSON answer in a markdown code fence
    (e.g. ```javascript```). When ``response_text`` contains exactly one fenced
    block and that block's body parses as JSON, return the body so callers can
    validate it against the target intel; otherwise return ``None``.
    """
    body = extract_single_code_fence_body(response_text)

    if body is None:
        return None

    try:
        json.loads(body)
    except ValueError:
        return None

    return body
