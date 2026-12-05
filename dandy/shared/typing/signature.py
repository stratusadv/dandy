import inspect
import json
from typing import Annotated, Any, Callable, get_args, get_origin

from pydantic.fields import FieldInfo

from dandy.shared.typing.constants import STRING_TO_TYPE_MAP
from dandy.shared.typing.exceptions import TypingUsageError
from dandy.shared.typing.typed_kwargs import TypedKwargs


def _annotated_string_description(annotation: Any) -> str | None:
    # Dynamic seam: an annotation is any object inspect reports, before typing reads it.
    if get_origin(annotation) is not Annotated:
        return None

    return next((item for item in get_args(annotation)[1:] if isinstance(item, str)), None)


def _typed_kwarg_pair(annotation: Any, default: Any) -> tuple[Any, Any]:
    # Dynamic seam: annotation and default are raw signature objects (types,
    # FieldInfo, Ellipsis, or arbitrary default values) before pydantic parses them.
    description = _annotated_string_description(annotation)

    if description is None:
        return annotation, default

    # Pydantic ignores bare strings inside Annotated, so a string description is lifted
    # into a FieldInfo; FieldInfo metadata (constraints, an explicit Field description)
    # rides along, and an explicit Field(description=...) keeps priority over the string.
    field_info = FieldInfo.from_annotated_attribute(annotation, default)

    if field_info.description is None:
        field_info.description = description

    return field_info.annotation, field_info


def get_typed_kwargs_from_callable_signature(
    callable_: Callable, return_defaulted: bool = True
) -> TypedKwargs:
    signature = inspect.signature(callable_)

    typed_kwargs_dict = {}

    for name, param in signature.parameters.items():
        if param.annotation is inspect._empty:
            message = f'Parameter {name} of {callable_.__qualname__} has no typed annotation'
            raise TypingUsageError(message)

        if param.default is inspect._empty:
            typed_kwargs_dict[name] = _typed_kwarg_pair(param.annotation, ...)

        elif return_defaulted and param.default is not inspect._empty:
            typed_kwargs_dict[name] = _typed_kwarg_pair(param.annotation, param.default)

    return TypedKwargs(typed_kwargs_dict)


def get_typed_kwargs_from_simple_json_schema(simple_json_schema: dict | str) -> TypedKwargs:

    if isinstance(simple_json_schema, str):
        simple_json_schema = json.loads(simple_json_schema)

    typed_kwargs_dict = {}

    try:
        for name, type_ in simple_json_schema.items():
            if isinstance(type_, str):
                typed_kwargs_dict[name] = STRING_TO_TYPE_MAP[type_.lower()]

            if isinstance(type_, dict):
                for type_1, type_2 in type_.items():
                    typed_kwargs_dict[name] = dict[
                        string_to_type_or_error(type_1), string_to_type_or_error(type_2)
                    ]
                    break

            if isinstance(type_, list):
                if len(type_) > 0:
                    typed_kwargs_dict[name] = list[string_to_type_or_error(type_[0])]
                else:
                    typed_kwargs_dict[name] = list

    except KeyError as error:
        message = f'Type {simple_json_schema} is not recognized'
        raise TypingUsageError(message) from error

    return TypedKwargs(typed_kwargs_dict)


def string_to_type_or_error(string: str) -> type:
    if string.lower() in STRING_TO_TYPE_MAP:
        return STRING_TO_TYPE_MAP[string.lower()]

    message = f'Type {string} is not recognized'
    raise TypingUsageError(message)
