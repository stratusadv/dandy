from __future__ import annotations

import contextlib
from pathlib import Path
import shlex
import sys
import threading
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from dandy_ide.domain.exceptions import DandyExternalError
from dandy_ide.domain.terminal.key_encoder import encode_paste
from dandy_ide.domain.terminal.screen import (
    DEFAULT_SCROLLBACK_LINES,
    DEFAULT_TERMINAL_COLUMNS,
    DEFAULT_TERMINAL_ROWS,
    CursorStyle,
)
from dandy_ide.domain.terminal.search import find_terminal_matches
from dandy_ide.domain.terminal.session import (
    MAX_SPLIT_PANES,
    TERMINAL_DEFAULT_HEIGHT,
    ProjectTerminalWorkspace,
    ShellProfile,
    TerminalDrawerState,
    TerminalPane,
    TerminalTab,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from dandy_ide.domain.repositories import PtyProcess, PtySpawner

MAX_BYTES_PER_PANE_POLL = 65536


def _normalize_project_key(project_root: str | Path) -> str:
    try:
        return str(Path(project_root).resolve())
    except OSError:
        return str(project_root)


def _format_run_command(file_path: str) -> str:
    path = Path(file_path)
    quoted = f'"{file_path}"' if sys.platform == 'win32' else shlex.quote(file_path)
    suffix = path.suffix.lower()
    if suffix == '.py':
        executable = 'python' if sys.platform == 'win32' else 'python3'
        return f'{executable} {quoted}'
    if suffix in {'.sh', '.bash', '.zsh'}:
        return f'bash {quoted}'
    if suffix == '.ps1':
        return f'pwsh -File {quoted}'
    if suffix in {'.js', '.mjs', '.cjs'}:
        return f'node {quoted}'
    if suffix == '.ts':
        return f'npx tsx {quoted}'
    return quoted


class TerminalService:
    """Application controller for project-scoped interactive terminal tabs and split panes."""

    def __init__(
        self,
        *,
        project_root: str | Path,
        spawner: PtySpawner | None = None,
        expanded_height: int = TERMINAL_DEFAULT_HEIGHT,
        scrollback_lines: int = DEFAULT_SCROLLBACK_LINES,
        default_profile: str = 'auto',
        cursor_style: CursorStyle = CursorStyle.BLOCK,
        cursor_blink: bool = True,
        auto_activate_venv: bool = False,
    ) -> None:
        self._spawner: PtySpawner | None = spawner
        self._wake_callback: Callable[[], None] | None = None
        self._project_root: str = _normalize_project_key(project_root)
        self._workspaces: dict[str, ProjectTerminalWorkspace] = {
            self._project_root: ProjectTerminalWorkspace(project_root=self._project_root)
        }
        self._processes: dict[str, PtyProcess] = {}
        self.drawer: TerminalDrawerState = TerminalDrawerState(expanded_height=expanded_height)
        self.default_profile: str = default_profile
        self.scrollback_lines: int = scrollback_lines
        self.cursor_style: CursorStyle = cursor_style
        self.cursor_blink: bool = cursor_blink
        self.auto_activate_venv: bool = auto_activate_venv
        self._last_cols: int = DEFAULT_TERMINAL_COLUMNS
        self._last_rows: int = DEFAULT_TERMINAL_ROWS
        self._pending_bell: bool = False
        self._state_lock: threading.RLock = threading.RLock()

    @property
    def project_root(self) -> str:
        return self._project_root

    @property
    def workspace(self) -> ProjectTerminalWorkspace:
        existing = self._workspaces.get(self._project_root)
        if existing is None:
            existing = ProjectTerminalWorkspace(project_root=self._project_root)
            self._workspaces[self._project_root] = existing
        return existing

    @property
    def tabs(self) -> list[TerminalTab]:
        return self.workspace.tabs

    @property
    def active_tab(self) -> TerminalTab | None:
        return self.workspace.active_tab

    @property
    def active_pane(self) -> TerminalPane | None:
        return self.workspace.active_pane

    @property
    def is_open(self) -> bool:
        return self.drawer.open

    @property
    def is_focused(self) -> bool:
        return self.drawer.open and self.drawer.focused

    @property
    def is_maximized(self) -> bool:
        return self.drawer.maximized

    @property
    def has_live_processes(self) -> bool:
        return any(process.is_alive for process in self._processes.values())

    def set_wake_callback(self, callback: Callable[[], None] | None) -> None:
        self._wake_callback = callback

    def set_project_root(self, project_root: str | Path) -> None:
        """Switch active terminal workspace to project_root while preserving prior project sessions."""
        key = _normalize_project_key(project_root)
        self._project_root = key
        if key not in self._workspaces:
            self._workspaces[key] = ProjectTerminalWorkspace(project_root=key)
        self.drawer.profile_menu_open = False
        self.drawer.hovered_link = None
        if self.drawer.open and not self.workspace.tabs:
            self.new_tab()

    def apply_settings(
        self,
        *,
        shell_profile: str,
        scrollback_lines: int,
        cursor_style: str,
        cursor_blink: bool,
        auto_activate_venv: bool,
    ) -> None:
        self.default_profile = shell_profile or 'auto'
        self.scrollback_lines = scrollback_lines
        try:
            resolved_style = CursorStyle(cursor_style)
        except ValueError:
            resolved_style = CursorStyle.BLOCK
        self.cursor_style = resolved_style
        self.cursor_blink = bool(cursor_blink)
        self.auto_activate_venv = bool(auto_activate_venv)
        for workspace in self._workspaces.values():
            for pane in workspace.all_panes():
                pane.screen.set_max_scrollback(scrollback_lines)

    def available_profiles(self) -> tuple[ShellProfile, ...]:
        if self._spawner is None:
            return ()
        return self._spawner.available_profiles()

    def open(self, *, animated: bool = True, focus: bool = True, ensure_tab: bool = True) -> bool:
        was_open = self.drawer.open
        self.drawer.expand(animated=animated, focus=focus)
        if ensure_tab and not self.workspace.tabs:
            self.new_tab()
        return not was_open

    def collapse(self, *, animated: bool = True) -> bool:
        self.workspace.search.open = False
        return self.drawer.collapse(animated=animated)

    def toggle(self, *, animated: bool = True) -> bool:
        if self.drawer.open and self.drawer.focused:
            self.collapse(animated=animated)
            return False
        if self.drawer.open and not self.drawer.focused:
            self.drawer.focused = True
            return True
        self.open(animated=animated, focus=True, ensure_tab=True)
        return True

    def focus(self) -> None:
        if not self.drawer.open:
            self.open(animated=True, focus=True, ensure_tab=True)
        else:
            self.drawer.focused = True

    def blur(self) -> None:
        self.drawer.focused = False
        self.drawer.profile_menu_open = False

    def set_height(self, height: int) -> int:
        return self.drawer.set_expanded_height(height)

    def toggle_maximized(self) -> bool:
        if not self.drawer.open:
            self.open(animated=False, focus=True, ensure_tab=True)
        return self.drawer.toggle_maximized()

    def _spawn_pane(
        self,
        *,
        cwd: str | None = None,
        profile_id: str | None = None,
        columns: int | None = None,
        rows: int | None = None,
        activate_venv: bool | None = None,
        initial_command: str | None = None,
        execute_initial_command: bool = True,
    ) -> TerminalPane:
        resolved_cwd = cwd if cwd and Path(cwd).is_dir() else self._project_root
        resolved_profile_id = profile_id if profile_id is not None else self.default_profile
        resolved_cols = max(2, columns if columns is not None else self._last_cols)
        resolved_rows = max(2, rows if rows is not None else self._last_rows)
        use_venv = self.auto_activate_venv if activate_venv is None else activate_venv

        title = 'Shell'
        if self._spawner is not None:
            resolved_profile = self._spawner.resolve_profile(resolved_profile_id)
            title = resolved_profile.title

        pane = TerminalPane(
            title=title,
            cwd=resolved_cwd,
            shell_profile=resolved_profile_id,
            columns=resolved_cols,
            rows=resolved_rows,
            max_scrollback=self.scrollback_lines,
        )
        pane.screen.modes.cursor_style = self.cursor_style

        if self._spawner is not None:
            try:
                process = self._spawner.spawn(
                    cwd=resolved_cwd,
                    columns=resolved_cols,
                    rows=resolved_rows,
                    profile_id=resolved_profile_id,
                    activate_venv=use_venv,
                    project_root=self._project_root,
                    wake_callback=self._wake_callback,
                )
            except (DandyExternalError, OSError) as error:
                pane.exited = True
                pane.exit_code = 1
                pane.feed_bytes(f'Failed to start terminal: {error}\r\n'.encode())
            else:
                self._processes[pane.pane_id] = process
                if initial_command:
                    cleaned = initial_command.rstrip('\r\n')
                    suffix = '\r' if execute_initial_command else ' '
                    process.write((cleaned + suffix).encode('utf-8'))
        return pane

    def new_tab(
        self,
        *,
        cwd: str | None = None,
        profile_id: str | None = None,
        initial_command: str | None = None,
        execute_initial_command: bool = True,
        activate_venv: bool | None = None,
        custom_title: str = '',
    ) -> TerminalTab:
        with self._state_lock:
            pane = self._spawn_pane(
                cwd=cwd,
                profile_id=profile_id,
                activate_venv=activate_venv,
                initial_command=initial_command,
                execute_initial_command=execute_initial_command,
            )
            tab = TerminalTab(
                tab_id=uuid4().hex[:10],
                panes=[pane],
                active_pane_id=pane.pane_id,
                custom_title=custom_title,
            )
            workspace = self.workspace
            workspace.tabs.append(tab)
            workspace.active_tab_id = tab.tab_id
            self.drawer.profile_menu_open = False
            return tab

    def split_active_pane(
        self, *, cwd: str | None = None, profile_id: str | None = None
    ) -> TerminalPane | None:
        with self._state_lock:
            tab = self.active_tab
            if tab is None:
                created_tab = self.new_tab(cwd=cwd, profile_id=profile_id)
                return created_tab.active_pane
            if len(tab.panes) >= MAX_SPLIT_PANES:
                return None
            base_pane = tab.active_pane
            resolved_cwd = cwd or (base_pane.cwd if base_pane is not None else self._project_root)
            pane = self._spawn_pane(
                cwd=resolved_cwd,
                profile_id=profile_id,
                columns=max(20, self._last_cols // (len(tab.panes) + 1)),
                rows=self._last_rows,
            )
            tab.add_split_pane(pane)
            return pane

    def close_pane(self, pane_id: str | None = None) -> bool:
        with self._state_lock:
            workspace = self.workspace
            target_id = pane_id
            if target_id is None:
                active = workspace.active_pane
                if active is None:
                    return False
                target_id = active.pane_id
            located = workspace.find_pane(target_id)
            if located is None:
                return False
            tab, _pane = located
            self._close_process(target_id)
            tab.remove_pane(target_id)
            if not tab.panes:
                self._remove_tab_entry(workspace, tab.tab_id)
            if not workspace.tabs:
                self.drawer.collapse(animated=True)
            return True

    def close_tab(self, tab_id: str) -> bool:
        with self._state_lock:
            workspace = self.workspace
            target = next((tab for tab in workspace.tabs if tab.tab_id == tab_id), None)
            if target is None:
                return False
            for pane in target.panes:
                self._close_process(pane.pane_id)
            self._remove_tab_entry(workspace, tab_id)
            if not workspace.tabs:
                self.drawer.collapse(animated=True)
            return True

    def _remove_tab_entry(self, workspace: ProjectTerminalWorkspace, tab_id: str) -> None:
        removed_index = -1
        for index, tab in enumerate(workspace.tabs):
            if tab.tab_id == tab_id:
                workspace.tabs.pop(index)
                removed_index = index
                break
        if workspace.active_tab_id == tab_id:
            if workspace.tabs:
                next_index = min(max(0, removed_index), len(workspace.tabs) - 1)
                workspace.active_tab_id = workspace.tabs[next_index].tab_id
            else:
                workspace.active_tab_id = ''

    def _close_process(self, pane_id: str) -> None:
        process = self._processes.pop(pane_id, None)
        if process is not None:
            process.close()

    def select_tab(self, tab_id: str) -> bool:
        workspace = self.workspace
        if not any(tab.tab_id == tab_id for tab in workspace.tabs):
            return False
        workspace.active_tab_id = tab_id
        self.drawer.profile_menu_open = False
        self._refresh_search_matches()
        return True

    def step_tab(self, delta: int) -> bool:
        workspace = self.workspace
        if len(workspace.tabs) <= 1:
            return False
        current_index = 0
        for index, tab in enumerate(workspace.tabs):
            if tab.tab_id == workspace.active_tab_id:
                current_index = index
                break
        next_index = (current_index + delta) % len(workspace.tabs)
        workspace.active_tab_id = workspace.tabs[next_index].tab_id
        self._refresh_search_matches()
        return True

    def select_pane(self, pane_id: str) -> bool:
        located = self.workspace.find_pane(pane_id)
        if located is None:
            return False
        tab, _pane = located
        self.workspace.active_tab_id = tab.tab_id
        tab.active_pane_id = pane_id
        self._refresh_search_matches()
        return True

    def step_pane(self, delta: int) -> bool:
        tab = self.active_tab
        if tab is None or len(tab.panes) <= 1:
            return False
        tab.step_active_pane(delta)
        self._refresh_search_matches()
        return True

    def adjust_split_divider(self, divider_index: int, fraction_of_total: float) -> None:
        tab = self.active_tab
        if tab is not None:
            tab.adjust_divider(divider_index, fraction_of_total)

    def restart_pane(self, pane_id: str | None = None) -> bool:
        pane = self._resolve_pane(pane_id)
        if pane is None:
            return False
        self._close_process(pane.pane_id)
        pane.screen.reset_full()
        pane.parser.reset()
        pane.exited = False
        pane.exit_code = None
        pane.foreground_busy = False
        pane.scroll_to_bottom()
        pane.clear_selection()
        if self._spawner is not None:
            try:
                process = self._spawner.spawn(
                    cwd=pane.cwd or self._project_root,
                    columns=pane.screen.columns,
                    rows=pane.screen.rows,
                    profile_id=pane.shell_profile,
                    activate_venv=self.auto_activate_venv,
                    project_root=self._project_root,
                    wake_callback=self._wake_callback,
                )
            except (DandyExternalError, OSError) as error:
                pane.exited = True
                pane.exit_code = 1
                pane.feed_bytes(f'Failed to restart terminal: {error}\r\n'.encode())
            else:
                self._processes[pane.pane_id] = process
        return True

    def clear_active_pane(self) -> bool:
        pane = self.active_pane
        if pane is None:
            return False
        pane.screen.clear_scrollback()
        pane.scroll_to_bottom()
        pane.clear_selection()
        process = self._processes.get(pane.pane_id)
        if process is not None and process.is_alive:
            process.write(b'\x0c')
        else:
            pane.screen.reset_full()
        return True

    def send_bytes(self, data: bytes, *, pane_id: str | None = None) -> bool:
        if not data:
            return False
        pane = self._resolve_pane(pane_id)
        if pane is None:
            return False
        pane.notify_user_input()
        pane.clear_selection()
        process = self._processes.get(pane.pane_id)
        if process is None or not process.is_alive:
            return False
        process.write(data)
        return True

    def send_text(self, text: str, *, pane_id: str | None = None) -> bool:
        if not text:
            return False
        return self.send_bytes(text.encode('utf-8'), pane_id=pane_id)

    def paste_text(self, text: str, *, pane_id: str | None = None) -> bool:
        pane = self._resolve_pane(pane_id)
        if pane is None or not text:
            return False
        payload = encode_paste(text, bracketed=pane.screen.modes.bracketed_paste)
        return self.send_bytes(payload, pane_id=pane.pane_id)

    def open_in_directory(self, directory: str, *, new_tab: bool = True) -> TerminalTab:
        target = Path(directory)
        resolved_dir = str(target if target.is_dir() else target.parent)
        self.open(animated=True, focus=True, ensure_tab=False)
        if new_tab or not self.workspace.tabs:
            return self.new_tab(cwd=resolved_dir)
        quoted = f'"{resolved_dir}"' if sys.platform == 'win32' else shlex.quote(resolved_dir)
        self.send_bytes(f'cd {quoted}\r'.encode())
        tab = self.active_tab
        assert tab is not None
        return tab

    def run_file(self, file_path: str) -> TerminalTab:
        target = Path(file_path)
        command = _format_run_command(str(target))
        self.open(animated=True, focus=True, ensure_tab=False)
        pane = self.active_pane
        if pane is None or pane.exited:
            return self.new_tab(cwd=self._project_root, initial_command=command)
        self.send_bytes((command + '\r').encode('utf-8'))
        tab = self.active_tab
        assert tab is not None
        return tab

    def run_command_in_new_tab(
        self, command: str, *, title: str = '', execute: bool = True, animated: bool = True
    ) -> TerminalTab:
        self.open(animated=animated, focus=True, ensure_tab=False)
        return self.new_tab(
            cwd=self._project_root,
            initial_command=command,
            execute_initial_command=execute,
            custom_title=title,
        )

    def resize_pane(self, pane_id: str, columns: int, rows: int) -> bool:
        pane = self._resolve_pane(pane_id)
        if pane is None:
            return False
        clamped_cols = max(2, columns)
        clamped_rows = max(2, rows)
        self._last_cols = max(self._last_cols, clamped_cols)
        self._last_rows = clamped_rows
        if not pane.screen.resize(clamped_cols, clamped_rows):
            return False
        process = self._processes.get(pane.pane_id)
        if process is not None and process.is_alive:
            process.resize(clamped_cols, clamped_rows)
        self._refresh_search_matches()
        return True

    def consume_bell_triggered(self) -> bool:
        triggered = self._pending_bell
        self._pending_bell = False
        return triggered

    def poll(self, *, max_bytes_per_pane: int = MAX_BYTES_PER_PANE_POLL) -> bool:
        with self._state_lock:
            had_updates = False
            exited_panes: list[tuple[ProjectTerminalWorkspace, TerminalTab, TerminalPane]] = []
            for workspace in self._workspaces.values():
                for tab in workspace.tabs:
                    for pane in tab.panes:
                        process = self._processes.get(pane.pane_id)
                        if process is None:
                            continue
                        chunk = process.drain_output(max_bytes=max_bytes_per_pane)
                        if chunk:
                            had_updates = True
                            bell_before = pane.screen.bell_count
                            responses = pane.feed_bytes(chunk)
                            if pane.screen.bell_count > bell_before:
                                self._pending_bell = True
                            for response in responses:
                                if process.is_alive:
                                    process.write(response)
                        if not pane.exited and not process.is_alive:
                            pane.foreground_busy = False
                            exited_panes.append((workspace, tab, pane))
                            had_updates = True
                        elif not pane.exited:
                            process_busy = bool(process.has_foreground_child)
                            if pane.foreground_busy != process_busy:
                                if process_busy and not pane.foreground_busy:
                                    pane.screen.last_command_exit_code = None
                                pane.foreground_busy = process_busy
                                had_updates = True
            for workspace, tab, pane in exited_panes:
                if len(tab.panes) > 1:
                    self._close_process(pane.pane_id)
                    tab.remove_pane(pane.pane_id)
                elif len(workspace.tabs) > 1:
                    self._close_process(pane.pane_id)
                    tab.remove_pane(pane.pane_id)
                    self._remove_tab_entry(workspace, tab.tab_id)
                else:
                    process = self._processes.get(pane.pane_id)
                    pane.exited = True
                    pane.exit_code = process.exit_code if process is not None else 0
            if had_updates and self.workspace.search.open and self.workspace.search.query:
                self._refresh_search_matches()
            return had_updates

    def tick(self, dt: float, *, animated: bool = True) -> None:
        self.drawer.tick(dt, animated=animated)
        active = self.active_pane
        for pane in self.workspace.all_panes():
            is_focused_pane = (
                self.is_focused and active is not None and pane.pane_id == active.pane_id
            )
            pane.tick(dt, focused=is_focused_pane, blink_enabled=self.cursor_blink)

    def open_search(self) -> None:
        if not self.drawer.open:
            self.open(animated=True, focus=True, ensure_tab=True)
        self.workspace.search.open = True
        self._refresh_search_matches()

    def close_search(self) -> None:
        self.workspace.search.open = False
        self.workspace.search.matches.clear()
        self.workspace.search.current_index = 0

    def set_search_query(self, query: str) -> None:
        search = self.workspace.search
        search.query = query
        self._refresh_search_matches()
        if search.matches:
            search.current_index = len(search.matches) - 1
            self._scroll_to_current_match()

    def toggle_search_case_sensitive(self) -> bool:
        search = self.workspace.search
        search.case_sensitive = not search.case_sensitive
        self._refresh_search_matches()
        if search.matches:
            self._scroll_to_current_match()
        return search.case_sensitive

    def step_search(self, delta: int) -> bool:
        match = self.workspace.search.step(delta)
        if match is None:
            return False
        self._scroll_to_current_match()
        return True

    def _refresh_search_matches(self) -> None:
        search = self.workspace.search
        pane = self.active_pane
        if not search.open or not search.query or pane is None:
            search.matches = []
            search.current_index = 0
            return
        search.matches = find_terminal_matches(
            pane.screen, search.query, case_sensitive=search.case_sensitive
        )
        if search.matches:
            search.current_index = max(0, min(search.current_index, len(search.matches) - 1))
        else:
            search.current_index = 0

    def _scroll_to_current_match(self) -> None:
        pane = self.active_pane
        match = self.workspace.search.current_match
        if pane is not None and match is not None:
            pane.scroll_to_absolute_line(match.absolute_line)

    # Dynamic seam: JSON-serializable snapshot payload consumed by Discover tools and MCP responses.
    def snapshot_for_agent(
        self, *, max_lines: int = 120, tab_id: str | None = None, pane_id: str | None = None
    ) -> dict[str, Any]:
        with self._state_lock:
            workspace = self.workspace
            tabs_payload: list[dict[str, Any]] = []
            for tab in workspace.tabs:
                if tab_id is not None and tab.tab_id != tab_id:
                    continue
                panes_payload: list[dict[str, Any]] = []
                for pane in tab.panes:
                    if pane_id is not None and pane.pane_id != pane_id:
                        continue
                    lines = pane.screen.plain_text_lines(max_lines=max_lines)
                    panes_payload.append(
                        {
                            'pane_id': pane.pane_id,
                            'title': pane.title,
                            'cwd': pane.cwd,
                            'shell_profile': pane.shell_profile,
                            'active': pane.pane_id == tab.active_pane_id,
                            'columns': pane.screen.columns,
                            'rows': pane.screen.rows,
                            'alternate_screen': pane.screen.modes.alternate_screen,
                            'alive': not pane.exited,
                            'status': pane.status.value,
                            'exit_code': pane.exit_code,
                            'output': '\n'.join(lines),
                            'line_count': len(lines),
                        }
                    )
                tabs_payload.append(
                    {
                        'tab_id': tab.tab_id,
                        'title': tab.title,
                        'status': tab.status.value,
                        'active': tab.tab_id == workspace.active_tab_id,
                        'active_pane_id': tab.active_pane_id,
                        'panes': panes_payload,
                    }
                )
            active = workspace.active_pane
            return {
                'open': self.drawer.open,
                'maximized': self.drawer.maximized,
                'focused': self.is_focused,
                'project_root': self._project_root,
                'active_tab_id': workspace.active_tab_id or None,
                'active_pane_id': active.pane_id if active is not None else None,
                'tab_count': len(workspace.tabs),
                'tabs': tabs_payload,
            }

    def close(self) -> None:
        with self._state_lock:
            pane_ids = list(self._processes.keys())
            processes = [
                proc
                for pane_id in pane_ids
                if (proc := self._processes.pop(pane_id, None)) is not None
            ]
        for process in processes:
            request_close = getattr(process, 'request_close', None)
            if callable(request_close):
                with contextlib.suppress(Exception):
                    # Declared best-effort boundary (verified-live): a broken PTY must not prevent signaling siblings.
                    request_close()
        for process in processes:
            with contextlib.suppress(Exception):
                # Declared best-effort boundary (verified-live): a broken PTY must not prevent closing siblings.
                process.close()

    def _resolve_pane(self, pane_id: str | None) -> TerminalPane | None:
        if pane_id is None:
            return self.active_pane
        located = self.workspace.find_pane(pane_id)
        if located is not None:
            return located[1]
        for workspace in self._workspaces.values():
            other = workspace.find_pane(pane_id)
            if other is not None:
                return other[1]
        return None
