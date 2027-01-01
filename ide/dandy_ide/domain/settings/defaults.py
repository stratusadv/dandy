from collections.abc import Mapping

from dandy_ide.domain.keymap.chord import CHORD_LIST_SEPARATOR, display_spelling
from dandy_ide.domain.keymap.commands import CATEGORIES, COMMANDS
from dandy_ide.domain.theme.modes import (
    CYAN_LIGHT_MODE,
    DARK_MODE,
    LIGHT_MODE,
    ONE_DARK_MODE,
    ROSE_PINE_MODE,
    SYSTEM_MODE,
)

MINIMUM_UI_SCALE = 1.0
MAXIMUM_UI_SCALE = 2.0
AUTOMATIC_UI_SCALE = 'auto'
UI_SCALE_CHOICES = [AUTOMATIC_UI_SCALE, '1', '1.25', '1.5', '1.75', '2']
THEME_CHOICES = [SYSTEM_MODE, LIGHT_MODE, DARK_MODE, CYAN_LIGHT_MODE, ONE_DARK_MODE, ROSE_PINE_MODE]

DEFAULT_FONT_FAMILY = 'Iosevka Mono'
FONT_FAMILY_CHOICES = [
    DEFAULT_FONT_FAMILY,
    'JetBrains Mono',
    'Fira Code',
    'IBM Plex Mono',
    'Inter',
    'IBM Plex Sans',
    'Plus Jakarta Sans',
    'System Sans',
    'System Mono',
    'System Serif',
]
DEFAULT_INTERFACE_FONT_SIZE = 13
DEFAULT_CODE_FONT_SIZE = 13
MINIMUM_FONT_SIZE = 10
MAXIMUM_FONT_SIZE = 24
INTERFACE_FONT_SIZE_CHOICES = ['11', '12', '13', '14', '15', '16', '18']
CODE_FONT_SIZE_CHOICES = ['11', '12', '13', '14', '15', '16', '18', '20']
INTERFACE_FONT_NAME = 'interface_font'
CODE_FONT_NAME = 'code_font'
INTERFACE_FONT_SIZE_NAME = 'interface_font_size'
CODE_FONT_SIZE_NAME = 'code_font_size'

FRAME_RATE_NAME = 'frame_rate'
AUTOMATIC_FRAME_RATE = 'auto'
UNLIMITED_FRAME_RATE = 'unlimited'
DEFAULT_REFRESH_RATE = 60
MINIMUM_REFRESH_RATE = 30
MAXIMUM_REFRESH_RATE = 360
FRAME_RATE_CHOICES = [AUTOMATIC_FRAME_RATE, '60', '120', '144', '240', UNLIMITED_FRAME_RATE]

TUBE_TV_NAME = 'tube_tv'
TUBE_TV_OFF = 'off'
TUBE_TV_SUBTLE = 'subtle'
TUBE_TV_NORMAL = 'normal'
TUBE_TV_HEAVY = 'heavy'
TUBE_TV_VINTAGE = 'vintage'
TUBE_TV_CHOICES = [TUBE_TV_OFF, TUBE_TV_SUBTLE, TUBE_TV_NORMAL, TUBE_TV_HEAVY, TUBE_TV_VINTAGE]

RAIN_EFFECT_NAME = 'rain_effect'
RAIN_EFFECT_OFF = 'off'
RAIN_EFFECT_LIGHT = 'light'
RAIN_EFFECT_NORMAL = 'normal'
RAIN_EFFECT_HEAVY = 'heavy'
RAIN_EFFECT_STORM = 'storm'
RAIN_EFFECT_CHOICES = [
    RAIN_EFFECT_OFF,
    RAIN_EFFECT_LIGHT,
    RAIN_EFFECT_NORMAL,
    RAIN_EFFECT_HEAVY,
    RAIN_EFFECT_STORM,
]

