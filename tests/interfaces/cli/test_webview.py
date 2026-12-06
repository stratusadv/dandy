import http.client
import json
import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock
from urllib.parse import parse_qs, urlparse

from dandy.application.agent.session import session
from dandy.shared.cancellation import stop_signal
from dandy.interfaces.cli.cli import DandyCli
from dandy.interfaces.cli.commands import CLI_COMMANDS, flag_lookup, resolve
from dandy.interfaces.cli.one_shot import parse_one_shot
from dandy.interfaces.cli.tui.tui import tui
from dandy.interfaces.cli.webview import (
    WEBVIEW_HOST,
    WEBVIEW_PORT_MAX,
    WEBVIEW_PORT_MIN,
    WebviewServer,
    open_webview,
    resolve_dandy_file,
    serve_webview,
    webview_file_path,
    write_webview_file,
)
from dandy.interfaces.cli.webview.page import _TEMPLATE_PATH


def _http_get(
    base_url: str, path: str = '/', headers: dict[str, str] | None = None, *, authorize: bool = True
) -> tuple[int, str, bytes]:
    parsed = urlparse(base_url)
    request_headers = dict(headers or {})
    if authorize:
        request_headers.setdefault('X-Dandy-Token', parse_qs(parsed.query)['token'][0])
    connection = http.client.HTTPConnection(parsed.hostname or WEBVIEW_HOST, parsed.port, timeout=5)
    try:
        connection.request('GET', path, headers=request_headers)
        response = connection.getresponse()
        return response.status, response.getheader('Content-Type', ''), response.read()
    finally:
        connection.close()


class TestWebviewTemplate(TestCase):
    def test_template_is_shipped_inside_the_package(self) -> None:
        self.assertTrue(_TEMPLATE_PATH.is_file())
        self.assertEqual(_TEMPLATE_PATH.name, 'dandy.html')

    def test_template_is_self_contained_html(self) -> None:
        template = _TEMPLATE_PATH.read_text(encoding='utf-8')

        self.assertIn('<!doctype html>', template.lower())
        self.assertIn('showDirectoryPicker', template)
        self.assertIn('IndexedDB'.lower(), template.lower())
        self.assertNotIn('<script src=', template)
        self.assertNotIn('<link rel="stylesheet"', template)

    def test_template_restores_the_granted_folder_with_one_click_worst_case(self) -> None:
        template = _TEMPLATE_PATH.read_text(encoding='utf-8')

        self.assertIn('queryPermission', template)
        self.assertIn('requestPermission', template)
        self.assertIn('Allow access to', template)

    def test_template_autoloads_over_http_with_refresh_button(self) -> None:
        template = _TEMPLATE_PATH.read_text(encoding='utf-8')

        self.assertIn('id="refresh" hidden', template)
        self.assertIn('function isServerMode()', template)
        self.assertIn('async function openServerFolder()', template)
        self.assertIn("fetch('/api/index'", template)
        self.assertIn("fetch('/api/file?path='", template)

    def test_template_falls_back_to_directory_input_without_show_directory_picker(self) -> None:
        template = _TEMPLATE_PATH.read_text(encoding='utf-8')

        self.assertIn('id="folder-input" webkitdirectory', template)
        self.assertIn('function supportsDirectoryInput()', template)
        self.assertIn('function pickDirectoryViaInput()', template)
        self.assertIn('function directoryFromFileList(fileList)', template)
        self.assertIn('if (supportsDirectoryInput())', template)
        self.assertIn("if (item.kind !== 'file') continue;", template)
        self.assertIn('directoryFromWebkitEntry', template)

    def test_template_matches_windows_escaped_baked_paths(self) -> None:
        template = _TEMPLATE_PATH.read_text(encoding='utf-8')

        self.assertIn('function textMatchesBakedPath(text)', template)
        self.assertIn("DANDY_FOLDER_PATH.replace(/\\\\/g, '\\\\\\\\')", template)

    def test_template_remembers_the_folder_per_project(self) -> None:
        template = _TEMPLATE_PATH.read_text(encoding='utf-8')

        # The remembered folder handle is keyed by this page's own .dandy path,
        # so loading a project's page can never reopen another project's folder.
        self.assertIn("const IDB_ROOT_KEY = DANDY_FOLDER_PATH || 'root';", template)
        self.assertIn("tx.objectStore('handles').put(handle, IDB_ROOT_KEY)", template)
        self.assertIn("tx.objectStore('handles').get(IDB_ROOT_KEY)", template)
        self.assertNotIn("put(handle, 'root')", template)
        self.assertNotIn("get('root')", template)
        # Only a folder verified to belong to this project is ever remembered.
        self.assertIn('async function rememberIfThisProject(handle)', template)
        self.assertIn('await rememberIfThisProject(handle)', template)

    def test_template_themes_system_first_and_remembers_the_choice(self) -> None:
        template = _TEMPLATE_PATH.read_text(encoding='utf-8')

        self.assertIn('prefers-color-scheme', template)
        self.assertIn('data-theme', template)
        self.assertIn("localStorage.getItem('dandy-webview-theme')", template)
        self.assertIn('Theme: system', template)


