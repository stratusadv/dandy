from pathlib import Path
from types import SimpleNamespace

from dandy_ide.domain.agent import GeneratedPlanDraft, GeneratedSpecDraft
from dandy_ide.infrastructure.intelligence.agents import IdeDiscoverAgent
from dandy_ide.infrastructure.intelligence.bot_runner import (
    DandyBotRunner,
    extract_bot_result,
)
from dandy_ide.infrastructure.intelligence.tools.scope import (
    build_read_only_tools,
    is_read_only_tool,
)
from dandy_ide.infrastructure.intelligence.tools.workspace_tools import (
    build_workspace_draft_tools,
)

FORBIDDEN_MUTATING_TOOL_NAMES = {
    "write_file",
    "edit_file",
    "delete_file",
    "create_directory",
    "search_and_replace",
    "run_command",
    "kill_job",
    "run_tests",
    "browser",
    "job_output",
}

EXPECTED_READ_ONLY_TOOL_NAMES = {
    "list_directory",
    "read_file",
    "search_files",
    "git_status",
    "git_diff",
    "git_log",
    "git_show",
    "web_fetch",
    "create_spec",
    "create_plan",
}


def test_discover_tools_are_strictly_read_only_plus_draft_tools(tmp_path: Path) -> None:
    spec_sink: list[GeneratedSpecDraft] = []
    plan_sink: list[GeneratedPlanDraft] = []

    tools = build_read_only_tools(
        include_web=True,
        vision_enabled=False,
        audio_enabled=False,
    )
    tools.extend(build_workspace_draft_tools(spec_sink, plan_sink))
    tool_names = {tool.name for tool in tools}

    assert EXPECTED_READ_ONLY_TOOL_NAMES.issubset(tool_names)
    assert tool_names.isdisjoint(FORBIDDEN_MUTATING_TOOL_NAMES)
    for tool in tools:
        assert is_read_only_tool(tool)


def test_workspace_draft_tools_validate_and_record_spec_and_plan_drafts() -> None:
    spec_sink: list[GeneratedSpecDraft] = []
    plan_sink: list[GeneratedPlanDraft] = []

    create_spec_cls, create_plan_cls = build_workspace_draft_tools(
        spec_sink, plan_sink
    )
    spec_tool = create_spec_cls()
    plan_tool = create_plan_cls()

    spec_schema = spec_tool.to_function_dict()
    plan_schema = plan_tool.to_function_dict()
    assert spec_schema["function"]["name"] == "create_spec"
    assert plan_schema["function"]["name"] == "create_plan"

    assert "Error" in spec_tool.handle(end_state="   ")
    assert "Error" in plan_tool.handle(name="   ", planned_state="anything")
    assert spec_sink == []
    assert plan_sink == []

    spec_reply = spec_tool.handle(
        end_state="Add OAuth2 PKCE login",
        criteria=["Login succeeds", "Invalid state rejected"],
        name="OAuth2 PKCE Login",
        mode="quick",
        context="Use S256 verifier in auth/pkce.py and store state in session.",
        zero_state=["auth/session.py already stores per-request tokens."],
        files=["auth/pkce.py", "auth/session.py"],
        suggested_tests=["tests/test_auth.py"],
    )
    plan_reply = plan_tool.handle(
        name="PKCE Flow",
        planned_state="Browser redirect exchanges code for token",
        tasks=["Generate code verifier", "Exchange authorization code"],
    )
    assert "Queued Specification" in spec_reply
    assert "with discovery context" in spec_reply
    assert "Queued Plan" in plan_reply
    assert spec_sink == [
        GeneratedSpecDraft(
            end_state="Add OAuth2 PKCE login",
            criteria=("Login succeeds", "Invalid state rejected"),
            name="OAuth2 PKCE Login",
            mode="quick",
            context="Use S256 verifier in auth/pkce.py and store state in session.",
            zero_state=("auth/session.py already stores per-request tokens.",),
            files=("auth/pkce.py", "auth/session.py"),
            suggested_tests=("tests/test_auth.py",),
        )
    ]
    assert plan_sink == [
        GeneratedPlanDraft(
            name="PKCE Flow",
            planned_state="Browser redirect exchanges code for token",
            tasks=("Generate code verifier", "Exchange authorization code"),
        )
    ]


