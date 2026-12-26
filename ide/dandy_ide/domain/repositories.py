from collections.abc import Collection
from pathlib import Path
from typing import Any, Protocol

from dandy_ide.domain.agent import (
    ActivityBeat,
    AgentResult,
    AgentUsageDelta,
    BotResult,
    ConnectionInfo,
    LlmConfigValues,
    SentinelResult,
)
from dandy_ide.domain.events import FeedbackEvent, Notification
from dandy_ide.domain.explorer import FileNode, GitAheadBehind, ImageMetadata, RepoSearchResult
from dandy_ide.domain.serialization import JsonObject
from dandy_ide.domain.workspace import SystemStats


class DocumentRepository(Protocol):
    def load(self, path: str) -> str: ...

    def save(self, path: str, text: str) -> None: ...

    def stat_signature(self, path: str) -> tuple[int, int] | None: ...


class ImageRepository(Protocol):
    def inspect(self, path: str) -> ImageMetadata: ...


class CodeRepository(Protocol):
    def current_branch(self) -> str | None: ...

    def head_sha(self) -> str | None: ...

    def ahead_behind(self) -> GitAheadBehind: ...

    def status(self) -> str: ...

    def porcelain_status(self) -> str | None: ...

    def ignored_paths(self) -> frozenset[str]: ...

    def list_files(self) -> tuple[str, ...] | None: ...

    def diff(self, path: str | None = None, staged: bool = False) -> str: ...

    def diff_head(self, path: str) -> str: ...

    def diff_since(self, sha: str) -> str: ...

    def rollback_to(self, sha: str) -> None: ...

    def read(self, path: str) -> str: ...

    def stage(self, path: str) -> None: ...

    def unstage(self, path: str) -> None: ...

    def stage_all(self) -> None: ...

    def unstage_all(self) -> None: ...

    def discard(self, path: str, *, untracked: bool = False) -> None: ...

    def apply_patch(self, patch: str, *, cached: bool = False, reverse: bool = False) -> None: ...

    def commit(self, message: str, *, amend: bool = False) -> str: ...

    def undo_last_commit(self) -> None: ...

    def list_branches(self) -> str: ...

    def checkout_branch(self, name: str) -> None: ...

    def create_branch(self, name: str) -> None: ...

    def fetch(self) -> str: ...

    def pull(self) -> str: ...

    def push(self) -> str: ...

    def stash(self, message: str = '') -> str: ...

    def stash_pop(self) -> str: ...

    def log(self, limit: int = 50) -> str: ...

    def unpushed_commits(self) -> frozenset[str]: ...

    def show_commit(self, sha: str) -> tuple[str, str]: ...

    def resolve_conflict(self, path: str, strategy: str) -> None: ...


class StatsRepository(Protocol):
    def read(self) -> SystemStats: ...


class FileTreeRepository(Protocol):
    def build_tree(self, path: str, *, expanded_paths: Collection[str] = ()) -> FileNode: ...

    def load_directory(self, directory: str, *, depth_limit: int = 2) -> tuple[FileNode, ...]: ...

    def list_files(self, path: str) -> tuple[str, ...]: ...


class CodeSearchRepository(Protocol):
    def search(
        self, root_path: str, query: str, *, case_sensitive: bool = False, max_matches: int = 200
    ) -> RepoSearchResult: ...


class AgentRunner(Protocol):
    def start(
        self,
        prompt: str,
        working_directory: str = '',
        yolo: bool = True,
        session_key: str | None = None,
        execution_mode: str = 'full',
    ) -> str: ...

    def poll(self, run_id: str) -> AgentResult | None: ...

    def drain_activity(self) -> list[ActivityBeat]: ...

    def stop(self) -> None: ...

    def steer(self, note: str) -> None: ...

    def reset_session(self, session_key: str | None = None) -> None: ...

    @property
    def has_pending_workers(self) -> bool: ...

    def close(self, wait_timeout: float = 2.0) -> None: ...


