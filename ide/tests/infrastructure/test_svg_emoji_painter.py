import pygame

from dandy_ide.domain.markdown import parse_markdown
from dandy_ide.infrastructure.emoji import SvgEmojiLibrary
from dandy_ide.infrastructure.fonts import load_font
from dandy_ide.infrastructure.workspace_renderer.markdown.measure import measure_markdown
from dandy_ide.infrastructure.workspace_renderer.widgets import Painter


def _make_painter(family: str = 'Iosevka Mono') -> Painter:
    pygame.font.init()
    surface = pygame.Surface((800, 400))
    return Painter(
        surface,
        load_font(15, family=family),
        load_font(13, family=family),
        hint_font=load_font(11, family=family),
        small_bold_font=load_font(13, bold=True, family=family),
        small_italic_font=load_font(13, italic=True, family=family),
        code_font=load_font(13),
    )


def test_svg_emoji_library_resolves_and_rasterizes_sequences():
    pygame.init()
    try:
        library = SvgEmojiLibrary()
        samples = [
            '🚀',
            '❤️',
            '👨\u200d👩\u200d👧\u200d👦',
            '🇺🇸',
            '👍🏽',
            '1\ufe0f\u20e3',
            '🏴\U000e0067\U000e0062\U000e0073\U000e0063\U000e0074\U000e007f',
        ]
        for cluster in samples:
            assert library.has_emoji(cluster), f'Missing bundled SVG for {cluster!r}'
            rendered = library.surface(cluster, 18)
            assert rendered is not None
            assert rendered.get_size() == (18, 18)
            bbox = rendered.get_bounding_rect(min_alpha=1)
            assert bbox.width > 0 and bbox.height > 0
        library.clear_cache()
        library.close()
    finally:
        pygame.quit()


def test_painter_measure_matches_rendered_glyph_width_for_mixed_emoji():
    pygame.init()
    try:
        for family in ('Iosevka Mono', 'Inter'):
            painter = _make_painter(family=family)
            for sample in (
                'Done 🚀!',
                '❤️ family 👨\u200d👩\u200d👧\u200d👦 flag 🇺🇸 ok',
                '👍🏽 1\ufe0f\u20e3 ✨',
                '↑↓ navigate · ✓ ok · 🚀',
            ):
                surf = painter.glyphs(painter.small_font, sample, (230, 230, 235))
                measured = painter._measure_text(painter.small_font, sample)
                assert surf.get_width() == measured
    finally:
        pygame.quit()


def test_painter_fit_and_wrap_never_split_multi_codepoint_emoji():
    pygame.init()
    try:
        painter = _make_painter()
        family = '👨\u200d👩\u200d👧\u200d👦'
        sample = f'abc {family} def {family} ghi'
        for width in range(24, 180, 9):
            fitted = painter._fit_text(painter.small_font, sample, width)
            stripped = fitted[:-3] if fitted.endswith('...') else fitted
            assert '\u200d' not in stripped or family in stripped

            wrapped = painter._wrap(sample, width, painter.small_font)
            for line in wrapped:
                assert '\u200d' not in line or family in line

            spanned = painter._wrap_with_spans(
                f'{family}{family}{family}', width, painter.small_font
            )
            for seg_text, _start, _end in spanned:
                if seg_text:
                    assert seg_text.replace(family, '') == ''
    finally:
        pygame.quit()


def test_measured_markdown_plain_text_preserves_soft_wrap_spaces_and_tables():
    pygame.init()
    try:
        painter = _make_painter()
        md_text = (
            'Hello 🚀 world this paragraph wraps cleanly across multiple visual lines.\n\n'
            '| Col A | Col B |\n'
            '| --- | --- |\n'
            '| ✅ ok | 🇺🇸 us |\n\n'
            '```python\n'
            'x = "🚀"\n'
            'y = 2\n'
            '```'
        )
        measured = measure_markdown(painter, parse_markdown(md_text), 160)
        assert 'Hello 🚀 world this paragraph wraps cleanly across multiple visual lines.' in (
            measured.plain_text
        )
        assert 'Col A\tCol B' in measured.plain_text
        assert '✅ ok\t🇺🇸 us' in measured.plain_text
        assert 'x = "🚀"\ny = 2' in measured.plain_text

        long_url = 'https://example.com/very/long/path/without/any/spaces/segment1234567890'
        wrapped_url = measure_markdown(painter, parse_markdown(long_url), 140)
        assert wrapped_url.plain_text == long_url
    finally:
        pygame.quit()
