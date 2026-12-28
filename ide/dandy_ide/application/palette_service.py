import os
from pathlib import Path

from dandy_ide.domain.discover import DiscoverLibrary
from dandy_ide.domain.explorer import Explorer
from dandy_ide.domain.keymap import GLOBAL_SCOPE, Keymap
from dandy_ide.domain.palette import CommandPalette, PaletteCategory, PaletteItem
from dandy_ide.domain.planning import SpecificationLibrary
from dandy_ide.domain.settings import WorkspaceSettings


class PaletteService:
    def __init__(self, palette: CommandPalette | None = None) -> None:
        self.palette = palette if palette is not None else CommandPalette()

    def build_items(
        self,
        explorer: Explorer,
        library: SpecificationLibrary,
        settings: WorkspaceSettings,
        keymap: Keymap,
        project_root: str,
        discover: DiscoverLibrary | None = None,
        recent_projects: tuple[str, ...] = (),
    ) -> list[PaletteItem]:
        items: list[PaletteItem] = []

        if discover is not None:
            for chat in discover.active_chats + discover.archived_chats:
                prefix = 'Archived · ' if chat.archived else ''
                status = (
                    'Running'
                    if chat.running
                    else ('New output' if chat.has_new_output else f'{len(chat.messages)} msg(s)')
                )
                items.append(
                    PaletteItem(
                        id=f'chat:{chat.id}',
                        category=PaletteCategory.CHAT,
                        title=chat.title,
                        subtitle=f'{prefix}{status}',
                        target_id=chat.id,
                    )
                )

        for spec in library.specifications:
            spec_prefix = 'Archived · ' if spec.archived else ''
            items.append(
                PaletteItem(
                    id=f'spec:{spec.id}',
                    category=PaletteCategory.SPEC,
                    title=spec.title,
                    subtitle=f'{spec_prefix}{spec.status.label} · {len(spec.active_plans)} plan(s)',
                    target_id=spec.id,
                )
            )
            for plan in spec.plans:
                plan_prefix = 'Archived · ' if plan.archived else ''
                plan_title = f'[Archived] {plan.name}' if plan.archived else plan.name
                completed_tasks = plan.completed_task_count
                total_tasks = len(plan.active_tasks)
                task_summary = (
                    f'{completed_tasks}/{total_tasks} tasks' if total_tasks else spec.title[:36]
                )
                items.append(
                    PaletteItem(
                        id=f'plan:{plan.id}',
                        category=PaletteCategory.PLAN,
                        title=plan_title,
                        subtitle=f'{plan_prefix}{plan.status.label} · {task_summary}',
                        target_id=plan.id,
                    )
                )
                for task in plan.tasks:
                    task_prefix = 'Archived · ' if task.archived else ''
                    task_title = ' '.join(task.instructions.split())
                    items.append(
                        PaletteItem(
                            id=f'task:{task.id}',
                            category=PaletteCategory.TASK,
                            title=task_title,
                            subtitle=f'{task_prefix}{task.status.label} · {plan.name}',
                            target_id=task.id,
                        )
                    )
                    for dev in task.deviations:
                        ack = 'Ack' if dev.acknowledged else 'Unacknowledged'
                        dev_title = ' '.join(dev.summary.split())
                        items.append(
                            PaletteItem(
                                id=f'deviation:{dev.id}',
                                category=PaletteCategory.DEVIATION,
                                title=dev_title,
                                subtitle=f'{ack} · {task_title}',
                                target_id=dev.id,
                            )
                        )

        items.extend(
            PaletteItem(
                id=f'command:{cmd_id}',
                category=PaletteCategory.COMMAND,
                title=keymap.title(cmd_id),
                subtitle='Command',
                target_id=cmd_id,
                shortcut=keymap.display(cmd_id),
            )
            for cmd_id in keymap.commands(GLOBAL_SCOPE)
        )

        for project_path in recent_projects:
            name = Path(project_path).name or project_path
            items.append(
                PaletteItem(
                    id=f'command:project_switch:{project_path}',
                    category=PaletteCategory.COMMAND,
                    title=f'Switch Project: {name}',
                    subtitle=project_path,
                    target_id=f'project_switch:{project_path}',
                )
            )

        if explorer.git_changes.is_git_repo:
            git_commands: list[tuple[str, str, str]] = [
                ('git_stage_all', 'Git: Stage All Changes', 'Shift+S'),
                ('git_unstage_all', 'Git: Unstage All Changes', 'Shift+U'),
                ('git_ai_commit_message', 'Git: Draft AI Commit Message', 'Shift+G'),
                ('git_commit', 'Git: Commit Changes', 'c'),
                ('git_toggle_amend', 'Git: Toggle Amend Last Commit', ''),
                ('git_undo_commit', 'Git: Undo Last Commit (Soft)', ''),
                ('git_branches', 'Git: Switch / Create Branch', ''),
                ('git_fetch', 'Git: Fetch from Remote', ''),
                ('git_pull', 'Git: Pull from Remote', ''),
                ('git_pull_rebase', 'Git: Pull (Rebase)', ''),
                ('git_push', 'Git: Push to Remote', ''),
                ('git_push_force_with_lease', 'Git: Push (Force with Lease)', ''),
                ('git_stash', 'Git: Stash Working Tree', 'z'),
                ('git_stash_pop', 'Git: Pop Latest Stash', ''),
                ('git_history', 'Git: Commit History', 'Shift+H'),
                ('git_toggle_side_by_side', 'Git: Toggle Side-by-Side Diff', 's'),
                ('git_toggle_blame', 'Git: Toggle Inline Blame', 'Shift+B'),
                ('git_spec_branch', 'Git: Create Branch for Selected Spec', ''),
            ]
            if explorer.git_changes.repo_state.is_in_operation:
                op_label = explorer.git_changes.repo_state.operation.title()
                git_commands.insert(0, ('git_continue_operation', f'Git: Continue {op_label}', ''))
                git_commands.insert(1, ('git_abort_operation', f'Git: Abort {op_label}', ''))
            for cmd_id, title, shortcut in git_commands:
                items.append(
                    PaletteItem(
                        id=f'command:{cmd_id}',
                        category=PaletteCategory.COMMAND,
                        title=title,
                        subtitle='Git',
                        target_id=cmd_id,
                        shortcut=shortcut,
                    )
                )
        else:
            items.append(
                PaletteItem(
                    id='command:git_init',
                    category=PaletteCategory.COMMAND,
                    title='Git: Initialize Repository',
                    subtitle='Git',
                    target_id='git_init',
                    shortcut='',
                )
            )

        items.extend(
            PaletteItem(
                id=f'setting:{setting_key}',
                category=PaletteCategory.SETTING,
                title=f'Setting: {settings.label(setting_key)}',
                subtitle=f'Current: {settings.display(setting_key)}',
                target_id=setting_key,
            )
            for setting_key in settings.keys()  # noqa: SIM118
        )

        root_trimmed = project_root.rstrip('/\\') if project_root else ''
        root_prefix = (root_trimmed + os.sep) if root_trimmed else ''
        alt_root_prefix = (root_trimmed + '/') if root_trimmed and os.sep != '/' else ''
        root_path: Path | None = None
        for file_node in explorer.searchable_files():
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
            items.append(
                PaletteItem(
                    id=f'file:{path_str}',
                    category=PaletteCategory.FILE,
                    title=file_node.name,
                    subtitle=rel,
                    target_id=path_str,
                )
            )

        return items

    def open(self, items: list[PaletteItem], *, category: PaletteCategory | None = None) -> None:
        self.palette.show(items, category=category)

    def close(self) -> None:
        self.palette.close()

    def set_query(self, query: str, cursor: int | None = None) -> None:
        self.palette.set_query(query, cursor=cursor)

    def set_cursor(self, cursor: int) -> None:
        self.palette.set_cursor(cursor)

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
