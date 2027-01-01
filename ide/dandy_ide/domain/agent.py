from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
import re

from dandy_ide.domain.animation import smooth_damp

AGENT_ROLES: tuple[str, ...] = ('CODING', 'THINKING', 'SIMPLE', 'VISION', 'AUDIO')
OPTIONAL_AGENT_ROLES: frozenset[str] = frozenset({'VISION', 'AUDIO'})
_CONFIG_NAME_PATTERN = re.compile(r'^[A-Z0-9][A-Z0-9_.-]{0,63}$')


def sanitize_agent_config_overrides(raw: object) -> dict[str, str | None]:
    """Keep only symbolic LLM_CONFIGS names (or None for optional roles); never credentials."""
    if not isinstance(raw, Mapping):
        return {}
    cleaned: dict[str, str | None] = {}
    for raw_role, raw_target in raw.items():
        if not isinstance(raw_role, str):
            continue
        role = raw_role.strip().upper()
        if role not in AGENT_ROLES:
            continue
        if raw_target is None:
            if role in OPTIONAL_AGENT_ROLES:
                cleaned[role] = None
            continue
        if isinstance(raw_target, str):
            candidate = raw_target.strip().upper()
            if _CONFIG_NAME_PATTERN.match(candidate):
                cleaned[role] = candidate
    return cleaned


AGENT_METRICS_WINDOW_SECONDS = 30.0
AGENT_METRICS_SMOOTH_TIME = 1.5
AGENT_METRICS_DECAY_SMOOTH_TIME = 4.0

LARGE_PASTE_CHAR_THRESHOLD = 4_000
LARGE_PASTE_LINE_THRESHOLD = 40


def is_large_paste(text: str) -> bool:
    if not text:
        return False
    return (
        len(text) > LARGE_PASTE_CHAR_THRESHOLD
        or (text.count('\n') + 1) > LARGE_PASTE_LINE_THRESHOLD
    )


@dataclass(frozen=True)
class AgentUsageDelta:
    turns: int = 0
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    @property
    def has_usage(self) -> bool:
        return self.turns > 0 or self.input_tokens > 0 or self.output_tokens > 0


@dataclass(frozen=True)
class LlmConfigValues:
    host: str = ''
    api_key: str = ''
    default_model: str = ''
    thinking_model: str = ''

    @property
    def masked_api_key(self) -> str:
        cleaned = self.api_key.strip()
        if not cleaned:
            return ''
        if len(cleaned) <= 6:
            return '•' * len(cleaned)
        return f'{cleaned[:3]}••••{cleaned[-4:]}'


