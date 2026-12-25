DARK_MODE = 'dark'
LIGHT_MODE = 'light'
CYAN_LIGHT_MODE = 'cyan_light'
ONE_DARK_MODE = 'one_dark'
ROSE_PINE_MODE = 'rose_pine'
SYSTEM_MODE = 'system'
DEFAULT_MODE = DARK_MODE
PALETTE_MODES = (DARK_MODE, LIGHT_MODE, CYAN_LIGHT_MODE, ONE_DARK_MODE, ROSE_PINE_MODE)
THEME_DISPLAY_LABELS: dict[str, str] = {
    DARK_MODE: 'dark',
    LIGHT_MODE: 'light',
    CYAN_LIGHT_MODE: 'Cyan Light',
    ONE_DARK_MODE: 'One Dark',
    ROSE_PINE_MODE: 'Rosé Pine',
}


def theme_display_name(mode: str) -> str:
    return THEME_DISPLAY_LABELS.get(mode, mode)


def normalize_mode(mode: object) -> str:
    candidate = (
        str(mode if mode is not None else DEFAULT_MODE)
        .strip()
        .lower()
        .replace('-', '_')
        .replace(' ', '_')
        .replace('é', 'e')
    )
    return candidate if candidate in PALETTE_MODES else DEFAULT_MODE


def resolve_mode(mode: object, detected_mode: object = None) -> str:
    candidate = (
        str(mode if mode is not None else DEFAULT_MODE)
        .strip()
        .lower()
        .replace('-', '_')
        .replace(' ', '_')
        .replace('é', 'e')
    )
    if candidate == SYSTEM_MODE:
        return normalize_mode(detected_mode)
    return normalize_mode(candidate)
