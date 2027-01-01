from collections.abc import Sequence
import hashlib
import math

import pygame

from dandy_ide.domain.diagram import (
    DiagramRect,
    FlowNode,
    LaidOutDiagram,
    LaidOutFlowchart,
    LaidOutSequence,
    ParsedDiagram,
    layout_diagram,
)
from dandy_ide.domain.discover.links import IdeLink
from dandy_ide.domain.highlight import Token
from dandy_ide.infrastructure.workspace_renderer.code_view import (
    code_block_header_height,
    code_gutter_width,
    draw_code_viewport,
    measure_code_block_height,
)
from dandy_ide.infrastructure.workspace_renderer.widgets import Painter

_SUPERSAMPLE = 2
_DIAGRAM_CACHE_LIMIT = 64


def _blend_rgb(
    first: tuple[int, int, int], second: tuple[int, int, int], factor: float
) -> tuple[int, int, int]:
    return (
        round(first[0] + (second[0] - first[0]) * factor),
        round(first[1] + (second[1] - first[1]) * factor),
        round(first[2] + (second[2] - first[2]) * factor),
    )


def diagram_source_key(source: str) -> str:
    return hashlib.sha256(source.encode('utf-8')).hexdigest()[:12]


def diagram_badge_label(diagram: ParsedDiagram) -> str:
    if isinstance(diagram, LaidOutFlowchart):
        return f'Flowchart · {diagram.direction}'
    if hasattr(diagram, 'direction'):
        return f'Flowchart · {diagram.direction}'
    return 'Sequence'


def measure_diagram_block(
    painter: Painter,
    diagram: ParsedDiagram,
    source_lines: tuple[str, ...],
    max_width: int,
    *,
    show_source: bool,
) -> tuple[LaidOutDiagram | None, int, float]:
    if show_source:
        return None, measure_code_block_height(painter, len(source_lines)), 1.0

    diagram_font = painter.small_font

    def _measure_text(text: str) -> tuple[int, int]:
        width = painter._measure_text(diagram_font, text)
        height = diagram_font.get_height()
        return width, height

    laid_out = layout_diagram(diagram, _measure_text)
    available_width = max(120, max_width - 2)
    natural_width = max(1.0, laid_out.width)
    natural_height = max(1.0, laid_out.height)
    fit_scale = min(1.0, available_width / natural_width)
    canvas_height = max(painter.scaled_pixels(64), round(natural_height * fit_scale))
    header_height = code_block_header_height(painter)
    total_height = header_height + canvas_height + 3
    return laid_out, total_height, fit_scale


def _draw_dashed_segment(
    surface: pygame.Surface,
    color: tuple[int, int, int],
    start: tuple[float, float],
    end: tuple[float, float],
    width: int,
    dash_length: float,
    gap_length: float,
) -> None:
    dx = end[0] - start[0]
    dy = end[1] - start[1]
    distance = math.hypot(dx, dy)
    if distance < 1e-3:
        return
    ux = dx / distance
    uy = dy / distance
    position = 0.0
    step = dash_length + gap_length
    while position < distance:
        seg_end = min(distance, position + dash_length)
        p0 = (round(start[0] + ux * position), round(start[1] + uy * position))
        p1 = (round(start[0] + ux * seg_end), round(start[1] + uy * seg_end))
        pygame.draw.line(surface, color, p0, p1, width)
        position += step


def _draw_polyline(
    surface: pygame.Surface,
    color: tuple[int, int, int],
    points: Sequence[tuple[float, float]],
    width: int,
    *,
    dashed: bool = False,
    scale_factor: float = 1.0,
) -> None:
    if len(points) < 2:
        return
    if dashed:
        dash_len = 7.0 * scale_factor
        gap_len = 5.0 * scale_factor
        for index in range(len(points) - 1):
            _draw_dashed_segment(
                surface, color, points[index], points[index + 1], width, dash_len, gap_len
            )
    else:
        rounded = [(round(pt[0]), round(pt[1])) for pt in points]
        pygame.draw.lines(surface, color, False, rounded, width)


