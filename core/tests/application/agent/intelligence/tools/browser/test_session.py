import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from dandy.application.agent.intelligence.tools.browser.exceptions import BrowserConnectionError
from dandy.application.agent.intelligence.tools.browser.discovery import BrowserExecutable
from dandy.application.agent.intelligence.tools.browser.session import BrowserSession
from dandy.application.agent.session import session

_SESSION = 'dandy.application.agent.intelligence.tools.browser.session'


class FakeProcess:
    def __init__(self, alive: bool = True) -> None:
        self.alive = alive
        self.terminated = False
        self.killed = False

    def poll(self) -> int | None:
        return None if self.alive else 1

    def terminate(self) -> None:
        self.terminated = True
        self.alive = False

    def kill(self) -> None:
        self.killed = True
        self.alive = False

    def wait(self, timeout: float | None = None) -> int:
        return 0


class FakeClient:
    instances: list['FakeClient'] = []

    def __init__(self, url: str) -> None:
        self.url = url
        self.closed = False
        self.commands: list[tuple[str, dict]] = []
        self.bound_session_id: str | None = None
        self.page_target_ids = ['page-1']
        FakeClient.instances.append(self)

    @property
    def is_closed(self) -> bool:
        return self.closed

    def close(self) -> None:
        self.closed = True

    def set_session_id(self, session_id: str | None) -> None:
        self.bound_session_id = session_id

    def send_command(self, method, params=None, timeout_seconds=None, session_id='default') -> dict:
        self.commands.append((method, params or {}))

        if method == 'Target.getTargets':
            return {
                'targetInfos': [
                    {'type': 'page', 'targetId': target_id} for target_id in self.page_target_ids
                ]
            }

        if method == 'Target.createTarget':
            self.page_target_ids = ['created-1']
            return {'targetId': 'created-1'}

        if method == 'Target.attachToTarget':
            return {'sessionId': f'session-{params["targetId"]}'}

        return {}


class SessionTestCase(TestCase):
    def setUp(self) -> None:
        FakeClient.instances = []

        self.temp_directory_context = TemporaryDirectory()
        self.project_path = Path(self.temp_directory_context.name)
        self.original_project_base_path = session.project_base_path
        session.project_base_path = self.project_path
        self.addCleanup(self._restore_project)

        self.executable = BrowserExecutable(Path('/bin/true'), 'fake')

        self.find_patcher = mock.patch(f'{_SESSION}.find_browser_executable')
        self.mock_find = self.find_patcher.start()
        self.mock_find.return_value = self.executable
        self.addCleanup(self.find_patcher.stop)

        self.http_patcher = mock.patch(f'{_SESSION}.http_get_json')
        self.mock_http = self.http_patcher.start()
        self.mock_http.return_value = {'webSocketDebuggerUrl': 'ws://127.0.0.1:1/fake'}
        self.addCleanup(self.http_patcher.stop)

        self.client_patcher = mock.patch(f'{_SESSION}.DevToolsClient')
        self.mock_client_class = self.client_patcher.start()
        self.mock_client_class.for_target.side_effect = lambda url, **_: FakeClient(url)
        self.addCleanup(self.client_patcher.stop)

        self.port_file_patcher = mock.patch.object(BrowserSession, '_read_devtools_port')
        self.mock_port_file = self.port_file_patcher.start()
        self.mock_port_file.return_value = (1234, '/devtools/browser/fake')
        self.addCleanup(self.port_file_patcher.stop)

        self.idle_patcher = mock.patch(f'{_SESSION}._idle_timeout_seconds', return_value=300.0)
        self.mock_idle = self.idle_patcher.start()
        self.addCleanup(self.idle_patcher.stop)

        self.headed_patcher = mock.patch(f'{_SESSION}._is_headed', return_value=False)
        self.headed_patcher.start()
        self.addCleanup(self.headed_patcher.stop)

    def _restore_project(self) -> None:
        session.project_base_path = self.original_project_base_path
        self.temp_directory_context.cleanup()

    def make_launcher(self, process: FakeProcess | None = None):
        launched = []
        self.process = process or FakeProcess()

        def launcher(executable, profile_directory, headed):
            launched.append((executable, profile_directory, headed))
            return self.process

        self.launched = launched
        return launcher


