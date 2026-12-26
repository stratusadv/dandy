from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from dandy_ide.domain.discover.links import IdeLink

FlowDirection = Literal['TD', 'LR', 'BT', 'RL']
NodeShape = Literal['rect', 'rounded', 'stadium', 'diamond', 'cylinder', 'circle', 'subroutine']
EdgeStyle = Literal['solid', 'dashed', 'thick']
ParticipantKind = Literal['participant', 'actor']
SequenceLineStyle = Literal['solid', 'dashed']
SequenceArrowKind = Literal['arrow', 'open', 'cross']
SequenceNotePosition = Literal['left', 'right', 'over']
SequenceBlockKind = Literal['loop', 'alt', 'opt', 'par', 'rect']

TextMeasurer = Callable[[str], tuple[int, int]]


@dataclass(frozen=True)
class FlowNode:
    id: str
    label: str
    shape: NodeShape = 'rect'
    subgraph_id: str | None = None
    ide_link: IdeLink | None = None


@dataclass(frozen=True)
class FlowEdge:
    source: str
    target: str
    label: str = ''
    style: EdgeStyle = 'solid'
    has_arrow: bool = True
    bidirectional: bool = False


@dataclass(frozen=True)
class FlowSubgraph:
    id: str
    title: str
    node_ids: tuple[str, ...]


@dataclass(frozen=True)
class FlowchartDiagram:
    direction: FlowDirection
    nodes: tuple[FlowNode, ...]
    edges: tuple[FlowEdge, ...]
    subgraphs: tuple[FlowSubgraph, ...] = ()


@dataclass(frozen=True)
class SequenceParticipant:
    id: str
    label: str
    kind: ParticipantKind = 'participant'
    ide_link: IdeLink | None = None


@dataclass(frozen=True)
class SequenceMessage:
    sender: str
    receiver: str
    label: str
    style: SequenceLineStyle = 'solid'
    arrow: SequenceArrowKind = 'arrow'
    activate_target: bool = False
    deactivate_source: bool = False


@dataclass(frozen=True)
class SequenceNote:
    participant_ids: tuple[str, ...]
    position: SequenceNotePosition
    text: str


@dataclass(frozen=True)
class SequenceSection:
    label: str
    event_index: int


@dataclass(frozen=True)
class SequenceBlock:
    kind: SequenceBlockKind
    label: str
    start_event: int
    end_event: int
    sections: tuple[SequenceSection, ...] = ()


@dataclass(frozen=True)
class SequenceActivationSpan:
    participant_id: str
    start_event: int
    end_event: int
    depth: int = 0


SequenceEvent = SequenceMessage | SequenceNote


@dataclass(frozen=True)
class SequenceDiagram:
    participants: tuple[SequenceParticipant, ...]
    events: tuple[SequenceEvent, ...]
    blocks: tuple[SequenceBlock, ...] = ()
    activations: tuple[SequenceActivationSpan, ...] = ()


ParsedDiagram = FlowchartDiagram | SequenceDiagram


@dataclass(frozen=True)
class DiagramPoint:
    x: float
    y: float


@dataclass(frozen=True)
class DiagramRect:
    x: float
    y: float
    width: float
    height: float

    @property
    def left(self) -> float:
        return self.x

    @property
    def top(self) -> float:
        return self.y

    @property
    def right(self) -> float:
        return self.x + self.width

    @property
    def bottom(self) -> float:
        return self.y + self.height

    @property
    def center_x(self) -> float:
        return self.x + self.width * 0.5

    @property
    def center_y(self) -> float:
        return self.y + self.height * 0.5


@dataclass(frozen=True)
class LaidOutFlowNode:
    node: FlowNode
    rect: DiagramRect
    label_lines: tuple[str, ...]


@dataclass(frozen=True)
class LaidOutFlowEdge:
    edge: FlowEdge
    points: tuple[DiagramPoint, ...]
    label_lines: tuple[str, ...] = ()
    label_rect: DiagramRect | None = None
    is_back_edge: bool = False


@dataclass(frozen=True)
class LaidOutSubgraph:
    subgraph: FlowSubgraph
    rect: DiagramRect
    title_rect: DiagramRect


@dataclass(frozen=True)
class LaidOutFlowchart:
    direction: FlowDirection
    width: float
    height: float
    nodes: tuple[LaidOutFlowNode, ...]
    edges: tuple[LaidOutFlowEdge, ...]
    subgraphs: tuple[LaidOutSubgraph, ...] = ()


@dataclass(frozen=True)
class LaidOutLifeline:
    participant: SequenceParticipant
    header_rect: DiagramRect
    footer_rect: DiagramRect | None
    label_lines: tuple[str, ...]
    center_x: float
    lifeline_top: float
    lifeline_bottom: float


@dataclass(frozen=True)
class LaidOutActivation:
    participant_id: str
    rect: DiagramRect


@dataclass(frozen=True)
class LaidOutSequenceMessage:
    message: SequenceMessage
    start_x: float
    end_x: float
    y: float
    label_lines: tuple[str, ...]
    label_rect: DiagramRect | None
    is_self: bool = False
    loop_height: float = 0.0
    loop_width: float = 0.0


@dataclass(frozen=True)
class LaidOutSequenceNote:
    note: SequenceNote
    rect: DiagramRect
    label_lines: tuple[str, ...]


@dataclass(frozen=True)
class LaidOutSequenceBlock:
    block: SequenceBlock
    rect: DiagramRect
    header_rect: DiagramRect
    dividers: tuple[tuple[str, float], ...] = ()


@dataclass(frozen=True)
class LaidOutSequence:
    width: float
    height: float
    lifelines: tuple[LaidOutLifeline, ...]
    activations: tuple[LaidOutActivation, ...]
    messages: tuple[LaidOutSequenceMessage, ...]
    notes: tuple[LaidOutSequenceNote, ...]
    blocks: tuple[LaidOutSequenceBlock, ...]


LaidOutDiagram = LaidOutFlowchart | LaidOutSequence
