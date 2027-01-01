import pygame
import pytest

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.agent import ActivityBeat, AgentResult, BotResult
from dandy_ide.domain.explorer import FileNode
from dandy_ide.domain.workspace import SystemStats
from dandy_ide.infrastructure.effects.ui_shaders import (
    FLAME_FRAGMENT_SHADER_SOURCE,
    FLAME_VERTEX_SHADER_SOURCE,
    ShaderEffect,
    apply_shader_effects_cpu,
    collect_workspace_shader_effects,
    flame_quad_rect,
)
from dandy_ide.infrastructure.workspace_renderer.layout.layout import layout
from tests.fakes import (
    StubAgentRunner,
    StubBotRunner,
    StubDocumentRepository,
    StubFileTreeRepository,
)


class _FakeStats:
    def read(self) -> SystemStats:
        return SystemStats(memory=25.0, processor_percent=10.0)


class _FakeTree(StubFileTreeRepository):
    def build_tree(self, path: str, *, expanded_paths=()) -> FileNode:
        return FileNode(name='project', path=path, is_dir=True, children=())


class _FakeDocs(StubDocumentRepository):
    pass


class _FakeAgent(StubAgentRunner):
    pass


class _FakeBot(StubBotRunner):
    pass


def _make_ide(tmp_path) -> IdeService:
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=_FakeStats(),
        tree_repository=_FakeTree(),
        document_repository=_FakeDocs(),
        agent_runner=_FakeAgent(),
        bot_runner=_FakeBot(),
    )
    ide.settings.animations = False
    return ide


def test_collect_workspace_shader_effects_is_empty_by_default(tmp_path) -> None:
    ide = _make_ide(tmp_path)
    ide.create_discover_chat('Shader test')

    for panel in ('explore', 'discover', 'spec'):
        ide.select_panel(panel)
        rects = layout((1280, 800), ide)
        assert collect_workspace_shader_effects(rects, ide) == ()


def test_cpu_flame_renderer_draws_flames_above_button_and_respects_clip() -> None:
    surface = pygame.Surface((240, 140))
    surface.fill((18, 20, 26))
    button = pygame.Rect(80, 76, 80, 32)
    pygame.draw.rect(surface, (40, 150, 175), button, border_radius=6)
    clip = pygame.Rect(0, 0, 168, 140)
    effect = ShaderEffect(
        kind='flame', rect=button, intensity=1.0, radius=6.0, time=1.25, scale=1.0, clip_rect=clip
    )

    apply_shader_effects_cpu(surface, (effect,))

    warm_pixels = 0
    for y in range(button.top - 16, button.top - 1):
        for x in range(button.left + 8, button.right - 8):
            r, g, b, _ = surface.get_at((x, y))
            if r > 120 and r > b + 40:
                warm_pixels += 1
    assert warm_pixels > 25

    quad = flame_quad_rect(effect)
    assert quad.right > clip.right
    assert surface.get_at((clip.right + 2, button.centery))[:3] == (18, 20, 26)

    assert surface.get_at(button.center)[:3] == (40, 150, 175)


def test_flame_glsl_shader_compiles_with_expected_uniforms() -> None:
    moderngl = pytest.importorskip('moderngl')
    try:
        ctx = moderngl.create_standalone_context(require=330)
    except Exception:
        pytest.skip('No standalone OpenGL 3.3 context available')
    try:
        program = ctx.program(
            vertex_shader=FLAME_VERTEX_SHADER_SOURCE, fragment_shader=FLAME_FRAGMENT_SHADER_SOURCE
        )
        for name in (
            'u_resolution',
            'u_quad_rect',
            'u_button_rect',
            'u_radius',
            'u_time',
            'u_intensity',
            'u_scale',
            'u_is_light',
        ):
            assert name in program
    finally:
        ctx.release()


def test_rain_effect_collects_ledges_and_renders_cpu_streaks_and_splashes(tmp_path) -> None:
    ide = _make_ide(tmp_path)
    ide.select_panel('spec')
    ide.settings.rain_effect = 'normal'
    rects = layout((1280, 800), ide)

    effects = collect_workspace_shader_effects(rects, ide, time_seconds=2.4)
    assert len(effects) == 1
    effect = effects[0]
    assert effect.kind == 'rain'
    assert effect.level == 'normal'
    assert len(effect.ledges) >= 2

    def _count_changed_pixels(level: str) -> int:
        surface = pygame.Surface((320, 220))
        surface.fill((16, 20, 28))
        test_effect = ShaderEffect(
            kind='rain',
            rect=pygame.Rect(0, 0, 320, 220),
            level=level,
            time=2.4,
            scale=1.0,
            light_mode=False,
            ledges=((20.0, 300.0, 120.0, 0.95), (0.0, 320.0, 218.0, 0.95)),
        )
        apply_shader_effects_cpu(surface, (test_effect,))
        changed = 0
        for y in range(0, 220, 2):
            for x in range(0, 320, 2):
                if surface.get_at((x, y))[:3] != (16, 20, 28):
                    changed += 1
        return changed

    light_pixels = _count_changed_pixels('light')
    storm_pixels = _count_changed_pixels('storm')
    assert light_pixels > 20
    assert storm_pixels > light_pixels


def test_rain_effect_includes_discover_user_message_bubble_ledges(tmp_path) -> None:
    from dandy_ide.infrastructure.workspace_renderer import WorkspaceRenderer

    pygame.font.init()
    ide = _make_ide(tmp_path)
    chat = ide.create_discover_chat('Rain on chat bubbles')
    chat.add_user_message('Can raindrops splash right off the top of my user messages?')
    chat.add_assistant_message('Yes — every visible user request bubble registers a rain ledge.')
    chat.add_user_message("Awesome, let's check multiple bubbles too!")
    ide.select_discover_chat(chat.id)
    ide.select_panel('discover')
    ide.settings.rain_effect = 'heavy'

    surface = pygame.Surface((1280, 800))
    rendered_rects = WorkspaceRenderer(surface).render(ide)
    user_bubbles = rendered_rects['widgets']['discover']['user_message_rects']
    assert len(user_bubbles) == 2

    effects = collect_workspace_shader_effects(rendered_rects, ide, time_seconds=2.4)
    assert len(effects) == 1
    ledges = effects[0].ledges
    for bubble in user_bubbles:
        assert any(
            abs(top - float(bubble.top)) <= 6.0
            and left <= float(bubble.left) + 8.0
            and right >= float(bubble.right) - 8.0
            for left, right, top, _weight in ledges
        ), f'Expected rain ledge for Discover user bubble {bubble}, got {ledges}'


