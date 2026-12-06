from dandy.domain.intel.intel import BaseIntel

MCP_CONTENT_KIND_TEXT = 'text'
MCP_CONTENT_KIND_IMAGE = 'image'
MCP_CONTENT_KIND_AUDIO = 'audio'
MCP_CONTENT_KIND_RESOURCE = 'resource'
MCP_CONTENT_KIND_BLOB = 'blob'
MCP_CONTENT_KIND_OTHER = 'other'


class McpPromptArgumentIntel(BaseIntel):
    """One argument a server's prompt template takes."""

    name: str = ''
    description: str = ''
    required: bool = False


class McpToolIntel(BaseIntel):
    """One tool a server advertises, in the shape Dandy exposes it as.

    Dynamic seam: `input_schema` is a JSON Schema written by a third-party
    server, so its contents are open-ended and validated only when the model's
    arguments are checked against it. The hint flags come from the server's own
    annotations and decide how the CLI colours the tool's story beat.
    """

    name: str = ''
    description: str = ''
    input_schema: dict = {}
    read_only_hint: bool = False
    destructive_hint: bool = False
    open_world_hint: bool = False


class McpPromptIntel(BaseIntel):
    name: str = ''
    description: str = ''
    arguments: list[McpPromptArgumentIntel] = []


class McpResourceIntel(BaseIntel):
    uri: str = ''
    name: str = ''
    description: str = ''
    mime_type: str = ''


class McpContentIntel(BaseIntel):
    """One content block a server returned from a tool call or resource read.

    ``base64_data`` carries the bytes of an image, audio, or opaque blob block
    so the caller can put them where Dandy keeps received media.
    """

    kind: str = MCP_CONTENT_KIND_TEXT
    text: str = ''
    base64_data: str = ''
    mime_type: str = ''
    uri: str = ''


class McpCallIntel(BaseIntel):
    """What a server answered a tool call or resource read with."""

    blocks: list[McpContentIntel] = []
    structured_text: str = ''
    is_error: bool = False


class McpPromptTextIntel(BaseIntel):
    """A server prompt rendered with arguments."""

    description: str = ''
    text: str = ''


class McpServerIntel(BaseIntel):
    """What a connected server is and what it offers.

    ``instructions`` is the server's own usage guidance for the model, delivered
    when the server is activated.
    """

    name: str = ''
    description: str = ''
    instructions: str = ''
    server_info: str = ''
    tools: list[McpToolIntel] = []
    prompts: list[McpPromptIntel] = []
    resources: list[McpResourceIntel] = []


class McpServerSummaryIntel(BaseIntel):
    """One configured server as the registry, the system message, and the banner see it.

    Deliberately connection-free: what is configured is reportable without
    opening anything, so nothing that reads this list ever waits on a server.
    """

    name: str = ''
    description: str = ''
    active: bool = False
