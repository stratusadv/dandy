import asyncio
import atexit
import concurrent.futures
import threading
import time
from collections.abc import Callable, Coroutine
from typing import Any

from mcp import Client, StdioServerParameters, types
from mcp.shared.exceptions import MCPError as McpSdkError

from dandy.domain.mcp.config import McpServerConfig
from dandy.domain.mcp.intel import (
    McpCallIntel,
    McpPromptIntel,
    McpPromptTextIntel,
    McpResourceIntel,
    McpServerIntel,
    McpToolIntel,
)
from dandy.infrastructure.mcp.exceptions import (
    McpConnectionError,
    McpError,
    McpTimeoutError,
    McpUsageError,
)
from dandy.infrastructure.mcp.translate import (
    call_result_to_intel,
    prompt_result_to_intel,
    prompts_to_intel,
    read_result_to_intel,
    resources_to_intel,
    server_info_text,
    tools_to_intel,
)
from dandy.infrastructure.mcp.transport import remote_transport, stdio_parameters
from dandy.shared.cancellation import check_cancelled, current_cancellation_token
from dandy.shared.constants import MCP_CLIENT_NAME, MCP_POLL_SECONDS, __VERSION__

_DEFAULT_TIMEOUT_SECONDS = 30


class _Connection:
    """One server's live connection, owned by one task on the hub's loop."""

    def __init__(self, config: McpServerConfig) -> None:
        self.config: McpServerConfig = config
        self.client: Client | None = None
        self.intel: McpServerIntel | None = None
        self.error: str = ''
        self.ready: threading.Event = threading.Event()
        self.stop_requested: asyncio.Event | None = None
        self.holder: concurrent.futures.Future | None = None

    @property
    def is_live(self) -> bool:
        return self.client is not None and self.intel is not None


