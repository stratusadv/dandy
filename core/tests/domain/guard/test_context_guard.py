from unittest import TestCase

from dandy.domain.guard.context_guard import ContextPressureGuard


class TestContextPressureGuard(TestCase):
    def test_under_the_trigger_does_nothing(self) -> None:
        guard = ContextPressureGuard()

        outcome = guard.on_round_start(1000, 65536)

        self.assertFalse(outcome.compact)
        self.assertIsNone(outcome.failure_message)

    def test_over_the_trigger_requests_compaction(self) -> None:
        guard = ContextPressureGuard()

        outcome = guard.on_round_start(int(65536 * 0.85), 65536)

        self.assertTrue(outcome.compact)
        self.assertIsNone(outcome.failure_message)

    def test_pressure_after_compaction_under_the_window_does_not_refire(self) -> None:
        guard = ContextPressureGuard()
        pressured = int(65536 * 0.85)

        guard.on_round_start(pressured, 65536)
        outcome = guard.on_round_start(pressured, 65536)

        self.assertFalse(outcome.compact)
        self.assertIsNone(outcome.failure_message)

    def test_pressure_still_over_the_window_after_compaction_fails(self) -> None:
        guard = ContextPressureGuard()

        guard.on_round_start(int(65536 * 0.85), 65536)
        outcome = guard.on_round_start(65536 + 100, 65536)

        self.assertFalse(outcome.compact)
        self.assertIn('still exceeds', outcome.failure_message)

    def test_pressure_settling_clears_the_guard(self) -> None:
        guard = ContextPressureGuard()

        guard.on_round_start(int(65536 * 0.85), 65536)
        guard.on_round_start(int(65536 * 0.5), 65536)
        outcome = guard.on_round_start(int(65536 * 0.85), 65536)

        self.assertTrue(outcome.compact)
        self.assertIsNone(outcome.failure_message)

    def test_reset_forgets_the_issued_compaction(self) -> None:
        guard = ContextPressureGuard()
        pressured = int(65536 * 0.85)

        guard.on_round_start(pressured, 65536)
        guard.reset()
        outcome = guard.on_round_start(pressured, 65536)

        self.assertTrue(outcome.compact)
        self.assertIsNone(outcome.failure_message)

    def test_large_context_window_triggers_on_256k_capped_threshold(self) -> None:
        guard = ContextPressureGuard()

        # Under the capped trigger (~299.6k for a 1M window): no compaction yet.
        under = guard.on_round_start(280_000, 1_000_000)
        self.assertFalse(under.compact)
        self.assertIsNone(under.failure_message)

        # Over the capped trigger (well below 80% of 1M = 800k): compacts cleanly.
        over = guard.on_round_start(305_000, 1_000_000)
        self.assertTrue(over.compact)
        self.assertIsNone(over.failure_message)

        # Hard failure still checks against the real 1M provider window.
        still_fits = guard.on_round_start(305_000, 1_000_000)
        self.assertFalse(still_fits.compact)
        self.assertIsNone(still_fits.failure_message)
