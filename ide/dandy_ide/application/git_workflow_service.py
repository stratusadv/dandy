from collections.abc import Callable
from dataclasses import dataclass

from dandy_ide.application.code_service import CodeService
from dandy_ide.application.console_service import ConsoleService
from dandy_ide.application.explorer_service import ExplorerService
from dandy_ide.domain.console import ConsoleEntryKind
from dandy_ide.domain.events import FeedbackEvent
from dandy_ide.domain.exceptions import GitOperationExternalError
from dandy_ide.domain.keymap import Keymap
from dandy_ide.domain.explorer import (
    CHANGE_SCOPE_STAGED,
    CHANGE_SCOPE_UNTRACKED,
    slugify_branch_name,
)
from dandy_ide.domain.ports import ActionWorker, GitActionResult
from dandy_ide.domain.repositories import BotRunner


def _is_dirty_checkout_error(message: str) -> bool:
    lowered = message.lower()
    return (
        'would be overwritten by checkout' in lowered
        or 'commit your changes or stash them' in lowered
        or 'local changes to the following files' in lowered
    )


def _is_conflict_error(message: str) -> bool:
    lowered = message.lower()
    return (
        'conflict' in lowered
        or 'automatic merge failed' in lowered
        or 'could not apply' in lowered
        or 'fix conflicts' in lowered
    )


@dataclass(frozen=True)
class GitFeedback:
    ok: bool
    notice: str = ''
    event: FeedbackEvent | None = None
    refresh_branch: bool = False
    refresh_changes: bool = False
    refresh_history: bool = False
    close_branch_dropdown: bool = False
    open_branch_dropdown: bool = False
    open_changes: bool = False


