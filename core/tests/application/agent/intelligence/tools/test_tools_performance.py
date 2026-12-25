import io
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

import requests

from dandy.application.agent.intelligence.tools.file.edit_file_tool import EditFileTool
from dandy.application.agent.intelligence.tools.file.list_directory_tool import ListDirectoryTool
from dandy.application.agent.intelligence.tools.file.read_file_tool import ReadFileTool
from dandy.application.agent.intelligence.tools.file.replace_tool import SearchAndReplaceTool
from dandy.application.agent.intelligence.tools.file.scan import read_text, walk_project_files
from dandy.application.agent.intelligence.tools.file.search_tool import SearchFilesTool
from dandy.application.agent.intelligence.tools.media.listen_audio_tool import ListenAudioTool
from dandy.application.agent.intelligence.tools.media.view_image_tool import ViewImageTool
from dandy.application.agent.intelligence.tools.web.fetch import fetch_url
from dandy.application.agent.session import session
from dandy.shared.constants import WEB_FETCH_MAX_BYTES
from dandy.shared.utils import OUTPUT_CHARACTER_LIMIT


class TestFileAndMediaToolPerformance(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.project_path = Path(self.temp_directory_context.name)
        self.original_project_base_path = session.project_base_path
        session.project_base_path = self.project_path

    def tearDown(self) -> None:
        session.project_base_path = self.original_project_base_path
        self.temp_directory_context.cleanup()

    def test_walk_project_files_prunes_excluded_directories_without_descending(self) -> None:
        (self.project_path / 'src').mkdir()
        (self.project_path / 'src' / 'app.py').write_text('print(1)\n')
        (self.project_path / 'node_modules' / 'pkg').mkdir(parents=True)
        (self.project_path / 'node_modules' / 'pkg' / 'index.js').write_text('module.exports={}\n')

        visited_dirs: list[str] = []
        original_walk = __import__('os').walk

        def tracking_walk(top, *args, **kwargs):
            for dirpath, dirnames, filenames in original_walk(top, *args, **kwargs):
                visited_dirs.append(dirpath)
                yield dirpath, dirnames, filenames

        with mock.patch(
            'dandy.application.agent.intelligence.tools.file.scan.os.walk',
            side_effect=tracking_walk,
        ):
            files = list(walk_project_files(self.project_path))

        self.assertEqual([path.name for path in files], ['app.py'])
        self.assertFalse(any('node_modules' in d for d in visited_dirs))

    def test_read_text_aborts_on_binary_header_without_reading_rest(self) -> None:
        target = self.project_path / 'binary.dat'
        target.write_bytes(b'\x00' * 16 + b'x' * 32768)

        read_sizes: list[int] = []
        real_open = open

        class _TrackingFile:
            def __init__(self, inner) -> None:
                self._inner = inner

            def read(self, size: int = -1) -> bytes:
                read_sizes.append(size)
                return self._inner.read(size)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                self._inner.close()

        with mock.patch(
            'builtins.open', side_effect=lambda *a, **kw: _TrackingFile(real_open(*a, **kw))
        ):
            self.assertIsNone(read_text(target))

        self.assertEqual(read_sizes, [8192])

    def test_list_directory_recursive_skips_excluded_directories(self) -> None:
        (self.project_path / 'keep.py').write_text('ok\n')
        (self.project_path / 'node_modules' / 'dep').mkdir(parents=True)
        (self.project_path / 'node_modules' / 'dep' / 'huge.js').write_text('x\n')

        result = ListDirectoryTool().handle(path='', recursive=True)

        self.assertIn('keep.py', result)
        self.assertNotIn('node_modules', result)

    def test_read_file_refuses_binary_files(self) -> None:
        target = self.project_path / 'blob.bin'
        target.write_bytes(b'abc\x00def')

        result = ReadFileTool().handle(file_path='blob.bin')

        self.assertIn('appears to be binary', result)

    def test_read_file_treats_end_line_zero_as_unset_and_reports_total_lines(self) -> None:
        target = self.project_path / 'notes.txt'
        target.write_text('\n'.join(f'line {i}' for i in range(1, 11)) + '\n', encoding='utf-8')

        full_from_five = ReadFileTool().handle(file_path='notes.txt', start_line=5, end_line=0)
        self.assertIn('5 | line 5', full_from_five)
        self.assertIn('10 | line 10', full_from_five)

        inverted = ReadFileTool().handle(file_path='notes.txt', start_line=8, end_line=3)
        self.assertIn('10 lines', inverted)

    def test_search_files_merges_overlapping_and_adjacent_context_blocks(self) -> None:
        lines = [f'line {i}' for i in range(1, 11)]
        blocks = SearchFilesTool()._context_blocks(
            lines, [2, 3, 8], context=1, relative_path='a.py'
        )

        self.assertEqual(
            blocks,
            [
                'a.py:1: line 1',
                'a.py:2: line 2',
                'a.py:3: line 3',
                'a.py:4: line 4',
                '--',
                'a.py:7: line 7',
                'a.py:8: line 8',
                'a.py:9: line 9',
            ],
        )

    def test_search_files_stops_early_when_output_budget_exceeded(self) -> None:
        for index in range(30):
            (self.project_path / f'f{index:02d}.txt').write_text(
                '\n'.join(f'needle match line {i} ' + ('z' * 80) for i in range(20))
            )

        read_count = 0
        from dandy.application.agent.intelligence.tools.file import search_tool

        real_read_text_lines = search_tool.read_text_lines

        def counting_read(path: Path):
            nonlocal read_count
            read_count += 1
            return real_read_text_lines(path)

        with mock.patch.object(search_tool, 'read_text_lines', side_effect=counting_read):
            result = SearchFilesTool().handle(query='needle')

        self.assertIn('... (truncated)', result)
        self.assertLess(read_count, 30)

    def test_edit_file_refuses_oversized_file_without_reading(self) -> None:
        target = self.project_path / 'huge.txt'
        target.write_text('hello')

        fake_stat = mock.Mock(st_size=25 * 1024 * 1024)
        with (
            mock.patch.object(Path, 'stat', return_value=fake_stat),
            mock.patch.object(Path, 'is_file', return_value=True),
            mock.patch(
                'dandy.application.agent.intelligence.tools.file.edit_file_tool.read_from_file',
                side_effect=AssertionError('must not read oversized file'),
            ),
        ):
            result = EditFileTool().handle(
                file_path='huge.txt', old_string='hello', new_string='world'
            )

        self.assertIn('too large to edit', result)

    def test_search_and_replace_truncates_huge_reports(self) -> None:
        for index in range(700):
            (self.project_path / f'file_with_long_padding_name_{index:04d}.py').write_text(
                'OldSymbol\n'
            )

        result = SearchAndReplaceTool().handle(query='OldSymbol', replacement='NewSymbol')

        self.assertLess(len(result), OUTPUT_CHARACTER_LIMIT + 200)
        self.assertIn('... (truncated)', result)

    def test_media_tools_sniff_header_without_encoding_full_file(self) -> None:
        png_path = self.project_path / 'sample.png'
        png_path.write_bytes(b'\x89PNG\r\n\x1a\n' + b'\x00' * 1024)
        wav_path = self.project_path / 'sample.wav'
        wav_path.write_bytes(b'RIFF\x24\x00\x00\x00WAVEfmt ' + b'\x00' * 1024)

        with mock.patch(
            'dandy.shared.files.encode_file_to_base64',
            side_effect=AssertionError('must not encode entire media file'),
        ):
            image_result = ViewImageTool().handle(file_path='sample.png')
            audio_result = ListenAudioTool().handle(file_path='sample.wav')

        self.assertIn('image/png', image_result.text)
        self.assertIn('audio/wav', audio_result.text)

    def test_web_fetch_streams_and_caps_real_response_and_closes(self) -> None:
        chunks_emitted = 0

        class _StreamingRaw(io.BytesIO):
            def stream(self, amt=65536, decode_content=True):
                nonlocal chunks_emitted
                for _ in range(100):
                    chunks_emitted += 1
                    yield b'a' * amt

        response = requests.Response()
        response.status_code = 200
        response.url = 'https://example.com/large.txt'
        response.headers['content-type'] = 'text/plain; charset=utf-8'
        response.raw = _StreamingRaw()
        closed = False
        original_close = response.close

        def track_close() -> None:
            nonlocal closed
            closed = True
            original_close()

        response.close = track_close

        with mock.patch(
            'dandy.application.agent.intelligence.tools.web.fetch.requests.get',
            return_value=response,
        ) as mock_get:
            fetched = fetch_url('https://example.com/large.txt')

        self.assertTrue(mock_get.call_args.kwargs.get('stream'))
        self.assertEqual(len(fetched.body), WEB_FETCH_MAX_BYTES)
        self.assertEqual(chunks_emitted, (WEB_FETCH_MAX_BYTES + 65535) // 65536)
        self.assertLess(chunks_emitted, 100)
        self.assertTrue(closed)

    def test_web_fetch_decodes_non_utf8_response_without_charset_header(self) -> None:
        latin_payload = 'Caf\xe9 r\xe9sum\xe9 na\xefve'.encode('latin-1')

        class _LatinRaw(io.BytesIO):
            def stream(self, amt=65536, decode_content=True):
                yield latin_payload

        response = requests.Response()
        response.status_code = 200
        response.url = 'https://example.com/latin.txt'
        response.headers['content-type'] = 'text/plain'
        response.raw = _LatinRaw()

        with mock.patch(
            'dandy.application.agent.intelligence.tools.web.fetch.requests.get',
            return_value=response,
        ):
            fetched = fetch_url('https://example.com/latin.txt')

        self.assertIn('Café', fetched.body)
        self.assertNotIn('\ufffd', fetched.body)

    def test_web_fetch_rejects_binary_without_reading_body(self) -> None:
        response = requests.Response()
        response.status_code = 200
        response.url = 'https://example.com/archive.zip'
        response.headers['content-type'] = 'application/zip'
        response.iter_content = mock.Mock(side_effect=AssertionError('must not read binary body'))
        response.close = mock.Mock()

        with mock.patch(
            'dandy.application.agent.intelligence.tools.web.fetch.requests.get',
            return_value=response,
        ):
            with self.assertRaises(requests.RequestException):
                fetch_url('https://example.com/archive.zip')

        response.close.assert_called_once()