DESK_MOTHS_NAME = 'desk_moths'
DESK_MOTHS_OFF = 'off'
DESK_MOTHS_CHOICES = [DESK_MOTHS_OFF, 'single', 'pair', 'flock']

CAUSTICS_NAME = 'caustics'
CAUSTICS_OFF = 'off'
CAUSTICS_CHOICES = [CAUSTICS_OFF, 'gentle', 'lagoon', 'deep']

BLUEPRINT_NAME = 'blueprint'
BLUEPRINT_OFF = 'off'
BLUEPRINT_CHOICES = [BLUEPRINT_OFF, 'trace', 'classic', 'vellum']

KOI_POND_NAME = 'koi_pond'
KOI_POND_OFF = 'off'
KOI_POND_CHOICES = [KOI_POND_OFF, 'quiet', 'pond', 'lively']

RETRO_NEON_NAME = 'retro_neon'
RETRO_NEON_OFF = 'off'
RETRO_NEON_CHOICES = [RETRO_NEON_OFF, 'arcade', 'outrun', 'cyberpunk']

SYNAPSE_NAME = 'synapse'
SYNAPSE_OFF = 'off'
SYNAPSE_CHOICES = [SYNAPSE_OFF, 'pulse', 'circuit', 'surge']

TERMINAL_CLIMATE_NAME = 'terminal_climate'
TERMINAL_CLIMATE_OFF = 'off'
TERMINAL_CLIMATE_CHOICES = [TERMINAL_CLIMATE_OFF, 'subtle', 'normal', 'intense']

TERMINAL_SHELL_PROFILE_NAME = 'shell_profile'
TERMINAL_SHELL_PROFILE_DEFAULT = 'auto'
TERMINAL_SHELL_PROFILE_CHOICES = [
    'auto',
    'bash',
    'zsh',
    'fish',
    'sh',
    'pwsh',
    'powershell',
    'cmd',
    'git_bash',
]
TERMINAL_SCROLLBACK_NAME = 'scrollback_lines'
TERMINAL_SCROLLBACK_DEFAULT = '5000'
TERMINAL_SCROLLBACK_CHOICES = ['1000', '2500', '5000', '10000', '25000']
TERMINAL_CURSOR_STYLE_NAME = 'cursor_style'
TERMINAL_CURSOR_STYLE_DEFAULT = 'block'
TERMINAL_CURSOR_STYLE_CHOICES = ['block', 'bar', 'underline']
TERMINAL_CURSOR_BLINK_NAME = 'cursor_blink'
TERMINAL_AUTO_ACTIVATE_VENV_NAME = 'auto_activate_venv'

DATA_GOBLIN_NAME = 'data_goblin'
DATA_GOBLIN_OFF = 'off'
DATA_GOBLIN_CHOICES = [DATA_GOBLIN_OFF, 'prospector', 'hoarder', 'swarm']

AUTUMN_BREEZE_NAME = 'autumn_breeze'
AUTUMN_BREEZE_OFF = 'off'
AUTUMN_BREEZE_CHOICES = [AUTUMN_BREEZE_OFF, 'breeze', 'gust', 'squall']

EFFECT_CHOICE_NAMES = (
    TUBE_TV_NAME,
    RAIN_EFFECT_NAME,
    DESK_MOTHS_NAME,
    CAUSTICS_NAME,
    BLUEPRINT_NAME,
    KOI_POND_NAME,
    RETRO_NEON_NAME,
    SYNAPSE_NAME,
    TERMINAL_CLIMATE_NAME,
    DATA_GOBLIN_NAME,
    AUTUMN_BREEZE_NAME,
)

GROUP_KIND = 'group'
CHOICE_KIND = 'choice'
THEME_NAME = 'theme'
SOUND_NAME = 'sound'
NOTIFICATIONS_ENABLED_PATH = 'notifications.enabled'
NOTIFICATIONS_WHEN_PATH = 'notifications.when'
NOTIFICATIONS_WHEN_UNFOCUSED = 'unfocused'
NOTIFICATIONS_WHEN_ALWAYS = 'always'
NOTIFICATIONS_WHEN_CHOICES = [NOTIFICATIONS_WHEN_UNFOCUSED, NOTIFICATIONS_WHEN_ALWAYS]

