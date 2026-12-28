import os
from pathlib import Path

import pygame
import pytest

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.explorer import (
    MARKDOWN_VIEW_READ,
    MARKDOWN_VIEW_SOURCE,
    extract_markdown_outline,
    file_icon_kind,
    is_markdown_path,
    toggle_checkbox_at_line,
)
from dandy_ide.domain.highlight.languages import language_for_path
from dandy_ide.domain.highlight.tokens import COMMENT, DEFINITION, KEYWORD, NUMBER, STRING, tokenize
from dandy_ide.domain.markdown import HeadingBlock, ListBlock, ParagraphBlock, parse_markdown
from dandy_ide.domain.workspace import SystemStats
from dandy_ide.infrastructure.clipboard import MemoryClipboard
from dandy_ide.infrastructure.file_repository import FileDocumentRepository
from dandy_ide.infrastructure.file_tree import DiskFileTreeRepository
from dandy_ide.presentation.workspace_app import WorkspaceApp
from tests.fakes import StubAgentRunner, StubBotRunner


class _FakeStats:
    def read(self) -> SystemStats:
        return SystemStats(processor_percent=12.0, memory=28.0)


@pytest.fixture
def md_fixture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv('SDL_VIDEODRIVER', 'dummy')
    monkeypatch.setenv('SDL_AUDIODRIVER', 'dummy')
    os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
    os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

    repo = tmp_path / 'repo'
    repo.mkdir()
    (repo / 'notes.md').write_text(
        '# Architecture Guide\n'
        '\n'
        'Welcome to the **Dandy IDE** Markdown reader. See [Other Doc](./other.md).\n'
        '\n'
        '## Checklist\n'
        '\n'
        '- [ ] Wire smooth reader\n'
        '- [x] Add native Mermaid diagrams\n'
        '\n'
        '## Flow\n'
        '\n'
        '```mermaid\n'
        'flowchart LR\n'
        '  Read --> Edit --> Save\n'
        '```\n',
        encoding='utf-8',
    )
    (repo / 'other.md').write_text('# Other Doc\n\nLinked target.\n', encoding='utf-8')

    service = IdeService(
        project_root=str(repo),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        stats_repository=_FakeStats(),
        agent_runner=StubAgentRunner(),
        bot_runner=StubBotRunner(),
    )
    clipboard = MemoryClipboard()
    app = WorkspaceApp(fps=0, service=service, size=(1280, 760), clipboard=clipboard)
    app.run_frame(0.016)
    try:
        yield app, service, clipboard, repo
    finally:
        pygame.quit()


def test_markdown_ast_line_spans_and_outline() -> None:
    sample = (
        '# Title\n'
        '\n'
        'First paragraph\n'
        'continues here.\n'
        '\n'
        '## Tasks\n'
        '\n'
        '- [ ] Alpha\n'
        '- [x] Beta\n'
    )
    blocks = parse_markdown(sample)
    assert isinstance(blocks[0], HeadingBlock)
    assert (blocks[0].start_line, blocks[0].end_line) == (0, 0)

    assert isinstance(blocks[1], ParagraphBlock)
    assert (blocks[1].start_line, blocks[1].end_line) == (2, 3)

    assert isinstance(blocks[2], HeadingBlock)
    assert (blocks[2].start_line, blocks[2].end_line) == (5, 5)

    assert isinstance(blocks[3], ListBlock)
    assert (blocks[3].start_line, blocks[3].end_line) == (7, 8)
    assert blocks[3].items[0].source_line == 7
    assert blocks[3].items[1].source_line == 8

    outline = extract_markdown_outline(blocks)
    assert [(o.level, o.title, o.start_line) for o in outline] == [
        (1, 'Title', 0),
        (2, 'Tasks', 5),
    ]

    toggled = toggle_checkbox_at_line(sample.splitlines(), 7)
    assert toggled is not None
    assert toggled[7] == '- [x] Alpha'


