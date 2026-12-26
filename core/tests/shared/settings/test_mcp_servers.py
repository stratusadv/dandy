"""How MCP_SERVERS reaches the app: disabled entries dropped, {env:NAME} expanded."""

import json
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, mock

from dandy.shared.settings.load import get_mcp_servers
from dandy.shared.settings.json_load import load_settings_from_json_file

SETTINGS = {
    'docs': {
        'url': 'https://example.com/mcp',
        'headers': {'Authorization': 'Bearer {env:DOC_TOKEN}', 'X-Plain': 'kept'},
    },
    'local': {'command': 'docs-server', 'env': {'TOKEN': '{env:DOC_TOKEN}', 'PLAIN': 'kept'}},
    'old': {'command': 'docs-server', 'disabled': True},
}


class TestGetMcpServers(TestCase):
    def servers_from(self, value):
        patcher = mock.patch(
            'dandy.shared.settings.settings.settings', SimpleNamespace(MCP_SERVERS=value)
        )
        patcher.start()
        self.addCleanup(patcher.stop)

        return get_mcp_servers()

    def test_disabled_entries_are_dropped_and_the_rest_pass_through(self) -> None:
        servers = self.servers_from(SETTINGS)

        self.assertEqual(sorted(servers), ['docs', 'local'])
        self.assertEqual(servers['docs']['url'], 'https://example.com/mcp')

    def test_env_references_in_headers_and_env_are_expanded(self) -> None:
        with mock.patch.dict(os.environ, {'DOC_TOKEN': 'tok'}):
            servers = self.servers_from(SETTINGS)

        self.assertEqual(
            servers['docs']['headers'], {'Authorization': 'Bearer tok', 'X-Plain': 'kept'}
        )
        self.assertEqual(servers['local']['env'], {'TOKEN': 'tok', 'PLAIN': 'kept'})

    def test_dollar_and_braced_env_references_are_also_expanded(self) -> None:
        raw = {
            'docs': {
                'url': 'https://example.com/mcp',
                'headers': {'Authorization': 'Bearer $DOC_TOKEN', 'X-Host': '${DOC_HOST}:443/v1'},
                'env': {'TOKEN': '${DOC_TOKEN}', 'LITERAL': '$$DOC_TOKEN'},
            }
        }
        with mock.patch.dict(os.environ, {'DOC_TOKEN': 'tok', 'DOC_HOST': 'api.example.com'}):
            servers = self.servers_from(raw)

        self.assertEqual(
            servers['docs']['headers'],
            {'Authorization': 'Bearer tok', 'X-Host': 'api.example.com:443/v1'},
        )
        self.assertEqual(servers['docs']['env'], {'TOKEN': 'tok', 'LITERAL': '$DOC_TOKEN'})

    def test_an_unset_variable_substitutes_to_nothing(self) -> None:
        environment = {key: value for key, value in os.environ.items() if key != 'DOC_TOKEN'}

        with mock.patch.dict(os.environ, environment, clear=True):
            servers = self.servers_from(SETTINGS)

        self.assertEqual(servers['docs']['headers']['Authorization'], 'Bearer ')

    def test_other_entry_keys_are_left_alone(self) -> None:
        with mock.patch.dict(os.environ, {'DOC_TOKEN': 'tok'}):
            servers = self.servers_from(
                {'docs': {'command': 'd', 'description': 'Bearer {env:DOC_TOKEN}'}}
            )

        self.assertEqual(servers['docs']['description'], 'Bearer {env:DOC_TOKEN}')

    def test_settings_that_are_not_a_dict_yield_nothing(self) -> None:
        for value in (None, 'nonsense', ['docs']):
            with self.subTest(value=value):
                self.assertEqual(self.servers_from(value), {})

    def test_the_settings_file_is_never_mutated(self) -> None:
        servers = SETTINGS
        with mock.patch.dict(os.environ, {'DOC_TOKEN': 'tok'}):
            self.servers_from(servers)

        self.assertEqual(servers['docs']['headers']['Authorization'], 'Bearer {env:DOC_TOKEN}')


class TestMcpServersFromJson(TestCase):
    def test_a_json_entry_keeps_the_shape_the_file_wrote(self) -> None:
        with tempfile.TemporaryDirectory() as temp_directory_str:
            json_file_path = Path(temp_directory_str, 'dandy.json')
            json_file_path.write_text(
                json.dumps(
                    {
                        'mcpServers': {
                            'Docs-MCP': {
                                'command': 'npx',
                                'args': ['-y', '@acme/docs'],
                                'headers': {'Authorization': 'Bearer {env:DOC_TOKEN}'},
                                'timeout_seconds': 5,
                            }
                        }
                    }
                )
            )

            namespace = load_settings_from_json_file(json_file_path)

        entry = namespace.MCP_SERVERS['Docs-MCP']

        self.assertEqual(entry['command'], 'npx')
        self.assertEqual(entry['args'], ['-y', '@acme/docs'])
        self.assertEqual(entry['headers'], {'Authorization': 'Bearer {env:DOC_TOKEN}'})
        self.assertEqual(entry['timeout_seconds'], 5)


if __name__ == '__main__':
    TestCase.main()