@dataclass
class AgentMetrics:
    total_turns: int = 0
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    turns_per_second: float = 0.0
    input_tokens_per_second: float = 0.0
    output_tokens_per_second: float = 0.0
    target_turns_per_second: float = 0.0
    target_input_tokens_per_second: float = 0.0
    target_output_tokens_per_second: float = 0.0
    window_seconds: float = AGENT_METRICS_WINDOW_SECONDS
    smooth_time: float = AGENT_METRICS_SMOOTH_TIME
    decay_smooth_time: float = AGENT_METRICS_DECAY_SMOOTH_TIME
    _clock: float = 0.0
    _turns_velocity: float = 0.0
    _input_tokens_velocity: float = 0.0
    _output_tokens_velocity: float = 0.0
    _turn_events: list[tuple[float, int]] = field(default_factory=list)
    _input_token_events: list[tuple[float, int]] = field(default_factory=list)
    _output_token_events: list[tuple[float, int]] = field(default_factory=list)

    @property
    def total_tokens(self) -> int:
        return self.total_input_tokens + self.total_output_tokens

    @property
    def tokens_per_second(self) -> float:
        return self.input_tokens_per_second + self.output_tokens_per_second

    @property
    def target_tokens_per_second(self) -> float:
        return self.target_input_tokens_per_second + self.target_output_tokens_per_second

    @property
    def is_animating(self) -> bool:
        return (
            self.turns_per_second != self.target_turns_per_second
            or self.input_tokens_per_second != self.target_input_tokens_per_second
            or self.output_tokens_per_second != self.target_output_tokens_per_second
            or self._turns_velocity != 0.0
            or self._input_tokens_velocity != 0.0
            or self._output_tokens_velocity != 0.0
            or bool(self._turn_events)
            or bool(self._input_token_events)
            or bool(self._output_token_events)
        )

    def record(
        self,
        turns: int = 0,
        tokens: int = 0,
        *,
        input_tokens: int = 0,
        output_tokens: int = 0,
        snap: bool = False,
    ) -> bool:
        added_turns = max(0, int(turns))
        added_input = max(0, int(input_tokens))
        added_output = max(0, int(output_tokens))
        if added_input == 0 and added_output == 0:
            added_input = max(0, int(tokens))
        if added_turns == 0 and added_input == 0 and added_output == 0:
            return False
        if added_turns > 0:
            self.total_turns += added_turns
            self._turn_events.append((self._clock, added_turns))
        if added_input > 0:
            self.total_input_tokens += added_input
            self._input_token_events.append((self._clock, added_input))
        if added_output > 0:
            self.total_output_tokens += added_output
            self._output_token_events.append((self._clock, added_output))
        self._recompute_targets()
        if snap:
            self.turns_per_second = self.target_turns_per_second
            self.input_tokens_per_second = self.target_input_tokens_per_second
            self.output_tokens_per_second = self.target_output_tokens_per_second
            self._turns_velocity = 0.0
            self._input_tokens_velocity = 0.0
            self._output_tokens_velocity = 0.0
        return True

    def tick(self, dt: float, *, animated: bool = True) -> None:
        dt = max(dt, 0.0)
        self._clock += dt
        self._prune_expired()
        self._recompute_targets()
        if not animated:
            self.turns_per_second = self.target_turns_per_second
            self.input_tokens_per_second = self.target_input_tokens_per_second
            self.output_tokens_per_second = self.target_output_tokens_per_second
            self._turns_velocity = 0.0
            self._input_tokens_velocity = 0.0
            self._output_tokens_velocity = 0.0
            return
        if dt <= 0.0:
            return
        turns_smooth = (
            self.decay_smooth_time
            if self.target_turns_per_second < self.turns_per_second
            else self.smooth_time
        )
        input_smooth = (
            self.decay_smooth_time
            if self.target_input_tokens_per_second < self.input_tokens_per_second
            else self.smooth_time
        )
        output_smooth = (
            self.decay_smooth_time
            if self.target_output_tokens_per_second < self.output_tokens_per_second
            else self.smooth_time
        )
        self.turns_per_second, self._turns_velocity = smooth_damp(
            self.turns_per_second,
            self.target_turns_per_second,
            self._turns_velocity,
            dt,
            smooth_time=turns_smooth,
            epsilon=0.002,
            minimum=0.0,
        )
        self.input_tokens_per_second, self._input_tokens_velocity = smooth_damp(
            self.input_tokens_per_second,
            self.target_input_tokens_per_second,
            self._input_tokens_velocity,
            dt,
            smooth_time=input_smooth,
            epsilon=0.05,
            minimum=0.0,
        )
        self.output_tokens_per_second, self._output_tokens_velocity = smooth_damp(
            self.output_tokens_per_second,
            self.target_output_tokens_per_second,
            self._output_tokens_velocity,
            dt,
            smooth_time=output_smooth,
            epsilon=0.05,
            minimum=0.0,
        )

    def reset(self) -> None:
        self.total_turns = 0
        self.total_input_tokens = 0
        self.total_output_tokens = 0
        self.turns_per_second = 0.0
        self.input_tokens_per_second = 0.0
        self.output_tokens_per_second = 0.0
        self.target_turns_per_second = 0.0
        self.target_input_tokens_per_second = 0.0
        self.target_output_tokens_per_second = 0.0
        self._turns_velocity = 0.0
        self._input_tokens_velocity = 0.0
        self._output_tokens_velocity = 0.0
        self._turn_events.clear()
        self._input_token_events.clear()
        self._output_token_events.clear()

    def load_totals(
        self,
        total_turns: int = 0,
        total_tokens: int = 0,
        *,
        total_input_tokens: int | None = None,
        total_output_tokens: int | None = None,
    ) -> None:
        self.total_turns = max(0, int(total_turns))
        if total_input_tokens is not None or total_output_tokens is not None:
            self.total_input_tokens = max(0, int(total_input_tokens or 0))
            self.total_output_tokens = max(0, int(total_output_tokens or 0))
        else:
            self.total_input_tokens = max(0, int(total_tokens))
            self.total_output_tokens = 0

    def to_dict(self) -> dict[str, int]:
        return {
            'total_turns': self.total_turns,
            'total_input_tokens': self.total_input_tokens,
            'total_output_tokens': self.total_output_tokens,
            'total_tokens': self.total_tokens,
        }

    @classmethod
    def from_dict(cls, data: object) -> 'AgentMetrics':
        metrics = cls()
        if isinstance(data, dict):
            raw_turns = data.get('total_turns', 0)
            if isinstance(raw_turns, int) and not isinstance(raw_turns, bool):
                metrics.total_turns = max(0, raw_turns)
            has_split = 'total_input_tokens' in data or 'total_output_tokens' in data
            if has_split:
                raw_input = data.get('total_input_tokens', 0)
                raw_output = data.get('total_output_tokens', 0)
                if isinstance(raw_input, int) and not isinstance(raw_input, bool):
                    metrics.total_input_tokens = max(0, raw_input)
                if isinstance(raw_output, int) and not isinstance(raw_output, bool):
                    metrics.total_output_tokens = max(0, raw_output)
            else:
                raw_tokens = data.get('total_tokens', 0)
                if isinstance(raw_tokens, int) and not isinstance(raw_tokens, bool):
                    metrics.total_input_tokens = max(0, raw_tokens)
        return metrics

    def _prune_expired(self) -> None:
        window = max(0.001, self.window_seconds)
        cutoff = self._clock - window
        if self._turn_events:
            self._turn_events = [(ts, count) for ts, count in self._turn_events if ts > cutoff]
        if self._input_token_events:
            self._input_token_events = [
                (ts, count) for ts, count in self._input_token_events if ts > cutoff
            ]
        if self._output_token_events:
            self._output_token_events = [
                (ts, count) for ts, count in self._output_token_events if ts > cutoff
            ]

    def _recompute_targets(self) -> None:
        window = max(0.001, self.window_seconds)
        self.target_turns_per_second = sum(count for _, count in self._turn_events) / window
        self.target_input_tokens_per_second = (
            sum(count for _, count in self._input_token_events) / window
        )
        self.target_output_tokens_per_second = (
            sum(count for _, count in self._output_token_events) / window
        )


