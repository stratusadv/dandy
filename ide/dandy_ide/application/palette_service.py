import os
from pathlib import Path
import re

from dandy_ide.domain.chat import ChatLibrary
from dandy_ide.domain.explorer import Explorer
from dandy_ide.domain.keymap import GLOBAL_SCOPE, Keymap
from dandy_ide.domain.palette import (
    CommandPalette,
    JustRecipe,
    PaletteCategory,
    PaletteHistory,
    PaletteItem,
    discover_just_recipes,
)
from dandy_ide.domain.planning import SpecificationLibrary, WorkStatus
from dandy_ide.domain.serialization import JsonObject
from dandy_ide.domain.settings import WorkspaceSettings

_ARCHIVED_PENALTY = -160
_COMPLETED_PENALTY = -45
_NOISE_FILE_PENALTY = -35
_LOW_SIGNAL_FILENAMES: frozenset[str] = frozenset({'__init__.py', 'uv.lock', 'package-lock.json'})
_LOW_SIGNAL_EXTENSIONS: frozenset[str] = frozenset(
    {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.svg', '.ico', '.lock', '.pyc', '.map'}
)
_LOW_SIGNAL_PATH_SEGMENTS: tuple[str, ...] = ('screenshots', 'dist', 'build', 'coverage')
_LOW_SIGNAL_SEGMENT_PATTERN = re.compile(
    r'(?:^|[/\\])(?:' + '|'.join(_LOW_SIGNAL_PATH_SEGMENTS) + r')[/\\]', re.IGNORECASE
)


def _is_low_signal_file(file_name: str, relative_path: str) -> bool:
    lower_name = file_name.lower()
    if lower_name in _LOW_SIGNAL_FILENAMES:
        return True
    dot_index = lower_name.rfind('.')
    if dot_index != -1 and lower_name[dot_index:] in _LOW_SIGNAL_EXTENSIONS:
        return True
    return _LOW_SIGNAL_SEGMENT_PATTERN.search(relative_path) is not None


def _just_recipe_subtitle(recipe: JustRecipe) -> str:
    prefix = f'Just ({recipe.group})' if recipe.group else 'Just'
    if recipe.doc:
        return f'{prefix} · {recipe.doc}'
    if recipe.parameters:
        return f'{prefix} · {" ".join(recipe.parameters)}'
    return f'{prefix} · justfile'


class PaletteService:
    def __init__(
        self, palette: CommandPalette | None = None, history: PaletteHistory | None = None
    ) -> None:
        self.palette = palette if palette is not None else CommandPalette()
        self.history = history if history is not None else PaletteHistory()

    def record_use(self, item_id: str) -> None:
        self.history.record(item_id)

    def export_history(self) -> JsonObject:
        return self.history.to_dict()

    def load_history(self, data: object) -> None:
        self.history.load_dict(data)

    def reset_history(self) -> None:
        self.history.clear()

    def build_items(
        self,
        explorer: Explorer,
        library: SpecificationLibrary,
        settings: WorkspaceSettings,
        keymap: Keymap,
        project_root: str,
        chat: ChatLibrary | None = None,
        recent_projects: tuple[str, ...] = (),
        *,
        active_panel: str = '',
    ) -> list[PaletteItem]:
        items: list[PaletteItem] = []

        selected_spec = library.selected_spec
        selected_spec_id = selected_spec.id if selected_spec is not None else None
        selected_plan = library.selected_plan
        selected_plan_id = selected_plan.id if selected_plan is not None else None
        selected_task = library.selected_task
        selected_task_id = selected_task.id if selected_task is not None else None

        if chat is not None:
            selected_chat_id = chat.selected_chat_id
            for thread in chat.active_chats + chat.archived_chats:
                prefix = 'Archived · ' if thread.archived else ''
                status = (
                    'Running'
                    if thread.running
                    else (
                        'New output' if thread.has_new_output else f'{len(thread.messages)} msg(s)'
                    )
                )
                item_id = f'chat:{thread.id}'
                priority = self.history.bonus(item_id)
                if thread.archived:
                    priority += _ARCHIVED_PENALTY
                else:
                    if thread.running:
                        priority += 50
                    elif thread.has_new_output:
                        priority += 40
                    if thread.id == selected_chat_id:
                        priority += 35
                    if active_panel == 'chat':
                        priority += 20
                items.append(
                    PaletteItem(
                        id=item_id,
                        category=PaletteCategory.CHAT,
                        title=thread.title,
                        subtitle=f'{prefix}{status}',
                        target_id=thread.id,
                        priority=priority,
                    )
                )

        for spec in library.specifications:
            spec_prefix = 'Archived · ' if spec.archived else ''
            spec_item_id = f'spec:{spec.id}'
            spec_priority = self.history.bonus(spec_item_id)
            if spec.archived:
                spec_priority += _ARCHIVED_PENALTY
            else:
                if spec.id == selected_spec_id:
                    spec_priority += 40
                if spec.status in (WorkStatus.IN_PROGRESS, WorkStatus.ATTENTION):
                    spec_priority += 35
                elif spec.status == WorkStatus.COMPLETE:
                    spec_priority += _COMPLETED_PENALTY
                if active_panel == 'build':
                    spec_priority += 20
            items.append(
                PaletteItem(
                    id=spec_item_id,
                    category=PaletteCategory.SPEC,
                    title=spec.title,
                    subtitle=f'{spec_prefix}{spec.status.label} · {len(spec.active_plans)} plan(s)',
                    target_id=spec.id,
                    priority=spec_priority,
                )
            )
            # measured: archived specs remain searchable by title, while skipping their nested
            # archived plans/tasks/deviations avoids adding thousands of low-signal rows on mature workspaces.
            if spec.archived:
                continue
            for plan in spec.plans:
                plan_prefix = 'Archived · ' if plan.archived else ''
                completed_tasks = plan.completed_task_count
                total_tasks = len(plan.active_tasks)
                task_summary = (
                    f'{completed_tasks}/{total_tasks} tasks' if total_tasks else spec.title[:36]
                )
                plan_item_id = f'plan:{plan.id}'
                plan_priority = self.history.bonus(plan_item_id)
                if spec.archived or plan.archived:
                    plan_priority += _ARCHIVED_PENALTY
                else:
                    if plan.id == selected_plan_id:
                        plan_priority += 40
                    elif spec.id == selected_spec_id:
                        plan_priority += 20
                    if plan.status in (WorkStatus.IN_PROGRESS, WorkStatus.ATTENTION):
                        plan_priority += 35
                    elif plan.status == WorkStatus.COMPLETE:
                        plan_priority += _COMPLETED_PENALTY
                    if active_panel == 'build':
                        plan_priority += 10
                items.append(
                    PaletteItem(
                        id=plan_item_id,
                        category=PaletteCategory.PLAN,
                        title=plan.name,
                        subtitle=f'{plan_prefix}{plan.status.label} · {task_summary}',
                        target_id=plan.id,
                        priority=plan_priority,
                    )
                )
                for task in plan.tasks:
                    task_prefix = 'Archived · ' if task.archived else ''
                    task_title = ' '.join(task.instructions.split())
                    task_item_id = f'task:{task.id}'
                    task_priority = self.history.bonus(task_item_id)
                    if spec.archived or plan.archived or task.archived:
                        task_priority += _ARCHIVED_PENALTY
                    else:
                        if task.id == selected_task_id:
                            task_priority += 30
                        elif plan.id == selected_plan_id:
                            task_priority += 15
                        if task.status in (WorkStatus.IN_PROGRESS, WorkStatus.ATTENTION):
                            task_priority += 35
                        elif task.status == WorkStatus.COMPLETE:
                            task_priority += _COMPLETED_PENALTY
                    items.append(
                        PaletteItem(
                            id=task_item_id,
                            category=PaletteCategory.TASK,
                            title=task_title,
                            subtitle=f'{task_prefix}{task.status.label} · {plan.name}',
                            target_id=task.id,
                            priority=task_priority,
                        )
                    )
                    for dev in task.deviations:
                        ack = 'Ack' if dev.acknowledged else 'Unacknowledged'
                        dev_title = ' '.join(dev.summary.split())
                        dev_item_id = f'deviation:{dev.id}'
                        dev_priority = self.history.bonus(dev_item_id)
                        if spec.archived or plan.archived or task.archived:
                            dev_priority += _ARCHIVED_PENALTY
                        elif dev.acknowledged:
                            dev_priority += _COMPLETED_PENALTY
                        else:
                            dev_priority += 45
                            if plan.id == selected_plan_id:
                                dev_priority += 20
                        items.append(
                            PaletteItem(
                                id=dev_item_id,
                                category=PaletteCategory.DEVIATION,
                                title=dev_title,
                                subtitle=f'{ack} · {task_title}',
                                target_id=dev.id,
                                priority=dev_priority,
                            )
                        )

        for cmd_id in keymap.commands(GLOBAL_SCOPE):
            cmd_item_id = f'command:{cmd_id}'
            items.append(
                PaletteItem(
                    id=cmd_item_id,
                    category=PaletteCategory.COMMAND,
                    title=keymap.title(cmd_id),
                    subtitle='Command',
                    target_id=cmd_id,
                    shortcut=keymap.primary_hint(cmd_id),
                    priority=10 + self.history.bonus(cmd_item_id),
                )
            )

        for project_path in recent_projects:
            name = Path(project_path).name or project_path
            proj_item_id = f'command:project_switch:{project_path}'
            items.append(
                PaletteItem(
                    id=proj_item_id,
                    category=PaletteCategory.COMMAND,
                    title=f'Switch Project: {name}',
                    subtitle=project_path,
                    target_id=f'project_switch:{project_path}',
                    priority=self.history.bonus(proj_item_id),
                )
            )

        if explorer.git_changes.is_git_repo:
            git_commands: list[tuple[str, str, str]] = [
                ('git_stage_all', 'Git: Stage All Changes', keymap.primary_hint('git_stage_all')),
                (
                    'git_unstage_all',
                    'Git: Unstage All Changes',
                    keymap.primary_hint('git_unstage_all'),
                ),
                (
                    'git_ai_commit_message',
                    'Git: Draft AI Commit Message',
                    keymap.primary_hint('git_ai_commit_message'),
                ),
                ('git_commit', 'Git: Commit Changes', keymap.primary_hint('git_commit')),
                ('git_toggle_amend', 'Git: Toggle Amend Last Commit', ''),
                ('git_undo_commit', 'Git: Undo Last Commit (Soft)', ''),
                ('git_branches', 'Git: Switch / Create Branch', ''),
                ('git_fetch', 'Git: Fetch from Remote', ''),
                ('git_pull', 'Git: Pull from Remote', ''),
                ('git_pull_rebase', 'Git: Pull (Rebase)', ''),
                ('git_push', 'Git: Push to Remote', ''),
                ('git_push_force_with_lease', 'Git: Push (Force with Lease)', ''),
                ('git_stash', 'Git: Stash Working Tree', keymap.primary_hint('git_stash')),
                ('git_stash_pop', 'Git: Pop Latest Stash', ''),
                ('git_history', 'Git: Commit History', keymap.primary_hint('git_history')),
                (
                    'git_toggle_side_by_side',
                    'Git: Toggle Side-by-Side Diff',
                    keymap.primary_hint('git_toggle_side_by_side'),
                ),
                (
                    'git_toggle_blame',
                    'Git: Toggle Inline Blame',
                    keymap.primary_hint('git_toggle_blame'),
                ),
                ('git_spec_branch', 'Git: Create Branch for Selected Spec', ''),
            ]
            if explorer.git_changes.repo_state.is_in_operation:
                op_label = explorer.git_changes.repo_state.operation.title()
                git_commands.insert(0, ('git_continue_operation', f'Git: Continue {op_label}', ''))
                git_commands.insert(1, ('git_abort_operation', f'Git: Abort {op_label}', ''))
            for cmd_id, title, shortcut in git_commands:
                git_item_id = f'command:{cmd_id}'
                git_priority = 5 + self.history.bonus(git_item_id)
                if explorer.git_changes.repo_state.is_in_operation and cmd_id in (
                    'git_continue_operation',
                    'git_abort_operation',
                ):
                    git_priority += 45
                items.append(
                    PaletteItem(
                        id=git_item_id,
                        category=PaletteCategory.COMMAND,
                        title=title,
                        subtitle='Git',
                        target_id=cmd_id,
                        shortcut=shortcut,
                        priority=git_priority,
                    )
                )
        else:
            git_init_id = 'command:git_init'
            items.append(
                PaletteItem(
                    id=git_init_id,
                    category=PaletteCategory.COMMAND,
                    title='Git: Initialize Repository',
                    subtitle='Git',
                    target_id='git_init',
                    shortcut='',
                    priority=self.history.bonus(git_init_id),
                )
            )

        terminal_commands: tuple[tuple[str, str, str], ...] = (
            ('terminal_new_tab', 'Terminal: New Tab', keymap.primary_hint('terminal_new_tab')),
            (
                'terminal_split',
                'Terminal: Split Pane Side-by-Side',
                keymap.primary_hint('terminal_split'),
            ),
            ('terminal_search', 'Terminal: Search Output', keymap.primary_hint('terminal_search')),
            ('terminal_clear', 'Terminal: Clear Active Pane', ''),
            (
                'terminal_maximize',
                'Terminal: Toggle Maximize Drawer',
                keymap.primary_hint('terminal_maximize'),
            ),
            ('terminal_open_here', 'Terminal: Open Selected Folder in Terminal', ''),
            ('terminal_run_file', 'Terminal: Run Selected File in Terminal', ''),
        )
        for cmd_id, title, shortcut in terminal_commands:
            item_id = f'cmd:{cmd_id}'
            items.append(
                PaletteItem(
                    id=item_id,
                    category=PaletteCategory.COMMAND,
                    title=title,
                    subtitle='Terminal',
                    target_id=cmd_id,
                    shortcut=shortcut,
                    priority=self.history.bonus(item_id),
                )
            )

        for recipe in discover_just_recipes(project_root):
            just_item_id = f'command:just:{recipe.name}'
            items.append(
                PaletteItem(
                    id=just_item_id,
                    category=PaletteCategory.COMMAND,
                    title=f'Just: {recipe.name}',
                    subtitle=_just_recipe_subtitle(recipe),
                    target_id=f'just_recipe:{recipe.name}',
                    priority=8 + self.history.bonus(just_item_id),
                )
            )

        for setting_key in settings.keys():  # noqa: SIM118
            setting_item_id = f'setting:{setting_key}'
            items.append(
                PaletteItem(
                    id=setting_item_id,
                    category=PaletteCategory.SETTING,
                    title=settings.label(setting_key),
                    subtitle=f'Current: {settings.display(setting_key)}',
                    target_id=setting_key,
                    priority=self.history.bonus(setting_item_id),
                )
            )

        root_trimmed = project_root.rstrip('/\\') if project_root else ''
        root_prefix = (root_trimmed + os.sep) if root_trimmed else ''
        alt_root_prefix = (root_trimmed + '/') if root_trimmed and os.sep != '/' else ''
        root_path: Path | None = None

        recent_file_ranks: dict[str, int] = {}
        for rank, recent_path in enumerate(explorer.recent_files):
            recent_file_ranks[recent_path] = max(25, 80 - rank * 8)

        dirty_rel_paths: set[str] = {
            change.path.replace('\\', '/').lstrip('./') for change in explorer.git_changes.items
        }
        selected_file = explorer.selected_file

        indexed_files = explorer.indexed_files
        if indexed_files and explorer.root is not None:
            tree_root_prefix = explorer.root.path.rstrip('/\\') + os.sep
            seen_file_paths: set[str] = set()
            is_posix_sep = os.sep == '/'
            for rel_posix in indexed_files:
                os_rel = rel_posix if is_posix_sep else rel_posix.replace('/', os.sep)
                path_str = tree_root_prefix + os_rel
                seen_file_paths.add(path_str)
                file_name = rel_posix.rsplit('/', 1)[-1]
                normalized_rel = rel_posix.lstrip('./')
                file_item_id = f'file:{path_str}'
                file_priority = self.history.bonus(file_item_id)
                if path_str in recent_file_ranks:
                    file_priority += recent_file_ranks[path_str]
                elif selected_file and path_str == selected_file:
                    file_priority += 50
                if normalized_rel in dirty_rel_paths:
                    file_priority += 55
                if active_panel == 'explore':
                    file_priority += 15
                if _is_low_signal_file(file_name, normalized_rel):
                    file_priority += _NOISE_FILE_PENALTY
                items.append(
                    PaletteItem(
                        id=file_item_id,
                        category=PaletteCategory.FILE,
                        title=file_name,
                        subtitle=rel_posix,
                        target_id=path_str,
                        priority=file_priority,
                    )
                )
            extra_nodes = [
                node for node in explorer.all_files() if node.path not in seen_file_paths
            ]
        else:
            extra_nodes = explorer.searchable_files()

        for file_node in extra_nodes:
            path_str = file_node.path
            if root_prefix and path_str.startswith(root_prefix):
                rel = path_str[len(root_prefix) :]
            elif alt_root_prefix and path_str.startswith(alt_root_prefix):
                rel = path_str[len(alt_root_prefix) :]
            elif project_root:
                if root_path is None:
                    root_path = Path(project_root)
                try:
                    rel = str(Path(path_str).relative_to(root_path))
                except ValueError:
                    rel = path_str
            else:
                rel = path_str
            normalized_rel = rel.replace('\\', '/').lstrip('./')
            file_item_id = f'file:{path_str}'
            file_priority = self.history.bonus(file_item_id)
            if path_str in recent_file_ranks:
                file_priority += recent_file_ranks[path_str]
            elif selected_file and path_str == selected_file:
                file_priority += 50
            if normalized_rel in dirty_rel_paths:
                file_priority += 55
            if active_panel == 'explore':
                file_priority += 15
            if _is_low_signal_file(file_node.name, normalized_rel):
                file_priority += _NOISE_FILE_PENALTY
            items.append(
                PaletteItem(
                    id=file_item_id,
                    category=PaletteCategory.FILE,
                    title=file_node.name,
                    subtitle=rel,
                    target_id=path_str,
                    priority=file_priority,
                )
            )

        return items

    def open(self, items: list[PaletteItem], *, category: PaletteCategory | None = None) -> None:
        self.palette.show(items, category=category)

    def close(self) -> None:
        self.palette.close()

    def set_query(self, query: str, cursor: int | None = None) -> None:
        self.palette.set_query(query, cursor=cursor)

    def set_cursor(self, cursor: int, *, extend_selection: bool = False) -> None:
        self.palette.set_cursor(cursor, extend_selection=extend_selection)

    def set_selection(self, anchor: int | None, cursor: int) -> None:
        self.palette.set_selection(anchor, cursor)

    def set_category_filter(self, category: PaletteCategory | None) -> None:
        self.palette.set_category_filter(category)

    def cycle_category(self, delta: int = 1) -> PaletteCategory | None:
        return self.palette.cycle_category(delta)

    def move(self, delta: int, visible_rows: int = 10) -> bool:
        return self.palette.move(delta, visible_rows=visible_rows)

    def scroll_by(self, delta: float, visible_rows: int = 10, *, animated: bool = False) -> int:
        return self.palette.scroll_by(delta, visible_rows=visible_rows, animated=animated)

    def filtered(self) -> list[PaletteItem]:
        return self.palette.filtered()

    def selected_item(self) -> PaletteItem | None:
        return self.palette.selected_item()

    def tick(self, dt: float, animated: bool = True) -> None:
        self.palette.tick(dt, animated=animated)