class TestBrowserSessionLifecycle(SessionTestCase):
    def test_session_starts_once_and_is_reused(self) -> None:
        manager = BrowserSession(launcher=self.make_launcher())

        first = manager.ensure()
        second = manager.ensure()

        self.assertIs(first, second)
        self.assertEqual(len(self.launched), 1)
        self.assertEqual(len(FakeClient.instances), 1)

    def test_devtools_target_is_resolved_from_the_http_endpoint(self) -> None:
        self.mock_http.return_value = {'webSocketDebuggerUrl': 'ws://127.0.0.1:9999/devtools/x'}

        manager = BrowserSession(launcher=self.make_launcher())
        client = manager.ensure()

        self.assertEqual(client.url, 'ws://127.0.0.1:9999/devtools/x')
        self.mock_http.assert_called_once_with('http://127.0.0.1:1234/json/version')

    def test_explicit_close_terminates_and_clears_everything(self) -> None:
        manager = BrowserSession(launcher=self.make_launcher())
        client = manager.ensure()

        manager.close()

        self.assertTrue(client.closed)
        self.assertTrue(self.process.terminated)
        self.assertFalse(manager.is_running)

        manager.close()  # closing twice is harmless
        self.assertEqual(len(FakeClient.instances), 1)

    def test_idle_session_is_reaped_before_the_next_action(self) -> None:
        manager = BrowserSession(launcher=self.make_launcher())
        first = manager.ensure()

        manager._last_used = time.monotonic() - 400

        second = manager.ensure()

        self.assertFalse(first is second)
        self.assertTrue(first.closed)
        self.assertEqual(len(self.launched), 2)

    def test_activity_within_the_timeout_keeps_the_session(self) -> None:
        manager = BrowserSession(launcher=self.make_launcher())
        manager.ensure()

        manager._last_used = time.monotonic() - 200
        manager.touch()
        still = manager.ensure()

        self.assertEqual(len(self.launched), 1)
        self.assertFalse(still.closed)

    def test_dead_browser_is_restarted_not_hung_on(self) -> None:
        launcher = self.make_launcher()
        manager = BrowserSession(launcher=launcher)
        first = manager.ensure()

        self.process.alive = False

        second = manager.ensure()

        self.assertFalse(first is second)
        self.assertEqual(len(self.launched), 2)

    def test_closed_client_triggers_a_reconnect(self) -> None:
        manager = BrowserSession(launcher=self.make_launcher())
        first = manager.ensure()

        first.closed = True

        second = manager.ensure()

        self.assertFalse(first is second)

    def test_connection_drop_during_liveness_check_restarts_session(self) -> None:
        manager = BrowserSession(launcher=self.make_launcher())
        first = manager.ensure()

        def failing_send_command(method, params=None, timeout_seconds=None, session_id='default'):
            first.closed = True
            msg = 'connection dropped'
            raise BrowserConnectionError(msg)

        first.send_command = failing_send_command

        second = manager.ensure()

        self.assertFalse(first is second)
        self.assertEqual(len(self.launched), 2)

    def test_connection_error_during_reattach_restarts_session(self) -> None:
        manager = BrowserSession(launcher=self.make_launcher())
        first = manager.ensure()
        first.page_target_ids = []  # triggers reattach

        original_send = first.send_command

        def fail_on_create(method, params=None, timeout_seconds=None, session_id='default'):
            if method == 'Target.createTarget':
                msg = 'socket reset'
                raise BrowserConnectionError(msg)
            return original_send(method, params, timeout_seconds, session_id)

        first.send_command = fail_on_create

        second = manager.ensure()

        self.assertFalse(first is second)
        self.assertEqual(len(self.launched), 2)

    def test_touch_on_a_stopped_session_starts_nothing(self) -> None:
        manager = BrowserSession(launcher=self.make_launcher())
        manager.touch()

        self.assertFalse(manager.is_running)
        self.assertEqual(self.launched, [])


