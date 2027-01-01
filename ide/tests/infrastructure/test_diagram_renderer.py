import pygame

from dandy_ide.domain.discover.links import IdeLink
from dandy_ide.domain.markdown import parse_markdown
from dandy_ide.domain.theme import DEFAULT_THEME, Theme
from dandy_ide.infrastructure.fonts import load_font
from dandy_ide.infrastructure.workspace_renderer.markdown.markdown import (
    MeasuredCode,
    MeasuredDiagram,
    draw_markdown,
    measure_markdown,
)
from dandy_ide.infrastructure.workspace_renderer.widgets import Painter


def _make_painter(theme: Theme = DEFAULT_THEME) -> Painter:
    pygame.init()
    surface = pygame.Surface((820, 640))
    font = load_font(14, 1.0)
    small_font = load_font(12, 1.0)
    return Painter(surface, font, small_font, scale=1.0, theme=theme)


def test_markdown_measures_and_renders_mermaid_flowchart_and_sequence_diagrams():
    markdown_text = """
Here is the pipeline:

```mermaid
flowchart LR
    In([Prompt]) --> Check{Cached?}
    Check -->|Yes| Hit[(Cache)]
    Check -->|No| Llm[LLM Request]
    click Llm "ide://file/core/dandy/connector.py#L12"
```

And the sequence trace:

```mermaid
sequenceDiagram
    participant UI
    participant Worker
    UI->>+Worker: Dispatch job
    Worker-->>-UI: Stream result
```
"""
    painter = _make_painter(DEFAULT_THEME)
    try:
        blocks = parse_markdown(markdown_text)
        measured = measure_markdown(painter, blocks, 680)
        diagram_blocks = [block for block in measured.blocks if isinstance(block, MeasuredDiagram)]
        assert len(diagram_blocks) == 2
        assert diagram_blocks[0].laid_out is not None
        assert diagram_blocks[1].laid_out is not None
        assert not diagram_blocks[0].show_source

        links: list[tuple[IdeLink, pygame.Rect]] = []
        toggles: list[tuple[str, pygame.Rect]] = []
        clip = pygame.Rect(0, 0, 820, 640)
        painter.surface.fill(painter.theme.background)
        draw_markdown(
            painter,
            measured,
            20,
            20,
            680,
            clip,
            link_buttons=links,
            diagram_toggle_buttons=toggles,
            copy_scope='discover',
        )
        assert len(toggles) == 2
        assert any(
            link.target == 'core/dandy/connector.py' and link.line == 12 for link, _ in links
        )
        assert len(painter._diagram_surface_cache) == 2
    finally:
        pygame.quit()


def test_markdown_source_toggle_and_unsupported_mermaid_fallback():
    markdown_text = """
```mermaid
flowchart TD
    A[Start] --> B[End]
```

```mermaid
classDiagram
    Animal <|-- Duck
```
"""
    painter = _make_painter(Theme(mode='light'))
    try:
        blocks = parse_markdown(markdown_text)
        measured_visual = measure_markdown(painter, blocks, 620)
        assert isinstance(measured_visual.blocks[0], MeasuredDiagram)
        assert isinstance(measured_visual.blocks[1], MeasuredCode)

        diagram_key = measured_visual.blocks[0].diagram_key
        measured_source = measure_markdown(painter, blocks, 620, diagram_source_keys={diagram_key})
        assert isinstance(measured_source.blocks[0], MeasuredDiagram)
        assert measured_source.blocks[0].show_source is True
        assert measured_source.blocks[0].laid_out is None

        toggles: list[tuple[str, pygame.Rect]] = []
        draw_markdown(
            painter,
            measured_source,
            16,
            16,
            620,
            pygame.Rect(0, 0, 820, 640),
            diagram_toggle_buttons=toggles,
            copy_scope='discover',
        )
        assert len(toggles) == 1
        assert toggles[0][0] == diagram_key
    finally:
        pygame.quit()
