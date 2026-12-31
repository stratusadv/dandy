from pathlib import Path

import pygame
import pytest

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.agent import ActivityBeat, AgentResult, BotResult
from dandy_ide.domain.planning import WorkStatus
from dandy_ide.infrastructure.file_repository import FileDocumentRepository
from dandy_ide.infrastructure.file_tree import DiskFileTreeRepository
from dandy_ide.infrastructure.git_code_repository import GitCodeRepository
from dandy_ide.infrastructure.json_keymap import JsonKeymapRepository
from dandy_ide.infrastructure.json_settings import JsonSettingsRepository
from dandy_ide.infrastructure.state_paths import (
    keymap_defaults_path,
    settings_schema_path,
)
from dandy_ide.infrastructure.system_stats import ProcStatsRepository
from dandy_ide.infrastructure.workspace_renderer import WorkspaceRenderer, layout
from dandy_ide.infrastructure.workspace_renderer.geometry import SceneLayout
from dandy_ide.infrastructure.workspace_renderer.metrics import metrics_for_scale
from dandy_ide.presentation.workspace_app import WorkspaceApp
from tests.fakes import StubAgentRunner, StubBotRunner


class _FakeAgentRunner(StubAgentRunner):
    pass


class _FakeBotRunner(StubBotRunner):
    pass


