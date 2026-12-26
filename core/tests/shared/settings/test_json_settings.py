import json
import os
import tempfile
import types
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, mock

from dandy.shared.settings import settings
from dandy.shared.exceptions import DandyConfigurationError
from dandy.shared.settings.load import (
    check_default_llm_config,
    find_settings_json_file,
    get_settings_json_candidates,
    load_settings_from_json_file,
)

INVALID_SETTINGS_MODULE_NAME = 'no_such_dandy_settings'

JSON_WITH_LLM_CONFIG = {
    'llm_configs': {
        'default': {
            'HOST': 'example.com',
            'PORT': 443,
            'API_KEY': 'test-key',
            'MODEL': 'json_model',
            'OPTIONS': {'temperature': 0.2},
        }
    },
    'agent_config': {'coding': 'default'},
}


@contextmanager
def _patched_home(home_path: Path) -> Iterator[None]:
    real_expanduser = os.path.expanduser

    def fake_expanduser(path: str) -> str:
        return str(home_path) if path == '~' else real_expanduser(path)

    with mock.patch('os.path.expanduser', side_effect=fake_expanduser):
        yield


def _reset_settings_state() -> None:
    settings._user_settings = None
    settings._has_loaded_user_settings = False
    settings._json_settings_path = None


class JsonSettingsTestCase(TestCase):
    def setUp(self) -> None:
        self._saved_settings_state = (
            settings._user_settings,
            settings._has_loaded_user_settings,
            settings._json_settings_path,
        )
        _reset_settings_state()

    def tearDown(self) -> None:
        (
            settings._user_settings,
            settings._has_loaded_user_settings,
            settings._json_settings_path,
        ) = self._saved_settings_state


