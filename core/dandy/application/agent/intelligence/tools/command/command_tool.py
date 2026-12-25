from pathlib import Path
from typing import Any

from dandy.application.agent.session import session
from dandy.domain.tool.tool import BaseTool
from dandy.shared.cancellation import current_cancellation_token
from dandy.shared.jobs import job_registry


class RunCommandTool(BaseTool):
    name = 'run_command'
    description = (
        'Run a shell command inside the project directory and return its output. '
        'Commands already start in the project root, so do not prepend `cd` to it. '
        'The command runs without asking for confirmation. '
        'Use this to install dependencies, run tests, run linters, or build the project. '
        'The command can use shell features such as pipes and environment variables. '
        'Long output keeps its first lines and its final lines with an omission '
        'marker between them, so failure summaries always arrive. '
        'For a command expected to run longer than the timeout, set background to '
        'True: it starts immediately, this call returns a job id right away, and '
        'the job_output tool fetches its newest output while it runs or after it '
        'finishes (kill_job ends it early).'
    )

    action_label = 'Running'
    can_mutate_state = True
    can_affect_system = True

    timeout_seconds = 120
    use_shell = True

    @property
    def working_directory(self) -> Path:
        return session.project_base_path

    def action_output(self, **kwargs: Any) -> str:
        command = f'{kwargs["command"]}'

        if kwargs.get('background'):
            command += ' (background)'

        return command

    def handle(self, command: str, timeout_seconds: int = 120, background: bool = False) -> str:
        if background:
            try:
                job = job_registry.start(command, cwd=session.project_base_path)
            except OSError as error:
                return f'Error: failed to start background job: {error}'

            return (
                f'Started background job {job.job_id} (output log: {job.log_path}). '
                f"Check on it with job_output(job_id='{job.job_id}')."
            )

        return self.run_subprocess(
            command=command,
            timeout_seconds=timeout_seconds,
            stop_signal=current_cancellation_token(),
        )