def test_markdown_syntax_highlighting_tokens() -> None:
    heading_tokens = tokenize('## Overview', 'markdown')
    assert heading_tokens[0].kind == COMMENT
    assert heading_tokens[1].kind == DEFINITION

    task_tokens = tokenize('- [ ] Ship **bold** and `code` [ref](docs/a.md)', 'markdown')
    kinds = [t.kind for t in task_tokens]
    assert KEYWORD in kinds
    assert NUMBER in kinds
    assert DEFINITION in kinds
    assert STRING in kinds
    assert COMMENT in kinds


def test_markdown_read_to_full_source_edit_checkbox_outline_and_smart_authoring(md_fixture) -> None:
    app, service, _clipboard, repo = md_fixture
    notes = repo / 'notes.md'
    service.settings.set('animations', False)
    service.select_panel('explore')
    service.explorer_open_file(str(notes))
    service.explorer.explorer.focus_area = 'viewer'
    app.run_frame(0.016)

    explorer = service.explorer.explorer
    assert explorer.is_markdown_file is True
    assert explorer.is_reading_markdown is True
    assert explorer.markdown_reader.view_mode == MARKDOWN_VIEW_READ
    assert explorer.markdown_reader.outline_open is True

    assert app._last_layout is not None
    explore_w = app._last_layout['widgets']['explore']
    assert explore_w['md_outline_toggle'] is not None
    assert explore_w['md_mode_read'] is not None
    assert explore_w['md_outline_toggle'].right < explore_w['md_mode_read'].left
    assert len(explore_w['markdown_outline_rows']) == 3
    assert len(explore_w['markdown_checkboxes']) == 2

    # 1. Click first checkbox in Read mode -> toggles `[ ]` to `[x]` and auto-saves cleanly.
    first_line, first_box_rect = explore_w['markdown_checkboxes'][0]
    assert first_line == 6
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=first_box_rect.center),
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=first_box_rect.center),
        ],
    )
    assert '- [x] Wire smooth reader' in notes.read_text(encoding='utf-8')
    assert explorer.is_dirty is False

    # 2. Double-click the checklist block in Read mode -> opens full-width Source Quick Edit at line 6!
    app.run_frame(0.016)
    blocks = app._last_layout['widgets']['explore']['markdown_blocks']
    checklist_rect = next(rect for line, rect in blocks if line == 6)
    click_pt = (checklist_rect.right - 20, checklist_rect.centery)
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=click_pt),
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=click_pt),
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=click_pt),
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=click_pt),
        ],
    )
    assert explorer.is_editing is True
    assert explorer.markdown_reader.view_mode == MARKDOWN_VIEW_SOURCE
    assert explorer.editor_cursor.line == 6
    assert explorer.markdown_reader.return_to_read_on_exit is True

    # 3. Free continuous editing across the whole file + smart list continuation + Ctrl+B formatting!
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_END, mod=0, unicode=''),
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN, mod=0, unicode='\r'),
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_b, mod=pygame.KMOD_CTRL, unicode=''),
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_o, mod=0, unicode='o'),
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_k, mod=0, unicode='k'),
        ],
    )
    assert explorer.lines[7] == '- [ ] **ok**'
    # Second Enter on an empty checkbox clears the prefix cleanly.
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_END, mod=0, unicode=''),
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN, mod=0, unicode='\r'),
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN, mod=0, unicode='\r'),
        ],
    )
    assert explorer.lines[8] == ''
    # Can freely arrow up to line 0 (no block cage!).
    for _ in range(8):
        app.run_frame(
            0.016,
            pending_events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_UP, mod=0, unicode='')],
        )
    assert explorer.editor_cursor.line == 0

    # Save with Ctrl+S and exit with Esc -> returns smoothly to Read mode!
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_s, mod=pygame.KMOD_CTRL, unicode=''),
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode=''),
        ],
    )
    assert explorer.is_editing is False
    assert explorer.is_reading_markdown is True
    assert explorer.is_dirty is False
    assert '- [ ] **ok**' in notes.read_text(encoding='utf-8')

    # 4. Pressing `i` (+ SDL2 TEXTINPUT) from Read mode enters full Source edit without leaking 'i'.
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.KEYDOWN, key=pygame.K_i, mod=0, unicode='i'),
            pygame.event.Event(pygame.TEXTINPUT, text='i'),
        ],
    )
    assert explorer.is_editing is True
    assert explorer.markdown_reader.view_mode == MARKDOWN_VIEW_SOURCE
    assert explorer.is_dirty is False
    app.run_frame(
        0.016,
        pending_events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode='')],
    )
    assert explorer.is_reading_markdown is True

    # 5. Toggle Read <-> Source via `m` and toggle Outline via `o`.
    app.run_frame(
        0.016,
        pending_events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_m, mod=0, unicode='m')],
    )
    assert explorer.markdown_reader.view_mode == MARKDOWN_VIEW_SOURCE
    app.run_frame(
        0.016,
        pending_events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_m, mod=0, unicode='m')],
    )
    assert explorer.markdown_reader.view_mode == MARKDOWN_VIEW_READ

    app.run_frame(
        0.016,
        pending_events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_o, mod=0, unicode='o')],
    )
    assert explorer.markdown_reader.outline_open is False
    app.run_frame(
        0.016,
        pending_events=[pygame.event.Event(pygame.KEYDOWN, key=pygame.K_o, mod=0, unicode='o')],
    )
    assert explorer.markdown_reader.outline_open is True

    # 6. Clicking an Outline heading jumps Read mode to that heading's source line.
    app.run_frame(0.016)
    outline_rows = app._last_layout['widgets']['explore']['markdown_outline_rows']
    target_line, target_rect = outline_rows[-1]
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=target_rect.center),
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=target_rect.center),
        ],
    )
    assert explorer.markdown_reader.top_visible_line <= target_line

    # 7. Clicking relative link `./other.md` navigates straight to that file in Explore.
    service.explorer_jump_markdown_line(0)
    app.run_frame(0.016)
    links = app._last_layout['widgets']['explore']['link_buttons']
    assert len(links) >= 1
    _link, link_rect = links[0]
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=link_rect.center),
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=link_rect.center),
        ],
    )
    assert Path(explorer.selected_file or '') == (repo / 'other.md')


