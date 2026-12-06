from typing import Any

from dandy.application.llm.mixin import LlmServiceMixin
from dandy.domain.intel.mixin import IntelServiceMixin
from dandy.domain.prompt.prompt import Prompt
from dandy.infrastructure.file.mixin import FileServiceMixin
from dandy.infrastructure.future.future import AsyncFuture
from dandy.infrastructure.future.process import process_to_future
from dandy.infrastructure.http.mixin import HttpServiceMixin
from dandy.infrastructure.recorder.bot_events import record_process_method


class Bot(FileServiceMixin, LlmServiceMixin, HttpServiceMixin, IntelServiceMixin):
    def __init__(
        self, llm_config: str | None = None, llm_temperature: float | None = None, **kwargs
    ) -> None:
        super().__init__(llm_config=llm_config, llm_temperature=llm_temperature, **kwargs)

        self.recorder_event_id: str = ''
        self._recorder_called: bool | None = None

        for key, value in kwargs.items():
            setattr(self, key, value)

        self.__post_init__()

    def __init_subclass__(cls) -> None:
        super().__init_subclass__()

        process_method = getattr(cls, 'process', None)
        if (
            callable(process_method)
            and not getattr(process_method, '_wrapped', False)
            and not getattr(process_method, '__isabstractmethod__', False)
        ):
            cls.process = record_process_method(process_method)

    def __post_init__(self) -> None:
        pass

    @record_process_method
    def process(self, *args, **kwargs) -> Any:
        if len(args) >= 1 and isinstance(args[0], Prompt | str):
            kwargs['prompt'] = args[0]

        if 'prompt' in kwargs:
            return self.llm.prompt_to_intel(**kwargs)

        message = '`Bot.process` requires `prompt` as an argument.'
        raise ValueError(message)

    def process_to_future(self, *args, **kwargs) -> AsyncFuture:
        return process_to_future(self.process, *args, **kwargs)

    def reset(self) -> None:
        super().reset()
