from collections.abc import Sequence

from dandy_ide.domain.agent import (
    BotJobKind,
    BotResult,
    GeneratedPlanDraft,
    GeneratedQuestionDraft,
    GeneratedSpecDraft,
    GeneratedTensionDraft,
)
from dandy_ide.domain.planning.tension import normalize_tension_kind
from dandy_ide.infrastructure.intelligence.intel.discover import DiscoverTitleIntel
from dandy_ide.infrastructure.intelligence.intel.git import CommitMessageIntel
from dandy_ide.infrastructure.intelligence.intel.planning import (
    CriteriaSuggestionIntel,
    DeviationFixPlanIntel,
    PlanDraftIntel,
    PlansAndTasksIntel,
    PlanTasksIntel,
    QuestionDraftIntel,
    SpecClassificationIntel,
    SpecQuestionsIntel,
    SpecTensionsIntel,
    ZeroStateIntel,
)


def parse_facts(text: str) -> tuple[str, ...]:
    facts: list[str] = []
    for line in text.splitlines():
        cleaned = line.strip().lstrip('-*• ').strip()
        if cleaned:
            facts.append(cleaned)
    return tuple(facts)


def parse_plans_and_tasks(text: str) -> tuple[GeneratedPlanDraft, ...]:
    plans: list[GeneratedPlanDraft] = []
    current_name: str | None = None
    current_state: str = ''
    current_tasks: list[str] = []

    def flush() -> None:
        nonlocal current_name, current_state, current_tasks
        if current_name:
            plans.append(
                GeneratedPlanDraft(
                    name=current_name,
                    planned_state=current_state or f'Complete {current_name}',
                    tasks=tuple(current_tasks),
                )
            )
        current_name = None
        current_state = ''
        current_tasks = []

    for raw in text.splitlines():
        line = raw.strip()
        upper = line.upper()
        if upper.startswith('PLAN:'):
            flush()
            current_name = line.split(':', 1)[1].strip()
        elif upper.startswith(('STATE:', 'PLANNED_STATE:')):
            current_state = line.split(':', 1)[1].strip()
        elif upper.startswith('TASK:'):
            task_text = line.split(':', 1)[1].strip()
            if task_text:
                current_tasks.append(task_text)
    flush()
    return tuple(plans)


def parse_tasks(text: str) -> tuple[str, ...]:
    tasks: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if line.upper().startswith('TASK:'):
            cleaned = line.split(':', 1)[1].strip()
            if cleaned:
                tasks.append(cleaned)
        elif line.startswith(('- ', '* ')):
            cleaned = line[2:].strip()
            if cleaned:
                tasks.append(cleaned)
    return tuple(tasks)


def _clean_title(text: str) -> str:
    return ' '.join(text.split()).strip(' "\'`.,:;!?')


def _raw_text(raw: object) -> str:
    text = getattr(raw, 'text', None)
    return str(text if text is not None else raw)


def _extract_question_items(
    items: Sequence[object], *, limit: int = 4
) -> tuple[GeneratedQuestionDraft, ...]:
    drafts: list[GeneratedQuestionDraft] = []
    seen: set[str] = set()
    for item in items:
        if isinstance(item, QuestionDraftIntel):
            question = item.question.strip()
            context = item.context.strip()
            raw_options: Sequence[object] = item.options
        else:
            question = str(getattr(item, 'question', '') or '').strip()
            context = str(getattr(item, 'context', '') or '').strip()
            maybe_options = getattr(item, 'options', None)
            raw_options = maybe_options if isinstance(maybe_options, list) else ()
        if not question:
            continue
        key = question.casefold()
        if key in seen:
            continue
        seen.add(key)
        options = tuple(
            str(opt).strip() for opt in raw_options if isinstance(opt, str) and str(opt).strip()
        )[:4]
        drafts.append(GeneratedQuestionDraft(question=question, context=context, options=options))
        if len(drafts) >= limit:
            break
    return tuple(drafts)


def _extract_questions(raw: object, *, limit: int = 4) -> tuple[GeneratedQuestionDraft, ...]:
    raw_questions = getattr(raw, 'questions', None)
    if not isinstance(raw_questions, list):
        return ()
    return _extract_question_items(raw_questions, limit=limit)


