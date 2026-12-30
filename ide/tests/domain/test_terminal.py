from pathlib import Path

from dandy_ide.domain.explorer.text_selection import TextPosition, TextSelection
from dandy_ide.domain.terminal import (
    ColorKind,
    CursorStyle,
    MouseTrackingMode,
    TerminalModes,
    TerminalPane,
    TerminalScreen,
    TerminalTab,
    VtParser,
    encode_key_input,
    encode_mouse_event,
    encode_paste,
    find_links_in_row,
    find_terminal_matches,
    link_at_column,
)


def _feed(screen: TerminalScreen, text: str) -> None:
    parser = VtParser(screen)
    parser.feed_bytes(text.encode('utf-8'))


def test_basic_printing_and_sgr_colors() -> None:
    screen = TerminalScreen(columns=40, rows=5)
    _feed(
        screen,
        '\x1b[1;32mOK\x1b[0m \x1b[38;5;208m256\x1b[0m '
        '\x1b[38;2;10;20;30mRGB\x1b[0m \x1b[38:2::40:50:60mCOL\x1b[0m',
    )
    row = screen.row_at_absolute(0)
    assert row is not None
    assert row.plain_text() == 'OK 256 RGB COL'
    assert row.cells[0].style.bold is True
    assert row.cells[0].style.foreground.kind == ColorKind.ANSI_16
    assert row.cells[0].style.foreground.index == 2
    assert row.cells[3].style.foreground.kind == ColorKind.ANSI_256
    assert row.cells[3].style.foreground.index == 208
    assert row.cells[7].style.foreground.kind == ColorKind.RGB
    assert (
        row.cells[7].style.foreground.red,
        row.cells[7].style.foreground.green,
        row.cells[7].style.foreground.blue,
    ) == (10, 20, 30)
    assert row.cells[11].style.foreground.kind == ColorKind.RGB
    assert (
        row.cells[11].style.foreground.red,
        row.cells[11].style.foreground.green,
        row.cells[11].style.foreground.blue,
    ) == (40, 50, 60)


def test_sgr_attributes_and_resets() -> None:
    screen = TerminalScreen(columns=40, rows=3)
    _feed(screen, '\x1b[1;2;3;4;7;8;9mA\x1b[22;23;24;27;28;29mB')
    row = screen.row_at_absolute(0)
    assert row is not None
    style_a = row.cells[0].style
    assert style_a.bold and style_a.dim and style_a.italic and style_a.underline
    assert style_a.inverse and style_a.hidden and style_a.strikethrough
    style_b = row.cells[1].style
    assert not any(
        (
            style_b.bold,
            style_b.dim,
            style_b.italic,
            style_b.underline,
            style_b.inverse,
            style_b.hidden,
            style_b.strikethrough,
        )
    )


def test_chunked_utf8_and_split_escape_sequences_one_byte_at_a_time() -> None:
    screen = TerminalScreen(columns=40, rows=4)
    parser = VtParser(screen)
    payload = '\x1b]0;héllo🚀\x07\x1b[38;2;100;150;200m日本語 café\x1b[0m'.encode('utf-8')
    for idx in range(len(payload)):
        parser.feed_bytes(payload[idx : idx + 1])
    assert screen.title == 'héllo🚀'
    row = screen.row_at_absolute(0)
    assert row is not None
    assert row.plain_text() == '日本語 café'
    # Wide CJK characters occupy 2 cells (width=2 followed by continuation width=0)
    assert row.cells[0].character == '日'
    assert row.cells[0].width == 2
    assert row.cells[1].width == 0
    assert row.cells[2].character == '本'
    assert row.cells[2].width == 2


def test_wide_char_wrap_at_last_column_and_overwrite() -> None:
    screen = TerminalScreen(columns=5, rows=3)
    _feed(screen, 'abcd中')
    row0 = screen.row_at_absolute(0)
    row1 = screen.row_at_absolute(1)
    assert row0 is not None and row1 is not None
    assert row0.plain_text() == 'abcd'
    assert row0.wrapped is True
    assert row1.plain_text() == '中'

    # Overwriting right half of a wide char clears both halves cleanly
    _feed(screen, '\x1b[2;2HX')
    assert row1.cells[0].character == ' '
    assert row1.cells[0].width == 1
    assert row1.cells[1].character == 'X'


