from datetime import UTC, datetime

from pydantic import Field

from dandy.domain.intel.intel import BaseIntel
from dandy.domain.message.message import Message


class AgentTurnIntel(BaseIntel):
    text: str
    done: bool = False


TURN_OUTCOME_SUCCESS = 'success'
TURN_OUTCOME_ERROR = 'error'
TURN_OUTCOME_STOPPED = 'stopped'
TURN_LOG_ENTRY_LIMIT = 50


class TurnErrorIntel(BaseIntel):
    """What went wrong in a turn: the exception, where, and its traceback."""

    error_type: str
    message: str
    traceback_text: str = ''
    turn_number: int = 0
    phase: str = ''
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class TurnOutcomeIntel(BaseIntel):
    """One entry in a session's bounded audit log of turn outcomes."""

    turn_number: int
    outcome: str
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    error_type: str | None = None
    error_message: str | None = None


class AgentSession(BaseIntel):
    """A snapshot of an agent's conversation and LLM context at one moment."""

    messages: list[Message] = Field(default_factory=list)
    last_request: str | None = None
    model: str | None = None
    config: str | None = None
    token_count: int = 0
    last_turn_outcome: str | None = None
    last_error: TurnErrorIntel | None = None
    turn_log: list[TurnOutcomeIntel] = Field(default_factory=list)
    interrupted_round: list[Message] = Field(default_factory=list)
    activated_skills: list[str] = Field(default_factory=list)
    activated_mcp_servers: list[str] = Field(default_factory=list)


class SessionRecord(BaseIntel):
    """A named, timestamped AgentSession as stored on disk."""

    name: str
    created_at: datetime
    updated_at: datetime
    session: AgentSession


class SessionNameIntel(BaseIntel):
    """The AI-generated title used to name a new session."""

    name: str


class CompactionSummaryIntel(BaseIntel):
    """A compact structured summary of the older part of a conversation."""

    goal: str
    key_decisions: list[str] = Field(default_factory=list)
    files_touched: list[str] = Field(default_factory=list)
    commands_run: list[str] = Field(default_factory=list)
    errors_and_fixes: list[str] = Field(default_factory=list)
    pending_tasks: list[str] = Field(default_factory=list)
    current_work: str = ''
    next_step: str = ''

    def to_summary_text(self) -> str:
        lines = ['[Summary of earlier conversation]', f'Goal: {self.goal}']

        for heading, items in (
            ('Key decisions', self.key_decisions),
            ('Files touched', self.files_touched),
            ('Commands run', self.commands_run),
            ('Errors and fixes', self.errors_and_fixes),
            ('Pending tasks', self.pending_tasks),
        ):
            if items:
                lines.append(f'{heading}:')
                lines.extend(f'- {item}' for item in items)

        if self.current_work:
            lines.append(f'Current work: {self.current_work}')

        if self.next_step:
            lines.append(f'Next step: {self.next_step}')

        return '\n'.join(lines)
