import os

GTK_THEME_ENVIRONMENT_KEY = 'GTK_THEME'


def gtk_theme_preference(environment_values: dict[str, str] | None = None) -> bool | None:
    environment_source = os.environ if environment_values is None else environment_values
    theme = environment_source.get(GTK_THEME_ENVIRONMENT_KEY, '').lower()
    if 'dark' in theme:
        return True
    if 'light' in theme:
        return False
    return None