class TestWriteWebviewFile(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.project_path = Path(self.temp_directory_context.name)

    def tearDown(self) -> None:
        self.temp_directory_context.cleanup()

    def test_writes_the_page_into_the_dandy_folder(self) -> None:
        written_path = write_webview_file(self.project_path)

        self.assertEqual(written_path, webview_file_path(self.project_path))
        self.assertEqual(written_path, Path(self.project_path, '.dandy', 'dandy.html'))
        self.assertIn(
            "const PAGE_PATH = '" + str(written_path) + "';",
            written_path.read_text(encoding='utf-8'),
        )

    def test_bakes_the_page_path_into_the_written_page(self) -> None:
        written_path = write_webview_file(self.project_path)

        page = written_path.read_text(encoding='utf-8')

        self.assertIn("const PAGE_PATH = '" + str(written_path) + "';", page)
        self.assertIn("indexOf('__dandy_page_path__')", page)

    def test_escapes_a_path_that_could_break_the_inline_script(self) -> None:
        tricky_project = Path(self.project_path, 'a<b\\c')
        written_path = write_webview_file(tricky_project)

        page = written_path.read_text(encoding='utf-8')

        self.assertIn("const PAGE_PATH = '", page)
        self.assertIn('\\u003c', page)
        self.assertIn('\\\\', page)
        self.assertNotIn('<dandy.html', page)

    def test_the_bundled_template_keeps_the_path_token(self) -> None:
        self.assertIn('__dandy_page_path__', _TEMPLATE_PATH.read_text(encoding='utf-8'))

    def test_overwrites_a_stale_page(self) -> None:
        write_webview_file(self.project_path)
        stale_path = webview_file_path(self.project_path)
        stale_path.write_text('stale', encoding='utf-8')

        write_webview_file(self.project_path)

        self.assertNotEqual(stale_path.read_text(encoding='utf-8'), 'stale')


class TestOpenWebview(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.project_path = Path(self.temp_directory_context.name)

    def tearDown(self) -> None:
        self.temp_directory_context.cleanup()

    @mock.patch('dandy.interfaces.cli.webview.page.webbrowser.open')
    def test_opens_the_written_file_in_the_browser(self, mock_open: mock.MagicMock) -> None:
        written_path = open_webview(self.project_path)

        self.assertTrue(written_path.is_file())
        mock_open.assert_called_once_with(written_path.as_uri())


class TestWebviewServer(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.project_path = Path(self.temp_directory_context.name).resolve()
        self.dandy_dir = self.project_path / '.dandy'
        (self.dandy_dir / 'agent' / 'sessions').mkdir(parents=True)
        (self.dandy_dir / 'logs').mkdir(parents=True)

        self.session_payload = {
            'name': '2026-12-01-12-00-demo',
            'created_at': '2026-12-01T12:00:00Z',
            'updated_at': '2026-12-01T12:05:00Z',
            'session': {
                'model': 'stratus.thinking',
                'token_count': 420,
                'messages': [{'role': 'user', 'content': [{'type': 'text', 'text': 'hi'}]}],
            },
        }
        (self.dandy_dir / 'agent' / 'sessions' / '2026-12-01-12-00-demo.json').write_text(
            json.dumps(self.session_payload), encoding='utf-8'
        )
        (self.dandy_dir / 'logs' / 'errors.log').write_text('log line\n', encoding='utf-8')
        (self.project_path / 'secret.txt').write_text('do not expose', encoding='utf-8')

    def tearDown(self) -> None:
        self.temp_directory_context.cleanup()

    def test_binds_obscure_loopback_port_and_serves_html_index_and_files(self) -> None:
        with WebviewServer(self.project_path) as server:
            self.assertIsNotNone(server.url)
            assert server.url is not None
            self.assertTrue(server.url.startswith(f'http://{WEBVIEW_HOST}:'))
            bound_port = urlparse(server.url).port
            assert bound_port is not None
            self.assertGreaterEqual(bound_port, WEBVIEW_PORT_MIN)
            self.assertLessEqual(bound_port, WEBVIEW_PORT_MAX)

            status, content_type, body = _http_get(server.url, '/')
            self.assertEqual(status, 200)
            self.assertIn('text/html', content_type)
            html = body.decode('utf-8')
            self.assertIn('<!doctype html>', html.lower())
            self.assertIn(str(self.dandy_dir), html)

            status, content_type, body = _http_get(server.url, '/api/index')
            self.assertEqual(status, 200)
            self.assertIn('application/json', content_type)
            index = json.loads(body.decode('utf-8'))

            self.assertEqual(index['project_path'], str(self.project_path))
            self.assertEqual(index['dandy_path'], str(self.dandy_dir))
            by_path = {item['path']: item for item in index['files']}
            self.assertIn('agent/sessions/2026-12-01-12-00-demo.json', by_path)
            self.assertIn('logs/errors.log', by_path)

            summary = by_path['agent/sessions/2026-12-01-12-00-demo.json']['summary']
            self.assertEqual(summary['name'], '2026-12-01-12-00-demo')
            self.assertEqual(summary['message_count'], 1)
            self.assertEqual(summary['token_count'], 420)
            self.assertEqual(summary['model'], 'stratus.thinking')

            status, content_type, body = _http_get(server.url, '/api/file?path=logs/errors.log')
            self.assertEqual(status, 200)
            self.assertEqual(body.decode('utf-8'), 'log line\n')
            self.assertIn('text/plain', content_type)

            status, _content_type, body = _http_get(server.url, '/api/index')
            self.assertEqual(status, 200)
            second_index = json.loads(body.decode('utf-8'))
            self.assertEqual(len(second_index['files']), len(index['files']))

        self.assertIsNone(server.url)

    def test_blocks_path_traversal_and_unknown_routes(self) -> None:
        self.assertIsNone(resolve_dandy_file(self.dandy_dir, '../secret.txt'))
        self.assertIsNone(resolve_dandy_file(self.dandy_dir, '/etc/passwd'))
        self.assertIsNone(resolve_dandy_file(self.dandy_dir, 'logs\\errors.log'))
        self.assertIsNone(resolve_dandy_file(self.dandy_dir, ''))

        with WebviewServer(self.project_path, port=0) as server:
            assert server.url is not None
            for bad_path in ('/api/file?path=../secret.txt', '/api/file?path=missing.txt', '/nope'):
                status, _content_type, _body = _http_get(server.url, bad_path)
                self.assertEqual(status, 404)

    def test_rejects_requests_without_the_token_or_with_foreign_host_or_origin(self) -> None:
        with WebviewServer(self.project_path, port=0) as server:
            assert server.url is not None
            parsed = urlparse(server.url)
            token = parse_qs(parsed.query)['token'][0]

            status, _content_type, _body = _http_get(server.url, '/api/index', authorize=False)
            self.assertEqual(status, 403)

            status, _content_type, _body = _http_get(
                server.url, '/api/index', {'X-Dandy-Token': 'wrong'}, authorize=False
            )
            self.assertEqual(status, 403)

            status, _content_type, _body = _http_get(
                server.url, '/api/index', {'Origin': 'http://evil.example'}
            )
            self.assertEqual(status, 403)

            status, _content_type, _body = _http_get(
                server.url, '/api/index', {'Sec-Fetch-Site': 'cross-site'}
            )
            self.assertEqual(status, 403)

            status, _content_type, _body = _http_get(
                server.url, '/api/index', {'Host': 'evil.example'}
            )
            self.assertEqual(status, 403)

            status, _content_type, _body = _http_get(
                server.url, f'/api/index?token={token}', authorize=False
            )
            self.assertEqual(status, 200)

    def test_never_indexes_or_serves_secret_files(self) -> None:
        (self.dandy_dir / 'dandy.json').write_text('{"api_key": "secret"}', encoding='utf-8')
        (self.dandy_dir / 'prod.env').write_text('KEY=secret', encoding='utf-8')

        with WebviewServer(self.project_path, port=0) as server:
            assert server.url is not None
            _status, _content_type, body = _http_get(server.url, '/api/index')
            paths = {item['path'] for item in json.loads(body.decode('utf-8'))['files']}
            self.assertNotIn('dandy.json', paths)
            self.assertNotIn('prod.env', paths)

            for secret in ('dandy.json', 'prod.env'):
                status, _content_type, _body = _http_get(server.url, f'/api/file?path={secret}')
                self.assertEqual(status, 404)

    def test_serves_empty_index_when_dandy_folder_does_not_exist_yet(self) -> None:
        with TemporaryDirectory() as empty_dir, WebviewServer(Path(empty_dir), port=0) as server:
            assert server.url is not None
            status, _content_type, body = _http_get(server.url, '/api/index')
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body.decode('utf-8'))['files'], [])

    @mock.patch('dandy.interfaces.cli.webview.server.open_webview_url')
    def test_serve_webview_opens_browser_and_stops_when_signaled(
        self, mock_open_url: mock.MagicMock
    ) -> None:
        ready_urls: list[str] = []
        stop_event = threading.Event()

        def on_ready(url: str) -> None:
            ready_urls.append(url)
            stop_event.set()

        url = serve_webview(self.project_path, port=0, on_ready=on_ready, stop_event=stop_event)

        self.assertEqual(ready_urls, [url])
        self.assertTrue(url.startswith(f'http://{WEBVIEW_HOST}:'))
        mock_open_url.assert_called_once_with(url)


class TestWebviewCommandRegistry(TestCase):
    def test_resolves_by_name_and_short(self) -> None:
        self.assertIsNotNone(resolve('webview'))
        self.assertIs(resolve('webview'), resolve('w'))

    def test_resolves_both_flags(self) -> None:
        self.assertIsNotNone(flag_lookup('--webview'))
        self.assertIs(flag_lookup('--webview'), flag_lookup('-w'))

    def test_short_letter_does_not_collide(self) -> None:
        shorts = [command.short for command in CLI_COMMANDS]

        self.assertEqual(shorts.count('w'), 1)


class TestDandyCliWebviewCommand(TestCase):
    def setUp(self) -> None:
        # DandyCli.run() sets the process-wide stop_signal in its finally block;
        # pin it clear before and after so a leaked signal cannot poison other suites.
        stop_signal.clear()
        self.addCleanup(stop_signal.clear)

        self.temp_directory_context = TemporaryDirectory()
        self.project_path = Path(self.temp_directory_context.name)

        self.original_project_base_path = session.project_base_path
        session.project_base_path = self.project_path

        with (
            mock.patch('dandy.interfaces.cli.cli.load_cli_skills', return_value=([], [])),
            mock.patch.object(tui.printer, 'welcome'),
        ):
            self.cli = DandyCli()

    def tearDown(self) -> None:
        self.cli._stop_webview_server()
        session.project_base_path = self.original_project_base_path
        self.temp_directory_context.cleanup()

    @mock.patch('dandy.interfaces.cli.cli.open_webview_url')
    def test_slash_command_opens_the_live_webview_url(self, mock_open_url: mock.MagicMock) -> None:
        with mock.patch.object(tui.printer, 'output'):
            self.assertTrue(self.cli.process_command('/webview'))

        self.assertIsNotNone(self.cli.webview_server)
        assert self.cli.webview_server is not None
        assert self.cli.webview_server.url is not None
        mock_open_url.assert_called_once_with(self.cli.webview_server.url)

    @mock.patch('dandy.interfaces.cli.cli.open_webview_url', side_effect=OSError('no browser'))
    def test_a_slash_webview_failure_reports_an_error(self, mock_open_url: mock.MagicMock) -> None:
        with mock.patch.object(tui.printer, 'error') as mock_error:
            self.assertTrue(self.cli.process_command('/w'))

        mock_error.assert_called_once()

    @mock.patch('dandy.interfaces.cli.cli.serve_webview', side_effect=OSError('bind failed'))
    def test_one_shot_webview_failure_reports_an_error(self, mock_serve: mock.MagicMock) -> None:
        with mock.patch.object(tui.printer, 'error') as mock_error:
            self.assertFalse(self.cli.run_webview())

        mock_error.assert_called_once()

    def test_repl_starts_webview_passes_url_to_welcome_and_stops_on_exit(self) -> None:
        captured_urls: list[str | None] = []

        def fake_welcome(webview_url: str | None = None) -> None:
            captured_urls.append(webview_url)
            self.assertIsNotNone(self.cli.webview_server)

        with (
            mock.patch.object(tui.printer, 'welcome', side_effect=fake_welcome),
            mock.patch.object(tui, 'get_user_input', return_value='/q'),
            mock.patch.object(tui.printer, 'output'),
        ):
            self.cli.run()

        self.assertEqual(len(captured_urls), 1)
        self.assertIsNotNone(captured_urls[0])
        assert captured_urls[0] is not None
        self.assertTrue(captured_urls[0].startswith(f'http://{WEBVIEW_HOST}:'))
        self.assertIsNone(self.cli.webview_server)


class TestWebviewOneShot(TestCase):
    def test_bare_flag_runs_the_webview(self) -> None:
        for flag in ['--webview', '-w']:
            plan = parse_one_shot([flag])

            self.assertIsNotNone(plan)
            self.assertEqual(plan.command, 'webview')
            self.assertFalse(plan.repl)

    def test_a_request_with_the_flag_is_usage(self) -> None:
        self.assertIsNone(parse_one_shot(['-w', 'open it please']))
