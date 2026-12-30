from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import struct
from weakref import WeakKeyDictionary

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

# verified-live: WeakKeyDictionary holds only metadata while a Font is alive so Font objects are
# never kept across pygame.quit()/init() cycles (avoids SDL_ttf finalizer corruption).
_LIVE_FONT_METADATA: WeakKeyDictionary[pygame.font.Font, tuple[Path, int]] = WeakKeyDictionary()


@lru_cache(maxsize=32)
def _parse_ttf_codepoints(ttf_path: Path) -> frozenset[int]:
    try:
        data = ttf_path.read_bytes()
    except OSError:
        return frozenset()
    if len(data) < 12:
        return frozenset()
    table_count = struct.unpack_from('>H', data, 4)[0]
    cmap_offset: int | None = None
    for index in range(table_count):
        record_offset = 12 + index * 16
        if record_offset + 16 > len(data):
            break
        if data[record_offset : record_offset + 4] == b'cmap':
            cmap_offset = struct.unpack_from('>I', data, record_offset + 8)[0]
            break
    if cmap_offset is None or cmap_offset + 4 > len(data):
        return frozenset()
    subtable_count = struct.unpack_from('>H', data, cmap_offset + 2)[0]
    codepoints: set[int] = set()
    for index in range(subtable_count):
        rec_offset = cmap_offset + 4 + index * 8
        if rec_offset + 8 > len(data):
            break
        _platform_id, _encoding_id, sub_rel = struct.unpack_from('>HHI', data, rec_offset)
        sub_offset = cmap_offset + sub_rel
        if sub_offset + 2 > len(data):
            continue
        fmt = struct.unpack_from('>H', data, sub_offset)[0]
        if fmt == 4 and sub_offset + 14 <= len(data):
            seg_count = struct.unpack_from('>H', data, sub_offset + 6)[0] // 2
            end_offset = sub_offset + 14
            start_offset = end_offset + 2 * seg_count + 2
            if start_offset + 2 * seg_count > len(data):
                continue
            for seg in range(seg_count):
                end_code = struct.unpack_from('>H', data, end_offset + 2 * seg)[0]
                start_code = struct.unpack_from('>H', data, start_offset + 2 * seg)[0]
                if start_code != 0xFFFF and start_code <= end_code:
                    codepoints.update(range(start_code, end_code + 1))
        elif fmt == 12 and sub_offset + 16 <= len(data):
            group_count = struct.unpack_from('>I', data, sub_offset + 12)[0]
            groups_offset = sub_offset + 16
            if groups_offset + group_count * 12 > len(data):
                continue
            for group_index in range(group_count):
                entry_offset = groups_offset + group_index * 12
                start_code, end_code, _glyph = struct.unpack_from('>III', data, entry_offset)
                if start_code <= end_code:
                    codepoints.update(range(start_code, end_code + 1))
    return frozenset(codepoints)


def bundled_fallback_font_path() -> Path:
    return FONT_DIRECTORY / MAIN_FONT_FILENAME


def bundled_fallback_codepoints() -> frozenset[int]:
    return _parse_ttf_codepoints(bundled_fallback_font_path())


def font_supported_codepoints(font: pygame.font.Font) -> frozenset[int] | None:
    meta = _LIVE_FONT_METADATA.get(font)
    if meta is None:
        return None
    return _parse_ttf_codepoints(meta[0])


def load_fallback_font_for(font: pygame.font.Font) -> pygame.font.Font | None:
    fallback_path = bundled_fallback_font_path()
    if not fallback_path.exists():
        return None
    meta = _LIVE_FONT_METADATA.get(font)
    if meta is not None and meta[0] == fallback_path:
        return None
    pixel_size = meta[1] if meta is not None else max(MINIMUM_FONT_PIXEL_SIZE, font.get_height())
    loaded = pygame.font.Font(str(fallback_path), pixel_size)
    _LIVE_FONT_METADATA[loaded] = (fallback_path, pixel_size)
    return loaded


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
        loaded = pygame.font.Font(str(semibold_italic_path), pixel_size)
        _LIVE_FONT_METADATA[loaded] = (semibold_italic_path, pixel_size)
        return loaded
    if bold and semibold_path.exists():
        loaded = pygame.font.Font(str(semibold_path), pixel_size)
        if italic:
            loaded.set_italic(True)
        _LIVE_FONT_METADATA[loaded] = (semibold_path, pixel_size)
        return loaded
    if italic and not bold and italic_path is not None and italic_path.exists():
        loaded = pygame.font.Font(str(italic_path), pixel_size)
        _LIVE_FONT_METADATA[loaded] = (italic_path, pixel_size)
        return loaded
    if regular_path.exists():
        loaded = pygame.font.Font(str(regular_path), pixel_size)
        if bold:
            loaded.set_bold(True)
        if italic:
            loaded.set_italic(True)
        _LIVE_FONT_METADATA[loaded] = (regular_path, pixel_size)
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
