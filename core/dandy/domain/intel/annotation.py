from types import NoneType
from typing import Any, ParamSpec, get_args, get_origin

from dandy.domain.intel.exceptions import IntelUsageError

_ITERABLE_ORIGINS = (list, tuple, set)


class FieldAnnotation:
    def __init__(self, annotation: type | None, field_name: str) -> None:
        self.annotation: object = annotation
        self.field_name: str = field_name

        first_inner = self.first_inner

        if get_origin(first_inner) in _ITERABLE_ORIGINS:
            self.annotation = first_inner

    @property
    def args(self) -> tuple:
        return get_args(self.annotation)

    @property
    def base(self) -> Any:
        # Dynamic seam: the annotation object pydantic reported, any typing form.
        return self.annotation

    @property
    def first_inner(self) -> Any:
        # Dynamic seam: an inner typing argument (type, generic alias, or origin).
        inner = [arg for arg in self.args if arg is not None and arg is not NoneType]

        if len(inner) == 1:
            return inner[0]

        if len(inner) > 1:
            message = (
                f'Failed to get annotation on field "{self.field_name}" '
                f'because a "{self.origin}" had more than one '
                f"non-None type or this field's annotation was beyond "
                'the complexity of 2 annotation origins.'
            )
            raise IntelUsageError(message)

        return self.annotation

    @property
    def first_inner_origin_is_iterable(self) -> bool:
        return get_origin(self.first_inner) in _ITERABLE_ORIGINS

    @property
    def origin(self) -> ParamSpec:
        return get_origin(self.annotation)
