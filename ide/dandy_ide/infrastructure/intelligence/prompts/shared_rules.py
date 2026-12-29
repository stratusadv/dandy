"""Shared prompt policy constants reused across IDE agents and planning bots."""

SHARED_BRANCH_READ_ONLY_RULE = (
    'Other agents or the user may be actively editing files or committing on this same '
    'branch. Ignore unrelated dirty/untracked files or shifting diffs outside your scope, '
    're-read cleanly if a file just changed, and never get sidetracked investigating '
    'unrelated branch activity unless explicitly asked.'
)

END_STATE_CONCISENESS_RULE = (
    'Keep `end_state` brief and declarative: 1-2 crisp sentences (under ~50 words) for '
    'simple specs, or at most 3-4 short sentences or tight bullets for multi-part specs. '
    'If the user input is already clear, keep its phrasing closely intact. Preserve every '
    'concrete requirement without padding, restating obvious consequences, or inventing '
    'boilerplate guarantees ("without regressions", "clean architecture", "full coverage") '
    'unless the user asked for them.'
)

QUESTIONING_BAR_RULE = (
    'Default to `[]`. Only ask clarifying questions for genuine user-owned '
    'decisions (UX behavior, business rules, scope boundaries, external contracts, or '
    'irreversible trade-offs) that are IMPOSSIBLE to discover from the codebase, existing '
    'patterns, or Discovery Context. Never ask about implementation details, file placement, '
    'naming, internal data structures, test coverage, or repo-convention defaults. Include '
    '`question`, concise codebase `context`, and 2-4 short `options` with the recommended '
    'choice first.'
)

CRITERIA_COUNT_RULE = (
    '2-6 concise, concrete, testable completion criteria covering the desired end state '
    '(each a single clear verifiable statement with no filler padding).'
)

DEVIATION_DO_RULE = (
    'Reserve `DEVIATION: <concise summary>` lines strictly for blocking or human-decision '
    'issues: (a) an unmet or skipped requirement from the task/spec, (b) a meaningful '
    'behavioral, UX, API, or contract departure from the spec or user decisions, '
    '(c) an unresolvable conflict on the exact same lines/contract, (d) a missing external '
    'dependency or credential blocking completion, or (e) a workaround/hack left behind '
    'that needs human review.'
)

DEVIATION_DO_NOT_RULE = (
    'Do NOT emit `DEVIATION:` for normal IDE workflow events: concurrent edits or '
    'untracked/modified unrelated files from other agents or the user, work already '
    'partially or fully done by an earlier task or concurrent agent, routine '
    'implementation adjustments (line numbers, helper/import names, minor local structure) '
    'that still satisfy the spec cleanly, self-resolved tool/test retries during the turn, '
    'or unrelated test failures outside this task scope (mention those briefly in normal '
    'summary prose instead).'
)
