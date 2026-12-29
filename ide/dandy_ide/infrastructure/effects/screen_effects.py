from dataclasses import dataclass
import math

import pygame

from dandy_ide.infrastructure.effects.crt_effect import (
    SCANLINE_PERIOD,
    VIGNETTE_CURVE,
    VIGNETTE_SPAN,
    VIGNETTE_START,
    CrtEffect,
)


@dataclass(frozen=True)
class TubeTvPreset:
    curvature: float
    corner_radius: float
    bezel_pad: float
    chroma: float
    scanline: float
    bloom: float
    vignette: float
    glint: float
    jitter: float
    warmth: float


TUBE_TV_PRESETS: dict[str, TubeTvPreset] = {
    'subtle': TubeTvPreset(
        curvature=0.020,
        corner_radius=0.032,
        bezel_pad=0.005,
        chroma=0.0007,
        scanline=0.14,
        bloom=0.14,
        vignette=0.20,
        glint=0.04,
        jitter=0.0,
        warmth=0.03,
    ),
    'normal': TubeTvPreset(
        curvature=0.045,
        corner_radius=0.052,
        bezel_pad=0.010,
        chroma=0.0014,
        scanline=0.26,
        bloom=0.22,
        vignette=0.34,
        glint=0.07,
        jitter=0.0,
        warmth=0.06,
    ),
    'heavy': TubeTvPreset(
        curvature=0.075,
        corner_radius=0.074,
        bezel_pad=0.015,
        chroma=0.0024,
        scanline=0.38,
        bloom=0.32,
        vignette=0.46,
        glint=0.10,
        jitter=0.25,
        warmth=0.10,
    ),
    'vintage': TubeTvPreset(
        curvature=0.110,
        corner_radius=0.096,
        bezel_pad=0.020,
        chroma=0.0036,
        scanline=0.48,
        bloom=0.40,
        vignette=0.58,
        glint=0.13,
        jitter=0.58,
        warmth=0.16,
    ),
}


def tube_tv_preset_for_level(level: str) -> TubeTvPreset | None:
    return TUBE_TV_PRESETS.get(level.strip().lower())


def map_tube_tv_pointer(
    pos: tuple[int, int], size: tuple[int, int], level: str, *, gpu_accelerated: bool = True
) -> tuple[int, int]:
    """Map an OS window pointer coordinate to the exact UI coordinate displayed under it.

    Matches the Tube TV barrel warp in ``SCREEN_FRAGMENT_SHADER_SOURCE`` (GPU) and
    ``_barrel_warp_surface_cpu`` (CPU) so hover highlights and clicks always land
    precisely on the visual element beneath the cursor.
    """
    preset = tube_tv_preset_for_level(level)
    if preset is None:
        return pos
    width, height = size
    if width <= 1 or height <= 1:
        return pos

    cx = (float(pos[0]) / float(width)) * 2.0 - 1.0
    cy = (float(pos[1]) / float(height)) * 2.0 - 1.0
    if gpu_accelerated:
        curved_x = cx * (1.0 + preset.bezel_pad)
        curved_y = cy * (1.0 + preset.bezel_pad)
        r2 = curved_x * curved_x + curved_y * curved_y
        warped_x = curved_x * (1.0 + preset.curvature * r2)
        warped_y = curved_y * (1.0 + preset.curvature * r2)
    else:
        # verified-live: exact inverse of the two-pass separable CPU barrel warp so GPU/CPU presets match.
        scale_pad = 1.0 + preset.bezel_pad
        warped_y = cy * scale_pad * (1.0 + preset.curvature * 0.62 * cx * cx)
        warped_x = cx * scale_pad * (1.0 + preset.curvature * 0.62 * warped_y * warped_y)

    ui_x = round((warped_x * 0.5 + 0.5) * float(width))
    ui_y = round((warped_y * 0.5 + 0.5) * float(height))
    return (ui_x, ui_y)


