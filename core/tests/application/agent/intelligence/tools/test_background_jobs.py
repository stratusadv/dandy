import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from dandy.application.agent.intelligence.tools.command.command_tool import RunCommandTool
from dandy.application.agent.intelligence.tools.command.job_output_tool import JobOutputTool
from dandy.application.agent.intelligence.tools.command.kill_job_tool import KillJobTool
from dandy.application.agent.session import session
from dandy.shared.jobs import JOB_REGISTRY_LIMIT, JobRegistry


def wait_until(predicate, timeout_seconds=10) -> bool:
    deadline = time.monotonic() + timeout_seconds

    while time.monotonic() < deadline:
        if predicate():
            return True

        time.sleep(0.05)

    return False


class TestJobRegistry(TestCase):
    def setUp(self) -> None:
        self.registry = JobRegistry()
        self.temp_directory_context = TemporaryDirectory()
        self.project = Path(self.temp_directory_context.name)

    def tearDown(self) -> None:
        for job in self.registry.list_jobs():
            job.kill()

        self.temp_directory_context.cleanup()

    def test_job_runs_and_reports_output_and_exit_code(self) -> None:
        job = self.registry.start('echo hello from the job', cwd=self.project)

        self.assertTrue(wait_until(lambda: not job.running))

        self.assertEqual(job.exit_code, 0)
        self.assertEqual(job.output_tail(10), 'hello from the job')

    def test_registry_evicts_oldest_beyond_limit(self) -> None:
        for index in range(JOB_REGISTRY_LIMIT + 5):
            self.registry.start(f'echo {index}', cwd=self.project)

        jobs = self.registry.list_jobs()

        self.assertEqual(len(jobs), JOB_REGISTRY_LIMIT)
        self.assertIsNone(self.registry.get('1'))
        self.assertIsNotNone(self.registry.get('6'))

    def test_kill_stops_a_long_job(self) -> None:
        job = self.registry.start('sleep 30', cwd=self.project)

        self.assertTrue(job.running)

        job.kill()

        self.assertFalse(job.running)


class TestBackgroundRunCommandTools(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = TemporaryDirectory()
        self.original_project_base_path = session.project_base_path
        session.project_base_path = Path(self.temp_directory_context.name)

    def tearDown(self) -> None:
        session.project_base_path = self.original_project_base_path
        self.temp_directory_context.cleanup()

    def _start(self, command: str) -> str:
        result = RunCommandTool().handle(command=command, background=True)

        self.assertIn('Started background job', result)

        return result.split('job ')[1].split(' ')[0]

    def test_background_run_reports_a_job_id_immediately(self) -> None:
        job_id = self._start('sleep 30')
        self.addCleanup(KillJobTool().handle, job_id)

        self.assertTrue(job_id.isdigit())

    def test_job_output_waits_for_completion(self) -> None:
        job_id = self._start('echo step one; echo step two')

        self.assertTrue(
            wait_until(
                lambda: 'exited' in JobOutputTool().handle(job_id=job_id), timeout_seconds=15
            )
        )

        output = JobOutputTool().handle(job_id=job_id)

        self.assertIn('exited 0', output)
        self.assertIn('step one', output)
        self.assertIn('step two', output)

    def test_job_output_unknown_job_lists_known_ones(self) -> None:
        result = JobOutputTool().handle(job_id='999999')

        self.assertIn('no background job "999999"', result)

    def test_kill_job_stops_and_reports(self) -> None:
        job_id = self._start('sleep 30')

        killed = KillJobTool().handle(job_id=job_id)

        self.assertEqual(killed, f'Killed job {job_id}.')

        again = KillJobTool().handle(job_id=job_id)

        self.assertIn('already exited', again)

    def test_kill_job_unknown(self) -> None:
        result = KillJobTool().handle(job_id='999999')

        self.assertIn('no background job "999999"', result)
