from collections import defaultdict
from dataclasses import dataclass

from dandy_ide.domain.diagram.models import (
    DiagramPoint,
    DiagramRect,
    FlowchartDiagram,
    FlowEdge,
    FlowNode,
    FlowSubgraph,
    LaidOutFlowEdge,
    LaidOutSubgraph,
)

BACK_EDGE_CHANNEL_OFFSET = 24.0
BACK_EDGE_CHANNEL_STEP = 20.0
_BYPASS_NODE_MARGIN = 22.0
_BYPASS_LANE_STEP = 24.0
_BYPASS_SIDE_PENALTY = 85.0
_BYPASS_LABEL_MAX_CLEARANCE = 56.0
_STEM_BASE_OFFSET = 14.0
_STEM_STEP_OFFSET = 8.0
_SELF_LOOP_EXTENT = 26.0
_SIDE_PORT_SPREAD = 0.48


@dataclass(frozen=True)
class _CorridorLane:
    coord: float
    span_min: float
    span_max: float
    label_half_extent: float


@dataclass(frozen=True)
class _BypassPlan:
    side: str
    corridor_coord: float
    use_side_exit: bool
    use_side_entry: bool


def _rects_overlap(first: DiagramRect, second: DiagramRect, margin: float = 3.0) -> bool:
    return not (
        first.right + margin <= second.left
        or second.right + margin <= first.left
        or first.bottom + margin <= second.top
        or second.bottom + margin <= first.top
    )


def _segment_hits_rect(
    p0: DiagramPoint, p1: DiagramPoint, rect: DiagramRect, pad: float = 3.0
) -> bool:
    seg_left = min(p0.x, p1.x)
    seg_right = max(p0.x, p1.x)
    seg_top = min(p0.y, p1.y)
    seg_bottom = max(p0.y, p1.y)
    return not (
        seg_right <= rect.left - pad
        or seg_left >= rect.right + pad
        or seg_bottom <= rect.top - pad
        or seg_top >= rect.bottom + pad
    )


def _anchor_point(rect: DiagramRect, shape: str, side: str, slot_fraction: float) -> DiagramPoint:
    spread = 0.0 if shape in ('diamond', 'circle') else 0.56
    offset_ratio = (slot_fraction - 0.5) * spread
    if side == 'bottom':
        return DiagramPoint(rect.center_x + rect.width * offset_ratio, rect.bottom)
    if side == 'top':
        return DiagramPoint(rect.center_x + rect.width * offset_ratio, rect.top)
    if side == 'right':
        return DiagramPoint(rect.right, rect.center_y + rect.height * offset_ratio)
    return DiagramPoint(rect.left, rect.center_y + rect.height * offset_ratio)


def _dedupe_collinear(points: list[DiagramPoint]) -> tuple[DiagramPoint, ...]:
    cleaned: list[DiagramPoint] = []
    for pt in points:
        if cleaned and abs(pt.x - cleaned[-1].x) < 0.5 and abs(pt.y - cleaned[-1].y) < 0.5:
            continue
        cleaned.append(pt)
    if len(cleaned) <= 2:
        return tuple(cleaned)
    simplified: list[DiagramPoint] = [cleaned[0]]
    for idx in range(1, len(cleaned) - 1):
        prev_pt = simplified[-1]
        curr_pt = cleaned[idx]
        next_pt = cleaned[idx + 1]
        same_x = abs(prev_pt.x - curr_pt.x) < 0.5 and abs(curr_pt.x - next_pt.x) < 0.5
        same_y = abs(prev_pt.y - curr_pt.y) < 0.5 and abs(curr_pt.y - next_pt.y) < 0.5
        if not (same_x or same_y):
            simplified.append(curr_pt)
    simplified.append(cleaned[-1])
    return tuple(simplified)


def _spans_overlap(
    a_min: float, a_max: float, b_min: float, b_max: float, pad: float = 8.0
) -> bool:
    return not (a_max + pad <= b_min or b_max + pad <= a_min)


def _find_clear_vertical_corridor(
    *,
    side: str,
    initial_x: float,
    y_min: float,
    y_max: float,
    node_clearance: float,
    label_half_width: float,
    obstacles: list[DiagramRect],
    used_lanes: list[_CorridorLane],
) -> float:
    coord = initial_x
    for _ in range(32):
        moved = False
        for obs in obstacles:
            if obs.bottom <= y_min - 4.0 or obs.top >= y_max + 4.0:
                continue
            if side == 'left':
                needed = obs.left - node_clearance
                if coord > needed and coord < obs.right + _BYPASS_NODE_MARGIN:
                    coord = needed
                    moved = True
            else:
                needed = obs.right + node_clearance
                if coord < needed and coord > obs.left - _BYPASS_NODE_MARGIN:
                    coord = needed
                    moved = True
        for lane in used_lanes:
            if not _spans_overlap(y_min, y_max, lane.span_min, lane.span_max):
                continue
            min_sep = max(
                _BYPASS_LANE_STEP,
                lane.label_half_extent + label_half_width + 14.0
                if (lane.label_half_extent > 0.0 or label_half_width > 0.0)
                else _BYPASS_LANE_STEP,
            )
            if abs(coord - lane.coord) < min_sep:
                coord = (lane.coord - min_sep) if side == 'left' else (lane.coord + min_sep)
                moved = True
        if not moved:
            break
    return coord


