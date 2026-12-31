from dandy_ide.domain.agent import ActivityBeat, AgentResult, BotResult
from dandy_ide.domain.exceptions import GitOperationExternalError
from dandy_ide.domain.explorer import GitAheadBehind


class NoopAgentRunner:
    """Protocol-complete no-op ``AgentRunner`` for headless smoke and visual harnesses."""

    def __init__(self, prefix: str = 'noop') -> None:
        self._prefix = prefix

    def start(
        self,
        prompt: str,  # noqa: ARG002
        working_directory: str = '',  # noqa: ARG002
        yolo: bool = True,  # noqa: ARG002
        session_key: str | None = None,  # noqa: ARG002
        execution_mode: str = 'full',  # noqa: ARG002
        image_paths: tuple[str, ...] = (),  # noqa: ARG002
        file_paths: tuple[str, ...] = (),  # noqa: ARG002
        verify_on_finish: bool = True,  # noqa: ARG002
    ) -> str:
        return f'{self._prefix}-agent'

    def poll(self, run_id: str) -> AgentResult | None:  # noqa: ARG002
        return None

    def drain_activity(self) -> list[ActivityBeat]:
        return []

    def stop(self) -> None:
        return None

    def steer(self, note: str) -> None:  # noqa: ARG002
        return None

    def reset_session(self, session_key: str | None = None) -> None:  # noqa: ARG002
        return None

    @property
    def has_pending_workers(self) -> bool:
        return False

    def close(self, wait_timeout: float = 2.0) -> None:  # noqa: ARG002
        return None


class NoopBotRunner:
    """Protocol-complete no-op ``BotRunner`` for headless smoke and visual harnesses."""

    def __init__(self, prefix: str = 'noop') -> None:
        self._prefix = prefix

    def start_zero_state(
        self,
        end_state: str,  # noqa: ARG002
        project_root: str,  # noqa: ARG002
        *,
        spec_context: str = '',  # noqa: ARG002
        image_paths: tuple[str, ...] = (),  # noqa: ARG002
    ) -> str:
        return f'{self._prefix}-zero-state'

    def start_plans_and_tasks(
        self,
        end_state: str,  # noqa: ARG002
        criteria: list[str],  # noqa: ARG002
        zero_state: list[str],  # noqa: ARG002
        project_root: str,  # noqa: ARG002
        *,
        decisions: list[tuple[str, str]] | None = None,  # noqa: ARG002
        spec_context: str = '',  # noqa: ARG002
        image_paths: tuple[str, ...] = (),  # noqa: ARG002
    ) -> str:
        return f'{self._prefix}-plans'

    def start_plan_tasks(
        self,
        end_state: str,  # noqa: ARG002
        plan_name: str,  # noqa: ARG002
        planned_state: str,  # noqa: ARG002
        project_root: str,  # noqa: ARG002
        *,
        decisions: list[tuple[str, str]] | None = None,  # noqa: ARG002
        spec_context: str = '',  # noqa: ARG002
        image_paths: tuple[str, ...] = (),  # noqa: ARG002
    ) -> str:
        return f'{self._prefix}-plan-tasks'

    def start_deviation_fix_plan(
        self,
        spec_end_state: str,  # noqa: ARG002
        plan_name: str,  # noqa: ARG002
        plan_planned_state: str,  # noqa: ARG002
        task_instructions: str,  # noqa: ARG002
        deviation_summary: str,  # noqa: ARG002
        project_root: str,  # noqa: ARG002
        *,
        task_output: str = '',  # noqa: ARG002
        zero_state: list[str] | None = None,  # noqa: ARG002
        decisions: list[tuple[str, str]] | None = None,  # noqa: ARG002
        spec_context: str = '',  # noqa: ARG002
        image_paths: tuple[str, ...] = (),  # noqa: ARG002
    ) -> str | None:
        return None

    def start_discover_reply(
        self,
        message: str,  # noqa: ARG002
        history: list[tuple[str, str]],  # noqa: ARG002
        context: str,  # noqa: ARG002
        project_root: str,  # noqa: ARG002
        *,
        chat_id: str | None = None,  # noqa: ARG002
        ide_snapshot: dict[str, object] | None = None,  # noqa: ARG002
        image_paths: tuple[str, ...] = (),  # noqa: ARG002
        file_paths: tuple[str, ...] = (),  # noqa: ARG002
        challenge_level: str = 'balanced',  # noqa: ARG002
    ) -> str:
        return f'{self._prefix}-discover'

    def start_discover_title(
        self,
        user_message: str,  # noqa: ARG002
        assistant_reply: str,  # noqa: ARG002
        current_title: str,  # noqa: ARG002
    ) -> str | None:
        return f'{self._prefix}-title'

    def start_classify_spec(
        self,
        end_state: str,  # noqa: ARG002
        project_root: str,  # noqa: ARG002
        *,
        spec_context: str = '',  # noqa: ARG002
        image_paths: tuple[str, ...] = (),  # noqa: ARG002
    ) -> str | None:
        return None

    def start_spec_questions(
        self,
        end_state: str,  # noqa: ARG002
        zero_state: list[str],  # noqa: ARG002
        existing_questions: list[tuple[str, str | None]],  # noqa: ARG002
        project_root: str,  # noqa: ARG002
        *,
        spec_context: str = '',  # noqa: ARG002
        is_followup: bool = False,  # noqa: ARG002
        image_paths: tuple[str, ...] = (),  # noqa: ARG002
    ) -> str | None:
        return None

    def start_spec_tensions(
        self,
        end_state: str,  # noqa: ARG002
        zero_state: list[str],  # noqa: ARG002
        project_root: str,  # noqa: ARG002
        *,
        spec_context: str = '',  # noqa: ARG002
        axioms: list[str] | None = None,  # noqa: ARG002
        recent_specs: list[str] | None = None,  # noqa: ARG002
        challenge_level: str = 'balanced',  # noqa: ARG002
        image_paths: tuple[str, ...] = (),  # noqa: ARG002
    ) -> str | None:
        return None

    def start_suggest_criteria(
        self,
        end_state: str,  # noqa: ARG002
        zero_state: list[str],  # noqa: ARG002
        decisions: list[tuple[str, str]],  # noqa: ARG002
        existing_criteria: list[str],  # noqa: ARG002
        project_root: str,  # noqa: ARG002
        *,
        spec_context: str = '',  # noqa: ARG002
        image_paths: tuple[str, ...] = (),  # noqa: ARG002
    ) -> str | None:
        return None

    def start_validate_criteria(
        self,
        end_state: str,  # noqa: ARG002
        criteria: list[str],  # noqa: ARG002
        completed_plans: list[str],  # noqa: ARG002
        project_root: str,  # noqa: ARG002
        *,
        completed_criteria: list[int] | None = None,  # noqa: ARG002
        baseline_checkpoint_sha: str = '',  # noqa: ARG002
        zero_state: list[str] | None = None,  # noqa: ARG002
        task_summaries: list[str] | None = None,  # noqa: ARG002
        sentinel_summaries: list[str] | None = None,  # noqa: ARG002
    ) -> str | None:
        return None

    def start_commit_message(
        self,
        diff_text: str,  # noqa: ARG002
        context: str = '',  # noqa: ARG002
    ) -> str | None:
        return None

    def start_task_scout(
        self,
        spec_end_state: str,  # noqa: ARG002
        plan_name: str,  # noqa: ARG002
        planned_state: str,  # noqa: ARG002
        task_instructions: str,  # noqa: ARG002
        project_root: str,  # noqa: ARG002
        *,
        zero_state: list[str] | None = None,  # noqa: ARG002
        spec_context: str = '',  # noqa: ARG002
        image_paths: tuple[str, ...] = (),  # noqa: ARG002
        file_paths: tuple[str, ...] = (),  # noqa: ARG002
    ) -> str | None:
        return None

    def cancel_scouts(self) -> None:
        return None

    def drain_activity(self, channel: str | None = None) -> list[ActivityBeat]:  # noqa: ARG002
        return []

    @property
    def has_pending_workers(self) -> bool:
        return False

    def close(self, wait_timeout: float = 1.5) -> None:  # noqa: ARG002
        return None

    def poll(self, job_id: str) -> BotResult | None:  # noqa: ARG002
        return None


