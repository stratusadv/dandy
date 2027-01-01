from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Mapping
    from pathlib import Path

    from dandy_ide.domain.agent import (
        ActivityBeat,
        AgentResult,
        AgentUsageDelta,
        BotResult,
        ConnectionInfo,
        LlmConfigValues,
        SentinelResult,
    )
    from dandy_ide.domain.diagnostics.models import DebugSnapshot
    from dandy_ide.domain.events import FeedbackEvent, Notification
    from dandy_ide.domain.explorer import (
        FileNode,
        GitAheadBehind,
        GitRepoState,
        ImageMetadata,
        RepoSearchResult,
    )
    from dandy_ide.domain.serialization import JsonObject
    from dandy_ide.domain.terminal.session import ShellProfile
    from dandy_ide.domain.workspace import SystemStats


class DocumentRepository(Protocol):
    def load(self, path: str) -> str: ...

    def save(self, path: str, text: str) -> None: ...

    def stat_signature(self, path: str) -> tuple[int, int] | None: ...

    def create_file(self, path: str, text: str = '') -> None: ...

    def create_directory(self, path: str) -> None: ...

    def rename_path(self, source: str, destination: str) -> None: ...

    def delete_path(self, path: str) -> None: ...

    def path_exists(self, path: str) -> bool: ...

    def count_directory_entries(self, path: str, *, limit: int = 500) -> int: ...


class ImageRepository(Protocol):
    def inspect(self, path: str) -> ImageMetadata: ...


class ImageAttachmentStore(Protocol):
    def stage_image(self, source_path: str, project_root: str) -> str: ...

    def stage_image_bytes(
        self,
        image_bytes: bytes,
        project_root: str,
        *,
        extension: str = '.png',
        prefix: str = 'pasted',
    ) -> str: ...

    def stage_text_file(self, source_path: str, project_root: str) -> str: ...

    def stage_pasted_text(self, text: str, project_root: str, *, prefix: str = 'pasted') -> str: ...

    def stage_attachment(self, source_path: str, project_root: str) -> tuple[str, str]: ...


class FilePicker(Protocol):
    def pick_images(self, *, initial_dir: str = '') -> tuple[str, ...]: ...

    def pick_files(self, *, initial_dir: str = '') -> tuple[str, ...]: ...