def _find_clear_horizontal_corridor(
    *,
    side: str,
    initial_y: float,
    x_min: float,
    x_max: float,
    node_clearance: float,
    label_half_height: float,
    obstacles: list[DiagramRect],
    used_lanes: list[_CorridorLane],
) -> float:
    coord = initial_y
    for _ in range(32):
        moved = False
        for obs in obstacles:
            if obs.right <= x_min - 4.0 or obs.left >= x_max + 4.0:
                continue
            if side == 'top':
                needed = obs.top - node_clearance
                if coord > needed and coord < obs.bottom + _BYPASS_NODE_MARGIN:
                    coord = needed
                    moved = True
            else:
                needed = obs.bottom + node_clearance
                if coord < needed and coord > obs.top - _BYPASS_NODE_MARGIN:
                    coord = needed
                    moved = True
        for lane in used_lanes:
            if not _spans_overlap(x_min, x_max, lane.span_min, lane.span_max):
                continue
            min_sep = max(
                _BYPASS_LANE_STEP,
                lane.label_half_extent + label_half_height + 12.0
                if (lane.label_half_extent > 0.0 or label_half_height > 0.0)
                else _BYPASS_LANE_STEP,
            )
            if abs(coord - lane.coord) < min_sep:
                coord = (lane.coord - min_sep) if side == 'top' else (lane.coord + min_sep)
                moved = True
        if not moved:
            break
    return coord


def _segment_clear_of_nodes(
    p0: DiagramPoint, p1: DiagramPoint, obstacles: list[DiagramRect], pad: float = 4.0
) -> bool:
    return not any(_segment_hits_rect(p0, p1, obs, pad=pad) for obs in obstacles)


def _label_anchor_candidates(
    points: tuple[DiagramPoint, ...], *, is_back_edge: bool
) -> list[DiagramPoint]:
    if len(points) < 2:
        return [points[0]] if points else [DiagramPoint(0.0, 0.0)]
    segments: list[tuple[float, DiagramPoint, DiagramPoint]] = []
    for idx in range(len(points) - 1):
        p0 = points[idx]
        p1 = points[idx + 1]
        seg_len = abs(p1.x - p0.x) + abs(p1.y - p0.y)
        bonus = 2.0 if (is_back_edge and idx == 1) else (1.2 if 0 < idx < len(points) - 2 else 1.0)
        segments.append((seg_len * bonus, p0, p1))
    segments.sort(key=lambda item: item[0], reverse=True)

    return [
        DiagramPoint(p0.x + (p1.x - p0.x) * frac, p0.y + (p1.y - p0.y) * frac)
        for _score, p0, p1 in segments
        for frac in (0.5, 0.35, 0.65, 0.25, 0.75, 0.18, 0.82)
    ]


def _wire_hit_count(
    candidate: DiagramRect, other_segments: list[tuple[DiagramPoint, DiagramPoint]]
) -> int:
    return sum(
        1 for seg_a, seg_b in other_segments if _segment_hits_rect(seg_a, seg_b, candidate, pad=3.0)
    )


def _place_edge_label(
    points: tuple[DiagramPoint, ...],
    box_w: float,
    box_h: float,
    *,
    is_back_edge: bool,
    obstacles: list[DiagramRect],
    other_segments: list[tuple[DiagramPoint, DiagramPoint]],
) -> DiagramRect:
    anchors = _label_anchor_candidates(points, is_back_edge=is_back_edge)
    first_anchor = anchors[0]

    best_rect_clear: tuple[int, DiagramRect] | None = None
    for anchor in anchors:
        candidate = DiagramRect(anchor.x - box_w * 0.5, anchor.y - box_h * 0.5, box_w, box_h)
        if any(_rects_overlap(candidate, obs, margin=4.0) for obs in obstacles):
            continue
        wire_hits = _wire_hit_count(candidate, other_segments)
        if wire_hits == 0:
            return candidate
        if best_rect_clear is None or wire_hits < best_rect_clear[0]:
            best_rect_clear = (wire_hits, candidate)

    if best_rect_clear is not None:
        return best_rect_clear[1]

    offsets: list[tuple[float, float]] = []
    step_x = box_w * 0.55 + 8.0
    step_y = box_h * 0.55 + 8.0
    for ring in range(1, 6):
        offsets.extend(
            [
                (step_x * ring, 0.0),
                (-step_x * ring, 0.0),
                (0.0, -step_y * ring),
                (0.0, step_y * ring),
                (step_x * ring, -step_y * ring),
                (-step_x * ring, -step_y * ring),
                (step_x * ring, step_y * ring),
                (-step_x * ring, step_y * ring),
            ]
        )
    best_ring: tuple[int, DiagramRect] | None = None
    for dx, dy in offsets:
        candidate = DiagramRect(
            first_anchor.x + dx - box_w * 0.5, first_anchor.y + dy - box_h * 0.5, box_w, box_h
        )
        if any(_rects_overlap(candidate, obs, margin=4.0) for obs in obstacles):
            continue
        wire_hits = _wire_hit_count(candidate, other_segments)
        if wire_hits == 0:
            return candidate
        if best_ring is None or wire_hits < best_ring[0]:
            best_ring = (wire_hits, candidate)

    if best_ring is not None:
        return best_ring[1]

    return DiagramRect(first_anchor.x - box_w * 0.5, first_anchor.y - box_h * 0.5, box_w, box_h)


def _route_self_loop(src_rect: DiagramRect, *, horizontal: bool) -> tuple[DiagramPoint, ...]:
    if horizontal:
        start_pt = DiagramPoint(src_rect.center_x - 8.0, src_rect.top)
        end_pt = DiagramPoint(src_rect.center_x + 8.0, src_rect.top)
        loop_y = src_rect.top - _SELF_LOOP_EXTENT
        return _dedupe_collinear(
            [start_pt, DiagramPoint(start_pt.x, loop_y), DiagramPoint(end_pt.x, loop_y), end_pt]
        )
    start_pt = DiagramPoint(src_rect.right, src_rect.center_y - 7.0)
    end_pt = DiagramPoint(src_rect.right, src_rect.center_y + 7.0)
    loop_x = src_rect.right + _SELF_LOOP_EXTENT
    return _dedupe_collinear(
        [start_pt, DiagramPoint(loop_x, start_pt.y), DiagramPoint(loop_x, end_pt.y), end_pt]
    )


