import importlib
from types import SimpleNamespace
from unittest import TestCase, mock

from dandy.shared.exceptions import DandyConfigurationError
from dandy.shared.settings import DandySettings, default_settings, settings
from dandy.shared.settings.load import (
    get_agent_llm_config,
    get_settings_module_name,
    has_agent_llm_config,
)


class TestSettings(TestCase):
    def test_settings(self):
        self.assertEqual(
            default_settings.HTTP_CONNECTION_TIMEOUT_SECONDS,
            settings.HTTP_CONNECTION_TIMEOUT_SECONDS,
        )

    @mock.patch('dandy.shared.settings.load.get_settings_module_name')
    def test_dandy_settings_defaults_to_tests_dandy_settings_if_missing_user_settings(
        self, mock_get_settings_module_name: mock.MagicMock
    ):
        mock_get_settings_module_name.return_value = None

        dandy_settings = DandySettings()
        dandy_settings_module_in_tests = importlib.import_module('tests.dandy_settings')

        self.assertEqual(dandy_settings._user_settings, dandy_settings_module_in_tests)

    def test_dandy_settings_raises_dandy_critical_exception_with_none_BASE_PATH(self):
        from dandy.shared.settings import default_settings

        original_default_base_path = default_settings.BASE_PATH
        default_settings.BASE_PATH = None

        settings_module = importlib.import_module(get_settings_module_name())
        original_settings_base_path = settings_module.BASE_PATH
        settings_module.BASE_PATH = None

        with self.assertRaises(DandyConfigurationError):
            DandySettings()

        default_settings.BASE_PATH = original_default_base_path
        settings_module.BASE_PATH = original_settings_base_path


class TestHasAgentLlmConfig(TestCase):
    def test_returns_false_when_task_is_none_or_missing(self) -> None:
        fake_settings = SimpleNamespace(
            AGENT_CONFIG={'VISION': None, 'AUDIO': ''},
            LLM_CONFIGS={'VISION': {'MODEL': 'gpt-vision'}},
        )

        with mock.patch('dandy.shared.settings.settings.settings', fake_settings):
            self.assertFalse(has_agent_llm_config('VISION'))
            self.assertFalse(has_agent_llm_config('AUDIO'))
            self.assertFalse(has_agent_llm_config('UNKNOWN'))

    def test_returns_false_when_target_config_or_model_is_missing(self) -> None:
        fake_settings = SimpleNamespace(
            AGENT_CONFIG={'VISION': 'VISION', 'AUDIO': 'AUDIO', 'CODING': 'MISSING'},
            LLM_CONFIGS={'VISION': {'MODEL': None}, 'AUDIO': {'MODEL': '   '}},
        )

        with mock.patch('dandy.shared.settings.settings.settings', fake_settings):
            self.assertFalse(has_agent_llm_config('VISION'))
            self.assertFalse(has_agent_llm_config('AUDIO'))
            self.assertFalse(has_agent_llm_config('CODING'))

    def test_returns_true_when_task_maps_to_config_with_model(self) -> None:
        fake_settings = SimpleNamespace(
            AGENT_CONFIG={'VISION': 'VISION', 'AUDIO': 'DEFAULT'},
            LLM_CONFIGS={'DEFAULT': {'MODEL': 'gpt-omni'}, 'VISION': {'MODEL': 'gpt-vision'}},
        )

        with mock.patch('dandy.shared.settings.settings.settings', fake_settings):
            self.assertTrue(has_agent_llm_config('VISION'))
            self.assertTrue(has_agent_llm_config('AUDIO'))


class TestGetAgentLlmConfig(TestCase):
    def test_get_agent_llm_config_uses_agent_config(self) -> None:
        self.assertEqual(get_agent_llm_config('CODING'), 'THINKING')

    def test_get_agent_llm_config_uses_custom_llm_name(self) -> None:
        with mock.patch.object(settings, 'AGENT_CONFIG', {'CODING': 'CODING_MODEL'}):
            self.assertEqual(get_agent_llm_config('CODING'), 'CODING_MODEL')

    def test_get_agent_llm_config_falls_back_to_default(self) -> None:
        with mock.patch.object(settings, 'AGENT_CONFIG', {'CODING': 'CODING_MODEL'}):
            self.assertEqual(get_agent_llm_config('UNKNOWN_TASK'), 'DEFAULT')

    def test_get_agent_llm_config_handles_missing_config(self) -> None:
        with mock.patch.object(settings, 'AGENT_CONFIG', None):
            self.assertEqual(get_agent_llm_config('CODING'), 'DEFAULT')