def test_dec_special_graphics_box_drawing() -> None:
    screen = TerminalScreen(columns=20, rows=3)
    _feed(screen, '\x1b(0lqqk\x1b(B')
    row = screen.row_at_absolute(0)
    assert row is not None
    assert row.plain_text() == '┌──┐'


def test_line_editing_erase_insert_delete_and_save_restore_cursor() -> None:
    screen = TerminalScreen(columns=12, rows=4)
    _feed(screen, 'abcdef\x1b[1;3H\x1b[2@XY')
    assert screen.row_at_absolute(0).plain_text() == 'abXYcdef'

    # Delete 2 chars at col 3 (1-based) -> removes XY
    _feed(screen, '\x1b[1;3H\x1b[2P')
    assert screen.row_at_absolute(0).plain_text() == 'abcdef'

    # Erase to end of line from col 4 -> keeps 'abc'
    _feed(screen, '\x1b[1;4H\x1b[0K')
    assert screen.row_at_absolute(0).plain_text() == 'abc'

    # Erase 2 chars at col 1 without shifting
    _feed(screen, '\x1b[1;1H\x1b[2X')
    assert screen.row_at_absolute(0).plain_text() == '  c'

    # DECSC / DECRC save & restore cursor + style
    _feed(screen, '\x1b[2;5H\x1b[31m\x1b7\x1b[1;1H\x1b[0mZ\x1b8R')
    assert screen.row_at_absolute(1).cells[4].character == 'R'
    assert screen.row_at_absolute(1).cells[4].style.foreground.index == 1


def test_insert_delete_lines_scroll_up_down_and_reverse_index() -> None:
    screen = TerminalScreen(columns=10, rows=4)
    _feed(screen, 'L0\r\nL1\r\nL2\r\nL3')
    # Insert 1 blank line at row 2 (1-based)
    _feed(screen, '\x1b[2;1H\x1b[1L')
    assert [screen.row_at_absolute(i).plain_text() for i in range(4)] == ['L0', '', 'L1', 'L2']
    # Delete 1 line at row 2
    _feed(screen, '\x1b[2;1H\x1b[1M')
    assert [screen.row_at_absolute(i).plain_text() for i in range(4)] == ['L0', 'L1', 'L2', '']
    # Reverse index at top row scrolls down
    _feed(screen, '\x1b[1;1H\x1bMTOP')
    assert screen.row_at_absolute(0).plain_text() == 'TOP'
    assert screen.row_at_absolute(1).plain_text() == 'L0'


def test_scrollback_ring_eviction_and_alternate_screen_roundtrip() -> None:
    screen = TerminalScreen(columns=20, rows=3, max_scrollback=200)
    for idx in range(250):
        _feed(screen, f'line-{idx}\r\n')
    assert screen.scrollback_count == 200
    lines = screen.plain_text_lines()
    assert 'line-0' not in lines
    assert 'line-249' in lines

    # Enter alternate screen (?1049h) like vim/htop
    primary_before = list(lines)
    _feed(screen, '\x1b[?1049h\x1b[2J\x1b[HALT SCREEN')
    assert screen.modes.alternate_screen is True
    assert screen.scrollback_count == 0
    assert screen.row_at_absolute(0).plain_text() == 'ALT SCREEN'

    # Exit alternate screen (?1049l) restores primary buffer and scrollback
    _feed(screen, '\x1b[?1049l')
    assert screen.modes.alternate_screen is False
    assert screen.plain_text_lines() == primary_before


def test_osc_title_cwd_and_hyperlinks() -> None:
    screen = TerminalScreen(columns=60, rows=4)
    _feed(
        screen,
        '\x1b]0;pytest runner\x07'
        '\x1b]7;file://localhost/tmp/my%20repo\x1b\\'
        '\x1b]8;;https://example.com\x07docs\x1b]8;;\x07',
    )
    assert screen.title == 'pytest runner'
    assert screen.cwd == '/tmp/my repo'
    row = screen.row_at_absolute(0)
    assert row is not None
    assert row.cells[0].style.hyperlink == 'https://example.com'
    assert row.cells[4].style.hyperlink == ''


