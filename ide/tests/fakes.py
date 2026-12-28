"""Protocol-complete reusable stub doubles for IDE tests."""

from collections.abc import Collection
from pathlib import Path
from typing import Any, Callable

from dandy_ide.domain.agent import ActivityBeat, AgentUsageDelta, SentinelResult
from dandy_ide.domain.explorer import FileNode, GitStatusResult
from dandy_ide.domain.ports import GitActionResult
from dandy_ide.domain.serialization import JsonObject
from dandy_ide.domain.workspace import SystemStats
from dandy_ide.infrastructure.noop_runners import (
    NoopAgentRunner,
    NoopBotRunner,
    NoopCodeRepository,
)


class StubAgentRunner(NoopAgentRunner):
    """Protocol-complete base ``AgentRunner`` for test overrides."""


class StubBotRunner(NoopBotRunner):
    """Protocol-complete base ``BotRunner`` for test overrides."""


class StubStatsRepository:
    def read(self) -> SystemStats:
        return SystemStats(cpu_percent=10.0, ram_percent=20.0, ram_used_gb=2.0, ram_total_gb=16.0)


class StubDocumentRepository:
    def load(self, path: str) -> str:
        return ''

    def save(self, path: str, text: str) -> None:
        return None

    def stat_signature(self, path: str) -> tuple[int, int] | None:
        return None

    def create_file(self, path: str, text: str = '') -> None:
        return None

    def create_directory(self, path: str) -> None:
        return None

    def rename_path(self, source: str, destination: str) -> None:
        return None

    def delete_path(self, path: str) -> None:
        return None

    def path_exists(self, path: str) -> bool:
        return False

    def count_directory_entries(self, path: str, *, limit: int = 500) -> int:
        return 0


class StubFileTreeRepository:
    def build_tree(self, path: str, *, expanded_paths: Collection[str] = ()) -> FileNode:
        return FileNode(name=Path(path).name or path, path=path, is_dir=True, children=())

    def load_directory(self, directory: str, *, depth_limit: int = 2) -> tuple[FileNode, ...]:
        return ()

    def list_files(self, path: str) -> tuple[str, ...]:
        return ()


class StubCodeRepository(NoopCodeRepository):
    """Protocol-complete base ``CodeRepository`` for test overrides."""


class StubStateRepository:
    def load(self) -> JsonObject:
        return {}

    def save(self, state: JsonObject) -> None:
        return None

    def consume_recovery_notice(self) -> str | None:
        return None


class StubSettingsRepository:
    def load_schema(self) -> dict[str, Any]:
        return {}

    def load_values(self) -> dict[str, Any]:
        return {}

    def save_values(self, values: dict[str, Any]) -> None:
        return None

    def consume_recovery_notice(self) -> str | None:
        return None


class StubUsageMonitor:
    def drain(self) -> AgentUsageDelta:
        return AgentUsageDelta()

    def reset_cursor(self) -> None:
        return None

    def close(self) -> None:
        return None


class StubStatusWorker:
    @property
    def pending(self) -> bool:
        return False

    def trigger(self, root: str | Path) -> None:
        return None

    def collect(self) -> list[GitStatusResult]:
        return []

    def close(self, join_timeout: float = 2.0) -> None:
        return None


class StubActionWorker:
    @property
    def busy(self) -> bool:
        return False

    @property
    def active_label(self) -> str:
        return ''

    def submit(self, action: str, label: str, work: Callable[[], GitActionResult]) -> bool:
        return False

    def collect(self) -> list[GitActionResult]:
        return []

    def close(self, join_timeout: float = 2.0) -> None:
        return None


class StubSentinelRunner:
    def start_verification(
        self, project_root: str, *, use_snapshot: bool = False, label: str = ''
    ) -> str:
        return 'sentinel-stub'

    def poll(self, job_id: str) -> SentinelResult | None:
        return None

    def drain_activity(self) -> list[ActivityBeat]:
        return []

    def cancel(self, job_id: str | None = None) -> None:
        return None

    def close(self) -> None:
        return None