_PLACEHOLDER_PLAN_VALUES: frozenset[str] = frozenset(
    {
        'n/a',
        'na',
        'none',
        'null',
        'nil',
        '-',
        '--',
        'no changes',
        'no changes needed',
        'no changes required',
        'no plan',
        'no plan needed',
        'no plans needed',
        'no work needed',
        'nothing to do',
        'already complete',
        'already completed',
        'already done',
        'already implemented',
    }
)


def _is_placeholder_plan_text(text: str) -> bool:
    normalized = ' '.join(text.strip().lower().strip(' .,:;!?-').split())
    return not normalized or normalized in _PLACEHOLDER_PLAN_VALUES


def _extract_plan_items(items: Sequence[object]) -> tuple[GeneratedPlanDraft, ...]:
    drafts: list[GeneratedPlanDraft] = []
    for item in items:
        if isinstance(item, PlanDraftIntel):
            name = item.name.strip()
            planned_state = item.planned_state.strip()
            raw_tasks: Sequence[object] = item.tasks
        else:
            name = str(getattr(item, 'name', '') or '').strip()
            planned_state = str(getattr(item, 'planned_state', '') or '').strip()
            maybe_tasks = getattr(item, 'tasks', None)
            raw_tasks = maybe_tasks if isinstance(maybe_tasks, list) else ()
        if not name or _is_placeholder_plan_text(name):
            continue
        tasks = tuple(
            cleaned
            for raw_task in raw_tasks
            if (cleaned := str(raw_task).strip()) and not _is_placeholder_plan_text(cleaned)
        )
        if _is_placeholder_plan_text(planned_state) and not tasks:
            continue
        resolved_state = (
            f'Complete {name}' if _is_placeholder_plan_text(planned_state) else planned_state
        )
        drafts.append(GeneratedPlanDraft(name=name, planned_state=resolved_state, tasks=tasks))
    return tuple(drafts)


def _extract_classify_spec(kind: str, raw: object) -> BotResult:
    if isinstance(raw, SpecClassificationIntel):
        return BotResult(
            success=True,
            kind=kind,
            spec_name=_clean_title(raw.spec_name),
            end_state=raw.end_state.strip(),
            questions=_extract_question_items(raw.questions, limit=2),
            is_quick=raw.is_quick,
            classification_reason=' '.join(raw.reason.split()).strip(),
        )
    raw_is_quick = getattr(raw, 'is_quick', None)
    is_valid = isinstance(raw_is_quick, bool)
    raw_spec_name = getattr(raw, 'spec_name', '')
    raw_end_state = getattr(raw, 'end_state', '')
    raw_reason = getattr(raw, 'reason', '')
    return BotResult(
        success=is_valid,
        kind=kind,
        spec_name=_clean_title(raw_spec_name) if isinstance(raw_spec_name, str) else '',
        end_state=raw_end_state.strip() if isinstance(raw_end_state, str) else '',
        questions=_extract_questions(raw, limit=2),
        is_quick=raw_is_quick if is_valid else False,
        classification_reason=(
            ' '.join(raw_reason.split()).strip() if isinstance(raw_reason, str) else ''
        ),
        error='' if is_valid else 'Invalid classification response',
    )


def _extract_commit_message(kind: str, raw: object) -> BotResult:
    raw_message = (
        raw.message.strip()
        if isinstance(raw, CommitMessageIntel)
        else str(getattr(raw, 'message', None) or _raw_text(raw)).strip()
    )
    cleaned = ' '.join(raw_message.splitlines()[0].split()).strip(' "\'`') if raw_message else ''
    return BotResult(
        success=bool(cleaned),
        kind=kind,
        reply=cleaned,
        error='' if cleaned else 'Empty commit message',
    )


