"""Dump the CLI coding agent's system prompt with a per-section token breakdown.

Builds the real CodingBot for this project (real AGENTS.md, real loaded
skills) and prints the full system prompt followed by an estimated-token
table split on top-level (``## ``) headings.

Run from the repository root::

    PYTHONPATH=. DANDY_SETTINGS_MODULE=tests.dandy_settings python scripts/prompt_inspect.py
"""

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dandy.application.agent.cli.intelligence.bots.coding_bot import CodingBot
from dandy.application.agent.session import session
from dandy.application.skill.loader import load_cli_skills
from dandy.domain.tokens.estimate import get_estimated_token_count_for_string


def build_system_prompt() -> str:
    skills, issues = load_cli_skills(session.project_base_path)

    for issue in issues:
        print(f'Skill issue: {issue}', file=sys.stderr)

    bot = CodingBot(interactive=True, vision=True, audio=True)
    bot.llm.skills.register(skills)

    return bot.llm.build_system_prompt()


def section_breakdown(prompt: str) -> list[tuple[str, int]]:
    """(section title, estimated tokens) per top-level '## ' heading."""
    sections: list[tuple[str, int]] = []
    current_title = '(preamble)'
    current_lines: list[str] = []

    for line in prompt.splitlines():
        match = re.match(r'^## (?!#)(.*)$', line)

        if match:
            sections.append(
                (current_title, get_estimated_token_count_for_string('\n'.join(current_lines)))
            )
            current_title = match.group(1).strip()
            current_lines = [line]
        else:
            current_lines.append(line)

    sections.append((current_title, get_estimated_token_count_for_string('\n'.join(current_lines))))

    return sections


def main() -> None:
    prompt = build_system_prompt()

    print(prompt)
    print('=' * 70)
    print('SECTION TOKEN BREAKDOWN')
    print('=' * 70)

    sections = section_breakdown(prompt)
    width = max(len(title) for title, _ in sections)

    for title, tokens in sections:
        print(f'{title:<{width}}  {tokens:>7,} tokens')

    print('-' * (width + 11))
    print(
        f'{"TOTAL":<{width}}  {get_estimated_token_count_for_string(prompt):>7,} tokens '
        f'({len(prompt):,} chars)'
    )


if __name__ == '__main__':
    main()
