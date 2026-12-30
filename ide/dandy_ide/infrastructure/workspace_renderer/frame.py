import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.settings.defaults import (
    DEFAULT_CODE_FONT_SIZE,
    DEFAULT_FONT_FAMILY,
    DEFAULT_INTERFACE_FONT_SIZE,
)
from dandy_ide.domain.text.ui_selection import UiTextSelection
from dandy_ide.domain.workspace import PANEL_IDS, PanelViewState
from dandy_ide.infrastructure.fonts import load_font
from dandy_ide.infrastructure.workspace_renderer.terminal import (
    clear_terminal_row_cache,
    draw as draw_terminal,
)
from dandy_ide.infrastructure.workspace_renderer.constants import ICON_HEADER_PX, PANEL_TITLES
from dandy_ide.infrastructure.workspace_renderer.deviation_inspector import (
    draw as draw_deviation_inspector,
)
from dandy_ide.infrastructure.workspace_renderer.diagram_inspector import (
    draw as draw_diagram_inspector,
)
from dandy_ide.infrastructure.workspace_renderer.discover import draw as draw_discover
from dandy_ide.infrastructure.workspace_renderer.explore import draw as draw_explore
from dandy_ide.infrastructure.workspace_renderer.geometry import PanelWidgets, SceneLayout
from dandy_ide.infrastructure.workspace_renderer.keymap import draw as draw_keymap
from dandy_ide.infrastructure.workspace_renderer.layout import layout
from dandy_ide.infrastructure.workspace_renderer.message_blocks import MessageBlockSource
from dandy_ide.infrastructure.workspace_renderer.palette import draw as draw_palette
from dandy_ide.infrastructure.workspace_renderer.palette import draw_impact_pulse
from dandy_ide.infrastructure.workspace_renderer.panel_footer import (
    draw_side_footer,
    summarize_side_footer,
)
from dandy_ide.infrastructure.workspace_renderer.plan import draw as draw_plan
from dandy_ide.infrastructure.workspace_renderer.question_inspector import (
    draw as draw_question_inspector,
)
from dandy_ide.infrastructure.workspace_renderer.search_overlay import draw_repo_search
from dandy_ide.infrastructure.workspace_renderer.settings import draw as draw_settings
from dandy_ide.infrastructure.workspace_renderer.spec import draw as draw_spec
from dandy_ide.infrastructure.workspace_renderer.top_bar import draw as draw_top_bar
from dandy_ide.infrastructure.workspace_renderer.top_bar import (
    draw_branch_dropdown,
    draw_connection_dropdown,
    draw_project_dropdown,
    draw_system_dropdown,
)
from dandy_ide.infrastructure.workspace_renderer.widgets import HAIRLINE_WIDTH, Painter

WORKSPACE_FONT_SIZE = 15
WORKSPACE_SMALL_FONT_SIZE = 13
WORKSPACE_HINT_FONT_SIZE = 11
WORKSPACE_HEADING_FONT_SIZE = 16
WORKSPACE_SUBHEADING_FONT_SIZE = 14

EXPLORE_CHANGES_HINT = 'Space stage · S/U all · x discard · c commit · G AI msg · s split · n/N hunks · v view · H history'
EXPLORE_HISTORY_HINT = '↑↓ commits · s split · Tab list/diff · / filter · f files · g changes · H back · e/d/s/p panels'
EXPLORE_EDIT_HINT = (
    'Ctrl+S save · Ctrl+Z/Y undo · Tab indent · Ctrl+F find · Ctrl+L line · Esc done'
)
EXPLORE_MD_READ_HINT = (
    '↑↓/PgUp/PgDn scroll · i/2×click edit · m source · o outline · Tab tree/viewer'
)
EXPLORE_MD_EDIT_HINT = 'Ctrl+S save · Ctrl+B/I/`/K format · Tab indent · Ctrl+F find · Esc read'
EXPLORE_IMAGE_HINT = (
    'drag/arrows pan · +/- zoom · 0 fit · 1 100% · B backdrop · b back · Tab tree/viewer'
)
EXPLORE_SVG_IMAGE_HINT = (
    'drag/arrows pan · +/- zoom · 0 fit · 1 100% · B backdrop · v source · b back · Tab tree/viewer'
)

PANEL_HINTS: dict[str, str] = {
    'explore': '↑↓ navigate · n new · F2 rename · x del · Tab tree/viewer · i edit · / filter · g changes · H history · e/d/s/p',
    'discover': '↑↓ chats · Enter chat · n new · / filter · A archive · b back · e/d/s/p panels',
    'spec': '↑↓ specs · n new · u edit · r rename · c criterion · G plans · b back · e/d/s/p panels',
    'plan': '↑↓ plans · Tab tasks · Ctrl+↑↓ move · Space approve · t task · G gen · b back · e/d/s/p',
}