class NoopCodeRepository:
    """Protocol-complete no-op ``CodeRepository`` for visual harnesses and stubs."""

    def current_branch(self) -> str | None:
        return None

    def head_sha(self) -> str | None:
        return None

    def ahead_behind(self) -> GitAheadBehind:
        return GitAheadBehind()

    def status(self) -> str:
        return ''

    def porcelain_status(self) -> str | None:
        return None

    def ignored_paths(self) -> frozenset[str]:
        return frozenset()

    def list_files(self) -> tuple[str, ...] | None:
        return None

    def diff(self, path: str | None = None, staged: bool = False) -> str:  # noqa: ARG002
        return ''

    def diff_head(self, path: str) -> str:  # noqa: ARG002
        return ''

    def diff_since(self, sha: str) -> str:  # noqa: ARG002
        return ''

    def rollback_to(self, sha: str) -> None:  # noqa: ARG002
        return None

    def read(self, path: str) -> str:  # noqa: ARG002
        return ''

    def stage(self, path: str) -> None:  # noqa: ARG002
        return None

    def unstage(self, path: str) -> None:  # noqa: ARG002
        return None

    def stage_all(self) -> None:
        return None

    def unstage_all(self) -> None:
        return None

    def discard(self, path: str, *, untracked: bool = False) -> None:  # noqa: ARG002
        return None

    def apply_patch(
        self,
        patch: str,  # noqa: ARG002
        *,
        cached: bool = False,  # noqa: ARG002
        reverse: bool = False,  # noqa: ARG002
    ) -> None:
        return None

    def commit(self, message: str, *, amend: bool = False) -> str:  # noqa: ARG002
        return ''

    def undo_last_commit(self) -> None:
        return None

    def list_branches(self) -> str:
        return ''

    def checkout_branch(self, name: str) -> None:  # noqa: ARG002
        return None

    def create_branch(self, name: str) -> None:  # noqa: ARG002
        return None

    def fetch(self) -> str:
        return ''

    def pull(self) -> str:
        return ''

    def push(self) -> str:
        return ''

    def stash(self, message: str = '') -> str:  # noqa: ARG002
        return ''

    def stash_pop(self) -> str:
        return ''

    def log(self, limit: int = 50) -> str:  # noqa: ARG002
        return ''

    def unpushed_commits(self) -> frozenset[str]:
        return frozenset()

    def show_commit(self, sha: str) -> tuple[str, str]:
        error_message = f'commit {sha} unavailable'
        raise GitOperationExternalError(error_message)

    def resolve_conflict(self, path: str, strategy: str) -> None:  # noqa: ARG002
        return None
