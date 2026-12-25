from dataclasses import dataclass
from typing import Callable

from dandy_ide.application.code_service import CodeService
from dandy_ide.application.console_service import ConsoleService
from dandy_ide.application.explorer_service import ExplorerService
from dandy_ide.domain.console import ConsoleEntryKind
from dandy_ide.domain.events import FeedbackEvent
from dandy_ide.domain.exceptions import GitOperationExternalError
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


@dataclass(frozen=True)
class GitFeedback:
    ok: bool
    notice: str = ''
    event: FeedbackEvent | None = None
    refresh_branch: bool = False
    refresh_changes: bool = False
    refresh_history: bool = False


class GitWorkflowService:
    """Orchestrates hands-first git actions, AI commit drafting, and async sync."""

    def __init__(
        self,
        explorer: ExplorerService,
        console: ConsoleService,
        bot_runner: BotRunner,
        code: CodeService | None = None,
        action_worker: ActionWorker | None = None,
    ) -> None:
        self._explorer = explorer
        self._console = console
        self._bot = bot_runner
        self.code = code
        self._action_worker = action_worker
        self._commit_msg_job_id: str | None = None

    @property
    def is_busy(self) -> bool:
        worker_busy = self._action_worker is not None and self._action_worker.busy
        return worker_busy or self._commit_msg_job_id is not None

    def set_code_service(self, code: CodeService | None) -> None:
        self.code = code

    def close(self) -> None:
        if self._action_worker is not None:
            self._action_worker.close()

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
                    err = bot_result.error or 'Could not draft commit message'
                    self._log(ConsoleEntryKind.ERROR, err)
                    feedbacks.append(GitFeedback(ok=False, notice=err, event=FeedbackEvent.ERROR))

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
            )
        if not result.success:
            err = result.error or f'Git {result.action} failed'
            self._log(ConsoleEntryKind.ERROR, err)
            return GitFeedback(ok=False, notice=err, event=FeedbackEvent.ERROR)

        if result.action == 'commit':
            changes.commit_message = ''
        if result.action in ('checkout', 'create_branch', 'stash_switch'):
            changes.pending_stash_switch_branch = None
            changes.branch_filter = ''
        if result.message:
            self._log(ConsoleEntryKind.SYSTEM, result.message)
        return GitFeedback(
            ok=True,
            notice=result.message or f'Git {result.action} complete',
            event=FeedbackEvent.COMPLETE,
            refresh_branch=result.action
            in (
                'checkout',
                'create_branch',
                'stash_switch',
                'fetch',
                'pull',
                'push',
                'commit',
                'undo_commit',
            ),
            refresh_changes=True,
            refresh_history=result.action
            in (
                'commit',
                'undo_commit',
                'pull',
                'push',
                'checkout',
                'create_branch',
                'stash_switch',
            ),
        )

    def stage_path(self, path: str) -> GitFeedback:
        try:
            code = self._require_code()
            code.stage(path)
        except GitOperationExternalError as err:
            self._log(ConsoleEntryKind.ERROR, str(err))
            return GitFeedback(ok=False, notice=str(err), event=FeedbackEvent.ERROR)
        self._explorer.explorer.git_changes.pending_discard_key = None
        return GitFeedback(
            ok=True, notice=f'Staged {path}', event=FeedbackEvent.SELECT, refresh_changes=True
        )

    def unstage_path(self, path: str) -> GitFeedback:
        try:
            code = self._require_code()
            code.unstage(path)
        except GitOperationExternalError as err:
            self._log(ConsoleEntryKind.ERROR, str(err))
            return GitFeedback(ok=False, notice=str(err), event=FeedbackEvent.ERROR)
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
        except GitOperationExternalError as err:
            self._log(ConsoleEntryKind.ERROR, str(err))
            return GitFeedback(ok=False, notice=str(err), event=FeedbackEvent.ERROR)
        self._explorer.explorer.git_changes.pending_discard_key = None
        self._log(ConsoleEntryKind.SYSTEM, 'Staged all changes')
        return GitFeedback(
            ok=True, notice='Staged all changes', event=FeedbackEvent.SELECT, refresh_changes=True
        )

    def unstage_all(self) -> GitFeedback:
        try:
            code = self._require_code()
            code.unstage_all()
        except GitOperationExternalError as err:
            self._log(ConsoleEntryKind.ERROR, str(err))
            return GitFeedback(ok=False, notice=str(err), event=FeedbackEvent.ERROR)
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
        changes.pending_discard_key = selected.key
        return GitFeedback(
            ok=True,
            notice=f'Press x again or click Discard to revert {selected.name}',
            event=FeedbackEvent.DEVIATION,
        )

    def cancel_discard(self) -> None:
        changes = self._explorer.explorer.git_changes
        changes.pending_discard_key = None
        changes.pending_discard_hunk = None

    def confirm_discard(self) -> GitFeedback:
        changes = self._explorer.explorer.git_changes
        if changes.pending_discard_hunk is not None:
            return self._apply_discard_hunk()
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
        except GitOperationExternalError as err:
            self._log(ConsoleEntryKind.ERROR, str(err))
            return GitFeedback(ok=False, notice=str(err), event=FeedbackEvent.ERROR)
        verb = 'Deleted untracked' if untracked else 'Discarded changes in'
        self._log(ConsoleEntryKind.SYSTEM, f'{verb} {path}')
        return GitFeedback(
            ok=True,
            notice=f'{verb} {path}',
            event=FeedbackEvent.CLOSE_OVERLAY,
            refresh_changes=True,
        )

    def toggle_stage_current_hunk(self) -> GitFeedback:
        hunk_info = self._explorer.build_current_hunk_patch()
        if hunk_info is None:
            return self.toggle_stage_selected()
        selected, patch = hunk_info
        is_staged = selected.scope == CHANGE_SCOPE_STAGED
        try:
            code = self._require_code()
            code.apply_patch(patch, cached=True, reverse=is_staged)
        except GitOperationExternalError as err:
            self._log(ConsoleEntryKind.ERROR, str(err))
            return GitFeedback(ok=False, notice=str(err), event=FeedbackEvent.ERROR)
        verb = 'Unstaged hunk in' if is_staged else 'Staged hunk in'
        return GitFeedback(
            ok=True,
            notice=f'{verb} {selected.name}',
            event=FeedbackEvent.SELECT,
            refresh_changes=True,
        )

    def arm_discard_current_hunk(self) -> GitFeedback:
        changes = self._explorer.explorer.git_changes
        hunk_info = self._explorer.build_current_hunk_patch()
        if hunk_info is None:
            return self.arm_discard_selected()
        selected, _patch = hunk_info
        if selected.scope == CHANGE_SCOPE_STAGED:
            return GitFeedback(
                ok=False, notice='Unstage hunk before discarding', event=FeedbackEvent.ERROR
            )
        if changes.pending_discard_hunk is not None:
            return self._apply_discard_hunk()
        changes.pending_discard_key = None
        changes.pending_discard_hunk = int(changes.diff_scroll_offset)
        return GitFeedback(
            ok=True,
            notice=f'Press x again or click Discard to revert hunk in {selected.name}',
            event=FeedbackEvent.DEVIATION,
        )

    def _apply_discard_hunk(self) -> GitFeedback:
        changes = self._explorer.explorer.git_changes
        changes.pending_discard_hunk = None
        hunk_info = self._explorer.build_current_hunk_patch()
        if hunk_info is None:
            return GitFeedback(ok=False)
        selected, patch = hunk_info
        try:
            code = self._require_code()
            code.apply_patch(patch, cached=False, reverse=True)
        except GitOperationExternalError as err:
            self._log(ConsoleEntryKind.ERROR, str(err))
            return GitFeedback(ok=False, notice=str(err), event=FeedbackEvent.ERROR)
        self._log(ConsoleEntryKind.SYSTEM, f'Discarded hunk in {selected.path}')
        return GitFeedback(
            ok=True,
            notice=f'Discarded hunk in {selected.name}',
            event=FeedbackEvent.CLOSE_OVERLAY,
            refresh_changes=True,
        )

    def resolve_conflict(self, path: str, strategy: str) -> GitFeedback:
        try:
            code = self._require_code()
            code.resolve_conflict(path, strategy)
        except GitOperationExternalError as err:
            self._log(ConsoleEntryKind.ERROR, str(err))
            return GitFeedback(ok=False, notice=str(err), event=FeedbackEvent.ERROR)
        self._log(ConsoleEntryKind.SYSTEM, f'Resolved conflict ({strategy}) for {path}')
        return GitFeedback(
            ok=True,
            notice=f'Resolved {path} ({strategy})',
            event=FeedbackEvent.COMPLETE,
            refresh_changes=True,
        )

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
        except GitOperationExternalError as err:
            return GitFeedback(ok=False, notice=str(err), event=FeedbackEvent.ERROR)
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
        self, message: str | None = None, *, stage_all_if_empty: bool = True, amend: bool = False
    ) -> GitFeedback:
        changes = self._explorer.explorer.git_changes
        text = (message if message is not None else changes.commit_message).strip()
        if not text:
            return GitFeedback(
                ok=False,
                notice='Enter a commit message (or press g for AI draft)',
                event=FeedbackEvent.ERROR,
            )
        try:
            code = self._require_code()
        except GitOperationExternalError as err:
            return GitFeedback(ok=False, notice=str(err), event=FeedbackEvent.ERROR)
        auto_stage = stage_all_if_empty and not amend and not changes.has_staged_changes

        def _work() -> GitActionResult:
            if auto_stage:
                code.stage_all()
            summary = code.commit(text, amend=amend)
            return GitActionResult(action='commit', success=True, message=summary)

        return self._run_action('commit', 'Committing', _work)

    def undo_last_commit(self) -> GitFeedback:
        try:
            code = self._require_code()
        except GitOperationExternalError as err:
            return GitFeedback(ok=False, notice=str(err), event=FeedbackEvent.ERROR)

        def _work() -> GitActionResult:
            code.undo_last_commit()
            return GitActionResult(
                action='undo_commit',
                success=True,
                message='Undid last commit (changes kept staged)',
            )

        return self._run_action('undo_commit', 'Undoing commit', _work)

    def checkout_branch(self, name: str, *, stash_first: bool = False) -> GitFeedback:
        try:
            code = self._require_code()
        except GitOperationExternalError as err:
            return GitFeedback(ok=False, notice=str(err), event=FeedbackEvent.ERROR)
        target = name.strip()
        action_name = 'stash_switch' if stash_first else 'checkout'

        def _work() -> GitActionResult:
            if stash_first:
                code.stash(f'dandy: before switch to {target}')
            try:
                code.checkout_branch(target)
            except GitOperationExternalError as err:
                if not stash_first and _is_dirty_checkout_error(str(err)):
                    return GitActionResult(
                        action=action_name, success=False, error=str(err), needs_stash_branch=target
                    )
                raise
            return GitActionResult(
                action=action_name, success=True, message=f'Switched to branch {target}'
            )

        return self._run_action(action_name, f'Switching to {target}', _work)

    def create_branch(self, name: str) -> GitFeedback:
        try:
            code = self._require_code()
        except GitOperationExternalError as err:
            return GitFeedback(ok=False, notice=str(err), event=FeedbackEvent.ERROR)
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

    def create_spec_branch(self, spec_title: str) -> GitFeedback:
        return self.create_branch(slugify_branch_name(spec_title))

    def fetch(self) -> GitFeedback:
        try:
            code = self._require_code()
        except GitOperationExternalError as err:
            return GitFeedback(ok=False, notice=str(err), event=FeedbackEvent.ERROR)

        def _work() -> GitActionResult:
            return GitActionResult(action='fetch', success=True, message=code.fetch())

        return self._run_action('fetch', 'Fetching', _work)

    def pull(self) -> GitFeedback:
        try:
            code = self._require_code()
        except GitOperationExternalError as err:
            return GitFeedback(ok=False, notice=str(err), event=FeedbackEvent.ERROR)

        def _work() -> GitActionResult:
            return GitActionResult(action='pull', success=True, message=code.pull())

        return self._run_action('pull', 'Pulling', _work)

    def push(self) -> GitFeedback:
        try:
            code = self._require_code()
        except GitOperationExternalError as err:
            return GitFeedback(ok=False, notice=str(err), event=FeedbackEvent.ERROR)

        def _work() -> GitActionResult:
            return GitActionResult(action='push', success=True, message=code.push())

        return self._run_action('push', 'Pushing', _work)

    def stash(self, message: str = '') -> GitFeedback:
        try:
            code = self._require_code()
        except GitOperationExternalError as err:
            return GitFeedback(ok=False, notice=str(err), event=FeedbackEvent.ERROR)

        def _work() -> GitActionResult:
            return GitActionResult(action='stash', success=True, message=code.stash(message))

        return self._run_action('stash', 'Stashing', _work)

    def stash_pop(self) -> GitFeedback:
        try:
            code = self._require_code()
        except GitOperationExternalError as err:
            return GitFeedback(ok=False, notice=str(err), event=FeedbackEvent.ERROR)

        def _work() -> GitActionResult:
            return GitActionResult(action='stash_pop', success=True, message=code.stash_pop())

        return self._run_action('stash_pop', 'Popping stash', _work)