BLUEPRINT_MODE_CODES: dict[str, int] = {'off': 0, 'trace': 1, 'classic': 2, 'vellum': 3}


def blueprint_mode_code(level: str) -> int:
    return BLUEPRINT_MODE_CODES.get(level.strip().lower(), 0)


SCREEN_VERTEX_SHADER_SOURCE = """
#version 330 core
out vec2 v_uv;
void main() {
    vec2 positions[3] = vec2[3](
        vec2(-1.0, -1.0),
        vec2( 3.0, -1.0),
        vec2(-1.0,  3.0)
    );
    vec2 position = positions[gl_VertexID];
    v_uv = position * 0.5 + 0.5;
    gl_Position = vec4(position, 0.0, 1.0);
}
"""


SCREEN_FRAGMENT_SHADER_SOURCE = f"""
#version 330 core
uniform sampler2D u_frame;
uniform vec2 u_resolution;
uniform float u_time;
uniform float u_scale;
uniform int u_is_light;

uniform int u_crt;
uniform float u_tube_curve;
uniform float u_tube_corner;
uniform float u_tube_pad;
uniform float u_tube_chroma;
uniform float u_tube_scanline;
uniform float u_tube_bloom;
uniform float u_tube_vignette;
uniform float u_tube_glint;
uniform float u_tube_jitter;
uniform float u_tube_warmth;

uniform int u_blueprint_mode;

in vec2 v_uv;
out vec4 f_color;

float hash21(vec2 p) {{
    p = fract(p * vec2(127.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}}

float sd_rounded_box(vec2 p, vec2 b, float r) {{
    vec2 q = abs(p) - b + vec2(r);
    return min(max(q.x, q.y), 0.0) + length(max(q, 0.0)) - r;
}}

float luma(vec3 c) {{
    return dot(c, vec3(0.299, 0.587, 0.114));
}}

vec3 apply_blueprint(vec3 base_color, vec2 uv, vec2 pixel, float scale) {{
    float minor_step = 24.0 * scale;
    float major_step = 120.0 * scale;
    vec2 m_mod = mod(pixel, minor_step);
    vec2 M_mod = mod(pixel, major_step);
    float minor_grid = (m_mod.x < 1.0 || m_mod.y < 1.0) ? 1.0 : 0.0;
    float major_grid = (M_mod.x < 1.2 || M_mod.y < 1.2) ? 1.0 : 0.0;

    // Corner registration crosshairs
    vec2 corner_d = min(pixel, u_resolution - pixel);
    float cross_offset = 18.0 * scale;
    float cross_arm = 7.0 * scale;
    float cross_h = (abs(corner_d.y - cross_offset) < 1.1 && abs(corner_d.x - cross_offset) < cross_arm) ? 1.0 : 0.0;
    float cross_v = (abs(corner_d.x - cross_offset) < 1.1 && abs(corner_d.y - cross_offset) < cross_arm) ? 1.0 : 0.0;
    float crosshair = max(cross_h, cross_v);

    float grain = (hash21(floor(pixel * 0.75)) - 0.5) * 0.022;
    float lum = luma(base_color);
    float cmax = max(base_color.r, max(base_color.g, base_color.b));
    float cmin = min(base_color.r, min(base_color.g, base_color.b));
    float chroma = cmax - cmin;

    // Pure per-pixel signal (no neighbor Sobel blur) so 1px font strokes stay razor-sharp.
    float raw_fg = (u_is_light != 0) ? (1.0 - lum) : lum;
    float signal = clamp(max(raw_fg, chroma * 0.78), 0.0, 1.0);
    // Separate subtle card/panel surface lift from crisp text/border ink.
    float surface_lift = smoothstep(0.05, 0.20, signal) * (1.0 - smoothstep(0.22, 0.38, signal));
    float text_ink = smoothstep(0.16, 0.72, signal);
    float grid_mask = (1.0 - text_ink * 0.88);

    if (u_blueprint_mode == 1) {{
        // Trace mode: architectural drafting grid behind crisp untouched text + subtle cyan sheen
        vec3 grid_col = (u_is_light != 0) ? vec3(0.10, 0.42, 0.68) : vec3(0.32, 0.76, 0.98);
        float bg_only = 1.0 - smoothstep(0.18, 0.42, signal);
        vec3 out_col = mix(base_color, grid_col, (minor_grid * 0.055 + major_grid * 0.13) * bg_only);
        out_col = mix(out_col, grid_col, crosshair * 0.55);
        return clamp(out_col, 0.0, 1.0);
    }}

    if (u_blueprint_mode == 2) {{
        // Classic Cyanotype Blueprint: Prussian blue paper + crisp high-contrast white/cyan ink
        vec3 paper = vec3(0.048, 0.168, 0.340) + grain;
        vec3 panel_fill = vec3(0.078, 0.225, 0.420) + grain;
        vec3 grid_col = vec3(0.22, 0.49, 0.76);
        vec3 ink_col = vec3(0.93, 0.98, 1.00);
        // Preserve a subtle hint of semantic accent hue on saturated syntax/status tokens.
        vec3 accented_ink = mix(ink_col, mix(ink_col, base_color + vec3(0.28), 0.35), clamp(chroma * 1.4, 0.0, 1.0));
        vec3 out_col = mix(paper, panel_fill, surface_lift);
        out_col = mix(out_col, grid_col, (minor_grid * 0.14 + major_grid * 0.28) * grid_mask);
        out_col = mix(out_col, accented_ink, text_ink);
        out_col = mix(out_col, ink_col, crosshair * 0.75);
        return clamp(out_col, 0.0, 1.0);
    }}

    // Vellum mode: warm vintage drafting parchment + razor-sharp deep indigo-sepia ink
    vec3 paper = vec3(0.952, 0.918, 0.838) + grain;
    vec3 panel_fill = vec3(0.912, 0.872, 0.785) + grain;
    vec3 grid_col = vec3(0.76, 0.71, 0.61);
    vec3 ink_col = vec3(0.09, 0.14, 0.25);
    vec3 accented_ink = mix(ink_col, mix(ink_col, base_color * 0.55, 0.38), clamp(chroma * 1.4, 0.0, 1.0));
    vec3 out_col = mix(paper, panel_fill, surface_lift);
    out_col = mix(out_col, grid_col, (minor_grid * 0.22 + major_grid * 0.40) * grid_mask);
    out_col = mix(out_col, accented_ink, text_ink);
    out_col = mix(out_col, ink_col, crosshair * 0.65);
    return clamp(out_col, 0.0, 1.0);
}}

void main() {{
    float scale = max(0.5, u_scale);
    vec2 uv = vec2(v_uv.x, 1.0 - v_uv.y);

    if (u_crt == 0) {{
        vec3 color = texture(u_frame, uv).rgb;
        if (u_blueprint_mode != 0) {{
            color = apply_blueprint(color, uv, uv * u_resolution, scale);
        }}
        f_color = vec4(color, 1.0);
        return;
    }}

    // Tube TV: curved convex CRT glass barrel distortion + rounded bezel casing
    bool default_tube = (
        u_tube_curve <= 0.0001
        && u_tube_scanline <= 0.0001
        && u_tube_bloom <= 0.0001
        && u_tube_vignette <= 0.0001
    );
    float t_curve = default_tube ? 0.045 : u_tube_curve;
    float t_corner = default_tube ? 0.052 : u_tube_corner;
    float t_pad = default_tube ? 0.010 : u_tube_pad;
    float t_chroma = default_tube ? 0.0014 : u_tube_chroma;
    float t_scanline = default_tube ? 0.26 : u_tube_scanline;
    float t_bloom = default_tube ? 0.22 : u_tube_bloom;
    float t_vignette = default_tube ? 0.34 : u_tube_vignette;
    float t_glint = default_tube ? 0.07 : u_tube_glint;
    float t_jitter = default_tube ? 0.0 : u_tube_jitter;
    float t_warmth = default_tube ? 0.06 : u_tube_warmth;

    vec2 centered = uv * 2.0 - 1.0;
    float aspect = u_resolution.x / max(u_resolution.y, 1.0);
    vec2 curved_c = centered * (1.0 + t_pad);
    float r2 = dot(curved_c, curved_c);
    vec2 warped_c = curved_c * (1.0 + t_curve * r2);
    vec2 sample_uv = warped_c * 0.5 + 0.5;

    // Rounded superellipse glass tube aperture
    vec2 aspect_p = vec2(warped_c.x * aspect, warped_c.y);
    vec2 aspect_b = vec2(aspect, 1.0);
    float bezel_dist = sd_rounded_box(aspect_p, aspect_b, t_corner);

    if (bezel_dist > 0.0 || sample_uv.x < 0.0 || sample_uv.x > 1.0 || sample_uv.y < 0.0 || sample_uv.y > 1.0) {{
        // Dark matte vintage TV housing around the rounded glass tube
        float rim = exp(-max(bezel_dist, 0.0) * 42.0);
        vec3 bezel_col = mix(vec3(0.028, 0.030, 0.036), vec3(0.11, 0.12, 0.14), rim * 0.55);
        f_color = vec4(bezel_col, 1.0);
        return;
    }}

    // Subtle analog horizontal sync micro-shimmer in Heavy/Vintage levels
    float roll_pos = (t_jitter > 0.001) ? fract(u_time * 0.18) : 0.0;
    if (t_jitter > 0.001) {{
        float roll_d18 = (sample_uv.y - roll_pos) * 18.0;
        float roll_band = exp(-(roll_d18 * roll_d18));
        sample_uv.x = clamp(
            sample_uv.x + sin(sample_uv.y * 190.0 + u_time * 18.0) * 0.00055 * t_jitter * (0.35 + roll_band),
            0.0,
            1.0
        );
    }}

    // Radial RGB phosphor chromatic aberration toward curved corners
    vec2 chroma_shift = warped_c * t_chroma;
    vec3 center_tex = texture(u_frame, sample_uv).rgb;
    vec3 color;
    color.r = texture(u_frame, clamp(sample_uv + chroma_shift, 0.0, 1.0)).r;
    color.g = center_tex.g;
    color.b = texture(u_frame, clamp(sample_uv - chroma_shift, 0.0, 1.0)).b;

    if (u_blueprint_mode != 0) {{
        color = apply_blueprint(color, sample_uv, sample_uv * u_resolution, scale);
    }}

    // Phosphor bloom (reusing center_tex eliminates 1 full-screen texture tap)
    if (t_bloom > 0.001) {{
        vec2 texel = 1.0 / max(u_resolution, vec2(1.0));
        vec3 raw_bloom = (
            texture(u_frame, clamp(sample_uv + vec2(-1.5, -1.5) * texel, 0.0, 1.0)).rgb +
            texture(u_frame, clamp(sample_uv + vec2( 0.0, -2.0) * texel, 0.0, 1.0)).rgb +
            texture(u_frame, clamp(sample_uv + vec2( 1.5, -1.5) * texel, 0.0, 1.0)).rgb +
            texture(u_frame, clamp(sample_uv + vec2(-2.0,  0.0) * texel, 0.0, 1.0)).rgb +
            center_tex +
            texture(u_frame, clamp(sample_uv + vec2( 2.0,  0.0) * texel, 0.0, 1.0)).rgb +
            texture(u_frame, clamp(sample_uv + vec2(-1.5,  1.5) * texel, 0.0, 1.0)).rgb +
            texture(u_frame, clamp(sample_uv + vec2( 0.0,  2.0) * texel, 0.0, 1.0)).rgb +
            texture(u_frame, clamp(sample_uv + vec2( 1.5,  1.5) * texel, 0.0, 1.0)).rgb
        ) / 9.0;
        if (u_blueprint_mode != 0) {{
            // Preserve cyanotype/vellum ink palette by tinting bloom from neighborhood luminance.
            float bloom_luma = (u_is_light != 0) ? (1.0 - luma(raw_bloom)) : luma(raw_bloom);
            color = min(vec3(1.0), color + color * bloom_luma * t_bloom);
        }} else {{
            color = min(vec3(1.0), color + raw_bloom * t_bloom);
        }}
    }}

    // Horizontal CRT scanlines + subtle aperture grille
    float pixel_y = floor(sample_uv.y * u_resolution.y);
    if (mod(pixel_y, {float(SCANLINE_PERIOD):.1f}) < 1.0) {{
        color *= 1.0 - t_scanline;
    }}
    float pixel_x = floor(sample_uv.x * u_resolution.x);
    if (t_scanline > 0.25 && mod(pixel_x, 3.0) < 1.0) {{
        color *= 0.96;
    }}

    // Subtle analog rolling luminance bar & vintage phosphor warmth
    if (t_jitter > 0.001) {{
        float roll_d14 = (sample_uv.y - roll_pos) * 14.0;
        float roll_band = exp(-(roll_d14 * roll_d14));
        color *= 1.0 + roll_band * 0.055 * t_jitter;
        float flicker = 1.0 + sin(u_time * 47.0) * 0.008 * t_jitter;
        color *= flicker;
    }}
    if (t_warmth > 0.001) {{
        vec3 warm_tint = vec3(1.0 + 0.10 * t_warmth, 1.0 + 0.03 * t_warmth, 1.0 - 0.14 * t_warmth);
        color = clamp(color * warm_tint, 0.0, 1.0);
    }}

    // Tube radial vignette + recessed inner bezel shadow
    float distance_from_center = length(warped_c);
    float falloff = pow(
        clamp((distance_from_center - {VIGNETTE_START:.6f}) / {VIGNETTE_SPAN:.6f}, 0.0, 1.0),
        {VIGNETTE_CURVE:.6f}
    );
    color *= 1.0 - (t_vignette * falloff);
    float inner_shadow = smoothstep(0.0, -0.045, bezel_dist);
    color *= 0.45 + 0.55 * inner_shadow;

    // Subtle curved CRT glass reflection sheen in upper-left quadrant
    if (t_glint > 0.001) {{
        float glint = exp(-dot(warped_c - vec2(-0.52, -0.58), warped_c - vec2(-0.52, -0.58)) * 4.2);
        color = min(vec3(1.0), color + vec3(0.75, 0.85, 0.95) * glint * t_glint);
    }}

    f_color = vec4(color, 1.0);
}}
"""


