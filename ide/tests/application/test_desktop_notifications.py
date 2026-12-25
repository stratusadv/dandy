from pathlib import Path

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.agent import (
    AgentResult,
    BotJobKind,
    BotResult,
    GeneratedQuestionDraft,
)
from dandy_ide.domain.events import Notification, NotificationKind, NotificationUrgency
from dandy_ide.domain.workspace import SystemStats
from tests.fakes import (
    StubAgentRunner,
    StubBotRunner,
    StubDocumentRepository,
    StubFileTreeRepository,
)


class _StatsRepo:
    def read(self) -> SystemStats:
        return SystemStats(memory=40.0, processor_percent=25.0)


class _RecordingNotifier:
    def __init__(self) -> None:
        self.received: list[Notification] = []

    def notify(self, notification: Notification) -> None:
        self.received.append(notification)


class _ControllableAgentRunner(StubAgentRunner):
    def __init__(self) -> None:
        self._counter = 0
        self._results: dict[str, AgentResult] = {}

    def start(
        self,
        prompt: str,
        working_directory: str = '',
        yolo: bool = True,
        session_key: str | None = None,
        execution_mode: str = 'full',
    ) -> str:
        self._counter += 1
        return f'run-{self._counter}'

    def complete(self, run_id: str, result: AgentResult) -> None:
        self._results[run_id] = result

    def poll(self, run_id: str) -> AgentResult | None:
        return self._results.pop(run_id, None)


class _ControllableBotRunner(StubBotRunner):
    def __init__(self) -> None:
        self._counter = 0
        self._results: dict[str, BotResult] = {}

    def _next(self, prefix: str) -> str:
        self._counter += 1
        return f'{prefix}-{self._counter}'

    def start_zero_state(
        self, end_state: str, project_root: str, *, spec_context: str = ''
    ) -> str:
        return self._next('zero')

    def start_classify_spec(
        self, end_state: str, project_root: str, *, spec_context: str = ''
    ) -> str | None:
        return self._next('classify')

    def start_discover_reply(
        self,
        message: str,
        history: list[tuple[str, str]],
        context: str,
        project_root: str,
        *,
        chat_id: str | None = None,
        ide_snapshot: dict[str, object] | None = None,
    ) -> str:
        return self._next('discover')

    def complete(self, job_id: str, result: BotResult) -> None:
        self._results[job_id] = result

    def poll(self, job_id: str) -> BotResult | None:
        return self._results.pop(job_id, None)


def _make_service(
    tmp_path: Path,
) -> tuple[IdeService, _RecordingNotifier, _ControllableAgentRunner, _ControllableBotRunner]:
    notifier = _RecordingNotifier()
    agent = _ControllableAgentRunner()
    bot = _ControllableBotRunner()
    service = IdeService(
        project_root=tmp_path,
        stats_repository=_StatsRepo(),
        tree_repository=StubFileTreeRepository(),
        document_repository=StubDocumentRepository(),
        agent_runner=agent,
        bot_runner=bot,
        desktop_notifier=notifier,
    )
    return service, notifier, agent, bot


def test_notify_respects_focus_gating_when_setting_and_per_kind_toggles(tmp_path: Path) -> None:
    service, notifier, _, _ = _make_service(tmp_path)
    sample = Notification(
        kind=NotificationKind.PLAN_COMPLETE,
        title='Plan Complete',
        body='All tasks finished',
    )

    assert service.window_focused is True
    assert service.notify(sample) is False
    assert notifier.received == []

    service.set_window_focused(False)
    assert service.notify(sample) is True
    assert len(notifier.received) == 1
    assert notifier.received[0].title == f'{tmp_path.name} — Plan Complete'
    assert notifier.received[0].body == 'All tasks finished'

    service.settings.set('notifications.plan_complete', False)
    assert service.notify(sample) is False
    assert len(notifier.received) == 1

    service.settings.set('notifications.plan_complete', True)
    service.set_window_focused(True)
    service.settings.notifications_when = 'always'
    assert service.notify(sample) is True
    assert len(notifier.received) == 2

    service.settings.notifications_enabled = False
    assert service.notify(sample) is False
    assert len(notifier.received) == 2


def test_preview_notification_delivers_even_when_focused_or_disabled(tmp_path: Path) -> None:
    service, notifier, _, _ = _make_service(tmp_path)
    service.set_window_focused(True)
    service.settings.notifications_enabled = False

    service.preview_notification(NotificationKind.ERROR)

    assert len(notifier.received) == 1
    assert notifier.received[0].kind is NotificationKind.ERROR
    assert notifier.received[0].urgency is NotificationUrgency.CRITICAL
    assert notifier.received[0].title == f'{tmp_path.name} — Error Alert'