KEY_REPEAT_NAME = 'key_repeat'
KEY_REPEAT_SPEED_NAME = 'key_repeat_speed'
KEY_REPEAT_SPEED_SLOW = 'slow'
KEY_REPEAT_SPEED_NORMAL = 'normal'
KEY_REPEAT_SPEED_FAST = 'fast'
KEY_REPEAT_SPEED_CHOICES = [KEY_REPEAT_SPEED_SLOW, KEY_REPEAT_SPEED_NORMAL, KEY_REPEAT_SPEED_FAST]
KEY_REPEAT_MILLIS_BY_SPEED = {
    KEY_REPEAT_SPEED_SLOW: (600, 60),
    KEY_REPEAT_SPEED_NORMAL: (400, 33),
    KEY_REPEAT_SPEED_FAST: (250, 16),
}

SCROLL_SPEED_NAME = 'scroll_speed'
SCROLL_SPEED_SLOW = 'slow'
SCROLL_SPEED_NORMAL = 'normal'
SCROLL_SPEED_FAST = 'fast'
SCROLL_SPEED_CHOICES = [SCROLL_SPEED_SLOW, SCROLL_SPEED_NORMAL, SCROLL_SPEED_FAST]
SCROLL_SPEED_MULTIPLIERS = {
    SCROLL_SPEED_SLOW: 0.6,
    SCROLL_SPEED_NORMAL: 1.0,
    SCROLL_SPEED_FAST: 1.65,
}

CHALLENGE_LEVEL_NAME = 'challenge_level'
CHALLENGE_LEVEL_OFF = 'off'
CHALLENGE_LEVEL_BALANCED = 'balanced'
CHALLENGE_LEVEL_RELENTLESS = 'relentless'
CHALLENGE_LEVEL_CHOICES = [
    CHALLENGE_LEVEL_OFF,
    CHALLENGE_LEVEL_BALANCED,
    CHALLENGE_LEVEL_RELENTLESS,
]

APPEARANCE_GROUP = {
    'type': 'object',
    'title': 'Appearance',
    'properties': {
        'theme': {
            'type': 'string',
            'enum': THEME_CHOICES,
            'default': SYSTEM_MODE,
            'title': 'Theme',
        },
        'ui_scale': {
            'type': 'string',
            'enum': UI_SCALE_CHOICES,
            'default': AUTOMATIC_UI_SCALE,
            'title': 'UI scale',
        },
        'animations': {'type': 'boolean', 'default': True, 'title': 'Animations'},
    },
}

SOUNDS_GROUP = {
    'type': 'object',
    'title': 'Sounds',
    'properties': {
        SOUND_NAME: {'type': 'boolean', 'default': True, 'title': 'All Sounds'},
        'spec_complete': {
            'type': 'boolean',
            'default': True,
            'title': 'Spec Complete Celebration',
            'sound_event': 'spec_complete',
        },
        'complete': {
            'type': 'boolean',
            'default': True,
            'title': 'Task & Plan Complete',
            'sound_event': 'complete',
        },
        'create': {
            'type': 'boolean',
            'default': True,
            'title': 'Create & Launch',
            'sound_event': 'create',
        },
        'deviation': {
            'type': 'boolean',
            'default': True,
            'title': 'Deviation Alert',
            'sound_event': 'deviation',
        },
        'error': {
            'type': 'boolean',
            'default': True,
            'title': 'Error Alert',
            'sound_event': 'error',
        },
        'select': {
            'type': 'boolean',
            'default': True,
            'title': 'Select & Confirm',
            'sound_event': 'select',
        },
        'panel_switch': {
            'type': 'boolean',
            'default': True,
            'title': 'Panel Switch',
            'sound_event': 'panel_switch',
        },
        'navigate': {
            'type': 'boolean',
            'default': True,
            'title': 'List Navigate',
            'sound_event': 'navigate',
        },
        'reorder_up': {
            'type': 'boolean',
            'default': True,
            'title': 'Promote / Reorder Up',
            'sound_event': 'reorder_up',
        },
        'reorder_down': {
            'type': 'boolean',
            'default': True,
            'title': 'Demote / Reorder Down',
            'sound_event': 'reorder_down',
        },
        'open_overlay': {
            'type': 'boolean',
            'default': True,
            'title': 'Open Overlay',
            'sound_event': 'open_overlay',
        },
        'close_overlay': {
            'type': 'boolean',
            'default': True,
            'title': 'Close Overlay',
            'sound_event': 'close_overlay',
        },
        'terminal_bell': {
            'type': 'boolean',
            'default': True,
            'title': 'Terminal Bell',
            'sound_event': 'terminal_bell',
        },
    },
}

