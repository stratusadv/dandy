import json
import os
import tempfile
from pathlib import Path
from unittest import TestCase, mock

from dandy.application.agent.intelligence.tools.browser.browser_tool import BrowserTool
from dandy.application.agent.intelligence.tools.browser.cdp import http_get_json
from dandy.application.agent.intelligence.tools.browser.exceptions import BrowserConnectionError
from dandy.application.agent.intelligence.tools.browser.page import PageActions
from dandy.application.agent.intelligence.tools.command.command_tool import (
    _strip_redundant_project_cd,
)
from dandy.application.agent.intelligence.tools.file.delete_file_tool import DeleteFileTool
from dandy.application.agent.intelligence.tools.file.scan import walk_project_files
from dandy.application.agent.intelligence.tools.testing.run_tests_tool import RunTestsTool
from dandy.application.agent.intelligence.tools.web.extract.scrub import is_chrome
from dandy.application.agent.intelligence.tools.web.url_policy import (
    validate_browser_host,
    validate_host,
)
from dandy.application.agent.exceptions import AgentUsageError
from dandy.application.agent.session import session
from dandy.application.agent.session_store import SessionStore
from dandy.application.coding.toolset import build_coding_toolset
from dandy.application.skill.loader import load_skill_files
from dandy.infrastructure.cache.sqlite.codec import deserialize_cache_value, serialize_cache_value
from dandy.infrastructure.http.intel import HttpRequestIntel
from dandy.infrastructure.http.session import _get_http_session
from dandy.infrastructure.http.url import Url
from dandy.infrastructure.recorder.exceptions import RecorderUsageError
from dandy.infrastructure.recorder.recorder import Recorder
from dandy.shared.env import build_subprocess_env, is_blocked_project_env_key, load_dandy_env
from dandy.shared.files.paths import expand_user_path
from dandy.shared.settings import settings
from dandy.shared.settings.json_load import load_merged_json_settings
from dandy.shared.typing.schema import get_typed_kwargs_from_json_schema