def _extract_zero_state(kind: str, raw: object) -> BotResult:
    if isinstance(raw, tuple) and len(raw) == 2 and isinstance(raw[1], dict):
        agent_output, report_sink = raw
        raw_facts = report_sink.get('facts')
        facts = (
            tuple(str(fact).strip() for fact in raw_facts if str(fact).strip())
            if isinstance(raw_facts, (list, tuple))
            else parse_facts(_raw_text(agent_output))
        )
        raw_spec_name = report_sink.get('spec_name', '')
        spec_name = _clean_title(raw_spec_name) if isinstance(raw_spec_name, str) else ''
        raw_end_state = report_sink.get('end_state', '')
        end_state = raw_end_state.strip() if isinstance(raw_end_state, str) else ''
        raw_questions = report_sink.get('questions')
        questions = (
            tuple(item for item in raw_questions if isinstance(item, GeneratedQuestionDraft))[:4]
            if isinstance(raw_questions, (list, tuple))
            else ()
        )
        raw_criteria = report_sink.get('criteria')
        criteria = (
            ()
            if questions
            else tuple(
                dict.fromkeys(
                    str(item).strip()
                    for item in (raw_criteria if isinstance(raw_criteria, (list, tuple)) else ())
                    if isinstance(item, str) and item.strip()
                )
            )[:6]
        )
        scout_summary = str(report_sink.get('scout_summary') or '').strip()
        raw_stamps = report_sink.get('file_stamps')
        scout_files = tuple(raw_stamps) if isinstance(raw_stamps, (list, tuple)) else ()
        raw_tests = report_sink.get('suggested_tests')
        scout_tests = (
            tuple(str(item).strip() for item in raw_tests if str(item).strip())
            if isinstance(raw_tests, (list, tuple))
            else ()
        )
        return BotResult(
            success=bool(facts),
            kind=kind,
            facts=facts,
            criteria=criteria,
            spec_name=spec_name,
            end_state=end_state,
            questions=questions,
            scout_summary=scout_summary,
            scout_files=scout_files,  # type: ignore[arg-type]
            scout_tests=scout_tests,
            error='' if facts else 'Empty zero-state response',
        )
    if isinstance(raw, ZeroStateIntel):
        facts = tuple(fact.strip() for fact in raw.facts if fact.strip())
        spec_name = _clean_title(raw.spec_name)
        end_state = raw.end_state.strip()
        questions = _extract_question_items(raw.questions, limit=4)
        raw_criteria: Sequence[object] = raw.criteria
    else:
        raw_facts = getattr(raw, 'facts', None)
        facts = (
            tuple(str(fact).strip() for fact in raw_facts if str(fact).strip())
            if isinstance(raw_facts, list)
            else parse_facts(_raw_text(raw))
        )
        raw_spec_name = getattr(raw, 'spec_name', '')
        spec_name = _clean_title(raw_spec_name) if isinstance(raw_spec_name, str) else ''
        raw_end_state = getattr(raw, 'end_state', '')
        end_state = raw_end_state.strip() if isinstance(raw_end_state, str) else ''
        questions = _extract_questions(raw, limit=4)
        maybe_criteria = getattr(raw, 'criteria', None)
        raw_criteria = maybe_criteria if isinstance(maybe_criteria, list) else ()
    criteria = (
        ()
        if questions
        else tuple(
            dict.fromkeys(
                str(item).strip() for item in raw_criteria if isinstance(item, str) and item.strip()
            )
        )[:6]
    )
    return BotResult(
        success=bool(facts),
        kind=kind,
        facts=facts,
        criteria=criteria,
        spec_name=spec_name,
        end_state=end_state,
        questions=questions,
        error='' if facts else 'Empty zero-state response',
    )


def _extract_suggest_criteria(kind: str, raw: object) -> BotResult:
    if isinstance(raw, CriteriaSuggestionIntel):
        criteria = tuple(item.strip() for item in raw.criteria if item.strip())[:6]
    else:
        raw_criteria = getattr(raw, 'criteria', None)
        criteria = (
            tuple(str(item).strip() for item in raw_criteria if str(item).strip())[:6]
            if isinstance(raw_criteria, list)
            else parse_facts(_raw_text(raw))[:6]
        )
    return BotResult(
        success=bool(criteria),
        kind=kind,
        criteria=criteria,
        error='' if criteria else 'No criteria suggested',
    )


def _extract_plans_and_tasks(kind: str, raw: object) -> BotResult:
    already_complete = False
    had_raw_items = False
    if isinstance(raw, PlansAndTasksIntel):
        already_complete = bool(raw.already_complete)
        had_raw_items = bool(raw.plans)
        plans = _extract_plan_items(raw.plans)
    else:
        raw_already_complete = getattr(raw, 'already_complete', False)
        already_complete = (
            bool(raw_already_complete) if isinstance(raw_already_complete, bool) else False
        )
        raw_plans = getattr(raw, 'plans', None)
        if isinstance(raw_plans, list):
            had_raw_items = bool(raw_plans)
            plans = _extract_plan_items(raw_plans)
        else:
            plans = parse_plans_and_tasks(_raw_text(raw))
    if not plans and (already_complete or had_raw_items):
        return BotResult(success=True, kind=kind, plans=(), already_complete=True)
    return BotResult(
        success=bool(plans), kind=kind, plans=plans, error='' if plans else 'No plans parsed'
    )


