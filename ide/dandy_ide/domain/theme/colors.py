from dandy_ide.domain.theme.palette import HEX_DIGITS


def parse_color(value: object) -> tuple[int, int, int] | None:
    if isinstance(value, (tuple, list)) and len(value) == 3:
        channels = tuple(int(channel) for channel in value)
        if all(0 <= channel <= 255 for channel in channels):
            return (channels[0], channels[1], channels[2])
        return None
    if not isinstance(value, str):
        return None
    digits = value.strip().removeprefix('#').lower()
    if len(digits) == 3:
        digits = ''.join(digit * 2 for digit in digits)
    if len(digits) != 6 or not all(digit in HEX_DIGITS for digit in digits):
        return None
    packed = int(digits, 16)
    return (packed >> 16 & 255, packed >> 8 & 255, packed & 255)


def parse_overrides(colors: object) -> dict[str, tuple[int, int, int]]:
    if not isinstance(colors, dict):
        return {}
    overrides: dict[str, tuple[int, int, int]] = {}
    for role, value in colors.items():
        parsed = parse_color(value)
        if parsed is not None:
            overrides[str(role)] = parsed
    return overrides
