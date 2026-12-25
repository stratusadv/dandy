# Migrating from 2.x to 3.0

!!! warning "Breaking release"
    The 3.0 line (first alpha 3.0.0a1) is a breaking release. Every module moved to a
    new import path as part of the physical
    [domain-driven restructure](../architecture/layering.md). The public API and
    configuration semantics are unchanged; import paths are not — and the release
    also adds new capabilities (see the [changelog](../changelog/v3.md)).

## What changed, what didn't

**Changed:** the internal package layout. The flat 2.x layout
(`dandy/bot`, `dandy/llm`, `dandy/intel`, `dandy/core`, ...) is now a three-layer
structure plus a shared kernel: `dandy/domain`, `dandy/application`,
`dandy/infrastructure`, `dandy/shared` (with the companion **Dandy IDE** living in
its own `ide/dandy_ide/` package). Any code that imports from inside the framework
(anything other than the package root) must update its imports.

**Unchanged:**

- The **public API**. Everything re-exported from the `dandy` root still exists and
  still works: `Bot`, `Prompt`, `BaseIntel`, `BaseListIntel`, `BaseTool`, `Recorder`,
  `MemoryCache`, `SqliteCache`, `cache_to_memory`, `cache_to_sqlite`,
  `generate_cache_key`, `process_to_future`, `recorder_to_html_file`,
  `recorder_to_json_file`, `recorder_to_markdown_file`. The release adds
  names on top (`Agent`, `BaseSkill`, `Decision`, `LlmOptions`, `MessageHistory`,
  `DefaultIntel`, and the `Dandy` namespace) but removes none of these. The one
  exception (pun intended) is the error hierarchy: 2.x exported
  `DandyCriticalError` / `DandyRecoverableError`, and 3.0 replaces that two-branch
  split with the four-branch taxonomy (`DandyConfigurationError`, `DandyUsageError`,
  `DandyExternalError`, `DandyFlowError` under `DandyError`) — see
  [Error Handling](../user_guide/error_handling.md). Two re-exported names keep
  their import path but not their 2.x shape: `BaseTool` is now the abstract
  `handle()` descriptor (typed signature becomes the wire schema) rather than the
  2.x `setup()` hook, and `BaseIntel` gained `HashMixin` (state hashing for cache
  keys).
- **Configuration.** `DANDY_SETTINGS_MODULE`, the `dandy_settings.py` module, the
  `dandy.json` fallback, `LLM_CONFIGS` with a required `DEFAULT` entry, and
  `CONTEXT_SIZE` all work as before. Three details changed: the agent task map
  setting is now `AGENT_CONFIG` (replacing `CLI_CONFIG`, resolved via
  `get_agent_llm_config` / `has_agent_llm_config`), the port env var is
  `AI_API_PORT` (the 2.x template typo `AI_API_POST` never read your real
  value), and `prompt_retry_count` is no longer an `OPTIONS` entry — it is the
  config-level `PROMPT_RETRY_COUNT` key. See the
  [changelog](../changelog/v3.md) for details.
- **Core behavior.** Prompt building, Intel validation and retries, the tool loop,
  decision retries, the reset chain, recording, caching, and futures are unchanged,
  and the OpenAI-compatible-endpoint contract is unchanged. The standalone 2.x CLI
  was retired in favor of **Dandy IDE** (`dandy-ide`) and the reusable `CodingAgent`
  runtime, and `LlmOptions` now mirrors the full OpenAI parameter set — see the
  [changelog](../changelog/v3.md).
- **Tests.** The suite is the same suite, reorganized to mirror the new layout.

## Old to new package map

