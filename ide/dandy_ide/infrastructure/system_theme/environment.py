import os

from dandy_ide.domain.theme import DARK_MODE, LIGHT_MODE

THEME_ENVIRONMENT_KEY = 'DANDY_THEME'


def theme_override(environment_values: dict[str, str] | None = None) -> str | None:
    environment_source = os.environ if environment_values is None else environment_values
    candidate = environment_source.get(THEME_ENVIRONMENT_KEY, '').strip().lower()
    return candidate if candidate in (DARK_MODE, LIGHT_MODE) else None
