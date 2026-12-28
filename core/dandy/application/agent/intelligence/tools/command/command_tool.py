import re
from pathlib import Path
from typing import Any

from dandy.application.agent.session import session
from dandy.domain.tool.tool import BaseTool
from dandy.shared.cancellation import current_cancellation_token
from dandy.shared.jobs import job_registry

_LEADING_CD_PATTERN = re.compile(
    r'^\s*cd\s+(?:--\s+)?'
    r'(?P<target>"(?:\\.|[^"\\])*"|\'[^\']*\'|(?:\\.|[^\s;&|\\])+)'
    r'\s*(?:&&|;)\s*(?P<rest>.+)$',
    re.DOTALL,
)
_MIN_COMMAND_TIMEOUT_SECONDS = 1
_MAX_COMMAND_TIMEOUT_SECONDS = 600


def _unquote_cd_target(raw_target: str) -> str:
    if len(raw_target) >= 2 and raw_target[0] == "'" and raw_target[-1] == "'":
        return raw_target[1:-1]
    if len(raw_target) >= 2 and raw_target[0] == '"' and raw_target[-1] == '"':
        return raw_target[1:-1].replace(r'\"', '"')
    return raw_target.replace(r'\ ', ' ')


def _strip_redundant_project_cd(command: str, project_root: Path) -> str:
    match = _LEADING_CD_PATTERN.match(command)
    if match is None:
        return command

    remaining_command = match.group('rest').strip()
    if not remaining_command:
        return command

    target_text = _unquote_cd_target(match.group('target'))
    if not target_text:
        return command

    try:
        resolved_root = project_root.resolve()
        target_path = Path(target_text).expanduser()
        if not target_path.is_absolute():
            target_path = resolved_root / target_path
        resolved_target = target_path.resolve()
    except (OSError, RuntimeError, ValueError):
        return command

    if resolved_target == resolved_root:
        return remaining_command

    return command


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
    is_dangerous = True

    timeout_seconds = 120
    use_shell = True

    @property
    def working_directory(self) -> Path:
        return session.project_base_path

    def action_output(self, **kwargs: Any) -> str:
        command = _strip_redundant_project_cd(f'{kwargs["command"]}', self.working_directory)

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

        clamped_timeout = max(
            _MIN_COMMAND_TIMEOUT_SECONDS, min(int(timeout_seconds), _MAX_COMMAND_TIMEOUT_SECONDS)
        )
        return self.run_subprocess(
            command=command,
            timeout_seconds=clamped_timeout,
            stop_signal=current_cancellation_token(),
        )
