import os
from collections.abc import Callable
from functools import lru_cache

from dandy_ide.domain.theme import DARK_MODE, LIGHT_MODE
from dandy_ide.infrastructure.system_theme.environment import theme_override
from dandy_ide.infrastructure.system_theme.gnome import gnome_prefers_dark
from dandy_ide.infrastructure.system_theme.gtk import gtk_theme_preference
from dandy_ide.infrastructure.system_theme.kde import kde_prefers_dark

DESKTOP_ENVIRONMENT_KEY = 'XDG_CURRENT_DESKTOP'
GNOME_FLAVOURED_DESKTOPS = ('gnome', 'cinnamon', 'mate')

ThemeProbe = Callable[[], bool | None]


# verified-live: gsettings is installed on this KDE desktop and answers with the GNOME session
# defaults, so the desktop named in the environment picks which probe is trusted first rather than
# whichever happens to answer first.
def probe_order(environment_values: dict[str, str] | None = None) -> tuple[ThemeProbe, ...]:
    environment_source = os.environ if environment_values is None else environment_values
    desktop = environment_source.get(DESKTOP_ENVIRONMENT_KEY, '').lower()
    gnome_first = any(hint in desktop for hint in GNOME_FLAVOURED_DESKTOPS)
    if gnome_first:
        return (gnome_prefers_dark, kde_prefers_dark)
    return (kde_prefers_dark, gnome_prefers_dark)


@lru_cache(maxsize=1)
def detect_theme_mode() -> str:
    override = theme_override()
    if override is not None:
        return override
    for probe in probe_order():
        prefers_dark = probe()
        if prefers_dark is not None:
            return DARK_MODE if prefers_dark else LIGHT_MODE
    prefers_dark = gtk_theme_preference()
    if prefers_dark is not None:
        return DARK_MODE if prefers_dark else LIGHT_MODE
    return DARK_MODE
