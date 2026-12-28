from dataclasses import dataclass, field

from dandy_ide.domain.theme.colors import parse_overrides
from dandy_ide.domain.theme.modes import DEFAULT_MODE, normalize_mode, theme_display_name
from dandy_ide.domain.theme.palette import DARK_COLORS, FALLBACK_COLOR, PALETTES


@dataclass(frozen=True)
class Theme:
    mode: str = DEFAULT_MODE
    overrides: dict[str, tuple[int, int, int]] = field(default_factory=dict)
    _resolved: dict[str, tuple[int, int, int]] = field(init=False, repr=False, compare=False)
    _is_light: bool = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        base_palette = PALETTES.get(self.mode, DARK_COLORS)
        resolved = {**base_palette, **self.overrides} if self.overrides else base_palette
        object.__setattr__(self, '_resolved', resolved)
        bg_color = resolved.get('background', FALLBACK_COLOR)
        object.__setattr__(self, '_is_light', relative_luminance(bg_color) > 0.5)

    def palette(self) -> dict[str, tuple[int, int, int]]:
        return PALETTES.get(self.mode, DARK_COLORS)

    @property
    def is_light(self) -> bool:
        return self._is_light

    @property
    def display_name(self) -> str:
        return theme_display_name(self.mode)

    def contrast_ink(self, fill_color: tuple[int, int, int]) -> tuple[int, int, int]:
        """Pick the highest-contrast readable ink (background vs text) against ``fill_color``."""
        bg_ratio = contrast_ratio(fill_color, self.background)
        text_ratio = contrast_ratio(fill_color, self.text)
        return self.background if bg_ratio >= text_ratio else self.text

    def color(self, role: str) -> tuple[int, int, int]:
        return self._resolved.get(role, FALLBACK_COLOR)

    def panel(self, panel_id: str) -> tuple[int, int, int]:
        return self.color(f'panel_{panel_id}')

    def status(self, status_value: str) -> tuple[int, int, int]:
        return self.color(f'status_{status_value}')

    def pressure_color(self, pressure: float) -> tuple[int, int, int]:
        clamped = max(0.0, min(1.0, pressure))
        low = self.color('pressure_low')
        mid = self.color('pressure_mid')
        elevated = self.color('pressure_elevated')
        high = self.color('pressure_high')
        if clamped <= 0.40:
            return low
        if clamped < 0.41:
            return _blend_rgb(low, mid, (clamped - 0.40) / 0.01)
        if clamped <= 0.60:
            return mid
        if clamped < 0.61:
            return _blend_rgb(mid, elevated, (clamped - 0.60) / 0.01)
        if clamped <= 0.75:
            return elevated
        if clamped < 0.76:
            return _blend_rgb(elevated, high, (clamped - 0.75) / 0.01)
        return high

    def memory_color(self, ratio: float) -> tuple[int, int, int]:
        clamped = max(0.0, min(1.0, ratio))
        if clamped < 0.50:
            return self.color('pressure_low')
        if clamped < 0.65:
            return self.color('pressure_mid')
        if clamped <= 0.80:
            return self.color('pressure_elevated')
        return self.color('pressure_high')

    @property
    def background(self) -> tuple[int, int, int]:
        return self.color('background')

    @property
    def surface(self) -> tuple[int, int, int]:
        return self.color('surface')

    @property
    def box(self) -> tuple[int, int, int]:
        return self.color('box')

    @property
    def overlay(self) -> tuple[int, int, int]:
        return self.color('overlay')

    @property
    def field(self) -> tuple[int, int, int]:
        return self.color('field')

    @property
    def border(self) -> tuple[int, int, int]:
        return self.color('border')

    @property
    def border_strong(self) -> tuple[int, int, int]:
        return self.color('border_strong')

    @property
    def text(self) -> tuple[int, int, int]:
        return self.color('text')

    @property
    def muted(self) -> tuple[int, int, int]:
        return self.color('muted')

    @property
    def selected_row(self) -> tuple[int, int, int]:
        return self.color('selected_row')

    @property
    def text_selection(self) -> tuple[int, int, int]:
        return self.color('text_selection')

    @property
    def cursor(self) -> tuple[int, int, int]:
        return self.color('cursor')

    @property
    def accent(self) -> tuple[int, int, int]:
        return self.color('accent')

    @property
    def icon(self) -> tuple[int, int, int]:
        return self.color('icon')

    @property
    def icon_active(self) -> tuple[int, int, int]:
        return self.color('icon_active')

    @property
    def icon_muted(self) -> tuple[int, int, int]:
        return self.color('icon_muted')

    @property
    def monochrome_icon(self) -> tuple[int, int, int]:
        return self.color('monochrome_icon')

    @property
    def warning(self) -> tuple[int, int, int]:
        return self.color('warning')

    @property
    def panel_header(self) -> tuple[int, int, int]:
        return self.color('panel_header')

    @property
    def panel_header_focused_bg(self) -> tuple[int, int, int]:
        return self.color('panel_header_focused_bg')


def _srgb_channel(channel: int) -> float:
    normalized = max(0, min(255, channel)) / 255.0
    if normalized <= 0.03928:
        return normalized / 12.92
    return ((normalized + 0.055) / 1.055) ** 2.4


def relative_luminance(color: tuple[int, int, int]) -> float:
    return (
        0.2126 * _srgb_channel(color[0])
        + 0.7152 * _srgb_channel(color[1])
        + 0.0722 * _srgb_channel(color[2])
    )


def contrast_ratio(first: tuple[int, int, int], second: tuple[int, int, int]) -> float:
    l1 = relative_luminance(first)
    l2 = relative_luminance(second)
    lighter = max(l1, l2)
    darker = min(l1, l2)
    return (lighter + 0.05) / (darker + 0.05)


def _blend_rgb(
    first: tuple[int, int, int], second: tuple[int, int, int], ratio: float
) -> tuple[int, int, int]:
    return (
        round(first[0] + (second[0] - first[0]) * ratio),
        round(first[1] + (second[1] - first[1]) * ratio),
        round(first[2] + (second[2] - first[2]) * ratio),
    )


def build_theme(mode: object = None, colors: object = None) -> Theme:
    return Theme(mode=normalize_mode(mode), overrides=parse_overrides(colors))


DEFAULT_THEME = Theme()
