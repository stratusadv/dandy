import os
import tempfile
from pathlib import Path
from unittest import TestCase, mock

from dandy.shared.env import env_file_candidates, load_dandy_env
from dandy.shared.paths import DandyPaths


class TestDandyPaths(TestCase):
    def setUp(self) -> None:
        self._temp_dir = tempfile.TemporaryDirectory()
        self.base_path = Path(self._temp_dir.name)

    def tearDown(self) -> None:
        self._temp_dir.cleanup()

    def test_project_local_paths_live_under_dot_dandy(self) -> None:
        paths = DandyPaths(self.base_path)

        self.assertEqual(paths.project_root, self.base_path)
        self.assertEqual(paths.project_dir, self.base_path / '.dandy')
        self.assertEqual(paths.project_env_file, self.base_path / '.dandy' / '.env')
        self.assertEqual(paths.project_json_file, self.base_path / '.dandy' / 'dandy.json')
        self.assertEqual(paths.project_skills_dir, self.base_path / '.dandy' / 'skills')
        self.assertEqual(paths.sessions_dir, self.base_path / '.dandy' / 'agent' / 'sessions')
        self.assertEqual(paths.attachments_dir, self.base_path / '.dandy' / 'attachments')
        self.assertEqual(paths.browser_dir, self.base_path / '.dandy' / 'browser')
        self.assertEqual(paths.logs_dir, self.base_path / '.dandy' / 'logs')
        self.assertEqual(paths.project_ide_dir, self.base_path / '.dandy' / 'ide')

    def test_user_config_and_cache_respect_xdg_env_vars(self) -> None:
        xdg_config = self.base_path / 'xdg-config'
        xdg_cache = self.base_path / 'xdg-cache'

        with mock.patch.dict(
            os.environ,
            {'XDG_CONFIG_HOME': str(xdg_config), 'XDG_CACHE_HOME': str(xdg_cache)},
            clear=False,
        ):
            self.assertEqual(DandyPaths.user_config_dir(), xdg_config / 'dandy')
            self.assertEqual(DandyPaths.user_env_file(), xdg_config / 'dandy' / '.env')
            self.assertEqual(DandyPaths.user_json_file(), xdg_config / 'dandy' / 'dandy.json')
            self.assertEqual(DandyPaths.user_skills_dir(), xdg_config / 'dandy' / 'skills')
            self.assertEqual(DandyPaths.user_ide_dir(), xdg_config / 'dandy' / 'ide')
            self.assertEqual(DandyPaths.user_cache_dir(), xdg_cache / 'dandy')
            self.assertEqual(DandyPaths.llm_cache_dir(), xdg_cache / 'dandy' / 'cache')
            self.assertEqual(DandyPaths.snapshots_dir(), xdg_cache / 'dandy' / 'snapshots')

    def test_user_config_and_cache_default_under_home_when_xdg_unset(self) -> None:
        fake_home = self.base_path / 'home'

        with (
            mock.patch.dict(os.environ, {'XDG_CONFIG_HOME': '', 'XDG_CACHE_HOME': ''}, clear=False),
            mock.patch('pathlib.Path.home', return_value=fake_home),
            mock.patch('dandy.shared.paths.sys.platform', 'linux'),
        ):
            self.assertEqual(DandyPaths.user_config_dir(), fake_home / '.config' / 'dandy')
            self.assertEqual(DandyPaths.user_cache_dir(), fake_home / '.cache' / 'dandy')


class TestLoadDandyEnv(TestCase):
    def setUp(self) -> None:
        self._temp_dir = tempfile.TemporaryDirectory()
        self.base_path = Path(self._temp_dir.name)

    def tearDown(self) -> None:
        self._temp_dir.cleanup()

    def test_precedence_process_env_then_project_dandy_then_project_root_then_user(self) -> None:
        project_root = self.base_path / 'project'
        xdg_config = self.base_path / 'xdg'
        (project_root / '.dandy').mkdir(parents=True)
        (xdg_config / 'dandy').mkdir(parents=True)

        (xdg_config / 'dandy' / '.env').write_text(
            'DANDY_TEST_A=user\nDANDY_TEST_B=user\nDANDY_TEST_C=user\nDANDY_TEST_D=user\n',
            encoding='utf-8',
        )
        (project_root / 'development.env').write_text(
            'DANDY_TEST_A=root\nDANDY_TEST_B=root\nDANDY_TEST_C=root\n', encoding='utf-8'
        )
        (project_root / '.dandy' / '.env').write_text(
            'DANDY_TEST_A=dotdandy\nDANDY_TEST_B=dotdandy\n', encoding='utf-8'
        )

        keys = ('DANDY_TEST_A', 'DANDY_TEST_B', 'DANDY_TEST_C', 'DANDY_TEST_D')
        clean_env = {key: value for key, value in os.environ.items() if key not in keys}
        clean_env['XDG_CONFIG_HOME'] = str(xdg_config)
        clean_env['DANDY_TEST_A'] = 'process'

        with mock.patch.dict(os.environ, clean_env, clear=True):
            loaded = load_dandy_env(project_root)

            self.assertEqual(
                loaded,
                [
                    project_root / '.dandy' / '.env',
                    project_root / 'development.env',
                    xdg_config / 'dandy' / '.env',
                ],
            )
            self.assertEqual(os.environ['DANDY_TEST_A'], 'process')
            self.assertEqual(os.environ['DANDY_TEST_B'], 'dotdandy')
            self.assertEqual(os.environ['DANDY_TEST_C'], 'root')
            self.assertEqual(os.environ['DANDY_TEST_D'], 'user')

    def test_env_file_candidates_deduplicates_paths(self) -> None:
        project_root = self.base_path / 'project'
        extra = project_root / 'development.env'
        candidates = env_file_candidates(project_root, extra_paths=(extra,))

        self.assertEqual(len(candidates), len(set(candidates)))