class McpHub:
    """Every MCP server connection the process holds, driven from sync code.

    The MCP SDK is asyncio and the rest of Dandy (including the terminal the
    user is typing into) is synchronous, so the hub owns one private event-loop
    thread: each connected server's `Client` lives in one task on that loop for
    as long as it is connected, and every request is submitted to the loop and
    waited on with a wall-clock deadline, so a server that stops answering can
    never wedge a turn and no thread but the loop thread ever touches a
    connection. A timed-out or stopped request cancels its own coroutine and
    leaves the connection usable; a connection that dies is closed and
    forgotten, so the next activation reconnects.

    `transport_for` is the seam tests use: it resolves a config to whatever
    `Client` connects to, so a suite can hand it an in-process server instead of
    a command or a URL.
    """

    def __init__(self, transport_for: Callable[[McpServerConfig], Any] | None = None) -> None:
        self._transport_for: Callable[[McpServerConfig], Any] = transport_for or _transport_for
        self._loop: asyncio.AbstractEventLoop | None = None
        self._loop_thread: threading.Thread | None = None
        self._connections: dict[str, _Connection] = {}
        self._lock: threading.RLock = threading.RLock()

    @property
    def connected_names(self) -> list[str]:
        """The servers holding a live connection right now."""
        with self._lock:
            return sorted(name for name, item in self._connections.items() if item.is_live)

    def is_connected(self, server_name: str) -> bool:
        with self._lock:
            connection = self._connections.get(server_name)

        return connection is not None and connection.is_live

    def connect(self, config: McpServerConfig) -> McpServerIntel:
        """Open one server and describe what it offers.

        An unreachable server raises `McpConnectionError` naming what went
        wrong, never a silent empty description.
        """
        with self._lock:
            connection = self._connections.get(config.name)

            if connection is not None and connection.is_live:
                assert connection.intel is not None
                return connection.intel

            if connection is not None:
                self._abandon(connection)

            self._start_loop()

            connection = _Connection(config)
            self._connections[config.name] = connection
            connection.holder = self._submit(self._hold(connection))

        timeout_seconds = self._timeout_for(config)

        if not _wait_for_event(connection.ready, timeout_seconds + MCP_POLL_SECONDS):
            self._abandon(connection)
            self._raise_if_stopped()
            message = (
                f'The MCP server "{config.name}" did not answer within {timeout_seconds} seconds.'
            )
            raise McpTimeoutError(message)

        self._raise_if_stopped()

        if connection.error or not connection.is_live:
            reason = connection.error or 'the connection closed during setup'
            self._abandon(connection)
            message = f'The MCP server "{config.name}" could not be used: {reason}'
            raise McpConnectionError(message)

        assert connection.intel is not None

        return connection.intel

    def describe(self, server_name: str) -> McpServerIntel:
        """What a connected server offers (its name alone when it is gone)."""
        return self._connection(server_name).intel or McpServerIntel(name=server_name)

    def tools(self, server_name: str) -> list[McpToolIntel]:
        return self.describe(server_name).tools

    def prompts(self, server_name: str) -> list[McpPromptIntel]:
        return self.describe(server_name).prompts

    def call_tool(
        self, server_name: str, tool_name: str, arguments: dict, timeout_seconds: int = 0
    ) -> McpCallIntel:
        connection = self._connection(server_name)

        return self._request(
            connection,
            lambda client: call_tool(client, tool_name, arguments),
            self._timeout_for(connection.config, timeout_seconds),
            f'call the tool "{tool_name}" on the MCP server "{server_name}"',
        )

    def get_prompt(
        self, server_name: str, prompt_name: str, arguments: dict[str, str]
    ) -> McpPromptTextIntel:
        connection = self._connection(server_name)

        return self._request(
            connection,
            lambda client: get_prompt(client, prompt_name, arguments),
            self._timeout_for(connection.config),
            f'get the prompt "{prompt_name}" from the MCP server "{server_name}"',
        )

    def list_resources(self, server_name: str) -> list[McpResourceIntel]:
        connection = self._connection(server_name)

        return self._request(
            connection,
            list_resources,
            self._timeout_for(connection.config),
            f'list the resources of the MCP server "{server_name}"',
        )

    def read_resource(self, server_name: str, uri: str) -> McpCallIntel:
        connection = self._connection(server_name)

        return self._request(
            connection,
            lambda client: read_resource(client, uri),
            self._timeout_for(connection.config),
            f'read the resource "{uri}" from the MCP server "{server_name}"',
        )

    def close(self, server_name: str | None = None) -> None:
        """Close one server's connection, or every one, keeping the loop alive."""
        with self._lock:
            if server_name is None:
                closing = list(self._connections.values())
                self._connections.clear()
            else:
                closing = [self._connections.pop(server_name)]

        for connection in closing:
            close_connection(connection)

    def shutdown(self) -> None:
        """Close every connection and stop the loop thread."""
        self.close()

        with self._lock:
            loop, thread = self._loop, self._loop_thread
            self._loop, self._loop_thread = None, None

        if loop is None or thread is None:
            return

        loop.call_soon_threadsafe(loop.stop)
        thread.join(timeout=5.0)
        loop.close()

    def _connection(self, server_name: str) -> _Connection:
        with self._lock:
            connection = self._connections.get(server_name)

        if connection is None or not connection.is_live:
            message = f'The MCP server "{server_name}" is not connected; activate it first.'
            raise McpUsageError(message)

        return connection

    def _timeout_for(self, config: McpServerConfig, override: int = 0) -> float:
        from dandy.shared.settings import settings  # noqa: PLC0415

        default = int(getattr(settings, 'MCP_STARTUP_TIMEOUT_SECONDS', 0) or 0)
        default = default or _DEFAULT_TIMEOUT_SECONDS

        return float(override or config.timeout_seconds or default)

    async def _hold(self, connection: _Connection) -> None:
        """Own one connection until it is asked to stop, then unwind it fully."""
        config = connection.config
        timeout_seconds = self._timeout_for(config)

        try:
            async with client_for(self._transport_for(config), timeout_seconds) as client:
                connection.intel = McpServerIntel(
                    name=config.name,
                    description=config.description,
                    instructions=client.instructions or '',
                    server_info=server_info_text(client),
                    tools=tools_to_intel(await listed(client, 'tools', client.list_tools)),
                    prompts=prompts_to_intel(await listed(client, 'prompts', client.list_prompts)),
                    resources=resources_to_intel(
                        await listed(client, 'resources', client.list_resources)
                    ),
                )
                connection.client = client
                connection.stop_requested = asyncio.Event()
                connection.ready.set()
                await connection.stop_requested.wait()
        except asyncio.CancelledError:
            raise
        except BaseException as error:
            # Declared MCP-connection boundary: record any transport/task failure for waiters.
            connection.error = failure_text(error, timeout_seconds)
        finally:
            connection.client = None
            connection.intel = None
            connection.ready.set()

    def _request(
        self,
        connection: _Connection,
        build_request: Callable[[Client], Coroutine],
        timeout_seconds: float,
        description: str,
    ) -> Any:
        client = connection.client

        if client is None or self._loop is None:
            message = (
                f'The MCP server "{connection.config.name}" is not connected; activate it first.'
            )
            raise McpUsageError(message)

        future = asyncio.run_coroutine_threadsafe(build_request(client), self._loop)
        deadline = time.monotonic() + timeout_seconds

        while True:
            try:
                return future.result(timeout=MCP_POLL_SECONDS)
            except concurrent.futures.TimeoutError:
                self._check_still_possible(connection, deadline, description)
            except McpSdkError as error:
                if _is_answer_timeout(error):
                    raise timeout_failure(description) from error

                raise connection_failure(connection, description, failure_text(error)) from error
            except TimeoutError as error:
                raise timeout_failure(description) from error
            except (ConnectionError, OSError) as error:
                self._abandon(connection)
                raise connection_failure(connection, description, str(error)) from error

    def _check_still_possible(
        self, connection: _Connection, deadline: float, description: str
    ) -> None:
        check_cancelled()

        if time.monotonic() > deadline:
            raise timeout_failure(description)

        if not connection.is_live:
            raise disconnection_failure(connection)

    def _raise_if_stopped(self) -> None:
        check_cancelled()

    def _abandon(self, connection: _Connection) -> None:
        with self._lock:
            if self._connections.get(connection.config.name) is connection:
                del self._connections[connection.config.name]

        close_connection(connection)

    def _submit(self, coroutine: Coroutine) -> concurrent.futures.Future:
        assert self._loop is not None

        return asyncio.run_coroutine_threadsafe(coroutine, self._loop)

    def _start_loop(self) -> None:
        if self._loop is not None:
            return

        loop = asyncio.new_event_loop()
        thread = threading.Thread(target=run_loop, args=(loop,), daemon=True)

        self._loop = loop
        self._loop_thread = thread

        thread.start()


