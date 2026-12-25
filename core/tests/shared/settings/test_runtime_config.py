import tempfile
from pathlib import Path
from unittest import TestCase

from dandy.shared.settings import DandySettings, configure_settings, settings


class TestRuntimeSettingsConfiguration(TestCase):
    def tearDown(self) -> None:
        settings.clear_runtime_config()

    def test_configure_from_dict_sets_runtime_settings_without_module(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            base = Path(temp_dir)
            local = DandySettings()
            local.configure(
                {
                    'BASE_PATH': base,
                    'LLM_CONFIGS': {
                        'DEFAULT': {
                            'HOST': 'https://runtime.example.com',
                            'PORT': 443,
                            'API_KEY': 'runtime-key',
                            'MODEL': 'runtime-model',
                        }
                    },
                },
                source_name='custom-runtime',
            )

            self.assertEqual(local.BASE_PATH, base)
            self.assertEqual(local.LLM_CONFIGS['DEFAULT']['MODEL'], 'runtime-model')
            self.assertEqual(local._settings_module_name, 'custom-runtime')

            local.clear_runtime_config()
            self.assertFalse(local._runtime_configured)

    def test_configure_settings_updates_global_singleton_and_survives_reload_from_os(self) -> None:
        configure_settings(
            {
                'LLM_CONFIGS': {
                    'DEFAULT': {
                        'HOST': 'https://singleton.example.com',
                        'PORT': 443,
                        'API_KEY': 'singleton-key',
                        'MODEL': 'singleton-model',
                    }
                }
            },
            source_name='singleton-test',
        )

        self.assertEqual(settings.LLM_CONFIGS['DEFAULT']['MODEL'], 'singleton-model')
        settings.reload_from_os()
        self.assertEqual(settings.LLM_CONFIGS['DEFAULT']['MODEL'], 'singleton-model')
