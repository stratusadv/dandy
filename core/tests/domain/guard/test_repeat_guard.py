from unittest import TestCase
from unittest.mock import patch

from dandy.domain.guard.guard import GuardEvent
from dandy.domain.guard.repeat_guard import (
    REPEATED_CALL_STOP_THRESHOLD,
    REPEATED_CALL_WARNING_THRESHOLD,
    RepeatGuard,
    canonical_tool_arguments,
)


def _event(arguments: dict, result_text: str = 'ok') -> GuardEvent:
    return GuardEvent(
        tool_name='read_file',
        arguments=arguments,
        result_text=result_text,
        round_number=1,
        history_token_count=100,
        context_window=65536,
    )


class TestCanonicalToolArguments(TestCase):
    def test_whitespace_and_key_order_drift_share_a_signature(self) -> None:
        self.assertEqual(
            canonical_tool_arguments({'a': 'x  y', 'b': 1}),
            canonical_tool_arguments({'b': 1, 'a': 'x y'}),
        )

    def test_shallow_level_folds_long_strings(self) -> None:
        first = {'content': 'A' * 32 + 'x' * 200 + 'Z' * 32}
        second = {'content': 'A' * 32 + 'y' * 200 + 'Z' * 32}

        self.assertEqual(
            canonical_tool_arguments(first, shallow=True),
            canonical_tool_arguments(second, shallow=True),
        )
        self.assertNotEqual(canonical_tool_arguments(first), canonical_tool_arguments(second))


