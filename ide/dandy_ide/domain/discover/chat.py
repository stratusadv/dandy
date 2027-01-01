import time
import uuid
from dataclasses import dataclass, field

from dandy_ide.domain.animation import SMOOTH_SCROLL_SPEED, smooth_approach
from dandy_ide.domain.discover.links import IdeLink, deduplicate_ide_links, parse_ide_links
from dandy_ide.domain.exceptions import EntityNotFoundUsageError
from dandy_ide.domain.serialization import JsonObject

AUTO_ARCHIVE_CHAT_LIMIT = 20
DEFAULT_DISCOVER_SIDEBAR_WIDTH = 240
MIN_DISCOVER_SIDEBAR_WIDTH = 150
MAX_DISCOVER_SIDEBAR_WIDTH = 440


@dataclass(frozen=True)
class DiscoverMessage:
    role: str
    content: str
    timestamp: float = 0.0
    links: tuple[IdeLink, ...] = ()
    image_paths: tuple[str, ...] = ()
    file_paths: tuple[str, ...] = ()

    def to_dict(self) -> JsonObject:
        payload: JsonObject = {
            'role': self.role,
            'content': self.content,
            'timestamp': self.timestamp,
            'links': [link.to_dict() for link in self.links],
        }
        if self.image_paths:
            payload['image_paths'] = list(self.image_paths)
        if self.file_paths:
            payload['file_paths'] = list(self.file_paths)
        return payload

    @classmethod
    def from_dict(cls, data: JsonObject) -> 'DiscoverMessage':
        role = str(data.get('role') or 'assistant')
        if role not in ('user', 'assistant'):
            role = 'assistant'
        content = str(data.get('content') or '')
        raw_timestamp = data.get('timestamp')
        timestamp = float(raw_timestamp) if isinstance(raw_timestamp, (int, float)) else 0.0
        raw_links = data.get('links')
        links: list[IdeLink] = []
        if isinstance(raw_links, list):
            for entry in raw_links:
                if isinstance(entry, dict):
                    parsed = IdeLink.from_dict(entry)
                    if parsed is not None:
                        links.append(parsed)
        if not links and role == 'assistant':
            links = list(parse_ide_links(content))
        raw_images = data.get('image_paths')
        image_paths = tuple(
            str(item).strip()
            for item in (raw_images if isinstance(raw_images, list) else [])
            if isinstance(item, str) and item.strip()
        )
        raw_files = data.get('file_paths')
        file_paths = tuple(
            str(item).strip()
            for item in (raw_files if isinstance(raw_files, list) else [])
            if isinstance(item, str) and item.strip()
        )
        return cls(
            role=role,
            content=content,
            timestamp=timestamp,
            links=deduplicate_ide_links(links),
            image_paths=image_paths,
            file_paths=file_paths,
        )


