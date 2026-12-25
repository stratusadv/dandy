import json
from typing import Any, Callable

from tests.application.agent.intelligence.tools.browser.intelligence.websocket_server import (
    HandledConnection,
)

Handler = Callable[[dict[str, Any]], dict[str, Any] | None]


def echo_command_handler(connection: HandledConnection, responder: Handler | None = None) -> None:
    """Answer every DevTools command with a result echoing its id and method.

    When a `responder` is given it receives the parsed request and returns the
    `result` payload (or None for an empty result), so tests can script exact
    replies, raise protocol errors, or inspect the params a command carried.
    """
    while True:
        request_text = connection.read_text()
        request = json.loads(request_text)

        result: dict[str, Any] = {'echoed': request.get('method', '')}

        if responder is not None:
            result = responder(request) or {}

        connection.send_text(json.dumps({'id': request['id'], 'result': result}))


def scripted_handler(connection: HandledConnection, replies: list[dict[str, Any]]) -> None:
    """Answer commands one-for-one from a scripted list of full wire messages."""
    index = 0

    while True:
        request_text = connection.read_text()
        request = json.loads(request_text)
        reply = dict(replies[index % len(replies)])

        if 'id' not in reply:
            reply['id'] = request['id']

        connection.send_text(json.dumps(reply))
        index += 1
