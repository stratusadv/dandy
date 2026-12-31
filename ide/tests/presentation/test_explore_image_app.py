from pathlib import Path

import pygame
import pytest

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.agent import ActivityBeat, AgentResult, BotResult
from dandy_ide.domain.explorer import (
    IMAGE_BACKDROP_CHECKER,
    IMAGE_BACKDROP_DARK,
    IMAGE_BACKDROP_LIGHT,
    IMAGE_ZOOM_MODE_FIT,
    IMAGE_ZOOM_MODE_MANUAL,
)
from dandy_ide.domain.workspace import SystemStats
from dandy_ide.infrastructure.file_repository import FileDocumentRepository
from dandy_ide.infrastructure.file_tree import DiskFileTreeRepository
from dandy_ide.infrastructure.image_repository import FileImageRepository
from dandy_ide.infrastructure.workspace_renderer.layout import layout
from dandy_ide.presentation.workspace_app import WorkspaceApp
from tests.fakes import StubAgentRunner, StubBotRunner


class FakeStatsRepo:
    def read(self) -> SystemStats:
        return SystemStats(memory=24.0, processor_percent=12.0)


class FakeAgentRunner(StubAgentRunner):
    def poll(self, run_id: str) -> AgentResult | None:
        return AgentResult(success=True, output="done")


class FakeBotRunner(StubBotRunner):
    pass


def _post_key(key: int, unicode: str = "", mod: int = 0) -> None:
    pygame.event.post(
        pygame.event.Event(
            pygame.KEYDOWN, key=key, mod=mod, unicode=unicode, scancode=0
        )
    )


def _post_click(position: tuple[int, int]) -> None:
    pygame.event.post(
        pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=position)
    )


def _build_image_app(tmp_path: Path) -> WorkspaceApp:
    artwork = pygame.Surface((320, 200), pygame.SRCALPHA)
    artwork.fill((36, 134, 210, 255))
    pygame.draw.circle(artwork, (245, 198, 76, 255), (160, 100), 64)
    pygame.image.save(artwork, str(tmp_path / "sample.png"))
    (tmp_path / "icon.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        '<circle cx="12" cy="12" r="9" stroke="currentColor" stroke-width="1.8" fill="none"/>'
        "</svg>\n",
        encoding="utf-8",
    )
    (tmp_path / "broken.png").write_bytes(b"not-a-valid-png")
    (tmp_path / "notes.py").write_text("value = 1\n", encoding="utf-8")

    service = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        image_repository=FileImageRepository(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
    )
    service.settings.animations = False
    return WorkspaceApp(size=(1280, 800), fps=0, service=service)


def test_explore_image_preview_buttons_mouse_zoom_and_drag_pan(tmp_path: Path) -> None:
    app = _build_image_app(tmp_path)
    try:
        service = app.service
        assert service.explorer_open_file(str(tmp_path / "sample.png")) is True
        assert app.run_frame(0.016) is True

        preview = service.explorer.explorer.image_preview
        assert preview is not None
        assert preview.zoom_mode == IMAGE_ZOOM_MODE_FIT
        assert preview.backdrop == IMAGE_BACKDROP_CHECKER

        widgets = layout(app.screen.get_size(), service)["widgets"]["explore"]
        assert widgets["image_canvas"] is not None
        assert widgets["image_zoom_in"] is not None
        assert widgets["image_zoom_out"] is not None
        assert widgets["image_zoom_reset"] is not None
        assert widgets["image_backdrop"] is not None
        assert widgets["image_source_toggle"] is None

        _post_click(widgets["image_zoom_in"].center)
        app.run_frame(0.016)
        assert preview.zoom_mode == IMAGE_ZOOM_MODE_MANUAL
        zoomed_level = preview.zoom_level
        assert zoomed_level > 1.0

        _post_click(widgets["image_zoom_in"].center)
        app.run_frame(0.016)
        assert preview.zoom_level > zoomed_level

        for _ in range(3):
            _post_click(widgets["image_zoom_in"].center)
            app.run_frame(0.016)

        canvas_center = widgets["image_canvas"].center
        pygame.event.post(
            pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=canvas_center)
        )
        pygame.event.post(
            pygame.event.Event(
                pygame.MOUSEMOTION,
                pos=(canvas_center[0] + 40, canvas_center[1] - 25),
                rel=(40, -25),
                buttons=(1, 0, 0),
            )
        )
        pygame.event.post(
            pygame.event.Event(
                pygame.MOUSEBUTTONUP,
                button=1,
                pos=(canvas_center[0] + 40, canvas_center[1] - 25),
            )
        )
        app.run_frame(0.016)
        assert preview.pan_x != 0.0 or preview.pan_y != 0.0

        _post_click(widgets["image_backdrop"].center)
        app.run_frame(0.016)
        assert preview.backdrop == IMAGE_BACKDROP_DARK

        _post_click(widgets["image_zoom_reset"].center)
        app.run_frame(0.016)
        assert preview.zoom_mode == IMAGE_ZOOM_MODE_FIT

        pygame.mouse.set_pos(canvas_center)
        pygame.event.post(pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=1))
        app.run_frame(0.016)
        assert preview.zoom_mode == IMAGE_ZOOM_MODE_MANUAL
    finally:
        pygame.quit()


