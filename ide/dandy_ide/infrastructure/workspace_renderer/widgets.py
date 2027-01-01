from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pygame

from dandy_ide.domain.highlight import PLAIN, Token
from dandy_ide.domain.keymap import Keymap
from dandy_ide.domain.text.emoji import iter_grapheme_spans, split_emoji_runs
from dandy_ide.domain.theme import DEFAULT_THEME, Theme
from dandy_ide.infrastructure.emoji import SvgEmojiLibrary, default_emoji_library
from dandy_ide.infrastructure.fonts import (
    bundled_fallback_codepoints,
    font_supported_codepoints,
    load_fallback_font_for,
)
from dandy_ide.infrastructure.icons import SvgIconLibrary, default_icon_library
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    CopyTarget,
    ScrollbarHandle,
    SelectableDocumentGeometry,
    TextViewportMetrics,
)
from dandy_ide.infrastructure.scale import scaled_pixel
from dandy_ide.infrastructure.workspace_renderer.constants import INDICATOR_DOT_RADIUS_PX
from dandy_ide.infrastructure.workspace_renderer.constants import (
    BORDER_RADIUS,
    ICON_BUTTON_PX,
    ICON_MICRO_PX,
)
from dandy_ide.infrastructure.workspace_renderer.image_cache import ImageSurfaceCache
from dandy_ide.infrastructure.workspace_renderer.laser_caret import (
    LaserCaretTracker,
    draw_laser_caret_beam,
)
from dandy_ide.infrastructure.workspace_renderer.message_blocks import (
    InlineParseMessageBlocks,
    MessageBlockSource,
)

if TYPE_CHECKING:
    from dandy_ide.domain.text.ui_selection import UiTextSelection

RENDER_CACHE_LIMIT = 2048
FIT_CACHE_LIMIT = 1024
WRAP_CACHE_LIMIT = 512
PARAGRAPH_WRAP_CACHE_LIMIT = 4096
HAIRLINE_WIDTH = 1
EDGE_STROKE_WIDTH = 2
_PRINTABLE_ASCII = ''.join(chr(code) for code in range(32, 127))


@dataclass(frozen=True)
class _FontMetrics:
    space_width: int
    ellipsis_width: int
    ascii_advance: int | None
    char_metrics: dict[str, tuple[int, int]]


def _nearest_grapheme_index(
    painter: Painter, font: pygame.font.Font, line_text: str, target_x: int
) -> int:
    if not line_text or target_x <= 0:
        return 0
    spans = iter_grapheme_spans(line_text)
    previous_width = 0
    for start_index, end_index in spans:
        width = painter._measure_text(font, line_text[:end_index])
        midpoint = (previous_width + width) * 0.5
        if target_x < midpoint:
            return start_index
        previous_width = width
    return len(line_text)


@dataclass(frozen=True)
class ActiveFieldHitbox:
    """Screen-space geometry of the currently focused text input for mouse editing."""

    field_name: str
    rect: pygame.Rect
    text: str
    font: pygame.font.Font
    text_left: int
    scroll_x: int = 0
    window_start: int = 0
    window_text: str = ''
    multiline: bool = False
    top_offset: int = 0
    line_height: int = 16
    visible_lines: tuple[tuple[str, int, int], ...] = ()

    def index_at_point(self, painter: Painter, position: tuple[int, int]) -> int:
        click_x, click_y = position
        if not self.multiline:
            local_x = (click_x - self.text_left) + self.scroll_x
            local_index = _nearest_grapheme_index(painter, self.font, self.window_text, local_x)
            return max(0, min(len(self.text), self.window_start + local_index))
        if not self.visible_lines:
            return 0
        row_index = (click_y - self.top_offset) // max(1, self.line_height)
        clamped_row = max(0, min(len(self.visible_lines) - 1, row_index))
        line_text, start_index, end_index = self.visible_lines[clamped_row]
        local_x = click_x - self.text_left
        local_index = _nearest_grapheme_index(painter, self.font, line_text, local_x)
        return max(start_index, min(end_index, start_index + local_index))


def _probe_font_metrics(font: pygame.font.Font) -> _FontMetrics:
    space_width = max(4, font.size(' ')[0])
    ellipsis_width = font.size('...')[0]
    candidate_advance = font.size('M')[0]
    ascii_advance: int | None = None
    if (
        candidate_advance > 0
        and font.size(_PRINTABLE_ASCII)[0] == len(_PRINTABLE_ASCII) * candidate_advance
    ):
        ascii_metrics = font.metrics(_PRINTABLE_ASCII)
        if len(ascii_metrics) == len(_PRINTABLE_ASCII) and all(
            entry is not None and entry[4] == candidate_advance for entry in ascii_metrics
        ):
            ascii_advance = candidate_advance
    return _FontMetrics(
        space_width=space_width,
        ellipsis_width=ellipsis_width,
        ascii_advance=ascii_advance,
        char_metrics={},
    )


def _glyph_extent(font: pygame.font.Font, metrics: _FontMetrics, character: str) -> tuple[int, int]:
    entry = metrics.char_metrics.get(character)
    if entry is not None:
        return entry
    glyph_metrics = font.metrics(character)
    if glyph_metrics and glyph_metrics[0] is not None:
        _minx, maxx, _miny, _maxy, advance = glyph_metrics[0]
        entry = (advance, max(advance, maxx))
    else:
        width = font.size(character)[0]
        entry = (width, width)
    metrics.char_metrics[character] = entry
    return entry


