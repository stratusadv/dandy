# Tool Calling

**Domain concepts:** [Tool](../domain_model/glossary.md#glossary), tool call, tool round.

**Lives in:** `dandy/domain/tool/` (the `BaseTool` descriptor — pure) and
`dandy/application/tool/` (the calling loop — a use case).

## A tool is a class

`BaseTool` is an abstract, inheritance-style descriptor: set `name` and `description`,
override `handle()` with a typed signature. The signature *is* the schema the model sees
— there is no separate schema declaration, and nothing to keep in sync. Each parameter
can also describe itself with `Annotated[type, 'description']`, which emits a per-property
`description` in the wire schema (providers weight those heavily when choosing argument
values), so the tool-level `description` can stay about the tool's purpose:

```python
from typing import Annotated

from dandy import BaseTool


class GetWeatherTool(BaseTool):
    name = 'get_weather'
    description = 'Get the current weather for a location.'

    def handle(
        self,
        location: Annotated[str, 'City or postal code to look up.'] = '',
        units: Annotated[str, 'Temperature scale for the result.'] = 'celsius',
    ) -> str:
        return weather_service.get(location, units)
```

- No default on a parameter ⇒ required in the schema; with a default ⇒ optional.
- A plain string in `Annotated[...]` becomes the property's `description` (pydantic ignores
  bare strings, so the framework lifts it into a `FieldInfo`); an
  `Annotated[type, Field(description=..., ...)]` passes through with its constraints, and an
  explicit `Field(description=...)` wins over a plain string in the same annotation.
- A `handle(self)` with no parameters yields a no-argument tool (empty `properties`).
- `handle` is abstract: a tool class without an override cannot be instantiated.
- `tools=[...]` accepts a mix of classes and instances; everything is normalized to
  instances before the wire call.
- An optional `action_label` class attribute (next to `name` / `description`) and an
  `action_output(**validated_args)` override let a UI show exactly what the tool is
  doing while it runs — for example, label `'Reading'` with output
  `'src/foo.py lines 1-10'`. Without a label, the title-cased tool name is used;
  without an output override, the label stands alone. The `can_mutate_state`
  class attribute (default `False`) marks tools that can change state, the
  `is_dangerous` class attribute (default `False`) marks tools whose calls can
  do real harm, and the `can_affect_system` class attribute (default `False`)
  marks tools that reach outside the project; UIs can style each risk tier
  differently (for example, Dandy IDE's Agent Console). The `emits_story_beat`
  class attribute (default `True`) suppresses the execution beat entirely for a
  tool that renders its own UI while it runs; `QuestionTool` sets it `False`
  because the interactive prompt itself displays the action.

## The execute-and-loop

```python
result = bot.llm.tools.prompt_to_intel(
    'What is the weather in Toronto?',
    intel_class=WeatherIntel,
    tools=[GetWeatherTool],
    max_tool_iterations=5,
    progress_callback=print,
)
```

`ToolService` keeps calling the model; when it requests tools, the framework validates
the arguments against the derived schema, calls `tool.handle(**arguments)` with Python
types (booleans and integers parsed, not left as JSON text), feeds the result back as a
`role='tool'` message, and loops until the model produces the final Intel.

- `max_tool_iterations` caps the rounds (default 5; `None` = no cap — the coding agent
  runs uncapped, at the cost of unbounded API spend).
- Guards watch the loop live (`dandy/domain/guard/`): the service runs a
  `GuardChain` of middleware-style `Guard` watchers, each observing the loop's
  events and returning a verdict — a steering note appended to the tool result,
  a request to compact the conversation, or a failure that stops the loop with
  `LlmExternalError` before the next request. The shipped `RepeatGuard`
  counts every executed call against a canonical signature (whitespace runs
  folded in every string value, sorted-key compact JSON of the validated
  kwargs), so re-typed calls with line-wrap, indent, or key-order drift share
  one signature, while different arguments are different calls that never
  accumulate against each other no matter how often they produce the same
  result: the result fed back to the model carries a steering note from the
  third identical call, and the loop raises `LlmExternalError` at ten. The
  shipped `ContextPressureGuard` requests compaction once the conversation's
  estimated token count passes 80% of the resolved context window, and fails
  the loop if the pressure re-asserts after a compaction while the conversation
  still exceeds the whole window. The chain is injectable: `prompt_to_intel`
  accepts `guards=` (a list replaces the shipped defaults, an empty list
  disables guarding), and `Agent` builds its guard set once per conversation
  (`guards=`, or the shipped pair) and passes the same instances through every
  turn, so a guard's state (for example the
  repeat guard's counts) accumulates across the conversation until
  `Agent.clear()` resets it through `Guard.reset()` (the shipped `RepeatGuard`
  halves its counts at each turn past the first, so repeats spread across a
  long conversation cool instead of accumulating). The same guards can also
  watch the turn boundaries (`Guard.on_turn_start` / `Guard.on_turn_end`) —
  see [Agent](agent.md#guards).
- Invalid arguments are fed back to the model as a tool message so it can self-correct.
- An explicit `tool_functions={'name': handler}` entry wins over the tool's own
  `handle()`; handlers receive the parsed argument Intel and return a string or Intel.
- A `progress_callback` (typed `Callable[[StoryBeat], None]`) gets a `StoryBeat`
  per event: one for the model's narration sentence (when it wrote one, a
  description-only beat marked `kind='narration'`), and one per executed tool
  that emits a story beat (a tool sets `emits_story_beat = False` to render its
  own story instead of a beat), carrying the tool's `action_label` as `label`, its
  `action_output(**validated_args)` result as `description`, and its
  `can_mutate_state`, `is_dangerous`, and `can_affect_system` flags under the
  same field names. Compaction notices are description-only beats too. The split
  exists so a UI (such as Dandy IDE's Agent Console) can style labels,
  descriptions, risk tiers, narrations, and compaction notices independently.
- A `verbose_callback` gets one line per event for debugging, including a `GAVE UP` line
  when a finite cap is hit.
- A `tool_call_callback` (typed `Callable[[str, dict[str, object]], None]`) is fired once
  per executed tool call with the tool name and its validated keyword arguments — after
  the `handle()` / `tool_function` dispatch, so a call whose arguments fail validation
  never fires it. `Agent.turn` and `Agent.run` accept and forward it so hosts
  can observe which tools executed and which files were touched during a turn.

## Subprocess tools

`BaseTool` carries a subprocess helper. Subprocess tools set `working_directory` (or
override the property), `timeout_seconds = 30`, and `use_shell = False`, then call
`self.run_subprocess(command, timeout_seconds=None)` — a 20,000-char output cap, never
raises, so the model always gets a string it can react to. The built-in
`run_command` / `git_status` / `git_diff` tools are exactly this pattern.

## Wire behavior

- `tools` / `tool_choice` are explicit request-body fields.
- Passing tools **clears `response_format`** on the request (strict response_format plus
  non-strict tools 400-errors on OpenAI); the final answer is still validated by the
  Intel retry loop.
- Calling `bot.llm.prompt_to_intel(..., tools=[...])` directly returns
  `ToolCallsIntel` (the raw tool calls) instead of your Intel — the manual path for
  driving the conversation yourself.
