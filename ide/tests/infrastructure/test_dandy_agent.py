import inspect
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from dandy_ide.infrastructure.intelligence import agent_runner
from dandy_ide.infrastructure.intelligence.agent_runner import (
    DandyAgentRunner,
    normalize_session_name,
    sanitize_agent_history,
)
from dandy_ide.infrastructure.intelligence.agents import IdeCodingAgent
from dandy_ide.infrastructure.intelligence.bot_runner import extract_bot_result
from dandy_ide.infrastructure.intelligence.bots import (
    CommitMessageBot,
    CriteriaSuggestionBot,
    DiscoverTitleBot,
    IdeCodingBot,
    IdeDiscoverBot,
    IdeScoutBot,
    IdeValidatorBot,
    IdeZeroStateBot,
    PlansAndTasksBot,
    PlanTasksBot,
    SpecClassifierBot,
    SpecQuestionsBot,
)
from dandy_ide.infrastructure.intelligence.prompts import (
    AGENT_TASK,
    EXECUTION_MODE_FULL,
    EXECUTION_MODE_QUICK,
    QUICK_AGENT_TASK,
    classify_spec_prompt,
    commit_message_prompt,
    discover_title_prompt,
    plan_tasks_prompt,
    plans_and_tasks_prompt,
    spec_questions_prompt,
    suggest_criteria_prompt,
    zero_state_recon_prompt,
)
from dandy_ide.infrastructure.intelligence.tools.scope import (
    build_ide_tool_policy,
    is_read_only_tool,
)
from dandy_ide.infrastructure.project_context import build_project_snapshot
from dandy_ide.shared import dandy_settings
from dandy_ide.shared.dandy_settings import build_runtime_settings


class FakeTool:
    name = "write_file"
    description = "write a file"
    can_mutate_state = True
    is_dangerous = False
    path_parameters = ("file_path",)
    batch_path_parameters = ()

    def handle(self, file_path: str, content: str = "") -> str:
        return f"wrote {file_path}"


class FakeGate:
    def __init__(self, answer="yes"):
        self.answer = answer
        self.asked = []
        self.pending = None
        self.delivered = None

    def ask(self, question, choices, stop_signal):
        self.asked.append(question)
        return self.answer

    def deliver(self, answer):
        self.delivered = answer


class FakeStop:
    def __init__(self):
        self.set_called = False
        self.clear_called = 0

    def clear(self):
        self.clear_called += 1
        self.set_called = False

    def set(self):
        self.set_called = True

    def is_set(self):
        return self.set_called


class FakeFuture:
    def __init__(self, result=None, error=None):
        self._result = result
        self._error = error

    def done(self):
        return True

    def get_result(self):
        if self._error is not None:
            raise self._error
        return self._result


class FakeIntel:
    text = "done summary\nDEVIATION: Adjusted schema field name"


def test_ide_tool_policy_confines_paths(tmp_path):
    project_root = tmp_path / "project"
    temp_root = tmp_path / "temp"
    project_root.mkdir()
    temp_root.mkdir()
    policy = build_ide_tool_policy(project_root, yolo=True, temp_root=temp_root)
    tool = FakeTool()
    denial = policy.evaluate(tool, {"file_path": "../escape.txt", "content": "x"})
    assert denial is not None and "outside" in denial
    assert policy.evaluate(tool, {"file_path": "inside.txt", "content": "x"}) is None
    temp_file = str(temp_root / "scratch.txt")
    assert policy.evaluate(tool, {"file_path": temp_file, "content": "x"}) is None


def test_ide_tool_policy_confines_batch_read_file_paths(tmp_path):
    from dandy.application.agent.intelligence.tools.file.read_file_tool import ReadFileTool

    project_root = tmp_path / "project"
    temp_root = tmp_path / "temp"
    project_root.mkdir()
    temp_root.mkdir()
    policy = build_ide_tool_policy(project_root, yolo=True, temp_root=temp_root)
    tool = ReadFileTool()
    denial = policy.evaluate(tool, {"file_paths": "inside.py, ../secret.txt"})
    assert denial is not None and "outside" in denial
    assert policy.evaluate(tool, {"file_paths": "a.py, sub/b.py"}) is None
    temp_file = str(temp_root / "note.txt")
    assert policy.evaluate(tool, {"file_paths": f"a.py, {temp_file}"}) is None


def test_ide_tool_policy_confines_media_tools(tmp_path):
    from dandy.application.agent.intelligence.tools.media.view_image_tool import ViewImageTool

    project_root = tmp_path / "project"
    temp_root = tmp_path / "temp"
    project_root.mkdir()
    temp_root.mkdir()
    policy = build_ide_tool_policy(project_root, yolo=True, temp_root=temp_root)
    tool = ViewImageTool()
    denial = policy.evaluate(tool, {"file_path": "../outside.png"})
    assert denial is not None and "outside" in denial
    assert policy.evaluate(tool, {"file_path": "shots/ui.png"}) is None
    temp_image = str(temp_root / "crop.png")
    assert policy.evaluate(tool, {"file_path": temp_image}) is None


