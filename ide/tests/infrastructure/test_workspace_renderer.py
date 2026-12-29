from pathlib import Path

import pygame
import pytest

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.agent import ActivityBeat, AgentResult, BotResult, GeneratedPlanDraft
from dandy_ide.domain.console import ConsoleEntry, ConsoleEntryKind
from dandy_ide.domain.workspace import PANEL_IDS, SystemStats
from dandy_ide.infrastructure.file_repository import FileDocumentRepository
from dandy_ide.infrastructure.file_tree import DiskFileTreeRepository
from dandy_ide.infrastructure.fonts import load_font
from dandy_ide.infrastructure.workspace_renderer import WorkspaceRenderer, layout
from dandy_ide.infrastructure.workspace_renderer.widgets import Painter
from tests.fakes import StubAgentRunner, StubBotRunner


class FakeStatsRepo:
    def read(self) -> SystemStats:
        return SystemStats(memory=42.0, processor_percent=30.0)


class FakeAgentRunner(StubAgentRunner):
    def poll(self, run_id: str) -> AgentResult | None:
        return AgentResult(success=True, output='done')


class FakeBotRunner(StubBotRunner):
    def __init__(self) -> None:
        super().__init__()
        self._jobs: dict[str, BotResult] = {}

    def start_zero_state(self, end_state: str, project_root: str, *, spec_context: str = '') -> str:
        self._jobs['zero'] = BotResult(success=True, kind='zero_state', facts=('Project fact',))
        return 'zero'

    def start_plans_and_tasks(
        self,
        end_state: str,
        criteria: list[str],
        zero_state: list[str],
        project_root: str,
        *,
        decisions: list[tuple[str, str]] | None = None,
        spec_context: str = '',
    ) -> str:
        self._jobs['plans'] = BotResult(
            success=True,
            kind='plans_and_tasks',
            plans=(
                GeneratedPlanDraft(
                    name='Core Plan', planned_state='Build core', tasks=('Implement task',)
                ),
            ),
        )
        return 'plans'

    def start_plan_tasks(
        self,
        end_state: str,
        plan_name: str,
        planned_state: str,
        project_root: str,
        *,
        decisions: list[tuple[str, str]] | None = None,
        spec_context: str = '',
    ) -> str:
        self._jobs['tasks'] = BotResult(success=True, kind='plan_tasks', tasks=('Generated task',))
        return 'tasks'

    def poll(self, job_id: str) -> BotResult | None:
        return self._jobs.pop(job_id, None)


def _reference_fit_text(font: pygame.font.Font, value: str, max_width: int) -> str:
    if not value:
        return value
    if font.size(value)[0] <= max_width:
        return value
    ellipsis = '...'
    ellipsis_width = font.size(ellipsis)[0]
    if max_width <= ellipsis_width:
        return ''
    low_index, high_index = 0, len(value)
    while low_index < high_index:
        mid_index = (low_index + high_index + 1) // 2
        if font.size(value[:mid_index])[0] + ellipsis_width <= max_width:
            low_index = mid_index
        else:
            high_index = mid_index - 1
    return value[:low_index].rstrip() + ellipsis if low_index > 0 else ellipsis


def _reference_wrap(
    text: str, width: int, font: pygame.font.Font, max_lines: int | None = None
) -> list[str]:
    lines: list[str] = []
    for paragraph in text.split('\n'):
        current = ''
        for word in paragraph.split(' '):
            candidate = word if not current else current + ' ' + word
            if font.size(candidate)[0] <= width or not current:
                current = candidate
            else:
                lines.append(current)
                if max_lines is not None and len(lines) >= max_lines:
                    current = ''
                    break
                current = word
        if max_lines is not None and len(lines) >= max_lines:
            break
        lines.append(current)
        if max_lines is not None and len(lines) >= max_lines:
            break
    return lines or ['']