def client_for(transport: Any, timeout_seconds: float) -> Client:
    return Client(
        transport,
        read_timeout_seconds=timeout_seconds,
        client_info=types.Implementation(name=MCP_CLIENT_NAME, title='Dandy', version=__VERSION__),
    )


async def listed(client: Client, capability: str, list_call: Callable) -> list[Any]:
    """One capability list, empty when the server did not advertise the capability.

    Asking a server that never advertised tools/prompts/resources earns a method
    error, which is not a connection failure — the capability reads as empty and
    the rest of the server still works.
    """
    if getattr(client.server_capabilities, capability, None) is None:
        return []

    try:
        result = await list_call()
    except McpSdkError:
        return []

    return list(getattr(result, capability, None) or [])


async def call_tool(client: Client, tool_name: str, arguments: dict) -> McpCallIntel:
    return call_result_to_intel(await client.call_tool(tool_name, arguments))


async def get_prompt(
    client: Client, prompt_name: str, arguments: dict[str, str]
) -> McpPromptTextIntel:
    return prompt_result_to_intel(await client.get_prompt(prompt_name, arguments))


async def list_resources(client: Client) -> list[McpResourceIntel]:
    return resources_to_intel((await client.list_resources()).resources)


async def read_resource(client: Client, uri: str) -> McpCallIntel:
    return read_result_to_intel(await client.read_resource(uri))


def _transport_for(config: McpServerConfig) -> StdioServerParameters | Any:
    return stdio_parameters(config) if config.is_stdio else remote_transport(config)


def run_loop(loop: asyncio.AbstractEventLoop) -> None:
    asyncio.set_event_loop(loop)

    try:
        loop.run_forever()
    finally:
        for task in asyncio.all_tasks(loop):
            task.cancel()


def _wait_for_event(event: threading.Event, timeout_seconds: float) -> bool:
    """Wait for an event, waking early when the user stops the run."""
    deadline = time.monotonic() + timeout_seconds

    while time.monotonic() < deadline:
        if event.wait(MCP_POLL_SECONDS):
            return True

        if current_cancellation_token().is_set():
            return False

    return False


def close_connection(connection: _Connection) -> None:
    """Ask a holder task to unwind, and wait briefly for it to finish."""
    holder = connection.holder
    connection.client = None

    if holder is None:
        return

    holder.cancel()

    deadline = time.monotonic() + 5.0

    while time.monotonic() < deadline:
        try:
            holder.result(timeout=MCP_POLL_SECONDS)
        except concurrent.futures.TimeoutError:
            continue
        except BaseException:
            # Declared MCP-teardown boundary: ignore shutdown errors while awaiting cleanup.
            return
        else:
            return


def failure_text(error: BaseException, timeout_seconds: float = 0) -> str:
    if _is_answer_timeout(error):
        return f'it did not answer within {timeout_seconds} seconds'

    return str(error).strip() or type(error).__name__


def _is_answer_timeout(error: BaseException) -> bool:
    """Whether the SDK gave up waiting for an answer (its own read timeout)."""
    return isinstance(error, TimeoutError) or 'timed out' in str(error).lower()


def timeout_failure(description: str) -> McpTimeoutError:
    message = f'Timed out trying to {description}.'

    return McpTimeoutError(message)


def connection_failure(connection: _Connection, description: str, reason: str) -> McpError:
    message = (
        f'The MCP server "{connection.config.name}" failed while trying to {description}: {reason}'
    )

    return McpConnectionError(message)


def disconnection_failure(connection: _Connection) -> McpError:
    message = f'The MCP server "{connection.config.name}" disconnected.'

    return McpConnectionError(message)


mcp_hub = McpHub()

atexit.register(mcp_hub.shutdown)