def test_cursor_styles_dsr_da_sync_output_and_origin_mode() -> None:
    screen = TerminalScreen(columns=40, rows=10)
    _feed(
        screen,
        '\x1b[?1h\x1b[?2004h\x1b[?2026h\x1b[?1000h\x1b[?1006h'
        '\x1b[5 q\x1b[3;7H\x1b[6n\x1b[5n\x1b[c\x1b[>c',
    )
    assert screen.modes.application_cursor_keys is True
    assert screen.modes.bracketed_paste is True
    assert screen.modes.synchronized_output is True
    assert screen.modes.mouse_mode == MouseTrackingMode.NORMAL
    assert screen.modes.mouse_sgr is True
    assert screen.modes.cursor_style == CursorStyle.BAR
    assert screen.drain_responses() == [
        b'\x1b[3;7R',
        b'\x1b[0n',
        b'\x1b[?1;2c',
        b'\x1b[>0;10;1c',
    ]

    # DECOM origin mode coordinates relative to scroll region [3..7] (1-based)
    _feed(screen, '\x1b[3;7r\x1b[?6h\x1b[1;1H\x1b[6n\x1b[?2026l')
    assert screen.cursor_row == 2
    assert screen.cursor_column == 0
    assert screen.modes.synchronized_output is False
    assert screen.drain_responses() == [b'\x1b[1;1R']


def test_scroll_region_decstbm_and_resize() -> None:
    screen = TerminalScreen(columns=20, rows=5)
    _feed(screen, 'top\r\na\r\nb\r\nc\r\nbottom')
    _feed(screen, '\x1b[2;4r\x1b[4;1H\r\nd')
    assert screen.row_at_absolute(0).plain_text() == 'top'
    assert screen.row_at_absolute(4).plain_text() == 'bottom'
    assert screen.resize(30, 8) is True
    assert screen.columns == 30
    assert screen.rows == 8
    assert screen.resize(30, 8) is False


def test_key_and_mouse_encoding_matrix() -> None:
    modes = TerminalModes(
        application_cursor_keys=True,
        mouse_mode=MouseTrackingMode.BUTTON_EVENT,
        mouse_sgr=True,
    )
    assert encode_key_input('c', control=True, modes=modes) == b'\x03'
    assert encode_key_input('d', control=True, modes=modes) == b'\x04'
    assert encode_key_input('z', control=True, modes=modes) == b'\x1a'
    assert encode_key_input('[', control=True, modes=modes) == b'\x1b'
    assert encode_key_input('up', modes=modes) == b'\x1bOA'
    assert encode_key_input('up', control=True, modes=modes) == b'\x1b[1;5A'
    assert encode_key_input('right', alt=True, shift=True, modes=modes) == b'\x1b[1;4C'
    assert encode_key_input('f1', modes=modes) == b'\x1bOP'
    assert encode_key_input('f1', control=True, modes=modes) == b'\x1b[1;5P'
    assert encode_key_input('f5', modes=modes) == b'\x1b[15~'
    assert encode_key_input('delete', shift=True, modes=modes) == b'\x1b[3;2~'
    assert encode_key_input('tab', shift=True, modes=modes) == b'\x1b[Z'
    assert encode_key_input('backspace', alt=True, modes=modes) == b'\x1b\x7f'
    assert encode_key_input('b', text='b', alt=True, modes=modes) == b'\x1bb'
    assert encode_key_input('return', modes=modes) == b'\r'
    assert encode_paste('a\r\nb\nc', bracketed=True) == b'\x1b[200~a\rb\rc\x1b[201~'
    assert encode_paste('a\nb', bracketed=False) == b'a\rb'

    # SGR mouse encoding: press, motion, release, wheel + Ctrl modifier (+16)
    assert (
        encode_mouse_event(button=0, column=4, row=2, event_kind='press', modes=modes)
        == b'\x1b[<0;5;3M'
    )
    assert (
        encode_mouse_event(button=0, column=4, row=2, event_kind='motion', modes=modes)
        == b'\x1b[<32;5;3M'
    )
    assert (
        encode_mouse_event(
            button=0, column=4, row=2, event_kind='release', modes=modes, control=True
        )
        == b'\x1b[<16;5;3m'
    )
    assert (
        encode_mouse_event(button=0, column=1, row=1, event_kind='wheel_up', modes=modes)
        == b'\x1b[<64;2;2M'
    )
    # Classic X10/normal encoding when SGR is off
    legacy = TerminalModes(mouse_mode=MouseTrackingMode.NORMAL, mouse_sgr=False)
    assert encode_mouse_event(button=0, column=0, row=0, event_kind='press', modes=legacy) == (
        b'\x1b[M !!'
    )