class CodeRepository(Protocol):
    def init_repo(self) -> None: ...

    def current_branch(self) -> str | None: ...

    def head_sha(self) -> str | None: ...

    def ahead_behind(self) -> GitAheadBehind: ...

    def repo_state(self) -> GitRepoState: ...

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

    def last_commit_message(self) -> str: ...

    def undo_last_commit(self) -> None: ...

    def list_branches(self) -> str: ...

    def checkout_branch(self, name: str) -> None: ...

    def create_branch(self, name: str) -> None: ...

    def create_branch_at(self, name: str, ref: str) -> None: ...

    def delete_branch(self, name: str, *, force: bool = False) -> None: ...

    def merge_branch(self, name: str) -> str: ...

    def rebase_branch(self, name: str) -> str: ...

    def abort_operation(self, operation: str) -> str: ...

    def continue_operation(self, operation: str) -> str: ...

    def fetch(self) -> str: ...

    def pull(self, *, rebase: bool = False) -> str: ...

    def push(self, *, force_with_lease: bool = False) -> str: ...

    def stash(self, message: str = '') -> str: ...

    def stash_pop(self, ref: str = '') -> str: ...

    def stash_apply(self, ref: str = '') -> str: ...

    def stash_drop(self, ref: str) -> str: ...

    def stash_show(self, ref: str) -> str: ...

    def list_stashes(self) -> str: ...

    def log(self, limit: int = 50) -> str: ...

    def unpushed_commits(self) -> frozenset[str]: ...

    def show_commit(self, sha: str) -> tuple[str, str]: ...

    def show_commit_detail(self, sha: str) -> tuple[str, str, str, str, str]: ...

    def revert_commit(self, sha: str) -> str: ...

    def cherry_pick(self, sha: str) -> str: ...

    def blame(self, path: str) -> dict[int, str]: ...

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
        image_paths: tuple[str, ...] = (),
        file_paths: tuple[str, ...] = (),
        verify_on_finish: bool = True,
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
        self,
        end_state: str,
        project_root: str,
        *,
        spec_context: str = '',
        image_paths: tuple[str, ...] = (),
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
        image_paths: tuple[str, ...] = (),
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
        image_paths: tuple[str, ...] = (),
    ) -> str: ...

    def start_deviation_fix_plan(
        self,
        spec_end_state: str,
        plan_name: str,
        plan_planned_state: str,
        task_instructions: str,
        deviation_summary: str,
        project_root: str,
        *,
        task_output: str = '',
        zero_state: list[str] | None = None,
        decisions: list[tuple[str, str]] | None = None,
        spec_context: str = '',
        image_paths: tuple[str, ...] = (),
    ) -> str | None: ...

    def start_discover_reply(
        self,
        message: str,
        history: list[tuple[str, str]],
        context: str,
        project_root: str,
        *,
        chat_id: str | None = None,
        ide_snapshot: dict[str, object] | None = None,
        image_paths: tuple[str, ...] = (),
        file_paths: tuple[str, ...] = (),
        challenge_level: str = 'balanced',
    ) -> str: ...

    def start_discover_title(
        self, user_message: str, assistant_reply: str, current_title: str
    ) -> str | None: ...

    def start_classify_spec(
        self,
        end_state: str,
        project_root: str,
        *,
        spec_context: str = '',
        image_paths: tuple[str, ...] = (),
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
        image_paths: tuple[str, ...] = (),
    ) -> str | None: ...

    def start_spec_tensions(
        self,
        end_state: str,
        zero_state: list[str],
        project_root: str,
        *,
        spec_context: str = '',
        recent_specs: list[str] | None = None,
        challenge_level: str = 'balanced',
        image_paths: tuple[str, ...] = (),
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
        image_paths: tuple[str, ...] = (),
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
        zero_state: list[str] | None = None,
        task_summaries: list[str] | None = None,
        sentinel_summaries: list[str] | None = None,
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
        image_paths: tuple[str, ...] = (),
        file_paths: tuple[str, ...] = (),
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
    # Dynamic seam: user-editable JSON theme payloads loaded from disk.
    def load_theme(self) -> dict[str, Any]: ...

    def save_theme(self, theme_state: dict[str, Any]) -> None: ...


class KeymapRepository(Protocol):
    def load(self) -> dict[str, str | list[str] | None]: ...

    def save(self, command_chords: dict[str, str | list[str] | None]) -> None: ...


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

    def remove(self, path: str) -> tuple[str, ...]: ...


class LlmConfigRepository(Protocol):
    def load(self, project_root: str) -> LlmConfigValues: ...

    def save(self, values: LlmConfigValues) -> None: ...


class WorkspaceLockPort(Protocol):
    @property
    def holder_pid(self) -> int | None: ...

    def switch_project(self, project_root: Path, *, wait_timeout: float = 0.0) -> bool: ...

    def release(self) -> None: ...


class DiagnosticsPort(Protocol):
    def collect(
        self,
        service: object,
        *,
        include_thread_stacks: bool = False,
        live_debug_logging: bool = False,
    ) -> DebugSnapshot: ...

    def set_live_debug_logging(self, enabled: bool) -> None: ...

    def export_bundle(self, project_root: Path, snapshot: DebugSnapshot) -> Path: ...

    def save_flight_now(self, project_root: Path) -> Path | None: ...

    def clear_recorded_errors(self) -> None: ...


class PtyProcess(Protocol):
    @property
    def is_alive(self) -> bool: ...

    @property
    def exit_code(self) -> int | None: ...

    @property
    def has_foreground_child(self) -> bool: ...

    def write(self, data: bytes) -> None: ...

    def drain_output(self, max_bytes: int = 65536) -> bytes: ...

    def resize(self, columns: int, rows: int) -> None: ...

    def close(self) -> None: ...


class PtySpawner(Protocol):
    def available_profiles(self) -> tuple[ShellProfile, ...]: ...

    def resolve_profile(self, profile_id: str) -> ShellProfile: ...

    def spawn(
        self,
        *,
        cwd: str,
        columns: int,
        rows: int,
        profile_id: str = 'auto',
        activate_venv: bool = False,
        project_root: str = '',
        extra_env: Mapping[str, str] | None = None,
        wake_callback: Callable[[], None] | None = None,
    ) -> PtyProcess: ...
