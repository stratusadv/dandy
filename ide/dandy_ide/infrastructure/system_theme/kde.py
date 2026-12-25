from dandy_ide.infrastructure.system_theme.desktop_command import command_output

KDE_CONFIG_READERS = ('kreadconfig6', 'kreadconfig5')
KDE_COLOR_GROUP = 'Colors:Window'
KDE_BACKGROUND_KEY = 'BackgroundNormal'
LIGHT_LUMINANCE_THRESHOLD = 128.0
LUMINANCE_WEIGHTS = (0.299, 0.587, 0.114)


def _luminance(colour_channels: str) -> float | None:
    channel_values = [
        int(part) for part in colour_channels.replace(' ', '').split(',') if part.isdigit()
    ]
    if len(channel_values) < 3:
        return None
    red, green, blue = (min(value, 255) for value in channel_values[:3])
    return sum(
        weight * value for weight, value in zip(LUMINANCE_WEIGHTS, (red, green, blue), strict=True)
    )


# verified-live: KDE publishes the palette in kdeglobals, so the window paper (Colors:Window
# BackgroundNormal = 239,240,241 on this Plasma 6 desktop) decides light or dark whatever the
# colour scheme is called, and a 4-channel value simply carries an alpha we can ignore.
def kde_prefers_dark() -> bool | None:
    for reader in KDE_CONFIG_READERS:
        channels = command_output(
            (
                reader,
                '--file',
                'kdeglobals',
                '--group',
                KDE_COLOR_GROUP,
                '--key',
                KDE_BACKGROUND_KEY,
            )
        )
        brightness = _luminance(channels)
        if brightness is not None:
            return brightness < LIGHT_LUMINANCE_THRESHOLD
    return None
