from pathlib import Path

import pygame
import pytest

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.agent import ActivityBeat, AgentResult, BotResult
from dandy_ide.domain.console import ConsoleEntryKind
from dandy_ide.domain.workspace import SystemStats
from dandy_ide.infrastructure.file_repository import FileDocumentRepository
from dandy_ide.infrastructure.file_tree import DiskFileTreeRepository
from dandy_ide.presentation.workspace_app import WorkspaceApp
from tests.fakes import StubAgentRunner, StubBotRunner


class _FakeStatsRepo:
    def read(self) -> SystemStats:
        return SystemStats(memory=24.0, processor_percent=12.0)


class _FakeAgentRunner(StubAgentRunner):
    pass


class _FakeBotRunner(StubBotRunner):
    pass


def _make_app(tmp_path: Path) -> WorkspaceApp:
    long_lines = [
        f"line_{index:03d} = {'value_' * 28}{index}" for index in range(1, 220)
    ]
    (tmp_path / "long_file.py").write_text("\n".join(long_lines) + "\n", encoding="utf-8")
    service = IdeService(
        project_root=str(tmp_path),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        stats_repository=_FakeStatsRepo(),
        agent_runner=_FakeAgentRunner(),
        bot_runner=_FakeBotRunner(),
    )
    app = WorkspaceApp(size=(1280, 760), fps=0, service=service)
    return app


def _find_scrollbar(app: WorkspaceApp, target: str):
    assert app._last_layout is not None
    matches = [
        item for item in app._last_layout["scrollbars"] if item.target == target
    ]
    assert matches, (
        f"Expected scrollbar {target!r}, found {[s.target for s in app._last_layout['scrollbars']]}"
    )
    return matches[-1]


def _drag(app: WorkspaceApp, start: tuple[int, int], end: tuple[int, int]) -> None:
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=start),
        ],
    )
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.MOUSEMOTION, pos=end, rel=(end[0] - start[0], end[1] - start[1])),
        ],
    )
    app.run_frame(
        0.016,
        pending_events=[
            pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=end),
        ],
    )


def test_explore_viewer_vertical_and_horizontal_scrollbar_click_and_drag(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    try:
        app.service.select_panel("explore")
        app.service.explorer.open_file(str(tmp_path / "long_file.py"))
        app.run_frame(1.0)

        vbar = _find_scrollbar(app, "explore_viewer_v")
        assert app.service.explorer.explorer.active_scroll_offset == pytest.approx(0.0)

        thumb_center = vbar.thumb.center
        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=thumb_center),
            ],
        )
        assert app._scrollbar_drag is not None
        assert app._scrollbar_drag.target == "explore_viewer_v"
        assert app.service.explorer.explorer.active_scroll_offset == pytest.approx(0.0)

        mid_y = (vbar.track.top + vbar.track.bottom) // 2
        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(
                    pygame.MOUSEMOTION,
                    pos=(thumb_center[0], mid_y),
                    rel=(0, mid_y - thumb_center[1]),
                ),
            ],
        )
        mid_scroll = app.service.explorer.explorer.active_scroll_offset
        assert 40.0 < mid_scroll < 180.0

        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(
                    pygame.MOUSEMOTION,
                    pos=(thumb_center[0], vbar.track.bottom),
                    rel=(0, vbar.track.bottom - mid_y),
                ),
                pygame.event.Event(
                    pygame.MOUSEBUTTONUP,
                    button=1,
                    pos=(thumb_center[0], vbar.track.bottom),
                ),
            ],
        )
        assert app._scrollbar_drag is None
        assert app.service.explorer.explorer.active_scroll_offset == pytest.approx(
            vbar.max_scroll, abs=1.0
        )

        hbar = _find_scrollbar(app, "explore_viewer_h")
        track_click = (hbar.track.right - 6, hbar.track.centery)
        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=track_click),
                pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=track_click),
            ],
        )
        assert app.service.explorer.explorer.active_horizontal_scroll_offset > 20.0
    finally:
        pygame.quit()


