from dataclasses import dataclass
from pathlib import Path

import pygame

from dandy_ide.infrastructure.scale import scaled_pixel

FONT_DIRECTORY = Path(__file__).resolve().parents[1] / 'assets' / 'fonts'
MAIN_FONT_FILENAME = 'IosevkaNerdFontMono-Regular.ttf'
SEMIBOLD_FONT_FILENAME = 'IosevkaNerdFontMono-SemiBold.ttf'
BUNDLED_FONT_FAMILY = 'Iosevka Mono'
FALLBACK_FONT_FAMILIES = 'monospace'


@dataclass(frozen=True)
class BundledFontFaces:
    regular: str
    semibold: str
    italic: str | None = None
    semibold_italic: str | None = None
    monospace: bool = True


BUNDLED_FONT_FAMILIES: dict[str, BundledFontFaces] = {
    'Iosevka Mono': BundledFontFaces(
        regular=MAIN_FONT_FILENAME, semibold=SEMIBOLD_FONT_FILENAME, monospace=True
    ),
    'JetBrains Mono': BundledFontFaces(
        regular='JetBrainsMono-Regular.ttf',
        semibold='JetBrainsMono-SemiBold.ttf',
        italic='JetBrainsMono-Italic.ttf',
        semibold_italic='JetBrainsMono-SemiBoldItalic.ttf',
        monospace=True,
    ),
    'Fira Code': BundledFontFaces(
        regular='FiraCode-Regular.ttf', semibold='FiraCode-SemiBold.ttf', monospace=True
    ),
    'IBM Plex Mono': BundledFontFaces(
        regular='IBMPlexMono-Regular.ttf',
        semibold='IBMPlexMono-SemiBold.ttf',
        italic='IBMPlexMono-Italic.ttf',
        semibold_italic='IBMPlexMono-SemiBoldItalic.ttf',
        monospace=True,
    ),
    'Inter': BundledFontFaces(
        regular='Inter-Regular.ttf',
        semibold='Inter-SemiBold.ttf',
        italic='Inter-Italic.ttf',
        semibold_italic='Inter-SemiBoldItalic.ttf',
        monospace=False,
    ),
    'IBM Plex Sans': BundledFontFaces(
        regular='IBMPlexSans-Regular.ttf',
        semibold='IBMPlexSans-SemiBold.ttf',
        italic='IBMPlexSans-Italic.ttf',
        semibold_italic='IBMPlexSans-SemiBoldItalic.ttf',
        monospace=False,
    ),
    'Plus Jakarta Sans': BundledFontFaces(
        regular='PlusJakartaSans-Regular.ttf',
        semibold='PlusJakartaSans-SemiBold.ttf',
        italic='PlusJakartaSans-Italic.ttf',
        semibold_italic='PlusJakartaSans-SemiBoldItalic.ttf',
        monospace=False,
    ),
}

SYSTEM_FONT_FAMILIES: dict[str, str] = {
    'System Sans': 'dejavusans,inter,liberationsans,notosans,ubuntu,sans',
    'System Mono': 'dejavusansmono,jetbrainsmono,firacode,liberationmono,monospace',
    'System Serif': 'dejavuserif,liberationserif,notoserif,serif',
}
MINIMUM_FONT_PIXEL_SIZE = 6


def font_pixel_size(size: int, scale: float = 1.0) -> int:
    return max(MINIMUM_FONT_PIXEL_SIZE, scaled_pixel(size, scale))


def _load_bundled_faces(
    faces: BundledFontFaces, pixel_size: int, *, bold: bool, italic: bool
) -> pygame.font.Font:
    semibold_italic_path = FONT_DIRECTORY / faces.semibold_italic if faces.semibold_italic else None
    italic_path = FONT_DIRECTORY / faces.italic if faces.italic else None
    semibold_path = FONT_DIRECTORY / faces.semibold
    regular_path = FONT_DIRECTORY / faces.regular

    if bold and italic and semibold_italic_path is not None and semibold_italic_path.exists():
        return pygame.font.Font(str(semibold_italic_path), pixel_size)
    if bold and semibold_path.exists():
        loaded = pygame.font.Font(str(semibold_path), pixel_size)
        if italic:
            loaded.set_italic(True)
        return loaded
    if italic and not bold and italic_path is not None and italic_path.exists():
        return pygame.font.Font(str(italic_path), pixel_size)
    if regular_path.exists():
        loaded = pygame.font.Font(str(regular_path), pixel_size)
        if bold:
            loaded.set_bold(True)
        if italic:
            loaded.set_italic(True)
        return loaded
    fallback = FALLBACK_FONT_FAMILIES if faces.monospace else SYSTEM_FONT_FAMILIES['System Sans']
    return pygame.font.SysFont(fallback, pixel_size, bold=bold, italic=italic)


def load_font(
    size: int,
    scale: float = 1.0,
    *,
    bold: bool = False,
    italic: bool = False,
    family: str = BUNDLED_FONT_FAMILY,
) -> pygame.font.Font:
    # upstream-bug: caching Font objects across a pygame.quit()/init() cycle corrupts SDL_ttf — the
    # cached face's finalizer runs after TTF_Quit, and every font built by the next session then
    # raises "Invalid font (font module quit since font created)". Fonts are built once per renderer,
    # so there is nothing to win here; glyph surfaces are cached instead (see widgets/pygame_renderer).
    # measured: SDL_ttf synthetic set_bold(True) smears condensed Iosevka Regular horizontally and
    # makes small text hard to read; use dedicated static SemiBold/Italic faces whenever bundled.
    pixel_size = font_pixel_size(size, scale)
    normalized_family = family.strip() if family else BUNDLED_FONT_FAMILY
    bundled = BUNDLED_FONT_FAMILIES.get(normalized_family)
    if bundled is not None:
        return _load_bundled_faces(bundled, pixel_size, bold=bold, italic=italic)
    sys_family = SYSTEM_FONT_FAMILIES.get(normalized_family, normalized_family)
    return pygame.font.SysFont(sys_family, pixel_size, bold=bold, italic=italic)