def test_rain_glsl_shader_compiles_and_renders_with_ledges() -> None:
    from dandy_ide.infrastructure.effects.rain_effect import (
        RAIN_FRAGMENT_SHADER_SOURCE,
        RAIN_VERTEX_SHADER_SOURCE,
        pack_rain_ledges,
        rain_preset_for_level,
    )

    moderngl = pytest.importorskip('moderngl')
    try:
        ctx = moderngl.create_standalone_context(require=330)
    except Exception:
        pytest.skip('No standalone OpenGL 3.3 context available')
    try:
        program = ctx.program(
            vertex_shader=RAIN_VERTEX_SHADER_SOURCE, fragment_shader=RAIN_FRAGMENT_SHADER_SOURCE
        )
        for name in (
            'u_resolution',
            'u_time',
            'u_scale',
            'u_is_light',
            'u_density',
            'u_speed',
            'u_wind',
            'u_streak_len',
            'u_splash_scale',
            'u_opacity',
            'u_storm',
            'u_ledge_count',
            'u_ledges',
        ):
            assert name in program
        preset = rain_preset_for_level('storm')
        assert preset is not None
        vao = ctx.vertex_array(program, [])
        fbo = ctx.simple_framebuffer((128, 96))
        fbo.use()
        ctx.clear(0.0, 0.0, 0.0, 0.0)
        count, packed = pack_rain_ledges(((10.0, 118.0, 48.0, 0.95),))
        program['u_resolution'].value = (128.0, 96.0)
        program['u_time'].value = 2.4
        program['u_scale'].value = 1.0
        program['u_is_light'].value = 0
        program['u_density'].value = preset.density
        program['u_speed'].value = preset.speed
        program['u_wind'].value = preset.wind
        program['u_streak_len'].value = preset.streak_len
        program['u_splash_scale'].value = preset.splash_scale
        program['u_opacity'].value = preset.opacity
        program['u_storm'].value = preset.storm
        program['u_ledge_count'].value = count
        program['u_ledges'].write(packed)
        vao.render(moderngl.TRIANGLES, vertices=3)
        raw = fbo.read(components=4)
        assert any(b > 0 for b in raw)
        fbo.release()
        vao.release()
        program.release()
    finally:
        ctx.release()


def test_new_creative_effects_render_on_cpu_and_collect_cleanly(tmp_path) -> None:
    from dandy_ide.infrastructure.effects.screen_effects import TubeTvCpuEffect, apply_blueprint_cpu

    ide = _make_ide(tmp_path)
    ide.select_panel('spec')
    ide.settings.desk_moths = 'flock'
    ide.settings.caustics = 'lagoon'
    ide.settings.koi_pond = 'lively'
    ide.settings.autumn_breeze = 'squall'
    rects = layout((1280, 800), ide)

    effects = collect_workspace_shader_effects(rects, ide, mouse_pos=(640, 400), time_seconds=2.4)
    assert [e.kind for e in effects] == ['caustics', 'autumn_breeze', 'koi_pond', 'desk_moths']
    assert effects[3].mouse is not None
    assert effects[3].mouse != (640.0, 400.0)

    for effect in effects:
        surf = pygame.Surface((320, 220))
        surf.fill((18, 22, 30))
        apply_shader_effects_cpu(surf, (effect,))
        changed = sum(
            1
            for y in range(0, 220, 4)
            for x in range(0, 320, 4)
            if surf.get_at((x, y))[:3] != (18, 22, 30)
        )
        assert changed > 10, f'CPU renderer produced no visible pixels for {effect.kind}'

    bp_surf = pygame.Surface((160, 120))
    bp_surf.fill((22, 24, 30))
    pygame.draw.rect(bp_surf, (220, 230, 240), pygame.Rect(40, 30, 80, 60))
    apply_blueprint_cpu(bp_surf, 'classic', scale=1.0, light_mode=False)
    bg_r, bg_g, bg_b = bp_surf.get_at((4, 4))[:3]
    assert bg_b > bg_r + 40

    tv_surf = pygame.Surface((240, 160))
    tv_surf.fill((140, 150, 165))
    TubeTvCpuEffect().apply(tv_surf, 'vintage', time_seconds=1.2)
    assert tv_surf.get_at((1, 1))[:3] == (7, 8, 10)
    assert tv_surf.get_at((120, 80))[:3] != (7, 8, 10)


def test_autumn_breeze_collects_cpu_renders_and_scissors_gpu_bounds(tmp_path) -> None:
    from dandy_ide.infrastructure.effects.ambient import autumn_breeze_bounds

    ide = _make_ide(tmp_path)
    ide.select_panel('spec')
    ide.settings.autumn_breeze = 'gust'
    rects = layout((1280, 800), ide)

    effects = collect_workspace_shader_effects(rects, ide, time_seconds=2.4)
    assert [effect.kind for effect in effects] == ['autumn_breeze']
    assert effects[0].level == 'gust'
    assert effects[0].rect == pygame.Rect(0, 0, 1280, 800)

    surface = pygame.Surface((320, 220))
    surface.fill((18, 22, 30))
    apply_shader_effects_cpu(surface, (effects[0],))
    changed = sum(
        1
        for y in range(0, 220, 4)
        for x in range(0, 320, 4)
        if surface.get_at((x, y))[:3] != (18, 22, 30)
    )
    assert changed > 10

    bounds = autumn_breeze_bounds(level='gust', time_seconds=2.4, resolution=(1280, 800))
    assert bounds is not None
    assert bounds.width > 0 and bounds.height > 0


def test_map_tube_tv_pointer_tracks_curved_screen_coordinates() -> None:
    from dandy_ide.infrastructure.effects.screen_effects import map_tube_tv_pointer

    size = (1280, 800)
    assert map_tube_tv_pointer((40, 20), size, 'off') == (40, 20)
    assert map_tube_tv_pointer((640, 400), size, 'vintage', gpu_accelerated=True) == (640, 400)
    assert map_tube_tv_pointer((640, 400), size, 'vintage', gpu_accelerated=False) == (640, 400)

    mapped_gpu = map_tube_tv_pointer((60, 40), size, 'vintage', gpu_accelerated=True)
    assert mapped_gpu[0] < 60 and mapped_gpu[1] < 40
    mapped_cpu = map_tube_tv_pointer((60, 40), size, 'vintage', gpu_accelerated=False)
    assert mapped_cpu[0] < 60 and mapped_cpu[1] < 40


def test_desk_moths_follow_keyboard_selected_list_items(tmp_path) -> None:
    from dandy_ide.infrastructure.effects.ambient import resolve_moth_focus_target

    ide = _make_ide(tmp_path)
    spec_a = ide.create_spec('First spec', name='Spec Alpha')
    spec_b = ide.create_spec('Second spec', name='Spec Beta')
    spec_b.complete_zero_state(['Uses pure Python domain'])
    ide.add_criterion('Tasks complete cleanly', spec_b.id)
    plan = ide.create_plan('Plan One', 'Finish tasks', spec_id=spec_b.id)
    task_1 = ide.create_task('Task 1', plan_id=plan.id)
    task_2 = ide.create_task('Task 2', plan_id=plan.id)

    ide.select_panel('spec')
    ide.set_spec_focus_area('list')
    ide.select_spec(spec_b.id)
    rects_b = layout((1280, 800), ide)
    target_b = resolve_moth_focus_target(rects_b, ide)

    ide.select_spec(spec_a.id)
    rects_a = layout((1280, 800), ide)
    target_a = resolve_moth_focus_target(rects_a, ide)
    assert target_a is not None and target_b is not None
    assert target_a[1] > target_b[1]


