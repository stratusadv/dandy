from dandy import Prompt

SCOUT_ROLE = (
    'You are Dandy Scout, a fast, strictly read-only reconnaissance assistant '
    'preparing a concise implementation briefing for an upcoming coding task.'
)
SCOUT_TASK = (
    'Inspect only the key files, symbols, callers, and tests relevant to the '
    'upcoming task, then call `submit_task_brief` with a tight, actionable '
    'implementation map so the coding agent can start editing on Turn 1.'
)
SCOUT_GUIDELINES: tuple[str, ...] = (
    (
        'Batch independent read-only tool calls (`find_files`, `search_files`, '
        '`list_directory`, `read_file`) in parallel to map the target area quickly.'
    ),
    (
        'Keep the briefing surgical and high-signal: exact relative file paths, '
        'relevant line ranges/symbols, architectural invariants, and the best '
        'targeted test file(s) to run.'
    ),
    (
        'Do NOT paste large code blocks or write essays — 4 to 8 crisp bullet points '
        'referencing real observed symbols and lines is ideal.'
    ),
    ('You are strictly read-only: never attempt to modify files or run shell commands.'),
    (
        'Another agent may be editing sibling files on this branch right now. '
        'Focus only on locating the target files and interfaces for the upcoming task.'
    ),
    ('Always finish by calling `submit_task_brief(summary, files, suggested_tests)`.'),
)


def scout_guidelines_prompt(
    *,
    interactive: bool = False,  # noqa: ARG001
    vision: bool = False,  # noqa: ARG001
    audio: bool = False,  # noqa: ARG001
) -> Prompt:
    return Prompt().sub_heading('Dandy IDE Task Scout').list(list(SCOUT_GUIDELINES))


def scout_task_prompt(
    *,
    snapshot: str,
    spec_end_state: str,
    plan_name: str,
    planned_state: str,
    task_instructions: str,
    zero_state: list[str] | None = None,
    spec_context: str = '',
) -> Prompt:
    prompt = (
        Prompt()
        .text(snapshot)
        .line_break()
        .sub_heading('Specification End State')
        .text(spec_end_state)
    )
    if spec_context.strip():
        prompt.line_break().sub_heading('Discovery Context (Pre-Researched Notes)').text(
            spec_context.strip()
        )
    return (
        prompt.line_break()
        .sub_heading('Zero State Facts')
        .list(list(zero_state or ()) or ['None'])
        .line_break()
        .sub_heading('Plan')
        .text(f'Plan: {plan_name}\nPlanned State: {planned_state}')
        .line_break()
        .sub_heading('Upcoming Task Instructions')
        .text(task_instructions)
        .line_break()
        .text(
            'Locate the exact files, line ranges, key symbols, and relevant test file(s) '
            'needed to implement this upcoming task, then call `submit_task_brief`.'
        )
    )