class BotRunner(Protocol):
    def start_zero_state(
        self, end_state: str, project_root: str, *, spec_context: str = ''
    ) -> str: ...

    def start_plans_and_tasks(
        self,
        end_state: str,
        criteria: list[str],
        zero_state: list[str],
        project_root: str,
        *,
        decisions: list[tuple[str, str]] | None = None,
        spec_context: str = '',
    ) -> str: ...

    def start_plan_tasks(
        self,
        end_state: str,
        plan_name: str,
        planned_state: str,
        project_root: str,
        *,
        decisions: list[tuple[str, str]] | None = None,
        spec_context: str = '',
    ) -> str: ...

    def start_discover_reply(
        self,
        message: str,
        history: list[tuple[str, str]],
        context: str,
        project_root: str,
        *,
        chat_id: str | None = None,
        ide_snapshot: dict[str, object] | None = None,
    ) -> str: ...

    def start_discover_title(
        self, user_message: str, assistant_reply: str, current_title: str
    ) -> str | None: ...

    def start_classify_spec(
        self, end_state: str, project_root: str, *, spec_context: str = ''
    ) -> str | None: ...

    def start_spec_questions(
        self,
        end_state: str,
        zero_state: list[str],
        existing_questions: list[tuple[str, str | None]],
        project_root: str,
        *,
        spec_context: str = '',
        is_followup: bool = False,
    ) -> str | None: ...

    def start_suggest_criteria(
        self,
        end_state: str,
        zero_state: list[str],
        decisions: list[tuple[str, str]],
        existing_criteria: list[str],
        project_root: str,
        *,
        spec_context: str = '',
    ) -> str | None: ...

    def start_validate_criteria(
        self,
        end_state: str,
        criteria: list[str],
        completed_plans: list[str],
        project_root: str,
        *,
        completed_criteria: list[int] | None = None,
        baseline_checkpoint_sha: str = '',
    ) -> str | None: ...

    def start_commit_message(self, diff_text: str, context: str = '') -> str | None: ...

    def start_task_scout(
        self,
        spec_end_state: str,
        plan_name: str,
        planned_state: str,
        task_instructions: str,
        project_root: str,
        *,
        zero_state: list[str] | None = None,
        spec_context: str = '',
    ) -> str | None: ...

    def cancel_scouts(self) -> None: ...

    def drain_activity(self, channel: str | None = None) -> list[ActivityBeat]: ...

    @property
    def has_pending_workers(self) -> bool: ...

    def close(self, wait_timeout: float = 1.5) -> None: ...

    def poll(self, job_id: str) -> BotResult | None: ...


class SentinelRunner(Protocol):
    def start_verification(
        self, project_root: str, *, use_snapshot: bool = False, label: str = ''
    ) -> str: ...

    def poll(self, job_id: str) -> SentinelResult | None: ...

    def drain_activity(self) -> list[ActivityBeat]: ...

    def cancel(self, job_id: str | None = None) -> None: ...

    def close(self) -> None: ...


class ConnectionMonitor(Protocol):
    def check(self, project_root: str) -> ConnectionInfo: ...


class UsageMonitor(Protocol):
    def drain(self) -> AgentUsageDelta: ...

    def reset_cursor(self) -> None: ...

    def close(self) -> None: ...


class SkillRepository(Protocol):
    def list_skills(self, project_root: str) -> tuple[str, ...]: ...


class StateRepository(Protocol):
    def load(self) -> JsonObject: ...

    def save(self, state: JsonObject) -> None: ...

    def consume_recovery_notice(self) -> str | None: ...


class SettingsRepository(Protocol):
    # Dynamic seam: hand-edited JSON schema and settings payloads read from disk.
    def load_schema(self) -> dict[str, Any]: ...

    def load_values(self) -> dict[str, Any]: ...

    def save_values(self, values: dict[str, Any]) -> None: ...

    def consume_recovery_notice(self) -> str | None: ...


class ThemeRepository(Protocol):
    def load_theme(self) -> dict[str, Any]: ...

    def save_theme(self, theme_state: dict[str, Any]) -> None: ...


class KeymapRepository(Protocol):
    def load(self) -> dict[str, str | None]: ...

    def save(self, command_chords: dict[str, str | None]) -> None: ...


class SoundPlayer(Protocol):
    def play(self, event: FeedbackEvent) -> None: ...


class DesktopNotifier(Protocol):
    def notify(self, notification: Notification) -> None: ...


class Clipboard(Protocol):
    def get_text(self) -> str: ...

    def set_text(self, text: str) -> bool: ...


class RecentProjectsRepository(Protocol):
    def load(self) -> tuple[str, ...]: ...

    def record(self, path: str) -> tuple[str, ...]: ...


class LlmConfigRepository(Protocol):
    def load(self, project_root: str) -> LlmConfigValues: ...

    def save(self, values: LlmConfigValues) -> None: ...


class WorkspaceLockPort(Protocol):
    @property
    def holder_pid(self) -> int | None: ...

    def switch_project(self, project_root: Path, *, wait_timeout: float = 0.0) -> bool: ...

    def release(self) -> None: ...
