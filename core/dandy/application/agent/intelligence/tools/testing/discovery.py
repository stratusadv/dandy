"""Test-command discovery for the run_tests tool.

Resolution order (first hit wins):

1. An explicit command string from the caller.
2. The ``TEST_COMMANDS`` setting, keyed by preset name (``test``/``lint``/
   ``docs``).
3. A ``justfile`` with a recipe of the preset name — run as ``just <preset>``.
4. pytest (``pyproject.toml`` mentioning pytest, a ``pytest.ini``/
   ``setup.cfg``/``tox.ini`` with a ``[tool:pytest]`` section, or a ``tests``
   directory) — run as ``python -m pytest``.
5. An ``npm`` test script in ``package.json``.

The resolver is pure (paths in, a resolved command out) so it stays testable
without spawning anything.
"""

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ResolvedTestCommand:
    command: list[str]
    accepts_target: bool
    source: str

    def describe(self) -> str:
        return f'{" ".join(self.command)} (from {self.source})'


def _justfile_recipe(justfile: Path, recipe: str) -> bool:
    try:
        text = justfile.read_text(encoding='utf-8', errors='ignore')
    except OSError:
        return False

    return re.search(rf'^@?{re.escape(recipe)}( [^:=\n]*)?:', text, re.MULTILINE) is not None


def _has_pytest(project: Path) -> bool:
    pyproject = project / 'pyproject.toml'

    if pyproject.is_file():
        try:
            if 'pytest' in pyproject.read_text(encoding='utf-8', errors='ignore'):
                return True
        except OSError:
            pass

    for config_name in ('pytest.ini', 'tox.ini', 'setup.cfg'):
        config = project / config_name

        if config.is_file():
            try:
                if '[tool:pytest]' in config.read_text(encoding='utf-8', errors='ignore'):
                    return True
            except OSError:
                pass

    return (project / 'tests').is_dir()


def _has_npm_test(project: Path) -> bool:
    package_json = project / 'package.json'

    if not package_json.is_file():
        return False

    try:
        data = json.loads(package_json.read_text(encoding='utf-8', errors='ignore'))
    except (OSError, ValueError):
        return False

    return isinstance(data, dict) and bool(data.get('scripts', {}).get('test'))


def resolve_test_command(
    project: Path, preset: str = 'test', configured: dict[str, str] | None = None
) -> ResolvedTestCommand | None:
    """Find how to run the project's checks; None when nothing was detected."""
    if configured and configured.get(preset):
        return ResolvedTestCommand(
            command=[configured[preset]], accepts_target=False, source='TEST_COMMANDS setting'
        )

    justfile = next(
        (
            project / name
            for name in ('justfile', 'Justfile', 'JUSTFILE')
            if (project / name).is_file()
        ),
        None,
    )

    if justfile is not None and _justfile_recipe(justfile, preset):
        return ResolvedTestCommand(
            command=['just', preset], accepts_target=True, source=justfile.name
        )

    if preset == 'test' and _has_pytest(project):
        return ResolvedTestCommand(
            command=[sys.executable, '-m', 'pytest', '-q'],
            accepts_target=True,
            source='pytest detection',
        )

    if preset == 'test' and _has_npm_test(project):
        return ResolvedTestCommand(
            command=['npm', 'test'], accepts_target=False, source='package.json'
        )

    return None
