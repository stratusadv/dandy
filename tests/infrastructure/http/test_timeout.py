from unittest import TestCase, mock

from dandy.infrastructure.http.timeout import get_connection_timeout
from dandy.shared.settings import settings


class TestGetConnectionTimeout(TestCase):
    def test_pairs_the_connect_and_read_timeouts(self) -> None:
        with (
            mock.patch.object(settings, 'HTTP_CONNECTION_CONNECT_TIMEOUT_SECONDS', new=10),
            mock.patch.object(settings, 'HTTP_CONNECTION_TIMEOUT_SECONDS', new=300),
        ):
            self.assertEqual(get_connection_timeout(), (10, 300))

    def test_a_missing_read_timeout_disables_the_timeout_entirely(self) -> None:
        with (
            mock.patch.object(settings, 'HTTP_CONNECTION_CONNECT_TIMEOUT_SECONDS', new=10),
            mock.patch.object(settings, 'HTTP_CONNECTION_TIMEOUT_SECONDS', new=None),
        ):
            self.assertIsNone(get_connection_timeout())

    def test_a_missing_connect_timeout_sends_the_read_timeout_alone(self) -> None:
        with (
            mock.patch.object(settings, 'HTTP_CONNECTION_CONNECT_TIMEOUT_SECONDS', new=None),
            mock.patch.object(settings, 'HTTP_CONNECTION_TIMEOUT_SECONDS', new=45),
        ):
            self.assertEqual(get_connection_timeout(), 45)

    def test_the_shipped_defaults_pair_a_short_connect_with_a_long_read(self) -> None:
        connect_timeout, read_timeout = get_connection_timeout()

        self.assertLess(connect_timeout, read_timeout)
        self.assertGreaterEqual(read_timeout, 300)
