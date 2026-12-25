from pathlib import Path

import pygame
import pytest

from dandy_ide.infrastructure.visual_matrix import (
    SCENARIOS,
    VisualScenario,
    render_scenario,
)


@pytest.mark.parametrize("scenario", SCENARIOS, ids=[s.name for s in SCENARIOS])
def test_visual_scenario_renders_cleanly_within_layout_invariants(
    scenario: VisualScenario, tmp_path: Path
) -> None:
    result = render_scenario(scenario, tmp_path)
    try:
        assert result.violations == (), (
            f"Layout invariant violations in {scenario.name}: {result.violations}"
        )
        assert result.path.exists()
        assert result.path.stat().st_size > 2_000

        loaded = pygame.image.load(str(result.path))
        assert loaded.get_size() == scenario.size

        samples = {
            loaded.get_at((x, y))[:3]
            for x in range(8, scenario.size[0], max(1, scenario.size[0] // 24))
            for y in range(8, scenario.size[1], max(1, scenario.size[1] // 24))
        }
        assert len(samples) >= 3, f"Rendered frame {scenario.name} appears blank"
    finally:
        pygame.quit()


def test_visual_matrix_names_are_unique() -> None:
    names = [s.name for s in SCENARIOS]
    assert len(names) == len(set(names))
    assert len(SCENARIOS) >= 25