def test_all_new_effect_glsl_shaders_compile_and_render() -> None:
    from dandy_ide.infrastructure.effects.ambient import (
        AMBIENT_VERTEX_SHADER_SOURCE,
        AUTUMN_BREEZE_FRAGMENT_SHADER_SOURCE,
        CAUSTICS_FRAGMENT_SHADER_SOURCE,
        DESK_MOTHS_FRAGMENT_SHADER_SOURCE,
        KOI_POND_FRAGMENT_SHADER_SOURCE,
    )
    from dandy_ide.infrastructure.effects.screen_effects import (
        SCREEN_FRAGMENT_SHADER_SOURCE,
        SCREEN_VERTEX_SHADER_SOURCE,
    )

    moderngl = pytest.importorskip('moderngl')
    try:
        ctx = moderngl.create_standalone_context(require=330)
    except Exception:
        pytest.skip('No standalone OpenGL 3.3 context available')
    try:
        fbo = ctx.simple_framebuffer((128, 96))
        fbo.use()

        p_moths = ctx.program(
            vertex_shader=AMBIENT_VERTEX_SHADER_SOURCE,
            fragment_shader=DESK_MOTHS_FRAGMENT_SHADER_SOURCE,
        )
        v_moths = ctx.vertex_array(p_moths, [])
        ctx.clear(0.0, 0.0, 0.0, 0.0)
        p_moths['u_resolution'].value = (128.0, 96.0)
        p_moths['u_time'].value = 2.4
        p_moths['u_scale'].value = 1.0
        p_moths['u_is_light'].value = 0
        p_moths['u_count'].value = 5
        p_moths['u_glow'].value = 1.0
        p_moths['u_size'].value = 1.0
        p_moths['u_mouse'].value = (64.0, 48.0)
        p_moths['u_mouse_active'].value = 1
        v_moths.render(moderngl.TRIANGLES, vertices=3)
        assert any(b > 0 for b in fbo.read(components=4))

        p_caustics = ctx.program(
            vertex_shader=AMBIENT_VERTEX_SHADER_SOURCE,
            fragment_shader=CAUSTICS_FRAGMENT_SHADER_SOURCE,
        )
        v_caustics = ctx.vertex_array(p_caustics, [])
        ctx.clear(0.0, 0.0, 0.0, 0.0)
        p_caustics['u_resolution'].value = (128.0, 96.0)
        p_caustics['u_time'].value = 2.4
        p_caustics['u_scale'].value = 1.0
        p_caustics['u_is_light'].value = 0
        p_caustics['u_intensity'].value = 0.45
        p_caustics['u_speed'].value = 1.0
        v_caustics.render(moderngl.TRIANGLES, vertices=3)
        assert any(b > 0 for b in fbo.read(components=4))

        p_koi = ctx.program(
            vertex_shader=AMBIENT_VERTEX_SHADER_SOURCE,
            fragment_shader=KOI_POND_FRAGMENT_SHADER_SOURCE,
        )
        v_koi = ctx.vertex_array(p_koi, [])
        ctx.clear(0.0, 0.0, 0.0, 0.0)
        p_koi['u_resolution'].value = (128.0, 96.0)
        p_koi['u_time'].value = 2.4
        p_koi['u_scale'].value = 1.0
        p_koi['u_is_light'].value = 0
        p_koi['u_count'].value = 7
        p_koi['u_opacity'].value = 0.44
        p_koi['u_speed'].value = 1.0
        v_koi.render(moderngl.TRIANGLES, vertices=3)
        assert any(b > 0 for b in fbo.read(components=4))

        p_breeze = ctx.program(
            vertex_shader=AMBIENT_VERTEX_SHADER_SOURCE,
            fragment_shader=AUTUMN_BREEZE_FRAGMENT_SHADER_SOURCE,
        )
        v_breeze = ctx.vertex_array(p_breeze, [])
        ctx.clear(0.0, 0.0, 0.0, 0.0)
        p_breeze['u_resolution'].value = (128.0, 96.0)
        p_breeze['u_time'].value = 2.4
        p_breeze['u_scale'].value = 1.0
        p_breeze['u_is_light'].value = 0
        p_breeze['u_count'].value = 18
        p_breeze['u_opacity'].value = 0.74
        p_breeze['u_speed'].value = 1.18
        p_breeze['u_wind'].value = 1.42
        p_breeze['u_size'].value = 1.06
        v_breeze.render(moderngl.TRIANGLES, vertices=3)
        assert any(b > 0 for b in fbo.read(components=4))

        from dandy_ide.infrastructure.effects.retro_neon import (
            RETRO_NEON_FRAGMENT_SHADER_SOURCE,
            render_retro_neon_cpu,
        )

        p_neon = ctx.program(
            vertex_shader=AMBIENT_VERTEX_SHADER_SOURCE,
            fragment_shader=RETRO_NEON_FRAGMENT_SHADER_SOURCE,
        )
        v_neon = ctx.vertex_array(p_neon, [])
        for mode_code, intensity in ((1, 0.52), (2, 0.76), (3, 0.92)):
            ctx.clear(0.0, 0.0, 0.0, 0.0)
            p_neon['u_resolution'].value = (128.0, 96.0)
            p_neon['u_time'].value = 2.4
            p_neon['u_scale'].value = 1.0
            p_neon['u_is_light'].value = 0
            p_neon['u_intensity'].value = intensity
            p_neon['u_speed'].value = 1.15
            p_neon['u_mode'].value = mode_code
            p_neon['u_focus_rect'].value = (12.0, 10.0, 80.0, 64.0)
            v_neon.render(moderngl.TRIANGLES, vertices=3)
            assert any(b > 0 for b in fbo.read(components=4))

        neon_cpu_surf = pygame.Surface((160, 100), pygame.SRCALPHA)
        render_retro_neon_cpu(
            neon_cpu_surf,
            level='cyberpunk',
            time_seconds=2.4,
            scale=1.0,
            light_mode=False,
            focus_rect=pygame.Rect(16, 12, 96, 72),
        )
        assert any(b > 0 for b in pygame.image.tobytes(neon_cpu_surf, 'RGBA'))

        p_screen = ctx.program(
            vertex_shader=SCREEN_VERTEX_SHADER_SOURCE, fragment_shader=SCREEN_FRAGMENT_SHADER_SOURCE
        )
        v_screen = ctx.vertex_array(p_screen, [])
        tex = ctx.texture((128, 96), 4, bytes([90, 120, 160, 255] * (128 * 96)))
        tex.use(location=0)
        p_screen['u_frame'].value = 0
        p_screen['u_resolution'].value = (128.0, 96.0)
        p_screen['u_time'].value = 2.4
        p_screen['u_scale'].value = 1.0
        p_screen['u_is_light'].value = 0
        p_screen['u_crt'].value = 1
        p_screen['u_tube_curve'].value = 0.25
        p_screen['u_tube_corner'].value = 0.16
        p_screen['u_tube_pad'].value = 0.04
        p_screen['u_tube_chroma'].value = 0.004
        p_screen['u_tube_scanline'].value = 0.45
        p_screen['u_tube_bloom'].value = 0.35
        p_screen['u_tube_vignette'].value = 0.55
        p_screen['u_tube_glint'].value = 0.14
        p_screen['u_tube_jitter'].value = 0.5
        p_screen['u_tube_warmth'].value = 0.15
        p_screen['u_blueprint_mode'].value = 2
        v_screen.render(moderngl.TRIANGLES, vertices=3)
        raw = fbo.read(components=3)
        assert len(raw) == 128 * 96 * 3
        assert raw[0] < 35 and raw[1] < 35 and raw[2] < 40

        text_surf = pygame.Surface((64, 32), depth=32)
        text_surf.fill((18, 22, 28))
        pygame.draw.line(text_surf, (235, 240, 248), (30, 8), (30, 24), 1)
        bp_tex = ctx.texture((64, 32), 4)
        bp_tex.swizzle = 'BGRA'
        bp_tex.write(text_surf.get_buffer())
        bp_tex.filter = (moderngl.NEAREST, moderngl.NEAREST)
        bp_fbo = ctx.simple_framebuffer((64, 32))
        bp_fbo.use()
        bp_tex.use(location=0)
        p_screen['u_resolution'].value = (64.0, 32.0)
        p_screen['u_crt'].value = 0
        p_screen['u_is_light'].value = 0
        p_screen['u_blueprint_mode'].value = 2
        v_screen.render(moderngl.TRIANGLES, vertices=3)
        bp_raw = bp_fbo.read(components=3)
        # provider-documented: OpenGL framebuffer origin is bottom-left so flip y.
        row_y = 31 - 16

        def _px(x: int) -> tuple[int, int, int]:
            idx = (row_y * 64 + x) * 3
            return (bp_raw[idx], bp_raw[idx + 1], bp_raw[idx + 2])

        stem = _px(30)
        left_bg = _px(29)
        right_bg = _px(31)
        assert stem[2] > 210 and stem[0] > 180
        assert left_bg[0] < 50 and right_bg[0] < 50
        bp_fbo.release()
        bp_tex.release()

        for res in (
            tex,
            v_screen,
            p_screen,
            v_neon,
            p_neon,
            v_koi,
            p_koi,
            v_caustics,
            p_caustics,
            v_moths,
            p_moths,
            fbo,
        ):
            res.release()
    finally:
        ctx.release()