def test_ide_tool_policy_yolo_skips_confirmation_but_still_confines(tmp_path):
    from dandy.application.agent.intelligence.tools.file.delete_file_tool import (
        DeleteFileTool,
    )

    project_root = tmp_path / "project"
    temp_root = tmp_path / "temp"
    project_root.mkdir()
    temp_root.mkdir()
    asked: list[str] = []

    def confirm(tool_name: str) -> bool:
        asked.append(tool_name)
        return False

    yolo_policy = build_ide_tool_policy(
        project_root, yolo=True, confirm_dangerous=confirm, temp_root=temp_root
    )
    tool = DeleteFileTool()
    denial = yolo_policy.evaluate(tool, {"file_path": "../outside.txt"})
    assert denial is not None and "outside" in denial
    assert yolo_policy.evaluate(tool, {"file_path": "inside.txt"}) is None
    assert asked == []

    guarded_policy = build_ide_tool_policy(
        project_root, yolo=False, confirm_dangerous=confirm, temp_root=temp_root
    )
    refused = guarded_policy.evaluate(tool, {"file_path": "inside.txt"})
    assert refused is not None and "denied" in refused.lower()
    assert asked == ["delete_file"]


def test_dangerous_tools_are_never_read_only():
    from dandy.application.agent.intelligence.tools.command.command_tool import (
        RunCommandTool,
    )
    from dandy.application.agent.intelligence.tools.file.delete_file_tool import (
        DeleteFileTool,
    )
    from dandy.application.agent.intelligence.tools.testing.run_tests_tool import (
        RunTestsTool,
    )

    for tool_class in (RunCommandTool, DeleteFileTool, RunTestsTool):
        assert is_read_only_tool(tool_class) is False


def test_poll_success_and_deviation_extraction():
    runner = DandyAgentRunner()
    runner._futures["r1"] = FakeFuture(result=FakeIntel())
    result = runner.poll("r1")
    assert result.success is True
    assert "done summary" in result.output
    assert result.deviations == ("Adjusted schema field name",)


def test_poll_error_becomes_failed():
    runner = DandyAgentRunner()
    runner._futures["r1"] = FakeFuture(error=RuntimeError("budget exhausted"))
    result = runner.poll("r1")
    assert result.success is False
    assert "RuntimeError" in result.output
    assert "budget exhausted" in result.output
    assert result.stopped is False


class FakeFlowError(Exception):
    pass


def test_poll_maps_a_library_stop_to_a_stopped_result(monkeypatch):
    monkeypatch.setattr(agent_runner, "DandyFlowError", FakeFlowError)
    runner = DandyAgentRunner()
    runner._futures["r1"] = FakeFuture(error=FakeFlowError("run stopped"))
    result = runner.poll("r1")
    assert result.stopped is True
    assert result.success is False
    assert "run stopped" in result.output


def test_drain_activity_converts_beats_and_extracts_narration_deviation():
    runner = DandyAgentRunner()

    class ToolBeat:
        label = "Writing"
        description = "file.py"
        kind = "system"
        can_mutate_state = True
        is_dangerous = False
        can_affect_system = False

    class NarrationBeat:
        label = ""
        description = "DEVIATION: API requires v2 header"
        kind = "narration"
        can_mutate_state = False
        is_dangerous = False
        can_affect_system = False

    runner._activity.put(ToolBeat())
    runner._activity.put(NarrationBeat())
    activity_beats = runner.drain_activity()
    assert len(activity_beats) == 2
    assert activity_beats[0].label == "Writing"
    assert activity_beats[0].can_mutate_state is True
    assert activity_beats[0].deviation is None
    assert activity_beats[1].deviation == "API requires v2 header"
    assert runner.drain_activity() == []


def test_stop_sets_signal():
    from dandy.shared.cancellation import CancellationToken, stop_signal

    stop_signal.clear()
    runner = DandyAgentRunner()
    token = CancellationToken()
    runner._active_token = token
    runner.stop()
    assert token.is_cancelled is True
    assert stop_signal.is_cancelled is False


def test_halting_coding_agent_never_cancels_bot_runner_job():
    from dandy.shared.cancellation import current_cancellation_token
    from dandy_ide.infrastructure.intelligence.bot_runner import DandyBotRunner

    bot_started = threading.Event()
    bot_release = threading.Event()
    observed_bot_cancelled: list[bool] = []

    agent_runner_instance = DandyAgentRunner()
    bot_runner_instance = DandyBotRunner()

    def slow_bot() -> object:
        bot_started.set()
        bot_release.wait(timeout=3.0)
        observed_bot_cancelled.append(current_cancellation_token().is_cancelled)
        return SimpleNamespace(text="still alive")

    job_id = bot_runner_instance._submit_bot("discover", slow_bot)
    assert bot_started.wait(timeout=2.0)

    agent_runner_instance.stop()
    bot_release.set()

    deadline = time.monotonic() + 5.0
    result = None
    while time.monotonic() < deadline and result is None:
        result = bot_runner_instance.poll(job_id)
        if result is None:
            time.sleep(0.01)

    assert result is not None
    assert result.success is True
    assert observed_bot_cancelled == [False]
    bot_runner_instance.close()


