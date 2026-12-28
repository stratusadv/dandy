import io
import json
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

import pygame

from dandy_ide.domain.icons import (
    IconManifest,
    merge_icon_manifests,
    normalize_icon_name,
    parse_icon_manifest,
    resolve_icon_alias,
    resolve_svg_tokens,
)
from dandy_ide.domain.theme import DEFAULT_THEME, Theme
from dandy_ide.infrastructure.state_paths import icons_directory

BUNDLED_ICONS_DIRECTORY = Path(__file__).resolve().parents[2] / 'assets' / 'icons'
MANIFEST_FILENAME = 'icons.json'
ICON_CACHE_LIMIT = 512
ROTATION_BASE_CACHE_LIMIT = 128

_SurfaceCacheKey = tuple[
    str,
    int,
    int,
    tuple[int, int, int],
    str,
    tuple[tuple[str, tuple[int, int, int]], ...],
    tuple[tuple[str, tuple[int, int, int] | str], ...],
]


@dataclass(frozen=True)
class IconDescriptor:
    name: str
    path: Path
    source: str
    category: str
    default_role: str


class SvgIconLibrary:
    def __init__(
        self,
        search_roots: tuple[Path, ...] | None = None,
        *,
        bundled_root: Path = BUNDLED_ICONS_DIRECTORY,
    ) -> None:
        self._bundled_root = bundled_root.resolve()
        roots = (
            search_roots if search_roots is not None else (icons_directory(), self._bundled_root)
        )
        self._search_roots: tuple[Path, ...] = tuple(root.resolve() for root in roots)
        self._manifest: IconManifest = IconManifest()
        self._icon_paths: dict[str, list[Path]] = {}
        self._icon_sources: dict[str, str] = {}
        self._svg_text_cache: dict[Path, tuple[int, str]] = {}
        self._surface_cache: OrderedDict[_SurfaceCacheKey, pygame.Surface] = OrderedDict()
        self._fast_surface_cache: dict[
            tuple[str, int | tuple[int, int], tuple[int, int, int] | None, str], pygame.Surface
        ] = {}
        self._rotation_base_cache: OrderedDict[_SurfaceCacheKey, pygame.Surface] = OrderedDict()
        self.reload()

    @property
    def search_roots(self) -> tuple[Path, ...]:
        return self._search_roots

    @property
    def manifest(self) -> IconManifest:
        return self._manifest

    def reload(self) -> None:
        manifests_low_to_high: list[IconManifest] = []
        icon_paths: dict[str, list[Path]] = {}
        icon_sources: dict[str, str] = {}

        for root in reversed(self._search_roots):
            if not root.is_dir():
                continue
            manifest_path = root / MANIFEST_FILENAME
            if manifest_path.is_file():
                parsed = self._read_manifest(manifest_path)
                if parsed is not None:
                    manifests_low_to_high.append(parsed)

        for root in self._search_roots:
            if not root.is_dir():
                continue
            resolved_root = root.resolve()
            source_label = 'bundled' if root == self._bundled_root else 'override'
            for svg_path in sorted(root.rglob('*.svg')):
                if svg_path.is_symlink() or not svg_path.is_file():
                    continue
                try:
                    if not svg_path.resolve().is_relative_to(resolved_root):
                        continue
                except OSError:
                    continue
                relative = svg_path.relative_to(root).as_posix()
                try:
                    icon_name = normalize_icon_name(relative)
                except ValueError:
                    continue
                candidates = icon_paths.setdefault(icon_name, [])
                if svg_path not in candidates:
                    candidates.append(svg_path)
                if icon_name not in icon_sources:
                    icon_sources[icon_name] = source_label

        self._manifest = merge_icon_manifests(*manifests_low_to_high)
        self._icon_paths = icon_paths
        self._icon_sources = icon_sources
        self._svg_text_cache.clear()
        self.clear_cache()

    def clear_cache(self) -> None:
        self._surface_cache.clear()
        self._fast_surface_cache.clear()
        self._rotation_base_cache.clear()

    def has_icon(self, name: str) -> bool:
        try:
            resolved_name = resolve_icon_alias(name, self._manifest)
        except ValueError:
            return False
        return resolved_name in self._icon_paths

    def source_path(self, name: str) -> Path | None:
        try:
            resolved_name = resolve_icon_alias(name, self._manifest)
        except ValueError:
            return None
        candidates = self._icon_paths.get(resolved_name)
        return candidates[0] if candidates else None

    def default_role(self, name: str, fallback: str = 'muted') -> str:
        try:
            normalized = normalize_icon_name(name)
        except ValueError:
            return fallback
        if normalized in self._manifest.roles:
            return self._manifest.roles[normalized]
        resolved_name = resolve_icon_alias(normalized, self._manifest)
        return self._manifest.roles.get(resolved_name, fallback)

    def list_icons(self, category: str | None = None) -> tuple[str, ...]:
        names = sorted(self._icon_paths.keys())
        if category is None:
            return tuple(names)
        prefix = f'{category.strip("/")}/'
        return tuple(icon_name for icon_name in names if icon_name.startswith(prefix))

    def descriptors(self, category: str | None = None) -> tuple[IconDescriptor, ...]:
        result: list[IconDescriptor] = []
        for icon_name in self.list_icons(category=category):
            candidates = self._icon_paths[icon_name]
            category_name = icon_name.split('/', 1)[0] if '/' in icon_name else 'root'
            result.append(
                IconDescriptor(
                    name=icon_name,
                    path=candidates[0],
                    source=self._icon_sources.get(icon_name, 'bundled'),
                    category=category_name,
                    default_role=self.default_role(icon_name),
                )
            )
        return tuple(result)

    def surface(
        self,
        name: str,
        size: int | tuple[int, int],
        color: tuple[int, int, int] | None = None,
        *,
        theme: Theme = DEFAULT_THEME,
        tokens: dict[str, tuple[int, int, int] | str] | None = None,
        angle: float = 0.0,
    ) -> pygame.Surface | None:
        fast_key: tuple[str, int | tuple[int, int], tuple[int, int, int] | None, str] | None = None
        if tokens is None and angle == 0.0 and not theme.overrides:
            fast_key = (name, size, color, theme.mode)
            fast_hit = self._fast_surface_cache.get(fast_key)
            if fast_hit is not None:
                return fast_hit

        try:
            normalized_name = normalize_icon_name(name)
        except ValueError:
            return None
        resolved_name = resolve_icon_alias(normalized_name, self._manifest)
        candidates = self._icon_paths.get(resolved_name)
        if not candidates:
            return None

        if isinstance(size, int):
            width = max(1, size)
            height = max(1, size)
        else:
            width = max(1, int(size[0]))
            height = max(1, int(size[1]))

        primary_color = (
            color
            if color is not None
            else theme.color(self.default_role(normalized_name, fallback='text'))
        )
        merged_tokens = self._merge_tokens(normalized_name, resolved_name, tokens)
        frozen_tokens = tuple(sorted(merged_tokens.items())) if merged_tokens else ()

        normalized_angle = angle % 360.0
        if normalized_angle != 0.0:
            # Supersample 2x once and rotozoom so spinning icons avoid per-frame SVG parsing (measured).
            base_key: _SurfaceCacheKey = (
                resolved_name,
                width * 2,
                height * 2,
                primary_color,
                theme.mode,
                tuple(sorted(theme.overrides.items())) if theme.overrides else (),
                frozen_tokens,
            )
            base_surface = self._get_or_rasterize(
                self._rotation_base_cache,
                ROTATION_BASE_CACHE_LIMIT,
                base_key,
                candidates,
                (width * 2, height * 2),
                primary_color,
                theme,
                merged_tokens,
            )
            if base_surface is None:
                return None
            return pygame.transform.rotozoom(base_surface, -normalized_angle, 0.5)

        cache_key: _SurfaceCacheKey = (
            resolved_name,
            width,
            height,
            primary_color,
            theme.mode,
            tuple(sorted(theme.overrides.items())) if theme.overrides else (),
            frozen_tokens,
        )
        rendered = self._get_or_rasterize(
            self._surface_cache,
            ICON_CACHE_LIMIT,
            cache_key,
            candidates,
            (width, height),
            primary_color,
            theme,
            merged_tokens,
        )
        if fast_key is not None and rendered is not None:
            if len(self._fast_surface_cache) >= ICON_CACHE_LIMIT:
                self._fast_surface_cache.clear()
            self._fast_surface_cache[fast_key] = rendered
        return rendered

    def _merge_tokens(
        self,
        requested_name: str,
        resolved_name: str,
        caller_tokens: dict[str, tuple[int, int, int] | str] | None,
    ) -> dict[str, tuple[int, int, int] | str] | None:
        manifest_tokens = self._manifest.tokens.get(requested_name) or self._manifest.tokens.get(
            resolved_name
        )
        if not manifest_tokens and not caller_tokens:
            return None
        merged: dict[str, tuple[int, int, int] | str] = {}
        if manifest_tokens:
            merged.update(manifest_tokens)
        if caller_tokens:
            merged.update(caller_tokens)
        return merged

    def _get_or_rasterize(
        self,
        cache: OrderedDict[_SurfaceCacheKey, pygame.Surface],
        limit: int,
        cache_key: _SurfaceCacheKey,
        candidates: list[Path],
        pixel_size: tuple[int, int],
        primary_color: tuple[int, int, int],
        theme: Theme,
        token_colors: dict[str, tuple[int, int, int] | str] | None,
    ) -> pygame.Surface | None:
        cached = cache.get(cache_key)
        if cached is not None:
            cache.move_to_end(cache_key)
            return cached

        for svg_path in candidates:
            rendered = self._rasterize_file(
                svg_path, pixel_size, primary_color, theme, token_colors
            )
            if rendered is not None:
                if len(cache) >= limit:
                    cache.popitem(last=False)
                cache[cache_key] = rendered
                return rendered
        return None

    def _rasterize_file(
        self,
        svg_path: Path,
        pixel_size: tuple[int, int],
        primary_color: tuple[int, int, int],
        theme: Theme,
        token_colors: dict[str, tuple[int, int, int] | str] | None,
    ) -> pygame.Surface | None:
        raw_svg = self._read_svg_text(svg_path)
        if raw_svg is None:
            return None
        themed_svg = resolve_svg_tokens(
            raw_svg, primary_color, theme=theme, token_colors=token_colors
        )
        try:
            # verified-live: pygame-ce 2.5+ exposes native NanoSVG load_sized_svg returning RGBA Surface.
            return pygame.image.load_sized_svg(io.BytesIO(themed_svg.encode('utf-8')), pixel_size)
        except (pygame.error, OSError, ValueError):
            return None

    def _read_svg_text(self, svg_path: Path) -> str | None:
        try:
            stat = svg_path.stat()
        except OSError:
            return None
        if stat.st_size > 1_048_576:
            return None
        cached = self._svg_text_cache.get(svg_path)
        if cached is not None and cached[0] == stat.st_mtime_ns:
            return cached[1]
        try:
            text = svg_path.read_text(encoding='utf-8')
        except OSError:
            return None
        self._svg_text_cache[svg_path] = (stat.st_mtime_ns, text)
        return text

    def _read_manifest(self, manifest_path: Path) -> IconManifest | None:
        try:
            if manifest_path.stat().st_size > 1_048_576:
                return None
            payload = json.loads(manifest_path.read_text(encoding='utf-8'))
        except (OSError, json.JSONDecodeError):
            return None
        if not isinstance(payload, dict):
            return None
        try:
            return parse_icon_manifest(payload)
        except ValueError:
            return None


def default_icon_library(base_directory: str | Path | None = None) -> SvgIconLibrary:
    if base_directory is None:
        roots = (icons_directory(), BUNDLED_ICONS_DIRECTORY)
    else:
        roots = (icons_directory(base_directory), icons_directory(), BUNDLED_ICONS_DIRECTORY)
    return SvgIconLibrary(search_roots=roots, bundled_root=BUNDLED_ICONS_DIRECTORY)
