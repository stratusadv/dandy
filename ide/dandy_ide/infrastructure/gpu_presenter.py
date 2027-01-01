from collections.abc import Sequence
import contextlib
import os
from typing import Protocol

import pygame

from dandy_ide.infrastructure.effects.ambient import (
    AMBIENT_VERTEX_SHADER_SOURCE,
    AUTUMN_BREEZE_FRAGMENT_SHADER_SOURCE,
    CAUSTICS_FRAGMENT_SHADER_SOURCE,
    DATA_GOBLIN_FRAGMENT_SHADER_SOURCE,
    DESK_MOTHS_FRAGMENT_SHADER_SOURCE,
    KOI_POND_FRAGMENT_SHADER_SOURCE,
    SYNAPSE_FRAGMENT_SHADER_SOURCE,
    TERMINAL_CLIMATE_FRAGMENT_SHADER_SOURCE,
    autumn_breeze_bounds,
    autumn_breeze_preset_for_level,
    caustics_preset_for_level,
    data_goblin_bounds,
    data_goblin_preset_for_level,
    desk_moths_bounds,
    desk_moths_preset_for_level,
    expand_synapse_segments,
    koi_pond_bounds,
    koi_pond_preset_for_level,
    pack_data_goblin_uniforms,
    pack_synapse_segments,
    synapse_preset_for_level,
    synapse_segments_bounds,
    synapse_theme_palette,
    terminal_climate_bounds,
    terminal_climate_preset_for_level,
)
from dandy_ide.infrastructure.effects.crt_effect import CrtEffect
from dandy_ide.infrastructure.effects.rain_effect import (
    RAIN_FRAGMENT_SHADER_SOURCE,
    RAIN_VERTEX_SHADER_SOURCE,
    pack_rain_ledges,
    rain_preset_for_level,
)
from dandy_ide.infrastructure.effects.retro_neon import (
    RETRO_NEON_FRAGMENT_SHADER_SOURCE,
    retro_neon_preset_for_level,
)
from dandy_ide.infrastructure.effects.screen_effects import (
    SCREEN_FRAGMENT_SHADER_SOURCE,
    SCREEN_VERTEX_SHADER_SOURCE,
    TubeTvCpuEffect,
    apply_blueprint_cpu,
    blueprint_mode_code,
    tube_tv_preset_for_level,
)
from dandy_ide.infrastructure.effects.ui_shaders import (
    FLAME_FRAGMENT_SHADER_SOURCE,
    FLAME_VERTEX_SHADER_SOURCE,
    ShaderEffect,
    apply_shader_effects_cpu,
    flame_quad_rect,
    shader_time_seconds,
)

VERTEX_SHADER_SOURCE = SCREEN_VERTEX_SHADER_SOURCE
FRAGMENT_SHADER_SOURCE = SCREEN_FRAGMENT_SHADER_SOURCE


def _resolve_tube_tv_level(tube_tv: str, crt_effect: bool) -> str:
    cleaned = tube_tv.strip().lower()
    if cleaned and cleaned != 'off':
        return cleaned
    return 'normal' if crt_effect else 'off'


class WindowPresenter(Protocol):
    window: pygame.Window
    surface: pygame.Surface

    @property
    def is_gpu_accelerated(self) -> bool: ...

    @property
    def backend_name(self) -> str: ...

    def sync_size(self) -> pygame.Surface: ...

    def present(
        self,
        *,
        crt_effect: bool = False,
        tube_tv: str = 'off',
        blueprint: str = 'off',
        scale: float = 1.0,
        light_mode: bool = False,
        time_seconds: float | None = None,
        effects: Sequence[ShaderEffect] = (),
        upload: bool = True,
    ) -> None: ...

    def release(self) -> None: ...