def test_ide_discover_agent_constructs_with_only_read_only_tools(
    tmp_path: Path,
) -> None:
    spec_sink: list[GeneratedSpecDraft] = []
    plan_sink: list[GeneratedPlanDraft] = []

    agent = IdeDiscoverAgent(
        tmp_path,
        spec_sink=spec_sink,
        plan_sink=plan_sink,
    )
    registered_tools = getattr(agent, "tools", ())
    registered_names = {
        getattr(tool, "name", "") for tool in registered_tools
    }
    assert EXPECTED_READ_ONLY_TOOL_NAMES.issubset(registered_names)
    assert registered_names.isdisjoint(FORBIDDEN_MUTATING_TOOL_NAMES)

    bot = getattr(agent, "bot")
    guidelines_text = bot.build_guidelines().to_str()
    assert "basic, targeted research" in guidelines_text.lower()
    assert "user directs the investigation" in guidelines_text.lower()
    assert "same branch" in guidelines_text.lower()
    assert "no user is available" not in guidelines_text.lower()
    assert "work autonomously to completion" not in guidelines_text.lower()
    assert "basic, targeted read-only research" in str(bot.task).lower()


def test_dandy_bot_runner_extracts_agentic_discover_tuple_and_drains_beats() -> None:
    spec_draft = GeneratedSpecDraft("Ship caching", ("Cache hit rate > 90%",))
    plan_draft = GeneratedPlanDraft("LRU Cache", "Bounded cache", ("Add LRU store",))
    result = extract_bot_result(
        "discover",
        (SimpleNamespace(text="Checked [main.py](ide://file/main.py#L10)."), (spec_draft,), (plan_draft,)),
    )
    assert result.success is True
    assert result.kind == "discover"
    assert "main.py" in result.reply
    assert result.specs == (spec_draft,)
    assert result.plans == (plan_draft,)

    runner = DandyBotRunner()
    runner._activity.put(
        SimpleNamespace(label="Reading", description="main.py", kind="tool")
    )
    beats = runner.drain_activity()
    assert len(beats) == 1
    assert beats[0].label == "Reading"
    assert beats[0].description == "main.py"

    title_result = extract_bot_result(
        "discover_title",
        SimpleNamespace(title='  "Review webhook deduplication strategy and retry backoff."  '),
    )
    assert title_result.success is True
    assert title_result.kind == "discover_title"
    assert title_result.reply == "Review webhook deduplication strategy and retry backoff"