| 2.x import path | 3.0 import path |
|---|---|
| `dandy.intel.intel` (BaseIntel, BaseListIntel, DefaultIntel) | `dandy.domain.intel.intel` |
| `dandy.intel.factory` (IntelFactory) | `dandy.domain.intel.factory` |
| `dandy.intel.service` (IntelService) | `dandy.domain.intel.service` |
| `dandy.intel.typing`, `dandy.intel.field.annotation` | `dandy.domain.intel.typing`, `dandy.domain.intel.annotation` |
| `dandy.intel.exceptions` | `dandy.domain.intel.exceptions` |
| `dandy.tool.tool` (`BaseTool` with `setup()`) | `dandy.domain.tool.tool` — the same name, a **redesigned class**: the abstract `handle()` (typed signature = wire schema) replaces 2.x `setup()`, and 2.x's only built-in, `dandy.tool.git.GitTool`, has no equivalent (git is reached through the agent's git tools) |
| `dandy.llm.prompt.*` (Prompt, snippets) | `dandy.domain.prompt.*` |
| `dandy.llm.request.*` (Message, MessageHistory) | `dandy.domain.message.message` (Message), `dandy.domain.message.history` (MessageHistory) |
| `dandy.llm.request.*` (LlmRequestBody) | `dandy.domain.request.request` |
| `dandy.llm.options` (LlmOptions) | `dandy.domain.request.options` |
| `dandy.llm.tokens` (token estimation) | `dandy.domain.tokens` |
| `dandy.llm.exceptions` | `dandy.domain.request.exceptions` |
| `dandy.llm.tool.intel` (LlmToolCall(s)Intel) | `dandy.domain.tool.intel` |
| `dandy.llm.decoder.intel`, `dandy.llm.decoder.exceptions` | `dandy.domain.decision.*` |
| `dandy.llm.intelligence.prompts`, `dandy.llm.decoder.intelligence.prompts` | `dandy.domain.request.prompts`, `dandy.domain.decision.prompts` |
| `dandy.bot.*` (Bot) | `dandy.application.bot.*` |
| `dandy.llm.service`, `dandy.llm.mixin` | `dandy.application.llm.service`, `dandy.application.llm.mixin` |
| `dandy.llm.tool.service`, `dandy.llm.tool.mixin` | `dandy.application.tool.service`, `dandy.application.tool.mixin` |
| `dandy.llm.decoder.decoder`, `.../service`, `.../mixin` | `dandy.application.decision.decision`, `.../service`, `.../mixin` |
| `dandy.llm.diligence.*` | `dandy.application.diligence.*` |
| `dandy.cli.intelligence.*` (CodingAgent, bots, prompts) | `dandy.application.coding.*` |
| `dandy.cli.intelligence.tools.*` (agent tools) | `dandy.application.agent.intelligence.tools.*` |
| `dandy.cli.session` | `dandy.application.agent.session` (`DandySession`) |
| `dandy.llm.connector`, `dandy.llm.config` | `dandy.infrastructure.llm.connector`, `dandy.infrastructure.llm.config` |
| `dandy.http.*` | `dandy.infrastructure.http.*` |
| `dandy.file.service`, `dandy.file.mixin` | `dandy.infrastructure.file.service`, `dandy.infrastructure.file.mixin` |
| `dandy.file.utils`, `dandy.file.exceptions` | *removed* (file helpers moved to `dandy.shared.files`) |
| `dandy.file.audio.*`, `dandy.file.image.*` | *removed* (moved to `dandy.shared.media`) |
| `dandy.cache.*` | `dandy.infrastructure.cache.*` |
| `dandy.recorder.*` | `dandy.infrastructure.recorder.*` |
| `dandy.core.future.*` | `dandy.infrastructure.future.*` |
| `dandy.core.service.*` | `dandy.shared.service.*` |
| `dandy.core.connector.*` | `dandy.shared.connector.*` |
| `dandy.core.typing.*` | `dandy.shared.typing.*` |
| `dandy.core.exceptions` | `dandy.shared.exceptions` |
| `dandy.core.singleton` | `dandy.shared.singleton` |
| `dandy.core.utils` | `dandy.shared.utils` |
| `dandy.core.debug` | `dandy.shared.debug` |
| `dandy.core.constants` | `dandy.shared.constants` |
| `dandy.constants` | `dandy.shared.constants` |
| `dandy.conf.*` | `dandy.shared.settings.*` |
| `dandy.default_settings` | `dandy.shared.settings.default_settings` |
| `dandy.cli.*` (REPL, TUI, main) | *removed* (replaced by `dandy-ide` and `dandy.application.coding.CodingAgent`) |

## How to migrate