@dataclass
class DiscoverChat:
    id: str
    title: str = 'New Chat'
    messages: list[DiscoverMessage] = field(default_factory=list)
    updated_at: float = 0.0
    running: bool = False
    thinking_elapsed: float = 0.0
    has_new_output: bool = False
    archived: bool = False
    scroll_offset: float = 0.0
    target_scroll_offset: float = 0.0
    follow_tail: bool = True

    @property
    def is_scroll_animating(self) -> bool:
        return not self.follow_tail and abs(self.target_scroll_offset - self.scroll_offset) >= 0.25

    def scroll_by(self, delta_px: float, *, max_scroll: float, animated: bool = True) -> float:
        limit = max(0.0, float(max_scroll))
        if self.follow_tail:
            self.scroll_offset = limit
            self.target_scroll_offset = limit
        else:
            self.scroll_offset = max(0.0, min(limit, self.scroll_offset))
            self.target_scroll_offset = max(0.0, min(limit, self.target_scroll_offset))
        target = max(0.0, min(limit, self.target_scroll_offset + float(delta_px)))
        self.target_scroll_offset = target
        if not animated:
            self.scroll_offset = target
        if delta_px < 0.0:
            self.follow_tail = False
        elif target >= limit - 2.0:
            self.follow_tail = True
            self.scroll_offset = limit
            self.target_scroll_offset = limit
        return self.scroll_offset

    def jump_to_scroll(self, offset: float, *, max_scroll: float) -> float:
        limit = max(0.0, float(max_scroll))
        clamped = max(0.0, min(limit, float(offset)))
        self.scroll_offset = clamped
        self.target_scroll_offset = clamped
        self.follow_tail = clamped >= limit - 2.0
        return clamped

    def tick_scroll(self, dt: float, *, animated: bool = True) -> None:
        if self.follow_tail:
            self.target_scroll_offset = self.scroll_offset
            return
        if not animated:
            self.scroll_offset = self.target_scroll_offset
            return
        if abs(self.target_scroll_offset - self.scroll_offset) < 0.25:
            self.scroll_offset = self.target_scroll_offset
            return
        self.scroll_offset = smooth_approach(
            self.scroll_offset, self.target_scroll_offset, dt, speed=SMOOTH_SCROLL_SPEED
        )
        if abs(self.target_scroll_offset - self.scroll_offset) < 0.25:
            self.scroll_offset = self.target_scroll_offset

    @classmethod
    def create(cls, title: str = 'New Chat', *, now: float | None = None) -> 'DiscoverChat':
        timestamp = time.time() if now is None else now
        return cls(
            id=uuid.uuid4().hex[:12], title=title.strip() or 'New Chat', updated_at=timestamp
        )

    def add_user_message(
        self,
        content: str,
        *,
        image_paths: tuple[str, ...] = (),
        file_paths: tuple[str, ...] = (),
        now: float | None = None,
    ) -> DiscoverMessage:
        cleaned = content.strip()
        cleaned_images = tuple(path.strip() for path in image_paths if path.strip())
        cleaned_files = tuple(path.strip() for path in file_paths if path.strip())
        timestamp = time.time() if now is None else now
        message = DiscoverMessage(
            role='user',
            content=cleaned,
            timestamp=timestamp,
            image_paths=cleaned_images,
            file_paths=cleaned_files,
        )
        self.messages.append(message)
        self.updated_at = timestamp
        self.has_new_output = False
        self.follow_tail = True
        if self.title == 'New Chat':
            if cleaned:
                first_line = cleaned.splitlines()[0].strip()
                self.title = first_line[:48] + ('…' if len(first_line) > 48 else '')
            elif cleaned_images:
                self.title = 'Image attachment'
            elif cleaned_files:
                self.title = 'File attachment'
        return message

    def add_assistant_message(
        self,
        content: str,
        *,
        links: tuple[IdeLink, ...] = (),
        mark_unread: bool = True,
        now: float | None = None,
    ) -> DiscoverMessage:
        cleaned = content.strip()
        timestamp = time.time() if now is None else now
        resolved_links = links or parse_ide_links(cleaned)
        message = DiscoverMessage(
            role='assistant', content=cleaned, timestamp=timestamp, links=resolved_links
        )
        self.messages.append(message)
        self.running = False
        self.thinking_elapsed = 0.0
        if mark_unread:
            self.has_new_output = True
        return message

    def mark_read(self) -> None:
        self.has_new_output = False

    def set_title(self, title: str) -> bool:
        cleaned = ' '.join(title.split()).strip(' "\'`.,:;!?')
        if not cleaned:
            return False
        words = cleaned.split()
        if len(words) > 12:
            cleaned = ' '.join(words[:10])
        if len(cleaned) > 84:
            cleaned = cleaned[:83].rstrip() + '…'
        if cleaned == self.title:
            return False
        self.title = cleaned
        return True

    def to_dict(self) -> JsonObject:
        return {
            'id': self.id,
            'title': self.title,
            'messages': [message.to_dict() for message in self.messages],
            'updated_at': self.updated_at,
            'has_new_output': self.has_new_output,
            'archived': self.archived,
        }

    @classmethod
    def from_dict(cls, data: JsonObject) -> 'DiscoverChat':
        raw_messages = data.get('messages')
        messages = [
            DiscoverMessage.from_dict(item)
            for item in (raw_messages if isinstance(raw_messages, list) else [])
            if isinstance(item, dict)
        ]
        raw_updated = data.get('updated_at')
        updated_at = float(raw_updated) if isinstance(raw_updated, (int, float)) else 0.0
        return cls(
            id=str(data.get('id') or uuid.uuid4().hex[:12]),
            title=str(data.get('title') or 'New Chat'),
            messages=messages,
            updated_at=updated_at,
            running=False,
            has_new_output=bool(data.get('has_new_output', False)),
            archived=bool(data.get('archived', False)),
        )


