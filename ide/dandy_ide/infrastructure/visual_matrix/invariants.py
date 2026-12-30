from __future__ import annotations

import pygame

from dandy_ide.domain.workspace import PANEL_IDS
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from dandy_ide.infrastructure.workspace_renderer.geometry import SceneLayout


def check_layout_invariants(rects: SceneLayout, viewport_size: tuple[int, int]) -> list[str]:
    violations: list[str] = []
    vw, vh = viewport_size
    viewport = pygame.Rect(0, 0, vw, vh)

    def _check_rect(label: str, r: pygame.Rect, *, inside: bool = True) -> None:
        if r.width < 0 or r.height < 0:
            violations.append(f'{label}: negative dimensions {r}')
            return
        if (
            inside
            and r.width > 0
            and r.height > 0
            and (r.left < -1 or r.top < -1 or r.right > vw + 1 or r.bottom > vh + 1)
        ):
            violations.append(f'{label}: extends outside viewport {viewport} -> {r}')

    top_bar = rects['top_bar']
    _check_rect('top_bar', top_bar)
    if top_bar.height <= 0 or top_bar.width != vw:
        violations.append(f'top_bar: unexpected geometry {top_bar}')
    for control_name in ('project_button', 'connection_button', 'settings_button', 'activity_icon'):
        control_rect = rects[control_name]
        _check_rect(f'top_bar.{control_name}', control_rect)
        if control_rect.top < top_bar.top or control_rect.bottom > top_bar.bottom:
            violations.append(
                f'top_bar.{control_name} exceeds top_bar vertically: {control_rect} vs {top_bar}'
            )
    if rects['project_button'].right > rects['connection_button'].left:
        violations.append(
            f'top_bar.project_button overlaps connection_button: {rects["project_button"]} vs {rects["connection_button"]}'
        )
    branch_btn = rects['branch_button']
    if branch_btn is not None:
        _check_rect('top_bar.branch_button', branch_btn)
        if branch_btn.top < top_bar.top or branch_btn.bottom > top_bar.bottom:
            violations.append(
                f'top_bar.branch_button exceeds top_bar vertically: {branch_btn} vs {top_bar}'
            )
        if branch_btn.left < rects['project_button'].right:
            violations.append(
                f'top_bar.branch_button overlaps project_button: {branch_btn} vs {rects["project_button"]}'
            )
        if branch_btn.right > rects['connection_button'].left:
            violations.append(
                f'top_bar.branch_button overlaps connection_button: {branch_btn} vs {rects["connection_button"]}'
            )

    prev_right: int | None = None
    for panel_id in PANEL_IDS:
        hdr = rects['headers'][panel_id]
        body = rects['panels'][panel_id]
        _check_rect(f'header[{panel_id}]', hdr)
        _check_rect(f'panel[{panel_id}]', body)
        if hdr.top < top_bar.bottom:
            violations.append(f'header[{panel_id}] overlaps top_bar: {hdr} vs {top_bar}')
        if body.top < hdr.bottom:
            violations.append(f'panel[{panel_id}] overlaps header: {body} vs {hdr}')
        if prev_right is not None and hdr.left < prev_right - 1:
            violations.append(
                f'header[{panel_id}] overlaps previous panel ({hdr.left} < {prev_right})'
            )
        prev_right = hdr.right

        footer = rects['footers'].get(panel_id)
        if footer is not None:
            _check_rect(f'footer[{panel_id}]', footer)
            if footer.top < body.bottom - 1:
                violations.append(f'footer[{panel_id}] overlaps body: {footer} vs {body}')

    terminal_widgets = rects['terminal']
    terminal_rect = terminal_widgets['rect']
    _check_rect('terminal.rect', terminal_rect)
    _check_rect('terminal.header', terminal_widgets['header'])
    if terminal_widgets['halt'] is not None:
        _check_rect('terminal.halt', terminal_widgets['halt'])
    if terminal_widgets['resume'] is not None:
        _check_rect('terminal.resume', terminal_widgets['resume'])
    if terminal_widgets['body'] is not None:
        _check_rect('terminal.body', terminal_widgets['body'])
    if terminal_widgets['search_bar'] is not None:
        _check_rect('terminal.search_bar', terminal_widgets['search_bar'])
    if terminal_rect.top < top_bar.bottom:
        violations.append(f'terminal overlaps top_bar: {terminal_rect} vs {top_bar}')
    for panel_id in PANEL_IDS:
        bottom_rect = rects['footers'].get(panel_id) or rects['panels'][panel_id]
        if bottom_rect.bottom > terminal_rect.top + 1:
            violations.append(
                f'panel[{panel_id}] overlaps terminal: {bottom_rect} vs {terminal_rect}'
            )
    pane_rects = [pane['rect'] for pane in terminal_widgets['panes']]
    for idx, pane_rect in enumerate(pane_rects):
        _check_rect(f'terminal.pane[{idx}]', pane_rect)
        if idx > 0 and pane_rect.left < pane_rects[idx - 1].right - 1:
            violations.append(f'terminal split panes overlap: {pane_rects[idx - 1]} vs {pane_rect}')

    explore_widgets = rects['widgets'].get('explore', {})
    for key in (
        'mode_files',
        'mode_changes',
        'mode_history',
        'commit_panel',
        'commit_input',
        'commit_ai_btn',
        'commit_amend_btn',
        'commit_submit_btn',
        'commit_undo_btn',
        'discard_banner',
        'discard_confirm',
        'discard_cancel',
        'repo_op_banner',
        'repo_op_continue',
        'repo_op_abort',
        'git_init_btn',
        'stage_hunk',
        'discard_hunk',
        'stage_lines_btn',
        'diff_view_toggle',
        'diff_split_toggle',
        'prev_hunk',
        'next_hunk',
        'commit_action_branch',
        'commit_action_cherry',
        'commit_action_revert',
        'commit_files_bar',
        'gutter_peek_bar',
        'gutter_peek_prev',
        'gutter_peek_next',
        'gutter_peek_revert',
        'gutter_peek_close',
        'image_zoom_in',
        'image_zoom_reset',
        'image_zoom_out',
        'image_backdrop',
        'image_source_toggle',
        'image_canvas',
        'compact_recent_area',
        'compact_changes_footer',
    ):
        rect = explore_widgets.get(key)
        if rect is not None:
            _check_rect(f'explore.{key}', rect)

    # Verify panel header filter inputs align flush with each FULL panel's list pane.
    for panel_id, list_pane_key in (
        ('explore', 'tree_pane'),
        ('discover', 'sidebar_pane'),
        ('spec', 'list_pane'),
        ('plan', 'list_pane'),
    ):
        p_widgets = rects['widgets'].get(panel_id, {})
        search_rect = p_widgets.get('search')
        list_pane_rect = p_widgets.get(list_pane_key)
        if search_rect is not None and list_pane_rect is not None:
            hdr = rects['headers'][panel_id]
            _check_rect(f'{panel_id}.search', search_rect)
            if not hdr.contains(search_rect):
                violations.append(f'{panel_id}.search outside header: {search_rect} vs {hdr}')
            if search_rect.width != list_pane_rect.width:
                violations.append(
                    f'{panel_id}.search width {search_rect.width} != {list_pane_key} width {list_pane_rect.width}'
                )

    if 'mode_files' in explore_widgets and 'mode_changes' in explore_widgets:
        explore_hdr = rects['headers']['explore']
        mf = explore_widgets['mode_files']
        mc = explore_widgets['mode_changes']
        mh = explore_widgets.get('mode_history')
        for label, mrect in (('mode_files', mf), ('mode_changes', mc)):
            if not explore_hdr.contains(mrect):
                violations.append(f'explore.{label} outside header: {mrect} vs {explore_hdr}')
        if mf.colliderect(mc):
            violations.append(f'explore.mode_files overlaps mode_changes: {mf} vs {mc}')
        if mh is not None:
            if not explore_hdr.contains(mh):
                violations.append(f'explore.mode_history outside header: {mh} vs {explore_hdr}')
            if mc.colliderect(mh):
                violations.append(f'explore.mode_changes overlaps mode_history: {mc} vs {mh}')

    if 'compact_recent_area' in explore_widgets:
        explore_body = rects['panels']['explore']
        compact_area = explore_widgets['compact_recent_area']
        compact_footer = explore_widgets.get('compact_changes_footer')
        if compact_footer is not None and compact_footer.top < compact_area.bottom:
            violations.append(
                f'explore.compact_changes_footer overlaps list area: {compact_footer} vs {compact_area}'
            )
        previous_row_bottom: int | None = None
        for row_index, (_file_path, row_rect) in enumerate(
            explore_widgets.get('compact_recent_rows', ())
        ):
            _check_rect(f'explore.compact_recent_row[{row_index}]', row_rect)
            if (
                row_rect.left < explore_body.left
                or row_rect.right > explore_body.right
                or row_rect.top < compact_area.top
                or row_rect.bottom > compact_area.bottom
            ):
                violations.append(
                    f'explore.compact_recent_row[{row_index}] outside compact area: {row_rect} vs {compact_area}'
                )
            if previous_row_bottom is not None and row_rect.top < previous_row_bottom:
                violations.append(
                    f'explore.compact_recent_row[{row_index}] overlaps previous row: {row_rect}'
                )
            previous_row_bottom = row_rect.bottom

    if rects['palette'] is not None:
        pal = rects['palette']
        pal_rect = pal['rect']
        _check_rect('palette.rect', pal_rect)
        _check_rect('palette.input', pal['input'])
        _check_rect('palette.filter_bar', pal['filter_bar'])
        _check_rect('palette.list_area', pal['list_area'])
        _check_rect('palette.footer', pal['footer'])
        if pal['input'].bottom > pal['filter_bar'].top + 1:
            violations.append(
                f'palette.input overlaps filter_bar: {pal["input"]} vs {pal["filter_bar"]}'
            )
        if pal['filter_bar'].bottom > pal['list_area'].top + 1:
            violations.append(
                f'palette.filter_bar overlaps list_area: {pal["filter_bar"]} vs {pal["list_area"]}'
            )
        if pal['list_area'].bottom > pal['footer'].top + 1:
            violations.append(
                f'palette.list_area overlaps footer: {pal["list_area"]} vs {pal["footer"]}'
            )
        prev_chip_right: int | None = None
        for idx, (_cat, _label, chip_rect) in enumerate(pal['category_chips']):
            _check_rect(f'palette.chip[{idx}]', chip_rect)
            if not pal['filter_bar'].contains(chip_rect):
                violations.append(
                    f'palette.chip[{idx}] outside filter_bar: {chip_rect} vs {pal["filter_bar"]}'
                )
            if prev_chip_right is not None and chip_rect.left < prev_chip_right:
                violations.append(f'palette.chip[{idx}] overlaps previous chip: {chip_rect}')
            prev_chip_right = chip_rect.right
        for idx, (_item, row_rect) in enumerate(pal['rows']):
            _check_rect(f'palette.row[{idx}]', row_rect)
            if not pal['list_area'].contains(row_rect):
                violations.append(
                    f'palette.row[{idx}] outside list_area: {row_rect} vs {pal["list_area"]}'
                )
    if rects['settings'] is not None:
        settings_w = rects['settings']
        s_rect = settings_w['rect']
        _check_rect('settings.rect', s_rect)
        _check_rect('settings.header', settings_w['header'])
        _check_rect('settings.close', settings_w['close'])
        _check_rect('settings.sidebar', settings_w['sidebar'])
        _check_rect('settings.content_pane', settings_w['content_pane'])
        _check_rect('settings.viewport', settings_w['viewport'])
        if settings_w['sidebar'].right > settings_w['content_pane'].left:
            violations.append(
                f'settings.sidebar overlaps content_pane: {settings_w["sidebar"]} vs {settings_w["content_pane"]}'
            )
        if settings_w['reset_keymap_button'] is not None:
            _check_rect('settings.reset_keymap_button', settings_w['reset_keymap_button'])
            if not settings_w['content_pane'].contains(settings_w['reset_keymap_button']):
                violations.append(
                    f'settings.reset_keymap_button outside content_pane: '
                    f'{settings_w["reset_keymap_button"]} vs {settings_w["content_pane"]}'
                )
        for idx, (_key, cat_rect) in enumerate(settings_w['categories']):
            _check_rect(f'settings.category[{idx}]', cat_rect)
            if not settings_w['sidebar'].contains(cat_rect):
                violations.append(
                    f'settings.category[{idx}] outside sidebar: {cat_rect} vs {settings_w["sidebar"]}'
                )
        if settings_w['scrollbar_track'] is not None:
            _check_rect('settings.scrollbar_track', settings_w['scrollbar_track'])
        if settings_w['scrollbar_thumb'] is not None:
            _check_rect('settings.scrollbar_thumb', settings_w['scrollbar_thumb'])
        for key, play_rect in settings_w['sound_play_buttons'].items():
            _check_rect(f'settings.sound_play[{key}]', play_rect)
            control_rect = settings_w['control_rects'].get(key)
            if control_rect is not None and play_rect.colliderect(control_rect):
                violations.append(
                    f'settings.sound_play[{key}] overlaps control_rect: {play_rect} vs {control_rect}'
                )
        for key, test_rect in settings_w['notification_test_buttons'].items():
            _check_rect(f'settings.notification_test[{key}]', test_rect)
            control_rect = settings_w['control_rects'].get(key)
            if control_rect is not None and test_rect.colliderect(control_rect):
                violations.append(
                    f'settings.notification_test[{key}] overlaps control_rect: {test_rect} vs {control_rect}'
                )
        settings_dd = settings_w['dropdown']
        if settings_dd is not None:
            _check_rect('settings.dropdown.menu_rect', settings_dd['menu_rect'])
            for idx, (_opt, item_rect) in enumerate(settings_dd['items']):
                _check_rect(f'settings.dropdown.item[{idx}]', item_rect)
                if not settings_dd['menu_rect'].contains(item_rect):
                    violations.append(
                        f'settings.dropdown.item[{idx}] outside menu: {item_rect} vs {settings_dd["menu_rect"]}'
                    )
    if rects['keymap'] is not None:
        _check_rect('keymap.rect', rects['keymap']['rect'])
    if rects['deviation_inspector'] is not None:
        di = rects['deviation_inspector']
        _check_rect('deviation_inspector.rect', di['rect'])
        _check_rect('deviation_inspector.body', di['body'])
        _check_rect('deviation_inspector.explain', di['explain'])
        _check_rect('deviation_inspector.plan_fix', di['plan_fix'])
        _check_rect('deviation_inspector.acknowledge', di['acknowledge'])
        if di['explain'].colliderect(di['next_button']):
            violations.append('deviation_inspector explain overlaps next_button')
        if di['explain'].colliderect(di['plan_fix']):
            violations.append('deviation_inspector explain overlaps plan_fix')
        if di['plan_fix'].colliderect(di['acknowledge']):
            violations.append('deviation_inspector plan_fix overlaps acknowledge')
        if di['plan_fix'].colliderect(di['next_button']):
            violations.append('deviation_inspector plan_fix overlaps next_button')
    if rects['question_inspector'] is not None:
        qi = rects['question_inspector']
        _check_rect('question_inspector.rect', qi['rect'])
        _check_rect('question_inspector.body', qi['body'])
        _check_rect('question_inspector.answer_field', qi['answer_field'])
        _check_rect('question_inspector.prev_button', qi['prev_button'])
        _check_rect('question_inspector.next_button', qi['next_button'])
        _check_rect('question_inspector.recommended_button', qi['recommended_button'])
        _check_rect('question_inspector.submit_button', qi['submit_button'])
        if qi['body'].colliderect(qi['answer_field']):
            violations.append('question_inspector body overlaps answer_field')
        if qi['answer_field'].colliderect(qi['submit_button']):
            violations.append('question_inspector answer_field overlaps submit_button')
    if rects['project_dropdown'] is not None:
        pd = rects['project_dropdown']
        _check_rect('project_dropdown.rect', pd['rect'])
        for idx, (_path, row_rect) in enumerate(pd['recent_rows']):
            _check_rect(f'project_dropdown.recent_rows[{idx}]', row_rect)
        for idx, (_path, remove_rect) in enumerate(pd['recent_remove_buttons']):
            _check_rect(f'project_dropdown.recent_remove_buttons[{idx}]', remove_rect)
            if idx < len(pd['recent_rows']) and not pd['recent_rows'][idx][1].contains(remove_rect):
                violations.append(
                    f'project_dropdown.recent_remove_buttons[{idx}] outside row: '
                    f'{remove_rect} vs {pd["recent_rows"][idx][1]}'
                )
        if pd['reset'] is not None:
            _check_rect('project_dropdown.reset', pd['reset'])
        if pd['cancel_reset'] is not None:
            _check_rect('project_dropdown.cancel_reset', pd['cancel_reset'])
        if pd['confirm_reset'] is not None:
            _check_rect('project_dropdown.confirm_reset', pd['confirm_reset'])
        if (
            pd['cancel_reset'] is not None
            and pd['confirm_reset'] is not None
            and pd['cancel_reset'].colliderect(pd['confirm_reset'])
        ):
            violations.append(
                f'project_dropdown cancel/confirm overlap: {pd["cancel_reset"]} vs {pd["confirm_reset"]}'
            )
    if rects['branch_dropdown'] is not None:
        bd = rects['branch_dropdown']
        _check_rect('branch_dropdown.rect', bd['rect'])
        _check_rect('branch_dropdown.refresh', bd['refresh'])
        if not bd['rect'].contains(bd['refresh']):
            violations.append(
                f'branch_dropdown refresh outside card: {bd["refresh"]} vs {bd["rect"]}'
            )
        init_repo_rect = bd.get('init_repo')
        if init_repo_rect is not None:
            _check_rect('branch_dropdown.init_repo', init_repo_rect)
            if not bd['rect'].contains(init_repo_rect):
                violations.append(
                    f'branch_dropdown init_repo outside card: {init_repo_rect} vs {bd["rect"]}'
                )
            if bd['refresh'].colliderect(init_repo_rect):
                violations.append(
                    f'branch_dropdown refresh overlaps init_repo: {bd["refresh"]} vs {init_repo_rect}'
                )
        else:
            for btn_key in ('fetch', 'pull', 'push'):
                btn_rect = bd[btn_key]
                assert btn_rect is not None
                _check_rect(f'branch_dropdown.{btn_key}', btn_rect)
                if bd['refresh'].colliderect(btn_rect):
                    violations.append(
                        f'branch_dropdown refresh overlaps {btn_key}: {bd["refresh"]} vs {btn_rect}'
                    )
            fetch_rect = bd['fetch']
            pull_rect = bd['pull']
            push_rect = bd['push']
            if (
                fetch_rect is not None
                and pull_rect is not None
                and push_rect is not None
                and (fetch_rect.colliderect(pull_rect) or pull_rect.colliderect(push_rect))
            ):
                violations.append(
                    f'branch_dropdown sync buttons overlap: {fetch_rect}, {pull_rect}, {push_rect}'
                )
            pull_rebase_rect = bd.get('pull_rebase')
            if pull_rebase_rect is not None and pull_rect is not None and push_rect is not None:
                _check_rect('branch_dropdown.pull_rebase', pull_rebase_rect)
                if pull_rect.colliderect(pull_rebase_rect) or pull_rebase_rect.colliderect(
                    push_rect
                ):
                    violations.append(
                        f'branch_dropdown pull_rebase overlaps sync row: {pull_rebase_rect}'
                    )
        for opt_key in (
            'tab_branches',
            'tab_stashes',
            'filter_input',
            'new_branch_input',
            'create_branch',
            'stash',
            'stash_pop',
            'stash_confirm',
            'stash_cancel',
        ):
            opt_rect = bd[opt_key]
            if opt_rect is not None:
                _check_rect(f'branch_dropdown.{opt_key}', opt_rect)
        if (
            bd['stash_cancel'] is not None
            and bd['stash_confirm'] is not None
            and bd['stash_cancel'].colliderect(bd['stash_confirm'])
        ):
            violations.append(
                f'branch_dropdown stash cancel/confirm overlap: {bd["stash_cancel"]} vs {bd["stash_confirm"]}'
            )
    if rects['connection_dropdown'] is not None:
        cd = rects['connection_dropdown']
        cd_rect = cd['rect']
        _check_rect('connection_dropdown.rect', cd_rect)
        _check_rect('connection_dropdown.refresh', cd['refresh'])
        _check_rect('connection_dropdown.edit_toggle', cd['edit_toggle'])
        for opt_key in ('open_config', 'reset_roles', 'save'):
            opt_rect = cd[opt_key]
            if opt_rect is not None:
                _check_rect(f'connection_dropdown.{opt_key}', opt_rect)
                if not cd_rect.contains(opt_rect):
                    violations.append(
                        f'connection_dropdown.{opt_key} outside card: {opt_rect} vs {cd_rect}'
                    )
        for ep_idx, ep_rect in cd['endpoint_rows']:
            _check_rect(f'connection_dropdown.endpoint_row[{ep_idx}]', ep_rect)
            if not cd_rect.contains(ep_rect):
                violations.append(
                    f'connection_dropdown.endpoint_row[{ep_idx}] outside card: {ep_rect} vs {cd_rect}'
                )
        for role, row_rect in cd['role_rows']:
            _check_rect(f'connection_dropdown.role_row[{role}]', row_rect)
            if not cd_rect.contains(row_rect):
                violations.append(
                    f'connection_dropdown.role_row[{role}] outside card: {row_rect} vs {cd_rect}'
                )
        for idx, (_role, _val, _is_clear, opt_rect) in enumerate(cd['role_options']):
            _check_rect(f'connection_dropdown.role_option[{idx}]', opt_rect)
            if not cd_rect.contains(opt_rect):
                violations.append(
                    f'connection_dropdown.role_option[{idx}] outside card: {opt_rect} vs {cd_rect}'
                )
    if rects['system_dropdown'] is not None:
        _check_rect('system_dropdown.rect', rects['system_dropdown']['rect'])
        _check_rect('system_dropdown.refresh', rects['system_dropdown']['refresh'])

    discover_widgets = rects['widgets'].get('discover', {})
    discover_dividers = [
        div_rect for _label, div_rect in discover_widgets.get('section_dividers', [])
    ]
    if discover_dividers:
        discover_body = rects['panels']['discover']
        chat_rects = [row_rect for _cid, row_rect in discover_widgets.get('chat_rows', [])]
        for div_index, div_rect in enumerate(discover_dividers):
            _check_rect(f'discover.section_divider[{div_index}]', div_rect)
            if (
                div_rect.left < discover_body.left
                or div_rect.right > discover_body.right
                or div_rect.top < discover_body.top
                or div_rect.bottom > discover_body.bottom
            ):
                violations.append(
                    f'discover.section_divider[{div_index}] outside panel body: {div_rect} vs {discover_body}'
                )
            for item_index, item_rect in enumerate(chat_rects):
                if div_rect.colliderect(item_rect):
                    violations.append(
                        f'discover.section_divider[{div_index}] overlaps chat[{item_index}]: {div_rect} vs {item_rect}'
                    )

    item_lists: dict[str, list[pygame.Rect]] = {}
    section_dividers_by_panel: dict[str, list[pygame.Rect]] = {}
    for panel_id in ('spec', 'plan'):
        panel_widgets = rects['widgets'].get(panel_id, {})
        if 'cards' in panel_widgets:
            item_rects = [card_rect for _item_id, card_rect in panel_widgets['cards']]
        elif 'plan_rows' in panel_widgets:
            item_rects = [
                row_rect for _item_id, row_rect, _promote, _demote in panel_widgets['plan_rows']
            ]
        elif 'task_rows' in panel_widgets:
            item_rects = [row_rect for _item_id, row_rect, _run_btn in panel_widgets['task_rows']]
        else:
            item_rects = []
        dividers = [div_rect for _label, div_rect in panel_widgets.get('section_dividers', [])]
        if dividers:
            section_dividers_by_panel[panel_id] = dividers
            panel_body = rects['panels'][panel_id]
            for div_index, div_rect in enumerate(dividers):
                _check_rect(f'{panel_id}.section_divider[{div_index}]', div_rect)
                if (
                    div_rect.left < panel_body.left
                    or div_rect.right > panel_body.right
                    or div_rect.top < panel_body.top
                    or div_rect.bottom > panel_body.bottom
                ):
                    violations.append(
                        f'{panel_id}.section_divider[{div_index}] outside panel body: {div_rect} vs {panel_body}'
                    )
                for item_index, item_rect in enumerate(item_rects):
                    if div_rect.colliderect(item_rect):
                        violations.append(
                            f'{panel_id}.section_divider[{div_index}] overlaps item[{item_index}]: {div_rect} vs {item_rect}'
                        )
        if item_rects:
            item_lists[panel_id] = item_rects
            panel_body = rects['panels'][panel_id]
            for item_index, item_rect in enumerate(item_rects):
                _check_rect(f'{panel_id}.item[{item_index}]', item_rect)
                if (
                    item_rect.left < panel_body.left
                    or item_rect.right > panel_body.right
                    or item_rect.top < panel_body.top
                    or item_rect.bottom > panel_body.bottom
                ):
                    violations.append(
                        f'{panel_id}.item[{item_index}] outside panel body: {item_rect} vs {panel_body}'
                    )

    expected_top: int | None = None
    expected_height: int | None = None
    expected_gap: int | None = None
    for panel_id, item_rects in item_lists.items():
        dividers = section_dividers_by_panel.get(panel_id, [])
        first_top = min([item_rects[0].top, *(div.top for div in dividers)])
        if expected_top is None:
            expected_top = first_top
        elif first_top != expected_top:
            violations.append(f'{panel_id}.item[0] top {first_top} != shared top {expected_top}')
        for item_index, item_rect in enumerate(item_rects):
            if expected_height is None:
                expected_height = item_rect.height
            elif item_rect.height != expected_height:
                violations.append(
                    f'{panel_id}.item[{item_index}] height {item_rect.height} != shared height {expected_height}'
                )
            if item_index > 0:
                prev_rect = item_rects[item_index - 1]
                separated_by_divider = any(
                    prev_rect.bottom <= div.top and div.bottom <= item_rect.top for div in dividers
                )
                if separated_by_divider:
                    continue
                spacing = item_rect.top - prev_rect.bottom
                if expected_gap is None:
                    expected_gap = spacing
                elif spacing != expected_gap:
                    violations.append(
                        f'{panel_id}.item[{item_index}] gap {spacing} != shared gap {expected_gap}'
                    )

    plan_widgets = rects['widgets'].get('plan', {})
    if 'list_pane' in plan_widgets and 'detail_pane' in plan_widgets:
        plan_list = plan_widgets['list_pane']
        plan_detail = plan_widgets['detail_pane']
        _check_rect('plan.list_pane', plan_list)
        _check_rect('plan.detail_pane', plan_detail)
        if plan_list.right > plan_detail.left:
            violations.append(f'plan.list_pane overlaps detail_pane: {plan_list} vs {plan_detail}')

    discover_widgets = rects['widgets'].get('discover', {})
    if 'sidebar' in discover_widgets and 'chat_pane' in discover_widgets:
        d_sidebar = discover_widgets['sidebar']
        d_chat = discover_widgets['chat_pane']
        _check_rect('discover.sidebar', d_sidebar)
        _check_rect('discover.chat_pane', d_chat)
        if d_sidebar.colliderect(d_chat):
            violations.append(f'discover.sidebar overlaps chat_pane: {d_sidebar} vs {d_chat}')
    if (
        'chat_input' in discover_widgets
        and 'send_btn' in discover_widgets
        and discover_widgets['chat_input'].colliderect(discover_widgets['send_btn'])
    ):
        violations.append('discover.chat_input overlaps send_btn')

    def _check_non_overlapping(
        group_label: str, named_rects: list[tuple[str, pygame.Rect]]
    ) -> None:
        for left_index in range(len(named_rects)):
            name_a, rect_a = named_rects[left_index]
            _check_rect(f'{group_label}.{name_a}', rect_a)
            for right_index in range(left_index + 1, len(named_rects)):
                name_b, rect_b = named_rects[right_index]
                if rect_a.colliderect(rect_b):
                    violations.append(
                        f'{group_label}.{name_a} overlaps {name_b}: {rect_a} vs {rect_b}'
                    )

    for panel_id, header_keys, toolbar_keys in (
        ('discover', ('toggle_archived', 'new_chat'), ()),
        (
            'spec',
            ('toggle_archived', 'new_spec'),
            ('edit_spec_name', 'status_btn', 'generate_plans', 'remake_btn', 'archive_btn'),
        ),
        (
            'plan',
            ('toggle_archived', 'new_plan'),
            (
                'edit_plan_name',
                'status_btn',
                'approve_btn',
                'cancel_approval_btn',
                'halt_agent',
                'generate_tasks',
                'archive_btn',
            ),
        ),
    ):
        panel_widgets = rects['widgets'].get(panel_id, {})
        header_rects = [(key, panel_widgets[key]) for key in header_keys if key in panel_widgets]
        if header_rects:
            _check_non_overlapping(f'{panel_id}.header', header_rects)
        toolbar_rects = [(key, panel_widgets[key]) for key in toolbar_keys if key in panel_widgets]
        if toolbar_rects:
            _check_non_overlapping(f'{panel_id}.toolbar', toolbar_rects)

    spec_widgets = rects['widgets'].get('spec', {})
    spec_pinned_rects = [
        (key, spec_widgets[key])
        for key in (
            'detail_header',
            'detail_viewport',
            'question_banner',
            'criterion_field',
            'add_criterion',
        )
        if key in spec_widgets
    ]
    if spec_pinned_rects:
        _check_non_overlapping('spec.detail_pinned', spec_pinned_rects)
    spec_scrolled_rects = [
        (key, spec_widgets[key])
        for key in (
            'completion_summary_box',
            'end_state_box',
            'zero_state_box',
            'criteria_box',
            'context_box',
            'timing_box',
        )
        if key in spec_widgets
    ]
    for left_index in range(len(spec_scrolled_rects)):
        name_a, rect_a = spec_scrolled_rects[left_index]
        _check_rect(f'spec.detail.{name_a}', rect_a, inside=False)
        for right_index in range(left_index + 1, len(spec_scrolled_rects)):
            name_b, rect_b = spec_scrolled_rects[right_index]
            if rect_a.colliderect(rect_b):
                violations.append(f'spec.detail.{name_a} overlaps {name_b}: {rect_a} vs {rect_b}')

    plan_pinned_rects = [
        (key, plan_widgets[key])
        for key in (
            'detail_header',
            'detail_viewport',
            'rollback_banner',
            'steer_notes_rect',
            'steer_input',
            'steer_send',
            'new_task_input',
            'add_task',
        )
        if key in plan_widgets
    ]
    if plan_pinned_rects:
        _check_non_overlapping('plan.detail_pinned', plan_pinned_rects)
    task_row_map = {
        tid: (row_rect, status_rect)
        for tid, row_rect, status_rect in plan_widgets.get('task_rows', ())
    }
    task_dev_acks = plan_widgets.get('task_deviation_acks', {})
    for tid, dev_rect in plan_widgets.get('task_deviation_banners', {}).items():
        _check_rect(f'plan.task_deviation[{tid}]', dev_rect, inside=False)
        if tid in task_row_map:
            row_rect, status_rect = task_row_map[tid]
            if not row_rect.contains(dev_rect):
                violations.append(
                    f'plan.task_deviation[{tid}] outside task row: {dev_rect} vs {row_rect}'
                )
            if dev_rect.bottom > status_rect.top:
                violations.append(
                    f'plan.task_deviation[{tid}] overlaps status row: {dev_rect} vs {status_rect}'
                )
        ack_rect = task_dev_acks.get(tid)
        if ack_rect is not None and not dev_rect.contains(ack_rect):
            violations.append(
                f'plan.task_deviation_ack[{tid}] outside deviation banner: {ack_rect} vs {dev_rect}'
            )
    plan_scrolled_rects = [
        (key, plan_widgets[key])
        for key in ('edit_plan_state', 'tasks_list_area')
        if key in plan_widgets
    ]
    for left_index in range(len(plan_scrolled_rects)):
        name_a, rect_a = plan_scrolled_rects[left_index]
        _check_rect(f'plan.detail.{name_a}', rect_a, inside=False)
        for right_index in range(left_index + 1, len(plan_scrolled_rects)):
            name_b, rect_b = plan_scrolled_rects[right_index]
            if rect_a.colliderect(rect_b):
                violations.append(f'plan.detail.{name_a} overlaps {name_b}: {rect_a} vs {rect_b}')

    return violations