def test_discover_messages_and_console_scrollbars_drag_and_toggle_follow_tail(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    try:
        app.service.select_panel("discover")
        chat = app.service.create_discover_chat("Long Architecture Thread")
        for index in range(18):
            chat.add_user_message(f"Question {index}: explain module {index} details.")
            chat.add_assistant_message(
                f"Answer {index}: detailed explanation of module {index} "
                "covering invariants, layout geometry, and scroll handling."
            )
        app.run_frame(1.0)
        assert chat.follow_tail is True
        assert chat.scroll_offset > 0.0

        dbar = _find_scrollbar(app, "discover_messages")
        _drag(app, dbar.thumb.center, (dbar.track.centerx, dbar.track.top))
        assert chat.scroll_offset == pytest.approx(0.0, abs=1.0)
        assert chat.follow_tail is False

        app.run_frame(0.016)
        dbar = _find_scrollbar(app, "discover_messages")
        _drag(app, dbar.thumb.center, (dbar.track.centerx, dbar.track.bottom))
        assert chat.follow_tail is True

        app.service.toggle_terminal(open_state=True)
        pane = app.service.terminal.active_pane
        assert pane is not None
        pane.feed_bytes(
            ''.join(f'Terminal scroll line #{index}\r\n' for index in range(60)).encode()
        )
        app.run_frame(1.0)
        assert pane.follow_tail is True
        assert pane.screen.scrollback_count > 0

        tbar = _find_scrollbar(app, f'terminal:{pane.pane_id}')
        _drag(app, tbar.thumb.center, (tbar.track.centerx, tbar.track.top))
        assert pane.scroll_offset > 0
        assert pane.follow_tail is False

        app.run_frame(0.016)
        tbar = _find_scrollbar(app, f'terminal:{pane.pane_id}')
        _drag(app, tbar.thumb.center, (tbar.track.centerx, tbar.track.bottom))
        assert pane.follow_tail is True
    finally:
        pygame.quit()


def test_spec_plan_and_palette_scrollbars_support_click_to_drag(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    try:
        long_end_state = "\n".join(
            f"Requirement {i}: deliver deterministic, crisp, tested behavior across views."
            for i in range(1, 28)
        )
        spec = app.service.create_spec(long_end_state, name="Scrollable Spec")
        app.service.add_criterion("All scrollbars drag cleanly", spec.id)
        spec.complete_zero_state([f"Fact {i}" for i in range(1, 20)])
        plan = app.service.create_plan("Scrollable Plan", "Plan state", spec.id)
        for index in range(25):
            app.service.create_task(f"Implement step #{index + 1}", plan.id)

        app.service.select_panel("spec")
        app.run_frame(1.0)
        detail_bar = _find_scrollbar(app, "spec_detail")
        _drag(app, detail_bar.thumb.center, (detail_bar.track.centerx, detail_bar.track.bottom))
        assert app.service.workspace.spec_detail_scroll > 0

        app.service.select_panel("plan")
        app.run_frame(1.0)
        plan_bar = _find_scrollbar(app, "plan_detail")
        _drag(app, plan_bar.thumb.center, (plan_bar.track.centerx, plan_bar.track.bottom))
        assert app.service.workspace.plan_detail_scroll > 0

        app.service.open_command_palette()
        app.run_frame(1.0)
        pal_bar = _find_scrollbar(app, "palette")
        _drag(app, pal_bar.thumb.center, (pal_bar.track.centerx, pal_bar.track.bottom))
        assert app.service.palette.palette.scroll_offset > 0
    finally:
        pygame.quit()


def test_settings_modal_scrollbar_drags_and_blocks_background_scrollbars(tmp_path: Path) -> None:
    from dandy_ide.domain.settings import WorkspaceSettings

    app = _make_app(tmp_path)
    try:
        app.service.select_panel("explore")
        app.service.explorer.open_file(str(tmp_path / "long_file.py"))
        app.run_frame(1.0)
        bg_bar = _find_scrollbar(app, "explore_viewer_v")

        base_schema = dict(app.service.settings.schema)
        appearance_props = dict(base_schema["appearance"]["properties"])
        for i in range(1, 13):
            appearance_props[f"extra_opt_{i:02d}"] = {
                "type": "boolean",
                "default": False,
                "title": f"Extra setting {i:02d}",
            }
        base_schema["appearance"] = {
            **base_schema["appearance"],
            "properties": appearance_props,
        }
        app.service.workspace_service.settings = WorkspaceSettings(
            schema=base_schema, detected_theme_mode="dark"
        )
        app.service.toggle_settings()
        app.run_frame(1.0)

        settings_bar = _find_scrollbar(app, "settings")
        _drag(
            app,
            settings_bar.thumb.center,
            (settings_bar.track.centerx, settings_bar.track.bottom),
        )
        assert app.service.settings.scroll_offset > 0
        assert app.service.explorer.explorer.active_scroll_offset == pytest.approx(0.0)

        settings_rect = app._last_layout["settings"]["rect"]
        outside_pos = (bg_bar.track.centerx, bg_bar.track.bottom - 8)
        assert not settings_rect.collidepoint(outside_pos)
        app.run_frame(
            0.016,
            pending_events=[
                pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=outside_pos),
                pygame.event.Event(pygame.MOUSEBUTTONUP, button=1, pos=outside_pos),
            ],
        )
        assert app.service.settings.open is False
        assert app.service.explorer.explorer.active_scroll_offset == pytest.approx(0.0)
    finally:
        pygame.quit()


def test_explore_tree_and_discover_sidebar_scrollbars_drag(tmp_path: Path) -> None:
    for idx in range(45):
        (tmp_path / f"module_{idx:02d}.py").write_text(f"VALUE = {idx}\n", encoding="utf-8")

    app = _make_app(tmp_path)
    try:
        app.service.select_panel("explore")
        app.run_frame(1.0)
        tree_bar = _find_scrollbar(app, "explore_tree")
        _drag(
            app,
            tree_bar.thumb.center,
            (tree_bar.track.centerx, tree_bar.track.bottom),
        )
        assert app.service.explorer.explorer.tree_scroll > 0
        explore_w = app._last_layout["widgets"]["explore"]
        max_expected_scroll = max(0, explore_w["list_total"] - explore_w["list_capacity"])
        assert app.service.explorer.explorer.tree_scroll == max_expected_scroll

        # Wheel scrolling further past the bottom keeps the bottom item in view (does not overscroll).
        app.handle_scroll(-100, explore_w["tree_pane"].center)
        app.run_frame(1.0)
        assert app.service.explorer.explorer.tree_scroll == max_expected_scroll
        visible_rows = app.service.explorer.explorer.visible_rows()
        rendered_rows = app._last_layout["widgets"]["explore"]["tree_rows"]
        assert len(rendered_rows) == explore_w["list_capacity"]
        assert rendered_rows[-1][0] == visible_rows[-1][0].path

        app.service.select_panel("discover")
        for idx in range(40):
            app.service.discover.create_chat(f"Architecture Topic {idx:02d}")
        app.service.workspace.show_archived_chats = True
        app.run_frame(1.0)
        chats_bar = _find_scrollbar(app, "discover_list")
        _drag(
            app,
            chats_bar.thumb.center,
            (chats_bar.track.centerx, chats_bar.track.bottom),
        )
        assert app.service.discover.library.sidebar_scroll > 0
        assert app.service.discover.library.focus_area == "sidebar"
    finally:
        pygame.quit()