def test_links_confinement_search_and_pane_word_line_selection(tmp_path: Path) -> None:
    project = tmp_path / 'repo'
    outside = tmp_path / 'secret.py'
    sample = project / 'src' / 'app.py'
    sample.parent.mkdir(parents=True)
    sample.write_text('print("hi")\n', encoding='utf-8')
    outside.write_text('SECRET = 1\n', encoding='utf-8')

    pane = TerminalPane(columns=160, rows=6, cwd=str(project))
    pane.feed_bytes(
        (
            f'Error in src/app.py:42:5 and ../secret.py:1 and {outside}:1\r\n'
            'File "src/app.py", line 9\r\n'
            'See https://dandysoftware.com\r\n'
        ).encode()
    )

    row0 = pane.screen.row_at_absolute(0)
    assert row0 is not None
    links0 = find_links_in_row(row0, project_root=str(project), cwd=str(project))
    # Only the in-project file resolves; paths escaping project_root are rejected
    assert len(links0) == 1
    assert links0[0].target_path == str(sample.resolve())
    assert links0[0].line_number == 42
    assert links0[0].column_number == 5
    assert link_at_column(row0, links0[0].start_column + 2, project_root=str(project)) == links0[0]

    row1 = pane.screen.row_at_absolute(1)
    assert row1 is not None
    links1 = find_links_in_row(row1, project_root=str(project), cwd=str(project))
    assert len(links1) == 1
    assert links1[0].line_number == 9

    matches = find_terminal_matches(pane.screen, 'APP.PY', case_sensitive=False)
    assert len(matches) == 2
    assert find_terminal_matches(pane.screen, 'APP.PY', case_sensitive=True) == []

    # Word & line selection helpers
    pane.select_word_at(0, 1)
    assert pane.selected_text() == 'Error'
    pane.select_line(1)
    assert pane.selected_text() == 'File "src/app.py", line 9'

    extracted = pane.screen.extract_text(TextSelection(TextPosition(0, 0), TextPosition(0, 5)))
    assert extracted == 'Error'


def test_tab_split_ratios_and_pane_selection() -> None:
    p1 = TerminalPane(title='left')
    p2 = TerminalPane(title='right')
    tab = TerminalTab(tab_id='t1', panes=[p1])
    assert tab.add_split_pane(p2) is True
    assert len(tab.panes) == 2
    assert abs(sum(tab.split_ratios) - 1.0) < 1e-6
    tab.adjust_divider(0, 0.35)
    assert abs(tab.split_ratios[0] - 0.35) < 1e-6
    assert abs(tab.split_ratios[1] - 0.65) < 1e-6
    tab.remove_pane(p1.pane_id)
    assert len(tab.panes) == 1
    assert tab.active_pane_id == p2.pane_id


def test_vt_parser_bulk_ascii_and_csi_fast_path_matches_char_by_char() -> None:
    payload = (
        '\x1b[32mPASS\x1b[0m \x1b[1;36mmodule.py\x1b[0m -> ok\r\n'
        '\x1b[?7l0123456789ABCDEFGH\x1b[?7h\r\n'
        '日本語test\r\n'
        '\x1b(0lqqk\x1b(B\r\n'
        '\x1b[4hINSERT\x1b[4l\r\n'
        '\x1b[38;5;208morange\x1b[0m \x1b[38;2;12;34;56mrgb\x1b[0m\r\n'
    )
    fast_screen = TerminalScreen(columns=12, rows=10)
    fast_parser = VtParser(fast_screen)
    fast_parser.feed_text(payload)

    slow_screen = TerminalScreen(columns=12, rows=10)
    slow_parser = VtParser(slow_screen)
    for character in payload:
        slow_parser._step(character)

    assert fast_screen.plain_text_lines() == slow_screen.plain_text_lines()
    assert fast_screen.cursor_row == slow_screen.cursor_row
    assert fast_screen.cursor_column == slow_screen.cursor_column
    for row_index in range(fast_screen.rows):
        fast_row = fast_screen.row_at_absolute(fast_screen.scrollback_count + row_index)
        slow_row = slow_screen.row_at_absolute(slow_screen.scrollback_count + row_index)
        assert fast_row is not None and slow_row is not None
        assert fast_row.cells == slow_row.cells
        assert fast_row.wrapped == slow_row.wrapped
