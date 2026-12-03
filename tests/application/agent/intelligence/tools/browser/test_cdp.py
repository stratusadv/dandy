import json
import threading
import time
from unittest import TestCase, mock

from dandy.application.agent.intelligence.tools.browser.cdp import (
    BrowserConnectionError,
    BrowserError,
    DevToolsClient,
    http_get_json,
)
from dandy.shared.exceptions import RunStoppedError
from tests.application.agent.intelligence.tools.browser.intelligence.cdp_server import (
    echo_command_handler,
)
from tests.application.agent.intelligence.tools.browser.intelligence.websocket_server import (
    FakeWebSocketServer,
)


def _client(server: FakeWebSocketServer) -> DevToolsClient:
    return DevToolsClient.for_target(server.url, timeout_seconds=5, command_timeout_seconds=5)


class TestDevToolsClient(TestCase):
    def start(self, handler) -> FakeWebSocketServer:
        server = FakeWebSocketServer(handler)
        server.start()
        self.addCleanup(server.stop)
        return server

    def client(self, server: FakeWebSocketServer) -> DevToolsClient:
        client = _client(server)
        self.addCleanup(client.close)
        return client

    def test_response_for_another_id_is_ignored(self) -> None:
        def handler(connection) -> None:
            request = json.loads(connection.read_text())
            # A stale response for an id this client never sent (or already
            # consumed) must not satisfy the pending command.
            connection.send_text(json.dumps({'id': request['id'] + 100, 'result': {'stale': True}}))
            connection.send_text(json.dumps({'method': 'Page.lifecycleEvent', 'params': {}}))
            connection.send_text(json.dumps({'id': request['id'], 'result': {'fresh': True}}))

        client = self.client(self.start(handler))

        self.assertEqual(client.send_command('Page.navigate'), {'fresh': True})

    def test_command_params_reach_the_wire(self) -> None:
        seen = []

        def responder(request) -> dict:
            seen.append(request)
            return {'ok': True}

        client = self.client(self.start(lambda c: echo_command_handler(c, responder)))
        client.send_command('Input.insertText', {'text': 'hello'})

        self.assertEqual(seen[0]['method'], 'Input.insertText')
        self.assertEqual(seen[0]['params'], {'text': 'hello'})

    def test_error_response_raises_browser_error_with_message(self) -> None:
        def handler(connection) -> None:
            request = json.loads(connection.read_text())
            connection.send_text(
                json.dumps({'id': request['id'], 'error': {'message': 'no such domain'}})
            )

        client = self.client(self.start(handler))

        with self.assertRaises(BrowserError) as caught:
            client.send_command('NoSuch.method')

        self.assertIn('no such domain', str(caught.exception))

    def test_unrelated_events_are_skipped_until_the_response(self) -> None:
        def handler(connection) -> None:
            request = json.loads(connection.read_text())
            connection.send_text(json.dumps({'method': 'Page.lifecycleEvent', 'params': {}}))
            connection.send_text(json.dumps({'method': 'Network.loading', 'params': {}}))
            connection.send_text(json.dumps({'id': request['id'], 'result': {'done': True}}))

        client = self.client(self.start(handler))

        self.assertEqual(client.send_command('Page.enable'), {'done': True})

    def test_wait_for_event_claims_the_matching_event(self) -> None:
        def handler(connection) -> None:
            connection.read_text()
            connection.send_text(json.dumps({'id': 0, 'result': {}}))
            connection.send_text(
                json.dumps({'method': 'Page.loadEventFired', 'params': {'timestamp': 1.0}})
            )

        client = self.client(self.start(handler))
        client.send_command('Page.enable')

        event = client.wait_for_event('Page.loadEventFired', timeout_seconds=5)

        self.assertEqual(event['params']['timestamp'], 1.0)

    def test_predicate_filters_events(self) -> None:
        def dialog(type_name: str) -> str:
            event = {'method': 'Page.javascriptDialogOpening', 'params': {'type': type_name}}
            return json.dumps(event)

        def handler(connection) -> None:
            connection.send_text(dialog('alert'))
            connection.send_text(dialog('confirm'))

        client = self.client(self.start(handler))

        event = client.wait_for_event(
            'Page.javascriptDialogOpening',
            predicate=lambda message: message['params']['type'] == 'confirm',
            timeout_seconds=5,
        )

        self.assertEqual(event['params']['type'], 'confirm')

    def test_deadline_raises_browser_error(self) -> None:
        hold = threading.Event()

        def handler(connection) -> None:
            connection.read_text()
            # Hold the request open until the test releases it, so the server
            # thread never outlives the cleanup join.
            hold.wait(5)

        client = self.client(self.start(handler))
        # Registered last so cleanup releases the handler before stopping the server.
        self.addCleanup(hold.set)

        with self.assertRaises(BrowserError) as caught:
            client.send_command('Page.navigate', timeout_seconds=0.2)

        self.assertIn('Timed out', str(caught.exception))

    def test_connection_loss_raises_connection_error(self) -> None:
        def handler(connection) -> None:
            connection.read_text()
            connection.close()

        client = self.client(self.start(handler))

        with self.assertRaises(BrowserConnectionError):
            client.send_command('Page.navigate')

    def test_stop_signal_aborts_a_wait(self) -> None:
        hold = threading.Event()

        def handler(connection) -> None:
            connection.read_text()
            hold.wait(5)

        client = self.client(self.start(handler))
        self.addCleanup(hold.set)

        with mock.patch(
            'dandy.application.agent.intelligence.tools.browser.cdp.stop_signal'
        ) as signal:
            signal.is_set.return_value = True

            with self.assertRaises(RunStoppedError):
                client.send_command('Page.navigate', timeout_seconds=10)

    def test_stop_signal_set_mid_wait_aborts_promptly(self) -> None:
        hold = threading.Event()

        def handler(connection) -> None:
            connection.read_text()
            hold.wait(5)

        client = self.client(self.start(handler))
        self.addCleanup(hold.set)
        stop_event = threading.Event()
        timer = threading.Timer(0.1, stop_event.set)
        timer.start()
        self.addCleanup(timer.cancel)

        started = time.monotonic()
        with (
            mock.patch(
                'dandy.application.agent.intelligence.tools.browser.cdp.stop_signal', stop_event
            ),
            self.assertRaises(RunStoppedError),
        ):
            client.send_command('Page.navigate', timeout_seconds=10)

        self.assertLess(time.monotonic() - started, 1.5)

    def test_large_payload_round_trips(self) -> None:
        big = 'z' * 60_000

        def responder(request) -> dict:
            return {'data': big}

        client = self.client(self.start(lambda c: echo_command_handler(c, responder)))

        self.assertEqual(client.send_command('Runtime.evaluate')['data'], big)

    def test_http_get_json_parses_the_body(self) -> None:
        payload = json.dumps({'Browser': 'Chrome/120'}).encode()

        class FakeResponse:
            def read(self) -> bytes:
                return payload

            def __enter__(self):
                return self

            def __exit__(self, *args) -> None:
                pass

        with mock.patch(
            'dandy.application.agent.intelligence.tools.browser.cdp.urlopen',
            return_value=FakeResponse(),
        ):
            self.assertEqual(
                http_get_json('http://127.0.0.1/json/version'), {'Browser': 'Chrome/120'}
            )

    def test_http_get_json_wraps_failures(self) -> None:
        with mock.patch(
            'dandy.application.agent.intelligence.tools.browser.cdp.urlopen',
            side_effect=OSError('connection refused'),
        ):
            with self.assertRaises(BrowserConnectionError):
                http_get_json('http://127.0.0.1:1/json/version')


class TestCommandSequences(TestCase):
    def test_many_sequential_commands_keep_their_ids_aligned(self) -> None:
        def responder(request) -> dict:
            return {'method': request['method'], 'id_seen': request['id']}

        server = FakeWebSocketServer(lambda c: echo_command_handler(c, responder))
        server.start()
        self.addCleanup(server.stop)

        client = DevToolsClient.for_target(
            server.url, timeout_seconds=5, command_timeout_seconds=10
        )
        self.addCleanup(client.close)

        for index in range(20):
            result = client.send_command(f'Method.{index}')
            self.assertEqual(result, {'method': f'Method.{index}', 'id_seen': index})