def test_shader_time_seconds_preserves_float32_precision_after_long_uptime(monkeypatch) -> None:
    import struct

    from dandy_ide.infrastructure.effects import ui_shaders

    # Simulate a Linux host with 10 days of monotonic uptime: raw monotonic() loses
    # ~125ms float32 precision, whereas origin-relative shader_time_seconds() stays exact.
    monkeypatch.setattr(ui_shaders, '_SHADER_TIME_ORIGIN', 864_000.0)
    monkeypatch.setattr(ui_shaders.time, 'monotonic', lambda: 864_012.345)

    t = ui_shaders.shader_time_seconds()
    assert 0.0 <= t < 60.0
    f_now = struct.unpack('f', struct.pack('f', t))[0]
    f_prev = struct.unpack('f', struct.pack('f', t - 0.04))[0]
    assert abs((f_now - f_prev) - 0.04) < 1e-5


def test_desk_moths_resolve_focus_targets_and_smooth_edge_orbits(tmp_path) -> None:
    from dandy_ide.infrastructure.effects.ambient.desk_moths import (
        _moth_position_cpu,
        resolve_moth_focus_target,
    )

    ide = _make_ide(tmp_path)
    spec_a = ide.create_spec('Smooth desk moths A', name='Moths A')
    spec_b = ide.create_spec('Smooth desk moths B', name='Moths B')
    spec_b.complete_zero_state(['Ready'])
    ide.add_criterion('Moths fly smoothly', spec_b.id)
    ide.select_spec(spec_b.id)

    search_rect = pygame.Rect(10, 40, 200, 28)
    criterion_rect = pygame.Rect(300, 600, 400, 28)
    steer_input_rect = pygame.Rect(420, 640, 400, 28)
    spec_a_rect = pygame.Rect(240, 80, 180, 42)
    spec_b_rect = pygame.Rect(240, 130, 180, 42)

    ide.select_panel('explore')
    assert resolve_moth_focus_target(
        {'widgets': {'explore': {'search': search_rect}}}, ide, active_field='explore_search'
    ) == (float(search_rect.centerx), float(search_rect.centery))

    ide.select_panel('spec')
    assert resolve_moth_focus_target(
        {'widgets': {'spec': {'criterion_field': criterion_rect}}},
        ide,
        active_field='spec_criterion',
    ) == (float(criterion_rect.centerx), float(criterion_rect.centery))
    assert resolve_moth_focus_target(
        {'widgets': {'spec': {'steer_input': steer_input_rect}}}, ide, active_field='spec_steer'
    ) == (float(steer_input_rect.centerx), float(steer_input_rect.centery))
    ide.set_spec_focus_area('list')
    assert resolve_moth_focus_target(
        {'widgets': {'spec': {'cards': [(spec_a.id, spec_a_rect), (spec_b.id, spec_b_rect)]}}}, ide
    ) == (float(spec_b_rect.centerx), float(spec_b_rect.centery))

    # Near the top-left corner, soft anchor padding prevents moths from flattening on x=edge.
    edge_xs = [
        _moth_position_cpu(0, step * 0.25, (1440, 900), 1.0, (12.0, 12.0))[0] for step in range(24)
    ]
    assert min(edge_xs) > 18.0
    assert max(edge_xs) - min(edge_xs) > 40.0


def test_retro_neon_resolves_current_modal_and_dropdown_keys(tmp_path) -> None:
    from dandy_ide.infrastructure.effects.retro_neon import resolve_retro_neon_focus_rect

    ide = _make_ide(tmp_path)
    for key in (
        'palette',
        'repo_search',
        'question_inspector',
        'deviation_inspector',
        'settings',
        'keymap',
        'project_dropdown',
        'branch_dropdown',
        'connection_dropdown',
        'system_dropdown',
    ):
        modal_rect = pygame.Rect(120, 90, 480, 320)
        assert resolve_retro_neon_focus_rect({key: {'rect': modal_rect}}, ide) == modal_rect


