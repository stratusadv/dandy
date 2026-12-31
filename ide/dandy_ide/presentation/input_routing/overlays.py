from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.palette import PaletteCategory
from dandy_ide.infrastructure.workspace_renderer.geometry import (
    SceneLayout,
    hovered_vertical_row_index,
)
from dandy_ide.presentation.input_routing.outcome import (
    ActivateField,
    ClearField,
    CommitField,
    CopyText,
    HandledClick,
    RoutingOutcome,
    StartDiagramPanDrag,
)


def _run_debug_action(action_id: str, service: IdeService) -> RoutingOutcome:
    if action_id == 'clear_logs':
        service.diagnostics.clear_recorded_errors()
    elif action_id == 'clear_console':
        service.clear_agent_console()
        service.diagnostics.refresh()
        if service.workspace.debug_inspector is not None:
            service.workspace.debug_inspector.set_notice('Cleared Agent Console entries')
    elif action_id == 'capture_stacks':
        service.diagnostics.capture_thread_stacks()
    elif action_id == 'save_flight':
        service.diagnostics.save_flight_now()
    elif action_id == 'clear_caches':
        service.request_window_action('clear_ui_caches')
        service.diagnostics.refresh()
        if service.workspace.debug_inspector is not None:
            service.workspace.debug_inspector.set_notice('Cleared UI glyph/wrap/block caches')
    elif action_id == 'git_refresh':
        service.trigger_git_refresh()
        if service.workspace.debug_inspector is not None:
            service.workspace.debug_inspector.set_notice('Triggered git refresh')
    return HandledClick()