class TestBrowserSessionAttach(SessionTestCase):
    def test_startup_attaches_to_the_page_target(self) -> None:
        manager = BrowserSession(launcher=self.make_launcher())
        client = manager.ensure()

        methods = [method for method, _ in client.commands]
        self.assertEqual(methods[0], 'Target.getTargets')
        self.assertEqual(methods[1], 'Target.attachToTarget')
        self.assertEqual(client.bound_session_id, 'session-page-1')
        self.assertEqual(manager.session_id, 'session-page-1')

    def test_existing_page_is_reused_over_creating_a_new_target(self) -> None:
        manager = BrowserSession(launcher=self.make_launcher())
        manager.ensure()

        self.assertNotIn('Target.createTarget', [m for m, _ in FakeClient.instances[0].commands])

    def test_a_browser_without_a_page_creates_one(self) -> None:
        original_for_target = self.mock_client_class.for_target.side_effect

        def for_target(url, **_):
            client = original_for_target(url)
            client.page_target_ids = []
            return client

        self.mock_client_class.for_target.side_effect = for_target
        manager = BrowserSession(launcher=self.make_launcher())
        client = manager.ensure()

        methods = [method for method, _ in client.commands]
        self.assertIn('Target.createTarget', methods)
        self.assertEqual(client.bound_session_id, 'session-created-1')

    def test_a_dead_page_target_is_reattached_on_the_next_ensure(self) -> None:
        manager = BrowserSession(launcher=self.make_launcher())
        client = manager.ensure()
        client.page_target_ids = []  # the model closed the tab

        manager.ensure()

        attaches = [1 for method, _ in client.commands if method == 'Target.attachToTarget']
        self.assertEqual(len(attaches), 2)
        self.assertEqual(client.bound_session_id, 'session-created-1')


class TestBrowserSessionStartup(SessionTestCase):
    def test_missing_executable_raises_connection_error(self) -> None:
        self.mock_find.return_value = None
        manager = BrowserSession(launcher=self.make_launcher())

        with self.assertRaises(BrowserConnectionError):
            manager.ensure()

    def test_headed_setting_is_passed_to_the_launcher(self) -> None:
        self.headed_patcher.stop()

        with mock.patch(f'{_SESSION}._is_headed', return_value=True):
            manager = BrowserSession(launcher=self.make_launcher())
            manager.ensure()

        self.assertTrue(self.launched[0][2])

    def test_profile_directory_lives_under_the_project_dandy_directory(self) -> None:
        manager = BrowserSession(launcher=self.make_launcher())
        manager.ensure()

        profile = self.launched[0][1]

        self.assertTrue(str(profile).startswith(str(self.project_path / '.dandy' / 'browser')))

    def test_close_removes_the_profile_directory(self) -> None:
        manager = BrowserSession(launcher=self.make_launcher())
        manager.ensure()
        profile = self.launched[0][1]

        self.assertTrue(profile.is_dir())
        manager.close()
        self.assertFalse(profile.exists())

    def test_screenshots_directory_is_project_relative(self) -> None:
        manager = BrowserSession(launcher=self.make_launcher())

        self.assertEqual(
            manager.screenshots_directory, self.project_path / '.dandy' / 'browser' / 'screenshots'
        )

    def test_process_that_refuses_to_open_devtools_fails_with_a_message(self) -> None:
        self.port_file_patcher.stop()
        self.addCleanup(self.port_file_patcher.start)

        with mock.patch(f'{_SESSION}.BROWSER_CONNECT_TIMEOUT_SECONDS', 0.2):
            manager = BrowserSession(launcher=self.make_launcher())

            with self.assertRaises(BrowserConnectionError):
                manager.ensure()