def test_rain_ledges_include_current_spec_plan_widgets_and_cache_unchanged_layout(
    tmp_path, monkeypatch
) -> None:
    from dandy_ide.infrastructure.effects import ui_shaders
    from dandy_ide.infrastructure.effects.rain_effect import extract_rain_ledges

    ide = _make_ide(tmp_path)
    ide.settings.rain_effect = 'normal'

    criterion_rect = pygame.Rect(300, 620, 400, 30)
    approve_rect = pygame.Rect(780, 70, 90, 24)
    steer_rect = pygame.Rect(420, 680, 380, 30)
    spec_card_rect = pygame.Rect(240, 140, 180, 42)
    rects: dict[str, object] = {
        'panels': {'spec': pygame.Rect(0, 0, 1280, 800)},
        'widgets': {
            'spec': {
                'criterion_field': criterion_rect,
                'approve_btn': approve_rect,
                'steer_input': steer_rect,
                'cards': [('s1', spec_card_rect)],
            }
        },
    }

    ledges = extract_rain_ledges(rects, (1280, 800), scale=1.0)
    ledge_tops = {round(top) for _left, _right, top, _weight in ledges}
    assert {620, 70, 680, 140}.issubset(ledge_tops)

    calls = 0
    real_extract = ui_shaders.extract_rain_ledges

    def counting_extract(*args, **kwargs):
        nonlocal calls
        calls += 1
        return real_extract(*args, **kwargs)

    monkeypatch.setattr(ui_shaders, '_RAIN_LEDGE_CACHE', None)
    monkeypatch.setattr(ui_shaders, 'extract_rain_ledges', counting_extract)

    first = ui_shaders.collect_workspace_shader_effects(rects, ide, time_seconds=1.0)
    second = ui_shaders.collect_workspace_shader_effects(rects, ide, time_seconds=1.1)
    assert calls == 1
    assert first[0].ledges is second[0].ledges


def test_synapse_tracker_routing_packing_theme_palette_and_cpu_render(tmp_path) -> None:
    from dandy_ide.infrastructure.effects.ambient.synapse import (
        MAX_SYNAPSE_SEGMENTS,
        SynapseBolt,
        SynapseTracker,
        expand_synapse_segments,
        pack_synapse_segments,
        render_synapse_cpu,
        route_synapse_polyline,
        synapse_preset_for_level,
        synapse_theme_palette,
    )
    from dandy_ide.infrastructure.effects.ui_shaders import collect_workspace_shader_effects

    tracker = SynapseTracker()
    assert tracker.step((120.0, 200.0), now=1.0, level='pulse') == ()
    assert tracker.has_live_bolts(1.0) is False

    # Small jitter under jump threshold does not spawn a bolt.
    assert tracker.step((126.0, 204.0), now=1.05, level='pulse') == ()

    # Genuine focus jump spawns a bolt from previous anchor to new target.
    bolts = tracker.step((520.0, 340.0), now=1.10, level='circuit')
    assert len(bolts) == 1
    assert bolts[0].origin == (126.0, 204.0)
    assert bolts[0].target == (520.0, 340.0)
    assert tracker.has_live_bolts(1.20) is True

    # Chained second jump keeps both bolts alive until expiration.
    bolts2 = tracker.step((860.0, 220.0), now=1.25, level='circuit')
    assert len(bolts2) == 2
    assert tracker.has_live_bolts(3.50) is False

    # Circuit routing creates a 45-degree chamfered 3-point polyline.
    pts = route_synapse_polyline((100.0, 100.0), (420.0, 220.0), mode=2)
    assert len(pts) == 3
    assert pts[0] == (100.0, 100.0)
    assert pts[-1] == (420.0, 220.0)
    assert abs((pts[2][0] - pts[1][0]) - (pts[2][1] - pts[1][1])) < 1e-3

    # Packing fills exact uniform buffer byte sizes for GLSL.
    preset = synapse_preset_for_level('surge')
    assert preset is not None
    segs = expand_synapse_segments(bolts2, now=1.35, preset=preset)
    count, packed_segs, packed_meta = pack_synapse_segments(segs)
    assert count == len(segs)
    assert len(packed_segs) == MAX_SYNAPSE_SEGMENTS * 4 * 4
    assert len(packed_meta) == MAX_SYNAPSE_SEGMENTS * 4 * 4

    # Follows active theme accent color.
    ide = _make_ide(tmp_path)
    ide.settings.theme_choice = 'rose_pine'
    ide.settings.synapse = 'surge'
    collected = collect_workspace_shader_effects(
        {'panels': {'explore': pygame.Rect(0, 0, 1280, 800)}},
        ide,
        synapse_bolts=bolts2,
        time_seconds=1.35,
    )
    assert len(collected) == 1
    assert collected[0].kind == 'synapse'
    assert collected[0].accent_color == ide.theme.accent

    # CPU renderer paints visible theme-colored laser pixels on dark and light surfaces.
    for level, light_mode in (('pulse', False), ('circuit', True), ('surge', False)):
        bg = (248, 249, 251) if light_mode else (18, 20, 26)
        surf = pygame.Surface((480, 320))
        surf.fill(bg)
        render_synapse_cpu(
            surf,
            level=level,
            bolts=(
                SynapseBolt(origin=(60.0, 80.0), target=(380.0, 220.0), born_at=1.0, duration=0.8),
            ),
            time_seconds=1.22,
            scale=1.0,
            light_mode=light_mode,
            accent_color=ide.theme.accent,
            focus_pos=(380.0, 220.0),
        )
        # Midpoint pixel differs from untouched background.
        changed = sum(
            1 for y in range(60, 240, 4) for x in range(50, 400, 4) if surf.get_at((x, y))[:3] != bg
        )
        assert changed > 25

    primary_dark, core_dark = synapse_theme_palette((235, 111, 146), light_mode=False)
    primary_light, core_light = synapse_theme_palette((235, 111, 146), light_mode=True)
    assert core_dark[0] > primary_dark[0] * 0.85
    assert primary_light[0] < primary_dark[0]


def test_synapse_panel_slide_fires_single_bolt_to_settled_position_without_chasing(
    tmp_path,
) -> None:
    from dandy_ide.infrastructure.effects.ambient.synapse import (
        SynapseTracker,
        resolve_synapse_focus,
    )
    from dandy_ide.infrastructure.workspace_renderer.layout.layout import layout

    ide = _make_ide(tmp_path)
    ide.settings.animations = True
    ide.settings.synapse = 'pulse'
    ide.select_panel('explore')
    ide.tick(1.0)

    tracker = SynapseTracker()
    rects0 = layout((1440, 900), ide)
    key0, pos0 = resolve_synapse_focus(rects0, ide)
    assert pos0 is not None
    assert tracker.step(pos0, now=1.0, level='pulse', focus_key=key0) == ()

    # Switch panel to Spec with slide animation active: frame 1 spawns ONE bolt to resting target.
    ide.select_panel('spec')
    assert ide.workspace.is_panel_transitioning is True
    rects_slide_1 = layout((1440, 900), ide)
    key1, pos1 = resolve_synapse_focus(rects_slide_1, ide)
    assert key1 != key0
    assert pos1 is not None
    bolts_after_switch = tracker.step(pos1, now=1.02, level='pulse', focus_key=key1)
    assert len(bolts_after_switch) == 1

    # Advancing the slide animation across multiple frames must NOT spawn chasing bolts!
    for step_idx in range(1, 10):
        ide.tick(0.03)
        rects_mid = layout((1440, 900), ide)
        mid_key, mid_pos = resolve_synapse_focus(rects_mid, ide)
        assert mid_key == key1
        bolts_mid = tracker.step(
            mid_pos, now=1.02 + step_idx * 0.03, level='pulse', focus_key=mid_key
        )
        assert len(bolts_mid) == 1
        assert bolts_mid[0] == bolts_after_switch[0]

    # Resting position after slide finishes should closely match where the single bolt targeted.
    ide.tick(1.0)
    assert ide.workspace.is_panel_transitioning is False
    rects_settled = layout((1440, 900), ide)
    _, settled_pos = resolve_synapse_focus(rects_settled, ide)
    assert settled_pos is not None
    assert abs(bolts_after_switch[0].target[0] - settled_pos[0]) < 90.0