def _draw_arrowhead(
    surface: pygame.Surface,
    color: tuple[int, int, int],
    from_point: tuple[float, float],
    tip_point: tuple[float, float],
    size: float,
    *,
    kind: str = 'arrow',
    line_width: int = 2,
) -> None:
    dx = tip_point[0] - from_point[0]
    dy = tip_point[1] - from_point[1]
    length = math.hypot(dx, dy)
    if length < 1e-3:
        return
    ux = dx / length
    uy = dy / length
    px = -uy
    py = ux

    if kind == 'cross':
        half = size * 0.48
        cx = tip_point[0] - ux * half * 0.5
        cy = tip_point[1] - uy * half * 0.5
        pygame.draw.line(
            surface,
            color,
            (round(cx - half), round(cy - half)),
            (round(cx + half), round(cy + half)),
            line_width,
        )
        pygame.draw.line(
            surface,
            color,
            (round(cx - half), round(cy + half)),
            (round(cx + half), round(cy - half)),
            line_width,
        )
        return

    wing_back = size
    wing_half = size * 0.48
    left_wing = (
        tip_point[0] - ux * wing_back + px * wing_half,
        tip_point[1] - uy * wing_back + py * wing_half,
    )
    right_wing = (
        tip_point[0] - ux * wing_back - px * wing_half,
        tip_point[1] - uy * wing_back - py * wing_half,
    )
    if kind == 'open':
        pygame.draw.line(
            surface,
            color,
            (round(left_wing[0]), round(left_wing[1])),
            (round(tip_point[0]), round(tip_point[1])),
            line_width,
        )
        pygame.draw.line(
            surface,
            color,
            (round(right_wing[0]), round(right_wing[1])),
            (round(tip_point[0]), round(tip_point[1])),
            line_width,
        )
        return

    polygon = [
        (round(tip_point[0]), round(tip_point[1])),
        (round(left_wing[0]), round(left_wing[1])),
        (round(right_wing[0]), round(right_wing[1])),
    ]
    pygame.draw.polygon(surface, color, polygon)


def _node_colors(
    painter: Painter, node: FlowNode
) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    theme = painter.theme
    if node.ide_link is not None:
        return (
            _blend_rgb(theme.surface, theme.accent, 0.14),
            _blend_rgb(theme.border_strong, theme.accent, 0.70),
        )
    if node.shape == 'diamond':
        accent = theme.warning
        return _blend_rgb(theme.surface, accent, 0.13), _blend_rgb(
            theme.border_strong, accent, 0.56
        )
    if node.shape == 'stadium':
        accent = theme.color('panel_discover')
        return _blend_rgb(theme.surface, accent, 0.14), _blend_rgb(
            theme.border_strong, accent, 0.58
        )
    if node.shape == 'cylinder':
        accent = theme.color('panel_plan')
        return _blend_rgb(theme.surface, accent, 0.13), _blend_rgb(
            theme.border_strong, accent, 0.56
        )
    if node.shape == 'circle':
        accent = theme.accent
        return _blend_rgb(theme.surface, accent, 0.14), _blend_rgb(
            theme.border_strong, accent, 0.55
        )
    return theme.surface, theme.border_strong


