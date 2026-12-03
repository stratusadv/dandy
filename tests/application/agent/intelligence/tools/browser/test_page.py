import base64
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from dandy.application.agent.intelligence.tools.browser.cdp import (
    BrowserConnectionError,
    BrowserError,
)
from dandy.application.agent.intelligence.tools.browser.page import PageActions
from dandy.shared.exceptions import RunStoppedError


class FakeClient:
    def __init__(self, evaluate_value=None, exception_details=None) -> None:
        self.commands: list[tuple[str, dict]] = []
        self.timeouts: list[float | None] = []
        self.evaluate_value = evaluate_value
        self.exception_details = exception_details

    def send_command(self, method, params=None, timeout_seconds=None) -> dict:
        self.commands.append((method, params or {}))
        self.timeouts.append(timeout_seconds)

        if method == 'Runtime.evaluate':
            if self.exception_details:
                return {'exceptionDetails': self.exception_details}
            return {'result': {'value': self.evaluate_value}}

        return {'data': base64.b64encode(b'PNGDATA').decode()}

    @property
    def sent(self) -> list[str]:
        return [method for method, _ in self.commands]


class TestPageActions(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.addCleanup(self.temp_directory_context.cleanup)

    def evaluate_expression(self, client: FakeClient) -> str:
        return client.commands[0][1]['expression']

    def test_every_action_sends_runtime_evaluate_with_return_by_value(self) -> None:
        client = FakeClient(evaluate_value={'url': 'x', 'title': 't'})
        page = PageActions(client)

        page.snapshot()

        params = client.commands[0][1]
        self.assertEqual(client.commands[0][0], 'Runtime.evaluate')
        self.assertTrue(params['returnByValue'])
        self.assertIn('window.__dandy', params['expression'])

    def test_page_script_exception_raises_browser_error(self) -> None:
        client = FakeClient(exception_details={'exception': {'description': 'Boom\nstack'}})
        page = PageActions(client)

        with self.assertRaises(BrowserError) as caught:
            page.page_info()

        self.assertIn('Boom', str(caught.exception))

    def test_snapshot_expression_registers_the_element_registry(self) -> None:
        client = FakeClient(evaluate_value={'elements': []})
        PageActions(client).snapshot()

        expression = self.evaluate_expression(client)
        self.assertIn('dandy.registry[index] = el', expression)
        self.assertIn("handle: 'e'", expression)

    def test_target_is_embedded_as_json_so_quotes_cannot_break_the_script(self) -> None:
        client = FakeClient(evaluate_value={'clicked': {}})
        PageActions(client).click('a"] || evil || "')

        expression = self.evaluate_expression(client)
        self.assertIn('a\\"] || evil || \\"', expression)

    def test_click_resolves_through_the_library(self) -> None:
        client = FakeClient(evaluate_value={'clicked': {'role': 'link'}})
        PageActions(client).click('e3')

        self.assertIn('dandy.resolve(', self.evaluate_expression(client))

    def test_type_uses_input_insert_text(self) -> None:
        client = FakeClient(evaluate_value={'focused': {}})
        page = PageActions(client)

        page.focus('e1')
        page.insert_text('typed text')

        self.assertIn('Input.insertText', client.sent)
        insert = [params for method, params in client.commands if method == 'Input.insertText']
        self.assertEqual(insert, [{'text': 'typed text'}])

    def test_press_key_sends_key_down_and_key_up(self) -> None:
        client = FakeClient(evaluate_value={'focused': {}})
        PageActions(client).press_key('Enter', '')

        key_events = [
            params for method, params in client.commands if method == 'Input.dispatchKeyEvent'
        ]
        self.assertEqual([event['type'] for event in key_events], ['keyDown', 'keyUp'])
        self.assertEqual(key_events[0]['key'], 'Enter')
        self.assertEqual(key_events[0].get('text'), '\r')

    def test_press_key_with_a_target_focuses_first(self) -> None:
        client = FakeClient(evaluate_value={'focused': {}})
        PageActions(client).press_key('Tab', 'e2')

        self.assertEqual(client.sent[0], 'Runtime.evaluate')
        self.assertIn('dandy.resolve(', self.evaluate_expression(client))

    def test_unknown_key_reports_the_known_keys(self) -> None:
        client = FakeClient()
        result = PageActions(client).press_key('CapsLockRant', '')

        self.assertIn('unknown key', result['error'])
        self.assertIn('Enter', result['error'])
        self.assertEqual(client.sent, [])

    def test_navigate_sends_page_navigate_then_polls_ready_state(self) -> None:
        client = FakeClient(evaluate_value='complete')
        page = PageActions(client)

        with (
            mock.patch.object(page, 'snapshot', return_value={'url': 'u', 'title': 't'}),
            mock.patch('dandy.application.agent.intelligence.tools.browser.page.time.sleep'),
        ):
            page.navigate('https://example.com', timeout_seconds=5.0)

        self.assertEqual(client.commands[0][0], 'Page.navigate')
        self.assertEqual(client.commands[0][1], {'url': 'https://example.com'})

        expressions = [
            params['expression']
            for method, params in client.commands
            if method == 'Runtime.evaluate'
        ]
        self.assertTrue(any('document.readyState' in expression for expression in expressions))
        # Remaining deadline is passed to ready_state's Runtime.evaluate call.
        self.assertIsNotNone(client.timeouts[1])
        self.assertLessEqual(client.timeouts[1], 5.0)

    def test_navigate_re_raises_connection_error_immediately(self) -> None:
        client = FakeClient()
        page = PageActions(client)

        with (
            mock.patch.object(
                page, 'ready_state', side_effect=BrowserConnectionError('connection lost')
            ) as mock_ready,
            mock.patch('dandy.application.agent.intelligence.tools.browser.page.time.sleep'),
            self.assertRaises(BrowserConnectionError),
        ):
            page.navigate('https://example.com', timeout_seconds=30.0)

        self.assertEqual(mock_ready.call_count, 1)

    def test_navigate_checks_stop_signal_in_poll_loop(self) -> None:
        client = FakeClient(evaluate_value='loading')
        page = PageActions(client)

        with (
            mock.patch(
                'dandy.application.agent.intelligence.tools.browser.page.stop_signal'
            ) as mock_stop,
            mock.patch('dandy.application.agent.intelligence.tools.browser.page.time.sleep'),
            self.assertRaises(RunStoppedError),
        ):
            mock_stop.is_set.side_effect = [False, False, True]
            page.navigate('https://example.com', timeout_seconds=30.0)

    def test_screenshot_writes_the_decoded_png(self) -> None:
        client = FakeClient()
        directory = Path(self.temp_directory_context.name)

        path = PageActions(client).screenshot(False, directory)

        self.assertIn('Page.captureScreenshot', client.sent)
        self.assertEqual(path.read_bytes(), b'PNGDATA')
        self.assertTrue(path.name.endswith('.png'))

    def test_screenshot_full_page_sets_capture_beyond_viewport(self) -> None:
        client = FakeClient()
        directory = Path(self.temp_directory_context.name)

        PageActions(client).screenshot(True, directory)

        params = next(p for m, p in client.commands if m == 'Page.captureScreenshot')
        self.assertTrue(params['captureBeyondViewport'])

    def test_screenshot_without_data_raises(self) -> None:
        client = FakeClient()
        client.send_command = lambda method, params=None, timeout_seconds=None: {}

        with self.assertRaises(BrowserError):
            PageActions(client).screenshot(False, Path(self.temp_directory_context.name))

    def test_screenshot_names_collisions_with_a_counter(self) -> None:
        directory = Path(self.temp_directory_context.name)
        client = FakeClient()
        page = PageActions(client)

        first = page.screenshot(False, directory)
        second = page.screenshot(False, directory)

        self.assertNotEqual(first, second)
        self.assertTrue(second.exists())

    def test_scroll_without_a_target_scrolls_the_window(self) -> None:
        client = FakeClient(evaluate_value={'scrolled': 'down'})
        PageActions(client).scroll('down', '', 0)

        expression = self.evaluate_expression(client)
        self.assertIn('window.scrollBy(0, 600)', expression)

    def test_scroll_with_a_target_scrolls_the_element_into_view(self) -> None:
        client = FakeClient(evaluate_value={'scrolled': 'element scrolled into view'})
        PageActions(client).scroll('up', 'e7', 500)

        expression = self.evaluate_expression(client)
        self.assertIn('const el = dandy.resolve("e7")', expression)

    def test_evaluate_script_wraps_model_code(self) -> None:
        client = FakeClient(evaluate_value=7)
        PageActions(client).evaluate_script('return 1 + 6')

        expression = self.evaluate_expression(client)
        self.assertIn('return 1 + 6', expression)
