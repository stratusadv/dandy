from __future__ import annotations

import requests

from dandy.shared.cancellation import stop_signal
from dandy.shared.exceptions import RUN_STOPPED_MESSAGE, RunStoppedError
from dandy.shared.constants import HTTP_RETRY_BACKOFF_MAX_SECONDS
from dandy.shared.settings import settings
from dandy.shared.connector.connector import BaseConnector
from dandy.infrastructure.http.exceptions import HttpConnectorError
from dandy.infrastructure.http.intel import HttpRequestIntel, HttpResponseIntel

RETRIED_REQUEST_ERRORS = (
    requests.exceptions.Timeout,
    requests.exceptions.ConnectionError,
    requests.exceptions.ChunkedEncodingError,
)


def retry_backoff_seconds(attempt: int) -> float:
    """Seconds to pause before the attempt after this one, doubling from the base.

    The base is `HTTP_CONNECTION_RETRY_BACKOFF_SECONDS` (`0` retries immediately),
    and the pause is capped so a slow endpoint cannot stretch a single request out
    over hours. The attempt counter is zero based, so the first pause is the base.
    """
    base_seconds = settings.HTTP_CONNECTION_RETRY_BACKOFF_SECONDS

    if base_seconds <= 0:
        return 0

    return min(base_seconds * (2**attempt), HTTP_RETRY_BACKOFF_MAX_SECONDS)


class HttpConnector(BaseConnector):
    @staticmethod
    def request_to_response(request_intel: HttpRequestIntel) -> HttpResponseIntel:
        response_intel: HttpResponseIntel = HttpResponseIntel(
            status_code=0, reason='Unknown Reasons or Connection Timeouts', text='', json_data={}
        )
        last_error: requests.exceptions.RequestException | None = None
        attempt_count = settings.HTTP_CONNECTION_RETRY_COUNT + 1

        for attempt in range(attempt_count):
            if stop_signal.is_set():
                raise RunStoppedError(RUN_STOPPED_MESSAGE)

            try:
                response_intel = request_intel.to_http_response_intel()

                if response_intel.status_code in (200, 201):
                    return response_intel

            except RETRIED_REQUEST_ERRORS as error:
                last_error = error

            is_last_attempt = attempt == attempt_count - 1

            if is_last_attempt:
                break

            # The pause wakes on a stop request, so a double-escape ends a retry
            # wait immediately instead of sitting out the rest of the backoff.
            if stop_signal.wait(retry_backoff_seconds(attempt)):
                raise RunStoppedError(RUN_STOPPED_MESSAGE)

        reason = response_intel.reason

        if last_error is not None and response_intel.status_code == 0:
            reason = f'{type(last_error).__name__}: {last_error}'

        message = (
            f'HttpConnector request failed with status code {response_intel.status_code} '
            f'and the following message "{reason}" '
            f'and body text "{response_intel.text}" '
            f'after {settings.HTTP_CONNECTION_RETRY_COUNT} attempts'
        )
        raise HttpConnectorError(message)
