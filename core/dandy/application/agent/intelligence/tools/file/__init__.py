from dandy.application.agent.intelligence.tools.file.create_directory_tool import (
    CreateDirectoryTool,
)
from dandy.application.agent.intelligence.tools.file.delete_file_tool import DeleteFileTool
from dandy.application.agent.intelligence.tools.file.edit_file_tool import EditFileTool
from dandy.application.agent.intelligence.tools.file.find_files_tool import FindFilesTool
from dandy.application.agent.intelligence.tools.file.list_directory_tool import ListDirectoryTool
from dandy.application.agent.intelligence.tools.file.read_file_tool import ReadFileTool
from dandy.application.agent.intelligence.tools.file.replace_tool import SearchAndReplaceTool
from dandy.application.agent.intelligence.tools.file.search_tool import SearchFilesTool
from dandy.application.agent.intelligence.tools.file.write_file_tool import WriteFileTool
from dandy.domain.tool.tool import ToolType

CODE_EDITING_TOOLS: list[ToolType] = [
    ListDirectoryTool,
    ReadFileTool,
    WriteFileTool,
    EditFileTool,
    DeleteFileTool,
    CreateDirectoryTool,
    SearchAndReplaceTool,
]

SEARCH_TOOLS: list[ToolType] = [SearchFilesTool, FindFilesTool]

__all__ = [
    'CODE_EDITING_TOOLS',
    'SEARCH_TOOLS',
    'CreateDirectoryTool',
    'DeleteFileTool',
    'EditFileTool',
    'FindFilesTool',
    'ListDirectoryTool',
    'ReadFileTool',
    'SearchAndReplaceTool',
    'SearchFilesTool',
    'WriteFileTool',
]