def test_synapse_glsl_shader_compiles_and_renders_when_gl_available() -> None:
    try:
        import moderngl
    except ImportError:
        pytest.skip('moderngl not installed')
    try:
        ctx = moderngl.create_standalone_context(require=330)
    except Exception:
        pytest.skip('No standalone OpenGL 3.3 context available')

    from dandy_ide.infrastructure.effects.ambient.synapse import (
        SYNAPSE_FRAGMENT_SHADER_SOURCE,
        SynapseBolt,
        expand_synapse_segments,
        pack_synapse_segments,
        synapse_preset_for_level,
        synapse_theme_palette,
    )
    from dandy_ide.infrastructure.effects.ambient.desk_moths import AMBIENT_VERTEX_SHADER_SOURCE

    try:
        fbo = ctx.simple_framebuffer((160, 120))
        fbo.use()
        fbo.clear(0.0, 0.0, 0.0, 0.0)
        prog = ctx.program(
            vertex_shader=AMBIENT_VERTEX_SHADER_SOURCE,
            fragment_shader=SYNAPSE_FRAGMENT_SHADER_SOURCE,
        )
        vao = ctx.vertex_array(prog, [])
        preset = synapse_preset_for_level('surge')
        assert preset is not None
        bolt = SynapseBolt(origin=(20.0, 30.0), target=(140.0, 90.0), born_at=1.0, duration=0.8)
        segs = expand_synapse_segments((bolt,), now=1.22, preset=preset)
        seg_count, packed_segs, packed_meta = pack_synapse_segments(segs)
        accent_rgb, core_rgb = synapse_theme_palette((96, 165, 250), light_mode=False)

        prog['u_resolution'].value = (160.0, 120.0)
        prog['u_time'].value = 1.22
        prog['u_scale'].value = 1.0
        prog['u_is_light'].value = 0
        prog['u_mode'].value = preset.mode
        prog['u_intensity'].value = preset.intensity
        prog['u_glow'].value = preset.glow
        prog['u_accent'].value = accent_rgb
        prog['u_core'].value = core_rgb
        prog['u_focus'].value = (140.0, 90.0)
        prog['u_focus_active'].value = 1
        prog['u_segment_count'].value = seg_count
        prog['u_segments'].write(packed_segs)
        prog['u_seg_meta'].write(packed_meta)

        vao.render(moderngl.TRIANGLES, vertices=3)
        raw = fbo.read(components=4)
        lit_pixels = sum(1 for idx in range(3, len(raw), 4) if raw[idx] > 20)
        assert lit_pixels > 40
        vao.release()
        prog.release()
        fbo.release()
    finally:
        ctx.release()


def test_terminal_climate_tracker_freezes_when_idle_thaws_warms_and_blazes_when_active() -> None:
    from dandy_ide.infrastructure.effects.ambient.terminal_climate import (
        IGNITION_TEMPERATURE,
        TerminalClimateTracker,
    )

    tracker = TerminalClimateTracker()
    assert tracker.temperature == 0.0

    # Idle steps gradually freeze the console toward -1.0.
    assert tracker.step(active_workers=0, now=1.0, level='normal') == 0.0
    after_short_idle = tracker.step(active_workers=0, now=1.4, level='normal')
    assert after_short_idle < 0.0

    current_time = 1.4
    for _ in range(100):
        current_time += 0.4
        tracker.step(active_workers=0, now=current_time, level='normal')
    assert tracker.temperature == pytest.approx(-1.0)

    # Active agents thaw the ice first, then slowly heat up, then catch fire and climb toward +1.0.
    thawing_temp = tracker.step(active_workers=1, now=current_time + 0.5, level='normal')
    assert thawing_temp > -1.0
    assert thawing_temp < 0.0

    saw_warming_before_ignition = False
    saw_mid_blaze = False
    for _ in range(140):
        current_time += 0.4
        temp = tracker.step(active_workers=1, now=current_time, level='normal')
        if 0.02 < temp < IGNITION_TEMPERATURE:
            saw_warming_before_ignition = True
        if IGNITION_TEMPERATURE + 0.1 < temp < 0.85:
            saw_mid_blaze = True
    assert saw_warming_before_ignition is True
    assert saw_mid_blaze is True
    assert tracker.temperature == pytest.approx(1.0)

    # Multiple active agents heat faster than a single agent.
    single_tracker = TerminalClimateTracker(initial_temperature=0.0)
    multi_tracker = TerminalClimateTracker(initial_temperature=0.0)
    single_tracker.step(active_workers=1, now=0.0, level='normal')
    multi_tracker.step(active_workers=3, now=0.0, level='normal')
    for step_index in range(1, 20):
        single_tracker.step(active_workers=1, now=step_index * 0.4, level='normal')
        multi_tracker.step(active_workers=3, now=step_index * 0.4, level='normal')
    assert multi_tracker.temperature > single_tracker.temperature

    # Disabling resets temperature to neutral.
    assert tracker.step(active_workers=1, now=current_time + 0.5, level='off') == 0.0
    assert tracker.temperature == 0.0
    assert tracker.flame_phase == 0.0


def test_terminal_climate_flame_phase_is_monotonic_during_growth_and_shrink_at_high_uptime() -> (
    None
):
    from dandy_ide.infrastructure.effects.ambient.terminal_climate import (
        TERMINAL_CLIMATE_FRAGMENT_SHADER_SOURCE,
        TerminalClimateTracker,
    )

    tracker = TerminalClimateTracker(initial_temperature=0.30)
    now = 500.0
    tracker.step(active_workers=1, now=now, level='normal')
    dt = 1.0 / 60.0

    # Growing flame advances flame_phase smoothly and monotonically without uptime-scaled jumps.
    previous_phase = tracker.flame_phase
    for _ in range(120):
        now += dt
        tracker.step(active_workers=1, now=now, level='normal')
        phase_delta = tracker.flame_phase - previous_phase
        assert 2.5 * dt <= phase_delta <= 4.9 * dt
        previous_phase = tracker.flame_phase

    # Shrinking flame continues advancing flame_phase smoothly upward (never reverses or jitters).
    for _ in range(120):
        now += dt
        tracker.step(active_workers=0, now=now, level='normal')
        if tracker.temperature > 0.0:
            phase_delta = tracker.flame_phase - previous_phase
            assert 2.5 * dt <= phase_delta <= 4.9 * dt
            previous_phase = tracker.flame_phase

    assert 'u_time * scroll_speed' not in TERMINAL_CLIMATE_FRAGMENT_SHADER_SOURCE
    assert 'u_flame_phase' in TERMINAL_CLIMATE_FRAGMENT_SHADER_SOURCE