def _barrel_warp_surface_cpu(
    surface: pygame.Surface, curvature: float, bezel_pad: float
) -> pygame.Surface:
    """Fast two-pass separable convex barrel warp (~4ms on 1440x900) in pure pygame-ce."""
    width, height = surface.get_size()
    if width < 16 or height < 16 or curvature <= 0.001:
        return surface.copy()

    bg = (7, 8, 10)
    pass1 = pygame.Surface((width, height))
    pass1.fill(bg)
    row_slices = min(64, max(16, height // 14))
    pad_scale = 1.0 / (1.0 + bezel_pad)
    for row_idx in range(row_slices):
        y0 = (row_idx * height) // row_slices
        y1 = ((row_idx + 1) * height) // row_slices
        slice_h = max(1, y1 - y0)
        y_norm = ((y0 + y1) * 0.5 / float(height)) * 2.0 - 1.0
        squeeze = pad_scale / (1.0 + curvature * 0.62 * y_norm * y_norm)
        target_w = max(2, round(width * squeeze))
        src_strip = surface.subsurface((0, y0, width, slice_h))
        scaled_strip = pygame.transform.smoothscale(src_strip, (target_w, slice_h))
        pass1.blit(scaled_strip, ((width - target_w) // 2, y0))

    pass2 = pygame.Surface((width, height))
    pass2.fill(bg)
    col_slices = min(64, max(16, width // 20))
    for col_idx in range(col_slices):
        x0 = (col_idx * width) // col_slices
        x1 = ((col_idx + 1) * width) // col_slices
        slice_w = max(1, x1 - x0)
        x_norm = ((x0 + x1) * 0.5 / float(width)) * 2.0 - 1.0
        squeeze = pad_scale / (1.0 + curvature * 0.62 * x_norm * x_norm)
        target_h = max(2, round(height * squeeze))
        src_strip = pass1.subsurface((x0, 0, slice_w, height))
        scaled_strip = pygame.transform.smoothscale(src_strip, (slice_w, target_h))
        pass2.blit(scaled_strip, (x0, (height - target_h) // 2))

    return pass2


def _build_tv_bezel_overlay(size: tuple[int, int], preset: TubeTvPreset) -> pygame.Surface:
    width, height = size
    overlay = pygame.Surface((width, height), pygame.SRCALPHA)
    overlay.fill((7, 8, 10, 255))

    min_dim = min(width, height)
    pad_x = max(2, round(width * preset.bezel_pad * 0.45))
    pad_y = max(2, round(height * preset.bezel_pad * 0.45))
    radius = max(10, round(min_dim * preset.corner_radius * 0.55))
    inner = pygame.Rect(pad_x, pad_y, max(4, width - 2 * pad_x), max(4, height - 2 * pad_y))

    pygame.draw.rect(overlay, (0, 0, 0, 0), inner, border_radius=radius)
    pygame.draw.rect(
        overlay, (0, 0, 0, 120), inner, width=max(2, round(min_dim * 0.008)), border_radius=radius
    )
    pygame.draw.rect(
        overlay, (46, 52, 62, 160), inner.inflate(2, 2), width=2, border_radius=radius + 1
    )

    if preset.glint > 0.01:
        glint_w = max(16, width // 2)
        glint_h = max(12, height // 2)
        low_g = pygame.Surface((48, 32), pygame.SRCALPHA)
        max_a = min(46.0, preset.glint * 190.0)
        low_g.lock()
        try:
            for gy in range(32):
                ny = (gy + 0.5) / 32.0 - 0.36
                for gx in range(48):
                    nx = (gx + 0.5) / 48.0 - 0.34
                    d2 = (nx * nx) / 0.10 + (ny * ny) / 0.075
                    glow = math.exp(-d2 * 2.2)
                    a = round(glow * max_a)
                    if a > 1:
                        low_g.set_at((gx, gy), (195, 222, 248, a))
        finally:
            low_g.unlock()
        glint_surf = pygame.transform.smoothscale(low_g, (glint_w, glint_h))
        overlay.blit(glint_surf, (pad_x, pad_y))
    return overlay


class TubeTvCpuEffect:
    """CPU/headless fallback for Tube TV with convex barrel distortion and rounded glass bezel."""

    def __init__(self) -> None:
        self._cache_key: tuple[int, int, str] | None = None
        self._bezel: pygame.Surface | None = None
        self._crt: CrtEffect | None = None

    def release(self) -> None:
        self._cache_key = None
        self._bezel = None
        if self._crt is not None:
            self._crt.release()
            self._crt = None

    def apply(self, surface: pygame.Surface, level: str, *, time_seconds: float = 0.0) -> None:
        preset = tube_tv_preset_for_level(level)
        if preset is None:
            self.release()
            return
        size = surface.get_size()
        key = (size[0], size[1], level)
        if self._cache_key != key or self._bezel is None or self._crt is None:
            self._cache_key = key
            self._bezel = _build_tv_bezel_overlay(size, preset)
            self._crt = CrtEffect(
                scanline_period=SCANLINE_PERIOD,
                scanline_shade=round(preset.scanline * 215),
                glow_multiplier=round(preset.bloom * 195),
                vignette_strength=round(preset.vignette * 190),
            )

        warped = _barrel_warp_surface_cpu(surface, preset.curvature, preset.bezel_pad)
        surface.blit(warped, (0, 0))

        if preset.warmth > 0.02:
            warm_b = max(210, round(255 * (1.0 - 0.14 * preset.warmth)))
            surface.fill((255, 255, warm_b), special_flags=pygame.BLEND_RGB_MULT)

        if preset.jitter > 0.01:
            roll_y = int(((time_seconds * 0.18) % 1.0) * size[1])
            band_h = max(14, size[1] // 14)
            band = pygame.Surface((size[0], band_h), pygame.SRCALPHA)
            band.fill((220, 235, 255, round(14 * preset.jitter)))
            surface.blit(band, (0, max(0, roll_y - band_h // 2)))

        self._crt.apply(surface)
        surface.blit(self._bezel, (0, 0))


def apply_blueprint_cpu(
    surface: pygame.Surface, level: str, *, scale: float = 1.0, light_mode: bool = False
) -> None:
    """CPU/headless fallback for Blueprint (Trace, Classic cyanotype, Vellum parchment)."""
    mode = blueprint_mode_code(level)
    if mode == 0:
        return
    width, height = surface.get_size()
    if width <= 0 or height <= 0:
        return
    s = max(0.5, float(scale))

    if mode == 2:
        base = surface.copy()
        if light_mode:
            inv = pygame.Surface((width, height))
            inv.fill((255, 255, 255))
            inv.blit(base, (0, 0), special_flags=pygame.BLEND_RGB_SUB)
            base = inv
        base.fill((224, 242, 255), special_flags=pygame.BLEND_RGB_MULT)
        surface.fill((12, 43, 87))
        surface.blit(base, (0, 0), special_flags=pygame.BLEND_RGB_ADD)
        grid_minor = (60, 128, 196, 30)
        grid_major = (104, 172, 232, 64)
        mark_color = (224, 246, 255, 195)
    elif mode == 3:
        base = surface.copy()
        if not light_mode:
            inv = pygame.Surface((width, height))
            inv.fill((255, 255, 255))
            inv.blit(base, (0, 0), special_flags=pygame.BLEND_RGB_SUB)
            base = inv
        surface.fill((242, 233, 211))
        surface.blit(base, (0, 0), special_flags=pygame.BLEND_RGB_MULT)
        grid_minor = (166, 152, 128, 56)
        grid_major = (132, 118, 96, 102)
        mark_color = (42, 58, 86, 175)
    elif light_mode:
        grid_minor = (26, 108, 174, 26)
        grid_major = (22, 96, 164, 58)
        mark_color = (18, 92, 162, 145)
    else:
        grid_minor = (82, 194, 250, 22)
        grid_major = (94, 204, 255, 52)
        mark_color = (120, 216, 255, 145)

    overlay = pygame.Surface((width, height), pygame.SRCALPHA)
    minor_step = max(12, round(24.0 * s))
    major_step = minor_step * 5
    for x in range(0, width, minor_step):
        is_major = (x % major_step) == 0
        pygame.draw.line(overlay, grid_major if is_major else grid_minor, (x, 0), (x, height), 1)
    for y in range(0, height, minor_step):
        is_major = (y % major_step) == 0
        pygame.draw.line(overlay, grid_major if is_major else grid_minor, (0, y), (width, y), 1)

    offset = max(12, round(18.0 * s))
    arm = max(5, round(7.0 * s))
    for cx, cy in (
        (offset, offset),
        (width - offset, offset),
        (offset, height - offset),
        (width - offset, height - offset),
    ):
        pygame.draw.line(overlay, mark_color, (cx - arm, cy), (cx + arm, cy), 1)
        pygame.draw.line(overlay, mark_color, (cx, cy - arm), (cx, cy + arm), 1)

    surface.blit(overlay, (0, 0))