@dataclass(frozen=True)
class AgentResult:
    success: bool
    output: str
    stopped: bool = False
    deviations: tuple[str, ...] = ()


@dataclass(frozen=True)
class ActivityBeat:
    label: str
    description: str = ''
    kind: str = ''
    can_mutate_state: bool = False
    is_dangerous: bool = False
    can_affect_system: bool = False
    deviation: str | None = None


@dataclass(frozen=True)
class GeneratedQuestionDraft:
    question: str
    context: str = ''
    options: tuple[str, ...] = ()


@dataclass(frozen=True)
class GeneratedTensionDraft:
    kind: str
    claim: str
    evidence: tuple[str, ...] = ()
    proposed_end_state: str = ''
    proposed_criteria: tuple[str, ...] = ()


@dataclass(frozen=True)
class GeneratedSpecDraft:
    end_state: str
    criteria: tuple[str, ...] = ()
    name: str = ''
    mode: str = 'auto'
    context: str = ''
    zero_state: tuple[str, ...] = ()
    files: tuple[str, ...] = ()
    suggested_tests: tuple[str, ...] = ()


@dataclass(frozen=True)
class GeneratedPlanDraft:
    name: str
    planned_state: str
    tasks: tuple[str, ...] = ()
    spec_id: str = ''


@dataclass(frozen=True)
class DiscoverWorkspaceAction:
    action: str
    spec_id: str = ''
    plan_id: str = ''
    task_id: str = ''
    question_id: str = ''
    deviation_id: str = ''
    chat_id: str = ''
    panel: str = ''
    target_view: str = ''
    setting_key: str = ''
    name: str = ''
    end_state: str = ''
    planned_state: str = ''
    context: str = ''
    answer: str = ''
    steer_note: str = ''
    file_path: str = ''
    line: int | None = None
    add_criteria: tuple[str, ...] = ()
    remove_criteria_indices: tuple[int, ...] = ()
    add_tasks: tuple[str, ...] = ()
    convert_to_full: bool = False
    operation: str = ''
    just_recipe: str = ''
    just_args: tuple[str, ...] = ()


