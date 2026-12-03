import gc
import http.client
import io
import json
import threading
import time
import weakref
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock
from urllib.parse import urlparse

from blessed import Terminal
from blessed.keyboard import Keystroke

from dandy.application.agent.cli.cli_agent import CliAgent
from dandy.application.agent.session import session
from dandy.application.agent.session_store import SessionStore
from dandy.domain.skill.skill import BaseSkill
from dandy.domain.tool.beat import StoryBeat
from dandy.interfaces.cli.cli import DandyCli
from dandy.interfaces.cli.tui.banner import session_banner_line, skills_banner_line
from dandy.interfaces.cli.tui.escape_tracker import EscapeTracker
from dandy.interfaces.cli.tui.highlight import highlight_code
from dandy.interfaces.cli.tui.highlight.highlighter import _TERM_STYLES_CACHE
from dandy.interfaces.cli.tui.input_buffer import InputBuffer
from dandy.interfaces.cli.tui.input_history import INPUT_HISTORY_MAX_ENTRY_CHARS, InputHistory
from dandy.interfaces.cli.tui.input_keys import KeyRouter
from dandy.interfaces.cli.tui.markdown import MarkdownRenderer
from dandy.interfaces.cli.tui.printer import Printer
from dandy.interfaces.cli.tui.story_progress import StoryProgress
from dandy.interfaces.cli.tui.text import linkify_file_paths
from dandy.interfaces.cli.tui.tui import tui
from dandy.interfaces.cli.webview import _TEMPLATE_PATH, WEBVIEW_HOST, WebviewServer
from dandy.shared.cancellation import StopSignal
from dandy.shared.cancellation import stop_signal as global_stop_signal
from dandy.shared.interaction import QuestionGate


class _DemoSkill(BaseSkill):
    name = 'demo'
    description = 'desc'
    instructions = 'do it'


def _reference_fit_column_widths(
    natural_widths: list[int], available: int, expand_column: int | None = None
) -> list[int]:
    widths = list(natural_widths)

    while sum(widths) > available:
        widest = max(range(len(widths)), key=widths.__getitem__)
        if widths[widest] <= 1:
            break
        widths[widest] -= 1

    if expand_column is not None and 0 <= expand_column < len(widths) and sum(widths) < available:
        widths[expand_column] += available - sum(widths)

    return widths


