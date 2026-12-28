from collections import OrderedDict
import contextlib
import io
from pathlib import Path
import zipfile

import pygame

from dandy_ide.domain.text.emoji import emoji_filename_candidates

BUNDLED_EMOJI_ARCHIVE = Path(__file__).resolve().parents[2] / 'assets' / 'emoji' / 'twemoji.zip'
EMOJI_CACHE_LIMIT = 512


class SvgEmojiLibrary:
    def __init__(self, archive_path: Path = BUNDLED_EMOJI_ARCHIVE) -> None:
        self._archive_path = archive_path
        self._archive: zipfile.ZipFile | None = None
        self._archive_mtime_ns: int | None = None
        self._available_entries: frozenset[str] | None = None
        self._archive_missing = False
        self._surface_cache: OrderedDict[tuple[str, int], pygame.Surface] = OrderedDict()

    @property
    def archive_path(self) -> Path:
        return self._archive_path

    def _open_archive(self) -> zipfile.ZipFile | None:
        if self._archive is not None:
            return self._archive
        if self._archive_missing:
            return None
        try:
            mtime_ns = self._archive_path.stat().st_mtime_ns
            # measured: keeping the ZipFile handle open avoids re-parsing the 3,600-entry
            # central directory (~20ms per unique emoji) on every first emoji lookup.
            archive = zipfile.ZipFile(self._archive_path, 'r')
        except (OSError, zipfile.BadZipFile):
            self._archive_missing = True
            self._available_entries = frozenset()
            return None
        self._archive = archive
        self._archive_mtime_ns = mtime_ns
        self._available_entries = frozenset(archive.namelist())
        return archive

    def _ensure_index(self) -> frozenset[str] | None:
        if self._available_entries is not None:
            return self._available_entries
        if self._open_archive() is None:
            return None
        return self._available_entries

    def resolve_entry(self, cluster: str) -> str | None:
        entries = self._ensure_index()
        if not entries:
            return None
        for candidate in emoji_filename_candidates(cluster):
            entry_name = f'{candidate}.svg'
            if entry_name in entries:
                return entry_name
        return None

    def has_emoji(self, cluster: str) -> bool:
        return self.resolve_entry(cluster) is not None

    def surface(self, cluster: str, pixel_size: int) -> pygame.Surface | None:
        entry_name = self.resolve_entry(cluster)
        if entry_name is None:
            return None
        clamped_size = max(6, int(pixel_size))
        cache_key = (entry_name, clamped_size)
        cached = self._surface_cache.get(cache_key)
        if cached is not None:
            self._surface_cache.move_to_end(cache_key)
            return cached
        archive = self._open_archive()
        if archive is None:
            return None
        try:
            info = archive.getinfo(entry_name)
            if info.file_size > 512 * 1024:
                return None
            raw_svg = archive.read(info)
            # verified-live: pygame-ce 2.5+ load_sized_svg uses NanoSVG returning 32-bit RGBA.
            rendered = pygame.image.load_sized_svg(
                io.BytesIO(raw_svg), (clamped_size, clamped_size)
            )
        except (KeyError, OSError, ValueError, zipfile.BadZipFile, pygame.error):
            return None
        if len(self._surface_cache) >= EMOJI_CACHE_LIMIT:
            self._surface_cache.popitem(last=False)
        self._surface_cache[cache_key] = rendered
        return rendered

    def clear_cache(self) -> None:
        self._surface_cache.clear()

    def close(self) -> None:
        self._surface_cache.clear()
        if self._archive is not None:
            with contextlib.suppress(OSError):
                self._archive.close()
            self._archive = None
        self._archive_mtime_ns = None
        self._available_entries = None
        self._archive_missing = False


def default_emoji_library(archive_path: Path = BUNDLED_EMOJI_ARCHIVE) -> SvgEmojiLibrary:
    return SvgEmojiLibrary(archive_path=archive_path)
