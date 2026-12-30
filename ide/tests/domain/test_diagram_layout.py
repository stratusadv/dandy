from dandy_ide.domain.diagram import (
    DiagramRect,
    FlowchartDiagram,
    LaidOutFlowchart,
    LaidOutSequence,
    SequenceDiagram,
    layout_diagram,
    parse_mermaid,
)


def _fixed_measure(text: str) -> tuple[int, int]:
    return (max(8, len(text) * 7), 14)


def _rects_overlap(first: DiagramRect, second: DiagramRect) -> bool:
    return not (
        first.right <= second.left
        or second.right <= first.left
        or first.bottom <= second.top
        or second.bottom <= first.top
    )


def test_layout_flowchart_td_places_ranks_vertically_without_node_overlaps():
    diagram = parse_mermaid(
        """
        flowchart TD
            A([Start]) --> B[Parse Input]
            B --> C{Valid?}
            C -->|Yes| D[(Save DB)]
            C -->|No| E[Return Error]
            D --> F([Done])
            E --> F
        """
    )
    assert isinstance(diagram, FlowchartDiagram)
    laid_out = layout_diagram(diagram, _fixed_measure)
    assert isinstance(laid_out, LaidOutFlowchart)
    assert laid_out.width > 100
    assert laid_out.height > 100

    rects = {item.node.id: item.rect for item in laid_out.nodes}
    assert rects['A'].center_y < rects['B'].center_y < rects['C'].center_y
    assert rects['C'].center_y < rects['D'].center_y < rects['F'].center_y

    node_rects = list(rects.values())
    for first_index, first_rect in enumerate(node_rects):
        for second_rect in node_rects[first_index + 1 :]:
            assert not _rects_overlap(first_rect, second_rect)


def test_layout_flowchart_lr_and_cycles_route_back_edges_cleanly():
    diagram = parse_mermaid(
        """
        flowchart LR
            A[Request] --> B[Validate]
            B --> C{Retry?}
            C -->|Yes| B
            C -->|No| D[Respond]
            D --> D
        """
    )
    assert isinstance(diagram, FlowchartDiagram)
    laid_out = layout_diagram(diagram, _fixed_measure)
    assert isinstance(laid_out, LaidOutFlowchart)

    rects = {item.node.id: item.rect for item in laid_out.nodes}
    assert rects['A'].center_x < rects['B'].center_x < rects['C'].center_x < rects['D'].center_x

    back_edges = [edge for edge in laid_out.edges if edge.is_back_edge]
    assert len(back_edges) == 1
    assert len(back_edges[0].points) == 4

    self_loop = next(edge for edge in laid_out.edges if edge.edge.source == edge.edge.target)
    assert len(self_loop.points) == 4


def test_layout_flowchart_subgraphs_enclose_member_nodes():
    diagram = parse_mermaid(
        """
        flowchart TD
            Start([CLI]) --> Parse
            subgraph Core Engine
                Parse[Parser] --> Plan[Planner]
            end
            Plan --> Output([Result])
        """
    )
    assert isinstance(diagram, FlowchartDiagram)
    laid_out = layout_diagram(diagram, _fixed_measure)
    assert isinstance(laid_out, LaidOutFlowchart)
    assert len(laid_out.subgraphs) == 1
    sg_rect = laid_out.subgraphs[0].rect
    rects = {item.node.id: item.rect for item in laid_out.nodes}
    for member_id in ('Parse', 'Plan'):
        member_rect = rects[member_id]
        assert sg_rect.left <= member_rect.left
        assert sg_rect.right >= member_rect.right
        assert sg_rect.top <= member_rect.top
        assert sg_rect.bottom >= member_rect.bottom


