from dataclasses import dataclass
from typing import Any

from dandy_ide.domain.agent import DiscoverWorkspaceAction, GeneratedPlanDraft, GeneratedSpecDraft
from dandy_ide.domain.console import (
    AgentConsole,
    ConsoleEntry,
    ConsoleEntryKind,
    console_entry_from_beat,
    current_timestamp,
)
from dandy_ide.domain.discover import (
    DiscoverChat,
    DiscoverLibrary,
    DiscoverMessage,
    IdeLink,
    parse_ide_links,
)
from dandy_ide.domain.exceptions import EntityNotFoundUsageError
from dandy_ide.domain.repositories import BotRunner


@dataclass(frozen=True)
class DiscoverReplyOutcome:
    chat_id: str
    specs: tuple[GeneratedSpecDraft, ...] = ()
    plans: tuple[GeneratedPlanDraft, ...] = ()
    actions: tuple[DiscoverWorkspaceAction, ...] = ()
    success: bool = True
    chat_title: str = ''
    reply_preview: str = ''


class DiscoverService:
    def __init__(
        self,
        bot_runner: BotRunner,
        library: DiscoverLibrary | None = None,
        console: AgentConsole | None = None,
    ) -> None:
        self._bot = bot_runner
        self.library = library if library is not None else DiscoverLibrary()
        self._console = console
        self._pending_jobs: dict[str, str] = {}
        self._pending_title_jobs: dict[str, str] = {}

    def set_bot_runner(self, bot_runner: BotRunner) -> None:
        self._bot = bot_runner

    @property
    def active_worker_count(self) -> int:
        return len(self._pending_jobs) + len(self._pending_title_jobs)

    @property
    def is_running(self) -> bool:
        return bool(self._pending_jobs)

    def reset(self) -> None:
        self._pending_jobs.clear()
        self._pending_title_jobs.clear()
        self.library = DiscoverLibrary()

    def create_chat(self, title: str = 'New Chat') -> DiscoverChat:
        return self.library.create_chat(title=title)

    def select_chat(self, chat_id: str) -> DiscoverChat:
        return self.library.select_chat(chat_id)

    def set_search(self, query: str) -> None:
        self.library.search_query = query
        self.library.sidebar_scroll = 0

    def clear_search(self) -> None:
        self.set_search('')

    def set_sidebar_width(self, width: int) -> int:
        return self.library.set_sidebar_width(width)

    def set_focus_area(self, area: str) -> str:
        if area in ('sidebar', 'chat'):
            self.library.focus_area = area
        return self.library.focus_area

    def toggle_focus_area(self) -> str:
        next_area = 'chat' if self.library.focus_area == 'sidebar' else 'sidebar'
        return self.set_focus_area(next_area)

    def toggle_diagram_source(self, diagram_key: str) -> bool:
        return self.library.toggle_diagram_source(diagram_key)

    def send_message(
        self,
        text: str,
        context: str,
        project_root: str,
        *,
        chat_id: str | None = None,
        # Dynamic seam: ide_snapshot is a JSON-serializable state snapshot dict.
        ide_snapshot: dict[str, Any] | None = None,
    ) -> DiscoverMessage | None:
        cleaned = text.strip()
        if not cleaned:
            return None
        if chat_id is not None:
            chat = self.library.find_chat(chat_id)
        else:
            chat = self.library.selected_chat
            if chat is None or chat.archived:
                chat = self.library.create_chat()
        if chat.archived:
            chat.archived = False
        history = [(msg.role, msg.content) for msg in chat.messages[-12:]]
        message = chat.add_user_message(cleaned)
        self.library.selected_chat_id = chat.id
        self.library.enforce_auto_archive()

        job_id = self._bot.start_discover_reply(
            cleaned, history, context, project_root, chat_id=chat.id, ide_snapshot=ide_snapshot
        )
        chat.running = True
        chat.thinking_elapsed = 0.0
        self._pending_jobs[job_id] = chat.id
        if self._console is not None:
            self._console.append(
                ConsoleEntry(
                    timestamp=current_timestamp(),
                    kind=ConsoleEntryKind.BOT,
                    source='Discover',
                    message=f"Chat '{chat.title}': {cleaned[:80]}",
                )
            )
        return message

    def attach_links(self, chat_id: str, extra_links: list[IdeLink]) -> None:
        if not extra_links:
            return
        try:
            chat = self.library.find_chat(chat_id)
        except EntityNotFoundUsageError:
            return
        if not chat.messages:
            return
        last = chat.messages[-1]
        if last.role != 'assistant':
            return
        seen = {(link.kind, link.target) for link in last.links}
        merged = list(last.links)
        for link in extra_links:
            key = (link.kind, link.target)
            if key not in seen:
                seen.add(key)
                merged.append(link)
        chat.messages[-1] = DiscoverMessage(
            role=last.role, content=last.content, timestamp=last.timestamp, links=tuple(merged)
        )

    def poll(self, *, active_panel: str) -> list[DiscoverReplyOutcome]:
        if self._console is not None:
            for beat in self._bot.drain_activity(channel='discover'):
                self._console.append(console_entry_from_beat(beat, session_key='discover'))
        completed: list[DiscoverReplyOutcome] = []
        for job_id, chat_id in list(self._pending_jobs.items()):
            result = self._bot.poll(job_id)
            if result is None:
                continue
            del self._pending_jobs[job_id]
            try:
                chat = self.library.find_chat(chat_id)
            except EntityNotFoundUsageError:
                continue
            reply = (
                result.reply
                if result.success and result.reply
                else (
                    'Updated requested workspace items.'
                    if result.success and (result.specs or result.plans or result.actions)
                    else (result.error or 'No reply available.')
                )
            )
            is_viewing = active_panel == 'discover' and self.library.selected_chat_id == chat.id
            chat.add_assistant_message(
                reply, links=parse_ide_links(reply), mark_unread=not is_viewing
            )
            if result.success:
                self._start_title_job(chat, reply)
            reply_first_line = (reply.strip().splitlines() or ['Reply ready'])[0]
            completed.append(
                DiscoverReplyOutcome(
                    chat_id=chat.id,
                    specs=result.specs if result.success else (),
                    plans=result.plans if result.success else (),
                    actions=result.actions if result.success else (),
                    success=result.success,
                    chat_title=chat.title,
                    reply_preview=reply_first_line[:140],
                )
            )
            if self._console is not None:
                self._console.append(
                    ConsoleEntry(
                        timestamp=current_timestamp(),
                        kind=(ConsoleEntryKind.BOT if result.success else ConsoleEntryKind.ERROR),
                        source='Discover',
                        message=(
                            f"Replied in '{chat.title}'"
                            if result.success
                            else f"Error in '{chat.title}': {reply[:80]}"
                        ),
                    )
                )
        return completed

    def _start_title_job(self, chat: DiscoverChat, assistant_reply: str) -> None:
        latest_user = next(
            (message.content for message in reversed(chat.messages[:-1]) if message.role == 'user'),
            '',
        )
        if not latest_user:
            return
        for existing_job_id, existing_chat_id in list(self._pending_title_jobs.items()):
            if existing_chat_id == chat.id:
                del self._pending_title_jobs[existing_job_id]
        try:
            job_id = self._bot.start_discover_title(latest_user, assistant_reply, chat.title)
        except Exception:
            # Declared best-effort boundary (verified-live): chat title summarization must never disrupt replies.
            return
        if job_id is not None:
            self._pending_title_jobs[job_id] = chat.id

    def poll_titles(self) -> list[str]:
        updated_chat_ids: list[str] = []
        for job_id, chat_id in list(self._pending_title_jobs.items()):
            result = self._bot.poll(job_id)
            if result is None:
                continue
            del self._pending_title_jobs[job_id]
            if not result.success or not result.reply:
                continue
            try:
                chat = self.library.find_chat(chat_id)
            except EntityNotFoundUsageError:
                continue
            if chat.set_title(result.reply):
                updated_chat_ids.append(chat.id)
        return updated_chat_ids

    def tick(self, dt: float, *, animated: bool = True) -> None:
        self.library.tick(dt, animated=animated)
