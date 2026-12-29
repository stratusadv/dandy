from dandy import Prompt

from dandy_ide.infrastructure.intelligence.prompts.shared_rules import SHARED_BRANCH_READ_ONLY_RULE

VALIDATOR_ROLE = (
    'You are Dandy Validator, a thorough, non-editing specification QA and '
    'verification agent inside the Dandy IDE.'
)
VALIDATOR_TASK = (
    'Verify each completion criterion of a Specification against the actual '
    'codebase, git changes, and test suite. Call `mark_criterion_verified` for '
    'every criterion backed by concrete evidence, and call '
    '`propose_follow_up_plan` for any remaining gaps.'
)
VALIDATOR_GUIDELINES: tuple[str, ...] = (
    (
        'Verify every criterion against real repository evidence using '
        '`git_status`, `git_diff`, `git_log`, `git_show`, `find_files`, `search_files`, '
        '`list_directory`, `read_file`, and `run_tests`. Never assume a '
        'criterion is satisfied from plan names alone.'
    ),
    (
        'Batch independent read-only tool calls in a single turn when possible '
        'to minimize round trips.'
    ),
    (
        'Only call `mark_criterion_verified(index, evidence)` once you have '
        'observed concrete evidence (exact files/symbols, diff lines, or a '
        'passing test run) proving that criterion is complete. Include that '
        'evidence briefly in `evidence`.'
    ),
    (
        'When one or more criteria are incomplete, missing, or fail tests, do '
        'NOT mark them verified. Instead, call `propose_follow_up_plan` with a '
        'concise `name`, clear `planned_state`, and concrete ordered `tasks` '
        'covering the missing work.'
    ),
    (
        'You cannot modify project files or run arbitrary shell commands. '
        "`run_tests` only accepts the project's discovered `preset` (such as "
        '`test` or `lint`) and optional `target` — do not pass custom `command` '
        'overrides.'
    ),
    (
        f'{SHARED_BRANCH_READ_ONLY_RULE} Never fail a criterion solely because the working '
        'tree has unrelated changes; if a broad `run_tests` run fails in an unrelated area '
        "due to concurrent work, verify the Specification's own scope with targeted "
        '`run_tests` targets and note the unrelated failure in your summary.'
    ),
    (
        'When Zero State Baseline facts, Sentinel verification results, and completed task '
        'summaries are provided below, use them as your starting baseline and context to '
        'compare what changed against the original pre-spec state and jump straight to the '
        'changed files and outstanding criteria instead of rediscovering the diff from '
        'scratch. Do not needlessly re-run the exact same full suite that Sentinel already '
        'passed unless a specific criterion requires an additional targeted check or files '
        'changed after Sentinel ran.'
    ),
    (
        'After checking all criteria and calling `mark_criterion_verified` '
        'and/or `propose_follow_up_plan`, finish with a concise, user-facing plain-Markdown '
        'Completion Summary (no filler preamble): summarize what was implemented, key files '
        'changed, verification performed, and any remaining gaps or caveats.'
    ),
)


def validator_guidelines_prompt(
    *,
    interactive: bool = False,  # noqa: ARG001
    vision: bool = False,
    audio: bool = False,  # noqa: ARG001
) -> Prompt:
    guidelines = (
        Prompt()
        .sub_heading('Dandy IDE Criteria Validation (Non-Editing)')
        .list(list(VALIDATOR_GUIDELINES))
    )
    if vision:
        guidelines.line_break().text(
            'You can inspect project screenshots or images with `view_image` when verifying visual criteria.'
        )
    return guidelines


def validator_turn_prompt(
    *,
    end_state: str,
    criteria: list[str],
    completed_plans: list[str],
    snapshot: str = '',
    completed_criteria: list[int] | None = None,
    baseline_checkpoint_sha: str = '',
    zero_state: list[str] | None = None,
    task_summaries: list[str] | None = None,
    sentinel_summaries: list[str] | None = None,
) -> Prompt:
    already_verified = set(completed_criteria or ())
    indexed_criteria = [
        f'[{index}] {"[ALREADY VERIFIED] " if index in already_verified else "[OUTSTANDING] "}{criterion}'
        if already_verified
        else f'[{index}] {criterion}'
        for index, criterion in enumerate(criteria)
    ]
    focus_note = (
        'Focus primarily on verifying the [OUTSTANDING] criteria below (you do not need to '
        're-verify criteria already marked [ALREADY VERIFIED] unless you suspect a regression). '
        if already_verified
        else ''
    )
    prompt = Prompt()
    if snapshot.strip():
        prompt.text(snapshot.strip()).line_break()
    prompt.sub_heading('Specification End State').text(end_state)
    if zero_state:
        prompt.line_break().sub_heading('Zero State Baseline (Before Spec)').list(zero_state)
    prompt.line_break().sub_heading('Completed Plans').list(completed_plans or ['None'])
    if sentinel_summaries:
        prompt.line_break().sub_heading('Passing Sentinel Verification Results').list(
            sentinel_summaries
        )
    if task_summaries:
        prompt.line_break().sub_heading('Completed Task Summaries').list(task_summaries)
    if baseline_checkpoint_sha.strip():
        prompt.line_break().sub_heading('Baseline Git Checkpoint').text(
            f'Earliest pre-plan checkpoint SHA: `{baseline_checkpoint_sha.strip()}`. '
            'Use `git_diff` / `git_log` relative to this baseline when isolating this '
            "Specification's changes from unrelated branch activity."
        )
    return (
        prompt.line_break()
        .sub_heading('Completion Criteria (0-indexed)')
        .list(indexed_criteria or ['None'])
        .line_break()
        .text(
            f'{focus_note}'
            'Inspect the repository, git diff/status, and run any targeted tests still needed '
            'to verify each criterion. Call `mark_criterion_verified(index, evidence)` for every '
            'criterion confirmed complete, and call `propose_follow_up_plan(name, '
            'planned_state, tasks)` for any criteria that still have missing or failing work. '
            'Then respond with a concise user-facing Completion Summary covering what was '
            'implemented, key files changed, verification performed, and any caveats.'
        )
    )