def _draw_flow_shape(
    surface: pygame.Surface,
    rect: pygame.Rect,
    shape: str,
    fill: tuple[int, int, int],
    border: tuple[int, int, int],
    stroke: int,
) -> None:
    if shape == 'diamond':
        points = [
            (rect.centerx, rect.top),
            (rect.right, rect.centery),
            (rect.centerx, rect.bottom),
            (rect.left, rect.centery),
        ]
        pygame.draw.polygon(surface, fill, points)
        pygame.draw.polygon(surface, border, points, width=stroke)
        return

    if shape == 'circle':
        pygame.draw.ellipse(surface, fill, rect)
        pygame.draw.ellipse(surface, border, rect, width=stroke)
        return

    if shape == 'stadium':
        radius = rect.height // 2
        pygame.draw.rect(surface, fill, rect, border_radius=radius)
        pygame.draw.rect(surface, border, rect, width=stroke, border_radius=radius)
        return

    if shape == 'cylinder':
        cap_h = max(8, min(rect.height // 3, 18))
        top_cap = pygame.Rect(rect.left, rect.top, rect.width, cap_h)
        bottom_cap = pygame.Rect(rect.left, rect.bottom - cap_h, rect.width, cap_h)
        body_rect = pygame.Rect(
            rect.left, rect.top + cap_h // 2, rect.width, max(2, rect.height - cap_h)
        )
        pygame.draw.rect(surface, fill, body_rect)
        pygame.draw.ellipse(surface, fill, bottom_cap)
        pygame.draw.ellipse(surface, fill, top_cap)
        pygame.draw.line(
            surface, border, (rect.left, body_rect.top), (rect.left, body_rect.bottom), stroke
        )
        pygame.draw.line(
            surface,
            border,
            (rect.right - 1, body_rect.top),
            (rect.right - 1, body_rect.bottom),
            stroke,
        )
        pygame.draw.arc(surface, border, bottom_cap, math.pi, 2.0 * math.pi, stroke)
        pygame.draw.ellipse(surface, border, top_cap, width=stroke)
        return

    if shape == 'subroutine':
        radius = max(4, stroke * 2)
        pygame.draw.rect(surface, fill, rect, border_radius=radius)
        pygame.draw.rect(surface, border, rect, width=stroke, border_radius=radius)
        inset = max(6, stroke * 4)
        pygame.draw.line(
            surface, border, (rect.left + inset, rect.top), (rect.left + inset, rect.bottom), stroke
        )
        pygame.draw.line(
            surface,
            border,
            (rect.right - inset, rect.top),
            (rect.right - inset, rect.bottom),
            stroke,
        )
        return

    radius = max(6, stroke * 3) if shape == 'rounded' else max(3, stroke * 2)
    pygame.draw.rect(surface, fill, rect, border_radius=radius)
    pygame.draw.rect(surface, border, rect, width=stroke, border_radius=radius)


def _blit_centered_lines(
    surface: pygame.Surface,
    painter: Painter,
    font: pygame.font.Font,
    lines: Sequence[str],
    rect: DiagramRect,
    color: tuple[int, int, int],
    *,
    vertical_offset: float = 0.0,
) -> None:
    if not lines:
        return
    line_height = font.get_height()
    line_gap = 2
    total_h = len(lines) * line_height + line_gap * max(0, len(lines) - 1)
    cursor_y = round(rect.center_y + vertical_offset - total_h * 0.5)
    for line_text in lines:
        glyph = painter.glyphs(font, line_text, color)
        draw_x = round(rect.center_x - glyph.get_width() * 0.5)
        surface.blit(glyph, (draw_x, cursor_y))
        cursor_y += line_height + line_gap


def _draw_actor_icon(
    surface: pygame.Surface, center_x: float, top_y: float, color: tuple[int, int, int], ss: int
) -> None:
    head_radius = round(4.5 * ss)
    head_center = (round(center_x), round(top_y + 5.5 * ss))
    stroke = max(2, round(1.5 * ss))
    pygame.draw.circle(surface, color, head_center, head_radius, width=stroke)
    neck_y = head_center[1] + head_radius
    hip_y = neck_y + round(7.5 * ss)
    arm_y = neck_y + round(3.0 * ss)
    arm_span = round(6.5 * ss)
    leg_span = round(5.5 * ss)
    foot_y = hip_y + round(6.0 * ss)
    cx = round(center_x)
    pygame.draw.line(surface, color, (cx, neck_y), (cx, hip_y), stroke)
    pygame.draw.line(surface, color, (cx - arm_span, arm_y), (cx + arm_span, arm_y), stroke)
    pygame.draw.line(surface, color, (cx, hip_y), (cx - leg_span, foot_y), stroke)
    pygame.draw.line(surface, color, (cx, hip_y), (cx + leg_span, foot_y), stroke)


def _render_flowchart_surface(painter: Painter, laid_out: LaidOutFlowchart) -> pygame.Surface:
    theme = painter.theme
    width = max(1, math.ceil(laid_out.width))
    height = max(1, math.ceil(laid_out.height))
    ss = _SUPERSAMPLE

    vector_surface = pygame.Surface((width * ss, height * ss), pygame.SRCALPHA)
    vector_surface.fill((0, 0, 0, 0))

    sg_fill = _blend_rgb(theme.background, theme.surface, 0.72)
    sg_border = theme.border
    for laid_sg in laid_out.subgraphs:
        sg_rect = pygame.Rect(
            round(laid_sg.rect.x * ss),
            round(laid_sg.rect.y * ss),
            round(laid_sg.rect.width * ss),
            round(laid_sg.rect.height * ss),
        )
        pygame.draw.rect(vector_surface, sg_fill, sg_rect, border_radius=6 * ss)
        pygame.draw.rect(vector_surface, sg_border, sg_rect, width=max(1, ss), border_radius=6 * ss)

    forward_edge_color = _blend_rgb(theme.muted, theme.text, 0.28)
    back_edge_color = _blend_rgb(theme.muted, theme.accent, 0.35)
    thick_edge_color = _blend_rgb(theme.text, theme.accent, 0.45)

    for laid_edge in laid_out.edges:
        edge = laid_edge.edge
        if edge.style == 'thick':
            color = thick_edge_color
            stroke = max(2, round(2.3 * ss))
        elif laid_edge.is_back_edge:
            color = back_edge_color
            stroke = max(2, round(1.4 * ss))
        else:
            color = forward_edge_color
            stroke = max(2, round(1.5 * ss))

        scaled_points = [(pt.x * ss, pt.y * ss) for pt in laid_edge.points]
        dashed = edge.style == 'dashed' or laid_edge.is_back_edge
        _draw_polyline(
            vector_surface, color, scaled_points, stroke, dashed=dashed, scale_factor=float(ss)
        )
        arrow_size = 7.5 * ss
        if len(scaled_points) >= 2 and (edge.has_arrow or edge.bidirectional):
            _draw_arrowhead(vector_surface, color, scaled_points[-2], scaled_points[-1], arrow_size)
        if len(scaled_points) >= 2 and edge.bidirectional:
            _draw_arrowhead(vector_surface, color, scaled_points[1], scaled_points[0], arrow_size)

    for laid_node in laid_out.nodes:
        fill, border = _node_colors(painter, laid_node.node)
        node_rect = pygame.Rect(
            round(laid_node.rect.x * ss),
            round(laid_node.rect.y * ss),
            round(laid_node.rect.width * ss),
            round(laid_node.rect.height * ss),
        )
        _draw_flow_shape(
            vector_surface,
            node_rect,
            laid_node.node.shape,
            fill,
            border,
            stroke=max(2, round(1.4 * ss)),
        )

    pill_fill = theme.background
    pill_border = theme.border
    for laid_edge in laid_out.edges:
        if laid_edge.label_rect is not None:
            lrect = pygame.Rect(
                round(laid_edge.label_rect.x * ss),
                round(laid_edge.label_rect.y * ss),
                round(laid_edge.label_rect.width * ss),
                round(laid_edge.label_rect.height * ss),
            )
            pygame.draw.rect(vector_surface, pill_fill, lrect, border_radius=4 * ss)
            pygame.draw.rect(
                vector_surface, pill_border, lrect, width=max(1, ss), border_radius=4 * ss
            )

    composed = pygame.Surface((width, height), pygame.SRCALPHA)
    composed.fill((*theme.background, 255))
    antialiased = pygame.transform.smoothscale(vector_surface, (width, height))
    composed.blit(antialiased, (0, 0))

    label_font = painter.small_font
    bold_font = painter.small_bold_font
    for laid_sg in laid_out.subgraphs:
        title_glyph = painter.glyphs(bold_font, laid_sg.subgraph.title, theme.muted)
        title_x = round(laid_sg.title_rect.left)
        title_y = round(laid_sg.title_rect.top + 1.0)
        pygame.draw.rect(
            composed,
            sg_fill,
            pygame.Rect(
                title_x - 3, title_y - 1, title_glyph.get_width() + 6, title_glyph.get_height() + 2
            ),
            border_radius=2,
        )
        composed.blit(title_glyph, (title_x, title_y))

    for laid_node in laid_out.nodes:
        text_color = theme.accent if laid_node.node.ide_link is not None else theme.text
        v_offset = 3.0 if laid_node.node.shape == 'cylinder' else 0.0
        _blit_centered_lines(
            composed,
            painter,
            label_font,
            laid_node.label_lines,
            laid_node.rect,
            text_color,
            vertical_offset=v_offset,
        )

    edge_label_color = _blend_rgb(theme.text, theme.muted, 0.30)
    for laid_edge in laid_out.edges:
        if laid_edge.label_rect is not None and laid_edge.label_lines:
            _blit_centered_lines(
                composed,
                painter,
                label_font,
                laid_edge.label_lines,
                laid_edge.label_rect,
                edge_label_color,
            )

    return composed


def _render_sequence_surface(painter: Painter, laid_out: LaidOutSequence) -> pygame.Surface:
    theme = painter.theme
    width = max(1, math.ceil(laid_out.width))
    height = max(1, math.ceil(laid_out.height))
    ss = _SUPERSAMPLE

    vector_surface = pygame.Surface((width * ss, height * ss), pygame.SRCALPHA)
    vector_surface.fill((0, 0, 0, 0))

    block_fill = _blend_rgb(theme.background, theme.surface, 0.65)
    block_border = theme.border_strong
    tag_fill = _blend_rgb(theme.surface, theme.color('panel_discover'), 0.22)
    for laid_block in laid_out.blocks:
        brect = pygame.Rect(
            round(laid_block.rect.x * ss),
            round(laid_block.rect.y * ss),
            round(laid_block.rect.width * ss),
            round(laid_block.rect.height * ss),
        )
        pygame.draw.rect(vector_surface, block_fill, brect, border_radius=5 * ss)
        pygame.draw.rect(
            vector_surface, block_border, brect, width=max(1, ss), border_radius=5 * ss
        )
        hrect = laid_block.header_rect
        chamfer = 6.0 * ss
        pentagon = [
            (round(hrect.left * ss), round(hrect.top * ss)),
            (round(hrect.right * ss), round(hrect.top * ss)),
            (round(hrect.right * ss), round(hrect.bottom * ss - chamfer)),
            (round(hrect.right * ss - chamfer), round(hrect.bottom * ss)),
            (round(hrect.left * ss), round(hrect.bottom * ss)),
        ]
        pygame.draw.polygon(vector_surface, tag_fill, pentagon)
        pygame.draw.polygon(vector_surface, block_border, pentagon, width=max(1, ss))
        for _section_label, divider_y in laid_block.dividers:
            _draw_dashed_segment(
                vector_surface,
                theme.border_strong,
                (laid_block.rect.left * ss, divider_y * ss),
                (laid_block.rect.right * ss, divider_y * ss),
                max(1, ss),
                6.0 * ss,
                4.0 * ss,
            )

    lifeline_color = theme.border_strong
    for lifeline in laid_out.lifelines:
        _draw_dashed_segment(
            vector_surface,
            lifeline_color,
            (lifeline.center_x * ss, lifeline.lifeline_top * ss),
            (lifeline.center_x * ss, lifeline.lifeline_bottom * ss),
            max(1, ss),
            5.0 * ss,
            5.0 * ss,
        )

    act_fill = _blend_rgb(theme.surface, theme.accent, 0.26)
    act_border = _blend_rgb(theme.border_strong, theme.accent, 0.70)
    for activation in laid_out.activations:
        arect = pygame.Rect(
            round(activation.rect.x * ss),
            round(activation.rect.y * ss),
            round(activation.rect.width * ss),
            round(activation.rect.height * ss),
        )
        pygame.draw.rect(vector_surface, act_fill, arect, border_radius=2 * ss)
        pygame.draw.rect(vector_surface, act_border, arect, width=max(1, ss), border_radius=2 * ss)

    actor_color = theme.color('panel_discover')
    for lifeline in laid_out.lifelines:
        box_fill = (
            _blend_rgb(theme.surface, theme.accent, 0.14)
            if lifeline.participant.ide_link is not None
            else theme.surface
        )
        box_border = (
            _blend_rgb(theme.border_strong, theme.accent, 0.70)
            if lifeline.participant.ide_link is not None
            else theme.border_strong
        )
        boxes = [lifeline.header_rect]
        if lifeline.footer_rect is not None:
            boxes.append(lifeline.footer_rect)
        for box in boxes:
            rect_ss = pygame.Rect(
                round(box.x * ss), round(box.y * ss), round(box.width * ss), round(box.height * ss)
            )
            pygame.draw.rect(vector_surface, box_fill, rect_ss, border_radius=5 * ss)
            pygame.draw.rect(
                vector_surface,
                box_border,
                rect_ss,
                width=max(2, round(1.4 * ss)),
                border_radius=5 * ss,
            )
            if lifeline.participant.kind == 'actor':
                _draw_actor_icon(
                    vector_surface, box.center_x * ss, (box.top + 4.0) * ss, actor_color, ss
                )

    msg_solid_color = _blend_rgb(theme.text, theme.muted, 0.18)
    msg_dashed_color = _blend_rgb(theme.muted, theme.accent, 0.42)
    msg_stroke = max(2, round(1.5 * ss))
    arrow_size = 7.5 * ss
    for laid_msg in laid_out.messages:
        color = msg_dashed_color if laid_msg.message.style == 'dashed' else msg_solid_color
        dashed = laid_msg.message.style == 'dashed'
        if laid_msg.is_self:
            sx = laid_msg.start_x * ss
            y0 = laid_msg.y * ss
            y1 = (laid_msg.y + laid_msg.loop_height) * ss
            rx = (laid_msg.start_x + laid_msg.loop_width) * ss
            pts = [(sx, y0), (rx, y0), (rx, y1), (sx, y1)]
            _draw_polyline(
                vector_surface, color, pts, msg_stroke, dashed=dashed, scale_factor=float(ss)
            )
            _draw_arrowhead(
                vector_surface,
                color,
                (rx, y1),
                (sx, y1),
                arrow_size,
                kind=laid_msg.message.arrow,
                line_width=msg_stroke,
            )
        else:
            p0 = (laid_msg.start_x * ss, laid_msg.y * ss)
            p1 = (laid_msg.end_x * ss, laid_msg.y * ss)
            _draw_polyline(
                vector_surface, color, (p0, p1), msg_stroke, dashed=dashed, scale_factor=float(ss)
            )
            _draw_arrowhead(
                vector_surface,
                color,
                p0,
                p1,
                arrow_size,
                kind=laid_msg.message.arrow,
                line_width=msg_stroke,
            )

    note_fill = _blend_rgb(theme.surface, theme.warning, 0.14)
    note_border = _blend_rgb(theme.border_strong, theme.warning, 0.48)
    for laid_note in laid_out.notes:
        nrect = pygame.Rect(
            round(laid_note.rect.x * ss),
            round(laid_note.rect.y * ss),
            round(laid_note.rect.width * ss),
            round(laid_note.rect.height * ss),
        )
        pygame.draw.rect(vector_surface, note_fill, nrect, border_radius=4 * ss)
        pygame.draw.rect(vector_surface, note_border, nrect, width=max(1, ss), border_radius=4 * ss)

    composed = pygame.Surface((width, height), pygame.SRCALPHA)
    composed.fill((*theme.background, 255))
    antialiased = pygame.transform.smoothscale(vector_surface, (width, height))
    composed.blit(antialiased, (0, 0))

    label_font = painter.small_font
    bold_font = painter.small_bold_font
    for laid_block in laid_out.blocks:
        tag_glyph = painter.glyphs(bold_font, laid_block.block.kind, theme.color('panel_discover'))
        composed.blit(
            tag_glyph,
            (
                round(laid_block.header_rect.left + 7.0),
                round(laid_block.header_rect.center_y - tag_glyph.get_height() * 0.5),
            ),
        )
        if laid_block.block.label:
            lbl_glyph = painter.glyphs(label_font, f'[{laid_block.block.label}]', theme.muted)
            lbl_x = round(laid_block.header_rect.right + 8.0)
            lbl_y = round(laid_block.header_rect.center_y - lbl_glyph.get_height() * 0.5)
            pygame.draw.rect(
                composed,
                block_fill,
                pygame.Rect(
                    lbl_x - 3, lbl_y - 1, lbl_glyph.get_width() + 6, lbl_glyph.get_height() + 2
                ),
                border_radius=2,
            )
            composed.blit(lbl_glyph, (lbl_x, lbl_y))
        for section_label, divider_y in laid_block.dividers:
            if section_label:
                sec_glyph = painter.glyphs(label_font, f'[{section_label}]', theme.muted)
                sec_x = round(laid_block.rect.left + 10.0)
                sec_y = round(divider_y + 4.0)
                pygame.draw.rect(
                    composed,
                    block_fill,
                    pygame.Rect(
                        sec_x - 3, sec_y - 1, sec_glyph.get_width() + 6, sec_glyph.get_height() + 2
                    ),
                    border_radius=2,
                )
                composed.blit(sec_glyph, (sec_x, sec_y))

    for lifeline in laid_out.lifelines:
        text_color = theme.accent if lifeline.participant.ide_link is not None else theme.text
        v_offset = 12.0 if lifeline.participant.kind == 'actor' else 0.0
        _blit_centered_lines(
            composed,
            painter,
            bold_font,
            lifeline.label_lines,
            lifeline.header_rect,
            text_color,
            vertical_offset=v_offset,
        )
        if lifeline.footer_rect is not None:
            _blit_centered_lines(
                composed,
                painter,
                bold_font,
                lifeline.label_lines,
                lifeline.footer_rect,
                text_color,
                vertical_offset=v_offset,
            )

    for laid_msg in laid_out.messages:
        if laid_msg.label_rect is not None and laid_msg.label_lines:
            if laid_msg.is_self:
                cursor_y = round(laid_msg.label_rect.top)
                for line_text in laid_msg.label_lines:
                    glyph = painter.glyphs(label_font, line_text, theme.text)
                    composed.blit(glyph, (round(laid_msg.label_rect.left), cursor_y))
                    cursor_y += label_font.get_height() + 2
            else:
                _blit_centered_lines(
                    composed,
                    painter,
                    label_font,
                    laid_msg.label_lines,
                    laid_msg.label_rect,
                    theme.text,
                )

    for laid_note in laid_out.notes:
        _blit_centered_lines(
            composed, painter, label_font, laid_note.label_lines, laid_note.rect, theme.text
        )

    return composed


def render_diagram_surface(
    painter: Painter, source: str, laid_out: LaidOutDiagram, render_scale: float
) -> pygame.Surface:
    theme = painter.theme
    theme_overrides = tuple(sorted(theme.overrides.items())) if theme.overrides else ()
    cache_key: tuple[object, ...] = (
        diagram_source_key(source),
        round(render_scale, 3),
        theme.mode,
        theme_overrides,
        round(painter.scale, 3),
    )
    cached = painter._diagram_surface_cache.get(cache_key)
    if cached is not None:
        painter._diagram_surface_cache.move_to_end(cache_key)
        return cached

    if isinstance(laid_out, LaidOutFlowchart):
        natural_surface = _render_flowchart_surface(painter, laid_out)
    else:
        natural_surface = _render_sequence_surface(painter, laid_out)

    if abs(render_scale - 1.0) > 0.001:
        target_w = max(1, round(natural_surface.get_width() * render_scale))
        target_h = max(1, round(natural_surface.get_height() * render_scale))
        result = pygame.transform.smoothscale(natural_surface, (target_w, target_h))
    else:
        result = natural_surface

    if len(painter._diagram_surface_cache) >= _DIAGRAM_CACHE_LIMIT:
        painter._diagram_surface_cache.popitem(last=False)
    painter._diagram_surface_cache[cache_key] = result
    return result


def draw_diagram_block(
    painter: Painter,
    rect: pygame.Rect,
    *,
    diagram: ParsedDiagram,
    laid_out: LaidOutDiagram | None,
    fit_scale: float,
    source_lines: tuple[str, ...],
    tokens: tuple[list[Token], ...],
    diagram_key: str,
    show_source: bool,
    copy_scope: str | None = None,
    mouse_pos: tuple[int, int] | None = None,
    clip_rect: pygame.Rect | None = None,
    link_buttons: list[tuple[IdeLink, pygame.Rect]] | None = None,
    diagram_toggle_buttons: list[tuple[str, pygame.Rect]] | None = None,
    diagram_expand_buttons: list[tuple[str, str, pygame.Rect]] | None = None,
) -> None:
    if clip_rect is not None and (rect.bottom < clip_rect.top or rect.top > clip_rect.bottom):
        return

    theme = painter.theme
    radius = painter.scaled_pixels(4)
    header_height = code_block_header_height(painter)
    header_bg = _blend_rgb(theme.surface, theme.border, 0.24)
    source_text = '\n'.join(source_lines)

    pygame.draw.rect(painter.surface, theme.background, rect, border_radius=radius)

    header_rect = pygame.Rect(
        rect.left + 1,
        rect.top + 1,
        max(0, rect.width - 2),
        min(header_height, max(0, rect.height - 2)),
    )
    if header_rect.width > 0 and header_rect.height > 0:
        pygame.draw.rect(
            painter.surface,
            header_bg,
            header_rect,
            border_top_left_radius=max(0, radius - 1),
            border_top_right_radius=max(0, radius - 1),
        )
        pygame.draw.line(
            painter.surface,
            theme.border,
            (header_rect.left, header_rect.bottom),
            (header_rect.right, header_rect.bottom),
            1,
        )

        right_edge = header_rect.right - painter.scaled_pixels(6)
        if copy_scope is not None and source_lines:
            btn_size = max(14, min(header_rect.height - 4, painter.scaled_pixels(20)))
            copy_rect = pygame.Rect(
                right_edge - btn_size, header_rect.centery - btn_size // 2, btn_size, btn_size
            )
            if copy_rect.left > header_rect.left + painter.scaled_pixels(40):
                painter.copy_button(
                    copy_rect,
                    source_text,
                    'Copied diagram',
                    scope=copy_scope,
                    mouse_pos=mouse_pos,
                    clip_rect=clip_rect,
                    icon_px=12,
                )
                right_edge = copy_rect.left - painter.scaled_pixels(6)

        if diagram_toggle_buttons is not None:
            toggle_label = 'Diagram' if show_source else 'Source'
            toggle_pad_x = painter.scaled_pixels(7)
            toggle_w = painter.text_width(toggle_label, small=True) + 2 * toggle_pad_x
            toggle_h = max(14, header_rect.height - painter.scaled_pixels(6))
            toggle_rect = pygame.Rect(
                right_edge - toggle_w, header_rect.centery - toggle_h // 2, toggle_w, toggle_h
            )
            if toggle_rect.left > header_rect.left + painter.scaled_pixels(56):
                visible_hit = toggle_rect.clip(clip_rect) if clip_rect is not None else toggle_rect
                toggle_hovered = (
                    mouse_pos is not None
                    and visible_hit.width > 0
                    and visible_hit.height > 0
                    and visible_hit.collidepoint(mouse_pos)
                )
                pill_bg = (
                    theme.selected_row
                    if toggle_hovered
                    else _blend_rgb(theme.surface, theme.border, 0.34)
                )
                pill_fg = theme.accent if toggle_hovered else theme.muted
                pygame.draw.rect(
                    painter.surface, pill_bg, toggle_rect, border_radius=painter.scaled_pixels(3)
                )
                painter.centered(toggle_label, toggle_rect, pill_fg, small=True)
                if visible_hit.width > 0 and visible_hit.height > 0:
                    diagram_toggle_buttons.append((diagram_key, visible_hit))
                right_edge = toggle_rect.left - painter.scaled_pixels(6)

        badge_text = diagram_badge_label(diagram)
        if diagram_expand_buttons is not None:
            expand_label = 'Expand'
            expand_pad_x = painter.scaled_pixels(7)
            expand_w = painter.text_width(expand_label, small=True) + 2 * expand_pad_x
            expand_h = max(14, header_rect.height - painter.scaled_pixels(6))
            expand_rect = pygame.Rect(
                right_edge - expand_w, header_rect.centery - expand_h // 2, expand_w, expand_h
            )
            if expand_rect.left > header_rect.left + painter.scaled_pixels(56):
                visible_expand = (
                    expand_rect.clip(clip_rect) if clip_rect is not None else expand_rect
                )
                expand_hovered = (
                    mouse_pos is not None
                    and visible_expand.width > 0
                    and visible_expand.height > 0
                    and visible_expand.collidepoint(mouse_pos)
                )
                expand_bg = (
                    theme.selected_row
                    if expand_hovered
                    else _blend_rgb(theme.surface, theme.border, 0.34)
                )
                expand_fg = theme.accent if expand_hovered else theme.muted
                pygame.draw.rect(
                    painter.surface, expand_bg, expand_rect, border_radius=painter.scaled_pixels(3)
                )
                painter.centered(expand_label, expand_rect, expand_fg, small=True)
                if visible_expand.width > 0 and visible_expand.height > 0:
                    diagram_expand_buttons.append((source_text, badge_text, visible_expand))
                right_edge = expand_rect.left - painter.scaled_pixels(6)

        badge_rect = pygame.Rect(
            header_rect.left + painter.scaled_pixels(8),
            header_rect.top,
            max(10, right_edge - header_rect.left - painter.scaled_pixels(12)),
            header_rect.height,
        )
        painter.clipped(badge_text, badge_rect, theme.color('panel_discover'), small=True, pad=0)

    body_top = header_rect.bottom + 1
    body_height = max(0, rect.bottom - 1 - body_top)
    if body_height > 0 and rect.width > 2:
        body_rect = pygame.Rect(rect.left + 1, body_top, rect.width - 2, body_height)
        if show_source or laid_out is None:
            rendered_lines = source_lines or ('',)
            gutter_width = min(
                max(painter.scaled_pixels(24), code_gutter_width(painter, len(rendered_lines))),
                max(painter.scaled_pixels(24), body_rect.width // 4),
            )
            gutter = pygame.Rect(body_rect.left, body_rect.top, gutter_width, body_rect.height)
            code_area = pygame.Rect(
                gutter.right + 1,
                body_rect.top,
                max(0, body_rect.right - gutter.right - 1),
                body_rect.height,
            )
            pygame.draw.rect(
                painter.surface, theme.surface, gutter, border_bottom_left_radius=max(0, radius - 1)
            )
            pygame.draw.line(
                painter.surface,
                theme.border,
                (gutter.right, gutter.top),
                (gutter.right, gutter.bottom - 1),
                1,
            )
            draw_code_viewport(
                painter,
                body_rect,
                gutter,
                code_area,
                rendered_lines,
                'plain',
                top_padding=painter.scaled_pixels(6),
                code_left_pad=painter.scaled_pixels(8),
                code_right_pad=painter.scaled_pixels(8),
                include_git_indicator=False,
                line_tokens=tokens,
            )
        else:
            diagram_surface = render_diagram_surface(painter, source_text, laid_out, fit_scale)
            draw_x = body_rect.left + max(0, (body_rect.width - diagram_surface.get_width()) // 2)
            draw_y = body_rect.top + max(0, (body_rect.height - diagram_surface.get_height()) // 2)
            previous_clip = painter.surface.get_clip()
            effective_clip = (
                body_rect.clip(clip_rect) if clip_rect is not None else body_rect
            ).clip(previous_clip)
            if effective_clip.width > 0 and effective_clip.height > 0:
                if diagram_expand_buttons is not None:
                    diagram_expand_buttons.append((source_text, badge_text, effective_clip))
                painter.surface.set_clip(effective_clip)
                painter.surface.blit(diagram_surface, (draw_x, draw_y))

                if link_buttons is not None:
                    clickable_targets: list[tuple[IdeLink, DiagramRect]] = []
                    if isinstance(laid_out, LaidOutFlowchart):
                        clickable_targets.extend(
                            (item.node.ide_link, item.rect)
                            for item in laid_out.nodes
                            if item.node.ide_link is not None
                        )
                    else:
                        for lifeline in laid_out.lifelines:
                            if lifeline.participant.ide_link is not None:
                                clickable_targets.append(
                                    (lifeline.participant.ide_link, lifeline.header_rect)
                                )
                                if lifeline.footer_rect is not None:
                                    clickable_targets.append(
                                        (lifeline.participant.ide_link, lifeline.footer_rect)
                                    )
                    for target_link, target_rect in clickable_targets:
                        hit_rect = pygame.Rect(
                            draw_x + round(target_rect.x * fit_scale),
                            draw_y + round(target_rect.y * fit_scale),
                            max(8, round(target_rect.width * fit_scale)),
                            max(8, round(target_rect.height * fit_scale)),
                        )
                        clipped_hit = hit_rect.clip(effective_clip)
                        if clipped_hit.width > 0 and clipped_hit.height > 0:
                            link_buttons.append((target_link, clipped_hit))
                            if mouse_pos is not None and clipped_hit.collidepoint(mouse_pos):
                                pygame.draw.rect(
                                    painter.surface,
                                    theme.accent,
                                    hit_rect,
                                    width=2,
                                    border_radius=painter.scaled_pixels(5),
                                )
                painter.surface.set_clip(previous_clip)

    pygame.draw.rect(painter.surface, theme.border, rect, width=1, border_radius=radius)
