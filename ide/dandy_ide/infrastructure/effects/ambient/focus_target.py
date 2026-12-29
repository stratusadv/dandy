from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

import pygame

from dandy_ide.domain.workspace import PANEL_IDS

if TYPE_CHECKING:
    from dandy_ide.application.ide_service import IdeService

_MODAL_KEYS: tuple[str, ...] = (
    'palette',
    'repo_search',
    'question_inspector',
    'deviation_inspector',
    'settings',
    'keymap',
)


def _rect_center(rect: object) -> tuple[float, float] | None:
    if isinstance(rect, pygame.Rect) and rect.width > 0 and rect.height > 0:
        return (float(rect.centerx), float(rect.centery))
    return None


def _resolve_modal_focus_target(
    rects: Mapping[str, object], ide: IdeService
) -> tuple[float, float] | None:
    palette = rects.get('palette')
    if isinstance(palette, Mapping):
        selected_item = ide.palette.palette.selected_item()
        rows = palette.get('rows')
        if selected_item is not None and isinstance(rows, list):
            for item_id, row_rect in rows:
                if item_id == selected_item.id:
                    center = _rect_center(row_rect)
                    if center is not None:
                        return center
        return _rect_center(palette.get('input_rect')) or _rect_center(palette.get('rect'))

    repo_search = rects.get('repo_search')
    if isinstance(repo_search, Mapping):
        selected_index = ide.explorer.explorer.repo_search.selected_index
        rows = repo_search.get('rows')
        if isinstance(rows, list):
            for match_index, row_rect in rows:
                if match_index == selected_index:
                    center = _rect_center(row_rect)
                    if center is not None:
                        return center
        return _rect_center(repo_search.get('query_input')) or _rect_center(repo_search.get('rect'))

    question_inspector = rects.get('question_inspector')
    if isinstance(question_inspector, Mapping):
        return _rect_center(question_inspector.get('answer_field')) or _rect_center(
            question_inspector.get('rect')
        )

    deviation_inspector = rects.get('deviation_inspector')
    if isinstance(deviation_inspector, Mapping):
        return _rect_center(deviation_inspector.get('acknowledge')) or _rect_center(
            deviation_inspector.get('rect')
        )

    settings_modal = rects.get('settings')
    if isinstance(settings_modal, Mapping):
        active_category = settings_modal.get('active_top_category')
        categories = settings_modal.get('categories')
        if isinstance(categories, list):
            for category_key, category_rect in categories:
                if category_key == active_category:
                    center = _rect_center(category_rect)
                    if center is not None:
                        return center
        return _rect_center(settings_modal.get('rect'))

    keymap_modal = rects.get('keymap')
    if isinstance(keymap_modal, Mapping):
        return _rect_center(keymap_modal.get('rect'))

    return None


def _resolve_explore_focus_target(
    panel_widgets: Mapping[str, object], ide: IdeService, active_field: str | None
) -> tuple[float, float] | None:
    explorer = ide.explorer.explorer
    if active_field == 'explore_search':
        return _rect_center(panel_widgets.get('search')) or _rect_center(
            panel_widgets.get('search_input')
        )
    if explorer.is_history_mode:
        selected_sha = explorer.git_changes.selected_commit_sha
        commits = panel_widgets.get('commit_rows')
        if isinstance(commits, list):
            for commit_sha, row_rect in commits:
                if commit_sha == selected_sha:
                    center = _rect_center(row_rect)
                    if center is not None:
                        return center
        return None
    if explorer.is_changes_mode:
        selected_key = explorer.git_changes.selected_key
        changes = panel_widgets.get('change_rows')
        if isinstance(changes, list):
            for row_kind, identifier, row_rect in changes:
                if row_kind != 'section' and identifier == selected_key:
                    center = _rect_center(row_rect)
                    if center is not None:
                        return center
        return None
    if explorer.focus_area == 'viewer':
        return _rect_center(panel_widgets.get('code_area'))
    selected_path = explorer.selected_path
    tree_rows = panel_widgets.get('tree_rows')
    if isinstance(tree_rows, list):
        for entry_path, _is_dir, row_rect in tree_rows:
            if entry_path == selected_path:
                center = _rect_center(row_rect)
                if center is not None:
                    return center
    return None


def _resolve_discover_focus_target(
    panel_widgets: Mapping[str, object], ide: IdeService, active_field: str | None
) -> tuple[float, float] | None:
    library = ide.discover.library
    if active_field == 'discover_input':
        return _rect_center(panel_widgets.get('input'))
    if active_field == 'discover_search':
        return _rect_center(panel_widgets.get('search'))
    if library.focus_area == 'chat':
        user_bubbles = panel_widgets.get('user_message_rects')
        if isinstance(user_bubbles, list) and user_bubbles:
            center = _rect_center(user_bubbles[-1])
            if center is not None:
                return center
        return _rect_center(panel_widgets.get('input')) or _rect_center(
            panel_widgets.get('messages_area')
        )
    selected_chat = library.selected_chat
    chat_rows = panel_widgets.get('chat_rows')
    if selected_chat is not None and isinstance(chat_rows, list):
        for chat_id, row_rect in chat_rows:
            if chat_id == selected_chat.id:
                center = _rect_center(row_rect)
                if center is not None:
                    return center
    return None


