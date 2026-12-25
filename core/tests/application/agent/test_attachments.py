from __future__ import annotations

import base64
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from dandy.application.agent.attachments import (
    ATTACHMENT_KIND_AUDIO,
    ATTACHMENT_KIND_IMAGE,
    ATTACHMENT_KIND_PROJECT_FILE,
    TurnAttachment,
    attachments_token_count,
    detect_attachment_paths,
    prepare_turn_attachments,
)
from dandy.domain.tokens.estimate import (
    TOKEN_COUNT_IMAGE_HIGH_DEFAULT,
    get_estimated_token_count_for_string,
)


def _write(path: Path, content: str = 'hello') -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    return path


def _write_bytes(path: Path, content: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def _base64_of(content: bytes) -> str:
    return base64.b64encode(content).decode('ascii')


def _norm(path: Path) -> Path:
    return Path(os.path.normpath(path))


_PNG_BYTES = b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR'
_WEBP_BYTES = b'RIFF\x24\x00\x00\x00WEBPVP8 '
_WAV_BYTES = b'RIFF\x24\x00\x00\x00WAVEfmt '


class TestDetectAttachmentPaths(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.base_path = Path(self.temp_directory_context.name)

    def tearDown(self) -> None:
        self.temp_directory_context.cleanup()

    def test_existing_relative_path_is_resolved_against_the_project_root(self) -> None:
        file_path = _write(self.base_path / 'notes' / 'draft.txt')

        remaining, paths = detect_attachment_paths(
            'summarize notes/draft.txt for me', self.base_path
        )

        self.assertEqual(paths, [file_path])
        self.assertEqual(remaining, 'summarize for me')

    def test_existing_absolute_path_is_used_verbatim(self) -> None:
        file_path = _write(self.base_path / 'report.pdf')

        remaining, paths = detect_attachment_paths(f'look at {file_path}', self.base_path)

        self.assertEqual(paths, [file_path])
        self.assertEqual(remaining, 'look at')

    def test_explicit_relative_prefixes_are_detected(self) -> None:
        notes_path = _write(self.base_path / 'notes.txt')
        sibling_path = _write(self.base_path.parent / 'outside-of-project.md')

        remaining, paths = detect_attachment_paths(
            f'read ./notes.txt and {Path("..") / sibling_path.name}', self.base_path
        )

        self.assertEqual(paths[0], _norm(notes_path))
        self.assertTrue(paths[1].is_file())
        self.assertEqual(remaining, 'read and')

    def test_a_path_outside_the_project_is_attached_by_absolute_path(self) -> None:
        outside_path = _write(self.base_path.parent / 'outside.txt')

        remaining, paths = detect_attachment_paths(f'read {outside_path}', self.base_path)

        self.assertEqual(paths, [outside_path])
        self.assertEqual(remaining, 'read')

    def test_bare_file_names_and_versions_are_left_as_prose(self) -> None:
        _write(self.base_path / 'README.md')

        for text in (
            'update README.md please',
            'explain v3.0.0a10',
            'is 3.11 the version',
            'the file .python-version pins it',
        ):
            with self.subTest(text=text):
                remaining, paths = detect_attachment_paths(text, self.base_path)

                self.assertEqual(paths, [])
                self.assertEqual(remaining, text)

    def test_comma_batched_paths_are_all_detected(self) -> None:
        first = _write(self.base_path / 'src' / 'a.py')
        second = _write(self.base_path / 'src' / 'b.py')

        remaining, paths = detect_attachment_paths('diff src/a.py,src/b.py now', self.base_path)

        self.assertEqual(paths, [first, second])
        self.assertEqual(remaining, 'diff now')

    def test_each_mention_of_a_repeated_path_is_removed(self) -> None:
        file_path = _write(self.base_path / 'src' / 'a.py')

        remaining, paths = detect_attachment_paths(
            'src/a.py repeats src/a.py twice', self.base_path
        )

        self.assertEqual(paths, [file_path, file_path])
        self.assertEqual(remaining, 'repeats twice')

    def test_a_path_that_is_not_attached_stays_in_the_message(self) -> None:
        remaining, paths = detect_attachment_paths(
            'notes/draft.txt does not exist yet', self.base_path
        )

        self.assertEqual(paths, [])
        self.assertEqual(remaining, 'notes/draft.txt does not exist yet')

    def test_surrounding_punctuation_does_not_defeat_detection(self) -> None:
        file_path = _write(self.base_path / 'src' / 'a.py')

        for text in ('see src/a.py; done', 'open (src/a.py) ok', 'path: src/a.py.'):
            with self.subTest(text=text):
                _, paths = detect_attachment_paths(text, self.base_path)

                self.assertEqual(paths, [file_path])

    def test_missing_paths_and_urls_are_ignored(self) -> None:
        remaining, paths = detect_attachment_paths(
            'see notes/missing.txt and https://example.com/page.png', self.base_path
        )

        self.assertEqual(paths, [])
        self.assertEqual(remaining, 'see notes/missing.txt and https://example.com/page.png')

    def test_prose_without_slashed_tokens_is_untouched(self) -> None:
        remaining, paths = detect_attachment_paths('fix the login bug', self.base_path)

        self.assertEqual(paths, [])
        self.assertEqual(remaining, 'fix the login bug')

    def test_multiple_paths_preserve_the_surrounding_text(self) -> None:
        first = _write(self.base_path / 'a-x' / 'a.txt')
        second = _write(self.base_path / 'b' / 'c.md')

        remaining, paths = detect_attachment_paths(
            'diff a-x/a.txt against b/c.md and explain', self.base_path
        )

        self.assertEqual(paths, [first, second])
        self.assertIn('diff', remaining)
        self.assertIn('against', remaining)
        self.assertIn('and explain', remaining)

    def test_empty_text_returns_empty(self) -> None:
        remaining, paths = detect_attachment_paths('', self.base_path)

        self.assertEqual((remaining, paths), ('', []))

    def test_an_unresolvable_home_does_not_raise(self) -> None:
        with mock.patch(
            'dandy.shared.files.paths.Path.expanduser',
            side_effect=RuntimeError('no home directory'),
        ):
            remaining, paths = detect_attachment_paths('read ~/notes/draft.txt', self.base_path)

        self.assertEqual(paths, [])
        self.assertEqual(remaining, 'read ~/notes/draft.txt')


class TestPrepareTurnAttachments(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.base_path = Path(self.temp_directory_context.name)

    def tearDown(self) -> None:
        self.temp_directory_context.cleanup()

    def test_image_is_classified_and_copied_into_the_project(self) -> None:
        image_path = _write_bytes(self.base_path / 'shot.png', _PNG_BYTES)

        attachments, issues = prepare_turn_attachments([image_path], self.base_path)

        self.assertEqual(issues, [])
        self.assertEqual(len(attachments), 1)
        self.assertEqual(attachments[0].kind, ATTACHMENT_KIND_IMAGE)
        self.assertTrue(attachments[0].delivery_path.is_file())
        self.assertTrue(
            str(attachments[0].delivery_path).startswith(
                str(self.base_path / '.dandy' / 'attachments')
            )
        )
        self.assertEqual(attachments[0].delivery_path.read_bytes(), _PNG_BYTES)

    def test_webp_is_classified_as_an_image(self) -> None:
        image_path = _write_bytes(self.base_path / 'shot.webp', _WEBP_BYTES)

        attachments, issues = prepare_turn_attachments([image_path], self.base_path)

        self.assertEqual(issues, [])
        self.assertEqual(attachments[0].kind, ATTACHMENT_KIND_IMAGE)

    def test_audio_is_classified_and_copied_into_the_project(self) -> None:
        audio_path = _write_bytes(self.base_path / 'clip.wav', _WAV_BYTES)

        attachments, issues = prepare_turn_attachments([audio_path], self.base_path)

        self.assertEqual(issues, [])
        self.assertEqual(attachments[0].kind, ATTACHMENT_KIND_AUDIO)
        self.assertTrue(attachments[0].delivery_path.is_file())
        self.assertEqual(attachments[0].delivery_path.read_bytes(), _WAV_BYTES)

    def test_a_file_lying_about_its_extension_becomes_a_project_file(self) -> None:
        fake_image = _write(self.base_path / 'notes.png', 'this is prose, not a PNG')

        attachments, issues = prepare_turn_attachments([fake_image], self.base_path)

        self.assertEqual(issues, [])
        self.assertEqual(attachments[0].kind, ATTACHMENT_KIND_PROJECT_FILE)
        self.assertTrue(attachments[0].delivery_path.is_file())

    def test_an_empty_file_becomes_an_issue(self) -> None:
        empty_path = _write_bytes(self.base_path / 'src' / 'empty.png', b'')

        attachments, issues = prepare_turn_attachments([empty_path], self.base_path)

        self.assertEqual(attachments, [])
        self.assertEqual(len(issues), 1)
        self.assertIn('is empty', issues[0])

    def test_an_oversized_file_becomes_an_issue(self) -> None:
        big_path = _write_bytes(self.base_path / 'src' / 'big.png', _PNG_BYTES)

        with mock.patch(
            'dandy.application.agent.attachments.delivery.ATTACHMENT_MAX_FILE_BYTES',
            len(_PNG_BYTES) - 1,
        ):
            attachments, issues = prepare_turn_attachments([big_path], self.base_path)

        self.assertEqual(attachments, [])
        self.assertEqual(len(issues), 1)
        self.assertIn('too large', issues[0])

    def test_project_file_is_copied_into_the_dandy_directory(self) -> None:
        source_path = _write(self.base_path / 'data' / 'rows.csv', 'a,b\n1,2\n')

        attachments, issues = prepare_turn_attachments([source_path], self.base_path)

        self.assertEqual(issues, [])
        self.assertEqual(attachments[0].kind, ATTACHMENT_KIND_PROJECT_FILE)
        delivery_path = attachments[0].delivery_path
        self.assertIsNotNone(delivery_path)
        self.assertTrue(delivery_path.is_file())
        self.assertTrue(
            str(delivery_path).startswith(str(self.base_path / '.dandy' / 'attachments'))
        )
        self.assertEqual(delivery_path.read_text(), 'a,b\n1,2\n')
        self.assertIn('rows.csv', delivery_path.name)

    def test_project_file_name_collisions_get_a_counter(self) -> None:
        source_path = _write(self.base_path / 'rows.csv', 'v1')
        directory = self.base_path / '.dandy' / 'attachments'
        directory.mkdir(parents=True)
        (directory / '20260101T000000__rows.csv').write_text('old')

        attachments, issues = prepare_turn_attachments([source_path], self.base_path)

        self.assertEqual(issues, [])
        self.assertNotEqual(attachments[0].delivery_path.name, '20260101T000000__rows.csv')
        self.assertTrue(attachments[0].delivery_path.is_file())

    def test_an_unreadable_file_becomes_an_issue(self) -> None:
        missing = self.base_path / 'gone.txt'

        attachments, issues = prepare_turn_attachments([missing], self.base_path)

        self.assertEqual(attachments, [])
        self.assertEqual(len(issues), 1)
        self.assertIn('gone.txt', issues[0])


class TestAttachmentsTokenCount(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.base_path = Path(self.temp_directory_context.name)

    def tearDown(self) -> None:
        self.temp_directory_context.cleanup()

    def test_images_price_at_the_high_detail_default(self) -> None:
        image_path = _write_bytes(self.base_path / 'a.png', _PNG_BYTES)
        attachment = TurnAttachment(source_path=image_path, kind=ATTACHMENT_KIND_IMAGE)

        self.assertEqual(attachments_token_count([attachment]), TOKEN_COUNT_IMAGE_HIGH_DEFAULT)

    def test_audio_prices_on_its_base64_payload(self) -> None:
        audio_path = _write_bytes(self.base_path / 'a.wav', _WAV_BYTES)
        attachment = TurnAttachment(source_path=audio_path, kind=ATTACHMENT_KIND_AUDIO)

        with mock.patch('builtins.open', side_effect=AssertionError('must not read audio bytes')):
            count = attachments_token_count([attachment])

        self.assertEqual(count, get_estimated_token_count_for_string(_base64_of(_WAV_BYTES)))

    def test_project_files_cost_nothing_in_the_token_budget(self) -> None:
        file_path = _write(self.base_path / 'a.txt', 'x')
        attachment = TurnAttachment(
            source_path=file_path, kind=ATTACHMENT_KIND_PROJECT_FILE, delivery_path=file_path
        )

        self.assertEqual(attachments_token_count([attachment]), 0)

    def test_no_attachments_cost_nothing(self) -> None:
        self.assertEqual(attachments_token_count([]), 0)
