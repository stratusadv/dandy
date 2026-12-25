from typing import Any

from dandy.domain.tool.tool import BaseTool
from dandy.shared.jobs import job_registry


class JobOutputTool(BaseTool):
    name = 'job_output'
    description = (
        'Fetch the newest output of a background job started by run_command '
        'with background=True. Returns the last tail_lines lines of the '
        'job output plus whether the job is still running or has exited '
        '(with its exit code). Poll it again after a pause if the job is '
        'still running.'
    )

    action_label = 'Checking job'

    timeout_seconds = 10

    def action_output(self, **kwargs: Any) -> str:
        return f'{kwargs["job_id"]}'

    def handle(self, job_id: str, tail_lines: int = 50) -> str:
        job = job_registry.get(job_id)

        if job is None:
            known = ', '.join(job.job_id for job in job_registry.list_jobs()) or 'none'

            return f'Error: no background job "{job_id}". Known jobs: {known}.'

        status = (
            f'job {job_id}: running' if job.running else f'job {job_id}: exited {job.exit_code}'
        )

        return f'{status}\n\n{job.output_tail(max(1, min(tail_lines, 500)))}'