def test_terminal_climate_collect_and_cpu_render_ice_and_fire_dark_and_light(tmp_path) -> None:
    from dandy_ide.infrastructure.effects.ambient.terminal_climate import (
        render_terminal_climate_cpu,
    )
    from dandy_ide.infrastructure.effects.ui_shaders import collect_workspace_shader_effects
    from dandy_ide.infrastructure.workspace_renderer.layout.layout import layout

    ide = _make_ide(tmp_path)
    ide.settings.terminal_climate = 'intense'
    rects = layout((1280, 720), ide)

    collected_cold = collect_workspace_shader_effects(
        rects, ide, terminal_climate_temperature=-0.92, time_seconds=2.4
    )
    assert [effect.kind for effect in collected_cold] == ['terminal_climate']
    assert collected_cold[0].climate_temperature == pytest.approx(-0.92)
    assert collected_cold[0].console_rect is not None

    # Frozen state paints visible cool blue/cyan frost & icicles on console.
    for light_mode in (False, True):
        background = (248, 249, 251) if light_mode else (18, 20, 26)
        surface = pygame.Surface((640, 260))
        surface.fill(background)
        console_rect = pygame.Rect(0, 210, 640, 50)
        render_terminal_climate_cpu(
            surface,
            level='intense',
            console_rect=console_rect,
            temperature=-0.95,
            time_seconds=2.4,
            scale=1.0,
            light_mode=light_mode,
        )
        frozen_pixels = sum(
            1
            for y_coord in range(200, 258, 2)
            for x_coord in range(4, 636, 4)
            if surface.get_at((x_coord, y_coord))[:3] != background
        )
        assert frozen_pixels > 150

    # Higher fire temperature produces a taller rising blaze above the console than ignition.
    def _count_lit_rows_above(temperature: float) -> int:
        background = (18, 20, 26)
        surface = pygame.Surface((640, 320))
        surface.fill(background)
        console_rect = pygame.Rect(0, 280, 640, 40)
        render_terminal_climate_cpu(
            surface,
            level='normal',
            console_rect=console_rect,
            temperature=temperature,
            time_seconds=2.4,
            scale=1.0,
            light_mode=False,
        )
        return sum(
            1
            for y_coord in range(80, 278, 2)
            if any(
                surface.get_at((x_coord, y_coord))[:3] != background for x_coord in range(8, 632, 8)
            )
        )

    low_blaze_rows = _count_lit_rows_above(0.36)
    high_blaze_rows = _count_lit_rows_above(0.96)
    assert low_blaze_rows > 6
    assert high_blaze_rows > low_blaze_rows + 15


def test_terminal_climate_glsl_shader_compiles_and_renders_ice_and_fire_when_gl_available() -> None:
    try:
        import moderngl
    except ImportError:
        pytest.skip('moderngl not installed')
    try:
        ctx = moderngl.create_standalone_context(require=330)
    except Exception:
        pytest.skip('No standalone OpenGL 3.3 context available')

    from dandy_ide.infrastructure.effects.ambient.terminal_climate import (
        TERMINAL_CLIMATE_FRAGMENT_SHADER_SOURCE,
        terminal_climate_preset_for_level,
    )
    from dandy_ide.infrastructure.effects.ambient.desk_moths import AMBIENT_VERTEX_SHADER_SOURCE

    try:
        fbo = ctx.simple_framebuffer((240, 180))
        prog = ctx.program(
            vertex_shader=AMBIENT_VERTEX_SHADER_SOURCE,
            fragment_shader=TERMINAL_CLIMATE_FRAGMENT_SHADER_SOURCE,
        )
        vao = ctx.vertex_array(prog, [])
        preset = terminal_climate_preset_for_level('intense')
        assert preset is not None

        for temperature in (-0.92, 0.92):
            fbo.use()
            fbo.clear(0.0, 0.0, 0.0, 0.0)
            prog['u_resolution'].value = (240.0, 180.0)
            prog['u_time'].value = 2.4
            prog['u_scale'].value = 1.0
            prog['u_is_light'].value = 0
            prog['u_console_rect'].value = (0.0, 144.0, 240.0, 36.0)
            prog['u_temperature'].value = temperature
            prog['u_flame_phase'].value = 9.1
            prog['u_ice_intensity'].value = preset.ice_intensity
            prog['u_fire_intensity'].value = preset.fire_intensity
            prog['u_blaze_height'].value = preset.blaze_height
            vao.render(moderngl.TRIANGLES, vertices=3)
            raw = fbo.read(components=4)
            lit_pixels = sum(1 for index in range(3, len(raw), 4) if raw[index] > 20)
            assert lit_pixels > 200

        vao.release()
        prog.release()
        fbo.release()
    finally:
        ctx.release()


def test_shared_focus_target_serves_desk_moths_synapse_and_data_goblin(tmp_path) -> None:
    from dandy_ide.infrastructure.effects.ambient import (
        resolve_ambient_focus,
        resolve_ambient_focus_target,
        resolve_moth_focus_target,
        resolve_synapse_focus,
    )

    ide = _make_ide(tmp_path)
    spec = ide.create_spec('Track shared focus target across effects', name='Shared Focus')
    ide.select_spec(spec.id)
    ide.select_panel('spec')
    ide.tick(1.0)
    rects = layout((1280, 800), ide)

    shared_point = resolve_ambient_focus_target(rects, ide)
    assert shared_point is not None
    assert resolve_moth_focus_target(rects, ide) == shared_point
    assert resolve_synapse_focus(rects, ide) == resolve_ambient_focus(rects, ide)

    ide.settings.desk_moths = 'single'
    ide.settings.data_goblin = 'prospector'
    effects = collect_workspace_shader_effects(rects, ide, time_seconds=2.4)
    by_kind = {effect.kind: effect for effect in effects}
    assert set(by_kind) == {'desk_moths', 'data_goblin'}
    assert by_kind['desk_moths'].mouse == shared_point
    assert by_kind['data_goblin'].mouse == shared_point


