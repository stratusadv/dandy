from blessed import Terminal

from dandy.interfaces.cli.commands import CLI_COMMANDS, flag_usage
from dandy.interfaces.cli.tui.tui import tui


def _usage_line(forms: str, description: str) -> str:
    return f'  dandy {forms:<37}{description}'


def _usage_text() -> str:
    lines = [
        '\n',
        'Usage:',
        _usage_line('', 'Start the interactive assistant (REPL)'),
        _usage_line('"<your request>"', 'Run one request then exit'),
    ]

    for command in CLI_COMMANDS:
        forms = flag_usage(command)
        if forms is not None:
            lines.append(_usage_line(forms, command.description))

    lines += [
        _usage_line('-h, --help', 'Show this help message'),
        _usage_line('-v, --version', 'Show the version'),
        '\n',
        (
            'With no request, dandy starts an interactive session and stays in an '
            'agentic loop: every message you type is sent to the coding agent. '
            'Conversations are saved automatically; use /init (or /i) to create or '
            'refresh the project AGENTS.md, /new (or /n) to start over, /sessions '
            '(or /s) to list saved conversations numbered newest-last, /resume '
            '(or /r) to continue one by row number or name (bare for the '
            'most recent), and /quit (or /q) to exit. Bare dandy -r (no '
            'request) opens the interactive session on the most recently saved '
            'conversation. /paste (or /p) reads multi-line text from stdin until '
            'Ctrl-D — the fallback for terminals without bracketed paste, which '
            'the REPL uses to capture pasted multi-line blocks as one message. '
            'File paths in a message attach to the turn: images and audio go to '
            'the model as native content, other files are saved under '
            '.dandy/attachments/ for the agent to read. '
            'Pressing escape twice within one second stops a running turn; '
            'at the prompt, the same gesture exits the loop. '
            '/webview (or /w) writes .dandy/dandy.html and opens it in your '
            'browser: a self-contained reader for everything inside the '
            '.dandy folder — sessions as rendered conversations, logs, '
            'attachments, and recordings.\n'
        ),
    ]

    return '\n'.join(lines)


_USAGE = _usage_text()


def print_usage() -> None:
    term = Terminal()
    print(term.bold_blue('\n Dandy') + term.normal + _USAGE)


def print_banner() -> None:
    arg_term = Terminal()

    print()

    tui.printer.bold_grey_divider()

    print(arg_term.bold_blue('\U0001f3a9 Dandy'))

    tui.printer.bold_blue_divider()
