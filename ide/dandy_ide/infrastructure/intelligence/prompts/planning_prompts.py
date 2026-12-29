from dandy import Prompt

from dandy_ide.domain.planning.classification import QUICK_SPEC_CRITERIA


def _append_decisions(prompt: Prompt, decisions: list[tuple[str, str]] | None) -> Prompt:
    if not decisions:
        return prompt
    lines = [
        f'Q: {question} -> A: {answer}'
        for question, answer in decisions
        if question.strip() and answer.strip()
    ]
    if not lines:
        return prompt
    return prompt.line_break().sub_heading('Spec Decisions (User Clarifications)').list(lines)


def _append_spec_context(prompt: Prompt, spec_context: str) -> Prompt:
    cleaned = spec_context.strip()
    if not cleaned:
        return prompt
    return (
        prompt.line_break()
        .sub_heading('Discovery Context (Pre-Researched Findings & Agreed Approach)')
        .text(cleaned)
    )


def classify_spec_prompt(*, snapshot: str, end_state: str, spec_context: str = '') -> Prompt:
    prompt = Prompt().text(snapshot).line_break().sub_heading('User Input').text(end_state)
    _append_spec_context(prompt, spec_context)
    return (
        prompt.line_break()
        .sub_heading('Quick Spec Criteria (ALL must hold for a Quick Spec)')
        .list(list(QUICK_SPEC_CRITERIA))
        .line_break()
        .sub_heading('Required Fields')
        .list(
            [
                (
                    '`is_quick`: `true` ONLY if ALL Quick Spec criteria above are clearly '
                    'satisfied; when ambiguous, risky, or spanning multiple features/layers, '
                    'return `false`.'
                ),
                (
                    '`spec_name`: a concise 3-7 word plain-text title summarizing the spec '
                    '(no quotes, Markdown, or trailing period).'
                ),
                (
                    "`end_state`: convert the user's input into a brief, declarative desired end "
                    'state describing what should be true once complete. Keep simple specs to '
                    '1-2 crisp sentences (under ~50 words) and multi-part specs to at most 3-4 '
                    'short sentences or tight bullets. If the user input is already clear, keep '
                    'its phrasing closely intact. Preserve concrete requirements without padding, '
                    'restating obvious consequences, or inventing boilerplate guarantees '
                    '("without regressions", "maintaining consistency", "full test coverage") '
                    'unless the user asked for them.'
                ),
                (
                    '`reason`: a single short sentence (under 18 words) explaining why this '
                    'is Quick or Full.'
                ),
                (
                    '`questions`: ONLY if `is_quick` is `true` AND there is a genuine, concrete '
                    'product/behavioral ambiguity that is IMPOSSIBLE to discover from the codebase, '
                    'conventions, or Discovery Context (e.g. a real UX/scope/contract choice where '
                    'two reasonable engineers would build meaningfully different behavior), include '
                    '1-2 short clarifying questions (each with `question`, brief `context`, and 2-4 '
                    'concise `options` with the recommended choice first). Never ask about '
                    'implementation details, file placement, naming, or anything inferable from '
                    'existing code. If the request is already clear or `is_quick` is `false`, '
                    'return an empty list `[]`.'
                ),
            ]
        )
    )


def zero_state_prompt(*, snapshot: str, end_state: str, spec_context: str = '') -> Prompt:
    prompt = (
        Prompt()
        .text(snapshot)
        .line_break()
        .sub_heading('User Input / Specification Description')
        .text(end_state)
    )
    _append_spec_context(prompt, spec_context)
    return (
        prompt.line_break()
        .sub_heading('Required Fields')
        .list(
            [
                (
                    '`spec_name`: a concise 3-7 word plain-text title summarizing this specification '
                    '(no quotes, Markdown, or trailing period).'
                ),
                (
                    "`end_state`: convert the user's input into a brief, declarative desired end "
                    'state describing what should be true once complete. Keep simple specs to '
                    '1-2 crisp sentences (under ~50 words) and multi-part specs to at most 3-4 '
                    'short sentences or tight bullets. If the input is already concise and clear, '
                    'keep it nearly verbatim. Preserve concrete requirements without expanding '
                    'into a paragraph or inventing boilerplate guarantees ("without regressions", '
                    '"clean architecture", "full coverage") unless the user asked for them.'
                ),
                (
                    '`facts`: 4-6 concise, concrete facts describing the current zero state of this '
                    'project specifically relevant to the desired end state. Ground every fact in the '
                    'actual files, architecture, and tooling shown above (incorporating verified '
                    'findings from Discovery Context when present) — do not invent files or config.'
                ),
                (
                    '`questions`: 0-4 clarifying questions ONLY for genuine user-owned decisions '
                    '(UX behavior, business rules, scope boundaries, external contracts, or '
                    'irreversible trade-offs) that are IMPOSSIBLE to discover from the codebase, '
                    'existing patterns, or Discovery Context. Never ask about implementation '
                    'details, file placement, naming, tests, or defaults that can follow codebase '
                    'conventions. Each question has `question`, a concise 1-2 sentence `context` '
                    'explaining why it matters in this codebase, and 2-4 short `options` (put the '
                    'recommended choice first). Default to `[]` whenever the intent is clear — '
                    'never ask filler questions.'
                ),
                (
                    '`criteria`: when `questions` is empty `[]`, include 2-6 concise, concrete, '
                    'testable completion criteria covering the desired end state (each a single '
                    'verifiable statement with no filler padding). When `questions` is non-empty, '
                    'return `[]` because user answers may change the criteria.'
                ),
            ]
        )
    )


