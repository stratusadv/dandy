from dataclasses import dataclass

# registry block: scopes partition conflict checking and event dispatch by active IDE mode so a
# binding in one mode (e.g. Spec or Terminal) never collides with an unrelated mode's key.
GLOBAL_SCOPE = 'global'
EXPLORE_SCOPE = 'explore'
EXPLORE_IMAGE_SCOPE = 'explore_image'
GIT_SCOPE = 'git'
EDITOR_SCOPE = 'editor'
DISCOVER_SCOPE = 'discover'
SPEC_SCOPE = 'spec'
TERMINAL_SCOPE = 'terminal'
DEVIATION_SCOPE = 'deviation'
DIAGRAM_SCOPE = 'diagram'
DEBUG_SCOPE = 'debug'
FIELD_SCOPE = 'field'


@dataclass(frozen=True)
class CategorySpec:
    identifier: str
    title: str


@dataclass(frozen=True)
class CommandSpec:
    identifier: str
    title: str
    category: str
    scope: str
    default_chords: tuple[str, ...]

    @property
    def default_chord(self) -> str:
        return self.default_chords[0] if self.default_chords else ''


# registry block: ordered Keybindings sub-categories rendered in Settings -> Keybindings.
CATEGORIES: dict[str, CategorySpec] = {
    category.identifier: category
    for category in (
        CategorySpec('navigation', 'Navigation'),
        CategorySpec('search', 'Search & Overlays'),
        CategorySpec('window', 'Window & General'),
        CategorySpec('explore', 'Explore'),
        CategorySpec('git', 'Git & Diff'),
        CategorySpec('editor', 'Code Editor'),
        CategorySpec('discover', 'Discover'),
        CategorySpec('spec', 'Spec'),
        CategorySpec('terminal', 'Terminal'),
        CategorySpec('overlays', 'Inspectors & Debug'),
        CategorySpec('text_fields', 'Text Fields'),
    )
}