class DiscoverLibrary:
    def __init__(
        self,
        chats: list[DiscoverChat] | None = None,
        selected_chat_id: str | None = None,
        sidebar_width: int = DEFAULT_DISCOVER_SIDEBAR_WIDTH,
        auto_archive_limit: int = AUTO_ARCHIVE_CHAT_LIMIT,
    ) -> None:
        self.chats: list[DiscoverChat] = list(chats or [])
        self.selected_chat_id: str | None = selected_chat_id
        self.search_query: str = ''
        self.sidebar_width: int = self._clamp_width(sidebar_width)
        self.sidebar_scroll: int = 0
        self.focus_area: str = 'sidebar'
        self.diagram_source_keys: set[str] = set()
        self.pending_images: list[str] = []
        self.pending_files: list[str] = []
        self.auto_archive_limit: int = max(1, auto_archive_limit)
        self.enforce_auto_archive()
        if self.selected_chat_id is None and self.active_chats:
            self.selected_chat_id = self.active_chats[0].id
        elif self.selected_chat_id and not any(
            chat.id == self.selected_chat_id for chat in self.chats
        ):
            self.selected_chat_id = self.active_chats[0].id if self.active_chats else None

    @staticmethod
    def _clamp_width(width: int) -> int:
        return max(MIN_DISCOVER_SIDEBAR_WIDTH, min(int(width), MAX_DISCOVER_SIDEBAR_WIDTH))

    def set_sidebar_width(self, width: int) -> int:
        self.sidebar_width = self._clamp_width(width)
        return self.sidebar_width

    def toggle_diagram_source(self, diagram_key: str) -> bool:
        if diagram_key in self.diagram_source_keys:
            self.diagram_source_keys.remove(diagram_key)
            return False
        self.diagram_source_keys.add(diagram_key)
        return True

    def add_pending_image(self, image_path: str) -> bool:
        cleaned = image_path.strip()
        if not cleaned or cleaned in self.pending_images:
            return False
        self.pending_images.append(cleaned)
        return True

    def remove_pending_image(self, index: int) -> str | None:
        if 0 <= index < len(self.pending_images):
            return self.pending_images.pop(index)
        return None

    def clear_pending_images(self) -> tuple[str, ...]:
        items = tuple(self.pending_images)
        self.pending_images.clear()
        return items

    def add_pending_file(self, file_path: str) -> bool:
        cleaned = file_path.strip()
        if not cleaned or cleaned in self.pending_files:
            return False
        self.pending_files.append(cleaned)
        return True

    def remove_pending_file(self, index: int) -> str | None:
        if 0 <= index < len(self.pending_files):
            return self.pending_files.pop(index)
        return None

    def clear_pending_files(self) -> tuple[str, ...]:
        items = tuple(self.pending_files)
        self.pending_files.clear()
        return items

    def _ordered(self, items: list[DiscoverChat]) -> list[DiscoverChat]:
        return sorted(items, key=lambda chat: chat.updated_at, reverse=True)

    @property
    def active_chats(self) -> list[DiscoverChat]:
        return self._ordered([chat for chat in self.chats if not chat.archived])

    @property
    def archived_chats(self) -> list[DiscoverChat]:
        return self._ordered([chat for chat in self.chats if chat.archived])

    @property
    def archived_chat_count(self) -> int:
        return sum(1 for chat in self.chats if chat.archived)

    @property
    def running_chat_count(self) -> int:
        return sum(1 for chat in self.chats if chat.running)

    @property
    def unread_chat_count(self) -> int:
        return sum(1 for chat in self.chats if not chat.archived and chat.has_new_output)

    def visible_chats(self, include_archived: bool = False) -> list[DiscoverChat]:
        ordered = self.active_chats + self.archived_chats if include_archived else self.active_chats
        needle = self.search_query.strip().lower()
        if not needle:
            return ordered
        return [
            chat
            for chat in ordered
            if needle in chat.title.lower()
            or any(needle in message.content.lower() for message in chat.messages)
        ]

    @property
    def selected_chat(self) -> DiscoverChat | None:
        if self.selected_chat_id is not None:
            for chat in self.chats:
                if chat.id == self.selected_chat_id:
                    return chat
        active = self.active_chats
        return active[0] if active else None

    def find_chat(self, chat_id: str) -> DiscoverChat:
        for chat in self.chats:
            if chat.id == chat_id:
                return chat
        error_message = f'discover chat not found: {chat_id}'
        raise EntityNotFoundUsageError(error_message)

    def create_chat(self, title: str = 'New Chat', *, now: float | None = None) -> DiscoverChat:
        chat = DiscoverChat.create(title=title, now=now)
        self.chats.append(chat)
        self.selected_chat_id = chat.id
        self.enforce_auto_archive()
        return chat

    def select_chat(self, chat_id: str) -> DiscoverChat:
        chat = self.find_chat(chat_id)
        self.selected_chat_id = chat.id
        chat.mark_read()
        return chat

    def set_chat_archived(self, chat_id: str, archived: bool) -> DiscoverChat:
        chat = self.find_chat(chat_id)
        chat.archived = archived
        if not archived:
            self.enforce_auto_archive()
        return chat

    def enforce_auto_archive(self) -> int:
        active = self.active_chats
        archived_now = 0
        if len(active) > self.auto_archive_limit:
            for stale_chat in active[self.auto_archive_limit :]:
                if not stale_chat.running:
                    stale_chat.archived = True
                    archived_now += 1
        return archived_now

    @property
    def is_animating(self) -> bool:
        return any(chat.is_scroll_animating for chat in self.chats)

    def tick(self, dt: float, *, animated: bool = True) -> None:
        step = max(0.0, dt)
        if step <= 0.0:
            return
        for chat in self.chats:
            if chat.running:
                chat.thinking_elapsed += step
            elif chat.thinking_elapsed != 0.0:
                chat.thinking_elapsed = 0.0
            chat.tick_scroll(step, animated=animated)

    def reconcile_selection(
        self, include_archived: bool, *, preferred_index: int | None = None
    ) -> None:
        visible = self.visible_chats(include_archived=include_archived)
        if not visible:
            self.selected_chat_id = None
            self.sidebar_scroll = 0
            return
        self.sidebar_scroll = max(0, min(self.sidebar_scroll, len(visible) - 1))
        if self.selected_chat_id is not None and any(
            chat.id == self.selected_chat_id for chat in visible
        ):
            return
        if preferred_index is not None:
            target_index = max(0, min(preferred_index, len(visible) - 1))
            self.selected_chat_id = visible[target_index].id
            return
        self.selected_chat_id = visible[0].id

    def to_dict(self) -> JsonObject:
        return {
            'chats': [chat.to_dict() for chat in self.chats],
            'selected_chat_id': self.selected_chat_id,
            'sidebar_width': self.sidebar_width,
        }

    @classmethod
    def from_dict(cls, data: JsonObject) -> 'DiscoverLibrary':
        raw_chats = data.get('chats')
        chats = [
            DiscoverChat.from_dict(item)
            for item in (raw_chats if isinstance(raw_chats, list) else [])
            if isinstance(item, dict)
        ]
        selected_chat_id = data.get('selected_chat_id')
        raw_width = data.get('sidebar_width')
        return cls(
            chats=chats,
            selected_chat_id=(str(selected_chat_id) if isinstance(selected_chat_id, str) else None),
            sidebar_width=(
                int(raw_width) if isinstance(raw_width, int) else DEFAULT_DISCOVER_SIDEBAR_WIDTH
            ),
        )
