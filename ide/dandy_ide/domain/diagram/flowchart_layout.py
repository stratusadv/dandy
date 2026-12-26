from collections import defaultdict
from dataclasses import dataclass

from dandy_ide.domain.diagram.models import (
    DiagramPoint,
    DiagramRect,
    FlowchartDiagram,
    FlowEdge,
    FlowNode,
    FlowSubgraph,
    LaidOutFlowchart,
    LaidOutFlowEdge,
    LaidOutFlowNode,
    LaidOutSubgraph,
    TextMeasurer,
)
from dandy_ide.domain.diagram.text_wrap import wrap_diagram_text

_OUTER_MARGIN = 18.0
_NODE_PAD_X = 14.0
_NODE_PAD_Y = 9.0
_MIN_NODE_WIDTH = 76.0
_MIN_NODE_HEIGHT = 34.0
_MAX_NODE_TEXT_WIDTH = 142.0
_MAX_EDGE_LABEL_WIDTH = 124.0
_SIBLING_GAP = 24.0
_LABELED_SIBLING_GAP = 44.0
_WRAPPED_ROW_GAP = 16.0
_MAX_ROW_WRAP_WIDTH = 560.0
_RANK_GAP = 44.0
_HORIZONTAL_RANK_GAP = 34.0
_LABELED_RANK_GAP = 60.0
_EDGE_LABEL_CLEARANCE = 28.0
_SUBGRAPH_PAD_X = 16.0
_SUBGRAPH_PAD_BOTTOM = 16.0
_SUBGRAPH_TITLE_HEIGHT = 24.0
_SUPER_RANK_GAP = 54.0
_SUPER_SIBLING_GAP = 32.0
_BACK_EDGE_CHANNEL_OFFSET = 24.0
_BACK_EDGE_CHANNEL_STEP = 18.0
_SELF_LOOP_EXTENT = 26.0
_EDGE_LABEL_PAD_X = 6.0
_EDGE_LABEL_PAD_Y = 3.0


@dataclass(frozen=True)
class _UnitSpec:
    id: str
    width: float
    height: float


def _classify_graph_edges(
    item_ids: list[str], edges: list[tuple[str, str]]
) -> tuple[list[int], set[int], set[int]]:
    adjacency: dict[str, list[tuple[int, str]]] = defaultdict(list)
    for edge_index, (source, target) in enumerate(edges):
        if source != target:
            adjacency[source].append((edge_index, target))

    state: dict[str, int] = {}
    back_edges: set[int] = set()
    self_loops: set[int] = {
        edge_index for edge_index, (source, target) in enumerate(edges) if source == target
    }

    def _visit(node_id: str) -> None:
        state[node_id] = 1
        for edge_index, neighbor in adjacency.get(node_id, ()):
            neighbor_state = state.get(neighbor, 0)
            if neighbor_state == 1:
                back_edges.add(edge_index)
            elif neighbor_state == 0:
                _visit(neighbor)
        state[node_id] = 2

    for item_id in item_ids:
        if state.get(item_id, 0) == 0:
            _visit(item_id)

    forward_edges = [
        edge_index
        for edge_index in range(len(edges))
        if edge_index not in back_edges and edge_index not in self_loops
    ]
    return forward_edges, back_edges, self_loops


def _assign_ranks(
    item_ids: list[str], edges: list[tuple[str, str]], forward_edges: list[int]
) -> dict[str, int]:
    outgoing: dict[str, list[str]] = defaultdict(list)
    indegree: dict[str, int] = dict.fromkeys(item_ids, 0)
    for edge_index in forward_edges:
        source, target = edges[edge_index]
        outgoing[source].append(target)
        indegree[target] = indegree.get(target, 0) + 1

    queue = [item_id for item_id in item_ids if indegree[item_id] == 0]
    order: list[str] = []
    cursor = 0
    while cursor < len(queue):
        current = queue[cursor]
        cursor += 1
        order.append(current)
        for neighbor in outgoing.get(current, ()):
            indegree[neighbor] -= 1
            if indegree[neighbor] == 0:
                queue.append(neighbor)

    for item_id in item_ids:
        if item_id not in order:
            order.append(item_id)

    ranks: dict[str, int] = dict.fromkeys(item_ids, 0)
    for item_id in order:
        current_rank = ranks[item_id]
        for neighbor in outgoing.get(item_id, ()):
            ranks[neighbor] = max(ranks[neighbor], current_rank + 1)
    return ranks


