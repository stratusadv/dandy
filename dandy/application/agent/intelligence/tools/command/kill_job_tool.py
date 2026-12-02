from typing import Any

from dandy.domain.tool.tool import BaseTool
from dandy.shared.jobs import job_registry


class KillJobTool(BaseTool):
    name = 'kill_job'
    description = (
        'Kill a background job started by run_command with background=True. '
        'A finished job reports its exit code instead; killing it again is a '
        'no-op.'
    )

    action_label = 'Stopping job'
    can_mutate_state = True

    timeout_seconds = 10

    def action_output(self, **kwargs: Any) -> str:
        return f'{kwargs["job_id"]}'

    def handle(self, job_id: str) -> str:
        job = job_registry.get(job_id)

        if job is None:
            known = ', '.join(job.job_id for job in job_registry.list_jobs()) or 'none'

            return f'Error: no background job "{job_id}". Known jobs: {known}.'

        if not job.running:
            return f'Job {job_id} already exited with code {job.exit_code}.'

        job.kill()

        return f'Killed job {job_id}.'