def test_tick_emits_notifications_for_questions_deviation_and_error(tmp_path: Path) -> None:
    service, notifier, agent, bot = _make_service(tmp_path)
    service.set_window_focused(False)

    spec = service.create_spec('Add export endpoint', mode='full')
    zero_job = next(iter(service.planning._zero_state_jobs))
    bot.complete(
        zero_job,
        BotResult(
            success=True,
            kind=BotJobKind.ZERO_STATE,
            facts=('Flask app in app.py',),
            questions=(GeneratedQuestionDraft(question='CSV or JSON?', options=('CSV', 'JSON')),),
        ),
    )
    service.tick(0.05)

    assert [item.kind for item in notifier.received] == [NotificationKind.QUESTIONS_READY]
    assert '1 clarifying question' in notifier.received[0].body

    notifier.received.clear()
    service.add_criterion('Export route returns CSV', spec.id)
    plan = service.create_plan('Export Plan', 'Endpoint works', spec_id=spec.id)
    task = service.create_task('Implement export route', plan_id=plan.id)
    service.approve_plan(plan.id)
    service.tick(5.5)
    run_id = task.run_id
    assert run_id is not None
    agent.complete(
        run_id,
        AgentResult(success=True, output='Done', deviations=('Changed route prefix to /v2',)),
    )
    service.tick(0.05)

    kinds = [item.kind for item in notifier.received]
    assert NotificationKind.DEVIATION in kinds

    notifier.received.clear()
    err_plan = service.create_plan('Failing Plan', 'Fails', spec_id=spec.id)
    err_task = service.create_task('Run broken check', plan_id=err_plan.id)
    service.approve_plan(err_plan.id)
    service.tick(5.5)
    err_run = err_task.run_id
    assert err_run is not None
    agent.complete(err_run, AgentResult(success=False, output='AssertionError in test_export'))
    service.tick(0.05)

    assert [item.kind for item in notifier.received] == [NotificationKind.ERROR]
    assert notifier.received[0].urgency is NotificationUrgency.CRITICAL
    assert 'AssertionError' in notifier.received[0].body


def test_tick_emits_notification_for_quick_spec_completion(tmp_path: Path) -> None:
    service, notifier, agent, bot = _make_service(tmp_path)
    service.set_window_focused(False)

    spec = service.create_spec('Fix typo in README', mode='auto')
    classify_job = next(iter(service.planning._classification_jobs))
    bot.complete(
        classify_job,
        BotResult(
            success=True,
            kind=BotJobKind.CLASSIFY_SPEC,
            is_quick=True,
            classification_reason='Single typo',
        ),
    )
    service.tick(0.05)
    service.tick(5.5)

    quick_plan = spec.active_plans[0]
    quick_task = quick_plan.active_tasks[0]
    assert quick_task.run_id is not None
    agent.complete(quick_task.run_id, AgentResult(success=True, output='Typo fixed'))
    service.tick(0.05)

    kinds = [item.kind for item in notifier.received]
    assert NotificationKind.PLAN_COMPLETE in kinds
    assert NotificationKind.SPEC_COMPLETE in kinds


def test_tick_emits_notification_for_discover_reply_and_error(tmp_path: Path) -> None:
    service, notifier, _, bot = _make_service(tmp_path)
    service.set_window_focused(False)

    service.send_discover_message('Where is auth handled?')
    job_id = next(iter(service.discover._pending_jobs))
    bot.complete(
        job_id,
        BotResult(success=True, kind=BotJobKind.DISCOVER, reply='Auth lives in src/auth.py.'),
    )
    service.tick(0.05)

    assert [item.kind for item in notifier.received] == [NotificationKind.DISCOVER_REPLY]
    assert 'Auth lives in src/auth.py.' in notifier.received[0].body

    notifier.received.clear()
    service.send_discover_message('Check broken endpoint')
    err_job = next(iter(service.discover._pending_jobs))
    bot.complete(
        err_job,
        BotResult(success=False, kind=BotJobKind.DISCOVER, error='LLM timeout'),
    )
    service.tick(0.05)

    assert [item.kind for item in notifier.received] == [NotificationKind.ERROR]
    assert notifier.received[0].urgency is NotificationUrgency.CRITICAL
    assert 'LLM timeout' in notifier.received[0].body
