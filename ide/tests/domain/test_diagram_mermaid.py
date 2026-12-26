from dandy_ide.domain.diagram import (
    FlowchartDiagram,
    SequenceDiagram,
    SequenceMessage,
    SequenceNote,
    parse_mermaid,
    parse_mermaid_flowchart,
    parse_mermaid_sequence,
)


def test_parse_flowchart_shapes_edges_subgraphs_and_click_links():
    source = """
    %% Request lifecycle
    flowchart TD
        Start([Receive Request]) --> Parse["parse(payload)"]
        subgraph Application Layer
            Parse --> Valid{Valid?}
            Valid -->|Yes| Store[(SQLite DB)]
            Valid -.->|No| Reject((400 Error))
            Store ==> Done([Return JSON])
        end
        click Parse "ide://file/core/dandy/parser.py#L42"
    """
    diagram = parse_mermaid(source)
    assert isinstance(diagram, FlowchartDiagram)
    assert diagram.direction == 'TD'
    nodes_by_id = {node.id: node for node in diagram.nodes}
    assert set(nodes_by_id) == {'Start', 'Parse', 'Valid', 'Store', 'Reject', 'Done'}
    assert nodes_by_id['Start'].shape == 'stadium'
    assert nodes_by_id['Parse'].label == 'parse(payload)'
    assert nodes_by_id['Parse'].ide_link is not None
    assert nodes_by_id['Parse'].ide_link.target == 'core/dandy/parser.py'
    assert nodes_by_id['Parse'].ide_link.line == 42
    assert nodes_by_id['Valid'].shape == 'diamond'
    assert nodes_by_id['Store'].shape == 'cylinder'
    assert nodes_by_id['Reject'].shape == 'circle'
    assert len(diagram.subgraphs) == 1
    assert diagram.subgraphs[0].title == 'Application Layer'
    assert set(diagram.subgraphs[0].node_ids) == {'Parse', 'Valid', 'Store', 'Reject', 'Done'}

    edges = {(edge.source, edge.target): edge for edge in diagram.edges}
    assert edges[('Valid', 'Store')].label == 'Yes'
    assert edges[('Valid', 'Store')].style == 'solid'
    assert edges[('Valid', 'Reject')].label == 'No'
    assert edges[('Valid', 'Reject')].style == 'dashed'
    assert edges[('Store', 'Done')].style == 'thick'


def test_parse_flowchart_chains_ampersands_inline_labels_and_tb_alias():
    source = """
    graph TB
        A[Input] -- validates --> B(Worker) & C(Audit)
        B <--> C
        my-service-->db-store
        db-store-.->my-service
        style A fill:#f00
        classDef ok fill:#0f0
    """
    diagram = parse_mermaid_flowchart(source)
    assert diagram is not None
    assert diagram.direction == 'TD'
    pairs = [(edge.source, edge.target, edge.label, edge.bidirectional) for edge in diagram.edges]
    assert ('A', 'B', 'validates', False) in pairs
    assert ('A', 'C', 'validates', False) in pairs
    assert ('B', 'C', '', True) in pairs
    assert ('my-service', 'db-store', '', False) in pairs
    assert ('db-store', 'my-service', '', False) in pairs


def test_parse_flowchart_auto_extracts_file_line_reference_in_label():
    source = """
    flowchart LR
        A["Check runner.py:18"] --> B[Done]
    """
    diagram = parse_mermaid(source)
    assert isinstance(diagram, FlowchartDiagram)
    assert diagram.nodes[0].ide_link is not None
    assert diagram.nodes[0].ide_link.target == 'runner.py'
    assert diagram.nodes[0].ide_link.line == 18


def test_parse_sequence_participants_messages_blocks_notes_and_activations():
    source = """
    sequenceDiagram
        autonumber
        actor User as Developer
        participant IDE as Discover Panel
        participant Agent as IdeDiscoverAgent
        User->>+IDE: Ask for flow
        IDE->>+Agent: run_turn()
        Agent->>Agent: Inspect files
        Note over IDE,Agent: Strictly read-only
        alt Cached answer
            Agent-->>IDE: Stream summary
        else Needs research
            Agent-->>-IDE: Synthesized reply
        end
        IDE-->>-User: Render diagram
    """
    diagram = parse_mermaid(source)
    assert isinstance(diagram, SequenceDiagram)
    assert [p.id for p in diagram.participants] == ['User', 'IDE', 'Agent']
    assert diagram.participants[0].kind == 'actor'
    assert diagram.participants[0].label == 'Developer'
    assert diagram.participants[1].label == 'Discover Panel'

    messages = [event for event in diagram.events if isinstance(event, SequenceMessage)]
    notes = [event for event in diagram.events if isinstance(event, SequenceNote)]
    assert len(messages) == 6
    assert messages[0].label == '1. Ask for flow'
    assert messages[2].sender == 'Agent'
    assert messages[2].receiver == 'Agent'
    assert messages[3].style == 'dashed'
    assert len(notes) == 1
    assert notes[0].participant_ids == ('IDE', 'Agent')
    assert notes[0].position == 'over'

    assert len(diagram.blocks) == 1
    alt_block = diagram.blocks[0]
    assert alt_block.kind == 'alt'
    assert alt_block.label == 'Cached answer'
    assert len(alt_block.sections) == 1
    assert alt_block.sections[0].label == 'Needs research'
    assert len(diagram.activations) == 2


def test_parse_flowchart_subgraph_edges_do_not_create_fake_nodes():
    source = """
    flowchart TD
        subgraph L3["application/ — use cases"]
            Agent[Agent] --> Bot[Bot]
        end
        subgraph L2["domain/ — pure policy"]
            Intel[BaseIntel]
            Tool[BaseTool]
        end
        subgraph L4["infrastructure/ — adapters"]
            Http[HttpConnector]
        end
        L3 --> L2
        L4 -.->|TYPE_CHECKING only| L3
    """
    diagram = parse_mermaid(source)
    assert isinstance(diagram, FlowchartDiagram)
    node_ids = {node.id for node in diagram.nodes}
    assert node_ids == {'Agent', 'Bot', 'Intel', 'Tool', 'Http'}
    assert 'L3' not in node_ids
    assert 'L2' not in node_ids
    assert 'L4' not in node_ids
    edge_pairs = {(edge.source, edge.target) for edge in diagram.edges}
    assert ('L3', 'L2') in edge_pairs
    assert ('L4', 'L3') in edge_pairs


def test_parse_mermaid_returns_none_for_unsupported_or_empty_diagrams():
    assert parse_mermaid('') is None
    assert (
        parse_mermaid('gantt\n    title Plan\n    section A\n    Task :a1, 2025-01-01, 5d') is None
    )
    assert parse_mermaid('classDiagram\n    Animal <|-- Duck') is None
    assert parse_mermaid_flowchart('flowchart TD\n    %% empty') is None
    assert parse_mermaid_sequence('sequenceDiagram\n    participant A') is None
