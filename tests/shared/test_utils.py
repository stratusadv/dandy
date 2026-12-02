import base64
from pathlib import Path
from unittest import TestCase

from dandy.shared.settings import settings
from dandy.shared.exceptions import DandyUsageError
from dandy.shared.utils import python_obj_to_markdown, truncate_output_keep_ends
from dandy.shared.files import encode_file_to_base64


class TestCoreUtils(TestCase):
    def test_encode_file_to_base64(self):
        with self.assertRaises(DandyUsageError):
            encode_file_to_base64('this/path/doesnt/exist')

        file_path = Path(
            settings.BASE_PATH, 'assets', 'images', 'vision_test_people_and_animal.jpg'
        )

        with open(file_path, 'rb') as f:
            self.assertEqual(
                encode_file_to_base64(file_path), base64.b64encode(f.read()).decode('utf-8')
            )

    def test_python_obj_to_markdown_level_gt_6(self):
        python_obj = {'a': 1, 'b': 2}

        md = python_obj_to_markdown(python_obj, level=7)

        self.assertEqual(md, '**a**\n\n1\n\n**b**\n\n2\n\n')

    def test_python_obj_to_markdown_list(self):
        python_list = ['a', 'b', 'c', 'd']

        md = python_obj_to_markdown(python_list)

        self.assertEqual(md, '\n\n'.join(python_list) + '\n\n')


class TestTruncateOutputKeepEnds(TestCase):
    def test_text_within_limit_is_unchanged(self):
        text = 'short output\nsecond line'

        self.assertEqual(truncate_output_keep_ends(text, limit=100), text)

    def test_cut_keeps_first_and_last_lines(self):
        text = '\n'.join(f'line {i} {"x" * 40}' for i in range(100))

        result = truncate_output_keep_ends(text, limit=200)

        self.assertTrue(result.startswith('line 0 '))
        self.assertTrue(result.endswith(f'line {99} ' + 'x' * 40))
        self.assertIn('characters omitted', result)

    def test_marker_names_the_omitted_count(self):
        text = '\n'.join(['head'] + ['m' * 50] * 20 + ['tail'])

        result = truncate_output_keep_ends(text, limit=100)

        omitted = len(text) - len(result.split('\n... (')[0]) - len(result.rsplit('...\n', 1)[1])

        self.assertIn(f'... ({omitted} characters omitted) ...', result)

    def test_result_never_exceeds_limit_plus_marker(self):
        text = '\n'.join(f'line {i} {"y" * 80}' for i in range(500))

        result = truncate_output_keep_ends(text, limit=300)

        self.assertLessEqual(len(result), 300 + len('\n... (0 characters omitted) ...\n'))

    def test_no_mid_line_split_when_newlines_exist(self):
        text = '\n'.join(f'line-{i:04d}' for i in range(1000))

        result = truncate_output_keep_ends(text, limit=200)

        head = result.split('\n... (')[0]

        for line in head.split('\n'):
            self.assertRegex(line, r'^line-\d{4}$')
