import time
import uuid
from pathlib import Path
from time import sleep
from typing import Callable
from unittest import TestCase, mock

from dandy.infrastructure.cache.cache import BaseCache
from dandy.infrastructure.cache.key import generate_cache_key
from dandy.infrastructure.cache.memory.cache import MemoryCache
from dandy.infrastructure.cache.memory.decorators import cache_to_memory
from dandy.infrastructure.cache.sqlite.cache import SqliteCache
from dandy.infrastructure.cache.sqlite.connection import SqliteConnection
from dandy.infrastructure.cache.sqlite.decorators import cache_to_sqlite
from dandy.infrastructure.recorder.recorder import Recorder
from dandy.shared.constants import DANDY_LOCAL_DIRECTORY_NAME, SQLITE_CACHE_DB_NAME
from dandy.shared.settings import settings
from tests.infrastructure.cache.intelligence.caches import CACHE_LIMIT, memory_cache, sql_lite_cache
from tests.infrastructure.cache.intelligence.intel import CandyNotIntel, ClownIntel, WigIntel


class TestCache(TestCase):
    @classmethod
    def tearDownClass(cls):
        sql_lite_cache.clear()
        sql_lite_cache.destroy_all()
        memory_cache.destroy_all()

    def test_sqlite_cache_written_to_dandy_directory(self):
        sql_lite_cache.clear()
        sql_lite_cache.set('test_key', 'test_value')

        db_path = Path(settings.CACHE_SQLITE_DATABASE_PATH, SQLITE_CACHE_DB_NAME)
        self.assertEqual(db_path, SqliteConnection(SQLITE_CACHE_DB_NAME).db_path)
        self.assertTrue(db_path.is_file())
        self.assertIn(DANDY_LOCAL_DIRECTORY_NAME, db_path.parent.parts)
        self.assertTrue(db_path.parent.is_dir())

        sql_lite_cache.clear()
        sql_lite_cache.destroy_all()

    def run_test_cache(self, cache: BaseCache, cache_decorator: Callable):
        cache.clear()

        @cache_decorator(limit=CACHE_LIMIT)
        def create_clown(name: str, juggles: bool, wig_color: str) -> ClownIntel:
            sleep(0.02)

            return ClownIntel(name=name, juggles=juggles, wig=WigIntel(color=wig_color))

        start = time.perf_counter()

        clown = create_clown(name='Happy Fred', juggles=True, wig_color='red')

        self.assertGreater(time.perf_counter() - start, 0.01)

        cached_start = time.perf_counter()

        _ = create_clown(name='Happy Fred', juggles=True, wig_color='red')
        cached_clown = create_clown(name='Happy Fred', juggles=True, wig_color='red')
        _ = create_clown(name='Happy Fred', juggles=True, wig_color='red')

        self.assertLess(time.perf_counter() - cached_start, 0.1)

        self.assertEqual(clown, cached_clown)

    def test_memory_cache(self):
        self.run_test_cache(memory_cache, cache_to_memory)

    def test_sqlite_cache(self):
        self.run_test_cache(sql_lite_cache, cache_to_sqlite)

    def run_text_cache_limit(self, cache: BaseCache, cache_decorator: Callable):
        cache.clear()

        limit = 20

        @cache_decorator(limit=limit)
        def create_clown(name: str, juggles: bool, wig_color: str) -> ClownIntel:
            return ClownIntel(name=name, juggles=juggles, wig=WigIntel(color=wig_color))

        for _ in range(limit * 2):
            create_clown(name=str(uuid.uuid4()), juggles=True, wig_color=str(uuid.uuid4()))

        self.assertLess(len(cache), limit * 2)

    def test_memory_cache_limit(self):
        self.run_text_cache_limit(memory_cache, cache_to_memory)

    def test_sqlite_cache_limit(self):
        self.run_text_cache_limit(sql_lite_cache, cache_to_sqlite)

    def run_complex_object_cache(self, cache: BaseCache, cache_decorator: Callable):
        cache.clear()

        limit = 30

        @cache_decorator(limit=limit * 3)
        def create_candy(candy: CandyNotIntel) -> CandyNotIntel:
            return CandyNotIntel(sweetness=candy.sweetness)

        for _ in range(3):
            for i in range(limit):
                _ = create_candy(CandyNotIntel(sweetness=i))

        self.assertEqual(limit, len(cache))

    def test_memory_complex_object_cache(self):
        self.run_complex_object_cache(memory_cache, cache_to_memory)

    def test_sqlite_complex_object_cache(self):
        self.run_complex_object_cache(sql_lite_cache, cache_to_sqlite)

    def test_cache_hit_does_not_record_when_recorder_inactive(self) -> None:
        Recorder.capture_flight_events = False
        Recorder.delete_all_recordings()
        Recorder.flight_events.clear()
        memory_cache.clear('no_record_probe')

        @cache_to_memory(cache_name='no_record_probe', limit=10)
        def compute(x: int) -> int:
            return x * 2

        self.assertEqual(compute(3), 6)
        with mock.patch.object(Recorder, 'add_event') as add_event:
            self.assertEqual(compute(3), 6)

        add_event.assert_not_called()

    def test_sqlite_cache_small_limit_evicts_properly(self) -> None:
        small_cache = SqliteCache(cache_name='small_limit_test', limit=5)
        small_cache.clear('small_limit_test')

        for i in range(15):
            small_cache.set(f'key-{i}', i)

        self.assertLessEqual(len(small_cache), 5)

    def test_sqlite_cache_isolates_same_key_across_cache_names(self) -> None:
        cache_a = SqliteCache(cache_name='namespace_a', limit=10)
        cache_b = SqliteCache(cache_name='namespace_b', limit=10)
        cache_a.clear('namespace_a')
        cache_b.clear('namespace_b')

        cache_a.set('shared_key', 'value_from_a')
        cache_b.set('shared_key', 'value_from_b')

        self.assertEqual(cache_a.get('shared_key'), 'value_from_a')
        self.assertEqual(cache_b.get('shared_key'), 'value_from_b')

        cache_a.clear('namespace_a')
        self.assertIsNone(cache_a.get('shared_key'))
        self.assertEqual(cache_b.get('shared_key'), 'value_from_b')
        cache_b.clear('namespace_b')

    def test_cache_to_sqlite_decorator_is_lazy_at_decoration_time(self) -> None:
        with mock.patch(
            'dandy.infrastructure.cache.sqlite.decorators.SqliteCache',
            side_effect=AssertionError('must not initialize sqlite at decoration time'),
        ):

            @cache_to_sqlite(cache_name='lazy_init_test', limit=10)
            def double(value: int) -> int:
                return value * 2

        calls = 0

        @cache_to_sqlite(cache_name='lazy_init_real_test', limit=10)
        def triple(value: int) -> int:
            nonlocal calls
            calls += 1
            return value * 3

        SqliteCache(cache_name='lazy_init_real_test', limit=10).clear('lazy_init_real_test')
        self.assertEqual(double(4), 8)
        self.assertEqual(triple(5), 15)
        self.assertEqual(triple(5), 15)
        self.assertEqual(calls, 1)
        SqliteCache(cache_name='lazy_init_test', limit=10).clear('lazy_init_test')
        SqliteCache(cache_name='lazy_init_real_test', limit=10).clear('lazy_init_real_test')

    def test_generate_cache_key_resists_null_byte_delimiter_collision(self) -> None:
        def target(*_args, **_kwargs) -> None:
            return None

        self.assertNotEqual(
            generate_cache_key(target, 'a\x00b', 'c'), generate_cache_key(target, 'a', 'b\x00c')
        )
        self.assertNotEqual(
            generate_cache_key(target, 'a', key='1'), generate_cache_key(target, 'a\x00key=1')
        )

    def test_memory_cache_lru_and_while_eviction(self) -> None:
        cache = MemoryCache(cache_name='lru_test', limit=3)
        cache.clear('lru_test')

        cache.set('a', 1)
        cache.set('b', 2)
        cache.set('c', 3)
        # Access 'a' so 'b' becomes least-recently used.
        self.assertEqual(cache.get('a'), 1)
        cache.set('d', 4)

        self.assertEqual(cache.get('a'), 1)
        self.assertIsNone(cache.get('b'))
        self.assertEqual(len(cache), 3)

        # Lowering limit evicts all excess entries in one clean() call.
        smaller = MemoryCache(cache_name='lru_test', limit=1)
        smaller.clean()
        self.assertEqual(len(smaller), 1)
