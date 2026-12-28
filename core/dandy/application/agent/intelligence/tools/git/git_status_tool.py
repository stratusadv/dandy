from pathlib import Path
from typing import Any

from dandy.application.agent.session import session
from dandy.domain.tool.tool import BaseTool
from dandy.shared.cancellation import current_cancellation_token


class GitStatusTool(BaseTool):
    name = 'git_status'
    description = (
        'Show the current git working tree status using "git status --short". '
        'Returns one short line per changed, staged, or untracked file.'
    )

    action_label = 'Checking git status'

    timeout_seconds = 10

    def action_output(self, **_kwargs: Any) -> str | None:
        return 'for the working tree'

    @property
    def working_directory(self) -> Path:
        return session.project_base_path

    def handle(self) -> str:
        return self.run_subprocess(
            command=[
                'git',
                '-c',
                'core.fsmonitor=false',
                '-c',
                'core.pager=cat',
                '-c',
                'core.hooksPath=/dev/null',
                'status',
                '--short',
            ],
            stop_signal=current_cancellation_token(),
        )
