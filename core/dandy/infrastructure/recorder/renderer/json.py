from pathlib import Path

from dandy.infrastructure.recorder.renderer.renderer import BaseRecordingRenderer


class JsonRecordingRenderer(BaseRecordingRenderer):
    name: str = 'json'
    file_extension: str = 'json'

    def _render_json_to_str(self) -> str:
        return self.recording.model_dump_json()

    def to_file(self, path: Path | str) -> None:
        output_path = self._safe_output_path(path)
        with open(output_path, 'w', encoding='utf-8') as new_file:
            new_file.write(self.to_str())

    def to_str(self) -> str:
        return self._render_json_to_str()
