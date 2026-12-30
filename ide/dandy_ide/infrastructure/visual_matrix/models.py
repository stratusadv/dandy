from __future__ import annotations

from dataclasses import dataclass

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from dandy_ide.application.ide_service import IdeService
    from dandy_ide.domain.text.ui_selection import UiTextSelection
    from dandy_ide.infrastructure.effects.ambient.data_goblin import DataGoblinSnapshot
    from dandy_ide.infrastructure.effects.ambient.synapse import SynapseBolt
    from pathlib import Path
    from collections.abc import Callable


@dataclass(frozen=True)
class RenderContext:
    ide: IdeService
    active_field: str | None = None
    buffer: str = ''
    cursor: int | None = None
    creating_spec: bool = False
    creating_plan: bool = False
    mouse_pos: tuple[int, int] | None = None
    dragging_splitter: bool = False
    spec_draft_name: str = ''
    spec_draft_end_state: str = ''
    plan_draft_name: str = ''
    plan_draft_state: str = ''
    discover_draft: str = ''
    ui_selection: UiTextSelection | None = None
    synapse_bolts: tuple[SynapseBolt, ...] = ()
    terminal_climate_temperature: float | None = None
    data_goblin_snapshot: DataGoblinSnapshot | None = None


@dataclass(frozen=True)
class VisualScenario:
    name: str
    description: str
    build: Callable[[Path], RenderContext]
    size: tuple[int, int] = (1440, 900)
    crt_effect: bool = False


@dataclass(frozen=True)
class ScenarioResult:
    name: str
    path: Path
    size: tuple[int, int]
    violations: tuple[str, ...]
