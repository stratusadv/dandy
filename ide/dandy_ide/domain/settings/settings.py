from collections.abc import Callable, Mapping

from dandy_ide.domain.animation import SmoothScroll
from dandy_ide.domain.events import FeedbackEvent, NotificationKind
from dandy_ide.domain.exceptions import UnknownSettingUsageError
from dandy_ide.domain.settings.defaults import (
    TERMINAL_AUTO_ACTIVATE_VENV_NAME,
    TERMINAL_CLIMATE_CHOICES,
    TERMINAL_CLIMATE_NAME,
    TERMINAL_CLIMATE_OFF,
    TERMINAL_CURSOR_BLINK_NAME,
    TERMINAL_CURSOR_STYLE_CHOICES,
    TERMINAL_CURSOR_STYLE_DEFAULT,
    TERMINAL_CURSOR_STYLE_NAME,
    TERMINAL_SCROLLBACK_CHOICES,
    TERMINAL_SCROLLBACK_DEFAULT,
    TERMINAL_SCROLLBACK_NAME,
    TERMINAL_SHELL_PROFILE_CHOICES,
    TERMINAL_SHELL_PROFILE_DEFAULT,
    TERMINAL_SHELL_PROFILE_NAME,
    AUTOMATIC_FRAME_RATE,
    AUTOMATIC_UI_SCALE,
    AUTUMN_BREEZE_CHOICES,
    AUTUMN_BREEZE_NAME,
    AUTUMN_BREEZE_OFF,
    BLUEPRINT_CHOICES,
    BLUEPRINT_NAME,
    BLUEPRINT_OFF,
    CAUSTICS_CHOICES,
    CAUSTICS_NAME,
    CAUSTICS_OFF,
    CHALLENGE_LEVEL_BALANCED,
    CHALLENGE_LEVEL_CHOICES,
    CHALLENGE_LEVEL_NAME,
    CHOICE_KIND,
    CODE_FONT_NAME,
    CODE_FONT_SIZE_NAME,
    DATA_GOBLIN_CHOICES,
    DATA_GOBLIN_NAME,
    DATA_GOBLIN_OFF,
    DEFAULT_CODE_FONT_SIZE,
    DEFAULT_FONT_FAMILY,
    DEFAULT_INTERFACE_FONT_SIZE,
    DEFAULT_REFRESH_RATE,
    DEFAULT_SCHEMA,
    DESK_MOTHS_CHOICES,
    DESK_MOTHS_NAME,
    DESK_MOTHS_OFF,
    EFFECT_CHOICE_NAMES,
    FRAME_RATE_NAME,
    GROUP_KIND,
    INTERFACE_FONT_NAME,
    INTERFACE_FONT_SIZE_NAME,
    KEY_REPEAT_NAME,
    KEY_REPEAT_SPEED_NAME,
    KEY_REPEAT_SPEED_NORMAL,
    KOI_POND_CHOICES,
    KOI_POND_NAME,
    KOI_POND_OFF,
    MINIMUM_UI_SCALE,
    NOTIFICATIONS_ENABLED_PATH,
    NOTIFICATIONS_WHEN_ALWAYS,
    NOTIFICATIONS_WHEN_CHOICES,
    NOTIFICATIONS_WHEN_PATH,
    NOTIFICATIONS_WHEN_UNFOCUSED,
    RAIN_EFFECT_CHOICES,
    RAIN_EFFECT_NAME,
    RAIN_EFFECT_OFF,
    RETRO_NEON_CHOICES,
    RETRO_NEON_NAME,
    RETRO_NEON_OFF,
    SCROLL_SPEED_NAME,
    SCROLL_SPEED_NORMAL,
    SOUND_NAME,
    SYNAPSE_CHOICES,
    SYNAPSE_NAME,
    SYNAPSE_OFF,
    THEME_NAME,
    TUBE_TV_CHOICES,
    TUBE_TV_HEAVY,
    TUBE_TV_NAME,
    TUBE_TV_NORMAL,
    TUBE_TV_OFF,
    TUBE_TV_VINTAGE,
    UNLIMITED_FRAME_RATE,
    binding_default,
    clamp_refresh_rate,
    clamp_ui_scale,
    key_repeat_millis,
    parse_font_size,
    parse_frame_rate_choice,
    parse_scale_choice,
    scroll_speed_multiplier,
)
from dandy_ide.domain.settings.menu import Menu
from dandy_ide.domain.settings_schema import (
    PATH_SEPARATOR,
    LeafIndex,
    MenuPath,
    SchemaNode,
    ValueMap,
    index_schema,
    leaf_of,
    nest_values,
    path_of,
    read_values,
    resolve,
)
from dandy_ide.domain.theme.modes import DEFAULT_MODE, SYSTEM_MODE, resolve_mode, theme_display_name

ChordResolver = Callable[[str], str]