class TestRepeatGuard(TestCase):
    def test_distinct_arguments_never_accumulate_even_with_identical_results(self) -> None:
        guard = RepeatGuard()

        for index in range(REPEATED_CALL_STOP_THRESHOLD + 5):
            outcome = guard.observe(
                _event({'path': f'src/file_{index}.py'}, result_text='same output')
            )
            self.assertIsNone(outcome.note)
            self.assertIsNone(outcome.failure_message)

    def test_changing_results_reset_the_repeat_count(self) -> None:
        guard = RepeatGuard()

        for index in range(REPEATED_CALL_STOP_THRESHOLD + 5):
            outcome = guard.observe(
                _event(
                    {'command': 'wc -c AGENTS.md'}, result_text=f'{35000 - index * 20} AGENTS.md'
                )
            )
            self.assertIsNone(outcome.note)
            self.assertIsNone(outcome.failure_message)

        # Once the output stops changing, identical calls accumulate again and warn/stop.
        for _ in range(REPEATED_CALL_WARNING_THRESHOLD - 2):
            self.assertIsNone(
                guard.observe(
                    _event({'command': 'wc -c AGENTS.md'}, result_text='31000 AGENTS.md')
                ).note
            )

        # Previous loop ended on a different value, so one sighting starts the new streak,
        # then warning_threshold - 1 more sightings with the same output trigger the warning.
        guard.observe(_event({'command': 'wc -c AGENTS.md'}, result_text='31000 AGENTS.md'))
        outcome = guard.observe(
            _event({'command': 'wc -c AGENTS.md'}, result_text='31000 AGENTS.md')
        )
        self.assertIn('[Note:', outcome.note or '')

    def test_identical_call_gets_a_steering_note_at_the_warning_threshold(self) -> None:
        guard = RepeatGuard()
        arguments = {'path': 'src/foo.py'}

        for _ in range(REPEATED_CALL_WARNING_THRESHOLD - 1):
            self.assertIsNone(guard.observe(_event(arguments)).note)

        outcome = guard.observe(_event(arguments))

        self.assertIn('[Note:', outcome.note)
        self.assertIn(f'{REPEATED_CALL_WARNING_THRESHOLD} times', outcome.note)

    def test_persistently_repeated_call_fails_fast(self) -> None:
        guard = RepeatGuard()
        arguments = {'path': 'src/foo.py'}

        for _ in range(REPEATED_CALL_STOP_THRESHOLD - 1):
            self.assertIsNone(guard.observe(_event(arguments)).failure_message)

        outcome = guard.observe(_event(arguments))

        self.assertIn('repeated the identical tool call', outcome.failure_message)
        self.assertIn(f'{REPEATED_CALL_STOP_THRESHOLD} times', outcome.failure_message)

    def test_whitespace_drift_still_accumulates(self) -> None:
        guard = RepeatGuard()

        for whitespace in ['x  y', 'x y', 'x\ty', 'x\ny']:
            outcome = guard.observe(_event({'a': whitespace}))

        self.assertIn('[Note:', outcome.note)

    def test_custom_thresholds(self) -> None:
        guard = RepeatGuard(warning_threshold=2, stop_threshold=4)
        arguments = {'path': 'src/foo.py'}

        self.assertIsNone(guard.observe(_event(arguments)).note)
        self.assertIn('[Note:', guard.observe(_event(arguments)).note)
        self.assertIsNone(guard.observe(_event(arguments)).failure_message)
        outcome = guard.observe(_event(arguments))
        self.assertIn('repeated the identical tool call', outcome.failure_message)

    def test_turn_start_halves_the_counts(self) -> None:
        guard = RepeatGuard(warning_threshold=4, stop_threshold=100)
        event = _event({'path': 'src/a.py'})
        guard.observe(event)
        guard.observe(event)
        guard.observe(event)

        guard.on_turn_start(2, None, 100, 65536)

        self.assertEqual(len(guard._full_counts), 1)
        self.assertEqual(guard._full_counts[RepeatGuard._full_signature(event)], 1)
        guard.on_turn_start(2, None, 100, 65536)
        self.assertEqual(guard._full_counts[RepeatGuard._full_signature(event)], 1)
        guard.on_turn_start(3, None, 100, 65536)
        self.assertEqual(len(guard._full_counts), 0)

    def test_first_turn_does_not_decay(self) -> None:
        guard = RepeatGuard(warning_threshold=4, stop_threshold=100)
        event = _event({'path': 'src/a.py'})
        guard.observe(event)
        guard.observe(event)

        guard.on_turn_start(1, None, 100, 65536)

        self.assertEqual(guard._full_counts[RepeatGuard._full_signature(event)], 2)

    def test_turn_decay_can_be_disabled(self) -> None:
        guard = RepeatGuard(warning_threshold=4, stop_threshold=100, turn_decay=False)
        event = _event({'path': 'src/a.py'})
        guard.observe(event)
        guard.observe(event)

        guard.on_turn_start(2, None, 100, 65536)

        self.assertEqual(guard._full_counts[RepeatGuard._full_signature(event)], 2)

    def test_reset_clears_the_call_counts(self) -> None:
        guard = RepeatGuard(warning_threshold=2, stop_threshold=4)
        arguments = {'path': 'src/foo.py'}

        guard.observe(_event(arguments))
        guard.observe(_event(arguments))
        guard.reset()

        self.assertIsNone(guard.observe(_event(arguments)).note)

    def test_observe_computes_signature_once_on_warning(self) -> None:
        guard = RepeatGuard(warning_threshold=2, stop_threshold=4)
        event = _event({'path': 'src/foo.py'})

        guard.observe(event)

        with patch.object(
            RepeatGuard, '_full_signature', wraps=RepeatGuard._full_signature
        ) as spy_signature:
            outcome = guard.observe(event)

        self.assertIn('[Note:', outcome.note)
        self.assertEqual(spy_signature.call_count, 1)

    def test_full_counts_table_is_bounded(self) -> None:
        guard = RepeatGuard()

        with patch('dandy.domain.guard.guard.MAX_TRACKED_SIGNATURES', 3):
            for index in range(5):
                guard.observe(_event({'path': f'src/file_{index}.py'}))

        self.assertEqual(len(guard._full_counts), 3)

    def test_hot_signature_survives_eviction(self) -> None:
        guard = RepeatGuard(warning_threshold=3, stop_threshold=100)

        with patch('dandy.domain.guard.guard.MAX_TRACKED_SIGNATURES', 3):
            hot = _event({'path': 'src/hot.py'})
            guard.observe(hot)
            guard.observe(_event({'path': 'src/cold_0.py'}))
            guard.observe(_event({'path': 'src/cold_1.py'}))
            guard.observe(hot)
            guard.observe(_event({'path': 'src/cold_2.py'}))
            outcome = guard.observe(hot)

        self.assertIn('3 times in this conversation', outcome.note or '')
        hot_signature = RepeatGuard._full_signature(hot)
        self.assertEqual(guard._full_counts[hot_signature], 3)
        self.assertNotIn('cold', str(guard._full_counts))
