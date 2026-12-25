from dandy.application.agent.intelligence.tools.web.web_fetch_tool import WebFetchTool
from dandy.domain.tool.tool import ToolType

WEB_TOOLS: list[ToolType] = [WebFetchTool]

__all__ = ['WEB_TOOLS', 'WebFetchTool']
