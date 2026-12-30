from collections import deque
import contextlib
import queue
import signal
import threading
import time

import pygame

from dandy_ide import __version__
from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.agent import is_large_paste
from dandy_ide.domain.animation import (
    EXPLORE_HORIZONTAL_WHEEL_COLS_PER_NOTCH,
    EXPLORE_WHEEL_LINES_PER_NOTCH,
    smooth_damp,
)
from dandy_ide.domain.events import FeedbackEvent
from dandy_ide.domain.exceptions import DandyUsageError
from dandy_ide.domain.keymap import GLOBAL_SCOPE
from dandy_ide.domain.palette import PaletteCategory
from dandy_ide.domain.repositories import Clipboard, FilePicker, WorkspaceLockPort
from dandy_ide.domain.terminal.session import TERMINAL_MAX_HEIGHT_RATIO
from dandy_ide.domain.text.ui_selection import UiTextSelection
from dandy_ide.domain.workspace import PANEL_IDS
from dandy_ide.infrastructure.assets import load_window_icon
from dandy_ide.infrastructure.clipboard import SystemClipboard
from dandy_ide.infrastructure.file_picker import OsFilePicker
from dandy_ide.infrastructure.effects.ambient import (
    DataGoblinSnapshot,
    DataGoblinTracker,
    SynapseBolt,
    SynapseTracker,
    TerminalClimateTracker,
    resolve_ambient_focus,
    resolve_terminal_climate_activity,
)
from dandy_ide.infrastructure.effects.crt_effect import CrtEffect
from dandy_ide.infrastructure.gpu_presenter import WindowPresenter, create_window_presenter
from dandy_ide.infrastructure.key_input import chord_of
from dandy_ide.infrastructure.effects.retro_neon import resolve_retro_neon_focus_rect
from dandy_ide.infrastructure.scale import DEFAULT_WINDOW_SIZE, scaled_window_size
from dandy_ide.infrastructure.effects.screen_effects import map_tube_tv_pointer
from dandy_ide.infrastructure.effects.ui_shaders import (
    ShaderEffect,
    collect_workspace_shader_effects,
    shader_time_seconds,
)
from dandy_ide.infrastructure.workspace_renderer import WorkspaceRenderer
from dandy_ide.infrastructure.workspace_renderer.code_view import code_line_height
from dandy_ide.infrastructure.workspace_renderer.layout_explore import (
    EXPLORE_ROW_GAP,
    EXPLORE_ROW_HEIGHT,
)
from dandy_ide.infrastructure.workspace_renderer.explore_image import compute_image_fit_scale
from dandy_ide.infrastructure.workspace_renderer.geometry import SceneLayout
from dandy_ide.infrastructure.workspace_renderer.layout import layout
from dandy_ide.infrastructure.workspace_renderer.terminal import clear_terminal_row_cache
from dandy_ide.presentation.composition import default_service
from dandy_ide.presentation.copy_routing import (
    allowed_copy_scopes,
    hit_test_copy_target,
    hit_test_selectable_viewport,
    position_from_viewport,
)
from dandy_ide.presentation.display_sync import (
    DisplayProbe,
    DisplaySyncController,
    capture_window_position,
    default_display_probe,
)
from dandy_ide.presentation.markdown_block_cache import BlockCache
from dandy_ide.presentation.render_fingerprint import compute_render_fingerprint
from dandy_ide.presentation.scrollbar_drag import (
    ActiveScrollbarDrag,
    allowed_scrollbar_targets,
    apply_scrollbar_drag,
    begin_scrollbar_drag,
    focus_scrollbar_target,
    hit_test_scrollbar,
)
from dandy_ide.presentation.ui_selection_routing import (
    UI_SELECTION_DRAG_THRESHOLD_PX,
    PendingUiSelectionDrag,
    extract_document_selection,
    hit_test_selectable_document,
    is_interactive_control_hit,
    paragraph_selection_in_document,
    point_from_document,
    select_all_in_document,
    surface_copy_scope,
    surface_scroll_target,
    word_selection_in_document,
)
from dandy_ide.presentation.input_routing import (
    ActivateField,
    AppendTypedText,
    BeginExploreEdit,
    ClearField,
    ClickMarkdownLine,
    CommitField,
    CopyField,
    CopySurface,
    CopyText,
    CutField,
    DeleteBackward,
    DeleteForward,
    DeleteToLineStart,
    DeleteWordBackward,
    DeleteWordForward,
    HandledClick,
    MoveCursor,
    PAGE_SCROLL_VIEWPORT_FRACTION,
    PasteField,
    PickImageAttachment,
    QuitRequested,
    RedoField,
    RemakeSpec,
    RoutingOutcome,
    ScrollActiveView,
    SelectAllField,
    SelectAllSurface,
    StartConsoleSplitterDrag,
    StartCreatePlan,
    StartCreateSpec,
    StartDiagramPanDrag,
    StartHorizontalScrollDrag,
    StartImagePanDrag,
    StartScrollbarDrag,
    StartSplitterDrag,
    StartTerminalDividerDrag,
    StartTerminalSelectionDrag,
    StartTextSelectionDrag,
    ToggleFullScreen,
    ToggleMaximizeWindow,
    UndoField,
    code_editor,
    commands,
    discover,
    explorer,
    overlays,
    page_step_for_capacity,
    plan,
    spec,
    terminal,
    text_entry,
    top_bar,
)

_PANEL_BY_FIELD: dict[str, str] = {
    'explore_search': 'explore',
    'explore_new_file': 'explore',
    'explore_rename': 'explore',
    'explore_find': 'explore',
    'explore_goto_line': 'explore',
    'git_commit_message': 'explore',
    'discover_search': 'discover',
    'discover_input': 'discover',
    'spec_search': 'spec',
    'spec_end_state': 'spec',
    'spec_new_name': 'spec',
    'spec_edit_name': 'spec',
    'spec_edit_end_state': 'spec',
    'spec_edit_context': 'spec',
    'spec_criterion': 'spec',
    'plan_search': 'plan',
    'plan_new_name': 'plan',
    'plan_new_state': 'plan',
    'plan_edit_name': 'plan',
    'plan_edit_state': 'plan',
    'plan_steer': 'plan',
    'plan_task_input': 'plan',
    'plan_edit_task': 'plan',
    'task_instructions': 'plan',
}

_REDRAW_EVENT_NAMES: tuple[str, ...] = (
    'KEYDOWN',
    'KEYUP',
    'TEXTINPUT',
    'MOUSEBUTTONDOWN',
    'MOUSEBUTTONUP',
    'MOUSEMOTION',
    'MOUSEWHEEL',
    'VIDEORESIZE',
    'VIDEOEXPOSE',
    'WINDOWEXPOSED',
    'WINDOWMAXIMIZED',
    'WINDOWRESIZED',
    'WINDOWSIZECHANGED',
    'WINDOWSHOWN',
    'WINDOWRESTORED',
    'WINDOWDISPLAYCHANGED',
    'WINDOWFOCUSGAINED',
    'WINDOWFOCUSLOST',
)

_REDRAW_EVENT_TYPES: frozenset[int] = frozenset(
    event_type
    for name in _REDRAW_EVENT_NAMES
    if isinstance((event_type := getattr(pygame, name, None)), int)
)

_WINDOW_CLOSE_EVENT: int | None = getattr(pygame, 'WINDOWCLOSE', None)
_WINDOW_MAXIMIZED_EVENT: int | None = getattr(pygame, 'WINDOWMAXIMIZED', None)
_WINDOW_RESTORED_EVENT: int | None = getattr(pygame, 'WINDOWRESTORED', None)
_WINDOW_RESIZED_EVENT: int | None = getattr(pygame, 'WINDOWRESIZED', None)
_WINDOW_SIZE_CHANGED_EVENT: int | None = getattr(pygame, 'WINDOWSIZECHANGED', None)
_WINDOW_DISPLAY_CHANGED_EVENT: int | None = getattr(pygame, 'WINDOWDISPLAYCHANGED', None)
_WINDOW_MOVED_EVENT: int | None = getattr(pygame, 'WINDOWMOVED', None)
_WINDOW_FOCUS_GAINED_EVENT: int | None = getattr(pygame, 'WINDOWFOCUSGAINED', None)
_WINDOW_FOCUS_LOST_EVENT: int | None = getattr(pygame, 'WINDOWFOCUSLOST', None)

DISPLAY_MOVE_DEBOUNCE_SECONDS = 0.18
DISPLAY_FOCUS_RECHECK_INTERVAL_SECONDS = 2.0

MINIMUM_WINDOW_SIZE: tuple[int, int] = (640, 420)
IDLE_MIN_WAIT_SECONDS = 0.02
IDLE_MAX_WAIT_SECONDS = 0.25


def _is_key_physically_held(key_code: int) -> bool:
    try:
        pressed = pygame.key.get_pressed()
        return bool(pressed[key_code])
    except (IndexError, TypeError, pygame.error):
        return False


