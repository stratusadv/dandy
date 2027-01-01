import re

from dandy_ide.domain.diagram.models import (
    EdgeStyle,
    FlowchartDiagram,
    FlowDirection,
    FlowEdge,
    FlowNode,
    FlowSubgraph,
    NodeShape,
)
from dandy_ide.domain.discover.links import IdeLink, find_file_line_references, parse_ide_link

_HEADER_PATTERN = re.compile(r'^(?:flowchart|graph)\s+(TD|TB|LR|RL|BT)\b', re.IGNORECASE)
_SUBGRAPH_PATTERN = re.compile(r'^subgraph\s+(.+?)\s*$', re.IGNORECASE)
_SUBGRAPH_ID_TITLE_PATTERN = re.compile(r'^([A-Za-z0-9_.-]+)\s*\[(.+)\]\s*$')
_CLICK_PATTERN = re.compile(
    r'^click\s+([A-Za-z0-9_.-]+)\s+(?:href\s+)?["\']([^"\']+)["\']', re.IGNORECASE
)
_IGNORED_DIRECTIVE_PREFIXES = (
    'classdef ',
    'class ',
    'style ',
    'linkstyle ',
    'direction ',
    'accTitle',
    'accDescr',
)
_BR_PATTERN = re.compile(r'<br\s*/?>', re.IGNORECASE)

_NODE_ID_PATTERN = re.compile(r'^[A-Za-z0-9_]+(?:-(?![->.=])[A-Za-z0-9_]+|\.(?!->)[A-Za-z0-9_]+)*')

_EDGE_TOKEN_PATTERN = re.compile(
    r"""
    (?P<bi_thick><==>)
    |(?P<bi_dashed><-\.->)
    |(?P<bi_solid><-->)
    |(?P<thick_inline>==\s+(?P<thick_label>[^=]+?)\s+==>)
    |(?P<dashed_inline>-\.\s+(?P<dashed_label>[^.]+?)\s+\.->)
    |(?P<solid_inline>--\s+(?P<solid_label>[^-]+?)\s+-->)
    |(?P<thick_arrow>={2,}>)
    |(?P<thick_line>={3,})
    |(?P<dashed_arrow>-\.+-?>)
    |(?P<dashed_line>-\.+-)
    |(?P<solid_arrow>-{2,}>)
    |(?P<solid_line>-{3,})
    """,
    re.VERBOSE,
)

_SHAPE_DELIMITERS: tuple[tuple[str, str, NodeShape], ...] = (
    ('([', '])', 'stadium'),
    ('[(', ')]', 'cylinder'),
    ('((', '))', 'circle'),
    ('[[', ']]', 'subroutine'),
    ('[', ']', 'rect'),
    ('(', ')', 'rounded'),
    ('{', '}', 'diamond'),
)


def _strip_comment(line: str) -> str:
    in_quotes = False
    quote_char = ''
    for index, character in enumerate(line):
        if character in ('"', "'") and (index == 0 or line[index - 1] != '\\'):
            if not in_quotes:
                in_quotes = True
                quote_char = character
            elif character == quote_char:
                in_quotes = False
        elif (
            not in_quotes and character == '%' and index + 1 < len(line) and line[index + 1] == '%'
        ):
            return line[:index]
    return line


def _split_statements(line: str) -> list[str]:
    statements: list[str] = []
    current: list[str] = []
    in_quotes = False
    quote_char = ''
    bracket_depth = 0
    for index, character in enumerate(line):
        if character in ('"', "'") and (index == 0 or line[index - 1] != '\\'):
            if not in_quotes:
                in_quotes = True
                quote_char = character
            elif character == quote_char:
                in_quotes = False
            current.append(character)
            continue
        if not in_quotes:
            if character in '([{':
                bracket_depth += 1
            elif character in ')]}' and bracket_depth > 0:
                bracket_depth -= 1
            elif character == ';' and bracket_depth == 0:
                statement = ''.join(current).strip()
                if statement:
                    statements.append(statement)
                current.clear()
                continue
        current.append(character)
    trailing = ''.join(current).strip()
    if trailing:
        statements.append(trailing)
    return statements


