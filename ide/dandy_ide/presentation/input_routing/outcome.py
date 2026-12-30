from dataclasses import dataclass

PAGE_SCROLL_VIEWPORT_FRACTION = 0.60


def page_step_for_capacity(visible_capacity: float, *, minimum: int = 3) -> int:
    """Return the discrete row/line jump (~60% of visible viewport capacity) for PageUp/PageDown."""
    return max(minimum, round(max(0.0, float(visible_capacity)) * PAGE_SCROLL_VIEWPORT_FRACTION))


@dataclass(frozen=True)
class QuitRequested:
    pass


@dataclass(frozen=True)
class HandledClick:
    pass


@dataclass(frozen=True)
class ActivateField:
    field: str
    initial: str = ''


@dataclass(frozen=True)
class ClearField:
    cancel_create: str | None = None


@dataclass(frozen=True)
class AppendTypedText:
    text: str


@dataclass(frozen=True)
class DeleteBackward:
    pass


@dataclass(frozen=True)
class DeleteWordBackward:
    pass


@dataclass(frozen=True)
class DeleteForward:
    pass


@dataclass(frozen=True)
class DeleteWordForward:
    pass


@dataclass(frozen=True)
class DeleteToLineStart:
    pass


@dataclass(frozen=True)
class UndoField:
    pass


@dataclass(frozen=True)
class RedoField:
    pass


@dataclass(frozen=True)
class MoveCursor:
    delta: int = 0
    by_word: bool = False
    edge: str | None = None
    extend_selection: bool = False
    vertical_delta: int = 0


@dataclass(frozen=True)
class SelectAllField:
    pass


@dataclass(frozen=True)
class CopyField:
    pass


@dataclass(frozen=True)
class CutField:
    pass


@dataclass(frozen=True)
class PasteField:
    pass


@dataclass(frozen=True)
class CopySurface:
    pass


@dataclass(frozen=True)
class SelectAllSurface:
    pass


@dataclass(frozen=True)
class CopyText:
    text: str
    notice: str = 'Copied to clipboard'


@dataclass(frozen=True)
class StartTextSelectionDrag:
    surface: str
    line_mode: bool = False


@dataclass(frozen=True)
class CommitField:
    pass


@dataclass(frozen=True)
class StartCreateSpec:
    initial_end_state: str = ''
    initial_name: str = ''


@dataclass(frozen=True)
class RemakeSpec:
    pass


@dataclass(frozen=True)
class StartCreatePlan:
    pass


@dataclass(frozen=True)
class StartSplitterDrag:
    pass


@dataclass(frozen=True)
class StartHorizontalScrollDrag:
    pass


@dataclass(frozen=True)
class StartScrollbarDrag:
    target: str
    position: tuple[int, int]


@dataclass(frozen=True)
class StartConsoleSplitterDrag:
    pass


@dataclass(frozen=True)
class StartTerminalDividerDrag:
    divider_index: int


@dataclass(frozen=True)
class StartTerminalSelectionDrag:
    pane_id: str
    anchor_line: int
    anchor_column: int


@dataclass(frozen=True)
class StartImagePanDrag:
    pass


@dataclass(frozen=True)
class StartDiagramPanDrag:
    pass


@dataclass(frozen=True)
class ToggleMaximizeWindow:
    pass


@dataclass(frozen=True)
class ToggleFullScreen:
    pass


@dataclass(frozen=True)
class ScrollActiveView:
    target: str
    delta_steps: float = 0.0
    page_delta: float = 0.0
    edge: str | None = None


@dataclass(frozen=True)
class BeginExploreEdit:
    pass


@dataclass(frozen=True)
class ClickMarkdownLine:
    source_line: int


@dataclass(frozen=True)
class PickImageAttachment:
    target: str


RoutingOutcome = (
    QuitRequested
    | HandledClick
    | ActivateField
    | ClearField
    | AppendTypedText
    | DeleteBackward
    | DeleteWordBackward
    | DeleteForward
    | DeleteWordForward
    | DeleteToLineStart
    | UndoField
    | RedoField
    | MoveCursor
    | SelectAllField
    | CopyField
    | CutField
    | PasteField
    | CopySurface
    | SelectAllSurface
    | CopyText
    | StartTextSelectionDrag
    | CommitField
    | StartCreateSpec
    | RemakeSpec
    | StartCreatePlan
    | StartSplitterDrag
    | StartHorizontalScrollDrag
    | StartScrollbarDrag
    | StartConsoleSplitterDrag
    | StartTerminalDividerDrag
    | StartTerminalSelectionDrag
    | StartImagePanDrag
    | StartDiagramPanDrag
    | ToggleMaximizeWindow
    | ToggleFullScreen
    | ScrollActiveView
    | BeginExploreEdit
    | ClickMarkdownLine
    | PickImageAttachment
    | None
)