class WorkspaceApp:
    def __init__(
        self,
        size: tuple[int, int] = DEFAULT_WINDOW_SIZE,
        fps: int | None = None,
        service: IdeService | None = None,
        project_arg: str | None = None,
        clipboard: Clipboard | None = None,
        file_picker: FilePicker | None = None,
        display_probe: DisplayProbe | None = None,
        workspace_lock: WorkspaceLockPort | None = None,
    ) -> None:
        self._closed: bool = False
        self._shutdown_requested: bool = False
        self._shutdown_signal_count: int = 0
        created_service: IdeService | None = None
        created_presenter: WindowPresenter | None = None
        pygame.init()
        try:
            created_service = (
                service
                if service is not None
                else default_service(project_arg=project_arg, workspace_lock=workspace_lock)
            )
            self.service: IdeService = created_service
            resolved_probe = (
                display_probe
                if display_probe is not None
                else (default_display_probe if service is None else None)
            )
            self._display_sync = DisplaySyncController(
                probe=resolved_probe, minimum_window_size=MINIMUM_WINDOW_SIZE
            )
            self._clipboard: Clipboard = clipboard if clipboard is not None else SystemClipboard()
            self._file_picker: FilePicker = (
                file_picker if file_picker is not None else OsFilePicker()
            )
            self._image_pick_queue: queue.Queue[tuple[str, tuple[str, ...]]] = queue.Queue()
            self._image_pick_in_flight: bool = False
            initial_size = scaled_window_size(size, self.service.settings.ui_scale)
            icon = load_window_icon()
            self.crt = CrtEffect()
            created_presenter = create_window_presenter(
                title=f'Dandy IDE v{__version__}',
                size=initial_size,
                minimum_size=MINIMUM_WINDOW_SIZE,
                icon=icon,
                crt=self.crt,
            )
            self.presenter: WindowPresenter = created_presenter
            self.window = self.presenter.window
            self.screen = self.presenter.surface
            self.renderer = WorkspaceRenderer(self.screen, message_blocks=BlockCache())
            self._frame_perf_samples: deque[tuple[float, float, bool]] = deque(maxlen=120)
            self.service.set_debug_runtime_metrics_provider(self._collect_runtime_debug_metrics)
            self.clock = pygame.time.Clock()
            self._fps_override: int | None = fps
            self.active_field: str | None = None
            self.buffer: str = ''
            self.cursor: int = 0
            self.selection_anchor: int | None = None
            self._last_active_panel: str = self.service.workspace.active_panel
            self._last_inspected_question_id: str | None = (
                self.service.workspace.inspected_question_id
            )
            self._last_plan_task_focus_key: (
                tuple[str | None, str | None, int | None, bool, bool] | None
            ) = self._plan_task_focus_key()
            self._last_spec_list_key: tuple[str | None, int | None, str | None] | None = (
                self._spec_list_focus_key()
            )
            self._last_plan_list_key: tuple[str | None, str | None, int | None] | None = (
                self._plan_list_focus_key()
            )
            self._last_discover_chat_key: tuple[str | None, int | None] | None = (
                self._discover_chat_focus_key()
            )
            self.creating_spec: bool = False
            self.creating_plan: bool = False
            self.service.set_window_focused(bool(pygame.key.get_focused()))
            self._spec_draft_name: str = ''
            self._spec_draft_end_state: str = ''
            self._plan_draft_name: str = ''
            self._plan_draft_state: str = ''
            self._discover_drafts: dict[str | None, str] = {}
            self._last_discover_draft_key: str | None = self._discover_draft_key()
            self._last_project_root: str = self.service.project.root
            self._last_workspace_reset_count: int = self.service.workspace.reset_count
            self._dragging_splitter: bool = False
            self._dragging_console_splitter: bool = False
            self._dragging_terminal_divider: int | None = None
            self._terminal_selection_drag: tuple[str, int, int] | None = None
            self._last_terminal_keydown_text: str = ''
            self._last_terminal_click_at: float = 0.0
            self._last_terminal_click_pos: tuple[int, int] | None = None
            self._terminal_click_count: int = 0
            self.service.terminal.set_wake_callback(self._wake_event_loop)
            self._dragging_horizontal_scroll: bool = False
            self._scrollbar_drag: ActiveScrollbarDrag | None = None
            self._field_undo: list[tuple[str, int]] = []
            self._field_redo: list[tuple[str, int]] = []
            self._field_selection_drag: str | None = None
            self._last_field_click_at: float = 0.0
            self._last_field_click_pos: tuple[int, int] | None = None
            self._last_field_click_field: str | None = None
            self._field_click_count: int = 0
            self._last_md_block_click: tuple[float, int] = (0.0, -1)
            self._text_selection_drag: tuple[str, bool, tuple[int, int]] | None = None
            self._ui_text_selection: UiTextSelection | None = None
            self._ui_selection_drag: PendingUiSelectionDrag | None = None
            self._ui_click_at: float = 0.0
            self._ui_click_pos: tuple[int, int] | None = None
            self._ui_click_surface: str | None = None
            self._ui_click_count: int = 0
            self._last_text_click_at: float = 0.0
            self._last_text_click_pos: tuple[int, int] | None = None
            self._last_text_click_surface: str | None = None
            self._text_click_count: int = 0
            self._last_editor_keydown_text: str = ''
            self._dragging_image_pan: bool = False
            self._dragging_diagram_pan: bool = False
            self._last_pan_pos: tuple[int, int] | None = None
            self._mouse_pos: tuple[int, int] | None = None
            self._moth_anchor: tuple[float, float] | None = None
            self._moth_anchor_vel: tuple[float, float] = (0.0, 0.0)
            self._last_moth_step_at: float | None = None
            self._neon_focus_edges: tuple[float, float, float, float] | None = None
            self._neon_focus_vel: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
            self._last_neon_step_at: float | None = None
            self._synapse_tracker = SynapseTracker()
            self._terminal_climate_tracker = TerminalClimateTracker()
            self._data_goblin_tracker = DataGoblinTracker()
            self._cursor_mode: str = 'arrow'
            self._is_maximized: bool = False
            self._is_fullscreen: bool = False
            self._was_maximized_before_fullscreen: bool = False
            self._windowed_size: tuple[int, int] = tuple(self.window.size)
            self._windowed_position: tuple[int, int] | None = self._capture_window_position()
            self._held_keys: set[int] = set()
            self._held_unicode_by_key: dict[int, str] = {}
            self._needs_redraw: bool = True
            self._last_layout: SceneLayout | None = None
            self._last_render_fingerprint: tuple[object, ...] | None = None
            self._frames_rendered: int = 0
            self._apply_key_repeat()
            if self._display_sync.probe is not None:
                self.sync_display_for_current_window(allow_resize=True)
        except BaseException:
            if created_presenter is not None:
                with contextlib.suppress(Exception):
                    created_presenter.release()
            if created_service is not None:
                with contextlib.suppress(Exception):
                    created_service.close()
            with contextlib.suppress(Exception):
                pygame.quit()
            self._closed = True
            raise

    @property
    def frames_rendered(self) -> int:
        return self._frames_rendered

    @property
    def is_maximized(self) -> bool:
        return self._is_maximized

    @property
    def is_fullscreen(self) -> bool:
        return self._is_fullscreen

    @property
    def windowed_size(self) -> tuple[int, int]:
        return self._windowed_size

    def mark_dirty(self) -> None:
        self._needs_redraw = True

    def _capture_window_position(self) -> tuple[int, int] | None:
        return capture_window_position(self.window)

    def _snapshot_windowed_geometry(self) -> None:
        if self._is_maximized or self._is_fullscreen:
            return
        self._windowed_size = (
            max(MINIMUM_WINDOW_SIZE[0], int(self.window.size[0])),
            max(MINIMUM_WINDOW_SIZE[1], int(self.window.size[1])),
        )
        self._windowed_position = self._capture_window_position()

    def _sync_window_surface(self) -> None:
        surface = self.presenter.sync_size()
        self.screen = surface
        self.renderer.surface = surface
        self._needs_redraw = True

    def sync_display_for_current_window(
        self, *, allow_resize: bool = True, display_index: int | None = None
    ) -> bool:
        changed, self._windowed_size, self._windowed_position = self._display_sync.sync_for_window(
            window=self.window,
            service=self.service,
            is_maximized=self._is_maximized,
            is_fullscreen=self._is_fullscreen,
            windowed_size=self._windowed_size,
            windowed_position=self._windowed_position,
            sync_surface=self._sync_window_surface,
            allow_resize=allow_resize,
            display_index=display_index,
        )
        if changed:
            self._needs_redraw = True
        return changed

    def toggle_maximize_window(self) -> bool:
        if self._is_fullscreen:
            self.window.set_windowed()
            self._is_fullscreen = False
            self._was_maximized_before_fullscreen = False
            self.window.maximize()
            self._is_maximized = True
        elif self._is_maximized:
            self.window.restore()
            self._is_maximized = False
        else:
            self._snapshot_windowed_geometry()
            self.window.maximize()
            self._is_maximized = True
        self._sync_window_surface()
        self.service.emit(FeedbackEvent.SELECT)
        return self._is_maximized

    def toggle_full_screen(self) -> bool:
        if self._is_fullscreen:
            self.window.set_windowed()
            self._is_fullscreen = False
            if self._was_maximized_before_fullscreen:
                self.window.maximize()
                self._is_maximized = True
            else:
                self._is_maximized = False
                if tuple(self.window.size) != self._windowed_size:
                    self.window.size = self._windowed_size
            self._was_maximized_before_fullscreen = False
        else:
            self._snapshot_windowed_geometry()
            self._was_maximized_before_fullscreen = self._is_maximized
            self.window.set_fullscreen(desktop=True)
            self._is_fullscreen = True
        self._sync_window_surface()
        self.service.emit(FeedbackEvent.SELECT)
        return self._is_fullscreen

    def _apply_pending_window_actions(self) -> None:
        for action in self.service.drain_window_actions():
            if action == 'maximize_window':
                self.toggle_maximize_window()
            elif action == 'toggle_full_screen':
                self.toggle_full_screen()
            elif action == 'clear_ui_caches':
                self.renderer.painter._render_cache.clear()
                self.renderer.painter._wrap_cache.clear()
                clear_blocks = getattr(self.renderer.painter.message_blocks, 'clear', None)
                if callable(clear_blocks):
                    clear_blocks()
                self._needs_redraw = True
            elif action == 'force_redraw':
                self._needs_redraw = True

    def _collect_runtime_debug_metrics(self) -> dict[str, object]:
        samples = list(self._frame_perf_samples)
        count = len(samples)
        if count > 0:
            frame_times = sorted(sample[0] for sample in samples)
            avg_frame = sum(frame_times) / count
            p95_frame = frame_times[min(count - 1, int(count * 0.95))]
            max_frame = frame_times[-1]
            drawn = [sample[1] for sample in samples if sample[2]]
            avg_draw = sum(drawn) / len(drawn) if drawn else 0.0
            draw_ratio = len(drawn) / count
        else:
            avg_frame = p95_frame = max_frame = avg_draw = draw_ratio = 0.0
        settings = self.service.settings
        active_effects = [
            name
            for name, active in (
                ('tube_tv', settings.tube_tv_active),
                ('rain', settings.rain_effect_active),
                ('desk_moths', settings.desk_moths_active),
                ('caustics', settings.caustics_active),
                ('blueprint', settings.blueprint_active),
                ('koi_pond', settings.koi_pond_active),
                ('retro_neon', settings.retro_neon_active),
                ('synapse', settings.synapse_active),
                ('terminal_climate', settings.terminal_climate_active),
                ('data_goblin', settings.data_goblin_active),
            )
            if active
        ]
        blocks = self.renderer.painter.message_blocks
        block_cache_size = len(getattr(blocks, '_cache', ()))
        return {
            'sample_count': count,
            'avg_frame_ms': avg_frame,
            'p95_frame_ms': p95_frame,
            'max_frame_ms': max_frame,
            'avg_draw_ms': avg_draw,
            'draw_ratio': draw_ratio,
            'glyph_cache_size': len(self.renderer.painter._render_cache),
            'wrap_cache_size': len(self.renderer.painter._wrap_cache),
            'block_cache_size': block_cache_size,
            'presenter_backend': self.presenter.backend_name,
            'gpu_accelerated': self.presenter.is_gpu_accelerated,
            'window_size': tuple(self.screen.get_size()),
            'active_effects': tuple(active_effects),
        }

    def _discover_draft_key(self) -> str | None:
        selected_chat = self.service.discover.library.selected_chat
        return selected_chat.id if selected_chat is not None else None

    def _current_discover_draft(self) -> str:
        return self._discover_drafts.get(self._discover_draft_key(), '')

    def _set_current_discover_draft(self, draft_text: str) -> None:
        draft_key = self._discover_draft_key()
        if draft_text:
            self._discover_drafts[draft_key] = draft_text
        else:
            self._discover_drafts.pop(draft_key, None)

    def _clear_current_discover_draft(self, *, extra_key: str | None = None) -> None:
        self._discover_drafts.pop(self._discover_draft_key(), None)
        if extra_key is not None:
            self._discover_drafts.pop(extra_key, None)
        else:
            self._discover_drafts.pop(None, None)

    def _clear_spec_create_draft(self) -> None:
        self.creating_spec = False
        self._spec_draft_name = ''
        self._spec_draft_end_state = ''
        self.service.clear_spec_pending_images()

    def _clear_plan_create_draft(self) -> None:
        self.creating_plan = False
        self._plan_draft_name = ''
        self._plan_draft_state = ''

    def _clear_all_drafts(self) -> None:
        self._discover_drafts.clear()
        self._clear_spec_create_draft()
        self._clear_plan_create_draft()

    def _blur_field(self) -> None:
        if self.active_field in ('explore_new_file', 'explore_rename'):
            self.service.explorer_cancel_file_action()
        self.active_field = None
        self.buffer = ''
        self.cursor = 0
        self.selection_anchor = None
        self._field_undo.clear()
        self._field_redo.clear()
        self._field_selection_drag = None

    def _record_field_undo(self) -> None:
        snapshot = (self.buffer, self.cursor)
        if not self._field_undo or self._field_undo[-1] != snapshot:
            self._field_undo.append(snapshot)
            if len(self._field_undo) > 100:
                del self._field_undo[:-100]
        self._field_redo.clear()

    def _try_begin_field_mouse_edit(self, position: tuple[int, int]) -> bool:
        hitbox = self.renderer.painter.active_field_hitbox
        if hitbox is None or not hitbox.rect.collidepoint(position):
            return False
        palette = self.service.palette.palette
        if palette.open:
            if hitbox.field_name != 'command_palette':
                return False
            target_kind = 'palette'
            current_text = palette.query
            current_cursor = palette.cursor
            current_anchor = palette.selection_anchor
        elif self.active_field is not None and hitbox.field_name == self.active_field:
            target_kind = 'field'
            current_text = self.buffer
            current_cursor = self.cursor
            current_anchor = self.selection_anchor
        else:
            return False

        target_index = min(
            len(current_text), hitbox.index_at_point(self.renderer.painter, position)
        )
        now = time.monotonic()
        if (
            self._last_field_click_field == hitbox.field_name
            and self._last_field_click_pos is not None
            and (now - self._last_field_click_at) <= 0.38
            and abs(position[0] - self._last_field_click_pos[0]) <= 8
            and abs(position[1] - self._last_field_click_pos[1]) <= 8
        ):
            self._field_click_count = (self._field_click_count % 3) + 1
        else:
            self._field_click_count = 1
        self._last_field_click_at = now
        self._last_field_click_pos = position
        self._last_field_click_field = hitbox.field_name

        shift_held = bool(pygame.key.get_mods() & pygame.KMOD_SHIFT)
        if self._field_click_count == 1:
            new_anchor = (
                (current_anchor if current_anchor is not None else current_cursor)
                if shift_held
                else target_index
            )
            new_cursor = target_index
            self._field_selection_drag = target_kind
        elif self._field_click_count == 2:
            word_start, word_end = text_entry.word_span_at(current_text, target_index)
            new_anchor = word_start
            new_cursor = word_end
            self._field_selection_drag = None
        else:
            new_anchor = 0
            new_cursor = len(current_text)
            self._field_selection_drag = None

        if target_kind == 'palette':
            self.service.palette_set_selection(new_anchor, new_cursor)
        else:
            self.selection_anchor = new_anchor
            self.cursor = new_cursor
        self._ui_text_selection = None
        self._ui_selection_drag = None
        return True

    def _update_field_selection_drag(self, position: tuple[int, int]) -> None:
        hitbox = self.renderer.painter.active_field_hitbox
        if hitbox is None:
            return
        idx = hitbox.index_at_point(self.renderer.painter, position)
        if self._field_selection_drag == 'palette':
            palette = self.service.palette.palette
            if palette.open:
                self.service.palette_set_selection(
                    palette.selection_anchor, max(0, min(len(palette.query), idx))
                )
        elif self._field_selection_drag == 'field' and self.active_field is not None:
            self.cursor = max(0, min(len(self.buffer), idx))

    def _copy_payload(self, text: str, notice: str) -> bool:
        if not text:
            return False
        self._clipboard.set_text(text)
        self.service.emit(FeedbackEvent.SELECT)
        self.service.show_notice(notice)
        return True

    def _copy_active_surface(self) -> bool:
        if self._last_layout is not None and self._ui_text_selection is not None:
            selected_ui_text = extract_document_selection(
                self._ui_text_selection,
                self._last_layout.get('selectable_documents', {}),
                self._last_layout,
            )
            if selected_ui_text:
                return self._copy_payload(selected_ui_text, 'Copied selection')
        service = self.service
        if service.workspace.inspected_deviation_id is not None:
            ctx = service.inspected_deviation_context()
            if ctx is not None:
                _spec, _plan, _task, deviation, _pos, _total = ctx
                if deviation.summary:
                    return self._copy_payload(deviation.summary, 'Copied deviation')
        if service.workspace.inspected_question_id is not None:
            q_ctx = service.inspected_question_context()
            if q_ctx is not None:
                _spec, question, _pos, _total = q_ctx
                parts = [question.question]
                if question.context:
                    parts.append(question.context)
                if question.options:
                    parts.append(
                        '\n'.join(f'{idx + 1}. {opt}' for idx, opt in enumerate(question.options))
                    )
                if question.answered and question.answer:
                    parts.append(f'Decision: {question.answer}')
                return self._copy_payload('\n\n'.join(parts), 'Copied question')
        if service.console.console.open:
            chosen_console = service.console.console.selected_copy_text()
            if chosen_console is not None:
                payload, notice = chosen_console
                return self._copy_payload(payload, notice)
        panel = service.workspace.active_panel
        if panel == 'explore':
            explorer = service.explorer.explorer
            if explorer.is_showing_diff:
                diff_text = explorer.selected_diff_text()
                if diff_text:
                    notice = (
                        'Copied diff selection'
                        if explorer.has_diff_selection
                        else 'Copied diff to clipboard'
                    )
                    return self._copy_payload(diff_text, notice)
            elif explorer.selected_file and explorer.content:
                has_sel = explorer.has_viewer_selection
                sel = explorer.text_selection
                text = explorer.selected_viewer_text()
                if has_sel and sel is not None:
                    if sel.line_mode:
                        lo, hi = sel.line_range
                        count = hi - lo + 1
                        notice = f'Copied {count} line{"s" if count != 1 else ""}'
                    else:
                        notice = 'Copied selection'
                else:
                    notice = 'Copied file to clipboard'
                return self._copy_payload(text, notice)
        elif panel == 'discover':
            chat = service.discover.library.selected_chat
            if chat is not None and chat.messages:
                assistant_messages = [
                    msg for msg in chat.messages if msg.role == 'assistant' and msg.content
                ]
                chosen = assistant_messages[-1] if assistant_messages else chat.messages[-1]
                if chosen.content:
                    return self._copy_payload(chosen.content, 'Copied message to clipboard')
        elif panel == 'spec':
            spec = service.planning.library.selected_spec
            if spec is not None and (spec.end_state or spec.title):
                return self._copy_payload(spec.end_state or spec.title, 'Copied spec to clipboard')
        elif panel == 'plan':
            spec = service.planning.library.selected_spec
            plan = spec.selected_plan if spec is not None else None
            if plan is not None:
                task = plan.selected_task
                if service.workspace.plan_focus_area == 'tasks' and task is not None:
                    return self._copy_payload(task.instructions, 'Copied task to clipboard')
                if plan.planned_state or plan.name:
                    return self._copy_payload(
                        plan.planned_state or plan.name, 'Copied plan to clipboard'
                    )
        return False

    def _viewport_lines(self, surface: str) -> tuple[str, ...]:
        if surface == 'code':
            return self.service.explorer.explorer.lines
        if surface == 'diff':
            explorer_state = self.service.explorer.explorer
            return explorer_state.git_changes.diff_text_lines(
                history_mode=explorer_state.is_history_mode
            )
        if surface == 'console':
            return tuple(entry.message for entry in self.service.console.console.filtered_entries())
        return ()

    def _current_scope_for_surface(self, surface: str) -> str | None:
        workspace = self.service.workspace
        if surface == 'deviation_inspector':
            return workspace.inspected_deviation_id
        if surface == 'question_inspector':
            return workspace.inspected_question_id
        if surface == 'discover':
            chat = self.service.discover.library.selected_chat
            return chat.id if (workspace.active_panel == 'discover' and chat is not None) else None
        if surface == 'spec':
            spec_obj = self.service.planning.library.selected_spec
            return (
                spec_obj.id if (workspace.active_panel == 'spec' and spec_obj is not None) else None
            )
        if surface == 'plan':
            plan_obj = self.service.planning.library.selected_plan
            return (
                plan_obj.id if (workspace.active_panel == 'plan' and plan_obj is not None) else None
            )
        if surface == 'explore_markdown':
            explorer_state = self.service.explorer.explorer
            if workspace.active_panel == 'explore' and explorer_state.is_reading_markdown:
                return explorer_state.selected_file or ''
            return None
        return None

    def _validate_ui_selection(self) -> None:
        selection = self._ui_text_selection
        if selection is None:
            return
        explorer_state = self.service.explorer.explorer
        console_state = self.service.console.console
        if (
            console_state.has_selection
            or explorer_state.has_viewer_selection
            or explorer_state.has_diff_selection
        ):
            self._ui_text_selection = None
            self._ui_selection_drag = None
            return
        expected_scope = self._current_scope_for_surface(selection.surface)
        if expected_scope is None or expected_scope != selection.scope_id:
            self._ui_text_selection = None
            self._ui_selection_drag = None

    def _select_all_active_surface(self) -> bool:
        if self._last_layout is None:
            return False
        documents = self._last_layout.get('selectable_documents', {})
        workspace = self.service.workspace
        preferred_surface: str | None = None
        if workspace.inspected_deviation_id is not None:
            preferred_surface = 'deviation_inspector'
        elif workspace.inspected_question_id is not None:
            preferred_surface = 'question_inspector'
        elif (
            workspace.active_panel == 'explore'
            and self.service.explorer.explorer.is_reading_markdown
        ):
            preferred_surface = 'explore_markdown'
        elif workspace.active_panel in ('discover', 'spec', 'plan'):
            preferred_surface = workspace.active_panel
        if preferred_surface is None:
            return False
        document = documents.get(preferred_surface)
        if document is None:
            return False
        if surface_copy_scope(preferred_surface) not in allowed_copy_scopes(self._last_layout):
            return False
        selected = select_all_in_document(document)
        if selected is None or selected.is_empty:
            return False
        self._ui_text_selection = selected
        self.service.emit(FeedbackEvent.SELECT)
        return True

    def _try_begin_ui_selection(self, position: tuple[int, int]) -> bool:
        if self._last_layout is None:
            return False
        allowed_scroll = allowed_scrollbar_targets(self._last_layout)
        if (
            hit_test_scrollbar(
                self._last_layout.get('scrollbars', []), position, allowed_targets=allowed_scroll
            )
            is not None
        ):
            return False
        if (
            hit_test_copy_target(
                self._last_layout.get('copy_targets', []),
                position,
                allowed_scopes=allowed_copy_scopes(self._last_layout),
            )
            is not None
        ):
            return False
        documents = self._last_layout.get('selectable_documents', {})
        document = hit_test_selectable_document(documents, position, self._last_layout)
        if document is None:
            return False
        if is_interactive_control_hit(document.surface, position, self._last_layout):
            return False
        if document.surface == 'explore_markdown':
            on_text = any(line.rect.collidepoint(position) for line in document.lines)
            if not on_text:
                return False
        elif document.surface in ('spec', 'plan'):
            on_text = any(line.rect.inflate(4, 2).collidepoint(position) for line in document.lines)
            if not on_text:
                return False

        point = point_from_document(document, position, self.renderer.painter)
        if point is None:
            return False

        if self.active_field is not None:
            self._blur_field()
        self.service.explorer.explorer.clear_viewer_selection()
        self.service.explorer.explorer.clear_diff_selection()
        self.service.console.console.clear_selection()

        now = time.monotonic()
        same_spot = (
            self._ui_click_surface == document.surface
            and self._ui_click_pos is not None
            and abs(position[0] - self._ui_click_pos[0]) <= 6
            and abs(position[1] - self._ui_click_pos[1]) <= 6
            and (now - self._ui_click_at) <= 0.40
        )
        click_count = (self._ui_click_count + 1) if same_spot else 1
        self._ui_click_at = now
        self._ui_click_pos = position
        self._ui_click_surface = document.surface
        self._ui_click_count = click_count

        if click_count == 2:
            word_sel = word_selection_in_document(document, point)
            self._ui_text_selection = word_sel
            self._ui_selection_drag = None
            return True
        if click_count >= 3:
            para_sel = paragraph_selection_in_document(document, point)
            self._ui_text_selection = para_sel
            self._ui_selection_drag = None
            return True

        shift_held = bool(pygame.key.get_mods() & pygame.KMOD_SHIFT)
        existing = self._ui_text_selection
        if (
            shift_held
            and existing is not None
            and existing.surface == document.surface
            and existing.scope_id == document.scope_id
        ):
            self._ui_text_selection = UiTextSelection(
                surface=document.surface,
                scope_id=document.scope_id,
                anchor=existing.anchor,
                focus=point,
            )
            self._ui_selection_drag = PendingUiSelectionDrag(
                surface=document.surface,
                scope_id=document.scope_id,
                anchor=existing.anchor,
                down_pos=position,
                shift_held=True,
                started_drag=True,
                had_existing_selection=True,
            )
            return True

        had_existing = existing is not None and not existing.is_empty
        self._ui_selection_drag = PendingUiSelectionDrag(
            surface=document.surface,
            scope_id=document.scope_id,
            anchor=point,
            down_pos=position,
            shift_held=False,
            started_drag=False,
            had_existing_selection=had_existing,
        )
        return True

    def _update_ui_selection_drag(self, position: tuple[int, int]) -> None:
        drag = self._ui_selection_drag
        if drag is None or self._last_layout is None:
            return
        if not drag.started_drag:
            dx = abs(position[0] - drag.down_pos[0])
            dy = abs(position[1] - drag.down_pos[1])
            if dx < UI_SELECTION_DRAG_THRESHOLD_PX and dy < UI_SELECTION_DRAG_THRESHOLD_PX:
                return
            drag.started_drag = True
        document = self._last_layout.get('selectable_documents', {}).get(drag.surface)
        if document is None or document.scope_id != drag.scope_id:
            return
        focus_point = point_from_document(document, position, self.renderer.painter)
        if focus_point is None:
            return
        self._ui_text_selection = UiTextSelection(
            surface=drag.surface, scope_id=drag.scope_id, anchor=drag.anchor, focus=focus_point
        )

    def _step_ui_selection_autoscroll(self, elapsed: float) -> None:
        drag = self._ui_selection_drag
        if (
            drag is None
            or not drag.started_drag
            or self._mouse_pos is None
            or self._last_layout is None
            or elapsed <= 0.0
        ):
            return
        document = self._last_layout.get('selectable_documents', {}).get(drag.surface)
        if document is None or document.scope_id != drag.scope_id:
            return
        mouse_y = self._mouse_pos[1]
        overshoot = 0
        if mouse_y < document.clip_rect.top:
            overshoot = mouse_y - document.clip_rect.top
        elif mouse_y > document.clip_rect.bottom:
            overshoot = mouse_y - document.clip_rect.bottom
        if overshoot == 0:
            return
        scroll_target = surface_scroll_target(drag.surface)
        if scroll_target is None:
            return
        speed_factor = max(0.35, min(3.5, abs(overshoot) / 28.0))
        direction = 1.0 if overshoot > 0 else -1.0
        step = direction * speed_factor * max(0.016, elapsed) * 10.0
        if scroll_target == 'discover_messages':
            self._scroll_active_view('discover_chat', delta_steps=step)
        elif scroll_target == 'explore_markdown':
            self._scroll_active_view('explore_viewer', delta_steps=step)
        elif scroll_target in ('spec_detail', 'plan_detail'):
            self._scroll_active_view(scroll_target, delta_steps=step)
        elif scroll_target == 'deviation_inspector':
            self.service.scroll_deviation_inspector(step)
        elif scroll_target == 'question_inspector':
            self.service.scroll_question_inspector(step)
        self._update_ui_selection_drag(self._mouse_pos)

    def _begin_text_selection(
        self, surface: str, line_mode: bool, position: tuple[int, int]
    ) -> None:
        self._ui_text_selection = None
        self._ui_selection_drag = None
        lines = self._viewport_lines(surface)
        if not lines:
            return
        viewport = (
            self._last_layout.get('text_viewports', {}).get(surface)
            if self._last_layout is not None
            else None
        )
        if viewport is None:
            return
        text_pos = position_from_viewport(viewport, position, lines, painter=self.renderer.painter)
        now = time.monotonic()
        same_spot = (
            self._last_text_click_surface == surface
            and self._last_text_click_pos is not None
            and abs(position[0] - self._last_text_click_pos[0]) <= 6
            and abs(position[1] - self._last_text_click_pos[1]) <= 6
            and (now - self._last_text_click_at) <= 0.40
        )
        click_count = (self._text_click_count + 1) if same_spot else 1
        self._last_text_click_at = now
        self._last_text_click_pos = position
        self._last_text_click_surface = surface
        self._text_click_count = click_count

        shift_held = bool(pygame.key.get_mods() & pygame.KMOD_SHIFT)
        explorer_state = self.service.explorer.explorer
        console_state = self.service.console.console

        if not line_mode and click_count == 2:
            if surface == 'code':
                explorer_state.select_viewer_word(text_pos.line, text_pos.column)
                if explorer_state.is_editing and explorer_state.text_selection is not None:
                    explorer_state.set_editor_cursor(
                        explorer_state.text_selection.focus, clear_selection=False
                    )
            elif surface == 'diff':
                explorer_state.select_diff_word(text_pos.line, text_pos.column)
            elif surface == 'console':
                console_state.select_word(text_pos.line, text_pos.column)
            self._text_selection_drag = None
            return
        if not line_mode and click_count >= 3:
            if surface == 'code':
                explorer_state.select_viewer_line(text_pos.line)
                if explorer_state.is_editing and explorer_state.text_selection is not None:
                    explorer_state.set_editor_cursor(
                        explorer_state.text_selection.focus, clear_selection=False
                    )
            elif surface == 'diff':
                explorer_state.select_diff_line(text_pos.line)
            elif surface == 'console':
                console_state.select_entry(text_pos.line)
            self._text_selection_drag = None
            return

        if surface == 'code':
            if (
                line_mode
                and not shift_held
                and not explorer_state.is_editing
                and explorer_state.gutter_changes.hunk_at_line(text_pos.line + 1) is not None
            ):
                self.service.explorer_peek_gutter_hunk(text_pos.line + 1)
                self._text_selection_drag = None
                return
            if shift_held and explorer_state.text_selection is not None:
                explorer_state.extend_viewer_selection(
                    text_pos, line_mode=line_mode or explorer_state.text_selection.line_mode
                )
            else:
                explorer_state.set_viewer_selection(text_pos, text_pos, line_mode=line_mode)
            if explorer_state.is_editing:
                explorer_state.set_editor_cursor(text_pos, clear_selection=False)
        elif surface == 'diff':
            if shift_held and explorer_state.diff_selection is not None:
                explorer_state.extend_diff_selection(
                    text_pos, line_mode=line_mode or explorer_state.diff_selection.line_mode
                )
            else:
                explorer_state.set_diff_selection(text_pos, text_pos, line_mode=line_mode)
        elif surface == 'console':
            if shift_held and console_state.text_selection is not None:
                console_state.extend_text_selection(
                    text_pos, line_mode=line_mode or console_state.text_selection.line_mode
                )
            else:
                console_state.set_text_selection(text_pos, text_pos, line_mode=line_mode)
        self._text_selection_drag = (surface, line_mode, position)

    def _update_text_selection_drag(self, position: tuple[int, int]) -> None:
        if self._text_selection_drag is None or self._last_layout is None:
            return
        surface, line_mode, _down_pos = self._text_selection_drag
        viewport = self._last_layout.get('text_viewports', {}).get(surface)
        if viewport is None:
            return
        lines = self._viewport_lines(surface)
        if not lines:
            return
        text_pos = position_from_viewport(viewport, position, lines, painter=self.renderer.painter)
        if surface == 'code':
            self.service.explorer.explorer.extend_viewer_selection(text_pos, line_mode=line_mode)
            if self.service.explorer.explorer.is_editing:
                self.service.explorer.explorer.set_editor_cursor(text_pos, clear_selection=False)
        elif surface == 'diff':
            self.service.explorer.explorer.extend_diff_selection(text_pos, line_mode=line_mode)
        elif surface == 'console':
            self.service.console.console.extend_text_selection(text_pos, line_mode=line_mode)

    def _sync_active_field_buffer(self) -> None:
        if self.active_field == 'explore_search':
            self.service.explorer.set_search(self.buffer)
        elif self.active_field == 'explore_find':
            self.service.explorer_set_find_query(self.buffer)
        elif self.active_field == 'explore_goto_line':
            self.service.explorer.explorer.goto_line.query = self.buffer
        elif self.active_field == 'repo_search_query':
            self.service.set_repo_search_query(self.buffer)
        elif self.active_field == 'debug_search':
            self.service.diagnostics.set_search_query(self.buffer)
        elif self.active_field == 'terminal_search':
            self.service.terminal.set_search_query(self.buffer)
        elif self.active_field == 'llm_host':
            self.service.workspace.llm_draft_host = self.buffer
        elif self.active_field == 'llm_api_key':
            self.service.workspace.llm_draft_api_key = self.buffer
        elif self.active_field == 'llm_default_model':
            self.service.workspace.llm_draft_default_model = self.buffer
        elif self.active_field == 'llm_thinking_model':
            self.service.workspace.llm_draft_thinking_model = self.buffer
        elif self.active_field == 'git_commit_message':
            self.service.git_set_commit_message(self.buffer)
        elif self.active_field == 'git_branch_filter':
            changes = self.service.explorer.explorer.git_changes
            changes.branch_filter = self.buffer
            changes.branch_dropdown_scroll = 0
            changes.branch_dropdown_selected_index = 0
        elif self.active_field == 'discover_input':
            self._set_current_discover_draft(self.buffer)
        elif self.active_field == 'discover_search':
            self.service.discover.set_search(self.buffer)
        elif self.active_field == 'spec_search':
            self.service.set_spec_search(self.buffer)
        elif self.active_field == 'plan_search':
            self.service.set_plan_search(self.buffer)
        elif self.active_field == 'plan_new_name':
            self._plan_draft_name = self.buffer
        elif self.active_field == 'plan_new_state':
            self._plan_draft_state = self.buffer
        elif self.active_field == 'spec_end_state':
            self._spec_draft_end_state = self.buffer
        elif self.active_field == 'spec_new_name':
            self._spec_draft_name = self.buffer

    def _is_repeat_keydown(self, event: pygame.event.Event) -> bool:
        if bool(getattr(event, 'repeat', False)):
            return True
        return event.key in self._held_keys and _is_key_physically_held(event.key)

    def _resolved_unicode(self, event: pygame.event.Event, *, is_repeat: bool) -> str:
        raw_unicode = getattr(event, 'unicode', '')
        if raw_unicode:
            self._held_unicode_by_key[event.key] = raw_unicode
            return raw_unicode
        if not is_repeat:
            self._held_unicode_by_key.pop(event.key, None)
            return ''
        if event.mod & (pygame.KMOD_CTRL | pygame.KMOD_ALT):
            return ''
        return self._held_unicode_by_key.get(event.key, '')

    def _sync_field_focus(self) -> None:
        if (
            self.service.project.root != self._last_project_root
            or self.service.workspace.reset_count != self._last_workspace_reset_count
        ):
            self._last_project_root = self.service.project.root
            self._last_workspace_reset_count = self.service.workspace.reset_count
            self._clear_all_drafts()
        active_panel = self.service.workspace.active_panel
        entered_discover = active_panel == 'discover' and self._last_active_panel != 'discover'
        self._last_active_panel = active_panel
        if self.active_field is not None:
            owner_panel = _PANEL_BY_FIELD.get(self.active_field)
            if (
                (owner_panel is not None and owner_panel != active_panel)
                or (
                    self.active_field
                    in ('llm_host', 'llm_api_key', 'llm_default_model', 'llm_thinking_model')
                    and (
                        not self.service.workspace.connection_dropdown_open
                        or not self.service.workspace.connection_editing
                    )
                )
                or (
                    self.active_field == 'project_open_path'
                    and not self.service.workspace.project_dropdown_open
                )
                or (
                    self.active_field in ('git_branch_filter', 'git_new_branch')
                    and not self.service.workspace.branch_dropdown_open
                )
                or (
                    self.active_field == 'git_commit_message'
                    and not self.service.explorer.explorer.is_changes_mode
                )
                or (
                    self.active_field == 'question_answer'
                    and self.service.workspace.inspected_question_id is None
                )
                or (
                    self.active_field == 'explore_find'
                    and not self.service.explorer.explorer.in_file_search.open
                )
                or (
                    self.active_field == 'explore_goto_line'
                    and not self.service.explorer.explorer.goto_line.open
                )
                or (
                    self.active_field == 'explore_new_file'
                    and self.service.explorer.explorer.file_action_mode != 'create'
                )
                or (
                    self.active_field == 'explore_rename'
                    and self.service.explorer.explorer.file_action_mode != 'rename'
                )
                or (
                    self.active_field == 'repo_search_query'
                    and not self.service.explorer.explorer.repo_search.open
                )
                or (
                    self.active_field == 'debug_search'
                    and self.service.workspace.debug_inspector is None
                )
                or (
                    self.active_field == 'terminal_search'
                    and (
                        not self.service.terminal.is_open
                        or not self.service.terminal.workspace.search.open
                    )
                )
            ):
                self._blur_field()
        current_discover_draft_key = self._discover_draft_key()
        if (
            self.active_field == 'discover_input'
            and current_discover_draft_key != self._last_discover_draft_key
        ):
            self.buffer = self._discover_drafts.get(current_discover_draft_key, '')
            self.cursor = len(self.buffer)
            self.selection_anchor = None
        self._last_discover_draft_key = current_discover_draft_key
        if self.active_field == 'git_commit_message':
            external_commit_msg = self.service.explorer.explorer.git_changes.commit_message
            if external_commit_msg != self.buffer:
                self.buffer = external_commit_msg
                self.cursor = len(self.buffer)
                self.selection_anchor = None
        if entered_discover and self.active_field is None:
            self.service.discover.set_focus_area('sidebar')
        current_question_id = self.service.workspace.inspected_question_id
        if current_question_id != self._last_inspected_question_id:
            self._last_inspected_question_id = current_question_id
            if current_question_id is not None:
                self.active_field = 'question_answer'
                self.buffer = ''
                self.cursor = 0
                self.selection_anchor = None
            elif self.active_field == 'question_answer':
                self._blur_field()
        elif current_question_id is not None and self.active_field != 'question_answer':
            self.active_field = 'question_answer'
            self.buffer = ''
            self.cursor = 0
            self.selection_anchor = None

    def _is_code_editor_active(self) -> bool:
        service = self.service
        return (
            self.active_field is None
            and not service.palette.palette.open
            and not service.console.console.open
            and not service.settings.open
            and not service.keymap_open
            and service.workspace.inspected_deviation_id is None
            and service.workspace.inspected_question_id is None
            and not service.explorer.explorer.repo_search.open
            and not service.workspace.project_dropdown_open
            and not service.workspace.branch_dropdown_open
            and not service.workspace.connection_dropdown_open
            and not service.workspace.system_dropdown_open
            and service.workspace.active_panel == 'explore'
            and service.explorer.explorer.is_editing
            and service.explorer.explorer.focus_area == 'viewer'
        )

    def _editor_viewport_dimensions(self) -> tuple[int, int]:
        vp = (
            self._last_layout.get('text_viewports', {}).get('code')
            if self._last_layout is not None
            else None
        )
        if vp is not None:
            vis_lines = max(4, vp.body_rect.height // max(1, vp.line_height))
            vis_cols = max(10, vp.text_rect.width // max(1, vp.char_width))
            return vis_lines, vis_cols
        return 24, 80

    def _viewer_visible_columns(self, code_area: pygame.Rect) -> int:
        painter = self.renderer.painter
        character_width = painter.space_width(painter.code_font)
        left_pad = painter.scaled_pixels(8)
        right_pad = painter.scaled_pixels(22)
        viewport_width = max(1, code_area.width - left_pad - right_pad)
        return max(1, viewport_width // character_width)

    def _plan_task_focus_key(self) -> tuple[str | None, str | None, int | None, bool, bool] | None:
        if self.service.workspace.active_panel != 'plan':
            return None
        spec = self.service.planning.library.selected_spec
        plan = spec.selected_plan if spec is not None else None
        if plan is None:
            return None
        selected_task = plan.selected_task
        editing_state = self.active_field == 'plan_edit_state'
        if selected_task is None:
            return (plan.id, None, None, False, editing_state)
        visible_tasks = plan.visible_tasks(
            include_archived=self.service.workspace.show_archived_tasks
        )
        task_index = next(
            (index for index, item in enumerate(visible_tasks) if item.id == selected_task.id), None
        )
        return (
            plan.id,
            selected_task.id,
            task_index,
            self.active_field == 'plan_edit_task',
            editing_state,
        )

    def _spec_list_focus_key(self) -> tuple[str | None, int | None, str | None] | None:
        if self.service.workspace.active_panel != 'spec':
            return None
        selected_spec = self.service.planning.library.selected_spec
        if selected_spec is None:
            return (None, None, None)
        visible_specs = self.service.planning.library.visible_specs(
            include_archived=self.service.workspace.show_archived_specs
        )
        spec_index = next(
            (index for index, item in enumerate(visible_specs) if item.id == selected_spec.id), None
        )
        active_spec_editor = (
            self.active_field
            if self.active_field in ('spec_edit_end_state', 'spec_edit_context')
            else None
        )
        return (selected_spec.id, spec_index, active_spec_editor)

    def _plan_list_focus_key(self) -> tuple[str | None, str | None, int | None] | None:
        if self.service.workspace.active_panel != 'plan':
            return None
        spec = self.service.planning.library.selected_spec
        if spec is None:
            return None
        plan = spec.selected_plan
        if plan is None:
            return (spec.id, None, None)
        visible_plans = spec.visible_plans(
            include_archived=self.service.workspace.show_archived_plans
        )
        plan_index = next(
            (index for index, item in enumerate(visible_plans) if item.id == plan.id), None
        )
        return (spec.id, plan.id, plan_index)

    def _discover_chat_focus_key(self) -> tuple[str | None, int | None] | None:
        if self.service.workspace.active_panel != 'discover':
            return None
        chat = self.service.discover.library.selected_chat
        if chat is None:
            return (None, None)
        visible_chats = self.service.discover.library.visible_chats(
            include_archived=self.service.workspace.show_archived_chats
        )
        chat_index = next(
            (index for index, item in enumerate(visible_chats) if item.id == chat.id), None
        )
        return (chat.id, chat_index)

    def _scroll_span_into_view(
        self,
        scroll_key: str,
        span: tuple[int, int] | None,
        total_height: int,
        capacity: int,
        *,
        scroll_to: object,
    ) -> None:
        if span is None or capacity <= 0 or total_height <= capacity:
            return
        row_top, row_bottom = span
        max_scroll = max(0, total_height - capacity)
        current_target = self.service.workspace.smooth_scroll_target(scroll_key)
        desired_scroll: float | None = None
        if row_bottom - row_top >= capacity:
            if row_top != current_target:
                desired_scroll = float(row_top)
        elif row_top < current_target:
            desired_scroll = float(row_top)
        elif row_bottom > current_target + capacity:
            desired_scroll = float(row_bottom - capacity)
        if desired_scroll is not None and callable(scroll_to):
            scroll_to(
                desired_scroll, max_scroll=max_scroll, animated=self.service.settings.animations
            )

    def _ensure_selected_items_visible(self) -> None:
        plan_task_key = self._plan_task_focus_key()
        plan_list_key = self._plan_list_focus_key()
        spec_list_key = self._spec_list_focus_key()
        discover_chat_key = self._discover_chat_focus_key()

        need_plan_task = (
            plan_task_key is not None and plan_task_key != self._last_plan_task_focus_key
        )
        need_plan_list = plan_list_key is not None and plan_list_key != self._last_plan_list_key
        need_spec_list = spec_list_key is not None and spec_list_key != self._last_spec_list_key
        need_discover_list = (
            discover_chat_key is not None and discover_chat_key != self._last_discover_chat_key
        )
        if not (need_plan_task or need_plan_list or need_spec_list or need_discover_list):
            return

        rects = layout(
            self.screen.get_size(),
            self.service,
            creating_spec=self.creating_spec,
            creating_plan=self.creating_plan,
            active_field=self.active_field,
            painter=self.renderer.painter,
        )
        animated = self.service.settings.animations

        if need_plan_task and plan_task_key is not None:
            previous_key = self._last_plan_task_focus_key
            self._last_plan_task_focus_key = plan_task_key
            plan_widgets = rects['widgets'].get('plan', {})
            detail_total = int(plan_widgets.get('detail_total', 0))
            detail_capacity = int(plan_widgets.get('detail_capacity', 0))
            if plan_task_key[4]:
                self._scroll_span_into_view(
                    'plan_detail',
                    plan_widgets.get('edit_state_span'),
                    detail_total,
                    detail_capacity,
                    scroll_to=self.service.scroll_plan_detail_to,
                )
            elif plan_task_key[1] is not None:
                switched_plan = previous_key is not None and previous_key[0] != plan_task_key[0]
                if not switched_plan or (plan_task_key[2] is not None and plan_task_key[2] > 0):
                    self._scroll_span_into_view(
                        'plan_detail',
                        plan_widgets.get('selected_task_span'),
                        detail_total,
                        detail_capacity,
                        scroll_to=self.service.scroll_plan_detail_to,
                    )

        if need_plan_list and plan_list_key is not None:
            self._last_plan_list_key = plan_list_key
            plan_index = plan_list_key[2]
            plan_widgets = rects['widgets'].get('plan', {})
            list_total = int(plan_widgets.get('list_total', 0))
            list_capacity = int(plan_widgets.get('list_capacity', 0))
            if plan_index is not None and list_capacity > 0 and list_total > list_capacity:
                current = self.service.workspace.smooth_scroll_target('plan_list')
                max_scroll = max(0, list_total - list_capacity)
                if plan_index < current:
                    self.service.scroll_plan_list_to(
                        float(plan_index), max_scroll=max_scroll, animated=animated
                    )
                elif plan_index >= current + list_capacity:
                    self.service.scroll_plan_list_to(
                        float(plan_index - list_capacity + 1),
                        max_scroll=max_scroll,
                        animated=animated,
                    )

        if need_spec_list and spec_list_key is not None:
            self._last_spec_list_key = spec_list_key
            spec_index = spec_list_key[1]
            active_spec_editor = spec_list_key[2]
            spec_widgets = rects['widgets'].get('spec', {})
            list_total = int(spec_widgets.get('list_total', 0))
            list_capacity = int(spec_widgets.get('list_capacity', 0))
            if spec_index is not None and list_capacity > 0 and list_total > list_capacity:
                current = self.service.workspace.smooth_scroll_target('spec_list')
                max_scroll = max(0, list_total - list_capacity)
                if spec_index < current:
                    self.service.scroll_spec_list_to(
                        float(spec_index), max_scroll=max_scroll, animated=animated
                    )
                elif spec_index >= current + list_capacity:
                    self.service.scroll_spec_list_to(
                        float(spec_index - list_capacity + 1),
                        max_scroll=max_scroll,
                        animated=animated,
                    )
            if active_spec_editor is not None:
                span_key = (
                    'edit_end_state_span'
                    if active_spec_editor == 'spec_edit_end_state'
                    else 'edit_context_span'
                )
                self._scroll_span_into_view(
                    'spec_detail',
                    spec_widgets.get(span_key),
                    int(spec_widgets.get('detail_total', 0)),
                    int(spec_widgets.get('detail_capacity', 0)),
                    scroll_to=self.service.scroll_spec_detail_to,
                )

        if need_discover_list and discover_chat_key is not None:
            self._last_discover_chat_key = discover_chat_key
            chat_index = discover_chat_key[1]
            discover_widgets = rects['widgets'].get('discover', {})
            list_area = discover_widgets.get('list_area')
            if chat_index is not None and list_area is not None:
                painter = self.renderer.painter
                row_step = max(1, painter.scaled_pixels(EXPLORE_ROW_HEIGHT + EXPLORE_ROW_GAP))
                capacity = max(
                    1, (list_area.height + painter.scaled_pixels(EXPLORE_ROW_GAP)) // row_step
                )
                total = len(
                    self.service.discover.library.visible_chats(
                        include_archived=self.service.workspace.show_archived_chats
                    )
                )
                max_scroll = max(0, total - capacity)
                current = self.service.discover.library.sidebar_scroll
                if chat_index < current:
                    self.service.discover.library.sidebar_scroll = max(0, chat_index)
                elif chat_index >= current + capacity:
                    self.service.discover.library.sidebar_scroll = min(
                        max_scroll, chat_index - capacity + 1
                    )

    def _scroll_active_view(
        self,
        target: str,
        *,
        delta_steps: float = 0.0,
        page_delta: float = 0.0,
        edge: str | None = None,
    ) -> None:
        painter = self.renderer.painter
        animated = self.service.settings.animations
        step_px = painter.scaled_pixels(48) * self.service.settings.scroll_speed_multiplier

        if target == 'discover_chat':
            chat = self.service.discover.library.selected_chat
            if chat is None:
                return
            discover_widgets = (
                self._last_layout['widgets'].get('discover', {})
                if self._last_layout is not None
                else {}
            )
            max_scroll = float(discover_widgets.get('messages_max_scroll', 0))
            messages_area = discover_widgets.get('messages_area')
            page_px = (
                max(float(step_px), messages_area.height * PAGE_SCROLL_VIEWPORT_FRACTION)
                if messages_area is not None
                else float(step_px * 6)
            )
            if edge == 'top':
                chat.jump_to_scroll(0.0, max_scroll=max_scroll)
            elif edge == 'bottom':
                chat.jump_to_scroll(max_scroll, max_scroll=max_scroll)
            else:
                delta_px = delta_steps * step_px + page_delta * page_px
                if delta_px != 0.0:
                    chat.scroll_by(delta_px, max_scroll=max_scroll, animated=animated)
            return

        rects = layout(
            self.screen.get_size(),
            self.service,
            creating_spec=self.creating_spec,
            creating_plan=self.creating_plan,
            active_field=self.active_field,
            painter=painter,
        )
        if target == 'explore_viewer':
            explore_widgets = rects['widgets'].get('explore', {})
            viewer_body = explore_widgets.get('viewer_body')
            line_h = max(1, code_line_height(painter))
            visible_lines = max(1, viewer_body.height // line_h) if viewer_body is not None else 24
            page_lines = page_step_for_capacity(visible_lines, minimum=4)
            explorer_state = self.service.explorer.explorer
            if explorer_state.is_reading_markdown:
                reader = explorer_state.markdown_reader
                doc_area = (
                    self._last_layout['widgets'].get('explore', {}).get('markdown_doc_area')
                    if self._last_layout is not None
                    else None
                ) or viewer_body
                page_px = (
                    max(float(step_px), doc_area.height * PAGE_SCROLL_VIEWPORT_FRACTION)
                    if doc_area is not None
                    else float(step_px * 6)
                )
                if edge == 'top':
                    reader.jump_to(0.0, animated=animated)
                elif edge == 'bottom':
                    reader.jump_to(reader.max_scroll, animated=animated)
                else:
                    delta_px = delta_steps * step_px + page_delta * page_px
                    if delta_px != 0.0:
                        reader.scroll_by(delta_px, animated=animated)
                return
            if explorer_state.is_showing_diff:
                if edge == 'top':
                    self.service.explorer.jump_to(0, animated=animated)
                elif edge == 'bottom':
                    self.service.explorer.jump_end(animated=animated)
                elif delta_steps != 0.0:
                    self.service.explorer.scroll_content(delta_steps * 3.0, animated=animated)
                elif page_delta != 0.0:
                    self.service.explorer.scroll_content(page_delta * page_lines, animated=animated)
            elif edge == 'top':
                explorer_state.jump_browse_line(0, visible_lines=visible_lines, animated=animated)
            elif edge == 'bottom':
                explorer_state.jump_browse_line(
                    max(0, len(explorer_state.lines) - 1),
                    visible_lines=visible_lines,
                    animated=animated,
                )
            elif delta_steps != 0.0:
                explorer_state.move_browse_line(int(delta_steps), visible_lines, animated=animated)
            elif page_delta != 0.0:
                explorer_state.page_browse_line(
                    round(page_delta * page_lines), visible_lines, animated=animated
                )
            return
        if target == 'repo_search':
            repo_w = rects['repo_search']
            visible_cap = repo_w['visible_capacity'] if repo_w is not None else 10
            step = page_step_for_capacity(visible_cap, minimum=3)
            direction = 1 if page_delta > 0 else -1
            if page_delta != 0.0:
                self.service.move_repo_search(direction * step)
            return
        if target == 'deviation_inspector':
            dev_w = rects['deviation_inspector']
            modal_line_h = max(1, painter.small_font.get_height() + painter.scaled_pixels(5))
            visible_lines = (
                max(1, dev_w['body'].height // modal_line_h) if dev_w is not None else 16
            )
            step = page_step_for_capacity(visible_lines, minimum=4)
            if page_delta != 0.0:
                self.service.scroll_deviation_inspector(page_delta * step)
            return
        if target == 'question_inspector':
            q_w = rects['question_inspector']
            text_line_h = max(1, painter.small_font.get_height() + painter.scaled_pixels(4))
            visible_lines = max(1, q_w['body'].height // text_line_h) if q_w is not None else 12
            step = page_step_for_capacity(visible_lines, minimum=4)
            if page_delta != 0.0:
                self.service.scroll_question_inspector(page_delta * step)
            return
        if target == 'diagram_inspector':
            diag_w = rects['diagram_inspector']
            viewport_h = diag_w['body'].height if diag_w is not None else 400
            page_px = max(80.0, viewport_h * PAGE_SCROLL_VIEWPORT_FRACTION)
            if page_delta != 0.0:
                self.service.pan_diagram_inspector(0.0, page_delta * page_px)
            return
        if target == 'settings_rows':
            settings_w = rects['settings']
            row_h = max(1, painter.scaled_pixels(42))
            visible_rows = (
                max(1, settings_w['content_pane'].height // row_h) if settings_w is not None else 8
            )
            step = page_step_for_capacity(visible_rows, minimum=3)
            direction = 1 if page_delta > 0 else -1
            if page_delta != 0.0:
                self.service.settings_step_row(direction * step)
            return
        if target == 'settings_dropdown':
            settings_w = rects['settings']
            dropdown = settings_w['dropdown'] if settings_w is not None else None
            visible_items = len(dropdown['items']) if dropdown is not None else 8
            step = page_step_for_capacity(visible_items, minimum=3)
            direction = 1 if page_delta > 0 else -1
            if page_delta != 0.0:
                self.service.settings_step_dropdown(direction * step)
            return

        if target == 'spec_detail':
            panel_widgets = rects['widgets'].get('spec', {})
            scroll_by = self.service.scroll_spec_detail
            scroll_to = self.service.scroll_spec_detail_to
        elif target == 'plan_detail':
            panel_widgets = rects['widgets'].get('plan', {})
            scroll_by = self.service.scroll_plan_detail
            scroll_to = self.service.scroll_plan_detail_to
        else:
            return

        total = int(panel_widgets.get('detail_total', 0))
        capacity = int(panel_widgets.get('detail_capacity', 0))
        max_scroll = max(0, total - capacity)
        if max_scroll <= 0:
            return
        page_px = max(float(step_px), capacity * PAGE_SCROLL_VIEWPORT_FRACTION)
        if edge == 'top':
            scroll_to(0.0, max_scroll=max_scroll, animated=animated)
        elif edge == 'bottom':
            scroll_to(float(max_scroll), max_scroll=max_scroll, animated=animated)
        else:
            delta_px = delta_steps * step_px + page_delta * page_px
            if delta_px != 0.0:
                scroll_by(delta_px, max_scroll=max_scroll, animated=animated)

    def _clamp_viewer_horizontal_scroll(self) -> None:
        if (
            self.service.workspace.active_panel != 'explore'
            or self.service.explorer.explorer.is_previewing_image
        ):
            return
        rects = layout(
            self.screen.get_size(),
            self.service,
            creating_spec=self.creating_spec,
            creating_plan=self.creating_plan,
            active_field=self.active_field,
        )
        if self._last_layout is not None:
            self._carry_discover_hit_targets(rects)
        panel_widgets = rects['widgets']['explore']
        if 'code_area' not in panel_widgets:
            return
        visible_columns = self._viewer_visible_columns(panel_widgets['code_area'])
        self.service.explorer.scroll_horizontal(
            0.0, animated=self.service.settings.animations, visible_columns=visible_columns
        )

    def _carry_discover_hit_targets(self, rects: SceneLayout) -> None:
        if self._last_layout is None:
            return
        for panel_id in ('explore', 'discover', 'spec', 'plan'):
            if panel_id not in rects['widgets']:
                continue
            last_panel = self._last_layout['widgets'].get(panel_id, {})
            target_panel = rects['widgets'][panel_id]
            if 'link_buttons' in last_panel:
                target_panel['link_buttons'] = list(last_panel['link_buttons'])
            if 'diagram_toggle_buttons' in last_panel:
                target_panel['diagram_toggle_buttons'] = list(last_panel['diagram_toggle_buttons'])
            if 'diagram_expand_buttons' in last_panel:
                target_panel['diagram_expand_buttons'] = list(last_panel['diagram_expand_buttons'])
            if 'remove_pending_image_buttons' in last_panel:
                target_panel['remove_pending_image_buttons'] = list(
                    last_panel['remove_pending_image_buttons']
                )
            if 'remove_pending_file_buttons' in last_panel:
                target_panel['remove_pending_file_buttons'] = list(
                    last_panel['remove_pending_file_buttons']
                )
            if 'remove_spec_image_buttons' in last_panel:
                target_panel['remove_spec_image_buttons'] = list(
                    last_panel['remove_spec_image_buttons']
                )
            if 'remove_spec_file_buttons' in last_panel:
                target_panel['remove_spec_file_buttons'] = list(
                    last_panel['remove_spec_file_buttons']
                )
            if panel_id == 'explore':
                for key in (
                    'markdown_checkboxes',
                    'markdown_blocks',
                    'markdown_outline_rows',
                    'inline_hunk_buttons',
                ):
                    if key in last_panel:
                        target_panel[key] = list(last_panel[key])
                if 'markdown_doc_area' in last_panel:
                    target_panel['markdown_doc_area'] = last_panel['markdown_doc_area']
        last_diag = self._last_layout.get('diagram_inspector')
        curr_diag = rects.get('diagram_inspector')
        if last_diag is not None and curr_diag is not None:
            curr_diag['link_buttons'] = list(last_diag.get('link_buttons', ()))

    def _scroll_horizontal_to_mouse(self, mouse_x: int) -> None:
        rects = layout(
            self.screen.get_size(),
            self.service,
            creating_spec=self.creating_spec,
            creating_plan=self.creating_plan,
            active_field=self.active_field,
        )
        self._carry_discover_hit_targets(rects)
        panel_widgets = rects['widgets']['explore']
        if 'h_scrollbar' not in panel_widgets or 'code_area' not in panel_widgets:
            return
        track: pygame.Rect = panel_widgets['h_scrollbar']
        code_area: pygame.Rect = panel_widgets['code_area']
        visible_columns = self._viewer_visible_columns(code_area)
        max_line_length = self.service.explorer.explorer.active_max_line_length
        if max_line_length <= visible_columns or track.width <= 0:
            self._dragging_horizontal_scroll = False
            return
        max_horizontal_scroll = float(max(0, max_line_length - visible_columns + 4))
        fraction = max(0.0, min(1.0, (mouse_x - track.left) / float(track.width)))
        self.service.explorer.jump_horizontal(
            fraction * max_horizontal_scroll, animated=False, visible_columns=visible_columns
        )

    def handle_key(
        self, event: pygame.event.Event, *, is_repeat: bool | None = None
    ) -> RoutingOutcome:
        repeated = self._is_repeat_keydown(event) if is_repeat is None else is_repeat
        chord = chord_of(event)

        if self.service.keymap.capturing is not None:
            if repeated:
                return HandledClick()
            if self.service.keymap.command_for(chord) == 'escape':
                self.service.cancel_rebind()
            else:
                self.service.apply_rebind(chord)
            return HandledClick()

        global_command = self.service.keymap.command_for(chord, GLOBAL_SCOPE)
        if global_command == 'debug_inspector':
            if not repeated:
                if self.active_field == 'debug_search':
                    self._blur_field()
                self.service.toggle_debug_inspector()
            return HandledClick()
        if (
            self.service.workspace.debug_inspector is not None
            and self.active_field != 'debug_search'
        ):
            return commands.handle_debug_inspector_keys(event, self.service, is_repeat=repeated)
        if global_command == 'terminal':
            if not repeated:
                if self.active_field is not None:
                    self._blur_field()
                self.service.toggle_terminal()
            return HandledClick()
        if global_command in ('maximize_window', 'toggle_full_screen'):
            if repeated:
                return HandledClick()
            if global_command == 'maximize_window':
                return ToggleMaximizeWindow()
            return ToggleFullScreen()
        if (
            global_command in ('ui_zoom_in', 'ui_zoom_out', 'ui_zoom_reset')
            and chord is not None
            and (chord.control or chord.alt)
        ):
            if repeated:
                return HandledClick()
            if global_command == 'ui_zoom_in':
                self.service.zoom_ui_scale(1)
            elif global_command == 'ui_zoom_out':
                self.service.zoom_ui_scale(-1)
            else:
                self.service.reset_ui_scale()
            return HandledClick()

        if self.service.palette.palette.open:
            typed_character = self._resolved_unicode(event, is_repeat=repeated)
            palette_layout = self._last_layout['palette'] if self._last_layout is not None else None
            visible_rows = palette_layout['visible_capacity'] if palette_layout is not None else 10
            return text_entry.handle_palette_key(
                event,
                chord,
                self.service,
                is_repeat=repeated,
                typed_character=typed_character,
                visible_rows=visible_rows,
                clipboard=self._clipboard,
            )

        self._sync_field_focus()

        if self.active_field is not None:
            if global_command == 'command_palette':
                if repeated:
                    return HandledClick()
                self._blur_field()
                self.service.open_command_palette()
                return HandledClick()
            if global_command == 'command_palette_commands':
                if repeated:
                    return HandledClick()
                self._blur_field()
                self.service.open_command_palette(category=PaletteCategory.COMMAND)
                return HandledClick()
            if global_command == 'find_in_file':
                if repeated:
                    return HandledClick()
                self.service.explorer_open_find()
                return ActivateField(
                    'explore_find', self.service.explorer.explorer.in_file_search.query
                )
            if global_command == 'search_in_files':
                if repeated:
                    return HandledClick()
                self.service.open_repo_search()
                return ActivateField(
                    'repo_search_query', self.service.explorer.explorer.repo_search.query
                )
            if global_command == 'goto_line':
                if repeated:
                    return HandledClick()
                self.service.explorer_open_goto_line()
                return ActivateField('explore_goto_line', '')
            typed_character = self._resolved_unicode(event, is_repeat=repeated)
            outcome = text_entry.handle_field_key(
                event,
                chord,
                self.service,
                active_field=self.active_field,
                is_repeat=repeated,
                typed_character=typed_character,
            )
            if outcome is not None:
                return outcome
            return HandledClick()

        if (
            self.service.terminal.is_focused
            and not self.service.settings.open
            and not self.service.keymap_open
            and not self.service.explorer.explorer.repo_search.open
            and self.service.workspace.inspected_deviation_id is None
            and self.service.workspace.inspected_question_id is None
            and self.service.workspace.inspected_diagram is None
        ):
            typed_character = self._resolved_unicode(event, is_repeat=repeated)
            term_outcome, term_emitted = terminal.handle_terminal_key(
                event,
                chord,
                self.service,
                clipboard=self._clipboard,
                typed_character=typed_character,
                is_repeat=repeated,
            )
            self._last_terminal_keydown_text = term_emitted
            return term_outcome

        if self._is_code_editor_active():
            if global_command == 'quit':
                return QuitRequested()
            if global_command == 'command_palette':
                if not repeated:
                    self.service.open_command_palette()
                return HandledClick()
            if global_command == 'command_palette_commands':
                if not repeated:
                    self.service.open_command_palette(category=PaletteCategory.COMMAND)
                return HandledClick()
            if global_command == 'find_in_file':
                if not repeated:
                    self.service.explorer_open_find()
                return ActivateField(
                    'explore_find', self.service.explorer.explorer.in_file_search.query
                )
            if global_command == 'search_in_files':
                if not repeated:
                    self.service.open_repo_search()
                return ActivateField(
                    'repo_search_query', self.service.explorer.explorer.repo_search.query
                )
            if global_command == 'goto_line':
                if not repeated:
                    self.service.explorer_open_goto_line()
                return ActivateField('explore_goto_line', '')
            if global_command == 'settings':
                if not repeated:
                    self.service.toggle_settings()
                return HandledClick()
            if global_command == 'keybindings':
                if not repeated:
                    self.service.toggle_keymap_panel()
                return HandledClick()
            if (
                bool(event.mod & pygame.KMOD_ALT)
                and not bool(event.mod & (pygame.KMOD_CTRL | pygame.KMOD_SHIFT))
                and event.key == pygame.K_DOWN
                and self.service.terminal.is_open
            ):
                if not repeated:
                    self.service.terminal.focus()
                    self.service.emit(FeedbackEvent.NAVIGATE)
                return HandledClick()
            typed_character = self._resolved_unicode(event, is_repeat=repeated)
            vis_lines, vis_cols = self._editor_viewport_dimensions()
            editor_outcome, emitted = code_editor.handle_editor_key(
                event,
                self.service,
                clipboard=self._clipboard,
                typed_character=typed_character,
                is_repeat=repeated,
                visible_lines=vis_lines,
                visible_columns=vis_cols,
            )
            self._last_editor_keydown_text = emitted
            return editor_outcome

        if (
            global_command == 'escape'
            and (
                (self.creating_spec and self.service.workspace.active_panel == 'spec')
                or (self.creating_plan and self.service.workspace.active_panel == 'plan')
            )
            and not self.service.keymap_open
            and not self.service.workspace.project_dropdown_open
            and not self.service.workspace.branch_dropdown_open
            and not self.service.workspace.connection_dropdown_open
            and not self.service.workspace.system_dropdown_open
            and not self.service.settings.open
        ):
            cancel_target = 'spec' if self.service.workspace.active_panel == 'spec' else 'plan'
            return HandledClick() if repeated else ClearField(cancel_create=cancel_target)

        return commands.handle_global_key(event, chord, self.service, is_repeat=repeated)

    def route_click(self, position: tuple[int, int]) -> RoutingOutcome:
        rects = layout(
            self.screen.get_size(),
            self.service,
            creating_spec=self.creating_spec,
            creating_plan=self.creating_plan,
            active_field=self.active_field,
            painter=self.renderer.painter,
            buffer=self.buffer,
            discover_draft=self._current_discover_draft(),
        )
        if self._last_layout is not None:
            self._carry_discover_hit_targets(rects)
            rects['text_viewports'] = dict(self._last_layout.get('text_viewports', {}))
            allowed = allowed_scrollbar_targets(rects)
            scrollbar_hit = hit_test_scrollbar(
                self._last_layout.get('scrollbars', []), position, allowed_targets=allowed
            )
            if scrollbar_hit is not None:
                return StartScrollbarDrag(scrollbar_hit.target, position)
            copy_hit = hit_test_copy_target(
                self._last_layout.get('copy_targets', []),
                position,
                allowed_scopes=allowed_copy_scopes(rects),
            )
            if copy_hit is not None:
                return CopyText(text=copy_hit.text, notice=copy_hit.notice)

        outcome = overlays.handle_click(position, rects, self.service)
        if outcome is not None:
            return outcome

        outcome = top_bar.handle_click(
            position, rects, self.service, active_field=self.active_field
        )
        if outcome is not None:
            return outcome

        now = time.monotonic()
        if (
            self._last_terminal_click_pos is not None
            and now - self._last_terminal_click_at <= 0.40
            and abs(position[0] - self._last_terminal_click_pos[0]) <= 6
            and abs(position[1] - self._last_terminal_click_pos[1]) <= 6
        ):
            self._terminal_click_count = min(3, self._terminal_click_count + 1)
        else:
            self._terminal_click_count = 1
        self._last_terminal_click_at = now
        self._last_terminal_click_pos = position

        outcome = terminal.handle_click(
            position,
            rects,
            self.service,
            button=1,
            mods=pygame.key.get_mods(),
            click_count=self._terminal_click_count,
        )
        if outcome is not None:
            return outcome

        for panel_id in PANEL_IDS:
            header_rect = rects['headers'][panel_id]
            panel_widgets = rects['widgets'][panel_id]
            if header_rect.collidepoint(position):
                search_rect = panel_widgets.get('search')
                if search_rect is not None and search_rect.collidepoint(position):
                    if panel_id == 'explore':
                        self.service.explorer.explorer.focus_area = 'tree'
                        return ActivateField(
                            'explore_search', self.service.explorer.explorer.active_search_query
                        )
                    if panel_id == 'discover':
                        self.service.discover.set_focus_area('sidebar')
                        return ActivateField(
                            'discover_search', self.service.discover.library.search_query
                        )
                    if panel_id == 'spec':
                        self.service.set_spec_focus_area('list')
                        return ActivateField(
                            'spec_search', self.service.planning.library.search_query
                        )
                    if panel_id == 'plan':
                        self.service.set_plan_focus_area('plans')
                        selected_spec = self.service.planning.library.selected_spec
                        plan_q = (
                            selected_spec.plan_search_query if selected_spec is not None else ''
                        )
                        return ActivateField('plan_search', plan_q)
                if (
                    panel_id == 'explore'
                    and panel_widgets.get('mode_files') is not None
                    and panel_widgets['mode_files'].collidepoint(position)
                ):
                    self.service.explorer_set_mode('files')
                    self.service.explorer.explorer.focus_area = 'tree'
                    return HandledClick()
                if (
                    panel_id == 'explore'
                    and panel_widgets.get('mode_changes') is not None
                    and panel_widgets['mode_changes'].collidepoint(position)
                ):
                    self.service.explorer_set_mode('changes')
                    self.service.explorer.explorer.focus_area = 'tree'
                    return HandledClick()
                if (
                    panel_id == 'explore'
                    and panel_widgets.get('new_file') is not None
                    and panel_widgets['new_file'].collidepoint(position)
                ):
                    if self.service.explorer_start_create_entry():
                        return ActivateField('explore_new_file', '')
                    return HandledClick()
                if (
                    panel_id == 'explore'
                    and panel_widgets.get('mode_history') is not None
                    and panel_widgets['mode_history'].collidepoint(position)
                ):
                    self.service.explorer_toggle_history()
                    return HandledClick()
                if (
                    panel_id in ('discover', 'spec', 'plan')
                    and 'toggle_archived' in panel_widgets
                    and panel_widgets['toggle_archived'].collidepoint(position)
                ):
                    self.service.toggle_show_archived(panel_id)
                    return HandledClick()
                if (
                    panel_id == 'discover'
                    and 'new_chat' in panel_widgets
                    and panel_widgets['new_chat'].collidepoint(position)
                ):
                    self.service.create_discover_chat()
                    return ActivateField('discover_input', '')
                if (
                    panel_id == 'spec'
                    and 'new_spec' in panel_widgets
                    and panel_widgets['new_spec'].collidepoint(position)
                ):
                    return StartCreateSpec()
                if panel_id == 'plan':
                    if 'new_plan' in panel_widgets and panel_widgets['new_plan'].collidepoint(
                        position
                    ):
                        return StartCreatePlan()
                    if 'halt_agent' in panel_widgets and panel_widgets['halt_agent'].collidepoint(
                        position
                    ):
                        self.service.halt_agent()
                        return HandledClick()
                self.service.select_panel(panel_id)
                return HandledClick()

        for panel_id in PANEL_IDS:
            footer_rect = rects['footers'].get(panel_id)
            if (
                footer_rect is not None
                and self.service.workspace.active_panel != panel_id
                and footer_rect.collidepoint(position)
            ):
                self.service.select_panel(panel_id)
                return HandledClick()
            if rects['panels'][panel_id].collidepoint(position):
                panel_widgets = rects['widgets'][panel_id]
                if panel_id == 'explore':
                    return explorer.handle_click(position, panel_widgets, self.service)
                if panel_id == 'discover':
                    return discover.handle_click(position, panel_widgets, self.service)
                if panel_id == 'spec':
                    return spec.handle_click(position, panel_widgets, self.service)
                if panel_id == 'plan':
                    return plan.handle_click(position, panel_widgets, self.service)
        return None

    def _wheel_scroll_pixels(self) -> float:
        line_h = float(max(1, code_line_height(self.renderer.painter)))
        return (
            line_h * EXPLORE_WHEEL_LINES_PER_NOTCH * self.service.settings.scroll_speed_multiplier
        )

    @staticmethod
    def _row_stride_pixels(rects_seq: list[pygame.Rect], fallback_px: int) -> float:
        if len(rects_seq) >= 2:
            stride = rects_seq[1].top - rects_seq[0].top
            if stride > 0:
                return float(stride)
        if rects_seq and rects_seq[0].height > 0:
            return float(rects_seq[0].height)
        return float(max(1, fallback_px))

    def handle_scroll(
        self,
        delta_y: int,
        mouse_pos: tuple[int, int],
        delta_x: int = 0,
        shift_held: bool = False,
        ctrl_held: bool = False,
    ) -> None:
        if delta_x == 0 and delta_y == 0:
            return
        rects = layout(
            self.screen.get_size(),
            self.service,
            creating_spec=self.creating_spec,
            creating_plan=self.creating_plan,
            active_field=self.active_field,
            painter=self.renderer.painter,
            buffer=self.buffer,
            discover_draft=self._current_discover_draft(),
        )
        self._carry_discover_hit_targets(rects)
        painter = self.renderer.painter
        animated = self.service.settings.animations
        speed_mult = self.service.settings.scroll_speed_multiplier
        base_px = self._wheel_scroll_pixels()
        text_line_h = float(max(1, painter.small_font.get_height() + painter.scaled_pixels(4)))
        explore_row_stride = float(
            max(1, painter.scaled_pixels(EXPLORE_ROW_HEIGHT + EXPLORE_ROW_GAP))
        )

        debug_w = rects['debug_inspector']
        if debug_w is not None:
            if delta_y != 0:
                delta_px = float(-delta_y) * base_px
                if debug_w['detail_rect'].collidepoint(mouse_pos):
                    self.service.diagnostics.scroll_detail(delta_px)
                elif debug_w['list_rect'].collidepoint(mouse_pos):
                    self.service.diagnostics.scroll_list(delta_px)
            return

        palette_w = rects['palette']
        if palette_w is not None:
            if delta_y != 0 and palette_w['rect'].collidepoint(mouse_pos):
                row_stride = self._row_stride_pixels(
                    [r for _item_id, r in palette_w['rows']], painter.scaled_pixels(38)
                )
                self.service.palette_scroll(
                    -delta_y * (base_px / row_stride),
                    visible_rows=palette_w['visible_capacity'],
                    animated=animated,
                )
            return
        repo_search_w = rects['repo_search']
        if repo_search_w is not None:
            if delta_y != 0 and repo_search_w['rect'].collidepoint(mouse_pos):
                state = self.service.explorer.explorer.repo_search
                max_scroll = max(0, len(state.matches) - max(1, repo_search_w['visible_capacity']))
                row_stride = self._row_stride_pixels(
                    [r for _idx, r in repo_search_w['rows']], painter.scaled_pixels(36)
                )
                state.scroll_by(
                    -delta_y * (base_px / row_stride), max_scroll=max_scroll, animated=animated
                )
            return
        dev_inspector = rects['deviation_inspector']
        if dev_inspector is not None and delta_y != 0:
            modal_line_h = float(max(1, painter.small_font.get_height() + painter.scaled_pixels(5)))
            self.service.scroll_deviation_inspector(
                -delta_y * (base_px / modal_line_h), animated=animated
            )
            return
        q_inspector = rects['question_inspector']
        if q_inspector is not None and delta_y != 0:
            self.service.scroll_question_inspector(
                -delta_y * (base_px / text_line_h), animated=animated
            )
            return
        diagram_inspector = rects['diagram_inspector']
        if diagram_inspector is not None:
            if ctrl_held and delta_y != 0:
                self.service.zoom_diagram_inspector(0.25 if delta_y > 0 else -0.25)
                return
            pan_dx = float(delta_x) * base_px
            pan_dy = float(-delta_y) * base_px
            if shift_held and delta_x == 0 and delta_y != 0:
                pan_dx = float(-delta_y) * base_px
                pan_dy = 0.0
            self.service.pan_diagram_inspector(pan_dx, pan_dy)
            return
        branch_dropdown = rects['branch_dropdown']
        if (
            branch_dropdown is not None
            and delta_y != 0
            and branch_dropdown['rect'].collidepoint(mouse_pos)
        ):
            changes = self.service.explorer.explorer.git_changes
            if changes.branch_dropdown_tab == 'stashes':
                max_scroll = max(0, len(changes.stashes) - 7)
                row_rects = [row for _ref, row in branch_dropdown.get('stash_rows', ())]
            else:
                max_scroll = max(0, len(changes.filtered_branches()) - 7)
                row_rects = [row for _name, row in branch_dropdown['branch_rows']]
            row_stride = self._row_stride_pixels(row_rects, painter.scaled_pixels(26))
            changes.scroll_branch_dropdown(
                -delta_y * (base_px / row_stride), max_scroll=max_scroll, animated=animated
            )
            return
        settings_w = rects['settings']
        if settings_w is not None:
            dropdown = settings_w['dropdown']
            if (
                dropdown is not None
                and delta_y != 0
                and dropdown['menu_rect'].collidepoint(mouse_pos)
            ):
                item_stride = self._row_stride_pixels(
                    [r for _opt, r in dropdown['items']], painter.scaled_pixels(28)
                )
                self.service.settings.scroll_dropdown_by(
                    -delta_y * (base_px / item_stride),
                    max_scroll=dropdown['max_scroll'],
                    animated=animated,
                )
                return
            if delta_y != 0 and settings_w['content_pane'].collidepoint(mouse_pos):
                self.service.settings.scroll_by(
                    -delta_y * base_px, max_scroll=settings_w['max_scroll'], animated=animated
                )
            return
        if terminal.handle_wheel(
            mouse_pos, delta_y, rects, self.service, mods=pygame.key.get_mods()
        ):
            return
        if self.service.workspace.active_panel != 'explore' and delta_y != 0:
            explore_widgets = rects['widgets']['explore']
            compact_recent_area = explore_widgets.get('compact_recent_area')
            if compact_recent_area is not None and compact_recent_area.collidepoint(mouse_pos):
                self.service.explorer.scroll_compact_recent(
                    -delta_y * (base_px / explore_row_stride),
                    visible_count=explore_widgets.get('compact_recent_capacity'),
                    animated=animated,
                )
                return
        if self.service.workspace.active_panel == 'explore':
            panel_widgets = rects['widgets']['explore']
            if (
                delta_y != 0
                and 'tree_pane' in panel_widgets
                and panel_widgets['tree_pane'].collidepoint(mouse_pos)
            ):
                self.service.explorer.scroll_tree(
                    -delta_y * (base_px / explore_row_stride),
                    visible_count=panel_widgets.get('list_capacity'),
                    animated=animated,
                )
                return
            if 'viewer_pane' in panel_widgets and panel_widgets['viewer_pane'].collidepoint(
                mouse_pos
            ):
                if self.service.explorer.explorer.is_previewing_image:
                    preview = self.service.explorer.explorer.image_preview
                    if preview is not None:
                        canvas_rect = (
                            panel_widgets.get('image_canvas') or panel_widgets['viewer_body']
                        )
                        reference_scale = compute_image_fit_scale(
                            preview, canvas_rect, self.service.settings.ui_scale
                        )
                        if delta_x != 0:
                            self.service.explorer_pan_image(-delta_x * 40.0 * speed_mult, 0.0)
                        if delta_y != 0:
                            if shift_held and delta_x == 0:
                                self.service.explorer_pan_image(delta_y * 40.0 * speed_mult, 0.0)
                            else:
                                self.service.explorer_zoom_image(
                                    1 if delta_y > 0 else -1, reference_scale=reference_scale
                                )
                    return
                if self.service.explorer.explorer.is_reading_markdown:
                    if delta_y != 0:
                        self.service.explorer.explorer.markdown_reader.scroll_by(
                            -delta_y * base_px, animated=animated
                        )
                    return
                if self.service.explorer.explorer.is_editing:
                    self.service.explorer.explorer.notify_editor_activity()
                visible_columns = (
                    self._viewer_visible_columns(panel_widgets['code_area'])
                    if 'code_area' in panel_widgets
                    else 0
                )
                if delta_x != 0:
                    self.service.explorer.scroll_horizontal(
                        delta_x * EXPLORE_HORIZONTAL_WHEEL_COLS_PER_NOTCH * speed_mult,
                        animated=animated,
                        visible_columns=visible_columns,
                    )
                if delta_y != 0:
                    if shift_held and delta_x == 0:
                        self.service.explorer.scroll_horizontal(
                            -delta_y * EXPLORE_HORIZONTAL_WHEEL_COLS_PER_NOTCH * speed_mult,
                            animated=animated,
                            visible_columns=visible_columns,
                        )
                    else:
                        self.service.explorer.scroll_content(
                            -delta_y * EXPLORE_WHEEL_LINES_PER_NOTCH * speed_mult, animated=animated
                        )
                return
        if self.service.workspace.active_panel == 'discover' and delta_y != 0:
            discover_widgets = rects['widgets']['discover']
            selected_chat = self.service.discover.library.selected_chat
            messages_area = discover_widgets.get('messages_area')
            if (
                selected_chat is not None
                and messages_area is not None
                and messages_area.collidepoint(mouse_pos)
            ):
                max_scroll = float(
                    self._last_layout['widgets'].get('discover', {}).get('messages_max_scroll', 0)
                    if self._last_layout is not None
                    else 0
                )
                selected_chat.scroll_by(
                    -delta_y * base_px, max_scroll=max_scroll, animated=animated
                )
                return
        if delta_y != 0:
            for side_panel, scroll_fn in (
                ('spec', self.service.scroll_spec_list),
                ('plan', self.service.scroll_plan_list),
            ):
                if self.service.workspace.active_panel != side_panel:
                    side_widgets = rects['widgets'].get(side_panel, {})
                    side_area = side_widgets.get('list_area')
                    side_total = int(side_widgets.get('list_total', 0))
                    side_cap = int(side_widgets.get('list_capacity', 0))
                    if (
                        side_area is not None
                        and side_cap > 0
                        and side_total > side_cap
                        and side_area.collidepoint(mouse_pos)
                    ):
                        card_rects = [r for _item_id, r in side_widgets.get('cards', [])]
                        card_stride = self._row_stride_pixels(card_rects, painter.scaled_pixels(56))
                        scroll_fn(
                            -delta_y * (base_px / card_stride),
                            max_scroll=side_total - side_cap,
                            animated=animated,
                        )
                        return
        if self.service.workspace.active_panel == 'spec' and delta_y != 0:
            spec_widgets = rects['widgets']['spec']
            spec_list_pane = spec_widgets.get('list_pane')
            if spec_list_pane is not None and spec_list_pane.collidepoint(mouse_pos):
                total = int(spec_widgets.get('list_total', 0))
                cap = int(spec_widgets.get('list_capacity', 0))
                if cap > 0 and total > cap:
                    card_rects = [r for _id, r in spec_widgets.get('cards', [])]
                    card_stride = self._row_stride_pixels(card_rects, painter.scaled_pixels(56))
                    self.service.scroll_spec_list(
                        -delta_y * (base_px / card_stride),
                        max_scroll=total - cap,
                        animated=animated,
                    )
                return
            selected_spec = self.service.planning.library.selected_spec
            if selected_spec is not None:
                detail_viewport = spec_widgets.get('detail_viewport')
                if detail_viewport is not None and detail_viewport.collidepoint(mouse_pos):
                    d_total = int(spec_widgets.get('detail_total', 0))
                    d_cap = int(spec_widgets.get('detail_capacity', 0))
                    if d_cap > 0 and d_total > d_cap:
                        self.service.scroll_spec_detail(
                            -delta_y * base_px, max_scroll=d_total - d_cap, animated=animated
                        )
                    return
        if self.service.workspace.active_panel == 'plan' and delta_y != 0:
            plan_widgets = rects['widgets']['plan']
            plan_list_pane = plan_widgets.get('list_pane')
            if plan_list_pane is not None and plan_list_pane.collidepoint(mouse_pos):
                total = int(plan_widgets.get('list_total', 0))
                cap = int(plan_widgets.get('list_capacity', 0))
                if cap > 0 and total > cap:
                    row_rects = [
                        row_rect for _id, row_rect, _p, _d in plan_widgets.get('plan_rows', [])
                    ]
                    card_stride = self._row_stride_pixels(row_rects, painter.scaled_pixels(56))
                    self.service.scroll_plan_list(
                        -delta_y * (base_px / card_stride),
                        max_scroll=total - cap,
                        animated=animated,
                    )
                return
            selected_plan = self.service.planning.library.selected_plan
            if selected_plan is not None:
                detail_viewport = plan_widgets.get('detail_viewport')
                if detail_viewport is not None and detail_viewport.collidepoint(mouse_pos):
                    d_total = int(plan_widgets.get('detail_total', 0))
                    d_cap = int(plan_widgets.get('detail_capacity', 0))
                    if d_cap > 0 and d_total > d_cap:
                        self.service.scroll_plan_detail(
                            -delta_y * base_px, max_scroll=d_total - d_cap, animated=animated
                        )
                    return

    def _sync_hover_cursor(self, rects: SceneLayout | None = None) -> None:
        desired = 'arrow'
        if self._dragging_console_splitter:
            desired = 'ns'
        elif self._dragging_splitter or self._dragging_terminal_divider is not None:
            desired = 'we'
        elif self._scrollbar_drag is not None:
            desired = 'hand'
        elif self._field_selection_drag is not None or (
            self._mouse_pos is not None
            and self.renderer.painter.active_field_hitbox is not None
            and self.renderer.painter.active_field_hitbox.rect.collidepoint(self._mouse_pos)
        ):
            desired = 'ibeam'
        elif self._mouse_pos is not None:
            resolved_rects = (
                rects
                if rects is not None
                else layout(
                    self.screen.get_size(),
                    self.service,
                    creating_spec=self.creating_spec,
                    creating_plan=self.creating_plan,
                    active_field=self.active_field,
                    painter=self.renderer.painter,
                    buffer=self.buffer,
                )
            )
            terminal_widgets = resolved_rects['terminal']
            terminal_splitter = terminal_widgets['splitter']
            if (
                terminal_widgets['expanded']
                and terminal_splitter is not None
                and terminal_splitter.collidepoint(self._mouse_pos)
            ):
                desired = 'ns'
            elif terminal_widgets['expanded'] and any(
                div_rect.collidepoint(self._mouse_pos)
                for _div_idx, div_rect in terminal_widgets['dividers']
            ):
                desired = 'we'
            elif self.service.terminal.drawer.hovered_link is not None or terminal_widgets[
                'header'
            ].collidepoint(self._mouse_pos):
                desired = 'hand'
            elif terminal_widgets['expanded'] and any(
                pane_geom['text_rect'].collidepoint(self._mouse_pos)
                for pane_geom in terminal_widgets['panes']
            ):
                desired = 'ibeam'
            elif self.service.workspace.active_panel == 'explore':
                panel_widgets = resolved_rects['widgets']['explore']
                if 'splitter' in panel_widgets and panel_widgets['splitter'].collidepoint(
                    self._mouse_pos
                ):
                    desired = 'we'
            elif resolved_rects.get('project_dropdown') is not None:
                proj_dd = resolved_rects['project_dropdown']
                assert proj_dd is not None
                if (
                    any(
                        btn_rect.collidepoint(self._mouse_pos)
                        for _path, btn_rect in proj_dd['recent_remove_buttons']
                    )
                    or any(
                        row_rect.collidepoint(self._mouse_pos)
                        for _path, row_rect in proj_dd['recent_rows']
                    )
                    or any(
                        proj_dd[key] is not None and proj_dd[key].collidepoint(self._mouse_pos)
                        for key in ('open_path_btn', 'reset', 'cancel_reset', 'confirm_reset')
                    )
                ):
                    desired = 'hand'
            elif resolved_rects.get('diagram_inspector') is not None:
                diag_w = resolved_rects['diagram_inspector']
                assert diag_w is not None
                if any(
                    diag_w[key].collidepoint(self._mouse_pos)
                    for key in ('close', 'zoom_out', 'zoom_reset', 'zoom_in', 'source_toggle')
                ):
                    desired = 'hand'
                elif self._last_layout is not None and self._last_layout.get('diagram_inspector'):
                    last_diag = self._last_layout['diagram_inspector']
                    assert last_diag is not None
                    for _link, link_rect in last_diag.get('link_buttons', ()):
                        if link_rect.collidepoint(self._mouse_pos):
                            desired = 'hand'
                            break
            elif self.service.workspace.active_panel in ('explore', 'discover', 'spec', 'plan'):
                active_panel_id = self.service.workspace.active_panel
                panel_hit_widgets = resolved_rects['widgets'].get(active_panel_id, {})
                if (
                    self._last_layout is not None
                    and active_panel_id in self._last_layout['widgets']
                    and not panel_hit_widgets.get('link_buttons')
                    and not panel_hit_widgets.get('diagram_toggle_buttons')
                    and not panel_hit_widgets.get('diagram_expand_buttons')
                    and not panel_hit_widgets.get('markdown_checkboxes')
                    and not panel_hit_widgets.get('markdown_outline_rows')
                    and not panel_hit_widgets.get('inline_hunk_buttons')
                ):
                    panel_hit_widgets = self._last_layout['widgets'][active_panel_id]
                for _link, link_rect in panel_hit_widgets.get('link_buttons', ()):
                    if link_rect.collidepoint(self._mouse_pos):
                        desired = 'hand'
                        break
                if desired == 'arrow':
                    for _diagram_key, toggle_rect in panel_hit_widgets.get(
                        'diagram_toggle_buttons', ()
                    ):
                        if toggle_rect.collidepoint(self._mouse_pos):
                            desired = 'hand'
                            break
                if desired == 'arrow':
                    for _src, _title, expand_rect in panel_hit_widgets.get(
                        'diagram_expand_buttons', ()
                    ):
                        if expand_rect.collidepoint(self._mouse_pos):
                            desired = 'hand'
                            break
                if desired == 'arrow' and active_panel_id == 'plan':
                    for dev_rect in panel_hit_widgets.get('task_deviation_banners', {}).values():
                        if dev_rect.collidepoint(self._mouse_pos):
                            desired = 'hand'
                            break
                if desired == 'arrow':
                    for _line, box_rect in panel_hit_widgets.get('markdown_checkboxes', ()):
                        if box_rect.collidepoint(self._mouse_pos):
                            desired = 'hand'
                            break
                if desired == 'arrow':
                    for _idx, outline_rect in panel_hit_widgets.get('markdown_outline_rows', ()):
                        if outline_rect.collidepoint(self._mouse_pos):
                            desired = 'hand'
                            break
                if desired == 'arrow':
                    for _ord, stage_rect, discard_rect in panel_hit_widgets.get(
                        'inline_hunk_buttons', ()
                    ):
                        if stage_rect.collidepoint(self._mouse_pos) or (
                            discard_rect is not None and discard_rect.collidepoint(self._mouse_pos)
                        ):
                            desired = 'hand'
                            break
            if desired == 'arrow' and self._last_layout is not None:
                if (
                    hit_test_scrollbar(
                        self._last_layout.get('scrollbars', []),
                        self._mouse_pos,
                        allowed_targets=allowed_scrollbar_targets(resolved_rects),
                    )
                    is not None
                ) or (
                    hit_test_copy_target(
                        self._last_layout.get('copy_targets', []),
                        self._mouse_pos,
                        allowed_scopes=allowed_copy_scopes(resolved_rects),
                    )
                    is not None
                ):
                    desired = 'hand'
                elif (
                    hit_test_selectable_viewport(
                        self._last_layout.get('text_viewports', {}), self._mouse_pos, resolved_rects
                    )
                    is not None
                ):
                    desired = 'ibeam'
                else:
                    selectable_doc = hit_test_selectable_document(
                        self._last_layout.get('selectable_documents', {}),
                        self._mouse_pos,
                        resolved_rects,
                        require_line_hit=True,
                    )
                    if selectable_doc is not None and not is_interactive_control_hit(
                        selectable_doc.surface, self._mouse_pos, resolved_rects
                    ):
                        desired = 'ibeam'
        if desired == self._cursor_mode:
            return
        self._cursor_mode = desired
        try:
            cursor = (
                pygame.SYSTEM_CURSOR_SIZENS
                if desired == 'ns'
                else pygame.SYSTEM_CURSOR_SIZEWE
                if desired == 'we'
                else pygame.SYSTEM_CURSOR_HAND
                if desired == 'hand'
                else pygame.SYSTEM_CURSOR_IBEAM
                if desired == 'ibeam'
                else pygame.SYSTEM_CURSOR_ARROW
            )
            pygame.mouse.set_cursor(cursor)
        except pygame.error:
            pass

    def _render_fingerprint(self) -> tuple[object, ...]:
        return compute_render_fingerprint(self)

    def apply_outcome(self, outcome: RoutingOutcome) -> bool:
        match outcome:
            case QuitRequested():
                return not self.service.request_quit()
            case HandledClick():
                return True
            case ToggleMaximizeWindow():
                self.toggle_maximize_window()
                return True
            case ToggleFullScreen():
                self.toggle_full_screen()
                return True
            case ScrollActiveView(
                target=scroll_target, delta_steps=delta_steps, page_delta=page_delta, edge=edge
            ):
                self._scroll_active_view(
                    scroll_target, delta_steps=delta_steps, page_delta=page_delta, edge=edge
                )
                return True
            case BeginExploreEdit():
                visible_lines: int | None = None
                if self._last_layout is not None:
                    explore_widgets = self._last_layout['widgets'].get('explore', {})
                    viewer_body = explore_widgets.get('viewer_body')
                    if viewer_body is not None:
                        line_h = max(1, code_line_height(self.renderer.painter))
                        visible_lines = max(1, viewer_body.height // line_h)
                self.service.explorer_begin_edit(visible_lines=visible_lines)
                return True
            case ClickMarkdownLine(source_line=source_line):
                now_ts = time.monotonic()
                prev_ts, prev_line = self._last_md_block_click
                self._last_md_block_click = (now_ts, source_line)
                if prev_line == source_line and (now_ts - prev_ts) <= 0.40:
                    self._last_md_block_click = (0.0, -1)
                    visible_lines: int | None = None
                    if self._last_layout is not None:
                        explore_widgets = self._last_layout['widgets'].get('explore', {})
                        viewer_body = explore_widgets.get('viewer_body')
                        if viewer_body is not None:
                            line_h = max(1, code_line_height(self.renderer.painter))
                            visible_lines = max(1, viewer_body.height // line_h)
                    self.service.explorer_begin_edit(
                        visible_lines=visible_lines, cursor_line=source_line
                    )
                return True
            case ActivateField(field=field_name, initial=initial):
                current_discover_key = self._discover_draft_key()
                discover_chat_switched = (
                    field_name == 'discover_input'
                    and self.active_field == 'discover_input'
                    and current_discover_key != self._last_discover_draft_key
                )
                if field_name != self.active_field or discover_chat_switched:
                    self.active_field = field_name
                    if field_name == 'discover_input' and not initial:
                        self.buffer = self._current_discover_draft()
                    elif field_name == 'plan_new_name' and not initial:
                        self.buffer = self._plan_draft_name
                    elif field_name == 'plan_new_state' and not initial:
                        self.buffer = self._plan_draft_state
                    elif field_name == 'spec_end_state' and not initial:
                        self.buffer = self._spec_draft_end_state
                    elif field_name == 'spec_new_name' and not initial:
                        self.buffer = self._spec_draft_name
                    else:
                        self.buffer = initial
                    self.cursor = len(self.buffer)
                    self.selection_anchor = None
                    self._field_undo.clear()
                    self._field_redo.clear()
                    self._field_selection_drag = None
                    if field_name == 'discover_input':
                        self._last_discover_draft_key = current_discover_key
                self._ui_text_selection = None
                self._ui_selection_drag = None
                return True
            case ClearField(cancel_create=cancel_create):
                leaving_discover_input = self.active_field == 'discover_input'
                leaving_find = self.active_field == 'explore_find'
                leaving_goto = self.active_field == 'explore_goto_line'
                leaving_repo_search = self.active_field == 'repo_search_query'
                leaving_question = self.active_field == 'question_answer'
                leaving_spec_create = cancel_create == 'spec' or self.active_field in (
                    'spec_end_state',
                    'spec_new_name',
                )
                leaving_plan_create = cancel_create == 'plan' or self.active_field in (
                    'plan_new_name',
                    'plan_new_state',
                )
                self._blur_field()
                if leaving_spec_create:
                    self._clear_spec_create_draft()
                if leaving_plan_create:
                    self._clear_plan_create_draft()
                if leaving_discover_input:
                    self.service.discover.set_focus_area('sidebar')
                if leaving_find and self.service.explorer.explorer.in_file_search.open:
                    self.service.explorer_close_find()
                if leaving_goto and self.service.explorer.explorer.goto_line.open:
                    self.service.explorer_close_goto_line()
                if leaving_repo_search and self.service.explorer.explorer.repo_search.open:
                    self.service.close_repo_search()
                if leaving_question and self.service.workspace.inspected_question_id is not None:
                    self.service.close_question_inspector()
                return True
            case AppendTypedText(text=text):
                self._record_field_undo()
                self.buffer, self.cursor = text_entry.replace_selection(
                    self.buffer, self.selection_anchor, self.cursor, text
                )
                self.selection_anchor = None
                self._sync_active_field_buffer()
                return True
            case DeleteBackward():
                self._record_field_undo()
                updated, cursor, had_sel = text_entry.delete_selection(
                    self.buffer, self.selection_anchor, self.cursor
                )
                if had_sel:
                    self.buffer, self.cursor = updated, cursor
                else:
                    self.buffer, self.cursor = text_entry.delete_backward_at_cursor(
                        self.buffer, self.cursor
                    )
                self.selection_anchor = None
                self._sync_active_field_buffer()
                return True
            case DeleteWordBackward():
                self._record_field_undo()
                updated, cursor, had_sel = text_entry.delete_selection(
                    self.buffer, self.selection_anchor, self.cursor
                )
                if had_sel:
                    self.buffer, self.cursor = updated, cursor
                else:
                    self.buffer, self.cursor = text_entry.delete_previous_word_at_cursor(
                        self.buffer, self.cursor
                    )
                self.selection_anchor = None
                self._sync_active_field_buffer()
                return True
            case DeleteForward():
                self._record_field_undo()
                updated, cursor, had_sel = text_entry.delete_selection(
                    self.buffer, self.selection_anchor, self.cursor
                )
                if had_sel:
                    self.buffer, self.cursor = updated, cursor
                else:
                    self.buffer, self.cursor = text_entry.delete_forward_at_cursor(
                        self.buffer, self.cursor
                    )
                self.selection_anchor = None
                self._sync_active_field_buffer()
                return True
            case DeleteWordForward():
                self._record_field_undo()
                updated, cursor, had_sel = text_entry.delete_selection(
                    self.buffer, self.selection_anchor, self.cursor
                )
                if had_sel:
                    self.buffer, self.cursor = updated, cursor
                else:
                    self.buffer, self.cursor = text_entry.delete_next_word_at_cursor(
                        self.buffer, self.cursor
                    )
                self.selection_anchor = None
                self._sync_active_field_buffer()
                return True
            case DeleteToLineStart():
                self._record_field_undo()
                updated, cursor, had_sel = text_entry.delete_selection(
                    self.buffer, self.selection_anchor, self.cursor
                )
                if had_sel:
                    self.buffer, self.cursor = updated, cursor
                else:
                    self.buffer, self.cursor = text_entry.delete_to_line_start_at_cursor(
                        self.buffer, self.cursor
                    )
                self.selection_anchor = None
                self._sync_active_field_buffer()
                return True
            case UndoField():
                if self._field_undo:
                    self._field_redo.append((self.buffer, self.cursor))
                    self.buffer, self.cursor = self._field_undo.pop()
                    self.selection_anchor = None
                    self._sync_active_field_buffer()
                return True
            case RedoField():
                if self._field_redo:
                    self._field_undo.append((self.buffer, self.cursor))
                    self.buffer, self.cursor = self._field_redo.pop()
                    self.selection_anchor = None
                    self._sync_active_field_buffer()
                return True
            case MoveCursor(
                delta=delta,
                by_word=by_word,
                edge=edge,
                extend_selection=extend_selection,
                vertical_delta=vertical_delta,
            ):
                if extend_selection:
                    if self.selection_anchor is None:
                        self.selection_anchor = self.cursor
                else:
                    span = text_entry.selection_range(
                        self.buffer, self.selection_anchor, self.cursor
                    )
                    self.selection_anchor = None
                    if span is not None and not by_word and edge is None and vertical_delta == 0:
                        self.cursor = span[0] if delta < 0 else span[1]
                        return True
                if vertical_delta != 0:
                    self.cursor = text_entry.move_cursor_vertical(
                        self.buffer, self.cursor, vertical_delta
                    )
                else:
                    self.cursor = text_entry.move_cursor(
                        self.buffer, self.cursor, delta, by_word=by_word, edge=edge
                    )
                return True
            case SelectAllField():
                if self.buffer:
                    self.selection_anchor = 0
                    self.cursor = len(self.buffer)
                return True
            case CopyField():
                if self.active_field == 'llm_api_key':
                    self.service.show_notice('Copying API key is disabled')
                    return True
                chosen = (
                    text_entry.selected_text(self.buffer, self.selection_anchor, self.cursor)
                    or self.buffer
                )
                if chosen:
                    self._clipboard.set_text(chosen)
                    self.service.show_notice('Copied to clipboard')
                return True
            case CutField():
                if self.active_field == 'llm_api_key':
                    self.service.show_notice('Cutting API key is disabled')
                    return True
                span = text_entry.selection_range(self.buffer, self.selection_anchor, self.cursor)
                if span is not None:
                    self._record_field_undo()
                    chosen = self.buffer[span[0] : span[1]]
                    self._clipboard.set_text(chosen)
                    self.buffer, self.cursor, _ = text_entry.delete_selection(
                        self.buffer, self.selection_anchor, self.cursor
                    )
                elif self.buffer:
                    self._record_field_undo()
                    self._clipboard.set_text(self.buffer)
                    self.buffer = ''
                    self.cursor = 0
                self.selection_anchor = None
                self._sync_active_field_buffer()
                return True
            case PasteField():
                raw_clip = self._clipboard.get_text()
                if (
                    raw_clip.strip()
                    and self.active_field == 'discover_input'
                    and is_large_paste(raw_clip)
                ):
                    self.service.attach_discover_pasted_text(raw_clip)
                    return True
                if (
                    raw_clip.strip()
                    and self.active_field in ('spec_end_state', 'spec_new_name')
                    and is_large_paste(raw_clip)
                ):
                    self.service.attach_spec_pasted_text(raw_clip)
                    return True
                is_multiline = text_entry.is_multiline_field(self.active_field)
                pasted = text_entry.sanitize_pasted_text(raw_clip, multiline=is_multiline)
                if pasted:
                    self._record_field_undo()
                    self.buffer, self.cursor = text_entry.replace_selection(
                        self.buffer, self.selection_anchor, self.cursor, pasted
                    )
                    self.selection_anchor = None
                    self._sync_active_field_buffer()
                    if not is_multiline and len(raw_clip) > text_entry.SINGLE_LINE_PASTE_MAX_CHARS:
                        self.service.show_notice(
                            f'Pasted text capped at {text_entry.SINGLE_LINE_PASTE_MAX_CHARS:,} chars'
                        )
                elif self.active_field in ('discover_input', 'spec_end_state', 'spec_new_name'):
                    image_getter = getattr(self._clipboard, 'get_image_bytes', None)
                    image_payload = image_getter() if callable(image_getter) else None
                    if image_payload is not None:
                        image_bytes, ext = image_payload
                        if self.active_field == 'discover_input':
                            self.service.attach_discover_image_bytes(image_bytes, extension=ext)
                        else:
                            self.service.attach_spec_image_bytes(image_bytes, extension=ext)
                return True
            case PickImageAttachment(target=target):
                self._start_image_picker(target)
                return True
            case CopySurface():
                self._copy_active_surface()
                return True
            case SelectAllSurface():
                self._select_all_active_surface()
                return True
            case CopyText(text=text, notice=notice):
                self._copy_payload(text, notice)
                return True
            case StartTextSelectionDrag(surface=surface, line_mode=line_mode):
                if self._mouse_pos is not None:
                    self._begin_text_selection(surface, line_mode, self._mouse_pos)
                return True
            case CommitField():
                if self.active_field is not None:
                    was_search = self.active_field in ('explore_search', 'explore_find')
                    keep_focus_after_commit = self.active_field in (
                        'discover_input',
                        'spec_criterion',
                        'plan_task_input',
                        'plan_steer',
                        'question_answer',
                    )
                    committed_file_action = self.active_field in (
                        'explore_new_file',
                        'explore_rename',
                    )
                    committing_discover = self.active_field == 'discover_input'
                    discover_draft_key_before = (
                        self._discover_draft_key() if committing_discover else None
                    )
                    try:
                        clear_spec, clear_plan = text_entry.commit_field_value(
                            self.active_field,
                            self.buffer,
                            self.service,
                            plan_draft_name=self._plan_draft_name,
                            plan_draft_state=self._plan_draft_state,
                            spec_draft_name=self._spec_draft_name,
                            spec_draft_end_state=self._spec_draft_end_state,
                        )
                    except (DandyUsageError, ValueError):
                        clear_spec, clear_plan = False, False
                    if (
                        committed_file_action
                        and self.service.explorer.explorer.file_action_mode is not None
                    ):
                        return True
                    if committing_discover:
                        self._clear_current_discover_draft(extra_key=discover_draft_key_before)
                        self._last_discover_draft_key = self._discover_draft_key()
                    if clear_spec:
                        self.creating_spec = False
                        self._spec_draft_name = ''
                        self._spec_draft_end_state = ''
                    if clear_plan:
                        self.creating_plan = False
                        self._plan_draft_name = ''
                        self._plan_draft_state = ''
                    if keep_focus_after_commit:
                        self.buffer = ''
                        self.cursor = 0
                        self.selection_anchor = None
                    elif self.active_field == 'explore_find':
                        pass
                    elif not was_search or self.service.explorer.explorer.focus_area == 'viewer':
                        self._blur_field()
                elif self.service.workspace.active_panel == 'discover' and (
                    self._current_discover_draft().strip()
                    or self.service.discover.library.pending_images
                    or self.service.discover.library.pending_files
                ):
                    discover_draft_key_before = self._discover_draft_key()
                    sent_chat = self.service.send_discover_message(self._current_discover_draft())
                    if sent_chat is not None:
                        self._clear_current_discover_draft(extra_key=discover_draft_key_before)
                        self._last_discover_draft_key = self._discover_draft_key()
                elif (
                    self.creating_spec
                    or (
                        self.service.workspace.active_panel == 'spec'
                        and self.service.planning.library.selected_spec is None
                        and self.service.planning.library.archived_spec_count == 0
                    )
                ) and self._spec_draft_end_state.strip():
                    try:
                        clear_spec, _ = text_entry.commit_field_value(
                            'spec_end_state',
                            self._spec_draft_end_state,
                            self.service,
                            spec_draft_name=self._spec_draft_name,
                            spec_draft_end_state=self._spec_draft_end_state,
                        )
                    except (DandyUsageError, ValueError):
                        clear_spec = False
                    if clear_spec:
                        self.creating_spec = False
                        self._spec_draft_name = ''
                        self._spec_draft_end_state = ''
                elif self.creating_plan and self._plan_draft_name.strip():
                    try:
                        _, clear_plan = text_entry.commit_field_value(
                            'plan_new_name',
                            self._plan_draft_name,
                            self.service,
                            plan_draft_name=self._plan_draft_name,
                            plan_draft_state=self._plan_draft_state,
                        )
                    except (DandyUsageError, ValueError):
                        clear_plan = False
                    if clear_plan:
                        self.creating_plan = False
                        self._plan_draft_name = ''
                        self._plan_draft_state = ''
                return True
            case StartCreateSpec(initial_end_state=initial_end_state, initial_name=initial_name):
                self.creating_spec = True
                self.active_field = 'spec_end_state'
                if initial_end_state or initial_name:
                    self._spec_draft_end_state = initial_end_state
                    self._spec_draft_name = initial_name
                self.buffer = self._spec_draft_end_state
                self.cursor = len(self.buffer)
                self.selection_anchor = None
                return True
            case RemakeSpec():
                try:
                    removed = self.service.remake_spec()
                except DandyUsageError:
                    return True
                self.creating_spec = True
                self.active_field = 'spec_end_state'
                self.buffer = removed.end_state
                self.cursor = len(self.buffer)
                self._spec_draft_end_state = removed.end_state
                self._spec_draft_name = removed.name if removed.name_customized else ''
                self.service.clear_spec_pending_images()
                for image_path in removed.image_paths:
                    self.service.workspace.add_pending_spec_image(image_path)
                for file_path in removed.file_paths:
                    self.service.workspace.add_pending_spec_file(file_path)
                return True
            case StartCreatePlan():
                self.creating_plan = True
                self.active_field = 'plan_new_name'
                self.buffer = self._plan_draft_name
                self.cursor = len(self.buffer)
                self.selection_anchor = None
                return True
            case StartSplitterDrag():
                self._dragging_splitter = True
                return True
            case StartHorizontalScrollDrag():
                self._dragging_horizontal_scroll = True
                if self._mouse_pos is not None:
                    self._scroll_horizontal_to_mouse(self._mouse_pos[0])
                return True
            case StartScrollbarDrag(target=target, position=pos):
                if self._last_layout is not None:
                    handle = next(
                        (
                            item
                            for item in reversed(self._last_layout.get('scrollbars', []))
                            if item.target == target and item.hit_rect.collidepoint(pos)
                        ),
                        None,
                    )
                    if handle is not None:
                        focus_scrollbar_target(handle.target, self.service)
                        drag, clicked_track = begin_scrollbar_drag(handle, pos)
                        self._scrollbar_drag = drag
                        if clicked_track:
                            apply_scrollbar_drag(drag, pos, self.service)
                return True
            case StartConsoleSplitterDrag():
                self._dragging_console_splitter = True
                return True
            case StartTerminalDividerDrag(divider_index=divider_index):
                self._dragging_terminal_divider = divider_index
                return True
            case StartTerminalSelectionDrag(
                pane_id=pane_id, anchor_line=anchor_line, anchor_column=anchor_column
            ):
                self._terminal_selection_drag = (pane_id, anchor_line, anchor_column)
                return True
            case StartImagePanDrag():
                self._dragging_image_pan = True
                self._last_pan_pos = self._mouse_pos
                return True
            case StartDiagramPanDrag():
                self._dragging_diagram_pan = True
                self._last_pan_pos = self._mouse_pos
                return True
            case None:
                return True

    def _apply_key_repeat(self) -> None:
        initial, interval = self.service.settings.key_repeat_millis or (0, 0)
        if pygame.key.get_repeat() != (initial, interval):
            pygame.key.set_repeat(initial, interval)

    def _handle_text_input(
        self, event: pygame.event.Event, keydown_emitted_text: list[str]
    ) -> None:
        text = getattr(event, 'text', '')
        if not text or not text.isprintable():
            return
        if text in keydown_emitted_text:
            keydown_emitted_text.remove(text)
            return
        # verified-live: SDL2/X11/Wayland emit OS-rate TEXTINPUT repeats while a key is held,
        # which would bypass key_repeat=False and double-type alongside pygame.key.set_repeat.
        if self._held_keys or self.service.keymap.capturing is not None:
            return
        if self.service.palette.palette.open:
            palette = self.service.palette.palette
            updated, cursor = text_entry.replace_selection(
                palette.query, palette.selection_anchor, palette.cursor, text
            )
            self.service.palette_set_query(updated, cursor=cursor)
            return
        self._sync_field_focus()
        if self.active_field is not None:
            self.apply_outcome(AppendTypedText(text))
        elif self.service.terminal.is_focused:
            self.service.terminal.send_text(text)
        elif self._is_code_editor_active():
            vis_lines, vis_cols = self._editor_viewport_dimensions()
            if self.service.explorer.explorer.edit_insert_text(text, now=time.monotonic()):
                self.service.explorer.explorer.ensure_cursor_visible(vis_lines, vis_cols)

    def _process_events(self, events: list[pygame.event.Event]) -> bool:
        running = True
        keydown_emitted_text: list[str] = []
        for event in events:
            if event.type in _REDRAW_EVENT_TYPES:
                self._needs_redraw = True
            if event.type == pygame.QUIT or (
                _WINDOW_CLOSE_EVENT is not None
                and event.type == _WINDOW_CLOSE_EVENT
                and getattr(event, 'window', None) in (None, self.window)
            ):
                if self._shutdown_requested or self.service.request_quit():
                    running = False
            elif _WINDOW_MAXIMIZED_EVENT is not None and event.type == _WINDOW_MAXIMIZED_EVENT:
                self._is_maximized = True
                self._sync_window_surface()
            elif _WINDOW_RESTORED_EVENT is not None and event.type == _WINDOW_RESTORED_EVENT:
                self._is_maximized = False
                self._sync_window_surface()
            elif (
                _WINDOW_DISPLAY_CHANGED_EVENT is not None
                and event.type == _WINDOW_DISPLAY_CHANGED_EVENT
            ):
                raw_index = getattr(event, 'display_index', getattr(event, 'data1', None))
                if isinstance(raw_index, int) and not isinstance(raw_index, bool):
                    self._display_sync.last_display_index = raw_index
                self._display_sync.pending_display_check_at = None
                self.sync_display_for_current_window(
                    allow_resize=True, display_index=self._display_sync.last_display_index
                )
            elif _WINDOW_MOVED_EVENT is not None and event.type == _WINDOW_MOVED_EVENT:
                if self._display_sync.probe is not None:
                    self._display_sync.pending_display_check_at = (
                        time.monotonic() + DISPLAY_MOVE_DEBOUNCE_SECONDS
                    )
            elif (
                _WINDOW_FOCUS_GAINED_EVENT is not None and event.type == _WINDOW_FOCUS_GAINED_EVENT
            ):
                self.service.on_window_focus_gained()
                if (
                    self._display_sync.probe is not None
                    and time.monotonic() - self._display_sync.last_display_check_at
                    >= DISPLAY_FOCUS_RECHECK_INTERVAL_SECONDS
                ):
                    self._display_sync.pending_display_check_at = time.monotonic()
            elif _WINDOW_FOCUS_LOST_EVENT is not None and event.type == _WINDOW_FOCUS_LOST_EVENT:
                self.service.set_window_focused(False)
                self._held_keys.clear()
                self._held_unicode_by_key.clear()
                self._ui_selection_drag = None
                self._text_selection_drag = None
                self._field_selection_drag = None
            elif event.type in (_WINDOW_SIZE_CHANGED_EVENT, _WINDOW_RESIZED_EVENT):
                self._sync_window_surface()
            elif event.type == pygame.VIDEORESIZE:
                if (
                    not self._is_fullscreen
                    and not self._is_maximized
                    and hasattr(event, 'w')
                    and hasattr(event, 'h')
                ):
                    target = (
                        max(MINIMUM_WINDOW_SIZE[0], int(event.w)),
                        max(MINIMUM_WINDOW_SIZE[1], int(event.h)),
                    )
                    if tuple(self.window.size) != target:
                        self.window.size = target
                self._sync_window_surface()
            elif event.type == pygame.KEYUP:
                self._held_keys.discard(event.key)
                self._held_unicode_by_key.pop(event.key, None)
            elif event.type == pygame.KEYDOWN:
                repeated = self._is_repeat_keydown(event)
                raw_unicode = getattr(event, 'unicode', '')
                if raw_unicode:
                    self._held_unicode_by_key[event.key] = raw_unicode
                elif not repeated:
                    self._held_unicode_by_key.pop(event.key, None)
                if _is_key_physically_held(event.key):
                    self._held_keys.add(event.key)
                palette_before = (
                    self.service.palette.palette.query
                    if self.service.palette.palette.open
                    else None
                )
                question_before = self.service.workspace.inspected_question_id
                self._last_editor_keydown_text = ''
                self._last_terminal_keydown_text = ''
                if (
                    event.key == pygame.K_ESCAPE
                    and self.active_field is None
                    and self._ui_text_selection is not None
                    and not self._ui_text_selection.is_empty
                    and not self.service.settings.open
                    and not self.service.palette.palette.open
                    and not self.service.keymap_open
                    and not self.service.explorer.explorer.repo_search.open
                ):
                    self._ui_text_selection = None
                    self._ui_selection_drag = None
                    continue
                outcome = self.handle_key(event, is_repeat=repeated)
                if self._last_editor_keydown_text:
                    keydown_emitted_text.append(self._last_editor_keydown_text)
                    self._last_editor_keydown_text = ''
                if self._last_terminal_keydown_text:
                    keydown_emitted_text.append(self._last_terminal_keydown_text)
                    self._last_terminal_keydown_text = ''
                if isinstance(outcome, AppendTypedText):
                    keydown_emitted_text.append(outcome.text)
                elif (
                    (
                        palette_before is not None
                        and self.service.palette.palette.open
                        and self.service.palette.palette.query != palette_before
                        and raw_unicode
                        and raw_unicode.isprintable()
                        and not (event.mod & (pygame.KMOD_CTRL | pygame.KMOD_ALT))
                    )
                    or (
                        isinstance(outcome, ActivateField)
                        and outcome.field
                        in (
                            'explore_search',
                            'explore_new_file',
                            'explore_rename',
                            'debug_search',
                            'terminal_search',
                        )
                        and raw_unicode
                    )
                    or (isinstance(outcome, BeginExploreEdit) and raw_unicode)
                    or (
                        question_before is None
                        and self.service.workspace.inspected_question_id is not None
                        and raw_unicode
                    )
                ):
                    keydown_emitted_text.append(raw_unicode)
                if not self.apply_outcome(outcome):
                    running = False
                self._sync_field_focus()
                self._clamp_viewer_horizontal_scroll()
            elif event.type == pygame.TEXTINPUT:
                self._handle_text_input(event, keydown_emitted_text)
            elif event.type == pygame.DROPFILE:
                dropped_path = str(getattr(event, 'file', '') or '').strip()
                if dropped_path:
                    self._handle_dropped_file(dropped_path)
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                mapped_pos = self._map_pointer(event.pos)
                self._mouse_pos = mapped_pos
                if self._try_begin_field_mouse_edit(mapped_pos):
                    self._sync_field_focus()
                    continue
                if self._try_begin_ui_selection(mapped_pos):
                    self._sync_field_focus()
                    continue
                self._ui_text_selection = None
                self._ui_selection_drag = None
                click_outcome = self.route_click(mapped_pos)
                if self.active_field is not None and not isinstance(
                    click_outcome,
                    (
                        ActivateField,
                        CommitField,
                        PickImageAttachment,
                        StartCreateSpec,
                        StartCreatePlan,
                        RemakeSpec,
                    ),
                ):
                    self._blur_field()
                if not self.apply_outcome(click_outcome):
                    running = False
                self._sync_field_focus()
            elif event.type == pygame.MOUSEBUTTONDOWN and event.button in (2, 3):
                mapped_pos = self._map_pointer(event.pos)
                self._mouse_pos = mapped_pos
                if self._last_layout is not None:
                    terminal.handle_click(
                        mapped_pos,
                        self._last_layout,
                        self.service,
                        button=event.button,
                        mods=pygame.key.get_mods(),
                    )
            elif event.type == pygame.MOUSEBUTTONUP and event.button in (2, 3):
                mapped_pos = self._map_pointer(event.pos)
                self._mouse_pos = mapped_pos
                if self._last_layout is not None:
                    terminal.handle_mouse_release(
                        mapped_pos,
                        self._last_layout,
                        self.service,
                        button=event.button,
                        mods=pygame.key.get_mods(),
                    )
            elif event.type == pygame.MOUSEBUTTONUP and event.button == 1:
                self._mouse_pos = self._map_pointer(event.pos)
                if self._field_selection_drag is not None:
                    if self._field_selection_drag == 'palette':
                        palette = self.service.palette.palette
                        if palette.selection_anchor == palette.cursor:
                            self.service.palette_set_selection(None, palette.cursor)
                    elif self.selection_anchor == self.cursor:
                        self.selection_anchor = None
                    self._field_selection_drag = None
                if self._ui_selection_drag is not None:
                    pending_drag = self._ui_selection_drag
                    self._ui_selection_drag = None
                    if not pending_drag.started_drag:
                        if pending_drag.had_existing_selection:
                            self._ui_text_selection = None
                        else:
                            self._ui_text_selection = None
                            click_outcome = self.route_click(pending_drag.down_pos)
                            if self.active_field is not None and not isinstance(
                                click_outcome,
                                (
                                    ActivateField,
                                    CommitField,
                                    PickImageAttachment,
                                    StartCreateSpec,
                                    StartCreatePlan,
                                    RemakeSpec,
                                ),
                            ):
                                self._blur_field()
                            if not self.apply_outcome(click_outcome):
                                running = False
                            self._sync_field_focus()
                if self._dragging_splitter:
                    self._dragging_splitter = False
                    self.service.explorer_set_tree_width(self.service.explorer.explorer.tree_width)
                if self._dragging_console_splitter:
                    self._dragging_console_splitter = False
                    self.service.set_terminal_height(self.service.terminal.drawer.expanded_height)
                self._dragging_terminal_divider = None
                self._terminal_selection_drag = None
                if self._last_layout is not None and self._mouse_pos is not None:
                    terminal.handle_mouse_release(
                        self._mouse_pos,
                        self._last_layout,
                        self.service,
                        button=1,
                        mods=pygame.key.get_mods(),
                    )
                self._dragging_horizontal_scroll = False
                self._scrollbar_drag = None
                if self._text_selection_drag is not None:
                    drag_surface, drag_line_mode, down_pos = self._text_selection_drag
                    self._text_selection_drag = None
                    if (
                        drag_surface == 'console'
                        and not drag_line_mode
                        and self._mouse_pos is not None
                        and abs(self._mouse_pos[0] - down_pos[0]) < 5
                        and abs(self._mouse_pos[1] - down_pos[1]) < 5
                    ):
                        console_state = self.service.console.console
                        filtered = console_state.filtered_entries()
                        idx = console_state.selected_entry_index
                        if idx is not None and 0 <= idx < len(filtered):
                            console_state.select_entry(idx)
                            self.service.jump_to_console_entry(filtered[idx])
                self._dragging_image_pan = False
                self._dragging_diagram_pan = False
                self._last_pan_pos = None
            elif event.type == pygame.MOUSEMOTION:
                mapped_pos = self._map_pointer(event.pos)
                self._mouse_pos = mapped_pos
                if self._dragging_splitter:
                    scale = max(0.5, self.service.settings.ui_scale)
                    logical_w = round(mapped_pos[0] / scale)
                    self.service.explorer.set_tree_width(logical_w)
                elif self._dragging_console_splitter:
                    scale = max(0.5, self.service.settings.ui_scale)
                    viewport_height = self.screen.get_height()
                    max_logical_height = round(
                        (viewport_height * TERMINAL_MAX_HEIGHT_RATIO) / scale
                    )
                    logical_h = min(
                        max_logical_height, round((viewport_height - mapped_pos[1]) / scale)
                    )
                    self.service.terminal.set_height(logical_h)
                elif self._dragging_terminal_divider is not None:
                    if (
                        self._last_layout is not None
                        and self._last_layout['terminal']['body'] is not None
                    ):
                        body_rect = self._last_layout['terminal']['body']
                        assert body_rect is not None
                        if body_rect.width > 0:
                            fraction = (mapped_pos[0] - body_rect.left) / float(body_rect.width)
                            self.service.terminal.adjust_split_divider(
                                self._dragging_terminal_divider, fraction
                            )
                elif self._terminal_selection_drag is not None:
                    self._update_terminal_selection_drag(mapped_pos)
                elif self._scrollbar_drag is not None:
                    apply_scrollbar_drag(self._scrollbar_drag, mapped_pos, self.service)
                elif self._field_selection_drag is not None:
                    self._update_field_selection_drag(mapped_pos)
                elif self._ui_selection_drag is not None:
                    self._update_ui_selection_drag(mapped_pos)
                elif self._text_selection_drag is not None:
                    self._update_text_selection_drag(mapped_pos)
                elif self._dragging_horizontal_scroll:
                    self._scroll_horizontal_to_mouse(mapped_pos[0])
                elif self._dragging_image_pan:
                    if self._last_pan_pos is not None:
                        delta_x = mapped_pos[0] - self._last_pan_pos[0]
                        delta_y = mapped_pos[1] - self._last_pan_pos[1]
                        if delta_x != 0 or delta_y != 0:
                            self.service.explorer_pan_image(
                                float(delta_x), float(delta_y), animated=False
                            )
                    self._last_pan_pos = mapped_pos
                elif self._dragging_diagram_pan:
                    if self._last_pan_pos is not None:
                        delta_x = mapped_pos[0] - self._last_pan_pos[0]
                        delta_y = mapped_pos[1] - self._last_pan_pos[1]
                        if delta_x != 0 or delta_y != 0:
                            self.service.pan_diagram_inspector(float(-delta_x), float(-delta_y))
                    self._last_pan_pos = mapped_pos
                else:
                    terminal.update_hover(
                        mapped_pos,
                        self._last_layout,
                        self.service,
                        mods=pygame.key.get_mods(),
                        buttons=getattr(event, 'buttons', (0, 0, 0)),
                    )
            elif event.type == pygame.MOUSEWHEEL:
                raw_pointer = pygame.mouse.get_pos()
                if raw_pointer == (0, 0) and self._mouse_pos is not None:
                    pointer = self._mouse_pos
                else:
                    pointer = self._map_pointer(raw_pointer)
                delta_x = int(getattr(event, 'x', 0))
                delta_y = int(getattr(event, 'y', 0))
                mods = pygame.key.get_mods()
                shift_held = bool(mods & pygame.KMOD_SHIFT)
                ctrl_held = bool(mods & pygame.KMOD_CTRL)
                self.handle_scroll(
                    delta_y, pointer, delta_x=delta_x, shift_held=shift_held, ctrl_held=ctrl_held
                )
                if self._ui_selection_drag is not None and self._ui_selection_drag.started_drag:
                    self._update_ui_selection_drag(pointer)
        return running

    def _wake_event_loop(self) -> None:
        with contextlib.suppress(pygame.error):
            if pygame.get_init():
                pygame.event.post(pygame.event.Event(pygame.USEREVENT))

    def _update_terminal_selection_drag(self, position: tuple[int, int]) -> None:
        if self._terminal_selection_drag is None or self._last_layout is None:
            return
        pane_id, anchor_line, anchor_col = self._terminal_selection_drag
        located = self.service.terminal.workspace.find_pane(pane_id)
        if located is None:
            return
        _tab, pane = located
        pane_geom = next(
            (g for g in self._last_layout['terminal']['panes'] if g['pane_id'] == pane_id), None
        )
        if pane_geom is None:
            return
        from dandy_ide.domain.explorer.text_selection import TextPosition

        _row, col, abs_line = terminal.pane_cell_at(position, pane_geom, pane)
        pane.set_selection(
            TextPosition(anchor_line, anchor_col),
            TextPosition(abs_line, col + 1 if col >= anchor_col else col),
            line_mode=False,
        )

    def _map_pointer(self, pos: tuple[int, int]) -> tuple[int, int]:
        if not self.service.settings.tube_tv_active:
            return pos
        return map_tube_tv_pointer(
            pos,
            self.screen.get_size(),
            self.service.settings.tube_tv,
            gpu_accelerated=self.presenter.is_gpu_accelerated,
        )

    @property
    def fps(self) -> int:
        if self._fps_override is not None:
            return self._fps_override
        return self.service.settings.frame_rate

    @fps.setter
    def fps(self, value: int | None) -> None:
        self._fps_override = value

    def run_frame(
        self, dt: float | None = None, *, pending_events: list[pygame.event.Event] | None = None
    ) -> bool:
        frame_started = time.perf_counter()
        elapsed = self.clock.tick(self.fps) / 1000.0 if dt is None else dt
        self._apply_key_repeat()
        events = list(pending_events) if pending_events else []
        events.extend(pygame.event.get())
        running = self._process_events(events)
        if self.service.consume_quit_requested() or self._shutdown_requested:
            running = False
        self._sync_field_focus()
        self._ensure_selected_items_visible()
        self._apply_pending_window_actions()

        if (
            self._display_sync.pending_display_check_at is not None
            and time.monotonic() >= self._display_sync.pending_display_check_at
        ):
            self._display_sync.pending_display_check_at = None
            self.sync_display_for_current_window(
                allow_resize=True, display_index=self._display_sync.last_display_index
            )

        if tuple(self.window.size) != self.screen.get_size():
            self._sync_window_surface()

        self.service.tick(elapsed)
        self.renderer.painter.laser_caret.tick(elapsed, animated=self.service.settings.animations)
        self.service.poll()
        self._poll_image_picker()
        self._sync_field_focus()
        self._validate_ui_selection()
        self._step_ui_selection_autoscroll(elapsed)
        is_animating = (
            self.service.has_active_motion()
            or self.renderer.painter.laser_caret.is_gliding
            or (self._ui_selection_drag is not None and self._ui_selection_drag.started_drag)
        )
        fingerprint = self._render_fingerprint()
        should_render = (
            self._needs_redraw or is_animating or fingerprint != self._last_render_fingerprint
        )

        draw_ms = 0.0
        if should_render:
            draw_started = time.perf_counter()
            self._last_layout = self.renderer.render(
                self.service,
                active_field=self.active_field,
                buffer=self.buffer,
                cursor=self.cursor,
                creating_spec=self.creating_spec,
                creating_plan=self.creating_plan,
                mouse_pos=self._mouse_pos,
                dragging_splitter=self._dragging_splitter,
                dragging_console_splitter=self._dragging_console_splitter,
                spec_draft_name=self._spec_draft_name,
                spec_draft_end_state=self._spec_draft_end_state,
                plan_draft_name=self._plan_draft_name,
                plan_draft_state=self._plan_draft_state,
                discover_draft=self._current_discover_draft(),
                selection=text_entry.selection_range(
                    self.buffer, self.selection_anchor, self.cursor
                ),
                ui_selection=self._ui_text_selection,
                active_scrollbar=(
                    self._scrollbar_drag.target if self._scrollbar_drag is not None else None
                ),
            )
            effects = self._active_shader_effects()
            self.presenter.present(
                tube_tv=self.service.settings.tube_tv,
                blueprint=self.service.settings.blueprint,
                scale=self.service.settings.ui_scale,
                light_mode=self.service.theme.is_light,
                effects=effects,
                upload=True,
            )
            self._sync_hover_cursor(self._last_layout)
            self._needs_redraw = False
            self._last_render_fingerprint = fingerprint
            self._frames_rendered += 1
            draw_ms = (time.perf_counter() - draw_started) * 1000.0
        elif self.presenter.is_gpu_accelerated and self.service.settings.animations:
            effects = self._active_shader_effects()
            if effects or self.service.settings.has_animated_effects:
                self.presenter.present(
                    tube_tv=self.service.settings.tube_tv,
                    blueprint=self.service.settings.blueprint,
                    scale=self.service.settings.ui_scale,
                    light_mode=self.service.theme.is_light,
                    effects=effects,
                    upload=False,
                )
        elif not self.service.settings.tube_tv_active:
            self.crt.release()

        frame_ms = (time.perf_counter() - frame_started) * 1000.0
        self._frame_perf_samples.append((frame_ms, draw_ms, should_render))
        return running

    def _step_moth_anchor(self, target: tuple[float, float] | None) -> tuple[float, float] | None:
        if not self.service.settings.desk_moths_active:
            self._moth_anchor = None
            self._moth_anchor_vel = (0.0, 0.0)
            self._last_moth_step_at = None
            return None
        now = time.monotonic()
        if target is None:
            self._last_moth_step_at = now
            return self._moth_anchor
        if (
            self._moth_anchor is None
            or self._last_moth_step_at is None
            or not self.service.settings.animations
        ):
            self._moth_anchor = target
            self._moth_anchor_vel = (0.0, 0.0)
            self._last_moth_step_at = now
            return self._moth_anchor
        dt = max(0.0, min(0.1, now - self._last_moth_step_at))
        self._last_moth_step_at = now
        ax, ay = self._moth_anchor
        vx, vy = self._moth_anchor_vel
        next_x, next_vx = smooth_damp(ax, target[0], vx, dt, smooth_time=0.55, epsilon=0.25)
        next_y, next_vy = smooth_damp(ay, target[1], vy, dt, smooth_time=0.55, epsilon=0.25)
        self._moth_anchor = (next_x, next_y)
        self._moth_anchor_vel = (next_vx, next_vy)
        return self._moth_anchor

    def _step_neon_focus_rect(self) -> pygame.Rect | None:
        if not self.service.settings.retro_neon_active:
            self._neon_focus_edges = None
            self._neon_focus_vel = (0.0, 0.0, 0.0, 0.0)
            self._last_neon_step_at = None
            return None
        target = resolve_retro_neon_focus_rect(self._last_layout, self.service)
        now = time.monotonic()
        if target is None:
            self._last_neon_step_at = now
            return self._edges_to_rect(self._neon_focus_edges)
        target_edges = (
            float(target.left),
            float(target.top),
            float(target.right),
            float(target.bottom),
        )
        if (
            self._neon_focus_edges is None
            or self._last_neon_step_at is None
            or not self.service.settings.animations
        ):
            self._neon_focus_edges = target_edges
            self._neon_focus_vel = (0.0, 0.0, 0.0, 0.0)
            self._last_neon_step_at = now
            return target
        dt = max(0.0, min(0.1, now - self._last_neon_step_at))
        self._last_neon_step_at = now
        cur = self._neon_focus_edges
        vel = self._neon_focus_vel
        nl, vl = smooth_damp(cur[0], target_edges[0], vel[0], dt, smooth_time=0.20, epsilon=0.25)
        nt, vt = smooth_damp(cur[1], target_edges[1], vel[1], dt, smooth_time=0.20, epsilon=0.25)
        nr, vr = smooth_damp(cur[2], target_edges[2], vel[2], dt, smooth_time=0.20, epsilon=0.25)
        nb, vb = smooth_damp(cur[3], target_edges[3], vel[3], dt, smooth_time=0.20, epsilon=0.25)
        self._neon_focus_edges = (nl, nt, nr, nb)
        self._neon_focus_vel = (vl, vt, vr, vb)
        return self._edges_to_rect(self._neon_focus_edges)

    @staticmethod
    def _edges_to_rect(edges: tuple[float, float, float, float] | None) -> pygame.Rect | None:
        if edges is None:
            return None
        left, top, right, bottom = edges
        return pygame.Rect(
            round(left), round(top), max(1, round(right - left)), max(1, round(bottom - top))
        )

    def _step_synapse_bolts(
        self,
        now: float,
        *,
        focus_key: tuple[object, ...] | None,
        target: tuple[float, float] | None,
    ) -> tuple[tuple[SynapseBolt, ...], tuple[float, float] | None]:
        if not self.service.settings.synapse_active:
            self._synapse_tracker.reset()
            return ((), None)
        bolts = self._synapse_tracker.step(
            target,
            now=now,
            level=self.service.settings.synapse,
            focus_key=focus_key,
            scale=self.service.settings.ui_scale,
            animated=self.service.settings.animations,
        )
        return (bolts, target or self._synapse_tracker.last_anchor)

    def _step_data_goblin(
        self,
        now: float,
        *,
        focus_key: tuple[object, ...] | None,
        target: tuple[float, float] | None,
    ) -> DataGoblinSnapshot | None:
        if not self.service.settings.data_goblin_active:
            self._data_goblin_tracker.reset()
            return None
        return self._data_goblin_tracker.step(
            target,
            now=now,
            level=self.service.settings.data_goblin,
            viewport_size=self.screen.get_size(),
            focus_key=focus_key,
            scale=self.service.settings.ui_scale,
            animated=self.service.settings.animations,
        )

    def _step_terminal_climate(self, now: float) -> tuple[float, float]:
        if not self.service.settings.terminal_climate_active:
            self._terminal_climate_tracker.reset()
            return (0.0, 0.0)
        active_workers = resolve_terminal_climate_activity(self.service)
        temperature = self._terminal_climate_tracker.step(
            active_workers=active_workers,
            now=now,
            level=self.service.settings.terminal_climate,
            animated=self.service.settings.animations,
        )
        return (temperature, self._terminal_climate_tracker.flame_phase)

    def _active_shader_effects(self) -> tuple[ShaderEffect, ...]:
        now = shader_time_seconds()
        shared_focus_key: tuple[object, ...] | None = None
        shared_focus_target: tuple[float, float] | None = None
        if (
            self.service.settings.desk_moths_active
            or self.service.settings.synapse_active
            or self.service.settings.data_goblin_active
        ):
            shared_focus_key, shared_focus_target = resolve_ambient_focus(
                self._last_layout, self.service, active_field=self.active_field
            )
        moth_target = self._step_moth_anchor(shared_focus_target)
        neon_focus_rect = self._step_neon_focus_rect()
        synapse_bolts, synapse_focus = self._step_synapse_bolts(
            now, focus_key=shared_focus_key, target=shared_focus_target
        )
        data_goblin_snapshot = self._step_data_goblin(
            now, focus_key=shared_focus_key, target=shared_focus_target
        )
        terminal_climate_temperature, terminal_climate_flame_phase = self._step_terminal_climate(
            now
        )
        return collect_workspace_shader_effects(
            self._last_layout,
            self.service,
            active_field=self.active_field,
            buffer=self.buffer,
            mouse_pos=self._mouse_pos,
            moth_target=moth_target,
            neon_focus_rect=neon_focus_rect,
            synapse_bolts=synapse_bolts,
            synapse_focus=synapse_focus,
            terminal_climate_temperature=terminal_climate_temperature,
            terminal_climate_flame_phase=terminal_climate_flame_phase,
            data_goblin_snapshot=data_goblin_snapshot,
            time_seconds=now,
        )

    def _idle_wait_millis(self) -> int:
        wait_seconds = min(
            IDLE_MAX_WAIT_SECONDS, max(IDLE_MIN_WAIT_SECONDS, self.service.next_idle_wake_seconds())
        )
        if self._display_sync.pending_display_check_at is not None:
            remaining = max(0.01, self._display_sync.pending_display_check_at - time.monotonic())
            wait_seconds = min(wait_seconds, remaining)
        caret_wait = self.renderer.painter.laser_caret.seconds_until_next_blink_flip()
        if caret_wait is not None:
            wait_seconds = min(wait_seconds, caret_wait)
        return max(1, round(wait_seconds * 1000.0))

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        # Declared best-effort boundary (verified-live): shutdown cleanup must finish all teardown steps.
        with contextlib.suppress(Exception):
            self.service.terminal.set_wake_callback(None)
        with contextlib.suppress(Exception):
            self.renderer.painter.emoji.close()
        with contextlib.suppress(Exception):
            clear_terminal_row_cache()
        with contextlib.suppress(Exception):
            self.presenter.release()
        with contextlib.suppress(Exception):
            self.service.close()
        # Declared best-effort boundary (verified-live): pygame teardown errors must not abort shutdown.
        with contextlib.suppress(Exception):
            pygame.quit()

    def _install_signal_handlers(self) -> dict[int, object]:
        previous: dict[int, object] = {}
        if threading.current_thread() is not threading.main_thread():
            return previous

        def _handle_shutdown(signum: int, _frame: object) -> None:
            # verified-live: never call pygame.event.post() from a signal handler to avoid SDL mutex deadlock.
            self._shutdown_requested = True
            self._shutdown_signal_count += 1
            if self._shutdown_signal_count >= 2:
                self._restore_signal_handlers(previous)
                if signum == getattr(signal, 'SIGINT', -1):
                    raise KeyboardInterrupt

        for sig_name in ('SIGINT', 'SIGTERM', 'SIGHUP', 'SIGBREAK'):
            sig = getattr(signal, sig_name, None)
            if sig is None:
                continue
            try:
                previous[int(sig)] = signal.getsignal(sig)
                signal.signal(sig, _handle_shutdown)
            except (OSError, ValueError):
                pass
        return previous

    @staticmethod
    def _restore_signal_handlers(previous: dict[int, object]) -> None:
        for sig_num, handler in previous.items():
            with contextlib.suppress(OSError, ValueError):
                signal.signal(sig_num, handler)  # type: ignore[arg-type]

    def _start_image_picker(self, target: str) -> None:
        if self._image_pick_in_flight:
            return
        initial_dir = self.service.project.root
        picker_fn = getattr(self._file_picker, 'pick_files', self._file_picker.pick_images)
        if not isinstance(self._file_picker, OsFilePicker):
            picked = picker_fn(initial_dir=initial_dir)
            self._apply_picked_images(target, picked)
            return
        self._image_pick_in_flight = True

        def _worker() -> None:
            try:
                picked = picker_fn(initial_dir=initial_dir)
            except Exception:
                # Declared best-effort boundary (verified-live): OS file dialog failures must not crash the IDE.
                picked = ()
            self._image_pick_queue.put((target, picked))
            with contextlib.suppress(pygame.error):
                pygame.event.post(pygame.event.Event(pygame.USEREVENT))

        threading.Thread(target=_worker, name='dandy-image-picker', daemon=True).start()

    def _poll_image_picker(self) -> None:
        while True:
            try:
                target, picked = self._image_pick_queue.get_nowait()
            except queue.Empty:
                break
            self._image_pick_in_flight = False
            self._apply_picked_images(target, picked)

    def _apply_picked_images(self, target: str, picked_paths: tuple[str, ...]) -> None:
        if not picked_paths:
            return
        for raw_path in picked_paths:
            if target == 'discover':
                self.service.attach_discover_dropped_file(raw_path)
            elif target == 'spec':
                self.service.attach_spec_dropped_file(raw_path)
        self._needs_redraw = True

    def _handle_dropped_file(self, dropped_path: str) -> None:
        active_panel = self.service.workspace.active_panel
        if active_panel == 'discover':
            self.service.attach_discover_dropped_file(dropped_path)
            self._needs_redraw = True
            return
        if active_panel == 'spec':
            library = self.service.planning.library
            showing_new_spec = self.creating_spec or (
                library.selected_spec is None and library.archived_spec_count == 0
            )
            if showing_new_spec:
                self.service.attach_spec_dropped_file(dropped_path)
                self._needs_redraw = True

    def run(self) -> None:
        previous_signals = self._install_signal_handlers()
        try:
            running = True
            last_monotonic = time.monotonic()
            while running and not self._shutdown_requested:
                has_live_synapse = (
                    self.service.settings.synapse_active
                    and self._synapse_tracker.has_live_bolts(shader_time_seconds())
                )
                has_live_gpu_shaders = (
                    self.presenter.is_gpu_accelerated
                    and self.service.settings.animations
                    and (
                        self.service.settings.has_animated_effects
                        or has_live_synapse
                        or bool(self._active_shader_effects())
                    )
                )
                has_live_cpu_effects = (
                    not self.presenter.is_gpu_accelerated
                    and self.service.settings.animations
                    and (self.service.settings.has_animated_effects or has_live_synapse)
                )
                if has_live_cpu_effects:
                    self._needs_redraw = True
                if (
                    self._needs_redraw
                    or self.service.has_active_motion()
                    or self.renderer.painter.laser_caret.is_gliding
                    or has_live_gpu_shaders
                ):
                    running = self.run_frame()
                    last_monotonic = time.monotonic()
                    continue
                first_event = pygame.event.wait(self._idle_wait_millis())
                now = time.monotonic()
                slept = max(0.0, now - last_monotonic)
                last_monotonic = now
                self.clock.tick()
                if self._shutdown_requested:
                    break
                if first_event.type != pygame.NOEVENT:
                    self.service.tick(slept)
                    running = self.run_frame(dt=0.0, pending_events=[first_event])
                else:
                    running = self.run_frame(dt=slept, pending_events=[])
        finally:
            self._restore_signal_handlers(previous_signals)
            self.close()
