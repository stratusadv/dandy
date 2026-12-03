from unittest import TestCase, mock

import requests

from dandy.infrastructure.http.connector import HttpConnector, retry_backoff_seconds
from dandy.infrastructure.http.exceptions import HttpConnectorError
from dandy.infrastructure.http.intel import HttpRequestIntel, HttpResponseIntel
from dandy.shared.cancellation import stop_signal
from dandy.shared.constants import HTTP_RETRY_BACKOFF_MAX_SECONDS
from dandy.shared.exceptions import RunStoppedError
from dandy.shared.settings import settings


def response(status_code: int, reason: str = 'Reason', text: str = 'Body') -> HttpResponseIntel:
    return HttpResponseIntel(status_code=status_code, reason=reason, text=text, json_data={})


class TestHttpConnector(TestCase):
    def setUp(self) -> None:
        backoff_patch = mock.patch.object(settings, 'HTTP_CONNECTION_RETRY_BACKOFF_SECONDS', new=0)
        backoff_patch.start()
        self.addCleanup(backoff_patch.stop)

    def make_request_intel(self) -> HttpRequestIntel:
        return HttpRequestIntel(method='POST', url='https://example.com/v1/test')

    @mock.patch('dandy.infrastructure.http.intel.HttpRequestIntel.to_http_response_intel')
    def test_returns_200_response_on_first_attempt(self, mock_to_response: mock.MagicMock) -> None:
        mock_to_response.return_value = response(200)

        result = HttpConnector.request_to_response(self.make_request_intel())

        self.assertEqual(result.status_code, 200)
        self.assertEqual(mock_to_response.call_count, 1)

    @mock.patch('dandy.infrastructure.http.intel.HttpRequestIntel.to_http_response_intel')
    def test_returns_201_response_on_first_attempt(self, mock_to_response: mock.MagicMock) -> None:
        mock_to_response.return_value = response(201)

        result = HttpConnector.request_to_response(self.make_request_intel())

        self.assertEqual(result.status_code, 201)
        self.assertEqual(mock_to_response.call_count, 1)

    @mock.patch('dandy.infrastructure.http.intel.HttpRequestIntel.to_http_response_intel')
    def test_a_client_error_is_not_retried(self, mock_to_response: mock.MagicMock) -> None:
        mock_to_response.return_value = response(
            400, reason='Bad Request', text='{"error": "arguments must be valid JSON"}'
        )

        with self.assertRaises(HttpConnectorError) as context:
            HttpConnector.request_to_response(self.make_request_intel())

        self.assertEqual(mock_to_response.call_count, 1)
        self.assertIn('rejected', str(context.exception))
        self.assertIn('arguments must be valid JSON', str(context.exception))

    @mock.patch('dandy.infrastructure.http.intel.HttpRequestIntel.to_http_response_intel')
    def test_a_rate_limited_response_is_still_retried(
        self, mock_to_response: mock.MagicMock
    ) -> None:
        mock_to_response.side_effect = [response(429), response(429), response(200)]

        result = HttpConnector.request_to_response(self.make_request_intel())

        self.assertEqual(result.status_code, 200)
        self.assertEqual(mock_to_response.call_count, 3)

    @mock.patch('dandy.infrastructure.http.intel.HttpRequestIntel.to_http_response_intel')
    def test_retries_timeouts_then_succeeds(self, mock_to_response: mock.MagicMock) -> None:
        mock_to_response.side_effect = [
            requests.exceptions.Timeout(),
            requests.exceptions.Timeout(),
            response(200),
        ]

        result = HttpConnector.request_to_response(self.make_request_intel())

        self.assertEqual(result.status_code, 200)
        self.assertEqual(mock_to_response.call_count, 3)

    @mock.patch('dandy.infrastructure.http.intel.HttpRequestIntel.to_http_response_intel')
    def test_retries_connection_errors_then_succeeds(
        self, mock_to_response: mock.MagicMock
    ) -> None:
        mock_to_response.side_effect = [
            requests.exceptions.ConnectionError('Connection reset by peer'),
            requests.exceptions.SSLError('certificate verify failed'),
            response(200),
        ]

        result = HttpConnector.request_to_response(self.make_request_intel())

        self.assertEqual(result.status_code, 200)
        self.assertEqual(mock_to_response.call_count, 3)

    @mock.patch('dandy.infrastructure.http.intel.HttpRequestIntel.to_http_response_intel')
    def test_non_network_request_errors_fail_fast(self, mock_to_response: mock.MagicMock) -> None:
        mock_to_response.side_effect = requests.exceptions.InvalidURL('No host supplied')

        with self.assertRaises(requests.exceptions.InvalidURL):
            HttpConnector.request_to_response(self.make_request_intel())

        self.assertEqual(mock_to_response.call_count, 1)

    @mock.patch('dandy.infrastructure.http.intel.HttpRequestIntel.to_http_response_intel')
    def test_retries_non_2xx_then_succeeds(self, mock_to_response: mock.MagicMock) -> None:
        mock_to_response.side_effect = [response(500), response(503), response(200)]

        result = HttpConnector.request_to_response(self.make_request_intel())

        self.assertEqual(result.status_code, 200)
        self.assertEqual(mock_to_response.call_count, 3)

    @mock.patch('dandy.infrastructure.http.intel.HttpRequestIntel.to_http_response_intel')
    def test_timeout_exhaustion_raises_recoverable_error(
        self, mock_to_response: mock.MagicMock
    ) -> None:
        mock_to_response.side_effect = requests.exceptions.Timeout()

        with self.assertRaises(HttpConnectorError) as context:
            HttpConnector.request_to_response(self.make_request_intel())

        self.assertEqual(mock_to_response.call_count, 5)
        self.assertIn('after 5 attempts', str(context.exception))
        self.assertIn('status code 0', str(context.exception))
        self.assertIn('Timeout', str(context.exception))

    @mock.patch('dandy.infrastructure.http.intel.HttpRequestIntel.to_http_response_intel')
    def test_connection_error_exhaustion_reports_the_last_error(
        self, mock_to_response: mock.MagicMock
    ) -> None:
        mock_to_response.side_effect = requests.exceptions.ConnectionError(
            "('Connection aborted.', ConnectionResetError(104, 'Connection reset by peer'))"
        )

        with self.assertRaises(HttpConnectorError) as context:
            HttpConnector.request_to_response(self.make_request_intel())

        self.assertEqual(mock_to_response.call_count, 5)
        message = str(context.exception)
        self.assertIn('status code 0', message)
        self.assertIn('ConnectionError', message)
        self.assertIn('Connection reset by peer', message)
        self.assertIn('after 5 attempts', message)

    @mock.patch('dandy.infrastructure.http.intel.HttpRequestIntel.to_http_response_intel')
    def test_late_connection_error_keeps_the_last_response_in_the_error(
        self, mock_to_response: mock.MagicMock
    ) -> None:
        mock_to_response.side_effect = [
            response(500, reason='Server Error', text='Bad Day'),
            requests.exceptions.ConnectionError('Connection reset by peer'),
            requests.exceptions.ConnectionError('Connection reset by peer'),
            requests.exceptions.ConnectionError('Connection reset by peer'),
            requests.exceptions.ConnectionError('Connection reset by peer'),
        ]

        with self.assertRaises(HttpConnectorError) as context:
            HttpConnector.request_to_response(self.make_request_intel())

        self.assertEqual(mock_to_response.call_count, 5)
        message = str(context.exception)
        self.assertIn('status code 500', message)
        self.assertIn('"Server Error"', message)
        self.assertIn('"Bad Day"', message)

    @mock.patch('dandy.infrastructure.http.intel.HttpRequestIntel.to_http_response_intel')
    def test_non_2xx_exhaustion_error_includes_response_details(
        self, mock_to_response: mock.MagicMock
    ) -> None:
        mock_to_response.return_value = response(500, reason='Server Error', text='Bad Day')

        with self.assertRaises(HttpConnectorError) as context:
            HttpConnector.request_to_response(self.make_request_intel())

        self.assertEqual(mock_to_response.call_count, 5)
        message = str(context.exception)
        self.assertIn('status code 500', message)
        self.assertIn('"Server Error"', message)
        self.assertIn('"Bad Day"', message)
        self.assertIn('after 5 attempts', message)

    @mock.patch('dandy.infrastructure.http.intel.HttpRequestIntel.to_http_response_intel')
    def test_stops_when_stop_signal_is_set_before_first_attempt(
        self, mock_to_response: mock.MagicMock
    ) -> None:
        stop_signal.set()
        self.addCleanup(stop_signal.clear)

        with self.assertRaises(RunStoppedError):
            HttpConnector.request_to_response(self.make_request_intel())

        self.assertEqual(mock_to_response.call_count, 0)

    @mock.patch('dandy.infrastructure.http.intel.HttpRequestIntel.to_http_response_intel')
    def test_stops_when_stop_signal_is_set_between_attempts(
        self, mock_to_response: mock.MagicMock
    ) -> None:
        def fail_and_set_signal(*args, **kwargs):
            stop_signal.set()
            return response(500)

        mock_to_response.side_effect = fail_and_set_signal
        self.addCleanup(stop_signal.clear)

        with self.assertRaises(RunStoppedError):
            HttpConnector.request_to_response(self.make_request_intel())

        # The first attempt ran and failed; the stop was noticed before the
        # second attempt was issued.
        self.assertEqual(mock_to_response.call_count, 1)

    @mock.patch('dandy.infrastructure.http.intel.HttpRequestIntel.to_http_response_intel')
    def test_retries_a_broken_stream_then_succeeds(self, mock_to_response: mock.MagicMock) -> None:
        mock_to_response.side_effect = [
            requests.exceptions.ChunkedEncodingError('Connection broken: IncompleteRead'),
            response(200),
        ]

        result = HttpConnector.request_to_response(self.make_request_intel())

        self.assertEqual(result.status_code, 200)
        self.assertEqual(mock_to_response.call_count, 2)

    @mock.patch('dandy.infrastructure.http.connector.stop_signal')
    @mock.patch('dandy.infrastructure.http.intel.HttpRequestIntel.to_http_response_intel')
    def test_retry_pauses_double_between_attempts(
        self, mock_to_response: mock.MagicMock, mock_stop_signal: mock.MagicMock
    ) -> None:
        mock_stop_signal.is_set.return_value = False
        mock_stop_signal.wait.return_value = False
        mock_to_response.return_value = response(500)

        with mock.patch.object(settings, 'HTTP_CONNECTION_RETRY_BACKOFF_SECONDS', new=2):
            with self.assertRaises(HttpConnectorError):
                HttpConnector.request_to_response(self.make_request_intel())

        self.assertEqual(
            mock_stop_signal.wait.call_args_list,
            [mock.call(2), mock.call(4), mock.call(8), mock.call(16)],
        )

    @mock.patch('dandy.infrastructure.http.connector.stop_signal')
    @mock.patch('dandy.infrastructure.http.intel.HttpRequestIntel.to_http_response_intel')
    def test_a_stop_during_a_retry_pause_ends_the_request_at_once(
        self, mock_to_response: mock.MagicMock, mock_stop_signal: mock.MagicMock
    ) -> None:
        mock_stop_signal.is_set.return_value = False
        mock_stop_signal.wait.return_value = True
        mock_to_response.return_value = response(500)

        with self.assertRaises(RunStoppedError):
            HttpConnector.request_to_response(self.make_request_intel())

        self.assertEqual(mock_to_response.call_count, 1)


