import json
from copy import deepcopy
from typing import Callable

from dandy.domain.request.request import LlmRequestBody
from dandy.infrastructure.http.intel import HttpResponseIntel


def tool_call_response(
    tool_name: str, arguments: str, tool_call_id: str = 'call_1'
) -> HttpResponseIntel:
    return HttpResponseIntel(
        status_code=200,
        json_data={
            'choices': [
                {
                    'message': {
                        'content': None,
                        'tool_calls': [
                            {
                                'id': tool_call_id,
                                'type': 'function',
                                'function': {'name': tool_name, 'arguments': arguments},
                            }
                        ],
                    }
                }
            ]
        },
    )


def content_response(content: str) -> HttpResponseIntel:
    return HttpResponseIntel(
        status_code=200, json_data={'choices': [{'message': {'content': content}}]}
    )


def make_fake_request_to_response(
    responses: list[HttpResponseIntel],
) -> tuple[list[dict], Callable[..., HttpResponseIntel]]:
    """Record a deep copy of each request body as the connector mutates one shared."""
    recorded: list[dict] = []
    queue = list(responses)

    def fake_request_to_response(request_intel: LlmRequestBody) -> HttpResponseIntel:
        recorded.append(deepcopy(request_intel.json_data))
        return queue.pop(0)

    return recorded, fake_request_to_response


def wire_json(value: object) -> str:
    """The value rendered exactly as it would sit in the request body's JSON."""
    return json.dumps(value, sort_keys=True, separators=(',', ':'))


def tool_names(body: dict) -> list[str]:
    return [tool['function']['name'] for tool in body.get('tools') or []]