def _side_anchor(
    rect: DiagramRect, shape: str, side: str, slot_index: int, slot_count: int
) -> DiagramPoint:
    slot_fraction = (slot_index + 0.5) / max(1, slot_count)
    spread = 0.0 if shape in ('diamond', 'circle') else _SIDE_PORT_SPREAD
    offset_ratio = (slot_fraction - 0.5) * spread
    if side == 'left':
        return DiagramPoint(rect.left, rect.center_y + rect.height * offset_ratio)
    if side == 'right':
        return DiagramPoint(rect.right, rect.center_y + rect.height * offset_ratio)
    if side == 'top':
        return DiagramPoint(rect.center_x + rect.width * offset_ratio, rect.top)
    return DiagramPoint(rect.center_x + rect.width * offset_ratio, rect.bottom)


def _plan_bypass_edges(
    *,
    valid_edges: list[tuple[int, FlowEdge]],
    edge_is_back: dict[int, bool],
    entity_rects: dict[str, DiagramRect],
    node_rects: dict[str, DiagramRect],
    node_map: dict[str, FlowNode],
    premeasured_edge_labels: dict[int, tuple[tuple[str, ...], float, float]],
    horizontal: bool,
    reversed_flow: bool,
) -> dict[int, _BypassPlan]:
    def _entity_shape(entity_id: str) -> str:
        node = node_map.get(entity_id)
        return node.shape if node is not None else 'rect'

    candidates: list[tuple[float, int, FlowEdge, list[DiagramRect], list[DiagramRect]]] = []
    for edge_idx, edge in valid_edges:
        if edge.source == edge.target or edge_is_back[edge_idx]:
            continue
        src_rect = entity_rects[edge.source]
        dst_rect = entity_rects[edge.target]
        src_shape = _entity_shape(edge.source)
        if (
            src_shape == 'diamond'
            and not horizontal
            and abs(dst_rect.center_x - src_rect.center_x) > 24.0
        ):
            continue
        if (
            src_shape == 'diamond'
            and horizontal
            and abs(dst_rect.center_y - src_rect.center_y) > 20.0
        ):
            continue

        all_other_nodes = [
            rect for nid, rect in node_rects.items() if nid not in (edge.source, edge.target)
        ]
        if not horizontal:
            start_y = src_rect.top if reversed_flow else src_rect.bottom
            end_y = dst_rect.bottom if reversed_flow else dst_rect.top
            span_min = min(start_y, end_y)
            span_max = max(start_y, end_y)
            span_obstacles = [
                rect
                for rect in all_other_nodes
                if rect.bottom > span_min + 2.0 and rect.top < span_max - 2.0
            ]
            if not span_obstacles:
                continue
            mid_y = (start_y + end_y) * 0.5
            probe = [
                DiagramPoint(src_rect.center_x, start_y),
                DiagramPoint(src_rect.center_x, mid_y),
                DiagramPoint(dst_rect.center_x, mid_y),
                DiagramPoint(dst_rect.center_x, end_y),
            ]
            blocking = [
                obs
                for obs in span_obstacles
                if any(
                    _segment_hits_rect(probe[i], probe[i + 1], obs, pad=4.0)
                    for i in range(len(probe) - 1)
                )
            ]
            if blocking:
                candidates.append((span_max - span_min, edge_idx, edge, span_obstacles, blocking))
        else:
            start_x = src_rect.left if reversed_flow else src_rect.right
            end_x = dst_rect.right if reversed_flow else dst_rect.left
            span_min = min(start_x, end_x)
            span_max = max(start_x, end_x)
            span_obstacles = [
                rect
                for rect in all_other_nodes
                if rect.right > span_min + 2.0 and rect.left < span_max - 2.0
            ]
            if not span_obstacles:
                continue
            mid_x = (start_x + end_x) * 0.5
            probe = [
                DiagramPoint(start_x, src_rect.center_y),
                DiagramPoint(mid_x, src_rect.center_y),
                DiagramPoint(mid_x, dst_rect.center_y),
                DiagramPoint(end_x, dst_rect.center_y),
            ]
            blocking = [
                obs
                for obs in span_obstacles
                if any(
                    _segment_hits_rect(probe[i], probe[i + 1], obs, pad=4.0)
                    for i in range(len(probe) - 1)
                )
            ]
            if blocking:
                candidates.append((span_max - span_min, edge_idx, edge, span_obstacles, blocking))

    # Shorter bypasses claim inner lanes first so longer spans wrap cleanly outside them.
    candidates.sort(key=lambda item: (item[0], item[1]))

    plans: dict[int, _BypassPlan] = {}
    used_lanes: dict[str, list[_CorridorLane]] = {'left': [], 'right': [], 'top': [], 'bottom': []}
    side_port_used: set[tuple[str, str, str]] = set()

    for _span, edge_idx, edge, _span_obs, blocking in candidates:
        src_rect = entity_rects[edge.source]
        dst_rect = entity_rects[edge.target]
        src_shape = _entity_shape(edge.source)
        dst_shape = _entity_shape(edge.target)
        all_other_nodes = [
            rect for nid, rect in node_rects.items() if nid not in (edge.source, edge.target)
        ]
        lbl_meta = premeasured_edge_labels.get(edge_idx)

        if not horizontal:
            label_half_w = (lbl_meta[1] * 0.5) if lbl_meta is not None else 0.0
            node_clearance = max(
                _BYPASS_NODE_MARGIN,
                min(_BYPASS_LABEL_MAX_CLEARANCE, label_half_w + 10.0)
                if label_half_w > 0.0
                else 0.0,
            )
            y_min = min(src_rect.center_y, dst_rect.center_y)
            y_max = max(src_rect.center_y, dst_rect.center_y)
            mid_x = (src_rect.center_x + dst_rect.center_x) * 0.5

            left_init = (
                min(*(obs.left for obs in blocking), src_rect.left, dst_rect.left) - node_clearance
            )
            right_init = (
                max(*(obs.right for obs in blocking), src_rect.right, dst_rect.right)
                + node_clearance
            )
            left_x = _find_clear_vertical_corridor(
                side='left',
                initial_x=left_init,
                y_min=y_min,
                y_max=y_max,
                node_clearance=node_clearance,
                label_half_width=label_half_w,
                obstacles=all_other_nodes,
                used_lanes=used_lanes['left'],
            )
            right_x = _find_clear_vertical_corridor(
                side='right',
                initial_x=right_init,
                y_min=y_min,
                y_max=y_max,
                node_clearance=node_clearance,
                label_half_width=label_half_w,
                obstacles=all_other_nodes,
                used_lanes=used_lanes['right'],
            )
            left_overlap = sum(
                1
                for lane in used_lanes['left']
                if _spans_overlap(y_min, y_max, lane.span_min, lane.span_max)
            )
            right_overlap = sum(
                1
                for lane in used_lanes['right']
                if _spans_overlap(y_min, y_max, lane.span_min, lane.span_max)
            )
            left_cost = abs(mid_x - left_x) + left_overlap * _BYPASS_SIDE_PENALTY
            right_cost = abs(mid_x - right_x) + right_overlap * _BYPASS_SIDE_PENALTY
            side = 'left' if left_cost <= right_cost else 'right'
            corridor_x = left_x if side == 'left' else right_x
            used_lanes[side].append(_CorridorLane(corridor_x, y_min, y_max, label_half_w))

            src_side_pt = DiagramPoint(
                src_rect.left if side == 'left' else src_rect.right, src_rect.center_y
            )
            dst_side_pt = DiagramPoint(
                dst_rect.left if side == 'left' else dst_rect.right, dst_rect.center_y
            )
            can_side_exit = _segment_clear_of_nodes(
                src_side_pt, DiagramPoint(corridor_x, src_side_pt.y), all_other_nodes
            ) and not (
                src_shape in ('circle', 'diamond') and (edge.source, side, 'exit') in side_port_used
            )
            can_side_entry = _segment_clear_of_nodes(
                DiagramPoint(corridor_x, dst_side_pt.y), dst_side_pt, all_other_nodes
            ) and not (
                dst_shape in ('circle', 'diamond')
                and (edge.target, side, 'entry') in side_port_used
            )
            if can_side_exit:
                side_port_used.add((edge.source, side, 'exit'))
            if can_side_entry:
                side_port_used.add((edge.target, side, 'entry'))
            plans[edge_idx] = _BypassPlan(
                side=side,
                corridor_coord=corridor_x,
                use_side_exit=can_side_exit,
                use_side_entry=can_side_entry,
            )
        else:
            label_half_h = (lbl_meta[2] * 0.5) if lbl_meta is not None else 0.0
            node_clearance = max(
                _BYPASS_NODE_MARGIN, label_half_h + 10.0 if label_half_h > 0.0 else 0.0
            )
            x_min = min(src_rect.center_x, dst_rect.center_x)
            x_max = max(src_rect.center_x, dst_rect.center_x)
            mid_y = (src_rect.center_y + dst_rect.center_y) * 0.5

            top_init = (
                min(*(obs.top for obs in blocking), src_rect.top, dst_rect.top) - node_clearance
            )
            bottom_init = (
                max(*(obs.bottom for obs in blocking), src_rect.bottom, dst_rect.bottom)
                + node_clearance
            )
            top_y = _find_clear_horizontal_corridor(
                side='top',
                initial_y=top_init,
                x_min=x_min,
                x_max=x_max,
                node_clearance=node_clearance,
                label_half_height=label_half_h,
                obstacles=all_other_nodes,
                used_lanes=used_lanes['top'],
            )
            bottom_y = _find_clear_horizontal_corridor(
                side='bottom',
                initial_y=bottom_init,
                x_min=x_min,
                x_max=x_max,
                node_clearance=node_clearance,
                label_half_height=label_half_h,
                obstacles=all_other_nodes,
                used_lanes=used_lanes['bottom'],
            )
            top_overlap = sum(
                1
                for lane in used_lanes['top']
                if _spans_overlap(x_min, x_max, lane.span_min, lane.span_max)
            )
            bottom_overlap = sum(
                1
                for lane in used_lanes['bottom']
                if _spans_overlap(x_min, x_max, lane.span_min, lane.span_max)
            )
            top_cost = abs(mid_y - top_y) + top_overlap * _BYPASS_SIDE_PENALTY
            bottom_cost = abs(mid_y - bottom_y) + bottom_overlap * _BYPASS_SIDE_PENALTY
            side = 'top' if top_cost <= bottom_cost else 'bottom'
            corridor_y = top_y if side == 'top' else bottom_y
            used_lanes[side].append(_CorridorLane(corridor_y, x_min, x_max, label_half_h))

            src_side_pt = DiagramPoint(
                src_rect.center_x, src_rect.top if side == 'top' else src_rect.bottom
            )
            dst_side_pt = DiagramPoint(
                dst_rect.center_x, dst_rect.top if side == 'top' else dst_rect.bottom
            )
            can_side_exit = _segment_clear_of_nodes(
                src_side_pt, DiagramPoint(src_side_pt.x, corridor_y), all_other_nodes
            ) and not (
                src_shape in ('circle', 'diamond') and (edge.source, side, 'exit') in side_port_used
            )
            can_side_entry = _segment_clear_of_nodes(
                DiagramPoint(dst_side_pt.x, corridor_y), dst_side_pt, all_other_nodes
            ) and not (
                dst_shape in ('circle', 'diamond')
                and (edge.target, side, 'entry') in side_port_used
            )
            if can_side_exit:
                side_port_used.add((edge.source, side, 'exit'))
            if can_side_entry:
                side_port_used.add((edge.target, side, 'entry'))
            plans[edge_idx] = _BypassPlan(
                side=side,
                corridor_coord=corridor_y,
                use_side_exit=can_side_exit,
                use_side_entry=can_side_entry,
            )

    return plans


