from pathlib import Path

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.repositories import DiagnosticsPort, WorkspaceLockPort
from dandy_ide.domain.settings import WorkspaceSettings
from dandy_ide.domain.theme import Theme
from dandy_ide.infrastructure.cli_target import record_last_project, resolve_project_target
from dandy_ide.infrastructure.code_search import DiskCodeSearchRepository
from dandy_ide.infrastructure.connection_monitor import DefaultConnectionMonitor
from dandy_ide.infrastructure.desktop_notifier import OsDesktopNotifier
from dandy_ide.infrastructure.diagnostics import install_diagnostic_sink
from dandy_ide.infrastructure.intelligence import (
    DandyAgentRunner,
    DandyBotRunner,
    DandyUsageMonitor,
    ensure_dandy_environment,
)
from dandy_ide.infrastructure.display.refresh import detect_refresh_rate
from dandy_ide.infrastructure.display.scale import detect_scale_factor
from dandy_ide.infrastructure.file.repository import FileDocumentRepository
from dandy_ide.infrastructure.file.tree import DiskFileTreeRepository
from dandy_ide.infrastructure.background_worker import GitStatusWorker
from dandy_ide.infrastructure.git.action_worker import GitActionWorker
from dandy_ide.infrastructure.git.code_repository import GitCodeRepository
from dandy_ide.infrastructure.git.read_worker import GitReadWorker
from dandy_ide.infrastructure.image.attachment_store import DiskImageAttachmentStore
from dandy_ide.infrastructure.image.repository import FileImageRepository
from dandy_ide.infrastructure.json.keymap import JsonKeymapRepository
from dandy_ide.infrastructure.json.settings import JsonSettingsRepository
from dandy_ide.infrastructure.json.theme import JsonThemeRepository
from dandy_ide.infrastructure.llm_config_store import EnvLlmConfigRepository
from dandy_ide.infrastructure.recent_projects import JsonRecentProjectsRepository
from dandy_ide.infrastructure.sentinel_worker import SentinelWorker
from dandy_ide.infrastructure.sound import ProceduralSoundPlayer
from dandy_ide.infrastructure.sqlite_state import SqliteStateRepository
from dandy_ide.infrastructure.workspace_snapshot import prune_stale_snapshots
from dandy_ide.infrastructure.state_paths import (
    WORKSPACE_FILENAME,
    keymap_defaults_path,
    keymap_path,
    last_project_path,
    legacy_state_directory,
    migrate_legacy_ide_state,
    recent_projects_path,
    settings_schema_path,
    settings_values_path,
    theme_path,
    workspace_db_path,
    workspace_state_path,
)
from dandy_ide.infrastructure.system.stats import ProcStatsRepository
from dandy_ide.infrastructure.system_theme import detect_theme_mode
from dandy_ide.infrastructure.terminal import default_pty_spawner


def settings_repository() -> JsonSettingsRepository:
    return JsonSettingsRepository(settings_schema_path(), settings_values_path())


def theme_repository() -> JsonThemeRepository:
    return JsonThemeRepository(theme_path())


def ensured_theme_repository() -> JsonThemeRepository:
    repo = theme_repository()
    repo.ensure_theme()
    return repo


def persisted_settings(
    detected_scale_factor: float | None = None,
    detected_theme_mode: str | None = None,
    detected_refresh_rate: int | None = None,
) -> WorkspaceSettings:
    repo = settings_repository()
    return WorkspaceSettings(
        schema=repo.load_schema(),
        values=repo.load_values(),
        detected_scale_factor=(
            detected_scale_factor if detected_scale_factor is not None else detect_scale_factor()
        ),
        detected_theme_mode=(
            detected_theme_mode if detected_theme_mode is not None else detect_theme_mode()
        ),
        detected_refresh_rate=(
            detected_refresh_rate if detected_refresh_rate is not None else detect_refresh_rate()
        ),
    )


def persisted_theme(detected_theme_mode: str | None = None) -> Theme:
    detected = detected_theme_mode if detected_theme_mode is not None else detect_theme_mode()
    settings = persisted_settings(detected_theme_mode=detected)
    return ensured_theme_repository().theme(mode=settings.theme_choice, detected_mode=detected)


def _create_state_repository(project_root: Path) -> SqliteStateRepository:
    return SqliteStateRepository(
        workspace_db_path(project_root),
        legacy_json_paths=(
            workspace_state_path(project_root),
            legacy_state_directory(project_root) / WORKSPACE_FILENAME,
        ),
    )


def _create_lazy_diagnostics_port() -> DiagnosticsPort:
    from dandy_ide.infrastructure.diagnostics.collector import IdeDiagnosticsCollector

    return IdeDiagnosticsCollector()


def default_service(
    project_arg: str | None = None,
    detected_scale_factor: float | None = None,
    detected_theme_mode: str | None = None,
    detected_refresh_rate: int | None = None,
    probe_network: bool = False,
    workspace_lock: WorkspaceLockPort | None = None,
) -> IdeService:
    install_diagnostic_sink()
    migrate_legacy_ide_state()
    last_file = last_project_path()
    project_root: Path = resolve_project_target(project_arg, last_project_file=last_file)
    migrate_legacy_ide_state(project_root)
    ensure_dandy_environment(project_root)
    state_repo = _create_state_repository(project_root)
    record_last_project(project_root, state_repo, last_project_file=last_file)
    prune_stale_snapshots()

    service = IdeService(
        project_root=project_root,
        stats_repository=ProcStatsRepository(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=DandyAgentRunner(),
        bot_runner=DandyBotRunner(),
        code_repository=GitCodeRepository(project_root),
        image_repository=FileImageRepository(),
        attachment_store=DiskImageAttachmentStore(),
        search_repository=DiskCodeSearchRepository(),
        status_worker=GitStatusWorker(),
        action_worker=GitActionWorker(),
        read_worker=GitReadWorker(),
        sentinel_runner=SentinelWorker(),
        usage_monitor=DandyUsageMonitor(),
        workspace_lock=workspace_lock,
        diagnostics_factory=_create_lazy_diagnostics_port,
        pty_spawner=default_pty_spawner(),
        connection_monitor=DefaultConnectionMonitor(probe_network=probe_network),
        state_repository=state_repo,
        settings_repository=settings_repository(),
        theme_repository=ensured_theme_repository(),
        keymap_repository=JsonKeymapRepository(keymap_defaults_path(), keymap_path()),
        recent_projects_repository=JsonRecentProjectsRepository(recent_projects_path()),
        llm_config_repository=EnvLlmConfigRepository(),
        code_repository_factory=GitCodeRepository,
        state_repository_factory=_create_state_repository,
        sound_player=ProceduralSoundPlayer(),
        desktop_notifier=OsDesktopNotifier(),
        detected_scale_factor=(
            detected_scale_factor if detected_scale_factor is not None else detect_scale_factor()
        ),
        detected_theme_mode=(
            detected_theme_mode if detected_theme_mode is not None else detect_theme_mode()
        ),
        detected_refresh_rate=(
            detected_refresh_rate if detected_refresh_rate is not None else detect_refresh_rate()
        ),
        save_debounce_seconds=1.5,
    )
    service.trigger_git_refresh()
    return service
