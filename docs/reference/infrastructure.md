# Infrastructure Layer

Infrastructure is where the framework meets the outside world: OpenAI-compatible LLM
endpoints over HTTP, the filesystem, SQLite, the thread pool, and the recorder that
persists event logs. Every adapter implements a seam from the
[shared kernel](shared.md) (a service or a connector) so the domain never learns which
endpoint, disk, or database it is running against.

The infrastructure layer may depend on the [domain](domain.md) and the [shared
kernel](shared.md). It may not import from `application` or `interfaces` except at the
few documented seams.

## LLM

::: dandy.infrastructure.llm.config.LlmConfig
    options:
        members:
            - api_key
            - generate_request_body
            - get_response_content
            - get_settings_value
            - host
            - port
            - reset

::: dandy.infrastructure.llm.connector.LlmConnector
    options:
        members:
            - prompt_to_intel
            - retry_request_to_intel
            - reset

## HTTP

::: dandy.infrastructure.http.connector.HttpConnector
    options:
        members:
            - request_to_response

::: dandy.infrastructure.http.service.HttpService
    options:
        members:
            - get
            - post
            - request_intel_to_response_intel
            - reset

::: dandy.infrastructure.http.mixin.HttpServiceMixin

::: dandy.infrastructure.http.url.Url

::: dandy.infrastructure.http.intel

::: dandy.infrastructure.http.timeout
    options:
        members:
            - get_connection_timeout

::: dandy.infrastructure.http.streaming
    options:
        members:
            - assemble_streamed_completion_body

::: dandy.infrastructure.http.exceptions

## File

::: dandy.infrastructure.file.service.FileService
    options:
        members:
            - append
            - exists
            - make_directory
            - mkdir
            - read
            - remove
            - remove_directory
            - rm
            - write
            - reset

::: dandy.infrastructure.file.mixin.FileServiceMixin

## Cache

[Caching](../user_guide/caching.md): the abstract cache, the in-memory and SQLite
implementations, the key generator, and the decorators.

::: dandy.infrastructure.cache.cache.BaseCache

::: dandy.infrastructure.cache.memory.cache.MemoryCache

::: dandy.infrastructure.cache.sqlite.cache.SqliteCache

::: dandy.infrastructure.cache.sqlite.connection.SqliteConnection

::: dandy.infrastructure.cache.key
    options:
        members:
            - generate_cache_key
            - convert_to_hashable_str

::: dandy.infrastructure.cache.memory.decorators.cache_to_memory

::: dandy.infrastructure.cache.sqlite.decorators.cache_to_sqlite

## Recorder

[Recording](../user_guide/recording.md): the event model, the singleton recorder, the
recording container, and the renderers (HTML / JSON / Markdown).

::: dandy.infrastructure.recorder.events.EventType

::: dandy.infrastructure.recorder.events.EventAttribute

::: dandy.infrastructure.recorder.events.Event

::: dandy.infrastructure.recorder.store.EventStore

::: dandy.infrastructure.recorder.recording.Recording

::: dandy.infrastructure.recorder.recorder.Recorder
    options:
        members:
            - add_event
            - flight_events
            - capture_flight_events
            - should_capture
            - start_recording
            - stop_recording
            - stop_all_recording
            - is_recording
            - get_recording
            - delete_recording
            - delete_all_recordings
            - to_html_file
            - to_html_str
            - to_json_file
            - to_json_str
            - to_markdown_file
            - to_markdown_str

::: dandy.infrastructure.recorder.renderer.renderer.BaseRecordingRenderer

::: dandy.infrastructure.recorder.flight.save_flight_recording

::: dandy.infrastructure.recorder.decorators
    options:
        members:
            - recorder_to_html_file
            - recorder_to_json_file
            - recorder_to_markdown_file

::: dandy.infrastructure.recorder.exceptions

## Futures

[Concurrency](../user_guide/futures.md): the thread-pool future and the free function
that runs a callable on the pool.

::: dandy.infrastructure.future.future.AsyncFuture
    options:
        members:
            - cancel
            - cancelled
            - done
            - get_result
            - result
            - set_timeout

::: dandy.infrastructure.future.process.process_to_future

::: dandy.infrastructure.future.exceptions

## MCP

The [Model Context Protocol](../user_guide/mcp.md) adapter: one private event-loop thread
holding one connection per server, over stdio (a spawned process) or a remote Streamable
HTTP/SSE transport. Synchronous callers submit coroutines to that loop and wait while
polling `stop_signal`, so a hung server aborts on double-escape like any other tool. The
SDK's pydantic results are translated into domain Intels here, so no SDK type escapes this
layer.

::: dandy.infrastructure.mcp.hub.McpHub
    options:
        members:
            - connect
            - describe
            - tools
            - prompts
            - call_tool
            - get_prompt
            - list_resources
            - read_resource
            - close
            - shutdown
            - connected_names
            - is_connected

::: dandy.infrastructure.mcp.hub.mcp_hub

::: dandy.infrastructure.mcp.transport
    options:
        members:
            - stdio_parameters
            - remote_transport

::: dandy.infrastructure.mcp.translate
    options:
        members:
            - server_info_text
            - tools_to_intel
            - prompts_to_intel
            - resources_to_intel
            - call_result_to_intel
            - read_result_to_intel
            - prompt_result_to_intel

::: dandy.infrastructure.mcp.exceptions