class WorkspaceSettings:
    def __init__(
        self,
        schema: SchemaNode | None = None,
        values: Mapping[str, object] | None = None,
        detected_scale_factor: float = MINIMUM_UI_SCALE,
        detected_theme_mode: str = DEFAULT_MODE,
        detected_refresh_rate: int = DEFAULT_REFRESH_RATE,
    ) -> None:
        self._schema = dict(schema if schema is not None else DEFAULT_SCHEMA)
        self._levels, self._leaves, self._groups = index_schema(self._schema)
        self._specs: LeafIndex = {**self._groups, **self._leaves}
        self._resolved: dict[str, str] = {}
        self._command_paths: dict[str, str] = {}
        for path, spec in self._leaves.items():
            command_name = spec.get('command')
            if isinstance(command_name, str) and command_name:
                self._command_paths[command_name] = path
        self._values: ValueMap = {key: binding_default(spec) for key, spec in self._leaves.items()}
        stored = read_values(self._levels, self._leaves, values or {})
        self._apply_legacy_code_font_values(values or {}, stored)
        self._apply_legacy_crt_values(values or {}, stored)
        self._apply_legacy_sound_values(values or {}, stored)
        self._values.update(
            {path: value for path, value in stored.items() if self._command_at(path) is None}
        )
        self._stored = set(stored) - {path for path in stored if self._command_at(path) is not None}
        self._detected_scale_factor = clamp_ui_scale(detected_scale_factor)
        self._detected_theme_mode = resolve_mode(detected_theme_mode)
        self._detected_refresh_rate = clamp_refresh_rate(detected_refresh_rate)
        self._chord_resolver: ChordResolver | None = None
        self._menu = Menu(self._levels)
        self.open = False
        self._scroll = SmoothScroll()
        self.open_dropdown: str | None = None
        self._dropdown_scroll = SmoothScroll()
        self.focus_area: str = 'categories'
        self.focused_key: str | None = None
        self.dropdown_highlight_index: int | None = None
        self._pending_scroll_to_focused: bool = False
        self._pending_scroll_dropdown_to_highlight: bool = False

    @property
    def schema(self) -> SchemaNode:
        return self._schema

    @property
    def menu(self) -> MenuPath:
        return self._menu.path

    def keys(self) -> list[str]:
        return list(self._leaves)

    def menu_levels(self) -> list[MenuPath]:
        return self._menu.levels()

    def entries_at(self, prefix: MenuPath) -> list[str]:
        return self._menu.entries_at(prefix)

    def at_root(self) -> bool:
        return self._menu.at_root()

    def open_group(self, path: str) -> None:
        self._menu.open_group(path)
        self.scroll_offset = 0
        self.focused_key = None
        self.close_dropdown()

    def select_group(self, path: str) -> None:
        if path_of(self._menu.path) != path:
            self.scroll_offset = 0
            self.focused_key = None
            self.close_dropdown()
        self._menu.select_group(path)

    def leave(self) -> None:
        self._menu.leave()
        self.scroll_offset = 0
        self.focused_key = None
        self.close_dropdown()

    def go_root(self) -> None:
        self._menu.go_root()
        self.scroll_offset = 0
        self.focus_area = 'categories'
        self.focused_key = None
        self.close_dropdown()

    def is_open(self, path: str) -> bool:
        return self._menu.is_open(path)

    def active_category(self) -> str | None:
        if self._menu.path:
            return path_of(self._menu.path)
        root_entries = self.entries_at(())
        for entry in root_entries:
            if self.is_group(entry):
                return entry
        return None

    def active_top_category(self) -> str | None:
        if self._menu.path:
            return self._menu.path[0]
        return self.active_category()

    def current_entries(self) -> list[str]:
        active = self.active_category()
        prefix = tuple(active.split(PATH_SEPARATOR)) if active is not None else ()
        return self.entries_at(prefix)

    def top_categories(self) -> list[str]:
        return [entry for entry in self.entries_at(()) if self.is_group(entry)]

    def focus_categories(self) -> None:
        self.focus_area = 'categories'
        self.focused_key = None
        self.close_dropdown()

    def focus_rows(self, key: str | None = None) -> bool:
        entries = self.current_entries()
        if not entries:
            self.focus_area = 'categories'
            self.focused_key = None
            return False
        self.focus_area = 'rows'
        if key is not None:
            resolved = self.holds(key)
            if resolved in entries:
                self.focused_key = resolved
                self._pending_scroll_to_focused = True
                return True
        if self.focused_key not in entries:
            self.focused_key = entries[0]
        self._pending_scroll_to_focused = True
        return True

    def step_category(self, delta: int) -> bool:
        categories = self.top_categories()
        if not categories:
            return False
        active_top = self.active_top_category()
        current_index = categories.index(active_top) if active_top in categories else 0
        next_index = max(0, min(len(categories) - 1, current_index + delta))
        if next_index == current_index and self.focus_area == 'categories':
            return False
        self.select_group(categories[next_index])
        self.focus_area = 'categories'
        self.focused_key = None
        return True

    def step_row(self, delta: int) -> bool:
        entries = self.current_entries()
        if not entries:
            return False
        if self.focus_area != 'rows' or self.focused_key not in entries:
            self.focus_area = 'rows'
            self.focused_key = entries[0] if delta >= 0 else entries[-1]
            self._pending_scroll_to_focused = True
            return True
        current_index = entries.index(self.focused_key)
        next_index = max(0, min(len(entries) - 1, current_index + delta))
        if next_index == current_index:
            return False
        self.focused_key = entries[next_index]
        self._pending_scroll_to_focused = True
        return True

    def jump_row(self, *, to_end: bool) -> bool:
        entries = self.current_entries()
        if not entries:
            return False
        target = entries[-1] if to_end else entries[0]
        changed = self.focus_area != 'rows' or self.focused_key != target
        self.focus_area = 'rows'
        self.focused_key = target
        self._pending_scroll_to_focused = True
        return changed

    def consume_scroll_to_focused(self) -> bool:
        pending = self._pending_scroll_to_focused
        self._pending_scroll_to_focused = False
        return pending

    def consume_scroll_dropdown_to_highlight(self) -> bool:
        pending = self._pending_scroll_dropdown_to_highlight
        self._pending_scroll_dropdown_to_highlight = False
        return pending

    @property
    def scroll_offset(self) -> int:
        return self._scroll.int_value

    @scroll_offset.setter
    def scroll_offset(self, value: float) -> None:
        self._scroll.snap(value)

    @property
    def dropdown_scroll(self) -> int:
        return self._dropdown_scroll.int_value

    @dropdown_scroll.setter
    def dropdown_scroll(self, value: float) -> None:
        self._dropdown_scroll.snap(value)

    @property
    def is_animating(self) -> bool:
        return self._scroll.is_animating or self._dropdown_scroll.is_animating

    def tick(self, dt: float, *, animated: bool = True) -> None:
        self._scroll.tick(dt, animated=animated)
        self._dropdown_scroll.tick(dt, animated=animated)

    def scroll_by(
        self, delta_pixels: float, *, max_scroll: int | None = None, animated: bool = False
    ) -> int:
        previous_target = self._scroll.target
        self._scroll.scroll_by(
            delta_pixels,
            max_scroll=float(max_scroll) if max_scroll is not None else None,
            animated=animated,
        )
        if self._scroll.target != previous_target:
            self.close_dropdown()
        return self.scroll_offset

    def is_segmented_choice(self, key: str) -> bool:
        if self.is_group(key) or self.kind(key) != CHOICE_KIND:
            return False
        options = self.choices(key)
        if not (2 <= len(options) <= 3):
            return False
        return all(len(self.display_choice(key, opt)) <= 10 for opt in options)

    def is_dropdown_choice(self, key: str) -> bool:
        if self.is_group(key) or self.kind(key) != CHOICE_KIND:
            return False
        return len(self.choices(key)) > 1 and not self.is_segmented_choice(key)

    def toggle_dropdown(self, key: str) -> bool:
        resolved = self.holds(key)
        if resolved is None or not self.is_dropdown_choice(resolved) or self.is_inactive(resolved):
            self.close_dropdown()
            return False
        if self.open_dropdown == resolved:
            self.close_dropdown()
            return False
        self.open_dropdown = resolved
        self.dropdown_scroll = 0
        options = self.choices(resolved)
        current_value = str(self.get(resolved))
        self.dropdown_highlight_index = (
            options.index(current_value) if current_value in options else (0 if options else None)
        )
        self._pending_scroll_dropdown_to_highlight = True
        return True

    def close_dropdown(self) -> bool:
        was_open = self.open_dropdown is not None
        self.open_dropdown = None
        self.dropdown_scroll = 0
        self.dropdown_highlight_index = None
        self._pending_scroll_dropdown_to_highlight = False
        return was_open

    def step_dropdown_highlight(self, delta: int) -> bool:
        if self.open_dropdown is None:
            return False
        options = self.choices(self.open_dropdown)
        if not options:
            return False
        if self.dropdown_highlight_index is None:
            current_value = str(self.get(self.open_dropdown))
            current_index = options.index(current_value) if current_value in options else 0
        else:
            current_index = max(0, min(len(options) - 1, self.dropdown_highlight_index))
        next_index = max(0, min(len(options) - 1, current_index + delta))
        if next_index == self.dropdown_highlight_index:
            return False
        self.dropdown_highlight_index = next_index
        self._pending_scroll_dropdown_to_highlight = True
        return True

    def jump_dropdown_highlight(self, *, to_end: bool) -> bool:
        if self.open_dropdown is None:
            return False
        options = self.choices(self.open_dropdown)
        if not options:
            return False
        target = len(options) - 1 if to_end else 0
        if target == self.dropdown_highlight_index:
            return False
        self.dropdown_highlight_index = target
        self._pending_scroll_dropdown_to_highlight = True
        return True

    def highlighted_dropdown_option(self) -> str | None:
        if self.open_dropdown is None:
            return None
        options = self.choices(self.open_dropdown)
        if not options or self.dropdown_highlight_index is None:
            return None
        idx = max(0, min(len(options) - 1, self.dropdown_highlight_index))
        return options[idx]

    def scroll_dropdown_by(
        self, delta_items: float, *, max_scroll: int, animated: bool = False
    ) -> int:
        clamped_max = max(0, max_scroll)
        self._dropdown_scroll.scroll_by(
            delta_items, max_scroll=float(clamped_max), animated=animated
        )
        return self.dropdown_scroll

    def path(self, key: str) -> str:
        resolved_path = self.holds(key)
        if resolved_path is None:
            error_message = f'unknown setting: {key}'
            raise UnknownSettingUsageError(error_message)
        return resolved_path

    def holds(self, key: str) -> str | None:
        cached_path = self._resolved.get(key)
        if cached_path is not None:
            return cached_path
        resolved_path = resolve(self._paths(), key)
        if resolved_path is None and key.startswith('keybindings.') and key.count('.') == 1:
            resolved_path = self._command_paths.get(key.split('.', 1)[1])
        if resolved_path is not None:
            self._resolved[key] = resolved_path
        return resolved_path

    def key_for_command(self, command: str) -> str | None:
        return self._command_paths.get(command)

    def entry_count(self, key: str) -> int:
        resolved = self.holds(key)
        if resolved is None or resolved not in self._groups:
            return 0
        prefix = tuple(resolved.split(PATH_SEPARATOR))
        return len(self.entries_at(prefix))

    def is_group(self, key: str) -> bool:
        return self.holds(key) in self._groups

    def spec(self, key: str) -> SchemaNode:
        return self._specs[self.path(key)]

    def label(self, key: str) -> str:
        return str(self.spec(key).get('title') or _title_from_name(key))

    def kind(self, key: str) -> str:
        if self.is_group(key):
            return GROUP_KIND
        spec = self.spec(key)
        return CHOICE_KIND if 'enum' in spec else str(spec.get('type', 'boolean'))

    def choices(self, key: str) -> list[str]:
        return [str(choice) for choice in self.spec(key).get('enum', [])]

    def get(self, key: str) -> str | bool:
        return self._values[self.path(key)]

    def has_value(self, key: str) -> bool:
        return self.path(key) in self._stored

    def display_choice(self, key: str, choice: str) -> str:
        if self.is_theme(key):
            resolved_mode = resolve_mode(choice, self._detected_theme_mode)
            if choice == SYSTEM_MODE:
                return f'{SYSTEM_MODE} ({theme_display_name(resolved_mode)})'
            return theme_display_name(resolved_mode)
        if self._is_font_size(key):
            return f'{choice}px'
        if self._is_frame_rate(key):
            normalized = str(choice).strip().lower()
            if normalized == AUTOMATIC_FRAME_RATE:
                return f'{AUTOMATIC_FRAME_RATE} ({self._detected_refresh_rate} fps)'
            if normalized == UNLIMITED_FRAME_RATE:
                return UNLIMITED_FRAME_RATE
            parsed_fps = parse_frame_rate_choice(normalized)
            if parsed_fps is not None:
                return f'{parsed_fps} fps'
        if self._is_effect_choice(key):
            return str(choice).strip().capitalize() or 'Off'
        if self._is_notifications_when(key):
            normalized = str(choice).strip().lower()
            if normalized == NOTIFICATIONS_WHEN_UNFOCUSED:
                return 'When Unfocused'
            if normalized == NOTIFICATIONS_WHEN_ALWAYS:
                return 'Always'
        return str(choice)

    def display(self, key: str) -> str:
        command = self.chord_command(key)
        if command is not None and self._chord_resolver is not None:
            return self._chord_resolver(command)
        value = self.get(key)
        if isinstance(value, bool):
            return 'on' if value else 'off'
        return self.display_choice(key, str(value))

    def set(self, key: str, value: str | bool) -> None:
        resolved = self.path(key)
        self._values[resolved] = value
        self._stored.add(resolved)
        if self.open_dropdown == resolved:
            self.close_dropdown()

    def toggle(self, key: str) -> None:
        self.set(key, not self.get(key))

    def cycle(self, key: str) -> None:
        choices = self.choices(key)
        if choices:
            current_choice = self.get(key)
            index = choices.index(current_choice) if current_choice in choices else -1
            self.set(key, choices[(index + 1) % len(choices)])

    def step_choice(self, key: str, delta: int) -> bool:
        choices = self.choices(key)
        if not choices or delta == 0:
            return False
        current_choice = str(self.get(key))
        index = choices.index(current_choice) if current_choice in choices else 0
        next_index = max(0, min(len(choices) - 1, index + delta))
        if next_index == index:
            return False
        self.set(key, choices[next_index])
        return True

    def values(self) -> SchemaNode:
        return nest_values(self._levels, self._mirrorable_values())

    def _mirrorable_values(self) -> ValueMap:
        # verified-live: a chord row mirrors the keymap artifacts, so persisting its text into
        # settings.json would leave a second copy of the binding that survives a rebind or a keymap
        # reset and silently disagrees with `~/.config/dandy/ide/keymap.json`.
        return {
            path: value for path, value in self._values.items() if self._command_at(path) is None
        }

    def is_theme(self, key: str) -> bool:
        theme_path = resolve(self._paths(), THEME_NAME)
        return theme_path is not None and self.holds(key) == theme_path

    def _apply_legacy_code_font_values(
        self, raw_values: Mapping[str, object], stored: ValueMap
    ) -> None:
        typography_raw = raw_values.get('typography')
        sources: list[Mapping[str, object]] = [raw_values]
        if isinstance(typography_raw, Mapping):
            sources.insert(0, typography_raw)
        for legacy_key, target_key in (
            ('reading_font', CODE_FONT_NAME),
            ('reading_font_size', CODE_FONT_SIZE_NAME),
        ):
            target_path = self.holds(target_key)
            if target_path is None or target_path in stored:
                continue
            for source in sources:
                if legacy_key in source and isinstance(source[legacy_key], str):
                    stored[target_path] = source[legacy_key]
                    break

    def _apply_legacy_crt_values(self, raw_values: Mapping[str, object], stored: ValueMap) -> None:
        tube_path = self.holds(TUBE_TV_NAME)
        if tube_path is None or tube_path in stored:
            return
        appearance_raw = raw_values.get('appearance')
        sources: list[Mapping[str, object]] = [raw_values]
        if isinstance(appearance_raw, Mapping):
            sources.insert(0, appearance_raw)
        for source in sources:
            if 'crt_effect' in source and isinstance(source['crt_effect'], bool):
                stored[tube_path] = TUBE_TV_NORMAL if source['crt_effect'] else TUBE_TV_OFF
                break

    def _apply_legacy_sound_values(
        self, raw_values: Mapping[str, object], stored: ValueMap
    ) -> None:
        sound_path = self.holds(SOUND_NAME)
        if sound_path is None or sound_path in stored:
            return
        appearance_raw = raw_values.get('appearance')
        if isinstance(appearance_raw, Mapping) and isinstance(appearance_raw.get('sound'), bool):
            stored[sound_path] = appearance_raw['sound']

    def sound_event(self, key: str) -> FeedbackEvent | None:
        resolved = self.holds(key)
        if resolved is None or resolved in self._groups:
            return None
        raw_event = self._specs.get(resolved, {}).get('sound_event')
        if not isinstance(raw_event, str) or not raw_event:
            return None
        try:
            return FeedbackEvent(raw_event)
        except ValueError:
            return None

    def is_sound_enabled(self, event: FeedbackEvent) -> bool:
        if not self.sound:
            return False
        for path, spec in self._leaves.items():
            if spec.get('sound_event') == event.value:
                return bool(self._values.get(path, True))
        return True

    def notification_kind(self, key: str) -> NotificationKind | None:
        resolved = self.holds(key)
        if resolved is None or resolved in self._groups:
            return None
        raw_kind = self._specs.get(resolved, {}).get('notification_kind')
        if not isinstance(raw_kind, str) or not raw_kind:
            return None
        try:
            return NotificationKind(raw_kind)
        except ValueError:
            return None

    def is_notification_enabled(self, kind: NotificationKind, *, window_focused: bool) -> bool:
        if not self.notifications_enabled:
            return False
        if self.notifications_when == NOTIFICATIONS_WHEN_UNFOCUSED and window_focused:
            return False
        for path, spec in self._leaves.items():
            if spec.get('notification_kind') == kind.value:
                return bool(self._values.get(path, True))
        return True

    def _is_notifications_when(self, key: str) -> bool:
        when_path = self.holds(NOTIFICATIONS_WHEN_PATH)
        return when_path is not None and self.holds(key) == when_path

    def _is_font_size(self, key: str) -> bool:
        resolved = self.holds(key)
        if resolved is None:
            return False
        return resolved in (self.holds(INTERFACE_FONT_SIZE_NAME), self.holds(CODE_FONT_SIZE_NAME))

    def _is_frame_rate(self, key: str) -> bool:
        frame_rate_path = self.holds(FRAME_RATE_NAME)
        return frame_rate_path is not None and self.holds(key) == frame_rate_path

    def _is_effect_choice(self, key: str) -> bool:
        resolved = self.holds(key)
        if resolved is None:
            return False
        return any(
            resolved == self.holds(name)
            for name in EFFECT_CHOICE_NAMES
            if self.holds(name) is not None
        )

    def is_inactive(self, key: str) -> bool:
        speed_path = self.holds(KEY_REPEAT_SPEED_NAME)
        if speed_path is not None and self.holds(key) == speed_path and not self.key_repeat:
            return True
        if self.sound_event(key) is not None and not self.sound:
            return True
        return bool(
            not self.notifications_enabled
            and (self._is_notifications_when(key) or self.notification_kind(key) is not None)
        )

    def _paths(self) -> list[str]:
        return [*self._leaves, *self._groups]

    @property
    def sound(self) -> bool:
        return bool(self.get('sound')) if self.holds('sound') else True

    @sound.setter
    def sound(self, value: bool) -> None:
        self.set('sound', value)

    @property
    def notifications_enabled(self) -> bool:
        return (
            bool(self.get(NOTIFICATIONS_ENABLED_PATH))
            if self.holds(NOTIFICATIONS_ENABLED_PATH)
            else True
        )

    @notifications_enabled.setter
    def notifications_enabled(self, value: bool) -> None:
        self.set(NOTIFICATIONS_ENABLED_PATH, value)

    @property
    def notifications_when(self) -> str:
        return self._get_choice_setting(
            NOTIFICATIONS_WHEN_PATH, NOTIFICATIONS_WHEN_CHOICES, NOTIFICATIONS_WHEN_UNFOCUSED
        )

    @notifications_when.setter
    def notifications_when(self, value: str) -> None:
        self._set_choice_setting(
            NOTIFICATIONS_WHEN_PATH, value, NOTIFICATIONS_WHEN_CHOICES, NOTIFICATIONS_WHEN_UNFOCUSED
        )

    @property
    def animations(self) -> bool:
        return bool(self.get('animations')) if self.holds('animations') else True

    @animations.setter
    def animations(self, value: bool) -> None:
        self.set('animations', value)

    @property
    def ui_scale_choice(self) -> str:
        return str(self.get('ui_scale'))

    @ui_scale_choice.setter
    def ui_scale_choice(self, value: str) -> None:
        self.set('ui_scale', value)

    @property
    def ui_scale(self) -> float:
        if self.ui_scale_choice == AUTOMATIC_UI_SCALE:
            return self._detected_scale_factor
        parsed_scale = parse_scale_choice(self.ui_scale_choice)
        if parsed_scale is None:
            return MINIMUM_UI_SCALE
        return clamp_ui_scale(parsed_scale)

    @property
    def detected_scale_factor(self) -> float:
        return self._detected_scale_factor

    def set_detected_scale_factor(self, value: float) -> bool:
        clamped = clamp_ui_scale(value)
        if abs(clamped - self._detected_scale_factor) < 1e-4:
            return False
        self._detected_scale_factor = clamped
        return True

    @property
    def detected_refresh_rate(self) -> int:
        return self._detected_refresh_rate

    def set_detected_refresh_rate(self, value: int) -> bool:
        clamped = clamp_refresh_rate(value)
        if clamped == self._detected_refresh_rate:
            return False
        self._detected_refresh_rate = clamped
        return True

    def step_ui_scale(self, direction: int) -> float:
        options = self.choices('ui_scale')
        numeric_steps: list[tuple[float, str]] = []
        for choice in options:
            if choice == AUTOMATIC_UI_SCALE:
                continue
            parsed = parse_scale_choice(choice)
            if parsed is not None:
                numeric_steps.append((clamp_ui_scale(parsed), choice))
        if not numeric_steps:
            return self.ui_scale
        numeric_steps.sort(key=lambda item: item[0])
        current = self.ui_scale
        if direction > 0:
            for value, choice in numeric_steps:
                if value > current + 1e-4:
                    self.ui_scale_choice = choice
                    return self.ui_scale
            self.ui_scale_choice = numeric_steps[-1][1]
            return self.ui_scale
        if direction < 0:
            for value, choice in reversed(numeric_steps):
                if value < current - 1e-4:
                    self.ui_scale_choice = choice
                    return self.ui_scale
            self.ui_scale_choice = numeric_steps[0][1]
            return self.ui_scale
        return self.ui_scale

    def reset_ui_scale(self) -> float:
        self.ui_scale_choice = AUTOMATIC_UI_SCALE
        return self.ui_scale

    def _get_choice_setting(self, name: str, valid_choices: list[str], fallback: str) -> str:
        if not self.holds(name):
            return fallback
        raw = str(self.get(name)).strip().lower()
        return raw if raw in valid_choices else fallback

    def _set_choice_setting(
        self, name: str, value: str, valid_choices: list[str], fallback: str
    ) -> None:
        normalized = str(value).strip().lower()
        self.set(name, normalized if normalized in valid_choices else fallback)

    @property
    def tube_tv(self) -> str:
        return self._get_choice_setting(TUBE_TV_NAME, TUBE_TV_CHOICES, TUBE_TV_OFF)

    @tube_tv.setter
    def tube_tv(self, value: str) -> None:
        self._set_choice_setting(TUBE_TV_NAME, value, TUBE_TV_CHOICES, TUBE_TV_OFF)

    @property
    def tube_tv_active(self) -> bool:
        return self.tube_tv != TUBE_TV_OFF

    @property
    def crt_effect(self) -> bool:
        return self.tube_tv_active

    @crt_effect.setter
    def crt_effect(self, value: bool) -> None:
        self.tube_tv = TUBE_TV_NORMAL if value else TUBE_TV_OFF

    @property
    def rain_effect(self) -> str:
        return self._get_choice_setting(RAIN_EFFECT_NAME, RAIN_EFFECT_CHOICES, RAIN_EFFECT_OFF)

    @rain_effect.setter
    def rain_effect(self, value: str) -> None:
        self._set_choice_setting(RAIN_EFFECT_NAME, value, RAIN_EFFECT_CHOICES, RAIN_EFFECT_OFF)

    @property
    def rain_effect_active(self) -> bool:
        return self.rain_effect != RAIN_EFFECT_OFF

    @property
    def desk_moths(self) -> str:
        return self._get_choice_setting(DESK_MOTHS_NAME, DESK_MOTHS_CHOICES, DESK_MOTHS_OFF)

    @desk_moths.setter
    def desk_moths(self, value: str) -> None:
        self._set_choice_setting(DESK_MOTHS_NAME, value, DESK_MOTHS_CHOICES, DESK_MOTHS_OFF)

    @property
    def desk_moths_active(self) -> bool:
        return self.desk_moths != DESK_MOTHS_OFF

    @property
    def caustics(self) -> str:
        return self._get_choice_setting(CAUSTICS_NAME, CAUSTICS_CHOICES, CAUSTICS_OFF)

    @caustics.setter
    def caustics(self, value: str) -> None:
        self._set_choice_setting(CAUSTICS_NAME, value, CAUSTICS_CHOICES, CAUSTICS_OFF)

    @property
    def caustics_active(self) -> bool:
        return self.caustics != CAUSTICS_OFF

    @property
    def blueprint(self) -> str:
        return self._get_choice_setting(BLUEPRINT_NAME, BLUEPRINT_CHOICES, BLUEPRINT_OFF)

    @blueprint.setter
    def blueprint(self, value: str) -> None:
        self._set_choice_setting(BLUEPRINT_NAME, value, BLUEPRINT_CHOICES, BLUEPRINT_OFF)

    @property
    def blueprint_active(self) -> bool:
        return self.blueprint != BLUEPRINT_OFF

    @property
    def koi_pond(self) -> str:
        return self._get_choice_setting(KOI_POND_NAME, KOI_POND_CHOICES, KOI_POND_OFF)

    @koi_pond.setter
    def koi_pond(self, value: str) -> None:
        self._set_choice_setting(KOI_POND_NAME, value, KOI_POND_CHOICES, KOI_POND_OFF)

    @property
    def koi_pond_active(self) -> bool:
        return self.koi_pond != KOI_POND_OFF

    @property
    def retro_neon(self) -> str:
        return self._get_choice_setting(RETRO_NEON_NAME, RETRO_NEON_CHOICES, RETRO_NEON_OFF)

    @retro_neon.setter
    def retro_neon(self, value: str) -> None:
        self._set_choice_setting(RETRO_NEON_NAME, value, RETRO_NEON_CHOICES, RETRO_NEON_OFF)

    @property
    def retro_neon_active(self) -> bool:
        return self.retro_neon != RETRO_NEON_OFF

    @property
    def synapse(self) -> str:
        return self._get_choice_setting(SYNAPSE_NAME, SYNAPSE_CHOICES, SYNAPSE_OFF)

    @synapse.setter
    def synapse(self, value: str) -> None:
        self._set_choice_setting(SYNAPSE_NAME, value, SYNAPSE_CHOICES, SYNAPSE_OFF)

    @property
    def synapse_active(self) -> bool:
        return self.synapse != SYNAPSE_OFF

    @property
    def terminal_climate(self) -> str:
        return self._get_choice_setting(
            TERMINAL_CLIMATE_NAME, TERMINAL_CLIMATE_CHOICES, TERMINAL_CLIMATE_OFF
        )

    @terminal_climate.setter
    def terminal_climate(self, value: str) -> None:
        self._set_choice_setting(
            TERMINAL_CLIMATE_NAME, value, TERMINAL_CLIMATE_CHOICES, TERMINAL_CLIMATE_OFF
        )

    @property
    def terminal_climate_active(self) -> bool:
        return self.terminal_climate != TERMINAL_CLIMATE_OFF

    @property
    def challenge_level(self) -> str:
        return self._get_choice_setting(
            CHALLENGE_LEVEL_NAME, CHALLENGE_LEVEL_CHOICES, CHALLENGE_LEVEL_BALANCED
        )

    @challenge_level.setter
    def challenge_level(self, value: str) -> None:
        self._set_choice_setting(
            CHALLENGE_LEVEL_NAME, value, CHALLENGE_LEVEL_CHOICES, CHALLENGE_LEVEL_BALANCED
        )

    @property
    def terminal_shell_profile(self) -> str:
        return self._get_choice_setting(
            TERMINAL_SHELL_PROFILE_NAME,
            TERMINAL_SHELL_PROFILE_CHOICES,
            TERMINAL_SHELL_PROFILE_DEFAULT,
        )

    @terminal_shell_profile.setter
    def terminal_shell_profile(self, value: str) -> None:
        self._set_choice_setting(
            TERMINAL_SHELL_PROFILE_NAME,
            value,
            TERMINAL_SHELL_PROFILE_CHOICES,
            TERMINAL_SHELL_PROFILE_DEFAULT,
        )

    @property
    def terminal_scrollback_lines(self) -> int:
        raw = self._get_choice_setting(
            TERMINAL_SCROLLBACK_NAME, TERMINAL_SCROLLBACK_CHOICES, TERMINAL_SCROLLBACK_DEFAULT
        )
        return int(raw) if raw.isdigit() else int(TERMINAL_SCROLLBACK_DEFAULT)

    @terminal_scrollback_lines.setter
    def terminal_scrollback_lines(self, value: int | str) -> None:
        self._set_choice_setting(
            TERMINAL_SCROLLBACK_NAME,
            str(value),
            TERMINAL_SCROLLBACK_CHOICES,
            TERMINAL_SCROLLBACK_DEFAULT,
        )

    @property
    def terminal_cursor_style(self) -> str:
        return self._get_choice_setting(
            TERMINAL_CURSOR_STYLE_NAME, TERMINAL_CURSOR_STYLE_CHOICES, TERMINAL_CURSOR_STYLE_DEFAULT
        )

    @terminal_cursor_style.setter
    def terminal_cursor_style(self, value: str) -> None:
        self._set_choice_setting(
            TERMINAL_CURSOR_STYLE_NAME,
            value,
            TERMINAL_CURSOR_STYLE_CHOICES,
            TERMINAL_CURSOR_STYLE_DEFAULT,
        )

    @property
    def terminal_cursor_blink(self) -> bool:
        return (
            bool(self.get(TERMINAL_CURSOR_BLINK_NAME))
            if self.holds(TERMINAL_CURSOR_BLINK_NAME)
            else True
        )

    @terminal_cursor_blink.setter
    def terminal_cursor_blink(self, value: bool) -> None:
        self.set(TERMINAL_CURSOR_BLINK_NAME, bool(value))

    @property
    def terminal_auto_activate_venv(self) -> bool:
        return (
            bool(self.get(TERMINAL_AUTO_ACTIVATE_VENV_NAME))
            if self.holds(TERMINAL_AUTO_ACTIVATE_VENV_NAME)
            else False
        )

    @terminal_auto_activate_venv.setter
    def terminal_auto_activate_venv(self, value: bool) -> None:
        self.set(TERMINAL_AUTO_ACTIVATE_VENV_NAME, bool(value))

    @property
    def data_goblin(self) -> str:
        return self._get_choice_setting(DATA_GOBLIN_NAME, DATA_GOBLIN_CHOICES, DATA_GOBLIN_OFF)

    @data_goblin.setter
    def data_goblin(self, value: str) -> None:
        self._set_choice_setting(DATA_GOBLIN_NAME, value, DATA_GOBLIN_CHOICES, DATA_GOBLIN_OFF)

    @property
    def data_goblin_active(self) -> bool:
        return self.data_goblin != DATA_GOBLIN_OFF

    @property
    def autumn_breeze(self) -> str:
        return self._get_choice_setting(
            AUTUMN_BREEZE_NAME, AUTUMN_BREEZE_CHOICES, AUTUMN_BREEZE_OFF
        )

    @autumn_breeze.setter
    def autumn_breeze(self, value: str) -> None:
        self._set_choice_setting(
            AUTUMN_BREEZE_NAME, value, AUTUMN_BREEZE_CHOICES, AUTUMN_BREEZE_OFF
        )

    @property
    def autumn_breeze_active(self) -> bool:
        return self.autumn_breeze != AUTUMN_BREEZE_OFF

    @property
    def has_animated_effects(self) -> bool:
        return (
            self.rain_effect_active
            or self.desk_moths_active
            or self.caustics_active
            or self.koi_pond_active
            or self.retro_neon_active
            or self.terminal_climate_active
            or self.data_goblin_active
            or self.autumn_breeze_active
            or self.tube_tv in (TUBE_TV_HEAVY, TUBE_TV_VINTAGE)
        )

    @property
    def theme_choice(self) -> str:
        return str(self.get(THEME_NAME))

    @theme_choice.setter
    def theme_choice(self, value: str) -> None:
        self.set(THEME_NAME, value)

    @property
    def theme_mode(self) -> str:
        return resolve_mode(self.theme_choice, self._detected_theme_mode)

    @property
    def interface_font(self) -> str:
        return (
            str(self.get(INTERFACE_FONT_NAME))
            if self.holds(INTERFACE_FONT_NAME)
            else DEFAULT_FONT_FAMILY
        )

    @interface_font.setter
    def interface_font(self, value: str) -> None:
        self.set(INTERFACE_FONT_NAME, value)

    @property
    def code_font(self) -> str:
        return str(self.get(CODE_FONT_NAME)) if self.holds(CODE_FONT_NAME) else DEFAULT_FONT_FAMILY

    @code_font.setter
    def code_font(self, value: str) -> None:
        self.set(CODE_FONT_NAME, value)

    @property
    def interface_font_size(self) -> int:
        if not self.holds(INTERFACE_FONT_SIZE_NAME):
            return DEFAULT_INTERFACE_FONT_SIZE
        return parse_font_size(self.get(INTERFACE_FONT_SIZE_NAME), DEFAULT_INTERFACE_FONT_SIZE)

    @interface_font_size.setter
    def interface_font_size(self, value: int | str) -> None:
        self.set(INTERFACE_FONT_SIZE_NAME, str(parse_font_size(value, DEFAULT_INTERFACE_FONT_SIZE)))

    @property
    def code_font_size(self) -> int:
        if not self.holds(CODE_FONT_SIZE_NAME):
            return DEFAULT_CODE_FONT_SIZE
        return parse_font_size(self.get(CODE_FONT_SIZE_NAME), DEFAULT_CODE_FONT_SIZE)

    @code_font_size.setter
    def code_font_size(self, value: int | str) -> None:
        self.set(CODE_FONT_SIZE_NAME, str(parse_font_size(value, DEFAULT_CODE_FONT_SIZE)))

    @property
    def frame_rate_choice(self) -> str:
        if not self.holds(FRAME_RATE_NAME):
            return AUTOMATIC_FRAME_RATE
        return str(self.get(FRAME_RATE_NAME))

    @frame_rate_choice.setter
    def frame_rate_choice(self, value: str) -> None:
        self.set(FRAME_RATE_NAME, value)

    @property
    def frame_rate(self) -> int:
        choice = self.frame_rate_choice.strip().lower()
        if choice == UNLIMITED_FRAME_RATE:
            return 0
        if choice == AUTOMATIC_FRAME_RATE:
            return self._detected_refresh_rate
        parsed = parse_frame_rate_choice(choice)
        if parsed is None:
            return self._detected_refresh_rate
        return parsed

    def chord_command(self, key: str) -> str | None:
        return self._command_at(self.path(key))

    def bind_chord_resolver(self, resolver: ChordResolver) -> None:
        self._chord_resolver = resolver

    def _command_at(self, path: str) -> str | None:
        command = self._specs.get(path, {}).get('command')
        return command if isinstance(command, str) and command else None

    @property
    def key_repeat(self) -> bool:
        return bool(self.get(KEY_REPEAT_NAME)) if self.holds(KEY_REPEAT_NAME) else True

    @key_repeat.setter
    def key_repeat(self, value: bool) -> None:
        self.set(KEY_REPEAT_NAME, value)

    @property
    def key_repeat_speed(self) -> str:
        if self.holds(KEY_REPEAT_SPEED_NAME):
            return str(self.get(KEY_REPEAT_SPEED_NAME))
        return KEY_REPEAT_SPEED_NORMAL

    @key_repeat_speed.setter
    def key_repeat_speed(self, value: str) -> None:
        self.set(KEY_REPEAT_SPEED_NAME, value)

    @property
    def key_repeat_millis(self) -> tuple[int, int] | None:
        if not self.key_repeat:
            return None
        return key_repeat_millis(self.key_repeat_speed)

    @property
    def scroll_speed(self) -> str:
        if self.holds(SCROLL_SPEED_NAME):
            return str(self.get(SCROLL_SPEED_NAME))
        return SCROLL_SPEED_NORMAL

    @scroll_speed.setter
    def scroll_speed(self, value: str) -> None:
        self.set(SCROLL_SPEED_NAME, value)

    @property
    def scroll_speed_multiplier(self) -> float:
        return scroll_speed_multiplier(self.scroll_speed)


def _title_from_name(key: str) -> str:
    return leaf_of(key).replace('_', ' ').capitalize()
