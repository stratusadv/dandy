from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Generic, TypeVar

from dandy.shared.utils import generate_recorder_event_id

T_co = TypeVar('T_co', bound=Any, covariant=True)


class BaseService(ABC, Generic[T_co]):
    def __init__(self, owner: T_co) -> None:
        self.recorder_event_id: str = generate_recorder_event_id()
        self.owner: T_co = owner

        self.__post_init__()

    def __post_init__(self) -> None:
        pass

    @property
    def owner_class(self) -> type[T_co]:
        return self.owner.__class__

    @abstractmethod
    def reset(self) -> None:
        raise NotImplementedError
