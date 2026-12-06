# Skills

**Domain concepts:** [Skill](../domain_model/glossary.md#glossary), skill loading,
`activate_skill`.

**Lives in:** `dandy/domain/skill/` (the `BaseSkill` descriptor — pure) and
`dandy/application/skill/` (the `SkillService` registry — a use case).

## A skill is a prompt plus methods

A **skill** bundles instructions (a `prompt`) with a set of Python methods the model
can call. It is a [tool](tool_calling.md) with a payload: the tool carries execution,
the skill carries *when and how* the model should use it.

```python
from dandy import BaseSkill


class WeatherSkill(BaseSkill):
    name = 'weather'
    description = 'Get current weather. Use when the user asks about the weather.'
    prompt = 'Answer weather questions using the weather tool.'
    active = False
    tools = ['current']

    def current(self, location: str) -> str:
        """Get the current weather for a location."""
        return weather_service.get(location)
```

- `tools` lists method names; each method is exposed as a tool named
  `{skill}_{method}` (here, `weather_current`).
- The method's docstring first line is the tool description; the method's typed
  signature is the tool's parameter schema — same rules as a tool's `handle`
  (every parameter needs an annotation; no default = required).
- `active` (default `True`) is a deprecated gate that now only controls tool
  exposure (below). It can be overridden at instantiation:
  `WeatherSkill(active=False)`.
- A skill with an empty `tools` list is legal: it contributes instructions only.

## On-demand prompts

No skill prompt is inlined in the system message. The system message lists
every registered skill as a `- name: description` line, and the model loads a
skill's full instructions on demand by calling the built-in `activate_skill`
tool with the skill's `name`. The tool's result is the skill's `prompt`,
delivered as a `role='tool'` message — the instructions enter the conversation
at the moment the model decides it needs them, instead of sitting in the
system prompt of every conversation.

| | `active = True` | `active = False` |
|---|---|---|
| System message | `name: description` line only | `name: description` line only |
| Tools | All method tools from the first request | Method tools appear after `activate_skill` |
| `activate_skill` offered | Until the skill's prompt is loaded | Until the skill is loaded |
| Prompt context cost | Never inlined | Never inlined |

`activate_skill` stays on the tool array while any registered skill still has
an unread prompt (or gated tools to unlock). The registry reports it while it is
still useful, but once a conversation has been offered a tool the loop keeps
serving it: the wire tool array only ever grows by appending, so after the last
skill loads `activate_skill` remains in the array for that conversation (a
close call returns its instructions again, a miss lists what exists). Loading is
one-way within a conversation: a loaded skill stays loaded (re-loading it just
re-delivers its instructions). `bot.reset()` (or `Agent.clear()`) clears the load
bookkeeping, so the next conversation starts fresh. See
[Prompt Caching](prompt_caching.md) for why the array never shrinks.

## Registering skills

On a `Bot`, skills are a class attribute — the same registration surface as `role`,
`task`, and `guidelines`:

```python
class AssistantBot(Bot):
    role = 'Assistant'
    skills = [NotesSkill, WeatherSkill]  # classes or instances
```

The skill section is appended to the bot's system message. A bot without skills
behaves exactly as before.

On an `Agent`, skills are a constructor argument; they register on the agent's
shared bot at construction, after the bot's own skills:

```python
agent = Agent(bot, tools=[...], skills=[GitSkill])
```

## Naming and collisions

- Two registered skills cannot share a `name`.
- Generated tool names (`{skill}_{method}`) cannot collide with each other or with a
  tool you pass to `prompt_to_intel`; a collision fails fast with
  `LlmUsageError` before any request goes out.
- `activate_skill` is reserved; a skill must not generate it as a tool name.
- Every skill must have a `description` — the system message lists only names
  and descriptions, so without one the model never knows the skill exists.
  Write it as a trigger: what the skill does and *when* to use it.

## How it maps to the wire

- The skill section is static per conversation: it is part of the system message
  at/before the first request and is never rewritten mid-loop.
- Skill tools join the per-round tool array of the [execute-and-loop](tool_calling.md):
  the `tools=...` you pass at call time, plus whatever skills are loaded in that
  round. When a skill with gated tools loads mid-loop, its tools join the next
  round's array; the array only ever grows by appending (see
  [Prompt Caching](prompt_caching.md)).
- Everything downstream of the tool array is unchanged: argument validation,
  `handle()`-style dispatch, `progress_callback` action sentences, and recording.