def _header_title(panel: str, _ide: IdeService, _state: PanelViewState) -> str:
    return PANEL_TITLES[panel]


class WorkspaceRenderer:
    def __init__(
        self,
        surface: pygame.Surface,
        font: pygame.font.Font | None = None,
        small_font: pygame.font.Font | None = None,
        message_blocks: MessageBlockSource | None = None,
    ) -> None:
        self._surface = surface
        self.font = font if font is not None else load_font(WORKSPACE_FONT_SIZE)
        self.small_font = (
            small_font if small_font is not None else load_font(WORKSPACE_SMALL_FONT_SIZE)
        )
        self.hint_font = (
            small_font if small_font is not None else load_font(WORKSPACE_HINT_FONT_SIZE)
        )
        self._fonts_injected = font is not None or small_font is not None
        self._scale = 1.0
        self._typography_key: tuple[float, str, int, str, int] = (
            1.0,
            DEFAULT_FONT_FAMILY,
            DEFAULT_INTERFACE_FONT_SIZE,
            DEFAULT_FONT_FAMILY,
            DEFAULT_CODE_FONT_SIZE,
        )
        self.small_bold_font = (
            small_font
            if self._fonts_injected and small_font is not None
            else load_font(WORKSPACE_SMALL_FONT_SIZE, bold=True)
        )
        self.small_italic_font = (
            small_font
            if self._fonts_injected and small_font is not None
            else load_font(WORKSPACE_SMALL_FONT_SIZE, italic=True)
        )
        self.small_bold_italic_font = (
            small_font
            if self._fonts_injected and small_font is not None
            else load_font(WORKSPACE_SMALL_FONT_SIZE, bold=True, italic=True)
        )
        self.heading_font = (
            font
            if self._fonts_injected and font is not None
            else load_font(WORKSPACE_HEADING_FONT_SIZE, bold=True)
        )
        self.subheading_font = (
            font
            if self._fonts_injected and font is not None
            else load_font(WORKSPACE_SUBHEADING_FONT_SIZE, bold=True)
        )
        self.code_font = self.small_font
        self.painter = Painter(
            surface,
            self.font,
            self.small_font,
            self._scale,
            hint_font=self.hint_font,
            small_bold_font=self.small_bold_font,
            small_italic_font=self.small_italic_font,
            small_bold_italic_font=self.small_bold_italic_font,
            heading_font=self.heading_font,
            subheading_font=self.subheading_font,
            code_font=self.code_font,
            message_blocks=message_blocks,
        )

    @property
    def surface(self) -> pygame.Surface:
        return self._surface

    @surface.setter
    def surface(self, value: pygame.Surface) -> None:
        self._surface = value
        self.painter.surface = value

    def _apply_typography(
        self,
        scale: float,
        *,
        interface_font: str = DEFAULT_FONT_FAMILY,
        interface_font_size: int = DEFAULT_INTERFACE_FONT_SIZE,
        code_font: str = DEFAULT_FONT_FAMILY,
        code_font_size: int = DEFAULT_CODE_FONT_SIZE,
    ) -> None:
        key = (scale, interface_font, interface_font_size, code_font, code_font_size)
        if key == self._typography_key:
            return
        self._typography_key = key
        self._scale = scale
        if not self._fonts_injected:
            title_size = interface_font_size + 2
            hint_size = max(9, interface_font_size - 2)
            self.font = load_font(title_size, scale, family=interface_font)
            self.small_font = load_font(interface_font_size, scale, family=interface_font)
            self.hint_font = load_font(hint_size, scale, family=interface_font)
            self.small_bold_font = load_font(
                interface_font_size, scale, bold=True, family=interface_font
            )
            self.small_italic_font = load_font(
                interface_font_size, scale, italic=True, family=interface_font
            )
            self.small_bold_italic_font = load_font(
                interface_font_size, scale, bold=True, italic=True, family=interface_font
            )
            self.heading_font = load_font(
                interface_font_size + 3, scale, bold=True, family=interface_font
            )
            self.subheading_font = load_font(
                interface_font_size + 1, scale, bold=True, family=interface_font
            )
            if code_font == interface_font and code_font_size == interface_font_size:
                self.code_font = self.small_font
            else:
                self.code_font = load_font(code_font_size, scale, family=code_font)
            self.painter.font = self.font
            self.painter.small_font = self.small_font
            self.painter.hint_font = self.hint_font
            self.painter.small_bold_font = self.small_bold_font
            self.painter.small_italic_font = self.small_italic_font
            self.painter.small_bold_italic_font = self.small_bold_italic_font
            self.painter.heading_font = self.heading_font
            self.painter.subheading_font = self.subheading_font
            self.painter.code_font = self.code_font
        self.painter.scale = scale
        self.painter.clear_caches()
        clear_terminal_row_cache()

    def render(
        self,
        ide: IdeService,
        active_field: str | None = None,
        buffer: str = '',
        cursor: int | None = None,
        creating_spec: bool = False,
        creating_plan: bool = False,
        mouse_pos: tuple[int, int] | None = None,
        dragging_splitter: bool = False,
        dragging_console_splitter: bool = False,
        spec_draft_name: str = '',
        spec_draft_end_state: str = '',
        plan_draft_name: str = '',
        plan_draft_state: str = '',
        discover_draft: str = '',
        selection: tuple[int, int] | None = None,
        ui_selection: UiTextSelection | None = None,
        active_scrollbar: str | None = None,
    ) -> SceneLayout:
        self._apply_typography(
            ide.settings.ui_scale,
            interface_font=ide.settings.interface_font,
            interface_font_size=ide.settings.interface_font_size,
            code_font=ide.settings.code_font,
            code_font_size=ide.settings.code_font_size,
        )
        self.painter.theme = ide.theme
        self.painter.active_selection = selection
        self.painter.active_field_name = active_field
        if ide.palette.palette.open:
            self.painter.laser_caret_owner = 'command_palette'
        elif active_field is not None:
            self.painter.laser_caret_owner = f'field:{active_field}'
        elif ide.terminal.is_focused:
            self.painter.laser_caret_owner = 'terminal:'
        else:
            self.painter.laser_caret_owner = None
        self.painter.caret_animated = ide.settings.animations
        self.painter.active_field_hitbox = None
        self.painter.ui_selection = ui_selection
        self.painter.scrollbars = []
        self.painter.copy_targets = []
        self.painter.text_viewports = {}
        self.painter.selectable_documents = {}
        self.painter.active_scrollbar = active_scrollbar
        rects = layout(
            self.surface.get_size(),
            ide,
            creating_spec=creating_spec,
            creating_plan=creating_plan,
            active_field=active_field,
            painter=self.painter,
            buffer=buffer,
            discover_draft=discover_draft,
        )
        theme = ide.theme
        self.surface.fill(theme.background)

        focused_panel_id: str | None = None
        focused_panel_rect: pygame.Rect | None = None
        for index, panel_id in enumerate(PANEL_IDS):
            header_rect = rects['headers'][panel_id]
            body_rect = rects['panels'][panel_id]
            footer_rect = rects['footers'].get(panel_id)
            panel_widgets = rects['widgets'][panel_id]
            state = ide.workspace.view_state(panel_id)

            self._draw_panel_header(
                header_rect,
                panel_id,
                state,
                ide,
                panel_widgets,
                active_field=active_field,
                buffer=buffer,
                cursor=cursor,
                mouse_pos=mouse_pos,
                creating_spec=creating_spec,
                creating_plan=creating_plan,
            )
            self._draw_panel_body(
                panel_id,
                body_rect,
                panel_widgets,
                ide,
                active_field,
                buffer,
                cursor=cursor,
                mouse_pos=mouse_pos,
                dragging_splitter=dragging_splitter,
                spec_draft_name=spec_draft_name,
                spec_draft_end_state=spec_draft_end_state,
                plan_draft_name=plan_draft_name,
                plan_draft_state=plan_draft_state,
                discover_draft=discover_draft,
            )
            if footer_rect is not None:
                if state == PanelViewState.FULL:
                    self._draw_panel_footer(
                        footer_rect,
                        panel_id,
                        ide,
                        creating_spec=creating_spec,
                        creating_plan=creating_plan,
                    )
                else:
                    draw_side_footer(
                        self.painter,
                        footer_rect,
                        summarize_side_footer(panel_id, ide),
                        mouse_pos=mouse_pos,
                    )

            bottom_y = footer_rect.bottom if footer_rect is not None else body_rect.bottom
            if state == PanelViewState.FULL:
                focused_panel_id = panel_id
                focused_panel_rect = pygame.Rect(
                    header_rect.left,
                    header_rect.top,
                    header_rect.width,
                    max(0, bottom_y - header_rect.top),
                )

            if index < len(PANEL_IDS) - 1:
                sep_x = header_rect.right
                pygame.draw.line(
                    self.surface, theme.border, (sep_x, header_rect.top), (sep_x, bottom_y), 1
                )

        for pane_geom in rects['terminal']['panes']:
            ide.terminal.resize_pane(pane_geom['pane_id'], pane_geom['columns'], pane_geom['rows'])
        draw_terminal(
            self.painter,
            rects['terminal'],
            ide,
            active_field=active_field,
            buffer=buffer,
            cursor=cursor if cursor is not None else len(buffer),
            mouse_pos=mouse_pos,
            dragging_splitter=dragging_console_splitter,
        )
        draw_top_bar(self.painter, rects, ide, mouse_pos=mouse_pos)

        if (
            focused_panel_rect is not None
            and focused_panel_rect.width > 0
            and focused_panel_rect.height > 0
        ):
            outline_color = theme.panel_header
            has_left_edge = focused_panel_id != PANEL_IDS[0]
            has_right_edge = focused_panel_id != PANEL_IDS[-1]
            left_seam = (
                focused_panel_rect.left - HAIRLINE_WIDTH
                if has_left_edge
                else focused_panel_rect.left
            )
            right_seam = (
                focused_panel_rect.right
                if has_right_edge
                else focused_panel_rect.right - HAIRLINE_WIDTH
            )
            top_seam = max(0, focused_panel_rect.top - HAIRLINE_WIDTH)
            bottom_seam = min(self.surface.get_height() - HAIRLINE_WIDTH, focused_panel_rect.bottom)
            span_width = max(1, right_seam - left_seam + HAIRLINE_WIDTH)
            span_height = max(1, bottom_seam - top_seam + HAIRLINE_WIDTH)
            pygame.draw.rect(
                self.surface, outline_color, (left_seam, top_seam, span_width, HAIRLINE_WIDTH)
            )
            terminal_splitter = rects['terminal']['splitter']
            terminal_splitter_hot = (
                rects['terminal']['expanded']
                and terminal_splitter is not None
                and (
                    dragging_console_splitter
                    or (mouse_pos is not None and terminal_splitter.collidepoint(mouse_pos))
                )
            )
            if not terminal_splitter_hot:
                pygame.draw.rect(
                    self.surface,
                    outline_color,
                    (left_seam, bottom_seam, span_width, HAIRLINE_WIDTH),
                )
            if has_left_edge:
                pygame.draw.rect(
                    self.surface, outline_color, (left_seam, top_seam, HAIRLINE_WIDTH, span_height)
                )
            if has_right_edge:
                pygame.draw.rect(
                    self.surface, outline_color, (right_seam, top_seam, HAIRLINE_WIDTH, span_height)
                )

        draw_impact_pulse(self.painter, ide.palette.palette)

        if rects['project_dropdown'] is not None:
            draw_project_dropdown(
                self.painter,
                rects['project_dropdown'],
                ide,
                active_field=active_field,
                buffer=buffer,
                cursor=cursor,
                mouse_pos=mouse_pos,
            )
        if rects['branch_dropdown'] is not None:
            draw_branch_dropdown(
                self.painter,
                rects['branch_dropdown'],
                ide,
                active_field=active_field,
                buffer=buffer,
                cursor=cursor,
                mouse_pos=mouse_pos,
            )
        if rects['connection_dropdown'] is not None:
            draw_connection_dropdown(
                self.painter,
                rects['connection_dropdown'],
                ide,
                active_field=active_field,
                buffer=buffer,
                cursor=cursor,
                mouse_pos=mouse_pos,
            )
        if rects['system_dropdown'] is not None:
            draw_system_dropdown(self.painter, rects['system_dropdown'], ide)
        if rects['settings'] is not None:
            draw_settings(
                self.painter,
                rects['settings'],
                ide.settings,
                mouse_pos=mouse_pos,
                capturing_command=ide.keymap.capturing,
            )
        if rects['keymap'] is not None:
            draw_keymap(self.painter, rects['keymap'], ide.keymap)
        if rects['deviation_inspector'] is not None:
            draw_deviation_inspector(
                self.painter, rects['deviation_inspector'], ide, mouse_pos=mouse_pos
            )
        if rects['question_inspector'] is not None:
            draw_question_inspector(
                self.painter,
                rects['question_inspector'],
                ide,
                active_field=active_field,
                buffer=buffer,
                cursor=cursor,
                mouse_pos=mouse_pos,
            )
        if rects['diagram_inspector'] is not None:
            draw_diagram_inspector(
                self.painter, rects['diagram_inspector'], ide, mouse_pos=mouse_pos
            )
        if rects['palette'] is not None:
            draw_palette(self.painter, rects['palette'], ide.palette.palette, mouse_pos=mouse_pos)
        if rects['repo_search'] is not None:
            draw_repo_search(
                self.painter,
                rects['repo_search'],
                ide,
                active_field=active_field,
                buffer=buffer,
                cursor=cursor,
                mouse_pos=mouse_pos,
            )
        if rects['debug_inspector'] is not None:
            from dandy_ide.infrastructure.workspace_renderer.debug_inspector.renderer import (
                draw as draw_debug_inspector,
            )

            draw_debug_inspector(
                self.painter,
                rects['debug_inspector'],
                ide,
                active_field=active_field,
                buffer=buffer,
                cursor=cursor,
                mouse_pos=mouse_pos,
            )

        if ide.notice and ide.notice_alpha > 0.0:
            self._draw_notice(ide.notice, ide.notice_alpha, rects['terminal']['rect'].top)
        if active_field is None and not ide.palette.palette.open and not ide.terminal.is_focused:
            self.painter.laser_caret.clear_context()
        rects['scrollbars'] = list(self.painter.scrollbars)
        rects['copy_targets'] = list(self.painter.copy_targets)
        rects['text_viewports'] = dict(self.painter.text_viewports)
        rects['selectable_documents'] = dict(self.painter.selectable_documents)
        return rects

    def _draw_header_icon_cell(
        self,
        button_rect: pygame.Rect,
        icon_name: str,
        *,
        icon_color: tuple[int, int, int],
        fill: tuple[int, int, int] | None = None,
        border_side: str = 'left',
        active_accent: tuple[int, int, int] | None = None,
        indicator_dot: tuple[int, int, int] | None = None,
    ) -> None:
        theme = self.painter.theme
        if fill is not None:
            interior = pygame.Rect(
                button_rect.left + (1 if border_side == 'left' else 0),
                button_rect.top,
                max(0, button_rect.width - 1),
                max(0, button_rect.height),
            )
            pygame.draw.rect(self.surface, fill, interior)
        border_x = button_rect.left if border_side == 'left' else button_rect.right - 1
        pygame.draw.line(
            self.surface,
            theme.border,
            (border_x, button_rect.top),
            (border_x, button_rect.bottom - 1),
            1,
        )
        if active_accent is not None:
            rail_h = max(2, self.painter.scaled_pixels(2))
            pygame.draw.rect(
                self.surface,
                active_accent,
                pygame.Rect(
                    button_rect.left + (1 if border_side == 'left' else 0),
                    button_rect.bottom - rail_h + 1,
                    max(0, button_rect.width - 1),
                    rail_h,
                ),
            )
        self.painter.icon(
            icon_name, button_rect.center, self.painter.scaled_pixels(ICON_HEADER_PX), icon_color
        )
        if indicator_dot is not None:
            dot_r = max(2, self.painter.scaled_pixels(2))
            dot_center = (
                button_rect.right - self.painter.scaled_pixels(5),
                button_rect.top + self.painter.scaled_pixels(5),
            )
            pygame.draw.circle(self.surface, indicator_dot, dot_center, dot_r)

    def _draw_panel_header(
        self,
        header_rect: pygame.Rect,
        panel_id: str,
        state: PanelViewState,
        ide: IdeService,
        widgets: PanelWidgets,
        *,
        active_field: str | None = None,
        buffer: str = '',
        cursor: int | None = None,
        mouse_pos: tuple[int, int] | None = None,
        creating_spec: bool = False,
        creating_plan: bool = False,
    ) -> None:
        theme = self.painter.theme
        header_color = theme.panel_header
        is_full = state == PanelViewState.FULL

        fill = theme.panel_header_focused_bg if is_full else theme.surface
        pygame.draw.rect(self.surface, fill, header_rect)

        pulse = ide.workspace.focus_pulse
        if is_full and pulse.active and pulse.label == panel_id:
            blend_factor = (42.0 * pulse.intensity) / 255.0
            blended_fill = (
                round(fill[0] + (header_color[0] - fill[0]) * blend_factor),
                round(fill[1] + (header_color[1] - fill[1]) * blend_factor),
                round(fill[2] + (header_color[2] - fill[2]) * blend_factor),
            )
            pygame.draw.rect(self.surface, blended_fill, header_rect)

        pygame.draw.line(
            self.surface,
            theme.border,
            (header_rect.left, header_rect.bottom),
            (header_rect.right, header_rect.bottom),
            1,
        )

        title = _header_title(panel_id, ide, state)
        if state == PanelViewState.COMPACT:
            self.painter.centered(title, header_rect, header_color, small=True)
            return

        # Draw flush square header filter input (exact width of the list pane below).
        search_rect = widgets.get('search')
        if is_full and search_rect is not None and header_rect.collidepoint(search_rect.center):
            search_spec: tuple[str, str, str] | None = None
            if panel_id == 'explore':
                explorer = ide.explorer.explorer
                placeholder = (
                    'Filter commits...'
                    if explorer.is_history_mode
                    else ('Filter changes...' if explorer.is_changes_mode else 'Filter files...')
                )
                search_spec = ('explore_search', explorer.active_search_query, placeholder)
            elif panel_id == 'discover':
                search_spec = (
                    'discover_search',
                    ide.discover.library.search_query,
                    'Filter chats...',
                )
            elif panel_id == 'spec':
                search_spec = ('spec_search', ide.planning.library.search_query, 'Filter specs...')
            elif panel_id == 'plan':
                sel_spec = ide.planning.library.selected_spec
                plan_q = sel_spec.plan_search_query if sel_spec is not None else ''
                search_spec = ('plan_search', plan_q, 'Filter plans...')
            if search_spec is not None:
                field_name, stored_query, placeholder = search_spec
                is_search_active = active_field == field_name
                self.painter.header_filter_field(
                    search_rect,
                    buffer if is_search_active else stored_query,
                    active=is_search_active,
                    placeholder=placeholder,
                    cursor=cursor if is_search_active else None,
                    hovered=mouse_pos is not None and search_rect.collidepoint(mouse_pos),
                )

        # Draw Explore's left-side square mode icon selector (Files | Git Changes | Git History).
        if panel_id == 'explore' and is_full:
            explorer = ide.explorer.explorer
            has_changes = bool(explorer.git_changes.items)
            mode_buttons: tuple[tuple[str, str, bool, tuple[int, int, int] | None], ...] = (
                (
                    'mode_files',
                    'files/file',
                    not explorer.is_changes_mode and not explorer.is_history_mode,
                    None,
                ),
                (
                    'mode_changes',
                    'files/git',
                    explorer.is_changes_mode,
                    theme.color('git_modified') if has_changes else None,
                ),
                ('mode_history', 'ui/history', explorer.is_history_mode, None),
            )
            for key, icon_name, is_active, dot_color in mode_buttons:
                btn_rect = widgets.get(key)
                if btn_rect is None or not header_rect.collidepoint(btn_rect.center):
                    continue
                hovered = mouse_pos is not None and btn_rect.collidepoint(mouse_pos)
                self._draw_header_icon_cell(
                    btn_rect,
                    icon_name,
                    icon_color=(theme.icon_active if (is_active or hovered) else theme.icon_muted),
                    fill=(theme.field if is_active else (theme.background if hovered else None)),
                    border_side='right',
                    active_accent=theme.accent if is_active else None,
                    indicator_dot=dot_color,
                )

        left_bound = header_rect.left + self.painter.scaled_pixels(10)
        for left_key in ('search', 'mode_files', 'mode_changes', 'mode_history'):
            btn_rect = widgets.get(left_key)
            if btn_rect is not None and header_rect.collidepoint(btn_rect.center):
                left_bound = max(left_bound, btn_rect.right + self.painter.scaled_pixels(10))

        right_bound = header_rect.right - self.painter.scaled_pixels(10)
        for btn_key in (
            'new_file',
            'toggle_archived',
            'new_chat',
            'new_spec',
            'new_plan',
            'halt_agent',
        ):
            btn_rect = widgets.get(btn_key)
            if btn_rect is not None and header_rect.collidepoint(btn_rect.center):
                right_bound = min(right_bound, btn_rect.left - self.painter.scaled_pixels(8))

        title_color = theme.text if is_full else header_color
        title_width = self.painter.text_width(title, small=True)
        available_title_rect = pygame.Rect(
            left_bound, header_rect.top, max(10, right_bound - left_bound), header_rect.height
        )
        if not is_full:
            side_inset = max(left_bound - header_rect.left, header_rect.right - right_bound)
            centered_width = header_rect.width - 2 * side_inset
            if title_width <= centered_width:
                self.painter.centered(title, header_rect, title_color, small=True)
            else:
                self.painter.clipped(title, available_title_rect, title_color, small=True, pad=0)
        elif title_width <= available_title_rect.width:
            self.painter.centered(title, available_title_rect, title_color, small=True)
        else:
            self.painter.clipped(title, available_title_rect, title_color, small=True, pad=0)

        if 'toggle_archived' in widgets:
            toggle_rect = widgets['toggle_archived']
            showing_archived = ide.workspace.shows_archived(panel_id)
            hovered = mouse_pos is not None and toggle_rect.collidepoint(mouse_pos)
            self._draw_header_icon_cell(
                toggle_rect,
                'ui/archive',
                icon_color=(theme.icon_active if showing_archived or hovered else theme.icon_muted),
                fill=(theme.field if showing_archived else (theme.background if hovered else None)),
            )
        for create_key, is_active in (
            ('new_file', ide.explorer.explorer.file_action_mode == 'create'),
            ('new_chat', False),
            ('new_spec', creating_spec),
            ('new_plan', creating_plan),
        ):
            if create_key in widgets:
                create_rect = widgets[create_key]
                hovered = mouse_pos is not None and create_rect.collidepoint(mouse_pos)
                self._draw_header_icon_cell(
                    create_rect,
                    'ui/plus',
                    icon_color=(theme.icon_active if (is_active or hovered) else theme.icon),
                    fill=(theme.field if is_active else (theme.background if hovered else None)),
                )
        if 'halt_agent' in widgets and header_rect.collidepoint(widgets['halt_agent'].center):
            self.painter.button(widgets['halt_agent'], 'Halt', theme.color('status_halted'))

    def _draw_panel_footer(
        self,
        footer_rect: pygame.Rect,
        panel_id: str,
        ide: IdeService,
        *,
        creating_spec: bool = False,
        creating_plan: bool = False,
    ) -> None:
        theme = self.painter.theme
        pygame.draw.rect(self.surface, theme.surface, footer_rect)
        pygame.draw.line(
            self.surface,
            theme.border,
            (footer_rect.left, footer_rect.top - 1),
            (footer_rect.right, footer_rect.top - 1),
            1,
        )
        if panel_id == 'explore' and ide.explorer.explorer.is_previewing_image:
            preview = ide.explorer.explorer.image_preview
            hint = (
                EXPLORE_SVG_IMAGE_HINT
                if preview is not None and preview.has_source
                else EXPLORE_IMAGE_HINT
            )
        elif panel_id == 'explore' and ide.explorer.explorer.is_editing:
            hint = (
                EXPLORE_MD_EDIT_HINT
                if ide.explorer.explorer.is_markdown_file
                else EXPLORE_EDIT_HINT
            )
        elif panel_id == 'explore' and ide.explorer.explorer.is_reading_markdown:
            hint = EXPLORE_MD_READ_HINT
        elif panel_id == 'explore' and ide.explorer.explorer.is_history_mode:
            hint = EXPLORE_HISTORY_HINT
        elif panel_id == 'explore' and ide.explorer.explorer.is_changes_mode:
            hint = EXPLORE_CHANGES_HINT
        elif panel_id == 'discover':
            if ide.discover.library.focus_area == 'chat':
                hint = '↑↓/PgUp/PgDn scroll · o block · i/Enter compose · ←/Tab chats · n new · e/d/s/p panels'
            else:
                hint = '↑↓ chats · →/Tab scroll chat · Enter compose · n new · / filter · A archive · b back · e/d/s/p panels'
        elif panel_id == 'spec':
            selected_spec = ide.planning.library.selected_spec
            if creating_spec or (
                selected_spec is None and ide.planning.library.archived_spec_count == 0
            ):
                hint = 'Enter create · Shift+Enter newline · Tab name · Esc cancel'
            elif selected_spec is None:
                hint = 'n new · h show archived · e/d/s/p panels'
            elif ide.workspace.spec_focus_area == 'detail':
                q_part = 'q questions · ' if selected_spec.questions else ''
                val_part = 'v validate · ' if selected_spec.can_validate_criteria else ''
                hint = f'↑↓/PgUp/PgDn scroll · ←/Tab specs · u edit · {val_part}{q_part}c criterion · G plans · e/d/s/p panels'
            elif selected_spec.active_plans:
                q_part = 'q questions · ' if selected_spec.questions else ''
                val_part = 'v validate · ' if selected_spec.can_validate_criteria else ''
                move_part = 'Ctrl+↑↓ move · ' if len(ide.planning.library.open_specs) > 1 else ''
                hint = f'↑↓ specs · →/Tab detail · {move_part}Enter plans · {val_part}{q_part}c criterion · r rename · G regen · A archive'
            elif selected_spec.has_unanswered_questions:
                hint = '↑↓ specs · →/Tab detail · q answer questions · Q ask · u edit · r rename · c criterion · A archive'
            else:
                q_part = 'q decisions · ' if selected_spec.questions else ''
                move_part = 'Ctrl+↑↓ move · ' if len(ide.planning.library.open_specs) > 1 else ''
                hint = f'↑↓ specs · →/Tab detail · {move_part}n new · u edit · {q_part}Q ask · c criterion · G plans · Shift+R zero'
        elif panel_id == 'plan':
            selected_spec = ide.planning.library.selected_spec
            has_multiple_specs = (
                len(
                    ide.planning.library.visible_specs(
                        include_archived=ide.workspace.show_archived_specs
                    )
                )
                > 1
            )
            spec_step_part = 'Alt+↑↓ spec · ' if has_multiple_specs else ''
            if selected_spec is None or not selected_spec.is_valid:
                hint = f'{spec_step_part}Press s, 3, or [ to finish Spec · Ctrl+P palette'
            elif creating_plan or (
                selected_spec.selected_plan is None and selected_spec.archived_plan_count == 0
            ):
                hint = 'Enter create · Shift+Enter newline · Tab switch field · Esc cancel'
            elif ide.workspace.plan_focus_area == 'tasks':
                hint = f'↑↓ tasks · PgUp/PgDn/Home scroll · {spec_step_part}Tab plans · Ctrl+↑↓ move · u edit · m status · t task · y ack · q dev'
            else:
                selected_plan = selected_spec.selected_plan
                if ide.planning.is_agent_running or (
                    selected_plan is not None and selected_plan.status.value == 'in_progress'
                ):
                    exec_hint = 'x halt'
                elif (
                    selected_plan is not None
                    and selected_plan.status.value == 'approved'
                    and selected_plan.approval_countdown > 0.0
                ):
                    exec_hint = 'Space cancel'
                elif selected_plan is not None and selected_plan.status.value == 'halted':
                    exec_hint = 'Space resume'
                elif selected_plan is not None and selected_plan.status.value == 'errored':
                    exec_hint = 'Space retry'
                else:
                    exec_hint = 'Space approve'
                hint = f'↑↓ plans · {spec_step_part}Tab tasks · Ctrl+↑↓ move · {exec_hint} · t task · G gen · i guide · A archive'
        else:
            hint = PANEL_HINTS.get(panel_id, '')
        if hint:
            self.painter.clipped(
                hint,
                footer_rect,
                self.painter.hint_color(),
                small=True,
                pad=10,
                font=self.hint_font,
            )

    def _draw_panel_body(
        self,
        panel_id: str,
        body_rect: pygame.Rect,
        widgets: PanelWidgets,
        ide: IdeService,
        active_field: str | None,
        buffer: str,
        cursor: int | None = None,
        mouse_pos: tuple[int, int] | None = None,
        dragging_splitter: bool = False,
        spec_draft_name: str = '',
        spec_draft_end_state: str = '',
        plan_draft_name: str = '',
        plan_draft_state: str = '',
        discover_draft: str = '',
    ) -> None:
        if panel_id == 'explore':
            draw_explore(
                self.painter,
                body_rect,
                widgets,
                ide.explorer.explorer,
                active_field=active_field,
                buffer=buffer,
                cursor=cursor,
                mouse_pos=mouse_pos,
                dragging_splitter=dragging_splitter,
                agent_running=ide.planning.is_agent_running,
                pulse_clock=ide.workspace.pulse_clock,
            )
        elif panel_id == 'discover':
            draw_discover(
                self.painter,
                body_rect,
                widgets,
                ide.discover.library,
                active_field=active_field,
                buffer=buffer,
                cursor=cursor,
                pulse_clock=ide.workspace.pulse_clock,
                mouse_pos=mouse_pos,
                show_archived=ide.workspace.shows_archived('discover'),
                project_root=ide.project.root,
                discover_draft=discover_draft,
            )
        elif panel_id == 'spec':
            draw_spec(
                self.painter,
                body_rect,
                widgets,
                ide.planning.library,
                active_field=active_field,
                buffer=buffer,
                cursor=cursor,
                pulse_clock=ide.workspace.pulse_clock,
                show_archived=ide.workspace.shows_archived('spec'),
                list_scroll=ide.workspace.spec_list_scroll,
                detail_scroll=ide.workspace.spec_detail_scroll,
                focus_area=ide.workspace.spec_focus_area,
                mouse_pos=mouse_pos,
                spec_draft_name=spec_draft_name,
                spec_draft_end_state=spec_draft_end_state,
                spec_create_mode=ide.workspace.spec_create_mode,
                pending_spec_images=tuple(ide.workspace.pending_spec_images),
                pending_spec_files=tuple(ide.workspace.pending_spec_files),
                timing_expanded=ide.workspace.spec_timing_expanded,
            )
        elif panel_id == 'plan':
            draw_plan(
                self.painter,
                body_rect,
                widgets,
                ide.planning.library,
                active_field=active_field,
                buffer=buffer,
                cursor=cursor,
                pulse_clock=ide.workspace.pulse_clock,
                mouse_pos=mouse_pos,
                show_archived=ide.workspace.shows_archived('plan'),
                show_archived_tasks=ide.workspace.shows_archived('task'),
                list_scroll=ide.workspace.plan_list_scroll,
                detail_scroll=ide.workspace.plan_detail_scroll,
                focus_area=ide.workspace.plan_focus_area,
                plan_draft_name=plan_draft_name,
                plan_draft_state=plan_draft_state,
                timing_expanded=ide.workspace.plan_timing_expanded,
            )

    def _draw_notice(self, text: str, alpha: float, console_top: int) -> None:
        theme = self.painter.theme
        width, height = self.surface.get_size()
        surf = self.painter.glyphs(self.small_font, text, theme.text)
        pad_x = self.painter.scaled_pixels(14)
        pad_y = self.painter.scaled_pixels(8)
        toast_w = min(width - self.painter.scaled_pixels(32), surf.get_width() + 2 * pad_x)
        toast_h = surf.get_height() + 2 * pad_y
        toast_surf = self.painter.acquire_scratch_surface('notice_toast', toast_w, toast_h)
        rad = self.painter.scaled_pixels(6)
        pygame.draw.rect(
            toast_surf, (*theme.overlay, int(240 * alpha)), toast_surf.get_rect(), border_radius=rad
        )
        pygame.draw.rect(
            toast_surf,
            (*theme.accent, int(240 * alpha)),
            toast_surf.get_rect(),
            width=1,
            border_radius=rad,
        )
        text_copy = surf.copy()
        text_copy.set_alpha(int(255 * alpha))
        toast_surf.blit(text_copy, (pad_x, (toast_h - surf.get_height()) // 2))
        toast_y = max(
            self.painter.scaled_pixels(52),
            min(
                height - toast_h - self.painter.scaled_pixels(34),
                console_top - toast_h - self.painter.scaled_pixels(12),
            ),
        )
        self.surface.blit(toast_surf, (width - toast_w - self.painter.scaled_pixels(16), toast_y))
