from dataclasses import dataclass, field
from pathlib import Path

from dandy_ide.domain.agent import ActivityBeat, BotResult
from dandy_ide.domain.console import (
    AgentConsole,
    ConsoleEntry,
    ConsoleEntryKind,
    console_entry_from_beat,
    current_timestamp,
)
from dandy_ide.domain.events import (
    FeedbackEvent,
    Notification,
    NotificationKind,
    NotificationUrgency,
)
from dandy_ide.domain.exceptions import (
    EntityNotFoundUsageError,
    InvalidPlanUsageError,
    InvalidSpecificationUsageError,
    SpecQuestionsUnansweredUsageError,
)
from dandy_ide.domain.planning import (
    MAX_SENTINEL_RETRIES,
    PLAN_APPROVAL_DELAY_SECONDS,
    SPEC_MODE_AUTO,
    SPEC_MODE_QUICK,
    Deviation,
    Plan,
    SpecKind,
    SpecQuestion,
    Specification,
    SpecificationLibrary,
    Task,
    TaskBrief,
    WorkStatus,
    normalize_spec_mode,
)
from dandy_ide.domain.repositories import AgentRunner, BotRunner, SentinelRunner

MAX_ACTIVITY_LOG = 12


@dataclass
class PollSummary:
    changed: bool = False
    turns_recorded: int = 0
    events: list[FeedbackEvent] = field(default_factory=list)
    notifications: list[Notification] = field(default_factory=list)
    notice: str | None = None