def test_explore_image_keyboard_controls_svg_source_toggle_and_corrupt_fallback(
    tmp_path: Path,
) -> None:
    app = _build_image_app(tmp_path)
    try:
        service = app.service
        assert service.explorer_open_file(str(tmp_path / "icon.svg")) is True
        service.explorer.explorer.focus_area = "viewer"
        assert app.run_frame(0.016) is True

        preview = service.explorer.explorer.image_preview
        assert preview is not None
        assert preview.has_source is True
        assert service.explorer.explorer.is_previewing_image is True

        widgets = layout(app.screen.get_size(), service)["widgets"]["explore"]
        assert widgets["image_source_toggle"] is not None

        _post_key(pygame.K_EQUALS, "+")
        app.run_frame(0.016)
        assert preview.zoom_mode == IMAGE_ZOOM_MODE_MANUAL

        _post_key(pygame.K_1, "1")
        app.run_frame(0.016)
        assert preview.zoom_level == pytest.approx(1.0)

        _post_key(pygame.K_b, "B", mod=pygame.KMOD_SHIFT)
        app.run_frame(0.016)
        assert preview.backdrop == IMAGE_BACKDROP_DARK

        _post_key(pygame.K_b, "B", mod=pygame.KMOD_SHIFT)
        app.run_frame(0.016)
        assert preview.backdrop == IMAGE_BACKDROP_LIGHT

        # Plain 'b' navigates back instead of cycling the backdrop.
        service.select_panel("discover")
        service.select_panel("explore")
        service.explorer.explorer.focus_area = "viewer"
        app.run_frame(0.016)
        _post_key(pygame.K_b, "b")
        app.run_frame(0.016)
        assert service.workspace.active_panel == "discover"
        assert preview.backdrop == IMAGE_BACKDROP_LIGHT
        service.select_panel("explore")
        service.explorer.explorer.focus_area = "viewer"
        app.run_frame(0.016)

        _post_key(pygame.K_0, "0")
        app.run_frame(0.016)
        assert preview.zoom_mode == IMAGE_ZOOM_MODE_FIT

        _post_key(pygame.K_v, "v")
        app.run_frame(0.016)
        assert service.explorer.explorer.is_previewing_image is False
        assert preview.show_source is True

        widgets = layout(app.screen.get_size(), service)["widgets"]["explore"]
        assert widgets["image_source_toggle"] is not None
        _post_click(widgets["image_source_toggle"].center)
        app.run_frame(0.016)
        assert service.explorer.explorer.is_previewing_image is True
        assert preview.show_source is False

        _post_key(pygame.K_LEFT)
        app.run_frame(0.016)
        assert service.explorer.explorer.focus_area == "tree"

        assert service.explorer_open_file(str(tmp_path / "broken.png")) is False
        assert app.run_frame(0.016) is True
        assert service.explorer.explorer.unavailable_file == "broken.png"
        assert service.explorer.explorer.image_preview is None
    finally:
        pygame.quit()