def _extract_plan_tasks(kind: str, raw: object) -> BotResult:
    if isinstance(raw, PlanTasksIntel):
        tasks = tuple(task.strip() for task in raw.tasks if task.strip())
    else:
        raw_tasks = getattr(raw, 'tasks', None)
        tasks = (
            tuple(str(task).strip() for task in raw_tasks if str(task).strip())
            if isinstance(raw_tasks, list)
            else parse_tasks(_raw_text(raw))
        )
    return BotResult(
        success=bool(tasks), kind=kind, tasks=tasks, error='' if tasks else 'No tasks parsed'
    )


def _extract_deviation_fix_plan(kind: str, raw: object) -> BotResult:
    if isinstance(raw, DeviationFixPlanIntel):
        has_fix = raw.has_fix
        reason = ' '.join(raw.reason.split()).strip()
        raw_plan: object | None = raw.plan
    else:
        raw_has_fix = getattr(raw, 'has_fix', True)
        has_fix = bool(raw_has_fix) if isinstance(raw_has_fix, bool) else True
        raw_reason = getattr(raw, 'reason', '')
        reason = ' '.join(raw_reason.split()).strip() if isinstance(raw_reason, str) else ''
        raw_plan = getattr(raw, 'plan', None)

    if not has_fix or raw_plan is None:
        return BotResult(
            success=False, kind=kind, error=reason or 'Nothing to fix for this deviation'
        )

    plans = _extract_plan_items([raw_plan])
    if not plans:
        return BotResult(
            success=False, kind=kind, error=reason or 'Nothing to fix for this deviation'
        )
    return BotResult(success=True, kind=kind, plans=plans)


def _extract_validate_criteria(kind: str, raw: object) -> BotResult:
    if isinstance(raw, tuple) and len(raw) == 3:
        agent_output, verified_indices, plan_drafts = raw
        validated = tuple(
            sorted(
                {
                    int(index)
                    for index in verified_indices
                    if isinstance(index, int) and not isinstance(index, bool)
                }
            )
        )
        return BotResult(
            success=True,
            kind=kind,
            reply=_raw_text(agent_output).strip(),
            validated_criteria=validated,
            plans=tuple(plan_drafts),
        )
    raw_indices = getattr(raw, 'validated_criteria', None)
    validated = tuple(
        sorted(
            {
                int(index)
                for index in (raw_indices if isinstance(raw_indices, list) else [])
                if isinstance(index, int) and not isinstance(index, bool)
            }
        )
    )
    raw_follow_ups = getattr(raw, 'follow_up_plans', None)
    follow_up_drafts = (
        _extract_plan_items(raw_follow_ups) if isinstance(raw_follow_ups, list) else ()
    )
    return BotResult(success=True, kind=kind, validated_criteria=validated, plans=follow_up_drafts)


def _extract_discover(kind: str, raw: object) -> BotResult:
    if isinstance(raw, tuple) and len(raw) in (3, 4):
        if len(raw) == 4:
            agent_output, specs_tuple, plans_tuple, actions_tuple = raw
        else:
            agent_output, specs_tuple, plans_tuple = raw
            actions_tuple = ()
        reply_text = _raw_text(agent_output).strip()
        return BotResult(
            success=bool(reply_text or specs_tuple or plans_tuple or actions_tuple),
            kind=kind,
            reply=reply_text,
            specs=tuple(specs_tuple),
            plans=tuple(plans_tuple),
            actions=tuple(actions_tuple),
        )
    reply_text = str(getattr(raw, 'reply', None) or _raw_text(raw)).strip()
    raw_specs = getattr(raw, 'create_specs', None)
    spec_drafts: list[GeneratedSpecDraft] = []
    if isinstance(raw_specs, list):
        for item in raw_specs:
            end_state = str(getattr(item, 'end_state', '') or '').strip()
            raw_criteria = getattr(item, 'criteria', None)
            criteria = tuple(
                str(criterion).strip()
                for criterion in (raw_criteria if isinstance(raw_criteria, list) else [])
                if str(criterion).strip()
            )
            if end_state:
                spec_drafts.append(GeneratedSpecDraft(end_state=end_state, criteria=criteria))
    raw_plans = getattr(raw, 'create_plans', None)
    plan_drafts = _extract_plan_items(raw_plans) if isinstance(raw_plans, list) else ()
    return BotResult(
        success=bool(reply_text or spec_drafts or plan_drafts),
        kind=kind,
        reply=reply_text,
        specs=tuple(spec_drafts),
        plans=plan_drafts,
    )