NOTIFICATIONS_GROUP = {
    'type': 'object',
    'title': 'Notifications',
    'properties': {
        'enabled': {'type': 'boolean', 'default': True, 'title': 'Desktop Notifications'},
        'when': {
            'type': 'string',
            'enum': NOTIFICATIONS_WHEN_CHOICES,
            'default': NOTIFICATIONS_WHEN_UNFOCUSED,
            'title': 'Deliver When',
        },
        'spec_complete': {
            'type': 'boolean',
            'default': True,
            'title': 'Spec Complete',
            'notification_kind': 'spec_complete',
        },
        'plan_complete': {
            'type': 'boolean',
            'default': True,
            'title': 'Plan Complete',
            'notification_kind': 'plan_complete',
        },
        'questions_ready': {
            'type': 'boolean',
            'default': True,
            'title': 'Questions Ready',
            'notification_kind': 'questions_ready',
        },
        'deviation': {
            'type': 'boolean',
            'default': True,
            'title': 'Deviation & Attention',
            'notification_kind': 'deviation',
        },
        'discover_reply': {
            'type': 'boolean',
            'default': True,
            'title': 'Discover Replies',
            'notification_kind': 'discover_reply',
        },
        'error': {
            'type': 'boolean',
            'default': True,
            'title': 'Errors & Halts',
            'notification_kind': 'error',
        },
    },
}

APP_CONTROLS_GROUP = {
    'type': 'object',
    'title': 'Controls',
    'properties': {
        'key_repeat': {'type': 'boolean', 'default': True, 'title': 'Key Repeat'},
        'key_repeat_speed': {
            'type': 'string',
            'enum': KEY_REPEAT_SPEED_CHOICES,
            'default': KEY_REPEAT_SPEED_NORMAL,
            'title': 'Repeat Speed',
        },
        SCROLL_SPEED_NAME: {
            'type': 'string',
            'enum': SCROLL_SPEED_CHOICES,
            'default': SCROLL_SPEED_NORMAL,
            'title': 'Scroll Speed',
        },
    },
}

# registry block: the keybindings contract grouped by category. Every leaf row mirrors a keymap
# command via `command` and carries no chord literal of its own, so defaults resolve through
# `binding_default` from domain.keymap.commands and live values stay owned by keymap.json.
KEYBINDINGS_GROUP = {
    'type': 'object',
    'title': 'Keybindings',
    'properties': {
        category.identifier: {
            'type': 'object',
            'title': category.title,
            'properties': {
                spec.identifier: {'type': 'string', 'title': spec.title, 'command': spec.identifier}
                for spec in COMMANDS.values()
                if spec.category == category.identifier
            },
        }
        for category in CATEGORIES.values()
    },
}

