from dandy.shared.exceptions import DandyExternalError, DandyUsageError


class McpError(DandyExternalError):
    pass


class McpConnectionError(McpError):
    pass


class McpTimeoutError(McpError):
    pass


class McpUsageError(DandyUsageError):
    pass
