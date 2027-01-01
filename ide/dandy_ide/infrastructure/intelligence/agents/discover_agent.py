import atexit
from collections.abc import Callable
import contextlib
import weakref
from pathlib import Path
from typing import Any

from dandy.application.agent.intelligence.tools.browser.browser_tool import BrowserTool
from dandy.application.agent.intelligence.tools.browser.session import BrowserSession
from dandy.application.coding.coding_agent import CodingAgent
from dandy.shared.settings.load import has_agent_llm_config
from dandy_ide.domain.agent import DiscoverWorkspaceAction, GeneratedPlanDraft, GeneratedSpecDraft
from dandy_ide.infrastructure.intelligence.bots.discover_bot import IdeDiscoverBot
from dandy_ide.infrastructure.intelligence.tools.ide.tools import (
    build_ide_action_tools,
    build_ide_inspection_tools,
)
from dandy_ide.infrastructure.intelligence.tools.scope import (
    build_ide_tool_policy,
    build_read_only_tools,
    load_project_skills,
)
from dandy_ide.infrastructure.intelligence.tools.workspace_tools import build_workspace_draft_tools


def _close_session_if_alive(session_ref: weakref.ReferenceType[BrowserSession]) -> None:
    session = session_ref()
    if session is not None:
        # Declared best-effort boundary (verified-live): process-exit browser cleanup must not raise.
        with contextlib.suppress(Exception):
            session.close()


class IdeDiscoverAgent(CodingAgent):
    def __init__(
        self,
        project_root: Path,
        *,
        spec_sink: list[GeneratedSpecDraft],
        plan_sink: list[GeneratedPlanDraft],
        action_sink: list[DiscoverWorkspaceAction] | None = None,
        # Dynamic seam: JSON-serializable IDE state snapshot passed to inspection tools.
        ide_snapshot: dict[str, Any] | None = None,
        terminal_reader: Callable[..., dict[str, Any]] | None = None,
        browser_session: BrowserSession | None = None,
        config_name: str | None = None,
        max_tool_rounds: int | None = None,
        challenge_level: str = 'balanced',
    ) -> None:
        vision_enabled = bool(has_agent_llm_config('VISION'))
        audio_enabled = bool(has_agent_llm_config('AUDIO'))
        self._owns_browser_session = browser_session is None
        if browser_session is not None:
            self._browser_session = browser_session
        else:
            self._browser_session = BrowserSession()
            atexit.register(_close_session_if_alive, weakref.ref(self._browser_session))
        bot = IdeDiscoverBot(
            config_name=config_name,
            interactive=False,
            vision=vision_enabled,
            audio=audio_enabled,
            challenge_level=challenge_level,
            project_base_path=project_root,
        )
        tools = build_read_only_tools(
            include_web=True, vision_enabled=vision_enabled, audio_enabled=audio_enabled
        )
        tools.append(BrowserTool(session=self._browser_session))
        tools.extend(build_ide_inspection_tools(ide_snapshot, terminal_reader=terminal_reader))
        tools.extend(build_workspace_draft_tools(spec_sink, plan_sink))
        if action_sink is not None:
            tools.extend(
                build_ide_action_tools(action_sink, ide_snapshot, project_root=project_root)
            )
        skills = load_project_skills(project_root)
        super().__init__(
            skills=skills,
            project_base_path=project_root,
            bot=bot,
            tools=tools,
            max_tool_rounds=max_tool_rounds,
            tool_policy=build_ide_tool_policy(project_root, yolo=True),
            register_mcp=False,
        )

    def close(self) -> None:
        try:
            self.bot.llm.mcp.close()
        finally:
            if self._owns_browser_session:
                self._browser_session.close()
