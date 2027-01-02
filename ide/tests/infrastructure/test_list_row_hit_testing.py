from pathlib import Path

import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.workspace import SystemStats
from dandy_ide.infrastructure.file.tree import DiskFileTreeRepository
from dandy_ide.infrastructure.file.repository import FileDocumentRepository
from dandy_ide.infrastructure.workspace_renderer.layout.layout import layout
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    hovered_vertical_row_index,
    vertical_row_hit_rect,
)
from dandy_ide.presentation.input_routing import build as build_routing
from dandy_ide.presentation.input_routing import chat as chat_routing
from dandy_ide.presentation.input_routing import explorer as explorer_routing
from tests.fakes import StubAgentRunner, StubBotRunner


class _StatsRepo:
    def read(self) -> SystemStats:
        return SystemStats(memory=25.0, processor_percent=10.0)


def test_vertical_row_hit_testing_has_zero_dead_pixels_across_small_gaps() -> None:
    for gap in (1, 2, 3, 4, 6, 10):
        rows = [
            pygame.Rect(10, 100, 200, 20),
            pygame.Rect(10, 120 + gap, 200, 20),
            pygame.Rect(10, 140 + 2 * gap, 200, 20),
        ]
        # Every single y-pixel from first row top to last row bottom - 1 hits exactly one row.
        for y in range(rows[0].top, rows[-1].bottom):
            hit_indices = [
                idx
                for idx in range(len(rows))
                if vertical_row_hit_rect(rows, idx).collidepoint((50, y))
            ]
            assert len(hit_indices) == 1, f'gap={gap}, y={y} hit {hit_indices}'
            assert hovered_vertical_row_index((50, y), rows) == hit_indices[0]


def test_vertical_row_hit_testing_preserves_large_section_dividers_and_columns() -> None:
    rows_with_divider = [
        pygame.Rect(10, 100, 200, 20),
        pygame.Rect(10, 144, 200, 20),  # 24px section divider gap
    ]
    assert hovered_vertical_row_index((50, 132), rows_with_divider) is None

    disjoint_columns = [pygame.Rect(10, 100, 100, 20), pygame.Rect(200, 121, 100, 20)]
    assert hovered_vertical_row_index((50, 120), disjoint_columns) is None
    assert hovered_vertical_row_index((250, 120), disjoint_columns) is None


def test_clicking_1px_gap_between_list_rows_selects_item_across_panels(tmp_path: Path) -> None:
    pygame.init()
    (tmp_path / 'alpha.py').write_text('a = 1\n', encoding='utf-8')
    (tmp_path / 'beta.py').write_text('b = 2\n', encoding='utf-8')

    service = IdeService(
        project_root=tmp_path,
        stats_repository=_StatsRepo(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=StubAgentRunner(),
        bot_runner=StubBotRunner(),
    )

    service.select_panel('explore')
    service.tick(1.0)
    rects = layout((1440, 900), service)
    tree_rows = rects['widgets']['explore']['tree_rows']
    assert len(tree_rows) >= 2
    gap_y = tree_rows[0][2].bottom
    assert gap_y < tree_rows[1][2].top
    explorer_routing.handle_click(
        (tree_rows[1][2].centerx, gap_y), rects['widgets']['explore'], service
    )
    assert service.explorer.explorer.selected_path in (tree_rows[0][0], tree_rows[1][0])

    chat_a = service.create_chat('Alpha Chat')
    chat_b = service.create_chat('Beta Chat')
    service.select_chat(chat_a.id)
    service.select_panel('chat')
    service.tick(1.0)
    rects = layout((1440, 900), service)
    chat_rows = rects['widgets']['chat']['chat_rows']
    assert len(chat_rows) >= 2
    target_idx = 0 if chat_rows[0][0] == chat_b.id else 1
    other_idx = 1 - target_idx
    top_r = chat_rows[min(target_idx, other_idx)][1]
    bot_r = chat_rows[max(target_idx, other_idx)][1]
    gap_y = top_r.bottom
    assert gap_y < bot_r.top
    chat_routing.handle_click((bot_r.centerx, gap_y), rects['widgets']['chat'], service)
    assert service.chat.library.selected_chat is not None
    assert service.chat.library.selected_chat.id == chat_rows[1][0]

    spec_a = service.create_spec('First spec', name='First')
    spec_b = service.create_spec('Second spec', name='Second')
    service.select_spec(spec_a.id)
    service.select_panel('build')
    service.tick(1.0)
    rects = layout((1440, 900), service)
    spec_rows = rects['widgets']['build']['spec_rows']
    assert len(spec_rows) >= 2
    gap_y = spec_rows[0][1].bottom + (spec_rows[1][1].top - spec_rows[0][1].bottom) // 2
    build_routing.handle_click(
        (spec_rows[1][1].left + 12, gap_y), rects['widgets']['build'], service
    )
    assert service.planning.library.selected_spec is not None
    assert service.planning.library.selected_spec.id == spec_rows[1][0]
