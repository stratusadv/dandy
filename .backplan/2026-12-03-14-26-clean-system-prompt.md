# Clean system prompt restructure

- Developer: Nathan Johnson (nathanj@stratusadv.com)
- Status: Executed
- Date: 2026-12-03-14-26

## End State

The CLI coding agent's system message renders as one coherent document —
`## Role / ## Task / ## Guidelines / ## Project Instructions / ## Environment /
## Skills` — with the AGENTS.md leading H1 stripped and its inner headings
demoted two levels (never exceeding `######`), no skill prompt text inlined in
the system message (every skill — active or passive — shows only
`name: description` plus the `activate_skill` load instruction), the built-in
guidelines deduplicated against tool descriptions, and a token-breakdown
dump script showing every section's cost, reviewed by eye.

## Observable Concern

Demoting AGENTS.md headings must not rewrite `#` lines inside fenced code
blocks (AGENTS.md here contains many ``` fences with commented code and shell
examples), and the on-demand skill prompts must still reach the model —
prompt-only skills become inert if `activate_skill` stops offering active
skills' prompts, since nothing else inlines them anymore.

## Current State

- **Assembly path**: `CodingBot.refresh_system_prompt` →
  `cli_system_prompt(role, task, guidelines)`
  (`dandy/application/agent/cli/intelligence/prompts/coding_prompts.py`) →
  `LlmService.build_system_prompt`
  (`dandy/application/llm/service.py:58`) which appends
  `skills.system_prompt_section()` as a raw tail string.
- **Heading collision**: `Prompt.heading` = `##`, `sub_heading` = `###`
  (`dandy/domain/prompt/snippet.py`). Guidelines end with
  `### Project Instructions` embedding the raw AGENTS.md, whose own tree
  (`# AGENTS.md`, `## ...`, `### ...`) immediately out-ranks its wrapper.
  `### Environment` follows it. Verified live: the full system prompt for this
  repo is ~131k characters (~32.9k tokens) and the heading dump shows
  `## Skills` / `### backplan` / `# Backplan ...` / `## When to Use` ... — the
  active skill's whole 10.4k-char body inlined, its inner H1/H2s at top level.
- **AGENTS.md size here**: ~29.4k estimated tokens (`read_agents_md` +
  `agents_md_section`, `dandy/application/agent/cli/agents_md.py`). It is
  project-local (repo root, not packaged) — not itself part of this cleanup.
- **Skills**: `skill_system_prompt_section`
  (`dandy/domain/skill/prompts.py`) inlines full prompts of `skill.active`
  skills; passive skills contribute `name: description` + an activate
  paragraph. `activate` (`dandy/application/skill/service.py:87`) refuses
  active skills (`No passive skill named ...`). `BaseSkill.active` defaults
  `True`; the file loader (`dandy/application/skill/loader.py:80`) defaults
  missing frontmatter `active` to true — which is why backplan is fully
  inlined. `active` also gates tool exposure in `active_tools()`
  (`service.py:62-76`), and `ActivateSkillTool` is offered only while a
  passive skill is unactivated.
- **Duplication**: Tool Use bullets in `coding_guidelines_prompt`
  (run_tests/search_files/search_and_replace/git_log guidance; the web_fetch
  bullet) near-verbatim restate the tools' own descriptions (verified: the
  tool descriptions in this very session's tool list match the bullets).
- **Environment section** (`dandy/application/agent/cli/environment.py`) is a
  `### Environment` sub-heading appended last inside Guidelines (~220 tokens;
  fine in size, wrong in nesting).
- **Consumers of skill state**: banner groups active/passive names
  (`dandy/interfaces/cli/tui/banner.py:137-145`); session snapshot field
  `activated_skills` (`dandy/application/agent/intel.py:53`) restored via
  `SkillService.restore_activated`; `Agent.save/load_session`.
- **Library surface stays**: generic `service_system_prompt`
  (`dandy/domain/request/prompts.py`) and non-CLI bots keep the simple
  Role/Task/Guidelines shape (user decision).
- **Tests to update**: `tests/application/agent/cli/test_agents_md.py`,
  `test_coding_bot.py`, `tests/application/skill/{test_service,test_tool_loop}.py`,
  `tests/domain/skill/test_skill.py`, `tests/application/agent/test_agent_skills.py`,
  `tests/interfaces/cli/test_cli.py` (banner).
- **User decisions locked in this session**:
  - Restructure AND trim, equally.
  - AGENTS.md: strip a leading H1 title line, demote inner headings two
    levels, give the block its own `## Project Instructions` section.
  - Skills: prompt text on-demand for **all** skills; `active` kept on
    `BaseSkill` (deprecated) purely as a tools-exposure gate; `activate_skill`
    is the single unified loader — for an active skill it returns the prompt
    and no-ops the activation bookkeeping.
  - Scope: CLI agent path only; library `service_system_prompt` untouched.
  - Trim guidelines bullets that duplicate tool descriptions to short pointers.
  - Do NOT deduplicate against this repo's own AGENTS.md (project-local).
  - Completion proof includes a token-breakdown dump script reviewed by eye.

## Plan

1. **Markdown hygiene helpers for embedded documents**
   - In `dandy/application/agent/cli/agents_md.py`: a fence-aware
     `strip_leading_title(text)` (drop a leading `# ...` H1 line plus its
     blank line, only outside code fences) and `demote_markdown_headings(text,
     levels=2)` that prefixes ATX headings with `##` (clamped at `######`)
     while leaving lines inside ``` / ~~~ fences untouched. Wire both into
     `read_agents_md`/`agents_md_section` so the Project Instructions wrapper
     is `## Project Instructions` (a `heading`, not a `sub_heading`).
   - Done when: `tests/application/agent/cli/test_agents_md.py` cases prove
     the H1 is stripped, inner `#`→`###` … `#####`→`######` clamp, and a
     `#` line inside a fenced block is byte-identical after the transform.
2. **Unified on-demand skills surface**
   - `dandy/domain/skill/prompts.py`: one `## Skills` section — every skill
     listed as `- name: description` (active and passive alike, no prompt
     bodies), one instruction paragraph to call `activate_skill` before
     following any skill or using its (not-yet-exposed) tools.
   - `dandy/application/skill/service.py`: `activate(name)` returns the
     prompt for any registered skill; for `active` (tools-gated) skills the
     activation bookkeeping no-ops, for non-active skills it still flips
     tool exposure; `activate_skill` is offered whenever any registered skill
     has a prompt not yet loaded or a gated tool set; every registered skill
     now requires a description (`_validate_skill`, loader issue text).
   - `BaseSkill.active` docstring marked deprecated (tools-gate only);
     loader keeps parsing `active:` but the prompt-inlining semantics are gone.
   - `ActivateSkillTool` description updated to the unified semantics.
   - Done when: `tests/application/skill/test_service.py`,
     `test_tool_loop.py`, `tests/domain/skill/test_skill.py`, and
     `tests/application/agent/test_agent_skills.py` assert (a) no skill prompt
     body appears in `system_prompt_section()`, (b) `activate_skill` returns
     an active skill's prompt verbatim, (c) active skills' tools are exposed
     from round one and passive ones only after activation, (d) description
     required for all skills.
3. **Template restructure of the CLI system prompt**
   - `cli_system_prompt(role, task, guidelines, project_instructions,
     environment)` assembles the locked template (`## Role / ## Task /
     ## Guidelines / ## Project Instructions / ## Environment`), Environment
     last inside the built string; `CodingBot.build_guidelines` returns only
     the built-in guidance (Workflow / Tool Use / Narration / Verification /
     Response Style) and `refresh_system_prompt` passes the agents_md section
     and environment section as their own arguments; `Environment` becomes a
     `## Environment` heading. `LlmService.build_system_prompt` still appends
     the `## Skills` section tail.
   - Done when: `tests/application/agent/cli/test_coding_bot.py` (or a new
     test beside it) asserts the ordered heading skeleton of
     `CodingBot(...).llm.build_system_prompt()` is exactly
     `Role, Task, Guidelines, Project Instructions, Environment, Skills` at
     `##`, with AGENTS.md content under its own section.
4. **Deduplicate the built-in guidelines**
   - Collapse the Tool Use bullets that restate tool descriptions (the
     run_tests/search_files/search_and_replace/git_log sentence and the whole
     web_fetch bullet) into one short pointer bullet ("Trust the tool
     descriptions — they state each tool's own contract and when to prefer it
     over `run_command`."). Keep behavior rules the schema can't carry
     (batching, read-before-edit, no-confirmation, narration, verification).
   - Done when: token count of `coding_guidelines_prompt(...)` without
     agents_md drops measurably vs. a before-measurement recorded in the
     step-5 script output, and wording survives that tests assert on
     (`test_coding_bot.py` if any string assertions exist — run first).
5. **Inspection script + by-eye review**
   - `scripts/prompt_inspect.py`: builds the CLI `CodingBot` system prompt
     with the repo's real AGENTS.md + loaded skills and prints the full text
     plus a per-section estimated-token breakdown (split on `^## `).
     Runnable as `PYTHONPATH=. DANDY_SETTINGS_MODULE=tests.dandy_settings python scripts/prompt_inspect.py`.
   - Done when: its output shows the six-section skeleton, AGENTS.md demoted
     tree, skills listed with zero prompt tokens until `activate_skill`, and
     the before/after token table is quoted in the final report.
6. **Banner, session, and doc sync**
   - `skills_banner_line` prints one flat loaded list (drop the
     active/passive grouping); keep the `activated_skills` session field name
     (restore semantics unchanged for tool-gated skills). Update `AGENTS.md`
     skill/CLI bullets, `docs/user_guide/*` skill + system-prompt pages,
     `docs/changelog/v3.md`, and the `docs/reference/*.md` member lists for
     any renamed/added public symbols.
   - Done when: `just docs-tests` (mkdocs --strict) passes and banner tests
     in `tests/interfaces/cli/test_cli.py` match the new line.
7. **Full verification**
   - `just test` (pytest -n auto), the unittest-discover path, `ruff check .`,
     `ruff format --check .`, `codespell .`, `just lint-imports`.
   - Done when: all pass with zero failures.

## Completion Test

```bash
PYTHONPATH=. DANDY_SETTINGS_MODULE=tests.dandy_settings AI_API_KEY=placeholder \
  python scripts/prompt_inspect.py            # eyeball: 6-section skeleton, demoted AGENTS.md, no skill bodies, token table
just test                                     # full hermetic suite green
python -m unittest discover -v -t . ./tests   # CI's serial runner green
ruff check . && ruff format --check . && codespell .
just lint-imports
just docs-tests
```

Visual smoke (optional but preferred, real key): run the CLI on this project,
confirm the welcome banner + first turn behave, and that asking "what skills
are loaded?" produces `activate_skill` calls rather than reciting inlined
prompts.

## Deviations
1. Trailing-newline preservation helper in `agents_md.py`
    - What: added the module-private `_join_preserving_trailing_newline` used by
      both `strip_leading_title` and `demote_markdown_headings`.
    - Why: `str.splitlines()` drops the document's final newline; rejoining
      plainly would silently change the embedded content of files that end
      with one (like this repo's AGENTS.md). The helpers now round-trip the
      exact ending they were given.
