from dandy_ide.domain.explorer.text_selection import (
    TextPosition,
    clamp_text_position,
    word_bounds_in_line,
)
from dandy_ide.domain.explorer.viewer import DocumentViewer
from dandy_ide.domain.text import (
    UiTextPoint,
    UiTextSelection,
    clamp_grapheme_boundary,
    emoji_filename_candidates,
    extract_selected_text,
    iter_grapheme_spans,
    next_grapheme_index,
    previous_grapheme_index,
    split_emoji_runs,
    ui_selection_item_span,
)
from dandy_ide.domain.theme import PALETTES, build_theme
from dandy_ide.presentation.input_routing.text_entry import (
    delete_backward_at_cursor,
    delete_forward_at_cursor,
    move_cursor,
)


def test_ascii_fast_path_and_ui_chrome_symbols_never_become_color_emoji():
    assert split_emoji_runs('plain ascii 0123 #*') == (
        split_emoji_runs('plain ascii 0123 #*')[0],
    )
    assert split_emoji_runs('plain ascii 0123 #*')[0].is_emoji is False

    chrome_text = '↑↓ navigate · ✓ done · × close · • ◦ ▪ bullets · ▶ play · © 2026 ™ ℹ ⚠ 0123 #*'
    segments = split_emoji_runs(chrome_text)
    assert all(not segment.is_emoji for segment in segments)
    assert ''.join(segment.text for segment in segments) == chrome_text


def test_text_vs_emoji_variation_selectors_and_complex_sequences():
    text_heart = '\u2764\ufe0e'
    emoji_heart = '\u2764\ufe0f'
    assert all(not seg.is_emoji for seg in split_emoji_runs(text_heart))

    family = '👨\u200d👩\u200d👧\u200d👦'
    flag = '🇺🇸'
    thumbs_medium = '👍🏽'
    keycap_one = '1\ufe0f\u20e3'
    sample = f'Ship {emoji_heart} {family} {flag} {thumbs_medium} {keycap_one} 🚀!'
    segments = split_emoji_runs(sample)
    emoji_clusters = [seg.text for seg in segments if seg.is_emoji]
    assert emoji_clusters == [emoji_heart, family, flag, thumbs_medium, keycap_one, '🚀']
    assert ''.join(seg.text for seg in segments) == sample

    assert emoji_filename_candidates(emoji_heart)[0] == '2764'
    assert emoji_filename_candidates(keycap_one)[0] == '31-20e3'
    assert emoji_filename_candidates(flag)[0] == '1f1fa-1f1f8'
    assert emoji_filename_candidates(family)[0] == '1f468-200d-1f469-200d-1f467-200d-1f466'


def test_grapheme_navigation_word_bounds_and_editor_deletion():
    family = '👨\u200d👩\u200d👧\u200d👦'
    line = f'hi {family} ok'
    spans = iter_grapheme_spans(line)
    family_start = 3
    family_end = 3 + len(family)
    assert (family_start, family_end) in spans

    assert next_grapheme_index(line, family_start) == family_end
    assert previous_grapheme_index(line, family_end) == family_start
    assert clamp_grapheme_boundary(line, family_start + 2) == family_start
    assert clamp_grapheme_boundary(line, family_start + 2, prefer_right=True) == family_end
    assert clamp_text_position((line,), TextPosition(0, family_start + 2)) == TextPosition(
        0, family_start
    )
    assert word_bounds_in_line(line, family_start + 1) == (family_start, family_end)

    updated_back, new_cursor = delete_backward_at_cursor(line, family_end)
    assert updated_back == 'hi  ok'
    assert new_cursor == family_start

    updated_fwd, fwd_cursor = delete_forward_at_cursor(line, family_start)
    assert updated_fwd == 'hi  ok'
    assert fwd_cursor == family_start

    assert move_cursor(line, family_start, delta=1) == family_end
    assert move_cursor(line, family_end, delta=-1) == family_start

    viewer = DocumentViewer()
    viewer.selected_file = 'sample.txt'
    viewer.set_content(line)
    assert viewer.enter_edit_mode(cursor=TextPosition(0, family_end)) is True
    viewer.edit_move_cursor(delta_col=-1)
    assert viewer.editor.cursor == TextPosition(0, family_start)
    assert viewer.edit_delete_forward() is True
    assert viewer.lines == ('hi  ok',)

    viewer_back = DocumentViewer()
    viewer_back.selected_file = 'sample.txt'
    viewer_back.set_content(line)
    assert viewer_back.enter_edit_mode(cursor=TextPosition(0, family_end)) is True
    assert viewer_back.edit_backspace() is True
    assert viewer_back.lines == ('hi  ok',)


def test_ui_text_selection_ordering_spans_and_cross_item_extraction():
    items = (
        ('msg:0', 'Hello 🚀 world'),
        ('msg:1', 'Middle line'),
        ('msg:2', 'End 👨\u200d👩\u200d👧\u200d👦 here'),
    )
    item_order = {item_id: index for index, (item_id, _text) in enumerate(items)}
    selection = UiTextSelection(
        surface='discover',
        scope_id='chat-1',
        anchor=UiTextPoint('msg:2', 6),
        focus=UiTextPoint('msg:0', 6),
    )
    assert ui_selection_item_span(selection, 'msg:0', len(items[0][1]), item_order) == (6, 13)
    assert ui_selection_item_span(selection, 'msg:1', len(items[1][1]), item_order) == (0, 11)
    assert ui_selection_item_span(selection, 'msg:2', len(items[2][1]), item_order) == (0, 6)

    extracted = extract_selected_text(selection, items)
    assert extracted == '🚀 world\n\nMiddle line\n\nEnd 👨\u200d👩\u200d👧\u200d👦'


def test_text_selection_theme_role_present_and_distinct_in_all_palettes():
    for mode_name, palette in PALETTES.items():
        assert 'text_selection' in palette
        theme = build_theme(mode_name)
        assert theme.text_selection == palette['text_selection']
        assert theme.text_selection != theme.surface
        assert theme.text_selection != theme.panel_header_focused_bg