def handle_click(
    position: tuple[int, int], rects: SceneLayout, service: IdeService
) -> RoutingOutcome:
    debug_w = rects['debug_inspector']
    if debug_w is not None:
        if debug_w['close'].collidepoint(position):
            service.close_debug_inspector()
            return ClearField()
        if debug_w['debug_logging_button'].collidepoint(position):
            service.diagnostics.toggle_live_debug_logging()
            return HandledClick()
        if debug_w['pause_button'].collidepoint(position):
            service.diagnostics.toggle_paused()
            return HandledClick()
        if debug_w['refresh_button'].collidepoint(position):
            service.diagnostics.refresh()
            if service.workspace.debug_inspector is not None:
                service.workspace.debug_inspector.set_notice('Refreshed diagnostics')
            return HandledClick()
        if debug_w['export_button'].collidepoint(position):
            exported = service.diagnostics.export_bundle()
            if exported is not None:
                return CopyText(str(exported), f'Exported {exported.name} (path copied)')
            return HandledClick()
        for tab_id, _label, tab_rect in debug_w['tabs']:
            if tab_rect.collidepoint(position):
                service.diagnostics.select_tab(tab_id)
                return HandledClick()
        for filter_key, _label, chip_rect in debug_w['filter_chips']:
            if chip_rect.collidepoint(position):
                service.diagnostics.set_filter(filter_key)
                return HandledClick()
        for action_id, _label, action_rect in debug_w['action_buttons']:
            if action_rect.collidepoint(position):
                return _run_debug_action(action_id, service)
        if debug_w['search'].collidepoint(position):
            state = service.workspace.debug_inspector
            return ActivateField('debug_search', state.search_query if state is not None else '')
        row_rects = debug_w['list_rows']
        hit_row = hovered_vertical_row_index(position, [r for _idx, r in row_rects])
        if hit_row is not None:
            row_index, _row_rect = row_rects[hit_row]
            service.diagnostics.select_row(row_index)
            return HandledClick()
        if debug_w['rect'].collidepoint(position):
            return HandledClick()
        service.close_debug_inspector()
        return ClearField()

    palette = rects['palette']
    if palette is not None:
        for cat_key, _label, chip_rect in palette['category_chips']:
            if chip_rect.collidepoint(position):
                category = PaletteCategory(cat_key) if cat_key is not None else None
                service.palette_set_category(category)
                return HandledClick()
        items = service.palette.filtered()
        by_id = {item.id: item for item in items}
        pal_rows = palette['rows']
        hit_pal = hovered_vertical_row_index(position, [r for _id, r in pal_rows])
        if hit_pal is not None:
            item_id, _row_rect = pal_rows[hit_pal]
            chosen = by_id.get(item_id)
            if chosen is not None:
                service.execute_palette_item(chosen)
            return HandledClick()
        if palette['rect'].collidepoint(position):
            return HandledClick()
        service.close_command_palette()
        return HandledClick()

    repo_search = rects['repo_search']
    if repo_search is not None:
        if repo_search['case_button'].collidepoint(position):
            service.toggle_repo_search_case()
            return HandledClick()
        if repo_search['input'].collidepoint(position):
            return ActivateField('repo_search_query', service.explorer.explorer.repo_search.query)
        search_rows = repo_search['rows']
        hit_search = hovered_vertical_row_index(position, [r for _idx, r in search_rows])
        if hit_search is not None:
            match_idx, _row_rect = search_rows[hit_search]
            service.activate_repo_search_match(match_idx)
            return ClearField()
        if repo_search['rect'].collidepoint(position):
            return HandledClick()
        service.close_repo_search()
        return ClearField()

    dev_inspector = rects['deviation_inspector']
    if dev_inspector is not None:
        if dev_inspector['close'].collidepoint(position):
            service.close_deviation_inspector()
            return HandledClick()
        if dev_inspector['prev_button'].collidepoint(position):
            service.step_inspected_deviation(-1)
            return HandledClick()
        if dev_inspector['next_button'].collidepoint(position):
            service.step_inspected_deviation(1)
            return HandledClick()
        if dev_inspector['save_axiom'].collidepoint(position):
            service.promote_deviation_to_axiom()
            return HandledClick()
        if dev_inspector['explain'].collidepoint(position):
            service.explain_inspected_deviation()
            return HandledClick()
        if dev_inspector['plan_fix'].collidepoint(position):
            service.plan_inspected_deviation_fix()
            return HandledClick()
        if dev_inspector['acknowledge'].collidepoint(position):
            service.toggle_inspected_deviation_acknowledged(advance=True)
            return HandledClick()
        if dev_inspector['rect'].collidepoint(position):
            return HandledClick()
        service.close_deviation_inspector()
        return HandledClick()

    q_inspector = rects['question_inspector']
    if q_inspector is not None:
        if q_inspector['close'].collidepoint(position):
            service.close_question_inspector()
            return ClearField()
        if q_inspector['prev_button'].collidepoint(position):
            service.step_inspected_question(-1)
            return HandledClick()
        if q_inspector['next_button'].collidepoint(position):
            service.step_inspected_question(1)
            return HandledClick()
        if q_inspector['recommended_button'].collidepoint(position):
            service.use_recommended_question_answer()
            return HandledClick()
        if q_inspector['submit_button'].collidepoint(position):
            return CommitField()
        if q_inspector['answer_field'].collidepoint(position):
            return ActivateField('question_answer', '')
        if q_inspector['rect'].collidepoint(position):
            return ActivateField('question_answer', '')
        service.close_question_inspector()
        return ClearField()

    tension_inspector = rects['tension_inspector']
    if tension_inspector is not None:
        if tension_inspector['close'].collidepoint(position):
            service.close_tension_inspector()
            return ClearField()
        if tension_inspector['prev_button'].collidepoint(position):
            service.step_inspected_tension(-1)
            return ClearField()
        if tension_inspector['next_button'].collidepoint(position):
            service.step_inspected_tension(1)
            return ClearField()
        if tension_inspector['adopt_button'].collidepoint(position):
            context = service.inspected_tension_context()
            if (
                context is not None
                and context[0].can_revise
                and not context[0].archived
                and context[1].has_proposal
            ):
                service.adopt_spec_tension()
                return ClearField()
            return HandledClick()
        if tension_inspector['spar_button'].collidepoint(position):
            service.spar_spec_tension()
            return ClearField()
        if tension_inspector['save_axiom_button'].collidepoint(position):
            service.counter_spec_tension(
                reason=service.workspace.tension_counter_draft, save_axiom=True
            )
            return ClearField()
        if tension_inspector['hold_button'].collidepoint(position):
            service.counter_spec_tension(
                reason=service.workspace.tension_counter_draft, save_axiom=False
            )
            return ClearField()
        if tension_inspector['counter_field'].collidepoint(position):
            return ActivateField('tension_counter', service.workspace.tension_counter_draft)
        if tension_inspector['rect'].collidepoint(position):
            return HandledClick()
        service.close_tension_inspector()
        return ClearField()

    diagram_inspector = rects['diagram_inspector']
    if diagram_inspector is not None:
        if diagram_inspector['close'].collidepoint(position):
            service.close_diagram_inspector()
            return HandledClick()
        modal_state = service.workspace.inspected_diagram
        if modal_state is not None and modal_state.is_diagram:
            if diagram_inspector['source_toggle'].collidepoint(position):
                service.toggle_diagram_inspector_source()
                return HandledClick()
            if diagram_inspector['zoom_out'].collidepoint(position):
                service.zoom_diagram_inspector(-0.25)
                return HandledClick()
            if diagram_inspector['zoom_reset'].collidepoint(position):
                service.reset_diagram_inspector_zoom()
                return HandledClick()
            if diagram_inspector['zoom_in'].collidepoint(position):
                service.zoom_diagram_inspector(0.25)
                return HandledClick()
        for link, link_rect in diagram_inspector.get('link_buttons', ()):
            if link_rect.collidepoint(position):
                service.close_diagram_inspector()
                service.open_ide_link(link)
                return HandledClick()
        if diagram_inspector['body'].collidepoint(position):
            return StartDiagramPanDrag()
        if diagram_inspector['rect'].collidepoint(position):
            return HandledClick()
        service.close_diagram_inspector()
        return HandledClick()

    keymap_w = rects['keymap']
    if keymap_w is not None:
        if keymap_w['reset'].collidepoint(position):
            service.reset_keymap()
            return HandledClick()
        keymap_rows = keymap_w['rows']
        hit_km = hovered_vertical_row_index(position, [r for _cmd, r in keymap_rows])
        if hit_km is not None:
            command, _row_rect = keymap_rows[hit_km]
            service.begin_rebind(command)
            return HandledClick()
        if keymap_w['rect'].collidepoint(position):
            return HandledClick()
        service.close_keymap_panel()
        return HandledClick()

    settings_w = rects['settings']
    if settings_w is not None:
        dropdown = settings_w['dropdown']
        if dropdown is not None:
            dd_items = dropdown['items']
            hit_dd = hovered_vertical_row_index(position, [r for _opt, r in dd_items])
            if hit_dd is not None:
                option, _item_rect = dd_items[hit_dd]
                service.set_setting_value(dropdown['key'], option)
                return HandledClick()
            if dropdown['menu_rect'].collidepoint(position):
                return HandledClick()
            if dropdown['trigger'].collidepoint(position):
                service.close_setting_dropdown()
                return HandledClick()
            if settings_w['viewport'].collidepoint(position):
                for key, row_rect in settings_w['rows']:
                    if key == dropdown['key'] and row_rect.collidepoint(position):
                        service.close_setting_dropdown()
                        return HandledClick()
            if not settings_w['rect'].collidepoint(position):
                service.close_setting_dropdown()
                return HandledClick()

        if settings_w['close'].collidepoint(position):
            service.close_settings()
            return HandledClick()
        if settings_w['reset_keymap_button'] is not None and settings_w[
            'reset_keymap_button'
        ].collidepoint(position):
            service.reset_keymap()
            return HandledClick()
        if settings_w['back_button'] is not None and settings_w['back_button'].collidepoint(
            position
        ):
            service.settings.leave()
            return HandledClick()
        cat_rows = settings_w['categories']
        hit_cat = hovered_vertical_row_index(position, [r for _k, r in cat_rows])
        if hit_cat is not None:
            key, _cat_rect = cat_rows[hit_cat]
            service.select_setting(key)
            service.settings.focus_categories()
            return HandledClick()
        if settings_w['viewport'].collidepoint(position):
            segmented_options = settings_w['segmented_options']
            sound_play_buttons = settings_w['sound_play_buttons']
            notification_test_buttons = settings_w['notification_test_buttons']
            setting_rows = settings_w['rows']
            hit_setting = hovered_vertical_row_index(position, [r for _k, r in setting_rows])
            if hit_setting is not None:
                key, _row_rect = setting_rows[hit_setting]
                service.settings.focus_area = 'rows'
                service.settings.focused_key = key
                if service.settings.is_inactive(key):
                    service.close_setting_dropdown()
                    return HandledClick()
                play_rect = sound_play_buttons.get(key)
                if play_rect is not None and play_rect.collidepoint(position):
                    event = service.settings.sound_event(key)
                    if event is not None:
                        service.preview_sound(event)
                    return HandledClick()
                test_rect = notification_test_buttons.get(key)
                if test_rect is not None and test_rect.collidepoint(position):
                    kind = service.settings.notification_kind(key)
                    if kind is not None:
                        service.preview_notification(kind)
                    return HandledClick()
                segments = segmented_options.get(key)
                if segments:
                    for option, seg_rect in segments:
                        if seg_rect.collidepoint(position):
                            service.set_setting_value(key, option)
                            return HandledClick()
                    service.select_setting(key)
                    return HandledClick()
                if service.settings.is_dropdown_choice(key):
                    service.toggle_setting_dropdown(key)
                    return HandledClick()
                service.select_setting(key)
                return HandledClick()
        if settings_w['rect'].collidepoint(position):
            service.close_setting_dropdown()
            return HandledClick()
        if not rects['settings_button'].collidepoint(position):
            service.close_settings()
            return HandledClick()

    return None