def _build_seeded_service(tmp_path: Path, *, ui_scale: float = 1.0) -> IdeService:
    (tmp_path / "app.py").write_text("print('hello')\n", encoding="utf-8")
    service = IdeService(
        project_root=tmp_path,
        stats_repository=ProcStatsRepository(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=_FakeAgentRunner(),
        bot_runner=_FakeBotRunner(),
        code_repository=GitCodeRepository(tmp_path),
        settings_repository=JsonSettingsRepository(
            settings_schema_path(), tmp_path / "settings.json"
        ),
        keymap_repository=JsonKeymapRepository(
            keymap_defaults_path(), tmp_path / "keymap.json"
        ),
        detected_scale_factor=ui_scale,
    )
    third_spec = service.create_spec("Third specification end state")
    service.add_criterion("Criterion gamma", third_spec.id)
    third_spec.complete_zero_state(["Fact four"])

    second_spec = service.create_spec("Second specification end state")
    service.add_criterion("Criterion beta", second_spec.id)
    second_spec.complete_zero_state(["Fact three"])

    first_spec = service.create_spec("First specification end state")
    service.add_criterion("Criterion alpha", first_spec.id)
    first_spec.complete_zero_state(["Fact one", "Fact two"])

    service.select_spec(first_spec.id)

    plan_one = service.create_plan("Plan Alpha", "Alpha state", spec_id=first_spec.id)
    plan_two = service.create_plan("Plan Beta", "Beta state", spec_id=first_spec.id)
    service.create_plan("Plan Gamma", "Gamma state", spec_id=first_spec.id)
    service.select_plan(plan_two.id, spec_id=first_spec.id)

    task_one = service.create_task("First task instructions", plan_id=plan_two.id)
    task_two = service.create_task("Second task instructions", plan_id=plan_two.id)
    service.create_task("Third task instructions", plan_id=plan_two.id)
    service.set_task_status(WorkStatus.COMPLETE, task_one.id)
    task_one.output = "Completed cleanly."
    service.set_task_status(WorkStatus.IN_PROGRESS, task_two.id)
    service.record_deviation("Adjusted layout spacing for parity.", task_id=task_two.id)
    service.select_task(task_two.id)
    service.planning._zero_state_jobs.clear()
    return service


def _panel_item_rects(scene: SceneLayout, panel_id: str) -> list[pygame.Rect]:
    panel_widgets = scene["widgets"][panel_id]
    if "cards" in panel_widgets:
        return [card_rect for _item_id, card_rect in panel_widgets["cards"]]
    return []


@pytest.mark.parametrize(
    ("viewport_size", "ui_scale"),
    [
        ((1440, 900), 1.0),
        ((1024, 640), 1.0),
        ((1440, 900), 1.25),
        ((1920, 1200), 1.5),
        ((1920, 1200), 2.0),
    ],
)
def test_spec_items_keep_identical_vertical_slots_across_panel_hops(
    tmp_path: Path, viewport_size: tuple[int, int], ui_scale: float
) -> None:
    service = _build_seeded_service(tmp_path, ui_scale=ui_scale)
    metrics = metrics_for_scale(service.settings.ui_scale)

    layouts_by_active: dict[str, SceneLayout] = {}
    for active_panel in ("explore", "discover", "spec"):
        service.select_panel(active_panel)
        service.tick(1.0)
        layouts_by_active[active_panel] = layout(viewport_size, service)

    from dandy_ide.infrastructure.workspace_renderer.layout_explore import (
        PANEL_LIST_TOP_PADDING,
    )

    expected_panel_top = layouts_by_active["spec"]["panels"]["spec"].top
    expected_origin_y = expected_panel_top + metrics.scaled_pixels(
        PANEL_LIST_TOP_PADDING
    )
    expected_step = metrics.card_height + metrics.card_gap

    def _vertical_slots(rects: list[pygame.Rect]) -> list[tuple[int, int]]:
        return [(rect.top, rect.height) for rect in rects]

    spec_info_from_discover = _panel_item_rects(layouts_by_active["discover"], "spec")
    spec_full = _panel_item_rects(layouts_by_active["spec"], "spec")
    assert len(spec_full) >= 2
    assert (
        _vertical_slots(spec_full)
        == _vertical_slots(spec_info_from_discover)[: len(spec_full)]
    )

    for active_panel, scene in layouts_by_active.items():
        item_rects = _panel_item_rects(scene, "spec")
        for item_index, item_rect in enumerate(item_rects):
            assert item_rect.top == expected_origin_y + item_index * expected_step, (
                f"{active_panel=}, {item_index=}"
            )
            assert item_rect.height == metrics.card_height, (
                f"{active_panel=}, {item_index=}"
            )


def test_panel_items_never_jitter_vertically_mid_animation(tmp_path: Path) -> None:
    service = _build_seeded_service(tmp_path)
    metrics = metrics_for_scale(service.settings.ui_scale)
    viewport_size = (1440, 900)

    from dandy_ide.infrastructure.workspace_renderer.layout_explore import (
        PANEL_LIST_TOP_PADDING,
    )

    service.select_panel("explore")
    service.tick(1.0)
    baseline_origin = (
        layout(viewport_size, service)["panels"]["spec"].top
        + metrics.scaled_pixels(PANEL_LIST_TOP_PADDING)
    )
    expected_step = metrics.card_height + metrics.card_gap

    for next_panel in ("discover", "spec", "discover", "explore"):
        service.select_panel(next_panel)
        for delta_seconds in (0.01, 0.03, 0.06, 0.12, 0.25, 0.5):
            service.tick(delta_seconds)
            scene = layout(viewport_size, service)
            for item_index, item_rect in enumerate(
                _panel_item_rects(scene, "spec")
            ):
                assert item_rect.top == baseline_origin + item_index * expected_step
                assert item_rect.height == metrics.card_height


def test_spec_promote_button_and_plans_dropdown_remain_clickable(
    tmp_path: Path,
) -> None:
    service = _build_seeded_service(tmp_path)
    app = WorkspaceApp(size=(1440, 900), fps=0, service=service)
    try:
        service.select_panel("spec")
        service.tick(1.0)
        app.run_frame(0.016)

        spec_scene = layout(app.screen.get_size(), service)
        spec_rows = spec_scene["widgets"]["spec"]["spec_rows"]
        second_spec_id, _row_rect, promote_rect, _demote_rect = spec_rows[1]
        pygame.event.post(
            pygame.event.Event(
                pygame.MOUSEBUTTONDOWN, button=1, pos=promote_rect.center
            )
        )
        app.run_frame(0.016)

        assert service.planning.library.visible_specs()[0].id == second_spec_id

        service.select_spec(service.planning.library.visible_specs()[1].id)
        app.run_frame(0.016)
        updated_scene = layout(app.screen.get_size(), service)
        plans_header = updated_scene["widgets"]["spec"].get("plans_header")
        assert plans_header is not None
        assert service.workspace.spec_plans_expanded is False
        pygame.event.post(
            pygame.event.Event(
                pygame.MOUSEBUTTONDOWN, button=1, pos=plans_header.center
            )
        )
        app.run_frame(0.016)
        assert service.workspace.spec_plans_expanded is True
    finally:
        pygame.quit()


def test_rendered_accent_stripes_align_horizontally_across_adjacent_panels(
    tmp_path: Path,
) -> None:
    pygame.font.init()
    try:
        service = _build_seeded_service(tmp_path)
        service.create_discover_chat("Adjacent chat")
        service.select_panel("spec")
        service.tick(1.0)

        viewport_size = (1440, 900)
        surface = pygame.Surface(viewport_size)
        WorkspaceRenderer(surface).render(service)
        scene = layout(viewport_size, service)

        chat_card = scene["widgets"]["discover"]["chat_rows"][0][1]
        spec_card = _panel_item_rects(scene, "spec")[0]

        assert chat_card.top == spec_card.top
        background_color = service.theme.surface
        stripe_pixel = surface.get_at((spec_card.left, spec_card.centery))[:3]
        assert stripe_pixel != background_color
    finally:
        pygame.quit()


@pytest.mark.parametrize("ui_scale", [1.0, 1.5])
def test_spec_cards_use_consistent_selection_fill_across_scales(
    tmp_path: Path, ui_scale: float
) -> None:
    pygame.font.init()
    try:
        service = _build_seeded_service(tmp_path, ui_scale=ui_scale)
        service.select_panel("spec")
        service.tick(1.0)

        viewport_size = (1920, 1200) if ui_scale > 1.0 else (1440, 900)
        surface = pygame.Surface(viewport_size)
        WorkspaceRenderer(surface).render(service)
        scene = layout(viewport_size, service)

        spec_cards = _panel_item_rects(scene, "spec")
        theme = service.theme

        y0 = spec_cards[0].centery
        assert surface.get_at((spec_cards[0].left, y0))[:3] == theme.selected_row
        assert surface.get_at((spec_cards[0].left + 1, y0))[:3] == theme.selected_row
        assert surface.get_at((spec_cards[0].left + 2, y0))[:3] == theme.selected_row

        y1 = spec_cards[1].centery
        assert surface.get_at((spec_cards[1].left, y1))[:3] == theme.surface
    finally:
        pygame.quit()


def test_spec_detail_section_headers_share_even_spacing(tmp_path: Path) -> None:
    service = _build_seeded_service(tmp_path)
    pygame.font.init()
    try:
        service.select_panel("spec")
        service.tick(1.0)
        scene = layout((1440, 900), service)
        spec_w = scene["widgets"]["spec"]

        headers = (
            spec_w["end_state_header"],
            spec_w["zero_state_header"],
            spec_w["criteria_header"],
        )
        assert len({header.height for header in headers}) == 1
        assert spec_w["detail_header"].height == metrics_for_scale(1.0).detail_header_height
        if spec_w.get("plans_header") is not None:
            assert spec_w["plans_header"].height == headers[0].height

        gaps_above = (
            spec_w["end_state_header"].top - spec_w["detail_header"].bottom,
            spec_w["zero_state_header"].top - spec_w["end_state_box"].bottom,
            spec_w["criteria_header"].top - spec_w["zero_state_box"].bottom,
        )
        assert len(set(gaps_above)) == 1

        gaps_below = (
            spec_w["end_state_box"].top - spec_w["end_state_header"].bottom,
            spec_w["zero_state_box"].top - spec_w["zero_state_header"].bottom,
            spec_w["criteria_box"].top - spec_w["criteria_header"].bottom,
        )
        assert len(set(gaps_below)) == 1
        assert spec_w["criteria_rows"][0][1].top == spec_w["criteria_box"].top
    finally:
        pygame.quit()


@pytest.mark.parametrize("ui_scale", [1.0, 1.5])
def test_all_panel_lists_share_top_margin(tmp_path: Path, ui_scale: float) -> None:
    from dandy_ide.infrastructure.workspace_renderer.layout_explore import (
        PANEL_LIST_TOP_PADDING,
    )

    service = _build_seeded_service(tmp_path, ui_scale=ui_scale)
    service.explorer.open_file(str(tmp_path / "app.py"))
    service.create_discover_chat("Check architecture")
    metrics = metrics_for_scale(service.settings.ui_scale)
    expected_margin = metrics.scaled_pixels(PANEL_LIST_TOP_PADDING)

    service.select_panel("explore")
    service.tick(1.0)
    explore_scene = layout((1440, 900), service)
    panel_top = explore_scene["panels"]["explore"].top
    expected_top = panel_top + expected_margin
    assert explore_scene["widgets"]["discover"]["chat_rows"][0][1].top == expected_top
    assert explore_scene["widgets"]["spec"]["compact_rows"][0][1].top == expected_top

    service.select_panel("discover")
    service.tick(1.0)
    discover_scene = layout((1440, 900), service)
    assert discover_scene["widgets"]["explore"]["compact_recent_rows"][0][1].top == expected_top
    assert discover_scene["widgets"]["discover"]["chat_rows"][0][1].top == expected_top
    assert discover_scene["widgets"]["spec"]["cards"][0][1].top == expected_top

    service.select_panel("spec")
    service.tick(1.0)
    spec_scene = layout((1440, 900), service)
    assert spec_scene["widgets"]["explore"]["compact_recent_rows"][0][1].top == expected_top
    assert spec_scene["widgets"]["discover"]["chat_rows"][0][1].top == expected_top
    assert spec_scene["widgets"]["spec"]["cards"][0][1].top == expected_top


@pytest.mark.parametrize("ui_scale", [1.0, 1.5])
def test_all_panel_sub_headers_share_unified_height(
    tmp_path: Path, ui_scale: float
) -> None:
    service = _build_seeded_service(tmp_path, ui_scale=ui_scale)
    service.explorer.open_file(str(tmp_path / "app.py"))
    service.create_discover_chat("Check architecture")
    metrics = metrics_for_scale(service.settings.ui_scale)

    headers: dict[str, pygame.Rect] = {}
    for panel_id, widget_key in (
        ("explore", "viewer_header"),
        ("discover", "chat_header"),
        ("spec", "detail_header"),
    ):
        service.select_panel(panel_id)
        service.tick(1.0)
        scene = layout((1440, 900), service)
        headers[panel_id] = scene["widgets"][panel_id][widget_key]

    assert {rect.height for rect in headers.values()} == {metrics.detail_header_height}
    assert len({rect.top for rect in headers.values()}) == 1
    assert len({rect.bottom for rect in headers.values()}) == 1


@pytest.mark.parametrize("ui_scale", [1.0, 1.5])
def test_all_panel_left_lists_share_explore_compact_outer_padding(
    tmp_path: Path, ui_scale: float
) -> None:
    from dandy_ide.infrastructure.workspace_renderer.layout_explore import (
        PANEL_LIST_PADDING,
    )

    service = _build_seeded_service(tmp_path, ui_scale=ui_scale)
    service.explorer.open_file(str(tmp_path / "app.py"))
    service.create_discover_chat("Check architecture")
    metrics = metrics_for_scale(service.settings.ui_scale)
    expected_pad = metrics.scaled_pixels(PANEL_LIST_PADDING)

    service.select_panel("explore")
    service.tick(1.0)
    explore_scene = layout((1440, 900), service)
    explore_header = explore_scene["headers"]["explore"]
    tree_pane = explore_scene["widgets"]["explore"]["tree_pane"]
    explore_search = explore_scene["widgets"]["explore"]["search"]
    tree_list = explore_scene["widgets"]["explore"]["tree_list"]
    assert explore_header.contains(explore_search)
    assert explore_search.width == tree_pane.width
    assert tree_list.left - tree_pane.left == expected_pad
    assert tree_pane.right - tree_list.right == expected_pad
    assert tree_list.top - tree_pane.top == expected_pad
    assert tree_pane.bottom - tree_list.bottom == expected_pad

    service.select_panel("discover")
    service.tick(1.0)
    discover_scene = layout((1440, 900), service)
    discover_header = discover_scene["headers"]["discover"]
    sidebar_pane = discover_scene["widgets"]["discover"]["sidebar_pane"]
    discover_search = discover_scene["widgets"]["discover"]["search"]
    discover_list = discover_scene["widgets"]["discover"]["list_area"]
    assert discover_header.contains(discover_search)
    assert discover_search.width == sidebar_pane.width
    assert discover_list.left - sidebar_pane.left == expected_pad
    assert sidebar_pane.right - discover_list.right == expected_pad
    assert discover_list.top - sidebar_pane.top == expected_pad
    assert sidebar_pane.bottom - discover_list.bottom == expected_pad

    service.select_panel("spec")
    service.tick(1.0)
    spec_scene = layout((1440, 900), service)
    explore_compact_panel = spec_scene["panels"]["explore"]
    explore_compact_area = spec_scene["widgets"]["explore"]["compact_recent_area"]
    assert explore_compact_area.left - explore_compact_panel.left == expected_pad
    assert explore_compact_panel.right - explore_compact_area.right == expected_pad
    assert explore_compact_area.top - explore_compact_panel.top == expected_pad

    spec_list_pane = spec_scene["widgets"]["spec"]["list_pane"]
    spec_list_area = spec_scene["widgets"]["spec"]["list_area"]
    assert spec_list_area.left - spec_list_pane.left == expected_pad
    assert spec_list_pane.right - spec_list_area.right == expected_pad
    assert spec_list_area.top - spec_list_pane.top == expected_pad
    assert spec_list_pane.bottom - spec_list_area.bottom == expected_pad


def test_spec_reorder_buttons_sit_in_meta_row_below_single_line_title(
    tmp_path: Path,
) -> None:
    service = _build_seeded_service(tmp_path)
    service.select_panel("spec")
    service.tick(1.0)
    scene = layout((1440, 900), service)
    metrics = metrics_for_scale(service.settings.ui_scale)

    spec_rows = scene["widgets"]["spec"]["spec_rows"]
    assert len(spec_rows) >= 2
    _spec_id, row_rect, promote_rect, demote_rect = spec_rows[1]
    title_bottom = row_rect.top + metrics.scaled_pixels(4) + metrics.scaled_pixels(17)

    assert promote_rect.top >= title_bottom
    assert demote_rect.top >= title_bottom
    assert promote_rect.bottom <= row_rect.bottom
    assert demote_rect.bottom <= row_rect.bottom
    assert promote_rect.right < demote_rect.left
