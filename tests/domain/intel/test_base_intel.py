from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from pydantic import Field

from dandy.domain.intel.exceptions import IntelUsageError
from dandy.domain.intel.intel import BaseIntel
from dandy.shared.constants import DANDY_LOCAL_DIRECTORY_NAME
from dandy.shared.files import remove_file
from dandy.shared.settings import settings
from tests.domain.intel.intelligence.intel import BagIntel, PersonIntel, ThingIntel


class TestBaseIntel(TestCase):
    def test_base_intel(self):
        class TestingIntel(BaseIntel):
            pass

        intel = TestingIntel()
        self.assertIsInstance(intel, TestingIntel)

    def test_base_intel_include_invalid_field(self):
        with self.assertRaises(IntelUsageError) as context:
            _ = PersonIntel.model_inc_ex_class_copy(include={'height'})

        self.assertIn('height', str(context.exception))
        self.assertNotIn('first_name', str(context.exception))

    def test_base_intel_include_with_required_field(self):
        with self.assertRaises(IntelUsageError):
            _ = PersonIntel.model_inc_ex_class_copy(include={'middle_name'})

    def test_base_intel_exclude_with_required_field(self):
        with self.assertRaises(IntelUsageError):
            _ = PersonIntel.model_inc_ex_class_copy(exclude={'first_name'})

    def test_base_intel_include_and_exclude(self):
        with self.assertRaises(IntelUsageError):
            _ = PersonIntel.model_inc_ex_class_copy(include={'middle_name'}, exclude={'first_name'})

    def test_base_intel_include_json_schema(self):
        PersonCopy = PersonIntel.model_inc_ex_class_copy(include={'first_name', 'last_name'})

        json_schema = PersonCopy.model_json_schema()

        self.assertNotIn('middle_name', json_schema['properties'])

    def test_base_intel_include_deep_json_schema(self):
        PersonCopy = PersonIntel.model_inc_ex_class_copy(
            include={'first_name': True, 'last_name': True, 'bag': {'color': True, 'stylish': True}}
        )

        json_schema = PersonCopy.model_json_schema()

        self.assertNotIn('middle_name', json_schema['properties'])
        self.assertNotIn('things', json_schema['$defs']['BagIntel']['properties'])

    def test_base_intel_include_deeper_json_schema(self):
        PersonCopy = PersonIntel.model_inc_ex_class_copy(
            include={
                'first_name': True,
                'last_name': True,
                'bag': {'color': True, 'stylish': True, 'things': {'name': True}},
            }
        )

        json_schema = PersonCopy.model_json_schema()

        self.assertNotIn('middle_name', json_schema['properties'])
        self.assertNotIn('pockets', json_schema['$defs']['BagIntel']['properties'])
        self.assertNotIn('description', json_schema['$defs']['ThingIntel']['properties'])

    def test_base_intel_exclude_invalid_field(self):
        with self.assertRaises(IntelUsageError) as context:
            _ = PersonIntel.model_inc_ex_class_copy(exclude={'height'})

        self.assertIn('height', str(context.exception))
        self.assertNotIn('first_name', str(context.exception))

    def test_base_intel_exclude_json_schema(self):
        PersonCopy = PersonIntel.model_inc_ex_class_copy(exclude={'middle_name'})

        json_schema = PersonCopy.model_json_schema()

        self.assertNotIn('middle_name', json_schema['properties'])

    def test_base_intel_exclude_deep_json_schema(self):
        PersonCopy = PersonIntel.model_inc_ex_class_copy(
            exclude={'middle_name': True, 'bag': {'things': True}}
        )

        json_schema = PersonCopy.model_json_schema()

        self.assertNotIn('middle_name', json_schema['properties'])
        self.assertNotIn('things', json_schema['$defs']['BagIntel']['properties'])

    def test_base_intel_exclude_deeper_json_schema(self):
        PersonCopy = PersonIntel.model_inc_ex_class_copy(
            exclude={'middle_name': True, 'bag': {'pockets': True, 'things': {'description': True}}}
        )

        json_schema = PersonCopy.model_json_schema()

        self.assertNotIn('middle_name', json_schema['properties'])
        self.assertNotIn('pockets', json_schema['$defs']['BagIntel']['properties'])
        self.assertNotIn('description', json_schema['$defs']['ThingIntel']['properties'])

    def test_base_intel_model_validate_and_copy(self):
        old_bag = BagIntel(color='blue', stylish=True)

        new_bag = old_bag.model_validate_and_copy(
            {'things': [{'name': 'keys'}, {'name': 'wallet'}]}
        )

        if new_bag.things is not None:
            self.assertIsInstance(new_bag.things[0], ThingIntel)
        else:
            self.assertFalse(True)

    def test_base_intel_model_validate_json_and_copy(self):
        old_bag = BagIntel(color='blue', stylish=True)

        new_bag = old_bag.model_validate_json_and_copy(
            '{"things": [{"name": "keys"}, {"name": "wallet"}]}'
        )

        if new_bag.things is not None:
            self.assertIsInstance(new_bag.things[0], ThingIntel)
        else:
            self.assertFalse(True)

    def test_base_intel_model_validate_json_and_copy_rejects_non_object_json(self):
        old_bag = BagIntel(color='blue', stylish=True)

        for payload in ('[1, 2, 3]', '"plain string"', '42', 'null'):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                old_bag.model_validate_json_and_copy(payload)

    def test_base_intel_object_exclude_required_filled_field(self):
        try:
            bag = BagIntel(color='blue', stylish=True)

            _ = bag.model_inc_ex_class_copy(exclude={'stylish'}, intel_object=bag)

            self.assertTrue(True)
        except IntelUsageError:
            self.assertFalse(True)

    def test_base_intel_object_include_required_empty_field(self):
        with self.assertRaises(IntelUsageError):
            bag = BagIntel(color='blue', stylish=True)

            bag.stylish = None

            _ = bag.model_inc_ex_class_copy(include={'color', 'pockets'}, intel_object=bag)

    def test_base_intel_object_file(self):
        try:
            bag_file_path = Path(
                settings.BASE_PATH, DANDY_LOCAL_DIRECTORY_NAME, 'test_intel_files', 'test_bag.json'
            )
            bag = BagIntel(
                color='maroon',
                stylish=False,
                pockets=23,
                things=[ThingIntel(name='keys'), ThingIntel(name='wallet')],
            )
            bag.save_to_file(bag_file_path)

            new_bag = BagIntel.create_from_file(bag_file_path)

            self.assertEqual(new_bag.color, 'maroon')
            self.assertEqual(new_bag.stylish, False)
            self.assertEqual(new_bag.things[1].name, bag.things[1].name)
            self.assertEqual(new_bag.pockets, 23)
            self.assertEqual(new_bag.model_dump(), bag.model_dump())
            self.assertEqual(new_bag.model_dump_json(), bag.model_dump_json())
        finally:
            remove_file(bag_file_path)

    def test_model_inc_ex_class_copy_returns_same_class_when_no_filters(self):
        self.assertIs(PersonIntel.model_inc_ex_class_copy(), PersonIntel)

    def test_model_json_inc_ex_schema_caches_and_isolates_returned_dict(self):
        class CachedSchemaIntel(BaseIntel):
            name: str

        first_schema = CachedSchemaIntel.model_json_inc_ex_schema()
        first_schema['properties']['mutated'] = {'type': 'string'}

        with patch.object(
            CachedSchemaIntel,
            'model_json_schema',
            side_effect=AssertionError('schema should be served from cache'),
        ):
            second_schema = CachedSchemaIntel.model_json_inc_ex_schema()

        self.assertNotIn('mutated', second_schema['properties'])
        self.assertIn('name', second_schema['properties'])

    def test_model_inc_ex_class_copy_skips_excluded_field_annotation_and_default(self):
        factory_calls = 0

        def _make_list() -> list[str]:
            nonlocal factory_calls
            factory_calls += 1
            return []

        class SkipExcludedIntel(BaseIntel):
            keep: str
            drop: list[str] = Field(default_factory=_make_list)

        copied = SkipExcludedIntel.model_inc_ex_class_copy(exclude={'drop'})

        self.assertNotIn('drop', copied.model_fields)
        self.assertEqual(factory_calls, 0)
