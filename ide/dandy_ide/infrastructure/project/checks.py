from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil

_JUST_RECIPE_PATTERN = re.compile(r'^([a-zA-Z0-9_-]+)\s*(?:[^:=\n]*)?:(?!=)', re.MULTILINE)
_MAKE_TARGET_PATTERN = re.compile(r'^([a-zA-Z0-9_-]+)\s*:(?!=)', re.MULTILINE)


@dataclass(frozen=True)
class VerificationStep:
    label: str
    command: tuple[str, ...]


def _parse_just_recipes(justfile: Path) -> set[str]:
    try:
        text = justfile.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return set()
    return {match.group(1) for match in _JUST_RECIPE_PATTERN.finditer(text)}


def _parse_make_targets(makefile: Path) -> set[str]:
    try:
        text = makefile.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return set()
    return {match.group(1) for match in _MAKE_TARGET_PATTERN.finditer(text)}


def _python_executable(project_root: Path) -> str | None:
    candidates = (
        project_root / '.venv' / 'Scripts' / 'python.exe'
        if os.name == 'nt'
        else project_root / '.venv' / 'bin' / 'python',
        project_root / 'venv' / 'Scripts' / 'python.exe'
        if os.name == 'nt'
        else project_root / 'venv' / 'bin' / 'python',
    )
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return shutil.which('python3') or shutil.which('python')


def _node_runner(project_root: Path) -> str | None:
    if (project_root / 'pnpm-lock.yaml').is_file() and shutil.which('pnpm'):
        return 'pnpm'
    if (project_root / 'yarn.lock').is_file() and shutil.which('yarn'):
        return 'yarn'
    if (project_root / 'bun.lockb').is_file() and shutil.which('bun'):
        return 'bun'
    if shutil.which('npm'):
        return 'npm'
    return None


def discover_project_checks(project_root: Path) -> tuple[VerificationStep, ...]:
    """Deterministically discover a project's standard verification command(s) with zero LLM cost."""
    root = project_root.resolve()

    for just_name in ('justfile', 'Justfile', '.justfile'):
        just_path = root / just_name
        if just_path.is_file() and shutil.which('just'):
            recipes = _parse_just_recipes(just_path)
            steps: list[VerificationStep] = []
            if 'smoke' in recipes:
                steps.append(VerificationStep('just smoke', ('just', 'smoke')))
            if 'test' in recipes:
                steps.append(VerificationStep('just test', ('just', 'test')))
            if steps:
                return tuple(steps)

    has_python_project = any(
        (root / marker).exists()
        for marker in ('pyproject.toml', 'pytest.ini', 'setup.cfg', 'tests')
    )
    if has_python_project:
        python_bin = _python_executable(root)
        if python_bin is not None:
            return (VerificationStep('pytest', (python_bin, '-m', 'pytest')),)

    package_json = root / 'package.json'
    if package_json.is_file():
        try:
            payload = json.loads(package_json.read_text(encoding='utf-8', errors='replace'))
        except (OSError, json.JSONDecodeError):
            payload = {}
        scripts = payload.get('scripts') if isinstance(payload, dict) else None
        test_script = scripts.get('test') if isinstance(scripts, dict) else None
        if (
            isinstance(test_script, str)
            and test_script.strip()
            and 'no test specified' not in test_script.lower()
        ):
            runner = _node_runner(root)
            if runner is not None:
                return (VerificationStep(f'{runner} test', (runner, 'test')),)

    if (root / 'Cargo.toml').is_file() and shutil.which('cargo'):
        return (VerificationStep('cargo test', ('cargo', 'test')),)

    if (root / 'go.mod').is_file() and shutil.which('go'):
        return (VerificationStep('go test', ('go', 'test', './...')),)

    for make_name in ('Makefile', 'makefile', 'GNUmakefile'):
        make_path = root / make_name
        if (
            make_path.is_file()
            and shutil.which('make')
            and 'test' in _parse_make_targets(make_path)
        ):
            return (VerificationStep('make test', ('make', 'test')),)

    return ()
