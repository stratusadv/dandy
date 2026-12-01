from dandy.application.agent.intelligence.tools.media.listen_audio_tool import ListenAudioTool
from dandy.application.agent.intelligence.tools.media.view_image_tool import ViewImageTool
from dandy.domain.tool.tool import ToolType

VISION_TOOLS: list[ToolType] = [ViewImageTool]
AUDIO_TOOLS: list[ToolType] = [ListenAudioTool]

__all__ = ['AUDIO_TOOLS', 'VISION_TOOLS', 'ListenAudioTool', 'ViewImageTool']