def test_layout_flowchart_compound_subgraphs_never_overlap_and_wrap_wide_layers():
    diagram = parse_mermaid(
        """
        flowchart TD
            subgraph L3["application/ — use cases"]
                Coding[coding/ CodingAgent] --> Agent[agent/ Agent]
                Agent --> Bot[bot/ Bot]
                Bot --> LlmSvc[llm/ LlmService]
                Bot --> ToolSvc[tool/ ToolService]
            end
            subgraph L4["infrastructure/ — adapters"]
                LlmConn[llm/ LlmConnector] --> Http[http/ HttpConnector]
                Cache[cache/ SqliteCache]
                Future[future/ DaemonThreadPool]
            end
            subgraph L2["domain/ — pure policy"]
                D1[intel/ BaseIntel]
                D2[message/ Message]
                D3[prompt/ Prompt]
                D4[tool/ BaseTool]
                D5[guard/ GuardChain]
                D6[skill/ BaseSkill]
                D7[tokens/ estimate]
                D8[request/ LlmOptions]
            end
            subgraph L1["shared/ — shared kernel"]
                S1[settings/ DandySettings]
                S2[paths.py]
                S3[cancellation.py]
                S4[context.py]
                S5[exceptions.py]
                S6[service/ ABCs]
            end
            LlmSvc --> LlmConn
            L3 --> L2
            L2 --> L1
            L4 -.->|TYPE_CHECKING only| L3
        """
    )
    assert isinstance(diagram, FlowchartDiagram)
    laid_out = layout_diagram(diagram, _fixed_measure)
    assert isinstance(laid_out, LaidOutFlowchart)
    assert len(laid_out.subgraphs) == 4
    sg_rects = [sg.rect for sg in laid_out.subgraphs]
    for first_index, first_rect in enumerate(sg_rects):
        for second_rect in sg_rects[first_index + 1 :]:
            assert not _rects_overlap(first_rect, second_rect)
    for edge in laid_out.edges:
        for idx in range(len(edge.points) - 1):
            p0, p1 = edge.points[idx], edge.points[idx + 1]
            assert abs(p0.x - p1.x) < 1.0 or abs(p0.y - p1.y) < 1.0


def test_layout_flowchart_verbose_edge_labels_never_overlap_nodes_or_each_other():
    diagram = parse_mermaid(
        """
        flowchart TD
            Browser["Browser / embed iframe"] -->|HTTP 8500| Web["web-app (Django + /agents/api/)"]
            Web -->|poll messages/?after=| Browser
            Web -->|"INSERT request row (add_request) -> session=processing"| DB[("Postgres postgres-web session_session, message_message")]
            DB -->|SELECT new rows| Web
            Web -->|"presigned GET (302)"| S3[("S3 bucket storage")]
            Agent["agent container(s) manage.py run_agent_loop (AGENT_REPLICAS, no ports)"] -->|"claim_next_request FOR UPDATE SKIP LOCKED + lease"| DB
            Agent -->|"response + block rows, status=complete, release_claim (one commit)"| DB
            Agent -->|"one chat completion per turn AI_API_HOST=http://gateway:8002"| GW["gateway (FastAPI)"]
            Agent -->|"read/write files over S3 API"| S3
            Agent -->|"connector HTTP (GitHub, Jira..)"| Ext["3rd-party APIs"]
            GW --> Vllm["vLLM upstream(s)"]
        """
    )
    assert isinstance(diagram, FlowchartDiagram)
    laid_out = layout_diagram(diagram, _fixed_measure)
    assert isinstance(laid_out, LaidOutFlowchart)
    node_rects = [item.rect for item in laid_out.nodes]
    label_rects = [edge.label_rect for edge in laid_out.edges if edge.label_rect is not None]
    assert len(label_rects) >= 8
    for label_rect in label_rects:
        for node_rect in node_rects:
            assert not _rects_overlap(label_rect, node_rect)
    for first_idx, first_label in enumerate(label_rects):
        for second_label in label_rects[first_idx + 1 :]:
            assert not _rects_overlap(first_label, second_label)


def test_layout_sequence_orders_lifelines_expands_for_labels_and_places_blocks():
    diagram = parse_mermaid(
        """
        sequenceDiagram
            actor User
            participant API as Gateway API
            participant DB as Primary Store
            User->>+API: POST /v1/specs with very descriptive payload
            API->>+DB: INSERT INTO specs
            Note over API,DB: Transactional write
            alt Success
                DB-->>-API: 201 Created
            else Conflict
                DB-->>API: 409 Conflict
            end
            API-->>-User: Response
        """
    )
    assert isinstance(diagram, SequenceDiagram)
    laid_out = layout_diagram(diagram, _fixed_measure)
    assert isinstance(laid_out, LaidOutSequence)
    assert len(laid_out.lifelines) == 3
    assert (
        laid_out.lifelines[0].center_x
        < laid_out.lifelines[1].center_x
        < laid_out.lifelines[2].center_x
    )
    assert laid_out.lifelines[0].footer_rect is not None
    assert len(laid_out.blocks) == 1
    assert len(laid_out.blocks[0].dividers) == 1
    assert len(laid_out.notes) == 1
    assert len(laid_out.activations) == 2

    message_ys = [msg.y for msg in laid_out.messages]
    assert message_ys == sorted(message_ys)
    assert laid_out.width > 200
    assert laid_out.height > 200


