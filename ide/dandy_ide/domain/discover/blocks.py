from collections.abc import Sequence

from dandy_ide.domain.diagram import FlowchartDiagram, parse_mermaid
from dandy_ide.domain.discover.chat import DiscoverChat
from dandy_ide.domain.highlight import DEFAULT_LANGUAGE
from dandy_ide.domain.markdown import CodeBlock, MarkdownBlock, QuoteBlock, parse_markdown
from dandy_ide.domain.workspace import InspectableBlock


def _collect_code_blocks(blocks: Sequence[MarkdownBlock], output: list[InspectableBlock]) -> None:
    for block in blocks:
        if isinstance(block, CodeBlock):
            raw_source = '\n'.join(block.lines)
            if not raw_source.strip():
                continue
            if block.display_language.strip().lower() == 'mermaid':
                parsed = parse_mermaid(raw_source)
                if parsed is not None:
                    title = (
                        f'Flowchart · {parsed.direction}'
                        if isinstance(parsed, FlowchartDiagram)
                        else 'Sequence'
                    )
                    output.append(
                        InspectableBlock(
                            source=raw_source, title=title, language='plain', is_diagram=True
                        )
                    )
                    continue
            label = block.display_language or (
                block.language if block.language != DEFAULT_LANGUAGE else 'text'
            )
            output.append(
                InspectableBlock(
                    source=raw_source, title=label, language=block.language, is_diagram=False
                )
            )
        elif isinstance(block, QuoteBlock):
            _collect_code_blocks(block.blocks, output)


def extract_chat_blocks(chat: DiscoverChat | None) -> tuple[InspectableBlock, ...]:
    if chat is None:
        return ()
    collected: list[InspectableBlock] = []
    for message in chat.messages:
        if not message.content:
            continue
        _collect_code_blocks(parse_markdown(message.content), collected)
    return tuple(reversed(collected))
