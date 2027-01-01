from pathlib import Path

from dandy_ide.domain.project import Project


def test_project_from_path_and_branch(tmp_path: Path) -> None:
    project = Project.from_path(tmp_path, git_branch='main')
    assert project.root == str(tmp_path.resolve())
    assert project.name == tmp_path.name
    assert project.git_branch == 'main'

    updated = project.with_branch('feat/ide')
    assert updated.git_branch == 'feat/ide'
    assert updated.root == project.root
