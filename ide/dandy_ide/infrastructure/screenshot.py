import os
from pathlib import Path

import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.infrastructure.scale import DEFAULT_WINDOW_SIZE
from dandy_ide.infrastructure.effects.screen_effects import TubeTvCpuEffect, apply_blueprint_cpu
from dandy_ide.infrastructure.effects.ui_shaders import (
    apply_shader_effects_cpu,
    collect_workspace_shader_effects,
)
from dandy_ide.infrastructure.workspace_renderer import WorkspaceRenderer


def capture_workspace(
    ide: IdeService,
    path: str | Path,
    size: tuple[int, int] = DEFAULT_WINDOW_SIZE,
    crt_effect: bool | None = None,
    active_field: str | None = None,
    buffer: str = '',
    creating_spec: bool = False,
    creating_plan: bool = False,
    mouse_pos: tuple[int, int] | None = None,
    dragging_splitter: bool = False,
) -> Path:
    os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
    pygame.font.init()
    surface = pygame.Surface(size)
    rendered_rects = WorkspaceRenderer(surface).render(
        ide,
        active_field=active_field,
        buffer=buffer,
        creating_spec=creating_spec,
        creating_plan=creating_plan,
        mouse_pos=mouse_pos,
        dragging_splitter=dragging_splitter,
    )
    effects = collect_workspace_shader_effects(
        rendered_rects, ide, active_field=active_field, buffer=buffer, mouse_pos=mouse_pos
    )
    if effects:
        apply_shader_effects_cpu(surface, effects)
    if ide.settings.blueprint_active:
        apply_blueprint_cpu(
            surface,
            ide.settings.blueprint,
            scale=ide.settings.ui_scale,
            light_mode=ide.theme.is_light,
        )
    tube_level = (
        ('normal' if crt_effect else 'off') if crt_effect is not None else ide.settings.tube_tv
    )
    if tube_level != 'off':
        TubeTvCpuEffect().apply(surface, tube_level)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    pygame.image.save(surface, str(target))
    return target
