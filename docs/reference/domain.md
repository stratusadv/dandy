# Domain Layer

The domain is the heart of the framework: the language of structured LLM interaction.
It contains the entities and value objects (Intel, Prompt, Message, the LLM request
body, tool descriptors) and the rules that govern them (schema generation, validation
errors, context-window compaction). It knows nothing about HTTP, files, or which LLM
endpoint it will be pointed at — those are the infrastructure's business.

The domain may depend on the [shared kernel](shared.md) and on itself, on nothing else.

## Intel

[Intel](../domain_model/glossary.md#glossary) is the value object at the center of
everything: a pydantic model describing what the LLM must return.

::: dandy.domain.intel.intel.BaseIntel
    options:
        members:
            - model_inc_ex_class_copy
            - model_to_kwargs
            - model_json_inc_ex_schema
            - model_validate_and_copy
            - model_validate_json_and_copy
            - create_from_file
            - save_to_file

::: dandy.domain.intel.intel.BaseListIntel

::: dandy.domain.intel.intel.DefaultIntel

::: dandy.domain.intel.factory.IntelFactory
    options:
        members:
            - intel_to_json_inc_ex_schema
            - json_str_to_intel_object
            - callable_signature_to_intel_class
            - simple_json_schema_to_intel_class
            - typed_kwargs_to_intel_class

::: dandy.domain.intel.service.IntelService

::: dandy.domain.intel.exceptions

## Tools

[Tools](../domain_model/glossary.md#glossary) are the domain's description of a callable
capability: a name, a description, and a `handle` whose annotated signature becomes the
OpenAI function schema. The `dandy/application/tool/` service is one consumer; tools
are framework-agnostic.

::: dandy.domain.tool.tool.BaseTool
    options:
        members:
            - name
            - description
            - action_label
            - can_mutate_state
            - is_dangerous
            - can_affect_system
            - emits_story_beat
            - working_directory
            - timeout_seconds
            - use_shell
            - handle
            - action_output
            - to_function_dict
            - get_parameters_intel_class
            - run_subprocess

::: dandy.domain.tool.tool
    options:
        members:
            - run_subprocess
            - to_tool_instances

::: dandy.domain.tool.beat.StoryBeat

::: dandy.domain.tool.naming
    options:
        members:
            - sanitize_tool_name
            - qualified_tool_name

::: dandy.domain.tool.exceptions.ToolUsageError

## Skills

[Skills](../domain_model/glossary.md#glossary) bundle a prompt with methods the model can
call; no skill prompt is inlined — the model loads one with `activate_skill`, whose
result carries the instructions. Documented in [Skills](../user_guide/skill.md).

::: dandy.domain.skill.skill.BaseSkill
    options:
        members:
            - name
            - description
            - prompt
            - active
            - tools
            - tool_names
            - get_method
            - method_description

::: dandy.domain.skill.skill
    options:
        members:
            - to_skill_instances

::: dandy.domain.skill.exceptions.SkillUsageError

## MCP servers

[MCP](../user_guide/mcp.md) is the protocol the agent consumes third-party tools,
prompts, and resources over. The domain owns what a configured entry must look like, the
Intel shapes a server's answers translate into, and the servers section of the system
message; the SDK itself never appears here.

::: dandy.domain.mcp.config
    options:
        members:
            - McpServerConfig
            - parse_mcp_server_config
            - MCP_TRANSPORT_STDIO
            - MCP_TRANSPORT_HTTP
            - MCP_TRANSPORT_SSE

::: dandy.domain.mcp.intel
    options:
        members:
            - McpToolIntel
            - McpPromptIntel
            - McpPromptArgumentIntel
            - McpResourceIntel
            - McpContentIntel
            - McpCallIntel
            - McpPromptTextIntel
            - McpServerIntel
            - McpServerSummaryIntel

::: dandy.domain.mcp.prompts.mcp_system_prompt_section

## Prompts

[Prompts](../domain_model/glossary.md#glossary) are built by appending snippets and
rendering with `to_str()`. All builder methods return `self` for chaining.

::: dandy.domain.prompt.prompt.Prompt
    options:
        members:
            - text
            - heading
            - sub_heading
            - title
            - list
            - unordered_list
            - ordered_list
            - array
            - array_random_order
            - unordered_random_list
            - dict
            - divider
            - line_break
            - file
            - directory_list
            - intel
            - intel_schema
            - module_source
            - object_source
            - prompt
            - random_choice
            - to_str
            - estimated_token_count

## Messages and requests

[Messages](../domain_model/glossary.md#glossary) are the wire-neutral conversation
objects. `MessageHistory` accumulates them between calls; `compact_message_history`
trims it to fit a context window (see [Options and Context](../user_guide/options_and_context.md)).

::: dandy.domain.message.message.Message
    options:
        members:
            - text_content
            - canonicalize_tool_calls
            - estimated_token_count
            - model_dump
            - add_content_from_text
            - add_content_from_image_url
            - add_content_from_image_file_path
            - add_content_from_image_base64_string
            - add_content_from_input_audio_url
            - add_content_from_input_audio_file_path
            - add_content_from_input_audio_base64_string

::: dandy.domain.message.history.MessageHistory
    options:
        members:
            - estimated_token_count
            - has_system_message
            - canonicalize_tool_calls
            - add_message
            - append
            - extend
            - prepend

::: dandy.domain.message.compaction
    options:
        members:
            - DEFAULT_CONTEXT_WINDOW
            - COMPACTION_TARGET_RATIO
            - COMPACTION_TRIGGER_RATIO
            - COMPACTION_MAX_TARGET_TOKENS
            - COMPACTION_RECENT_TAIL_TOKENS
            - compaction_target_tokens
            - compaction_trigger_tokens
            - compact_message_history
            - drop_incomplete_tool_round
            - summarizable_middle_range
            - replace_middle_with_summary

Media parts carry a path, not a payload: `dandy.domain.message.media` encodes an
image/audio file into its wire data URI when the request body is built (through
a bounded LRU cache) and returns `None` for an unreadable file so the part
degrades to a text placeholder.

::: dandy.domain.message.media
    options:
        members:
            - MEDIA_ENCODE_CACHE_ENTRY_LIMIT
            - MEDIA_ENCODE_CACHE_BYTE_LIMIT
            - base64_length_for_file_size
            - encoded_media_file
            - image_data_uri_from_path
            - audio_data_from_path
            - audio_payload_length_from_path
            - path_size_or_zero
            - media_placeholder_text

::: dandy.domain.request.request.LlmRequestBody

## Options

[LlmOptions](../user_guide/options_and_context.md) are the tunable knobs for a request
(temperature, penalties, top_p, seed, and the rest of the OpenAI chat-completion
parameters).

::: dandy.domain.request.options.LlmOptions

## Token estimation

Dependency-free token counting (character-class heuristic plus per-message framing
costs, calibrated against real API prompt-token counts), used for context-window
compaction and for prompt size estimates.

::: dandy.domain.tokens.estimate
    options:
        members:
            - TOKEN_COUNT_CALIBRATION_SCALE
            - TOKEN_COUNT_REQUEST_OVERHEAD
            - get_estimated_token_count_for_string
            - get_estimated_token_count_for_image
            - get_estimated_token_count_for_audio
            - get_estimated_token_count_for_tool_calls

## Guards

Middleware-style watchers over a tool loop and an agent's turn boundaries:
each guard observes the events (round starts, executed tool calls, turn
starts, turn ends) and returns a verdict — a steering note appended to the
tool result, a request to compact the conversation, or a failure that stops
the loop. `default_guards()` is the shipped default set (a fresh
`RepeatGuard` + `ContextPressureGuard` pair) used when no `guards=` list is
given.

::: dandy.domain.guard.guard
    options:
        members:
            - Guard
            - GuardChain
            - GuardEvent
            - GuardOutcome

::: dandy.domain.guard.defaults
    options:
        members:
            - default_guards

::: dandy.domain.guard.repeat_guard
    options:
        members:
            - REPEATED_CALL_WARNING_THRESHOLD
            - REPEATED_CALL_STOP_THRESHOLD
            - canonical_tool_arguments
            - RepeatGuard

::: dandy.domain.guard.context_guard
    options:
        members:
            - ContextPressureGuard

## Tool-calling and decision values

The value objects the tool loop and the decision produce.

::: dandy.domain.tool.intel

::: dandy.domain.tool.arguments
    options:
        members:
            - UNKNOWN_TOOL_NAME
            - generate_tool_call_id
            - canonical_tool_call_arguments
            - canonical_tool_calls
            - is_tool_call_rejection

::: dandy.domain.decision.intel

::: dandy.domain.decision.exceptions

## Exceptions

::: dandy.domain.request.exceptions
