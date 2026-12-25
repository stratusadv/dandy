from pathlib import Path
from types import SimpleNamespace

from dandy_ide.domain.agent import GeneratedPlanDraft
from dandy_ide.infrastructure.intelligence.agents import IdeValidatorAgent
from dandy_ide.infrastructure.intelligence.bot_runner import (
    DandyBotRunner,
    extract_bot_result,
)
from dandy_ide.infrastructure.intelligence.tools.validation_tools import (
    build_validation_report_tools,
    build_validator_tools,
)

FORBIDDEN_VALIDATOR_TOOL_NAMES = {
    "write_file",
    "edit_file",
    "delete_file",
    "create_directory",
    "search_and_replace",
    "run_command",
    "kill_job",
    "browser",
    "web_fetch",
    "job_output",
}

EXPECTED_VALIDATOR_TOOL_NAMES = {
    "list_directory",
    "read_file",
    "search_files",
    "git_status",
    "git_diff",
    "git_log",
    "git_show",
    "run_tests",
    "mark_criterion_verified",
    "propose_follow_up_plan",
}


def test_validator_tools_include_read_only_run_tests_and_report_tools_only(
    tmp_path: Path,
) -> None:
    verified_sink: list[int] = []
    plan_sink: list[GeneratedPlanDraft] = []

    tools = build_validator_tools(
        vision_enabled=False,
        criteria_count=3,
        verified_sink=verified_sink,
        plan_sink=plan_sink,
    )
    tool_names = {tool.name for tool in tools}

    assert EXPECTED_VALIDATOR_TOOL_NAMES.issubset(tool_names)
    assert tool_names.isdisjoint(FORBIDDEN_VALIDATOR_TOOL_NAMES)

    assert "view_image" not in tool_names
    vision_tools = build_validator_tools(
        vision_enabled=True,
        criteria_count=3,
        verified_sink=verified_sink,
        plan_sink=plan_sink,
    )
    assert "view_image" in {tool.name for tool in vision_tools}


def test_validator_run_tests_rejects_custom_command_overrides() -> None:
    tools = build_validator_tools(
        vision_enabled=False,
        criteria_count=1,
        verified_sink=[],
        plan_sink=[],
    )
    run_tests_entry = next(tool for tool in tools if tool.name == "run_tests")
    run_tests_tool = run_tests_entry() if isinstance(run_tests_entry, type) else run_tests_entry

    blocked = run_tests_tool.handle(command="rm -rf /tmp/fake")
    assert "Error" in blocked
    assert "command" in blocked


def test_validation_report_tools_validate_bounds_evidence_and_plans() -> None:
    verified_sink: list[int] = []
    plan_sink: list[GeneratedPlanDraft] = []
    evidence_sink: dict[int, str] = {}

    verify_cls, propose_cls = build_validation_report_tools(
        criteria_count=2,
        verified_sink=verified_sink,
        plan_sink=plan_sink,
        evidence_sink=evidence_sink,
    )
    verify_tool = verify_cls()
    propose_tool = propose_cls()

    assert verify_tool.to_function_dict()["function"]["name"] == "mark_criterion_verified"
    assert propose_tool.to_function_dict()["function"]["name"] == "propose_follow_up_plan"

    assert "Error" in verify_tool.handle(index=True, evidence="Checked")
    assert "Error" in verify_tool.handle(index=-1, evidence="Checked")
    assert "Error" in verify_tool.handle(index=2, evidence="Checked")
    assert "Error" in verify_tool.handle(index=0, evidence="   ")
    assert verified_sink == []

    assert "Recorded" in verify_tool.handle(index=1, evidence="tests/test_api.py passes")
    assert "already recorded" in verify_tool.handle(index=1, evidence="Re-checked")
    assert "Recorded" in verify_tool.handle(index=0, evidence="Verified in git diff")
    assert verified_sink == [0, 1]
    assert evidence_sink[0] == "Verified in git diff"
    assert evidence_sink[1] == "Re-checked"

    assert "Error" in propose_tool.handle(name="   ", planned_state="anything")
    assert plan_sink == []
    reply = propose_tool.handle(
        name="Finish Metrics",
        planned_state="Expose /metrics endpoint",
        tasks=["Add route", "  ", "Add unit test"],
    )
    assert "Queued follow-up plan" in reply
    assert plan_sink == [
        GeneratedPlanDraft(
            name="Finish Metrics",
            planned_state="Expose /metrics endpoint",
            tasks=("Add route", "Add unit test"),
        )
    ]


