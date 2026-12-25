from typing import Any


class Singleton:
    _instance = None

    def __new__(cls, *args, **kwargs) -> Any:
        # Dynamic seam: the instance type is whichever subclass runs this, and
        # subclass constructors differ, so the shared return cannot name one.
        if cls._instance is None:
            cls._instance = super().__new__(cls, *args, **kwargs)
        return cls._instance
