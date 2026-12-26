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

    def test_inspect_runtime_config_expands_env_refs_inside_dandy_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / 'proj'
            dandy_dir = project / '.dandy'
            dandy_dir.mkdir(parents=True)
            (dandy_dir / 'dandy.json').write_text(
                json.dumps(
                    {
                        'llm_configs': {
                            'default': {
                                'host': '${CUSTOM_HOST}:443/v1',
                                'api_key': '$CUSTOM_KEY',
                                'model': '{env:CUSTOM_MODEL}',
                            }
                        }
                    }
                ),
                encoding='utf-8',
            )
            env = {
                'CUSTOM_HOST': 'https://gateway.example.com',
                'CUSTOM_KEY': 'sk-expanded',
                'CUSTOM_MODEL': 'expanded-model',
            }
            with (
                mock.patch.dict(os.environ, env, clear=True),
                mock.patch(
                    'dandy.shared.paths.DandyPaths.user_config_dir', return_value=Path(tmp) / 'cfg'
                ),
            ):
                summary = inspect_runtime_config(project)

            self.assertEqual(summary.host, 'https://gateway.example.com:443/v1')
            self.assertTrue(summary.api_key_configured)
            self.assertEqual(summary.models, (('DEFAULT', 'expanded-model'),))

    def test_inspect_runtime_config_merges_global_and_project_json_over_stale_env_models(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / 'proj'
            user_cfg = Path(tmp) / 'cfg'
            (project / '.dandy').mkdir(parents=True)
            user_cfg.mkdir(parents=True)

            (user_cfg / '.env').write_text(
                'AI_API_HOST=https://api.example.com\n'
                'AI_API_KEY=sk-global-secret\n'
                'LLM_DEFAULT_MODEL=old-env-model\n',
                encoding='utf-8',
            )
            (user_cfg / 'dandy.json').write_text(
                json.dumps(
                    {
                        'llm_configs': {
                            'DEFAULT': {
                                'host': '$AI_API_HOST',
                                'port': 443,
                                'api_key': '$AI_API_KEY',
                                'model': 'global-fast',
                            },
                            'QWEN_LOCAL': {'model': 'qwen3-coder'},
                            'CLAUDE': {'model': 'claude-sonnet-4'},
                        },
                        'agent_config': {'CODING': 'CLAUDE', 'SIMPLE': 'DEFAULT'},
                    }
                ),
                encoding='utf-8',
            )
            (project / '.dandy' / 'dandy.json').write_text(
                json.dumps(
                    {
                        'llm_configs': {'PROJECT_SPECIAL': {'model': 'special-coder'}},
                        'agent_config': {'CODING': 'PROJECT_SPECIAL'},
                    }
                ),
                encoding='utf-8',
            )

            with (
                mock.patch.dict(os.environ, {}, clear=True),
                mock.patch('dandy.shared.paths.DandyPaths.user_config_dir', return_value=user_cfg),
            ):
                summary = inspect_runtime_config(project)

            self.assertEqual(summary.host, 'https://api.example.com')
            self.assertTrue(summary.api_key_configured)
            available = dict(summary.available_configs)
            self.assertEqual(
                available,
                {
                    'DEFAULT': 'global-fast',
                    'QWEN_LOCAL': 'qwen3-coder',
                    'CLAUDE': 'claude-sonnet-4',
                    'PROJECT_SPECIAL': 'special-coder',
                },
            )
            roles = dict(summary.agent_config)
            self.assertEqual(roles['CODING'], 'PROJECT_SPECIAL')
            self.assertEqual(roles['SIMPLE'], 'DEFAULT')
            self.assertIsNone(roles['VISION'])
            self.assertIsNone(roles['AUDIO'])
            self.assertEqual(len(summary.config_sources), 2)

    def test_inspect_runtime_config_groups_multiple_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            user_cfg = root / 'user_cfg'
            project = root / 'project'
            user_cfg.mkdir(parents=True)
            project.mkdir(parents=True)

            (user_cfg / 'dandy.json').write_text(
                json.dumps(
                    {
                        'llm_configs': {
                            'DEFAULT': {
                                'host': 'https://ai.api.example.com',
                                'port': 443,
                                'api_key': 'sk-primary',
                                'model': 'm-fast',
                            },
                            'THINKING': {'model': 'm-think'},
                            'DEEPSEEK': {
                                'host': 'https://token-plan.example.net/compatible-mode',
                                'port': 443,
                                'api_key': 'sk-secondary',
                                'model': 'deepseek-v4',
                            },
                            'LOCAL': {
                                'host': 'http://localhost',
                                'port': 11434,
                                'api_key': 'sk-local',
                                'model': 'qwen3',
                            },
                        }
                    }
                ),
                encoding='utf-8',
            )

            with (
                mock.patch.dict(os.environ, {}, clear=True),
                mock.patch('dandy.shared.paths.DandyPaths.user_config_dir', return_value=user_cfg),
            ):
                summary = inspect_runtime_config(project)

            self.assertEqual(len(summary.endpoints), 3)
            self.assertEqual(summary.endpoints[0].provider, 'ai.api.example.com')
            self.assertEqual(summary.endpoints[0].config_names, ('DEFAULT', 'THINKING'))
            self.assertTrue(summary.endpoints[0].api_key_configured)
            self.assertEqual(summary.endpoints[1].provider, 'token-plan.example.net')
            self.assertEqual(summary.endpoints[1].config_names, ('DEEPSEEK',))
            self.assertTrue(summary.endpoints[1].api_key_configured)
            self.assertEqual(summary.endpoints[2].provider, 'localhost:11434')
            self.assertEqual(summary.endpoints[2].config_names, ('LOCAL',))

    def test_agent_llm_config_reads_agent_config(self) -> None:
        fake_settings = SimpleNamespace(
            AGENT_CONFIG={'CODING': 'THINKING'}, LLM_CONFIGS={'THINKING': {'MODEL': 'm-think'}}
        )
        with mock.patch('dandy.shared.settings.settings.settings', fake_settings):
            self.assertEqual(get_agent_llm_config('CODING'), 'THINKING')
            self.assertTrue(has_agent_llm_config('CODING'))
            self.assertEqual(get_agent_llm_config('MISSING'), 'DEFAULT')
            self.assertFalse(has_agent_llm_config('MISSING'))
