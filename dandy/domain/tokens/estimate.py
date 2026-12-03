from collections import Counter

# Per-character token costs fitted against a BPE tokenizer over representative
# Python code, JSON, prose, and markdown. Letters tokenize at roughly 4.5
# characters per token, digits and symbols at 2-1.5 per token, and whitespace
# costs almost nothing. The previous flat character-per-token rate ignored
# content type, which under-counted symbol-heavy payloads and over-counted prose.
#
# The character-class model below is then run through two calibration terms
# (see TOKEN_COUNT_CALIBRATION_SCALE and TOKEN_COUNT_REQUEST_OVERHEAD) fitted
# against real API prompt-token counts, so the estimate tracks what the provider
# actually bills.

_TOKEN_COUNT_FIXED_BASE = 3

_TOKEN_COUNT_ALPHA_CHAR_COST = 0.215
_TOKEN_COUNT_DIGIT_CHAR_COST = 0.5
_TOKEN_COUNT_SYMBOL_CHAR_COST = 0.67
_TOKEN_COUNT_SPACE_CHAR_COST = 0.02
_TOKEN_COUNT_OTHER_CHAR_COST = 0.5

# Expected per-character token cost for a uniform base64 alphabet:
# 52 letters, 10 digits, and 2 symbols (+ and /). Used to estimate multi-MB
# audio base64 payloads in O(1) without scanning every character.
_TOKEN_COUNT_BASE64_CHAR_COST = (
    (52 * _TOKEN_COUNT_ALPHA_CHAR_COST)
    + (10 * _TOKEN_COUNT_DIGIT_CHAR_COST)
    + (2 * _TOKEN_COUNT_SYMBOL_CHAR_COST)
) / 64

# Calibration against real provider prompt-token counts (stratus.turbo, via the
# eval usage proxy, 251 requests across two agentic coding sessions): the
# character-class model above under-counts the wire token count by about 5.5%.
# Applied to every string estimate so all content (message text, tool-call
# ids/names/arguments, prompts, response schemas) is scaled consistently.

TOKEN_COUNT_CALIBRATION_SCALE = 1.055

# Per-request framing the per-message sum never sees, chiefly the tool function
# definitions sent alongside the messages. Fitted on the size range where
# compaction actually decides (16k-40k estimated tokens), where
# real ~= 1.0547 * per-message-estimate + 2632 to within a 5-token mean error.

TOKEN_COUNT_REQUEST_OVERHEAD = 2633

# Chat-template framing: every message carries role markers around its content.

TOKEN_COUNT_ROLE_OVERHEAD = 4

# Tool use framing: an assistant tool-call declaration and the reference back to
# it on the matching tool result.

TOKEN_COUNT_TOOL_CALL_OVERHEAD = 8
TOKEN_COUNT_TOOL_CALL_ID_OVERHEAD = 3

# Image tokens as documented for the OpenAI vision API: low detail is a fixed
# cost, high detail is a base cost plus a per-tile cost. With no dimensions
# available the tile count defaults to a 1024x1024 equivalent, and 'auto' is
# treated as high to stay conservative.

TOKEN_COUNT_IMAGE_LOW = 85
_TOKEN_COUNT_IMAGE_TILE = 170
_TOKEN_COUNT_IMAGE_TILE_DEFAULT_COUNT = 4
TOKEN_COUNT_IMAGE_HIGH_DEFAULT = TOKEN_COUNT_IMAGE_LOW + (
    _TOKEN_COUNT_IMAGE_TILE * _TOKEN_COUNT_IMAGE_TILE_DEFAULT_COUNT
)


def get_estimated_token_count_for_string(string: str) -> int:
    if not string:
        return 0

    alpha_count = 0
    digit_count = 0
    symbol_count = 0
    space_count = 0
    other_count = 0

    for character, count in Counter(string).items():
        if not character.isascii():
            other_count += count
        elif character.isalpha():
            alpha_count += count
        elif character.isdigit():
            digit_count += count
        elif character.isspace():
            space_count += count
        else:
            symbol_count += count

    token_count = (
        _TOKEN_COUNT_FIXED_BASE
        + (alpha_count * _TOKEN_COUNT_ALPHA_CHAR_COST)
        + (digit_count * _TOKEN_COUNT_DIGIT_CHAR_COST)
        + (symbol_count * _TOKEN_COUNT_SYMBOL_CHAR_COST)
        + (space_count * _TOKEN_COUNT_SPACE_CHAR_COST)
        + (other_count * _TOKEN_COUNT_OTHER_CHAR_COST)
    )

    return int(token_count * TOKEN_COUNT_CALIBRATION_SCALE)


def get_estimated_token_count_for_image(detail: str) -> int:
    if detail == 'low':
        return TOKEN_COUNT_IMAGE_LOW
    return TOKEN_COUNT_IMAGE_HIGH_DEFAULT


def get_estimated_token_count_for_audio_length(base64_length: int) -> int:
    if base64_length <= 0:
        return 0

    token_count = _TOKEN_COUNT_FIXED_BASE + (base64_length * _TOKEN_COUNT_BASE64_CHAR_COST)
    return int(token_count * TOKEN_COUNT_CALIBRATION_SCALE)


def get_estimated_token_count_for_audio(base64_string: str) -> int:
    return get_estimated_token_count_for_audio_length(len(base64_string))


def get_estimated_token_count_for_tool_calls(tool_calls: list[dict]) -> int:
    token_count = TOKEN_COUNT_TOOL_CALL_OVERHEAD * len(tool_calls)

    for tool_call in tool_calls:
        token_count += get_estimated_token_count_for_string(tool_call.get('id') or '')

        function = tool_call.get('function') or {}
        token_count += get_estimated_token_count_for_string(function.get('name') or '')

        arguments = function.get('arguments')

        if isinstance(arguments, dict):
            arguments = str(arguments)

        if arguments:
            token_count += get_estimated_token_count_for_string(arguments)

    return token_count
