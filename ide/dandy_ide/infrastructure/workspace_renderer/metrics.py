from dataclasses import dataclass
from functools import lru_cache

from dandy_ide.infrastructure.scale import scaled_pixel
from dandy_ide.infrastructure.workspace_renderer.constants import (
    BRANCH_DROPDOWN_WIDTH,
    BUTTON_HEIGHT,
    CARD_GAP,
    CARD_HEIGHT,
    CONNECTION_DROPDOWN_WIDTH,
    CONSOLE_COLLAPSED_HEIGHT,
    CONSOLE_HEADER_HEIGHT,
    CONSOLE_ROW_HEIGHT,
    CONSOLE_SPLITTER_HIT_HEIGHT,
    DETAIL_HEADER_HEIGHT,
    GAP,
    GUTTER_WIDTH,
    ICON_BUTTON_PX,
    ICON_HEADER_PX,
    ICON_INLINE_PX,
    ICON_MICRO_PX,
    ICON_ROW_PX,
    INPUT_HEIGHT,
    KEYMAP_GAP,
    KEYMAP_ROW_HEIGHT,
    KEYMAP_WIDTH,
    OVERLAY_BUTTON_HEIGHT,
    OVERLAY_BUTTON_WIDTH,
    OVERLAY_PANEL_FOOTER,
    OVERLAY_PANEL_HEADER,
    PADDING,
    PALETTE_ROW_HEIGHT,
    PALETTE_WIDTH,
    PANEL_FOOTER_HEIGHT,
    PANEL_HEADER_HEIGHT,
    PROJECT_DROPDOWN_WIDTH,
    ROW_HEIGHT,
    SECTION_GAP,
    SECTION_HEADER_HEIGHT,
    SECTION_LABEL_GAP,
    SETTINGS_GAP,
    SETTINGS_HEIGHT,
    SETTINGS_ROW_HEIGHT,
    SETTINGS_WIDTH,
    SPLITTER_HIT_WIDTH,
    SYSTEM_DROPDOWN_WIDTH,
    TOP_BAR_HEIGHT,
)


__all__ = ['IconSize', 'Metrics', 'metrics_for_scale']


@dataclass(frozen=True)
class IconSize:
    px: int
    tier_label: str = ''

    @classmethod
    def micro(cls, scale: float) -> 'IconSize':
        return cls(px=scaled_pixel(ICON_MICRO_PX, scale))

    @classmethod
    def inline(cls, scale: float) -> 'IconSize':
        return cls(px=scaled_pixel(ICON_INLINE_PX, scale))

    @classmethod
    def row(cls, scale: float) -> 'IconSize':
        return cls(px=scaled_pixel(ICON_ROW_PX, scale))

    @classmethod
    def button(cls, scale: float) -> 'IconSize':
        return cls(px=scaled_pixel(ICON_BUTTON_PX, scale))

    @classmethod
    def header(cls, scale: float) -> 'IconSize':
        return cls(px=scaled_pixel(ICON_HEADER_PX, scale))


@dataclass(frozen=True)
class Metrics:
    scale: float
    top_bar_height: int
    panel_header_height: int
    detail_header_height: int
    panel_footer_height: int
    padding: int
    gap: int
    section_gap: int
    section_header_height: int
    section_label_gap: int
    row_height: int
    card_height: int
    card_gap: int
    input_height: int
    button_height: int
    gutter_width: int
    splitter_hit_width: int
    console_collapsed_height: int
    console_header_height: int
    console_row_height: int
    console_splitter_hit_height: int
    overlay_panel_header: int
    overlay_panel_footer: int
    overlay_button_width: int
    overlay_button_height: int
    settings_width: int
    settings_height: int
    settings_row_height: int
    settings_gap: int
    keymap_width: int
    keymap_row_height: int
    keymap_gap: int
    palette_width: int
    palette_row_height: int
    project_dropdown_width: int
    branch_dropdown_width: int
    connection_dropdown_width: int
    system_dropdown_width: int

    def scaled_pixels(self, value: float) -> int:
        return scaled_pixel(value, self.scale)

    def icon_micro(self) -> IconSize:
        return IconSize.micro(self.scale)

    def icon_inline(self) -> IconSize:
        return IconSize.inline(self.scale)

    def icon_row(self) -> IconSize:
        return IconSize.row(self.scale)

    def icon_button(self) -> IconSize:
        return IconSize.button(self.scale)

    def icon_header(self) -> IconSize:
        return IconSize.header(self.scale)


