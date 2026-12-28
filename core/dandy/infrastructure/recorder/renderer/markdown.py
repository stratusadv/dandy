from pathlib import Path

from dandy.shared.constants import __VERSION__
from dandy.shared.utils import python_obj_to_markdown
from dandy.infrastructure.recorder.renderer.renderer import BaseRecordingRenderer
from dandy.infrastructure.recorder.utils import generate_recorder_event_id


class MarkdownRecordingRenderer(BaseRecordingRenderer):
    name: str = 'markdown'
    file_extension: str = 'md'

    def _render_markdown_to_str(self) -> str:
        markdown_str = (
            f'# Dandy v{__VERSION__} Recording Output: {generate_recorder_event_id()}\n\n'
        )

        markdown_str += python_obj_to_markdown(self.recording.model_dump())

        return markdown_str

    def to_file(self, path: Path | str) -> None:
        output_path = self._safe_output_path(path)
        with open(output_path, 'w', encoding='utf-8') as new_file:
            new_file.write(self.to_str())

    def to_str(self) -> str:
        return self._render_markdown_to_str()