def _resolve_spec_focus_target(
    panel_widgets: Mapping[str, object], ide: IdeService, active_field: str | None
) -> tuple[float, float] | None:
    selected_spec = ide.planning.library.selected_spec
    if active_field == 'spec_search':
        return _rect_center(panel_widgets.get('search'))
    if active_field == 'spec_criterion':
        return _rect_center(panel_widgets.get('criterion_field')) or _rect_center(
            panel_widgets.get('criterion_input')
        )
    if ide.workspace.spec_focus_area == 'detail' and selected_spec is not None:
        if selected_spec.has_unanswered_questions:
            center = _rect_center(panel_widgets.get('question_banner'))
            if center is not None:
                return center
        return _rect_center(panel_widgets.get('end_state_box')) or _rect_center(
            panel_widgets.get('detail_header')
        )
    spec_rows = panel_widgets.get('spec_rows')
    if selected_spec is not None and isinstance(spec_rows, list):
        for spec_id, row_rect, *_rest in spec_rows:
            if spec_id == selected_spec.id:
                center = _rect_center(row_rect)
                if center is not None:
                    return center
    cards = panel_widgets.get('cards')
    if selected_spec is not None and isinstance(cards, list):
        for spec_id, card_rect in cards:
            if spec_id == selected_spec.id:
                center = _rect_center(card_rect)
                if center is not None:
                    return center
    return None


def _resolve_plan_focus_target(
    panel_widgets: Mapping[str, object], ide: IdeService, active_field: str | None
) -> tuple[float, float] | None:
    selected_plan = ide.planning.library.selected_plan
    if active_field == 'plan_search':
        return _rect_center(panel_widgets.get('search'))
    if active_field == 'plan_steer':
        return _rect_center(panel_widgets.get('steer_input'))
    if active_field == 'plan_task_input':
        return _rect_center(panel_widgets.get('new_task_input')) or _rect_center(
            panel_widgets.get('task_input')
        )
    if ide.workspace.plan_focus_area == 'tasks' and selected_plan is not None:
        selected_task_id = selected_plan.selected_task_id
        task_rows = panel_widgets.get('task_rows')
        if selected_task_id is not None and isinstance(task_rows, list):
            for task_id, row_rect, *_rest in task_rows:
                if task_id == selected_task_id:
                    center = _rect_center(row_rect)
                    if center is not None:
                        return center
    plan_rows = panel_widgets.get('plan_rows')
    if selected_plan is not None and isinstance(plan_rows, list):
        for plan_id, row_rect, *_rest in plan_rows:
            if plan_id == selected_plan.id:
                center = _rect_center(row_rect)
                if center is not None:
                    return center
    cards = panel_widgets.get('cards')
    if selected_plan is not None and isinstance(cards, list):
        for plan_id, card_rect in cards:
            if plan_id == selected_plan.id:
                center = _rect_center(card_rect)
                if center is not None:
                    return center
    return None


def resolve_ambient_focus_target(
    rects: Mapping[str, object] | None, ide: IdeService, *, active_field: str | None = None
) -> tuple[float, float] | None:
    """Resolve the focused UI element center shared by Desk Moths, Synapse, and Data Goblin."""
    if not rects:
        return None

    modal_center = _resolve_modal_focus_target(rects, ide)
    if modal_center is not None:
        return modal_center

    active_panel = ide.workspace.active_panel
    all_widgets = rects.get('widgets')
    panel_widgets = all_widgets.get(active_panel) if isinstance(all_widgets, Mapping) else None

    if isinstance(panel_widgets, Mapping):
        panel_resolvers = {
            'explore': _resolve_explore_focus_target,
            'discover': _resolve_discover_focus_target,
            'spec': _resolve_spec_focus_target,
            'plan': _resolve_plan_focus_target,
        }
        resolver = panel_resolvers.get(active_panel)
        if resolver is not None:
            center = resolver(panel_widgets, ide, active_field)
            if center is not None:
                return center

    panels = rects.get('panels')
    if isinstance(panels, Mapping):
        return _rect_center(panels.get(active_panel))
    return None


