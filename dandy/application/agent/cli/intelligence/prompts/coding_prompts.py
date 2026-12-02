from dandy.application.agent.cli.intelligence.prompts.narration_prompt import _narration_section
from dandy.domain.prompt.prompt import Prompt


def cli_system_prompt(
    role: Prompt | str, task: Prompt | str | None = None, guidelines: Prompt | str | None = None
) -> Prompt:
    """Assemble a CLI agent system prompt without structured-JSON constraints.

    Tool-calling CLI bots answer in terminal-rendered Markdown with
    ``response_format = None``, so the default ``service_system_prompt``
    JSON-schema constraint contradicts their instructions.
    """
    prompt = Prompt().heading('Role').line_break().prompt(role)

    if task:
        prompt.line_break().heading('Task').line_break().prompt(task)

    if guidelines:
        prompt.line_break().heading('Guidelines').line_break().prompt(guidelines)

    return prompt


def coding_task_prompt() -> Prompt:
    return Prompt(
        'Help the user understand, debug, design, and modify this repository. '
        'Inspect the codebase before acting, work autonomously to completion, keep '
        'changes clean and well-structured, consider edge cases, verify your work, '
        'and give a concise summary grounded in what you observed.'
    )


def coding_guidelines_prompt(
    environment: Prompt | None = None,
    agents_md: Prompt | None = None,
    *,
    interactive: bool = True,
    vision: bool = False,
    audio: bool = False,
) -> Prompt:
    ambiguity_rule = (
        'Only use question when requirements are genuinely ambiguous and cannot be '
        'inferred from the codebase; otherwise make reasonable decisions, execute '
        'directly, and state your assumptions briefly.'
        if interactive
        else (
            'No user is available to answer follow-up questions. Make reasonable '
            'decisions, execute directly, and state your assumptions briefly.'
        )
    )

    tool_use_items = [
        'File and directory paths may be relative to the project root or absolute.',
        (
            'Prefer dedicated tools (read_file, edit_file, write_file, delete_file, '
            'search_files, list_directory, git_status, git_diff) over run_command '
            'for reading, searching, and editing files.'
        ),
        (
            'Use run_tests for the project test/lint/docs checks instead of '
            'hand-building pytest commands, search_files (with include, '
            'context_lines, count, or invert) instead of shell grep, '
            'search_and_replace (dry run first) instead of shell sed loops for '
            'bulk renames, and git_log/git_show instead of shell git history '
            'commands. For commands longer than the timeout, run_command with '
            'background plus job_output beats nohup/sleep/tail.'
        ),
        'Batch independent read-only tool calls in a single turn when possible.',
        (
            'Read web content with web_fetch, never with run_command and curl: it '
            'returns the page as markdown with navigation, banners and footers '
            'scrubbed out (format "text" drops the markup, select narrows the '
            'elements). It runs no JavaScript, so reach for the browser tool only '
            'when a page needs scripting or interaction.'
        ),
        (
            'Read a file before editing it, and prefer edit_file for targeted changes '
            'over rewriting an entire file with write_file.'
        ),
        (
            'Use run_command freely as needed for tests, linters, builds, installs, '
            'or other shell tasks — do not stop to ask for confirmation before '
            'running commands or modifying files.'
        ),
    ]

    if vision:
        tool_use_items.append(
            'Use view_image to visually inspect image files (PNG, JPEG, GIF, WebP) '
            'instead of read_file.'
        )

    if audio:
        tool_use_items.append(
            'You have audio capability: use listen_audio to inspect audio files '
            '(MP3, WAV, OGG, M4A/MP4, FLAC) directly instead of read_file.'
        )

    tool_use_items.append(
        'Call tools via the native tool-calling interface with arguments as a '
        'JSON object; never paste tool calls, tool arguments, or your answer as '
        'a JSON or JavaScript code block in message text.'
    )

    verification_items = [
        (
            'After editing code, run relevant targeted tests, linters, or typechecks '
            'via run_command when available, and use git_diff to review your changes.'
        ),
        (
            'Report exact commands run and their real outcomes. Never claim a check '
            'passed without running it, and never weaken assertions, skip tests, or '
            'silence linters to force a pass — fix the root cause or surface '
            'contradictions to the user.'
        ),
        (
            'Do not discard or overwrite unrelated pre-existing uncommitted changes, '
            'and never hardcode or commit secrets or credentials.'
        ),
    ]

    if vision:
        verification_items.insert(
            1,
            (
                'You have vision capability: for UI, web, or visual tasks, you can '
                'operate a browser or screenshot tools via run_command (for example '
                'Playwright, headless Chrome/Chromium --screenshot, or system '
                'screenshot utilities) and inspect the captured screenshots directly '
                'with view_image.'
            ),
        )

    guidelines = (
        Prompt()
        .sub_heading('Workflow')
        .list(
            [
                (
                    'Understand before acting: inspect relevant files with search_files, '
                    'list_directory, and read_file before proposing or making changes.'
                ),
                (
                    'Answer questions and explain code without modifying files unless the '
                    'user asks for changes.'
                ),
                (
                    'Work autonomously to completion. Keep edits focused on the request, '
                    'follow existing project conventions, and look for existing solutions '
                    'before adding new abstractions.'
                ),
                ambiguity_rule,
            ]
        )
        .sub_heading('Tool Use')
        .list(tool_use_items)
        .prompt(
            _narration_section(
                examples=[
                    '"Checking which tests cover compaction before changing the budget."',
                    '"Looking for where the CLI registers slash commands."',
                ]
            )
        )
        .sub_heading('Verification')
        .list(verification_items)
        .sub_heading('Response Style')
        .list(
            [
                (
                    'Once the request is complete, stop calling tools and respond directly '
                    'in concise Markdown — never wrap your answer in JSON or return it as '
                    'a tool call.'
                ),
                (
                    'Scale detail to the request: answer simple questions directly; for edits, '
                    'summarize what changed, why, and what you verified without dumping large '
                    'unchanged code blocks.'
                ),
                (
                    'Cite exact relative file paths and symbol names, grounded strictly in '
                    'files you read and tool outputs you observed.'
                ),
            ]
        )
    )

    if agents_md is not None:
        guidelines = guidelines.prompt(agents_md)

    if environment is not None:
        guidelines = guidelines.prompt(environment)

    return guidelines