class GitWorkflowService:
    """Orchestrates hands-first git actions, AI commit drafting, and async sync."""

    def __init__(
        self,
        explorer: ExplorerService,
        console: ConsoleService,
        bot_runner: BotRunner,
        code: CodeService | None = None,
        action_worker: ActionWorker | None = None,
        hint_lookup: Callable[[str], str] | None = None,
    ) -> None:
        self._explorer = explorer
        self._console = console
        self._bot = bot_runner
        self.code = code
        self._action_worker = action_worker
        self._hint_lookup: Callable[[str], str] = (
            hint_lookup if hint_lookup is not None else Keymap().primary_hint
        )
        self._commit_msg_job_id: str | None = None

    @property
    def is_busy(self) -> bool:
        worker_busy = self._action_worker is not None and self._action_worker.busy
        return worker_busy or self._commit_msg_job_id is not None

    def set_code_service(self, code: CodeService | None) -> None:
        self.code = code

    def request_stop(self) -> None:
        if self._action_worker is not None:
            stop_fn = getattr(self._action_worker, 'request_stop', None)
            if callable(stop_fn):
                stop_fn()

    def close(self, join_timeout: float = 2.0) -> None:
        if self._action_worker is not None:
            self._action_worker.close(join_timeout=join_timeout)

    def _require_code(self) -> CodeService:
        if self.code is None:
            error_message = 'Project is not a git repository'
            raise GitOperationExternalError(error_message)
        return self.code

    def _log(self, kind: ConsoleEntryKind, message: str) -> None:
        self._console.log(kind, 'Git', message)

    def _run_action(
        self, action: str, label: str, work: Callable[[], GitActionResult]
    ) -> GitFeedback:
        changes = self._explorer.explorer.git_changes
        if self._action_worker is not None:
            submitted = self._action_worker.submit(action, label, work)
            if not submitted:
                return GitFeedback(
                    ok=False, notice='Git operation already in progress', event=FeedbackEvent.ERROR
                )
            changes.git_busy = True
            changes.git_busy_label = label
            self._log(ConsoleEntryKind.SYSTEM, f'{label}…')
            return GitFeedback(ok=True, notice=f'{label}…', event=FeedbackEvent.SELECT)

        result = work()
        return self._apply_action_result(result)

    def poll_actions(self) -> list[GitFeedback]:
        changes = self._explorer.explorer.git_changes
        feedbacks: list[GitFeedback] = []

        if self._action_worker is not None:
            results = self._action_worker.collect()
            changes.git_busy = self._action_worker.busy
            changes.git_busy_label = self._action_worker.active_label
            feedbacks.extend(self._apply_action_result(result) for result in results)

        if self._commit_msg_job_id is not None:
            bot_result = self._bot.poll(self._commit_msg_job_id)
            if bot_result is not None:
                self._commit_msg_job_id = None
                changes.generating_commit_message = False
                if bot_result.success and bot_result.reply:
                    changes.commit_message = bot_result.reply
                    self._log(ConsoleEntryKind.BOT, f'Drafted commit message: {bot_result.reply}')
                    feedbacks.append(
                        GitFeedback(
                            ok=True,
                            notice='AI drafted commit message',
                            event=FeedbackEvent.COMPLETE,
                        )
                    )
                else:
                    error_text = bot_result.error or 'Could not draft commit message'
                    self._log(ConsoleEntryKind.ERROR, error_text)
                    feedbacks.append(
                        GitFeedback(ok=False, notice=error_text, event=FeedbackEvent.ERROR)
                    )

        return feedbacks

    def _apply_action_result(self, result: GitActionResult) -> GitFeedback:
        changes = self._explorer.explorer.git_changes
        if result.needs_stash_branch is not None:
            changes.pending_stash_switch_branch = result.needs_stash_branch
            self._log(
                ConsoleEntryKind.DEVIATION,
                f"Local changes block checkout of '{result.needs_stash_branch}' — confirm Stash & Switch",
            )
            return GitFeedback(
                ok=False,
                notice=f"Dirty tree — click Stash & Switch for '{result.needs_stash_branch}'",
                event=FeedbackEvent.DEVIATION,
                open_branch_dropdown=True,
            )
        if not result.success:
            error_text = result.error or f'Git {result.action} failed'
            self._log(ConsoleEntryKind.ERROR, error_text)
            conflict_detected = result.has_conflicts or _is_conflict_error(error_text)
            return GitFeedback(
                ok=False,
                notice=error_text,
                event=FeedbackEvent.DEVIATION if conflict_detected else FeedbackEvent.ERROR,
                refresh_branch=conflict_detected,
                refresh_changes=conflict_detected,
                open_changes=conflict_detected,
            )

        if result.action == 'commit':
            changes.commit_message = ''
            changes.amend_mode = False
        if result.action == 'undo_commit':
            changes.pending_undo_commit = False
            if result.restored_commit_message:
                changes.commit_message = result.restored_commit_message
        if result.action in ('checkout', 'create_branch', 'create_branch_at', 'stash_switch'):
            changes.pending_stash_switch_branch = None
            changes.pending_delete_branch = None
            changes.branch_filter = ''
        if result.action == 'delete_branch':
            changes.pending_delete_branch = None
        if result.action in ('stash_drop', 'stash_pop', 'stash_apply'):
            changes.pending_drop_stash = None
            changes.previewed_stash_ref = None
        if result.message:
            self._log(ConsoleEntryKind.SYSTEM, result.message)
        return GitFeedback(
            ok=True,
            notice=result.message or f'Git {result.action} complete',
            event=FeedbackEvent.COMPLETE,
            refresh_branch=result.action
            in (
                'init',
                'checkout',
                'create_branch',
                'create_branch_at',
                'delete_branch',
                'merge',
                'rebase',
                'abort',
                'continue',
                'stash_switch',
                'fetch',
                'pull',
                'push',
                'commit',
                'undo_commit',
                'revert',
                'cherry_pick',
            ),
            refresh_changes=True,
            refresh_history=result.action
            in (
                'init',
                'commit',
                'undo_commit',
                'pull',
                'push',
                'checkout',
                'create_branch',
                'create_branch_at',
                'delete_branch',
                'merge',
                'rebase',
                'abort',
                'continue',
                'stash_switch',
                'revert',
                'cherry_pick',
            ),
            close_branch_dropdown=result.action
            in ('checkout', 'create_branch', 'create_branch_at', 'stash_switch'),
        )

    def init_repo(self) -> GitFeedback:
        try:
            code = self._require_code()
        except GitOperationExternalError as error:
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)

        def _work() -> GitActionResult:
            code.init_repo()
            return GitActionResult(
                action='init', success=True, message='Initialized git repository'
            )

        return self._run_action('init', 'Initializing git', _work)

    def stage_path(self, path: str) -> GitFeedback:
        try:
            code = self._require_code()
            code.stage(path)
        except GitOperationExternalError as error:
            self._log(ConsoleEntryKind.ERROR, str(error))
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)
        self._explorer.explorer.git_changes.pending_discard_key = None
        return GitFeedback(
            ok=True, notice=f'Staged {path}', event=FeedbackEvent.SELECT, refresh_changes=True
        )

    def unstage_path(self, path: str) -> GitFeedback:
        try:
            code = self._require_code()
            code.unstage(path)
        except GitOperationExternalError as error:
            self._log(ConsoleEntryKind.ERROR, str(error))
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)
        self._explorer.explorer.git_changes.pending_discard_key = None
        return GitFeedback(
            ok=True, notice=f'Unstaged {path}', event=FeedbackEvent.SELECT, refresh_changes=True
        )

    def toggle_stage_selected(self) -> GitFeedback:
        selected = self._explorer.explorer.git_changes.selected_item()
        if selected is None:
            return GitFeedback(ok=False)
        if selected.scope == CHANGE_SCOPE_STAGED:
            return self.unstage_path(selected.path)
        return self.stage_path(selected.path)

    def stage_all(self) -> GitFeedback:
        try:
            code = self._require_code()
            code.stage_all()
        except GitOperationExternalError as error:
            self._log(ConsoleEntryKind.ERROR, str(error))
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)
        self._explorer.explorer.git_changes.pending_discard_key = None
        self._log(ConsoleEntryKind.SYSTEM, 'Staged all changes')
        return GitFeedback(
            ok=True, notice='Staged all changes', event=FeedbackEvent.SELECT, refresh_changes=True
        )

    def unstage_all(self) -> GitFeedback:
        try:
            code = self._require_code()
            code.unstage_all()
        except GitOperationExternalError as error:
            self._log(ConsoleEntryKind.ERROR, str(error))
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)
        self._explorer.explorer.git_changes.pending_discard_key = None
        self._log(ConsoleEntryKind.SYSTEM, 'Unstaged all changes')
        return GitFeedback(
            ok=True, notice='Unstaged all changes', event=FeedbackEvent.SELECT, refresh_changes=True
        )

    def arm_discard_selected(self) -> GitFeedback:
        changes = self._explorer.explorer.git_changes
        selected = changes.selected_item()
        if selected is None:
            return GitFeedback(ok=False)
        if selected.scope == CHANGE_SCOPE_STAGED:
            return GitFeedback(
                ok=False, notice='Unstage file before discarding changes', event=FeedbackEvent.ERROR
            )
        if changes.pending_discard_key == selected.key:
            return self.confirm_discard()
        changes.pending_discard_hunk = None
        changes.pending_undo_commit = False
        changes.pending_discard_key = selected.key
        discard_key = self._hint_lookup('git_discard')
        discard_cta = (
            f'Press {discard_key} again or click Discard' if discard_key else 'Click Discard'
        )
        return GitFeedback(
            ok=True,
            notice=f'{discard_cta} to revert {selected.name}',
            event=FeedbackEvent.DEVIATION,
        )

    def arm_discard_key(self, key: str) -> GitFeedback:
        changes = self._explorer.explorer.git_changes
        target = next((item for item in changes.items if item.key == key), None)
        if target is None:
            return GitFeedback(ok=False)
        if target.scope == CHANGE_SCOPE_STAGED:
            return GitFeedback(
                ok=False, notice='Unstage file before discarding changes', event=FeedbackEvent.ERROR
            )
        changes.selected_key = target.key
        if changes.pending_discard_key == target.key:
            return self.confirm_discard()
        changes.pending_discard_hunk = None
        changes.pending_undo_commit = False
        changes.pending_discard_key = target.key
        return GitFeedback(
            ok=True, notice=f'Click Discard to revert {target.name}', event=FeedbackEvent.DEVIATION
        )

    def cancel_discard(self) -> None:
        changes = self._explorer.explorer.git_changes
        changes.pending_discard_key = None
        changes.pending_discard_hunk = None
        changes.pending_undo_commit = False

    def confirm_discard(self) -> GitFeedback:
        changes = self._explorer.explorer.git_changes
        if changes.pending_undo_commit:
            changes.pending_undo_commit = False
            return self.undo_last_commit()
        if changes.pending_discard_hunk is not None:
            hunk_ordinal = changes.pending_discard_hunk
            return self._apply_discard_hunk(hunk_ordinal)
        target_key = changes.pending_discard_key
        if target_key is None:
            return GitFeedback(ok=False)
        target = next((item for item in changes.items if item.key == target_key), None)
        changes.pending_discard_key = None
        if target is None:
            return GitFeedback(ok=False)
        return self.discard_path(target.path, untracked=(target.scope == CHANGE_SCOPE_UNTRACKED))

    def discard_path(self, path: str, *, untracked: bool = False) -> GitFeedback:
        try:
            code = self._require_code()
            code.discard(path, untracked=untracked)
        except GitOperationExternalError as error:
            self._log(ConsoleEntryKind.ERROR, str(error))
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)
        verb = 'Deleted untracked' if untracked else 'Discarded changes in'
        self._log(ConsoleEntryKind.SYSTEM, f'{verb} {path}')
        return GitFeedback(
            ok=True,
            notice=f'{verb} {path}',
            event=FeedbackEvent.CLOSE_OVERLAY,
            refresh_changes=True,
        )

    def toggle_stage_hunk(self, hunk_ordinal: int | None = None) -> GitFeedback:
        hunk_info = (
            self._explorer.build_hunk_patch_for_ordinal(hunk_ordinal)
            if hunk_ordinal is not None
            else self._explorer.build_current_hunk_patch()
        )
        if hunk_info is None:
            return self.toggle_stage_selected()
        selected, patch = hunk_info
        is_staged = selected.scope == CHANGE_SCOPE_STAGED
        try:
            code = self._require_code()
            code.apply_patch(patch, cached=True, reverse=is_staged)
        except GitOperationExternalError as error:
            self._log(ConsoleEntryKind.ERROR, str(error))
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)
        verb = 'Unstaged hunk in' if is_staged else 'Staged hunk in'
        return GitFeedback(
            ok=True,
            notice=f'{verb} {selected.name}',
            event=FeedbackEvent.SELECT,
            refresh_changes=True,
        )

    def toggle_stage_current_hunk(self) -> GitFeedback:
        return self.toggle_stage_hunk(None)

    def toggle_stage_selected_lines(self) -> GitFeedback:
        selection_patch = self._explorer.build_selected_lines_patch()
        if selection_patch is None:
            return self.toggle_stage_current_hunk()
        selected, patch, is_staged = selection_patch
        try:
            code = self._require_code()
            code.apply_patch(patch, cached=True, reverse=is_staged)
        except GitOperationExternalError as error:
            self._log(ConsoleEntryKind.ERROR, str(error))
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)
        self._explorer.explorer.git_changes.clear_diff_selection()
        verb = 'Unstaged lines in' if is_staged else 'Staged lines in'
        return GitFeedback(
            ok=True,
            notice=f'{verb} {selected.name}',
            event=FeedbackEvent.SELECT,
            refresh_changes=True,
        )

    def arm_discard_hunk(self, hunk_ordinal: int | None = None) -> GitFeedback:
        changes = self._explorer.explorer.git_changes
        resolved_ordinal = (
            hunk_ordinal if hunk_ordinal is not None else self._explorer.current_hunk_ordinal()
        )
        if resolved_ordinal is None:
            return self.arm_discard_selected()
        hunk_info = self._explorer.build_hunk_patch_for_ordinal(resolved_ordinal)
        if hunk_info is None:
            return self.arm_discard_selected()
        selected, _patch = hunk_info
        if selected.scope == CHANGE_SCOPE_STAGED:
            return GitFeedback(
                ok=False, notice='Unstage hunk before discarding', event=FeedbackEvent.ERROR
            )
        if changes.pending_discard_hunk == resolved_ordinal:
            return self._apply_discard_hunk(resolved_ordinal)
        changes.pending_discard_key = None
        changes.pending_undo_commit = False
        changes.pending_discard_hunk = resolved_ordinal
        discard_key = self._hint_lookup('git_discard')
        discard_cta = (
            f'Press {discard_key} again or click Discard' if discard_key else 'Click Discard'
        )
        return GitFeedback(
            ok=True,
            notice=f'{discard_cta} to revert hunk {resolved_ordinal + 1} in {selected.name}',
            event=FeedbackEvent.DEVIATION,
        )

    def arm_discard_current_hunk(self) -> GitFeedback:
        return self.arm_discard_hunk(None)

    def _apply_discard_hunk(self, hunk_ordinal: int) -> GitFeedback:
        changes = self._explorer.explorer.git_changes
        changes.pending_discard_hunk = None
        hunk_info = self._explorer.build_hunk_patch_for_ordinal(hunk_ordinal)
        if hunk_info is None:
            return GitFeedback(ok=False)
        selected, patch = hunk_info
        try:
            code = self._require_code()
            code.apply_patch(patch, cached=False, reverse=True)
        except GitOperationExternalError as error:
            self._log(ConsoleEntryKind.ERROR, str(error))
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)
        self._log(ConsoleEntryKind.SYSTEM, f'Discarded hunk in {selected.path}')
        return GitFeedback(
            ok=True,
            notice=f'Discarded hunk in {selected.name}',
            event=FeedbackEvent.CLOSE_OVERLAY,
            refresh_changes=True,
        )

    def revert_gutter_hunk(self, raw_patch: str, file_name: str) -> GitFeedback:
        if not raw_patch.strip():
            return GitFeedback(
                ok=False, notice='Cannot revert untracked or empty hunk', event=FeedbackEvent.ERROR
            )
        try:
            code = self._require_code()
            code.apply_patch(raw_patch, cached=False, reverse=True)
        except GitOperationExternalError as error:
            self._log(ConsoleEntryKind.ERROR, str(error))
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)
        self._log(ConsoleEntryKind.SYSTEM, f'Reverted hunk in {file_name}')
        return GitFeedback(
            ok=True,
            notice=f'Reverted hunk in {file_name}',
            event=FeedbackEvent.CLOSE_OVERLAY,
            refresh_changes=True,
        )

    def resolve_conflict(self, path: str, strategy: str) -> GitFeedback:
        try:
            code = self._require_code()
            code.resolve_conflict(path, strategy)
        except GitOperationExternalError as error:
            self._log(ConsoleEntryKind.ERROR, str(error))
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)
        self._log(ConsoleEntryKind.SYSTEM, f'Resolved conflict ({strategy}) for {path}')
        return GitFeedback(
            ok=True,
            notice=f'Resolved {path} ({strategy})',
            event=FeedbackEvent.COMPLETE,
            refresh_changes=True,
        )

    def toggle_amend_mode(self) -> GitFeedback:
        changes = self._explorer.explorer.git_changes
        changes.amend_mode = not changes.amend_mode
        if changes.amend_mode and not changes.commit_message.strip() and self.code is not None:
            previous = self.code.last_commit_message()
            if previous:
                changes.commit_message = previous
        label = 'Amend last commit enabled' if changes.amend_mode else 'Amend mode off'
        return GitFeedback(ok=True, notice=label, event=FeedbackEvent.SELECT)

    def start_ai_commit_message(self, context: str = '') -> GitFeedback:
        changes = self._explorer.explorer.git_changes
        if changes.generating_commit_message:
            return GitFeedback(ok=False, notice='Already drafting commit message…')
        try:
            code = self._require_code()
            diff_text = (
                code.diff(staged=True) if changes.has_staged_changes else code.diff(staged=False)
            )
            if not diff_text.strip() and changes.items:
                diff_text = '\n'.join(
                    f'{item.status_code} {item.path}' for item in changes.items[:40]
                )
        except GitOperationExternalError as error:
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)
        if not diff_text.strip():
            return GitFeedback(
                ok=False, notice='No changes to summarize', event=FeedbackEvent.ERROR
            )
        job_id = self._bot.start_commit_message(diff_text, context)
        if job_id is None:
            return GitFeedback(
                ok=False, notice='AI commit drafting unavailable', event=FeedbackEvent.ERROR
            )
        changes.generating_commit_message = True
        self._commit_msg_job_id = job_id
        self._log(ConsoleEntryKind.BOT, 'Drafting AI commit message…')
        return GitFeedback(ok=True, notice='Drafting commit message…', event=FeedbackEvent.CREATE)

    def commit(
        self,
        message: str | None = None,
        *,
        stage_all_if_empty: bool = True,
        amend: bool | None = None,
    ) -> GitFeedback:
        changes = self._explorer.explorer.git_changes
        use_amend = changes.amend_mode if amend is None else amend
        text = (message if message is not None else changes.commit_message).strip()
        if not text:
            ai_key = self._hint_lookup('git_ai_commit_message')
            ai_suffix = f' (or press {ai_key} for AI draft)' if ai_key else ''
            return GitFeedback(
                ok=False, notice=f'Enter a commit message{ai_suffix}', event=FeedbackEvent.ERROR
            )
        try:
            code = self._require_code()
        except GitOperationExternalError as error:
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)
        auto_stage = stage_all_if_empty and not use_amend and not changes.has_staged_changes

        def _work() -> GitActionResult:
            if auto_stage:
                code.stage_all()
            summary = code.commit(text, amend=use_amend)
            return GitActionResult(action='commit', success=True, message=summary)

        label = 'Amending' if use_amend else 'Committing'
        return self._run_action('commit', label, _work)

    def arm_undo_last_commit(self) -> GitFeedback:
        changes = self._explorer.explorer.git_changes
        if changes.pending_undo_commit:
            changes.pending_undo_commit = False
            return self.undo_last_commit()
        changes.pending_discard_key = None
        changes.pending_discard_hunk = None
        changes.pending_undo_commit = True
        return GitFeedback(
            ok=True,
            notice='Confirm Undo to soft-reset HEAD~1 (changes stay staged)',
            event=FeedbackEvent.DEVIATION,
        )

    def undo_last_commit(self) -> GitFeedback:
        try:
            code = self._require_code()
        except GitOperationExternalError as error:
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)

        def _work() -> GitActionResult:
            previous_message = code.last_commit_message()
            code.undo_last_commit()
            return GitActionResult(
                action='undo_commit',
                success=True,
                message='Undid last commit (changes kept staged)',
                restored_commit_message=previous_message or None,
            )

        return self._run_action('undo_commit', 'Undoing commit', _work)

    def checkout_branch(self, name: str, *, stash_first: bool = False) -> GitFeedback:
        try:
            code = self._require_code()
        except GitOperationExternalError as error:
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)
        target = name.strip()
        action_name = 'stash_switch' if stash_first else 'checkout'

        def _work() -> GitActionResult:
            if stash_first:
                code.stash(f'dandy: before switch to {target}')
            try:
                code.checkout_branch(target)
            except GitOperationExternalError as error:
                if not stash_first and _is_dirty_checkout_error(str(error)):
                    return GitActionResult(
                        action=action_name,
                        success=False,
                        error=str(error),
                        needs_stash_branch=target,
                    )
                raise
            return GitActionResult(
                action=action_name, success=True, message=f'Switched to branch {target}'
            )

        return self._run_action(action_name, f'Switching to {target}', _work)

    def create_branch(self, name: str) -> GitFeedback:
        try:
            code = self._require_code()
        except GitOperationExternalError as error:
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)
        target = name.strip()
        if not target:
            return GitFeedback(
                ok=False, notice='Branch name cannot be empty', event=FeedbackEvent.ERROR
            )

        def _work() -> GitActionResult:
            code.create_branch(target)
            return GitActionResult(
                action='create_branch', success=True, message=f'Created & switched to {target}'
            )

        return self._run_action('create_branch', f'Creating {target}', _work)

    def create_branch_at(self, name: str, ref: str) -> GitFeedback:
        try:
            code = self._require_code()
        except GitOperationExternalError as error:
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)
        target = name.strip()
        if not target:
            return GitFeedback(
                ok=False, notice='Branch name cannot be empty', event=FeedbackEvent.ERROR
            )

        def _work() -> GitActionResult:
            code.create_branch_at(target, ref)
            return GitActionResult(
                action='create_branch_at',
                success=True,
                message=f'Created branch {target} at {ref[:7]}',
            )

        return self._run_action('create_branch_at', f'Creating {target}', _work)

    def delete_branch(self, name: str, *, force: bool = False) -> GitFeedback:
        try:
            code = self._require_code()
        except GitOperationExternalError as error:
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)
        target = name.strip()

        def _work() -> GitActionResult:
            code.delete_branch(target, force=force)
            return GitActionResult(
                action='delete_branch', success=True, message=f'Deleted branch {target}'
            )

        return self._run_action('delete_branch', f'Deleting {target}', _work)

    def merge_branch(self, name: str) -> GitFeedback:
        try:
            code = self._require_code()
        except GitOperationExternalError as error:
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)
        target = name.strip()

        def _work() -> GitActionResult:
            try:
                summary = code.merge_branch(target)
            except GitOperationExternalError as error:
                if _is_conflict_error(str(error)):
                    return GitActionResult(
                        action='merge', success=False, error=str(error), has_conflicts=True
                    )
                raise
            return GitActionResult(action='merge', success=True, message=summary)

        return self._run_action('merge', f'Merging {target}', _work)

    def rebase_branch(self, name: str) -> GitFeedback:
        try:
            code = self._require_code()
        except GitOperationExternalError as error:
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)
        target = name.strip()

        def _work() -> GitActionResult:
            try:
                summary = code.rebase_branch(target)
            except GitOperationExternalError as error:
                if _is_conflict_error(str(error)):
                    return GitActionResult(
                        action='rebase', success=False, error=str(error), has_conflicts=True
                    )
                raise
            return GitActionResult(action='rebase', success=True, message=summary)

        return self._run_action('rebase', f'Rebasing onto {target}', _work)

    def abort_operation(self) -> GitFeedback:
        operation = self._explorer.explorer.git_changes.repo_state.operation
        if not operation:
            return GitFeedback(
                ok=False, notice='No git merge or rebase in progress', event=FeedbackEvent.ERROR
            )
        try:
            code = self._require_code()
        except GitOperationExternalError as error:
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)

        def _work() -> GitActionResult:
            return GitActionResult(
                action='abort', success=True, message=code.abort_operation(operation)
            )

        return self._run_action('abort', f'Aborting {operation}', _work)

    def continue_operation(self) -> GitFeedback:
        operation = self._explorer.explorer.git_changes.repo_state.operation
        if not operation:
            return GitFeedback(
                ok=False, notice='No git merge or rebase in progress', event=FeedbackEvent.ERROR
            )
        try:
            code = self._require_code()
        except GitOperationExternalError as error:
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)

        def _work() -> GitActionResult:
            try:
                summary = code.continue_operation(operation)
            except GitOperationExternalError as error:
                if _is_conflict_error(str(error)):
                    return GitActionResult(
                        action='continue', success=False, error=str(error), has_conflicts=True
                    )
                raise
            return GitActionResult(action='continue', success=True, message=summary)

        return self._run_action('continue', f'Continuing {operation}', _work)

    def create_spec_branch(self, spec_title: str) -> GitFeedback:
        return self.create_branch(slugify_branch_name(spec_title))

    def fetch(self) -> GitFeedback:
        try:
            code = self._require_code()
        except GitOperationExternalError as error:
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)

        def _work() -> GitActionResult:
            return GitActionResult(action='fetch', success=True, message=code.fetch())

        return self._run_action('fetch', 'Fetching', _work)

    def pull(self, *, rebase: bool = False) -> GitFeedback:
        try:
            code = self._require_code()
        except GitOperationExternalError as error:
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)

        def _work() -> GitActionResult:
            try:
                summary = code.pull(rebase=rebase)
            except GitOperationExternalError as error:
                if _is_conflict_error(str(error)):
                    return GitActionResult(
                        action='pull', success=False, error=str(error), has_conflicts=True
                    )
                raise
            return GitActionResult(action='pull', success=True, message=summary)

        return self._run_action('pull', 'Pulling (rebase)' if rebase else 'Pulling', _work)

    def push(self, *, force_with_lease: bool = False) -> GitFeedback:
        try:
            code = self._require_code()
        except GitOperationExternalError as error:
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)

        def _work() -> GitActionResult:
            return GitActionResult(
                action='push', success=True, message=code.push(force_with_lease=force_with_lease)
            )

        return self._run_action('push', 'Force pushing' if force_with_lease else 'Pushing', _work)

    def stash(self, message: str = '') -> GitFeedback:
        try:
            code = self._require_code()
        except GitOperationExternalError as error:
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)

        def _work() -> GitActionResult:
            return GitActionResult(action='stash', success=True, message=code.stash(message))

        return self._run_action('stash', 'Stashing', _work)

    def stash_pop(self, ref: str = '') -> GitFeedback:
        try:
            code = self._require_code()
        except GitOperationExternalError as error:
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)

        def _work() -> GitActionResult:
            try:
                summary = code.stash_pop(ref)
            except GitOperationExternalError as error:
                if _is_conflict_error(str(error)):
                    return GitActionResult(
                        action='stash_pop', success=False, error=str(error), has_conflicts=True
                    )
                raise
            return GitActionResult(action='stash_pop', success=True, message=summary)

        return self._run_action('stash_pop', 'Popping stash', _work)

    def stash_apply(self, ref: str = '') -> GitFeedback:
        try:
            code = self._require_code()
        except GitOperationExternalError as error:
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)

        def _work() -> GitActionResult:
            try:
                summary = code.stash_apply(ref)
            except GitOperationExternalError as error:
                if _is_conflict_error(str(error)):
                    return GitActionResult(
                        action='stash_apply', success=False, error=str(error), has_conflicts=True
                    )
                raise
            return GitActionResult(action='stash_apply', success=True, message=summary)

        return self._run_action('stash_apply', 'Applying stash', _work)

    def stash_drop(self, ref: str) -> GitFeedback:
        try:
            code = self._require_code()
        except GitOperationExternalError as error:
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)

        def _work() -> GitActionResult:
            return GitActionResult(action='stash_drop', success=True, message=code.stash_drop(ref))

        return self._run_action('stash_drop', f'Dropping {ref}', _work)

    def revert_commit(self, sha: str) -> GitFeedback:
        try:
            code = self._require_code()
        except GitOperationExternalError as error:
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)

        def _work() -> GitActionResult:
            try:
                summary = code.revert_commit(sha)
            except GitOperationExternalError as error:
                if _is_conflict_error(str(error)):
                    return GitActionResult(
                        action='revert', success=False, error=str(error), has_conflicts=True
                    )
                raise
            return GitActionResult(action='revert', success=True, message=summary)

        return self._run_action('revert', f'Reverting {sha[:7]}', _work)

    def cherry_pick(self, sha: str) -> GitFeedback:
        try:
            code = self._require_code()
        except GitOperationExternalError as error:
            return GitFeedback(ok=False, notice=str(error), event=FeedbackEvent.ERROR)

        def _work() -> GitActionResult:
            try:
                summary = code.cherry_pick(sha)
            except GitOperationExternalError as error:
                if _is_conflict_error(str(error)):
                    return GitActionResult(
                        action='cherry_pick', success=False, error=str(error), has_conflicts=True
                    )
                raise
            return GitActionResult(action='cherry_pick', success=True, message=summary)

        return self._run_action('cherry_pick', f'Cherry-picking {sha[:7]}', _work)