class TestLoadSettingsFromJsonFile(JsonSettingsTestCase):
    def test_normalizes_keys_and_coerces_paths(self) -> None:
        with tempfile.TemporaryDirectory() as temp_directory_str:
            temp_directory = Path(temp_directory_str)
            json_file_path = Path(temp_directory, 'settings.json')
            json_file_path.write_text(
                json.dumps(
                    {
                        'base_path': str(temp_directory),
                        'llm_configs': {'default': {'MODEL': 'm', 'API_KEY': 'k', 'HOST': 'h'}},
                        'agent_config': {'coding': 'default'},
                        'ALLOW_RECORDING_TO_FILE': True,
                    }
                )
            )

            namespace = load_settings_from_json_file(json_file_path)

            self.assertEqual(namespace.BASE_PATH, temp_directory)
            self.assertEqual(list(namespace.LLM_CONFIGS.keys()), ['DEFAULT'])
            self.assertEqual(namespace.AGENT_CONFIG, {'CODING': 'DEFAULT'})
            self.assertTrue(namespace.ALLOW_RECORDING_TO_FILE)

    def test_uppercases_agent_config_values(self) -> None:
        with tempfile.TemporaryDirectory() as temp_directory_str:
            json_file_path = Path(temp_directory_str, 'settings.json')
            json_file_path.write_text(
                json.dumps({'agent_config': {'coding': 'coding_model', 'vision': None}})
            )

            namespace = load_settings_from_json_file(json_file_path)

            self.assertEqual(namespace.AGENT_CONFIG, {'CODING': 'CODING_MODEL', 'VISION': None})

    def test_expands_env_references_in_json_settings(self) -> None:
        with tempfile.TemporaryDirectory() as temp_directory_str:
            temp_directory = Path(temp_directory_str)
            json_file_path = Path(temp_directory, 'settings.json')
            json_file_path.write_text(
                json.dumps(
                    {
                        'base_path': '$TEST_BASE_PATH',
                        'llm_configs': {
                            'default': {
                                'host': '${AI_API_HOST}:443/v1',
                                'port': '$AI_API_PORT',
                                'api_key': '$AI_API_KEY',
                                'model': '{env:LLM_MODEL}',
                                'context_size': '${LLM_CTX}',
                                'headers': {'X-Cost': '$$5 and $5', 'X-Missing': '$UNSET_VAR'},
                            }
                        },
                        'agent_config': {'coding': '$AGENT_TARGET'},
                    }
                )
            )

            env = {
                'TEST_BASE_PATH': str(temp_directory),
                'AI_API_HOST': 'https://llm.example.com',
                'AI_API_PORT': '8443',
                'AI_API_KEY': 'sk-live-$not-expanded',
                'LLM_MODEL': 'gpt-test',
                'LLM_CTX': '131072',
                'AGENT_TARGET': 'thinking',
            }
            with mock.patch.dict(os.environ, env, clear=True):
                namespace = load_settings_from_json_file(json_file_path)

            default_cfg = namespace.LLM_CONFIGS['DEFAULT']
            self.assertEqual(namespace.BASE_PATH, temp_directory)
            self.assertEqual(default_cfg['HOST'], 'https://llm.example.com:443/v1')
            self.assertEqual(default_cfg['PORT'], 8443)
            self.assertEqual(default_cfg['API_KEY'], 'sk-live-$not-expanded')
            self.assertEqual(default_cfg['MODEL'], 'gpt-test')
            self.assertEqual(default_cfg['CONTEXT_SIZE'], 131072)
            self.assertEqual(default_cfg['HEADERS'], {'X-Cost': '$5 and $5', 'X-Missing': ''})
            self.assertEqual(namespace.AGENT_CONFIG, {'CODING': 'THINKING'})

    def test_normalizes_llm_config_inner_keys_but_not_option_keys(self) -> None:
        with tempfile.TemporaryDirectory() as temp_directory_str:
            json_file_path = Path(temp_directory_str, 'settings.json')
            json_file_path.write_text(
                json.dumps(
                    {
                        'llm_configs': {
                            'default': {
                                'host': 'example.com',
                                'api_key': 'k',
                                'model': 'm',
                                'options': {'frequency_penalty': 0.5},
                            }
                        }
                    }
                )
            )

            namespace = load_settings_from_json_file(json_file_path)

            default_config = namespace.LLM_CONFIGS['DEFAULT']
            self.assertEqual(list(default_config.keys()), ['HOST', 'API_KEY', 'MODEL', 'OPTIONS'])
            self.assertEqual(default_config['OPTIONS'], {'frequency_penalty': 0.5})

    def test_defaults_base_path_to_cwd(self) -> None:
        with tempfile.TemporaryDirectory() as temp_directory_str:
            temp_directory = Path(temp_directory_str)
            json_file_path = Path(temp_directory, 'settings.json')
            json_file_path.write_text('{"debug": true}')

            with mock.patch('pathlib.Path.cwd', return_value=temp_directory):
                namespace = load_settings_from_json_file(json_file_path)

            self.assertEqual(namespace.BASE_PATH, temp_directory)
            self.assertTrue(namespace.DEBUG)

    def test_malformed_json_raises_critical_error(self) -> None:
        with tempfile.TemporaryDirectory() as temp_directory_str:
            json_file_path = Path(temp_directory_str, 'settings.json')
            json_file_path.write_text('{invalid')

            with self.assertRaises(DandyConfigurationError):
                load_settings_from_json_file(json_file_path)

    def test_non_object_json_raises_critical_error(self) -> None:
        with tempfile.TemporaryDirectory() as temp_directory_str:
            json_file_path = Path(temp_directory_str, 'settings.json')
            json_file_path.write_text('[1, 2, 3]')

            with self.assertRaises(DandyConfigurationError):
                load_settings_from_json_file(json_file_path)


class TestCheckDefaultLlmConfig(TestCase):
    def _namespace(self, llm_configs: object) -> SimpleNamespace:
        return SimpleNamespace(BASE_PATH=Path('/tmp'), LLM_CONFIGS=llm_configs)

    def test_returns_none_when_default_config_is_complete(self) -> None:
        namespace = self._namespace(
            {'DEFAULT': {'HOST': 'h', 'PORT': 443, 'API_KEY': 'k', 'MODEL': 'm'}}
        )

        self.assertIsNone(check_default_llm_config(namespace))

    def test_reports_missing_llm_configs(self) -> None:
        self.assertIsNotNone(check_default_llm_config(self._namespace(None)))

    def test_reports_missing_default_entry(self) -> None:
        self.assertIsNotNone(check_default_llm_config(self._namespace({'OTHER': {}})))

    def test_reports_each_missing_key(self) -> None:
        namespace = self._namespace({'DEFAULT': {'HOST': 'h'}})

        reason = check_default_llm_config(namespace)

        self.assertIsNotNone(reason)
        self.assertIn('"PORT"', reason)
        self.assertIn('"API_KEY"', reason)
        self.assertIn('"MODEL"', reason)
        self.assertNotIn('"HOST"', reason)

    def test_reports_empty_string_values(self) -> None:
        namespace = self._namespace(
            {'DEFAULT': {'HOST': 'h', 'PORT': 443, 'API_KEY': '', 'MODEL': None}}
        )

        reason = check_default_llm_config(namespace)

        self.assertIsNotNone(reason)
        self.assertIn('"API_KEY"', reason)
        self.assertIn('"MODEL"', reason)
        self.assertNotIn('"HOST"', reason)
        self.assertNotIn('"PORT"', reason)


