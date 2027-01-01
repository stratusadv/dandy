from __future__ import annotations


from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.planning import WorkStatus
from dandy_ide.domain.theme import build_theme
from dandy_ide.infrastructure.file.repository import FileDocumentRepository
from dandy_ide.infrastructure.file.tree import DiskFileTreeRepository
from dandy_ide.infrastructure.git.code_repository import GitCodeRepository
from dandy_ide.infrastructure.image.repository import FileImageRepository
from dandy_ide.infrastructure.json.keymap import JsonKeymapRepository
from dandy_ide.infrastructure.json.settings import JsonSettingsRepository
from dandy_ide.infrastructure.noop_runners import NoopAgentRunner, NoopBotRunner
from dandy_ide.infrastructure.state_paths import keymap_defaults_path, settings_schema_path
from dandy_ide.infrastructure.system.stats import ProcStatsRepository
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from dandy_ide.domain.ports import StatusWorker
    from pathlib import Path


def _make_ide(
    project_root: Path,
    *,
    theme_mode: str = 'dark',
    ui_scale: float = 1.0,
    refresh_rate: int = 60,
    status_worker: StatusWorker | None = None,
) -> IdeService:
    scratch = project_root / '.pytest_cache' / '_visual_matrix_noop'
    return IdeService(
        project_root=project_root,
        stats_repository=ProcStatsRepository(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=NoopAgentRunner(prefix='visual'),
        bot_runner=NoopBotRunner(prefix='visual'),
        code_repository=GitCodeRepository(project_root),
        image_repository=FileImageRepository(),
        status_worker=status_worker,
        settings_repository=JsonSettingsRepository(
            settings_schema_path(), scratch / 'settings.json'
        ),
        keymap_repository=JsonKeymapRepository(keymap_defaults_path(), scratch / 'keymap.json'),
        theme=build_theme(theme_mode),
        detected_scale_factor=ui_scale,
        detected_theme_mode=theme_mode,
        detected_refresh_rate=refresh_rate,
    )


def _seed_rich_workspace(ide: IdeService, project_root: Path) -> tuple[str, str, str, str]:
    target_file = project_root / 'dandy_ide' / 'infrastructure' / 'sound.py'
    if target_file.exists():
        ide.explorer_open_file(str(target_file))
        ide.explorer.jump_to(24, animated=False)

    spec = ide.create_spec(
        'Hands-First Instrument Experience: every panel responds instantaneously '
        'to keyboard shortcuts with warm tactile audio and clear visual momentum.'
    )
    ide.add_criterion('Zero mouse friction across Explore, Spec, Plan, and Task panels', spec.id)
    ide.add_criterion(
        'Reading view displays crisp indent guides and live reading progress', spec.id
    )
    ide.add_criterion(
        'Command Palette highlights matched characters and triggers an impact pulse', spec.id
    )
    spec.complete_zero_state(
        [
            'Workspace uses four DDD layers with pure Python domain/application packages.',
            'Explorer renders read-only syntax-highlighted source with indent guides.',
            'Command Palette filters objects and commands with animated highlight.',
        ]
    )

    p1 = ide.create_plan(
        'Keyboard Navigation & Focus',
        'All four panels support vim/arrow navigation, quick actions, and [ / ] stepping.',
        spec_id=spec.id,
    )
    t1 = ide.create_task(
        'Wire panel stepping and panel-local hotkeys across all 4 panels.', plan_id=p1.id
    )
    t2 = ide.create_task(
        'Add whisper-quiet contextual hotkey footer strip at bottom of active panel.', plan_id=p1.id
    )
    ide.set_task_status(WorkStatus.COMPLETE, t1.id)
    ide.set_task_status(WorkStatus.COMPLETE, t2.id)
    ide.set_plan_status(WorkStatus.COMPLETE, p1.id)

    p2 = ide.create_plan(
        'Tactile Audio & Living Visuals',
        'Synthesize acoustic micro-sounds, breathing progress indicators, and impact pulses.',
        spec_id=spec.id,
    )
    t3 = ide.create_task(
        'Synthesize warm multi-partial acoustic micro-sounds (kalimba/marimba).', plan_id=p2.id
    )
    t4 = ide.create_task(
        'Add pulsing live beacon & breathing stripe on active Task cards.', plan_id=p2.id
    )
    ide.create_task(
        'Highlight matched letters in Command Palette and add impact halo.', plan_id=p2.id
    )
    ide.set_task_status(WorkStatus.COMPLETE, t3.id)
    ide.set_task_status(WorkStatus.IN_PROGRESS, t4.id)
    t3.output = 'Synthesized 9 acoustic voices at 44.1 kHz with soft tanh headroom limiting.'
    ide.record_deviation(
        'Added 2px focus rail in Explore viewer alongside breathing task indicator.', task_id=t4.id
    )
    d2 = ide.record_deviation(
        'Tuned attack transient from 3ms to 2.2ms for crisper wooden feel.', task_id=t4.id
    )
    ide.acknowledge_deviation(d2.id)

    p3 = ide.create_plan(
        'Reading Craft & Typography',
        'Generous leading, 4-space indent guides, live reading progress, splitter hover glow.',
        spec_id=spec.id,
    )
    ide.create_task(
        'Render 4-space indent guide hairlines aligned to monospace glyph width.', plan_id=p3.id
    )
    ide.create_task(
        'Add live Ln X/Y · % reading progress header readout in Explore.', plan_id=p3.id
    )

    ide.select_plan(p2.id, spec_id=spec.id)
    ide.select_task(t4.id)
    ide.planning._zero_state_jobs.clear()
    ide.notice = ''
    ide._notice_remaining = 0.0
    return spec.id, p2.id, t3.id, t4.id
