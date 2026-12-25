import re

from dandy_ide.domain.icons.style import ICON_VIEWBOX_SIZE, OUTLINE_STROKE, TIERS

_SVG_ROOT_PATTERN = re.compile(r'<svg\b[^>]*>', re.IGNORECASE)
_VIEWBOX_ATTRIBUTE_PATTERN = re.compile(r"""viewBox\s*=\s*(["'])([^"']*)\1""", re.IGNORECASE)
_STROKE_WIDTH_ATTRIBUTE_PATTERN = re.compile(
    r"""stroke-width\s*=\s*(["'])[^"']*\1""", re.IGNORECASE
)
_STROKE_LINECAP_ATTRIBUTE_PATTERN = re.compile(
    r"""stroke-linecap\s*=\s*(["'])[^"']*\1""", re.IGNORECASE
)
_STROKE_LINEJOIN_ATTRIBUTE_PATTERN = re.compile(
    r"""stroke-linejoin\s*=\s*(["'])[^"']*\1""", re.IGNORECASE
)


def normalize_root_tag(
    svg_text: str, foreign_viewbox_size: float | None, declared_tier: str
) -> str:
    root_match = _SVG_ROOT_PATTERN.search(svg_text)
    if root_match is None:
        return svg_text
    root_tag = root_match.group(0)
    parsed_viewbox_size: float | None = None
    viewbox_match = _VIEWBOX_ATTRIBUTE_PATTERN.search(root_tag)
    if viewbox_match is None:
        root_tag = _append_root_attribute(
            root_tag, f'viewBox="0 0 {ICON_VIEWBOX_SIZE} {ICON_VIEWBOX_SIZE}"'
        )
    else:
        parsed_viewbox_size = _viewbox_size(viewbox_match.group(2))
    if _STROKE_LINECAP_ATTRIBUTE_PATTERN.search(root_tag) is None:
        root_tag = _append_root_attribute(root_tag, 'stroke-linecap="round"')
    if _STROKE_LINEJOIN_ATTRIBUTE_PATTERN.search(root_tag) is None:
        root_tag = _append_root_attribute(root_tag, 'stroke-linejoin="round"')
    viewbox_size = foreign_viewbox_size if foreign_viewbox_size is not None else parsed_viewbox_size
    stroke_width = TIERS.get(declared_tier, OUTLINE_STROKE)
    if (
        viewbox_size is not None
        and viewbox_size > 0
        and abs(viewbox_size - ICON_VIEWBOX_SIZE) > 1e-9
    ):
        stroke_width = stroke_width * (ICON_VIEWBOX_SIZE / viewbox_size)
    stroke_width_attribute = f'stroke-width="{_format_number(stroke_width)}"'
    stroke_width_match = _STROKE_WIDTH_ATTRIBUTE_PATTERN.search(root_tag)
    if stroke_width_match is None:
        root_tag = _append_root_attribute(root_tag, stroke_width_attribute)
    else:
        root_tag = (
            root_tag[: stroke_width_match.start()]
            + stroke_width_attribute
            + root_tag[stroke_width_match.end() :]
        )
    return svg_text[: root_match.start()] + root_tag + svg_text[root_match.end() :]


def _append_root_attribute(root_tag: str, attribute: str) -> str:
    if root_tag.endswith('/>'):
        return f'{root_tag[:-2].rstrip()} {attribute}/>'
    return f'{root_tag[:-1]} {attribute}>'


def _viewbox_size(viewbox_spec: str) -> float | None:
    try:
        numbers = [float(part) for part in re.split(r'[\s,]+', viewbox_spec.strip()) if part]
    except ValueError:
        return None
    if len(numbers) < 4:
        return None
    largest_dimension = max(numbers[2], numbers[3])
    return largest_dimension if largest_dimension > 0 else None


def _format_number(value: float) -> str:
    text = f'{value:.4f}'.rstrip('0').rstrip('.')
    return text or '0'
