from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Project:
    root: str
    name: str
    git_branch: str | None = None

    @classmethod
    def from_path(cls, path: str | Path, git_branch: str | None = None) -> 'Project':
        resolved = Path(path).expanduser().resolve()
        name = resolved.name or str(resolved)
        return cls(root=str(resolved), name=name, git_branch=git_branch)

    def with_branch(self, git_branch: str | None) -> 'Project':
        return Project(root=self.root, name=self.name, git_branch=git_branch)
