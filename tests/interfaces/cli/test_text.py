from unittest import TestCase, mock

from dandy.application.agent.session import session
from dandy.interfaces.cli.tui.text import linkify_file_paths, wrap_text_with_indentation


class TestLinkifyFilePathsWithoutHome(TestCase):
    """A path-like word must never fail the turn over an unresolvable home directory.

    `Path.expanduser` raises `RuntimeError` when `HOME` is missing, and it probes
    the password database for any word containing a tilde, so rendering provider
    output used to be able to crash the CLI.
    """

    def setUp(self) -> None:
        self.original_base_path = session.project_base_path

    def tearDown(self) -> None:
        session.project_base_path = self.original_base_path

    def test_an_unresolvable_home_does_not_raise(self) -> None:
        with mock.patch(
            'dandy.shared.files.paths.Path.expanduser',
            side_effect=RuntimeError('no home directory'),
        ):
            linked = linkify_file_paths('editing ~/.config/dandy/dandy.json now')

        self.assertIn('~/.config/dandy/dandy.json', linked)

    def test_a_tilde_word_that_is_not_a_home_reference_is_left_alone(self) -> None:
        self.assertEqual(linkify_file_paths('the ~ marker and 1.0.5'), 'the ~ marker and 1.0.5')


class TestWrapTextWithIndentation(TestCase):
    def test_short_text_is_unchanged(self) -> None:
        self.assertEqual(wrap_text_with_indentation('hello world', width=70), 'hello world')

    def test_long_line_wraps_at_width(self) -> None:
        text = ' '.join(f'word{index}' for index in range(10))

        wrapped = wrap_text_with_indentation(text, width=20)

        self.assertNotEqual(wrapped, text)
        for line in wrapped.split('\n'):
            self.assertLessEqual(len(line), 20)

    def test_indentation_is_preserved_on_wrapped_lines(self) -> None:
        wrapped = wrap_text_with_indentation('    first second third fourth', width=16)

        self.assertEqual(wrapped, '    first second\n    third fourth')

    def test_blank_lines_between_paragraphs_are_kept(self) -> None:
        self.assertEqual(
            wrap_text_with_indentation('one two\n\nthree four', width=70), 'one two\n\nthree four'
        )

    def test_blank_line_inside_a_paragraph_is_kept(self) -> None:
        self.assertEqual(
            wrap_text_with_indentation('one two\n\n\nthree four', width=70),
            'one two\n\n\nthree four',
        )

    def test_long_words_are_not_broken(self) -> None:
        long_word = 'x' * 40

        wrapped = wrap_text_with_indentation(long_word, width=10)

        self.assertEqual(wrapped, long_word)