def _semantic_focus_key(
    rects: Mapping[str, object] | None, ide: IdeService, *, active_field: str | None = None
) -> tuple[object, ...]:
    """Build a stable semantic identity for the currently focused UI element."""
    if rects:
        if isinstance(rects.get('palette'), dict):
            selected_item = ide.palette.palette.selected_item()
            return ('palette', selected_item.id if selected_item is not None else None)
        if isinstance(rects.get('repo_search'), dict):
            return ('repo_search', ide.explorer.explorer.repo_search.selected_index)
        if isinstance(rects.get('question_inspector'), dict):
            return ('question_inspector', ide.workspace.inspected_question_id)
        if isinstance(rects.get('deviation_inspector'), dict):
            return ('deviation_inspector', ide.workspace.inspected_deviation_id)
        settings_modal = rects.get('settings')
        if isinstance(settings_modal, dict):
            return ('settings', settings_modal.get('active_top_category'))
        if isinstance(rects.get('keymap'), dict):
            return ('keymap', True)

    active_panel = ide.workspace.active_panel
    if active_panel == 'explore':
        explorer = ide.explorer.explorer
        if active_field:
            return ('explore', 'field', active_field)
        if explorer.is_history_mode:
            return ('explore', 'history', explorer.git_changes.selected_commit_sha)
        if explorer.is_changes_mode:
            return ('explore', 'changes', explorer.git_changes.selected_key)
        if explorer.focus_area == 'viewer':
            return ('explore', 'viewer', explorer.selected_file)
        return ('explore', 'tree', explorer.selected_path)
    if active_panel == 'discover':
        library = ide.discover.library
        if active_field:
            return ('discover', 'field', active_field)
        selected_chat = library.selected_chat
        return (
            'discover',
            library.focus_area,
            selected_chat.id if selected_chat is not None else None,
        )
    if active_panel == 'spec':
        if active_field:
            return ('spec', 'field', active_field)
        selected_spec = ide.planning.library.selected_spec
        return (
            'spec',
            ide.workspace.spec_focus_area,
            selected_spec.id if selected_spec is not None else None,
        )
    if active_panel == 'plan':
        if active_field:
            return ('plan', 'field', active_field)
        selected_plan = ide.planning.library.selected_plan
        selected_task = selected_plan.selected_task_id if selected_plan is not None else None
        return (
            'plan',
            ide.workspace.plan_focus_area,
            selected_plan.id if selected_plan is not None else None,
            selected_task if ide.workspace.plan_focus_area == 'tasks' else None,
        )
    return (active_panel, active_field)


def _project_into_settled_panel(
    point: tuple[float, float], rects: Mapping[str, object], ide: IdeService
) -> tuple[float, float]:
    """Project a sliding panel point into the panel's final resting horizontal slot."""
    if not ide.workspace.is_panel_transitioning:
        return point
    for modal_key in _MODAL_KEYS:
        if isinstance(rects.get(modal_key), dict):
            return point

    panels = rects.get('panels')
    if not isinstance(panels, dict):
        return point
    active_panel = ide.workspace.active_panel
    current_rect = panels.get(active_panel)
    if not isinstance(current_rect, pygame.Rect) or current_rect.width <= 0:
        return point

    top_bar = rects.get('top_bar')
    total_width = (
        int(top_bar.right)
        if isinstance(top_bar, pygame.Rect) and top_bar.right > 0
        else max(
            (rect.right for rect in panels.values() if isinstance(rect, pygame.Rect)), default=0
        )
    )
    if total_width <= 0:
        return point

    target_widths = ide.workspace.target_widths(total_width)
    target_left = 0
    for panel_id in PANEL_IDS:
        if panel_id == active_panel:
            break
        target_left += target_widths[panel_id]
    target_width = max(1, target_widths.get(active_panel, current_rect.width))

    relative_x = point[0] - float(current_rect.left)
    is_panel_center = abs(point[0] - float(current_rect.centerx)) <= 1.5
    in_detail_pane = (
        (active_panel == 'explore' and ide.explorer.explorer.focus_area == 'viewer')
        or (active_panel == 'discover' and ide.discover.library.focus_area == 'chat')
        or (active_panel == 'spec' and ide.workspace.spec_focus_area == 'detail')
        or (active_panel == 'plan' and ide.workspace.plan_focus_area == 'tasks')
    )
    if is_panel_center or in_detail_pane:
        ratio = max(0.0, min(1.0, relative_x / max(1.0, float(current_rect.width))))
        projected_x = float(target_left) + ratio * float(target_width)
    else:
        projected_x = float(target_left) + relative_x
    pad = min(16.0, target_width * 0.25)
    settled_x = max(
        float(target_left) + pad, min(float(target_left + target_width) - pad, projected_x)
    )
    return (settled_x, point[1])


def resolve_ambient_focus(
    rects: Mapping[str, object] | None, ide: IdeService, *, active_field: str | None = None
) -> tuple[tuple[object, ...] | None, tuple[float, float] | None]:
    """Resolve the semantic focus key and settled screen target shared by focus-driven effects."""
    if not rects:
        return (None, None)

    point = resolve_ambient_focus_target(rects, ide, active_field=active_field)
    if point is None:
        return (None, None)
    focus_key = _semantic_focus_key(rects, ide, active_field=active_field)
    settled_point = _project_into_settled_panel(point, rects, ide)
    return (focus_key, settled_point)