class TestRetryBackoffSeconds(TestCase):
    def test_the_pause_doubles_from_the_configured_base(self) -> None:
        with mock.patch.object(settings, 'HTTP_CONNECTION_RETRY_BACKOFF_SECONDS', new=3):
            schedule = [retry_backoff_seconds(attempt) for attempt in range(4)]

        self.assertEqual(schedule, [3, 6, 12, 24])

    def test_the_pause_stops_growing_at_the_cap(self) -> None:
        with mock.patch.object(settings, 'HTTP_CONNECTION_RETRY_BACKOFF_SECONDS', new=8):
            self.assertEqual(retry_backoff_seconds(3), HTTP_RETRY_BACKOFF_MAX_SECONDS)
            self.assertEqual(retry_backoff_seconds(9), HTTP_RETRY_BACKOFF_MAX_SECONDS)

    def test_a_zero_base_retries_immediately(self) -> None:
        with mock.patch.object(settings, 'HTTP_CONNECTION_RETRY_BACKOFF_SECONDS', new=0):
            self.assertEqual(retry_backoff_seconds(0), 0)
            self.assertEqual(retry_backoff_seconds(4), 0)


class TestHttpResponseIntel(TestCase):
    def make_requests_response(
        self, status_code: int, reason: str, text: str, json_data: dict | None
    ) -> mock.MagicMock:
        fake_response = mock.MagicMock()
        fake_response.status_code = status_code
        fake_response.reason = reason
        fake_response.text = text
        if json_data is None:
            fake_response.json.side_effect = ValueError('Not JSON')
        else:
            fake_response.json.return_value = json_data
        return fake_response

    def test_from_requests_response_parses_json_body(self) -> None:
        result = HttpResponseIntel.from_requests_response(
            self.make_requests_response(200, 'OK', '{"a": 1}', {'a': 1})
        )

        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.reason, 'OK')
        self.assertEqual(result.json_data, {'a': 1})

    def test_from_requests_response_falls_back_to_empty_json(self) -> None:
        result = HttpResponseIntel.from_requests_response(
            self.make_requests_response(200, 'OK', 'not json', None)
        )

        self.assertEqual(result.json_data, {})

    def test_json_str_returns_text(self) -> None:
        response_intel = HttpResponseIntel(status_code=200, text='{"a": 1}')

        self.assertEqual(response_intel.json_str, '{"a": 1}')