class PlanningService:
    def __init__(
        self,
        agent_runner: AgentRunner,
        bot_runner: BotRunner,
        library: SpecificationLibrary | None = None,
        console: AgentConsole | None = None,
        head_sha_provider: object | None = None,
        sentinel_runner: SentinelRunner | None = None,
    ) -> None:
        self.library = library if library is not None else SpecificationLibrary()
        self._agent = agent_runner
        self._bot = bot_runner
        self._sentinel = sentinel_runner
        self._console = console
        self._head_sha_provider = head_sha_provider
        self._classification_jobs: dict[str, str] = {}
        self._classification_raw_input: dict[str, str] = {}
        self._zero_state_jobs: dict[str, str] = {}
        self._zero_state_force_name: set[str] = set()
        self._zero_state_refine_end_state: dict[str, str] = {}
        self._question_jobs: dict[str, str] = {}
        self._followup_question_jobs: set[str] = set()
        self._criteria_suggest_jobs: dict[str, str] = {}
        self._plans_gen_jobs: dict[str, str] = {}
        self._tasks_gen_jobs: dict[str, tuple[str, str]] = {}
        self._deviation_fix_jobs: dict[str, tuple[str, str, str, str]] = {}
        self._criteria_validation_jobs: dict[str, str] = {}
        self._scout_jobs: dict[str, tuple[str, str, str, str]] = {}
        self._sentinel_jobs: dict[str, tuple[str, str]] = {}
        self._pending_spec_briefs: dict[str, TaskBrief] = {}
        self._active_task: tuple[str, str, str, str] | None = None
        self._last_halted_plan_id: str | None = None
        self._task_queue: list[tuple[str, str, str]] = []
        self.activity: list[ActivityBeat] = []

    def _log_console(
        self,
        kind: ConsoleEntryKind,
        source: str,
        message: str,
        *,
        plan_id: str | None = None,
        task_id: str | None = None,
        session_key: str | None = None,
    ) -> None:
        if self._console is None:
            return
        self._console.append(
            ConsoleEntry(
                timestamp=current_timestamp(),
                kind=kind,
                source=source,
                message=message.strip(),
                plan_id=plan_id,
                task_id=task_id,
                session_key=session_key,
            )
        )

    @property
    def active_worker_count(self) -> int:
        count = (
            len(self._classification_jobs)
            + len(self._zero_state_jobs)
            + len(self._question_jobs)
            + len(self._criteria_suggest_jobs)
            + len(self._plans_gen_jobs)
            + len(self._tasks_gen_jobs)
            + len(self._deviation_fix_jobs)
            + len(self._criteria_validation_jobs)
            + len(self._scout_jobs)
            + len(self._sentinel_jobs)
        )
        if self._active_task is not None:
            count += 1
        return count

    @property
    def has_pending_approval_countdown(self) -> bool:
        for spec in self.library.active_specs:
            for plan in spec.active_plans:
                if plan.status == WorkStatus.APPROVED and plan.approval_countdown > 0.0:
                    return True
        return False

    @property
    def is_agent_running(self) -> bool:
        return self._active_task is not None

    @property
    def resumable_plan_id(self) -> str | None:
        if self._active_task is not None:
            return None

        def _can_resume(plan: Plan) -> bool:
            if plan.archived:
                return False
            if plan.status not in (WorkStatus.HALTED, WorkStatus.ERRORED):
                return False
            return any(
                task.status not in (WorkStatus.COMPLETE, WorkStatus.IN_PROGRESS)
                for task in plan.active_tasks
            )

        if self._last_halted_plan_id is not None:
            try:
                spec, plan = self.library.locate_plan(self._last_halted_plan_id)
                if not spec.archived and _can_resume(plan):
                    return plan.id
            except EntityNotFoundUsageError:
                self._last_halted_plan_id = None

        selected_spec = self.library.selected_spec
        if selected_spec is not None and not selected_spec.archived:
            selected_plan = selected_spec.selected_plan
            if selected_plan is not None and _can_resume(selected_plan):
                return selected_plan.id

        for spec in self.library.active_specs:
            for plan in spec.active_plans:
                if _can_resume(plan):
                    return plan.id
        return None

    @property
    def queued_task_count(self) -> int:
        return len(self._task_queue)

    def active_task_context(self) -> tuple[str, str, str] | None:
        if self._active_task is None:
            return None
        spec_id, plan_id, task_id, _ = self._active_task
        try:
            spec = self.library.find_spec(spec_id)
            plan = spec.find_plan(plan_id)
            task = plan.find_task(task_id)
        except EntityNotFoundUsageError:
            return None
        return (plan.name, task.instructions, f'plan-{plan.id}')

    def _drop_zero_state_jobs_for(self, spec_id: str) -> None:
        stale_ids = [
            job_id for job_id, owner_id in self._zero_state_jobs.items() if owner_id == spec_id
        ]
        for job_id in stale_ids:
            del self._zero_state_jobs[job_id]
            self._zero_state_force_name.discard(job_id)
            self._zero_state_refine_end_state.pop(job_id, None)

    def _drop_question_jobs_for(self, spec_id: str) -> None:
        stale_ids = [
            job_id for job_id, owner_id in self._question_jobs.items() if owner_id == spec_id
        ]
        for job_id in stale_ids:
            del self._question_jobs[job_id]
            self._followup_question_jobs.discard(job_id)

    def _drop_spec_jobs(self, spec_id: str) -> None:
        self._drop_zero_state_jobs_for(spec_id)
        self._drop_question_jobs_for(spec_id)
        for job_id in [
            candidate
            for candidate, (owner_spec_id, _p, _t, _d) in self._deviation_fix_jobs.items()
            if owner_spec_id == spec_id
        ]:
            del self._deviation_fix_jobs[job_id]
        for mapping in (
            self._classification_jobs,
            self._criteria_suggest_jobs,
            self._plans_gen_jobs,
            self._criteria_validation_jobs,
        ):
            for job_id in [
                candidate for candidate, owner_id in mapping.items() if owner_id == spec_id
            ]:
                del mapping[job_id]
                self._classification_raw_input.pop(job_id, None)

    @staticmethod
    def build_seeded_task_brief(
        project_root: str,
        *,
        files: list[str] | tuple[str, ...] = (),
        suggested_tests: list[str] | tuple[str, ...] = (),
    ) -> TaskBrief | None:
        cleaned_tests = tuple(
            dict.fromkeys(
                str(test).strip()
                for test in suggested_tests
                if isinstance(test, str) and str(test).strip()
            )
        )
        stamps: list[tuple[str, int, int]] = []
        seen_files: set[str] = set()
        if project_root:
            resolved_root = Path(project_root).resolve()
            for raw in files:
                cleaned = str(raw or '').strip()
                if not cleaned:
                    continue
                candidate = Path(cleaned)
                resolved = (
                    candidate if candidate.is_absolute() else resolved_root / candidate
                ).resolve()
                if not resolved.is_relative_to(resolved_root) or not resolved.is_file():
                    continue
                rel = resolved.relative_to(resolved_root).as_posix()
                if rel in seen_files:
                    continue
                seen_files.add(rel)
                try:
                    stat = resolved.stat()
                except OSError:
                    continue
                stamps.append((rel, int(stat.st_mtime_ns), int(stat.st_size)))
        if not stamps and not cleaned_tests:
            return None
        summary_parts: list[str] = []
        if stamps:
            file_list = ', '.join(rel for rel, _, _ in stamps)
            summary_parts.append(f'Pre-mapped files from Discover chat: {file_list}')
        else:
            summary_parts.append('Pre-mapped test targets from Discover chat.')
        return TaskBrief(
            summary='\n'.join(summary_parts),
            file_stamps=tuple(stamps),
            suggested_tests=cleaned_tests,
        )

    @staticmethod
    def _spec_context_with_attachments(
        spec_context: str,
        image_paths: list[str] | tuple[str, ...],
        file_paths: list[str] | tuple[str, ...] = (),
    ) -> str:
        sections: list[str] = []
        cleaned_context = spec_context.strip()
        if cleaned_context:
            sections.append(cleaned_context)
        cleaned_images = [path.strip() for path in image_paths if path.strip()]
        if cleaned_images:
            lines = '\n'.join(f'- {path}' for path in cleaned_images)
            sections.append(f'Attached Reference Images:\n{lines}')
        cleaned_files = [path.strip() for path in file_paths if path.strip()]
        if cleaned_files:
            lines = '\n'.join(f'- {path}' for path in cleaned_files)
            sections.append(f'Attached Reference Files:\n{lines}')
        return '\n\n'.join(sections)

    @staticmethod
    def _image_kwargs(image_paths: list[str] | tuple[str, ...]) -> dict[str, tuple[str, ...]]:
        cleaned = tuple(path.strip() for path in image_paths if path.strip())
        return {'image_paths': cleaned} if cleaned else {}

    @staticmethod
    def _attachment_kwargs(
        image_paths: list[str] | tuple[str, ...], file_paths: list[str] | tuple[str, ...] = ()
    ) -> dict[str, tuple[str, ...]]:
        kwargs: dict[str, tuple[str, ...]] = {}
        cleaned_images = tuple(path.strip() for path in image_paths if path.strip())
        cleaned_files = tuple(path.strip() for path in file_paths if path.strip())
        if cleaned_images:
            kwargs['image_paths'] = cleaned_images
        if cleaned_files:
            kwargs['file_paths'] = cleaned_files
        return kwargs

    def _start_zero_state_job(
        self,
        spec: Specification,
        project_root: str,
        *,
        force_name: bool = False,
        refine_end_state: bool = False,
        console_message: str | None = None,
    ) -> str:
        self._drop_zero_state_jobs_for(spec.id)
        spec.begin_zero_state()
        job_id = self._bot.start_zero_state(
            spec.end_state,
            project_root,
            spec_context=self._spec_context_with_attachments(
                spec.context, spec.image_paths, spec.file_paths
            ),
            **self._image_kwargs(spec.image_paths),
        )
        self._zero_state_jobs[job_id] = spec.id
        if force_name:
            self._zero_state_force_name.add(job_id)
        if refine_end_state:
            self._zero_state_refine_end_state[job_id] = spec.end_state
        self._log_console(
            ConsoleEntryKind.BOT,
            'Zero State',
            console_message or f"Discovering project facts for '{spec.title}'",
        )
        return job_id

    def _activate_quick_spec(
        self,
        spec: Specification,
        *,
        summary: PollSummary | None = None,
        initial_brief: TaskBrief | None = None,
    ) -> Plan:
        spec.kind = SpecKind.QUICK
        spec.classifying = False
        spec.pending_quick_approval = False
        plan_name = (spec.name.strip() or spec.default_name)[:64]
        plan = spec.add_plan(plan_name, spec.end_state)
        task = plan.add_task(spec.end_state)
        seeded_brief = (
            initial_brief
            if initial_brief is not None
            else self._pending_spec_briefs.pop(spec.id, None)
        )
        if seeded_brief is not None:
            task.brief = seeded_brief
        plan.set_status(WorkStatus.APPROVED)
        plan.approval_countdown = PLAN_APPROVAL_DELAY_SECONDS
        spec.status = WorkStatus.APPROVED
        reason_suffix = f' ({spec.classification_reason})' if spec.classification_reason else ''
        self._log_console(
            ConsoleEntryKind.SYSTEM,
            plan.name,
            f'Quick spec auto-approved{reason_suffix} — starting in {int(PLAN_APPROVAL_DELAY_SECONDS)}s',
            plan_id=plan.id,
        )
        if summary is not None:
            summary.events.append(FeedbackEvent.COMPLETE)
            summary.notice = (
                f"Quick spec '{spec.title}' — auto-approved, starting in "
                f'{int(PLAN_APPROVAL_DELAY_SECONDS)}s'
            )
        return plan

    def create_spec(
        self,
        end_state: str,
        project_root: str,
        name: str = '',
        *,
        mode: str = SPEC_MODE_AUTO,
        context: str = '',
        source_chat_id: str | None = None,
        initial_zero_state: list[str] | tuple[str, ...] | None = None,
        initial_brief: TaskBrief | None = None,
        image_paths: list[str] | tuple[str, ...] = (),
        file_paths: list[str] | tuple[str, ...] = (),
    ) -> Specification:
        normalized_mode = normalize_spec_mode(mode)
        cleaned_images = tuple(
            dict.fromkeys(
                str(path).strip() for path in image_paths if isinstance(path, str) and path.strip()
            )
        )
        cleaned_files = tuple(
            dict.fromkeys(
                str(path).strip() for path in file_paths if isinstance(path, str) and path.strip()
            )
        )
        cleaned_zero_state = [
            str(fact).strip()
            for fact in (initial_zero_state or ())
            if isinstance(fact, str) and str(fact).strip()
        ]
        if normalized_mode == SPEC_MODE_QUICK:
            spec = self.library.create_spec(
                end_state,
                name=name,
                kind=SpecKind.QUICK,
                context=context,
                source_chat_id=source_chat_id,
                image_paths=cleaned_images,
                file_paths=cleaned_files,
            )
            self._activate_quick_spec(spec, initial_brief=initial_brief)
            return spec
        if normalized_mode == SPEC_MODE_AUTO:
            job_id = self._bot.start_classify_spec(
                end_state,
                project_root,
                spec_context=self._spec_context_with_attachments(
                    context, cleaned_images, cleaned_files
                ),
                **self._image_kwargs(cleaned_images),
            )
            if job_id is not None:
                spec = self.library.create_spec(
                    end_state,
                    name=name,
                    kind=SpecKind.FULL,
                    context=context,
                    source_chat_id=source_chat_id,
                    image_paths=cleaned_images,
                    file_paths=cleaned_files,
                )
                if cleaned_zero_state:
                    spec.complete_zero_state(cleaned_zero_state)
                if initial_brief is not None:
                    self._pending_spec_briefs[spec.id] = initial_brief
                spec.classifying = True
                self._classification_jobs[job_id] = spec.id
                self._classification_raw_input[job_id] = spec.end_state
                self._log_console(
                    ConsoleEntryKind.BOT,
                    'Triage',
                    f"Shaping end state & classifying '{spec.title}' (Quick vs Full)",
                )
                return spec
        spec = self.library.create_spec(
            end_state,
            name=name,
            kind=SpecKind.FULL,
            context=context,
            source_chat_id=source_chat_id,
            image_paths=cleaned_images,
            file_paths=cleaned_files,
        )
        if cleaned_zero_state:
            spec.complete_zero_state(cleaned_zero_state)
            if initial_brief is not None:
                self._pending_spec_briefs[spec.id] = initial_brief
            return spec
        if initial_brief is not None:
            self._pending_spec_briefs[spec.id] = initial_brief
        self._start_zero_state_job(spec, project_root, force_name=False, refine_end_state=True)
        return spec

    def convert_spec_to_full(self, project_root: str, spec_id: str | None = None) -> Specification:
        spec = self._resolve_spec(spec_id)
        if spec.archived:
            error_message = 'Restore specification before converting to full'
            raise InvalidSpecificationUsageError(error_message)
        if not spec.is_quick:
            return spec
        if any(task.status == WorkStatus.IN_PROGRESS for plan in spec.plans for task in plan.tasks):
            error_message = 'Halt the running task before converting this Quick spec to Full'
            raise InvalidSpecificationUsageError(error_message)
        self._drop_spec_jobs(spec.id)
        for plan in spec.plans:
            if plan.status == WorkStatus.APPROVED and plan.approval_countdown > 0.0:
                plan.approval_countdown = 0.0
                plan.set_status(WorkStatus.PLANNING)
        spec.convert_to_full()
        spec.status = WorkStatus.PLANNING
        if project_root:
            self._start_zero_state_job(
                spec,
                project_root,
                force_name=False,
                console_message=(f"Converted '{spec.title}' to Full spec — gathering zero state"),
            )
        return spec

    def update_spec(
        self,
        *,
        name: str | None = None,
        end_state: str | None = None,
        context: str | None = None,
        project_root: str = '',
        regenerate_zero_state: bool = True,
        spec_id: str | None = None,
    ) -> Specification:
        spec = self._resolve_spec(spec_id)
        end_state_changed = spec.update(name=name, end_state=end_state, context=context)
        if end_state_changed and regenerate_zero_state and project_root:
            self._start_zero_state_job(
                spec,
                project_root,
                force_name=not spec.name_customized,
                console_message=(f"Regenerating zero state after editing '{spec.title}'"),
            )
        return spec

    def regenerate_zero_state(
        self, project_root: str, spec_id: str | None = None, *, regenerate_name: bool = True
    ) -> str:
        spec = self._resolve_spec(spec_id)
        if spec.archived:
            error_message = 'Restore specification before regenerating zero state'
            raise InvalidSpecificationUsageError(error_message)
        if not spec.can_revise:
            error_message = 'Cannot regenerate zero state after plans have been generated'
            raise InvalidSpecificationUsageError(error_message)
        return self._start_zero_state_job(
            spec,
            project_root,
            force_name=regenerate_name,
            console_message=(
                f"Regenerating zero state and spec name for '{spec.title}'"
                if regenerate_name
                else f"Regenerating zero state for '{spec.title}'"
            ),
        )

    def remake_spec(self, spec_id: str | None = None) -> Specification:
        spec = self._resolve_spec(spec_id)
        if spec.archived:
            error_message = 'Restore specification before remaking'
            raise InvalidSpecificationUsageError(error_message)
        if not spec.can_revise:
            error_message = 'Cannot remake specification after plans have been generated'
            raise InvalidSpecificationUsageError(error_message)
        self._drop_spec_jobs(spec.id)
        self.library.remove_spec(spec.id)
        self._log_console(ConsoleEntryKind.SYSTEM, 'Spec', f"Remaking specification '{spec.title}'")
        return spec

    def select_spec(self, spec_id: str) -> Specification:
        return self.library.select_spec(spec_id)

    def remove_spec(self, spec_id: str) -> None:
        self._drop_spec_jobs(spec_id)
        self.library.remove_spec(spec_id)

    def add_criterion(self, text: str, spec_id: str | None = None) -> str:
        spec = self._resolve_spec(spec_id)
        return spec.add_criterion(text)

    def remove_criterion(self, index: int, spec_id: str | None = None) -> str:
        spec = self._resolve_spec(spec_id)
        return spec.remove_criterion(index)

    def set_spec_status(self, status: WorkStatus, spec_id: str | None = None) -> Specification:
        spec = self._resolve_spec(spec_id)
        spec.set_status(status)
        return spec

    def set_spec_archived(self, archived: bool, spec_id: str | None = None) -> Specification:
        spec = self._resolve_spec(spec_id)
        if archived and self._active_task is not None and self._active_task[0] == spec.id:
            error_message = 'Halt the running agent before archiving this specification'
            raise InvalidSpecificationUsageError(error_message)
        spec.set_archived(archived)
        if archived:
            self._task_queue = [queued for queued in self._task_queue if queued[0] != spec.id]
        return spec

    def _start_question_check_job(
        self, spec: Specification, project_root: str, *, is_followup: bool
    ) -> str | None:
        existing = [(item.question, item.answer) for item in spec.questions]
        job_id = self._bot.start_spec_questions(
            spec.end_state,
            list(spec.zero_state),
            existing,
            project_root,
            spec_context=self._spec_context_with_attachments(
                spec.context, spec.image_paths, spec.file_paths
            ),
            is_followup=is_followup,
            **self._image_kwargs(spec.image_paths),
        )
        if job_id is None:
            return None
        self._drop_question_jobs_for(spec.id)
        spec.asking_questions = True
        self._question_jobs[job_id] = spec.id
        if is_followup:
            self._followup_question_jobs.add(job_id)
        self._log_console(
            ConsoleEntryKind.BOT,
            'Questions',
            (
                f"Reviewing answers for any follow-up questions on '{spec.title}'"
                if is_followup
                else f"Checking for clarifying questions on '{spec.title}'"
            ),
        )
        return job_id

    def _finalize_answered_spec(self, spec: Specification, project_root: str) -> tuple[bool, bool]:
        if spec.pending_quick_approval and spec.is_quick and not spec.archived:
            self._activate_quick_spec(spec)
            return True, False
        self._reconcile_spec_attention(spec)
        criteria_suggested = False
        if spec.can_revise and not spec.is_quick:
            criteria_suggested = self._start_suggest_criteria_job(spec, project_root) is not None
        return False, criteria_suggested

    def ask_spec_questions(self, project_root: str, spec_id: str | None = None) -> str | None:
        spec = self._resolve_spec(spec_id)
        if spec.archived:
            error_message = 'Restore specification before asking clarifying questions'
            raise InvalidSpecificationUsageError(error_message)
        if not spec.can_revise:
            error_message = 'Cannot ask clarifying questions once plans exist'
            raise InvalidSpecificationUsageError(error_message)
        return self._start_question_check_job(spec, project_root, is_followup=False)

    def suggest_spec_criteria(self, project_root: str, spec_id: str | None = None) -> str | None:
        spec = self._resolve_spec(spec_id)
        if spec.archived:
            error_message = 'Restore specification before suggesting completion criteria'
            raise InvalidSpecificationUsageError(error_message)
        if spec.is_quick:
            error_message = 'Quick specifications do not use completion criteria'
            raise InvalidSpecificationUsageError(error_message)
        if not spec.can_revise:
            error_message = 'Cannot suggest completion criteria once plans exist'
            raise InvalidSpecificationUsageError(error_message)
        if not spec.zero_state_ready:
            error_message = 'Wait for Zero State to finish before suggesting criteria'
            raise InvalidSpecificationUsageError(error_message)
        if spec.suggesting_criteria:
            return None
        return self._start_suggest_criteria_job(spec, project_root)

    def _start_suggest_criteria_job(self, spec: Specification, project_root: str) -> str | None:
        if not spec.can_revise or spec.is_quick:
            return None
        job_id = self._bot.start_suggest_criteria(
            spec.end_state,
            list(spec.zero_state),
            spec.decisions_summary,
            list(spec.criteria),
            project_root,
            spec_context=self._spec_context_with_attachments(
                spec.context, spec.image_paths, spec.file_paths
            ),
            **self._image_kwargs(spec.image_paths),
        )
        if job_id is None:
            return None
        spec.suggesting_criteria = True
        self._criteria_suggest_jobs[job_id] = spec.id
        self._log_console(
            ConsoleEntryKind.BOT,
            'Criteria',
            f"Drafting suggested completion criteria for '{spec.title}'",
        )
        return job_id

    def answer_spec_question(
        self, question_id: str, answer: str, project_root: str, spec_id: str | None = None
    ) -> tuple[Specification, SpecQuestion, bool, bool, bool]:
        """Answer a spec question.

        Returns ``(spec, question, quick_activated, criteria_suggested, followup_checking)``.
        """
        spec = self._resolve_spec(spec_id)
        was_unanswered = spec.has_unanswered_questions
        previous_answer = spec.find_question(question_id).answer
        question = spec.answer_question(question_id, answer)
        answer_changed = previous_answer != question.answer
        self._log_console(
            ConsoleEntryKind.SYSTEM,
            'Questions',
            f"Answered '{question.question[:60]}' -> {question.answer}",
        )
        quick_activated = False
        criteria_suggested = False
        followup_checking = False
        if (was_unanswered or answer_changed) and not spec.has_unanswered_questions:
            if spec.can_revise and not spec.archived:
                job_id = self._start_question_check_job(spec, project_root, is_followup=True)
                if job_id is not None:
                    followup_checking = True
                    self._reconcile_spec_attention(spec)
                else:
                    quick_activated, criteria_suggested = self._finalize_answered_spec(
                        spec, project_root
                    )
            else:
                self._reconcile_spec_attention(spec)
        return (spec, question, quick_activated, criteria_suggested, followup_checking)

    def generate_plans_and_tasks(self, project_root: str, spec_id: str | None = None) -> str:
        spec = self._resolve_spec(spec_id)
        if spec.has_unanswered_questions:
            count = spec.unanswered_question_count
            error_message = f'Answer {count} spec question{"s" if count != 1 else ""} before generating plans (q)'
            raise SpecQuestionsUnansweredUsageError(error_message)
        if spec.asking_questions:
            error_message = (
                'Checking answers for follow-up questions — wait a moment before generating plans'
            )
            raise SpecQuestionsUnansweredUsageError(error_message)
        if not spec.is_valid:
            error_message = 'Specification requires end state, criteria, and completed zero state before generating plans'
            raise InvalidSpecificationUsageError(error_message)
        spec.generating_plans = True
        decisions = spec.decisions_summary
        job_id = self._bot.start_plans_and_tasks(
            spec.end_state,
            list(spec.criteria),
            list(spec.zero_state),
            project_root,
            decisions=decisions,
            spec_context=self._spec_context_with_attachments(
                spec.context, spec.image_paths, spec.file_paths
            ),
            **self._image_kwargs(spec.image_paths),
        )
        self._plans_gen_jobs[job_id] = spec.id
        self._log_console(
            ConsoleEntryKind.BOT, 'Planner', f"Generating back-plans and tasks for '{spec.title}'"
        )
        return job_id

    def is_planning_deviation_fix(self, deviation_id: str) -> bool:
        return any(
            tracked_dev_id == deviation_id
            for _spec_id, _plan_id, _task_id, tracked_dev_id in self._deviation_fix_jobs.values()
        )

    def plan_deviation_fix(self, deviation_id: str, project_root: str) -> str:
        spec, plan, task, found_id = self.library.locate_deviation(deviation_id)
        deviation = next((dev for dev in task.deviations if dev.id == found_id), None)
        if deviation is None:
            error_message = f'deviation not found: {deviation_id}'
            raise EntityNotFoundUsageError(error_message)
        if spec.archived:
            error_message = 'Restore specification before planning a deviation fix'
            raise InvalidSpecificationUsageError(error_message)
        if not deviation.summary.strip():
            error_message = 'Nothing to fix: deviation has no details'
            raise InvalidPlanUsageError(error_message)
        if self.is_planning_deviation_fix(deviation.id):
            error_message = 'Already planning a fix for this deviation'
            raise InvalidPlanUsageError(error_message)
        job_id = self._bot.start_deviation_fix_plan(
            spec.end_state,
            plan.name,
            plan.planned_state,
            task.instructions,
            deviation.summary,
            project_root,
            task_output=task.output,
            zero_state=list(spec.zero_state),
            decisions=spec.decisions_summary,
            spec_context=self._spec_context_with_attachments(
                spec.context, spec.image_paths, spec.file_paths
            ),
            **self._image_kwargs(spec.image_paths),
        )
        if job_id is None:
            error_message = 'Nothing to fix: deviation fix planner is unavailable'
            raise InvalidPlanUsageError(error_message)
        self._deviation_fix_jobs[job_id] = (spec.id, plan.id, task.id, deviation.id)
        self._log_console(
            ConsoleEntryKind.BOT,
            'Planner',
            f"Planning fix for deviation on '{plan.name}'",
            plan_id=plan.id,
            task_id=task.id,
        )
        return job_id

    def create_plan(self, name: str, planned_state: str = '', spec_id: str | None = None) -> Plan:
        spec = self._resolve_spec(spec_id)
        return spec.add_plan(name, planned_state)

    def select_plan(self, plan_id: str, spec_id: str | None = None) -> Plan:
        if spec_id is not None:
            spec = self.library.select_spec(spec_id)
            return spec.select_plan(plan_id)
        spec, plan = self.library.locate_plan(plan_id)
        self.library.selected_spec_id = spec.id
        spec.selected_plan_id = plan.id
        return plan

    def update_plan(
        self, name: str | None = None, planned_state: str | None = None, plan_id: str | None = None
    ) -> Plan:
        _, plan = self._resolve_plan(plan_id)
        plan.update(name=name, planned_state=planned_state)
        return plan

    def promote_spec(self, spec_id: str | None = None) -> bool:
        spec = self._resolve_spec(spec_id)
        return self.library.promote_spec(spec.id)

    def demote_spec(self, spec_id: str | None = None) -> bool:
        spec = self._resolve_spec(spec_id)
        return self.library.demote_spec(spec.id)

    def promote_plan(self, plan_id: str | None = None) -> bool:
        spec, plan = self._resolve_plan(plan_id)
        return spec.promote_plan(plan.id)

    def demote_plan(self, plan_id: str | None = None) -> bool:
        spec, plan = self._resolve_plan(plan_id)
        return spec.demote_plan(plan.id)

    def remove_plan(self, plan_id: str) -> None:
        spec, plan = self.library.locate_plan(plan_id)
        spec.remove_plan(plan.id)

    def set_plan_status(
        self, status: WorkStatus, plan_id: str | None = None, *, project_root: str = ''
    ) -> Plan:
        spec, plan = self._resolve_plan(plan_id)
        plan.set_status(status)
        if status == WorkStatus.APPROVED and not plan.archived:
            plan.approval_countdown = PLAN_APPROVAL_DELAY_SECONDS
            self._log_console(
                ConsoleEntryKind.SYSTEM,
                plan.name,
                f'Approved — auto-starting in {int(PLAN_APPROVAL_DELAY_SECONDS)}s',
                plan_id=plan.id,
            )
            if project_root:
                self._maybe_start_scout_for_plan(spec, plan, project_root)
        else:
            plan.approval_countdown = 0.0
        if status == WorkStatus.COMPLETE:
            self._finish_or_validate_spec(spec, project_root)
        return plan

    def steer_plan(self, note: str, plan_id: str | None = None) -> str:
        _, plan = self._resolve_plan(plan_id)
        cleaned = plan.add_steering_note(note)
        if cleaned:
            delivered_live = self._active_task is not None and self._active_task[1] == plan.id
            if delivered_live:
                self._agent.steer(cleaned)
            self._log_console(
                ConsoleEntryKind.SYSTEM,
                plan.name,
                (
                    f'Live steering sent to active task: {cleaned}'
                    if delivered_live
                    else f'Steering guidance: {cleaned}'
                ),
                plan_id=plan.id,
                session_key=f'plan-{plan.id}',
            )
        return cleaned

    def approve_plan(self, plan_id: str | None = None, *, project_root: str = '') -> Plan:
        return self.set_plan_status(WorkStatus.APPROVED, plan_id=plan_id, project_root=project_root)

    def cancel_plan_approval(self, plan_id: str | None = None) -> Plan:
        _, plan = self._resolve_plan(plan_id)
        if plan.status == WorkStatus.APPROVED and plan.approval_countdown > 0.0:
            plan.approval_countdown = 0.0
            plan.set_status(WorkStatus.PLANNING)
            self._log_console(
                ConsoleEntryKind.SYSTEM,
                plan.name,
                'Approval cancelled — returned to Planning',
                plan_id=plan.id,
            )
        return plan

    def _reconcile_spec_attention(self, spec: Specification) -> None:
        if spec.archived:
            return
        if spec.has_unanswered_questions:
            if spec.status not in (WorkStatus.ERRORED, WorkStatus.COMPLETE):
                spec.status = WorkStatus.ATTENTION
            return
        any_running = any(plan.status == WorkStatus.IN_PROGRESS for plan in spec.active_plans)
        any_attention = any(plan.status == WorkStatus.ATTENTION for plan in spec.active_plans)
        if any_attention and not any_running:
            if spec.status not in (WorkStatus.ERRORED, WorkStatus.COMPLETE):
                spec.status = WorkStatus.ATTENTION
            return
        if spec.status == WorkStatus.ATTENTION:
            if any_running or spec.validating_criteria:
                spec.status = WorkStatus.IN_PROGRESS
            elif spec.all_plans_complete and (
                spec.is_quick or not spec.criteria or spec.all_criteria_complete
            ):
                spec.status = WorkStatus.COMPLETE
            else:
                spec.status = WorkStatus.PLANNING

    def _finish_or_validate_spec(
        self, spec: Specification, project_root: str, *, summary: PollSummary | None = None
    ) -> None:
        if (
            spec.is_quick
            and not spec.archived
            and spec.all_plans_complete
            and spec.unacknowledged_deviation_count == 0
        ):
            spec.status = WorkStatus.COMPLETE
            self._log_console(
                ConsoleEntryKind.TASK, spec.title, f"Quick spec '{spec.title}' complete"
            )
            if summary is not None:
                summary.events.append(FeedbackEvent.SPEC_COMPLETE)
                summary.notifications.append(
                    Notification(
                        kind=NotificationKind.SPEC_COMPLETE,
                        title='Spec Complete',
                        body=f"Quick spec '{spec.title}' finished",
                    )
                )
                summary.notice = f"Quick spec '{spec.title}' complete"
            return
        if project_root:
            self.start_criteria_validation(spec, project_root)

    def start_criteria_validation(self, spec: Specification, project_root: str) -> str | None:
        if not spec.can_validate_criteria:
            return None
        baseline_sha = next(
            (plan.checkpoint_sha for plan in spec.active_plans if plan.checkpoint_sha.strip()), ''
        )
        job_id = self._bot.start_validate_criteria(
            spec.end_state,
            list(spec.criteria),
            [plan.name for plan in spec.active_plans],
            project_root,
            completed_criteria=list(spec.completed_criteria),
            baseline_checkpoint_sha=baseline_sha,
        )
        if job_id is None:
            return None
        spec.validating_criteria = True
        spec.status = WorkStatus.IN_PROGRESS
        self._criteria_validation_jobs[job_id] = spec.id
        remaining = len(spec.criteria) - len(spec.completed_criteria)
        self._log_console(
            ConsoleEntryKind.BOT,
            'Validator',
            f"Validating {remaining} outstanding / {len(spec.criteria)} completion criteria for '{spec.title}'",
        )
        return job_id

    def validate_spec_criteria(self, project_root: str, spec_id: str | None = None) -> str | None:
        spec = self._resolve_spec(spec_id)
        return self.start_criteria_validation(spec, project_root)

    def tick_approvals(self, dt: float, project_root: str) -> PollSummary:
        summary = PollSummary()
        elapsed = max(0.0, dt)
        if elapsed <= 0.0:
            return summary
        for spec in self.library.active_specs:
            for plan in spec.active_plans:
                if plan.status != WorkStatus.APPROVED:
                    continue
                if plan.approval_countdown > 0.0:
                    plan.approval_countdown = max(0.0, plan.approval_countdown - elapsed)
                if plan.approval_countdown == 0.0 and self._active_task is None:
                    has_runnable = any(
                        task.status not in (WorkStatus.COMPLETE, WorkStatus.IN_PROGRESS)
                        for task in plan.active_tasks
                    )
                    if not has_runnable:
                        continue
                    try:
                        started = self.run_plan(project_root, plan.id)
                    except InvalidPlanUsageError:
                        continue
                    if started > 0:
                        summary.changed = True
                        summary.events.append(FeedbackEvent.CREATE)
                        summary.notice = f"Auto-started approved plan '{plan.name}'"
        return summary

    def set_plan_archived(
        self, archived: bool, plan_id: str | None = None, *, project_root: str = ''
    ) -> Plan:
        spec, plan = self._resolve_plan(plan_id)
        if archived and self._active_task is not None and self._active_task[1] == plan.id:
            error_message = 'Halt the running agent before archiving this plan'
            raise InvalidPlanUsageError(error_message)
        plan.set_archived(archived)
        if archived:
            plan.approval_countdown = 0.0
            self._task_queue = [queued for queued in self._task_queue if queued[1] != plan.id]
            if spec.all_plans_complete:
                self._finish_or_validate_spec(spec, project_root)
            self._reconcile_spec_attention(spec)
        return plan

    def generate_plan_tasks(self, project_root: str, plan_id: str | None = None) -> str:
        spec, plan = self._resolve_plan(plan_id)
        if not plan.is_valid:
            error_message = 'Plan must have both a name and planned state before generating tasks'
            raise InvalidPlanUsageError(error_message)
        plan.generating_tasks = True
        decisions = spec.decisions_summary
        job_id = self._bot.start_plan_tasks(
            spec.end_state,
            plan.name,
            plan.planned_state,
            project_root,
            decisions=decisions,
            spec_context=self._spec_context_with_attachments(
                spec.context, spec.image_paths, spec.file_paths
            ),
            **self._image_kwargs(spec.image_paths),
        )
        self._tasks_gen_jobs[job_id] = (spec.id, plan.id)
        self._log_console(
            ConsoleEntryKind.BOT,
            'Planner',
            f"Generating tasks for plan '{plan.name}'",
            plan_id=plan.id,
        )
        return job_id

    def create_task(self, instructions: str, plan_id: str | None = None) -> Task:
        _, plan = self._resolve_plan(plan_id)
        return plan.add_task(instructions)

    def select_task(self, task_id: str) -> Task:
        spec, plan, task = self.library.locate_task(task_id)
        self.library.selected_spec_id = spec.id
        spec.selected_plan_id = plan.id
        plan.selected_task_id = task.id
        return task

    def remove_task(self, task_id: str) -> None:
        _, plan, task = self.library.locate_task(task_id)
        plan.remove_task(task.id)

    def update_task(self, instructions: str, task_id: str | None = None) -> Task:
        _, _, task = self._resolve_task(task_id)
        task.update(instructions)
        return task

    def promote_task(self, task_id: str | None = None) -> bool:
        _, plan, task = self._resolve_task(task_id)
        return plan.promote_task(task.id)

    def demote_task(self, task_id: str | None = None) -> bool:
        _, plan, task = self._resolve_task(task_id)
        return plan.demote_task(task.id)

    def set_task_status(
        self, status: WorkStatus, task_id: str | None = None, *, project_root: str = ''
    ) -> Task:
        spec, plan, task = self._resolve_task(task_id)
        task.status = status
        active = plan.active_tasks
        all_done = bool(active) and all(item.status == WorkStatus.COMPLETE for item in active)
        if (
            status == WorkStatus.COMPLETE
            and all_done
            and plan.status in (WorkStatus.IN_PROGRESS, WorkStatus.REVIEWING, WorkStatus.APPROVED)
        ):
            if plan.has_unacknowledged_deviations:
                plan.status = WorkStatus.ATTENTION
                self._reconcile_spec_attention(spec)
            else:
                plan.status = WorkStatus.COMPLETE
                self._finish_or_validate_spec(spec, project_root)
                self._reconcile_spec_attention(spec)
        return task

    def set_task_archived(self, archived: bool, task_id: str | None = None) -> Task:
        _, _, task = self._resolve_task(task_id)
        if archived and self._active_task is not None and self._active_task[2] == task.id:
            error_message = 'Halt the running agent before archiving this task'
            raise InvalidPlanUsageError(error_message)
        task.set_archived(archived)
        if archived:
            self._task_queue = [queued for queued in self._task_queue if queued[2] != task.id]
        return task

    def record_deviation(self, summary: str, task_id: str | None = None) -> Deviation:
        spec, plan, task = self._resolve_task(task_id)
        deviation = task.record_deviation(summary)
        active = plan.active_tasks
        all_done = bool(active) and all(item.status == WorkStatus.COMPLETE for item in active)
        if all_done and plan.status in (
            WorkStatus.IN_PROGRESS,
            WorkStatus.REVIEWING,
            WorkStatus.COMPLETE,
        ):
            plan.status = WorkStatus.ATTENTION
            self._reconcile_spec_attention(spec)
        self._log_console(
            ConsoleEntryKind.DEVIATION,
            plan.name,
            deviation.summary,
            plan_id=plan.id,
            task_id=task.id,
            session_key=f'plan-{plan.id}',
        )
        return deviation

    def acknowledge_deviation(self, deviation_id: str, *, project_root: str = '') -> Deviation:
        spec, plan, task, _ = self.library.locate_deviation(deviation_id)
        deviation = task.acknowledge_deviation(deviation_id)
        active = plan.active_tasks
        all_done = bool(active) and all(item.status == WorkStatus.COMPLETE for item in active)
        if (
            all_done
            and plan.status
            in (
                WorkStatus.ATTENTION,
                WorkStatus.REVIEWING,
                WorkStatus.IN_PROGRESS,
                WorkStatus.COMPLETE,
            )
            and not plan.has_unacknowledged_deviations
        ):
            if plan.status != WorkStatus.COMPLETE:
                plan.status = WorkStatus.COMPLETE
                self._log_console(
                    ConsoleEntryKind.TASK,
                    plan.name,
                    f"Plan '{plan.name}' complete after deviation review",
                    plan_id=plan.id,
                    session_key=f'plan-{plan.id}',
                )
            self._finish_or_validate_spec(spec, project_root)
            self._reconcile_spec_attention(spec)
        return deviation

    def unacknowledge_deviation(self, deviation_id: str) -> Deviation:
        spec, plan, task, _ = self.library.locate_deviation(deviation_id)
        deviation = task.unacknowledge_deviation(deviation_id)
        if plan.status == WorkStatus.COMPLETE and plan.has_unacknowledged_deviations:
            plan.status = WorkStatus.ATTENTION
            self._log_console(
                ConsoleEntryKind.DEVIATION,
                plan.name,
                f"Deviation unacknowledged on '{plan.name}' — plan needs attention",
                plan_id=plan.id,
                session_key=f'plan-{plan.id}',
            )
            if spec.status == WorkStatus.COMPLETE:
                spec.status = WorkStatus.ATTENTION
        self._reconcile_spec_attention(spec)
        return deviation

    def run_task(self, project_root: str, task_id: str | None = None) -> Task:
        spec, plan, task = self._resolve_task(task_id)
        if spec.archived or plan.archived or task.archived:
            error_message = 'Restore archived item before running task'
            raise InvalidPlanUsageError(error_message)
        entry = (spec.id, plan.id, task.id)
        if self._active_task is None:
            self._launch_task(spec, plan, task, project_root)
        elif entry not in self._task_queue and self._active_task[:3] != entry:
            task.status = WorkStatus.APPROVED
            self._task_queue.append(entry)
            self._log_console(
                ConsoleEntryKind.SYSTEM,
                plan.name,
                f'Queued task: {task.instructions}',
                plan_id=plan.id,
                task_id=task.id,
                session_key=f'plan-{plan.id}',
            )
        return task

    def run_plan(self, project_root: str, plan_id: str | None = None) -> int:
        spec, plan = self._resolve_plan(plan_id)
        if spec.archived or plan.archived:
            error_message = 'Restore archived item before running plan'
            raise InvalidPlanUsageError(error_message)
        runnable = [
            task
            for task in plan.active_tasks
            if task.status not in (WorkStatus.COMPLETE, WorkStatus.IN_PROGRESS)
        ]
        if not runnable:
            return 0
        plan.status = WorkStatus.IN_PROGRESS
        plan.approval_countdown = 0.0
        if self._last_halted_plan_id == plan.id:
            self._last_halted_plan_id = None
        if spec.status in (
            WorkStatus.PLANNING,
            WorkStatus.APPROVED,
            WorkStatus.REVIEWING,
            WorkStatus.ATTENTION,
            WorkStatus.HALTED,
            WorkStatus.ERRORED,
        ):
            spec.status = WorkStatus.IN_PROGRESS
        started = 0
        for task in runnable:
            entry = (spec.id, plan.id, task.id)
            if self._active_task is None:
                self._launch_task(spec, plan, task, project_root)
                started += 1
            elif entry not in self._task_queue and self._active_task[:3] != entry:
                task.status = WorkStatus.APPROVED
                self._task_queue.append(entry)
                started += 1
        if started > 1:
            self._log_console(
                ConsoleEntryKind.SYSTEM,
                plan.name,
                f'Queued {started - 1} additional task(s) in session plan-{plan.id}',
                plan_id=plan.id,
                session_key=f'plan-{plan.id}',
            )
        return started

    def resume_plan(self, project_root: str, plan_id: str | None = None) -> int:
        target_id = plan_id if plan_id is not None else self.resumable_plan_id
        if target_id is None:
            return 0
        spec, plan = self._resolve_plan(target_id)
        if spec.archived or plan.archived:
            error_message = 'Restore archived item before resuming plan'
            raise InvalidPlanUsageError(error_message)
        plan.approval_countdown = 0.0
        self._last_halted_plan_id = None
        return self.run_plan(project_root, plan.id)

    def halt_agent(self) -> bool:
        halted = False
        if self._active_task is not None:
            spec_id, plan_id, task_id, _ = self._active_task
            self._agent.stop()
            plan_name = 'Agent'
            try:
                spec = self.library.find_spec(spec_id)
                plan = spec.find_plan(plan_id)
                task = plan.find_task(task_id)
                plan_name = plan.name
                task.status = WorkStatus.HALTED
                task.run_id = None
                plan.status = WorkStatus.HALTED
                self._last_halted_plan_id = plan.id
                if spec.status == WorkStatus.IN_PROGRESS and not any(
                    other.status == WorkStatus.IN_PROGRESS for other in spec.active_plans
                ):
                    spec.status = WorkStatus.HALTED
            except EntityNotFoundUsageError:
                pass
            self._active_task = None
            self._log_console(
                ConsoleEntryKind.SYSTEM,
                plan_name,
                'Agent halted by user',
                plan_id=plan_id,
                task_id=task_id,
                session_key=f'plan-{plan_id}',
            )
            halted = True
        if self._task_queue:
            dropped = len(self._task_queue)
            self._task_queue.clear()
            self._log_console(ConsoleEntryKind.SYSTEM, 'Queue', f'Cleared {dropped} queued task(s)')
            halted = True
        if self._scout_jobs:
            self._bot.cancel_scouts()
            for spec_id, plan_id, task_id, _ in self._scout_jobs.values():
                try:
                    task = self.library.find_spec(spec_id).find_plan(plan_id).find_task(task_id)
                    task.scouting = False
                except EntityNotFoundUsageError:
                    pass
            self._scout_jobs.clear()
        if self._sentinel_jobs:
            if self._sentinel is not None:
                self._sentinel.cancel()
            for spec_id, plan_id in self._sentinel_jobs.values():
                try:
                    plan = self.library.find_spec(spec_id).find_plan(plan_id)
                    plan.verifying = False
                    if plan.status == WorkStatus.IN_PROGRESS:
                        plan.status = WorkStatus.HALTED
                except EntityNotFoundUsageError:
                    pass
            self._sentinel_jobs.clear()
            halted = True
        for spec in self.library.specifications:
            for plan in spec.plans:
                if plan.approval_countdown > 0.0:
                    plan.approval_countdown = 0.0
                    plan.status = WorkStatus.HALTED
                    self._last_halted_plan_id = plan.id
                    halted = True
        return halted

    def close(self) -> None:
        if self._sentinel is not None:
            self._sentinel.close()

    def reset(self) -> None:
        self.halt_agent()
        self._last_halted_plan_id = None
        self._classification_jobs.clear()
        self._classification_raw_input.clear()
        self._zero_state_jobs.clear()
        self._zero_state_force_name.clear()
        self._zero_state_refine_end_state.clear()
        self._question_jobs.clear()
        self._followup_question_jobs.clear()
        self._criteria_suggest_jobs.clear()
        self._plans_gen_jobs.clear()
        self._tasks_gen_jobs.clear()
        self._deviation_fix_jobs.clear()
        self._criteria_validation_jobs.clear()
        self._scout_jobs.clear()
        self._sentinel_jobs.clear()
        self._pending_spec_briefs.clear()
        self._task_queue.clear()
        self.activity.clear()
        self.library = SpecificationLibrary()

    def poll(self, project_root: str) -> PollSummary:
        summary = PollSummary()
        self._drain_bot_crew_activity()
        self._poll_classification_jobs(summary, project_root)
        self._poll_zero_state_jobs(summary, project_root)
        self._poll_question_jobs(summary, project_root)
        self._poll_criteria_suggest_jobs(summary)
        self._poll_plans_gen_jobs(summary)
        self._poll_tasks_gen_jobs(summary)
        self._poll_deviation_fix_jobs(summary)
        self._poll_criteria_validation_jobs(summary)
        self._poll_scout_jobs(summary)
        self._poll_sentinel_jobs(project_root, summary)
        self._poll_agent(project_root, summary)
        return summary

    def _poll_classification_jobs(self, summary: PollSummary, project_root: str) -> None:
        for job_id, spec_id in list(self._classification_jobs.items()):
            result = self._bot.poll(job_id)
            if result is None:
                continue
            del self._classification_jobs[job_id]
            original_input = self._classification_raw_input.pop(job_id, None)
            summary.changed = True
            summary.turns_recorded += 1
            try:
                spec = self.library.find_spec(spec_id)
            except EntityNotFoundUsageError:
                continue
            spec.classifying = False
            if result.success and result.spec_name:
                spec.apply_generated_name(result.spec_name, force=False)
            converted_end_state = False
            if (
                result.success
                and result.end_state
                and original_input is not None
                and spec.end_state == original_input
            ):
                spec.apply_generated_end_state(result.end_state)
                converted_end_state = True
            if result.success and result.is_quick is True:
                spec.classification_reason = result.classification_reason
                if result.questions:
                    spec.kind = SpecKind.QUICK
                    spec.pending_quick_approval = True
                    for draft in result.questions:
                        spec.add_question(
                            draft.question, context=draft.context, options=draft.options
                        )
                    self._reconcile_spec_attention(spec)
                    q_count = spec.unanswered_question_count
                    summary.events.append(FeedbackEvent.DEVIATION)
                    summary.notice = (
                        f"Quick spec '{spec.title}' has {q_count} question"
                        f'{"s" if q_count != 1 else ""} — press q to answer'
                    )
                    self._log_console(
                        ConsoleEntryKind.BOT,
                        'Questions',
                        f"Holding quick spec '{spec.title}' for {q_count} clarifying question"
                        f'{"s" if q_count != 1 else ""}',
                    )
                else:
                    self._activate_quick_spec(spec, summary=summary)
            else:
                spec.kind = SpecKind.FULL
                reason = result.classification_reason if result.success else ''
                spec.classification_reason = reason
                if spec.zero_state_ready and spec.zero_state:
                    self._log_console(
                        ConsoleEntryKind.BOT,
                        'Triage',
                        f"Classified '{spec.title}' as Full — using {len(spec.zero_state)} pre-verified fact(s) from Discover",
                    )
                else:
                    detail = (
                        f"Classified '{spec.title}' as Full ({reason}) — gathering zero state"
                        if reason
                        else f"Defaulting '{spec.title}' to Full spec — gathering zero state"
                    )
                    self._start_zero_state_job(
                        spec,
                        project_root,
                        force_name=False,
                        refine_end_state=not converted_end_state,
                        console_message=detail,
                    )

    def _poll_zero_state_jobs(self, summary: PollSummary, project_root: str) -> None:
        for job_id, spec_id in list(self._zero_state_jobs.items()):
            result = self._bot.poll(job_id)
            if result is None:
                continue
            del self._zero_state_jobs[job_id]
            force_name = job_id in self._zero_state_force_name
            self._zero_state_force_name.discard(job_id)
            original_input = self._zero_state_refine_end_state.pop(job_id, None)
            summary.changed = True
            summary.turns_recorded += 1
            try:
                spec = self.library.find_spec(spec_id)
            except EntityNotFoundUsageError:
                continue
            if result.success and result.facts:
                if (
                    result.end_state
                    and original_input is not None
                    and spec.end_state == original_input
                ):
                    spec.apply_generated_end_state(result.end_state)
                spec.complete_zero_state(list(result.facts))
                if result.spec_name:
                    spec.apply_generated_name(result.spec_name, force=force_name)
                added_questions = 0
                for draft in result.questions:
                    before = len(spec.questions)
                    spec.add_question(draft.question, context=draft.context, options=draft.options)
                    if len(spec.questions) > before:
                        added_questions += 1
                summary.events.append(
                    FeedbackEvent.DEVIATION if added_questions > 0 else FeedbackEvent.COMPLETE
                )
                if added_questions > 0:
                    self._reconcile_spec_attention(spec)
                    q_count = spec.unanswered_question_count
                    summary.notifications.append(
                        Notification(
                            kind=NotificationKind.QUESTIONS_READY,
                            title='Questions Ready',
                            body=(
                                f'{q_count} clarifying question'
                                f"{'s' if q_count != 1 else ''} waiting on '{spec.title}'"
                            ),
                        )
                    )
                    summary.notice = (
                        f'Zero state ready ({len(spec.zero_state)} facts · '
                        f'{q_count} question{"s" if q_count != 1 else ""} — press q)'
                    )
                    self._log_console(
                        ConsoleEntryKind.BOT,
                        'Questions',
                        f'Raised {added_questions} clarifying question'
                        f"{'s' if added_questions != 1 else ''} for '{spec.title}'",
                    )
                else:
                    criteria_suggested = False
                    if (
                        spec.can_suggest_criteria
                        and not spec.criteria
                        and not spec.has_unanswered_questions
                    ):
                        criteria_suggested = (
                            self._start_suggest_criteria_job(spec, project_root) is not None
                        )
                    if criteria_suggested:
                        summary.notice = (
                            f'Zero state ready ({len(spec.zero_state)} facts)'
                            ' — suggesting completion criteria...'
                        )
                    else:
                        summary.notice = f'Zero state ready ({len(spec.zero_state)} facts)'
                self._log_console(
                    ConsoleEntryKind.BOT,
                    'Zero State',
                    f"Ready for '{spec.title}' ({len(spec.zero_state)} facts)",
                )
            else:
                spec.zero_state_working = False
                summary.events.append(FeedbackEvent.ERROR)
                error_text = result.error or 'Failed to gather zero state'
                summary.notice = error_text
                self._log_console(ConsoleEntryKind.ERROR, 'Zero State', error_text)

    def _poll_question_jobs(self, summary: PollSummary, project_root: str) -> None:
        for job_id, spec_id in list(self._question_jobs.items()):
            result = self._bot.poll(job_id)
            if result is None:
                continue
            del self._question_jobs[job_id]
            is_followup = job_id in self._followup_question_jobs
            self._followup_question_jobs.discard(job_id)
            summary.changed = True
            summary.turns_recorded += 1
            try:
                spec = self.library.find_spec(spec_id)
            except EntityNotFoundUsageError:
                continue
            spec.asking_questions = False
            if result.success:
                added = 0
                for draft in result.questions:
                    before = len(spec.questions)
                    spec.add_question(draft.question, context=draft.context, options=draft.options)
                    if len(spec.questions) > before:
                        added += 1
                if added > 0:
                    self._reconcile_spec_attention(spec)
                    summary.events.append(FeedbackEvent.DEVIATION)
                    kind_label = 'follow-up' if is_followup else 'clarifying'
                    summary.notifications.append(
                        Notification(
                            kind=NotificationKind.QUESTIONS_READY,
                            title='Questions Ready',
                            body=(
                                f'{added} {kind_label} question{"s" if added != 1 else ""} '
                                f"waiting on '{spec.title}'"
                            ),
                        )
                    )
                    summary.notice = (
                        f'{added} {kind_label} question{"s" if added != 1 else ""} '
                        f'{"raised" if is_followup else "added"} — press q to answer'
                    )
                    self._log_console(
                        ConsoleEntryKind.BOT,
                        'Questions',
                        f"Added {added} {kind_label} question{'s' if added != 1 else ''} for '{spec.title}'",
                    )
                elif is_followup and not spec.has_unanswered_questions and not spec.archived:
                    quick_activated, criteria_suggested = self._finalize_answered_spec(
                        spec, project_root
                    )
                    summary.events.append(FeedbackEvent.COMPLETE)
                    if quick_activated:
                        summary.notice = f"Answers clear — quick spec '{spec.title}' auto-approved"
                    elif criteria_suggested:
                        summary.notice = 'Answers clear — suggesting completion criteria...'
                    else:
                        summary.notice = 'All spec questions answered — review then press Shift+G'
                    self._log_console(
                        ConsoleEntryKind.BOT,
                        'Questions',
                        f"Answers clear for '{spec.title}' — no follow-up questions",
                    )
                else:
                    summary.events.append(FeedbackEvent.COMPLETE)
                    summary.notice = 'Spec looks clear — no new questions'
                    self._log_console(
                        ConsoleEntryKind.BOT,
                        'Questions',
                        f"No remaining ambiguities found for '{spec.title}'",
                    )
            else:
                summary.events.append(FeedbackEvent.ERROR)
                error_text = result.error or 'Failed to generate clarifying questions'
                self._log_console(ConsoleEntryKind.ERROR, 'Questions', error_text)
                if is_followup and not spec.has_unanswered_questions and not spec.archived:
                    self._finalize_answered_spec(spec, project_root)
                    summary.notice = f'{error_text} — continuing with recorded answers'
                else:
                    summary.notice = error_text

    def _poll_criteria_suggest_jobs(self, summary: PollSummary) -> None:
        for job_id, spec_id in list(self._criteria_suggest_jobs.items()):
            result = self._bot.poll(job_id)
            if result is None:
                continue
            del self._criteria_suggest_jobs[job_id]
            summary.changed = True
            summary.turns_recorded += 1
            try:
                spec = self.library.find_spec(spec_id)
            except EntityNotFoundUsageError:
                continue
            spec.suggesting_criteria = False
            if result.success and result.criteria:
                existing_lower = {c.strip().casefold() for c in spec.criteria}
                added = 0
                for criterion in result.criteria:
                    cleaned = criterion.strip()
                    if cleaned and cleaned.casefold() not in existing_lower:
                        spec.add_criterion(cleaned)
                        existing_lower.add(cleaned.casefold())
                        added += 1
                if added > 0:
                    summary.events.append(FeedbackEvent.COMPLETE)
                    summary.notice = (
                        f'Suggested {added} completion criteri'
                        f'{"on" if added == 1 else "a"} — review then press Shift+G'
                    )
                    self._log_console(
                        ConsoleEntryKind.BOT,
                        'Criteria',
                        f'Suggested {added} completion criteri'
                        f"{'on' if added == 1 else 'a'} for '{spec.title}'",
                    )
            elif not result.success and result.error:
                self._log_console(ConsoleEntryKind.ERROR, 'Criteria', result.error)

    def _poll_plans_gen_jobs(self, summary: PollSummary) -> None:
        for job_id, spec_id in list(self._plans_gen_jobs.items()):
            result = self._bot.poll(job_id)
            if result is None:
                continue
            del self._plans_gen_jobs[job_id]
            summary.changed = True
            summary.turns_recorded += 1
            try:
                spec = self.library.find_spec(spec_id)
            except EntityNotFoundUsageError:
                continue
            spec.generating_plans = False
            if result.success and result.plans:
                self._apply_generated_plans(spec, result)
                summary.events.append(FeedbackEvent.COMPLETE)
                summary.notice = f'Generated {len(result.plans)} plan(s) and tasks'
                self._log_console(
                    ConsoleEntryKind.BOT,
                    'Planner',
                    f"Generated {len(result.plans)} plan(s) for '{spec.title}'",
                )
            else:
                summary.events.append(FeedbackEvent.ERROR)
                error_text = result.error or 'Failed to generate plans'
                summary.notice = error_text
                self._log_console(ConsoleEntryKind.ERROR, 'Planner', error_text)

    def _poll_tasks_gen_jobs(self, summary: PollSummary) -> None:
        for job_id, (spec_id, plan_id) in list(self._tasks_gen_jobs.items()):
            result = self._bot.poll(job_id)
            if result is None:
                continue
            del self._tasks_gen_jobs[job_id]
            summary.changed = True
            summary.turns_recorded += 1
            try:
                spec = self.library.find_spec(spec_id)
                plan = spec.find_plan(plan_id)
            except EntityNotFoundUsageError:
                continue
            plan.generating_tasks = False
            if result.success and result.tasks:
                for instructions in result.tasks:
                    if instructions.strip():
                        plan.add_task(instructions)
                summary.events.append(FeedbackEvent.COMPLETE)
                summary.notice = f'Generated {len(result.tasks)} task(s) for {plan.name}'
                self._log_console(
                    ConsoleEntryKind.BOT,
                    'Planner',
                    f"Generated {len(result.tasks)} task(s) for '{plan.name}'",
                    plan_id=plan.id,
                )
            else:
                summary.events.append(FeedbackEvent.ERROR)
                error_text = result.error or 'Failed to generate tasks'
                summary.notice = error_text
                self._log_console(ConsoleEntryKind.ERROR, 'Planner', error_text, plan_id=plan.id)

    def _poll_deviation_fix_jobs(self, summary: PollSummary) -> None:
        for job_id, (spec_id, plan_id, task_id, _deviation_id) in list(
            self._deviation_fix_jobs.items()
        ):
            result = self._bot.poll(job_id)
            if result is None:
                continue
            del self._deviation_fix_jobs[job_id]
            summary.changed = True
            summary.turns_recorded += 1
            try:
                spec = self.library.find_spec(spec_id)
            except EntityNotFoundUsageError:
                continue
            if result.success and result.plans:
                created_plans: list[Plan] = []
                for draft in result.plans:
                    new_plan = spec.add_plan(draft.name, draft.planned_state)
                    for instructions in draft.tasks:
                        if instructions.strip():
                            new_plan.add_task(instructions)
                    created_plans.append(new_plan)
                if created_plans:
                    spec.selected_plan_id = created_plans[0].id
                    if not any(plan.status == WorkStatus.IN_PROGRESS for plan in spec.active_plans):
                        spec.status = WorkStatus.REVIEWING
                    summary.events.append(FeedbackEvent.CREATE)
                    summary.notice = f"Created fix plan '{created_plans[0].name}' in '{spec.title}'"
                    self._log_console(
                        ConsoleEntryKind.BOT,
                        'Planner',
                        f"Created deviation fix plan '{created_plans[0].name}' in '{spec.title}'",
                        plan_id=created_plans[0].id,
                        task_id=task_id,
                    )
            else:
                error_text = result.error or 'Nothing to fix for this deviation'
                summary.events.append(FeedbackEvent.ERROR)
                summary.notifications.append(
                    Notification(
                        kind=NotificationKind.ERROR, title='Deviation Fix Error', body=error_text
                    )
                )
                summary.notice = error_text
                self._log_console(
                    ConsoleEntryKind.ERROR, 'Planner', error_text, plan_id=plan_id, task_id=task_id
                )

    def _poll_agent(self, project_root: str, summary: PollSummary) -> None:
        active_plan_id = self._active_task[1] if self._active_task is not None else None
        active_task_id = self._active_task[2] if self._active_task is not None else None
        active_session = f'plan-{active_plan_id}' if active_plan_id else None

        beats = self._agent.drain_activity()
        if beats:
            summary.turns_recorded += len(beats)
            for beat in beats:
                self.activity.append(beat)
                if self._console is not None:
                    self._console.append(
                        console_entry_from_beat(
                            beat,
                            plan_id=active_plan_id,
                            task_id=active_task_id,
                            session_key=active_session,
                        )
                    )
                if beat.deviation and self._active_task is not None:
                    self._record_active_deviation(beat.deviation, summary)
            self.activity = self.activity[-MAX_ACTIVITY_LOG:]

        if self._active_task is None:
            self._start_next_queued(project_root)
            return

        spec_id, plan_id, task_id, run_id = self._active_task
        result = self._agent.poll(run_id)
        if result is None:
            return

        self._active_task = None
        summary.changed = True
        summary.turns_recorded += 1

        try:
            spec = self.library.find_spec(spec_id)
            plan = spec.find_plan(plan_id)
            task = plan.find_task(task_id)
        except EntityNotFoundUsageError:
            self._start_next_queued(project_root)
            return

        task.run_id = None
        task.output = result.output
        session_key = f'plan-{plan.id}'
        existing_deviations = {deviation.summary for deviation in task.deviations}
        for dev_text in result.deviations:
            cleaned_deviation = dev_text.strip()
            if cleaned_deviation and cleaned_deviation not in existing_deviations:
                task.record_deviation(cleaned_deviation)
                existing_deviations.add(cleaned_deviation)
                summary.events.append(FeedbackEvent.DEVIATION)
                summary.notifications.append(
                    Notification(
                        kind=NotificationKind.DEVIATION,
                        title='Deviation Recorded',
                        body=f'{plan.name}: {cleaned_deviation}',
                    )
                )
                self._log_console(
                    ConsoleEntryKind.DEVIATION,
                    plan.name,
                    cleaned_deviation,
                    plan_id=plan.id,
                    task_id=task.id,
                    session_key=session_key,
                )

        if result.stopped:
            task.status = WorkStatus.HALTED
            plan.status = WorkStatus.HALTED
            self._last_halted_plan_id = plan.id
            if spec.status == WorkStatus.IN_PROGRESS and not any(
                other.status == WorkStatus.IN_PROGRESS for other in spec.active_plans
            ):
                spec.status = WorkStatus.HALTED
            self._task_queue.clear()
            stop_reason = (result.output.strip().splitlines() or ['Run stopped'])[0]
            summary.events.append(FeedbackEvent.ERROR)
            summary.notifications.append(
                Notification(
                    kind=NotificationKind.ERROR,
                    title='Plan Halted',
                    body=f"'{plan.name}': {stop_reason}",
                    urgency=NotificationUrgency.CRITICAL,
                )
            )
            summary.notice = f"Plan '{plan.name}' halted: {stop_reason[:80]}"
            self._log_console(
                ConsoleEntryKind.ERROR,
                plan.name,
                f'Halted ({stop_reason}): {task.instructions}',
                plan_id=plan.id,
                task_id=task.id,
                session_key=session_key,
            )
        elif result.success:
            task.status = WorkStatus.COMPLETE
            summary.events.append(FeedbackEvent.COMPLETE)
            output_first_line = (result.output.strip().splitlines() or ['Task complete'])[0]
            self._log_console(
                ConsoleEntryKind.TASK,
                plan.name,
                f'Completed: {output_first_line}',
                plan_id=plan.id,
                task_id=task.id,
                session_key=session_key,
            )
            self._update_plan_after_task(spec, plan, project_root, summary)
        else:
            task.status = WorkStatus.ERRORED
            plan.status = WorkStatus.ERRORED
            summary.events.append(FeedbackEvent.ERROR)
            first_line = (result.output.strip().splitlines() or ['Agent run failed'])[0]
            summary.notifications.append(
                Notification(
                    kind=NotificationKind.ERROR,
                    title='Task Errored',
                    body=f"'{plan.name}': {first_line}",
                    urgency=NotificationUrgency.CRITICAL,
                )
            )
            summary.notice = f'Task errored: {first_line[:90]}'
            self._log_console(
                ConsoleEntryKind.ERROR,
                plan.name,
                result.output.strip() or 'Agent run failed',
                plan_id=plan.id,
                task_id=task.id,
                session_key=session_key,
            )
            self._task_queue = [queued for queued in self._task_queue if queued[1] != plan_id]

        self._start_next_queued(project_root)

    def _record_active_deviation(self, summary_text: str, summary: PollSummary) -> None:
        if self._active_task is None:
            return
        spec_id, plan_id, task_id, _ = self._active_task
        try:
            spec = self.library.find_spec(spec_id)
            plan = spec.find_plan(plan_id)
            task = plan.find_task(task_id)
        except EntityNotFoundUsageError:
            return
        if any(deviation.summary == summary_text for deviation in task.deviations):
            return
        task.record_deviation(summary_text)
        summary.changed = True
        summary.events.append(FeedbackEvent.DEVIATION)
        summary.notifications.append(
            Notification(
                kind=NotificationKind.DEVIATION,
                title='Deviation Recorded',
                body=f'{plan.name}: {summary_text}',
            )
        )
        summary.notice = f'Deviation recorded on task: {summary_text[:60]}'

    def _poll_criteria_validation_jobs(self, summary: PollSummary) -> None:
        for job_id, spec_id in list(self._criteria_validation_jobs.items()):
            result = self._bot.poll(job_id)
            if result is None:
                continue
            del self._criteria_validation_jobs[job_id]
            summary.changed = True
            summary.turns_recorded += 1
            try:
                spec = self.library.find_spec(spec_id)
            except EntityNotFoundUsageError:
                continue
            spec.validating_criteria = False
            if result.success:
                for criterion_index in result.validated_criteria:
                    spec.mark_criterion_complete(criterion_index, True)
                if result.plans:
                    for draft in result.plans:
                        new_plan = spec.add_plan(draft.name, draft.planned_state)
                        for instructions in draft.tasks:
                            if instructions.strip():
                                new_plan.add_task(instructions)
                    if not any(plan.status == WorkStatus.IN_PROGRESS for plan in spec.active_plans):
                        spec.status = WorkStatus.REVIEWING
                    summary.events.append(FeedbackEvent.CREATE)
                    summary.notice = f'Criteria validation added {len(result.plans)} follow-up plan(s) for approval'
                    self._log_console(
                        ConsoleEntryKind.BOT,
                        'Validator',
                        f"Created {len(result.plans)} follow-up plan(s) for '{spec.title}'",
                    )
                elif spec.all_criteria_complete:
                    spec.status = WorkStatus.COMPLETE
                    summary.events.append(FeedbackEvent.SPEC_COMPLETE)
                    summary.notifications.append(
                        Notification(
                            kind=NotificationKind.SPEC_COMPLETE,
                            title='Spec Complete',
                            body=f"All criteria validated for '{spec.title}'",
                        )
                    )
                    summary.notice = f"Spec '{spec.title}' validated and complete"
                    self._log_console(
                        ConsoleEntryKind.BOT,
                        'Validator',
                        f"All criteria validated for '{spec.title}'",
                    )
                else:
                    verified_count = len(spec.completed_criteria)
                    total_count = len(spec.criteria)
                    if not any(plan.status == WorkStatus.IN_PROGRESS for plan in spec.active_plans):
                        spec.status = WorkStatus.ATTENTION
                    summary.events.append(FeedbackEvent.NAVIGATE)
                    summary.notice = (
                        f'Criteria validation: {verified_count}/{total_count} verified '
                        f'(no follow-up plans drafted — press v to re-validate)'
                    )
                    self._log_console(
                        ConsoleEntryKind.BOT,
                        'Validator',
                        f"{verified_count}/{total_count} criteria verified for '{spec.title}' "
                        '— remaining criteria need review (click Validate or press v to re-run)',
                    )
                if result.reply:
                    self._log_console(ConsoleEntryKind.BOT, 'Validator', result.reply)
            else:
                if not any(plan.status == WorkStatus.IN_PROGRESS for plan in spec.active_plans):
                    spec.status = WorkStatus.ATTENTION
                summary.events.append(FeedbackEvent.ERROR)
                summary.notifications.append(
                    Notification(
                        kind=NotificationKind.ERROR,
                        title='Criteria Validation Failed',
                        body=f"'{spec.title}': {result.error or 'unknown error'}",
                        urgency=NotificationUrgency.CRITICAL,
                    )
                )
                summary.notice = f'Criteria validation failed: {result.error or "unknown error"}'
                self._log_console(
                    ConsoleEntryKind.ERROR,
                    'Validator',
                    result.error or 'Criteria validation failed',
                )

    def _drain_bot_crew_activity(self) -> None:
        if self._console is None:
            return
        for channel in ('scout', 'validator'):
            for beat in self._bot.drain_activity(channel=channel):
                self._console.append(console_entry_from_beat(beat, session_key=channel))
        if self._sentinel is not None:
            for beat in self._sentinel.drain_activity():
                self._console.append(console_entry_from_beat(beat, session_key='sentinel'))

    def _has_next_ready_work(self, exclude_plan_id: str) -> bool:
        if any(queued[1] != exclude_plan_id for queued in self._task_queue):
            return True
        for spec in self.library.active_specs:
            for plan in spec.active_plans:
                if plan.id == exclude_plan_id:
                    continue
                if (
                    plan.status == WorkStatus.APPROVED
                    and plan.approval_countdown == 0.0
                    and any(
                        task.status not in (WorkStatus.COMPLETE, WorkStatus.IN_PROGRESS)
                        for task in plan.active_tasks
                    )
                ):
                    return True
        return False

    def _maybe_start_scout_for_plan(
        self,
        spec: Specification,
        plan: Plan,
        project_root: str,
        *,
        exclude_task_id: str | None = None,
    ) -> str | None:
        if not project_root or spec.is_quick or spec.archived or plan.archived or self._scout_jobs:
            return None
        candidate: Task | None = None
        for task in plan.active_tasks:
            if task.id == exclude_task_id:
                continue
            if task.status in (WorkStatus.COMPLETE, WorkStatus.IN_PROGRESS):
                continue
            if task.brief is not None or task.scouting:
                continue
            candidate = task
            break
        if candidate is None:
            return None
        job_id = self._bot.start_task_scout(
            spec.end_state,
            plan.name,
            plan.planned_state,
            candidate.instructions,
            project_root,
            zero_state=list(spec.zero_state),
            spec_context=self._spec_context_with_attachments(
                spec.context, spec.image_paths, spec.file_paths
            ),
            **self._attachment_kwargs(spec.image_paths, spec.file_paths),
        )
        if job_id is None:
            return None
        candidate.scouting = True
        self._scout_jobs[job_id] = (spec.id, plan.id, candidate.id, candidate.instructions)
        self._log_console(
            ConsoleEntryKind.BOT,
            'Scout',
            f"Pre-briefing next task for '{plan.name}': {candidate.instructions[:72]}",
            plan_id=plan.id,
            task_id=candidate.id,
            session_key='scout',
        )
        return job_id

    def _maybe_start_scout_ahead(
        self,
        current_spec: Specification,
        current_plan: Plan,
        current_task_id: str,
        project_root: str,
    ) -> None:
        if self._maybe_start_scout_for_plan(
            current_spec, current_plan, project_root, exclude_task_id=current_task_id
        ):
            return
        for spec in self.library.active_specs:
            if spec.is_quick:
                continue
            for plan in spec.active_plans:
                if plan.id == current_plan.id:
                    continue
                if plan.status == WorkStatus.APPROVED and self._maybe_start_scout_for_plan(
                    spec, plan, project_root
                ):
                    return

    def _poll_scout_jobs(self, summary: PollSummary) -> None:
        for job_id, (spec_id, plan_id, task_id, instructions_snapshot) in list(
            self._scout_jobs.items()
        ):
            result = self._bot.poll(job_id)
            if result is None:
                continue
            del self._scout_jobs[job_id]
            summary.changed = True
            summary.turns_recorded += 1
            try:
                spec = self.library.find_spec(spec_id)
                plan = spec.find_plan(plan_id)
                task = plan.find_task(task_id)
            except EntityNotFoundUsageError:
                continue
            task.scouting = False
            if (
                not result.success
                or not result.scout_summary.strip()
                or spec.archived
                or plan.archived
                or task.archived
                or task.status in (WorkStatus.COMPLETE, WorkStatus.IN_PROGRESS)
                or task.instructions != instructions_snapshot
            ):
                continue
            task.brief = TaskBrief(
                summary=result.scout_summary.strip(),
                file_stamps=tuple(result.scout_files),
                suggested_tests=tuple(result.scout_tests),
            )
            self._log_console(
                ConsoleEntryKind.BOT,
                'Scout',
                f"Brief ready for '{plan.name}' ({len(task.brief.file_stamps)} file(s) mapped)",
                plan_id=plan.id,
                task_id=task.id,
                session_key='scout',
            )

    def _poll_sentinel_jobs(self, project_root: str, summary: PollSummary) -> None:
        if self._sentinel is None:
            return
        for job_id, (spec_id, plan_id) in list(self._sentinel_jobs.items()):
            result = self._sentinel.poll(job_id)
            if result is None:
                continue
            del self._sentinel_jobs[job_id]
            summary.changed = True
            try:
                spec = self.library.find_spec(spec_id)
                plan = spec.find_plan(plan_id)
            except EntityNotFoundUsageError:
                continue
            plan.verifying = False
            if result.cancelled or spec.archived or plan.archived:
                continue
            if result.success:
                plan.sentinel_summary = result.summary
                if not result.skipped:
                    self._log_console(
                        ConsoleEntryKind.BOT,
                        'Sentinel',
                        f"Plan '{plan.name}' verified: {result.summary}",
                        plan_id=plan.id,
                        session_key='sentinel',
                    )
                self._finalize_plan_after_verification(spec, plan, project_root, summary)
                continue

            if plan.sentinel_retries < MAX_SENTINEL_RETRIES:
                plan.sentinel_retries += 1
                failure_detail = result.failure_output.strip() or result.summary
                commands_block = (
                    'Commands executed by Sentinel:\n'
                    + '\n'.join(f'- `{cmd}`' for cmd in result.commands_run)
                    + '\n\n'
                    if result.commands_run
                    else ''
                )
                fix_instructions = (
                    f'Fix Sentinel verification failure ({result.summary}):\n\n'
                    f'{commands_block}{failure_detail}'
                )
                fix_task = plan.add_task(fix_instructions)
                fix_task.status = WorkStatus.APPROVED
                plan.status = WorkStatus.IN_PROGRESS
                entry = (spec.id, plan.id, fix_task.id)
                if entry not in self._task_queue:
                    self._task_queue.insert(0, entry)
                summary.events.append(FeedbackEvent.ERROR)
                summary.notice = (
                    f"Sentinel failed on '{plan.name}' — auto-queuing fix "
                    f'(retry {plan.sentinel_retries}/{MAX_SENTINEL_RETRIES})'
                )
                self._log_console(
                    ConsoleEntryKind.ERROR,
                    'Sentinel',
                    f'{result.summary} — queued auto-fix retry '
                    f'{plan.sentinel_retries}/{MAX_SENTINEL_RETRIES}',
                    plan_id=plan.id,
                    task_id=fix_task.id,
                    session_key='sentinel',
                )
                if self._active_task is None:
                    self._start_next_queued(project_root)
            else:
                target_task = plan.active_tasks[-1] if plan.active_tasks else None
                deviation_text = (
                    f'Sentinel verification still failing after {MAX_SENTINEL_RETRIES} '
                    f'auto-fix attempts: {result.summary}'
                )
                if target_task is not None:
                    target_task.record_deviation(deviation_text)
                plan.status = WorkStatus.ATTENTION
                self._reconcile_spec_attention(spec)
                summary.events.append(FeedbackEvent.DEVIATION)
                summary.notifications.append(
                    Notification(
                        kind=NotificationKind.DEVIATION,
                        title='Sentinel Needs Attention',
                        body=f"'{plan.name}': {result.summary}",
                        urgency=NotificationUrgency.CRITICAL,
                    )
                )
                summary.notice = (
                    f"Plan '{plan.name}' needs attention — Sentinel still failing after "
                    f'{MAX_SENTINEL_RETRIES} retries'
                )
                self._log_console(
                    ConsoleEntryKind.DEVIATION,
                    'Sentinel',
                    deviation_text,
                    plan_id=plan.id,
                    session_key='sentinel',
                )

    def _finalize_plan_after_verification(
        self, spec: Specification, plan: Plan, project_root: str, summary: PollSummary
    ) -> None:
        if plan.has_unacknowledged_deviations:
            plan.status = WorkStatus.ATTENTION
            self._reconcile_spec_attention(spec)
            count = len(plan.unacknowledged_deviations)
            summary.notice = (
                f"Plan '{plan.name}' needs attention — acknowledge {count} deviation(s) to complete"
            )
            summary.notifications.append(
                Notification(
                    kind=NotificationKind.DEVIATION,
                    title='Plan Needs Attention',
                    body=f"'{plan.name}' has {count} unacknowledged deviation(s)",
                )
            )
            self._log_console(
                ConsoleEntryKind.DEVIATION,
                plan.name,
                f'Plan needs attention ({count} unacknowledged deviation(s))',
                plan_id=plan.id,
                session_key=f'plan-{plan.id}',
            )
        else:
            plan.status = WorkStatus.COMPLETE
            summary.notice = f"Plan '{plan.name}' complete"
            summary.notifications.append(
                Notification(
                    kind=NotificationKind.PLAN_COMPLETE,
                    title='Plan Complete',
                    body=f"'{plan.name}' finished all tasks",
                )
            )
            self._log_console(
                ConsoleEntryKind.TASK,
                plan.name,
                f"Plan '{plan.name}' complete",
                plan_id=plan.id,
                session_key=f'plan-{plan.id}',
            )
            self._finish_or_validate_spec(spec, project_root, summary=summary)

    def _update_plan_after_task(
        self, spec: Specification, plan: Plan, project_root: str, summary: PollSummary
    ) -> None:
        active = plan.active_tasks
        all_done = bool(active) and all(task.status == WorkStatus.COMPLETE for task in active)
        if not all_done:
            return
        if (
            not spec.is_quick
            and self._sentinel is not None
            and project_root
            and not plan.verifying
            and not self._sentinel_jobs
        ):
            use_snapshot = self._has_next_ready_work(plan.id)
            job_id = self._sentinel.start_verification(
                project_root, use_snapshot=use_snapshot, label=plan.name
            )
            plan.verifying = True
            self._sentinel_jobs[job_id] = (spec.id, plan.id)
            mode_label = 'frozen snapshot' if use_snapshot else 'workspace'
            summary.notice = (
                f"Plan '{plan.name}' tasks complete — Sentinel verifying ({mode_label})"
            )
            self._log_console(
                ConsoleEntryKind.BOT,
                'Sentinel',
                f"Verifying '{plan.name}' in {mode_label}...",
                plan_id=plan.id,
                session_key='sentinel',
            )
            return
        self._finalize_plan_after_verification(spec, plan, project_root, summary)

    def _start_next_queued(self, project_root: str) -> None:
        while self._task_queue and self._active_task is None:
            spec_id, plan_id, task_id = self._task_queue.pop(0)
            try:
                spec = self.library.find_spec(spec_id)
                plan = spec.find_plan(plan_id)
                task = plan.find_task(task_id)
            except EntityNotFoundUsageError:
                continue
            if spec.archived or plan.archived or task.archived:
                continue
            self._launch_task(spec, plan, task, project_root)

    def _start_agent_run(
        self,
        prompt: str,
        *,
        working_directory: str,
        yolo: bool,
        session_key: str,
        execution_mode: str,
        image_paths: tuple[str, ...] = (),
        file_paths: tuple[str, ...] = (),
    ) -> str:
        return self._agent.start(
            prompt,
            working_directory=working_directory,
            yolo=yolo,
            session_key=session_key,
            execution_mode=execution_mode,
            **self._attachment_kwargs(image_paths, file_paths),
        )

    def _cancel_obsolete_scout_for_task(self, task_id: str) -> None:
        stale_job_ids = [
            job_id
            for job_id, (_, _, scouted_task_id, _) in self._scout_jobs.items()
            if scouted_task_id == task_id
        ]
        if not stale_job_ids:
            return
        self._bot.cancel_scouts()
        for job_id in stale_job_ids:
            self._scout_jobs.pop(job_id, None)

    def _launch_task(self, spec: Specification, plan: Plan, task: Task, project_root: str) -> None:
        self._cancel_obsolete_scout_for_task(task.id)
        if not plan.checkpoint_sha and callable(self._head_sha_provider):
            sha = self._head_sha_provider()
            if isinstance(sha, str) and sha.strip():
                plan.checkpoint_sha = sha.strip()
        session_key = f'plan-{plan.id}'
        execution_mode = 'quick' if spec.is_quick else 'full'
        prompt = self._build_task_prompt(spec, plan, task, project_root)
        if plan.steering_notes:
            plan.drain_steering_notes()
        run_id = self._start_agent_run(
            prompt,
            working_directory=project_root,
            yolo=True,
            session_key=session_key,
            execution_mode=execution_mode,
            image_paths=tuple(spec.image_paths),
            file_paths=tuple(spec.file_paths),
        )
        task.run_id = run_id
        task.scouting = False
        task.status = WorkStatus.IN_PROGRESS
        plan.status = WorkStatus.IN_PROGRESS
        if spec.status in (
            WorkStatus.PLANNING,
            WorkStatus.APPROVED,
            WorkStatus.REVIEWING,
            WorkStatus.ATTENTION,
            WorkStatus.HALTED,
            WorkStatus.ERRORED,
        ):
            spec.status = WorkStatus.IN_PROGRESS
        self._active_task = (spec.id, plan.id, task.id, run_id)
        self._log_console(
            ConsoleEntryKind.TASK,
            plan.name,
            f'Started: {task.instructions}',
            plan_id=plan.id,
            task_id=task.id,
            session_key=session_key,
        )
        self._maybe_start_scout_ahead(spec, plan, task.id, project_root)

    def _apply_generated_plans(self, spec: Specification, result: BotResult) -> None:
        for draft in result.plans:
            plan = spec.add_plan(draft.name, draft.planned_state)
            for instructions in draft.tasks:
                if instructions.strip():
                    plan.add_task(instructions)
        if spec.active_plans:
            spec.selected_plan_id = spec.active_plans[0].id

    @staticmethod
    def _build_task_prompt(spec: Specification, plan: Plan, task: Task, project_root: str) -> str:
        if spec.is_quick:
            sections = [
                f'Project directory: {project_root}\nOperate strictly inside this project directory.',
                f'Quick Spec: {spec.title}',
                f'Current Task Instructions:\n{task.instructions}',
            ]
            if spec.context.strip():
                sections.append(
                    f'Discovery Context (Agreed Approach & Findings):\n{spec.context.strip()}'
                )
            if spec.image_paths:
                img_lines = '\n'.join(f'- {path}' for path in spec.image_paths)
                sections.append(
                    f'Attached Reference Images (inspect with `view_image` if needed):\n{img_lines}'
                )
            if spec.file_paths:
                file_lines = '\n'.join(f'- {path}' for path in spec.file_paths)
                sections.append(
                    f'Attached Reference Files (read with file tools if needed):\n{file_lines}'
                )
            brief_block = PlanningService._format_scout_brief(task.brief, project_root)
            if brief_block:
                sections.append(brief_block)
            if spec.decisions_summary:
                decision_lines = '\n'.join(
                    f'- Q: {question}\n  A: {answer}' for question, answer in spec.decisions_summary
                )
                sections.append(f'Spec Decisions (User Clarifications):\n{decision_lines}')
            if plan.steering_notes:
                guidance_lines = '\n'.join(f'- {note}' for note in plan.steering_notes)
                sections.append(f'User Steering Guidance:\n{guidance_lines}')
            sections.append(
                'Quick Spec execution rules:\n'
                '- Make the smallest, most direct edit that satisfies the request. '
                'Do not refactor sibling modules, rename shared constants, or clean up unrelated code.\n'
                '- Keep research brief: locate the exact target file(s), make the edit, and verify.\n'
                '- Run only the relevant test(s) covering the code you changed. '
                'Skip full-suite runs and extra repository-wide verification steps unless strictly necessary for this change.\n'
                '- Report anything unexpected or unplanned on a line beginning with `DEVIATION:`.'
            )
            return '\n\n'.join(sections)

        criteria_lines = '\n'.join(f'- {criterion}' for criterion in spec.criteria) or '- None'
        zero_state_lines = '\n'.join(f'- {fact}' for fact in spec.zero_state) or '- None'
        completed_lines: list[str] = []
        upcoming_lines: list[str] = []
        seen_current = False
        for sibling in plan.active_tasks:
            if sibling.id == task.id:
                seen_current = True
                continue
            if sibling.status == WorkStatus.COMPLETE:
                completed_lines.append(f'- [done] {sibling.instructions}')
                completed_lines.extend(
                    f'  - DEVIATION: {deviation.summary}' for deviation in sibling.deviations
                )
            elif seen_current:
                upcoming_lines.append(f'- [later] {sibling.instructions}')

        prior_plan_lines: list[str] = []
        for sibling_plan in spec.active_plans:
            if sibling_plan.id == plan.id:
                break
            if sibling_plan.status == WorkStatus.COMPLETE:
                done_tasks = [
                    sibling_task.instructions
                    for sibling_task in sibling_plan.active_tasks
                    if sibling_task.status == WorkStatus.COMPLETE
                ]
                task_summary = (
                    '; '.join(done_tasks[:5])
                    + (f' (+{len(done_tasks) - 5} more)' if len(done_tasks) > 5 else '')
                    if done_tasks
                    else sibling_plan.planned_state
                )
                prior_plan_lines.append(f'- {sibling_plan.name}: {task_summary}')

        sections = [
            f'Project directory: {project_root}\nOperate strictly inside this project directory.',
            f'Specification End State:\n{spec.end_state}',
        ]
        if spec.context.strip():
            sections.append(
                f'Discovery Context (Agreed Approach & Findings):\n{spec.context.strip()}'
            )
        if spec.image_paths:
            img_lines = '\n'.join(f'- {path}' for path in spec.image_paths)
            sections.append(
                f'Attached Reference Images (inspect with `view_image` if needed):\n{img_lines}'
            )
        if spec.file_paths:
            file_lines = '\n'.join(f'- {path}' for path in spec.file_paths)
            sections.append(
                f'Attached Reference Files (read with file tools if needed):\n{file_lines}'
            )
        sections.extend(
            [f'Acceptance Criteria:\n{criteria_lines}', f'Zero State Facts:\n{zero_state_lines}']
        )
        if spec.decisions_summary:
            decision_lines = '\n'.join(
                f'- Q: {question}\n  A: {answer}' for question, answer in spec.decisions_summary
            )
            sections.append(f'Spec Decisions (User Clarifications):\n{decision_lines}')
        if prior_plan_lines:
            sections.append(
                'Earlier Completed Plans in this Specification:\n' + '\n'.join(prior_plan_lines)
            )
        sections.append(f'Plan: {plan.name}\nPlanned State: {plan.planned_state}')
        if completed_lines:
            sections.append('Already completed in this Plan:\n' + '\n'.join(completed_lines))
        sections.append(f'Current Task Instructions:\n{task.instructions}')
        brief_block = PlanningService._format_scout_brief(task.brief, project_root)
        if brief_block:
            sections.append(brief_block)
        if plan.steering_notes:
            guidance_lines = '\n'.join(f'- {note}' for note in plan.steering_notes)
            sections.append(f'User Steering Guidance:\n{guidance_lines}')
        if upcoming_lines:
            sections.append(
                'Upcoming tasks in this Plan (do not implement these yet unless strictly required):\n'
                + '\n'.join(upcoming_lines)
            )
        sections.append(
            'Full Spec execution rules:\n'
            '- Be thorough: inspect surrounding code, callers, tests, and project conventions '
            'before editing so the implementation fits cleanly into the architecture.\n'
            '- Focus strictly on completing the Current Task Instructions above while handling '
            'edge cases, error paths, and ripple effects in dependent modules/tests.\n'
            '- Add or update tests covering the new behavior and edge cases, and run thorough '
            'verification checks (targeted tests plus broader suite/smoke checks as appropriate).\n'
            '- If you encounter anything unexpected or unplanned while completing this task, '
            'report it on a line beginning with `DEVIATION:` so it is recorded on this task.'
        )
        return '\n\n'.join(sections)

    @staticmethod
    def _format_scout_brief(brief: TaskBrief | None, project_root: str) -> str:
        if brief is None or not brief.summary.strip():
            return ''
        root = Path(project_root).resolve() if project_root else None
        stale_files: list[str] = []
        if root is not None:
            for rel_path, saved_mtime_ns, saved_size in brief.file_stamps:
                candidate = root / rel_path
                try:
                    stat = candidate.stat()
                except OSError:
                    stale_files.append(rel_path)
                    continue
                if int(stat.st_mtime_ns) != saved_mtime_ns or int(stat.st_size) != saved_size:
                    stale_files.append(rel_path)
        parts = ['Scout Briefing (Pre-Researched Read-Only Context):\n' + brief.summary.strip()]
        if brief.suggested_tests:
            parts.append(
                'Suggested targeted tests:\n'
                + '\n'.join(f'- {test_path}' for test_path in brief.suggested_tests)
            )
        if stale_files:
            parts.append(
                'Note — these scouted files changed during the prior task; re-read before editing:\n'
                + '\n'.join(f'- {path}' for path in stale_files)
            )
        return '\n\n'.join(parts)

    def resolve_spec(self, spec_id: str | None = None) -> Specification:
        return self._resolve_spec(spec_id)

    def consume_pending_spec_brief(self, spec_id: str) -> TaskBrief | None:
        return self._pending_spec_briefs.pop(spec_id, None)

    def _resolve_spec(self, spec_id: str | None) -> Specification:
        if spec_id is not None:
            return self.library.find_spec(spec_id)
        spec = self.library.selected_spec
        if spec is None:
            error_message = 'no specification selected'
            raise EntityNotFoundUsageError(error_message)
        return spec

    def _resolve_plan(self, plan_id: str | None) -> tuple[Specification, Plan]:
        if plan_id is not None:
            return self.library.locate_plan(plan_id)
        spec = self.library.selected_spec
        if spec is None or spec.selected_plan is None:
            error_message = 'no plan selected'
            raise EntityNotFoundUsageError(error_message)
        return spec, spec.selected_plan

    def _resolve_task(self, task_id: str | None) -> tuple[Specification, Plan, Task]:
        if task_id is not None:
            return self.library.locate_task(task_id)
        spec = self.library.selected_spec
        if spec is None or spec.selected_plan is None or spec.selected_plan.selected_task is None:
            error_message = 'no task selected'
            raise EntityNotFoundUsageError(error_message)
        return spec, spec.selected_plan, spec.selected_plan.selected_task
