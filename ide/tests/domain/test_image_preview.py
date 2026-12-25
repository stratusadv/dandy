import pytest

from dandy_ide.domain.explorer import (
    IMAGE_BACKDROP_CHECKER,
    IMAGE_BACKDROP_DARK,
    IMAGE_BACKDROP_LIGHT,
    IMAGE_ZOOM_MODE_FIT,
    IMAGE_ZOOM_MODE_MANUAL,
    Explorer,
    ImageMetadata,
    ImagePreview,
    file_icon_kind,
    format_byte_size,
    image_format_label,
    is_image_path,
    is_vector_image_path,
)


@pytest.mark.parametrize(
    ("path", "expected_image", "expected_vector", "expected_label"),
    [
        ("assets/logo.png", True, False, "PNG"),
        ("photo.JPG", True, False, "JPEG"),
        ("photo.jpeg", True, False, "JPEG"),
        ("banner.webp", True, False, "WEBP"),
        ("anim.gif", True, False, "GIF"),
        ("sprite.bmp", True, False, "BMP"),
        ("favicon.ico", True, False, "ICO"),
        ("scan.tiff", True, False, "TIFF"),
        ("icon.svg", True, True, "SVG"),
        ("main.py", False, False, "IMAGE"),
        ("readme.md", False, False, "IMAGE"),
    ],
)
def test_image_path_classification_and_format_labels(
    path, expected_image, expected_vector, expected_label
):
    assert is_image_path(path) is expected_image
    assert is_vector_image_path(path) is expected_vector
    assert image_format_label(path) == expected_label
    if expected_image:
        assert file_icon_kind(path.rsplit("/", 1)[-1], False) == "image"


def test_format_byte_size_scales_bytes_kilobytes_and_megabytes():
    assert format_byte_size(0) == "0 B"
    assert format_byte_size(512) == "512 B"
    assert format_byte_size(1536) == "1.5 KB"
    assert format_byte_size(2 * 1024 * 1024) == "2.0 MB"


def test_raster_fit_scale_never_upscales_small_images_and_fits_large_ones():
    small_png = ImagePreview("icon.png", 64, 64, 1200, "PNG")
    assert small_png.effective_scale(800, 600) == pytest.approx(1.0)
    assert small_png.target_dimensions(800, 600) == (64, 64)

    large_png = ImagePreview("hero.png", 1600, 800, 240_000, "PNG")
    assert large_png.effective_scale(800, 600) == pytest.approx(0.5)
    assert large_png.target_dimensions(800, 600) == (800, 400)


def test_vector_fit_scale_expands_small_svgs_to_comfortable_size_without_overflow():
    small_svg = ImagePreview("gear.svg", 24, 24, 881, "SVG", is_vector=True)
    rendered_width, rendered_height = small_svg.target_dimensions(
        800, 600, comfortable_vector_pixels=280.0
    )
    assert (rendered_width, rendered_height) == (280, 280)

    tight_width, tight_height = small_svg.target_dimensions(
        180, 120, comfortable_vector_pixels=280.0
    )
    assert (tight_width, tight_height) == (120, 120)


def test_zoom_steps_fit_toggle_pan_clamping_and_backdrop_cycle():
    preview = ImagePreview("logo.png", 256, 256, 18_432, "PNG", has_alpha=True)
    assert preview.zoom_mode == IMAGE_ZOOM_MODE_FIT
    assert preview.zoom_label() == "Fit"
    assert preview.backdrop == IMAGE_BACKDROP_CHECKER
    assert preview.backdrop_label == "Grid"

    assert preview.zoom_in(reference_scale=1.0) == pytest.approx(1.5)
    assert preview.zoom_mode == IMAGE_ZOOM_MODE_MANUAL
    assert preview.zoom_label() == "150%"

    assert preview.zoom_in() == pytest.approx(2.0)
    assert preview.zoom_out() == pytest.approx(1.5)

    preview.pan(500.0, -500.0, animated=True)
    assert preview.is_animating is True
    preview.tick(1.0, animated=False)
    assert preview.pan_x == pytest.approx(500.0)
    preview.clamp_pan(512, 512, 400, 300)
    assert preview.pan_x == pytest.approx(56.0)
    assert preview.pan_y == pytest.approx(-106.0)

    assert preview.toggle_fit() == IMAGE_ZOOM_MODE_FIT
    assert preview.pan_x == pytest.approx(0.0)
    assert preview.toggle_fit() == IMAGE_ZOOM_MODE_MANUAL
    assert preview.zoom_level == pytest.approx(1.0)

    assert preview.cycle_backdrop() == IMAGE_BACKDROP_DARK
    assert preview.backdrop_label == "Dark"
    assert preview.cycle_backdrop() == IMAGE_BACKDROP_LIGHT
    assert preview.backdrop_label == "Light"
    assert preview.cycle_backdrop() == IMAGE_BACKDROP_CHECKER


def test_explorer_open_image_and_svg_source_toggle_and_clear_on_text_file():
    explorer = Explorer()
    metadata = ImageMetadata(
        width=24, height=24, file_size_bytes=420, format_label="SVG", has_alpha=True
    )
    preview = explorer.open_image(
        "/repo/icon.svg", metadata, source_text="<svg><circle/></svg>"
    )
    assert explorer.selected_file == "/repo/icon.svg"
    assert explorer.is_previewing_image is True
    assert preview.has_source is True
    assert explorer.language == "html"
    assert explorer.lines == ("<svg><circle/></svg>",)

    assert preview.toggle_source() is True
    assert explorer.is_previewing_image is False
    assert preview.toggle_source() is False
    assert explorer.is_previewing_image is True

    explorer.open_file("/repo/main.py")
    assert explorer.image_preview is None
    assert explorer.is_previewing_image is False
