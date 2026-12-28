from pathlib import Path
from typing import Any

from dandy.application.agent.session import session
from dandy.domain.tool.tool import BaseTool
from dandy.shared.cancellation import current_cancellation_token


class GitShowTool(BaseTool):
    name = 'git_show'
    description = (
        'Show a git object read-only: a commit (metadata plus its diff, for '
        'example revision "HEAD~2") or, when file_path is given, that file as '
        'it exists in the revision ("git show HEAD:path/to/file" — the file '
        'contents, not a diff). Use it to compare against the working tree '
        'without stashing. Read-only: this tool never mutates the repository.'
    )

    action_label = 'Reading a git object'
    path_parameters = ('file_path',)

    timeout_seconds = 10

    @property
    def working_directory(self) -> Path:
        return session.project_base_path

    def action_output(self, **kwargs: Any) -> str | None:
        revision = kwargs.get('revision', 'HEAD')
        file_path = kwargs.get('file_path') or ''

        if file_path:
            return f'{revision}:{file_path}'

        return revision

    def handle(self, revision: str = 'HEAD', file_path: str = '') -> str:
        if revision.startswith('-'):
            return 'Error: revision must be a commit-ish (for example "HEAD~2"), not an option.'

        target = f'{revision}:{file_path}' if file_path else revision

        return self.run_subprocess(
            command=[
                'git',
                '-c',
                'core.fsmonitor=false',
                '-c',
                'core.pager=cat',
                '-c',
                'diff.external=',
                '-c',
                'core.hooksPath=/dev/null',
                'show',
                '--no-ext-diff',
                '--no-textconv',
                target,
            ],
            stop_signal=current_cancellation_token(),
        )
