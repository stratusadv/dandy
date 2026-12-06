"""The MCP_SERVERS settings surface: what a server entry must look like."""

from unittest import TestCase

from dandy.domain.mcp.config import MCP_TRANSPORT_HTTP, MCP_TRANSPORT_SSE, parse_mcp_server_config


class TestParseStdioConfig(TestCase):
    def test_a_command_entry_becomes_a_stdio_config(self) -> None:
        config, issue = parse_mcp_server_config(
            'docs',
            {
                'command': 'npx',
                'args': ['-y', 'docs-server'],
                'env': {'TOKEN': 'abc'},
                'cwd': '/srv/docs',
                'description': 'Docs.',
            },
        )

        self.assertEqual(issue, '')
        self.assertEqual(config.transport, 'stdio')
        self.assertEqual(config.command, 'npx')
        self.assertEqual(config.args, ['-y', 'docs-server'])
        self.assertEqual(config.env, {'TOKEN': 'abc'})
        self.assertEqual(config.cwd, '/srv/docs')
        self.assertEqual(config.description, 'Docs.')
        self.assertFalse(config.active)

    def test_a_stdio_entry_cannot_ask_for_a_remote_transport(self) -> None:
        config, issue = parse_mcp_server_config(
            'docs', {'command': 'docs', 'transport': MCP_TRANSPORT_SSE}
        )

        self.assertIsNone(config)
        self.assertIn('transport', issue)

    def test_an_entry_naming_both_a_command_and_a_url_is_refused(self) -> None:
        config, issue = parse_mcp_server_config(
            'docs', {'command': 'docs', 'url': 'https://example.com/mcp'}
        )

        self.assertIsNone(config)
        self.assertIn('keep one', issue)


class TestParseRemoteConfig(TestCase):
    def test_a_url_entry_defaults_to_streamable_http(self) -> None:
        config, issue = parse_mcp_server_config('docs', {'url': 'https://example.com/mcp'})

        self.assertEqual(issue, '')
        self.assertEqual(config.transport, MCP_TRANSPORT_HTTP)
        self.assertEqual(config.url, 'https://example.com/mcp')
        self.assertTrue(config.is_stdio is False)

    def test_sse_is_opted_into_by_name(self) -> None:
        config, _issue = parse_mcp_server_config(
            'docs', {'url': 'https://example.com/sse', 'transport': 'sse'}
        )

        self.assertEqual(config.transport, MCP_TRANSPORT_SSE)

    def test_headers_are_carried_as_strings(self) -> None:
        config, _issue = parse_mcp_server_config(
            'docs', {'url': 'https://example.com/mcp', 'headers': {'Authorization': 'Bearer t'}}
        )

        self.assertEqual(config.headers, {'Authorization': 'Bearer t'})

    def test_a_non_http_url_is_refused(self) -> None:
        config, issue = parse_mcp_server_config('docs', {'url': 'ftp://example.com/mcp'})

        self.assertIsNone(config)
        self.assertIn('http(s)', issue)

    def test_an_unknown_transport_is_refused_with_the_choice_named(self) -> None:
        config, issue = parse_mcp_server_config(
            'docs', {'url': 'https://example.com/mcp', 'transport': 'carrier-pigeon'}
        )

        self.assertIsNone(config)
        self.assertIn('"http" or "sse"', issue)


class TestParseIssues(TestCase):
    def test_an_entry_naming_neither_target_is_refused(self) -> None:
        config, issue = parse_mcp_server_config('docs', {'description': 'vague'})

        self.assertIsNone(config)
        self.assertIn('"command"', issue)
        self.assertIn('"url"', issue)

    def test_an_empty_name_is_refused(self) -> None:
        self.assertIsNone(parse_mcp_server_config('  ', {'command': 'docs'})[0])

    def test_malformed_env_and_headers_are_refused_not_raised(self) -> None:
        self.assertIn('"env"', parse_mcp_server_config('docs', {'command': 'd', 'env': 'yes'})[1])
        self.assertIn(
            '"headers"',
            parse_mcp_server_config('docs', {'url': 'https://e.com', 'headers': [1]})[1],
        )

    def test_a_non_string_command_or_url_is_refused(self) -> None:
        self.assertIn('"command"', parse_mcp_server_config('docs', {'command': 3})[1])
        self.assertIn('"url"', parse_mcp_server_config('docs', {'url': 3})[1])

    def test_a_timeout_only_counts_when_it_is_positive(self) -> None:
        config, _issue = parse_mcp_server_config('docs', {'command': 'd', 'timeout_seconds': -5})

        self.assertEqual(config.timeout_seconds, 0)

    def test_active_reads_as_a_flag_however_it_was_written(self) -> None:
        for value, expected in (
            (True, True),
            ('true', True),
            ('yes', True),
            ('no', False),
            (0, False),
        ):
            with self.subTest(value=value):
                config, _issue = parse_mcp_server_config('docs', {'command': 'd', 'active': value})

                self.assertEqual(config.active, expected)


if __name__ == '__main__':
    TestCase.main()
