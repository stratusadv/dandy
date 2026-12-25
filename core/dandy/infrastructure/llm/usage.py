"""Reading the provider's reported token usage for prompt-cache observability."""

from __future__ import annotations

from typing import Any


def _token_count(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None

    return value


def prompt_cache_summary(json_data: dict | list | None) -> str | None:
    """One line naming the cached and newly-written prompt tokens, or None.

    Providers that support prompt caching report the reuse in
    ``usage.prompt_tokens_details`` (``cached_tokens`` everywhere, plus
    ``created_cache_tokens`` on vLLM). The line is the measurement, so a zero
    read still prints; a body without the cache details (a gateway that strips
    usage, or a provider that does not report it) returns None instead.
    """
    if not isinstance(json_data, dict):
        return None

    usage = json_data.get('usage')

    if not isinstance(usage, dict):
        return None

    details = usage.get('prompt_tokens_details')

    if not isinstance(details, dict):
        return None

    cached = _token_count(details.get('cached_tokens'))
    created = _token_count(details.get('created_cache_tokens'))
    prompt_tokens = _token_count(usage.get('prompt_tokens'))

    if cached is None and created is None:
        return None

    parts = []

    if cached is not None:
        read = f'cache read {cached} prompt tokens'
        if prompt_tokens is not None:
            read = f'{read} of {prompt_tokens}'
        parts.append(read)

    if created is not None:
        parts.append(f'wrote {created} new cache tokens')

    return ', '.join(parts)
