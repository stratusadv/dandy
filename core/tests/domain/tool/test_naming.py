from unittest import TestCase

from dandy.domain.tool.naming import qualified_tool_name, sanitize_tool_name


class TestSanitizeToolName(TestCase):
    def test_keeps_provider_safe_characters(self) -> None:
        self.assertEqual(sanitize_tool_name('read_file-2'), 'read_file-2')

    def test_collapses_unsafe_character_runs_to_one_underscore(self) -> None:
        self.assertEqual(sanitize_tool_name('resolve.library/id'), 'resolve_library_id')

    def test_collapses_spaces_and_punctuation(self) -> None:
        self.assertEqual(sanitize_tool_name('get weather, now!'), 'get_weather_now')

    def test_trims_underscore_and_hyphen_edges(self) -> None:
        self.assertEqual(sanitize_tool_name('__search__'), 'search')

    def test_returns_empty_for_a_name_with_no_safe_characters(self) -> None:
        self.assertEqual(sanitize_tool_name('...'), '')

    def test_returns_empty_for_no_name(self) -> None:
        self.assertEqual(sanitize_tool_name(''), '')


class TestQualifiedToolName(TestCase):
    def test_joins_server_and_tool_names_with_one_underscore(self) -> None:
        self.assertEqual(qualified_tool_name('docs', 'read_note'), 'docs_read_note')

    def test_sanitizes_both_halves(self) -> None:
        self.assertEqual(
            qualified_tool_name('context 7', 'resolve.library/id'), 'context_7_resolve_library_id'
        )

    def test_a_hyphenated_server_name_still_separates_cleanly(self) -> None:
        self.assertEqual(qualified_tool_name('my-crew', 'list'), 'my-crew_list')