def test_markdown_paragraph_soft_break_reflow_and_pmd_support(md_fixture) -> None:
    app, service, _clipboard, repo = md_fixture

    # Soft-wrapped lines reflow cleanly with reflow_paragraphs=True while explicit breaks stay intact.
    wrapped = (
        'Each area owns one plainly named\n'
        'Dockerfile inside its **own\n'
        'directory** and builds cleanly.\n'
        '\n'
        'Explicit two-space break  \n'
        'stays on next line.\n'
        'Backslash break\\\n'
        'also stays on next line.\n'
    )
    blocks = parse_markdown(wrapped, reflow_paragraphs=True)
    assert isinstance(blocks[0], ParagraphBlock)
    assert len(blocks[0].lines) == 1
    assert ''.join(s.text for s in blocks[0].lines[0]) == (
        'Each area owns one plainly named Dockerfile inside its own directory and builds cleanly.'
    )
    assert any(s.bold and s.text == 'own directory' for s in blocks[0].lines[0])

    assert isinstance(blocks[1], ParagraphBlock)
    assert len(blocks[1].lines) == 3
    assert ''.join(s.text for s in blocks[1].lines[0]) == 'Explicit two-space break'
    assert ''.join(s.text for s in blocks[1].lines[1]) == 'stays on next line. Backslash break'
    assert ''.join(s.text for s in blocks[1].lines[2]) == 'also stays on next line.'

    # `.pmd` is recognized as Markdown everywhere (reader, highlighter, icon).
    pmd_file = repo / 'prompt.pmd'
    pmd_file.write_text('# Prompt Spec\n\nSoft wrapped\nline two.\n', encoding='utf-8')
    assert is_markdown_path(str(pmd_file)) is True
    assert language_for_path(str(pmd_file)) == 'markdown'
    assert file_icon_kind('prompt.pmd', False) == 'markdown'

    service.select_panel('explore')
    service.explorer_open_file(str(pmd_file))
    app.run_frame(0.016)
    assert service.explorer.explorer.is_markdown_file is True
    assert service.explorer.explorer.is_reading_markdown is True