@dataclass(frozen=True)
class SentinelResult:
    success: bool
    summary: str = ''
    failure_output: str = ''
    commands_run: tuple[str, ...] = ()
    skipped: bool = False
    cancelled: bool = False


class BotJobKind(StrEnum):
    CLASSIFY_SPEC = 'classify_spec'
    COMMIT_MESSAGE = 'commit_message'
    ZERO_STATE = 'zero_state'
    SPEC_QUESTIONS = 'spec_questions'
    SPEC_TENSIONS = 'spec_tensions'
    SUGGEST_CRITERIA = 'suggest_criteria'
    PLANS_AND_TASKS = 'plans_and_tasks'
    PLAN_TASKS = 'plan_tasks'
    DEVIATION_FIX_PLAN = 'deviation_fix_plan'
    VALIDATE_CRITERIA = 'validate_criteria'
    DISCOVER = 'discover'
    DISCOVER_TITLE = 'discover_title'
    TASK_SCOUT = 'task_scout'


@dataclass(frozen=True)
class BotResult:
    success: bool
    kind: BotJobKind | str
    facts: tuple[str, ...] = ()
    spec_name: str = ''
    end_state: str = ''
    questions: tuple[GeneratedQuestionDraft, ...] = ()
    tensions: tuple[GeneratedTensionDraft, ...] = ()
    criteria: tuple[str, ...] = ()
    specs: tuple[GeneratedSpecDraft, ...] = ()
    plans: tuple[GeneratedPlanDraft, ...] = ()
    already_complete: bool = False
    actions: tuple[DiscoverWorkspaceAction, ...] = ()
    tasks: tuple[str, ...] = ()
    validated_criteria: tuple[int, ...] = ()
    is_quick: bool | None = None
    classification_reason: str = ''
    scout_summary: str = ''
    scout_files: tuple[tuple[str, int, int], ...] = ()
    scout_tests: tuple[str, ...] = ()
    reply: str = ''
    error: str = ''


class ConnectionStatus(StrEnum):
    CONNECTED = 'connected'
    DISCONNECTED = 'disconnected'


@dataclass(frozen=True)
class EndpointConnection:
    provider: str
    host: str
    status: ConnectionStatus = ConnectionStatus.DISCONNECTED
    config_names: tuple[str, ...] = ()
    detail: str = ''


@dataclass(frozen=True)
class ConnectionInfo:
    status: ConnectionStatus = ConnectionStatus.DISCONNECTED
    provider: str = 'Unconfigured'
    host: str = ''
    models: tuple[tuple[str, str], ...] = ()
    skills: tuple[str, ...] = ()
    mcp_servers: tuple[str, ...] = ()
    detail: str = 'Not connected to LLM service'
    available_configs: tuple[tuple[str, str], ...] = ()
    default_agent_config: tuple[tuple[str, str | None], ...] = ()
    config_sources: tuple[str, ...] = ()
    endpoints: tuple[EndpointConnection, ...] = ()

    @property
    def label(self) -> str:
        if self.status == ConnectionStatus.CONNECTED:
            if len(self.endpoints) > 1:
                connected_count = sum(
                    1 for ep in self.endpoints if ep.status == ConnectionStatus.CONNECTED
                )
                if connected_count == len(self.endpoints):
                    return f'LLM Connected ({connected_count} hosts)'
                return f'LLM Connected ({connected_count}/{len(self.endpoints)} hosts)'
            return f'LLM Connected ({self.provider})'
        return 'LLM Disconnected'


def extract_deviations(output: str) -> tuple[str, ...]:
    deviations: list[str] = []
    for line in output.splitlines():
        stripped = line.strip()
        if stripped.upper().startswith('DEVIATION:'):
            summary = stripped.split(':', 1)[1].strip()
            if summary:
                deviations.append(summary)
    return tuple(deviations)