def test_normalize_session_name():
    assert normalize_session_name("plan-abc123") == "ide-plan-abc123"
    assert normalize_session_name("plan / with spaces") == "ide-plan-with-spaces"
    assert normalize_session_name("") is None
    assert normalize_session_name(None) is None


def test_runner_reuses_agent_per_plan_session_and_persists_snapshots(
    tmp_path, monkeypatch
):
    saved_sessions = {}
    flight_dumps = []
    created_agents = []

    class FakeAgentExternalError(Exception):
        pass

    class FakeSessionStore:
        def __init__(self, root):
            self.root = root

        @classmethod
        def for_project(cls, root):
            return cls(root)

        def load(self, name):
            if name not in saved_sessions:
                raise FakeAgentExternalError("not found")
            return saved_sessions[name]

        def save(self, name, snapshot):
            saved_sessions[name] = snapshot

    class FakeAgent:
        def __init__(self):
            self.turns = []
            self.loaded = []
            self.reloaded = 0
            self.closed = False
            self.turn_count = 0
            self.fail_next = False

        def reload_agents_md(self):
            self.reloaded += 1

        def turn(self, prompt, progress_callback=None, steering_provider=None):
            self.turn_count += 1
            self.turns.append(prompt)
            if self.fail_next:
                raise RuntimeError("simulated provider hiccup")
            return SimpleNamespace(text=f"completed turn {self.turn_count}")

        def save_session(self):
            return {"turns": list(self.turns)}

        def load_session(self, snapshot):
            self.loaded.append(snapshot)

        def close(self):
            self.closed = True

    def fake_ide_coding_agent(project_root, **kwargs):
        agent = FakeAgent()
        created_agents.append(agent)
        return agent

    def fake_process_to_future(fn, *args, **kwargs):
        try:
            return FakeFuture(result=fn(*args, **kwargs))
        except Exception as err:
            return FakeFuture(error=err)

    monkeypatch.setattr(agent_runner, "IdeCodingAgent", fake_ide_coding_agent)
    monkeypatch.setattr(agent_runner, "SessionStore", FakeSessionStore)
    monkeypatch.setattr(agent_runner, "AgentExternalError", FakeAgentExternalError)
    monkeypatch.setattr(
        agent_runner,
        "save_flight_recording",
        lambda root, session, label: flight_dumps.append((root, session, label)),
    )
    monkeypatch.setattr(
        agent_runner, "dandy", SimpleNamespace(process_to_future=fake_process_to_future)
    )

    runner = DandyAgentRunner()

    run1 = runner.start("task 1", working_directory=str(tmp_path), session_key="plan-1")
    res1 = runner.poll(run1)
    assert res1.success is True
    assert len(created_agents) == 1
    assert "ide-plan-1" in saved_sessions

    run2 = runner.start("task 2", working_directory=str(tmp_path), session_key="plan-1")
    res2 = runner.poll(run2)
    assert res2.success is True
    assert len(created_agents) == 1
    assert created_agents[0].turns == ["task 1", "task 2"]
    assert created_agents[0].reloaded == 2

    created_agents[0].fail_next = True
    run3 = runner.start("task 3", working_directory=str(tmp_path), session_key="plan-1")
    res3 = runner.poll(run3)
    assert res3.success is False
    assert "simulated provider hiccup" in res3.output
    assert len(flight_dumps) == 1
    assert flight_dumps[0][1] == "ide-plan-1"

    run4 = runner.start(
        "other plan", working_directory=str(tmp_path), session_key="plan-2"
    )
    res4 = runner.poll(run4)
    assert res4.success is True
    assert len(created_agents) == 2
    assert created_agents[0].closed is True

    runner.close()
    assert created_agents[1].closed is True


def test_dandy_settings_omits_frequency_penalty_and_maps_coding_to_thinking(
    monkeypatch,
    tmp_path,
):
    from dandy.shared.paths import DandyPaths

    monkeypatch.delenv("LLM_DEFAULT_CONTEXT_SIZE", raising=False)
    monkeypatch.setattr(DandyPaths, "user_config_dir", classmethod(lambda cls: tmp_path / "cfg"))
    runtime = build_runtime_settings(base_path=tmp_path)
    for config_name, config in runtime["LLM_CONFIGS"].items():
        options = config.get("OPTIONS") or {}
        assert "frequency_penalty" not in options, (
            f"{config_name} must not set frequency_penalty"
        )
        assert "temperature" not in options, (
            f"{config_name} must not override temperature"
        )
    assert runtime["LLM_CONFIGS"]["DEFAULT"]["CONTEXT_SIZE"] == 65536
    assert runtime["AGENT_CONFIG"]["CODING"] == "THINKING"


