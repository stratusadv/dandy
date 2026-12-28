from __future__ import annotations

import re

import requests

from dandy.infrastructure.http.exceptions import HttpConnectorError
from dandy.infrastructure.http.intel import HttpRequestIntel, HttpResponseIntel
from dandy.shared.cancellation import check_cancelled, wait_for_cancellation
from dandy.shared.connector.connector import BaseConnector
from dandy.shared.constants import HTTP_RETRY_BACKOFF_MAX_SECONDS
from dandy.shared.exceptions import RUN_STOPPED_MESSAGE, RunStoppedError
from dandy.shared.settings import settings

_ERROR_BODY_CHARACTER_LIMIT = 4000
_URL_QUERY_REDACTION_PATTERN = re.compile(r'(https?://[^\s\'"?]+)\?[^\s\'"]*')


def _redact_url_queries(text: str) -> str:
    return _URL_QUERY_REDACTION_PATTERN.sub(r'\1?<redacted>', text)


RETRIED_REQUEST_ERRORS = (
    requests.exceptions.Timeout,
    requests.exceptions.ConnectionError,
    requests.exceptions.ChunkedEncodingError,
)

# provider-documented (RFC 9110 semantics): the rate-limit/conflict family and
# anything the endpoint itself did can be fixed by repeating the request, and so
# can the placeholder zero (no response arrived). Every other 4xx is the
# endpoint rejecting this request as written.
RETRYABLE_STATUS_CODES = frozenset({0, 408, 409, 425, 429}) | set(range(500, 600))


def is_final_status(status_code: int) -> bool:
    """Whether a status can never be fixed by repeating the identical request."""
    return status_code not in RETRYABLE_STATUS_CODES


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
        retry_count = settings.HTTP_CONNECTION_RETRY_COUNT
        attempt_count = retry_count + 1

        for attempt in range(attempt_count):
            check_cancelled()

            try:
                response_intel = request_intel.to_http_response_intel()

                if response_intel.status_code in (200, 201):
                    return response_intel

            except RETRIED_REQUEST_ERRORS as error:
                last_error = error

            if is_final_status(response_intel.status_code):
                break

            is_last_attempt = attempt == attempt_count - 1

            if is_last_attempt:
                break

            # measured: without the interruptible pause a double-escape sat out
            # the rest of the backoff before the stop ever reached the request.
            if wait_for_cancellation(retry_backoff_seconds(attempt)):
                raise RunStoppedError(RUN_STOPPED_MESSAGE)

        reason = response_intel.reason

        if last_error is not None and response_intel.status_code == 0:
            reason = _redact_url_queries(f'{type(last_error).__name__}: {last_error}')

        body_text = response_intel.text or ''
        if len(body_text) > _ERROR_BODY_CHARACTER_LIMIT:
            body_text = f'{body_text[:_ERROR_BODY_CHARACTER_LIMIT]}... (truncated)'

        detail = (
            f'status code {response_intel.status_code} '
            f'with the following message "{reason}" '
            f'and body text "{body_text}"'
        )

        if is_final_status(response_intel.status_code):
            message = (
                f'HttpConnector request rejected: {detail} '
                '(the endpoint rejected the request itself, so repeating it cannot help)'
            )
        else:
            message = f'HttpConnector request failed: {detail} after {attempt_count} attempts'

        raise HttpConnectorError(message)
