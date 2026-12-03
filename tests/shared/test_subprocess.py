import contextlib
import os
import re
import signal
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest import TestCase

from dandy.shared.cancellation import StopSignal
from dandy.shared.subprocess import _BoundedStreamBuffer, run_subprocess
from dandy.shared.utils import OUTPUT_CHARACTER_LIMIT

CWD = Path.cwd()


class TestBoundedStreamBuffer(TestCase):
    def test_feed_trims_oldest_tail_chunk_without_over_evicting(self) -> None:
        buf = _BoundedStreamBuffer(head_limit=5, tail_limit=10)
        buf.feed('HEAD!')
        buf.feed('01234567')
        buf.feed('ABCDEF')

        text, omitted = buf.snapshot_text_and_omitted()

        self.assertEqual(text, 'HEAD!4567ABCDEF')
        self.assertEqual(omitted, 4)

    def test_feed_keeps_full_tail_across_many_large_chunks(self) -> None:
        buf = _BoundedStreamBuffer(head_limit=4, tail_limit=10)
        buf.feed('AAAA')
        buf.feed('111111111')
        buf.feed('222222222')
        buf.feed('333333333')

        text, omitted = buf.snapshot_text_and_omitted()

        self.assertEqual(text, 'AAAA2333333333')
        self.assertEqual(omitted, 17)


class TestRunSubprocess(TestCase):
    def run_python(self, code: str, timeout_seconds: int = 10) -> str:
        return run_subprocess(
            [sys.executable, '-c', code], cwd=CWD, timeout_seconds=timeout_seconds
        )

    def test_stdout_only(self) -> None:
        output = self.run_python('print("hello stdout")')

        self.assertEqual(output, 'Exit code: 0\nhello stdout\n')

    def test_stderr_only(self) -> None:
        output = self.run_python('import sys; sys.stderr.write("hello stderr")')

        self.assertEqual(output, 'Exit code: 0\nSTDERR:\nhello stderr')

    def test_stdout_and_stderr(self) -> None:
        output = self.run_python('import sys; print("out"); sys.stderr.write("err")')

        self.assertEqual(output, 'Exit code: 0\nSTDOUT:\nout\n\nSTDERR:\nerr')

    def test_non_zero_exit_code_is_reported(self) -> None:
        output = self.run_python('import sys; sys.exit(3)')

        self.assertTrue(output.startswith('Exit code: 3\n'))

    def test_timeout_returns_error_message(self) -> None:
        output = self.run_python('import time; time.sleep(30)', timeout_seconds=1)

        self.assertEqual(output, 'Error: command timed out after 1 seconds.')

    def test_timeout_with_detached_grandchild_holding_stdout_does_not_hang(self) -> None:
        if os.name != 'posix':
            self.skipTest('POSIX detached session grandchild test')

        with tempfile.TemporaryDirectory() as tmp_dir:
            pid_file = Path(tmp_dir, 'grandchild.pid')
            code = (
                'import subprocess, sys, time\n'
                'p = subprocess.Popen('
                '[sys.executable, "-c", "import time; time.sleep(15)"], '
                'start_new_session=True, close_fds=False)\n'
                f'open({str(pid_file)!r}, "w", encoding="utf-8").write(str(p.pid))\n'
                'time.sleep(15)\n'
            )

            started = time.monotonic()
            try:
                output = self.run_python(code, timeout_seconds=1)
            finally:
                if pid_file.exists():
                    with contextlib.suppress(OSError):
                        os.kill(int(pid_file.read_text(encoding='utf-8').strip()), signal.SIGKILL)

            elapsed = time.monotonic() - started
            self.assertEqual(output, 'Error: command timed out after 1 seconds.')
            self.assertLess(elapsed, 5.0)

    def test_os_error_returns_error_message(self) -> None:
        command = ['/nonexistent/binary/that/does/not/exist']
        output = run_subprocess(command, cwd=CWD, timeout_seconds=10)

        self.assertTrue(output.startswith('Error: failed to run command:'))

    def test_output_is_truncated_at_character_limit(self) -> None:
        output = self.run_python(f'print("a" * {OUTPUT_CHARACTER_LIMIT + 1000})')

        self.assertTrue(output.startswith('Exit code: 0\n'))
        body = output[len('Exit code: 0\n') :]
        omitted = re.search(r'\.\.\. \((\d+) characters omitted\) \.\.\.', body)
        self.assertIsNotNone(omitted)
        self.assertLessEqual(
            len(body),
            OUTPUT_CHARACTER_LIMIT + len(f'\n... ({omitted.group(1)} characters omitted) ...\n'),
        )

    def test_long_output_keeps_the_final_lines(self) -> None:
        code = (
            'for i in range(2000):'
            '\n    print(f"line {i} " + "x" * 30)'
            '\nprint("THE FAILURE SUMMARY")'
        )
        output = self.run_python(code)

        self.assertIn('line 0', output)
        self.assertIn('characters omitted', output)
        self.assertTrue(output.endswith('THE FAILURE SUMMARY\n'))

    def test_very_large_output_stays_bounded_and_keeps_both_ends(self) -> None:
        code = (
            'print("START_SENTINEL")\n'
            'chunk = ("middle line " + "y" * 80 + "\\n") * 500\n'
            'for _ in range(30):\n'
            '    print(chunk, end="")\n'
            'print("END_SENTINEL")\n'
        )
        output = self.run_python(code)

        self.assertIn('START_SENTINEL', output)
        self.assertIn('END_SENTINEL', output)
        self.assertIn('characters omitted', output)
        self.assertLess(len(output), OUTPUT_CHARACTER_LIMIT + 2000)

    def test_very_large_output_reports_accurate_total_omitted_characters(self) -> None:
        output = self.run_python(f'print("a" * {OUTPUT_CHARACTER_LIMIT * 15})')

        omitted_match = re.search(r'\.\.\. \((\d+) characters omitted\) \.\.\.', output)
        self.assertIsNotNone(omitted_match)
        omitted_count = int(omitted_match.group(1))
        # Total output is OUTPUT_CHARACTER_LIMIT * 15 + 1 chars and kept output is
        # OUTPUT_CHARACTER_LIMIT chars, so nearly all of it is reported as omitted.
        self.assertGreaterEqual(omitted_count, OUTPUT_CHARACTER_LIMIT * 13)

    def test_stop_signal_kills_a_long_running_command(self) -> None:
        stop_sig = StopSignal()
        threading.Timer(0.5, stop_sig.set).start()

        started = time.monotonic()
        output = run_subprocess(
            [sys.executable, '-c', 'import time; time.sleep(30)'],
            cwd=CWD,
            timeout_seconds=60,
            stop_signal=stop_sig,
        )
        elapsed = time.monotonic() - started

        self.assertEqual(output, 'Error: command stopped by user.')
        self.assertLess(elapsed, 10)

    def test_stop_signal_not_set_runs_to_completion(self) -> None:
        stop_sig = StopSignal()

        output = run_subprocess(
            [sys.executable, '-c', 'print("done")'],
            cwd=CWD,
            timeout_seconds=10,
            stop_signal=stop_sig,
        )

        self.assertEqual(output, 'Exit code: 0\ndone\n')