class CpuWindowPresenter:
    def __init__(
        self,
        title: str,
        size: tuple[int, int],
        *,
        minimum_size: tuple[int, int] | None = None,
        icon: pygame.Surface | None = None,
        hidden: bool = False,
        crt: CrtEffect | None = None,
    ) -> None:
        self.window = pygame.Window(title=title, size=size, resizable=True, hidden=hidden)
        if minimum_size is not None:
            self.window.minimum_size = minimum_size
        if icon is not None:
            self.window.set_icon(icon)
        surface = self.window.get_surface()
        self.surface: pygame.Surface = surface if surface is not None else pygame.Surface(size)
        self._crt = crt if crt is not None else CrtEffect()
        self._tube_tv = TubeTvCpuEffect()

    @property
    def is_gpu_accelerated(self) -> bool:
        return False

    @property
    def backend_name(self) -> str:
        return 'cpu'

    def sync_size(self) -> pygame.Surface:
        surface = self.window.get_surface()
        if surface is not None:
            self.surface = surface
        return self.surface

    def present(
        self,
        *,
        crt_effect: bool = False,
        tube_tv: str = 'off',
        blueprint: str = 'off',
        scale: float = 1.0,
        light_mode: bool = False,
        time_seconds: float | None = None,
        effects: Sequence[ShaderEffect] = (),
        upload: bool = True,
    ) -> None:
        if effects and upload:
            apply_shader_effects_cpu(self.surface, effects)
        if blueprint and blueprint != 'off' and upload:
            apply_blueprint_cpu(self.surface, blueprint, scale=scale, light_mode=light_mode)
        effective_tube = _resolve_tube_tv_level(tube_tv, crt_effect)
        if effective_tube != 'off':
            now = time_seconds if time_seconds is not None else shader_time_seconds()
            self._tube_tv.apply(self.surface, effective_tube, time_seconds=now)
        else:
            self._tube_tv.release()
            self._crt.release()
        self.window.flip()

    def release(self) -> None:
        self._tube_tv.release()
        self._crt.release()


_CHANNEL_COMPONENTS: tuple[str, str, str, str] = ('R', 'G', 'B', 'A')


def surface_texture_swizzle(surface: pygame.Surface) -> str:
    shifts = surface.get_shifts()
    r_index = shifts[0] // 8
    g_index = shifts[1] // 8
    b_index = shifts[2] // 8
    if (
        0 <= r_index < 4
        and 0 <= g_index < 4
        and 0 <= b_index < 4
        and len({r_index, g_index, b_index}) == 3
    ):
        return (
            f'{_CHANNEL_COMPONENTS[r_index]}'
            f'{_CHANNEL_COMPONENTS[g_index]}'
            f'{_CHANNEL_COMPONENTS[b_index]}1'
        )
    return 'RGB1'


