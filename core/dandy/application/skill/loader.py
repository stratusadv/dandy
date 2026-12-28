from collections.abc import Sequence
from pathlib import Path

from dandy.domain.skill.skill import BaseSkill
from dandy.shared.constants import SKILL_FILE_NAME
from dandy.shared.paths import DandyPaths

FRONTMATTER_DELIMITER = '---'
_MAX_SKILL_FILE_BYTES = 256 * 1024
_MAX_SKILL_META_LENGTH = 200


def _sanitize_single_line(text: str) -> str:
    cleaned = ' '.join(text.splitlines()).strip()
    return ''.join(ch for ch in cleaned if ch >= ' ' or ch == '\t')[:_MAX_SKILL_META_LENGTH]


def parse_skill_file(text: str) -> tuple[dict[str, str], str, list[str]]:
    """Split a SKILL.md into frontmatter fields, body, and parse issues.

    The frontmatter is a block of ``key: value`` lines between two ``---``
    fences at the very top of the file; the body is everything after the
    closing fence. Unknown keys are ignored. Returns the parsed fields, the
    body, and a list of issue strings - a missing/unclosed fence pair
    produces an issue and empty results.
    """
    lines = text.splitlines()
    issues: list[str] = []

    if not lines or lines[0].strip() != FRONTMATTER_DELIMITER:
        return {}, '', ['missing frontmatter opening "---" fence on the first line']

    closing_index = None

    for index, line in enumerate(lines[1:], start=1):
        if line.strip() == FRONTMATTER_DELIMITER:
            closing_index = index
            break

    if closing_index is None:
        return {}, '', ['missing frontmatter closing "---" fence']

    frontmatter: dict[str, str] = {}

    for line in lines[1:closing_index]:
        if not line.strip():
            continue

        key, separator, value = line.partition(':')

        if not separator:
            issues.append(f'unrecognized frontmatter line: "{line.strip()}"')
            continue

        value = value.strip()

        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]

        frontmatter[key.strip()] = value

    body = '\n'.join(lines[closing_index + 1 :])

    return frontmatter, body, issues


def _parse_active(value: str) -> bool | None:
    if value.lower() in ('true', '1', 'yes'):
        return True

    if value.lower() in ('false', '0', 'no'):
        return False

    return None


def build_skill(skill_dir: Path, frontmatter: dict[str, str], body: str) -> BaseSkill:
    """Build a prompt-only BaseSkill from parsed frontmatter and a body.

    The name defaults to the skill folder name and ``active`` defaults to
    true; the markdown body is the skill prompt.
    """
    skill = BaseSkill(active=_parse_active(frontmatter.get('active', 'true')))
    skill.name = _sanitize_single_line(frontmatter.get('name') or skill_dir.name)
    skill.description = _sanitize_single_line(frontmatter.get('description', ''))
    skill.prompt = body.strip()
    skill.tools = []

    return skill


def _read_safe_skill_text(
    skill_dir: Path, resolved_directory: Path
) -> tuple[str | None, str | None]:
    skill_file = skill_dir / SKILL_FILE_NAME
    if skill_dir.is_symlink() or skill_file.is_symlink():
        return None, f'{skill_file}: symlinks are not allowed in skill directories'
    if not skill_dir.is_dir() or not skill_file.is_file():
        return None, None
    try:
        resolved_skill_file = skill_file.resolve()
        if not resolved_skill_file.is_relative_to(resolved_directory):
            return None, f'{skill_file}: path escapes skill directory'
        if resolved_skill_file.stat().st_size > _MAX_SKILL_FILE_BYTES:
            return None, f'{skill_file}: exceeds maximum size of {_MAX_SKILL_FILE_BYTES} bytes'
        return resolved_skill_file.read_text(encoding='utf-8'), None
    except OSError as error:
        return None, f'{skill_file}: could not be read ({error})'


def load_skill_files(directories: list[Path]) -> tuple[list[BaseSkill], list[str]]:
    """Load prompt-only skills from ``<directory>/<skill-name>/SKILL.md`` files.

    Each skill is a folder holding a SKILL.md: the frontmatter supplies
    ``name`` (defaulting to the folder name), ``description``, and ``active``
    (defaulting to true); the markdown body is the skill prompt. Later
    directories override earlier ones by final skill name, so passing
    ``[global, project]`` gives the project skills the win. Nothing here
    raises: every failure becomes an issue string (path plus reason), and a
    missing or empty directory simply contributes no skills.
    """
    issues: list[str] = []
    loaded: dict[str, BaseSkill] = {}

    for directory in directories:
        if not directory.is_dir():
            continue

        resolved_directory = directory.resolve()

        for skill_dir in sorted(directory.iterdir()):
            skill_file = skill_dir / SKILL_FILE_NAME
            text, read_issue = _read_safe_skill_text(skill_dir, resolved_directory)
            if read_issue is not None:
                issues.append(read_issue)
                continue
            if text is None:
                continue

            frontmatter, body, parse_issues = parse_skill_file(text)

            if parse_issues:
                issues.extend(f'{skill_file}: {issue}' for issue in parse_issues)
                continue

            name = frontmatter.get('name')

            if name is not None and not name:
                issues.append(f'{skill_file}: empty skill name')
                continue

            active_value = frontmatter.get('active', 'true')

            if _parse_active(active_value) is None:
                issues.append(f'{skill_file}: unrecognized "active" value: "{active_value}"')
                continue

            if not body.strip():
                issues.append(f'{skill_file}: empty skill prompt (markdown body)')
                continue

            skill = build_skill(skill_dir, frontmatter, body)

            if not skill.description:
                issues.append(f'{skill_file}: skill requires a description')
                continue

            loaded[skill.name] = skill

    return sorted(loaded.values(), key=lambda skill: skill.name), issues


def load_project_skills(
    project_base_path: Path, builtin_skills: Sequence[type[BaseSkill]] = ()
) -> tuple[list[BaseSkill], list[str]]:
    """Load skills: optional built-ins, then global, then project (user wins).

    The global directory is ``~/.config/dandy/skills/`` and the project
    directory is ``<project>/.dandy/skills/``. A user skill sharing a
    built-in's name replaces it and the replacement is reported as an issue.
    """
    global_skills_dir = DandyPaths.user_skills_dir()
    project_skills_dir = DandyPaths(project_base_path).project_skills_dir

    file_skills, issues = load_skill_files([global_skills_dir, project_skills_dir])
    file_skill_names = {skill.name for skill in file_skills}

    skills: list[BaseSkill] = []

    for skill_class in builtin_skills:
        builtin_skill = skill_class()

        if builtin_skill.name in file_skill_names:
            issues.append(
                f'built-in skill "{builtin_skill.name}" replaced by a user skill of the same name'
            )
            continue

        skills.append(builtin_skill)

    return sorted([*skills, *file_skills], key=lambda skill: skill.name), issues