def _clean_label(raw_label: str) -> str:
    cleaned = raw_label.strip()
    if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in ('"', "'"):
        cleaned = cleaned[1:-1]
    cleaned = _BR_PATTERN.sub('\n', cleaned)
    cleaned = cleaned.replace('\\n', '\n')
    cleaned = cleaned.replace('&quot;', '"').replace('&lt;', '<').replace('&gt;', '>')
    cleaned = cleaned.replace('&amp;', '&')
    lines = [part.strip() for part in cleaned.splitlines()]
    return '\n'.join(part for part in lines if part) or cleaned.strip()


def _infer_label_link(label: str) -> IdeLink | None:
    references = find_file_line_references(label)
    if references:
        return references[0][2]
    return None


def _parse_node_spec(
    text: str, cursor: int
) -> tuple[str, str | None, NodeShape | None, int] | None:
    length = len(text)
    while cursor < length and text[cursor].isspace():
        cursor += 1
    if cursor >= length:
        return None
    id_match = _NODE_ID_PATTERN.match(text[cursor:])
    if id_match is None:
        return None
    node_id = id_match.group(0)
    cursor += len(node_id)
    if cursor >= length:
        return node_id, None, None, cursor

    for open_delim, close_delim, shape in _SHAPE_DELIMITERS:
        if text.startswith(open_delim, cursor):
            content_start = cursor + len(open_delim)
            scan_index = content_start
            in_quotes = False
            quote_char = ''
            while scan_index < length:
                character = text[scan_index]
                if character in ('"', "'") and (
                    scan_index == content_start or text[scan_index - 1] != '\\'
                ):
                    if not in_quotes:
                        in_quotes = True
                        quote_char = character
                    elif character == quote_char:
                        in_quotes = False
                    scan_index += 1
                    continue
                if not in_quotes and text.startswith(close_delim, scan_index):
                    raw_label = text[content_start:scan_index]
                    next_cursor = scan_index + len(close_delim)
                    if next_cursor + 2 < length and text.startswith(':::', next_cursor):
                        class_end = next_cursor + 3
                        while class_end < length and (
                            text[class_end].isalnum() or text[class_end] in '_-'
                        ):
                            class_end += 1
                        next_cursor = class_end
                    return node_id, _clean_label(raw_label), shape, next_cursor
                scan_index += 1
            break

    if cursor + 2 < length and text.startswith(':::', cursor):
        class_end = cursor + 3
        while class_end < length and (text[class_end].isalnum() or text[class_end] in '_-'):
            class_end += 1
        cursor = class_end
    return node_id, None, None, cursor


def _parse_node_group(
    text: str, cursor: int
) -> tuple[list[tuple[str, str | None, NodeShape | None]], int] | None:
    nodes: list[tuple[str, str | None, NodeShape | None]] = []
    first = _parse_node_spec(text, cursor)
    if first is None:
        return None
    nodes.append((first[0], first[1], first[2]))
    cursor = first[3]
    length = len(text)
    while cursor < length:
        lookahead = cursor
        while lookahead < length and text[lookahead].isspace():
            lookahead += 1
        if lookahead < length and text[lookahead] == '&':
            next_node = _parse_node_spec(text, lookahead + 1)
            if next_node is None:
                break
            nodes.append((next_node[0], next_node[1], next_node[2]))
            cursor = next_node[3]
        else:
            break
    return nodes, cursor


