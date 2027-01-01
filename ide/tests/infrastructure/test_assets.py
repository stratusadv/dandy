import pygame
import pytest

from dandy_ide.infrastructure.assets import load_window_icon


@pytest.fixture
def graphics():
    pygame.init()
    yield
    pygame.quit()


def test_window_icon_loads_at_full_size(graphics):
    icon = load_window_icon()
    assert icon.get_size() == (256, 256)
    assert icon.get_flags() & pygame.SRCALPHA