def test_ide_validator_agent_registers_expected_tools_and_guidelines(
    tmp_path: Path,
) -> None:
    agent = IdeValidatorAgent(
        tmp_path,
        criteria_count=2,
        verified_sink=[],
        plan_sink=[],
    )
    registered_names = {
        getattr(tool, "name", "") for tool in getattr(agent, "tools", ())
    }
    assert EXPECTED_VALIDATOR_TOOL_NAMES.issubset(registered_names)
    assert registered_names.isdisjoint(FORBIDDEN_VALIDATOR_TOOL_NAMES)

    bot = getattr(agent, "bot")
    guidelines_text = bot.build_guidelines().to_str().lower()
    assert "mark_criterion_verified" in guidelines_text
    assert "propose_follow_up_plan" in guidelines_text
    assert "run_tests" in guidelines_text
    assert "cannot modify project files" in guidelines_text
    assert "same branch" in guidelines_text
    assert "unrelated" in guidelines_text


def test_dandy_bot_runner_extracts_agentic_validation_tuple_and_legacy_intel(
    tmp_path: Path,
    monkeypatch,
) -> None:
    plan_draft = GeneratedPlanDraft("Add Missing Test", "Test exists", ("Write test",))
    tuple_result = extract_bot_result(
        "validate_criteria",
        (SimpleNamespace(text="Criterion 0 verified; 1 missing test."), (True, 0, 0), (plan_draft,)),
    )
    assert tuple_result.success is True
    assert tuple_result.kind == "validate_criteria"
    assert tuple_result.validated_criteria == (0,)
    assert tuple_result.plans == (plan_draft,)
    assert "Criterion 0 verified" in tuple_result.reply

    legacy_result = extract_bot_result(
        "validate_criteria",
        SimpleNamespace(
            validated_criteria=[1, 0, False, 1],
            follow_up_plans=[],
        ),
    )
    assert legacy_result.success is True
    assert legacy_result.validated_criteria == (0, 1)
    assert legacy_result.plans == ()

    captured_prompt: list[str] = []

    class _StubAgent:
        def __init__(self, verified_sink: list[int], plan_sink: list[GeneratedPlanDraft]) -> None:
            self._verified_sink = verified_sink
            self._plan_sink = plan_sink

        def turn(self, prompt: str, progress_callback=None) -> object:
            captured_prompt.append(prompt)
            if progress_callback is not None:
                progress_callback(
                    SimpleNamespace(label="Running Tests", description="test", kind="tool")
                )
            self._verified_sink.append(0)
            self._plan_sink.append(plan_draft)
            return SimpleNamespace(text="Checked diff and tests.")

    def _fake_validator_agent(
        project_root,
        *,
        criteria_count,
        verified_sink,
        plan_sink,
        evidence_sink=None,
        config_name=None,
        max_tool_rounds=None,
    ):
        assert criteria_count == 2
        assert project_root == tmp_path
        from dandy.shared.context import current_project_base_path

        assert current_project_base_path() == tmp_path
        return _StubAgent(verified_sink, plan_sink)

    monkeypatch.setattr(
        "dandy_ide.infrastructure.intelligence.bot_runner.IdeValidatorAgent",
        _fake_validator_agent,
    )
    runner = DandyBotRunner()
    output, verified, plans = runner._run_validate_criteria(
        tmp_path,
        "Ship validated feature",
        ["Endpoint returns 200", "Unit test added"],
        ["Initial Plan"],
    )
    assert output.text == "Checked diff and tests."
    assert verified == (0,)
    assert plans == (plan_draft,)
    prompt_text = str(captured_prompt[0])
    assert "Endpoint returns 200" in prompt_text
    assert "mark_criterion_verified" in prompt_text
    assert len(runner.drain_activity()) == 1

    captured_prompt.clear()
    runner._run_validate_criteria(
        tmp_path,
        "Ship validated feature",
        ["Endpoint returns 200", "Unit test added"],
        ["Initial Plan", "Follow-Up Plan"],
        completed_criteria=[0],
    )
    reval_prompt = str(captured_prompt[0])
    assert "[0] [ALREADY VERIFIED] Endpoint returns 200" in reval_prompt
    assert "[1] [OUTSTANDING] Unit test added" in reval_prompt


def test_dandy_bot_runner_extracts_spec_classification_result() -> None:
    quick_res = extract_bot_result(
        "classify_spec",
        SimpleNamespace(
            is_quick=True,
            spec_name='  "Rename Compact Changes Footer."  ',
            reason="  Single-file copy tweak with zero risk. ",
        ),
    )
    assert quick_res.success is True
    assert quick_res.kind == "classify_spec"
    assert quick_res.is_quick is True
    assert quick_res.spec_name == "Rename Compact Changes Footer"
    assert quick_res.classification_reason == "Single-file copy tweak with zero risk."

    invalid_res = extract_bot_result(
        "classify_spec",
        SimpleNamespace(is_quick="yes", spec_name="", reason=""),
    )
    assert invalid_res.success is False
    assert invalid_res.is_quick is False
