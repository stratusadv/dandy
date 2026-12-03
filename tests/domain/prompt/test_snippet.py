from pathlib import Path
from unittest import TestCase

from dandy.domain.prompt import snippet


class TestSnippet(TestCase):
    def setUp(self):
        self.items = [
            'Hello World',
            1.0,
            False,
            ['This', 'is', 'a', 'list'],
            888,
            ('This', 'is', 'a', 'tuple'),
        ]

    def test_file_snippet(self):
        file_snippet = snippet.FileSnippet(
            file_path=Path(
                Path(__file__).parent.parent.parent.resolve(),
                'assets/documents/complex_markdown.md',
            )
        )

        self.assertFalse('', file_snippet.to_str())

    def test_object_source_snippet(self):
        object_source = snippet.ObjectSourceSnippet(
            object_module_name='dandy.application.bot.bot.Bot'
        )

        self.assertEqual(object_source.to_str()[:10], '\nclass Bot')

    def test_text_snippet(self):
        new_snippet = snippet.TextSnippet(text='Hello World')

        self.assertEqual(new_snippet.to_str(), 'Hello World\n')

    def test_text_snippet_with_label(self):
        text = 'Hello World'
        label = 'Label'

        new_snippet = snippet.TextSnippet(text=text, label=label)

        self.assertEqual(new_snippet.to_str(), f'**{label}**: {text}\n')

    def test_triple_backtick_adds_newline_after_opening_fence(self):
        rendered = snippet.UnorderedListSnippet(
            items=['"One"', '"Two"'], triple_backtick=True
        ).to_str()

        self.assertEqual(rendered, '```\n- "One"\n- "Two"\n```\n')

    def test_triple_backtick_preserves_inner_label(self):
        rendered = snippet.TextSnippet(
            text='x = 1', triple_backtick=True, triple_backtick_inner_label='python'
        ).to_str()

        self.assertEqual(rendered, '```python\nx = 1\n```\n')

    def test_ordered_list_snippet(self):
        rendered = snippet.OrderedListSnippet(items=self.items).to_str()

        self.assertIn('1. Hello World\n', rendered)
        self.assertIn('    3.1. This\n', rendered)
        self.assertIn('4. 888\n', rendered)

    def test_unordered_list_snippet(self):
        rendered = snippet.UnorderedListSnippet(items=self.items).to_str()

        self.assertIn('- Hello World\n', rendered)
        self.assertIn('    - This\n', rendered)

    def test_large_list_to_str(self):
        items = [f'item-{index}' for index in range(2000)]

        rendered = snippet.list_to_str(items, ordered=True)

        self.assertTrue(rendered.startswith('1. item-0\n'))
        self.assertTrue(rendered.endswith('2000. item-1999\n'))