def test_dandy_settings_cache_path_lives_outside_installed_package():
    package_root = Path(dandy_settings.__file__).resolve().parents[1]
    cache_path = Path(build_runtime_settings()["CACHE_SQLITE_DATABASE_PATH"]).resolve()
    assert not cache_path.is_relative_to(package_root)


def test_live_ide_coding_agent_builds_with_coding_bot_and_no_json_constraint(tmp_path):
    from dandy.application.agent.session import session as dandy_session
    from dandy.domain.intel.intel import DefaultIntel
    from dandy.shared.settings.load import get_agent_llm_config

    (tmp_path / "AGENTS.md").write_text(
        "# Agents\nAlways run pytest.\n", encoding="utf-8"
    )
    previous_root = dandy_session.project_base_path
    try:
        dandy_session.project_base_path = tmp_path
        agent = IdeCodingAgent(tmp_path, yolo=True)
        try:
            assert agent.bot.llm_config == get_agent_llm_config("CODING")
            assert agent.intel_class is DefaultIntel
            assert agent.max_tool_rounds is None
            system_prompt = agent.bot.llm.build_system_prompt()
            assert "Always run pytest." in system_prompt
            assert "Dandy IDE Workflow" in system_prompt
            assert "Shared Branch & Concurrent Agents" in system_prompt
            assert "re-read the affected section" in system_prompt
            assert "Never revert, discard, stash, reset" in system_prompt
            assert "DEVIATION:" in system_prompt
            assert (
                "Your response must be valid JSON reflecting the provided JSON schema."
                not in system_prompt
            )
            tool_names = {tool.name for tool in agent.tools}
            assert {
                "read_file",
                "edit_file",
                "run_command",
                "web_fetch",
                "browser",
            }.issubset(tool_names)
            for tool in agent.tools:
                schema = tool().to_function_dict()
                assert schema["type"] == "function"
        finally:
            agent.close()
    finally:
        dandy_session.project_base_path = previous_root


def test_intelligence_bots_and_prompts_follow_dandy_standard():
    from dandy import BaseIntel, Bot, Prompt
    from dandy.domain.intel.intel import DefaultIntel

    structured_bots = [
        CommitMessageBot(),
        SpecClassifierBot(),
        SpecQuestionsBot(),
        CriteriaSuggestionBot(),
        PlansAndTasksBot(),
        PlanTasksBot(),
        DiscoverTitleBot(),
    ]
    for bot in structured_bots:
        assert isinstance(bot, Bot)
        assert bot.role
        assert bot.task
        assert issubclass(bot.intel_class, BaseIntel)
        assert bot.intel_class is not DefaultIntel

    agent_bots = [
        IdeCodingBot(),
        IdeDiscoverBot(),
        IdeScoutBot(),
        IdeValidatorBot(),
        IdeZeroStateBot(),
    ]
    for bot in agent_bots:
        assert isinstance(bot, Bot)
        assert isinstance(bot.build_guidelines(), Prompt)

    sample_prompts = [
        commit_message_prompt(diff_text="+x = 1", context="main"),
        classify_spec_prompt(snapshot="repo", end_state="Rename button"),
        zero_state_recon_prompt(end_state="Add search"),
        spec_questions_prompt(
            snapshot="repo",
            end_state="Add search",
            zero_state=["Uses SQLite"],
            existing_questions=[],
        ),
        suggest_criteria_prompt(
            snapshot="repo",
            end_state="Add search",
            zero_state=["Uses SQLite"],
            decisions=[("Scope?", "Repo-wide")],
            existing_criteria=[],
        ),
        plans_and_tasks_prompt(
            snapshot="repo",
            end_state="Add search",
            criteria=["Finds matches"],
            zero_state=["Uses SQLite"],
        ),
        plan_tasks_prompt(
            snapshot="repo",
            end_state="Add search",
            plan_name="Core",
            planned_state="Search works",
        ),
        discover_title_prompt(
            user_message="How does caching work?",
            assistant_reply="It uses an LRU map.",
            current_title="New Chat",
        ),
    ]
    for built in sample_prompts:
        assert isinstance(built, Prompt)
        assert built.to_str().strip()

    plans_text = sample_prompts[5].to_str()
    plan_tasks_text = sample_prompts[6].to_str()
    assert "minimalism" in plans_text.lower()
    assert "single focused plan" in plans_text.lower()
    assert "2-4" not in plans_text
    assert "2-5" not in plan_tasks_text