def _build_ide(tmp_path: Path, *, ui_scale: float = 1.0) -> IdeService:
    (tmp_path / 'hello.py').write_text('x = 42\nprint(x)\n', encoding='utf-8')
    ide = IdeService(
        project_root=tmp_path,
        stats_repository=FakeStatsRepo(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=FakeAgentRunner(),
        bot_runner=FakeBotRunner(),
        detected_scale_factor=ui_scale,
    )
    ide.settings.animations = False
    ide.create_spec('Build delightful IDE')
    ide.add_criterion('Fast keyboard workflow')
    ide.tick(0.1)
    ide.generate_plans_and_tasks()
    ide.tick(0.1)
    ide.record_deviation('Adjusted layout spacing')
    return ide


def test_layout_and_render_all_panels_and_overlays(tmp_path: Path) -> None:
    pygame.font.init()
    try:
        ide = _build_ide(tmp_path)
        surface = pygame.Surface((1280, 800))
        renderer = WorkspaceRenderer(surface)

        for panel_id in PANEL_IDS:
            ide.select_panel(panel_id)
            rects = layout((1280, 800), ide)
            assert set(rects['panels']) == set(PANEL_IDS)
            assert rects['headers'][panel_id].top == rects['top_bar'].bottom + 1
            renderer.render(ide)

        ide.toggle_connection_dropdown()
        renderer.render(ide)
        ide.toggle_system_dropdown()
        renderer.render(ide)
        ide.toggle_settings()
        ide.select_setting('appearance')
        renderer.render(ide)
        ide.toggle_keymap_panel()
        renderer.render(ide)
        ide.open_command_palette()
        ide.palette_set_query('plan')
        renderer.render(ide)
    finally:
        pygame.quit()


def test_painter_fit_text_matches_reference_across_monospace_and_proportional_fonts() -> None:
    pygame.font.init()
    try:
        surface = pygame.Surface((400, 200))
        monospace_font = load_font(13, 1.75)
        proportional_font = pygame.font.Font(None, 20)
        painter = Painter(surface, load_font(15, 1.75), monospace_font, scale=1.75)

        samples = [
            '',
            'abc',
            'Short label',
            '-> ' + ('output token ' * 300) + ' — tail → end',
            '-> — unicode right at the start ' + ('more words ' * 200),
            '✓ Completed criterion with check glyph',
            'i' * 120,
            'W' * 120,
            'trailing spaces   and words   here',
        ]
        widths = [0, 8, 12, 24, 35, 36, 37, 60, 120, 240, 480, 2000]

        for font in (monospace_font, proportional_font):
            for sample in samples:
                for width in widths:
                    assert painter._fit_text(font, sample, width) == _reference_fit_text(
                        font, sample, width
                    )
    finally:
        pygame.quit()


def test_painter_wrap_matches_reference_for_edge_cases_and_max_lines() -> None:
    pygame.font.init()
    try:
        surface = pygame.Surface((400, 200))
        monospace_font = load_font(13, 1.5)
        proportional_font = pygame.font.Font(None, 20)
        painter = Painter(surface, load_font(15, 1.5), monospace_font, scale=1.5)

        samples = [
            '',
            '\n',
            'a ',
            'a  b ',
            'singleword',
            '• First zero state fact with several words\n• Second fact → arrow',
            'Paragraph one with words.\n\nParagraph three ' + ('long text ' * 250),
        ]
        widths = [40, 120, 260, 600]
        limits: tuple[int | None, ...] = (None, 1, 2, 4)

        for font in (monospace_font, proportional_font):
            for sample in samples:
                for width in widths:
                    for max_lines in limits:
                        assert painter._wrap(
                            sample, width, font, max_lines=max_lines
                        ) == _reference_wrap(sample, width, font, max_lines=max_lines)
    finally:
        pygame.quit()


def test_painter_wrap_with_spans_caches_and_clears() -> None:
    pygame.font.init()
    try:
        surface = pygame.Surface((400, 200))
        small_font = load_font(13, 1.0)
        painter = Painter(surface, load_font(15, 1.0), small_font, scale=1.0)

        text = 'First line of planned state\nSecond paragraph with several words to wrap cleanly'
        first = painter._wrap_with_spans(text, 140, small_font)
        second = painter._wrap_with_spans(text, 140, small_font)
        assert first is second
        assert len(painter._wrap_spans_cache) == 1
        assert all(text[start:end] == line for line, start, end in first)

        painter.clear_caches()
        assert len(painter._wrap_spans_cache) == 0
        assert len(painter._font_metrics_cache) == 0
    finally:
        pygame.quit()


def test_render_plan_and_task_with_large_unicode_outputs(tmp_path: Path) -> None:
    pygame.font.init()
    try:
        ide = _build_ide(tmp_path)
        plan = ide.planning.library.selected_plan
        assert plan is not None
        for task in plan.tasks:
            task.output = 'Completed verification pass across modules:\n' + (
                'checked renderer layout & invariants — ok → next\n' * 120
            )
        surface = pygame.Surface((1600, 960))
        renderer = WorkspaceRenderer(surface)

        for panel_id in ('plan', 'task'):
            ide.select_panel(panel_id)
            renderer.render(ide)
    finally:
        pygame.quit()


def test_explore_file_displays_share_file_tree_row_spacing(tmp_path: Path) -> None:
    from dandy_ide.domain.explorer.git_changes import (
        CHANGE_SCOPE_STAGED,
        CHANGE_SCOPE_UNSTAGED,
        GitChangeItem,
    )
    from dandy_ide.infrastructure.workspace_renderer.layout_explore import (
        EXPLORE_ROW_GAP,
        EXPLORE_ROW_HEIGHT,
    )

    (tmp_path / 'alpha.py').write_text('x = 1\n', encoding='utf-8')
    (tmp_path / 'beta.py').write_text('y = 2\n', encoding='utf-8')
    ide = _build_ide(tmp_path)
    ide.explorer_open_file(str(tmp_path / 'alpha.py'))
    ide.explorer_open_file(str(tmp_path / 'beta.py'))
    explorer_model = ide.explorer.explorer
    explorer_model.git_changes.set_changes(
        (
            GitChangeItem('alpha.py', 'M', CHANGE_SCOPE_STAGED),
            GitChangeItem('beta.py', 'A', CHANGE_SCOPE_UNSTAGED),
        ),
        is_git_repo=True,
    )

    ide.select_panel('explore')
    ide.tick(1.0)
    tree_scene = layout((1440, 900), ide)
    tree_rows = tree_scene['widgets']['explore']['tree_rows']
    assert len(tree_rows) >= 2
    tree_height = tree_rows[0][2].height
    tree_step = tree_rows[1][2].top - tree_rows[0][2].top
    assert tree_height == EXPLORE_ROW_HEIGHT
    assert tree_step == EXPLORE_ROW_HEIGHT + EXPLORE_ROW_GAP

    explorer_model.set_mode('changes')
    changes_scene = layout((1440, 900), ide)
    change_item_rects = [
        rect
        for kind, _key, rect in changes_scene['widgets']['explore']['change_rows']
        if kind == 'item'
    ]
    assert len(change_item_rects) >= 2
    assert all(rect.height == tree_height for rect in change_item_rects)

    explorer_model.set_mode('files')
    ide.select_panel('spec')
    ide.tick(1.0)
    compact_scene = layout((1440, 900), ide)
    compact_rows = compact_scene['widgets']['explore']['compact_recent_rows']
    assert len(compact_rows) >= 2
    assert compact_rows[0][1].height == tree_height
    assert compact_rows[1][1].top - compact_rows[0][1].top == tree_step


def test_painter_clipped_never_bleeds_vertically_for_multiline_text() -> None:
    pygame.font.init()
    try:
        surface = pygame.Surface((400, 120))
        background = (18, 20, 26)
        surface.fill(background)
        painter = Painter(surface, load_font(15, 1.0), load_font(13, 1.0), scale=1.0)
        row_rect = pygame.Rect(10, 50, 360, 20)
        multiline = "python - <<'EOF'\nimport pygame\npygame.font.init()\nprint('hi')\nEOF"
        painter.clipped(multiline, row_rect, (230, 230, 240), small=True, pad=0)

        for y_coord in range(0, row_rect.top):
            for x_coord in range(0, 400, 4):
                assert surface.get_at((x_coord, y_coord))[:3] == background
        for y_coord in range(row_rect.bottom, 120):
            for x_coord in range(0, 400, 4):
                assert surface.get_at((x_coord, y_coord))[:3] == background
    finally:
        pygame.quit()


def test_discover_markdown_renders_shared_code_block_and_inline_links(tmp_path: Path) -> None:
    from dandy_ide.domain.discover import parse_ide_links
    from dandy_ide.infrastructure.workspace_renderer import code_view

    pygame.font.init()
    try:
        ide = _build_ide(tmp_path)
        chat = ide.create_discover_chat('Markdown Code')
        reply = (
            '## Summary\n\n'
            'Inspect [`hello.py`](ide://file/hello.py#L2) and **check** `code_view`.\n\n'
            '```python\n'
            'def greet(name: str) -> str:\n'
            "    return f'hello {name}'\n"
            '```\n'
        )
        chat.add_user_message('Show `hello.py` example')
        chat.add_assistant_message(reply, links=parse_ide_links(reply), mark_unread=False)
        ide.select_discover_chat(chat.id)
        ide.select_panel('discover')
        ide.tick(1.0)

        viewport_calls: list[tuple[str, tuple[str, ...]]] = []
        original_draw_viewport = code_view.draw_code_viewport

        def _spy_draw_viewport(*args, **kwargs):
            viewport_calls.append((args[5], tuple(args[4])))
            return original_draw_viewport(*args, **kwargs)

        code_view.draw_code_viewport = _spy_draw_viewport
        try:
            surface = pygame.Surface((1440, 900))
            renderer = WorkspaceRenderer(surface)
            rects = renderer.render(ide)
        finally:
            code_view.draw_code_viewport = original_draw_viewport

        assert viewport_calls == [
            ('python', ('def greet(name: str) -> str:', "    return f'hello {name}'"))
        ]

        link_buttons = rects['widgets']['discover']['link_buttons']
        file_links = [rect for link, rect in link_buttons if link.kind == 'file' and link.line == 2]
        assert len(file_links) >= 2

        messages_area = rects['widgets']['discover']['messages_area']
        assert all(messages_area.contains(rect) for _link, rect in link_buttons)
    finally:
        pygame.quit()


def test_discover_first_user_message_preserves_right_border(tmp_path: Path) -> None:
    pygame.font.init()
    try:
        ide = _build_ide(tmp_path)
        chat = ide.create_discover_chat('Fresh Chat')
        chat.add_user_message('Walk me through how the renderer lays out bubbles.')
        chat.add_assistant_message('Assistant replies flow directly on the canvas.')
        ide.select_discover_chat(chat.id)
        ide.select_panel('discover')
        ide.tick(1.0)

        surface = pygame.Surface((1440, 900))
        renderer = WorkspaceRenderer(surface)
        rects = renderer.render(ide)

        discover_widgets = rects['widgets']['discover']
        messages_area = discover_widgets['messages_area']
        assert discover_widgets['messages_max_scroll'] == 0
        assert discover_widgets['target_messages_width'] == messages_area.width

        sample_y = messages_area.top + 16
        assert (
            surface.get_at((messages_area.right - 1, sample_y))[:3]
            == ide.theme.panel_header_focused_bg
        )
        assert surface.get_at((messages_area.left + 2, sample_y))[:3] == ide.theme.background
        assistant_sample_y = messages_area.top + 60
        assert surface.get_at((messages_area.left + 4, assistant_sample_y))[:3] == ide.theme.surface
        assert (
            surface.get_at((messages_area.right - 2, assistant_sample_y))[:3]
            == ide.theme.background
        )
    finally:
        pygame.quit()


def test_panel_headers_omit_total_counts(tmp_path: Path) -> None:
    from dandy_ide.domain.workspace import PanelViewState
    from dandy_ide.infrastructure.workspace_renderer.frame import _header_title

    ide = _build_ide(tmp_path)
    ide.create_discover_chat('Chat One')
    ide.create_discover_chat('Chat Two')
    spec = ide.create_spec('Build clean panel headers')
    spec.complete_zero_state(['Fact'])
    ide.add_criterion('Headers stay concise', spec.id)
    ide.create_plan('Plan One', 'State one', spec_id=spec.id)
    ide.create_plan('Plan Two', 'State two', spec_id=spec.id)

    for state in (PanelViewState.COMPACT, PanelViewState.INFO, PanelViewState.FULL):
        assert _header_title('discover', ide, state) == 'Discover'
        assert _header_title('spec', ide, state) == 'Spec'
        assert _header_title('plan', ide, state) == 'Plan'


def test_spec_criteria_heading_format(tmp_path: Path) -> None:
    from dandy_ide.infrastructure.workspace_renderer.spec import _criteria_heading

    ide = _build_ide(tmp_path)
    spec = ide.create_spec('Format criteria heading cleanly')
    ide.add_criterion('First criterion', spec.id)
    ide.add_criterion('Second criterion', spec.id)
    assert _criteria_heading(spec) == 'CRITERIA (0 of 2 validated)'

    spec.mark_criterion_complete(0)
    assert _criteria_heading(spec) == 'CRITERIA (1 of 2 validated)'

    spec.validating_criteria = True
    assert _criteria_heading(spec) == 'CRITERIA (1 of 2 validated) · validating...'


def test_panel_header_create_and_archive_buttons_are_seamless_cells(tmp_path: Path) -> None:
    pygame.font.init()
    try:
        ide = _build_ide(tmp_path)
        spec = ide.create_spec('Seamless topbar controls')
        spec.complete_zero_state(['Fact'])
        ide.add_criterion('Flush buttons', spec.id)
        archived_spec = ide.create_spec('Archived spec')
        archived_spec.archived = True
        ide.select_spec(spec.id)
        plan = ide.create_plan('Active plan', 'State', spec_id=spec.id)
        archived_plan = ide.create_plan('Old plan', 'Old state', spec_id=spec.id)
        archived_plan.archived = True
        ide.select_plan(plan.id, spec_id=spec.id)

        surface = pygame.Surface((1440, 900))
        renderer = WorkspaceRenderer(surface)

        for panel_id, create_key in (('spec', 'new_spec'), ('plan', 'new_plan')):
            ide.select_panel(panel_id)
            ide.tick(1.0)
            rects = renderer.render(ide)
            header = rects['headers'][panel_id]
            panel_widgets = rects['widgets'][panel_id]
            create_rect = panel_widgets[create_key]
            archive_rect = panel_widgets['toggle_archived']

            assert create_rect.top == header.top
            assert create_rect.bottom == header.bottom
            assert create_rect.right == header.right
            assert archive_rect.top == header.top
            assert archive_rect.bottom == header.bottom
            assert archive_rect.right == create_rect.left

            assert surface.get_at((create_rect.left, create_rect.centery))[:3] == ide.theme.border
            assert surface.get_at((archive_rect.left, archive_rect.centery))[:3] == ide.theme.border
            assert (
                surface.get_at((archive_rect.left + 2, archive_rect.top + 3))[:3]
                == ide.theme.panel_header_focused_bg
            )

            ide.toggle_show_archived(panel_id)
            renderer.render(ide)
            assert (
                surface.get_at((archive_rect.left + 2, archive_rect.top + 3))[:3] == ide.theme.field
            )
    finally:
        pygame.quit()


@pytest.mark.parametrize('ui_scale', [1.0, 1.5])
def test_focused_panel_draws_outline_omitting_outer_window_edges(
    tmp_path: Path, ui_scale: float
) -> None:
    pygame.font.init()
    try:
        ide = _build_ide(tmp_path, ui_scale=ui_scale)
        viewport_size = (1920, 1200) if ui_scale > 1.0 else (1440, 900)
        surface = pygame.Surface(viewport_size)
        renderer = WorkspaceRenderer(surface)

        for panel_id in ('explore', 'discover', 'spec', 'plan'):
            ide.select_panel(panel_id)
            ide.tick(1.0)
            rects = renderer.render(ide)
            header = rects['headers'][panel_id]
            body = rects['panels'][panel_id]
            footer = rects['footers'].get(panel_id)
            bottom_y = footer.bottom if footer is not None else body.bottom
            expected = ide.theme.panel_header

            assert surface.get_at((header.centerx, header.top - 1))[:3] == expected
            assert surface.get_at((header.centerx, header.top))[:3] != expected
            assert surface.get_at((header.centerx, bottom_y))[:3] == expected
            assert surface.get_at((header.centerx, bottom_y - 1))[:3] != expected

            if panel_id == 'explore':
                assert surface.get_at((header.left, body.centery))[:3] != expected
            else:
                assert surface.get_at((header.left - 1, body.centery))[:3] == expected
                assert surface.get_at((header.left, body.centery))[:3] != expected

            if panel_id == 'plan':
                assert surface.get_at((header.right - 1, body.centery))[:3] != expected
            else:
                assert surface.get_at((header.right, body.centery))[:3] == expected
                assert surface.get_at((header.right - 1, body.centery))[:3] != expected
    finally:
        pygame.quit()


def test_side_panel_footers_summarize_activity_and_align_with_focused_footer(
    tmp_path: Path,
) -> None:
    from dandy_ide.domain.planning import WorkStatus
    from dandy_ide.infrastructure.workspace_renderer.panel_footer import summarize_side_footer

    pygame.font.init()
    try:
        ide = _build_ide(tmp_path)
        ide.planning.library.specifications.clear()
        ide.planning.library.selected_spec_id = None

        discover_idle = summarize_side_footer('discover', ide)
        assert discover_idle.label == 'Chats'
        assert discover_idle.value == ''
        assert discover_idle.centered is True
        assert summarize_side_footer('spec', ide).label == 'No specs'
        assert summarize_side_footer('plan', ide).label == 'Locked'

        chat = ide.create_discover_chat('Check architecture')
        discover_active = summarize_side_footer('discover', ide)
        assert discover_active.label == 'Chats'
        assert discover_active.value == ''
        assert discover_active.centered is True
        chat.has_new_output = True
        assert summarize_side_footer('discover', ide).label == 'New reply'
        assert summarize_side_footer('discover', ide).dot_role == 'accent'
        chat.running = True
        assert summarize_side_footer('discover', ide).label == 'Thinking'
        assert summarize_side_footer('discover', ide).dot_role == 'status_in_progress'

        spec = ide.create_spec('Build side panel hint bars')
        spec.zero_state_working = True
        assert summarize_side_footer('spec', ide).label == 'Zero state'
        spec.zero_state_working = False
        spec.complete_zero_state(['Layout ready'])
        assert summarize_side_footer('spec', ide).label == 'Add criteria'
        ide.add_criterion('Aligned with focused footer', spec.id)
        ide.add_criterion('Shows live status', spec.id)
        spec.completed_criteria = [spec.criteria[0]]
        summary = summarize_side_footer('spec', ide)
        assert summary.label == 'Criteria'
        assert summary.value == '1/2'
        spec.validating_criteria = True
        assert summarize_side_footer('spec', ide).label == 'Validating'
        spec.validating_criteria = False

        assert summarize_side_footer('plan', ide).label == 'No plans'
        plan = ide.create_plan('Footer Polish', 'Add hint bars', spec_id=spec.id)
        t1 = ide.create_task('Implement helper', plan_id=plan.id)
        t2 = ide.create_task('Write tests', plan_id=plan.id)
        ide.set_task_status(WorkStatus.COMPLETE, t1.id)
        assert summarize_side_footer('plan', ide).label == 'Tasks'
        assert summarize_side_footer('plan', ide).value == '1/2'
        plan.status = WorkStatus.APPROVED
        plan.approval_countdown = 3.8
        countdown_summary = summarize_side_footer('plan', ide)
        assert countdown_summary.label == 'Starting'
        assert countdown_summary.value == '4s'
        plan.approval_countdown = 0.0
        ide.record_deviation('Adjusted padding', task_id=t2.id)
        assert summarize_side_footer('plan', ide).label == 'Deviations'
        assert summarize_side_footer('plan', ide).value == '1'
        plan.status = WorkStatus.IN_PROGRESS
        assert summarize_side_footer('plan', ide).label == 'Running'
        assert summarize_side_footer('plan', ide).value == '1/2'

        ide.select_panel('explore')
        ide.tick(1.0)
        rects = layout((1440, 900), ide)
        explore_footer = rects['footers']['explore']
        for side_id in ('discover', 'spec', 'plan'):
            side_footer = rects['footers'][side_id]
            assert side_footer.top == explore_footer.top
            assert side_footer.bottom == explore_footer.bottom
            assert side_footer.top > rects['panels'][side_id].bottom
    finally:
        pygame.quit()


def test_command_palette_scales_up_to_70_percent_viewport_height(tmp_path: Path) -> None:
    pygame.font.init()
    try:
        for index in range(24):
            (tmp_path / f'module_{index:02d}.py').write_text('x = 1\n', encoding='utf-8')
        ide = _build_ide(tmp_path)
        ide.open_command_palette()

        tall_rects = layout((1920, 1080), ide)
        tall_palette = tall_rects['palette']
        assert tall_palette is not None
        assert tall_palette['rect'].height <= int(round(1080 * 0.70))
        assert tall_palette['visible_capacity'] > 10
        assert len(tall_palette['rows']) == tall_palette['visible_capacity']

        compact_rects = layout((1024, 640), ide)
        compact_palette = compact_rects['palette']
        assert compact_palette is not None
        assert compact_palette['rect'].height <= int(round(640 * 0.70))
        assert compact_palette['visible_capacity'] < tall_palette['visible_capacity']
    finally:
        pygame.quit()


def test_discover_thinking_badge_animates_dandy_top_hat_across_themes_and_scales():
    from dandy_ide.domain.theme import build_theme
    from dandy_ide.infrastructure.fonts import load_font
    from dandy_ide.infrastructure.workspace_renderer.discover_thinking import draw_thinking_badge
    from dandy_ide.infrastructure.workspace_renderer.widgets import Painter

    pygame.font.init()
    try:
        for mode in ('dark', 'light'):
            for scale in (1.0, 1.5):
                theme = build_theme(mode)
                font = load_font(14, scale)
                small_font = load_font(12, scale)
                surface_a = pygame.Surface((260, 80))
                surface_b = pygame.Surface((260, 80))
                surface_a.fill(theme.background)
                surface_b.fill(theme.background)
                rect = pygame.Rect(10, 10, 240, 60)

                painter_a = Painter(surface_a, font, small_font, theme=theme, scale=scale)
                painter_b = Painter(surface_b, font, small_font, theme=theme, scale=scale)
                draw_thinking_badge(painter_a, rect, pulse_clock=0.4)
                draw_thinking_badge(painter_b, rect, pulse_clock=1.35)

                bytes_a = pygame.image.tobytes(surface_a, 'RGBA')
                bytes_b = pygame.image.tobytes(surface_b, 'RGBA')
                assert bytes_a != bytes_b
                assert surface_a.get_at((rect.left, rect.top))[:3] == theme.background
                assert surface_a.get_at((rect.left + 120, rect.top))[:3] == theme.background

                draw_thinking_badge(painter_a, pygame.Rect(0, 0, 12, 12), pulse_clock=0.5)
    finally:
        pygame.quit()


def test_all_four_panels_use_theme_accent_for_focused_display_header(tmp_path):
    from dandy_ide.domain.theme import build_theme
    from dandy_ide.infrastructure.workspace_renderer import WorkspaceRenderer

    pygame.font.init()
    try:
        (tmp_path / 'main.py').write_text("print('hi')\n", encoding='utf-8')
        ide = _build_ide(tmp_path)
        spec = ide.create_spec('Ship unified focus headers')
        ide.add_criterion('All four panels share theme accent', spec.id)
        spec.complete_zero_state(['Panels exist'])
        plan = ide.create_plan('Header Focus', 'Unified focus rail', spec.id)
        ide.create_task('Verify focus rail', plan.id)
        chat = ide.create_discover_chat('Focus Rail Check')
        chat.add_user_message('Hello')
        ide.tick(1.0)

        surface = pygame.Surface((1280, 800))
        renderer = WorkspaceRenderer(surface)
        theme = build_theme('dark')
        expected = theme.accent

        ide.select_panel('explore')
        ide.explorer.explorer.focus_area = 'viewer'
        ide.tick(1.0)
        rects = renderer.render(ide)
        vh = rects['widgets']['explore']['viewer_header']
        assert surface.get_at((vh.centerx, vh.bottom - 1))[:3] == expected

        ide.select_panel('discover')
        ide.discover.set_focus_area('chat')
        ide.tick(1.0)
        rects = renderer.render(ide)
        ch = rects['widgets']['discover']['chat_header']
        assert surface.get_at((ch.centerx, ch.bottom - 1))[:3] == expected

        ide.select_panel('spec')
        ide.set_spec_focus_area('detail')
        ide.tick(1.0)
        rects = renderer.render(ide)
        sh = rects['widgets']['spec']['detail_header']
        assert surface.get_at((sh.centerx, sh.bottom - 1))[:3] == expected

        ide.select_panel('plan')
        ide.set_plan_focus_area('tasks')
        ide.tick(1.0)
        rects = renderer.render(ide)
        ph = rects['widgets']['plan']['detail_header']
        assert surface.get_at((ph.centerx, ph.bottom - 1))[:3] == expected
    finally:
        pygame.quit()


def test_painter_clip_prefix_bounds_overflow_for_monospace_and_proportional_fonts() -> None:
    pygame.font.init()
    try:
        surface = pygame.Surface((400, 120))
        monospace_font = load_font(13, 1.0, family='Iosevka Mono')
        proportional_font = load_font(13, 1.0, family='Inter')
        painter = Painter(surface, load_font(15, 1.0), monospace_font, scale=1.0)

        for font in (monospace_font, proportional_font):
            assert painter._clip_prefix(font, '', 100) == ('', False)
            assert painter._clip_prefix(font, 'hello', 0) == ('', True)
            assert painter._clip_prefix(font, 'Short', 200) == ('Short', False)

            huge_text = 'Long specification title with many words ' * 200
            prefix, truncated = painter._clip_prefix(font, huge_text, 120)
            assert truncated is True
            assert huge_text.startswith(prefix)
            assert len(prefix) < 40
            assert font.size(prefix)[0] > 120

            mixed_unicode = '✓ Completed criterion → ' + ('details ' * 100)
            uni_prefix, uni_truncated = painter._clip_prefix(font, mixed_unicode, 120)
            assert uni_truncated is True
            assert mixed_unicode.startswith(uni_prefix)
            assert font.size(uni_prefix)[0] > 120
    finally:
        pygame.quit()


def test_painter_clipped_fades_overflow_into_any_background_and_reuses_scratch() -> None:
    from dandy_ide.domain.theme import build_theme

    pygame.font.init()
    try:
        for mode, family in (('dark', 'Iosevka Mono'), ('light', 'Inter')):
            theme = build_theme(mode)
            bg = theme.selected_row
            fg = theme.text
            font = load_font(13, 1.0, family=family)
            surface = pygame.Surface((260, 60))
            surface.fill(bg)
            painter = Painter(
                surface, load_font(15, 1.0, family=family), font, theme=theme, scale=1.0
            )

            short_rect = pygame.Rect(8, 4, 240, 22)
            painter.clipped('Short', short_rect, fg, small=True, pad=0)
            assert painter._fade_scratch_surface is None
            assert len(painter._fade_mask_cache) == 0

            clip_rect = pygame.Rect(8, 30, 120, 22)
            overflow_text = 'W' * 40
            painter.clipped(overflow_text, clip_rect, fg, small=True, pad=0)

            scratch_after_first = painter._fade_scratch_surface
            assert scratch_after_first is not None
            assert len(painter._fade_mask_cache) == 1

            def _max_column_delta(x_pos: int) -> int:
                return max(
                    max(abs(surface.get_at((x_pos, y))[c] - bg[c]) for c in range(3))
                    for y in range(clip_rect.top, clip_rect.bottom)
                )

            solid_delta = max(
                _max_column_delta(x) for x in range(clip_rect.left + 4, clip_rect.left + 40)
            )
            mid_fade_delta = max(
                _max_column_delta(x) for x in range(clip_rect.right - 14, clip_rect.right - 8)
            )
            right_edge_delta = _max_column_delta(clip_rect.right - 1)
            assert solid_delta > 60
            assert mid_fade_delta < solid_delta
            assert right_edge_delta <= 4

            painter.clipped(overflow_text, clip_rect, fg, small=True, pad=0)
            assert painter._fade_scratch_surface is scratch_after_first

            slide_rect = pygame.Rect(8, 30, 90, 22)
            surface.fill(bg, clip_rect)
            painter.clipped(overflow_text, slide_rect, fg, small=True, pad=0, fit_width=140)
            assert _max_column_delta(slide_rect.right - 1) <= 4
            assert _max_column_delta(slide_rect.right + 2) == 0

            painter.clear_caches()
            assert len(painter._prefix_cache) == 0
            assert len(painter._fade_mask_cache) == 0
            assert painter._fade_scratch_surface is None
    finally:
        pygame.quit()


def test_palette_highlighted_title_fades_overflow_cleanly() -> None:
    from dandy_ide.domain.theme import build_theme
    from dandy_ide.infrastructure.workspace_renderer.palette import _draw_highlighted_title

    pygame.font.init()
    try:
        theme = build_theme('dark')
        bg = theme.selected_row
        surface = pygame.Surface((220, 40))
        surface.fill(bg)
        font = load_font(13, 1.0, family='Inter')
        painter = Painter(surface, load_font(15, 1.0), font, theme=theme, scale=1.0)
        rect = pygame.Rect(10, 8, 120, 22)
        _draw_highlighted_title(
            painter,
            'workspace_renderer_command_palette_overflow_item_name.py',
            'cmd',
            rect,
            theme.text,
            theme.accent,
        )
        right_edge_delta = max(
            max(abs(surface.get_at((rect.right - 1, y))[c] - bg[c]) for c in range(3))
            for y in range(rect.top, rect.bottom)
        )
        assert right_edge_delta <= 4
    finally:
        pygame.quit()


def test_explore_file_tree_and_console_use_svg_chevron_icons(tmp_path: Path) -> None:
    (tmp_path / 'pkg_open').mkdir()
    (tmp_path / 'pkg_open' / 'mod.py').write_text('x = 1\n', encoding='utf-8')
    (tmp_path / 'pkg_closed').mkdir()
    (tmp_path / 'pkg_closed' / 'item.py').write_text('y = 2\n', encoding='utf-8')

    pygame.font.init()
    try:
        ide = _build_ide(tmp_path)
        ide.settings.set('typography.interface_font', 'Inter')
        ide.explorer.explorer.expanded.add(str(tmp_path / 'pkg_open'))
        ide.select_panel('explore')
        ide.tick(1.0)

        surface = pygame.Surface((1440, 900))
        renderer = WorkspaceRenderer(surface)

        called_icons: list[str] = []
        original_icon = Painter.icon

        def _spy_icon(self, name, *args, **kwargs):
            called_icons.append(name)
            return original_icon(self, name, *args, **kwargs)

        Painter.icon = _spy_icon  # type: ignore[method-assign]
        try:
            renderer.render(ide)
        finally:
            Painter.icon = original_icon  # type: ignore[method-assign]

        assert 'ui/chevron_down' in called_icons
        assert 'ui/chevron_right' in called_icons
    finally:
        pygame.quit()


def test_code_font_is_used_in_explore_viewer_discover_code_blocks_and_console_output(
    tmp_path: Path,
) -> None:
    sample = tmp_path / 'demo.py'
    sample.write_text('def greet():\n    return 42\n', encoding='utf-8')

    pygame.font.init()
    try:
        ide = _build_ide(tmp_path)
        ide.settings.interface_font = 'Inter'
        ide.settings.interface_font_size = 13
        ide.settings.code_font = 'JetBrains Mono'
        ide.settings.code_font_size = 16
        ide.explorer_open_file(str(sample))
        chat = ide.discover.library.create_chat('Code Font Scope Check')
        chat.add_assistant_message(
            'Prose paragraph stays in interface font.\n\n```python\nvalue = 123\n```'
        )
        spec = ide.create_spec('End state prose stays in interface font', name='Font Spec')
        ide.add_criterion('Criterion stays in interface font', spec.id)
        spec.complete_zero_state(['Fact stays in interface font'])
        plan = ide.create_plan('Font Plan', 'Planned state stays in interface font', spec.id)
        task = ide.create_task('Task stays in interface font', plan.id)
        dev = ide.record_deviation('Deviation stays in interface font', task_id=task.id)
        ide.console.console.entries.clear()

        surface = pygame.Surface((1440, 900))
        renderer = WorkspaceRenderer(surface)

        glyph_calls: list[tuple[pygame.font.Font, str]] = []
        original_glyphs = Painter.glyphs

        def _spy_glyphs(self, font, text, color):
            glyph_calls.append((font, text))
            return original_glyphs(self, font, text, color)

        Painter.glyphs = _spy_glyphs  # type: ignore[method-assign]
        try:
            ide.select_panel('explore')
            ide.tick(1.0)
            glyph_calls.clear()
            renderer.render(ide)
            code_font = renderer.code_font
            assert code_font is not renderer.small_font
            assert any(f is code_font and 'greet' in text for f, text in glyph_calls)

            ide.select_panel('discover')
            ide.tick(1.0)
            glyph_calls.clear()
            renderer.render(ide)
            assert any(f is code_font and 'value' in text for f, text in glyph_calls)
            assert any(f is renderer.small_font and 'Prose' in text for f, text in glyph_calls)
            assert not any(f is code_font and 'Prose' in text for f, text in glyph_calls)

            for panel_id in ('spec', 'plan'):
                ide.select_panel(panel_id)
                ide.tick(1.0)
                ide.console.console.entries.clear()
                glyph_calls.clear()
                renderer.render(ide)
                assert not any(f is code_font for f, _text in glyph_calls)

            ide.inspect_deviation(dev.id)
            ide.tick(1.0)
            ide.console.console.entries.clear()
            glyph_calls.clear()
            renderer.render(ide)
            assert not any(f is code_font for f, _text in glyph_calls)
            ide.close_deviation_inspector()

            ide.console.console.append(
                ConsoleEntry(
                    timestamp='08:30:00',
                    kind=ConsoleEntryKind.TOOL,
                    source='read_file',
                    message='console_output_marker.py',
                )
            )
            glyph_calls.clear()
            renderer.render(ide)
            assert any(
                f is code_font and 'console_output_marker.py' in text for f, text in glyph_calls
            )

            ide.toggle_agent_console()
            ide.tick(1.0)
            glyph_calls.clear()
            renderer.render(ide)
            assert any(
                f is code_font and 'console_output_marker.py' in text for f, text in glyph_calls
            )
            assert any(f is code_font and 'read_file' in text for f, text in glyph_calls)
            assert not any(f is code_font and 'Agent Console' in text for f, text in glyph_calls)
        finally:
            Painter.glyphs = original_glyphs  # type: ignore[method-assign]
    finally:
        pygame.quit()


def test_spec_validating_shows_list_row_header_pill_and_criteria_heading(tmp_path: Path) -> None:
    pygame.font.init()
    try:
        ide = _build_ide(tmp_path)
        spec = ide.create_spec('Ship validation indicators', name='Validation Cues')
        spec.complete_zero_state(['Spec detail renders criteria checklist'])
        ide.add_criterion('Status pill displays Validating', spec.id)
        spec.validating_criteria = True
        ide.select_panel('spec')
        ide.tick(1.0)

        surface = pygame.Surface((1440, 900))
        renderer = WorkspaceRenderer(surface)
        rendered_texts: list[str] = []
        original_glyphs = Painter.glyphs

        def _spy_glyphs(self, font, text, color):
            rendered_texts.append(text)
            return original_glyphs(self, font, text, color)

        Painter.glyphs = _spy_glyphs  # type: ignore[method-assign]
        try:
            renderer.render(ide)
        finally:
            Painter.glyphs = original_glyphs  # type: ignore[method-assign]

        assert 'Validating…' in rendered_texts
        assert 'Validating' in rendered_texts
        assert any('validating' in text for text in rendered_texts)
    finally:
        pygame.quit()


def test_focused_panel_header_uses_distinct_subtle_background_across_themes(tmp_path: Path) -> None:
    pygame.font.init()
    try:
        for mode in ('dark', 'light', 'cyan_light', 'one_dark', 'rose_pine'):
            ide = _build_ide(tmp_path)
            ide.settings.set('appearance.theme', mode)
            ide.select_panel('spec')
            ide.tick(1.0)

            surface = pygame.Surface((1440, 900))
            renderer = WorkspaceRenderer(surface)
            rects = renderer.render(ide)

            focused_header = rects['headers']['spec']
            unfocused_header = rects['headers']['discover']
            focused_pixel = surface.get_at((focused_header.left + 6, focused_header.top + 4))[:3]
            unfocused_pixel = surface.get_at((unfocused_header.left + 6, unfocused_header.top + 4))[
                :3
            ]

            assert focused_pixel == ide.theme.panel_header_focused_bg
            assert unfocused_pixel == ide.theme.surface
            assert focused_pixel != unfocused_pixel
    finally:
        pygame.quit()


@pytest.mark.parametrize('ui_scale', [1.0, 1.5])
def test_panel_headers_match_agent_console_titlebar_height(tmp_path: Path, ui_scale: float) -> None:
    ide = _build_ide(tmp_path, ui_scale=ui_scale)
    viewport = (1920, 1200) if ui_scale > 1.0 else (1440, 900)

    collapsed_rects = layout(viewport, ide)
    collapsed_console_h = collapsed_rects['agent_console']['header'].height
    for panel_id in PANEL_IDS:
        assert collapsed_rects['headers'][panel_id].height == collapsed_console_h

    ide.toggle_agent_console(open_state=True)
    ide.tick(1.0)
    expanded_rects = layout(viewport, ide)
    expanded_console_h = expanded_rects['agent_console']['header'].height
    assert expanded_console_h == collapsed_console_h
    for panel_id in PANEL_IDS:
        assert expanded_rects['headers'][panel_id].height == expanded_console_h


def test_dangerous_shell_entry_uses_red_danger_color(tmp_path: Path) -> None:
    from dandy_ide.infrastructure.workspace_renderer.console import _kind_color

    ide = _build_ide(tmp_path)
    pygame.font.init()
    try:
        theme = ide.theme
        painter = Painter(
            pygame.Surface((400, 200)),
            load_font(14, 1.0),
            load_font(12, 1.0),
            theme=theme,
            scale=1.0,
        )
        dangerous = ConsoleEntry(
            '10:00:00',
            ConsoleEntryKind.SHELL,
            'run_tests',
            'tests/domain/test_console.py',
            is_dangerous=True,
        )
        benign = ConsoleEntry('10:00:01', ConsoleEntryKind.SHELL, 'bash', 'ls -la')
        assert _kind_color(painter, dangerous) == theme.color('status_errored')
        assert _kind_color(painter, benign) == theme.warning
    finally:
        pygame.quit()


def test_spec_list_renders_completed_divider_reorder_controls_and_vertical_parity(
    tmp_path: Path,
) -> None:
    from dandy_ide.domain.planning import WorkStatus

    pygame.font.init()
    try:
        ide = _build_ide(tmp_path)
        ide.planning.library.specifications.clear()
        ide.planning.library.selected_spec_id = None

        done_spec = ide.create_spec('Shipped baseline', name='Baseline Shipped')
        done_spec.complete_zero_state(['Baseline shipped'])
        ide.add_criterion('Shipped cleanly', done_spec.id)
        ide.set_spec_status(WorkStatus.COMPLETE, done_spec.id)

        older_open = ide.create_spec('Refine command search', name='Command Search')
        older_open.complete_zero_state(['Search exists'])
        ide.add_criterion('Fast fuzzy match', older_open.id)

        newest_open = ide.create_spec('Priority spec ordering', name='Spec Ordering')
        newest_open.complete_zero_state(['Specs exist'])
        ide.add_criterion('Newest spec at top', newest_open.id)

        ide.select_spec(older_open.id)
        ide.select_panel('spec')
        ide.set_spec_focus_area('list')
        ide.tick(1.0)

        surface = pygame.Surface((1440, 900))
        renderer = WorkspaceRenderer(surface)
        full_scene = renderer.render(ide)
        full_spec = full_scene['widgets']['spec']

        assert [spec_id for spec_id, _rect in full_spec['cards']] == [
            newest_open.id,
            older_open.id,
            done_spec.id,
        ]
        assert len(full_spec['spec_rows']) == 3
        dividers = full_spec['section_dividers']
        assert len(dividers) == 1
        div_label, div_rect = dividers[0]
        assert div_label == 'COMPLETED'
        open_bottom = full_spec['cards'][1][1].bottom
        done_top = full_spec['cards'][2][1].top
        assert open_bottom <= div_rect.top
        assert div_rect.bottom <= done_top

        ide.select_panel('plan')
        ide.tick(1.0)
        info_scene = renderer.render(ide)
        info_spec = info_scene['widgets']['spec']
        assert [rect.top for _id, rect in info_spec['cards']] == [
            rect.top for _id, rect in full_spec['cards']
        ]
        assert info_spec['section_dividers'][0][1].top == div_rect.top

        from dandy_ide.domain.workspace import PanelViewState
        from dandy_ide.infrastructure.workspace_renderer import layout_spec
        from dandy_ide.infrastructure.workspace_renderer.metrics import metrics_for_scale

        compact_spec = layout_spec.widgets(
            pygame.Rect(0, 24, 110, 400),
            pygame.Rect(0, 0, 110, 24),
            PanelViewState.COMPACT,
            ide.planning.library,
            metrics_for_scale(1.0),
        )
        assert [spec_id for spec_id, _rect in compact_spec['compact_rows']] == [
            newest_open.id,
            older_open.id,
            done_spec.id,
        ]
        divider_y = compact_spec['compact_divider_y']
        assert compact_spec['compact_rows'][1][1].bottom < divider_y
        assert divider_y < compact_spec['compact_rows'][2][1].top
    finally:
        pygame.quit()


@pytest.mark.parametrize('scale', [1.0, 1.5])
def test_code_line_height_uses_compact_spacing(scale: float) -> None:
    from dandy_ide.infrastructure.workspace_renderer.code_view import (
        CODE_LINE_GAP,
        code_line_height,
    )

    pygame.font.init()
    try:
        code_font = load_font(13, scale, family='Iosevka Mono')
        painter = Painter(
            pygame.Surface((200, 100)),
            load_font(15, scale),
            load_font(13, scale),
            code_font=code_font,
            scale=scale,
        )
        assert CODE_LINE_GAP == 3
        assert code_line_height(painter) == code_font.get_height() + painter.scaled_pixels(3)
    finally:
        pygame.quit()


def test_plan_tasks_wrap_full_text_inline_without_bottom_preview_box(tmp_path: Path) -> None:
    pygame.font.init()
    try:
        ide = _build_ide(tmp_path)
        plan = ide.planning.library.selected_plan
        assert plan is not None
        short_task = ide.create_task('Short task', plan_id=plan.id)
        long_task = ide.create_task(
            'Implement atomic state persistence using a sibling temporary file, fsync the file descriptor before replacing workspace.json, and verify recovery from a rolling backup snapshot.',
            plan_id=plan.id,
        )
        long_task.output = 'Completed implementation and verified atomic rename tests.'
        ide.select_task(long_task.id)
        ide.select_panel('plan')
        ide.set_plan_focus_area('tasks')
        ide.tick(1.0)

        surface = pygame.Surface((1440, 900))
        renderer = WorkspaceRenderer(surface)
        rects = renderer.render(ide)
        plan_widgets = rects['widgets']['plan']

        assert 'task_output_box' not in plan_widgets

        rows_by_id = {
            task_id: (row_rect, status_rect)
            for task_id, row_rect, status_rect in plan_widgets['task_rows']
        }
        row_lines = plan_widgets['task_row_lines']

        assert short_task.id in rows_by_id
        assert long_task.id in rows_by_id
        short_row, _ = rows_by_id[short_task.id]
        long_row, long_status = rows_by_id[long_task.id]

        long_lines, line_height, pad_top = row_lines[long_task.id]
        assert len(long_lines) >= 2
        assert ' '.join(long_lines) == long_task.instructions
        assert long_row.height > short_row.height
        text_bottom = long_row.top + pad_top + len(long_lines) * line_height
        assert long_status.top >= text_bottom
        assert long_status.left < long_row.centerx
        assert long_status.bottom <= long_row.bottom
    finally:
        pygame.quit()


def test_spec_criteria_wrap_full_text_inline_with_pixel_scroll(tmp_path: Path) -> None:
    pygame.font.init()
    try:
        ide = _build_ide(tmp_path)
        spec = ide.create_spec(
            'Verify multi-line criteria wrapping and pixel scroll',
            name='Wrapped Criteria Spec',
            mode='full',
        )
        spec.complete_zero_state(['Zero state ready'])
        short_text = 'Short criterion'
        long_text = (
            'Ensure every completion criterion wraps cleanly across as many lines as needed '
            'without trimming any words, while scrolling smoothly whenever criteria exceed '
            'the visible viewport height.'
        )
        ide.add_criterion(short_text, spec.id)
        ide.add_criterion(long_text, spec.id)
        for index in range(6):
            ide.add_criterion(
                f'Additional overflowing criterion #{index + 1} with enough detail to trigger scrolling cleanly.',
                spec.id,
            )
        ide.select_spec(spec.id)
        ide.select_panel('spec')
        ide.set_spec_focus_area('detail')
        ide.tick(1.0)

        surface = pygame.Surface((1024, 640))
        renderer = WorkspaceRenderer(surface)
        rects = renderer.render(ide)
        spec_widgets = rects['widgets']['spec']

        rows_by_idx = {
            idx: (row_rect, remove_rect)
            for idx, row_rect, remove_rect in spec_widgets['criteria_rows']
        }
        row_lines = spec_widgets['criteria_row_lines']

        assert 0 in rows_by_idx and 1 in rows_by_idx
        short_row, _ = rows_by_idx[0]
        long_row, long_remove = rows_by_idx[1]
        long_lines, line_height, pad_y = row_lines[1]

        assert len(long_lines) >= 2
        assert ' '.join(long_lines) == long_text
        assert long_row.height > short_row.height
        assert long_row.height >= 2 * pad_y + len(long_lines) * line_height
        first_line_cy = long_row.top + pad_y + line_height // 2
        assert abs(long_remove.centery - first_line_cy) <= 1

        total_h = spec_widgets['detail_total']
        cap_h = spec_widgets['detail_capacity']
        assert total_h > cap_h
        ide.scroll_spec_detail(total_h - cap_h, max_scroll=total_h - cap_h)
        scrolled_rects = renderer.render(ide)
        scrolled_indices = [
            idx for idx, _row, _rm in scrolled_rects['widgets']['spec']['criteria_rows']
        ]
        assert len(spec.criteria) - 1 in scrolled_indices
    finally:
        pygame.quit()


def test_spec_detail_header_omits_jump_to_plans_button(tmp_path: Path) -> None:
    ide = _build_ide(tmp_path)
    ide.select_panel('spec')
    ide.tick(1.0)
    full_widgets = layout((1440, 900), ide)['widgets']['spec']
    assert 'view_plans' not in full_widgets
    assert 'generate_plans' in full_widgets

    quick_spec = ide.create_spec('Quick tweak', name='Quick Spec', mode='quick')
    ide.create_plan('Quick Plan', 'Quick state', spec_id=quick_spec.id)
    ide.select_spec(quick_spec.id)
    quick_widgets = layout((1440, 900), ide)['widgets']['spec']
    assert 'view_plans' not in quick_widgets


def test_plan_planned_state_area_fits_seven_lines(tmp_path: Path) -> None:
    pygame.font.init()
    try:
        ide = _build_ide(tmp_path)
        plan = ide.planning.library.selected_plan
        assert plan is not None
        plan.planned_state = '\n'.join(f'Planned state line {i}' for i in range(1, 8))
        ide.select_panel('plan')
        ide.tick(1.0)

        surface = pygame.Surface((1440, 900))
        renderer = WorkspaceRenderer(surface)
        rects = renderer.render(ide)
        state_rect = rects['widgets']['plan']['edit_plan_state']

        lines, capacity, _line_h = renderer.painter._wrapped_lines_for_box(
            state_rect, plan.planned_state, renderer.painter.small_font, pad=0
        )
        assert len(lines) == 7
        assert capacity == 7
    finally:
        pygame.quit()


def test_discover_thinking_sparkles_grow_10px_per_second_and_clamp_at_panel_edge(
    tmp_path: Path,
) -> None:
    from dandy_ide.domain.theme import build_theme
    from dandy_ide.infrastructure.workspace_renderer.discover_thinking import (
        THINKING_BASE_WIDTH_PX,
        THINKING_GROWTH_PX_PER_SECOND,
        draw_thinking_badge,
        thinking_indicator_width,
    )

    assert THINKING_GROWTH_PX_PER_SECOND == 10.0
    assert thinking_indicator_width(600, 1.0, 0.0) == int(THINKING_BASE_WIDTH_PX)
    assert thinking_indicator_width(600, 1.0, 10.0) == int(THINKING_BASE_WIDTH_PX + 100)
    assert thinking_indicator_width(600, 1.0, 120.0) == 600
    assert thinking_indicator_width(900, 1.5, 10.0) == int(
        round((THINKING_BASE_WIDTH_PX + 100) * 1.5)
    )

    ide = _build_ide(tmp_path)
    chat = ide.create_discover_chat('Long analysis')
    chat.running = True
    ide.tick(2.5)
    assert chat.thinking_elapsed == pytest.approx(2.5)
    chat.add_assistant_message('Done')
    assert chat.running is False
    assert chat.thinking_elapsed == 0.0

    pygame.font.init()
    try:
        theme = build_theme('dark')
        surface_short = pygame.Surface((500, 60))
        surface_long = pygame.Surface((500, 60))
        surface_short.fill(theme.background)
        surface_long.fill(theme.background)
        rect = pygame.Rect(10, 10, 480, 40)

        painter_short = Painter(
            surface_short, load_font(14, 1.0), load_font(12, 1.0), theme=theme, scale=1.0
        )
        painter_long = Painter(
            surface_long, load_font(14, 1.0), load_font(12, 1.0), theme=theme, scale=1.0
        )
        draw_thinking_badge(painter_short, rect, pulse_clock=1.2, thinking_elapsed=0.0)
        draw_thinking_badge(painter_long, rect, pulse_clock=1.2, thinking_elapsed=30.0)

        short_far_pixels = sum(
            1
            for x in range(180, 440, 2)
            for y in range(rect.top, rect.bottom, 2)
            if surface_short.get_at((x, y))[:3] != theme.background
        )
        long_far_pixels = sum(
            1
            for x in range(180, 440, 2)
            for y in range(rect.top, rect.bottom, 2)
            if surface_long.get_at((x, y))[:3] != theme.background
        )
        assert short_far_pixels == 0
        assert long_far_pixels > 20
    finally:
        pygame.quit()


def test_discover_thinking_sparkles_move_rightward_at_constant_velocity_while_expanding() -> None:
    from dandy_ide.domain.theme import build_theme
    from dandy_ide.infrastructure.workspace_renderer.discover_thinking import (
        _SPARKS,
        active_spark_positions,
        draw_thinking_badge,
    )

    dt = 0.25
    for start_clock, start_len in ((0.4, 100.0), (120.0, 100.0), (120.0, 340.0), (500.0, 720.0)):
        before = {
            (track_idx, spark_id): x_px
            for track_idx, spark_id, x_px, _fade in active_spark_positions(start_clock, start_len)
        }
        after = {
            (track_idx, spark_id): x_px
            for track_idx, spark_id, x_px, _fade in active_spark_positions(
                start_clock + dt, start_len + 10.0 * dt
            )
        }
        common = set(before) & set(after)
        assert len(common) >= (4 if start_len < 150.0 else len(_SPARKS))
        for track_idx, spark_id in common:
            dx = after[(track_idx, spark_id)] - before[(track_idx, spark_id)]
            assert dx > 0.0
            assert dx == pytest.approx(_SPARKS[track_idx].speed_px * dt, abs=1e-6)

    pygame.font.init()
    try:
        theme = build_theme('dark')
        surface = pygame.Surface((600, 60))
        rect = pygame.Rect(10, 10, 560, 40)
        painter = Painter(surface, load_font(14, 1.0), load_font(12, 1.0), theme=theme, scale=1.0)
        draw_thinking_badge(painter, rect, pulse_clock=50.0, thinking_elapsed=0.0)
        hi_first = painter._scratch_surfaces['discover_thinking_hi']
        draw_thinking_badge(painter, rect, pulse_clock=50.1, thinking_elapsed=0.1)
        assert painter._scratch_surfaces['discover_thinking_hi'] is hi_first
        painter.clear_caches()
        assert not painter._scratch_surfaces
    finally:
        pygame.quit()


def test_collapsed_agent_console_pulses_with_focused_panel_titlebar_color(tmp_path: Path) -> None:
    from dandy_ide.domain.console import ConsoleEntry, ConsoleEntryKind

    pygame.font.init()
    try:
        for mode in ('dark', 'light', 'cyan_light', 'one_dark', 'rose_pine'):
            ide = _build_ide(tmp_path)
            ide.settings.set('appearance.theme', mode)
            ide.console.clear()
            ide.console.collapse(animated=False)
            ide.tick(1.0)

            surface = pygame.Surface((1280, 720))
            renderer = WorkspaceRenderer(surface)

            scene = renderer.render(ide)
            header = scene['agent_console']['header']
            sample_point = (header.centerx, header.top + 3)
            assert surface.get_at(sample_point)[:3] == ide.theme.surface

            for kind in (ConsoleEntryKind.TOOL, ConsoleEntryKind.DEVIATION, ConsoleEntryKind.ERROR):
                ide.console.console.append(
                    ConsoleEntry(
                        timestamp='12:00:00', kind=kind, source='Agent', message='Pulse check'
                    )
                )
                assert ide.console.console.pulse.intensity == pytest.approx(1.0)
                renderer.render(ide)
                assert surface.get_at(sample_point)[:3] == ide.theme.panel_header_focused_bg

            ide.console.tick(1.0)
            assert not ide.console.console.pulse.active
            renderer.render(ide)
            assert surface.get_at(sample_point)[:3] == ide.theme.surface
    finally:
        pygame.quit()


def test_selected_list_items_have_no_left_border_stripe(tmp_path: Path) -> None:
    pygame.font.init()
    try:
        ide = _build_ide(tmp_path)
        chat = ide.create_discover_chat('Inspect list rows')
        spec = ide.create_spec('Clean list selection', name='List polish')
        ide.add_criterion('Selected rows have no left border', spec.id)
        spec.complete_zero_state(['Checked'])
        plan = ide.create_plan('Row cleanup', planned_state='Remove left stripe', spec_id=spec.id)
        ide.create_task('Check selected row edge', plan.id)
        ide.tick(1.0)

        surface = pygame.Surface((1440, 900))
        renderer = WorkspaceRenderer(surface)

        ide.select_panel('explore')
        ide.tick(1.0)
        scene = renderer.render(ide)
        selected_tree_rect = next(
            row_rect
            for path, _is_dir, row_rect in scene['widgets']['explore']['tree_rows']
            if path in (ide.explorer.explorer.selected_path, ide.explorer.explorer.selected_file)
        )
        assert (
            surface.get_at((selected_tree_rect.left, selected_tree_rect.centery))[:3]
            == ide.theme.selected_row
        )

        ide.select_panel('discover')
        ide.select_discover_chat(chat.id)
        ide.tick(1.0)
        scene = renderer.render(ide)
        selected_chat_rect = next(
            row_rect
            for chat_id, row_rect in scene['widgets']['discover']['chat_rows']
            if chat_id == chat.id
        )
        assert (
            surface.get_at((selected_chat_rect.left, selected_chat_rect.centery))[:3]
            == ide.theme.selected_row
        )

        ide.select_panel('spec')
        ide.tick(1.0)
        scene = renderer.render(ide)
        selected_spec_rect = next(
            row_rect
            for spec_id, row_rect, *_ in scene['widgets']['spec']['spec_rows']
            if spec_id == spec.id
        )
        assert (
            surface.get_at((selected_spec_rect.left, selected_spec_rect.centery))[:3]
            == ide.theme.selected_row
        )

        ide.select_panel('plan')
        ide.tick(1.0)
        scene = renderer.render(ide)
        selected_plan_rect = next(
            row_rect
            for plan_id, row_rect, *_ in scene['widgets']['plan']['plan_rows']
            if plan_id == plan.id
        )
        assert (
            surface.get_at((selected_plan_rect.left, selected_plan_rect.centery))[:3]
            == ide.theme.selected_row
        )
        selected_task_rect = scene['widgets']['plan']['task_rows'][0][1]
        assert (
            surface.get_at((selected_task_rect.left, selected_task_rect.centery))[:3]
            == ide.theme.selected_row
        )
    finally:
        pygame.quit()


def test_discover_send_button_matches_spec_and_plan_add_buttons(tmp_path: Path) -> None:
    pygame.font.init()
    try:
        ide = _build_ide(tmp_path)
        chat = ide.create_discover_chat('Button parity')
        spec = ide.create_spec('Button parity spec', name='Parity')
        ide.add_criterion('Match composer buttons', spec.id)
        spec.complete_zero_state(['Checked'])
        ide.create_plan('Parity plan', planned_state='Match buttons', spec_id=spec.id)
        ide.tick(1.0)

        surface = pygame.Surface((1440, 900))
        renderer = WorkspaceRenderer(surface)

        ide.select_panel('discover')
        ide.select_discover_chat(chat.id)
        ide.tick(1.0)
        discover_scene = renderer.render(ide)
        send_rect = discover_scene['widgets']['discover']['send']
        assert surface.get_at((send_rect.left + 4, send_rect.top + 4))[:3] == ide.theme.surface
        assert surface.get_at((send_rect.centerx, send_rect.top))[:3] == ide.theme.border_strong

        ide.select_panel('spec')
        ide.tick(1.0)
        spec_scene = renderer.render(ide)
        add_criterion_rect = spec_scene['widgets']['spec']['add_criterion']

        ide.select_panel('plan')
        ide.tick(1.0)
        plan_scene = renderer.render(ide)
        add_task_rect = plan_scene['widgets']['plan']['add_task']

        assert send_rect.size == add_criterion_rect.size == add_task_rect.size
    finally:
        pygame.quit()


def test_generating_plans_drives_active_motion_footer_and_live_animation(tmp_path: Path) -> None:
    from dandy_ide.infrastructure.workspace_renderer.panel_footer import summarize_side_footer

    ide = _build_ide(tmp_path)
    spec = ide.create_spec('Build animated plan generation', name='Plan Gen')
    spec.classifying = False
    spec.complete_zero_state(['Ready'])
    ide.add_criterion('Live progress indicator while drafting', spec.id)
    ide.select_spec(spec.id)
    ide.select_panel('spec')
    ide.notice = ''
    ide._notice_remaining = 0.0
    ide.tick(5.0)
    assert ide.has_active_motion() is False

    spec.generating_plans = True
    assert ide.has_active_motion() is True
    plan_footer = summarize_side_footer('plan', ide)
    assert plan_footer.label == 'Drafting'
    assert plan_footer.value == '…'

    pygame.font.init()
    try:
        surf_a = pygame.Surface((1440, 900))
        surf_b = pygame.Surface((1440, 900))
        ide.workspace.pulse_clock = 0.25
        scene_a = WorkspaceRenderer(surf_a).render(ide)
        ide.workspace.pulse_clock = 1.05
        WorkspaceRenderer(surf_b).render(ide)

        gen_rect = scene_a['widgets']['spec']['generate_plans']
        plan_rect = scene_a['panels']['plan']
        btn_diff = sum(
            1
            for x in range(gen_rect.left, gen_rect.right, 2)
            for y in range(gen_rect.top, gen_rect.bottom, 2)
            if surf_a.get_at((x, y))[:3] != surf_b.get_at((x, y))[:3]
        )
        plan_diff = sum(
            1
            for x in range(plan_rect.left, plan_rect.right, 3)
            for y in range(plan_rect.top, plan_rect.bottom, 3)
            if surf_a.get_at((x, y))[:3] != surf_b.get_at((x, y))[:3]
        )
        assert btn_diff > 10
        assert plan_diff > 10
    finally:
        pygame.quit()


def test_discover_chat_bullets_use_universal_status_dot_without_breathing(tmp_path: Path) -> None:
    ide = _build_ide(tmp_path)
    viewed_chat = ide.create_discover_chat('Viewed chat')
    viewed_chat.add_assistant_message('Already read.', mark_unread=False)
    ready_chat = ide.create_discover_chat('Ready chat')
    ready_chat.add_assistant_message('Fresh reply!', mark_unread=True)
    running_chat = ide.create_discover_chat('Running chat')
    running_chat.running = True
    ide.select_panel('explore')
    ide.tick(1.0)

    pygame.font.init()
    try:
        surf_a = pygame.Surface((1440, 900))
        surf_b = pygame.Surface((1440, 900))
        ide.workspace.pulse_clock = 0.05
        scene_a = WorkspaceRenderer(surf_a).render(ide)
        ide.workspace.pulse_clock = 1.15
        WorkspaceRenderer(surf_b).render(ide)

        rows = dict(scene_a['widgets']['discover']['chat_rows'])
        running_rect = rows[running_chat.id]
        ready_rect = rows[ready_chat.id]
        viewed_rect = rows[viewed_chat.id]

        dot_x_running = running_rect.left + 8
        dot_x_ready = ready_rect.left + 8
        dot_x_viewed = viewed_rect.left + 8

        assert surf_a.get_at((dot_x_running, running_rect.centery))[:3] == ide.theme.color(
            'status_in_progress'
        )
        assert surf_b.get_at((dot_x_running, running_rect.centery))[:3] == ide.theme.color(
            'status_in_progress'
        )
        assert surf_a.get_at((dot_x_ready, ready_rect.centery))[:3] == ide.theme.color(
            'status_complete'
        )
        assert surf_a.get_at((dot_x_viewed, viewed_rect.centery))[:3] != ide.theme.color(
            'status_complete'
        )
        assert surf_a.get_at((dot_x_viewed, viewed_rect.centery))[:3] != ide.theme.color(
            'status_in_progress'
        )

        ide.select_discover_chat(ready_chat.id)
        assert ready_chat.has_new_output is False
        surf_c = pygame.Surface((1440, 900))
        WorkspaceRenderer(surf_c).render(ide)
        assert surf_c.get_at((dot_x_ready, ready_rect.centery))[:3] != ide.theme.color(
            'status_complete'
        )
    finally:
        pygame.quit()


def test_all_panel_scrollbars_use_accent_and_border_strong_colors(tmp_path: Path) -> None:
    pygame.font.init()
    try:
        ide = _build_ide(tmp_path)
        spec = ide.create_spec('Unified scrollbar colors', name='Scrollbars')
        spec.complete_zero_state(['Ready'])
        for index in range(14):
            ide.add_criterion(
                f'Criterion {index + 1}: verify scrollbar thumb uses theme.accent when active.',
                spec.id,
            )
        plan = ide.create_plan('Scrollbar Plan', 'Unify scrollbar colors', spec_id=spec.id)
        for index in range(14):
            ide.create_task(
                f'Task {index + 1}: verify plan scrollbar uses theme.accent instead of panel purple.',
                plan_id=plan.id,
            )
        ide.select_spec(spec.id)
        ide.select_plan(plan.id)

        surface = pygame.Surface((1280, 720))
        renderer = WorkspaceRenderer(surface)

        ide.select_panel('spec')
        ide.tick(1.0)
        idle_spec = renderer.render(ide, mouse_pos=(0, 0))
        spec_bar = next(
            handle for handle in idle_spec['scrollbars'] if handle.target == 'spec_detail'
        )
        assert surface.get_at(spec_bar.thumb.center)[:3] == ide.theme.border_strong

        hovered_spec = renderer.render(ide, mouse_pos=spec_bar.thumb.center)
        spec_bar_hot = next(
            handle for handle in hovered_spec['scrollbars'] if handle.target == 'spec_detail'
        )
        assert surface.get_at(spec_bar_hot.thumb.center)[:3] == ide.theme.accent
        assert surface.get_at(spec_bar_hot.thumb.center)[:3] != ide.theme.panel('spec')

        ide.select_panel('plan')
        ide.tick(1.0)
        idle_plan = renderer.render(ide, mouse_pos=(0, 0))
        plan_bar = next(
            handle for handle in idle_plan['scrollbars'] if handle.target == 'plan_detail'
        )
        assert surface.get_at(plan_bar.thumb.center)[:3] == ide.theme.border_strong

        hovered_plan = renderer.render(ide, mouse_pos=plan_bar.thumb.center)
        plan_bar_hot = next(
            handle for handle in hovered_plan['scrollbars'] if handle.target == 'plan_detail'
        )
        assert surface.get_at(plan_bar_hot.thumb.center)[:3] == ide.theme.accent
        assert surface.get_at(plan_bar_hot.thumb.center)[:3] != ide.theme.panel('plan')
    finally:
        pygame.quit()


@pytest.mark.parametrize('theme_mode', ['dark', 'light'])
def test_spec_and_plan_buttons_and_options_use_unified_theme_colors(
    tmp_path: Path, theme_mode: str
) -> None:
    """Spec & Plan solid/outline buttons and option switchers must use unified theme colors."""
    from dandy_ide.domain.planning import WorkStatus

    pygame.font.init()
    try:
        ide = _build_ide(tmp_path)
        ide.set_setting_value('theme', theme_mode)
        surface = pygame.Surface((1440, 900))
        renderer = WorkspaceRenderer(surface)

        # 1. Spec new form: solid Create Spec + Auto/Quick/Full segmented option switcher.
        ide.select_panel('spec')
        ide.tick(1.0)
        spec_new_layout = renderer.render(ide, creating_spec=True)
        spec_widgets = spec_new_layout['widgets']['spec']
        create_btn = spec_widgets['submit_spec']
        auto_seg = spec_widgets['spec_mode_auto'].inflate(-2, -2)
        assert surface.get_at((create_btn.left + 4, create_btn.centery))[:3] == ide.theme.accent
        assert surface.get_at((create_btn.left + 4, create_btn.centery))[:3] != ide.theme.panel(
            'spec'
        )
        assert surface.get_at((auto_seg.centerx, auto_seg.top))[:3] == ide.theme.accent
        assert surface.get_at((auto_seg.left + 4, auto_seg.centery))[:3] == ide.theme.selected_row

        # 2. Plan populated: solid Approve/Resume/Retry/Review + outline Cancel/Halt/Add + solid Ack.
        spec = ide.create_spec('Unified theme buttons', name='Theme Spec')
        spec.complete_zero_state(['Zero state ready'])
        ide.add_criterion('All buttons follow theme', spec.id)
        plan = ide.create_plan(
            'Theme Polish', 'Consistent solid and outline buttons', spec_id=spec.id
        )
        task = ide.create_task('Update buttons', plan_id=plan.id)
        ide.record_deviation('Unacknowledged deviation for Ack button check', task_id=task.id)
        ide.select_spec(spec.id)
        ide.select_plan(plan.id)

        ide.select_panel('plan')
        ide.tick(1.0)
        plan_layout = renderer.render(ide)
        plan_widgets = plan_layout['widgets']['plan']
        approve_btn = plan_widgets['approve_btn']
        assert 'deviation_banner' not in plan_widgets
        ack_btn = plan_widgets['task_deviation_acks'][task.id]
        add_btn = plan_widgets['add_task']
        # Solid buttons share theme.accent fill (not panel_plan purple or warning yellow).
        assert surface.get_at((approve_btn.left + 4, approve_btn.centery))[:3] == ide.theme.accent
        assert surface.get_at((approve_btn.left + 4, approve_btn.centery))[:3] != ide.theme.panel(
            'plan'
        )
        assert surface.get_at((ack_btn.left + 4, ack_btn.centery))[:3] == ide.theme.accent
        assert surface.get_at((ack_btn.left + 4, ack_btn.centery))[:3] != ide.theme.warning
        # Outline button uses theme.surface fill and theme.border_strong border.
        assert surface.get_at((add_btn.left + 4, add_btn.centery))[:3] == ide.theme.surface
        assert surface.get_at((add_btn.centerx, add_btn.top))[:3] == ide.theme.border_strong

        # 3. Halted plan Resume button also uses unified theme.accent (not green).
        plan.status = WorkStatus.HALTED
        halted_layout = renderer.render(ide)
        resume_btn = halted_layout['widgets']['plan']['approve_btn']
        assert surface.get_at((resume_btn.left + 4, resume_btn.centery))[:3] == ide.theme.accent
        assert surface.get_at((resume_btn.left + 4, resume_btn.centery))[:3] != ide.theme.color(
            'status_complete'
        )

        # 4. Countdown Cancel button uses unified outline style (not warning yellow).
        plan.status = WorkStatus.APPROVED
        plan.approval_countdown = 4.0
        countdown_layout = renderer.render(ide)
        cancel_btn = countdown_layout['widgets']['plan']['cancel_approval_btn']
        assert surface.get_at((cancel_btn.left + 4, cancel_btn.centery))[:3] == ide.theme.surface
        assert surface.get_at((cancel_btn.centerx, cancel_btn.top))[:3] == ide.theme.border_strong
        assert surface.get_at((cancel_btn.centerx, cancel_btn.top))[:3] != ide.theme.warning
    finally:
        pygame.quit()


def test_spec_and_plan_detail_layout_caches_markdown_across_scroll_and_animation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dandy_ide.infrastructure.workspace_renderer import markdown_measure as mm

    pygame.font.init()
    try:
        ide = _build_ide(tmp_path)
        chat = ide.create_discover_chat('Perf Chat')
        spec = ide.planning.create_spec(
            '\n'.join(f'- End state requirement #{i}' for i in range(1, 18)),
            ide.project.root,
            name='Cached Spec',
            mode='full',
            context='\n'.join(f'Discovery note #{i} with `code_ref_{i}`.' for i in range(1, 18)),
            source_chat_id=chat.id,
        )
        spec.complete_zero_state([f'Zero state fact #{i}' for i in range(1, 14)])
        for index in range(8):
            ide.add_criterion(f'Criterion #{index + 1} with **markdown**', spec.id)
        plan = ide.create_plan(
            'Cached Plan',
            '\n'.join(f'- Planned state item #{i}' for i in range(1, 14)),
            spec_id=spec.id,
        )
        for index in range(10):
            ide.create_task(f'Task #{index + 1} touching `module_{index}.py`', plan_id=plan.id)

        ide.select_spec(spec.id)
        ide.select_plan(plan.id)

        surface = pygame.Surface((1440, 900))
        renderer = WorkspaceRenderer(surface)

        measure_calls = 0
        original_measure = mm.measure_markdown

        def _counting_measure(*args, **kwargs):
            nonlocal measure_calls
            measure_calls += 1
            return original_measure(*args, **kwargs)

        monkeypatch.setattr(mm, 'measure_markdown', _counting_measure)

        # Warm Spec on first frame of opening animation, then verify animation + scroll hit cache.
        ide.select_panel('explore')
        ide.tick(1.0)
        ide.select_panel('spec')
        ide.tick(0.016)
        renderer.render(ide)
        cold_spec_calls = measure_calls
        assert cold_spec_calls > 0

        measure_calls = 0
        for step in range(8):
            ide.tick(0.016)
            ide.workspace.spec_detail_scroll = step * 40
            renderer.render(ide)
        assert measure_calls == 0

        # Editing content invalidates the spec layout cache and re-measures only changed text.
        ide.add_criterion('Brand new criterion #9', spec.id)
        renderer.render(ide)
        assert measure_calls == 1

        # Same caching guarantee for Plan opening + scrolling.
        measure_calls = 0
        ide.select_panel('plan')
        ide.tick(0.016)
        renderer.render(ide)
        assert measure_calls > 0

        measure_calls = 0
        for step in range(8):
            ide.tick(0.016)
            ide.workspace.plan_detail_scroll = step * 40
            renderer.render(ide)
        assert measure_calls == 0

        renderer.painter.clear_caches()
        assert len(renderer.painter._spec_layout_cache) == 0
        assert len(renderer.painter._plan_layout_cache) == 0
        assert len(renderer.painter._markdown_parse_cache) == 0
        assert len(renderer.painter._markdown_measure_cache) == 0
    finally:
        pygame.quit()


def test_code_view_caches_line_tokens_and_palette_build_avoids_relative_to(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dandy_ide.infrastructure.workspace_renderer import code_view

    sample = tmp_path / 'sample.py'
    sample.write_text(
        '\n'.join(f'def fn_{i}(value: int) -> int:\n    return value + {i}' for i in range(40)),
        encoding='utf-8',
    )

    pygame.font.init()
    try:
        ide = _build_ide(tmp_path)
        ide.explorer_open_file(str(sample))
        ide.select_panel('explore')
        ide.tick(1.0)

        surface = pygame.Surface((1440, 900))
        renderer = WorkspaceRenderer(surface)

        tokenize_calls = 0
        original_tokenize = code_view.tokenize

        def _counting_tokenize(line: str, language: str):
            nonlocal tokenize_calls
            tokenize_calls += 1
            return original_tokenize(line, language)

        monkeypatch.setattr(code_view, 'tokenize', _counting_tokenize)

        renderer.render(ide)
        first_pass_calls = tokenize_calls
        assert first_pass_calls > 0

        tokenize_calls = 0
        renderer.render(ide)
        assert tokenize_calls == 0

        renderer.painter.clear_caches()
        assert len(renderer.painter._token_cache) == 0

        def _forbid_relative_to(*_args, **_kwargs):
            raise AssertionError('Path.relative_to should not run for in-project palette files')

        monkeypatch.setattr(Path, 'relative_to', _forbid_relative_to)
        ide.open_command_palette()
        file_items = [
            item for item in ide.palette.palette.items if item.id == f'file:{sample}'
        ]
        assert len(file_items) == 1
        assert file_items[0].subtitle == 'sample.py'
    finally:
        pygame.quit()


def test_large_text_field_and_wrapped_field_render_fast_without_oversized_surfaces() -> None:
    import time

    from dandy_ide.domain.theme import build_theme
    from dandy_ide.infrastructure.fonts import load_font
    from dandy_ide.infrastructure.workspace_renderer.widgets import Painter

    pygame.font.init()
    try:
        surface = pygame.Surface((800, 400))
        painter = Painter(
            surface, load_font(15, 1.0), load_font(13, 1.0), theme=build_theme('dark'), scale=1.0
        )
        max_glyph_width = 0
        original_glyphs = painter.glyphs

        def _spy_glyphs(font, text, color):
            nonlocal max_glyph_width
            rendered = original_glyphs(font, text, color)
            max_glyph_width = max(max_glyph_width, rendered.get_width())
            return rendered

        painter.glyphs = _spy_glyphs  # type: ignore[method-assign]

        huge_single_line = ('error→payload_café ' * 5_500).strip()
        assert len(huge_single_line) > 100_000
        field_rect = pygame.Rect(20, 20, 420, 32)
        filter_rect = pygame.Rect(20, 70, 260, 28)

        started = time.perf_counter()
        painter.active_selection = (len(huge_single_line) // 2 - 40, len(huge_single_line) // 2)
        painter.field(
            field_rect, huge_single_line, active=True, cursor=len(huge_single_line) // 2
        )
        painter.active_selection = None
        painter.header_filter_field(
            filter_rect, huge_single_line, active=True, cursor=len(huge_single_line)
        )
        single_line_elapsed = time.perf_counter() - started
        assert single_line_elapsed < 1.0
        assert max_glyph_width < field_rect.width * 3

        huge_wrapped = (
            '\n'.join(f'line {idx}: café payload value={idx * 7}' for idx in range(400))
            + '\n'
            + ('X' * 10_000)
        )
        wrapped_rect = pygame.Rect(20, 120, 500, 140)
        started_wrap = time.perf_counter()
        painter.wrapped_field(
            wrapped_rect, huge_wrapped, active=True, cursor=len(huge_wrapped) - 5
        )
        wrap_elapsed = time.perf_counter() - started_wrap
        assert wrap_elapsed < 1.0

        started_cached = time.perf_counter()
        painter.wrapped_field(
            wrapped_rect, huge_wrapped, active=True, cursor=len(huge_wrapped) - 3
        )
        cached_elapsed = time.perf_counter() - started_cached
        assert cached_elapsed < 0.25
    finally:
        pygame.quit()


def test_format_timestamp_converts_utc_iso_to_system_local_timezone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import time as time_module
    from datetime import datetime

    from dandy_ide.infrastructure.workspace_renderer.modal_window import format_timestamp

    assert format_timestamp('') == ''
    assert format_timestamp('not-a-timestamp') == 'not-a-timestamp'

    raw_utc = '2026-12-29T19:50:52+00:00'
    expected_local = datetime.fromisoformat(raw_utc).astimezone()
    formatted = format_timestamp(raw_utc)
    assert formatted.startswith(expected_local.strftime('%Y-%m-%d %H:%M:%S'))
    assert format_timestamp('2026-12-29T19:50:52Z') == formatted

    if hasattr(time_module, 'tzset'):
        monkeypatch.setenv('TZ', 'America/Chicago')
        time_module.tzset()
        try:
            chicago_formatted = format_timestamp(raw_utc)
            assert chicago_formatted == '2026-12-29 13:50:52 CST'
        finally:
            monkeypatch.delenv('TZ', raising=False)
            time_module.tzset()


def test_quick_spec_list_row_displays_status_left_and_quick_right(tmp_path: Path) -> None:
    from dandy_ide.domain.planning import SpecQuestion, WorkStatus
    from dandy_ide.infrastructure.workspace_renderer.spec import _draw_spec_row

    pygame.font.init()
    try:
        ide = _build_ide(tmp_path)
        surface = pygame.Surface((400, 120))
        renderer = WorkspaceRenderer(surface)
        renderer.painter.theme = ide.theme

        captured_texts: list[str] = []
        original_clipped = renderer.painter.clipped

        def _spy_clipped(text: str, *args, **kwargs):
            captured_texts.append(text)
            return original_clipped(text, *args, **kwargs)

        renderer.painter.clipped = _spy_clipped  # type: ignore[method-assign]
        row_rect = pygame.Rect(0, 0, 260, 44)

        spec = ide.planning.create_spec('Fix button color', ide.project.root, mode='quick')
        spec.status = WorkStatus.COMPLETE
        _draw_spec_row(
            renderer.painter,
            row_rect,
            spec,
            selected=False,
            focused=False,
            hovered=False,
            accent=ide.theme.accent,
        )
        assert 'Complete · Quick' in captured_texts

        captured_texts.clear()
        spec.status = WorkStatus.PLANNING
        spec.questions.append(SpecQuestion.create('Which shade of blue?'))
        _draw_spec_row(
            renderer.painter,
            row_rect,
            spec,
            selected=False,
            focused=False,
            hovered=False,
            accent=ide.theme.accent,
        )
        assert 'Planning · ? 1Q · Quick' in captured_texts

        captured_texts.clear()
        spec.questions.clear()
        spec.status = WorkStatus.ATTENTION
        plan = ide.create_plan('Quick Plan', 'Updated color', spec_id=spec.id)
        task = ide.create_task('Update color token', plan_id=plan.id)
        ide.record_deviation('Used darker contrast token', task_id=task.id)
        _draw_spec_row(
            renderer.painter,
            row_rect,
            spec,
            selected=False,
            focused=False,
            hovered=False,
            accent=ide.theme.accent,
        )
        assert 'Attention · 1 dev · Quick' in captured_texts
    finally:
        pygame.quit()
