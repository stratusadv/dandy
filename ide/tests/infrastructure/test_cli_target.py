from pathlib import Path

from dandy_ide.domain.serialization import JsonObject
from dandy_ide.infrastructure.cli_target import (
    record_last_project,
    resolve_project_target,
)


class FakeStateRepo:
    def __init__(self, initial: JsonObject | None = None) -> None:
        self.data: JsonObject = dict(initial or {})

    def load(self) -> JsonObject:
        return dict(self.data)

    def save(self, state: JsonObject) -> None:
        self.data = dict(state)


def test_resolve_project_target_cli_dot_path_and_last_used(tmp_path: Path) -> None:
    proj_a = tmp_path / "proj_a"
    proj_b = tmp_path / "proj_b"
    proj_a.mkdir()
    proj_b.mkdir()
    repo = FakeStateRepo()

    assert (
        resolve_project_target(".", state_repository=repo, cwd=proj_a)
        == proj_a.resolve()
    )

    assert (
        resolve_project_target(str(proj_b), state_repository=repo, cwd=proj_a)
        == proj_b.resolve()
    )

    record_last_project(proj_b, repo)
    assert (
        resolve_project_target(None, state_repository=repo, cwd=proj_a)
        == proj_b.resolve()
    )

    repo.save({"last_project": str(tmp_path / "does-not-exist")})
    assert (
        resolve_project_target(None, state_repository=repo, cwd=proj_a)
        == proj_a.resolve()
    )

    last_file = tmp_path / "xdg" / "dandy" / "ide" / "last_project"
    record_last_project(proj_b, last_project_file=last_file)
    assert (
        resolve_project_target(None, cwd=proj_a, last_project_file=last_file)
        == proj_b.resolve()
    )