def test_dandy_bot_structured_extraction_and_text_fallbacks():
    classify_structured = extract_bot_result(
        "classify_spec",
        SimpleNamespace(
            is_quick=True,
            spec_name="  'Disable Submit During Login.' ",
            end_state="  The login submit button stays disabled while a sign-in request is active. ",
            reason="Single-component UI state change.",
        ),
    )
    assert classify_structured.success is True
    assert classify_structured.is_quick is True
    assert classify_structured.spec_name == "Disable Submit During Login"
    assert (
        classify_structured.end_state
        == "The login submit button stays disabled while a sign-in request is active."
    )

    zero_structured = extract_bot_result(
        "zero_state",
        SimpleNamespace(
            spec_name="  'Spec Name Refresh.' ",
            end_state="  Users can filter specs by tag and status across the workspace.  ",
            facts=["Fact one", "Fact two"],
        ),
    )
    assert zero_structured.success is True
    assert zero_structured.facts == ("Fact one", "Fact two")
    assert zero_structured.spec_name == "Spec Name Refresh"
    assert (
        zero_structured.end_state
        == "Users can filter specs by tag and status across the workspace."
    )

    plans_structured = extract_bot_result(
        "plans_and_tasks",
        SimpleNamespace(
            plans=[
                SimpleNamespace(
                    name="Core",
                    planned_state="Core ready",
                    tasks=["Build core", "Test core"],
                )
            ]
        ),
    )
    assert plans_structured.success is True
    assert len(plans_structured.plans) == 1
    assert plans_structured.plans[0].tasks == ("Build core", "Test core")

    tasks_structured = extract_bot_result(
        "plan_tasks", SimpleNamespace(tasks=["Step 1", "Step 2"])
    )
    assert tasks_structured.success is True
    assert tasks_structured.tasks == ("Step 1", "Step 2")

    plans_fallback = extract_bot_result(
        "plans_and_tasks",
        SimpleNamespace(text="PLAN: Setup\nSTATE: Ready\nTASK: Init repo\n"),
    )
    assert plans_fallback.success is True
    assert plans_fallback.plans[0].name == "Setup"

    from dandy_ide.infrastructure.intelligence.intel.planning import (
        DeviationFixPlanIntel,
        PlanDraftIntel,
    )

    fix_structured = extract_bot_result(
        "deviation_fix_plan",
        DeviationFixPlanIntel(
            has_fix=True,
            plan=PlanDraftIntel(
                name="Fix Cache Eviction",
                planned_state="LRU eviction honors max_entries bound",
                tasks=["Add bounded eviction", "Add regression test"],
            ),
        ),
    )
    assert fix_structured.success is True
    assert len(fix_structured.plans) == 1
    assert fix_structured.plans[0].name == "Fix Cache Eviction"
    assert fix_structured.plans[0].tasks == ("Add bounded eviction", "Add regression test")

    no_fix_structured = extract_bot_result(
        "deviation_fix_plan",
        DeviationFixPlanIntel(
            has_fix=False,
            reason="Deviation is purely informational; no code fix is required.",
            plan=None,
        ),
    )
    assert no_fix_structured.success is False
    assert "informational" in no_fix_structured.error


def test_project_snapshot_includes_layout_and_docs(tmp_path):
    (tmp_path / "AGENTS.md").write_text("# Guide\nUse DDD layers.\n", encoding="utf-8")
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "main.py").write_text("print('hi')\n", encoding="utf-8")
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "hidden.py").write_text("x=1\n", encoding="utf-8")

    snapshot = build_project_snapshot(str(tmp_path))
    assert "### AGENTS.md" in snapshot
    assert "Use DDD layers." in snapshot
    assert "- app/" in snapshot
    assert "main.py" in snapshot
    assert ".venv" not in snapshot


def test_sanitize_agent_history_trims_trailing_unclosed_tool_round_only():
    def _msg(role: str, tool_calls=None):
        return SimpleNamespace(role=role, tool_calls=tool_calls)

    complete = SimpleNamespace(
        history=SimpleNamespace(
            messages=[
                _msg("user"),
                _msg("assistant", tool_calls=[{"id": "1"}]),
                _msg("tool"),
                _msg("assistant", tool_calls=None),
            ]
        )
    )
    assert sanitize_agent_history(complete) == 0
    assert len(complete.history.messages) == 4

    halted = SimpleNamespace(
        history=SimpleNamespace(
            messages=[
                _msg("user"),
                _msg("assistant", tool_calls=None),
                _msg("user"),
                _msg("assistant", tool_calls=[{"id": "2"}]),
                _msg("tool"),
            ]
        )
    )
    assert sanitize_agent_history(halted) == 3
    assert len(halted.history.messages) == 2
    assert halted.history.messages[-1].role == "assistant"