class TestHighlightAndMarkdownPerformance(TestCase):
    def test_highlight_style_cache_reuses_and_releases_terminal(self) -> None:
        term = Terminal(kind='xterm-256color', force_styling=True, stream=io.StringIO())
        term_ref = weakref.ref(term)

        highlight_code(['x = 1'], 'python', term)
        cached_first = _TERM_STYLES_CACHE.get(term)
        self.assertIsNotNone(cached_first)

        highlight_code(['y = 2'], 'python', term)
        self.assertIs(_TERM_STYLES_CACHE.get(term), cached_first)

        del term
        gc.collect()
        self.assertIsNone(term_ref())

    def test_highlight_tolerates_unhashable_and_non_weakrefable_terminal_stubs(self) -> None:
        class _UnhashableTerm:
            __hash__ = None  # type: ignore[assignment]
            grey = staticmethod(lambda s: s)
            green = staticmethod(lambda s: s)
            purple = staticmethod(lambda s: s)
            cyan = staticmethod(lambda s: s)
            blue = staticmethod(lambda s: s)
            yellow = staticmethod(lambda s: s)

        class _NoWeakrefTerm:
            __slots__ = ()
            grey = staticmethod(lambda s: s)
            green = staticmethod(lambda s: s)
            purple = staticmethod(lambda s: s)
            cyan = staticmethod(lambda s: s)
            blue = staticmethod(lambda s: s)
            yellow = staticmethod(lambda s: s)

        for stub in (_UnhashableTerm(), _NoWeakrefTerm()):
            self.assertEqual(highlight_code(['x = 1'], 'python', stub), ['x = 1'])

    def test_highlight_patterns_stay_linear_on_adversarial_unclosed_inputs(self) -> None:
        term = Terminal(kind='xterm-256color', force_styling=True, stream=io.StringIO())
        payload = 'a' * 15_000
        cases = [
            ('python', [f'"{payload}', f"'{payload}", '0' * 15_000]),
            ('javascript', [f'/* {payload}', f'"{payload}']),
            ('css', [f'/* {payload}', f'{"a-" * 5_000}']),
            ('env', [f'{"A_" * 5_000}', f'"{payload}']),
            ('hcl', [f'/* {payload}', f'{"key_" * 3_000}']),
            ('html', [f'<!-- {"-" * 10_000}', f'<div {"a" * 10_000}']),
            ('toml', [f'"""{payload}', f"'''{payload}", f'{"a." * 5_000}']),
            ('yaml', [f'{"a-" * 5_000}', f'"{payload}']),
            ('sql', [f'/* {payload}', f"'{payload}", f'"{payload}']),
            ('lua', [f'--[[{payload}', f'[[{payload}']),
            ('powershell', [f'<#{"#" * 10_000}', f'${payload}']),
            ('markdown', [f'`{payload}', f'**{payload}', f'[{payload}]({payload}']),
        ]

        start = time.perf_counter()
        for lang, lines in cases:
            rendered = highlight_code(lines, lang, term)
            self.assertEqual(len(rendered), len(lines))
        elapsed = time.perf_counter() - start
        self.assertLess(elapsed, 1.0)

    def test_markdown_and_linkify_stay_linear_on_adversarial_inputs(self) -> None:
        term = Terminal(kind='xterm-256color', force_styling=True, stream=io.StringIO())
        renderer = MarkdownRenderer(term, width=80)
        blob = 'x' * 15_000
        adversarial_lines = [
            f'`{blob}',
            f'**{blob}',
            f'~~{blob}',
            f'_{blob}',
            f'[{blob}]({blob}',
            f'<span {blob}',
        ]

        start = time.perf_counter()
        styled = [renderer._apply_inline(line) for line in adversarial_lines]
        linkified = linkify_file_paths('.' + '1' * 15_000 + ' src/app.py')
        elapsed = time.perf_counter() - start

        self.assertEqual(len(styled), len(adversarial_lines))
        self.assertIn('src/app.py', linkified)
        self.assertLess(elapsed, 0.2)

    def test_fit_column_widths_matches_reference_and_handles_huge_widths(self) -> None:
        cases = [
            ([10, 10, 10], 26, None),
            ([5, 10, 8], 17, None),
            ([8, 10, 5], 18, None),
            ([10, 0, 5], 1, None),
            ([10, 10, 5], 21, None),
            ([10, 10, 5], 20, None),
            ([4, 6, 8], 50, 1),
            ([1, 1, 1], 2, None),
            ([], 10, None),
        ]
        for natural, available, expand in cases:
            with self.subTest(natural=natural, available=available, expand=expand):
                self.assertEqual(
                    MarkdownRenderer._fit_column_widths(natural, available, expand),
                    _reference_fit_column_widths(natural, available, expand),
                )

        start = time.perf_counter()
        fitted = MarkdownRenderer._fit_column_widths([1_000_000, 1_000_000, 1_000_000], 80)
        elapsed = time.perf_counter() - start
        self.assertEqual(fitted, [26, 27, 27])
        self.assertLess(elapsed, 0.05)

    def test_markdown_render_caches_terminal_width_once_per_render(self) -> None:
        term = Terminal(kind='xterm-256color', force_styling=True, stream=io.StringIO())
        renderer = MarkdownRenderer(term)

        with mock.patch.object(
            Terminal, 'width', new_callable=mock.PropertyMock, return_value=80
        ) as mock_width:
            renderer.render('# Heading\n\nParagraph text.\n\n- item 1\n- item 2\n\n---')

        self.assertEqual(mock_width.call_count, 1)


