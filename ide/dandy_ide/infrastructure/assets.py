from pathlib import Path

import pygame

LOGO_DIRECTORY = Path(__file__).resolve().parents[1] / 'assets' / 'logos'
WINDOW_ICON_FILENAME = 'dandy_icon_256.png'


def load_window_icon() -> pygame.Surface:
    return pygame.image.load(str(LOGO_DIRECTORY / WINDOW_ICON_FILENAME))
