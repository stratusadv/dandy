import hashlib

from dandy_ide.domain.markdown import MarkdownBlock, parse_markdown


class BlockCache:
    def __init__(self) -> None:
        self._entries: dict[str, tuple[str, list[MarkdownBlock]]] = {}

    def get_or_parse(self, message_id: str, content: str) -> list[MarkdownBlock]:
        content_hash = hashlib.sha256(content.encode('utf-8')).hexdigest()
        cached = self._entries.get(message_id)
        if cached is not None and cached[0] == content_hash:
            return cached[1]
        blocks = list(parse_markdown(content))
        self._entries[message_id] = (content_hash, blocks)
        return blocks

    def clear(self) -> None:
        self._entries.clear()
