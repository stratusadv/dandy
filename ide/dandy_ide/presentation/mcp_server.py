import os

# verified-live: PYGAME_HIDE_SUPPORT_PROMPT must be set before importing pygame so stdio stays valid JSON-RPC.
os.environ.setdefault('PYGAME_HIDE_SUPPORT_PROMPT', '1')

import argparse
import contextlib
from datetime import datetime
from pathlib import Path

# Dynamic seam: FastMCP tool handlers return heterogeneous JSON-serializable dicts and MCP content blocks.
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.utilities.types import Image

from dandy_ide.application.ide_service import IdeService
from dandy_ide.domain.exceptions import PathOutsideRootUsageError
from dandy_ide.domain.explorer import EXPLORE_MODE_CHANGES
from dandy_ide.domain.planning import parse_status
from dandy_ide.domain.theme import DEFAULT_THEME
from dandy_ide.infrastructure.connection_monitor import DefaultConnectionMonitor
from dandy_ide.infrastructure.intelligence import (
    DandyAgentRunner,
    DandyBotRunner,
    ensure_dandy_environment,
)
from dandy_ide.infrastructure.file_repository import FileDocumentRepository
from dandy_ide.infrastructure.file_tree import DiskFileTreeRepository
from dandy_ide.infrastructure.git_code_repository import GitCodeRepository
from dandy_ide.infrastructure.icons import default_icon_library
from dandy_ide.infrastructure.icons.sheet import render_icon_sheet
from dandy_ide.infrastructure.image_repository import FileImageRepository
from dandy_ide.infrastructure.screenshot import capture_workspace
from dandy_ide.infrastructure.system_stats import ProcStatsRepository

DEFAULT_SCREENSHOT_DIR = Path('screenshots')


def _default_mcp_service(project_root: Path) -> IdeService:
    ensure_dandy_environment()
    return IdeService(
        project_root=project_root,
        stats_repository=ProcStatsRepository(),
        tree_repository=DiskFileTreeRepository(),
        document_repository=FileDocumentRepository(),
        agent_runner=DandyAgentRunner(),
        bot_runner=DandyBotRunner(),
        code_repository=GitCodeRepository(project_root),
        image_repository=FileImageRepository(),
        connection_monitor=DefaultConnectionMonitor(probe_network=False),
        theme=DEFAULT_THEME,
    )


_MIN_SCREENSHOT_DIMENSION = 320
_MAX_SCREENSHOT_DIMENSION = 4096
_BLOCKED_MCP_PALETTE_PREFIXES: tuple[str, ...] = ('project_switch:',)
_BLOCKED_MCP_PALETTE_IDS: frozenset[str] = frozenset({'git_push_force_with_lease'})


