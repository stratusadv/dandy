from typing import Any

from dandy.domain.intel.intel import BaseIntel
from dandy.shared.utils import generate_recorder_event_id

__all__ = ['generate_recorder_event_id', 'json_default']


def json_default(serialized_value: Any) -> str | dict:
    if isinstance(serialized_value, BaseIntel):
        return serialized_value.model_dump()

    try:
        return str(serialized_value)
    except TypeError:
        return '<unserializable value>'
