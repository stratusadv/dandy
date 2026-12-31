from dandy import Prompt

from dandy_ide.domain.planning.classification import QUICK_SPEC_CRITERIA
from dandy_ide.infrastructure.intelligence.prompts.shared_rules import (
    CRITERIA_COUNT_RULE,
    END_STATE_CONCISENESS_RULE,
    QUESTIONING_BAR_RULE,
)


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
                    f"`end_state`: convert the user's input into a desired end state. "
                    f'{END_STATE_CONCISENESS_RULE}'
                ),
                (
                    '`reason`: a single short sentence (under 18 words) explaining why this '
                    'is Quick or Full.'
                ),
                (
                    '`questions`: ONLY if `is_quick` is `true`, include 1-2 short clarifying '
                    f'questions when strictly necessary. {QUESTIONING_BAR_RULE} If `is_quick` '
                    'is `false`, return `[]`.'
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
                QUESTIONING_BAR_RULE,
                (
                    'NEVER repeat, rephrase, second-guess, or drill into minor details of a '
                    'question already asked or a choice already settled in Discovery Context '
                    'or Existing Questions & Decisions.'
                ),
                'Return at most 4 genuinely required questions.',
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
            f'Suggest {CRITERIA_COUNT_RULE} Incorporate the End State, Discovery Context, and '
            'every user decision above without duplicating existing criteria.'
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
                    'If the Zero State facts show the desired End State and every Completion '
                    'Criterion are ALREADY completely satisfied in the codebase with no '
                    'remaining work, return `plans: []` and `already_complete: true`. NEVER '
                    'emit a placeholder plan such as "N/A", "None", or "No changes needed".'
                ),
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
                    'arbitrary plan count, never split a single-file rewrite or compression '
                    'across multiple plans, and never create a standalone audit or '
                    'scratch-ledger plan before making edits.'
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


def spec_tensions_prompt(
    *,
    snapshot: str,
    end_state: str,
    zero_state: list[str],
    spec_context: str = '',
    axioms: list[str] | None = None,
    recent_specs: list[str] | None = None,
    challenge_level: str = 'balanced',
) -> Prompt:
    prompt = (
        Prompt().text(snapshot).line_break().sub_heading('Specification End State').text(end_state)
    )
    _append_spec_context(prompt, spec_context)
    prompt.line_break().sub_heading('Zero State Facts').list(zero_state or ['None'])
    if axioms:
        prompt.line_break().sub_heading('Project Axioms (User Principles)').list(axioms)
    if recent_specs:
        prompt.line_break().sub_heading('Recent Specifications').list(recent_specs)
    level = str(challenge_level or 'balanced').strip().lower()
    intensity_rule = (
        'Challenge Level is RELENTLESS: actively probe the premise and surface 1 to 3 sharp, '
        'non-obvious tensions (contradictions, deeper root causes, blind spots, or a bolder alien '
        'angle) that upgrade the spec before any code is written.'
        if level == 'relentless'
        else (
            'Challenge Level is BALANCED: return `tensions: []` when the spec is already sharp '
            'and sound. Only emit 1 to 3 tensions when you spot a genuine contradiction with the '
            'codebase or Project Axioms, a deeper root cause beneath a symptom, a real blind spot, '
            'or a dramatically cleaner alternative.'
        )
    )
    return (
        prompt.line_break()
        .sub_heading('Crucible Rules')
        .list(
            [
                intensity_rule,
                (
                    'Valid `kind` values: `contradiction`, `deeper_root`, `alien_angle`, '
                    '`blind_spot`.'
                ),
                (
                    'Keep each `claim` razor-sharp (1-2 concise sentences, zero fluff). Every '
                    'tension MUST cite concrete `evidence` (actual file paths, symbols, zero-state '
                    'facts, prior specs, or Project Axioms) — never generic engineering advice.'
                ),
                (
                    'When a tension suggests a concrete upgrade, populate `proposed_end_state` '
                    'and/or `proposed_criteria` so the user can adopt it in one click.'
                ),
            ]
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
