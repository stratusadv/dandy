from __future__ import annotations


from dandy_ide.domain.agent import ActivityBeat
from dandy_ide.domain.console import ConsoleEntry, ConsoleEntryKind
from dandy_ide.domain.discover import parse_ide_links
from dandy_ide.domain.palette import PaletteCategory
from dandy_ide.domain.planning import TaskBrief, WorkStatus
from dandy_ide.domain.text import UiTextPoint, UiTextSelection
from dandy_ide.domain.workspace import SystemStats
from dandy_ide.infrastructure.noop_runners import NoopCodeRepository
from dandy_ide.infrastructure.visual_matrix.fixtures import _make_ide, _seed_rich_workspace
from dandy_ide.infrastructure.visual_matrix.models import RenderContext, VisualScenario
from dandy_ide.infrastructure.workspace_renderer.layout.layout import layout
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from dandy_ide.domain.explorer import GitStatusResult
    from dandy_ide.application.ide_service import IdeService
    from pathlib import Path


def _s01_explore_tree_focus(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    ide.select_panel('explore')
    ide.explorer.explorer.focus_area = 'tree'
    ide.tick(1.0)
    return RenderContext(ide=ide, mouse_pos=(120, 260))


def _s02_explore_viewer_focus(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    ide.select_panel('explore')
    ide.explorer.explorer.focus_area = 'viewer'
    ide.explorer.explorer.move_browse_line(0, visible_lines=36, animated=False)
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s03_explore_filter_active(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    ide.select_panel('explore')
    ide.explorer.set_search('plan')
    ide.tick(1.0)
    return RenderContext(ide=ide, active_field='explore_search', buffer='plan')


def _s04_explore_unreadable(root: Path) -> RenderContext:
    ide = _make_ide(root)
    ide.explorer.explorer.show_unavailable('assets/logo.bin')
    ide.select_panel('explore')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s05_spec_empty(root: Path) -> RenderContext:
    ide = _make_ide(root)
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s06_spec_new_form(root: Path) -> RenderContext:
    ide = _make_ide(root)
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(
        ide=ide,
        active_field='spec_end_state',
        buffer='Build instant fuzzy symbol jump across Python modules',
        creating_spec=True,
    )


def _s07_spec_discovering(root: Path) -> RenderContext:
    ide = _make_ide(root)
    spec = ide.create_spec(
        'Hands-First Instrument Experience: every panel responds instantaneously to keyboard shortcuts.'
    )
    ide.add_criterion('Zero mouse friction across all four panels', spec.id)
    ide.add_criterion('Reading view displays crisp indent guides', spec.id)
    spec.begin_zero_state()
    ide.select_panel('spec')
    ide.tick(0.55)
    return RenderContext(ide=ide)


def _s08_spec_populated(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s09_plan_locked(root: Path) -> RenderContext:
    ide = _make_ide(root)
    spec = ide.create_spec('Incomplete spec without completed zero state yet.')
    spec.begin_zero_state()
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s10_plan_new_form(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(
        ide=ide,
        active_field='spec_new_name',
        buffer='Visual Regression Harness',
        creating_spec=True,
    )


def _s11_plan_populated(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s12_task_locked(root: Path) -> RenderContext:
    ide = _make_ide(root)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s13_task_live_running(root: Path) -> RenderContext:
    ide = _make_ide(root)
    spec_id, plan_id, _t3_id, t4_id = _seed_rich_workspace(ide, root)
    ide.select_task(t4_id)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(0.45)
    ide.planning._active_task = (spec_id, plan_id, t4_id, 'live-run')
    ide.planning.activity.append(
        ActivityBeat(
            label='Editing', description='dandy_ide/infrastructure/workspace_renderer/task.py'
        )
    )
    return RenderContext(ide=ide)


def _s14_task_completed(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _spec_id, _plan_id, t3_id, _t4_id = _seed_rich_workspace(ide, root)
    ide.select_task(t3_id)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s15_palette_empty_query(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    ide.open_command_palette()
    ide.tick(0.25)
    return RenderContext(ide=ide, active_field='palette', buffer='')


def _s16_palette_filtered_matches(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    ide.open_command_palette()
    ide.palette_set_query('plan')
    ide.palette_move(1)
    ide.tick(0.20)
    return RenderContext(ide=ide, active_field='palette', buffer='plan')


def _s17_palette_no_matches(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    ide.tick(1.0)
    ide.open_command_palette()
    ide.palette_set_query('zzzz_nonexistent_xyz')
    ide.tick(0.25)
    return RenderContext(ide=ide, active_field='palette', buffer='zzzz_nonexistent_xyz')


def _s18_palette_impact_pulse(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    ide.open_command_palette()
    ide.palette_set_query('plan')
    ide.palette_move(1)
    ide.execute_palette_item()
    ide.show_notice('Opened plan.py via Command Palette')
    ide.tick(0.06)
    return RenderContext(ide=ide)


def _s19_connection_dropdown(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    ide.select_panel('explore')
    ide.toggle_connection_dropdown()
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s20_settings_appearance(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    ide.select_panel('explore')
    ide.toggle_settings()
    ide.settings.open_group('appearance')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s22_keymap_overlay(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    ide.open_keymap_panel()
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s23_keymap_capturing(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    ide.open_keymap_panel()
    ide.begin_rebind('command_palette')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s25_light_explore_populated(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.select_panel('explore')
    ide.explorer.explorer.focus_area = 'viewer'
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s26_light_palette_overlay(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    ide.open_command_palette()
    ide.palette_set_query('plan')
    ide.palette_move(1)
    ide.tick(0.25)
    return RenderContext(ide=ide, active_field='palette', buffer='plan')


def _s27_crt_effect(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s28_hidpi_150_scale(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark', ui_scale=1.5)
    _seed_rich_workspace(ide, root)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s29_compact_viewport(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark', ui_scale=1.0)
    spec_id, plan_id, _t3_id, t4_id = _seed_rich_workspace(ide, root)
    ide.select_task(t4_id)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(0.6)
    ide.planning._active_task = (spec_id, plan_id, t4_id, 'compact-run')
    ide.planning.activity.append(
        ActivityBeat(label='Running', description='pytest tests/domain/test_planning.py')
    )
    return RenderContext(ide=ide)


def _s30_task_errored(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _spec_id, _plan_id, _t3_id, t4_id = _seed_rich_workspace(ide, root)
    ide.select_task(t4_id)
    ide.set_task_status(WorkStatus.ERRORED, t4_id)
    task = ide.planning.library.selected_task
    assert task is not None
    task.output = 'AssertionError: expected pulse intensity > 0.0 after tick(0.05)'
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s37_settings_app_controls(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.toggle_settings()
    ide.settings.open_group('app_controls')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s38_settings_app_controls_repeat_off(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.toggle_settings()
    ide.settings.open_group('app_controls')
    ide.settings.toggle('key_repeat')
    ide.settings.cycle('key_repeat_speed')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s55_text_editor_mid_cursor_wrapped(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    text = (
        'All text editors support held-key repeat for characters, Backspace, Delete, '
        'and word navigation while keeping Escape, Enter, and toggles debounced.'
    )
    return RenderContext(
        ide=ide, active_field='spec_edit_end_state', buffer=text, cursor=text.index('Delete')
    )


def _s56_text_editor_scrolled_field_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    long_instructions = (
        'Verify held-key repeat across single-line fields, command palette queries, '
        'wrapped spec/plan editors, and horizontal caret tracking when typing past '
        'the visible right edge of the composer box'
    )
    return RenderContext(
        ide=ide,
        active_field='task_instructions',
        buffer=long_instructions,
        cursor=len(long_instructions) - 12,
    )


def _s31_explore_horizontal_scroll(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    ide.select_panel('explore')
    ide.explorer.explorer.open_file(str(root / 'long_lines_demo.py'))
    ide.explorer.explorer.set_content(
        "def compute_workspace_geometry(viewport_width: int, viewport_height: int, scale_factor: float, active_panel: str, creating_spec: bool = False) -> dict[str, int]:\n    description = \"This intentionally long source line exercises smooth horizontal panning, left-edge token clipping against the gutter, and the horizontal scrollbar thumb.\"\n    if viewport_width > 0 and viewport_height > 0:\n        normalized_ratio = (viewport_width / max(1.0, float(viewport_height))) * scale_factor  # trailing comment visible only when scrolled horizontally to the right edge\n        return {'width': viewport_width, 'height': viewport_height, 'ratio': int(normalized_ratio * 100)}\n    return {}"
    )
    ide.explorer.explorer.focus_area = 'viewer'
    ide.explorer.jump_horizontal(38, animated=False)
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _seed_console_entries(ide: IdeService, plan_id: str, task_id: str) -> None:
    ide.console.clear()
    session_key = f'plan-{plan_id}'
    samples = [
        ConsoleEntry(
            '11:14:02',
            ConsoleEntryKind.BOT,
            'Zero State',
            'Ready for Hands-First Instrument Experience (3 facts)',
        ),
        ConsoleEntry(
            '11:14:15',
            ConsoleEntryKind.TASK,
            'Tactile Audio & Living Visuals',
            'Started: Add pulsing live beacon & breathing stripe on active Task cards.',
            plan_id=plan_id,
            task_id=task_id,
            session_key=session_key,
        ),
        ConsoleEntry(
            '11:14:18',
            ConsoleEntryKind.TOOL,
            'read_file',
            'dandy_ide/infrastructure/workspace_renderer/task.py (lines 1-180)',
            plan_id=plan_id,
            task_id=task_id,
            session_key=session_key,
        ),
        ConsoleEntry(
            '11:14:21',
            ConsoleEntryKind.NARRATION,
            'Agent',
            'Inspecting task card stripe geometry and pulse_clock phase before editing.',
            plan_id=plan_id,
            task_id=task_id,
            session_key=session_key,
        ),
        ConsoleEntry(
            '11:14:25',
            ConsoleEntryKind.WRITE,
            'edit_file',
            'dandy_ide/infrastructure/workspace_renderer/task.py (+18 / -4 lines)',
            plan_id=plan_id,
            task_id=task_id,
            session_key=session_key,
            can_mutate_state=True,
        ),
        ConsoleEntry(
            '11:14:27',
            ConsoleEntryKind.SHELL,
            'run_tests',
            'tests/infrastructure/test_task_stripe.py',
            plan_id=plan_id,
            task_id=task_id,
            session_key=session_key,
            is_dangerous=True,
        ),
        ConsoleEntry(
            '11:14:29',
            ConsoleEntryKind.SHELL,
            'bash',
            ".venv/bin/python - <<'EOF'\nimport pygame\npygame.font.init()\nprint('ok')\nEOF",
            plan_id=plan_id,
            task_id=task_id,
            session_key=session_key,
        ),
        ConsoleEntry(
            '11:14:33',
            ConsoleEntryKind.DEVIATION,
            'Tactile Audio & Living Visuals',
            'Added 2px focus rail in Explore viewer alongside breathing task indicator.',
            plan_id=plan_id,
            task_id=task_id,
            session_key=session_key,
        ),
        ConsoleEntry(
            '11:14:36',
            ConsoleEntryKind.ERROR,
            'bash',
            'AssertionError: expected pulse intensity > 0.0 after tick(0.05)',
            plan_id=plan_id,
            task_id=task_id,
            session_key=session_key,
        ),
    ]
    for entry in samples:
        ide.console.console.append(entry)


def _s32_console_expanded_empty(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    ide.console.clear()
    ide.select_panel('explore')
    ide.console.expand(animated=False)
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s33_console_live_stream(root: Path) -> RenderContext:
    ide = _make_ide(root)
    spec_id, plan_id, _t3_id, t4_id = _seed_rich_workspace(ide, root)
    ide.workspace.spec_plans_expanded = True
    ide.workspace.select('spec', animate=False)
    ide.planning._active_task = (spec_id, plan_id, t4_id, 'run-live-demo')
    ide.planning._task_queue = [(spec_id, plan_id, t4_id)]
    _seed_console_entries(ide, plan_id, t4_id)
    ide.console.expand(animated=False)
    ide.workspace.pulse_clock = 0.8
    return RenderContext(ide=ide)


def _s34_console_filtered_deviations(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _spec_id, plan_id, _t3_id, t4_id = _seed_rich_workspace(ide, root)
    _seed_console_entries(ide, plan_id, t4_id)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.console.expand(animated=False)
    ide.set_agent_console_filter('deviations')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s35_console_light_theme(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _spec_id, plan_id, _t3_id, t4_id = _seed_rich_workspace(ide, root)
    _seed_console_entries(ide, plan_id, t4_id)
    ide.select_panel('explore')
    ide.console.expand(animated=False)
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s36_console_compact_viewport(root: Path) -> RenderContext:
    ide = _make_ide(root)
    spec_id, plan_id, _t3_id, t4_id = _seed_rich_workspace(ide, root)
    ide.workspace.spec_plans_expanded = True
    ide.workspace.select('spec', animate=False)
    ide.planning._active_task = (spec_id, plan_id, t4_id, 'run-compact')
    _seed_console_entries(ide, plan_id, t4_id)
    ide.console.expand(animated=False)
    ide.workspace.pulse_clock = 0.5
    return RenderContext(ide=ide)


_SAMPLE_DIFF_EXPLORER = """diff --git a/dandy_ide/domain/explorer/explorer.py b/dandy_ide/domain/explorer/explorer.py
index 4b12a0c..89d3e12 100644
--- a/dandy_ide/domain/explorer/explorer.py
+++ b/dandy_ide/domain/explorer/explorer.py
@@ -1,11 +1,22 @@
+from dandy_ide.domain.explorer.git.changes import (
+    EXPLORE_MODE_CHANGES,
+    EXPLORE_MODE_FILES,
+    GitChangesState,
+)
 from dandy_ide.domain.explorer.tree import FileNode, FileTree
 from dandy_ide.domain.explorer.viewer import DocumentViewer


 class Explorer:
     def __init__(self, tree_width: int = 260) -> None:
         self._tree = FileTree(tree_width=tree_width)
         self._viewer = DocumentViewer()
+        self.git_changes = GitChangesState()
+        self.mode: str = EXPLORE_MODE_FILES
         self.focus_area: str = "tree"
+
+    @property
+    def is_showing_diff(self) -> bool:
+        return self.mode == EXPLORE_MODE_CHANGES and self.git_changes.show_diff
@@ -158,12 +169,16 @@ class Explorer:
     def jump_end(self, animated: bool = False) -> None:
         self._viewer.jump_end(animated=animated)

     def tick(self, dt: float, animated: bool = True) -> None:
-        # Previously ticked only the document viewer
         self._viewer.tick(dt, animated=animated)
+        self.git_changes.tick(dt, animated=animated)
"""

_SAMPLE_HEAD_DIFF_SOUND = """diff --git a/dandy_ide/infrastructure/sound.py b/dandy_ide/infrastructure/sound.py
--- a/dandy_ide/infrastructure/sound.py
+++ b/dandy_ide/infrastructure/sound.py
@@ -29,0 +30,3 @@
+    total_ms = max(note.onset_ms + note.duration_ms for note in notes)
+    total_samples = max(1, int(SAMPLE_RATE * total_ms / 1000.0))
+    mix = [0.0] * total_samples
@@ -37,3 +37,3 @@
-        attack_samples = max(1, int(SAMPLE_RATE * 0.003))
-        click_samples = max(1, int(SAMPLE_RATE * 0.004))
-        base_amp = max(0.0, min(note.volume, 0.30))
+        attack_samples = max(1, int(SAMPLE_RATE * 0.0022))
+        click_samples = max(1, int(SAMPLE_RATE * 0.0032))
+        base_amp = max(0.0, min(note.volume, 0.35))
@@ -46,2 +45,0 @@
-        # legacy clamp removed
-        old_scale = 0.9
@@ -48,1 +48,2 @@
-        # Old tail taper
+        # Soft tail taper in last 10% so waveforms never pop
+        tail = (1.0 - progress) / 0.10 if progress > 0.90 else 1.0
"""

_SAMPLE_PORCELAIN = 'M  dandy_ide/domain/explorer/explorer.py\nA  dandy_ide/domain/explorer/git_changes.py\n M dandy_ide/application/explorer_service.py\n M DESIGN.md\n D dandy_ide/legacy_stub.py\n?? notes/release_checklist.md'


class _SeededGitRepo(NoopCodeRepository):
    def __init__(self, *, porcelain: str | None = _SAMPLE_PORCELAIN) -> None:
        self._porcelain = porcelain

    def current_branch(self) -> str | None:
        return 'feat/explore-git-changes' if self._porcelain is not None else None

    def status(self) -> str:
        return self._porcelain or ''

    def porcelain_status(self) -> str | None:
        return self._porcelain

    def diff(self, path: str | None = None, staged: bool = False) -> str:
        return _SAMPLE_DIFF_EXPLORER

    def diff_head(self, path: str) -> str:
        if path == 'dandy_ide/infrastructure/sound.py':
            return _SAMPLE_HEAD_DIFF_SOUND
        return _SAMPLE_DIFF_EXPLORER

    def read(self, path: str) -> str:
        return ''


def _attach_seeded_git(ide: IdeService, *, porcelain: str | None = _SAMPLE_PORCELAIN) -> None:
    repo = _SeededGitRepo(porcelain=porcelain)
    ide.explorer.set_code_repository(repo)
    ide.project = ide.project.__class__(
        root=ide.project.root, name=ide.project.name, git_branch=repo.current_branch()
    )
    ide.explorer.refresh_git_changes()


def _s39_explore_git_changes_diff(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    _attach_seeded_git(ide)
    ide.select_panel('explore')
    ide.explorer_set_mode('changes')
    ide.explorer.explorer.focus_area = 'viewer'
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s40_explore_git_changes_source_view(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    _attach_seeded_git(ide)
    ide.select_panel('explore')
    ide.explorer_set_mode('changes')
    ide.explorer_toggle_change_view()
    ide.explorer.explorer.focus_area = 'viewer'
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s41_explore_git_changes_clean(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    _attach_seeded_git(ide, porcelain='')
    ide.select_panel('explore')
    ide.explorer_set_mode('changes')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s42_explore_git_changes_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    _attach_seeded_git(ide)
    ide.select_panel('explore')
    ide.explorer_set_mode('changes')
    ide.explorer.explorer.focus_area = 'viewer'
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s43_explore_git_changes_compact(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    _attach_seeded_git(ide)
    ide.select_panel('explore')
    ide.explorer_set_mode('changes')
    ide.explorer.explorer.focus_area = 'tree'
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s44_explore_files_git_badges(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    _attach_seeded_git(
        ide,
        porcelain='M  dandy_ide/infrastructure/git_code_repository.py\nA  dandy_ide/infrastructure/file_tree.py\n M dandy_ide/infrastructure/sound.py\n M dandy_ide/infrastructure/fonts.py\n?? dandy_ide/infrastructure/assets.py\n M DESIGN.md',
    )
    ide.select_panel('explore')
    ide.explorer_set_mode('files')
    ide.explorer.explorer.focus_area = 'tree'
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s46_explore_files_git_gutter_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    _attach_seeded_git(
        ide,
        porcelain='M  dandy_ide/infrastructure/git_code_repository.py\nA  dandy_ide/infrastructure/file_tree.py\n M dandy_ide/infrastructure/sound.py\n M dandy_ide/infrastructure/fonts.py\n?? dandy_ide/infrastructure/assets.py\n M DESIGN.md',
    )
    ide.select_panel('explore')
    ide.explorer_set_mode('files')
    ide.explorer.explorer.focus_area = 'viewer'
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s45_explore_svg_icons_light_hidpi(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light', ui_scale=1.5)
    _seed_rich_workspace(ide, root)
    ide.select_panel('explore')
    ide.explorer.explorer.focus_area = 'tree'
    ide.tick(1.0)
    return RenderContext(ide=ide)


_LONG_DEVIATION_TEXT = (
    'During task execution the agent discovered that the existing audio synthesizer '
    'relied on a fixed 3.0ms attack envelope that produced faint clicks at 44.1 kHz '
    'when switching panels rapidly under high CPU pressure.\n\n'
    'Proposed adjustment applied:\n'
    '1. Shortened the attack ramp from 3.0ms to 2.2ms with a cosine-smoothed onset '
    'so rapid keyboard navigation stays crisp without clipping.\n'
    '2. Added a 10% tail taper across all synthesized voices to prevent DC-offset pops '
    'when two feedback events overlap.\n'
    '3. Kept the public FeedbackEvent contract untouched so domain and application '
    'layers remain 100% pure Python with zero pygame imports.\n\n'
    'Verification notes:\n'
    '- Ran full unit test suite (all audio and presentation tests pass under dummy SDL).\n'
    '- Verified zero audible pops during rapid [ ] panel switching and Ctrl+P navigation.\n'
    '- Please review the updated envelope constants in dandy_ide/infrastructure/sound.py '
    'and acknowledge this deviation before marking the Plan complete.'
)


def _s47_deviation_inspector_long_text(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    task = ide.planning.library.selected_task
    assert task is not None
    long_dev = ide.record_deviation(_LONG_DEVIATION_TEXT, task_id=task.id)
    ide.record_deviation(
        'Skipped legacy compatibility shim after verifying zero call sites remained in the repository.',
        task_id=task.id,
    )
    ide.inspect_deviation(long_dev.id)
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s48_deviation_inspector_light_compact(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    task = ide.planning.library.selected_task
    assert task is not None
    long_dev = ide.record_deviation(_LONG_DEVIATION_TEXT, task_id=task.id)
    ide.acknowledge_deviation(long_dev.id)
    ide.inspect_deviation(long_dev.id)
    ide.scroll_deviation_inspector(4)
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _seed_multi_spec_alignment_workspace(ide: IdeService, root: Path) -> None:
    first_spec_id, _plan_id, _t3_id, _t4_id = _seed_rich_workspace(ide, root)
    second_spec = ide.create_spec(
        'Git Changes & Gutter Awareness: browse modified files and inline diff bars.'
    )
    ide.add_criterion('Gutter bars align with line numbers at every scale', second_spec.id)
    second_spec.complete_zero_state(
        ['Explorer renders syntax-highlighted code with line-number gutters.']
    )
    third_spec = ide.create_spec(
        'Consistent Vertical Rhythm: Spec, Plan, and Task cards stay vertically locked.'
    )
    ide.add_criterion('Zero vertical jump when hopping between panels', third_spec.id)
    third_spec.complete_zero_state(['Spec, Plan, and Task share CARD_HEIGHT and top padding.'])
    ide.select_spec(first_spec_id)
    ide.planning._zero_state_jobs.clear()
    ide.notice = ''
    ide._notice_remaining = 0.0


def _s49_panel_vertical_alignment_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_multi_spec_alignment_workspace(ide, root)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s50_panel_vertical_alignment_spec_compact(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_multi_spec_alignment_workspace(ide, root)
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s51_explore_image_preview_png(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    logo_path = root / 'dandy_ide' / 'assets' / 'logos' / 'dandy_icon_256.png'
    ide.explorer_open_file(str(logo_path))
    ide.select_panel('explore')
    ide.explorer.explorer.focus_area = 'viewer'
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s52_explore_image_preview_zoom_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    logo_path = root / 'dandy_ide' / 'assets' / 'logos' / 'dandy_icon_white_256.png'
    ide.explorer_open_file(str(logo_path))
    ide.explorer_cycle_image_backdrop()
    ide.explorer_zoom_image(1)
    ide.explorer_zoom_image(1)
    ide.explorer_pan_image(-30.0, 20.0, animated=False)
    ide.select_panel('explore')
    ide.explorer.explorer.focus_area = 'viewer'
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s53_explore_image_preview_svg(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    svg_path = root / 'dandy_ide' / 'assets' / 'icons' / 'panels' / 'explore.svg'
    ide.explorer_open_file(str(svg_path))
    ide.select_panel('explore')
    ide.explorer.explorer.focus_area = 'viewer'
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s54_explore_image_preview_compact(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    logo_path = root / 'dandy_ide' / 'assets' / 'logos' / 'dandy_icon_256.png'
    ide.explorer_open_file(str(logo_path))
    ide.select_panel('explore')
    ide.explorer.explorer.focus_area = 'viewer'
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _seed_recent_files(ide: IdeService, root: Path) -> list[str]:
    all_file_nodes = ide.explorer.explorer.all_files()
    init_files = [
        file_node.path for file_node in all_file_nodes if file_node.name == '__init__.py'
    ][:3]
    other_files = [
        file_node.path for file_node in all_file_nodes if file_node.name != '__init__.py'
    ]
    chosen_paths = (init_files + other_files)[:30]
    ide.explorer.explorer.set_recent_files(chosen_paths)
    if chosen_paths:
        ide.explorer_open_file(chosen_paths[0])
    return chosen_paths


def _s68_explore_compact_recent_changes(root: Path) -> RenderContext:
    from dandy_ide.domain.explorer import (
        CHANGE_SCOPE_STAGED,
        CHANGE_SCOPE_UNSTAGED,
        CHANGE_SCOPE_UNTRACKED,
        EXPLORE_MODE_CHANGES,
        GitChangeItem,
    )

    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    ide.explorer.explorer.set_mode(EXPLORE_MODE_CHANGES)
    changes = (
        GitChangeItem(
            path='dandy_ide/application/ide_service.py', status_code='M', scope=CHANGE_SCOPE_STAGED
        ),
        GitChangeItem(
            path='dandy_ide/domain/explorer/explorer.py',
            status_code='M',
            scope=CHANGE_SCOPE_UNSTAGED,
        ),
        GitChangeItem(
            path='dandy_ide/infrastructure/workspace_renderer/explore.py',
            status_code='M',
            scope=CHANGE_SCOPE_UNSTAGED,
        ),
        GitChangeItem(
            path='dandy_ide/infrastructure/workspace_renderer/layout_explore.py',
            status_code='M',
            scope=CHANGE_SCOPE_UNSTAGED,
        ),
        GitChangeItem(
            path='tests/application/test_ide_service.py', status_code='A', scope=CHANGE_SCOPE_STAGED
        ),
        GitChangeItem(
            path='dandy_ide/infrastructure/new_adapter.py',
            status_code='?',
            scope=CHANGE_SCOPE_UNTRACKED,
        ),
        GitChangeItem(
            path='dandy_ide/infrastructure/removed_helper.py',
            status_code='D',
            scope=CHANGE_SCOPE_UNSTAGED,
        ),
    )
    ide.explorer.explorer.git_changes.set_changes(changes, is_git_repo=True)
    ide.explorer.explorer.git_changes.select_key(changes[1].key)
    ide.select_panel('spec')
    ide.tick(1.0)
    rects = layout((1440, 900), ide)
    recent_rows = rects['widgets']['explore'].get('compact_recent_rows', [])
    hover_position = recent_rows[2][1].center if len(recent_rows) > 2 else None
    return RenderContext(ide=ide, mouse_pos=hover_position)


def _s69_explore_compact_recent_changes_empty_light(root: Path) -> RenderContext:
    from dandy_ide.domain.explorer import EXPLORE_MODE_CHANGES

    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.explorer.explorer.set_mode(EXPLORE_MODE_CHANGES)
    ide.explorer.explorer.git_changes.set_changes((), is_git_repo=True)
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s57_explore_compact_recent_files(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    _seed_recent_files(ide, root)
    ide.select_panel('spec')
    ide.tick(1.0)
    rects = layout((1440, 900), ide)
    recent_rows = rects['widgets']['explore'].get('compact_recent_rows', [])
    hover_position = recent_rows[3][1].center if len(recent_rows) > 3 else None
    return RenderContext(ide=ide, mouse_pos=hover_position)


def _s58_explore_compact_recent_scrolled_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    _seed_recent_files(ide, root)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    initial_rects = layout((1024, 640), ide)
    capacity = initial_rects['widgets']['explore'].get('compact_recent_capacity')
    ide.explorer.scroll_recent_files(8, visible_count=capacity)
    scrolled_rects = layout((1024, 640), ide)
    recent_rows = scrolled_rects['widgets']['explore'].get('compact_recent_rows', [])
    hover_position = recent_rows[2][1].center if len(recent_rows) > 2 else None
    return RenderContext(ide=ide, mouse_pos=hover_position)


def _s59_explore_compact_recent_empty(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    ide.explorer.explorer.set_recent_files(())
    ide.explorer.explorer._viewer.reset()
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s60_spec_archived_inline(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    archived_spec = ide.create_spec(
        'Legacy Telemetry Export: stream structured metrics to local JSONL files.'
    )
    ide.add_criterion('Metrics flush cleanly on shutdown', archived_spec.id)
    archived_spec.complete_zero_state(
        ['Existing workspace persists JSON files inside .dandy/ide/.']
    )
    ide.set_spec_status(WorkStatus.COMPLETE, archived_spec.id)
    ide.set_spec_archived(True, archived_spec.id)
    ide.set_show_archived('spec', True)
    ide.select_spec(archived_spec.id)
    ide.select_panel('spec')
    ide.planning._zero_state_jobs.clear()
    ide.notice = ''
    ide._notice_remaining = 0.0
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s61_spec_all_archived_hidden(root: Path) -> RenderContext:
    ide = _make_ide(root)
    first_id, _plan_id, _t3_id, _t4_id = _seed_rich_workspace(ide, root)
    second_spec = ide.create_spec('Archive Migration: preserve legacy workspace states.')
    ide.add_criterion('Legacy status migrates cleanly', second_spec.id)
    second_spec.complete_zero_state(['Workspace state loads via JsonStateRepository.'])
    ide.set_spec_status(WorkStatus.COMPLETE, first_id)
    ide.set_spec_status(WorkStatus.REVIEWING, second_spec.id)
    ide.set_spec_archived(True, first_id)
    ide.set_spec_archived(True, second_spec.id)
    ide.select_panel('spec')
    ide.planning._zero_state_jobs.clear()
    ide.notice = ''
    ide._notice_remaining = 0.0
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s62_plan_archived_inline_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    spec_id, _p2_id, _t3_id, _t4_id = _seed_rich_workspace(ide, root)
    spec = ide.planning.library.find_spec(spec_id)
    assert spec is not None
    first_plan = spec.plans[0]
    ide.set_plan_archived(True, first_plan.id)
    ide.set_show_archived('spec', True)
    ide.select_plan(first_plan.id, spec_id=spec_id)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.notice = ''
    ide._notice_remaining = 0.0
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s63_task_archived_inline(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _spec_id, _plan_id, _t3_id, t4_id = _seed_rich_workspace(ide, root)
    ide.set_task_archived(True, t4_id)
    ide.set_show_archived('spec', True)
    ide.select_task(t4_id)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.notice = ''
    ide._notice_remaining = 0.0
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s64_plan_toolbar_compact(root: Path) -> RenderContext:
    ide = _make_ide(root)
    spec_id, p2_id, _t3_id, _t4_id = _seed_rich_workspace(ide, root)
    spec = ide.planning.library.find_spec(spec_id)
    assert spec is not None
    ide.set_plan_archived(True, spec.plans[0].id)
    ide.select_plan(p2_id, spec_id=spec_id)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.notice = ''
    ide._notice_remaining = 0.0
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s65_system_pressure_dropdown_nominal(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    ide.toggle_system_dropdown()
    ide.workspace_service.stats = SystemStats(
        memory=32.0,
        processor_percent=18.5,
        network=42.4,
        network_down=36.2,
        network_up=6.2,
        memory_used_gb=5.1,
        memory_total_gb=16.0,
        load_average=0.45,
    )
    ide.workspace.agent_metrics.load_totals(
        total_turns=42, total_input_tokens=104_200, total_output_tokens=24_200
    )
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s66_system_pressure_dropdown_high_active(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    ide.toggle_system_dropdown()
    ide.workspace_service.stats = SystemStats(
        memory=91.2,
        processor_percent=88.4,
        network=2450.0,
        network_down=1840.0,
        network_up=610.0,
        memory_used_gb=14.6,
        memory_total_gb=16.0,
        load_average=6.42,
    )
    ide.workspace.spinner.angle_degrees = 42.0
    ide.workspace.spinner.current_tps = 2.4
    ide.workspace.agent_metrics.load_totals(
        total_turns=143, total_input_tokens=1_168_400, total_output_tokens=270_400
    )
    ide.workspace.agent_metrics.record(turns=5, input_tokens=8_960, output_tokens=2_240, snap=True)
    ide.send_discover_message('Audit hot render paths')
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s67_system_pressure_dropdown_light_compact(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.toggle_system_dropdown()
    ide.workspace_service.stats = SystemStats(
        memory=62.0,
        processor_percent=56.5,
        network=380.0,
        network_down=295.4,
        network_up=84.6,
        memory_used_gb=9.9,
        memory_total_gb=16.0,
        load_average=2.15,
    )
    ide.workspace.agent_metrics.load_totals(
        total_turns=16, total_input_tokens=36_380, total_output_tokens=9_100
    )
    ide.workspace.agent_metrics.record(turns=2, input_tokens=2_160, output_tokens=560, snap=True)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s70_spec_scrollable_overflow(root: Path, *, theme_mode: str = 'dark') -> RenderContext:
    ide = _make_ide(root, theme_mode=theme_mode)
    long_end_state = (
        'Build a hands-first, keyboard-driven crafting IDE where every panel responds '
        'immediately to navigation and editing without visual jitter or clipped content.\n'
        'Long specification end states and multi-fact zero-state inventories must scroll '
        'smoothly with the mouse wheel, display a proportional scrollbar when overflowing, '
        'and clamp cleanly at both top and bottom boundaries across Dark, Light, and HiDPI scales.'
    )
    spec = ide.create_spec(long_end_state)
    spec.complete_zero_state(
        [
            'Workspace uses four DDD layers with pure Python domain and application packages.',
            'Explore panel renders file tree, changes list, and compact recent lists with uniform 20px rows.',
            'SVG icons are rasterized with pygame.image.load_sized_svg and cached per theme and scale.',
            'Settings are schema-driven JSON nested under appearance and app_controls groups.',
            'Keybindings are persisted in ~/.config/dandy/ide/keymap.json overlaid onto keymap.defaults.json.',
            'Agent Console flattens multiline shell commands so rows never bleed vertically.',
            'Spec panel End State and Zero State boxes support vertical mouse-wheel scrolling.',
            'Visual matrix validates layout invariants across 70+ rendered states.',
            'MCP server exposes the full IdeService facade over stdio and streamable HTTP.',
            'CRT post-pass applies optional bloom, scanlines, and vignette per frame.',
            'ProceduralSoundPlayer synthesizes 44.1 kHz micro-sounds safely under dummy SDL audio.',
            'All end-user state persists under .dandy/ide/ and ~/.config/dandy/ide/ without polluting the repository root.',
        ]
    )
    ide.add_criterion('End State box scrolls cleanly when text overflows', spec.id)
    ide.add_criterion('Zero State box scrolls cleanly when facts overflow', spec.id)
    ide.select_panel('spec')
    ide.tick(1.0)
    ide.scroll_spec_detail(140)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s71_spec_scrollable_overflow_light(root: Path) -> RenderContext:
    return _s70_spec_scrollable_overflow(root, theme_mode='light')


def _s72_discover_full_with_links(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    spec = ide.create_spec('Refactor payment webhooks for idempotency')
    spec.complete_zero_state(['Webhook endpoint in app/main.py', 'PostgreSQL storage'])
    ide.add_criterion('Duplicate webhook deliveries are safely ignored', spec.id)
    plan = ide.create_plan('Webhook Dedupe', 'Persist event IDs', spec.id)
    ide.create_task('Add idempotency table', plan.id)

    chat_running = ide.create_discover_chat('Investigate retries')
    chat_running.add_user_message('How does retry backoff behave under load?')
    chat_running.running = True

    chat_unread = ide.create_discover_chat('Auth token lifecycle')
    chat_unread.add_user_message('Where are refresh tokens rotated?')
    chat_unread.add_assistant_message(
        'Token rotation happens in [auth.py](ide://file/app/auth.py#L12).',
        links=parse_ide_links('Token rotation happens in [auth.py](ide://file/app/auth.py#L12).'),
        mark_unread=True,
    )

    chat_active = ide.create_discover_chat('Webhook Architecture')
    chat_active.add_user_message('Walk me through the webhook handler and related plans.')
    reply_text = (
        'The webhook entry point lives in [main.py](ide://file/app/main.py#L4) '
        'and current diffs are in [Changes](ide://changes). '
        f'You can review [Payment Spec](ide://spec/{spec.id}), '
        f'the active plan [Webhook Dedupe](ide://plan/{plan.id}), '
        'or adjust [Theme Settings](ide://setting/appearance.theme).'
    )
    chat_active.add_assistant_message(
        reply_text, links=parse_ide_links(reply_text), mark_unread=False
    )
    ide.select_discover_chat(chat_active.id)
    ide.select_panel('discover')
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(
        ide=ide, active_field='discover_input', buffer='Should we also cap retry attempts at 5?'
    )


def _s73_discover_compact_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    c1 = ide.create_discover_chat('Startup profiling')
    c1.add_user_message('Why does cold boot take 400ms?')
    c1.add_assistant_message('Font rasterization dominates startup.', mark_unread=False)

    c2 = ide.create_discover_chat('Schema migration notes')
    c2.add_user_message('Check backwards compatibility for settings.')
    c2.add_assistant_message('All new fields default cleanly.', mark_unread=True)

    c3 = ide.create_discover_chat('Live GPU diagnostics')
    c3.add_user_message('Inspect OpenGL context fallback.')
    c3.running = True

    ide.select_panel('explore')
    ide.tick(1.0)
    ide.workspace.pulse_clock = 1.05
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s74_plan_unified_countdown_steering(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    spec = ide.create_spec('Ship unified Plan panel with live steering')
    ide.add_criterion('Approved plans auto-start after 5s countdown', spec.id)
    ide.add_criterion('Steering notes steer subsequent agent turns', spec.id)
    spec.complete_zero_state(['Domain layer is pure Python', '440+ tests passing'])

    plan = ide.create_plan(
        'Unified Execution Flow', 'Auto-run tasks after approval with live steering', spec.id
    )
    t1 = ide.create_task('Wire 5-second approval countdown', plan.id)
    t1.status = WorkStatus.COMPLETE
    t2 = ide.create_task('Stream task output & steering into Plan panel', plan.id)
    t2.status = WorkStatus.IN_PROGRESS
    t2.output = 'Updating layout_plan.py and plan.py...\nRunning unit checks...'
    t2.record_deviation('Renamed legacy task_rows rect to unified plan task_rows')
    ide.create_task('Auto-validate Spec criteria on completion', plan.id)
    plan.selected_task_id = t2.id

    plan.status = WorkStatus.APPROVED
    plan.approval_countdown = 3.4
    plan.add_steering_note('Keep row heights aligned with Spec INFO cards')

    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    plan.approval_countdown = 3.4
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(
        ide=ide, active_field='spec_steer', buffer='Prefer theme.accent for countdown pill'
    )


def _s75_spec_criteria_validated_compact(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    spec = ide.create_spec('Automated criteria verification after plan completion')
    spec.complete_zero_state(['All domain models serialized', 'BotRunner ready'])
    ide.add_criterion('All unit tests pass without regressions', spec.id)
    ide.add_criterion('Discover chats enforce 20-chat auto-archive', spec.id)
    ide.add_criterion('Missing criteria generate an unapproved follow-up plan', spec.id)
    spec.mark_criterion_complete(0, True)
    spec.mark_criterion_complete(1, True)
    spec.validating_criteria = True

    p1 = ide.create_plan('Core Workflow', 'Merged Plan + Discover', spec.id)
    p1.status = WorkStatus.COMPLETE
    t1 = ide.create_task('Implement domain & services', p1.id)
    t1.status = WorkStatus.COMPLETE

    ide.select_panel('spec')
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s76_discover_long_chat_auto_scrolled(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    chat = ide.create_discover_chat('Deep Performance Audit')
    for turn_index in range(1, 9):
        chat.add_user_message(f'Turn {turn_index}: How does module {turn_index} handle state?')
        chat.add_assistant_message(
            f'Turn {turn_index} summary: state stays pure inside domain models and '
            'flows outward to the renderer without blocking the UI thread.',
            mark_unread=False,
        )
    chat.add_user_message('Show me the latest entry point and keep scrolled to bottom.')
    chat.add_assistant_message(
        'Latest reply pinned at bottom with [main.py](ide://file/app/main.py#L4) and [Changes](ide://changes).',
        links=parse_ide_links(
            'Latest reply pinned at bottom with [main.py](ide://file/app/main.py#L4) and [Changes](ide://changes).'
        ),
        mark_unread=False,
    )
    ide.select_discover_chat(chat.id)
    ide.select_panel('discover')
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s77_discover_markdown_code(root: Path, *, theme_mode: str = 'dark') -> RenderContext:
    ide = _make_ide(root, theme_mode=theme_mode)
    chat = ide.create_discover_chat('Renderer Architecture Walkthrough')
    chat.add_user_message(
        'How does `code_view.py` share highlighting between **Explore** and *Discover*?'
    )
    assistant_reply = (
        '# Shared Code Rendering\n\n'
        'Both panels delegate to [`code_view.py`](ide://file/dandy_ide/infrastructure/workspace_renderer/code_view.py#L1) '
        'so **Explore** improvements flow straight into *Discover* bubbles (replacing ~~plain wrapped code~~).\n\n'
        '## Implementation Summary\n\n'
        '- [x] Resolve fence languages via `language_for_fence()`\n'
        '- [x] Share `draw_code_viewport()` for gutter numbers, indent guides, and syntax tokens\n'
        '- [ ] Add optional copy button in future iteration\n\n'
        '> Keeping a single code viewport renderer ensures consistent colors and metrics across views.\n\n'
        '```python\n'
        "def highlight_snippet(source: str, fence: str = 'py') -> list[str]:\n"
        '    language = language_for_fence(fence)\n'
        '    # Shared tokenizer used by Explore and Discover\n'
        '    return [tokenize(line, language) for line in source.splitlines()]\n'
        '```\n\n'
        'Check [Changes](ide://changes) or [Theme](ide://setting/appearance.theme) for contrast.'
    )
    chat.add_assistant_message(
        assistant_reply, links=parse_ide_links(assistant_reply), mark_unread=False
    )
    chat.follow_tail = False
    chat.scroll_offset = 0.0
    ide.select_discover_chat(chat.id)
    ide.select_panel('discover')
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s77_discover_markdown_code_dark(root: Path) -> RenderContext:
    return _s77_discover_markdown_code(root, theme_mode='dark')


def _s78_discover_markdown_code_light(root: Path) -> RenderContext:
    return _s77_discover_markdown_code(root, theme_mode='light')


def _s79_discover_markdown_tables_compact(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    chat = ide.create_discover_chat('Layer & Language Matrix')
    chat.add_user_message(
        'Summarize the supported fence aliases and verify table wrapping:\n\n'
        '```bash\n'
        'just test && just smoke\n'
        '```'
    )
    reply_text = (
        '### Highlight Mapping\n\n'
        '| Fence | Canonical | Notes |\n'
        '| :--- | :---: | ---: |\n'
        '| `py`, `python3` | `python` | Full keywords |\n'
        '| `ts`, `tsx` | `javascript` | Shared JS/TS |\n'
        '| `rs`, `cpp` | `clike` | C-family |\n\n'
        '---\n\n'
        '1. Parse Markdown purely in `domain/markdown/`\n'
        '2. Measure and cache layouts in `_chat_layout_cache`\n'
        '   - Zero per-frame reparsing during panel slides\n'
        '3. Render code blocks through `code_view.draw_code_block`\n\n'
        '```typescript\n'
        'export interface PanelMetric {\n'
        '    readonly width: number;\n'
        '    readonly active: boolean;\n'
        '}\n'
        '```'
    )
    chat.add_assistant_message(reply_text, links=parse_ide_links(reply_text), mark_unread=False)
    chat.follow_tail = False
    chat.scroll_offset = 120.0
    ide.select_discover_chat(chat.id)
    ide.select_panel('discover')
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s80_discover_compact_breathing_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    c1 = ide.create_discover_chat('Idle architecture notes')
    c1.add_user_message('Summarize DDD layers.')
    c1.add_assistant_message('Domain and application stay pure Python.', mark_unread=False)

    c2 = ide.create_discover_chat('Unread review findings')
    c2.add_user_message('Check test coverage gaps.')
    c2.add_assistant_message('Added performance tests.', mark_unread=True)

    c3 = ide.create_discover_chat('Active GPU shader audit')
    c3.add_user_message('Inspect zero-copy texture upload.')
    c3.running = True

    ide.select_panel('explore')
    ide.tick(1.0)
    ide.workspace.pulse_clock = 1.05
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s81_spec_pre_plan_editable(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    spec = ide.create_spec(
        'Support inline spec revision before plans exist: edit the spec name, '
        'revise the end state, regenerate zero state facts, or remake from scratch.'
    )
    spec.apply_generated_name('Pre-Plan Spec Revision Workflow')
    spec.complete_zero_state(
        [
            'Specification holds end_state, criteria, and zero_state in domain/planning.',
            'DandyBotRunner gathers zero state facts and concise spec names in one turn.',
            'No plans have been generated yet so revision controls remain unlocked.',
        ]
    )
    ide.add_criterion('Users can edit spec name and end state before generating plans', spec.id)
    ide.add_criterion('Regenerate refreshes zero state facts and spec name cleanly', spec.id)
    ide.planning._zero_state_jobs.clear()
    ide.select_panel('spec')
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s82_spec_editing_end_state(root: Path) -> RenderContext:
    ctx = _s81_spec_pre_plan_editable(root)
    spec = ctx.ide.planning.library.selected_spec
    assert spec is not None
    edited = spec.end_state + ' Preserve existing criteria while refreshing zero state.'
    return RenderContext(
        ide=ctx.ide, active_field='spec_edit_end_state', buffer=edited, cursor=len(edited)
    )


def _s83_spec_editing_name_light_compact(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    spec = ide.create_spec(
        'Allow revising spec name, end state, zero state, or remaking before plans exist.'
    )
    spec.apply_generated_name('Spec Revision Before Plans')
    spec.complete_zero_state(
        [
            'Spec panel supports inline editing and regeneration before plans exist.',
            'Compact viewport fits toolbar controls without overlap.',
        ]
    )
    ide.add_criterion('Toolbar fits cleanly on 1024x640 viewports', spec.id)
    ide.planning._zero_state_jobs.clear()
    ide.select_panel('spec')
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    edited_name = 'Editable Pre-Plan Spec Flow'
    return RenderContext(
        ide=ide, active_field='spec_edit_name', buffer=edited_name, cursor=len(edited_name)
    )


def _s84_spec_remake_prefilled(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    draft_end_state = (
        'Add keyboard-first spec revision controls so premature Enter presses\n'
        'can be fixed immediately before generating plans.'
    )
    draft_name = 'Pre-Plan Spec Revision'
    ide.select_panel('spec')
    ide.tick(1.0)
    ide.notice = 'Remaking spec — revise end state or press Esc to discard'
    ide._notice_remaining = 3.5
    return RenderContext(
        ide=ide,
        active_field='spec_end_state',
        buffer=draft_end_state,
        cursor=len(draft_end_state),
        creating_spec=True,
        spec_draft_end_state=draft_end_state,
        spec_draft_name=draft_name,
    )


def _s85_discover_full_thinking_animation(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    chat = ide.create_discover_chat('Trace GPU Texture Upload')
    chat.add_user_message('Walk me through how the OpenGL presenter avoids RGB copies.')
    chat.running = True
    ide.select_discover_chat(chat.id)
    ide.select_panel('discover')
    ide.tick(1.0)
    ide.workspace.pulse_clock = 1.05
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s86_settings_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.select_panel('explore')
    ide.toggle_settings()
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s87_settings_scrollable_overflow(root: Path) -> RenderContext:
    from dandy_ide.domain.settings import WorkspaceSettings

    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    rich_schema = {
        'appearance': {
            'type': 'object',
            'title': 'Appearance',
            'properties': {
                'theme': {
                    'type': 'string',
                    'enum': ['system', 'light', 'dark'],
                    'default': 'dark',
                    'title': 'Theme',
                },
                'ui_scale': {
                    'type': 'string',
                    'enum': ['auto', '1', '1.25', '1.5', '2'],
                    'default': 'auto',
                    'title': 'UI scale',
                },
                'sound': {'type': 'boolean', 'default': True, 'title': 'Sound feedback'},
                'animations': {'type': 'boolean', 'default': True, 'title': 'Animations'},
                'crt_effect': {'type': 'boolean', 'default': False, 'title': 'CRT effect'},
                'line_numbers': {'type': 'boolean', 'default': True, 'title': 'Line numbers'},
                'indent_guides': {'type': 'boolean', 'default': True, 'title': 'Indent guides'},
                'word_wrap': {'type': 'boolean', 'default': False, 'title': 'Word wrap'},
                'smooth_scroll': {'type': 'boolean', 'default': True, 'title': 'Smooth scrolling'},
                'cursor_style': {
                    'type': 'string',
                    'enum': ['bar', 'block', 'underline'],
                    'default': 'bar',
                    'title': 'Cursor style',
                },
                'tab_size': {
                    'type': 'string',
                    'enum': ['2', '4', '8'],
                    'default': '4',
                    'title': 'Tab size',
                },
                'minimap': {'type': 'boolean', 'default': False, 'title': 'Code minimap'},
                'breadcrumbs': {'type': 'boolean', 'default': True, 'title': 'Breadcrumbs'},
                'sticky_scroll': {'type': 'boolean', 'default': False, 'title': 'Sticky scroll'},
                'bracket_pairs': {'type': 'boolean', 'default': True, 'title': 'Bracket pairs'},
                'trim_whitespace': {'type': 'boolean', 'default': True, 'title': 'Trim whitespace'},
            },
        },
        'app_controls': {
            'type': 'object',
            'title': 'Controls',
            'properties': {
                'key_repeat': {'type': 'boolean', 'default': True, 'title': 'Key Repeat'},
                'key_repeat_speed': {
                    'type': 'string',
                    'enum': ['slow', 'normal', 'fast'],
                    'default': 'normal',
                    'title': 'Repeat Speed',
                },
            },
        },
        'editor': {
            'type': 'object',
            'title': 'Editor',
            'properties': {
                'format_on_save': {'type': 'boolean', 'default': True, 'title': 'Format on save'}
            },
        },
    }
    ide.workspace_service.settings = WorkspaceSettings(
        schema=rich_schema, detected_theme_mode='dark'
    )
    ide.select_panel('spec')
    ide.toggle_settings()
    ide.settings.scroll_by(92)
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s88_settings_compact_viewport(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.toggle_settings()
    ide.select_setting('app_controls')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s89_settings_typography(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.select_panel('explore')
    ide.toggle_settings()
    ide.select_setting('typography')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s90_settings_typography_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.settings.interface_font = 'System Sans'
    ide.settings.code_font = 'System Mono'
    ide.settings.interface_font_size = 14
    ide.settings.code_font_size = 15
    ide.select_panel('explore')
    ide.toggle_settings()
    ide.select_setting('typography')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s91_typography_custom_code_font(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.settings.interface_font = 'Iosevka Mono'
    ide.settings.interface_font_size = 13
    ide.settings.code_font = 'System Serif'
    ide.settings.code_font_size = 16
    ide.select_panel('explore')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s92_discover_full_thinking_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    chat = ide.create_discover_chat('Trace GPU Texture Upload')
    chat.add_user_message('Walk me through how the OpenGL presenter avoids RGB copies.')
    chat.running = True
    ide.select_discover_chat(chat.id)
    ide.select_panel('discover')
    ide.tick(1.0)
    ide.workspace.pulse_clock = 0.95
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _seed_git_tree_scenario(root: Path, *, theme_mode: str) -> RenderContext:
    from dandy_ide.domain.explorer import (
        CHANGE_SCOPE_STAGED,
        CHANGE_SCOPE_UNSTAGED,
        CHANGE_SCOPE_UNTRACKED,
        GitChangeItem,
    )

    ide = _make_ide(root, theme_mode=theme_mode)
    _seed_rich_workspace(ide, root)
    ide.select_panel('explore')
    for rel in (
        'dandy_ide',
        'dandy_ide/domain',
        'dandy_ide/domain/icons',
        'dandy_ide/infrastructure',
        'dandy_ide/presentation',
    ):
        target = root / rel
        if target.exists():
            ide.explorer.explorer.expanded.add(str(target))
    ide.explorer.explorer.git_changes.set_changes(
        (
            GitChangeItem(
                path='dandy_ide/domain/icons/style.py',
                status_code='?',
                scope=CHANGE_SCOPE_UNTRACKED,
            ),
            GitChangeItem(
                path='dandy_ide/domain/icons/manifest.py',
                status_code='A',
                scope=CHANGE_SCOPE_STAGED,
            ),
            GitChangeItem(
                path='dandy_ide/infrastructure/fonts.py',
                status_code='M',
                scope=CHANGE_SCOPE_UNSTAGED,
            ),
            GitChangeItem(
                path='dandy_ide/presentation/workspace_app.py',
                status_code='D',
                scope=CHANGE_SCOPE_UNSTAGED,
            ),
            GitChangeItem(path='AGENTS.md', status_code='M', scope=CHANGE_SCOPE_UNSTAGED),
        ),
        is_git_repo=True,
    )
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s93_explore_tree_git_colors_dark(root: Path) -> RenderContext:
    return _seed_git_tree_scenario(root, theme_mode='dark')


def _s94_explore_tree_git_colors_light(root: Path) -> RenderContext:
    return _seed_git_tree_scenario(root, theme_mode='light')


def _s95_explore_compact_changes_footer_hover(root: Path) -> RenderContext:
    from dandy_ide.domain.explorer import CHANGE_SCOPE_UNSTAGED, GitChangeItem

    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    _seed_recent_files(ide, root)
    changes = tuple(
        GitChangeItem(
            path=f'dandy_ide/module_{index:03d}.py', status_code='M', scope=CHANGE_SCOPE_UNSTAGED
        )
        for index in range(130)
    )
    ide.explorer.explorer.git_changes.set_changes(changes, is_git_repo=True)
    ide.select_panel('spec')
    ide.tick(1.0)
    rects = layout((1440, 900), ide)
    footer_rect = rects['widgets']['explore'].get('compact_changes_footer')
    hover_pos = footer_rect.center if footer_rect is not None else None
    return RenderContext(ide=ide, mouse_pos=hover_pos)


def _s96_project_dropdown_dark(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    ide.toggle_project_dropdown()
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s97_project_dropdown_confirm_dark(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    ide.toggle_project_dropdown()
    ide.arm_workspace_reset()
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s98_project_dropdown_confirm_light_compact(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.toggle_project_dropdown()
    ide.arm_workspace_reset()
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s99_discover_chat_populated(root: Path) -> RenderContext:
    ide = _make_ide(root)
    chat = ide.create_discover_chat('Renderer deep dive')
    chat.add_user_message('Explain how the Discover panel renders markdown, with an example.')
    chat.add_assistant_message(
        '## Parsing pipeline\n\n'
        'Every message body is parsed once into immutable blocks by '
        '`parse_markdown` in the **domain** layer, then measured and drawn by the '
        'workspace renderer. Inline tokens like `code`, **bold**, and *italic* '
        'survive the split into runs.\n\n'
        '```python\n'
        'blocks = parse_markdown(message.content)\n'
        'for block in blocks:\n'
        '    measured = measure_markdown(painter, blocks, width)\n'
        '    draw_markdown(painter, measured, x, y, width, clip)\n'
        '```\n\n'
        'Streaming replies re-parse only the growing tail message because the '
        'content-identity hash changes while older messages stay cached.',
        mark_unread=False,
    )
    chat.add_user_message('What about lists and quotes?')
    chat.add_assistant_message(
        '### Supported blocks\n\n'
        '- Headings wrap with their own font tiers\n'
        '- Fenced code blocks tokenize per language\n'
        '  - Nested bullets indent one step\n'
        '- Blockquotes render behind a vertical bar\n\n'
        '> Layout measurement is cached per chat, so steady-state frames never '
        're-measure unchanged history.\n\n'
        'Paragraph text after the quote keeps flowing normally underneath it.',
        mark_unread=False,
    )
    chat.add_user_message('Any limits?')
    chat.add_assistant_message(
        'The renderer clamps bubble width to 86% of the message area and reserves '
        'a scrollbar gutter, so wide tables and long monospace lines wrap or clip '
        'inside the bubble instead of overflowing the panel.',
        mark_unread=False,
    )
    ide.select_discover_chat(chat.id)
    ide.select_panel('discover')
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


class _ScriptedStatusWorker:
    def __init__(self, poll_batches: list[list[GitStatusResult]]) -> None:
        self._poll_batches = poll_batches
        self._triggered = False

    @property
    def pending(self) -> bool:
        return self._triggered

    def trigger(self, root: str | Path) -> None:
        self._triggered = True

    def collect(self) -> list[GitStatusResult]:
        if not self._triggered:
            return []
        self._triggered = False
        batch = self._poll_batches.pop(0) if self._poll_batches else []
        return sorted(batch, key=lambda result: result.sequence)


def _s100_changes_mode_async(root: Path) -> RenderContext:
    from dandy_ide.domain.explorer import (
        GitChangeItem,
        GitStatusResult,
        attach_modified_times,
        parse_porcelain_status,
    )

    def items_for(porcelain: str) -> tuple[GitChangeItem, ...]:
        return attach_modified_times(root, parse_porcelain_status(porcelain))

    baseline = _SAMPLE_PORCELAIN
    midflight = f'{baseline}\n M dandy_ide/infrastructure/visual_matrix.py'
    fresh = f'{midflight}\n?? notes/async_delivery.md'
    stale = '\n'.join(baseline.splitlines()[:5])

    worker = _ScriptedStatusWorker(
        [
            [
                GitStatusResult(
                    sequence=1, timestamp=1.0, changes=items_for(midflight), root=str(root)
                )
            ],
            [GitStatusResult(sequence=3, timestamp=2.0, changes=items_for(fresh), root=str(root))],
            [GitStatusResult(sequence=2, timestamp=3.0, changes=items_for(stale), root=str(root))],
        ]
    )

    ide = _make_ide(root, status_worker=worker)
    _seed_rich_workspace(ide, root)
    _attach_seeded_git(ide)
    ide.select_panel('explore')
    ide.explorer_set_mode('changes')
    ide.explorer.explorer.focus_area = 'tree'
    ide.tick(1.0)

    ide.trigger_git_refresh()
    ide.poll()
    assert len(ide.explorer.explorer.git_changes.items) == 7, (
        'first background-worker result did not arrive through IdeService.poll'
    )

    ide.trigger_git_refresh()
    ide.poll()

    ide.trigger_git_refresh()
    ide.poll()

    paths = [change_item.path for change_item in ide.explorer.explorer.git_changes.items]
    assert len(paths) == 8, f'fresh worker result missing from changes list: {paths}'
    assert 'notes/async_delivery.md' in paths, (
        f'stale worker result overwrote a newer change list: {paths}'
    )
    assert 'notes/release_checklist.md' in paths, (
        f'stale worker result overwrote a newer change list: {paths}'
    )

    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s101_plan_tasks_focused_output(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    plan = ide.planning.library.selected_plan
    if plan is not None and plan.active_tasks:
        first_task = plan.active_tasks[0]
        first_task.output = (
            'Synthesized acoustic transient envelope (attack=2.2ms, decay=18ms) and '
            'verified 0 clipping across 12 feedback events.'
        )
        ide.select_task(first_task.id)
    ide.set_spec_focus_area('detail')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s102_plan_steering_notes_queued(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.steer_plan('Keep secondary header buttons neutral ghost style')
    ide.steer_plan('Prefer ui/warning SVG over ASCII [!]')
    ide.workspace.spec_steering_open = True
    ide.tick(1.0)
    return RenderContext(
        ide=ide, active_field='spec_steer', buffer='Also verify light mode contrast', cursor=31
    )


def _s103_spec_detail_focused_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.select_panel('spec')
    ide.set_spec_focus_area('detail')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s104_deviation_inspector_slide_transition(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    task = ide.planning.library.selected_task
    assert task is not None
    first_dev = ide.record_deviation(
        'Adjusted hover padding on sidebar rows from 6px to 8px for visual parity.', task_id=task.id
    )
    ide.record_deviation(
        'Skipped legacy compatibility shim after verifying zero call sites remained.',
        task_id=task.id,
    )
    ide.inspect_deviation(first_dev.id)
    ide.tick(1.0)
    ide.acknowledge_inspected_deviation(advance=True)
    ide.tick(0.06)
    return RenderContext(ide=ide)


def _s105_spec_new_mode_toggle_dark(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    ide.select_panel('spec')
    ide.set_spec_create_mode('quick')
    ide.tick(1.0)
    return RenderContext(
        ide=ide,
        creating_spec=True,
        active_field='spec_end_state',
        buffer='Fix the label typo in the compact Explore changes footer.',
        cursor=57,
    )


def _s106_spec_quick_approved_dark(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    quick = ide.create_spec(
        'Remove the redundant "You" label from the top of Discover chat bubbles.',
        name='Trim Discover Bubble Labels',
        mode='quick',
    )
    quick.classification_reason = 'Single-file styling tweak with clear outcome.'
    quick.plans[0].approval_countdown = 3.6
    ide.select_panel('spec')
    ide.tick(0.2)
    return RenderContext(ide=ide)


def _s107_spec_quick_approved_light_compact(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    quick = ide.create_spec(
        'Remove the redundant "You" label from the top of Discover chat bubbles.',
        name='Trim Discover Bubble Labels',
        mode='quick',
    )
    quick.classification_reason = 'Single-file styling tweak with clear outcome.'
    quick.plans[0].approval_countdown = 3.6
    ide.select_panel('spec')
    ide.tick(0.2)
    return RenderContext(ide=ide)


def _s108_spec_classifying_dark(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_rich_workspace(ide, root)
    spec = ide.create_spec(
        'Add a subtle hover state to the compact Explore changes footer.',
        name='Hover State for Changes Footer',
        mode='full',
    )
    spec.zero_state_working = False
    spec.classifying = True
    ide.select_panel('spec')
    ide.tick(0.35)
    return RenderContext(ide=ide)


def _seed_full_git_state(ide: IdeService) -> None:
    from dandy_ide.domain.explorer.git.models import GitAheadBehind, GitBranch, GitCommit

    _attach_seeded_git(ide)
    changes = ide.explorer.explorer.git_changes
    changes.ahead_behind = GitAheadBehind(ahead=2, behind=1, has_upstream=True)
    changes.branches = (
        GitBranch('main', is_current=True, upstream='origin/main', ahead=2, behind=1),
        GitBranch('spec/full-git-integration', upstream='origin/spec/full-git-integration'),
        GitBranch('feat/quick-specs'),
        GitBranch('fix/panel-scroll'),
    )
    changes.set_commits(
        (
            GitCommit(
                'a1b2c3d4e5f6',
                'a1b2c3d',
                'feat: add git commit box and hunk staging',
                'Nathan',
                '4m ago',
                unpushed=True,
            ),
            GitCommit(
                'b2c3d4e5f6a1',
                'b2c3d4e',
                'feat: add top bar branch and sync dropdown',
                'Nathan',
                '22m ago',
                unpushed=True,
            ),
            GitCommit(
                'c3d4e5f6a1b2',
                'c3d4e5f',
                'feat: auto-detect quick specs with classification bot',
                'Nathan',
                '2h ago',
                unpushed=False,
            ),
            GitCommit(
                'd4e5f6a1b2c3',
                'd4e5f6a',
                'refactor: align spec and plan section spacing',
                'Nathan',
                '1d ago',
                unpushed=False,
            ),
        )
    )


def _s109_git_branch_dropdown_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    _seed_full_git_state(ide)
    ide.select_panel('explore')
    ide.workspace.branch_dropdown_open = True
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s110_git_branch_stash_confirm_light_compact(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    _seed_full_git_state(ide)
    ide.select_panel('explore')
    ide.workspace.branch_dropdown_open = True
    ide.explorer.explorer.git_changes.pending_stash_switch_branch = 'feat/quick-specs'
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s111_explore_changes_commit_box_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    _seed_full_git_state(ide)
    ide.select_panel('explore')
    ide.explorer_set_mode('changes')
    ide.explorer.explorer.git_changes.commit_message = 'feat: wire full git workflow'
    ide.explorer.explorer.focus_area = 'viewer'
    ide.tick(1.0)
    return RenderContext(
        ide=ide, active_field='git_commit_message', buffer='feat: wire full git workflow', cursor=28
    )


def _s112_explore_changes_discard_confirm_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    _seed_full_git_state(ide)
    ide.select_panel('explore')
    ide.explorer_set_mode('changes')
    selected = ide.explorer.explorer.git_changes.selected_item()
    if selected is not None:
        ide.explorer.explorer.git_changes.pending_discard_key = selected.key
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s113_explore_git_history_dark(root: Path) -> RenderContext:
    from dandy_ide.domain.explorer.git.changes import EXPLORE_MODE_HISTORY

    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    _seed_full_git_state(ide)
    ide.select_panel('explore')
    ide.explorer_set_mode('changes')
    changes = ide.explorer.explorer.git_changes
    commit_diff = changes.active_diff
    ide.explorer.explorer.mode = EXPLORE_MODE_HISTORY
    changes.active_commit_diff = commit_diff
    changes.active_commit_header = 'commit a1b2c3d4e5f6\nAuthor: Nathan'
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s114_palette_category_filtered_scrolled(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.open_command_palette()
    ide.palette_set_category(PaletteCategory.COMMAND)
    for _ in range(11):
        ide.palette_move(1, visible_rows=10)
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s115_palette_compact_viewport(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.select_panel('spec')
    ide.open_command_palette()
    ide.palette_set_category(PaletteCategory.FILE)
    ide.palette_move(4, visible_rows=8)
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s116_side_panel_footers_active_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    chat = ide.create_discover_chat('Explore layout metrics')
    chat.running = True
    spec = ide.planning.library.selected_spec
    assert spec is not None
    spec.validating_criteria = True
    plan = spec.selected_plan
    assert plan is not None
    plan.status = WorkStatus.IN_PROGRESS
    ide.select_panel('explore')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s117_side_panel_footers_light_compact(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    chat = ide.create_discover_chat('Review git workflow')
    chat.has_new_output = True
    spec = ide.planning.library.selected_spec
    assert spec is not None
    if len(spec.criteria) >= 2:
        spec.completed_criteria = list(spec.criteria[:2])
    ide.select_panel('explore')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s118_side_panel_footers_aligned_strip_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    _seed_full_git_state(ide)
    ide.create_discover_chat('Investigate theme roles')
    ide.create_discover_chat('Plan release checklist')
    spec = ide.planning.library.selected_spec
    assert spec is not None
    if spec.criteria:
        spec.completed_criteria = [spec.criteria[0]]
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s119_agent_console_halted_resume_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    spec = ide.planning.library.selected_spec
    assert spec is not None
    plan = spec.selected_plan
    assert plan is not None
    ide.run_plan(plan.id)
    ide.halt_agent()
    ide.toggle_agent_console(open_state=True)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s120_agent_console_halted_resume_light_compact(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    spec = ide.planning.library.selected_spec
    assert spec is not None
    plan = spec.selected_plan
    assert plan is not None
    ide.run_plan(plan.id)
    ide.halt_agent()
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s121_spec_new_form_friendly_light_compact(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(ide=ide, active_field='spec_end_state', buffer='', creating_spec=True)


def _seed_spec_with_questions(ide: IdeService) -> None:
    spec = ide.create_spec(
        'Support offline-first workspace sync with automatic conflict resolution across devices.',
        name='Offline Workspace Sync',
        mode='full',
    )
    spec.complete_zero_state(
        [
            'Workspace state is persisted in .dandy/ide/workspace.json via JsonStateRepository.',
            'Specifications, plans, tasks, and Discover chats are serialized per project root.',
            'Settings and themes live in separate JSON files under ~/.config/dandy/ide/.',
        ]
    )
    spec.add_criterion('Edits survive offline restarts without data loss')
    q1 = spec.add_question(
        'How should concurrent edits to the same Spec End State be resolved?',
        context=(
            'JsonStateRepository currently writes full workspace.json snapshots on every save, '
            'so two devices editing the same spec offline will produce diverging snapshots.'
        ),
        options=(
            'Three-way merge per spec/plan entity with conflict prompt',
            'Last-write-wins by UTC timestamp with backup copy',
            'Keep both versions as separate specs for manual review',
        ),
    )
    q1.answer_with('Three-way merge per spec/plan entity with conflict prompt')
    spec.add_question(
        'Should Discover chat history sync alongside Specs and Plans?',
        context=(
            'Discover chats can grow up to 20 active threads with markdown payloads; syncing them '
            'increases payload size but keeps research context available on every machine.'
        ),
        options=(
            'Sync active Discover chats (exclude archived threads)',
            'Sync Specs and Plans only — keep Discover chats local',
            'Sync everything including archived chats',
        ),
    )
    spec.add_question(
        'What transport should trigger background sync when connectivity returns?',
        context=(
            'ConnectionMonitor already probes LLM reachability every 5 seconds on a calm timer.'
        ),
        options=(
            'Git-backed branch sync via existing GitActionWorker',
            'Dedicated HTTP sync endpoint configured in settings',
        ),
    )
    spec.status = WorkStatus.ATTENTION


def _s122_spec_questions_banner_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_spec_with_questions(ide)
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s123_question_inspector_unanswered_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_spec_with_questions(ide)
    ide.select_panel('spec')
    ide.inspect_spec_question()
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide, active_field='question_answer', buffer='', cursor=0)


def _s124_question_inspector_answered_light_compact(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_spec_with_questions(ide)
    spec = ide.planning.library.selected_spec
    assert spec is not None
    ide.select_panel('spec')
    ide.inspect_spec_question(question_id=spec.questions[0].id)
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide, active_field='question_answer', buffer='', cursor=0)


def _seed_theme_showcase(root: Path, *, theme_mode: str) -> RenderContext:
    ide = _make_ide(root, theme_mode=theme_mode)
    _seed_rich_workspace(ide, root)
    _seed_full_git_state(ide)
    ide.select_panel('explore')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s125_theme_cyan_light(root: Path) -> RenderContext:
    return _seed_theme_showcase(root, theme_mode='cyan_light')


def _s126_theme_one_dark(root: Path) -> RenderContext:
    return _seed_theme_showcase(root, theme_mode='one_dark')


def _s127_theme_rose_pine(root: Path) -> RenderContext:
    return _seed_theme_showcase(root, theme_mode='rose_pine')


def _s128_explore_find_and_selection_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.select_panel('explore')
    ide.explorer_open_find()
    ide.explorer_set_find_query('def')
    ide.explorer.explorer.select_viewer_line(4, extend=False)
    ide.explorer.explorer.select_viewer_line(7, extend=True)
    ide.explorer.explorer.reloaded_notice_remaining = 2.0
    ide.tick(1.0)
    return RenderContext(ide=ide, active_field='explore_find', buffer='def', cursor=3)


def _s129_repo_search_modal_dark(root: Path) -> RenderContext:
    from dandy_ide.domain.explorer import RepoSearchMatch

    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.open_repo_search()
    ide.explorer.explorer.repo_search.set_results(
        'WorkspaceRenderer',
        (
            RepoSearchMatch(
                path=str(root / 'dandy_ide' / 'infrastructure' / 'workspace_renderer' / 'frame.py'),
                relative_path='dandy_ide/infrastructure/workspace_renderer/frame.py',
                line_number=48,
                column=7,
                line_text='class WorkspaceRenderer:',
                match_length=17,
            ),
            RepoSearchMatch(
                path=str(root / 'dandy_ide' / 'presentation' / 'workspace_app.py'),
                relative_path='dandy_ide/presentation/workspace_app.py',
                line_number=157,
                column=25,
                line_text='        self.renderer = WorkspaceRenderer(self.screen, message_blocks=BlockCache())',
                match_length=17,
            ),
            RepoSearchMatch(
                path=str(root / 'dandy_ide' / 'infrastructure' / 'screenshot.py'),
                relative_path='dandy_ide/infrastructure/screenshot.py',
                line_number=24,
                column=16,
                line_text='    renderer = WorkspaceRenderer(surface)',
                match_length=17,
            ),
        ),
        files_searched=42,
        truncated=False,
    )
    ide.explorer.explorer.repo_search.select_index(1)
    ide.tick(1.0)
    return RenderContext(
        ide=ide, active_field='repo_search_query', buffer='WorkspaceRenderer', cursor=17
    )


def _s130_explore_goto_line_light_compact(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.select_panel('explore')
    ide.explorer_open_goto_line()
    ide.explorer.explorer.goto_line.query = '42'
    ide.tick(1.0)
    return RenderContext(ide=ide, active_field='explore_goto_line', buffer='42', cursor=2)


def _s131_plan_checkpoint_rollback_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    spec = ide.planning.library.selected_spec
    plan = ide.planning.library.selected_plan
    if spec is not None and plan is not None:
        plan.checkpoint_sha = 'a1b2c3d4e5f60718293a4b5c'
        ide.arm_spec_rollback(spec.id)
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s132_project_switcher_dropdown_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide._recent_projects = (
        str(root),
        str(root.parent / 'dandy'),
        str(root.parent / 'pygame-experiments'),
        str(root.parent / 'mcp-toolbox'),
    )
    ide.toggle_project_dropdown()
    ide.tick(1.0)
    return RenderContext(ide=ide, active_field='project_open_path', buffer='~/projects/', cursor=11)


def _s133_connection_setup_form_light_compact(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.toggle_connection_dropdown()
    ide.workspace.connection_editing = True
    ide.workspace.llm_draft_host = 'https://api.openai.com'
    ide.workspace.llm_draft_api_key = 'sk-proj-secret-9876'
    ide.workspace.llm_draft_default_model = 'gpt-4o-mini'
    ide.workspace.llm_draft_thinking_model = 'o3-mini'
    ide.tick(1.0)
    return RenderContext(ide=ide, active_field='llm_default_model', buffer='gpt-4o-mini', cursor=11)


def _seed_hidden_and_gitignored(root: Path, *, theme_mode: str) -> RenderContext:
    ide = _make_ide(root, theme_mode=theme_mode)
    _seed_rich_workspace(ide, root)
    ide.select_panel('explore')
    ide.explorer.explorer.scroll_tree(-1000)
    ide.explorer.explorer.expanded.clear()
    if ide.explorer.explorer.root is not None:
        ide.explorer.explorer.expanded.add(ide.explorer.explorer.root.path)
        dandy_dir = str(root / '.dandy')
        if (root / '.dandy').is_dir():
            ide.explorer.explorer.expanded.add(dandy_dir)
    ide.explorer.explorer.git_changes.set_ignored_paths(
        (
            '.dandy/',
            '.crush/',
            '.pytest_cache/',
            '.venv/',
            'build/',
            'dist/',
            'screenshots/',
            'development.env',
            'dandy_ide.egg-info/',
        )
    )
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s134_explore_hidden_and_gitignored_dark(root: Path) -> RenderContext:
    return _seed_hidden_and_gitignored(root, theme_mode='dark')


def _s135_explore_hidden_and_gitignored_light(root: Path) -> RenderContext:
    return _seed_hidden_and_gitignored(root, theme_mode='light')


def _s136_discover_clickable_file_line_links_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.select_panel('discover')
    chat = ide.discover.library.create_chat('Clickable File Line References')
    chat.add_user_message('Where is the file tree built and where are audio voices synthesized?')
    chat.add_assistant_message(
        'The file tree walker lives in `dandy_ide/infrastructure/file_tree.py:28-49` '
        'and audio voices are synthesized in dandy_ide/infrastructure/sound.py:27-38.\n\n'
        'You can also check [explore.py:150](dandy_ide/infrastructure/workspace_renderer/explore.py#L150-L165) '
        'for tree rendering.'
    )
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _seed_plan_attention_deviations(ide: IdeService) -> None:
    spec = ide.create_spec(
        'Streamline workspace persistence with atomic writes and schema validation.',
        name='Atomic Workspace Persistence',
    )
    ide.add_criterion('State writes use temp-file rename atomically', spec.id)
    ide.add_criterion('Corrupt backups recover without data loss', spec.id)
    spec.complete_zero_state(
        ['JsonStateRepository writes workspace.json directly', 'No backup rotation exists yet']
    )
    plan = ide.create_plan(
        'Atomic Write Pipeline',
        'Write workspace state via fsynced temp files with automatic fallback backup.',
        spec.id,
    )
    t1 = ide.create_task('Write state to sibling temp file and os.replace', plan.id)
    t2 = ide.create_task('Keep rolling .bak snapshot before replacement', plan.id)
    t1.status = WorkStatus.COMPLETE
    t2.status = WorkStatus.COMPLETE
    t1.record_deviation('Skipped fsync on Windows dummy volumes where os.fsync raises OSError')
    t2.record_deviation(
        'Stored backup under .dandy/ide/workspace.json.bak instead of system temp dir'
    )
    plan.status = WorkStatus.ATTENTION
    spec.status = WorkStatus.ATTENTION


def _s137_plan_attention_deviations_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_plan_attention_deviations(ide)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s138_plan_attention_deviations_light_compact(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_plan_attention_deviations(ide)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s139_discover_chat_focus_border_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.select_panel('discover')
    chat = ide.discover.library.create_chat('Renderer Architecture Review')
    chat.add_user_message('How are focused headers rendered across the four panels?')
    chat.add_assistant_message(
        'All four panels share `draw_detail_header` using `theme.accent` for the focused rail.'
    )
    ide.discover.set_focus_area('chat')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s140_question_inspector_slide_transition(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_spec_with_questions(ide)
    ide.select_panel('spec')
    ide.inspect_spec_question()
    ide.tick(1.0)
    context = ide.inspected_question_context()
    assert context is not None
    _spec, current_question, _pos, _total = context
    ide.answer_spec_question(current_question.id, current_question.options[0], advance=True)
    ide.tick(0.06)
    return RenderContext(ide=ide)


def _s141_typography_inter_jetbrains_mono_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.settings.interface_font = 'Inter'
    ide.settings.code_font = 'JetBrains Mono'
    ide.settings.interface_font_size = 13
    ide.settings.code_font_size = 13
    ide.select_panel('explore')
    ide.explorer_open_file(str(root / 'dandy_ide' / 'infrastructure' / 'sound.py'))
    ide.toggle_settings()
    ide.select_setting('typography')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s142_typography_ibm_plex_pairing_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.settings.interface_font = 'IBM Plex Sans'
    ide.settings.code_font = 'IBM Plex Mono'
    ide.settings.interface_font_size = 13
    ide.settings.code_font_size = 14
    ide.select_panel('discover')
    chat = ide.discover.library.create_chat('Typography Pairing Showcase')
    chat.add_user_message('Compare IBM Plex Sans chat prose with IBM Plex Mono code blocks.')
    chat.add_assistant_message(
        '### Crisp Pairing\n\n'
        '- **Interface & chat prose** use *IBM Plex Sans* for clean hierarchy.\n'
        '- **Code blocks** use `IBM Plex Mono` as the configured Code Font.\n\n'
        '```python\ndef render_glyphs(family: str) -> int:\n    return len(family)\n```'
    )
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s143_settings_performance_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark', refresh_rate=144)
    _seed_rich_workspace(ide, root)
    ide.toggle_settings()
    ide.select_setting('performance')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s144_settings_performance_light_compact(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light', refresh_rate=144)
    _seed_rich_workspace(ide, root)
    ide.settings.frame_rate_choice = 'unlimited'
    ide.toggle_settings()
    ide.select_setting('performance')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s145_plan_pit_crew_active_dark(root: Path) -> RenderContext:
    from dandy_ide.domain.planning import TaskBrief

    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    plan = ide.planning.library.selected_plan
    assert plan is not None
    tasks = plan.active_tasks
    if len(tasks) >= 3:
        tasks[0].status = WorkStatus.COMPLETE
        tasks[1].status = WorkStatus.IN_PROGRESS
        tasks[2].status = WorkStatus.APPROVED
        tasks[2].brief = TaskBrief(
            summary='- Update palette highlight in palette.py',
            file_stamps=(),
            suggested_tests=('tests/domain/test_palette.py',),
        )
    extra = plan.add_task('Verify visual contrast across Dark and Light themes')
    extra.status = WorkStatus.APPROVED
    extra.scouting = True
    plan.status = WorkStatus.IN_PROGRESS
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s146_plan_sentinel_verifying_light_compact(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    plan = ide.planning.library.selected_plan
    assert plan is not None
    for task in plan.active_tasks:
        task.status = WorkStatus.COMPLETE
    plan.status = WorkStatus.IN_PROGRESS
    plan.verifying = True
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s147_spec_quick_discovery_context_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    chat = ide.discover.library.create_chat('Diagnose console font regression')
    chat.add_user_message('Why did the agent console switch off the monospace font?')
    chat.add_assistant_message(
        'Found it in `console.py` — `_draw_body` was passing `small=True` instead of `font=painter.code_font`.'
    )
    spec = ide.planning.create_spec(
        'Render Agent Console timestamps, sources, and output messages in the configured Code Font.',
        str(root),
        name='Agent Console Code Font',
        mode='quick',
        context=(
            'Root cause: workspace_renderer/console.py passed small=True instead of painter.code_font.\n'
            'Agreed fix:\n'
            '- Update _draw_body (lines 400-435) and collapsed live summary to use font=painter.code_font.\n'
            '- Keep header chrome, filter pills, and badge text in Interface font.\n'
            '- Scale row height in layout_console.py with code_font_size + 9.'
        ),
        source_chat_id=chat.id,
        initial_brief=TaskBrief(
            summary='Pre-mapped files from Discover chat: console.py, layout_console.py',
            file_stamps=(),
            suggested_tests=('tests/infrastructure/test_workspace_renderer.py',),
        ),
    )
    ide.select_spec(spec.id)
    ide.select_panel('spec')
    ide.set_spec_focus_area('detail')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s148_spec_full_discovery_context_light_compact(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    chat = ide.discover.library.create_chat('Design per-monitor DPI scaling')
    chat.add_user_message('How should Auto UI scale update when dragging across monitors?')
    chat.add_assistant_message(
        'Match window center against kscreen-doctor outputs on WINDOWDISPLAYCHANGED and debounced WINDOWMOVED.'
    )
    spec = ide.planning.create_spec(
        'Update Auto UI scale and refresh rate live when moving the window between monitors.',
        str(root),
        name='Per-Monitor Auto UI Scale',
        mode='full',
        context=(
            'Agreed design from Discover:\n'
            '- Query kscreen-doctor -j in display_scale.py; match window center or display_index.\n'
            '- Debounce WINDOWMOVED by 180ms so dragging stays smooth; handle WINDOWDISPLAYCHANGED immediately.\n'
            '- Clamp resized window cleanly inside target monitor bounds via scale.py.'
        ),
        source_chat_id=chat.id,
        initial_zero_state=[
            'display_scale.py caches detect_scale_factor once at startup via xrdb Xft.dpi.',
            'WorkspaceApp does not listen to WINDOWDISPLAYCHANGED or WINDOWMOVED.',
        ],
    )
    ide.add_criterion(
        'Moving between 1.75x and 1.25x monitors updates ui_scale automatically', spec.id
    )
    ide.add_criterion('Ctrl+= / Ctrl+- / Ctrl+0 step scale and reset to Auto', spec.id)
    ide.select_spec(spec.id)
    ide.select_panel('spec')
    ide.set_spec_focus_area('detail')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s149_spec_validating_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    spec = ide.planning.library.selected_spec
    assert spec is not None
    spec.mark_criterion_complete(0, True)
    spec.validating_criteria = True
    spec.status = WorkStatus.IN_PROGRESS
    ide.select_panel('spec')
    ide.set_spec_focus_area('detail')
    ide.tick(1.0)
    ide.workspace.pulse_clock = 1.1
    return RenderContext(ide=ide)


def _seed_spec_priority_queue(root: Path, *, theme_mode: str = 'dark') -> IdeService:
    ide = _make_ide(root, theme_mode=theme_mode)
    done_old = ide.create_spec(
        'Streamline top bar height and focused panel outlines.',
        name='Top Bar & Focus Outlines',
        mode='full',
    )
    done_old.complete_zero_state(['Top bar rendered at 24px'])
    ide.add_criterion('Focused panels draw clean 1px outlines', done_old.id)
    done_old.mark_criterion_complete(0, True)
    ide.set_spec_status(WorkStatus.COMPLETE, done_old.id)

    done_recent = ide.create_spec(
        'Pass Discover chat synthesis and backlink into generated specs.',
        name='Discover to Spec Handoff',
        mode='full',
    )
    done_recent.complete_zero_state(['Discover creates specs via workspace tools'])
    ide.add_criterion('Discovery Context renders above Zero State', done_recent.id)
    done_recent.mark_criterion_complete(0, True)
    ide.set_spec_status(WorkStatus.COMPLETE, done_recent.id)

    open_low = ide.create_spec(
        'Add keyboard shortcut hints for multi-monitor display scaling.',
        name='Per-Monitor DPI Polish',
        mode='full',
    )
    open_low.complete_zero_state(['display_scale tracks active monitor'])
    ide.add_criterion('Ctrl+= / Ctrl+- step scale cleanly', open_low.id)

    open_mid = ide.create_spec(
        'Insert new specs at top of queue, add Ctrl+Up/Down priority reordering, and settle completed specs below a divider.',
        name='Spec Priority Queue',
        mode='full',
    )
    open_mid.complete_zero_state(
        [
            'SpecificationLibrary stores active specs in a list.',
            'Plan and Task lists already support Ctrl+Up/Down reordering.',
        ]
    )
    ide.add_criterion('New specs appear at the top of the Spec list', open_mid.id)
    ide.add_criterion('Ctrl+Up/Down and hover arrows reorder active specs', open_mid.id)
    ide.add_criterion('Completed specs render cleanly beneath a COMPLETED divider', open_mid.id)
    open_mid.status = WorkStatus.IN_PROGRESS

    open_top = ide.create_spec(
        'Support quick one-click branch comparison inside Git History.',
        name='Branch Compare View',
        mode='full',
    )
    open_top.complete_zero_state(['Git History lists recent commits'])
    ide.add_criterion('Select any two commits to inspect combined diff', open_top.id)

    ide.select_spec(open_mid.id)
    return ide


def _s150_spec_priority_and_completed_divider_dark(root: Path) -> RenderContext:
    ide = _seed_spec_priority_queue(root, theme_mode='dark')
    ide.select_panel('spec')
    ide.set_spec_focus_area('list')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s151_spec_completed_divider_light_compact(root: Path) -> RenderContext:
    ide = _seed_spec_priority_queue(root, theme_mode='light')
    selected = ide.planning.library.selected_spec
    assert selected is not None
    plan = ide.create_plan(
        'Queue & Divider',
        'Reorder open specs and separate completed specs cleanly.',
        spec_id=selected.id,
    )
    ide.create_task('Insert new specs at index 0', plan.id)
    ide.create_task('Add COMPLETED divider in INFO and FULL views', plan.id)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s152_spec_revalidate_criteria_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    spec = ide.create_spec(
        'Complete follow-up validation and mark all acceptance criteria verified.',
        name='Criteria Re-Validation',
        mode='full',
    )
    spec.complete_zero_state(
        [
            'Initial Plan and Follow-Up Plan both completed all tasks.',
            'Two remaining criteria need a final validation pass.',
        ]
    )
    ide.add_criterion('Core endpoint handles edge cases cleanly', spec.id)
    ide.add_criterion('Follow-up migration preserves existing records', spec.id)
    ide.add_criterion('Integration tests cover rollback and retry', spec.id)
    spec.mark_criterion_complete(0, True)

    p1 = ide.create_plan('Initial Plan', 'Ship core endpoint', spec_id=spec.id)
    t1 = ide.create_task('Implement endpoint', plan_id=p1.id)
    t1.status = WorkStatus.COMPLETE
    p1.status = WorkStatus.COMPLETE

    p2 = ide.create_plan('Follow-Up Plan', 'Finish migration & tests', spec_id=spec.id)
    t2 = ide.create_task('Add migration & integration tests', plan_id=p2.id)
    t2.status = WorkStatus.COMPLETE
    p2.status = WorkStatus.COMPLETE

    spec.status = WorkStatus.ATTENTION
    ide.select_spec(spec.id)
    ide.select_panel('spec')
    ide.set_spec_focus_area('detail')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _seed_plan_wrapped_tasks(root: Path, *, theme_mode: str = 'dark') -> RenderContext:
    ide = _make_ide(root, theme_mode=theme_mode)
    spec = ide.create_spec(
        'Display full wrapped task instructions directly in the Plan task list with aligned badges.',
        name='Full Wrapped Task Rows',
        mode='full',
    )
    spec.complete_zero_state(
        ['Plan detail pane lists tasks with status pills and optional scouting tags.']
    )
    ide.add_criterion(
        'Long task instructions wrap completely in the list without clipping', spec.id
    )
    ide.add_criterion('No truncated bottom preview box appears when selecting a task', spec.id)

    plan = ide.create_plan(
        'Wrapped Task List',
        'Render complete multi-line task instructions directly in the list alongside status pills and crew badges.',
        spec_id=spec.id,
    )
    t1 = ide.create_task('Short single-line sanity check task.', plan_id=plan.id)
    t1.status = WorkStatus.COMPLETE
    t1.output = 'Completed verification pass across layout and rendering.'

    t2 = ide.create_task(
        'Write workspace state to a sibling temp file, fsync the descriptor before atomically replacing workspace.json, and keep a rolling .bak snapshot for recovery on abrupt power loss.',
        plan_id=plan.id,
    )
    t2.status = WorkStatus.IN_PROGRESS
    t2.output = 'Updated persistence adapter and added atomic write tests.'

    t3 = ide.create_task(
        'Audit all Plan panel scroll, click-to-select, and keyboard navigation paths across Dark, Light, and compact 1024x640 viewports so multi-line wrapped rows clip smoothly at the viewport edge.',
        plan_id=plan.id,
    )
    t3.scouting = True

    t4 = ide.create_task(
        'Add targeted unit tests asserting that long task rows grow vertically to fit all wrapped lines, never spawn task_output_box, and preserve pixel-accurate scrollbar geometry.',
        plan_id=plan.id,
    )
    t4.brief = 'Scouted layout_plan.py and plan.py'

    ide.select_spec(spec.id)
    ide.select_plan(plan.id, spec_id=spec.id)
    ide.select_task(t2.id)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.set_spec_focus_area('detail')
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s153_plan_wrapped_tasks_dark(root: Path) -> RenderContext:
    return _seed_plan_wrapped_tasks(root, theme_mode='dark')


def _s154_plan_wrapped_tasks_light_compact(root: Path) -> RenderContext:
    return _seed_plan_wrapped_tasks(root, theme_mode='light')


def _seed_spec_wrapped_criteria(root: Path, *, theme_mode: str = 'dark') -> RenderContext:
    ide = _make_ide(root, theme_mode=theme_mode)
    spec = ide.create_spec(
        'Render every completion criterion in full across multiple wrapped lines with smooth vertical scrolling whenever criteria overflow.',
        name='Full Wrapped Criteria',
        mode='full',
    )
    spec.complete_zero_state(
        [
            'Spec detail pane displays End State, Zero State, and Criteria sections.',
            'Criteria previously clipped long lines horizontally without wrapping.',
        ]
    )
    ide.add_criterion('Short single-line criterion stays compact and crisp.', spec.id)
    ide.add_criterion(
        'Long completion criteria wrap cleanly across multiple lines without horizontal trimming or fade cutoff so every verification detail stays immediately readable.',
        spec.id,
    )
    ide.add_criterion(
        'Checkmarks, unvalidated circles, and hover remove buttons stay anchored to the first line of each wrapped criterion across Dark, Light, and compact 1024x640 viewports.',
        spec.id,
    )
    ide.add_criterion(
        'When wrapped criteria exceed the visible criteria viewport height, a vertical scrollbar appears and mouse-wheel or drag scrolling reveals every remaining line cleanly.',
        spec.id,
    )
    spec.mark_criterion_complete(0, True)
    spec.mark_criterion_complete(1, True)

    ide.select_spec(spec.id)
    ide.select_panel('spec')
    ide.set_spec_focus_area('detail')
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s155_spec_wrapped_criteria_dark(root: Path) -> RenderContext:
    return _seed_spec_wrapped_criteria(root, theme_mode='dark')


def _s156_spec_wrapped_criteria_light_compact(root: Path) -> RenderContext:
    return _seed_spec_wrapped_criteria(root, theme_mode='light')


def _s157_question_inspector_typing_multiline_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_spec_with_questions(ide)
    ide.select_panel('spec')
    ide.inspect_spec_question()
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    typed = '1 and 3, plus exclude draft threads\nAlso expose a sync-archived toggle in Settings.'
    return RenderContext(ide=ide, active_field='question_answer', buffer=typed, cursor=len(typed))


def _s158_spec_followup_question_check_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_spec_with_questions(ide)
    spec = ide.planning.library.selected_spec
    assert spec is not None
    for q in spec.questions:
        if not q.answered:
            q.answer_with('1')
    spec.asking_questions = True
    spec.status = WorkStatus.PLANNING
    ide.select_panel('spec')
    ide.set_spec_focus_area('detail')
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s159_discover_thinking_extended_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    chat = ide.create_discover_chat('Trace GPU Texture Upload')
    chat.add_user_message('Walk me through how the OpenGL presenter avoids RGB copies.')
    chat.running = True
    chat.thinking_elapsed = 45.0
    ide.select_discover_chat(chat.id)
    ide.select_panel('discover')
    ide.tick(1.0)
    ide.workspace.pulse_clock = 2.4
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s160_discover_thinking_extended_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    chat = ide.create_discover_chat('Trace GPU Texture Upload')
    chat.add_user_message('Walk me through how the OpenGL presenter avoids RGB copies.')
    chat.running = True
    chat.thinking_elapsed = 80.0
    ide.select_discover_chat(chat.id)
    ide.select_panel('discover')
    ide.tick(1.0)
    ide.workspace.pulse_clock = 3.1
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s161_console_collapsed_pulse_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    ide.console.clear()
    ide.console.collapse(animated=False)
    ide.console.console.append(
        ConsoleEntry(
            timestamp='21:25:02',
            kind=ConsoleEntryKind.TOOL,
            source='Explorer',
            message='Indexed 42 workspace modules cleanly.',
        )
    )
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s162_console_collapsed_pulse_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    ide.console.clear()
    ide.console.collapse(animated=False)
    ide.console.console.append(
        ConsoleEntry(
            timestamp='21:25:02',
            kind=ConsoleEntryKind.ERROR,
            source='Validator',
            message='Check failed on missing fixture — subtle titlebar pulse only.',
        )
    )
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s163_settings_effects_rain_normal_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.settings.rain_effect = 'normal'
    ide.select_panel('spec')
    ide.toggle_settings()
    ide.select_setting('effects')
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s164_rain_effect_storm_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.settings.rain_effect = 'storm'
    ide.select_panel('spec')
    ide.set_spec_focus_area('detail')
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s165_rain_effect_heavy_light_compact(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.settings.rain_effect = 'heavy'
    ide.select_panel('explore')
    ide.explorer_open_file(str(root / 'dandy_ide' / 'infrastructure' / 'sound.py'))
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s166_settings_effects_menu_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.settings.tube_tv = 'subtle'
    ide.select_panel('spec')
    ide.toggle_settings()
    ide.select_setting('effects')
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s167_tube_tv_vintage_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.settings.tube_tv = 'vintage'
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s168_desk_moths_flock_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.settings.desk_moths = 'flock'
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.set_spec_focus_area('detail')
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s169_water_caustics_lagoon_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.settings.caustics = 'lagoon'
    ide.select_panel('explore')
    ide.explorer_open_file(str(root / 'dandy_ide' / 'infrastructure' / 'sound.py'))
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s170_blueprint_classic_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.settings.blueprint = 'classic'
    ide.select_panel('spec')
    ide.set_spec_focus_area('detail')
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s171_blueprint_vellum_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.settings.blueprint = 'vellum'
    ide.select_panel('explore')
    ide.explorer_open_file(str(root / 'dandy_ide' / 'infrastructure' / 'sound.py'))
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s172_koi_pond_lively_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.settings.koi_pond = 'lively'
    ide.settings.caustics = 'gentle'
    ide.select_panel('spec')
    ide.set_spec_focus_area('detail')
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s173_rain_effect_discover_bubbles_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    chat = ide.create_discover_chat('Inspect Rain Shader Ledges')
    chat.add_user_message(
        'Could we also add splashes for the rain right on the top of user requests in the Discover chat?'
    )
    chat.add_assistant_message(
        'Every visible user request bubble now registers its clipped top edge as a rain collision ledge, '
        'so drops stop on the bubble rim and pop into little splash ripples and droplets.'
    )
    chat.add_user_message(
        "Awesome — let's test a second user bubble further down in the thread too!"
    )
    chat.add_assistant_message(
        'Both bubbles catch falling streaks independently, and scrolling updates their ledges live.'
    )
    ide.select_discover_chat(chat.id)
    ide.select_panel('discover')
    ide.settings.rain_effect = 'storm'
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s174_universal_copy_explore_char_selection_dark(root: Path) -> RenderContext:
    from dandy_ide.domain.explorer import TextPosition

    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.select_panel('explore')
    ide.explorer_open_file(str(root / 'dandy_ide' / 'infrastructure' / 'clipboard.py'))
    ide.explorer.explorer.focus_area = 'viewer'
    ide.explorer.explorer.set_viewer_selection(
        TextPosition(8, 6), TextPosition(14, 24), line_mode=False
    )
    ide.tick(1.0)
    ide.show_notice('Copied selection')
    return RenderContext(ide=ide)


def _s175_universal_copy_explore_diff_selection_light(root: Path) -> RenderContext:
    from dandy_ide.domain.explorer import (
        CHANGE_SCOPE_UNSTAGED,
        DIFF_KIND_ADD,
        DIFF_KIND_CONTEXT,
        DIFF_KIND_HUNK,
        DIFF_KIND_REMOVE,
        DiffLine,
        GitChangeItem,
        ParsedDiff,
        TextPosition,
    )

    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.select_panel('explore')
    ide.explorer_set_mode('changes')
    changes = ide.explorer.explorer.git_changes
    item = GitChangeItem(
        path='dandy_ide/infrastructure/clipboard.py', status_code='M', scope=CHANGE_SCOPE_UNSTAGED
    )
    changes.set_changes((item,), is_git_repo=True)
    changes.set_diff(
        ParsedDiff(
            lines=(
                DiffLine(DIFF_KIND_HUNK, '@@ -18,6 +18,8 @@ class SystemClipboard:'),
                DiffLine(DIFF_KIND_CONTEXT, '    def get_text(self) -> str:', 18, 18),
                DiffLine(DIFF_KIND_REMOVE, '        return self._memory', 19, None),
                DiffLine(DIFF_KIND_ADD, '        if not self._is_dummy_video():', None, 19),
                DiffLine(DIFF_KIND_ADD, '            return self._read_system_text()', None, 20),
                DiffLine(DIFF_KIND_ADD, '        return self._memory', None, 21),
            ),
            additions=3,
            deletions=1,
            hunk_indices=(0,),
        ),
        'python',
    )
    ide.explorer.explorer.focus_area = 'viewer'
    ide.explorer.explorer.set_diff_selection(
        TextPosition(3, 8), TextPosition(4, 42), line_mode=False
    )
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s176_universal_copy_console_selection_dark(root: Path) -> RenderContext:
    from dandy_ide.domain.console import ConsoleEntry, ConsoleEntryKind
    from dandy_ide.domain.explorer import TextPosition

    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    console = ide.console.console
    console.clear()
    console.append(
        ConsoleEntry(
            '14:22:01', ConsoleEntryKind.TOOL, 'read_file', 'Read dandy_ide/domain/console.py'
        )
    )
    console.append(
        ConsoleEntry(
            '14:22:03',
            ConsoleEntryKind.WRITE,
            'edit_file',
            'Updated text selection model in viewer.py',
        )
    )
    console.append(
        ConsoleEntry(
            '14:22:06',
            ConsoleEntryKind.ERROR,
            'pytest',
            "AssertionError: expected 'compute_value' in clipboard",
        )
    )
    console.append(
        ConsoleEntry(
            '14:22:09',
            ConsoleEntryKind.NARRATION,
            'Agent',
            'Verified copy targets across all panels',
        )
    )
    ide.toggle_agent_console(open_state=True)
    ide.tick(1.0)
    console.set_text_selection(TextPosition(2, 0), TextPosition(2, 40), line_mode=False)
    return RenderContext(ide=ide)


def _s177_universal_copy_discover_code_blocks_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.select_panel('discover')
    chat = ide.discover.library.create_chat('Universal Copy Architecture')
    chat.add_user_message('Show the TextSelection helper for extracting multi-line ranges.')
    chat.add_assistant_message(
        'Here is the pure-domain extraction helper used by Explore and Console:\n\n'
        '```python\n'
        'def extract_selection(lines: tuple[str, ...], start: TextPosition, end: TextPosition) -> str:\n'
        '    if start.line == end.line:\n'
        '        return lines[start.line][start.column : end.column]\n'
        "    return '\\n'.join([lines[start.line][start.column:], *lines[start.line + 1 : end.line], lines[end.line][:end.column]])\n"
        '```\n\n'
        'Click the copy button on the code block header or chat header to copy immediately.'
    )
    ide.select_discover_chat(chat.id)
    ide.discover.set_focus_area('chat')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s178_universal_copy_spec_plan_headers_light_compact(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    spec = ide.planning.library.selected_spec
    assert spec is not None
    spec.context = 'Discovered shared CopyTarget registry pattern matching ScrollbarHandle.'
    ide.select_panel('spec')
    ide.set_spec_focus_area('detail')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s179_universal_copy_deviation_modal_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_plan_attention_deviations(ide)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.inspect_deviation()
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s180_retro_neon_outrun_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.settings.retro_neon = 'outrun'
    ide.select_panel('explore')
    ide.explorer_open_file(str(root / 'dandy_ide' / 'infrastructure' / 'sound.py'))
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s181_retro_neon_cyberpunk_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.settings.retro_neon = 'cyberpunk'
    ide.select_panel('spec')
    ide.set_spec_focus_area('detail')
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s182_retro_neon_arcade_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.settings.retro_neon = 'arcade'
    ide.select_panel('explore')
    ide.explorer_open_file(str(root / 'dandy_ide' / 'infrastructure' / 'sound.py'))
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s183_settings_dropdown_theme_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.toggle_settings()
    ide.select_setting('appearance')
    ide.toggle_setting_dropdown('appearance.theme')
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s184_settings_dropdown_theme_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.toggle_settings()
    ide.select_setting('appearance')
    ide.toggle_setting_dropdown('appearance.theme')
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s185_settings_dropdown_fonts_scrollable_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.toggle_settings()
    ide.select_setting('typography')
    ide.toggle_setting_dropdown('typography.interface_font')
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s186_spec_generating_plans_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    spec = ide.create_spec(
        'Add live plan-generation progress animation across Spec and Plan panels.',
        name='Plan Generation Animation',
    )
    spec.complete_zero_state(
        [
            'Specification.generating_plans tracks active background back-planning jobs.',
            'Plan INFO panel sits directly beside Spec FULL while drafting.',
        ]
    )
    ide.add_criterion('Generate Plans button animates while drafting', spec.id)
    ide.add_criterion('Plan panel displays live drafting spinner and shimmer bar', spec.id)
    spec.generating_plans = True
    ide.select_spec(spec.id)
    ide.select_panel('spec')
    ide.tick(1.0)
    ide.workspace.pulse_clock = 1.25
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s187_spec_generating_plans_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    spec = ide.create_spec(
        'Add live plan-generation progress animation across Spec and Plan panels.',
        name='Plan Generation Animation',
    )
    spec.complete_zero_state(
        [
            'Specification.generating_plans tracks active background back-planning jobs.',
            'Plan INFO panel sits directly beside Spec FULL while drafting.',
        ]
    )
    ide.add_criterion('Generate Plans button animates while drafting', spec.id)
    ide.add_criterion('Plan panel displays live drafting spinner and shimmer bar', spec.id)
    spec.generating_plans = True
    ide.select_spec(spec.id)
    ide.select_panel('spec')
    ide.tick(1.0)
    ide.workspace.pulse_clock = 2.1
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s188_plan_full_generating_plans_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    spec = ide.create_spec(
        'Add live plan-generation progress animation across Spec and Plan panels.',
        name='Plan Generation Animation',
    )
    spec.complete_zero_state(['Back-planning job running in background.'])
    ide.add_criterion('Plans and tasks draft asynchronously', spec.id)
    spec.generating_plans = True
    ide.select_spec(spec.id)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    ide.workspace.pulse_clock = 1.6
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s192_deviation_inspector_acknowledged_unack_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    plan = ide.planning.library.selected_plan
    assert plan is not None
    task = plan.active_tasks[1]
    dev = task.deviations[0]
    ide.acknowledge_deviation(dev.id)
    ide.inspect_deviation(dev.id)
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s193_settings_sounds_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.settings.set('sounds.error', False)
    ide.toggle_settings()
    ide.select_setting('sounds')
    ide.tick(1.0)
    rects = layout((1440, 900), ide)
    play_rect = (
        rects['settings']['sound_play_buttons'].get('sounds.spec_complete')
        if rects['settings'] is not None
        else None
    )
    return RenderContext(ide=ide, mouse_pos=play_rect.center if play_rect is not None else None)


def _s194_settings_sounds_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.settings.set('sounds.error', False)
    ide.toggle_settings()
    ide.select_setting('sounds')
    ide.tick(1.0)
    rects = layout((1440, 900), ide)
    play_rect = (
        rects['settings']['sound_play_buttons'].get('sounds.spec_complete')
        if rects['settings'] is not None
        else None
    )
    return RenderContext(ide=ide, mouse_pos=play_rect.center if play_rect is not None else None)


def _s195_settings_sounds_muted_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.settings.sound = False
    ide.toggle_settings()
    ide.select_setting('sounds')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s206_settings_notifications_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.settings.set('notifications.discover_reply', False)
    ide.toggle_settings()
    ide.select_setting('notifications')
    ide.tick(1.0)
    rects = layout((1440, 900), ide)
    test_rect = (
        rects['settings']['notification_test_buttons'].get('notifications.spec_complete')
        if rects['settings'] is not None
        else None
    )
    return RenderContext(ide=ide, mouse_pos=test_rect.center if test_rect is not None else None)


def _s207_settings_notifications_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.settings.set('notifications.discover_reply', False)
    ide.toggle_settings()
    ide.select_setting('notifications')
    ide.tick(1.0)
    rects = layout((1440, 900), ide)
    test_rect = (
        rects['settings']['notification_test_buttons'].get('notifications.spec_complete')
        if rects['settings'] is not None
        else None
    )
    return RenderContext(ide=ide, mouse_pos=test_rect.center if test_rect is not None else None)


def _s208_synapse_pulse_dark(root: Path) -> RenderContext:
    from dandy_ide.infrastructure.effects.ambient.synapse import SynapseBolt

    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.settings.synapse = 'pulse'
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    bolts = (
        SynapseBolt(
            origin=(165.0, 260.0), target=(760.0, 210.0), born_at=1.96, duration=0.68, seed=0.8
        ),
        SynapseBolt(
            origin=(760.0, 210.0), target=(1140.0, 340.0), born_at=2.22, duration=0.68, seed=2.4
        ),
    )
    return RenderContext(ide=ide, synapse_bolts=bolts)


def _s209_synapse_circuit_light(root: Path) -> RenderContext:
    from dandy_ide.infrastructure.effects.ambient.synapse import SynapseBolt

    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.settings.synapse = 'circuit'
    ide.select_panel('spec')
    ide.tick(1.0)
    bolts = (
        SynapseBolt(
            origin=(180.0, 320.0), target=(640.0, 190.0), born_at=2.02, duration=0.78, seed=1.1
        ),
        SynapseBolt(
            origin=(640.0, 190.0), target=(1020.0, 420.0), born_at=2.18, duration=0.78, seed=3.7
        ),
    )
    return RenderContext(ide=ide, synapse_bolts=bolts)


def _s210_synapse_surge_rose_pine(root: Path) -> RenderContext:
    from dandy_ide.infrastructure.effects.ambient.synapse import SynapseBolt

    ide = _make_ide(root, theme_mode='rose_pine')
    _seed_rich_workspace(ide, root)
    ide.settings.synapse = 'surge'
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    bolts = (
        SynapseBolt(
            origin=(150.0, 240.0), target=(790.0, 180.0), born_at=2.05, duration=0.86, seed=0.5
        ),
        SynapseBolt(
            origin=(790.0, 180.0), target=(1180.0, 360.0), born_at=2.14, duration=0.86, seed=2.1
        ),
    )
    return RenderContext(ide=ide, synapse_bolts=bolts)


def _s211_connection_dropdown_models_dark(root: Path) -> RenderContext:
    from dandy_ide.domain.agent import ConnectionInfo, ConnectionStatus, EndpointConnection

    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.workspace_service.connection = ConnectionInfo(
        status=ConnectionStatus.CONNECTED,
        provider='2 hosts',
        host='https://llm.example.com',
        models=(
            ('DEFAULT', 'example.thinking'),
            ('THINKING', 'example.thinking'),
            ('DEEPSEEK', 'deepseek-v4.1-flash-1214'),
        ),
        skills=('dandy', 'pytest'),
        mcp_servers=('dandy-ide mcp (stdio)', 'docs'),
        detail='All 2 connections reachable',
        available_configs=(
            ('DEFAULT', 'example.thinking'),
            ('THINKING', 'example.thinking'),
            ('DEEPSEEK', 'deepseek-v4.1-flash-1214'),
        ),
        default_agent_config=(
            ('CODING', 'DEEPSEEK'),
            ('THINKING', 'DEEPSEEK'),
            ('SIMPLE', 'DEEPSEEK'),
            ('VISION', 'DEEPSEEK'),
            ('AUDIO', None),
        ),
        config_sources=('~/.config/dandy/dandy.json', '.dandy/dandy.json'),
        endpoints=(
            EndpointConnection(
                provider='llm.example.com',
                host='https://llm.example.com',
                status=ConnectionStatus.CONNECTED,
                config_names=('DEFAULT', 'THINKING'),
                detail='Connected',
            ),
            EndpointConnection(
                provider='secondary.example.net',
                host='https://secondary.example.net/compatible-mode',
                status=ConnectionStatus.CONNECTED,
                config_names=('DEEPSEEK',),
                detail='Connected',
            ),
        ),
    )
    ide.workspace.agent_config_overrides = {'CODING': 'THINKING'}
    ide.workspace.connection_dropdown_open = True
    ide.workspace.connection_editing = False
    ide.workspace.connection_role_picker = 'VISION'
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s212_connection_dropdown_models_light(root: Path) -> RenderContext:
    from dandy_ide.domain.agent import ConnectionInfo, ConnectionStatus, EndpointConnection

    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.workspace_service.connection = ConnectionInfo(
        status=ConnectionStatus.CONNECTED,
        provider='1/2 hosts',
        host='https://api.openai.com',
        models=(('DEFAULT', 'gpt-4o-mini'), ('QWEN_LOCAL', 'qwen3-coder'), ('THINKING', 'o3-mini')),
        skills=('dandy',),
        mcp_servers=('dandy-ide mcp (stdio)',),
        detail='1 of 2 connections reachable',
        available_configs=(
            ('DEFAULT', 'gpt-4o-mini'),
            ('THINKING', 'o3-mini'),
            ('QWEN_LOCAL', 'qwen3-coder'),
            ('VISION_PRO', 'gpt-4o'),
        ),
        default_agent_config=(
            ('CODING', 'THINKING'),
            ('THINKING', 'THINKING'),
            ('SIMPLE', 'DEFAULT'),
            ('VISION', None),
            ('AUDIO', None),
        ),
        config_sources=('~/.config/dandy/dandy.json',),
        endpoints=(
            EndpointConnection(
                provider='api.openai.com',
                host='https://api.openai.com',
                status=ConnectionStatus.CONNECTED,
                config_names=('DEFAULT', 'THINKING', 'VISION_PRO'),
                detail='Connected',
            ),
            EndpointConnection(
                provider='localhost:11434',
                host='http://localhost:11434',
                status=ConnectionStatus.DISCONNECTED,
                config_names=('QWEN_LOCAL',),
                detail='Unreachable',
            ),
        ),
    )
    ide.workspace.agent_config_overrides = {'CODING': 'QWEN_LOCAL', 'VISION': None}
    ide.workspace.connection_dropdown_open = True
    ide.workspace.connection_editing = False
    ide.workspace.connection_role_picker = 'CODING'
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s196_palette_commands_shortcut_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.select_panel('explore')
    ide.open_command_palette(category=PaletteCategory.COMMAND)
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s197_spec_scrollbar_hovered_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    spec = ide.planning.library.selected_spec
    assert spec is not None
    for index in range(10):
        ide.add_criterion(
            f'Scrollable criterion {index + 1}: confirm active scrollbar matches Explore and Discover accent.',
            spec.id,
        )
    ide.select_panel('spec')
    ide.set_spec_focus_area('detail')
    ide.tick(1.0)
    rects = layout((1440, 900), ide)
    detail_viewport = rects['widgets']['spec']['detail_viewport']
    return RenderContext(ide=ide, mouse_pos=detail_viewport.center)


def _s198_plan_scrollbar_hovered_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    plan = ide.planning.library.selected_plan
    assert plan is not None
    for index in range(10):
        ide.create_task(
            f'Scrollable task {index + 1}: confirm active scrollbar matches Explore and Discover accent.',
            plan_id=plan.id,
        )
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.set_spec_focus_area('detail')
    ide.tick(1.0)
    rects = layout((1440, 900), ide)
    detail_viewport = rects['widgets']['spec']['detail_viewport']
    return RenderContext(ide=ide, mouse_pos=detail_viewport.center)


def _s199_settings_app_controls_scroll_speed_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.settings.scroll_speed = 'fast'
    ide.toggle_settings()
    ide.select_setting('app_controls')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s200_quick_edit_active_dirty_dark(root: Path) -> RenderContext:
    from dandy_ide.domain.explorer import TextPosition

    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.select_panel('explore')
    ide.explorer_open_file(str(root / 'dandy_ide' / 'infrastructure' / 'clipboard.py'))
    ide.explorer_begin_edit()
    ide.explorer.explorer.set_editor_cursor(TextPosition(9, 10))
    ide.explorer.explorer.edit_insert_text('# Quick Edit tweak\n        ', now=1.0)
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s201_quick_edit_unsaved_guard_light_compact(root: Path) -> RenderContext:
    from dandy_ide.domain.explorer import TextPosition

    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.select_panel('explore')
    ide.explorer_open_file(str(root / 'dandy_ide' / 'infrastructure' / 'clipboard.py'))
    ide.explorer_begin_edit()
    ide.explorer.explorer.set_editor_cursor(TextPosition(12, 8))
    ide.explorer.explorer.edit_insert_text('draft_note = True\n        ', now=1.0)
    ide.explorer_request_exit_edit()
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s202_quick_edit_disk_conflict_dark(root: Path) -> RenderContext:
    from dandy_ide.domain.explorer import TextPosition

    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.select_panel('explore')
    ide.explorer_open_file(str(root / 'dandy_ide' / 'infrastructure' / 'clipboard.py'))
    ide.explorer_begin_edit()
    ide.explorer.explorer.set_editor_cursor(TextPosition(14, 4))
    ide.explorer.explorer.edit_insert_text('# local uncommitted edit\n    ', now=1.0)
    ide.explorer.explorer.set_external_conflict(True)
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s203_quick_edit_laser_cursor_glide_dark(root: Path) -> RenderContext:
    from dandy_ide.domain.explorer import TextPosition

    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.select_panel('explore')
    ide.explorer_open_file(str(root / 'dandy_ide' / 'infrastructure' / 'clipboard.py'))
    ide.explorer_begin_edit()
    ide.tick(0.5)
    ide.explorer.explorer.set_editor_cursor(TextPosition(9, 6))
    ide.explorer.explorer._viewer.editor.snap_cursor_visual(ide.explorer.explorer.lines)
    ide.explorer.explorer.set_editor_cursor(TextPosition(15, 26))
    ide.tick(0.04)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s204_quick_edit_laser_cursor_glide_light(root: Path) -> RenderContext:
    from dandy_ide.domain.explorer import TextPosition

    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.select_panel('explore')
    ide.explorer_open_file(str(root / 'dandy_ide' / 'infrastructure' / 'clipboard.py'))
    ide.explorer_begin_edit()
    ide.tick(0.5)
    ide.explorer.explorer.set_editor_cursor(TextPosition(12, 8))
    ide.explorer.explorer._viewer.editor.snap_cursor_visual(ide.explorer.explorer.lines)
    ide.explorer.explorer.set_editor_cursor(TextPosition(12, 34))
    ide.tick(0.04)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s189_spec_empty_criteria_suggest_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    spec = ide.create_spec(
        'The Command Palette remembers the last-used category filter chip across palette openings.',
        name='Remember Palette Category Filter',
    )
    spec.complete_zero_state(
        [
            'PaletteService owns command palette filter state in dandy_ide/application/palette_service.py.',
            'Filter chips render through workspace_renderer widgets and layout.palette geometry.',
            'Palette open/execute flows are exercised by presentation tests posting pygame events.',
        ]
    )
    ide.select_spec(spec.id)
    ide.select_panel('spec')
    ide.set_spec_focus_area('detail')
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s190_spec_suggesting_criteria_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    spec = ide.create_spec(
        'The Command Palette remembers the last-used category filter chip across palette openings.',
        name='Remember Palette Category Filter',
    )
    spec.complete_zero_state(
        [
            'PaletteService owns command palette filter state in dandy_ide/application/palette_service.py.',
            'Filter chips render through workspace_renderer widgets and layout.palette geometry.',
        ]
    )
    spec.suggesting_criteria = True
    ide.select_spec(spec.id)
    ide.select_panel('spec')
    ide.set_spec_focus_area('detail')
    ide.tick(1.0)
    ide.workspace.pulse_clock = 1.4
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s191_spec_empty_criteria_suggest_light_compact(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    spec = ide.create_spec(
        'The Command Palette remembers the last-used category filter chip across palette openings.',
        name='Remember Palette Category Filter',
    )
    spec.complete_zero_state(
        [
            'PaletteService owns command palette filter state in dandy_ide/application/palette_service.py.',
            'Filter chips render through workspace_renderer widgets and layout.palette geometry.',
        ]
    )
    ide.select_spec(spec.id)
    ide.select_panel('spec')
    ide.set_spec_focus_area('detail')
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s205_discover_empty_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    ide.select_panel('discover')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s213_spec_unified_scroll_context_bottom_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    chat = ide.create_discover_chat('Unified Scroll Architecture')
    spec = ide.planning.create_spec(
        'Spec detail renders End State, Zero State, Completion Criteria, and optional Discovery Context as one continuous scrollable document.',
        str(root),
        name='Unified Spec Document',
        mode='full',
        context=(
            'Discussed moving optional Discovery Context to the bottom below Completion Criteria '
            'so core requirements stay front and center while notes remain easy to read and edit.'
        ),
        source_chat_id=chat.id,
    )
    spec.complete_zero_state(
        [
            'Spec detail previously used four nested scrollboxes.',
            'Unified viewport scrolls End State, Zero State, Criteria, and Discovery Context together.',
        ]
    )
    ide.add_criterion('End State, Zero State, and Criteria appear above Discovery Context', spec.id)
    ide.add_criterion(
        'Arrow keys and PageUp/PageDown scroll the full Spec document when detail is focused',
        spec.id,
    )
    ide.select_spec(spec.id)
    ide.select_panel('spec')
    ide.set_spec_focus_area('detail')
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s214_spec_unified_scroll_context_bottom_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    chat = ide.create_discover_chat('Unified Scroll Notes')
    spec = ide.planning.create_spec(
        'Spec detail renders as one continuous scrollable document with Discovery Context anchored at the bottom.',
        str(root),
        name='Unified Spec Light',
        mode='full',
        context=(
            'Optional context notes from Discover stay neatly at the bottom after all completion criteria '
            'with a single clean scrollbar on the right edge.'
        ),
        source_chat_id=chat.id,
    )
    spec.complete_zero_state(
        [f'Architecture fact #{index}: verified in codebase.' for index in range(1, 7)]
    )
    for index in range(1, 7):
        ide.add_criterion(f'Completion criterion #{index}: verified via automated test.', spec.id)
    ide.select_spec(spec.id)
    ide.select_panel('spec')
    ide.set_spec_focus_area('detail')
    ide.tick(1.0)
    ide.scroll_spec_detail(240)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s215_plan_unified_scroll_detail_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    spec = ide.planning.library.selected_spec
    assert spec is not None
    plan = ide.create_plan(
        'Unified Plan Scroll',
        (
            'Planned State and Tasks flow inside one unified scrollable document viewport.\n'
            'No cramped nested Planned State scrollbar — long plan descriptions breathe naturally '
            'and scroll seamlessly into the task list below.'
        ),
        spec_id=spec.id,
    )
    for index in range(1, 13):
        ide.create_task(
            f'Step {index}: implement and verify unified scroll behavior across keyboard and wheel.',
            plan.id,
        )
    ide.select_plan(plan.id)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.set_spec_focus_area('detail')
    ide.tick(1.0)
    ide.scroll_spec_detail(110)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


_DISCOVER_FLOWCHART_TD_REPLY = (
    'Here is how a prompt flows through `LlmConnector` with cache and retry handling:\n\n'
    '```mermaid\n'
    'flowchart TD\n'
    '    Start([User Prompt]) --> Prep[Build Request Body]\n'
    '    subgraph Inference Pipeline\n'
    '        Prep --> Cache{Cache Hit?}\n'
    '        Cache -->|Yes| Store[(SQLite Cache)]\n'
    '        Cache -->|No| Http[Stream SSE Request]\n'
    '        Http --> Valid{Valid Intel?}\n'
    '        Valid -.->|Retry| Http\n'
    '    end\n'
    '    Store --> Done([Return BaseIntel])\n'
    '    Valid -->|Yes| Done\n'
    '    click Http "ide://file/core/dandy/infrastructure/http/connector.py#L42"\n'
    '```\n\n'
    'Click **Stream SSE Request** to jump directly to '
    '[connector.py](ide://file/core/dandy/infrastructure/http/connector.py#L42).'
)

_DISCOVER_SEQUENCE_REPLY = (
    'Here is the Discover request lifecycle between the UI, service layer, and background worker:\n\n'
    '```mermaid\n'
    'sequenceDiagram\n'
    '    autonumber\n'
    '    actor User as Developer\n'
    '    participant UI as Discover Panel\n'
    '    participant Agent as IdeDiscoverAgent\n'
    '    User->>+UI: Ask architecture question\n'
    '    UI->>+Agent: start_discover_reply()\n'
    '    Agent->>Agent: Batch read-only tools\n'
    '    Note over UI,Agent: Strictly read-only project access\n'
    '    alt Cached file context\n'
    '        Agent-->>UI: Return concise answer\n'
    '    else Deep trace needed\n'
    '        Agent-->>-UI: Return diagram + deep-links\n'
    '    end\n'
    '    UI-->>-User: Render Markdown & Mermaid\n'
    '```'
)

_DISCOVER_FLOWCHART_LR_LIGHT_REPLY = (
    'Data flows left-to-right across the DDD layers:\n\n'
    '```mermaid\n'
    'flowchart LR\n'
    '    MD([Markdown Fence]) --> Parse[Mermaid Parser]\n'
    '    Parse --> Layout[Sugiyama Layout]\n'
    '    Layout --> Render[Cached Surface]\n'
    '    Render --> Paint([Discover Panel])\n'
    '```\n\n'
    'Unsupported Mermaid types gracefully fall back to source blocks:\n\n'
    '```mermaid\n'
    'classDiagram\n'
    '    BaseIntel <|-- DefaultIntel\n'
    '```'
)


def _s216_discover_flowchart_diagram_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    chat = ide.discover.create_chat('LLM Connector Data & Retry Flow')
    chat.add_user_message('Can you draw the data flow and retry loop for LlmConnector?')
    chat.add_assistant_message(_DISCOVER_FLOWCHART_TD_REPLY, mark_unread=False)
    ide.select_discover_chat(chat.id)
    ide.select_panel('discover')
    ide.discover.set_focus_area('chat')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s217_discover_sequence_diagram_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    chat = ide.discover.create_chat('Discover Turn Sequence Trace')
    chat.add_user_message('Show a sequence diagram of how a Discover turn executes.')
    chat.add_assistant_message(_DISCOVER_SEQUENCE_REPLY, mark_unread=False)
    ide.select_discover_chat(chat.id)
    ide.select_panel('discover')
    ide.discover.set_focus_area('chat')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s218_discover_flowchart_lr_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    chat = ide.discover.create_chat('Diagram Pipeline & Fallback')
    chat.add_user_message('How does diagram rendering flow left-to-right?')
    chat.add_assistant_message(_DISCOVER_FLOWCHART_LR_LIGHT_REPLY, mark_unread=False)
    ide.select_discover_chat(chat.id)
    ide.select_panel('discover')
    ide.discover.set_focus_area('chat')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s219_discover_diagram_source_toggle_dark(root: Path) -> RenderContext:
    from dandy_ide.infrastructure.workspace_renderer.diagram.renderer import diagram_source_key

    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    mermaid_body = (
        'flowchart LR\n'
        '    MD([Markdown Fence]) --> Parse[Mermaid Parser]\n'
        '    Parse --> Layout[Sugiyama Layout]\n'
        '    Layout --> Render[Cached Surface]\n'
        '    Render --> Paint([Discover Panel])'
    )
    chat = ide.discover.create_chat('Inspect Diagram Source Mode')
    chat.add_user_message('Show the flowchart toggled to raw Mermaid source.')
    chat.add_assistant_message(
        f'Click **Diagram** in the card header to return to the visual view:\n\n'
        f'```mermaid\n{mermaid_body}\n```',
        mark_unread=False,
    )
    ide.discover.toggle_diagram_source(diagram_source_key(mermaid_body))
    ide.select_discover_chat(chat.id)
    ide.select_panel('discover')
    ide.discover.set_focus_area('chat')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s220_discover_diagram_modal_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    chat = ide.discover.create_chat('LLM Connector Data & Retry Flow')
    chat.add_user_message('Can you draw the data flow and retry loop for LlmConnector?')
    chat.add_assistant_message(_DISCOVER_FLOWCHART_TD_REPLY, mark_unread=False)
    ide.select_discover_chat(chat.id)
    ide.select_panel('discover')
    ide.discover.set_focus_area('chat')
    ide.tick(1.0)
    flowchart_source = (
        'flowchart TD\n'
        '    Start([User Prompt]) --> Prep[Build Request Body]\n'
        '    subgraph Inference Pipeline\n'
        '        Prep --> Cache{Cache Hit?}\n'
        '        Cache -->|Yes| Store[(SQLite Cache)]\n'
        '        Cache -->|No| Http[Stream SSE Request]\n'
        '        Http --> Valid{Valid Intel?}\n'
        '        Valid -.->|Retry| Http\n'
        '    end\n'
        '    Store --> Done([Return BaseIntel])\n'
        '    Valid -->|Yes| Done\n'
        '    click Http "ide://file/core/dandy/infrastructure/http/connector.py#L42"'
    )
    ide.open_diagram_inspector(flowchart_source, 'Flowchart · TD')
    return RenderContext(ide=ide)


def _s221_discover_diagram_modal_light_zoomed(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    chat = ide.discover.create_chat('Discover Turn Sequence Trace')
    chat.add_user_message('Show a sequence diagram of how a Discover turn executes.')
    chat.add_assistant_message(_DISCOVER_SEQUENCE_REPLY, mark_unread=False)
    ide.select_discover_chat(chat.id)
    ide.select_panel('discover')
    ide.discover.set_focus_area('chat')
    ide.tick(1.0)
    sequence_source = (
        'sequenceDiagram\n'
        '    autonumber\n'
        '    actor User as Developer\n'
        '    participant UI as Discover Panel\n'
        '    participant Agent as IdeDiscoverAgent\n'
        '    User->>+UI: Ask architecture question\n'
        '    UI->>+Agent: start_discover_reply()\n'
        '    Agent->>Agent: Batch read-only tools\n'
        '    Note over UI,Agent: Strictly read-only project access\n'
        '    alt Cached file context\n'
        '        Agent-->>UI: Return concise answer\n'
        '    else Deep trace needed\n'
        '        Agent-->>-UI: Return diagram + deep-links\n'
        '    end\n'
        '    UI-->>-User: Render Markdown & Mermaid'
    )
    ide.open_diagram_inspector(sequence_source, 'Sequence')
    ide.zoom_diagram_inspector(0.25)
    return RenderContext(ide=ide)


def _s222_discover_architecture_subgraphs_modal_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    arch_source = (
        'flowchart TD\n'
        '    subgraph L3["application/ — use cases"]\n'
        '        Coding["coding/ CodingAgent"] --> Agent["agent/ Agent"]\n'
        '        Diligence["diligence/"] --> Bot\n'
        '        Agent --> Bot["bot/ Bot (mixin composition root)"]\n'
        '        Bot --> Decision["decision/ Decision"]\n'
        '        Bot --> LlmSvc["llm/ LlmService"]\n'
        '        Bot --> ToolSvc["tool/ ToolService"]\n'
        '        Bot --> SkillSvc["skill/ SkillService"]\n'
        '        Bot --> McpSvc["mcp/ McpService"]\n'
        '    end\n'
        '    subgraph L4["infrastructure/ — adapters"]\n'
        '        Recorder["recorder/ Recorder"]\n'
        '        FileSvc["file/ FileService"]\n'
        '        LlmConn["llm/ LlmConnector"] --> Http["http/ HttpConnector"]\n'
        '        McpHub["mcp/ McpHub"]\n'
        '        Cache["cache/ MemoryCache · SqliteCache"]\n'
        '        Future["future/ DaemonThreadPool"]\n'
        '    end\n'
        '    subgraph L2["domain/ — pure policy"]\n'
        '        D1["intel/ BaseIntel"]\n'
        '        D2["message/ MessageHistory"]\n'
        '        D3["prompt/ Prompt"]\n'
        '        D4["tool/ BaseTool"]\n'
        '        D5["guard/ GuardChain"]\n'
        '        D6["skill/ BaseSkill"]\n'
        '        D7["tokens/ estimate"]\n'
        '        D8["request/ LlmOptions"]\n'
        '    end\n'
        '    subgraph L1["shared/ — shared kernel"]\n'
        '        S1["settings/ DandySettings"]\n'
        '        S2["paths.py · env.py"]\n'
        '        S3["cancellation.py"]\n'
        '        S4["context.py"]\n'
        '        S5["exceptions.py"]\n'
        '        S6["service/ ABCs"]\n'
        '    end\n'
        '    LlmSvc --> LlmConn\n'
        '    McpSvc --> McpHub\n'
        '    Bot --> Recorder\n'
        '    Bot --> FileSvc\n'
        '    L3 --> L2\n'
        '    L2 --> L1\n'
        '    L4 -.->|TYPE_CHECKING only| L3\n'
        '    click Coding "ide://file/core/dandy/application/coding/coding_agent.py#L1"\n'
        '    click Bot "ide://file/core/dandy/application/bot/bot.py#L1"\n'
    )
    chat = ide.discover.create_chat('Dandy Core DDD Layers')
    chat.add_user_message('Map out the DDD architecture of core/dandy/')
    chat.add_assistant_message(f'```mermaid\n{arch_source}\n```', mark_unread=False)
    ide.select_discover_chat(chat.id)
    ide.select_panel('discover')
    ide.discover.set_focus_area('chat')
    ide.tick(1.0)
    ide.open_diagram_inspector(arch_source, 'Flowchart · TD')
    return RenderContext(ide=ide)


def _s223_spec_markdown_rich_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    spec = ide.create_spec(
        (
            'Render **rich Markdown** inside `Spec` and `Plan` detail sections — including '
            'inline code pills, **bold** emphasis, bullet lists, and clickable links like '
            '`core/dandy/application/bot/bot.py:42`.'
        ),
        name='Rich Markdown Spec & Plan',
    )
    spec.context = (
        '### Agreed Architecture\n'
        '- Share `measure_markdown` & `draw_markdown` across `spec.py` and `plan.py`\n'
        '- Preserve inline editing on click while making `ide://` links jump directly\n\n'
        '```python\n'
        'measured = measure_markdown(painter, parse_markdown(text), width)\n'
        '```'
    )
    spec.complete_zero_state(
        [
            'Existing `draw_markdown` supports headings, lists, inline `code`, tables, and Mermaid',
            'Spec and Plan already use unified scrollable viewports (`spec_detail`, `plan_detail`)',
        ]
    )
    ide.add_criterion('Render **End State**, **Zero State**, and **Context** as Markdown', spec.id)
    ide.add_criterion('Clickable `file.py:line` references jump straight to Explore', spec.id)
    ide.select_spec(spec.id)
    ide.select_panel('spec')
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s224_plan_markdown_rich_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    spec = ide.planning.library.selected_spec
    assert spec is not None
    plan = ide.create_plan(
        'Markdown Plan Rendering',
        (
            '### Planned Implementation\n'
            '- Measure **Planned State** and **Task** instructions with `measure_markdown`\n'
            '- Route clickable `ide://` links in `presentation/input_routing/plan.py:160` before edit clicks\n'
            '- Keep `wrapped_field` intact whenever editing `plan_edit_state` or `plan_edit_task`'
        ),
        spec_id=spec.id,
    )
    ide.create_task(
        'Wire `measure_markdown` into `layout_plan.py` and store `plan_state_markdown` + `task_markdown`.',
        plan.id,
    )
    ide.create_task(
        'Draw **Markdown** inside `plan.py` with `copy_scope="plan"` and clickable `file.py:42` deep-links.',
        plan.id,
    )
    ide.select_plan(plan.id)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s225_discover_dense_labeled_flowchart_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    dense_source = (
        'flowchart TD\n'
        '    Browser["Browser / embed iframe"] -->|HTTP 8500| Web["web-app (Django + /agents/api/)"]\n'
        '    Web -->|poll messages/?after=| Browser\n'
        '    Web -->|"INSERT request row (add_request) -> session=processing"| DB[("Postgres postgres-web")]\n'
        '    DB -->|SELECT new rows| Web\n'
        '    Web -->|"presigned GET (302)"| S3[("S3 bucket storage")]\n'
        '    Agent["agent container(s) manage.py run_agent_loop (AGENT_REPLICAS, no ports)"] -->|"claim_next_request FOR UPDATE SKIP LOCKED + lease"| DB\n'
        '    Agent -->|"response + block rows, status=complete, release_claim (one commit)"| DB\n'
        '    Agent -->|"one chat completion per turn AI_API_HOST=http://gateway:8002"| GW["gateway (FastAPI)"]\n'
        '    Agent -->|"read/write files over S3 API"| S3\n'
        '    Agent -->|"connector HTTP (GitHub, Jira..)"| Ext["3rd-party APIs"]\n'
        '    GW --> Vllm["vLLM upstream(s)"]\n'
    )
    chat = ide.discover.create_chat('Dense Multi-Service Flow')
    chat.add_user_message('Map out the web-app, agent loop, postgres, gateway, and S3 flow.')
    chat.add_assistant_message(f'```mermaid\n{dense_source}\n```', mark_unread=False)
    ide.select_discover_chat(chat.id)
    ide.select_panel('discover')
    ide.discover.set_focus_area('chat')
    ide.tick(1.0)
    ide.open_diagram_inspector(dense_source, 'Flowchart · TD')
    return RenderContext(ide=ide)


def _build_project_switcher_remove_hover(root: Path, *, theme_mode: str) -> RenderContext:
    from dandy_ide.infrastructure.workspace_renderer.layout.layout import layout as compute_layout

    ide = _make_ide(root, theme_mode=theme_mode)
    _seed_rich_workspace(ide, root)
    ide._recent_projects = (
        str(root),
        str(root.parent / 'dandy'),
        str(root.parent / 'pygame-experiments-with-a-very-long-workspace-folder-name'),
        str(root.parent / 'mcp-toolbox'),
    )
    ide.toggle_project_dropdown()
    ide.tick(1.0)
    rects = compute_layout((1440, 900), ide)
    dropdown = rects['project_dropdown']
    mouse_pos = (
        dropdown['recent_remove_buttons'][1][1].center
        if dropdown is not None and len(dropdown['recent_remove_buttons']) > 1
        else None
    )
    return RenderContext(ide=ide, mouse_pos=mouse_pos)


def _s226_project_switcher_remove_hover_dark(root: Path) -> RenderContext:
    return _build_project_switcher_remove_hover(root, theme_mode='dark')


def _s227_project_switcher_remove_hover_light(root: Path) -> RenderContext:
    return _build_project_switcher_remove_hover(root, theme_mode='light')


def _s228_settings_keyboard_focus_row_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.toggle_settings()
    ide.select_setting('app_controls')
    ide.settings.focus_rows('app_controls.scroll_speed')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s229_settings_keyboard_focus_dropdown_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.toggle_settings()
    ide.settings.focus_rows('appearance.theme')
    ide.toggle_setting_dropdown('appearance.theme')
    ide.settings_step_dropdown(1)
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s230_explore_tree_new_file_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.select_panel('explore')
    ide.explorer.explorer.focus_area = 'tree'
    ide.explorer_start_create_entry()
    ide.tick(1.0)
    return RenderContext(
        ide=ide, active_field='explore_new_file', buffer='utils/helpers.py', cursor=16
    )


def _s231_explore_tree_delete_confirm_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.select_panel('explore')
    ide.explorer.explorer.focus_area = 'tree'
    target = root / 'dandy_ide' / 'infrastructure' / 'assets.py'
    if target.exists():
        ide.explorer.explorer.select_path(str(target))
        ide.explorer_arm_delete_entry(str(target))
    ide.tick(1.0)
    rects = layout((1440, 900), ide)
    hover_pos = None
    for path, _is_dir, row_rect in rects['widgets']['explore']['tree_rows']:
        if path == str(target):
            hover_pos = row_rect.center
            break
    return RenderContext(ide=ide, mouse_pos=hover_pos)


_SAMPLE_EXPLORE_MARKDOWN = """# Dandy Markdown Craft

A **hands-first** reading and editing experience built directly into
Explore. Soft-wrapped paragraphs automatically reflow to the column
width, and you can jump to [sound.py](dandy_ide/infrastructure/sound.py)
or press `i` to edit the full document.

## Authoring Checklist

- [x] Centered book-width typography & outline rail
- [x] Interactive checkboxes right in Read mode
- [ ] Double-click or press `i` to jump into styled Source edit

## Architecture Flow

```mermaid
flowchart LR
  Read["Read Mode"] -->|"i / 2×click"| Source["Styled Source Edit"]
  Source -->|"Ctrl+S"| Disk["Saved File"]
  Source -->|"Esc / m"| Read
```

## Shortcuts

| Action | Key | Scope |
| --- | --- | --- |
| Edit full file | `i` / `2×click` | Read mode |
| Back to Read | `Esc` / `m` | Source edit |
| Smart format | `Ctrl+B` / `Ctrl+I` / `Ctrl+K` | Source edit |
| Toggle Outline | `o` | Read mode |
"""


def _s232_explore_markdown_reader_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    guide_path = root / 'GUIDE.md'
    guide_path.write_text(_SAMPLE_EXPLORE_MARKDOWN, encoding='utf-8')
    ide.select_panel('explore')
    ide.explorer_refresh(notify=False)
    ide.explorer_open_file(str(guide_path))
    ide.explorer.explorer.focus_area = 'viewer'
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s233_explore_markdown_source_edit_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    guide_path = root / 'GUIDE.md'
    guide_path.write_text(_SAMPLE_EXPLORE_MARKDOWN, encoding='utf-8')
    ide.select_panel('explore')
    ide.explorer_refresh(notify=False)
    ide.explorer_open_file(str(guide_path))
    ide.explorer.explorer.focus_area = 'viewer'
    ide.explorer_begin_edit(cursor_line=6)
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s234_settings_keybindings_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.open_keymap_panel()
    ide.settings.select_group('keybindings.navigation')
    ide.settings.focus_rows('keybindings.navigation.panel_explore')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _build_plan_inline_task_deviations(root: Path, *, theme_mode: str) -> RenderContext:
    ide = _make_ide(root, theme_mode=theme_mode)
    _seed_rich_workspace(ide, root)
    spec = ide.planning.library.selected_spec
    assert spec is not None
    plan = ide.create_plan(
        'Inline Deviation Cards',
        'Each task card surfaces its own deviation directly above the status line so reviewers can inspect or acknowledge without clicking through tasks.',
        spec_id=spec.id,
    )
    t1 = ide.create_task('Implement retry jitter in `http/streaming.py`', plan_id=plan.id)
    t2 = ide.create_task('Migrate legacy cache index and run smoke checks', plan_id=plan.id)
    t3 = ide.create_task('Update unit tests for inline task status rows', plan_id=plan.id)
    ide.set_task_status(WorkStatus.COMPLETE, t1.id)
    ide.set_task_status(WorkStatus.IN_PROGRESS, t2.id)
    ide.set_task_status(WorkStatus.PLANNING, t3.id)
    dev_ack = ide.record_deviation(
        'Kept max backoff capped at 4s instead of 8s to satisfy CI timeout budget.', task_id=t1.id
    )
    ide.acknowledge_deviation(dev_ack.id)
    ide.record_deviation(
        'Skipped SQLite vacuum on read-only fixtures; added fallback WAL checkpoint.', task_id=t2.id
    )
    ide.select_plan(plan.id)
    ide.select_task(t3.id)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s235_plan_inline_task_deviations_dark(root: Path) -> RenderContext:
    return _build_plan_inline_task_deviations(root, theme_mode='dark')


def _s236_plan_inline_task_deviations_light(root: Path) -> RenderContext:
    return _build_plan_inline_task_deviations(root, theme_mode='light')


def _s237_discover_archived_divider_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    chat_active = ide.create_discover_chat('Architecture Notes')
    chat_active.add_user_message('How are list section dividers structured?')
    chat_active.add_assistant_message(
        'Discover, Spec, and Plan share `draw_list_section_divider` so Active, Completed, and Archived sections align cleanly.'
    )
    chat_old_1 = ide.create_discover_chat('Legacy CLI Migration')
    chat_old_2 = ide.create_discover_chat('Early Prototype Brainstorm')
    ide.discover.library.set_chat_archived(chat_old_1.id, True)
    ide.discover.library.set_chat_archived(chat_old_2.id, True)
    ide.set_show_archived('discover', True)
    ide.select_discover_chat(chat_active.id)
    ide.select_panel('discover')
    ide.notice = ''
    ide._notice_remaining = 0.0
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s238_spec_complete_and_archived_dividers_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    done_spec = ide.create_spec(
        'Deliver smooth sliding panel transitions with keyboard navigation.',
        name='Smooth Panel Deck',
    )
    ide.add_criterion('Panels transition cleanly at 60fps', done_spec.id)
    done_spec.complete_zero_state(['Workspace deck uses cubic easing.'])
    ide.set_spec_status(WorkStatus.COMPLETE, done_spec.id)

    archived_spec = ide.create_spec(
        'Legacy JSONL telemetry stream exporter for alpha experiments.',
        name='Legacy Telemetry Export',
    )
    ide.add_criterion('Metrics flush cleanly on exit', archived_spec.id)
    archived_spec.complete_zero_state(['Legacy logs stored under .dandy/ide/.'])
    ide.set_spec_archived(True, archived_spec.id)

    ide.set_show_archived('spec', True)
    ide.select_panel('spec')
    ide.planning._zero_state_jobs.clear()
    ide.notice = ''
    ide._notice_remaining = 0.0
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s239_plan_complete_and_archived_dividers_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    spec_id, _p2_id, _t3_id, _t4_id = _seed_rich_workspace(ide, root)
    spec = ide.planning.library.find_spec(spec_id)
    assert spec is not None
    archived_plan = ide.create_plan('Deprecated Prototype', 'Old approach retired', spec_id=spec_id)
    ide.set_plan_archived(True, archived_plan.id)
    ide.set_show_archived('spec', True)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.notice = ''
    ide._notice_remaining = 0.0
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s240_header_filter_spec_active_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    other = ide.create_spec('Refactor audio synthesizer pipeline.', name='Audio Synth')
    ide.add_criterion('Latency stays below 5ms', other.id)
    other.complete_zero_state(['Audio lives in infrastructure/sound.py.'])
    ide.set_spec_search('Audio')
    ide.select_panel('spec')
    ide.planning._zero_state_jobs.clear()
    ide.notice = ''
    ide._notice_remaining = 0.0
    ide.tick(1.0)
    return RenderContext(ide=ide, active_field='spec_search', buffer='Audio', cursor=5)


def _s241_header_filter_plan_active_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.set_spec_search('Tactile')
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.notice = ''
    ide._notice_remaining = 0.0
    ide.tick(1.0)
    return RenderContext(ide=ide, active_field='spec_search', buffer='Tactile', cursor=7)


def _s242_explore_tree_scrollbar_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.select_panel('explore')
    ide.explorer.explorer.tree_scroll = 8
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s243_discover_sidebar_scrollbar_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.select_panel('discover')
    for idx in range(1, 51):
        chat = ide.discover.create_chat(f'Design Review {idx:02d}')
        if idx == 42:
            chat.add_user_message('How do panel scrollbars work across Explore and Discover?')
            chat.add_assistant_message(
                'Every scrollable list registers a draggable vertical scrollbar handle with `Painter.register_scrollbar`.',
                mark_unread=False,
            )
            ide.select_discover_chat(chat.id)
    ide.workspace.show_archived_chats = True
    ide.discover.library.sidebar_scroll = 6
    ide.tick(1.0)
    return RenderContext(ide=ide)


_SAMPLE_WORD_DIFF = """diff --git a/dandy_ide/application/git_workflow_service.py b/dandy_ide/application/git_workflow_service.py
index 1111111..2222222 100644
--- a/dandy_ide/application/git_workflow_service.py
+++ b/dandy_ide/application/git_workflow_service.py
@@ -12,6 +12,7 @@ class GitWorkflowService:
     def commit(self, message: str) -> GitFeedback:
-        auto_stage = stage_all_if_empty and not changes.has_staged_changes
+        auto_stage = stage_all_if_empty and not use_amend and not changes.has_staged_changes
         if not text:
-            return GitFeedback(ok=False, notice='Enter a commit message (or press g for AI draft)')
+            return GitFeedback(ok=False, notice='Enter a commit message (or press Shift+G for AI draft)')
+        label = 'Amending' if use_amend else 'Committing'
         return self._run_action('commit', label, _work)
@@ -40,3 +41,3 @@ class GitWorkflowService:
     def undo_last_commit(self) -> GitFeedback:
-        return self._run_action('undo_commit', 'Undoing', _work)
+        return self._run_action('undo_commit', 'Undoing commit', _work)
"""


def _build_git_side_by_side(root: Path, *, theme_mode: str, amend: bool = False) -> RenderContext:
    from dandy_ide.domain.explorer import GitRepoState, parse_unified_diff

    ide = _make_ide(root, theme_mode=theme_mode)
    _seed_rich_workspace(ide, root)
    _seed_full_git_state(ide)
    ide.select_panel('explore')
    ide.explorer_set_mode('changes')
    changes = ide.explorer.explorer.git_changes
    changes.repo_state = GitRepoState(head_exists=True, stash_count=2)
    changes.active_diff_raw = _SAMPLE_WORD_DIFF
    changes.set_diff(parse_unified_diff(_SAMPLE_WORD_DIFF), 'python')
    changes.diff_side_by_side = True
    changes.amend_mode = amend
    if amend:
        changes.commit_message = (
            'feat(git): inline hunk actions & split diff\n\nIncludes word-level highlights.'
        )
    ide.tick(1.0)
    rects = layout((1280, 800), ide)
    change_rows = rects['widgets']['explore'].get('change_rows', ())
    hover_pos: tuple[int, int] | None = None
    for row_kind, _identifier, row_rect in change_rows:
        if row_kind == 'item':
            hover_pos = (row_rect.left + 32, row_rect.centery)
            break
    return RenderContext(ide=ide, mouse_pos=hover_pos)


def _s244_git_side_by_side_diff_dark(root: Path) -> RenderContext:
    return _build_git_side_by_side(root, theme_mode='dark', amend=False)


def _s245_git_side_by_side_diff_light(root: Path) -> RenderContext:
    return _build_git_side_by_side(root, theme_mode='light', amend=True)


def _s246_git_merge_operation_banner_dark(root: Path) -> RenderContext:
    from dandy_ide.domain.explorer import (
        CHANGE_SCOPE_UNSTAGED,
        GitChangeItem,
        GitRepoState,
        parse_unified_diff,
    )

    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    _seed_full_git_state(ide)
    ide.select_panel('explore')
    ide.explorer_set_mode('changes')
    changes = ide.explorer.explorer.git_changes
    changes.repo_state = GitRepoState(operation='merge', head_exists=True)
    conflict_item = GitChangeItem(
        path='dandy_ide/application/git_workflow_service.py',
        status_code='U',
        scope=CHANGE_SCOPE_UNSTAGED,
    )
    changes.set_changes((conflict_item, *changes.items), is_git_repo=True)
    changes.select_key(conflict_item.key)
    changes.set_diff(parse_unified_diff(_SAMPLE_WORD_DIFF), 'python')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s247_git_history_file_chips_dark(root: Path) -> RenderContext:
    from dandy_ide.domain.explorer import (
        EXPLORE_MODE_HISTORY,
        GitCommit,
        GitCommitFile,
        parse_unified_diff,
    )

    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    _seed_full_git_state(ide)
    ide.select_panel('explore')
    changes = ide.explorer.explorer.git_changes
    commits = (
        GitCommit(
            'a1b2c3d4e5f6',
            'a1b2c3d',
            'feat: overhaul IDE git workflow',
            'Nathan',
            '4m ago',
            unpushed=True,
            refs=('main',),
        ),
        GitCommit(
            'b2c3d4e5f6a1',
            'b2c3d4e',
            "Merge branch 'feat/word-diff'",
            'Nathan',
            '22m ago',
            is_merge=True,
        ),
        GitCommit(
            'c3d4e5f6a1b2', 'c3d4e5f', 'fix: resolve conflict strategy mismatch', 'Nathan', '2h ago'
        ),
    )
    changes.set_commits(commits)
    parsed = parse_unified_diff(_SAMPLE_WORD_DIFF)
    changes.active_commit_body = (
        'Adds inline hunk actions, split diff, word highlights, and per-file history.'
    )
    changes.active_commit_files = (
        GitCommitFile(
            'dandy_ide/application/git_workflow_service.py', 'M', additions=4, deletions=2
        ),
        GitCommitFile(
            'dandy_ide/infrastructure/workspace_renderer/explore_diff.py',
            'M',
            additions=85,
            deletions=12,
        ),
        GitCommitFile(
            'ide/tests/presentation/test_git_ide_workflow.py', 'A', additions=140, deletions=0
        ),
    )
    changes.active_commit_file_diffs = {'dandy_ide/application/git_workflow_service.py': parsed}
    changes.selected_commit_file = 'dandy_ide/application/git_workflow_service.py'
    changes.active_commit_file_language = 'python'
    changes.active_commit_diff = parsed
    ide.explorer.explorer.mode = EXPLORE_MODE_HISTORY
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s248_git_stashes_dropdown_light(root: Path) -> RenderContext:
    from dandy_ide.domain.explorer import BRANCH_TAB_STASHES, GitRepoState, GitStash

    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    _seed_full_git_state(ide)
    ide.toggle_branch_dropdown()
    changes = ide.explorer.explorer.git_changes
    changes.repo_state = GitRepoState(head_exists=True, stash_count=2)
    changes.stashes = (
        GitStash(0, 'stash@{0}', 'main', 'wip: split diff prototype', '5m ago'),
        GitStash(1, 'stash@{1}', 'feat/explore-git', 'temp debug logs', '2h ago'),
    )
    ide.git_set_branch_dropdown_tab(BRANCH_TAB_STASHES)
    ide.tick(1.0)
    rects = layout((1280, 800), ide)
    bd = rects['branch_dropdown']
    hover_pos = (
        (bd['stash_rows'][0][1].left + 24, bd['stash_rows'][0][1].centery)
        if bd and bd['stash_rows']
        else None
    )
    return RenderContext(ide=ide, mouse_pos=hover_pos)


def _s249_git_gutter_peek_and_blame_dark(root: Path) -> RenderContext:
    from dandy_ide.domain.explorer import parse_gutter_changes

    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    _seed_full_git_state(ide)
    ide.select_panel('explore')
    ide.explorer_set_mode('files')
    gutter = parse_gutter_changes(
        'diff --git a/demo.py b/demo.py\n'
        '--- a/demo.py\n'
        '+++ b/demo.py\n'
        '@@ -28,2 +28,2 @@\n'
        '-old_timeout = 15\n'
        '-retry_limit = 2\n'
        '+request_timeout = 30\n'
        '+retry_limit = 3\n'
    )
    ide.explorer.explorer.set_gutter_changes(gutter)
    ide.explorer.explorer.peeked_gutter_hunk_line = 28
    changes = ide.explorer.explorer.git_changes
    changes.show_blame = True
    changes.blame_lines = {
        27: 'Nathan · 3d ago',
        28: 'You · Uncommitted',
        29: 'You · Uncommitted',
        30: 'Nathan · 1w ago',
        31: 'Nathan · 1w ago',
        34: 'Nathan · 2w ago',
    }
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s250_git_non_repo_init_cta_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.select_panel('explore')
    ide.explorer_set_mode('changes')
    ide.explorer.explorer.git_changes.set_changes((), is_git_repo=False)
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s251_git_branch_dropdown_remotes_overflow_dark(root: Path) -> RenderContext:
    from dandy_ide.domain.explorer import GitBranch, GitRepoState

    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    _seed_full_git_state(ide)
    ide.toggle_branch_dropdown()
    changes = ide.explorer.explorer.git_changes
    changes.repo_state = GitRepoState(head_exists=True, stash_count=1)
    changes.branches = (
        GitBranch('main', is_current=True, upstream='origin/main', ahead=2, behind=1),
        GitBranch('feat/git-ux', upstream='origin/feat/git-ux', ahead=3),
        GitBranch('feat/split-diff', upstream='origin/feat/split-diff', behind=2),
        GitBranch('fix/hunk-patch'),
        GitBranch('refactor/async-reads'),
        GitBranch('origin/main', is_remote=True),
        GitBranch('origin/release-3.0', is_remote=True),
        GitBranch('origin/feat/mcp-tools', is_remote=True),
        GitBranch('origin/feat/word-diff', is_remote=True),
        GitBranch('origin/hotfix/scroll', is_remote=True),
    )
    changes.pending_delete_branch = 'fix/hunk-patch'
    ide.tick(1.0)
    rects = layout((1440, 900), ide)
    bd = rects['branch_dropdown']
    hover_pos = (
        (bd['branch_rows'][1][1].left + 24, bd['branch_rows'][1][1].centery)
        if bd and len(bd['branch_rows']) > 1
        else None
    )
    return RenderContext(ide=ide, mouse_pos=hover_pos)


def _s252_git_line_staging_and_undo_confirm_dark(root: Path) -> RenderContext:
    from dandy_ide.domain.explorer import (
        CHANGE_SCOPE_UNSTAGED,
        GitChangeItem,
        GitRepoState,
        TextPosition,
        parse_unified_diff,
    )

    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    _seed_full_git_state(ide)
    ide.select_panel('explore')
    ide.explorer_set_mode('changes')
    changes = ide.explorer.explorer.git_changes
    changes.repo_state = GitRepoState(head_exists=True)
    target = GitChangeItem(
        path='dandy_ide/application/git_workflow_service.py',
        status_code='M',
        scope=CHANGE_SCOPE_UNSTAGED,
    )
    changes.set_changes((target, *changes.items), is_git_repo=True)
    changes.select_key(target.key)
    changes.active_diff_raw = _SAMPLE_WORD_DIFF
    changes.set_diff(parse_unified_diff(_SAMPLE_WORD_DIFF), 'python')
    changes.set_diff_selection(TextPosition(2, 0), TextPosition(3, 24), line_mode=True)
    changes.pending_undo_commit = True
    ide.tick(1.0)
    return RenderContext(ide=ide)


_SAMPLE_MULTIFILE_STASH_DIFF = """diff --git a/dandy_ide/application/git_workflow_service.py b/dandy_ide/application/git_workflow_service.py
index 1111111..2222222 100644
--- a/dandy_ide/application/git_workflow_service.py
+++ b/dandy_ide/application/git_workflow_service.py
@@ -10,3 +10,4 @@ class GitWorkflowService:
     def stash_apply(self, ref: str = '') -> GitFeedback:
-        return self._run_action('stash_apply', 'Applying', _work)
+        return self._run_action('stash_apply', f'Applying {ref}', _work)
+        # keeps stash entry intact
diff --git a/dandy_ide/domain/explorer/git_models.py b/dandy_ide/domain/explorer/git_models.py
index 3333333..4444444 100644
--- a/dandy_ide/domain/explorer/git_models.py
+++ b/dandy_ide/domain/explorer/git_models.py
@@ -42,2 +42,3 @@ class GitRepoState:
     operation: str = ''
     detached_sha: str | None = None
+    stash_count: int = 0
"""


def _s253_git_stash_preview_multifile_diff_dark(root: Path) -> RenderContext:
    from dandy_ide.domain.explorer import GitRepoState
    from dandy_ide.domain.project import Project

    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    _seed_full_git_state(ide)
    ide.select_panel('explore')
    ide.explorer_set_mode('changes')
    ide.project = Project.from_path(ide.project.root, git_branch='@a1b2c3d')
    changes = ide.explorer.explorer.git_changes
    changes.repo_state = GitRepoState(detached_sha='a1b2c3d', head_exists=True, stash_count=2)
    ide.explorer.preview_stash_diff('stash@{0}', _SAMPLE_MULTIFILE_STASH_DIFF)
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s254_git_gutter_peek_and_blame_light(root: Path) -> RenderContext:
    from dandy_ide.domain.explorer import parse_gutter_changes

    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    _seed_full_git_state(ide)
    ide.select_panel('explore')
    ide.explorer_set_mode('files')
    gutter = parse_gutter_changes(
        'diff --git a/demo.py b/demo.py\n'
        '--- a/demo.py\n'
        '+++ b/demo.py\n'
        '@@ -28,2 +28,2 @@\n'
        '-old_timeout = 15\n'
        '-retry_limit = 2\n'
        '+request_timeout = 30\n'
        '+retry_limit = 3\n'
    )
    ide.explorer.explorer.set_gutter_changes(gutter)
    ide.explorer.explorer.peeked_gutter_hunk_line = 28
    changes = ide.explorer.explorer.git_changes
    changes.show_blame = True
    changes.blame_lines = {
        27: 'Nathan · 3d ago',
        28: 'You · Uncommitted',
        29: 'You · Uncommitted',
        30: 'Nathan · 1w ago',
        31: 'Nathan · 1w ago',
        34: 'Nathan · 2w ago',
    }
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s255_git_history_file_chips_load_more_light_compact(root: Path) -> RenderContext:
    from dandy_ide.domain.explorer import (
        EXPLORE_MODE_HISTORY,
        GitCommit,
        GitCommitFile,
        parse_unified_diff,
    )

    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    _seed_full_git_state(ide)
    ide.select_panel('explore')
    changes = ide.explorer.explorer.git_changes
    commits = (
        GitCommit(
            'a1b2c3d4e5f6',
            'a1b2c3d',
            'feat: overhaul IDE git workflow',
            'Nathan',
            '4m ago',
            unpushed=True,
            refs=('main',),
        ),
        GitCommit(
            'b2c3d4e5f6a1',
            'b2c3d4e',
            "Merge branch 'feat/word-diff'",
            'Nathan',
            '22m ago',
            is_merge=True,
        ),
        GitCommit(
            'c3d4e5f6a1b2', 'c3d4e5f', 'fix: resolve conflict strategy mismatch', 'Nathan', '2h ago'
        ),
    )
    changes.set_commits(commits)
    changes.history_has_more = True
    parsed = parse_unified_diff(_SAMPLE_WORD_DIFF)
    changes.active_commit_body = (
        'Adds inline hunk actions, split diff, word highlights, and per-file history.'
    )
    changes.active_commit_files = (
        GitCommitFile(
            'dandy_ide/application/git_workflow_service.py', 'M', additions=4, deletions=2
        ),
        GitCommitFile(
            'dandy_ide/infrastructure/workspace_renderer/explore_diff.py',
            'M',
            additions=85,
            deletions=12,
        ),
        GitCommitFile(
            'ide/tests/presentation/test_git_ide_workflow.py', 'A', additions=140, deletions=0
        ),
    )
    changes.active_commit_file_diffs = {'dandy_ide/application/git_workflow_service.py': parsed}
    changes.selected_commit_file = 'dandy_ide/application/git_workflow_service.py'
    changes.active_commit_file_language = 'python'
    changes.active_commit_diff = parsed
    ide.explorer.explorer.mode = EXPLORE_MODE_HISTORY
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s256_git_rebase_operation_banner_light_compact(root: Path) -> RenderContext:
    from dandy_ide.domain.explorer import (
        CHANGE_SCOPE_UNSTAGED,
        GitChangeItem,
        GitRepoState,
        parse_unified_diff,
    )

    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    _seed_full_git_state(ide)
    ide.select_panel('explore')
    ide.explorer_set_mode('changes')
    changes = ide.explorer.explorer.git_changes
    changes.repo_state = GitRepoState(operation='rebase', head_exists=True)
    conflict_item = GitChangeItem(
        path='dandy_ide/application/git_workflow_service.py',
        status_code='U',
        scope=CHANGE_SCOPE_UNSTAGED,
    )
    changes.set_changes((conflict_item, *changes.items), is_git_repo=True)
    changes.select_key(conflict_item.key)
    changes.set_diff(parse_unified_diff(_SAMPLE_WORD_DIFF), 'python')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s257_connection_dropdown_models_sans_dark(root: Path) -> RenderContext:
    ctx = _s211_connection_dropdown_models_dark(root)
    ctx.ide.settings.interface_font = 'Plus Jakarta Sans'
    return ctx


def _s258_discover_image_attachments_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    chat = ide.create_discover_chat('UI Layout Mockup Review')
    chat.add_user_message(
        'Compare our current composer spacing against this reference screenshot.',
        image_paths=('dandy_ide/assets/logos/dandy_icon_white_256.png',),
        now=100.0,
    )
    reply = (
        'The composer row sits cleanly in [discover.py](ide://file/dandy_ide/infrastructure/workspace_renderer/discover.py#L610) '
        'with [layout_discover.py](ide://file/dandy_ide/infrastructure/workspace_renderer/layout_discover.py#L120).'
    )
    chat.add_assistant_message(reply, links=parse_ide_links(reply), mark_unread=False, now=101.0)
    ide.discover.library.add_pending_image('.dandy/attachments/20261228T010510__dark_hover.png')
    ide.discover.library.add_pending_image('.dandy/attachments/20261228T010512__light_mode.png')
    ide.select_panel('discover')
    ide.tick(1.0)
    return RenderContext(
        ide=ide, active_field='discover_input', buffer='Check contrast on both hover states too.'
    )


def _s262_discover_image_preview_bubble_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    chat = ide.create_discover_chat('Icon Variant Comparison')
    chat.add_user_message(
        'Can we compare both icon assets side by side?',
        image_paths=(
            'dandy_ide/assets/logos/dandy_icon_256.png',
            'dandy_ide/assets/logos/dandy_icon_white_256.png',
        ),
        now=100.0,
    )
    chat.add_assistant_message(
        'Both assets are 256×256 PNGs with crisp alpha edges.',
        links=(),
        mark_unread=False,
        now=101.0,
    )
    chat.add_user_message('', image_paths=('dandy_ide/assets/logos/dandy_icon_256.png',), now=102.0)
    ide.select_panel('discover')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s259_new_spec_image_attachments_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.workspace.add_pending_spec_image('.dandy/attachments/20261228T010601__wireframe.png')
    ide.workspace.add_pending_spec_image('.dandy/attachments/20261228T010605__error_state.png')
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(
        ide=ide,
        creating_spec=True,
        active_field='spec_end_state',
        buffer='Update the Discover composer to support drag-and-drop and clipboard image uploads.',
        spec_draft_name='Image Upload Composer',
        spec_draft_end_state=(
            'Update the Discover composer to support drag-and-drop and clipboard image uploads.'
        ),
    )


def _s260_spec_detail_attached_images_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    spec = ide.create_spec(
        'Match the attached dark and light theme mockups for the top bar dropdown.',
        name='Top Bar Polish',
        mode='full',
        image_paths=(
            '.dandy/attachments/20261228T010701__topbar_dark.png',
            '.dandy/attachments/20261228T010705__topbar_light.png',
        ),
    )
    spec.complete_zero_state(['top_bar.py renders all dropdown rows with SVG icons'])
    ide.add_criterion('Chevrons and checkmarks render cleanly across all fonts', spec.id)
    ide.select_spec(spec.id)
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s261_explore_docker_and_just_highlighting_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    sample_dockerfile = (
        '# Multi-stage build for Dandy service\n'
        'FROM python:3.13-slim AS builder\n'
        'ARG APP_ENV="production"\n'
        'ENV PYTHONUNBUFFERED=1\n'
        'WORKDIR /app\n'
        'COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv\n'
        'RUN uv sync --frozen --no-dev && echo "ready $APP_ENV"\n'
        'EXPOSE 8080\n'
        'ENTRYPOINT ["uv", "run", "dandy-ide", "mcp"]\n'
    )
    ide.explorer.explorer.open_file(str(root / 'Dockerfile'))
    ide.explorer.explorer.set_content(sample_dockerfile)
    ide.select_panel('explore')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s263_discover_pasted_text_file_attachments_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    chat = ide.create_discover_chat('Crash Traceback Analysis')
    chat.add_user_message(
        'Can you diagnose why the worker stalled after reconnect?',
        file_paths=(
            '.dandy/attachments/20261228T081001__pasted_180lines.txt',
            '.dandy/attachments/20261228T081004__worker_trace.log',
        ),
        now=100.0,
    )
    reply = (
        'I inspected both attached files: the retry loop sleeps on a cancelled token in '
        '[agent_runner.py](ide://file/dandy_ide/infrastructure/intelligence/agent_runner.py#L220).'
    )
    chat.add_assistant_message(reply, links=parse_ide_links(reply), mark_unread=False, now=101.0)
    ide.discover.library.add_pending_image('.dandy/attachments/20261228T081010__flamegraph.png')
    ide.discover.library.add_pending_file('.dandy/attachments/20261228T081012__pasted_64lines.txt')
    ide.select_panel('discover')
    ide.tick(1.0)
    return RenderContext(
        ide=ide, active_field='discover_input', buffer='Also check the shutdown timeout path.'
    )


def _s264_new_spec_mixed_file_and_image_attachments_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.workspace.add_pending_spec_image('.dandy/attachments/20261228T081101__error_dialog.png')
    ide.workspace.add_pending_spec_file(
        '.dandy/attachments/20261228T081103__spec_paste_95lines.txt'
    )
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(
        ide=ide,
        creating_spec=True,
        active_field='spec_end_state',
        buffer='Auto-attach large clipboard pastes and dropped text logs without freezing the UI.',
        spec_draft_name='Large Paste Attachments',
        spec_draft_end_state=(
            'Auto-attach large clipboard pastes and dropped text logs without freezing the UI.'
        ),
    )


def _s265_deviation_inspector_plan_fix_planning_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    spec = ide.planning.library.selected_spec
    plan = ide.planning.library.selected_plan
    assert spec is not None
    assert plan is not None
    task = plan.active_tasks[1]
    dev = task.deviations[0]
    ide.planning._deviation_fix_jobs['visual-fix-job'] = (spec.id, plan.id, task.id, dev.id)
    ide.inspect_deviation(dev.id)
    ide.show_notice('Planning fix for deviation…')
    ide.tick(0.2)
    return RenderContext(ide=ide)


def _s270_palette_path_and_line_jump_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.open_command_palette()
    ide.palette_set_query('sound.py:24')
    ide.tick(1.0)
    return RenderContext(ide=ide, active_field='palette', buffer='sound.py:24')


def _build_emoji_and_selection_discover(root: Path, *, theme_mode: str) -> RenderContext:
    ide = _make_ide(root, theme_mode=theme_mode)
    _seed_rich_workspace(ide, root)
    ide.select_panel('discover')
    chat = ide.discover.library.create_chat('Emoji & Selection 🚀')
    chat.add_user_message(
        'Can we ship color SVG emoji 🚀 with flags 🇺🇸, skin tones 👍🏽, and family 👨\u200d👩\u200d👧\u200d👦 plus drag-to-select?'
    )
    chat.add_assistant_message(
        '### Packed Twemoji + Selection ✨\n\n'
        'Yes! Keycaps 1\ufe0f\u20e3, hearts ❤️, and status ✅ render cleanly alongside `inline_emoji("🚀")`:\n\n'
        '```python\n'
        'status = "✅ Ready 🚀"\n'
        'family = "👨\u200d👩\u200d👧\u200d👦"\n'
        '```\n\n'
        '| Feature | Status |\n'
        '| --- | --- |\n'
        '| Emoji SVG zip | ✅ Verified |\n'
        '| Drag selection | ✨ Active |\n'
    )
    ide.select_discover_chat(chat.id)
    ide.discover.set_focus_area('chat')
    ide.tick(1.0)
    selection = UiTextSelection(
        surface='discover',
        scope_id=chat.id,
        anchor=UiTextPoint('msg:0', 12),
        focus=UiTextPoint('msg:1', 120),
    )
    return RenderContext(ide=ide, ui_selection=selection)


def _s266_emoji_and_selection_discover_dark(root: Path) -> RenderContext:
    return _build_emoji_and_selection_discover(root, theme_mode='dark')


def _s267_emoji_and_selection_discover_light(root: Path) -> RenderContext:
    return _build_emoji_and_selection_discover(root, theme_mode='light')


def _s268_emoji_and_selection_spec_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    spec = ide.planning.library.selected_spec
    assert spec is not None
    spec.end_state = 'Render crisp color SVG emoji 🚀 ✨ 🇺🇸 👍🏽 across panels and support drag-to-select + Ctrl+C.'
    spec.criteria = [
        '✅ Twemoji archive rasterizes cleanly via NanoSVG',
        '❤️ UI chrome glyphs (↑ ↓ ✓ · ×) stay crisp monochrome text',
    ]
    spec.context = 'Confirmed dedicated `text_selection` theme role across all 5 palettes.'
    ide.select_panel('spec')
    ide.set_spec_focus_area('detail')
    ide.tick(1.0)
    selection = UiTextSelection(
        surface='spec',
        scope_id=spec.id,
        anchor=UiTextPoint('spec:end_state', 13),
        focus=UiTextPoint('spec:criterion:0', 36),
    )
    return RenderContext(ide=ide, ui_selection=selection)


def _s269_emoji_and_selection_plan_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    plan = ide.planning.library.selected_plan
    assert plan is not None
    plan.planned_state = 'Ship packed Twemoji 🚀 rendering and cross-panel drag-to-select ✨.'
    if plan.active_tasks:
        plan.active_tasks[0].instructions = 'Add lazy `twemoji.zip` loader ✅ with NanoSVG cache'
    spec = ide.planning.library.selected_spec
    assert spec is not None
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.set_spec_focus_area('detail')
    ide.tick(1.0)
    selection = UiTextSelection(
        surface='spec',
        scope_id=spec.id,
        anchor=UiTextPoint('spec:end_state', 0),
        focus=UiTextPoint('spec:end_state', 24),
    )
    return RenderContext(ide=ide, ui_selection=selection)


def _s271_discover_multiline_input_3lines_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.select_panel('discover')
    chat = ide.discover.library.create_chat('Multiline Composer')
    chat.add_user_message('Can we make the Discover chat composer expand as I type?')
    chat.add_assistant_message(
        'Yes — press `Shift+Enter` for a new line or keep typing to wrap up to 4 visible lines.'
    )
    ide.select_discover_chat(chat.id)
    ide.discover.set_focus_area('chat')
    ide.tick(1.0)
    draft = (
        'First line of my follow-up prompt 🚀\n'
        'Second line with extra context on layout geometry\n'
        'Third line asking about scrollbar behavior'
    )
    return RenderContext(ide=ide, active_field='discover_input', buffer=draft, cursor=len(draft))


def _s272_discover_multiline_input_capped_4lines_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.select_panel('discover')
    chat = ide.discover.library.create_chat('Capped 4-Line Composer')
    chat.add_user_message('Show a 6-line draft capped at 4 visible lines.')
    chat.add_assistant_message('Once the draft exceeds 4 lines, the composer scrolls cleanly.')
    ide.select_discover_chat(chat.id)
    ide.discover.library.pending_files = ['.dandy/attachments/pasted_stacktrace.txt']
    ide.discover.set_focus_area('chat')
    ide.tick(1.0)
    draft = (
        'Line 1: check Discover layout\n'
        'Line 2: keep paperclip and Send anchored at the bottom\n'
        'Line 3: shift pending attachment chips upward\n'
        'Line 4: cap visible height at 4 lines\n'
        'Line 5: show scrollbar when overflowing\n'
        'Line 6: caret stays visible on the active line ✅'
    )
    return RenderContext(ide=ide, active_field='discover_input', buffer=draft, cursor=len(draft))


def _s273_terminal_climate_frozen_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.settings.terminal_climate = 'normal'
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(ide=ide, terminal_climate_temperature=-0.96)


def _s274_terminal_climate_frozen_expanded_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _spec_id, plan_id, _t3_id, t4_id = _seed_rich_workspace(ide, root)
    _seed_console_entries(ide, plan_id, t4_id)
    _seed_terminal_output(ide)
    ide.settings.terminal_climate = 'intense'
    ide.select_panel('explore')
    ide.tick(1.0)
    return RenderContext(ide=ide, terminal_climate_temperature=-0.88)


def _s275_terminal_climate_warming_igniting_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    spec_id, plan_id, _t3_id, t4_id = _seed_rich_workspace(ide, root)
    ide.planning._active_task = (spec_id, plan_id, t4_id, 'run-climate-warm')
    _seed_console_entries(ide, plan_id, t4_id)
    ide.settings.terminal_climate = 'normal'
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(ide=ide, terminal_climate_temperature=0.38)


def _s276_terminal_climate_rising_blaze_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    spec_id, plan_id, _t3_id, t4_id = _seed_rich_workspace(ide, root)
    ide.planning._active_task = (spec_id, plan_id, t4_id, 'run-climate-blaze')
    _seed_console_entries(ide, plan_id, t4_id)
    ide.settings.terminal_climate = 'intense'
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(ide=ide, terminal_climate_temperature=0.96)


def _s277_terminal_climate_blaze_expanded_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    spec_id, plan_id, _t3_id, t4_id = _seed_rich_workspace(ide, root)
    ide.planning._active_task = (spec_id, plan_id, t4_id, 'run-climate-blaze-light')
    _seed_console_entries(ide, plan_id, t4_id)
    _seed_terminal_output(ide)
    ide.settings.terminal_climate = 'normal'
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(ide=ide, terminal_climate_temperature=0.86)


def _seed_completed_spec_with_summary_and_timing(ide: IdeService) -> str:
    from dandy_ide.domain.planning import WorkTiming

    spec = ide.planning.library.create_spec(
        'Show a collapsible Completion Summary at the top of completed specs and track Spec, Plan, and Task timing.',
        name='Spec Summary & Timing',
    )
    spec.complete_zero_state(
        [
            'Specification, Plan, and Task models serialize to SQLite payload_json',
            'Spec and Plan detail panes use shared layout geometry and Markdown rendering',
        ]
    )
    spec.add_criterion('Completed specs display a collapsible Completion Summary card at the top')
    spec.add_criterion('Spec, Plan, and Task headers show muted duration pills and Timing drawers')
    spec.mark_criterion_complete(0, True)
    spec.mark_criterion_complete(1, True)
    spec.status = WorkStatus.COMPLETE
    spec.completion_summary = (
        'Implemented persistent `completion_summary` and `WorkTiming` across planning models:\n'
        '- Added collapsible **Completion Summary** card at the top of completed Specs with copy support.\n'
        '- Added muted duration pills on Spec, Plan, and Task headers plus collapsed-by-default **Timing** drawers.\n'
        '- Verified with `pytest`, `just smoke`, and layout invariants.'
    )
    spec.timing = WorkTiming(
        created_at=1_767_020_000.0,
        started_at=1_767_020_012.0,
        completed_at=1_767_020_230.0,
        active_seconds=198.0,
    )
    plan_core = spec.add_plan(
        'Domain & Pipeline', 'Persist completion_summary and WorkTiming across spec lifecycle'
    )
    plan_core.status = WorkStatus.COMPLETE
    plan_core.sentinel_summary = 'Passed (just smoke, pytest)'
    plan_core.timing = WorkTiming(
        created_at=1_767_020_005.0,
        started_at=1_767_020_012.0,
        completed_at=1_767_020_128.0,
        active_seconds=112.0,
    )
    task_one = plan_core.add_task('Add WorkTiming value object and serialize on Spec, Plan, Task')
    task_one.status = WorkStatus.COMPLETE
    task_one.timing = WorkTiming(
        created_at=1_767_020_006.0,
        started_at=1_767_020_012.0,
        completed_at=1_767_020_068.0,
        active_seconds=56.0,
    )
    task_two = plan_core.add_task('Capture Validator reply into completion_summary on completion')
    task_two.status = WorkStatus.COMPLETE
    task_two.timing = WorkTiming(
        created_at=1_767_020_007.0,
        started_at=1_767_020_069.0,
        completed_at=1_767_020_125.0,
        active_seconds=56.0,
    )
    plan_ui = spec.add_plan('Spec & Plan UI', 'Render Completion Summary card and Timing drawers')
    plan_ui.status = WorkStatus.COMPLETE
    plan_ui.sentinel_summary = 'Passed (just smoke, just visual)'
    plan_ui.timing = WorkTiming(
        created_at=1_767_020_008.0,
        started_at=1_767_020_130.0,
        completed_at=1_767_020_218.0,
        active_seconds=86.0,
    )
    task_three = plan_ui.add_task('Render Completion Summary card and Timing drawer in Spec & Plan')
    task_three.status = WorkStatus.COMPLETE
    task_three.timing = WorkTiming(
        created_at=1_767_020_009.0,
        started_at=1_767_020_130.0,
        completed_at=1_767_020_214.0,
        active_seconds=84.0,
    )
    spec.select_plan(plan_core.id)
    ide.select_spec(spec.id)
    return spec.id


def _s278_spec_completion_summary_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    _seed_completed_spec_with_summary_and_timing(ide)
    ide.workspace.spec_timing_expanded = False
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s279_spec_timing_expanded_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    _seed_completed_spec_with_summary_and_timing(ide)
    ide.workspace.spec_timing_expanded = True
    ide.workspace.spec_detail_scroll = 520
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s280_plan_timing_drawer_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    _seed_completed_spec_with_summary_and_timing(ide)
    ide.workspace.spec_timing_expanded = True
    ide.workspace.spec_detail_scroll = 260
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    return RenderContext(ide=ide)


def _s281_data_goblin_hoarder_digging_dark(root: Path) -> RenderContext:
    from dandy_ide.infrastructure.effects.ambient.data_goblin import (
        BinaryParticle,
        DataGoblinSnapshot,
        GoblinSprite,
    )

    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.settings.data_goblin = 'hoarder'
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    snapshot = DataGoblinSnapshot(
        goblins=(
            GoblinSprite(
                x=880.0, y=320.0, facing=1.0, digging=True, phase=1.1, size=1.08, tint_index=0
            ),
        ),
        particles=(
            BinaryParticle(
                x=742.0, y=346.0, bit=1, age=1.6, lifetime=2.6, dug=False, size=0.92, seed=0.4
            ),
            BinaryParticle(
                x=766.0, y=338.0, bit=0, age=1.3, lifetime=2.6, dug=False, size=0.96, seed=1.1
            ),
            BinaryParticle(
                x=792.0, y=332.0, bit=1, age=1.0, lifetime=2.6, dug=False, size=0.94, seed=1.9
            ),
            BinaryParticle(
                x=818.0, y=328.0, bit=0, age=0.7, lifetime=2.6, dug=False, size=0.98, seed=2.4
            ),
            BinaryParticle(
                x=846.0, y=326.0, bit=1, age=0.4, lifetime=2.6, dug=False, size=1.00, seed=3.1
            ),
            BinaryParticle(
                x=896.0, y=296.0, bit=0, age=0.18, lifetime=1.4, dug=True, size=1.16, seed=0.8
            ),
            BinaryParticle(
                x=912.0, y=284.0, bit=1, age=0.32, lifetime=1.4, dug=True, size=1.18, seed=1.7
            ),
            BinaryParticle(
                x=876.0, y=286.0, bit=1, age=0.26, lifetime=1.4, dug=True, size=1.12, seed=2.5
            ),
            BinaryParticle(
                x=926.0, y=306.0, bit=0, age=0.52, lifetime=1.4, dug=True, size=1.10, seed=3.6
            ),
            BinaryParticle(
                x=864.0, y=302.0, bit=0, age=0.46, lifetime=1.4, dug=True, size=1.06, seed=4.2
            ),
        ),
    )
    return RenderContext(ide=ide, data_goblin_snapshot=snapshot)


def _s282_data_goblin_swarm_light(root: Path) -> RenderContext:
    from dandy_ide.infrastructure.effects.ambient.data_goblin import simulate_data_goblin_preview

    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.settings.data_goblin = 'swarm'
    ide.select_panel('spec')
    ide.tick(1.0)
    snapshot = simulate_data_goblin_preview(
        level='swarm',
        target=(620.0, 290.0),
        viewport_size=(1440, 900),
        scale=1.0,
        duration_seconds=3.8,
        steps=76,
    )
    return RenderContext(ide=ide, data_goblin_snapshot=snapshot)


def _seed_debug_inspector_snapshot(ide: IdeService, root: Path) -> None:
    from dandy_ide.domain.diagnostics.models import (
        ConsoleDebugItem,
        DebugSnapshot,
        DiagnosticRecord,
        FlightEventItem,
        FramePerfSnapshot,
        KeyValueRow,
        ProcessEntry,
        WorkspaceInspectItem,
    )
    from dandy_ide.domain.diagnostics.state import DebugInspectorState

    seeded_console = tuple(
        ConsoleDebugItem(
            timestamp=entry.timestamp,
            kind=entry.kind.value,
            badge=entry.kind.badge,
            source=entry.source,
            message=entry.message,
            detail=f'[{entry.timestamp}] [{entry.kind.badge}] {entry.source}\n\n{entry.message}',
            plan_id=entry.plan_id,
            task_id=entry.task_id,
            session_key=entry.session_key,
            is_dangerous=entry.is_dangerous,
        )
        for entry in reversed(ide.console.console.entries)
    )

    snapshot = DebugSnapshot(
        captured_at='2026-12-29 19:42:10',
        ide_version='3.0.0',
        python_version='3.13.15',
        platform_label='Linux 6.12',
        project_root=str(root),
        error_count=2,
        active_worker_count=3,
        flight_event_count=42,
        flight_error_count=1,
        thread_count=9,
        overview_rows=(
            KeyValueRow(
                section='Runtime',
                label='Dandy IDE & Python',
                value='v3.0.0 · Python 3.13.15 · Linux 6.12',
                detail=f'Executable: /usr/bin/python3\nPID: 48210\nProject: {root}',
            ),
            KeyValueRow(
                section='Renderer',
                label='Display & Backend',
                value='ModernGL (GPU) · 1440x900 · scale 1.00x',
                detail='Backend: ModernGL\nGPU Accelerated: True\nEffects: none',
                severity='ok',
            ),
            KeyValueRow(
                section='Health',
                label='Errors & Workers',
                value='2 errors · 3 active workers · 42 flight (1 failures)',
                detail='Recent failures captured by DiagnosticSink and Flight Recorder.',
                severity='error',
            ),
            KeyValueRow(
                section='Perf',
                label='Frame Budget (rolling)',
                value='avg 4.12ms · p95 9.80ms · max 14.20ms · draw 22%',
                severity='ok',
            ),
            KeyValueRow(
                section='LLM',
                label='Connection & Endpoints',
                value='connected · OpenAI · https://api.openai.com',
                detail='Models: gpt-5, gpt-5-mini\nMCP Servers: dandy-ide mcp (stdio)',
                severity='ok',
            ),
        ),
        log_records=(
            DiagnosticRecord(
                timestamp='19:41:58.204',
                level='ERROR',
                source='DandyBotRunner',
                message='spec_questions: ConnectionError: upstream 503 service unavailable',
                detail=(
                    'Traceback (most recent call last):\n'
                    '  File "dandy/infrastructure/http/connector.py", line 142, in request_to_response\n'
                    '    raise HttpExternalError("HTTP 503 Service Unavailable")\n'
                    'dandy.infrastructure.http.exceptions.HttpExternalError: HTTP 503 Service Unavailable'
                ),
                category='error',
            ),
            DiagnosticRecord(
                timestamp='19:41:42.811',
                level='WARNING',
                source='dandy.application.coding.agents_md',
                message='AGENTS.md exceeds 32768 bytes (41200 bytes); truncating to 32768 bytes.',
                detail='Truncated at clean line boundary with open code-fence closure.',
                category='pylog',
            ),
            DiagnosticRecord(
                timestamp='19:41:12.003',
                level='ERROR',
                source='GitStatusWorker',
                message='SubprocessError: git status exited with code 128',
                detail='fatal: index.lock: File exists.',
                category='error',
            ),
            DiagnosticRecord(
                timestamp='app.log',
                level='INFO',
                source='dandy-ide.log',
                message='Started detached Dandy IDE session (ModernGL GPU presenter)',
                detail='File: ~/.cache/dandy/dandy-ide.log\n\nStarted detached Dandy IDE session (ModernGL GPU presenter)',
                category='applog',
            ),
        ),
        process_entries=(
            ProcessEntry(
                category='worker',
                name='Core DaemonThreadPool',
                status='ACTIVE',
                summary='2 active · 1 queued · max 10',
                detail='Active: 2\nPending: 1\nMax workers: 10',
                active=True,
            ),
            ProcessEntry(
                category='worker',
                name='DandyAgentRunner',
                status='RUNNING',
                summary='1 running · 0 stopping · 0 steering',
                detail='Active run IDs: ["run-9f3a12"]\nSession scope: ide-spec-42',
                active=True,
            ),
            ProcessEntry(
                category='worker',
                name='SentinelWorker',
                status='RUNNING',
                summary='1 active verification jobs',
                detail='job=7c21a9ef pid=48992 snap=/tmp/dandy-snap-1',
                active=True,
            ),
            ProcessEntry(
                category='thread',
                name='MainThread',
                status='ALIVE',
                summary='tid=140212 · non-daemon',
                detail='Thread: MainThread\nDaemon: False\nAlive: True',
                active=True,
            ),
        ),
        flight_items=(
            FlightEventItem(
                event_id='ev-42',
                event_type='failure',
                object_name='SpecQuestionsBot',
                callable_name='process',
                run_time_seconds=3.42,
                token_usage=1480,
                summary='error=HTTP 503 Service Unavailable',
                detail='ID: ev-42\nType: failure\nObject: SpecQuestionsBot\nError: HTTP 503 Service Unavailable',
                is_error=True,
            ),
            FlightEventItem(
                event_id='ev-41',
                event_type='response',
                object_name='IdeCodingAgent',
                callable_name='turn',
                run_time_seconds=2.18,
                token_usage=6420,
                summary='tool_calls=read_file, edit_file',
                detail='ID: ev-41\nType: response\nTokens: 6420',
            ),
        ),
        state_rows=(
            KeyValueRow(
                section='Perf',
                label='Frame Timing (last 120 frames)',
                value='avg 4.12ms · p95 9.80ms · max 14.20ms · draw avg 3.90ms',
                severity='ok',
            ),
            KeyValueRow(
                section='Cache',
                label='Renderer Caches',
                value='glyphs=612 · wraps=184 · markdown_blocks=28',
            ),
        ),
        workspace_items=(
            WorkspaceInspectItem(
                category='summary',
                title='Workspace Overview',
                badge='SUMMARY',
                summary='3 specs · 5 plans · 14 tasks · 2 chats',
                detail=f'Project Root: {root}\nActive Panel: plan\nSpecs: 3 active / 0 archived',
            ),
            WorkspaceInspectItem(
                category='sqlite',
                title='SQLite Store Summary',
                badge='DB',
                summary='148.2 KB · WAL 32.0 KB · 4 tables · wal',
                detail=f'Path: {root}/.dandy/ide/workspace.db\nJournal mode: wal\nTables:\n  - meta: 1 rows\n  - workspace_state: 1 rows',
            ),
            WorkspaceInspectItem(
                category='specs',
                title='Add Lazy Debug Inspector Modal',
                badge='PLANNING',
                summary='full · 2 plans · 6 tasks · 4 criteria',
                detail='ID: spec-debug\nKind: full · Status: planning\nCriteria: 4',
            ),
            WorkspaceInspectItem(
                category='json',
                title='Workspace State JSON (Redacted)',
                badge='JSON',
                summary='1284 chars · 3 specs · 2 chats',
                detail='{\n  "project_root": "/workspace/demo",\n  "active_panel": "plan",\n  "specs": [\n    {"id": "spec-debug", "status": "planning"}\n  ]\n}',
            ),
        ),
        frame_perf=FramePerfSnapshot(
            sample_count=120,
            avg_frame_ms=4.12,
            p95_frame_ms=9.80,
            max_frame_ms=14.20,
            avg_draw_ms=3.90,
            draw_ratio=0.22,
            glyph_cache_size=612,
            wrap_cache_size=184,
            block_cache_size=28,
            presenter_backend='ModernGL',
            gpu_accelerated=True,
            window_size=(1440, 900),
        ),
        console_items=seeded_console,
    )
    state = DebugInspectorState()
    state.set_snapshot(snapshot)
    ide.workspace.debug_inspector = state


def _s283_debug_inspector_overview_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(1.0)
    _seed_debug_inspector_snapshot(ide, root)
    return RenderContext(ide=ide)


def _s284_debug_inspector_logs_light_compact(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.select_panel('spec')
    ide.tick(1.0)
    _seed_debug_inspector_snapshot(ide, root)
    assert ide.workspace.debug_inspector is not None
    ide.workspace.debug_inspector.select_tab('logs')
    ide.workspace.debug_inspector.live_debug_logging = True
    ide.workspace.debug_inspector.set_notice('Exported redacted bundle: debug-export-20261229.json')
    return RenderContext(ide=ide)


def _s285_debug_inspector_workspace_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.select_panel('explore')
    ide.tick(1.0)
    _seed_debug_inspector_snapshot(ide, root)
    assert ide.workspace.debug_inspector is not None
    ide.workspace.debug_inspector.select_tab('workspace')
    ide.workspace.debug_inspector.select_row(1)
    return RenderContext(ide=ide)


def _seed_terminal_output(ide: IdeService, *, split: bool = False) -> None:
    ide.terminal.open(animated=False, focus=True, ensure_tab=True)
    pane = ide.terminal.active_pane
    if pane is not None:
        pane.default_title = 'zsh'
        pane.feed_bytes(
            (
                '\x1b[1;32m➜\x1b[0m \x1b[1;36mdandy\x1b[0m \x1b[35mgit:(main)\x1b[0m uv run pytest\r\n'
                '\x1b[1m=== test session starts ===\x1b[0m\r\n'
                'collected 42 items\r\n'
                'tests/test_terminal.py \x1b[32m..........................................\x1b[0m [100%]\r\n'
                '\x1b[33mWARN\x1b[0m sample.py:12: deprecation notice\r\n'
                '\x1b[1;32m42 passed in 0.48s\x1b[0m\r\n'
                '\x1b[1;32m➜\x1b[0m \x1b[1;36mdandy\x1b[0m '
            ).encode()
        )
    if split:
        right = ide.terminal.split_active_pane()
        if right is not None:
            right.screen.resize(90, 20)
            right.default_title = 'bash'
            right.feed_bytes(
                b'\x1b[1;34m$\x1b[0m git status -sb\r\n'
                b'## main...origin/main\r\n'
                b' \x1b[32mM\x1b[0m ide/dandy_ide/domain/terminal/screen.py\r\n'
                b' \x1b[31m??\x1b[0m ide/dandy_ide/infrastructure/terminal/\r\n'
                b'\x1b[1;34m$\x1b[0m '
            )


def _s286_terminal_split_panes_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.select_panel('explore')
    _seed_terminal_output(ide, split=True)
    busy_tab = ide.terminal.new_tab(custom_title='just test-core')
    if busy_tab.active_pane is not None:
        busy_tab.active_pane.foreground_busy = True
    error_tab = ide.terminal.new_tab(custom_title='just lint')
    if error_tab.active_pane is not None:
        error_tab.active_pane.screen.last_command_exit_code = 1
    ide.terminal.select_tab(ide.terminal.tabs[0].tab_id)
    ide.tick(0.5)
    return RenderContext(ide=ide)


def _s287_terminal_search_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.select_panel('explore')
    _seed_terminal_output(ide, split=False)
    busy_tab = ide.terminal.new_tab(custom_title='just visual')
    if busy_tab.active_pane is not None:
        busy_tab.active_pane.foreground_busy = True
    error_tab = ide.terminal.new_tab(custom_title='just smoke')
    if error_tab.active_pane is not None:
        error_tab.active_pane.screen.last_command_exit_code = 1
    ide.terminal.select_tab(ide.terminal.tabs[0].tab_id)
    ide.terminal.open_search()
    ide.terminal.set_search_query('passed')
    ide.tick(0.5)
    return RenderContext(ide=ide, active_field='terminal_search', buffer='passed', cursor=6)


def _s288_terminal_maximized_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.select_panel('explore')
    _seed_terminal_output(ide, split=True)
    ide.terminal.set_height(720)
    ide.tick(0.5)
    return RenderContext(ide=ide)


def _s289_terminal_collapsed_running_agent_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    spec_id, plan_id, _t3_id, t4_id = _seed_rich_workspace(ide, root)
    ide.planning._active_task = (spec_id, plan_id, t4_id, 'run-terminal-collapsed')
    _seed_terminal_output(ide, split=False)
    busy_tab = ide.terminal.new_tab(custom_title='just test-core')
    if busy_tab.active_pane is not None:
        busy_tab.active_pane.foreground_busy = True
    error_tab = ide.terminal.new_tab(custom_title='just lint')
    if error_tab.active_pane is not None:
        error_tab.active_pane.screen.last_command_exit_code = 1
    ide.terminal.select_tab(ide.terminal.tabs[0].tab_id)
    ide.terminal.collapse(animated=False)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(0.5)
    return RenderContext(ide=ide)


def _s290_debug_inspector_agent_console_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _spec_id, plan_id, _t3_id, t4_id = _seed_rich_workspace(ide, root)
    _seed_console_entries(ide, plan_id, t4_id)
    ide.workspace.spec_plans_expanded = True
    ide.select_panel('spec')
    ide.tick(0.5)
    _seed_debug_inspector_snapshot(ide, root)
    assert ide.workspace.debug_inspector is not None
    ide.workspace.debug_inspector.select_tab('console')
    return RenderContext(ide=ide)


def _s291_discover_flowchart_bypass_lanes_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    bypass_source = (
        'flowchart TD\n'
        '    Decree(("You: decree")) -->|mine zone| Dig[Dig tasks]\n'
        '    Dig --> Miners[Miners dig]\n'
        '    Miners --> Stone[(Stone)]\n'
        '    Stone --> Haulers[Haulers carry]\n'
        '    Haulers --> Build[Build tasks]\n'
        '    Decree -->|build zone| Build\n'
        '    Build --> Builders[Builders place brick]\n'
        '    Builders -->|off-target by skill| Sway[Imbalance + sway]\n'
        '    Sway --> Floor{Floor slots full?}\n'
        '    Sway --> King{King reign timer?}\n'
        '    Sway -->|threshold| Topples((Tower topples))\n'
        '    Floor -->|yes| Room["+room, +pop cap"]\n'
        '    King -->|dies| Succession["Succession: new hat, new trait"]\n'
        '    Room --> Goblins[Goblin agents]\n'
        '    Decree -->|assign hat / advise| Goblins'
    )
    chat = ide.discover.create_chat('Goblin Tower Loop')
    chat.add_user_message('Show the goblin tower loop diagram.')
    chat.add_assistant_message(f'```mermaid\n{bypass_source}\n```', mark_unread=False)
    ide.select_discover_chat(chat.id)
    ide.select_panel('discover')
    ide.discover.set_focus_area('chat')
    ide.tick(1.0)
    ide.open_diagram_inspector(bypass_source, 'Flowchart · TD')
    ide.zoom_diagram_inspector(-0.45)
    return RenderContext(ide=ide)


def _s292_spec_ready_approve_dark(root: Path) -> RenderContext:
    ide = _make_ide(root)
    spec = ide.create_spec(
        'Retire the standalone Plan panel and render read-only Plans & Tasks inside a collapsible dropdown above Timing in Spec.',
        name='Unified Spec Execution',
        mode='full',
    )
    spec.complete_zero_state(
        [
            'Workspace panels are Explore, Discover, and Spec with 10% / 18% / 72% widths when Spec is active.',
            'Plans and tasks persist in SQLite tables and execute sequentially with Sentinel and Criteria Validation.',
        ]
    )
    ide.add_criterion(
        'Full specs stay editable in Reviewing until the user clicks Approve.', spec.id
    )
    ide.add_criterion(
        'Plans & Tasks appear as a read-only dropdown above Timing inside Spec.', spec.id
    )
    ide.add_criterion(
        'Live Steering and Checkpoint Diff/Rollback remain accessible on Spec.', spec.id
    )
    spec.status = WorkStatus.REVIEWING
    ide.select_spec(spec.id)
    ide.select_panel('spec')
    ide.set_spec_focus_area('detail')
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _seed_spec_dropdown_execution(
    ide: IdeService, *, expanded: bool, theme_mode: str = 'dark'
) -> None:
    import time

    _ = theme_mode
    now = time.time()
    spec = ide.create_spec(
        'Approve a spec once and let Dandy generate plans, run tasks sequentially with Sentinel, and validate all criteria.',
        name='Spec Auto-Execution Pipeline',
        mode='full',
    )
    spec.complete_zero_state(
        [
            'PlanningService chains incomplete plans automatically after Sentinel verification.',
            'Spec detail shows read-only Plans & Tasks above Timing with clickable deviation badges.',
        ]
    )
    ide.add_criterion('Approving a spec generates plans and immediately starts execution.', spec.id)
    ide.add_criterion('Follow-up plans from Criteria Validation run automatically.', spec.id)
    spec.mark_criterion_complete(0, True)
    spec.timing.mark_started(now - 145.0)

    plan_one = spec.add_plan(
        'Wire Approve-and-Go Orchestration',
        'Defer plan generation until Spec Approve and chain plans automatically.',
    )
    plan_one.checkpoint_sha = 'a1b2c3d4e5f67890'
    plan_one.sentinel_summary = 'All 42 unit & smoke checks passed'
    plan_one.timing.mark_started(now - 140.0)
    plan_one.timing.mark_completed(now - 73.0)
    task_one = plan_one.add_task('Add PlanningService.approve_spec and automatic plan chaining.')
    task_one.status = WorkStatus.COMPLETE
    task_two = plan_one.add_task('Auto-run Criteria Validation follow-up plans up to 3 rounds.')
    task_two.status = WorkStatus.COMPLETE
    plan_one.status = WorkStatus.COMPLETE

    plan_two = spec.add_plan(
        'Render Plans & Tasks Dropdown in Spec',
        'Display read-only plans and tasks above Timing with clickable deviations and checkpoint controls.',
    )
    plan_two.timing.mark_started(now - 70.0)
    task_three = plan_two.add_task('Add collapsible PLANS & TASKS section above TIMING.')
    task_three.status = WorkStatus.COMPLETE
    task_three.record_deviation(
        'Adjusted compact viewport header widths so Diff and Rollback never overlap the toggle label.'
    )
    task_four = plan_two.add_task('Wire live steering input and deviation review banner on Spec.')
    task_four.status = WorkStatus.IN_PROGRESS
    task_five = plan_two.add_task('Update visual matrix scenarios and verify PNG captures.')
    task_five.scouting = True
    plan_two.status = WorkStatus.IN_PROGRESS
    plan_two.add_steering_note('Keep chevron styling identical to the Timing dropdown.')

    spec.status = WorkStatus.IN_PROGRESS
    ide.planning._active_task = (spec.id, plan_two.id, task_four.id, 'live-spec-run')
    ide.select_spec(spec.id)
    ide.workspace.spec_plans_expanded = expanded
    ide.workspace.spec_timing_expanded = False
    ide.select_panel('spec')
    ide.set_spec_focus_area('detail')
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0


def _s293_spec_plans_dropdown_expanded_dark(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_spec_dropdown_execution(ide, expanded=True)
    ide.scroll_spec_detail(240)
    return RenderContext(ide=ide)


def _s294_spec_plans_dropdown_expanded_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_spec_dropdown_execution(ide, expanded=True, theme_mode='light')
    ide.scroll_spec_detail(240)
    return RenderContext(ide=ide)


def _s295_spec_plans_dropdown_compact_dark(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_spec_dropdown_execution(ide, expanded=True)
    ide.scroll_spec_detail(220)
    return RenderContext(ide=ide)


def _s296_spec_plans_dropdown_collapsed_dark(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_spec_dropdown_execution(ide, expanded=False)
    ide.workspace.spec_timing_expanded = True
    ide.scroll_spec_detail(220)
    return RenderContext(ide=ide)


def _seed_spec_with_tensions(ide: IdeService) -> str:
    spec = ide.create_spec(
        'Add a dedicated caching proxy layer in front of the SQLite workspace repository so every panel read bypasses disk I/O.',
        name='Workspace Read Cache Proxy',
        mode='full',
    )
    spec.complete_zero_state(
        [
            'SqliteStateRepository already runs WAL mode with incremental diff-aware row writes.',
            'WorkspaceApp keeps live domain state in memory; disk reads only happen on project load and flush.',
        ]
    )
    ide.add_criterion('Panel renders never block on SQLite disk reads.', spec.id)
    ide.add_criterion('Cache invalidation preserves lossless WAL persistence.', spec.id)
    spec.status = WorkStatus.REVIEWING
    t1 = spec.add_tension(
        kind='contradiction',
        claim=(
            'Adding a read-cache proxy contradicts the current architecture: IdeService already holds '
            'the canonical SpecificationLibrary in memory and never queries SQLite during frames.'
        ),
        evidence=(
            'ide://file/ide/dandy_ide/infrastructure/sqlite_state/codec.py — incremental writes only on flush',
            'ide://file/ide/dandy_ide/application/ide_service.py — _load_state runs once at project open',
        ),
        proposed_end_state=(
            'Instrument _flush_state write latency and debounce non-critical saves instead of adding a redundant read cache.'
        ),
        proposed_criteria=(
            'Record SQLite flush duration in Debug Inspector metrics.',
            'Coalesce rapid non-critical state saves with configurable debounce.',
        ),
    )
    spec.add_tension(
        kind='alien_angle',
        claim=(
            'Instead of caching serialized dicts, expose lazy SQLite cursors for archived specs '
            'and old Discover chat transcripts so cold startup stays O(active) even with 500+ chats.'
        ),
        evidence=(
            'ide://file/ide/dandy_ide/infrastructure/sqlite_state/codec.py — read_specifications supports archived=False',
        ),
    )
    ide.select_spec(spec.id)
    ide.select_panel('spec')
    ide.set_spec_focus_area('detail')
    ide.tick(1.0)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return t1.id


def _s297_spec_tension_banner_dark(root: Path) -> RenderContext:
    ide = _make_ide(root)
    _seed_spec_with_tensions(ide)
    return RenderContext(ide=ide)


def _s298_tension_inspector_dark(root: Path) -> RenderContext:
    ide = _make_ide(root)
    first_id = _seed_spec_with_tensions(ide)
    ide.inspect_spec_tension(first_id)
    return RenderContext(ide=ide)


def _s299_tension_inspector_light_compact(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    first_id = _seed_spec_with_tensions(ide)
    ide.inspect_spec_tension(first_id)
    return RenderContext(ide=ide)


def _s300_settings_intelligence_dark(root: Path) -> RenderContext:
    ide = _make_ide(root)
    ide.toggle_settings()
    ide.settings.open_group('intelligence')
    ide.tick(0.5)
    return RenderContext(ide=ide)


def _s301_autumn_breeze_squall_dark(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='dark')
    _seed_rich_workspace(ide, root)
    ide.settings.autumn_breeze = 'squall'
    ide.select_panel('spec')
    ide.set_spec_focus_area('detail')
    ide.tick(2.4)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


def _s302_autumn_breeze_gust_light(root: Path) -> RenderContext:
    ide = _make_ide(root, theme_mode='light')
    _seed_rich_workspace(ide, root)
    ide.settings.autumn_breeze = 'gust'
    ide.select_panel('explore')
    ide.explorer_open_file(str(root / 'dandy_ide' / 'infrastructure' / 'sound.py'))
    ide.tick(2.4)
    ide.notice = ''
    ide._notice_remaining = 0.0
    return RenderContext(ide=ide)


SCENARIOS: tuple[VisualScenario, ...] = (
    VisualScenario(
        '01_explore_tree_focus', 'Explore with Tree focused and row hover', _s01_explore_tree_focus
    ),
    VisualScenario(
        '02_explore_viewer_focus',
        'Explore with Viewer focused, indent guides, and progress',
        _s02_explore_viewer_focus,
    ),
    VisualScenario(
        '03_explore_filter_active',
        'Explore with active / search filter',
        _s03_explore_filter_active,
    ),
    VisualScenario(
        '04_explore_unreadable', 'Explore unreadable binary file message', _s04_explore_unreadable
    ),
    VisualScenario('05_spec_empty', 'Spec panel empty state', _s05_spec_empty),
    VisualScenario('06_spec_new_form', 'Spec panel new spec creation form', _s06_spec_new_form),
    VisualScenario(
        '07_spec_discovering', 'Spec panel Zero State analyzing scanner bar', _s07_spec_discovering
    ),
    VisualScenario(
        '08_spec_populated',
        'Spec panel populated with Zero State and criteria',
        _s08_spec_populated,
    ),
    VisualScenario(
        '09_plan_locked', 'Plan panel locked while Spec is incomplete', _s09_plan_locked
    ),
    VisualScenario('10_plan_new_form', 'Plan panel new plan creation form', _s10_plan_new_form),
    VisualScenario(
        '11_plan_populated',
        'Plan panel populated with momentum rails and deviation warning',
        _s11_plan_populated,
    ),
    VisualScenario('12_task_locked', 'Task panel locked with no plan selected', _s12_task_locked),
    VisualScenario(
        '13_task_live_running',
        'Task panel with active agent, live beacon, Halt, and deviations',
        _s13_task_live_running,
    ),
    VisualScenario(
        '14_task_completed', 'Task panel showing completed task and output', _s14_task_completed
    ),
    VisualScenario(
        '15_palette_empty_query',
        'Command Palette open with empty query and mixed badges',
        _s15_palette_empty_query,
    ),
    VisualScenario(
        '16_palette_filtered_matches',
        'Command Palette filtered with matched-char highlights',
        _s16_palette_filtered_matches,
    ),
    VisualScenario(
        '17_palette_no_matches', 'Command Palette empty search results', _s17_palette_no_matches
    ),
    VisualScenario(
        '18_palette_impact_pulse',
        'Post-execute impact halo, focus wash, and notice toast',
        _s18_palette_impact_pulse,
    ),
    VisualScenario(
        '19_connection_dropdown',
        'Top-bar Connection status dropdown open',
        _s19_connection_dropdown,
    ),
    VisualScenario(
        '20_settings_appearance',
        'Settings overlay with Appearance flyout open',
        _s20_settings_appearance,
    ),
    VisualScenario(
        '22_keymap_overlay', 'Keybindings overlay listing commands', _s22_keymap_overlay
    ),
    VisualScenario(
        '23_keymap_capturing',
        'Keybindings overlay actively capturing a rebind',
        _s23_keymap_capturing,
    ),
    VisualScenario(
        '25_light_explore_populated',
        'Light theme Explore + populated flanking panels',
        _s25_light_explore_populated,
    ),
    VisualScenario(
        '26_light_palette_overlay',
        'Light theme Command Palette over Plan panel',
        _s26_light_palette_overlay,
    ),
    VisualScenario(
        '27_crt_effect', 'CRT post-processing effect enabled', _s27_crt_effect, crt_effect=True
    ),
    VisualScenario(
        '28_hidpi_150_scale',
        'HiDPI 1.5x UI scale on Plan panel',
        _s28_hidpi_150_scale,
        size=(1920, 1200),
    ),
    VisualScenario(
        '29_compact_viewport',
        'Compact 1024x640 viewport on Task panel',
        _s29_compact_viewport,
        size=(1024, 640),
    ),
    VisualScenario(
        '30_task_errored',
        'Task panel showing errored task with error output and deviations',
        _s30_task_errored,
    ),
    VisualScenario(
        '31_explore_horizontal_scroll',
        'Explore viewer horizontally scrolled on long source lines with scrollbar and Col readout',
        _s31_explore_horizontal_scroll,
    ),
    VisualScenario(
        '32_console_expanded_empty',
        'Agent Console expanded in empty idle state below Explore panel',
        _s32_console_expanded_empty,
    ),
    VisualScenario(
        '33_console_live_stream',
        'Agent Console expanded with active live stream, badges, deviations, and Halt',
        _s33_console_live_stream,
    ),
    VisualScenario(
        '34_console_filtered_deviations',
        'Agent Console filtered to Deviations & Errors with accent rails',
        _s34_console_filtered_deviations,
    ),
    VisualScenario(
        '35_console_light_theme',
        'Light theme Agent Console verifying console_surface contrast and legibility',
        _s35_console_light_theme,
    ),
    VisualScenario(
        '36_console_compact_viewport',
        'Compact 1024x640 viewport with expanded Agent Console and zero overlaps',
        _s36_console_compact_viewport,
        size=(1024, 640),
    ),
    VisualScenario(
        '37_settings_app_controls',
        'Settings overlay with the Controls flyout declaring window chords and key repeat',
        _s37_settings_app_controls,
    ),
    VisualScenario(
        '38_settings_app_controls_repeat_off',
        'Controls flyout with key repeat off and a faster repeat speed',
        _s38_settings_app_controls_repeat_off,
    ),
    VisualScenario(
        '39_explore_git_changes_diff',
        'Explore Git Changes mode with staged/unstaged/untracked list and syntax-highlighted unified diff',
        _s39_explore_git_changes_diff,
    ),
    VisualScenario(
        '40_explore_git_changes_source_view',
        'Explore Git Changes mode toggled to full File source view',
        _s40_explore_git_changes_source_view,
    ),
    VisualScenario(
        '41_explore_git_changes_clean',
        'Explore Git Changes mode on a clean working tree',
        _s41_explore_git_changes_clean,
    ),
    VisualScenario(
        '42_explore_git_changes_light',
        'Light theme Explore Git Changes diff verifying contrast and diff tints',
        _s42_explore_git_changes_light,
    ),
    VisualScenario(
        '43_explore_git_changes_compact',
        'Compact 1024x640 viewport in Explore Git Changes mode with zero overlaps',
        _s43_explore_git_changes_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '44_explore_files_git_badges',
        'Explore Files mode showing Changes count badge, inline git status badges, and gutter change bars',
        _s44_explore_files_git_badges,
    ),
    VisualScenario(
        '46_explore_files_git_gutter_light',
        'Light theme Explore Files mode verifying git gutter added/modified bars and deletion markers',
        _s46_explore_files_git_gutter_light,
    ),
    VisualScenario(
        '45_explore_svg_icons_light_hidpi',
        'Light theme 1.5x HiDPI Explore verifying SVG file, panel, and top-bar icons',
        _s45_explore_svg_icons_light_hidpi,
        size=(1920, 1200),
    ),
    VisualScenario(
        '47_deviation_inspector_long_text',
        'Deviation Inspector modal displaying multi-paragraph scrollable deviation text over Task panel',
        _s47_deviation_inspector_long_text,
    ),
    VisualScenario(
        '48_deviation_inspector_light_compact',
        'Light theme compact 1024x640 Deviation Inspector scrolled on an acknowledged deviation',
        _s48_deviation_inspector_light_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '49_panel_vertical_alignment_light',
        'Light theme multi-spec, multi-plan, multi-task alignment across Spec INFO, Plan FULL, and Task INFO',
        _s49_panel_vertical_alignment_light,
    ),
    VisualScenario(
        '50_panel_vertical_alignment_spec_compact',
        'Compact 1024x640 multi-spec Spec FULL aligned row-for-row with Plan INFO',
        _s50_panel_vertical_alignment_spec_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '51_explore_image_preview_png',
        'Explore PNG image preview on checkerboard backdrop with metadata and zoom controls',
        _s51_explore_image_preview_png,
    ),
    VisualScenario(
        '52_explore_image_preview_zoom_light',
        'Light theme zoomed white PNG image preview on dark inspection mat with pan indicators',
        _s52_explore_image_preview_zoom_light,
    ),
    VisualScenario(
        '53_explore_image_preview_svg',
        'Explore SVG vector image preview with crisp scaling and Source toggle',
        _s53_explore_image_preview_svg,
    ),
    VisualScenario(
        '54_explore_image_preview_compact',
        'Compact 1024x640 Explore image preview verifying zero header control overlaps',
        _s54_explore_image_preview_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '55_text_editor_mid_cursor_wrapped',
        'Plan panel wrapped text editor with caret positioned mid-buffer',
        _s55_text_editor_mid_cursor_wrapped,
    ),
    VisualScenario(
        '56_text_editor_scrolled_field_light',
        'Light theme single-line task editor scrolled horizontally to keep caret visible',
        _s56_text_editor_scrolled_field_light,
    ),
    VisualScenario(
        '57_explore_compact_recent_files',
        'Compact Explore panel showing up to 30 recent files with active indicator, icons, and hover',
        _s57_explore_compact_recent_files,
    ),
    VisualScenario(
        '58_explore_compact_recent_scrolled_light',
        'Light theme compact 1024x640 Explore recent files scrolled with scrollbar indicator',
        _s58_explore_compact_recent_scrolled_light,
        size=(1024, 640),
    ),
    VisualScenario(
        '59_explore_compact_recent_empty',
        'Compact Explore panel empty state when no recent files are open',
        _s59_explore_compact_recent_empty,
    ),
    VisualScenario(
        '60_spec_archived_inline',
        'Dark theme Spec FULL with active and archived specs inline showing preserved status and Restore button',
        _s60_spec_archived_inline,
    ),
    VisualScenario(
        '61_spec_all_archived_hidden',
        'Dark theme Spec FULL when all specs are archived and hidden behind header Archived toggle',
        _s61_spec_all_archived_hidden,
    ),
    VisualScenario(
        '62_plan_archived_inline_light',
        'Light theme Plan FULL showing inline archived plan with preserved Complete status and Restore action',
        _s62_plan_archived_inline_light,
    ),
    VisualScenario(
        '63_task_archived_inline',
        'Dark theme Task FULL with archived task inline preserving status, output, and deviations',
        _s63_task_archived_inline,
    ),
    VisualScenario(
        '64_plan_toolbar_compact',
        'Compact 1024x640 Plan FULL toolbar with Archived header toggle verifying zero button overlap',
        _s64_plan_toolbar_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '65_system_pressure_dropdown_nominal',
        'Dark theme System Pressure dropdown open at nominal green load with CPU, Memory, Network, and Agent stats',
        _s65_system_pressure_dropdown_nominal,
    ),
    VisualScenario(
        '66_system_pressure_dropdown_high_active',
        'Dark theme System Pressure dropdown at high red load with active spinning indicator and MB/s network',
        _s66_system_pressure_dropdown_high_active,
    ),
    VisualScenario(
        '67_system_pressure_dropdown_light_compact',
        'Light theme compact 1024x640 System Pressure dropdown at moderate amber load',
        _s67_system_pressure_dropdown_light_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '68_explore_compact_recent_changes',
        'Dark theme compact Explore panel in Changes mode showing Recent Changes with status badges and active stripe',
        _s68_explore_compact_recent_changes,
    ),
    VisualScenario(
        '69_explore_compact_recent_changes_empty_light',
        'Light theme compact Explore panel in Changes mode when no recent changes exist',
        _s69_explore_compact_recent_changes_empty_light,
    ),
    VisualScenario(
        '70_spec_scrollable_overflow',
        'Dark theme Spec panel with overflowing End State and Zero State boxes scrolled with visible scrollbars',
        _s70_spec_scrollable_overflow,
    ),
    VisualScenario(
        '71_spec_scrollable_overflow_light',
        'Light theme Spec panel with overflowing End State and Zero State boxes scrolled cleanly',
        _s71_spec_scrollable_overflow_light,
    ),
    VisualScenario(
        '72_discover_full_with_links',
        'Dark theme Discover FULL with running/unread chats and clickable IdeLink chips',
        _s72_discover_full_with_links,
    ),
    VisualScenario(
        '73_discover_compact_light',
        'Light theme Discover COMPACT showing recent chats with running and unread status indicators',
        _s73_discover_compact_light,
    ),
    VisualScenario(
        '74_plan_unified_countdown_steering',
        'Dark theme unified Plan FULL with 5s approval countdown, integrated tasks, deviation banner, and live steering bar',
        _s74_plan_unified_countdown_steering,
    ),
    VisualScenario(
        '75_spec_criteria_validated_compact',
        'Light theme compact 1024x640 Spec FULL with validated criteria checkmarks and validating indicator',
        _s75_spec_criteria_validated_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '76_discover_long_chat_auto_scrolled',
        'Dark theme Discover FULL with overflowing conversation auto-scrolled to latest message and proportional scrollbar',
        _s76_discover_long_chat_auto_scrolled,
    ),
    VisualScenario(
        '77_discover_markdown_code_dark',
        'Dark theme Discover FULL with Markdown headings, bold/italic/strikethrough, inline code, checklist, quote, inline links, and Explore-rendered code block',
        _s77_discover_markdown_code_dark,
    ),
    VisualScenario(
        '78_discover_markdown_code_light',
        'Light theme Discover FULL with Markdown formatting and Explore-rendered code block verifying light contrast',
        _s78_discover_markdown_code_light,
    ),
    VisualScenario(
        '79_discover_markdown_tables_compact',
        'Compact 1024x640 Dark theme Discover FULL with Markdown pipe table, ordered/nested list, rule, and scrolled code blocks',
        _s79_discover_markdown_tables_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '80_discover_compact_breathing_dark',
        'Dark theme Discover COMPACT showing 3-frame breathing dot on running chat at peak inhale frame',
        _s80_discover_compact_breathing_dark,
    ),
    VisualScenario(
        '81_spec_pre_plan_editable',
        'Dark theme Spec FULL before plans exist showing Remake button, editable Spec Name & End State, and Zero State Regenerate button',
        _s81_spec_pre_plan_editable,
    ),
    VisualScenario(
        '82_spec_editing_end_state',
        'Dark theme Spec FULL actively editing End State inline with live caret and accent border',
        _s82_spec_editing_end_state,
    ),
    VisualScenario(
        '83_spec_editing_name_light_compact',
        'Light theme compact 1024x640 Spec FULL editing Spec Name inline with Remake, Generate Plans, and Regenerate buttons',
        _s83_spec_editing_name_light_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '84_spec_remake_prefilled',
        'Dark theme New Spec form pre-filled via Remake with multiline End State and optional Spec Name',
        _s84_spec_remake_prefilled,
    ),
    VisualScenario(
        '85_discover_full_thinking_animation',
        'Dark theme Discover FULL showing compact rounded thinking pill with 4-dot playful wave',
        _s85_discover_full_thinking_animation,
    ),
    VisualScenario(
        '86_settings_light',
        'Light theme single-card Settings modal with left category column and Appearance controls',
        _s86_settings_light,
    ),
    VisualScenario(
        '87_settings_scrollable_overflow',
        'Dark theme single-card Settings modal with 12 overflowing settings scrolled partway down and proportional scrollbar',
        _s87_settings_scrollable_overflow,
    ),
    VisualScenario(
        '88_settings_compact_viewport',
        'Compact 1024x640 Dark theme single-card Settings modal showing Controls category',
        _s88_settings_compact_viewport,
        size=(1024, 640),
    ),
    VisualScenario(
        '89_settings_typography',
        'Dark theme Settings modal showing Typography category with Interface/Code font family and size controls',
        _s89_settings_typography,
    ),
    VisualScenario(
        '90_settings_typography_light',
        'Light theme Settings modal on Typography category with custom System Sans interface and 15px System Mono code font',
        _s90_settings_typography_light,
    ),
    VisualScenario(
        '91_typography_custom_code_font',
        'Dark theme Explore panel demonstrating custom 16px System Serif code font alongside 13px Iosevka Mono interface chrome',
        _s91_typography_custom_code_font,
    ),
    VisualScenario(
        '92_discover_full_thinking_light',
        'Light theme Discover FULL showing compact rounded thinking pill with 4-dot playful wave and running sidebar dot',
        _s92_discover_full_thinking_light,
    ),
    VisualScenario(
        '93_explore_tree_git_colors_dark',
        'Dark theme Explore file tree showing git status colors directly on files and ancestor folders without side git icons',
        _s93_explore_tree_git_colors_dark,
    ),
    VisualScenario(
        '94_explore_tree_git_colors_light',
        'Light theme Explore file tree showing git status colors directly on files and ancestor folders without side git icons',
        _s94_explore_tree_git_colors_light,
    ),
    VisualScenario(
        '95_explore_compact_changes_footer_hover',
        'Dark theme Explore COMPACT showing hovered Changes hint footer with 130 count aligned to focused panel footer',
        _s95_explore_compact_changes_footer_hover,
    ),
    VisualScenario(
        '96_project_dropdown_dark',
        'Dark theme project title dropdown menu with Reset Workspace action',
        _s96_project_dropdown_dark,
    ),
    VisualScenario(
        '97_project_dropdown_confirm_dark',
        'Dark theme project title dropdown menu showing Reset Workspace confirmation with Cancel and Confirm Reset',
        _s97_project_dropdown_confirm_dark,
    ),
    VisualScenario(
        '98_project_dropdown_confirm_light_compact',
        'Light theme compact 1024x640 project title dropdown confirmation state',
        _s98_project_dropdown_confirm_light_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '99_discover_chat_populated',
        'Discover chat populated with 3 assistant messages mixing headings, code blocks, lists, quotes, and paragraphs',
        _s99_discover_chat_populated,
    ),
    VisualScenario(
        '100_changes_mode_async',
        'Explore Changes mode populated asynchronously via background worker poll, with a stale in-flight result discarded by the sequence guard',
        _s100_changes_mode_async,
    ),
    VisualScenario(
        '101_plan_tasks_focused_output',
        'Plan panel with left sidebar + right detail, Tasks zone focused (2px accent rail), and inline task output preview',
        _s101_plan_tasks_focused_output,
    ),
    VisualScenario(
        '102_plan_steering_notes_queued',
        'Plan panel showing contextual steering input with queued steering notes displayed inline',
        _s102_plan_steering_notes_queued,
    ),
    VisualScenario(
        '103_spec_detail_focused_light',
        'Light theme Spec panel with document-first detail focused, 36px sub-header, and Plans -> bridge',
        _s103_spec_detail_focused_light,
    ),
    VisualScenario(
        '104_deviation_inspector_slide_transition',
        'Deviation inspector mid-slide after acknowledging a deviation: outgoing approved card sliding left while next unacknowledged card enters from right',
        _s104_deviation_inspector_slide_transition,
    ),
    VisualScenario(
        '105_spec_new_mode_toggle_dark',
        'Dark theme New Specification form showing Auto | Quick | Full mode toggle selected on Quick',
        _s105_spec_new_mode_toggle_dark,
    ),
    VisualScenario(
        '106_spec_quick_approved_dark',
        'Dark theme Quick Spec detail view with Quick badge, Convert to Full button, classification reason, and auto-approved plan countdown',
        _s106_spec_quick_approved_dark,
    ),
    VisualScenario(
        '107_spec_quick_approved_light_compact',
        'Light theme compact 1024x640 Quick Spec detail view',
        _s107_spec_quick_approved_light_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '108_spec_classifying_dark',
        'Dark theme Spec detail view showing classifying scope animation while auto-detecting Quick vs Full',
        _s108_spec_classifying_dark,
    ),
    VisualScenario(
        '109_git_branch_dropdown_dark',
        'Dark theme top bar Branch & Sync dropdown with ahead/behind pill, Fetch/Pull/Push, filter, branches, new branch, and Stash controls',
        _s109_git_branch_dropdown_dark,
    ),
    VisualScenario(
        '110_git_branch_stash_confirm_light_compact',
        'Light theme compact 1024x640 Branch dropdown showing 2-step Stash & Switch confirmation',
        _s110_git_branch_stash_confirm_light_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '111_explore_changes_commit_box_dark',
        'Dark theme Explore Changes with anchored commit box, AI sparkle draft button, Undo, section +/- buttons, and hunk controls',
        _s111_explore_changes_commit_box_dark,
    ),
    VisualScenario(
        '112_explore_changes_discard_confirm_light',
        'Light theme Explore Changes showing 2-step inline Discard confirmation banner above commit box',
        _s112_explore_changes_discard_confirm_light,
    ),
    VisualScenario(
        '113_explore_git_history_dark',
        'Dark theme Explore History mode showing commit list with unpushed indicators and commit diff header',
        _s113_explore_git_history_dark,
    ),
    VisualScenario(
        '114_palette_category_filtered_scrolled',
        'Dark theme Command Palette filtered to Commands and scrolled past page 1 showing scrollbar and shortcut keycaps',
        _s114_palette_category_filtered_scrolled,
    ),
    VisualScenario(
        '115_palette_compact_viewport',
        'Light theme compact 1024x640 Command Palette filtered to Files verifying chip bar, rows, and footer fit',
        _s115_palette_compact_viewport,
        size=(1024, 640),
    ),
    VisualScenario(
        '116_side_panel_footers_active_dark',
        'Dark theme Explore FULL with Discover COMPACT (Thinking), Spec INFO (Validating), and Plan COMPACT (Running) bottom hint bars',
        _s116_side_panel_footers_active_dark,
    ),
    VisualScenario(
        '117_side_panel_footers_light_compact',
        'Light theme compact 1024x640 verifying side panel hint bars across Discover (New reply), Spec (Criteria), and Plan (Deviations)',
        _s117_side_panel_footers_light_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '118_side_panel_footers_aligned_strip_dark',
        'Dark theme Plan FULL showing aligned 4-panel bottom strip across Explore (Changes), Discover (Chats), Spec (Criteria), and Plan hotkeys',
        _s118_side_panel_footers_aligned_strip_dark,
    ),
    VisualScenario(
        '119_agent_console_halted_resume_dark',
        'Dark theme expanded Agent Console and Plan panel after halting, showing Resume buttons in both surfaces',
        _s119_agent_console_halted_resume_dark,
    ),
    VisualScenario(
        '120_agent_console_halted_resume_light_compact',
        'Light theme compact 1024x640 collapsed Agent Console and Plan panel showing Resume button after halting',
        _s120_agent_console_halted_resume_light_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '121_spec_new_form_friendly_light_compact',
        'Light theme compact 1024x640 New Spec form showing friendly multi-input prompt, placeholder, and mode hints',
        _s121_spec_new_form_friendly_light_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '122_spec_questions_banner_dark',
        'Dark theme Spec panel with unanswered Spec Questions banner, ? 2Q badge, and header ask button',
        _s122_spec_questions_banner_dark,
    ),
    VisualScenario(
        '123_question_inspector_unanswered_dark',
        'Dark theme Spec Question Inspector modal with question context, numbered options, custom answer field, and footer actions',
        _s123_question_inspector_unanswered_dark,
    ),
    VisualScenario(
        '124_question_inspector_answered_light_compact',
        'Light theme compact 1024x640 Spec Question Inspector showing an answered decision with checked option',
        _s124_question_inspector_answered_light_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '125_theme_cyan_light',
        'Cyan Light theme showcasing JetBrains-inspired cool surfaces, signature cyan selection, syntax highlighting, and git tree colors',
        _s125_theme_cyan_light,
    ),
    VisualScenario(
        '126_theme_one_dark',
        'One Dark theme showcasing Atom One Dark surfaces, syntax highlighting, git colors, and status accents',
        _s126_theme_one_dark,
    ),
    VisualScenario(
        '127_theme_rose_pine',
        'Rose Pine theme showcasing Rosé Pine base/surface/overlay tones, rose/foam/gold/iris accents, and syntax highlighting',
        _s127_theme_rose_pine,
    ),
    VisualScenario(
        '128_explore_find_and_selection_dark',
        'Dark theme Explore FULL with docked In-File Find bar, highlighted matches, line selection, and Reloaded badge',
        _s128_explore_find_and_selection_dark,
    ),
    VisualScenario(
        '129_repo_search_modal_dark',
        'Dark theme Project-Wide Content Search modal (Ctrl+Shift+F) showing cross-file matches and selection stripe',
        _s129_repo_search_modal_dark,
    ),
    VisualScenario(
        '130_explore_goto_line_light_compact',
        'Light theme compact 1024x640 Explore FULL with docked Go-to-Line bar',
        _s130_explore_goto_line_light_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '131_plan_checkpoint_rollback_dark',
        'Dark theme Plan FULL showing checkpoint Diff/Rollback buttons and armed 2-step Confirm Rollback banner',
        _s131_plan_checkpoint_rollback_dark,
    ),
    VisualScenario(
        '132_project_switcher_dropdown_dark',
        'Dark theme Top-Bar Project Dropdown with Recent Projects switcher, Open folder path field, and Reset Workspace',
        _s132_project_switcher_dropdown_dark,
    ),
    VisualScenario(
        '133_connection_setup_form_light_compact',
        'Light theme compact 1024x640 Connection Dropdown in Edit Setup mode showing Host, masked API Key, and model fields',
        _s133_connection_setup_form_light_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '134_explore_hidden_and_gitignored_dark',
        'Dark theme Explore file tree showing hidden dot-folders/files with gitignored items muted',
        _s134_explore_hidden_and_gitignored_dark,
    ),
    VisualScenario(
        '135_explore_hidden_and_gitignored_light',
        'Light theme Explore file tree showing hidden dot-folders/files with gitignored items muted',
        _s135_explore_hidden_and_gitignored_light,
    ),
    VisualScenario(
        '136_discover_clickable_file_line_links_dark',
        'Dark theme Discover chat with clickable inline-code, plain-text, and markdown file:line references',
        _s136_discover_clickable_file_line_links_dark,
    ),
    VisualScenario(
        '137_plan_attention_deviations_dark',
        'Dark theme Plan FULL showing Attention status, amber Review CTA, amber progress rail, and Spec Attention indicator for finished plan awaiting deviation approval',
        _s137_plan_attention_deviations_dark,
    ),
    VisualScenario(
        '138_plan_attention_deviations_light_compact',
        'Light theme compact 1024x640 Plan FULL showing Attention status, Review button, and Spec Attention indicator',
        _s138_plan_attention_deviations_light_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '139_discover_chat_focus_border_dark',
        'Dark theme Discover FULL with chat display area focused showing theme primary bold header border',
        _s139_discover_chat_focus_border_dark,
    ),
    VisualScenario(
        '140_question_inspector_slide_transition',
        'Dark theme Question Inspector mid-slide transition with blended rounded border and gliding header segment bar',
        _s140_question_inspector_slide_transition,
    ),
    VisualScenario(
        '141_typography_inter_jetbrains_mono_dark',
        'Dark theme Settings Typography + Explore code showcasing bundled Inter interface font and JetBrains Mono code font',
        _s141_typography_inter_jetbrains_mono_dark,
    ),
    VisualScenario(
        '142_typography_ibm_plex_pairing_light',
        'Light theme Discover chat showcasing bundled IBM Plex Sans interface/prose paired with IBM Plex Mono code blocks',
        _s142_typography_ibm_plex_pairing_light,
    ),
    VisualScenario(
        '143_settings_performance_dark',
        'Dark theme Settings modal on Performance tab showing Auto detected 144 fps frame rate',
        _s143_settings_performance_dark,
    ),
    VisualScenario(
        '144_settings_performance_light_compact',
        'Light theme compact 1024x640 Settings modal on Performance tab showing Unlimited frame rate',
        _s144_settings_performance_light_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '145_plan_pit_crew_active_dark',
        'Dark theme Plan FULL showing active Builder task alongside Scouted and Scouting upcoming task cues',
        _s145_plan_pit_crew_active_dark,
    ),
    VisualScenario(
        '146_plan_sentinel_verifying_light_compact',
        'Light theme compact 1024x640 Plan FULL showing Sentinel Verifying status badge after tasks complete',
        _s146_plan_sentinel_verifying_light_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '147_spec_quick_discovery_context_dark',
        'Dark theme Quick Spec FULL showing Discovery Context section and Open Chat link carried from Discover',
        _s147_spec_quick_discovery_context_dark,
    ),
    VisualScenario(
        '148_spec_full_discovery_context_light_compact',
        'Light theme compact 1024x640 Full Spec FULL showing Discovery Context, Open Chat link, Zero State, and Criteria',
        _s148_spec_full_discovery_context_light_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '149_spec_validating_light',
        'Light theme Spec FULL in criteria validation phase showing Validating list row, Validating status pill, and animated sweep bar',
        _s149_spec_validating_light,
    ),
    VisualScenario(
        '150_spec_priority_and_completed_divider_dark',
        'Dark theme Spec FULL showing newest-at-top queue, Ctrl+Up/Down hover reorder controls, and COMPLETED section divider',
        _s150_spec_priority_and_completed_divider_dark,
    ),
    VisualScenario(
        '151_spec_completed_divider_light_compact',
        'Light theme compact 1024x640 Plan FULL with Spec INFO showing COMPLETED divider aligned with Plan rows',
        _s151_spec_completed_divider_light_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '152_spec_revalidate_criteria_dark',
        'Dark theme Spec FULL with all plans complete and outstanding criteria showing Attention status, Validate button, and v validate hint',
        _s152_spec_revalidate_criteria_dark,
    ),
    VisualScenario(
        '153_plan_wrapped_tasks_dark',
        'Dark theme Plan FULL showing full multi-line wrapped task instructions with top-aligned status badges and no bottom preview box',
        _s153_plan_wrapped_tasks_dark,
    ),
    VisualScenario(
        '154_plan_wrapped_tasks_light_compact',
        'Light theme compact 1024x640 Plan FULL showing full multi-line wrapped tasks with scrollbar and aligned pills',
        _s154_plan_wrapped_tasks_light_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '155_spec_wrapped_criteria_dark',
        'Dark theme Spec FULL showing full multi-line wrapped criteria with top-aligned icons and vertical scroll',
        _s155_spec_wrapped_criteria_dark,
    ),
    VisualScenario(
        '156_spec_wrapped_criteria_light_compact',
        'Light theme compact 1024x640 Spec FULL showing multi-line wrapped criteria overflowing cleanly with vertical scrollbar',
        _s156_spec_wrapped_criteria_light_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '157_question_inspector_typing_multiline_dark',
        'Dark theme Question Inspector with inline choices highlighted for typed combination answer in taller multiline input box',
        _s157_question_inspector_typing_multiline_dark,
    ),
    VisualScenario(
        '158_spec_followup_question_check_dark',
        'Dark theme Spec FULL after answering questions showing accent Checking answers for follow-up questions banner and Asking list status',
        _s158_spec_followup_question_check_dark,
    ),
    VisualScenario(
        '159_discover_thinking_extended_dark',
        'Dark theme Discover FULL showing frameless thinking sparkles grown at 10px/sec after 45s',
        _s159_discover_thinking_extended_dark,
    ),
    VisualScenario(
        '160_discover_thinking_extended_light',
        'Light theme Discover FULL showing frameless thinking sparkles clamped cleanly at panel right edge',
        _s160_discover_thinking_extended_light,
    ),
    VisualScenario(
        '161_console_collapsed_pulse_dark',
        'Dark theme collapsed Agent Console pulsing with focused panel titlebar background color',
        _s161_console_collapsed_pulse_dark,
    ),
    VisualScenario(
        '162_console_collapsed_pulse_light',
        'Light theme collapsed Agent Console pulsing with focused panel titlebar background color on error entry',
        _s162_console_collapsed_pulse_light,
    ),
    VisualScenario(
        '163_settings_effects_rain_normal_dark',
        'Dark theme Settings modal on new Effects tab with Rain Effect set to Normal and splashes hitting modal and UI ledges',
        _s163_settings_effects_rain_normal_dark,
    ),
    VisualScenario(
        '164_rain_effect_storm_dark',
        'Dark theme Spec FULL with Rain Effect set to Storm showing slanted rain streaks, UI ledge splashes, and subtle storm mist',
        _s164_rain_effect_storm_dark,
    ),
    VisualScenario(
        '165_rain_effect_heavy_light_compact',
        'Light theme compact 1024x640 Explore FULL with Rain Effect set to Heavy showing crisp slate-blue rain and ledge splashes over code',
        _s165_rain_effect_heavy_light_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '166_settings_effects_menu_dark',
        'Dark theme Settings modal on Effects tab showing all 6 effects (Tube TV, Rain Effect, Desk Moths, Water Caustics, Blueprint, Koi Pond)',
        _s166_settings_effects_menu_dark,
    ),
    VisualScenario(
        '167_tube_tv_vintage_dark',
        'Dark theme Plan FULL with Tube TV Vintage showing rounded glass TV bezel, convex barrel distortion, scanlines, and phosphor glow',
        _s167_tube_tv_vintage_dark,
    ),
    VisualScenario(
        '168_desk_moths_flock_dark',
        'Dark theme Spec FULL with Desk Moths Flock fluttering around cursor with animated wings and golden dust motes',
        _s168_desk_moths_flock_dark,
    ),
    VisualScenario(
        '169_water_caustics_lagoon_dark',
        'Dark theme Explore FULL with Water Caustics Lagoon showing sunlit caustic light webs and rising micro-bubbles over code',
        _s169_water_caustics_lagoon_dark,
    ),
    VisualScenario(
        '170_blueprint_classic_dark',
        'Dark theme Spec FULL with Blueprint Classic transforming the IDE into a Prussian-blue cyanotype schematic with drafting grid',
        _s170_blueprint_classic_dark,
    ),
    VisualScenario(
        '171_blueprint_vellum_light',
        'Light theme Explore FULL with Blueprint Vellum transforming the IDE into warm architectural drafting parchment',
        _s171_blueprint_vellum_light,
    ),
    VisualScenario(
        '172_koi_pond_lively_dark',
        'Dark theme Spec FULL with Koi Pond Lively and Water Caustics Gentle showing articulated calico koi gliding beneath the UI',
        _s172_koi_pond_lively_dark,
    ),
    VisualScenario(
        '173_rain_effect_discover_bubbles_dark',
        'Dark theme Discover FULL with Rain Effect Storm showing rain streaks colliding and splashing on top of user request chat bubbles',
        _s173_rain_effect_discover_bubbles_dark,
    ),
    VisualScenario(
        '174_universal_copy_explore_char_selection_dark',
        'Dark theme Explore FULL showing character-level multi-line selection highlight, viewer header copy icon, and copied toast notice',
        _s174_universal_copy_explore_char_selection_dark,
    ),
    VisualScenario(
        '175_universal_copy_explore_diff_selection_light',
        'Light theme Explore Changes Diff showing character selection across diff lines and header copy icon',
        _s175_universal_copy_explore_diff_selection_light,
    ),
    VisualScenario(
        '176_universal_copy_console_selection_dark',
        'Dark theme expanded Agent Console showing character selection on an error message and header Copy icon button',
        _s176_universal_copy_console_selection_dark,
    ),
    VisualScenario(
        '177_universal_copy_discover_code_blocks_dark',
        'Dark theme Discover FULL showing fenced code block header copy button and chat header transcript copy button',
        _s177_universal_copy_discover_code_blocks_dark,
    ),
    VisualScenario(
        '178_universal_copy_spec_plan_headers_light_compact',
        'Light theme compact viewport Spec FULL showing section copy icons cleanly aligned beside Regenerate and Validate',
        _s178_universal_copy_spec_plan_headers_light_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '179_universal_copy_deviation_modal_dark',
        'Dark theme Deviation Inspector modal showing header copy icon beside Close button cleanly separated from title',
        _s179_universal_copy_deviation_modal_dark,
    ),
    VisualScenario(
        '180_retro_neon_outrun_dark',
        'Dark theme Explore FULL with Retro Neon Outrun showing sliced sunset sun, wireframe mountains, perspective racing grid, light-cycle trails, and chasing laser focus border',
        _s180_retro_neon_outrun_dark,
    ),
    VisualScenario(
        '181_retro_neon_cyberpunk_dark',
        'Dark theme Spec FULL with Retro Neon Cyberpunk showing Neo-Tokyo skyline towers, dual cyan/magenta highway grid, holographic scan-sweep, and focused panel laser perimeter',
        _s181_retro_neon_cyberpunk_dark,
    ),
    VisualScenario(
        '182_retro_neon_arcade_light',
        'Light theme Explore FULL with Retro Neon Arcade showing pastel vaporwave synthwave sunset, grid, and focused panel laser border',
        _s182_retro_neon_arcade_light,
    ),
    VisualScenario(
        '183_settings_dropdown_theme_dark',
        'Dark theme Settings Appearance tab with Theme dropdown open and toggle switches',
        _s183_settings_dropdown_theme_dark,
    ),
    VisualScenario(
        '184_settings_dropdown_theme_light',
        'Light theme Settings Appearance tab with Theme dropdown open and toggle switches',
        _s184_settings_dropdown_theme_light,
    ),
    VisualScenario(
        '185_settings_dropdown_fonts_scrollable_dark',
        'Dark theme Settings Typography tab with scrollable 10-font Interface Font dropdown open',
        _s185_settings_dropdown_fonts_scrollable_dark,
    ),
    VisualScenario(
        '186_spec_generating_plans_dark',
        'Dark theme Spec FULL and Plan INFO showing live animated drafting button, spinner, shimmer bar, and Drafting footer while generating plans',
        _s186_spec_generating_plans_dark,
    ),
    VisualScenario(
        '187_spec_generating_plans_light',
        'Light theme Spec FULL and Plan INFO showing live animated drafting state while generating plans',
        _s187_spec_generating_plans_light,
    ),
    VisualScenario(
        '188_plan_full_generating_plans_dark',
        'Dark theme Plan FULL showing live generating plans spinner and shimmer bar while plans draft in background',
        _s188_plan_full_generating_plans_dark,
    ),
    VisualScenario(
        '189_spec_empty_criteria_suggest_dark',
        'Dark theme Spec FULL with Zero State ready and 0 criteria showing accented Suggest button and next-step guidance',
        _s189_spec_empty_criteria_suggest_dark,
    ),
    VisualScenario(
        '190_spec_suggesting_criteria_dark',
        'Dark theme Spec FULL actively drafting suggested completion criteria with Drafting button and progress sweep bar',
        _s190_spec_suggesting_criteria_dark,
    ),
    VisualScenario(
        '191_spec_empty_criteria_suggest_light_compact',
        'Light theme compact 1024x640 Spec FULL showing Suggest criteria button and empty-state guidance cleanly aligned',
        _s191_spec_empty_criteria_suggest_light_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '192_deviation_inspector_acknowledged_unack_dark',
        'Dark theme Deviation Inspector on an acknowledged deviation showing crisp SVG close icon and Unacknowledge action button',
        _s192_deviation_inspector_acknowledged_unack_dark,
    ),
    VisualScenario(
        '193_settings_sounds_dark',
        'Dark theme Settings Sounds tab showing All Sounds master toggle, per-sound Play demo buttons with hover state, and individual toggles',
        _s193_settings_sounds_dark,
    ),
    VisualScenario(
        '194_settings_sounds_light',
        'Light theme Settings Sounds tab verifying Play demo button contrast, icons, and individual sound toggles',
        _s194_settings_sounds_light,
    ),
    VisualScenario(
        '195_settings_sounds_muted_dark',
        'Dark theme compact 1024x640 Settings Sounds tab with All Sounds toggled off dimming per-sound Play buttons and switches',
        _s195_settings_sounds_muted_dark,
        size=(1024, 640),
    ),
    VisualScenario(
        '196_palette_commands_shortcut_dark',
        'Dark theme Command Palette opened directly on Cmds via Ctrl+Shift+P showing updated Tab / Ctrl+P filter footer hint',
        _s196_palette_commands_shortcut_dark,
    ),
    VisualScenario(
        '197_spec_scrollbar_hovered_dark',
        'Dark theme Spec FULL with hovered criteria scrollbar using unified theme.accent instead of orange panel_spec',
        _s197_spec_scrollbar_hovered_dark,
    ),
    VisualScenario(
        '198_plan_scrollbar_hovered_light',
        'Light theme Plan FULL with hovered tasks scrollbar using unified theme.accent instead of purple panel_plan',
        _s198_plan_scrollbar_hovered_light,
    ),
    VisualScenario(
        '199_settings_app_controls_scroll_speed_light',
        'Light theme Settings Controls showing Scroll Speed segmented control set to Fast',
        _s199_settings_app_controls_scroll_speed_light,
    ),
    VisualScenario(
        '200_quick_edit_active_dirty_dark',
        'Dark theme Explore FULL in Quick Edit mode showing dirty dot, active-line highlight, cursor caret, Save/Done buttons, and edit hints',
        _s200_quick_edit_active_dirty_dark,
    ),
    VisualScenario(
        '201_quick_edit_unsaved_guard_light_compact',
        'Light theme compact viewport Explore FULL showing inline Unsaved changes guard bar (Save, Discard, Cancel)',
        _s201_quick_edit_unsaved_guard_light_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '202_quick_edit_disk_conflict_dark',
        'Dark theme Explore FULL showing inline File changed on disk conflict bar (Reload, Keep Mine) protecting dirty edits',
        _s202_quick_edit_disk_conflict_dark,
    ),
    VisualScenario(
        '203_quick_edit_laser_cursor_glide_dark',
        'Dark theme Explore Quick Edit capturing the luminous diagonal laser-sliding cursor trail mid-glide',
        _s203_quick_edit_laser_cursor_glide_dark,
    ),
    VisualScenario(
        '204_quick_edit_laser_cursor_glide_light',
        'Light theme Explore Quick Edit capturing the horizontal laser-sliding cursor trail mid-glide',
        _s204_quick_edit_laser_cursor_glide_light,
    ),
    VisualScenario(
        '205_discover_empty_dark',
        'Dark theme Discover FULL empty state showing concise No Chats Yet sidebar label',
        _s205_discover_empty_dark,
    ),
    VisualScenario(
        '206_settings_notifications_dark',
        'Dark theme Settings Notifications category showing Desktop Notifications toggle, Deliver When dropdown, and per-event test buttons',
        _s206_settings_notifications_dark,
    ),
    VisualScenario(
        '207_settings_notifications_light',
        'Light theme Settings Notifications category showing Desktop Notifications toggle, Deliver When dropdown, and per-event test buttons',
        _s207_settings_notifications_light,
    ),
    VisualScenario(
        '208_synapse_pulse_dark',
        'Dark theme Synapse pulse mode firing theme-accent laser jumps across panels with photon heads and landing ripples',
        _s208_synapse_pulse_dark,
    ),
    VisualScenario(
        '209_synapse_circuit_light',
        'Light theme Synapse circuit mode routing 45-degree chamfered theme-accent laser hops across panels',
        _s209_synapse_circuit_light,
    ),
    VisualScenario(
        '210_synapse_surge_rose_pine',
        'Rose Pine theme Synapse surge mode firing multi-filament rose-accent arcs and landing spark bursts',
        _s210_synapse_surge_rose_pine,
    ),
    VisualScenario(
        '211_connection_dropdown_models_dark',
        'Dark theme Connection dropdown with all 5 workspace model role selectors, Coding override, Vision picker expanded showing None/Disabled, and Reset/Config/Credentials/Reload actions',
        _s211_connection_dropdown_models_dark,
    ),
    VisualScenario(
        '212_connection_dropdown_models_light',
        'Light theme Connection dropdown with Coding role picker expanded showing merged global+project dandy.json catalog',
        _s212_connection_dropdown_models_light,
    ),
    VisualScenario(
        '213_spec_unified_scroll_context_bottom_dark',
        'Dark theme Spec FULL unified scrollable detail with Discovery Context placed at the bottom below Completion Criteria',
        _s213_spec_unified_scroll_context_bottom_dark,
    ),
    VisualScenario(
        '214_spec_unified_scroll_context_bottom_light',
        'Light theme Spec FULL scrolled down inside unified document viewport showing Discovery Context at the bottom and single scrollbar',
        _s214_spec_unified_scroll_context_bottom_light,
    ),
    VisualScenario(
        '215_plan_unified_scroll_detail_dark',
        'Dark theme Plan FULL unified scrollable detail with Planned State flowing seamlessly into Tasks and single scrollbar',
        _s215_plan_unified_scroll_detail_dark,
    ),
    VisualScenario(
        '216_discover_flowchart_diagram_dark',
        'Dark theme Discover FULL rendering a native Mermaid flowchart TD with subgraphs, decision diamond, cylinder cache, retry back-edge, and clickable ide:// node',
        _s216_discover_flowchart_diagram_dark,
    ),
    VisualScenario(
        '217_discover_sequence_diagram_dark',
        'Dark theme Discover FULL rendering a native Mermaid sequenceDiagram with actor, participants, activation bars, self-message, Note over, and alt/else block',
        _s217_discover_sequence_diagram_dark,
    ),
    VisualScenario(
        '218_discover_flowchart_lr_light',
        'Light theme Discover FULL rendering a native Mermaid flowchart LR pipeline alongside graceful code-block fallback for unsupported classDiagram',
        _s218_discover_flowchart_lr_light,
    ),
    VisualScenario(
        '219_discover_diagram_source_toggle_dark',
        'Dark theme Discover FULL with Mermaid flowchart toggled to Source view showing the Diagram toggle pill and code lines',
        _s219_discover_diagram_source_toggle_dark,
    ),
    VisualScenario(
        '220_discover_diagram_modal_dark',
        'Dark theme expanded Diagram Inspector modal showing Flowchart TD at crisp full scale with zoom, Source, Copy, Close controls, and pan/zoom hints',
        _s220_discover_diagram_modal_dark,
    ),
    VisualScenario(
        '221_discover_diagram_modal_light_zoomed',
        'Light theme expanded Diagram Inspector modal zoomed to 125% showing Sequence diagram with scrollbars and crisp header controls',
        _s221_discover_diagram_modal_light_zoomed,
    ),
    VisualScenario(
        '222_discover_architecture_subgraphs_modal_light',
        'Light theme expanded Diagram Inspector modal showing 4-layer compound DDD subgraphs with wrapped node grids, orthogonal routing, and subgraph-to-subgraph edges',
        _s222_discover_architecture_subgraphs_modal_light,
    ),
    VisualScenario(
        '223_spec_markdown_rich_dark',
        'Dark theme Spec FULL rendering rich Markdown (bold, inline code pills, bullets, headings, code block, clickable file refs) in End State, Zero State, Criteria, and Discovery Context',
        _s223_spec_markdown_rich_dark,
    ),
    VisualScenario(
        '224_plan_markdown_rich_light',
        'Light theme Plan FULL rendering rich Markdown in Planned State and Task instructions with crisp inline code pills and clickable file links',
        _s224_plan_markdown_rich_light,
    ),
    VisualScenario(
        '225_discover_dense_labeled_flowchart_light',
        'Light theme expanded Diagram Inspector modal rendering a dense multi-service flowchart with verbose multi-line edge labels and back-edges cleanly separated from all nodes',
        _s225_discover_dense_labeled_flowchart_light,
    ),
    VisualScenario(
        '226_project_switcher_remove_hover_dark',
        'Dark theme Project Switcher dropdown showing recent projects with right-aligned × remove buttons, clipped long paths, and hover highlight on one × control',
        _s226_project_switcher_remove_hover_dark,
    ),
    VisualScenario(
        '227_project_switcher_remove_hover_light',
        'Light theme Project Switcher dropdown showing recent projects with right-aligned × remove buttons and hover highlight on one × control',
        _s227_project_switcher_remove_hover_light,
    ),
    VisualScenario(
        '228_settings_keyboard_focus_row_dark',
        'Dark theme taller Settings modal (80% height) with keyboard focus on Controls Scroll Speed row and keyboard footer hints',
        _s228_settings_keyboard_focus_row_dark,
    ),
    VisualScenario(
        '229_settings_keyboard_focus_dropdown_light',
        'Light theme taller Settings modal (80% height) with keyboard-opened Theme dropdown highlighting the next option',
        _s229_settings_keyboard_focus_dropdown_light,
    ),
    VisualScenario(
        '230_explore_tree_new_file_dark',
        'Dark theme Explore FULL showing header + button and inline New File input bar scoped to the selected folder',
        _s230_explore_tree_new_file_dark,
    ),
    VisualScenario(
        '231_explore_tree_delete_confirm_light',
        'Light theme Explore FULL showing hover rename/delete row icons and 2-step Delete confirmation banner at the bottom of the file tree',
        _s231_explore_tree_delete_confirm_light,
    ),
    VisualScenario(
        '232_explore_markdown_reader_dark',
        'Dark theme Explore FULL Markdown Reader with Read/Source segmented toggle, Outline rail, interactive checkboxes, and native Mermaid diagram',
        _s232_explore_markdown_reader_dark,
    ),
    VisualScenario(
        '233_explore_markdown_source_edit_light',
        'Light theme Explore FULL Markdown Source Quick Edit with dimmed syntax markers, highlighted headings/checkboxes/links, and Read/Source header toggle',
        _s233_explore_markdown_source_edit_light,
    ),
    VisualScenario(
        '234_settings_keybindings_light',
        'Light theme Settings Keybindings category showing Maximize Window and Toggle Full Screen with Reset defaults header button',
        _s234_settings_keybindings_light,
    ),
    VisualScenario(
        '235_plan_inline_task_deviations_dark',
        'Dark theme Plan FULL showing inline acknowledged and unacknowledged deviations inside each task card above its status line',
        _s235_plan_inline_task_deviations_dark,
    ),
    VisualScenario(
        '236_plan_inline_task_deviations_light',
        'Light theme Plan FULL showing inline acknowledged and unacknowledged deviations inside each task card above its status line',
        _s236_plan_inline_task_deviations_light,
    ),
    VisualScenario(
        '237_discover_archived_divider_dark',
        'Dark theme Discover FULL with Show Archived enabled showing ARCHIVED divider below active chats',
        _s237_discover_archived_divider_dark,
    ),
    VisualScenario(
        '238_spec_complete_and_archived_dividers_dark',
        'Dark theme Spec FULL with Show Archived enabled showing Active > COMPLETED > ARCHIVED order and dividers',
        _s238_spec_complete_and_archived_dividers_dark,
    ),
    VisualScenario(
        '239_plan_complete_and_archived_dividers_light',
        'Light theme Plan FULL with Show Archived enabled showing Active > COMPLETED > ARCHIVED order and dividers',
        _s239_plan_complete_and_archived_dividers_light,
    ),
    VisualScenario(
        '240_header_filter_spec_active_dark',
        'Dark theme Spec FULL with active flush header filter input matching list pane width',
        _s240_header_filter_spec_active_dark,
    ),
    VisualScenario(
        '241_header_filter_plan_active_light',
        'Light theme Plan FULL with active flush header filter input matching list pane width',
        _s241_header_filter_plan_active_light,
    ),
    VisualScenario(
        '242_explore_tree_scrollbar_dark',
        'Dark theme Explore FULL with overflowing file tree displaying a right-aligned draggable vertical scrollbar',
        _s242_explore_tree_scrollbar_dark,
    ),
    VisualScenario(
        '243_discover_sidebar_scrollbar_light',
        'Light theme Discover FULL with 50 chats displaying a right-aligned draggable vertical scrollbar on the Chats sidebar',
        _s243_discover_sidebar_scrollbar_light,
    ),
    VisualScenario(
        '244_git_side_by_side_diff_dark',
        'Dark theme Explore Changes side-by-side diff with intra-line word highlights, inline @@ hunk actions, and per-file hover icons',
        _s244_git_side_by_side_diff_dark,
    ),
    VisualScenario(
        '245_git_side_by_side_diff_light',
        'Light theme Explore Changes side-by-side diff with word highlights, Amend enabled, and multiline commit box with subject counter',
        _s245_git_side_by_side_diff_light,
    ),
    VisualScenario(
        '246_git_merge_operation_banner_dark',
        'Dark theme Explore Changes mid-merge showing top bar MERGING badge, Abort/Continue banner, and Ours/Theirs/Resolved conflict controls',
        _s246_git_merge_operation_banner_dark,
    ),
    VisualScenario(
        '247_git_history_file_chips_dark',
        'Dark theme Explore History with ref pills, merge icon, commit body, clickable changed-file chips, and Branch/Pick/Revert actions',
        _s247_git_history_file_chips_dark,
    ),
    VisualScenario(
        '248_git_stashes_dropdown_light',
        'Light theme Top Bar Git dropdown on Stashes tab showing stash entries with Apply/Pop/Drop actions and Stash Working Tree button',
        _s248_git_stashes_dropdown_light,
    ),
    VisualScenario(
        '249_git_gutter_peek_and_blame_dark',
        'Dark theme Explore Files showing inline Gutter Hunk Peek Bar with Revert/Prev/Next controls and inline right-aligned Git Blame',
        _s249_git_gutter_peek_and_blame_dark,
    ),
    VisualScenario(
        '250_git_non_repo_init_cta_light',
        'Light theme Explore Changes in a non-git folder displaying the Initialize Git Repository button',
        _s250_git_non_repo_init_cta_light,
    ),
    VisualScenario(
        '251_git_branch_dropdown_remotes_overflow_dark',
        'Dark theme Branch dropdown with local+remote branches, ahead/behind badges, hover Merge/Delete actions, pending delete highlight, and scrollbar',
        _s251_git_branch_dropdown_remotes_overflow_dark,
    ),
    VisualScenario(
        '252_git_line_staging_and_undo_confirm_dark',
        'Dark theme Explore Changes with selected diff lines showing +Lines button and 2-step Undo last commit confirmation banner',
        _s252_git_line_staging_and_undo_confirm_dark,
    ),
    VisualScenario(
        '253_git_stash_preview_multifile_diff_dark',
        'Dark theme Explore Changes previewing a multi-file stash with file divider headers and detached HEAD (@sha) in the top bar',
        _s253_git_stash_preview_multifile_diff_dark,
    ),
    VisualScenario(
        '254_git_gutter_peek_and_blame_light',
        'Light theme Explore Files showing inline Gutter Hunk Peek Bar and right-aligned Git Blame annotations',
        _s254_git_gutter_peek_and_blame_light,
    ),
    VisualScenario(
        '255_git_history_file_chips_load_more_light_compact',
        'Light theme compact 1024x640 Explore History with ref pills, Load more commits button, commit body, file chips, and action buttons',
        _s255_git_history_file_chips_load_more_light_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '256_git_rebase_operation_banner_light_compact',
        'Light theme compact 1024x640 Explore Changes mid-rebase showing top bar REBASING badge, Abort/Continue banner, and conflict buttons',
        _s256_git_rebase_operation_banner_light_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '257_connection_dropdown_models_sans_dark',
        'Dark theme Connection dropdown rendered with Plus Jakarta Sans UI font showing crisp SVG chevrons and checkmark without missing glyph boxes',
        _s257_connection_dropdown_models_sans_dark,
    ),
    VisualScenario(
        '258_discover_image_attachments_dark',
        'Dark theme Discover FULL with image attach button, pending removable image chips above composer, and clickable image chip inside user bubble',
        _s258_discover_image_attachments_dark,
    ),
    VisualScenario(
        '259_new_spec_image_attachments_light',
        'Light theme Spec FULL New Specification form with Attach Files paperclip button and staged removable reference image chips',
        _s259_new_spec_image_attachments_light,
    ),
    VisualScenario(
        '260_spec_detail_attached_images_dark',
        'Dark theme Spec FULL detail view displaying saved ATTACHED IMAGES clickable chips below criteria',
        _s260_spec_detail_attached_images_dark,
    ),
    VisualScenario(
        '261_explore_docker_and_just_highlighting_dark',
        'Dark theme Explore FULL rendering Dockerfile syntax highlighting for instructions, stages, flags, variables, strings, and comments',
        _s261_explore_docker_and_just_highlighting_dark,
    ),
    VisualScenario(
        '262_discover_image_preview_bubble_light',
        'Light theme Discover FULL rendering stacked multi-image previews and an image-only preview inside user chat bubbles',
        _s262_discover_image_preview_bubble_light,
    ),
    VisualScenario(
        '263_discover_pasted_text_file_attachments_dark',
        'Dark theme Discover FULL showing clickable pasted-text file chips inside a user bubble and mixed image+text removable chips above composer',
        _s263_discover_pasted_text_file_attachments_dark,
    ),
    VisualScenario(
        '264_new_spec_mixed_file_and_image_attachments_light',
        'Light theme Spec FULL New Specification form with mixed pending image and pasted text file removable chips',
        _s264_new_spec_mixed_file_and_image_attachments_light,
    ),
    VisualScenario(
        '265_deviation_inspector_plan_fix_planning_dark',
        'Dark theme Deviation Inspector showing Plan Fix in Planning… state with toast notice above modal',
        _s265_deviation_inspector_plan_fix_planning_dark,
    ),
    VisualScenario(
        '266_emoji_and_selection_discover_dark',
        'Dark theme Discover FULL showing Twemoji SVG emoji (single, ZWJ, flags, skin tones, keycaps, table, code) and cross-message text_selection highlight',
        _s266_emoji_and_selection_discover_dark,
    ),
    VisualScenario(
        '267_emoji_and_selection_discover_light',
        'Light theme Discover FULL showing Twemoji SVG emoji and cross-message text_selection highlight on user and assistant bubbles',
        _s267_emoji_and_selection_discover_light,
    ),
    VisualScenario(
        '268_emoji_and_selection_spec_dark',
        'Dark theme Spec FULL showing Twemoji SVG emoji and multi-section text_selection highlight spanning End State into Completion Criteria',
        _s268_emoji_and_selection_spec_dark,
    ),
    VisualScenario(
        '269_emoji_and_selection_plan_light',
        'Light theme Plan FULL showing Twemoji SVG emoji and text_selection highlight across Planned State and Task instructions',
        _s269_emoji_and_selection_plan_light,
    ),
    VisualScenario(
        '270_palette_path_and_line_jump_dark',
        'Dark theme Command Palette with file:line jump query highlighting title, Files chip, and :L24 indicator',
        _s270_palette_path_and_line_jump_dark,
    ),
    VisualScenario(
        '271_discover_multiline_input_3lines_dark',
        'Dark theme Discover FULL with 3-line multiline chat composer expanded upward and bottom-aligned attach/Send buttons',
        _s271_discover_multiline_input_3lines_dark,
    ),
    VisualScenario(
        '272_discover_multiline_input_capped_4lines_light',
        'Light theme Discover FULL with 6-line chat draft capped at 4 visible lines with vertical scrollbar and pending attachment chip above',
        _s272_discover_multiline_input_capped_4lines_light,
    ),
    VisualScenario(
        '273_terminal_climate_frozen_dark',
        'Dark theme Terminal Climate frozen over collapsed bottom Terminal with crystalline frost, corner hoarfrost, and hanging icicles',
        _s273_terminal_climate_frozen_dark,
    ),
    VisualScenario(
        '274_terminal_climate_frozen_expanded_light',
        'Light theme Terminal Climate intense freeze across expanded Terminal preserving legibility with arctic icicles and frost crystals',
        _s274_terminal_climate_frozen_expanded_light,
    ),
    VisualScenario(
        '275_terminal_climate_warming_igniting_dark',
        'Dark theme Terminal Climate warming up and catching fire along the bottom Terminal border with molten glow and low flames',
        _s275_terminal_climate_warming_igniting_dark,
    ),
    VisualScenario(
        '276_terminal_climate_rising_blaze_dark',
        'Dark theme Terminal Climate intense rising blaze and ascending sparks above the bottom Terminal during long-running agent activity',
        _s276_terminal_climate_rising_blaze_dark,
    ),
    VisualScenario(
        '277_terminal_climate_blaze_expanded_light',
        'Light theme Terminal Climate roaring blaze rising above an expanded Terminal while keeping terminal lines crisp and readable',
        _s277_terminal_climate_blaze_expanded_light,
    ),
    VisualScenario(
        '278_spec_completion_summary_dark',
        'Dark theme completed Spec FULL showing standard Completion Summary section at top and collapsed Timing section',
        _s278_spec_completion_summary_dark,
    ),
    VisualScenario(
        '279_spec_timing_expanded_light',
        'Light theme completed Spec FULL showing Completion Summary section and expanded Timing breakdown with local timestamps and per-plan durations',
        _s279_spec_timing_expanded_light,
    ),
    VisualScenario(
        '280_plan_timing_drawer_dark',
        'Dark theme completed Plan FULL showing muted duration pills on Plan list rows and Task rows plus expanded Timing breakdown',
        _s280_plan_timing_drawer_dark,
    ),
    VisualScenario(
        '281_data_goblin_hoarder_digging_dark',
        'Dark theme Data Goblin hoarder leaving a binary 0/1 trail and digging up a fountain of glowing binary bits near the focused Plan task',
        _s281_data_goblin_hoarder_digging_dark,
    ),
    VisualScenario(
        '282_data_goblin_swarm_light',
        'Light theme Data Goblin swarm showing three goblins wandering with binary breadcrumb trails and digging bursts around the focused Spec',
        _s282_data_goblin_swarm_light,
    ),
    VisualScenario(
        '283_debug_inspector_overview_dark',
        'Dark theme Debug Inspector modal on Overview tab showing KPI health cards, runtime overview rows, and detail inspector',
        _s283_debug_inspector_overview_dark,
    ),
    VisualScenario(
        '284_debug_inspector_logs_light_compact',
        'Light theme compact 1024x640 Debug Inspector modal on Logs & Failures tab with filter chips, error traceback, and export status notice',
        _s284_debug_inspector_logs_light_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '285_debug_inspector_workspace_dark',
        'Dark theme Debug Inspector modal on Workspace tab inspecting SQLite store summary, specs, chats, and redacted workspace JSON',
        _s285_debug_inspector_workspace_dark,
    ),
    VisualScenario(
        '286_terminal_split_panes_dark',
        'Dark theme expanded bottom Terminal with multiple tabs and side-by-side split panes showing colored pytest and git output',
        _s286_terminal_split_panes_dark,
    ),
    VisualScenario(
        '287_terminal_search_light',
        'Light theme expanded bottom Terminal with ANSI output and active in-terminal search bar highlighting matches',
        _s287_terminal_search_light,
    ),
    VisualScenario(
        '288_terminal_maximized_dark',
        'Dark theme maximized bottom Terminal (~85% height) with split panes for full-height CLI/TUI sessions',
        _s288_terminal_maximized_dark,
    ),
    VisualScenario(
        '289_terminal_collapsed_running_agent_dark',
        'Dark theme collapsed bottom Terminal status bar showing active shell, CWD, and live agent Halt pill',
        _s289_terminal_collapsed_running_agent_dark,
    ),
    VisualScenario(
        '290_debug_inspector_agent_console_dark',
        'Dark theme Debug Inspector modal on the dedicated Agent Console tab with live stream entries and filter chips',
        _s290_debug_inspector_agent_console_dark,
    ),
    VisualScenario(
        '291_discover_flowchart_bypass_lanes_light',
        'Light theme Diagram Inspector rendering a multi-bypass-edge flowchart TD with balanced obstacle-clearing corridors and non-overlapping edge labels',
        _s291_discover_flowchart_bypass_lanes_light,
    ),
    VisualScenario(
        '292_spec_ready_approve_dark',
        'Dark theme 3-panel layout with Discover INFO (18%) and Spec FULL (72%) ready in Reviewing with solid Approve button in detail header',
        _s292_spec_ready_approve_dark,
    ),
    VisualScenario(
        '293_spec_plans_dropdown_expanded_dark',
        'Dark theme running Spec FULL with expanded read-only Plans & Tasks dropdown above Timing, Diff/Rollback buttons, deviation banner, and live steering bar',
        _s293_spec_plans_dropdown_expanded_dark,
    ),
    VisualScenario(
        '294_spec_plans_dropdown_expanded_light',
        'Light theme running Spec FULL with expanded read-only Plans & Tasks dropdown above Timing, deviation pill, and live steering bar',
        _s294_spec_plans_dropdown_expanded_light,
    ),
    VisualScenario(
        '295_spec_plans_dropdown_compact_dark',
        'Compact 1024x640 Dark theme running Spec FULL with expanded Plans & Tasks dropdown, deviation banner, and live steering bar',
        _s295_spec_plans_dropdown_compact_dark,
        size=(1024, 640),
    ),
    VisualScenario(
        '296_spec_plans_dropdown_collapsed_dark',
        'Dark theme running Spec FULL with collapsed Plans & Tasks summary dropdown directly above expanded Timing breakdown',
        _s296_spec_plans_dropdown_collapsed_dark,
    ),
    VisualScenario(
        '297_spec_tension_banner_dark',
        'Dark theme Spec FULL ready to approve with non-blocking inline Crucible Tension banner showing Contradiction and Alien Angle count',
        _s297_spec_tension_banner_dark,
    ),
    VisualScenario(
        '298_tension_inspector_dark',
        'Dark theme Tension Inspector modal showing challenge claim, evidence, proposed revision, optional counter input, and 3 action buttons',
        _s298_tension_inspector_dark,
    ),
    VisualScenario(
        '299_tension_inspector_light_compact',
        'Light theme compact 1024x640 Tension Inspector modal verifying clean non-overlapping footer buttons and counter input',
        _s299_tension_inspector_light_compact,
        size=(1024, 640),
    ),
    VisualScenario(
        '300_settings_intelligence_dark',
        'Dark theme Settings modal on Intelligence category showing 3-way Challenge Level segmented control (Off / Balanced / Relentless)',
        _s300_settings_intelligence_dark,
    ),
    VisualScenario(
        '301_autumn_breeze_squall_dark',
        'Dark theme Spec FULL with Autumn Breeze Squall showing warm tumbling leaves drifting across the workspace',
        _s301_autumn_breeze_squall_dark,
    ),
    VisualScenario(
        '302_autumn_breeze_gust_light',
        'Light theme Explore FULL with Autumn Breeze Gust showing darker inked autumn leaves drifting over code',
        _s302_autumn_breeze_gust_light,
    ),
)