class OpenGlWindowPresenter:
    def __init__(
        self,
        title: str,
        size: tuple[int, int],
        *,
        minimum_size: tuple[int, int] | None = None,
        icon: pygame.Surface | None = None,
        hidden: bool = False,
    ) -> None:
        import moderngl

        self._moderngl = moderngl
        window: pygame.Window | None = None
        try:
            self._configure_gl_attributes()
            window = pygame.Window(
                title=title, size=size, resizable=True, opengl=True, hidden=hidden
            )
            if minimum_size is not None:
                window.minimum_size = minimum_size
            if icon is not None:
                window.set_icon(icon)
            context = moderngl.create_context(require=330)
            program = context.program(
                vertex_shader=VERTEX_SHADER_SOURCE, fragment_shader=FRAGMENT_SHADER_SOURCE
            )
            vertex_array = context.vertex_array(program, [])
            initial_size = (max(1, int(window.size[0])), max(1, int(window.size[1])))
            surface = pygame.Surface(initial_size, depth=32)
            texture = self._create_texture(
                context, initial_size, swizzle=surface_texture_swizzle(surface)
            )
        except Exception:
            # Declared best-effort boundary (verified-live): OpenGL driver/context failures fall back cleanly to CPU presentation.
            if window is not None:
                with contextlib.suppress(pygame.error):
                    window.destroy()
            raise

        self.window = window
        self._context = context
        self._program = program
        self._program_uniforms: dict[str, object] = {}
        self._vertex_array = vertex_array
        self._effect_programs: dict[str, tuple[object, object, dict[str, object]]] = {}
        self._texture = texture
        self.surface = surface
        self._viewport_size: tuple[int, int] | None = None
        self._cached_rain_ledges_ref: Sequence[tuple[float, float, float, float]] | None = None
        self._cached_rain_packed: tuple[int, bytes] | None = None
        self._program['u_frame'].value = 0
        self._sync_viewport(initial_size)

    _EFFECT_SHADERS: dict[str, tuple[str, str]] = {
        'flame': (FLAME_VERTEX_SHADER_SOURCE, FLAME_FRAGMENT_SHADER_SOURCE),
        'rain': (RAIN_VERTEX_SHADER_SOURCE, RAIN_FRAGMENT_SHADER_SOURCE),
        'desk_moths': (AMBIENT_VERTEX_SHADER_SOURCE, DESK_MOTHS_FRAGMENT_SHADER_SOURCE),
        'caustics': (AMBIENT_VERTEX_SHADER_SOURCE, CAUSTICS_FRAGMENT_SHADER_SOURCE),
        'koi_pond': (AMBIENT_VERTEX_SHADER_SOURCE, KOI_POND_FRAGMENT_SHADER_SOURCE),
        'autumn_breeze': (AMBIENT_VERTEX_SHADER_SOURCE, AUTUMN_BREEZE_FRAGMENT_SHADER_SOURCE),
        'retro_neon': (AMBIENT_VERTEX_SHADER_SOURCE, RETRO_NEON_FRAGMENT_SHADER_SOURCE),
        'synapse': (AMBIENT_VERTEX_SHADER_SOURCE, SYNAPSE_FRAGMENT_SHADER_SOURCE),
        'terminal_climate': (AMBIENT_VERTEX_SHADER_SOURCE, TERMINAL_CLIMATE_FRAGMENT_SHADER_SOURCE),
        'data_goblin': (AMBIENT_VERTEX_SHADER_SOURCE, DATA_GOBLIN_FRAGMENT_SHADER_SOURCE),
    }

    def _get_effect_pipeline(self, key: str) -> tuple[object, object, dict[str, object]]:
        cached = self._effect_programs.get(key)
        if cached is not None:
            return cached
        vertex_shader, fragment_shader = self._EFFECT_SHADERS[key]
        # Dynamic seam: moderngl Context/Program/VertexArray live behind optional runtime import.
        program = self._context.program(  # type: ignore[attr-defined]
            vertex_shader=vertex_shader, fragment_shader=fragment_shader
        )
        vao = self._context.vertex_array(program, [])  # type: ignore[attr-defined]
        uniforms: dict[str, object] = {}
        entry = (program, vao, uniforms)
        self._effect_programs[key] = entry
        return entry

    @staticmethod
    def _set_uniform(
        uniforms: dict[str, object], program: object, name: str, value: object
    ) -> None:
        handle = uniforms.get(name)
        if handle is None:
            handle = program[name]  # type: ignore[index]
            uniforms[name] = handle
        handle.value = value  # type: ignore[attr-defined]

    @staticmethod
    def _write_uniform(
        uniforms: dict[str, object], program: object, name: str, payload: bytes
    ) -> None:
        handle = uniforms.get(name)
        if handle is None:
            handle = program[name]  # type: ignore[index]
            uniforms[name] = handle
        handle.write(payload)  # type: ignore[attr-defined]

    def _apply_scissor(
        self, rect: pygame.Rect | None, *, scale_x: float, scale_y: float, win_w: int, win_h: int
    ) -> bool:
        if rect is None:
            self._context.scissor = None
            return True
        scissor_x = max(0, min(win_w, round(rect.left * scale_x)))
        scissor_right = max(0, min(win_w, round(rect.right * scale_x)))
        scissor_top = max(0, min(win_h, round(rect.top * scale_y)))
        scissor_bottom = max(0, min(win_h, round(rect.bottom * scale_y)))
        scissor_w = scissor_right - scissor_x
        scissor_h = scissor_bottom - scissor_top
        if scissor_w <= 0 or scissor_h <= 0:
            return False
        scissor_y = max(0, win_h - scissor_bottom)
        self._context.scissor = (scissor_x, scissor_y, scissor_w, scissor_h)
        return True

    @staticmethod
    def _configure_gl_attributes() -> None:
        try:
            pygame.display.gl_set_attribute(pygame.GL_CONTEXT_MAJOR_VERSION, 3)
            pygame.display.gl_set_attribute(pygame.GL_CONTEXT_MINOR_VERSION, 3)
            pygame.display.gl_set_attribute(
                pygame.GL_CONTEXT_PROFILE_MASK, pygame.GL_CONTEXT_PROFILE_CORE
            )
            pygame.display.gl_set_attribute(pygame.GL_DOUBLEBUFFER, 1)
        except pygame.error:
            pass

    def _create_texture(
        self, context: object, size: tuple[int, int], *, swizzle: str = 'RGB1'
    ) -> object:
        # Dynamic seam: moderngl Context/Texture types stay behind optional runtime import.
        texture = context.texture(size, 4)  # type: ignore[attr-defined]
        texture.swizzle = swizzle
        texture.filter = (self._moderngl.NEAREST, self._moderngl.NEAREST)
        texture.repeat_x = False
        texture.repeat_y = False
        return texture

    def _sync_viewport(self, size: tuple[int, int]) -> None:
        # measured: moderngl caches screen.size at context creation and never updates it on
        # SDL window resize, so viewport must be set from the live window size after screen.use().
        clamped = (max(1, size[0]), max(1, size[1]))
        if self._viewport_size == clamped:
            return
        viewport = (0, 0, clamped[0], clamped[1])
        self._context.screen.use()
        self._context.screen.viewport = viewport
        self._context.viewport = viewport
        self._viewport_size = clamped

    @property
    def is_gpu_accelerated(self) -> bool:
        return True

    @property
    def backend_name(self) -> str:
        return 'opengl'

    def sync_size(self) -> pygame.Surface:
        current_size = (max(1, int(self.window.size[0])), max(1, int(self.window.size[1])))
        if current_size != self.surface.get_size():
            self.surface = pygame.Surface(current_size, depth=32)
            self._texture.release()  # type: ignore[attr-defined]
            self._texture = self._create_texture(
                self._context, current_size, swizzle=surface_texture_swizzle(self.surface)
            )
            self._viewport_size = None
        self._sync_viewport(current_size)
        return self.surface

    def present(
        self,
        *,
        crt_effect: bool = False,
        tube_tv: str = 'off',
        blueprint: str = 'off',
        scale: float = 1.0,
        light_mode: bool = False,
        time_seconds: float | None = None,
        effects: Sequence[ShaderEffect] = (),
        upload: bool = True,
    ) -> None:
        current_size = self.surface.get_size()
        window_size = (max(1, int(self.window.size[0])), max(1, int(self.window.size[1])))
        self._sync_viewport(window_size)
        if upload:
            # measured: zero-copy 32-bit surface buffer upload eliminates ~8-14ms/frame of CPU RGB tobytes copying.
            if self.surface.get_bytesize() == 4 and self.surface.get_pitch() == current_size[0] * 4:
                self._texture.write(self.surface.get_buffer())  # type: ignore[attr-defined]
            else:
                pixel_bytes = pygame.image.tobytes(self.surface, 'RGBA')
                self._texture.swizzle = 'RGB1'
                self._texture.write(pixel_bytes)  # type: ignore[attr-defined]
        self._context.disable(self._moderngl.BLEND)
        self._texture.use(location=0)  # type: ignore[attr-defined]
        now = time_seconds if time_seconds is not None else shader_time_seconds()
        effective_tube = _resolve_tube_tv_level(tube_tv, crt_effect)
        tube_preset = tube_tv_preset_for_level(effective_tube)
        screen_u = self._program_uniforms
        self._set_uniform(
            screen_u,
            self._program,
            'u_resolution',
            (float(current_size[0]), float(current_size[1])),
        )
        self._set_uniform(screen_u, self._program, 'u_time', float(now))
        self._set_uniform(screen_u, self._program, 'u_scale', float(scale))
        self._set_uniform(screen_u, self._program, 'u_is_light', 1 if light_mode else 0)
        self._set_uniform(
            screen_u, self._program, 'u_blueprint_mode', int(blueprint_mode_code(blueprint))
        )
        if tube_preset is not None:
            self._set_uniform(screen_u, self._program, 'u_crt', 1)
            self._set_uniform(screen_u, self._program, 'u_tube_curve', float(tube_preset.curvature))
            self._set_uniform(
                screen_u, self._program, 'u_tube_corner', float(tube_preset.corner_radius)
            )
            self._set_uniform(screen_u, self._program, 'u_tube_pad', float(tube_preset.bezel_pad))
            self._set_uniform(screen_u, self._program, 'u_tube_chroma', float(tube_preset.chroma))
            self._set_uniform(
                screen_u, self._program, 'u_tube_scanline', float(tube_preset.scanline)
            )
            self._set_uniform(screen_u, self._program, 'u_tube_bloom', float(tube_preset.bloom))
            self._set_uniform(
                screen_u, self._program, 'u_tube_vignette', float(tube_preset.vignette)
            )
            self._set_uniform(screen_u, self._program, 'u_tube_glint', float(tube_preset.glint))
            self._set_uniform(screen_u, self._program, 'u_tube_jitter', float(tube_preset.jitter))
            self._set_uniform(screen_u, self._program, 'u_tube_warmth', float(tube_preset.warmth))
        else:
            self._set_uniform(screen_u, self._program, 'u_crt', 0)
        self._vertex_array.render(self._moderngl.TRIANGLES, vertices=3)
        if effects:
            self._render_effects(effects, current_size)
        self.window.flip()

    def _render_effects(self, effects: Sequence[ShaderEffect], resolution: tuple[int, int]) -> None:
        self._context.enable(self._moderngl.BLEND)
        self._context.blend_func = (self._moderngl.SRC_ALPHA, self._moderngl.ONE_MINUS_SRC_ALPHA)
        res = (float(resolution[0]), float(resolution[1]))
        win_w, win_h = self._viewport_size or resolution
        scale_x = win_w / max(1.0, float(resolution[0]))
        scale_y = win_h / max(1.0, float(resolution[1]))
        for effect in effects:
            if effect.kind == 'caustics':
                preset = caustics_preset_for_level(effect.level)
                if preset is None:
                    continue
                caustics_program, caustics_vao, caustics_u = self._get_effect_pipeline('caustics')
                self._context.scissor = None
                self._set_uniform(caustics_u, caustics_program, 'u_resolution', res)
                self._set_uniform(caustics_u, caustics_program, 'u_time', float(effect.time))
                self._set_uniform(caustics_u, caustics_program, 'u_scale', float(effect.scale))
                self._set_uniform(
                    caustics_u, caustics_program, 'u_is_light', 1 if effect.light_mode else 0
                )
                self._set_uniform(
                    caustics_u, caustics_program, 'u_intensity', float(preset.intensity)
                )
                self._set_uniform(caustics_u, caustics_program, 'u_speed', float(preset.speed))
                caustics_vao.render(self._moderngl.TRIANGLES, vertices=3)  # type: ignore[attr-defined]
                continue
            if effect.kind == 'autumn_breeze':
                preset = autumn_breeze_preset_for_level(effect.level)
                if preset is None or preset.count <= 0:
                    continue
                bounds = autumn_breeze_bounds(
                    level=effect.level,
                    time_seconds=float(effect.time),
                    resolution=resolution,
                    scale=float(effect.scale),
                )
                if bounds is None or not self._apply_scissor(
                    bounds, scale_x=scale_x, scale_y=scale_y, win_w=win_w, win_h=win_h
                ):
                    continue
                breeze_program, breeze_vao, breeze_u = self._get_effect_pipeline('autumn_breeze')
                self._set_uniform(breeze_u, breeze_program, 'u_resolution', res)
                self._set_uniform(breeze_u, breeze_program, 'u_time', float(effect.time))
                self._set_uniform(breeze_u, breeze_program, 'u_scale', float(effect.scale))
                self._set_uniform(
                    breeze_u, breeze_program, 'u_is_light', 1 if effect.light_mode else 0
                )
                self._set_uniform(breeze_u, breeze_program, 'u_count', int(preset.count))
                self._set_uniform(breeze_u, breeze_program, 'u_opacity', float(preset.opacity))
                self._set_uniform(breeze_u, breeze_program, 'u_speed', float(preset.speed))
                self._set_uniform(breeze_u, breeze_program, 'u_wind', float(preset.wind))
                self._set_uniform(breeze_u, breeze_program, 'u_size', float(preset.size))
                breeze_vao.render(self._moderngl.TRIANGLES, vertices=3)  # type: ignore[attr-defined]
                continue
            if effect.kind == 'koi_pond':
                preset = koi_pond_preset_for_level(effect.level)
                if preset is None:
                    continue
                bounds = koi_pond_bounds(
                    level=effect.level,
                    time_seconds=float(effect.time),
                    resolution=resolution,
                    scale=float(effect.scale),
                )
                if bounds is None or not self._apply_scissor(
                    bounds, scale_x=scale_x, scale_y=scale_y, win_w=win_w, win_h=win_h
                ):
                    continue
                koi_program, koi_vao, koi_u = self._get_effect_pipeline('koi_pond')
                self._set_uniform(koi_u, koi_program, 'u_resolution', res)
                self._set_uniform(koi_u, koi_program, 'u_time', float(effect.time))
                self._set_uniform(koi_u, koi_program, 'u_scale', float(effect.scale))
                self._set_uniform(koi_u, koi_program, 'u_is_light', 1 if effect.light_mode else 0)
                self._set_uniform(koi_u, koi_program, 'u_count', int(preset.count))
                self._set_uniform(koi_u, koi_program, 'u_opacity', float(preset.opacity))
                self._set_uniform(koi_u, koi_program, 'u_speed', float(preset.speed))
                koi_vao.render(self._moderngl.TRIANGLES, vertices=3)  # type: ignore[attr-defined]
                continue
            if effect.kind == 'retro_neon':
                preset = retro_neon_preset_for_level(effect.level)
                if preset is None:
                    continue
                retro_neon_program, retro_neon_vao, neon_u = self._get_effect_pipeline('retro_neon')
                self._context.scissor = None
                fr = effect.focus_rect
                focus_vec = (
                    (float(fr.x), float(fr.y), float(fr.width), float(fr.height))
                    if fr is not None
                    else (0.0, 0.0, 0.0, 0.0)
                )
                self._set_uniform(neon_u, retro_neon_program, 'u_resolution', res)
                self._set_uniform(neon_u, retro_neon_program, 'u_time', float(effect.time))
                self._set_uniform(neon_u, retro_neon_program, 'u_scale', float(effect.scale))
                self._set_uniform(
                    neon_u, retro_neon_program, 'u_is_light', 1 if effect.light_mode else 0
                )
                self._set_uniform(
                    neon_u, retro_neon_program, 'u_intensity', float(preset.intensity)
                )
                self._set_uniform(neon_u, retro_neon_program, 'u_speed', float(preset.speed))
                self._set_uniform(neon_u, retro_neon_program, 'u_mode', int(preset.mode))
                self._set_uniform(neon_u, retro_neon_program, 'u_focus_rect', focus_vec)
                retro_neon_vao.render(self._moderngl.TRIANGLES, vertices=3)  # type: ignore[attr-defined]
                continue
            if effect.kind == 'rain':
                preset = rain_preset_for_level(effect.level)
                if preset is None:
                    continue
                rain_program, rain_vao, rain_u = self._get_effect_pipeline('rain')
                self._context.scissor = None
                if (
                    self._cached_rain_packed is not None
                    and self._cached_rain_ledges_ref is effect.ledges
                ):
                    ledge_count, packed_ledges = self._cached_rain_packed
                else:
                    ledge_count, packed_ledges = pack_rain_ledges(effect.ledges)
                    self._cached_rain_ledges_ref = effect.ledges
                    self._cached_rain_packed = (ledge_count, packed_ledges)
                self._set_uniform(rain_u, rain_program, 'u_resolution', res)
                self._set_uniform(rain_u, rain_program, 'u_time', float(effect.time))
                self._set_uniform(rain_u, rain_program, 'u_scale', float(effect.scale))
                self._set_uniform(rain_u, rain_program, 'u_is_light', 1 if effect.light_mode else 0)
                self._set_uniform(rain_u, rain_program, 'u_density', float(preset.density))
                self._set_uniform(rain_u, rain_program, 'u_speed', float(preset.speed))
                self._set_uniform(rain_u, rain_program, 'u_wind', float(preset.wind))
                self._set_uniform(rain_u, rain_program, 'u_streak_len', float(preset.streak_len))
                self._set_uniform(
                    rain_u, rain_program, 'u_splash_scale', float(preset.splash_scale)
                )
                self._set_uniform(rain_u, rain_program, 'u_opacity', float(preset.opacity))
                self._set_uniform(rain_u, rain_program, 'u_storm', float(preset.storm))
                self._set_uniform(rain_u, rain_program, 'u_ledge_count', int(ledge_count))
                self._write_uniform(rain_u, rain_program, 'u_ledges', packed_ledges)
                rain_vao.render(self._moderngl.TRIANGLES, vertices=3)  # type: ignore[attr-defined]
                continue
            if effect.kind == 'terminal_climate':
                preset = terminal_climate_preset_for_level(effect.level)
                console_rect = effect.console_rect
                if preset is None or console_rect is None:
                    continue
                bounds = terminal_climate_bounds(
                    console_rect,
                    temperature=float(effect.climate_temperature),
                    preset=preset,
                    scale=float(effect.scale),
                    resolution=resolution,
                )
                if bounds is None or not self._apply_scissor(
                    bounds, scale_x=scale_x, scale_y=scale_y, win_w=win_w, win_h=win_h
                ):
                    continue
                climate_program, climate_vao, climate_u = self._get_effect_pipeline(
                    'terminal_climate'
                )
                self._set_uniform(climate_u, climate_program, 'u_resolution', res)
                self._set_uniform(climate_u, climate_program, 'u_time', float(effect.time))
                self._set_uniform(climate_u, climate_program, 'u_scale', float(effect.scale))
                self._set_uniform(
                    climate_u, climate_program, 'u_is_light', 1 if effect.light_mode else 0
                )
                self._set_uniform(
                    climate_u,
                    climate_program,
                    'u_console_rect',
                    (
                        float(console_rect.x),
                        float(console_rect.y),
                        float(console_rect.width),
                        float(console_rect.height),
                    ),
                )
                self._set_uniform(
                    climate_u, climate_program, 'u_temperature', float(effect.climate_temperature)
                )
                resolved_flame_phase = (
                    float(effect.climate_flame_phase)
                    if effect.climate_flame_phase is not None
                    else float(effect.time) * 3.8
                )
                self._set_uniform(climate_u, climate_program, 'u_flame_phase', resolved_flame_phase)
                self._set_uniform(
                    climate_u, climate_program, 'u_ice_intensity', float(preset.ice_intensity)
                )
                self._set_uniform(
                    climate_u, climate_program, 'u_fire_intensity', float(preset.fire_intensity)
                )
                self._set_uniform(
                    climate_u, climate_program, 'u_blaze_height', float(preset.blaze_height)
                )
                climate_vao.render(self._moderngl.TRIANGLES, vertices=3)  # type: ignore[attr-defined]
                continue
            if effect.kind == 'desk_moths':
                preset = desk_moths_preset_for_level(effect.level)
                if preset is None:
                    continue
                bounds = desk_moths_bounds(
                    level=effect.level,
                    time_seconds=float(effect.time),
                    resolution=resolution,
                    scale=float(effect.scale),
                    mouse_pos=effect.mouse,
                )
                if bounds is None or not self._apply_scissor(
                    bounds, scale_x=scale_x, scale_y=scale_y, win_w=win_w, win_h=win_h
                ):
                    continue
                moths_program, moths_vao, moths_u = self._get_effect_pipeline('desk_moths')
                self._set_uniform(moths_u, moths_program, 'u_resolution', res)
                self._set_uniform(moths_u, moths_program, 'u_time', float(effect.time))
                self._set_uniform(moths_u, moths_program, 'u_scale', float(effect.scale))
                self._set_uniform(
                    moths_u, moths_program, 'u_is_light', 1 if effect.light_mode else 0
                )
                self._set_uniform(moths_u, moths_program, 'u_count', int(preset.count))
                self._set_uniform(moths_u, moths_program, 'u_glow', float(preset.glow))
                self._set_uniform(moths_u, moths_program, 'u_size', float(preset.size))
                if effect.mouse is not None:
                    self._set_uniform(
                        moths_u,
                        moths_program,
                        'u_mouse',
                        (float(effect.mouse[0]), float(effect.mouse[1])),
                    )
                    self._set_uniform(moths_u, moths_program, 'u_mouse_active', 1)
                else:
                    self._set_uniform(moths_u, moths_program, 'u_mouse', (0.0, 0.0))
                    self._set_uniform(moths_u, moths_program, 'u_mouse_active', 0)
                moths_vao.render(self._moderngl.TRIANGLES, vertices=3)  # type: ignore[attr-defined]
                continue
            if effect.kind == 'synapse':
                preset = synapse_preset_for_level(effect.level)
                if preset is None or not effect.synapse_bolts:
                    continue
                segments = expand_synapse_segments(
                    effect.synapse_bolts, now=float(effect.time), preset=preset
                )
                if not segments:
                    continue
                bounds = synapse_segments_bounds(
                    segments,
                    scale=float(effect.scale),
                    resolution=resolution,
                    focus_pos=effect.mouse,
                )
                if bounds is None or not self._apply_scissor(
                    bounds, scale_x=scale_x, scale_y=scale_y, win_w=win_w, win_h=win_h
                ):
                    continue
                synapse_program, synapse_vao, synapse_u = self._get_effect_pipeline('synapse')
                seg_count, packed_segs, packed_meta = pack_synapse_segments(segments)
                accent_rgb, core_rgb = synapse_theme_palette(
                    effect.accent_color, light_mode=effect.light_mode
                )
                self._set_uniform(synapse_u, synapse_program, 'u_resolution', res)
                self._set_uniform(synapse_u, synapse_program, 'u_time', float(effect.time))
                self._set_uniform(synapse_u, synapse_program, 'u_scale', float(effect.scale))
                self._set_uniform(
                    synapse_u, synapse_program, 'u_is_light', 1 if effect.light_mode else 0
                )
                self._set_uniform(synapse_u, synapse_program, 'u_mode', int(preset.mode))
                self._set_uniform(
                    synapse_u, synapse_program, 'u_intensity', float(preset.intensity)
                )
                self._set_uniform(synapse_u, synapse_program, 'u_glow', float(preset.glow))
                self._set_uniform(synapse_u, synapse_program, 'u_accent', accent_rgb)
                self._set_uniform(synapse_u, synapse_program, 'u_core', core_rgb)
                if effect.mouse is not None:
                    self._set_uniform(
                        synapse_u,
                        synapse_program,
                        'u_focus',
                        (float(effect.mouse[0]), float(effect.mouse[1])),
                    )
                    self._set_uniform(synapse_u, synapse_program, 'u_focus_active', 1)
                else:
                    self._set_uniform(synapse_u, synapse_program, 'u_focus', (0.0, 0.0))
                    self._set_uniform(synapse_u, synapse_program, 'u_focus_active', 0)
                self._set_uniform(synapse_u, synapse_program, 'u_segment_count', int(seg_count))
                self._write_uniform(synapse_u, synapse_program, 'u_segments', packed_segs)
                self._write_uniform(synapse_u, synapse_program, 'u_seg_meta', packed_meta)
                synapse_vao.render(self._moderngl.TRIANGLES, vertices=3)  # type: ignore[attr-defined]
                continue
            if effect.kind == 'data_goblin':
                preset = data_goblin_preset_for_level(effect.level)
                snapshot = effect.data_goblin
                if preset is None or snapshot is None:
                    continue
                bounds = data_goblin_bounds(
                    snapshot, scale=float(effect.scale), resolution=resolution
                )
                if bounds is None or not self._apply_scissor(
                    bounds, scale_x=scale_x, scale_y=scale_y, win_w=win_w, win_h=win_h
                ):
                    continue
                goblin_program, goblin_vao, goblin_u = self._get_effect_pipeline('data_goblin')
                (
                    goblin_count,
                    packed_goblins,
                    packed_goblin_meta,
                    particle_count,
                    packed_particles,
                    packed_particle_meta,
                ) = pack_data_goblin_uniforms(snapshot)
                self._set_uniform(goblin_u, goblin_program, 'u_resolution', res)
                self._set_uniform(goblin_u, goblin_program, 'u_time', float(effect.time))
                self._set_uniform(goblin_u, goblin_program, 'u_scale', float(effect.scale))
                self._set_uniform(
                    goblin_u, goblin_program, 'u_is_light', 1 if effect.light_mode else 0
                )
                self._set_uniform(goblin_u, goblin_program, 'u_intensity', float(preset.intensity))
                self._set_uniform(
                    goblin_u, goblin_program, 'u_binary_intensity', float(preset.binary_intensity)
                )
                self._set_uniform(goblin_u, goblin_program, 'u_goblin_count', int(goblin_count))
                self._write_uniform(goblin_u, goblin_program, 'u_goblins', packed_goblins)
                self._write_uniform(goblin_u, goblin_program, 'u_goblin_meta', packed_goblin_meta)
                self._set_uniform(goblin_u, goblin_program, 'u_particle_count', int(particle_count))
                self._write_uniform(goblin_u, goblin_program, 'u_particles', packed_particles)
                self._write_uniform(
                    goblin_u, goblin_program, 'u_particle_meta', packed_particle_meta
                )
                goblin_vao.render(self._moderngl.TRIANGLES, vertices=3)  # type: ignore[attr-defined]
                continue
            if effect.kind != 'flame':
                continue
            flame_program, flame_vao, flame_u = self._get_effect_pipeline('flame')
            if not self._apply_scissor(
                effect.clip_rect, scale_x=scale_x, scale_y=scale_y, win_w=win_w, win_h=win_h
            ):
                continue
            quad = flame_quad_rect(effect)
            self._set_uniform(flame_u, flame_program, 'u_resolution', res)
            self._set_uniform(
                flame_u,
                flame_program,
                'u_button_rect',
                (
                    float(effect.rect.left),
                    float(effect.rect.top),
                    float(effect.rect.width),
                    float(effect.rect.height),
                ),
            )
            self._set_uniform(
                flame_u,
                flame_program,
                'u_quad_rect',
                (float(quad.left), float(quad.top), float(quad.width), float(quad.height)),
            )
            self._set_uniform(flame_u, flame_program, 'u_radius', float(effect.radius))
            self._set_uniform(flame_u, flame_program, 'u_time', float(effect.time))
            self._set_uniform(flame_u, flame_program, 'u_intensity', float(effect.intensity))
            self._set_uniform(flame_u, flame_program, 'u_scale', float(effect.scale))
            self._set_uniform(flame_u, flame_program, 'u_is_light', 1 if effect.light_mode else 0)
            flame_vao.render(self._moderngl.TRIANGLES, vertices=6)  # type: ignore[attr-defined]
        self._context.scissor = None
        self._context.disable(self._moderngl.BLEND)

    def release(self) -> None:
        effect_resources: list[object] = []
        for program, vao, _uniforms in self._effect_programs.values():
            effect_resources.extend((vao, program))
        self._effect_programs.clear()
        self._program_uniforms.clear()
        for resource in (
            self._texture,
            *effect_resources,
            self._vertex_array,
            self._program,
            self._context,
        ):
            # Declared best-effort boundary (verified-live): GL resources may already be torn down on shutdown.
            with contextlib.suppress(Exception):
                resource.release()  # type: ignore[attr-defined]


def should_attempt_gpu() -> bool:
    if os.environ.get('SDL_VIDEODRIVER', '').strip().lower() == 'dummy':
        return False
    flag = os.environ.get('DANDY_GPU', '').strip().lower()
    return flag not in ('0', 'false', 'no', 'off', 'cpu')


def create_window_presenter(
    title: str,
    size: tuple[int, int],
    *,
    minimum_size: tuple[int, int] | None = None,
    icon: pygame.Surface | None = None,
    hidden: bool = False,
    crt: CrtEffect | None = None,
) -> WindowPresenter:
    if should_attempt_gpu():
        # Declared best-effort boundary (verified-live): any OpenGL initialization failure falls back to CPU presentation.
        with contextlib.suppress(Exception):
            return OpenGlWindowPresenter(
                title=title, size=size, minimum_size=minimum_size, icon=icon, hidden=hidden
            )
    return CpuWindowPresenter(
        title=title, size=size, minimum_size=minimum_size, icon=icon, hidden=hidden, crt=crt
    )
