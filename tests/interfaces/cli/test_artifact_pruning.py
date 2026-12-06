import os
import tempfile
import time
from pathlib import Path
from unittest import TestCase, mock

from dandy.interfaces.cli.project_maintenance import prune_dandy_artifacts
from dandy.shared.constants import (
    ARTIFACT_MAX_AGE_DAYS,
    FLIGHT_DUMP_FILE_LIMIT,
    JOB_LOG_MAX_AGE_HOURS,
)


def _backdate(path: Path, age_days: float) -> None:
    stamp = time.time() - age_days * 24 * 60 * 60
    os.utime(path, (stamp, stamp))


class TestPruneDandyArtifacts(TestCase):
    def setUp(self) -> None:
        self.temp_directory_context = tempfile.TemporaryDirectory()
        self.project_path = Path(self.temp_directory_context.name)
        self.addCleanup(self.temp_directory_context.cleanup)
        self.dandy_path = self.project_path / '.dandy'

    def _file(self, relative: str, age_days: float = 0.0) -> Path:
        path = self.project_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('payload')

        if age_days:
            _backdate(path, age_days)

        return path

    def _stale(self) -> float:
        return ARTIFACT_MAX_AGE_DAYS + 1

    def test_stale_attachments_and_screenshots_are_dropped(self) -> None:
        stale_attachment = self._file('.dandy/attachments/old.csv', self._stale())
        fresh_attachment = self._file('.dandy/attachments/new.csv')
        stale_screenshot = self._file('.dandy/browser/screenshots/old.png', self._stale())
        fresh_screenshot = self._file('.dandy/browser/screenshots/new.png')

        removed = prune_dandy_artifacts(self.project_path)

        self.assertFalse(stale_attachment.exists())
        self.assertTrue(fresh_attachment.exists())
        self.assertFalse(stale_screenshot.exists())
        self.assertTrue(fresh_screenshot.exists())
        self.assertEqual(removed['attachments'], 1)
        self.assertEqual(removed['screenshots'], 1)

    def test_stale_browser_profiles_are_dropped_whole(self) -> None:
        stale_profile = self._file('.dandy/browser/profile-old/DevToolsActivePort')
        fresh_profile = self._file('.dandy/browser/profile-new/DevToolsActivePort')
        _backdate(stale_profile.parent, self._stale())

        prune_dandy_artifacts(self.project_path)

        self.assertFalse(stale_profile.parent.exists())
        self.assertTrue(fresh_profile.parent.exists())

    def test_flight_dumps_beyond_the_limit_are_dropped_newest_survive(self) -> None:
        oldest = [
            self._file(f'.dandy/logs/flight-session-a{i}.json', self._stale()) for i in range(3)
        ]
        newest = [
            self._file(f'.dandy/logs/flight-session-b{i}.json')
            for i in range(FLIGHT_DUMP_FILE_LIMIT)
        ]
        error_log = self._file('.dandy/logs/errors.log', self._stale())

        prune_dandy_artifacts(self.project_path)

        for path in oldest:
            self.assertFalse(path.exists())
        for path in newest:
            self.assertTrue(path.exists())
        self.assertTrue(error_log.exists())

    def test_flight_dumps_over_the_limit_are_pruned_even_when_fresh(self) -> None:
        dumps = [
            self._file(f'.dandy/logs/flight-session-c{i}.json')
            for i in range(FLIGHT_DUMP_FILE_LIMIT + 3)
        ]

        prune_dandy_artifacts(self.project_path)

        self.assertEqual(sum(1 for path in dumps if path.exists()), FLIGHT_DUMP_FILE_LIMIT)

    def test_missing_directories_are_fine(self) -> None:
        removed = prune_dandy_artifacts(self.project_path)

        self.assertEqual(
            removed,
            {
                'attachments': 0,
                'mcp_resources': 0,
                'browser_profiles': 0,
                'screenshots': 0,
                'flight_dumps': 0,
            },
        )

    def test_a_failing_sweep_never_raises(self) -> None:
        self._file('.dandy/attachments/old.csv', self._stale())

        with mock.patch(
            'dandy.interfaces.cli.project_maintenance._prune_files',
            side_effect=OSError('permission denied'),
        ):
            removed = prune_dandy_artifacts(self.project_path)

        self.assertEqual(removed['attachments'], 0)

    def test_a_stale_directory_only_profile_is_removed(self) -> None:
        profile = self.project_path / '.dandy' / 'browser' / 'profile-old'
        profile.mkdir(parents=True)
        _backdate(profile, self._stale())

        prune_dandy_artifacts(self.project_path)

        self.assertFalse(profile.exists())


class TestJobLogSweep(TestCase):
    def test_stale_logs_in_the_shared_directory_are_dropped(self) -> None:
        from dandy.shared.jobs import job_registry

        with tempfile.TemporaryDirectory() as temp_name:
            jobs_directory = Path(temp_name, 'dandy-jobs')
            jobs_directory.mkdir()
            stale = jobs_directory / '99999-1-1-job-1.log'
            stale.write_text('old')
            stamp = time.time() - (JOB_LOG_MAX_AGE_HOURS + 1) * 60 * 60
            os.utime(stale, (stamp, stamp))
            fresh = jobs_directory / '99999-1-1-job-2.log'
            fresh.write_text('new')

            with (
                mock.patch('dandy.shared.jobs.gettempdir', return_value=temp_name),
                mock.patch.object(job_registry, '_swept', False),
            ):
                job_registry._directory()

            self.assertFalse(stale.exists())
            self.assertTrue(fresh.exists())

    def test_the_sweep_runs_once_per_process(self) -> None:
        from dandy.shared.jobs import job_registry

        with tempfile.TemporaryDirectory() as temp_name:
            jobs_directory = Path(temp_name, 'dandy-jobs')
            jobs_directory.mkdir()

            with mock.patch('dandy.shared.jobs.gettempdir', return_value=temp_name):
                job_registry._swept = False
                job_registry._directory()
                stale = jobs_directory / '99999-1-1-job-1.log'
                stale.write_text('old')
                stamp = time.time() - (JOB_LOG_MAX_AGE_HOURS + 1) * 60 * 60
                os.utime(stale, (stamp, stamp))
                job_registry._directory()

            self.assertTrue(stale.exists())
