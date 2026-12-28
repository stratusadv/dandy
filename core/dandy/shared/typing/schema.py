"""Turning a JSON Schema (as an MCP server writes one) into typed kwargs."""

import json
import operator
from functools import reduce
from typing import Any, Literal

from pydantic.fields import FieldInfo

from dandy.shared.typing.typed_kwargs import TypedKwargs

_JSON_TYPE_TO_PYTHON_TYPE = {
    'string': str,
    'number': float,
    'integer': int,
    'boolean': bool,
    'object': dict,
    'array': list,
    'null': type(None),
}


_MAX_SCHEMA_DEPTH = 16
_RESERVED_MODEL_FIELD_NAMES: frozenset[str] = frozenset(
    {'__base__', '__cls_kwargs__', '__config__', '__doc__', '__module__', '__validators__'}
)


def get_typed_kwargs_from_json_schema(json_schema: dict | str) -> TypedKwargs:
    """The kwargs a pydantic model needs to validate arguments against a schema.

    Dynamic seam: the schema was written by a third party, so its shapes are
    open-ended; anything unrecognized becomes `Any` and is the server's to
    validate, which keeps an unusual schema from hiding the tool entirely.
    """
    schema = _as_dict(json_schema)
    properties = schema.get('properties')

    if not isinstance(properties, dict):
        return TypedKwargs({})

    required = schema.get('required')
    required_names = set(required) if isinstance(required, list) else set()

    typed_kwargs_dict = {}

    for name, property_schema in properties.items():
        if not isinstance(name, str) or not name or name in _RESERVED_MODEL_FIELD_NAMES:
            continue
        if name.startswith('__') and name.endswith('__'):
            continue

        property_schema = property_schema if isinstance(property_schema, dict) else {}
        annotation = _annotation_from_schema(property_schema, depth=0)
        typed_kwargs_dict[name] = _kwarg_pair(
            annotation, property_schema, name in required_names and 'default' not in property_schema
        )

    return TypedKwargs(typed_kwargs_dict)


def _kwarg_pair(annotation: Any, property_schema: dict, is_required: bool) -> tuple[Any, Any]:
    description = property_schema.get('description')
    default = ... if is_required else property_schema.get('default')

    if default is None:
        annotation = _allow_none(annotation)

    # Dynamic seam: annotation and default are raw schema-derived objects before
    # pydantic parses them, so FieldInfo builds the field the way a signature would.
    field_info = FieldInfo.from_annotated_attribute(annotation, default)

    if isinstance(description, str) and field_info.description is None:
        field_info.description = description

    return field_info.annotation, field_info


def _allow_none(annotation: Any) -> Any:
    """Widen an optional property so an omitted value reads as None.

    A property the model may leave out accepts null, so the caller can tell
    "absent" from "sent as null" and forward only what the model actually said.
    """
    if annotation is Any or annotation is type(None):
        return annotation

    if type(None) in getattr(annotation, '__args__', ()):  # ty:ignore[unresolved-attribute]
        return annotation

    return annotation | None


def _annotation_from_schema(property_schema: dict, *, depth: int = 0) -> Any:
    if depth >= _MAX_SCHEMA_DEPTH:
        return Any

    if 'enum' in property_schema:
        return _enum_annotation(property_schema['enum'])

    schema_type = property_schema.get('type')
    if isinstance(schema_type, list):
        return _union_annotation([_annotation_from_type(item) for item in schema_type])
    if isinstance(schema_type, str):
        return (
            _array_annotation(property_schema, depth=depth + 1)
            if schema_type == 'array'
            else _annotation_from_type(schema_type)
        )

    for keyword in ('anyOf', 'oneOf', 'allOf'):
        arms = property_schema.get(keyword)
        if isinstance(arms, list) and arms:
            return _union_annotation(
                [
                    _annotation_from_schema(arm, depth=depth + 1)
                    for arm in arms
                    if isinstance(arm, dict)
                ]
            )

    return Any


def _annotation_from_type(schema_type: Any) -> Any:
    if isinstance(schema_type, str):
        return _JSON_TYPE_TO_PYTHON_TYPE.get(schema_type.lower(), Any)

    return Any


def _array_annotation(item_schema: dict, *, depth: int = 0) -> Any:
    items = item_schema.get('items')

    if isinstance(items, dict) and depth < _MAX_SCHEMA_DEPTH:
        return list[_annotation_from_schema(items, depth=depth + 1)]

    return list


def _enum_annotation(values: Any) -> Any:
    choices = [value for value in values if isinstance(value, (str, int))] if values else []

    if not choices:
        return Any

    if len(choices) == 1:
        return Literal[choices[0]]

    return reduce(operator.or_, (Literal[value] for value in choices))


def _union_annotation(annotations: list[Any]) -> Any:
    unique = list(dict.fromkeys(annotations)) or [Any]

    if len(unique) == 1:
        return unique[0]

    return reduce(operator.or_, unique)


def _as_dict(json_schema: dict | str) -> dict:
    if isinstance(json_schema, str):
        try:
            json_schema = json.loads(json_schema)
        except json.JSONDecodeError:
            return {}

    return json_schema if isinstance(json_schema, dict) else {}