@lru_cache(maxsize=16)
def metrics_for_scale(scale: float) -> Metrics:
    return Metrics(
        scale=scale,
        top_bar_height=scaled_pixel(TOP_BAR_HEIGHT, scale),
        panel_header_height=scaled_pixel(PANEL_HEADER_HEIGHT, scale),
        detail_header_height=scaled_pixel(DETAIL_HEADER_HEIGHT, scale),
        panel_footer_height=scaled_pixel(PANEL_FOOTER_HEIGHT, scale),
        padding=scaled_pixel(PADDING, scale),
        gap=scaled_pixel(GAP, scale),
        section_gap=scaled_pixel(SECTION_GAP, scale),
        section_header_height=scaled_pixel(SECTION_HEADER_HEIGHT, scale),
        section_label_gap=scaled_pixel(SECTION_LABEL_GAP, scale),
        row_height=scaled_pixel(ROW_HEIGHT, scale),
        card_height=scaled_pixel(CARD_HEIGHT, scale),
        card_gap=scaled_pixel(CARD_GAP, scale),
        input_height=scaled_pixel(INPUT_HEIGHT, scale),
        button_height=scaled_pixel(BUTTON_HEIGHT, scale),
        gutter_width=scaled_pixel(GUTTER_WIDTH, scale),
        splitter_hit_width=scaled_pixel(SPLITTER_HIT_WIDTH, scale),
        console_collapsed_height=scaled_pixel(CONSOLE_COLLAPSED_HEIGHT, scale),
        console_header_height=scaled_pixel(CONSOLE_HEADER_HEIGHT, scale),
        console_row_height=scaled_pixel(CONSOLE_ROW_HEIGHT, scale),
        console_splitter_hit_height=scaled_pixel(CONSOLE_SPLITTER_HIT_HEIGHT, scale),
        overlay_panel_header=scaled_pixel(OVERLAY_PANEL_HEADER, scale),
        overlay_panel_footer=scaled_pixel(OVERLAY_PANEL_FOOTER, scale),
        overlay_button_width=scaled_pixel(OVERLAY_BUTTON_WIDTH, scale),
        overlay_button_height=scaled_pixel(OVERLAY_BUTTON_HEIGHT, scale),
        settings_width=scaled_pixel(SETTINGS_WIDTH, scale),
        settings_height=scaled_pixel(SETTINGS_HEIGHT, scale),
        settings_row_height=scaled_pixel(SETTINGS_ROW_HEIGHT, scale),
        settings_gap=scaled_pixel(SETTINGS_GAP, scale),
        keymap_width=scaled_pixel(KEYMAP_WIDTH, scale),
        keymap_row_height=scaled_pixel(KEYMAP_ROW_HEIGHT, scale),
        keymap_gap=scaled_pixel(KEYMAP_GAP, scale),
        palette_width=scaled_pixel(PALETTE_WIDTH, scale),
        palette_row_height=scaled_pixel(PALETTE_ROW_HEIGHT, scale),
        project_dropdown_width=scaled_pixel(PROJECT_DROPDOWN_WIDTH, scale),
        branch_dropdown_width=scaled_pixel(BRANCH_DROPDOWN_WIDTH, scale),
        connection_dropdown_width=scaled_pixel(CONNECTION_DROPDOWN_WIDTH, scale),
        system_dropdown_width=scaled_pixel(SYSTEM_DROPDOWN_WIDTH, scale),
    )