def _segment_intersects_rect(p0, p1, rect: DiagramRect, pad: float = 1.0) -> bool:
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


def test_layout_flowchart_multi_bypass_edges_clear_all_nodes_and_labels():
    diagram = parse_mermaid(
        """
        flowchart TD
            Decree(("You: decree")) -->|mine zone| Dig[Dig tasks]
            Dig --> Miners[Miners dig]
            Miners --> Stone[(Stone)]
            Stone --> Haulers[Haulers carry]
            Haulers --> Build[Build tasks]
            Decree -->|build zone| Build
            Build --> Builders[Builders place brick]
            Builders -->|off-target by skill| Sway[Imbalance + sway]
            Sway --> Floor{Floor slots full?}
            Sway --> King{King reign timer?}
            Sway -->|threshold| Topples((Tower topples))
            Floor -->|yes| Room["+room, +pop cap"]
            King -->|dies| Succession["Succession: new hat, new trait"]
            Room --> Goblins[Goblin agents]
            Decree -->|assign hat / advise| Goblins
        """
    )
    assert isinstance(diagram, FlowchartDiagram)
    laid_out = layout_diagram(diagram, _fixed_measure)
    assert isinstance(laid_out, LaidOutFlowchart)

    rects_by_id = {item.node.id: item.rect for item in laid_out.nodes}
    for edge in laid_out.edges:
        for idx in range(len(edge.points) - 1):
            p0, p1 = edge.points[idx], edge.points[idx + 1]
            assert abs(p0.x - p1.x) < 1.0 or abs(p0.y - p1.y) < 1.0
            for node_id, node_rect in rects_by_id.items():
                if node_id in (edge.edge.source, edge.edge.target):
                    continue
                assert not _segment_intersects_rect(p0, p1, node_rect), (
                    f'Edge {edge.edge.source}->{edge.edge.target} intersects node {node_id}'
                )

    node_rects = list(rects_by_id.values())
    label_rects = [
        (edge_idx, edge.label_rect)
        for edge_idx, edge in enumerate(laid_out.edges)
        if edge.label_rect is not None
    ]
    assert len(label_rects) == 7
    for edge_idx, label_rect in label_rects:
        for node_rect in node_rects:
            assert not _rects_overlap(label_rect, node_rect)
        for other_idx, other_edge in enumerate(laid_out.edges):
            if other_idx == edge_idx:
                continue
            for seg_idx in range(len(other_edge.points) - 1):
                assert not _segment_intersects_rect(
                    other_edge.points[seg_idx], other_edge.points[seg_idx + 1], label_rect
                )
    for first_pos, (_idx1, first_label) in enumerate(label_rects):
        for _idx2, second_label in label_rects[first_pos + 1 :]:
            assert not _rects_overlap(first_label, second_label)


def test_layout_flowchart_lr_bypass_edges_clear_intermediate_nodes():
    diagram = parse_mermaid(
        """
        flowchart LR
            A([Start]) --> B[Parse]
            B --> C[Validate]
            C --> D[Store]
            A -->|fast path| D
            A -->|audit| C
        """
    )
    assert isinstance(diagram, FlowchartDiagram)
    laid_out = layout_diagram(diagram, _fixed_measure)
    assert isinstance(laid_out, LaidOutFlowchart)

    rects_by_id = {item.node.id: item.rect for item in laid_out.nodes}
    for edge in laid_out.edges:
        for idx in range(len(edge.points) - 1):
            p0, p1 = edge.points[idx], edge.points[idx + 1]
            assert abs(p0.x - p1.x) < 1.0 or abs(p0.y - p1.y) < 1.0
            for node_id, node_rect in rects_by_id.items():
                if node_id in (edge.edge.source, edge.edge.target):
                    continue
                assert not _segment_intersects_rect(p0, p1, node_rect)
