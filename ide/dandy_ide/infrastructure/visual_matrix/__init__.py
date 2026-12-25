"""Repeatable visual & layout verification matrix covering every IDE surface.

Run ``just visual`` (or ``python -m dandy_ide.infrastructure.visual_matrix``)
to regenerate PNG captures for all registered scenarios into
``screenshots/matrix/``. ``tests/infrastructure/test_visual_matrix.py`` runs
layout invariant checks and render assertions against every scenario automatically.
"""

from dandy_ide.infrastructure.visual_matrix.invariants import check_layout_invariants
from dandy_ide.infrastructure.visual_matrix.models import (
    RenderContext,
    ScenarioResult,
    VisualScenario,
)
from dandy_ide.infrastructure.visual_matrix.runner import main, render_all, render_scenario
from dandy_ide.infrastructure.visual_matrix.scenarios import SCENARIOS

__all__ = [
    'SCENARIOS',
    'RenderContext',
    'ScenarioResult',
    'VisualScenario',
    'check_layout_invariants',
    'main',
    'render_all',
    'render_scenario',
]