def _order_layers(
    item_ids: list[str],
    edges: list[tuple[str, str]],
    forward_edges: list[int],
    ranks: dict[str, int],
) -> list[list[str]]:
    max_rank = max(ranks.values(), default=0)
    layers: list[list[str]] = [[] for _ in range(max_rank + 1)]
    decl_index = {item_id: idx for idx, item_id in enumerate(item_ids)}
    for item_id in item_ids:
        layers[ranks[item_id]].append(item_id)

    up_neighbors: dict[str, list[str]] = defaultdict(list)
    down_neighbors: dict[str, list[str]] = defaultdict(list)
    for edge_index in forward_edges:
        source, target = edges[edge_index]
        down_neighbors[source].append(target)
        up_neighbors[target].append(source)

    def _barycenter(
        item_id: str, neighbors: list[str], neighbor_positions: dict[str, int]
    ) -> float:
        positions = [neighbor_positions[n] for n in neighbors if n in neighbor_positions]
        if positions:
            return sum(positions) / len(positions)
        return float(decl_index.get(item_id, 0))

    for _sweep in range(4):
        for rank in range(1, len(layers)):
            prev_positions = {item_id: pos for pos, item_id in enumerate(layers[rank - 1])}
            layers[rank].sort(
                key=lambda item_id, prev=prev_positions: (
                    _barycenter(item_id, up_neighbors.get(item_id, []), prev),
                    decl_index.get(item_id, 10_000),
                )
            )
        for rank in range(len(layers) - 2, -1, -1):
            next_positions = {item_id: pos for pos, item_id in enumerate(layers[rank + 1])}
            layers[rank].sort(
                key=lambda item_id, nxt=next_positions: (
                    _barycenter(item_id, down_neighbors.get(item_id, []), nxt),
                    decl_index.get(item_id, 10_000),
                )
            )

    return layers


def _measure_node_box(
    node: FlowNode, measure: TextMeasurer
) -> tuple[float, float, tuple[str, ...]]:
    lines, text_width, text_height = wrap_diagram_text(node.label, _MAX_NODE_TEXT_WIDTH, measure)
    if node.shape == 'diamond':
        width = max(_MIN_NODE_WIDTH + 22.0, text_width * 1.48 + 2.0 * _NODE_PAD_X + 10.0)
        height = max(_MIN_NODE_HEIGHT + 22.0, text_height * 1.65 + 2.0 * _NODE_PAD_Y + 12.0)
    elif node.shape == 'stadium':
        width = max(_MIN_NODE_WIDTH + 8.0, text_width + 2.0 * (_NODE_PAD_X + 7.0))
        height = max(_MIN_NODE_HEIGHT, text_height + 2.0 * _NODE_PAD_Y)
    elif node.shape == 'cylinder':
        width = max(_MIN_NODE_WIDTH + 6.0, text_width + 2.0 * _NODE_PAD_X)
        height = max(_MIN_NODE_HEIGHT + 12.0, text_height + 2.0 * _NODE_PAD_Y + 14.0)
    elif node.shape == 'circle':
        diameter = max(_MIN_NODE_HEIGHT + 12.0, max(text_width, text_height) + 2.0 * _NODE_PAD_X)
        width = diameter
        height = diameter
    elif node.shape == 'subroutine':
        width = max(_MIN_NODE_WIDTH + 12.0, text_width + 2.0 * (_NODE_PAD_X + 6.0))
        height = max(_MIN_NODE_HEIGHT, text_height + 2.0 * _NODE_PAD_Y)
    else:
        width = max(_MIN_NODE_WIDTH, text_width + 2.0 * _NODE_PAD_X)
        height = max(_MIN_NODE_HEIGHT, text_height + 2.0 * _NODE_PAD_Y)
    return width, height, lines


