from dandy_ide.infrastructure.system_theme.desktop_command import command_output

GNOME_SETTINGS_SCHEMA = 'org.gnome.desktop.interface'
GNOME_COLOR_SCHEME_KEY = 'color-scheme'
GNOME_THEME_KEY = 'gtk-theme'


# verified-live: GNOME answers for the freedesktop colour scheme ('prefer-light'/'prefer-dark') and
# only falls back to the theme name for older releases that predate the colour-scheme key.
def gnome_prefers_dark() -> bool | None:
    scheme = command_output(('gsettings', 'get', GNOME_SETTINGS_SCHEMA, GNOME_COLOR_SCHEME_KEY))
    if scheme:
        return 'dark' in scheme.lower()
    theme = command_output(('gsettings', 'get', GNOME_SETTINGS_SCHEMA, GNOME_THEME_KEY))
    if theme:
        return 'dark' in theme.lower()
    return None
