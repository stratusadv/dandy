from pathlib import Path

from dandy.shared.paths import DandyPaths


class DiskSkillRepository:
    def list_skills(self, project_root: str) -> tuple[str, ...]:
        root = Path(project_root)
        paths = DandyPaths(root)
        search_directories = [
            root / 'skills',
            paths.project_skills_dir,
            DandyPaths.user_skills_dir(),
        ]
        found: list[str] = []
        for skills_dir in search_directories:
            if not skills_dir.is_dir():
                continue
            try:
                found.extend(
                    skill_md.parent.name for skill_md in sorted(skills_dir.rglob('SKILL.md'))
                )
            except OSError:
                continue
        return tuple(dict.fromkeys(found))
