from pathlib import Path

import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.workspace import SystemStats
from dandy_ide.infrastructure.file_tree import DiskFileTreeRepository
from dandy_ide.infrastructure.file_repository import FileDocumentRepository
from dandy_ide.infrastructure.workspace_renderer import layout
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    hovered_vertical_row_index,
    vertical_row_hit_rect,
)
from dandy_ide.presentation.input_routing import discover as discover_routing
from dandy_ide.presentation.input_routing import explorer as explorer_routing
from dandy_ide.presentation.input_routing import plan as plan_routing
from dandy_ide.presentation.input_routing import spec as spec_routing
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

    disjoint_columns = [
        pygame.Rect(10, 100, 100, 20),
        pygame.Rect(200, 121, 100, 20),
    ]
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

    # 1. Explore tree rows (1px gap between items)
    service.select_panel('explore')
    service.tick(1.0)
    rects = layout((1440, 900), service)
    tree_rows = rects['widgets']['explore']['tree_rows']
    assert len(tree_rows) >= 2
    gap_y = tree_rows[0][2].bottom
    assert gap_y < tree_rows[1][2].top
    explorer_routing.handle_click((tree_rows[1][2].centerx, gap_y), rects['widgets']['explore'], service)
    assert service.explorer.explorer.selected_path in (tree_rows[0][0], tree_rows[1][0])

    # 2. Discover chat rows (1px gap between chats)
    chat_a = service.create_discover_chat('Alpha Chat')
    chat_b = service.create_discover_chat('Beta Chat')
    service.select_discover_chat(chat_a.id)
    service.select_panel('discover')
    service.tick(1.0)
    rects = layout((1440, 900), service)
    chat_rows = rects['widgets']['discover']['chat_rows']
    assert len(chat_rows) >= 2
    target_idx = 0 if chat_rows[0][0] == chat_b.id else 1
    other_idx = 1 - target_idx
    top_r = chat_rows[min(target_idx, other_idx)][1]
    bot_r = chat_rows[max(target_idx, other_idx)][1]
    gap_y = top_r.bottom
    assert gap_y < bot_r.top
    discover_routing.handle_click((bot_r.centerx, gap_y), rects['widgets']['discover'], service)
    assert service.discover.library.selected_chat is not None
    assert service.discover.library.selected_chat.id == chat_rows[1][0]

    # 3. Spec rows (card gap between specs)
    spec_a = service.create_spec('First spec', name='First')
    spec_b = service.create_spec('Second spec', name='Second')
    service.select_spec(spec_a.id)
    service.select_panel('spec')
    service.tick(1.0)
    rects = layout((1440, 900), service)
    spec_rows = rects['widgets']['spec']['spec_rows']
    assert len(spec_rows) >= 2
    gap_y = spec_rows[0][1].bottom + (spec_rows[1][1].top - spec_rows[0][1].bottom) // 2
    spec_routing.handle_click((spec_rows[1][1].left + 12, gap_y), rects['widgets']['spec'], service)
    assert service.planning.library.selected_spec is not None
    assert service.planning.library.selected_spec.id == spec_rows[1][0]

    # 4. Plan rows (card gap between plans)
    spec_a.complete_zero_state(['Ready'])
    service.add_criterion('Done', spec_a.id)
    plan_a = service.create_plan('Plan A', 'State A', spec_id=spec_a.id)
    plan_b = service.create_plan('Plan B', 'State B', spec_id=spec_a.id)
    service.select_plan(plan_a.id)
    service.select_panel('plan')
    service.tick(1.0)
    rects = layout((1440, 900), service)
    plan_rows = rects['widgets']['plan']['plan_rows']
    assert len(plan_rows) >= 2
    gap_y = plan_rows[0][1].bottom + (plan_rows[1][1].top - plan_rows[0][1].bottom) // 2
    plan_routing.handle_click((plan_rows[1][1].left + 12, gap_y), rects['widgets']['plan'], service)
    assert service.planning.library.selected_plan is not None
    assert service.planning.library.selected_plan.id == plan_rows[1][0]
