# Annotated tool parameter descriptions

- Developer: Nathan Johnson (nathanj@stratusadv.com)
- Status: Executed
- Date: 2026-12-03-13-32

## End State

`BaseTool.to_function_dict()['function']['parameters']['properties'][<param>]` carries a
`description` for every parameter of a tool whose `handle()` signature annotates it with
`Annotated[type, 'description string']`, and `ReadFileTool` / `SearchFilesTool` ship that way
so the wire schema explains each parameter where the tool-level `description` paragraph does
not.

## Observable Concern

The same generated intel class also validates tool arguments in `ToolService._process_tool_call`,
so the `Annotated` → `FieldInfo` conversion must leave the annotation's constraint semantics
(required-ness, defaults, `| None`, `Field` constraints) exactly as the plain-tuple path does —
a tool that stops accepting the arguments it used to accept would only surface at runtime.

## Current State

- The parameter schema is built by
  `dandy.shared.typing.signature.get_typed_kwargs_from_callable_signature`: every parameter
  becomes a bare `(annotation, default_or_Ellipsis)` tuple for pydantic `create_model`
  (`dandy/domain/intel/factory.py:callable_signature_to_intel_class` →
  `dandy/domain/intel/intel.py` base models). Verified live: emitted properties carry only
  `title`/`type`/`default` — zero descriptions (grep: `Annotated[` and
  `Field(description` have no matches anywhere in `dandy/`).
- Verified pydantic 2 behavior in this venv:
  - `Annotated[int, 'desc']` alone → pydantic **ignores** the string (no description in schema).
  - `FieldInfo.from_annotated_attribute(Annotated[T, 'desc'], default)` yields a usable
    FieldInfo; setting `.description` manually emits it; `...` keeps the field required.
  - `Annotated[int, Field(ge=1, description='x')]` passed through in the tuple emits
    `description` + `minimum` with **no conversion needed** (pydantic handles FieldInfo metadata).
  - When both a `Field(description=...)` and a plain string are in the metadata, the
    FieldInfo description wins.
  - `@tool_error` (`functools.wraps`) preserves `Annotated` annotations through
    `inspect.signature`.
- `TypedKwargs.__contains__` compares `entry[0]` types; plain (non-Annotated) signatures are
  unchanged by the plan, so containment comparisons don't drift.
- `IntelFactory._validate_json_schema_or_error` requires each property to keep a
  type-describing key — descriptions don't remove `type` (verified).
- Fakes: `tests/application/tool/intelligence/tools.py` (WeatherTool family); schema tests in
  `tests/domain/tool/test_tool.py`, `tests/shared/typing/test_signature.py`,
  `tests/domain/intel/test_intel_factory.py`.
- Bloated-description migration targets: `ReadFileTool` (`read_file_tool.py`) and
  `SearchFilesTool` (`search_tool.py`) — both cram per-parameter semantics into the tool-level
  `description` paragraph; no test asserts their exact description text (verified by grep).
- The user approved this exact change ("Yes please" to: implement Annotated parameter
  descriptions end-to-end with tests plus a one-or-two-tool migration), so the goal is
  confirmed and this doc is Approved on creation.

## Plan

1. Convert `Annotated` string descriptions in the signature extractor
   - In `dandy/shared/typing/signature.py`, when a parameter's annotation is `Annotated` and its
     metadata contains a plain `str`: build a `FieldInfo` via
     `FieldInfo.from_annotated_attribute(annotation, default)`, set `.description` to the first
     string metadata when the FieldInfo has none, and emit `(inner_type, field_info)` in the
     typed kwargs. Non-Annotated and Annotated-without-string annotations take the exact current
     path (FieldInfo metadata inside `Annotated` already passes through untouched).
   - Done when `get_typed_kwargs_from_callable_signature` returns a description-carrying
     `FieldInfo` tuple for `Annotated[str, 'x']` parameters and unchanged tuples otherwise.
2. Prove the schema surface end-to-end (tests)
   - New cases in `tests/shared/typing/test_signature.py` (conversion + pass-through + required
     handling + Field-description-wins), `tests/domain/intel/test_intel_factory.py`
     (`callable_signature_to_intel_class` emits per-property descriptions and validation
     semantics are unchanged), and `tests/domain/tool/test_tool.py` with a new
     `DescribedWeatherTool` fake in `tests/application/tool/intelligence/tools.py`
     (`to_function_dict` properties carry `description`).
   - Done when those tests pass under pytest and `python -m unittest`.
3. Migrate the two worst-offending agent tools
   - `ReadFileTool` and `SearchFilesTool`: annotate every `handle()` parameter with
     `Annotated[type, '...']`, trim the tool-level `description` to the tool's purpose, moving
     per-parameter prose into the parameter descriptions without losing any guidance.
   - Done when their emitted `to_function_dict()` schemas show per-property descriptions and
     the existing hermetic tool tests still pass.
4. Docs + agent guidance
   - Document `Annotated[type, 'description']` parameter descriptions in
     `docs/user_guide/tool_calling.md`, note it in the AGENTS.md tool-calling bullet, and add a
     `docs/changelog/v3.md` entry.
   - Done when `just docs-tests` (mkdocs build --strict) passes.

## Completion Test

```bash
# per-parameter descriptions on the real migrated tool schema
PYTHONPATH=. DANDY_SETTINGS_MODULE=tests.dandy_settings .venv/bin/python -c "
import json
from dandy.application.agent.intelligence.tools.file.read_file_tool import ReadFileTool
props = ReadFileTool().to_function_dict()['function']['parameters']['properties']
assert all('description' in p for p in props.values()), props
print(json.dumps(props['start_line'], indent=2))
"
# targeted suites under pytest AND the unittest runner
just test-app tests/shared/typing tests/domain/intel tests/domain/tool tests/application/tool tests/application/agent/intelligence/tools -q
PYTHONPATH=. DANDY_SETTINGS_MODULE=tests.dandy_settings python -m unittest -v \
  tests.shared.typing.test_signature tests.domain.intel.test_intel_factory tests.domain.tool.test_tool
ruff check . && ruff format --check .
just docs-tests
```

Plus a vision-free smoke through the schema itself: the printed `start_line` property JSON
shows `"description"` naming the 1-based line semantics.

## Deviations

none yet
