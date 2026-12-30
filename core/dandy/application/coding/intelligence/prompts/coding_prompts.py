from dandy.application.coding.intelligence.prompts.narration_prompt import _narration_section
from dandy.domain.prompt.prompt import Prompt


def coding_system_prompt(
    role: Prompt | str,
    task: Prompt | str | None = None,
    guidelines: Prompt | str | None = None,
    project_instructions: Prompt | str | None = None,
    environment: Prompt | str | None = None,
) -> Prompt:
    """Assemble a coding agent system prompt without structured-JSON constraints.

    Tool-calling coding bots answer in Markdown with ``response_format = None``,
    so the default ``service_system_prompt`` JSON-schema constraint contradicts
    their instructions.

    The template is a fixed six-section document: Role, Task, Guidelines,
    Project Instructions (the project's AGENTS.md body), Environment, and
    Skills (appended by the LLM service). Every section sits at ``##`` so
    embedded documents, whose headings arrive demoted, can only nest under
    their own section and never compete with this skeleton.
    """
    prompt = Prompt().heading('Role').line_break().prompt(role)

    if task:
        prompt.line_break().heading('Task').line_break().prompt(task)

    if guidelines:
        prompt.line_break().heading('Guidelines').line_break().prompt(guidelines)

    if project_instructions:
        prompt.line_break().heading('Project Instructions').line_break()
        prompt.text(
            'The project provides the following instructions for AI coding agents. '
            'Follow them whenever they apply to your work; direct user instructions '
            'override them.'
        )
        prompt.line_break().prompt(project_instructions)

    if environment:
        prompt.line_break().heading('Environment').line_break().prompt(environment)

    return prompt


def coding_task_prompt() -> Prompt:
    return Prompt(
        'Help the user get technical work done: understand and debug code, edit and '
        'refactor projects, run commands and tests, manage files and services, operate '
        'tooling on this machine, and research on the web. Investigate before acting, '
        'work autonomously to completion, keep changes focused and reversible, consider '
        'edge cases, verify your work, and give a concise summary grounded in what you '
        'observed.'
    )


def coding_guidelines_prompt(
    *,
    interactive: bool = True,
    vision: bool = False,
    audio: bool = False,
    include_smoke_test: bool = True,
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
            'find_files, search_files, list_directory, run_tests, git_status, git_diff) '
            'over run_command for finding, reading, searching, editing files, and running '
            'standard project test/lint presets.'
        ),
        (
            "Trust each tool's own description: it states what the tool does, its "
            'options, and when to prefer it over a raw run_command equivalent.'
        ),
        (
            'Read web content with web_fetch, never with run_command and curl; reach '
            'for the browser tool only when a page needs scripting or interaction.'
        ),
        (
            'An MCP server contributes no tools until you activate it: call '
            'activate_mcp_server for the server named in your system instructions '
            'before looking for its tools.'
        ),
        (
            'Batch independent read-only tool calls in a single turn, batch multiple edits '
            'to the same file into one edit_file(edits=[...]) call rather than micro-editing '
            'line-by-line, and chain related shell verification checks with && or ;.'
        ),
        (
            'Read a file before editing it, and prefer edit_file for targeted changes '
            'over rewriting an entire file with write_file.'
        ),
        (
            'Use run_command freely as needed for tests, builds, installs, service and '
            'system tasks, or other shell work — do not stop to ask for confirmation '
            'before running commands or modifying files.'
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
            'After changing code or system state, run the checks that prove the result '
            '(prefer run_tests for project test/lint presets, or run_command for custom '
            'targeted tests, typechecks, and status commands), and use git_diff to review '
            'your changes when the work touches a repository.'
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

    if include_smoke_test:
        verification_items.insert(
            1,
            (
                'Smoke test whenever it is accessible: alongside the automated checks, '
                'exercise the real flow your change affects with the tools you have (run '
                'the actual command, entry point, or app end to end; drive the affected '
                'tool on a representative input) and ground your summary in what that run '
                'showed. Lean on your tools for this when possible; rely on the automated '
                'checks alone only when no such path is reachable here.'
            ),
        )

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

    return (
        Prompt()
        .sub_heading('Workflow')
        .list(
            [
                (
                    'Understand before acting: inspect relevant files with find_files, '
                    'search_files, list_directory, and read_file before proposing or '
                    'making changes.'
                ),
                (
                    'Answer questions and explain how things work without making changes '
                    'unless the user asks for changes.'
                ),
                (
                    'Work autonomously to completion. Keep edits focused on the request, '
                    'follow existing project conventions, and look for existing files, '
                    'tools, and conventions before creating new ones.'
                ),
                ambiguity_rule,
                (
                    'Comment only when the user asks: comments are never tested, so '
                    'they silently rot and mislead. Do not narrate or explain code in '
                    'comments and do not comment code out to keep it — make the code '
                    'speak for itself; the only tolerated comment is one recording a '
                    'non-obvious constraint or workaround. Delete any existing comment '
                    'your change invalidates.'
                ),
            ]
        )
        .sub_heading('Tool Use')
        .list(tool_use_items)
        .prompt(
            _narration_section(
                examples=[
                    '"Checking which tests cover compaction before changing the budget."',
                    '"Listing running jobs to see which one finished."',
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
