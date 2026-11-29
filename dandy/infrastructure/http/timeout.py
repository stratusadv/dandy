from dandy.shared.settings import settings


def get_connection_timeout() -> float | tuple[float, float] | None:
    """The requests timeout built from the connection settings.

    `HTTP_CONNECTION_TIMEOUT_SECONDS` is the read gap: seconds to wait for the
    next byte, which an LLM generation spends the whole of its thinking time
    inside. Pairing it with a short connect timeout keeps an unreachable host
    failing in seconds instead of waiting out the read value again. A `None`
    read timeout keeps requests' own no-timeout behavior, which a pair cannot
    express for one side of the connection.
    """
    read_timeout = settings.HTTP_CONNECTION_TIMEOUT_SECONDS

    if read_timeout is None:
        return None

    connect_timeout = settings.HTTP_CONNECTION_CONNECT_TIMEOUT_SECONDS

    if connect_timeout is None:
        return read_timeout

    return (connect_timeout, read_timeout)
