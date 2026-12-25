from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from dandy.application.agent.intelligence.tools.browser import browser_tool as browser_tool_module
from dandy.application.agent.intelligence.tools.browser.browser_tool import BrowserTool
from dandy.application.agent.intelligence.tools.tool_errors import tool_error
from dandy.application.agent.session import session
from dandy.domain.tool.tool import ToolResult
from dandy.shared.exceptions import RunStoppedError

_BROWSER_TOOL = 'dandy.application.agent.intelligence.tools.browser.browser_tool'


class FakeSession:
    def __init__(self, running: bool = True) -> None:
        self.running = running
        self.closed_count = 0
        self.touch_count = 0
        self.screenshots_directory = session.project_dandy_path / 'browser' / 'screenshots'

    @property
    def is_running(self) -> bool:
        return self.running

    def ensure(self) -> str:
        return 'fake-client'

    def touch(self) -> None:
        self.touch_count += 1

    def close(self) -> None:
        self.closed_count += 1
        self.running = False


class FakePage:
    last_instance: 'FakePage | None' = None

    def __init__(self, client) -> None:
        self.client = client
        self.calls: list[tuple] = []
        FakePage.last_instance = self

    def navigate(self, url, timeout_seconds=None):
        self.calls.append(('navigate', url))
        return {
            'url': url,
            'title': 'Fake Page',
            'elements': [
                {'handle': 'e0', 'role': 'link', 'name': 'Docs', 'href': '/docs', 'value': None},
                {'handle': 'e1', 'role': 'textbox', 'name': 'Search', 'href': None, 'value': ''},
            ],
            'text': 'body text',
        }

    def wait_for_load(self, timeout_seconds=None, *, initial_wait_seconds=0.05):
        self.calls.append(('wait_for_load',))

    def snapshot(self):
        self.calls.append(('snapshot',))
        return {
            'url': 'https://example.com',
            'title': 'Fake Page',
            'elements': [
                {'handle': 'e0', 'role': 'link', 'name': 'Docs', 'href': '/docs', 'value': None},
                {'handle': 'e1', 'role': 'textbox', 'name': 'Search', 'href': None, 'value': ''},
            ],
            'text': '  plenty of text  ',
        }

    def page_info(self):
        return {'url': 'https://example.com', 'title': 'Fake Page'}

    def click(self, target):
        self.calls.append(('click', target))
        return {'clicked': {'role': 'link', 'name': 'Docs'}}

    def focus(self, target):
        self.calls.append(('focus', target))
        return {'focused': {'role': 'textbox', 'name': 'Search'}}

    def insert_text(self, text):
        self.calls.append(('insert_text', text))

    def press_key(self, key, target):
        self.calls.append(('press_key', key, target))
        return {'pressed': key}

    def select_option(self, target, value):
        self.calls.append(('select', target, value))
        return {'selected': value}

    def scroll(self, mode, target, amount):
        self.calls.append(('scroll', mode, target, amount))
        return {'scrolled': mode}

    def evaluate(self, body, timeout_seconds=None):
        self.calls.append(('evaluate', body))

    def evaluate_script(self, code):
        self.calls.append(('evaluate_script', code))
        return {'answer': 42}

    def screenshot(self, full_page, directory):
        self.calls.append(('screenshot', full_page))
        return directory / 'shot.png'