# registry block: the complete command vocabulary the IDE dispatches. The first chord in
# `default_chords` is the primary binding echoed in UI hints; remaining entries are alternate keys.
COMMANDS: dict[str, CommandSpec] = {
    spec.identifier: spec
    for spec in (
        # Navigation
        CommandSpec('panel_explore', 'Focus Explore panel', 'navigation', GLOBAL_SCOPE, ('1', 'e')),
        CommandSpec(
            'panel_discover', 'Focus Discover panel', 'navigation', GLOBAL_SCOPE, ('2', 'd')
        ),
        CommandSpec('panel_spec', 'Focus Spec panel', 'navigation', GLOBAL_SCOPE, ('3', 's')),
        CommandSpec('panel_prev', 'Previous panel', 'navigation', GLOBAL_SCOPE, ('alt+left', '[')),
        CommandSpec('panel_next', 'Next panel', 'navigation', GLOBAL_SCOPE, ('alt+right', ']')),
        CommandSpec(
            'navigate_back', 'Go back to last panel / item', 'navigation', GLOBAL_SCOPE, ('b',)
        ),
        CommandSpec(
            'focus_terminal', 'Focus open Terminal', 'navigation', GLOBAL_SCOPE, ('alt+down',)
        ),
        CommandSpec(
            'archive_item',
            'Archive or restore selected item',
            'navigation',
            GLOBAL_SCOPE,
            ('ctrl+shift+a', 'shift+a'),
        ),
        CommandSpec(
            'toggle_archived',
            'Toggle showing archived items',
            'navigation',
            GLOBAL_SCOPE,
            ('alt+h', 'h'),
        ),
        # Search & Overlays
        CommandSpec('command_palette', 'Open Command Palette', 'search', GLOBAL_SCOPE, ('ctrl+p',)),
        CommandSpec(
            'command_palette_commands',
            'Open Command Palette (Commands)',
            'search',
            GLOBAL_SCOPE,
            ('ctrl+shift+p',),
        ),
        CommandSpec('find_in_file', 'Find in current file', 'search', GLOBAL_SCOPE, ('ctrl+f',)),
        CommandSpec(
            'search_in_files',
            'Search text across project files',
            'search',
            GLOBAL_SCOPE,
            ('ctrl+shift+f',),
        ),
        CommandSpec('goto_line', 'Go to line in current file', 'search', GLOBAL_SCOPE, ('ctrl+l',)),
        CommandSpec('terminal', 'Toggle Terminal', 'search', GLOBAL_SCOPE, ('ctrl+`',)),
        CommandSpec('settings', 'Toggle Settings menu', 'search', GLOBAL_SCOPE, ('alt+s',)),
        CommandSpec('keybindings', 'Toggle Keymap panel', 'search', GLOBAL_SCOPE, ('ctrl+k',)),
        CommandSpec(
            'agent_console', 'Open Agent Console (Debug)', 'search', GLOBAL_SCOPE, ('ctrl+alt+c',)
        ),
        CommandSpec(
            'debug_inspector',
            'Toggle Debug Inspector',
            'search',
            GLOBAL_SCOPE,
            ('ctrl+alt+shift+d',),
        ),
        CommandSpec('escape', 'Dismiss overlay', 'search', GLOBAL_SCOPE, ('escape',)),
        # Window & General
        CommandSpec(
            'copy_surface', 'Copy selection or active item', 'window', GLOBAL_SCOPE, ('ctrl+c',)
        ),
        CommandSpec(
            'select_all_surface', 'Select all in active view', 'window', GLOBAL_SCOPE, ('ctrl+a',)
        ),
        CommandSpec('maximize_window', 'Maximize Window', 'window', GLOBAL_SCOPE, ('alt+return',)),
        CommandSpec(
            'toggle_full_screen', 'Toggle Full Screen', 'window', GLOBAL_SCOPE, ('ctrl+alt+return',)
        ),
        CommandSpec(
            'ui_zoom_in',
            'Zoom In UI',
            'window',
            GLOBAL_SCOPE,
            ('ctrl+=', 'ctrl+shift+=', 'ctrl+kp_plus', 'ctrl+plus'),
        ),
        CommandSpec(
            'ui_zoom_out', 'Zoom Out UI', 'window', GLOBAL_SCOPE, ('ctrl+-', 'ctrl+kp_minus')
        ),
        CommandSpec(
            'ui_zoom_reset',
            'Reset UI Scale to Auto',
            'window',
            GLOBAL_SCOPE,
            ('ctrl+0', 'ctrl+kp_0'),
        ),
        CommandSpec('quit', 'Quit Dandy IDE', 'window', GLOBAL_SCOPE, ('ctrl+q',)),
        # Explore
        CommandSpec(
            'explore_toggle_focus',
            'Switch between tree and viewer',
            'explore',
            EXPLORE_SCOPE,
            ('tab',),
        ),
        CommandSpec(
            'explore_filter', 'Filter files, changes, or commits', 'explore', EXPLORE_SCOPE, ('/',)
        ),
        CommandSpec(
            'explore_files_mode', 'Switch Explore to Files', 'explore', EXPLORE_SCOPE, ('f',)
        ),
        CommandSpec(
            'explore_refresh',
            'Refresh files & git status',
            'explore',
            EXPLORE_SCOPE,
            ('r', 'ctrl+r'),
        ),
        CommandSpec('explore_new_file', 'New file or folder', 'explore', EXPLORE_SCOPE, ('n',)),
        CommandSpec(
            'explore_rename', 'Rename selected file or folder', 'explore', EXPLORE_SCOPE, ('f2',)
        ),
        CommandSpec(
            'explore_delete',
            'Delete selected file or folder',
            'explore',
            EXPLORE_SCOPE,
            ('x', 'delete'),
        ),
        CommandSpec(
            'explore_edit',
            'Edit current file (Quick Edit)',
            'explore',
            EXPLORE_SCOPE,
            ('i', 'ctrl+e'),
        ),
        CommandSpec(
            'explore_open',
            'Open selected item / edit Markdown',
            'explore',
            EXPLORE_SCOPE,
            ('return',),
        ),
        CommandSpec(
            'explore_markdown_mode',
            'Toggle Markdown read / source',
            'explore',
            EXPLORE_SCOPE,
            ('m',),
        ),
        CommandSpec(
            'explore_markdown_outline', 'Toggle Markdown outline', 'explore', EXPLORE_SCOPE, ('o',)
        ),
        CommandSpec(
            'explore_save_file',
            'Save file (Markdown reader)',
            'explore',
            EXPLORE_SCOPE,
            ('ctrl+s',),
        ),
        CommandSpec('explore_nav_up', 'Move up / scroll up', 'explore', EXPLORE_SCOPE, ('up', 'k')),
        CommandSpec(
            'explore_nav_down', 'Move down / scroll down', 'explore', EXPLORE_SCOPE, ('down', 'j')
        ),
        CommandSpec(
            'explore_nav_left',
            'Collapse / scroll left / focus tree',
            'explore',
            EXPLORE_SCOPE,
            ('left', 'h'),
        ),
        CommandSpec(
            'explore_nav_right',
            'Expand / scroll right / focus viewer',
            'explore',
            EXPLORE_SCOPE,
            ('right', 'l'),
        ),
        CommandSpec(
            'explore_scroll_left_fast',
            'Scroll viewer left fast',
            'explore',
            EXPLORE_SCOPE,
            ('shift+left',),
        ),
        CommandSpec(
            'explore_scroll_right_fast',
            'Scroll viewer right fast',
            'explore',
            EXPLORE_SCOPE,
            ('shift+right', 'shift+l'),
        ),
        CommandSpec(
            'explore_page_up', 'Page up in viewer', 'explore', EXPLORE_SCOPE, ('pageup', 'ctrl+u')
        ),
        CommandSpec(
            'explore_page_down',
            'Page down in viewer',
            'explore',
            EXPLORE_SCOPE,
            ('pagedown', 'ctrl+d'),
        ),
        CommandSpec(
            'explore_scroll_top', 'Scroll viewer to top', 'explore', EXPLORE_SCOPE, ('home',)
        ),
        CommandSpec(
            'explore_scroll_bottom',
            'Scroll viewer to bottom',
            'explore',
            EXPLORE_SCOPE,
            ('end', 'shift+g'),
        ),
        CommandSpec(
            'explore_scroll_left_edge',
            'Reset horizontal scroll',
            'explore',
            EXPLORE_SCOPE,
            ('0', 'shift+home'),
        ),
        CommandSpec(
            'explore_image_zoom_in',
            'Image: Zoom in',
            'explore',
            EXPLORE_IMAGE_SCOPE,
            ('=', 'plus', 'kp_plus'),
        ),
        CommandSpec(
            'explore_image_zoom_out',
            'Image: Zoom out',
            'explore',
            EXPLORE_IMAGE_SCOPE,
            ('-', 'kp_minus'),
        ),
        CommandSpec(
            'explore_image_fit', 'Image: Fit to view', 'explore', EXPLORE_IMAGE_SCOPE, ('0', 'kp_0')
        ),
        CommandSpec(
            'explore_image_actual',
            'Image: 100% actual size',
            'explore',
            EXPLORE_IMAGE_SCOPE,
            ('1', 'kp_1'),
        ),
        CommandSpec(
            'explore_image_backdrop',
            'Image: Cycle backdrop',
            'explore',
            EXPLORE_IMAGE_SCOPE,
            ('shift+b',),
        ),
        CommandSpec(
            'explore_image_source',
            'Image: Toggle SVG source',
            'explore',
            EXPLORE_IMAGE_SCOPE,
            ('v',),
        ),
        # Git & Diff
        CommandSpec('explore_changes', 'Toggle Explore Git Changes', 'git', GLOBAL_SCOPE, ('g',)),
        CommandSpec('git_history', 'Toggle Commit History', 'git', EXPLORE_SCOPE, ('shift+h',)),
        CommandSpec(
            'git_toggle_blame', 'Toggle Inline Git Blame', 'git', EXPLORE_SCOPE, ('shift+b',)
        ),
        CommandSpec(
            'git_next_gutter_hunk', 'Next changed gutter hunk', 'git', EXPLORE_SCOPE, ('alt+]',)
        ),
        CommandSpec(
            'git_prev_gutter_hunk', 'Previous changed gutter hunk', 'git', EXPLORE_SCOPE, ('alt+[',)
        ),
        CommandSpec(
            'git_toggle_stage', 'Stage / unstage file, hunk, or lines', 'git', GIT_SCOPE, ('space',)
        ),
        CommandSpec('git_stage_all', 'Stage all changes', 'git', GIT_SCOPE, ('shift+s',)),
        CommandSpec('git_unstage_all', 'Unstage all changes', 'git', GIT_SCOPE, ('shift+u',)),
        CommandSpec('git_discard', 'Discard change or hunk', 'git', GIT_SCOPE, ('x',)),
        CommandSpec('git_commit', 'Focus commit message', 'git', GIT_SCOPE, ('c',)),
        CommandSpec(
            'git_ai_commit_message', 'Draft AI commit message', 'git', GIT_SCOPE, ('shift+g',)
        ),
        CommandSpec('git_stash', 'Stash working tree', 'git', GIT_SCOPE, ('z',)),
        CommandSpec(
            'git_toggle_side_by_side', 'Toggle side-by-side diff', 'git', GIT_SCOPE, ('s',)
        ),
        CommandSpec('git_toggle_view', 'Toggle diff / file view', 'git', GIT_SCOPE, ('v',)),
        CommandSpec('git_next_hunk', 'Next diff hunk', 'git', GIT_SCOPE, ('n',)),
        CommandSpec('git_prev_hunk', 'Previous diff hunk', 'git', GIT_SCOPE, ('shift+n',)),
        CommandSpec('git_open_in_files', 'Open change in Files', 'git', GIT_SCOPE, ('o',)),
        # Code Editor
        CommandSpec('editor_save', 'Save file', 'editor', EDITOR_SCOPE, ('ctrl+s',)),
        CommandSpec(
            'editor_exit', 'Exit Quick Edit / clear selection', 'editor', EDITOR_SCOPE, ('escape',)
        ),
        CommandSpec('editor_undo', 'Undo edit', 'editor', EDITOR_SCOPE, ('ctrl+z',)),
        CommandSpec('editor_redo', 'Redo edit', 'editor', EDITOR_SCOPE, ('ctrl+y', 'ctrl+shift+z')),
        CommandSpec('editor_copy', 'Copy selection or line', 'editor', EDITOR_SCOPE, ('ctrl+c',)),
        CommandSpec('editor_cut', 'Cut selection or line', 'editor', EDITOR_SCOPE, ('ctrl+x',)),
        CommandSpec('editor_paste', 'Paste from clipboard', 'editor', EDITOR_SCOPE, ('ctrl+v',)),
        CommandSpec('editor_select_all', 'Select all text', 'editor', EDITOR_SCOPE, ('ctrl+a',)),
        CommandSpec('editor_indent', 'Indent line or selection', 'editor', EDITOR_SCOPE, ('tab',)),
        CommandSpec(
            'editor_dedent', 'Dedent line or selection', 'editor', EDITOR_SCOPE, ('shift+tab',)
        ),
        CommandSpec('editor_md_bold', 'Markdown: Bold', 'editor', EDITOR_SCOPE, ('ctrl+b',)),
        CommandSpec('editor_md_italic', 'Markdown: Italic', 'editor', EDITOR_SCOPE, ('ctrl+i',)),
        CommandSpec('editor_md_code', 'Markdown: Inline code', 'editor', EDITOR_SCOPE, ('ctrl+`',)),
        CommandSpec('editor_md_link', 'Markdown: Insert link', 'editor', EDITOR_SCOPE, ('ctrl+k',)),
        CommandSpec(
            'editor_doc_start', 'Jump to start of document', 'editor', EDITOR_SCOPE, ('ctrl+home',)
        ),
        CommandSpec(
            'editor_doc_end', 'Jump to end of document', 'editor', EDITOR_SCOPE, ('ctrl+end',)
        ),
        # Discover
        CommandSpec(
            'discover_toggle_focus',
            'Switch between chats and messages',
            'discover',
            DISCOVER_SCOPE,
            ('tab',),
        ),
        CommandSpec(
            'discover_nav_up', 'Previous chat / scroll up', 'discover', DISCOVER_SCOPE, ('up', 'k')
        ),
        CommandSpec(
            'discover_nav_down',
            'Next chat / scroll down',
            'discover',
            DISCOVER_SCOPE,
            ('down', 'j'),
        ),
        CommandSpec(
            'discover_focus_chat', 'Focus chat messages', 'discover', DISCOVER_SCOPE, ('right',)
        ),
        CommandSpec(
            'discover_focus_sidebar', 'Focus chats sidebar', 'discover', DISCOVER_SCOPE, ('left',)
        ),
        CommandSpec('discover_page_up', 'Page up in chat', 'discover', DISCOVER_SCOPE, ('pageup',)),
        CommandSpec(
            'discover_page_down', 'Page down in chat', 'discover', DISCOVER_SCOPE, ('pagedown',)
        ),
        CommandSpec(
            'discover_scroll_top', 'Scroll chat to top', 'discover', DISCOVER_SCOPE, ('home',)
        ),
        CommandSpec(
            'discover_scroll_bottom', 'Scroll chat to bottom', 'discover', DISCOVER_SCOPE, ('end',)
        ),
        CommandSpec('discover_filter', 'Filter chats', 'discover', DISCOVER_SCOPE, ('/',)),
        CommandSpec('discover_new_chat', 'New Discover chat', 'discover', DISCOVER_SCOPE, ('n',)),
        CommandSpec(
            'discover_compose', 'Compose message', 'discover', DISCOVER_SCOPE, ('return', 'i')
        ),
        CommandSpec(
            'discover_open_block',
            'Open latest code / diagram block',
            'discover',
            DISCOVER_SCOPE,
            ('o',),
        ),
        # Spec
        CommandSpec(
            'spec_toggle_focus', 'Switch between spec list and detail', 'spec', SPEC_SCOPE, ('tab',)
        ),
        CommandSpec('spec_nav_up', 'Previous spec / scroll up', 'spec', SPEC_SCOPE, ('up', 'k')),
        CommandSpec('spec_nav_down', 'Next spec / scroll down', 'spec', SPEC_SCOPE, ('down', 'j')),
        CommandSpec('spec_focus_detail', 'Focus spec detail', 'spec', SPEC_SCOPE, ('right',)),
        CommandSpec('spec_focus_list', 'Focus spec list', 'spec', SPEC_SCOPE, ('left',)),
        CommandSpec('spec_page_up', 'Page up in spec detail', 'spec', SPEC_SCOPE, ('pageup',)),
        CommandSpec(
            'spec_page_down', 'Page down in spec detail', 'spec', SPEC_SCOPE, ('pagedown',)
        ),
        CommandSpec('spec_scroll_top', 'Scroll spec detail to top', 'spec', SPEC_SCOPE, ('home',)),
        CommandSpec(
            'spec_scroll_bottom', 'Scroll spec detail to bottom', 'spec', SPEC_SCOPE, ('end',)
        ),
        CommandSpec(
            'spec_open_detail',
            'Open detail / toggle Plans & Tasks',
            'spec',
            SPEC_SCOPE,
            ('return',),
        ),
        CommandSpec('spec_filter', 'Filter specs', 'spec', SPEC_SCOPE, ('/',)),
        CommandSpec('spec_new', 'Create new spec', 'spec', SPEC_SCOPE, ('n',)),
        CommandSpec('promote_plan', 'Promote selected spec', 'spec', GLOBAL_SCOPE, ('ctrl+up',)),
        CommandSpec('demote_plan', 'Demote selected spec', 'spec', GLOBAL_SCOPE, ('ctrl+down',)),
        CommandSpec(
            'spec_approve', 'Approve / resume / cancel countdown', 'spec', SPEC_SCOPE, ('space',)
        ),
        CommandSpec('spec_halt', 'Halt agent / cancel countdown', 'spec', SPEC_SCOPE, ('x',)),
        CommandSpec('spec_steer', 'Steer running spec', 'spec', SPEC_SCOPE, ('i',)),
        CommandSpec('spec_edit_end_state', 'Edit spec end state', 'spec', SPEC_SCOPE, ('u',)),
        CommandSpec('spec_rename', 'Rename spec', 'spec', SPEC_SCOPE, ('r',)),
        CommandSpec(
            'spec_regenerate_zero_state', 'Regenerate zero state', 'spec', SPEC_SCOPE, ('shift+r',)
        ),
        CommandSpec('spec_remake', 'Remake spec', 'spec', SPEC_SCOPE, ('shift+x',)),
        CommandSpec('spec_add_criterion', 'Add completion criterion', 'spec', SPEC_SCOPE, ('c',)),
        CommandSpec('spec_validate', 'Validate spec criteria', 'spec', SPEC_SCOPE, ('v',)),
        CommandSpec('spec_cycle_status', 'Cycle spec status', 'spec', SPEC_SCOPE, ('m',)),
        CommandSpec('spec_questions', 'Answer / review spec questions', 'spec', SPEC_SCOPE, ('q',)),
        CommandSpec(
            'spec_ask_questions', 'Ask clarifying questions', 'spec', SPEC_SCOPE, ('shift+q',)
        ),
        CommandSpec(
            'spec_inspect_deviations', 'Inspect deviations', 'spec', SPEC_SCOPE, ('shift+d',)
        ),
        CommandSpec('spec_ack_deviation', 'Acknowledge next deviation', 'spec', SPEC_SCOPE, ('y',)),
        CommandSpec(
            'spec_generate_plans', 'Generate plans and tasks', 'spec', SPEC_SCOPE, ('shift+g',)
        ),
        # Terminal
        CommandSpec(
            'terminal_copy',
            'Copy terminal selection',
            'terminal',
            TERMINAL_SCOPE,
            ('ctrl+shift+c',),
        ),
        CommandSpec(
            'terminal_paste', 'Paste into terminal', 'terminal', TERMINAL_SCOPE, ('ctrl+shift+v',)
        ),
        CommandSpec(
            'terminal_new_tab', 'New terminal tab', 'terminal', TERMINAL_SCOPE, ('ctrl+shift+t',)
        ),
        CommandSpec(
            'terminal_close_pane',
            'Close terminal pane',
            'terminal',
            TERMINAL_SCOPE,
            ('ctrl+shift+w',),
        ),
        CommandSpec(
            'terminal_split',
            'Split terminal pane',
            'terminal',
            TERMINAL_SCOPE,
            ('ctrl+shift+\\', 'alt+\\'),
        ),
        CommandSpec(
            'terminal_search',
            'Search terminal output',
            'terminal',
            TERMINAL_SCOPE,
            ('ctrl+shift+f', 'alt+f'),
        ),
        CommandSpec(
            'terminal_maximize',
            'Toggle maximize terminal',
            'terminal',
            TERMINAL_SCOPE,
            ('ctrl+shift+m',),
        ),
        CommandSpec(
            'terminal_blur',
            'Return focus to workspace panels',
            'terminal',
            TERMINAL_SCOPE,
            ('alt+up',),
        ),
        CommandSpec(
            'terminal_prev_pane',
            'Previous terminal pane / tab',
            'terminal',
            TERMINAL_SCOPE,
            ('alt+left',),
        ),
        CommandSpec(
            'terminal_next_pane',
            'Next terminal pane / tab',
            'terminal',
            TERMINAL_SCOPE,
            ('alt+right',),
        ),
        CommandSpec(
            'terminal_scroll_up',
            'Scroll terminal history up',
            'terminal',
            TERMINAL_SCOPE,
            ('shift+pageup',),
        ),
        CommandSpec(
            'terminal_scroll_down',
            'Scroll terminal history down',
            'terminal',
            TERMINAL_SCOPE,
            ('shift+pagedown',),
        ),
        # Inspectors & Debug
        CommandSpec(
            'deviation_explain',
            'Deviation: Explain in Discover',
            'overlays',
            DEVIATION_SCOPE,
            ('e',),
        ),
        CommandSpec(
            'deviation_plan_fix',
            'Deviation: Plan fix spec',
            'overlays',
            DEVIATION_SCOPE,
            ('shift+p',),
        ),
        CommandSpec(
            'deviation_acknowledge',
            'Deviation: Acknowledge & advance',
            'overlays',
            DEVIATION_SCOPE,
            ('a', 'return'),
        ),
        CommandSpec(
            'deviation_unacknowledge',
            'Deviation: Unacknowledge',
            'overlays',
            DEVIATION_SCOPE,
            ('u',),
        ),
        CommandSpec(
            'deviation_prev', 'Deviation: Previous', 'overlays', DEVIATION_SCOPE, ('left', 'h', '[')
        ),
        CommandSpec(
            'deviation_next', 'Deviation: Next', 'overlays', DEVIATION_SCOPE, ('right', 'l', ']')
        ),
        CommandSpec(
            'diagram_toggle_source',
            'Diagram: Toggle source view',
            'overlays',
            DIAGRAM_SCOPE,
            ('s',),
        ),
        CommandSpec(
            'diagram_zoom_in',
            'Diagram: Zoom in',
            'overlays',
            DIAGRAM_SCOPE,
            ('=', 'plus', 'kp_plus'),
        ),
        CommandSpec(
            'diagram_zoom_out', 'Diagram: Zoom out', 'overlays', DIAGRAM_SCOPE, ('-', 'kp_minus')
        ),
        CommandSpec(
            'diagram_zoom_reset', 'Diagram: Reset zoom', 'overlays', DIAGRAM_SCOPE, ('0', 'kp_0')
        ),
        CommandSpec(
            'diagram_prev', 'Diagram: Previous block', 'overlays', DIAGRAM_SCOPE, ('alt+left',)
        ),
        CommandSpec(
            'diagram_next', 'Diagram: Next block', 'overlays', DIAGRAM_SCOPE, ('alt+right',)
        ),
        CommandSpec('debug_filter', 'Debug: Focus filter', 'overlays', DEBUG_SCOPE, ('/',)),
        CommandSpec('debug_refresh', 'Debug: Refresh diagnostics', 'overlays', DEBUG_SCOPE, ('r',)),
        CommandSpec(
            'debug_pause', 'Debug: Pause / resume live updates', 'overlays', DEBUG_SCOPE, ('p',)
        ),
        CommandSpec(
            'debug_copy_report', 'Debug: Copy markdown report', 'overlays', DEBUG_SCOPE, ('c',)
        ),
        CommandSpec(
            'debug_export', 'Debug: Export diagnostic bundle', 'overlays', DEBUG_SCOPE, ('e',)
        ),
        CommandSpec(
            'debug_capture_stacks', 'Debug: Capture thread stacks', 'overlays', DEBUG_SCOPE, ('s',)
        ),
        CommandSpec('debug_next_tab', 'Debug: Next tab', 'overlays', DEBUG_SCOPE, ('tab',)),
        CommandSpec(
            'debug_prev_tab', 'Debug: Previous tab', 'overlays', DEBUG_SCOPE, ('shift+tab',)
        ),
        # Text Fields
        CommandSpec('field_commit', 'Submit text field', 'text_fields', FIELD_SCOPE, ('return',)),
        CommandSpec('field_cancel', 'Cancel text field', 'text_fields', FIELD_SCOPE, ('escape',)),
        CommandSpec(
            'field_newline',
            'Insert newline (multiline fields)',
            'text_fields',
            FIELD_SCOPE,
            ('shift+return',),
        ),
        CommandSpec(
            'field_backspace', 'Delete character', 'text_fields', FIELD_SCOPE, ('backspace',)
        ),
        CommandSpec(
            'field_delete_word_back',
            'Delete word backward',
            'text_fields',
            FIELD_SCOPE,
            ('ctrl+backspace',),
        ),
        CommandSpec(
            'field_delete_forward',
            'Delete character forward',
            'text_fields',
            FIELD_SCOPE,
            ('delete',),
        ),
        CommandSpec(
            'field_delete_word_forward',
            'Delete word forward',
            'text_fields',
            FIELD_SCOPE,
            ('ctrl+delete',),
        ),
        CommandSpec(
            'field_delete_line_start',
            'Delete to start of line',
            'text_fields',
            FIELD_SCOPE,
            ('ctrl+u',),
        ),
        CommandSpec('field_select_all', 'Select all text', 'text_fields', FIELD_SCOPE, ('ctrl+a',)),
        CommandSpec(
            'field_copy', 'Copy field text', 'text_fields', FIELD_SCOPE, ('ctrl+c', 'ctrl+insert')
        ),
        CommandSpec(
            'field_cut', 'Cut field text', 'text_fields', FIELD_SCOPE, ('ctrl+x', 'shift+delete')
        ),
        CommandSpec(
            'field_paste',
            'Paste into field',
            'text_fields',
            FIELD_SCOPE,
            ('ctrl+v', 'shift+insert', 'ctrl+shift+v'),
        ),
        CommandSpec('field_undo', 'Undo field edit', 'text_fields', FIELD_SCOPE, ('ctrl+z',)),
        CommandSpec(
            'field_redo', 'Redo field edit', 'text_fields', FIELD_SCOPE, ('ctrl+y', 'ctrl+shift+z')
        ),
        CommandSpec(
            'field_toggle_case',
            'Toggle search case sensitivity',
            'text_fields',
            FIELD_SCOPE,
            ('alt+c',),
        ),
        CommandSpec('field_find_next', 'Next find match', 'text_fields', FIELD_SCOPE, ('f3',)),
        CommandSpec(
            'field_find_prev', 'Previous find match', 'text_fields', FIELD_SCOPE, ('shift+f3',)
        ),
        CommandSpec(
            'field_next_field',
            'Next field / palette category',
            'text_fields',
            FIELD_SCOPE,
            ('tab',),
        ),
        CommandSpec(
            'field_prev_field',
            'Previous field / palette category',
            'text_fields',
            FIELD_SCOPE,
            ('shift+tab',),
        ),
    )
}