class TestTuiRuntimePerformance(TestCase):
    def test_story_progress_heading_lookup_and_skip_unchanged_ticks(self) -> None:
        term = Terminal(kind='xterm-256color', force_styling=True, stream=io.StringIO())
        progress = StoryProgress(term)

        beats = [
            StoryBeat(label='Reading' if idx % 2 == 0 else 'Editing', description=f'file_{idx}.py')
            for idx in range(1500)
        ]
        for beat in beats:
            progress.update(beat)

        start = time.perf_counter()
        for beat in beats:
            self.assertTrue(progress._needs_heading(beat))
        self.assertLess(time.perf_counter() - start, 0.5)

        # Pushing the same StoryBeat instance twice preserves its first index.
        dup_progress = StoryProgress(term)
        first_beat = StoryBeat(label='Reading', description='same.py')
        dup_progress.update(first_beat)
        dup_progress.update(first_beat)
        self.assertTrue(dup_progress._needs_heading(first_beat))

        progress2 = StoryProgress(term)
        beat = StoryBeat(label='Reading', description='src/a.py')
        progress2.update(beat)

        with (
            mock.patch(
                'dandy.interfaces.cli.tui.story_progress.thinking_phrase',
                side_effect=['First phrase', 'Second phrase'],
            ),
            mock.patch(
                'dandy.interfaces.cli.tui.story_progress.perf_counter',
                side_effect=[0.0, 0.5, 1.0, 4.0],
            ),
        ):
            first = progress2.tick_frame(skip_unchanged=True)
            second = progress2.tick_frame(skip_unchanged=True)
            progress2.invalidate_live_frame_cache()
            third = progress2.tick_frame(skip_unchanged=True)
            fourth = progress2.tick_frame(skip_unchanged=True)

        self.assertIn('First phrase', first)
        self.assertEqual(second, '')
        self.assertIn('First phrase', third)
        self.assertIn('Second phrase', fourth)

    def test_printer_run_timed_task_cleans_up_worker_on_handler_error(self) -> None:
        term = Terminal(kind='xterm-256color', force_styling=True, stream=io.StringIO())
        printer = Printer(term)
        stop_signal = StopSignal()
        gate = QuestionGate()
        worker_done = threading.Event()

        def work(_update: object) -> str:
            try:
                return gate.ask('Continue?', ['yes', 'no'], stop_signal)
            finally:
                worker_done.set()

        def failing_handler(_question: str, _choices: list[str]) -> str | None:
            raise KeyboardInterrupt

        with (
            mock.patch.object(term, 'cbreak'),
            mock.patch('dandy.interfaces.cli.tui.printer.sleep'),
            mock.patch('sys.stdout', new_callable=io.StringIO),
        ):
            with self.assertRaises(KeyboardInterrupt):
                printer.run_timed_task(
                    'task',
                    work,
                    stop_signal=stop_signal,
                    question_gate=gate,
                    question_handler=failing_handler,
                )

        self.assertTrue(stop_signal.is_set())
        self.assertTrue(worker_done.wait(timeout=1.0))

    def test_printer_output_skips_sleep_on_non_tty(self) -> None:
        term = Terminal(kind='xterm-256color', force_styling=True, stream=io.StringIO())
        printer = Printer(term)

        with (
            mock.patch('dandy.interfaces.cli.tui.printer.sleep') as mock_sleep,
            mock.patch('sys.stdout', new_callable=io.StringIO),
        ):
            printer.output('\n'.join(f'line {i}' for i in range(50)))

        mock_sleep.assert_not_called()

    def test_input_buffer_linear_ops_and_paste_index_integrity(self) -> None:
        term = Terminal(kind='xterm-256color', force_styling=True, stream=io.StringIO())
        buf = InputBuffer(term, paste_display=lambda _: '[P]')

        start = time.perf_counter()
        buf.replace('a' * 4000 + ' ' + 'b' * 4000)
        self.assertEqual(len(buf), 8001)
        self.assertEqual(buf.block_count, 8001)
        self.assertTrue(buf.move_to_row(10, prefix_cells=2, width=80))
        self.assertTrue(buf.kill_to_start())
        buf.home()
        self.assertTrue(buf.move_word_right())
        self.assertTrue(buf.delete_word_left())
        self.assertTrue(buf.kill_to_end())
        self.assertLess(time.perf_counter() - start, 0.5)

        # Verify paste-block tracking survives range deletions cleanly.
        buf.clear()
        for ch in 'ab ':
            buf.insert(ch)
        buf.insert_paste('PASTE_ONE')
        for ch in ' cd ':
            buf.insert(ch)
        buf.insert_paste('PASTE_TWO')
        buf.home()
        buf.move_right()
        buf.move_right()
        buf.move_right()
        buf.kill_to_start()
        self.assertEqual(buf.display(), '[P] cd [P]')

    def test_input_buffer_move_to_row_navigates_grapheme_emoji_clusters(self) -> None:
        term = Terminal(kind='xterm-256color', force_styling=True, stream=io.StringIO())
        for text in ('❤️' * 10 + 'tail', '👨‍👩‍👧' * 8 + 'tail'):
            with self.subTest(text=text):
                buf = InputBuffer(term)
                buf.replace(text)
                width = 10
                prefix_cells = 2
                total_rows = buf.visual_line_count(prefix_cells, width)
                self.assertGreater(total_rows, 1)

                row, _ = buf.cursor_position(prefix_cells, width)
                self.assertEqual(row, total_rows - 1)
                self.assertTrue(buf.move_to_row(0, prefix_cells, width))
                moved_row, _ = buf.cursor_position(prefix_cells, width)
                self.assertEqual(moved_row, 0)

    def test_key_router_batches_fragmented_bracketed_paste_into_single_redraw(self) -> None:
        term = Terminal(kind='xterm-256color', force_styling=True, stream=io.StringIO())
        buf = InputBuffer(term, paste_display=lambda _: '[PASTE]')
        history = InputHistory()
        tracker = EscapeTracker()
        redraw_count = 0

        def on_change() -> None:
            nonlocal redraw_count
            redraw_count += 1

        router = KeyRouter(
            term=term,
            buffer=buf,
            history=history,
            escape_tracker=tracker,
            prefix_cells=lambda: 2,
            width=lambda: 80,
            on_change=on_change,
        )

        class _Seq:
            def __init__(self, text: str, name: str | None) -> None:
                self._text = text
                self.name = name
                self.is_sequence = name is not None

            def __str__(self) -> str:
                return self._text

            def __bool__(self) -> bool:
                return bool(self._text)

        router.feed(_Seq('\x1b', 'KEY_ESCAPE'))
        router.feed(_Seq('[200~', 'CSI'))
        for _ in range(500):
            router.feed(Keystroke('x'))
        self.assertEqual(redraw_count, 0)

        router.feed(_Seq('\x1b', 'KEY_ESCAPE'))
        router.feed(_Seq('[201~', 'CSI'))
        self.assertEqual(redraw_count, 1)
        self.assertEqual(buf.text, 'x' * 500)
        self.assertEqual(buf.block_count, 1)

        # Nested PASTE_START_MARKER must flush existing buffered paste chunks rather than drop them.
        buf.clear()
        router.feed(_Seq('\x1b', 'KEY_ESCAPE'))
        router.feed(_Seq('[200~', 'CSI'))
        for ch in 'first':
            router.feed(Keystroke(ch))
        router.feed(_Seq('\x1b', 'KEY_ESCAPE'))
        router.feed(_Seq('[200~', 'CSI'))
        for ch in 'second':
            router.feed(Keystroke(ch))
        router.feed(_Seq('\x1b', 'KEY_ESCAPE'))
        router.feed(_Seq('[201~', 'CSI'))
        self.assertEqual(buf.text, 'firstsecond')

    def test_input_history_caps_oversized_entries_on_push_and_load(self) -> None:
        with TemporaryDirectory() as tmp_dir:
            storage = Path(tmp_dir, 'history.json')
            history = InputHistory()
            history.attach_storage(storage)

            huge = 'z' * (INPUT_HISTORY_MAX_ENTRY_CHARS + 5000)
            history.push(huge)
            self.assertEqual(len(history.entries[0]), INPUT_HISTORY_MAX_ENTRY_CHARS)

            storage.write_text(json.dumps([huge]), encoding='utf-8')
            reloaded = InputHistory()
            reloaded.attach_storage(storage)
            self.assertEqual(len(reloaded.entries[0]), INPUT_HISTORY_MAX_ENTRY_CHARS)


