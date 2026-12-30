import codecs
from enum import IntEnum
import re
from typing import Protocol

_GROUND_TOKEN_RE = re.compile(r'([\x20-\x7e]+)|\x1b\[([?><=]?)([0-9;]*)([@-~])|(\r\n|\r|\n)')


class _ParserState(IntEnum):
    GROUND = 0
    ESCAPE = 1
    ESCAPE_INTERMEDIATE = 2
    CSI_ENTRY = 3
    CSI_PARAM = 4
    CSI_INTERMEDIATE = 5
    CSI_IGNORE = 6
    OSC_STRING = 7
    OSC_ESCAPE = 8
    DCS_IGNORE = 9
    DCS_ESCAPE = 10


MAX_CSI_PARAMS = 32
MAX_OSC_LENGTH = 8192


class VtHandler(Protocol):
    def print_char(self, character: str) -> None: ...

    def execute_control(self, code_point: int) -> None: ...

    def esc_dispatch(self, intermediates: str, final_char: str) -> None: ...

    def csi_dispatch(
        self,
        private_prefix: str,
        params: list[int],
        subparams: dict[int, list[int]],
        intermediates: str,
        final_char: str,
    ) -> None: ...

    def osc_dispatch(self, command_number: int, payload: str) -> None: ...


class VtParser:
    """Incremental DEC VT500 / xterm byte-stream parser."""

    def __init__(self, handler: VtHandler) -> None:
        self._handler = handler
        self._print_ascii_run = getattr(handler, 'print_ascii_run', None)
        self._decoder = codecs.getincrementaldecoder('utf-8')(errors='replace')
        self._state: _ParserState = _ParserState.GROUND
        self._intermediates: list[str] = []
        self._private_prefix: str = ''
        self._csi_raw_params: list[str] = []
        self._osc_chars: list[str] = []

    def reset(self) -> None:
        self._decoder.reset()
        self._state = _ParserState.GROUND
        self._intermediates.clear()
        self._private_prefix = ''
        self._csi_raw_params.clear()
        self._osc_chars.clear()

    def feed_bytes(self, data: bytes) -> None:
        if not data:
            return
        text = self._decoder.decode(data, final=False)
        if text:
            self.feed_text(text)

    def feed_text(self, text: str) -> None:
        index = 0
        length = len(text)
        ground_state = _ParserState.GROUND
        token_match = _GROUND_TOKEN_RE.match
        print_ascii_run = self._print_ascii_run
        handler = self._handler

        while index < length:
            if self._state == ground_state:
                match = token_match(text, index)
                if match is not None:
                    ascii_chunk = match.group(1)
                    if ascii_chunk is not None:
                        if print_ascii_run is not None:
                            print_ascii_run(ascii_chunk)
                        else:
                            for character in ascii_chunk:
                                handler.print_char(character)
                        index = match.end()
                        continue

                    csi_final = match.group(4)
                    if csi_final is not None:
                        raw_params = match.group(3)
                        if len(raw_params) < 256:
                            params = (
                                [
                                    int(token) if token else 0
                                    for token in raw_params.split(';')[:MAX_CSI_PARAMS]
                                ]
                                if raw_params
                                else []
                            )
                            handler.csi_dispatch(match.group(2), params, {}, '', csi_final)
                            index = match.end()
                            continue
                    else:
                        newline_seq = match.group(5)
                        if newline_seq == '\r\n':
                            handler.execute_control(0x0D)
                            handler.execute_control(0x0A)
                        elif newline_seq == '\r':
                            handler.execute_control(0x0D)
                        else:
                            handler.execute_control(0x0A)
                        index = match.end()
                        continue

            self._step(text[index])
            index += 1

    def _clear_sequence(self) -> None:
        self._intermediates.clear()
        self._private_prefix = ''
        self._csi_raw_params.clear()

    def _step(self, character: str) -> None:
        code_point = ord(character)
        state = self._state

        # Anywhere transitions (CAN, SUB, ESC)
        if code_point in (0x18, 0x1A):
            self._state = _ParserState.GROUND
            self._clear_sequence()
            return
        if code_point == 0x1B:
            if state == _ParserState.OSC_STRING:
                self._state = _ParserState.OSC_ESCAPE
                return
            if state == _ParserState.DCS_IGNORE:
                self._state = _ParserState.DCS_ESCAPE
                return
            self._state = _ParserState.ESCAPE
            self._clear_sequence()
            return

        if state == _ParserState.GROUND:
            self._step_ground(character, code_point)
        elif state == _ParserState.ESCAPE:
            self._step_escape(character, code_point)
        elif state == _ParserState.ESCAPE_INTERMEDIATE:
            self._step_escape_intermediate(character, code_point)
        elif state == _ParserState.CSI_ENTRY:
            self._step_csi_entry(character, code_point)
        elif state == _ParserState.CSI_PARAM:
            self._step_csi_param(character, code_point)
        elif state == _ParserState.CSI_INTERMEDIATE:
            self._step_csi_intermediate(character, code_point)
        elif state == _ParserState.CSI_IGNORE:
            self._step_csi_ignore(code_point)
        elif state == _ParserState.OSC_STRING:
            self._step_osc_string(character, code_point)
        elif state == _ParserState.OSC_ESCAPE:
            self._step_osc_escape(character, code_point)
        elif state == _ParserState.DCS_IGNORE:
            if code_point == 0x9C:
                self._state = _ParserState.GROUND
        elif state == _ParserState.DCS_ESCAPE:
            if character == '\\':
                self._state = _ParserState.GROUND
            else:
                self._state = _ParserState.DCS_IGNORE

    def _step_ground(self, character: str, code_point: int) -> None:
        if code_point < 0x20:
            self._handler.execute_control(code_point)
            return
        if code_point == 0x7F:
            return
        if code_point == 0x9B:
            self._clear_sequence()
            self._state = _ParserState.CSI_ENTRY
            return
        if code_point == 0x9D:
            self._osc_chars.clear()
            self._state = _ParserState.OSC_STRING
            return
        if code_point in (0x90, 0x98, 0x9E, 0x9F):
            self._state = _ParserState.DCS_IGNORE
            return
        self._handler.print_char(character)

    def _step_escape(self, character: str, code_point: int) -> None:
        if code_point < 0x20:
            self._handler.execute_control(code_point)
            return
        if character == '[':
            self._clear_sequence()
            self._state = _ParserState.CSI_ENTRY
            return
        if character == ']':
            self._osc_chars.clear()
            self._state = _ParserState.OSC_STRING
            return
        if character in ('P', 'X', '^', '_'):
            self._state = _ParserState.DCS_IGNORE
            return
        if 0x20 <= code_point <= 0x2F:
            self._intermediates.append(character)
            self._state = _ParserState.ESCAPE_INTERMEDIATE
            return
        if 0x30 <= code_point <= 0x7E:
            self._handler.esc_dispatch('', character)
            self._state = _ParserState.GROUND
            return
        self._state = _ParserState.GROUND

    def _step_escape_intermediate(self, character: str, code_point: int) -> None:
        if code_point < 0x20:
            self._handler.execute_control(code_point)
            return
        if 0x20 <= code_point <= 0x2F:
            if len(self._intermediates) < 4:
                self._intermediates.append(character)
            return
        if 0x30 <= code_point <= 0x7E:
            self._handler.esc_dispatch(''.join(self._intermediates), character)
            self._state = _ParserState.GROUND
            return
        self._state = _ParserState.GROUND

    def _step_csi_entry(self, character: str, code_point: int) -> None:
        if code_point < 0x20:
            self._handler.execute_control(code_point)
            return
        if character in ('?', '>', '=', '<'):
            self._private_prefix = character
            self._state = _ParserState.CSI_PARAM
            return
        if (0x30 <= code_point <= 0x39) or character in (';', ':'):
            self._csi_raw_params.append(character)
            self._state = _ParserState.CSI_PARAM
            return
        if 0x20 <= code_point <= 0x2F:
            self._intermediates.append(character)
            self._state = _ParserState.CSI_INTERMEDIATE
            return
        if 0x40 <= code_point <= 0x7E:
            self._dispatch_csi(character)
            self._state = _ParserState.GROUND
            return
        self._state = _ParserState.CSI_IGNORE

    def _step_csi_param(self, character: str, code_point: int) -> None:
        if code_point < 0x20:
            self._handler.execute_control(code_point)
            return
        if (0x30 <= code_point <= 0x39) or character in (';', ':'):
            if len(self._csi_raw_params) < 256:
                self._csi_raw_params.append(character)
            return
        if 0x20 <= code_point <= 0x2F:
            self._intermediates.append(character)
            self._state = _ParserState.CSI_INTERMEDIATE
            return
        if 0x40 <= code_point <= 0x7E:
            self._dispatch_csi(character)
            self._state = _ParserState.GROUND
            return
        self._state = _ParserState.CSI_IGNORE

    def _step_csi_intermediate(self, character: str, code_point: int) -> None:
        if code_point < 0x20:
            self._handler.execute_control(code_point)
            return
        if 0x20 <= code_point <= 0x2F:
            if len(self._intermediates) < 4:
                self._intermediates.append(character)
            return
        if 0x40 <= code_point <= 0x7E:
            self._dispatch_csi(character)
            self._state = _ParserState.GROUND
            return
        self._state = _ParserState.CSI_IGNORE

    def _step_csi_ignore(self, code_point: int) -> None:
        if code_point < 0x20:
            self._handler.execute_control(code_point)
            return
        if 0x40 <= code_point <= 0x7E:
            self._state = _ParserState.GROUND

    def _step_osc_string(self, character: str, code_point: int) -> None:
        if code_point in (0x07, 0x9C):
            self._dispatch_osc()
            self._state = _ParserState.GROUND
            return
        if len(self._osc_chars) < MAX_OSC_LENGTH:
            self._osc_chars.append(character)

    def _step_osc_escape(self, character: str, code_point: int) -> None:
        if character == '\\':
            self._dispatch_osc()
            self._state = _ParserState.GROUND
            return
        self._osc_chars.clear()
        self._state = _ParserState.ESCAPE
        self._clear_sequence()
        self._step_escape(character, code_point)

    def _dispatch_csi(self, final_char: str) -> None:
        raw = ''.join(self._csi_raw_params)
        params: list[int] = []
        subparams: dict[int, list[int]] = {}
        if raw:
            for index, token in enumerate(raw.split(';')[:MAX_CSI_PARAMS]):
                if ':' in token:
                    parts = token.split(':')
                    primary = int(parts[0]) if parts[0].isdigit() else 0
                    params.append(primary)
                    subparams[index] = [int(part) if part.isdigit() else 0 for part in parts[1:]]
                else:
                    params.append(int(token) if token.isdigit() else 0)
        self._handler.csi_dispatch(
            self._private_prefix, params, subparams, ''.join(self._intermediates), final_char
        )

    def _dispatch_osc(self) -> None:
        raw = ''.join(self._osc_chars)
        self._osc_chars.clear()
        if not raw:
            return
        separator_index = raw.find(';')
        if separator_index < 0:
            return
        command_text = raw[:separator_index]
        if not command_text.isdigit():
            return
        self._handler.osc_dispatch(int(command_text), raw[separator_index + 1 :])