def test_runner_stop_drains_old_future_detaches_agent_and_clears_signal_on_resume(
    tmp_path, monkeypatch
):
    created_agents = []
    old_release = threading.Event()
    old_started = threading.Event()
    stop_was_set_during_drain = []
    from dandy.shared.cancellation import current_cancellation_token

    class FakeAgentExternalError(Exception):
        pass

    class FakeSessionStore:
        @classmethod
        def for_project(cls, root):
            return cls()

        def load(self, name):
            raise FakeAgentExternalError("empty")

        def save(self, name, snapshot):
            pass

    class ControlledAgent:
        def __init__(self, idx: int):
            self.idx = idx
            self.closed = False
            self.turns = []
            self.history = SimpleNamespace(messages=[])

        def turn(self, prompt, progress_callback=None, steering_provider=None):
            self.turns.append(prompt)
            active_token = current_cancellation_token()
            if self.idx == 0:
                old_started.set()
                old_release.wait(timeout=3.0)
                stop_was_set_during_drain.append(active_token.is_cancelled)
                raise FakeFlowError("Run stopped by user.")
            assert active_token.is_cancelled is False
            return SimpleNamespace(text=f"resumed ok: {prompt}")

        def save_session(self):
            return {}

        def close(self):
            self.closed = True

    class ThreadedFuture:
        def __init__(self, fn, *args, **kwargs):
            self._done = threading.Event()
            self._res = None
            self._err = None

            def _run():
                try:
                    self._res = fn(*args, **kwargs)
                except BaseException as exc:
                    self._err = exc
                finally:
                    self._done.set()

            threading.Thread(target=_run, daemon=True).start()

        def done(self):
            return self._done.is_set()

        def get_result(self):
            self._done.wait(timeout=5.0)
            if self._err is not None:
                raise self._err
            return self._res

    def fake_ide_coding_agent(project_root, **kwargs):
        agent = ControlledAgent(len(created_agents))
        created_agents.append(agent)
        return agent

    monkeypatch.setattr(agent_runner, "IdeCodingAgent", fake_ide_coding_agent)
    monkeypatch.setattr(agent_runner, "DandyFlowError", FakeFlowError)
    monkeypatch.setattr(agent_runner, "SessionStore", FakeSessionStore)
    monkeypatch.setattr(agent_runner, "AgentExternalError", FakeAgentExternalError)
    monkeypatch.setattr(agent_runner, "save_flight_recording", lambda *_a: None)
    monkeypatch.setattr(
        agent_runner, "dandy", SimpleNamespace(process_to_future=ThreadedFuture)
    )

    runner = DandyAgentRunner()

    run1 = runner.start("first task", working_directory=str(tmp_path), session_key="plan-9")
    run1_token = runner._run_tokens[run1]
    assert old_started.wait(timeout=2.0)

    runner.stop()
    assert run1_token.is_cancelled is True
    assert runner._active_agent is None

    run2 = runner.start("resumed task", working_directory=str(tmp_path), session_key="plan-9")
    run2_token = runner._run_tokens[run2]
    assert run1_token.is_cancelled is True
    assert run2_token.is_cancelled is False
    old_release.set()

    deadline = time.monotonic() + 5.0
    res2 = None
    while time.monotonic() < deadline and res2 is None:
        res2 = runner.poll(run2)
        if res2 is None:
            time.sleep(0.02)

    assert res2 is not None
    assert res2.success is True
    assert "resumed ok" in res2.output
    assert stop_was_set_during_drain == [True]
    assert len(created_agents) == 2
    assert created_agents[0].closed is True
    assert run2_token.is_cancelled is False


def test_ide_coding_agent_distinguishes_quick_vs_full_spec_instructions(tmp_path):
    from dandy.application.agent.session import session as dandy_session

    (tmp_path / "AGENTS.md").write_text(
        "# Project Rules\nALWAYS_VERIFY_FULL_MATRIX_MARKER\n", encoding="utf-8"
    )
    previous_root = dandy_session.project_base_path
    try:
        dandy_session.project_base_path = tmp_path
        quick_agent = IdeCodingAgent(tmp_path, execution_mode=EXECUTION_MODE_QUICK)
        full_agent = IdeCodingAgent(tmp_path, execution_mode=EXECUTION_MODE_FULL)
        try:
            assert str(quick_agent.bot.task).strip() == QUICK_AGENT_TASK
            assert str(full_agent.bot.task).strip() == AGENT_TASK

            quick_system = quick_agent.bot.llm.build_system_prompt()
            full_system = full_agent.bot.llm.build_system_prompt()
            assert "ALWAYS_VERIFY_FULL_MATRIX_MARKER" in quick_system
            assert "ALWAYS_VERIFY_FULL_MATRIX_MARKER" in full_system

            quick_guidelines_text = str(quick_agent.bot.build_guidelines())
            full_guidelines_text = str(full_agent.bot.build_guidelines())
            assert "Quick Spec Execution" in quick_guidelines_text
            assert "Full Spec Execution" not in quick_guidelines_text
            assert "Skip full-suite runs" in quick_guidelines_text
            assert "Smoke test whenever it is accessible" not in quick_guidelines_text
            assert "Full Spec Execution" in full_guidelines_text
            assert "Quick Spec Execution" not in full_guidelines_text
            assert "clean, disciplined, and proportional" in full_guidelines_text
            assert "Smoke test whenever it is accessible" not in full_guidelines_text
            assert "Sentinel" in full_guidelines_text
        finally:
            quick_agent.close()
            full_agent.close()
    finally:
        dandy_session.project_base_path = previous_root


