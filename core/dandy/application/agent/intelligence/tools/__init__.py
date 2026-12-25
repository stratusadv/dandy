from dandy.application.agent.intelligence.tools.browser import BROWSER_TOOLS, BrowserTool
from dandy.application.agent.intelligence.tools.clock import CLOCK_TOOLS, ClockTool
from dandy.application.agent.intelligence.tools.command import (
    COMMAND_TOOLS,
    JobOutputTool,
    KillJobTool,
    RunCommandTool,
)
from dandy.application.agent.intelligence.tools.file import (
    CODE_EDITING_TOOLS,
    SEARCH_TOOLS,
    CreateDirectoryTool,
    DeleteFileTool,
    EditFileTool,
    FindFilesTool,
    ListDirectoryTool,
    ReadFileTool,
    SearchAndReplaceTool,
    SearchFilesTool,
    WriteFileTool,
)
from dandy.application.agent.intelligence.tools.git import (
    GIT_TOOLS,
    GitDiffTool,
    GitLogTool,
    GitShowTool,
    GitStatusTool,
)
from dandy.application.agent.intelligence.tools.media import (
    AUDIO_TOOLS,
    VISION_TOOLS,
    ListenAudioTool,
    ViewImageTool,
)
from dandy.application.agent.intelligence.tools.question import (
    QUESTION_TOOLS,
    QuestionHandler,
    QuestionTool,
)
from dandy.application.agent.intelligence.tools.testing import TESTING_TOOLS, RunTestsTool
from dandy.application.agent.intelligence.tools.web import WEB_TOOLS, WebFetchTool
from dandy.domain.tool.tool import ToolType

AGENT_TOOLS: list[ToolType] = [
    *CODE_EDITING_TOOLS,
    *SEARCH_TOOLS,
    *COMMAND_TOOLS,
    *GIT_TOOLS,
    *TESTING_TOOLS,
    *CLOCK_TOOLS,
]

__all__ = [
    'AGENT_TOOLS',
    'AUDIO_TOOLS',
    'BROWSER_TOOLS',
    'CLOCK_TOOLS',
    'CODE_EDITING_TOOLS',
    'COMMAND_TOOLS',
    'GIT_TOOLS',
    'QUESTION_TOOLS',
    'SEARCH_TOOLS',
    'TESTING_TOOLS',
    'VISION_TOOLS',
    'WEB_TOOLS',
    'BrowserTool',
    'ClockTool',
    'CreateDirectoryTool',
    'DeleteFileTool',
    'EditFileTool',
    'FindFilesTool',
    'GitDiffTool',
    'GitLogTool',
    'GitShowTool',
    'GitStatusTool',
    'JobOutputTool',
    'KillJobTool',
    'ListDirectoryTool',
    'ListenAudioTool',
    'QuestionHandler',
    'QuestionTool',
    'ReadFileTool',
    'RunCommandTool',
    'RunTestsTool',
    'SearchAndReplaceTool',
    'SearchFilesTool',
    'ViewImageTool',
    'WebFetchTool',
    'WriteFileTool',
]