def route_flowchart_edges(
    *,
    diagram: FlowchartDiagram,
    node_map: dict[str, FlowNode],
    subgraph_map: dict[str, FlowSubgraph],
    node_rects: dict[str, DiagramRect],
    laid_out_subgraphs: list[LaidOutSubgraph],
    premeasured_edge_labels: dict[int, tuple[tuple[str, ...], float, float]],
    horizontal: bool,
    reversed_flow: bool,
) -> list[LaidOutFlowEdge]:
    entity_rects: dict[str, DiagramRect] = dict(node_rects)
    for laid_sg in laid_out_subgraphs:
        entity_rects[laid_sg.subgraph.id] = laid_sg.rect

    def _entity_shape(entity_id: str) -> str:
        node = node_map.get(entity_id)
        return node.shape if node is not None else 'rect'

    def _is_back_direction(src_rect: DiagramRect, dst_rect: DiagramRect) -> bool:
        if horizontal:
            return (
                dst_rect.center_x > src_rect.center_x + 4.0
                if reversed_flow
                else dst_rect.center_x < src_rect.center_x - 4.0
            )
        return (
            dst_rect.center_y > src_rect.center_y + 4.0
            if reversed_flow
            else dst_rect.center_y < src_rect.center_y - 4.0
        )

    valid_edges: list[tuple[int, FlowEdge]] = [
        (idx, edge)
        for idx, edge in enumerate(diagram.edges)
        if edge.source in entity_rects and edge.target in entity_rects
    ]

    edge_is_back: dict[int, bool] = {}
    for edge_idx, edge in valid_edges:
        if edge.source == edge.target:
            edge_is_back[edge_idx] = False
        else:
            edge_is_back[edge_idx] = _is_back_direction(
                entity_rects[edge.source], entity_rects[edge.target]
            )

    bypass_plans = _plan_bypass_edges(
        valid_edges=valid_edges,
        edge_is_back=edge_is_back,
        entity_rects=entity_rects,
        node_rects=node_rects,
        node_map=node_map,
        premeasured_edge_labels=premeasured_edge_labels,
        horizontal=horizontal,
        reversed_flow=reversed_flow,
    )

    outgoing_order: dict[str, list[int]] = defaultdict(list)
    incoming_order: dict[str, list[int]] = defaultdict(list)
    side_exit_order: dict[tuple[str, str], list[int]] = defaultdict(list)
    side_entry_order: dict[tuple[str, str], list[int]] = defaultdict(list)

    for edge_idx, edge in valid_edges:
        if edge.source == edge.target or edge_is_back[edge_idx]:
            continue
        plan = bypass_plans.get(edge_idx)
        if plan is not None and plan.use_side_exit:
            side_exit_order[(edge.source, plan.side)].append(edge_idx)
        else:
            outgoing_order[edge.source].append(edge_idx)
        if plan is not None and plan.use_side_entry:
            side_entry_order[(edge.target, plan.side)].append(edge_idx)
        else:
            incoming_order[edge.target].append(edge_idx)

    def _port_sort_key(edge_idx: int, *, use_target: bool) -> float:
        plan = bypass_plans.get(edge_idx)
        if plan is not None:
            return plan.corridor_coord
        endpoint_id = (
            diagram.edges[edge_idx].target if use_target else diagram.edges[edge_idx].source
        )
        rect = entity_rects[endpoint_id]
        return rect.center_y if horizontal else rect.center_x

    for indices in outgoing_order.values():
        indices.sort(key=lambda idx: _port_sort_key(idx, use_target=True))
    for indices in incoming_order.values():
        indices.sort(key=lambda idx: _port_sort_key(idx, use_target=False))
    for indices in side_exit_order.values():
        indices.sort(
            key=lambda idx: (
                entity_rects[diagram.edges[idx].target].center_x
                if horizontal
                else entity_rects[diagram.edges[idx].target].center_y
            )
        )
    for indices in side_entry_order.values():
        indices.sort(
            key=lambda idx: (
                entity_rects[diagram.edges[idx].source].center_x
                if horizontal
                else entity_rects[diagram.edges[idx].source].center_y
            )
        )

    all_box_rects = list(node_rects.values()) + [sg.rect for sg in laid_out_subgraphs]
    global_min_left = min((r.left for r in all_box_rects), default=0.0)
    global_max_right = max((r.right for r in all_box_rects), default=0.0)
    global_max_bottom = max((r.bottom for r in all_box_rects), default=0.0)
    global_center_x = (global_min_left + global_max_right) * 0.5

    exit_side = (
        ('left' if reversed_flow else 'right')
        if horizontal
        else ('top' if reversed_flow else 'bottom')
    )
    entry_side = (
        ('right' if reversed_flow else 'left')
        if horizontal
        else ('bottom' if reversed_flow else 'top')
    )

    global_left_channel_x = global_min_left - BACK_EDGE_CHANNEL_OFFSET
    global_right_channel_x = global_max_right + BACK_EDGE_CHANNEL_OFFSET
    global_bottom_channel_y = global_max_bottom + BACK_EDGE_CHANNEL_OFFSET
    sg_back_counters: dict[str, int] = defaultdict(int)
    bus_counters: dict[int, int] = defaultdict(int)
    drop_stem_counters: dict[tuple[str, str], int] = defaultdict(int)
    approach_stem_counters: dict[tuple[str, str], int] = defaultdict(int)

    routed_polylines: list[tuple[int, FlowEdge, tuple[DiagramPoint, ...], bool]] = []

    for edge_idx, edge in valid_edges:
        src_rect = entity_rects[edge.source]
        dst_rect = entity_rects[edge.target]
        src_shape = _entity_shape(edge.source)
        dst_shape = _entity_shape(edge.target)
        is_back = edge_is_back[edge_idx]

        if edge.source == edge.target:
            points = _route_self_loop(src_rect, horizontal=horizontal)
        elif is_back:
            points, global_left_channel_x, global_right_channel_x, global_bottom_channel_y = (
                _route_back_edge(
                    edge_idx=edge_idx,
                    edge=edge,
                    src_rect=src_rect,
                    dst_rect=dst_rect,
                    node_map=node_map,
                    subgraph_map=subgraph_map,
                    entity_rects=entity_rects,
                    node_rects=node_rects,
                    premeasured_edge_labels=premeasured_edge_labels,
                    sg_back_counters=sg_back_counters,
                    horizontal=horizontal,
                    global_center_x=global_center_x,
                    global_left_channel_x=global_left_channel_x,
                    global_right_channel_x=global_right_channel_x,
                    global_bottom_channel_y=global_bottom_channel_y,
                )
            )
        elif edge_idx in bypass_plans:
            plan = bypass_plans[edge_idx]
            points = _route_bypass_edge(
                edge_idx=edge_idx,
                edge=edge,
                plan=plan,
                src_rect=src_rect,
                dst_rect=dst_rect,
                src_shape=src_shape,
                dst_shape=dst_shape,
                outgoing_order=outgoing_order,
                incoming_order=incoming_order,
                side_exit_order=side_exit_order,
                side_entry_order=side_entry_order,
                drop_stem_counters=drop_stem_counters,
                approach_stem_counters=approach_stem_counters,
                exit_side=exit_side,
                entry_side=entry_side,
                horizontal=horizontal,
                reversed_flow=reversed_flow,
            )
        else:
            out_list = outgoing_order[edge.source]
            in_list = incoming_order[edge.target]
            out_slot = (out_list.index(edge_idx) + 0.5) / max(1, len(out_list))
            in_slot = (in_list.index(edge_idx) + 0.5) / max(1, len(in_list))

            resolved_exit = exit_side
            if src_shape == 'diamond' and len(out_list) >= 2:
                if not horizontal:
                    if dst_rect.center_x < src_rect.center_x - 24.0:
                        resolved_exit = 'left'
                    elif dst_rect.center_x > src_rect.center_x + 24.0:
                        resolved_exit = 'right'
                elif dst_rect.center_y < src_rect.center_y - 20.0:
                    resolved_exit = 'top'
                elif dst_rect.center_y > src_rect.center_y + 20.0:
                    resolved_exit = 'bottom'

            start_pt = _anchor_point(src_rect, src_shape, resolved_exit, out_slot)
            end_pt = _anchor_point(dst_rect, dst_shape, entry_side, in_slot)

            if resolved_exit in ('left', 'right') and not horizontal:
                points = _dedupe_collinear([start_pt, DiagramPoint(end_pt.x, start_pt.y), end_pt])
            elif resolved_exit in ('top', 'bottom') and horizontal:
                points = _dedupe_collinear([start_pt, DiagramPoint(start_pt.x, end_pt.y), end_pt])
            elif horizontal:
                gap_span = abs(end_pt.x - start_pt.x)
                bus_bucket = round(((start_pt.x + end_pt.x) * 0.5) / 28.0)
                stagger = (bus_counters[bus_bucket] % 5 - 2) * 5.0
                bus_counters[bus_bucket] += 1
                mid_x = (start_pt.x + end_pt.x) * 0.5 + max(
                    -gap_span * 0.25, min(gap_span * 0.25, stagger)
                )
                if abs(start_pt.y - end_pt.y) <= 3.0:
                    points = _dedupe_collinear([start_pt, end_pt])
                else:
                    points = _dedupe_collinear(
                        [
                            start_pt,
                            DiagramPoint(mid_x, start_pt.y),
                            DiagramPoint(mid_x, end_pt.y),
                            end_pt,
                        ]
                    )
            elif abs(start_pt.x - end_pt.x) <= 3.0:
                points = _dedupe_collinear([start_pt, end_pt])
            else:
                gap_span = abs(end_pt.y - start_pt.y)
                bus_bucket = round(((start_pt.y + end_pt.y) * 0.5) / 28.0)
                stagger = (bus_counters[bus_bucket] % 5 - 2) * 4.5
                bus_counters[bus_bucket] += 1
                mid_y = (start_pt.y + end_pt.y) * 0.5 + max(
                    -gap_span * 0.22, min(gap_span * 0.22, stagger)
                )
                dst_node_obj = node_map.get(edge.target)
                src_node_obj = node_map.get(edge.source)
                if (
                    not reversed_flow
                    and dst_node_obj is not None
                    and dst_node_obj.subgraph_id is not None
                    and (
                        src_node_obj is None or src_node_obj.subgraph_id != dst_node_obj.subgraph_id
                    )
                    and dst_node_obj.subgraph_id in entity_rects
                ):
                    dst_sg_top = entity_rects[dst_node_obj.subgraph_id].top
                    if start_pt.y < dst_sg_top - 12.0:
                        mid_y = min(mid_y, dst_sg_top - 10.0 + stagger * 0.5)
                points = _dedupe_collinear(
                    [
                        start_pt,
                        DiagramPoint(start_pt.x, mid_y),
                        DiagramPoint(end_pt.x, mid_y),
                        end_pt,
                    ]
                )

        routed_polylines.append((edge_idx, edge, points, is_back))

    edge_segments: list[list[tuple[DiagramPoint, DiagramPoint]]] = [
        [(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
        for _idx, _edge, pts, _back in routed_polylines
    ]
    label_obstacles: list[DiagramRect] = list(node_rects.values()) + [
        sg.title_rect for sg in laid_out_subgraphs
    ]
    laid_out_edges: list[LaidOutFlowEdge] = []
    for pos, (edge_idx, edge, points, is_back) in enumerate(routed_polylines):
        label_lines: tuple[str, ...] = ()
        label_rect: DiagramRect | None = None
        if edge_idx in premeasured_edge_labels:
            label_lines, box_w, box_h = premeasured_edge_labels[edge_idx]
            other_segments = [
                seg
                for other_pos, segs in enumerate(edge_segments)
                if other_pos != pos
                for seg in segs
            ]
            label_rect = _place_edge_label(
                points,
                box_w,
                box_h,
                is_back_edge=is_back,
                obstacles=label_obstacles,
                other_segments=other_segments,
            )
            label_obstacles.append(label_rect)

        laid_out_edges.append(
            LaidOutFlowEdge(
                edge=edge,
                points=points,
                label_lines=label_lines,
                label_rect=label_rect,
                is_back_edge=is_back,
            )
        )

    return laid_out_edges


def _route_bypass_edge(
    *,
    edge_idx: int,
    edge: FlowEdge,
    plan: _BypassPlan,
    src_rect: DiagramRect,
    dst_rect: DiagramRect,
    src_shape: str,
    dst_shape: str,
    outgoing_order: dict[str, list[int]],
    incoming_order: dict[str, list[int]],
    side_exit_order: dict[tuple[str, str], list[int]],
    side_entry_order: dict[tuple[str, str], list[int]],
    drop_stem_counters: dict[tuple[str, str], int],
    approach_stem_counters: dict[tuple[str, str], int],
    exit_side: str,
    entry_side: str,
    horizontal: bool,
    reversed_flow: bool,
) -> tuple[DiagramPoint, ...]:
    if plan.use_side_exit:
        side_list = side_exit_order[(edge.source, plan.side)]
        start_pt = _side_anchor(
            src_rect, src_shape, plan.side, side_list.index(edge_idx), len(side_list)
        )
    else:
        out_list = outgoing_order[edge.source]
        out_slot = (out_list.index(edge_idx) + 0.5) / max(1, len(out_list))
        start_pt = _anchor_point(src_rect, src_shape, exit_side, out_slot)

    if plan.use_side_entry:
        side_list = side_entry_order[(edge.target, plan.side)]
        end_pt = _side_anchor(
            dst_rect, dst_shape, plan.side, side_list.index(edge_idx), len(side_list)
        )
    else:
        in_list = incoming_order[edge.target]
        in_slot = (in_list.index(edge_idx) + 0.5) / max(1, len(in_list))
        end_pt = _anchor_point(dst_rect, dst_shape, entry_side, in_slot)

    if not horizontal:
        corridor_x = plan.corridor_coord
        pts: list[DiagramPoint] = [start_pt]
        if plan.use_side_exit:
            pts.append(DiagramPoint(corridor_x, start_pt.y))
        else:
            stem_idx = drop_stem_counters[(edge.source, plan.side)]
            drop_stem_counters[(edge.source, plan.side)] += 1
            offset = _STEM_BASE_OFFSET + stem_idx * _STEM_STEP_OFFSET
            drop_y = start_pt.y + offset if not reversed_flow else start_pt.y - offset
            pts.append(DiagramPoint(start_pt.x, drop_y))
            pts.append(DiagramPoint(corridor_x, drop_y))

        if plan.use_side_entry:
            pts.append(DiagramPoint(corridor_x, end_pt.y))
        else:
            stem_idx = approach_stem_counters[(edge.target, plan.side)]
            approach_stem_counters[(edge.target, plan.side)] += 1
            offset = _STEM_BASE_OFFSET + stem_idx * _STEM_STEP_OFFSET
            approach_y = end_pt.y - offset if not reversed_flow else end_pt.y + offset
            pts.append(DiagramPoint(corridor_x, approach_y))
            pts.append(DiagramPoint(end_pt.x, approach_y))
        pts.append(end_pt)
        return _dedupe_collinear(pts)

    corridor_y = plan.corridor_coord
    pts = [start_pt]
    if plan.use_side_exit:
        pts.append(DiagramPoint(start_pt.x, corridor_y))
    else:
        stem_idx = drop_stem_counters[(edge.source, plan.side)]
        drop_stem_counters[(edge.source, plan.side)] += 1
        offset = _STEM_BASE_OFFSET + stem_idx * _STEM_STEP_OFFSET
        drop_x = start_pt.x + offset if not reversed_flow else start_pt.x - offset
        pts.append(DiagramPoint(drop_x, start_pt.y))
        pts.append(DiagramPoint(drop_x, corridor_y))

    if plan.use_side_entry:
        pts.append(DiagramPoint(end_pt.x, corridor_y))
    else:
        stem_idx = approach_stem_counters[(edge.target, plan.side)]
        approach_stem_counters[(edge.target, plan.side)] += 1
        offset = _STEM_BASE_OFFSET + stem_idx * _STEM_STEP_OFFSET
        approach_x = end_pt.x - offset if not reversed_flow else end_pt.x + offset
        pts.append(DiagramPoint(approach_x, corridor_y))
        pts.append(DiagramPoint(approach_x, end_pt.y))
    pts.append(end_pt)
    return _dedupe_collinear(pts)


def _route_back_edge(
    *,
    edge_idx: int,
    edge: FlowEdge,
    src_rect: DiagramRect,
    dst_rect: DiagramRect,
    node_map: dict[str, FlowNode],
    subgraph_map: dict[str, FlowSubgraph],
    entity_rects: dict[str, DiagramRect],
    node_rects: dict[str, DiagramRect],
    premeasured_edge_labels: dict[int, tuple[tuple[str, ...], float, float]],
    sg_back_counters: dict[str, int],
    horizontal: bool,
    global_center_x: float,
    global_left_channel_x: float,
    global_right_channel_x: float,
    global_bottom_channel_y: float,
) -> tuple[tuple[DiagramPoint, ...], float, float, float]:
    src_node = node_map.get(edge.source)
    dst_node = node_map.get(edge.target)
    same_sg = (
        src_node is not None
        and dst_node is not None
        and src_node.subgraph_id is not None
        and src_node.subgraph_id == dst_node.subgraph_id
        and src_node.subgraph_id in entity_rects
    )
    if same_sg and src_node is not None and src_node.subgraph_id is not None:
        sg_id = src_node.subgraph_id
        channel_idx = sg_back_counters[sg_id]
        sg_back_counters[sg_id] += 1
        sg_bounds = entity_rects[sg_id]
        sg_rects_list = [
            node_rects[nid] for nid in subgraph_map[sg_id].node_ids if nid in node_rects
        ]
        sg_min_left = min((r.left for r in sg_rects_list), default=src_rect.left)
        sg_max_right = max((r.right for r in sg_rects_list), default=src_rect.right)
        sg_max_bottom = max((r.bottom for r in sg_rects_list), default=src_rect.bottom)
        if horizontal:
            channel_y = min(
                sg_bounds.bottom - 8.0,
                sg_max_bottom + BACK_EDGE_CHANNEL_OFFSET + channel_idx * BACK_EDGE_CHANNEL_STEP,
            )
            start_pt = DiagramPoint(src_rect.center_x, src_rect.bottom)
            end_pt = DiagramPoint(dst_rect.center_x, dst_rect.bottom)
            points = _dedupe_collinear(
                [
                    start_pt,
                    DiagramPoint(start_pt.x, channel_y),
                    DiagramPoint(end_pt.x, channel_y),
                    end_pt,
                ]
            )
            return points, global_left_channel_x, global_right_channel_x, global_bottom_channel_y

        use_left_side = (
            dst_rect.left - sg_min_left <= sg_max_right - dst_rect.right
            and src_rect.center_x <= (sg_min_left + sg_max_right) * 0.5 + 10.0
        )
        if use_left_side:
            channel_x = (
                sg_min_left - BACK_EDGE_CHANNEL_OFFSET - channel_idx * BACK_EDGE_CHANNEL_STEP
            )
            start_pt = DiagramPoint(src_rect.left, src_rect.center_y)
            end_pt = DiagramPoint(dst_rect.left, dst_rect.center_y)
        else:
            channel_x = min(
                sg_bounds.right - 8.0,
                sg_max_right + BACK_EDGE_CHANNEL_OFFSET + channel_idx * BACK_EDGE_CHANNEL_STEP,
            )
            start_pt = DiagramPoint(src_rect.right, src_rect.center_y)
            end_pt = DiagramPoint(dst_rect.right, dst_rect.center_y)
        points = _dedupe_collinear(
            [
                start_pt,
                DiagramPoint(channel_x, start_pt.y),
                DiagramPoint(channel_x, end_pt.y),
                end_pt,
            ]
        )
        return points, global_left_channel_x, global_right_channel_x, global_bottom_channel_y

    lbl_meta = premeasured_edge_labels.get(edge_idx)
    extra_channel_w = (lbl_meta[1] * 0.55 + 14.0) if lbl_meta is not None else 0.0
    extra_channel_h = (lbl_meta[2] * 0.55 + 14.0) if lbl_meta is not None else 0.0
    if horizontal:
        channel_y = global_bottom_channel_y + extra_channel_h * 0.5
        global_bottom_channel_y = channel_y + max(BACK_EDGE_CHANNEL_STEP, extra_channel_h)
        start_pt = DiagramPoint(src_rect.center_x, src_rect.bottom)
        end_pt = DiagramPoint(dst_rect.center_x, dst_rect.bottom)
        points = _dedupe_collinear(
            [
                start_pt,
                DiagramPoint(start_pt.x, channel_y),
                DiagramPoint(end_pt.x, channel_y),
                end_pt,
            ]
        )
    elif max(src_rect.center_x, dst_rect.center_x) < global_center_x:
        channel_x = global_left_channel_x - extra_channel_w * 0.5
        global_left_channel_x = channel_x - max(BACK_EDGE_CHANNEL_STEP, extra_channel_w)
        start_pt = DiagramPoint(src_rect.left, src_rect.center_y)
        end_pt = DiagramPoint(dst_rect.left, dst_rect.center_y)
        points = _dedupe_collinear(
            [
                start_pt,
                DiagramPoint(channel_x, start_pt.y),
                DiagramPoint(channel_x, end_pt.y),
                end_pt,
            ]
        )
    else:
        channel_x = global_right_channel_x + extra_channel_w * 0.5
        global_right_channel_x = channel_x + max(BACK_EDGE_CHANNEL_STEP, extra_channel_w)
        start_pt = DiagramPoint(src_rect.right, src_rect.center_y)
        end_pt = DiagramPoint(dst_rect.right, dst_rect.center_y)
        points = _dedupe_collinear(
            [
                start_pt,
                DiagramPoint(channel_x, start_pt.y),
                DiagramPoint(channel_x, end_pt.y),
                end_pt,
            ]
        )
    return points, global_left_channel_x, global_right_channel_x, global_bottom_channel_y
