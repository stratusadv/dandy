from pathlib import Path

import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.planning import WorkStatus
from dandy_ide.domain.workspace import SystemStats
from dandy_ide.infrastructure.workspace_renderer import layout
from tests.fakes import (
    StubAgentRunner,
    StubBotRunner,
    StubDocumentRepository,
    StubFileTreeRepository,
)


class _StatsRepo:
    def read(self) -> SystemStats:
        return SystemStats(memory=25.0, processor_percent=10.0)


def _make_service(tmp_path: Path) -> IdeService:
    return IdeService(
        project_root=tmp_path,
        stats_repository=_StatsRepo(),
        tree_repository=StubFileTreeRepository(),
        document_repository=StubDocumentRepository(),
        agent_runner=StubAgentRunner(),
        bot_runner=StubBotRunner(),
    )


def test_discover_spec_and_plan_order_active_complete_archived_with_dividers(
    tmp_path: Path,
) -> None:
    pygame.init()
    service = _make_service(tmp_path)

    # 1. Discover: Active > Archived with ARCHIVED divider only when Show Archived is on
    chat_active = service.create_discover_chat('Active Thread')
    chat_arch = service.create_discover_chat('Archived Thread')
    service.discover.library.set_chat_archived(chat_arch.id, True)
    service.select_discover_chat(chat_active.id)
    service.select_panel('discover')
    service.tick(1.0)

    rects_hidden = layout((1440, 900), service)
    assert rects_hidden['widgets']['discover']['section_dividers'] == []
    assert [cid for cid, _r in rects_hidden['widgets']['discover']['chat_rows']] == [chat_active.id]

    service.set_show_archived('discover', True)
    rects_shown = layout((1440, 900), service)
    discover_w = rects_shown['widgets']['discover']
    assert [label for label, _r in discover_w['section_dividers']] == ['ARCHIVED']
    chat_rows = discover_w['chat_rows']
    assert [cid for cid, _r in chat_rows] == [chat_active.id, chat_arch.id]
    arch_div = discover_w['section_dividers'][0][1]
    assert chat_rows[0][1].bottom <= arch_div.top
    assert arch_div.bottom <= chat_rows[1][1].top

    # 2. Spec: Active > Complete > Archived with COMPLETED and ARCHIVED dividers
    spec_arch = service.create_spec('Archived work', name='Archived Spec')
    spec_done = service.create_spec('Completed work', name='Completed Spec')
    spec_open = service.create_spec('Active work', name='Active Spec')
    for spec in (spec_arch, spec_done, spec_open):
        spec.complete_zero_state(['Ready'])
        service.add_criterion('Passes', spec.id)
    service.set_spec_status(WorkStatus.COMPLETE, spec_done.id)
    service.set_spec_archived(True, spec_arch.id)
    service.set_show_archived('spec', True)
    service.select_spec(spec_open.id)
    service.select_panel('spec')
    service.tick(1.0)

    rects_spec = layout((1440, 900), service)
    spec_w = rects_spec['widgets']['spec']
    assert [s.id for s in service.planning.library.visible_specs(include_archived=True)] == [
        spec_open.id,
        spec_done.id,
        spec_arch.id,
    ]
    assert [label for label, _r in spec_w['section_dividers']] == ['COMPLETED', 'ARCHIVED']
    spec_cards = spec_w['cards']
    assert [sid for sid, _r in spec_cards] == [spec_open.id, spec_done.id, spec_arch.id]
    comp_div, arch_div = spec_w['section_dividers'][0][1], spec_w['section_dividers'][1][1]
    assert spec_cards[0][1].bottom <= comp_div.top
    assert comp_div.bottom <= spec_cards[1][1].top
    assert spec_cards[1][1].bottom <= arch_div.top
    assert arch_div.bottom <= spec_cards[2][1].top

    # 3. Plan: Active > Complete > Archived with COMPLETED and ARCHIVED dividers
    plan_done = service.create_plan('Done Plan', 'Already done', spec_id=spec_open.id)
    plan_arch = service.create_plan('Archived Plan', 'Retired', spec_id=spec_open.id)
    plan_open = service.create_plan('Open Plan', 'In progress', spec_id=spec_open.id)
    plan_done.status = WorkStatus.COMPLETE
    service.set_plan_archived(True, plan_arch.id)
    service.set_show_archived('plan', True)
    service.select_plan(plan_open.id, spec_id=spec_open.id)
    service.select_panel('plan')
    service.tick(1.0)

    assert [p.id for p in spec_open.visible_plans(include_archived=True)] == [
        plan_open.id,
        plan_done.id,
        plan_arch.id,
    ]
    # Completed and archived plans cannot be promoted/demoted into the open queue.
    assert spec_open.promote_plan(plan_done.id) is False
    assert spec_open.demote_plan(plan_done.id) is False
    assert spec_open.promote_plan(plan_arch.id) is False

    rects_plan = layout((1440, 900), service)
    plan_w = rects_plan['widgets']['plan']
    assert [label for label, _r in plan_w['section_dividers']] == ['COMPLETED', 'ARCHIVED']
    plan_rows = plan_w['plan_rows']
    assert [pid for pid, _r, _p, _d in plan_rows] == [plan_open.id, plan_done.id, plan_arch.id]
    p_comp_div, p_arch_div = plan_w['section_dividers'][0][1], plan_w['section_dividers'][1][1]
    assert plan_rows[0][1].bottom <= p_comp_div.top
    assert p_comp_div.bottom <= plan_rows[1][1].top
    assert plan_rows[1][1].bottom <= p_arch_div.top
    assert p_arch_div.bottom <= plan_rows[2][1].top
