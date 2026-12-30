from dataclasses import dataclass

GLOBAL_SCOPE = 'global'
FIELD_SCOPE = 'field'


@dataclass(frozen=True)
class CommandSpec:
    identifier: str
    title: str
    scope: str
    default_chord: str


# registry block: the whole command vocabulary the surfaces dispatch. `scope` decides which mode the
# chord answers in, so a field-scope binding can never swallow a panel key and vice versa.
COMMANDS: dict[str, CommandSpec] = {
    spec.identifier: spec
    for spec in (
        CommandSpec('panel_explore', 'Focus Explore panel', GLOBAL_SCOPE, '1'),
        CommandSpec('panel_discover', 'Focus Discover panel', GLOBAL_SCOPE, '2'),
        CommandSpec('panel_spec', 'Focus Spec panel', GLOBAL_SCOPE, '3'),
        CommandSpec('panel_plan', 'Focus Plan panel', GLOBAL_SCOPE, '4'),
        CommandSpec('navigate_back', 'Go back to last panel / item', GLOBAL_SCOPE, 'b'),
        CommandSpec('explore_changes', 'Toggle Explore Git Changes', GLOBAL_SCOPE, 'g'),
        CommandSpec('find_in_file', 'Find in current file', GLOBAL_SCOPE, 'ctrl+f'),
        CommandSpec(
            'search_in_files', 'Search text across project files', GLOBAL_SCOPE, 'ctrl+shift+f'
        ),
        CommandSpec('goto_line', 'Go to line in current file', GLOBAL_SCOPE, 'ctrl+l'),
        CommandSpec('terminal', 'Toggle Terminal', GLOBAL_SCOPE, 'ctrl+`'),
        CommandSpec('agent_console', 'Open Agent Console (Debug)', GLOBAL_SCOPE, 'ctrl+alt+c'),
        CommandSpec('command_palette', 'Open Command Palette', GLOBAL_SCOPE, 'ctrl+p'),
        CommandSpec(
            'command_palette_commands',
            'Open Command Palette (Commands)',
            GLOBAL_SCOPE,
            'ctrl+shift+p',
        ),
        CommandSpec('promote_plan', 'Promote selected spec / plan / task', GLOBAL_SCOPE, 'ctrl+up'),
        CommandSpec('demote_plan', 'Demote selected spec / plan / task', GLOBAL_SCOPE, 'ctrl+down'),
        CommandSpec(
            'archive_item', 'Archive or restore selected item', GLOBAL_SCOPE, 'ctrl+shift+a'
        ),
        CommandSpec('toggle_archived', 'Toggle showing archived items', GLOBAL_SCOPE, 'alt+h'),
        CommandSpec('settings', 'Toggle Settings menu', GLOBAL_SCOPE, 'alt+s'),
        CommandSpec('keybindings', 'Toggle Keymap panel', GLOBAL_SCOPE, 'ctrl+k'),
        CommandSpec('debug_inspector', 'Toggle Debug Inspector', GLOBAL_SCOPE, 'ctrl+alt+shift+d'),
        CommandSpec('escape', 'Dismiss overlay', GLOBAL_SCOPE, 'escape'),
        CommandSpec('quit', 'Quit Dandy IDE', GLOBAL_SCOPE, 'ctrl+q'),
        CommandSpec('maximize_window', 'Maximize Window', GLOBAL_SCOPE, 'alt+return'),
        CommandSpec('toggle_full_screen', 'Toggle Full Screen', GLOBAL_SCOPE, 'ctrl+alt+return'),
        CommandSpec('ui_zoom_in', 'Zoom In UI', GLOBAL_SCOPE, 'ctrl+='),
        CommandSpec('ui_zoom_out', 'Zoom Out UI', GLOBAL_SCOPE, 'ctrl+-'),
        CommandSpec('ui_zoom_reset', 'Reset UI Scale to Auto', GLOBAL_SCOPE, 'ctrl+0'),
        CommandSpec('field_commit', 'Submit text field', FIELD_SCOPE, 'return'),
        CommandSpec('field_cancel', 'Cancel text field', FIELD_SCOPE, 'escape'),
        CommandSpec('field_backspace', 'Delete character', FIELD_SCOPE, 'backspace'),
    )
}