def _parse_edge_connector(text: str, cursor: int) -> tuple[EdgeStyle, bool, bool, str, int] | None:
    length = len(text)
    while cursor < length and text[cursor].isspace():
        cursor += 1
    if cursor >= length:
        return None
    match = _EDGE_TOKEN_PATTERN.match(text, cursor)
    if match is None:
        return None

    style: EdgeStyle = 'solid'
    has_arrow = True
    bidirectional = False
    label = ''

    if match.group('bi_thick'):
        style = 'thick'
        bidirectional = True
    elif match.group('bi_dashed'):
        style = 'dashed'
        bidirectional = True
    elif match.group('bi_solid'):
        style = 'solid'
        bidirectional = True
    elif match.group('thick_inline'):
        style = 'thick'
        label = _clean_label(match.group('thick_label'))
    elif match.group('dashed_inline'):
        style = 'dashed'
        label = _clean_label(match.group('dashed_label'))
    elif match.group('solid_inline'):
        style = 'solid'
        label = _clean_label(match.group('solid_label'))
    elif match.group('thick_arrow'):
        style = 'thick'
    elif match.group('thick_line'):
        style = 'thick'
        has_arrow = False
    elif match.group('dashed_arrow'):
        style = 'dashed'
    elif match.group('dashed_line'):
        style = 'dashed'
        has_arrow = False
    elif match.group('solid_arrow'):
        style = 'solid'
    elif match.group('solid_line'):
        style = 'solid'
        has_arrow = False

    next_cursor = match.end()
    while next_cursor < length and text[next_cursor].isspace():
        next_cursor += 1
    if next_cursor < length and text[next_cursor] == '|':
        closing_pipe = text.find('|', next_cursor + 1)
        if closing_pipe != -1:
            label = _clean_label(text[next_cursor + 1 : closing_pipe])
            next_cursor = closing_pipe + 1

    return style, has_arrow, bidirectional, label, next_cursor