class Painter:
    def __init__(
        self,
        surface: pygame.Surface,
        font: pygame.font.Font,
        small_font: pygame.font.Font,
        scale: float = 1.0,
        theme: Theme = DEFAULT_THEME,
        icons: SvgIconLibrary | None = None,
        emoji: SvgEmojiLibrary | None = None,
        *,
        hint_font: pygame.font.Font | None = None,
        small_bold_font: pygame.font.Font | None = None,
        small_italic_font: pygame.font.Font | None = None,
        small_bold_italic_font: pygame.font.Font | None = None,
        heading_font: pygame.font.Font | None = None,
        subheading_font: pygame.font.Font | None = None,
        code_font: pygame.font.Font | None = None,
        message_blocks: MessageBlockSource | None = None,
    ) -> None:
        self.surface = surface
        self.font = font
        self.small_font = small_font
        self.hint_font: pygame.font.Font = hint_font if hint_font is not None else small_font
        self.small_bold_font: pygame.font.Font = (
            small_bold_font if small_bold_font is not None else small_font
        )
        self.small_italic_font: pygame.font.Font = (
            small_italic_font if small_italic_font is not None else small_font
        )
        self.small_bold_italic_font: pygame.font.Font = (
            small_bold_italic_font if small_bold_italic_font is not None else self.small_bold_font
        )
        self.heading_font: pygame.font.Font = heading_font if heading_font is not None else font
        self.subheading_font: pygame.font.Font = (
            subheading_font if subheading_font is not None else font
        )
        self.code_font: pygame.font.Font = code_font if code_font is not None else small_font
        self.scale = scale
        self.theme = theme
        self.keymap: Keymap = Keymap()
        self.icons: SvgIconLibrary = icons if icons is not None else default_icon_library()
        self.emoji: SvgEmojiLibrary = emoji if emoji is not None else default_emoji_library()
        self.scrollbars: list[ScrollbarHandle] = []
        self.copy_targets: list[CopyTarget] = []
        self.text_viewports: dict[str, TextViewportMetrics] = {}
        self.selectable_documents: dict[str, SelectableDocumentGeometry] = {}
        self.ui_selection: UiTextSelection | None = None
        self.active_scrollbar: str | None = None
        self._render_cache: OrderedDict[
            tuple[pygame.font.Font, str, tuple[int, int, int]], pygame.Surface
        ] = OrderedDict()
        self._fit_cache: OrderedDict[tuple[pygame.font.Font, str, int], str] = OrderedDict()
        self._prefix_cache: OrderedDict[tuple[pygame.font.Font, str, int], tuple[str, bool]] = (
            OrderedDict()
        )
        self._fade_mask_cache: dict[tuple[int, int], pygame.Surface] = {}
        self._fade_scratch_surface: pygame.Surface | None = None
        self._scratch_surfaces: dict[str, pygame.Surface] = {}
        self._wrap_cache: OrderedDict[tuple[pygame.font.Font, str, int, int | None], list[str]] = (
            OrderedDict()
        )
        self._wrap_spans_cache: OrderedDict[
            tuple[pygame.font.Font, str, int], list[tuple[str, int, int]]
        ] = OrderedDict()
        self._paragraph_wrap_cache: OrderedDict[
            tuple[pygame.font.Font, str, int], list[tuple[str, int, int]]
        ] = OrderedDict()
        self._font_metrics_cache: dict[pygame.font.Font, _FontMetrics] = {}
        self._fallback_fonts: dict[pygame.font.Font, pygame.font.Font | None] = {}
        self._scaled_cache: dict[float, int] = {}
        self._scaled_cache_scale: float = scale
        self._chat_layout_cache: OrderedDict[tuple[object, ...], object] = OrderedDict()
        self._spec_layout_cache: OrderedDict[tuple[object, ...], object] = OrderedDict()
        self._markdown_parse_cache: OrderedDict[str, object] = OrderedDict()
        self._markdown_measure_cache: OrderedDict[tuple[object, ...], object] = OrderedDict()
        self._token_cache: OrderedDict[tuple[str, str], list[Token]] = OrderedDict()
        self._diagram_surface_cache: OrderedDict[tuple[object, ...], pygame.Surface] = OrderedDict()
        self.message_blocks: MessageBlockSource = (
            message_blocks if message_blocks is not None else InlineParseMessageBlocks()
        )
        self.message_blocks_chat_id: str | None = None
        self.images: ImageSurfaceCache = ImageSurfaceCache()
        self.active_selection: tuple[int, int] | None = None
        self.active_field_name: str | None = None
        self.laser_caret_owner: str | None = None
        self.caret_animated: bool = True
        self.active_field_hitbox: ActiveFieldHitbox | None = None
        self.laser_caret: LaserCaretTracker = LaserCaretTracker()

    def draw_tracked_laser_caret(
        self,
        context_key: str,
        target_x: float,
        target_y: float,
        caret_w: int,
        caret_h: int,
        clip_bounds: pygame.Rect,
        *,
        style: str = 'bar',
        block_alpha: int = 145,
        visible_override: bool | None = None,
    ) -> None:
        if self.laser_caret_owner is not None and not context_key.startswith(
            self.laser_caret_owner
        ):
            return
        self.laser_caret.update_target(
            context_key, target_x, target_y, animated=self.caret_animated
        )
        visible = (
            self.laser_caret.is_visible
            if visible_override is None
            else (visible_override or self.laser_caret.is_gliding)
        )
        draw_laser_caret_beam(
            self,
            head_x=self.laser_caret.head_x,
            head_y=self.laser_caret.head_y,
            trail_x=self.laser_caret.trail_x,
            trail_y=self.laser_caret.trail_y,
            caret_w=caret_w,
            caret_h=caret_h,
            clip_bounds=clip_bounds,
            visible=visible,
            style=style,
            block_alpha=block_alpha,
        )

    def clear_caches(self) -> None:
        self._render_cache.clear()
        self._fit_cache.clear()
        self._prefix_cache.clear()
        self._fade_mask_cache.clear()
        self._fade_scratch_surface = None
        self._scratch_surfaces.clear()
        self._wrap_cache.clear()
        self._wrap_spans_cache.clear()
        self._paragraph_wrap_cache.clear()
        self._font_metrics_cache.clear()
        self._fallback_fonts.clear()
        self._scaled_cache.clear()
        self._chat_layout_cache.clear()
        self._spec_layout_cache.clear()
        self._markdown_parse_cache.clear()
        self._markdown_measure_cache.clear()
        self._token_cache.clear()
        self._diagram_surface_cache.clear()
        self._scaled_cache_scale = self.scale
        self.icons.clear_cache()
        self.emoji.clear_cache()
        self.images.clear()

    def acquire_scratch_surface(self, slot: str, width: int, height: int) -> pygame.Surface:
        """Return a cleared SRCALPHA subsurface of exact (width, height), reusing pooled backing."""
        safe_w = max(1, int(width))
        safe_h = max(1, int(height))
        backing = self._scratch_surfaces.get(slot)
        if backing is None or backing.get_width() < safe_w or backing.get_height() < safe_h:
            alloc_w = ((safe_w + 127) // 128) * 128
            alloc_h = ((safe_h + 31) // 32) * 32
            if backing is not None:
                alloc_w = max(alloc_w, backing.get_width())
                alloc_h = max(alloc_h, backing.get_height())
            backing = pygame.Surface((alloc_w, alloc_h), pygame.SRCALPHA)
            self._scratch_surfaces[slot] = backing
        region = backing.subsurface(pygame.Rect(0, 0, safe_w, safe_h))
        region.fill((0, 0, 0, 0))
        return region

    def hint_key(self, command: str) -> str:
        return self.keymap.primary_hint(command)

    def hint_color(self) -> tuple[int, int, int]:
        theme = self.theme
        return (
            round(theme.muted[0] + (theme.surface[0] - theme.muted[0]) * 0.30),
            round(theme.muted[1] + (theme.surface[1] - theme.muted[1]) * 0.30),
            round(theme.muted[2] + (theme.surface[2] - theme.muted[2]) * 0.30),
        )

    def _font_metrics(self, font: pygame.font.Font) -> _FontMetrics:
        cached = self._font_metrics_cache.get(font)
        if cached is None:
            cached = _probe_font_metrics(font)
            self._font_metrics_cache[font] = cached
        return cached

    def emoji_box_pixels(self, font: pygame.font.Font) -> int:
        return max(10, round(font.get_height() * 0.88))

    def emoji_advance_pixels(self, font: pygame.font.Font) -> int:
        return self.emoji_box_pixels(font) + max(2, self.scaled_pixels(2))

    def _measure_plain_text(self, font: pygame.font.Font, value: str) -> int:
        if not value:
            return 0
        metrics = self._font_metrics(font)
        ascii_advance = metrics.ascii_advance
        if ascii_advance is not None:
            if value.isascii() and value.isprintable():
                return len(value) * ascii_advance
            pen = 0
            max_right = 0
            for character in value:
                if ord(character) < 128 and character.isprintable():
                    pen += ascii_advance
                    max_right = max(max_right, pen)
                else:
                    advance, right_extent = _glyph_extent(font, metrics, character)
                    max_right = max(max_right, pen + right_extent)
                    pen += advance
            return max_right
        return font.size(value)[0]

    def _fallback_font_for(self, font: pygame.font.Font) -> pygame.font.Font | None:
        if font in self._fallback_fonts:
            return self._fallback_fonts[font]
        loaded = load_fallback_font_for(font)
        self._fallback_fonts[font] = loaded
        return loaded

    def _iter_render_runs(self, font: pygame.font.Font, value: str) -> list[tuple[str, str]]:
        """Split non-ASCII text into ('primary' | 'fallback' | 'emoji', text) runs with zero tofu boxes."""
        supported = font_supported_codepoints(font)
        fallback_cps = bundled_fallback_codepoints() if supported is not None else frozenset()
        runs: list[tuple[str, str]] = []

        def _append_run(kind: str, chunk: str) -> None:
            if not chunk:
                return
            if runs and runs[-1][0] == kind and kind != 'emoji':
                runs[-1] = (kind, runs[-1][1] + chunk)
            else:
                runs.append((kind, chunk))

        for segment in split_emoji_runs(value):
            if segment.is_emoji and self.emoji.has_emoji(segment.text):
                _append_run('emoji', segment.text)
                continue
            cleaned = segment.text.replace('\ufe0e', '').replace('\ufe0f', '')
            if not cleaned:
                continue
            if supported is None:
                _append_run('primary', cleaned)
                continue
            if all(ord(ch) < 128 or ord(ch) in supported for ch in cleaned):
                _append_run('primary', cleaned)
                continue
            for ch in cleaned:
                code_point = ord(ch)
                if code_point < 128 or code_point in supported:
                    _append_run('primary', ch)
                elif self.emoji.has_emoji(ch):
                    _append_run('emoji', ch)
                elif code_point in fallback_cps:
                    _append_run('fallback', ch)
                else:
                    _append_run('primary', ch)
        return runs

    def _measure_text(self, font: pygame.font.Font, value: str) -> int:
        if not value:
            return 0
        if value.isascii():
            metrics = self._font_metrics(font)
            ascii_advance = metrics.ascii_advance
            if ascii_advance is not None and value.isprintable():
                return len(value) * ascii_advance
            return font.size(value)[0]
        runs = self._iter_render_runs(font, value)
        if len(runs) == 1 and runs[0][0] == 'primary':
            return self._measure_plain_text(font, runs[0][1])
        emoji_advance = self.emoji_advance_pixels(font)
        fallback_font: pygame.font.Font | None = None
        total_width = 0
        for kind, chunk in runs:
            if kind == 'emoji':
                total_width += emoji_advance
            elif kind == 'fallback':
                if fallback_font is None:
                    fallback_font = self._fallback_font_for(font)
                active_font = fallback_font if fallback_font is not None else font
                total_width += active_font.size(chunk)[0]
            else:
                total_width += font.size(chunk)[0]
        return total_width

    def text_width(self, value: str, small: bool = False) -> int:
        font = self.small_font if small else self.font
        return self._measure_text(font, value)

    def icon(
        self,
        name: str,
        center: tuple[int, int],
        size: int | tuple[int, int],
        color: tuple[int, int, int] | None = None,
        *,
        tokens: dict[str, tuple[int, int, int] | str] | None = None,
        angle: float = 0.0,
    ) -> bool:
        rendered = self.icons.surface(
            name, size, color, theme=self.theme, tokens=tokens, angle=angle
        )
        if rendered is None:
            return False
        self.surface.blit(rendered, rendered.get_rect(center=center))
        return True

    def scaled_pixels(self, value: float) -> int:
        if self._scaled_cache_scale != self.scale:
            self._scaled_cache.clear()
            self._scaled_cache_scale = self.scale
        try:
            return self._scaled_cache[value]
        except KeyError:
            computed = scaled_pixel(value, self.scale)
            self._scaled_cache[value] = computed
            return computed

    @property
    def indicator_dot_radius(self) -> int:
        return max(2, self.scaled_pixels(INDICATOR_DOT_RADIUS_PX))

    def indicator_dot(
        self, center: tuple[int, int], color: tuple[int, int, int], *, hollow: bool = False
    ) -> int:
        radius = self.indicator_dot_radius
        pygame.draw.circle(self.surface, color, center, radius, 1 if hollow else 0)
        return radius

    def space_width(self, font: pygame.font.Font) -> int:
        return self._font_metrics(font).space_width

    def glyphs(
        self, font: pygame.font.Font, value: str, color: tuple[int, int, int]
    ) -> pygame.Surface:
        key = (font, value, color)
        cached = self._render_cache.get(key)
        if cached is not None:
            if len(self._render_cache) >= (RENDER_CACHE_LIMIT * 3) // 4:
                self._render_cache.move_to_end(key)
            return cached
        rendered = self._render_glyphs_uncached(font, value, color)
        if len(self._render_cache) >= RENDER_CACHE_LIMIT:
            self._render_cache.popitem(last=False)
        self._render_cache[key] = rendered
        return rendered

    def _render_glyphs_uncached(
        self, font: pygame.font.Font, value: str, color: tuple[int, int, int]
    ) -> pygame.Surface:
        if not value or value.isascii():
            return font.render(value, True, color)
        runs = self._iter_render_runs(font, value)
        if not runs:
            return font.render('', True, color)
        if len(runs) == 1 and runs[0][0] == 'primary':
            return font.render(runs[0][1], True, color)

        box_size = self.emoji_box_pixels(font)
        emoji_advance = self.emoji_advance_pixels(font)
        horizontal_inset = max(0, (emoji_advance - box_size) // 2)
        fallback_font: pygame.font.Font | None = None
        pieces: list[tuple[pygame.Surface, int, int]] = []
        total_width = 0
        max_height = font.get_height()
        for kind, chunk in runs:
            if kind == 'emoji':
                emoji_surface = self.emoji.surface(chunk, box_size)
                if emoji_surface is not None:
                    pieces.append((emoji_surface, total_width + horizontal_inset, emoji_advance))
                    total_width += emoji_advance
                    max_height = max(max_height, emoji_surface.get_height())
                    continue
            if kind == 'fallback':
                if fallback_font is None:
                    fallback_font = self._fallback_font_for(font)
                active_font = fallback_font if fallback_font is not None else font
            else:
                active_font = font
            text_surface = active_font.render(chunk, True, color)
            piece_width = text_surface.get_width()
            pieces.append((text_surface, total_width, piece_width))
            total_width += piece_width
            max_height = max(max_height, text_surface.get_height())

        composite = pygame.Surface((max(1, total_width), max(1, max_height)), pygame.SRCALPHA)
        for piece_surface, offset_x, _advance in pieces:
            offset_y = (max_height - piece_surface.get_height()) // 2
            composite.blit(piece_surface, (offset_x, offset_y))
        return composite

    def box(
        self,
        rect: pygame.Rect,
        border: tuple[int, int, int] | None = None,
        fill: tuple[int, int, int] | None = None,
        radius: int | None = None,
        stroke: int = HAIRLINE_WIDTH,
    ) -> None:
        rad = self.scaled_pixels(BORDER_RADIUS) if radius is None else radius
        pygame.draw.rect(
            self.surface, fill if fill is not None else self.theme.box, rect, border_radius=rad
        )
        if border is not None:
            pygame.draw.rect(self.surface, border, rect, width=stroke, border_radius=rad)

    def card(
        self,
        rect: pygame.Rect,
        accent: tuple[int, int, int] | None = None,
        selected: bool = False,
        dimmed: bool = False,
    ) -> None:
        if selected:
            fill = self.theme.selected_row
        elif dimmed:
            fill = self.theme.surface
        else:
            fill = self.theme.box
        border = accent if (selected and accent is not None) else self.theme.border
        rad = self.scaled_pixels(BORDER_RADIUS)
        pygame.draw.rect(self.surface, fill, rect, border_radius=rad)
        pygame.draw.rect(self.surface, border, rect, width=HAIRLINE_WIDTH, border_radius=rad)
        if accent is not None:
            stripe = pygame.Rect(
                rect.left, rect.top + rad, EDGE_STROKE_WIDTH, max(4, rect.height - 2 * rad)
            )
            pygame.draw.rect(self.surface, accent, stripe)

    def pill(
        self, rect: pygame.Rect, label: str, color: tuple[int, int, int], filled: bool = False
    ) -> None:
        rad = rect.height // 2
        if filled:
            pygame.draw.rect(self.surface, color, rect, border_radius=rad)
            text_color = self.theme.contrast_ink(color)
        else:
            pygame.draw.rect(self.surface, self.theme.surface, rect, border_radius=rad)
            pygame.draw.rect(self.surface, color, rect, width=HAIRLINE_WIDTH, border_radius=rad)
            text_color = color
        self.centered(label, rect, text_color, small=True)

    def dim_backdrop(self, alpha: int = 140) -> None:
        clamped_alpha = max(0, min(255, alpha))
        if clamped_alpha <= 0:
            return
        # measured: in-place RGB multiply + add matches SRCALPHA (8, 10, 14, alpha) within 1/255
        # while allocating 0 bytes instead of a full-viewport SRCALPHA surface (~12.5 MB at 1.75x).
        inverse_alpha = 255 - clamped_alpha
        self.surface.fill(
            (inverse_alpha, inverse_alpha, inverse_alpha), special_flags=pygame.BLEND_RGB_MULT
        )
        tint = (
            (8 * clamped_alpha) // 255,
            (10 * clamped_alpha) // 255,
            (14 * clamped_alpha) // 255,
        )
        if any(tint):
            self.surface.fill(tint, special_flags=pygame.BLEND_RGB_ADD)

    def text(
        self,
        value: str,
        position: tuple[int, int],
        color: tuple[int, int, int] | None = None,
        small: bool = False,
    ) -> None:
        font = self.small_font if small else self.font
        self.surface.blit(
            self.glyphs(font, value, color if color is not None else self.theme.text), position
        )

    def centered(
        self,
        value: str,
        rect: pygame.Rect,
        color: tuple[int, int, int] | None = None,
        small: bool = False,
    ) -> None:
        font = self.small_font if small else self.font
        image = self.glyphs(font, value, color if color is not None else self.theme.text)
        self.surface.blit(image, image.get_rect(center=rect.center))

    def _fit_text(self, font: pygame.font.Font, value: str, max_width: int) -> str:
        if not value:
            return value
        key = (font, value, max_width)
        cached = self._fit_cache.get(key)
        if cached is not None:
            self._fit_cache.move_to_end(key)
            return cached
        ellipsis = '...'
        metrics = self._font_metrics(font)
        fitted: str | None = None
        if metrics.ascii_advance is not None:
            maximum_characters = max_width // metrics.ascii_advance
            if len(value) <= maximum_characters:
                if value.isascii() and value.isprintable():
                    fitted = value
            else:
                probe_prefix = value[: maximum_characters + 1]
                if probe_prefix.isascii() and probe_prefix.isprintable():
                    if max_width <= metrics.ellipsis_width:
                        fitted = ''
                    else:
                        available_characters = (
                            max_width - metrics.ellipsis_width
                        ) // metrics.ascii_advance
                        fitted = (
                            value[:available_characters].rstrip() + ellipsis
                            if available_characters > 0
                            else ellipsis
                        )
        if fitted is None and not value.isascii():
            if self._measure_text(font, value) <= max_width:
                fitted = value
            elif max_width <= metrics.ellipsis_width:
                fitted = ''
            else:
                ellipsis_limit = max_width - metrics.ellipsis_width
                graphemes = iter_grapheme_spans(value)
                cutoff_index = 0
                low_slot = 0
                high_slot = len(graphemes)
                while low_slot < high_slot:
                    mid_slot = (low_slot + high_slot + 1) // 2
                    candidate_end = graphemes[mid_slot - 1][1]
                    if self._measure_text(font, value[:candidate_end]) <= ellipsis_limit:
                        low_slot = mid_slot
                    else:
                        high_slot = mid_slot - 1
                cutoff_index = graphemes[low_slot - 1][1] if low_slot > 0 else 0
                fitted = value[:cutoff_index].rstrip() + ellipsis if cutoff_index > 0 else ellipsis
        if fitted is None and metrics.ascii_advance is not None:
            # measured: cached (advance, right_extent) glyph metrics match SDL_ttf width
            # exactly without font.size() shaping on mixed Unicode strings during slides.
            ascii_advance = metrics.ascii_advance
            pen = 0
            max_right = 0
            cutoff_index = 0
            ellipsis_limit = max_width - metrics.ellipsis_width
            exceeded = False
            for char_index, character in enumerate(value):
                if ord(character) < 128 and character.isprintable():
                    pen += ascii_advance
                    max_right = max(max_right, pen)
                else:
                    advance, right_extent = _glyph_extent(font, metrics, character)
                    max_right = max(max_right, pen + right_extent)
                    pen += advance
                if max_right <= ellipsis_limit:
                    cutoff_index = char_index + 1
                if max_right > max_width:
                    exceeded = True
                    break
            if not exceeded:
                fitted = value
            elif max_width <= metrics.ellipsis_width:
                fitted = ''
            else:
                fitted = value[:cutoff_index].rstrip() + ellipsis if cutoff_index > 0 else ellipsis
        if fitted is None:
            # measured: bounding the prefix with a galloping probe avoids shaping multi-kilobyte
            # strings (e.g. task output cards) during every panel-slide animation frame.
            step = max(1, max_width // metrics.space_width)
            if len(value) <= step * 2:
                fits_entirely = font.size(value)[0] <= max_width
                upper_bound = len(value)
            else:
                probe_bound = step
                while probe_bound < len(value) and font.size(value[:probe_bound])[0] <= max_width:
                    probe_bound = min(len(value), probe_bound * 2)
                fits_entirely = probe_bound == len(value) and font.size(value)[0] <= max_width
                upper_bound = probe_bound
            if fits_entirely:
                fitted = value
            elif max_width <= metrics.ellipsis_width:
                fitted = ''
            else:
                low_index, high_index = 0, upper_bound
                while low_index < high_index:
                    mid_index = (low_index + high_index + 1) // 2
                    if font.size(value[:mid_index])[0] + metrics.ellipsis_width <= max_width:
                        low_index = mid_index
                    else:
                        high_index = mid_index - 1
                fitted = value[:low_index].rstrip() + ellipsis if low_index > 0 else ellipsis
        if len(self._fit_cache) >= FIT_CACHE_LIMIT:
            self._fit_cache.popitem(last=False)
        self._fit_cache[key] = fitted
        return fitted

    def _clip_prefix(self, font: pygame.font.Font, value: str, max_width: int) -> tuple[str, bool]:
        if not value or max_width <= 0:
            return ('', bool(value))
        key = (font, value, max_width)
        cached = self._prefix_cache.get(key)
        if cached is not None:
            self._prefix_cache.move_to_end(key)
            return cached
        metrics = self._font_metrics(font)
        result: tuple[str, bool] | None = None
        if metrics.ascii_advance is not None:
            maximum_characters = max_width // metrics.ascii_advance
            if len(value) <= maximum_characters:
                if value.isascii() and value.isprintable():
                    result = (value, False)
            else:
                probe_prefix = value[: maximum_characters + 2]
                if probe_prefix.isascii() and probe_prefix.isprintable():
                    result = (probe_prefix, True)
        if result is None and not value.isascii():
            if self._measure_text(font, value) <= max_width:
                result = (value, False)
            else:
                graphemes = iter_grapheme_spans(value)
                low_slot = 0
                high_slot = len(graphemes)
                while low_slot < high_slot:
                    mid_slot = (low_slot + high_slot + 1) // 2
                    candidate_end = graphemes[mid_slot - 1][1]
                    if self._measure_text(font, value[:candidate_end]) <= max_width:
                        low_slot = mid_slot
                    else:
                        high_slot = mid_slot - 1
                cutoff_slot = min(len(graphemes), low_slot + 2)
                cutoff_index = graphemes[cutoff_slot - 1][1] if cutoff_slot > 0 else 0
                result = (value[:cutoff_index], True)
        if result is None and metrics.ascii_advance is not None:
            ascii_advance = metrics.ascii_advance
            pen = 0
            max_right = 0
            cutoff = len(value)
            exceeded = False
            for char_index, character in enumerate(value):
                if ord(character) < 128 and character.isprintable():
                    pen += ascii_advance
                    max_right = max(max_right, pen)
                else:
                    advance, right_extent = _glyph_extent(font, metrics, character)
                    max_right = max(max_right, pen + right_extent)
                    pen += advance
                if max_right > max_width:
                    cutoff = min(len(value), char_index + 2)
                    exceeded = True
                    break
            result = (value[:cutoff], exceeded) if exceeded else (value, False)
        if result is None:
            step = max(1, max_width // metrics.space_width)
            if len(value) <= step * 2:
                fits_entirely = font.size(value)[0] <= max_width
                upper_bound = len(value)
            else:
                probe_bound = step
                while probe_bound < len(value) and font.size(value[:probe_bound])[0] <= max_width:
                    probe_bound = min(len(value), probe_bound * 2)
                fits_entirely = probe_bound == len(value) and font.size(value)[0] <= max_width
                upper_bound = probe_bound
            if fits_entirely:
                result = (value, False)
            else:
                low_index, high_index = 0, upper_bound
                while low_index < high_index:
                    mid_index = (low_index + high_index + 1) // 2
                    if font.size(value[:mid_index])[0] <= max_width:
                        low_index = mid_index
                    else:
                        high_index = mid_index - 1
                cutoff = min(len(value), low_index + 2)
                result = (value[:cutoff], True)
        if len(self._prefix_cache) >= FIT_CACHE_LIMIT:
            self._prefix_cache.popitem(last=False)
        self._prefix_cache[key] = result
        return result

    def _fade_mask(self, width: int, height: int) -> pygame.Surface:
        key = (width, height)
        cached = self._fade_mask_cache.get(key)
        if cached is not None:
            return cached
        mask = pygame.Surface((width, height), pygame.SRCALPHA)
        span = max(1, width - 1)
        for col in range(width):
            t = col / span
            alpha = round(255.0 * ((1.0 - t) ** 1.45))
            mask.fill((255, 255, 255, alpha), pygame.Rect(col, 0, 1, height))
        if len(self._fade_mask_cache) >= 32:
            self._fade_mask_cache.clear()
        self._fade_mask_cache[key] = mask
        return mask

    def _fade_scratch(self, width: int, height: int) -> pygame.Surface:
        scratch = self._fade_scratch_surface
        if scratch is None or scratch.get_width() < width or scratch.get_height() < height:
            new_w = max(width, scratch.get_width() if scratch is not None else 32)
            new_h = max(height, scratch.get_height() if scratch is not None else 32)
            scratch = pygame.Surface((new_w, new_h), pygame.SRCALPHA)
            self._fade_scratch_surface = scratch
        return scratch

    def _blit_with_right_fade(
        self,
        image: pygame.Surface,
        dest: tuple[int, int],
        *,
        source_top: int,
        visible_width: int,
        clip_height: int,
    ) -> None:
        if visible_width <= 0 or clip_height <= 0:
            return
        fade_w = min(self.scaled_pixels(22), max(4, visible_width // 2))
        if visible_width <= 4 or fade_w <= 1:
            self.surface.blit(
                image, dest, area=pygame.Rect(0, source_top, visible_width, clip_height)
            )
            return
        solid_w = visible_width - fade_w
        dest_x, dest_y = dest
        if solid_w > 0:
            self.surface.blit(
                image, (dest_x, dest_y), area=pygame.Rect(0, source_top, solid_w, clip_height)
            )
        scratch = self._fade_scratch(fade_w, clip_height)
        strip_rect = pygame.Rect(0, 0, fade_w, clip_height)
        scratch.fill((0, 0, 0, 0), strip_rect)
        scratch.blit(image, (0, 0), area=pygame.Rect(solid_w, source_top, fade_w, clip_height))
        scratch.blit(
            self._fade_mask(fade_w, clip_height), (0, 0), special_flags=pygame.BLEND_RGBA_MULT
        )
        self.surface.blit(scratch, (dest_x + solid_w, dest_y), area=strip_rect)

    def _single_line_text(self, value: str) -> str:
        if '\n' not in value and '\r' not in value:
            return value
        return ' '.join(part.strip() for part in value.splitlines() if part.strip())

    def clipped(
        self,
        value: str,
        rect: pygame.Rect,
        color: tuple[int, int, int] | None = None,
        small: bool = False,
        pad: float = 8,
        font: pygame.font.Font | None = None,
        *,
        fit_width: int | None = None,
    ) -> None:
        if rect.width <= 0 or rect.height <= 0:
            return
        active_font = font if font is not None else (self.small_font if small else self.font)
        inner_pad = self.scaled_pixels(pad)
        avail = max(rect.width - 2 * inner_pad, 0)
        if avail <= 0:
            return
        single_line = self._single_line_text(value)
        effective_fit_width = max(avail, fit_width) if fit_width is not None else avail
        prefix, truncated_at_fit = self._clip_prefix(active_font, single_line, effective_fit_width)
        if not prefix:
            return
        image = self.glyphs(active_font, prefix, color if color is not None else self.theme.text)
        clip_height = min(rect.height, image.get_height())
        if clip_height <= 0:
            return
        source_top = max(0, (image.get_height() - clip_height) // 2)
        dest = (rect.left + inner_pad, rect.centery - clip_height // 2)
        overflows = image.get_width() > avail or (
            truncated_at_fit and image.get_width() >= max(1, avail - 2)
        )
        if not overflows:
            self.surface.blit(
                image,
                dest,
                area=pygame.Rect(0, source_top, min(avail, image.get_width()), clip_height),
            )
            return
        self._blit_with_right_fade(
            image,
            dest,
            source_top=source_top,
            visible_width=min(avail, image.get_width()),
            clip_height=clip_height,
        )

    def button(
        self,
        rect: pygame.Rect,
        label: str,
        color: tuple[int, int, int],
        primary: bool = False,
        disabled: bool = False,
        icon_name: str | None = None,
        hovered: bool = False,
    ) -> None:
        draw_color = self.theme.muted if disabled else color
        if primary and not disabled:
            self.box(rect, border=draw_color, fill=draw_color, stroke=HAIRLINE_WIDTH)
            content_color = self.theme.contrast_ink(draw_color)
        else:
            fill_color = self.theme.box if (hovered and not disabled) else self.theme.surface
            self.box(rect, border=draw_color, fill=fill_color, stroke=HAIRLINE_WIDTH)
            content_color = draw_color
        if icon_name is None:
            self.centered(label, rect, content_color, small=True)
            return
        icon_size = self.scaled_pixels(ICON_BUTTON_PX)
        if not label:
            self.icon(icon_name, rect.center, icon_size, content_color)
            return
        icon_gap = self.scaled_pixels(5)
        inner_pad = self.scaled_pixels(6)
        label_width = self.text_width(label, small=True)
        total_width = icon_size + icon_gap + label_width
        available_width = max(0, rect.width - 2 * inner_pad)
        if total_width <= available_width:
            start_x = rect.centerx - total_width // 2
            self.icon(icon_name, (start_x + icon_size // 2, rect.centery), icon_size, content_color)
            image = self.glyphs(self.small_font, label, content_color)
            self.surface.blit(
                image, (start_x + icon_size + icon_gap, rect.centery - image.get_height() // 2)
            )
        else:
            icon_x = rect.left + inner_pad + icon_size // 2
            self.icon(icon_name, (icon_x, rect.centery), icon_size, content_color)
            text_left = icon_x + icon_size // 2 + icon_gap
            text_rect = pygame.Rect(
                text_left, rect.top, max(0, rect.right - inner_pad - text_left), rect.height
            )
            self.clipped(label, text_rect, content_color, small=True, pad=0)

    def token_color(self, kind: str) -> tuple[int, int, int]:
        if kind == PLAIN:
            return self.theme.text
        return self.theme.color(f'code_{kind}')

    def tokens(
        self,
        tokens: list[Token],
        rect: pygame.Rect,
        small: bool = False,
        pad: float = 2,
        scroll_x: int = 0,
        *,
        font: pygame.font.Font | None = None,
    ) -> None:
        active_font = font if font is not None else (self.small_font if small else self.font)
        inner_pad = self.scaled_pixels(pad)
        line_y = rect.centery - active_font.get_height() // 2
        left_edge = rect.left + inner_pad
        limit = rect.right - inner_pad
        cursor_x = left_edge - max(0, scroll_x)
        surface = self.surface
        theme = self.theme
        plain_color = theme.text
        for token in tokens:
            token_text = token.text
            if not token_text:
                continue
            if cursor_x >= limit:
                return
            token_color = plain_color if token.kind == PLAIN else theme.color(f'code_{token.kind}')
            image = self.glyphs(active_font, token_text, token_color)
            token_width = image.get_width()
            if cursor_x + token_width <= left_edge:
                cursor_x += token_width
                continue
            clip_left = max(0, left_edge - cursor_x)
            draw_x = cursor_x + clip_left
            available_width = min(limit - draw_x, token_width - clip_left)
            if available_width <= 0:
                return
            if clip_left == 0 and available_width >= token_width:
                surface.blit(image, (draw_x, line_y))
            else:
                surface.blit(
                    image,
                    (draw_x, line_y),
                    area=pygame.Rect(clip_left, 0, available_width, image.get_height()),
                )
            cursor_x += token_width

    def _char_advance(self, font: pygame.font.Font, metrics: _FontMetrics, character: str) -> int:
        if metrics.ascii_advance is not None and ord(character) < 128 and character.isprintable():
            return metrics.ascii_advance
        return max(1, _glyph_extent(font, metrics, character)[0])

    def _window_for_single_line_field(
        self, font: pygame.font.Font, value: str, caret_index: int, available_width: int
    ) -> tuple[int, int, int, int]:
        """Return `(win_start, win_end, local_caret_x, local_scroll_x)` in O(visible_chars)."""
        metrics = self._font_metrics(font)
        end_margin = self.scaled_pixels(6)
        lookahead = (
            min(available_width // 4, self.scaled_pixels(36))
            if caret_index < len(value)
            else end_margin
        )
        left_budget = available_width + self.scaled_pixels(32)
        right_budget = available_width + self.scaled_pixels(32)

        win_start = caret_index
        left_px = 0
        while win_start > 0 and left_px < left_budget:
            win_start -= 1
            left_px += self._char_advance(font, metrics, value[win_start])

        win_end = caret_index
        right_px = 0
        length = len(value)
        while win_end < length and right_px < right_budget:
            right_px += self._char_advance(font, metrics, value[win_end])
            win_end += 1

        window_text = value[win_start:win_end]
        local_caret = caret_index - win_start
        local_caret_x = self._measure_text(font, window_text[:local_caret]) if local_caret else 0
        window_width = self._measure_text(font, window_text) if window_text else 0

        if win_start == 0 and win_end == length and window_width <= available_width:
            return (0, length, local_caret_x, 0)

        local_scroll_x = max(0, local_caret_x - available_width + lookahead)
        local_scroll_x = min(local_scroll_x, max(0, window_width - available_width + end_margin))
        return (win_start, win_end, local_caret_x, local_scroll_x)

    def _draw_single_line_field_content(
        self,
        rect: pygame.Rect,
        *,
        text_left: int,
        right_edge: int,
        value: str,
        active: bool,
        placeholder: str,
        cursor: int | None,
    ) -> None:
        font = self.small_font
        available_width = max(1, right_edge - text_left)
        caret_index = len(value) if cursor is None else max(0, min(cursor, len(value)))
        win_start = 0
        window_text = ''
        local_scroll_x = 0
        if active and value:
            win_start, win_end, local_caret_x, local_scroll_x = self._window_for_single_line_field(
                font, value, caret_index, available_width
            )
            window_text = value[win_start:win_end]
            if self.active_selection is not None:
                sel_start = max(0, min(self.active_selection[0], len(value)))
                sel_end = max(0, min(self.active_selection[1], len(value)))
                if sel_end > sel_start and sel_end > win_start and sel_start < win_end:
                    local_sel_start = max(0, sel_start - win_start)
                    local_sel_end = min(len(window_text), sel_end - win_start)
                    x0 = (
                        text_left
                        + self._measure_text(font, window_text[:local_sel_start])
                        - local_scroll_x
                    )
                    x1 = (
                        text_left
                        + self._measure_text(font, window_text[:local_sel_end])
                        - local_scroll_x
                    )
                    clamped_x0 = max(text_left, min(right_edge, x0))
                    clamped_x1 = max(text_left, min(right_edge, x1))
                    if clamped_x1 > clamped_x0:
                        pygame.draw.rect(
                            self.surface,
                            self.theme.text_selection,
                            pygame.Rect(
                                clamped_x0,
                                rect.top + self.scaled_pixels(4),
                                clamped_x1 - clamped_x0,
                                max(4, rect.height - self.scaled_pixels(8)),
                            ),
                            border_radius=2,
                        )
            image = self.glyphs(font, window_text, self.theme.text)
            draw_y = rect.centery - image.get_height() // 2
            self.surface.blit(
                image,
                (text_left, draw_y),
                area=pygame.Rect(
                    local_scroll_x,
                    0,
                    min(available_width, max(1, image.get_width() - local_scroll_x)),
                    image.get_height(),
                ),
            )
            cursor_x = max(
                text_left,
                min(rect.right - self.scaled_pixels(6), text_left + local_caret_x - local_scroll_x),
            )
        else:
            shown = value or placeholder
            color = self.theme.text if value else self.theme.muted
            self.clipped(
                shown,
                pygame.Rect(text_left, rect.top, available_width, rect.height),
                color,
                small=True,
                pad=0,
            )
            cursor_x = text_left
        if active:
            self.active_field_hitbox = ActiveFieldHitbox(
                field_name=self.active_field_name or '',
                rect=rect.copy(),
                text=value,
                font=font,
                text_left=text_left,
                scroll_x=local_scroll_x,
                window_start=win_start,
                window_text=window_text,
            )
            caret_y = rect.top + self.scaled_pixels(5)
            caret_h = max(4, rect.height - self.scaled_pixels(10))
            caret_clip = pygame.Rect(
                rect.left + 2, rect.top + 1, max(1, rect.width - 4), max(1, rect.height - 2)
            )
            self.draw_tracked_laser_caret(
                f'field:{self.active_field_name or id(rect)}',
                float(cursor_x),
                float(caret_y),
                HAIRLINE_WIDTH + 1,
                caret_h,
                caret_clip,
            )

    def field(
        self,
        rect: pygame.Rect,
        value: str,
        active: bool = False,
        placeholder: str = '',
        cursor: int | None = None,
    ) -> None:
        border = self.theme.accent if active else self.theme.border
        radius = self.scaled_pixels(BORDER_RADIUS)
        pygame.draw.rect(self.surface, self.theme.field, rect, border_radius=radius)
        pygame.draw.rect(self.surface, border, rect, width=HAIRLINE_WIDTH, border_radius=radius)
        inner_pad = self.scaled_pixels(8)
        self._draw_single_line_field_content(
            rect,
            text_left=rect.left + inner_pad,
            right_edge=rect.right - inner_pad,
            value=value,
            active=active,
            placeholder=placeholder,
            cursor=cursor,
        )

    def header_filter_field(
        self,
        rect: pygame.Rect,
        value: str,
        *,
        active: bool = False,
        placeholder: str = '',
        cursor: int | None = None,
        hovered: bool = False,
    ) -> None:
        """Draw a seamless square filter input flush inside a panel header bar."""
        if active:
            fill = self.theme.field
        elif hovered:
            fill = self.theme.background
        else:
            fill = None
        if fill is not None:
            pygame.draw.rect(
                self.surface,
                fill,
                pygame.Rect(rect.left, rect.top, max(0, rect.width), max(0, rect.height)),
            )

        # Right hairline aligns cleanly with the left list pane border below.
        pygame.draw.line(
            self.surface,
            self.theme.border,
            (rect.right, rect.top),
            (rect.right, rect.bottom - 1),
            HAIRLINE_WIDTH,
        )
        if active:
            rail_h = max(2, self.scaled_pixels(EDGE_STROKE_WIDTH))
            pygame.draw.rect(
                self.surface,
                self.theme.accent,
                pygame.Rect(rect.left, rect.bottom - rail_h + 1, max(0, rect.width), rail_h),
            )

        icon_size = self.scaled_pixels(ICON_MICRO_PX)
        icon_pad_left = self.scaled_pixels(8)
        icon_center = (rect.left + icon_pad_left + icon_size // 2, rect.centery)
        icon_color = (
            self.theme.accent
            if (active or bool(value))
            else (self.theme.icon_active if hovered else self.theme.icon_muted)
        )
        self.icon('ui/search', icon_center, icon_size, icon_color)

        inner_right_pad = self.scaled_pixels(8)
        text_left = rect.left + icon_pad_left + icon_size + self.scaled_pixels(6)
        self._draw_single_line_field_content(
            rect,
            text_left=text_left,
            right_edge=rect.right - inner_right_pad,
            value=value,
            active=active,
            placeholder=placeholder,
            cursor=cursor,
        )

    def list_row(
        self, rect: pygame.Rect, border: tuple[int, int, int], selected: bool = False
    ) -> None:
        fill = self.theme.selected_row if selected else self.theme.box
        radius = self.scaled_pixels(BORDER_RADIUS)
        pygame.draw.rect(self.surface, fill, rect, border_radius=radius)
        stroke = self.scaled_pixels(EDGE_STROKE_WIDTH) if selected else HAIRLINE_WIDTH
        pygame.draw.rect(self.surface, border, rect, width=stroke, border_radius=radius)

    def register_scrollbar(
        self,
        target: str,
        track: pygame.Rect,
        thumb: pygame.Rect,
        *,
        max_scroll: float,
        current_scroll: float,
        orientation: str = 'vertical',
        extra: int = 0,
        hit_rect: pygame.Rect | None = None,
    ) -> ScrollbarHandle:
        if hit_rect is None:
            min_hit = self.scaled_pixels(12)
            if orientation == 'horizontal':
                extra_h = max(0, min_hit - track.height)
                computed_hit = track.inflate(0, extra_h)
            else:
                extra_w = max(0, min_hit - track.width)
                computed_hit = track.inflate(extra_w, 0)
        else:
            computed_hit = hit_rect.copy()
        handle = ScrollbarHandle(
            target=target,
            track=track.copy(),
            thumb=thumb.copy(),
            hit_rect=computed_hit,
            max_scroll=float(max(0.0, max_scroll)),
            current_scroll=float(max(0.0, current_scroll)),
            orientation=orientation,
            extra=extra,
        )
        self.scrollbars.append(handle)
        return handle

    def register_copy_target(
        self,
        rect: pygame.Rect,
        text: str,
        notice: str = 'Copied to clipboard',
        *,
        scope: str,
        clip_rect: pygame.Rect | None = None,
    ) -> CopyTarget | None:
        if not text:
            return None
        target_rect = rect.clip(clip_rect) if clip_rect is not None else rect.copy()
        if target_rect.width <= 0 or target_rect.height <= 0:
            return None
        target = CopyTarget(rect=target_rect, text=text, notice=notice, scope=scope)
        self.copy_targets.append(target)
        return target

    def register_text_viewport(self, viewport: TextViewportMetrics) -> None:
        self.text_viewports[viewport.surface] = viewport

    def register_selectable_document(self, document: SelectableDocumentGeometry) -> None:
        self.selectable_documents[document.surface] = document

    def copy_button(
        self,
        rect: pygame.Rect,
        text: str,
        notice: str = 'Copied to clipboard',
        *,
        scope: str,
        mouse_pos: tuple[int, int] | None = None,
        accent: tuple[int, int, int] | None = None,
        label: str = '',
        idle_visible: bool = True,
        clip_rect: pygame.Rect | None = None,
        icon_px: int = 12,
    ) -> bool:
        target = self.register_copy_target(rect, text, notice, scope=scope, clip_rect=clip_rect)
        if target is None:
            return False
        hovered = mouse_pos is not None and target.rect.collidepoint(mouse_pos)
        if not hovered and not idle_visible:
            return False
        theme = self.theme
        radius = self.scaled_pixels(4)
        if hovered:
            pygame.draw.rect(self.surface, theme.box, rect, border_radius=radius)
            pygame.draw.rect(
                self.surface, theme.border, rect, width=HAIRLINE_WIDTH, border_radius=radius
            )
        fg = (accent if accent is not None else theme.icon_active) if hovered else theme.icon_muted
        icon_size = self.scaled_pixels(icon_px)
        if label:
            text_surf = self.glyphs(self.small_font, label, fg)
            gap = self.scaled_pixels(4)
            total_w = icon_size + gap + text_surf.get_width()
            start_x = rect.centerx - total_w // 2
            self.icon('ui/copy', (start_x + icon_size // 2, rect.centery), icon_size, fg)
            self.surface.blit(
                text_surf, (start_x + icon_size + gap, rect.centery - text_surf.get_height() // 2)
            )
        else:
            self.icon('ui/copy', rect.center, icon_size, fg)
        return hovered

    def _draw_vertical_scrollbar(
        self,
        rect: pygame.Rect,
        total_lines: int,
        capacity: int,
        scroll_offset: int,
        *,
        thumb_color: tuple[int, int, int] | None = None,
        scroll_target: str | None = None,
    ) -> None:
        if capacity <= 0 or total_lines <= capacity:
            return
        track_pad_y = self.scaled_pixels(5)
        track_height = rect.height - 2 * track_pad_y
        if track_height <= self.scaled_pixels(12):
            return
        track_width = max(3, self.scaled_pixels(4))
        track_rect = pygame.Rect(
            rect.right - track_width - self.scaled_pixels(4),
            rect.top + track_pad_y,
            track_width,
            track_height,
        )
        visible_ratio = min(1.0, capacity / max(1, total_lines))
        thumb_height = max(self.scaled_pixels(18), round(track_rect.height * visible_ratio))
        max_scroll = max(1, total_lines - capacity)
        scroll_fraction = max(0.0, min(1.0, scroll_offset / float(max_scroll)))
        thumb_y = track_rect.top + round((track_rect.height - thumb_height) * scroll_fraction)
        thumb_rect = pygame.Rect(track_rect.left, thumb_y, track_rect.width, thumb_height)
        is_dragging = scroll_target is not None and self.active_scrollbar == scroll_target
        effective_thumb_color = (
            self.theme.accent
            if is_dragging
            else (thumb_color if thumb_color is not None else self.theme.border_strong)
        )
        radius = max(1, track_width // 2)
        pygame.draw.rect(self.surface, self.theme.box, track_rect, border_radius=radius)
        pygame.draw.rect(self.surface, effective_thumb_color, thumb_rect, border_radius=radius)
        if scroll_target is not None:
            self.register_scrollbar(
                scroll_target,
                track_rect,
                thumb_rect,
                max_scroll=float(max_scroll),
                current_scroll=float(scroll_offset),
                orientation='vertical',
            )

    def _wrapped_lines_for_box(
        self,
        rect: pygame.Rect,
        text: str,
        font: pygame.font.Font,
        *,
        pad: float = 8,
        reserve_scrollbar: bool = True,
        wrap_width: int | None = None,
    ) -> tuple[list[str], int, int]:
        inner_pad = self.scaled_pixels(pad)
        line_height = font.get_height() + self.scaled_pixels(3)
        vertical_pad = self.scaled_pixels(8)
        available_height = max(0, rect.height - vertical_pad)
        capacity = max(available_height // max(line_height, 1), 0)
        if capacity == 0 and rect.height >= line_height:
            capacity = 1
        if capacity <= 0 or not text:
            return [], capacity, line_height
        effective_box_width = max(rect.width, wrap_width) if wrap_width is not None else rect.width
        content_width = max(20, effective_box_width - 2 * inner_pad)
        lines = self._wrap(text, content_width, font, max_lines=None)
        if reserve_scrollbar and len(lines) > capacity:
            scrollbar_reserve = self.scaled_pixels(10)
            narrowed_width = max(20, content_width - scrollbar_reserve)
            if narrowed_width < content_width:
                lines = self._wrap(text, narrowed_width, font, max_lines=None)
        return lines, capacity, line_height

    def wrapped_max_scroll(
        self,
        rect: pygame.Rect,
        text: str,
        *,
        small: bool = True,
        pad: float = 8,
        font: pygame.font.Font | None = None,
    ) -> int:
        active_font = font if font is not None else (self.small_font if small else self.font)
        lines, capacity, _line_height = self._wrapped_lines_for_box(
            rect, text, active_font, pad=pad, reserve_scrollbar=True
        )
        if capacity <= 0:
            return 0
        return max(0, len(lines) - capacity)

    def wrapped_text(
        self,
        rect: pygame.Rect,
        text: str,
        color: tuple[int, int, int] | None = None,
        small: bool = True,
        pad: float = 8,
        *,
        scroll_lines: int = 0,
        show_scrollbar: bool = False,
        scrollbar_color: tuple[int, int, int] | None = None,
        scroll_target: str | None = None,
        wrap_width: int | None = None,
        font: pygame.font.Font | None = None,
    ) -> int:
        active_font = font if font is not None else (self.small_font if small else self.font)
        inner_pad = self.scaled_pixels(pad)
        draw_color = color if color is not None else self.theme.text
        top_offset = rect.top + self.scaled_pixels(4)
        left_x = rect.left + inner_pad
        needs_clip = wrap_width is not None and wrap_width > rect.width

        if show_scrollbar or scroll_lines > 0:
            lines, capacity, line_height = self._wrapped_lines_for_box(
                rect,
                text,
                active_font,
                pad=pad,
                reserve_scrollbar=show_scrollbar,
                wrap_width=wrap_width,
            )
            if capacity <= 0 or not lines:
                return 0
            max_scroll = max(0, len(lines) - capacity)
            effective_scroll = max(0, min(scroll_lines, max_scroll))
            visible = lines[effective_scroll : effective_scroll + capacity]
            previous_clip = self.surface.get_clip() if needs_clip else None
            if needs_clip:
                clip_right_pad = (
                    inner_pad + self.scaled_pixels(8)
                    if show_scrollbar and len(lines) > capacity
                    else inner_pad
                )
                clip_rect = pygame.Rect(
                    left_x, rect.top, max(0, rect.width - inner_pad - clip_right_pad), rect.height
                )
                self.surface.set_clip(
                    previous_clip.clip(clip_rect) if previous_clip is not None else clip_rect
                )
            for index, line in enumerate(visible):
                self.surface.blit(
                    self.glyphs(active_font, line, draw_color),
                    (left_x, top_offset + index * line_height),
                )
            if needs_clip:
                self.surface.set_clip(previous_clip)
            if show_scrollbar and len(lines) > capacity:
                self._draw_vertical_scrollbar(
                    rect,
                    len(lines),
                    capacity,
                    effective_scroll,
                    thumb_color=scrollbar_color,
                    scroll_target=scroll_target,
                )
            return len(visible)

        line_height = active_font.get_height() + self.scaled_pixels(3)
        capacity = max(rect.height // max(line_height, 1), 0)
        if capacity <= 0:
            return 0
        effective_box_width = max(rect.width, wrap_width) if wrap_width is not None else rect.width
        lines = self._wrap(
            text, max(20, effective_box_width - 2 * inner_pad), active_font, max_lines=capacity
        )
        previous_clip = self.surface.get_clip() if needs_clip else None
        if needs_clip:
            clip_rect = pygame.Rect(
                left_x, rect.top, max(0, rect.width - 2 * inner_pad), rect.height
            )
            self.surface.set_clip(
                previous_clip.clip(clip_rect) if previous_clip is not None else clip_rect
            )
        drawn = 0
        for index, line in enumerate(lines[:capacity]):
            self.surface.blit(
                self.glyphs(active_font, line, draw_color),
                (left_x, top_offset + index * line_height),
            )
            drawn += 1
        if needs_clip:
            self.surface.set_clip(previous_clip)
        return drawn

    def wrapped_field(
        self,
        rect: pygame.Rect,
        value: str,
        active: bool = False,
        placeholder: str = '',
        cursor: int | None = None,
        *,
        wrap_width: int | None = None,
    ) -> None:
        border = self.theme.accent if active else self.theme.border
        radius = self.scaled_pixels(BORDER_RADIUS)
        pygame.draw.rect(self.surface, self.theme.field, rect, border_radius=radius)
        pygame.draw.rect(self.surface, border, rect, width=HAIRLINE_WIDTH, border_radius=radius)
        font = self.small_font
        line_height = font.get_height() + self.scaled_pixels(3)
        capacity = max((rect.height - self.scaled_pixels(8)) // max(line_height, 1), 1)
        inner_pad = self.scaled_pixels(8)
        left_x = rect.left + inner_pad
        top_offset = rect.top + self.scaled_pixels(6)
        effective_box_width = (
            max(rect.width, wrap_width) if (not active and wrap_width is not None) else rect.width
        )
        content_width = max(20, effective_box_width - 2 * inner_pad)
        needs_clip = not active and wrap_width is not None and wrap_width > rect.width

        if not value:
            if placeholder:
                placeholder_lines = self._wrap(
                    placeholder, content_width, font, max_lines=capacity
                )[:capacity]
                previous_clip = self.surface.get_clip() if needs_clip else None
                if needs_clip:
                    clip_rect = pygame.Rect(
                        left_x, rect.top, max(0, rect.width - 2 * inner_pad), rect.height
                    )
                    self.surface.set_clip(
                        previous_clip.clip(clip_rect) if previous_clip is not None else clip_rect
                    )
                for index, line in enumerate(placeholder_lines):
                    self.surface.blit(
                        self.glyphs(font, line, self.theme.muted),
                        (left_x, top_offset + index * line_height),
                    )
                if needs_clip:
                    self.surface.set_clip(previous_clip)
            if active:
                self.active_field_hitbox = ActiveFieldHitbox(
                    field_name=self.active_field_name or '',
                    rect=rect.copy(),
                    text='',
                    font=font,
                    text_left=left_x,
                    multiline=True,
                    top_offset=top_offset,
                    line_height=line_height,
                    visible_lines=(('', 0, 0),),
                )
                caret_clip = pygame.Rect(
                    rect.left + 2, rect.top + 2, max(1, rect.width - 4), max(1, rect.height - 4)
                )
                self.draw_tracked_laser_caret(
                    f'field:{self.active_field_name or id(rect)}',
                    float(left_x),
                    float(top_offset),
                    HAIRLINE_WIDTH + 1,
                    max(4, line_height - self.scaled_pixels(2)),
                    caret_clip,
                )
            return

        wrapped = self._wrap_with_spans(value, content_width, font)
        caret_index = len(value) if cursor is None else max(0, min(cursor, len(value)))
        caret_line_index = len(wrapped) - 1
        caret_column = len(wrapped[-1][0])
        for index, (_line_text, start_index, end_index) in enumerate(wrapped):
            if start_index <= caret_index <= end_index:
                caret_line_index = index
                caret_column = caret_index - start_index
                break

        if active and len(wrapped) > capacity:
            window_start = max(0, min(caret_line_index - capacity + 1, len(wrapped) - capacity))
        else:
            window_start = 0
        visible = wrapped[window_start : window_start + capacity]
        previous_clip = self.surface.get_clip() if needs_clip else None
        if needs_clip:
            clip_rect = pygame.Rect(
                left_x, rect.top, max(0, rect.width - 2 * inner_pad), rect.height
            )
            self.surface.set_clip(
                previous_clip.clip(clip_rect) if previous_clip is not None else clip_rect
            )
        for index, (line_text, start_index, end_index) in enumerate(visible):
            line_y = top_offset + index * line_height
            if active and self.active_selection is not None:
                sel_start, sel_end = self.active_selection
                overlap_start = max(start_index, sel_start)
                overlap_end = min(end_index, sel_end)
                if overlap_end > overlap_start:
                    x0 = left_x + self._measure_text(font, line_text[: overlap_start - start_index])
                    x1 = left_x + self._measure_text(font, line_text[: overlap_end - start_index])
                    if x1 > x0:
                        pygame.draw.rect(
                            self.surface,
                            self.theme.text_selection,
                            pygame.Rect(
                                x0,
                                line_y,
                                min(x1, rect.right - inner_pad) - x0,
                                max(4, line_height - self.scaled_pixels(2)),
                            ),
                            border_radius=2,
                        )
            self.surface.blit(self.glyphs(font, line_text, self.theme.text), (left_x, line_y))
        if needs_clip:
            self.surface.set_clip(previous_clip)
        if active:
            self.active_field_hitbox = ActiveFieldHitbox(
                field_name=self.active_field_name or '',
                rect=rect.copy(),
                text=value,
                font=font,
                text_left=left_x,
                multiline=True,
                top_offset=top_offset,
                line_height=line_height,
                visible_lines=tuple(visible),
            )
            caret_line_text = wrapped[caret_line_index][0]
            visible_line_index = max(0, min(caret_line_index - window_start, len(visible) - 1))
            cursor_x = min(
                rect.right - self.scaled_pixels(6),
                left_x + self._measure_text(font, caret_line_text[:caret_column]),
            )
            cursor_y = top_offset + visible_line_index * line_height
            caret_clip = pygame.Rect(
                rect.left + 2, rect.top + 2, max(1, rect.width - 4), max(1, rect.height - 4)
            )
            self.draw_tracked_laser_caret(
                f'field:{self.active_field_name or id(rect)}',
                float(cursor_x),
                float(cursor_y),
                HAIRLINE_WIDTH + 1,
                max(4, line_height - self.scaled_pixels(2)),
                caret_clip,
            )
        if len(wrapped) > capacity:
            self._draw_vertical_scrollbar(
                rect,
                len(wrapped),
                capacity,
                window_start,
                thumb_color=self.theme.accent if active else None,
            )

    def _wrap_paragraph_with_spans(
        self, paragraph: str, width: int, font: pygame.font.Font, metrics: _FontMetrics
    ) -> list[tuple[str, int, int]]:
        para_key = (font, paragraph, width)
        cached = self._paragraph_wrap_cache.get(para_key)
        if cached is not None:
            self._paragraph_wrap_cache.move_to_end(para_key)
            return cached

        para_len = len(paragraph)
        if para_len == 0:
            return [('', 0, 0)]

        ascii_advance = metrics.ascii_advance
        use_mono_ascii = ascii_advance is not None and ascii_advance > 0 and paragraph.isascii()
        max_chars = (
            max(1, width // ascii_advance) if use_mono_ascii and ascii_advance is not None else 0
        )
        space_width = (
            ascii_advance if use_mono_ascii and ascii_advance is not None else metrics.space_width
        )

        def _append_hard_broken(chunk_start: int, chunk_end: int) -> None:
            if use_mono_ascii:
                pos = chunk_start
                while pos < chunk_end:
                    nxt = min(chunk_end, pos + max_chars)
                    out.append((paragraph[pos:nxt], pos, nxt))
                    pos = nxt
                return
            if not paragraph.isascii():
                graphemes = iter_grapheme_spans(paragraph[chunk_start:chunk_end])
                grapheme_index = 0
                while grapheme_index < len(graphemes):
                    seg_start = chunk_start + graphemes[grapheme_index][0]
                    seg_end = chunk_start + graphemes[grapheme_index][1]
                    grapheme_index += 1
                    while grapheme_index < len(graphemes):
                        candidate_end = chunk_start + graphemes[grapheme_index][1]
                        if self._measure_text(font, paragraph[seg_start:candidate_end]) > width:
                            break
                        seg_end = candidate_end
                        grapheme_index += 1
                    out.append((paragraph[seg_start:seg_end], seg_start, seg_end))
                return
            pos = chunk_start
            while pos < chunk_end:
                seg_start = pos
                seg_px = 0
                while pos < chunk_end:
                    adv = self._char_advance(font, metrics, paragraph[pos])
                    if pos > seg_start and seg_px + adv > width:
                        break
                    seg_px += adv
                    pos += 1
                out.append((paragraph[seg_start:pos], seg_start, pos))

        out: list[tuple[str, int, int]] = []
        line_start = 0
        line_end = 0
        line_px = 0
        word_start = 0
        while word_start < para_len:
            space_index = paragraph.find(' ', word_start, para_len)
            word_end = para_len if space_index == -1 else space_index
            if use_mono_ascii:
                word_px = (word_end - word_start) * (ascii_advance or 1)
            elif not paragraph.isascii():
                word_px = self._measure_text(font, paragraph[word_start:word_end])
            else:
                word_px = 0
                for idx in range(word_start, word_end):
                    word_px += self._char_advance(font, metrics, paragraph[idx])

            if line_end == line_start:
                if word_px > width:
                    _append_hard_broken(word_start, word_end)
                    line_start = word_end + 1 if space_index != -1 else word_end
                    line_end = line_start
                    line_px = 0
                else:
                    line_start = word_start
                    line_end = word_end
                    line_px = word_px
            elif line_px + space_width + word_px <= width:
                line_end = word_end
                line_px += space_width + word_px
            else:
                out.append((paragraph[line_start:line_end], line_start, line_end))
                if word_px > width:
                    _append_hard_broken(word_start, word_end)
                    line_start = word_end + 1 if space_index != -1 else word_end
                    line_end = line_start
                    line_px = 0
                else:
                    line_start = word_start
                    line_end = word_end
                    line_px = word_px

            if space_index == -1:
                break
            word_start = space_index + 1

        if line_start < para_len or not out:
            final_end = max(line_end, para_len)
            if line_start <= final_end:
                out.append((paragraph[line_start:final_end], line_start, final_end))

        if len(self._paragraph_wrap_cache) >= PARAGRAPH_WRAP_CACHE_LIMIT:
            self._paragraph_wrap_cache.popitem(last=False)
        self._paragraph_wrap_cache[para_key] = out
        return out

    def _wrap_with_spans(
        self, text: str, width: int, font: pygame.font.Font
    ) -> list[tuple[str, int, int]]:
        key = (font, text, width)
        cached = self._wrap_spans_cache.get(key)
        if cached is not None:
            self._wrap_spans_cache.move_to_end(key)
            return cached
        metrics = self._font_metrics(font)
        lines: list[tuple[str, int, int]] = []
        offset = 0
        for paragraph in text.split('\n'):
            paragraph_end = offset + len(paragraph)
            if not paragraph:
                lines.append(('', offset, offset))
            else:
                for seg_text, rel_start, rel_end in self._wrap_paragraph_with_spans(
                    paragraph, width, font, metrics
                ):
                    lines.append((seg_text, offset + rel_start, offset + rel_end))
            offset = paragraph_end + 1
        result = lines or [('', 0, 0)]
        if len(self._wrap_spans_cache) >= WRAP_CACHE_LIMIT:
            self._wrap_spans_cache.popitem(last=False)
        self._wrap_spans_cache[key] = result
        return result

    def _wrap(
        self, text: str, width: int, font: pygame.font.Font, max_lines: int | None = None
    ) -> list[str]:
        key = (font, text, width, max_lines)
        cached = self._wrap_cache.get(key)
        if cached is not None:
            self._wrap_cache.move_to_end(key)
            return cached
        metrics = self._font_metrics(font)
        ascii_advance = metrics.ascii_advance
        use_monospace_fast_path = ascii_advance is not None and ascii_advance > 0 and text.isascii()
        max_chars = (
            max(1, width // ascii_advance)
            if use_monospace_fast_path and ascii_advance is not None
            else 0
        )

        lines: list[str] = []
        text_length = len(text)
        paragraph_start = 0
        while True:
            newline_index = text.find('\n', paragraph_start)
            paragraph_end = text_length if newline_index == -1 else newline_index
            if use_monospace_fast_path:
                line_start = paragraph_start
                line_end = paragraph_start
                word_start = paragraph_start
                while True:
                    space_index = text.find(' ', word_start, paragraph_end)
                    word_end = paragraph_end if space_index == -1 else space_index
                    if line_end == line_start or (word_end - line_start) <= max_chars:
                        line_end = word_end
                    else:
                        lines.append(text[line_start:line_end])
                        if max_lines is not None and len(lines) >= max_lines:
                            line_start = line_end = paragraph_end
                            break
                        line_start = word_start
                        line_end = word_end
                    if space_index == -1:
                        break
                    word_start = space_index + 1
                if max_lines is not None and len(lines) >= max_lines:
                    break
                lines.append(text[line_start:line_end])
            elif (
                ascii_advance is not None
                and ascii_advance > 0
                and text[paragraph_start:paragraph_end].isascii()
            ):
                # measured: monospace glyph metrics track exact (pen, max_right) in O(n) without
                # re-measuring the full candidate line on every word.
                line_start = paragraph_start
                line_end = paragraph_start
                line_pen = 0
                line_max_right = 0
                word_start = paragraph_start
                while True:
                    space_index = text.find(' ', word_start, paragraph_end)
                    word_end = paragraph_end if space_index == -1 else space_index
                    word = text[word_start:word_end]
                    if word.isascii() and word.isprintable():
                        word_pen = (word_end - word_start) * ascii_advance
                        word_max_right = word_pen
                    else:
                        word_pen = 0
                        word_max_right = 0
                        for character in word:
                            if ord(character) < 128 and character.isprintable():
                                word_pen += ascii_advance
                                word_max_right = max(word_max_right, word_pen)
                            else:
                                advance, right_extent = _glyph_extent(font, metrics, character)
                                word_max_right = max(word_max_right, word_pen + right_extent)
                                word_pen += advance
                    if line_end == line_start:
                        line_end = word_end
                        line_pen = word_pen
                        line_max_right = word_max_right
                    else:
                        next_origin = line_pen + ascii_advance
                        next_pen = next_origin + word_pen
                        next_max_right = max(line_max_right, next_origin + word_max_right, next_pen)
                        if next_max_right <= width:
                            line_end = word_end
                            line_pen = next_pen
                            line_max_right = next_max_right
                        else:
                            lines.append(text[line_start:line_end])
                            if max_lines is not None and len(lines) >= max_lines:
                                line_start = line_end = paragraph_end
                                break
                            line_start = word_start
                            line_end = word_end
                            line_pen = word_pen
                            line_max_right = word_max_right
                    if space_index == -1:
                        break
                    word_start = space_index + 1
                if max_lines is not None and len(lines) >= max_lines:
                    break
                lines.append(text[line_start:line_end])
            else:
                current = ''
                word_start = paragraph_start
                while True:
                    space_index = text.find(' ', word_start, paragraph_end)
                    word_end = paragraph_end if space_index == -1 else space_index
                    word = text[word_start:word_end]
                    candidate = word if not current else current + ' ' + word
                    if not current or self._measure_text(font, candidate) <= width:
                        current = candidate
                    else:
                        lines.append(current)
                        if max_lines is not None and len(lines) >= max_lines:
                            current = ''
                            break
                        current = word
                    if space_index == -1:
                        break
                    word_start = space_index + 1
                if max_lines is not None and len(lines) >= max_lines:
                    break
                lines.append(current)
            if max_lines is not None and len(lines) >= max_lines:
                break
            if newline_index == -1:
                break
            paragraph_start = newline_index + 1
        result = lines or ['']
        if len(self._wrap_cache) >= WRAP_CACHE_LIMIT:
            self._wrap_cache.popitem(last=False)
        self._wrap_cache[key] = result
        return result