def spec_questions_prompt(
    *,
    snapshot: str,
    end_state: str,
    zero_state: list[str],
    existing_questions: list[tuple[str, str | None]],
    spec_context: str = '',
    is_followup: bool = False,
) -> Prompt:
    prior_lines = [
        f'Q: {question} -> A: {answer}' if answer else f'Q: {question} (already asked)'
        for question, answer in existing_questions
    ]
    prompt = (
        Prompt().text(snapshot).line_break().sub_heading('Specification End State').text(end_state)
    )
    _append_spec_context(prompt, spec_context)
    prompt = (
        prompt.line_break()
        .sub_heading('Zero State Facts')
        .list(zero_state or ['None'])
        .line_break()
        .sub_heading('Existing Questions & Decisions')
        .list(prior_lines or ['None'])
        .line_break()
    )
    if is_followup:
        mode_instruction = (
            'The user just answered the clarifying questions above. Review their answers '
            'carefully ONLY to check whether any answer introduced a NEW requirement, '
            'combination, or constraint that leaves a genuine decision impossible to discover '
            'from the codebase, End State, Discovery Context, or prior decisions.'
        )
    else:
        mode_instruction = (
            'Review the specification above and check whether any genuine decision remains '
            'that is impossible to discover from the codebase, End State, Discovery Context, '
            'or existing decisions.'
        )
    return (
        prompt.text(mode_instruction)
        .line_break()
        .sub_heading('Strict Questioning Bar (Default to [])')
        .list(
            [
                (
                    'Default to `[]`. Returning an empty list is the expected, preferred outcome '
                    'whenever an engineer can implement cleanly using the codebase, conventions, '
                    'and decisions already recorded.'
                ),
                (
                    'ONLY ask a question when the answer is truly IMPOSSIBLE to discover from '
                    'the codebase or infer from existing patterns AND two reasonable engineers '
                    'would build meaningfully different user-facing behavior, business rules, '
                    'external contracts, or scope boundaries.'
                ),
                (
                    'NEVER ask about implementation details, file placement, naming, internal '
                    'data structures, test coverage, or minor styling/defaults that can follow '
                    'existing repo conventions.'
                ),
                (
                    'NEVER repeat, rephrase, second-guess, or drill into minor details of a '
                    'question already asked or a choice already settled in Discovery Context '
                    'or Existing Questions & Decisions.'
                ),
                (
                    'For any genuinely required question (0-4 max), include `question`, concise '
                    'codebase `context`, and 2-4 short `options` with the recommended choice first.'
                ),
            ]
        )
    )


def suggest_criteria_prompt(
    *,
    snapshot: str,
    end_state: str,
    zero_state: list[str],
    decisions: list[tuple[str, str]],
    existing_criteria: list[str],
    spec_context: str = '',
) -> Prompt:
    prompt = (
        Prompt().text(snapshot).line_break().sub_heading('Specification End State').text(end_state)
    )
    _append_spec_context(prompt, spec_context)
    prompt.line_break().sub_heading('Zero State Facts').list(zero_state or ['None'])
    _append_decisions(prompt, decisions)
    return (
        prompt.line_break()
        .sub_heading('Existing Completion Criteria')
        .list(existing_criteria or ['None'])
        .line_break()
        .text(
            'Suggest 2-6 concise, concrete, testable completion criteria that cover '
            'the End State, Discovery Context, and every user decision above (never pad with '
            'filler criteria). Do not duplicate existing criteria. Each criterion should be a '
            'single clear verifiable statement.'
        )
    )