TYPOGRAPHY_GROUP = {
    'type': 'object',
    'title': 'Typography',
    'properties': {
        INTERFACE_FONT_NAME: {
            'type': 'string',
            'enum': FONT_FAMILY_CHOICES,
            'default': DEFAULT_FONT_FAMILY,
            'title': 'Interface Font',
        },
        CODE_FONT_NAME: {
            'type': 'string',
            'enum': FONT_FAMILY_CHOICES,
            'default': DEFAULT_FONT_FAMILY,
            'title': 'Code Font',
        },
        INTERFACE_FONT_SIZE_NAME: {
            'type': 'string',
            'enum': INTERFACE_FONT_SIZE_CHOICES,
            'default': str(DEFAULT_INTERFACE_FONT_SIZE),
            'title': 'Interface Font Size',
        },
        CODE_FONT_SIZE_NAME: {
            'type': 'string',
            'enum': CODE_FONT_SIZE_CHOICES,
            'default': str(DEFAULT_CODE_FONT_SIZE),
            'title': 'Code Font Size',
        },
    },
}

PERFORMANCE_GROUP = {
    'type': 'object',
    'title': 'Performance',
    'properties': {
        FRAME_RATE_NAME: {
            'type': 'string',
            'enum': FRAME_RATE_CHOICES,
            'default': AUTOMATIC_FRAME_RATE,
            'title': 'Frame Rate',
        }
    },
}

EFFECTS_GROUP = {
    'type': 'object',
    'title': 'Effects',
    'properties': {
        TUBE_TV_NAME: {
            'type': 'string',
            'enum': TUBE_TV_CHOICES,
            'default': TUBE_TV_OFF,
            'title': 'Tube TV',
        },
        RAIN_EFFECT_NAME: {
            'type': 'string',
            'enum': RAIN_EFFECT_CHOICES,
            'default': RAIN_EFFECT_OFF,
            'title': 'Rain Effect',
        },
        DESK_MOTHS_NAME: {
            'type': 'string',
            'enum': DESK_MOTHS_CHOICES,
            'default': DESK_MOTHS_OFF,
            'title': 'Desk Moths',
        },
        CAUSTICS_NAME: {
            'type': 'string',
            'enum': CAUSTICS_CHOICES,
            'default': CAUSTICS_OFF,
            'title': 'Water Caustics',
        },
        BLUEPRINT_NAME: {
            'type': 'string',
            'enum': BLUEPRINT_CHOICES,
            'default': BLUEPRINT_OFF,
            'title': 'Blueprint',
        },
        KOI_POND_NAME: {
            'type': 'string',
            'enum': KOI_POND_CHOICES,
            'default': KOI_POND_OFF,
            'title': 'Koi Pond',
        },
        RETRO_NEON_NAME: {
            'type': 'string',
            'enum': RETRO_NEON_CHOICES,
            'default': RETRO_NEON_OFF,
            'title': 'Retro Neon',
        },
        SYNAPSE_NAME: {
            'type': 'string',
            'enum': SYNAPSE_CHOICES,
            'default': SYNAPSE_OFF,
            'title': 'Synapse',
        },
        TERMINAL_CLIMATE_NAME: {
            'type': 'string',
            'enum': TERMINAL_CLIMATE_CHOICES,
            'default': TERMINAL_CLIMATE_OFF,
            'title': 'Terminal Climate',
        },
        DATA_GOBLIN_NAME: {
            'type': 'string',
            'enum': DATA_GOBLIN_CHOICES,
            'default': DATA_GOBLIN_OFF,
            'title': 'Data Goblin',
        },
        AUTUMN_BREEZE_NAME: {
            'type': 'string',
            'enum': AUTUMN_BREEZE_CHOICES,
            'default': AUTUMN_BREEZE_OFF,
            'title': 'Autumn Breeze',
        },
    },
}