def _extract_discover_title(kind: str, raw: object) -> BotResult:
    raw_title = (
        raw.title
        if isinstance(raw, DiscoverTitleIntel)
        else str(getattr(raw, 'title', None) or _raw_text(raw))
    )
    cleaned_title = _clean_title(raw_title)
    return BotResult(success=bool(cleaned_title), kind=kind, reply=cleaned_title)


def _extract_task_scout(kind: str, raw: object) -> BotResult:
    if isinstance(raw, tuple) and len(raw) == 4:
        output, summary_text, file_stamps, suggested_tests = raw
        resolved_summary = str(summary_text or '').strip() or _raw_text(output).strip()
        return BotResult(
            success=bool(resolved_summary),
            kind=kind,
            scout_summary=resolved_summary,
            scout_files=tuple(file_stamps),
            scout_tests=tuple(suggested_tests),
        )
    summary_text = _raw_text(raw).strip()
    return BotResult(success=bool(summary_text), kind=kind, scout_summary=summary_text)


def _extract_spec_tensions(kind: str, raw: object) -> BotResult:
    raw_items: Sequence[object] = (
        raw.tensions
        if isinstance(raw, SpecTensionsIntel)
        else (getattr(raw, 'tensions', None) or ())
    )
    tensions: list[GeneratedTensionDraft] = []
    seen_claims: set[str] = set()
    for item in raw_items:
        claim_text = str(getattr(item, 'claim', '') or '').strip()
        cleaned_claim = ' '.join(claim_text.split())
        if not cleaned_claim or cleaned_claim.lower() in seen_claims:
            continue
        raw_evidence = getattr(item, 'evidence', None) or ()
        evidence = tuple(
            dict.fromkeys(
                str(entry).strip()
                for entry in raw_evidence
                if isinstance(entry, str) and entry.strip()
            )
        )[:4]
        raw_criteria = getattr(item, 'proposed_criteria', None) or ()
        proposed_criteria = tuple(
            dict.fromkeys(
                str(entry).strip()
                for entry in raw_criteria
                if isinstance(entry, str) and entry.strip()
            )
        )[:4]
        proposed_end_state = str(getattr(item, 'proposed_end_state', '') or '').strip()
        tensions.append(
            GeneratedTensionDraft(
                kind=normalize_tension_kind(getattr(item, 'kind', 'blind_spot')),
                claim=cleaned_claim,
                evidence=evidence,
                proposed_end_state=proposed_end_state,
                proposed_criteria=proposed_criteria,
            )
        )
        seen_claims.add(cleaned_claim.lower())
        if len(tensions) >= 3:
            break
    return BotResult(success=True, kind=kind, tensions=tuple(tensions))


_EXTRACTORS = {
    BotJobKind.CLASSIFY_SPEC: _extract_classify_spec,
    BotJobKind.COMMIT_MESSAGE: _extract_commit_message,
    BotJobKind.ZERO_STATE: _extract_zero_state,
    BotJobKind.SPEC_QUESTIONS: lambda kind, raw: BotResult(
        success=True,
        kind=kind,
        questions=(
            _extract_question_items(raw.questions, limit=4)
            if isinstance(raw, SpecQuestionsIntel)
            else _extract_questions(raw, limit=4)
        ),
    ),
    BotJobKind.SPEC_TENSIONS: _extract_spec_tensions,
    BotJobKind.SUGGEST_CRITERIA: _extract_suggest_criteria,
    BotJobKind.PLANS_AND_TASKS: _extract_plans_and_tasks,
    BotJobKind.PLAN_TASKS: _extract_plan_tasks,
    BotJobKind.DEVIATION_FIX_PLAN: _extract_deviation_fix_plan,
    BotJobKind.VALIDATE_CRITERIA: _extract_validate_criteria,
    BotJobKind.DISCOVER: _extract_discover,
    BotJobKind.DISCOVER_TITLE: _extract_discover_title,
    BotJobKind.TASK_SCOUT: _extract_task_scout,
}


def extract_bot_result(kind: BotJobKind | str, raw: object) -> BotResult:
    extractor = _EXTRACTORS.get(kind)
    if extractor is not None:
        return extractor(kind, raw)
    reply = _raw_text(raw).strip()
    return BotResult(success=bool(reply), kind=kind, reply=reply)
