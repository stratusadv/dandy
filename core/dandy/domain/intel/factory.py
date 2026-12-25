from typing import Any, Callable

from pydantic.main import IncEx, create_model

from dandy.shared.typing.schema import get_typed_kwargs_from_json_schema
from dandy.shared.typing.signature import (
    get_typed_kwargs_from_callable_signature,
    get_typed_kwargs_from_simple_json_schema,
)
from dandy.shared.typing.typed_kwargs import TypedKwargs
from dandy.domain.intel.exceptions import IntelUsageError
from dandy.domain.intel.intel import BaseIntel


class IntelFactory:
    @staticmethod
    def _run_for_intel_class_or_object(
        intel: BaseIntel | type[BaseIntel], class_func: Callable, object_func: Callable, **kwargs
    ) -> Any:
        if isinstance(intel, BaseIntel):
            return object_func(**kwargs)

        if issubclass(intel, BaseIntel):
            return class_func(**kwargs)

        message = f'{intel} is not subclass of BaseIntel or an instance of BaseIntel'
        raise IntelUsageError(message)

    @classmethod
    def intel_to_json_inc_ex_schema(
        cls,
        intel: BaseIntel | type[BaseIntel],
        include: IncEx | None = None,
        exclude: IncEx | None = None,
    ) -> dict:
        inc_ex_kwargs = {'include': include, 'exclude': exclude}

        json_schema = cls._run_for_intel_class_or_object(
            intel=intel,
            class_func=intel.model_json_inc_ex_schema,
            object_func=intel.model_object_json_inc_ex_schema,
            **inc_ex_kwargs,
        )

        cls._validate_json_schema_or_error(json_schema)

        return json_schema

    @classmethod
    def json_str_to_intel_object(
        cls, json_str: str, intel: BaseIntel | type[BaseIntel]
    ) -> BaseIntel:
        return cls._run_for_intel_class_or_object(
            intel=intel,
            class_func=intel.model_validate_json,
            object_func=intel.model_validate_json_and_copy,
            json_data=json_str,
        )

    @classmethod
    def _validate_json_schema_or_error(cls, json_schema: dict) -> None:
        required_attributes = ('allOf', 'anyOf', 'not', 'oneOf', 'type', '$ref')

        for property_ in json_schema['properties']:
            for required_attribute in required_attributes:
                if required_attribute in json_schema['properties'][property_]:
                    break

            else:
                message = (
                    f'JSON Schema property "{property_}" did not have one of {required_attributes}.'
                )
                raise IntelUsageError(message) from None

    @classmethod
    def callable_signature_to_intel_class(cls, callable_: Callable) -> type[BaseIntel]:

        typed_kwargs = get_typed_kwargs_from_callable_signature(callable_)

        return cls.typed_kwargs_to_intel_class(f'{callable_.__name__}Intel', typed_kwargs)

    @classmethod
    def simple_json_schema_to_intel_class(
        cls, simple_json_schema: dict | str, class_name: str = 'SimpleJsonSchemaIntel'
    ) -> type[BaseIntel]:
        typed_kwargs = get_typed_kwargs_from_simple_json_schema(simple_json_schema)

        return cls.typed_kwargs_to_intel_class(class_name, typed_kwargs)

    @classmethod
    def json_schema_to_intel_class(
        cls, json_schema: dict | str, class_name: str = 'JsonSchemaIntel'
    ) -> type[BaseIntel]:
        """A validator for a full JSON Schema (properties, required, defaults).

        Where `simple_json_schema_to_intel_class` reads a `{'name': 'str'}`
        shorthand, this reads the schema a tool provider publishes, so arguments
        for an externally described tool validate before they are forwarded.
        """
        typed_kwargs = get_typed_kwargs_from_json_schema(json_schema)

        return cls.typed_kwargs_to_intel_class(class_name, typed_kwargs)

    @staticmethod
    def typed_kwargs_to_intel_class(
        intel_class_name: str, typed_kwargs: TypedKwargs
    ) -> type[BaseIntel]:
        return create_model(intel_class_name, __base__=BaseIntel, **typed_kwargs)