class TestSettingsJsonCandidates(TestCase):
    def test_checks_cwd_before_home(self) -> None:
        with tempfile.TemporaryDirectory() as temp_directory_str:
            temp_directory = Path(temp_directory_str)

            with (
                mock.patch('pathlib.Path.cwd', return_value=temp_directory),
                _patched_home(temp_directory),
            ):
                candidates = get_settings_json_candidates()
                found_file_path = find_settings_json_file()

            self.assertEqual(
                candidates,
                [
                    temp_directory / '.dandy' / 'dandy.json',
                    temp_directory / '.config' / 'dandy' / 'dandy.json',
                ],
            )
            self.assertIsNone(found_file_path)


class TestJsonSettingsFallback(JsonSettingsTestCase):
    def test_loads_from_cwd_dandy_json(self) -> None:
        with tempfile.TemporaryDirectory() as temp_directory_str:
            project_path = Path(temp_directory_str)
            Path(project_path, '.dandy').mkdir()
            Path(project_path, '.dandy', 'dandy.json').write_text(json.dumps(JSON_WITH_LLM_CONFIG))

            with (
                mock.patch(
                    'dandy.shared.settings.settings.get_settings_module_name',
                    return_value=INVALID_SETTINGS_MODULE_NAME,
                ),
                mock.patch('pathlib.Path.cwd', return_value=project_path),
                _patched_home(Path(project_path, 'empty_home')),
            ):
                settings.load_user_settings()

            self.assertTrue(settings._has_loaded_user_settings)
            self.assertEqual(
                settings._json_settings_path, Path(project_path, '.dandy', 'dandy.json')
            )
            self.assertEqual(settings.LLM_CONFIGS['DEFAULT']['MODEL'], 'json_model')
            self.assertEqual(settings.AGENT_CONFIG['CODING'], 'DEFAULT')
            self.assertEqual(settings.BASE_PATH, project_path)

    def test_loads_from_home_config_when_no_cwd_json(self) -> None:
        with tempfile.TemporaryDirectory() as temp_directory_str:
            temp_directory = Path(temp_directory_str)
            project_path = Path(temp_directory, 'project')
            home_path = Path(temp_directory, 'home')
            project_path.mkdir()
            Path(home_path, '.config', 'dandy').mkdir(parents=True)
            Path(home_path, '.config', 'dandy', 'dandy.json').write_text(
                json.dumps(JSON_WITH_LLM_CONFIG)
            )

            with (
                mock.patch(
                    'dandy.shared.settings.settings.get_settings_module_name',
                    return_value=INVALID_SETTINGS_MODULE_NAME,
                ),
                mock.patch('pathlib.Path.cwd', return_value=project_path),
                _patched_home(home_path),
            ):
                settings.load_user_settings()

            self.assertTrue(settings._has_loaded_user_settings)
            self.assertEqual(
                settings._json_settings_path, Path(home_path, '.config', 'dandy', 'dandy.json')
            )
            self.assertEqual(settings.LLM_CONFIGS['DEFAULT']['MODEL'], 'json_model')

    def test_cwd_json_takes_precedence_over_home_json(self) -> None:
        with tempfile.TemporaryDirectory() as temp_directory_str:
            temp_directory = Path(temp_directory_str)
            project_path = Path(temp_directory, 'project')
            home_path = Path(temp_directory, 'home')
            Path(project_path, '.dandy').mkdir(parents=True)
            Path(home_path, '.config', 'dandy').mkdir(parents=True)
            Path(project_path, '.dandy', 'dandy.json').write_text(
                json.dumps(
                    {
                        'llm_configs': {
                            'default': {'MODEL': 'cwd_model', 'API_KEY': 'k', 'HOST': 'h'}
                        }
                    }
                )
            )
            Path(home_path, '.config', 'dandy', 'dandy.json').write_text(
                json.dumps(
                    {
                        'llm_configs': {
                            'default': {'MODEL': 'home_model', 'API_KEY': 'k', 'HOST': 'h'}
                        }
                    }
                )
            )

            with (
                mock.patch(
                    'dandy.shared.settings.settings.get_settings_module_name',
                    return_value=INVALID_SETTINGS_MODULE_NAME,
                ),
                mock.patch('pathlib.Path.cwd', return_value=project_path),
                _patched_home(home_path),
            ):
                settings.load_user_settings()

            self.assertEqual(
                settings._json_settings_path, Path(project_path, '.dandy', 'dandy.json')
            )
            self.assertEqual(settings.LLM_CONFIGS['DEFAULT']['MODEL'], 'cwd_model')

    def test_python_module_takes_precedence_over_json(self) -> None:
        with tempfile.TemporaryDirectory() as temp_directory_str:
            project_path = Path(temp_directory_str)
            Path(project_path, '.dandy').mkdir()
            Path(project_path, '.dandy', 'dandy.json').write_text(json.dumps(JSON_WITH_LLM_CONFIG))

            with (
                mock.patch(
                    'dandy.shared.settings.settings.get_settings_module_name',
                    return_value='tests.dandy_settings',
                ),
                mock.patch('pathlib.Path.cwd', return_value=project_path),
            ):
                settings.load_user_settings()

            self.assertTrue(settings._has_loaded_user_settings)
            self.assertIsNone(settings._json_settings_path)

    def test_unusable_module_falls_back_to_home_config_json(self) -> None:
        with tempfile.TemporaryDirectory() as temp_directory_str:
            temp_directory = Path(temp_directory_str)
            project_path = Path(temp_directory, 'project')
            home_path = Path(temp_directory, 'home')
            project_path.mkdir()
            Path(home_path, '.config', 'dandy').mkdir(parents=True)
            Path(home_path, '.config', 'dandy', 'dandy.json').write_text(
                json.dumps(JSON_WITH_LLM_CONFIG)
            )

            unusable_module = types.ModuleType('unusable_dandy_settings')
            unusable_module.BASE_PATH = project_path
            unusable_module.LLM_CONFIGS = {
                'DEFAULT': {'HOST': 'h', 'PORT': 443, 'API_KEY': 'k', 'MODEL': None}
            }

            with (
                mock.patch(
                    'dandy.shared.settings.settings.get_settings_module_name',
                    return_value='unusable_dandy_settings',
                ),
                mock.patch.object(
                    settings, '_import_settings_module', return_value=unusable_module
                ),
                mock.patch('pathlib.Path.cwd', return_value=project_path),
                _patched_home(home_path),
            ):
                settings.load_user_settings()

            self.assertTrue(settings._has_loaded_user_settings)
            self.assertEqual(
                settings._json_settings_path, Path(home_path, '.config', 'dandy', 'dandy.json')
            )
            self.assertEqual(settings.LLM_CONFIGS['DEFAULT']['MODEL'], 'json_model')

    def test_usable_module_does_not_fall_back_to_json(self) -> None:
        with tempfile.TemporaryDirectory() as temp_directory_str:
            temp_directory = Path(temp_directory_str)
            project_path = Path(temp_directory, 'project')
            project_path.mkdir()
            Path(project_path, '.dandy').mkdir()
            Path(project_path, '.dandy', 'dandy.json').write_text(json.dumps(JSON_WITH_LLM_CONFIG))

            usable_module = types.ModuleType('usable_dandy_settings')
            usable_module.BASE_PATH = project_path
            usable_module.LLM_CONFIGS = {
                'DEFAULT': {
                    'HOST': 'py-host',
                    'PORT': 443,
                    'API_KEY': 'py-key',
                    'MODEL': 'py_model',
                }
            }

            with (
                mock.patch(
                    'dandy.shared.settings.settings.get_settings_module_name',
                    return_value='usable_dandy_settings',
                ),
                mock.patch.object(settings, '_import_settings_module', return_value=usable_module),
                mock.patch('pathlib.Path.cwd', return_value=project_path),
                _patched_home(Path(project_path, 'empty_home')),
            ):
                settings.load_user_settings()

            self.assertTrue(settings._has_loaded_user_settings)
            self.assertIsNone(settings._json_settings_path)
            self.assertEqual(settings.LLM_CONFIGS['DEFAULT']['MODEL'], 'py_model')

    def test_no_json_no_module_leaves_settings_unloaded(self) -> None:
        with tempfile.TemporaryDirectory() as temp_directory_str:
            project_path = Path(temp_directory_str)

            with (
                mock.patch(
                    'dandy.shared.settings.settings.get_settings_module_name',
                    return_value=INVALID_SETTINGS_MODULE_NAME,
                ),
                mock.patch('pathlib.Path.cwd', return_value=project_path),
                _patched_home(Path(project_path, 'empty_home')),
            ):
                settings.load_user_settings()

            self.assertFalse(settings._has_loaded_user_settings)
            self.assertIsNone(settings._json_settings_path)
