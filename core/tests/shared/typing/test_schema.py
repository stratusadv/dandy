"""Reading a full JSON Schema (as an MCP server writes one) as validation kwargs."""

from unittest import TestCase

from pydantic import ValidationError

from dandy.domain.intel.factory import IntelFactory


def intel_for(schema: dict, name: str = 'SchemaIntel') -> type:
    return IntelFactory.json_schema_to_intel_class(schema, name)


class TestJsonSchemaIntel(TestCase):
    def schema(self) -> dict:
        return {
            'type': 'object',
            'properties': {
                'a': {'type': 'integer', 'description': 'the first number'},
                'b': {'type': 'integer', 'default': 0},
                'mode': {'type': 'string', 'enum': ['fast', 'slow']},
                'tags': {'type': 'array', 'items': {'type': 'string'}},
                'opts': {'type': 'object'},
                'either': {'anyOf': [{'type': 'string'}, {'type': 'integer'}]},
                'unknown': {'minLength': 2},
            },
            'required': ['a', 'opts'],
        }

    def test_required_and_optional_properties_follow_the_schema(self) -> None:
        intel_class = intel_for(self.schema())

        self.assertEqual(
            intel_class.model_validate_json('{"a": 1, "opts": {}}').model_dump(),
            {
                'a': 1,
                'b': 0,
                'mode': None,
                'tags': None,
                'opts': {},
                'either': None,
                'unknown': None,
            },
        )

    def test_a_missing_required_property_is_rejected(self) -> None:
        intel_class = intel_for(self.schema())

        with self.assertRaises(ValidationError):
            intel_class.model_validate_json('{"opts": {}}')

    def test_a_value_is_coerced_the_way_the_provider_sends_it(self) -> None:
        validated = intel_for(self.schema()).model_validate_json('{"a": "7", "opts": {}}')

        self.assertEqual(validated.a, 7)

    def test_an_enum_choice_is_enforced_and_a_stranger_rejected(self) -> None:
        intel_class = intel_for(self.schema())

        self.assertEqual(
            intel_class.model_validate_json('{"a": 1, "opts": {}, "mode": "fast"}').mode, 'fast'
        )

        with self.assertRaises(ValidationError):
            intel_class.model_validate_json('{"a": 1, "opts": {}, "mode": "sideways"}')

    def test_the_descriptions_reach_the_generated_schema(self) -> None:
        schema = intel_for(self.schema()).model_json_schema()

        self.assertEqual(schema['properties']['a']['description'], 'the first number')
        self.assertEqual(schema['required'], ['a', 'opts'])

    def test_an_unrecognized_property_accepts_anything(self) -> None:
        validated = intel_for(self.schema()).model_validate_json(
            '{"a": 1, "opts": {}, "unknown": {"deep": [1]}}'
        )

        self.assertEqual(validated.unknown, {'deep': [1]})

    def test_a_union_of_types_accepts_either_arm(self) -> None:
        intel_class = intel_for(self.schema())

        self.assertEqual(
            intel_class.model_validate_json('{"a": 1, "opts": {}, "either": "text"}').either, 'text'
        )
        self.assertEqual(
            intel_class.model_validate_json('{"a": 1, "opts": {}, "either": 3}').either, 3
        )

    def test_a_type_list_reads_as_a_union(self) -> None:
        intel_class = intel_for(
            {'properties': {'v': {'type': ['string', 'null']}}, 'required': ['v']}
        )

        self.assertEqual(intel_class.model_validate_json('{"v": null}').v, None)
        self.assertEqual(intel_class.model_validate_json('{"v": "x"}').v, 'x')

    def test_a_schema_with_no_properties_is_a_no_argument_model(self) -> None:
        for schema in ({}, {'properties': 'nonsense'}, 'not json at all', '{"properties": {}}'):
            with self.subTest(schema=schema):
                self.assertEqual(intel_for(schema).model_validate_json('{}').model_dump(), {})

    def test_a_server_that_names_its_defaults_sends_them(self) -> None:
        intel_class = intel_for({'properties': {'unit': {'type': 'string', 'default': 'celsius'}}})

        self.assertEqual(intel_class.model_validate_json('{}').unit, 'celsius')


if __name__ == '__main__':
    TestCase.main()
