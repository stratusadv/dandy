from unittest import TestCase
from unittest.mock import patch

from dandy.domain.intel.intel import BaseListIntel
from tests.domain.intel.intelligence.intel import ThingIntel, ThingsIntel


class TestBaseIntel(TestCase):
    def test_base_list_intel(self):
        class TestingListIntel(BaseListIntel):
            items: list[ThingIntel]

        list_intel = TestingListIntel(items=[ThingIntel(name='keys'), ThingIntel(name='wallet')])

        self.assertIsInstance(list_intel, TestingListIntel)

    def test_base_list_intel_len(self):
        things_intel = ThingsIntel(
            items=[ThingIntel(name='keys'), ThingIntel(name='wallet'), ThingIntel(name='phone')]
        )

        things_intel.append(ThingIntel(name='hat'))

        self.assertEqual(len(things_intel), 4)

    def test_base_list_intel_caches_list_field_name_per_subclass(self):
        class CachedListIntel(BaseListIntel):
            entries: list[str]

        first = CachedListIntel(entries=['a'])
        self.assertEqual(len(first), 1)

        with patch(
            'dandy.domain.intel.intel.get_origin',
            side_effect=AssertionError('list field lookup should be cached'),
        ):
            second = CachedListIntel(entries=['b', 'c'])

        self.assertEqual(len(second), 2)
        self.assertEqual(second[1], 'c')