def _wrap_wide_layer(
    layer: list[str],
    sizes: dict[str, tuple[float, float]],
    sibling_gap: float,
    max_row_width: float,
) -> list[list[str]]:
    if len(layer) <= 4:
        return [layer]
    total_width = sum(sizes[item_id][0] for item_id in layer) + sibling_gap * (len(layer) - 1)
    if total_width <= max_row_width:
        return [layer]

    row_count = max(2, int((total_width + max_row_width - 1) // max_row_width))
    target_per_row = (len(layer) + row_count - 1) // row_count
    rows: list[list[str]] = []
    current_row: list[str] = []
    current_width = 0.0
    for item_id in layer:
        item_w = sizes[item_id][0]
        projected = item_w if not current_row else current_width + sibling_gap + item_w
        if current_row and (len(current_row) >= target_per_row or projected > max_row_width):
            rows.append(current_row)
            current_row = [item_id]
            current_width = item_w
        else:
            current_row.append(item_id)
            current_width = projected
    if current_row:
        rows.append(current_row)
    return rows


def _layout_units(
    units: list[_UnitSpec],
    edges: list[tuple[str, str]],
    *,
    horizontal: bool,
    reversed_flow: bool,
    rank_gap: float,
    labeled_rank_gap: float,
    labeled_edge_indices: set[int],
    edge_label_extents: dict[int, tuple[float, float]] | None = None,
    sibling_gap: float,
    wrap_wide_rows: bool,
) -> tuple[dict[str, DiagramRect], float, float]:
    if not units:
        return {}, 0.0, 0.0

    item_ids = [unit.id for unit in units]
    sizes = {unit.id: (unit.width, unit.height) for unit in units}
    forward_edges, _back, _self = _classify_graph_edges(item_ids, edges)
    ranks = _assign_ranks(item_ids, edges, forward_edges)
    layers = _order_layers(item_ids, edges, forward_edges, ranks)

    rank_required_gap: dict[int, float] = {}
    rank_has_multiple_labels: dict[int, int] = defaultdict(int)
    max_rank_label_w = 0.0
    for edge_index in forward_edges:
        if edge_index in labeled_edge_indices:
            src_rank = ranks[edges[edge_index][0]]
            dst_rank = ranks[edges[edge_index][1]]
            span = max(1, dst_rank - src_rank)
            label_w, label_h = (
                edge_label_extents.get(edge_index, (0.0, 0.0))
                if edge_label_extents is not None
                else (0.0, 0.0)
            )
            max_rank_label_w = max(max_rank_label_w, label_w)
            needed = (label_w if horizontal else label_h) + _EDGE_LABEL_CLEARANCE
            per_gap = max(labeled_rank_gap, needed / span)
            for gap_rank in range(src_rank, dst_rank):
                rank_required_gap[gap_rank] = max(rank_required_gap.get(gap_rank, 0.0), per_gap)
                rank_has_multiple_labels[gap_rank] += 1

    effective_sibling_gap = (
        max(sibling_gap, _LABELED_SIBLING_GAP, min(148.0, max_rank_label_w * 0.85))
        if any(count >= 2 for count in rank_has_multiple_labels.values())
        else sibling_gap
    )

    expanded_rows: list[tuple[list[str], bool]] = []
    for layer in layers:
        if not horizontal and wrap_wide_rows:
            subrows = _wrap_wide_layer(layer, sizes, effective_sibling_gap, _MAX_ROW_WRAP_WIDTH)
            for sub_idx, subrow in enumerate(subrows):
                expanded_rows.append((subrow, sub_idx > 0))
        else:
            expanded_rows.append((layer, False))

    row_primary_sizes: list[float] = []
    row_secondary_spans: list[float] = []
    for row, _is_wrapped in expanded_rows:
        primary_max = 0.0
        secondary_total = 0.0
        for index, item_id in enumerate(row):
            width, height = sizes[item_id]
            primary_size = width if horizontal else height
            secondary_size = height if horizontal else width
            primary_max = max(primary_max, primary_size)
            if index > 0:
                secondary_total += effective_sibling_gap
            secondary_total += secondary_size
        row_primary_sizes.append(max(24.0, primary_max))
        row_secondary_spans.append(secondary_total)

    max_secondary_span = max(row_secondary_spans, default=0.0)
    rects: dict[str, DiagramRect] = {}
    primary_cursor = 0.0
    row_rank_index = 0

    for row_idx, (row, is_wrapped) in enumerate(expanded_rows):
        if row_idx > 0:
            if is_wrapped:
                primary_cursor += _WRAPPED_ROW_GAP
            else:
                gap = max(rank_gap, rank_required_gap.get(row_rank_index, 0.0))
                primary_cursor += gap
                row_rank_index += 1

        primary_depth = row_primary_sizes[row_idx]
        span = row_secondary_spans[row_idx]
        secondary_cursor = (max_secondary_span - span) * 0.5
        for index, item_id in enumerate(row):
            if index > 0:
                secondary_cursor += effective_sibling_gap
            width, height = sizes[item_id]
            if horizontal:
                rects[item_id] = DiagramRect(
                    primary_cursor + (primary_depth - width) * 0.5, secondary_cursor, width, height
                )
                secondary_cursor += height
            else:
                rects[item_id] = DiagramRect(
                    secondary_cursor, primary_cursor + (primary_depth - height) * 0.5, width, height
                )
                secondary_cursor += width
        primary_cursor += primary_depth

    total_width = primary_cursor if horizontal else max_secondary_span
    total_height = max_secondary_span if horizontal else primary_cursor

    if reversed_flow and rects:
        if horizontal:
            rects = {
                key: DiagramRect(total_width - rect.right, rect.y, rect.width, rect.height)
                for key, rect in rects.items()
            }
        else:
            rects = {
                key: DiagramRect(rect.x, total_height - rect.bottom, rect.width, rect.height)
                for key, rect in rects.items()
            }

    return rects, total_width, total_height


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

    candidates: list[DiagramPoint] = [
        DiagramPoint(p0.x + (p1.x - p0.x) * frac, p0.y + (p1.y - p0.y) * frac)
        for _score, p0, p1 in segments
        for frac in (0.5, 0.35, 0.65, 0.25, 0.75)
    ]
    return candidates


def _place_edge_label(
    points: tuple[DiagramPoint, ...],
    box_w: float,
    box_h: float,
    *,
    is_back_edge: bool,
    obstacles: list[DiagramRect],
) -> DiagramRect:
    anchors = _label_anchor_candidates(points, is_back_edge=is_back_edge)
    first_anchor = anchors[0]

    for anchor in anchors:
        candidate = DiagramRect(anchor.x - box_w * 0.5, anchor.y - box_h * 0.5, box_w, box_h)
        if not any(_rects_overlap(candidate, obs, margin=4.0) for obs in obstacles):
            return candidate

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
    for dx, dy in offsets:
        candidate = DiagramRect(
            first_anchor.x + dx - box_w * 0.5, first_anchor.y + dy - box_h * 0.5, box_w, box_h
        )
        if not any(_rects_overlap(candidate, obs, margin=4.0) for obs in obstacles):
            return candidate

    return DiagramRect(first_anchor.x - box_w * 0.5, first_anchor.y - box_h * 0.5, box_w, box_h)


def layout_flowchart(diagram: FlowchartDiagram, measure: TextMeasurer) -> LaidOutFlowchart:
    node_map = {node.id: node for node in diagram.nodes}
    subgraph_map = {sg.id: sg for sg in diagram.subgraphs}
    horizontal = diagram.direction in ('LR', 'RL')
    reversed_flow = diagram.direction in ('BT', 'RL')

    node_sizes: dict[str, tuple[float, float]] = {}
    node_labels: dict[str, tuple[str, ...]] = {}
    for node in diagram.nodes:
        width, height, lines = _measure_node_box(node, measure)
        node_sizes[node.id] = (width, height)
        node_labels[node.id] = lines

    premeasured_edge_labels: dict[int, tuple[tuple[str, ...], float, float]] = {}
    for edge_index, edge in enumerate(diagram.edges):
        if edge.label:
            lbl_lines, text_w, text_h = wrap_diagram_text(
                edge.label, _MAX_EDGE_LABEL_WIDTH, measure
            )
            premeasured_edge_labels[edge_index] = (
                lbl_lines,
                text_w + 2.0 * _EDGE_LABEL_PAD_X,
                text_h + 2.0 * _EDGE_LABEL_PAD_Y,
            )

    node_rects: dict[str, DiagramRect] = {}
    laid_out_subgraphs: list[LaidOutSubgraph] = []
    base_rank_gap = _HORIZONTAL_RANK_GAP if horizontal else _RANK_GAP

    if not diagram.subgraphs:
        flat_units = [
            _UnitSpec(node.id, node_sizes[node.id][0], node_sizes[node.id][1])
            for node in diagram.nodes
        ]
        flat_edge_items = [
            (edge_index, edge)
            for edge_index, edge in enumerate(diagram.edges)
            if edge.source in node_map and edge.target in node_map
        ]
        valid_pairs = [(edge.source, edge.target) for _idx, edge in flat_edge_items]
        labeled_indices = {
            local_idx
            for local_idx, (edge_index, _edge) in enumerate(flat_edge_items)
            if edge_index in premeasured_edge_labels
        }
        flat_label_extents = {
            local_idx: (
                premeasured_edge_labels[edge_index][1],
                premeasured_edge_labels[edge_index][2],
            )
            for local_idx, (edge_index, _edge) in enumerate(flat_edge_items)
            if edge_index in premeasured_edge_labels
        }
        node_rects, _w, _h = _layout_units(
            flat_units,
            valid_pairs,
            horizontal=horizontal,
            reversed_flow=reversed_flow,
            rank_gap=base_rank_gap,
            labeled_rank_gap=_LABELED_RANK_GAP,
            labeled_edge_indices=labeled_indices,
            edge_label_extents=flat_label_extents,
            sibling_gap=_SIBLING_GAP,
            wrap_wide_rows=True,
        )
    else:
        sg_internal_rects: dict[str, dict[str, DiagramRect]] = {}
        sg_title_sizes: dict[str, tuple[float, float]] = {}
        sg_member_sets: dict[str, set[str]] = {}
        super_units: list[_UnitSpec] = []
        unit_added: set[str] = set()

        def _register_subgraph_unit(sg: FlowSubgraph) -> None:
            if sg.id in unit_added:
                return
            member_ids = [nid for nid in sg.node_ids if nid in node_map]
            if not member_ids:
                return
            member_set = set(member_ids)
            sg_member_sets[sg.id] = member_set
            internal_units = [
                _UnitSpec(nid, node_sizes[nid][0], node_sizes[nid][1]) for nid in member_ids
            ]
            internal_edge_items = [
                (edge_index, edge)
                for edge_index, edge in enumerate(diagram.edges)
                if edge.source in member_set and edge.target in member_set
            ]
            internal_pairs = [(edge.source, edge.target) for _idx, edge in internal_edge_items]
            internal_labeled = {
                local_idx
                for local_idx, (edge_index, _edge) in enumerate(internal_edge_items)
                if edge_index in premeasured_edge_labels
            }
            internal_label_extents = {
                local_idx: (
                    premeasured_edge_labels[edge_index][1],
                    premeasured_edge_labels[edge_index][2],
                )
                for local_idx, (edge_index, _edge) in enumerate(internal_edge_items)
                if edge_index in premeasured_edge_labels
            }
            _, internal_back, _ = _classify_graph_edges(member_ids, internal_pairs)
            inner_rects, inner_w, inner_h = _layout_units(
                internal_units,
                internal_pairs,
                horizontal=horizontal,
                reversed_flow=reversed_flow,
                rank_gap=base_rank_gap,
                labeled_rank_gap=_LABELED_RANK_GAP,
                labeled_edge_indices=internal_labeled,
                edge_label_extents=internal_label_extents,
                sibling_gap=_SIBLING_GAP,
                wrap_wide_rows=True,
            )
            extra_right = (
                (_BACK_EDGE_CHANNEL_OFFSET + len(internal_back) * _BACK_EDGE_CHANNEL_STEP)
                if (internal_back and not horizontal)
                else 0.0
            )
            extra_bottom = (
                (_BACK_EDGE_CHANNEL_OFFSET + len(internal_back) * _BACK_EDGE_CHANNEL_STEP)
                if (internal_back and horizontal)
                else 0.0
            )
            title_w, title_h = measure(sg.title)
            sg_title_sizes[sg.id] = (float(title_w), float(title_h))
            sg_w = max(inner_w + 2.0 * _SUBGRAPH_PAD_X + extra_right, float(title_w) + 32.0)
            sg_h = inner_h + _SUBGRAPH_TITLE_HEIGHT + 10.0 + _SUBGRAPH_PAD_BOTTOM + extra_bottom
            sg_internal_rects[sg.id] = inner_rects
            super_units.append(_UnitSpec(sg.id, sg_w, sg_h))
            unit_added.add(sg.id)

        for node in diagram.nodes:
            if node.subgraph_id is not None and node.subgraph_id in subgraph_map:
                _register_subgraph_unit(subgraph_map[node.subgraph_id])
            elif node.id not in unit_added:
                super_units.append(
                    _UnitSpec(node.id, node_sizes[node.id][0], node_sizes[node.id][1])
                )
                unit_added.add(node.id)
        for sg in diagram.subgraphs:
            _register_subgraph_unit(sg)

        def _owner_unit(entity_id: str) -> str | None:
            if entity_id in sg_internal_rects:
                return entity_id
            node = node_map.get(entity_id)
            if node is None:
                return None
            if node.subgraph_id is not None and node.subgraph_id in sg_internal_rects:
                return node.subgraph_id
            return node.id if node.id in unit_added else None

        super_pairs: list[tuple[str, str]] = []
        super_labeled: set[int] = set()
        seen_super_edges: set[tuple[str, str]] = set()
        for edge in diagram.edges:
            src_unit = _owner_unit(edge.source)
            dst_unit = _owner_unit(edge.target)
            if src_unit is None or dst_unit is None or src_unit == dst_unit:
                continue
            pair = (src_unit, dst_unit)
            if pair not in seen_super_edges:
                seen_super_edges.add(pair)
                if edge.label:
                    super_labeled.add(len(super_pairs))
                super_pairs.append(pair)

        super_rects, _sw, _sh = _layout_units(
            super_units,
            super_pairs,
            horizontal=horizontal,
            reversed_flow=reversed_flow,
            rank_gap=_SUPER_RANK_GAP,
            labeled_rank_gap=_SUPER_RANK_GAP + 14.0,
            labeled_edge_indices=super_labeled,
            sibling_gap=_SUPER_SIBLING_GAP,
            wrap_wide_rows=False,
        )

        for sg in diagram.subgraphs:
            if sg.id not in super_rects:
                continue
            sg_rect = super_rects[sg.id]
            inner_rects = sg_internal_rects[sg.id]
            inner_max_x = max((r.right for r in inner_rects.values()), default=0.0)
            offset_x = sg_rect.left + max(_SUBGRAPH_PAD_X, (sg_rect.width - inner_max_x) * 0.5)
            offset_y = sg_rect.top + _SUBGRAPH_TITLE_HEIGHT + 10.0
            for nid, local_rect in inner_rects.items():
                node_rects[nid] = DiagramRect(
                    local_rect.x + offset_x,
                    local_rect.y + offset_y,
                    local_rect.width,
                    local_rect.height,
                )
            title_w, title_h = sg_title_sizes[sg.id]
            title_rect = DiagramRect(
                sg_rect.left + 10.0, sg_rect.top + 5.0, title_w + 12.0, title_h + 4.0
            )
            laid_out_subgraphs.append(
                LaidOutSubgraph(subgraph=sg, rect=sg_rect, title_rect=title_rect)
            )

        for node in diagram.nodes:
            if node.id not in node_rects and node.id in super_rects:
                node_rects[node.id] = super_rects[node.id]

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

    outgoing_order: dict[str, list[int]] = defaultdict(list)
    incoming_order: dict[str, list[int]] = defaultdict(list)
    edge_is_back: dict[int, bool] = {}

    for edge_idx, edge in valid_edges:
        if edge.source == edge.target:
            edge_is_back[edge_idx] = False
            continue
        is_back = _is_back_direction(entity_rects[edge.source], entity_rects[edge.target])
        edge_is_back[edge_idx] = is_back
        if not is_back:
            outgoing_order[edge.source].append(edge_idx)
            incoming_order[edge.target].append(edge_idx)

    for indices in outgoing_order.values():
        indices.sort(
            key=lambda idx: (
                entity_rects[diagram.edges[idx].target].center_y
                if horizontal
                else entity_rects[diagram.edges[idx].target].center_x
            )
        )
    for indices in incoming_order.values():
        indices.sort(
            key=lambda idx: (
                entity_rects[diagram.edges[idx].source].center_y
                if horizontal
                else entity_rects[diagram.edges[idx].source].center_x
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

    label_obstacles: list[DiagramRect] = list(node_rects.values()) + [
        sg.title_rect for sg in laid_out_subgraphs
    ]
    laid_out_edges: list[LaidOutFlowEdge] = []
    global_left_channel_x = global_min_left - _BACK_EDGE_CHANNEL_OFFSET
    global_right_channel_x = global_max_right + _BACK_EDGE_CHANNEL_OFFSET
    global_bottom_channel_y = global_max_bottom + _BACK_EDGE_CHANNEL_OFFSET
    sg_back_counters: dict[str, int] = defaultdict(int)
    bus_counters: dict[int, int] = defaultdict(int)

    for edge_idx, edge in valid_edges:
        src_rect = entity_rects[edge.source]
        dst_rect = entity_rects[edge.target]
        src_shape = _entity_shape(edge.source)
        dst_shape = _entity_shape(edge.target)
        is_back = edge_is_back[edge_idx]

        if edge.source == edge.target:
            if horizontal:
                start_pt = DiagramPoint(src_rect.center_x - 8.0, src_rect.top)
                end_pt = DiagramPoint(src_rect.center_x + 8.0, src_rect.top)
                loop_y = src_rect.top - _SELF_LOOP_EXTENT
                points = _dedupe_collinear(
                    [
                        start_pt,
                        DiagramPoint(start_pt.x, loop_y),
                        DiagramPoint(end_pt.x, loop_y),
                        end_pt,
                    ]
                )
            else:
                start_pt = DiagramPoint(src_rect.right, src_rect.center_y - 7.0)
                end_pt = DiagramPoint(src_rect.right, src_rect.center_y + 7.0)
                loop_x = src_rect.right + _SELF_LOOP_EXTENT
                points = _dedupe_collinear(
                    [
                        start_pt,
                        DiagramPoint(loop_x, start_pt.y),
                        DiagramPoint(loop_x, end_pt.y),
                        end_pt,
                    ]
                )
        elif is_back:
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
                        sg_max_bottom
                        + _BACK_EDGE_CHANNEL_OFFSET
                        + channel_idx * _BACK_EDGE_CHANNEL_STEP,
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
                else:
                    use_left_side = (
                        dst_rect.left - sg_min_left <= sg_max_right - dst_rect.right
                        and src_rect.center_x <= (sg_min_left + sg_max_right) * 0.5 + 10.0
                    )
                    if use_left_side:
                        channel_x = (
                            sg_min_left
                            - _BACK_EDGE_CHANNEL_OFFSET
                            - channel_idx * _BACK_EDGE_CHANNEL_STEP
                        )
                        start_pt = DiagramPoint(src_rect.left, src_rect.center_y)
                        end_pt = DiagramPoint(dst_rect.left, dst_rect.center_y)
                    else:
                        channel_x = min(
                            sg_bounds.right - 8.0,
                            sg_max_right
                            + _BACK_EDGE_CHANNEL_OFFSET
                            + channel_idx * _BACK_EDGE_CHANNEL_STEP,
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
            else:
                lbl_meta = premeasured_edge_labels.get(edge_idx)
                extra_channel_w = (lbl_meta[1] * 0.55 + 14.0) if lbl_meta is not None else 0.0
                extra_channel_h = (lbl_meta[2] * 0.55 + 14.0) if lbl_meta is not None else 0.0
                if horizontal:
                    channel_y = global_bottom_channel_y + extra_channel_h * 0.5
                    global_bottom_channel_y = channel_y + max(
                        _BACK_EDGE_CHANNEL_STEP, extra_channel_h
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
                elif max(src_rect.center_x, dst_rect.center_x) < global_center_x:
                    channel_x = global_left_channel_x - extra_channel_w * 0.5
                    global_left_channel_x = channel_x - max(
                        _BACK_EDGE_CHANNEL_STEP, extra_channel_w
                    )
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
                    global_right_channel_x = channel_x + max(
                        _BACK_EDGE_CHANNEL_STEP, extra_channel_w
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
            else:
                obstacles = [
                    rect
                    for nid, rect in node_rects.items()
                    if nid not in (edge.source, edge.target)
                    and rect.bottom > min(start_pt.y, end_pt.y) + 2.0
                    and rect.top < max(start_pt.y, end_pt.y) - 2.0
                ]
                direct_hit = any(
                    _segment_hits_rect(start_pt, end_pt, obs, pad=4.0) for obs in obstacles
                )
                if abs(start_pt.x - end_pt.x) <= 3.0 and not direct_hit:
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
                            src_node_obj is None
                            or src_node_obj.subgraph_id != dst_node_obj.subgraph_id
                        )
                        and dst_node_obj.subgraph_id in entity_rects
                    ):
                        dst_sg_top = entity_rects[dst_node_obj.subgraph_id].top
                        if start_pt.y < dst_sg_top - 12.0:
                            mid_y = min(mid_y, dst_sg_top - 10.0 + stagger * 0.5)
                    candidate = [
                        start_pt,
                        DiagramPoint(start_pt.x, mid_y),
                        DiagramPoint(end_pt.x, mid_y),
                        end_pt,
                    ]
                    blocking = [
                        obs
                        for obs in obstacles
                        if any(
                            _segment_hits_rect(candidate[i], candidate[i + 1], obs, pad=4.0)
                            for i in range(len(candidate) - 1)
                        )
                    ]
                    if blocking:
                        left_corridor = min(obs.left for obs in blocking) - 14.0
                        right_corridor = max(obs.right for obs in blocking) + 14.0
                        mid_x_ref = (start_pt.x + end_pt.x) * 0.5
                        corridor_x = (
                            left_corridor
                            if abs(mid_x_ref - left_corridor) <= abs(right_corridor - mid_x_ref)
                            else right_corridor
                        )
                        drop_y = start_pt.y + 14.0 if not reversed_flow else start_pt.y - 14.0
                        approach_y = end_pt.y - 14.0 if not reversed_flow else end_pt.y + 14.0
                        points = _dedupe_collinear(
                            [
                                start_pt,
                                DiagramPoint(start_pt.x, drop_y),
                                DiagramPoint(corridor_x, drop_y),
                                DiagramPoint(corridor_x, approach_y),
                                DiagramPoint(end_pt.x, approach_y),
                                end_pt,
                            ]
                        )
                    else:
                        points = _dedupe_collinear(candidate)

        label_lines: tuple[str, ...] = ()
        label_rect: DiagramRect | None = None
        if edge_idx in premeasured_edge_labels:
            label_lines, box_w, box_h = premeasured_edge_labels[edge_idx]
            label_rect = _place_edge_label(
                points, box_w, box_h, is_back_edge=is_back, obstacles=label_obstacles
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

    laid_out_nodes = [
        LaidOutFlowNode(node=node, rect=node_rects[node.id], label_lines=node_labels[node.id])
        for node in diagram.nodes
        if node.id in node_rects
    ]

    min_x = float('inf')
    min_y = float('inf')
    max_x = float('-inf')
    max_y = float('-inf')

    def _include_rect(rect: DiagramRect) -> None:
        nonlocal min_x, min_y, max_x, max_y
        min_x = min(min_x, rect.left)
        min_y = min(min_y, rect.top)
        max_x = max(max_x, rect.right)
        max_y = max(max_y, rect.bottom)

    for laid_node in laid_out_nodes:
        _include_rect(laid_node.rect)
    for laid_sg in laid_out_subgraphs:
        _include_rect(laid_sg.rect)
    for laid_edge in laid_out_edges:
        for point in laid_edge.points:
            min_x = min(min_x, point.x)
            min_y = min(min_y, point.y)
            max_x = max(max_x, point.x)
            max_y = max(max_y, point.y)
        if laid_edge.label_rect is not None:
            _include_rect(laid_edge.label_rect)

    if min_x == float('inf'):
        return LaidOutFlowchart(
            direction=diagram.direction, width=120.0, height=80.0, nodes=(), edges=(), subgraphs=()
        )

    shift_x = _OUTER_MARGIN - min_x
    shift_y = _OUTER_MARGIN - min_y

    def _shift_rect(rect: DiagramRect) -> DiagramRect:
        return DiagramRect(rect.x + shift_x, rect.y + shift_y, rect.width, rect.height)

    return LaidOutFlowchart(
        direction=diagram.direction,
        width=(max_x - min_x) + 2.0 * _OUTER_MARGIN,
        height=(max_y - min_y) + 2.0 * _OUTER_MARGIN,
        nodes=tuple(
            LaidOutFlowNode(
                node=item.node, rect=_shift_rect(item.rect), label_lines=item.label_lines
            )
            for item in laid_out_nodes
        ),
        edges=tuple(
            LaidOutFlowEdge(
                edge=item.edge,
                points=tuple(DiagramPoint(pt.x + shift_x, pt.y + shift_y) for pt in item.points),
                label_lines=item.label_lines,
                label_rect=_shift_rect(item.label_rect) if item.label_rect is not None else None,
                is_back_edge=item.is_back_edge,
            )
            for item in laid_out_edges
        ),
        subgraphs=tuple(
            LaidOutSubgraph(
                subgraph=item.subgraph,
                rect=_shift_rect(item.rect),
                title_rect=_shift_rect(item.title_rect),
            )
            for item in laid_out_subgraphs
        ),
    )
