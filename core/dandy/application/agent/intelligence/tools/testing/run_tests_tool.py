from pathlib import Path
from typing import Any

from dandy.application.agent.intelligence.tools.testing.discovery import resolve_test_command
from dandy.application.agent.session import session
from dandy.domain.tool.tool import BaseTool
from dandy.shared.cancellation import current_cancellation_token
from dandy.shared.settings import settings
from dandy.shared.utils import truncate_output_keep_ends

_KNOWN_PRESETS = ('test', 'lint', 'docs')


def configured_test_commands() -> dict[str, str]:
    return getattr(settings, 'TEST_COMMANDS', {}) or {}


class RunTestsTool(BaseTool):
    name = 'run_tests'
    description = (
        "Run the project's test suite (or its lint or docs checks via the "
        'preset argument). The command is auto-discovered: the '
        'TEST_COMMANDS setting, a '
        'justfile recipe with the preset name, pytest (detected from '
        'pyproject/pytest config/tests directory), then an npm test script. '
        'Pass command to override the discovery outright, or target to run a '
        'specific file, directory, or test id (appended to the discovered '
        'command when it supports one). Long output keeps its first lines and '
        'its final failure summary.'
    )

    action_label = 'Running tests'
    can_mutate_state = True
    can_affect_system = True

    timeout_seconds = 300
    use_shell = False

    def __init__(self, *, allow_custom_command: bool = True) -> None:
        self.allow_custom_command = allow_custom_command
        super().__init__()

    @property
    def working_directory(self) -> Path:
        return session.project_base_path

    def action_output(self, **kwargs: Any) -> str | None:
        preset = kwargs.get('preset', 'test')
        target = kwargs.get('target') or ''

        detail = preset if preset != 'test' else ''

        if target:
            detail = f'{detail} {target}'.strip()

        return detail or None

    def handle(self, target: str = '', preset: str = 'test', command: str = '') -> str:
        project = session.project_base_path

        if command.strip() and not self.allow_custom_command:
            return (
                'Error: custom `command` overrides are disabled during criteria '
                "validation. Use the discovered `preset` (e.g. 'test') and "
                'optional `target` instead.'
            )

        if target.strip().startswith('-'):
            return (
                f'Error: target "{target}" must be a file, directory, or test identifier, '
                'not an option flag.'
            )

        if preset not in _KNOWN_PRESETS and not command:
            return f'Error: unknown preset "{preset}". Use one of {", ".join(_KNOWN_PRESETS)}.'

        run_command: str | list[str]
        run_use_shell: bool

        if command:
            run_command = command
            run_use_shell = True
        else:
            resolved = resolve_test_command(
                project, preset=preset, configured=configured_test_commands()
            )

            if resolved is None:
                return (
                    f'Error: could not detect how to run "{preset}" for this project. '
                    'Pass command explicitly, add a justfile recipe or TEST_COMMANDS '
                    'setting, or add a recognized test configuration.'
                )

            if target and not resolved.accepts_target:
                return (
                    f'Error: the discovered command ({resolved.describe()}) does not '
                    'take a target argument. Run it without target or pass command.'
                )

            if resolved.source == 'TEST_COMMANDS setting':
                run_command = ' '.join(resolved.command)
                run_use_shell = True
            else:
                argv = list(resolved.command)
                if target:
                    if 'pytest' in argv:
                        argv.append('--')
                    argv.append(target)
                run_command = argv
                run_use_shell = False

        output = self.run_subprocess(
            command=run_command, use_shell=run_use_shell, stop_signal=current_cancellation_token()
        )

        return truncate_output_keep_ends(self._annotate(output))

    @staticmethod
    def _annotate(output: str) -> str:
        if output.startswith('Exit code: 0'):
            return output

        failures = [
            line
            for line in output.splitlines()
            if line.startswith(('FAILED ', 'ERROR ', 'FAIL: ', 'ERROR: '))
        ]

        if not failures:
            return output

        summary = '\n'.join(dict.fromkeys(failures))

        return f'Failing tests:\n{summary}\n\n{output}'
