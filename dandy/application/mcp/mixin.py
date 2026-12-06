from dandy.application.mcp.service import McpService
from dandy.shared.service.mixin import BaseServiceMixin


class McpServiceMixin(BaseServiceMixin):
    @property
    def mcp(self) -> McpService:
        return self._get_service_instance(McpService)

    def reset(self) -> None:
        super().reset()
        self.mcp.reset()
