from typing import Protocol

from dandy_ide.domain.markdown import MarkdownBlock, parse_markdown


class MessageBlockSource(Protocol):
    def get_or_parse(self, message_id: str, content: str) -> list[MarkdownBlock]: ...

    def clear(self) -> None: ...


class InlineParseMessageBlocks:
    def get_or_parse(self, _message_id: str, content: str) -> list[MarkdownBlock]:
        return list(parse_markdown(content))

    def clear(self) -> None:
        return None
