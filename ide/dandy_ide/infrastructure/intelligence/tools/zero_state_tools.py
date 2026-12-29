from pathlib import Path
from typing import Any

from dandy.domain.tool.tool import BaseTool, ToolType
from dandy_ide.domain.agent import GeneratedQuestionDraft
from dandy_ide.infrastructure.intelligence.tools.scope import build_read_only_tools
from dandy_ide.infrastructure.intelligence.tools.scout_tools import stamp_project_files

_MAX_QUESTIONS = 4
_MAX_CRITERIA = 6
_MAX_OPTIONS = 4


def _normalize_questions(raw_questions: object) -> tuple[GeneratedQuestionDraft, ...]:
    if not isinstance(raw_questions, list):
        return ()
    drafts: list[GeneratedQuestionDraft] = []
    seen: set[str] = set()
    for item in raw_questions:
        if not isinstance(item, dict):
            continue
        question_text = str(item.get('question') or '').strip()
        if not question_text:
            continue
        key = question_text.casefold()
        if key in seen:
            continue
        seen.add(key)
        context_text = str(item.get('context') or '').strip()
        raw_options = item.get('options')
        options = (
            tuple(
                str(opt).strip() for opt in raw_options if isinstance(opt, str) and str(opt).strip()
            )[:_MAX_OPTIONS]
            if isinstance(raw_options, list)
            else ()
        )
        drafts.append(
            GeneratedQuestionDraft(question=question_text, context=context_text, options=options)
        )
        if len(drafts) >= _MAX_QUESTIONS:
            break
    return tuple(drafts)


def build_zero_state_report_tool(project_root: Path, report_sink: dict[str, object]) -> type:
    class SubmitZeroStateTool(BaseTool):
        name = 'submit_zero_state'
        description = (
            'Submit the verified zero-state analysis grounded in files you actually read. '
            'Provide `facts` (4-6 concrete facts referencing real files/symbols), `spec_name` '
            '(3-7 word title), `end_state` (concise declarative desired end state), `questions` '
            '(0-4 genuine user-owned decisions impossible to discover from code; default []), '
            '`criteria` (2-6 concise, testable completion criteria when questions is empty, else []), '
            '`files` (relative paths inspected), `suggested_tests` (targeted test paths), and '
            '`brief_summary` (concise file/symbol/line map for implementation).'
        )
        action_label = 'Zero State Ready'
        can_mutate_state = False
        can_affect_system = False

        def action_output(self, **kwargs: object) -> str:
            raw_facts = kwargs.get('facts')
            fact_count = len(raw_facts) if isinstance(raw_facts, list) else 0
            raw_files = kwargs.get('files')
            file_count = len(raw_files) if isinstance(raw_files, list) else 0
            if file_count > 0:
                return f'{fact_count} fact(s), {file_count} file(s)'
            return f'{fact_count} fact(s)'

        def handle(
            self,
            facts: list[str],
            spec_name: str = '',
            end_state: str = '',
            # Dynamic seam: LLM tool-call JSON passes question objects as free-form dicts.
            questions: list[dict[str, Any]] | None = None,
            criteria: list[str] | None = None,
            files: list[str] | None = None,
            suggested_tests: list[str] | None = None,
            brief_summary: str = '',
        ) -> str:
            cleaned_facts = tuple(
                dict.fromkeys(
                    str(item).strip()
                    for item in (facts or [])
                    if isinstance(item, str) and item.strip()
                )
            )
            if not cleaned_facts:
                return 'Error: facts must contain at least one concrete codebase fact.'

            parsed_questions = _normalize_questions(questions)
            cleaned_criteria = (
                ()
                if parsed_questions
                else tuple(
                    dict.fromkeys(
                        str(item).strip()
                        for item in (criteria or [])
                        if isinstance(item, str) and item.strip()
                    )
                )[:_MAX_CRITERIA]
            )
            file_list = (
                [str(item).strip() for item in files if isinstance(item, str) and item.strip()]
                if isinstance(files, list)
                else []
            )
            stamps = stamp_project_files(project_root, file_list)
            test_list = tuple(
                dict.fromkeys(
                    str(item).strip()
                    for item in (suggested_tests or [])
                    if isinstance(item, str) and item.strip()
                )
            )
            cleaned_brief = str(brief_summary or '').strip()
            if not cleaned_brief and stamps:
                cleaned_brief = '\n'.join(f'- {fact}' for fact in cleaned_facts)

            report_sink['spec_name'] = ' '.join(str(spec_name or '').split()).strip(' "\'`.,:;!?')
            report_sink['end_state'] = str(end_state or '').strip()
            report_sink['facts'] = cleaned_facts
            report_sink['questions'] = parsed_questions
            report_sink['criteria'] = cleaned_criteria
            report_sink['scout_summary'] = cleaned_brief
            report_sink['file_stamps'] = stamps
            report_sink['suggested_tests'] = test_list
            return (
                f'Zero state recorded ({len(cleaned_facts)} fact(s), '
                f'{len(cleaned_criteria)} criteria, {len(stamps)} file(s) mapped).'
            )

    return SubmitZeroStateTool


def build_zero_state_tools(
    project_root: Path, *, vision_enabled: bool = False, report_sink: dict[str, object]
) -> list[ToolType]:
    tools = build_read_only_tools(vision_enabled=vision_enabled)
    tools.append(build_zero_state_report_tool(project_root, report_sink))
    return tools
