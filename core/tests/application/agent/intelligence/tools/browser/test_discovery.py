import os
import stat
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, mock

from dandy.application.agent.intelligence.tools.browser.discovery import (
    browser_install_hint,
    find_browser_executable,
)

_DISCOVERY = 'dandy.application.agent.intelligence.tools.browser.discovery'


class TestBrowserDiscovery(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.temp_directory = Path(self.temp_directory_context.name)
        self.addCleanup(self.temp_directory_context.cleanup)

        self.executable_path = self.temp_directory / 'fake-browser'
        self.executable_path.write_bytes(b'#!/bin/sh\n')
        self.executable_path.chmod(self.executable_path.stat().st_mode | stat.S_IXUSR)

        env_patcher = mock.patch.dict(os.environ, {}, clear=True)
        env_patcher.start()
        self.addCleanup(env_patcher.stop)

        settings_patcher = mock.patch(f'{_DISCOVERY}.settings', SimpleNamespace(BROWSER_PATH=None))
        settings_patcher.start()
        self.addCleanup(settings_patcher.stop)

        which_patcher = mock.patch(f'{_DISCOVERY}.shutil.which', return_value=None)
        self.mock_which = which_patcher.start()
        self.addCleanup(which_patcher.stop)

        known_patcher = mock.patch(f'{_DISCOVERY}._system_known_paths', return_value=())
        self.mock_known = known_patcher.start()
        self.addCleanup(known_patcher.stop)

    def make_executable(self, name: str) -> Path:
        path = self.temp_directory / name
        path.write_bytes(b'#!/bin/sh\n')
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        return path

    def test_environment_variable_wins(self) -> None:
        with mock.patch.dict(os.environ, {'DANDY_BROWSER_PATH': str(self.executable_path)}):
            found = find_browser_executable()

        assert found is not None
        self.assertEqual(found.path, self.executable_path)

    def test_environment_variable_wins_over_the_setting(self) -> None:
        setting_path = self.make_executable('setting-browser')
        env_path = self.make_executable('env-browser')

        with (
            mock.patch.dict(os.environ, {'DANDY_BROWSER_PATH': str(env_path)}),
            mock.patch(f'{_DISCOVERY}.settings', SimpleNamespace(BROWSER_PATH=str(setting_path))),
        ):
            found = find_browser_executable()

        assert found is not None
        self.assertEqual(found.path, env_path)

    def test_setting_is_used_when_the_environment_is_silent(self) -> None:
        setting_path = self.make_executable('setting-browser')

        with mock.patch(f'{_DISCOVERY}.settings', SimpleNamespace(BROWSER_PATH=str(setting_path))):
            found = find_browser_executable()

        assert found is not None
        self.assertEqual(found.path, setting_path)

    def test_path_executables_are_searched(self) -> None:
        found_path = self.make_executable('chromium')

        def fake_which(name: str) -> str | None:
            return str(found_path) if name == 'chromium' else None

        self.mock_which.side_effect = fake_which
        found = find_browser_executable()

        assert found is not None
        self.assertEqual(found.path, found_path)

    def test_per_os_known_paths_are_used(self) -> None:
        known = self.make_executable('chrome')
        self.mock_known.return_value = (str(known),)

        found = find_browser_executable()

        assert found is not None
        self.assertEqual(found.path, known)

    def test_known_paths_ask_the_current_os_family(self) -> None:
        with mock.patch(f'{_DISCOVERY}.platform.system', return_value='Darwin'):
            find_browser_executable()

        self.mock_known.assert_called_with('Darwin')

    def test_non_executable_files_are_skipped(self) -> None:
        plain_file = self.temp_directory / 'not-executable'
        plain_file.write_bytes(b'data')

        self.mock_known.return_value = (str(plain_file), str(self.executable_path))

        found = find_browser_executable()

        assert found is not None
        self.assertEqual(found.path, self.executable_path)

    def test_missing_configured_paths_are_skipped(self) -> None:
        with mock.patch.dict(os.environ, {'DANDY_BROWSER_PATH': '/nope/not-here'}):
            found = find_browser_executable()

        self.assertIsNone(found)

    def test_nothing_found_returns_none(self) -> None:
        self.assertIsNone(find_browser_executable())

    def test_install_hint_names_the_override(self) -> None:
        hint = browser_install_hint()

        self.assertIn('DANDY_BROWSER_PATH', hint)
        self.assertIn('BROWSER_PATH', hint)