TERMINAL_GROUP = {
    'type': 'object',
    'title': 'Terminal',
    'properties': {
        TERMINAL_SHELL_PROFILE_NAME: {
            'type': 'string',
            'enum': TERMINAL_SHELL_PROFILE_CHOICES,
            'default': TERMINAL_SHELL_PROFILE_DEFAULT,
            'title': 'Shell Profile',
        },
        TERMINAL_SCROLLBACK_NAME: {
            'type': 'string',
            'enum': TERMINAL_SCROLLBACK_CHOICES,
            'default': TERMINAL_SCROLLBACK_DEFAULT,
            'title': 'Scrollback Lines',
        },
        TERMINAL_CURSOR_STYLE_NAME: {
            'type': 'string',
            'enum': TERMINAL_CURSOR_STYLE_CHOICES,
            'default': TERMINAL_CURSOR_STYLE_DEFAULT,
            'title': 'Cursor Style',
        },
        TERMINAL_CURSOR_BLINK_NAME: {'type': 'boolean', 'default': True, 'title': 'Cursor Blink'},
        TERMINAL_AUTO_ACTIVATE_VENV_NAME: {
            'type': 'boolean',
            'default': False,
            'title': 'Auto-Activate .venv',
        },
    },
}

INTELLIGENCE_GROUP = {
    'type': 'object',
    'title': 'Intelligence',
    'properties': {
        CHALLENGE_LEVEL_NAME: {
            'type': 'string',
            'enum': CHALLENGE_LEVEL_CHOICES,
            'default': CHALLENGE_LEVEL_BALANCED,
            'title': 'Challenge Level',
        }
    },
}

DEFAULT_SCHEMA = {
    'appearance': APPEARANCE_GROUP,
    'sounds': SOUNDS_GROUP,
    'notifications': NOTIFICATIONS_GROUP,
    'effects': EFFECTS_GROUP,
    'typography': TYPOGRAPHY_GROUP,
    'terminal': TERMINAL_GROUP,
    'performance': PERFORMANCE_GROUP,
    'app_controls': APP_CONTROLS_GROUP,
    'keybindings': KEYBINDINGS_GROUP,
    'intelligence': INTELLIGENCE_GROUP,
}


def binding_default(spec: Mapping[str, object]) -> object:
    if 'default' in spec:
        return spec['default']
    command = spec.get('command')
    if isinstance(command, str):
        linked_command = COMMANDS.get(command)
        if linked_command is not None:
            return display_spelling(CHORD_LIST_SEPARATOR.join(linked_command.default_chords))
    return None


def clamp_ui_scale(value: float) -> float:
    return min(max(value, MINIMUM_UI_SCALE), MAXIMUM_UI_SCALE)


def key_repeat_millis(choice: str) -> tuple[int, int]:
    fallback = KEY_REPEAT_MILLIS_BY_SPEED[KEY_REPEAT_SPEED_NORMAL]
    return KEY_REPEAT_MILLIS_BY_SPEED.get(choice, fallback)


def scroll_speed_multiplier(choice: str) -> float:
    fallback = SCROLL_SPEED_MULTIPLIERS[SCROLL_SPEED_NORMAL]
    return SCROLL_SPEED_MULTIPLIERS.get(choice, fallback)


def parse_scale_choice(choice: str) -> float | None:
    whole, _, fraction = choice.partition('.')
    if not (whole + fraction).isdigit():
        return None
    return float(choice)


def parse_font_size(choice: object, default: int) -> int:
    text = str(choice).strip().lower().removesuffix('px').strip()
    if not text.isdigit():
        return default
    return min(max(int(text), MINIMUM_FONT_SIZE), MAXIMUM_FONT_SIZE)


def clamp_refresh_rate(value: int) -> int:
    return min(max(int(value), MINIMUM_REFRESH_RATE), MAXIMUM_REFRESH_RATE)


def parse_frame_rate_choice(choice: str) -> int | None:
    text = choice.strip().lower().removesuffix('fps').strip()
    if not text.isdigit():
        return None
    return clamp_refresh_rate(int(text))
