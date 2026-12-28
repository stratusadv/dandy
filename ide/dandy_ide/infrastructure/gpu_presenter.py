from collections.abc import Sequence
import contextlib
import os
from typing import Protocol

import pygame

from dandy_ide.infrastructure.ambient_effects import (
    AMBIENT_VERTEX_SHADER_SOURCE,
    CAUSTICS_FRAGMENT_SHADER_SOURCE,
    DESK_MOTHS_FRAGMENT_SHADER_SOURCE,
    KOI_POND_FRAGMENT_SHADER_SOURCE,
    SYNAPSE_FRAGMENT_SHADER_SOURCE,
    caustics_preset_for_level,
    desk_moths_preset_for_level,
    expand_synapse_segments,
    koi_pond_preset_for_level,
    pack_synapse_segments,
    synapse_preset_for_level,
    synapse_theme_palette,
)
from dandy_ide.infrastructure.crt_effect import CrtEffect
from dandy_ide.infrastructure.rain_effect import (
    RAIN_FRAGMENT_SHADER_SOURCE,
    RAIN_VERTEX_SHADER_SOURCE,
    pack_rain_ledges,
    rain_preset_for_level,
)
from dandy_ide.infrastructure.retro_neon import (
    RETRO_NEON_FRAGMENT_SHADER_SOURCE,
    retro_neon_preset_for_level,
)
from dandy_ide.infrastructure.screen_effects import (
    SCREEN_FRAGMENT_SHADER_SOURCE,
    SCREEN_VERTEX_SHADER_SOURCE,
    TubeTvCpuEffect,
    apply_blueprint_cpu,
    blueprint_mode_code,
    tube_tv_preset_for_level,
)
from dandy_ide.infrastructure.ui_shaders import (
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
        self._vertex_array = vertex_array
        self._effect_programs: dict[str, tuple[object, object]] = {}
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
        'retro_neon': (AMBIENT_VERTEX_SHADER_SOURCE, RETRO_NEON_FRAGMENT_SHADER_SOURCE),
        'synapse': (AMBIENT_VERTEX_SHADER_SOURCE, SYNAPSE_FRAGMENT_SHADER_SOURCE),
    }

    def _get_effect_pipeline(self, key: str) -> tuple[object, object]:
        cached = self._effect_programs.get(key)
        if cached is not None:
            return cached
        vertex_shader, fragment_shader = self._EFFECT_SHADERS[key]
        # Dynamic seam: moderngl Context/Program/VertexArray live behind optional runtime import.
        program = self._context.program(  # type: ignore[attr-defined]
            vertex_shader=vertex_shader, fragment_shader=fragment_shader
        )
        vao = self._context.vertex_array(program, [])  # type: ignore[attr-defined]
        pair = (program, vao)
        self._effect_programs[key] = pair
        return pair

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
        self._program['u_resolution'].value = (float(current_size[0]), float(current_size[1]))
        self._program['u_time'].value = float(now)
        self._program['u_scale'].value = float(scale)
        self._program['u_is_light'].value = 1 if light_mode else 0
        self._program['u_blueprint_mode'].value = int(blueprint_mode_code(blueprint))
        if tube_preset is not None:
            self._program['u_crt'].value = 1
            self._program['u_tube_curve'].value = float(tube_preset.curvature)
            self._program['u_tube_corner'].value = float(tube_preset.corner_radius)
            self._program['u_tube_pad'].value = float(tube_preset.bezel_pad)
            self._program['u_tube_chroma'].value = float(tube_preset.chroma)
            self._program['u_tube_scanline'].value = float(tube_preset.scanline)
            self._program['u_tube_bloom'].value = float(tube_preset.bloom)
            self._program['u_tube_vignette'].value = float(tube_preset.vignette)
            self._program['u_tube_glint'].value = float(tube_preset.glint)
            self._program['u_tube_jitter'].value = float(tube_preset.jitter)
            self._program['u_tube_warmth'].value = float(tube_preset.warmth)
        else:
            self._program['u_crt'].value = 0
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
                caustics_program, caustics_vao = self._get_effect_pipeline('caustics')
                self._context.scissor = None
                caustics_program['u_resolution'].value = res  # type: ignore[index]
                caustics_program['u_time'].value = float(effect.time)  # type: ignore[index]
                caustics_program['u_scale'].value = float(effect.scale)  # type: ignore[index]
                caustics_program['u_is_light'].value = 1 if effect.light_mode else 0  # type: ignore[index]
                caustics_program['u_intensity'].value = float(preset.intensity)  # type: ignore[index]
                caustics_program['u_speed'].value = float(preset.speed)  # type: ignore[index]
                caustics_vao.render(self._moderngl.TRIANGLES, vertices=3)  # type: ignore[attr-defined]
                continue
            if effect.kind == 'koi_pond':
                preset = koi_pond_preset_for_level(effect.level)
                if preset is None:
                    continue
                koi_program, koi_vao = self._get_effect_pipeline('koi_pond')
                self._context.scissor = None
                koi_program['u_resolution'].value = res  # type: ignore[index]
                koi_program['u_time'].value = float(effect.time)  # type: ignore[index]
                koi_program['u_scale'].value = float(effect.scale)  # type: ignore[index]
                koi_program['u_is_light'].value = 1 if effect.light_mode else 0  # type: ignore[index]
                koi_program['u_count'].value = int(preset.count)  # type: ignore[index]
                koi_program['u_opacity'].value = float(preset.opacity)  # type: ignore[index]
                koi_program['u_speed'].value = float(preset.speed)  # type: ignore[index]
                koi_vao.render(self._moderngl.TRIANGLES, vertices=3)  # type: ignore[attr-defined]
                continue
            if effect.kind == 'retro_neon':
                preset = retro_neon_preset_for_level(effect.level)
                if preset is None:
                    continue
                retro_neon_program, retro_neon_vao = self._get_effect_pipeline('retro_neon')
                self._context.scissor = None
                fr = effect.focus_rect
                focus_vec = (
                    (float(fr.x), float(fr.y), float(fr.width), float(fr.height))
                    if fr is not None
                    else (0.0, 0.0, 0.0, 0.0)
                )
                retro_neon_program['u_resolution'].value = res  # type: ignore[index]
                retro_neon_program['u_time'].value = float(effect.time)  # type: ignore[index]
                retro_neon_program['u_scale'].value = float(effect.scale)  # type: ignore[index]
                retro_neon_program['u_is_light'].value = 1 if effect.light_mode else 0  # type: ignore[index]
                retro_neon_program['u_intensity'].value = float(preset.intensity)  # type: ignore[index]
                retro_neon_program['u_speed'].value = float(preset.speed)  # type: ignore[index]
                retro_neon_program['u_mode'].value = int(preset.mode)  # type: ignore[index]
                retro_neon_program['u_focus_rect'].value = focus_vec  # type: ignore[index]
                retro_neon_vao.render(self._moderngl.TRIANGLES, vertices=3)  # type: ignore[attr-defined]
                continue
            if effect.kind == 'rain':
                preset = rain_preset_for_level(effect.level)
                if preset is None:
                    continue
                rain_program, rain_vao = self._get_effect_pipeline('rain')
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
                rain_program['u_resolution'].value = res  # type: ignore[index]
                rain_program['u_time'].value = float(effect.time)  # type: ignore[index]
                rain_program['u_scale'].value = float(effect.scale)  # type: ignore[index]
                rain_program['u_is_light'].value = 1 if effect.light_mode else 0  # type: ignore[index]
                rain_program['u_density'].value = float(preset.density)  # type: ignore[index]
                rain_program['u_speed'].value = float(preset.speed)  # type: ignore[index]
                rain_program['u_wind'].value = float(preset.wind)  # type: ignore[index]
                rain_program['u_streak_len'].value = float(preset.streak_len)  # type: ignore[index]
                rain_program['u_splash_scale'].value = float(preset.splash_scale)  # type: ignore[index]
                rain_program['u_opacity'].value = float(preset.opacity)  # type: ignore[index]
                rain_program['u_storm'].value = float(preset.storm)  # type: ignore[index]
                rain_program['u_ledge_count'].value = int(ledge_count)  # type: ignore[index]
                rain_program['u_ledges'].write(packed_ledges)  # type: ignore[index]
                rain_vao.render(self._moderngl.TRIANGLES, vertices=3)  # type: ignore[attr-defined]
                continue
            if effect.kind == 'desk_moths':
                preset = desk_moths_preset_for_level(effect.level)
                if preset is None:
                    continue
                moths_program, moths_vao = self._get_effect_pipeline('desk_moths')
                self._context.scissor = None
                moths_program['u_resolution'].value = res  # type: ignore[index]
                moths_program['u_time'].value = float(effect.time)  # type: ignore[index]
                moths_program['u_scale'].value = float(effect.scale)  # type: ignore[index]
                moths_program['u_is_light'].value = 1 if effect.light_mode else 0  # type: ignore[index]
                moths_program['u_count'].value = int(preset.count)  # type: ignore[index]
                moths_program['u_glow'].value = float(preset.glow)  # type: ignore[index]
                moths_program['u_size'].value = float(preset.size)  # type: ignore[index]
                if effect.mouse is not None:
                    moths_program['u_mouse'].value = (  # type: ignore[index]
                        float(effect.mouse[0]),
                        float(effect.mouse[1]),
                    )
                    moths_program['u_mouse_active'].value = 1  # type: ignore[index]
                else:
                    moths_program['u_mouse'].value = (0.0, 0.0)  # type: ignore[index]
                    moths_program['u_mouse_active'].value = 0  # type: ignore[index]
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
                synapse_program, synapse_vao = self._get_effect_pipeline('synapse')
                seg_count, packed_segs, packed_meta = pack_synapse_segments(segments)
                accent_rgb, core_rgb = synapse_theme_palette(
                    effect.accent_color, light_mode=effect.light_mode
                )
                self._context.scissor = None
                synapse_program['u_resolution'].value = res  # type: ignore[index]
                synapse_program['u_time'].value = float(effect.time)  # type: ignore[index]
                synapse_program['u_scale'].value = float(effect.scale)  # type: ignore[index]
                synapse_program['u_is_light'].value = 1 if effect.light_mode else 0  # type: ignore[index]
                synapse_program['u_mode'].value = int(preset.mode)  # type: ignore[index]
                synapse_program['u_intensity'].value = float(preset.intensity)  # type: ignore[index]
                synapse_program['u_glow'].value = float(preset.glow)  # type: ignore[index]
                synapse_program['u_accent'].value = accent_rgb  # type: ignore[index]
                synapse_program['u_core'].value = core_rgb  # type: ignore[index]
                if effect.mouse is not None:
                    synapse_program['u_focus'].value = (  # type: ignore[index]
                        float(effect.mouse[0]),
                        float(effect.mouse[1]),
                    )
                    synapse_program['u_focus_active'].value = 1  # type: ignore[index]
                else:
                    synapse_program['u_focus'].value = (0.0, 0.0)  # type: ignore[index]
                    synapse_program['u_focus_active'].value = 0  # type: ignore[index]
                synapse_program['u_segment_count'].value = int(seg_count)  # type: ignore[index]
                synapse_program['u_segments'].write(packed_segs)  # type: ignore[index]
                synapse_program['u_seg_meta'].write(packed_meta)  # type: ignore[index]
                synapse_vao.render(self._moderngl.TRIANGLES, vertices=3)  # type: ignore[attr-defined]
                continue
            if effect.kind != 'flame':
                continue
            flame_program, flame_vao = self._get_effect_pipeline('flame')
            if effect.clip_rect is not None:
                sx = max(0, round(effect.clip_rect.left * scale_x))
                sw = max(0, round(effect.clip_rect.width * scale_x))
                sh = max(0, round(effect.clip_rect.height * scale_y))
                sy = max(0, win_h - round(effect.clip_rect.bottom * scale_y))
                self._context.scissor = (sx, sy, sw, sh)
            else:
                self._context.scissor = None
            quad = flame_quad_rect(effect)
            flame_program['u_resolution'].value = res  # type: ignore[index]
            flame_program['u_button_rect'].value = (  # type: ignore[index]
                float(effect.rect.left),
                float(effect.rect.top),
                float(effect.rect.width),
                float(effect.rect.height),
            )
            flame_program['u_quad_rect'].value = (  # type: ignore[index]
                float(quad.left),
                float(quad.top),
                float(quad.width),
                float(quad.height),
            )
            flame_program['u_radius'].value = float(effect.radius)  # type: ignore[index]
            flame_program['u_time'].value = float(effect.time)  # type: ignore[index]
            flame_program['u_intensity'].value = float(effect.intensity)  # type: ignore[index]
            flame_program['u_scale'].value = float(effect.scale)  # type: ignore[index]
            flame_program['u_is_light'].value = 1 if effect.light_mode else 0  # type: ignore[index]
            flame_vao.render(self._moderngl.TRIANGLES, vertices=6)  # type: ignore[attr-defined]
        self._context.scissor = None
        self._context.disable(self._moderngl.BLEND)

    def release(self) -> None:
        effect_resources: list[object] = []
        for program, vao in self._effect_programs.values():
            effect_resources.extend((vao, program))
        self._effect_programs.clear()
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
