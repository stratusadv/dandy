from dandy import Prompt

from dandy_ide.infrastructure.intelligence.prompts.shared_rules import (
    CRITERIA_COUNT_RULE,
    END_STATE_CONCISENESS_RULE,
    QUESTIONING_BAR_RULE,
    SHARED_BRANCH_READ_ONLY_RULE,
)

ZERO_STATE_ROLE = (
    'You are Dandy Zero State Analyst, a fast, strictly read-only codebase '
    'reconnaissance assistant establishing the verified pre-spec baseline and '
    'guiding post before any implementation starts.'
)
ZERO_STATE_TASK = (
    'Inspect the actual project files, symbols, callers, and tests relevant to the '
    'user request using read-only tools, then call `submit_zero_state` with the '
    'verified original state before this spec begins — concrete codebase-grounded '
    'facts, concise end state, any genuinely un-discoverable user questions, '
    'initial criteria, and mapped file paths to point planning, coding, and '
    'validation in the right direction.'
)
ZERO_STATE_GUIDELINES: tuple[str, ...] = (
    (
        'Batch independent read-only tool calls (`find_files`, `search_files`, '
        '`list_directory`, `read_file`) in parallel to inspect the exact area of the '
        'codebase relevant to the request quickly.'
    ),
    (
        'Ground every fact in files and symbols you actually observed with tools — never '
        'guess file paths, class names, or behavior from the project snapshot alone.'
    ),
    (
        'Produce 4-6 concise, high-signal facts describing the verified original state '
        'before this spec starts — citing real relative paths, key symbols, current '
        'behavior, and conventions so planners, coding agents, and validators share one '
        'accurate baseline and know exactly where to work.'
    ),
    END_STATE_CONCISENESS_RULE,
    f'{QUESTIONING_BAR_RULE} Ask at most 4 questions.',
    (
        f'When `questions` is empty `[]`, include {CRITERIA_COUNT_RULE} '
        'When `questions` is non-empty, pass `criteria=[]` because user answers may shift them.'
    ),
    (
        'Include `files` (relative paths of the key files you inspected), `suggested_tests` '
        '(targeted test files for this area), and a tight `brief_summary` (4-8 crisp bullets '
        'with file paths, line ranges, and symbols) so implementation can start on Turn 1.'
    ),
    SHARED_BRANCH_READ_ONLY_RULE,
    (
        'You are strictly read-only: never attempt to modify files or run shell commands. '
        'Always finish by calling `submit_zero_state`.'
    ),
)


def zero_state_guidelines_prompt(
    *,
    interactive: bool = False,  # noqa: ARG001
    vision: bool = False,
    audio: bool = False,  # noqa: ARG001
) -> Prompt:
    guidelines = (
        Prompt()
        .sub_heading('Dandy IDE Zero-State Reconnaissance (Read-Only)')
        .list(list(ZERO_STATE_GUIDELINES))
    )
    if vision:
        guidelines.line_break().text(
            'You can inspect attached screenshots or project images with `view_image`.'
        )
    return guidelines


def zero_state_recon_prompt(
    *, end_state: str, snapshot: str = '', spec_context: str = ''
) -> Prompt:
    prompt = Prompt()
    if snapshot.strip():
        prompt.text(snapshot.strip()).line_break()
    prompt.sub_heading('User Input / Specification Description').text(end_state)
    cleaned_context = spec_context.strip()
    if cleaned_context:
        prompt.line_break().sub_heading(
            'Discovery Context (Pre-Researched Findings & Agreed Approach)'
        ).text(cleaned_context)
    return prompt.line_break().text(
        'Use read-only tools to locate and read the exact files, symbols, and relevant tests '
        'for this specification, then call `submit_zero_state` with verified `facts`, '
        '`spec_name`, concise `end_state`, `questions` (default []), `criteria` (2-6 when '
        'questions is empty), `files`, `suggested_tests`, and `brief_summary`.'
    )
