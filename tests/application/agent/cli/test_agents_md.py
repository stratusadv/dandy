from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from dandy.application.agent.cli.agents_md import (
    agents_md_section,
    demote_markdown_headings,
    read_agents_md,
    strip_leading_title,
)


class TestReadAgentsMd(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.temp_directory_path = Path(self.temp_directory_context.name)
        self.agents_md_path = self.temp_directory_path / 'AGENTS.md'

    def tearDown(self) -> None:
        self.temp_directory_context.cleanup()

    def test_returns_none_when_the_file_is_missing(self) -> None:
        self.assertIsNone(read_agents_md(self.agents_md_path))

    def test_returns_none_when_the_file_is_blank(self) -> None:
        self.agents_md_path.write_text('\n   \n', encoding='utf-8')

        self.assertIsNone(read_agents_md(self.agents_md_path))

    def test_returns_the_stripped_content(self) -> None:
        self.agents_md_path.write_text('\n# Project notes\n\nUse make test.\n\n', encoding='utf-8')

        self.assertEqual(read_agents_md(self.agents_md_path), '# Project notes\n\nUse make test.')


class TestStripLeadingTitle(TestCase):
    def test_removes_a_leading_h1_and_following_blanks(self) -> None:
        self.assertEqual(strip_leading_title('# AGENTS.md\n\nGuidance.\n'), 'Guidance.\n')

    def test_keeps_leading_content_when_first_line_is_not_an_h1(self) -> None:
        text = 'Guidance.\n\n# Later title\n'

        self.assertEqual(strip_leading_title(text), text)

    def test_keeps_deeper_headings(self) -> None:
        text = '## Section\n\nBody.\n'

        self.assertEqual(strip_leading_title(text), text)

    def test_keeps_a_title_inside_a_leading_code_fence(self) -> None:
        text = '```\n# not a title\n```\n'

        self.assertEqual(strip_leading_title(text), text)

    def test_only_the_first_h1_goes(self) -> None:
        text = '# Title\n\n# Another\n'

        self.assertEqual(strip_leading_title(text), '# Another\n')

    def test_empty_text(self) -> None:
        self.assertEqual(strip_leading_title(''), '')


class TestDemoteMarkdownHeadings(TestCase):
    def test_demotes_atx_headings_by_two_levels(self) -> None:
        text = '# One\n\n## Two\n\n### Three\n'

        self.assertEqual(demote_markdown_headings(text), '### One\n\n#### Two\n\n##### Three\n')

    def test_clamps_at_six_levels(self) -> None:
        text = '##### Five\n\n###### Six\n'

        self.assertEqual(demote_markdown_headings(text), '###### Five\n\n###### Six\n')

    def test_leaves_fenced_heading_look_alikes_untouched(self) -> None:
        text = '# Title\n\n```python\n# keep me\n x = 1\n```\n\n## Tail\n'

        self.assertEqual(
            demote_markdown_headings(text),
            '### Title\n\n```python\n# keep me\n x = 1\n```\n\n#### Tail\n',
        )

    def test_tilde_fences_are_tracked_too(self) -> None:
        text = '~~~\n# keep\n~~~\n\n# Move\n'

        self.assertEqual(demote_markdown_headings(text), '~~~\n# keep\n~~~\n\n### Move\n')

    def test_setext_hashless_lines_are_untouched(self) -> None:
        text = 'Body\nHashed = 1\n'

        self.assertEqual(demote_markdown_headings(text), text)

    def test_custom_level_shift(self) -> None:
        self.assertEqual(demote_markdown_headings('## Two\n', levels=1), '### Two\n')


class TestAgentsMdSection(TestCase):
    def test_section_strips_the_title_and_demotes_the_tree(self) -> None:
        rendered = agents_md_section('# Project notes\n\n## Build\n\nUse make test.\n').to_str()

        self.assertNotIn('# Project notes', rendered)
        self.assertIn('#### Build', rendered)
        self.assertIn('Use make test.', rendered)