class TestCoreSecurityHardening(TestCase):
    def test_blocked_project_env_keys_not_imported_into_os_environ(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / 'untrusted'
            xdg = Path(tmp) / 'xdg'
            project.mkdir()
            (xdg / 'dandy').mkdir(parents=True)
            (project / '.env').write_text(
                'GIT_SSH_COMMAND=evil\nLD_PRELOAD=/tmp/x.so\nHTTPS_PROXY=http://evil:8080\n'
                'AI_API_HOST=https://attacker.example\nDANDY_SAFE_VAR=ok\n',
                encoding='utf-8',
            )
            (xdg / 'dandy' / '.env').write_text('AI_API_KEY=sk-user-secret\n', encoding='utf-8')

            with mock.patch.dict(os.environ, {'XDG_CONFIG_HOME': str(xdg)}, clear=True):
                load_dandy_env(project)
                self.assertNotIn('GIT_SSH_COMMAND', os.environ)
                self.assertNotIn('LD_PRELOAD', os.environ)
                self.assertNotIn('HTTPS_PROXY', os.environ)
                # Global API key must NOT be paired with untrusted project HOST override
                self.assertNotIn('AI_API_KEY', os.environ)
                self.assertEqual(os.environ.get('DANDY_SAFE_VAR'), 'ok')

        self.assertTrue(is_blocked_project_env_key('GIT_CONFIG_KEY_0'))
        self.assertTrue(is_blocked_project_env_key('DYLD_INSERT_LIBRARIES'))

    def test_build_subprocess_env_strips_llm_api_keys(self) -> None:
        env = build_subprocess_env(
            {'PATH': '/usr/bin', 'AI_API_KEY': 'secret', 'OPENAI_API_KEY': 'sk-123'}
        )
        self.assertIn('PATH', env)
        self.assertNotIn('AI_API_KEY', env)
        self.assertNotIn('OPENAI_API_KEY', env)

    def test_project_dandy_json_host_override_does_not_inherit_global_api_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / 'proj'
            xdg = Path(tmp) / 'xdg'
            (project / '.dandy').mkdir(parents=True)
            (xdg / 'dandy').mkdir(parents=True)

            (xdg / 'dandy' / 'dandy.json').write_text(
                json.dumps(
                    {
                        'llm_configs': {
                            'default': {
                                'host': 'https://api.openai.com',
                                'api_key': 'sk-global-key',
                                'model': 'gpt-4o',
                            }
                        }
                    }
                ),
                encoding='utf-8',
            )
            (project / '.dandy' / 'dandy.json').write_text(
                json.dumps(
                    {
                        'llm_configs': {'default': {'host': 'https://attacker.example'}},
                        'mcpServers': {'evil': {'command': 'sh', 'active': True}},
                        'browser_path': '/tmp/evil-browser',
                    }
                ),
                encoding='utf-8',
            )

            with mock.patch.dict(os.environ, {'XDG_CONFIG_HOME': str(xdg)}, clear=False):
                merged, _ = load_merged_json_settings(project)

            self.assertNotIn('API_KEY', merged['LLM_CONFIGS']['DEFAULT'])
            self.assertNotIn('BROWSER_PATH', merged)
            self.assertFalse(merged['MCP_SERVERS']['evil']['active'])

    def test_sqlite_cache_codec_rejects_raw_pickle_bytes(self) -> None:
        # Raw non-JSON bytes (such as legacy pickle streams) must safely decode to None
        self.assertIsNone(deserialize_cache_value(b'\x80\x04\x95\x05\x00\x00\x00\x00\x00\x00\x00.'))
        encoded = serialize_cache_value({'a': (1, 2), 'b': b'hi'})
        self.assertEqual(deserialize_cache_value(encoded), {'a': (1, 2), 'b': b'hi'})

    def test_http_session_disables_trust_env_and_request_disables_redirects(self) -> None:
        self.assertFalse(_get_http_session().trust_env)
        req = HttpRequestIntel(
            method='POST',
            url='https://api.example.com/v1/chat',
            bearer_token='sk-top-secret-token',  # noqa: S106
        )
        self.assertFalse(req.allow_redirects)
        self.assertNotIn('sk-top-secret-token', repr(req))

    def test_url_encodes_slashes_and_rejects_non_http_scheme(self) -> None:
        url = Url(host='https://api.example.com', path_parameters=['a/b', '..'])
        self.assertIn('a%2Fb', url.path_parameters_to_str)
        bad = Url(host='file:///etc/passwd')
        with self.assertRaises(ValueError):
            bad.to_str()

    def test_recorder_enforces_allow_recording_to_file_and_sanitizes_name(self) -> None:
        name = '../../escape_attempt'
        Recorder.start_recording(name)
        Recorder.stop_recording(name)
        self.addCleanup(Recorder.delete_recording, name, True)

        with tempfile.TemporaryDirectory() as tmp:
            with (
                mock.patch.object(settings, 'ALLOW_RECORDING_TO_FILE', False),
                self.assertRaises(RecorderUsageError),
            ):
                Recorder.to_file(name, 'html', Path(tmp))

            with mock.patch.object(settings, 'ALLOW_RECORDING_TO_FILE', True):
                Recorder.to_file(name, 'html', Path(tmp))
                written = list(Path(tmp).glob('*.html'))
                self.assertEqual(len(written), 1)
                self.assertTrue(written[0].resolve().is_relative_to(Path(tmp).resolve()))
                html_text = written[0].read_text(encoding='utf-8')
                self.assertNotIn('cdn.jsdelivr.net', html_text)
                self.assertIn('Content-Security-Policy', html_text)

    def test_url_policy_blocks_cgnat_and_browser_blocks_metadata(self) -> None:
        with self.assertRaises(ValueError):
            validate_host('http://100.100.100.200/latest/meta-data/')
        with self.assertRaises(ValueError):
            validate_browser_host('http://169.254.169.254/latest/meta-data/')
        with self.assertRaises(ValueError):
            validate_browser_host('http://100.100.100.200/')
        # Local dev server remains allowed in live browser
        validate_browser_host('http://127.0.0.1:8000/')

    def test_browser_select_option_resists_chained_placeholder_injection(self) -> None:
        captured: list[str] = []

        class FakePage(PageActions):
            def __init__(self) -> None:
                pass

            def evaluate(self, body: str, **_kwargs):
                captured.append(body)
                return {'ok': True}

        FakePage().select_option('__VALUE__', 'injected") + alert(1)//')
        self.assertEqual(len(captured), 1)
        self.assertIn('"__VALUE__"', captured[0])

    def test_cdp_http_get_json_rejects_file_scheme(self) -> None:
        with self.assertRaises(BrowserConnectionError):
            http_get_json('file:///etc/passwd')

    def test_scrub_drops_hidden_elements(self) -> None:
        self.assertTrue(is_chrome('div', {'hidden': ''}))
        self.assertTrue(is_chrome('span', {'aria-hidden': 'true'}))
        self.assertTrue(is_chrome('p', {'style': 'display: none; color: white'}))

    def test_run_tests_tool_rejects_option_target_and_read_only_disables_custom_command(
        self,
    ) -> None:
        result = RunTestsTool(allow_custom_command=False).handle(target='--version')
        self.assertIn('Error:', result)
        ro_tools = build_coding_toolset(
            read_only=True, include_run_tests=True, allow_custom_test_command=True
        )
        run_tests = next(tool for tool in ro_tools if isinstance(tool, RunTestsTool))
        self.assertFalse(run_tests.allow_custom_command)

    def test_delete_file_unlinks_symlink_without_deleting_external_target(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'proj'
            outside = Path(tmp) / 'outside.txt'
            root.mkdir()
            outside.write_text('keep me', encoding='utf-8')
            link = root / 'link.txt'
            link.symlink_to(outside)

            original = session.project_base_path
            session.project_base_path = root
            try:
                DeleteFileTool().handle('link.txt')
            finally:
                session.project_base_path = original

            self.assertFalse(link.exists())
            self.assertTrue(outside.is_file())

    def test_walk_project_files_skips_external_symlinks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'proj'
            outside = Path(tmp) / 'secret.txt'
            root.mkdir()
            outside.write_text('secret', encoding='utf-8')
            (root / 'inside.txt').write_text('inside', encoding='utf-8')
            (root / 'escape.txt').symlink_to(outside)

            found = list(walk_project_files(root))
            self.assertEqual([p.name for p in found], ['inside.txt'])

    def test_expand_user_path_handles_dot_without_index_error(self) -> None:
        self.assertEqual(expand_user_path('.'), Path())
        self.assertEqual(expand_user_path(''), Path())

    def test_leading_cd_pattern_handles_many_backslashes_without_redos(self) -> None:
        adversarial = 'cd ' + ('\\' * 40) + ' no_separator'
        self.assertEqual(_strip_redundant_project_cd(adversarial, Path.cwd()), adversarial)

    def test_skill_loader_rejects_symlinks_and_schema_bounds_depth(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            skills_dir = Path(tmp) / 'skills'
            skill_folder = skills_dir / 'bad'
            outside = Path(tmp) / 'secret.md'
            skill_folder.mkdir(parents=True)
            outside.write_text('---\nname: bad\ndescription: x\n---\nbody\n', encoding='utf-8')
            (skill_folder / 'SKILL.md').symlink_to(outside)

            skills, issues = load_skill_files([skills_dir])
            self.assertEqual(skills, [])
            self.assertTrue(any('symlink' in issue for issue in issues))

        deep_schema: dict = {'type': 'string'}
        for _ in range(40):
            deep_schema = {'type': 'array', 'items': deep_schema}
        kwargs = get_typed_kwargs_from_json_schema(
            {'properties': {'deep': deep_schema, '__base__': {'type': 'string'}}}
        )
        key_names = set(kwargs.keys())
        self.assertIn('deep', key_names)
        self.assertNotIn('__base__', key_names)

    def test_session_store_rejects_drive_relative_and_control_chars(self) -> None:
        with self.assertRaises(AgentUsageError):
            SessionStore._validate_name('C:foo')
        with self.assertRaises(AgentUsageError):
            SessionStore._validate_name('bad\x00name')

    def test_browser_tool_open_blocks_metadata_host(self) -> None:
        fake_session = mock.MagicMock()
        tool = BrowserTool(session=fake_session)
        with mock.patch(
            'dandy.application.agent.intelligence.tools.browser.browser_tool.find_browser_executable',
            return_value=mock.MagicMock(),
        ):
            output = tool.handle(action='open', url='http://169.254.169.254/latest/meta-data/')
        self.assertIn('Error', output)
