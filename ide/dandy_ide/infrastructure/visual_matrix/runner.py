from __future__ import annotations

import argparse
import os
from pathlib import Path

import pygame

from dandy_ide.infrastructure.effects.screen_effects import TubeTvCpuEffect, apply_blueprint_cpu
from dandy_ide.infrastructure.effects.ui_shaders import (
    apply_shader_effects_cpu,
    collect_workspace_shader_effects,
)
from dandy_ide.infrastructure.visual_matrix.invariants import check_layout_invariants
from dandy_ide.infrastructure.visual_matrix.models import ScenarioResult, VisualScenario
from dandy_ide.infrastructure.visual_matrix.scenarios import SCENARIOS
from dandy_ide.infrastructure.workspace_renderer import WorkspaceRenderer, layout


def render_scenario(
    scenario: VisualScenario, out_dir: Path, project_root: Path | None = None
) -> ScenarioResult:
    os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
    os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')
    pygame.font.init()

    root = (project_root or Path.cwd()).resolve()
    ctx = scenario.build(root)
    rects = layout(
        scenario.size,
        ctx.ide,
        creating_spec=ctx.creating_spec,
        creating_plan=ctx.creating_plan,
        active_field=ctx.active_field,
        buffer=ctx.buffer,
        discover_draft=ctx.discover_draft,
    )
    violations = tuple(check_layout_invariants(rects, scenario.size))

    surface = pygame.Surface(scenario.size)
    rendered_rects = WorkspaceRenderer(surface).render(
        ctx.ide,
        active_field=ctx.active_field,
        buffer=ctx.buffer,
        cursor=ctx.cursor,
        creating_spec=ctx.creating_spec,
        creating_plan=ctx.creating_plan,
        mouse_pos=ctx.mouse_pos,
        dragging_splitter=ctx.dragging_splitter,
        spec_draft_name=ctx.spec_draft_name,
        spec_draft_end_state=ctx.spec_draft_end_state,
        plan_draft_name=ctx.plan_draft_name,
        plan_draft_state=ctx.plan_draft_state,
        discover_draft=ctx.discover_draft,
        ui_selection=ctx.ui_selection,
    )
    effects = collect_workspace_shader_effects(
        rendered_rects,
        ctx.ide,
        active_field=ctx.active_field,
        buffer=ctx.buffer,
        mouse_pos=ctx.mouse_pos,
        synapse_bolts=ctx.synapse_bolts,
        terminal_climate_temperature=ctx.terminal_climate_temperature,
        data_goblin_snapshot=ctx.data_goblin_snapshot,
        time_seconds=2.4,
    )
    if effects:
        apply_shader_effects_cpu(surface, effects)
    if ctx.ide.settings.blueprint_active:
        apply_blueprint_cpu(
            surface,
            ctx.ide.settings.blueprint,
            scale=ctx.ide.settings.ui_scale,
            light_mode=ctx.ide.theme.is_light,
        )
    tube_level = (
        ctx.ide.settings.tube_tv
        if ctx.ide.settings.tube_tv_active
        else ('normal' if scenario.crt_effect else 'off')
    )
    if tube_level != 'off':
        TubeTvCpuEffect().apply(surface, tube_level, time_seconds=2.4)

    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f'{scenario.name}.png'
    pygame.image.save(surface, str(target))
    return ScenarioResult(
        name=scenario.name, path=target, size=scenario.size, violations=violations
    )


def render_all(
    out_dir: Path, project_root: Path | None = None, names: set[str] | None = None
) -> list[ScenarioResult]:
    results: list[ScenarioResult] = []
    for scenario in SCENARIOS:
        if names is not None and scenario.name not in names:
            continue
        results.append(render_scenario(scenario, out_dir, project_root=project_root))
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Render the Dandy IDE visual verification matrix.')
    parser.add_argument(
        '--out',
        type=Path,
        default=Path.cwd() / 'screenshots' / 'matrix',
        help='Output directory for PNG captures (default: screenshots/matrix)',
    )
    parser.add_argument(
        '--only', nargs='*', default=None, help='Optional subset of scenario names to render'
    )
    args = parser.parse_args(argv)
    names = set(args.only) if args.only else None
    results = render_all(args.out, names=names)
    pygame.quit()

    failures = [r for r in results if r.violations]
    for r in results:
        status = 'OK' if not r.violations else f'FAIL ({len(r.violations)})'
        print(f'[{status}] {r.name} ({r.size[0]}x{r.size[1]}) -> {r.path}')
        for v in r.violations:
            print(f'    - {v}')
    print(f'\nRendered {len(results)} scenarios ({len(failures)} with layout violations).')
    return 1 if failures else 0
