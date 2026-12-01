from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from dandy.application.agent.session import session
from dandy.interfaces.cli.cli import DandyCli
from dandy.interfaces.cli.commands import CLI_COMMANDS, flag_lookup, resolve
from dandy.interfaces.cli.one_shot import parse_one_shot
from dandy.interfaces.cli.tui.tui import tui
from dandy.interfaces.cli.webview import (
    _TEMPLATE_PATH,
    open_webview,
    webview_file_path,
    write_webview_file,
)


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

    @mock.patch('dandy.interfaces.cli.webview.webbrowser.open')
    def test_opens_the_written_file_in_the_browser(self, mock_open: mock.MagicMock) -> None:
        written_path = open_webview(self.project_path)

        self.assertTrue(written_path.is_file())
        mock_open.assert_called_once_with(written_path.as_uri())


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
        session.project_base_path = self.original_project_base_path
        self.temp_directory_context.cleanup()

    @mock.patch('dandy.interfaces.cli.cli.open_webview')
    def test_slash_command_opens_the_webview(self, mock_open: mock.MagicMock) -> None:
        mock_open.return_value = Path(self.project_path, '.dandy', 'dandy.html')

        self.assertTrue(self.cli.process_command('/webview'))
        mock_open.assert_called_once_with(self.project_path)

    @mock.patch('dandy.interfaces.cli.cli.open_webview', side_effect=OSError('disk gone'))
    def test_a_webview_failure_reports_an_error(self, mock_open: mock.MagicMock) -> None:
        with mock.patch.object(tui.printer, 'error') as mock_error:
            self.assertTrue(self.cli.process_command('/w'))

        mock_error.assert_called_once()


class TestWebviewOneShot(TestCase):
    def test_bare_flag_runs_the_webview(self) -> None:
        for flag in ['--webview', '-w']:
            plan = parse_one_shot([flag])

            self.assertIsNotNone(plan)
            self.assertEqual(plan.command, 'webview')
            self.assertFalse(plan.repl)

    def test_a_request_with_the_flag_is_usage(self) -> None:
        self.assertIsNone(parse_one_shot(['-w', 'open it please']))