def parse_mermaid_flowchart(source: str) -> FlowchartDiagram | None:
    raw_lines = source.splitlines()
    direction: FlowDirection | None = None
    body_start = 0

    for line_index, raw_line in enumerate(raw_lines):
        cleaned = _strip_comment(raw_line).strip()
        if not cleaned:
            continue
        header_match = _HEADER_PATTERN.match(cleaned)
        if header_match is None:
            return None
        raw_direction = header_match.group(1).upper()
        direction = 'TD' if raw_direction == 'TB' else raw_direction  # type: ignore[assignment]
        body_start = line_index + 1
        break

    if direction is None:
        return None

    node_order: list[str] = []
    node_map: dict[str, FlowNode] = {}
    edges: list[FlowEdge] = []
    subgraph_stack: list[tuple[str, str, list[str]]] = []
    completed_subgraphs: list[FlowSubgraph] = []
    click_links: dict[str, IdeLink] = {}
    subgraph_counter = 0

    def _register_node(node_id: str, label: str | None, shape: NodeShape | None) -> None:
        active_subgraph_id = subgraph_stack[-1][0] if subgraph_stack else None
        if subgraph_stack and node_id not in subgraph_stack[-1][2]:
            subgraph_stack[-1][2].append(node_id)

        existing = node_map.get(node_id)
        if existing is None:
            resolved_label = label if label is not None and label != '' else node_id
            resolved_shape: NodeShape = shape if shape is not None else 'rect'
            node_order.append(node_id)
            node_map[node_id] = FlowNode(
                id=node_id,
                label=resolved_label,
                shape=resolved_shape,
                subgraph_id=active_subgraph_id,
                ide_link=_infer_label_link(resolved_label),
            )
            return

        updated_label = label if label is not None and label != '' else existing.label
        updated_shape = shape if shape is not None else existing.shape
        updated_subgraph = (
            existing.subgraph_id if existing.subgraph_id is not None else active_subgraph_id
        )
        updated_link = existing.ide_link or _infer_label_link(updated_label)
        node_map[node_id] = FlowNode(
            id=node_id,
            label=updated_label,
            shape=updated_shape,
            subgraph_id=updated_subgraph,
            ide_link=updated_link,
        )

    for raw_line in raw_lines[body_start:]:
        no_comment = _strip_comment(raw_line).strip()
        if not no_comment:
            continue
        for statement in _split_statements(no_comment):
            lowered = statement.lower()
            if lowered == 'end':
                if subgraph_stack:
                    sg_id, sg_title, sg_nodes = subgraph_stack.pop()
                    if sg_nodes:
                        completed_subgraphs.append(
                            FlowSubgraph(id=sg_id, title=sg_title, node_ids=tuple(sg_nodes))
                        )
                continue

            if any(lowered.startswith(prefix.lower()) for prefix in _IGNORED_DIRECTIVE_PREFIXES):
                continue

            click_match = _CLICK_PATTERN.match(statement)
            if click_match is not None:
                target_id = click_match.group(1)
                raw_url = click_match.group(2).strip()
                parsed_link = parse_ide_link(target_id, raw_url)
                if parsed_link is not None:
                    click_links[target_id] = parsed_link
                continue

            subgraph_match = _SUBGRAPH_PATTERN.match(statement)
            if subgraph_match is not None:
                subgraph_counter += 1
                header_body = subgraph_match.group(1).strip()
                id_title_match = _SUBGRAPH_ID_TITLE_PATTERN.match(header_body)
                if id_title_match is not None:
                    sg_id = id_title_match.group(1)
                    sg_title = _clean_label(id_title_match.group(2))
                elif _NODE_ID_PATTERN.fullmatch(header_body):
                    sg_id = header_body
                    sg_title = header_body
                else:
                    sg_title = _clean_label(header_body)
                    sg_id = f'subgraph_{subgraph_counter}'
                subgraph_stack.append((sg_id, sg_title, []))
                continue

            left_group = _parse_node_group(statement, 0)
            if left_group is None:
                continue
            current_nodes, cursor = left_group
            for node_id, node_label, node_shape in current_nodes:
                _register_node(node_id, node_label, node_shape)

            while cursor < len(statement):
                connector = _parse_edge_connector(statement, cursor)
                if connector is None:
                    break
                edge_style, has_arrow, bidirectional, edge_label, after_edge = connector
                right_group = _parse_node_group(statement, after_edge)
                if right_group is None:
                    break
                next_nodes, next_cursor = right_group
                for node_id, node_label, node_shape in next_nodes:
                    _register_node(node_id, node_label, node_shape)
                for src_id, _, _ in current_nodes:
                    for dst_id, _, _ in next_nodes:
                        edges.append(
                            FlowEdge(
                                source=src_id,
                                target=dst_id,
                                label=edge_label,
                                style=edge_style,
                                has_arrow=has_arrow,
                                bidirectional=bidirectional,
                            )
                        )
                current_nodes = next_nodes
                cursor = next_cursor

    while subgraph_stack:
        sg_id, sg_title, sg_nodes = subgraph_stack.pop()
        if sg_nodes:
            completed_subgraphs.append(
                FlowSubgraph(id=sg_id, title=sg_title, node_ids=tuple(sg_nodes))
            )

    if not node_order:
        return None

    subgraph_id_set = {sg.id for sg in completed_subgraphs}
    explicit_node_ids: set[str] = set()
    for sg in completed_subgraphs:
        explicit_node_ids.update(sg.node_ids)

    filtered_node_order = [
        node_id
        for node_id in node_order
        if not (
            node_id in subgraph_id_set
            and node_map[node_id].label == node_id
            and node_map[node_id].shape == 'rect'
            and node_id not in explicit_node_ids
        )
    ]

    final_nodes: list[FlowNode] = []
    for node_id in filtered_node_order:
        node = node_map[node_id]
        override_link = click_links.get(node_id)
        if override_link is not None:
            final_nodes.append(
                FlowNode(
                    id=node.id,
                    label=node.label,
                    shape=node.shape,
                    subgraph_id=node.subgraph_id,
                    ide_link=override_link,
                )
            )
        else:
            final_nodes.append(node)

    return FlowchartDiagram(
        direction=direction,
        nodes=tuple(final_nodes),
        edges=tuple(edges),
        subgraphs=tuple(completed_subgraphs),
    )