def build_server(
    service: IdeService | None = None,
    screenshot_dir: Path | None = None,
    project_root: Path | None = None,
    *,
    read_only: bool = False,
) -> MCPServer:
    root = (project_root if project_root is not None else Path.cwd()).resolve()
    ide = service if service is not None else _default_mcp_service(root)
    shots = (
        screenshot_dir if screenshot_dir is not None else root / DEFAULT_SCREENSHOT_DIR
    ).resolve()

    server = MCPServer('dandy-ide')

    def _require_writable(action_name: str) -> None:
        if read_only:
            error_message = (
                f'MCP server is running in --read-only mode; "{action_name}" is disabled'
            )
            raise PermissionError(error_message)

    def _safe_screenshot_path(path: str | None) -> Path:
        if path is None:
            stamp = datetime.now().astimezone().strftime('%Y%m%d-%H%M%S')
            return shots / f'ide-{stamp}.png'
        candidate = Path(path)
        raw_target = candidate if candidate.is_absolute() else (root / candidate)
        if raw_target.is_symlink():
            error_message = f'refusing to overwrite symlink screenshot path: {path}'
            raise PathOutsideRootUsageError(error_message)
        target = raw_target.resolve()
        if not target.is_relative_to(shots) and not target.is_relative_to(root):
            error_message = f'screenshot path outside project root: {path}'
            raise PathOutsideRootUsageError(error_message)
        if target.suffix.lower() != '.png':
            error_message = f'screenshot path must end with .png: {path}'
            raise PathOutsideRootUsageError(error_message)
        return target

    @server.resource('ide://state')
    def ide_state_resource() -> dict[str, Any]:
        return ide.snapshot()

    @server.tool(
        description='Return the current Dandy IDE snapshot (project, panels, planning, overlays, stats).'
    )
    def ide_state() -> dict[str, Any]:
        return ide.snapshot()

    @server.tool(description='Switch active panel: explore, discover, or spec.')
    def switch_panel(panel: str) -> dict[str, Any]:
        ide.select_panel(panel)
        return ide.snapshot()

    @server.tool(description='Advance async AI bot/agent workers and animations by dt seconds.')
    def tick(dt: float = 0.25) -> dict[str, Any]:
        ide.tick(dt)
        return ide.snapshot()

    @server.tool(description='Inspect LLM connection status, models, skills, and MCP servers.')
    def connection_status() -> dict[str, Any]:
        info = ide.refresh_connection()
        return {
            'status': info.status.value,
            'label': info.label,
            'provider': info.provider,
            'host': info.host,
            'models': dict(info.models),
            'skills': list(info.skills),
            'mcp_servers': list(info.mcp_servers),
            'detail': info.detail,
        }

    @server.tool(description='List visible file tree rows in the Explore panel.')
    def explorer_tree(search: str | None = None) -> list[dict[str, Any]]:
        if search is not None:
            ide.explorer.set_search(search)
        return [
            {
                'name': node.name,
                'path': node.path,
                'is_dir': node.is_dir,
                'icon': node.icon_kind,
                'depth': depth,
            }
            for node, depth in ide.explorer.explorer.visible_rows()
        ]

    @server.tool(
        description='Open a project file in the Explore code viewer (confined to project root).'
    )
    def explorer_open_file(path: str) -> dict[str, Any]:
        target = (Path(ide.project.root) / path).resolve()
        if not target.is_relative_to(Path(ide.project.root).resolve()):
            error_message = f'path outside project root: {path}'
            raise PathOutsideRootUsageError(error_message)
        ok = ide.explorer_open_file(str(target))
        image_preview = ide.explorer.explorer.image_preview
        return {
            'opened': ok,
            'selected_file': ide.explorer.explorer.selected_file,
            'language': ide.explorer.explorer.language,
            'lines': len(ide.explorer.explorer.lines),
            'unavailable_file': ide.explorer.explorer.unavailable_file,
            'is_image': image_preview is not None,
            'image': image_preview.to_dict() if image_preview is not None else None,
        }

    @server.tool(
        description="Switch Explore panel mode between 'files' and 'changes' (git changes)."
    )
    def explorer_set_mode(mode: str) -> dict[str, Any]:
        chosen = ide.explorer_set_mode(mode)
        return {'mode': chosen, 'state': ide.snapshot()}

    @server.tool(description='List git changes (staged, unstaged, untracked) in the Explore panel.')
    def explorer_git_changes(search: str | None = None, refresh: bool = True) -> dict[str, Any]:
        if refresh:
            ide.explorer_refresh_git_changes()
        if search is not None:
            ide.explorer.explorer.git_changes.set_search(search)
        changes = ide.explorer.explorer.git_changes
        selected = changes.selected_item()
        return {
            'is_git_repo': changes.is_git_repo,
            'branch': ide.project.git_branch,
            'total': len(changes.items),
            'selected_key': selected.key if selected is not None else None,
            'changes': [
                {
                    'key': change_item.key,
                    'path': change_item.path,
                    'scope': change_item.scope,
                    'status_code': change_item.status_code,
                    'status_label': change_item.status_label,
                    'original_path': change_item.original_path,
                }
                for change_item in changes.filtered_items()
            ],
        }

    @server.tool(
        description="Select a git change by key ('scope:path') or path and inspect its diff in Explore."
    )
    def explorer_open_change(key: str, show_diff: bool = True) -> dict[str, Any]:
        ide.select_panel('explore')
        ide.explorer.explorer.git_changes.show_diff = show_diff
        ide.explorer_set_mode(EXPLORE_MODE_CHANGES)
        opened = ide.explorer_select_change(key)
        changes = ide.explorer.explorer.git_changes
        selected = changes.selected_item()
        parsed_diff = changes.active_diff
        return {
            'opened': opened,
            'selected_key': selected.key if selected is not None else None,
            'path': selected.path if selected is not None else None,
            'scope': selected.scope if selected is not None else None,
            'show_diff': changes.show_diff,
            'language': changes.diff_language,
            'additions': parsed_diff.additions,
            'deletions': parsed_diff.deletions,
            'hunks': len(parsed_diff.hunk_indices),
            'line_count': len(parsed_diff.lines),
            'is_binary': parsed_diff.is_binary,
        }

    @server.tool(description='Resize the Explore file tree to a specific pixel width (160..540).')
    def explorer_set_tree_width(width: int) -> dict[str, Any]:
        actual = ide.explorer_set_tree_width(width)
        return {'tree_width': actual}

    @server.tool(description='Scroll the Explore viewer smoothly by delta lines.')
    def explorer_scroll(delta: float) -> dict[str, Any]:
        ide.explorer.scroll_content(delta, animated=False)
        return {'scroll': ide.explorer.explorer.active_scroll_offset}

    @server.tool(description='List all specifications in the active project.')
    def list_specs() -> list[dict[str, Any]]:
        return [spec.to_dict() for spec in ide.planning.library.specifications]

    @server.tool(
        description='Create a new Specification with an End State (and optional name) and kick off AI Zero State discovery.'
    )
    def create_spec(end_state: str, name: str = '') -> dict[str, Any]:
        spec = ide.create_spec(end_state, name=name)
        return spec.to_dict()

    @server.tool(
        description="Update a Specification's name and/or end state (editing end state is allowed before plans exist and automatically regenerates Zero State)."
    )
    def update_spec(
        name: str | None = None,
        end_state: str | None = None,
        regenerate_zero_state: bool = True,
        spec_id: str | None = None,
    ) -> dict[str, Any]:
        spec = ide.update_spec(
            name=name,
            end_state=end_state,
            regenerate_zero_state=regenerate_zero_state,
            spec_id=spec_id,
        )
        return spec.to_dict()

    @server.tool(
        description="Regenerate a Specification's AI Zero State (and optionally Spec Name) before plans exist."
    )
    def regenerate_spec_zero_state(
        spec_id: str | None = None, regenerate_name: bool = True
    ) -> dict[str, Any]:
        job_id = ide.regenerate_spec_zero_state(spec_id=spec_id, regenerate_name=regenerate_name)
        return {'job_id': job_id, 'state': ide.snapshot()}

    @server.tool(
        description='Discard and remake a Specification before plans have been generated, returning its previous end state and name.'
    )
    def remake_spec(spec_id: str | None = None) -> dict[str, Any]:
        removed = ide.remake_spec(spec_id=spec_id)
        return {
            'removed_id': removed.id,
            'previous_end_state': removed.end_state,
            'previous_name': removed.name,
            'state': ide.snapshot(),
        }

    @server.tool(description='Add a completion criterion to the selected (or given) Specification.')
    def add_spec_criterion(criterion: str, spec_id: str | None = None) -> dict[str, Any]:
        ide.add_criterion(criterion, spec_id=spec_id)
        spec = (
            ide.planning.library.find_spec(spec_id)
            if spec_id
            else ide.planning.library.selected_spec
        )
        assert spec is not None
        return spec.to_dict()

    @server.tool(description="Update a Specification's WorkStatus.")
    def set_spec_status(status: str, spec_id: str | None = None) -> dict[str, Any]:
        spec = ide.set_spec_status(parse_status(status), spec_id=spec_id)
        return spec.to_dict()

    @server.tool(
        description='Archive or restore a Specification while preserving its status and plans intact.'
    )
    def archive_spec(archived: bool = True, spec_id: str | None = None) -> dict[str, Any]:
        spec = ide.set_spec_archived(archived, spec_id=spec_id)
        return spec.to_dict()

    @server.tool(
        description='Approve a valid Specification to generate plans/tasks and run execution automatically.'
    )
    def approve_spec(spec_id: str | None = None) -> dict[str, Any]:
        _require_writable('approve_spec')
        spec = ide.approve_spec(spec_id=spec_id)
        return spec.to_dict()

    @server.tool(
        description='Send live steering guidance to the active execution plan of a Specification.'
    )
    def steer_spec(note: str, spec_id: str | None = None) -> dict[str, Any]:
        cleaned = ide.steer_spec(note, spec_id=spec_id)
        return {'note': cleaned}

    @server.tool(description='List all saved Project Axioms for the current project.')
    def list_project_axioms() -> list[dict[str, Any]]:
        return [axiom.to_dict() for axiom in ide.planning.library.axioms]

    @server.tool(
        description='Record a durable Project Axiom (architectural rule or design principle) that guides Discover, Crucible tension checks, and Planning.'
    )
    def add_project_axiom(statement: str, source: str = 'manual') -> dict[str, Any]:
        axiom = ide.add_project_axiom(statement, source=source)
        if axiom is None:
            return {'saved': False, 'axioms': list_project_axioms()}
        return {'saved': True, 'axiom': axiom.to_dict()}

    @server.tool(
        description='Adopt a Crucible design tension on a Specification, updating its End State and/or completion criteria.'
    )
    def adopt_spec_tension(tension_id: str, spec_id: str | None = None) -> dict[str, Any]:
        tension = ide.adopt_spec_tension(tension_id, spec_id=spec_id)
        return {'adopted': tension is not None, 'tension': tension.to_dict() if tension else None}

    @server.tool(
        description='Hold ground against a Crucible design tension, optionally saving the reason as a durable Project Axiom.'
    )
    def counter_spec_tension(
        tension_id: str, reason: str = '', save_axiom: bool = False, spec_id: str | None = None
    ) -> dict[str, Any]:
        tension = ide.counter_spec_tension(
            tension_id, reason=reason, save_axiom=save_axiom, spec_id=spec_id
        )
        return {
            'countered': tension is not None,
            'tension': tension.to_dict() if tension else None,
            'axiom_count': len(ide.planning.library.axioms),
        }

    @server.tool(
        description='Generate Plans and Tasks simultaneously (Back Planning) for a valid Specification.'
    )
    def generate_plans_and_tasks(spec_id: str | None = None) -> dict[str, Any]:
        job_id = ide.generate_plans_and_tasks(spec_id=spec_id)
        return {'job_id': job_id, 'state': ide.snapshot()}

    @server.tool(description='List ordered Plans for the selected Specification.')
    def list_plans() -> list[dict[str, Any]]:
        spec = ide.planning.library.selected_spec
        return [plan.to_dict() for plan in (spec.plans if spec else [])]

    @server.tool(description='Create a Plan under the valid selected Specification.')
    def create_plan(
        name: str, planned_state: str = '', spec_id: str | None = None
    ) -> dict[str, Any]:
        plan = ide.create_plan(name, planned_state, spec_id=spec_id)
        return plan.to_dict()

    @server.tool(description="Update a Plan's name and/or planned state.")
    def update_plan(
        name: str | None = None, planned_state: str | None = None, plan_id: str | None = None
    ) -> dict[str, Any]:
        plan = ide.update_plan(name=name, planned_state=planned_state, plan_id=plan_id)
        return plan.to_dict()

    @server.tool(description='Promote a Plan (move earlier in execution order).')
    def promote_plan(plan_id: str | None = None) -> dict[str, Any]:
        moved = ide.promote_plan(plan_id=plan_id)
        return {'moved': moved, 'plans': list_plans()}

    @server.tool(description='Demote a Plan (move later in execution order).')
    def demote_plan(plan_id: str | None = None) -> dict[str, Any]:
        moved = ide.demote_plan(plan_id=plan_id)
        return {'moved': moved, 'plans': list_plans()}

    @server.tool(
        description="Update a Plan's WorkStatus (enforces deviation acknowledgement before Complete)."
    )
    def set_plan_status(status: str, plan_id: str | None = None) -> dict[str, Any]:
        plan = ide.set_plan_status(parse_status(status), plan_id=plan_id)
        return plan.to_dict()

    @server.tool(
        description='Archive or restore a Plan while preserving its status and tasks intact.'
    )
    def archive_plan(archived: bool = True, plan_id: str | None = None) -> dict[str, Any]:
        plan = ide.set_plan_archived(archived, plan_id=plan_id)
        return plan.to_dict()

    @server.tool(description='Generate Tasks via AI for a valid Plan (name and planned state).')
    def generate_plan_tasks(plan_id: str | None = None) -> dict[str, Any]:
        job_id = ide.generate_plan_tasks(plan_id=plan_id)
        return {'job_id': job_id, 'state': ide.snapshot()}

    @server.tool(description='List Tasks and Deviations for the selected Plan.')
    def list_tasks() -> list[dict[str, Any]]:
        plan = ide.planning.library.selected_plan
        return [task.to_dict() for task in (plan.tasks if plan else [])]

    @server.tool(description='Add a Task (single field: instructions) to the valid selected Plan.')
    def create_task(instructions: str, plan_id: str | None = None) -> dict[str, Any]:
        task = ide.create_task(instructions, plan_id=plan_id)
        return task.to_dict()

    @server.tool(description="Update a Task's WorkStatus.")
    def set_task_status(status: str, task_id: str | None = None) -> dict[str, Any]:
        task = ide.set_task_status(parse_status(status), task_id=task_id)
        return task.to_dict()

    @server.tool(
        description='Archive or restore a Task while preserving its status and deviations intact.'
    )
    def archive_task(archived: bool = True, task_id: str | None = None) -> dict[str, Any]:
        task = ide.set_task_archived(archived, task_id=task_id)
        return task.to_dict()

    @server.tool(description='Show or hide archived items inline in the discover or spec panel.')
    def set_show_archived(panel: str, visible: bool) -> dict[str, Any]:
        actual = ide.set_show_archived(panel, visible)
        return {'panel': panel, 'visible': actual, 'state': ide.snapshot()}

    @server.tool(description='Run a single Task with the YOLO AI Agent.')
    def run_task(task_id: str | None = None) -> dict[str, Any]:
        _require_writable('run_task')
        task = ide.run_task(task_id=task_id)
        return task.to_dict()

    @server.tool(description='Send live steering guidance to the active Plan.')
    def steer_plan(note: str, plan_id: str | None = None) -> dict[str, Any]:
        cleaned = ide.steer_plan(note, plan_id=plan_id)
        return {'note': cleaned}

    @server.tool(description='List Discover chats ordered by most recently updated.')
    def list_discover_chats(include_archived: bool = False) -> list[dict[str, Any]]:
        return [
            chat.to_dict()
            for chat in ide.discover.library.visible_chats(include_archived=include_archived)
        ]

    @server.tool(description='Create a new read-only Discover chat.')
    def create_discover_chat(title: str = 'New Chat') -> dict[str, Any]:
        return ide.create_discover_chat(title=title).to_dict()

    @server.tool(description='Send a message in a read-only Discover chat.')
    def send_discover_message(message: str, chat_id: str | None = None) -> dict[str, Any]:
        chat = ide.send_discover_message(message, chat_id=chat_id)
        return chat.to_dict() if chat is not None else {}

    @server.tool(
        description='Run all remaining Tasks in the selected Plan sequentially with the YOLO AI Agent.'
    )
    def run_plan(plan_id: str | None = None) -> dict[str, Any]:
        _require_writable('run_plan')
        started = ide.run_plan(plan_id=plan_id)
        return {'started': started, 'state': ide.snapshot()}

    @server.tool(description='Halt the active AI Agent run.')
    def halt_agent() -> dict[str, Any]:
        halted = ide.halt_agent()
        return {'halted': halted, 'state': ide.snapshot()}

    @server.tool(description='Record an unexpected Deviation on a Task.')
    def record_deviation(summary: str, task_id: str | None = None) -> dict[str, Any]:
        dev = ide.record_deviation(summary, task_id=task_id)
        return dev.to_dict()

    @server.tool(description='Acknowledge a Deviation on a Task.')
    def acknowledge_deviation(deviation_id: str) -> dict[str, Any]:
        dev = ide.acknowledge_deviation(deviation_id)
        return dev.to_dict()

    @server.tool(description='Unacknowledge a previously acknowledged Deviation on a Task.')
    def unacknowledge_deviation(deviation_id: str) -> dict[str, Any]:
        dev = ide.unacknowledge_deviation(deviation_id)
        return dev.to_dict()

    @server.tool(
        description='Search the Command Palette across files, specs, plans, tasks, deviations, settings, and commands.'
    )
    def search_palette(query: str = '') -> list[dict[str, Any]]:
        ide.open_command_palette()
        ide.palette_set_query(query)
        return [
            {
                'id': item.id,
                'category': item.category.value,
                'title': item.title,
                'subtitle': item.subtitle,
                'shortcut': item.shortcut,
            }
            for item in ide.palette.filtered()[:25]
        ]

    @server.tool(description='Execute a Command Palette item by ID.')
    def execute_palette_item(item_id: str) -> dict[str, Any]:
        _require_writable('execute_palette_item')
        if item_id in _BLOCKED_MCP_PALETTE_IDS or item_id.startswith(_BLOCKED_MCP_PALETTE_PREFIXES):
            error_message = f'palette item is not permitted via MCP: {item_id}'
            raise PermissionError(error_message)
        if not ide.palette.palette.open:
            ide.open_command_palette()
        match = next((i for i in ide.palette.palette.items if i.id == item_id), None)
        if match is None:
            error_message = f'palette item not found: {item_id}'
            raise ValueError(error_message)
        result = ide.execute_palette_item(match)
        return {'executed': result, 'state': ide.snapshot()}

    @server.tool(description='Toggle, open, or collapse the bottom Agent Console drawer.')
    def toggle_agent_console(open: bool | None = None) -> dict[str, Any]:
        is_open = ide.toggle_agent_console(open_state=open)
        return {'open': is_open, 'state': ide.snapshot()}

    @server.tool(
        description='Read recent Agent Console stream entries (optional filter: all, tools, narration, deviations, system).'
    )
    def agent_console_entries(filter: str | None = None, limit: int = 50) -> dict[str, Any]:
        if filter is not None:
            ide.set_agent_console_filter(filter)
        entries = ide.console.console.filtered_entries()
        sliced = entries[-max(1, limit) :]
        return {
            'open': ide.console.console.open,
            'filter': ide.console.console.active_filter,
            'total': len(entries),
            'entries': [
                {
                    'timestamp': entry.timestamp,
                    'kind': entry.kind.value,
                    'source': entry.source,
                    'message': entry.message,
                    'plan_id': entry.plan_id,
                    'task_id': entry.task_id,
                    'session_key': entry.session_key,
                }
                for entry in sliced
            ],
        }

    @server.tool(description='Clear all entries in the Agent Console.')
    def clear_agent_console() -> dict[str, Any]:
        ide.clear_agent_console()
        return {'cleared': True, 'state': ide.snapshot()}

    @server.tool(
        description='Read-only snapshot of the Dandy IDE integrated terminal tabs, split panes, CWD, and status.'
    )
    def terminal_state() -> dict[str, Any]:
        ide.terminal.poll()
        return ide.terminal.snapshot_for_agent(max_lines=40)

    @server.tool(
        description='Read recent plain-text output from the Dandy IDE integrated terminal (optional tab_id, pane_id, lines).'
    )
    def terminal_output(
        tab_id: str | None = None, pane_id: str | None = None, lines: int = 200
    ) -> dict[str, Any]:
        ide.terminal.poll()
        clamped = max(1, min(int(lines), 2000))
        return ide.terminal.snapshot_for_agent(max_lines=clamped, tab_id=tab_id, pane_id=pane_id)

    @server.tool(description='Run git status for the active project.')
    def code_status() -> str:
        return ide.code.status() if ide.code is not None else ''

    @server.tool(description='Run git diff for the active project.')
    def code_diff(path: str | None = None, staged: bool = False) -> str:
        return ide.code.diff(path, staged) if ide.code is not None else ''

    @server.tool(description='Read a project file confined to the project root.')
    def code_read(path: str) -> str:
        return ide.code.read(path) if ide.code is not None else ''

    @server.tool(description='Stage a file path (or all changes when all=True) in git.')
    def git_stage(path: str | None = None, all: bool = False) -> dict[str, Any]:
        ok = ide.git_stage_all() if all or not path else ide.git_stage_path(path)
        return {
            'ok': ok,
            'notice': ide.notice,
            'staged': ide.explorer.explorer.git_changes.staged_count,
            'total': len(ide.explorer.explorer.git_changes.items),
        }

    @server.tool(description='Unstage a file path (or all staged changes when all=True) in git.')
    def git_unstage(path: str | None = None, all: bool = False) -> dict[str, Any]:
        ok = ide.git_unstage_all() if all or not path else ide.git_unstage_path(path)
        return {
            'ok': ok,
            'notice': ide.notice,
            'staged': ide.explorer.explorer.git_changes.staged_count,
            'total': len(ide.explorer.explorer.git_changes.items),
        }

    @server.tool(
        description='Commit staged changes (auto-staging all changes if stage_all_if_empty=True and nothing is staged).'
    )
    def git_commit(
        message: str, stage_all_if_empty: bool = True, amend: bool = False
    ) -> dict[str, Any]:
        _require_writable('git_commit')
        ok = ide.git_commit(message, stage_all_if_empty=stage_all_if_empty, amend=amend)
        return {
            'ok': ok,
            'notice': ide.notice,
            'branch': ide.project.git_branch,
            'ahead': ide.explorer.explorer.git_changes.ahead_behind.ahead,
            'behind': ide.explorer.explorer.git_changes.ahead_behind.behind,
        }

    @server.tool(
        description='List git branches and ahead/behind tracking status for the active project.'
    )
    def git_branches() -> dict[str, Any]:
        branches = ide.explorer.refresh_branches()
        ab = ide.explorer.explorer.git_changes.ahead_behind
        return {
            'current': ide.project.git_branch,
            'ahead': ab.ahead,
            'behind': ab.behind,
            'has_upstream': ab.has_upstream,
            'branches': [
                {
                    'name': branch.name,
                    'is_current': branch.is_current,
                    'is_remote': branch.is_remote,
                    'upstream': branch.upstream,
                    'ahead': branch.ahead,
                    'behind': branch.behind,
                }
                for branch in branches
            ],
        }

    @server.tool(
        description='Checkout an existing git branch (or create a new branch when create=True; pass stash_first=True to stash dirty edits before switching).'
    )
    def git_checkout(
        branch: str, create: bool = False, stash_first: bool = False
    ) -> dict[str, Any]:
        if create:
            ok = ide.git_create_branch(branch)
        else:
            ok = ide.git_checkout_branch(branch, stash_first=stash_first)
        return {
            'ok': ok,
            'branch': ide.project.git_branch,
            'pending_stash_switch': ide.explorer.explorer.git_changes.pending_stash_switch_branch,
            'notice': ide.notice,
        }

    @server.tool(
        description='Run a git sync or stash action: fetch, pull, push, stash, or stash_pop.'
    )
    def git_sync(action: str = 'fetch') -> dict[str, Any]:
        _require_writable('git_sync')
        normalized = action.strip().lower()
        if normalized == 'fetch':
            ok = ide.git_fetch()
        elif normalized == 'pull':
            ok = ide.git_pull()
        elif normalized == 'push':
            ok = ide.git_push()
        elif normalized == 'stash':
            ok = ide.git_stash()
        elif normalized == 'stash_pop':
            ok = ide.git_stash_pop()
        else:
            error_message = f'unsupported git_sync action: {action}'
            raise ValueError(error_message)
        return {
            'ok': ok,
            'action': normalized,
            'notice': ide.notice,
            'branch': ide.project.git_branch,
            'ahead': ide.explorer.explorer.git_changes.ahead_behind.ahead,
            'behind': ide.explorer.explorer.git_changes.ahead_behind.behind,
        }

    @server.tool(description='List recent git commit history for the active project.')
    def git_history(limit: int = 30) -> list[dict[str, Any]]:
        commits = ide.explorer.refresh_history(limit=max(1, min(200, limit)))
        return [
            {
                'sha': commit.sha,
                'short_sha': commit.short_sha,
                'subject': commit.subject,
                'author': commit.author,
                'relative_time': commit.relative_time,
                'unpushed': commit.unpushed,
            }
            for commit in commits
        ]

    @server.tool(
        description='Render the Dandy IDE headlessly to a PNG screenshot and return it.',
        structured_output=False,
    )
    def screenshot(path: str | None = None, width: int = 1280, height: int = 800) -> list[Any]:
        target = _safe_screenshot_path(path)
        clamped_w = max(_MIN_SCREENSHOT_DIMENSION, min(int(width), _MAX_SCREENSHOT_DIMENSION))
        clamped_h = max(_MIN_SCREENSHOT_DIMENSION, min(int(height), _MAX_SCREENSHOT_DIMENSION))
        written = capture_workspace(ide, target, size=(clamped_w, clamped_h))
        return [Image(path=written), f'Saved screenshot to {written}']

    @server.tool(
        description='List available SVG icons, their categories, default theme roles, and whether each is bundled or overridden in ~/.config/dandy/ide/icons/ or .dandy/ide/icons/.'
    )
    def list_icons(category: str | None = None) -> list[dict[str, Any]]:
        library = default_icon_library(root)
        return [
            {
                'name': descriptor.name,
                'category': descriptor.category,
                'default_role': descriptor.default_role,
                'source': descriptor.source,
            }
            for descriptor in library.descriptors(category=category)
        ]

    @server.tool(
        description='Render a zoomed Dark/Light SVG icon contact sheet PNG and return it for visual inspection.',
        structured_output=False,
    )
    def preview_icons(names: list[str] | None = None, path: str | None = None) -> list[Any]:
        target = _safe_screenshot_path(path)
        library = default_icon_library(root)
        written, count = render_icon_sheet(target, library=library, only=names)
        return [Image(path=written), f'Rendered {count} icons to {written}']

    return server


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog='dandy-ide mcp', description='Dandy IDE headless MCP server'
    )
    parser.add_argument('--transport', choices=['stdio', 'streamable-http'], default='stdio')
    parser.add_argument('--project', default=None, help='Optional project directory to target')
    parser.add_argument(
        '--read-only',
        action='store_true',
        help='Disable mutating agent execution, palette actions, and git commit/sync tools',
    )
    parser.add_argument(
        '--allow-unauthenticated-http',
        action='store_true',
        help='Explicitly opt into mutating tools over unauthenticated streamable-http',
    )
    args = parser.parse_args(argv)
    project_root = Path(args.project).expanduser().resolve() if args.project else None
    effective_read_only = bool(
        args.read_only
        or (args.transport == 'streamable-http' and not args.allow_unauthenticated_http)
    )
    resolved_root = (project_root if project_root is not None else Path.cwd()).resolve()
    ide = _default_mcp_service(resolved_root)
    try:
        server = build_server(
            service=ide, project_root=resolved_root, read_only=effective_read_only
        )
        server.run(transport=args.transport)
    finally:
        # Declared best-effort boundary (verified-live): MCP shutdown must release service workers cleanly.
        with contextlib.suppress(Exception):
            ide.close()
        with contextlib.suppress(Exception):
            from dandy import shutdown_futures

            shutdown_futures(timeout_seconds=1.0, permanent=True)