def test_runner_reloads_agents_md_and_passes_execution_mode(
    tmp_path, monkeypatch
):
    from dandy_ide.application.planning_service import PlanningService
    from dandy_ide.domain.planning import SPEC_MODE_FULL, SPEC_MODE_QUICK

    recorded_modes: list[str] = []
    created_agents: list[object] = []

    class FakeAgentExternalError(Exception):
        pass

    class FakeSessionStore:
        @classmethod
        def for_project(cls, root):
            return cls()

        def load(self, name):
            raise FakeAgentExternalError("none")

        def save(self, name, snapshot):
            pass

    class FakeAgent:
        def __init__(self):
            self.reloaded = 0
            self.turn_count = 0

        def reload_agents_md(self):
            self.reloaded += 1

        def turn(self, prompt, progress_callback=None, steering_provider=None):
            self.turn_count += 1
            return SimpleNamespace(text="ok")

        def save_session(self):
            return {}

        def load_session(self, snapshot):
            pass

        def close(self):
            pass

    def fake_ide_coding_agent(project_root, **kwargs):
        recorded_modes.append(kwargs.get("execution_mode", "missing"))
        agent = FakeAgent()
        created_agents.append(agent)
        return agent

    def fake_process_to_future(fn, *args, **kwargs):
        return FakeFuture(result=fn(*args, **kwargs))

    monkeypatch.setattr(agent_runner, "IdeCodingAgent", fake_ide_coding_agent)
    monkeypatch.setattr(agent_runner, "SessionStore", FakeSessionStore)
    monkeypatch.setattr(agent_runner, "AgentExternalError", FakeAgentExternalError)
    monkeypatch.setattr(agent_runner, "save_flight_recording", lambda *_a: None)
    monkeypatch.setattr(
        agent_runner, "dandy", SimpleNamespace(process_to_future=fake_process_to_future)
    )

    runner = DandyAgentRunner()

    quick_run = runner.start(
        "quick change",
        working_directory=str(tmp_path),
        session_key="plan-q",
        execution_mode="quick",
    )
    assert runner.poll(quick_run).success is True
    assert recorded_modes == ["quick"]
    assert created_agents[0].reloaded == 1

    full_run = runner.start(
        "full change",
        working_directory=str(tmp_path),
        session_key="plan-f",
        execution_mode="full",
    )
    assert runner.poll(full_run).success is True
    assert recorded_modes == ["quick", "full"]
    assert created_agents[1].reloaded == 1

    dispatched: list[tuple[str, str]] = []

    class RecordingRunner:
        def start(
            self,
            prompt: str,
            working_directory: str = "",
            yolo: bool = True,
            session_key: str | None = None,
            execution_mode: str = "full",
        ) -> str:
            dispatched.append((execution_mode, prompt))
            return f"run-{len(dispatched)}"

        def poll(self, run_id: str):
            return None

        def drain_activity(self):
            return []

        def stop(self) -> None:
            pass

    class DummyBot:
        def start_zero_state(self, *a, **kw):
            return "z1"

        def start_plans_and_tasks(self, *a, **kw):
            return "p1"

        def start_plan_tasks(self, *a, **kw):
            return "t1"

        def start_discover_reply(self, *a, **kw):
            return "d1"

        def start_discover_title(self, *a, **kw):
            return "dt1"

        def start_classify_spec(self, *a, **kw):
            return "c1"

        def start_validate_criteria(self, *a, **kw):
            return "v1"

        def poll(self, job_id: str):
            return None

    planning = PlanningService(RecordingRunner(), DummyBot())
    quick_spec = planning.create_spec("Fix typo", str(tmp_path), mode=SPEC_MODE_QUICK)
    quick_plan = quick_spec.active_plans[0]
    quick_task = quick_plan.active_tasks[0]
    planning._launch_task(quick_spec, quick_plan, quick_task, str(tmp_path))

    full_spec = planning.create_spec("Build subsystem", str(tmp_path), mode=SPEC_MODE_FULL)
    full_spec.complete_zero_state(["current layout"])
    full_spec.add_criterion("Passes end-to-end")
    full_plan = full_spec.add_plan("Core", "Implement subsystem")
    full_task = full_plan.add_task("Implement core service")
    planning._launch_task(full_spec, full_plan, full_task, str(tmp_path))

    assert dispatched[0][0] == "quick"
    assert "Quick Spec execution rules:" in dispatched[0][1]
    assert dispatched[1][0] == "full"
    assert "Full Spec execution rules:" in dispatched[1][1]