def test_data_goblin_tracker_wanders_drops_binary_trail_digs_and_follows_focus() -> None:
    from dandy_ide.infrastructure.effects.ambient.data_goblin import DataGoblinTracker

    tracker = DataGoblinTracker()
    viewport = (1280, 800)
    focus_a = (320.0, 260.0)
    focus_b = (940.0, 520.0)

    saw_trail = False
    saw_digging = False
    saw_dug_bits = False
    bit_values: set[int] = set()
    now = 0.0
    snapshot = tracker.step(
        focus_a, now=now, level='hoarder', viewport_size=viewport, focus_key=('a',), scale=1.0
    )
    assert len(snapshot.goblins) == 1

    for _step in range(140):
        now += 0.05
        snapshot = tracker.step(
            focus_a, now=now, level='hoarder', viewport_size=viewport, focus_key=('a',), scale=1.0
        )
        if any(not particle.dug for particle in snapshot.particles):
            saw_trail = True
        if any(goblin.digging for goblin in snapshot.goblins):
            saw_digging = True
        if any(particle.dug for particle in snapshot.particles):
            saw_dug_bits = True
        bit_values.update(particle.bit for particle in snapshot.particles)

    assert saw_trail is True
    assert saw_digging is True
    assert saw_dug_bits is True
    assert bit_values == {0, 1}

    start_x = snapshot.goblins[0].x
    for _step in range(60):
        now += 0.05
        snapshot = tracker.step(
            focus_b, now=now, level='hoarder', viewport_size=viewport, focus_key=('b',), scale=1.0
        )
    assert snapshot.goblins[0].x > start_x + 200.0

    # Prospector produces noticeably fewer binary particles than Hoarder over the same duration.
    prospector_tracker = DataGoblinTracker()
    hoarder_tracker = DataGoblinTracker()
    prospector_particles = 0
    hoarder_particles = 0
    sim_now = 0.0
    for _step in range(120):
        sim_now += 0.05
        p_snap = prospector_tracker.step(
            focus_a, now=sim_now, level='prospector', viewport_size=viewport, focus_key=('a',)
        )
        h_snap = hoarder_tracker.step(
            focus_a, now=sim_now, level='hoarder', viewport_size=viewport, focus_key=('a',)
        )
        prospector_particles += len(p_snap.particles)
        hoarder_particles += len(h_snap.particles)
    assert prospector_particles > 0
    assert hoarder_particles > prospector_particles * 2


def test_data_goblin_collect_and_cpu_render_dark_and_light(tmp_path) -> None:
    from dandy_ide.infrastructure.effects.ambient.data_goblin import (
        data_goblin_bounds,
        render_data_goblin_cpu,
        simulate_data_goblin_preview,
    )

    ide = _make_ide(tmp_path)
    ide.settings.data_goblin = 'swarm'
    rects = layout((1280, 720), ide)
    collected = collect_workspace_shader_effects(rects, ide, time_seconds=2.4)
    assert [effect.kind for effect in collected] == ['data_goblin']
    assert collected[0].data_goblin is not None
    assert len(collected[0].data_goblin.goblins) == 3

    snapshot = simulate_data_goblin_preview(
        level='swarm',
        target=(320.0, 180.0),
        viewport_size=(640, 360),
        scale=1.0,
        duration_seconds=3.6,
        steps=72,
    )
    bounds = data_goblin_bounds(snapshot, scale=1.0, resolution=(640, 360))
    assert bounds is not None and bounds.width > 40 and bounds.height > 40

    for light_mode in (False, True):
        background = (248, 249, 251) if light_mode else (18, 20, 26)
        surface = pygame.Surface((640, 360))
        surface.fill(background)
        render_data_goblin_cpu(
            surface, level='swarm', snapshot=snapshot, scale=1.0, light_mode=light_mode
        )
        changed_pixels = sum(
            1
            for y_coord in range(0, 360, 2)
            for x_coord in range(0, 640, 2)
            if surface.get_at((x_coord, y_coord))[:3] != background
        )
        assert changed_pixels > 120


def test_data_goblin_glsl_shader_compiles_and_renders_when_gl_available() -> None:
    try:
        import moderngl
    except ImportError:
        pytest.skip('moderngl not installed')
    try:
        ctx = moderngl.create_standalone_context(require=330)
    except Exception:
        pytest.skip('No standalone OpenGL 3.3 context available')

    from dandy_ide.infrastructure.effects.ambient.data_goblin import (
        DATA_GOBLIN_FRAGMENT_SHADER_SOURCE,
        data_goblin_preset_for_level,
        pack_data_goblin_uniforms,
        simulate_data_goblin_preview,
    )
    from dandy_ide.infrastructure.effects.ambient.desk_moths import AMBIENT_VERTEX_SHADER_SOURCE

    try:
        fbo = ctx.simple_framebuffer((320, 200))
        prog = ctx.program(
            vertex_shader=AMBIENT_VERTEX_SHADER_SOURCE,
            fragment_shader=DATA_GOBLIN_FRAGMENT_SHADER_SOURCE,
        )
        vao = ctx.vertex_array(prog, [])
        preset = data_goblin_preset_for_level('hoarder')
        assert preset is not None
        snapshot = simulate_data_goblin_preview(
            level='hoarder',
            target=(160.0, 100.0),
            viewport_size=(320, 200),
            scale=1.0,
            duration_seconds=3.2,
            steps=64,
        )
        (
            goblin_count,
            packed_goblins,
            packed_goblin_meta,
            particle_count,
            packed_particles,
            packed_particle_meta,
        ) = pack_data_goblin_uniforms(snapshot)

        fbo.use()
        fbo.clear(0.0, 0.0, 0.0, 0.0)
        prog['u_resolution'].value = (320.0, 200.0)
        prog['u_time'].value = 2.4
        prog['u_scale'].value = 1.0
        prog['u_is_light'].value = 0
        prog['u_intensity'].value = float(preset.intensity)
        prog['u_binary_intensity'].value = float(preset.binary_intensity)
        prog['u_goblin_count'].value = int(goblin_count)
        prog['u_goblins'].write(packed_goblins)
        prog['u_goblin_meta'].write(packed_goblin_meta)
        prog['u_particle_count'].value = int(particle_count)
        prog['u_particles'].write(packed_particles)
        prog['u_particle_meta'].write(packed_particle_meta)
        vao.render(moderngl.TRIANGLES, vertices=3)
        raw = fbo.read(components=4)
        lit_pixels = sum(1 for index in range(3, len(raw), 4) if raw[index] > 20)
        assert lit_pixels > 150

        # Verify goblin aura smoothly fades to zero before g_bound (no clipped square edge).
        from dandy_ide.infrastructure.effects.ambient.data_goblin import (
            DataGoblinSnapshot,
            GoblinSprite,
        )

        solo_snapshot = DataGoblinSnapshot(
            goblins=(
                GoblinSprite(
                    x=160.0, y=100.0, facing=1.0, digging=False, phase=0.0, size=1.0, tint_index=0
                ),
            ),
            particles=(),
        )
        (solo_g_count, solo_g, solo_gm, solo_p_count, solo_p, solo_pm) = pack_data_goblin_uniforms(
            solo_snapshot
        )
        fbo.clear(0.0, 0.0, 0.0, 0.0)
        prog['u_goblin_count'].value = int(solo_g_count)
        prog['u_goblins'].write(solo_g)
        prog['u_goblin_meta'].write(solo_gm)
        prog['u_particle_count'].value = int(solo_p_count)
        prog['u_particles'].write(solo_p)
        prog['u_particle_meta'].write(solo_pm)
        vao.render(moderngl.TRIANGLES, vertices=3)
        solo_raw = fbo.read(components=4)
        # Pixel at distance 27px from goblin center (inside g_bound=30px, outside aura_radius=25px) must be fully transparent.
        edge_x = 160 + 27
        edge_y = 200 - 1 - 100
        edge_alpha = solo_raw[(edge_y * 320 + edge_x) * 4 + 3]
        assert edge_alpha == 0

        vao.release()
        prog.release()
        fbo.release()
    finally:
        ctx.release()
