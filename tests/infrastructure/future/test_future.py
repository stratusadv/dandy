import threading
from itertools import combinations
from time import perf_counter, sleep
from unittest import TestCase

from dandy.application.bot.bot import Bot
from dandy.domain.intel.intel import BaseIntel
from dandy.infrastructure.future.exceptions import FutureExternalError
from dandy.infrastructure.future.future import AsyncFuture
from tests.application.bot.intelligence.bots import OtherBot, ParrotBot
from tests.consts import live_llm_test


class StoryIntel(BaseIntel):
    text: str


class PirateStoryBot(Bot):
    def process(self, message):
        return self.llm.prompt_to_intel(prompt=message, intel_class=StoryIntel)


TEST_FUTURE_SLEEP_TIME = 0.2
TEST_FUTURE_PROCESS_TIME = TEST_FUTURE_SLEEP_TIME + (TEST_FUTURE_SLEEP_TIME * 0.1)


def square_number(x: int) -> int:
    sleep(TEST_FUTURE_SLEEP_TIME)
    return x * x


class TestFuture(TestCase):
    def setUp(self):
        self.start_time = perf_counter()

    def test_future(self):
        squared_future = AsyncFuture(square_number, 5)
        another_squared_future = AsyncFuture(square_number, 10)

        # Reading `.result` blocks until each future finishes; the two overlap
        # on the pool, so the wall time proves they ran concurrently.
        self.assertEqual(squared_future.result, 25)
        self.assertEqual(another_squared_future.result, 100)

        self.assertTrue(perf_counter() - self.start_time <= TEST_FUTURE_PROCESS_TIME)

    def test_future_timeout(self):
        gate = threading.Event()

        try:
            with self.assertRaises(FutureExternalError):
                slow_future = AsyncFuture(lambda g: (g.wait(5.0), 0)[1], gate)
                slow_future.set_timeout(0.05)
                _ = slow_future.result
        finally:
            gate.set()

    def test_get_result_uses_configured_timeout_without_overwriting_it(self) -> None:
        gate = threading.Event()
        future = AsyncFuture(lambda: (gate.wait(5.0), 'done')[1])
        future.set_timeout(0.05)

        try:
            with self.assertRaises(FutureExternalError):
                future.get_result()
            self.assertEqual(future._result_timeout, 0.05)
        finally:
            gate.set()

    def test_get_result_releases_lock_while_waiting(self) -> None:
        gate = threading.Event()
        future = AsyncFuture(lambda: (gate.wait(5.0), 'ok')[1])

        waiter_result: list[str] = []

        def long_waiter() -> None:
            waiter_result.append(future.get_result(timeout_seconds=5.0))

        thread = threading.Thread(target=long_waiter, daemon=True)
        thread.start()
        sleep(0.05)

        # Lock must not be held by `long_waiter` while it blocks on future.result().
        acquired = future._lock.acquire(blocking=False)
        try:
            self.assertTrue(acquired)
        finally:
            if acquired:
                future._lock.release()
            gate.set()
            thread.join(timeout=2.0)

        self.assertEqual(waiter_result, ['ok'])

    def test_future_releases_underlying_future_after_fetch(self) -> None:
        squared_future = AsyncFuture(lambda x: x * x, 6)

        self.assertEqual(squared_future.result, 36)
        self.assertIsNone(squared_future._future)
        self.assertTrue(squared_future.done())
        self.assertFalse(squared_future.cancelled())
        self.assertFalse(squared_future.cancel())
        self.assertEqual(squared_future.result, 36)

    def test_future_concurrent_status_checks_with_get_result_are_safe(self) -> None:
        errors: list[BaseException] = []

        for _ in range(25):
            gate = threading.Event()
            future = AsyncFuture(lambda g: (g.wait(1.0), 42)[1], gate)
            stop_polling = threading.Event()

            def poller(f: AsyncFuture = future, stop: threading.Event = stop_polling) -> None:
                try:
                    while not stop.is_set():
                        _ = f.done()
                        _ = f.cancelled()
                except BaseException as exc:
                    errors.append(exc)

            worker = threading.Thread(target=poller, daemon=True)
            worker.start()
            gate.set()
            self.assertEqual(future.result, 42)
            stop_polling.set()
            worker.join(timeout=2.0)

        self.assertEqual(errors, [])

    @live_llm_test
    def test_bot_future(self):
        response_future = PirateStoryBot().process_to_future(
            'Write a quick poem about pirates enjoying a day at the beach.'
        )

        self.assertTrue(len(response_future.result.text) > 0)

    @live_llm_test
    def test_bot_race_condition_future(self):
        bot_prompts = [
            (ParrotBot(), 'fedora hats and canes'),
            (OtherBot(), 'I wear a bowler hat and enjoy fighting'),
            (ParrotBot(), 'Ball gowns and Chandeliers'),
            (OtherBot(), 'I wear a soldier helmet and I came back from WW2'),
            (ParrotBot(), 'With a clown wig and balloons ha ha'),
            (OtherBot(), 'Steam top Hat and a Monocle at the end of the world'),
            (ParrotBot(), 'Wet boot on my head and I am missing teeth'),
            (OtherBot(), 'Spiked hair and some army boots'),
            (ParrotBot(), 'I caught fire and now Fireworks are my Hat'),
            (OtherBot(), 'Graduation cap because I am graduating today'),
            (ParrotBot(), 'Using my shirt as a hat and my belt as shoes'),
            (OtherBot(), 'I am the hat now ... the universe wears me'),
        ]

        futures = []

        for bot, prompt in bot_prompts:
            futures.append(bot.process_to_future(prompt))

        results = [future.result for future in futures]

        for result1, result2 in combinations(results, 2):
            self.assertNotEqual(
                result1.sentence,
                result2.sentence,
                f'Sentences should not match: {result1.sentence} == {result2.sentence}',
            )

    def test_future_cancel(self):
        squared_future = AsyncFuture(square_number, 5)
        self.assertNotEqual(squared_future.cancel(), squared_future._future.running())
