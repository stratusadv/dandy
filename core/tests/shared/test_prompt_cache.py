from pathlib import Path
from unittest import TestCase

from dandy.shared.prompt_cache import prompt_cache_key


class TestPromptCacheKey(TestCase):
    def test_the_same_project_always_yields_the_same_key(self) -> None:
        self.assertEqual(
            prompt_cache_key('/home/dev/project'), prompt_cache_key('/home/dev/project')
        )

    def test_a_trailing_separator_does_not_change_the_key(self) -> None:
        self.assertEqual(
            prompt_cache_key('/home/dev/project'), prompt_cache_key('/home/dev/project/')
        )

    def test_a_different_project_yields_a_different_key(self) -> None:
        self.assertNotEqual(
            prompt_cache_key('/home/dev/project'), prompt_cache_key('/home/dev/other')
        )

    def test_a_different_config_yields_a_different_key(self) -> None:
        self.assertNotEqual(
            prompt_cache_key('/home/dev/project', 'DEFAULT'),
            prompt_cache_key('/home/dev/project', 'THINKING'),
        )

    def test_the_key_never_shares_the_path_it_came_from(self) -> None:
        key = prompt_cache_key(Path.home() / 'secretpath' / 'project')

        self.assertNotIn('secretpath', key)
        self.assertNotIn(str(Path.home()), key)

    def test_the_key_stays_within_a_provider_friendly_shape(self) -> None:
        key = prompt_cache_key('/some/very/long/path/with/many/segments/project')

        self.assertTrue(key.startswith('dandy-'))
        self.assertLessEqual(len(key), 64)
        self.assertTrue(key.replace('-', '').isalnum())