class TestWebviewAndCliLifecyclePerformance(TestCase):
    def test_webview_streams_files_caches_html_and_prunes_deleted_sessions(self) -> None:
        with TemporaryDirectory() as tmp_dir:
            project_path = Path(tmp_dir).resolve()
            dandy_dir = project_path / '.dandy'
            sessions_dir = dandy_dir / 'agent' / 'sessions'
            sessions_dir.mkdir(parents=True)

            session_file = sessions_dir / '2026-12-01-12-00-demo.json'
            session_file.write_text(
                json.dumps({'name': 'demo', 'session': {'messages': []}}), encoding='utf-8'
            )
            big_file = dandy_dir / 'blob.bin'
            payload = b'0123456789abcdef' * 8192
            big_file.write_bytes(payload)

            with (
                mock.patch(
                    'dandy.interfaces.cli.webview.render_webview_html',
                    return_value='<html>ok</html>',
                ) as mock_render_html,
                mock.patch.object(
                    Path, 'read_bytes', side_effect=AssertionError('must stream, not read_bytes')
                ),
                WebviewServer(project_path) as server,
            ):
                assert server.url is not None
                parsed = urlparse(server.url)
                headers = {'X-Dandy-Token': server.token}

                for _ in range(2):
                    conn = http.client.HTTPConnection(
                        parsed.hostname or WEBVIEW_HOST, parsed.port, timeout=5
                    )
                    try:
                        conn.request('GET', '/', headers=headers)
                        resp = conn.getresponse()
                        self.assertEqual(resp.status, 200)
                        self.assertEqual(resp.read(), b'<html>ok</html>')
                    finally:
                        conn.close()

                self.assertEqual(mock_render_html.call_count, 1)

                conn = http.client.HTTPConnection(
                    parsed.hostname or WEBVIEW_HOST, parsed.port, timeout=5
                )
                try:
                    conn.request('GET', '/api/file?path=blob.bin', headers=headers)
                    resp = conn.getresponse()
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(resp.read(), payload)
                finally:
                    conn.close()

                server.build_index_payload()
                self.assertIn('agent/sessions/2026-12-01-12-00-demo.json', server._summary_cache)

                session_file.unlink()
                server.build_index_payload()
                self.assertNotIn('agent/sessions/2026-12-01-12-00-demo.json', server._summary_cache)

            self.assertEqual(server._summary_cache, {})

    def test_webview_template_tracks_and_revokes_object_urls_and_keydown_listener(self) -> None:
        template = _TEMPLATE_PATH.read_text(encoding='utf-8')
        self.assertIn('URL.revokeObjectURL', template)
        self.assertIn('function createTrackedObjectUrl', template)
        self.assertIn('function clearAccessKeydown', template)
        self.assertIn("window.addEventListener('pagehide', revokeObjectUrls)", template)
        self.assertEqual(template.count('URL.createObjectURL('), 1)

    def test_banner_avoids_double_session_and_skill_scans(self) -> None:
        with TemporaryDirectory() as tmp_dir:
            project_path = Path(tmp_dir)
            store = SessionStore.for_project(project_path)

            with mock.patch.object(store, 'list_sessions', return_value=[]) as mock_list:
                self.assertIn('none yet', session_banner_line(store))
            mock_list.assert_called_once()

            dummy_skill = _DemoSkill()
            with mock.patch(
                'dandy.interfaces.cli.tui.banner.load_cli_skills',
                side_effect=AssertionError('must not re-scan when skills are supplied'),
            ):
                line = skills_banner_line(project_path, skills=[dummy_skill])
            self.assertIn('1 loaded', line)

    def test_printer_welcome_consumes_cached_skills_so_subsequent_calls_scan_fresh(self) -> None:
        with TemporaryDirectory() as tmp_dir:
            project_path = Path(tmp_dir)
            original_path = session.project_base_path
            session.project_base_path = project_path
            try:
                term = Terminal(kind='xterm-256color', force_styling=True, stream=io.StringIO())
                printer = Printer(term)
                printer.set_loaded_skills(project_path, [_DemoSkill()])

                with (
                    mock.patch('sys.stdout', new_callable=io.StringIO),
                    mock.patch(
                        'dandy.interfaces.cli.tui.banner.load_cli_skills', return_value=([], [])
                    ) as mock_scan,
                ):
                    printer.welcome()
                    self.assertEqual(mock_scan.call_count, 0)
                    self.assertIsNone(printer._cached_skills)

                    printer.welcome()
                    self.assertEqual(mock_scan.call_count, 1)
            finally:
                session.project_base_path = original_path

    def test_cli_agent_and_cli_close_release_browser_and_jobs(self) -> None:
        with (
            mock.patch('dandy.application.agent.cli.cli_agent.browser_session') as mock_browser,
            mock.patch('dandy.application.agent.cli.cli_agent.job_registry') as mock_jobs,
        ):
            agent = CliAgent()
            agent.close()

        mock_browser.close.assert_called_once()
        mock_jobs.kill_all.assert_called_once()

    def test_dandy_cli_loads_skills_once_across_init_and_welcome_and_closes_on_exit(self) -> None:
        with TemporaryDirectory() as tmp_dir:
            project_path = Path(tmp_dir)
            original_path = session.project_base_path
            session.project_base_path = project_path
            try:
                with (
                    mock.patch(
                        'dandy.interfaces.cli.cli.load_cli_skills', return_value=([], [])
                    ) as mock_cli_load,
                    mock.patch(
                        'dandy.interfaces.cli.tui.banner.load_cli_skills',
                        side_effect=AssertionError('welcome should reuse startup skills'),
                    ),
                    mock.patch.object(tui, 'get_user_input', return_value=None),
                    mock.patch('sys.stdout', new_callable=io.StringIO),
                    mock.patch(
                        'dandy.application.agent.cli.cli_agent.browser_session'
                    ) as mock_browser,
                    mock.patch('dandy.application.agent.cli.cli_agent.job_registry') as mock_jobs,
                ):
                    cli = DandyCli()
                    cli.run()

                mock_cli_load.assert_called_once_with(project_path)
                mock_browser.close.assert_called_once()
                mock_jobs.kill_all.assert_called_once()
                self.assertIsNone(tui.printer._cached_skills)
            finally:
                global_stop_signal.clear()
                tui.printer.clear_loaded_skills()
                session.project_base_path = original_path