class ToolTestCase(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.original_project_base_path = session.project_base_path
        session.project_base_path = Path(self.temp_directory_context.name)
        self.addCleanup(self._restore)

        FakePage.last_instance = None

        self.find_patcher = mock.patch(f'{_BROWSER_TOOL}.find_browser_executable')
        self.mock_find = self.find_patcher.start()
        self.mock_find.return_value = object()
        self.addCleanup(self.find_patcher.stop)

        self.page_patcher = mock.patch(f'{_BROWSER_TOOL}.PageActions', FakePage)
        self.page_patcher.start()
        self.addCleanup(self.page_patcher.stop)

        self.session = FakeSession()
        self.tool = BrowserTool(session=self.session)

    def _restore(self) -> None:
        session.project_base_path = self.original_project_base_path
        self.temp_directory_context.cleanup()

    def make_executable_missing(self) -> None:
        self.mock_find.return_value = None
        self.session.running = False


class TestLiveDispatch(ToolTestCase):
    def test_open_navigates_and_renders_title_and_elements(self) -> None:
        result = self.tool.handle(action='open', url='example.com')

        page = FakePage.last_instance
        self.assertEqual(page.calls[0], ('navigate', 'https://example.com'))
        self.assertIn('Title: Fake Page', result)
        self.assertIn('[e0] link "Docs" -> /docs', result)
        self.assertIn('[e1] textbox "Search"', result)
        self.assertIn('body text', result)
        self.assertEqual(self.session.touch_count, 1)

    def test_normalize_url_rejects_non_http_schemes(self) -> None:
        for bad_url in (
            'file:///etc/passwd',
            'chrome://settings',
            'javascript:alert(1)',
            'data:text/html,<h1>hi</h1>',
            'ftp://example.com/file',
            '',
        ):
            with self.subTest(url=bad_url), self.assertRaises(ValueError):
                BrowserTool._normalize_url(bad_url)

    def test_open_reports_error_for_disallowed_url_scheme(self) -> None:
        result = self.tool.handle(action='open', url='file:///etc/passwd')

        self.assertIn('Error browsing', result)
        self.assertIn('only http and https', result)

    def test_tool_error_re_raises_run_stopped_error(self) -> None:
        @tool_error('working')
        def stopped_handler() -> str:
            raise RunStoppedError('stopped by user')

        with self.assertRaises(RunStoppedError):
            stopped_handler()

    def test_browser_tool_propagates_run_stopped_error(self) -> None:
        page = FakePage('client')

        def stop_navigate(_url, timeout_seconds=None):
            raise RunStoppedError('stopped')

        page.navigate = stop_navigate

        with (
            mock.patch(f'{_BROWSER_TOOL}.PageActions', return_value=page),
            self.assertRaises(RunStoppedError),
        ):
            self.tool.handle(action='open', url='https://example.com')

    def test_snapshot_renders_the_current_page(self) -> None:
        result = self.tool.handle(action='snapshot')

        self.assertIn('URL: https://example.com', result)
        self.assertIn('[e0]', result)

    def test_get_text_returns_only_the_body(self) -> None:
        result = self.tool.handle(action='get_text')

        self.assertIn('plenty of text', result)
        self.assertNotIn('[e0]', result)

    def test_click_passes_the_target_through(self) -> None:
        result = self.tool.handle(action='click', target='e0')

        self.assertIn('click on e0', result)
        self.assertIn('Docs', result)

    def test_click_error_from_the_page_is_reported_as_text(self) -> None:
        page = FakePage('client')
        page.click = lambda target: {'error': 'no element matched "e9"'}

        with mock.patch(f'{_BROWSER_TOOL}.PageActions', return_value=page):
            result = self.tool.handle(action='click', target='e9')

        self.assertIn('Error in click', result)
        self.assertIn('no element matched', result)

    def test_type_focuses_then_inserts(self) -> None:
        result = self.tool.handle(action='type', target='e1', text='hello world')

        page = FakePage.last_instance
        self.assertIn(('focus', 'e1'), page.calls)
        self.assertIn(('insert_text', 'hello world'), page.calls)
        self.assertIn('Typed into e1', result)

    def test_type_without_a_target_fails_as_text(self) -> None:
        result = self.tool.handle(action='type', text='orphan')

        self.assertIn('needs a "target"', result)

    def test_press_key_and_select_and_scroll_dispatch(self) -> None:
        self.assertIn('pressed', self.tool.handle(action='press_key', key='Enter'))
        self.assertIn('selected', self.tool.handle(action='select', target='e2', value='blue'))
        self.assertIn('scrolled', self.tool.handle(action='scroll', direction='bottom'))

    def test_scroll_direction_falls_back_to_down(self) -> None:
        result = self.tool.handle(action='scroll', direction='sideways')

        self.assertIn('down', result)

    def test_evaluate_returns_the_script_value(self) -> None:
        result = self.tool.handle(action='evaluate', code='return 42')

        self.assertIn('42', result)

    def test_screenshot_returns_a_tool_result_with_the_png(self) -> None:
        result = self.tool.handle(action='screenshot', full_page=True)

        self.assertIsInstance(result, ToolResult)
        assert isinstance(result, ToolResult)
        self.assertEqual(len(result.image_file_paths), 1)
        self.assertIn('.dandy/browser/screenshots/shot.png', result.text)
        page = FakePage.last_instance
        self.assertIn(('screenshot', True), page.calls)

    def test_back_and_forward_use_history_and_wait_for_load(self) -> None:
        self.tool.handle(action='back')
        back_calls = list(FakePage.last_instance.calls)
        self.assertEqual(
            back_calls, [('evaluate', 'history.back()'), ('wait_for_load',), ('snapshot',)]
        )

        self.tool.handle(action='forward')
        forward_calls = list(FakePage.last_instance.calls)
        self.assertEqual(
            forward_calls, [('evaluate', 'history.forward()'), ('wait_for_load',), ('snapshot',)]
        )

    def test_close_closes_the_session_without_starting_it(self) -> None:
        result = self.tool.handle(action='close')

        self.assertEqual(self.session.closed_count, 1)
        self.assertIn('closed', result)


class TestFallback(ToolTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.make_executable_missing()

    def fetch_patch(self, page_text: str = 'fallback text'):
        page = mock.Mock()
        page.url = 'https://example.com'
        page.status_code = 200
        page.title = 'Fallback'
        page.text = page_text
        page.links = [('Guide', '/guide')]

        return mock.patch(f'{_BROWSER_TOOL}.fetch_page', return_value=page)

    def test_open_uses_the_http_fallback_with_a_notice(self) -> None:
        with self.fetch_patch() as fetch:
            result = self.tool.handle(action='open', url='example.com')

        self.assertIn('no browser installed', result)
        self.assertIn('fallback text', result)
        self.assertIn('- Guide -> https://example.com/guide', result)
        fetch.assert_called_once()

    def test_snapshot_and_get_text_also_fall_back(self) -> None:
        for action in ('snapshot', 'get_text'):
            with self.fetch_patch(), self.subTest(action=action):
                result = self.tool.handle(action=action, url='https://example.com')
                self.assertIn('no browser installed', result)

    def test_interactive_actions_refuse_with_an_install_hint(self) -> None:
        for action in ('click', 'type', 'screenshot', 'press_key', 'evaluate', 'scroll'):
            with self.subTest(action=action):
                result = self.tool.handle(action=action, url='https://example.com')
                self.assertIn('needs a real browser', result)
                self.assertIn('DANDY_BROWSER_PATH', result)

    def test_fallback_without_a_url_asks_for_one(self) -> None:
        result = self.tool.handle(action='open')

        self.assertIn('needs a "url"', result)

    def test_fetch_failure_is_returned_as_text(self) -> None:
        with mock.patch(f'{_BROWSER_TOOL}.fetch_page', side_effect=OSError('name not resolved')):
            result = self.tool.handle(action='open', url='https://nope.invalid')

        self.assertIn('Error fetching', result)
        self.assertIn('name not resolved', result)

    def test_running_session_skips_discovery(self) -> None:
        self.session.running = True

        with self.fetch_patch():
            self.tool.handle(action='open', url='https://example.com')

        page = FakePage.last_instance
        self.assertIsNotNone(page)
        self.assertEqual(page.calls[0][0], 'navigate')


class TestToolShape(TestCase):
    def test_action_enum_is_the_wire_schema(self) -> None:
        schema = BrowserTool().to_function_dict()['function']['parameters']

        self.assertEqual(schema['required'], ['action'])
        self.assertIn('enum', schema['properties']['action'])
        self.assertIn('open', schema['properties']['action']['enum'])
        self.assertIn('close', schema['properties']['action']['enum'])

    def test_story_metadata(self) -> None:
        tool = BrowserTool()

        self.assertEqual(tool.action_label, 'Browsing')
        self.assertTrue(tool.can_mutate_state)
        self.assertTrue(tool.can_affect_system)

    def test_action_output_names_the_call(self) -> None:
        tool = BrowserTool()

        self.assertEqual(
            tool.action_output(action='open', url='https://x.dev'), 'open https://x.dev'
        )
        self.assertEqual(tool.action_output(action='click', target='e3'), 'click e3')

    def test_browser_tools_group_membership(self) -> None:
        from dandy.application.agent.intelligence.tools import BROWSER_TOOLS

        self.assertEqual(BROWSER_TOOLS, [browser_tool_module.BrowserTool])
