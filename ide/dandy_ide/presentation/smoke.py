from pathlib import Path

import pygame

from dandy_ide.application.ide_service import IdeService
from dandy_ide.infrastructure.file_repository import FileDocumentRepository
from dandy_ide.infrastructure.file_tree import DiskFileTreeRepository
from dandy_ide.infrastructure.git_code_repository import GitCodeRepository
from dandy_ide.infrastructure.image_repository import FileImageRepository
from dandy_ide.infrastructure.noop_runners import NoopAgentRunner, NoopBotRunner
from dandy_ide.infrastructure.sound import ProceduralSoundPlayer
from dandy_ide.infrastructure.system_stats import ProcStatsRepository
from dandy_ide.presentation.workspace_app import WorkspaceApp


def smoke_service(project_root: Path | None = None) -> IdeService:
    root = (project_root if project_root is not None else Path.cwd()).resolve()
    return IdeService(
        project_root=root,
        stats_repository=ProcStatsRepository(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=NoopAgentRunner(prefix='smoke'),
        bot_runner=NoopBotRunner(prefix='smoke'),
        code_repository=GitCodeRepository(root),
        image_repository=FileImageRepository(),
        sound_player=ProceduralSoundPlayer(),
    )


def run_smoke(project_root: Path | None = None) -> None:
    app = WorkspaceApp(fps=0, service=smoke_service(project_root))
    try:
        for panel_id in ('explore', 'discover', 'spec', 'plan'):
            app.service.select_panel(panel_id)
            app.run_frame(0.016)
    finally:
        app.presenter.release()
        app.service.close()
        pygame.quit()


def main() -> None:
    run_smoke()
    print('smoke ok')


if __name__ == '__main__':
    main()