def test_discover_ide_inspection_and_action_tools_review_state_and_queue_actions(
    tmp_path: Path,
) -> None:
    from dandy_ide.domain.agent import DiscoverWorkspaceAction
    from dandy_ide.infrastructure.intelligence.tools.ide_tools import (
        build_ide_action_tools,
        build_ide_inspection_tools,
    )

    snapshot = {
        "project": {
            "name": "demo-app",
            "root": str(tmp_path),
            "git_branch": "feat/auth",
            "is_git_repo": True,
            "ahead": 1,
            "behind": 0,
            "dirty_change_count": 2,
            "changed_files": [
                {"path": "auth.py", "status": "M", "scope": "unstaged"},
            ],
        },
        "workspace": {
            "active_panel": "discover",
            "open_file": "auth.py",
            "explorer_mode": "files",
            "agent_running": True,
            "active_task": {"plan_name": "Token Plan", "instructions": "Rotate keys"},
            "queued_task_count": 1,
            "active_worker_count": 2,
            "selected_spec_id": "spec-1",
            "selected_plan_id": "plan-1",
            "open_spec_count": 1,
            "completed_spec_count": 0,
            "archived_spec_count": 0,
            "unanswered_question_count": 1,
            "unacknowledged_deviation_count": 1,
        },
        "specs": [
            {
                "id": "spec-1",
                "name": "Auth Hardening",
                "title": "Auth Hardening",
                "kind": "full",
                "status": "in_progress",
                "status_label": "In Progress",
                "archived": False,
                "selected": True,
                "end_state": "Enforce rotating refresh tokens.",
                "context": "Agreed to store hashed token families.",
                "zero_state": ["JWT middleware already exists."],
                "validating_criteria": False,
                "can_validate_criteria": False,
                "unanswered_question_count": 1,
                "unacknowledged_deviation_count": 1,
                "criteria": [
                    {"index": 0, "text": "Tokens rotate on refresh", "validated": True},
                    {"index": 1, "text": "Reuse revokes family", "validated": False},
                ],
                "questions": [
                    {
                        "id": "q-1",
                        "question": "Token TTL?",
                        "context": "",
                        "options": ["7d", "30d"],
                        "answered": False,
                        "answer": "",
                    }
                ],
                "plans": [
                    {
                        "id": "plan-1",
                        "name": "Token Plan",
                        "planned_state": "Implement token rotation",
                        "status": "in_progress",
                        "status_label": "In Progress",
                        "archived": False,
                        "verifying": False,
                        "checkpoint_sha": "abc123456789",
                        "sentinel_summary": "12 passed",
                        "approval_countdown": 0.0,
                        "steering_notes": ["Keep backwards compat"],
                        "completed_task_count": 1,
                        "active_task_count": 2,
                        "unacknowledged_deviation_count": 1,
                        "tasks": [
                            {
                                "id": "task-1",
                                "instructions": "Rotate keys",
                                "status": "complete",
                                "status_label": "Complete",
                                "archived": False,
                                "output": "Implemented rotation helper.",
                                "deviations": [
                                    {
                                        "id": "dev-1",
                                        "summary": "Used sha256 instead of blake2b",
                                        "acknowledged": False,
                                    }
                                ],
                            }
                        ],
                    }
                ],
            }
        ],
        "console": [
            {
                "timestamp": "12:00:00",
                "kind": "task",
                "source": "Token Plan",
                "message": "Completed: Rotate keys",
            }
        ],
    }

    get_status_cls, list_specs_cls, inspect_spec_cls, inspect_plan_cls = (
        build_ide_inspection_tools(snapshot)
    )
    status_out = get_status_cls().handle()
    assert "feat/auth" in status_out
    assert "Rotate keys" in status_out
    assert "Completed: Rotate keys" in status_out

    list_out = list_specs_cls().handle()
    assert "Auth Hardening" in list_out
    assert "Criteria 1/2" in list_out
    assert "1Q" in list_out

    spec_out = inspect_spec_cls().handle("auth")
    assert "Enforce rotating refresh tokens." in spec_out
    assert "Agreed to store hashed token families." in spec_out
    assert "[x] (0) Tokens rotate on refresh" in spec_out
    assert "[ ] (1) Reuse revokes family" in spec_out
    assert "Token TTL?" in spec_out

    plan_out = inspect_plan_cls().handle("Token Plan")
    assert "Implement token rotation" in plan_out
    assert "Keep backwards compat" in plan_out
    assert "Used sha256 instead of blake2b" in plan_out

    action_sink: list[DiscoverWorkspaceAction] = []
    update_spec_cls, manage_plan_cls, trigger_action_cls = build_ide_action_tools(
        action_sink, snapshot
    )
    assert "Queued update" in update_spec_cls().handle(
        spec_id="Auth Hardening", add_criteria=["Audit log recorded"]
    )
    assert "Queued 'update'" in manage_plan_cls().handle(
        plan_id="Token Plan", steer_note="Add migration test"
    )
    assert "Queued IDE action" in trigger_action_cls().handle(
        action="answer_question",
        spec_id="spec-1",
        question_id="q-1",
        answer="7d",
    )
    assert "Error" in trigger_action_cls().handle(action="drop_database")
    assert len(action_sink) == 3
    assert action_sink[0].spec_id == "spec-1"
    assert action_sink[0].add_criteria == ("Audit log recorded",)
    assert action_sink[1].plan_id == "plan-1"
    assert action_sink[1].steer_note == "Add migration test"
    assert action_sink[2].action == "answer_question"

    agent = IdeDiscoverAgent(
        tmp_path,
        spec_sink=[],
        plan_sink=[],
        action_sink=action_sink,
        ide_snapshot=snapshot,
    )
    registered_names = {getattr(tool, "name", "") for tool in getattr(agent, "tools", ())}
    assert {
        "get_ide_status",
        "list_specs",
        "inspect_spec",
        "inspect_plan",
        "update_spec",
        "manage_plan",
        "trigger_ide_action",
    }.issubset(registered_names)
    assert registered_names.isdisjoint(FORBIDDEN_MUTATING_TOOL_NAMES)

    extracted = extract_bot_result(
        "discover",
        (SimpleNamespace(text="Done."), (), (), tuple(action_sink)),
    )
    assert extracted.success is True
    assert len(extracted.actions) == 3
