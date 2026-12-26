from dandy_ide.domain.diagram.models import TextMeasurer


def wrap_diagram_text(
    text: str, max_width: float, measure: TextMeasurer
) -> tuple[tuple[str, ...], float, float]:
    if not text:
        _, default_height = measure('Ag')
        return (), 0.0, float(default_height)

    wrapped_lines: list[str] = []
    line_heights: list[int] = []
    widest_line = 0

    for raw_paragraph in text.splitlines():
        paragraph = raw_paragraph.strip()
        if not paragraph:
            continue
        words = paragraph.split()
        current_line = ''
        for word in words:
            candidate = f'{current_line} {word}' if current_line else word
            candidate_width, _candidate_height = measure(candidate)
            if not current_line or candidate_width <= max_width:
                current_line = candidate
            else:
                line_width, line_height = measure(current_line)
                wrapped_lines.append(current_line)
                line_heights.append(line_height)
                widest_line = max(widest_line, line_width)
                current_line = word
        if current_line:
            line_width, line_height = measure(current_line)
            wrapped_lines.append(current_line)
            line_heights.append(line_height)
            widest_line = max(widest_line, line_width)

    if not wrapped_lines:
        _, default_height = measure('Ag')
        return (), 0.0, float(default_height)

    line_gap = 2.0
    total_height = sum(line_heights) + line_gap * max(0, len(line_heights) - 1)
    return tuple(wrapped_lines), float(widest_line), float(total_height)