1. **Move to root imports wherever possible.** If your code only uses the public API,
   replace `from dandy.<module> import X` with `from dandy import X`. That is the
   stable contract and it will not move again.
2. **For internal imports, apply the map.** A few `sed` passes over the table above
   cover most codebases:
   ```bash
   sed -i \
       -e 's/from dandy\.intel\./from dandy.domain.intel./g' \
       -e 's/from dandy\.tool\./from dandy.domain.tool./g' \
       -e 's/from dandy\.llm\.prompt\./from dandy.domain.prompt./g' \
       -e 's/from dandy\.llm\.request\.message import.*MessageHistory/from dandy.domain.message.history import MessageHistory/g' \
       -e 's/from dandy\.llm\.request\.message import/from dandy.domain.message.message import/g' \
       -e 's/from dandy\.llm\.request\.request import/from dandy.domain.request.request import/g' \
       -e 's/from dandy\.llm\.options import/from dandy.domain.request.options import/g' \
       -e 's/from dandy\.bot\./from dandy.application.bot./g' \
       -e 's/from dandy\.llm\.decoder\.(intel|exceptions) import/from dandy.domain.decision.\1 import/g' \
       -e 's/from dandy\.llm\.decoder\.intelligence\.prompts import/from dandy.domain.decision.prompts import/g' \
       -e 's/from dandy\.llm\.decoder\./from dandy.application.decision./g' \
       -e 's/from dandy\.llm\.diligence\./from dandy.application.diligence./g' \
       -e 's/from dandy\.llm\.tool\./from dandy.application.tool./g' \
       -e 's/from dandy\.llm\.service import/from dandy.application.llm.service import/g' \
       -e 's/from dandy\.llm\.mixin import/from dandy.application.llm.mixin import/g' \
       -e 's/from dandy\.llm\.connector import/from dandy.infrastructure.llm.connector import/g' \
       -e 's/from dandy\.llm\.config import/from dandy.infrastructure.llm.config import/g' \
       -e 's/from dandy\.http\./from dandy.infrastructure.http./g' \
       -e 's/from dandy\.file\./from dandy.infrastructure.file./g' \
       -e 's/from dandy\.cache\./from dandy.infrastructure.cache./g' \
       -e 's/from dandy\.recorder\./from dandy.infrastructure.recorder./g' \
       -e 's/from dandy\.core\.future\./from dandy.infrastructure.future./g' \
       -e 's/from dandy\.core\.service\./from dandy.shared.service./g' \
       -e 's/from dandy\.core\.connector\./from dandy.shared.connector./g' \
       -e 's/from dandy\.core\.typing\./from dandy.shared.typing./g' \
       -e 's/from dandy\.core\.\(exceptions\|singleton\|utils\|debug\) import/from dandy.shared.\1 import/g' \
       -e 's/from dandy\.constants import/from dandy.shared.constants import/g' \
       -e 's/from dandy\.conf\./from dandy.shared.settings./g' \
       -e 's/from dandy import default_settings/from dandy.shared.settings import default_settings/g' \
       $(git grep -l 'from dandy\.' -- '*.py')
   ```
   Then fix the few remaining cases by hand (the table is authoritative).
3. **Verify.** Run your test suite. If you contribute back to this repo, also run
   `just lint-imports` and `just test`.

## The architecture contracts (for contributors)

3.0 enforces the layering with [import-linter](https://github.com/seddonym/import-linter)
in CI (`just lint-imports`). Four core contracts run in `core/pyproject.toml` (plus four
more for `ide/dandy_ide/` in `ide/pyproject.toml`):

1. Domain layer must not import outer layers
2. Shared kernel must not import any layer
3. Infrastructure layer must not import application layer
4. Application layer imports infrastructure only at documented seams

Contract 4 is an allow-list contract: the specific application-to-infrastructure edges
that are necessary (the services building their connectors and adapters) are listed
explicitly in `core/pyproject.toml`, and any other cross-layer import fails the build. If
you need a new edge, the correct move is almost always to route the dependency through
a domain object or a shared-kernel seam instead. See
[Layering and Dependency Rules](../architecture/layering.md) for the full discussion.
