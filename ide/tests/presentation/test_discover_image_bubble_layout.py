from pathlib import Path

import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.workspace import SystemStats
from dandy_ide.infrastructure.file.repository import FileDocumentRepository
from dandy_ide.infrastructure.file.tree import DiskFileTreeRepository
from dandy_ide.infrastructure.noop_runners import NoopAgentRunner, NoopBotRunner
from dandy_ide.presentation.workspace_app import WorkspaceApp


class _FakeStatsRepo:
    def read(self) -> SystemStats:
        return SystemStats()


def _write_png(path: Path, width: int, height: int, color: tuple[int, int, int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    surface = pygame.Surface((width, height))
    surface.fill(color)
    pygame.image.save(surface, str(path))


def _make_app(tmp_path: Path) -> tuple[WorkspaceApp, IdeService]:
    service = IdeService(
        project_root=tmp_path,
        stats_repository=_FakeStatsRepo(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=NoopAgentRunner(),
        bot_runner=NoopBotRunner(),
    )
    app = WorkspaceApp(size=(1440, 900), fps=0, service=service)
    return app, service


def test_discover_user_image_bubble_matches_max_image_width_and_uniform_margins(
    tmp_path: Path,
) -> None:
    app, service = _make_app(tmp_path)
    try:
        img_narrow = '.dandy/attachments/narrow.png'
        img_wide = '.dandy/attachments/wide.png'
        _write_png(tmp_path / img_narrow, 180, 100, (90, 140, 220))
        _write_png(tmp_path / img_wide, 240, 120, (220, 140, 90))

        service.select_panel('discover')
        chat = service.discover.library.create_chat('Image Margins')
        chat.add_user_message('', image_paths=(img_narrow, img_wide), now=1.0)
        service.select_discover_chat(chat.id)
        service.tick(1.0)
        app.run_frame(0.016)
        assert app._last_layout is not None

        discover_widgets = app._last_layout['widgets']['discover']
        bubbles = discover_widgets['user_message_rects']
        assert len(bubbles) == 1
        bubble = bubbles[0]

        image_rects = [
            rect
            for link, rect in discover_widgets['link_buttons']
            if link.target in (img_narrow, img_wide)
        ]
        assert len(image_rects) == 2
        first_img, second_img = image_rects

        horiz_margin = first_img.left - bubble.left
        assert horiz_margin == 12
        assert bubble.right - second_img.right == horiz_margin
        assert bubble.width == second_img.width + 2 * horiz_margin
        assert second_img.top - first_img.bottom == horiz_margin
        assert first_img.top - bubble.top == horiz_margin
        assert bubble.bottom - second_img.bottom == horiz_margin
    finally:
        app.presenter.release()


def test_discover_user_image_bubble_with_text_respects_user_width_cap(tmp_path: Path) -> None:
    app, service = _make_app(tmp_path)
    try:
        img_path = '.dandy/attachments/small.png'
        _write_png(tmp_path / img_path, 160, 120, (120, 180, 140))

        service.select_panel('discover')
        chat = service.discover.library.create_chat('Text Plus Image')
        chat.add_user_message(
            'Here is a fairly long user prompt alongside a small image attachment '
            'so wrapping happens cleanly within the user bubble cap.',
            image_paths=(img_path,),
            now=1.0,
        )
        service.select_discover_chat(chat.id)
        service.tick(1.0)
        app.run_frame(0.016)
        assert app._last_layout is not None

        discover_widgets = app._last_layout['widgets']['discover']
        messages_area = discover_widgets['messages_area']
        content_width = max(80, messages_area.width - 10)
        max_user_bubble_width = max(80, int(content_width * 0.78))
        bubble = discover_widgets['user_message_rects'][0]
        assert bubble.width <= max_user_bubble_width
    finally:
        app.presenter.release()
