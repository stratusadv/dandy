from pathlib import Path
from typing import Any

from dandy.application.agent.intelligence.tools.tool_errors import tool_error
from dandy.application.agent.session import session
from dandy.domain.tool.tool import BaseTool, ToolResult
from dandy.shared.files import encode_file_to_base64
from dandy.shared.media import get_image_mime_type_from_base64_string

_MAX_IMAGE_FILE_BYTES = 20 * 1024 * 1024


def _resolve_media_path(file_path: str) -> Path:
    candidate = Path(file_path).expanduser()

    if not candidate.is_absolute():
        candidate = session.project_base_path / candidate

    return candidate.resolve()


class ViewImageTool(BaseTool):
    name = 'view_image'
    description = (
        'Load an image file (PNG, JPEG, GIF, WebP) so you can visually inspect it. '
        'Accepts a path relative to the project root or an absolute path '
        '(for example, a screenshot saved under /tmp or .dandy/).'
    )

    action_label = 'Viewing image'

    def action_output(self, **kwargs: Any) -> str:
        return kwargs['file_path']

    @tool_error('viewing image')
    def handle(self, file_path: str) -> str | ToolResult:
        resolved_path = _resolve_media_path(file_path)

        if not resolved_path.is_file():
            return f'Error: image file "{file_path}" does not exist.'

        size_bytes = resolved_path.stat().st_size

        if size_bytes == 0:
            return f'Error: image file "{file_path}" is empty.'

        if size_bytes > _MAX_IMAGE_FILE_BYTES:
            size_mb = size_bytes / (1024 * 1024)
            return f'Error: image file "{file_path}" is too large ({size_mb:.1f} MB; max 20 MB).'

        mime_type = get_image_mime_type_from_base64_string(encode_file_to_base64(resolved_path))

        if not mime_type.startswith('image/'):
            return f'Error: "{file_path}" is not a supported image (detected {mime_type}).'

        size_kb = size_bytes / 1024

        return ToolResult(
            text=(
                f'Loaded image "{file_path}" ({mime_type}, {size_kb:.1f} KB) for visual inspection.'
            ),
            image_file_paths=(resolved_path,),
        )
