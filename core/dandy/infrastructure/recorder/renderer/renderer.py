import re
from abc import ABC, abstractmethod
from pathlib import Path

from pydantic import BaseModel

from dandy.infrastructure.recorder.exceptions import RecorderUsageError
from dandy.infrastructure.recorder.recording import Recording
from dandy.shared.constants import RECORDING_POSTFIX_NAME

_UNSAFE_FILENAME_CHARS = re.compile(r'[^a-zA-Z0-9._-]+')


class BaseRecordingRenderer(BaseModel, ABC):
    recording: Recording
    name: str
    file_extension: str

    def _safe_output_path(self, directory: Path | str) -> Path:
        base_dir = Path(directory).resolve()
        base_dir.mkdir(parents=True, exist_ok=True)
        raw_name = self.recording.name or 'recording'
        sanitized = _UNSAFE_FILENAME_CHARS.sub('_', raw_name).strip('._')
        if not sanitized:
            sanitized = 'recording'
        target = (base_dir / f'{sanitized}{RECORDING_POSTFIX_NAME}.{self.file_extension}').resolve()
        if not target.is_relative_to(base_dir):
            message = f'Recording output path escapes target directory: "{raw_name}".'
            raise RecorderUsageError(message)
        return target

    @abstractmethod
    def to_file(self, path: Path | str) -> None:
        raise NotImplementedError

    @abstractmethod
    def to_str(self) -> str:
        raise NotImplementedError
