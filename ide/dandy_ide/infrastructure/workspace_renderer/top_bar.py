import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.agent import ConnectionStatus
from dandy_ide.infrastructure.workspace_renderer.constants import (
    ICON_HEADER_PX,
    ICON_INLINE_PX,
    ICON_MICRO_PX,
)
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    BranchDropdownWidgets,
    ConnectionDropdownWidgets,
    ProjectDropdownWidgets,
    SceneLayout,
    SystemDropdownWidgets,
)
from dandy_ide.infrastructure.workspace_renderer.icons import (
    draw_gear_icon,
    draw_git_branch_icon,
    draw_spinner_icon,
)
from dandy_ide.infrastructure.workspace_renderer.widgets import Painter


def draw(
    painter: Painter,
    rects: SceneLayout,
    ide: IdeService,
    *,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    bar = rects['top_bar']
    theme = painter.theme

    pygame.draw.rect(painter.surface, theme.surface, bar)
    pygame.draw.line(
        painter.surface, theme.border, (bar.left, bar.bottom), (bar.right, bar.bottom), 1
    )

    project_rect = rects['project_button']
    project_hovered = mouse_pos is not None and project_rect.collidepoint(mouse_pos)
    if ide.workspace.project_dropdown_open:
        painter.box(project_rect, fill=theme.selected_row, radius=painter.scaled_pixels(4))
    elif project_hovered:
        painter.box(project_rect, fill=theme.box, radius=painter.scaled_pixels(4))

    chevron_reserve = painter.scaled_pixels(18)
    title_left = project_rect.left + painter.scaled_pixels(6)
    title_rect = pygame.Rect(
        title_left,
        project_rect.top,
        max(10, project_rect.right - chevron_reserve - title_left),
        project_rect.height,
    )
    painter.clipped(
        ide.project.name, title_rect, theme.text, small=True, pad=0, font=painter.small_bold_font
    )
    chevron_size = painter.scaled_pixels(ICON_MICRO_PX)
    chevron_center = (project_rect.right - painter.scaled_pixels(9), project_rect.centery)
    if not painter.icon(
        'ui/chevron_down',
        chevron_center,
        chevron_size,
        theme.icon_active
        if (ide.workspace.project_dropdown_open or project_hovered)
        else theme.icon_muted,
    ):
        chev = painter.glyphs(painter.small_font, '▾', theme.icon_muted)
        painter.surface.blit(
            chev,
            (chevron_center[0] - chev.get_width() // 2, chevron_center[1] - chev.get_height() // 2),
        )

    branch_rect = rects.get('branch_button')
    if ide.project.git_branch and branch_rect is not None:
        branch_hovered = mouse_pos is not None and branch_rect.collidepoint(mouse_pos)
        if ide.workspace.branch_dropdown_open:
            painter.box(branch_rect, fill=theme.selected_row, radius=painter.scaled_pixels(4))
        elif branch_hovered:
            painter.box(branch_rect, fill=theme.box, radius=painter.scaled_pixels(4))

        branch_icon_size = painter.scaled_pixels(ICON_INLINE_PX)
        icon_x = branch_rect.left + painter.scaled_pixels(6) + branch_icon_size // 2
        draw_git_branch_icon(
            painter,
            (icon_x, branch_rect.centery),
            branch_icon_size,
            theme.icon_active
            if (ide.workspace.branch_dropdown_open or branch_hovered)
            else theme.icon,
        )
        branch_chevron_reserve = painter.scaled_pixels(16)
        ab_text = ide.explorer.explorer.git_changes.ahead_behind.badge_text
        right_edge = branch_rect.right - branch_chevron_reserve
        if ab_text:
            ab_surf = painter.glyphs(painter.hint_font, ab_text, theme.muted)
            ab_x = right_edge - ab_surf.get_width() - painter.scaled_pixels(4)
            if ab_x > icon_x + branch_icon_size // 2 + painter.scaled_pixels(24):
                painter.surface.blit(
                    ab_surf, (ab_x, branch_rect.centery - ab_surf.get_height() // 2)
                )
                right_edge = ab_x - painter.scaled_pixels(4)
        text_left = icon_x + branch_icon_size // 2 + painter.scaled_pixels(5)
        painter.clipped(
            ide.project.git_branch,
            pygame.Rect(
                text_left, branch_rect.top, max(10, right_edge - text_left), branch_rect.height
            ),
            theme.accent,
            small=True,
            pad=0,
        )
        b_chev_center = (branch_rect.right - painter.scaled_pixels(8), branch_rect.centery)
        painter.icon(
            'ui/chevron_down',
            b_chev_center,
            chevron_size,
            theme.icon_active
            if (ide.workspace.branch_dropdown_open or branch_hovered)
            else theme.icon_muted,
        )

    conn_rect = rects['connection_button']
    conn_hovered = mouse_pos is not None and conn_rect.collidepoint(mouse_pos)
    info = ide.connection
    dot_color = theme.color(info.status.value)
    if ide.workspace.connection_dropdown_open:
        painter.box(conn_rect, fill=theme.selected_row, radius=conn_rect.height // 2)
    elif conn_hovered:
        painter.box(conn_rect, fill=theme.box, radius=conn_rect.height // 2)
    dot_x = conn_rect.left + painter.scaled_pixels(10)
    pygame.draw.circle(
        painter.surface, dot_color, (dot_x, conn_rect.centery), painter.scaled_pixels(3)
    )
    label_rect = pygame.Rect(
        dot_x + painter.scaled_pixels(8),
        conn_rect.top,
        max(10, conn_rect.width - painter.scaled_pixels(34)),
        conn_rect.height,
    )
    painter.clipped(info.label, label_rect, theme.text, small=True, pad=0)
    conn_chevron_color = (
        theme.icon_active
        if (ide.workspace.connection_dropdown_open or conn_hovered)
        else theme.icon_muted
    )
    if not painter.icon(
        'ui/chevron_down',
        (conn_rect.right - painter.scaled_pixels(10), conn_rect.centery),
        chevron_size,
        conn_chevron_color,
    ):
        chev = painter.glyphs(painter.small_font, '▾', conn_chevron_color)
        painter.surface.blit(
            chev,
            (
                conn_rect.right - painter.scaled_pixels(12),
                conn_rect.centery - chev.get_height() // 2,
            ),
        )

    settings_rect = rects['settings_button']
    spinner_rect = rects['activity_icon']
    settings_hovered = mouse_pos is not None and settings_rect.collidepoint(mouse_pos)
    header_icon_size = painter.scaled_pixels(ICON_HEADER_PX)

    _draw_icon_button(painter, settings_rect, active=ide.settings.open)
    draw_gear_icon(
        painter,
        settings_rect.center,
        header_icon_size,
        theme.icon_active if (ide.settings.open or settings_hovered) else theme.icon,
    )

    pressure_color = theme.pressure_color(ide.stats.pressure)
    is_busy = (ide.planning.active_worker_count + ide.discover.active_worker_count) > 0
    _draw_icon_button(painter, spinner_rect, active=ide.workspace.system_dropdown_open)
    draw_spinner_icon(
        painter,
        spinner_rect.center,
        header_icon_size,
        ide.workspace.spinner.angle_degrees,
        pressure_color,
        active=is_busy,
    )


def _draw_icon_button(painter: Painter, rect: pygame.Rect, active: bool) -> None:
    if active:
        painter.box(rect, fill=painter.theme.selected_row, radius=painter.scaled_pixels(4))


def draw_project_dropdown(
    painter: Painter,
    widgets: ProjectDropdownWidgets,
    ide: IdeService,
    *,
    active_field: str | None = None,
    buffer: str = '',
    cursor: int | None = None,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    rect = widgets['rect']
    theme = painter.theme
    painter.box(rect, border=theme.border_strong, fill=theme.overlay)

    pad = painter.scaled_pixels(12)
    inner_width = max(20, rect.width - 2 * pad)
    cursor_y = rect.top + pad

    title_height = painter.scaled_pixels(20)
    painter.clipped(
        ide.project.name,
        pygame.Rect(rect.left + pad, cursor_y, inner_width, title_height),
        theme.text,
        small=True,
        pad=0,
        font=painter.small_bold_font,
    )
    cursor_y += title_height

    path_height = painter.scaled_pixels(18)
    path_copy_sz = max(14, min(path_height, painter.scaled_pixels(18)))
    path_copy_rect = pygame.Rect(
        rect.right - pad - path_copy_sz,
        cursor_y + (path_height - path_copy_sz) // 2,
        path_copy_sz,
        path_copy_sz,
    )
    painter.copy_button(
        path_copy_rect,
        ide.project.root,
        'Copied project path',
        scope='project_dropdown',
        mouse_pos=mouse_pos,
        icon_px=11,
    )
    painter.clipped(
        ide.project.root,
        pygame.Rect(
            rect.left + pad,
            cursor_y,
            max(20, path_copy_rect.left - (rect.left + pad) - painter.scaled_pixels(4)),
            path_height,
        ),
        theme.muted,
        small=True,
        pad=0,
        font=painter.hint_font,
    )
    cursor_y += path_height

    divider_gap = painter.scaled_pixels(12)
    divider_y = cursor_y + divider_gap // 2
    pygame.draw.line(
        painter.surface,
        theme.border,
        (rect.left + pad, divider_y),
        (rect.right - pad, divider_y),
        1,
    )
    cursor_y += divider_gap

    if widgets['confirming']:
        warning_height = painter.scaled_pixels(20)
        painter.clipped(
            'Reset this workspace?',
            pygame.Rect(rect.left + pad, cursor_y, inner_width, warning_height),
            theme.warning,
            small=True,
            pad=0,
            font=painter.small_bold_font,
        )
        cursor_y += warning_height + painter.scaled_pixels(4)
        cancel_rect = widgets['cancel_reset']
        confirm_rect = widgets['confirm_reset']
        body_bottom = (
            cancel_rect.top - painter.scaled_pixels(6)
            if cancel_rect is not None
            else rect.bottom - pad
        )
        painter.wrapped_text(
            pygame.Rect(rect.left + pad, cursor_y, inner_width, max(12, body_bottom - cursor_y)),
            'Specs, plans, tasks, chats, and console history will be cleared. Project files stay untouched.',
            color=theme.muted,
            small=True,
            pad=0,
        )
        if cancel_rect is not None:
            painter.button(cancel_rect, 'Cancel', theme.muted)
        if confirm_rect is not None:
            painter.button(
                confirm_rect, 'Confirm Reset', theme.color('status_errored'), primary=True
            )
        return

    recent_rows = widgets['recent_rows']
    if recent_rows:
        section_h = painter.scaled_pixels(16)
        painter.clipped(
            'RECENT PROJECTS',
            pygame.Rect(rect.left + pad, cursor_y, inner_width, section_h),
            theme.muted,
            small=True,
            pad=0,
            font=painter.hint_font,
        )
        for project_path, row_rect in recent_rows:
            is_hovered = mouse_pos is not None and row_rect.collidepoint(mouse_pos)
            if is_hovered:
                pygame.draw.rect(
                    painter.surface,
                    theme.selected_row,
                    row_rect,
                    border_radius=painter.scaled_pixels(4),
                )
            folder_name = project_path.rstrip('/\\').split('/')[-1] or project_path
            half_h = row_rect.height // 2
            painter.clipped(
                folder_name,
                pygame.Rect(
                    row_rect.left + painter.scaled_pixels(6),
                    row_rect.top + painter.scaled_pixels(1),
                    max(20, row_rect.width - painter.scaled_pixels(12)),
                    half_h,
                ),
                theme.accent if is_hovered else theme.text,
                small=True,
                pad=0,
            )
            painter.clipped(
                project_path,
                pygame.Rect(
                    row_rect.left + painter.scaled_pixels(6),
                    row_rect.top + half_h,
                    max(20, row_rect.width - painter.scaled_pixels(12)),
                    max(10, row_rect.height - half_h - painter.scaled_pixels(1)),
                ),
                theme.muted,
                small=True,
                pad=0,
                font=painter.hint_font,
            )

    open_input = widgets['open_path_input']
    open_btn = widgets['open_path_btn']
    if open_input is not None:
        is_active = active_field == 'project_open_path'
        painter.field(
            open_input,
            buffer if is_active else '',
            active=is_active,
            placeholder='Open folder path...',
            cursor=cursor if is_active else None,
        )
    if open_btn is not None:
        painter.button(
            open_btn,
            'Open',
            theme.accent,
            primary=active_field == 'project_open_path' and bool(buffer.strip()),
            hovered=mouse_pos is not None and open_btn.collidepoint(mouse_pos),
        )

    if open_input is not None:
        div2_y = open_input.bottom + divider_gap // 2
        pygame.draw.line(
            painter.surface, theme.border, (rect.left + pad, div2_y), (rect.right - pad, div2_y), 1
        )
        desc_top = open_input.bottom + divider_gap
    else:
        desc_top = cursor_y

    reset_rect = widgets['reset']
    body_bottom = (
        reset_rect.top - painter.scaled_pixels(4) if reset_rect is not None else rect.bottom - pad
    )
    painter.clipped(
        'Clear specs, plans, tasks, and chats.',
        pygame.Rect(rect.left + pad, desc_top, inner_width, max(12, body_bottom - desc_top)),
        theme.muted,
        small=True,
        pad=0,
        font=painter.hint_font,
    )
    if reset_rect is not None:
        painter.button(reset_rect, 'Reset Workspace', theme.color('status_errored'))


def draw_branch_dropdown(
    painter: Painter,
    widgets: BranchDropdownWidgets,
    ide: IdeService,
    *,
    active_field: str | None = None,
    buffer: str = '',
    cursor: int | None = None,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    rect = widgets['rect']
    theme = painter.theme
    changes = ide.explorer.explorer.git_changes
    painter.box(rect, border=theme.border_strong, fill=theme.overlay)

    pad = painter.scaled_pixels(12)
    inner_x = rect.left + pad
    inner_w = max(40, rect.width - 2 * pad)
    header_h = painter.scaled_pixels(20)
    header_rect = pygame.Rect(inner_x, rect.top + pad, inner_w, header_h)

    ab_text = changes.ahead_behind.badge_text
    busy_text = changes.git_busy_label if changes.git_busy else ''
    right_badge = busy_text or ab_text
    right_limit = header_rect.right
    if right_badge:
        badge_surf = painter.glyphs(
            painter.hint_font, right_badge, theme.accent if busy_text else theme.muted
        )
        badge_x = header_rect.right - badge_surf.get_width()
        painter.surface.blit(
            badge_surf, (badge_x, header_rect.centery - badge_surf.get_height() // 2)
        )
        right_limit = badge_x - painter.scaled_pixels(6)

    if ide.project.git_branch:
        br_copy_sz = max(14, min(header_h, painter.scaled_pixels(18)))
        br_copy_rect = pygame.Rect(
            right_limit - br_copy_sz, header_rect.centery - br_copy_sz // 2, br_copy_sz, br_copy_sz
        )
        if br_copy_rect.left > header_rect.left + painter.scaled_pixels(60):
            painter.copy_button(
                br_copy_rect,
                ide.project.git_branch,
                f'Copied branch {ide.project.git_branch}',
                scope='branch_dropdown',
                mouse_pos=mouse_pos,
                icon_px=11,
            )
            right_limit = br_copy_rect.left - painter.scaled_pixels(4)

    painter.clipped(
        'Branches',
        pygame.Rect(
            header_rect.left, header_rect.top, max(20, right_limit - header_rect.left), header_h
        ),
        theme.text,
        small=True,
        pad=0,
        font=painter.small_bold_font,
    )

    pull_label = (
        f'Pull ↓{changes.ahead_behind.behind}' if changes.ahead_behind.behind > 0 else 'Pull'
    )
    push_label = f'Push ↑{changes.ahead_behind.ahead}' if changes.ahead_behind.ahead > 0 else 'Push'
    painter.button(widgets['fetch'], 'Fetch', theme.muted, disabled=changes.git_busy)
    painter.button(
        widgets['pull'],
        pull_label,
        theme.accent if changes.ahead_behind.behind > 0 else theme.muted,
        disabled=changes.git_busy,
    )
    painter.button(
        widgets['push'],
        push_label,
        theme.color('git_added') if changes.ahead_behind.ahead > 0 else theme.muted,
        primary=changes.ahead_behind.ahead > 0 and not changes.git_busy,
        disabled=changes.git_busy,
    )

    div_y = widgets['fetch'].bottom + painter.scaled_pixels(5)
    pygame.draw.line(painter.surface, theme.border, (inner_x, div_y), (inner_x + inner_w, div_y), 1)

    if changes.pending_stash_switch_branch is not None:
        target = changes.pending_stash_switch_branch
        warn_y = div_y + painter.scaled_pixels(6)
        painter.clipped(
            f"Stash & switch to '{target}'?",
            pygame.Rect(inner_x, warn_y, inner_w, painter.scaled_pixels(20)),
            theme.warning,
            small=True,
            pad=0,
            font=painter.small_bold_font,
        )
        body_top = warn_y + painter.scaled_pixels(22)
        body_bottom = (
            widgets['stash_cancel'].top - painter.scaled_pixels(6)
            if widgets['stash_cancel'] is not None
            else rect.bottom - pad
        )
        painter.wrapped_text(
            pygame.Rect(inner_x, body_top, inner_w, max(20, body_bottom - body_top)),
            'Uncommitted edits block checkout. Stash them first, then switch.',
            color=theme.muted,
            small=True,
            pad=0,
        )
        if widgets['stash_cancel'] is not None:
            painter.button(widgets['stash_cancel'], 'Cancel', theme.muted)
        if widgets['stash_confirm'] is not None:
            painter.button(widgets['stash_confirm'], 'Stash & Switch', theme.warning, primary=True)
        return

    filter_rect = widgets['filter_input']
    if filter_rect is not None:
        filter_active = active_field == 'git_branch_filter'
        painter.field(
            filter_rect,
            buffer if filter_active else changes.branch_filter,
            active=filter_active,
            placeholder='Filter branches...',
            cursor=cursor if filter_active else None,
        )

    branches_by_name = {b.name: b for b in changes.branches}
    branch_rows = widgets['branch_rows']
    if not branch_rows and filter_rect is not None:
        painter.clipped(
            'No matching branches',
            pygame.Rect(
                inner_x,
                filter_rect.bottom + painter.scaled_pixels(8),
                inner_w,
                painter.scaled_pixels(22),
            ),
            theme.muted,
            small=True,
            pad=4,
        )
    else:
        for branch_name, row_rect in branch_rows:
            branch = branches_by_name.get(branch_name)
            is_current = branch.is_current if branch is not None else False
            is_hovered = mouse_pos is not None and row_rect.collidepoint(mouse_pos)
            if is_current:
                pygame.draw.rect(
                    painter.surface,
                    theme.selected_row,
                    row_rect,
                    border_radius=painter.scaled_pixels(4),
                )
            elif is_hovered:
                pygame.draw.rect(
                    painter.surface, theme.box, row_rect, border_radius=painter.scaled_pixels(4)
                )
            prefix = '✓ ' if is_current else '  '
            text_color = theme.accent if is_current else (theme.text if is_hovered else theme.muted)
            painter.clipped(f'{prefix}{branch_name}', row_rect, text_color, small=True, pad=6)

    new_input = widgets['new_branch_input']
    create_btn = widgets['create_branch']
    if new_input is not None:
        div2_y = new_input.top - painter.scaled_pixels(5)
        pygame.draw.line(
            painter.surface, theme.border, (inner_x, div2_y), (inner_x + inner_w, div2_y), 1
        )
        new_active = active_field == 'git_new_branch'
        painter.field(
            new_input,
            buffer if new_active else '',
            active=new_active,
            placeholder='New branch name...',
            cursor=cursor if new_active else None,
        )
    if create_btn is not None:
        painter.button(create_btn, '+', theme.accent, primary=True, disabled=changes.git_busy)
    if widgets['stash'] is not None:
        painter.button(widgets['stash'], 'Stash', theme.muted, disabled=changes.git_busy)
    if widgets['stash_pop'] is not None:
        painter.button(widgets['stash_pop'], 'Pop Stash', theme.muted, disabled=changes.git_busy)


def draw_connection_dropdown(
    painter: Painter,
    widgets: ConnectionDropdownWidgets,
    ide: IdeService,
    *,
    active_field: str | None = None,
    buffer: str = '',
    cursor: int | None = None,
    mouse_pos: tuple[int, int] | None = None,
) -> None:
    rect = widgets['rect']
    theme = painter.theme
    info = ide.connection
    painter.box(rect, border=theme.border_strong, fill=theme.overlay)

    pad = painter.scaled_pixels(12)
    line_h = painter.scaled_pixels(20)
    y = rect.top + pad
    inner_w = rect.width - 2 * pad

    dot_color = theme.color(info.status.value)
    status_title = (
        'Connected' if info.status == ConnectionStatus.CONNECTED else info.status.value.title()
    )
    dot_r = painter.scaled_pixels(4)
    dot_cy = y + line_h // 2
    pygame.draw.circle(painter.surface, dot_color, (rect.left + pad + dot_r, dot_cy), dot_r)
    header_rect = pygame.Rect(
        rect.left + pad + dot_r * 2 + painter.scaled_pixels(8),
        y,
        max(10, inner_w - dot_r * 2 - painter.scaled_pixels(8)),
        line_h,
    )
    painter.clipped(f'{status_title} - {info.provider}', header_rect, dot_color, small=True, pad=0)
    y += line_h
    painter.clipped(
        info.detail,
        pygame.Rect(rect.left + pad, y, inner_w, line_h),
        theme.muted,
        small=True,
        pad=0,
    )
    y += line_h

    if widgets['editing']:
        divider_y = y + painter.scaled_pixels(6)
        pygame.draw.line(
            painter.surface,
            theme.border,
            (rect.left + pad, divider_y),
            (rect.right - pad, divider_y),
            1,
        )
        ws = ide.workspace
        masked_key = (
            ''
            if not ws.llm_draft_api_key.strip()
            else (
                '•' * len(ws.llm_draft_api_key.strip())
                if len(ws.llm_draft_api_key.strip()) <= 6
                else f'{ws.llm_draft_api_key.strip()[:3]}••••{ws.llm_draft_api_key.strip()[-4:]}'
            )
        )
        form_rows: tuple[tuple[str, str, pygame.Rect | None, str, str], ...] = (
            (
                'API HOST',
                'llm_host',
                widgets['host_input'],
                ws.llm_draft_host,
                'e.g. api.openai.com or https://...',
            ),
            (
                'API KEY',
                'llm_api_key',
                widgets['api_key_input'],
                masked_key,
                'Paste API key (Ctrl+V)...',
            ),
            (
                'DEFAULT MODEL (Fast / Discover / Quick)',
                'llm_default_model',
                widgets['default_model_input'],
                ws.llm_draft_default_model,
                'e.g. gpt-4o-mini, qwen3-coder...',
            ),
            (
                'THINKING MODEL (Full Specs & Coding)',
                'llm_thinking_model',
                widgets['thinking_model_input'],
                ws.llm_draft_thinking_model,
                'e.g. o3-mini, claude-sonnet-4...',
            ),
        )
        label_h = painter.scaled_pixels(16)
        for label, field_id, field_rect, display_val, placeholder in form_rows:
            if field_rect is None:
                continue
            is_active = active_field == field_id
            painter.clipped(
                label,
                pygame.Rect(
                    field_rect.left,
                    field_rect.top - label_h - painter.scaled_pixels(2),
                    field_rect.width,
                    label_h,
                ),
                theme.accent if is_active else theme.muted,
                small=True,
                pad=0,
                font=painter.hint_font,
            )
            painter.field(
                field_rect,
                buffer if is_active else display_val,
                active=is_active,
                placeholder=placeholder,
                cursor=cursor if is_active else None,
            )
        painter.button(
            widgets['edit_toggle'],
            'Back',
            theme.muted,
            hovered=mouse_pos is not None and widgets['edit_toggle'].collidepoint(mouse_pos),
        )
        if widgets['save'] is not None:
            painter.button(
                widgets['save'],
                'Save & Test',
                theme.accent,
                primary=True,
                hovered=mouse_pos is not None and widgets['save'].collidepoint(mouse_pos),
            )
        return

    y += painter.scaled_pixels(4)

    painter.text('MODELS', (rect.left + pad, y), theme.muted, small=True)
    y += line_h
    if info.models:
        for role, model in info.models:
            painter.clipped(
                f'  {role}: {model}',
                pygame.Rect(rect.left + pad, y, inner_w, line_h),
                theme.text,
                small=True,
                pad=0,
            )
            y += line_h
    else:
        painter.clipped(
            '  (none configured)',
            pygame.Rect(rect.left + pad, y, inner_w, line_h),
            theme.muted,
            small=True,
            pad=0,
        )
        y += line_h

    y += painter.scaled_pixels(4)
    painter.text('SKILLS', (rect.left + pad, y), theme.muted, small=True)
    y += line_h
    skills_text = ', '.join(info.skills) if info.skills else '(none discovered)'
    painter.clipped(
        f'  {skills_text}',
        pygame.Rect(rect.left + pad, y, inner_w, line_h),
        theme.text if info.skills else theme.muted,
        small=True,
        pad=0,
    )
    y += line_h

    y += painter.scaled_pixels(4)
    painter.text('MCP', (rect.left + pad, y), theme.muted, small=True)
    y += line_h
    for srv in info.mcp_servers or ('dandy-ide mcp',):
        painter.clipped(
            f'  {srv}',
            pygame.Rect(rect.left + pad, y, inner_w, line_h),
            theme.text,
            small=True,
            pad=0,
        )
        y += line_h

    painter.button(
        widgets['edit_toggle'],
        'Edit Setup',
        theme.accent,
        hovered=mouse_pos is not None and widgets['edit_toggle'].collidepoint(mouse_pos),
    )
    painter.button(
        widgets['refresh'],
        'Refresh',
        theme.muted,
        hovered=mouse_pos is not None and widgets['refresh'].collidepoint(mouse_pos),
    )


def draw_system_dropdown(painter: Painter, widgets: SystemDropdownWidgets, ide: IdeService) -> None:
    rect = widgets['rect']
    theme = painter.theme
    stats = ide.stats
    pressure_color = theme.pressure_color(stats.pressure)
    painter.box(rect, border=theme.border_strong, fill=theme.overlay)

    padding = painter.scaled_pixels(12)
    inner_width = rect.width - 2 * padding
    cursor_y = rect.top + padding

    header_height = painter.scaled_pixels(22)
    dot_radius = painter.scaled_pixels(4)
    dot_center_y = cursor_y + header_height // 2
    pygame.draw.circle(
        painter.surface,
        pressure_color,
        (rect.left + padding + dot_radius, dot_center_y),
        dot_radius,
    )

    pressure_percent_text = f'{round(stats.pressure * 100)}%'
    percent_surface = painter.glyphs(painter.small_font, pressure_percent_text, pressure_color)
    percent_x = rect.right - padding - percent_surface.get_width()
    painter.surface.blit(
        percent_surface, (percent_x, cursor_y + (header_height - percent_surface.get_height()) // 2)
    )

    title_left = rect.left + padding + dot_radius * 2 + painter.scaled_pixels(8)
    title_rect = pygame.Rect(
        title_left,
        cursor_y,
        max(10, percent_x - title_left - painter.scaled_pixels(8)),
        header_height,
    )
    painter.clipped(
        f'System Pressure · {stats.pressure_label}', title_rect, theme.text, small=True, pad=0
    )
    cursor_y += header_height

    divider_gap = painter.scaled_pixels(10)
    divider_y = cursor_y + divider_gap // 2
    pygame.draw.line(
        painter.surface,
        theme.border,
        (rect.left + padding, divider_y),
        (rect.right - padding, divider_y),
        1,
    )
    cursor_y += divider_gap

    cpu_ratio = max(0.0, min(1.0, stats.processor_percent / 100.0))
    cpu_detail = f'{stats.processor_percent:.1f}%'
    if stats.load_average > 0.0:
        cpu_detail = f'{cpu_detail} · load {stats.load_average:.2f}'
    cursor_y = _draw_metric_bar(
        painter,
        rect.left + padding,
        cursor_y,
        inner_width,
        label='CPU',
        value_text=cpu_detail,
        ratio=cpu_ratio,
        bar_color=theme.pressure_color(cpu_ratio),
    )
    cursor_y += painter.scaled_pixels(10)

    memory_ratio = max(0.0, min(1.0, stats.memory / 100.0 if stats.memory > 1.0 else stats.memory))
    memory_percent = memory_ratio * 100.0
    memory_detail = f'{memory_percent:.1f}%'
    if stats.memory_total_gb > 0.0:
        memory_detail = (
            f'{memory_detail} · {stats.memory_used_gb:.1f}/{stats.memory_total_gb:.1f} GB'
        )
    cursor_y = _draw_metric_bar(
        painter,
        rect.left + padding,
        cursor_y,
        inner_width,
        label='MEMORY',
        value_text=memory_detail,
        ratio=memory_ratio,
        bar_color=theme.memory_color(memory_ratio),
    )
    cursor_y += painter.scaled_pixels(10)

    network_header_height = painter.scaled_pixels(18)
    painter.clipped(
        'NETWORK',
        pygame.Rect(rect.left + padding, cursor_y, inner_width, network_header_height),
        theme.muted,
        small=True,
        pad=0,
    )
    cursor_y += network_header_height + painter.scaled_pixels(2)

    row_height = painter.scaled_pixels(20)
    cursor_y = _draw_key_value_row(
        painter,
        rect.left + padding,
        cursor_y,
        inner_width,
        row_height,
        label='Up',
        value_text=_format_network_speed(stats.network_up),
        label_color=theme.muted,
        value_color=theme.text,
    )
    cursor_y = _draw_key_value_row(
        painter,
        rect.left + padding,
        cursor_y,
        inner_width,
        row_height,
        label='Down',
        value_text=_format_network_speed(stats.network_down),
        label_color=theme.muted,
        value_color=theme.text,
    )

    divider_y = cursor_y + divider_gap // 2
    pygame.draw.line(
        painter.surface,
        theme.border,
        (rect.left + padding, divider_y),
        (rect.right - padding, divider_y),
        1,
    )
    cursor_y += divider_gap

    agent_header_height = painter.scaled_pixels(20)
    active_workers = ide.planning.active_worker_count + ide.discover.active_worker_count
    agent_status = f'{active_workers} active' if active_workers > 0 else 'Idle'
    cursor_y = _draw_key_value_row(
        painter,
        rect.left + padding,
        cursor_y,
        inner_width,
        agent_header_height,
        label='Agents',
        value_text=agent_status,
        label_color=theme.text,
        value_color=theme.accent if active_workers > 0 else theme.muted,
    )
    cursor_y += painter.scaled_pixels(4)

    metrics = ide.agent_metrics
    stat_line_height = painter.scaled_pixels(18)
    cursor_y = _draw_stacked_agent_stat(
        painter,
        rect.left + padding,
        cursor_y,
        inner_width,
        stat_line_height,
        label='Turns',
        rate_text=f'{metrics.turns_per_second:.1f}/s',
        total_text=f'{_format_turns_count(metrics.total_turns)} total',
        rate_active=metrics.turns_per_second > 0.0,
    )
    cursor_y += painter.scaled_pixels(6)
    cursor_y = _draw_stacked_agent_stat(
        painter,
        rect.left + padding,
        cursor_y,
        inner_width,
        stat_line_height,
        label='Input Tokens',
        rate_text=_format_token_rate(metrics.input_tokens_per_second),
        total_text=f'{_format_token_count(metrics.total_input_tokens)} total',
        rate_active=metrics.input_tokens_per_second > 0.0,
    )
    cursor_y += painter.scaled_pixels(6)
    _draw_stacked_agent_stat(
        painter,
        rect.left + padding,
        cursor_y,
        inner_width,
        stat_line_height,
        label='Output Tokens',
        rate_text=_format_token_rate(metrics.output_tokens_per_second),
        total_text=f'{_format_token_count(metrics.total_output_tokens)} total',
        rate_active=metrics.output_tokens_per_second > 0.0,
    )

    painter.button(widgets['refresh'], 'Refresh', theme.muted)


def _format_network_speed(kbps: float) -> str:
    rate = max(0.0, kbps)
    if rate >= 1024.0:
        return f'{rate / 1024.0:.2f} MB/s'
    return f'{rate:.1f} KB/s'


def _format_turns_count(count: int) -> str:
    value = max(0, int(count))
    if value < 100_000:
        return f'{value:,}'
    return _format_token_count(value)


def _format_token_count(count: int) -> str:
    value = max(0, int(count))
    if value < 1_000:
        return f'{value}'
    if value < 1_000_000:
        return f'{value / 1_000.0:.1f}k'
    if value < 1_000_000_000:
        return f'{value / 1_000_000.0:.2f}M'
    return f'{value / 1_000_000_000.0:.2f}B'


def _format_token_rate(rate: float) -> str:
    value = max(0.0, rate)
    if value == 0.0:
        return '0/s'
    if value < 10.0:
        return f'{value:.1f}/s'
    if value < 1_000.0:
        return f'{round(value)}/s'
    if value < 1_000_000.0:
        return f'{value / 1_000.0:.1f}k/s'
    return f'{value / 1_000_000.0:.2f}M/s'


def _draw_key_value_row(
    painter: Painter,
    left: int,
    top: int,
    width: int,
    height: int,
    *,
    label: str,
    value_text: str,
    label_color: tuple[int, int, int],
    value_color: tuple[int, int, int],
) -> int:
    value_surface = painter.glyphs(painter.small_font, value_text, value_color)
    value_x = left + width - value_surface.get_width()
    painter.surface.blit(value_surface, (value_x, top + (height - value_surface.get_height()) // 2))
    painter.clipped(
        label,
        pygame.Rect(left, top, max(10, value_x - left - painter.scaled_pixels(8)), height),
        label_color,
        small=True,
        pad=0,
    )
    return top + height


def _draw_stacked_agent_stat(
    painter: Painter,
    left: int,
    top: int,
    width: int,
    line_height: int,
    *,
    label: str,
    rate_text: str,
    total_text: str,
    rate_active: bool,
) -> int:
    theme = painter.theme
    block_height = 2 * line_height
    rate_surface = painter.glyphs(
        painter.small_font, rate_text, theme.accent if rate_active else theme.muted
    )
    total_surface = painter.glyphs(painter.small_font, total_text, theme.text)

    right = left + width
    rate_x = right - rate_surface.get_width()
    total_x = right - total_surface.get_width()
    value_left = min(rate_x, total_x)

    painter.surface.blit(
        rate_surface, (rate_x, top + (line_height - rate_surface.get_height()) // 2)
    )
    painter.surface.blit(
        total_surface,
        (total_x, top + line_height + (line_height - total_surface.get_height()) // 2),
    )
    painter.clipped(
        label,
        pygame.Rect(left, top, max(10, value_left - left - painter.scaled_pixels(8)), block_height),
        theme.muted,
        small=True,
        pad=0,
    )
    return top + block_height


def _draw_metric_bar(
    painter: Painter,
    left: int,
    top: int,
    width: int,
    *,
    label: str,
    value_text: str,
    ratio: float,
    bar_color: tuple[int, int, int],
) -> int:
    theme = painter.theme
    label_height = painter.scaled_pixels(18)
    bar_gap = painter.scaled_pixels(4)
    bar_height = painter.scaled_pixels(7)

    value_surface = painter.glyphs(painter.small_font, value_text, theme.text)
    value_x = left + width - value_surface.get_width()
    painter.surface.blit(
        value_surface, (value_x, top + (label_height - value_surface.get_height()) // 2)
    )
    painter.clipped(
        label,
        pygame.Rect(left, top, max(10, value_x - left - painter.scaled_pixels(8)), label_height),
        theme.muted,
        small=True,
        pad=0,
    )

    bar_top = top + label_height + bar_gap
    track_rect = pygame.Rect(left, bar_top, width, bar_height)
    radius = max(2, bar_height // 2)
    pygame.draw.rect(painter.surface, theme.box, track_rect, border_radius=radius)
    fill_width = round(width * max(0.0, min(1.0, ratio)))
    if fill_width > 0:
        fill_rect = pygame.Rect(left, bar_top, max(radius * 2, min(width, fill_width)), bar_height)
        pygame.draw.rect(painter.surface, bar_color, fill_rect, border_radius=radius)
    pygame.draw.rect(painter.surface, theme.border, track_rect, width=1, border_radius=radius)
    return bar_top + bar_height
