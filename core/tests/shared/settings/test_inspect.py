import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from dandy.shared.settings.inspect import inspect_runtime_config
from dandy.shared.settings.load import get_agent_llm_config, has_agent_llm_config


class TestRuntimeConfigInspection(unittest.TestCase):
    def test_inspect_runtime_config_reads_project_env_and_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / 'proj'
            dandy_dir = project / '.dandy'
            dandy_dir.mkdir(parents=True)
            (dandy_dir / '.env').write_text(
                'AI_API_HOST=https://env.example.com\n'
                'AI_API_KEY=sk-live-secret\n'
                'LLM_DEFAULT_MODEL=fast-model\n'
                'LLM_THINKING_MODEL=deep-model\n'
                'LLM_VISION_MODEL=vision-model\n',
                encoding='utf-8',
            )
            (dandy_dir / 'dandy.json').write_text(
                json.dumps(
                    {
                        'mcpServers': {
                            'docs': {'url': 'https://docs.example.com'},
                            'off': {'disabled': True},
                        }
                    }
                ),
                encoding='utf-8',
            )

            with (
                mock.patch.dict(os.environ, {}, clear=True),
                mock.patch(
                    'dandy.shared.paths.DandyPaths.user_config_dir', return_value=Path(tmp) / 'cfg'
                ),
            ):
                summary = inspect_runtime_config(project)

            self.assertEqual(summary.host, 'https://env.example.com')
            self.assertTrue(summary.api_key_configured)
            self.assertIn(('DEFAULT', 'fast-model'), summary.models)
            self.assertIn(('THINKING', 'deep-model'), summary.models)
            self.assertIn(('VISION', 'vision-model'), summary.models)
            self.assertEqual(summary.mcp_servers, ('docs',))

    def test_inspect_runtime_config_falls_back_to_json_llm_configs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / 'proj'
            dandy_dir = project / '.dandy'
            dandy_dir.mkdir(parents=True)
            (dandy_dir / 'dandy.json').write_text(
                json.dumps(
                    {
                        'llm_configs': {
                            'default': {
                                'host': 'https://json.example.com',
                                'api_key': 'json-key',
                                'model': 'json-model',
                            }
                        }
                    }
                ),
                encoding='utf-8',
            )
            with (
                mock.patch.dict(os.environ, {}, clear=True),
                mock.patch(
                    'dandy.shared.paths.DandyPaths.user_config_dir', return_value=Path(tmp) / 'cfg'
                ),
            ):
                summary = inspect_runtime_config(project)

            self.assertEqual(summary.host, 'https://json.example.com')
            self.assertTrue(summary.api_key_configured)
            self.assertEqual(summary.models, (('DEFAULT', 'json-model'),))

    def test_agent_llm_config_reads_agent_config(self) -> None:
        fake_settings = SimpleNamespace(
            AGENT_CONFIG={'CODING': 'THINKING'}, LLM_CONFIGS={'THINKING': {'MODEL': 'm-think'}}
        )
        with mock.patch('dandy.shared.settings.settings.settings', fake_settings):
            self.assertEqual(get_agent_llm_config('CODING'), 'THINKING')
            self.assertTrue(has_agent_llm_config('CODING'))
            self.assertEqual(get_agent_llm_config('MISSING'), 'DEFAULT')
            self.assertFalse(has_agent_llm_config('MISSING'))
