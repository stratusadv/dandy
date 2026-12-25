from pathlib import Path

from dandy.infrastructure.recorder.renderer.renderer import BaseRecordingRenderer
from dandy.infrastructure.recorder.utils import generate_recorder_event_id
from dandy.shared.constants import __VERSION__, RECORDING_POSTFIX_NAME


def _escape_json_for_script_tag(json_str: str) -> str:
    """Escape characters that can break out of an inline HTML <script> block."""
    return (
        json_str.replace('<', '\\u003c').replace('\u2028', '\\u2028').replace('\u2029', '\\u2029')
    )


class HtmlRecordingRenderer(BaseRecordingRenderer):
    name: str = 'html'
    file_extension: str = 'html'

    _template_directory: Path = Path(Path(__file__).parent.resolve(), 'html_templates')

    def _render_base_html_template_to_str(self) -> str:
        with open(
            Path(self._template_directory, 'base_recording_output_template.html'), encoding='utf-8'
        ) as debug_html:
            # Replace small template placeholders before injecting the large JSON
            # payload so we avoid scanning/copying multi-MB JSON 4 extra times.
            return (
                debug_html.read()
                .replace('__dandy_version__', f'{__VERSION__}')
                .replace(
                    '__recording_datetime__',
                    f'{self.recording.start_datetime.strftime("%Y-%m-%d %H:%M")}',
                )
                .replace('__recording_id__', f'{generate_recorder_event_id()}')
                .replace('__recording_event_template__', self._render_event_html_template_to_str())
                .replace(
                    '__recording_json__',
                    _escape_json_for_script_tag(self.recording.model_dump_json(indent=4)),
                )
            )

    def _render_event_html_template_to_str(self) -> str:
        with open(
            Path(self._template_directory, 'base_event_template.html'), encoding='utf-8'
        ) as event_template_html:
            return event_template_html.read()

    def to_file(self, path: Path | str) -> None:
        Path(path).mkdir(parents=True, exist_ok=True)

        with open(
            Path(path, f'{self.recording.name}{RECORDING_POSTFIX_NAME}.html'), 'w', encoding='utf-8'
        ) as new_file:
            new_file.write(self.to_str())

    def to_str(self) -> str:
        return self._render_base_html_template_to_str()
