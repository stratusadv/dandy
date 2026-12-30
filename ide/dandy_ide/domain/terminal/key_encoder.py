from dandy_ide.domain.terminal.screen import MouseTrackingMode, TerminalModes

_ARROW_CODES: dict[str, str] = {
    'up': 'A',
    'down': 'B',
    'right': 'C',
    'left': 'D',
    'home': 'H',
    'end': 'F',
}

_TILDE_CODES: dict[str, int] = {
    'insert': 2,
    'delete': 3,
    'pageup': 5,
    'pagedown': 6,
    'f5': 15,
    'f6': 17,
    'f7': 18,
    'f8': 19,
    'f9': 20,
    'f10': 21,
    'f11': 23,
    'f12': 24,
}

_SS3_FUNCTION_CODES: dict[str, str] = {'f1': 'P', 'f2': 'Q', 'f3': 'R', 'f4': 'S'}

_CTRL_SPECIAL_MAP: dict[str, int] = {
    'space': 0x00,
    '2': 0x00,
    '@': 0x00,
    '[': 0x1B,
    '3': 0x1B,
    '\\': 0x1C,
    '4': 0x1C,
    ']': 0x1D,
    '5': 0x1D,
    '^': 0x1E,
    '6': 0x1E,
    '_': 0x1F,
    '7': 0x1F,
    '/': 0x1F,
    '-': 0x1F,
    '8': 0x7F,
}


def _xterm_modifier_code(*, shift: bool, alt: bool, control: bool) -> int:
    value = 1
    if shift:
        value += 1
    if alt:
        value += 2
    if control:
        value += 4
    return value


def encode_key_input(
    key_name: str,
    *,
    text: str = '',
    control: bool = False,
    alt: bool = False,
    shift: bool = False,
    modes: TerminalModes | None = None,
) -> bytes:
    """Encode a canonical key press + modifiers into xterm / VT byte sequences."""
    resolved_modes = modes if modes is not None else TerminalModes()
    mod_code = _xterm_modifier_code(shift=shift, alt=alt, control=control)

    if key_name in ('return', 'kp_enter'):
        prefix = b'\x1b' if alt else b''
        return prefix + (b'\r\n' if resolved_modes.linefeed_newline else b'\r')

    if key_name == 'escape':
        return b'\x1b'

    if key_name == 'backspace':
        if control:
            return b'\x1b\x08' if alt else b'\x08'
        return b'\x1b\x7f' if alt else b'\x7f'

    if key_name == 'tab':
        if shift:
            return b'\x1b[Z'
        return b'\x1b\t' if alt else b'\t'

    if key_name in _ARROW_CODES:
        letter = _ARROW_CODES[key_name]
        if mod_code > 1:
            return f'\x1b[1;{mod_code}{letter}'.encode('ascii')
        if resolved_modes.application_cursor_keys and key_name in ('up', 'down', 'left', 'right'):
            return f'\x1bO{letter}'.encode('ascii')
        return f'\x1b[{letter}'.encode('ascii')

    if key_name in _SS3_FUNCTION_CODES:
        letter = _SS3_FUNCTION_CODES[key_name]
        if mod_code > 1:
            return f'\x1b[1;{mod_code}{letter}'.encode('ascii')
        return f'\x1bO{letter}'.encode('ascii')

    if key_name in _TILDE_CODES:
        code = _TILDE_CODES[key_name]
        if mod_code > 1:
            return f'\x1b[{code};{mod_code}~'.encode('ascii')
        return f'\x1b[{code}~'.encode('ascii')

    if control:
        ctrl_byte = _encode_control_character(key_name, text)
        if ctrl_byte is not None:
            return (b'\x1b' + ctrl_byte) if alt else ctrl_byte

    if text and text.isprintable():
        encoded = text.encode('utf-8')
        return (b'\x1b' + encoded) if alt else encoded

    if alt and len(key_name) == 1 and key_name.isprintable():
        return b'\x1b' + key_name.encode('utf-8')

    return b''


def _encode_control_character(key_name: str, text: str) -> bytes | None:
    if len(key_name) == 1 and 'a' <= key_name <= 'z':
        return bytes([ord(key_name) - ord('a') + 1])
    if key_name in _CTRL_SPECIAL_MAP:
        return bytes([_CTRL_SPECIAL_MAP[key_name]])
    if text and len(text) == 1:
        lowered = text.lower()
        if 'a' <= lowered <= 'z':
            return bytes([ord(lowered) - ord('a') + 1])
        if lowered in _CTRL_SPECIAL_MAP:
            return bytes([_CTRL_SPECIAL_MAP[lowered]])
    return None


def encode_paste(text: str, *, bracketed: bool = False) -> bytes:
    if not text:
        return b''
    normalized = text.replace('\r\n', '\r').replace('\n', '\r')
    payload = normalized.encode('utf-8')
    if bracketed:
        return b'\x1b[200~' + payload + b'\x1b[201~'
    return payload


def encode_mouse_event(
    *,
    button: int,
    column: int,
    row: int,
    event_kind: str,
    modes: TerminalModes,
    shift: bool = False,
    alt: bool = False,
    control: bool = False,
) -> bytes:
    """Encode mouse press/release/motion/wheel for X10/normal/SGR mouse-reporting modes."""
    if modes.mouse_mode == MouseTrackingMode.OFF:
        return b''
    if event_kind == 'motion' and modes.mouse_mode not in (
        MouseTrackingMode.BUTTON_EVENT,
        MouseTrackingMode.ANY_EVENT,
    ):
        return b''
    if event_kind == 'release' and modes.mouse_mode == MouseTrackingMode.X10:
        return b''

    col_1 = max(1, column + 1)
    row_1 = max(1, row + 1)

    if event_kind == 'wheel_up':
        code = 64
    elif event_kind == 'wheel_down':
        code = 65
    else:
        code = max(0, min(2, button))
        if event_kind == 'motion':
            code += 32

    if shift:
        code += 4
    if alt:
        code += 8
    if control:
        code += 16

    if modes.mouse_sgr:
        terminator = 'm' if event_kind == 'release' else 'M'
        return f'\x1b[<{code};{col_1};{row_1}{terminator}'.encode('ascii')

    if event_kind == 'release':
        code = 3 | (code & 0x1C)
    if col_1 > 223 or row_1 > 223:
        return b''
    return bytes([0x1B, ord('['), ord('M'), 32 + code, 32 + col_1, 32 + row_1])
