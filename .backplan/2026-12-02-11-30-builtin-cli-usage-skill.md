# Built-in CLI usage skill

- Developer: Nathan Johnson (nathanj@stratusadv.com)
- Status: Executed
- Date: 2026-12-02-11-30

## End State

Every `DandyCli` process (REPL and one-shot) registers a passive Python skill
named `dandy_cli` whose description advertises "how to use and configure the
Dandy CLI", so the model can call `activate_skill("dandy_cli")` and receive a
full written guide of the REPL commands, one-shot flags, sessions, settings,
and skill directories — with no files the user must create.

## Observable Concern

The registration validates unique skill names, so a user SKILL.md named
`dandy_cli` (or any future builtin) would raise `SkillUsageError` at startup —
the builtin must be dropped in favor of the user's file skill (with a printed
notice) before `CliAgent` registers anything.

## Current State

- `BaseSkill` (`dandy/domain/skill/skill.py`) — passive skills need a
  `description`; prompt-only skills with `tools = []` are legal.
- `SkillService.register` raises `SkillUsageError` on duplicate names.
- `DandyCli.__init__` (`dandy/interfaces/cli/cli.py:56`) calls
  `load_cli_skills(session.project_base_path)` and passes the result into
  `CliAgent(skills=...)`; each loader issue prints `Skill skipped`.
- The welcome banner's skills line (`skills_banner_line` in
  `dandy/interfaces/cli/tui/banner.py`) calls `load_cli_skills` itself, so it
  must learn about the builtin too or it will under-report.
- CLI conventions: bots/prompts live under
  `dandy/application/agent/cli/intelligence/{bots,prompts}/`; tests patch
  `load_cli_skills` in `dandy.interfaces.cli.cli` (and `.tui.banner`).
- Verified user answers: Python `BaseSkill` subclass registered directly;
  passive; user file skill wins over the builtin by name with a printed notice.

## Plan

1. The usage guide prompt
   - New `dandy/application/agent/cli/intelligence/prompts/cli_usage_prompt.py`
     with `cli_usage_prompt() -> Prompt` documenting the CLI: REPL slash
     commands (+ shorts), one-shot flags, sessions and where they live, the
     settings module / `dandy.json` fallback, `LLM_CONFIGS` / `CLI_CONFIG` /
     `DEBUG` / `DESKTOP_NOTIFICATIONS`, skill directories and the SKILL.md
     format, attachments, paste, escape-to-stop, webview and logs.
   - Done when the module imports cleanly and returns the full text.
2. The skill class
   - New `dandy/application/agent/cli/intelligence/skills/` package holding
     `CliUsageSkill(BaseSkill)` (`name='dandy_cli'`, passive, `tools=[]`) and
     the `CLI_BUILTIN_SKILLS` list.
   - Done when `CliUsageSkill().active is False` with a non-empty description
     and prompt.
3. Registration with user-wins precedence
   - `DandyCli.__init__` composes `[*builtins not shadowed, *file skills]`;
     a file skill sharing a builtin's name drops the builtin and prints one
     notice beside the existing `Skill skipped` notices. The banner line
     composes the same list so the welcome screen counts the builtin.
   - Done when constructing `DandyCli` registers `dandy_cli` with no user
     files, and a stub file skill named `dandy_cli` replaces it with a notice.
4. Tests
   - Descriptor test (prompt/description/passive), `DandyCli` registration +
     shadowing tests in `tests/interfaces/cli/`, banner count updated, existing
     `test_no_skills_registers_nothing` adjusted for the builtin.
   - Done when the hermetic suite passes under pytest and unittest discovery.
5. Docs
   - `docs/user_guide/skill.md` + `docs/user_guide/cli_agent.md` mention the
     builtin and the shadow rule; a changelog entry in `docs/changelog/v3.md`.
   - Done when `just docs-tests` (mkdocs --strict) passes.

## Completion Test

```bash
python -m pytest tests -q                     # hermetic suite green
python -m unittest discover -v -t . ./tests   # CI runner green
python -c "from dandy.application.agent.cli.intelligence.skills import CLI_BUILTIN_SKILLS; s=CLI_BUILTIN_SKILLS[0](); assert s.name=='dandy_cli' and not s.active and s.description and s.prompt; print('builtin ok')"
just docs-tests
```

## Deviations

1. Built-in composition moved from `DandyCli.__init__` into `load_cli_skills`.
   - What: step 3 said `DandyCli.__init__` composes the builtins with the file
     skills; instead `load_cli_skills` itself composes builtins + global +
     project and emits the "replaced by a user skill" issue, and `DandyCli` is
     unchanged.
   - Why: the welcome banner (`skills_banner_line`) calls `load_cli_skills` on
     its own, so composing inside the loader keeps the banner count and the
     agent registration identical without duplicating the precedence logic.
