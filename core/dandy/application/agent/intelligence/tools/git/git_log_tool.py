from pathlib import Path
from typing import Any

from dandy.application.agent.session import session
from dandy.domain.tool.tool import BaseTool
from dandy.shared.cancellation import current_cancellation_token


class GitLogTool(BaseTool):
    name = 'git_log'
    description = (
        'Show recent git commit history using "git log --oneline". '
        'Returns up to limit commits (newest first), optionally filtered to '
        'commits touching a path and/or made since a date (for example '
        '"2026-11-01" or "2 weeks ago"). Read-only: this tool never mutates '
        'the repository.'
    )

    action_label = 'Reading git history'
    path_parameters = ('path',)

    timeout_seconds = 10

    @property
    def working_directory(self) -> Path:
        return session.project_base_path

    def action_output(self, **kwargs: Any) -> str | None:
        limit = kwargs.get('limit', 25)
        path = kwargs.get('path') or ''
        since = kwargs.get('since') or ''

        detail = f'{limit} commits'

        if path:
            detail += f' touching {path}'

        if since:
            detail += f' since {since}'

        return detail

    def handle(self, limit: int = 25, path: str = '', since: str = '') -> str:
        command = [
            'git',
            '-c',
            'core.fsmonitor=false',
            '-c',
            'core.pager=cat',
            '-c',
            'core.hooksPath=/dev/null',
            'log',
            '--oneline',
            f'--max-count={max(1, min(limit, 500))}',
        ]

        if since:
            command.append(f'--since={since}')

        if path:
            command.extend(['--', path])

        return self.run_subprocess(command=command, stop_signal=current_cancellation_token())
