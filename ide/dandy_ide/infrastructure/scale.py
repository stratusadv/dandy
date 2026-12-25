MINIMUM_PIXEL_SIZE = 1
DEFAULT_WINDOW_SIZE: tuple[int, int] = (1280, 800)
MONITOR_HORIZONTAL_MARGIN = 48
MONITOR_VERTICAL_MARGIN = 80


def scaled_pixel(value: float, scale: float) -> int:
    return max(MINIMUM_PIXEL_SIZE, round(value * scale))


def scaled_window_size(size: tuple[int, int], scale: float) -> tuple[int, int]:
    return scaled_pixel(size[0], scale), scaled_pixel(size[1], scale)


def rescale_window_geometry(
    current_size: tuple[int, int],
    current_pos: tuple[int, int] | None,
    old_scale: float,
    new_scale: float,
    *,
    minimum_size: tuple[int, int] = (640, 420),
    monitor_bounds: tuple[int, int, int, int] | None = None,
) -> tuple[tuple[int, int], tuple[int, int] | None]:
    """Preserve logical window proportions across a scale change and clamp inside target monitor."""
    safe_old = max(0.5, float(old_scale))
    safe_new = max(0.5, float(new_scale))
    logical_width = current_size[0] / safe_old
    logical_height = current_size[1] / safe_old
    target_w = max(minimum_size[0], round(logical_width * safe_new))
    target_h = max(minimum_size[1], round(logical_height * safe_new))

    if monitor_bounds is not None:
        mx, my, mw, mh = monitor_bounds
        if mw > 0 and mh > 0:
            max_w = max(minimum_size[0], mw - MONITOR_HORIZONTAL_MARGIN)
            max_h = max(minimum_size[1], mh - MONITOR_VERTICAL_MARGIN)
            target_w = min(target_w, max_w, mw)
            target_h = min(target_h, max_h, mh)

    target_pos: tuple[int, int] | None = current_pos
    if current_pos is not None and monitor_bounds is not None:
        mx, my, mw, mh = monitor_bounds
        if mw > 0 and mh > 0:
            old_center_x = current_pos[0] + current_size[0] / 2.0
            old_center_y = current_pos[1] + current_size[1] / 2.0
            desired_x = round(old_center_x - target_w / 2.0)
            desired_y = round(old_center_y - target_h / 2.0)
            max_x = mx + max(0, mw - target_w)
            max_y = my + max(0, mh - target_h)
            target_pos = (min(max(desired_x, mx), max_x), min(max(desired_y, my), max_y))

    return (target_w, target_h), target_pos