def plans_and_tasks_prompt(
    *,
    snapshot: str,
    end_state: str,
    criteria: list[str],
    zero_state: list[str],
    decisions: list[tuple[str, str]] | None = None,
    spec_context: str = '',
) -> Prompt:
    prompt = (
        Prompt().text(snapshot).line_break().sub_heading('Specification End State').text(end_state)
    )
    _append_spec_context(prompt, spec_context)
    (
        prompt.line_break()
        .sub_heading('Completion Criteria')
        .list(criteria or ['None'])
        .line_break()
        .sub_heading('Zero State Facts')
        .list(zero_state or ['None'])
    )
    _append_decisions(prompt, decisions)
    return (
        prompt.line_break()
        .sub_heading('Planning Guidelines')
        .list(
            [
                (
                    'Bias strongly toward minimalism: default to a SINGLE focused plan (1-3 '
                    'concrete tasks) whenever one cohesive pass can cleanly take the project '
                    'from the Zero State to the End State. Fewer, tighter plans are strictly '
                    'preferred over slicing a straightforward feature across architectural layers.'
                ),
                (
                    'Only create 2 or more plans when the spec spans genuinely independent '
                    'subsystems, high-risk boundaries, or sequential milestones that truly '
                    'benefit from separate checkpoints. Never pad or split work to hit an '
                    'arbitrary plan count.'
                ),
                (
                    'Do NOT create standalone "Tests", "Verification", "QA", or "Polish/Cleanup" '
                    'plans. Unit tests belong directly inside the task that implements the '
                    'behavior, and Dandy automatically runs Sentinel verification after each plan '
                    'plus the Criteria Validator at the end (which drafts follow-up plans if '
                    'anything is missing).'
                ),
                (
                    'Keep every task concise (1-2 outcome-focused sentences, no speculative '
                    'abstractions or boilerplate checklists), follow any agreed approach in '
                    'Discovery Context and Spec Decisions, and ground paths and conventions in '
                    'the project snapshot.'
                ),
            ]
        )
    )


def plan_tasks_prompt(
    *,
    snapshot: str,
    end_state: str,
    plan_name: str,
    planned_state: str,
    decisions: list[tuple[str, str]] | None = None,
    spec_context: str = '',
) -> Prompt:
    prompt = Prompt().text(snapshot).line_break().sub_heading('Spec End State').text(end_state)
    _append_spec_context(prompt, spec_context)
    _append_decisions(prompt, decisions)
    return (
        prompt.line_break()
        .sub_heading('Plan')
        .text(f'Plan Name: {plan_name}\nPlanned State: {planned_state}')
        .line_break()
        .text(
            'Break this plan into as many or as few concise, ordered, directly executable tasks '
            'as genuinely needed to achieve its Planned State cleanly without artificial padding '
            'or forced task counts. Use the agreed approach in Discovery Context (if provided) '
            "and the project's actual files, layers, and test conventions."
        )
    )


def deviation_fix_plan_prompt(
    *,
    snapshot: str,
    spec_end_state: str,
    plan_name: str,
    plan_planned_state: str,
    task_instructions: str,
    deviation_summary: str,
    task_output: str = '',
    zero_state: list[str] | None = None,
    decisions: list[tuple[str, str]] | None = None,
    spec_context: str = '',
) -> Prompt:
    prompt = (
        Prompt()
        .text(snapshot)
        .line_break()
        .sub_heading('Specification End State')
        .text(spec_end_state)
    )
    _append_spec_context(prompt, spec_context)
    if zero_state:
        prompt.line_break().sub_heading('Zero State Facts').list(zero_state)
    _append_decisions(prompt, decisions)
    prompt.line_break().sub_heading('Originating Plan & Task').text(
        f'Plan Name: {plan_name}\n'
        f'Planned State: {plan_planned_state}\n'
        f'Task Instructions: {task_instructions}'
    )
    cleaned_output = task_output.strip()
    if cleaned_output:
        prompt.line_break().sub_heading('Task Output (Excerpt)').text(cleaned_output[:2000])
    return (
        prompt.line_break()
        .sub_heading('Recorded Deviation')
        .text(deviation_summary)
        .line_break()
        .sub_heading('Required Fields')
        .list(
            [
                (
                    'Evaluate whether this deviation describes an actionable defect, gap, '
                    'workaround, skipped requirement, or divergence from the specification or '
                    'plan that can and should be corrected in this repository.'
                ),
                (
                    'If there is NOTHING to fix (for example, the deviation is purely '
                    'informational, already resolved, or describes a harmless equivalent choice '
                    'with no missing or broken behavior to correct), set `has_fix` to `false`, '
                    '`plan` to `null`, and put a concise 1-sentence explanation in `reason`.'
                ),
                (
                    'If a fix IS possible and warranted, set `has_fix` to `true` and populate '
                    '`plan` with a concise `name`, a clear `planned_state` describing the '
                    'corrected outcome, and concrete, ordered, directly verifiable `tasks` '
                    "grounded in the project's actual files, layers, and test conventions."
                ),
            ]
        )
    )