def test_spec_questions_prompt_enforces_undiscoverable_only_followup_bar() -> None:
    from dandy_ide.infrastructure.intelligence.prompts import spec_questions_prompt

    prompt = spec_questions_prompt(
        snapshot="Project: demo",
        end_state="Export workspace reports",
        zero_state=["Reports live in export.py"],
        existing_questions=[
            ("Which export format?", "CSV with custom delimiter"),
        ],
        is_followup=True,
    )
    rendered = prompt.to_str()
    assert "just answered the clarifying questions above" in rendered
    assert "Default to `[]`" in rendered
    assert "IMPOSSIBLE to discover" in rendered
    assert "Q: Which export format? -> A: CSV with custom delimiter" in rendered


def test_halted_agent_sanitizes_and_saves_session_and_close_waits_for_flush(
    tmp_path, monkeypatch
):
    saved_sessions: list[tuple[str, object]] = []
    turn_started = threading.Event()
    allow_unwind = threading.Event()

    class FakeFlowError(Exception):
        pass

    class FakeAgentExternalError(Exception):
        pass

    class FakeSessionStore:
        @classmethod
        def for_project(cls, root):
            return cls()

        def load(self, name):
            raise FakeAgentExternalError("none")

        def save(self, name, snapshot):
            saved_sessions.append((name, snapshot))

    class HaltedAgent:
        def __init__(self):
            self.closed = False
            self.history = SimpleNamespace(
                messages=[
                    SimpleNamespace(role="user", content="do work", tool_calls=None),
                    SimpleNamespace(role="assistant", content="step 1", tool_calls=None),
                    SimpleNamespace(role="assistant", content="", tool_calls=["partial"]),
                    SimpleNamespace(role="tool", content="unfinished", tool_calls=None),
                ]
            )

        def turn(self, prompt, progress_callback=None, steering_provider=None):
            turn_started.set()
            allow_unwind.wait(timeout=3.0)
            raise FakeFlowError("Run stopped by user.")

        def save_session(self):
            return {"count": len(self.history.messages)}

        def close(self):
            self.closed = True

    class ThreadedFuture:
        def __init__(self, fn, *args, **kwargs):
            self._done = threading.Event()
            self._res = None
            self._err = None

            def _run():
                try:
                    self._res = fn(*args, **kwargs)
                except BaseException as exc:
                    self._err = exc
                finally:
                    self._done.set()

            threading.Thread(target=_run, daemon=True).start()

        def done(self):
            return self._done.is_set()

        def get_result(self):
            self._done.wait(timeout=5.0)
            if self._err is not None:
                raise self._err
            return self._res

    created: list[HaltedAgent] = []

    def fake_coding_agent(project_root, **kwargs):
        agent = HaltedAgent()
        created.append(agent)
        return agent

    monkeypatch.setattr(agent_runner, "IdeCodingAgent", fake_coding_agent)
    monkeypatch.setattr(agent_runner, "DandyFlowError", FakeFlowError)
    monkeypatch.setattr(agent_runner, "SessionStore", FakeSessionStore)
    monkeypatch.setattr(agent_runner, "AgentExternalError", FakeAgentExternalError)
    monkeypatch.setattr(agent_runner, "save_flight_recording", lambda *_a: None)
    monkeypatch.setattr(
        agent_runner, "dandy", SimpleNamespace(process_to_future=ThreadedFuture)
    )

    runner = DandyAgentRunner()
    runner.start("implement feature", working_directory=str(tmp_path), session_key="plan-42")
    assert turn_started.wait(timeout=2.0)

    threading.Timer(0.1, allow_unwind.set).start()
    runner.close(wait_timeout=2.0)

    assert saved_sessions == [("ide-plan-42", {"count": 2})]
    assert created[0].closed is True
    assert runner.has_pending_workers is False


def test_bot_runner_close_cancels_futures_and_closes_active_agents():
    from dandy_ide.infrastructure.intelligence.bot_runner import DandyBotRunner

    class CancellableFuture:
        def __init__(self, *, done_after_cancel: bool = True):
            self.cancelled_called = False
            self._done = False
            self._done_after_cancel = done_after_cancel

        def cancel(self):
            self.cancelled_called = True
            if self._done_after_cancel:
                self._done = True
            return self._done_after_cancel

        def done(self):
            return self._done

    class FakeActiveAgent:
        def __init__(self):
            self.closed = False

        def close(self):
            self.closed = True

    runner = DandyBotRunner()
    f1 = CancellableFuture(done_after_cancel=True)
    f2 = CancellableFuture(done_after_cancel=False)
    agent = FakeActiveAgent()
    runner._futures["j1"] = ("discover", f1)
    runner._futures["j2"] = ("task_scout", f2)
    runner._register_active_agent(agent)

    runner.close(wait_timeout=0.05)

    assert f1.cancelled_called is True
    assert f2.cancelled_called is True
    assert agent.closed is True
    assert runner.has_pending_workers is True

