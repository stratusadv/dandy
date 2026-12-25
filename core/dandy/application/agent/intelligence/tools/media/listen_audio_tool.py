from typing import Any

from dandy.application.agent.intelligence.tools.paths import resolve_path
from dandy.application.agent.intelligence.tools.tool_errors import tool_error
from dandy.domain.tool.tool import BaseTool, ToolResult
from dandy.shared.files import encode_file_header_to_base64
from dandy.shared.media import get_audio_mime_type_from_base64_string

_MAX_AUDIO_FILE_BYTES = 25 * 1024 * 1024


class ListenAudioTool(BaseTool):
    name = 'listen_audio'
    description = (
        'Load an audio file (MP3, WAV, OGG, M4A/MP4, FLAC) so you can listen to and '
        'inspect it. Accepts a path relative to the project root or an absolute path.'
    )

    action_label = 'Listening to audio'
    path_parameters = ('file_path',)

    def action_output(self, **kwargs: Any) -> str:
        return kwargs['file_path']

    @tool_error('listening to audio')
    def handle(self, file_path: str) -> str | ToolResult:
        resolved_path = resolve_path(file_path)

        if not resolved_path.is_file():
            return f'Error: audio file "{file_path}" does not exist.'

        size_bytes = resolved_path.stat().st_size

        if size_bytes == 0:
            return f'Error: audio file "{file_path}" is empty.'

        if size_bytes > _MAX_AUDIO_FILE_BYTES:
            size_mb = size_bytes / (1024 * 1024)
            return f'Error: audio file "{file_path}" is too large ({size_mb:.1f} MB; max 25 MB).'

        mime_type = get_audio_mime_type_from_base64_string(
            encode_file_header_to_base64(resolved_path)
        )
        size_kb = size_bytes / 1024

        return ToolResult(
            text=f'Loaded audio "{file_path}" ({mime_type}, {size_kb:.1f} KB) for inspection.',
            audio_file_paths=(resolved_path,),
        )
